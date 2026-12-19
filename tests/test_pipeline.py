import json
import tempfile
import unittest
from pathlib import Path

from lenslab_pipeline import run_batch, run_pipeline
from lenslab_pipeline.render import bounce_frame_set, render_overlay
from lenslab_video import TrackingError, track_bright_blob


class PipelineTests(unittest.TestCase):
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
        import math

        gravity = 600.0
        dt = 1.0 / 20.0
        floor = 100.0
        apex_height = 27.0
        rebound_speed = math.sqrt(2.0 * gravity * apex_height)
        period = 2.0 * rebound_speed / gravity
        for index in range(80):
            frame = np.zeros((120, 160, 3), dtype=np.uint8)
            elapsed = (index * dt) % period
            y = floor - rebound_speed * elapsed + 0.5 * gravity * elapsed * elapsed
            cv2.circle(frame, (80, int(round(y))), 8, (255, 255, 255), -1)
            writer.write(frame)
        writer.release()
        return path

    def test_pipeline_produces_result_report_and_overlay(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            output = run_pipeline(video, method="bright_blob", output_dir=Path(directory) / "out")
            self.assertTrue(output.paths["result"].endswith("result.json"))
            self.assertTrue(output.paths["summary"].endswith("summary.txt"))
            result = json.loads(Path(output.paths["result"]).read_text())
            summary = Path(output.paths["summary"]).read_text()

        self.assertEqual(result["report_kind"], "pipeline")
        self.assertEqual(result["provider"], "opencv_bright_blob")
        self.assertIn("gravity:", summary)
        self.assertIn("limitations:", summary)
        derived = result["derived"]
        self.assertGreaterEqual(derived["confirmed_bounce_count"], 1)
        self.assertAlmostEqual(derived["gravity_px_s2_median"], 600.0, delta=120.0)
        self.assertAlmostEqual(derived["coefficient_of_restitution_median"], 1.0, delta=0.25)
        self.assertAlmostEqual(derived["bounce_interval_s_median"], 0.6, delta=0.12)
        self.assertGreaterEqual(derived["vertical_range_px"], 20.0)

    def test_pipeline_writes_an_overlay_video(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            output = run_pipeline(
                video, method="bright_blob", output_dir=Path(directory) / "out", render=True
            )
            self.assertIn("overlay", output.paths)
            self.assertGreater(Path(output.paths["overlay"]).stat().st_size, 0)

    def test_batch_aggregates_multiple_clips(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            batch = run_batch(
                [video, video],
                method="bright_blob",
                output_dir=Path(directory) / "batch",
                render=False,
            )
        self.assertEqual(batch["summary"]["clip_count"], 2)
        self.assertEqual(batch["summary"]["failed"], 0)
        self.assertGreater(batch["summary"]["confirmed_bounces_total"], 0)
        self.assertEqual(len(batch["clips"]), 2)

    def test_pipeline_calibration_adds_metric_estimates(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            output = run_pipeline(
                video,
                method="bright_blob",
                calibration={
                    "reference_px": 100.0,
                    "reference_m": 0.25,
                    "origin_x": 0.0,
                    "origin_y": 0.0,
                },
                output_dir=Path(directory) / "out",
                render=False,
            )
        derived = output.derived
        self.assertAlmostEqual(derived["meters_per_pixel"], 0.0025)
        self.assertAlmostEqual(derived["gravity_m_s2_median"], derived["gravity_px_s2_median"] * 0.0025)
        self.assertIn("peak_speed_m_s", derived)

    def test_auto_rejects_a_static_false_lock(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "static-bright.avi"
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (120, 80))
            if not writer.isOpened():
                self.skipTest("MJPG encoder unavailable")
            for _ in range(30):
                frame = np.zeros((80, 120, 3), dtype=np.uint8)
                cv2.circle(frame, (60, 40), 10, (255, 255, 255), -1)
                writer.write(frame)
            writer.release()
            with self.assertRaises(TrackingError):
                run_pipeline(path, method="auto", output_dir=Path(directory) / "out", render=False)

    def test_render_bounce_frames_and_summary_text(self):
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_bouncing_ball(directory)
            track = track_bright_blob(video)
            arcs = [
                {
                    "event_status": "confirmed",
                    "event_window_s": [track.points[10].timestamp_s, track.points[12].timestamp_s],
                }
            ]
            frames = bounce_frame_set(track, arcs)
            self.assertTrue(any(point.frame_index in frames for point in track.points))
            overlay = render_overlay(video, track, arcs, Path(directory) / "overlay.mp4")
            if overlay is not None:
                self.assertGreater(overlay.stat().st_size, 0)


if __name__ == "__main__":
    unittest.main()
