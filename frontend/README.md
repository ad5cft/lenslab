# LensLab frontend

A minimal observation console for the LensLab API, built with Next.js (App Router),
TypeScript, Tailwind CSS, and shadcn/ui-style components. It is a client-side API
consumer: every page exercises the HTTP endpoints directly and exposes request and
response payloads for engineers building on the API.

## Pages

| Route | Purpose |
| --- | --- |
| `/` | Health, readiness, metrics probes, stored worlds, domain catalog, and the full API endpoint list. |
| `/analysis` | Sync analyses (`POST /v1/analyses`), async analysis jobs, video pipeline, pipeline jobs and artifacts. |
| `/domains` | Catalog and dispatch for the seven scientific domain modules with preloaded sample data. |
| `/media` | Video upload/list/stream, WAV audio upload/envelope, channel align/fuse, envelope plot. |
| `/worlds` | World import/list/delete, immutable revisions, graph, corrections, query, entity resolution and catalog CRUD, advice, uncertainty budget. |
| `/tools` | Model comparison, uncertainty propagation, advice, experiment planning (parameter estimation, model discrimination, uncertainty drivers), prospective validation, world view. |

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
