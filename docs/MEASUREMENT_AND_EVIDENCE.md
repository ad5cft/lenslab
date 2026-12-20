# Measurement, Evidence, and Uncertainty

## Purpose

LensLab's credibility depends on distinguishing what is visible in the data from what is inferred about the world. This document sets minimum expectations for quantitative outputs.

## Observation, estimate, measurement

- **Observation:** a recorded datum tied to an input, location/time, and method. Example: a detector reports an image-space center at pixel `(x, y)` in a particular frame.
- **Estimate:** a quantity inferred from observations and a model. Example: a smoothed image-plane trajectory.
- **Measurement:** an estimate grounded in a defined quantity, coordinate frame, units, calibration, method, and uncertainty. A result may still be imperfect; the term does not mean error-free.

A model's confidence score is not measurement uncertainty and should not be presented as one. LensLab v2 preserves a perception provider's raw score together with its metric name and provider. Such scores are provider-specific diagnostics; for example, a normalized template-correlation score is not a calibrated probability and cannot be compared directly with a detector probability.

## Observability and identifiability

A quantity is observable when the evidence contains information about it; it is identifiable when the available evidence and stated assumptions distinguish it sufficiently from alternatives. Ordinary single-camera video commonly supports image-space location and motion. Absolute scale, depth, and full 3D trajectory generally require additional information, such as calibration, known geometry, multiple views, or explicit assumptions.

When different physical worlds are consistent with the same observations, preserve that ambiguity. State what can be concluded, what remains indeterminate, and what additional evidence might help.

## Calibration and coordinate frames

Every spatial result must specify its frame, such as image pixels, camera coordinates, or a calibrated world frame. Real-world units require a defensible calibration path. Record the calibration source, parameters, and applicable interval. Do not infer meters from pixels without a scale basis.

The first kernel calibration is explicitly a **planar scale calibration**: a known image length maps to a known physical length, and image points are scaled relative to a chosen origin. It assumes the measured motion lies on the calibrated plane and perspective distortion is negligible or already corrected. It does not recover depth, camera pose, arbitrary 3D coordinates, or perspective-correct metric geometry. Results must not be described as general 3D reconstruction.

Video Lab now also attaches an optional advisory `world3d` object from external 3D projects (LingBot-Map, VGGT, DUSt3R/MASt3R/CUT3R, Map2SLAM, COLMAP via a command adapter) or a built-in OpenCV multi-view CPU fallback. Reconstructed coordinates are scale-ambiguous (`scale_calibrated: false`) and never alter 2D measurement units or become physics parameters silently. Degenerate static-camera footage is reported as `static_camera_bearing_only` with a fronto-parallel bearing projection rather than fabricated depth.

Scientific `graphs` are derived, CPU-computed visualizations of existing tracked series and domain models. The vision model may select only a graph profile/recipe IDs from a fixed catalog; it does not compute graph values. Graphs with missing prerequisites (for example kinetic energy without mass) are marked `indeterminate` with notes and are never converted into measurements.

Temporal measurements must use source timestamps when available. Frame index alone is not a reliable clock when frame rate is variable, frames are dropped, or metadata is inaccurate.

## Estimation, not naive differencing

Velocity and especially acceleration are sensitive to position noise. Avoid treating raw finite differences as reliable physical measurements. Use an explicit estimator appropriate to sampling rate and assumptions; record smoothing or model choices. Validate estimator behavior on known synthetic trajectories and representative real clips.

The kernel now includes a quadratic least-squares trajectory model that estimates acceleration from multiple observations rather than directly taking second differences. Its result is still model-dependent: constant acceleration may not apply across collisions or changing forces, and residual RMS is a descriptive fit diagnostic, not a confidence interval. Physical constraints can improve estimates, but can also bias them. A trajectory that looks smooth is not necessarily physically correct.

## Uncertainty

Where feasible, uncertainty should account for observation error, calibration error, timing error, and model/estimation error. Report a suitable interval or covariance with a defined interpretation. Do not manufacture precise uncertainty numbers before validating their calibration against ground truth.

If uncertainty is not yet quantified, mark it as unavailable and explain known limitations; do not substitute detector confidence.

## Parameter provenance

Every derived quantity identifies where its parameters came from, using the shared vocabulary in `lenslab_evidence.py`: `observed`, `user_supplied`, `instrument_calibrated`, `estimated_from_observations`, `inferred_under_model`, `assumed`, or `unidentifiable`. For example, video-tracked velocity is an estimate from observations; mass is user-supplied when entered and otherwise unidentifiable; momentum without mass is reported as indeterminate (`value: null`) rather than computed from a default mass.

## Uncertainty is not one number

Results distinguish six concerns instead of collapsing them into a single confidence value: observation uncertainty, calibration uncertainty, estimation uncertainty (for example OLS residual intervals under stated assumptions), model uncertainty, structural uncertainty (identity swaps, occlusion, omitted physics, finite sampling), and identifiability. Statistical intervals are not total physical measurement uncertainty. Error-budget propagation (`lenslab_analysis.uncertainty`) reports only the components supplied and explicitly lists what is not included. Model-comparison weights are relative fit criteria within the candidate set, not posterior probabilities or proof of mechanism.

## Advisory AI/heuristic estimates

Observation context (`POST /v1/lab/context`) may suggest the content type, analysis mode, object/plant type, material/surface and an order-of-magnitude mass prior. These are workbench suggestions only: each carries `status: "estimate_not_measurement"`, `identifiable: false`, a confidence band, basis, assumptions and limitations. They are never substituted automatically for measured quantities. Optional external vision-provider output is merged with provenance and remains unverified model interpretation; provider failures fall back to local heuristics with a warning.

## Shared evidence contract

The mechanics v3 envelope, v1 `domain_analysis` envelope and `video_lab` result all project into `lenslab.common_evidence.v1` (`lenslab_evidence.py`, `POST /v1/evidence/project`). The projection exposes source/modality, resolvable observation references, measurements with uncertainty semantics and parameter origins, models, events, calibrations, assumptions, limitations, warnings, provenance and identifiability notes. Domain-specific state spaces remain distinct; only the evidence/provenance semantics are unified. Evidence integrity is enforced: missing or unresolved references are rejected (no fabricated fallback to a first observation), unknown parameter-origin labels are rejected rather than silently coerced to `unidentifiable`, and domain source/modality/calibration metadata is preserved.

## Derivation DAGs and scientific claims

`lenslab_derivation.py` records how each result was produced as a versioned DAG (`lenslab.derivation_dag.v1`) with source, observation, measurement, model-fit, event-hypothesis, validation and scientific-claim nodes. Each node stores inputs, operation, algorithm version, parameters/config, outputs, software/runtime version, uncertainty transform and validation context; `invalidate_dependents` propagates changes downstream and marks claims for recomputation.

Claims (`lenslab.scientific_claim.v1`) are compiled from the common evidence record and state: claim type, statement, supporting evidence IDs, measurements/models, derivation node IDs, assumptions, competing alternatives and discriminators, falsifiers, validation checks, uncertainty semantics and an explicit validity scope. A good fit is model consistency under assumptions, not proof of the correct explanation. Indeterminate quantities produce explicitly indeterminate claims (e.g. missing mass blocks momentum/energy claims). `lenslab_knowledge.py` persists records, DAG nodes/edges, claims and claim challenges in SQLite (`knowledge.sqlite3`), exposing the `/v1/knowledge/*` and `/v1/claims/*` API and the `/knowledge` UI page.

## Evidence record

For each derived result, retain or reference:

- input asset and relevant timestamp/frame range;
- supporting observations and their provider/version;
- coordinate frame, units, calibration, and assumptions;
- estimation method and version;
- uncertainty and validation status;
- warnings, exclusions, and known ambiguities.

## Validation

Measure performance against independent reference data where possible. Report errors in units appropriate to the task, and assess uncertainty calibration—not only average accuracy. Include failure cases such as occlusion, camera motion, blur, variable frame rate, and poor calibration.

A result should be rejected, qualified, or labeled indeterminate when quality checks fail. A plausible-looking number is not evidence of validity.
