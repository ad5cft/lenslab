"""Render an annotated overlay video for a tracked result."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import cv2
import numpy as np


def bounce_frame_set(track: Any, arcs: list[dict[str, Any]] | None) -> set[int]:
    """Frame indices whose timestamp falls inside a confirmed bounce window."""
    frames: set[int] = set()
    for arc in arcs or []:
        if arc.get("event_status") != "confirmed" or not arc.get("event_window_s"):
            continue
        start, end = arc["event_window_s"]
        for point in track.points:
            if start <= point.timestamp_s <= end:
                frames.add(point.frame_index)
    return frames


def render_overlay(
    video_path: str | Path,
    track: Any,
    arcs: list[dict[str, Any]] | None,
    output_path: str | Path,
    *,
    trail_length: int = 24,
    title: str | None = None,
) -> Path | None:
    """Write an overlay video with the track trail, bounce markers, and a caption.

    Returns the output path, or ``None`` when no encoder is available. Never
    raises for codec problems: an overlay is a convenience, not a measurement.
    """
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        return None
    fps = float(capture.get(cv2.CAP_PROP_FPS)) or track.fps or 25.0
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    if width <= 0 or height <= 0:
        capture.release()
        return None

    destination = Path(output_path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(
        str(destination), cv2.VideoWriter_fourcc(*"mp4v"), fps, (width, height)
    )
    if not writer.isOpened():
        capture.release()
        return None

    points_by_frame = {point.frame_index: point for point in track.points}
    ordered = sorted(points_by_frame)
    bounce_frames = bounce_frame_set(track, arcs)
    confirmed = sum(1 for arc in arcs or [] if arc.get("event_status") == "confirmed")
    provider = track.points[0].score_provider if track.points else "unknown"
    caption = title or Path(video_path).name

    index = 0
    while True:
        ok, frame = capture.read()
        if not ok or frame is None:
            break
        trail = [
            points_by_frame[frame_index]
            for frame_index in ordered
            if frame_index <= index
        ][-trail_length:]
        if len(trail) >= 2:
            cv2.polylines(
                frame,
                [np.asarray([(int(p.x_px), int(p.y_px)) for p in trail], dtype=np.int32)],
                isClosed=False,
                color=(0, 255, 255),
                thickness=2,
            )
        point = points_by_frame.get(index)
        if point is not None:
            color = (0, 0, 255) if index in bounce_frames else (255, 0, 0)
            cv2.circle(frame, (int(point.x_px), int(point.y_px)), 8, color, 2)
        if index in bounce_frames:
            cv2.putText(frame, "IMPACT", (10, height - 40), cv2.FONT_HERSHEY_SIMPLEX, 0.8, (0, 0, 255), 2)
        cv2.putText(frame, caption, (10, 24), cv2.FONT_HERSHEY_SIMPLEX, 0.6, (255, 255, 255), 2)
        cv2.putText(
            frame,
            f"frame {index}  t={index / fps:.3f}s  {provider}  impacts={confirmed}",
            (10, 48),
            cv2.FONT_HERSHEY_SIMPLEX,
            0.55,
            (255, 255, 255),
            1,
        )
        writer.write(frame)
        index += 1

    capture.release()
    writer.release()
    if destination.stat().st_size == 0:
        return None
    return destination
