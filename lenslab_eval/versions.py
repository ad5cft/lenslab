"""Runtime/version metadata captured in evaluation and validation reports."""

from __future__ import annotations

import platform
import sys
from typing import Any


def runtime_versions() -> dict[str, Any]:
    versions: dict[str, Any] = {
        "python": sys.version.split()[0],
        "platform": platform.platform(),
    }
    try:
        import numpy
        versions["numpy"] = numpy.__version__
    except Exception:  # pragma: no cover
        versions["numpy"] = None
    try:
        import cv2
        versions["opencv"] = cv2.__version__
    except Exception:  # pragma: no cover
        versions["opencv"] = None
    try:
        from lenslab_api import __version__
        versions["lenslab"] = __version__
    except Exception:  # pragma: no cover
        versions["lenslab"] = None
    return versions


__all__ = ["runtime_versions"]
