"""Active-observation advice: identify evidence gaps and next observations."""

from __future__ import annotations

from typing import Any

from lenslab_video.timing import analyze_timestamps

PRIORITY_ORDER = {"high": 0, "medium": 1, "low": 2}


def _timing_payload(envelope: dict[str, Any], timing: dict[str, Any] | None) -> dict[str, Any]:
    if isinstance(timing, dict):
        return dict(timing)
    timestamps = [
        float(item.get("timestamp_s", 0.0))
        for item in envelope.get("world_model", {}).get("observations", [])
        if isinstance(item, dict)
    ]
    if not timestamps:
        return {"sample_count": 0, "warnings": []}
    report = analyze_timestamps(timestamps)
    payload = report.to_dict()
    payload["warnings"] = report.warnings()
    return payload


def build_advice(
    envelope: dict[str, Any],
    *,
    timing: dict[str, Any] | None = None,
    calibration: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Recommend additional observations that could reduce current ambiguity.

    Expected-information-gain scores are transparent heuristics based on the
    current envelope, timing diagnostics, and calibration state. They are
    planning aids, not calibrated probabilities or guarantees.
    """
    if not isinstance(envelope, dict) or not isinstance(envelope.get("world_model"), dict):
        raise ValueError("advice requires a result envelope with a world_model")
    world = envelope["world_model"]
    observations = [
        item for item in world.get("observations", []) if isinstance(item, dict)
    ]
    measurements = [
        item for item in world.get("measurements", []) if isinstance(item, dict)
    ]
    events = [
        item for item in world.get("event_hypotheses", []) if isinstance(item, dict)
    ]
    calibrations = world.get("calibrations", []) or []
    timing_payload = _timing_payload(envelope, timing)
    calibrated = bool(calibrations) or calibration is not None

    gaps: list[dict[str, Any]] = []
    recommendations: list[dict[str, Any]] = []

    def add_gap(kind: str, severity: str, description: str, affected: list[str] | None = None) -> str:
        gap_id = f"gap-{len(gaps) + 1}"
        gaps.append({
            "id": gap_id,
            "kind": kind,
            "severity": severity,
            "description": description,
            "affected_ids": list(affected or []),
        })
        return gap_id

    def add_recommendation(
        *,
        action: str,
        priority: str,
        gain: float,
        rationale: str,
        addresses: list[str],
        missing_evidence: str,
        related_measurements: list[str] | None = None,
        related_events: list[str] | None = None,
    ) -> None:
        recommendations.append({
            "action": action,
            "priority": priority,
            "expected_information_gain": round(max(0.0, min(1.0, gain)), 3),
            "rationale": rationale,
            "addresses": addresses,
            "missing_evidence": missing_evidence,
            "related_measurement_ids": list(related_measurements or []),
            "related_event_ids": list(related_events or []),
        })

    if not calibrated:
        gap = add_gap(
            "scale_uncalibrated",
            "high",
            "No planar scale calibration is attached; metric velocity, acceleration, "
            "gravity, and speed are not identifiable from pixels alone.",
            [item.get("id") for item in measurements if isinstance(item.get("id"), str)],
        )
        add_recommendation(
            action="add_planar_scale_calibration",
            priority="high",
            gain=0.9,
            rationale=(
                "A known reference length and origin on the motion plane converts "
                "pixel quantities to meters and m/s; this is the single largest "
                "identifiability gap for physical claims."
            ),
            addresses=[gap],
            missing_evidence="reference_px, reference_m, origin_x, origin_y on the motion plane",
            related_measurements=[item.get("id") for item in measurements if isinstance(item.get("id"), str)],
        )
    else:
        gap = add_gap(
            "calibration_uncertainty_unpropagated",
            "medium",
            "Planar calibration is present, but reference-length uncertainty is not "
            "propagated into measurement intervals.",
        )
        add_recommendation(
            action="refine_scale_reference_measurement",
            priority="medium",
            gain=0.35,
            rationale=(
                "A uniform reference-length error biases metric velocities and "
                "accelerations proportionally; measuring a longer reference with a "
                "known uncertainty tightens that bias."
            ),
            addresses=[gap],
            missing_evidence="reference measurement uncertainty and a longer or better-aligned reference length",
            related_measurements=[item.get("id") for item in measurements if isinstance(item.get("id"), str)],
        )

    observations_sorted = sorted(observations, key=lambda item: float(item.get("timestamp_s", 0.0)))
    count = len(observations_sorted)
    if count:
        timestamps = [float(item.get("timestamp_s", 0.0)) for item in observations_sorted]
        duration = timestamps[-1] - timestamps[0]
        dt_median = timing_payload.get("dt_median_s")
        dt_median = float(dt_median) if isinstance(dt_median, (int, float)) and dt_median > 0 else None
    else:
        duration = 0.0
        dt_median = None
    if count < 6 or (dt_median is not None and duration < 4.0 * dt_median):
        gap = add_gap(
            "short_observation_support",
            "high" if count < 4 else "medium",
            f"The track has {count} observation(s) over {duration:.3f} s; parameter "
            "estimates and event localization have limited support.",
        )
        add_recommendation(
            action="capture_longer_or_higher_timing_support",
            priority="high" if count < 4 else "medium",
            gain=0.55 if count < 4 else 0.35,
            rationale=(
                "More observations across the motion reduce slope/curvature standard "
                "errors and shrink bounce bracketing windows."
            ),
            addresses=[gap],
            missing_evidence="additional frames spanning the full motion or a longer capture",
        )

    irregular = (
        timing_payload.get("is_uniform") is False
        or int(timing_payload.get("duplicate_count") or 0) > 0
        or int(timing_payload.get("non_monotonic_count") or 0) > 0
    )
    if irregular:
        gap = add_gap(
            "irregular_timing",
            "high" if int(timing_payload.get("duplicate_count") or 0) or int(
                timing_payload.get("non_monotonic_count") or 0
            ) else "medium",
            "Sampling is non-uniform or contains duplicate/non-monotonic timestamps; "
            "constant-dt assumptions and event windows are weakened.",
        )
        add_recommendation(
            action="stabilize_frame_timing",
            priority="high" if int(timing_payload.get("duplicate_count") or 0) else "medium",
            gain=0.6,
            rationale=(
                "Recording with a fixed-rate source clock (or preserving accurate "
                "presentation timestamps) removes timestamp jitter as a confounder."
            ),
            addresses=[gap],
            missing_evidence="uniform source timestamps or verified frame timing metadata",
        )

    if observations:
        xs = [float(item["coordinates"][0]) for item in observations if len(item.get("coordinates", [])) == 2]
        ys = [float(item["coordinates"][1]) for item in observations if len(item.get("coordinates", [])) == 2]
        span_x = max(xs) - min(xs) if xs else 0.0
        span_y = max(ys) - min(ys) if ys else 0.0
    else:
        span_x = span_y = 0.0
    if observations and span_x <= 1e-9 and span_y <= 1e-9:
        gap = add_gap(
            "stationary_track",
            "high",
            "The tracked point does not move in the image plane; motion estimates "
            "are indeterminate or the provider locked onto a static patch.",
            [item.get("id") for item in observations[:3] if isinstance(item.get("id"), str)],
        )
        add_recommendation(
            action="verify_target_or_use_prompted_provider",
            priority="high",
            gain=0.75,
            rationale=(
                "Dense pixel information exists in the frames, but this track contains "
                "no motion; re-initialize the prompt/region or check the scene."
            ),
            addresses=[gap],
            missing_evidence="a verified moving-target track (bbox/region/prompt or detector threshold change)",
        )

    unquantified = [
        item for item in measurements
        if isinstance(item.get("uncertainty_status"), dict)
        and item["uncertainty_status"].get("status") != "quantified"
    ]
    if unquantified:
        ids = [item.get("id") for item in unquantified if isinstance(item.get("id"), str)]
        gap = add_gap(
            "uncertainty_not_quantified",
            "high",
            "One or more measurements do not have quantified intervals under the "
            "current support assumptions.",
            ids,
        )
        add_recommendation(
            action="collect_more_observations_for_interval_estimation",
            priority="high",
            gain=0.5,
            rationale=(
                "Residual variance and coefficient standard errors require enough "
                "samples (and unique timestamps) to estimate intervals instead of "
                "returning not_quantified."
            ),
            addresses=[gap],
            missing_evidence="at least three observations for linear intervals and four for quadratic/event intervals",
            related_measurements=ids,
        )

    provisional_events = [
        item for item in events if item.get("event_status") in ("provisional", "indeterminate")
    ]
    if provisional_events:
        ids = [item.get("id") for item in provisional_events if isinstance(item.get("id"), str)]
        statuses = sorted({str(item.get("event_status")) for item in provisional_events})
        gap = add_gap(
            "event_not_confirmed",
            "high" if "indeterminate" in statuses else "medium",
            f"Event hypotheses are {', '.join(statuses)}; support is insufficient to "
            "confirm the event at the configured significance level.",
            ids,
        )
        add_recommendation(
            action="sample_denser_near_event_window",
            priority="high" if "indeterminate" in statuses else "medium",
            gain=0.65,
            rationale=(
                "Denser samples around the candidate bracket reduce velocity standard "
                "errors and localize the impact window; an independent view/channel "
                "can distinguish contact from other discontinuities."
            ),
            addresses=[gap],
            missing_evidence="higher frame rate around the event window or a synchronized independent observation",
            related_events=ids,
        )

    gap = add_gap(
        "monocular_planar_model",
        "low",
        "The current measurement model assumes a single camera view and planar "
        "motion; depth, out-of-plane rotation, and 3D trajectory are not identifiable.",
    )
    add_recommendation(
        action="add_second_view_or_reference_geometry",
        priority="medium" if any(
            "bounce" in str(item.get("event_type", "")) for item in events
        ) else "low",
        gain=0.7,
        rationale=(
            "A calibrated second view or known scene geometry constrains depth and "
            "surface orientation, which a single monocular track cannot resolve."
        ),
        addresses=[gap],
        missing_evidence="a synchronized second camera with known relative geometry, or scene/depth reference",
    )
    if not envelope.get("channel_alignment"):
        gap = add_gap(
            "no_independent_channel",
            "low",
            "Only one observation channel is attached; cross-modal consistency and "
            "clock alignment cannot be checked.",
        )
        add_recommendation(
            action="add_synchronized_sensor_or_audio_channel",
            priority="low",
            gain=0.4,
            rationale=(
                "An independent timestamped channel (for example audio or an IMU) "
                "allows temporal alignment diagnostics and conflict checks."
            ),
            addresses=[gap],
            missing_evidence="a timestamped audio WAV or sensor series captured with the same clock",
        )

    recommendations.sort(
        key=lambda item: (
            PRIORITY_ORDER.get(item["priority"], 9),
            -float(item["expected_information_gain"]),
            item["action"],
        )
    )
    for index, recommendation in enumerate(recommendations, start=1):
        recommendation["id"] = f"rec-{index}"

    event_statuses: dict[str, int] = {}
    for event in events:
        key = str(event.get("event_status"))
        event_statuses[key] = event_statuses.get(key, 0) + 1
    measurement_statuses: dict[str, int] = {}
    for measurement in measurements:
        key = str(measurement.get("status"))
        measurement_statuses[key] = measurement_statuses.get(key, 0) + 1
    return {
        "schema_version": 1,
        "report_kind": "active_observation_advice",
        "analysis_id": envelope.get("analysis_id"),
        "analysis_schema_version": envelope.get("schema_version"),
        "quality": {
            "observation_count": count,
            "duration_s": duration,
            "dt_median_s": dt_median,
            "jitter_cv": timing_payload.get("jitter_cv"),
            "is_uniform": timing_payload.get("is_uniform"),
            "duplicate_count": timing_payload.get("duplicate_count", 0),
            "non_monotonic_count": timing_payload.get("non_monotonic_count", 0),
            "spatial_span_px": [span_x, span_y],
            "calibrated": calibrated,
            "measurement_statuses": measurement_statuses,
            "event_statuses": event_statuses,
            "quantified_measurements": sum(
                1 for item in measurements
                if isinstance(item.get("uncertainty_status"), dict)
                and item["uncertainty_status"].get("status") == "quantified"
            ),
            "measurement_count": len(measurements),
        },
        "gaps": gaps,
        "recommendations": recommendations,
        "limitations": [
            "expected_information_gain values are transparent planning heuristics, not calibrated probabilities",
            "recommendations are advisory and do not establish scientific conclusions",
            "prospective validation is required before relying on a recommendation strategy",
        ],
    }


__all__ = ["build_advice"]
