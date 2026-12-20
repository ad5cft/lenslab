"""Real-footage smoke benchmark.

Synthetic scenarios check estimator correctness against known ground truth.
This module checks the *pipeline* on real footage, where ground truth is
unavailable: it verifies that a real video decodes, that a perception provider
produces a usable timestamped track, and that the measurement kernel emits a
plausible event hypothesis from that track.

It is deliberately a smoke/integration benchmark, not an accuracy benchmark.
The checks assert operational properties (coverage, timestamp quality, a
vertical direction reversal) rather than a physical measurement. A passing
report does not mean the reconstructed motion is correct.

The kernel's ``detect_bounce`` localizes a *single* reversal in a track. On
periodic footage (for example a juggled ball) that single candidate is often
an apex reversal rather than an impact, because two quadratics fit a smooth
symmetric arc better than an abrupt contact. ``segment_arcs`` splits the track
at detected apexes and runs the single-arc detector on each arc, which is the
appropriate granularity for repeated bounces.
"""

from __future__ import annotations

import csv as csv_module
import io
import json
import math
from pathlib import Path
from typing import Any

import numpy as np

from lenslab_api.kernel import run_kernel
from lenslab_api.video_probe import VideoProbeError, probe_video
from lenslab_eval.versions import runtime_versions
from lenslab_video.timing import source_timing_from_points

DEFAULT_MIN_TRACK_FRACTION = 0.75
DEFAULT_MAX_JITTER_CV = 0.25
DEFAULT_MIN_VERTICAL_REVERSALS = 1
DEFAULT_MIN_ARC_POINTS = 8
DEFAULT_ARC_PROMINENCE = 0.05

LIMITATIONS = [
    "real footage has no independent ground truth; these checks are operational, not accuracy checks",
    "the bright-blob provider assumes a high-contrast, roughly circular target and a mostly static camera",
    "a detected bounce hypothesis is a statistical event candidate, not a confirmed physical contact",
    "pixel coordinates are not metric; no calibration is applied in this benchmark",
    "the single-candidate bounce detector localizes one reversal per track and may select an apex rather than an impact on periodic footage",
]


def _moving_average(values: list[float], window: int) -> list[float]:
    if window <= 1 or len(values) < window:
        return list(values)
    half = window // 2
    result: list[float] = []
    for index in range(len(values)):
        low = max(0, index - half)
        high = min(len(values), index + half + 1)
        result.append(sum(values[low:high]) / (high - low))
    return result


def vertical_direction_changes(points: list[Any], *, window: int = 5) -> int:
    """Count sign changes of the smoothed vertical velocity.

    Uses a short moving-average smoothing window so that per-frame centroid
    jitter does not create spurious reversals. A change is only counted when
    the vertical displacement on both sides of the window exceeds 1% of the
    track's vertical extent.
    """
    if len(points) < window + 2:
        return 0
    ys = [float(point.y_px) for point in points]
    extent = max(ys) - min(ys)
    if extent <= 0.0:
        return 0
    smoothed = _moving_average(ys, window)
    half = window // 2
    changes = 0
    previous_sign = 0
    for index in range(half, len(ys) - half):
        delta = smoothed[index] - smoothed[index - 1]
        if abs(delta) < 0.01 * extent:
            continue
        sign = 1 if delta > 0.0 else -1
        if previous_sign != 0 and sign != previous_sign:
            changes += 1
        previous_sign = sign
    return changes


def segment_track_at_apexes(
    points: list[Any],
    *,
    window: int = 5,
    min_arc_points: int = DEFAULT_MIN_ARC_POINTS,
    prominence_fraction: float = DEFAULT_ARC_PROMINENCE,
) -> list[list[Any]]:
    """Split a track into arcs at local minima of the vertical coordinate.

    In image coordinates a smaller ``y`` is higher, so a local minimum of ``y``
    is an apex of the trajectory. Apex candidates that do not rise by at least
    ``prominence_fraction`` of the track's vertical extent on both sides are
    discarded as jitter, and candidates closer than ``min_arc_points`` are
    merged. Returns the point spans between consecutive accepted apexes.
    """
    if len(points) < min_arc_points + 2:
        return []
    ys = [float(point.y_px) for point in points]
    extent = max(ys) - min(ys)
    if extent <= 0.0:
        return []
    smoothed = _moving_average(ys, window)
    interior = [
        index
        for index in range(1, len(smoothed) - 1)
        if smoothed[index] <= smoothed[index - 1] and smoothed[index] <= smoothed[index + 1]
    ]
    # Track endpoints are natural arc boundaries even when they are not local
    # minima; they only need to rise on their interior side.
    candidates = [0] + interior + [len(smoothed) - 1]
    apexes: list[int] = []
    for index in candidates:
        threshold = prominence_fraction * extent
        left_rise = max(smoothed[: index + 1]) - smoothed[index]
        right_rise = max(smoothed[index:]) - smoothed[index]
        if index == 0:
            if right_rise < threshold:
                continue
        elif index == len(smoothed) - 1:
            if left_rise < threshold:
                continue
        elif left_rise < threshold or right_rise < threshold:
            continue
        if apexes and index - apexes[-1] < min_arc_points:
            if smoothed[index] < smoothed[apexes[-1]]:
                apexes[-1] = index
            continue
        apexes.append(index)
    segments: list[list[Any]] = []
    for left, right in zip(apexes, apexes[1:]):
        if right - left + 1 >= min_arc_points:
            segments.append(points[left : right + 1])
    return segments


def _points_to_csv(points: list[Any], source_id: str) -> str:
    buffer = io.StringIO()
    writer = csv_module.writer(buffer, lineterminator="\n")
    writer.writerow((
        "id", "source_id", "timestamp_s", "x_px", "y_px",
        "perception_score", "perception_score_metric", "perception_provider",
    ))
    for point in points:
        has_score = point.match_score is not None
        writer.writerow((
            f"frame-{point.frame_index}", source_id,
            f"{point.timestamp_s:.9f}", f"{point.x_px:.6f}", f"{point.y_px:.6f}",
            f"{point.match_score:.8f}" if has_score else "",
            point.score_metric if has_score else "",
            point.score_provider if has_score else "",
        ))
    return buffer.getvalue()


def _vertical_velocity_at(points: list[Any], at: float) -> float | None:
    """Vertical velocity at ``at`` from a local polynomial fit.

    A quadratic fit over the surrounding arc is preferred (the ballistic model
    is the right local shape); a linear fit is the fallback for very short
    segments. This is an estimate of the impact speed, not a kernel
    measurement.
    """
    if len(points) < 2:
        return None
    times = np.asarray([point.timestamp_s for point in points], dtype=float)
    values = np.asarray([point.y_px for point in points], dtype=float)
    degree = 2 if len(points) >= 4 else 1
    try:
        coefficients = np.polyfit(times, values, degree)
    except (np.linalg.LinAlgError, ValueError):
        return None
    if degree == 2:
        return float(2.0 * coefficients[0] * at + coefficients[1])
    return float(coefficients[0])


def _pre_post_vertical_velocity(
    points: list[Any],
    window: list[float] | None,
    *,
    samples: int = 12,
) -> tuple[float | None, float | None]:
    if not window:
        return None, None
    start, end = window
    pre = [point for point in points if point.timestamp_s <= start][-samples:]
    post = [point for point in points if point.timestamp_s >= end][:samples]
    pre_velocity = _vertical_velocity_at(pre, start)
    post_velocity = _vertical_velocity_at(post, end)
    return pre_velocity, post_velocity


def _half_arc_gravity(points: list[Any], window: list[float] | None) -> float | None:
    """Gravity estimate from the bounce-free halves of an arc.

    An apex-to-apex arc contains an impact cusp, so a single quadratic over the
    whole arc is misspecified (it reports a spurious hump). The pre- and
    post-impact halves are each clean parabolas, so their fitted curvature is
    the physically meaningful estimate.
    """
    if not window:
        return None
    start, end = window
    estimates: list[float] = []
    for subset in (
        [point for point in points if point.timestamp_s <= start],
        [point for point in points if point.timestamp_s >= end],
    ):
        if len(subset) < 5:
            continue
        times = np.asarray([point.timestamp_s for point in subset], dtype=float)
        values = np.asarray([point.y_px for point in subset], dtype=float)
        try:
            coefficients = np.polyfit(times, values, 2)
        except (np.linalg.LinAlgError, ValueError):
            continue
        estimates.append(abs(2.0 * coefficients[0]))
    return float(np.median(estimates)) if estimates else None


def analyze_arc(
    points: list[Any],
    *,
    analysis_id: str,
    source_id: str,
    use_rust: bool = True,
) -> dict[str, Any] | None:
    """Run the single-arc bounce detector on one arc and summarize the result."""
    if len(points) < 4:
        return None
    invocation = run_kernel(
        _points_to_csv(points, source_id),
        analysis_id=analysis_id,
        confidence_level=0.95,
        acceleration_significance=0.05,
        use_rust=use_rust,
    )
    world = invocation.envelope.get("world_model", {})
    events = list(world.get("event_hypotheses", []))
    measurements = {item["id"]: item for item in world.get("measurements", [])}
    bounce = measurements.get("bounce-velocity-change")
    value = bounce.get("value") if bounce else None
    window = [events[0].get("start_time_s"), events[0].get("end_time_s")] if events else None
    pre_velocity, post_velocity = _pre_post_vertical_velocity(points, window)
    restitution = None
    if pre_velocity is not None and post_velocity is not None and abs(pre_velocity) > 1e-9:
        restitution = abs(post_velocity) / abs(pre_velocity)
    acceleration_measurement = measurements.get("quadratic-acceleration")
    acceleration = acceleration_measurement.get("value") if acceleration_measurement else None
    gravity = _half_arc_gravity(points, window)
    return {
        "first_frame": points[0].frame_index,
        "last_frame": points[-1].frame_index,
        "point_count": len(points),
        "start_time_s": points[0].timestamp_s,
        "end_time_s": points[-1].timestamp_s,
        "event_status": events[0].get("event_status") if events else None,
        "event_window_s": window,
        "velocity_change": value,
        "vertical_velocity_change": value[1] if isinstance(value, list) and len(value) > 1 else None,
        "pre_vertical_velocity": pre_velocity,
        "post_vertical_velocity": post_velocity,
        "coefficient_of_restitution": restitution,
        "vertical_acceleration_px_s2": (
            acceleration[1] if isinstance(acceleration, list) and len(acceleration) > 1 else None
        ),
        "gravity_px_s2": gravity,
        "backend": invocation.backend,
    }


def run_real_footage_benchmark(
    video_path: str | Path,
    *,
    region: tuple[float, float, float, float] | None = None,
    tracking_options: dict[str, Any] | None = None,
    analysis_id: str | None = None,
    use_rust: bool = True,
    method: str = "bright_blob",
    segment_arcs: bool = False,
    min_track_fraction: float = DEFAULT_MIN_TRACK_FRACTION,
    max_jitter_cv: float = DEFAULT_MAX_JITTER_CV,
    min_vertical_reversals: int = DEFAULT_MIN_VERTICAL_REVERSALS,
) -> dict[str, Any]:
    """Run one real-footage clip through tracking and the measurement kernel.

    Returns a JSON-serializable report. Raises ``VideoProbeError`` if the file
    cannot be probed at all; tracking failures are recorded as failed checks so
    the report stays usable for diagnosis.
    """
    from lenslab_video import TrackingError, track_bright_blob, track_motion_blobs

    trackers = {
        "bright_blob": track_bright_blob,
        "motion": track_motion_blobs,
    }
    tracker = trackers.get(method)
    if tracker is None:
        raise ValueError(f"unsupported real-footage method: {method}")

    path = Path(video_path)
    probe = probe_video(path)
    checks: list[dict[str, Any]] = []

    def record(name: str, passed: bool, details: dict[str, Any] | None = None, **extra: Any) -> None:
        checks.append({"name": name, "passed": bool(passed), **(details or {}), **extra})

    record("video_decodable", True, {
        "width": probe["width"], "height": probe["height"], "fps": probe["fps"],
    })

    tracking_options = dict(tracking_options or {})
    if region is not None:
        tracking_options["region"] = region
    try:
        track = tracker(path, **tracking_options)
    except (TrackingError, OSError, ValueError) as error:
        record("tracking_completed", False, {"error": str(error)})
        return _assemble(
            path, probe, None, None, None, None, None, checks,
            method=method,
            segment_arcs=segment_arcs,
            min_track_fraction=min_track_fraction,
            max_jitter_cv=max_jitter_cv,
            min_vertical_reversals=min_vertical_reversals,
        )
    record("tracking_completed", True, {
        "provider": track.points[0].score_provider if track.points else None,
    })

    frame_count = probe.get("frame_count") or len(track.points)
    observed = len(track.points)
    coverage = observed / frame_count if frame_count else 0.0
    record("track_coverage", coverage >= min_track_fraction, {
        "observed_frames": observed,
        "frame_count": frame_count,
        "coverage": coverage,
        "minimum": min_track_fraction,
    })

    timing = source_timing_from_points(list(track.points))
    jitter_cv = float(timing.get("jitter_cv", 0.0)) if timing and timing.get("jitter_cv") is not None else 0.0
    timestamp_ok = (
        bool(timing)
        and jitter_cv <= max_jitter_cv
        and timing.get("duplicate_count", 0) == 0
        and timing.get("non_monotonic_count", 0) == 0
    )
    record("timestamp_quality", timestamp_ok, {
        "jitter_cv": jitter_cv,
        "maximum": max_jitter_cv,
        "duplicate_count": timing.get("duplicate_count"),
        "non_monotonic_count": timing.get("non_monotonic_count"),
        "time_basis": track.time_basis,
        "timing_basis": "Source frame-index-normalized clock (omitted frames do not count as jitter)",
        "observed_track_jitter_cv": (
            track.timing.jitter_cv if track.timing is not None else None
        ),
    })
    record("provider_failure_status", track.failure_status in ("ok", "degraded"), {
        "failure_status": track.failure_status,
    })

    reversals = vertical_direction_changes(list(track.points))
    record("vertical_direction_reversal", reversals >= min_vertical_reversals, {
        "direction_changes": reversals,
        "minimum": min_vertical_reversals,
    })

    arcs: list[dict[str, Any]] | None = None
    event: dict[str, Any] | None = None
    bounce: dict[str, Any] | None = None
    backend: str | None = None
    if segment_arcs:
        arcs = []
        segments = segment_track_at_apexes(list(track.points))
        for index, segment in enumerate(segments):
            outcome = analyze_arc(
                segment,
                analysis_id=f"{analysis_id or path.stem}-arc{index}",
                source_id=path.name,
                use_rust=use_rust,
            )
            if outcome is not None:
                arcs.append(outcome)
        backend = arcs[0]["backend"] if arcs else None
        confirmed = [arc for arc in arcs if arc.get("event_status") == "confirmed"]
        record("arc_segmentation", len(arcs) >= 2, {
            "arc_count": len(arcs),
            "confirmed_arc_bounces": len(confirmed),
            "apex_frames": [segment[0].frame_index for segment in segments],
        })
        record("arc_bounce_confirmed", len(confirmed) >= 1, {
            "confirmed_arc_bounces": len(confirmed),
        })
        vertical_changes = [
            arc["vertical_velocity_change"]
            for arc in arcs
            if arc.get("vertical_velocity_change") is not None
        ]
        signs = {1 if value > 0 else -1 for value in vertical_changes}
        record("arc_bounce_direction_consistent", len(signs) <= 1, {
            "vertical_velocity_changes": vertical_changes,
            "signs": sorted(signs),
        })
    else:
        invocation = run_kernel(
            _points_to_csv(list(track.points), path.name),
            analysis_id=analysis_id or path.stem,
            confidence_level=0.95,
            acceleration_significance=0.05,
            use_rust=use_rust,
        )
        backend = invocation.backend
        world = invocation.envelope.get("world_model", {})
        events = list(world.get("event_hypotheses", []))
        measurements = {item["id"]: item for item in world.get("measurements", [])}
        event = events[0] if events else None
        bounce = measurements.get("bounce-velocity-change")
        record("kernel_event_hypothesis", event is not None, {
            "event_count": len(events),
            "event_status": event.get("event_status") if event else None,
        })
        record("kernel_bounce_measurement", bounce is not None, {
            "value": bounce.get("value") if bounce else None,
            "status": bounce.get("status") if bounce else None,
        })
        record("kernel_schema_version", invocation.envelope.get("schema_version") == 3, {
            "schema_version": invocation.envelope.get("schema_version"),
        })

    return _assemble(
        path, probe, track, backend, event, bounce, arcs, checks,
        method=method,
        segment_arcs=segment_arcs,
        min_track_fraction=min_track_fraction,
        max_jitter_cv=max_jitter_cv,
        min_vertical_reversals=min_vertical_reversals,
    )


def _assemble(
    path: Path,
    probe: dict[str, Any],
    track: Any | None,
    backend: str | None,
    event: dict[str, Any] | None,
    bounce: dict[str, Any] | None,
    arcs: list[dict[str, Any]] | None,
    checks: list[dict[str, Any]],
    *,
    method: str = "bright_blob",
    segment_arcs: bool,
    min_track_fraction: float,
    max_jitter_cv: float,
    min_vertical_reversals: int,
) -> dict[str, Any]:
    passed = sum(1 for check in checks if check["passed"])
    total = len(checks)
    return {
        "schema_version": 1,
        "report_kind": "real_footage_smoke",
        "versions": runtime_versions(),
        "analysis_id": path.stem,
        "source": {
            "path": str(path),
            "filename": path.name,
            "size_bytes": probe.get("size_bytes"),
            "width": probe.get("width"),
            "height": probe.get("height"),
            "fps": probe.get("fps"),
            "frame_count": probe.get("frame_count"),
            "duration_s": probe.get("duration_s"),
        },
        "tracking": None if track is None else {
            "method": method,
            "provider": track.points[0].score_provider if track.points else None,
            "metric": track.points[0].score_metric if track.points else None,
            "point_count": len(track.points),
            "time_basis": track.time_basis,
            "failure_status": track.failure_status,
            "warnings": list(track.warnings),
            "timing": track.timing.to_dict() if track.timing is not None else None,
            "source_timing": source_timing_from_points(list(track.points)),
        },
        "segment_arcs": segment_arcs,
        "arcs": arcs,
        "confirmed_arc_bounces": (
            sum(1 for arc in arcs if arc.get("event_status") == "confirmed") if arcs else 0
        ),
        "best_arc": next((arc for arc in arcs if arc.get("event_status") == "confirmed"), None)
        if arcs else None,
        "kernel_backend": backend,
        "event": event,
        "bounce_measurement": bounce,
        "thresholds": {
            "min_track_fraction": min_track_fraction,
            "max_jitter_cv": max_jitter_cv,
            "min_vertical_reversals": min_vertical_reversals,
        },
        "limitations": list(LIMITATIONS),
        "checks": checks,
        "summary": {
            "checks_passed": passed,
            "checks_total": total,
            "failed_checks": [
                {k: v for k, v in check.items() if k != "passed"}
                for check in checks
                if not check["passed"]
            ],
            "passed": passed == total,
        },
    }


def build_real_footage_report(
    video_paths: list[str | Path],
    *,
    region: tuple[float, float, float, float] | None = None,
    tracking_options: dict[str, Any] | None = None,
    use_rust: bool = True,
    method: str = "bright_blob",
    segment_arcs: bool = False,
    min_track_fraction: float = DEFAULT_MIN_TRACK_FRACTION,
    max_jitter_cv: float = DEFAULT_MAX_JITTER_CV,
    min_vertical_reversals: int = DEFAULT_MIN_VERTICAL_REVERSALS,
) -> dict[str, Any]:
    """Run the smoke benchmark over several clips and aggregate the checks."""
    reports = [
        run_real_footage_benchmark(
            path,
            region=region,
            tracking_options=tracking_options,
            use_rust=use_rust,
            method=method,
            segment_arcs=segment_arcs,
            min_track_fraction=min_track_fraction,
            max_jitter_cv=max_jitter_cv,
            min_vertical_reversals=min_vertical_reversals,
        )
        for path in video_paths
    ]
    failed = [
        {"clip": report["source"]["filename"], "check": check["name"], **{k: v for k, v in check.items() if k not in ("name", "passed")}}
        for report in reports
        for check in report["checks"]
        if not check["passed"]
    ]
    passed = sum(report["summary"]["checks_passed"] for report in reports)
    total = sum(report["summary"]["checks_total"] for report in reports)
    return {
        "schema_version": 1,
        "report_kind": "real_footage_smoke_summary",
        "versions": runtime_versions(),
        "kernel_backend": next((report["kernel_backend"] for report in reports if report["kernel_backend"]), None),
        "method": method,
        "segment_arcs": segment_arcs,
        "limitations": list(LIMITATIONS),
        "summary": {
            "clip_count": len(reports),
            "checks_passed": passed,
            "checks_total": total,
            "failed_checks": failed,
            "passed": not failed,
        },
        "clips": reports,
    }


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Run the LensLab real-footage smoke benchmark")
    parser.add_argument("videos", nargs="*", help="video file(s) to analyze")
    parser.add_argument("--region", help="fractional search region X0,Y0,X1,Y1 for the bright-blob provider")
    parser.add_argument("--output", help="write the JSON report to this path")
    parser.add_argument("--force-fallback", action="store_true", help="use the Python kernel fallback")
    parser.add_argument("--segment-arcs", action="store_true", help="split the track at apexes and detect one bounce per arc")
    parser.add_argument(
        "--method",
        choices=("bright_blob", "motion"),
        default="bright_blob",
        help="perception provider to benchmark (default: bright_blob)",
    )
    parser.add_argument("--min-track-fraction", type=float, default=DEFAULT_MIN_TRACK_FRACTION)
    parser.add_argument("--max-jitter-cv", type=float, default=DEFAULT_MAX_JITTER_CV)
    parser.add_argument("--min-vertical-reversals", type=int, default=DEFAULT_MIN_VERTICAL_REVERSALS)
    parser.add_argument(
        "--tracking-options",
        help="JSON object of extra provider options, e.g. '{\"max_area\": 6000}'",
    )
    parser.add_argument(
        "--rendered-benchmark",
        action="store_true",
        help="run the codec-aware rendered ground-truth end-to-end benchmark instead of real clips",
    )
    parser.add_argument(
        "--reference-manifest",
        help="JSON manifest of clips with user-supplied reference annotations",
    )
    arguments = parser.parse_args()

    if arguments.rendered_benchmark:
        from .reference import run_rendered_benchmark

        report = run_rendered_benchmark(use_rust=not arguments.force_fallback)
        if arguments.output:
            output = Path(arguments.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2) + "\n")
        summary = report["summary"]
        print(
            f"{summary['checks_passed']}/{summary['checks_total']} checks passed "
            f"across {summary['scenario_count']} rendered scenarios"
        )
        for failure in summary["failed_checks"]:
            print(f"FAILED {failure}")
        raise SystemExit(0 if summary["passed"] else 1)
    if arguments.reference_manifest:
        from .reference import ReferenceValidationError, run_reference_manifest

        try:
            report = run_reference_manifest(
                arguments.reference_manifest,
                use_rust=not arguments.force_fallback,
            )
        except ReferenceValidationError as error:
            parser.error(str(error))
        if arguments.output:
            output = Path(arguments.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2) + "\n")
        summary = report["summary"]
        print(
            f"{summary['checks_passed']}/{summary['checks_total']} checks passed "
            f"across {summary['clip_count']} reference clip(s)"
        )
        for failure in summary["failed_checks"]:
            print(f"FAILED {failure}")
        raise SystemExit(0 if summary["passed"] else 1)
    if not arguments.videos:
        parser.error("provide at least one video, or use --rendered-benchmark / --reference-manifest")

    tracking_options = None
    if arguments.tracking_options:
        try:
            tracking_options = json.loads(arguments.tracking_options)
        except json.JSONDecodeError:
            parser.error("--tracking-options must be a JSON object")
        if not isinstance(tracking_options, dict):
            parser.error("--tracking-options must be a JSON object")

    region = None
    if arguments.region:
        try:
            parts = tuple(float(part) for part in arguments.region.split(","))
        except ValueError:
            parser.error("--region must be four comma-separated fractions")
        if len(parts) != 4:
            parser.error("--region must be four comma-separated fractions")
        region = parts

    report = build_real_footage_report(
        arguments.videos,
        region=region,
        tracking_options=tracking_options,
        use_rust=not arguments.force_fallback,
        method=arguments.method,
        segment_arcs=arguments.segment_arcs,
        min_track_fraction=arguments.min_track_fraction,
        max_jitter_cv=arguments.max_jitter_cv,
        min_vertical_reversals=arguments.min_vertical_reversals,
    )
    if arguments.output:
        output = Path(arguments.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    summary = report["summary"]
    print(
        f"{summary['checks_passed']}/{summary['checks_total']} checks passed "
        f"across {summary['clip_count']} clip(s); backend={report['kernel_backend']}"
    )
    for failure in summary["failed_checks"]:
        print(f"FAILED {failure}")
    raise SystemExit(0 if summary["passed"] else 1)


if __name__ == "__main__":
    main()
