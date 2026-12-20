# LensLab API

The backend HTTP service wraps the LensLab video adapter and measurement kernel
in a stable JSON API. It is built with FastAPI and can be used by the reference
Next.js console in `frontend/` or any HTTP client.

All analysis results follow the versioned result contract described in
[RESULT_CONTRACT.md](RESULT_CONTRACT.md) (currently **v3**).

## Running the service

```sh
python -m pip install --editable ".[api]"
lenslab-api            # or: python -m lenslab_api
```

Environment variables:

| Variable | Default | Purpose |
| --- | --- | --- |
| `LENSLAB_HOST` | `0.0.0.0` | Bind address. |
| `LENSLAB_PORT` | `8000` | Listening port. |
| `LENSLAB_DATA_DIR` | `<repo>/var` | Root for uploaded videos, scratch directories, and jobs. |
| `LENSLAB_JOBS_DIR` | `<data dir>/jobs` | Job records. |
| `LENSLAB_KERNEL_BIN` | auto-detected | Path to the compiled Rust `lenslab-kernel` binary. |
| `LENSLAB_API_KEY` | unset | When set, all `/v1/*` requests must send matching `X-API-Key` (or `Authorization: Bearer`) header. |
| `LENSLAB_MAX_VIDEO_BYTES` | `536870912` | Upload size limit (512 MiB). |
| `LENSLAB_MAX_REQUEST_BYTES` | `16777216` | JSON request-body limit for non-upload endpoints (16 MiB). |
| `LENSLAB_CORS_ORIGINS` | `*` | Comma-separated browser origins; set to `""` to disable CORS. |
| `LENSLAB_ALLOWED_INPUT_ROOTS` | repo + data dir | Extra `os.pathsep`-separated filesystem roots from which `input.path` may be read. |
| `LENSLAB_KERNEL_TIMEOUT_S` | `120` | Subprocess timeout for the Rust measurement kernel. |
| `LENSLAB_MAX_AUDIO_BYTES` | `134217728` | Audio channel upload limit (128 MiB). |
| `LENSLAB_WORLD_DB` | `<data dir>/worlds.sqlite3` | SQLite world-state/revision database path. |

The API prefers the compiled Rust binary for measurement. If the binary is not
available it falls back to a pure-Python mirror of the same estimators and
adds a warning to the response; `/health` reports which backend is active.
Build the kernel with:

```sh
cargo build --release -p lenslab-kernel --bins
```

## Error envelope

Non-2xx responses always have the shape:

```json
{"error": {"code": "analysis_error", "message": "human-readable detail", "details": {}}}
```

`details` appears for request-validation failures. Codes currently emitted:
`invalid_request` (422), `analysis_error` (422), `pipeline_error` (422),
`job_error` (404), `job_not_found` (404), `job_running` (409),
`video_not_found` (404), `video_too_large` (413), `empty_upload` (422),
`undecodable_video` (422), `result_not_ready` (409), `pipeline_not_found` (404),
`artifact_not_found` (404), `invalid_artifact` (400), `path_not_allowed` (403),
`file_not_found` (404), `request_too_large` (413), `audio_too_large` (413),
`empty_audio` (422), `undecodable_audio` (422), `audio_not_found` (404),
`audio_error` (422), `world_not_found` (404), `revision_not_found` (404),
`world_conflict` (409), `world_error` (422), `correction_error` (422),
`uncertainty_error` (422), `fusion_error` (422), `entity_not_found` (404),
`entity_conflict` (409), `entity_error` (422), `world_or_entity_not_found` (404),
`model_selection_error` (422), `experiment_planning_error` (422),
`experiment_validation_error` (422), `domain_not_found` (404),
`operation_not_found` (404), `domain_error` (422),
`unauthorized` (401), `internal_error` (500), `http_error` (other).

Unexpected failures return the same JSON envelope (`internal_error`) rather than
plain text. Every response carries `X-Request-ID`, `X-Correlation-ID` (echoing a
valid incoming `X-Request-ID`/`X-Correlation-ID` or generating one), and basic
security headers. `/v1/*` is protected by `X-API-Key` or `Authorization: Bearer`
when `LENSLAB_API_KEY` is configured.

## Path confinement

HTTP callers may not read arbitrary host files through `input.path`. Relative
paths resolve against the repository root and must resolve (after symlinks)
inside the repository, `LENSLAB_DATA_DIR`, or an explicit root listed in
`LENSLAB_ALLOWED_INPUT_ROOTS`. Outside paths return `403 path_not_allowed`.
Uploaded videos are referenced by `video_id`. `analysis_id` and `video_id`
values are restricted to `[A-Za-z0-9][A-Za-z0-9._-]*` without `..` so they
cannot escape storage directories.

## Endpoints

### `GET /health`

```json
{
  "status": "ok",
  "version": "0.3.0",
  "schema_version": 3,
  "kernel_binary": "target/debug/lenslab-kernel",
  "kernel_backend": "rust",
  "data_directory": "/repo/var"
}
```

### `GET /livez`, `GET /readyz`, `GET /metrics`

`/livez` returns `{"status": "alive"}` without touching dependencies.
`/readyz` verifies that the data and job directories are writable and reports
the active kernel backend (`200` ready, `503` not ready). `/metrics` exposes
lightweight Prometheus text counters for HTTP responses, analyses, synchronous
pipeline runs, and job states without requiring an external metrics library.

### `POST /v1/videos`

Multipart upload (`file` field). Stores the video, probes it with OpenCV, and
returns metadata. The stored file is referenced later by `video_id`.

```sh
curl -F "file=@clip.mp4" http://localhost:8000/v1/videos
```

Response (`201`):

```json
{
  "video_id": "8d0f5f...",
  "original_filename": "clip.mp4",
  "stored_filename": "8d0f5f....mp4",
  "stored_path": "/repo/var/videos/8d0f5f....mp4",
  "size_bytes": 123456,
  "width": 640,
  "height": 480,
  "fps": 29.97,
  "frame_count": 300,
  "duration_s": 10.01,
  "decodable": true,
  "first_frame_shape": [480, 640, 3]
}
```

`GET /v1/videos/{video_id}` returns the same record or `404`.
`GET /v1/videos` lists stored videos (`limit`/`offset`, newest first) as
`{"schema_version": 1, "count": N, "videos": [...]}`.
`GET /v1/videos/{video_id}/file` streams the stored video (with range support
from Starlette/FileResponse) for the frontend player.
`DELETE /v1/videos/{video_id}` removes the stored file and metadata record.
Uploads with unknown extensions are stored under a neutral `.bin` suffix so a
video named `clip.json` can never overwrite its own metadata record.

### `POST /v1/analyses`

Synchronous analysis. Returns the full validated result envelope plus a
summary and warnings. Request body:

| Field | Required | Description |
| --- | --- | --- |
| `analysis_id` | no | Stable identifier; generated when omitted. |
| `input` | yes | One of the input forms below. |
| `calibration` | no | `{reference_px, reference_m, origin_x, origin_y}` planar scale calibration. |
| `confidence_level` | no | Confidence level for statistical intervals, default `0.95`. |
| `acceleration_significance` | no | Significance level used to confirm a bounce hypothesis, default `0.05`. |

Input forms:

```json
{"type": "csv", "csv_text": "id,source_id,timestamp_s,x_px,y_px\n..."}
```
```json
{"type": "csv", "path": "/absolute/path/to/track.csv"}
```
```json
{"type": "observations", "observations": [
  {"id": "frame-0", "source_id": "clip", "timestamp_s": 0.0,
   "coordinates": [10.0, 20.0]},
  {"id": "frame-1", "source_id": "clip", "timestamp_s": 0.1,
   "coordinates": [14.0, 19.0]}
]}
```
```json
{"type": "video", "video_id": "8d0f5f...", "bbox": [40, 50, 32, 32],
 "method": "template", "tracking": {"search_radius": 32}}
```
```json
{"type": "video", "video_id": "8d0f5f...", "method": "bright_blob",
 "region": [0.35, 0.15, 1.0, 1.0],
 "tracking": {"min_area": 50, "value_min": 195, "saturation_max": 45}}
```
```json
{"type": "video", "video_id": "8d0f5f...", "method": "motion",
 "tracking": {"max_area": 6000}}
```

Video tracking methods: `template` (OpenCV normalized cross-correlation),
`optical_flow` (sparse Lucas-Kanade with forward-backward consistency),
`bright_blob` (bright low-saturation blob in a fractional `region`; no `bbox`
needed), `motion` (promptless MOG2 background subtraction for a static camera;
no `bbox` needed), `mil` (OpenCV MIL built-in tracker; requires `bbox`),
`kcf`/`csrt` (capability-gated OpenCV contrib trackers; require `bbox` and an
OpenCV build that exposes them), and `sam2` (optional external SAM 2
installation: also supply `sam2: {checkpoint, model_config, device}`). Tracking options include
`search_radius`, `maximum_search_radius`, `minimum_match_score`, and
`on_missing` (`omit` / `interpolate` / `fail`). The bright-blob provider also
accepts `min_area`, `max_area`, `value_min`, `saturation_max`, `min_aspect`,
`max_aspect`, and `min_fill`; its score metric is
`bright_blob_fill_fraction` and its provider is `opencv_bright_blob`. The
motion provider also accepts `min_area`, `max_area`, `min_aspect`, `max_aspect`,
`min_fill`, `history`, `var_threshold`, `learning_rate`, `warmup_frames`, and
`detect_shadows`; its score metric is `motion_blob_fill_fraction` and its
provider is `opencv_mog2_motion`.

Response (`200`):

```json
{
  "analysis_id": "demo",
  "schema_version": 3,
  "warnings": ["..."],
  "summary": {"observation_count": 15, "measurements": [...], "events": [...]},
  "result": { "schema_version": 3, "analysis_id": "demo", "world_model": { } },
  "progress": {
    "stage": "complete",
    "kernel_backend": "rust",
    "observation_count": 15,
    "measurement_count": 4,
    "event_count": 1,
    "timing": {"source": "...", "dt_median_s": 0.1, "jitter_cv": 0.0, "is_uniform": true, ...},
    "tracking": {"method": "template", "time_basis": "...", "failure_status": "ok", ...}
  }
}
```

### `POST /v1/lab/analyze`

Track a user-selected box and return mode-specific science. The client normally
uploads a video with `POST /v1/videos` first, draws a box on the first frame,
then calls this endpoint.

Request body:

| Field | Required | Description |
| --- | --- | --- |
| `video_id` | yes | Uploaded video id (a confined `path` is also accepted inside `input`). |
| `bbox` | required except `particles` | `[x, y, width, height]` in video pixels (origin top-left, width/height ≥ 3). For `particles` it is an optional detection ROI; omit to analyze the full frame. |
| `mode` | no | `motion` (default), `growth`, `color`, `particles`, or `photometry`. |
| `parameters` | no | Optional detector/analysis parameters, e.g. `frame_stride`, `max_frames` (growth/color), `polarity`, `min_area`, `max_area`, `threshold_sigma`, `blur_sigma`, `background_sigma`, `max_blobs`, `min_points`, `max_missing`, `max_distance_px` (particles), `ring_margin` (photometry). |
| `mass_kg` | no | Positive object mass used for momentum; defaults to `1.0` and is recorded as assumed. |
| `pixels_per_meter` | no | Positive scale factor; converts speeds to m/s, accelerations to m/s², areas to m². |
| `calibration` | no | Alternative existing `{reference_px, reference_m, origin_x, origin_y}` scale map. |
| `input` | no | Optional object carrying `video_id`/`bbox`/`mode`/etc.; top-level fields also accepted. |

Tracking is a transparent classical region tracker (`lenslab_region_tracker`):
local template matching for rigid motion plus Lab colour-distribution foreground
segmentation for deformable/growing objects. Response (`200`):

```json
{
  "schema_version": 1,
  "result_kind": "video_lab",
  "analysis_id": "lab-clip",
  "video_id": "8d0f5f...",
  "mode": "motion",
  "source": {"filename": "clip.mp4", "width": 1280, "height": 720, "fps": 29.97, "frame_count": 247, "duration_s": 10.25},
  "selection": {"bbox": [616, 285, 76, 72]},
  "tracking": {"provider": "lenslab_region_tracker", "status": "ok", "frame_count": 247, "tracked_frame_count": 247, "coverage": 1.0, "warnings": []},
  "series": [{"id": "speed", "label": "Speed", "unit": "px/s", "points": [[0.0, 123.4], "..."]}],
  "charts": [{"id": "speed", "label": "Speed", "x_label": "time (s)", "y_label": "px/s", "series_ids": ["speed"], "markers": [1.2]}],
  "measurements": [
    {"id": "peak-speed", "label": "Peak speed", "value": 1259.56, "unit": "px/s", "uncertainty": null, "note": "…", "status": "estimated", "method": "…", "limitations": ["…"]}
  ],
  "events": [{"id": "bounce-1", "type": "bounce", "time_s": 1.23, "status": "estimated"}],
  "path": [[0.0, 654.0, 321.0]],
  "boxes": [[0.0, 654.0, 321.0, 76.0, 72.0]],
  "domain_results": {"mechanics_envelope": {}},
  "warnings": [],
  "limitations": ["…"],
  "provenance": {"module": "lenslab_pipeline.video_lab", "mode": "motion", "mass_kg": 0.45, "calibration": null}
}
```

Mode behaviour:

- `motion` returns speed/velocity/acceleration/momentum series and charts, plus
  the existing mechanics kernel envelope, bounce events, fitted gravity and
  coefficient of restitution when visible arcs exist.
- `growth` segments the selected object's foreground area and runs the
  evidence-linked biology growth domain (`growth-rate`, `doubling-time`, R²),
  plus a descriptive linear area rate; `domain_results.biology_growth` contains
  the full domain result.
- `color` returns RGB/HSV/Lab-derived colour series, ΔE from the first frame,
  brightness change and hue shift; if brightness decays exponentially with
  R² ≥ 0.85 it also reports a single-exponential brightness half-life. RGB video
  is not a calibrated spectrum and cannot identify a chemical species by itself.
- `particles` detects and links many small objects/cells/beads/star-like spots
  across the full frame (or optional ROI) using an OpenCV difference-of-Gaussians
  detector with intensity-weighted centroids and the existing Kalman + Hungarian
  multi-object tracker. Returns `tracks[]` with per-track polylines, speed
  distribution, MSD curve/fit, `particle-count`, `mean-speed`,
  `mean-drift-speed`, `diffusion-coefficient`, `anomalous-exponent`, and
  `msd-fit-r2`; `domain_results.physics_diffusion` holds the full domain result.
- `photometry` performs background-subtracted aperture photometry on the
  selected box (luminance minus surrounding annulus), returns the light curve
  series, variability, and — when ≥8 frames and variance allow — a single
  sinusoid periodicity result (`period`, `amplitude`, `periodicity-r2`,
  `domain_results.astronomy_periodicity`). Weak fits keep their low R² and
  warnings.
- `motion` also returns momentum vector series (`momentum_x`,`momentum_y`),
  translational `kinetic_energy`, `impulse` when bounces exist, and an automatic
  `oscillation-period` for pendulums/springs; when a strong sinusoid is found,
  ballistic bounce/gravity metrics are suppressed so constrained motion is not
  mislabeled as free fall.
- Sampling: long `growth`/`color` videos auto-stride to ≤300 processed frames
  by default (`frame_stride`, `max_frames` configurable); `tracking` reports
  `frame_count`, `sampled_frame_count`, `frame_stride`, and coverage. Timestamps
  remain source-clock seconds.

Errors: `422 video_lab_error` (tracking rejected the selection, invalid box or
parameters), `404 video_not_found`, `422 invalid_request`.

### `GET /v1/ecosystem`

Returns runtime availability/status for the 19 evaluated external repositories
(VGGT, COLMAP, CoTracker, SAM 2, Open3D, Warp, DUSt3R, Nerfstudio, TAPNet,
napari, PhysicsNeMo, Newton, scikit-image, trackpy, FiftyOne, GTSAM, xarray,
Zarr, CVAT), including license notes, roles and optional integration paths. See
[ECOSYSTEM.md](ECOSYSTEM.md).

### `POST /v1/pipeline`

Runs the opinionated end-to-end pipeline (auto provider selection, whole-track and per-arc measurement, derived physics estimates, JSON + report + overlay):

```json
{"analysis_id": "demo", "input": {"type": "video", "video_id": "8d0f5f...",
 "method": "auto", "region": [0.35, 0.15, 1.0, 1.0], "max_objects": 1,
 "tracking": {"max_area": 6000}},
 "calibration": {"reference_px": 100, "reference_m": 0.5, "origin_x": 0, "origin_y": 0}}
```

`max_objects` (default `1`) switches to the multi-object providers and runs the
kernel once per associated track; the response then carries `objects[]` with a
per-object envelope, arcs, and derived estimates, and `derived` becomes an
aggregate (`object_count`, summed bounce counts, `tracked_points_total`).
Multi-object association uses a constant-velocity Kalman filter per track,
Hungarian optimal assignment under a distance gate, and an optional local
colour-histogram appearance cue. Identity association remains a heuristic and
can swap identities when objects cross.

Input options also include `bbox` (for `method: mil|kcf|csrt`),
`segment_arcs` (default `true`), and `render` (default `true`). `analysis_id`
is validated and propagated into the stored envelope and result JSON. The
response includes `artifact_urls` mapping keys such as `result`, `summary`,
`track`, `overlay`, and `track-<n>` to downloadable API URLs; `paths` remains
available for server-side/CLI usage. Files are stored under
`<data dir>/pipeline/<analysis_id>/`.

```text
GET  /v1/pipeline/{analysis_id}                         full result.json
GET  /v1/pipeline/{analysis_id}/artifacts/{artifact}    artifact download
DELETE /v1/pipeline/{analysis_id}                       remove stored output
```

### Asynchronous pipeline jobs

`POST /v1/pipeline-jobs` accepts the same body as `/v1/pipeline` and returns
`202` with a job record (`kind: "pipeline"`, `status: "queued"`,
`result_url`, `artifact_urls`). Progress updates move through
`probing → probed → tracking → tracked → measuring → measured → rendering →
complete`, and are visible via:

```text
GET /v1/pipeline-jobs
GET /v1/pipeline-jobs/{job_id}
GET /v1/pipeline-jobs/{job_id}/result
GET /v1/pipeline-jobs/{job_id}/artifacts/{artifact}
DELETE /v1/pipeline-jobs/{job_id}
```

Artifacts for a job are stored under `<data dir>/pipeline/<job_id>/`. Jobs are
persisted as JSON; any job that was `queued`/`running` when the process
restarted is marked `failed` with code `interrupted`.

Response (`200`):

```json
{
  "analysis_id": "demo",
  "schema_version": 1,
  "report": {"analysis_id": "demo", "source": {}, "method": "bright_blob", "provider": "opencv_bright_blob", "derived": {}},
  "derived": {"confirmed_bounce_count": 11, "gravity_px_s2_median": 3702.2},
  "paths": {"result": "var/pipeline/demo/result.json", "summary": "...", "track": "...", "overlay": "..."},
  "artifact_urls": {"result": "/v1/pipeline/demo/artifacts/result", "summary": "...", "track": "...", "overlay": "..."},
  "limitations": ["..."]
}
```

`derived` quantities are estimates computed from the track and arc analyses, not kernel measurements; `calibration` is required for the m/s and m/s² values.

### `POST /v1/analysis-jobs`

Asynchronous variant of `/v1/analyses`; same request body. Returns `202` with a
job record (`id`, `status: "queued"`, `result_url`). The worker runs in a
background thread and records progress, warnings, result, or error.

### `GET /v1/analysis-jobs` and `GET /v1/analysis-jobs/{job_id}`

List recent jobs (default limit 50, max 200, optional `offset`, `status`, and
`kind` query parameters) or fetch one job record. `DELETE /v1/analysis-jobs/{job_id}`
removes a terminal job; `409 job_running` is returned while queued/running.

```json
{
  "schema_version": 1,
  "id": "job-id",
  "status": "succeeded",
  "created_at": 1766160000.0,
  "updated_at": 1766160001.2,
  "request": { },
  "progress": { },
  "result": { "schema_version": 3, "...": "..." },
  "error": null,
  "warnings": [],
  "result_url": "/v1/analysis-jobs/job-id/result"
}
```

Statuses: `queued`, `running`, `succeeded`, `failed`. Jobs persisted as
`queued`/`running` when the process restarts are marked `failed` with code
`interrupted`. Job records are written atomically to `LENSLAB_JOBS_DIR`.

### `GET /v1/analysis-jobs/{job_id}/result`

Returns the result envelope when the job has succeeded; `409` with
`result_not_ready` otherwise.

### `POST /v1/world-view`

Projects a result envelope into an inspectable world-state view: ordered
segments split around event windows, event hypotheses grouped by type with all
candidates retained, and measurement/event/relationship evidence links.

```json
{"result": { "schema_version": 3, "analysis_id": "demo", "world_model": { } }}
```

The body may also be the envelope itself. Response (`schema_version: 1`):

```json
{
  "analysis_id": "demo",
  "segments": [
    {"kind": "observation_segment", "start_time_s": 0.0, "end_time_s": 0.6,
     "observation_ids": ["frame-0", "..."], "event_ids": ["bounce-1"]},
    {"kind": "event_window", "event_id": "bounce-1", "event_type": "bounce",
     "start_time_s": 0.7, "end_time_s": 0.8, "event_status": "confirmed",
     "observation_ids": ["frame-7", "frame-8"]}
  ],
  "hypothesis_groups": [
    {"event_type": "bounce", "candidate_count": 1, "candidates": [ ]}
  ],
  "evidence_links": [
    {"claim_kind": "measurement", "claim_id": "trajectory-velocity-fit",
     "evidence_ids": ["frame-0", "..."], "status": "estimated"}
  ],
  "counts": {"observations": 15, "entities": 2, "measurements": 4,
             "events": 1, "relationships": 1}
}
```

### `GET /v1/analysis-jobs/{job_id}/world-view`

Same view for a completed job; `409 result_not_ready` otherwise.

### `GET /v1/analysis-jobs/{job_id}/evidence/{evidence_id}`

Returns the observation or calibration record for `evidence_id` plus every
measurement, event hypothesis, and relationship that cites it:

```json
{"evidence_id": "frame-7", "observation": { }, "calibration": null,
 "measurements": [ ], "events": [ ], "relationships": [ ]}
```

### Channel alignment (`align_channel`)

Any analysis request may include an optional timestamped sensor channel to be
aligned to the track's observation times:

```json
{"align_channel": {"name": "accelerometer",
  "series": [{"timestamp_s": 0.0, "value": 9.81}, {"timestamp_s": 0.1, "value": 9.79}],
  "max_skew_s": 0.05}}
```

Each track timestamp is matched to its nearest series sample within `max_skew_s`
by default. Set `"interpolation": "linear"` for bracketing interpolation (with
`alignment_uncertainty_s` = half median source interval) and/or
`"clock_offset_s"` to add a clock correction to series timestamps. The response
result gains a `channel_alignment` object with matched pairs,
`matched_samples`, `unmatched_*` counts, `median_skew_s`, `skew_rms_s`,
`interpolation`, `clock_offset_s`, `alignment_uncertainty_s`,
`source_interval_median_s`, and warnings (for example when no samples match,
skew RMS exceeds half the tolerance, or interpolation uncertainty exceeds the
tolerance). `POST /v1/channels/align` accepts the same `channel`/`align_channel`
spec plus a result envelope or `analysis_id` and returns the alignment directly.
Alignment is temporal only; LensLab does not claim the channels measure the same
phenomenon.

### Cross-modal fusion: `POST /v1/channels/fuse`

Request body:

```json
{
  "analysis_id": "world-id",
  "channel": {"type": "audio", "audio_id": "...", "window_s": 0.02},
  "tolerance_s": 0.1,
  "estimate_offset": false,
  "max_abs_offset_s": 0.25,
  "offset_step_s": 0.01
}
```

`channel` may instead be `{"series": [{"timestamp_s": 0, "value": ...}, ...],
"name": "...", "unit": "..."}`. Parameters may be top-level or under
`parameters`: `max_skew_s`, `tolerance_s`, `onset_threshold_fraction`,
`min_onset_separation_s`, `min_prominence_fraction`, `interpolation`,
`clock_offset_s`, `estimate_offset`, `max_abs_offset_s`, `offset_step_s`.
Response (`report_kind: "cross_modal_fusion"`) contains `channel` (including
source provenance/unit), `alignment`, `clock_offset_search`, `onsets`,
`event_associations` (corroborated / unsupported / ambiguous, matched onsets,
fused event time and combined half-width), `conflicts`, `warnings`, `summary`,
`assumptions`, and `limitations`. Conflicts and unmatched evidence are never
concealed. See [CROSS_MODAL.md](CROSS_MODAL.md).

## Result semantics callers must respect

- `status: "indeterminate"` measurements always have `value: null`; do not
  render them as zero or guess.
- `uncertainty` is an interval half-width vector (`null` when
  `uncertainty_status.status` is `not_quantified`). Quantified intervals cover
  statistical scatter under the stated assumptions only.
- `event_status` is `confirmed`, `provisional`, or `indeterminate`. Event
  `confidence` is `null` unless an explicit calibrated basis was supplied; it
  must not be presented as a probability.
- Perception scores are provider diagnostics with explicit `metric` and
  `provider`; they are not probabilities or physical uncertainty.
- All numeric measurements include units, coordinate frame, method, evidence
  references, and limitations.

## World-state store, revisions, and corrections

Every synchronous `/v1/analyses` request and completed `/v1/analysis-jobs`
analysis is automatically persisted as revision `0` in the SQLite world store
under `LENSLAB_DATA_DIR` (set `"persist_world": false` to opt out). Original
revisions are immutable; corrections create a new revision and preserve the
old evidence.

```text
POST   /v1/worlds                                  import a v3 envelope as revision 0
GET    /v1/worlds?limit=&offset=                   list stored worlds
GET    /v1/worlds/{analysis_id}                    latest revision + result + metadata
DELETE /v1/worlds/{analysis_id}                    delete world and all revisions
GET    /v1/worlds/{analysis_id}/revisions          revision history (metadata/changes)
GET    /v1/worlds/{analysis_id}/revisions/{n}      immutable result at revision n
POST   /v1/worlds/{analysis_id}/corrections        create corrected revision
POST   /v1/worlds/{analysis_id}/query              filter observations/claims/evidence
GET    /v1/worlds/{analysis_id}/graph?revision=    typed world property graph
GET    /v1/worlds/{analysis_id}/entities           world entities + catalog links
POST   /v1/worlds/{analysis_id}/entities/resolve   link world entities to canonical catalog IDs
GET    /v1/worlds/{analysis_id}/uncertainty-budget first-order error budget (query params = uncertainty inputs)
GET    /v1/worlds/{analysis_id}/advice             active-observation advice
POST   /v1/entities / GET /v1/entities             cross-world entity catalog
POST   /v1/entities/resolve                        resolve canonical ID / alias / normalized alias
GET|PATCH|DELETE /v1/entities/{canonical_id}       entity CRUD + aliases
```

Store schema version 2 (idempotent migrations; current version reported as
`store_schema_version` on `GET /v1/worlds`) adds canonical entities, aliases,
and world-to-catalog links. See [WORLD_STATE.md](WORLD_STATE.md).

Correction kinds also include competing hypotheses: `add_hypothesis` (with a
`hypothesis` object containing `event_type`, `start_time_s`, `end_time_s`,
`participant_entity_ids`, `evidence_observation_ids`, optional confidence and
uncertainty), `update_hypothesis`, and `remove_hypothesis`. Prior revisions
remain intact.

Correction bodies support:

```json
{"kind": "observation_correction", "observation_id": "frame-7", "coordinates": [320.5, 210.0], "timestamp_s": 0.7}
```
```json
{"kind": "observation_correction", "updates": [{"id": "frame-7", "coordinates": [320.5, 210.0]}], "remove_ids": ["frame-8"]}
```
```json
{"kind": "calibration_update", "calibration": {"reference_px": 100, "reference_m": 0.5, "origin_x": 0, "origin_y": 0}}
```
```json
{"kind": "calibration_update", "calibration": null}
```
```json
{"kind": "entity_update", "entity_id": "track-1", "label": "Ball", "entity_type": "tracked_object"}
```
```json
{"kind": "recompute", "confidence_level": 0.9, "acceleration_significance": 0.05}
```

Observation/calibration/recompute corrections feed the corrected observations
through the measurement kernel and return a new validated v3 envelope plus
`revision`, `parent_revision`, and a `changes` audit list. `persist_world`
metadata stores the original image-space observations, calibration, confidence
settings, warnings, and kernel backend so calibrated envelopes can always be
recomputed without double-transforming coordinates. A correction response is a
revision record: `{schema_version: 1, analysis_id, revision, parent_revision,
reason, changes, metadata, result}`.

Query bodies accept optional filters: `time_range`, `observation_ids`,
`measurement_ids`, `quantities`, `statuses`, `event_statuses`, `event_types`,
`event_ids`, `relationship_predicates`, `evidence_ids`, and optional
`revision`. The response returns matching observations, measurements, events,
relationships, evidence links, and supporting observation IDs.

## Scientific domain modules

```text
GET  /v1/domains                                  list domains/operations/columns
GET  /v1/domains/{domain}                         one domain specification
POST /v1/domains/{domain}/{operation}             analyze CSV or series -> domain result v1
```

Domains: `chemistry` (`spectrum`, `calibration`), `biology` (`growth`,
`michaelis_menten`), `physics` (`decay`, `oscillation`), `astronomy`
(`periodicity`), `materials` (`stress_strain`), `earth` (`seasonal_trend`),
`neuroscience` (`spike_rate`), and `mechanics` (served by the video
`/v1/analyses` and `/v1/pipeline` endpoints). Request body:

```json
{"analysis_id": "uvvis-1",
 "input": {"type": "csv", "csv_text": "wavelength_nm,absorbance\n400,0.1\n..."},
 "parameters": {"baseline_correction": "none", "min_prominence_fraction": 0.05}}
```

Input may be `{"type":"csv","csv_text":...}`, `{"type":"csv","path":...}`
(confined to allowed roots), or `{"type":"series","x":[...],"y":[...]}`.
Results follow the evidence-linked domain contract documented in
[DOMAINS.md](DOMAINS.md) (`schema_version: 1`, `result_kind: "domain_analysis"`).
Errors: `domain_not_found`/`operation_not_found` (404), `domain_error` (422).

### `POST /v1/uncertainties/propagate`

Payload accepts `{result: <v3 envelope>}`, an envelope directly, or
`{analysis_id: "..."}`, plus uncertainty parameters either top-level or under
`uncertainty`: `calibration_relative_uncertainty` (1-sigma relative scale),
`timing_uncertainty_s`, `tracking_position_uncertainty`,
`tracking_correlation_time_s` (AR(1) correlation time), and `confidence_level`
(default 0.95). Returns `report_kind: "error_budget"` per-measurement
statistical, calibration, timing, and correlated-tracking components combined
in quadrature with explicit assumptions/limitations. Invalid inputs return
`422 uncertainty_error`.

### `POST /v1/models/compare`

Payload: `{analysis_id?, input: <series/csv>, parameters?: {min_period,
max_period, frequency_grid, x_column, y_column}}`. Fits linear, quadratic,
exponential, power-law, and sinusoid candidates and returns per-model
parameters, SSE/RMSE/MAE/R², residual series/summary, worst residual,
assumptions, limitations, AIC/AICc/BIC, weights, `ranking`, `best_model`,
`plausible_models`, and warnings. Errors: `422 model_selection_error`; CSV paths
are subject to path confinement.

### Experiment planning: `POST /v1/experiments/plan` and `/v1/experiments/validate`

`/v1/experiments/plan` dispatches by payload:

- Parameter estimation: `{mode: "parameter_estimation", model: "linear"|"quadratic",
  existing_x: [...], candidate_x? or lower/upper, budget, objective: "D"|"A"|"c",
  target_parameter: "intercept"|"slope"|"curvature", noise_sigma}` → Fisher
  information greedy design with D-/A-/c-optimal criteria via Sherman-Morrison
  updates, variance metrics before/after, assumptions, limitations.
- Model discrimination: `{mode: "model_discrimination", input or x/y,
  model_a, model_b, candidate_x?, budget}` → candidate observations ranked by
  standardized separation of the two fitted models.
- Uncertainty drivers: supply a result envelope, `world_model`, or `analysis_id`
  plus error-budget inputs → ranked variance shares per component with suggested
  actions.

`/v1/experiments/validate` accepts `{model, trials, budget, seed, noise_sigma}`
and returns prospective planned-vs-random validation with checks and
limitations. Errors: `422 experiment_planning_error` /
`experiment_validation_error`.

## Active-observation advice

`POST /v1/advice` accepts `{result: <v3 envelope>}`, an envelope directly, or
`{analysis_id: "..."}` (from the world store). The response reports quality
diagnostics, evidence gaps, and prioritized recommendations with transparent
`expected_information_gain` heuristics, missing evidence, and related claim
IDs. These are planning aids, not calibrated probabilities or conclusions.
Pipeline responses/results also include an `advice` object.

## Audio observation channel

An uncompressed PCM WAV channel can be uploaded and aligned to a track as a
second observation modality:

```text
POST   /v1/audio                                   multipart upload (<audio_id>)
GET    /v1/audio?limit=&offset=                    list audio channels
GET    /v1/audio/{audio_id}                        metadata
GET    /v1/audio/{audio_id}/envelope?window_s=&hop_s=&max_points=
DELETE /v1/audio/{audio_id}
```

Use it in any analysis request with:

```json
{"align_channel": {"type": "audio", "audio_id": "...", "window_s": 0.02, "hop_s": 0.02, "max_skew_s": 0.05}}
```

The envelope is normalized linear RMS amplitude per window with window-center
timestamps. `result.channel_alignment` includes the same matched-pair/skew
diagnostics plus `source` metadata (including unit/provenance),
`interpolation`, `clock_offset_s`, `alignment_uncertainty_s`, and descriptive
`motion_correlation` (Pearson r against track speed and vertical velocity).
Correlation is descriptive only and does not establish physical coupling. Use
`POST /v1/channels/fuse` to detect channel onsets and compare them with event
hypotheses; see [CROSS_MODAL.md](CROSS_MODAL.md).

## Camera-motion compensation

The MOG2 motion providers accept `tracking: {"compensate_camera": true,
"camera_motion_min_response": 0.1}` (or `--compensate-camera` in
`lenslab-track`). A phase-correlation translation estimate is applied before
background subtraction for small camera pans; rotation, zoom, and parallax are
not corrected, invalid borders are masked, and coordinates are reported in the
stabilized first-frame image plane with a warning.
### Video Lab context and evidence projection

- `POST /v1/lab/jobs` / `GET /v1/lab/jobs/{id}` / `GET /v1/lab/jobs/{id}/result` — asynchronous Video Lab analysis with progress stages (`tracking`, `inferring`, `estimating_context`, `complete`). Supports `start_time_s` (selection frame), `processing_max_dim`, `stop_after_missing_s` and `max_frames` parameters.
- `POST /v1/lab/context` — advisory observation context/estimates (local heuristics plus optional OpenAI-compatible vision provider). Estimates are labelled `estimate_not_measurement`. Context uses temporal foreground segmentation (not per-frame blob counts) to distinguish one compact moving object / periodic oscillator from a particle field; returns `candidates`, `requires_confirmation` and `suggested_operation` (e.g. `oscillation` for pendulum-like motion).
- `POST /v1/evidence/project` — project a v3 envelope, domain analysis or Video Lab result into `lenslab.common_evidence.v1`.

### Optional vision provider (OpenRouter and other OpenAI-compatible APIs)

The optional provider is called with up to three JPEG frames. Local temporal heuristics always run first; the model response is merged as the primary suggestion when it returns a valid mode, and the local result is kept as a second-opinion candidate. Models are tried in a fallback chain (primary first, then fallbacks) within a shared wall-clock budget. Rate limits, upstream errors, timeouts, and malformed responses advance to the next model; if every model fails, LensLab falls back to local heuristics and records a warning. `context.vision_attempts` and `context.vision_fallback_used` record which models were attempted.

```bash
export LENSLAB_VISION_API_URL="https://openrouter.ai/api/v1/chat/completions"
export LENSLAB_VISION_API_KEY="sk-or-v1-..."
export LENSLAB_VISION_MODEL="google/gemma-4-26b-a4b-it:free"
# Optional explicit fallback chain (comma-separated). When unset and the URL is
# openrouter.ai, the built-in chain below is used:
#   LENSLAB_VISION_FALLBACK_MODELS="perplexity/pplx-decider-flash-v1.3:free,perplexity/pplx-decider-v1.3:free,nvidia/nemotron-3.5-super-vl:free,nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free"
export LENSLAB_VISION_TIMEOUT_S="20"          # per-attempt timeout (default 20)
export LENSLAB_VISION_TOTAL_TIMEOUT_S="25"    # shared fallback budget (default 25)
export LENSLAB_VISION_JSON_MODE="1"           # default 1; adds response_format={"type":"json_object"} for chat models
export LENSLAB_VISION_MAX_TOKENS="800"        # default 800
# optional OpenRouter reasoning control for reasoning models:
export LENSLAB_VISION_REASONING_EFFORT="none" # "none"/"off" disables; "minimal"/"low"/... sets effort
# optional override for the Decisions API endpoint (default derived from *API_URL):
# export LENSLAB_VISION_DECISIONS_URL="https://openrouter.ai/api/v1/decisions"
# optional OpenRouter attribution headers:
export LENSLAB_VISION_APP_URL="http://localhost:3000"
export LENSLAB_VISION_APP_TITLE="LensLab"
```

OpenRouter models fall into two endpoint families:

- **Chat vision models** (`/api/v1/chat/completions`): `google/gemma-4-26b-a4b-it:free` (default; fast mixture-of-experts, reasoning off by default), `google/gemma-4-31b-it:free` (denser, likely slower), `nvidia/nemotron-3.5-super-vl:free` (image/video), and `nvidia/nemotron-3-nano-omni-30b-a3b-reasoning:free` (image/video; reasoning is on by default, so LensLab disables it automatically for this model to keep latency down).
- **Decision models** (`/api/v1/decisions`): `perplexity/pplx-decider-flash-v1.3:free` and `perplexity/pplx-decider-v1.3:free`. These expose `output_modalities=["decisions"]`, not chat completions, so LensLab calls them through the typed Decisions API with `choice` questions for `suggested_mode` and `content_type`. They return calibrated choice probabilities quickly (~0.5–0.9 s live) and work well as fast fallbacks when chat providers are throttled. The provider label is `openrouter_decisions:<model>`.

Embedding-only models such as `nvidia/nemotron-3.5-embed-1b:free` and `nvidia/nemotron-3.5-embed-8b:free` (`output_modalities=["embeddings"]`, `/api/v1/embeddings`) cannot classify observations; they are excluded from the default chain and, if explicitly configured, are skipped with an attempt error rather than called as chat models.

Avoid `openrouter/free` for classification because it routes randomly across free models. Free-model availability and rate limits change; check `GET https://openrouter.ai/api/v1/models` for current `:free` models with `image` in `architecture.input_modalities` and the right `output_modalities`. The provider is labelled in `context.provider` and `context.classification_source`; estimates remain `estimate_not_measurement` and never become physics parameters automatically.

### Scientific graphs (CPU-computed, AI-selected recipe families)

The optional vision model only chooses a **graph profile** and a subset of recipe IDs from a fixed catalog (for chat models: `graph_profile` + `suggested_graphs`; for Decisions API models: a typed `graph_profile` choice question). Unknown recipe IDs are dropped. If the model is unavailable or returns nothing valid, local heuristics map the observation type to a profile. **The AI does not compute graph values** — every numeric point is computed deterministically on the CPU by `lenslab_graphs.build_video_lab_graphs` from the tracked series, path and domain models (`computed_by: "lenslab_graphs"`, `algorithm_version: "lenslab_graphs.v1"`).

Graph profiles and recipes:

- `newtonian_mechanics` — `position_time` (x–t, y–t), `velocity_time` (v–t), `acceleration_time` (a–t), `velocity_vs_s` (v–s, signed dominant-axis displacement), `acceleration_vs_s` (a–s), `speed_vs_path` (v–s path length), `acceleration_vs_path` (a–s path length), `phase_portrait` (v vs position), `specific_kinetic_energy_time` (½v²–t, mass-independent), `energy_time` (E_k–t, requires user mass), `momentum_time` (p–t, requires user mass), `kinematics_fit_residuals` (y(t) residuals of per-arc ballistic fits). Per-arc quadratic y(t) and linear v_y(t) fit overlays are drawn on position/velocity/acceleration graphs; notes report the R²-weighted median free-flight acceleration, median R² and sign convention.
- `oscillator_mechanics` — the Newtonian kinematic set plus `oscillation_fit` (measured coordinate + harmonic sinusoid overlay at the detected period).
- `growth_biology` — `growth_curve` (area–time + exponential fit), `growth_rate_time` (dA/dt), `log_growth_time` (ln A–t + fit), `size_time`, `area_time`, `colour_time`.
- `colour_chemistry` — `colour_channels_time` (RGB–t), `colour_delta_e_time` (ΔE–t), `chromaticity_ab` (Lab a*–b* trajectory), `brightness_time`.
- `particle_tracking` — `msd_loglog` (log–log MSD + power-law fit), `particle_tracks_xy`, `speed_distribution` (histogram), `particle_count_time`.
- `photometry_astronomy` — `light_curve` (+ sinusoid fit), `normalized_light_curve`, `raw_background_time`, `period_folded_light_curve` (scatter, when a period is resolved).
- `generic_observation` — safe fallback (`position_time`).

`POST /v1/lab/context` returns `graph_profile`, `suggested_graphs`, `graph_selection_source` and `graph_rationale`. Video Lab results (`/v1/lab/analyze`, `/v1/lab/jobs/{id}/result`) include `graphs[]` and `graph_selection`. Graphs with missing prerequisites (for example `energy_time`/`momentum_time` when mass was not supplied) are included with `status: "indeterminate"` and an explicit note rather than fabricated values; they are never silently promoted to measurements. Domain analysis results (`POST /v1/domains/{domain}/{operation}`) also include `graphs` (`domain_series` input observations plus a model fit overlay where the domain model parameters allow, and an `ln(y)` companion for exponential growth/decay).

Each graph object has `recipe_id`, `title`, `short_label`, `profile`, `kind` (`line`/`scatter`/`histogram`), `x_label`/`x_unit`/`y_label`/`y_unit`, `x_scale`/`y_scale` (`linear`/`log`), `series[]` (`id`, `label`, `unit`, `role: data|fit`, `points: [[x, y], ...]`), `markers[]`, `status`, `notes[]`, `limitations[]`, `selected_by`, `recommended` and provenance fields.

#### Newtonian kinematics accuracy (`lenslab_kinematics.py`)

Motion results include `motion_model`: `arc_fits[]` (per free-flight segment: window, signed/abs fitted `acceleration_y`, `r_squared_y`, `r_squared_x`, `velocity_x_mean`, `residual_rms`, `residual_points`, dense `position_fit_points`/`velocity_fit_points`, `fit_credible`), `gravity_fit` (R²-weighted median over credible arcs with R² ≥ 0.85), `restitution_fit` (from fitted pre/post impact vertical speeds of consecutive credible arcs), `bounce_times_s`, `smoothing` and `outlier_cleaning`.

- Derivatives use time-aware **segmented local quadratic (Savitzky-Golay-like) fits** with separate velocity/acceleration windows; windows are clamped at detected impact times so a bounce velocity jump is not smeared across the impact.
- Isolated tracker spikes (e.g. template matching jumping to a shadow/floor edge for one frame) are repaired by a Hampel rolling-median check before fitting; repaired count/indices are recorded.
- Impact candidates combine smoothed vertical trajectory maxima with the kernel arc hypotheses; community bounce/gravity interpretations are suppressed when a dominant sinusoid identifies oscillatory motion.
- Gravity measurement (`gravity`) and restitution (`restitution`) use the per-arc ballistic fits when credible arcs exist (`method: per_arc_ballistic_quadratic_fit_r2_weighted_median`) and fall back to the kernel estimates otherwise. Image y increases downward, so signed `acceleration_y` is positive downward; reported gravity is the magnitude.

For growth video results, `growth_model` may contain a logistic S-curve fit (`K`, `r`, inflection time, max growth rate, R², residual RMS, dense fit/rate curves) computed with optional SciPy; the exponential log-linear fit is retained for compatibility and both R² values are reported. The `growth_curve` graph overlays the better model (logistic when it improves R² by >0.02), and `growth_rate_time` overlays the logistic dA/dt = r·A(1−A/K) curve.

### 3D world reconstruction (optional existing projects; honest CPU fallback)

Video Lab motion results include `world3d` (and `GET /v1/ecosystem` exposes `world3d` capabilities). The heavy lifting is delegated to existing projects through adapters; LensLab does not bundle or auto-download weights:

- **LingBot-Map** (`https://github.com/Robbyant/lingbot-map`, Apache-2.0; also supports LingBot-Map 2.0): streaming feed-forward 3D reconstruction. Set `LENSLAB_3D_BACKEND=lingbot-map`, `LINGBOT_MAP_PYTHON` (the LingBot-Map environment), `LINGBOT_MAP_MODEL` (checkpoint path), and optionally `LINGBOT_MAP_REPO`. LensLab runs `tools/lingbot_map_runner.py` (headless adapter) which performs inference inside that environment and returns camera poses/intrinsics, sampled world points, point cloud colors and per-observation world points to `result.json`. Optional tuning: `LENSLAB_3D_LINGBOT_FPS` (default 2), `LENSLAB_3D_LINGBOT_MAX_FRAMES` (default 24), `LENSLAB_3D_LINGBOT_MODE` (`streaming`/`windowed`), `LENSLAB_3D_LINGBOT_USE_SDPA` (default on), `LENSLAB_3D_LINGBOT_DEVICE`.
- **External command adapters** for VGGT, DUSt3R, MASt3R, CUT3R, Map2SLAM, COLMAP or custom pipelines: set `LENSLAB_3D_BACKEND` (e.g. `vggt`, `dust3r`, `mast3r`, `cut3r`, `map2slam`, `colmap`, `external`) and `LENSLAB_3D_COMMAND` with `{video}`, `{output_dir}` and `{observations}` placeholders. The command must write `{output_dir}/result.json` with keys: `camera.poses` (`[{frame_index, timestamp_s, position: [x,y,z], rotation_w2c}]`), `point_cloud` (`{points: [[x,y,z],...], colors: [[r,g,b],...]}`), `observations` (`[{timestamp_s, position: [x,y,z]|null, status, confidence}]`), and optional `world_frame`, `accuracy`, `warnings`, `limitations`, `status`, `provenance`.
- **Built-in monocular depth prior** (`midas_depth_cpu`, preferred for static-camera clips when available): integrates Intel ISL's **MiDaS v2.1 Small** ONNX model through OpenCV DNN (`lenslab_depth.py`, no PyTorch/GPU needed, MIT model export). Put the 32 MB model at `var/models/midas_v21_small.onnx` (or `LENSLAB_DEPTH_MODEL`), or run `PYTHON=/path/to/python python tools/download_depth_model.py`. Inference is ~0.15–0.3 s/frame on CPU. For a static camera it takes the temporal median of depth/colour over keyframes, lifts a textured grid surface (`world3d.surface` with `rows`, `cols`, `points`, `colors`) to 3D for solid-shaded rendering, and lifts every tracked pixel to 3D via per-keyframe depth maps. Output is explicitly `status: "depth_estimated"`, `depth_status: "monocular_relative_depth_prior"`, `scale_calibrated: false` — relative 3D shape/order, never metric depth. Disable with `LENSLAB_DEPTH_ENABLED=0`; tune with `LENSLAB_DEPTH_KEYFRAMES` (default 6), `LENSLAB_DEPTH_MAX_DIM` (default 512), `LENSLAB_DEPTH_INPUT_SIZE` (default 256), `LENSLAB_DEPTH_SWAP_RB`.
- **Built-in OpenCV SfM fallback** (`opencv_sfm`; also used when the depth model is absent): fast ORB feature matching + essential-matrix pose chain + sparse triangulation. For moving-camera scenes it produces camera poses, a sparse point cloud and object depth estimated from nearby triangulated scene points. For static or degenerate cameras without a depth model it returns `status: "static_camera_bearing_only"` with an explicit fronto-parallel z=1 bearing projection and limitations. Monocular reconstructions remain `scale_calibrated: false` unless externally calibrated and never silently alter 2D measurement units.

Environment: `LENSLAB_3D_ENABLED` (default `1`), `LENSLAB_3D_BACKEND` (`auto` default), `LENSLAB_3D_TIMEOUT_S` (default 20), `LENSLAB_3D_FALLBACK_OPENCV` (default `1` when a configured external backend fails), `LENSLAB_3D_KEYFRAMES` (default 10), `LENSLAB_3D_MAX_DIM` (default 360), `LENSLAB_3D_ALL_MODES` (default off; 3D runs for `motion` by default). `world3d` fields: `provider`, `status` (`reconstructed`, `sparse_scene_only`, `static_camera_bearing_only`, `unavailable`, `failed`, `disabled`), `world_frame` (scale/units/scale_calibrated/depth_recoverable/note), `camera` (poses, trajectory, intrinsics), `point_cloud`, `object_trajectory`, `accuracy`, `warnings`, `limitations`, `provenance`, `timing_s`, plus `requested_provider`/`fallback_used`/`provider_error` when a fallback occurred.

### Knowledge substrate: derivation DAGs and scientific claims

Completed Video Lab and domain analyses are persisted automatically in `<LENSLAB_DATA_DIR>/knowledge.sqlite3` as canonical records containing `common_evidence`, a versioned derivation DAG and compiled scientific claims. Every DAG node records inputs, operation, algorithm version, parameters/config, outputs, software version, uncertainty transform and validation. Claims carry statement, evidence IDs, measurement/model IDs, derivation node IDs, assumptions, alternatives, falsifiers, validation checks, uncertainty semantics and status (`supported_under_assumptions`, `provisional`, `indeterminate`); support under assumptions is explicitly not proof of mechanism.

```text
POST   /v1/knowledge/records                       save a supported result (auto on analysis)
GET    /v1/knowledge/records?domain=&source_kind=  list persisted records
GET    /v1/knowledge/records/{analysis_id}         full evidence + derivation + claims
DELETE /v1/knowledge/records/{analysis_id}         delete record
GET    /v1/knowledge/records/{analysis_id}/derivation
GET    /v1/knowledge/records/{analysis_id}/derivation/nodes/{node_id}
POST   /v1/knowledge/records/{analysis_id}/invalidate   {"node_id": "..."} downstream impact
GET    /v1/claims?analysis_id=&domain=&status=&challenged=
GET    /v1/claims/{claim_id}
POST   /v1/claims/{claim_id}/challenges            {"reason": "...", "actor": "..."}
```

Evidence validation is strict: measurements/models/events/claims must cite resolvable observations; a missing reference is rejected rather than replaced with a default or first observation. Unknown parameter-origin labels are rejected rather than silently mapped to `unidentifiable`. Invalidation marks downstream claims `recomputation_required` instead of pretending they are still current.
