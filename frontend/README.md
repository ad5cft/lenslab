# LensLab frontend

A minimal observation console for the LensLab API, built with Next.js (App Router),
TypeScript, Tailwind CSS, and shadcn/ui-style components. It is a client-side API
consumer: every page exercises the HTTP endpoints directly and exposes request and
response payloads for engineers building on the API.

## Pages

| Route | Purpose |
| --- | --- |
| `/` and `/lab` | **Video Lab**: upload/drop a video, draw a selection box (or analyze full frame for particles), choose Motion / Growth / Color / Particles / Light, inspect metrics, graphs (click graphs to seek the video), video overlay, CSV/JSON export and raw result. |
| `/domains` | Sample-enabled lab for the seven scientific domain modules (chemistry, biology, physics, astronomy, materials, earth, neuroscience) with live measurements and charts. |
| `/overview` | API status, probes, metrics, domains and endpoint index. |
| `/analysis` | Sync analyses (`POST /v1/analyses`), async analysis jobs, video pipeline, pipeline jobs and artifacts. |
| `/media` | Video upload/list/stream, WAV audio upload/envelope, channel align/fuse, envelope plot. |
| `/worlds` | World import/list/delete, immutable revisions, graph, corrections, query, entity resolution and catalog CRUD, advice, uncertainty budget. |
| `/tools` | Model comparison, uncertainty propagation, advice, experiment planning (parameter estimation, model discrimination, uncertainty drivers), prospective validation, world view. |

## Video Lab flow

1. Drop a video or choose a recent upload.
2. Drag a box (or click) on the first frame over the ball, leaf or coloured region.
3. Pick a mode:
   - **Motion** — local-quadratic velocity/acceleration, momentum vector + magnitude (mass input), kinetic energy, impulse, bounces/gravity when ballistic, automatic oscillation period for pendulums/springs.
   - **Growth** — Lab-space foreground segmentation area over time, exponential growth rate and doubling time through the biology domain.
   - **Color** — RGB/HSV/Lab colour channels, ΔE colour change, hue/brightness kinetics.
   - **Particles** — detects/tracks multiple cells, beads, droplets or moving spots across the full frame (or an optional ROI), reports speed distribution, MSD, diffusion coefficient and anomalous exponent.
   - **Light** — background-subtracted aperture photometry light curve, variability and periodicity (e.g. variable star / blinking light).
4. Optionally open **Scale & mass** to enter `px/m` and `kg`; without a scale, units stay explicitly in pixels.
5. Press **Analyze**. The video overlay shows trajectories/boxes; the readout, graphs and raw JSON update from `POST /v1/lab/analyze`. Click a time-series graph to jump the video to that instant. Download JSON or measurement CSV from the readout.

## Configuration

The API base URL and optional `X-API-Key` are configured at runtime in the sidebar
under **Connection settings** and stored in `localStorage` (`lenslab.apiBaseUrl`,
`lenslab.apiKey`). The default API base is `NEXT_PUBLIC_LENSLAB_API_URL`, falling back
to `http://localhost:8000`.

```bash
cp .env.example .env.local
# NEXT_PUBLIC_LENSLAB_API_URL=http://localhost:8000
```

## Run locally

Requires Node.js 20+ (developed against Node 22). From the repository root,
`scripts/dev.sh` starts both the FastAPI backend and this console:

```sh
scripts/dev.sh    # API on :8000, console on :3000
```

Or run just the frontend (the backend must already be running at the API base):

```bash
npm install
npm run dev        # http://localhost:3000
```

Start the backend from the repository root if it is not already running:

```bash
lenslab-api
# or: uvicorn lenslab_api.app:create_app --factory --host 0.0.0.0 --port 8000
```

If the dashboard reports "Could not reach LensLab at http://localhost:8000",
start the backend and press **Refresh** (or update the API base under
**Connection settings**).

## Typecheck and production build

```bash
npm run typecheck
npm run build
npm run start
```

The console is an inspection and integration aid, not a publication-quality
visualization tool. Plots are lightweight inline SVG renderings of observation series.
