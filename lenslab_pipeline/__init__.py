"""Opinionated end-to-end video -> evidence-backed motion result pipeline."""

from .pipeline import PipelineOutput, run_batch, run_pipeline

__all__ = ["PipelineOutput", "run_batch", "run_pipeline"]
