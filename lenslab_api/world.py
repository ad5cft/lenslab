"""World-state views derived from a result envelope.

The kernel's ``WorldModel`` is the canonical evidence-linked record. This
module projects it into an inspectable timeline view: ordered observation
segments around event windows, grouped event hypotheses, measurement-to-
evidence links, and an evidence lookup. It does not invent new evidence; every
entry cites the numbers present in the envelope.
"""

from __future__ import annotations

from typing import Any


def _world(envelope: dict[str, Any]) -> dict[str, Any]:
    return envelope.get("world_model", {}) or {}


def build_world_view(envelope: dict[str, Any]) -> dict[str, Any]:
    """Project a result envelope into an inspectable world-state view."""
    world = _world(envelope)
    observations = world.get("observations", [])
    by_time = sorted(observations, key=lambda item: item.get("timestamp_s", 0.0))
    events = sorted(
        world.get("event_hypotheses", []),
        key=lambda item: (item.get("start_time_s", 0.0), item.get("end_time_s", 0.0)),
    )
    measurements = world.get("measurements", [])
    relationships = world.get("relationships", [])
    entities = world.get("entities", [])
    calibrations = world.get("calibrations", [])

    # Event windows partition the timeline into observation segments. Walk the
    # sorted observations once so observations inside earlier event windows are
    # never emitted again for a later event.
    segments: list[dict[str, Any]] = []
    cursor = 0
    for event in events:
        start = event.get("start_time_s")
        end = event.get("end_time_s")
        if start is None or end is None or end < start:
            continue
        before: list[dict[str, Any]] = []
        while cursor < len(by_time) and by_time[cursor].get("timestamp_s", 0.0) < start:
            before.append(by_time[cursor])
            cursor += 1
        inside: list[dict[str, Any]] = []
        while cursor < len(by_time) and by_time[cursor].get("timestamp_s", 0.0) <= end:
            inside.append(by_time[cursor])
            cursor += 1
        if before:
            segments.append({
                "kind": "observation_segment",
                "start_time_s": before[0].get("timestamp_s"),
                "end_time_s": before[-1].get("timestamp_s"),
                "observation_ids": [item.get("id") for item in before],
                "event_ids": [event.get("id")],
            })
        segments.append({
            "kind": "event_window",
            "event_id": event.get("id"),
            "event_type": event.get("event_type"),
            "start_time_s": start,
            "end_time_s": end,
            "observation_ids": [item.get("id") for item in inside],
            "event_status": event.get("event_status"),
        })
    if cursor < len(by_time):
        remaining = by_time[cursor:]
        segments.append({
            "kind": "observation_segment",
            "start_time_s": remaining[0].get("timestamp_s"),
            "end_time_s": remaining[-1].get("timestamp_s"),
            "observation_ids": [item.get("id") for item in remaining],
            "event_ids": [],
        })
    if not by_time:
        segments = []

    # Group event hypotheses by type so competing hypotheses stay visible.
    hypothesis_groups: list[dict[str, Any]] = []
    types: list[str] = []
    for event in events:
        event_type = event.get("event_type", "unknown")
        if event_type not in types:
            types.append(event_type)
    for event_type in types:
        members = [event for event in events if event.get("event_type") == event_type]
        hypothesis_groups.append({
            "event_type": event_type,
            "candidate_count": len(members),
            "candidates": [
                {
                    "event_id": event.get("id"),
                    "start_time_s": event.get("start_time_s"),
                    "end_time_s": event.get("end_time_s"),
                    "event_status": event.get("event_status"),
                    "evidence_observation_ids": event.get("evidence_observation_ids", []),
                    "confidence": event.get("confidence"),
                }
                for event in members
            ],
            "note": (
                "all candidates for this event type are retained; status reflects "
                "statistical support, not ground truth"
            ),
        })

    evidence_links: list[dict[str, Any]] = []
    for measurement in measurements:
        evidence_links.append({
            "claim_kind": "measurement",
            "claim_id": measurement.get("id"),
            "quantity": measurement.get("quantity"),
            "evidence_ids": measurement.get("evidence_ids", []),
            "status": measurement.get("status"),
            "event_status": measurement.get("event_status"),
        })
    for event in events:
        evidence_links.append({
            "claim_kind": "event_hypothesis",
            "claim_id": event.get("id"),
            "event_type": event.get("event_type"),
            "evidence_ids": event.get("evidence_observation_ids", []),
            "status": event.get("event_status"),
        })
    for relationship in relationships:
        evidence_links.append({
            "claim_kind": "relationship",
            "claim_id": relationship.get("id"),
            "predicate": relationship.get("predicate"),
            "evidence_ids": relationship.get("evidence_observation_ids", []),
            "status": None,
        })

    return {
        "schema_version": 1,
        "analysis_id": envelope.get("analysis_id"),
        "result_schema_version": envelope.get("schema_version"),
        "entities": entities,
        "calibrations": calibrations,
        "segments": segments,
        "events": events,
        "hypothesis_groups": hypothesis_groups,
        "evidence_links": evidence_links,
        "counts": {
            "observations": len(observations),
            "entities": len(entities),
            "measurements": len(measurements),
            "events": len(events),
            "relationships": len(relationships),
        },
    }


def evidence_lookup(envelope: dict[str, Any], evidence_id: str) -> dict[str, Any]:
    """Return every claim in the envelope that cites ``evidence_id``."""
    world = _world(envelope)
    observation = next(
        (item for item in world.get("observations", []) if item.get("id") == evidence_id),
        None,
    )
    calibration = next(
        (
            item for item in world.get("calibrations", [])
            if item.get("calibration_id") == evidence_id
        ),
        None,
    )
    measurements = [
        {
            "id": item.get("id"),
            "quantity": item.get("quantity"),
            "value": item.get("value"),
            "uncertainty": item.get("uncertainty"),
            "unit": item.get("unit"),
            "status": item.get("status"),
            "event_status": item.get("event_status"),
        }
        for item in world.get("measurements", [])
        if evidence_id in (item.get("evidence_ids") or [])
    ]
    events = [
        {
            "id": item.get("id"),
            "event_type": item.get("event_type"),
            "start_time_s": item.get("start_time_s"),
            "end_time_s": item.get("end_time_s"),
            "event_status": item.get("event_status"),
        }
        for item in world.get("event_hypotheses", [])
        if evidence_id in (item.get("evidence_observation_ids") or [])
    ]
    relationships = [
        {
            "id": item.get("id"),
            "predicate": item.get("predicate"),
            "subject_id": item.get("subject_id"),
            "object_id": item.get("object_id"),
        }
        for item in world.get("relationships", [])
        if evidence_id in (item.get("evidence_observation_ids") or [])
    ]
    return {
        "evidence_id": evidence_id,
        "observation": observation,
        "calibration": calibration,
        "measurements": measurements,
        "events": events,
        "relationships": relationships,
    }
