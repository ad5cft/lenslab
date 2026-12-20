# LensLab Roadmap

This roadmap turns LensLab's ambition into a sequence of testable capabilities. It is capability-based rather than calendar-based: advance when evidence and quality gates are met, not merely when a date arrives. It is intentionally ambitious about the destination and disciplined about what each stage must prove.

## North star

**Minimize the cost of converting an observation into validated, reusable knowledge.**

The project succeeds by making reliable, traceable inference easier—not by maximizing file counts, supported formats, or model calls.

## Stage 0 — Establish the foundation

**Objective:** Make the repository and team ready to build a reproducible analysis system.

- Agree on the first supported video scenario and frontend/backend contract.
- Establish development, test, formatting, and CI conventions.
- Define versioned schemas for assets, observations, entities, measurements, evidence, warnings, and analysis status.
- Decide how sample data and generated artifacts are stored; keep large media out of source control.
- Record architectural decisions, including Python orchestration and the proposed Rust measurement-kernel boundary.

**Exit gate:** A small example record can represent an observation and a derived measurement without conflating evidence, inference, units, or uncertainty.

## Stage 1 — Measurement kernel

**Objective:** Prove that LensLab can turn timestamped image-space positions into disciplined motion estimates.

- Implement coordinate and unit types, calibration representation, timestamp handling, and trajectory estimation.
- Use Rust for the deterministic quantitative kernel if the team can support its integration; define a narrow, versioned interface to Python.
- Build synthetic fixtures with known trajectories, noise, missing observations, and irregular sampling.
- Test velocity/acceleration estimation, filtering, error handling, and reproducibility.
- Return explicit limitations where scale or timing is absent.

**Exit gate:** The kernel passes known-ground-truth tests and refuses to label pixel-space output as physical distance without calibration.

## Stage 2 — First end-to-end video reconstruction

**Objective:** Demonstrate the LensLab thesis on one moving-object clip.

- Decode a supported short video and preserve source timestamps.
- Integrate replaceable detection/tracking providers.
- Allow user correction or selection to recover from perception failures.
- Construct a timestamped entity track and trajectory.
- Estimate motion and a candidate bounce event where the evidence supports it.
- Return a structured result through the backend API for the separate frontend team.
- Include evidence references, method/version, calibration, warnings, and uncertainty status.

**Exit gate:** The documented demo runs reproducibly from input to evidence-backed result, including at least one meaningful failure/ambiguity case.

## Stage 3 — Validation and scientific credibility

**Objective:** Establish that LensLab's numbers and uncertainty mean something.

- Build a small, well-documented evaluation set with reference measurements.
- Measure position and motion errors against ground truth.
- Test camera motion, occlusion, blur, dropped frames, variable timing, and calibration error.
- Evaluate uncertainty calibration, not just average point accuracy.
- Track regressions across perception and measurement versions.
- Distinguish estimate quality from identifiability limits.

**Exit gate:** Publish an internal evaluation report with known operating conditions, failure rates, error metrics, and clear unsupported claims.

## Stage 4 — World-state engine

**Objective:** Move from isolated tracks to an evolving model of entities and events.

- Represent entities, properties, relationships, events, and temporal intervals with stable identifiers.
- Link inferred events to supporting observations and affected entities.
- Preserve competing hypotheses and revisions.
- Add schema versioning and migration rules.
- Support queries such as which observations support a measurement or what changed across an event.

**Exit gate:** A result can be inspected as a coherent timeline/world state, not just a set of unrelated detections.

## Stage 5 — Additional observation channels

**Objective:** Associate complementary evidence about the same phenomenon.

- Add one new modality based on a concrete use case, such as synchronized sensor time series or audio.
- Normalize timestamps, clocks, units, and source provenance without flattening modality-specific meaning.
- Associate observations across channels and expose conflicts or alignment uncertainty.
- Demonstrate a case where combining channels improves a validated inference over video alone.

**Exit gate:** Cross-modal improvement is measured against a reference and does not conceal disagreements between sources.

## Stage 6 — Domain modules and model comparison

**Objective:** Reuse the representation while adding explicitly domain-specific mathematics.

- Extend mechanics beyond a single trajectory to carefully selected events and parameter estimates.
- Add another domain only with a defined user/research need, appropriate ground truth, and expertise.
- Fit and compare candidate models; report residuals, assumptions, and where predictions fail.
- Keep domain modules separate from the shared evidence and world-state infrastructure.

**Exit gate:** A new domain uses the common system boundaries without pretending its science is identical to mechanics.

## Stage 7 — Active observation and research workflows

**Objective:** Help users decide what evidence to collect next.

- Estimate which missing measurements drive uncertainty.
- Recommend additional views, calibration, sensor channels, or controlled experiments when justified.
- Compare candidate observations by expected information gain, with transparent assumptions.
- Support model discrepancy investigation and experiment planning.
- Validate recommendations prospectively; do not confuse suggested experiments with established scientific conclusions.

**Exit gate:** Recommendations demonstrably reduce uncertainty or distinguish hypotheses in controlled evaluations.

## Cross-stage quality gates

Every stage should preserve these properties:

- Evidence and interpretation remain distinct.
- Measurements carry units, coordinate frames, assumptions, provenance, and uncertainty status.
- Unknown or unidentifiable quantities are explicit.
- Perception providers can be replaced.
- Results are reproducible and versioned.
- Validation data and known limitations accompany capability claims.
- User-facing confidence never exceeds what evaluation supports.

## Current priority

Start at Stage 0, then proceed to the measurement kernel and the first end-to-end video reconstruction. The broad vision remains the destination; no stage should claim that LensLab has already become a universal observation engine or computational interface to reality.

## Implementation status

**All roadmap stages 0–7 are implemented and validated** at the scope documented below; [ROADMAP_COMPLETION.md](docs/ROADMAP_COMPLETION.md) maps every stage requirement to code, tests, and committed reports.

- **Stage 3 — Validation and scientific credibility:** complete. Synthetic scenarios, codec-aware rendered ground-truth benchmark, user-reference manifests, real-footage smoke benchmark, perturbation validation corpus (blur, sinusoidal camera motion, occlusion, noise, dropped frames, irregular timing), internet-sourced multi-domain real-data validation (`lenslab-validate-real`, 33/33 checks across 9 domains), first-order error-budget propagation for calibration/timing/correlated tracking uncertainty with Monte Carlo coverage validation, runtime version metadata in reports, and report-to-report regression comparison (`lenslab-regression-check`). Broad independent annotated real-footage ground truth remains an honest limitation (the reference-manifest tooling is ready for it).
- **Stage 4 — World-state engine:** complete. SQLite store schema v2 with idempotent migrations, immutable revisions, observation/calibration/entity/recompute corrections, competing-hypothesis add/update/remove corrections, evidence query/evidence lookup, typed world property graph (`GET /v1/worlds/{id}/graph`), cross-world entity-resolution catalog with aliases (`/v1/entities`, `/v1/worlds/{id}/entities/resolve`), and namespaced per-object entities/events/observations (`object-<index>:...`) in multi-object pipeline outputs.
- **Stage 5 — Additional observation channels:** complete. Uncompressed PCM WAV ingestion and normalized RMS envelope, generic numeric sensor series, nearest/linear-interpolated alignment with clock-offset correction and alignment-uncertainty diagnostics, cross-modal onset detection and event fusion/conflict diagnostics (`POST /v1/channels/fuse`), optional clock-offset grid search, and a prospective cross-modal experiment (`lenslab-validate-fusion`) showing fused event-time error reduction vs video alone while conflicts are explicitly exposed.
- **Stage 6 — Domain modules and model comparison:** complete. Eight domains behind the shared domain contract: chemistry (spectra/calibration), biology (growth/NLS Michaelis-Menten), physics (decay/periodogram oscillation + mechanics), astronomy (periodicity), materials (stress-strain), **earth/environment** (seasonal trend + harmonic), **neuroscience** (threshold-crossing spike detection and firing statistics), and mechanics (video pipeline). Candidate model comparison (`POST /v1/models/compare`) fits linear, quadratic, exponential, power-law, and sinusoid models with residual diagnostics, assumptions, AIC/AICc/BIC, and weights.
- **Stage 7 — Active observation and research workflows:** complete. Heuristic active-observation advice, uncertainty-driver ranking (which error component dominates a budget), Fisher-information greedy experiment planning (D-, A-, and c-optimal sampling via Sherman-Morrison updates), model-discriminating observation planning, API endpoints `/v1/experiments/plan` and `/v1/experiments/validate`, and committed prospective validation (`lenslab-validate-experiments`, planned sampling beats random sampling in controlled linear/quadratic simulations).

**Implemented now**

- **Measurement kernel** (`crates/lenslab-kernel`, Rust, no external crates): source-linked coordinate observations; interval velocity; global least-squares constant-velocity and quadratic fits; Student-t confidence intervals from OLS coefficient standard errors; motion classification (constant velocity / constant acceleration / ballistic parabola); piecewise-polynomial bounce event detection with `confirmed` / `provisional` / `indeterminate` status and velocity-change measurement; trajectory reflection that unfolds a bounce into one ballistic track; planar known-scale calibration reporting m/s; residual and validation-integrity checks (unique IDs, finite values, evidence/reference resolution, event-window overlap, uncertainty consistency).
- **World model and result contract**: `WorldModel` (entities, relationships, event hypotheses, calibrations, measurements, observations); versioned **v3** `ResultEnvelope` with dependency-free JSON encoder and depth-bounded decoder (`from_json`, re-validating); v1/v2/v3 JSON Schemas (Draft 2020-12) and examples. A `contacts` relationship between the tracked object and a hypothesized contact surface is emitted when a bounce candidate is localized.
- **World-state store and revisions** (`lenslab_api/world_store.py`, `corrections.py`): SQLite-backed immutable revision history with schema v2 migrations; automatic persistence of analyses; observation/calibration/entity/recompute corrections that preserve prior revisions; competing-hypothesis add/update/remove corrections; filtered evidence-graph queries; evidence lookup; world-view and typed property-graph projections; cross-world entity identity catalog with aliases and world-to-catalog links. Deleting a world removes its revisions.
- **Active-observation advice** (`lenslab_analysis`): identifies scale, calibration, timing, support, event-status, monocular-depth, and independent-channel gaps; ranks next-observation recommendations with transparent expected-information-gain heuristics and missing-evidence descriptions; exposed via `/v1/advice`, `/v1/worlds/{id}/advice`, and pipeline results.
- **Additional observation channel** (`lenslab_video/audio.py`, `lenslab_video/channels.py`, `lenslab_analysis/fusion.py`, `/v1/audio`, `/v1/channels/fuse`): uncompressed PCM WAV upload/probe/RMS envelope extraction; generic sensor-series alignment with nearest or linear interpolation, clock-offset correction, alignment-uncertainty/skew diagnostics, and descriptive motion correlation; onset detection, cross-modal event corroboration/conflict diagnostics, and optional clock-offset search. Camera-motion compensation (translation-only phase correlation) is available for MOG2 motion providers.
- **Scientific domain modules** (`lenslab_domains`): clean-room chemistry (spectrum peaks, Beer-Lambert calibration), biology (growth curves, NLS Michaelis-Menten kinetics), physics (exponential decay, periodogram oscillation/damping), astronomy (periodicity with bootstrap intervals), materials (stress-strain modulus), earth/environment (linear trend + fixed-period seasonal harmonic), and neuroscience (robust threshold spike detection and firing statistics) modules behind a shared evidence-linked domain contract, `/v1/domains` API, and `lenslab-domains` CLI. Candidate model comparison (`lenslab_analysis/model_selection.py`, `/v1/models/compare`) covers linear, quadratic, exponential, power-law, and sinusoid models with AIC/AICc/BIC weights and residual diagnostics.
- **Uncertainty propagation, versions, and regression tracking** (`lenslab_analysis/uncertainty.py`, `lenslab_eval/versions.py`, `lenslab_eval/regression.py`): first-order error budgets combining residual statistical intervals with calibration, timing, and AR(1)-correlated tracking components; runtime version metadata in evaluation reports; report-to-report regression comparison CLI (`lenslab-regression-check`); committed validation-corpus, cross-modal, and experiment-planning reports.
- **Experiment planning** (`lenslab_analysis/experiment.py`, `/v1/experiments/plan`, `/v1/experiments/validate`): uncertainty-driver ranking, Fisher-information D-/A-/c-optimal sampling via Sherman-Morrison updates, model-discrimination planning, and prospective planned-vs-random validation.
- **Ground-truth validation** (`lenslab_eval/reference.py`, `lenslab_eval/corpus.py`): codec-aware rendered bouncing-ball end-to-end benchmark with blur/camera-motion/occlusion perturbations plus a reference-manifest evaluator that compares tracked observations, derived metrics, and event times against user-supplied annotations.
- **CLIs**: `lenslab-kernel` (CSV track → validated v3 JSON; linear, quadratic, calibrated, bounce, plus `--confidence-level` and `--acceleration-significance`), `lenslab-validate` (bias/RMSE/MAE/interval-coverage against reference series), `lenslab-inspect` (summary and `--measurement`/`--event`/`--evidence` queries).
- **Video adapter** (`lenslab_video`): template-matching tracker with bounded reacquisition; sparse Lucas-Kanade optical-flow tracker; OpenCV MIL tracker plus capability-gated KCF/CSRT; bright-blob provider for high-contrast targets in a fractional search region; promptless MOG2 motion-blob provider for static cameras; multi-object tracking by detection (per-frame blob detection, per-track constant-velocity Kalman prediction, Hungarian optimal identity assignment with distance gating and colour-histogram appearance cue, `max_objects` / `max_missing` / `min_points`); optional SAM 2 mask propagation; missing-frame policies (`omit` / `interpolate` / `fail`); timing diagnostics (interval median/mean, jitter CV, uniformity, duplicate/non-monotonic counts, `time_basis` fallback); `lenslab-track` CLI with metadata sidecar.
- **Backend API** (`lenslab_api`, FastAPI): synchronous `/v1/analyses`, asynchronous `/v1/analysis-jobs` and `/v1/pipeline-jobs` with file-backed job records and progress, `/v1/videos` upload/probe/list/download/delete, CSV / inline-observation / video inputs, calibration and confidence controls, consistent error envelope, optional `X-API-Key`/Bearer auth, CORS, request IDs, security headers, path-confined local inputs, `/livez`/`/readyz`/`/metrics`, downloadable pipeline artifacts, `/v1/pipeline`, world-state views (`/v1/world-view`, job world view), evidence lookup, optional sensor-channel temporal alignment with skew diagnostics.
- **Evaluation harness** (`lenslab_eval`): nine synthetic scenarios (noise-free/noisy linear, irregular sampling, dropped frames, ballistic parabola, noise-free/noisy bounce, noisy+missing bounce), error metrics, interval-coverage reporting, calibration-error analysis, seeded replicate trials; plus a real-footage smoke benchmark (`lenslab-bench`, `python -m lenslab_eval --real-footage`) that runs a real clip through tracking and the kernel with operational checks and optional apex-to-apex arc segmentation.
- **Pipeline** (`lenslab_pipeline`, `lenslab-pipeline` / `POST /v1/pipeline` / `POST /v1/pipeline-jobs`): one command from video to a finished result — provider auto-selection with a motion-span gate (including explicit MIL/KCF/CSRT with a first-frame box), whole-track and per-arc measurement, derived physical estimates (gravity from bounce-free half-arc curvature, coefficient of restitution, bounce interval, peak speed), a JSON result, a human-readable report, a track CSV, and an annotated overlay video; `--max-objects N` / `max_objects` tracks up to N objects and runs the kernel once per associated track (the kernel contract is single-track), reporting per-object envelopes, arcs, and estimates plus an aggregate; API responses include downloadable artifact URLs.

**Explicitly not yet claimed**

- **Explicitly not yet claimed**
  - General camera calibration, 3D reconstruction, depth recovery, or force/mass/restitution recovery.
  - Broad independent annotated real-footage ground-truth accuracy; real-footage validation is tooling-ready but the committed corpus uses synthetic/rendered ground truth, internet scientific datasets, and operational smoke checks.
  - Automatic perception-provider selection for arbitrary natural scenes or universal video understanding; additional modalities are narrow (WAV audio envelopes and generic numeric sensor series) rather than full modality-specific pipelines.
  - Calibrated Bayesian posterior probabilities or universal ontology; uncertainty budgets are first-order approximations and advice/experiment recommendations are planning heuristics under explicit assumptions.

**Next:** post-roadmap research: multi-view/3D geometry, broader annotated real-footage corpora, richer modality adapters (IMU/force/acoustic features), object-stored multi-tenant deployment, and deeper domain models (e.g. weighted fits, multi-exponential/kinetic models) while preserving the same evidence and uncertainty discipline.
