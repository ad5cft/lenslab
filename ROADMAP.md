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

Stages 0-1 are complete. Stage 2 (first end-to-end video reconstruction) is complete. Stage 3 has synthetic, rendered-ground-truth, reference-manifest, and internet-sourced multi-domain real-data validation tooling (`lenslab-validate-real`, 26/26 checks across 7 domains), while still awaiting a broad independent annotated real-footage corpus and full calibration/tracking error propagation. Stage 4 now has a persistent SQLite world-state store with immutable revisions, corrections, and filtered evidence-graph queries. Stage 5 has a second modality (WAV audio RMS envelope alignment/correlation) plus generic numeric channel alignment. Stage 6 has separated domain modules for chemistry (spectroscopy/calibration), biology (growth/enzyme kinetics), physics (decay/oscillation + mechanics), astronomy (periodicity), and materials (stress-strain), all behind the shared domain result contract. Stage 7 has heuristic active-observation advice. Universal cross-domain world modeling, model-comparison engines, deeper nonlinear scientific fitting, and active experimental control remain open research goals.

**Implemented now**

- **Measurement kernel** (`crates/lenslab-kernel`, Rust, no external crates): source-linked coordinate observations; interval velocity; global least-squares constant-velocity and quadratic fits; Student-t confidence intervals from OLS coefficient standard errors; motion classification (constant velocity / constant acceleration / ballistic parabola); piecewise-polynomial bounce event detection with `confirmed` / `provisional` / `indeterminate` status and velocity-change measurement; trajectory reflection that unfolds a bounce into one ballistic track; planar known-scale calibration reporting m/s; residual and validation-integrity checks (unique IDs, finite values, evidence/reference resolution, event-window overlap, uncertainty consistency).
- **World model and result contract**: `WorldModel` (entities, relationships, event hypotheses, calibrations, measurements, observations); versioned **v3** `ResultEnvelope` with dependency-free JSON encoder and depth-bounded decoder (`from_json`, re-validating); v1/v2/v3 JSON Schemas (Draft 2020-12) and examples. A `contacts` relationship between the tracked object and a hypothesized contact surface is emitted when a bounce candidate is localized.
- **World-state store and revisions** (`lenslab_api/world_store.py`, `corrections.py`): SQLite-backed immutable revision history; automatic persistence of analyses; observation/calibration/entity/recompute corrections that preserve prior revisions; filtered evidence-graph queries; evidence lookup and world-view projections. Deleting a world removes its revisions.
- **Active-observation advice** (`lenslab_analysis`): identifies scale, calibration, timing, support, event-status, monocular-depth, and independent-channel gaps; ranks next-observation recommendations with transparent expected-information-gain heuristics and missing-evidence descriptions; exposed via `/v1/advice`, `/v1/worlds/{id}/advice`, and pipeline results.
- **Additional observation channel** (`lenslab_video/audio.py`, `/v1/audio`): uncompressed PCM WAV upload/probe/RMS envelope extraction, audio-channel alignment to track timestamps with skew diagnostics, and descriptive speed/vertical-velocity correlation. Camera-motion compensation (translation-only phase correlation) is available for MOG2 motion providers.
- **Scientific domain modules** (`lenslab_domains`): clean-room chemistry (spectrum peaks, Beer-Lambert calibration), biology (growth curves, Michaelis-Menten kinetics), physics (exponential decay, oscillation/damping), astronomy (periodicity with bootstrap intervals), and materials (stress-strain modulus) modules behind a shared evidence-linked domain contract, `/v1/domains` API, and `lenslab-domains` CLI.
- **Ground-truth validation** (`lenslab_eval/reference.py`): codec-aware rendered bouncing-ball end-to-end benchmark plus a reference-manifest evaluator that compares tracked observations, derived metrics, and event times against user-supplied annotations.
- **CLIs**: `lenslab-kernel` (CSV track → validated v3 JSON; linear, quadratic, calibrated, bounce, plus `--confidence-level` and `--acceleration-significance`), `lenslab-validate` (bias/RMSE/MAE/interval-coverage against reference series), `lenslab-inspect` (summary and `--measurement`/`--event`/`--evidence` queries).
- **Video adapter** (`lenslab_video`): template-matching tracker with bounded reacquisition; sparse Lucas-Kanade optical-flow tracker; OpenCV MIL tracker plus capability-gated KCF/CSRT; bright-blob provider for high-contrast targets in a fractional search region; promptless MOG2 motion-blob provider for static cameras; multi-object tracking by detection (per-frame blob detection, per-track constant-velocity Kalman prediction, Hungarian optimal identity assignment with distance gating and colour-histogram appearance cue, `max_objects` / `max_missing` / `min_points`); optional SAM 2 mask propagation; missing-frame policies (`omit` / `interpolate` / `fail`); timing diagnostics (interval median/mean, jitter CV, uniformity, duplicate/non-monotonic counts, `time_basis` fallback); `lenslab-track` CLI with metadata sidecar.
- **Backend API** (`lenslab_api`, FastAPI): synchronous `/v1/analyses`, asynchronous `/v1/analysis-jobs` and `/v1/pipeline-jobs` with file-backed job records and progress, `/v1/videos` upload/probe/list/download/delete, CSV / inline-observation / video inputs, calibration and confidence controls, consistent error envelope, optional `X-API-Key`/Bearer auth, CORS, request IDs, security headers, path-confined local inputs, `/livez`/`/readyz`/`/metrics`, downloadable pipeline artifacts, `/v1/pipeline`, world-state views (`/v1/world-view`, job world view), evidence lookup, optional sensor-channel temporal alignment with skew diagnostics.
- **Evaluation harness** (`lenslab_eval`): nine synthetic scenarios (noise-free/noisy linear, irregular sampling, dropped frames, ballistic parabola, noise-free/noisy bounce, noisy+missing bounce), error metrics, interval-coverage reporting, calibration-error analysis, seeded replicate trials; plus a real-footage smoke benchmark (`lenslab-bench`, `python -m lenslab_eval --real-footage`) that runs a real clip through tracking and the kernel with operational checks and optional apex-to-apex arc segmentation.
- **Pipeline** (`lenslab_pipeline`, `lenslab-pipeline` / `POST /v1/pipeline` / `POST /v1/pipeline-jobs`): one command from video to a finished result — provider auto-selection with a motion-span gate (including explicit MIL/KCF/CSRT with a first-frame box), whole-track and per-arc measurement, derived physical estimates (gravity from bounce-free half-arc curvature, coefficient of restitution, bounce interval, peak speed), a JSON result, a human-readable report, a track CSV, and an annotated overlay video; `--max-objects N` / `max_objects` tracks up to N objects and runs the kernel once per associated track (the kernel contract is single-track), reporting per-object envelopes, arcs, and estimates plus an aggregate; API responses include downloadable artifact URLs.

**Explicitly not yet claimed**

- General camera calibration, 3D reconstruction, depth recovery, or force/mass/restitution recovery.
- Propagation of calibration, timing, or correlated tracking error into intervals (calibration error is analyzed separately as linear bias).
- Real-footage **ground-truth** validation or deployment of SAM 2 inference in CI (SAM 2 is validated only through a fake-model contract test). Real-footage work so far is a no-ground-truth smoke benchmark, not an accuracy claim.
- Universal video understanding or a universal ontology; additional modalities are limited to generic CSV/observation ingestion and temporal channel alignment rather than modality-specific pipelines.

**Next**: real-footage reference validation and perception benchmarking (Stage 3), richer world-state timelines and competing hypotheses (Stage 4), then additional observation channels (Stage 5).
