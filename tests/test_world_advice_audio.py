"""Tests for world-state revisions/corrections, advice, audio channels, and ground-truth benchmarks."""

import io
import json
import math
import os
import struct
import tempfile
import time
import unittest
import wave
from pathlib import Path
from unittest import mock

from lenslab_analysis import build_advice
from lenslab_eval.reference import (
    ReferenceValidationError,
    render_bouncing_ball_clip,
    run_reference_manifest,
    run_rendered_benchmark,
    write_truth_csv,
)

try:
    from fastapi.testclient import TestClient
except Exception:  # pragma: no cover
    TestClient = None


def _linear_csv() -> str:
    rows = ["id,source_id,timestamp_s,x_px,y_px"]
    for index in range(6):
        t = index * 0.1
        rows.append(f"f{index},clip,{t:.1f},{index * 1.0:.3f},{index * 1.0:.3f}")
    return "\n".join(rows) + "\n"


def _bounce_csv() -> str:
    rows = ["id,source_id,timestamp_s,x_px,y_px"]
    for index in range(15):
        timestamp = round(index * 0.1, 3)
        if timestamp <= 0.7:
            x = 20 + 45 * timestamp
            y = 60 + 250 * timestamp + 0.5 * 110 * timestamp ** 2
        else:
            elapsed = timestamp - 0.7
            x = 20 + 45 * timestamp
            y = 60 + 250 * 0.7 + 0.5 * 110 * 0.49 - 170 * elapsed + 0.5 * 110 * elapsed ** 2
        rows.append(f"frame-{index},clip,{timestamp},{x:.4f},{y:.4f}")
    return "\n".join(rows) + "\n"


def _write_test_wav(path: Path, *, duration_s: float = 1.5, sample_rate: int = 8000) -> Path:
    frames = int(duration_s * sample_rate)
    with wave.open(str(path), "wb") as handle:
        handle.setnchannels(1)
        handle.setsampwidth(2)
        handle.setframerate(sample_rate)
        values = []
        for index in range(frames):
            t = index / sample_rate
            envelope = 0.05 + (0.8 if abs(t - 0.7) < 0.03 else 0.0)
            sample = envelope * math.sin(2.0 * math.pi * 440.0 * t)
            values.append(int(max(-1.0, min(1.0, sample)) * 32767))
        handle.writeframes(b"".join(struct.pack("<h", value) for value in values))
    return path


@unittest.skipIf(TestClient is None, "API extras (fastapi/httpx) are not installed")
class WorldStateApiTests(unittest.TestCase):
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
        self.store = JobStore(Path(self.temp.name) / "jobs")
        self.app = create_app(store=self.store)
        self.client = TestClient(self.app)

    def analyze(self, analysis_id: str, csv_text: str):
        response = self.client.post(
            "/v1/analyses",
            json={"analysis_id": analysis_id, "input": {"type": "csv", "csv_text": csv_text}},
        )
        self.assertEqual(response.status_code, 200, response.text)
        return response.json()

    def test_world_revisions_corrections_query_and_advice(self):
        initial = self.analyze("world-corr", _linear_csv())
        original_velocity = initial["result"]["world_model"]["measurements"][0]["value"]
        self.assertAlmostEqual(original_velocity[1], 10.0, places=6)

        world = self.client.get("/v1/worlds/world-corr")
        self.assertEqual(world.status_code, 200, world.text)
        body = world.json()
        self.assertEqual(body["current_revision"], 0)
        self.assertEqual(body["revision_count"], 1)
        self.assertEqual(body["result"]["analysis_id"], "world-corr")

        terminal = self.client.get("/v1/worlds")
        self.assertEqual(terminal.status_code, 200)
        self.assertEqual(terminal.json()["count"], 1)

        correction = self.client.post(
            "/v1/worlds/world-corr/corrections",
            json={
                "kind": "observation_correction",
                "observation_id": "f0",
                "coordinates": [0.0, 2.0],
            },
        )
        self.assertEqual(correction.status_code, 200, correction.text)
        revised = correction.json()
        self.assertEqual(revised["revision"], 1)
        self.assertEqual(revised["parent_revision"], 0)
        self.assertTrue(revised["changes"])
        new_velocity = revised["result"]["world_model"]["measurements"][0]["value"]
        self.assertNotAlmostEqual(new_velocity[1], original_velocity[1], places=3)

        original_revision = self.client.get("/v1/worlds/world-corr/revisions/0")
        self.assertEqual(original_revision.status_code, 200)
        self.assertEqual(
            original_revision.json()["result"]["world_model"]["measurements"][0]["value"][1],
            original_velocity[1],
        )

        calibration = self.client.post(
            "/v1/worlds/world-corr/corrections",
            json={
                "kind": "calibration_update",
                "calibration": {
                    "reference_px": 100.0,
                    "reference_m": 1.0,
                    "origin_x": 0.0,
                    "origin_y": 0.0,
                },
            },
        )
        self.assertEqual(calibration.status_code, 200, calibration.text)
        calibrated_result = calibration.json()["result"]
        self.assertEqual(calibrated_result["world_model"]["measurements"][0]["unit"], "m/s")
        self.assertEqual(calibrated_result["world_model"]["measurements"][0]["status"], "calibrated_estimate")
        self.assertEqual(calibration.json()["metadata"]["calibration"]["reference_m"], 1.0)

        label = self.client.post(
            "/v1/worlds/world-corr/corrections",
            json={"kind": "entity_update", "entity_id": "track-1", "label": "Ball"},
        )
        self.assertEqual(label.status_code, 200, label.text)
        entities = label.json()["result"]["world_model"]["entities"]
        self.assertEqual(next(item for item in entities if item["id"] == "track-1")["label"], "Ball")
        self.assertEqual(label.json()["revision"], 3)

        bad = self.client.post(
            "/v1/worlds/world-corr/corrections",
            json={"kind": "observation_correction", "observation_id": "missing", "coordinates": [1, 1]},
        )
        self.assertEqual(bad.status_code, 422)
        self.assertEqual(bad.json()["error"]["code"], "correction_error")

        revisions = self.client.get("/v1/worlds/world-corr/revisions")
        self.assertEqual(revisions.status_code, 200)
        self.assertEqual(len(revisions.json()["revisions"]), 4)

        query = self.client.post(
            "/v1/worlds/world-corr/query",
            json={"time_range": [0.1, 0.3], "quantities": ["mean_planar_velocity"]},
        )
        self.assertEqual(query.status_code, 200, query.text)
        query_body = query.json()
        self.assertEqual([item["id"] for item in query_body["observations"]], ["f1", "f2", "f3"])
        self.assertEqual(len(query_body["measurements"]), 1)

        advice = self.client.get("/v1/worlds/world-corr/advice")
        self.assertEqual(advice.status_code, 200, advice.text)
        self.assertTrue(advice.json()["quality"]["calibrated"])
        actions = {item["action"] for item in advice.json()["recommendations"]}
        self.assertIn("refine_scale_reference_measurement", actions)

        deleted = self.client.delete("/v1/worlds/world-corr")
        self.assertEqual(deleted.status_code, 200)
        self.assertEqual(self.client.get("/v1/worlds/world-corr").status_code, 404)

    def test_world_import_conflict_and_async_auto_persist(self):
        self.analyze("import-source", _linear_csv())
        envelope = self.client.get("/v1/worlds/import-source").json()["result"]
        imported = self.client.post(
            "/v1/worlds",
            json={"result": {**envelope, "analysis_id": "imported-world"}, "reason": "manual"},
        )
        self.assertEqual(imported.status_code, 200, imported.text)
        self.assertEqual(imported.json()["analysis_id"], "imported-world")
        mismatch = self.client.post(
            "/v1/worlds",
            json={"result": {**envelope, "analysis_id": "imported-world"}},
        )
        self.assertEqual(mismatch.status_code, 200)
        self.assertEqual(mismatch.json()["revision"], 1)

        created = self.client.post(
            "/v1/analysis-jobs",
            json={"input": {"type": "csv", "csv_text": _linear_csv()}},
        )
        self.assertEqual(created.status_code, 202)
        job_id = created.json()["id"]
        for _ in range(300):
            status = self.client.get(f"/v1/analysis-jobs/{job_id}").json()
            if status["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.02)
        self.assertEqual(status["status"], "succeeded", status)
        stored = self.client.get(f"/v1/worlds/{job_id}")
        self.assertEqual(stored.status_code, 200, stored.text)
        self.assertEqual(stored.json()["current_revision"], 0)

    def test_imported_calibrated_envelope_can_be_corrected(self):
        response = self.client.post(
            "/v1/analyses",
            json={
                "analysis_id": "calib-source",
                "input": {"type": "csv", "csv_text": _linear_csv()},
                "calibration": {
                    "reference_px": 100.0, "reference_m": 1.0,
                    "origin_x": 0.0, "origin_y": 0.0,
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        envelope = response.json()["result"]
        self.assertEqual(envelope["world_model"]["measurements"][0]["unit"], "m/s")
        imported = self.client.post(
            "/v1/worlds",
            json={"result": {**envelope, "analysis_id": "imported-calibrated"}},
        )
        self.assertEqual(imported.status_code, 200, imported.text)
        corrected = self.client.post(
            "/v1/worlds/imported-calibrated/corrections",
            json={
                "kind": "observation_correction",
                "observation_id": "f0",
                "coordinates": [0.0, 2.0],
            },
        )
        self.assertEqual(corrected.status_code, 200, corrected.text)
        result = corrected.json()["result"]
        self.assertEqual(result["world_model"]["measurements"][0]["unit"], "m/s")
        self.assertEqual(result["world_model"]["measurements"][0]["status"], "calibrated_estimate")
        self.assertAlmostEqual(
            result["world_model"]["measurements"][0]["value"][1],
            10.0 * 0.01,
            delta=2.0,
        )

    def test_advice_endpoint_accepts_result_or_analysis_id(self):
        response = self.analyze("advice-direct", _linear_csv())
        direct = self.client.post("/v1/advice", json={"result": response["result"]})
        self.assertEqual(direct.status_code, 200, direct.text)
        self.assertFalse(direct.json()["quality"]["calibrated"])
        actions = {item["action"] for item in direct.json()["recommendations"]}
        self.assertIn("add_planar_scale_calibration", actions)
        by_id = self.client.post("/v1/advice", json={"analysis_id": "advice-direct"})
        self.assertEqual(by_id.status_code, 200)
        self.assertEqual(by_id.json()["analysis_id"], "advice-direct")
        bad = self.client.post("/v1/advice", json={})
        self.assertEqual(bad.status_code, 422)

    def test_audio_upload_envelope_alignment_and_job_path(self):
        wav_path = _write_test_wav(Path(self.temp.name) / "click.wav")
        upload = self.client.post(
            "/v1/audio",
            files={"file": ("click.wav", io.BytesIO(wav_path.read_bytes()), "audio/wav")},
        )
        self.assertEqual(upload.status_code, 201, upload.text)
        audio = upload.json()
        self.assertEqual(audio["sample_rate"], 8000)
        self.assertEqual(audio["channels"], 1)
        self.assertAlmostEqual(audio["duration_s"], 1.5, delta=0.01)
        audio_id = audio["audio_id"]

        listing = self.client.get("/v1/audio")
        self.assertEqual(listing.status_code, 200)
        self.assertEqual(listing.json()["count"], 1)

        envelope = self.client.get(f"/v1/audio/{audio_id}/envelope?window_s=0.02")
        self.assertEqual(envelope.status_code, 200, envelope.text)
        series = envelope.json()["series"]
        self.assertGreater(len(series), 50)
        peak = max(series, key=lambda item: item["value"])
        self.assertAlmostEqual(peak["timestamp_s"], 0.7, delta=0.05)

        response = self.client.post(
            "/v1/analyses",
            json={
                "analysis_id": "audio-aligned",
                "input": {"type": "csv", "csv_text": _bounce_csv()},
                "align_channel": {
                    "type": "audio",
                    "audio_id": audio_id,
                    "window_s": 0.02,
                    "max_skew_s": 0.05,
                },
            },
        )
        self.assertEqual(response.status_code, 200, response.text)
        alignment = response.json()["result"]["channel_alignment"]
        self.assertEqual(alignment["source"]["type"], "audio_wav")
        self.assertEqual(alignment["source"]["audio_id"], audio_id)
        self.assertEqual(alignment["matched_samples"], 15)
        self.assertIn("motion_correlation", alignment)
        self.assertIn("pearson_r_speed", alignment["motion_correlation"])

        job = self.client.post(
            "/v1/analysis-jobs",
            json={
                "analysis_id": "audio-job",
                "input": {"type": "csv", "csv_text": _bounce_csv()},
                "align_channel": {
                    "type": "audio",
                    "audio_id": audio_id,
                    "window_s": 0.02,
                    "max_skew_s": 0.05,
                },
            },
        )
        self.assertEqual(job.status_code, 202, job.text)
        job_id = job.json()["id"]
        for _ in range(300):
            status = self.client.get(f"/v1/analysis-jobs/{job_id}").json()
            if status["status"] in ("succeeded", "failed"):
                break
            time.sleep(0.02)
        self.assertEqual(status["status"], "succeeded", status)
        self.assertEqual(status["result"]["channel_alignment"]["source"]["type"], "audio_wav")

        bad_audio = self.client.post(
            "/v1/audio",
            files={"file": ("bad.wav", io.BytesIO(b"not a wav"), "audio/wav")},
        )
        self.assertEqual(bad_audio.status_code, 422)
        self.assertEqual(bad_audio.json()["error"]["code"], "undecodable_audio")
        empty_audio = self.client.post(
            "/v1/audio",
            files={"file": ("empty.wav", io.BytesIO(b""), "audio/wav")},
        )
        self.assertEqual(empty_audio.status_code, 422)
        self.assertEqual(empty_audio.json()["error"]["code"], "empty_audio")
        missing = self.client.post(
            "/v1/analyses",
            json={
                "analysis_id": "missing-audio",
                "input": {"type": "csv", "csv_text": _linear_csv()},
                "align_channel": {"type": "audio", "audio_id": "no-such-audio"},
            },
        )
        self.assertEqual(missing.status_code, 422)

        self.assertEqual(self.client.delete(f"/v1/audio/{audio_id}").status_code, 200)
        self.assertEqual(self.client.get(f"/v1/audio/{audio_id}").status_code, 404)


class AdviceModuleTests(unittest.TestCase):
    def envelope(self, *, calibrated: bool = False, irregular: bool = False) -> dict:
        rows = [
            {"id": f"f{i}", "source_id": "c", "timestamp_s": (i * (0.1 if i % 2 else 0.13)) if irregular else i * 0.1,
             "coordinates": [float(i), float(i * i)], "coordinate_frame": "image_px", "perception_score": None}
            for i in range(4)
        ]
        calibrations = [
            {
                "calibration_id": "user-scale-reference",
                "source_frame": "image_px",
                "world_frame": "calibrated_plane_m",
                "origin_px": [0.0, 0.0],
                "meters_per_pixel": 0.01,
            }
        ] if calibrated else []
        return {
            "schema_version": 3,
            "analysis_id": "advice-unit",
            "world_model": {
                "observations": rows,
                "entities": [{"id": "track-1", "entity_type": "tracked_object", "label": None}],
                "calibrations": calibrations,
                "measurements": [
                    {
                        "id": "trajectory-velocity-fit",
                        "quantity": "mean_coordinate_velocity",
                        "value": [10.0, 10.0],
                        "uncertainty": None,
                        "unit": "image_px/s",
                        "coordinate_frame": "image_px",
                        "status": "estimated",
                        "event_status": "indeterminate",
                        "method": "ols",
                        "evidence_ids": ["f0", "f1", "f2", "f3"],
                        "limitations": ["constant velocity"],
                        "uncertainty_status": {"status": "not_quantified", "reason": "test"},
                    }
                ],
                "relationships": [],
                "event_hypotheses": [
                    {
                        "id": "bounce-1",
                        "event_type": "bounce",
                        "start_time_s": 0.2,
                        "end_time_s": 0.3,
                        "participant_entity_ids": ["track-1"],
                        "evidence_observation_ids": ["f2", "f3"],
                        "confidence": None,
                        "confidence_basis": None,
                        "event_status": "provisional",
                        "uncertainty": {"status": "not_quantified", "reason": "test"},
                    }
                ],
            },
        }

    def test_uncalibrated_irregular_provisional_envelope_gets_prioritized_advice(self):
        advice = build_advice(self.envelope(calibrated=False, irregular=True))
        actions = [item["action"] for item in advice["recommendations"]]
        self.assertIn("add_planar_scale_calibration", actions)
        self.assertIn("stabilize_frame_timing", actions)
        self.assertIn("sample_denser_near_event_window", actions)
        self.assertEqual(advice["recommendations"][0]["priority"], "high")
        for item in advice["recommendations"]:
            self.assertGreaterEqual(item["expected_information_gain"], 0.0)
            self.assertLessEqual(item["expected_information_gain"], 1.0)
            self.assertTrue(item["addresses"])
        gap_kinds = {gap["kind"] for gap in advice["gaps"]}
        self.assertIn("scale_uncalibrated", gap_kinds)
        self.assertIn("irregular_timing", gap_kinds)
        self.assertIn("event_not_confirmed", gap_kinds)

    def test_calibrated_envelope_recommends_reference_refinement(self):
        advice = build_advice(self.envelope(calibrated=True))
        actions = {item["action"] for item in advice["recommendations"]}
        self.assertIn("refine_scale_reference_measurement", actions)
        self.assertTrue(advice["quality"]["calibrated"])


class ReferenceBenchmarkTests(unittest.TestCase):
    def test_rendered_benchmark_passes_end_to_end(self):
        report = run_rendered_benchmark(use_rust=False)
        self.assertEqual(report["report_kind"], "rendered_ground_truth_benchmark")
        self.assertTrue(report["summary"]["passed"], json.dumps(report["summary"]["failed_checks"], indent=2))
        self.assertGreaterEqual(report["summary"]["checks_passed"], 10)
        self.assertTrue(report["limitations"])

    def test_reference_manifest_passes_and_reports_errors(self):
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            truth = render_bouncing_ball_clip(root / "clip.avi")
            truth_csv = write_truth_csv(root / "truth.csv", truth["observations"])
            manifest = {
                "schema_version": 1,
                "clips": [
                    {
                        "id": "rendered-truth",
                        "video": "clip.avi",
                        "method": "bright_blob",
                        "truth": {
                            "observations_csv": "truth.csv",
                            "metrics": {
                                "gravity_px_s2_median": truth["gravity_px_s2"],
                                "bounce_interval_s_median": truth["bounce_interval_s"],
                            },
                            "event": {"time_s": truth["bounce_times_s"][0]},
                        },
                        "tolerances": {
                            "position_rmse_px": 2.0,
                            "position_mae_px": 1.5,
                            "metrics": {
                                "gravity_px_s2_median": 0.25,
                                "bounce_interval_s_median": 0.25,
                            },
                            "event_time_error_s": 0.2,
                        },
                    }
                ],
            }
            manifest_path = root / "manifest.json"
            manifest_path.write_text(json.dumps(manifest))
            report = run_reference_manifest(manifest_path, use_rust=False)
            self.assertTrue(truth_csv.is_file())
        self.assertEqual(report["report_kind"], "reference_validation")
        self.assertTrue(report["summary"]["passed"], json.dumps(report["summary"]["failed_checks"], indent=2))
        clip = report["clips"][0]
        self.assertLess(clip["track_comparison"]["position_rmse_px"], 2.0)
        self.assertEqual(clip["summary"]["checks_total"], 6)

    def test_invalid_manifest_is_rejected(self):
        with tempfile.TemporaryDirectory() as directory:
            path = Path(directory) / "manifest.json"
            path.write_text(json.dumps({"schema_version": 1, "clips": []}))
            with self.assertRaises(ReferenceValidationError):
                run_reference_manifest(path, use_rust=False)


if __name__ == "__main__":
    unittest.main()
