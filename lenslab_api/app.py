"""HTTP API for LensLab video motion analysis.

Endpoints (all JSON unless noted):

* ``GET  /health`` - liveness and kernel availability summary.
* ``GET  /livez`` - process liveness probe.
* ``GET  /readyz`` - readiness probe (writable storage, kernel backend).
* ``GET  /metrics`` - lightweight Prometheus text metrics.
* ``POST /v1/analyses`` - run an analysis synchronously from CSV, inline
  observations, or an uploaded video reference (``type: video``).
* ``POST /v1/pipeline`` - run the end-to-end pipeline synchronously, writing
  ``result.json``, ``summary.txt``, ``track.csv`` and optionally ``overlay.mp4``.
* ``GET  /v1/pipeline/{analysis_id}`` - retrieve a stored pipeline result JSON.
* ``GET  /v1/pipeline/{analysis_id}/artifacts/{artifact}`` - download a pipeline
  artifact (``result.json``, ``summary.txt``, ``overlay.mp4``, ``track.csv``,
  ``track-<n>.csv``).
* ``POST /v1/pipeline-jobs`` - queue the pipeline asynchronously.
* ``GET  /v1/pipeline-jobs`` / ``GET /v1/pipeline-jobs/{job_id}`` - job status.
* ``GET  /v1/pipeline-jobs/{job_id}/result`` - full pipeline result JSON.
* ``GET  /v1/pipeline-jobs/{job_id}/artifacts/{artifact}`` - pipeline artifact.
* ``POST /v1/analysis-jobs`` - queue an analysis asynchronously.
* ``GET  /v1/analysis-jobs`` - list recent analysis jobs.
* ``GET  /v1/analysis-jobs/{job_id}`` - job status and result.
* ``GET  /v1/analysis-jobs/{job_id}/result`` - full result envelope only.
* ``POST /v1/videos`` - upload a video; returns metadata and stored path.
* ``GET  /v1/videos`` - list uploaded videos.
* ``GET  /v1/videos/{video_id}`` - video metadata.
* ``GET  /v1/videos/{video_id}/file`` - stream the stored video file.
* ``DELETE /v1/videos/{video_id}`` - delete a stored video and metadata.
* ``POST /v1/world-view`` / ``GET /v1/analysis-jobs/{job_id}/world-view`` -
  inspectable world-state projection.
* ``GET  /v1/analysis-jobs/{job_id}/evidence/{evidence_id}`` - evidence lookup.

Errors use a consistent envelope:
``{"error": {"code": "...", "message": "...", "details": {...}}}``.
"""

from __future__ import annotations

import hmac
import json
import logging
import math
import os
import re
import shutil
import threading
import time
import uuid
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from . import __version__
from .audio_store import (
    AudioLookupError,
    audio_directory,
    delete_audio_record,
    list_audio_records,
    load_audio_record,
    resolve_audio_path,
    write_audio_metadata,
)
from .channel_alignment import align_channel_spec, resolve_channel_for_fusion
from .config import (
    api_key as configured_api_key,
    atomic_write_text,
    cors_origins,
    data_directory as configured_data_directory,
    is_safe_identifier,
    max_audio_bytes,
    max_request_bytes,
    max_upload_bytes,
    parse_bool,
    pipeline_directory,
    pipeline_root,
    require_safe_identifier,
    resolve_confined_path,
    safe_video_storage_suffix,
)
from .corrections import CorrectionError, apply_correction
from .jobs import JobError, JobRecord, JobStore, analyze_request, start_job_thread
from . import lab_store
from .kernel import KernelError, find_kernel_binary, parse_csv
from .routes import VideoLookupError, load_video_record as load_video_record_from_disk, resolve_video_path
from .service import _validate_calibration, execute_analysis, optional_number, summarize_result
from .world import build_world_graph, build_world_view, evidence_lookup, query_world
from .world_store import WorldConflict, WorldNotFound, WorldStore, WorldStoreError
from .video_probe import VideoProbeError, probe_video
from lenslab_analysis import (
    ExperimentError,
    FusionError,
    ModelSelectionError,
    UncertaintyError,
    build_advice,
    compare_models,
    fuse_events,
    payload_float,
    payload_int,
    plan_from_payload,
    propagate_error_budget,
    resolve_model_input,
    run_prospective_validation,
)
from lenslab_domains import DomainError, analyze_domain, describe_domains
from lenslab_domains.registry import OPERATIONS
from lenslab_derivation import DerivationError, build_knowledge_artifacts, invalidate_dependents
from lenslab_evidence import attach_common_evidence, project_common_evidence, validate_common_evidence
from lenslab_knowledge import KnowledgeNotFound, KnowledgeStore, KnowledgeStoreError
from lenslab_video.audio import AudioError, probe_wav, wav_envelope
from lenslab_video.channels import ChannelError

logger = logging.getLogger("lenslab.api")

RESULT_SCHEMA_VERSION = 3
MAX_VIDEO_BYTES = max_upload_bytes()
REQUEST_ID_PATTERN = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
PIPELINE_ARTIFACT_KEYS = {
    "result": "result.json",
    "result.json": "result.json",
    "summary": "summary.txt",
    "summary.txt": "summary.txt",
    "overlay": "overlay.mp4",
    "overlay.mp4": "overlay.mp4",
    "track": "track.csv",
    "track.csv": "track.csv",
}
PIPELINE_TRACK_ARTIFACT = re.compile(r"^track-(\d+)(?:\.csv)?$")


class _ChunkedBodyLimitMiddleware:
    """Reject over-limit chunked JSON requests that omit Content-Length.

    Requests with a declared Content-Length are checked in the HTTP middleware
    below. Upload endpoints enforce their own streaming limits and are
    exempted here.
    """

    def __init__(self, app: Any, max_bytes: Any) -> None:
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if (
            scope.get("type") != "http"
            or not str(scope.get("path", "")).startswith("/v1/")
            or str(scope.get("path", "")) in ("/v1/videos", "/v1/audio")
            or any(name.lower() == b"content-length" for name, _ in scope.get("headers", []))
        ):
            await self.app(scope, receive, send)
            return
        limit = self.max_bytes()
        chunks: list[bytes] = []
        total = 0
        while True:
            message = await receive()
            if message.get("type") == "http.disconnect":
                return
            body = message.get("body", b"")
            total += len(body)
            if total > limit:
                response = JSONResponse(
                    status_code=413,
                    content={
                        "error": {
                            "code": "request_too_large",
                            "message": f"request body exceeds {limit} bytes",
                        }
                    },
                )
                await response(scope, receive, send)
                return
            chunks.append(body)
            if not message.get("more_body", False):
                break
        payload = b"".join(chunks)
        delivered = False

        async def replay_receive() -> dict[str, Any]:
            nonlocal delivered
            if not delivered:
                delivered = True
                return {"type": "http.request", "body": payload, "more_body": False}
            message = await receive()
            if message.get("type") == "http.request":
                return {"type": "http.disconnect"}
            return message

        await self.app(scope, replay_receive, send)


def data_directory() -> Path:
    return configured_data_directory()


def _request_id(request: Request) -> str:
    for header in ("x-request-id", "x-correlation-id"):
        supplied = (request.headers.get(header) or "").strip()
        if supplied and REQUEST_ID_PATTERN.match(supplied):
            return supplied
    return uuid.uuid4().hex


def _security_headers(response: Any, request_id: str) -> None:
    response.headers.setdefault("X-Request-ID", request_id)
    response.headers.setdefault("X-Correlation-ID", request_id)
    response.headers.setdefault("X-Content-Type-Options", "nosniff")
    response.headers.setdefault("X-Frame-Options", "DENY")
    response.headers.setdefault("Referrer-Policy", "no-referrer")


def _context_request_id(request: Request) -> str:
    existing = getattr(request.state, "request_id", None)
    return existing if isinstance(existing, str) and existing else _request_id(request)


def _error_response(status_code: int, code: str, message: str, request_id: str, *, details: Any = None) -> JSONResponse:
    payload: dict[str, Any] = {"error": {"code": code, "message": message}}
    if details is not None:
        payload["error"]["details"] = details
    response = JSONResponse(status_code=status_code, content=payload)
    _security_headers(response, request_id)
    return response


def create_app(
    *,
    store: JobStore | None = None,
    world_store: WorldStore | None = None,
    knowledge_store: KnowledgeStore | None = None,
) -> FastAPI:
    @asynccontextmanager
    async def lifespan(application: FastAPI):
        try:
            yield
        finally:
            world_store_instance = getattr(application.state, "world_store", None)
            if world_store_instance is not None:
                world_store_instance.close()
            knowledge_store_instance = getattr(application.state, "knowledge_store", None)
            if knowledge_store_instance is not None:
                knowledge_store_instance.close()

    app = FastAPI(
        title="LensLab API",
        version=__version__,
        description=(
            "Evidence-backed motion analysis from tracked observations or video. "
            "Every numeric result is traceable to observations and method metadata."
        ),
        lifespan=lifespan,
    )
    app.state.store = store or JobStore()
    app.state.world_store = world_store or WorldStore()
    app.state.knowledge_store = knowledge_store or KnowledgeStore()
    app.state.metrics = {
        "requests_total": 0,
        "requests_by_status": {},
        "analyses_total": 0,
        "pipeline_total": 0,
        "pipeline_jobs_total": 0,
        "corrections_total": 0,
        "audio_uploads_total": 0,
        "video_lab_analyses_total": 0,
        "domain_analyses_total": 0,
        "model_comparisons_total": 0,
        "experiment_plans_total": 0,
        "experiment_validations_total": 0,
    }
    metrics_lock = threading.Lock()

    def increment_metric(name: str, amount: int = 1) -> None:
        with metrics_lock:
            app.state.metrics[name] = int(app.state.metrics.get(name, 0)) + amount

    def record_status(status_code: int) -> None:
        with metrics_lock:
            app.state.metrics["requests_total"] = int(app.state.metrics["requests_total"]) + 1
            statuses = app.state.metrics["requests_by_status"]
            key = str(status_code)
            statuses[key] = int(statuses.get(key, 0)) + 1

    def persist_knowledge_result(result: dict[str, Any], *, metadata: dict[str, Any] | None = None) -> dict[str, Any] | None:
        """Best-effort canonical knowledge persistence for a completed analysis."""
        try:
            return app.state.knowledge_store.save_result(
                result,
                metadata=metadata or {},
                include_raw_result=False,
            )
        except Exception as error:  # noqa: BLE001 - knowledge persistence is best-effort
            logger.warning("knowledge persistence skipped for %s: %s", result.get("analysis_id"), error)
            return None

    def persist_lab_result(result: dict[str, Any], parsed: dict[str, Any] | None = None) -> None:
        """Save the full Video Lab result so reopening history never re-runs AI/tracking."""
        try:
            request_payload = {
                "mode": (parsed or {}).get("mode", result.get("mode")),
                "bbox": list((parsed or {}).get("bbox") or []),
                "mass_kg": (parsed or {}).get("mass_kg"),
                "start_time_s": (parsed or {}).get("start_time_s", 0.0),
                "calibration": (parsed or {}).get("calibration"),
                "parameters": (parsed or {}).get("parameters") or {},
            }
            lab_store.save_analysis(result, request=request_payload)
        except Exception as error:  # noqa: BLE001 - persistence must not fail a live analysis
            logger.warning("video lab result persistence skipped for %s: %s", result.get("analysis_id"), error)

    def resolve_lab_thumbnail(analysis_id: str) -> Path | None:
        cached = lab_store.thumbnail_path(analysis_id)
        if cached.exists() and cached.stat().st_size > 0:
            return cached
        record = lab_store.load_analysis(analysis_id)
        if not record:
            return None
        video_id = record.get("video_id")
        if not video_id:
            return None
        result = load_video_record(str(video_id))
        if result is None:
            return None
        try:
            video_path = resolve_video_path(result, data_directory())
        except VideoLookupError:
            return None
        return lab_store.generate_thumbnail(video_path, analysis_id)

    def upload_root() -> Path:
        root = data_directory() / "videos"
        root.mkdir(parents=True, exist_ok=True)
        return root

    def receive_body_limit(request: Request) -> JSONResponse | None:
        # Binary upload endpoints enforce their own streaming byte limits.
        if request.url.path in ("/v1/videos", "/v1/audio"):
            return None
        length = request.headers.get("content-length")
        if not length:
            return None
        try:
            size = int(length)
        except ValueError:
            return None
        if size > max_request_bytes():
            return _error_response(
                413,
                "request_too_large",
                f"request body exceeds {max_request_bytes()} bytes",
                _context_request_id(request),
            )
        return None

    @app.middleware("http")
    async def request_context_middleware(request: Request, call_next):
        request_id = _request_id(request)
        request.state.request_id = request_id
        if (request.url.path.startswith("/v1/") and configured_api_key()):
            required = configured_api_key()
            supplied = (request.headers.get("x-api-key") or "").strip()
            if not supplied:
                authorization = (request.headers.get("authorization") or "").strip()
                if authorization.lower().startswith("bearer "):
                    supplied = authorization[7:].strip()
            if not supplied or not hmac.compare_digest(supplied, required):
                record_status(401)
                return _error_response(
                    401,
                    "unauthorized",
                    "missing or invalid X-API-Key header",
                    request_id,
                )
        limited = receive_body_limit(request)
        if limited is not None:
            record_status(limited.status_code)
            return limited
        started = time.perf_counter()
        try:
            response = await call_next(request)
        except Exception:  # noqa: BLE001 - uniform 500 envelope
            logger.exception("unhandled error request_id=%s path=%s", request_id, request.url.path)
            record_status(500)
            return _error_response(
                500, "internal_error", "internal server error", request_id
            )
        _security_headers(response, request_id)
        response.headers.setdefault("X-Response-Time-Ms", f"{(time.perf_counter() - started) * 1000.0:.2f}")
        record_status(response.status_code)
        return response

    @app.exception_handler(KernelError)
    async def kernel_error_handler(request: Request, error: KernelError) -> JSONResponse:
        return _error_response(422, "analysis_error", str(error), _context_request_id(request))

    @app.exception_handler(JobError)
    async def job_error_handler(request: Request, error: JobError) -> JSONResponse:
        return _error_response(404, "job_error", str(error), _context_request_id(request))

    async def envelope_from_http_error(request: Request, error: StarletteHTTPException) -> JSONResponse:
        detail = error.detail
        if isinstance(detail, str):
            # Routing failures carry a bare string ("Not Found"). Turn it into
            # the documented envelope and name the route that missed.
            content = {
                "error": {
                    "code": "http_error",
                    "message": f"{detail}: {request.method} {request.url.path}",
                }
            }
        elif isinstance(detail, dict) and "error" in detail:
            content = detail
        elif isinstance(detail, dict) and "code" in detail:
            content = {"error": detail}
        else:
            content = {"error": {"code": "http_error", "message": str(detail)}}
        response = JSONResponse(status_code=error.status_code, content=content)
        _security_headers(response, _context_request_id(request))
        return response

    @app.exception_handler(HTTPException)
    async def http_error_handler(request: Request, error: HTTPException) -> JSONResponse:
        return await envelope_from_http_error(request, error)

    # Routing failures (unknown path -> 404, unsupported method -> 405) raise
    # Starlette's base HTTPException, not FastAPI's subclass, so FastAPI's
    # default ``{"detail": ...}`` handler would answer them and break the
    # documented ``{"error": {code, message}}`` envelope. Register the same
    # envelope handler for the base class as well.
    @app.exception_handler(StarletteHTTPException)
    async def starlette_http_error_handler(request: Request, error: StarletteHTTPException) -> JSONResponse:
        return await envelope_from_http_error(request, error)

    @app.exception_handler(RequestValidationError)
    async def validation_error_handler(request: Request, error: RequestValidationError) -> JSONResponse:
        return _error_response(
            422,
            "invalid_request",
            "request validation failed",
            _context_request_id(request),
            details=json.loads(json.dumps(error.errors(), default=str)),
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

    @app.get("/livez")
    def livez() -> dict[str, str]:
        return {"status": "alive"}

    @app.get("/readyz")
    def readyz() -> JSONResponse:
        checks: dict[str, Any] = {}
        ready = True
        try:
            data_dir = data_directory()
            data_dir.mkdir(parents=True, exist_ok=True)
            checks["data_directory"] = {"path": str(data_dir), "writable": os.access(data_dir, os.W_OK)}
            ready = ready and bool(checks["data_directory"]["writable"])
        except OSError as error:
            checks["data_directory"] = {"ok": False, "error": str(error)}
            ready = False
        try:
            jobs_dir = app.state.store.directory
            jobs_dir.mkdir(parents=True, exist_ok=True)
            checks["jobs_directory"] = {"path": str(jobs_dir), "writable": os.access(jobs_dir, os.W_OK)}
            ready = ready and bool(checks["jobs_directory"]["writable"])
        except OSError as error:
            checks["jobs_directory"] = {"ok": False, "error": str(error)}
            ready = False
        binary = find_kernel_binary()
        checks["kernel_backend"] = "rust" if binary else "python_fallback"
        payload = {"status": "ready" if ready else "not_ready", "checks": checks}
        return JSONResponse(status_code=200 if ready else 503, content=payload)

    @app.get("/metrics")
    def metrics() -> PlainTextResponse:
        with metrics_lock:
            snapshot = dict(app.state.metrics)
            statuses = dict(snapshot.get("requests_by_status", {}))
        lines = [
            "# HELP lenslab_requests_total Total HTTP requests handled.",
            "# TYPE lenslab_requests_total counter",
            f"lenslab_requests_total {snapshot.get('requests_total', 0)}",
            "# HELP lenslab_analyses_total Synchronous analysis requests.",
            "# TYPE lenslab_analyses_total counter",
            f"lenslab_analyses_total {snapshot.get('analyses_total', 0)}",
            "# HELP lenslab_pipeline_total Synchronous pipeline requests.",
            "# TYPE lenslab_pipeline_total counter",
            f"lenslab_pipeline_total {snapshot.get('pipeline_total', 0)}",
            "# HELP lenslab_pipeline_jobs_total Pipeline jobs created.",
            "# TYPE lenslab_pipeline_jobs_total counter",
            f"lenslab_pipeline_jobs_total {snapshot.get('pipeline_jobs_total', 0)}",
            "# HELP lenslab_video_lab_analyses_total Video Lab selected-object analyses.",
            "# TYPE lenslab_video_lab_analyses_total counter",
            f"lenslab_video_lab_analyses_total {snapshot.get('video_lab_analyses_total', 0)}",
            "# HELP lenslab_domain_analyses_total Scientific domain analyses.",
            "# TYPE lenslab_domain_analyses_total counter",
            f"lenslab_domain_analyses_total {snapshot.get('domain_analyses_total', 0)}",
            "# HELP lenslab_model_comparisons_total Candidate model comparisons.",
            "# TYPE lenslab_model_comparisons_total counter",
            f"lenslab_model_comparisons_total {snapshot.get('model_comparisons_total', 0)}",
            "# HELP lenslab_experiment_plans_total Experiment planning requests.",
            "# TYPE lenslab_experiment_plans_total counter",
            f"lenslab_experiment_plans_total {snapshot.get('experiment_plans_total', 0)}",
            "# HELP lenslab_experiment_validations_total Prospective experiment validations.",
            "# TYPE lenslab_experiment_validations_total counter",
            f"lenslab_experiment_validations_total {snapshot.get('experiment_validations_total', 0)}",
        ]
        for status, count in sorted(statuses.items()):
            lines.append(f'lenslab_http_responses_total{{status="{status}"}} {count}')
        try:
            counts = app.state.store.counts()
            for status in ("queued", "running", "succeeded", "failed"):
                lines.append(f'lenslab_analysis_jobs{{status="{status}"}} {counts.get(status, 0)}')
            pipeline_counts = app.state.store.counts(kind="pipeline")
            for status in ("queued", "running", "succeeded", "failed"):
                lines.append(f'lenslab_pipeline_jobs{{status="{status}"}} {pipeline_counts.get(status, 0)}')
        except Exception:  # noqa: BLE001 - metrics must never fail the endpoint
            pass
        return PlainTextResponse("\n".join(lines) + "\n", media_type="text/plain; version=0.0.4; charset=utf-8")

    def align_attached_channel(payload: dict[str, Any], envelope: dict[str, Any]) -> tuple[dict[str, Any], list[str]]:
        channel = payload.get("align_channel")
        if channel is None:
            return envelope, []
        try:
            alignment, warnings = align_channel_spec(channel, envelope)
        except (ChannelError, TypeError, ValueError, AudioError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error
        updated = dict(envelope)
        updated["channel_alignment"] = alignment
        return updated, warnings

    def validated_analysis_id(payload: dict[str, Any], *, default: str | None = None) -> str:
        raw = payload.get("analysis_id")
        if raw is None or raw == "":
            return default if default is not None else uuid.uuid4().hex
        try:
            return require_safe_identifier(raw, "analysis_id")
        except ValueError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error

    def load_video_record(video_id: str) -> dict[str, Any] | None:
        if not is_safe_identifier(video_id):
            return None
        return load_video_record_from_disk(video_id, data_directory())

    def video_metadata_path(video_id: str) -> Path:
        return upload_root() / f"{require_safe_identifier(video_id, 'video_id')}.json"

    def resolve_video_path_for_request(input_spec: dict[str, Any]) -> Path:
        video_id = input_spec.get("video_id")
        if video_id:
            if not is_safe_identifier(str(video_id)):
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "video_not_found", "message": f"unknown video_id {video_id}"}},
                )
            record = load_video_record(str(video_id))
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
        try:
            return resolve_confined_path(str(path))
        except PermissionError as error:
            raise HTTPException(
                status_code=403,
                detail={"error": {"code": "path_not_allowed", "message": str(error)}},
            ) from error
        except FileNotFoundError as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "video_not_found", "message": str(error)}},
            ) from error

    def prepare_analysis_request(
        payload: Any,
        *,
        default_analysis_id: str | None = None,
        input_error_code: str = "analysis_error",
    ) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": input_error_code, "message": "request body must be a JSON object"}},
            )
        analysis_id = validated_analysis_id(payload, default=default_analysis_id)
        input_spec = payload.get("input")
        if not isinstance(input_spec, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": input_error_code, "message": "request requires an 'input' object"}},
            )
        request = {**payload, "analysis_id": analysis_id}
        input_type = input_spec.get("type", "csv")
        if input_type == "video":
            video_path = resolve_video_path_for_request(input_spec)
            request["input"] = {**input_spec, "path": str(video_path)}
        elif input_type == "csv" and input_spec.get("csv_text") is None and input_spec.get("path"):
            try:
                csv_path = resolve_confined_path(str(input_spec["path"]))
            except PermissionError as error:
                raise HTTPException(
                    status_code=403,
                    detail={"error": {"code": "path_not_allowed", "message": str(error)}},
                ) from error
            except FileNotFoundError as error:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "file_not_found", "message": str(error)}},
                ) from error
            request["input"] = {**input_spec, "path": str(csv_path)}
        return request

    def world_metadata_for_request(
        request: dict[str, Any], outcome: dict[str, Any]
    ) -> dict[str, Any]:
        metadata: dict[str, Any] = {
            "calibration": request.get("calibration"),
            "confidence_level": optional_number(request, "confidence_level", 0.95),
            "acceleration_significance": optional_number(request, "acceleration_significance", 0.05),
            "warnings": list(outcome.get("warnings", [])),
            "kernel_backend": outcome.get("progress", {}).get("kernel_backend"),
        }
        csv_text = outcome.get("observations_csv")
        if isinstance(csv_text, str):
            try:
                metadata["input_observations"] = parse_csv(csv_text)
            except KernelError:
                pass
        return metadata

    def run_now(payload: dict[str, Any]) -> dict[str, Any]:
        request = prepare_analysis_request(payload)
        analysis_id = request["analysis_id"]
        upload_dir = data_directory() / "scratch" / uuid.uuid4().hex
        upload_dir.mkdir(parents=True, exist_ok=True)
        try:
            outcome = execute_analysis(request, upload_dir, lambda stage: None)
            result, channel_warnings = align_attached_channel(payload, outcome["result"])
            warnings = outcome["warnings"] + channel_warnings
            if payload.get("persist_world", True):
                try:
                    app.state.world_store.save_analysis(
                        analysis_id,
                        result,
                        reason=str(payload.get("world_reason") or "analysis"),
                        metadata=world_metadata_for_request(request, outcome),
                    )
                except (WorldStoreError, WorldConflict, ValueError) as error:
                    warnings.append(f"world-state persistence skipped: {error}")
                    logger.warning("world persistence failed for %s: %s", analysis_id, error)
            increment_metric("analyses_total")
            return {
                "analysis_id": analysis_id,
                "schema_version": result.get("schema_version", RESULT_SCHEMA_VERSION),
                "warnings": warnings,
                "summary": summarize_result(result, warnings=warnings),
                "result": result,
                "progress": outcome.get("progress", {}),
            }
        finally:
            cleanup_directory(upload_dir)

    @app.post("/v1/analyses")
    def create_analysis(payload: dict[str, Any]) -> dict[str, Any]:
        return run_now(payload)

    def parse_pipeline_request(payload: Any, *, default_analysis_id: str | None = None) -> dict[str, Any]:
        from lenslab_pipeline.pipeline import OPENCV_TRACKER_METHODS, SUPPORTED_METHODS

        if not isinstance(payload, dict) or not isinstance(payload.get("input"), dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request requires an 'input' object"}},
            )
        analysis_id = validated_analysis_id(payload, default=default_analysis_id)
        video_spec = dict(payload["input"])
        if video_spec.get("type") not in (None, "video"):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "pipeline input must be a video"}},
            )
        video_path = resolve_video_path_for_request(video_spec)
        method = str(video_spec.get("method") or payload.get("method") or "auto")
        if method not in SUPPORTED_METHODS:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "invalid_request",
                        "message": f"unknown tracking method {method!r}; choose one of {', '.join(SUPPORTED_METHODS)}",
                    }
                },
            )
        region_raw = video_spec.get("region", payload.get("region"))
        region = None
        if region_raw is not None:
            if not isinstance(region_raw, (list, tuple)) or len(region_raw) != 4:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "region must be four fractions"}},
                )
            try:
                region = tuple(float(value) for value in region_raw)
            except (TypeError, ValueError) as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "region must be four fractions"}},
                ) from error
            if any(not math.isfinite(value) for value in region):
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "region fractions must be finite"}},
                )
        bbox_raw = video_spec.get("bbox", payload.get("bbox"))
        bbox = None
        if bbox_raw is not None:
            if not isinstance(bbox_raw, (list, tuple)) or len(bbox_raw) != 4:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "bbox must be [x, y, width, height]"}},
                )
            try:
                bbox = tuple(int(round(float(value))) for value in bbox_raw)
            except (TypeError, ValueError) as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "bbox must be [x, y, width, height]"}},
                ) from error
        tracking_options = video_spec.get("tracking", payload.get("tracking")) or None
        if tracking_options is not None and not isinstance(tracking_options, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "tracking options must be an object"}},
            )
        calibration = payload.get("calibration")
        if calibration is not None:
            if not isinstance(calibration, dict):
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "calibration must be an object"}},
                )
            try:
                calibration = _validate_calibration(calibration)
            except KernelError as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": str(error)}},
                ) from error
        max_objects = video_spec.get("max_objects", payload.get("max_objects", 1))
        if isinstance(max_objects, bool) or not isinstance(max_objects, int) or max_objects < 1:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "max_objects must be a positive integer"}},
            )
        if max_objects > 1 and method in OPENCV_TRACKER_METHODS:
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "invalid_request",
                        "message": f"method {method!r} is single-object only; use max_objects=1",
                    }
                },
            )
        try:
            segment_arcs = parse_bool(payload.get("segment_arcs", video_spec.get("segment_arcs")), True)
            render = parse_bool(payload.get("render", video_spec.get("render")), True)
        except ValueError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error
        return {
            "analysis_id": analysis_id,
            "video_path": video_path,
            "method": method,
            "region": region,
            "bbox": bbox,
            "tracking_options": tracking_options,
            "calibration": calibration,
            "max_objects": max_objects,
            "segment_arcs": segment_arcs,
            "render": render,
        }

    def pipeline_artifact_urls(prefix: str, paths: dict[str, Any] | None) -> dict[str, str]:
        if not paths:
            return {}
        return {
            str(key): f"{prefix}/artifacts/{key}"
            for key in sorted(paths.keys())
        }

    @app.post("/v1/pipeline")
    def run_pipeline_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        from lenslab_pipeline import run_pipeline

        parsed = parse_pipeline_request(payload)
        analysis_id = parsed["analysis_id"]
        output_dir = pipeline_directory(analysis_id)
        try:
            output = run_pipeline(
                parsed["video_path"],
                method=parsed["method"],
                region=parsed["region"],
                bbox=parsed["bbox"],
                tracking_options=parsed["tracking_options"],
                calibration=parsed["calibration"],
                segment_arcs=parsed["segment_arcs"],
                max_objects=parsed["max_objects"],
                output_dir=output_dir,
                render=parsed["render"],
                analysis_id=analysis_id,
            )
        except Exception as error:  # noqa: BLE001 - uniform error envelope
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "pipeline_error", "message": str(error)}},
            ) from error
        increment_metric("pipeline_total")
        artifact_urls = pipeline_artifact_urls(f"/v1/pipeline/{analysis_id}", output.paths)
        return {
            "analysis_id": analysis_id,
            "schema_version": 1,
            "report": output.summary,
            "derived": output.derived,
            "paths": output.paths,
            "artifact_urls": artifact_urls,
            "advice": output.result.get("advice"),
            "limitations": list(output.result.get("limitations", [])),
        }

    def pipeline_artifact_file(identifier: str, artifact: str) -> Path:
        try:
            require_safe_identifier(identifier, "analysis_id")
        except ValueError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error
        if not re.match(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$", artifact or ""):
            raise HTTPException(
                status_code=400,
                detail={"error": {"code": "invalid_artifact", "message": "invalid artifact name"}},
            )
        filename = PIPELINE_ARTIFACT_KEYS.get(artifact)
        if filename is None:
            match = PIPELINE_TRACK_ARTIFACT.match(artifact)
            if match:
                filename = f"track-{int(match.group(1))}.csv"
        if filename is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "artifact_not_found", "message": f"unknown artifact {artifact!r}"}},
            )
        directory = pipeline_directory(identifier).resolve()
        root = pipeline_root().resolve()
        if directory != root and root not in directory.parents:
            raise HTTPException(
                status_code=403,
                detail={"error": {"code": "path_not_allowed", "message": "invalid pipeline directory"}},
            )
        candidate = (directory / filename).resolve()
        if directory not in candidate.parents:
            raise HTTPException(
                status_code=403,
                detail={"error": {"code": "path_not_allowed", "message": "artifact path escaped output directory"}},
            )
        if not candidate.is_file():
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "artifact_not_found", "message": f"artifact {artifact!r} is not available"}},
            )
        return candidate

    def artifact_response(identifier: str, artifact: str) -> FileResponse:
        path = pipeline_artifact_file(identifier, artifact)
        media_type = {
            ".json": "application/json",
            ".txt": "text/plain; charset=utf-8",
            ".csv": "text/csv; charset=utf-8",
            ".mp4": "video/mp4",
        }.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(path, media_type=media_type, filename=path.name, content_disposition_type="inline")

    @app.get("/v1/pipeline/{analysis_id}")
    def get_pipeline_result(analysis_id: str):
        try:
            require_safe_identifier(analysis_id, "analysis_id")
        except ValueError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error
        path = pipeline_directory(analysis_id) / "result.json"
        if not path.is_file():
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "pipeline_not_found", "message": f"unknown analysis_id {analysis_id}"}},
            )
        return FileResponse(path, media_type="application/json", filename="result.json", content_disposition_type="inline")

    @app.get("/v1/pipeline/{analysis_id}/artifacts/{artifact}")
    def get_pipeline_artifact(analysis_id: str, artifact: str) -> FileResponse:
        return artifact_response(analysis_id, artifact)

    @app.delete("/v1/pipeline/{analysis_id}")
    def delete_pipeline_output(analysis_id: str) -> dict[str, Any]:
        try:
            directory = pipeline_directory(analysis_id)
        except ValueError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error
        if not directory.is_dir():
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "pipeline_not_found", "message": f"unknown analysis_id {analysis_id}"}},
            )
        shutil.rmtree(directory, ignore_errors=True)
        return {"deleted": True, "analysis_id": analysis_id}

    @app.post("/v1/pipeline-jobs", status_code=202)
    def create_pipeline_job(payload: dict[str, Any]) -> dict[str, Any]:
        from lenslab_pipeline import run_pipeline

        parsed = parse_pipeline_request(payload)
        input_spec = payload["input"]
        has_explicit_id = bool(payload.get("analysis_id"))
        request = {
            **payload,
            "analysis_id": parsed["analysis_id"] if has_explicit_id else None,
            "input": {**input_spec, "path": str(parsed["video_path"])},
        }
        record = app.state.store.create(request, kind="pipeline")
        analysis_id = parsed["analysis_id"] if has_explicit_id else record.id
        if not has_explicit_id:
            def set_pipeline_analysis_id(item: JobRecord) -> None:
                item.request["analysis_id"] = analysis_id
            app.state.store.update(record.id, mutate=set_pipeline_analysis_id)
        record_id = record.id

        def analyzer(_request: dict[str, Any], _upload_dir: Path, progress: Any) -> dict[str, Any]:
            output = run_pipeline(
                parsed["video_path"],
                method=parsed["method"],
                region=parsed["region"],
                bbox=parsed["bbox"],
                tracking_options=parsed["tracking_options"],
                calibration=parsed["calibration"],
                segment_arcs=parsed["segment_arcs"],
                max_objects=parsed["max_objects"],
                output_dir=pipeline_directory(record_id),
                render=parsed["render"],
                analysis_id=analysis_id,
                progress=progress,
            )
            return {
                "result": output.result,
                "warnings": [],
                "progress": {
                    "stage": "complete",
                    "analysis_id": analysis_id,
                    "artifact_keys": sorted(output.paths),
                },
            }

        increment_metric("pipeline_jobs_total")
        start_job_thread(app.state.store, record_id, analyzer)
        return job_payload(app.state.store.get(record_id))

    @app.get("/v1/pipeline-jobs")
    def list_pipeline_jobs(limit: int = 50, offset: int = 0, status: str | None = None) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        records = app.state.store.list(limit, offset=max(offset, 0), status=status, kind="pipeline")
        return {"jobs": [job_payload(record) for record in records]}

    @app.get("/v1/pipeline-jobs/{job_id}")
    def get_pipeline_job(job_id: str) -> dict[str, Any]:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "pipeline":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown pipeline job {job_id}"}},
            )
        return job_payload(record)

    @app.get("/v1/pipeline-jobs/{job_id}/result")
    def get_pipeline_job_result(job_id: str) -> JSONResponse:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "pipeline":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown pipeline job {job_id}"}},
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

    @app.get("/v1/pipeline-jobs/{job_id}/artifacts/{artifact}")
    def get_pipeline_job_artifact(job_id: str, artifact: str) -> FileResponse:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "pipeline":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown pipeline job {job_id}"}},
            )
        if record.status != "succeeded" or record.result is None:
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "result_not_ready", "message": f"job {job_id} is {record.status}"}},
            )
        return artifact_response(job_id, artifact)

    @app.delete("/v1/pipeline-jobs/{job_id}")
    def delete_pipeline_job(job_id: str) -> dict[str, Any]:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "pipeline":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown pipeline job {job_id}"}},
            )
        if record.status in ("queued", "running"):
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "job_running", "message": f"job {job_id} is {record.status}"}},
            )
        app.state.store.delete(job_id)
        shutil.rmtree(pipeline_directory(job_id), ignore_errors=True)
        return {"deleted": True, "job_id": job_id}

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
        if record is None or record.kind != "analysis":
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
        if record is None or record.kind != "analysis":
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
        request = prepare_analysis_request(payload, input_error_code="invalid_request")
        if not payload.get("analysis_id"):
            # Defer the default id until the job record exists so it matches the job id.
            request["analysis_id"] = None
        record = app.state.store.create(request)
        analysis_id = request.get("analysis_id")
        if not analysis_id:
            analysis_id = record.id
            def set_analysis_id(item: JobRecord) -> None:
                item.request["analysis_id"] = analysis_id
            app.state.store.update(record.id, mutate=set_analysis_id)

        def analyze_and_persist(
            stored_request: dict[str, Any],
            upload_dir: Path,
            progress: Any,
        ) -> dict[str, Any]:
            outcome = analyze_request(stored_request, upload_dir, progress)
            if stored_request.get("persist_world", True):
                try:
                    app.state.world_store.save_analysis(
                        str(stored_request.get("analysis_id") or analysis_id),
                        outcome["result"],
                        reason="analysis_job",
                        metadata=world_metadata_for_request(stored_request, outcome),
                    )
                except (WorldStoreError, WorldConflict, ValueError) as error:
                    outcome["warnings"] = list(outcome.get("warnings", [])) + [
                        f"world-state persistence skipped: {error}"
                    ]
                    logger.warning("world persistence failed for job %s: %s", record.id, error)
            return outcome

        start_job_thread(app.state.store, record.id, analyze_and_persist)
        return job_payload(app.state.store.get(record.id))

    def job_payload(record: Any) -> dict[str, Any] | None:
        if record is None:
            return None
        payload = record.to_dict()
        if record.kind == "pipeline":
            payload["result_url"] = f"/v1/pipeline-jobs/{record.id}/result"
            result = record.result if isinstance(record.result, dict) else {}
            payload["artifact_urls"] = {
                str(key): f"/v1/pipeline-jobs/{record.id}/artifacts/{key}"
                for key in sorted((result.get("paths") or {}).keys())
            } if record.status == "succeeded" else {}
        elif record.kind == "video_lab":
            payload["result_url"] = f"/v1/lab/jobs/{record.id}/result"
        else:
            payload["result_url"] = f"/v1/analysis-jobs/{record.id}/result"
        return payload

    @app.get("/v1/analysis-jobs")
    def list_jobs(
        limit: int = 50,
        offset: int = 0,
        status: str | None = None,
        kind: str | None = None,
    ) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        selected_kind = "analysis" if kind is None else kind
        if selected_kind not in ("analysis", "pipeline"):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "kind must be analysis or pipeline"}},
            )
        records = app.state.store.list(limit, offset=max(offset, 0), status=status, kind=selected_kind)
        return {"jobs": [job_payload(record) for record in records]}

    @app.get("/v1/analysis-jobs/{job_id}")
    def get_job(job_id: str) -> dict[str, Any]:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "analysis":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown job {job_id}"}},
            )
        return job_payload(record)

    @app.get("/v1/analysis-jobs/{job_id}/result")
    def get_job_result(job_id: str) -> JSONResponse:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "analysis":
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

    @app.delete("/v1/analysis-jobs/{job_id}")
    def delete_analysis_job(job_id: str) -> dict[str, Any]:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "analysis":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown job {job_id}"}},
            )
        if record.status in ("queued", "running"):
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "job_running", "message": f"job {job_id} is {record.status}"}},
            )
        app.state.store.delete(job_id)
        return {"deleted": True, "job_id": job_id}

    @app.post("/v1/videos", status_code=201)
    async def upload_video(file: UploadFile = File(...)) -> dict[str, Any]:
        root = upload_root()
        video_id = uuid.uuid4().hex
        filename = Path(file.filename or "video").name or "video"
        suffix = safe_video_storage_suffix(filename)
        destination = root / f"{video_id}{suffix}"
        limit = max_upload_bytes()
        size = 0
        try:
            with destination.open("wb") as output:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        output.close()
                        destination.unlink(missing_ok=True)
                        raise HTTPException(
                            status_code=413,
                            detail={
                                "error": {
                                    "code": "video_too_large",
                                    "message": f"upload exceeds {limit} bytes",
                                }
                            },
                        )
                    output.write(chunk)
        finally:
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
            "uploaded_at": time.time(),
            "size_bytes": size,
            **{key: value for key, value in metadata.items() if key not in ("path", "filename", "size_bytes")},
        }
        atomic_write_text(video_metadata_path(video_id), json.dumps(record, indent=2))
        return record

    @app.get("/v1/videos")
    def list_videos(limit: int = 50, offset: int = 0) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        offset = max(offset, 0)
        records: list[dict[str, Any]] = []
        root = upload_root()
        for path in root.glob("*.json"):
            record = load_video_record(path.stem)
            if record is not None:
                records.append(record)
        records.sort(
            key=lambda item: float(item.get("uploaded_at") or 0.0),
            reverse=True,
        )
        return {
            "schema_version": 1,
            "count": len(records),
            "videos": records[offset: offset + limit],
        }

    @app.get("/v1/videos/{video_id}")
    def get_video(video_id: str) -> dict[str, Any]:
        record = load_video_record(video_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "video_not_found", "message": f"unknown video_id {video_id}"}},
            )
        return record

    @app.get("/v1/videos/{video_id}/file")
    def get_video_file(video_id: str) -> FileResponse:
        record = load_video_record(video_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "video_not_found", "message": f"unknown video_id {video_id}"}},
            )
        try:
            path = resolve_video_path(record, data_directory())
        except VideoLookupError as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "video_not_found", "message": str(error)}},
            ) from error
        media_type = {
            ".mp4": "video/mp4",
            ".m4v": "video/mp4",
            ".mov": "video/quicktime",
            ".avi": "video/x-msvideo",
            ".mkv": "video/x-matroska",
            ".webm": "video/webm",
        }.get(path.suffix.lower(), "application/octet-stream")
        return FileResponse(
            path,
            media_type=media_type,
            filename=record.get("original_filename") or path.name,
            content_disposition_type="inline",
        )

    @app.get("/v1/videos/{video_id}/thumbnail")
    def get_video_thumbnail(video_id: str) -> FileResponse:
        record = load_video_record(video_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "video_not_found", "message": f"unknown video_id {video_id}"}},
            )
        try:
            path = resolve_video_path(record, data_directory())
        except VideoLookupError as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "video_not_found", "message": str(error)}},
            ) from error
        thumb = lab_store.generate_thumbnail(path, f"video-{video_id}")
        if thumb is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "thumbnail_unavailable", "message": "thumbnail could not be generated"}},
            )
        return FileResponse(thumb, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})

    @app.delete("/v1/videos/{video_id}")
    def delete_video(video_id: str) -> dict[str, Any]:
        record = load_video_record(video_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "video_not_found", "message": f"unknown video_id {video_id}"}},
            )
        try:
            path = resolve_video_path(record, data_directory())
            path.unlink(missing_ok=True)
        except VideoLookupError:
            pass
        try:
            video_metadata_path(video_id).unlink(missing_ok=True)
        except ValueError:
            pass
        return {"deleted": True, "video_id": video_id}

    # ------------------------------------------------------------------
    # Audio-channel upload and envelope endpoints (second modality).
    # ------------------------------------------------------------------
    @app.post("/v1/audio", status_code=201)
    async def upload_audio(file: UploadFile = File(...)) -> dict[str, Any]:
        audio_id = uuid.uuid4().hex
        filename = Path(file.filename or "audio.wav").name or "audio.wav"
        destination = audio_directory() / f"{audio_id}.wav"
        limit = max_audio_bytes()
        size = 0
        try:
            with destination.open("wb") as output:
                while True:
                    chunk = await file.read(1024 * 1024)
                    if not chunk:
                        break
                    size += len(chunk)
                    if size > limit:
                        output.close()
                        destination.unlink(missing_ok=True)
                        raise HTTPException(
                            status_code=413,
                            detail={
                                "error": {
                                    "code": "audio_too_large",
                                    "message": f"audio upload exceeds {limit} bytes",
                                }
                            },
                        )
                    output.write(chunk)
        finally:
            await file.close()
        if size == 0:
            destination.unlink(missing_ok=True)
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "empty_audio", "message": "uploaded audio file is empty"}},
            )
        try:
            metadata = probe_wav(destination)
        except AudioError as error:
            destination.unlink(missing_ok=True)
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "undecodable_audio", "message": str(error)}},
            ) from error
        record = write_audio_metadata(audio_id, metadata, filename)
        increment_metric("audio_uploads_total")
        return record

    @app.get("/v1/audio")
    def list_audio(limit: int = 50, offset: int = 0) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        offset = max(offset, 0)
        records = list_audio_records()
        return {
            "schema_version": 1,
            "count": len(records),
            "audio": records[offset: offset + limit],
        }

    @app.get("/v1/audio/{audio_id}")
    def get_audio(audio_id: str) -> dict[str, Any]:
        record = load_audio_record(audio_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "audio_not_found", "message": f"unknown audio_id {audio_id}"}},
            )
        return record

    @app.get("/v1/audio/{audio_id}/envelope")
    def get_audio_envelope(
        audio_id: str,
        window_s: float = 0.02,
        hop_s: float | None = None,
        max_points: int = 20000,
    ) -> dict[str, Any]:
        record = load_audio_record(audio_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "audio_not_found", "message": f"unknown audio_id {audio_id}"}},
            )
        try:
            path = resolve_audio_path(record)
            metadata, series = wav_envelope(
                path,
                window_s=window_s,
                hop_s=hop_s,
                max_points=max(10, min(max_points, 100000)),
            )
        except AudioLookupError as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "audio_not_found", "message": str(error)}},
            ) from error
        except (AudioError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "audio_error", "message": str(error)}},
            ) from error
        return {
            "schema_version": 1,
            "audio_id": audio_id,
            "metadata": metadata,
            "series": series,
        }

    @app.delete("/v1/audio/{audio_id}")
    def delete_audio(audio_id: str) -> dict[str, Any]:
        if not delete_audio_record(audio_id):
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "audio_not_found", "message": f"unknown audio_id {audio_id}"}},
            )
        return {"deleted": True, "audio_id": audio_id}

    # ------------------------------------------------------------------
    # Cross-channel alignment and fusion endpoints.
    # ------------------------------------------------------------------
    def envelope_from_fusion_payload(payload: dict[str, Any]) -> dict[str, Any]:
        envelope = payload.get("result")
        if envelope is None and isinstance(payload.get("analysis_id"), str):
            envelope = world_or_404(str(payload["analysis_id"]))["result"]
        if envelope is None and isinstance(payload.get("world_model"), dict):
            envelope = payload
        if not isinstance(envelope, dict):
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "invalid_request",
                        "message": "request requires a result envelope or analysis_id",
                    }
                },
            )
        return envelope

    @app.post("/v1/channels/align")
    def align_channel_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        envelope = envelope_from_fusion_payload(payload)
        channel = payload.get("align_channel", payload.get("channel"))
        try:
            alignment, warnings = align_channel_spec(channel, envelope)
        except (ChannelError, TypeError, ValueError, AudioError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error
        return {"schema_version": 1, "analysis_id": envelope.get("analysis_id"),
                "alignment": alignment, "warnings": warnings}

    @app.post("/v1/channels/fuse")
    def fuse_channel_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        envelope = envelope_from_fusion_payload(payload)
        channel = payload.get("channel")
        try:
            name, series, source = resolve_channel_for_fusion(channel)
        except (ChannelError, AudioError, OSError, TypeError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error
        options = dict(payload.get("parameters") or {}) if isinstance(payload.get("parameters"), dict) else {}
        for key in (
            "max_skew_s", "tolerance_s", "onset_threshold_fraction",
            "min_onset_separation_s", "min_prominence_fraction", "interpolation",
            "clock_offset_s", "estimate_offset", "max_abs_offset_s", "offset_step_s",
        ):
            if key in payload:
                options[key] = payload[key]
            elif isinstance(channel, dict) and key in channel and key not in options:
                options[key] = channel[key]
        try:
            report = fuse_events(envelope, series, name=name, **options)
        except (FusionError, TypeError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "fusion_error", "message": str(error)}},
            ) from error
        report["channel"]["source"] = source
        return report

    # ------------------------------------------------------------------
    # World-state store, revisions, corrections, queries, advice.
    # ------------------------------------------------------------------
    def world_or_404(analysis_id: str) -> dict[str, Any]:
        try:
            return app.state.world_store.get_analysis(analysis_id)
        except WorldNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "world_not_found", "message": str(error)}},
            ) from error

    @app.post("/v1/worlds")
    def save_world(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        envelope = payload.get("result")
        if not isinstance(envelope, dict):
            envelope = payload if isinstance(payload.get("world_model"), dict) else None
        if envelope is None:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request requires a v3 result envelope"}},
            )
        analysis_id = envelope.get("analysis_id")
        if not isinstance(analysis_id, str) or not analysis_id.strip():
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "result envelope requires analysis_id"}},
            )
        metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        try:
            return app.state.world_store.save_analysis(
                analysis_id,
                envelope,
                reason=str(payload.get("reason") or "imported"),
                metadata=metadata,
                source="api",
            )
        except WorldConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "world_conflict", "message": str(error)}},
            ) from error
        except (WorldStoreError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "world_error", "message": str(error)}},
            ) from error

    @app.get("/v1/worlds")
    def list_worlds(limit: int = 50, offset: int = 0) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        offset = max(offset, 0)
        worlds = app.state.world_store.list_analyses(limit, offset)
        return {
            "schema_version": 1,
            "store_schema_version": app.state.world_store.schema_version,
            "count": len(worlds),
            "worlds": worlds,
        }

    @app.get("/v1/worlds/{analysis_id}")
    def get_world(analysis_id: str) -> dict[str, Any]:
        return world_or_404(analysis_id)

    @app.delete("/v1/worlds/{analysis_id}")
    def delete_world(analysis_id: str) -> dict[str, Any]:
        if not app.state.world_store.delete_analysis(analysis_id):
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "world_not_found", "message": f"unknown world {analysis_id!r}"}},
            )
        return {"deleted": True, "analysis_id": analysis_id}

    @app.get("/v1/worlds/{analysis_id}/entities")
    def world_entities_endpoint(analysis_id: str) -> dict[str, Any]:
        try:
            entities = app.state.world_store.world_entities(analysis_id)
        except WorldNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "world_not_found", "message": str(error)}},
            ) from error
        return {
            "schema_version": 1,
            "analysis_id": analysis_id,
            "count": len(entities),
            "entities": entities,
        }

    @app.post("/v1/worlds/{analysis_id}/entities/resolve")
    def resolve_world_entities_endpoint(analysis_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        mappings = payload.get("mappings") if isinstance(payload, dict) else None
        try:
            return app.state.world_store.register_world_entities(analysis_id, mappings)
        except WorldNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "world_or_entity_not_found", "message": str(error)}},
            ) from error
        except WorldConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "entity_conflict", "message": str(error)}},
            ) from error
        except (WorldStoreError, ValueError, TypeError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "entity_error", "message": str(error)}},
            ) from error

    @app.get("/v1/worlds/{analysis_id}/graph")
    def world_graph_endpoint(analysis_id: str, revision: int | None = None) -> dict[str, Any]:
        try:
            if revision is not None:
                envelope = app.state.world_store.get_revision(
                    analysis_id, revision, include_result=True
                )["result"]
            else:
                envelope = world_or_404(analysis_id)["result"]
        except WorldNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "world_not_found", "message": str(error)}},
            ) from error
        graph = build_world_graph(envelope)
        return {
            **graph,
            "analysis_id": analysis_id,
            "revision": revision,
        }

    @app.get("/v1/worlds/{analysis_id}/revisions")
    def world_revisions(analysis_id: str) -> dict[str, Any]:
        try:
            revisions = app.state.world_store.list_revisions(analysis_id)
        except WorldNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "world_not_found", "message": str(error)}},
            ) from error
        return {"schema_version": 1, "analysis_id": analysis_id, "revisions": revisions}

    @app.get("/v1/worlds/{analysis_id}/revisions/{revision}")
    def world_revision(analysis_id: str, revision: int) -> dict[str, Any]:
        try:
            return app.state.world_store.get_revision(analysis_id, revision, include_result=True)
        except WorldNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "revision_not_found", "message": str(error)}},
            ) from error

    # ------------------------------------------------------------------
    # Entity-resolution catalog (cross-world canonical entities and aliases).
    # ------------------------------------------------------------------
    @app.get("/v1/entities")
    def list_entities(limit: int = 100, offset: int = 0) -> dict[str, Any]:
        limit = max(1, min(limit, 500))
        offset = max(offset, 0)
        entities = app.state.world_store.list_entities(limit, offset)
        return {"schema_version": 1, "count": len(entities), "entities": entities}

    @app.post("/v1/entities", status_code=201)
    def create_entity(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "entity_error", "message": "request body must be a JSON object"}},
            )
        try:
            entity = app.state.world_store.upsert_entity(
                payload.get("canonical_id"),
                entity_type=str(payload.get("entity_type") or "entity"),
                label=payload.get("label"),
                aliases=payload.get("aliases"),
                metadata=payload.get("metadata"),
                source="api",
            )
        except WorldConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "entity_conflict", "message": str(error)}},
            ) from error
        except (ValueError, TypeError, WorldStoreError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "entity_error", "message": str(error)}},
            ) from error
        return entity

    @app.post("/v1/entities/resolve")
    def resolve_entity_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        reference = payload.get("reference") if isinstance(payload, dict) else None
        try:
            return app.state.world_store.resolve_entity(reference)
        except (WorldNotFound, ValueError) as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "entity_not_found", "message": str(error)}},
            ) from error

    @app.get("/v1/entities/{canonical_id}")
    def get_entity_endpoint(canonical_id: str) -> dict[str, Any]:
        try:
            return app.state.world_store.get_entity(canonical_id)
        except WorldNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "entity_not_found", "message": str(error)}},
            ) from error

    @app.patch("/v1/entities/{canonical_id}")
    def update_entity_endpoint(canonical_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        try:
            return app.state.world_store.update_entity(canonical_id, payload)
        except WorldNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "entity_not_found", "message": str(error)}},
            ) from error
        except WorldConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "entity_conflict", "message": str(error)}},
            ) from error
        except (ValueError, TypeError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "entity_error", "message": str(error)}},
            ) from error

    @app.delete("/v1/entities/{canonical_id}")
    def delete_entity_endpoint(canonical_id: str) -> dict[str, Any]:
        if not app.state.world_store.delete_entity(canonical_id):
            raise HTTPException(
                status_code=404,
                detail={
                    "error": {
                        "code": "entity_not_found",
                        "message": f"unknown entity {canonical_id!r}",
                    }
                },
            )
        return {"deleted": True, "canonical_id": canonical_id}

    @app.post("/v1/worlds/{analysis_id}/corrections")
    def correct_world(analysis_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        record = world_or_404(analysis_id)
        correction = payload.get("correction", payload) if isinstance(payload, dict) else payload
        reason = payload.get("reason") if isinstance(payload, dict) and payload.get("reason") else None
        try:
            new_result, new_metadata, changes = apply_correction(
                record["result"],
                correction,
                metadata=record.get("metadata"),
                use_rust=True,
            )
            saved = app.state.world_store.save_analysis(
                analysis_id,
                new_result,
                reason=str(reason or f"correction:{correction.get('kind') or correction.get('type')}"),
                metadata=new_metadata,
                changes=changes,
                source=record.get("source"),
            )
        except CorrectionError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "correction_error", "message": str(error)}},
            ) from error
        except WorldConflict as error:
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "world_conflict", "message": str(error)}},
            ) from error
        except (WorldStoreError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "world_error", "message": str(error)}},
            ) from error
        increment_metric("corrections_total")
        return saved

    @app.post("/v1/worlds/{analysis_id}/query")
    def query_world_endpoint(analysis_id: str, payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        revision = payload.get("revision")
        try:
            if revision is not None:
                record = app.state.world_store.get_revision(analysis_id, int(revision), include_result=True)
                envelope = record["result"]
            else:
                envelope = world_or_404(analysis_id)["result"]
        except WorldNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "world_not_found", "message": str(error)}},
            ) from error
        query = {key: value for key, value in payload.items() if key != "revision"}
        try:
            return query_world(envelope, query)
        except (TypeError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error

    @app.get("/v1/worlds/{analysis_id}/advice")
    def world_advice(analysis_id: str) -> dict[str, Any]:
        record = world_or_404(analysis_id)
        return build_advice(record["result"])

    @app.get("/v1/worlds/{analysis_id}/uncertainty-budget")
    def world_uncertainty_budget(
        analysis_id: str,
        calibration_relative_uncertainty: float = 0.0,
        timing_uncertainty_s: float = 0.0,
        tracking_position_uncertainty: float = 0.0,
        tracking_correlation_time_s: float = 0.0,
        confidence_level: float = 0.95,
    ) -> dict[str, Any]:
        record = world_or_404(analysis_id)
        try:
            return propagate_error_budget(
                record["result"],
                calibration_relative_uncertainty=calibration_relative_uncertainty,
                timing_uncertainty_s=timing_uncertainty_s,
                tracking_position_uncertainty=tracking_position_uncertainty,
                tracking_correlation_time_s=tracking_correlation_time_s,
                confidence_level=confidence_level,
            )
        except UncertaintyError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "uncertainty_error", "message": str(error)}},
            ) from error

    @app.post("/v1/uncertainties/propagate")
    def uncertainty_propagate(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        envelope = payload.get("result")
        if envelope is None and isinstance(payload.get("analysis_id"), str):
            envelope = world_or_404(str(payload["analysis_id"]))["result"]
        if envelope is None and isinstance(payload.get("world_model"), dict):
            envelope = payload
        if not isinstance(envelope, dict):
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "invalid_request",
                        "message": "uncertainty propagation requires a result envelope or analysis_id",
                    }
                },
            )
        uncertainty = payload.get("uncertainty")
        if uncertainty is not None and not isinstance(uncertainty, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "uncertainty must be an object"}},
            )
        source = uncertainty if isinstance(uncertainty, dict) else payload
        try:
            return propagate_error_budget(
                envelope,
                calibration_relative_uncertainty=source.get("calibration_relative_uncertainty", 0.0),
                timing_uncertainty_s=source.get("timing_uncertainty_s", 0.0),
                tracking_position_uncertainty=source.get("tracking_position_uncertainty", 0.0),
                tracking_correlation_time_s=source.get("tracking_correlation_time_s", 0.0),
                confidence_level=source.get("confidence_level", 0.95),
            )
        except UncertaintyError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "uncertainty_error", "message": str(error)}},
            ) from error

    @app.post("/v1/advice")
    def advice_endpoint(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        envelope = payload.get("result")
        if envelope is None and isinstance(payload.get("analysis_id"), str):
            envelope = world_or_404(str(payload["analysis_id"]))["result"]
        if envelope is None and isinstance(payload.get("world_model"), dict):
            envelope = payload
        if not isinstance(envelope, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "advice requires a result envelope or analysis_id"}},
            )
        try:
            return build_advice(
                envelope,
                timing=payload.get("timing") if isinstance(payload.get("timing"), dict) else None,
                calibration=payload.get("calibration") if isinstance(payload.get("calibration"), dict) else None,
            )
        except ValueError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": str(error)}},
            ) from error

    # ------------------------------------------------------------------
    # Candidate model comparison and experiment planning (Stages 6-7).
    # ------------------------------------------------------------------
    def resolve_domain_input_spec(input_spec: Any) -> dict[str, Any]:
        if not isinstance(input_spec, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request requires an 'input' object"}},
            )
        resolved = dict(input_spec)
        if resolved.get("type", "csv") == "csv" and resolved.get("csv_text") is None and resolved.get("path"):
            try:
                csv_path = resolve_confined_path(str(resolved["path"]))
            except PermissionError as error:
                raise HTTPException(
                    status_code=403,
                    detail={"error": {"code": "path_not_allowed", "message": str(error)}},
                ) from error
            except FileNotFoundError as error:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "file_not_found", "message": str(error)}},
                ) from error
            try:
                resolved["csv_text"] = csv_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "domain_error", "message": f"could not read CSV input: {error}"}},
                ) from error
        return resolved

    @app.post("/v1/models/compare")
    def compare_models_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        parameters = payload.get("parameters") or {}
        if not isinstance(parameters, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "parameters must be an object"}},
            )
        input_spec = resolve_domain_input_spec(payload.get("input"))
        try:
            x, y, _, _ = resolve_model_input(input_spec, parameters)
            result = compare_models(
                x, y,
                analysis_id=validated_analysis_id(payload),
                min_period=parameters.get("min_period"),
                max_period=parameters.get("max_period"),
                frequency_grid=int(parameters.get("frequency_grid", 800)),
            )
        except (ModelSelectionError, ValueError, TypeError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "model_selection_error", "message": str(error)}},
            ) from error
        increment_metric("model_comparisons_total")
        return result

    @app.post("/v1/experiments/plan")
    def plan_experiment_endpoint(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        envelope = None
        if isinstance(payload.get("result"), dict):
            envelope = payload["result"]
        elif isinstance(payload.get("world_model"), dict):
            envelope = payload
        elif (
            isinstance(payload.get("analysis_id"), str)
            and "existing_x" not in payload
            and "input" not in payload
            and payload.get("mode") is None
        ):
            envelope = world_or_404(str(payload["analysis_id"]))["result"]
        try:
            report = plan_from_payload(payload, envelope=envelope)
        except (ExperimentError, UncertaintyError, ModelSelectionError, TypeError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "experiment_planning_error", "message": str(error)}},
            ) from error
        increment_metric("experiment_plans_total")
        return report

    @app.post("/v1/experiments/validate")
    def validate_experiment_endpoint(payload: dict[str, Any] | None = None) -> dict[str, Any]:
        payload = payload if isinstance(payload, dict) else {}
        try:
            report = run_prospective_validation(
                model=str(payload.get("model") or "linear"),
                trials=payload_int(payload, "trials", 120),
                budget=payload_int(payload, "budget", 2),
                seed=payload_int(payload, "seed", 11),
                noise_sigma=payload_float(payload, "noise_sigma", 0.05),
            )
        except (ExperimentError, TypeError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "experiment_validation_error", "message": str(error)}},
            ) from error
        increment_metric("experiment_validations_total")
        return report

    # ------------------------------------------------------------------
    # Video Lab: user-selected region -> motion / growth / colour science.
    # ------------------------------------------------------------------
    def parse_video_lab_request(payload: Any, *, default_analysis_id: str | None = None) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        analysis_id = validated_analysis_id(payload, default=default_analysis_id)
        source = payload.get("input") if isinstance(payload.get("input"), dict) else payload
        video_id = source.get("video_id", payload.get("video_id"))
        if not video_id:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "video_id is required"}},
            )
        video_spec = {"type": "video", "video_id": str(video_id)}
        if source.get("path"):
            video_spec["path"] = source.get("path")
        video_path = resolve_video_path_for_request(video_spec)
        mode = str(source.get("mode", payload.get("mode", "motion"))).strip().lower()
        if mode not in ("motion", "growth", "color", "particles", "photometry"):
            raise HTTPException(
                status_code=422,
                detail={
                    "error": {
                        "code": "invalid_request",
                        "message": "mode must be motion, growth, color, particles, or photometry",
                    }
                },
            )
        bbox_raw = source.get("bbox", payload.get("bbox"))
        bbox: tuple[int, int, int, int] | None = None
        if bbox_raw is None:
            if mode != "particles":
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "bbox is required for this mode"}},
                )
        else:
            if not isinstance(bbox_raw, (list, tuple)) or len(bbox_raw) != 4:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "bbox must be [x, y, width, height]"}},
                )
            try:
                bbox = tuple(int(round(float(value))) for value in bbox_raw)
            except (TypeError, ValueError) as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "bbox values must be numeric"}},
                ) from error
            if any(value < 0 for value in bbox[:2]) or bbox[2] < 3 or bbox[3] < 3:
                raise HTTPException(
                    status_code=422,
                    detail={
                        "error": {
                            "code": "invalid_request",
                            "message": "bbox requires non-negative x/y and width/height of at least 3 px",
                        }
                    },
                )
        parameters_raw = source.get("parameters", payload.get("parameters"))
        if parameters_raw is not None and not isinstance(parameters_raw, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "parameters must be an object"}},
            )
        mass_raw = source.get("mass_kg", payload.get("mass_kg"))
        mass_kg: float | None = None
        if mass_raw is not None:
            try:
                mass_kg = float(mass_raw)
            except (TypeError, ValueError) as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "mass_kg must be a number"}},
                ) from error
            if not math.isfinite(mass_kg) or mass_kg <= 0.0:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "mass_kg must be positive"}},
                )
        start_time_raw = source.get("start_time_s", payload.get("start_time_s"))
        start_time_s = 0.0
        if start_time_raw is not None:
            try:
                start_time_s = float(start_time_raw)
            except (TypeError, ValueError) as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "start_time_s must be a number"}},
                ) from error
            if not math.isfinite(start_time_s) or start_time_s < 0.0:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "start_time_s must be non-negative"}},
                )
        calibration_raw = source.get("calibration", payload.get("calibration"))
        pixels_per_meter_raw = source.get("pixels_per_meter", payload.get("pixels_per_meter"))
        calibration: dict[str, float] | None = None
        if pixels_per_meter_raw is not None:
            try:
                pixels_per_meter = float(pixels_per_meter_raw)
            except (TypeError, ValueError) as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "pixels_per_meter must be a number"}},
                ) from error
            if not math.isfinite(pixels_per_meter) or pixels_per_meter <= 0.0:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "pixels_per_meter must be positive"}},
                )
            calibration = {
                "reference_px": pixels_per_meter,
                "reference_m": 1.0,
                "origin_x": 0.0,
                "origin_y": 0.0,
            }
        if calibration_raw is not None:
            try:
                calibration = _validate_calibration(calibration_raw)
            except KernelError as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": str(error)}},
                ) from error
        return {
            "analysis_id": analysis_id,
            "video_id": str(video_id),
            "video_path": video_path,
            "bbox": bbox,
            "mode": mode,
            "parameters": parameters_raw,
            "mass_kg": mass_kg,
            "calibration": calibration,
            "start_time_s": start_time_s,
        }

    @app.post("/v1/lab/context")
    def video_lab_context_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        from lenslab_pipeline.vision_context import estimate_observation_context

        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        source = payload.get("input") if isinstance(payload.get("input"), dict) else payload
        video_id = source.get("video_id", payload.get("video_id"))
        if not video_id:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "video_id is required"}},
            )
        video_spec = {"type": "video", "video_id": str(video_id)}
        if source.get("path") or payload.get("path"):
            video_spec["path"] = source.get("path") or payload.get("path")
        video_path = resolve_video_path_for_request(video_spec)
        bbox_raw = source.get("bbox", payload.get("bbox"))
        bbox: tuple[int, int, int, int] | None = None
        if bbox_raw is not None:
            if not isinstance(bbox_raw, (list, tuple)) or len(bbox_raw) != 4:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "bbox must be [x, y, width, height]"}},
                )
            try:
                bbox = tuple(int(round(float(value))) for value in bbox_raw)
            except (TypeError, ValueError) as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "invalid_request", "message": "bbox values must be numeric"}},
                ) from error
        try:
            start_time_s = float(source.get("start_time_s", payload.get("start_time_s", 0.0)) or 0.0)
        except (TypeError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "start_time_s must be a number"}},
            ) from error
        if not math.isfinite(start_time_s) or start_time_s < 0.0:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "start_time_s must be non-negative"}},
            )
        use_external_raw = source.get("use_external_vision", payload.get("use_external_vision"))
        use_external_vision = None if use_external_raw is None else bool(use_external_raw)
        cache_key = lab_store.context_cache_key(
            video_id=str(video_id),
            video_path=video_path,
            bbox=bbox,
            start_time_s=start_time_s,
            use_external_vision=use_external_vision,
        )
        cached = lab_store.load_cached_context(cache_key)
        if cached is not None:
            return {"video_id": str(video_id), "context": cached, "cached": True}
        try:
            context = estimate_observation_context(
                video_path,
                bbox=bbox,
                start_time_s=start_time_s,
                use_external_vision=use_external_vision,
            )
        except (OSError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "video_context_error", "message": str(error)}},
            ) from error
        lab_store.save_cached_context(cache_key, context)
        return {"video_id": str(video_id), "context": context, "cached": False}

    @app.post("/v1/lab/analyze")
    def video_lab_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        from lenslab_pipeline.video_lab import analyze_video_lab
        from lenslab_video import TrackingError

        parsed = parse_video_lab_request(payload)
        try:
            result = analyze_video_lab(
                parsed["video_path"],
                parsed["bbox"],
                mode=parsed["mode"],
                analysis_id=parsed["analysis_id"],
                video_id=parsed["video_id"],
                calibration=parsed["calibration"],
                mass_kg=parsed["mass_kg"],
                parameters=parsed["parameters"],
                start_time_s=parsed["start_time_s"],
            )
        except (TrackingError, VideoProbeError, KernelError, DomainError, ValueError, OSError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "video_lab_error", "message": str(error)}},
            ) from error
        increment_metric("video_lab_analyses_total")
        persist_knowledge_result(result, metadata={"source": "video_lab", "mode": parsed["mode"]})
        persist_lab_result(result, parsed)
        return result

    @app.post("/v1/lab/jobs", status_code=202)
    def create_video_lab_job(payload: dict[str, Any]) -> dict[str, Any]:
        from lenslab_pipeline.video_lab import analyze_video_lab

        parsed = parse_video_lab_request(payload)
        request_record = {
            "analysis_id": parsed["analysis_id"],
            "video_id": parsed["video_id"],
            "mode": parsed["mode"],
            "bbox": list(parsed["bbox"]) if parsed["bbox"] is not None else None,
            "mass_kg": parsed["mass_kg"],
            "start_time_s": parsed["start_time_s"],
            "parameters": parsed["parameters"] or {},
        }
        record = app.state.store.create(request_record, kind="video_lab")
        job_id = record.id

        def analyzer(_request: dict[str, Any], _upload_dir: Path, progress: Any) -> dict[str, Any]:
            result = analyze_video_lab(
                parsed["video_path"],
                parsed["bbox"],
                mode=parsed["mode"],
                analysis_id=parsed["analysis_id"],
                video_id=parsed["video_id"],
                calibration=parsed["calibration"],
                mass_kg=parsed["mass_kg"],
                parameters=parsed["parameters"],
                start_time_s=parsed["start_time_s"],
                progress=progress,
            )
            increment_metric("video_lab_analyses_total")
            persist_knowledge_result(result, metadata={"source": "video_lab_job", "mode": parsed["mode"]})
            persist_lab_result(result, parsed)
            return {
                "result": result,
                "warnings": list(result.get("warnings", [])),
                "progress": {"stage": "complete", "mode": parsed["mode"]},
            }

        start_job_thread(app.state.store, job_id, analyzer)
        return job_payload(app.state.store.get(job_id))

    @app.get("/v1/lab/jobs")
    def list_video_lab_jobs(limit: int = 50, offset: int = 0, status: str | None = None) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        records = app.state.store.list(limit, offset=max(offset, 0), status=status, kind="video_lab")
        return {"jobs": [job_payload(record) for record in records]}

    @app.get("/v1/lab/jobs/{job_id}")
    def get_video_lab_job(job_id: str) -> dict[str, Any]:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "video_lab":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown video lab job {job_id}"}},
            )
        return job_payload(record)

    @app.get("/v1/lab/jobs/{job_id}/result")
    def get_video_lab_job_result(job_id: str) -> JSONResponse:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "video_lab":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown video lab job {job_id}"}},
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

    @app.delete("/v1/lab/jobs/{job_id}")
    def delete_video_lab_job(job_id: str) -> dict[str, Any]:
        record = app.state.store.get(job_id)
        if record is None or record.kind != "video_lab":
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "job_not_found", "message": f"unknown video lab job {job_id}"}},
            )
        if record.status in ("queued", "running"):
            raise HTTPException(
                status_code=409,
                detail={"error": {"code": "job_running", "message": f"job {job_id} is {record.status}"}},
            )
        app.state.store.delete(job_id)
        return {"deleted": True, "job_id": job_id}

    @app.get("/v1/lab/analyses")
    def list_saved_lab_analyses(
        limit: int = 50,
        offset: int = 0,
        video_id: str | None = None,
        mode: str | None = None,
    ) -> dict[str, Any]:
        limit = max(1, min(limit, 200))
        offset = max(0, offset)
        items = lab_store.list_analyses(limit=limit, offset=offset, video_id=video_id, mode=mode)
        return {"schema_version": 1, "count": len(items), "analyses": items}

    @app.get("/v1/lab/analyses/{analysis_id}")
    def get_saved_lab_analysis(analysis_id: str) -> dict[str, Any]:
        record = lab_store.load_analysis(analysis_id)
        if record is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "analysis_not_found", "message": f"unknown saved analysis {analysis_id}"}},
            )
        return record

    @app.delete("/v1/lab/analyses/{analysis_id}")
    def delete_saved_lab_analysis(analysis_id: str) -> dict[str, Any]:
        if not lab_store.delete_analysis(analysis_id):
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "analysis_not_found", "message": f"unknown saved analysis {analysis_id}"}},
            )
        try:
            lab_store.thumbnail_path(analysis_id).unlink(missing_ok=True)
        except ValueError:
            pass
        return {"deleted": True, "analysis_id": analysis_id}

    @app.get("/v1/lab/analyses/{analysis_id}/thumbnail")
    def get_saved_lab_analysis_thumbnail(analysis_id: str) -> FileResponse:
        thumb = resolve_lab_thumbnail(analysis_id)
        if thumb is None:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "thumbnail_unavailable", "message": f"no thumbnail for analysis {analysis_id}"}},
            )
        return FileResponse(thumb, media_type="image/jpeg", headers={"Cache-Control": "public, max-age=3600"})

    @app.post("/v1/evidence/project")
    def project_evidence_endpoint(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        result = payload.get("result") if isinstance(payload.get("result"), dict) else payload
        try:
            projection = project_common_evidence(result)
        except ValueError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "evidence_projection_error", "message": str(error)}},
            ) from error
        return projection

    # ------------------------------------------------------------------
    # Canonical knowledge substrate: evidence, derivation DAG, claims.
    # ------------------------------------------------------------------
    def knowledge_or_404(analysis_id: str, *, include_result: bool = False) -> dict[str, Any]:
        try:
            return app.state.knowledge_store.get_record(analysis_id, include_result=include_result)
        except KnowledgeNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "knowledge_not_found", "message": str(error)}},
            ) from error

    @app.post("/v1/knowledge/records", status_code=201)
    def save_knowledge_record(payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        result = payload.get("result") if isinstance(payload.get("result"), dict) else payload
        metadata = payload.get("metadata") if isinstance(payload.get("metadata"), dict) else {}
        try:
            record = app.state.knowledge_store.save_result(
                result,
                analysis_id=payload.get("analysis_id"),
                metadata=metadata,
                include_raw_result=bool(payload.get("include_raw_result", False)),
            )
        except (KnowledgeStoreError, DerivationError, ValueError) as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "knowledge_error", "message": str(error)}},
            ) from error
        return record

    @app.get("/v1/knowledge/records")
    def list_knowledge_records(
        limit: int = 50,
        offset: int = 0,
        domain: str | None = None,
        source_kind: str | None = None,
    ) -> dict[str, Any]:
        records = app.state.knowledge_store.list_records(
            max(1, min(limit, 200)), max(0, offset), domain=domain, source_kind=source_kind
        )
        return {"schema_version": 1, "count": len(records), "records": records}

    @app.get("/v1/knowledge/records/{analysis_id}")
    def get_knowledge_record(analysis_id: str, include_result: bool = False) -> dict[str, Any]:
        return knowledge_or_404(analysis_id, include_result=include_result)

    @app.delete("/v1/knowledge/records/{analysis_id}")
    def delete_knowledge_record(analysis_id: str) -> dict[str, Any]:
        if not app.state.knowledge_store.delete_record(analysis_id):
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "knowledge_not_found", "message": f"unknown knowledge record {analysis_id!r}"}},
            )
        return {"deleted": True, "analysis_id": analysis_id}

    @app.get("/v1/knowledge/records/{analysis_id}/derivation")
    def get_knowledge_derivation(analysis_id: str) -> dict[str, Any]:
        try:
            return app.state.knowledge_store.get_derivation(analysis_id)
        except KnowledgeNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "knowledge_not_found", "message": str(error)}},
            ) from error

    @app.get("/v1/knowledge/records/{analysis_id}/derivation/nodes/{node_id:path}")
    def get_knowledge_derivation_node(analysis_id: str, node_id: str) -> dict[str, Any]:
        try:
            return app.state.knowledge_store.get_derivation_node(analysis_id, node_id)
        except KnowledgeNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "knowledge_not_found", "message": str(error)}},
            ) from error

    @app.post("/v1/knowledge/records/{analysis_id}/invalidate")
    def invalidate_knowledge_record(analysis_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict) or not isinstance(payload.get("node_id"), str):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "node_id is required"}},
            )
        try:
            return app.state.knowledge_store.invalidate_record(analysis_id, payload["node_id"])
        except KnowledgeNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "knowledge_not_found", "message": str(error)}},
            ) from error
        except KnowledgeStoreError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "knowledge_error", "message": str(error)}},
            ) from error

    @app.get("/v1/claims")
    def list_claims(
        limit: int = 100,
        offset: int = 0,
        status: str | None = None,
        domain: str | None = None,
        analysis_id: str | None = None,
        challenged: bool | None = None,
    ) -> dict[str, Any]:
        claims = app.state.knowledge_store.list_claims(
            max(1, min(limit, 500)),
            max(0, offset),
            status=status,
            domain=domain,
            analysis_id=analysis_id,
            challenged=challenged,
        )
        return {"schema_version": 1, "count": len(claims), "claims": claims}

    @app.get("/v1/claims/{claim_id}")
    def get_claim(claim_id: str) -> dict[str, Any]:
        try:
            claim = app.state.knowledge_store.get_claim(claim_id)
        except KnowledgeNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "claim_not_found", "message": str(error)}},
            ) from error
        return claim

    @app.post("/v1/claims/{claim_id}/challenges", status_code=201)
    def challenge_claim(claim_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        try:
            return app.state.knowledge_store.challenge_claim(claim_id, payload)
        except KnowledgeNotFound as error:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "claim_not_found", "message": str(error)}},
            ) from error
        except KnowledgeStoreError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "knowledge_error", "message": str(error)}},
            ) from error

    @app.get("/v1/ecosystem")
    def ecosystem_endpoint() -> dict[str, Any]:
        from .ecosystem import ecosystem_status
        from lenslab_3d import world3d_capabilities

        payload = ecosystem_status()
        payload["world3d"] = world3d_capabilities()
        return payload

    # ------------------------------------------------------------------
    # Scientific domain modules (chemistry, biology, physics, astronomy,
    # materials, earth, neuroscience; mechanics served by analyses/pipeline).
    # ------------------------------------------------------------------
    @app.get("/v1/domains")
    def list_domains() -> dict[str, Any]:
        return {"schema_version": 1, "domains": describe_domains()}

    @app.get("/v1/domains/{domain}")
    def get_domain(domain: str) -> dict[str, Any]:
        if domain not in OPERATIONS:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "domain_not_found", "message": f"unknown domain {domain!r}"}},
            )
        for entry in describe_domains():
            if entry["domain"] == domain:
                return {"schema_version": 1, **entry}
        raise HTTPException(status_code=404, detail={"error": {"code": "domain_not_found", "message": "unknown domain"}})

    @app.post("/v1/domains/{domain}/{operation}")
    def run_domain_analysis(domain: str, operation: str, payload: dict[str, Any]) -> dict[str, Any]:
        if domain not in OPERATIONS:
            raise HTTPException(
                status_code=404,
                detail={"error": {"code": "domain_not_found", "message": f"unknown domain {domain!r}"}},
            )
        if operation not in OPERATIONS[domain]:
            raise HTTPException(
                status_code=404,
                detail={
                    "error": {
                        "code": "operation_not_found",
                        "message": f"unknown operation {operation!r} for domain {domain!r}",
                    }
                },
            )
        if not isinstance(payload, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "request body must be a JSON object"}},
            )
        analysis_id = validated_analysis_id(payload)
        input_spec = payload.get("input")
        if not isinstance(input_spec, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "domain request requires an 'input' object"}},
            )
        input_spec = dict(input_spec)
        if input_spec.get("type", "csv") == "csv" and input_spec.get("csv_text") is None and input_spec.get("path"):
            try:
                csv_path = resolve_confined_path(str(input_spec["path"]))
            except PermissionError as error:
                raise HTTPException(
                    status_code=403,
                    detail={"error": {"code": "path_not_allowed", "message": str(error)}},
                ) from error
            except FileNotFoundError as error:
                raise HTTPException(
                    status_code=404,
                    detail={"error": {"code": "file_not_found", "message": str(error)}},
                ) from error
            try:
                input_spec["csv_text"] = csv_path.read_text(encoding="utf-8")
            except (OSError, UnicodeDecodeError) as error:
                raise HTTPException(
                    status_code=422,
                    detail={"error": {"code": "domain_error", "message": f"could not read CSV input: {error}"}},
                ) from error
        parameters = payload.get("parameters") or {}
        if not isinstance(parameters, dict):
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "invalid_request", "message": "parameters must be an object"}},
            )
        try:
            result = analyze_domain(
                domain,
                operation,
                input_spec=input_spec,
                parameters=parameters,
                analysis_id=analysis_id,
            )
        except DomainError as error:
            raise HTTPException(
                status_code=422,
                detail={"error": {"code": "domain_error", "message": str(error)}},
            ) from error
        from lenslab_graphs import build_domain_graphs

        result["graphs"] = build_domain_graphs(result)
        increment_metric("domain_analyses_total")
        persist_knowledge_result(result, metadata={"source": "domain_analysis", "domain": domain, "operation": operation})
        return result

    app.add_middleware(_ChunkedBodyLimitMiddleware, max_bytes=max_request_bytes)
    origins = cors_origins()
    if origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=origins,
            allow_credentials=False,
            allow_methods=["*"],
            allow_headers=["*"],
            expose_headers=["X-Request-ID", "X-Correlation-ID", "X-Response-Time-Ms"],
        )

    return app


def cleanup_directory(directory: Path) -> None:
    shutil.rmtree(directory, ignore_errors=True)


app = create_app()

__all__ = ["app", "create_app", "data_directory"]
