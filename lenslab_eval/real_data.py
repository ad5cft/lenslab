"""Real-data validation across internet-sourced scientific datasets.

Downloads public datasets into a cache directory (never into source control by
default) and exercises LensLab domain modules, audio decoding, and video
tracking against known reference values / internal consistency checks.

Run:
    lenslab-validate-real --output docs/real_data_validation_report.json
"""

from __future__ import annotations

import argparse
import csv
import datetime as dt
import io
import json
import math
import statistics
import time
import urllib.request
import wave
from pathlib import Path
from typing import Any

from lenslab_domains import analyze_domain
from lenslab_eval.real_footage import run_real_footage_benchmark
from lenslab_eval.versions import runtime_versions
from lenslab_video import probe_wav, track_bright_blob, track_motion_blobs, wav_envelope
from lenslab_video.timing import source_timing_from_points

RDATASETS = "https://raw.githubusercontent.com/vincentarelbundock/Rdatasets/master/csv/datasets/"
SPECTRAPEPPER = "https://raw.githubusercontent.com/spectrapepper/spectrapepper/main/spectrapepper/datasets/"
STRESS_STRAIN = "https://raw.githubusercontent.com/melyndaschreiber/Stress_and_Strain/master/www/"
SCIPY_IO = "https://raw.githubusercontent.com/scipy/scipy/main/scipy/io/tests/data/"
SAM2_GALLERY = "https://raw.githubusercontent.com/facebookresearch/sam2/main/demo/data/gallery/"

NOAA_TIDE_URL = (
    "https://api.tidesandcurrents.noaa.gov/api/prod/datagetter?"
    "begin_date=20260101&end_date=20260116&station=9414290&product=water_level"
    "&datum=MSL&units=metric&time_zone=gmt&format=csv&application=LensLab"
)
NOAA_CO2_URL = "https://gml.noaa.gov/webdata/ccgg/trends/co2/co2_mm_mlo.csv"
EFEL_BASIC = "https://raw.githubusercontent.com/BlueBrain/eFEL/master/tests/testdata/basic/"

SOURCES: dict[str, dict[str, str]] = {
    "Rdatasets": {
        "url": "https://github.com/vincentarelbundock/Rdatasets",
        "datasets": "Puromycin, ChickWeight, Indometh, DNase, sunspot.year, sunspot.month",
        "note": "Mirror of R datasets package CSV exports; fetched at runtime for validation only.",
    },
    "NOAA_GML_CO2": {
        "url": "https://gml.noaa.gov/ccgg/trends/data.html",
        "license": "U.S. Government public data (NOAA GML)",
        "datasets": "co2_mm_mlo.csv (Mauna Loa monthly mean CO2, 1958-present)",
        "note": "Real atmospheric CO2 record with accelerating linear trend and annual seasonal cycle.",
    },
    "BlueBrain_eFEL": {
        "url": "https://github.com/BlueBrain/eFEL",
        "license": "LGPL-3.0 (eFEL test fixtures; fetched at runtime, not vendored)",
        "datasets": "spike_outside_stim.txt, mean_frequency_1.txt, spiking_from_beginning_to_end.txt, sagtrace_1.txt",
        "note": "Reference neuron voltage traces with known spike counts in eFEL regression tests; repeat timestamps exercise real export quirks.",
    },
    "SpectraPepper": {
        "url": "https://github.com/spectrapepper/spectrapepper",
        "license": "MIT code (see repository for dataset provenance)",
        "datasets": "spectras.txt",
        "note": "196 real Raman spectra with 1024-point axis.",
    },
    "Stress_and_Strain": {
        "url": "https://github.com/melyndaschreiber/Stress_and_Strain",
        "license": "MIT",
        "datasets": "ABS/HIPS/PLA tensile test CSV and summary tables",
        "note": "3D-printed tensile specimens (ABS, HIPS, PLA) with automatic Young's modulus.",
    },
    "NOAA_CO-OPS": {
        "url": NOAA_TIDE_URL,
        "license": "U.S. Government public data",
        "datasets": "San Francisco station 9414290 water level, 2026-01-01..2026-01-16, 6-min",
        "note": "Mixed semidiurnal tide; principal lunar M2 constituent period ~12.4206 h.",
    },
    "SciPy_io_tests": {
        "url": "https://github.com/scipy/scipy/tree/main/scipy/io/tests/data",
        "license": "BSD-3-Clause (SciPy)",
        "datasets": "test-44100Hz-le-1ch-4bytes.wav, test-8000Hz-le-2ch-1byteu.wav",
        "note": "Real WAV format fixtures fetched at runtime.",
    },
    "SAM2_gallery": {
        "url": "https://github.com/facebookresearch/sam2",
        "license": "Apache-2.0 code; third-party media (fetched at runtime, not vendored)",
        "datasets": "01_dog, 02_cups, 03_blocks, 04_coffee, 05_default_juggle MP4 clips",
        "note": "Real-world video clips for decode/tracking robustness and juggle smoke benchmark.",
    },
}


def _download(url: str, destination: Path, *, refresh: bool = False, timeout: float = 120.0) -> Path:
    if destination.is_file() and destination.stat().st_size > 0 and not refresh:
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    request = urllib.request.Request(url, headers={"User-Agent": "LensLabRealDataValidation/1.0"})
    temporary = destination.with_suffix(destination.suffix + ".part")
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            with temporary.open("wb") as handle:
                while True:
                    chunk = response.read(1024 * 1024)
                    if not chunk:
                        break
                    handle.write(chunk)
        temporary.replace(destination)
    except Exception:
        temporary.unlink(missing_ok=True)
        raise
    if destination.stat().st_size == 0:
        raise RuntimeError(f"downloaded empty file from {url}")
    return destination


def _read_csv(path: Path) -> list[dict[str, str]]:
    with path.open(newline="", encoding="utf-8-sig") as handle:
        reader = csv.DictReader(handle)
        rows = []
        for row in reader:
            rows.append({str(key).strip(): (value.strip() if isinstance(value, str) else value) for key, value in row.items() if key is not None})
        return rows


def _csv_text(rows: list[dict[str, str]], columns: list[str]) -> str:
    lines = [",".join(columns)]
    for row in rows:
        lines.append(",".join(str(row[column]) for column in columns))
    return "\n".join(lines) + "\n"


def _measurements(result: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {item["id"]: item for item in result["measurements"]}


def _relative_error(observed: float, reference: float) -> float:
    return abs(observed - reference) / abs(reference) if reference != 0 else abs(observed)


def _record(checks: list[dict[str, Any]], name: str, passed: bool, details: dict[str, Any] | None = None) -> None:
    checks.append({"name": name, "passed": bool(passed), **(details or {})})


def _validate_chemistry(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    spectra_path = _download(SPECTRAPEPPER + "spectras.txt", cache / "spectras.txt", refresh=refresh)
    lines = spectra_path.read_text().splitlines()
    x_axis = [float(value) for value in lines[0].split()]
    spectra_lines = lines[1:]
    processed = failures = total_peaks = quantified_centers = bad_fits = 0
    center_raw_diffs: list[float] = []
    relative_diffs: list[float] = []
    peak_counts: list[int] = []
    started = time.perf_counter()
    for index, line in enumerate(spectra_lines):
        values = [float(token) for token in line.split()]
        if len(values) != len(x_axis):
            failures += 1
            continue
        try:
            result = analyze_domain(
                "chemistry", "spectrum",
                input_spec={"type": "series", "x": x_axis, "y": values},
                parameters={"min_prominence_fraction": 0.03, "max_peaks": 8},
                analysis_id=f"raman-{index}",
            )
        except Exception:  # noqa: BLE001 - report aggregate failures
            failures += 1
            continue
        processed += 1
        measured = _measurements(result)
        peak_counts.append(int(measured["spectrum-peak-count"]["value"][0]))
        for peak_number, model in enumerate(result["models"], start=1):
            total_peaks += 1
            center_item = measured[f"peak-{peak_number}-center"]
            if center_item["uncertainty_status"]["status"] == "quantified":
                quantified_centers += 1
            fwhm_item = measured[f"peak-{peak_number}-fwhm"]
            fwhm_value = fwhm_item["value"][0] if fwhm_item["value"] is not None else None
            start_index, end_index = model["region_indices"]
            center = float(model["center"])
            if model.get("fit_ok"):
                baseline_indices = model.get("local_baseline_indices") or [start_index, end_index]
                low_bound = min(x_axis[baseline_indices[0]], x_axis[baseline_indices[1]])
                high_bound = max(x_axis[baseline_indices[0]], x_axis[baseline_indices[1]])
                if (
                    not math.isfinite(center)
                    or center < low_bound - 1e-9
                    or center > high_bound + 1e-9
                    or fwhm_value is None
                    or fwhm_value <= 0.0
                    or fwhm_value > abs(x_axis[end_index] - x_axis[start_index]) * 1.3
                ):
                    bad_fits += 1
            raw_index = max(range(start_index, end_index + 1), key=lambda j: values[j])
            raw_center = x_axis[raw_index]
            difference = abs(center - raw_center)
            center_raw_diffs.append(difference)
            if fwhm_value and fwhm_value > 0:
                relative_diffs.append(difference / fwhm_value)
    elapsed = time.perf_counter() - started
    quantified_fraction = quantified_centers / total_peaks if total_peaks else 0.0
    median_relative = statistics.median(relative_diffs) if relative_diffs else None
    p95_relative = sorted(relative_diffs)[int(0.95 * (len(relative_diffs) - 1))] if relative_diffs else None
    _record(checks, "chemistry_real_spectra_processed", failures == 0 and processed == len(spectra_lines), {
        "spectra": len(spectra_lines), "processed": processed, "failures": failures,
        "elapsed_s": round(elapsed, 3),
    })
    _record(checks, "chemistry_real_peak_fit_consistency", bad_fits == 0, {"bad_fits": bad_fits, "total_peaks": total_peaks})
    _record(checks, "chemistry_real_peak_quantification", quantified_fraction >= 0.95, {
        "quantified_centers": quantified_centers, "total_peaks": total_peaks,
        "fraction": round(quantified_fraction, 4),
    })
    _record(
        checks,
        "chemistry_peak_center_vs_raw_maximum",
        median_relative is not None and median_relative <= 0.15 and p95_relative is not None and p95_relative <= 0.35,
        {
            "median_abs_center_vs_raw_max": round(statistics.median(center_raw_diffs), 4),
            "median_diff_over_fwhm": round(median_relative, 4) if median_relative is not None else None,
            "p95_diff_over_fwhm": round(p95_relative, 4) if p95_relative is not None else None,
            "note": "raw local maximum is an internal proxy, not independent chemical ground truth",
        },
    )
    return {
        "dataset": "SpectraPepper real Raman spectra (196 x 1024)",
        "spectra_processed": processed,
        "failures": failures,
        "total_peaks": total_peaks,
        "quantified_centers": quantified_centers,
        "quantified_fraction": round(quantified_fraction, 4),
        "bad_fits": bad_fits,
        "median_abs_center_vs_raw_max": round(statistics.median(center_raw_diffs), 4),
        "median_diff_over_fwhm": round(median_relative, 4) if median_relative is not None else None,
        "p95_diff_over_fwhm": round(p95_relative, 4) if p95_relative is not None else None,
        "peak_count_range": [min(peak_counts), max(peak_counts)] if peak_counts else None,
    }


def _validate_biology(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    puromycin_path = _download(RDATASETS + "Puromycin.csv", cache / "Puromycin.csv", refresh=refresh)
    rows = _read_csv(puromycin_path)
    references = {
        "treated": {"vmax": 212.6837, "km": 0.06412},
        "untreated": {"vmax": 160.2800, "km": 0.04771},
    }
    puromycin_report: dict[str, Any] = {}
    for state, reference in references.items():
        subset = [row for row in rows if row.get("state") == state]
        # Keep a text metadata column to exercise flexible real-world CSV parsing.
        csv_text = "rownames,conc,rate,state\n" + "\n".join(
            f"{row['rownames']},{row['conc']},{row['rate']},{row['state']}" for row in subset
        ) + "\n"
        result = analyze_domain(
            "biology", "michaelis_menten",
            input_spec={"type": "csv", "csv_text": csv_text},
            parameters={"x_column": "conc", "y_column": "rate", "confidence_level": 0.95},
            analysis_id=f"puromycin-{state}",
        )
        measured = _measurements(result)
        vmax = measured["mm-vmax"]["value"][0]
        km = measured["mm-km"]["value"][0]
        vmax_ci = measured["mm-vmax"]["uncertainty"]
        km_ci = measured["mm-km"]["uncertainty"]
        vmax_rel = _relative_error(vmax, reference["vmax"])
        km_rel = _relative_error(km, reference["km"])
        vmax_covered = vmax_ci is not None and abs(vmax - reference["vmax"]) <= vmax_ci[0]
        km_covered = km_ci is not None and abs(km - reference["km"]) <= km_ci[0]
        _record(checks, f"biology_puromycin_{state}_accuracy", vmax_rel <= 0.02 and km_rel <= 0.02, {
            "vmax": vmax, "reference_vmax": reference["vmax"], "vmax_relative_error": vmax_rel,
            "km": km, "reference_km": reference["km"], "km_relative_error": km_rel,
            "vmax_ci_contains_reference": vmax_covered, "km_ci_contains_reference": km_covered,
            "r_squared": measured["mm-fit-r-squared"]["value"][0],
        })
        puromycin_report[state] = {
            "vmax": vmax, "km": km, "vmax_relative_error": vmax_rel, "km_relative_error": km_rel,
            "vmax_ci": vmax_ci, "km_ci": km_ci, "r_squared": measured["mm-fit-r-squared"]["value"][0],
        }

    dnase_path = _download(RDATASETS + "DNase.csv", cache / "DNase.csv", refresh=refresh)
    dnase_rows = _read_csv(dnase_path)
    runs = sorted({row["Run"] for row in dnase_rows}, key=int)
    dnase_vmax: list[float] = []
    dnase_km: list[float] = []
    dnase_r2: list[float] = []
    dnase_failures: list[str] = []
    for run in runs:
        subset = [row for row in dnase_rows if row["Run"] == run]
        try:
            result = analyze_domain(
                "biology", "michaelis_menten",
                input_spec={"type": "csv", "csv_text": _csv_text(subset, ["conc", "density"])},
                analysis_id=f"dnase-{run}",
            )
            measured = _measurements(result)
            vmax = measured["mm-vmax"]["value"][0]
            km = measured["mm-km"]["value"][0]
            if not (math.isfinite(vmax) and math.isfinite(km) and vmax > 0 and km > 0):
                dnase_failures.append(run)
                continue
            dnase_vmax.append(vmax)
            dnase_km.append(km)
            dnase_r2.append(measured["mm-fit-r-squared"]["value"][0])
        except Exception as error:  # noqa: BLE001
            dnase_failures.append(f"{run}:{error}")
    vmax_cv = statistics.stdev(dnase_vmax) / statistics.mean(dnase_vmax) if len(dnase_vmax) > 1 else None
    km_cv = statistics.stdev(dnase_km) / statistics.mean(dnase_km) if len(dnase_km) > 1 else None
    _record(
        checks,
        "biology_dnase_all_runs",
        not dnase_failures and len(dnase_vmax) == len(runs) and min(dnase_r2) >= 0.95,
        {
            "runs": len(runs), "successful": len(dnase_vmax), "failures": dnase_failures,
            "vmax_range": [min(dnase_vmax), max(dnase_vmax)] if dnase_vmax else None,
            "km_range": [min(dnase_km), max(dnase_km)] if dnase_km else None,
            "r_squared_min": min(dnase_r2) if dnase_r2 else None,
            "vmax_cv": vmax_cv, "km_cv": km_cv,
        },
    )

    chick_path = _download(RDATASETS + "ChickWeight.csv", cache / "ChickWeight.csv", refresh=refresh)
    chick_rows = _read_csv(chick_path)
    chicks = sorted({row["Chick"] for row in chick_rows}, key=int)
    eligible = 0
    growth_failures: list[str] = []
    rates: list[float] = []
    r2_values: list[float] = []
    for chick in chicks:
        subset = [row for row in chick_rows if row["Chick"] == chick]
        if len(subset) < 4:
            continue
        eligible += 1
        try:
            result = analyze_domain(
                "biology", "growth",
                input_spec={"type": "csv", "csv_text": _csv_text(subset, ["Time", "weight"])},
                analysis_id=f"chick-{chick}",
            )
            measured = _measurements(result)
            rate = measured["growth-rate"]["value"][0]
            if rate is None or rate <= 0:
                growth_failures.append(chick)
                continue
            rates.append(rate)
            r2_values.append(measured["growth-log-fit-r-squared"]["value"][0])
        except Exception as error:  # noqa: BLE001
            growth_failures.append(f"{chick}:{error}")
    _record(
        checks,
        "biology_chickweight_all_eligible_chicks",
        not growth_failures and len(rates) == eligible,
        {
            "chicks_total": len(chicks), "eligible_with_ge4_points": eligible, "successful": len(rates),
            "failures": growth_failures[:5],
            "growth_rate_range_per_day": [min(rates), max(rates)] if rates else None,
            "median_doubling_time_days": round(math.log(2) / statistics.median(rates), 3) if rates else None,
            "r_squared_median": round(statistics.median(r2_values), 4) if r2_values else None,
        },
    )
    return {
        "puromycin_reference_fit": puromycin_report,
        "dnase": {
            "runs": len(runs), "successful": len(dnase_vmax), "vmax_cv": vmax_cv, "km_cv": km_cv,
            "r_squared_min": min(dnase_r2) if dnase_r2 else None,
            "note": "Lineweaver-Burk linearization previously gave indeterminate/failed runs; NLS recovers all runs",
        },
        "chickweight": {
            "chicks_total": len(chicks), "eligible": eligible, "successful": len(rates),
            "median_doubling_time_days": round(math.log(2) / statistics.median(rates), 3) if rates else None,
            "r_squared_median": round(statistics.median(r2_values), 4) if r2_values else None,
        },
    }


def _validate_physics(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    indometh_path = _download(RDATASETS + "Indometh.csv", cache / "Indometh.csv", refresh=refresh)
    rows = _read_csv(indometh_path)
    subjects = sorted({row["Subject"] for row in rows}, key=int)
    half_lives: list[float] = []
    r2_values: list[float] = []
    warnings_count = 0
    failures: list[str] = []
    for subject in subjects:
        subset = [row for row in rows if row["Subject"] == subject]
        try:
            result = analyze_domain(
                "physics", "decay",
                input_spec={"type": "csv", "csv_text": _csv_text(subset, ["time", "conc"])},
                analysis_id=f"indometh-{subject}",
            )
            measured = _measurements(result)
            half_life = measured["decay-half-life"]["value"][0]
            if half_life is None or not math.isfinite(half_life) or half_life <= 0:
                failures.append(subject)
                continue
            half_lives.append(half_life)
            r2_values.append(measured["decay-log-fit-r-squared"]["value"][0])
            if result["warnings"]:
                warnings_count += 1
        except Exception as error:  # noqa: BLE001
            failures.append(f"{subject}:{error}")
    _record(checks, "physics_indometh_all_subjects", not failures and len(half_lives) == len(subjects), {
        "subjects": len(subjects), "successful": len(half_lives), "failures": failures,
        "half_life_hours_range": [min(half_lives), max(half_lives)] if half_lives else None,
        "r_squared_range": [min(r2_values), max(r2_values)] if r2_values else None,
        "subjects_with_misspecification_warning": warnings_count,
    })
    _record(
        checks,
        "physics_indometh_misspecification_warning",
        warnings_count == len(subjects),
        {"warnings_count": warnings_count, "subjects": len(subjects),
         "expectation": "single-exponential R^2 < 0.9 warns on real multi-phase pharmacokinetic decay"},
    )

    tide_path = _download(NOAA_TIDE_URL, cache / "noaa_tide_9414290_202601.csv", refresh=refresh)
    tide_rows = _read_csv(tide_path)
    # Normalize NOAA's spaced headers.
    normalized = []
    for row in tide_rows:
        normalized.append({key.strip(): value for key, value in row.items()})
    xs: list[float] = []
    ys: list[float] = []
    if normalized:
        base = dt.datetime.strptime(normalized[0]["Date Time"], "%Y-%m-%d %H:%M")
        for row in normalized:
            timestamp = dt.datetime.strptime(row["Date Time"], "%Y-%m-%d %H:%M")
            xs.append((timestamp - base).total_seconds() / 3600.0)
            ys.append(float(row["Water Level"]))
    result = analyze_domain(
        "physics", "oscillation",
        input_spec={"type": "series", "x": xs, "y": ys},
        parameters={"min_peak_fraction": 0.1},
        analysis_id="noaa-tide-oscillation",
    )
    measured = _measurements(result)
    period = measured["oscillation-period"]["value"][0]
    period_width = measured["oscillation-period"]["uncertainty"][0]
    m2_reference_hours = 12.4206
    relative_error = _relative_error(period, m2_reference_hours)
    _record(checks, "physics_tide_oscillation_accuracy", relative_error <= 0.01, {
        "recovered_period_hours": period,
        "reference_m2_period_hours": m2_reference_hours,
        "relative_error": relative_error,
        "interval_half_width_hours": period_width,
        "frequency": measured["oscillation-frequency"]["value"][0],
        "peak_events": len(result["events"]),
        "warnings": result["warnings"],
        "note": "NOAA mixed semidiurnal tide is not a pure sinusoid; dominant M2 period recovered despite multi-constituent spectrum",
    })
    return {
        "indometh": {
            "subjects": len(subjects), "half_life_hours_median": round(statistics.median(half_lives), 4) if half_lives else None,
            "r_squared_range": [round(min(r2_values), 4), round(max(r2_values), 4)] if r2_values else None,
            "subjects_with_misspecification_warning": warnings_count,
        },
        "noaa_tide": {
            "station": "9414290", "samples": len(xs),
            "recovered_period_hours": period, "reference_m2_period_hours": m2_reference_hours,
            "relative_error": relative_error, "interval_half_width_hours": period_width,
            "peak_events": len(result["events"]), "warnings": result["warnings"],
        },
    }


def _validate_earth(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    co2_path = _download(NOAA_CO2_URL, cache / "co2_mm_mlo.csv", refresh=refresh)
    rows: list[dict[str, float]] = []
    for line in co2_path.read_text().splitlines():
        if line.startswith("#") or not line.strip():
            continue
        parts = [part.strip() for part in line.split(",")]
        if not parts or parts[0] == "year":
            continue
        try:
            year = int(parts[0])
            month = int(parts[1])
            decimal_date = float(parts[2])
            average = float(parts[3])
            deseasonalized = float(parts[4])
        except (IndexError, ValueError):
            continue
        if 1 <= month <= 12 and all(map(math.isfinite, (decimal_date, average, deseasonalized))):
            rows.append({
                "year": year, "month": month, "decimal_date": decimal_date,
                "average": average, "deseasonalized": deseasonalized,
            })
    csv_text = "time_year,co2_ppm\n" + "\n".join(
        f"{row['decimal_date']},{row['average']}" for row in rows
    ) + "\n"
    result = analyze_domain(
        "earth", "seasonal_trend",
        input_spec={"type": "csv", "csv_text": csv_text},
        parameters={"period": 1.0, "confidence_level": 0.95},
        analysis_id="mauna-loa-co2-seasonal-trend",
    )
    measured = _measurements(result)
    slope = measured["trend-slope"]["value"][0]
    slope_width = measured["trend-slope"]["uncertainty"][0]
    amplitude = measured["seasonal-amplitude"]["value"][0]
    amplitude_width = measured["seasonal-amplitude"]["uncertainty"][0]
    r2 = measured["seasonal-trend-r-squared"]["value"][0]
    # Independent reference: OLS slope over complete-year means of the same
    # NOAA monthly means (removes seasonal cycle by annual aggregation).
    annual: dict[int, list[float]] = {}
    for row in rows:
        annual.setdefault(int(row["year"]), []).append(float(row["average"]))
    annual_means = [
        (year, statistics.mean(values))
        for year, values in sorted(annual.items())
        if len(values) >= 6
    ]
    mean_year = statistics.mean(year for year, _ in annual_means)
    mean_co2 = statistics.mean(value for _, value in annual_means)
    reference_slope = sum(
        (year - mean_year) * (value - mean_co2) for year, value in annual_means
    ) / sum((year - mean_year) ** 2 for year, _ in annual_means)
    slope_relative_error = _relative_error(slope, reference_slope)
    _record(
        checks,
        "earth_noaa_co2_trend_vs_annual_means",
        slope_relative_error <= 0.02 and r2 >= 0.95 and amplitude_width is not None and amplitude_width > 0,
        {
            "samples": len(rows),
            "recovered_trend_ppm_per_year": slope,
            "uncertainty_ppm_per_year": slope_width,
            "reference_annual_mean_ols_slope": reference_slope,
            "relative_error": slope_relative_error,
            "r_squared": r2,
            "warnings": result["warnings"],
            "note": "reference is an independent OLS slope over complete-year NOAA means; seasonal model has one fixed annual harmonic",
        },
    )
    _record(
        checks,
        "earth_noaa_co2_seasonal_cycle",
        2.0 <= amplitude <= 4.0,
        {
            "seasonal_amplitude_ppm": amplitude,
            "uncertainty_ppm": amplitude_width,
            "expected_amplitude_ppm_range": [2.0, 4.0],
            "note": "Mauna Loa seasonal cycle is roughly 3 ppm peak amplitude",
        },
    )
    recent_rows = [row for row in rows if 2015 <= int(row["year"]) <= 2025]
    recent_result = analyze_domain(
        "earth", "seasonal_trend",
        input_spec={
            "type": "series",
            "x": [row["decimal_date"] for row in recent_rows],
            "y": [row["average"] for row in recent_rows],
        },
        parameters={"period": 1.0, "confidence_level": 0.95},
        analysis_id="mauna-loa-co2-recent",
    )
    recent_measured = _measurements(recent_result)
    recent_slope = recent_measured["trend-slope"]["value"][0]
    recent_amplitude = recent_measured["seasonal-amplitude"]["value"][0]
    recent_r2 = recent_measured["seasonal-trend-r-squared"]["value"][0]
    recent_annual = [(year, value) for year, value in annual_means if 2015 <= year <= 2025]
    recent_mean_year = statistics.mean(year for year, _ in recent_annual)
    recent_mean_co2 = statistics.mean(value for _, value in recent_annual)
    recent_reference = sum(
        (year - recent_mean_year) * (value - recent_mean_co2) for year, value in recent_annual
    ) / sum((year - recent_mean_year) ** 2 for year, _ in recent_annual)
    recent_relative_error = _relative_error(recent_slope, recent_reference)
    _record(
        checks,
        "earth_noaa_co2_recent_decade_acceleration",
        recent_slope > slope * 1.25 and recent_relative_error <= 0.05 and recent_r2 >= 0.95,
        {
            "full_record_slope_ppm_per_year": slope,
            "recent_2015_2025_slope_ppm_per_year": recent_slope,
            "recent_reference_annual_mean_slope": recent_reference,
            "recent_relative_error": recent_relative_error,
            "recent_seasonal_amplitude_ppm": recent_amplitude,
            "recent_r_squared": recent_r2,
            "note": "demonstrates a single linear trend across the full record is inadequate for recent growth; the recent window recovers the faster NOAA growth rate",
        },
    )
    return {
        "mauna_loa_co2": {
            "samples": len(rows),
            "first_decimal_date": rows[0]["decimal_date"] if rows else None,
            "last_decimal_date": rows[-1]["decimal_date"] if rows else None,
            "full_record_trend_ppm_per_year": slope,
            "reference_annual_mean_slope": reference_slope,
            "seasonal_amplitude_ppm": amplitude,
            "r_squared": r2,
            "recent_2015_2025_slope_ppm_per_year": recent_slope,
            "recent_reference_slope": recent_reference,
            "recent_r_squared": recent_r2,
            "recent_seasonal_amplitude_ppm": recent_amplitude,
            "warnings": result["warnings"],
        }
    }


def _load_efel_trace(path: Path) -> tuple[list[float], list[float]]:
    xs: list[float] = []
    ys: list[float] = []
    for line in path.read_text().splitlines():
        parts = line.split()
        if len(parts) >= 2:
            try:
                xs.append(float(parts[0]))
                ys.append(float(parts[1]))
            except ValueError:
                continue
    return xs, ys


def _validate_neuroscience(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    report: dict[str, Any] = {}
    trace_names = [
        "spike_outside_stim.txt",
        "mean_frequency_1.txt",
        "spiking_from_beginning_to_end.txt",
        "sagtrace_1.txt",
    ]
    paths = {
        name: _download(EFEL_BASIC + name, cache / name, refresh=refresh)
        for name in trace_names
    }

    # eFEL test_AP_width_spike_before_stim_start: 15 APs total, 13 within
    # stim 700..2700 ms, 2 outside. A fixed -20 mV threshold isolates the APs
    # despite the large subthreshold/stimulus spread that defeats MAD scaling.
    outside_x, outside_y = _load_efel_trace(paths["spike_outside_stim.txt"])
    outside_result = analyze_domain(
        "neuroscience", "spike_rate",
        input_spec={"type": "series", "x": outside_x, "y": outside_y},
        parameters={"time_unit": "ms", "threshold": -20.0},
        analysis_id="efel-spike-outside-stim",
    )
    outside_measured = _measurements(outside_result)
    outside_count = int(outside_measured["spike-count"]["value"][0])
    outside_rate = outside_measured["firing-rate"]["value"][0]
    outside_times = [float(event["time"]) for event in outside_result["events"]]
    in_stim = sum(1 for time in outside_times if 0.7 <= time <= 2.7)
    outside_stim = outside_count - in_stim
    _record(
        checks,
        "neuroscience_efel_spike_outside_stim_counts",
        outside_count == 15 and in_stim == 13 and outside_stim == 2
        and abs(outside_rate - 5.0) < 1e-6,
        {
            "spikes_detected": outside_count,
            "spikes_in_stim_700_2700ms": in_stim,
            "spikes_outside_stim": outside_stim,
            "firing_rate_hz": outside_rate,
            "duration_s": outside_result["models"][0]["duration_s"],
            "reference": "eFEL test expects 15 APs total (13 strict-in-stim, 2 outside)",
        },
    )

    # mean_frequency_1 contains 21,999 extra rows at repeated timestamps
    # (41,491 rows across 19,492 unique samples) and 5 spikes; eFEL strict=False
    # finds 5, strict=True finds 3 in window 600..750 ms.
    mean_x, mean_y = _load_efel_trace(paths["mean_frequency_1.txt"])
    mean_result = analyze_domain(
        "neuroscience", "spike_rate",
        input_spec={"type": "series", "x": mean_x, "y": mean_y},
        parameters={"time_unit": "ms"},
        analysis_id="efel-mean-frequency-1",
    )
    mean_measured = _measurements(mean_result)
    mean_count = int(mean_measured["spike-count"]["value"][0])
    mean_times_ms = [float(event["time"]) * 1000.0 for event in mean_result["events"]]
    mean_strict = sum(1 for time in mean_times_ms if 600.0 <= time <= 750.0)
    collapsed = int(mean_result["models"][0]["duplicate_timestamps_collapsed"])
    _record(
        checks,
        "neuroscience_efel_duplicate_timestamps_mean_frequency",
        mean_count == 5 and mean_strict == 3 and collapsed == 21999
        and any("duplicate timestamp" in warning for warning in mean_result["warnings"]),
        {
            "raw_rows": len(mean_x),
            "unique_samples": len(mean_x) - collapsed,
            "duplicate_timestamps_collapsed": collapsed,
            "spikes_detected": mean_count,
            "spikes_in_600_750ms": mean_strict,
            "warnings": mean_result["warnings"],
            "reference": "eFEL finds 5 spikes total and 3 in the 600..750 ms window",
            "defect_exercised": "duplicate timestamps previously raised a domain error on this real fixture",
        },
    )

    # Trace with 13 clean APs used by eFEL for AP_begin_width regression.
    spike_x, spike_y = _load_efel_trace(paths["spiking_from_beginning_to_end.txt"])
    spike_result = analyze_domain(
        "neuroscience", "spike_rate",
        input_spec={"type": "series", "x": spike_x, "y": spike_y},
        parameters={"time_unit": "ms"},
        analysis_id="efel-spiking-from-beginning-to-end",
    )
    spike_measured = _measurements(spike_result)
    spike_count = int(spike_measured["spike-count"]["value"][0])
    spike_rate = spike_measured["firing-rate"]["value"][0]
    spike_rate_width = spike_measured["firing-rate"]["uncertainty"][0]
    spike_mean_isi = spike_measured["mean-isi"]["value"][0]
    _record(
        checks,
        "neuroscience_efel_spiking_trace",
        spike_count == 13 and abs(spike_rate - 13.0 / 0.19998) < 0.01
        and spike_rate_width is not None and spike_rate_width > 0
        and spike_mean_isi is not None and spike_mean_isi > 0,
        {
            "spikes_detected": spike_count,
            "firing_rate_hz": spike_rate,
            "rate_half_width_hz": spike_rate_width,
            "mean_isi_s": spike_mean_isi,
            "threshold": spike_result["models"][0]["threshold"],
            "reference": "eFEL fixture with 13 APs; 200 ms trace duration",
        },
    )

    # sagtrace_1 repeats 3 trailing/segment-boundary timestamps and has no APs.
    sag_x, sag_y = _load_efel_trace(paths["sagtrace_1.txt"])
    sag_result = analyze_domain(
        "neuroscience", "spike_rate",
        input_spec={"type": "series", "x": sag_x, "y": sag_y},
        parameters={"time_unit": "ms"},
        analysis_id="efel-sagtrace-1",
    )
    sag_measured = _measurements(sag_result)
    sag_count = int(sag_measured["spike-count"]["value"][0])
    sag_collapsed = int(sag_result["models"][0]["duplicate_timestamps_collapsed"])
    _record(
        checks,
        "neuroscience_efel_sagtrace_duplicates_no_spikes",
        sag_count == 0 and sag_collapsed == 3
        and any("no upward threshold crossings" in warning for warning in sag_result["warnings"]),
        {
            "raw_rows": len(sag_x),
            "duplicate_timestamps_collapsed": sag_collapsed,
            "spikes_detected": sag_count,
            "warnings": sag_result["warnings"],
            "note": "subthreshold sag trace has no action potentials; zero-spike path must remain finite and honest",
        },
    )
    report["efel_traces"] = {
        "spike_outside_stim": {
            "spikes": outside_count, "in_stim": in_stim, "outside_stim": outside_stim,
            "rate_hz": outside_rate,
        },
        "mean_frequency_1": {
            "spikes": mean_count, "in_stim": mean_strict, "collapsed_duplicates": collapsed,
        },
        "spiking_from_beginning_to_end": {
            "spikes": spike_count, "rate_hz": spike_rate, "mean_isi_s": spike_mean_isi,
        },
        "sagtrace_1": {
            "spikes": sag_count, "collapsed_duplicates": sag_collapsed,
        },
    }
    return report


def _validate_astronomy(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    results: dict[str, Any] = {}
    periods: list[float] = []
    for name in ("sunspot.year", "sunspot.month"):
        path = _download(RDATASETS + f"{name}.csv", cache / f"{name}.csv", refresh=refresh)
        rows = _read_csv(path)
        result = analyze_domain(
            "astronomy", "periodicity",
            input_spec={"type": "csv", "csv_text": _csv_text(rows, ["time", "value"])},
            parameters={
                "min_period": 5.0, "max_period": 20.0,
                "frequency_grid": 1500, "bootstrap_samples": 32, "seed": 1, "confidence_level": 0.95,
            },
            analysis_id=f"{name}-solar-cycle",
        )
        measured = _measurements(result)
        period = measured["periodicity-period"]["value"][0]
        width = measured["periodicity-period"]["uncertainty"][0]
        r2 = measured["periodicity-r-squared"]["value"][0]
        periods.append(period)
        _record(checks, f"astronomy_{name}_solar_cycle", 10.0 <= period <= 12.0 and width is not None and width > 0, {
            "recovered_period_years": period,
            "uncertainty_years": width,
            "r_squared": r2,
            "warnings": result["warnings"],
            "reference": "Schwabe solar cycle ~11 years (varies and is amplitude-modulated)",
        })
        _record(
            checks,
            f"astronomy_{name}_weak_sinusoid_warning",
            any("little variance" in warning for warning in result["warnings"]),
            {"warnings": result["warnings"]},
        )
        results[name] = {
            "period_years": period, "uncertainty_years": width, "r_squared": r2,
            "warnings": result["warnings"], "observations": len(rows),
        }
    agreement = abs(periods[0] - periods[1]) if len(periods) == 2 else None
    _record(checks, "astronomy_yearly_monthly_agreement", agreement is not None and agreement <= 0.2, {
        "yearly_period": periods[0] if periods else None,
        "monthly_period": periods[1] if len(periods) > 1 else None,
        "difference_years": agreement,
    })
    return {"sunspot_year": results.get("sunspot.year"), "sunspot_month": results.get("sunspot.month")}


def _validate_materials(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    materials_report: dict[str, Any] = {}
    for material in ("ABS", "HIPS", "PLA"):
        summary_path = _download(STRESS_STRAIN + f"{material}Set1.is_tens_Results.csv", cache / f"{material}Set1.csv", refresh=refresh)
        individual_path = _download(STRESS_STRAIN + f"{material}_Left_WT1_NL2_FD30.csv", cache / f"{material}_individual.csv", refresh=refresh)
        summary_rows = list(csv.reader(summary_path.open(encoding="utf-8-sig")))
        header = summary_rows[1]
        modulus_index = next(index for index, value in enumerate(header) if "Modulus" in value)
        reference_modulus = None
        for row in summary_rows:
            if row and row[0].strip() == "Mean":
                reference_modulus = float(row[modulus_index])
                break
        rows = _read_csv(individual_path)
        result = analyze_domain(
            "materials", "stress_strain",
            input_spec={
                "type": "csv",
                "csv_text": "Time_sec,Tensile_Stress_MPa,Strain_m\n" + "\n".join(
                    f"{row['Time_sec']},{row['Tensile_Stress_MPa']},{row['Strain_m']}" for row in rows
                ) + "\n",
            },
            parameters={"strain_max": 0.01, "confidence_level": 0.95},
            analysis_id=f"{material}-tensile",
        )
        measured = _measurements(result)
        modulus = measured["elastic-modulus"]["value"][0]
        width = measured["elastic-modulus"]["uncertainty"][0]
        r2 = measured["stress-strain-r-squared"]["value"][0]
        relative_error = _relative_error(modulus, reference_modulus) if reference_modulus else None
        _record(
            checks,
            f"materials_{material.lower()}_modulus_vs_summary",
            relative_error is not None and relative_error <= 0.10 and r2 >= 0.9,
            {
                "modulus_mpa": modulus,
                "uncertainty_mpa": width,
                "summary_mean_modulus_mpa": reference_modulus,
                "relative_error_vs_summary_mean": relative_error,
                "r_squared": r2,
                "observation_count": result["models"][0]["observation_count"],
                "note": "summary mean is over three specimens; the individual file is a related specimen, so <=10% is a plausibility bound",
            },
        )
        materials_report[material] = {
            "modulus_mpa": modulus, "uncertainty_mpa": width,
            "summary_mean_modulus_mpa": reference_modulus,
            "relative_error": relative_error, "r_squared": r2,
        }
    # Full-curve fit is intentionally reported as misspecified.
    full_rows = _read_csv(cache / "ABS_individual.csv")
    full_result = analyze_domain(
        "materials", "stress_strain",
        input_spec={
            "type": "csv",
            "csv_text": "Tensile_Stress_MPa,Strain_m\n" + "\n".join(
                f"{row['Tensile_Stress_MPa']},{row['Strain_m']}" for row in full_rows
            ) + "\n",
        },
        parameters={"x_column": "Strain_m", "y_column": "Tensile_Stress_MPa"},
        analysis_id="abs-full-curve",
    )
    full_measured = _measurements(full_result)
    full_r2 = full_measured["stress-strain-r-squared"]["value"][0]
    _record(
        checks,
        "materials_full_curve_misspecification_warning",
        full_r2 < 0.8 and any("linear elastic fit R² is low" in warning for warning in full_result["warnings"]),
        {"full_curve_r_squared": full_r2, "warnings": full_result["warnings"]},
    )
    return materials_report


def _validate_audio(cache: Path, checks: list[dict[str, Any]], refresh: bool) -> dict[str, Any]:
    audio_report: dict[str, Any] = {}
    specs = {
        "test-44100Hz-le-1ch-4bytes.wav": {"sample_rate": 44100, "channels": 1, "sample_width_bytes": 4, "frame_count": 4410},
        "test-8000Hz-le-2ch-1byteu.wav": {"sample_rate": 8000, "channels": 2, "sample_width_bytes": 1, "frame_count": 800},
    }
    for filename, expected in specs.items():
        path = _download(SCIPY_IO + filename, cache / filename, refresh=refresh)
        probe = probe_wav(path)
        metadata, series = wav_envelope(path, window_s=0.02, max_points=1000)
        values = [item["value"] for item in series]
        with wave.open(str(path), "rb") as handle:
            header = {
                "sample_rate": handle.getframerate(), "channels": handle.getnchannels(),
                "sample_width_bytes": handle.getsampwidth(), "frame_count": handle.getnframes(),
            }
        matches = all(header[key] == expected[key] for key in expected)
        finite_positive = all(math.isfinite(value) and value >= 0 for value in values) and max(values) > 0
        _record(
            checks,
            f"audio_{filename}_envelope",
            matches and finite_positive and len(series) > 0 and abs(metadata["duration_s"] - header["frame_count"] / header["sample_rate"]) < 1e-6,
            {
                "header": header,
                "duration_s": metadata["duration_s"],
                "envelope_points": len(series),
                "peak_rms": metadata["peak_rms"],
                "mean_rms": metadata["mean_rms"],
            },
        )
        audio_report[filename] = {
            "header": header, "duration_s": metadata["duration_s"],
            "envelope_points": len(series), "peak_rms": metadata["peak_rms"],
            "mean_rms": metadata["mean_rms"],
        }
    return audio_report


def _validate_video(cache: Path, checks: list[dict[str, Any]], refresh: bool, use_rust: bool) -> dict[str, Any]:
    from lenslab_api.video_probe import probe_video

    clips = ["01_dog.mp4", "02_cups.mp4", "03_blocks.mp4", "04_coffee.mp4", "05_default_juggle.mp4"]
    video_report: dict[str, Any] = {"clips": {}, "tracking_smoke": {}}
    downloaded: dict[str, Path] = {}
    for name in clips:
        try:
            downloaded[name] = _download(SAM2_GALLERY + name, cache / name, refresh=refresh)
        except Exception as error:  # noqa: BLE001
            video_report["clips"][name] = {"error": str(error)}
    probe_failures = [name for name, path in downloaded.items() if not path.is_file()]
    for name, path in downloaded.items():
        try:
            metadata = probe_video(path)
            video_report["clips"][name] = {
                "width": metadata["width"], "height": metadata["height"],
                "fps": metadata["fps"], "frame_count": metadata["frame_count"],
                "duration_s": metadata["duration_s"], "decodable": metadata["decodable"],
            }
        except Exception as error:  # noqa: BLE001
            probe_failures.append(name)
            video_report["clips"][name] = {"error": str(error)}
    _record(checks, "video_sam2_clips_decode", not probe_failures and len(downloaded) == len(clips), {
        "clips": {name: report for name, report in video_report["clips"].items()},
        "failures": probe_failures,
    })
    if "05_default_juggle.mp4" in downloaded:
        try:
            report = run_real_footage_benchmark(
                downloaded["05_default_juggle.mp4"],
                region=(0.35, 0.15, 1.0, 1.0),
                method="bright_blob",
                segment_arcs=True,
                use_rust=use_rust,
            )
            _record(checks, "video_juggle_real_footage_smoke", report["summary"]["passed"], {
                "checks_passed": report["summary"]["checks_passed"],
                "checks_total": report["summary"]["checks_total"],
                "tracked_points": report["tracking"]["point_count"] if report["tracking"] else None,
                "confirmed_arc_bounces": report["confirmed_arc_bounces"],
                "source_timing_jitter_cv": (
                    report["tracking"]["source_timing"]["jitter_cv"] if report["tracking"] else None
                ),
                "kernel_backend": report["kernel_backend"],
            })
            video_report["juggle_smoke"] = {
                "passed": report["summary"]["passed"],
                "checks_passed": report["summary"]["checks_passed"],
                "checks_total": report["summary"]["checks_total"],
                "confirmed_arc_bounces": report["confirmed_arc_bounces"],
            }
        except Exception as error:  # noqa: BLE001
            _record(checks, "video_juggle_real_footage_smoke", False, {"error": str(error)})
    # Operationally smoke-test tracking on unrelated real scenes. Bounce-specific
    # checks are not applicable to dog/cups/blocks/coffee clips.
    smoke_failures: list[str] = []
    for name in ("01_dog.mp4", "02_cups.mp4", "03_blocks.mp4", "04_coffee.mp4"):
        if name not in downloaded:
            continue
        path = downloaded[name]
        try:
            bright = track_bright_blob(path, region=(0.2, 0.1, 0.95, 0.95))
            motion = track_motion_blobs(
                path, region=(0.2, 0.1, 0.95, 0.95), max_area=20000
            )
            bright_source_timing = source_timing_from_points(list(bright.points))
            motion_source_timing = source_timing_from_points(list(motion.points))
            if (
                len(bright.points) < 100
                or len(motion.points) < 100
                or not bright_source_timing["is_uniform"]
                or not motion_source_timing["is_uniform"]
            ):
                smoke_failures.append(name)
            video_report["tracking_smoke"][name] = {
                "bright_blob_points": len(bright.points),
                "motion_points": len(motion.points),
                "bright_blob_source_timing_uniform": bool(bright_source_timing["is_uniform"]),
                "motion_source_timing_uniform": bool(motion_source_timing["is_uniform"]),
            }
        except Exception as error:  # noqa: BLE001
            smoke_failures.append(f"{name}:{error}")
            video_report["tracking_smoke"][name] = {"error": str(error)}
    _record(
        checks,
        "video_unrelated_clips_tracking_smoke",
        not smoke_failures and len(video_report["tracking_smoke"]) == 4,
        {
            "clips": video_report["tracking_smoke"],
            "failures": smoke_failures,
            "note": "operational decode/track/timing smoke only; these scenes are not bouncing-ball ground truth",
        },
    )
    # Demonstrate the source-timing fix: omitted detections on 01_dog do not masquerade
    # as source-clock jitter.
    if "01_dog.mp4" in downloaded:
        report = run_real_footage_benchmark(
            downloaded["01_dog.mp4"], region=(0.2, 0.1, 0.95, 0.95),
            method="bright_blob", segment_arcs=True, use_rust=use_rust,
        )
        timestamp_check = next((item for item in report["checks"] if item["name"] == "timestamp_quality"), None)
        _record(
            checks,
            "video_source_timing_separates_missed_detections",
            timestamp_check is not None and timestamp_check["passed"] is True
            and report["tracking"]["source_timing"]["jitter_cv"] <= 0.25,
            {
                "source_timing_jitter_cv": report["tracking"]["source_timing"]["jitter_cv"],
                "observed_track_jitter_cv": report["tracking"]["timing"]["jitter_cv"],
                "coverage": next(
                    (item["coverage"] for item in report["checks"] if item["name"] == "track_coverage"), None
                ),
            },
        )
    return video_report


def run_real_data_validation(
    cache_dir: str | Path | None = None,
    *,
    include_video: bool = True,
    use_rust: bool = True,
    refresh: bool = False,
) -> dict[str, Any]:
    """Run all internet-data validation domains and return a JSON report."""
    cache = Path(cache_dir) if cache_dir is not None else Path("var/real-data")
    cache.mkdir(parents=True, exist_ok=True)
    checks: list[dict[str, Any]] = []
    domains: dict[str, Any] = {}
    validators = [
        ("chemistry", _validate_chemistry),
        ("biology", _validate_biology),
        ("physics", _validate_physics),
        ("astronomy", _validate_astronomy),
        ("materials", _validate_materials),
        ("earth", _validate_earth),
        ("neuroscience", _validate_neuroscience),
        ("audio", _validate_audio),
    ]
    started = time.perf_counter()
    for name, validator in validators:
        try:
            domains[name] = validator(cache, checks, refresh)
        except Exception as error:  # noqa: BLE001
            _record(checks, f"{name}_section_completed", False, {"error": f"{type(error).__name__}: {error}"})
            domains[name] = {"error": f"{type(error).__name__}: {error}"}
    if include_video:
        try:
            domains["video"] = _validate_video(cache, checks, refresh, use_rust)
        except Exception as error:  # noqa: BLE001
            _record(checks, "video_section_completed", False, {"error": f"{type(error).__name__}: {error}"})
            domains["video"] = {"error": f"{type(error).__name__}: {error}"}
    failed = [item for item in checks if not item["passed"]]
    return {
        "schema_version": 1,
        "report_kind": "real_data_validation",
        "generated_at_utc": dt.datetime.now(dt.timezone.utc).isoformat(),
        "versions": runtime_versions(),
        "cache_directory": str(cache.resolve()),
        "sources": SOURCES,
        "elapsed_s": round(time.perf_counter() - started, 3),
        "summary": {
            "checks_passed": len(checks) - len(failed),
            "checks_total": len(checks),
            "failed_checks": failed,
            "passed": not failed,
            "domains_tested": sorted(domains),
        },
        "domains": domains,
        "checks": checks,
        "limitations": [
            "real-data validation uses public datasets fetched from the internet; availability depends on upstream URLs",
            "some references are approximate physical/literature values or summary-table means, not per-sample ground truth",
            "raw-local-maximum agreement is an internal consistency proxy for spectra, not independent peak truth",
            "eFEL reference neuron traces are curated fixtures with clear spike counts, not human clinical recordings",
            "a pass validates the tested clips/datasets/conditions, not universal accuracy across all scientific data",
        ],
    }


def main() -> None:
    parser = argparse.ArgumentParser(description="Validate LensLab on real public datasets from many domains")
    parser.add_argument("--cache-dir", default="var/real-data", help="cache directory for downloaded datasets")
    parser.add_argument("--output", help="write JSON report to this path")
    parser.add_argument("--skip-video", action="store_true", help="skip SAM2 gallery video downloads/checks")
    parser.add_argument("--refresh", action="store_true", help="re-download datasets even if cached")
    parser.add_argument("--force-fallback", action="store_true", help="use Python kernel fallback for video")
    arguments = parser.parse_args()
    report = run_real_data_validation(
        arguments.cache_dir,
        include_video=not arguments.skip_video,
        use_rust=not arguments.force_fallback,
        refresh=arguments.refresh,
    )
    if arguments.output:
        output = Path(arguments.output)
        output.parent.mkdir(parents=True, exist_ok=True)
        output.write_text(json.dumps(report, indent=2) + "\n")
    summary = report["summary"]
    print(
        f"Real-data validation: {summary['checks_passed']}/{summary['checks_total']} checks passed "
        f"across {len(summary['domains_tested'])} domains in {report['elapsed_s']}s"
    )
    for check in checks_for_display(report):
        print(("PASS " if check["passed"] else "FAIL ") + check["name"])
    raise SystemExit(0 if summary["passed"] else 1)


def checks_for_display(report: dict[str, Any]) -> list[dict[str, Any]]:
    return list(report.get("checks", []))


if __name__ == "__main__":
    main()
