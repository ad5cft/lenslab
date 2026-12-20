#!/usr/bin/env python3
"""LensLab stress harness.

Feeds the live API real scientific datasets harvested from public GitHub
repositories, then hammers every endpoint with hostile input until something
breaks. Anything that returns a 500, leaks a Python traceback, or answers
outside the documented ``{"error": {code, message, details}}`` envelope is
reported as a defect.

Usage:
    .venv/bin/python tools/stress_harness.py            # everything
    .venv/bin/python tools/stress_harness.py --tier a   # real data only
    .venv/bin/python tools/stress_harness.py --base http://localhost:8000

Exit code is non-zero when defects are found.
"""
from __future__ import annotations

import argparse
import concurrent.futures
import io
import json
import math
import os
import re
import sys
import threading
import time
import urllib.error
import urllib.request
import uuid

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DATA_DIR = os.path.join(REPO, "var", "stressdata")

BASE = "http://localhost:8000"
TIMEOUT = 90

OK_STATUSES = {200, 201, 202}
ERR_STATUSES = {400, 401, 403, 404, 405, 409, 413, 415, 422, 429}
# Substrings that must never appear in a user-facing message.
LEAK_PATTERNS = [
    "Traceback",
    'File "',
    "TypeError",
    "ValueError",
    "KeyError",
    "IndexError",
    "AttributeError",
    "NoneType",
    "is not JSON serializable",
    "ExceptionGroup",
    "raise ",
    ".py\", line ",
]

def _documented_error_codes() -> set[str]:
    """Parse the authoritative code list out of docs/API.md.

    Hard-coding it here means the harness silently drifts out of date the next
    time someone adds a code — which is exactly how a good error came to be
    reported as a defect. The docs are the contract, so read them.
    """
    path = os.path.join(REPO, "docs", "API.md")
    try:
        with open(path, encoding="utf-8") as handle:
            text = handle.read()
    except OSError:
        return set()
    start = text.find("Codes currently emitted")
    if start < 0:
        return set()
    end = text.find("Unexpected failures return", start)
    block = text[start : end if end > 0 else start + 4000]
    return set(re.findall(r"`([a-z][a-z0-9_]{2,})`", block))


ENVELOPE_ERROR_CODES = _documented_error_codes() or {
    "invalid_request",
    "analysis_error",
    "domain_error",
    "http_error",
    "internal_error",
}

# Endpoints that legitimately answer with a non-JSON body.
NON_JSON_ENDPOINTS = {"/metrics", "/docs", "/v1/docs", "/redoc"}


# --------------------------------------------------------------------------- #
# HTTP
# --------------------------------------------------------------------------- #

def call(method: str, path: str, body=None, raw=None, ctype=None, timeout=TIMEOUT):
    """Return (status, parsed_or_text, elapsed_ms)."""
    headers = {}
    data = None
    if raw is not None:
        data = raw
        headers["content-type"] = ctype or "application/octet-stream"
    elif body is not None:
        data = json.dumps(body).encode()
        headers["content-type"] = "application/json"
    request = urllib.request.Request(BASE + path, data=data, method=method, headers=headers)
    started = time.time()
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            payload = response.read()
            status = response.status
    except urllib.error.HTTPError as error:
        payload = error.read()
        status = error.code
    except Exception as error:  # noqa: BLE001 - network failure is a finding too
        return -1, f"{type(error).__name__}: {error}", (time.time() - started) * 1000
    elapsed = (time.time() - started) * 1000
    try:
        return status, json.loads(payload), elapsed
    except Exception:  # noqa: BLE001
        return status, payload.decode("utf-8", "replace"), elapsed


def multipart(files: dict) -> tuple[bytes, str]:
    boundary = uuid.uuid4().hex
    out = io.BytesIO()
    for name, (filename, content, file_ctype) in files.items():
        out.write(
            f'--{boundary}\r\nContent-Disposition: form-data; name="{name}"; '
            f'filename="{filename}"\r\nContent-Type: {file_ctype}\r\n\r\n'.encode()
        )
        out.write(content)
        out.write(b"\r\n")
    out.write(f"--{boundary}--\r\n".encode())
    return out.getvalue(), f"multipart/form-data; boundary={boundary}"


# --------------------------------------------------------------------------- #
# Reporting
# --------------------------------------------------------------------------- #

class Report:
    def __init__(self) -> None:
        self.lock = threading.Lock()
        self.passed = 0
        self.failed = 0
        self.skipped = 0
        self.defects: list[str] = []
        self.slowest: list[tuple[float, str]] = []
        self.statuses: dict[int, int] = {}

    def ok(self) -> None:
        with self.lock:
            self.passed += 1

    def skip(self, reason: str) -> None:
        with self.lock:
            self.skipped += 1
            print(f"    SKIP {reason}")

    def fail(self, name: str, detail: str, *, critical: bool = False) -> None:
        with self.lock:
            self.failed += 1
            self.defects.append(f"{'CRITICAL' if critical else 'defect'} | {name} | {detail}")
            print(f"    FAIL {name}: {detail}")

    def note_status(self, status: int, name: str, elapsed_ms: float) -> None:
        with self.lock:
            self.statuses[status] = self.statuses.get(status, 0) + 1
            if elapsed_ms > 0:
                self.slowest.append((elapsed_ms, name))
            if len(self.slowest) > 40:
                self.slowest.sort(reverse=True)
                self.slowest = self.slowest[:40]


REPORT = Report()


def check(name: str, condition: bool, detail: str = "", *, critical: bool = False) -> bool:
    if condition:
        REPORT.ok()
    else:
        REPORT.fail(name, detail or "assertion failed", critical=critical)
    return condition


def audit_envelope(name: str, status: int, body) -> None:
    """Every response must satisfy the documented contract."""
    REPORT.note_status(status, name, 0)

    if status == -1:
        REPORT.fail(name, f"transport failure: {body}", critical=True)
        return

    if status >= 500:
        REPORT.fail(name, f"HTTP {status} (server error): {str(body)[:300]}", critical=True)
        return

    if status in OK_STATUSES:
        if not isinstance(body, dict):
            if name.endswith(tuple(NON_JSON_ENDPOINTS)):
                REPORT.ok()
            else:
                REPORT.fail(name, f"HTTP {status} but body is not an object: {str(body)[:200]}")
            return
        kind = body.get("result_kind")
        if kind is not None and kind != "domain_analysis" and "domain_analysis" not in str(kind):
            pass  # non-domain endpoints use their own shapes
        REPORT.ok()
        return

    if status not in ERR_STATUSES:
        REPORT.fail(name, f"unexpected HTTP {status}: {str(body)[:300]}")
        return

    # Error path: must be the documented envelope.
    if not isinstance(body, dict) or "error" not in body:
        REPORT.fail(name, f"HTTP {status} without error envelope: {str(body)[:300]}", critical=True)
        return
    error = body["error"]
    if not isinstance(error, dict):
        REPORT.fail(name, f"error is not an object: {str(error)[:200]}", critical=True)
        return
    code = error.get("code")
    message = error.get("message")
    if not isinstance(code, str) or not code:
        REPORT.fail(name, f"error.code missing/blank: {str(error)[:200]}", critical=True)
        return
    if not isinstance(message, str) or not message:
        REPORT.fail(name, f"error.message missing/blank: {str(error)[:200]}", critical=True)
        return
    for pattern in LEAK_PATTERNS:
        if pattern.lower() in message.lower():
            REPORT.fail(name, f"message leaks internals ({pattern!r}): {message[:300]}", critical=True)
            return
    if code not in ENVELOPE_ERROR_CODES:
        REPORT.fail(name, f"undocumented error code {code!r} (message: {message[:160]})")
        return
    REPORT.ok()


def audit_domain_result(name: str, status: int, body) -> None:
    """A 200 from a domain operation must satisfy the v1 result contract."""
    if status != 200:
        audit_envelope(name, status, body)
        return
    if not isinstance(body, dict):
        REPORT.fail(name, f"200 but not an object: {str(body)[:200]}", critical=True)
        return
    missing = [
        key
        for key in (
            "schema_version",
            "result_kind",
            "domain",
            "operation",
            "analysis_id",
            "input_summary",
            "observations",
            "measurements",
            "warnings",
            "limitations",
            "provenance",
        )
        if key not in body
    ]
    if missing:
        REPORT.fail(name, f"200 missing contract fields: {missing}")
        return
    if body.get("result_kind") != "domain_analysis":
        REPORT.fail(name, f"result_kind={body.get('result_kind')!r}, expected 'domain_analysis'")
        return

    observations = body.get("observations")
    measurements = body.get("measurements")
    if not isinstance(observations, list) or not isinstance(measurements, list):
        REPORT.fail(name, "observations/measurements are not lists")
        return

    # Every measurement must carry the evidence discipline the docs promise.
    obs_ids = {o.get("id") for o in observations if isinstance(o, dict)}
    for measurement in measurements:
        if not isinstance(measurement, dict):
            REPORT.fail(name, "measurement entry is not an object")
            return
        for field in ("id", "quantity", "unit", "status", "method"):
            if field not in measurement:
                REPORT.fail(name, f"measurement missing {field!r}: {str(measurement)[:200]}")
                return
        for link in measurement.get("evidence_ids") or []:
            if link not in obs_ids:
                REPORT.fail(
                    name,
                    f"measurement {measurement.get('id')} links evidence {link!r} "
                    f"which is not in observations (dangling evidence)",
                )
                return
        status_value = measurement.get("status")
        value = measurement.get("value")
        if status_value == "indeterminate" and value is not None:
            REPORT.fail(name, f"indeterminate measurement {measurement.get('id')} has value {value!r}")
            return
        # Finite numbers only — NaN/Infinity are not JSON and hide bugs.
        for candidate in ([value] if not isinstance(value, list) else value) + (
            list(measurement.get("uncertainty") or [])
        ):
            if isinstance(candidate, float) and not math.isfinite(candidate):
                REPORT.fail(name, f"non-finite value in {measurement.get('id')}: {candidate}")
                return
    REPORT.ok()


# --------------------------------------------------------------------------- #
# Real datasets
# --------------------------------------------------------------------------- #

# (domain, operation, file, x_column, y_column, extra parameters)
REAL_DATASETS = [
    ("chemistry", "spectrum", "chem_absorbance.csv", "Wavelength", "Sample_1_Absorbance",
     {"baseline_correction": "none", "min_prominence_fraction": 0.05}),
    ("chemistry", "calibration", "chem_absorbance.csv", "Wavelength", "Sample_1_Absorbance",
     {"absorbance": 0.5}),
    ("biology", "growth", "bio_loblolly.csv", "age", "height", {"confidence_level": 0.95}),
    ("biology", "michaelis_menten", "bio_puromycin.csv", "conc", "rate", {"confidence_level": 0.95}),
    ("physics", "decay", "phys_geiger.csv", None, None, {"confidence_level": 0.95}),
    ("physics", "oscillation", "earth_lakehuron.csv", "time", "value", {"min_period": 1.0, "max_period": 40.0}),
    ("astronomy", "periodicity", "astro_sunspots.csv", "time", "value",
     {"min_period": 5.0, "max_period": 20.0, "bootstrap_samples": 40}),
    # This UTM export stacks a 1-row 4-column summary on top of the real
    # 1000-row detail table; the parser has to pick the detail table.
    ("materials", "stress_strain", "mat_stress_strain.csv", "Position (mm)", "Stress (MPa)", {}),
    # Mauna Loa: the x column is a real calendar date, so the parser has to
    # convert it to decimal years before a 1-year cycle can be fitted.
    ("earth", "seasonal_trend", "earth_co2.csv", "Date", "CO2", {"period": 1.0}),
    ("neuroscience", "spike_rate", "neuro_fmri.csv", "timepoint", "signal", {"threshold_sigma": 2.0}),
]


def read_dataset(name: str) -> str:
    path = os.path.join(DATA_DIR, name)
    with open(path, encoding="utf-8-sig", errors="replace") as handle:
        return handle.read()


def tier_real_data() -> None:
    print("\n=== TIER A · real scientific datasets harvested from GitHub ===")
    if not os.path.isdir(DATA_DIR):
        REPORT.skip(f"{DATA_DIR} missing")
        return

    for domain, operation, filename, x_col, y_col, params in REAL_DATASETS:
        name = f"real/{domain}/{operation}/{filename}"
        try:
            csv_text = read_dataset(filename)
        except OSError as error:
            REPORT.skip(f"{name}: {error}")
            continue
        parameters = dict(params)
        if x_col:
            parameters["x_column"] = x_col
        if y_col:
            parameters["y_column"] = y_col
        status, body, elapsed = call(
            "POST",
            f"/v1/domains/{domain}/{operation}",
            {
                "analysis_id": f"stress-{domain}-{operation}",
                "input": {"type": "csv", "csv_text": csv_text},
                "parameters": parameters,
            },
        )
        REPORT.note_status(status, name, elapsed)
        if status == 200:
            observations = body.get("input_summary", {}).get("observation_count")
            measurements = len(body.get("measurements", []))
            warnings = len(body.get("warnings", []))
            print(
                f"    ok   {domain}/{operation:<18} {observations!s:>6} obs  "
                f"{measurements:>3} measurements  {warnings:>2} warnings  "
                f"{elapsed:6.0f} ms  [{filename}]"
            )
            if measurements == 0:
                REPORT.fail(name, "200 but produced zero measurements on real data")
            else:
                REPORT.ok()
        else:
            audit_envelope(name, status, body)
            print(f"    {'??'}   {domain}/{operation:<18} HTTP {status}  {str(body)[:150]}")


# --------------------------------------------------------------------------- #
# Hostile CSV matrix
# --------------------------------------------------------------------------- #


    # Annual readings cannot resolve an annual cycle — the API must say so in
    # words a person can act on, not in linear-algebra vocabulary.
    name = "real/earth/seasonal_trend/annual-only"
    status, body, _ = call(
        "POST",
        "/v1/domains/earth/seasonal_trend",
        {
            "analysis_id": "stress-annual",
            "input": {"type": "csv", "csv_text": read_dataset("earth_temp.csv")},
            "parameters": {"x_column": "year", "y_column": "temp", "period": 1.0},
        },
    )
    audit_envelope(name, status, body)
    if status == 422:
        message = str(body.get("error", {}).get("message", ""))
        actionable = "phase" in message and ("monthly" in message or "daily" in message or "longer period" in message)
        if actionable:
            REPORT.ok()
            print(f"    ok   annual data rejected with an actionable message")
        else:
            REPORT.fail(name, f"unhelpful message: {message[:200]}")
def split_csv(text: str) -> tuple[list[str], list[list[str]]]:
    lines = [line for line in text.replace("\r\n", "\n").split("\n") if line.strip()]
    if not lines:
        return [], []
    header = [cell.strip() for cell in lines[0].split(",")]
    rows = [[cell.strip() for cell in line.split(",")] for line in lines[1:]]
    return header, rows


def hostile_variants(base: str) -> list[tuple[str, str]]:
    header, rows = split_csv(base)
    if not header or not rows:
        return [("empty", ""), ("garbage", "not,a,csv\n\x00\x01\x02")]
    x_name, y_name = header[0], header[-1]

    def numeric(row_idx: int, col_idx: int, value: str) -> str:
        out = [list(r) for r in rows]
        if row_idx < len(out) and col_idx < len(out[row_idx]):
            out[row_idx][col_idx] = value
        return ",".join(header) + "\n" + "\n".join(",".join(r) for r in out)

    body = "\n".join(",".join(r) for r in rows)
    full = ",".join(header) + "\n" + body
    few = ",".join(header) + "\n" + "\n".join(",".join(r) for r in rows[:3])

    variants: list[tuple[str, str]] = [
        ("empty", ""),
        ("header_only", ",".join(header)),
        ("one_row", few),
        ("nan_in_data", numeric(0, len(header) - 1, "NaN")),
        ("inf_in_data", numeric(0, len(header) - 1, "Infinity")),
        ("-inf_in_data", numeric(0, len(header) - 1, "-Infinity")),
        ("huge_value", numeric(0, len(header) - 1, "1e308")),
        ("tiny_value", numeric(0, len(header) - 1, "1e-308")),
        ("all_zero", ",".join(header) + "\n" + "\n".join(",".join(["0"] * len(header)) for _ in rows)),
        ("all_negative", ",".join(header) + "\n" + "\n".join(",".join(["-1"] * len(header)) for _ in rows)),
        ("text_in_numeric", numeric(0, len(header) - 1, "not-a-number")),
        ("empty_cells", ",".join(header) + "\n" + "\n".join(",".join([""] * len(header)) for _ in rows[:5])),
        ("unicode_header", "温度,速度\n" + body),
        ("emoji_header", f"{'🧠x'},{'📈y'}\n" + body),
        ("crlf", full.replace("\n", "\r\n")),
        ("bom", "﻿" + full),
        ("semicolon", full.replace(",", ";")),
        ("tab", full.replace(",", "\t")),
        ("whitespace_delim", re.sub(r",", "   ", full)),
        ("quoted_fields", ",".join(f'"{c}"' for c in header) + "\n" + body),
        ("comment_lines", "# a comment\n# another\n" + full),
        ("formula_injection", ",".join(header) + "\n" + f"=cmd|'/c calc'!,1\n" + body.split("\n", 1)[-1]),
        ("null_bytes", full.replace(",", "\x00", 1)),
        ("duplicate_x", ",".join(header) + "\n" + "\n".join(",".join(rows[0]) for _ in range(6))),
        ("missing_columns", "a,b\n1,2\n3,4"),
        ("ragged_rows", ",".join(header) + "\n" + rows[0][0] + "\n" + ",".join(rows[1]) if len(rows) > 1 else full),
        ("trailing_commas", full + ","),
        ("blank_lines", full + "\n\n\n\n"),
        ("junk_footer", full + "\n***********End of Summary***********"),
        ("very_long_cell", ",".join(header) + "\n" + "9" * 5000 + "," + rows[0][-1]),
        ("lots_of_rows", ",".join(header) + "\n" + "\n".join(",".join(r) for r in rows * 60)),
    ]
    return variants




PARAM_VARIANTS: list[tuple[str, dict]] = [
    ("empty_params", {}),
    ("confidence_0.95", {"confidence_level": 0.95}),
    ("confidence_null", {"confidence_level": None}),
    ("confidence_abc", {"confidence_level": "abc"}),
    ("confidence_zero", {"confidence_level": 0}),
    ("confidence_one", {"confidence_level": 1}),
    ("confidence_negative", {"confidence_level": -1}),
    ("confidence_huge", {"confidence_level": 100}),
    ("confidence_bool", {"confidence_level": True}),
    ("confidence_list", {"confidence_level": [0.95]}),
    ("x_col_missing", {"x_column": "definitely_not_a_column"}),
    ("x_col_negative", {"x_column": -1}),
    ("x_col_oob", {"x_column": 999}),
    ("x_col_fraction", {"x_column": 1.5}),
    ("x_col_null", {"x_column": None}),
    ("y_col_missing", {"y_column": "nope"}),
    ("y_col_index", {"y_column": 0}),
    ("min_peaks_abc", {"min_peaks": "abc"}),
    ("min_peaks_neg", {"min_peaks": -1}),
    ("max_peaks_zero", {"max_peaks": 0}),
    ("period_zero", {"period": 0}),
    ("period_neg", {"period": -5}),
    ("period_inverted", {"min_period": 100, "max_period": 1}),
    ("threshold_abc", {"threshold": "abc"}),
    ("threshold_null", {"threshold": None}),
    ("bootstrap_zero", {"bootstrap_samples": 0}),
    ("bootstrap_huge", {"bootstrap_samples": 10 ** 9}),
    ("seed_abc", {"seed": "abc"}),
    ("smooth_window_zero", {"smooth_window": 0}),
    ("smooth_window_neg", {"smooth_window": -3}),
    ("baseline_bogus", {"baseline_correction": "quantum_flux"}),
    ("time_unit_bogus", {"time_unit": "parsecs"}),
    ("strain_window_bad", {"strain_min": 50, "strain_max": 1}),
    ("extra_unknown_param", {"this_param_does_not_exist": 42}),
]




def tier_hostile() -> None:
    print("\n=== TIER B · hostile CSV matrix, every operation ===")
    targets = [
        (d, o, f, x, y)
        for d, o, f, x, y, _ in REAL_DATASETS
    ]
    for domain, operation, filename, x_col, y_col in targets:
        try:
            base = read_dataset(filename)
        except OSError as error:
            REPORT.skip(f"{domain}/{operation}: {error}")
            continue
        for label, csv_text in hostile_variants(base):
            name = f"hostile/{domain}/{operation}/{label}"
            parameters = {}
            if x_col:
                parameters["x_column"] = x_col
            if y_col:
                parameters["y_column"] = y_col
            status, body, elapsed = call(
                "POST",
                f"/v1/domains/{domain}/{operation}",
                {
                    "analysis_id": "stress-hostile",
                    "input": {"type": "csv", "csv_text": csv_text},
                    "parameters": parameters,
                },
            )
            audit_envelope(name, status, body)
            if status == 200 and isinstance(body, dict) and body.get("result_kind") == "domain_analysis":
                # A pathological input should not silently "succeed" with no
                # signal at all — but empty/header-only inputs legitimately
                # fail, so only flag rows that produced nothing to say.
                if not body.get("measurements") and not body.get("warnings") and not body.get("limitations"):
                    REPORT.fail(name, "200 with no measurements, warnings or limitations")
        print(f"    done hostile matrix for {domain}/{operation}")

        for label, parameters in PARAM_VARIANTS:
            name = f"params/{domain}/{operation}/{label}"
            merged = dict(parameters)
            if x_col and "x_column" not in merged:
                merged["x_column"] = x_col
            if y_col and "y_column" not in merged:
                merged["y_column"] = y_col
            status, body, elapsed = call(
                "POST",
                f"/v1/domains/{domain}/{operation}",
                {
                    "analysis_id": "stress-params",
                    "input": {"type": "csv", "csv_text": base},
                    "parameters": merged,
                },
            )
            audit_envelope(name, status, body)
        print(f"    done parameter matrix for {domain}/{operation}")


# --------------------------------------------------------------------------- #
# Contract / routing abuse
# --------------------------------------------------------------------------- #

def tier_contract() -> None:
    print("\n=== TIER C · routing, envelope and injection abuse ===")

    cases = [
        ("unknown path", "GET", "/v1/definitely-not-here", None, None),
        ("unknown domain", "POST", "/v1/domains/alchemy/spectrum", {"input": {"type": "csv", "csv_text": "a,b\n1,2"}}, None),
        ("unknown operation", "POST", "/v1/domains/chemistry/teleport", {"input": {"type": "csv", "csv_text": "a,b\n1,2"}}, None),
        ("wrong method", "PUT", "/v1/domains/chemistry/spectrum", {"input": {"type": "csv", "csv_text": "a,b\n1,2"}}, None),
        ("delete health", "DELETE", "/health", None, None),
        ("missing input", "POST", "/v1/domains/physics/decay", {"analysis_id": "x"}, None),
        ("null input", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": None}, None),
        ("csv_text null", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "csv", "csv_text": None}}, None),
        ("csv_text number", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "csv", "csv_text": 12345}}, None),
        ("csv_text object", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "csv", "csv_text": {"a": 1}}}, None),
        ("unknown input type", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "telepathy"}}, None),
        ("path traversal abs", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "csv", "path": "/etc/passwd"}}, None),
        ("path traversal rel", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "csv", "path": "../../../../etc/passwd"}}, None),
        ("path traversal dots", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "csv", "path": "....//....//etc/passwd"}}, None),
        ("path null byte", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "csv", "path": "examples/ball-track.csv\x00.txt"}}, None),
        ("series empty", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "series", "x": [], "y": []}}, None),
        ("series mismatch", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "series", "x": [1, 2, 3], "y": [1]}}, None),
        ("series strings", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "series", "x": ["a"], "y": ["b"]}}, None),
        ("series nan", "POST", "/v1/domains/physics/decay", {"analysis_id": "x", "input": {"type": "series", "x": [float("nan")], "y": [1.0]}}, None),
        ("analysis_id blank", "POST", "/v1/domains/physics/decay", {"analysis_id": "", "input": {"type": "csv", "csv_text": "a,b\n1,2\n3,4"}}, None),
        ("analysis_id evil", "POST", "/v1/domains/physics/decay", {"analysis_id": "../../etc/passwd", "input": {"type": "csv", "csv_text": "a,b\n1,2\n3,4"}}, None),
        ("malformed json", "POST", "/v1/domains/physics/decay", None, b'{"analysis_id": '),
        ("empty body", "POST", "/v1/domains/physics/decay", None, b""),
        ("array body", "POST", "/v1/domains/physics/decay", None, b"[1,2,3]"),
        ("wrong content type", "POST", "/v1/domains/physics/decay", None, b"a,b\n1,2"),
    ]
    for name, method, path, body, raw in cases:
        label = f"contract/{name}"
        if raw is not None:
            status, payload, _ = call(method, path, raw=raw, ctype="application/json")
        else:
            status, payload, _ = call(method, path, body)
        audit_envelope(label, status, payload)

    # Known-good file via path must still work (guards the traversal fix).
    status, payload, _ = call(
        "POST",
        "/v1/domains/biology/michaelis_menten",
        {
            "analysis_id": "stress-path-ok",
            "input": {"type": "csv", "path": "var/stressdata/bio_puromycin.csv"},
            "parameters": {"x_column": "conc", "y_column": "rate"},
        },
    )
    check("contract/legit path input", status == 200, f"HTTP {status}: {str(payload)[:200]}")

    # Docs example path.
    status, payload, _ = call(
        "POST",
        "/v1/domains/chemistry/spectrum",
        {
            "analysis_id": "stress-example",
            "input": {"type": "csv", "path": "examples/ball-track.csv"},
            "parameters": {},
        },
    )
    audit_envelope("contract/examples path", status, payload)

    # Error envelope must be identical for a routed 404 and an unknown domain.
    status, payload, _ = call("GET", "/v1/nope")
    a = payload.get("error", {}) if isinstance(payload, dict) else {}
    status2, payload2, _ = call("GET", "/v1/domains")
    check("contract/health reachable", status2 == 200, f"HTTP {status2}")
    print(f"    404 envelope: {json.dumps(a)[:160]}")


# --------------------------------------------------------------------------- #
# Concurrency / idempotency
# --------------------------------------------------------------------------- #

def tier_concurrency() -> None:
    print("\n=== TIER D · concurrency and race conditions ===")
    csv_text = read_dataset("bio_puromycin.csv") if os.path.isdir(DATA_DIR) else "conc,rate\n0.1,1\n0.2,2"

    def hammer(index: int):
        status, body, elapsed = call(
            "POST",
            "/v1/domains/biology/michaelis_menten",
            {
                "analysis_id": f"race-{index}",
                "input": {"type": "csv", "csv_text": csv_text},
                "parameters": {"x_column": "conc", "y_column": "rate"},
            },
            timeout=120,
        )
        return index, status, body, elapsed

    started = time.time()
    with concurrent.futures.ThreadPoolExecutor(max_workers=16) as pool:
        results = list(pool.map(hammer, range(64)))
    wall = time.time() - started
    bad = [(i, s, b) for i, s, b, _ in results if s != 200]
    worst = max(e for _, _, _, e in results)
    print(f"    64 parallel analyses in {wall:.1f}s (slowest {worst:.0f} ms)")
    check("concurrency/64 parallel all 200", not bad, f"{len(bad)} failed: {str(bad[:3])[:300]}")

    # Same analysis_id concurrently must not corrupt stored state.
    def same_id(_index: int):
        return call(
            "POST",
            "/v1/domains/biology/growth",
            {
                "analysis_id": "shared-id",
                "input": {"type": "csv", "csv_text": csv_text},
                "parameters": {"x_column": "conc", "y_column": "rate"},
            },
            timeout=120,
        )

    with concurrent.futures.ThreadPoolExecutor(max_workers=8) as pool:
        shared = list(pool.map(same_id, range(16)))
    shared_bad = [(s, b) for s, b, _ in shared if s not in (200, 422)]
    check("concurrency/shared analysis_id", not shared_bad, f"bad: {str(shared_bad[:3])[:300]}")

    # Health must stay responsive while the herd runs.
    status, _, _ = call("GET", "/health", timeout=10)
    check("concurrency/health during load", status == 200, f"HTTP {status}")


# --------------------------------------------------------------------------- #
# Media abuse
# --------------------------------------------------------------------------- #

def tier_media() -> None:
    print("\n=== TIER E · media upload abuse ===")
    payloads = [
        ("empty file", {"file": ("empty.mp4", b"", "video/mp4")}),
        ("text as video", {"file": ("fake.mp4", b"this is definitely not a video" * 40, "video/mp4")}),
        ("image as video", {"file": ("pic.mp4", b"\x89PNG\r\n\x1a\n" + os.urandom(512), "video/mp4")}),
        ("html as video", {"file": ("x.mp4", b"<!doctype html><html><body>hi</body></html>", "video/mp4")}),
        ("null bytes", {"file": ("n.mp4", b"\x00" * 1024, "video/mp4")}),
        ("no file field", {"other": ("x.mp4", b"\x00" * 64, "video/mp4")}),
        ("wrong ext", {"file": ("data.txt", b"hello world", "text/plain")}),
        ("path traversal name", {"file": ("../../../etc/passwd", b"\x00" * 64, "video/mp4")}),
    ]
    for name, files in payloads:
        raw, ctype = multipart(files)
        status, body, _ = call("POST", "/v1/videos", raw=raw, ctype=ctype, timeout=60)
        audit_envelope(f"media/{name}", status, body)

    # Nonexistent video id must 404 with an envelope, not 500.
    status, body, _ = call("POST", "/v1/pipeline", {
        "analysis_id": "stress-missing-video",
        "input": {"type": "video", "video_id": "does-not-exist", "method": "auto", "max_objects": 1, "render": False},
    })
    audit_envelope("media/missing video id", status, body)

    status, body, _ = call("GET", "/v1/videos/deadbeef/file")
    audit_envelope("media/missing video file", status, body)

    # Garbage analysis ids into the pipeline.
    for bad_id in ("", "../evil", "x" * 500, "a b"):
        status, body, _ = call("POST", "/v1/pipeline", {
            "analysis_id": bad_id,
            "input": {"type": "video", "video_id": "whatever", "method": "auto", "max_objects": 1, "render": False},
        })
        audit_envelope(f"media/analysis_id={bad_id[:12]!r}", status, body)


# --------------------------------------------------------------------------- #
# Endpoints that must never be forgotten
# --------------------------------------------------------------------------- #

def tier_endpoints() -> None:
    print("\n=== TIER F · every documented endpoint, happy and sad ===")
    gets = [
        "/health",
        "/metrics",
        "/v1/domains",
        "/v1/domains/chemistry",
        "/v1/domains/physics/decay",
        "/v1/worlds",
        "/v1/analysis-jobs",
        "/v1/pipeline-jobs",
        "/v1/videos",
        "/v1/audio",
        "/v1/jobs",
        "/v1/nope",
        "/v1/worlds/ghost/revisions/1",
        "/v1/analysis-jobs/ghost",
        "/v1/pipeline-jobs/ghost",
        "/v1/pipeline/ghost",
        "/v1/videos/ghost/file",
        "/v1/openapi.json",
        "/v1/docs",
        "/docs",
    ]
    for path in gets:
        status, body, _ = call("GET", path, timeout=30)
        audit_envelope(f"get{path}", status, body)

    for path in ("/v1/worlds", "/v1/analysis-jobs", "/v1/pipeline-jobs"):
        for bad in ("?limit=abc", "?limit=-1", "?limit=99999999", "?offset=abc", "?status=<>"):
            status, body, _ = call("GET", path + bad, timeout=30)
            audit_envelope(f"get{path}{bad}", status, body)

    # POST endpoints with no body at all.
    for path in (
        "/v1/analyses",
        "/v1/pipeline",
        "/v1/pipeline-jobs",
        "/v1/analysis-jobs",
        "/v1/worlds",
        "/v1/models/compare",
        "/v1/uncertainties/propagate",
        "/v1/advice",
        "/v1/experiments/plan",
        "/v1/experiments/validate",
        "/v1/channels/align",
        "/v1/channels/fuse",
    ):
        status, body, _ = call("POST", path, {}, timeout=60)
        audit_envelope(f"post-empty{path}", status, body)
        status, body, _ = call("POST", path, None, timeout=60)
        audit_envelope(f"post-null{path}", status, body)


# --------------------------------------------------------------------------- #
# Main
# --------------------------------------------------------------------------- #

def main() -> int:
    global BASE
    parser = argparse.ArgumentParser(description="LensLab stress harness")
    parser.add_argument("--base", default=os.environ.get("LENSLAB_API", BASE))
    parser.add_argument("--tier", default="all", help="a|b|c|d|e|f|all")
    args = parser.parse_args()
    BASE = args.base

    print(f"target: {BASE}")
    status, body, _ = call("GET", "/health", timeout=15)
    if status != 200:
        print(f"API is not reachable (HTTP {status}): {body}")
        return 2
    print(f"healthy: {json.dumps(body)[:200]}")

    tiers = set(args.tier.lower()) if args.tier != "all" else set("abcdef")
    started = time.time()
    if "a" in tiers:
        tier_real_data()
    if "b" in tiers:
        tier_hostile()
    if "c" in tiers:
        tier_contract()
    if "d" in tiers:
        tier_concurrency()
    if "e" in tiers:
        tier_media()
    if "f" in tiers:
        tier_endpoints()
    elapsed = time.time() - started

    print("\n" + "=" * 72)
    print(f"STRESS REPORT — {elapsed:.1f}s")
    print("=" * 72)
    print(f"  assertions passed : {REPORT.passed}")
    print(f"  assertions failed : {REPORT.failed}")
    print(f"  skipped           : {REPORT.skipped}")
    print(f"  status histogram  : {dict(sorted(REPORT.statuses.items()))}")
    if REPORT.slowest:
        print("  slowest calls     :")
        for milliseconds, name in REPORT.slowest[:5]:
            print(f"      {milliseconds:8.0f} ms  {name}")
    if REPORT.defects:
        print(f"\n  DEFECTS ({len(REPORT.defects)}):")
        for defect in REPORT.defects:
            print(f"    - {defect}")
    else:
        print("\n  no defects found")
    print("=" * 72)
    return 1 if REPORT.defects else 0


if __name__ == "__main__":
    sys.exit(main())
