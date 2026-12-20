"""Biology domain: growth curves and Michaelis-Menten enzyme kinetics."""

from __future__ import annotations

import math
from typing import Any

import numpy as np

from .base import (
    DomainError,
    build_domain_result,
    make_measurement,
    not_quantified,
    quantified,
    resolve_xy,
)
from .statistics import StatisticsError, ols_linear

TIME_ALIASES = ["time_min", "time_h", "time_s", "time", "hours", "minutes", "seconds", "t", "x"]
SIGNAL_ALIASES = ["od600", "od", "absorbance", "fluorescence", "cell_count", "biomass", "signal", "y"]
SUBSTRATE_ALIASES = ["substrate", "substrate_concentration", "s", "concentration", "conc", "x"]
RATE_ALIASES = ["velocity", "initial_rate", "v0", "rate", "v", "y"]


def analyze_growth(
    input_spec: Any,
    *,
    analysis_id: str,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    parameters = parameters or {}
    xs, ys, x_label, y_label = resolve_xy(
        input_spec, parameters, x_aliases=TIME_ALIASES, y_aliases=SIGNAL_ALIASES
    )
    if len(xs) < 4:
        raise DomainError("growth analysis requires at least four observations")
    confidence_level = float(parameters.get("confidence_level", 0.95))
    order = sorted(range(len(xs)), key=lambda index: xs[index])
    xs = [xs[index] for index in order]
    ys = [ys[index] for index in order]
    used_indices = [index for index, value in enumerate(ys) if value > 0.0]
    warnings: list[str] = []
    if len(used_indices) < len(ys):
        warnings.append(f"ignored {len(ys) - len(used_indices)} non-positive signal observation(s) in log-space fit")
    if len(used_indices) < 4:
        raise DomainError("growth analysis requires at least four positive signal observations")
    fit_x = [xs[index] for index in used_indices]
    if len(set(fit_x)) < 2:
        raise DomainError("growth analysis requires at least two distinct time points")
    fit_y = [math.log(ys[index]) for index in used_indices]
    try:
        fit = ols_linear(fit_x, fit_y, confidence_level=confidence_level)
    except StatisticsError as error:
        raise DomainError(str(error)) from error
    evidence_ids = [f"obs-{index}" for index in used_indices]
    slope = fit["slope"]
    slope_half_width = fit["slope_half_width"]
    assumptions = [
        "signal is proportional to biomass/cell quantity in the selected exponential phase",
        "log-space residuals are independent, zero-mean, and equal-variance",
        "no lag, stationary, or death phase is modeled in this fit",
    ]
    measurements: list[dict[str, Any]] = []
    if slope > 0.0:
        growth_status = (
            quantified("ordinary_least_squares_log_linear_growth_rate", confidence_level, assumptions)
            if slope_half_width is not None else
            not_quantified("fewer than three positive standards or degenerate time design")
        )
        measurements.append(make_measurement(
            "growth-rate",
            "biology.specific_growth_rate",
            [float(slope)],
            uncertainty=[float(slope_half_width)] if slope_half_width is not None else None,
            uncertainty_status=growth_status,
            unit=f"1/{x_label}",
            method="ordinary_least_squares_on_log_signal",
            evidence_ids=evidence_ids,
            limitations=[
                "specific growth rate is only valid over the exponential phase used in the fit",
                "lag phase and saturation are not modeled",
                "log-space assumptions convert multiplicative noise to additive residuals",
            ],
        ))
        doubling = math.log(2.0) / slope
        doubling_half_width = (
            abs(math.log(2.0) / (slope * slope)) * slope_half_width
            if slope_half_width is not None else None
        )
        measurements.append(make_measurement(
            "doubling-time",
            "biology.doubling_time",
            [float(doubling)],
            uncertainty=[float(doubling_half_width)] if doubling_half_width is not None else None,
            uncertainty_status=(
                quantified(
                    "delta_method_from_log_linear_growth_rate",
                    confidence_level,
                    assumptions + ["doubling time = ln(2) / growth_rate"],
                )
                if doubling_half_width is not None else
                not_quantified("growth-rate interval is unavailable")
            ),
            unit=x_label,
            method="delta_method_from_log_linear_growth_rate",
            evidence_ids=evidence_ids,
            limitations=[
                "doubling time inherits the exponential-phase model assumption",
                "interval covers model scatter only",
            ],
        ))
    else:
        warnings.append("no positive exponential growth was detected (fitted slope <= 0)")
        measurements.append(make_measurement(
            "growth-rate",
            "biology.specific_growth_rate",
            None,
            uncertainty_status=not_quantified("log-linear slope is non-positive; exponential growth is not identified"),
            unit=f"1/{x_label}",
            method="ordinary_least_squares_on_log_signal",
            evidence_ids=evidence_ids,
            limitations=["a non-positive slope does not prove death; it only fails to identify exponential growth"],
        ))
        measurements.append(make_measurement(
            "doubling-time",
            "biology.doubling_time",
            None,
            uncertainty_status=not_quantified("positive growth rate is required for doubling time"),
            unit=x_label,
            method="ln2_over_growth_rate",
            evidence_ids=evidence_ids,
            limitations=["doubling time is undefined without resolved positive growth"],
        ))
    measurements.append(make_measurement(
        "growth-log-fit-r-squared",
        "biology.log_linear_r_squared",
        [float(fit["r_squared"])],
        uncertainty_status=not_quantified("R² is descriptive and has no confidence interval here"),
        unit="dimensionless",
        method="ordinary_least_squares_on_log_signal",
        evidence_ids=evidence_ids,
        limitations=["high R² does not prove exponential biology; it only describes log-linearity in this window"],
    ))
    if fit["r_squared"] < 0.9:
        warnings.append(f"log-linear growth fit R² is low ({fit['r_squared']:.3f}); exponential phase may be misspecified")
    return build_domain_result(
        analysis_id=analysis_id,
        domain="biology",
        operation="growth",
        x=xs,
        y=ys,
        x_label=x_label,
        y_label=y_label,
        parameters=parameters,
        measurements=measurements,
        models=[{
            "model": "exponential_growth",
            "equation": f"ln({y_label}) = ln(N0) + growth_rate * {x_label}",
            "growth_rate": slope,
            "ln_initial_signal": fit["intercept"],
            "r_squared": fit["r_squared"],
            "residual_rms_log": fit["residual_rms"],
            "observation_count": fit["observation_count"],
            "used_observation_indices": used_indices,
            "degrees_of_freedom": fit["degrees_of_freedom"],
            "confidence_level": confidence_level,
        }],
        events=[],
        warnings=warnings,
        limitations=[
            "only a single exponential phase is modeled; no automatic phase segmentation is performed",
            "signal-to-biomass proportionality and instrument linearity are assumed",
            "correlated census/sampling errors are not modeled",
        ],
        provenance={"fit": "ordinary_least_squares_on_log_signal"},
    )


def analyze_michaelis_menten(
    input_spec: Any,
    *,
    analysis_id: str,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    parameters = parameters or {}
    xs, ys, x_label, y_label = resolve_xy(
        input_spec, parameters, x_aliases=SUBSTRATE_ALIASES, y_aliases=RATE_ALIASES
    )
    if len(xs) < 3:
        raise DomainError("Michaelis-Menten analysis requires at least three substrate/rate pairs")
    confidence_level = float(parameters.get("confidence_level", 0.95))
    used_indices = [
        index for index, (xv, yv) in enumerate(zip(xs, ys))
        if xv > 0.0 and yv > 0.0
    ]
    warnings: list[str] = []
    if len(used_indices) < len(xs):
        warnings.append(f"ignored {len(xs) - len(used_indices)} non-positive substrate/rate observation(s)")
    if len(used_indices) < 3:
        raise DomainError("Michaelis-Menten linearization requires at least three positive pairs")
    inverse_substrate = [1.0 / xs[index] for index in used_indices]
    inverse_rate = [1.0 / ys[index] for index in used_indices]
    if len(set(inverse_substrate)) < 2:
        raise DomainError("Michaelis-Menten fit requires at least two distinct substrate concentrations")
    try:
        fit = ols_linear(inverse_substrate, inverse_rate, confidence_level=confidence_level)
    except StatisticsError as error:
        raise DomainError(str(error)) from error
    intercept = fit["intercept"]
    slope = fit["slope"]
    if intercept <= 0.0 or slope <= 0.0:
        diagnostics = not_quantified(
            "Lineweaver-Burk intercept and slope must both be positive to identify Vmax and Km"
        )
        vmax = None
        km = None
        vmax_width = km_width = None
    else:
        vmax = 1.0 / intercept
        km = slope / intercept
        covariance = fit["covariance"]
        critical = fit["critical_value"]
        vmax_width = km_width = None
        if covariance is not None and critical is not None:
            cov = np.asarray(covariance, dtype=np.float64)
            gradient_vmax = np.asarray([-1.0 / (intercept * intercept), 0.0])
            variance_vmax = float(gradient_vmax @ cov @ gradient_vmax)
            if variance_vmax >= 0.0:
                vmax_width = float(critical * math.sqrt(variance_vmax))
            gradient_km = np.asarray([-slope / (intercept * intercept), 1.0 / intercept])
            variance_km = float(gradient_km @ cov @ gradient_km)
            if variance_km >= 0.0:
                km_width = float(critical * math.sqrt(variance_km))
        diagnostics = (
            quantified(
                "lineweaver_burk_linearization_delta_method",
                confidence_level,
                [
                    "velocities follow the Michaelis-Menten model v = Vmax*S/(Km+S)",
                    "initial-rate measurements are positive and independent",
                    "linearization residuals in reciprocal space are independent with equal variance",
                ],
            )
            if vmax_width is not None and km_width is not None else
            not_quantified("fewer than four positive observations prevents covariance-based intervals")
        )
    evidence_ids = [f"obs-{index}" for index in used_indices]
    measurements: list[dict[str, Any]] = []
    for measurement_id, quantity, value, half_width, unit, description in (
        ("mm-vmax", "biology.michaelis_menten_vmax", vmax, vmax_width, y_label, "maximum velocity Vmax"),
        ("mm-km", "biology.michaelis_menten_km", km, km_width, x_label, "Michaelis constant Km"),
    ):
        measurements.append(make_measurement(
            measurement_id,
            quantity,
            [float(value)] if value is not None else None,
            uncertainty=[float(half_width)] if half_width is not None and value is not None else None,
            uncertainty_status=(
                diagnostics if value is not None else
                not_quantified("Lineweaver-Burk intercept and slope are not both positive")
            ),
            unit=unit,
            method="lineweaver_burk_ordinary_least_squares",
            evidence_ids=evidence_ids,
            limitations=[
                f"{description} is obtained from reciprocal linearization, which amplifies low-value noise",
                "substrate inhibition, cooperativity, and enzyme inactivation are not modeled",
                "uncertainty assumes independent equal-variance residuals in reciprocal space",
            ],
        ))
    measurements.append(make_measurement(
        "mm-lineweaver-burk-r-squared",
        "biology.lineweaver_burk_r_squared",
        [float(fit["r_squared"])],
        uncertainty_status=not_quantified("R² is descriptive and has no confidence interval here"),
        unit="dimensionless",
        method="lineweaver_burk_ordinary_least_squares",
        evidence_ids=evidence_ids,
        limitations=["high reciprocal-space R² can still hide systematic Michaelis-Menten misspecification"],
    ))
    if fit["r_squared"] < 0.9:
        warnings.append(f"Lineweaver-Burk fit R² is low ({fit['r_squared']:.3f}); kinetic model may be misspecified")
    return build_domain_result(
        analysis_id=analysis_id,
        domain="biology",
        operation="michaelis_menten",
        x=xs,
        y=ys,
        x_label=x_label,
        y_label=y_label,
        parameters=parameters,
        measurements=measurements,
        models=[{
            "model": "michaelis_menten",
            "equation": f"{y_label} = Vmax * {x_label} / (Km + {x_label})",
            "linearized_intercept": intercept,
            "linearized_slope": slope,
            "vmax": vmax,
            "km": km,
            "r_squared_reciprocal_space": fit["r_squared"],
            "observation_count": fit["observation_count"],
            "used_observation_indices": used_indices,
            "confidence_level": confidence_level,
        }],
        events=[],
        warnings=warnings,
        limitations=[
            "Lineweaver-Burk linearization is biased compared with nonlinear weighted least squares",
            "only initial-rate, non-cooperative Michaelis-Menten kinetics are modeled",
            "units of Vmax and Km follow the supplied column labels",
        ],
        provenance={"fit": "lineweaver_burk_ordinary_least_squares"},
    )


__all__ = ["analyze_growth", "analyze_michaelis_menten"]
