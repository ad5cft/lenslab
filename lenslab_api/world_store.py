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
import math
import os
import re
import sqlite3
import threading
import time
from pathlib import Path
from typing import Any

from .config import data_directory, require_safe_identifier

STORE_SCHEMA_VERSION = 2


def _normalize_alias(value: str) -> str:
    """Normalize an entity alias for case/format-insensitive resolution."""
    return re.sub(r"[^a-z0-9]+", " ", str(value).strip().lower()).strip()


def _validate_entity_id(value: Any, label: str = "canonical_id") -> str:
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{label} must be a non-empty string")
    cleaned = value.strip()
    if len(cleaned) > 200 or any(ord(character) < 32 for character in cleaned):
        raise ValueError(f"{label} must be at most 200 printable characters")
    return cleaned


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
                CREATE TABLE IF NOT EXISTS store_meta (
                    key TEXT PRIMARY KEY,
                    value TEXT NOT NULL
                );
                CREATE TABLE IF NOT EXISTS entities (
                    canonical_id TEXT PRIMARY KEY,
                    entity_type TEXT NOT NULL,
                    label TEXT,
                    created_at REAL NOT NULL,
                    updated_at REAL NOT NULL,
                    metadata TEXT NOT NULL DEFAULT '{}'
                );
                CREATE TABLE IF NOT EXISTS entity_aliases (
                    alias_norm TEXT PRIMARY KEY,
                    alias TEXT NOT NULL,
                    canonical_id TEXT NOT NULL,
                    source TEXT,
                    created_at REAL NOT NULL,
                    FOREIGN KEY (canonical_id) REFERENCES entities(canonical_id)
                        ON DELETE CASCADE
                );
                CREATE TABLE IF NOT EXISTS world_entity_links (
                    analysis_id TEXT NOT NULL,
                    entity_id TEXT NOT NULL,
                    canonical_id TEXT NOT NULL,
                    created_at REAL NOT NULL,
                    PRIMARY KEY (analysis_id, entity_id),
                    FOREIGN KEY (analysis_id) REFERENCES analyses(analysis_id)
                        ON DELETE CASCADE,
                    FOREIGN KEY (canonical_id) REFERENCES entities(canonical_id)
                        ON DELETE CASCADE
                );
                CREATE INDEX IF NOT EXISTS entity_aliases_canonical_idx
                    ON entity_aliases(canonical_id);
                CREATE INDEX IF NOT EXISTS world_entity_links_analysis_idx
                    ON world_entity_links(analysis_id);
                """
            )
            self._migrate()

    def _migrate(self) -> None:
        """Apply idempotent store-schema migrations and record the version.

        Envelope JSON schemas (v3) are immutable; migrations only add SQLite
        tables/indexes and metadata, so existing world revisions remain valid.
        """
        with self._lock:
            row = self._connection.execute(
                "SELECT value FROM store_meta WHERE key = 'schema_version'"
            ).fetchone()
            current = int(row["value"]) if row is not None else 1
            if current < 2:
                # Tables above are created with IF NOT EXISTS; future migrations
                # should add explicit ALTER/UPDATE steps keyed by this version.
                self._connection.execute(
                    "INSERT INTO store_meta(key, value) VALUES ('schema_version', ?) "
                    "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                    (str(STORE_SCHEMA_VERSION),),
                )
            self._connection.execute(f"PRAGMA user_version={STORE_SCHEMA_VERSION}")

    @property
    def schema_version(self) -> int:
        with self._lock:
            row = self._connection.execute(
                "SELECT value FROM store_meta WHERE key = 'schema_version'"
            ).fetchone()
        return int(row["value"]) if row is not None else STORE_SCHEMA_VERSION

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
        def check_finite(value: Any) -> None:
            if isinstance(value, bool) or value is None or isinstance(value, str):
                return
            if isinstance(value, (int, float)):
                if not math.isfinite(float(value)):
                    raise WorldStoreError("result contains a non-finite number")
                return
            if isinstance(value, list):
                for item in value:
                    check_finite(item)
                return
            if isinstance(value, dict):
                for key, item in value.items():
                    if not isinstance(key, str):
                        raise WorldStoreError("result object keys must be strings")
                    check_finite(item)
                return
            raise WorldStoreError("result contains a non-JSON-serializable value")

        check_finite(result)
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

    # ------------------------------------------------------------------
    # Entity-resolution catalog and cross-world links.
    # ------------------------------------------------------------------
    def _entity_payload(self, row: sqlite3.Row) -> dict[str, Any]:
        with self._lock:
            aliases = self._connection.execute(
                "SELECT alias FROM entity_aliases WHERE canonical_id = ? ORDER BY alias",
                (row["canonical_id"],),
            ).fetchall()
        return {
            "canonical_id": row["canonical_id"],
            "entity_type": row["entity_type"],
            "label": row["label"],
            "aliases": [alias["alias"] for alias in aliases],
            "created_at": float(row["created_at"]),
            "updated_at": float(row["updated_at"]),
            "metadata": json.loads(row["metadata"] or "{}"),
        }

    def _add_alias_locked(self, canonical_id: str, alias: str, source: str | None) -> None:
        if not isinstance(alias, str) or not alias.strip():
            raise ValueError("entity aliases must be non-empty strings")
        cleaned = alias.strip()
        normalized = _normalize_alias(cleaned)
        if not normalized:
            raise ValueError("entity alias must contain letters or digits")
        existing = self._connection.execute(
            "SELECT canonical_id FROM entity_aliases WHERE alias_norm = ?",
            (normalized,),
        ).fetchone()
        if existing is not None and existing["canonical_id"] != canonical_id:
            raise WorldConflict(
                f"alias {cleaned!r} already belongs to entity {existing['canonical_id']!r}"
            )
        if existing is None:
            self._connection.execute(
                "INSERT INTO entity_aliases(alias_norm, alias, canonical_id, source, created_at) "
                "VALUES (?, ?, ?, ?, ?)",
                (normalized, cleaned, canonical_id, source, time.time()),
            )

    def upsert_entity(
        self,
        canonical_id: str,
        *,
        entity_type: str = "entity",
        label: str | None = None,
        aliases: list[str] | None = None,
        metadata: dict[str, Any] | None = None,
        source: str | None = None,
    ) -> dict[str, Any]:
        canonical_id = _validate_entity_id(canonical_id)
        entity_type = _validate_entity_id(entity_type, "entity_type")
        if label is not None and not isinstance(label, str):
            raise ValueError("entity label must be a string or null")
        if aliases is not None and (
            not isinstance(aliases, list) or any(not isinstance(item, str) for item in aliases)
        ):
            raise ValueError("aliases must be a list of strings")
        if metadata is not None and not isinstance(metadata, dict):
            raise ValueError("metadata must be an object")
        now = time.time()
        metadata_text = json.dumps(metadata or {}, separators=(",", ":"), default=str)
        with self._lock:
            row = self._connection.execute(
                "SELECT canonical_id FROM entities WHERE canonical_id = ?", (canonical_id,)
            ).fetchone()
            if row is None:
                self._connection.execute(
                    "INSERT INTO entities(canonical_id, entity_type, label, created_at, updated_at, metadata) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    (canonical_id, entity_type, label, now, now, metadata_text),
                )
            else:
                self._connection.execute(
                    "UPDATE entities SET entity_type = ?, label = ?, updated_at = ?, metadata = ? "
                    "WHERE canonical_id = ?",
                    (entity_type, label, now, metadata_text, canonical_id),
                )
            for alias in aliases or []:
                self._add_alias_locked(canonical_id, alias, source)
        return self.get_entity(canonical_id)

    def get_entity(self, canonical_id: str) -> dict[str, Any]:
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM entities WHERE canonical_id = ?", (canonical_id,)
            ).fetchone()
        if row is None:
            raise WorldNotFound(f"unknown entity {canonical_id!r}")
        return self._entity_payload(row)

    def list_entities(self, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._connection.execute(
                "SELECT * FROM entities ORDER BY canonical_id LIMIT ? OFFSET ?",
                (limit, offset),
            ).fetchall()
        return [self._entity_payload(row) for row in rows]

    def update_entity(self, canonical_id: str, payload: dict[str, Any]) -> dict[str, Any]:
        if not isinstance(payload, dict):
            raise ValueError("entity update must be an object")
        current = self.get_entity(canonical_id)
        entity_type = payload.get("entity_type", current["entity_type"])
        label = payload.get("label", current["label"]) if "label" in payload else current["label"]
        metadata = payload.get("metadata", current["metadata"])
        aliases = payload.get("add_aliases") or []
        remove_aliases = payload.get("remove_aliases") or []
        if not isinstance(aliases, list) or any(not isinstance(item, str) for item in aliases):
            raise ValueError("add_aliases must be a list of strings")
        if not isinstance(remove_aliases, list) or any(not isinstance(item, str) for item in remove_aliases):
            raise ValueError("remove_aliases must be a list of strings")
        now = time.time()
        with self._lock:
            self._connection.execute(
                "UPDATE entities SET entity_type = ?, label = ?, updated_at = ?, metadata = ? "
                "WHERE canonical_id = ?",
                (
                    _validate_entity_id(entity_type, "entity_type"),
                    label,
                    now,
                    json.dumps(metadata or {}, separators=(",", ":"), default=str),
                    canonical_id,
                ),
            )
            for alias in remove_aliases:
                normalized = _normalize_alias(alias)
                self._connection.execute(
                    "DELETE FROM entity_aliases WHERE canonical_id = ? AND alias_norm = ?",
                    (canonical_id, normalized),
                )
            for alias in aliases:
                self._add_alias_locked(canonical_id, alias, payload.get("source"))
        return self.get_entity(canonical_id)

    def resolve_entity(self, reference: str) -> dict[str, Any]:
        reference = _validate_entity_id(reference, "reference")
        with self._lock:
            row = self._connection.execute(
                "SELECT * FROM entities WHERE canonical_id = ?", (reference,)
            ).fetchone()
            match_type = "canonical_id"
            if row is None:
                normalized = _normalize_alias(reference)
                alias_row = self._connection.execute(
                    "SELECT canonical_id FROM entity_aliases WHERE alias_norm = ?",
                    (normalized,),
                ).fetchone()
                if alias_row is not None:
                    row = self._connection.execute(
                        "SELECT * FROM entities WHERE canonical_id = ?",
                        (alias_row["canonical_id"],),
                    ).fetchone()
                    match_type = "alias"
            if row is None:
                for candidate in self._connection.execute("SELECT * FROM entities").fetchall():
                    if _normalize_alias(candidate["canonical_id"]) == _normalize_alias(reference):
                        row = candidate
                        match_type = "normalized_canonical_id"
                        break
        if row is None:
            raise WorldNotFound(f"no entity matches {reference!r}")
        payload = self._entity_payload(row)
        return {
            "schema_version": 1,
            "reference": reference,
            "resolved": True,
            "match_type": match_type,
            "entity": payload,
            "canonical_id": payload["canonical_id"],
        }

    def register_world_entities(
        self, analysis_id: str, mappings: list[dict[str, Any]]
    ) -> dict[str, Any]:
        """Link world-local entity IDs to canonical catalog entities."""
        if not isinstance(mappings, list) or not mappings:
            raise ValueError("mappings must be a non-empty list")
        record = self.get_analysis(analysis_id)
        world_entities = {
            item.get("id"): item
            for item in record["result"].get("world_model", {}).get("entities", [])
            if isinstance(item, dict)
        }
        resolved: list[dict[str, Any]] = []
        now = time.time()
        for mapping in mappings:
            if not isinstance(mapping, dict):
                raise ValueError("each mapping must be an object")
            entity_id = mapping.get("entity_id")
            if not isinstance(entity_id, str) or entity_id not in world_entities:
                raise ValueError(f"unknown world entity_id {entity_id!r} in world {analysis_id!r}")
            world_entity = world_entities[entity_id]
            canonical_id = mapping.get("canonical_id") or f"{analysis_id}::{entity_id}"
            canonical_id = _validate_entity_id(canonical_id)
            try:
                entity = self.get_entity(canonical_id)
            except WorldNotFound:
                if mapping.get("create_missing", True) is False:
                    raise WorldNotFound(f"unknown canonical entity {canonical_id!r}")
                aliases = mapping.get("aliases") if isinstance(mapping.get("aliases"), list) else []
                generated_alias = f"{analysis_id}::{entity_id}"
                entity = self.upsert_entity(
                    canonical_id,
                    entity_type=str(
                        mapping.get("entity_type")
                        or world_entity.get("entity_type")
                        or "entity"
                    ),
                    label=(
                        mapping.get("label")
                        if "label" in mapping
                        else world_entity.get("label")
                    ),
                    aliases=[generated_alias, *aliases],
                    metadata={
                        "registered_from_world": analysis_id,
                        "world_entity_id": entity_id,
                    },
                    source=analysis_id,
                )
            else:
                if isinstance(mapping.get("aliases"), list):
                    entity = self.update_entity(
                        canonical_id,
                        {"add_aliases": mapping["aliases"], "source": analysis_id},
                    )
            with self._lock:
                self._connection.execute(
                    "INSERT INTO world_entity_links(analysis_id, entity_id, canonical_id, created_at) "
                    "VALUES (?, ?, ?, ?) ON CONFLICT(analysis_id, entity_id) DO UPDATE SET "
                    "canonical_id = excluded.canonical_id, created_at = excluded.created_at",
                    (analysis_id, entity_id, canonical_id, now),
                )
            resolved.append({
                "entity_id": entity_id,
                "canonical_id": canonical_id,
                "entity": entity,
            })
        return {
            "schema_version": 1,
            "analysis_id": analysis_id,
            "mappings": resolved,
            "count": len(resolved),
        }

    def world_entities(self, analysis_id: str) -> list[dict[str, Any]]:
        record = self.get_analysis(analysis_id)
        world_entities = [
            item for item in record["result"].get("world_model", {}).get("entities", [])
            if isinstance(item, dict)
        ]
        with self._lock:
            links = {
                row["entity_id"]: row["canonical_id"]
                for row in self._connection.execute(
                    "SELECT entity_id, canonical_id FROM world_entity_links WHERE analysis_id = ?",
                    (analysis_id,),
                ).fetchall()
            }
        payload: list[dict[str, Any]] = []
        for item in world_entities:
            entity_id = item.get("id")
            canonical_id = links.get(entity_id)
            catalog_entity = None
            if canonical_id is not None:
                try:
                    catalog_entity = self.get_entity(canonical_id)
                except WorldNotFound:
                    catalog_entity = None
            payload.append({
                **item,
                "canonical_id": canonical_id,
                "catalog_entity": catalog_entity,
                "registered": catalog_entity is not None,
            })
        return payload

    def delete_entity(self, canonical_id: str) -> bool:
        with self._lock:
            cursor = self._connection.execute(
                "DELETE FROM entities WHERE canonical_id = ?", (canonical_id,)
            )
        return cursor.rowcount > 0

    def delete_analysis(self, analysis_id: str) -> bool:
        with self._lock:
            cursor = self._connection.execute(
                "DELETE FROM analyses WHERE analysis_id = ?", (analysis_id,)
            )
        return cursor.rowcount > 0


__all__ = [
    "STORE_SCHEMA_VERSION",
    "WorldConflict",
    "WorldNotFound",
    "WorldStore",
    "WorldStoreError",
    "world_database_path",
]
