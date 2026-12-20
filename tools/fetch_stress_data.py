#!/usr/bin/env python3
"""Download the real scientific datasets used by tools/stress_harness.py.

The data lives in ``var/stressdata/`` (gitignored) because these are other
people's files with their own licences and the repo should not absorb ~700 KB
of third-party data. This script re-fetches them from their public GitHub
homes so the stress harness is reproducible on any machine.

Requires network access to ``api.github.com``.

Usage:
    .venv/bin/python tools/fetch_stress_data.py
"""
from __future__ import annotations

import json
import os
import sys
import urllib.error
import urllib.request

HERE = os.path.dirname(os.path.abspath(__file__))
REPO = os.path.dirname(HERE)
DEST = os.path.join(REPO, "var", "stressdata")

# (owner/repo, path in that repo, local filename, what it is for)
DATASETS = [
    ("vega/vega-datasets", "data/co2-concentration.csv", "earth_co2.csv",
     "Mauna Loa CO2 — seasonal_trend with a real calendar date column"),
    ("vega/vega-datasets", "data/global-temp.csv", "earth_temp.csv",
     "global mean temperature — annual-only sampling case"),
    ("mwaskom/seaborn-data", "fmri.csv", "neuro_fmri.csv",
     "fMRI BOLD signal — spike_rate"),
    ("mwaskom/seaborn-data", "geyser.csv", "earth_geyser.csv",
     "Old Faithful waiting times"),
    ("mwaskom/seaborn-data", "planets.csv", "astro_planets.csv",
     "exoplanet catalogue"),
    ("mwaskom/seaborn-data", "seaice.csv", "earth_seaice.csv",
     "sea ice extent — long monthly series"),
    ("mwaskom/seaborn-data", "exercise.csv", "bio_exercise.csv",
     "heart rate during exercise"),
    ("mwaskom/seaborn-data", "iris.csv", "bio_iris.csv",
     "Fisher's iris measurements"),
    ("plotly/datasets", "Antibiotics.csv", "bio_antibiotics.csv",
     "antibiotic efficacy by bacterium"),
    ("vincentarelbundock/Rdatasets", "csv/datasets/Puromycin.csv", "bio_puromycin.csv",
     "enzyme reaction velocity — michaelis_menten"),
    ("vincentarelbundock/Rdatasets", "csv/datasets/BOD.csv", "bio_bod.csv",
     "biochemical oxygen demand"),
    ("vincentarelbundock/Rdatasets", "csv/datasets/Loblolly.csv", "bio_loblolly.csv",
     "pine tree growth — biology growth"),
    ("vincentarelbundock/Rdatasets", "csv/datasets/Orange.csv", "bio_orange.csv",
     "orange tree growth"),
    ("vincentarelbundock/Rdatasets", "csv/datasets/sunspots.csv", "astro_sunspots.csv",
     "monthly sunspot numbers 1749-1983 — astronomy periodicity"),
    ("vincentarelbundock/Rdatasets", "csv/datasets/LakeHuron.csv", "earth_lakehuron.csv",
     "Lake Huron levels — physics oscillation"),
    ("vincentarelbundock/Rdatasets", "csv/datasets/nhtemp.csv", "earth_nhtemp.csv",
     "New Haven annual temperatures"),
    ("vincentarelbundock/Rdatasets", "csv/datasets/pressure.csv", "phys_pressure.csv",
     "vapour pressure of mercury"),
    ("vincentarelbundock/Rdatasets", "csv/datasets/morley.csv", "phys_morley.csv",
     "Michelson speed-of-light measurements"),
    ("naveenv92/python-science-tutorial", "intro/Absorbance_Data.csv", "chem_absorbance.csv",
     "UV-Vis absorbance spectrum — chemistry spectrum"),
    ("AccelerationConsortium/drug-surfactant", "2026-02-23/raw_data/raw_absorbance_i3.csv",
     "chem_absorbance2.csv", "plate-reader absorbance"),
    ("nitishkumarsingh369/Stress-Strain_Graph_from_tensile-test_of_mild-steel_UTM_Data",
     "Stress-Strain_Graph_from_tensile-test_of_mild-steel_UTM_Data/"
     "mild-stee-tensiletestdatal-nitish-&-monu.csv",
     "mat_stress_strain.csv",
     "mild steel tensile test — TWO stacked tables plus footer rows"),
    ("roznik20/geiger-lab", "data_5hz/5Hz_Run7.csv", "phys_geiger.csv",
     "Geiger counter counts — physics decay (has a UTF-8 BOM)"),
    ("roznik20/geiger-lab", "data_5hz/5Hz_Run2.csv", "phys_geiger2.csv",
     "second Geiger run"),
    ("ejhonglab/olfsysm", "hc_data.csv", "neuro_hc.csv",
     "neural channel recording"),
    ("cavassiGE/pgm-test", "voltage.csv", "phys_voltage.csv",
     "voltage time series"),
    ("Tanushree-RD/lumina", "public/data/kepler-90h.csv", "astro_kepler.csv",
     "Kepler-90h transit photometry (comment header lines)"),
]


def fetch(owner_repo: str, path: str) -> bytes | None:
    url = f"https://api.github.com/repos/{owner_repo}/contents/{urllib.request.quote(path)}"
    request = urllib.request.Request(
        url,
        headers={
            "Accept": "application/vnd.github.raw",
            "User-Agent": "lenslab-stress-harness",
        },
    )
    try:
        with urllib.request.urlopen(request, timeout=60) as response:
            return response.read()
    except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as error:
        print(f"    FAILED {owner_repo}/{path}: {error}")
        return None


def main() -> int:
    os.makedirs(DEST, exist_ok=True)
    print(f"fetching {len(DATASETS)} datasets into {DEST}")
    ok = 0
    for owner_repo, path, local, purpose in DATASETS:
        target = os.path.join(DEST, local)
        if os.path.exists(target) and os.path.getsize(target) > 0:
            print(f"  have  {local:<26} {os.path.getsize(target):>7} B  ({purpose})")
            ok += 1
            continue
        payload = fetch(owner_repo, path)
        if payload is None:
            continue
        with open(target, "wb") as handle:
            handle.write(payload)
        print(f"  got   {local:<26} {len(payload):>7} B  ({purpose})")
        ok += 1
    print(f"\n{ok}/{len(DATASETS)} available")
    if ok == 0:
        return 1
    print("run the harness with:  .venv/bin/python tools/stress_harness.py")
    return 0


if __name__ == "__main__":
    sys.exit(main())
