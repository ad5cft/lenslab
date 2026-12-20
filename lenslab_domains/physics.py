"""Physics domain: exponential decay and oscillatory motion analysis."""

from __future__ import annotations

import math
from typing import Any

from lenslab_api.kernel import KernelError, _t_critical_two_sided

from .base import (
    DomainError,
    build_domain_result,
    make_measurement,
    not_quantified,
    quantified,
    resolve_xy,
)
from .statistics import StatisticsError, ols_linear

TIME_ALIASES = ["time_s", "time_ms", "time_min", "time_h", "time", "t", "x"]
VALUE_ALIASES = ["value", "signal", "counts", "activity", "displacement", "angle", "voltage", "y"]


def _student_t(alpha: float, dof: float) -> float:
    try:
        return _t_critical_two_sided(alpha, dof)
    except KernelError as error:  # pragma: no cover - defensive
        raise DomainError(str(error)) from error


def analyze_decay(
    input_spec: Any,
    *,
    analysis_id: str,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    parameters = parameters or {}
    xs, ys, x_label, y_label = resolve_xy(
        input_spec, parameters, x_aliases=TIME_ALIASES, y_aliases=VALUE_ALIASES
    )
    if len(xs) < 4:
        raise DomainError("decay analysis requires at least four observations")
    confidence_level = float(parameters.get("confidence_level", 0.95))
    order = sorted(range(len(xs)), key=lambda index: xs[index])
    xs = [xs[index] for index in order]
    ys = [ys[index] for index in order]
    used_indices = [index for index, value in enumerate(ys) if value > 0.0]
    warnings: list[str] = []
    if len(used_indices) < len(ys):
        warnings.append(f"ignored {len(ys) - len(used_indices)} non-positive observation(s) in log-space fit")
    if len(used_indices) < 4:
        raise DomainError("decay analysis requires at least four positive observations")
    fit_x = [xs[index] for index in used_indices]
    if len(set(fit_x)) < 2:
        raise DomainError("decay analysis requires at least two distinct time points")
    fit_y = [math.log(ys[index]) for index in used_indices]
    try:
        fit = ols_linear(fit_x, fit_y, confidence_level=confidence_level)
    except StatisticsError as error:
        raise DomainError(str(error)) from error
    slope = fit["slope"]
    slope_width = fit["slope_half_width"]
    evidence_ids = [f"obs-{index}" for index in used_indices]
    assumptions = [
        "signal follows a single exponential decay with constant background included in the model",
        "log-space residuals are independent, zero-mean, and equal-variance",
        "time origin and time units follow the supplied column",
    ]
    measurements: list[dict[str, Any]] = []
    if slope < 0.0:
        decay_rate = -slope
        rate_width = slope_width
        rate_status = (
            quantified("ordinary_least_squares_log_linear_decay_rate", confidence_level, assumptions)
            if rate_width is not None else
            not_quantified("fewer than three positive observations prevents interval estimation")
        )
        measurements.append(make_measurement(
            "decay-rate",
            "physics.exponential_decay_rate",
            [float(decay_rate)],
            uncertainty=[float(rate_width)] if rate_width is not None else None,
            uncertainty_status=rate_status,
            unit=f"1/{x_label}",
            method="ordinary_least_squares_on_log_signal",
            evidence_ids=evidence_ids,
            limitations=[
                "decay rate assumes a single exponential component",
                "background offset must be subtracted before log transformation",
                "log-space assumptions convert multiplicative noise to additive residuals",
            ],
        ))
        half_life = math.log(2.0) / decay_rate
        half_life_width = (
            math.log(2.0) / (decay_rate * decay_rate) * rate_width
            if rate_width is not None else None
        )
        measurements.append(make_measurement(
            "decay-half-life",
            "physics.half_life",
            [float(half_life)],
            uncertainty=[float(half_life_width)] if half_life_width is not None else None,
            uncertainty_status=(
                quantified(
                    "delta_method_from_log_linear_decay_rate",
                    confidence_level,
                    assumptions + ["half_life = ln(2) / decay_rate"],
                )
                if half_life_width is not None else
                not_quantified("decay-rate interval is unavailable")
            ),
            unit=x_label,
            method="delta_method_from_log_linear_decay_rate",
            evidence_ids=evidence_ids,
            limitations=[
                "half-life inherits single-exponential model assumptions",
                "interval covers model scatter only",
            ],
        ))
    else:
        warnings.append("no positive exponential decay was detected (fitted log slope >= 0)")
        measurements.append(make_measurement(
            "decay-rate",
            "physics.exponential_decay_rate",
            None,
            uncertainty_status=not_quantified("log-linear slope is non-negative; exponential decay is not identified"),
            unit=f"1/{x_label}",
            method="ordinary_least_squares_on_log_signal",
            evidence_ids=evidence_ids,
            limitations=["failure to identify decay does not prove a non-decaying process"],
        ))
        measurements.append(make_measurement(
            "decay-half-life",
            "physics.half_life",
            None,
            uncertainty_status=not_quantified("positive decay rate is required for half-life"),
            unit=x_label,
            method="ln2_over_decay_rate",
            evidence_ids=evidence_ids,
            limitations=["half-life is undefined without resolved exponential decay"],
        ))
    measurements.append(make_measurement(
        "decay-log-fit-r-squared",
        "physics.log_linear_r_squared",
        [float(fit["r_squared"])],
        uncertainty_status=not_quantified("R² is descriptive and has no confidence interval here"),
        unit="dimensionless",
        method="ordinary_least_squares_on_log_signal",
        evidence_ids=evidence_ids,
        limitations=["high R² does not prove a single exponential mechanism"],
    ))
    if fit["r_squared"] < 0.9:
        warnings.append(f"log-linear decay fit R² is low ({fit['r_squared']:.3f}); single-exponential model may be misspecified")
    return build_domain_result(
        analysis_id=analysis_id,
        domain="physics",
        operation="decay",
        x=xs,
        y=ys,
        x_label=x_label,
        y_label=y_label,
        parameters=parameters,
        measurements=measurements,
        models=[{
            "model": "exponential_decay",
            "equation": f"{y_label} = A * exp(-decay_rate * {x_label})",
            "decay_rate": -slope if slope < 0.0 else None,
            "log_fit_slope": slope,
            "amplitude": math.exp(fit["intercept"]),
            "r_squared": fit["r_squared"],
            "residual_rms_log": fit["residual_rms"],
            "observation_count": fit["observation_count"],
            "used_observation_indices": used_indices,
            "confidence_level": confidence_level,
        }],
        events=[],
        warnings=warnings,
        limitations=[
            "only a single exponential decay without offset is modeled",
            "zero/negative readings are excluded from log-space estimation",
            "correlated measurement errors are not modeled",
        ],
        provenance={"fit": "ordinary_least_squares_on_log_signal"},
    )


def _moving_average(values: list[float], window: int) -> list[float]:
    if window <= 1:
        return list(values)
    half = window // 2
    result: list[float] = []
    for index in range(len(values)):
        low = max(0, index - half)
        high = min(len(values), index + half + 1)
        result.append(sum(values[low:high]) / (high - low))
    return result


def analyze_oscillation(
    input_spec: Any,
    *,
    analysis_id: str,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    parameters = parameters or {}
    xs, ys, x_label, y_label = resolve_xy(
        input_spec, parameters, x_aliases=TIME_ALIASES, y_aliases=VALUE_ALIASES
    )
    if len(xs) < 6:
        raise DomainError("oscillation analysis requires at least six observations")
    confidence_level = float(parameters.get("confidence_level", 0.95))
    order = sorted(range(len(xs)), key=lambda index: xs[index])
    xs = [xs[index] for index in order]
    ys = [ys[index] for index in order]
    if any(second <= first for first, second in zip(xs, xs[1:])):
        raise DomainError("oscillation time values must be strictly increasing after sorting (duplicates not allowed)")
    smooth_window = int(parameters.get("smooth_window", 1))
    if smooth_window < 1:
        raise DomainError("smooth_window must be a positive integer")
    smoothed = _moving_average(ys, smooth_window)
    mean_value = sum(smoothed) / len(smoothed)
    centered = [value - mean_value for value in smoothed]
    max_positive = max(centered)
    if max_positive <= 0.0:
        raise DomainError("oscillation analysis requires a positive-varying signal around its mean")
    min_peak_fraction = float(parameters.get("min_peak_fraction", 0.2))
    if not 0.0 <= min_peak_fraction <= 1.0:
        raise DomainError("min_peak_fraction must be within [0, 1]")
    threshold = min_peak_fraction * max_positive
    peak_indices: list[int] = []
    for index in range(1, len(centered) - 1):
        if centered[index] > centered[index - 1] and centered[index] >= centered[index + 1] and centered[index] >= threshold:
            peak_indices.append(index)
    peak_times = [xs[index] for index in peak_indices]
    peak_values = [centered[index] for index in peak_indices]
    intervals = [later - earlier for earlier, later in zip(peak_times, peak_times[1:])]
    observation_ids = [f"obs-{index}" for index in range(len(xs))]
    measurements: list[dict[str, Any]] = []
    models: list[dict[str, Any]] = []
    events: list[dict[str, Any]] = []
    warnings: list[str] = []
    for peak_number, (index, time_value, amplitude) in enumerate(zip(peak_indices, peak_times, peak_values), start=1):
        local_evidence = observation_ids[max(0, index - 1): min(len(xs), index + 2)]
        events.append({
            "id": f"oscillation-peak-{peak_number}",
            "event_type": "oscillation_peak",
            "time": float(time_value),
            "displacement_from_mean": float(amplitude),
            "x_label": x_label,
            "event_status": "provisional",
            "confidence": None,
            "confidence_basis": None,
            "evidence_observation_ids": local_evidence,
        })
    if len(peak_indices) >= 2:
        period = sum(intervals) / len(intervals)
        period_width = None
        period_status = not_quantified("at least three peaks are required for an interval on the period")
        if len(intervals) >= 2:
            mean_interval = period
            variance = sum((value - mean_interval) ** 2 for value in intervals) / (len(intervals) - 1)
            standard_error = math.sqrt(max(variance, 0.0) / len(intervals))
            critical = _student_t(1.0 - confidence_level, float(len(intervals) - 1))
            period_width = critical * standard_error
            period_status = quantified(
                "student_t_interval_over_inter_peak_intervals",
                confidence_level,
                [
                    "peak times are independent and identically distributed estimates of cycle boundaries",
                    "signal is periodic with a dominant single frequency and low noise relative to peaks",
                    "confidence interval describes inter-peak scatter only",
                ],
            )
        frequency = 1.0 / period
        frequency_width = period_width / (period * period) if period_width is not None else None
        evidence_ids = observation_ids
        measurements.append(make_measurement(
            "oscillation-period",
            "physics.oscillation_period",
            [float(period)],
            uncertainty=[float(period_width)] if period_width is not None else None,
            uncertainty_status=period_status,
            unit=x_label,
            method="mean_inter_peak_interval",
            evidence_ids=evidence_ids,
            limitations=[
                "period is the mean time between detected local maxima",
                "noise, non-sinusoidal waveforms, and missing peaks can bias the period",
                "peak detection uses a relative amplitude threshold",
            ],
        ))
        measurements.append(make_measurement(
            "oscillation-frequency",
            "physics.oscillation_frequency",
            [float(frequency)],
            uncertainty=[float(frequency_width)] if frequency_width is not None else None,
            uncertainty_status=(
                quantified(
                    "delta_method_from_oscillation_period",
                    confidence_level,
                    ["frequency = 1 / period", "inter-peak periods approximate independent cycle estimates"],
                )
                if frequency_width is not None else
                not_quantified("period interval is unavailable")
            ),
            unit=f"1/{x_label}",
            method="inverse_period",
            evidence_ids=evidence_ids,
            limitations=["frequency uncertainty inherits period-estimation assumptions"],
        ))
        # Damping from the envelope of positive peaks, when amplitudes permit it.
        if peak_values and peak_values[0] > 0.0 and peak_values[-1] > 0.0 and len(peak_values) >= 2:
            log_decrement = math.log(peak_values[0] / peak_values[-1]) / (len(peak_values) - 1)
            damping_ratio = log_decrement / math.sqrt((2.0 * math.pi) ** 2 + log_decrement ** 2)
            damping_rate = log_decrement / period
            measurements.append(make_measurement(
                "oscillation-damping-ratio",
                "physics.damping_ratio",
                [float(damping_ratio)],
                uncertainty_status=not_quantified("damping envelope uncertainty is not modeled"),
                unit="dimensionless",
                method="logarithmic_decrement_of_peak_envelope",
                evidence_ids=evidence_ids,
                limitations=[
                    "damping estimate assumes viscous underdamped single-mode decay",
                    "amplitude noise and peak thresholding bias logarithmic decrement",
                ],
            ))
            measurements.append(make_measurement(
                "oscillation-damping-rate",
                "physics.damping_rate",
                [float(damping_rate)],
                uncertainty_status=not_quantified("damping envelope uncertainty is not modeled"),
                unit=f"1/{x_label}",
                method="logarithmic_decrement_over_period",
                evidence_ids=evidence_ids,
                limitations=["damping rate assumes exponential envelope decay between detected peaks"],
            ))
        else:
            measurements.append(make_measurement(
                "oscillation-damping-ratio",
                "physics.damping_ratio",
                None,
                uncertainty_status=not_quantified("positive peak amplitudes are required for logarithmic decrement"),
                unit="dimensionless",
                method="logarithmic_decrement_of_peak_envelope",
                evidence_ids=observation_ids,
                limitations=["damping is not identifiable when no positive peak envelope is resolved"],
            ))
            measurements.append(make_measurement(
                "oscillation-damping-rate",
                "physics.damping_rate",
                None,
                uncertainty_status=not_quantified("positive peak amplitudes are required for logarithmic decrement"),
                unit=f"1/{x_label}",
                method="logarithmic_decrement_over_period",
                evidence_ids=observation_ids,
                limitations=["damping rate is not identifiable without resolved decaying peaks"],
            ))
        models.append({
            "model": "harmonic_oscillation",
            "peak_times": peak_times,
            "peak_amplitudes_centered": peak_values,
            "inter_peak_intervals": intervals,
            "period": period,
            "frequency": frequency,
            "damping_ratio": (
                measurements[-2]["value"][0] if measurements[-2]["value"] is not None else None
            ),
            "damping_rate": (
                measurements[-1]["value"][0] if measurements[-1]["value"] is not None else None
            ),
            "observation_count": len(xs),
            "confidence_level": confidence_level,
        })
    else:
        warnings.append(
            f"only {len(peak_indices)} oscillation peak(s) detected; period and frequency are indeterminate"
        )
        measurements.append(make_measurement(
            "oscillation-period",
            "physics.oscillation_period",
            None,
            uncertainty_status=not_quantified("at least two local maxima are required for a period"),
            unit=x_label,
            method="mean_inter_peak_interval",
            evidence_ids=observation_ids,
            limitations=["insufficient oscillation cycles or threshold too high to locate peaks"],
        ))
        measurements.append(make_measurement(
            "oscillation-frequency",
            "physics.oscillation_frequency",
            None,
            uncertainty_status=not_quantified("period is indeterminate"),
            unit=f"1/{x_label}",
            method="inverse_period",
            evidence_ids=observation_ids,
            limitations=["frequency is not identifiable without a period"],
        ))
        measurements.append(make_measurement(
            "oscillation-damping-ratio",
            "physics.damping_ratio",
            None,
            uncertainty_status=not_quantified("too few peaks for logarithmic decrement"),
            unit="dimensionless",
            method="logarithmic_decrement_of_peak_envelope",
            evidence_ids=observation_ids,
            limitations=["damping ratio requires at least two resolved positive peaks"],
        ))
        measurements.append(make_measurement(
            "oscillation-damping-rate",
            "physics.damping_rate",
            None,
            uncertainty_status=not_quantified("too few peaks for logarithmic decrement"),
            unit=f"1/{x_label}",
            method="logarithmic_decrement_over_period",
            evidence_ids=observation_ids,
            limitations=["damping rate requires at least two resolved positive peaks"],
        ))
        models.append({
            "model": "harmonic_oscillation",
            "peak_times": peak_times,
            "peak_amplitudes_centered": peak_values,
            "inter_peak_intervals": intervals,
            "period": None,
            "frequency": None,
            "observation_count": len(xs),
            "confidence_level": confidence_level,
        })
    return build_domain_result(
        analysis_id=analysis_id,
        domain="physics",
        operation="oscillation",
        x=xs,
        y=ys,
        x_label=x_label,
        y_label=y_label,
        parameters=parameters,
        measurements=measurements,
        models=models,
        events=events,
        warnings=warnings,
        limitations=[
            "period detection assumes a single dominant oscillation mode",
            "peak-based estimates are sensitive to noise, sampling rate, and waveform shape",
            "sampling below Nyquist can alias the true frequency",
        ],
        provenance={"smooth_window": smooth_window},
    )


__all__ = ["analyze_decay", "analyze_oscillation"]
