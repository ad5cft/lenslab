"""Run evaluation scenarios and assemble error/coverage reports.

The report calls the measurement kernel through the same bridge used by the
API. When the compiled Rust binary is available it is preferred; otherwise the
Python fallback runs and the report notes which backend produced the numbers.
"""

from __future__ import annotations

import json
import math
from pathlib import Path
from typing import Any

from lenslab_api.kernel import python_fallback, run_kernel
from lenslab_api.service import observations_to_csv

from lenslab_eval.versions import runtime_versions

from .metrics import coverage_summary, error_summary, vector_error_summary
from .scenarios import Scenario, build_scenarios, calibration_error_analysis


def _measurements(envelope: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in envelope.get("world_model", {}).get("measurements", [])}


def _events(envelope: dict[str, Any]) -> list[dict[str, Any]]:
    return list(envelope.get("world_model", {}).get("event_hypotheses", []))


def analyze_scenario(
    scenario: Scenario,
    *,
    analysis_id: str | None = None,
    use_rust: bool = True,
) -> dict[str, Any]:
    """Run one scenario through the kernel and compare against its truth."""
    csv_text = observations_to_csv(scenario.observations)
    if use_rust:
        invocation = run_kernel(csv_text, analysis_id=analysis_id or scenario.name)
        envelope = invocation.envelope
        backend = invocation.backend
    else:
        envelope = python_fallback(csv_text, analysis_id=analysis_id or scenario.name)
        backend = "python_fallback"
    measurements = _measurements(envelope)
    events = _events(envelope)
    truth = scenario.truth
    metrics: dict[str, Any] = {}
    checks: list[dict[str, Any]] = []

    def record(name: str, passed: bool, detail: dict[str, Any]) -> None:
        checks.append({"name": name, "passed": bool(passed), **detail})

    velocity = measurements.get("trajectory-velocity-fit")
    if velocity is not None and truth.kind == "linear":
        comparison = vector_error_summary(
            velocity["value"], list(truth.velocity), velocity.get("uncertainty")
        )
        metrics["linear_velocity"] = comparison
        magnitude_tolerance = 0.5 + 0.01 * math.hypot(*truth.velocity)
        within = abs(comparison["magnitude_error"]) <= magnitude_tolerance
        record("linear_velocity_magnitude", within, {
            "magnitude_error": comparison["magnitude_error"],
            "tolerance": magnitude_tolerance,
        })
    elif velocity is not None:
        # The linear model is deliberately descriptive for curved tracks; still
        # record its errors for the report without asserting it matches truth.
        metrics["linear_velocity_descriptive"] = vector_error_summary(
            velocity["value"], list(truth.velocity), velocity.get("uncertainty")
        )

    quadratic_velocity = measurements.get("quadratic-velocity")
    quadratic_acceleration = measurements.get("quadratic-acceleration")
    if truth.kind in ("ballistic",):
        if quadratic_velocity is not None:
            reference_time = sum(observation["timestamp_s"] for observation in scenario.observations) / len(scenario.observations)
            expected_velocity = [
                truth.velocity[axis] + truth.acceleration[axis] * reference_time
                for axis in range(2)
            ]
            metrics["quadratic_velocity"] = vector_error_summary(
                quadratic_velocity["value"], expected_velocity, quadratic_velocity.get("uncertainty")
            )
        if quadratic_acceleration is not None:
            comparison = vector_error_summary(
                quadratic_acceleration["value"],
                list(truth.acceleration),
                quadratic_acceleration.get("uncertainty"),
            )
            metrics["quadratic_acceleration"] = comparison
            tolerance = 2.0 + 0.05 * math.hypot(*truth.acceleration)
            within = abs(comparison["magnitude_error"]) <= tolerance
            record("quadratic_acceleration_magnitude", within, {
                "magnitude_error": comparison["magnitude_error"],
                "tolerance": tolerance,
            })
            classification = next(
                (item for item in quadratic_acceleration.get("limitations", []) if item.startswith("motion classification:")),
                "motion classification: unknown",
            )
            resolved = quadratic_acceleration.get("uncertainty") is not None
            if resolved and abs(truth.acceleration[1]) > 0.0:
                expected = "ballistic_parabola" if abs(truth.acceleration[0]) < 1e-9 else "constant_acceleration"
                if "noise_sigma_px\": 0.0" in json.dumps(scenario.conditions) or scenario.conditions.get("noise_sigma_px", 0.0) == 0.0:
                    record("motion_classification", classification.endswith(expected), {
                        "found": classification,
                        "expected": expected,
                    })

    if truth.kind == "bounce":
        bounce = measurements.get("bounce-velocity-change")
        event = events[0] if events else None
        if bounce is not None and bounce.get("value") is not None:
            reference_jump = [0.0, truth.velocity_jump_y]
            comparison = vector_error_summary(bounce["value"], reference_jump, bounce.get("uncertainty"))
            metrics["bounce_velocity_jump"] = comparison
            tolerance = 15.0 + 0.1 * abs(truth.velocity_jump_y or 0.0)
            within = abs(comparison["component_errors"][1]) <= tolerance
            record("bounce_velocity_jump", within, {
                "component_error": comparison["component_errors"][1],
                "tolerance": tolerance,
            })
        else:
            record("bounce_velocity_jump", False, {"note": "no bounce candidate was localized"})
        if event is not None:
            event_status = event.get("event_status")
            expected_status = "confirmed"
            # Noise-free scenarios always confirm; noisy ones may be provisional.
            if scenario.conditions.get("noise_sigma_px", 0.0) > 0.0 and event_status == "provisional":
                record("bounce_event_status", True, {"found": event_status, "expected": "confirmed_or_provisional"})
            else:
                record("bounce_event_status", event_status == expected_status, {
                    "found": event_status, "expected": expected_status,
                })
            if truth.bounce_time is not None:
                window = (event["start_time_s"], event["end_time_s"])
                contains = window[0] <= truth.bounce_time <= window[1]
                duration = window[1] - window[0]
                dt_values = [
                    second["timestamp_s"] - first["timestamp_s"]
                    for first, second in zip(scenario.observations, scenario.observations[1:])
                ]
                allowed = (1.01 * dt_values[-1]) if dt_values else 0.05
                record("bounce_time_window", contains and 0.0 < duration <= allowed + 1e-6, {
                    "window": window,
                    "truth_bounce_time": truth.bounce_time,
                    "contains": contains,
                    "duration": duration,
                    "max_expected_duration": allowed,
                })
            else:
                record("bounce_event_status", False, {"note": "no event hypothesis emitted"})
    return {
        "name": scenario.name,
        "description": scenario.description,
        "conditions": scenario.conditions,
        "backend": backend,
        "metrics": metrics,
        "checks": checks,
        "event_status": events[0].get("event_status") if events else None,
        "observation_count": len(scenario.observations),
    }


def build_report(
    *,
    use_rust: bool = True,
    seeds_per_scenario: int = 1,
    report_path: Path | None = None,
) -> dict[str, Any]:
    """Run all standard scenarios and optionally write the JSON report."""
    results: list[dict[str, Any]] = []
    coverage_flags: list[bool] = []
    from . import scenarios as scenario_module

    for scenario in build_scenarios():
        result = analyze_scenario(scenario, use_rust=use_rust)
        results.append(result)
        velocity = result["metrics"].get("linear_velocity")
        if velocity and "covered" in velocity:
            coverage_flags.append(bool(velocity.get("all_components_covered")))
    # Additional seed trials for statistical confidence when requested.
    seeded_trials: list[dict[str, Any]] = []
    if seeds_per_scenario > 1:
        for seed in range(1, seeds_per_scenario):
            for factory, name in (
                (scenario_module.linear_track, "linear_gaussian_noise"),
                (scenario_module.bounce_track, "bounce_noisy"),
            ):
                if name == "linear_gaussian_noise":
                    observations, truth = factory(noise_sigma_px=1.0, sample_count=16, seed=seed)
                else:
                    observations, truth = factory(noise_sigma_px=0.6, seed=seed)
                scenario = Scenario(f"{name}_seed{seed}", f"Replicate seed {seed}", observations, truth, {"seed": seed})
                outcome = analyze_scenario(scenario, use_rust=use_rust)
                seeded_trials.append(outcome)
                velocity = outcome["metrics"].get("linear_velocity")
                if velocity and "covered" in velocity:
                    coverage_flags.append(bool(velocity.get("all_components_covered")))
    all_results = results + seeded_trials
    failed_checks = [
        {"scenario": result["name"], "check": check["name"], **{k: v for k, v in check.items() if k not in ("name", "passed")}}
        for result in all_results
        for check in result["checks"]
        if not check["passed"]
    ]
    pass_count = sum(1 for result in all_results for check in result["checks"] if check["passed"])
    total_count = sum(len(result["checks"]) for result in all_results)
    backend = all_results[0]["backend"] if all_results else "unknown"
    report = {
        "schema_version": 1,
        "report_kind": "synthetic_evaluation",
        "kernel_backend": backend,
        "versions": runtime_versions(),
        "limitations": [
            "synthetic scenarios use simplified Gaussian noise and fixed sampling models",
            "interval coverage is measured on model residuals, not correlated tracking error",
            "calibration error is analyzed separately because the kernel does not propagate it",
            "passing these checks does not validate perception providers on real footage",
        ],
        "summary": {
            "scenario_count": len(all_results),
            "checks_passed": pass_count,
            "checks_total": total_count,
            "failed_checks": failed_checks,
            "passed": len(failed_checks) == 0,
            "interval_coverage": coverage_summary(coverage_flags),
        },
        "calibration_error_analysis": calibration_error_analysis(),
        "scenarios": all_results,
    }
    if report_path is not None:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(json.dumps(report, indent=2) + "\n")
    return report


def main() -> None:
    import argparse

    parser = argparse.ArgumentParser(description="Run LensLab synthetic evaluation scenarios")
    parser.add_argument("--output", help="write the JSON report to this path")
    parser.add_argument("--seeds", type=int, default=1, help="number of seeded trials per scenario family")
    parser.add_argument("--force-fallback", action="store_true", help="use the Python kernel fallback")
    parser.add_argument(
        "--real-footage",
        action="append",
        default=[],
        metavar="VIDEO",
        help="run the real-footage smoke benchmark on this video instead of the synthetic scenarios",
    )
    parser.add_argument("--region", help="fractional search region X0,Y0,X1,Y1 for --real-footage")
    parser.add_argument(
        "--segment-arcs",
        action="store_true",
        help="split the track at apexes and detect one bounce per arc (for periodic footage)",
    )
    parser.add_argument(
        "--method",
        choices=("bright_blob", "motion"),
        default="bright_blob",
        help="perception provider for --real-footage (default: bright_blob)",
    )
    parser.add_argument(
        "--tracking-options",
        help="JSON object of extra provider options for --real-footage, e.g. '{\"max_area\": 6000}'",
    )
    parser.add_argument(
        "--rendered-benchmark",
        action="store_true",
        help="run the codec-aware rendered ground-truth end-to-end benchmark",
    )
    parser.add_argument(
        "--reference-manifest",
        help="JSON manifest of clips with user-supplied reference annotations",
    )
    arguments = parser.parse_args()
    if arguments.rendered_benchmark:
        from .reference import run_rendered_benchmark

        report = run_rendered_benchmark(use_rust=not arguments.force_fallback)
        if arguments.output:
            output = Path(arguments.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2) + "\n")
        summary = report["summary"]
        print(
            f"{summary['checks_passed']}/{summary['checks_total']} checks passed "
            f"across {summary['scenario_count']} rendered scenarios"
        )
        for failure in summary["failed_checks"]:
            print(f"FAILED {failure}")
        raise SystemExit(0 if summary["passed"] else 1)
    if arguments.reference_manifest:
        from .reference import ReferenceValidationError, run_reference_manifest

        try:
            report = run_reference_manifest(
                arguments.reference_manifest,
                use_rust=not arguments.force_fallback,
            )
        except ReferenceValidationError as error:
            parser.error(str(error))
        if arguments.output:
            output = Path(arguments.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2) + "\n")
        summary = report["summary"]
        print(
            f"{summary['checks_passed']}/{summary['checks_total']} checks passed "
            f"across {summary['clip_count']} reference clip(s)"
        )
        for failure in summary["failed_checks"]:
            print(f"FAILED {failure}")
        raise SystemExit(0 if summary["passed"] else 1)
    if arguments.real_footage:
        from .real_footage import build_real_footage_report

        region = None
        if arguments.region:
            try:
                parts = tuple(float(part) for part in arguments.region.split(","))
            except ValueError:
                parser.error("--region must be four comma-separated fractions")
            if len(parts) != 4:
                parser.error("--region must be four comma-separated fractions")
            region = parts
        tracking_options = None
        if arguments.tracking_options:
            try:
                tracking_options = json.loads(arguments.tracking_options)
            except json.JSONDecodeError:
                parser.error("--tracking-options must be a JSON object")
            if not isinstance(tracking_options, dict):
                parser.error("--tracking-options must be a JSON object")
        report = build_real_footage_report(
            arguments.real_footage,
            region=region,
            tracking_options=tracking_options,
            use_rust=not arguments.force_fallback,
            method=arguments.method,
            segment_arcs=arguments.segment_arcs,
        )
        if arguments.output:
            output = Path(arguments.output)
            output.parent.mkdir(parents=True, exist_ok=True)
            output.write_text(json.dumps(report, indent=2) + "\n")
        summary = report["summary"]
        print(
            f"{summary['checks_passed']}/{summary['checks_total']} checks passed "
            f"across {summary['clip_count']} clip(s); backend={report['kernel_backend']}"
        )
        for failure in summary["failed_checks"]:
            print(f"FAILED {failure}")
        raise SystemExit(0 if summary["passed"] else 1)
    report = build_report(
        use_rust=not arguments.force_fallback,
        seeds_per_scenario=max(1, arguments.seeds),
        report_path=Path(arguments.output) if arguments.output else None,
    )
    summary = report["summary"]
    print(
        f"{summary['checks_passed']}/{summary['checks_total']} checks passed "
        f"across {summary['scenario_count']} scenarios; backend={report['kernel_backend']}"
    )
    for failure in summary["failed_checks"]:
        print(f"FAILED {failure}")
    raise SystemExit(0 if summary["passed"] else 1)


if __name__ == "__main__":
    main()
