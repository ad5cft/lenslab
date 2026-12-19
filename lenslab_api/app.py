"""HTTP API for LensLab video motion analysis.

Endpoints (all JSON unless noted):

* ``GET  /health`` - liveness and kernel availability.
* ``GET  /openapi.json`` - machine-readable API description (FastAPI default).
* ``POST /v1/analyses`` - run an analysis synchronously from CSV, inline
  observations, or an uploaded video reference (``type: video``).
* ``POST /v1/pipeline`` - run the opinionated end-to-end pipeline (auto provider
  selection, arc analysis, derived physics estimates, JSON + report + overlay).
* ``POST /v1/analysis-jobs`` - queue an analysis asynchronously.
* ``GET  /v1/analysis-jobs`` - list recent jobs.
* ``GET  /v1/analysis-jobs/{job_id}`` - job status and result.
* ``GET  /v1/analysis-jobs/{job_id}/result`` - full result envelope only.
* ``POST /v1/videos`` - upload a video; returns metadata and stored path.
* ``GET  /v1/videos/{video_id}`` - video metadata.

Errors use a consistent envelope:
``{"error": {"code": "...", "message": "...", "details": {...}}}``.
"""

from __future__ import annotations

import json
import os
import uuid
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from . import __version__
from .jobs import JobError, JobStore, analyze_request, start_job_thread
from .kernel import KernelError, find_kernel_binary
from .routes import VideoLookupError, load_video_record as load_video_record_from_disk, resolve_video_path
from .service import execute_analysis, summarize_result
from .world import build_world_view, evidence_lookup
from .video_probe import VideoProbeError, probe_video

MAX_VIDEO_BYTES = int(os.environ.get("LENSLAB_MAX_VIDEO_BYTES", str(512 * 1024 * 1024)))
RESULT_SCHEMA_VERSION = 3


def data_directory() -> Path:
    override = os.environ.get("LENSLAB_DATA_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "var"


def create_app(*, store: JobStore | None = None) -> FastAPI:
    app = FastAPI(
        title="LensLab API",
        version=__version__,
        description=(
            "Evidence-backed motion analysis from tracked observations or video. "
            "Every numeric result is traceable to observations and method metadata."
        ),
    )
    app.state.store = store or JobStore()

    def upload_root() -> Path:
        root = data_directory() / "videos"
        root.mkdir(parents=True, exist_ok=True)
        return root

    @app.middleware("http")
    async def api_key_middleware(request: Request, call_next):
        required = os.environ.get("LENSLAB_API_KEY", "").strip()
        if required and request.url.path.startswith("/v1/"):
            supplied = request.headers.get("x-api-key", "").strip()
            if supplied != required:
                return JSONResponse(
                    status_code=401,
                    content={
                        "error": {
                            "code": "unauthorized",
                            "message": "missing or invalid X-API-Key header",
                        }
                    },
                )
        return await call_next(request)

    @app.exception_handler(KernelError)
    async def kernel_error_handler(_request: Request, error: KernelError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={"error": {"code": "analysis_error", "message": str(error)}},
        )

    @app.exception_handler(JobError)
    async def job_error_handler(_request: Request, error: JobError) -> JSONResponse:
        return JSONResponse(
            status_code=404,
            content={"error": {"code": "job_error", "message": str(error)}},
        )

    @app.exception_handler(HTTPException)
    async def http_error_handler(_request: Request, error: HTTPException) -> JSONResponse:
        detail = error.detail
        if isinstance(detail, dict) and "error" in detail:
            content = detail
        elif isinstance(detail, dict) and "code" in detail:
            content = {"error": detail}
        else:
            content = {"error": {"code": "http_error", "message": str(detail)}}
        return JSONResponse(status_code=error.status_code, content=content)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(_request: Request, error: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "invalid_request",
                    "message": "request validation failed",
                    "details": json.loads(json.dumps(error.errors(), default=str)),
                }
            },
        )

    @app.get("/health")
    def health() -> dict[str, Any]:
        binary = find_kernel_binary()
        return {
            "status": "ok",
            "version": __version__,
            "schema_version": RESULT_SCHEMA_VERSION,
            "kernel_binary": binary,
            "kernel_backend": "rust" if binary else "python_fallback",
            "data_directory": str(data_directory()),
        }

    def align_attached_channel(payload: dict[str, Any], envelope: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        channel = payload.get("align_channel")
        if channel is None:
            return envelope, []
        from lenslab_video.channels import ChannelError, align_channels

        if not isinstance(channel, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "align_channel must be an object"}},
            )
        series = channel.get("series")
        name = str(channel.get("name", "sensor"))
        max_skew = float(channel.get("max_skew_s", 0.05))
        timestamps = [
            float(item["timestamp_s"])
            for item in envelope.get("world_model", {}).get("observations", [])
        ]
        try:
            aligned = align_channels(timestamps, series, name=name, max_skew_s=max_skew)
        except (ChannelError, TypeError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error
        updated = dict(envelope)
        updated["channel_alignment"] = aligned.to_dict()
        return updated, list(aligned.warnings)

    def run_now(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="request body must be a JSON object")
        upload_dir = data_directory() / "scratch" / uuid.uuid4().hex
        upload_dir.mkdir(parents=True, exist_ok=True)
        try:
            analysis_id = str(payload.get("analysis_id") or uuid.uuid4().hex)
            request = {**payload, "analysis_id": analysis_id}
            if isinstance(request.get("input"), dict) and request["input"].get("type") == "video":
                video_path = resolve_video_path_for_request(request["input"])
                request["input"] = {**request["input"], "path": str(video_path)}
            outcome = execute_analysis(request, upload_dir, lambda stage: None)
            result, channel_warnings = align_attached_channel(payload, outcome["result"])
            warnings = outcome["warnings"] + channel_warnings
            return {
                "analysis_id": analysis_id,
                "schema_version": result.get("schema_version", RESULT_SCHEMA_VERSION),
                "warnings": warnings,
                "summary": summarize_result(result),
                "result": result,
                "progress": outcome.get("progress", {}),
            }
        finally:
            cleanup_directory(upload_dir)

    def resolve_video_path_for_request(input_spec: dict[str, Any]) -> Path:
        video_id = input_spec.get("video_id")
        if video_id:
            record = load_video_record_from_disk(str(video_id), data_directory())
            if record is None:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "video_not_found", "message": f"unknown video_id {video_id}"}},
                )
            try:
                return resolve_video_path(record, data_directory())
            except VideoLookupError as error:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "video_not_found", "message": str(error)}},
                ) from error
        path = input_spec.get("path")
        if not path:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "video input requires video_id or path"}},
            )
        candidate = Path(str(path))
        if not candidate.is_file():
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "video_not_found", "message": f"video path not found: {candidate}"}},
            )
        return candidate

    def video_metadata_path(video_id: str) -> Path:
        return upload_root() / f"{video_id}.json"

    def load_video_record(video_id: str) -> dict[str, Any] | None:
        return load_video_record_from_disk(video_id, data_directory())

    @app.post("/v1/analyses")
    def create_analysis(payload: dict[str, Any]) -> dict[str, Any]:
        return run_now(payload)

    @app.post("/v1/pipeline")
    def run_pipeline_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        from lenslab_pipeline import run_pipeline

        if not isinstance(payload, dict) or not isinstance(payload.get("input"), dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request requires an 'input' object"}},
            )
        video_spec = dict(payload["input"])
        if video_spec.get("type") not in (None, "video"):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "pipeline input must be a video"}},
            )
        video_path = resolve_video_path_for_request(video_spec)
        analysis_id = str(payload.get("analysis_id") or uuid.uuid4().hex)
        method = str(video_spec.get("method") or "auto")
        region_raw = video_spec.get("region")
        region = None
        if region_raw is not None:
            if not isinstance(region_raw, (list, tuple)) or len(region_raw) != 4:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "region must be four fractions"}},
                )
            region = tuple(float(value) for value in region_raw)
        tracking_options = video_spec.get("tracking") or None
        calibration = payload.get("calibration")
        if calibration is not None and not isinstance(calibration, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "calibration must be an object"}},
            )
        max_objects = video_spec.get("max_objects", 1)
        if isinstance(max_objects, bool) or not isinstance(max_objects, int) or max_objects < 1:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "max_objects must be a positive integer"}},
            )
        output_dir = data_directory() / "pipeline" / analysis_id
        try:
            output = run_pipeline(
                video_path,
                method=method,
                region=region,
                tracking_options=tracking_options,
                calibration=calibration,
                segment_arcs=True,
                max_objects=max_objects,
                output_dir=output_dir,
                render=True,
            )
        except Exception as error:  # noqa: BLE001 - uniform error envelope
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "pipeline_error", "message": str(error)}},
            ) from error
        return {
            "analysis_id": analysis_id,
            "schema_version": 1,
            "report": output.summary,
            "derived": output.derived,
            "paths": output.paths,
            "limitations": list(output.result.get("limitations", [])),
        }

    @app.post("/v1/world-view")
    def world_view(payload: dict[str, Any]) -> dict[str, Any]:
        envelope = payload.get("result") if isinstance(payload, dict) else None
        if not isinstance(envelope, dict):
            envelope = payload if isinstance(payload, dict) and "world_model" in payload else None
        if envelope is None:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request requires a result envelope or {result: {...}}"}},
            )
        return build_world_view(envelope)

    @app.get("/v1/analysis-jobs/{job_id}/world-view")
    def job_world_view(job_id: str) -> dict[str, Any]:
        record = app.state.store.get(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown job {job_id}"}},
            )
        if record.status != "succeeded" or record.result is None:
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "result_not_ready", "message": f"job {job_id} is {record.status}"}},
            )
        return build_world_view(record.result)

    @app.get("/v1/analysis-jobs/{job_id}/evidence/{evidence_id}")
    def job_evidence(job_id: str, evidence_id: str) -> dict[str, Any]:
        record = app.state.store.get(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown job {job_id}"}},
            )
        if record.status != "succeeded" or record.result is None:
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "result_not_ready", "message": f"job {job_id} is {record.status}"}},
            )
        return evidence_lookup(record.result, evidence_id)

    @app.post("/v1/analysis-jobs", status_code=202)
    def create_job(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(status_code=422, detail="request body must be a JSON object")
        input_spec = payload.get("input")
        if not isinstance(input_spec, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request requires an 'input' object"}},
            )
        request = dict(payload)
        if input_spec.get("type") == "video":
            video_path = resolve_video_path_for_request(input_spec)
            request["input"] = {**input_spec, "path": str(video_path)}
        record = app.state.store.create(request)
        analysis_id = str(request.get("analysis_id") or "")
        if not analysis_id:
            analysis_id = record.id
            app.state.store.update(
                record.id,
                mutate=lambda item: item.request.__setitem__("analysis_id", analysis_id),
            )
            request = {**request, "analysis_id": analysis_id}
            stored = app.state.store.get(record.id)
            if stored is not None:
                stored.request = request
        start_job_thread(app.state.store, record.id, analyze_request)
        stored = app.state.store.get(record.id)
        return job_payload(stored)

    def job_payload(record: Any) -> dict[str, Any] | None:
        if record is None:
            return None
        payload = record.to_dict()
        payload["result_url"] = f"/v1/analysis-jobs/{record.id}/result"
        return payload

    @app.get("/v1/analysis-jobs")
    def list_jobs(limit: int = 50) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        return {"jobs": [job_payload(record) for record in app.state.store.list(limit)]}

    @app.get("/v1/analysis-jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        record = app.state.store.get(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown job {job_id}"}},
            )
        return job_payload(record)

    @app.get("/v1/analysis-jobs/{job_id}/result")
    def get_job_result(job_id: str) -> JSONResponse:
        record = app.state.store.get(job_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown job {job_id}"}},
            )
        if record.status != "succeeded" or record.result is None:
            raise HTTPException(
                status_code=409,
                detail={
                    "error": {
                        "code": "result_not_ready",
                        "message": f"job {job_id} is {record.status}",
                    }
                },
            )
        return JSONResponse(content=record.result)

    @app.post("/v1/videos", status_code=201)
    async def upload_video(file: UploadFile = File(...)) -> dict[str, Any]:
        root = upload_root()
        video_id = uuid.uuid4().hex
        filename = Path(file.filename or "video").name or "video"
        suffix = Path(filename).suffix[:16] or ".bin"
        destination = root / f"{video_id}{suffix}"
        size = 0
        with destination.open("wb") as output:
            while True:
                chunk = await file.read(1024 * 1024)
                if not chunk:
                    break
                size += len(chunk)
                if size > MAX_VIDEO_BYTES:
                    output.close()
                    destination.unlink(missing_ok=True)
                    raise HTTPException(
                        status_code=413,
                        detail={
                            "error": {
                                "code": "video_too_large",
                                "message": f"upload exceeds {MAX_VIDEO_BYTES} bytes",
                            }
                        },
                    )
                output.write(chunk)
        await file.close()
        if size == 0:
            destination.unlink(missing_ok=True)
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "empty_upload", "message": "uploaded file is empty"}},
            )
        try:
            metadata = probe_video(destination)
        except VideoProbeError as error:
            destination.unlink(missing_ok=True)
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "undecodable_video", "message": str(error)}},
            ) from error
        record = {
            "video_id": video_id,
            "original_filename": filename,
            "stored_filename": destination.name,
            "stored_path": str(destination),
            "size_bytes": size,
            **{key: value for key, value in metadata.items() if key not in ("path", "filename", "size_bytes")},
        }
        video_metadata_path(video_id).write_text(json.dumps(record, indent=2))
        return record

    @app.get("/v1/videos/{video_id}")
    def get_video(video_id: str) -> dict[str, Any]:
        record = load_video_record(video_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "video_not_found", "message": f"unknown video_id {video_id}"}},
            )
        return record

    return app


def cleanup_directory(directory: Path) -> None:
    import shutil

    shutil.rmtree(directory, ignore_errors=True)


app = create_app()

__all__ = ["app", "create_app", "data_directory"]
