"""LensLab backend API.

A thin, dependency-light HTTP boundary around the LensLab measurement kernel
and video observation adapter. The API never performs perception itself; it
delegates to ``lenslab_video`` for video decoding/tracking and to the Rust
``lenslab-kernel`` binary (or an in-process fallback) for measurement.
"""

__version__ = "0.2.0"
