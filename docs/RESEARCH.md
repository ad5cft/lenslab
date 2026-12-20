# External technology research: video tracking

**Research snapshot:** 2026-12-19. Re-check project APIs, release activity, licenses, and checkpoint terms before any production deployment. Repository licenses do not automatically establish the license of downloadable model weights or training data.

## Best fit found: Meta SAM 2 video predictor

Repository: [facebookresearch/sam2](https://github.com/facebookresearch/sam2) — repo metadata identifies Apache-2.0 for the code. The official interface accepts an initial point or box prompt and propagates object masks through video; the project documents per-object inference and multi-object tracking. This maps directly to LensLab's current weakness: manual box initialization followed by fragile template matching.

The v1 adapter now includes an **optional SAM 2 backend**. Given a locally installed SAM 2 package, a checkpoint, and model config, it prompts with the selected first-frame box, propagates masks, and converts each mask into an image-space centroid. It retains a provider-labeled raw mask-logit diagnostic; that logit is not a calibrated confidence or physical uncertainty. SAM 2 is not made a mandatory dependency: its documented requirements include PyTorch/TorchVision and its checkpoints are substantial. Keep installation and checkpoint selection explicit, review checkpoint/data terms separately, and use the lightweight OpenCV tracker where SAM 2 is unavailable or too costly.

This is an integration, not a fork. Upstream improvements remain available without maintaining a divergent copy. The adapter isolates SAM 2 behind LensLab's `TrackingResult`/CSV boundary so that another provider can replace it.

## Useful complement, not the immediate solution: Norfair

Repository: [tryolabs/norfair](https://github.com/tryolabs/norfair) — BSD-3-Clause. It is a lightweight, modular tracking-by-detection library and supports custom distance functions and appearance embeddings. It does not generate detections itself. It may become useful when LensLab adds object detection, multiple candidate entities, and identity association; it is not a drop-in replacement for the current prompt-and-follow video task.

## Not selected yet: CoTracker

Repository: [facebookresearch/co-tracker](https://github.com/facebookresearch/co-tracker). Its point-tracking capability is conceptually attractive for following arbitrary selected points. GitHub repository metadata currently reports no SPDX license (`NOASSERTION`) and no standard `LICENSE` file was found at the repository root through the API. Do not vendor, fork, or depend on it until licensing and model-weight terms are clarified.

## Detector/tracker ecosystem survey (2026-12-19)

The survey below was done to decide whether to adopt an existing tracker instead
of growing the in-house providers. Licenses are repository metadata only; model
weights, training data, and SaaS/network-service use can carry separate terms.

| Project | License | What it is | Decision |
| --- | --- | --- | --- |
| [ifzhang/ByteTrack](https://github.com/ifzhang/ByteTrack) | MIT | Multi-object tracking by detection (Kalman + Hungarian association). | Reference design; no detector included. |
| [noahcao/OC-SORT](https://github.com/noahcao/OC_SORT) | MIT | Observation-centric multi-object tracker, strong on occlusion/rotation. | Reference design; no detector included. |
| [tryolabs/norfair](https://github.com/tryolabs/norfair) | BSD-3-Clause | Lightweight modular tracking-by-detection with pluggable distance functions. | Already noted above as a future complement. |
| [ultralytics/ultralytics](https://github.com/ultralytics/ultralytics) | AGPL-3.0 / Enterprise | YOLO detection + tracking in one package. | **Not adopted**: AGPL/Enterprise terms are incompatible with a permissively licensed research platform; weights terms separate. |
| [open-mmlab/mmdetection](https://github.com/open-mmlab/mmdetection) | Apache-2.0 | Detection toolbox; includes RTMDet. | **Not adopted now**: heavier dependency and model management than the current slice needs. |

Takeaways:

- The mature options are **tracking-by-detection**: they associate detector
  outputs but do not detect. LensLab still lacks a detector, so adopting one
  would add a detection dependency plus identity association before it adds
  value.
- The permissive, dependency-light choice that fits the current single-target,
  prompt-initialized slice is a **transparent classical provider**, not a
  detector stack. ByteTrack/OC-SORT confirm that Kalman+association is the
  standard for multi-object identity; that becomes relevant when LensLab
  tracks several entities at once.
- Ultralytics is the fastest path to a general detector but the license is the
  blocker for this repository; revisit only with legal clarity or an
  Enterprise agreement.
- MMDetection/RTMDet is the permissively licensed detector route if a general
  detector is needed later.

## Current implementation choice

Offer these isolated modes behind the same `TrackingResult`/CSV boundary:

- **OpenCV template mode:** small CPU-friendly dependency footprint, quick startup, transparent behavior, limited resilience.
- **OpenCV Lucas-Kanade optical-flow mode:** sparse corners with forward-backward consistency and median-centroid aggregation; handles small appearance changes and faster motion, still CPU-only and dependency-light. Enabled via `--method optical_flow` or the API's `"method": "optical_flow"`.
- **OpenCV built-in tracker mode (`mil`, capability-gated `kcf`/`csrt`):** first-frame box initialization with appearance-model tracking. MIL ships in the base `opencv-python-headless` 4.14 build; KCF/CSRT require an OpenCV contrib build and are exposed only when `cv2` reports them. Enabled via `--method mil` or the API's `"method": "mil"` with `bbox`; a successful update is a provider diagnostic, not a probability.
- **Bright-blob mode:** HSV threshold plus connected components inside a fractional search region; a fast, transparent path for high-contrast roughly circular targets. Enabled via `--method bright_blob` or `"method": "bright_blob"` with `region`. Not a general object tracker.
- **Motion mode:** promptless MOG2 background subtraction reporting the largest moving blob; needs a static camera and no prompt. Enabled via `--method motion` or `"method": "motion"`. Not a detector and carries no object identity.
- **SAM 2 mode:** promptable mask propagation with stronger appearance/occlusion handling potential, but larger model/runtime cost and external checkpoint management.

All providers emit identical CSV columns (provider-specific score metric and provider name are recorded), so downstream measurement and the result contract are provider-independent. Neither mode is ground truth. Both produce observations that must be calibrated, checked, and validated against known footage before physical measurements are trusted. CI tests the adapter boundary and mask-to-point conversion without downloading SAM 2, PyTorch, or model weights; actual SAM 2 inference remains an environment-specific integration test.

## Multi-object association update (2026-12-20)

A follow-up literature check confirmed the standard lightweight
tracking-by-detection design: SORT/ByteTrack/OC-SORT-style Kalman prediction +
optimal assignment, with an appearance cue for crossings. Rather than adding a
heavy dependency, `lenslab_video/multi.py` implements the algorithm clean-room
with NumPy/OpenCV: a constant-velocity 2D Kalman filter per track, rectangular
Hungarian minimum-cost assignment under a hard distance gate, and an optional
normalized 4x4x4 BGR histogram appearance term. See the 2026-12-20 survey in
`docs/RESEARCH.md` for the BSD-3/Apache-2.0 projects that informed this choice.
The documented crossing limitation remains: identical-looking objects can still
swap identities.

## Real-footage findings (SAM 2 gallery clips)

The bright-blob provider was exercised on the SAM 2 demonstration clips
(`facebookresearch/sam2`, `demo/data/gallery/*.mp4`; fetched on demand, not
vendored). On `05_default_juggle.mp4` (1280×720, 24 fps, 247 frames, outdoor
ball juggling) with a fractional search region `(0.35, 0.15, 1.0, 1.0)`:

- 247/247 frames tracked, decoder timestamps uniform (jitter CV ≈ 1e-14),
  status `ok`;
- the **whole-track** bounce detector returns one `provisional` event at
  t ≈ 4.67–4.71 s — an *apex* reversal, not an impact, because the
  single-candidate scoring prefers a smooth symmetric arc;
- splitting the track at detected apexes and running the detector per arc
  yields 16 arcs and **11 `confirmed` bounces** with vertical velocity changes
  clustered near **−2460 px/s** (upward; image y points down).

Consequences for the design:

1. A single-candidate bounce detector is the wrong granularity for periodic
   motion. Segmentation plus per-segment detection is a benchmark-side
   orchestration that does not change the kernel contract.
2. Bright-blob tracking is viable for real high-contrast footage but is
   scene-specific: the search region and thresholds are part of the method
   metadata and must be recorded.
3. Real footage has no ground truth, so these results are reported as
   operational smoke checks, not accuracy. See
   [EVALUATION.md](EVALUATION.md).

The promptless MOG2 motion provider was added as a no-prompt path and evaluated
on the same clip (`--region 0.35,0.15,1.0,1.0 --tracking-options '{"max_area":
6000}'`): it tracks 244/247 frames (8/9 checks) but is markedly noisier (20
arcs, 2 confirmed bounces, inconsistent velocity-change signs) because it
follows the largest moving region, which includes the juggler's body. It is a
capability add, not a replacement for the bright-blob path on this scene.

## World-state, channel, and validation implementation updates (2026-12-20)

- **Multi-domain science modules:** `lenslab_domains` adds clean-room
  chemistry (spectrum peaks/Gaussian fitting, Beer-Lambert calibration),
  biology (growth curves, Michaelis-Menten), physics (exponential decay,
  oscillation/damping), astronomy (sinusoid periodogram with residual
  bootstrap), and materials (stress-strain elastic modulus) modules behind a
  shared evidence-linked domain contract and `/v1/domains` API. The ecosystem
  survey above/below identifies optional integrations (SpectroChemPy, RamPy,
  pybaselines, RDKit, Biopython, Astropy/SciPy, Pint, obsarray/yadg,
  datalab) without bloating the core install.
- **World-state revisions:** `lenslab_api/world_store.py` implements a
  stdlib-SQLite immutable revision store; `lenslab_api/corrections.py` supports
  observation, calibration, entity-label, and recompute corrections that rerun
  the measurement kernel from stored source observations. `lenslab_api/world.py`
  now also provides filtered evidence-graph queries, and `lenslab_analysis`
  provides heuristic active-observation advice.
- **Second modality:** `lenslab_video/audio.py` adds standard-library PCM WAV
  decoding and RMS-envelope extraction; `/v1/audio` stores channels and
  `channel_alignment.py` aligns them to track timestamps with descriptive
  motion-correlation diagnostics. It is an alignment/diagnostic modality, not
  learned audio event recognition.
- **Camera compensation:** MOG2 motion providers accept translation-only
  phase-correlation stabilization for small camera pans, with border masking and
  explicit coordinate-frame warnings.
- **Validation:** `lenslab_eval/reference.py` adds a codec-aware rendered
  ground-truth end-to-end benchmark and a reference-manifest evaluator for
  annotated real footage.

## Real-data validation sweep (2026-12-20)

`lenslab_eval.real_data` / `lenslab-validate-real` fetches public datasets at
runtime and validates real scientific data across chemistry (SpectraPepper
Raman spectra), biology (R `Puromycin`, `DNase`, `ChickWeight`), physics
(R `Indometh`, NOAA tide gauge), astronomy (R `sunspot` records), materials
(ABS/HIPS/PLA tensile tests), earth (NOAA Mauna Loa CO₂), neuroscience
(BlueBrain eFEL reference neuron traces), audio (SciPy WAV fixtures), and video
(SAM 2 gallery clips). The sweep found and drove fixes for real-world CSV
parsing, Michaelis-Menten linearization bias, background-bearing spectral peak
fitting, multi-mode oscillation period estimation, duplicate-timestamp neuron
exports, and source-timing diagnostics. An adversarial stress pass also fixed
quadratic bounce-event scaling, non-finite JSON/overflow paths, and chunked
upload limit gaps. See [REAL_DATA_VALIDATION.md](REAL_DATA_VALIDATION.md) and
the committed JSON report at `docs/real_data_validation_report.json` (33/33
checks across 9 domains).

## Roadmap Stages 3–7 completion (2026-12-20)

- **Uncertainty and version tracking:** first-order error-budget propagation
  (`lenslab_analysis/uncertainty.py`) covers calibration scale, timing, and
  AR(1) correlated tracking components alongside statistical intervals;
  Monte Carlo coverage validation is committed in
  `docs/validation_corpus_report.json`. Reports include runtime `versions` and
  `lenslab-regression-check` flags direction-aware regressions.
- **World state and entities:** SQLite store schema v2 adds canonical entity
  catalog/aliases/world links, competing-hypothesis corrections, typed property
  graph projection (`build_world_graph`), and namespaced multi-object entities.
- **Cross-modal fusion:** linear/offset channel alignment, relative-threshold
  onset detection, event corroboration/conflict diagnostics, optional
  clock-offset search, and prospective experiment
  (`docs/cross_modal_fusion_report.json`).
- **Domains and models:** earth `seasonal_trend` and neuroscience `spike_rate`
  complete seven scientific domain modules alongside mechanics; `lenslab_analysis/model_selection.py` compares linear,
  quadratic, exponential, power-law, and sinusoid fits using AIC/AICc/BIC with
  residual/assumption diagnostics.
- **Experiment planning:** uncertainty-driver ranking, Fisher-information
  D-/A-/c-optimal planning, model-discrimination planning, and prospective
  planned-vs-random validation (`docs/experiment_planning_report.json`).

## Hackathon Video Lab research (2026-12-20)

We re-checked the open-source landscape for the "upload → select → science"
flow and the plant-timelapse use case. Licenses are repository metadata only;
model weights/training data can carry separate terms.

| Project | License | Useful idea | Decision for the hackathon |
| --- | --- | --- | --- |
| [facebookresearch/sam2](https://github.com/facebookresearch/sam2) | Apache-2.0 | Box/point-prompted mask propagation through video. | Existing optional adapter retained; too heavy to make mandatory on CPU. |
| [gaomingqi/track-anything](https://github.com/gaomingqi/track-anything) | MIT | Interactive click/box selection + propagation. | Confirms the UX: select first frame, propagate automatically. |
| [z-x-yang/Segment-and-Track-Anything](https://github.com/z-x-yang/Segment-and-Track-Anything) | AGPL-3.0 | SAM + AOT promptable tracking. | Not adopted because of AGPL. |
| [danforthcenter/plantcv](https://github.com/danforthcenter/plantcv) | MPL-2.0 | Plant phenotyping, foreground/background segmentation, leaf area over time. | Inspired the Lab colour-distribution foreground segmentation + area/time growth output. |
| [OpenSourcePhysics/tracker](https://github.com/OpenSourcePhysics/tracker) | GPL-3.0 | Physics video analysis: select object, track, velocity/acceleration graphs. | Reference for units/graphs; implemented clean-room in LensLab. |
| [michaellomuscio/motion-lab](https://github.com/michaellomuscio/motion-lab) | no SPDX license | Phone video → position/velocity graphs with OpenCV. | Not adopted: no clear license; validated the demand and data shape. |
| [roboflow/supervision](https://github.com/roboflow/supervision) | MIT | Reusable detection/tracking/annotation utilities. | Future detector option; not required for single-object region tracking. |
| [tryolabs/norfair](https://github.com/tryolabs/norfair) | BSD-3-Clause | Lightweight Kalman/appearance multi-object tracking. | Already conceptually mirrored by `lenslab_video/multi.py`; no new dependency. |
| [facebookresearch/co-tracker](https://github.com/facebookresearch/co-tracker) | NOASSERTION | Dense point tracking. | Retained as future option pending license clarity. |

The implemented path stays CPU-only and dependency-light: a new
`lenslab_video/region_tracker.py` combines local template matching with Lab
space foreground segmentation, and `lenslab_pipeline/video_lab.py` maps the
tracked centre/area/colour series into Motion (existing Rust/Python mechanics
kernel), Growth (existing biology domain), and Color kinetics. This lets the
same selected-object interaction serve physics, plant timelapse and colour
reaction clips without requiring model downloads in the hackathon environment.

## Production API pattern check (2026-12-20)

The backend hardening follows common open-source FastAPI production templates
(readiness/liveness probes, request IDs, configurable CORS, bounded uploads,
safe artifact downloads, non-root containers). LensLab keeps a single-process,
file-backed job store instead of adding Redis/Celery/PostgreSQL so the
deployment remains dependency-light; the job record and HTTP contracts are
stable enough to swap in a durable queue later. See
[PRODUCTION.md](PRODUCTION.md).

## 19-repository generalization assessment (2026-12-20)

The user-supplied open-source ecosystem (VGGT, COLMAP, CoTracker, SAM 2,
Open3D, Warp, DUSt3R, Nerfstudio, TAPNet, napari, PhysicsNeMo, Newton,
scikit-image, trackpy, FiftyOne, GTSAM, xarray, Zarr, CVAT) was inspected and
mapped to LensLab capabilities. Full license/role/decision table is in
[ECOSYSTEM.md](ECOSYSTEM.md); `GET /v1/ecosystem` reports runtime availability.
Implemented now: multi-particle DoG tracking + MSD/diffusion (`particles`
mode + `physics.diffusion`), aperture photometry/periodicity (`photometry`
mode), pendulum oscillation detection with suppression of false ballistic
metrics, growth/colour auto-striding for long videos, and the capability
endpoint. Optional heavy neural/3D providers remain isolated because they need
GPU/PyTorch/weights and/or license review.
