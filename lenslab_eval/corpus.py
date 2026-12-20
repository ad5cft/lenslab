"""Perturbation validation corpus and error-budget calibration checks (Stage 3).

The corpus combines the synthetic kinematic scenarios (noise, irregular timing,
dropped frames, bounce) with rendered-video perturbations (blur, camera motion,
occlusion) and a Monte Carlo calibration-error coverage check for systematic
error-budget propagation. It is deliberately small so CI can run it, and every
case carries reference measurements and explicit operating conditions.

Run:
    lenslab-validate-corpus --output docs/validation_corpus_report.json
"""

from __future__ import annotations

import argparse
import json
import math
import random
import tempfile
from pathlib import Path
from typing import Any

from lenslab_analysis import propagate_error_budget
from lenslab_api.kernel import run_kernel
from lenslab_api.service import observations_to_csv
from lenslab_pipeline import run_pipeline

from .reference import compare_track_to_truth, render_bouncing_ball_clip
from .report import build_report
from .scenarios import linear_track
from .versions import runtime_versions

CORPUS_LIMITATIONS = [
    "rendered perturbations use simplified synthetic scenes and an MJPG codec, not natural footage",
    "the corpus is a small regression/credibility suite, not a claim of universal accuracy",
    "some reference values are model truth under stated assumptions; unmodeled real-world effects remain unsupported",
    "uncertainty-budget coverage is evaluated under the stated Gaussian/AR(1) assumptions only",
]

PERTURBATION_SCENARIOS: list[dict[str, Any]] = [
    {
        "id": "rendered_clean",
        "description": "Rendered bouncing ball with no added perturbation.",
        "settings": {"width": 160, "height": 120, "fps": 20.0, "frames": 70},
        "min_coverage": 0.9,
        "max_position_rmse_px": 2.5,
        "max_gravity_relative_error": 0.25,
    },
    {
        "id": "rendered_blur",
        "description": "Rendered bouncing ball with Gaussian blur sigma=2.0 px.",
        "settings": {
            "width": 160, "height": 120, "fps": 20.0, "frames": 70,
            "blur_sigma": 2.0,
        },
        "min_coverage": 0.85,
        "max_position_rmse_px": 2.5,
        "max_gravity_relative_error": 0.25,
    },
    {
        "id": "rendered_camera_motion",
        "description": "Sinusoidal camera shake (4 px amplitude) applied to scene and target truth.",
        "settings": {
            "width": 160, "height": 120, "fps": 20.0, "frames": 70,
            "camera_motion_amplitude_px": 4.0,
            "camera_motion_frequency_hz": 0.8,
        },
        "min_coverage": 0.85,
        "max_position_rmse_px": 2.5,
        "max_gravity_relative_error": 0.25,
    },
    {
        "id": "rendered_occlusion",
        "description": "Rendered bouncing ball occluded for 10 consecutive frames.",
        "settings": {
            "width": 160, "height": 120, "fps": 20.0, "frames": 70,
            "occlusion_frames": list(range(24, 34)),
        },
        "min_coverage": 0.65,
        "max_position_rmse_px": 2.5,
        "max_gravity_relative_error": 0.35,
    },
]


def _relative_error(observed: float, reference: float) -> float | None:
    if not isinstance(observed, (int, float)) or not math.isfinite(float(observed)):
        return None
    if reference == 0.0:
        return abs(float(observed))
    return abs(float(observed) - reference) / abs(reference)


def uncertainty_budget_validation(*, monte_carlo_trials: int = 80, seed: int = 17) -> dict[str, Any]:
    """Validate systematic error-budget propagation against injected truth.

    A uniform calibration scale error (3% relative standard uncertainty) and
    correlated tracking error are injected in a controlled simulation; the
    combined half-width must cover the true metric velocity at approximately the
    nominal 95% rate and must be strictly wider than the statistical-only width.
    """
    rng = random.Random(seed)
    calibration_sigma = 0.03
    statistical_coverage = 0
    combined_coverage = 0
    widths_statistical: list[float] = []
    widths_combined: list[float] = []
    for trial in range(monte_carlo_trials):
        observations, truth = linear_track(
            velocity=(40.0 + rng.uniform(-5.0, 5.0), -15.0 + rng.uniform(-5.0, 5.0)),
            sample_count=14,
            dt=0.1,
            noise_sigma_px=0.5,
            seed=seed * 1000 + trial,
        )
        nominal_mpp = 0.01
        true_mpp = nominal_mpp * (1.0 + rng.gauss(0.0, calibration_sigma))
        calibration = {
            "reference_px": 100.0,
            "reference_m": nominal_mpp * 100.0,
            "origin_x": 0.0,
            "origin_y": 0.0,
        }
        invocation = run_kernel(
            observations_to_csv(observations),
            analysis_id=f"budget-{trial}",
            calibration=calibration,
            use_rust=False,
        )
        envelope = invocation.envelope
        measured = next(
            item for item in envelope["world_model"]["measurements"]
            if item["id"] == "trajectory-velocity-fit"
        )
        assert measured["uncertainty"] is not None
        statistical_half_width = max(float(value) for value in measured["uncertainty"])
        budget = propagate_error_budget(
            envelope,
            calibration_relative_uncertainty=calibration_sigma,
            confidence_level=0.95,
        )
        budget_velocity = next(
            item for item in budget["measurements"]
            if item["measurement_id"] == "trajectory-velocity-fit"
        )
        combined_half_width = max(float(value) for value in budget_velocity["combined_half_width"])
        true_velocity = [truth.velocity[0] * true_mpp, truth.velocity[1] * true_mpp]
        values = [float(value) for value in measured["value"]]
        error = max(abs(values[index] - true_velocity[index]) for index in range(2))
        if error <= statistical_half_width:
            statistical_coverage += 1
        if error <= combined_half_width:
            combined_coverage += 1
        widths_statistical.append(statistical_half_width)
        widths_combined.append(combined_half_width)

    # Correlated tracking error must inflate beyond the uncorrelated case.
    observations, _ = linear_track(noise_sigma_px=0.3, sample_count=12, dt=0.1, seed=seed)
    envelope = run_kernel(
        observations_to_csv(observations),
        analysis_id="budget-correlation",
        calibration={
            "reference_px": 100.0, "reference_m": 1.0,
            "origin_x": 0.0, "origin_y": 0.0,
        },
        use_rust=False,
    ).envelope
    independent = propagate_error_budget(envelope, tracking_position_uncertainty=1.0)
    correlated = propagate_error_budget(
        envelope,
        tracking_position_uncertainty=1.0,
        tracking_correlation_time_s=0.2,
    )
    independent_width = next(
        item for item in independent["measurements"]
        if item["measurement_id"] == "trajectory-velocity-fit"
    )["combined_half_width"]
    correlated_width = next(
        item for item in correlated["measurements"]
        if item["measurement_id"] == "trajectory-velocity-fit"
    )["combined_half_width"]

    statistical_rate = statistical_coverage / monte_carlo_trials
    combined_rate = combined_coverage / monte_carlo_trials
    checks = []
    checks.append({
        "name": "systematic_budget_monte_carlo_coverage",
        "passed": combined_rate >= 0.85,
        "coverage": combined_rate,
        "minimum": 0.85,
        "trials": monte_carlo_trials,
    })
    checks.append({
        "name": "systematic_budget_wider_than_statistical",
        "passed": all(
            combined >= statistical
            for combined, statistical in zip(widths_combined, widths_statistical)
        ),
        "mean_statistical_half_width": sum(widths_statistical) / len(widths_statistical),
        "mean_combined_half_width": sum(widths_combined) / len(widths_combined),
    })
    checks.append({
        "name": "correlated_tracking_inflates_budget",
        "passed": all(
            correlated_value >= independent_value
            for correlated_value, independent_value in zip(correlated_width, independent_width)
        ),
        "independent_half_width": independent_width,
        "correlated_half_width": correlated_width,
        "inferred_ar1_rho": correlated["inputs"]["inferred_tracking_ar1_rho"],
        "variance_inflation": correlated["inputs"]["tracking_variance_inflation"],
    })
    return {
        "nominal_calibration_sigma": calibration_sigma,
        "trials": monte_carlo_trials,
        "statistical_only_coverage": statistical_rate,
        "combined_budget_coverage": combined_rate,
        "mean_statistical_half_width": checks[1]["mean_statistical_half_width"],
        "mean_combined_half_width": checks[1]["mean_combined_half_width"],
        "checks": checks,
        "limitations": [
            "simulation injects only calibration scale error and Gaussian position noise",
            "coverage rate is empirical for a fixed noise level and sample design",
        ],
    }


def run_validation_corpus(*, use_rust: bool = True) -> dict[str, Any]:
    """Run the synthetic, perturbation, and uncertainty-budget validation corpus."""
    cases: list[dict[str, Any]] = []
    checks: list[dict[str, Any]] = []
    synthetic = build_report(use_rust=use_rust)
    for scenario in synthetic["scenarios"]:
        cases.append({
            "id": scenario["name"],
            "kind": "synthetic_track",
            "conditions": scenario["conditions"],
            "metrics": scenario["metrics"],
            "checks": scenario["checks"],
            "passed": all(check["passed"] for check in scenario["checks"]),
        })
    checks.append({
        "name": "synthetic_kinematic_scenarios",
        "passed": bool(synthetic["summary"]["passed"]),
        "details": synthetic["summary"],
    })

    with tempfile.TemporaryDirectory() as directory:
        root = Path(directory)
        for scenario in PERTURBATION_SCENARIOS:
            scenario_id = str(scenario["id"])
            truth = render_bouncing_ball_clip(
                root / f"{scenario_id}.avi",
                **scenario["settings"],
            )
            output = run_pipeline(
                truth["video"],
                method="bright_blob",
                output_dir=root / f"{scenario_id}.out",
                render=False,
                use_rust=use_rust,
                analysis_id=scenario_id,
            )
            track_report = compare_track_to_truth(
                truth["observations"], list(output.raw_tracks[0].points)
            )
            gravity_predicted = output.derived.get("gravity_px_s2_median")
            gravity_relative = _relative_error(gravity_predicted, truth["gravity_px_s2"])
            local_checks = [
                {
                    "name": "track_coverage",
                    "passed": track_report["coverage_of_truth"] >= scenario["min_coverage"],
                    "value": track_report["coverage_of_truth"],
                    "threshold": scenario["min_coverage"],
                },
                {
                    "name": "position_rmse",
                    "passed": (
                        track_report["position_rmse_px"] is not None
                        and track_report["position_rmse_px"] <= scenario["max_position_rmse_px"]
                    ),
                    "value": track_report["position_rmse_px"],
                    "threshold": scenario["max_position_rmse_px"],
                },
                {
                    "name": "gravity_recovery",
                    "passed": (
                        gravity_relative is not None
                        and gravity_relative <= scenario["max_gravity_relative_error"]
                    ),
                    "value": gravity_relative,
                    "threshold": scenario["max_gravity_relative_error"],
                },
            ]
            failed = [check for check in local_checks if not check["passed"]]
            cases.append({
                "id": scenario_id,
                "kind": "rendered_perturbation",
                "description": scenario["description"],
                "conditions": {
                    key: value
                    for key, value in truth.items()
                    if key in (
                        "width", "height", "fps", "frame_count", "gravity_px_s2",
                        "blur_sigma", "camera_motion_amplitude_px",
                        "camera_motion_frequency_hz", "occlusion_frame_count",
                    )
                },
                "track_comparison": {
                    key: value for key, value in track_report.items() if key != "matched"
                },
                "derived": output.derived,
                "checks": local_checks,
                "passed": not failed,
            })
            checks.append({
                "name": scenario_id,
                "passed": not failed,
                "failed_checks": [check["name"] for check in failed],
            })

    uncertainty = uncertainty_budget_validation()
    checks.extend(uncertainty["checks"])
    failed_checks = [check for check in checks if not check["passed"]]
    return {
        "schema_version": 1,
        "report_kind": "validation_corpus",
        "versions": runtime_versions(),
        "summary": {
            "case_count": len(cases),
            "checks_passed": len(checks) - len(failed_checks),
            "checks_total": len(checks),
            "failed_checks": failed_checks,
            "passed": not failed_checks,
        },
        "cases": cases,
        "synthetic_evaluation": {
            "summary": synthetic["summary"],
            "calibration_error_analysis": synthetic["calibration_error_analysis"],
        },
        "uncertainty_budget": uncertainty,
        "limitations": list(CORPUS_LIMITATIONS),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LensLab validation corpus")
    parser.add_argument("--output", help="write the JSON report to this path")
    parser.add_argument("--force-fallback", action="store_true", help="use the Python kernel fallback")
    arguments = parser.parse_args()
    report = run_validation_corpus(use_rust=not arguments.force_fallback)
    if arguments.output:
        output = Path(arguments.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    summary = report["summary"]
    print(
        f"Validation corpus: {summary['checks_passed']}/{summary['checks_total']} checks passed "
        f"across {summary['case_count']} cases"
    )
    for check in report["summary"]["failed_checks"]:
        print(f"FAILED {check['name']}")
    raise SystemExit(0 if summary["passed"] else 1)


if __name__ == "__main__":
    main()
