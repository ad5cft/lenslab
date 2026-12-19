# LensLab

**LensLab turns observations of the world into structured, measurable, evidence-backed models—and makes clear what the evidence cannot establish.**

The first milestone is an evidence-backed motion reconstruction workflow from video. The longer-term ambition is an observation-to-world-model infrastructure spanning modalities and scientific domains.

The implementation includes:

- **Measurement kernel** (`crates/lenslab-kernel`, Rust, zero dependencies): timestamped coordinates, interval velocity, linear and quadratic least-squares fits with **quantified Student-t confidence intervals**, a planar scale calibration (m/s), motion classification (constant velocity / constant acceleration / ballistic parabola), **bounce event detection** (velocity-reversal kink analysis with hypothesis status), trajectory reflection (splice), a validated evidence-linked `WorldModel`, a versioned **v3 result envelope** with dependency-free JSON encode/decode, and the `lenslab-kernel`, `lenslab-validate`, and `lenslab-inspect` CLIs.
- **Video adapter** (`lenslab_video`, Python/OpenCV): template-matching tracker with bounded reacquisition, sparse Lucas-Kanade optical-flow tracker, OpenCV MIL tracker plus capability-gated KCF/CSRT, a bright-blob provider for high-contrast targets, a promptless MOG2 motion-blob provider for static cameras, **multi-object tracking by detection** (per-frame blob detection plus per-track constant-velocity Kalman prediction, Hungarian optimal assignment, a colour-histogram appearance cue, and `max_objects`/`max_missing`/`min_points`), optional SAM 2 mask propagation, explicit missing-frame policies (`omit`/`interpolate`/`fail`), timestamp/anomaly diagnostics, and `lenslab-track` CLI.
- **Backend API** (`lenslab_api`, FastAPI): synchronous and asynchronous analysis jobs, asynchronous pipeline jobs with progress and downloadable artifacts, video upload/probe/list/download/delete, persistent SQLite world-state store with immutable revisions, corrections, filtered evidence-graph queries, and active-observation advice, WAV audio-channel upload/envelope/alignment, CSV / inline observation / video inputs, calibrated and uncalibrated analyses, consistent error envelope, optional API-key auth (`X-API-Key` or Bearer), configurable CORS, request IDs, security headers, readiness/liveness, Prometheus text metrics, path-confined local inputs, and durable file-backed job records; see [docs/API.md](docs/API.md) and [docs/PRODUCTION.md](docs/PRODUCTION.md).
- **Evaluation harness** (`lenslab_eval`): synthetic ground-truth scenarios with error metrics and interval-coverage reporting, a codec-aware rendered ground-truth end-to-end benchmark, a reference-manifest evaluator for user-annotated clips, plus a real-footage smoke benchmark that runs a clip through tracking and the kernel and reports operational checks (no ground truth); see [docs/EVALUATION.md](docs/EVALUATION.md).
- **Pipeline** (`lenslab_pipeline`, `lenslab-pipeline` / `POST /v1/pipeline` / `POST /v1/pipeline-jobs`): one command from video to a finished result — automatic provider selection, whole-track and per-arc measurement, derived physical estimates (gravity, coefficient of restitution, bounce interval, peak speed), active-observation advice, a JSON result, a human-readable report, a track CSV, and an annotated overlay video. `--max-objects N` tracks up to N objects and runs the kernel once per associated track. OpenCV MIL/KCF/CSRT and translation-only camera-motion compensation are available through the perception options.

Quick start (real footage, no recording required):

```sh
scripts/demo.sh                      # fetch a real clip + run the full pipeline
# or manually:
scripts/fetch_sam2_gallery.sh var/real-footage      # third-party SAM 2 clips
lenslab-pipeline var/real-footage/05_default_juggle.mp4 \
  --region 0.35,0.15,1.0,1.0 --out var/real-footage/juggle.lenslab
cat var/real-footage/juggle.lenslab/summary.txt
```

Batch mode takes several clips and prints a comparison table:

```sh
lenslab-pipeline clip1.mp4 clip2.mp4 --region 0.35,0.15,1.0,1.0 --out batch/
```

Multi-object mode associates detections into up to N tracks, runs the kernel once per
track (the kernel contract is single-track), and writes `objects[]` plus per-track CSV:

```sh
lenslab-pipeline juggle.mp4 --region 0.35,0.15,1.0,1.0 --max-objects 8 --out juggle.lenslab
```

Identity association uses a constant-velocity Kalman filter per track, Hungarian
optimal assignment under a distance gate, and an optional colour-histogram
appearance cue. It handles independent objects and brief occlusions better than
greedy nearest-neighbour tracking, but it can still swap identities when two
similar objects cross. It is a provider diagnostic, not a proof of identity.

The pipeline also supports single-object OpenCV trackers with `--method mil`
(and capability-gated `kcf`/`csrt`) plus `--bbox X,Y,W,H`, and its API exposes
`POST /v1/pipeline-jobs` with progress polling and downloadable `result.json`,
`summary.txt`, `track.csv`, optional per-object CSVs, and `overlay.mp4`.

That prints tracked-frame counts, confirmed/provisional bounces, bounce interval, a gravity estimate (px/s², or m/s² with `--reference-px/--reference-m/--origin-x/--origin-y`), a coefficient-of-restitution estimate, and peak speed, and writes `result.json`, `summary.txt`, and `overlay.mp4`.

GitHub Actions compiles, formats, lints, and tests the Rust kernel, tests the Python packages, validates v1/v2/v3 JSON Schemas, exercises CLI round-trips, and runs the synthetic evaluation gate. See [the MVP docs](docs/MVP.md) for runnable examples and the [documentation index](docs/README.md).
