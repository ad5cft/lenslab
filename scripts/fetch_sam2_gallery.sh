#!/usr/bin/env bash
# Download the SAM 2 gallery clips used by the real-footage smoke benchmark.
#
# The clips are third-party demonstration media from the SAM 2 repository, not
# LensLab artifacts. They are fetched on demand and never committed to this
# repository. Review the upstream license/terms before redistributing them.
#
# Requires: gh (authenticated), curl or a shell with process substitution.
# GitHub's unauthenticated REST limit is 60 requests/hour; `gh` uses the
# authenticated limit (5000/hour). Check remaining quota first with:
#   gh api rate_limit
set -euo pipefail

OUTPUT_DIR="${1:-var/real-footage}"
mkdir -p "$OUTPUT_DIR"

BASE="repos/facebookresearch/sam2/contents/demo/data/gallery"
CLIPS=(
  "01_dog.mp4"
  "02_cups.mp4"
  "03_blocks.mp4"
  "04_coffee.mp4"
  "05_default_juggle.mp4"
)

for clip in "${CLIPS[@]}"; do
  echo "fetching $clip"
  gh api "$BASE/$clip" -H "Accept: application/vnd.github.raw" > "$OUTPUT_DIR/$clip"
done

echo "saved ${#CLIPS[@]} clips to $OUTPUT_DIR"
