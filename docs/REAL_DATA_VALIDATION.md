# Real-Data Validation Report

**Scope:** exercise LensLab on public datasets fetched from the internet across
unrelated scientific domains, using known reference values, literature
constants, summary tables, or internal-consistency proxies. This is not a claim
of universal accuracy; it is an adversarial reality check that found and drove
fixes for concrete defects.

Run it yourself:

```sh
lenslab-validate-real --output docs/real_data_validation_report.json
# or: python -m lenslab_eval.real_data --cache-dir var/real-data
```

The machine-readable report is committed at
[`real_data_validation_report.json`](real_data_validation_report.json).
Result of the recorded run: **33/33 checks passed across 9 domains** (chemistry,
biology, physics, astronomy, materials, earth, neuroscience, audio, video) in
56.7 s. The run was executed on 2026-12-20 (see `generated_at_utc` and runtime
`versions` in the JSON report).

## Sources fetched at runtime (not vendored)

| Domain | Dataset / source | Reference / expectation |
| --- | --- | --- |
| Chemistry | [SpectraPepper](https://github.com/spectrapepper/spectrapepper) real Raman spectra (`spectras.txt`, 196 spectra × 1024 points, MIT code) | Internal consistency: fitted centers vs local raw maxima, fit sanity, quantified fraction. |
| Biology | R `datasets` via [Rdatasets](https://github.com/vincentarelbundock/Rdatasets): `Puromycin`, `DNase`, `ChickWeight` | Puromycin nonlinear-fit references (treated Vmax≈212.68, Km≈0.0641; untreated Vmax≈160.28, Km≈0.0477); DNase 11 runs consistency; ChickWeight 49 eligible chicks. |
| Physics | R `datasets`: `Indometh`; [NOAA CO-OPS](https://api.tidesandcurrents.noaa.gov/) station 9414290 water level (6-min, 15 days) | Indometh model-misspecification warning; tide dominant period vs principal lunar semidiurnal M2 = 12.4206 h. |
| Astronomy | R `datasets`: `sunspot.year`, `sunspot.month` | Schwabe solar cycle ≈11 years; yearly/monthly agreement; weak-sinusoid warning expected because cycles are amplitude-modulated. |
| Earth | [NOAA GML](https://gml.noaa.gov/ccgg/trends/data.html) Mauna Loa monthly CO₂ (`co2_mm_mlo.csv`, 1958-03..2026-11, U.S. Government public data) | Linear trend vs independent OLS slope over complete-year means; seasonal cycle amplitude ≈3 ppm; recent 2015–2025 acceleration. |
| Materials | [melyndaschreiber/Stress_and_Strain](https://github.com/melyndaschreiber/Stress_and_Strain) (MIT): ABS/HIPS/PLA tensile CSV + summary tables | Elastic modulus vs summary-table automatic Young's modulus (≤10% plausibility bound because summary is a 3-specimen mean); full-curve fit must warn. |
| Neuroscience | [BlueBrain/eFEL](https://github.com/BlueBrain/eFEL) reference neuron traces (`spike_outside_stim.txt`, `mean_frequency_1.txt`, `spiking_from_beginning_to_end.txt`, `sagtrace_1.txt`; LGPL-3.0 test fixtures fetched at runtime, not vendored) | Spike counts from eFEL regression tests (15 total / 13 in-stim; 5 total / 3 in-stim; 13 clean APs; 0 APs); duplicate-timestamp handling; finite zero-spike path. |
| Audio | [SciPy](https://github.com/scipy/scipy) WAV test fixtures (`test-44100Hz-le-1ch-4bytes.wav`, `test-8000Hz-le-2ch-1byteu.wav`, BSD-3-Clause) | Header metadata, duration, normalized RMS envelope finiteness/positivity. |
| Video | [SAM 2 gallery](https://github.com/facebookresearch/sam2) (`01_dog`, `02_cups`, `03_blocks`, `04_coffee`, `05_default_juggle`; fetched on demand, third-party media) | Decode all 5 clips; operational tracking/timing smoke on 4 unrelated scenes; full bouncing-ball pipeline smoke on juggle clip; source-timing separation fix. |

## Results

### Chemistry — 196 real Raman spectra

- **196/196** spectra processed, **0 failures**, **0 pathological fits**
  (center/width/amplitude sanity checks).
- **1,034** peaks detected; **998** peak center intervals quantified (**96.5%**).
- Fitted peak center vs local raw maximum:
  - median absolute difference **1.51 cm⁻¹** (median **6.5%** of fitted FWHM),
  - 95th percentile **25.7%** of FWHM.
- Peak count range per spectrum: 4–8 with prominence threshold 0.03.

Raw maximum is a local proxy, not independent chemical truth; the real test here
is stability on noisy, overlapping, background-bearing spectra.

### Biology — real enzyme and growth data

- **Puromycin** nonlinear least-squares (NLS) vs R `nls` reference values:
  - treated: Vmax **212.6837** (rel. err **2.0e-7**), Km **0.06412** (rel. err **2.0e-5**), CI includes reference;
  - untreated: Vmax **160.2800** (rel. err **2.9e-7**), Km **0.04771** (rel. err **3.8e-5**), CI includes reference.
- **DNase**: **11/11** runs recovered finite positive Vmax/Km with R² min **0.995**;
  Vmax CV **7.1%**, Km CV **11.6%** across runs.
- **ChickWeight**: **49/49** chicks with ≥4 observations fit; median doubling
  time **9.04 days**, median R² **0.973**. Chick 18 has only 2 points and is
  correctly rejected rather than fit.

### Physics — real pharmacokinetic decay and ocean tide

- **Indometh**: **6/6** subjects fit finite half-lives (median **1.665 h**);
  single-exponential R² range **0.774–0.882**; **6/6** emitted the
  misspecification warning because real disposition is multi-phase.
- **NOAA tide (station 9414290, 3,840 samples)**:
  - dominant period **12.4301 h** vs M2 reference **12.4206 h** (**0.076% error**),
  - quantified interval half-width **0.0086 h**;
  - 27 resolved peak events; warnings correctly note mixed-mode/asymmetric peak spacing and approximate damping.
  - The signal is not a pure sinusoid (R² ≈ 0.43), yet the dominant constituent is recovered accurately.

### Astronomy — real solar cycle time series

- **Sunspot yearly** (289 points): period **11.036 ± 0.031 years**, R² **0.285**.
- **Sunspot monthly** (3,310 points): period **11.003 ± 0.017 years**, R² **0.243**.
- Yearly/monthly agreement **0.033 years**.
- Both emit the weak-sinusoid warning because solar cycles are amplitude-modulated
  and not a single sinusoid — the period is accurate, the model fit is honestly
  qualified.

### Earth — real atmospheric CO₂ record

- **NOAA Mauna Loa monthly means**: **825** valid rows from **1958.2027** to
  **2026.875**.
- Full record: linear-plus-annual-harmonic trend slope **1.6736 ppm/yr** vs
  independent OLS slope over complete-year means **1.6723 ppm/yr** (relative
  error **0.074%**); seasonal amplitude **2.849 ppm**; R² **0.979**.
- Recent window (2015–2025): trend slope **2.5485 ppm/yr** vs annual-mean OLS
  **2.5437 ppm/yr** (relative error **0.19%**); seasonal amplitude
  **2.964 ppm**; R² **0.989**.
- The recent slope is **52% faster** than the full-record slope, demonstrating
  that a single linear trend across the whole record understates present
  growth; the fixed-harmonic seasonal model also leaves structured residuals
  (annual cycle is asymmetric), so this is a trend/seasonality check, not a
  claim of exact seasonal shape.

### Materials — real 3D-printed tensile tests

Elastic window `strain_max = 0.01`; reference is the summary table mean automatic
Young's modulus (three specimens):

| Material | LensLab modulus | ± half-width | Summary mean | Relative diff | R² |
| --- | --- | --- | --- | --- | --- |
| ABS | 1158.8 MPa | 40.1 | 1199 MPa | 3.35% | 0.943 |
| HIPS | 1098.8 MPa | 16.2 | 1145 MPa | 4.03% | 0.992 |
| PLA | 1433.3 MPa | 14.7 | 1546 MPa | 7.29% | 0.995 |

The full ABS curve fit reports **R² 0.737** and emits the low-R² warning instead
of pretending a single elastic modulus explains plastic deformation.

### Neuroscience — real eFEL reference neuron traces

- `spike_outside_stim.txt` with an explicit `-20 mV` threshold (robust MAD
  scaling is defeated by the large subthreshold/stimulus spread): **15** total
  spikes, **13** inside the 700–2700 ms stimulus window, **2** outside; firing
  rate **5.0 Hz** over 3.0 s.
- `mean_frequency_1.txt` (41,491 rows, 19,492 unique timestamps): **21,999**
  duplicate timestamp rows collapsed; **5** spikes total, **3** inside
  600–750 ms, matching the eFEL reference counts.
- `spiking_from_beginning_to_end.txt`: **13** clean action potentials, firing
  rate **65.0065 Hz** with a positive Poisson-normal rate interval, mean ISI
  **0.015615 s**.
- `sagtrace_1.txt`: **3** repeated timestamps collapsed, **0** spikes; returns
  finite zero count/rate with `not_quantified` interval and explicit warning
  instead of an error or a fabricated confidence interval.

### Audio — real WAV fixtures

- `test-44100Hz-le-1ch-4bytes.wav`: 44.1 kHz, mono, 4-byte, 0.1 s, 4 envelope points, peak RMS 0.4985.
- `test-8000Hz-le-2ch-1byteu.wav`: 8 kHz, stereo, 1-byte unsigned, 0.1 s, 5 envelope points, peak RMS 0.4928.
- Header, duration, and finite normalized RMS values all verified.

### Video — real clips from unrelated scenes

- All **5/5** SAM 2 gallery clips decode: 1280×720, 287–300 frames at ~29.97 fps
  (juggle 247 frames at 24 fps).
- On `05_default_juggle.mp4` with region `(0.35, 0.15, 1.0, 1.0)`: **9/9**
  real-footage smoke checks pass, **11 confirmed arc bounces**.
- On unrelated clips `01_dog`, `02_cups`, `03_blocks`, `04_coffee`: bright-blob
  (192–300 points) and MOG2 motion (282–295 points) trackers complete without
  crash; source-timing is uniform on all.
- `01_dog`: tracker omits some frames for bright-blob (233/289), but the
  **source-clock** jitter is **1.2e-14** after separating missed detections from
  decoder timing; benchmark correctly stops calling omission "timestamp jitter".

## Defects found by real data and fixed

1. **Rigid CSV parser broke on real tables.**
   - Text metadata columns (`state`, `Run`, specimen labels) caused float-parse
     failures; blank index headers were rejected; only comma delimiters worked.
   - Fixed: parse only selected x/y columns (`resolve_xy`), allow named fallback
     for blank headers, auto-detect comma/tab/semicolon/whitespace, ignore
     comments/BOM, and preserve flexible `x_column`/`y_column` selection.
2. **Michaelis-Menten was biased and brittle.**
   - Lineweaver-Burk reciprocal linearization gave biased Puromycin parameters
     and indeterminate Vmax/Km on DNase Run 1, with no warning.
   - Fixed: Levenberg-Marquardt nonlinear least squares in log-parameter space,
     with Jacobian covariance/delta-method Student-t intervals, heuristic
     fallback initialization and explicit warning, R²/misspecification warnings.
     Puromycin now matches R `nls` to numerical precision.
3. **Gaussian peak fitting failed on real background-bearing spectra.**
   - Absolute-height thresholding and no local baseline led to only 19/196
     quantified peak centers and pathological fits (center outside spectrum,
     huge widths/amplitudes).
   - Fixed: local valley-to-valley linear baseline per peak, local height
     threshold, sanity validation of center/width/amplitude/region, and honest
     `indeterminate` width when narrower than sampling resolution. Result:
     96.5% quantified centers, 0 pathological fits.
4. **Oscillation period failed on real multi-constituent tides.**
   - Naive local-maximum spacing gave 3.99 h or 13.73 h (±2.18 h) on real NOAA
     tide data due to ripples and diurnal inequality.
   - Fixed: golden-section-refined least-squares sinusoid periodogram for the
     dominant period/frequency with periodogram-curvature Student-t intervals;
     peak spacing retained for events/damping; peaks distance-filtered; mixed-mode
     disagreement warning. Tide now recovers 12.4301 h vs M2 12.4206 h.
5. **Video timestamp quality conflated missed detections with source jitter.**
   - Computing jitter over observed-only timestamps made uniform 29.97 fps clips
     with omitted frames look wildly irregular (CV 0.74–1.88).
   - Fixed: `source_timing_from_points` normalizes timestamp deltas by frame-index
     deltas, separating source clock from detection coverage; benchmark and
     pipeline report both observed timing and source timing.
6. **Domain parameter fuzzing could raise non-domain exceptions.**
   - Malformed numeric parameters could escape as raw `ValueError`/`TypeError`
     (HTTP 500 risk).
   - Fixed: registry wraps expected parsing failures as `DomainError` (HTTP 422);
     regression tests cover invalid parameters across domains.
7. **Duplicate timestamps in real neuron exports crashed spike detection.**
   - eFEL's `mean_frequency_1.txt` repeats timestamps on 21,999 extra rows and
     `sagtrace_1.txt` repeats 3 timestamps; `neuroscience.spike_rate` raised
     `DomainError` on these real exports.
   - Fixed: exact duplicate timestamps are collapsed by averaging signal values
     at identical timestamps, with an explicit warning and a
     `duplicate_timestamps_collapsed` model field. Zero-spike traces now report
     finite zero count/rate with `not_quantified` uncertainty (the normal
     approximation cannot give a zero-count interval) and an explicit warning.
8. **Adversarial stress inputs exposed quadratic scaling, non-finite JSON, and
   chunked-body limit gaps.**
   - The Rust bounce detector's candidate evaluation and `EventHypothesis`
     evidence lookup were O(n²); a 20k-row analysis hit the 120 s kernel
     timeout. Extreme values (`1e308`) could produce `NaN`/overflow in domain
     fits or calibrations. Chunked uploads without `Content-Length` could bypass
     the JSON/upload body precheck.
   - Fixed: local-window reversal prefiltering and bounded full-candidate
     evaluation in Rust and the Python fallback (20k-row analysis now
     ~0.6–7.4 s in a debug build), hash-map evidence lookup, recursive
     finite-JSON validation for domain/world results, overflow/singularity
     guards in statistics and domains, and pure-ASGI chunked-body limit
     middleware. Regression tests are in `tests/test_stress.py`.

## Guardrails tested in CI (offline, deterministic)

New regression tests in `tests/test_real_data_regressions.py` cover:
- metadata/blank-header/TSV/semicolon/comment CSV parsing,
- sloped-background Gaussian peak recovery,
- noisy Michaelis-Menten NLS accuracy,
- mixed semidiurnal + diurnal oscillation period recovery,
- source-timing separation of omitted frame gaps vs true jitter,
- malformed-parameter error wrapping,
- duplicate-timestamp collapse and finite zero-spike reporting,
- Monte Carlo 95% interval coverage across calibration, growth, decay, and
  materials (≥85% empirical coverage in 120 seeded trials each),
- adversarial stress regressions: large-track runtime, bounce localization,
  finite-JSON rejection, extreme-value domain errors, and chunked upload limits
  (`tests/test_stress.py`).

## Honest limitations

- Some reference values are literature/approximate (solar cycle, tide constituent)
  or summary-table means, not independent per-observation ground truth.
- Raw-maximum agreement for spectra is an internal proxy; independent chemical
  peak assignments and instrument calibration are not available in the fetched
  dataset.
- Real footage benchmarks are operational smoke checks; the four unrelated
  SAM2 clips are not bouncing-ball ground truth and perfect score on all 9
  bounce checks is not expected there.
- The Mauna Loa CO₂ reference slope is an independent annual-mean OLS estimate
  of the same NOAA series, not an independent instrument; the recent-check
  condition compares 2015–2025 against the full record and should not be read
  as a climate forecast.
- The eFEL traces are curated reference fixtures with known spike counts, not
  human clinical recordings; spike counts depend on the chosen threshold and
  time unit, and the detector is a transparent baseline rather than a
  spike-sorting algorithm.
- Passing these datasets/checks validates tested conditions, not universal
  scientific accuracy. Continue adding independent annotated datasets and
  preserving these regression tests.
