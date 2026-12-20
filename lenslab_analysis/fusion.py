"""Cross-modal channel fusion, onset detection, and conflict diagnostics.

Video tracks and event hypotheses can be compared with a second timestamped
channel (for example audio RMS envelope or another sensor). This module detects
channel onsets, associates them with temporally aligned video event
hypotheses, and reports corroboration, ambiguity, unmatched evidence, and
clock-offset uncertainty. It never hides disagreement: unmatched events and
onsets are both surfaced explicitly, and suggested timing adjustments are
reported as estimates with assumptions.
"""

from __future__ import annotations

import math
from typing import Any

from lenslab_video.channels import ChannelError, align_channels


class FusionError(ValueError):
    """Fusion inputs are malformed or cannot be associated."""


def parse_series(series: Any) -> list[tuple[float, float]]:
    if not isinstance(series, list) or not series:
        raise FusionError("channel series must be a non-empty list of {timestamp_s, value}")
    parsed: list[tuple[float, float]] = []
    for index, item in enumerate(series):
        if not isinstance(item, dict) or "timestamp_s" not in item or "value" not in item:
            raise FusionError(f"series item {index} requires timestamp_s and value")
        try:
            timestamp = float(item["timestamp_s"])
            value = float(item["value"])
        except (TypeError, ValueError) as error:
            raise FusionError(f"series item {index} is not numeric") from error
        if not (math.isfinite(timestamp) and math.isfinite(value)):
            raise FusionError(f"series item {index} has non-finite values")
        parsed.append((timestamp, value))
    parsed.sort(key=lambda pair: pair[0])
    if any(second[0] <= first[0] for first, second in zip(parsed, parsed[1:])):
        raise FusionError("series timestamps must be strictly increasing")
    return parsed


def _median(values: list[float]) -> float:
    ordered = sorted(values)
    middle = len(ordered) // 2
    return ordered[middle] if len(ordered) % 2 else 0.5 * (ordered[middle - 1] + ordered[middle])


def detect_onsets(
    series: Any,
    *,
    threshold_fraction: float = 0.35,
    min_onset_separation_s: float = 0.05,
    min_prominence_fraction: float = 0.2,
) -> list[dict[str, Any]]:
    """Detect prominent local maxima (onsets/bursts) in a numeric series.

    Thresholds are relative fractions of the baseline-to-peak dynamic range,
    making the detector scale-invariant for normalized audio or sensor signals.
    """
    if not 0.0 <= threshold_fraction <= 1.0:
        raise FusionError("threshold_fraction must be within [0, 1]")
    if not 0.0 <= min_prominence_fraction <= 1.0:
        raise FusionError("min_prominence_fraction must be within [0, 1]")
    if not math.isfinite(min_onset_separation_s) or min_onset_separation_s < 0.0:
        raise FusionError("min_onset_separation_s must be finite and non-negative")
    parsed = parse_series(series)
    values = [pair[1] for pair in parsed]
    times = [pair[0] for pair in parsed]
    baseline = min(min(values), _median(values))
    peak = max(values)
    dynamic_range = peak - baseline
    if dynamic_range <= 0.0 or len(parsed) < 3:
        return []
    threshold = baseline + threshold_fraction * dynamic_range
    candidates: list[dict[str, Any]] = []
    for index in range(1, len(parsed) - 1):
        value = values[index]
        if value >= values[index - 1] and value >= values[index + 1] and value >= threshold:
            relative = (value - baseline) / dynamic_range
            if relative + 1e-12 < threshold_fraction or relative < min_prominence_fraction:
                continue
            # Estimate local prominence relative to the lower adjacent valley.
            left_valley = values[index - 1]
            cursor = index - 1
            while cursor > 0 and values[cursor - 1] <= value:
                cursor -= 1
                left_valley = min(left_valley, values[cursor])
            right_valley = values[index + 1]
            cursor = index + 1
            while cursor < len(parsed) - 1 and values[cursor + 1] <= value:
                cursor += 1
                right_valley = min(right_valley, values[cursor])
            prominence = (value - max(left_valley, right_valley)) / dynamic_range
            candidates.append({
                "timestamp_s": float(times[index]),
                "value": float(value),
                "relative_height": float(relative),
                "prominence": float(prominence),
                "index": index,
            })
    # Greedy non-maximum suppression by height then chronological order.
    selected: list[dict[str, Any]] = []
    for candidate in sorted(candidates, key=lambda item: (-item["value"], item["timestamp_s"])):
        if all(
            abs(candidate["timestamp_s"] - item["timestamp_s"]) >= min_onset_separation_s
            for item in selected
        ):
            selected.append(candidate)
    selected.sort(key=lambda item: item["timestamp_s"])
    return selected


def _event_time_bounds(event: dict[str, Any]) -> tuple[float, float] | None:
    try:
        start = float(event.get("start_time_s"))
        end = float(event.get("end_time_s"))
    except (TypeError, ValueError):
        return None
    if not (math.isfinite(start) and math.isfinite(end)) or end < start:
        return None
    return start, end


def _associate(
    events: list[dict[str, Any]],
    onset_times: list[float],
    *,
    tolerance_s: float,
) -> dict[str, Any]:
    associations: list[dict[str, Any]] = []
    matched_onset_indices: set[int] = set()
    for event in events:
        bounds = _event_time_bounds(event)
        if bounds is None:
            associations.append({
                "event_id": event.get("id"),
                "event_type": event.get("event_type"),
                "status": "invalid_event_window",
                "matched_onsets": [],
            })
            continue
        start, end = bounds
        center = 0.5 * (start + end)
        matched: list[dict[str, Any]] = []
        for index, onset_time in enumerate(onset_times):
            expanded_start = start - tolerance_s
            expanded_end = end + tolerance_s
            if expanded_start <= onset_time <= expanded_end:
                matched_onset_indices.add(index)
                residual = 0.0 if start <= onset_time <= end else min(
                    abs(onset_time - start), abs(onset_time - end)
                )
                matched.append({
                    "onset_index": index,
                    "onset_time_s": onset_time,
                    "residual_to_window_s": residual,
                    "offset_from_center_s": onset_time - center,
                    "within_event_window": start <= onset_time <= end,
                })
        if len(matched) == 1:
            status = "corroborated"
        elif len(matched) > 1:
            status = "ambiguous_multiple_onsets"
        else:
            status = "unsupported_by_channel"
        associations.append({
            "event_id": event.get("id"),
            "event_type": event.get("event_type"),
            "event_status": event.get("event_status"),
            "window_s": [start, end],
            "center_s": center,
            "status": status,
            "matched_onsets": matched,
        })
    unmatched = [
        index for index in range(len(onset_times)) if index not in matched_onset_indices
    ]
    return {"associations": associations, "unmatched_onset_indices": unmatched}


def estimate_clock_offset(
    onsets: list[dict[str, Any]],
    events: list[dict[str, Any]],
    *,
    max_abs_offset_s: float = 0.25,
    step_s: float = 0.01,
    tolerance_s: float = 0.1,
) -> dict[str, Any]:
    """Grid-search additive channel-clock offset maximizing onset/event support."""
    if not math.isfinite(max_abs_offset_s) or max_abs_offset_s < 0.0:
        raise FusionError("max_abs_offset_s must be finite and non-negative")
    if not math.isfinite(step_s) or step_s <= 0.0:
        raise FusionError("step_s must be positive and finite")
    if not math.isfinite(tolerance_s) or tolerance_s < 0.0:
        raise FusionError("tolerance_s must be finite and non-negative")
    if not onsets or not events:
        return {
            "searched": False,
            "reason": "clock-offset search requires at least one onset and one event hypothesis",
            "grid_step_s": step_s,
            "max_abs_offset_s": max_abs_offset_s,
            "best_offset_s": None,
            "grid": [],
        }
    onset_times = [item["timestamp_s"] for item in onsets]
    steps = int(round(max_abs_offset_s / step_s))
    grid: list[dict[str, Any]] = []
    best: dict[str, Any] | None = None
    for step in range(-steps, steps + 1):
        offset = step * step_s
        shifted = [time + offset for time in onset_times]
        result = _associate(events, shifted, tolerance_s=tolerance_s)
        matched = [
            onset
            for association in result["associations"]
            for onset in association["matched_onsets"]
        ]
        # Clock offset is identified by registration to event-window centers;
        # window edge residuals saturate inside the event window and would make
        # offsets non-identifiable within the window width.
        center_residuals = [item["offset_from_center_s"] for item in matched]
        residual_sq = sum(value ** 2 for value in center_residuals)
        entry = {
            "offset_s": offset,
            "matched_event_count": sum(
                1 for item in result["associations"] if item["matched_onsets"]
            ),
            "matched_onset_count": len(shifted) - len(result["unmatched_onset_indices"]),
            "residual_rms_s": (
                math.sqrt(residual_sq / len(center_residuals)) if center_residuals else None
            ),
        }
        grid.append(entry)
        key = (entry["matched_event_count"], -(entry["residual_rms_s"] or 0.0), -abs(offset))
        if best is None or key > best["_key"]:
            best = {**entry, "_key": key}
    assert best is not None
    best.pop("_key", None)
    return {
        "searched": True,
        "grid_step_s": step_s,
        "max_abs_offset_s": max_abs_offset_s,
        "best_offset_s": best["offset_s"],
        "matched_event_count": best["matched_event_count"],
        "matched_onset_count": best["matched_onset_count"],
        "residual_rms_s": best["residual_rms_s"],
        "residual_basis": "onset distance to matched event-window center",
        "offset_uncertainty_s": step_s,
        "grid": grid,
    }


def fuse_events(
    envelope: dict[str, Any],
    series: Any,
    *,
    name: str = "channel",
    max_skew_s: float = 0.05,
    tolerance_s: float = 0.1,
    onset_threshold_fraction: float = 0.35,
    min_onset_separation_s: float = 0.05,
    min_prominence_fraction: float = 0.2,
    interpolation: str = "nearest",
    clock_offset_s: float = 0.0,
    estimate_offset: bool = False,
    max_abs_offset_s: float = 0.25,
    offset_step_s: float = 0.01,
) -> dict[str, Any]:
    """Associate detected channel onsets with video event hypotheses.

    Returns corroboration/conflict diagnostics and alignment uncertainty. A
    corroborated event receives a fused timing estimate (mean matched onset
    time) plus a transparent combination note; uncorroborated events and
    unmatched onsets are both preserved as explicit disagreements.
    """
    if not isinstance(envelope, dict) or not isinstance(envelope.get("world_model"), dict):
        raise FusionError("fusion requires a v3-envelope-shaped object with world_model")
    if not math.isfinite(tolerance_s) or tolerance_s < 0.0:
        raise FusionError("tolerance_s must be finite and non-negative")
    world = envelope["world_model"]
    observations = [item for item in world.get("observations", []) if isinstance(item, dict)]
    events = [item for item in world.get("event_hypotheses", []) if isinstance(item, dict)]
    onsets = detect_onsets(
        series,
        threshold_fraction=onset_threshold_fraction,
        min_onset_separation_s=min_onset_separation_s,
        min_prominence_fraction=min_prominence_fraction,
    )
    alignment_payload: dict[str, Any]
    warnings: list[str] = []
    if observations:
        timestamps = [float(item.get("timestamp_s", 0.0)) for item in observations]
        try:
            aligned = align_channels(
                timestamps,
                series,
                name=name,
                max_skew_s=max_skew_s,
                interpolation=interpolation,
                clock_offset_s=clock_offset_s,
            )
            alignment_payload = aligned.to_dict()
            warnings.extend(aligned.warnings)
        except (ChannelError, TypeError, ValueError) as error:
            raise FusionError(str(error)) from error
    else:
        parsed = parse_series(series)
        alignment_payload = {
            "name": name,
            "track_samples": 0,
            "series_samples": len(parsed),
            "matched_samples": 0,
            "unmatched_track_samples": 0,
            "unmatched_series_samples": len(parsed),
            "max_skew_s": max_skew_s,
            "median_skew_s": None,
            "skew_rms_s": None,
            "matched_pairs": [],
            "warnings": ["envelope has no observations for temporal channel alignment"],
            "interpolation": interpolation,
            "clock_offset_s": float(clock_offset_s),
            "alignment_uncertainty_s": None,
            "source_interval_median_s": None,
        }
        warnings.append("envelope has no observations for temporal channel alignment")

    offset_search: dict[str, Any] | None = None
    effective_offset = float(clock_offset_s)
    if estimate_offset:
        offset_search = estimate_clock_offset(
            onsets,
            events,
            max_abs_offset_s=max_abs_offset_s,
            step_s=offset_step_s,
            tolerance_s=tolerance_s,
        )
        if offset_search.get("best_offset_s") is not None:
            effective_offset = float(offset_search["best_offset_s"])
    corrected_onsets = [
        {**onset, "raw_timestamp_s": onset["timestamp_s"],
         "timestamp_s": onset["timestamp_s"] + effective_offset}
        for onset in onsets
    ]
    onset_times = [item["timestamp_s"] for item in corrected_onsets]
    association = _associate(events, onset_times, tolerance_s=tolerance_s)
    associations = association["associations"]
    conflicts: list[dict[str, Any]] = []

    # Competing hypotheses of the same event_type whose windows overlap in
    # time: if the channel supports one alternative but not another, surface it.
    for index, association_entry in enumerate(associations):
        if association_entry["status"] == "unsupported_by_channel":
            event = events[index] if index < len(events) else {}
            bounds = _event_time_bounds(event)
            competing = []
            if bounds is not None:
                for other_index, other in enumerate(events):
                    if other_index == index:
                        continue
                    if other.get("event_type") != event.get("event_type"):
                        continue
                    other_bounds = _event_time_bounds(other)
                    if other_bounds is None:
                        continue
                    if other_bounds[0] <= bounds[1] and other_bounds[1] >= bounds[0]:
                        competing.append(other.get("id"))
            if competing:
                conflicts.append({
                    "kind": "competing_hypotheses_conflict",
                    "severity": "high",
                    "event_id": event.get("id"),
                    "competing_event_ids": competing,
                    "message": (
                        "overlapping competing hypotheses exist and the channel does not "
                        "support this candidate"
                    ),
                })
            else:
                conflicts.append({
                    "kind": "event_without_channel_support",
                    "severity": "medium",
                    "event_id": event.get("id"),
                    "message": (
                        "video event hypothesis has no channel onset within tolerance; "
                        "the channel may be insensitive to this event or the sources disagree"
                    ),
                })
        elif association_entry["status"] == "ambiguous_multiple_onsets":
            conflicts.append({
                "kind": "ambiguous_event_onsets",
                "severity": "medium",
                "event_id": association_entry["event_id"],
                "message": "multiple channel onsets fall inside the event tolerance window",
            })
        # Fused time estimate: mean matched onset time when corroborated.
        matched = association_entry.get("matched_onsets", [])
        if matched:
            fused_time = sum(item["onset_time_s"] for item in matched) / len(matched)
            alignment_uncertainty = alignment_payload.get("alignment_uncertainty_s")
            event_half_width = (
                0.5 * (association_entry["window_s"][1] - association_entry["window_s"][0])
                if association_entry.get("window_s") else None
            )
            components = [
                value for value in (alignment_uncertainty, event_half_width)
                if isinstance(value, (int, float)) and value is not None
            ]
            association_entry["fused_event_time_s"] = fused_time
            association_entry["fused_time_shift_from_center_s"] = (
                fused_time - association_entry["center_s"]
            )
            association_entry["fused_time_combined_half_width_s"] = (
                math.hypot(*components) if components else None
            )
            association_entry["fused_time_basis"] = (
                "mean matched channel onset time; half-width combines channel alignment "
                "uncertainty and video event-window half-width in quadrature"
            )
        else:
            association_entry["fused_event_time_s"] = association_entry.get("center_s")
            association_entry["fused_time_shift_from_center_s"] = 0.0
            association_entry["fused_time_combined_half_width_s"] = (
                0.5 * (association_entry["window_s"][1] - association_entry["window_s"][0])
                if association_entry.get("window_s") else None
            )
            association_entry["fused_time_basis"] = "video event-window center only (no corroborating onset)"

    for onset_index in association["unmatched_onset_indices"]:
        onset = corrected_onsets[onset_index]
        conflicts.append({
            "kind": "channel_onset_without_event_support",
            "severity": "medium",
            "onset_index": onset_index,
            "onset_time_s": onset["timestamp_s"],
            "message": (
                "channel onset has no video event hypothesis within tolerance; "
                "the event may be missing from video or the channel signal may be spurious"
            ),
        })

    corroborated = sum(1 for item in associations if item["status"] == "corroborated")
    return {
        "schema_version": 1,
        "report_kind": "cross_modal_fusion",
        "analysis_id": envelope.get("analysis_id"),
        "channel": {"name": name},
        "parameters": {
            "max_skew_s": max_skew_s,
            "tolerance_s": tolerance_s,
            "onset_threshold_fraction": onset_threshold_fraction,
            "min_onset_separation_s": min_onset_separation_s,
            "min_prominence_fraction": min_prominence_fraction,
            "interpolation": interpolation,
            "clock_offset_s": float(clock_offset_s),
            "estimate_offset": bool(estimate_offset),
            "effective_clock_offset_s": effective_offset,
        },
        "alignment": alignment_payload,
        "clock_offset_search": offset_search,
        "onsets": corrected_onsets,
        "event_associations": associations,
        "conflicts": conflicts,
        "warnings": warnings,
        "summary": {
            "channel_onset_count": len(corrected_onsets),
            "event_hypothesis_count": len(events),
            "corroborated_events": corroborated,
            "unsupported_events": sum(
                1 for item in associations if item["status"] == "unsupported_by_channel"
            ),
            "ambiguous_events": sum(
                1 for item in associations if item["status"] == "ambiguous_multiple_onsets"
            ),
            "unmatched_onsets": len(association["unmatched_onset_indices"]),
            "conflict_count": len(conflicts),
        },
        "assumptions": [
            "temporal proximity is evidence of association, not proof of physical coupling",
            "onset detection uses relative baseline-to-peak thresholds",
            "alignment uncertainty is sampling-limited for interpolated or nearest matching",
        ],
        "limitations": [
            "a missing channel onset does not prove the video event is false; the channel may be insensitive",
            "a channel onset without a video event may indicate a missed video event or an unrelated signal",
            "fused timing estimates are descriptive combinations, not calibrated posteriors",
        ],
    }


__all__ = [
    "FusionError",
    "detect_onsets",
    "estimate_clock_offset",
    "fuse_events",
    "parse_series",
]
