"""SQLite-backed world-state store with immutable revisions.

Analyses normally remain self-contained v3 envelopes, but the long-term
LensLab world-state engine needs durable identity, revision history, and
user corrections that preserve the original evidence. This store keeps every
revision as an immutable JSON snapshot while tracking which revision is
current. It uses the standard library SQLite module so the deployment remains
single-node and dependency-light.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .config import data_directory, require_safe_identifier


class WorldStoreError(RuntimeError):
    """Base error for world-state persistence."""


class WorldNotFound(WorldStoreError):
    """The requested analysis or revision does not exist."""


class WorldConflict(WorldStoreError):
    """The requested world-state mutation conflicts with existing state."""


def world_database_path() -> Path:
    override = os.environ.get("LENSLAB_WORLD_DB")
    if override:
        path = Path(override)
    else:
        path = data_directory() / "worlds.sqlite3"
    path.parent.mkdir(parents=True, exist_ok=True)
    return path


class WorldStore:
    """Thread-safe SQLite store for result envelopes and their revisions."""

    def __init__(self, path: Path | str | None = None):
        self.path = Path(path) if path is not None else world_database_path()
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._lock = threading.RLock()
        self._closed = False
        self._connection = sqlite3.connect(
            str(self.path), check_same_thread=False, isolation_level=None
        )
        self._connection.row_factory = sqlite3.Row
        with self._lock:
            self._connection.execute("PRAGMA journal_mode=WAL")
            self._connection.execute("PRAGMA foreign_keys=ON")
            self._connection.executescript(
                """
                CREATE TABLE IF NOT EXISTS analyses (
                    analysis_id TEXT PRIMARY KEY,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    current_revision INTEGER NOT NULL,
                    source TEXT,
                    metadata TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS revisions (
                    analysis_id TEXT NOT NULL,
                    revision INTEGER NOT NULL,
                    created_at REAL NOT NULL,
                    reason TEXT NOT NULL,
                    parent_revision INTEGER,
                    result TEXT NOT NULL,
                    changes TEXT NOT NULL DEFAULT '[]',
                    metadata TEXT NOT NULL DEFAULT '{}',
                    PRIMARY KEY (analysis_id, revision),
                    FOREIGN KEY (analysis_id) REFERENCES analyses(analysis_id)
                        ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS revisions_analysis_idx
                    ON revisions(analysis_id, revision);
                """
            )

    def close(self) -> None:
        with self._lock:
            if self._closed:
                return
            self._connection.close()
            self._closed = True

    def __del__(self) -> None:  # pragma: no cover - best-effort cleanup
        try:
            self.close()
        except Exception:
            pass

    def _validate_result(self, analysis_id: str, result: Any) -> dict[str, Any]:
        if not isinstance(result, dict):
            raise WorldStoreError("result must be a JSON object")
        if result.get("schema_version") != 3:
            raise WorldStoreError("world store accepts v3 result envelopes only")
        if not isinstance(result.get("world_model"), dict):
            raise WorldStoreError("result must contain a world_model object")
        result_id = result.get("analysis_id")
        if not isinstance(result_id, str) or not result_id.strip():
            raise WorldStoreError("result analysis_id must be a non-empty string")
        if result_id != analysis_id:
            raise WorldConflict(
                f"result analysis_id {result_id!r} does not match world {analysis_id!r}"
            )
        return result

    def save_analysis(
        self,
        analysis_id: str,
        result: dict[str, Any],
        *,
        reason: str = "initial",
        metadata: dict[str, Any] | None = None,
        changes: list[dict[str, Any]] | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        require_safe_identifier(analysis_id, "analysis_id")
        self._validate_result(analysis_id, result)
        metadata = dict(metadata or {})
        changes = list(changes or [])
        now = time.time()
        result_text = json.dumps(result, separators=(",", ":"))
        metadata_text = json.dumps(metadata, separators=(",", ":"), default=str)
        changes_text = json.dumps(changes, separators=(",", ":"), default=str)
        with self._lock:
            row = self._connection.execute(
                "SELECT current_revision, source FROM analyses WHERE analysis_id = ?",
                (analysis_id,),
            ).fetchone()
            if row is None:
                revision = 0
                parent = None
                self._connection.execute(
                    "INSERT INTO analyses(analysis_id, created_at, updated_at, current_revision, source, metadata) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (analysis_id, now, now, revision, source, metadata_text),
                )
            else:
                revision = int(row["current_revision"]) + 1
                parent = int(row["current_revision"])
                self._connection.execute(
                    "UPDATE analyses SET updated_at = ?, current_revision = ?, "
                    "source = COALESCE(?, source), metadata = ? WHERE analysis_id = ?",
                    (now, revision, source, metadata_text, analysis_id),
                )
            self._connection.execute(
                "INSERT INTO revisions(analysis_id, revision, created_at, reason, parent_revision, "
                "result, changes, metadata) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    analysis_id, revision, now, reason, parent,
                    result_text, changes_text, metadata_text,
                ),
            )
        return self.get_revision(analysis_id, revision, include_result=True)

    def _row_to_revision(self, row: sqlite3.Row, *, include_result: bool) -> dict[str, Any]:
        payload: dict[str, Any] = {
            "analysis_id": row["analysis_id"],
            "revision": int(row["revision"]),
            "created_at": float(row["created_at"]),
            "reason": row["reason"],
            "parent_revision": row["parent_revision"],
            "changes": json.loads(row["changes"] or "[]"),
            "metadata": json.loads(row["metadata"] or "{}"),
        }
        if include_result:
            payload["result"] = json.loads(row["result"])
        return payload

    def get_analysis(self, analysis_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT analysis_id, created_at, updated_at, current_revision, source, metadata "
                "FROM analyses WHERE analysis_id = ?",
                (analysis_id,),
            ).fetchone()
            if row is None:
                raise WorldNotFound(f"unknown world {analysis_id!r}")
            revision_row = self._connection.execute(
                "SELECT * FROM revisions WHERE analysis_id = ? AND revision = ?",
                (analysis_id, int(row["current_revision"])),
            ).fetchone()
            count_row = self._connection.execute(
                "SELECT COUNT(*) AS count FROM revisions WHERE analysis_id = ?",
                (analysis_id,),
            ).fetchone()
        if revision_row is None:
            raise WorldConflict(f"world {analysis_id!r} has no current revision")
        latest = self._row_to_revision(revision_row, include_result=True)
        return {
            "schema_version": 1,
            "analysis_id": analysis_id,
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
            "current_revision": int(row["current_revision"]),
            "revision_count": int(count_row["count"]) if count_row else 0,
            "source": row["source"],
            "metadata": json.loads(row["metadata"] or "{}"),
            "changes": latest["changes"],
            "reason": latest["reason"],
            "result": latest["result"],
        }

    def get_revision(
        self, analysis_id: str, revision: int, *, include_result: bool = True
    ) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM revisions WHERE analysis_id = ? AND revision = ?",
                (analysis_id, int(revision)),
            ).fetchone()
        if row is None:
            raise WorldNotFound(f"unknown revision {revision} for world {analysis_id!r}")
        payload = self._row_to_revision(row, include_result=include_result)
        if include_result:
            payload["schema_version"] = 1
        return payload

    def list_revisions(self, analysis_id: str) -> list[dict[str, Any]]:
        with self._lock:
            exists = self._connection.execute(
                "SELECT 1 FROM analyses WHERE analysis_id = ?", (analysis_id,)
            ).fetchone()
            if exists is None:
                raise WorldNotFound(f"unknown world {analysis_id!r}")
            rows = self._connection.execute(
                "SELECT * FROM revisions WHERE analysis_id = ? ORDER BY revision DESC",
                (analysis_id,),
            ).fetchall()
        return [self._row_to_revision(row, include_result=False) for row in rows]

    def list_analyses(self, limit: int = 50, offset: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT analysis_id, created_at, updated_at, current_revision, source, metadata "
                "FROM analyses ORDER BY updated_at DESC LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
            results: list[dict[str, Any]] = []
            for row in rows:
                revision_row = self._connection.execute(
                    "SELECT result FROM revisions WHERE analysis_id = ? AND revision = ?",
                    (row["analysis_id"], int(row["current_revision"])),
                ).fetchone()
                summary: dict[str, Any] = {
                    "analysis_id": row["analysis_id"],
                    "created_at": float(row["created_at"]),
                    "updated_at": float(row["updated_at"]),
                    "current_revision": int(row["current_revision"]),
                    "source": row["source"],
                    "metadata": json.loads(row["metadata"] or "{}"),
                }
                if revision_row is not None:
                    result = json.loads(revision_row["result"])
                    world = result.get("world_model", {})
                    summary["counts"] = {
                        "observations": len(world.get("observations", [])),
                        "entities": len(world.get("entities", [])),
                        "measurements": len(world.get("measurements", [])),
                        "events": len(world.get("event_hypotheses", [])),
                        "relationships": len(world.get("relationships", [])),
                    }
                results.append(summary)
        return results

    def delete_analysis(self, analysis_id: str) -> bool:
        with self._lock:
            cursor = self._connection.execute(
                "DELETE FROM analyses WHERE analysis_id = ?", (analysis_id,)
            )
        return cursor.rowcount > 0


__all__ = [
    "WorldConflict",
    "WorldNotFound",
    "WorldStore",
    "WorldStoreError",
    "world_database_path",
]
