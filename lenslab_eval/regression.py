"""Regression tracking/comparison across evaluation and validation reports."""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

HIGHER_IS_BETTER = ("checks_passed", "coverage", "r_squared", "accuracy", "passed", "fraction", "quantified")
LOWER_IS_BETTER = ("error", "rmse", "mae", "max", "p95", "cv", "elapsed", "bias", "failures", "conflicts")


def _flatten_numeric(value: Any, prefix: str = "") -> dict[str, float]:
    flattened: dict[str, float] = {}
    if isinstance(value, dict):
        for key, item in value.items():
            if key in ("generated_at_utc", "cache_directory", "manifest", "scenario_count", "clip_count"):
                continue
            path = f"{prefix}.{key}" if prefix else str(key)
            flattened.update(_flatten_numeric(item, path))
    elif isinstance(value, list):
        # Only flatten short homogeneous lists of numbers; ignore sample/check details.
        if value and all(isinstance(item, (int, float)) and not isinstance(item, bool) for item in value):
            for index, item in enumerate(value):
                if math.isfinite(float(item)):
                    flattened[f"{prefix}[{index}]"] = float(item)
    elif isinstance(value, (int, float)) and not isinstance(value, bool):
        if math.isfinite(float(value)):
            flattened[prefix] = float(value)
    return flattened


def _direction(key: str) -> str:
    lowered = key.lower()
    if any(token in lowered for token in LOWER_IS_BETTER):
        return "lower"
    if any(token in lowered for token in HIGHER_IS_BETTER):
        return "higher"
    return "absolute"


def compare_reports(
    baseline: dict[str, Any],
    current: dict[str, Any],
    *,
    relative_tolerance: float = 0.05,
    absolute_tolerance: float = 1e-9,
    ignored_suffixes: tuple[str, ...] = (".elapsed_s",),
) -> dict[str, Any]:
    """Compare numeric summary metrics between two reports.

    A metric regresses when it moves in the worse direction by more than the
    tolerance (relative to baseline magnitude, with a small absolute floor).
    """
    if not isinstance(baseline, dict) or not isinstance(current, dict):
        raise ValueError("baseline and current must be JSON objects")
    base_metrics = {
        key: value for key, value in _flatten_numeric(baseline).items()
        if not key.endswith(ignored_suffixes)
    }
    curr_metrics = {
        key: value for key, value in _flatten_numeric(current).items()
        if not key.endswith(ignored_suffixes)
    }
    comparisons: list[dict[str, Any]] = []
    regressions: list[dict[str, Any]] = []
    improvements: list[dict[str, Any]] = []
    for key in sorted(set(base_metrics) & set(curr_metrics)):
        before = base_metrics[key]
        after = curr_metrics[key]
        delta = after - before
        scale = abs(before) if before != 0.0 else 1.0
        allowed = max(absolute_tolerance, relative_tolerance * scale)
        direction = _direction(key)
        if direction == "higher":
            worse = delta < -allowed
            better = delta > allowed
        elif direction == "lower":
            worse = delta > allowed
            better = delta < -allowed
        else:
            worse = abs(delta) > allowed
            better = False
        entry = {
            "metric": key,
            "baseline": before,
            "current": after,
            "delta": delta,
            "relative_delta": delta / before if before != 0 else None,
            "direction": direction,
            "tolerance": allowed,
            "status": "regression" if worse else ("improvement" if better else "unchanged"),
        }
        comparisons.append(entry)
        if worse:
            regressions.append(entry)
        elif better:
            improvements.append(entry)
    return {
        "schema_version": 1,
        "report_kind": "regression_comparison",
        "baseline_kind": baseline.get("report_kind"),
        "current_kind": current.get("report_kind"),
        "tolerances": {
            "relative": relative_tolerance,
            "absolute": absolute_tolerance,
        },
        "summary": {
            "compared_metrics": len(comparisons),
            "regressions": len(regressions),
            "improvements": len(improvements),
            "unchanged": len(comparisons) - len(regressions) - len(improvements),
            "passed": not regressions,
        },
        "comparisons": comparisons,
        "regressions": regressions,
        "improvements": improvements,
    }


def compare_report_files(
    baseline_path: str | Path,
    current_path: str | Path,
    *,
    relative_tolerance: float = 0.05,
) -> dict[str, Any]:
    baseline = json.loads(Path(baseline_path).read_text())
    current = json.loads(Path(current_path).read_text())
    return compare_reports(baseline, current, relative_tolerance=relative_tolerance)


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Compare evaluation/validation reports for regressions")
    parser.add_argument("--baseline", required=True)
    parser.add_argument("--current", required=True)
    parser.add_argument("--relative-tolerance", type=float, default=0.05)
    parser.add_argument("--output")
    arguments = parser.parse_args()
    report = compare_report_files(
        arguments.baseline, arguments.current, relative_tolerance=arguments.relative_tolerance
    )
    text = json.dumps(report, indent=2) + "\n"
    if arguments.output:
        Path(arguments.output).write_text(text)
    print(
        f"{report['summary']['compared_metrics']} metrics compared: "
        f"{report['summary']['regressions']} regressions, "
        f"{report['summary']['improvements']} improvements"
    )
    for regression in report["regressions"]:
        print(f"REGRESSION {regression['metric']}: {regression['baseline']} -> {regression['current']}")
    raise SystemExit(0 if report["summary"]["passed"] else 1)


if __name__ == "__main__":
    main()
