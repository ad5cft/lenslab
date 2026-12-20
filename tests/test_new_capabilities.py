"""Tests for additional perception and measurement capabilities."""

import json
import tempfile
import unittest
from pathlib import Path

from lenslab_api.kernel import KernelError, parse_csv, run_kernel
from lenslab_api.service import observations_to_csv
from lenslab_video import opencv_tracker_available, track_opencv_tracker


class KernelBridgeHygieneTests(unittest.TestCase):
    def test_use_rust_false_forces_python_fallback(self):
        csv_text = (
            "id,source_id,timestamp_s,x_px,y_px\n"
            "a,c,0,0,0\nb,c,1,2,3\nc,c,2,4,6\nd,c,3,6,9\n"
        )
        invocation = run_kernel(csv_text, analysis_id="fallback", use_rust=False)
        self.assertEqual(invocation.backend, "python_fallback")
        self.assertEqual(invocation.envelope["schema_version"], 3)

    def test_parse_csv_rejects_non_finite_and_duplicate_ids(self):
        with self.assertRaises(KernelError):
            parse_csv("id,source_id,timestamp_s,x_px,y_px\na,c,0,nan,0\nb,c,1,1,1\n")
        with self.assertRaises(KernelError):
            parse_csv("id,source_id,timestamp_s,x_px,y_px\na,c,0,0,0\na,c,1,1,1\n")
        with self.assertRaises(KernelError):
            parse_csv("id,source_id,timestamp_s,x_px,y_px\n,c,0,0,0\nb,c,1,1,1\n")
        with self.assertRaises(KernelError):
            parse_csv(
                "id,source_id,timestamp_s,x_px,y_px,perception_score,perception_score_metric,perception_provider\n"
                "a,c,0,0,0,nan,metric,provider\nb,c,1,1,1,,,\n"
            )

    def test_observations_to_csv_rejects_incomplete_perception_score(self):
        with self.assertRaises(KernelError):
            observations_to_csv([
                {
                    "id": "a", "source_id": "c", "timestamp_s": 0.0,
                    "coordinates": [0.0, 0.0],
                    "perception_score": {"value": 1.0},
                },
                {
                    "id": "b", "source_id": "c", "timestamp_s": 1.0,
                    "coordinates": [1.0, 1.0],
                },
            ])


class OpenCvTrackerTests(unittest.TestCase):
    def make_video(self, directory: str) -> Path:
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        path = Path(directory) / "moving-target.avi"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 10.0, (160, 100))
        if not writer.isOpened():
            self.skipTest("MJPG encoder unavailable")
        for index in range(12):
            frame = np.zeros((100, 160, 3), dtype=np.uint8)
            center_x = 30 + index * 4
            cv2.circle(frame, (center_x, 50), 8, (20, 210, 245), -1)
            cv2.line(frame, (center_x - 3, 47), (center_x + 4, 47), (255, 255, 255), 2)
            cv2.circle(frame, (center_x + 2, 53), 1, (0, 0, 0), -1)
            writer.write(frame)
        writer.release()
        return path

    def test_mil_tracker_follows_textured_target_and_labels_provider(self):
        if not opencv_tracker_available("mil"):
            self.skipTest("OpenCV MIL tracker unavailable")
        with tempfile.TemporaryDirectory() as directory:
            video = self.make_video(directory)
            result = track_opencv_tracker(video, (22, 42, 16, 16), method="mil")
        self.assertGreaterEqual(len(result.points), 10)
        self.assertEqual(result.points[0].score_provider, "opencv_mil_tracker")
        self.assertEqual(result.points[-1].score_metric, "opencv_tracker_update_ok")
        xs = [point.x_px for point in result.points]
        self.assertGreater(xs[-1], xs[0])

    def test_unknown_tracker_method_is_rejected(self):
        with self.assertRaises(Exception):
            track_opencv_tracker("missing.avi", (0, 0, 10, 10), method="nope")


class CameraCompensationTests(unittest.TestCase):
    def test_motion_provider_compensates_translation_pan(self):
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        from lenslab_video import track_motion_blobs

        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "pan.avi"
            width, height = 200, 120
            writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 20.0, (width, height))
            if not writer.isOpened():
                self.skipTest("MJPG encoder unavailable")
            rng = np.random.default_rng(1)
            background = rng.integers(0, 70, size=(height, width + 80, 3), dtype=np.uint8)
            background = cv2.GaussianBlur(background, (5, 5), 0)
            for index in range(45):
                offset = 50 - index if 50 - index >= 0 else 0
                frame = background[:, offset:offset + width].copy()
                cv2.circle(frame, (100, int(30 + index * 1.3)), 7, (250, 250, 250), -1)
                writer.write(frame)
            writer.release()
            result = track_motion_blobs(
                path, min_area=20, max_area=2000, min_fill=0.3, history=50,
                compensate_camera=True,
            )
            self.assertGreater(len(result.points), 30)
            self.assertTrue(any("camera motion compensation" in warning for warning in result.warnings))
            xs = [point.x_px for point in result.points]
            self.assertLess(max(xs) - min(xs), 6.0)
            ys = [point.y_px for point in result.points]
            self.assertGreater(ys[-1] - ys[0], 35.0)
            with self.assertRaisesRegex(Exception, "compensate_camera"):
                track_motion_blobs("missing.avi", compensate_camera="yes")
            with self.assertRaisesRegex(Exception, "camera_motion_min_response"):
                track_motion_blobs("missing.avi", camera_motion_min_response=2.0)


class ChannelFiniteTests(unittest.TestCase):
    def test_no_matches_returns_null_skew_not_nan(self):
        import json

        from lenslab_video.channels import align_channels

        aligned = align_channels([0.0, 1.0], [{"timestamp_s": 100.0, "value": 1.0}], max_skew_s=0.01)
        payload = aligned.to_dict()
        json.dumps(payload, allow_nan=False)
        self.assertIsNone(payload["median_skew_s"])
        self.assertIsNone(payload["skew_rms_s"])
        self.assertEqual(payload["matched_samples"], 0)


class WorldViewPartitionTests(unittest.TestCase):
    def test_multiple_event_windows_do_not_duplicate_observations(self):
        from lenslab_api.world import build_world_view

        envelope = {
            "schema_version": 3,
            "analysis_id": "multi-event",
            "world_model": {
                "observations": [
                    {"id": f"f{i}", "timestamp_s": round(i * 0.1, 3)}
                    for i in range(10)
                ],
                "entities": [],
                "calibrations": [],
                "measurements": [],
                "relationships": [],
                "event_hypotheses": [
                    {
                        "id": "e1", "event_type": "bounce",
                        "start_time_s": 0.2, "end_time_s": 0.3,
                        "event_status": "confirmed", "evidence_observation_ids": ["f2", "f3"],
                    },
                    {
                        "id": "e2", "event_type": "bounce",
                        "start_time_s": 0.6, "end_time_s": 0.7,
                        "event_status": "provisional", "evidence_observation_ids": ["f6", "f7"],
                    },
                ],
            },
        }
        view = build_world_view(envelope)
        seen: list[str] = []
        for segment in view["segments"]:
            seen.extend(segment["observation_ids"])
        self.assertEqual(sorted(seen), [f"f{i}" for i in range(10)])
        self.assertEqual(len(seen), len(set(seen)))


class PipelineCapabilityTests(unittest.TestCase):
    def make_video(self, directory: str) -> Path:
        try:
            import cv2
            import numpy as np
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        path = Path(directory) / "pipeline.avi"
        writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 20.0, (160, 120))
        if not writer.isOpened():
            self.skipTest("MJPG encoder unavailable")
        for index in range(40):
            frame = np.zeros((120, 160, 3), dtype=np.uint8)
            cv2.circle(frame, (80, 25 + 2 * index), 8, (255, 255, 255), -1)
            writer.write(frame)
        writer.release()
        return path

    def test_pipeline_propagates_analysis_id_and_writes_track_csv(self):
        from lenslab_pipeline import run_pipeline

        with tempfile.TemporaryDirectory() as directory:
            video = self.make_video(directory)
            output = run_pipeline(
                video,
                method="bright_blob",
                analysis_id="custom-analysis",
                output_dir=Path(directory) / "out",
                render=False,
            )
            self.assertEqual(output.envelope["analysis_id"], "custom-analysis")
            result = json.loads(Path(output.paths["result"]).read_text())
            self.assertEqual(result["analysis_id"], "custom-analysis")
            self.assertIn("track", output.paths)
            self.assertTrue(Path(output.paths["track"]).is_file())
            self.assertIn("paths", result)

    def test_pipeline_can_use_mil_provider_with_bbox(self):
        if not opencv_tracker_available("mil"):
            self.skipTest("OpenCV MIL tracker unavailable")
        from lenslab_pipeline import run_pipeline

        with tempfile.TemporaryDirectory() as directory:
            video = self.make_video(directory)
            output = run_pipeline(
                video,
                method="mil",
                bbox=(70, 15, 20, 20),
                analysis_id="mil-pipeline",
                output_dir=Path(directory) / "out",
                render=False,
            )
            self.assertEqual(output.provider, "opencv_mil_tracker")
            self.assertGreater(len(output.tracks), 0)


if __name__ == "__main__":
    unittest.main()
