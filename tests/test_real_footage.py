import json
import tempfile
import unittest
from pathlib import Path

from lenslab_eval.real_footage import (
    DEFAULT_MAX_JITTER_CV,
    DEFAULT_MIN_TRACK_FRACTION,
    build_real_footage_report,
    run_real_footage_benchmark,
    segment_track_at_apexes,
    vertical_direction_changes,
)


class VerticalDirectionTests(unittest.TestCase):
    def test_counts_reversals_but_ignores_jitter(self):
        class Point:
            def __init__(self, y):
                self.y_px = y

        rising_then_falling = [Point(y) for y in [0, 10, 20, 30, 40, 30, 20, 10, 0, -10, -20]]
        self.assertGreaterEqual(vertical_direction_changes(rising_then_falling), 1)
        jitter = [Point(y) for y in [0, 10, 9.9, 10.1, 20, 19.9, 20.1, 30, 29.9]]
        self.assertEqual(vertical_direction_changes(jitter), 0)
        self.assertEqual(vertical_direction_changes([Point(1.0), Point(2.0)]), 0)


class RealFootageBenchmarkTests(unittest.TestCase):
    def make_bouncing_ball(self, directory: str) -> Path:
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        path = Path(directory) / "bouncing-ball.avi"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 20.0, (160, 120))
        if not writer.isOpened():
            self.skipTest("MJPG encoder unavailable")
        gravity = 600.0
        dt = 1.0 / 20.0
        floor = 100.0
        y = 73.0
        velocity = 0.0
        for _ in range(80):
            frame = np.zeros((120, 160, 3), dtype=np.uint8)
            cv2.circle(frame, (80, int(round(y))), 8, (255, 255, 255), -1)
            writer.write(frame)
            y += velocity * dt
            velocity += gravity * dt
            if y >= floor and velocity > 0.0:
                y = floor
                velocity = -velocity
        writer.release()
        return path

    def test_pipeline_report_passes_on_bouncing_ball_video(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            report = run_real_footage_benchmark(video, use_rust=False)
        summary = report["summary"]
        self.assertTrue(summary["passed"], json.dumps(summary["failed_checks"], indent=2))
        self.assertEqual(report["report_kind"], "real_footage_smoke")
        self.assertEqual(report["kernel_backend"], "python_fallback")
        self.assertEqual(report["source"]["filename"], "bouncing-ball.avi")
        self.assertIsNotNone(report["event"])
        self.assertEqual(report["event"]["event_type"], "bounce")
        self.assertIsNotNone(report["bounce_measurement"])
        self.assertEqual(report["tracking"]["provider"], "opencv_bright_blob")
        self.assertEqual(report["tracking"]["time_basis"], "decoder_presentation_timestamp")
        self.assertIn("no independent ground truth", " ".join(report["limitations"]))

    def test_arc_segmentation_finds_one_bounce_per_arc(self):
        class Point:
            def __init__(self, index, y):
                self.frame_index = index
                self.timestamp_s = index / 20.0
                self.x_px = 80.0
                self.y_px = y
                self.match_score = 0.7
                self.score_metric = "bright_blob_fill_fraction"
                self.score_provider = "opencv_bright_blob"

        import math

        points = [
            Point(index, 60.0 - 40.0 * math.cos(2.0 * math.pi * index / 40.0))
            for index in range(80)
        ]
        segments = segment_track_at_apexes(points)
        self.assertEqual(len(segments), 2)
        self.assertEqual(segments[0][0].frame_index, 0)
        self.assertEqual(segments[-1][-1].frame_index, 79)

    def test_segmented_benchmark_confirms_arc_bounces(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            report = run_real_footage_benchmark(video, use_rust=False, segment_arcs=True)
        summary = report["summary"]
        self.assertTrue(summary["passed"], json.dumps(summary["failed_checks"], indent=2))
        self.assertGreaterEqual(report["confirmed_arc_bounces"], 1)
        self.assertIsNotNone(report["best_arc"])
        self.assertEqual(report["best_arc"]["event_status"], "confirmed")
        self.assertIsNone(report["event"])
        self.assertIsNone(report["bounce_measurement"])
        self.assertEqual(report["segment_arcs"], True)

    def make_constant_motion_video(self, directory: str) -> Path:
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        path = Path(directory) / "constant-motion.avi"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 20.0, (240, 80))
        if not writer.isOpened():
            self.skipTest("MJPG encoder unavailable")
        background = np.full((80, 240, 3), 25, dtype=np.uint8)
        for index in range(40):
            frame = background.copy()
            cv2.circle(frame, (20 + 2 * index, 40), 8, (240, 240, 240), -1)
            writer.write(frame)
        writer.release()
        return path

    def test_motion_method_runs_promptless_benchmark(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_constant_motion_video(directory)
            report = run_real_footage_benchmark(video, use_rust=False, method="motion")
        self.assertEqual(report["tracking"]["method"], "motion")
        self.assertEqual(report["tracking"]["provider"], "opencv_mog2_motion")
        self.assertGreater(report["tracking"]["point_count"], 20)
        self.assertTrue(report["summary"]["passed"], json.dumps(report["summary"]["failed_checks"], indent=2))

    def test_motion_method_reports_coverage_failure_when_target_pauses(self):
        # Background subtraction cannot see an object that is momentarily
        # stationary, so a bouncing ball (which pauses at its apex) legitimately
        # fails the coverage check. That limitation must be visible, not hidden.
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            report = run_real_footage_benchmark(video, use_rust=False, method="motion")
        self.assertFalse(report["summary"]["passed"])
        failed = {check["name"] for check in report["summary"]["failed_checks"]}
        self.assertIn("track_coverage", failed)

    def test_unknown_method_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            with self.assertRaises(ValueError):
                run_real_footage_benchmark(video, use_rust=False, method="nope")

    def test_summary_aggregates_multiple_clips(self):
        with tempfile.TemporaryDirectory() as directory:
            first = self.make_bouncing_ball(directory)
            second = Path(directory) / "copy.avi"
            second.write_bytes(first.read_bytes())
            report = build_real_footage_report([first, second], use_rust=False)
        self.assertEqual(report["summary"]["clip_count"], 2)
        self.assertTrue(report["summary"]["passed"])
        self.assertEqual(len(report["clips"]), 2)

    def test_undecodable_video_raises_probe_error(self):
        with tempfile.TemporaryDirectory() as directory:
            bad = Path(directory) / "not-a-video.avi"
            bad.write_bytes(b"not a video")
            with self.assertRaises(Exception):
                run_real_footage_benchmark(bad, use_rust=False)

    def test_thresholds_are_recorded(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            report = run_real_footage_benchmark(video, use_rust=False)
        self.assertEqual(report["thresholds"]["min_track_fraction"], DEFAULT_MIN_TRACK_FRACTION)
        self.assertEqual(report["thresholds"]["max_jitter_cv"], DEFAULT_MAX_JITTER_CV)


if __name__ == "__main__":
    unittest.main()
