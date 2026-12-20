"""Error metrics and interval-coverage helpers for evaluation reports."""

from __future__ import annotations

import math


def _quantile(values: list[float], fraction: float) -> float:
    ordered = sorted(values)
    if not ordered:
        return float("nan")
    position = fraction * (len(ordered) - 1)
    lower = int(math.floor(position))
    upper = int(math.ceil(position))
    if lower == upper:
        return ordered[lower]
    weight = position - lower
    return ordered[lower] * (1.0 - weight) + ordered[upper] * weight


def error_summary(errors: list[float]) -> dict[str, float]:
    """Bias, MAE, RMSE, max absolute error, and quantiles for signed errors."""
    finite = [value for value in errors if math.isfinite(value)]
    if not finite:
        return {
            "count": 0.0,
            "bias": float("nan"),
            "mae": float("nan"),
            "rmse": float("nan"),
            "max_abs": float("nan"),
            "p50_abs": float("nan"),
            "p95_abs": float("nan"),
        }
    absolute = [abs(value) for value in finite]
    count = len(finite)
    return {
        "count": float(count),
        "bias": sum(finite) / count,
        "mae": sum(absolute) / count,
        "rmse": math.sqrt(sum(value * value for value in finite) / count),
        "max_abs": max(absolute),
        "p50_abs": _quantile(absolute, 0.5),
        "p95_abs": _quantile(absolute, 0.95),
    }


def vector_error_summary(
    predicted: list[float],
    reference: list[float],
    uncertainty: list[float] | None = None,
) -> dict[str, object]:
    """Per-component and magnitude errors, plus interval coverage."""
    if len(predicted) != len(reference):
        raise ValueError("predicted and reference vectors must have the same length")
    component_errors = [p - r for p, r in zip(predicted, reference)]
    magnitude_predicted = math.sqrt(sum(value * value for value in predicted))
    magnitude_reference = math.sqrt(sum(value * value for value in reference))
    payload: dict[str, object] = {
        "predicted": list(predicted),
        "reference": list(reference),
        "component_errors": component_errors,
        "magnitude_error": magnitude_predicted - magnitude_reference,
        "magnitude_relative_error": (
            (magnitude_predicted - magnitude_reference) / magnitude_reference
            if magnitude_reference > 0.0
            else None
        ),
    }
    if uncertainty is not None:
        if len(uncertainty) != len(reference):
            raise ValueError("uncertainty vector must match reference length")
        covered = [abs(error) <= width for error, width in zip(component_errors, uncertainty)]
        payload["covered"] = covered
        payload["all_components_covered"] = all(covered)
        payload["component_widths"] = list(uncertainty)
    return payload


def coverage_summary(flags: list[bool]) -> dict[str, object]:
    if not flags:
        return {"trials": 0, "covered": 0, "coverage": None}
    covered = sum(1 for flag in flags if flag)
    return {
        "trials": len(flags),
        "covered": covered,
        "coverage": covered / len(flags),
    }
