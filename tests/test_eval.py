"""Tests for the synthetic evaluation harness and interval coverage."""

import unittest

from lenslab_api.kernel import _Linear, _t_critical_two_sided, python_fallback
from lenslab_api.service import observations_to_csv
from lenslab_eval.metrics import coverage_summary, error_summary, vector_error_summary
from lenslab_eval.report import build_report
from lenslab_eval.scenarios import (
    ballistic_track,
    bounce_track,
    calibration_error_analysis,
    linear_track,
)


class MetricTests(unittest.TestCase):
    def test_error_summary_is_exact_on_known_errors(self):
        summary = error_summary([1.0, -1.0, 2.0, 0.0])
        self.assertEqual(summary["count"], 4.0)
        self.assertAlmostEqual(summary["bias"], 0.5)
        self.assertAlmostEqual(summary["mae"], 1.0)
        self.assertAlmostEqual(summary["rmse"], (1.5) ** 0.5)
        self.assertEqual(summary["max_abs"], 2.0)
        self.assertEqual(summary["p50_abs"], 1.0)

    def test_vector_error_summary_reports_coverage(self):
        summary = vector_error_summary([1.0, 2.0], [1.1, 2.5], [0.2, 0.2])
        self.assertEqual(summary["covered"], [True, False])
        self.assertFalse(summary["all_components_covered"])
        self.assertLess(summary["magnitude_error"], 0.0)
        with self.assertRaises(ValueError):
            vector_error_summary([1.0], [1.0, 2.0])

    def test_coverage_summary_handles_empty_and_values(self):
        self.assertIsNone(coverage_summary([])["coverage"])
        self.assertEqual(coverage_summary([True, True, False, True])["coverage"], 0.75)


class KernelAccuracyTests(unittest.TestCase):
    def test_linear_noise_free_recovery(self):
        observations, truth = linear_track(noise_sigma_px=0.0)
        envelope = python_fallback(
            observations_to_csv(observations), analysis_id="linear-check"
        )
        velocity = envelope["world_model"]["measurements"][0]
        self.assertAlmostEqual(velocity["value"][0], truth.velocity[0], places=6)
        self.assertAlmostEqual(velocity["value"][1], truth.velocity[1], places=6)
        self.assertIsNotNone(velocity["uncertainty"])
        self.assertEqual(velocity["uncertainty_status"]["status"], "quantified")

    def test_ballistic_acceleration_and_classification(self):
        observations, truth = ballistic_track(noise_sigma_px=0.0)
        envelope = python_fallback(
            observations_to_csv(observations), analysis_id="ballistic-check"
        )
        acceleration = next(
            item for item in envelope["world_model"]["measurements"]
            if item["id"] == "quadratic-acceleration"
        )
        self.assertAlmostEqual(acceleration["value"][1], truth.acceleration[1], places=4)
        self.assertAlmostEqual(acceleration["value"][0], 0.0, places=4)
        self.assertTrue(any("ballistic_parabola" in item for item in acceleration["limitations"]))
        self.assertTrue(any("constant_acceleration" not in item or "classification: ballistic" in item for item in acceleration["limitations"]))

    def test_bounce_jump_matches_truth_within_tolerance(self):
        observations, truth = bounce_track(noise_sigma_px=0.0)
        envelope = python_fallback(
            observations_to_csv(observations), analysis_id="bounce-check"
        )
        bounce = next(
            item for item in envelope["world_model"]["measurements"]
            if item["id"] == "bounce-velocity-change"
        )
        self.assertEqual(bounce["event_status"], "confirmed")
        self.assertAlmostEqual(bounce["value"][1], truth.velocity_jump_y, delta=5.0)
        self.assertEqual(envelope["world_model"]["event_hypotheses"][0]["event_type"], "bounce")

    def test_interval_coverage_matches_nominal_level(self):
        """Monte Carlo check that 95% intervals cover ~95% of true slopes."""
        import random

        rng = random.Random(42)
        truth_velocity = 40.0
        covered = 0
        trials = 300
        for _ in range(trials):
            times = [0.1 * index for index in range(12)]
            values = [
                truth_velocity * t + rng.gauss(0.0, 1.0) for t in times
            ]
            fit = _Linear(times, values)
            critical = _t_critical_two_sided(0.05, fit.df)
            half_width = critical * fit.slope_se()
            if abs(fit.slope - truth_velocity) <= half_width:
                covered += 1
        coverage = covered / trials
        self.assertGreater(coverage, 0.88, f"coverage {coverage:.3f} too low")
        self.assertLess(coverage, 0.99, f"coverage {coverage:.3f} suspiciously high")

    def test_calibration_error_analysis_is_linear(self):
        analysis = calibration_error_analysis(reference_error_fraction=0.05)
        self.assertAlmostEqual(analysis["relative_velocity_error"], 0.05, places=9)
        self.assertAlmostEqual(
            analysis["absolute_velocity_error_m_s"],
            0.05 * analysis["true_velocity_m_s"],
            places=9,
        )


class ReportTests(unittest.TestCase):
    def test_report_builds_and_passes_with_fallback(self):
        report = build_report(use_rust=False, seeds_per_scenario=2)
        self.assertEqual(report["kernel_backend"], "python_fallback")
        summary = report["summary"]
        self.assertTrue(summary["passed"], summary["failed_checks"])
        self.assertEqual(summary["checks_total"], summary["checks_passed"])
        self.assertGreaterEqual(summary["scenario_count"], 10)
        self.assertIsNotNone(summary["interval_coverage"]["coverage"])
        self.assertIn("calibration_error_analysis", report)
        self.assertTrue(report["limitations"])


if __name__ == "__main__":
    unittest.main()
