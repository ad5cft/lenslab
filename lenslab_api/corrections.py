"""User correction and revision logic for v3 result envelopes.

Corrections never mutate the original revision. Observation, calibration, and
explicit recompute corrections produce a fresh validated result envelope via
the measurement kernel; entity corrections update labels/types in a copy. Every
attempt returns the changed fields so the world store can record an audit trail.
"""

from __future__ import annotations

import copy
import math
from typing import Any

from .kernel import KernelError, run_kernel
from .service import _validate_calibration, observations_to_csv


class CorrectionError(ValueError):
    """A correction request is malformed or cannot be applied."""


def _finite(value: Any, label: str) -> float:
    try:
        number = float(value)
    except (TypeError, ValueError) as error:
        raise CorrectionError(f"{label} must be a number") from error
    if not math.isfinite(number):
        raise CorrectionError(f"{label} must be finite")
    return number


def calibration_from_result(envelope: dict[str, Any]) -> dict[str, float] | None:
    calibrations = envelope.get("world_model", {}).get("calibrations", [])
    if not calibrations:
        return None
    calibration = calibrations[0]
    meters_per_pixel = calibration.get("meters_per_pixel")
    origin = calibration.get("origin_px") or [0.0, 0.0]
    try:
        mpp = _finite(meters_per_pixel, "meters_per_pixel")
        origin_x = _finite(origin[0], "origin_px[0]")
        origin_y = _finite(origin[1], "origin_px[1]")
    except (CorrectionError, TypeError, IndexError):
        return None
    if mpp <= 0.0:
        return None
    return {
        "reference_px": 1.0,
        "reference_m": mpp,
        "origin_x": origin_x,
        "origin_y": origin_y,
    }


def _base_observations(
    envelope: dict[str, Any], metadata: dict[str, Any] | None
) -> tuple[list[dict[str, Any]], dict[str, float] | None]:
    metadata = metadata or {}
    if "calibration" in metadata:
        calibration = _validate_calibration(metadata.get("calibration"))
    else:
        calibration = calibration_from_result(envelope)
    stored = metadata.get("input_observations")
    if isinstance(stored, list) and stored:
        observations: list[dict[str, Any]] = []
        for item in stored:
            if not isinstance(item, dict):
                raise CorrectionError("stored input_observations are malformed")
            coordinates = item.get("coordinates")
            if not isinstance(coordinates, (list, tuple)) or len(coordinates) != 2:
                raise CorrectionError("stored observation coordinates are malformed")
            observations.append({
                "id": str(item["id"]),
                "source_id": str(item.get("source_id") or "source"),
                "timestamp_s": _finite(item["timestamp_s"], "timestamp_s"),
                "coordinates": [
                    _finite(coordinates[0], "x"),
                    _finite(coordinates[1], "y"),
                ],
                "perception_score": copy.deepcopy(item.get("perception_score")),
            })
        return observations, calibration

    observations = []
    for item in envelope.get("world_model", {}).get("observations", []):
        frame = item.get("coordinate_frame", "image_px")
        coordinates = item.get("coordinates")
        if not isinstance(coordinates, (list, tuple)) or len(coordinates) != 2:
            raise CorrectionError(f"observation {item.get('id')!r} has malformed coordinates")
        x, y = _finite(coordinates[0], "x"), _finite(coordinates[1], "y")
        if frame == "calibrated_plane_m" and calibration is not None:
            mpp = calibration["reference_m"] / calibration["reference_px"]
            x = x / mpp + calibration["origin_x"]
            y = y / mpp + calibration["origin_y"]
        elif frame != "image_px":
            raise CorrectionError(
                f"cannot recover source pixel observations from coordinate frame {frame!r}"
            )
        observations.append({
            "id": str(item["id"]),
            "source_id": str(item.get("source_id") or "source"),
            "timestamp_s": _finite(item["timestamp_s"], "timestamp_s"),
            "coordinates": [x, y],
            "perception_score": copy.deepcopy(item.get("perception_score")),
        })
    return observations, calibration


def _metadata_with(
    metadata: dict[str, Any] | None,
    observations: list[dict[str, Any]],
    calibration: dict[str, float] | None,
    *,
    confidence_level: float,
    acceleration_significance: float,
) -> dict[str, Any]:
    updated = copy.deepcopy(metadata or {})
    updated["input_observations"] = copy.deepcopy(observations)
    updated["calibration"] = copy.deepcopy(calibration)
    updated["confidence_level"] = confidence_level
    updated["acceleration_significance"] = acceleration_significance
    return updated


def _recompute(
    previous: dict[str, Any],
    observations: list[dict[str, Any]],
    calibration: dict[str, float] | None,
    *,
    confidence_level: float,
    acceleration_significance: float,
    use_rust: bool,
) -> dict[str, Any]:
    if len(observations) < 2:
        raise CorrectionError("at least two observations are required after correction")
    try:
        csv_text = observations_to_csv(observations)
        invocation = run_kernel(
            csv_text,
            analysis_id=str(previous["analysis_id"]),
            calibration=calibration,
            confidence_level=confidence_level,
            acceleration_significance=acceleration_significance,
            use_rust=use_rust,
        )
    except KernelError as error:
        raise CorrectionError(str(error)) from error
    envelope = copy.deepcopy(invocation.envelope)
    old_entities = {
        item.get("id"): item
        for item in previous.get("world_model", {}).get("entities", [])
        if isinstance(item, dict)
    }
    for entity in envelope.get("world_model", {}).get("entities", []):
        original = old_entities.get(entity.get("id"))
        if original is None:
            continue
        if original.get("entity_type"):
            entity["entity_type"] = original["entity_type"]
        if "label" in original:
            entity["label"] = original["label"]
    return envelope


def apply_correction(
    envelope: dict[str, Any],
    correction: Any,
    *,
    metadata: dict[str, Any] | None = None,
    use_rust: bool = True,
) -> tuple[dict[str, Any], dict[str, Any], list[dict[str, Any]]]:
    """Apply one correction and return ``(new_envelope, metadata, changes)``."""
    if not isinstance(correction, dict):
        raise CorrectionError("correction must be a JSON object")
    kind = correction.get("kind") or correction.get("type")
    if not isinstance(kind, str) or not kind.strip():
        raise CorrectionError("correction requires a kind")
    kind = kind.strip()
    metadata = metadata or {}
    confidence_level = _finite(
        correction.get(
            "confidence_level", metadata.get("confidence_level", 0.95)
        ),
        "confidence_level",
    )
    acceleration_significance = _finite(
        correction.get(
            "acceleration_significance",
            metadata.get("acceleration_significance", 0.05),
        ),
        "acceleration_significance",
    )
    if not 0.0 < confidence_level < 1.0:
        raise CorrectionError("confidence_level must be strictly between 0 and 1")
    if not 0.0 < acceleration_significance < 1.0:
        raise CorrectionError("acceleration_significance must be strictly between 0 and 1")

    if kind in ("entity_update", "entity"):
        entity_id = correction.get("entity_id")
        if not isinstance(entity_id, str) or not entity_id.strip():
            raise CorrectionError("entity correction requires entity_id")
        updated = copy.deepcopy(envelope)
        target = next(
            (
                item for item in updated.get("world_model", {}).get("entities", [])
                if item.get("id") == entity_id
            ),
            None,
        )
        if target is None:
            raise CorrectionError(f"unknown entity_id {entity_id!r}")
        changes: list[dict[str, Any]] = []
        if "label" in correction:
            before = target.get("label")
            label = correction.get("label")
            if label is not None and not isinstance(label, str):
                raise CorrectionError("entity label must be a string or null")
            target["label"] = label
            changes.append({"kind": "entity_label", "entity_id": entity_id, "before": before, "after": label})
        if "entity_type" in correction:
            before = target.get("entity_type")
            entity_type = correction.get("entity_type")
            if not isinstance(entity_type, str) or not entity_type.strip():
                raise CorrectionError("entity_type must be a non-empty string")
            target["entity_type"] = entity_type
            changes.append({"kind": "entity_type", "entity_id": entity_id, "before": before, "after": entity_type})
        if not changes:
            raise CorrectionError("entity correction did not change label or entity_type")
        return updated, copy.deepcopy(metadata), changes

    if kind in ("observation_correction", "observations", "observation"):
        observations, calibration = _base_observations(envelope, metadata)
        by_id = {item["id"]: item for item in observations}
        updates: list[dict[str, Any]] = []
        if isinstance(correction.get("updates"), list):
            updates.extend(item for item in correction["updates"] if isinstance(item, dict))
        if correction.get("observation_id") is not None:
            updates.append({
                k: v for k, v in correction.items()
                if k in ("observation_id", "coordinates", "timestamp_s")
            })
        remove_ids = correction.get("remove_ids") or []
        if not isinstance(remove_ids, list) or any(not isinstance(item, str) for item in remove_ids):
            raise CorrectionError("remove_ids must be a list of observation IDs")
        changes = []
        for update in updates:
            observation_id = update.get("observation_id") or update.get("id")
            if not isinstance(observation_id, str) or observation_id not in by_id:
                raise CorrectionError(f"unknown observation_id {observation_id!r}")
            target = by_id[observation_id]
            before = {"coordinates": list(target["coordinates"]), "timestamp_s": target["timestamp_s"]}
            if "coordinates" in update:
                coordinates = update["coordinates"]
                if not isinstance(coordinates, (list, tuple)) or len(coordinates) != 2:
                    raise CorrectionError("coordinates must be a two-element list")
                target["coordinates"] = [
                    _finite(coordinates[0], "coordinates[0]"),
                    _finite(coordinates[1], "coordinates[1]"),
                ]
            if "timestamp_s" in update:
                target["timestamp_s"] = _finite(update["timestamp_s"], "timestamp_s")
            after = {"coordinates": list(target["coordinates"]), "timestamp_s": target["timestamp_s"]}
            changes.append({
                "kind": "observation_updated",
                "observation_id": observation_id,
                "before": before,
                "after": after,
            })
        if remove_ids:
            remove_set = set(remove_ids)
            for observation_id in remove_ids:
                if observation_id not in by_id:
                    raise CorrectionError(f"unknown observation_id {observation_id!r}")
            for observation_id in remove_ids:
                changes.append({
                    "kind": "observation_removed",
                    "observation_id": observation_id,
                    "before": {
                        "coordinates": list(by_id[observation_id]["coordinates"]),
                        "timestamp_s": by_id[observation_id]["timestamp_s"],
                    },
                })
            observations = [item for item in observations if item["id"] not in remove_set]
        if not changes:
            raise CorrectionError("observation correction contains no updates or removals")
        new_metadata = _metadata_with(
            metadata, observations, calibration,
            confidence_level=confidence_level,
            acceleration_significance=acceleration_significance,
        )
        new_envelope = _recompute(
            envelope, observations, calibration,
            confidence_level=confidence_level,
            acceleration_significance=acceleration_significance,
            use_rust=use_rust,
        )
        return new_envelope, new_metadata, changes

    if kind in ("calibration_update", "calibration"):
        observations, current_calibration = _base_observations(envelope, metadata)
        if "calibration" not in correction:
            raise CorrectionError("calibration correction requires a calibration field")
        requested = correction.get("calibration")
        try:
            new_calibration = _validate_calibration(requested)
        except KernelError as error:
            raise CorrectionError(str(error)) from error
        changes = [{
            "kind": "calibration_updated",
            "before": copy.deepcopy(current_calibration),
            "after": copy.deepcopy(new_calibration),
        }]
        new_metadata = _metadata_with(
            metadata, observations, new_calibration,
            confidence_level=confidence_level,
            acceleration_significance=acceleration_significance,
        )
        new_envelope = _recompute(
            envelope, observations, new_calibration,
            confidence_level=confidence_level,
            acceleration_significance=acceleration_significance,
            use_rust=use_rust,
        )
        return new_envelope, new_metadata, changes

    if kind in ("recompute", "reanalyze"):
        observations, calibration = _base_observations(envelope, metadata)
        if "calibration" in correction:
            try:
                calibration = _validate_calibration(correction.get("calibration"))
            except KernelError as error:
                raise CorrectionError(str(error)) from error
        changes = [{
            "kind": "recomputed",
            "confidence_level": confidence_level,
            "acceleration_significance": acceleration_significance,
            "calibration_changed": "calibration" in correction,
        }]
        new_metadata = _metadata_with(
            metadata, observations, calibration,
            confidence_level=confidence_level,
            acceleration_significance=acceleration_significance,
        )
        new_envelope = _recompute(
            envelope, observations, calibration,
            confidence_level=confidence_level,
            acceleration_significance=acceleration_significance,
            use_rust=use_rust,
        )
        return new_envelope, new_metadata, changes

    if kind in ("add_hypothesis", "hypothesis_add", "add_competing_hypothesis"):
        updated = copy.deepcopy(envelope)
        world = updated.get("world_model", {})
        observations = {
            item.get("id") for item in world.get("observations", []) if isinstance(item, dict)
        }
        entity_ids = {
            item.get("id") for item in world.get("entities", []) if isinstance(item, dict)
        }
        source = correction.get("hypothesis")
        if source is None:
            source = correction
        if not isinstance(source, dict):
            raise CorrectionError("add_hypothesis requires a hypothesis object")
        event_type = source.get("event_type")
        if not isinstance(event_type, str) or not event_type.strip():
            raise CorrectionError("hypothesis requires a non-empty event_type")
        start = _finite(source.get("start_time_s"), "start_time_s")
        end = _finite(source.get("end_time_s"), "end_time_s")
        if end < start:
            raise CorrectionError("hypothesis end_time_s must be >= start_time_s")
        evidence_ids = source.get("evidence_observation_ids")
        if not isinstance(evidence_ids, list) or not evidence_ids or any(
            not isinstance(item, str) for item in evidence_ids
        ):
            raise CorrectionError("hypothesis requires a non-empty evidence_observation_ids list")
        unknown = [item for item in evidence_ids if item not in observations]
        if unknown:
            raise CorrectionError(f"hypothesis cites unknown observations: {unknown}")
        participants = source.get("participant_entity_ids", [])
        if not isinstance(participants, list) or any(not isinstance(item, str) for item in participants):
            raise CorrectionError("participant_entity_ids must be a list of entity IDs")
        unknown_entities = [item for item in participants if item not in entity_ids]
        if unknown_entities:
            raise CorrectionError(f"hypothesis cites unknown entities: {unknown_entities}")
        event_status = source.get("event_status", "provisional")
        if event_status not in ("confirmed", "provisional", "indeterminate"):
            raise CorrectionError("event_status must be confirmed, provisional, or indeterminate")
        confidence = source.get("confidence")
        if confidence is not None:
            confidence = _finite(confidence, "confidence")
            if not 0.0 <= confidence <= 1.0:
                raise CorrectionError("confidence must be within [0, 1]")
        confidence_basis = source.get("confidence_basis")
        if confidence is not None and (not isinstance(confidence_basis, str) or not confidence_basis.strip()):
            confidence_basis = "user-supplied hypothesis correction"
        if confidence is None and confidence_basis is not None and not isinstance(confidence_basis, str):
            raise CorrectionError("confidence_basis must be a string or null")
        uncertainty = source.get("uncertainty")
        if uncertainty is None:
            uncertainty = {
                "status": "not_quantified",
                "reason": "user-supplied competing hypothesis without computed uncertainty",
            }
        if not isinstance(uncertainty, dict) or uncertainty.get("status") not in (
            "quantified", "not_quantified",
        ):
            raise CorrectionError("uncertainty must be a valid uncertainty_status object")
        if event_status == "confirmed" and uncertainty.get("status") != "quantified":
            raise CorrectionError("confirmed hypotheses require a quantified uncertainty object")
        hypotheses = world.setdefault("event_hypotheses", [])
        existing_ids = {
            item.get("id") for item in hypotheses if isinstance(item, dict)
        }
        hypothesis_id = source.get("id")
        if hypothesis_id is None:
            counter = 1
            while f"hypothesis-{counter}" in existing_ids:
                counter += 1
            hypothesis_id = f"hypothesis-{counter}"
        if not isinstance(hypothesis_id, str) or not hypothesis_id.strip():
            raise CorrectionError("hypothesis id must be a non-empty string")
        if hypothesis_id in existing_ids:
            raise CorrectionError(f"hypothesis id {hypothesis_id!r} already exists")
        event = {
            "id": hypothesis_id,
            "event_type": event_type.strip(),
            "start_time_s": start,
            "end_time_s": end,
            "participant_entity_ids": list(participants),
            "evidence_observation_ids": list(evidence_ids),
            "confidence": confidence,
            "confidence_basis": confidence_basis if confidence is not None else None,
            "event_status": event_status,
            "uncertainty": uncertainty,
        }
        hypotheses.append(event)
        return updated, copy.deepcopy(metadata), [{
            "kind": "hypothesis_added",
            "hypothesis_id": hypothesis_id,
            "after": copy.deepcopy(event),
        }]

    if kind in ("update_hypothesis", "hypothesis_update"):
        updated = copy.deepcopy(envelope)
        hypothesis_id = correction.get("hypothesis_id") or correction.get("event_id")
        if not isinstance(hypothesis_id, str) or not hypothesis_id.strip():
            raise CorrectionError("update_hypothesis requires hypothesis_id")
        target = next(
            (
                item for item in updated.get("world_model", {}).get("event_hypotheses", [])
                if item.get("id") == hypothesis_id
            ),
            None,
        )
        if target is None:
            raise CorrectionError(f"unknown hypothesis_id {hypothesis_id!r}")
        changes = []
        if "event_status" in correction:
            before = target.get("event_status")
            status = correction.get("event_status")
            if status not in ("confirmed", "provisional", "indeterminate"):
                raise CorrectionError("event_status must be confirmed, provisional, or indeterminate")
            if status == "confirmed":
                uncertainty = correction.get("uncertainty", target.get("uncertainty"))
                if not isinstance(uncertainty, dict) or uncertainty.get("status") != "quantified":
                    raise CorrectionError(
                        "confirmed hypotheses require a quantified uncertainty object"
                    )
                target["uncertainty"] = uncertainty
            target["event_status"] = status
            changes.append({
                "kind": "hypothesis_status",
                "hypothesis_id": hypothesis_id,
                "before": before,
                "after": status,
            })
        if "confidence" in correction:
            before = target.get("confidence")
            confidence = correction.get("confidence")
            if confidence is not None:
                confidence = _finite(confidence, "confidence")
                if not 0.0 <= confidence <= 1.0:
                    raise CorrectionError("confidence must be within [0, 1]")
                basis = correction.get("confidence_basis", target.get("confidence_basis"))
                if not isinstance(basis, str) or not basis.strip():
                    basis = "user-supplied hypothesis correction"
                target["confidence_basis"] = basis
            else:
                target["confidence_basis"] = None
            target["confidence"] = confidence
            changes.append({
                "kind": "hypothesis_confidence",
                "hypothesis_id": hypothesis_id,
                "before": before,
                "after": confidence,
            })
        if "start_time_s" in correction or "end_time_s" in correction:
            start = _finite(correction.get("start_time_s", target["start_time_s"]), "start_time_s")
            end = _finite(correction.get("end_time_s", target["end_time_s"]), "end_time_s")
            if end < start:
                raise CorrectionError("hypothesis end_time_s must be >= start_time_s")
            target["start_time_s"] = start
            target["end_time_s"] = end
            changes.append({
                "kind": "hypothesis_window",
                "hypothesis_id": hypothesis_id,
                "after": {"start_time_s": start, "end_time_s": end},
            })
        if not changes:
            raise CorrectionError("hypothesis update did not change any supported field")
        return updated, copy.deepcopy(metadata), changes

    if kind in ("remove_hypothesis", "hypothesis_remove"):
        updated = copy.deepcopy(envelope)
        hypothesis_id = correction.get("hypothesis_id") or correction.get("event_id")
        if not isinstance(hypothesis_id, str) or not hypothesis_id.strip():
            raise CorrectionError("remove_hypothesis requires hypothesis_id")
        hypotheses = updated.get("world_model", {}).get("event_hypotheses", [])
        target = next((item for item in hypotheses if item.get("id") == hypothesis_id), None)
        if target is None:
            raise CorrectionError(f"unknown hypothesis_id {hypothesis_id!r}")
        updated["world_model"]["event_hypotheses"] = [
            item for item in hypotheses if item.get("id") != hypothesis_id
        ]
        return updated, copy.deepcopy(metadata), [{
            "kind": "hypothesis_removed",
            "hypothesis_id": hypothesis_id,
            "before": copy.deepcopy(target),
        }]

    raise CorrectionError(f"unsupported correction kind: {kind}")


__all__ = [
    "CorrectionError",
    "apply_correction",
    "calibration_from_result",
]
