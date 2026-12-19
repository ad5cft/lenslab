#!/usr/bin/env bash
# One-shot LensLab demo: fetch a real clip and run the full pipeline on it.
#
# Usage: scripts/demo.sh [output-dir]
set -euo pipefail

OUTPUT_DIR="${1:-var/demo}"
CLIP_DIR="$OUTPUT_DIR/real-footage"
CLIP="$CLIP_DIR/05_default_juggle.mp4"

mkdir -p "$CLIP_DIR"
if [ ! -s "$CLIP" ]; then
  echo "fetching 05_default_juggle.mp4 (third-party SAM 2 gallery clip)"
  gh api repos/facebookresearch/sam2/contents/demo/data/gallery/05_default_juggle.mp4 \
    -H "Accept: application/vnd.github.raw" > "$CLIP"
fi

# The fractional search region isolates the white ball from the bright
# background. Without it the bright-blob provider locks onto a static patch.
lenslab-pipeline "$CLIP" \
  --region 0.35,0.15,1.0,1.0 \
  --out "$OUTPUT_DIR/juggle.lenslab"

echo
echo "artifacts in $OUTPUT_DIR/juggle.lenslab (result.json, summary.txt, overlay.mp4)"
