"""Workflow tests for async Video Lab jobs, context estimates and the common evidence contract."""

from __future__ import annotations

import io
import math
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

from lenslab_domains import analyze_domain
from lenslab_evidence import (
    COMMON_EVIDENCE_CONTRACT,
    attach_common_evidence,
    project_common_evidence,
    validate_common_evidence,
)
from lenslab_pipeline.video_lab import analyze_video_lab

try:
    from fastapi.testclient import TestClient
except Exception:  # pragma: no cover
    TestClient = None


def _write_delayed_ball(path: Path, *, frames: int = 40, width: int = 200, height: int = 150, fps: float = 20.0):
    import cv2
    import numpy as np

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (width, height))
    if not writer.isOpened():
        return False
    start_frame = 10
    for index in range(frames):
        frame = np.full((height, width, 3), (15, 15, 15), dtype=np.uint8)
        if index >= start_frame:
            local = (index - start_frame) / fps
            y = 20 + 80 * abs(math.sin(2.0 * math.pi * 1.2 * local))
            cv2.circle(frame, (100, int(round(y))), 10, (240, 240, 240), -1)
        writer.write(frame)
    writer.release()
    return True


def _write_scene_cut_ball(path: Path, *, frames: int = 60, width: int = 180, height: int = 120, fps: float = 20.0):
    import cv2
    import numpy as np

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (width, height))
    if not writer.isOpened():
        return False
    for index in range(frames):
        if index < 35:
            frame = np.full((height, width, 3), (10, 10, 10), dtype=np.uint8)
            y = 20 + 70 * abs(math.sin(2.0 * math.pi * 0.9 * index / fps))
            cv2.circle(frame, (90, int(round(y))), 9, (235, 235, 235), -1)
        else:
            frame = np.full((height, width, 3), (225, 225, 225), dtype=np.uint8)
        writer.write(frame)
    writer.release()
    return True


def _write_large_plant(path: Path, *, frames: int = 48, width: int = 240, height: int = 180, fps: float = 4.0):
    import cv2
    import numpy as np

    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), fps, (width, height))
    if not writer.isOpened():
        return False
    for index in range(frames):
        t = index / fps
        frame = np.zeros((height, width, 3), dtype=np.uint8)
        frame[int(height * 0.72):, :] = (35, 55, 85)
        radius = 18.0 * math.exp(0.025 * t)
        cv2.ellipse(frame, (120, 70), (int(radius * 1.2), int(radius)), 20, 0, 360, (40, 170, 55), -1)
        writer.write(frame)
    writer.release()
    return True


class VideoLabWorkflowTests(unittest.TestCase):
    def test_mass_not_supplied_reports_indeterminate_momentum_and_energy(self):
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "delay.avi"
            if not _write_delayed_ball(video):
                self.skipTest("MJPG encoder unavailable")
            result = analyze_video_lab(
                video,
                (88, 18, 24, 24),
                mode="motion",
                start_time_s=0.5,
                parameters={"processing_max_dim": 200},
            )
        measured = {item["id"]: item for item in result["measurements"]}
        self.assertIsNone(measured["peak-momentum"]["value"])
        self.assertEqual(measured["peak-momentum"]["status"], "indeterminate")
        self.assertIsNone(measured["peak-kinetic-energy"]["value"])
        self.assertEqual(result["provenance"]["parameter_origins"]["mass_kg"], "unidentifiable")
        self.assertFalse(any(chart["id"] in ("momentum", "energy") for chart in result["charts"]))
        self.assertTrue(any("mass not supplied" in warning for warning in result["warnings"]))
        self.assertGreaterEqual(result["path"][0][0], 0.49)
        self.assertEqual(result["tracking"]["start_time_s"], 0.5)
        self.assertEqual(result["tracking"]["processing_max_dim"], 200)

    def test_scene_cut_stops_motion_tracking_and_downscale_preserves_coordinates(self):
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "cut.avi"
            if not _write_scene_cut_ball(video):
                self.skipTest("MJPG encoder unavailable")
            result = analyze_video_lab(
                video, (81, 18, 18, 18), mode="motion", parameters={"processing_max_dim": 90}
            )
        self.assertEqual(result["tracking"]["stop_reason"], "scene_cut")
        self.assertLess(result["tracking"]["tracked_frame_count"], 40)
        self.assertTrue(any("scene cut" in warning for warning in result["warnings"]))
        path = result["path"]
        self.assertTrue(all(40 <= point[1] <= 140 for point in path))
        self.assertTrue(any(point[1] > 70 for point in path))

    def test_context_uses_local_heuristics_and_labels_estimates(self):
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "plant.avi"
            if not _write_large_plant(video):
                self.skipTest("MJPG encoder unavailable")
            from lenslab_pipeline.vision_context import estimate_observation_context

            context = estimate_observation_context(video, use_external_vision=False)
        self.assertEqual(context["provider"], "local_heuristics")
        self.assertEqual(context["suggested_mode"], "growth")
        self.assertEqual(context["recommended_domain"], "biology")
        self.assertTrue(context["estimates"])
        for estimate in context["estimates"]:
            self.assertEqual(estimate["status"], "estimate_not_measurement")
            self.assertIn(estimate["confidence_label"], ("low", "medium", "high"))
            self.assertLessEqual(estimate["confidence"], 1.0)

    def test_optional_vision_provider_is_merged_but_not_authoritative(self):
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        with tempfile.TemporaryDirectory() as directory:
            video = Path(directory) / "plant.avi"
            if not _write_large_plant(video):
                self.skipTest("MJPG encoder unavailable")
            from lenslab_pipeline import vision_context

            fake = {
                "provider": "openai_compatible:test-model",
                "parsed": {
                    "content_type": "seedling timelapse",
                    "domain": "biology",
                    "suggested_mode": "growth",
                    "summary": "A small green seedling grows above a brown substrate.",
                    "estimates": [
                        {
                            "category": "plant_type",
                            "label": "legume seedling (candidate)",
                            "confidence": 0.4,
                            "basis": "two broad green leaves",
                            "assumptions": ["visual appearance only"],
                            "limitations": ["species cannot be confirmed from RGB video"],
                        }
                    ],
                },
            }
            with mock.patch.object(vision_context, "_call_vision_api", return_value=fake), mock.patch.object(
                vision_context, "_vision_api_configured", return_value=True
            ):
                context = vision_context.estimate_observation_context(
                    video, use_external_vision=True
                )
        self.assertEqual(context["provider"], "openai_compatible:test-model")
        api_estimates = [item for item in context["estimates"] if item["method"] == "openai_compatible:test-model"]
        self.assertTrue(api_estimates)
        self.assertEqual(api_estimates[0]["status"], "estimate_not_measurement")
        self.assertTrue(any("unverified model output" in item for item in context["limitations"]))


@unittest.skipIf(TestClient is None, "API extras (fastapi/httpx) are not installed")
class VideoLabAsyncApiTests(unittest.TestCase):
    def setUp(self):
        from lenslab_api.app import create_app
        from lenslab_api.jobs import JobStore

        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.env = mock.patch.dict(
            os.environ,
            {
                "LENSLAB_DATA_DIR": self.temp.name,
                "LENSLAB_JOBS_DIR": str(Path(self.temp.name) / "jobs"),
            },
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        self.store = JobStore(Path(self.temp.name) / "jobs")
        self.app = create_app(store=self.store)
        self.client = TestClient(self.app, raise_server_exceptions=False)
        self.addCleanup(self.app.state.world_store.close)

    def _upload(self, path: Path) -> dict:
        response = self.client.post(
            "/v1/videos",
            files={"file": (path.name, io.BytesIO(path.read_bytes()), "video/x-msvideo")},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_async_lab_job_progress_and_start_time(self):
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        path = Path(self.temp.name) / "delay.avi"
        if not _write_delayed_ball(path):
            self.skipTest("MJPG encoder unavailable")
        video = self._upload(path)
        response = self.client.post(
            "/v1/lab/jobs",
            json={
                "video_id": video["video_id"],
                "bbox": [88, 18, 24, 24],
                "mode": "motion",
                "start_time_s": 0.5,
                "parameters": {"processing_max_dim": 200},
            },
        )
        self.assertEqual(response.status_code, 202, response.text)
        job = response.json()
        self.assertEqual(job["kind"], "video_lab")
        self.assertEqual(job["result_url"], f"/v1/lab/jobs/{job['id']}/result")
        for _ in range(200):
            current = self.client.get(f"/v1/lab/jobs/{job['id']}").json()
            if current["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.025)
        self.assertEqual(current["status"], "succeeded", current)
        result_response = self.client.get(f"/v1/lab/jobs/{job['id']}/result")
        self.assertEqual(result_response.status_code, 200, result_response.text)
        body = result_response.json()
        self.assertEqual(body["tracking"]["start_time_s"], 0.5)
        self.assertEqual(body["common_evidence"]["contract"], COMMON_EVIDENCE_CONTRACT)
        self.assertTrue(body["estimates"])
        listed = self.client.get("/v1/lab/jobs").json()["jobs"]
        self.assertTrue(any(item["id"] == job["id"] for item in listed))

    def test_context_and_evidence_projection_endpoints(self):
        try:
            import cv2  # noqa: F401
        except ImportError:
            self.skipTest("OpenCV/NumPy unavailable")
        path = Path(self.temp.name) / "plant.avi"
        if not _write_large_plant(path):
            self.skipTest("MJPG encoder unavailable")
        video = self._upload(path)
        context_response = self.client.post(
            "/v1/lab/context",
            json={
                "video_id": video["video_id"],
                "bbox": [85, 35, 70, 70],
                "start_time_s": 0.0,
                "use_external_vision": False,
            },
        )
        self.assertEqual(context_response.status_code, 200, context_response.text)
        context = context_response.json()["context"]
        self.assertEqual(context["suggested_mode"], "growth")
        domain = analyze_domain(
            "biology",
            "growth",
            input_spec={"type": "series", "x": [0, 1, 2, 3, 4], "y": [1.0, 1.2, 1.5, 1.9, 2.4]},
            analysis_id="common-evidence-domain",
        )
        self.assertEqual(domain["common_evidence"]["contract"], COMMON_EVIDENCE_CONTRACT)
        projection = self.client.post("/v1/evidence/project", json={"result": domain}).json()
        self.assertEqual(projection["source_kind"], "domain_analysis")
        self.assertTrue(validate_common_evidence(projection))
        j = 0.0
        # A minimal v3 world-model-shaped envelope projects into the same contract.
        v3 = {
            "schema_version": 3,
            "analysis_id": "common-evidence-v3",
            "world_model": {
                "observations": [
                    {"id": "obs-1", "timestamp_s": j, "x_px": 1.0, "y_px": 2.0, "coordinate_frame": "image_pixels"},
                    {"id": "obs-2", "timestamp_s": 1.0, "x_px": 2.0, "y_px": 3.0, "coordinate_frame": "image_pixels"},
                ],
                "measurements": [
                    {
                        "id": "v",
                        "quantity": "velocity_x",
                        "value": [1.0],
                        "uncertainty": None,
                        "unit": "px/s",
                        "coordinate_frame": "image_pixels",
                        "status": "estimated",
                        "event_status": "indeterminate",
                        "method": "ols",
                        "evidence_ids": ["obs-1", "obs-2"],
                        "limitations": ["pixel space"],
                        "uncertainty_status": {"status": "not_quantified", "reason": "test"},
                    }
                ],
                "entities": [],
                "calibrations": [],
                "relationships": [],
                "event_hypotheses": [],
            },
        }
        v3_projection = project_common_evidence(v3)
        self.assertEqual(v3_projection["contract"], COMMON_EVIDENCE_CONTRACT)
        self.assertEqual(v3_projection["source_kind"], "world_model_v3")
        self.assertTrue(validate_common_evidence(v3_projection))
        self.assertEqual(set(domain["common_evidence"].keys()), set(projection.keys()))

    def test_evidence_projection_rejects_non_finite_and_unknown(self):
        bad = self.client.post("/v1/evidence/project", json={"result": {"result_kind": "unknown"}})
        self.assertEqual(bad.status_code, 422)


class EvidenceSemanticsTests(unittest.TestCase):
    def test_domain_measurements_have_parameter_origins_and_assumptions(self):
        domain = analyze_domain(
            "physics",
            "decay",
            input_spec={"type": "series", "x": [0, 1, 2, 3, 4, 5], "y": [10, 8.2, 6.6, 5.5, 4.4, 3.7]},
            analysis_id="semantics-decay",
        )
        measured = {item["id"]: item for item in domain["measurements"]}
        self.assertEqual(measured["decay-rate"]["parameter_origins"]["model_parameters"], "estimated_from_observations")
        self.assertIn("assumptions", measured["decay-rate"])
        projection = project_common_evidence(domain)
        projected = {item["id"]: item for item in projection["measurements"]}
        self.assertEqual(projected["decay-rate"]["uncertainty_semantics"]["status"], "quantified")
        self.assertIn("not a complete physical", projected["decay-rate"]["uncertainty_semantics"]["interpretation"].lower())

    def test_error_budget_and_model_selection_state_scope_limits(self):
        from lenslab_analysis.model_selection import compare_models
        from lenslab_analysis.uncertainty import propagate_error_budget

        result = compare_models([0, 1, 2, 3, 4, 5], [1, 2, 3, 4, 5, 6])
        self.assertIn("not posterior probabilities", result["weights_interpretation"])
        envelope = {
            "schema_version": 3,
            "analysis_id": "u",
            "world_model": {
                "observations": [
                    {"id": "o1", "timestamp_s": 0.0, "x_px": 0.0, "y_px": 0.0, "coordinate_frame": "image_pixels"},
                    {"id": "o2", "timestamp_s": 1.0, "x_px": 1.0, "y_px": 0.0, "coordinate_frame": "image_pixels"},
                    {"id": "o3", "timestamp_s": 2.0, "x_px": 2.0, "y_px": 0.0, "coordinate_frame": "image_pixels"},
                ],
                "measurements": [],
                "entities": [],
                "calibrations": [],
                "relationships": [],
                "event_hypotheses": [],
            },
        }
        budget = propagate_error_budget(envelope)
        self.assertEqual(budget["uncertainty_semantics"]["model_uncertainty"], "not_quantified")
        self.assertIn("not a complete physical", budget["uncertainty_semantics"]["interpretation"])


if __name__ == "__main__":
    unittest.main()
