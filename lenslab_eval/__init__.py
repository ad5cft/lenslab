"""Synthetic ground-truth evaluation for the LensLab measurement kernel.

The harness generates tracks with known motion (linear, ballistic, bouncing),
optionally adds noise, irregular sampling, dropped frames, or calibration
error, runs them through the measurement kernel, and reports error metrics
and confidence-interval coverage. It is a regression/credibility tool, not a
proof of real-world accuracy.
"""

__version__ = "0.1.0"
