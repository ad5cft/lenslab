"""Video record path resolution shared by the HTTP layer."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any


class VideoLookupError(LookupError):
    """A video id or path could not be resolved to a stored file."""


def resolve_video_path(record: dict[str, Any], data_dir: Path) -> Path:
    """Resolve a stored video record to an existing file.

    Records created by an earlier process may contain absolute paths that no
    longer exist (for example after a checkout or container move). In that
    case the file name is re-resolved under ``data_dir/videos``.
    """
    data_dir = Path(data_dir)
    candidates: list[Path] = []
    stored_at = record.get("stored_path") or record.get("stored_at")
    if stored_at:
        candidates.append(Path(str(stored_at)))
    filename = record.get("stored_filename")
    if filename:
        candidates.append(data_dir / "videos" / str(filename))
    if stored_at:
        candidates.append(data_dir / "videos" / Path(str(stored_at)).name)
    video_id = record.get("video_id")
    if video_id:
        videos_dir = data_dir / "videos"
        if videos_dir.is_dir():
            for candidate in sorted(videos_dir.glob(f"{video_id}.*")):
                if candidate.suffix != ".json":
                    candidates.append(candidate)
    for candidate in candidates:
        if candidate.is_file():
            return candidate
    raise VideoLookupError(f"stored video file could not be located for {record.get('video_id')!r}")


def load_video_record(video_id: str, data_dir: Path) -> dict[str, Any] | None:
    metadata_path = Path(data_dir) / "videos" / f"{video_id}.json"
    if not metadata_path.is_file():
        return None
    try:
        record = json.loads(metadata_path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if not isinstance(record, dict) or record.get("video_id") != video_id:
        return None
    return record
