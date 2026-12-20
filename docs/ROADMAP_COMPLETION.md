# Roadmap Completion Map (Stages 3–7)

This document maps every Stage 3–7 requirement in [`ROADMAP.md`](../ROADMAP.md)
to implementation, tests, and committed report artifacts. All stages are
implemented at the backend/scientific-infrastructure scope; remaining limits
are stated explicitly rather than hidden.

## Verification snapshot

| Check | Result |
| --- | --- |
| Python test suite (`pytest -q`, `unittest discover`) | **178 passing** |
| Rust kernel tests | **53 passing** |
| Validation corpus (`lenslab-validate-corpus`) | **8/8 checks across 13 cases** |
| Real-data validation (`lenslab-validate-real`) | **33/33 checks across 9 domains** |
| Frontier real-video validation (`lenslab-validate-frontier`) | **5/5 checks** (real plant timelapse, chemical reaction, pendulum, latex microspheres, TESS light curve) |
| Reference console (`frontend`, `npm run typecheck` / `npm run build`) | **clean production build** |
| Cross-modal fusion experiment (`lenslab-validate-fusion`) | **3/3 checks** (video-only 0.0250 s → fused 0.0000 s mean abs error; 2 conflicts exposed) |
| Experiment-planning validation (`lenslab-validate-experiments`) | **6/6 checks** (planned designs beat random sampling) |
| Rendered ground-truth benchmark | **12/12 checks** |
| Real clip smoke benchmark | **9/9 checks** (`05_default_juggle.mp4`, 11 confirmed arc bounces) |

Committed reports:

- [`docs/validation_corpus_report.json`](validation_corpus_report.json)
- [`docs/cross_modal_fusion_report.json`](cross_modal_fusion_report.json)
- [`docs/experiment_planning_report.json`](experiment_planning_report.json)
- [`docs/real_data_validation_report.json`](real_data_validation_report.json)

---

## Stage 3 — Validation and scientific credibility

| Requirement | Implementation | Validation / evidence |
| --- | --- | --- |
| Small, documented evaluation set with reference measurements | `lenslab_eval/scenarios.py` (9 kinematic scenarios); `lenslab_eval/reference.py` (`render_bouncing_ball_clip`, rendered benchmark, reference manifest); `lenslab_eval/corpus.py` (synthetic + rendered perturbation corpus) | `tests/test_eval.py`, `tests/test_world_advice_audio.py`, `tests/test_roadmap_completion.py` (`Stage3UnitTests`); `docs/EVALUATION.md`; `docs/validation_corpus_report.json` |
| Measure position and motion errors against ground truth | `compare_track_to_truth` (RMSE/MAE/p95/max/bias/coverage); `vector_error_summary`; corpus gravity and derived metric errors | Rendered benchmark checks; corpus `rendered_*` track comparisons; rendered smoke 12/12 |
| Test camera motion, occlusion, blur, dropped frames, variable timing, calibration error | Rendered perturbations: `blur_sigma`, sinusoidal `camera_motion_amplitude_px` (scene + truth), `occlusion_frames`; synthetic dropped frames/irregular sampling/calibration analysis; calibration-error Monte Carlo | `corpus.py` runs `rendered_blur`, `rendered_camera_motion`, `rendered_occlusion`, `linear_missing_frames`, `linear_irregular_sampling`; 8/8 corpus checks pass |
| Evaluate uncertainty calibration, not just point accuracy | `lenslab_analysis/uncertainty.py` first-order error budget: residual statistical + calibration scale + timing + AR(1) correlated tracking in quadrature; `uncertainty_budget_validation` Monte Carlo with injected 3% calibration scale error | Combined budget coverage 0.9375 vs statistical-only 0.5125 in committed corpus report; `tests/test_real_data_regressions.py` Monte Carlo interval coverage for 4 scalar domains; error-budget API tests |
| Track regressions across perception and measurement versions | `lenslab_eval/versions.py` (`runtime_versions` captured in synthetic, reference-manifest, rendered, real-footage, real-data, corpus, cross-modal, and experiment reports); `lenslab_eval/regression.py` (`compare_reports`, `compare_report_files`, `lenslab-regression-check` CLI) | `Stage3UnitTests.test_versions_and_regression_comparison` (regressions, improvements, ignored elapsed time, baseline pass) |
| Distinguish estimate quality from identifiability limits | Every measurement carries `value`/`uncertainty`/`uncertainty_status`/`status`/`limitations`; indeterminate values are `null`; domain/advice/report warnings; explicit limitations arrays | Kernel/domain contract validators; `docs/MEASUREMENT_AND_EVIDENCE.md`; tests covering indeterminate decay/oscillation and rejected small samples |
| Exit gate: internal evaluation report with operating conditions, failure rates, metrics, unsupported claims | `lenslab_eval/report.py`, `reference.py`, `real_data.py`, `corpus.py`, `cross_modal.py`, `experiment_report.py`; routes `POST /v1/uncertainties/propagate` and `GET /v1/worlds/{id}/uncertainty-budget` | Committed reports + docs (`EVALUATION.md`, `REAL_DATA_VALIDATION.md`, `ROADMAP_COMPLETION.md`) |

Honest limit: the committed corpus uses synthetic/rendered governed scenes,
internet scientific datasets, and operational real-footage smoke checks; a
broad independent annotated real-footage corpus is not claimed. The reference
manifest tooling is ready when such annotations exist.

---

## Stage 4 — World-state engine

| Requirement | Implementation | Validation / evidence |
| --- | --- | --- |
| Represent entities, properties, relationships, events, temporal intervals with stable identifiers | v3 envelope `WorldModel`; multi-object pipeline namespaces all IDs/references with `object-<index>:` prefix (`_namespace_envelope_ids`); entity-resolution catalog with canonical IDs/aliases (`WorldStore.upsert_entity`, `resolve_entity`, `update_entity`) | `tests/test_multi.py` verifies unique namespaced entities and closed evidence references; `Stage4StoreUnitTests`; API entity endpoints tests |
| Link inferred events to supporting observations and affected entities | Kernel emits `evidence_observation_ids` and `participant_entity_ids`; `build_world_graph` projects observation→claim `supports` edges and event→entity `participant_entity` edges | `tests/test_roadmap_completion.py::test_stage4_entities_hypotheses_graph_and_revisions`; graph endpoint tests |
| Preserve competing hypotheses and revisions | Corrections `add_hypothesis`, `update_hypothesis`, `remove_hypothesis`; additive corrections never mutate prior revisions; world view groups candidates by event type; graph keeps all event-hypothesis nodes | Hypothesis revision test (revisions 0–3, original snapshot preserved); `build_world_view` hypothesis groups; world-store revision tests |
| Schema versioning and migration rules | Envelope v1/v2/v3 schemas unchanged; SQLite store schema version 2 via idempotent `_migrate()` and `store_meta`; documented in [`WORLD_STATE.md`](WORLD_STATE.md); `GET /v1/worlds` reports `store_schema_version` | Store unit test asserts schema version 2; existing world/corrections tests remain passing |
| Queries (supporting observations, what changed across an event, etc.) | `query_world` filters; `evidence_lookup`; `GET /v1/worlds/{id}/graph?revision=`; revisions endpoint exposes `changes`; entity links endpoint | Existing API tests + graph/revision tests |
| Exit gate: coherent timeline/world state, not unrelated detections | `build_world_view` segments timeline around event windows, groups hypotheses, emits evidence links and graph; `GET /v1/worlds/{id}/entities` shows resolved identities | `tests/test_api.py::WorldViewPartitionTests`, roadmap API tests |

Implementation: `lenslab_api/world_store.py`, `corrections.py`, `world.py`,
`app.py`, `lenslab_pipeline/pipeline.py`.

---

## Stage 5 — Additional observation channels

| Requirement | Implementation | Validation / evidence |
| --- | --- | --- |
| Add one new modality based on a concrete use case | WAV audio channel (`lenslab_video/audio.py`, `/v1/audio`, `/v1/channels/fuse`) plus generic numeric sensor series; synchronized impact audio vs video bounce is the concrete case | Audio upload/envelope/alignment/fusion tests; real WAV validation in `real_data.py` |
| Normalize timestamps, clocks, units, provenance without flattening modality meaning | `align_channels(..., interpolation="nearest"|"linear", clock_offset_s=...)`; alignment uncertainty and source sampling interval reported; fusion preserves channel source metadata (`audio_wav` sample rate/window/unit or inline unit) and per-source limitations | `Stage5` alignment tests; API fusion/align tests; `docs/CROSS_MODAL.md` |
| Associate observations across channels; expose conflicts or alignment uncertainty | `lenslab_analysis/fusion.py`: relative-threshold onset detection, event-window association, corroboration/ambiguity/unmatched statuses, competing-hypothesis conflict detection, alignment uncertainty, optional clock-offset grid search | `test_stage5_channel_alignment_fusion_and_audio_fusion` (corroboration, conflicts ≥2, clock offset recovery, audio fusion) |
| Demonstrate combining channels improves a validated inference over video alone | `lenslab_eval/cross_modal.py`: synthetic bounce truth + channel pulse experiment; video-only bounce-window midpoint error vs fused onset time; conflict scenario offsets pulse +0.35 s | `docs/cross_modal_fusion_report.json`: 3/3 checks; mean abs error 0.0250 s → 0.0000 s; conflict scenario exposes 2 conflicts |
| Exit gate: improvement measured against reference and disagreements not concealed | Report records per-trial truth/errors, association status, conflict counts; fusion report separates `event_without_channel_support`, `channel_onset_without_event_support`, `ambiguous_event_onsets`, `competing_hypotheses_conflict` | Cross-modal experiment test; fusion unit/API tests; docs

Implementation: `lenslab_video/channels.py`, `lenslab_analysis/fusion.py`,
`lenslab_api/channel_alignment.py`, `app.py`, `lenslab_eval/cross_modal.py`.

---

## Stage 6 — Domain modules and model comparison

| Requirement | Implementation | Validation / evidence |
| --- | --- | --- |
| Extend mechanics beyond a single trajectory | Pipeline arcs, bounce/restitution/gravity estimates, multi-object tracking with per-object envelopes, calibrated estimates | `tests/test_pipeline.py`, `tests/test_multi.py`, `tests/test_video_tracking.py`; rendered benchmark |
| Add another domain with defined need, ground truth, expertise | `earth` (`seasonal_trend`: linear trend + fixed-period harmonic) for environmental time series; `neuroscience` (`spike_rate`: robust threshold crossings, firing/ISI statistics) for voltage/calcium traces; registered in `lenslab_domains/registry.py` | `Stage6UnitTests` and API tests recover exact synthetic trend/seasonality/phase and 6/6 spikes; `docs/DOMAINS.md` |
| Fit and compare candidate models; report residuals, assumptions, where predictions fail | `lenslab_analysis/model_selection.py` fits linear, quadratic, exponential, power-law, sinusoid; reports SSE/RMSE/MAE/R², residual series/summary, worst residual, lag-1 autocorrelation, assumption violations, skipped-model reasons, AIC/AICc/BIC with weights/rankings; `POST /v1/models/compare` | `Stage6UnitTests.test_model_selection_ranking_skips_and_discrimination`; API model-comparison tests (quadratic rank, weights sum to 1, path confinement, invalid input 422) |
| Keep domain modules separate from shared evidence/world-state infrastructure | Domain modules only depend on `lenslab_domains/base.py` contract and `statistics.py`; shared world/evidence/API infrastructure is untouched | Registry/contract tests; `DomainApiTests` |
| Exit gate: new domain uses common boundaries without pretending science is identical | Both new domains emit validated `domain_analysis` v1 results with domain-specific assumptions/limitations/units and do not reuse mechanics claims | `validate_domain_result`; `docs/DOMAINS.md` |

Domains total: **8** (chemistry, biology, physics, astronomy, materials,
earth, neuroscience, mechanics).

---

## Stage 7 — Active observation and research workflows

| Requirement | Implementation | Validation / evidence |
| --- | --- | --- |
| Estimate which missing measurements drive uncertainty | `rank_uncertainty_drivers` decomposes error-budget variance contributions (statistical, calibration, timing, correlated tracking), ranks shares, identifies affected measurements and dominant driver; exposed via `POST /v1/experiments/plan` with an envelope/`analysis_id` | `Stage7UnitTests.test_prospective_validation_passes_and_driver_ranking`; API driver endpoint test asserts calibration dominant when injected |
| Recommend additional views, calibration, sensor channels, or controlled experiments when justified | Existing `build_advice` gap analysis (calibration refinement, second view/reference geometry, synchronized sensor/audio channel, timing stabilization, denser event sampling); driver ranking attaches concrete suggested actions | `AdviceModuleTests`, world advice API tests, driver API test |
| Compare candidate observations by expected information gain with transparent assumptions | `plan_experiment` computes Fisher information for linear/quadratic models and greedily selects D-, A-, or c-optimal sampling times using Sherman-Morrison updates; returns variance metrics, reductions, assumptions, limitations | `Stage7UnitTests.test_greedy_planning_matches_brute_force_single_step` (compares to brute-force single-point optimum); API planning test |
| Support model discrepancy investigation and experiment planning | `plan_model_discriminating_observation` ranks candidate x by standardized prediction separation between two fitted candidate models; `POST /v1/experiments/plan` `mode: model_discrimination`; `POST /v1/experiments/validate` runs prospective validation | `Stage6UnitTests` discrimination check; API discrimination endpoint test |
| Validate recommendations prospectively; do not confuse suggestions with conclusions | `run_prospective_validation` compares planned vs random additional sampling in controlled simulations (empirical slope MSE + Rao-Blackwellized expected parameter variance), emits checks/limitations; `lenslab-validate-experiments` writes committed report | `docs/experiment_planning_report.json`: 6/6 checks pass for linear and quadratic; tests assert realistic improvement |
| Exit gate: recommendations demonstrably reduce uncertainty or distinguish hypotheses in controlled evaluations | Committed experiment-planning validation shows planned designs reduce expected parameter variance and slope MSE versus random sampling; model-discrimination planner selects highest-separation candidates | `lenslab_eval/experiment_report.py`, `tests/test_roadmap_completion.py` |

---

## Cross-stage quality gates

- **Evidence vs interpretation:** every measurement/event cites observations; fusion/correction/planning reports preserve source evidence and never overwrite history.
- **Units/frames/assumptions/provenance/uncertainty:** preserved across kernel, domains, model comparison, error budgets, and fusion.
- **Unknown/unidentifiable explicit:** `indeterminate` with `value: null`; skipped models state reasons; unsupported channel/event associations surfaced.
- **Replaceable perception providers:** unchanged; new fusion consumes tracks/envelopes rather than specific providers.
- **Reproducible/versioned:** report `versions`, immutable world revisions, deterministic seeds, committed report artifacts.
- **Validation and limits accompany claims:** every report and new module carries explicit limitations; the reference console in `frontend/` is an inspection/integration aid, not a publication-quality visualization tool.
