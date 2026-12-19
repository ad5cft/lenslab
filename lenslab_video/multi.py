"""Multi-object tracking by detection with nearest-neighbour identity association.

A detector (bright blob or motion) reports every plausible blob in a frame.
This module associates those detections across frames with a constant-velocity
prediction and a greedy nearest-neighbour assignment, then emits one
``TrackingResult`` per object. The measurement kernel is run per track by the
caller, because the kernel contract is single-track.

Identity association is intentionally simple: it handles independent objects
and brief occlusions, but it can swap identities when two objects cross. It is
a provider diagnostic, not a proof of identity.
"""

from __future__ import annotations

import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, TextIO

import cv2
import numpy as np

from .tracking import ON_MISSING_POLICIES, TrackedPoint, TrackingError, TrackingResult, _finalize

Detector = Callable[[np.ndarray], list[tuple[float, float, float]]]


@dataclass(frozen=True)
class MultiTrackResult:
    """One ``TrackingResult`` per associated object."""

    source_id: str
    tracks: tuple[TrackingResult, ...]
    width: int
    height: int
    fps: float
    provider: str
    metric: str
    warnings: tuple[str, ...] = ()

    def __len__(self) -> int:
        return len(self.tracks)

    def write_csv(self, destination: TextIO, track_index: int = 0) -> None:
        """Write one track (or track 0 by default) in the kernel CSV format."""
        self.tracks[track_index].write_csv(destination)


@dataclass
class _TrackState:
    track_id: str
    points: list[TrackedPoint] = field(default_factory=list)
    prediction: tuple[float, float] | None = None
    missing: int = 0
    active: bool = True


def _validate(
    *,
    max_distance_px: float | None,
    max_missing: int,
    max_objects: int,
    min_points: int,
    on_missing: str,
) -> None:
    if max_distance_px is not None and (not math.isfinite(max_distance_px) or max_distance_px <= 0):
        raise TrackingError("max_distance_px must be positive and finite")
    if max_missing < 0:
        raise TrackingError("max_missing must be non-negative")
    if max_objects < 1:
        raise TrackingError("max_objects must be positive")
    if min_points < 2:
        raise TrackingError("min_points must be at least 2")
    if on_missing not in ON_MISSING_POLICIES:
        raise TrackingError(f"on_missing must be one of {', '.join(ON_MISSING_POLICIES)}")


def _predict(state: _TrackState) -> tuple[float, float]:
    points = state.points
    if len(points) >= 2:
        return (
            2.0 * points[-1].x_px - points[-2].x_px,
            2.0 * points[-1].y_px - points[-2].y_px,
        )
    if len(points) == 1:
        return points[-1].x_px, points[-1].y_px
    return 0.0, 0.0


def track_blobs(
    video_path: str | Path,
    *,
    make_detector: Callable[[], Detector],
    provider: str,
    metric: str,
    max_distance_px: float | None = None,
    max_missing: int = 10,
    max_objects: int = 8,
    min_points: int = 8,
    on_missing: str = "omit",
) -> MultiTrackResult:
    """Associate per-frame blob detections into object tracks.

    ``make_detector`` returns a callable that maps a frame to a list of
    ``(x, y, score)`` detections. Detections are assigned greedily to the
    nearest predicted track position within ``max_distance_px`` (default: 15%
    of the frame diagonal). Unassigned detections start new tracks until
    ``max_objects``; tracks missing for more than ``max_missing`` frames are
    closed. Tracks with fewer than ``min_points`` points are dropped.
    """
    _validate(
        max_distance_px=max_distance_px,
        max_missing=max_missing,
        max_objects=max_objects,
        min_points=min_points,
        on_missing=on_missing,
    )

    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise TrackingError(f"could not open video: {video_path}")
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    reported_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    if max_distance_px is None:
        max_distance_px = 0.15 * math.hypot(width, height)

    detector = make_detector()
    states: list[_TrackState] = []
    warnings: list[str] = []
    frame_count = 0
    decoder_time_valid = True
    last_decoder_time = -1.0
    dropped_detections = 0
    next_track = 1

    while True:
        ok, frame = capture.read()
        if not ok or frame is None:
            break
        timestamp_s = float(capture.get(cv2.CAP_PROP_POS_MSEC)) / 1000.0
        if not math.isfinite(timestamp_s) or timestamp_s < 0.0 or timestamp_s <= last_decoder_time:
            decoder_time_valid = False
        else:
            last_decoder_time = timestamp_s

        detections = detector(frame)
        for state in states:
            if state.active:
                state.prediction = _predict(state)

        pairs: list[tuple[float, int, int]] = []
        for track_index, state in enumerate(states):
            if not state.active or state.prediction is None:
                continue
            for detection_index, (x, y, _score) in enumerate(detections):
                distance = math.hypot(x - state.prediction[0], y - state.prediction[1])
                if distance <= max_distance_px:
                    pairs.append((distance, track_index, detection_index))
        pairs.sort()

        assigned_tracks: set[int] = set()
        assigned_detections: set[int] = set()
        for _distance, track_index, detection_index in pairs:
            if track_index in assigned_tracks or detection_index in assigned_detections:
                continue
            assigned_tracks.add(track_index)
            assigned_detections.add(detection_index)
            state = states[track_index]
            x, y, score = detections[detection_index]
            state.points.append(
                TrackedPoint(frame_count, timestamp_s, x, y, score, metric, provider)
            )
            state.missing = 0

        for detection_index, (x, y, score) in enumerate(detections):
            if detection_index in assigned_detections:
                continue
            if len(states) >= max_objects:
                dropped_detections += 1
                continue
            state = _TrackState(track_id=f"track-{next_track}")
            next_track += 1
            state.points.append(
                TrackedPoint(frame_count, timestamp_s, x, y, score, metric, provider)
            )
            state.prediction = (x, y)
            states.append(state)

        for track_index, state in enumerate(states):
            if not state.active or track_index in assigned_tracks:
                continue
            state.missing += 1
            if state.missing > max_missing:
                state.active = False
                warnings.append(
                    f"{state.track_id} closed after {state.missing - 1} missing frames "
                    f"at frame {frame_count}"
                )
        frame_count += 1

    capture.release()
    if dropped_detections:
        warnings.append(
            f"{dropped_detections} detection(s) were not tracked because max_objects={max_objects}"
        )

    total_frames = max(frame_count, reported_frames if reported_frames > 0 else frame_count)
    tracks: list[TrackingResult] = []
    for state in sorted(states, key=lambda item: (item.points[0].frame_index if item.points else 0, item.track_id)):
        if len(state.points) < min_points:
            warnings.append(
                f"{state.track_id} dropped with only {len(state.points)} point(s) "
                f"(min_points={min_points})"
            )
            continue
        tracks.append(
            _finalize(
                source_id=Path(video_path).name,
                points=state.points,
                frame_count=total_frames,
                width=width,
                height=height,
                fps=fps,
                decoder_time_valid=decoder_time_valid,
                warnings=list(warnings),
                on_missing=on_missing,
                metric=metric,
                provider=provider,
            )
        )
    if not tracks:
        raise TrackingError(
            "no object produced a track with at least "
            f"{min_points} points; adjust the detector thresholds or max_objects"
        )
    return MultiTrackResult(
        source_id=Path(video_path).name,
        tracks=tuple(tracks),
        width=width,
        height=height,
        fps=fps,
        provider=provider,
        metric=metric,
        warnings=tuple(warnings),
    )


def bright_blob_detector(
    *,
    region: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    min_area: int = 50,
    max_area: int = 50000,
    value_min: int = 195,
    saturation_max: int = 45,
    min_aspect: float = 0.6,
    max_aspect: float = 1.6,
    min_fill: float = 0.45,
) -> Detector:
    """Build a per-frame bright-blob detector for :func:`track_blobs`."""
    from .bright_blob import bright_blob_candidates

    def detect(frame: np.ndarray) -> list[tuple[float, float, float]]:
        return bright_blob_candidates(
            frame,
            region=region,
            min_area=min_area,
            max_area=max_area,
            value_min=value_min,
            saturation_max=saturation_max,
            min_aspect=min_aspect,
            max_aspect=max_aspect,
            min_fill=min_fill,
        )

    return detect


def track_bright_blobs_multi(
    video_path: str | Path,
    *,
    region: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    min_area: int = 50,
    max_area: int = 50000,
    value_min: int = 195,
    saturation_max: int = 45,
    min_aspect: float = 0.6,
    max_aspect: float = 1.6,
    min_fill: float = 0.45,
    max_distance_px: float | None = None,
    max_missing: int = 10,
    max_objects: int = 8,
    min_points: int = 8,
    on_missing: str = "omit",
) -> MultiTrackResult:
    """Associate bright blobs into object tracks (see :func:`track_blobs`)."""
    return track_blobs(
        video_path,
        make_detector=lambda: bright_blob_detector(
            region=region,
            min_area=min_area,
            max_area=max_area,
            value_min=value_min,
            saturation_max=saturation_max,
            min_aspect=min_aspect,
            max_aspect=max_aspect,
            min_fill=min_fill,
        ),
        provider="opencv_bright_blob",
        metric="bright_blob_fill_fraction",
        max_distance_px=max_distance_px,
        max_missing=max_missing,
        max_objects=max_objects,
        min_points=min_points,
        on_missing=on_missing,
    )


def track_motion_blobs_multi(
    video_path: str | Path,
    *,
    region: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    min_area: int = 100,
    max_area: int = 200000,
    min_aspect: float = 0.2,
    max_aspect: float = 5.0,
    min_fill: float = 0.25,
    history: int = 200,
    var_threshold: float = 16.0,
    learning_rate: float = 0.02,
    warmup_frames: int = 3,
    detect_shadows: bool = False,
    max_distance_px: float | None = None,
    max_missing: int = 10,
    max_objects: int = 8,
    min_points: int = 8,
    on_missing: str = "omit",
) -> MultiTrackResult:
    """Associate MOG2 motion blobs into object tracks (see :func:`track_blobs`)."""
    return track_blobs(
        video_path,
        make_detector=lambda: motion_detector(
            region=region,
            min_area=min_area,
            max_area=max_area,
            min_aspect=min_aspect,
            max_aspect=max_aspect,
            min_fill=min_fill,
            history=history,
            var_threshold=var_threshold,
            learning_rate=learning_rate,
            warmup_frames=warmup_frames,
            detect_shadows=detect_shadows,
        ),
        provider="opencv_mog2_motion",
        metric="motion_blob_fill_fraction",
        max_distance_px=max_distance_px,
        max_missing=max_missing,
        max_objects=max_objects,
        min_points=min_points,
        on_missing=on_missing,
    )


def motion_detector(
    *,
    region: tuple[float, float, float, float] = (0.0, 0.0, 1.0, 1.0),
    min_area: int = 100,
    max_area: int = 200000,
    min_aspect: float = 0.2,
    max_aspect: float = 5.0,
    min_fill: float = 0.25,
    history: int = 200,
    var_threshold: float = 16.0,
    learning_rate: float = 0.02,
    warmup_frames: int = 3,
    detect_shadows: bool = False,
) -> Detector:
    """Build a per-frame MOG2 motion detector for :func:`track_blobs`."""
    from .motion import plausible_blobs

    background = cv2.createBackgroundSubtractorMOG2(
        history=history,
        varThreshold=var_threshold,
        detectShadows=detect_shadows,
    )
    kernel = np.ones((3, 3), np.uint8)
    state = {"warmup": 0}

    def detect(frame: np.ndarray) -> list[tuple[float, float, float]]:
        foreground = background.apply(frame, learningRate=learning_rate)
        if state["warmup"] < warmup_frames:
            state["warmup"] += 1
            return []
        height, width = frame.shape[:2]
        x0, y0, x1, y1 = region
        left = max(0, min(int(round(x0 * width)), width - 1))
        top = max(0, min(int(round(y0 * height)), height - 1))
        right = max(left + 1, min(int(round(x1 * width)), width))
        bottom = max(top + 1, min(int(round(y1 * height)), height))
        mask = cv2.morphologyEx(foreground, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        region_mask = np.zeros_like(mask)
        region_mask[top:bottom, left:right] = 255
        mask = cv2.bitwise_and(mask, region_mask)
        return plausible_blobs(
            mask,
            min_area=min_area,
            max_area=max_area,
            min_aspect=min_aspect,
            max_aspect=max_aspect,
            min_fill=min_fill,
        )

    return detect
