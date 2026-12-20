<p align="center">
  <img src="docs/assets/brand-mark.svg" width="96" alt="LensLab mark">
</p>

<p align="center">
  <img src="docs/assets/hero-banner.svg" width="100%" alt="LensLab — From raw observations to evidence-backed scientific world models">
</p>

<p align="center">
  <strong>An observation-to-world-model engine that turns video, spectra, time series, and sensors into structured, measurable, evidence-backed knowledge — across physics, chemistry, biology, astronomy, materials, and beyond.</strong><br>
  <sub>Built for evidence, not vibes. Every number carries units, method, uncertainty status, assumptions, evidence links, and limitations.</sub>
</p>

<p align="center">
  <img src="https://img.shields.io/badge/Python-3.10%2B-3776AB?style=flat-square&logo=python&logoColor=white" alt="Python 3.10+">
  <img src="https://img.shields.io/badge/FastAPI-backend-009688?style=flat-square&logo=fastapi&logoColor=white" alt="FastAPI">
  <img src="https://img.shields.io/badge/Rust-kernel-000000?style=flat-square&logo=rust&logoColor=white" alt="Rust kernel">
  <img src="https://img.shields.io/badge/OpenCV-perception-5C3EE8?style=flat-square&logo=opencv&logoColor=white" alt="OpenCV">
  <img src="https://img.shields.io/badge/SQLite-world%20state-003B57?style=flat-square&logo=sqlite&logoColor=white" alt="SQLite">
  <img src="https://img.shields.io/badge/Domains-7%20scientific%20modules-ff6b6b?style=flat-square" alt="7 scientific domain modules">
</p>
<p align="center">
  <img src="https://img.shields.io/badge/Python%20tests-178%20passing-2ea44f?style=flat-square" alt="Python tests">
  <img src="https://img.shields.io/badge/Real%20data-33%2F33%20checks-2ea44f?style=flat-square" alt="Real data validation">
  <img src="https://img.shields.io/badge/Rust%20tests-53%20passing-2ea44f?style=flat-square" alt="Rust tests">
  <img src="https://img.shields.io/badge/Rendered%20GT%20bench-12%2F12-2ea44f?style=flat-square" alt="Rendered benchmark">
  <img src="https://img.shields.io/badge/Real%20clip%20smoke-9%2F9-2ea44f?style=flat-square" alt="Real clip smoke">
  <img src="https://img.shields.io/badge/Results-v3%20schema-6b7280?style=flat-square" alt="Result schema">
  <img src="https://img.shields.io/badge/Console-Next.js%20%2B%20TS-000000?style=flat-square&logo=next.js&logoColor=white" alt="Next.js reference console">
</p>

<p align="center">
  <img src="docs/assets/stats-strip.svg" width="100%" alt="LensLab stats: 7 scientific domain modules plus mechanics, 178 Python tests, 53 Rust kernel tests, 12/12 rendered ground-truth checks, 9/9 real clip smoke checks, V3 versioned contracts">
</p>

<p align="center">
  🔥 <a href="#-problem">Problem</a> ·
  💡 <a href="#-vision">Vision</a> ·
  🧪 <a href="#-scientific-domains">Domains</a> ·
  🧬 <a href="#-what-makes-lenslab-different">Why LensLab</a> ·
  🏗️ <a href="#-architecture">Architecture</a> ·
  ⚡ <a href="#-quickstart">Quickstart</a> ·
  🎯 <a href="#-result-contract--semantics">Contract</a> ·
  🧠 <a href="#-world-state--corrections">World State</a> ·
  🛰️ <a href="#-observation-channels">Channels</a> ·
  📊 <a href="#-validation--benchmarks">Validation</a> ·
  📚 <a href="#-documentation">Docs</a> ·
  🌱 <a href="#-opensource-ecosystem--next-horizons">Ecosystem</a> ·
  🧭 <a href="#-roadmap">Roadmap</a>
</p>

---

## 🔥 Problem

Science and engineering teams swim in observations: video, spectra, chromatograms, growth curves, sensor logs, light curves, stress-strain traces, audio, simulations. Existing tools usually stop at one of two extremes:

- **Raw processing scripts** that produce plausible-looking numbers without units, provenance, uncertainty, or failure semantics; or
- **Isolated dashboards** that cannot connect a claim back to the observations, method, assumptions, and evidence that produced it.

Worse, most systems blur what was **observed** with what was **inferred**, and quietly fill unidentifiable quantities with confident-looking guesses.

**LensLab is the missing middle layer:** an observation-to-world-model engine where every derived claim is traceable, uncertainty is explicit, corrections preserve history, and domain-specific science lives in replaceable modules rather than one giant monolith.

## 💡 Vision

> **LensLab turns observations of the world into structured, measurable, evidence-backed models — and makes clear what the evidence cannot establish.**

```text
Reality → Observations → Evidence-linked World Models → Verifiable Knowledge
```

### Explain it simply

1. **Watch something.** Upload a video of a bouncing ball, a leaf growing, or a colour changing (or paste a scientific dataset such as a spectrum).
2. **Tell LensLab what to look at.** Draw a box around the ball/leaf/region, or choose a domain dataset.
3. **Get structured science.** LensLab tracks or parses the observations and returns numbers with units, method, graphs and limitations — e.g. peak speed, acceleration, momentum, gravity, bounces; area growth rate and doubling time; colour change ΔE; or spectral peaks. Newtonian videos get real v–t, a–t, a–s, v–s, phase-portrait and (when mass is supplied) energy/momentum graphs; other domains get growth/log-growth, RGB/ΔE/chromaticity, log–log MSD, light curves and phase folds. The optional vision model only selects graph recipes from a fixed catalog; all graph values are computed locally on CPU. Newtonian analysis repairs isolated tracker spikes, uses segmented quadratic smoothing with windows clamped at impacts, detects bounces, fits each free-flight arc (y(t) quadratic, v_y(t) linear) and overlays fits/residuals plus fitted gravity and restitution. Growth analysis reports both exponential and logistic S-curve fits. Optional 3D world reconstruction delegates heavy lifting to existing projects (LingBot-Map adapter, or a command adapter for VGGT/DUSt3R/MASt3R/CUT3R/Map2SLAM/COLMAP) and includes a CPU MiDaS-Small ONNX monocular-depth mesh backend for static-camera clips, with an honest OpenCV SfM/bearing fallback and explicit scale/static-camera limitations.
4. **Keep it honest.** If a scale or mass is missing, units stay in pixels; if the data cannot identify a quantity, the result says `indeterminate`/not quantified instead of inventing a number. Every claim links back to the frames or data rows that produced it.

Design principles:

- **Evidence before assertion** — every measurement/event cites observations and method metadata.
- **Identifiability before confidence** — if the data cannot identify a quantity, the result is `indeterminate` with `value: null`.
- **Uncertainty is part of the result** — quantified intervals carry method, confidence level, and assumptions; otherwise they are explicitly `not_quantified`.
- **General infrastructure, specific science** — shared evidence/result/world-state layers; domain maths stay separate.
- **Replaceable perception and domain models** — video trackers, detectors, and scientific estimators sit behind stable interfaces.
- **Corrections never erase history** — world-state revisions are immutable and auditable.
- **Ask for better evidence** — active-observation advice names what is missing and what to collect next.

## 🧪 Scientific Domains

LensLab is **no longer just ball video**. The video mechanics pipeline is one complete workflow; the domain layer now spans multiple sciences with the same evidence discipline.

| Domain | Operations | What you get | Endpoint |
| --- | --- | --- | --- |
| 🧪 **Chemistry** | `spectrum`, `calibration` | Peak detection, isolated-Gaussian fitting (center/height with Student-t intervals), FWHM, area, integrated signal; Beer-Lambert calibration slope/intercept with intervals and optional inverse concentration prediction. | `POST /v1/domains/chemistry/spectrum` · `/calibration` |
| 🧬 **Biology** | `growth`, `michaelis_menten` | Exponential growth rate and doubling time with intervals; Michaelis-Menten Vmax/Km via Levenberg-Marquardt nonlinear least squares with Jacobian covariance/delta-method intervals. | `POST /v1/domains/biology/growth` · `/michaelis_menten` |
| ⚛️ **Physics** | `decay`, `oscillation` + mechanics | Exponential decay rate and half-life; golden-section-refined sinusoid periodogram for dominant period/frequency with curvature intervals; logarithmic-decrement damping ratio/rate; plus full video kinematics/bounce/arc physics. | `POST /v1/domains/physics/decay` · `/oscillation` · `/v1/pipeline` |
| 🔭 **Astronomy** | `periodicity` | Least-squares sinusoid periodogram for unevenly sampled light curves, peak refinement, residual-bootstrap period/frequency intervals. | `POST /v1/domains/astronomy/periodicity` |
| 🧱 **Materials** | `stress_strain` | Linear elastic modulus (Young's modulus), intercept, R² and intervals inside a caller-selected elastic window. | `POST /v1/domains/materials/stress_strain` |
| 🌍 **Earth** | `seasonal_trend` | Linear trend plus fixed-period sinusoidal harmonic with OLS Student-t/delta-method intervals for slope, amplitude, and phase. | `POST /v1/domains/earth/seasonal_trend` |
| 🧠 **Neuroscience** | `spike_rate` | Robust MAD threshold upward-crossing spike detection with Poisson-approximate firing rate, inter-spike-interval statistics, and spike events. | `POST /v1/domains/neuroscience/spike_rate` |
| 🎯 **Mechanics** | video pipeline | Evidence-linked trajectories, OLS velocity/acceleration with Student-t CIs, bounce hypotheses, apex-to-apex arcs, gravity/restitution/bounce interval/peak speed, multi-object tracking, overlays and artifacts. | `POST /v1/analyses` · `/v1/pipeline` · `/v1/pipeline-jobs` |
| 📊 **Model comparison** | candidate fits | Linear, quadratic, exponential, power-law, and sinusoid fits with residuals, assumptions, AIC/AICc/BIC, weights, and ranking. | `POST /v1/models/compare` |

Explore domains programmatically:

```sh
curl http://localhost:8000/v1/domains
lenslab-domains list
```

Full contract, formulas, assumptions, limitations, and extension guide: [`docs/DOMAINS.md`](docs/DOMAINS.md).

## 🧬 What makes LensLab different

- **One observation → world-model contract across modalities and domains.** Video tracks, WAV audio envelopes, numeric sensor series, spectra, growth curves, decay traces, light curves, and stress-strain data all produce structured evidence-linked results with shared semantics.
- **Uncertainty is typed, not decorative.** Measurements carry `value`, `uncertainty` half-widths, `uncertainty_status` (`quantified` vs `not_quantified`), status (`observed`, `estimated`, `calibrated_estimate`, `validated`, `indeterminate`), `event_status`, units, method, evidence IDs, and limitations.
- **Immutable world-state revisions, corrections, competing hypotheses, and entity resolution.** Every analysis can be persisted in SQLite (store schema v2 with migrations); users can correct observations, calibrate, relabel entities, add/update/remove competing hypotheses, link entities to a canonical alias catalog, or recompute models — the old revision remains intact with an audit diff and a typed evidence graph.
- **Active-observation advice and experiment planning.** LensLab identifies scale, calibration, timing, observation-support, event-confirmation, monocular-depth, and independent-channel gaps; ranks uncertainty drivers; plans D-/A-/c-optimal next sampling times via Fisher information; plans model-discriminating observations; and validates recommendations prospectively.
- **Multiple observation channels, alignment uncertainty, and conflict diagnostics.** Audio WAV RMS envelopes and generic sensor series align to track time with nearest/linear interpolation and clock-offset correction; onset/event fusion reports corroboration, ambiguity, unmatched evidence, conflicts, and optional offset search without pretending temporal proximity proves coupling.
- **Systematic error budgets and versioned regression tracking.** First-order error-budget propagation combines residual statistical intervals with calibration, timing, and AR(1) correlated tracking uncertainty; reports include runtime versions and can be compared for regressions across versions.
- **Rust measurement core.** Deterministic, zero-dependency Rust kernel with OLS fits, Student-t intervals, motion classification, bounce kink analysis, trajectory reflection, planar scale calibration, validated `WorldModel`, and dependency-free JSON codec.
- **Perception is replaceable.** Template matching, Lucas-Kanade optical flow, OpenCV MIL/KCF/CSRT, bright-blob, MOG2 motion with optional translation camera-motion compensation, optional SAM 2 adapter, and Kalman + Hungarian + appearance-cue multi-object association.
- **Production-minded backend and a reference console.** Versioned API, OpenAPI docs, async jobs with progress, artifact downloads, path confinement, CORS, API keys, request IDs, security headers, readiness/liveness, Prometheus metrics, non-root Docker image, plus a minimal Next.js + TypeScript + Tailwind + shadcn/ui console in `frontend/` that exercises every API area.

## 🏗️ Architecture

<p align="center">
  <img src="docs/assets/architecture.svg" width="100%" alt="LensLab architecture: observation channels feed measurement kernel and domain modules, then world-state engine and API">
</p>

```text
Observation channels                  Evidence & inference                 Products
─────────────────────                 ────────────────────                 ────────
video frames/tracks    ──┐
WAV audio envelopes    ──┼──▶  validated observations  ──▶  Rust mechanics kernel  ──┐
sensor / CSV series    ──┤            + evidence IDs       + scientific domains    ├──▶  world-state revisions (SQLite)
spectra / curves       ──┘                                   (chem/bio/physics/…)   │     + active advice
                                                                                    └──▶  FastAPI · jobs · artifacts · world queries
```

Repository map:

```text
crates/lenslab-kernel/     Rust deterministic measurement kernel + CLIs (zero external crates)
lenslab_video/             Video tracking providers, multi-object association, audio WAV envelope, timing/channels
lenslab_domains/           Chemistry, biology, physics, astronomy, materials, earth, neuroscience modules + registry
lenslab_analysis/          Shared analysis services: advice, uncertainty budgets, fusion, model comparison, experiment planning
lenslab_pipeline/          One-command video → result/report/track CSV/overlay + advice
lenslab_api/               FastAPI service, jobs, world-state SQLite store, corrections, auth/security/ops
lenslab_eval/              Synthetic, rendered ground-truth, reference-manifest, corpus, cross-modal, experiment & real-footage benchmarks
frontend/                  Minimal Next.js + TypeScript + Tailwind + shadcn/ui API console (runtime-configurable API base/key)
docs/                      Contracts, domain guide, API, production ops, schemas, vision/roadmap
tests/                     Python test suite (API, domains, tracking, world state, benchmarks)
```

## ⚡ Quickstart

```sh
# Install Python packages + API/dev extras and build the Rust kernel
python -m pip install --editable ".[dev,api]"
cargo build --release -p lenslab-kernel --bins

# Run the API
lenslab-api            # http://localhost:8000/docs

# Synthetic evaluation + codec-aware rendered ground-truth benchmark
lenslab-eval --seeds 5
lenslab-bench --rendered-benchmark
lenslab-validate-corpus --output docs/validation_corpus_report.json
lenslab-validate-fusion --output docs/cross_modal_fusion_report.json
lenslab-validate-experiments --output docs/experiment_planning_report.json

# Real-footage pipeline (fetch a SAM 2 gallery clip first if needed)
scripts/fetch_sam2_gallery.sh var/real-footage
lenslab-pipeline var/real-footage/05_default_juggle.mp4 \
  --region 0.35,0.15,1.0,1.0 --out var/real-footage/juggle.lenslab
cat var/real-footage/juggle.lenslab/summary.txt
```

### Reference API console (optional)

The quickest way to run both the API and the console together:

```sh
scripts/dev.sh    # API on :8000, console on :3000
```

Or start the backend first, then the Next.js console:

```sh
lenslab-api    # http://localhost:8000

cd frontend
npm install
npm run dev    # http://localhost:3000
```

The console defaults to `NEXT_PUBLIC_LENSLAB_API_URL` or `http://localhost:8000`;
the API base URL and optional `X-API-Key` can also be changed at runtime under
**Connection settings** in the sidebar. The root route `/` (and `/lab`) is the
Video Lab: upload a clip, drag a box around a ball/leaf/colour patch, choose
Motion / Growth / Color, and read the derived measurements and graphs. Other
routes: `/domains` (sample-enabled cross-domain lab), `/overview` (API status
and endpoint index), `/analysis`, `/media`, `/worlds`, and `/tools`.
See [`frontend/README.md`](frontend/README.md). Requires Node.js 20+.

### Video Lab API example

Upload a video, then analyse a user-selected box in one request:

```sh
VIDEO_ID=$(curl -s -F "file=@clip.mp4" http://localhost:8000/v1/videos \
  | python -c "import sys,json; print(json.load(sys.stdin)['video_id'])")

curl -s -X POST http://localhost:8000/v1/lab/analyze \
  -H 'content-type: application/json' \
  -d "{\"video_id\":\"$VIDEO_ID\",\"bbox\":[616,285,76,72],\"mode\":\"motion\",\"mass_kg\":0.45}"
```

Supported modes: `motion` (velocity vectors, acceleration, momentum vectors,
kinetic energy, impulse, bounces, fitted gravity, automatic oscillation period),
`growth` (segmented area, growth rate, doubling time), `color` (RGB/HSV/Lab
kinetics, colour change ΔE), `particles` (multi-particle/cell detection,
Kalman+Hungarian tracking, MSD, diffusion coefficient, anomalous exponent), and
`photometry` (background-subtracted aperture light curves + periodicity). Add
`pixels_per_meter` (or a `calibration` object) to convert pixel-space
quantities into SI units; without it every speed/acceleration/momentum unit
explicitly remains in pixels. Mode-specific detector parameters can be passed
under `parameters` (e.g. `frame_stride`, particle `threshold_sigma`, `polarity`).
`GET /v1/ecosystem` reports runtime availability of the optional external
vision/3D/storage ecosystem (see [`docs/ECOSYSTEM.md`](docs/ECOSYSTEM.md)).

If the console shows "Could not reach LensLab at http://localhost:8000", the API
is not running or the configured base URL is wrong; start it with `lenslab-api`
(or `scripts/dev.sh`) and press **Refresh**.

### Chemistry spectrum example (HTTP)

```sh
curl -X POST http://localhost:8000/v1/domains/chemistry/spectrum \
  -H 'content-type: application/json' \
  -d '{
    "analysis_id": "uvvis-demo",
    "input": {"type": "csv", "csv_text": "wavelength_nm,absorbance\n400,0.05\n450,1.0\n500,0.08\n"},
    "parameters": {"min_prominence_fraction": 0.05}
  }'
```

### Biology growth curve example (CLI)

```sh
lenslab-domains analyze biology growth --csv growth.csv \
  --x-column time_min --y-column od600 --confidence-level 0.95
```

### Video pipeline example (HTTP)

```sh
# upload a video
VIDEO_ID=$(curl -s -F "file=@clip.mp4" http://localhost:8000/v1/videos | python -c "import sys,json; print(json.load(sys.stdin)['video_id'])")

# async end-to-end pipeline with progress + downloadable artifacts
curl -X POST http://localhost:8000/v1/pipeline-jobs \
  -H 'content-type: application/json' \
  -d "{\"analysis_id\":\"demo\",\"input\":{\"type\":\"video\",\"video_id\":\"$VIDEO_ID\",\"method\":\"auto\"}}"
```

## 🎯 Result contract & semantics

- **Video mechanics → v3 result envelope** ([`docs/RESULT_CONTRACT.md`](docs/RESULT_CONTRACT.md), schemas v1/v2/v3): observations, entities, calibrations, measurements, relationships, event hypotheses.
- **Scientific domains → domain result v1** ([`docs/DOMAINS.md`](docs/DOMAINS.md)): observations, measurements, models, events, warnings, limitations, provenance.
- **Enforcement:** unique IDs, finite numbers, evidence references that resolve, uncertainty-shape consistency, `confirmed` events require quantified uncertainty, `indeterminate` measurements have `value: null`.
- **Perception scores are provider diagnostics**, not probabilities or physical uncertainty. Event status is statistical support, never ground truth.

## 🧠 World state & corrections

Every synchronous `/v1/analyses` request and completed analysis job persists revision `0` in `<LENSLAB_DATA_DIR>/worlds.sqlite3`. Corrections create new immutable revisions while preserving prior evidence:

```text
POST   /v1/worlds                                  import a v3 envelope
GET    /v1/worlds?limit=&offset=                   list stored worlds
GET    /v1/worlds/{analysis_id}                    latest revision + result + metadata
GET    /v1/worlds/{analysis_id}/revisions          revision history / audit diffs
GET    /v1/worlds/{analysis_id}/revisions/{n}      immutable snapshot
POST   /v1/worlds/{analysis_id}/corrections        observation / calibration / entity / recompute / hypothesis add/update/remove
POST   /v1/worlds/{analysis_id}/query              filtered evidence-graph queries
GET    /v1/worlds/{analysis_id}/graph              typed world property graph (revision optional)
GET    /v1/worlds/{analysis_id}/entities           world entities + catalog identity links
POST   /v1/worlds/{analysis_id}/entities/resolve   link world entities to canonical catalog entities
GET    /v1/worlds/{analysis_id}/uncertainty-budget first-order systematic + statistical error budget
GET    /v1/worlds/{analysis_id}/advice             active-observation recommendations
GET    /v1/entities / POST /v1/entities / POST /v1/entities/resolve   cross-world entity catalog & aliases
DELETE /v1/worlds/{analysis_id}                    delete world + revisions
```

Example observation correction:

```json
{
  "kind": "observation_correction",
  "observation_id": "frame-7",
  "coordinates": [320.5, 210.0],
  "timestamp_s": 0.7
}
```

Observation/calibration/recompute corrections rerun the measurement kernel from stored source observations (including inverse recovery from calibrated envelopes), returning a fresh validated envelope + `revision`, `parent_revision`, and `changes`.

## 🛰️ Observation channels

- **Video:** `/v1/videos` upload/list/download/delete; analysis from CSV, inline observations, or uploaded video; pipeline and pipeline jobs with artifacts (`result.json`, `summary.txt`, `track.csv`, `overlay.mp4`, per-object CSVs).
- **WAV audio and sensor series:** `/v1/audio` upload/list/envelope/delete; PCM WAV decoding, normalized RMS envelope; nearest or linear-interpolated alignment with clock-offset correction and alignment-uncertainty/skew diagnostics; `POST /v1/channels/align` for direct alignment; `POST /v1/channels/fuse` for onset detection, event corroboration/conflict diagnostics, and optional clock-offset search.
- **Scientific series/CSV:** `/v1/domains/{domain}/{operation}`, `lenslab-domains` CLI, `POST /v1/models/compare`, and `POST /v1/uncertainties/propagate`.
- **Experiment planning:** `POST /v1/experiments/plan` (parameter estimation, model discrimination, or uncertainty-driver ranking) and `POST /v1/experiments/validate` (prospective validation).

## 📊 Validation & benchmarks

| Suite | Result | What it covers |
| --- | --- | --- |
| Python test suite | **207 passing** | API contract/security, domains, diffusion/particles/photometry, model comparison, experiment planning, uncertainty budgets, fusion, tracking, multi-object, Video Lab growth/motion/colour, world revisions/corrections/entities/hypotheses, audio, advice, benchmark harness, real-data regressions, Monte Carlo coverage, adversarial stress regressions |
| Real-data validation | **33/33 checks across 9 domains** | Internet-sourced Raman spectra, Puromycin/DNase/ChickWeight, Indometh, NOAA tide, sunspot cycles, NOAA Mauna Loa CO₂, BlueBrain eFEL neuron traces, ABS/HIPS/PLA tensile tests, WAV fixtures, SAM 2 video clips |
| Frontier real-video validation | **5/5 checks** | Real Wikimedia plant timelapse, chemical traffic light, blocked pendulum; real trackpy 1-µm latex-sphere microscopy; real MIT TESS light curve |
| Reference console | **typecheck + build clean** | Next.js 16 App Router, 7 routes, runtime API base/key settings, shadcn/ui-style components |
| Rust kernel tests | **53 passing** | OLS/Student-t CIs, bounce detection, reflection, calibration, validation, JSON codec, CLI round-trips |
| Validation corpus | **8/8 checks across 13 cases** | Synthetic kinematics + rendered blur/camera-motion/occlusion perturbations + calibration-error budget Monte Carlo |
| Cross-modal experiment | **3/3 checks** | Video-only event error 0.0250 s → fused 0.0000 s; conflict scenario exposes 2 disagreements |
| Experiment-planning validation | **6/6 checks** | Planned D-optimal sampling beats random sampling for linear and quadratic designs |
| Synthetic evaluation | **32/32 checks** | Noise, irregular sampling, missing frames, ballistic, bounce; interval coverage |
| Rendered ground-truth benchmark | **12/12 checks** | Codec-aware rendered clips: tracking RMSE, gravity, restitution, bounce interval |
| Real clip smoke benchmark | **9/9 checks** | SAM 2 `05_default_juggle.mp4`, 16 arcs, 11 confirmed bounces, Rust kernel |
| Reference-manifest validation | Supported | User-annotated real footage: position RMSE/MAE/p95/bias, metric errors, event-time error, pass/fail |

```sh
pytest -q
cargo test --workspace --all-targets
python -m lenslab_eval --seeds 5
lenslab-bench --rendered-benchmark
lenslab-validate-real --output docs/real_data_validation_report.json
lenslab-validate-frontier --output docs/frontier_validation_report.json
lenslab-validate-corpus --output docs/validation_corpus_report.json
lenslab-validate-fusion --output docs/cross_modal_fusion_report.json
lenslab-validate-experiments --output docs/experiment_planning_report.json
lenslab-regression-check --baseline old.json --current new.json
lenslab-bench --reference-manifest path/to/manifest.json
```

See [`docs/REAL_DATA_VALIDATION.md`](docs/REAL_DATA_VALIDATION.md) and
[`docs/FRONTIER_VALIDATION.md`](docs/FRONTIER_VALIDATION.md) for the
internet-data validation reports: datasets, exact accuracy numbers, defects
discovered, fixes applied, and honest limitations. The 19-project open-source
ecosystem assessment is in [`docs/ECOSYSTEM.md`](docs/ECOSYSTEM.md).

**Honest limits are stated in every report:** synthetic/rendered clips are not real-world accuracy claims; reference benchmarks are only as trustworthy as supplied annotations; intervals cover model scatter under stated assumptions unless explicitly extended.

## 📚 Documentation

| Document | What lives there |
| --- | --- |
| [`docs/VISION.md`](docs/VISION.md) | Purpose, ambition, principles, what success means |
| [`docs/DOMAINS.md`](docs/DOMAINS.md) | Scientific domain contract, operations, examples, extension guide, open-source roadmap |
| [`docs/API.md`](docs/API.md) | All endpoints, jobs, errors, world store, corrections, audio, domains, advice |
| [`docs/PRODUCTION.md`](docs/PRODUCTION.md) | Deployment, env vars, security checklist, storage layout, scaling boundaries |
| [`docs/RESULT_CONTRACT.md`](docs/RESULT_CONTRACT.md) | v3 result envelope, uncertainty/event semantics, evolution rules |
| [`docs/MEASUREMENT_AND_EVIDENCE.md`](docs/MEASUREMENT_AND_EVIDENCE.md) | Evidence, uncertainty, identifiability rules |
| [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md) | System boundaries and data flow |
| [`docs/EVALUATION.md`](docs/EVALUATION.md) | Evaluation design, rendered/reference/real benchmarks, findings |
| [`docs/REAL_DATA_VALIDATION.md`](docs/REAL_DATA_VALIDATION.md) | Internet-sourced multi-domain validation results, defects fixed, limitations |
| [`frontend/README.md`](frontend/README.md) | Reference Next.js console: routes, runtime configuration, run/build instructions |
| [`docs/ROADMAP_COMPLETION.md`](docs/ROADMAP_COMPLETION.md) | Requirement-by-requirement Stage 3–7 completion map, tests, committed reports |
| [`docs/WORLD_STATE.md`](docs/WORLD_STATE.md) | Store schema/migrations, revisions, competing hypotheses, entity resolution, graph |
| [`docs/CROSS_MODAL.md`](docs/CROSS_MODAL.md) | Channel alignment/interpolation/clock offsets, fusion/conflict diagnostics, prospective experiment |
| [`docs/RESEARCH.md`](docs/RESEARCH.md) | Open-source landscape, licenses, decisions, domain integration survey |
| [`docs/MVP.md`](docs/MVP.md) | First milestone workflow and acceptance criteria |
| [`ROADMAP.md`](ROADMAP.md) | Stage 0–7 capability roadmap and implementation status |

## 🌱 Open-source ecosystem & next horizons

LensLab deliberately builds the **evidence/world-state layer** clean-room and lightweight, while tracking open-source projects that can accelerate domain depth without compromising licensing or reproducibility:

- **Spectroscopy / chemistry:** SpectroChemPy, RamPy, spectrapepper, pybaselines, nmrglue, Radis, RDKit, Open Babel, ChemPy, cantera.
- **Biology / statistics:** Biopython, SciPy, statsmodels, PyMC.
- **Physics / astronomy / earth:** Astropy, SunPy, ObsPy, SciPy, scikit-beam, Pint.
- **Materials / chemistry infrastructure:** pymatgen, ASE, pyiron.
- **Units, uncertainty & FAIR data:** yadg, obsarray, CoMet Toolkit/punpy, datalab, Sensor Management System, time.IO, Snakemake/Dask/Prefect.
- **Perception / tracking:** SAM 2, Norfair, ByteTrack, OC-SORT, Roboflow Trackers, OpenCV trackers.

Full survey and decisions: [`docs/RESEARCH.md`](docs/RESEARCH.md).

**Next ambitious integrations:** optional SpectroChemPy/RamPy baseline & line-shape adapters; RDKit/Biopython/Astropy metadata enrichment; SciPy/Astropy Lomb-Scargle with false-alarm probabilities; Pint dimensional analysis and obsarray/yadg uncertainty propagation; nonlinear model comparison; multi-view/3D; and a durably queued, object-stored, multi-tenant deployment.

## 🧭 Roadmap

| Stage | Status |
| --- | --- |
| 0 — Foundation | ✅ Complete |
| 1 — Measurement kernel | ✅ Complete |
| 2 — First end-to-end video reconstruction | ✅ Complete |
| 3 — Validation & scientific credibility | ✅ Complete: synthetic + rendered + perturbation corpus + reference-manifest + real smoke + real-data validation + error budgets + version regression tracking (broad annotated real-footage ground truth remains a documented corpus limit) |
| 4 — World-state engine | ✅ Complete: SQLite revisions, corrections, competing hypotheses, queries, evidence lookup, typed graph, entity-resolution catalog, namespaced multi-object identities |
| 5 — Additional observation channels | ✅ Complete: WAV audio envelope + sensor alignment (nearest/linear, clock offsets, uncertainty), cross-modal fusion/conflicts, prospective improvement experiment |
| 6 — Domain modules & model comparison | ✅ Complete: 7 scientific domain modules (chemistry, biology, physics, astronomy, materials, earth, neuroscience) + mechanics + AIC/AICc/BIC model-comparison engine |
| 7 — Active observation & research workflows | ✅ Complete: advice, uncertainty-driver ranking, Fisher-information experiment planning (D/A/c), model discrimination planning, prospective validation |

The destination is deliberately ambitious: a universal observation-to-world-model substrate where domain science is deep, evidence is traceable, uncertainty is honest, and the system helps decide what to observe next. Stages 0–7 are implemented; see [`docs/ROADMAP_COMPLETION.md`](docs/ROADMAP_COMPLETION.md) for the requirement-by-requirement map and [`ROADMAP.md`](ROADMAP.md) for capability gates and honest remaining research limits.

---

<p align="center">
  <sub>LensLab is backend + scientific infrastructure with a minimal reference console in <code>frontend/</code>; any HTTP client can build against the open OpenAPI contract.</sub><br>
  <sub>Built with Rust · Python · FastAPI · OpenCV · NumPy · SQLite — and an allergy to unfalsifiable numbers.</sub>
</p>
