"""Materials science domain: linear elastic stress-strain analysis."""

from __future__ import annotations

import math
from typing import Any

from .base import (
    DomainError,
    param_float,
    param_optional_float,
    param_int,
    build_domain_result,
    make_measurement,
    not_quantified,
    quantified,
    resolve_xy,
)
from .statistics import StatisticsError, ols_linear

STRAIN_ALIASES = ["strain", "strain_percent", "strain_mm_per_mm", "epsilon", "x"]
STRESS_ALIASES = ["stress", "stress_mpa", "stress_pa", "stress_gpa", "sigma", "y"]


def analyze_stress_strain(
    input_spec: Any,
    *,
    analysis_id: str,
    parameters: dict[str, Any] | None = None,
) -> dict[str, Any]:
    parameters = parameters or {}
    notes: list[str] = []
    xs, ys, x_label, y_label = resolve_xy(input_spec, parameters, x_aliases=STRAIN_ALIASES, y_aliases=STRESS_ALIASES, notes=notes)
    if len(xs) < 3:
        raise DomainError("stress-strain analysis requires at least three observations")
    confidence_level = param_float(parameters, "confidence_level", 0.95)
    strain_max = param_optional_float(parameters, "strain_max")
    strain_min = param_optional_float(parameters, "strain_min")
    used_indices = []
    for index, strain in enumerate(xs):
        if strain_min is not None and strain < strain_min:
            continue
        if strain_max is not None and strain > strain_max:
            continue
        used_indices.append(index)
    warnings: list[str] = []
    if len(used_indices) < 3:
        raise DomainError("at least three points remain in the selected elastic strain window")
    if len(used_indices) < len(xs):
        warnings.append(f"analyzed {len(used_indices)} of {len(xs)} points inside the requested strain window")
    fit_x = [xs[index] for index in used_indices]
    fit_y = [ys[index] for index in used_indices]
    if len(set(fit_x)) < 2:
        raise DomainError("stress-strain fit requires at least two distinct strain values")
    try:
        fit = ols_linear(fit_x, fit_y, confidence_level=confidence_level)
    except StatisticsError as error:
        raise DomainError(str(error)) from error
    evidence_ids = [f"obs-{index}" for index in used_indices]
    assumptions = [
        "selected strain window lies in the linear elastic regime",
        "strain and stress measurements are independent with equal-variance residuals",
        "cross-sectional area and specimen geometry have already been incorporated into stress",
    ]
    slope = fit["slope"]
    slope_width = fit["slope_half_width"]
    slope_status = (
        quantified("ordinary_least_squares_linear_elastic_modulus", confidence_level, assumptions)
        if slope_width is not None else
        not_quantified("fewer than three points in the elastic window prevents interval estimation")
    )
    measurements = [
        make_measurement(
            "elastic-modulus",
            "materials.youngs_modulus",
            [float(slope)],
            uncertainty=[float(slope_width)] if slope_width is not None else None,
            uncertainty_status=slope_status,
            unit=f"{y_label}/{x_label}",
            method="ordinary_least_squares_linear_elastic_slope",
            evidence_ids=evidence_ids,
            limitations=[
                "slope equals Young's modulus only if the selected window is linear elastic with units consistent",
                "plastic yield, viscoelasticity, and machine compliance are not modeled",
                "strain window selection can bias the modulus estimate",
            ],
        ),
        make_measurement(
            "stress-strain-intercept",
            "materials.linear_fit_intercept",
            [float(fit["intercept"])],
            uncertainty=[float(fit["intercept_half_width"])] if fit["intercept_half_width"] is not None else None,
            uncertainty_status=(
                quantified("ordinary_least_squares_linear_elastic_modulus", confidence_level, assumptions)
                if fit["intercept_half_width"] is not None else
                not_quantified("fewer than three points in the elastic window prevents interval estimation")
            ),
            unit=y_label,
            method="ordinary_least_squares_linear_elastic_slope",
            evidence_ids=evidence_ids,
            limitations=["nonzero intercept can indicate preload, offset, or strain-window misspecification"],
        ),
        make_measurement(
            "stress-strain-r-squared",
            "materials.linear_r_squared",
            [float(fit["r_squared"])],
            uncertainty_status=not_quantified("R² is descriptive and has no confidence interval here"),
            unit="dimensionless",
            method="ordinary_least_squares_linear_elastic_slope",
            evidence_ids=evidence_ids,
            limitations=["high R² does not prove elasticity; it only describes linearity within the chosen window"],
        ),
    ]
    if fit["r_squared"] < 0.98:
        warnings.append(f"linear elastic fit R² is low ({fit['r_squared']:.3f}); verify the elastic strain window")
    return build_domain_result(
        analysis_id=analysis_id,
        domain="materials",
        operation="stress_strain",
        x=xs,
        y=ys,
        x_label=x_label,
        y_label=y_label,
        parameters=parameters,
        measurements=measurements,
        models=[{
            "model": "linear_elastic",
            "equation": f"{y_label} = E * {x_label} + intercept",
            "youngs_modulus": slope,
            "intercept": fit["intercept"],
            "r_squared": fit["r_squared"],
            "residual_rms": fit["residual_rms"],
            "observation_count": fit["observation_count"],
            "used_observation_indices": used_indices,
            "degrees_of_freedom": fit["degrees_of_freedom"],
            "confidence_level": confidence_level,
        }],
        events=[],
        warnings=notes + warnings,
        limitations=[
            "no automatic yield detection or elastic-window selection is performed",
            "only linear elasticity is modeled; plasticity and fracture are out of scope",
            "unit consistency between stress and strain columns must be verified by the caller",
        ],
        provenance={"fit": "ordinary_least_squares"},
    )


__all__ = ["analyze_stress_strain"]
