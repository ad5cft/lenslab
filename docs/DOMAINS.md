# LensLab Scientific Domains

LensLab is not a ball-video tool. The video mechanics pipeline is the first
complete workflow; the same observation → evidence → measurement → world-state
discipline now extends to scalar scientific datasets across chemistry, biology,
physics, astronomy, materials, earth, neuroscience, and mechanics.

## Domain result contract (v1)

Every domain module returns the same `domain_analysis` envelope:

```json
{
  "schema_version": 1,
  "result_kind": "domain_analysis",
  "domain": "chemistry",
  "operation": "spectrum",
  "analysis_id": "api-spectrum",
  "input_summary": {"observation_count": 400, "x_label": "wavelength_nm", "y_label": "absorbance"},
  "observations": [{"id": "obs-0", "x": 350.0, "y": 0.001, "x_label": "wavelength_nm", "y_label": "absorbance"}],
  "measurements": [{
    "id": "peak-1-center",
    "quantity": "spectrum.peak_center",
    "value": [450.0],
    "uncertainty": [0.012],
    "unit": "wavelength_nm",
    "coordinate_frame": "domain_units",
    "status": "estimated",
    "event_status": "indeterminate",
    "method": "log_gaussian_quadratic_least_squares",
    "evidence_ids": ["obs-95", "obs-96"],
    "limitations": ["..."],
    "uncertainty_status": {"status": "quantified", "method": "...", "confidence_level": 0.95, "assumptions": ["..."]}
  }],
  "models": [],
  "events": [],
  "warnings": [],
  "limitations": [],
  "provenance": {"module": "lenslab_domains.chemistry", "method_version": "1"}
}
```

The validator enforces the same discipline as the v3 video result:
unique IDs, finite values, evidence links that resolve to observations,
`not_quantified` ⇒ `uncertainty: null`, `quantified` ⇒ matching non-negative
half-widths, and `indeterminate` measurements with `value: null`.

## Discovery and dispatch

```text
GET  /v1/domains                          list domains, operations, input columns
GET  /v1/domains/{domain}                 domain detail
POST /v1/domains/{domain}/{operation}     analyze a CSV or series
CLI: lenslab-domains list | analyze DOMAIN OPERATION --csv file.csv --param key=value
```

Request body:

```json
{
  "analysis_id": "demo-chem",
  "input": {"type": "csv", "csv_text": "wavelength_nm,absorbance\n..."},
  "parameters": {"baseline_correction": "endpoint_linear"}
}
```

Input forms: `{"type": "csv", "csv_text": "..."}`, `{"type": "csv", "path": "..."}`
(path-confined like all API inputs), or `{"type": "series", "x": [...], "y": [...]}`.
CSV parsing auto-detects comma/tab/semicolon/whitespace delimiters, ignores
comments/BOM, replaces blank header cells with `column_<i>`, and converts only
the selected x/y columns so text metadata columns are tolerated. Select columns
with `parameters.x_column` / `y_column` (names or zero-based indices).

## Domains and operations

| Domain | Operation | What it does | Key assumptions / limits |
| --- | --- | --- | --- |
| **Chemistry** | `spectrum` | Local-maximum peak detection with prominence threshold; local valley-to-valley baseline; isolated-Gaussian log-quadratic fit; peak center/height with delta-method Student-t intervals; FWHM, area, integrated signal; provisional peak events; sanity-validation rejects pathological fits. | No chemical identification/deconvolution; overlapping peaks bias fits; wavelength calibration uncertainty not included. |
| **Chemistry** | `calibration` | Linear Beer-Lambert-style calibration with slope/intercept Student-t intervals, R², optional inverse concentration prediction with delta-method interval. | Linear range only; matrix effects/stray light/instrument drift not modeled. |
| **Biology** | `growth` | Log-linear exponential fit → specific growth rate and doubling time with Student-t intervals. | Single exponential phase only; no lag/stationary/death modeling; positive signal required. |
| **Biology** | `michaelis_menten` | Levenberg-Marquardt nonlinear least squares on `v = Vmax*S/(Km+S)` with jacobian covariance/delta-method Student-t intervals and heuristic initialization/warnings. | Unweighted additive-error NLS; no substrate inhibition/cooperativity/inactivation; local linearized covariance. |
| **Physics** | `decay` | Single-exponential decay rate and half-life with intervals. | No background offset or multi-exponential decomposition. |
| **Physics** | `oscillation` | Golden-section-refined least-squares sinusoid periodogram for dominant period/frequency with periodogram-curvature Student-t intervals; distance-filtered peak events; logarithmic-decrement damping estimate and mixed-mode warnings. | Single dominant sinusoid model; multi-mode/forced waveforms bias period/damping intervals; noise/aliasing affect peaks. |
| **Astronomy** | `periodicity` | Vectorized least-squares sinusoid periodogram over uneven sampling; parabolic peak refinement; residual-bootstrap period interval. | Single sinusoid only; no false-alarm probability/red-noise test; cadence aliases require validation. |
| **Materials** | `stress_strain` | Linear elastic slope (Young's modulus), intercept, R² with intervals inside a caller-selected strain window. | No automatic yield detection; plasticity/fracture/unit consistency are caller responsibilities. |
| **Earth** | `seasonal_trend` | Linear trend plus fixed-period sinusoidal harmonic via OLS; slope/intercept/amplitude/phase with Student-t/delta-method intervals; residual R² and model coefficients. | Assumes one fixed period and strictly linear trend; cannot model regime shifts, varying seasonal amplitude, or autocorrelated residuals. |
| **Neuroscience** | `spike_rate` | Robust median/MAD threshold (or explicit threshold) upward-crossing detection with hysteresis; exact duplicate timestamps collapsed by averaging with warning; spike events; firing rate with Poisson-normal interval; mean ISI and ISI CV. | Threshold-dependent detection; one event per contiguous burst; duplicated timestamps are averaged, not resolved independently; not spike sorting/deconvolution; Poisson stationarity assumption (zero-spike interval is `not_quantified`); time unit ms/s handled explicitly. |
| **Mechanics** | video pipeline | `/v1/analyses`, `/v1/pipeline`, `/v1/pipeline-jobs`: observations → Rust measurement kernel → bounce hypotheses → arcs → derived physics → advice/artifacts. | Single-candidate bounce detector; planar scale calibration; multi-object identity heuristic. |

## Model comparison

`POST /v1/models/compare` (and `lenslab_analysis.model_selection.compare_models`)
fits `linear`, `quadratic`, `exponential`, `power_law`, and `sinusoid` candidate
models to one x/y series. Each fitted model reports parameters, SSE/RMSE/MAE/R²,
residual series and summary, worst residual location, lag-1 residual
autocorrelation, assumptions, and limitations. Models are ranked by AICc when
valid (otherwise AIC) with AIC/AICc/BIC deltas and normalized weights; a
`bic_ranking` is also returned. Models with inapplicable domains (for example
power law with non-positive x/y) are reported as `not_applicable` with reasons,
never silently dropped. Information criteria compare relative fit only; the
best model is not proof of mechanism, and parameter/prediction intervals are not
propagated by this comparison endpoint.

## Example: chemistry spectrum via HTTP

```sh
curl -X POST http://localhost:8000/v1/domains/chemistry/spectrum \
  -H 'content-type: application/json' \
  -d '{
    "analysis_id": "uvvis-1",
    "input": {"type": "csv", "path": "examples/uvvis-spectrum.csv"},
    "parameters": {"baseline_correction": "none", "min_prominence_fraction": 0.05}
  }'
```

## Example: biology growth curve via CLI

```sh
lenslab-domains analyze biology growth --csv growth.csv \
  --x-column time_min --y-column od600 --confidence-level 0.95
```

## Extension rules for new domains

1. Keep domain math in its own module under `lenslab_domains/` and register it
   in `registry.OPERATIONS`; do not bake domain assumptions into the shared
   evidence contract or API layer.
2. Every numeric claim must be an evidence-linked measurement with explicit
   units, method, status, uncertainty status, half-widths when quantified, and
   limitations. Use `value: null` + `status: "indeterminate"` when the model or
   data cannot identify the quantity.
3. Accept CSV/series input via `resolve_xy`; never bypass path confinement.
4. Call `build_domain_result` / `validate_domain_result` so evidence and
   uncertainty consistency are enforced.
5. Add tests for: exact recovery on synthetic ground truth, uncertainty
   containment, indeterminate/failure cases, CSV column selection, API
   validation, and at least one limitation/assumption assertion.
6. Record the model equation and parameter estimates in `models`; cross-model
   comparison is available separately via `POST /v1/models/compare` so candidate
   models are ranked with residual diagnostics and information criteria rather
   than silently replacing evidence.

## Open-source ecosystem to integrate next

The domain core is clean-room and dependency-light, but the scientific Python
ecosystem can accelerate deeper coverage:

| Area | Open-source project(s) | Planned integration |
| --- | --- | --- |
| Spectroscopy | SpectroChemPy, RamPy, spectrapepper, pybaselines, nmrglue, Radis | Baseline methods (ALS/airPLS), Savitzky-Golay/derivatives, Lorentzian/Voigt/NMR line shapes, JCAMP-DX readers. |
| Chemistry | RDKit, Open Babel, ChemPy, cantera, mendeleev | Molecular identity/property metadata alongside measured peaks; kinetics and thermodynamics models. |
| Biology | Biopython, statsmodels, SciPy | Sequence/structure metadata, nonlinear Michaelis-Menten/dose-response fits, survival models. |
| Physics/Astronomy | SciPy, Astropy, SunPy, ObsPy | Real Lomb-Scargle/false-alarm probabilities, light-curve/transit models, seismic waveform channels. |
| Materials | pymatgen, ASE, pyiron, scikit-beam | Crystallography/structure provenance, constitutive models, beamline data adapters. |
| Units/uncertainty | Pint, obsarray, yadg, CoMet Toolkit | Dimensional analysis, measurement uncertainty propagation, CF/FAIR metadata. |
| Provenance/Fair data | datalab, Sensor Management System (SMS), time.IO, Prov/Ontology tooling | Rich metadata catalogs, persistent identifiers, audit exports. |
| Tracking/Perception | SAM 2, Norfair, ByteTrack/OC-SORT, Roboflow Trackers, OpenCV trackers | General detector adapters, ReID/camera compensation, real model validation. |

Integrations should remain optional extras so the base install stays fast,
permissively licensed, and reproducible.
