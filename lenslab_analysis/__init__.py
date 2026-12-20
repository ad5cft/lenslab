"""General analysis services shared across LensLab components."""

from .advice import build_advice
from .experiment import (
    ExperimentError,
    payload_float,
    payload_int,
    plan_experiment,
    plan_from_payload,
    plan_model_discriminating_observation,
    rank_uncertainty_drivers,
    run_prospective_validation,
)
from .fusion import FusionError, detect_onsets, estimate_clock_offset, fuse_events
from .model_selection import ModelSelectionError, compare_models, resolve_model_input
from .uncertainty import UncertaintyError, propagate_error_budget

__all__ = [
    "ExperimentError",
    "FusionError",
    "ModelSelectionError",
    "UncertaintyError",
    "build_advice",
    "compare_models",
    "detect_onsets",
    "estimate_clock_offset",
    "fuse_events",
    "payload_float",
    "payload_int",
    "plan_experiment",
    "plan_from_payload",
    "plan_model_discriminating_observation",
    "propagate_error_budget",
    "rank_uncertainty_drivers",
    "resolve_model_input",
    "run_prospective_validation",
]
