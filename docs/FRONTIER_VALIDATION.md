# Frontier real-video & multi-domain validation

Run:

```sh
lenslab-validate-frontier --output docs/frontier_validation_report.json
# or: python -m lenslab_eval.frontier_data --cache-dir var/real-data
```

The script fetches public videos/data from the internet at runtime (cached in
`var/real-data`, never committed) and stresses the generalized Video Lab modes
and domain engine on real material:

| Check | Source | What is verified |
| --- | --- | --- |
| Plant timelapse growth | Wikimedia Commons Arabidopsis growth-chamber time-lapse `.webm` | Auto-strided colour segmentation tracks leaf area over the clip; detects massive area growth and a positive exponential growth fit (with honest low-R² warning when growth is not a single exponential). |
| Chemical traffic light | Wikimedia Commons `Chemical traffic light.webm` | Colour kinetics mode finds large ΔE colour change; photometry mode extracts a background-subtracted light curve and reports variability/weak periodicity honestly. |
| Blocked pendulum | Wikimedia Commons slow-motion blocked-pendulum `.webm` | Detects the yellow bob automatically, tracks every frame, computes speed/acceleration/momentum, detects the oscillatory mode and its period, and suppresses false free-fall/bounce metrics for constrained motion. |
| Latex-sphere microscopy | `soft-matter/trackpy-examples` `bulk_water` real image sequence (1 µm spheres in water, 24 fps, 1 µm = 2.85 px) | Detects/tracks hundreds of particles, extracts MSD, fits diffusion coefficient and anomalous exponent. Stokes–Einstein reference for 1 µm spheres in water at 20–25 °C is ~0.44–0.49 µm²/s. |
| TESS light curve | MIT TESS public transient light curve `lc_2022sfe_cleaned` | Parses 3,760 real cadence rows (including negative background-subtracted fluxes/outliers) and runs periodicity without crashing; weak sinusoid R² is reported honestly, not treated as a detection. |

The machine-readable report is committed at
[`frontier_validation_report.json`](frontier_validation_report.json).
Recorded run: see the JSON `summary` and per-check numbers.

## Honest limitations

- Videos are real public clips but are not frame-by-frame annotated ground
  truth. Accuracy claims are limited to the measured checks and reference values.
- The plant timelapse clock in the file is playback seconds, not days; growth
  rates are reported in those clock units.
- The TESS target is a real light curve and is not guaranteed to be strongly
  periodic; a low R² period near a search boundary is reported as weak.
- Microscopy validation uses 60 frames (2.5 s) and an approximate Stokes–
  Einstein reference; longer tracks and temperature/viscosity metadata would
  tighten D.
