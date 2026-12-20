"""Video Lab: turn one user-selected object into domain-specific science.

The user uploads a video, draws one box around a ball / leaf / coloured
region, and chooses a question:

* ``motion``  - mechanics: velocity, acceleration, momentum, bounces, gravity;
* ``growth``  - biology: segmented area over time, growth rate, doubling time;
* ``color``   - chemistry-adjacent colour kinetics: RGB/HSV/Lab change.

This module composes the existing region tracker, the evidence-linked Rust /
Python mechanics kernel, and the domain modules. It does not invent physical
units: without calibration, lengths stay in pixels and that is stated in every
unit and limitation.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

import numpy as np

from lenslab_domains import DomainError, analyze_domain
from lenslab_domains.statistics import StatisticsError, ols_linear
from lenslab_video.region_tracker import RegionTrackResult, VALID_MODES, track_selected_region

from .pipeline import _analyze_track, _validate_calibration

COLORS = [
    "#38bdf8",
    "#34d399",
    "#fbbf24",
    "#fb7185",
    "#a78bfa",
    "#22d3ee",
]


def _finite(value: Any) -> Any:
    """Convert numpy/float values to JSON-safe Python numbers."""
    if isinstance(value, (np.floating, float)):
        number = float(value)
        return number if math.isfinite(number) else None
    if isinstance(value, (np.integer, int)) and not isinstance(value, bool):
        return int(value)
    if isinstance(value, dict):
        return {str(key): _finite(item) for key, item in value.items()}
    if isinstance(value, (list, tuple)):
        return [_finite(item) for item in value]
    return value


def _derivative_series(times: np.ndarray, values: np.ndarray, half_window: int = 2) -> np.ndarray:
    """First derivative of ``values`` versus ``times`` using local quadratic fits."""
    count = len(times)
    result = np.zeros(count, dtype=np.float64)
    if count < 2:
        return result
    for index in range(count):
        low = max(0, index - half_window)
        high = min(count, index + half_window + 1)
        if high - low < 3:
            left = max(0, index - 1)
            right = min(count - 1, index + 1)
            dt = float(times[right] - times[left])
            result[index] = float(values[right] - values[left]) / dt if dt > 0 else 0.0
            continue
        dt = times[low:high] - times[index]
        if np.ptp(dt) <= 0.0:
            continue
        design = np.column_stack([np.ones_like(dt), dt, dt * dt])
        try:
            coefficients, *_ = np.linalg.lstsq(design, values[low:high], rcond=None)
        except np.linalg.LinAlgError:
            continue
        if np.isfinite(coefficients).all():
            result[index] = float(coefficients[1])
    return result


def _second_derivative_series(times: np.ndarray, values: np.ndarray, half_window: int = 2) -> np.ndarray:
    """Second derivative using the same local quadratic fit."""
    count = len(times)
    result = np.zeros(count, dtype=np.float64)
    if count < 3:
        return result
    for index in range(count):
        low = max(0, index - half_window)
        high = min(count, index + half_window + 1)
        if high - low < 3:
            continue
        dt = times[low:high] - times[index]
        if np.ptp(dt) <= 0.0:
            continue
        design = np.column_stack([np.ones_like(dt), dt, dt * dt])
        try:
            coefficients, *_ = np.linalg.lstsq(design, values[low:high], rcond=None)
        except np.linalg.LinAlgError:
            continue
        if np.isfinite(coefficients).all():
            result[index] = float(2.0 * coefficients[2])
    return result


def _series(series_id: str, label: str, unit: str, times: np.ndarray, values: np.ndarray) -> dict[str, Any]:
    points = [
        [round(float(time_value), 6), round(float(value), 6)]
        for time_value, value in zip(times, values)
        if math.isfinite(float(value))
    ]
    return {
        "id": series_id,
        "label": label,
        "unit": unit,
        "points": points,
    }


def _measurement(
    measurement_id: str,
    label: str,
    value: Any,
    unit: str,
    *,
    uncertainty: float | None = None,
    note: str | None = None,
    status: str = "estimated",
    method: str = "video_lab",
    limitations: list[str] | None = None,
) -> dict[str, Any]:
    return {
        "id": measurement_id,
        "label": label,
        "value": None if value is None or (isinstance(value, float) and not math.isfinite(value)) else value,
        "unit": unit,
        "uncertainty": uncertainty if uncertainty is not None and math.isfinite(uncertainty) else None,
        "note": note,
        "status": status,
        "method": method,
        "limitations": limitations or [],
    }


def _chart(chart_id: str, label: str, y_unit: str, series_ids: list[str], *, markers: list[float] | None = None) -> dict[str, Any]:
    chart: dict[str, Any] = {
        "id": chart_id,
        "label": label,
        "x_label": "time (s)",
        "y_label": y_unit,
        "series_ids": series_ids,
    }
    if markers:
        chart["markers"] = [round(float(value), 4) for value in markers if math.isfinite(float(value))]
    return chart


def _trim_points(samples: list[Any]) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    times = np.asarray([sample.timestamp_s for sample in samples], dtype=np.float64)
    xs = np.asarray([sample.x_px for sample in samples], dtype=np.float64)
    ys = np.asarray([sample.y_px for sample in samples], dtype=np.float64)
    return times, xs, ys


def _mean_measurements(measurements: list[dict[str, Any]]) -> list[dict[str, Any]]:
    "Drop measurements that could not be identified while preserving the rest."
    return [item for item in measurements if item.get("value") is not None]


def analyze_video_lab(
    video_path: str | Path,
    bbox: tuple[int, int, int, int],
    *,
    mode: str = "motion",
    analysis_id: str | None = None,
    video_id: str | None = None,
    calibration: dict[str, float] | None = None,
    mass_kg: float | None = None,
    use_rust: bool = True,
) -> dict[str, Any]:
    """Track a selected region and compute mode-specific science.

    Parameters are intentionally small: ``bbox`` is ``[x, y, width, height]``
    in video pixels, ``mass_kg`` enables momentum, and ``calibration`` is the
    existing LensLab ``{reference_px, reference_m, origin_x, origin_y}`` map.
    """
    if mode not in VALID_MODES:
        raise ValueError(f"mode must be one of {', '.join(VALID_MODES)}")
    calibration = _validate_calibration(calibration)
    if mass_kg is None:
        mass = 1.0
        mass_assumed = True
    else:
        mass = float(mass_kg)
        if not math.isfinite(mass) or mass <= 0.0:
            raise ValueError("mass_kg must be a positive finite number")
        mass_assumed = False
    path = Path(video_path)
    analysis_id = analysis_id or f"lab-{path.stem}"
    track = track_selected_region(path, tuple(int(v) for v in bbox), mode=mode)
    samples = list(track.samples)
    times, xs, ys = _trim_points(samples)
    if len(times) < 2:
        raise ValueError("at least two tracked frames are required")
    duration = float(times[-1] - times[0])
    meters_per_pixel = (
        float(calibration["reference_m"]) / float(calibration["reference_px"])
        if calibration is not None else None
    )
    length_scale = meters_per_pixel if meters_per_pixel is not None else 1.0
    length_unit = "m" if meters_per_pixel is not None else "px"
    speed_unit = "m/s" if meters_per_pixel is not None else "px/s"
    acceleration_unit = "m/s²" if meters_per_pixel is not None else "px/s²"
    area_scale = length_scale ** 2
    area_unit = "m²" if meters_per_pixel is not None else "px²"
    areas = np.asarray([sample.area_px for sample in samples], dtype=np.float64) * area_scale
    widths = np.asarray([sample.width_px for sample in samples], dtype=np.float64) * length_scale
    heights = np.asarray([sample.height_px for sample in samples], dtype=np.float64) * length_scale
    mean_rgb = np.asarray([sample.mean_rgb for sample in samples], dtype=np.float64)
    mean_hsv = np.asarray([sample.mean_hsv for sample in samples], dtype=np.float64)
    mean_lab = np.asarray([sample.mean_lab for sample in samples], dtype=np.float64)
    warnings = list(track.warnings)
    limitations: list[str] = []
    series: list[dict[str, Any]] = []
    charts: list[dict[str, Any]] = []
    measurements: list[dict[str, Any]] = []
    domain_results: dict[str, Any] = {}
    events: list[dict[str, Any]] = []
    extra: dict[str, Any] = {}

    def base_series() -> None:
        series.extend([
            _series("position_x", "X position", length_unit, times, xs * length_scale),
            _series("position_y", "Y position", length_unit, times, ys * length_scale),
            _series("width", "Object width", length_unit, times, widths),
            _series("height", "Object height", length_unit, times, heights),
        ])

    if mode == "motion":
        vx = _derivative_series(times, xs)
        vy = _derivative_series(times, ys)
        ax = _second_derivative_series(times, xs)
        ay = _second_derivative_series(times, ys)
        speed = np.hypot(vx, vy)
        acceleration = np.hypot(ax, ay)
        # Local quadratic derivatives can amplify a single noisy frame; keep
        # the chart but also summarise robustly (peak and median).
        speed_display = speed * length_scale
        acceleration_display = acceleration * length_scale
        momentum = mass * speed_display
        base_series()
        series.extend([
            _series("speed", "Speed", speed_unit, times, speed_display),
            _series("velocity_x", "Horizontal velocity", speed_unit, times, vx * length_scale),
            _series("velocity_y", "Vertical velocity", speed_unit, times, vy * length_scale),
            _series("acceleration", "Acceleration magnitude", acceleration_unit, times, acceleration_display),
            _series("acceleration_x", "Horizontal acceleration", acceleration_unit, times, ax * length_scale),
            _series("acceleration_y", "Vertical acceleration", acceleration_unit, times, ay * length_scale),
            _series("momentum", "Momentum magnitude", f"kg·{speed_unit}", times, momentum),
        ])
        # Run the existing mechanics kernel for bounce hypotheses, gravity,
        # restitution and an evidence-linked envelope.
        tracking_result = track.to_tracking_result()
        envelope, arcs, derived = _analyze_track(
            tracking_result,
            source_id=path.name,
            analysis_id=analysis_id,
            calibration=calibration,
            segment_arcs=True,
            use_rust=use_rust,
        )
        extra["mechanics_envelope"] = envelope
        bounce_times = list(derived.get("bounce_times_s") or [])
        for bounce_index, bounce_time in enumerate(bounce_times):
            events.append({
                "id": f"bounce-{bounce_index + 1}",
                "type": "bounce",
                "time_s": float(bounce_time),
                "status": "estimated",
            })
        peak_speed = float(np.max(speed_display)) if speed_display.size else None
        peak_acceleration = float(np.max(acceleration_display)) if acceleration_display.size else None
        peak_momentum = float(np.max(momentum)) if momentum.size else None
        median_speed = float(np.median(speed_display)) if speed_display.size else None
        measurements.extend([
            _measurement(
                "peak-speed", "Peak speed", peak_speed, speed_unit,
                note="local quadratic derivative of the tracked centre (±2 frames)" if median_speed is None else "smoothed centre velocity",
                method="local_quadratic_derivative_of_tracked_centre",
                limitations=["depends on tracker accuracy and frame rate", "peak values are sensitive to single-frame jumps"],
            ),
            _measurement(
                "peak-acceleration", "Peak acceleration", peak_acceleration, acceleration_unit,
                method="second_local_quadratic_derivative_of_tracked_centre",
                limitations=["impact/bounce frames can dominate the peak", "pixel-space unless calibrated"],
            ),
            _measurement(
                "peak-momentum", "Peak momentum", peak_momentum, f"kg·{speed_unit}",
                note=f"mass = {mass:g} kg" + (" (assumed; set mass to change)" if mass_assumed else ""),
                method="mass_times_local_quadratic_speed",
                limitations=["momentum assumes the object mass is constant and known", "directions are kept in the velocity series"],
            ),
        ])
        confirmed = int(derived.get("confirmed_bounce_count") or 0)
        provisional = int(derived.get("provisional_bounce_count") or 0)
        gravity_px = derived.get("gravity_px_s2_median")
        if gravity_px is not None:
            gravity_value = float(gravity_px) * (meters_per_pixel if meters_per_pixel is not None else 1.0)
            measurements.append(_measurement(
                "gravity", "Gravity (fit)", gravity_value, acceleration_unit,
                note="median per-arc ballistic acceleration",
                method="per_arc_ballistic_quadratic_fit",
                limitations=["requires visible free-flight arcs", "not a calibrated physical constant unless scale is entered"],
            ))
        if confirmed + provisional > 0:
            measurements.append(_measurement(
                "bounce-count", "Bounces", confirmed + provisional, "events",
                note=f"{confirmed} confirmed · {provisional} provisional",
                method="kernel_arc_bounce_detection",
                limitations=["bounce events are statistical event hypotheses, not ground truth"],
            ))
        restitution = derived.get("coefficient_of_restitution_median")
        if restitution is not None:
            measurements.append(_measurement(
                "restitution", "Restitution", float(restitution), "ratio",
                note="post-impact / pre-impact vertical speed",
                method="local_pre_post_impact_vertical_speed_ratio",
                limitations=["derived from bounces in the clip; noisy with few bounces"],
            ))
        measurements.append(_measurement(
            "median-speed", "Median speed", median_speed, speed_unit,
            method="local_quadratic_derivative_of_tracked_centre",
            limitations=["descriptive summary over the observed clip"],
        ))
        charts.extend([
            _chart("speed", "Speed", speed_unit, ["speed"], markers=bounce_times),
            _chart("acceleration", "Acceleration", acceleration_unit, ["acceleration"], markers=bounce_times),
            _chart("momentum", "Momentum", f"kg·{speed_unit}", ["momentum"]),
            _chart("velocity", "Velocity components", speed_unit, ["velocity_x", "velocity_y"]),
            _chart("position", "Position", length_unit, ["position_x", "position_y"]),
        ])
        limitations.extend([
            "the object is followed in image pixels; without a scale calibration, speed and acceleration are pixel-space quantities",
            "mass defaults to 1 kg unless supplied, so momentum units carry that assumption",
            "bounce classification uses the single-candidate kernel per arc; apexes can be mistaken for impacts on periodic footage",
        ])
    elif mode == "growth":
        base_series()
        series.extend([
            _series("area", "Object area", area_unit, times, areas),
            _series("red", "Mean red", "0–255", times, mean_rgb[:, 0]),
            _series("green", "Mean green", "0–255", times, mean_rgb[:, 1]),
            _series("blue", "Mean blue", "0–255", times, mean_rgb[:, 2]),
        ])
        area_first = float(areas[0])
        area_last = float(areas[-1])
        area_change = area_last - area_first
        area_change_pct = 100.0 * area_change / area_first if area_first > 0 else None
        measurements.append(_measurement(
            "area-change", "Area change", area_change_pct, "%",
            note=f"{area_first:.0f} → {area_last:.0f} {area_unit}",
            method="colour_foreground_segmentation_area",
            limitations=["area comes from colour segmentation against the selected surround", "lighting or shadow changes can bias area"],
        ))
        measurements.append(_measurement(
            "area-start", "Start area", area_first, area_unit,
            method="colour_foreground_segmentation_area",
            limitations=["segmentation assumes the selected object differs from its surround"],
        ))
        measurements.append(_measurement(
            "area-end", "End area", area_last, area_unit,
            method="colour_foreground_segmentation_area",
            limitations=["segmentation assumes the selected object differs from its surround"],
        ))
        # Exponential growth via the shared biology domain.
        try:
            growth_result = analyze_domain(
                "biology", "growth",
                input_spec={"type": "series", "x": times.tolist(), "y": areas.tolist()},
                parameters={"x_label": "time_s", "y_label": area_unit, "confidence_level": 0.95},
                analysis_id=f"{analysis_id}-growth",
            )
            domain_results["biology_growth"] = growth_result
            growth_measured = {item["id"]: item for item in growth_result.get("measurements", [])}
            growth_rate = growth_measured.get("growth-rate", {})
            doubling = growth_measured.get("doubling-time", {})
            r_squared = growth_measured.get("growth-log-fit-r-squared", {})
            if growth_rate.get("value") is not None:
                growth_value = float(growth_rate["value"][0])
                growth_uncertainty = growth_rate.get("uncertainty")
                measurements.append(_measurement(
                    "growth-rate", "Specific growth rate", growth_value, "1/s",
                    uncertainty=float(growth_uncertainty[0]) if growth_uncertainty else None,
                    method="ordinary_least_squares_log_linear_growth_rate",
                    limitations=["assumes exponential phase and area proportional to biomass", "a single exponential ignores lag and saturation"],
                ))
            if doubling.get("value") is not None:
                doubling_uncertainty = doubling.get("uncertainty")
                measurements.append(_measurement(
                    "doubling-time", "Doubling time", float(doubling["value"][0]), "s",
                    uncertainty=float(doubling_uncertainty[0]) if doubling_uncertainty else None,
                    method="ln2_over_log_linear_growth_rate",
                    limitations=["inherits exponential growth assumptions"],
                ))
            if r_squared.get("value") is not None:
                measurements.append(_measurement(
                    "growth-r2", "Log-linear fit R²", float(r_squared["value"][0]), "ratio",
                    note="descriptive goodness of fit",
                    method="ordinary_least_squares_log_linear_growth_rate",
                ))
            warnings.extend(str(item) for item in growth_result.get("warnings", []))
        except DomainError as error:
            warnings.append(f"biology growth fit skipped: {error}")
        # Linear area rate is a useful non-exponential summary.
        try:
            linear = ols_linear(times.tolist(), areas.tolist(), confidence_level=0.95)
            rate = linear["slope"]
            rate_half_width = linear.get("slope_half_width")
            measurements.append(_measurement(
                "area-rate", "Area rate", float(rate), f"{area_unit}/s",
                uncertainty=float(rate_half_width) if rate_half_width is not None else None,
                method="ordinary_least_squares_linear_area_rate",
                limitations=["descriptive linear rate; does not imply constant growth"],
            ))
            measurements.append(_measurement(
                "area-r2", "Linear area fit R²", float(linear["r_squared"]), "ratio",
                method="ordinary_least_squares_linear_area_rate",
            ))
        except StatisticsError as error:
            warnings.append(f"linear area fit skipped: {error}")
        charts.extend([
            _chart("area", "Area", area_unit, ["area"]),
            _chart("size", "Bounding size", length_unit, ["width", "height"]),
            _chart("color", "Mean colour", "0–255", ["red", "green", "blue"]),
        ])
        limitations.extend([
            "growth rate refers to segmented pixel area, which is proportional to projected size only for a top-down or flat leaf",
            "colour segmentation assumes stable illumination and contrast between the object and its surround",
            "the exponential growth model is valid only during an exponential phase; inspect the R² and residuals",
        ])
    else:  # color
        base_series()
        lab_first = mean_lab[0] if len(mean_lab) else np.zeros(3)
        delta_e = np.sqrt(np.sum((mean_lab - lab_first) ** 2, axis=1))
        hue_lab = np.degrees(np.arctan2(mean_lab[:, 2] - 128.0, mean_lab[:, 1] - 128.0))
        chroma = np.hypot(mean_lab[:, 1] - 128.0, mean_lab[:, 2] - 128.0)
        brightness = mean_hsv[:, 2] if len(mean_hsv) else np.zeros(len(times))
        series.extend([
            _series("red", "Mean red", "0–255", times, mean_rgb[:, 0]),
            _series("green", "Mean green", "0–255", times, mean_rgb[:, 1]),
            _series("blue", "Mean blue", "0–255", times, mean_rgb[:, 2]),
            _series("hue", "Hue", "degrees", times, hue_lab),
            _series("brightness", "Brightness", "0–255", times, brightness),
            _series("delta_e", "Colour change ΔE", "CIE76", times, delta_e),
            _series("chroma", "Chroma", "Lab", times, chroma),
        ])
        delta_e_max = float(np.max(delta_e)) if delta_e.size else None
        delta_e_end = float(delta_e[-1]) if delta_e.size else None
        brightness_change = (
            100.0 * (float(brightness[-1]) - float(brightness[0])) / float(brightness[0])
            if len(brightness) and float(brightness[0]) > 0 else None
        )
        # Circular hue shift from first to last sample in Lab chromaticity.
        hue_shift = None
        if len(hue_lab) >= 2:
            raw = float(hue_lab[-1] - hue_lab[0])
            hue_shift = (raw + 180.0) % 360.0 - 180.0
        measurements.extend([
            _measurement(
                "delta-e-max", "Peak colour change", delta_e_max, "ΔE (CIE76)",
                note=f"end change {delta_e_end:.2f}" if delta_e_end is not None else None,
                method="lab_colour_distance_from_first_frame",
                limitations=["colour distance depends on camera white balance and lighting"],
            ),
            _measurement(
                "brightness-change", "Brightness change", brightness_change, "%",
                method="mean_hsv_value_first_to_last",
                limitations=["reflectance is not absorbance; illumination changes affect brightness"],
            ),
            _measurement(
                "hue-shift", "Hue shift", hue_shift, "degrees",
                method="lab_chroma_angle_first_to_last",
                limitations=["hue is unstable for low-chroma (grey/white) regions"],
            ),
        ])
        # Optional exponential fading of brightness via the physics module.
        if len(brightness) >= 4 and np.all(brightness > 0):
            try:
                decay_result = analyze_domain(
                    "physics", "decay",
                    input_spec={"type": "series", "x": times.tolist(), "y": brightness.tolist()},
                    parameters={"x_label": "time_s", "y_label": "brightness", "confidence_level": 0.95},
                    analysis_id=f"{analysis_id}-decay",
                )
                decay_measured = {item["id"]: item for item in decay_result.get("measurements", [])}
                r2_measurement = decay_measured.get("decay-log-fit-r-squared", {})
                r2 = float(r2_measurement["value"][0]) if r2_measurement.get("value") is not None else None
                half_life = decay_measured.get("decay-half-life", {})
                if r2 is not None and r2 >= 0.85 and half_life.get("value") is not None:
                    domain_results["physics_decay"] = decay_result
                    measurements.append(_measurement(
                        "brightness-half-life", "Brightness half-life", float(half_life["value"][0]), "s",
                        note=f"single-exponential fit R² {r2:.2f}",
                        method="ordinary_least_squares_log_linear_brightness_decay",
                        limitations=["a fading video signal is not automatically a first-order chemical reaction"],
                    ))
                elif r2 is not None:
                    domain_results["physics_decay"] = decay_result
                    warnings.append(f"brightness decay fit R² is low ({r2:.2f}); no half-life reported")
            except DomainError as error:
                warnings.append(f"brightness decay fit skipped: {error}")
        charts.extend([
            _chart("color", "Colour channels", "0–255", ["red", "green", "blue"]),
            _chart("delta-e", "Colour change ΔE", "ΔE (CIE76)", ["delta_e"]),
            _chart("brightness", "Brightness", "0–255", ["brightness"]),
            _chart("hue", "Hue", "degrees", ["hue"]),
        ])
        limitations.extend([
            "video colour is reflected RGB light, not a calibrated absorbance or emission spectrum",
            "chemical identification needs reference spectra, controls and instrument calibration; this measures colour kinetics only",
            "camera auto-exposure and white balance can masquerade as colour change",
        ])
    series_ids = {item["id"] for item in series}
    charts = [chart for chart in charts if any(sid in series_ids for sid in chart["series_ids"])]
    limitations.extend([
        "the selected object is followed by a transparent classical region tracker; occlusion, motion blur and lighting changes reduce accuracy",
        "no tracker or single-camera measurement is ground truth; uncertainty is not propagated into the pixel-space quantities",
    ])
    path_payload = [
        [round(float(sample.timestamp_s), 6), round(float(sample.x_px), 4), round(float(sample.y_px), 4)]
        for sample in samples
    ]
    boxes_payload = [
        [
            round(float(sample.timestamp_s), 6),
            round(float(sample.x_px), 4),
            round(float(sample.y_px), 4),
            round(float(sample.width_px), 4),
            round(float(sample.height_px), 4),
        ]
        for sample in samples
    ]
    result = {
        "schema_version": 1,
        "result_kind": "video_lab",
        "analysis_id": analysis_id,
        "video_id": video_id,
        "mode": mode,
        "source": {
            "filename": path.name,
            "width": track.width,
            "height": track.height,
            "fps": track.fps,
            "frame_count": track.frame_count,
            "duration_s": duration,
        },
        "selection": {"bbox": [int(value) for value in bbox]},
        "tracking": {
            "provider": track.provider,
            "status": track.failure_status,
            "time_basis": track.time_basis,
            "frame_count": track.frame_count,
            "tracked_frame_count": len(samples),
            "coverage": track.coverage,
            "warnings": warnings,
            "sources": sorted({sample.source for sample in samples}),
        },
        "series": series,
        "charts": charts,
        "measurements": _mean_measurements(measurements),
        "events": events,
        "path": path_payload,
        "boxes": boxes_payload,
        "domain_results": domain_results,
        "warnings": warnings,
        "limitations": limitations,
        "provenance": {
            "module": "lenslab_pipeline.video_lab",
            "tracker": "lenslab_video.region_tracker",
            "mode": mode,
            "mass_kg": mass,
            "mass_assumed": mass_assumed,
            "calibration": calibration,
            "length_unit": length_unit,
        },
    }
    return _finite(result)


__all__ = ["analyze_video_lab"]
