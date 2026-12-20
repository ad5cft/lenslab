# LensLab MVP: Evidence-Backed Motion Reconstruction

## Goal

Demonstrate the central LensLab idea with one coherent workflow: turn a short video of a moving object into an inspectable, timestamped motion model, with explicit calibration limits and evidence.

This is a research/engineering slice of a larger observation-to-world-model platform—not the definition of LensLab's eventual scope.

## Demonstration scenario

Use a short clip of a ball moving and, ideally, bouncing. A successful demonstration should show that LensLab can produce more than an object label or a drawn trail: it should connect observations to a motion estimate, a possible event, and an honest account of uncertainty.

## Inputs

The intended workflow accepts a supported video file with usable timestamps, optional user-provided reference length/calibration, and optional object selection/correction when automated identity is unreliable.

**Current executable slice:** `lenslab-track` decodes a video and tracks a user-selected first-frame rectangle using local template matching or sparse Lucas-Kanade optical flow, a bright low-saturation blob in a fractional search region, or the largest moving blob in a static-camera scene via MOG2 background subtraction (optional SAM 2 mask propagation). It writes timestamped 2D points and provider-specific diagnostics as CSV, records missing-frame policies (`omit`/`interpolate`/`fail`) and timing diagnostics. The Rust CLI (`lenslab-kernel`) fits image-space motion or, with a known reference length and origin, a planar metric estimate; it emits a validated **v3** result envelope with statistical confidence intervals, motion classification, and bounce event hypotheses. The FastAPI service (`lenslab-api`) exposes the workflow over HTTP; see [API.md](API.md). A real-footage smoke benchmark (`lenslab-bench`, `python -m lenslab_eval --real-footage`) runs a real clip through the same path and reports operational checks; see [EVALUATION.md](EVALUATION.md).

Install the video adapter once, then run the video-to-measurement path from the repository root:

```sh
python -m pip install --editable .
```

```sh
lenslab-track --video clip.mp4 --bbox 40,50,32,32 --output /tmp/track.csv
cargo run -p lenslab-kernel -- --input /tmp/track.csv --analysis-id local-demo
```

A curl round-trip through the API:

```sh
lenslab-api &   # or: python -m lenslab_api
curl -F "file=@examples/ball-bounce-scored.csv" http://localhost:8000/v1/videos   # videos only; for tracks use /v1/analyses
curl -X POST http://localhost:8000/v1/analyses -H 'content-type: application/json' \
  -d '{"analysis_id":"demo","input":{"type":"csv","path":"examples/ball-bounce-scored.csv"}}'
```

With a known 100-pixel reference equal to 0.5 meters and an origin at `(0, 0)`:

```sh
lenslab-track --video clip.mp4 --bbox 40,50,32,32 --output /tmp/track.csv
cargo run -p lenslab-kernel -- --input /tmp/track.csv --analysis-id calibrated-demo --reference-px 100 --reference-m 0.5 --origin-x 0 --origin-y 0
```

The default tracker is a transparent CPU-friendly template baseline, not a robust general object tracker. It expects limited scale/rotation change and a mostly static camera. After missed frames it expands its local search radius up to a configured cap and records misses/reacquisition warnings; this helps with short occlusions or temporary mismatches but can increase false-reacquisition risk.

An optional SAM 2 mode is available for promptable mask propagation. It requires a separate PyTorch/SAM 2 installation and a locally supplied checkpoint/config; it is intentionally not a default dependency. For an installation following the upstream SAM 2 instructions:

```sh
lenslab-track --method sam2 --video clip.mp4 --bbox 40,50,32,32 --sam2-config configs/sam2.1/sam2.1_hiera_t.yaml --sam2-checkpoint checkpoints/sam2.1_hiera_tiny.pt --output /tmp/track.csv
```

The mask centroid becomes the point track, and raw mask logits are retained as provider-specific diagnostics—not calibrated probabilities. See [tracking research](RESEARCH.md) before selecting a deployment mode. For tracker or codec failures, the Rust CLI remains testable with the repository CSV fixture.

A bright-blob mode is available for high-contrast targets (for example a white ball against a darker background). It needs a fractional search region rather than a first-frame box:

```sh
lenslab-track --method bright_blob --video clip.mp4 --region 0.35,0.15,1.0,1.0 --output /tmp/track.csv
```

It is a fast, transparent path for controlled scenes, not a general object tracker; the score is a blob fill fraction, not a probability. Real-footage usage and results are documented in [EVALUATION.md](EVALUATION.md).

A promptless motion mode finds the largest moving blob in a static-camera scene; it needs no box at all:

```sh
lenslab-track --method motion --video clip.mp4 --output /tmp/track.csv
```

It assumes a mostly static camera and reports whatever moves, so it is good for "something is moving" and poor when the camera moves or the target pauses. The score is a blob fill fraction, not a probability.

## One-command pipeline

`lenslab-pipeline` composes the same stages into a finished result and is the fastest way to see the whole idea:

```sh
lenslab-pipeline clip.mp4 --region 0.35,0.15,1.0,1.0 --out clip.lenslab
```

It selects a provider (`--method auto|bright_blob|motion`), tracks, runs the kernel on the whole track, splits periodic footage into apex-to-apex arcs for one-bounce-per-arc detection, derives physical estimates, and writes `result.json`, `summary.txt`, and an annotated `overlay.mp4`. The same operation is available over HTTP as `POST /v1/pipeline`.

Derived estimates (gravity, coefficient of restitution, bounce interval, peak speed) are computed from the track and the arc analyses and are labelled as estimates; they are not kernel measurements. With `--reference-px/--reference-m/--origin-x/--origin-y` the pixel quantities are also reported in meters and m/s.

### Multiple objects

`--max-objects N` (or `max_objects` in `POST /v1/pipeline`) associates per-frame
detections into up to N tracks using constant-velocity prediction and greedy
nearest-neighbour assignment, then runs the kernel once per track:

```sh
lenslab-pipeline juggle.mp4 --region 0.35,0.15,1.0,1.0 --max-objects 8 --out juggle.lenslab
```

The result carries `objects[]` (per-object envelope, arcs, derived estimates, and a
`track-i.csv`), and `derived` becomes an aggregate with `object_count`, summed bounce
counts, and `tracked_points_total`. Tracks that fail a motion-span gate are dropped as
likely false locks. Identity association is a heuristic: it handles independent objects
and brief occlusions, but it can swap identities when two objects cross, so it is a
provider diagnostic rather than a proof of identity. The kernel contract is single-track, so
each object is a separate single-track analysis and each object envelope names its entity
`track-1`; the per-object association lives in the pipeline result, not in the kernel.

## Outputs

- Video metadata and processing warnings.
- Timestamped image-space observations and tracked entity hypothesis.
- A trajectory with explicit coordinate frame.
- Velocity estimates only with a documented temporal basis; physical units only with sufficient spatial calibration; statistical confidence intervals with assumptions.
- Event hypotheses such as a bounce with `confirmed` / `provisional` / `indeterminate` status, bracketing interval/frames, and velocity-change measurement.
- Evidence references, methods, assumptions, uncertainty status, and limitations.
- Clear distinction between observed, estimated, calibrated, and indeterminate quantities.

## Current status beyond the first milestone

The first milestone above is implemented and tested. The repository now also includes:

- **Video Lab** (`/v1/lab/analyze`, async `/v1/lab/jobs`, and the interactive frontend): user selection with scrubbing/`start_time_s`, downscaled CPU tracking, early target-loss and scene-cut stopping, and `motion`, `growth`, `color`, `particles`, and `photometry` modes. Typical clips return measured results in seconds; a 38 s bouncing-ball segment processes in ~16 s on CPU.
- **Advisory context estimates** (`POST /v1/lab/context`, embedded in Video Lab results): local heuristic scene/object/material/plant classification plus optional OpenAI-compatible vision-provider estimates. All estimates are labelled `estimate_not_measurement` with confidence/basis/assumptions/limitations and are never silently used as physics parameters. Mass is never defaulted: without user-supplied mass, momentum, impulse and kinetic energy are reported as indeterminate.
- **Scientific domain modules** (`lenslab_domains`, `/v1/domains/...`): narrow but validated operations across biology, physics, chemistry, astronomy, materials, earth and neuroscience, unified with the v3 mechanics envelope through the shared `lenslab.common_evidence.v1` projection (`lenslab_evidence.py`).
- **Validation:** real-data and synthetic validation scripts/reports under `lenslab_eval/` and `docs/` cover tracking errors, growth, chemistry, oscillation, particle diffusion, astronomy periodicity and frontier data.

## Still out of scope

- General-purpose 3D reconstruction from arbitrary monocular footage or camera pose estimation.
- Guaranteed physical force, mass, or collision-property recovery from video alone.
- Universal video understanding or a universal ontology; context classification is heuristic/advisory.
- Chemical identification/species identification from RGB video; those require independent evidence.
- Broad modality support (FITS/WCS, spectra, calibrated instruments) beyond the narrow documented domain slices.
- Custom training of foundation perception models or durable distributed job infrastructure.
- Claims that ordinary video replaces physical instruments or calibrated measurement.

These remain future directions, not prerequisites for the implemented slice.

## Acceptance criteria

1. A documented sample clip can be processed end to end reproducibly.
2. Source timing is retained and checked for irregularities.
3. The system distinguishes pixel-space output from calibrated physical output.
4. Each derived result is traceable to observations, method, and assumptions.
5. A known or synthetic trajectory test validates the measurement kernel within stated tolerances.
6. The pipeline handles at least one failure mode by warning or returning an indeterminate result rather than inventing a value.
7. The backend provides a stable, documented result contract for the reference console in `frontend/` and other HTTP clients.

## Team boundary

Frontend engineers own the user-facing upload, selection, progress, visualization, and interaction experience. LensLab's backend/measurement work owns video processing, perception integration, world/evidence representation, analysis results, validation, and the API contract. Agree on the contract early and iterate it with the frontend team.
