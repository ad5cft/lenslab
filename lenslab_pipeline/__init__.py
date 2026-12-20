"""Opinionated end-to-end video -> evidence-backed motion result pipeline."""

from .pipeline import PipelineOutput, run_batch, run_pipeline
from .video_lab import analyze_video_lab

__all__ = ["PipelineOutput", "analyze_video_lab", "run_batch", "run_pipeline"]
