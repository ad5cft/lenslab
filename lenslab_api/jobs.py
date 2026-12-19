"""In-process analysis job store and worker for the LensLab API.

The store is intentionally simple and dependency-free: jobs are JSON files
under ``LENSLAB_JOBS_DIR`` (default: ``<repo>/var/jobs``). Each job runs the
video adapter and the measurement kernel in a background thread, updating
status atomically. This is suitable for a single-node backend; swapping it for
a durable queue later only requires preserving the job record contract.
"""

from __future__ import annotations

import json
import os
import shutil
import threading
import time
import uuid
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable

from .kernel import KernelError, run_kernel

JOB_SCHEMA_VERSION = 1
JOB_STATUSES = ("queued", "running", "succeeded", "failed")


class JobError(RuntimeError):
    """Invalid job request or state transition."""


def jobs_directory() -> Path:
    override = os.environ.get("LENSLAB_JOBS_DIR")
    if override:
        return Path(override)
    return Path(__file__).resolve().parent.parent / "var" / "jobs"


@dataclass
class JobRecord:
    id: str
    status: str
    created_at: float
    updated_at: float
    request: dict[str, Any]
    progress: dict[str, Any] = field(default_factory=dict)
    result: dict[str, Any] | None = None
    error: dict[str, Any] | None = None
    warnings: list[str] = field(default_factory=list)
    schema_version: int = JOB_SCHEMA_VERSION

    def to_dict(self) -> dict[str, Any]:
        return {
            "schema_version": self.schema_version,
            "id": self.id,
            "status": self.status,
            "created_at": self.created_at,
            "updated_at": self.updated_at,
            "request": self.request,
            "progress": self.progress,
            "result": self.result,
            "error": self.error,
            "warnings": self.warnings,
        }


class JobStore:
    """Thread-safe, file-backed job records."""

    def __init__(self, directory: Path | None = None):
        self.directory = directory or jobs_directory()
        self.directory.mkdir(parents=True, exist_ok=True)
        self._lock = threading.Lock()
        self._records: dict[str, JobRecord] = {}
        self._load_existing()

    def _load_existing(self) -> None:
        for path in sorted(self.directory.glob("*.json")):
            try:
                data = json.loads(path.read_text())
            except (OSError, json.JSONDecodeError):
                continue
            if not isinstance(data, dict) or "id" not in data:
                continue
            record = JobRecord(
                id=str(data["id"]),
                status=str(data.get("status", "failed")),
                created_at=float(data.get("created_at", 0.0)),
                updated_at=float(data.get("updated_at", 0.0)),
                request=dict(data.get("request", {})),
                progress=dict(data.get("progress", {})),
                result=data.get("result"),
                error=data.get("error"),
                warnings=list(data.get("warnings", [])),
            )
            # A job persisted as running/queued was interrupted by a restart.
            if record.status in ("queued", "running"):
                record.status = "failed"
                record.error = {
                    "code": "interrupted",
                    "message": "job was interrupted by a service restart",
                }
                self._persist(record)
            self._records[record.id] = record

    def _path(self, job_id: str) -> Path:
        return self.directory / f"{job_id}.json"

    def _persist(self, record: JobRecord) -> None:
        temporary = self._path(record.id).with_suffix(".json.tmp")
        temporary.write_text(json.dumps(record.to_dict(), indent=2))
        temporary.replace(self._path(record.id))

    def create(self, request: dict[str, Any], *, has_video: bool = False) -> JobRecord:
        now = time.time()
        job_id = uuid.uuid4().hex
        record = JobRecord(
            id=job_id,
            status="queued",
            created_at=now,
            updated_at=now,
            request=request,
        )
        with self._lock:
            self._records[job_id] = record
            upload_dir = self.directory / f"{job_id}.upload"
            upload_dir.mkdir(parents=True, exist_ok=True)
            _ = has_video
            self._persist(record)
        return record

    def upload_directory(self, job_id: str) -> Path:
        directory = self.directory / f"{job_id}.upload"
        directory.mkdir(parents=True, exist_ok=True)
        return directory

    def update(self, job_id: str, *, mutate: Callable[[JobRecord], None]) -> JobRecord:
        with self._lock:
            record = self._records.get(job_id)
            if record is None:
                raise JobError(f"job {job_id} does not exist")
            mutate(record)
            record.updated_at = time.time()
            self._persist(record)
            return record

    def get(self, job_id: str) -> JobRecord | None:
        with self._lock:
            return self._records.get(job_id)

    def list(self, limit: int = 50) -> list[JobRecord]:
        with self._lock:
            records = sorted(self._records.values(), key=lambda item: item.created_at, reverse=True)
        return records[:limit]

    def cleanup_uploads(self, job_id: str) -> None:
        directory = self.directory / f"{job_id}.upload"
        if directory.exists():
            shutil.rmtree(directory, ignore_errors=True)


def run_job(
    store: JobStore,
    job_id: str,
    *,
    analyzer: Callable[[dict[str, Any], Path, Callable[[dict[str, Any]], None]], dict[str, Any]],
) -> None:
    """Execute a queued job synchronously, updating store state as it runs."""
    def mark_running(record: JobRecord) -> None:
        record.status = "running"
        record.progress = {"stage": "starting"}
    store.update(job_id, mutate=mark_running)

    def progress(stage: dict[str, Any]) -> None:
        def mutate(record: JobRecord) -> None:
            record.progress = stage
        try:
            store.update(job_id, mutate=mutate)
        except JobError:
            pass

    try:
        record = store.get(job_id)
        if record is None:
            raise JobError(f"job {job_id} does not exist")
        upload_dir = store.upload_directory(job_id)
        payload = analyzer(record.request, upload_dir, progress)
        def mark_success(record: JobRecord) -> None:
            record.status = "succeeded"
            record.result = payload.get("result")
            record.warnings = list(payload.get("warnings", []))
            record.progress = payload.get("progress", {"stage": "complete"})
            record.error = None
        store.update(job_id, mutate=mark_success)
    except (JobError, KernelError, OSError, ValueError) as error:
        def mark_failed(record: JobRecord) -> None:
            record.status = "failed"
            record.error = {"code": type(error).__name__, "message": str(error)}
            record.progress = {"stage": "failed"}
        try:
            store.update(job_id, mutate=mark_failed)
        except JobError:
            pass
    finally:
        store.cleanup_uploads(job_id)


def start_job_thread(
    store: JobStore,
    job_id: str,
    analyzer: Callable[[dict[str, Any], Path, Callable[[dict[str, Any]], None]], dict[str, Any]],
) -> threading.Thread:
    thread = threading.Thread(
        target=run_job,
        args=(store, job_id),
        kwargs={"analyzer": analyzer},
        daemon=True,
        name=f"lenslab-job-{job_id[:8]}",
    )
    thread.start()
    return thread


def analyze_request(
    request: dict[str, Any],
    upload_dir: Path,
    progress: Callable[[dict[str, Any]], None],
    *,
    timing_analyzer: Callable[[list[float]], Any] | None = None,
) -> dict[str, Any]:
    """Default analyzer: read uploaded track CSV (or run video tracking) and analyze."""
    from .service import execute_analysis  # local import to avoid cycles

    outcome = execute_analysis(request, upload_dir, progress, timing_analyzer=timing_analyzer)
    channel = request.get("align_channel")
    if channel is not None:
        from lenslab_video.channels import ChannelError, align_channels

        if not isinstance(channel, dict):
            raise JobError("align_channel must be an object")
        timestamps = [
            float(item["timestamp_s"])
            for item in outcome["result"].get("world_model", {}).get("observations", [])
        ]
        try:
            aligned = align_channels(
                timestamps,
                channel.get("series"),
                name=str(channel.get("name", "sensor")),
                max_skew_s=float(channel.get("max_skew_s", 0.05)),
            )
        except (ChannelError, TypeError, ValueError) as error:
            raise JobError(str(error)) from error
        result = dict(outcome["result"])
        result["channel_alignment"] = aligned.to_dict()
        outcome["result"] = result
        outcome["warnings"] = list(outcome.get("warnings", [])) + list(aligned.warnings)
    return outcome


__all__ = [
    "JOB_STATUSES",
    "JOB_SCHEMA_VERSION",
    "JobError",
    "JobRecord",
    "JobStore",
    "analyze_request",
    "run_job",
    "start_job_thread",
    "run_kernel",
]
