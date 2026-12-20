"""One-command video -> evidence-backed motion result pipeline.

The pipeline composes existing components rather than adding measurement
semantics: probe, track (with automatic provider selection), run the kernel,
split into arcs for periodic footage, derive physical estimates, and write a JSON
result, a human-readable report, and an annotated overlay video.

Derived quantities are estimates computed from the track and the arc analyses;
they are labelled as such and are not kernel measurements.

With ``max_objects > 1`` the pipeline uses the multi-object providers and runs
the kernel once per associated track, because the kernel contract is
single-track. Identity association is a nearest-neighbour heuristic, not a
proof of identity.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from lenslab_analysis import build_advice
from lenslab_api.kernel import run_kernel
from lenslab_api.video_probe import VideoProbeError, probe_video
from lenslab_video.timing import source_timing_from_points
from lenslab_eval.real_footage import (
    _points_to_csv,
    analyze_arc,
    segment_track_at_apexes,
)

from .derived import derive_metrics
from .render import render_overlay

PROVIDER_METHODS = ("bright_blob", "motion")
OPENCV_TRACKER_METHODS = ("mil", "kcf", "csrt")
SUPPORTED_METHODS = ("auto",) + PROVIDER_METHODS + OPENCV_TRACKER_METHODS

LIMITATIONS = [
    "perception providers report candidate observations, not ground truth",
    "derived physical quantities are estimates from the track, not kernel measurements",
    "a single-camera track cannot establish metric scale without calibration",
    "the single-candidate bounce detector may select an apex rather than an impact on periodic footage",
    "multi-object identity association is a Kalman/Hungarian heuristic with nearest-neighbour gating and an appearance cue; it can swap identities when objects cross",
    "the kernel contract is single-track, so a multi-object run is several independent single-track analyses; per-object envelopes namespace observation, entity, measurement, relationship, and event IDs with an object-<index>: prefix",
]


@dataclass
class PipelineOutput:
    """Files and payloads produced by :func:`run_pipeline`."""

    source: dict[str, Any]
    method: str
    provider: str
    envelope: dict[str, Any]
    arcs: list[dict[str, Any]] | None
    derived: dict[str, Any]
    result: dict[str, Any]
    output_dir: Path
    tracks: list[dict[str, Any]] = field(default_factory=list)
    paths: dict[str, str] = field(default_factory=dict)
    raw_tracks: list[Any] = field(default_factory=list)

    @property
    def summary(self) -> dict[str, Any]:
        return {
            "analysis_id": self.result.get("analysis_id"),
            "source": self.source,
            "method": self.method,
            "provider": self.provider,
            "object_count": len(self.tracks),
            "derived": self.derived,
            "arc_count": len(self.arcs) if self.arcs else 0,
            "limitations": list(LIMITATIONS),
        }


def _track_quality(
    result: Any,
    frame_count: int | None,
    height: int | None,
    width: int | None = None,
) -> tuple[float, str | None]:
    """Coverage combined with a motion-span gate.

    Coverage alone is not enough: a provider can lock onto a static bright
    background patch and report 100% coverage of a motionless target. A useful
    track must also span a meaningful fraction of the frame, in either axis.
    """
    coverage = len(result.points) / frame_count if frame_count else 1.0
    if not result.points:
        return 0.0, "track is empty"
    xs = [point.x_px for point in result.points]
    ys = [point.y_px for point in result.points]
    span_x = max(xs) - min(xs)
    span_y = max(ys) - min(ys)
    span_x_fraction = span_x / width if width else 0.0
    span_y_fraction = span_y / height if height else 0.0
    span_fraction = max(span_x_fraction, span_y_fraction)
    if span_fraction < 0.05:
        return 0.0, (
            f"track barely moves (span {span_x:.1f}x{span_y:.1f}px, "
            f"{span_fraction:.3f} of frame); likely a false lock"
        )
    quality = coverage * min(1.0, span_fraction / 0.1)
    return quality, None


def _validate_calibration(calibration: dict[str, float] | None) -> dict[str, float] | None:
    if calibration is None:
        return None
    if not isinstance(calibration, dict):
        raise ValueError("calibration must be an object or null")
    required = ("reference_px", "reference_m", "origin_x", "origin_y")
    missing = [key for key in required if key not in calibration]
    if missing:
        raise ValueError(f"calibration is missing required field(s): {', '.join(missing)}")
    values = {key: float(calibration[key]) for key in required}
    if any(not math.isfinite(value) for value in values.values()):
        raise ValueError("calibration values must be finite")
    if values["reference_px"] <= 0.0 or values["reference_m"] <= 0.0:
        raise ValueError("calibration reference lengths must be positive")
    return values


def _validate_bbox(bbox: object) -> tuple[int, int, int, int] | None:
    if bbox is None:
        return None
    if not isinstance(bbox, (list, tuple)) or len(bbox) != 4:
        raise ValueError("bbox must be [x, y, width, height]")
    values = tuple(int(round(float(value))) for value in bbox)
    if values[2] < 3 or values[3] < 3 or values[0] < 0 or values[1] < 0:
        raise ValueError("bbox must have non-negative origin and at least 3x3 size")
    return values  # type: ignore[return-value]


def _select_provider(
    path: Path,
    *,
    method: str,
    region: tuple[float, float, float, float] | None,
    tracking_options: dict[str, Any] | None,
    frame_count: int | None,
    height: int | None,
    max_objects: int = 1,
    width: int | None = None,
    bbox: tuple[int, int, int, int] | None = None,
) -> tuple[str, list[Any], list[dict[str, Any]]]:
    """Track one or more objects, returning ``(method, tracks, attempts)``."""
    from lenslab_video import (
        TrackingError,
        track_bright_blob,
        track_bright_blobs_multi,
        track_motion_blobs,
        track_motion_blobs_multi,
        track_opencv_tracker,
    )

    single = {
        "bright_blob": track_bright_blob,
        "motion": track_motion_blobs,
        "mil": lambda video, **options: track_opencv_tracker(video, bbox, method="mil", **options),
        "kcf": lambda video, **options: track_opencv_tracker(video, bbox, method="kcf", **options),
        "csrt": lambda video, **options: track_opencv_tracker(video, bbox, method="csrt", **options),
    }
    multi = {"bright_blob": track_bright_blobs_multi, "motion": track_motion_blobs_multi}
    trackers = multi if max_objects > 1 else single
    if method not in SUPPORTED_METHODS:
        raise TrackingError(f"unknown tracking method: {method}")
    names = PROVIDER_METHODS if method == "auto" else (method,)
    attempts: list[dict[str, Any]] = []
    for name in names:
        tracker = trackers.get(name)
        if tracker is None:
            if max_objects > 1 and name in OPENCV_TRACKER_METHODS:
                raise TrackingError(
                    f"method {name!r} is single-object only; use max_objects=1 with a bbox"
                )
            if name in OPENCV_TRACKER_METHODS and bbox is None:
                attempts.append({
                    "method": name,
                    "tracks": [],
                    "coverage": 0.0,
                    "quality": 0.0,
                    "error": f"method {name!r} requires a bbox [x, y, width, height]",
                })
                continue
            raise TrackingError(f"unknown tracking method: {name}")
        options = dict(tracking_options or {})
        if name in OPENCV_TRACKER_METHODS and bbox is None:
            attempts.append({
                "method": name,
                "tracks": [],
                "coverage": 0.0,
                "quality": 0.0,
                "error": f"method {name!r} requires a bbox [x, y, width, height]",
            })
            continue
        if region is not None and name in PROVIDER_METHODS:
            options["region"] = region
        if max_objects > 1:
            options["max_objects"] = max_objects
        try:
            outcome = tracker(path, **options)
        except (TrackingError, OSError, ValueError, TypeError) as error:
            attempts.append(
                {"method": name, "tracks": [], "coverage": 0.0, "quality": 0.0, "error": str(error)}
            )
            continue
        candidate_tracks = list(outcome.tracks) if max_objects > 1 else [outcome]
        qualities: list[float] = []
        reasons: list[str | None] = []
        for candidate in candidate_tracks:
            quality, reason = _track_quality(candidate, frame_count, height, width)
            qualities.append(quality)
            reasons.append(reason)
        coverage = (
            max((len(candidate.points) / frame_count for candidate in candidate_tracks), default=0.0)
            if frame_count else 1.0
        )
        if max_objects > 1:
            usable = [
                candidate for candidate, quality in zip(candidate_tracks, qualities) if quality > 0.0
            ]
            if not usable:
                attempts.append({
                    "method": name,
                    "tracks": [],
                    "coverage": coverage,
                    "quality": 0.0,
                    "error": "every track failed the motion-span gate (likely a false lock)",
                })
                continue
            attempts.append({
                "method": name,
                "tracks": usable,
                "coverage": coverage,
                "quality": sum(quality for quality in qualities if quality > 0.0),
                "error": None,
            })
            continue
        attempts.append({
            "method": name,
            "tracks": candidate_tracks,
            "coverage": coverage,
            "quality": qualities[0],
            "error": reasons[0],
        })
    if method == "auto":
        usable = [
            attempt for attempt in attempts
            if attempt["tracks"] and attempt["quality"] > 0.0
        ]
        if not usable:
            detail = "; ".join(f"{attempt['method']}: {attempt['error']}" for attempt in attempts)
            raise TrackingError(f"no tracking method produced a usable track ({detail})")
        best = max(usable, key=lambda attempt: (attempt["quality"], len(attempt["tracks"])))
        return str(best["method"]), list(best["tracks"]), attempts

    chosen = next((attempt for attempt in attempts if attempt["tracks"]), None)
    if chosen is None:
        detail = "; ".join(f"{attempt['method']}: {attempt['error']}" for attempt in attempts)
        raise TrackingError(f"tracking method {method!r} failed ({detail})")
    return method, list(chosen["tracks"]), attempts


def build_summary_text(output: PipelineOutput) -> str:
    source = output.source
    derived = output.derived
    point_count = int(output.result.get("tracking", {}).get("point_count", 0))
    lines = [
        "LensLab pipeline report",
        "=" * 60,
        f"source:        {source.get('filename')} ({source.get('width')}x{source.get('height')}, "
        f"{source.get('fps')} fps, {source.get('frame_count')} frames, "
        f"{source.get('duration_s')}s)",
        f"provider:      {output.method} / {output.provider}",
        f"tracked:       {point_count} frames",
        f"arcs:          {len(output.arcs) if output.arcs else 0}",
        f"bounces:       {derived.get('confirmed_bounce_count')} confirmed, "
        f"{derived.get('provisional_bounce_count')} provisional",
    ]
    if len(output.tracks) > 1:
        lines.append(f"objects:       {len(output.tracks)}")
        for obj in output.tracks:
            lines.append(
                f"  object {obj['track_index']}: {obj['point_count']} frames, "
                f"{obj['confirmed_bounce_count']} confirmed bounce(s), "
                f"status {obj['failure_status']}"
            )
    if derived.get("bounce_interval_s_median") is not None:
        lines.append(f"bounce interval (median): {derived['bounce_interval_s_median']:.4f} s")
    if derived.get("gravity_px_s2_median") is not None:
        lines.append(f"gravity:       {derived['gravity_px_s2_median']:.1f} px/s^2")
    if derived.get("gravity_m_s2_median") is not None:
        lines.append(f"gravity:       {derived['gravity_m_s2_median']:.3f} m/s^2")
    if derived.get("coefficient_of_restitution_median") is not None:
        lines.append(
            f"restitution:   {derived['coefficient_of_restitution_median']:.3f} (estimate)"
        )
    if derived.get("peak_speed_px_s") is not None:
        lines.append(f"peak speed:    {derived['peak_speed_px_s']:.1f} px/s")
    if derived.get("peak_speed_m_s") is not None:
        lines.append(f"peak speed:    {derived['peak_speed_m_s']:.3f} m/s")
    lines.extend(["", "limitations:"])
    lines.extend(f"  - {item}" for item in LIMITATIONS)
    return "\n".join(lines) + "\n"


def _namespace_envelope_ids(envelope: dict[str, Any], index: int) -> dict[str, Any]:
    """Namespace all IDs and references in one multi-object envelope.

    Each object's envelope stays a valid v3 envelope; prefixing IDs makes the
    envelopes safely combinable without ID collisions while preserving every
    internal evidence reference.
    """
    prefix = f"object-{index}:"

    def rename(value: Any) -> Any:
        if not isinstance(value, str) or not value:
            return value
        return value if value.startswith(prefix) else prefix + value

    def rename_list(values: Any) -> Any:
        if not isinstance(values, list):
            return values
        return [rename(item) for item in values]

    world = envelope.get("world_model")
    if not isinstance(world, dict):
        return envelope
    for item in world.get("observations", []):
        if isinstance(item, dict):
            item["id"] = rename(item.get("id"))
    for item in world.get("entities", []):
        if isinstance(item, dict):
            item["id"] = rename(item.get("id"))
    for item in world.get("calibrations", []):
        if isinstance(item, dict):
            item["calibration_id"] = rename(item.get("calibration_id"))
    for item in world.get("measurements", []):
        if isinstance(item, dict):
            item["id"] = rename(item.get("id"))
            item["evidence_ids"] = rename_list(item.get("evidence_ids"))
    for item in world.get("relationships", []):
        if isinstance(item, dict):
            item["id"] = rename(item.get("id"))
            item["subject_id"] = rename(item.get("subject_id"))
            item["object_id"] = rename(item.get("object_id"))
            item["evidence_observation_ids"] = rename_list(item.get("evidence_observation_ids"))
    for item in world.get("event_hypotheses", []):
        if isinstance(item, dict):
            item["id"] = rename(item.get("id"))
            item["participant_entity_ids"] = rename_list(item.get("participant_entity_ids"))
            item["evidence_observation_ids"] = rename_list(item.get("evidence_observation_ids"))
    return envelope


def run_batch(
    video_paths: list[str | Path],
    *,
    method: str = "auto",
    region: tuple[float, float, float, float] | None = None,
    bbox: tuple[int, int, int, int] | None = None,
    tracking_options: dict[str, Any] | None = None,
    calibration: dict[str, float] | None = None,
    output_dir: str | Path | None = None,
    render: bool = True,
    segment_arcs: bool = True,
    max_objects: int = 1,
) -> dict[str, Any]:
    """Run the pipeline over several clips and aggregate a comparison table."""
    root = Path(output_dir) if output_dir else None
    clips: list[dict[str, Any]] = []
    for path in video_paths:
        destination = root / Path(path).stem if root else None
        try:
            output = run_pipeline(
                path,
                method=method,
                region=region,
                bbox=bbox,
                tracking_options=tracking_options,
                calibration=calibration,
                segment_arcs=segment_arcs,
                output_dir=destination,
                render=render,
                max_objects=max_objects,
            )
            clips.append({
                "source": str(path),
                "ok": True,
                "method": output.method,
                "provider": output.provider,
                "object_count": len(output.tracks),
                "derived": output.derived,
                "paths": output.paths,
            })
        except Exception as error:  # noqa: BLE001 - a batch reports per-clip failures
            clips.append({"source": str(path), "ok": False, "error": str(error)})
    succeeded = [clip for clip in clips if clip["ok"]]
    return {
        "schema_version": 1,
        "report_kind": "pipeline_batch",
        "summary": {
            "clip_count": len(clips),
            "succeeded": len(succeeded),
            "failed": len(clips) - len(succeeded),
            "confirmed_bounces_total": sum(
                clip["derived"]["confirmed_bounce_count"] for clip in succeeded
            ),
        },
        "clips": clips,
        "limitations": list(LIMITATIONS),
    }


def _analyze_track(
    track: Any,
    *,
    source_id: str,
    analysis_id: str,
    calibration: dict[str, float] | None,
    segment_arcs: bool,
    use_rust: bool,
) -> tuple[dict[str, Any], list[dict[str, Any]] | None, dict[str, Any]]:
    """Run the kernel on one track, split it into arcs, and derive estimates."""
    invocation = run_kernel(
        _points_to_csv(list(track.points), source_id),
        analysis_id=analysis_id,
        calibration=calibration,
        confidence_level=0.95,
        acceleration_significance=0.05,
        use_rust=use_rust,
    )
    arcs: list[dict[str, Any]] | None = None
    if segment_arcs:
        arcs = []
        for index, segment in enumerate(segment_track_at_apexes(list(track.points))):
            outcome = analyze_arc(
                segment,
                analysis_id=f"{analysis_id}-arc{index}",
                source_id=source_id,
                use_rust=use_rust,
            )
            if outcome is not None:
                arcs.append(outcome)
    return invocation.envelope, arcs, derive_metrics(track, arcs, calibration=calibration)


def _aggregate(objects: list[dict[str, Any]]) -> dict[str, Any]:
    """Summarize per-object estimates without pretending they share one track."""
    return {
        "object_count": len(objects),
        "confirmed_bounce_count": sum(
            int(obj["derived"].get("confirmed_bounce_count", 0)) for obj in objects
        ),
        "provisional_bounce_count": sum(
            int(obj["derived"].get("provisional_bounce_count", 0)) for obj in objects
        ),
        "tracked_points_total": sum(int(obj["point_count"]) for obj in objects),
        "objects": [
            {
                "track_index": obj["track_index"],
                "point_count": obj["point_count"],
                "failure_status": obj["failure_status"],
                "confirmed_bounce_count": obj["derived"].get("confirmed_bounce_count"),
                "gravity_px_s2_median": obj["derived"].get("gravity_px_s2_median"),
                "coefficient_of_restitution_median": obj["derived"].get(
                    "coefficient_of_restitution_median"
                ),
            }
            for obj in objects
        ],
        "estimate_basis": [
            "per-object estimates come from each track and its arc analyses",
            "multi-object identity association is a nearest-neighbour heuristic",
        ],
    }


def run_pipeline(
    video_path: str | Path,
    *,
    method: str = "auto",
    region: tuple[float, float, float, float] | None = None,
    bbox: tuple[int, int, int, int] | None = None,
    tracking_options: dict[str, Any] | None = None,
    calibration: dict[str, float] | None = None,
    segment_arcs: bool = True,
    max_objects: int = 1,
    output_dir: str | Path | None = None,
    render: bool = True,
    use_rust: bool = True,
    analysis_id: str | None = None,
    progress: Any | None = None,
) -> PipelineOutput:
    """Run a video through tracking, measurement, arc analysis, and reporting.

    ``max_objects`` greater than one switches to the multi-object providers and
    runs the kernel once per associated track. ``bbox`` initializes the
    single-object OpenCV providers (``mil``/``kcf``/``csrt``).
    """
    if isinstance(max_objects, bool) or not isinstance(max_objects, int) or max_objects < 1:
        raise ValueError("max_objects must be a positive integer")
    if method not in SUPPORTED_METHODS:
        raise ValueError(f"unknown tracking method: {method}")
    calibration = _validate_calibration(calibration)
    bbox = _validate_bbox(bbox)
    if max_objects > 1 and method in OPENCV_TRACKER_METHODS:
        raise ValueError(f"method {method!r} is single-object only; use max_objects=1")

    def notify(**payload: Any) -> None:
        if progress is not None:
            progress(payload)

    path = Path(video_path)
    notify(stage="probing", video=path.name)
    probe = probe_video(path)
    notify(stage="probed", frame_count=probe.get("frame_count"), width=probe.get("width"), height=probe.get("height"))
    notify(stage="tracking", method=method)
    method_used, tracks, attempts = _select_provider(
        path,
        method=method,
        region=region,
        tracking_options=tracking_options,
        frame_count=probe.get("frame_count"),
        height=probe.get("height"),
        max_objects=max_objects,
        width=probe.get("width"),
        bbox=bbox,
    )
    notify(stage="tracked", method=method_used, track_count=len(tracks))

    base_analysis_id = analysis_id or path.stem
    objects: list[dict[str, Any]] = []
    for index, track in enumerate(tracks):
        notify(stage="measuring", track_index=index, track_count=len(tracks))
        envelope, arcs, derived = _analyze_track(
            track,
            source_id=path.name,
            analysis_id=f"{base_analysis_id}-track{index}" if max_objects > 1 else base_analysis_id,
            calibration=calibration,
            segment_arcs=segment_arcs,
            use_rust=use_rust,
        )
        if max_objects > 1:
            envelope = _namespace_envelope_ids(envelope, index)
        objects.append({
            "track_index": index,
            "entity_ids": [
                item.get("id")
                for item in envelope.get("world_model", {}).get("entities", [])
                if isinstance(item, dict)
            ],
            "point_count": len(track.points),
            "failure_status": track.failure_status,
            "confirmed_bounce_count": int(derived.get("confirmed_bounce_count", 0)),
            "time_basis": track.time_basis,
            "warnings": list(track.warnings),
            "timing": track.timing.to_dict() if track.timing is not None else None,
            "source_timing": source_timing_from_points(list(track.points)),
            "provider": track.points[0].score_provider if track.points else None,
            "envelope": envelope,
            "arcs": arcs,
            "derived": derived,
        })
        notify(stage="measured", track_index=index, track_count=len(tracks), confirmed_bounces=objects[-1]["confirmed_bounce_count"])

    primary = objects[0]
    aggregate = _aggregate(objects)
    derived = aggregate if max_objects > 1 else primary["derived"]

    destination = Path(output_dir) if output_dir else path.parent / f"{path.stem}.lenslab"
    destination.mkdir(parents=True, exist_ok=True)
    paths: dict[str, str] = {}

    selected_attempt = next(
        (attempt for attempt in attempts if attempt["method"] == method_used and attempt["tracks"]),
        attempts[0],
    )
    result = {
        "schema_version": 1,
        "report_kind": "pipeline",
        "analysis_id": base_analysis_id,
        "source": probe,
        "method": method_used,
        "provider": primary["provider"],
        "provider_warning": selected_attempt.get("error"),
        "calibration": calibration,
        "object_count": len(objects),
        "tracking": {
            "point_count": primary["point_count"],
            "time_basis": primary["time_basis"],
            "failure_status": primary["failure_status"],
            "warnings": primary["warnings"],
            "timing": primary["timing"],
            "source_timing": primary["source_timing"],
        },
        "method_attempts": [
            {
                "method": attempt["method"],
                "coverage": attempt["coverage"],
                "quality": attempt.get("quality"),
                "track_count": len(attempt["tracks"]),
                "error": attempt["error"],
            }
            for attempt in attempts
        ],
        "objects": objects,
        "envelope": primary["envelope"],
        "arcs": primary["arcs"],
        "derived": derived,
        "primary_derived": primary["derived"],
        "limitations": list(LIMITATIONS),
    }
    result["advice"] = build_advice(
        primary["envelope"],
        timing=primary.get("timing"),
        calibration=calibration,
    )

    result_path = destination / "result.json"
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    paths["result"] = str(result_path)

    track_path = destination / "track.csv"
    track_path.write_text(_points_to_csv(list(tracks[0].points), path.name))
    paths["track"] = str(track_path)
    if max_objects > 1:
        for obj in objects:
            indexed_path = destination / f"track-{obj['track_index']}.csv"
            indexed_path.write_text(
                _points_to_csv(list(tracks[obj["track_index"]].points), path.name)
            )
            paths[f"track-{obj['track_index']}"] = str(indexed_path)

    output = PipelineOutput(
        source=probe,
        method=method_used,
        provider=str(result["provider"]),
        envelope=primary["envelope"],
        arcs=primary["arcs"],
        derived=derived,
        result=result,
        output_dir=destination,
        tracks=objects,
        paths=paths,
        raw_tracks=list(tracks),
    )
    summary_path = destination / "summary.txt"
    summary_path.write_text(build_summary_text(output))
    paths["summary"] = str(summary_path)

    if render:
        notify(stage="rendering")
        overlay = render_overlay(
            path, tracks[0], primary["arcs"], destination / "overlay.mp4", title=path.name
        )
        if overlay is not None:
            paths["overlay"] = str(overlay)
    result["paths"] = dict(paths)
    result_path.write_text(json.dumps(result, indent=2) + "\n")
    notify(stage="complete", artifact_keys=sorted(paths))
    return output
