import json
import tempfile
import unittest
from pathlib import Path

from lenslab_pipeline import run_pipeline
from lenslab_video import TrackingError, track_bright_blobs_multi


def _write_video(path: Path, trajectories, frames: int = 60, size=(320, 120), fps: float = 20.0) -> Path:
    try:
        import cv2
        import numpy as np
    except ImportError:
        raise unittest.SkipTest("OpenCV/NumPy unavailable")
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, size)
    if not writer.isOpened():
        raise unittest.SkipTest("MJPG encoder unavailable")
    for index in range(frames):
        frame = np.zeros((size[1], size[0], 3), dtype=np.uint8)
        for x, y in trajectories(index):
            cv2.circle(frame, (int(round(x)), int(round(y))), 8, (255, 255, 255), -1)
        writer.write(frame)
    writer.release()
    return path


class MultiObjectTests(unittest.TestCase):
    def test_tracks_two_independent_objects(self):
        with tempfile.TemporaryDirectory() as directory:
            video = _write_video(
                Path(directory) / "two.avi",
                lambda index: [(20.0 + 3.0 * index, 40.0), (123.0 + 3.0 * index, 80.0)],
            )
            outcome = track_bright_blobs_multi(video)
            self.assertEqual(len(outcome.tracks), 2)
            for track in outcome.tracks:
                self.assertEqual(len(track.points), 60)
                self.assertEqual(track.points[0].frame_index, 0)
                self.assertEqual(track.points[-1].frame_index, 59)
            heights = sorted(
                sum(point.y_px for point in track.points) / len(track.points)
                for track in outcome.tracks
            )
            self.assertAlmostEqual(heights[0], 40.0, delta=2.0)
            self.assertAlmostEqual(heights[1], 80.0, delta=2.0)

    def test_pipeline_reports_per_object_results(self):
        with tempfile.TemporaryDirectory() as directory:
            video = _write_video(
                Path(directory) / "two.avi",
                lambda index: [(20.0 + 3.0 * index, 40.0), (123.0 + 3.0 * index, 80.0)],
            )
            output = run_pipeline(
                video,
                method="bright_blob",
                max_objects=2,
                output_dir=Path(directory) / "out",
                render=False,
            )
            result = json.loads(Path(output.paths["result"]).read_text())
            self.assertEqual(result["object_count"], 2)
            self.assertEqual(len(result["objects"]), 2)
            self.assertEqual([obj["track_index"] for obj in result["objects"]], [0, 1])
            for obj in result["objects"]:
                self.assertIn("derived", obj)
                self.assertIn("envelope", obj)
                self.assertIn("arcs", obj)
            self.assertEqual(result["derived"]["object_count"], 2)
            self.assertEqual(result["derived"]["tracked_points_total"], 120)
            self.assertIn("objects", result["derived"])
            self.assertEqual(
                result["objects"][0]["entity_ids"],
                ["object-0:track-1", "object-0:surface-1"],
            )
            self.assertEqual(
                result["objects"][1]["entity_ids"],
                ["object-1:track-1", "object-1:surface-1"],
            )
            for obj in result["objects"]:
                envelope = obj["envelope"]
                prefix = f"object-{obj['track_index']}:"
                observation_ids = {
                    item["id"] for item in envelope["world_model"]["observations"]
                }
                self.assertTrue(all(item.startswith(prefix) for item in observation_ids))
                for measurement in envelope["world_model"]["measurements"]:
                    self.assertTrue(all(item in observation_ids for item in measurement["evidence_ids"]))
                for event in envelope["world_model"]["event_hypotheses"]:
                    self.assertTrue(
                        all(item in observation_ids for item in event["evidence_observation_ids"])
                    )
            self.assertIn("track-0", output.paths)
            self.assertIn("track-1", output.paths)
            self.assertTrue(Path(output.paths["track-0"]).read_text().startswith("id,source_id"))
            self.assertIn("objects:", Path(output.paths["summary"]).read_text())
            self.assertIn("nearest-neighbour", " ".join(result["limitations"]))

    def test_auto_rejects_static_multi_tracks(self):
        with tempfile.TemporaryDirectory() as directory:
            video = _write_video(
                Path(directory) / "static.avi",
                lambda _index: [(60.0, 40.0), (200.0, 60.0)],
                frames=30,
            )
            with self.assertRaises(TrackingError):
                run_pipeline(
                    video,
                    method="auto",
                    max_objects=2,
                    output_dir=Path(directory) / "out",
                    render=False,
                )

    def test_crossing_objects_stay_separate_but_identity_is_not_guaranteed(self):
        with tempfile.TemporaryDirectory() as directory:
            # Two objects crossing on the same line: nearest-neighbour
            # association keeps two tracks, but identity through the crossing is
            # a heuristic, so this test asserts the tracks and the documented
            # limitation rather than a particular assignment.
            video = _write_video(
                Path(directory) / "cross.avi",
                lambda index: [
                    (20.0 + 4.0 * index, 60.0),
                    (300.0 - 4.0 * index, 60.0),
                ],
            )
            outcome = track_bright_blobs_multi(video)
            self.assertEqual(len(outcome.tracks), 2)
            # The two blobs merge into one detection while they overlap, so each
            # track loses a few frames; association bridges the gap.
            self.assertGreaterEqual(min(len(track.points) for track in outcome.tracks), 50)
            self.assertGreaterEqual(sum(len(track.points) for track in outcome.tracks), 110)
            for track in outcome.tracks:
                mean_y = sum(point.y_px for point in track.points) / len(track.points)
                self.assertAlmostEqual(mean_y, 60.0, delta=2.0)
            from lenslab_pipeline.pipeline import LIMITATIONS

            self.assertTrue(any("swap identities" in item for item in LIMITATIONS))


if __name__ == "__main__":
    unittest.main()
