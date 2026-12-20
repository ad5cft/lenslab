# LensLab: System Architecture

This document describes LensLab's architecture and clearly separates what is implemented and tested from what remains planned or experimental. LensLab is no longer a minimal starting point: it has a working video ingestion/tracking path, a deterministic Rust/Python mechanics kernel, versioned results, a SQLite world store, scientific domain modules, and a FastAPI + Next.js interface.

## Current implementation status

- **Implemented and tested:** video upload and metadata probing; user-selected region tracking (template, colour segmentation, optical flow, bright blob, motion, optional SAM 2); Rust v3 mechanics result envelope and world-model validation; ASGI API with synchronous and asynchronous jobs; Video Lab modes `motion`, `growth`, `color`, `particles`, `photometry`; scientific domain operations for biology, physics, chemistry, astronomy, materials, earth and neuroscience; uncertainty/error-budget and model-comparison utilities; cross-modal/channel alignment and prospective experiment advice; SQLite world-state store with revisions and corrections; real-data and frontier validation scripts.
- **Implemented with explicit limitations:** optional 3D world reconstruction delegates heavy lifting to existing projects (LingBot-Map adapter, generic external command contract for VGGT/DUSt3R/MASt3R/CUT3R/Map2SLAM/COLMAP) with a fast CPU OpenCV sparse multi-view fallback; monocular reconstructions remain scale-ambiguous, and static cameras are explicitly labelled bearing-only (no invented depth). Planar scale calibration remains the only metric calibration path for 2D kinematics. Some domain operations cover a narrow, documented slice (for example astronomy periodicity, not FITS/WCS/source extraction); perception providers are classical CPU heuristics by default with optional external providers.
- **Implemented, deterministic:** scientific graph catalog (`lenslab_graphs`) with Newtonian v–t/a–t/a–s/v–s/phase/energy/residual recipes and domain-specific growth/colour/particle/photometry graphs. The vision model only chooses recipe profiles/IDs; all plotted values are computed on CPU and energy/momentum graphs stay indeterminate without a user-supplied mass. Motion analysis includes segmented Savitzky-Golay-like derivatives, Hampel tracker-spike repair, impact detection and per-arc ballistic quadratic/linear fit overlays + residuals (`lenslab_kinematics`). Growth adds an optional logistic S-curve model alongside exponential log-linear fit. 3D uses a CPU MiDaS ONNX monocular depth prior for a textured mesh surface when `var/models/midas_v21_small.onnx` is present, or OpenCV SfM for moving cameras, with scale always tracked.
- **Experimental/advisory:** observation context classification, AI/heuristic attribute estimates (plant/object/material/mass priors), graph-profile suggestions and 3D reconstruction outputs are advisory only and are never used silently as measurements or physics parameters.
- **Planned:** broader scientific file adapters (FITS, spectra, calibrated instruments), learned perception/tracking providers, calibrated metric 3D, durable distributed job queues, and deeper domain models.

## System flow

```text
Input adapters
    ↓
Immutable observations + metadata
    ↓
Perception proposals
    ↓
World-state representation
    ↓
Measurement and domain inference
    ↓
Validation, uncertainty, provenance
    ↓
Queryable results / API
```

A result may be revised as perception improves or a user corrects an observation. Preserve the original evidence and record the revision rather than silently overwriting history.

## Components

### 1. Observation adapters

The video adapter decodes uploaded video with OpenCV/FFmpeg, preserves source identity, timestamps, metadata and warnings, and emits image-space observations. A CSV tracked-points adapter and audio-envelope adapter also exist. Later adapters may support still images, scientific image formats, spectra, FITS, sensor time series, documents, 3D data, and simulation outputs.

Each adapter should normalize transport and metadata without pretending all modalities are equivalent. Preserve modality-specific information and timestamps.

### 2. Perception providers

Adapters around detection, segmentation, tracking, pose estimation, or other models. The Python video adapter offers a user-selected first-frame prompt with OpenCV template matching, a sparse Lucas-Kanade optical-flow provider, or an optional SAM 2 video-mask propagation backend. Both propose image-space points; the SAM 2 mask centroid and provider-specific raw logit diagnostic remain observations, not physical truth. SAM 2 is isolated behind a provider boundary and is not a mandatory dependency.

Keep model name/version, configuration, runtime details where practical, and output confidence with each proposal. Providers must be replaceable without changing stored evidence or the public result schema.

### 3. World-state representation

Represent entities, properties, relationships, events, and temporal evolution. A useful conceptual state is `G_t = (V_t, E_t, A_t)`: entities, relationships, and attributes at time `t`. In practice, use stable IDs and explicit time intervals so state can evolve without copying a complete graph for every frame.

The representation must distinguish:

- an observation tied to a source and time;
- an entity hypothesis that may associate multiple observations;
- a measured or inferred property;
- a relationship or event with its own evidence and confidence;
- unknown or competing hypotheses.

The SQLite world store (`LENSLAB_DATA_DIR/worlds.sqlite3`) persists result envelopes as immutable revisions and supports observation/calibration/entity corrections, competing hypotheses, entity resolution, and filtered queries (see [API.md](API.md), [WORLD_STATE.md](WORLD_STATE.md)). The `lenslab_domains` package extends the same evidence discipline beyond video to chemistry, biology, physics, astronomy, materials, earth, and neuroscience scalar/series data (see [DOMAINS.md](DOMAINS.md)). The Next.js console in `frontend/` exposes an interactive Video Lab workstation (selection, scrubbing, async job progress, synchronized overlays and charts) plus the API/scientific workbench without coupling the backend to a UI framework.

Avoid designing a universal ontology before validating real use cases. Begin with the entities, tracks, events, and measurements required by the first mechanics workflow; extend through versioned schemas. The Rust kernel now includes a minimal `WorldModel` with entities, relationships, event hypotheses, observations, calibration records, and measurements. Its validator checks IDs, observation validity, evidence/entity references, non-empty support for measurements/relationships/events, event/evidence temporal overlap, intervals, and confidence metadata. This is structural/evidence-link validation only; it does not establish semantic or physical truth, and the structs are not yet a versioned serialized API schema.

### 4. Measurement kernel

A deterministic, independently testable core for coordinate transforms, calibration, timestamp-aware trajectory estimation, unit handling, filtering, and measurement uncertainty. The initial kernel lives in `crates/lenslab-kernel` as a Rust workspace crate. GitHub Actions is the Rust compiler/test environment; CI runs formatting, Clippy, and unit tests. The current implementation supports timestamped coordinates, interval velocity, constant-velocity and quadratic least-squares fits with residual diagnostics and Student-t confidence intervals, motion classification, bounce event detection (velocity-reversal kink analysis), trajectory reflection, and a calibrated planar fit that cites its calibration ID and reports m/s.

Keep the boundary narrow: versioned input/output records, explicit errors, reproducible calculations. A command-line executable or library binding can later connect the kernel to Python video orchestration. The existing planar transform does not perform general camera calibration, and the kernel does not yet propagate uncertainty or filter noisy tracks.

### 5. Domain inference modules

Modules apply domain-specific constraints and models. The first module is classical mechanics for a moving object and a possible bounce. It may fit candidate trajectories, estimate motion, and test whether an event hypothesis is consistent with observations. Do not force unrelated domains into one physics model.

### 5.1 Common evidence and provenance substrate

The v3 mechanics `world_model`, the v1 `domain_analysis` envelope, and the `video_lab` result retain domain-specific mathematical representations, but all project into one shared evidence-and-provenance contract in `lenslab_evidence.py` (`lenslab.common_evidence.v1`). Above that, `lenslab_derivation.py` compiles a versioned derivation DAG and falsifiable scientific claims, and `lenslab_knowledge.py` persists evidence, DAG nodes/edges and claims in `knowledge.sqlite3` with claim challenges and downstream invalidation (`/v1/knowledge/*`, `/v1/claims/*`, `/knowledge` UI). The projection normalises observations/evidence references, measurements with value/unit/status/method/evidence, uncertainty semantics (statistical vs calibration/model/structural/identifiability), parameter origins (`observed`, `user_supplied`, `instrument_calibrated`, `estimated_from_observations`, `inferred_under_model`, `assumed`, `unidentifiable`), models, events, calibrations, assumptions, limitations, warnings and provenance. Python-produced domain and Video Lab results embed `common_evidence`; any supported result can be projected on demand via `lenslab_evidence.project_common_evidence` or `POST /v1/evidence/project`. This unifies evidence semantics without forcing every domain into a Euclidean 3D scene graph.

### 6. Verification and provenance

Every result should link to its supporting observations, method, assumptions, calibration, units, uncertainty, and validation checks. Record contradictions and failures as first-class outcomes. Keep result status clear, for example: observed, estimated, calibrated estimate, validated, or indeterminate.

### 7. API boundary

The frontend is a client of the HTTP API; the reference console lives in
`frontend/` (Next.js). Backend responsibilities include accepting analysis
requests, reporting job state, and returning stable structured results and
evidence references. The current **v3** result envelope and JSON Schema are documented in [RESULT_CONTRACT.md](RESULT_CONTRACT.md); the Rust kernel validates the envelope/model and provides both encode (`to_json`) and decode (`from_json`) with re-validation. The FastAPI service in `lenslab_api` implements the HTTP boundary (`/v1/analyses`, `/v1/analysis-jobs`, `/v1/pipeline`, `/v1/pipeline-jobs`, `/v1/videos`, artifacts, world-view/evidence, health/readiness/metrics); see [API.md](API.md) and [PRODUCTION.md](PRODUCTION.md). Inputs are validated and local paths are confined to configured roots; job records and pipeline artifacts are stored under `LENSLAB_DATA_DIR`.

A result should be able to express:

- source asset and analysis version;
- entities and their identity hypotheses;
- timestamped observations in source coordinates;
- coordinate frame and calibration details;
- derived trajectories and measurements with units;
- uncertainty and limitations;
- event hypotheses and supporting evidence references;
- processing status and warnings.

## Data model rules

1. Never discard source timestamps in favor of frame number alone.
2. Identify coordinate frame and units for every spatial or physical quantity.
3. Separate raw observations from derived estimates.
4. Make missing, invalid, and unknown values explicit; do not encode them as zero.
5. Attach method and provenance to derived values.
6. Version schemas and algorithms so a result can be interpreted later.
7. Preserve enough information to reproduce or audit a result.

## Quality attributes

- **Reproducibility:** same inputs, versions, and settings give comparable outputs.
- **Traceability:** every claim can be followed back to evidence.
- **Replaceability:** perception providers can evolve independently.
- **Graceful uncertainty:** insufficient evidence produces a qualified result, not fabricated precision.
- **Incremental generality:** new modalities and domains extend the system without destabilizing the first workflow.
