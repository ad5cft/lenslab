"""Track and segment a user-selected image region through a video.

The user draws a box around one object (a ball, a leaf, a beaker...). This
module follows that selection frame by frame and records four things that the
rest of LensLab can turn into science:

* the object centre in pixels (``x_px``, ``y_px``);
* its bounding box and foreground area in pixels;
* its mean RGB / HSV / Lab colour;
* a provider score and which sub-provider produced the sample.

It is a transparent classical baseline: a local template matcher for rigid
motion plus a colour-distribution foreground segmenter (background ring vs
selected patch in Lab space) for changing/deforming objects such as a growing
leaf. No neural model or checkpoint is required, so it runs on CPU during a
hackathon demo and every number can be traced to a video frame and a box.

This is not ground truth. It is a provider that emits image-space measurements;
physical calibration, uncertainty and limitations are added downstream.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from .tracking import TrackedPoint, TrackingError, TrackingResult, _valid_bbox

PROVIDER = "lenslab_region_tracker"
SCORE_METRIC = "region_fill_fraction"
VALID_MODES = ("motion", "growth", "color")


@dataclass(frozen=True)
class RegionSample:
    frame_index: int
    timestamp_s: float
    x_px: float
    y_px: float
    width_px: float
    height_px: float
    bbox: tuple[int, int, int, int]
    area_px: float
    mean_rgb: tuple[float, float, float]
    mean_hsv: tuple[float, float, float]
    mean_lab: tuple[float, float, float]
    score: float
    source: str

    def as_dict(self) -> dict[str, Any]:
        return {
            "frame_index": self.frame_index,
            "timestamp_s": self.timestamp_s,
            "x_px": self.x_px,
            "y_px": self.y_px,
            "width_px": self.width_px,
            "height_px": self.height_px,
            "bbox": list(self.bbox),
            "area_px": self.area_px,
            "mean_rgb": list(self.mean_rgb),
            "mean_hsv": list(self.mean_hsv),
            "mean_lab": list(self.mean_lab),
            "score": self.score,
            "source": self.source,
        }


@dataclass(frozen=True)
class RegionTrackResult:
    source_id: str
    samples: tuple[RegionSample, ...]
    width: int
    height: int
    fps: float
    time_basis: str
    bbox: tuple[int, int, int, int]
    frame_count: int = 0
    sampled_frame_count: int = 0
    frame_stride: int = 1
    warnings: tuple[str, ...] = ()
    failure_status: str = "ok"
    provider: str = PROVIDER

    @property
    def coverage(self) -> float:
        if not self.samples:
            return 0.0
        denominator = self.sampled_frame_count or self.frame_count
        if denominator <= 0:
            return 0.0
        return min(1.0, len(self.samples) / float(denominator))

    def to_tracking_result(self) -> TrackingResult:
        points = tuple(
            TrackedPoint(
                frame_index=sample.frame_index,
                timestamp_s=sample.timestamp_s,
                x_px=sample.x_px,
                y_px=sample.y_px,
                match_score=sample.score,
                score_metric=SCORE_METRIC,
                score_provider=sample.source,
            )
            for sample in self.samples
        )
        return TrackingResult(
            source_id=self.source_id,
            points=points,
            width=self.width,
            height=self.height,
            fps=self.fps,
            time_basis=self.time_basis,
            warnings=self.warnings,
            failure_status=self.failure_status,
        )

    def as_payload(self) -> dict[str, Any]:
        return {
            "provider": self.provider,
            "source_id": self.source_id,
            "width": self.width,
            "height": self.height,
            "fps": self.fps,
            "time_basis": self.time_basis,
            "frame_count": self.frame_count,
            "tracked_frame_count": len(self.samples),
            "sampled_frame_count": self.sampled_frame_count,
            "frame_stride": self.frame_stride,
            "coverage": self.coverage,
            "failure_status": self.failure_status,
            "warnings": list(self.warnings),
            "samples": [sample.as_dict() for sample in self.samples],
        }


def _lab_stats(pixels: np.ndarray) -> tuple[np.ndarray, np.ndarray]:
    median = np.median(pixels, axis=0).astype(np.float32)
    mad = np.median(np.abs(pixels - median), axis=0).astype(np.float32) * 1.4826
    return median, np.maximum(mad, 5.0)


def _build_color_model(
    frame_lab: np.ndarray, bbox: tuple[int, int, int, int]
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray, bool]:
    height, width = frame_lab.shape[:2]
    x, y, box_width, box_height = bbox
    margin = max(8, int(max(box_width, box_height) * 0.8))
    left = max(0, x - margin)
    top = max(0, y - margin)
    right = min(width, x + box_width + margin)
    bottom = min(height, y + box_height + margin)
    ring = np.ones((bottom - top, right - left), dtype=bool)
    ring[y - top:y - top + box_height, x - left:x - left + box_width] = False
    background_pixels = frame_lab[top:bottom, left:right][ring]
    if background_pixels.size == 0:
        background_pixels = frame_lab.reshape(-1, 3)
    background_median, background_spread = _lab_stats(background_pixels)
    patch = frame_lab[y:y + box_height, x:x + box_width].reshape(-1, 3)
    distance_to_background = np.sum(
        ((patch - background_median) / background_spread) ** 2, axis=1
    )
    foreground = patch[distance_to_background > 9.0]
    contrast_ok = len(foreground) >= max(10, int(0.05 * len(patch)))
    if not contrast_ok:
        foreground = patch
    object_median, object_spread = _lab_stats(foreground)
    return object_median, object_spread, background_median, background_spread, contrast_ok


def _foreground_mask(
    lab: np.ndarray,
    object_median: np.ndarray,
    object_spread: np.ndarray,
    background_median: np.ndarray,
    background_spread: np.ndarray,
) -> np.ndarray:
    object_distance = np.sum(
        ((lab - object_median) / object_spread) ** 2, axis=2
    )
    background_distance = np.sum(
        ((lab - background_median) / background_spread) ** 2, axis=2
    )
    return ((object_distance < background_distance) & (object_distance < 16.0)).astype(np.uint8) * 255


def _pick_component(
    mask: np.ndarray,
    *,
    previous_center: tuple[float, float],
    offset_left: int,
    offset_top: int,
    max_distance: float,
    minimum_area: float,
) -> dict[str, Any] | None:
    count, labels, stats, centroids = cv2.connectedComponentsWithStats(mask)
    if count <= 1:
        return None
    local_cx = previous_center[0] - offset_left
    local_cy = previous_center[1] - offset_top
    best: str | None = None
    for index in range(1, count):
        area = float(stats[index, cv2.CC_STAT_AREA])
        if area < minimum_area:
            continue
        center_x, center_y = float(centroids[index][0]), float(centroids[index][1])
        distance = math.hypot(center_x - local_cx, center_y - local_cy)
        if distance > max_distance:
            continue
        score = math.sqrt(area) / (1.0 + 0.15 * distance)
        if best is None or score > best:
            best = index
    if best is None:
        return None
    index = int(best)
    left = int(stats[index, cv2.CC_STAT_LEFT]) + offset_left
    top = int(stats[index, cv2.CC_STAT_TOP]) + offset_top
    width = int(stats[index, cv2.CC_STAT_WIDTH])
    height = int(stats[index, cv2.CC_STAT_HEIGHT])
    area = float(stats[index, cv2.CC_STAT_AREA])
    center_x = float(centroids[index][0]) + offset_left
    center_y = float(centroids[index][1]) + offset_top
    fill = area / float(max(width * height, 1))
    return {
        "component": index,
        "labels": labels,
        "bbox": (left, top, width, height),
        "center": (center_x, center_y),
        "area": area,
        "score": float(min(1.0, max(0.0, fill))),
    }


def _mean_colors(
    frame_bgr: np.ndarray,
    frame_hsv: np.ndarray | None,
    frame_lab: np.ndarray | None,
    *,
    bbox: tuple[int, int, int, int],
    mask: np.ndarray | None = None,
    labels: np.ndarray | None = None,
    component: int | None = None,
    offset_left: int = 0,
    offset_top: int = 0,
) -> tuple[tuple[float, float, float], tuple[float, float, float], tuple[float, float, float]]:
    if (
        mask is not None
        and labels is not None
        and component is not None
        and frame_hsv is not None
        and frame_lab is not None
    ):
        selected = labels == component
        if selected.any():
            bgr_pixels = frame_bgr[offset_top:offset_top + mask.shape[0], offset_left:offset_left + mask.shape[1]][selected]
            hsv_pixels = frame_hsv[offset_top:offset_top + mask.shape[0], offset_left:offset_left + mask.shape[1]][selected]
            lab_pixels = frame_lab[offset_top:offset_top + mask.shape[0], offset_left:offset_left + mask.shape[1]][selected]
            rgb = bgr_pixels[:, ::-1].mean(axis=0)
            hsv = hsv_pixels.mean(axis=0)
            lab = lab_pixels.mean(axis=0)
            return (
                tuple(float(value) for value in rgb),
                tuple(float(value) for value in hsv),
                tuple(float(value) for value in lab),
            )
    x, y, box_width, box_height = bbox
    bgr_patch = frame_bgr[y:y + box_height, x:x + box_width]
    hsv_patch = (
        frame_hsv[y:y + box_height, x:x + box_width]
        if frame_hsv is not None
        else cv2.cvtColor(bgr_patch, cv2.COLOR_BGR2HSV)
    )
    lab_patch = (
        frame_lab[y:y + box_height, x:x + box_width]
        if frame_lab is not None
        else cv2.cvtColor(bgr_patch, cv2.COLOR_BGR2LAB)
    )
    rgb = bgr_patch.reshape(-1, 3)[:, ::-1].mean(axis=0)
    hsv = hsv_patch.reshape(-1, 3).mean(axis=0)
    lab = lab_patch.reshape(-1, 3).mean(axis=0)
    return (
        tuple(float(value) for value in rgb),
        tuple(float(value) for value in hsv),
        tuple(float(value) for value in lab),
    )


def track_selected_region(
    video_path: str | Path,
    bbox: tuple[int, int, int, int],
    *,
    mode: str = "motion",
    frame_stride: int = 1,
    start_time_s: float | None = None,
) -> RegionTrackResult:
    """Follow a user-drawn box and segment the selected object every sampled frame.

    When ``start_time_s`` is provided, the tracker seeks to that frame first so
    its template and colour model are initialized on the exact frame where the
    user drew the selection box, then tracks forward from there.
    """
    if mode not in VALID_MODES:
        raise TrackingError(f"mode must be one of {', '.join(VALID_MODES)}")
    if isinstance(frame_stride, bool) or not isinstance(frame_stride, int) or frame_stride < 1:
        raise TrackingError("frame_stride must be a positive integer")
    if start_time_s is not None:
        start_time_s = float(start_time_s)
        if not math.isfinite(start_time_s) or start_time_s < 0.0:
            raise TrackingError("start_time_s must be a non-negative finite number")
    capture = cv2.VideoCapture(str(video_path))
    if not capture.isOpened():
        raise TrackingError(f"could not open video: {video_path}")
    reported_frames = int(capture.get(cv2.CAP_PROP_FRAME_COUNT))
    fps = float(capture.get(cv2.CAP_PROP_FPS))
    width = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
    height = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
    start_frame_index = 0
    if start_time_s is not None and start_time_s > 0.0:
        capture.set(cv2.CAP_PROP_POS_MSEC, start_time_s * 1000.0)
        pos_frames = int(round(capture.get(cv2.CAP_PROP_POS_FRAMES)))
        if pos_frames > 0:
            start_frame_index = pos_frames
        elif math.isfinite(fps) and fps > 0.0:
            start_frame_index = int(round(start_time_s * fps))
    ok, first_frame = capture.read()
    if not ok or first_frame is None:
        capture.release()
        raise TrackingError("video contains no decodable frames at the selected timestamp")
    if not _valid_bbox(bbox, width, height):
        capture.release()
        raise TrackingError(f"initial bounding box {bbox} is outside {width}x{height} video")

    x, y, box_width, box_height = bbox
    first_time = float(capture.get(cv2.CAP_PROP_POS_MSEC)) / 1000.0
    decoder_time_valid = math.isfinite(first_time) and first_time >= 0.0
    if start_time_s is not None and start_time_s > 0.0 and (not decoder_time_valid or first_time < start_time_s * 0.5):
        first_time = start_time_s
        decoder_time_valid = False
    last_decoder_time = first_time if decoder_time_valid else (start_time_s or 0.0)

    first_gray = cv2.cvtColor(first_frame, cv2.COLOR_BGR2GRAY)
    template = first_gray[y:y + box_height, x:x + box_width].copy()
    first_hsv = cv2.cvtColor(first_frame, cv2.COLOR_BGR2HSV)
    first_lab = cv2.cvtColor(first_frame, cv2.COLOR_BGR2LAB).astype(np.float32)
    object_median, object_spread, background_median, background_spread, contrast_ok = _build_color_model(first_lab, bbox)
    warnings: list[str] = []
    if not contrast_ok:
        warnings.append("selected region has little colour contrast against its surround; segmentation may be unreliable")
    if frame_stride > 1:
        warnings.append(f"processed every {frame_stride}th frame; timestamps remain source-clock seconds")

    def frame_colors(frame_bgr: np.ndarray, frame_hsv: np.ndarray, frame_lab: np.ndarray, box: tuple[int, int, int, int], mask_info: dict[str, Any] | None, offset: tuple[int, int]):
        if mask_info is not None:
            return _mean_colors(
                frame_bgr, frame_hsv, frame_lab,
                bbox=box,
                mask=mask_info["mask"],
                labels=mask_info["labels"],
                component=mask_info["component"],
                offset_left=offset[0],
                offset_top=offset[1],
            )
        return _mean_colors(frame_bgr, frame_hsv, frame_lab, bbox=box)

    # Initial sample: segment inside the user's box to estimate the real object
    # area rather than the box area (the box usually includes some background).
    mask0 = _foreground_mask(first_lab, object_median, object_spread, background_median, background_spread)
    mask0[:y, :] = 0
    mask0[y + box_height:, :] = 0
    mask0[:, :x] = 0
    mask0[:, x + box_width:] = 0
    mask0 = cv2.morphologyEx(mask0, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
    mask0 = cv2.morphologyEx(mask0, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
    initial_component = _pick_component(
        mask0,
        previous_center=(x + box_width / 2.0, y + box_height / 2.0),
        offset_left=0,
        offset_top=0,
        max_distance=max(box_width, box_height) * 0.8,
        minimum_area=max(8.0, box_width * box_height * 0.01),
    )
    if initial_component is not None and mode in ("growth", "color"):
        initial_bbox = initial_component["bbox"]
        initial_center = initial_component["center"]
        initial_area = initial_component["area"]
        initial_mask_info = {**initial_component, "mask": mask0}
        initial_source = "color_segmentation"
        initial_score = initial_component["score"]
    else:
        initial_bbox = bbox
        initial_center = (x + box_width / 2.0, y + box_height / 2.0)
        initial_area = (
            float(initial_component["area"]) if initial_component is not None
            else float(box_width * box_height) * 0.5
        )
        initial_mask_info = (
            {**initial_component, "mask": mask0} if initial_component is not None else None
        )
        initial_source = "color_segmentation" if initial_component is not None else "initial_box"
        initial_score = initial_component["score"] if initial_component is not None else 0.5
    mean_rgb, mean_hsv, mean_lab = frame_colors(
        first_frame, first_hsv, first_lab,
        initial_bbox,
        initial_mask_info,
        (0, 0),
    )
    samples = [
        RegionSample(
            start_frame_index, first_time, float(initial_center[0]), float(initial_center[1]),
            float(initial_bbox[2]), float(initial_bbox[3]), tuple(int(v) for v in initial_bbox),
            float(initial_area), mean_rgb, mean_hsv, mean_lab,
            float(initial_score), initial_source,
        )
    ]
    previous_bbox = initial_bbox
    previous_center = initial_center
    initial_object_area = max(float(initial_area), 8.0)
    missed_frames = 0
    frame_index = start_frame_index + 1
    processed_frames = 1
    minimum_area = max(8.0, initial_object_area * 0.08)
    max_frame_area = float(width * height)

    while True:
        ok, frame = capture.read()
        if not ok or frame is None:
            break
        timestamp_s = float(capture.get(cv2.CAP_PROP_POS_MSEC)) / 1000.0
        if not math.isfinite(timestamp_s) or timestamp_s < 0.0 or timestamp_s <= last_decoder_time:
            decoder_time_valid = False
        else:
            last_decoder_time = timestamp_s
        if frame_stride > 1 and frame_index % frame_stride != 0:
            frame_index += 1
            continue
        processed_frames += 1

        frame_hsv: np.ndarray | None = None
        frame_lab: np.ndarray | None = None
        template_score = -1.0
        template_bbox: tuple[int, int, int, int] | None = None
        color_component: dict[str, Any] | None = None
        color_mask: np.ndarray | None = None
        color_valid = False
        search_left = max(0, int(previous_center[0] - previous_bbox[2] / 2.0 - 18))
        search_top = max(0, int(previous_center[1] - previous_bbox[3] / 2.0 - 18))

        def match_template_once() -> tuple[float, tuple[int, int, int, int] | None]:
            gray = cv2.cvtColor(frame, cv2.COLOR_BGR2GRAY)
            radius = max(32, int(max(previous_bbox[2], previous_bbox[3]) * 2.0)) * (2 ** min(missed_frames, 2))
            radius = min(radius, max(width, height))
            left = max(0, previous_bbox[0] - radius)
            top = max(0, previous_bbox[1] - radius)
            right = min(width, previous_bbox[0] + previous_bbox[2] + radius)
            bottom = min(height, previous_bbox[1] + previous_bbox[3] + radius)
            region = gray[top:bottom, left:right]
            if region.shape[0] < box_height or region.shape[1] < box_width:
                return -1.0, None
            scores = cv2.matchTemplate(region, template, cv2.TM_CCOEFF_NORMED)
            _, max_score, _, max_location = cv2.minMaxLoc(scores)
            if not math.isfinite(max_score):
                return -1.0, None
            score = float(max_score)
            if score >= 0.28:
                return score, (
                    left + int(max_location[0]),
                    top + int(max_location[1]),
                    box_width,
                    box_height,
                )
            return score, None

        need_color_pass = mode in ("growth", "color") or contrast_ok
        if mode == "motion":
            template_score, template_bbox = match_template_once()
            template_valid = template_bbox is not None
            if not contrast_ok:
                need_color_pass = not (template_valid and template_score >= 0.55)
        else:
            template_valid = False

        if need_color_pass:
            frame_hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
            frame_lab = cv2.cvtColor(frame, cv2.COLOR_BGR2LAB).astype(np.float32)
            margin = int(max(previous_bbox[2], previous_bbox[3]) * (1.0 + 0.5 * min(missed_frames, 3))) + 18
            search_left = max(0, int(previous_center[0] - previous_bbox[2] / 2.0 - margin))
            search_top = max(0, int(previous_center[1] - previous_bbox[3] / 2.0 - margin))
            search_right = min(width, int(previous_center[0] + previous_bbox[2] / 2.0 + margin))
            search_bottom = min(height, int(previous_center[1] + previous_bbox[3] / 2.0 + margin))
            roi_lab = frame_lab[search_top:search_bottom, search_left:search_right]
            if roi_lab.size:
                color_mask = _foreground_mask(
                    roi_lab, object_median, object_spread, background_median, background_spread
                )
                color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_OPEN, np.ones((3, 3), np.uint8))
                color_mask = cv2.morphologyEx(color_mask, cv2.MORPH_CLOSE, np.ones((7, 7), np.uint8))
                color_component = _pick_component(
                    color_mask,
                    previous_center=previous_center,
                    offset_left=search_left,
                    offset_top=search_top,
                    max_distance=max(previous_bbox[2], previous_bbox[3]) * 1.5 + margin,
                    minimum_area=minimum_area,
                )
                if color_component is not None and color_component["area"] > max_frame_area * 0.65:
                    color_component = None
            color_valid = color_component is not None

        if mode in ("growth", "color") and not color_valid:
            template_score, template_bbox = match_template_once()
            template_valid = template_bbox is not None

        chosen_bbox: tuple[int, int, int, int] | None = None
        chosen_center: tuple[float, float] | None = None
        chosen_area: float | None = None
        chosen_source = "none"
        chosen_score = 0.0
        chosen_mask_info: dict[str, Any] | None = None
        mask_offset = (search_left, search_top)

        if mode in ("growth", "color"):
            if color_valid:
                chosen_bbox = color_component["bbox"]
                chosen_center = color_component["center"]
                chosen_area = color_component["area"]
                chosen_source = "color_segmentation"
                chosen_score = color_component["score"]
                chosen_mask_info = {**color_component, "mask": color_mask}
            elif template_valid:
                chosen_bbox = template_bbox
                chosen_center = (
                    template_bbox[0] + template_bbox[2] / 2.0,
                    template_bbox[1] + template_bbox[3] / 2.0,
                )
                chosen_area = float(template_bbox[2] * template_bbox[3]) * 0.5
                chosen_source = "template_matching"
                chosen_score = max(0.0, template_score)
        else:
            # Motion mode: when the object has clear colour contrast against its
            # surround, combine template matching with colour segmentation so a
            # large box containing static background cannot pull the track off
            # a moving ball.
            if template_valid:
                tcx = template_bbox[0] + template_bbox[2] / 2.0
                tcy = template_bbox[1] + template_bbox[3] / 2.0
                chosen_bbox = template_bbox
                chosen_center = (tcx, tcy)
                chosen_area = float(template_bbox[2] * template_bbox[3]) * 0.5
                chosen_source = "template_matching"
                chosen_score = max(0.0, template_score)
                if color_valid:
                    c_b = color_component["bbox"]
                    c_center = color_component["center"]
                    c_area = color_component["area"]
                    near = math.hypot(c_center[0] - tcx, c_center[1] - tcy) <= max(previous_bbox[2], previous_bbox[3]) * 0.75
                    plausible_area = 0.25 * initial_object_area <= c_area <= 4.0 * initial_object_area
                    if near and plausible_area and color_component["score"] >= 0.25:
                        chosen_center = c_center
                        chosen_bbox = c_b
                        chosen_area = c_area
                        chosen_score = color_component["score"]
                        chosen_source = "template+color"
                        chosen_mask_info = {**color_component, "mask": color_mask}
                    elif contrast_ok and plausible_area and color_component["score"] >= 0.45:
                        chosen_center = c_center
                        chosen_bbox = c_b
                        chosen_area = c_area
                        chosen_score = color_component["score"]
                        chosen_source = "color_segmentation"
                        chosen_mask_info = {**color_component, "mask": color_mask}
            elif color_valid:
                chosen_bbox = color_component["bbox"]
                chosen_center = color_component["center"]
                chosen_area = color_component["area"]
                chosen_source = "color_segmentation"
                chosen_score = color_component["score"]
                chosen_mask_info = {**color_component, "mask": color_mask}

        if chosen_bbox is None or chosen_center is None or chosen_area is None:
            missed_frames += 1
            warnings.append(f"frame {frame_index}: target not found")
            frame_index += 1
            continue
        if missed_frames:
            warnings.append(f"frame {frame_index}: reacquired target after {missed_frames} missed frame(s)")
            missed_frames = 0
        mean_rgb, mean_hsv, mean_lab = frame_colors(
            frame, frame_hsv, frame_lab,
            chosen_bbox,
            chosen_mask_info,
            mask_offset,
        )
        samples.append(RegionSample(
            frame_index, timestamp_s,
            float(chosen_center[0]), float(chosen_center[1]),
            float(chosen_bbox[2]), float(chosen_bbox[3]),
            tuple(int(v) for v in chosen_bbox),
            float(chosen_area), mean_rgb, mean_hsv, mean_lab,
            float(chosen_score), chosen_source,
        ))
        previous_bbox = chosen_bbox
        previous_center = chosen_center
        frame_index += 1

    capture.release()
    frame_count = max(frame_index, 1)
    sampled_frames = max(processed_frames, 1)
    if len(samples) < 2:
        raise TrackingError("fewer than two frames produced a region track; adjust the selection box")
    if not decoder_time_valid:
        if not math.isfinite(fps) or fps <= 0.0:
            raise TrackingError("video provides neither monotonic timestamps nor a usable FPS fallback")
        warnings.append("decoder timestamps were missing or non-monotonic; constant-FPS timestamps used")
        samples = [
            RegionSample(
                sample.frame_index, sample.frame_index / fps,
                sample.x_px, sample.y_px, sample.width_px, sample.height_px,
                sample.bbox, sample.area_px, sample.mean_rgb, sample.mean_hsv,
                sample.mean_lab, sample.score, sample.source,
            )
            for sample in samples
        ]
    timestamps = [sample.timestamp_s for sample in samples]
    if any(second <= first for first, second in zip(timestamps, timestamps[1:])):
        raise TrackingError("timestamps are not strictly increasing after region tracking")
    coverage = len(samples) / float(sampled_frames) if sampled_frames else 0.0
    if coverage < 0.5:
        raise TrackingError(
            f"region tracker lost the selection ({len(samples)}/{sampled_frames} sampled frames tracked); redraw the box"
        )
    failure_status = "ok" if len(samples) >= sampled_frames else "degraded"
    return RegionTrackResult(
        source_id=Path(video_path).name,
        samples=tuple(samples),
        width=width,
        height=height,
        fps=fps,
        time_basis="decoder_presentation_timestamp" if decoder_time_valid else "frame_index_over_reported_fps",
        bbox=bbox,
        frame_count=frame_count,
        sampled_frame_count=sampled_frames,
        frame_stride=frame_stride,
        warnings=tuple(warnings),
        failure_status=failure_status,
    )


__all__ = [
    "PROVIDER",
    "RegionSample",
    "RegionTrackResult",
    "VALID_MODES",
    "track_selected_region",
]
