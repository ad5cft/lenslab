"""Committed report artifact for prospective experiment-planning validation."""

from __future__ import annotations

import argparse
import json
from pathlib import Path
from typing import Any

from lenslab_analysis.experiment import run_prospective_validation

from .versions import runtime_versions


def build_experiment_validation_report(
    *, trials: int = 200, seed: int = 11, budget: int = 2
) -> dict[str, Any]:
    runs = {
        model: run_prospective_validation(
            model=model, trials=trials, budget=budget, seed=seed
        )
        for model in ("linear", "quadratic")
    }
    failed = [
        f"{model}:{check['name']}"
        for model, report in runs.items()
        for check in report["checks"]
        if not check["passed"]
    ]
    return {
        "schema_version": 1,
        "report_kind": "experiment_planning_validation_suite",
        "versions": runtime_versions(),
        "trials": trials,
        "seed": seed,
        "budget": budget,
        "summary": {
            "models": list(runs),
            "checks_passed": sum(
                1 for report in runs.values() for check in report["checks"] if check["passed"]
            ),
            "checks_total": sum(len(report["checks"]) for report in runs.values()),
            "failed_checks": failed,
            "passed": not failed,
        },
        "runs": runs,
        "limitations": [
            "validation is in-silico under correctly specified linear/quadratic models with independent Gaussian noise",
            "planned designs use the same candidate grid as random baselines; costs and implementation constraints are not modeled",
            "recommended sampling times are design suggestions, not established scientific conclusions",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Build experiment-planning validation report")
    parser.add_argument("--output", help="write the JSON report to this path")
    parser.add_argument("--trials", type=int, default=200)
    parser.add_argument("--seed", type=int, default=11)
    arguments = parser.parse_args()
    report = build_experiment_validation_report(trials=max(5, arguments.trials), seed=arguments.seed)
    if arguments.output:
        output = Path(arguments.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    summary = report["summary"]
    print(
        f"Experiment-planning validation: {summary['checks_passed']}/{summary['checks_total']} "
        f"checks passed"
    )
    for failure in summary["failed_checks"]:
        print(f"FAILED {failure}")
    raise SystemExit(0 if summary["passed"] else 1)


if __name__ == "__main__":
    main()
