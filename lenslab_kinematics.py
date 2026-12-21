"""Kinematics estimation for tracked motion: smoothing, bounces and ballistic fits.

This module exists to make Newtonian analysis honest and robust on real,
noisy, variable-frame-rate video:

* derivatives use local quadratic (Savitzky-Golay-like) polynomial fits with a
  time-aware window instead of a fixed ±2-frame finite difference, and clamp
  the fit window at detected impact times so velocity jumps are not smeared
  across a bounce;
* impact candidates are detected from smoothed vertical trajectory maxima
  (image y increases downward) with prominence and time-separation checks;
* free-flight arcs between impacts are fitted with a quadratic in y(t) and a
  linear model in x(t), yielding per-arc acceleration, R² and residual curves.

All quantities are estimates in pixel-space unless a length calibration is
supplied. Anything not supported by the data is omitted rather than invented.
"""

from __future__ import annotations

import math
from typing import Any

import numpy as np

KINEMATICS_ALGORITHM_VERSION = "lenslab_kinematics.v1"


def _odd(value: int, minimum: int = 3, maximum: int | None = None) -> int:
    value = max(minimum, int(value))
    if value % 2 == 0:
        value += 1
    if maximum is not None:
        maximum = max(minimum, int(maximum))
        if maximum % 2 == 0:
            maximum -= 1
        value = min(value, maximum)
    return value


def _moving_average(values: np.ndarray, window: int) -> np.ndarray:
    count = len(values)
    if count == 0 or window <= 1:
        return values.astype(np.float64, copy=True)
    half = min(window // 2, max(1, (count - 1) // 2))
    result = np.empty(count, dtype=np.float64)
    for index in range(count):
        low = max(0, index - half)
        high = min(count, index + half + 1)
        result[index] = float(np.mean(values[low:high]))
    return result


def _median_dt(times: np.ndarray) -> float:
    if len(times) < 2:
        return 0.0
    diffs = np.diff(times)
    diffs = diffs[np.isfinite(diffs) & (diffs > 0)]
    return float(np.median(diffs)) if diffs.size else 0.0


def _segment_ranges(count: int, break_indices: list[int]) -> list[tuple[int, int]]:
    """Return inclusive index ranges split at break indices."""
    cuts = sorted({int(index) for index in break_indices if 0 < int(index) < count})
    bounds = [0, *cuts, count]
    ranges: list[tuple[int, int]] = []
    for start, end in zip(bounds, bounds[1:]):
        if end > start:
            ranges.append((start, end - 1))
    return ranges


def _local_axis_derivatives(
    times: np.ndarray,
    values: np.ndarray,
    *,
    break_indices: list[int],
    velocity_window: int,
    acceleration_window: int,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Local quadratic fit value / first / second derivative per segment."""
    count = len(times)
    smoothed = np.asarray(values, dtype=np.float64).copy()
    velocity = np.zeros(count, dtype=np.float64)
    acceleration = np.zeros(count, dtype=np.float64)
    if count == 0:
        return smoothed, velocity, acceleration
    if count == 1:
        return smoothed, velocity, acceleration

    def fit_at(low: int, high: int, target_time: float, need_second: bool) -> tuple[float, float, float]:
        n = high - low + 1
        if n < 2:
            return float(values[low]), 0.0, 0.0
        if n == 2:
            span = float(times[high] - times[low])
            slope = float(values[high] - values[low]) / span if span > 0 else 0.0
            center = float(values[low]) + slope * (target_time - float(times[low]))
            return center, slope, 0.0
        dt = np.asarray(times[low:high + 1], dtype=np.float64) - target_time
        span = float(np.max(np.abs(dt))) or 1.0
        scaled = dt / span
        target = np.asarray(values[low:high + 1], dtype=np.float64)
        if n >= 4 and need_second:
            design = np.column_stack([np.ones_like(scaled), scaled, scaled * scaled, scaled ** 3])
            try:
                coefficients, *_ = np.linalg.lstsq(design, target, rcond=None)
            except np.linalg.LinAlgError:
                return float(values[low + (high - low) // 2]), 0.0, 0.0
            if not np.isfinite(coefficients).all():
                return float(values[low + (high - low) // 2]), 0.0, 0.0
            c0, c1, c2 = coefficients[0], coefficients[1], coefficients[2]
            return float(c0), float(c1 / span), float(2.0 * c2 / (span * span))
        design = np.column_stack([np.ones_like(scaled), scaled, scaled * scaled])
        try:
            coefficients, *_ = np.linalg.lstsq(design, target, rcond=None)
        except np.linalg.LinAlgError:
            return float(values[low + (high - low) // 2]), 0.0, 0.0
        if not np.isfinite(coefficients).all():
            return float(values[low + (high - low) // 2]), 0.0, 0.0
        c0, c1, c2 = coefficients[0], coefficients[1], coefficients[2]
        return float(c0), float(c1 / span), float(2.0 * c2 / (span * span))

    for seg_start, seg_end in _segment_ranges(count, break_indices):
        seg_count = seg_end - seg_start + 1
        for index in range(seg_start, seg_end + 1):
            half_v = max(1, (min(velocity_window, seg_count if seg_count % 2 == 1 else max(1, seg_count - 1)) - 1) // 2)
            low = max(seg_start, index - half_v)
            high = min(seg_end, index + half_v)
            if high - low + 1 < 3:
                low = max(seg_start, index - 1)
                high = min(seg_end, index + 1)
            value, first, _second = fit_at(low, high, float(times[index]), need_second=False)
            smoothed[index] = value
            velocity[index] = first
            half_a = max(1, (min(acceleration_window, seg_count if seg_count % 2 == 1 else max(1, seg_count - 1)) - 1) // 2)
            low_a = max(seg_start, index - half_a)
            high_a = min(seg_end, index + half_a)
            if high_a - low_a + 1 < 3:
                low_a = max(seg_start, index - 1)
                high_a = min(seg_end, index + 1)
            _value_a, _first_a, second_a = fit_at(low_a, high_a, float(times[index]), need_second=True)
            acceleration[index] = second_a
    return smoothed, velocity, acceleration


def clean_track_outliers(
    times: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    *,
    min_pixel_threshold: float = 2.5,
    extent_fraction: float = 0.018,
) -> tuple[np.ndarray, np.ndarray, dict[str, Any]]:
    """Repair isolated tracker jumps while preserving real turns/bounces.

    A Hampel-style rolling-median test flags samples whose position deviates
    strongly from their local neighbourhood on either axis. Flagged runs are
    linearly interpolated between the nearest valid samples so derivatives and
    ballistic fits are not corrupted by one-frame template/shadow glitches.
    """
    times = np.asarray(times, dtype=np.float64)
    xs = np.asarray(xs, dtype=np.float64).copy()
    ys = np.asarray(ys, dtype=np.float64).copy()
    count = len(times)
    if count < 5:
        return xs, ys, {"method": "hampel_median_track_cleaner", "repaired_count": 0, "repaired_indices": []}

    def clean_axis(values: np.ndarray, extent: float) -> tuple[np.ndarray, list[int]]:
        cleaned = values.copy()
        threshold = max(min_pixel_threshold, extent_fraction * max(1.0, extent))
        replaced: list[int] = []
        window = 5
        half = window // 2
        for index in range(count):
            low = max(0, index - half)
            high = min(count, index + half + 1)
            neighbours = np.concatenate([values[low:index], values[index + 1:high]])
            if len(neighbours) < 3:
                continue
            median = float(np.median(neighbours))
            residual = float(values[index] - median)
            if abs(residual) > threshold:
                # Keep conservative: only repair if neighbours are mutually
                # consistent (a real sharp turn differs on both sides).
                neighbour_spread = float(np.max(neighbours) - np.min(neighbours))
                if abs(residual) > 1.8 * max(threshold, neighbour_spread):
                    replaced.append(index)
                elif abs(residual) > threshold and neighbour_spread <= 2.2 * threshold:
                    replaced.append(index)
        if not replaced:
            return cleaned, []
        valid = np.ones(count, dtype=bool)
        valid[replaced] = False
        valid_indices = np.where(valid)[0]
        if valid_indices.size == 0:
            return cleaned, []
        # Interpolate in time so nonuniform timestamps are respected.
        cleaned = np.interp(times, times[valid_indices], values[valid_indices]).astype(np.float64)
        # Preserve valid points exactly (np.interp at valid x equals value).
        return cleaned, replaced

    x_extent = float(np.max(xs) - np.min(xs)) if count else 0.0
    y_extent = float(np.max(ys) - np.min(ys)) if count else 0.0
    cleaned_x, replaced_x = clean_axis(xs, x_extent)
    cleaned_y, replaced_y = clean_axis(ys, y_extent)
    repaired = sorted(set(replaced_x) | set(replaced_y))

    # Persistent discontinuity guard: a tracker that loses the object and
    # reacquires something else jumps far away in one frame and then stays
    # there (scene cut, locked onto background, etc.). Left in place it would
    # create huge fake velocities/accelerations. Isolated spikes were already
    # interpolated above; a jump that persists marks the end of the valid
    # continuous segment, so report where kinematics should be truncated.
    truncated_index: int | None = None
    truncated_time_s: float | None = None
    if count >= 12:
        steps = np.hypot(np.diff(cleaned_x), np.diff(cleaned_y))
        extent = max(x_extent, y_extent, 1.0)
        moving = steps[steps > 1e-9]
        typical_step = float(np.median(moving)) if moving.size else 0.0
        jump_threshold = max(20.0, 0.05 * extent, 8.0 * typical_step)
        for raw_index in np.where(steps > jump_threshold)[0]:
            index = int(raw_index)
            post_end = min(count, index + 11)
            if post_end - (index + 1) < 3:
                continue
            pre_x = float(cleaned_x[index])
            pre_y = float(cleaned_y[index])
            remaining = np.hypot(
                cleaned_x[index + 1:post_end] - pre_x,
                cleaned_y[index + 1:post_end] - pre_y,
            )
            if float(np.median(remaining)) > 0.5 * jump_threshold:
                keep = index + 1
                if keep >= 6:
                    truncated_index = keep
                    truncated_time_s = round(float(times[keep - 1]), 6)
                    break

    return cleaned_x, cleaned_y, {
        "method": "hampel_rolling_median_track_cleaner",
        "repaired_count": len(repaired),
        "repaired_indices": repaired[:100],
        "repaired_times_s": [round(float(times[index]), 6) for index in repaired[:100]],
        "truncated_at_index": truncated_index,
        "truncated_at_time_s": truncated_time_s,
        "truncation_reason": (
            "persistent position jump (tracker reacquisition or scene cut)" if truncated_index else None
        ),
        "note": "isolated tracker spikes were interpolated; valid samples are unchanged",
    }


def smooth_kinematics(
    times: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    *,
    break_times: list[float] | None = None,
    target_velocity_window_s: float = 0.10,
    target_acceleration_window_s: float = 0.18,
) -> dict[str, Any]:
    """Smooth position and estimate velocity/acceleration with adaptive windows."""
    times = np.asarray(times, dtype=np.float64)
    xs = np.asarray(xs, dtype=np.float64)
    ys = np.asarray(ys, dtype=np.float64)
    count = len(times)
    dt = _median_dt(times)
    if dt <= 0.0:
        dt = 1.0 / 30.0
    velocity_window = _odd(round(target_velocity_window_s / dt), minimum=3, maximum=15)
    acceleration_window = _odd(round(target_acceleration_window_s / dt), minimum=3, maximum=21)
    if acceleration_window < velocity_window:
        acceleration_window = velocity_window
    break_indices: list[int] = []
    for break_time in break_times or []:
        if not math.isfinite(float(break_time)):
            continue
        index = int(np.argmin(np.abs(times - float(break_time))))
        if 0 < index < count:
            break_indices.append(index)
    smoothed_x, vx, ax = _local_axis_derivatives(
        times, xs,
        break_indices=break_indices,
        velocity_window=velocity_window,
        acceleration_window=acceleration_window,
    )
    smoothed_y, vy, ay = _local_axis_derivatives(
        times, ys,
        break_indices=break_indices,
        velocity_window=velocity_window,
        acceleration_window=acceleration_window,
    )
    return {
        "vx": vx,
        "vy": vy,
        "ax": ax,
        "ay": ay,
        "smoothed_x": smoothed_x,
        "smoothed_y": smoothed_y,
        "metadata": {
            "method": "segmented_local_quadratic_savitzky_golay",
            "algorithm_version": KINEMATICS_ALGORITHM_VERSION,
            "median_dt_s": round(dt, 6),
            "velocity_window_samples": velocity_window,
            "acceleration_window_samples": acceleration_window,
            "velocity_window_s": round(velocity_window * dt, 4),
            "acceleration_window_s": round(acceleration_window * dt, 4),
            "break_times_s": sorted(round(float(value), 6) for value in break_times or []),
            "note": (
                "velocity and acceleration are local quadratic polynomial derivative estimates "
                "over time-aware windows; windows are clamped at detected impact times so jumps are not smoothed across bounces"
            ),
        },
    }


def detect_bounces(
    times: np.ndarray,
    ys: np.ndarray,
    *,
    min_prominence_fraction: float = 0.004,
    min_separation_s: float = 0.06,
) -> list[float]:
    """Detect bounce-like local maxima of vertical coordinate (image y down)."""
    times = np.asarray(times, dtype=np.float64)
    ys = np.asarray(ys, dtype=np.float64)
    count = len(times)
    if count < 5:
        return []
    dt = _median_dt(times)
    if dt <= 0.0:
        return []
    extent = float(np.max(ys) - np.min(ys))
    if extent <= 1e-9:
        return []
    smooth_window = _odd(round(0.06 / dt), minimum=3, maximum=11)
    smoothed = _moving_average(ys, smooth_window)
    candidates: list[tuple[int, float]] = []
    for index in range(1, count - 1):
        if smoothed[index] >= smoothed[index - 1] and smoothed[index] >= smoothed[index + 1]:
            # Exclude tiny plateau ripple: require a real rise on both sides.
            span = max(3, int(round(0.30 / dt)))
            low = max(0, index - span)
            high = min(count, index + span + 1)
            left_min = float(np.min(smoothed[low:index + 1]))
            right_min = float(np.min(smoothed[index:high]))
            prominence = float(smoothed[index] - max(left_min, right_min))
            if prominence >= min_prominence_fraction * extent:
                candidates.append((index, prominence))
    if not candidates:
        return []
    # Keep the strongest prominence if candidates are too close in time.
    min_gap = max(1, int(round(min_separation_s / dt)))
    selected: list[tuple[int, float]] = []
    for index, prominence in sorted(candidates, key=lambda item: -item[1]):
        if all(abs(index - existing[0]) >= min_gap for existing in selected):
            selected.append((index, prominence))
    selected.sort(key=lambda item: item[0])
    return [round(float(times[index]), 6) for index, _prominence in selected[:20]]


def merge_bounce_times(
    trajectory_bounces: list[float],
    kernel_bounces: list[float],
    *,
    tolerance_s: float = 0.10,
) -> list[float]:
    merged = sorted(round(float(value), 6) for value in trajectory_bounces if math.isfinite(float(value)))
    for value in sorted(float(item) for item in kernel_bounces if math.isfinite(float(item))):
        if not any(abs(value - existing) <= tolerance_s for existing in merged):
            merged.append(round(value, 6))
    return sorted(merged)


def compute_arc_fits(
    times: np.ndarray,
    xs: np.ndarray,
    ys: np.ndarray,
    bounce_times: list[float],
    *,
    length_scale: float = 1.0,
    length_unit: str = "px",
    speed_unit: str = "px/s",
    acceleration_unit: str = "px/s²",
) -> dict[str, Any]:
    """Fit y(t)=quadratic and x(t)=linear on each free-flight segment."""
    times = np.asarray(times, dtype=np.float64)
    xs = np.asarray(xs, dtype=np.float64)
    ys = np.asarray(ys, dtype=np.float64)
    count = len(times)
    if count < 4:
        return {"arc_fits": [], "gravity_fit": None, "restitution_fit": None, "bounce_times_s": list(bounce_times)}
    dt = _median_dt(times) or 1.0 / 30.0
    bounce_indices = sorted({
        int(np.argmin(np.abs(times - float(value))))
        for value in bounce_times
        if math.isfinite(float(value))
    })
    cuts = [0, *[index for index in bounce_indices if 0 < index < count - 1], count - 1]
    arc_fits: list[dict[str, Any]] = []
    arc_spans: dict[int, tuple[int, int]] = {}
    for arc_index, (start, end) in enumerate(zip(cuts, cuts[1:]), start=1):
        if end - start + 1 < 5:
            continue
        t_seg = times[start:end + 1]
        x_seg = xs[start:end + 1]
        y_seg = ys[start:end + 1]
        duration = float(t_seg[-1] - t_seg[0])
        if duration < max(0.08, 3.0 * dt):
            continue
        t_center = float(np.mean(t_seg))
        t_rel = t_seg - t_center
        try:
            y_coeff = np.polyfit(t_rel, y_seg, 2)
            x_coeff = np.polyfit(t_rel, x_seg, 1)
        except (np.linalg.LinAlgError, ValueError):
            continue
        if not (np.isfinite(y_coeff).all() and np.isfinite(x_coeff).all()):
            continue
        y_pred = np.polyval(y_coeff, t_rel)
        x_pred = np.polyval(x_coeff, t_rel)
        y_mean = float(np.mean(y_seg))
        x_mean = float(np.mean(x_seg))
        sst_y = float(np.sum((y_seg - y_mean) ** 2))
        sst_x = float(np.sum((x_seg - x_mean) ** 2))
        r2_y = 1.0 - float(np.sum((y_seg - y_pred) ** 2)) / sst_y if sst_y > 1e-12 else 1.0
        r2_x = 1.0 - float(np.sum((x_seg - x_pred) ** 2)) / sst_x if sst_x > 1e-12 else 1.0
        # y(t) = c2*t^2 + c1*t + c0 in local time; dy/dt = 2*c2*t + c1.
        a_y_raw = 2.0 * float(y_coeff[0])
        v_y_center_raw = float(y_coeff[1])
        v_x_raw = float(x_coeff[0])
        a_y_display = a_y_raw * length_scale
        v_x_display = v_x_raw * length_scale
        dense_count = int(max(12, min(48, len(t_seg))))
        dense_t = np.linspace(float(t_seg[0]), float(t_seg[-1]), dense_count)
        dense_rel = dense_t - t_center
        y_dense = np.polyval(y_coeff, dense_rel)
        vy_dense = 2.0 * y_coeff[0] * dense_rel + y_coeff[1]
        position_fit = [
            [round(float(t), 6), round(float(value * length_scale), 6)]
            for t, value in zip(dense_t, y_dense)
        ]
        velocity_fit = [
            [round(float(t), 6), round(float(value * length_scale), 6)]
            for t, value in zip(dense_t, vy_dense)
        ]
        residuals = (y_seg - y_pred) * length_scale
        residual_points = [
            [round(float(t), 6), round(float(value), 6)]
            for t, value in zip(t_seg, residuals)
        ]
        terminal_bounce_time = None
        if arc_index <= len(bounce_indices) and end == bounce_indices[arc_index - 1]:
            terminal_bounce_time = round(float(times[end]), 6)
        arc_spans[arc_index] = (start, end)
        arc_fits.append({
            "arc_index": arc_index,
            "start_time_s": round(float(t_seg[0]), 6),
            "end_time_s": round(float(t_seg[-1]), 6),
            "duration_s": round(duration, 6),
            "point_count": int(len(t_seg)),
            "terminal_bounce_time_s": terminal_bounce_time,
            "acceleration_y": round(a_y_display, 6),
            "gravity_magnitude": round(abs(a_y_display), 6),
            "acceleration_unit": acceleration_unit,
            "velocity_y_at_center": round(v_y_center_raw * length_scale, 6),
            "velocity_x_mean": round(v_x_display, 6),
            "speed_unit": speed_unit,
            "r_squared_y": round(float(r2_y), 6),
            "r_squared_x": round(float(r2_x), 6),
            "residual_rms": round(float(np.sqrt(np.mean(residuals ** 2))), 6),
            "residual_points": residual_points,
            "position_fit_points": position_fit,
            "velocity_fit_points": velocity_fit,
            "length_unit": length_unit,
        })

    # Robust gravity summary: R²-weighted median over credible free-flight
    # arcs. Low-R² arcs (e.g. a late settled tail containing several small
    # unresolved bounces) are excluded from the gravitational constant estimate
    # but remain in arc_fits for inspection.
    credible = [
        arc for arc in arc_fits
        if arc["duration_s"] >= 0.12
        and arc["r_squared_y"] >= 0.85
        and arc["gravity_magnitude"] > 0
    ]
    credible_indices = {arc["arc_index"] for arc in credible}
    # Consensus guard: a "bounce-free" tail (e.g. a ball rolling along the
    # floor) can fit a long, high-R² parabola with near-zero acceleration.
    # Drop arcs that disagree wildly with the median credible arc.
    if len(credible) >= 3:
        consensus = list(credible)
        for _ in range(3):
            median_g = float(np.median([arc["gravity_magnitude"] for arc in consensus]))
            if median_g <= 0:
                break
            kept = [
                arc for arc in consensus
                if 0.25 * median_g <= arc["gravity_magnitude"] <= 4.0 * median_g
            ]
            if len(kept) == len(consensus) or not kept:
                break
            consensus = kept
        credible = consensus
        credible_indices = {arc["arc_index"] for arc in credible}
    gravity_fit: dict[str, Any] | None = None
    # Preferred estimator: fit all credible free-flight arcs jointly with one
    # shared vertical acceleration (each arc keeps its own y0 and vy0). This is
    # the physically correct model for a single gravitational field and is far
    # more stable than averaging noisy per-arc quadratics over short arcs.
    pooled: dict[str, Any] | None = None
    if len(credible) >= 2:
        arc_slices: list[tuple[dict[str, Any], np.ndarray, np.ndarray]] = []
        for arc in credible:
            span = arc_spans.get(int(arc["arc_index"]))
            if span is None:
                continue
            start, end = span
            t_seg = times[start:end + 1]
            y_seg = ys[start:end + 1]
            if len(t_seg) < 3:
                continue
            tau = t_seg - float(np.mean(t_seg))
            arc_slices.append((arc, tau, y_seg))
        n_arc = len(arc_slices)
        total_points = sum(len(tau) for _arc, tau, _y in arc_slices)
        if n_arc >= 2 and total_points >= 2 * n_arc + 3:
            design = np.zeros((total_points, 2 * n_arc + 1), dtype=np.float64)
            target = np.empty(total_points, dtype=np.float64)
            row = 0
            for k, (_arc, tau, y_seg) in enumerate(arc_slices):
                seg_count = len(tau)
                design[row:row + seg_count, k] = 1.0
                design[row:row + seg_count, n_arc + k] = tau
                design[row:row + seg_count, -1] = 0.5 * tau * tau
                target[row:row + seg_count] = y_seg
                row += seg_count
            try:
                coefficients, *_ = np.linalg.lstsq(design, target, rcond=None)
            except np.linalg.LinAlgError:
                coefficients = None
            if coefficients is not None and np.isfinite(coefficients).all():
                g_raw = float(coefficients[-1])
                if g_raw > 0.0:
                    predicted = design @ coefficients
                    r2_per_arc: list[float] = []
                    row = 0
                    for _arc, tau, y_seg in arc_slices:
                        seg_count = len(tau)
                        fitted = predicted[row:row + seg_count]
                        sst = float(np.sum((y_seg - float(np.mean(y_seg))) ** 2))
                        r2_per_arc.append(
                            1.0 - float(np.sum((y_seg - fitted) ** 2)) / sst if sst > 1e-12 else 1.0
                        )
                        row += seg_count
                    residual_rms = float(np.sqrt(np.mean((target - predicted) ** 2))) * length_scale
                    pooled = {
                        "value": round(g_raw * length_scale, 6),
                        "unit": acceleration_unit,
                        "arc_count": n_arc,
                        "arc_values": [round(float(arc["gravity_magnitude"]), 6) for arc, _t, _y in arc_slices],
                        "r_squared_median": round(float(np.median(r2_per_arc)), 6),
                        "r_squared_per_arc": [round(float(value), 6) for value in r2_per_arc],
                        "residual_rms": round(residual_rms, 6),
                        "method": "pooled_shared_acceleration_ballistic_fit",
                        "direction_note": "image y increases downward; acceleration_y is positive downward and magnitude is reported",
                        "algorithm_version": KINEMATICS_ALGORITHM_VERSION,
                    }
    if pooled is not None:
        gravity_fit = pooled
    elif credible:
        values = np.asarray([arc["gravity_magnitude"] for arc in credible], dtype=np.float64)
        weights = np.asarray(
            [
                max(0.01, arc["duration_s"] * max(0.01, arc["r_squared_y"]) ** 4)
                for arc in credible
            ],
            dtype=np.float64,
        )
        order = np.argsort(values)
        sorted_values = values[order]
        sorted_weights = weights[order]
        cumulative = np.cumsum(sorted_weights)
        median_index = int(np.searchsorted(cumulative, 0.5 * cumulative[-1]))
        median_index = max(0, min(len(sorted_values) - 1, median_index))
        gravity_value = float(sorted_values[median_index])
        gravity_fit = {
            "value": round(gravity_value, 6),
            "unit": acceleration_unit,
            "arc_count": len(credible),
            "r_squared_median": round(float(np.median([arc["r_squared_y"] for arc in credible])), 6),
            "arc_values": [round(float(arc["gravity_magnitude"]), 6) for arc in credible],
            "direction_note": "image y increases downward; acceleration_y is positive downward and magnitude is reported",
            "method": "per_arc_ballistic_quadratic_fit_r2_weighted_median",
            "algorithm_version": KINEMATICS_ALGORITHM_VERSION,
        }

    # Fit-based restitution between consecutive credible arcs that meet at a
    # bounce (using the fitted vertical velocity at the impact endpoints).
    for arc in arc_fits:
        arc["fit_credible"] = arc["arc_index"] in credible_indices
    restitution_values: list[float] = []
    for previous, following in zip(arc_fits, arc_fits[1:]):
        if previous["arc_index"] not in credible_indices or following["arc_index"] not in credible_indices:
            continue
        bounce_time = previous.get("terminal_bounce_time_s")
        if bounce_time is None or abs(float(following["start_time_s"]) - float(previous["end_time_s"])) > 1e-3:
            continue
        pre_points = previous.get("velocity_fit_points") or []
        post_points = following.get("velocity_fit_points") or []
        if not pre_points or not post_points:
            continue
        pre_v = float(pre_points[-1][1])
        post_v = float(post_points[0][1])
        if abs(pre_v) > 1e-9:
            restitution_values.append(abs(post_v) / abs(pre_v))
    restitution_fit = None
    if restitution_values:
        restitution_fit = {
            "value": round(float(np.median(restitution_values)), 6),
            "count": len(restitution_values),
            "values": [round(float(value), 6) for value in restitution_values],
            "method": "fitted_pre_post_impact_vertical_speed_ratio",
        }
    return {
        "arc_fits": arc_fits,
        "gravity_fit": gravity_fit,
        "restitution_fit": restitution_fit,
        "bounce_times_s": sorted(round(float(value), 6) for value in bounce_times),
    }


__all__ = [
    "KINEMATICS_ALGORITHM_VERSION",
    "clean_track_outliers",
    "compute_arc_fits",
    "detect_bounces",
    "merge_bounce_times",
    "smooth_kinematics",
]
