#!/usr/bin/env python3
"""Download the optional MiDaS Small ONNX depth model for LensLab's CPU 3D view.

Usage::

    python tools/download_depth_model.py [--output var/models/midas_v21_small.onnx]

The model is MIT-licensed (simonguest/midas_v21_small_256x256-ONNX export of
Intel ISL's MiDaS v2.1 Small). It is not committed to git; the runtime falls
back gracefully when it is absent.
"""

from __future__ import annotations

import argparse
import shutil
import sys
import urllib.request
from pathlib import Path


def main() -> int:
    root = Path(__file__).resolve().parent.parent
    parser = argparse.ArgumentParser(description="Download MiDaS Small ONNX depth model")
    parser.add_argument("--output", default=str(root / "var" / "models" / "midas_v21_small.onnx"))
    parser.add_argument(
        "--url",
        default="https://huggingface.co/simonguest/midas_v21_small_256x256-ONNX/resolve/main/onnx/model.onnx",
    )
    args = parser.parse_args()
    destination = Path(args.output)
    destination.parent.mkdir(parents=True, exist_ok=True)
    temporary = destination.with_suffix(".tmp")
    request = urllib.request.Request(args.url, headers={"User-Agent": "LensLab/0.3"})
    print(f"Downloading MiDaS Small ONNX -> {destination}")
    try:
        with urllib.request.urlopen(request, timeout=120) as response, temporary.open("wb") as handle:
            shutil.copyfileobj(response, handle, length=1024 * 1024)
        temporary.replace(destination)
    except Exception as error:  # noqa: BLE001
        temporary.unlink(missing_ok=True)
        print(f"Download failed: {error}", file=sys.stderr)
        return 1
    size_mb = destination.stat().st_size / (1024 * 1024)
    print(f"Saved {destination} ({size_mb:.1f} MB)")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
