"""Ground-truth reference and codec-aware rendered video benchmarks.

The synthetic evaluation harness validates the measurement kernel against ideal
observations. This module adds two Stages-3-oriented tools:

* ``render_bouncing_ball_clip`` / ``run_rendered_benchmark`` render compressed
  video from known physics and measure end-to-end pipeline errors (perception +
  measurement + derived estimates), including quantization/codec effects.
* ``run_reference_manifest`` evaluates one or more clips against user-supplied
  reference annotations (timestamped image-space positions plus optional truth
  metrics/events). Real-footage results are only as trustworthy as the supplied
  reference annotations; the report records that limitation explicitly.
"""

from __future__ import annotations

import csv
import json
import math
import tempfile
from pathlib import Path
from typing import Any

import numpy as np

from lenslab_pipeline import run_pipeline

from .versions import runtime_versions

DEFAULT_POSITION_RMSE_PX = 3.0
DEFAULT_POSITION_MAE_PX = 2.0
DEFAULT_RELATIVE_METRIC_TOLERANCE = 0.25

REFERENCE_LIMITATIONS = [
    "reference annotations are user-supplied; reported errors are only as trustworthy as those annotations",
    "frame timestamp alignment between reference and tracking must be verified for variable-frame-rate footage",
    "passing a reference benchmark validates the tested clips/conditions, not general real-world accuracy",
]

RENDERED_LIMITATIONS = [
    "rendered clips use simplified synthetic backgrounds and controlled lighting, not natural footage",
    "codec artifacts are represented by the local OpenCV MJPG encoder only",
    "passing rendered checks does not validate general perception or physical accuracy on real footage",
]


class ReferenceValidationError(ValueError):
    """A reference manifest or truth file is malformed."""


def _truth_xy(item: dict[str, Any]) -> tuple[float, float]:
    if "x_px" in item and "y_px" in item:
        return float(item["x_px"]), float(item["y_px"])
    coordinates = item.get("coordinates")
    if isinstance(coordinates, (list, tuple)) and len(coordinates) == 2:
        return float(coordinates[0]), float(coordinates[1])
    raise ReferenceValidationError("truth observation requires x_px/y_px or coordinates [x, y]")


def write_truth_csv(path: str | Path, observations: list[dict[str, Any]]) -> Path:
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    with destination.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(["timestamp_s", "x_px", "y_px"])
        for item in observations:
            x, y = _truth_xy(item)
            writer.writerow([f"{float(item['timestamp_s']):.9f}", f"{x:.6f}", f"{y:.6f}"])
    return destination


def load_truth_csv(path: str | Path) -> list[dict[str, float]]:
    source = Path(path)
    if not source.is_file():
        raise ReferenceValidationError(f"truth CSV does not exist: {source}")
    rows: list[dict[str, float]] = []
    with source.open(newline="", encoding="utf-8") as handle:
        reader = csv.DictReader(handle)
        if reader.fieldnames is None:
            raise ReferenceValidationError("truth CSV is empty")
        fields = {name.strip() for name in reader.fieldnames}
        if not {"timestamp_s", "x_px", "y_px"} <= fields:
            raise ReferenceValidationError("truth CSV requires timestamp_s,x_px,y_px columns")
        for line_number, row in enumerate(reader, start=2):
            try:
                timestamp = float(row["timestamp_s"])
                x = float(row["x_px"])
                y = float(row["y_px"])
            except (TypeError, ValueError) as error:
                raise ReferenceValidationError(f"truth CSV line {line_number}: {error}") from error
            if not all(math.isfinite(value) for value in (timestamp, x, y)):
                raise ReferenceValidationError(f"truth CSV line {line_number}: non-finite value")
            rows.append({"timestamp_s": timestamp, "x_px": x, "y_px": y})
    if not rows:
        raise ReferenceValidationError("truth CSV contains no observations")
    rows.sort(key=lambda item: item["timestamp_s"])
    return rows


def compare_track_to_truth(
    truth: list[dict[str, float]],
    points: list[Any],
    *,
    match_tolerance_s: float | None = None,
) -> dict[str, Any]:
    """Match tracked points to reference observations by nearest timestamp."""
    if not truth:
        raise ReferenceValidationError("truth observations are empty")
    if match_tolerance_s is None:
        intervals = [
            second["timestamp_s"] - first["timestamp_s"]
            for first, second in zip(truth, truth[1:])
            if second["timestamp_s"] > first["timestamp_s"]
        ]
        median_dt = sorted(intervals)[len(intervals) // 2] if intervals else 0.05
        match_tolerance_s = max(0.5 * median_dt, 1e-6)
    ordered_points = sorted(points, key=lambda point: float(point.timestamp_s))
    matched: list[dict[str, float]] = []
    used_point_indices: set[int] = set()
    unmatched_truth = []
    truth_rows: list[dict[str, Any]] = []
    for row in truth:
        x, y = _truth_xy(row)
        truth_rows.append({
            "timestamp_s": float(row["timestamp_s"]),
            "x_px": x,
            "y_px": y,
        })
    for row in truth_rows:
        best_index = None
        best_delta = None
        for index, point in enumerate(ordered_points):
            delta = abs(float(point.timestamp_s) - row["timestamp_s"])
            if delta <= match_tolerance_s and (best_delta is None or delta < best_delta):
                best_index = index
                best_delta = delta
        if best_index is None:
            unmatched_truth.append(row)
            continue
        point = ordered_points[best_index]
        used_point_indices.add(best_index)
        dx = float(point.x_px) - row["x_px"]
        dy = float(point.y_px) - row["y_px"]
        matched.append({
            "truth_timestamp_s": row["timestamp_s"],
            "tracked_timestamp_s": float(point.timestamp_s),
            "time_delta_s": float(point.timestamp_s) - row["timestamp_s"],
            "dx_px": dx,
            "dy_px": dy,
            "error_px": math.hypot(dx, dy),
        })
    errors = [item["error_px"] for item in matched]
    sorted_errors = sorted(errors)
    p95 = sorted_errors[min(len(sorted_errors) - 1, int(round(0.95 * (len(sorted_errors) - 1))))] if sorted_errors else None
    return {
        "truth_observations": len(truth),
        "tracked_observations": len(ordered_points),
        "matched_observations": len(matched),
        "unmatched_truth_observations": len(unmatched_truth),
        "extra_tracked_observations": len(ordered_points) - len(used_point_indices),
        "coverage_of_truth": len(matched) / len(truth) if truth else 0.0,
        "match_tolerance_s": match_tolerance_s,
        "position_rmse_px": float(np.sqrt(np.mean(np.square(errors)))) if errors else None,
        "position_mae_px": float(np.mean(errors)) if errors else None,
        "position_max_px": max(errors) if errors else None,
        "position_p95_px": p95,
        "bias_x_px": float(np.mean([item["dx_px"] for item in matched])) if matched else None,
        "bias_y_px": float(np.mean([item["dy_px"] for item in matched])) if matched else None,
        "matched": matched,
    }


def _metric_error(predicted: Any, truth: float) -> dict[str, Any] | None:
    if predicted is None or not isinstance(predicted, (int, float)) or not math.isfinite(float(predicted)):
        return None
    absolute = float(predicted) - float(truth)
    relative = abs(absolute) / abs(float(truth)) if abs(float(truth)) > 1e-12 else None
    return {
        "predicted": float(predicted),
        "truth": float(truth),
        "absolute_error": absolute,
        "relative_error": relative,
    }


def run_reference_manifest(
    manifest_path: str | Path,
    *,
    use_rust: bool = True,
) -> dict[str, Any]:
    """Evaluate clips against user-supplied reference annotations."""
    manifest_file = Path(manifest_path)
    if not manifest_file.is_file():
        raise ReferenceValidationError(f"manifest does not exist: {manifest_file}")
    try:
        manifest = json.loads(manifest_file.read_text())
    except (OSError, json.JSONDecodeError) as error:
        raise ReferenceValidationError(f"could not read manifest JSON: {error}") from error
    if not isinstance(manifest, dict) or manifest.get("schema_version") != 1:
        raise ReferenceValidationError("manifest requires schema_version: 1")
    clips_spec = manifest.get("clips")
    if not isinstance(clips_spec, list) or not clips_spec:
        raise ReferenceValidationError("manifest requires a non-empty clips list")
    base = manifest_file.parent
    reports: list[dict[str, Any]] = []
    for clip_index, spec in enumerate(clips_spec):
        if not isinstance(spec, dict):
            raise ReferenceValidationError(f"clip {clip_index} must be an object")
        clip_id = str(spec.get("id") or f"clip-{clip_index}")
        video_value = spec.get("video")
        if not isinstance(video_value, str):
            raise ReferenceValidationError(f"clip {clip_id}: video path is required")
        video_path = (base / video_value).resolve() if not Path(video_value).is_absolute() else Path(video_value)
        if not video_path.is_file():
            raise ReferenceValidationError(f"clip {clip_id}: video does not exist: {video_path}")
        truth_spec = spec.get("truth")
        if not isinstance(truth_spec, dict):
            raise ReferenceValidationError(f"clip {clip_id}: truth object is required")
        if isinstance(truth_spec.get("observations"), list):
            truth = []
            for item in truth_spec["observations"]:
                if not isinstance(item, dict):
                    raise ReferenceValidationError(f"clip {clip_id}: malformed inline observation")
                coordinates = item.get("coordinates")
                if not isinstance(coordinates, (list, tuple)) or len(coordinates) != 2:
                    raise ReferenceValidationError(f"clip {clip_id}: inline coordinates must be [x, y]")
                truth.append({
                    "timestamp_s": float(item["timestamp_s"]),
                    "x_px": float(coordinates[0]),
                    "y_px": float(coordinates[1]),
                })
            truth.sort(key=lambda item: item["timestamp_s"])
        elif isinstance(truth_spec.get("observations_csv"), str):
            csv_path = Path(truth_spec["observations_csv"])
            if not csv_path.is_absolute():
                csv_path = base / csv_path
            truth = load_truth_csv(csv_path)
        else:
            raise ReferenceValidationError(
                f"clip {clip_id}: truth requires observations_csv or observations"
            )
        with tempfile.TemporaryDirectory() as directory:
            output = run_pipeline(
                video_path,
                method=str(spec.get("method") or "auto"),
                region=tuple(spec["region"]) if spec.get("region") is not None else None,
                bbox=tuple(spec["bbox"]) if spec.get("bbox") is not None else None,
                tracking_options=spec.get("tracking") if isinstance(spec.get("tracking"), dict) else None,
                calibration=spec.get("calibration") if isinstance(spec.get("calibration"), dict) else None,
                segment_arcs=bool(spec.get("segment_arcs", True)),
                max_objects=int(spec.get("max_objects", 1)),
                output_dir=Path(directory) / "output",
                render=False,
                use_rust=use_rust,
            )
        if not output.raw_tracks:
            raise ReferenceValidationError(f"clip {clip_id}: pipeline produced no track")
        track_report = compare_track_to_truth(
            truth,
            list(output.raw_tracks[0].points),
            match_tolerance_s=spec.get("match_tolerance_s"),
        )
        tolerances = spec.get("tolerances") if isinstance(spec.get("tolerances"), dict) else {}
        checks: list[dict[str, Any]] = []

        def record(name: str, passed: bool, details: dict[str, Any]) -> None:
            checks.append({"name": name, "passed": bool(passed), **details})

        coverage_min = float(tolerances.get("min_coverage", 0.9))
        record("track_coverage", track_report["coverage_of_truth"] >= coverage_min, {
            "coverage": track_report["coverage_of_truth"], "minimum": coverage_min,
        })
        rmse_tolerance = float(tolerances.get("position_rmse_px", DEFAULT_POSITION_RMSE_PX))
        record("position_rmse", track_report["position_rmse_px"] is not None
               and track_report["position_rmse_px"] <= rmse_tolerance, {
            "position_rmse_px": track_report["position_rmse_px"], "tolerance": rmse_tolerance,
        })
        mae_tolerance = float(tolerances.get("position_mae_px", DEFAULT_POSITION_MAE_PX))
        record("position_mae", track_report["position_mae_px"] is not None
               and track_report["position_mae_px"] <= mae_tolerance, {
            "position_mae_px": track_report["position_mae_px"], "tolerance": mae_tolerance,
        })
        metrics_report: dict[str, Any] = {}
        truth_metrics = truth_spec.get("metrics") if isinstance(truth_spec.get("metrics"), dict) else {}
        metric_tolerances = tolerances.get("metrics") if isinstance(tolerances.get("metrics"), dict) else {}
        for metric_name, truth_value in truth_metrics.items():
            predicted = output.derived.get(metric_name)
            comparison = _metric_error(predicted, float(truth_value))
            metrics_report[metric_name] = comparison
            tolerance = float(metric_tolerances.get(metric_name, DEFAULT_RELATIVE_METRIC_TOLERANCE))
            if comparison is None:
                record(f"metric_{metric_name}", False, {"note": "metric unavailable from pipeline"})
            else:
                relative = comparison["relative_error"]
                within = relative is not None and relative <= tolerance
                record(f"metric_{metric_name}", within, {
                    "predicted": comparison["predicted"],
                    "truth": comparison["truth"],
                    "relative_error": relative,
                    "tolerance": tolerance,
                })
        event_truth = truth_spec.get("event") if isinstance(truth_spec.get("event"), dict) else None
        if event_truth and event_truth.get("time_s") is not None:
            target = float(event_truth["time_s"])
            bounce_times = [float(value) for value in (output.derived.get("bounce_times_s") or [])]
            nearest = min(bounce_times, key=lambda value: abs(value - target)) if bounce_times else None
            error = abs(nearest - target) if nearest is not None else None
            tolerance = float(tolerances.get("event_time_error_s", 0.1))
            record("event_time", error is not None and error <= tolerance, {
                "truth_time_s": target,
                "nearest_detected_s": nearest,
                "error_s": error,
                "tolerance_s": tolerance,
            })
        failed = [check for check in checks if not check["passed"]]
        reports.append({
            "id": clip_id,
            "video": str(video_path),
            "method": output.method,
            "provider": output.provider,
            "track_comparison": {
                key: value for key, value in track_report.items() if key != "matched"
            },
            "matched_samples": track_report["matched"][:20],
            "metrics": metrics_report,
            "derived": output.derived,
            "checks": checks,
            "summary": {
                "checks_passed": len(checks) - len(failed),
                "checks_total": len(checks),
                "failed_checks": [check["name"] for check in failed],
                "passed": not failed,
            },
        })
    all_checks = [check for clip in reports for check in clip["checks"]]
    failed_checks = [
        {"clip": clip["id"], "check": check["name"], **{k: v for k, v in check.items() if k not in ("name", "passed")}}
        for clip in reports
        for check in clip["checks"]
        if not check["passed"]
    ]
    return {
        "schema_version": 1,
        "report_kind": "reference_validation",
        "manifest": str(manifest_file),
        "versions": runtime_versions(),
        "limitations": list(REFERENCE_LIMITATIONS),
        "summary": {
            "clip_count": len(reports),
            "checks_passed": sum(1 for check in all_checks if check["passed"]),
            "checks_total": len(all_checks),
            "failed_checks": failed_checks,
            "passed": not failed_checks,
        },
        "clips": reports,
    }


def render_bouncing_ball_clip(
    path: str | Path,
    *,
    width: int = 160,
    height: int = 120,
    fps: float = 20.0,
    frames: int = 80,
    gravity: float = 600.0,
    floor_y: float = 100.0,
    apex_height: float = 27.0,
    restitution: float = 1.0,
    radius: int = 8,
    noise_sigma: float = 0.0,
    seed: int = 0,
    blur_sigma: float = 0.0,
    camera_motion_amplitude_px: float = 0.0,
    camera_motion_frequency_hz: float = 1.0,
    occlusion_frames: list[int] | tuple[int, ...] | None = None,
) -> dict[str, Any]:
    """Render a deterministic bouncing-ball video and return its ground truth.

    Perturbation options support the Stage-3 validation corpus: Gaussian blur,
    sinusoidal camera motion applied to both scene and target truth, and target
    occlusion (the ball is not drawn on listed frames, so perception must omit
    or recover rather than invent it). Truth coordinates are displayed pixel
    coordinates including camera motion; the report records those conditions.
    """
    try:
        import cv2
    except ImportError as error:  # pragma: no cover
        raise RuntimeError("OpenCV is required to render benchmark clips") from error
    if frames < 4 or fps <= 0 or width < 32 or height < 32:
        raise ValueError("invalid rendered clip dimensions or frame count")
    if gravity <= 0 or apex_height <= 0 or not 0.0 <= restitution <= 1.0:
        raise ValueError("invalid rendered physics parameters")
    if not math.isfinite(blur_sigma) or blur_sigma < 0.0:
        raise ValueError("blur_sigma must be finite and non-negative")
    if not math.isfinite(camera_motion_amplitude_px) or camera_motion_amplitude_px < 0.0:
        raise ValueError("camera_motion_amplitude_px must be finite and non-negative")
    if not math.isfinite(camera_motion_frequency_hz) or camera_motion_frequency_hz < 0.0:
        raise ValueError("camera_motion_frequency_hz must be finite and non-negative")
    occluded = {int(index) for index in (occlusion_frames or [])}
    destination = Path(path)
    destination.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(
        str(destination), cv2.VideoWriter_fourcc(*"MJPG"), float(fps), (int(width), int(height))
    )
    if not writer.isOpened():  # pragma: no cover
        raise RuntimeError("OpenCV MJPG encoder is unavailable")
    rng = np.random.default_rng(seed)
    launch_speed = math.sqrt(2.0 * gravity * apex_height)
    bounce_times = [0.0]
    bounce_speeds = [launch_speed]
    current_time = 0.0
    current_speed = launch_speed
    while current_time < frames / fps + 1.0:
        current_time += 2.0 * current_speed / gravity
        current_speed *= restitution
        bounce_times.append(current_time)
        bounce_speeds.append(current_speed)
        if current_speed < 1.0:
            break
    background = np.zeros((int(height), int(width), 3), dtype=np.uint8)
    background[:, :, 0] = 22
    background[:, :, 1] = 18
    background[:, :, 2] = 16
    # Static low-contrast texture so the frame is not a perfectly flat synthetic background.
    for stripe in range(0, width, 24):
        background[:, stripe:stripe + 12, :] = np.clip(background[:, stripe:stripe + 12, :].astype(int) + 3, 0, 255).astype(np.uint8)
    observations: list[dict[str, Any]] = []
    center_x = width / 2.0
    for frame_index in range(int(frames)):
        timestamp = frame_index / float(fps)
        bounce_index = 0
        while bounce_index + 1 < len(bounce_times) and timestamp >= bounce_times[bounce_index + 1]:
            bounce_index += 1
        elapsed = timestamp - bounce_times[bounce_index]
        speed = bounce_speeds[bounce_index]
        y = floor_y - speed * elapsed + 0.5 * gravity * elapsed * elapsed
        y = min(max(y, float(radius)), float(height - radius - 1))
        if camera_motion_amplitude_px > 0.0:
            phase = 2.0 * math.pi * camera_motion_frequency_hz * timestamp
            camera_dx = camera_motion_amplitude_px * math.sin(phase + 0.3)
            camera_dy = 0.5 * camera_motion_amplitude_px * math.cos(phase)
        else:
            camera_dx = 0.0
            camera_dy = 0.0
        displayed_x = float(np.clip(center_x + camera_dx, radius + 1.0, width - radius - 1.0))
        displayed_y = float(np.clip(y + camera_dy, radius + 1.0, height - radius - 1.0))
        frame = background.copy()
        if camera_motion_amplitude_px > 0.0:
            frame = np.roll(
                frame,
                (int(round(camera_dy)), int(round(camera_dx))),
                axis=(0, 1),
            )
        if frame_index not in occluded:
            cv2.circle(
                frame,
                (int(round(displayed_x)), int(round(displayed_y))),
                int(radius),
                (255, 255, 255),
                -1,
            )
        if blur_sigma > 0.0:
            kernel = max(3, int(round(2.0 * math.ceil(2.0 * blur_sigma) + 1)))
            frame = cv2.GaussianBlur(frame, (kernel, kernel), float(blur_sigma))
        if noise_sigma > 0.0:
            noisy = frame.astype(np.float32) + rng.normal(0.0, noise_sigma, frame.shape)
            frame = np.clip(noisy, 0, 255).astype(np.uint8)
        writer.write(frame)
        observations.append({
            "id": f"truth-{frame_index}",
            "timestamp_s": timestamp,
            "coordinates": [displayed_x, displayed_y],
        })
    writer.release()
    impacts = bounce_times[1:] if restitution >= 1.0 else bounce_times[1:]
    intervals = [
        later - earlier for earlier, later in zip(bounce_times, bounce_times[1:])
    ]
    return {
        "video": str(destination),
        "width": int(width),
        "height": int(height),
        "fps": float(fps),
        "frame_count": int(frames),
        "gravity_px_s2": float(gravity),
        "coefficient_of_restitution": float(restitution),
        "bounce_times_s": impacts,
        "bounce_interval_s": float(intervals[0]) if intervals else None,
        "peak_speed_px_s": float(launch_speed),
        "vertical_range_px": float(apex_height),
        "blur_sigma": float(blur_sigma),
        "camera_motion_amplitude_px": float(camera_motion_amplitude_px),
        "camera_motion_frequency_hz": float(camera_motion_frequency_hz),
        "occlusion_frame_count": len(occluded),
        "observations": observations,
    }


def run_rendered_benchmark(
    *,
    use_rust: bool = True,
    scenarios: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Render ground-truth clips, run the pipeline, and report end-to-end errors."""
    if scenarios is None:
        scenarios = [
            {
                "id": "bounce_base",
                "width": 160,
                "height": 120,
                "fps": 20.0,
                "frames": 80,
                "gravity": 600.0,
                "floor_y": 100.0,
                "apex_height": 27.0,
                "restitution": 1.0,
            },
            {
                "id": "bounce_small_restitution_noise",
                "width": 200,
                "height": 140,
                "fps": 25.0,
                "frames": 100,
                "gravity": 750.0,
                "floor_y": 118.0,
                "apex_height": 34.0,
                "restitution": 0.85,
                "noise_sigma": 1.0,
                "seed": 3,
            },
        ]
    reports: list[dict[str, Any]] = []
    with tempfile.TemporaryDirectory() as directory:
        for index, scenario in enumerate(scenarios):
            settings = dict(scenario)
            scenario_id = str(settings.pop("id", f"scenario-{index}"))
            truth = render_bouncing_ball_clip(Path(directory) / f"{scenario_id}.avi", **settings)
            output = run_pipeline(
                truth["video"],
                method="bright_blob",
                output_dir=Path(directory) / f"{scenario_id}.out",
                render=False,
                use_rust=use_rust,
                analysis_id=scenario_id,
            )
            track_report = compare_track_to_truth(
                truth["observations"], list(output.raw_tracks[0].points)
            )
            checks: list[dict[str, Any]] = []

            def record(name: str, passed: bool, details: dict[str, Any]) -> None:
                checks.append({"name": name, "passed": bool(passed), **details})

            coverage = track_report["coverage_of_truth"]
            record("track_coverage", coverage >= 0.9, {"coverage": coverage, "minimum": 0.9})
            record(
                "position_rmse",
                track_report["position_rmse_px"] is not None
                and track_report["position_rmse_px"] <= 2.5,
                {"position_rmse_px": track_report["position_rmse_px"], "tolerance": 2.5},
            )
            metrics_report: dict[str, Any] = {}
            for name, truth_name, tolerance in (
                ("gravity_px_s2_median", "gravity_px_s2", 0.25),
                ("coefficient_of_restitution_median", "coefficient_of_restitution", 0.25),
                ("bounce_interval_s_median", "bounce_interval_s", 0.25),
            ):
                truth_value = truth.get(truth_name)
                if truth_value is None:
                    continue
                comparison = _metric_error(output.derived.get(name), float(truth_value))
                metrics_report[name] = comparison
                if comparison is None:
                    record(f"metric_{name}", False, {"note": "metric unavailable"})
                else:
                    relative = comparison["relative_error"]
                    if name.startswith("coefficient"):
                        error = abs(comparison["absolute_error"])
                        record(f"metric_{name}", error <= tolerance, {
                            "predicted": comparison["predicted"],
                            "truth": comparison["truth"],
                            "absolute_error": comparison["absolute_error"],
                            "tolerance": tolerance,
                        })
                    else:
                        record(f"metric_{name}", relative is not None and relative <= tolerance, {
                            "predicted": comparison["predicted"],
                            "truth": comparison["truth"],
                            "relative_error": relative,
                            "tolerance": tolerance,
                        })
            confirmed = int(output.derived.get("confirmed_bounce_count", 0))
            record("confirmed_bounces", confirmed >= 1, {"confirmed_bounce_count": confirmed, "minimum": 1})
            failed = [check for check in checks if not check["passed"]]
            reports.append({
                "id": scenario_id,
                "settings": settings,
                "truth": {
                    "gravity_px_s2": truth["gravity_px_s2"],
                    "coefficient_of_restitution": truth["coefficient_of_restitution"],
                    "bounce_interval_s": truth["bounce_interval_s"],
                    "peak_speed_px_s": truth["peak_speed_px_s"],
                    "bounce_times_s": truth["bounce_times_s"],
                },
                "track_comparison": {
                    key: value for key, value in track_report.items() if key != "matched"
                },
                "derived": output.derived,
                "metrics": metrics_report,
                "checks": checks,
                "summary": {
                    "checks_passed": len(checks) - len(failed),
                    "checks_total": len(checks),
                    "failed_checks": [check["name"] for check in failed],
                    "passed": not failed,
                },
            })
    all_checks = [check for report in reports for check in report["checks"]]
    failed_checks = [
        {"scenario": report["id"], "check": check["name"], **{k: v for k, v in check.items() if k not in ("name", "passed")}}
        for report in reports
        for check in report["checks"]
        if not check["passed"]
    ]
    return {
        "schema_version": 1,
        "report_kind": "rendered_ground_truth_benchmark",
        "versions": runtime_versions(),
        "limitations": list(RENDERED_LIMITATIONS),
        "summary": {
            "scenario_count": len(reports),
            "checks_passed": sum(1 for check in all_checks if check["passed"]),
            "checks_total": len(all_checks),
            "failed_checks": failed_checks,
            "passed": not failed_checks,
        },
        "scenarios": reports,
    }


__all__ = [
    "RENDERED_LIMITATIONS",
    "REFERENCE_LIMITATIONS",
    "ReferenceValidationError",
    "compare_track_to_truth",
    "load_truth_csv",
    "render_bouncing_ball_clip",
    "run_reference_manifest",
    "run_rendered_benchmark",
    "write_truth_csv",
]
