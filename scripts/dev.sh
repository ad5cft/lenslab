#!/usr/bin/env bash
# Start the LensLab API and the Next.js reference console together.
#
# Usage: scripts/dev.sh [next-dev-options...]
# Environment:
#   PYTHON                 Python interpreter with LensLab API extras installed
#   LENSLAB_HOST           API bind host (default 127.0.0.1)
#   LENSLAB_PORT           API port (default 8000)
#   NEXT_PUBLIC_LENSLAB_API_URL  Browser-visible API base (default http://localhost:<port>)
set -euo pipefail

ROOT="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
HOST="${LENSLAB_HOST:-127.0.0.1}"
PORT="${LENSLAB_PORT:-8000}"
API_URL="${NEXT_PUBLIC_LENSLAB_API_URL:-http://localhost:${PORT}}"

PYTHON_BIN="${PYTHON:-}"
if [ -z "$PYTHON_BIN" ]; then
  for candidate in "$ROOT/.venv/bin/python" "$ROOT/.venv/bin/python3" "$(command -v python3 || true)" "$(command -v python || true)"; do
    if [ -n "$candidate" ] && [ -x "$candidate" ] && "$candidate" -c "import uvicorn, fastapi" >/dev/null 2>&1; then
      PYTHON_BIN="$candidate"
      break
    fi
  done
fi
if [ -z "$PYTHON_BIN" ]; then
  echo "No Python interpreter with uvicorn/fastapi found." >&2
  echo "Install with: python -m pip install --editable '.[dev,api]' or set PYTHON=/path/to/python" >&2
  exit 1
fi

if [ ! -d "$ROOT/frontend/node_modules" ]; then
  echo "Installing frontend dependencies..."
  (cd "$ROOT/frontend" && npm install)
fi

cd "$ROOT"
LENSLAB_HOST="$HOST" LENSLAB_PORT="$PORT" "$PYTHON_BIN" -m lenslab_api &
API_PID=$!

cleanup() {
  kill "$API_PID" 2>/dev/null || true
  wait "$API_PID" 2>/dev/null || true
}
trap cleanup EXIT INT TERM

ready=0
for _ in $(seq 1 80); do
  if "$PYTHON_BIN" -c "import urllib.request; urllib.request.urlopen('http://127.0.0.1:${PORT}/health', timeout=0.5)" >/dev/null 2>&1; then
    ready=1
    break
  fi
  if ! kill -0 "$API_PID" 2>/dev/null; then
    echo "LensLab API exited during startup." >&2
    exit 1
  fi
  sleep 0.25
done
if [ "$ready" -ne 1 ]; then
  echo "LensLab API did not become healthy at http://127.0.0.1:${PORT}." >&2
  exit 1
fi

echo "LensLab API ready at ${API_URL}"
echo "Starting Next.js console (Ctrl-C stops both processes)..."
cd "$ROOT/frontend"
if command -v npm >/dev/null 2>&1; then
  NEXT_PUBLIC_LENSLAB_API_URL="$API_URL" npm run dev -- "$@"
else
  NEXT_PUBLIC_LENSLAB_API_URL="$API_URL" bun run dev -- "$@"
fi
