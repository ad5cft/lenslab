# Evaluation and validation

LensLab ships a synthetic evaluation harness (`lenslab_eval`) so capability
claims stay tied to measured errors. It is intentionally not a claim about
general real-world accuracy.

## Running

```sh
python -m lenslab_eval --seeds 3 --output eval-report.json
# force the pure-Python fallback when no compiled kernel is available:
python -m lenslab_eval --force-fallback
```

The command exits non-zero if any check fails. CI runs the report and asserts
overall pass plus interval coverage. The API bridge and `lenslab-bench` also
accept `use_rust=False`; `--force-fallback` forces the Python mirror even when a
compiled Rust kernel is present, and production uses the Rust kernel by default.

## Scenarios

| Scenario | Purpose |
| --- | --- |
| `linear_noise_free` | Exact recovery of constant velocity. |
| `linear_gaussian_noise` | 1 px Gaussian noise; estimator bias and scatter. |
| `linear_irregular_sampling` | ±35% timestamp jitter; confirms real timestamps are used. |
| `linear_missing_frames` | ~25% dropped frames. |
| `ballistic_parabola_noise_free` | Exact acceleration recovery and classification. |
| `ballistic_parabola_noisy` | 0.6 px noise; acceleration stays statistically resolved. |
| `bounce_noise_free` | Event confirmed; velocity-jump error and time window. |
| `bounce_noisy` | Bounce with 0.6 px noise. |
| `bounce_noisy_missing` | Bounce with noise and dropped frames. |

Each scenario runs through the same kernel bridge the API uses, compares against
known truth, and records pass/fail checks:

- linear velocity magnitude error (linear scenarios only; the linear fit is
  deliberately descriptive on curved tracks and is recorded separately),
- quadratic velocity/acceleration magnitude error vs truth,
- motion classification (`ballistic_parabola` vs `constant_acceleration`),
- bounce velocity-jump error against the **impact-time** velocity jump,
- bounce event status (`confirmed`, or `provisional` allowed under noise),
- bounce time window containment and duration (bounded by the sampling interval).

## Interval coverage

The report includes **interval coverage**: the fraction of scenarios whose
quantified velocity interval contains the truth. The `test_eval` suite also
runs a 300-trial Monte Carlo check that nominal 95% Student-t intervals cover
roughly 95% of true slopes (`0.88 < coverage < 0.99`) for Gaussian noise.

Coverage being near nominal validates the *statistical* interval under the OLS
independence assumption only. `lenslab_analysis.uncertainty.propagate_error_budget`
and `POST /v1/uncertainties/propagate` add first-order systematic components
(calibration scale, timing, AR(1) correlated tracking) in quadrature on request;
the validation corpus injects a 3% calibration scale error and checks empirical
coverage of the combined budget (`docs/validation_corpus_report.json`:
0.9375 combined vs 0.5125 statistical-only over 80 seeded trials). Nonlinear
misspecification and cross-axis covariance remain outside this model.

## Calibration error

The kernel does not automatically propagate calibration uncertainty into its
statistical intervals. The synthetic report includes
`calibration_error_analysis`: with a uniform planar scale calibration, a 5%
reference-length error produces exactly a 5% bias in metric velocity
(`relative_velocity_error = 0.05`). The error-budget endpoint propagates a
stated relative calibration uncertainty as a first-order normal component
(`critical_value * relative_uncertainty * |value|`), which reproduces that
linear sensitivity and combines with residual statistical intervals in
quadrature.

## Codec-aware rendered ground-truth benchmark

`lenslab_eval.reference` renders bouncing-ball clips from known physics (with
MJPG compression and optional noise) and runs the full tracking → kernel →
arc → derived-estimates pipeline against the known truth:

```sh
lenslab-bench --rendered-benchmark --output rendered-benchmark.json
# or: python -m lenslab_eval --rendered-benchmark
```

Each scenario reports track coverage, position RMSE against ground-truth
positions, gravity/restitution/bounce-interval errors, confirmed-bounce count,
and pass/fail checks. This covers perception and codec effects that the
ideal-observation synthetic scenarios do not.

## Reference manifest validation

For real footage with human/reference annotations, pass a JSON manifest to
`lenslab-bench` (or `python -m lenslab_eval`):

```json
{
  "schema_version": 1,
  "clips": [{
    "id": "clip-a",
    "video": "clip-a.mp4",
    "method": "bright_blob",
    "region": [0.35, 0.15, 1.0, 1.0],
    "truth": {
      "observations_csv": "clip-a-truth.csv",
      "metrics": {"gravity_px_s2_median": 3700.0},
      "event": {"time_s": 2.4}
    },
    "tolerances": {"position_rmse_px": 3.0, "event_time_error_s": 0.1}
  }]
}
```

`observations_csv` uses columns `timestamp_s,x_px,y_px`. The report includes
nearest-timestamp matched position errors (RMSE/MAE/max/p95/bias/coverage),
relative errors for supplied metrics, nearest event-time error, and explicit
limitations. Results are only as trustworthy as the supplied annotations and
do not constitute a general accuracy claim.

## Validation corpus, regression tracking, cross-modal, and planning reports

- `lenslab-validate-corpus` (`python -m lenslab_eval.corpus`) runs the
  perturbation validation corpus: synthetic kinematics plus rendered blur,
  sinusoidal camera motion, and occlusion clips, and Monte Carlo error-budget
  coverage with injected calibration scale error. Committed result:
  [`validation_corpus_report.json`](validation_corpus_report.json) (8/8 checks,
  13 cases; combined budget coverage 0.9375 vs statistical-only 0.5125).
- `lenslab-validate-fusion` (`python -m lenslab_eval.cross_modal`) measures
  video-only vs fused event-time error against known bounce times and verifies
  conflict exposure. Committed result:
  [`cross_modal_fusion_report.json`](cross_modal_fusion_report.json) (3/3 checks;
  mean abs error 0.0250 s → 0.0000 s; shifted-channel scenario exposes 2
  conflicts).
- `lenslab-validate-experiments` (`python -m lenslab_eval.experiment_report`)
  validates D-optimal sampling prospectively against random sampling for linear
  and quadratic models. Committed result:
  [`experiment_planning_report.json`](experiment_planning_report.json) (6/6
  checks).
- `lenslab-regression-check --baseline old.json --current new.json` compares
  report numeric metrics with direction-aware regression classification and
  exits non-zero on regressions. Reports include `versions` runtime metadata.
- `docs/ROADMAP_COMPLETION.md` maps every Stage 3–7 requirement to code, tests,
  and reports, with honest remaining limits.

## Real-data multi-domain validation

`lenslab-validate-real` (also `python -m lenslab_eval.real_data`) fetches public
datasets from the internet and validates real Raman spectra, enzyme kinetics,
growth curves, pharmacokinetic decay, NOAA tide oscillations, solar-cycle
records, NOAA Mauna Loa CO₂ trend/seasonality, BlueBrain eFEL neuron spike
traces, tensile stress-strain curves, WAV fixtures, and real video clips. See
[REAL_DATA_VALIDATION.md](REAL_DATA_VALIDATION.md) for results, defects fixed,
adversarial stress regressions, and limitations.

## Real-footage smoke benchmark

Synthetic scenarios have ground truth; real footage does not. The real-footage
benchmark (`lenslab_eval.real_footage`, also `lenslab-bench`) checks the
*pipeline* on a real clip instead of asserting accuracy:

```sh
# fetch the SAM 2 gallery clips once (third-party media, see script header)
scripts/fetch_sam2_gallery.sh var/real-footage

# whole-track run: one bounce candidate for the entire clip
python -m lenslab_eval \
  --real-footage var/real-footage/05_default_juggle.mp4 \
  --region 0.35,0.15,1.0,1.0 \
  --output juggle-smoke.json

# per-arc run: split at apexes, detect one bounce per arc (recommended for
# periodic footage such as juggling)
python -m lenslab_eval \
  --real-footage var/real-footage/05_default_juggle.mp4 \
  --region 0.35,0.15,1.0,1.0 --segment-arcs \
  --output juggle-arcs.json

# promptless motion provider (static camera), with extra provider options
python -m lenslab_eval \
  --real-footage var/real-footage/05_default_juggle.mp4 \
  --method motion --region 0.35,0.15,1.0,1.0 \
  --tracking-options '{"max_area": 6000}' --segment-arcs \
  --output juggle-motion.json
```

`--region` is a fractional search rectangle `(x0, y0, x1, y1)` for the
bright-blob provider. The defaults target a high-contrast, roughly circular
target; real footage usually needs a region and/or threshold adjustment. The
provider's thresholds (`--min-area`, `--value-min`, `--saturation-max`,
`--min-fill` on `lenslab-track`) are clip-specific and are recorded in the
report.

Checks (all must pass for exit code 0):

| Check | Meaning |
| --- | --- |
| `video_decodable` | Container opens and yields at least one frame. |
| `tracking_completed` | The provider returned a track without raising. |
| `track_coverage` | Observed frames / container frames ≥ `--min-track-fraction` (default 0.75). |
| `timestamp_quality` | Timestamp jitter CV ≤ `--max-jitter-cv` and no duplicates. |
| `provider_failure_status` | Track status is `ok` or `degraded`. |
| `vertical_direction_reversal` | Smoothed vertical velocity reverses at least `--min-vertical-reversals` times. |
| `arc_segmentation` | (`--segment-arcs`) at least two apex-to-apex arcs were found. |
| `arc_bounce_confirmed` | (`--segment-arcs`) at least one arc produced a `confirmed` bounce. |
| `arc_bounce_direction_consistent` | (`--segment-arcs`) all arc velocity changes have the same sign. |

The report records the source metadata, the tracking metadata/timing, the
per-arc results, the whole-track event (non-segmented mode), and explicit
limitations. **A passing report is not an accuracy claim.**

### Result on the SAM 2 juggling clip

`05_default_juggle.mp4` (1280×720, 24 fps, 247 frames, a man bouncing a white
ball outdoors) with `--region 0.35,0.15,1.0,1.0`:

- tracking: 247/247 frames, `time_basis=decoder_presentation_timestamp`,
  jitter CV ≈ 1e-14, status `ok`, provider `opencv_bright_blob`;
- whole-track run: one `provisional` bounce at t ≈ 4.67–4.71 s;
- per-arc run: 16 apex-to-apex arcs, **11 `confirmed` bounces**, vertical
  velocity changes clustered around **−2460 px/s** (image y points down, so
  negative is upward) with a −1570 to −3110 px/s spread; the remaining arcs are
  `provisional` or noisy.

The per-arc result is the meaningful one. The whole-track detector localizes a
single reversal and, on periodic footage, tends to select an **apex** reversal
(two quadratics fit a smooth symmetric arc better than an abrupt contact). The
arc segmentation is what turns repeated juggling into repeated impact
detections. This is a property of the single-candidate kernel design, not a
tracking failure.

The reference manifest and rendered benchmarks now provide Stage-3 validation
machinery, but they still do not replace a broad annotated real-footage corpus
or propagate calibration/tracking error into intervals.

### Result with the promptless motion provider

The same clip with `--method motion --region 0.35,0.15,1.0,1.0 --tracking-options '{"max_area": 6000}'`
tracks 244/247 frames (8/9 checks), but the motion track is noisier: 20 arcs,
only 2 `confirmed` bounces, and inconsistent vertical velocity changes. MOG2
reports the largest moving region, which on this clip includes the juggler's
body, so the centroid is less stable than the bright-blob track. This is the
expected trade-off: `motion` needs no prompt but is scene-fragile, while
`bright_blob` needs a region and thresholds but is far cleaner here. Provider
choice is part of the method metadata and must be recorded, not assumed.

## Known limitations (stated, not hidden)

- Synthetic scenarios use simplified Gaussian noise; real tracker errors are
  correlated and often heavy-tailed.
- The real-footage benchmark has **no ground truth**; it validates pipeline
  operation and internal consistency, not physical accuracy.
- The bright-blob provider is a high-contrast fast path, not a general object
  tracker; it needs a search region and threshold tuning per scene.
- The motion provider assumes a static camera, reports the largest moving
  region rather than a chosen object, and cannot see a target that pauses.
- The single-candidate bounce detector localizes one reversal per track and may
  select an apex rather than an impact on periodic footage; use `--segment-arcs`
  for repeated bounces.
- The bounce detector confirms a velocity reversal between adjacent samples;
  it cannot identify surface geometry, restitution, or forces.
- Model-comparison S statistics treat segments as independent.
