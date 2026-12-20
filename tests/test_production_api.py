"""Production API surface tests: storage, artifacts, jobs, security, ops."""

import io
import json
import os
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

try:
    from fastapi.testclient import TestClient
except Exception:  # pragma: no cover - extra not installed
    TestClient = None

ROOT = Path(__file__).resolve().parent.parent


def _make_video(path: Path) -> Path:
    try:
        import cv2
        import numpy as np
    except ImportError:  # pragma: no cover
        raise unittest.SkipTest("OpenCV/NumPy unavailable")
    path.parent.mkdir(parents=True, exist_ok=True)
    writer = cv2.VideoWriter(str(path), cv2.VideoWriter_fourcc(*"MJPG"), 20.0, (160, 120))
    if not writer.isOpened():
        raise unittest.SkipTest("MJPG encoder unavailable")
    for index in range(40):
        frame = np.zeros((120, 160, 3), dtype=np.uint8)
        cv2.circle(frame, (80, 25 + 2 * index), 8, (255, 255, 255), -1)
        writer.write(frame)
    writer.release()
    return path


def _poll(client, url: str, attempts: int = 300):
    status = None
    for _ in range(attempts):
        status = client.get(url).json()
        if status.get("status") in ("succeeded", "failed"):
            return status
        time.sleep(0.02)
    return status


@unittest.skipIf(TestClient is None, "API extras (fastapi/httpx) are not installed")
class ProductionApiTests(unittest.TestCase):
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
            clear=False,
        )
        self.env.start()
        self.addCleanup(self.env.stop)
        for key in ("LENSLAB_API_KEY", "LENSLAB_MAX_VIDEO_BYTES", "LENSLAB_MAX_REQUEST_BYTES", "LENSLAB_CORS_ORIGINS"):
            os.environ.pop(key, None)
        self.store = JobStore(Path(self.temp.name) / "jobs")
        self.app = create_app(store=self.store)
        self.client = TestClient(self.app)
        self.video_path = _make_video(Path(self.temp.name) / "clip.avi")

    def upload(self, name: str = "clip.avi", data: bytes | None = None):
        payload = data if data is not None else self.video_path.read_bytes()
        response = self.client.post(
            "/v1/videos",
            files={"file": (name, io.BytesIO(payload), "video/x-msvideo")},
        )
        self.assertEqual(response.status_code, 201, response.text)
        return response.json()

    def test_video_list_download_and_delete_lifecycle(self):
        video = self.upload()
        listing = self.client.get("/v1/videos")
        self.assertEqual(listing.status_code, 200)
        body = listing.json()
        self.assertEqual(body["count"], 1)
        self.assertEqual(body["videos"][0]["video_id"], video["video_id"])
        self.assertIn("uploaded_at", video)

        download = self.client.get(f"/v1/videos/{video['video_id']}/file")
        self.assertEqual(download.status_code, 200)
        self.assertGreater(len(download.content), 0)
        self.assertIn("video/", download.headers.get("content-type", ""))

        deleted = self.client.delete(f"/v1/videos/{video['video_id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertTrue(deleted.json()["deleted"])
        self.assertEqual(self.client.get(f"/v1/videos/{video['video_id']}").status_code, 404)
        self.assertEqual(self.client.get("/v1/videos").json()["count"], 0)
        self.assertFalse(any(Path(self.temp.name, "videos").glob("*.avi")))

    def test_upload_with_json_suffix_does_not_overwrite_metadata(self):
        video = self.upload(name="clip.json")
        self.assertFalse(video["stored_filename"].endswith(".json"))
        record = self.client.get(f"/v1/videos/{video['video_id']}").json()
        self.assertEqual(record["original_filename"], "clip.json")
        self.assertEqual(self.client.get(f"/v1/videos/{video['video_id']}/file").status_code, 200)

    def test_pipeline_artifacts_are_served_with_safe_urls(self):
        video = self.upload()
        response = self.client.post(
            "/v1/pipeline",
            json={
                "analysis_id": "pipe-art",
                "input": {"type": "video", "video_id": video["video_id"], "method": "bright_blob"},
                "render": True,
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["report"]["analysis_id"], "pipe-art")
        self.assertIn("result", body["artifact_urls"])
        self.assertIn("summary", body["artifact_urls"])
        self.assertIn("track", body["artifact_urls"])

        result_response = self.client.get(body["artifact_urls"]["result"])
        self.assertEqual(result_response.status_code, 200)
        result = result_response.json()
        self.assertEqual(result["analysis_id"], "pipe-art")
        self.assertIn("track.csv", result["paths"]["track"])
        summary = self.client.get(body["artifact_urls"]["summary"])
        self.assertEqual(summary.status_code, 200)
        self.assertIn("LensLab pipeline report", summary.text)
        track = self.client.get(body["artifact_urls"]["track"])
        self.assertEqual(track.status_code, 200)
        self.assertTrue(track.text.startswith("id,source_id"))

        stored = self.client.get("/v1/pipeline/pipe-art")
        self.assertEqual(stored.status_code, 200)
        self.assertEqual(stored.json()["analysis_id"], "pipe-art")

        self.assertEqual(self.client.get("/v1/pipeline/pipe-art/artifacts/nope").status_code, 404)
        self.assertEqual(self.client.get("/v1/pipeline/does-not-exist").status_code, 404)

    def test_pipeline_rejects_traversal_analysis_ids_and_bad_bbox(self):
        video = self.upload()
        traversal = self.client.post(
            "/v1/pipeline",
            json={
                "analysis_id": "../escape",
                "input": {"type": "video", "video_id": video["video_id"]},
            },
        )
        self.assertEqual(traversal.status_code, 422)
        self.assertEqual(traversal.json()["error"]["code"], "invalid_request")
        bad_method = self.client.post(
            "/v1/pipeline",
            json={
                "analysis_id": "bad-method",
                "input": {"type": "video", "video_id": video["video_id"], "method": "nope"},
            },
        )
        self.assertEqual(bad_method.status_code, 422)
        self.assertEqual(bad_method.json()["error"]["code"], "invalid_request")
        bad_bbox = self.client.post(
            "/v1/pipeline",
            json={
                "analysis_id": "bad-bbox",
                "input": {
                    "type": "video", "video_id": video["video_id"],
                    "method": "mil", "bbox": [1, 2],
                },
            },
        )
        self.assertEqual(bad_bbox.status_code, 422)
        self.assertEqual(bad_bbox.json()["error"]["code"], "invalid_request")

    def test_pipeline_job_lifecycle_and_artifacts(self):
        video = self.upload()
        created = self.client.post(
            "/v1/pipeline-jobs",
            json={
                "analysis_id": "pipe-job",
                "input": {"type": "video", "video_id": video["video_id"], "method": "bright_blob"},
                "render": False,
            },
        )
        self.assertEqual(created.status_code, 202, created.text)
        job = created.json()
        self.assertEqual(job["kind"], "pipeline")
        self.assertEqual(job["result_url"], f"/v1/pipeline-jobs/{job['id']}/result")
        finished = _poll(self.client, f"/v1/pipeline-jobs/{job['id']}")
        self.assertEqual(finished["status"], "succeeded", finished)
        self.assertEqual(finished["progress"]["stage"], "complete")
        self.assertIn("result", finished["artifact_urls"])

        result = self.client.get(f"/v1/pipeline-jobs/{job['id']}/result")
        self.assertEqual(result.status_code, 200)
        self.assertEqual(result.json()["analysis_id"], "pipe-job")
        summary = self.client.get(finished["artifact_urls"]["summary"])
        self.assertEqual(summary.status_code, 200)
        self.assertIn("LensLab pipeline report", summary.text)

        listing = self.client.get("/v1/pipeline-jobs").json()
        self.assertTrue(any(item["id"] == job["id"] for item in listing["jobs"]))
        self.assertEqual(self.client.get(f"/v1/analysis-jobs/{job['id']}").status_code, 404)

        deleted = self.client.delete(f"/v1/pipeline-jobs/{job['id']}")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get(f"/v1/pipeline-jobs/{job['id']}").status_code, 404)
        self.assertEqual(self.client.get(finished["artifact_urls"]["summary"]).status_code, 404)

    def test_analysis_job_delete_and_list_filters(self):
        response = self.client.post(
            "/v1/analysis-jobs",
            json={
                "input": {
                    "type": "csv",
                    "csv_text": "id,source_id,timestamp_s,x_px,y_px\na,c,0,0,0\nb,c,1,1,1\n",
                }
            },
        )
        self.assertEqual(response.status_code, 202)
        job_id = response.json()["id"]
        finished = _poll(self.client, f"/v1/analysis-jobs/{job_id}")
        self.assertEqual(finished["status"], "succeeded", finished)
        listed = self.client.get("/v1/analysis-jobs?status=succeeded").json()
        self.assertTrue(any(item["id"] == job_id for item in listed["jobs"]))
        self.assertEqual(self.client.delete(f"/v1/analysis-jobs/{job_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/v1/analysis-jobs/{job_id}").status_code, 404)

    def test_summary_warnings_match_top_level_warnings(self):
        response = self.client.post(
            "/v1/analyses",
            json={
                "analysis_id": "warnings",
                "input": {
                    "type": "csv",
                    "csv_text": (
                        "id,source_id,timestamp_s,x_px,y_px\n"
                        "f0,c,0,0,0\nf1,c,0.1,4,1\nf2,c,0.2,8,2\nf3,c,0.3,12,3\n"
                    ),
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        body = response.json()
        self.assertEqual(body["summary"]["warnings"], body["warnings"])

    def test_local_paths_are_confined_to_allowed_roots(self):
        response = self.client.post(
            "/v1/analyses",
            json={"analysis_id": "escape", "input": {"type": "csv", "path": "/etc/passwd"}},
        )
        self.assertEqual(response.status_code, 403)
        self.assertEqual(response.json()["error"]["code"], "path_not_allowed")
        response = self.client.post(
            "/v1/analyses",
            json={"analysis_id": "escape-video", "input": {"type": "video", "path": "/etc/passwd", "bbox": [0, 0, 10, 10]}},
        )
        self.assertEqual(response.status_code, 403)
        allowed = self.client.post(
            "/v1/analyses",
            json={"analysis_id": "fixture", "input": {"type": "csv", "path": "examples/ball-track.csv"}},
        )
        self.assertEqual(allowed.status_code, 200, allowed.text)

    def test_video_id_traversal_and_bad_analysis_id_are_rejected(self):
        self.assertEqual(self.client.get("/v1/videos/..%2F..%2Fetc%2Fpasswd").status_code, 404)
        response = self.client.post(
            "/v1/analyses",
            json={
                "analysis_id": "bad/id",
                "input": {"type": "csv", "csv_text": "id,source_id,timestamp_s,x_px,y_px\na,c,0,0,0\nb,c,1,1,1\n"},
            },
        )
        self.assertEqual(response.status_code, 422)
        self.assertEqual(response.json()["error"]["code"], "invalid_request")

    def test_operational_endpoints_headers_and_metrics(self):
        live = self.client.get("/livez")
        self.assertEqual(live.status_code, 200)
        self.assertEqual(live.json()["status"], "alive")
        ready = self.client.get("/readyz")
        self.assertEqual(ready.status_code, 200)
        self.assertEqual(ready.json()["status"], "ready")
        self.assertIn(ready.json()["checks"]["kernel_backend"], ("rust", "python_fallback"))

        response = self.client.post(
            "/v1/analyses",
            headers={"X-Request-ID": "req-123", "Origin": "http://localhost:5173"},
            json={
                "analysis_id": "headers",
                "input": {"type": "csv", "csv_text": "id,source_id,timestamp_s,x_px,y_px\na,c,0,0,0\nb,c,1,1,1\n"},
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.headers.get("x-request-id"), "req-123")
        self.assertEqual(response.headers.get("x-correlation-id"), "req-123")
        self.assertEqual(response.headers.get("x-content-type-options"), "nosniff")
        self.assertEqual(response.headers.get("access-control-allow-origin"), "*")

        metrics = self.client.get("/metrics")
        self.assertEqual(metrics.status_code, 200)
        self.assertIn("lenslab_requests_total", metrics.text)
        self.assertIn("lenslab_analyses_total", metrics.text)

    def test_upload_size_and_request_body_limits(self):
        with mock.patch.dict(os.environ, {"LENSLAB_MAX_VIDEO_BYTES": "10"}):
            response = self.client.post(
                "/v1/videos",
                files={"file": ("big.avi", io.BytesIO(b"x" * 100), "video/x-msvideo")},
            )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["error"]["code"], "video_too_large")
        with mock.patch.dict(os.environ, {"LENSLAB_MAX_REQUEST_BYTES": "10"}):
            response = self.client.post(
                "/v1/analyses",
                json={
                    "analysis_id": "big-json",
                    "input": {"type": "csv", "csv_text": "id,source_id,timestamp_s,x_px,y_px\na,c,0,0,0\nb,c,1,1,1\n"},
                },
            )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json()["error"]["code"], "request_too_large")


@unittest.skipIf(TestClient is None, "API extras (fastapi/httpx) are not installed")
class ProductionAuthTests(unittest.TestCase):
    def test_bearer_token_is_accepted_when_api_key_configured(self):
        from lenslab_api.app import create_app
        from lenslab_api.jobs import JobStore

        with tempfile.TemporaryDirectory() as directory:
            with mock.patch.dict(
                os.environ,
                {"LENSLAB_API_KEY": "secret-key", "LENSLAB_DATA_DIR": directory},
            ):
                client = TestClient(create_app(store=JobStore(Path(directory) / "jobs")))
                allowed = client.post(
                    "/v1/analyses",
                    headers={"Authorization": "Bearer secret-key"},
                    json={
                        "analysis_id": "auth-bearer",
                        "input": {
                            "type": "csv",
                            "csv_text": "id,source_id,timestamp_s,x_px,y_px\na,clip,0,0,0\nb,clip,1,1,1\n",
                        },
                    },
                )
                self.assertEqual(allowed.status_code, 200, allowed.text)
                denied = client.post(
                    "/v1/analyses",
                    headers={"Authorization": "Bearer wrong"},
                    json={},
                )
                self.assertEqual(denied.status_code, 401)


if __name__ == "__main__":
    unittest.main()
