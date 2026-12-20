"""Prospective cross-modal experiment (Stage 5 exit-gate evidence).

Generates synthetic bounce clips with known truth plus a synchronized channel
pulse at the true impact time. Measures event-time error from video alone
versus video+channel fusion against the reference. A second conflict scenario
moves the channel pulse away from the video event and verifies fusion reports
disagreement instead of concealing it.
"""

from __future__ import annotations

import argparse
import json
import math
import random
from pathlib import Path
from typing import Any

from lenslab_analysis.fusion import fuse_events
from lenslab_api.kernel import run_kernel
from lenslab_api.service import observations_to_csv

from .scenarios import bounce_track
from .versions import runtime_versions

FUSION_LIMITATIONS = [
    "the synthetic channel pulse is an idealized onset, not real acoustic propagation",
    "temporal association is not proof that the channel and video measure the same physical event",
    "fused timing is a descriptive combination of matched onset time and alignment uncertainty",
    "conflict detection surfaces disagreement but cannot by itself decide which source is correct",
]


def _pulse_series(
    *,
    center_s: float,
    duration_s: float = 1.5,
    step_s: float = 0.01,
    pulse_width_s: float = 0.015,
    noise_sigma: float = 0.01,
    seed: int = 0,
) -> list[dict[str, float]]:
    rng = random.Random(seed)
    count = int(round(duration_s / step_s)) + 1
    series: list[dict[str, float]] = []
    for index in range(count):
        timestamp = round(index * step_s, 6)
        pulse = 0.85 * math.exp(-0.5 * ((timestamp - center_s) / pulse_width_s) ** 2)
        value = max(0.0, 0.04 + pulse + rng.gauss(0.0, noise_sigma))
        series.append({"timestamp_s": timestamp, "value": value})
    return series


def _event_association(report: dict[str, Any]) -> dict[str, Any] | None:
    associations = report.get("event_associations", [])
    return associations[0] if associations else None


def run_cross_modal_experiment(*, trials: int = 8, seed: int = 5, use_rust: bool = False) -> dict[str, Any]:
    """Measure video-only vs fused event timing and verify conflict exposure."""
    runs: list[dict[str, Any]] = []
    video_errors: list[float] = []
    fused_errors: list[float] = []
    corroborated_count = 0
    for trial in range(trials):
        observations, truth = bounce_track(
            bounce_time=0.7,
            noise_sigma_px=0.3,
            sample_count=18,
            dt=0.05,
            seed=seed * 100 + trial,
        )
        envelope = run_kernel(
            observations_to_csv(observations),
            analysis_id=f"fusion-exp-{trial}",
            use_rust=use_rust,
        ).envelope
        series = _pulse_series(
            center_s=float(truth.bounce_time),
            seed=seed * 100 + trial,
        )
        report = fuse_events(
            envelope,
            series,
            name="synthetic_pulse",
            tolerance_s=0.1,
            max_skew_s=0.05,
            min_onset_separation_s=0.05,
        )
        association = _event_association(report)
        assert association is not None
        video_time = float(association["center_s"])
        fused_time = float(association["fused_event_time_s"])
        video_error = abs(video_time - float(truth.bounce_time))
        fused_error = abs(fused_time - float(truth.bounce_time))
        video_errors.append(video_error)
        fused_errors.append(fused_error)
        if association["status"] == "corroborated":
            corroborated_count += 1
        runs.append({
            "trial": trial,
            "truth_bounce_time_s": truth.bounce_time,
            "video_window_s": association["window_s"],
            "video_only_time_s": video_time,
            "video_only_abs_error_s": video_error,
            "fused_time_s": fused_time,
            "fused_abs_error_s": fused_error,
            "association_status": association["status"],
            "detected_onset_count": report["summary"]["channel_onset_count"],
            "conflict_count": report["summary"]["conflict_count"],
        })

    # Conflict scenario: channel onset happens far from the video bounce window.
    observations, truth = bounce_track(
        bounce_time=0.7, noise_sigma_px=0.3, sample_count=18, dt=0.05, seed=seed
    )
    envelope = run_kernel(
        observations_to_csv(observations), analysis_id="fusion-conflict", use_rust=use_rust
    ).envelope
    conflict_series = _pulse_series(center_s=0.7 + 0.35, seed=seed)
    conflict_report = fuse_events(
        envelope,
        conflict_series,
        name="shifted_pulse",
        tolerance_s=0.08,
        max_skew_s=0.05,
    )

    mean_video_error = sum(video_errors) / len(video_errors)
    mean_fused_error = sum(fused_errors) / len(fused_errors)
    checks = [
        {
            "name": "fusion_corroborates_true_event",
            "passed": corroborated_count == trials,
            "corroborated": corroborated_count,
            "trials": trials,
        },
        {
            "name": "fusion_reduces_event_time_error",
            "passed": mean_fused_error < mean_video_error,
            "video_mean_abs_error_s": mean_video_error,
            "fused_mean_abs_error_s": mean_fused_error,
            "improvement_fraction": (
                (mean_video_error - mean_fused_error) / mean_video_error
                if mean_video_error > 0 else None
            ),
        },
        {
            "name": "fusion_exposes_conflict",
            "passed": conflict_report["summary"]["conflict_count"] >= 2,
            "conflict_count": conflict_report["summary"]["conflict_count"],
            "conflict_kinds": sorted({item["kind"] for item in conflict_report["conflicts"]}),
            "corroborated_events": conflict_report["summary"]["corroborated_events"],
        },
    ]
    failed = [check for check in checks if not check["passed"]]
    return {
        "schema_version": 1,
        "report_kind": "cross_modal_fusion_experiment",
        "versions": runtime_versions(),
        "method": (
            "Synthetic bounce tracks with Gaussian position noise; a synchronized "
            "channel pulse is centered on the true bounce time. Video-only event time "
            "is the kernel bounce-window midpoint; fused time uses matched channel "
            "onsets. Conflict scenario offsets the channel pulse by +0.35 s."
        ),
        "summary": {
            "trials": trials,
            "checks_passed": len(checks) - len(failed),
            "checks_total": len(checks),
            "failed_checks": failed,
            "passed": not failed,
            "video_mean_abs_error_s": mean_video_error,
            "fused_mean_abs_error_s": mean_fused_error,
        },
        "checks": checks,
        "runs": runs,
        "conflict_scenario": {
            "summary": conflict_report["summary"],
            "conflicts": conflict_report["conflicts"],
            "event_associations": conflict_report["event_associations"],
            "onsets": conflict_report["onsets"],
        },
        "limitations": list(FUSION_LIMITATIONS),
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Run LensLab cross-modal fusion experiment")
    parser.add_argument("--output", help="write the JSON report to this path")
    parser.add_argument("--trials", type=int, default=8)
    parser.add_argument("--force-fallback", action="store_true")
    arguments = parser.parse_args()
    report = run_cross_modal_experiment(
        trials=max(1, arguments.trials), use_rust=not arguments.force_fallback
    )
    if arguments.output:
        output = Path(arguments.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    summary = report["summary"]
    print(
        f"Cross-modal fusion experiment: {summary['checks_passed']}/{summary['checks_total']} "
        f"checks passed; video error {summary['video_mean_abs_error_s']:.4f}s -> "
        f"fused {summary['fused_mean_abs_error_s']:.4f}s"
    )
    for failure in summary["failed_checks"]:
        print(f"FAILED {failure['name']}")
    raise SystemExit(0 if summary["passed"] else 1)


if __name__ == "__main__":
    main()
