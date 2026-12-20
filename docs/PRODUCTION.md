# LensLab Production Operations Guide

This guide covers deploying the LensLab backend (API, jobs, pipeline, storage,
and perception providers) for a separate frontend client. The measurement
kernel and API are production-oriented for a **single-node** deployment; the
in-process job queue and local filesystem are intentional boundaries, not
hidden claims of distributed scale.

## Deployment topology

```text
Frontend / API client
        │  HTTPS + X-API-Key (optional)
        ▼
Reverse proxy / load balancer (TLS termination)
        ▼
lenslab-api (FastAPI/uvicorn, one process)
   ├── lenslab_video  (OpenCV perception providers, CPU)
   ├── lenslab-kernel (Rust binary subprocess, deterministic measurement)
   ├── lenslab_pipeline (end-to-end orchestration + overlay)
   └── filesystem storage under LENSLAB_DATA_DIR:
         videos/     uploaded videos + JSON metadata
         jobs/       durable job records + scratch dirs
         pipeline/   result.json, summary.txt, track*.csv, overlay.mp4
         audio/      uploaded WAV channels + metadata
         worlds.sqlite3  immutable world-state revisions and corrections
         scratch/    per-analysis temporary directories
```

Rules for production:

1. Run **one uvicorn worker per data directory** (or share a POSIX volume and
   accept that job records are process-local in memory once loaded). The
   `JobStore` is thread-safe within a process and file-backed across restarts,
   but it is not a multi-writer distributed queue.
2. Put `LENSLAB_DATA_DIR` on persistent storage; mount it as `/app/var` in the
   provided Docker image. Back it up if analyses/artifacts must be retained.
3. Terminate TLS at a reverse proxy. Keep the API key and CORS configuration in
   environment variables/secrets, never in the repository.
4. The container runs as non-root user `lenslab` (UID 10001) and has a
   `HEALTHCHECK` against `/readyz`.

## Environment variables

| Variable | Default | Notes |
| --- | --- | --- |
| `LENSLAB_HOST` / `LENSLAB_PORT` | `0.0.0.0` / `8000` | Bind address for `lenslab-api`. |
| `LENSLAB_DATA_DIR` | `<repo>/var` | Uploads, jobs, pipeline artifacts, scratch. |
| `LENSLAB_JOBS_DIR` | `<data dir>/jobs` | Durable job JSON records. |
| `LENSLAB_KERNEL_BIN` | auto-detected | Path to `lenslab-kernel`; the image puts it on `PATH`. |
| `LENSLAB_API_KEY` | unset | Protects all `/v1/*` routes. Clients send `X-API-Key` or `Authorization: Bearer`. |
| `LENSLAB_CORS_ORIGINS` | `*` | Comma-separated frontend origins; set `""` to disable browser CORS. |
| `LENSLAB_ALLOWED_INPUT_ROOTS` | repo + data dir | `os.pathsep`-separated extra roots for `input.path`. Avoid exposing broad host paths. |
| `LENSLAB_MAX_VIDEO_BYTES` | `536870912` | Upload cap (512 MiB). |
| `LENSLAB_MAX_REQUEST_BYTES` | `16777216` | JSON body cap on non-upload routes (16 MiB). |
| `LENSLAB_MAX_AUDIO_BYTES` | `134217728` | WAV audio upload cap (128 MiB). |
| `LENSLAB_KERNEL_TIMEOUT_S` | `120` | Kernel subprocess timeout. |
| `LENSLAB_WORLD_DB` | `<data dir>/worlds.sqlite3` | SQLite world-state/revision catalog. |

## API integration contract (for the frontend team)

Recommended frontend flow:

1. `POST /v1/videos` (multipart `file`) -> `video_id`, metadata. Render
   `GET /v1/videos/{id}/file` for playback; `GET /v1/videos` lists uploads;
   `DELETE /v1/videos/{id}` removes them.
2. For long clips, `POST /v1/pipeline-jobs` with
   `input: {type: "video", video_id, method: "auto"|"bright_blob"|"motion"|"mil"|..., region, bbox, max_objects, tracking}`,
   optional `calibration`, `render`, `segment_arcs`.
3. Poll `GET /v1/pipeline-jobs/{job_id}`; show `progress.stage` and
   `progress.track_index/track_count`; handle `failed` with `error`.
4. On success, fetch `GET /v1/pipeline-jobs/{job_id}/result` or the
   `artifact_urls` map (`result`, `summary`, `track`, `overlay`, `track-<n>`).
5. For low-latency tracked input, use `POST /v1/analyses` or
   `POST /v1/analysis-jobs` and consume the versioned v3 result envelope,
   `/v1/world-view`, and `/v1/analysis-jobs/{job_id}/evidence/{evidence_id}`.

Artifacts and `input.path` are server-side; **never** treat returned `paths` as
browser URLs. Use `artifact_urls` (or construct `/v1/pipeline/{analysis_id}/...`
URLs from the documented routes). All errors use the JSON envelope
`{"error": {"code", "message", "details"?}}`; every response carries
`X-Request-ID`/`X-Correlation-ID` and security headers.

## Security checklist

- [ ] Set `LENSLAB_API_KEY` for any non-local deployment; rotate as a secret.
- [ ] Set `LENSLAB_CORS_ORIGINS` to the exact frontend origins (not `*`) in
      production, and serve over HTTPS.
- [ ] Keep `LENSLAB_ALLOWED_INPUT_ROOTS` narrow. HTTP callers cannot read
      `/etc`, `/proc`, home directories, or symlink escapes.
- [ ] Keep `analysis_id` and `video_id` opaque/validated; the API rejects `..`,
      slashes, and overly long identifiers.
- [ ] Set upload/request size caps appropriate for the deployment.
- [ ] Restrict `/metrics`, `/health`, `/readyz`, and `/openapi.json` at the
      proxy if they should not be public.
- [ ] Run the container as the provided non-root user and mount storage with
      least privilege.
- [ ] Treat uploaded media as untrusted input: OpenCV decodes it, so keep
      OpenCV/ffmpeg dependencies patched and run with resource limits
      (CPU/memory/timeouts) appropriate to the host.

## Reliability and operations

- **Observability:** use `X-Request-ID` in reverse-proxy logs; `/metrics`
  exposes request/status/analysis/job counters in Prometheus text format.
- **Readiness:** `/readyz` checks writable data/job directories and reports
  whether the Rust kernel or Python fallback is active. `/livez` is dependency
  free. A Python fallback is still ready but returns warnings on analyses;
  the Docker image ships the Rust binaries.
- **Job durability:** job records are written atomically as JSON. On restart,
  queued/running jobs are marked `failed` with code `interrupted` rather than
  silently disappearing. Pipeline artifacts from completed jobs remain on disk.
- **Cleanup:** terminal jobs/videos/pipeline outputs can be deleted through the
  API; temporary analysis scratch directories are removed after each request.
  Add an external retention policy for `LENSLAB_DATA_DIR` if media must be
  purged after a fixed period.
- **Backpressure:** analysis and pipeline requests execute in-process per
  worker; run behind a reverse proxy with request timeouts and limit concurrent
  submissions for large videos. For horizontal scale, move to a durable queue
  while keeping the same API contract and shared storage/object store.
- **Kernel fallback:** the Rust kernel is preferred for production. If the
  binary is missing, the pure-Python mirror runs and adds a warning; CI tests
  both paths.
- **World-state storage:** `/v1/analyses` and completed analysis jobs persist
  immutable revisions in `<data dir>/worlds.sqlite3` (SQLite WAL, store schema
  v2 with idempotent migrations for entity catalog/aliases/world links). Back up
  the database if revisions/corrections must be retained; `LENSLAB_WORLD_DB`
  overrides the path.
- **Benchmarking:** `lenslab-bench --rendered-benchmark` runs the codec-aware
  rendered ground-truth benchmark; `--reference-manifest manifest.json`
  evaluates clips against supplied reference annotations and reports position
  error, coverage, metric error, and event-time error.
- **Real-data validation:** `lenslab-validate-real --output report.json` fetches
  public scientific datasets at runtime and checks LensLab across nine domains
  (seven scientific modules plus audio and video); see
  [REAL_DATA_VALIDATION.md](REAL_DATA_VALIDATION.md).
- **Additional reproducible reports:** `lenslab-validate-corpus`,
  `lenslab-validate-fusion`, and `lenslab-validate-experiments` regenerate the
  committed validation-corpus, cross-modal, and experiment-planning artifacts;
  `lenslab-regression-check` compares report metrics across versions.

## Known boundaries (do not over-claim)

- The current calibration is a planar scale model (`reference_px`,
  `reference_m`, origin); no general camera calibration, pose, depth, or 3D
  reconstruction.
- Kernel statistical intervals cover OLS model scatter under stated assumptions;
  systematic calibration/timing/correlated-tracking components are propagated
  separately on request via `/v1/uncertainties/propagate` as first-order
  quadrature budgets, not automatically inside every kernel interval.
- Bounce detection is a single-candidate piecewise-polynomial hypothesis;
  periodic footage uses apex-to-apex arc segmentation in the pipeline. Event
  status is not a probability or ground truth.
- Identity association for multiple objects is a heuristic (Kalman + Hungarian
  + appearance cue) and can swap identities during crossings; per-object
  envelopes use namespaced IDs but remain independent single-track analyses.
- Perception providers (bright blob, MOG2 motion with optional translation-only
  camera compensation, template, optical flow, MIL/KCF/CSRT, SAM 2 adapter) are
  replaceable baselines, not general object understanding.
- World-state persistence and revisions are single-node SQLite/JSON-backed;
  there is no distributed queue, S3/object store, multi-tenant authorization,
  or role-based access beyond the shared API key.
- Audio support is uncompressed PCM WAV RMS-envelope alignment with onset/event
  fusion diagnostics; it is not speech/event recognition, and temporal
  association is not proof of physical coupling; conflicts and alignment
  uncertainty are surfaced rather than hidden.
- Active-observation advice and experiment planning use transparent heuristics
  and Fisher-information design assumptions; prospective validation is
  in-silico for linear/quadratic models, and recommendations are not established
  scientific conclusions.
- Rendered, corpus, and reference benchmarks validate only the tested clips,
  conditions, and annotations; they are not a universal accuracy claim. A broad
  independent annotated real-footage ground-truth corpus remains open.
