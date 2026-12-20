"""Common evidence and provenance substrate for LensLab results.

LensLab produces several domain-specific result shapes: the mechanics v3
``world_model`` envelope, the ``domain_analysis`` v1 envelope emitted by the
scientific domain modules, and the ``video_lab`` measurement result.  They
must not be forced into a single (e.g. Euclidean 3D) mathematical state, but
they should all be queryable through one evidence-and-provenance contract.

This module defines that smallest shared contract.  ``project_common_evidence``
normalises the common parts of any supported result into:

* source / modality and coordinate-frame metadata,
* observation/evidence references (resolvable back to the original result),
* measurements with value, unit, status, method, uncertainty semantics,
  parameter origins, assumptions, limitations, and evidence references,
* models, events, calibrations,
* provenance, warnings, limitations, and identifiability notes.

The projection is pure and non-destructive: callers may embed it under
``common_evidence`` (Python-produced results do) or compute it on demand for
persisted/Rust-produced v3 envelopes.
"""

from __future__ import annotations

import math
from pathlib import Path
from typing import Any

COMMON_EVIDENCE_CONTRACT = "lenslab.common_evidence.v1"
PARAMETER_ORIGINS = (
    "observed",
    "user_supplied",
    "instrument_calibrated",
    "estimated_from_observations",
    "inferred_under_model",
    "assumed",
    "unidentifiable",
)

UNCERTAINTY_SEMANTICS = {
    "observation_uncertainty": "uncertainty in the recorded datum or perception output; not reported here unless stated",
    "calibration_uncertainty": "uncertainty in scale/coordinate calibration; only included when explicitly quantified",
    "estimation_uncertainty": "statistical interval/covariance from the fitted model under its stated assumptions (e.g. OLS residual intervals); it is not a complete physical measurement uncertainty",
    "model_uncertainty": "uncertainty about model form/selection; not included in statistical intervals",
    "structural_uncertainty": "uncertainty from omitted variables, identity swaps, occlusions, or incomplete physics; not included in statistical intervals",
    "identifiability": "whether the evidence plus stated assumptions determine the quantity at all; indeterminate quantities carry value=null",
    "note": "A statistical confidence interval is not a complete physical measurement uncertainty interval.",
}


def _finite_json(value: Any) -> bool:
    if isinstance(value, bool) or value is None or isinstance(value, str):
        return True
    if isinstance(value, (int, float)):
        return math.isfinite(float(value))
    if isinstance(value, (list, tuple)):
        return all(_finite_json(item) for item in value)
    if isinstance(value, dict):
        return all(isinstance(key, str) and _finite_json(item) for key, item in value.items())
    return False


def _normalize_parameter_origins(origins: Any) -> dict[str, str]:
    if not isinstance(origins, dict):
        return {}
    cleaned: dict[str, str] = {}
    for key, value in origins.items():
        if isinstance(value, str) and value in PARAMETER_ORIGINS:
            cleaned[str(key)] = value
        elif isinstance(value, str):
            # Preserve unknown labels but make them explicit rather than dropping provenance.
            cleaned[str(key)] = "unidentifiable"
    return cleaned


def _uncertainty_block(measurement: dict[str, Any]) -> dict[str, Any]:
    value = measurement.get("value")
    uncertainty = measurement.get("uncertainty")
    status = measurement.get("uncertainty_status")
    if isinstance(status, dict):
        return {
            "status": status.get("status", "not_quantified"),
            "method": status.get("method"),
            "confidence_level": status.get("confidence_level"),
            "assumptions": list(status.get("assumptions") or []),
            "reason": status.get("reason"),
            "interpretation": UNCERTAINTY_SEMANTICS["estimation_uncertainty"],
        }
    if uncertainty is not None:
        return {
            "status": "quantified",
            "method": "reported_half_width_without_explicit_assumptions",
            "confidence_level": None,
            "assumptions": [],
            "reason": None,
            "interpretation": UNCERTAINTY_SEMANTICS["estimation_uncertainty"],
        }
    if value is None:
        return {
            "status": "not_applicable_indeterminate",
            "method": None,
            "confidence_level": None,
            "assumptions": [],
            "reason": "quantity is indeterminate from the available evidence",
            "interpretation": UNCERTAINTY_SEMANTICS["identifiability"],
        }
    return {
        "status": "not_quantified",
        "method": None,
        "confidence_level": None,
        "assumptions": [],
        "reason": "no uncertainty estimate reported",
        "interpretation": UNCERTAINTY_SEMANTICS["estimation_uncertainty"],
    }


def _scalar_or_list(value: Any) -> Any:
    if isinstance(value, list) and len(value) == 1:
        clean = value[0]
        if isinstance(clean, (int, float)) and not isinstance(clean, bool) and math.isfinite(float(clean)):
            return clean
    return value


def _measurement_projection(measurement: dict[str, Any], *, default_evidence: list[str]) -> dict[str, Any]:
    evidence = measurement.get("evidence_ids") or measurement.get("evidence_refs") or default_evidence
    if not isinstance(evidence, list):
        evidence = list(default_evidence)
    origins = _normalize_parameter_origins(
        measurement.get("parameter_origins") or measurement.get("parameter_provenance") or {}
    )
    assumptions = list(measurement.get("assumptions") or [])
    uncertainty_status = measurement.get("uncertainty_status")
    if isinstance(uncertainty_status, dict):
        for assumption in uncertainty_status.get("assumptions") or []:
            if assumption not in assumptions:
                assumptions.append(str(assumption))
    limitations = list(measurement.get("limitations") or [])
    value = measurement.get("value")
    if isinstance(value, list):
        value = _scalar_or_list(value)
    uncertainty = measurement.get("uncertainty")
    if isinstance(uncertainty, list):
        uncertainty = _scalar_or_list(uncertainty)
    status = measurement.get("status")
    if value is None and not status:
        status = "indeterminate"
    return {
        "id": str(measurement.get("id") or ""),
        "quantity": str(
            measurement.get("quantity")
            or measurement.get("label")
            or measurement.get("id")
            or "unknown"
        ),
        "value": value,
        "unit": measurement.get("unit"),
        "coordinate_frame": measurement.get("coordinate_frame"),
        "status": status or ("indeterminate" if value is None else "estimated"),
        "event_status": measurement.get("event_status"),
        "method": measurement.get("method"),
        "uncertainty": uncertainty,
        "uncertainty_semantics": _uncertainty_block(measurement),
        "evidence_ids": [str(item) for item in evidence],
        "parameter_origins": origins,
        "assumptions": assumptions,
        "limitations": limitations,
        "note": measurement.get("note"),
    }


def _domain_analysis_projection(result: dict[str, Any]) -> dict[str, Any]:
    observations = []
    observation_ids: list[str] = []
    for item in result.get("observations", []):
        if not isinstance(item, dict):
            continue
        obs_id = str(item.get("id"))
        observation_ids.append(obs_id)
        observations.append({
            "id": obs_id,
            "source_id": item.get("source_id"),
            "timestamp_or_index": item.get("x"),
            "coordinates": {"x": item.get("x"), "y": item.get("y")},
            "x_label": item.get("x_label"),
            "y_label": item.get("y_label"),
            "coordinate_frame": f"domain_axes({item.get('x_label')},{item.get('y_label')})",
            "modality": "scalar_series",
        })
    default_evidence = observation_ids[:1]
    measurements = [
        _measurement_projection(item, default_evidence=default_evidence)
        for item in result.get("measurements", [])
        if isinstance(item, dict)
    ]
    models = []
    for index, model in enumerate(result.get("models", [])):
        if not isinstance(model, dict):
            continue
        models.append({
            "id": str(model.get("model") or model.get("id") or f"model-{index + 1}"),
            "equation": model.get("equation"),
            "parameters": {
                key: value for key, value in model.items()
                if key not in ("model", "id", "equation", "observation_count", "evidence_ids")
            },
            "evidence_ids": [str(item) for item in (model.get("evidence_ids") or observation_ids)],
            "assumptions": list(model.get("assumptions") or []),
        })
    events = []
    for index, event in enumerate(result.get("events", [])):
        if not isinstance(event, dict):
            continue
        events.append({
            "id": str(event.get("id") or f"event-{index + 1}"),
            "type": event.get("type") or event.get("event"),
            "time": event.get("x", event.get("time_s")),
            "status": event.get("event_status") or event.get("status") or "provisional",
            "evidence_ids": [
                str(item) for item in (
                    event.get("evidence_observation_ids")
                    or event.get("evidence_ids")
                    or observation_ids[:1]
                )
            ],
            "details": {key: value for key, value in event.items() if key not in ("id", "type", "event")},
        })
    provenance = dict(result.get("provenance") or {})
    assumptions = list(result.get("assumptions") or [])
    for measurement in measurements:
        for assumption in measurement["assumptions"]:
            if assumption not in assumptions:
                assumptions.append(assumption)
    return {
        "contract": COMMON_EVIDENCE_CONTRACT,
        "source_kind": "domain_analysis",
        "source_schema_version": result.get("schema_version"),
        "domain": result.get("domain"),
        "operation": result.get("operation"),
        "analysis_id": result.get("analysis_id"),
        "modality": "scalar_series",
        "source": None,
        "observations": observations,
        "observations_ref": {
            "result_field": "observations",
            "count": len(observations),
            "id_scheme": "observation.id",
            "coordinate_frame": "domain_axes",
        },
        "measurements": measurements,
        "models": models,
        "events": events,
        "calibrations": [],
        "parameter_origins": {
            "input_series": "observed",
            **{
                f"measurement:{item['id']}": item["parameter_origins"]
                for item in measurements if item["parameter_origins"]
            },
        },
        "assumptions": assumptions,
        "limitations": list(result.get("limitations") or []),
        "warnings": list(result.get("warnings") or []),
        "provenance": provenance,
        "uncertainty_semantics": UNCERTAINTY_SEMANTICS,
        "identifiability": {
            "indeterminate_measurements": [item["id"] for item in measurements if item["value"] is None],
            "note": "Quantities with value=null are not identified by the supplied evidence and model.",
        },
    }


def _video_lab_projection(result: dict[str, Any]) -> dict[str, Any]:
    path_points = result.get("path") or []
    boxes = result.get("boxes") or []
    observation_count = max(len(path_points), len(boxes))
    observation_ids = [f"obs-{index}" for index in range(observation_count)]
    source = result.get("source") or {}
    tracking = result.get("tracking") or {}
    selection = result.get("selection") or {}
    default_evidence = observation_ids[:1]
    measurements = [
        _measurement_projection(item, default_evidence=default_evidence)
        for item in result.get("measurements", [])
        if isinstance(item, dict)
    ]
    models = []
    domain_results = result.get("domain_results") or {}
    if isinstance(domain_results.get("physics_oscillation"), dict):
        oscillation = domain_results["physics_oscillation"]
        models.append({
            "id": "physics_oscillation",
            "equation": "x(t) = offset + A*cos(2*pi*f*t - phase)",
            "parameters": (oscillation.get("models") or [{}])[0],
            "evidence_ids": observation_ids,
            "assumptions": list((oscillation.get("models") or [{}])[0].get("assumptions") or []),
        })
    events = []
    for index, event in enumerate(result.get("events", [])):
        if not isinstance(event, dict):
            continue
        events.append({
            "id": str(event.get("id") or f"event-{index + 1}"),
            "type": event.get("type"),
            "time": event.get("time_s"),
            "status": event.get("status") or "provisional",
            "evidence_ids": list(event.get("evidence_ids") or observation_ids[:1]),
            "details": {key: value for key, value in event.items() if key not in ("id", "type", "time_s", "status")},
        })
    provenance = dict(result.get("provenance") or {})
    parameter_origins = dict(provenance.get("parameter_origins") or {})
    for measurement in measurements:
        if measurement["parameter_origins"]:
            parameter_origins[f"measurement:{measurement['id']}"] = measurement["parameter_origins"]
    assumptions = list(result.get("assumptions") or [])
    for measurement in measurements:
        for assumption in measurement["assumptions"]:
            if assumption not in assumptions:
                assumptions.append(assumption)
    if not assumptions:
        assumptions = [
            "measurements are derived from image-space tracking of the selected region",
            "no physical scale is assumed unless calibration is supplied",
        ]
    calibrations = []
    if provenance.get("calibration") is not None:
        calibrations.append({
            "id": "planar-scale-calibration",
            "type": "planar_scale_calibration",
            "parameters": provenance.get("calibration"),
            "source": "user_supplied",
            "assumptions": ["motion lies on the calibrated plane", "perspective distortion is negligible"],
        })
    return {
        "contract": COMMON_EVIDENCE_CONTRACT,
        "source_kind": "video_lab",
        "source_schema_version": result.get("schema_version"),
        "domain": _video_lab_domain(result.get("mode")),
        "operation": result.get("mode"),
        "analysis_id": result.get("analysis_id"),
        "modality": "video",
        "source": {
            "video_id": result.get("video_id"),
            "filename": source.get("filename"),
            "width": source.get("width"),
            "height": source.get("height"),
            "fps": source.get("fps"),
            "frame_count": source.get("frame_count"),
            "duration_s": source.get("duration_s"),
            "time_basis": tracking.get("time_basis"),
            "selection": selection,
        },
        "observations": [],
        "observations_ref": {
            "result_field": "path/boxes",
            "count": observation_count,
            "id_scheme": "obs-{index} aligns with path[index] and boxes[index]",
            "coordinate_frame": "image_pixels(origin_top_left)",
            "tracking": {
                "provider": tracking.get("provider"),
                "status": tracking.get("status"),
                "frame_stride": tracking.get("frame_stride"),
                "start_time_s": tracking.get("start_time_s"),
                "stop_reason": tracking.get("stop_reason"),
                "coverage": tracking.get("coverage"),
            },
        },
        "measurements": measurements,
        "models": models,
        "events": events,
        "calibrations": calibrations,
        "parameter_origins": parameter_origins,
        "assumptions": assumptions,
        "limitations": list(result.get("limitations") or []),
        "warnings": list(result.get("warnings") or []),
        "provenance": provenance,
        "uncertainty_semantics": UNCERTAINTY_SEMANTICS,
        "identifiability": {
            "indeterminate_measurements": [item["id"] for item in measurements if item["value"] is None],
            "note": "Mass is an external parameter; momentum/energy are indeterminate when mass is not supplied. Pixel-space quantities are not physical units without calibration.",
        },
        "context": result.get("context") or None,
        "estimates": result.get("estimates") or [],
    }


def _video_lab_domain(mode: Any) -> str:
    return {
        "motion": "mechanics",
        "growth": "biology",
        "color": "chemistry",
        "particles": "physics",
        "photometry": "astronomy",
    }.get(str(mode), "general")


def _v3_envelope_projection(result: dict[str, Any]) -> dict[str, Any]:
    world = result.get("world_model") if isinstance(result.get("world_model"), dict) else {}
    observations = []
    observation_ids: list[str] = []
    for item in world.get("observations", []):
        if not isinstance(item, dict):
            continue
        obs_id = str(item.get("id"))
        observation_ids.append(obs_id)
        observations.append({
            "id": obs_id,
            "source_id": item.get("source_id"),
            "timestamp_or_index": item.get("timestamp_s"),
            "coordinates": {
                key: item.get(key) for key in ("x_px", "y_px", "x_m", "y_m")
                if key in item and item.get(key) is not None
            },
            "coordinate_frame": item.get("coordinate_frame"),
            "modality": "video_track_observation",
            "perception_score": item.get("perception_score"),
            "raw": {key: value for key, value in item.items() if key not in ("id",)},
        })
    default_evidence = observation_ids[:1]
    measurements = [
        _measurement_projection(item, default_evidence=default_evidence)
        for item in world.get("measurements", [])
        if isinstance(item, dict)
    ]
    models = []
    for index, model in enumerate(result.get("models", world.get("models", [])) or []):
        if not isinstance(model, dict):
            continue
        models.append({
            "id": str(model.get("id") or model.get("name") or model.get("model") or f"model-{index + 1}"),
            "equation": model.get("equation"),
            "parameters": model.get("parameters") or {
                key: value for key, value in model.items() if key not in ("id", "name", "model", "equation")
            },
            "evidence_ids": list(model.get("evidence_ids") or observation_ids),
            "assumptions": list(model.get("assumptions") or []),
        })
    events = []
    for index, event in enumerate(world.get("event_hypotheses", []) or world.get("events", [])):
        if not isinstance(event, dict):
            continue
        events.append({
            "id": str(event.get("id") or f"event-{index + 1}"),
            "type": event.get("event_type") or event.get("type"),
            "time": event.get("time_s", event.get("timestamp_s")),
            "status": event.get("event_status") or event.get("status") or "provisional",
            "evidence_ids": [str(item) for item in (event.get("evidence_ids") or default_evidence)],
            "details": {key: value for key, value in event.items() if key not in ("id", "event_type", "type")},
        })
    calibrations = []
    for item in world.get("calibrations", []) or []:
        if not isinstance(item, dict):
            continue
        calibrations.append({
            "id": str(item.get("id") or f"calibration-{len(calibrations) + 1}"),
            "type": item.get("calibration_type") or item.get("type") or "unknown",
            "parameters": item.get("parameters") or {key: value for key, value in item.items() if key not in ("id", "type")},
            "source": item.get("source") or "reported_calibration",
            "assumptions": list(item.get("assumptions") or []),
        })
    assumptions = []
    for measurement in measurements:
        for assumption in measurement["assumptions"]:
            if assumption not in assumptions:
                assumptions.append(assumption)
    return {
        "contract": COMMON_EVIDENCE_CONTRACT,
        "source_kind": "world_model_v3",
        "source_schema_version": result.get("schema_version"),
        "domain": "mechanics",
        "operation": "video_kinematics",
        "analysis_id": result.get("analysis_id"),
        "modality": "video",
        "source": {"source_id": result.get("source_id"), "artifact": result.get("source")},
        "observations": observations,
        "observations_ref": {
            "result_field": "world_model.observations",
            "count": len(observations),
            "id_scheme": "world_model.observations[].id",
            "coordinate_frame": "per observation coordinate_frame",
        },
        "measurements": measurements,
        "models": models,
        "events": events,
        "calibrations": calibrations,
        "parameter_origins": {
            "observations": "observed",
            "derived_kinematics": "estimated_from_observations",
            "calibration_parameters": "instrument_calibrated" if calibrations else "unidentifiable",
        },
        "assumptions": assumptions,
        "limitations": list(result.get("limitations") or []),
        "warnings": list(result.get("warnings") or []),
        "provenance": dict(result.get("provenance") or {
            "kernel": "lenslab-kernel",
            "result_contract": "v3",
        }),
        "uncertainty_semantics": UNCERTAINTY_SEMANTICS,
        "identifiability": {
            "indeterminate_measurements": [item["id"] for item in measurements if item["value"] is None],
            "note": "Statistical intervals cover residual scatter under stated assumptions unless additional error-budget propagation is supplied.",
        },
    }


def project_common_evidence(result: Any) -> dict[str, Any]:
    """Project a supported LensLab result into the common evidence contract."""
    if not isinstance(result, dict):
        raise ValueError("result must be a JSON object")
    if not _finite_json(result):
        raise ValueError("result contains non-finite numeric values")
    kind = result.get("result_kind")
    if kind == "video_lab":
        projection = _video_lab_projection(result)
    elif kind == "domain_analysis":
        projection = _domain_analysis_projection(result)
    elif kind == "pipeline" or isinstance(result.get("world_model"), dict):
        projection = _v3_envelope_projection(result)
    elif kind == "model_comparison" or result.get("report_kind") in ("model_comparison", "error_budget"):
        projection = _analysis_report_projection(result)
    else:
        raise ValueError(f"unsupported result kind for common evidence projection: {kind!r}")
    return projection


def _analysis_report_projection(result: dict[str, Any]) -> dict[str, Any]:
    kind = result.get("report_kind") or result.get("result_kind")
    measurements = []
    for item in result.get("measurements", []) or []:
        if not isinstance(item, dict):
            continue
        measurements.append(_measurement_projection(item, default_evidence=[]))
    for item in result.get("model_scores", result.get("models", [])) or []:
        if not isinstance(item, dict) or "value" not in item:
            continue
        measurements.append(_measurement_projection(item, default_evidence=[]))
    return {
        "contract": COMMON_EVIDENCE_CONTRACT,
        "source_kind": str(kind),
        "source_schema_version": result.get("schema_version"),
        "domain": "analysis",
        "operation": str(kind),
        "analysis_id": result.get("analysis_id"),
        "modality": "analysis_report",
        "source": None,
        "observations": [],
        "observations_ref": {"result_field": "report", "count": 0, "id_scheme": "n/a", "coordinate_frame": "n/a"},
        "measurements": measurements,
        "models": [],
        "events": [],
        "calibrations": [],
        "parameter_origins": {},
        "assumptions": [],
        "limitations": list(result.get("limitations") or []),
        "warnings": list(result.get("warnings") or []),
        "provenance": dict(result.get("provenance") or {}),
        "uncertainty_semantics": UNCERTAINTY_SEMANTICS,
        "identifiability": {
            "indeterminate_measurements": [item["id"] for item in measurements if item["value"] is None],
            "note": "Report-level quantities are contextual; inspect the originating analysis.",
        },
    }


def attach_common_evidence(result: dict[str, Any]) -> dict[str, Any]:
    """Attach ``common_evidence`` to a result in place and return it."""
    if not isinstance(result, dict):
        raise ValueError("result must be a JSON object")
    result["common_evidence"] = project_common_evidence(result)
    return result


def validate_common_evidence(record: Any) -> bool:
    if not isinstance(record, dict):
        raise ValueError("common evidence record must be an object")
    if record.get("contract") != COMMON_EVIDENCE_CONTRACT:
        raise ValueError("unsupported common evidence contract")
    if not isinstance(record.get("analysis_id"), str) or not record["analysis_id"].strip():
        raise ValueError("common evidence requires a non-empty analysis_id")
    for field in ("observations", "measurements", "models", "events", "calibrations",
                  "assumptions", "limitations", "warnings"):
        if not isinstance(record.get(field), list):
            raise ValueError(f"common evidence field {field!r} must be a list")
    if not isinstance(record.get("parameter_origins"), dict):
        raise ValueError("common evidence parameter_origins must be an object")
    for measurement in record["measurements"]:
        if not isinstance(measurement, dict):
            raise ValueError("common evidence measurement must be an object")
        for field in ("id", "quantity", "status", "method"):
            if not isinstance(measurement.get(field), str) or not measurement[field].strip():
                raise ValueError(f"common measurement missing {field}")
        if not isinstance(measurement.get("evidence_ids"), list):
            raise ValueError("common measurement evidence_ids must be a list")
        if not isinstance(measurement.get("uncertainty_semantics"), dict):
            raise ValueError("common measurement requires uncertainty_semantics")
        origins = measurement.get("parameter_origins")
        if not isinstance(origins, dict):
            raise ValueError("common measurement parameter_origins must be an object")
        for key, value in origins.items():
            if value not in PARAMETER_ORIGINS:
                raise ValueError(f"unsupported parameter origin {value!r} for {key!r}")
    return True


__all__ = [
    "COMMON_EVIDENCE_CONTRACT",
    "PARAMETER_ORIGINS",
    "UNCERTAINTY_SEMANTICS",
    "attach_common_evidence",
    "project_common_evidence",
    "validate_common_evidence",
]
