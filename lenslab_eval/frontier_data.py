"""Real-video and real-data frontier stress validation.

Fetches public videos/data from the internet at runtime (cached under
``var/real-data``, never vendored) and exercises the generalized Video Lab
modes plus astronomy on real material:

* plant timelapse (Wikimedia Commons) -> growth/segmentation
* oscillating chemical reaction (Wikimedia Commons) -> colour kinetics + photometry
* blocked pendulum (Wikimedia Commons) -> selected-object motion + oscillation
* 1 micron latex spheres in water (soft-matter/trackpy-examples) -> particle tracking + MSD/diffusion
* TESS light curve (MIT TESS public transients) -> real astronomy time series

Run:
    lenslab-validate-frontier --output docs/frontier_validation_report.json
"""

from __future__ import annotations

import argparse
import json
import math
import statistics
import sys
import time
import urllib.request
from pathlib import Path
from typing import Any

import cv2
import numpy as np

from lenslab_domains import DomainError, analyze_domain
from lenslab_pipeline.video_lab import analyze_video_lab
from lenslab_eval.versions import runtime_versions

PLANT_URL = (
    "https://upload.wikimedia.org/wikipedia/commons/7/74/"
    "Close-up_of_an_Arabidopsis_thaliana_growing_in_a_Growth_chamber_study_"
    "%28time-lapse_video%29.webm"
)
CHEMISTRY_URL = "https://upload.wikimedia.org/wikipedia/commons/0/02/Chemical_traffic_light.webm"
PENDULUM_URL = "https://upload.wikimedia.org/wikipedia/commons/b/b7/Blocked-pendulum-slow-motion.webm"
TRACKPY_FRAME_URL = (
    "https://raw.githubusercontent.com/soft-matter/trackpy-examples/master/"
    "sample_data/bulk_water/bulk_water_{index:03d}.png"
)
TESS_LIGHTCURVE_URL = "https://tess.mit.edu/public/tesstransients/light_curves/lc_2022sfe_cleaned"

SOURCES = {
    "wikimedia": {
        "url": "https://commons.wikimedia.org",
        "note": "Videos fetched at runtime from Wikimedia Commons; licenses shown on each file page.",
    },
    "trackpy-examples": {
        "url": "https://github.com/soft-matter/trackpy-examples",
        "note": "1 micron charge-stabilized latex spheres in water at 24 fps; 1 micron = 2.85 pixels; fetched at runtime, not vendored; repository license metadata NOASSERTION.",
    },
    "tess_mit": {
        "url": "https://tess.mit.edu/public/tesstransients/",
        "note": "MIT TESS public transient light curve lc_2022sfe_cleaned (BTJD, cts/s); fetched at runtime.",
    },
}


def _download(url: str, destination: Path, *, refresh: bool = False) -> Path:
    destination.parent.mkdir(parents=True, exist_ok=True)
    if destination.exists() and destination.stat().st_size > 0 and not refresh:
        return destination
    request = urllib.request.Request(url, headers={"User-Agent": "LensLab/1.0 (scientific validation)"})
    with urllib.request.urlopen(request, timeout=120) as response:
        data = response.read()
    destination.write_bytes(data)
    return destination


def _record(checks: list[dict[str, Any]], name: str, passed: bool, details: dict[str, Any]) -> None:
    checks.append({"name": name, "passed": bool(passed), **details})


def _validate_plant(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    path = _download(PLANT_URL, cache / "plant_timelapse.webm", refresh=refresh)
    started = time.time()
    result = analyze_video_lab(
        path, (268, 158, 102, 62), mode="growth", analysis_id="frontier-plant-timelapse"
    )
    measured = {item["id"]: item for item in result["measurements"]}
    area_change = measured.get("area-change", {}).get("value")
    growth_rate = measured.get("growth-rate", {}).get("value")
    doubling = measured.get("doubling-time", {}).get("value")
    r2 = measured.get("growth-r2", {}).get("value")
    area_series = next((item for item in result["series"] if item["id"] == "area"), {"points": []})
    first_area = area_series["points"][0][1] if area_series["points"] else None
    last_area = area_series["points"][-1][1] if area_series["points"] else None
    passed = (
        result["tracking"]["status"] in ("ok", "degraded")
        and area_change is not None and area_change > 1000.0
        and first_area is not None and last_area is not None and last_area > first_area > 0
        and growth_rate is not None and growth_rate > 0.0
        and doubling is not None and doubling > 0.0
    )
    _record(checks, "plant_timelapse_growth_segmentation", passed, {
        "source": "Wikimedia Commons Arabidopsis growth-chamber time-lapse",
        "elapsed_s": round(time.time() - started, 2),
        "tracked_frames": result["tracking"]["tracked_frame_count"],
        "sampled_frames": result["tracking"].get("sampled_frame_count"),
        "frame_stride": result["tracking"].get("frame_stride"),
        "area_first_px2": first_area,
        "area_last_px2": last_area,
        "area_change_percent": area_change,
        "growth_rate_per_s": growth_rate,
        "doubling_time_s": doubling,
        "log_linear_r2": r2,
        "warnings": result["warnings"],
        "note": "timestamps are source playback seconds; exponential R² is reported honestly even when growth changes regime",
    })
    return {
        "tracked_frames": result["tracking"]["tracked_frame_count"],
        "area_first_px2": first_area,
        "area_last_px2": last_area,
        "growth_rate_per_s": growth_rate,
        "doubling_time_s": doubling,
        "r2": r2,
    }


def _validate_chemistry(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    path = _download(CHEMISTRY_URL, cache / "chemistry_traffic_light.webm", refresh=refresh)
    started = time.time()
    color = analyze_video_lab(
        path, (220, 235, 240, 105), mode="color", analysis_id="frontier-chemical-traffic-light-color"
    )
    photometry = analyze_video_lab(
        path, (220, 235, 240, 105), mode="photometry", analysis_id="frontier-chemical-traffic-light-photometry"
    )
    color_measured = {item["id"]: item for item in color["measurements"]}
    light_measured = {item["id"]: item for item in photometry["measurements"]}
    delta_e = color_measured.get("delta-e-max", {}).get("value")
    variability = light_measured.get("relative-variability", {}).get("value")
    period = light_measured.get("period", {}).get("value")
    r2 = light_measured.get("periodicity-r2", {}).get("value")
    passed = (
        color["tracking"]["status"] in ("ok", "degraded")
        and delta_e is not None and delta_e > 20.0
        and photometry["tracking"]["status"] in ("ok", "degraded")
        and variability is not None and variability > 5.0
        and any("calibrated" in item for item in color["limitations"])
    )
    _record(checks, "chemistry_traffic_light_colour_and_lightcurve", passed, {
        "source": "Wikimedia Commons Chemical traffic light.webm",
        "elapsed_s": round(time.time() - started, 2),
        "color_tracked_frames": color["tracking"]["tracked_frame_count"],
        "color_stride": color["tracking"].get("frame_stride"),
        "peak_delta_e_cie76": delta_e,
        "brightness_change_percent": color_measured.get("brightness-change", {}).get("value"),
        "lightcurve_variability_percent": variability,
        "weak_period_estimate_s": period,
        "periodicity_r2": r2,
        "photometry_warnings": photometry["warnings"],
        "note": "chemical traffic-light oscillations are not assumed sinusoidal; weak periodicity is reported with its low R² rather than hidden",
    })
    return {
        "peak_delta_e": delta_e,
        "variability_percent": variability,
        "period_s": period,
        "periodicity_r2": r2,
    }


def _validate_pendulum(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    path = _download(PENDULUM_URL, cache / "blocked_pendulum.webm", refresh=refresh)
    capture = cv2.VideoCapture(str(path))
    ok, frame = capture.read()
    capture.release()
    if not ok or frame is None:
        raise RuntimeError("pendulum video contains no decodable frames")
    hsv = cv2.cvtColor(frame, cv2.COLOR_BGR2HSV)
    mask = cv2.inRange(hsv, (20, 80, 100), (40, 255, 255))
    count, _labels, stats, _centroids = cv2.connectedComponentsWithStats(mask)
    components = sorted(
        ((int(stats[i, cv2.CC_STAT_AREA]), stats[i, :4].tolist()) for i in range(1, count)),
        reverse=True,
    )
    if not components:
        raise RuntimeError("could not locate yellow pendulum bob in first frame")
    _area, box = components[0]
    x, y, w, h = box
    pad = 8
    bbox = (max(0, x - pad), max(0, y - pad), w + 2 * pad, h + 2 * pad)
    started = time.time()
    result = analyze_video_lab(
        path, bbox, mode="motion", mass_kg=0.2, analysis_id="frontier-blocked-pendulum"
    )
    measured = {item["id"]: item for item in result["measurements"]}
    period = measured.get("oscillation-period", {}).get("value")
    peak_speed = measured.get("peak-speed", {}).get("value")
    suppressed = "gravity" not in measured and "bounce-count" not in measured
    passed = (
        result["tracking"]["status"] == "ok"
        and result["tracking"]["tracked_frame_count"] == result["tracking"].get("sampled_frame_count")
        and period is not None and period > 0.0
        and peak_speed is not None and peak_speed > 0.0
        and "physics_oscillation" in result["domain_results"]
        and suppressed
    )
    _record(checks, "pendulum_motion_and_oscillation", passed, {
        "source": "Wikimedia Commons Blocked-pendulum-slow-motion.webm",
        "elapsed_s": round(time.time() - started, 2),
        "selection_bbox": list(bbox),
        "tracked_frames": result["tracking"]["tracked_frame_count"],
        "peak_speed_px_s": peak_speed,
        "peak_acceleration_px_s2": measured.get("peak-acceleration", {}).get("value"),
        "peak_momentum": measured.get("peak-momentum", {}).get("value"),
        "oscillation_period_s": period,
        "oscillation_period_half_width_s": measured.get("oscillation-period", {}).get("uncertainty"),
        "ballistic_metrics_suppressed": suppressed,
        "warnings": result["warnings"],
        "note": "period is in source slow-motion playback seconds; constrained pendulum motion must not be reported as free-fall gravity",
    })
    return {
        "tracked_frames": result["tracking"]["tracked_frame_count"],
        "peak_speed_px_s": peak_speed,
        "oscillation_period_s": period,
        "ballistic_suppressed": suppressed,
    }


def _ensure_microscopy_video(cache: Path, *, frames: int = 60, refresh: bool = False) -> Path:
    frames_dir = cache / "trackpy_bulk_water"
    frames_dir.mkdir(parents=True, exist_ok=True)
    for index in range(frames):
        destination = frames_dir / f"bulk_water_{index:03d}.png"
        _download(TRACKPY_FRAME_URL.format(index=index), destination, refresh=refresh)
    video_path = cache / "trackpy_bulk_water_60.avi"
    if video_path.exists() and video_path.stat().st_size > 0 and not refresh:
        return video_path
    writer = cv2.VideoWriter(
        str(video_path), cv2.VideoWriter_fourcc(*"MJPG"), 24.0, (640, 424)
    )
    if not writer.isOpened():
        raise RuntimeError("MJPG encoder unavailable for microscopy validation video")
    try:
        for index in range(frames):
            frame = cv2.imread(str(frames_dir / f"bulk_water_{index:03d}.png"), cv2.IMREAD_COLOR)
            if frame is None:
                raise RuntimeError(f"could not decode microscopy frame {index}")
            writer.write(frame)
    finally:
        writer.release()
    return video_path


def _validate_microscopy(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    video = _ensure_microscopy_video(cache, refresh=refresh)
    started = time.time()
    # README: 1 micron = 2.85 pixels -> 2.85e6 pixels per metre, 24 fps.
    result = analyze_video_lab(
        video,
        mode="particles",
        parameters={
            "polarity": "dark",
            "min_area": 4,
            "max_area": 120,
            "threshold_sigma": 4.0,
            "blur_sigma": 2.5,
            "background_sigma": 24.0,
            "max_blobs": 300,
            "min_points": 10,
            "max_missing": 2,
            "max_distance_px": 8,
        },
        calibration={
            "reference_px": 2.85e6,
            "reference_m": 1.0,
            "origin_x": 0.0,
            "origin_y": 0.0,
        },
        analysis_id="frontier-trackpy-latex-spheres",
    )
    measured = {item["id"]: item for item in result["measurements"]}
    diffusion_value = measured.get("diffusion-coefficient", {}).get("value")
    diffusion_um2_s = diffusion_value * 1e12 if diffusion_value is not None else None
    alpha = measured.get("anomalous-exponent", {}).get("value")
    r2 = measured.get("msd-fit-r2", {}).get("value")
    track_count = measured.get("particle-count", {}).get("value")
    # Stokes-Einstein for 1 micron diameter spheres in water: ~0.49 um^2/s at
    # 25 C (eta=0.89 mPa s) and ~0.44 um^2/s at 20 C (eta=1.00 mPa s).
    reference_low, reference_high = 0.35, 0.65
    passed = (
        track_count is not None and track_count >= 50
        and diffusion_um2_s is not None and reference_low <= diffusion_um2_s <= reference_high
        and alpha is not None and 0.75 <= alpha <= 1.3
        and r2 is not None and r2 >= 0.9
    )
    _record(checks, "microscopy_latex_sphere_diffusion", passed, {
        "source": "soft-matter/trackpy-examples bulk_water (1 micron latex spheres, 24 fps, 1 micron = 2.85 px)",
        "elapsed_s": round(time.time() - started, 2),
        "tracks": track_count,
        "diffusion_coefficient_um2_s": diffusion_um2_s,
        "stokes_einstein_reference_um2_s": [0.436, 0.491],
        "acceptance_range_um2_s": [reference_low, reference_high],
        "anomalous_exponent": alpha,
        "msd_fit_r2": r2,
        "mean_speed_um_s": measured.get("mean-speed", {}).get("value", 0) * 1e6 if measured.get("mean-speed", {}).get("value") is not None else None,
        "warnings": result["warnings"][:5],
        "note": "reference is approximate Stokes-Einstein for 1 um diameter spheres in water at 20-25 C; validation video is 60 frames (2.5 s)",
    })
    return {
        "tracks": track_count,
        "diffusion_coefficient_um2_s": diffusion_um2_s,
        "anomalous_exponent": alpha,
        "msd_fit_r2": r2,
    }


def _validate_tess(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    path = _download(TESS_LIGHTCURVE_URL, cache / "lc_2022sfe_cleaned.txt", refresh=refresh)
    rows: list[tuple[float, float, float]] = []
    for line in path.read_text(errors="replace").splitlines():
        if line.startswith("#") or not line.strip():
            continue
        parts = line.split()
        if len(parts) < 4:
            continue
        try:
            t = float(parts[0])
            flux = float(parts[2])
            err = float(parts[3])
        except ValueError:
            continue
        if all(math.isfinite(value) for value in (t, flux, err)):
            rows.append((t, flux, err))
    started = time.time()
    finite_flux = [row[1] for row in rows]
    times = [row[0] for row in rows]
    result = analyze_domain(
        "astronomy", "periodicity",
        input_spec={"type": "series", "x": times, "y": finite_flux},
        parameters={
            "x_label": "BTJD",
            "y_label": "cts_per_s",
            "min_period": 0.05,
            "max_period": 13.5,
            "frequency_grid": 700,
            "bootstrap_samples": 16,
            "seed": 3,
            "confidence_level": 0.95,
        },
        analysis_id="frontier-tess-lc-2022sfe",
    )
    measured = {item["id"]: item for item in result["measurements"]}
    def scalar(identifier: str) -> float | None:
        value = measured.get(identifier, {}).get("value")
        if isinstance(value, list):
            return float(value[0]) if value else None
        return float(value) if isinstance(value, (int, float)) and math.isfinite(float(value)) else None
    period = scalar("periodicity-period")
    amplitude = scalar("periodicity-amplitude")
    r2 = scalar("periodicity-r-squared")
    passed = (
        len(rows) >= 3000
        and period is not None and period > 0.0
        and amplitude is not None and amplitude > 0.0
        and r2 is not None and 0.0 <= r2 <= 1.0
    )
    _record(checks, "astronomy_tess_real_lightcurve", passed, {
        "source": "MIT TESS public transient light curve lc_2022sfe_cleaned",
        "elapsed_s": round(time.time() - started, 2),
        "valid_rows": len(rows),
        "span_btjd": float(times[-1] - times[0]) if times else None,
        "flux_median": statistics.median(finite_flux) if finite_flux else None,
        "period_btjd": period,
        "amplitude_flux": amplitude,
        "sinusoid_r2": r2,
        "warnings": result["warnings"],
        "note": "real TESS light curve with negative background-subtracted fluxes and outliers; a finite single-sinusoid fit is checked but a weak R² is not treated as a detection",
    })
    return {
        "rows": len(rows),
        "period_btjd": period,
        "amplitude": amplitude,
        "r2": r2,
    }


def run_validation(cache: Path, *, refresh: bool = False) -> dict[str, Any]:
    started = time.time()
    cache.mkdir(parents=True, exist_ok=True)
    checks: list[dict[str, Any]] = []
    domains: dict[str, Any] = {}
    validators = [
        ("plant", _validate_plant),
        ("chemistry", _validate_chemistry),
        ("pendulum", _validate_pendulum),
        ("microscopy", _validate_microscopy),
        ("astronomy", _validate_tess),
    ]
    for name, validator in validators:
        try:
            domains[name] = validator(cache, checks, refresh)
        except Exception as error:  # noqa: BLE001 - report per-domain failure
            _record(checks, f"{name}_validator_error", False, {"error": f"{type(error).__name__}: {error}"})
    passed = all(item["passed"] for item in checks)
    return {
        "schema_version": 1,
        "report_kind": "frontier_validation",
        "generated_at_utc": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime()),
        "versions": runtime_versions(),
        "cache_directory": str(cache),
        "sources": SOURCES,
        "elapsed_s": round(time.time() - started, 3),
        "summary": {
            "checks_passed": sum(1 for item in checks if item["passed"]),
            "checks_total": len(checks),
            "failed_checks": [item["name"] for item in checks if not item["passed"]],
            "passed": passed,
        },
        "domains": domains,
        "checks": checks,
        "limitations": [
            "real-video validation measures operational measurements on public clips, not annotated ground truth for every frame",
            "microscopy diffusion is compared with an approximate Stokes-Einstein reference for 1 micron spheres in water at 20-25 C and a 2.5 s clip",
            "plant timelapse timestamps are video playback seconds, not days; growth rate units follow the video clock",
            "the TESS target is a real light curve, not guaranteed to be strongly periodic; a low-R2 period is reported as a weak fit",
            "availability depends on upstream Wikimedia/GitHub/MIT TESS URLs",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch real videos/data and stress-test LensLab frontier modes.")
    parser.add_argument("--cache-dir", default="var/real-data", help="Download cache directory")
    parser.add_argument("--output", default="docs/frontier_validation_report.json", help="JSON report output path")
    parser.add_argument("--refresh", action="store_true", help="Re-download source files")
    args = parser.parse_args(argv)
    report = run_validation(Path(args.cache_dir), refresh=args.refresh)
    output = Path(args.output)
    output.parent.mkdir(parents=True, exist_ok=True)
    output.write_text(json.dumps(report, indent=2) + "\n")
    summary = report["summary"]
    print(
        f"Frontier validation: {summary['checks_passed']}/{summary['checks_total']} checks passed "
        f"in {report['elapsed_s']:.1f}s -> {output}"
    )
    for item in report["checks"]:
        print(("PASS" if item["passed"] else "FAIL"), item["name"])
        if not item["passed"]:
            print("  ", json.dumps(item)[:400])
    return 0 if summary["passed"] else 1


if __name__ == "__main__":
    sys.exit(main())
