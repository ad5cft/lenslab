"""Promptless moving-blob provider using background subtraction.

This provider needs no first-frame box: it assumes a mostly static camera,
learns a background model with OpenCV's MOG2 subtractor, and reports the
largest plausible moving blob in a fractional search region. It is the fast
path for "something is moving in an otherwise static scene" (a person walking,
a ball rolling across a fixed camera). It is not a detector and carries no
object identity: it reports whatever moves, and it will report the whole scene
if the camera itself moves.

The reported score is the blob fill fraction (area divided by bounding-box
area), a provider diagnostic rather than a calibrated probability.
"""

from __future__ import annotations

import math
from pathlib import Path

import cv2
import numpy as np

from .tracking import ON_MISSING_POLICIES, TrackedPoint, TrackingError, _finalize

METRIC = "motion_blob_fill_fraction"
PROVIDER = "opencv_mog2_motion"


def _validate_region(region: tuple[float, float, float, float]) -> None:
    if len(region) != 4:
        raise TrackingError("region must be four fractions: x0,y0,x1,y1")
    x0, y0, x1, y1 = region
    if not all(math.isfinite(value) for value in region):
        raise TrackingError("region fractions must be finite")
    if not (0.0 <= x0 < x1 <= 1.0 and 0.0 <= y0 < y1 <= 1.0):
        raise TrackingError("region fractions must satisfy 0 <= x0 < x1 <= 1 and 0 <= y0 < y1 <= 1")


def _validate_params(
    *,
    min_area: int,
    max_area: int,
    min_aspect: float,
    max_aspect: float,
    min_fill: float,
    history: int,
    var_threshold: float,
    learning_rate: float,
    warmup_frames: int,
    on_missing: str,
) -> None:
    if min_area < 1:
        raise TrackingError("min_area must be positive")
    if max_area < min_area:
        raise TrackingError("max_area must be at least min_area")
    if not 0.0 < min_aspect <= max_aspect:
        raise TrackingError("aspect bounds must satisfy 0 < min_aspect <= max_aspect")
    if not 0.0 < min_fill <= 1.0:
        raise TrackingError("min_fill must be within (0, 1]")
    if history < 1:
        raise TrackingError("history must be positive")
    if not math.isfinite(var_threshold) or var_threshold <= 0.0:
        raise TrackingError("var_threshold must be positive and finite")
    if learning_rate < 0.0 and learning_rate != -1.0:
        raise TrackingError("learning_rate must be non-negative or -1 for automatic")
    if learning_rate > 1.0:
        raise TrackingError("learning_rate must be within [0, 1] or -1 for automatic")
    if warmup_frames < 0:
        raise TrackingError("warmup_frames must be non-negative")
    if on_missing not in ON_MISSING_POLICIES:
        raise TrackingError(f"on_missing must be one of {', '.join(ON_MISSING_POLICIES)}")


def plausible_blobs(
    mask: np.ndarray,
    *,
    min_area: int,
    max_area: int,
    min_aspect: float,
    max_aspect: float,
    min_fill: float,
) -> list[tuple[float, float, float]]:
    """Return ``(x, y, fill_fraction)`` for every plausible blob in ``mask``."""
    count, _labels, stats, centroids = cv2.connectedComponentsWithStats(mask)
    candidates: list[tuple[int, float, float, float]] = []
    for index in range(1, count):
        area = int(stats[index, cv2.CC_STAT_AREA])
        box_width = int(stats[index, cv2.CC_STAT_WIDTH])
        box_height = int(stats[index, cv2.CC_STAT_HEIGHT])
        if area < min_area or area > max_area:
            continue
        if box_width < 3 or box_height < 3:
            continue
        aspect = box_width / max(box_height, 1)
        if aspect < min_aspect or aspect > max_aspect:
            continue
        fill = area / float(box_width * box_height)
        if fill < min_fill:
            continue
        candidates.append((area, float(centroids[index][0]), float(centroids[index][1]), fill))
    candidates.sort(key=lambda item: (-item[0], -item[3]))
    return [(x, y, fill) for _area, x, y, fill in candidates]


def _largest_plausible_blob(
    mask: np.ndarray,
    *,
    min_area: int,
    max_area: int,
    min_aspect: float,
    max_aspect: float,
    min_fill: float,
) -> tuple[float, float, float] | None:
    candidates = plausible_blobs(
        mask,
        min_area=min_area,
        max_area=max_area,
        min_aspect=min_aspect,
        max_aspect=max_aspect,
        min_fill=min_fill,
    )
    return candidates[0] if candidates else None


def track_motion_blobs(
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
    on_missing: str = "omit",
):
    """Track the largest moving blob in a static-camera video.

    ``region`` is a fractional rectangle (x0, y0, x1, y1) restricting the
    search area. Frames without a plausible moving blob are omitted,
    interpolated, or reported as an error according to ``on_missing`` (via the
    shared finalizer). The score is the blob fill fraction; it is not a
    probability.
    """
    _validate_region(region)
    _validate_params(
        min_area=min_area,
        max_area=max_area,
        min_aspect=min_aspect,
        max_aspect=max_aspect,
        min_fill=min_fill,
        history=history,
        var_threshold=var_threshold,
        learning_rate=learning_rate,
        warmup_frames=warmup_frames,
        on_missing=on_missing,
    )

    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise TrackingError(f"could not open video: {video_path}")

    reported_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))

    x0, y0, x1, y1 = region
    left = max(0, min(int(round(x0 * width)), width - 1))
    top = max(0, min(int(round(y0 * height)), height - 1))
    right = max(left + 1, min(int(round(x1 * width)), width))
    bottom = max(top + 1, min(int(round(y1 * height)), height))

    background = cv2.createBackgroundSubtractorMOG2(
        history=history,
        varThreshold=var_threshold,
        detectShadows=detect_shadows,
    )
    kernel = np.ones((3, 3), np.uint8)

    points: list[TrackedPoint] = []
    warnings: list[str] = []
    decoder_time_valid = True
    last_decoder_time = -1.0
    frame_index = 0
    while True:
        ok, frame = capture.read()
        if not ok or frame is None:
            break
        timestamp_s = float(capture.get(cv2.CAP_PROP_POS_MSEC)) / 1000.0
        if not math.isfinite(timestamp_s) or timestamp_s < 0.0 or timestamp_s <= last_decoder_time:
            decoder_time_valid = False
        else:
            last_decoder_time = timestamp_s

        foreground = background.apply(frame, learningRate=learning_rate)
        if frame_index < warmup_frames:
            # Learn the background, but do not report detections while the
            # subtractor is still converging (the first mask is unreliable).
            frame_index += 1
            continue

        mask = cv2.morphologyEx(foreground, cv2.MORPH_OPEN, kernel)
        mask = cv2.morphologyEx(mask, cv2.MORPH_CLOSE, kernel)
        region_mask = np.zeros_like(mask)
        region_mask[top:bottom, left:right] = 255
        mask = cv2.bitwise_and(mask, region_mask)

        detection = _largest_plausible_blob(
            mask,
            min_area=min_area,
            max_area=max_area,
            min_aspect=min_aspect,
            max_aspect=max_aspect,
            min_fill=min_fill,
        )
        if detection is None:
            warnings.append(f"frame {frame_index}: no plausible moving blob found")
        else:
            centroid_x, centroid_y, fill = detection
            points.append(
                TrackedPoint(
                    frame_index,
                    timestamp_s,
                    centroid_x,
                    centroid_y,
                    fill,
                    METRIC,
                    PROVIDER,
                )
            )
        frame_index += 1

    capture.release()
    frame_count = max(frame_index, reported_frames if reported_frames > 0 else frame_index)
    return _finalize(
        source_id=Path(video_path).name,
        points=points,
        frame_count=frame_count,
        width=width,
        height=height,
        fps=fps,
        decoder_time_valid=decoder_time_valid,
        warnings=warnings,
        on_missing=on_missing,
        metric=METRIC,
        provider=PROVIDER,
    )
