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


def build_world_graph(envelope: dict[str, Any]) -> dict[str, Any]:
    """Project the envelope's evidence links into a typed property graph.

    Nodes represent observations, entities, measurements, event hypotheses,
    and calibrations. Edges represent evidence support (observation -> claim),
    event participation (event -> entity), and entity relationships. This is a
    deterministic projection of the canonical envelope, not new evidence.
    """
    world = _world(envelope)
    observations = [item for item in world.get("observations", []) if isinstance(item, dict)]
    entities = [item for item in world.get("entities", []) if isinstance(item, dict)]
    measurements = [item for item in world.get("measurements", []) if isinstance(item, dict)]
    events = [item for item in world.get("event_hypotheses", []) if isinstance(item, dict)]
    relationships = [item for item in world.get("relationships", []) if isinstance(item, dict)]
    calibrations = [item for item in world.get("calibrations", []) if isinstance(item, dict)]

    nodes: list[dict[str, Any]] = []
    edges: list[dict[str, Any]] = []
    node_ids: set[str] = set()

    def add_node(node_id: str, kind: str, label: str | None, **properties: Any) -> None:
        if node_id in node_ids:
            return
        node_ids.add(node_id)
        nodes.append({
            "id": node_id,
            "kind": kind,
            "label": label,
            "properties": properties,
        })

    def add_edge(
        edge_id: str,
        source: str,
        target: str,
        predicate: str,
        evidence_ids: list[str] | None = None,
    ) -> None:
        edges.append({
            "id": edge_id,
            "source": source,
            "target": target,
            "predicate": predicate,
            "evidence_ids": list(evidence_ids or []),
        })

    for item in entities:
        add_node(
            f"entity:{item.get('id')}", "entity", item.get("label") or item.get("id"),
            entity_type=item.get("entity_type"),
        )
    for item in observations:
        add_node(
            f"observation:{item.get('id')}", "observation", item.get("id"),
            timestamp_s=item.get("timestamp_s"),
            source_id=item.get("source_id"),
            coordinate_frame=item.get("coordinate_frame"),
        )
    for item in calibrations:
        add_node(
            f"calibration:{item.get('calibration_id')}", "calibration",
            item.get("calibration_id"),
            meters_per_pixel=item.get("meters_per_pixel"),
            world_frame=item.get("world_frame"),
        )
    for item in measurements:
        add_node(
            f"measurement:{item.get('id')}", "measurement", item.get("id"),
            quantity=item.get("quantity"), unit=item.get("unit"),
            status=item.get("status"), event_status=item.get("event_status"),
            value=item.get("value"), uncertainty=item.get("uncertainty"),
        )
        for evidence in item.get("evidence_ids", []) or []:
            source = f"observation:{evidence}"
            if source in node_ids:
                add_edge(
                    f"supports:{source}->measurement:{item.get('id')}",
                    source,
                    f"measurement:{item.get('id')}",
                    "supports",
                    [evidence],
                )
    for item in events:
        event_node = f"event:{item.get('id')}"
        add_node(
            event_node, "event_hypothesis", item.get("id"),
            event_type=item.get("event_type"),
            start_time_s=item.get("start_time_s"),
            end_time_s=item.get("end_time_s"),
            event_status=item.get("event_status"),
            confidence=item.get("confidence"),
        )
        for evidence in item.get("evidence_observation_ids", []) or []:
            source = f"observation:{evidence}"
            if source in node_ids:
                add_edge(
                    f"supports:{source}->{event_node}",
                    source,
                    event_node,
                    "supports",
                    [evidence],
                )
        for entity_id in item.get("participant_entity_ids", []) or []:
            target = f"entity:{entity_id}"
            if target in node_ids:
                add_edge(
                    f"participant:{event_node}->{target}",
                    event_node,
                    target,
                    "participant_entity",
                    list(item.get("evidence_observation_ids", []) or []),
                )
    for item in relationships:
        source = f"entity:{item.get('subject_id')}"
        target = f"entity:{item.get('object_id')}"
        if source in node_ids and target in node_ids:
            add_edge(
                f"relationship:{item.get('id')}",
                source,
                target,
                str(item.get("predicate") or "related_to"),
                list(item.get("evidence_observation_ids", []) or []),
            )
    return {
        "schema_version": 1,
        "nodes": nodes,
        "edges": edges,
        "counts": {
            "nodes": len(nodes),
            "edges": len(edges),
            "observations": len(observations),
            "entities": len(entities),
            "measurements": len(measurements),
            "event_hypotheses": len(events),
            "relationships": len(relationships),
            "calibrations": len(calibrations),
        },
    }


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
        "graph": build_world_graph(envelope),
        "counts": {
            "observations": len(observations),
            "entities": len(entities),
            "measurements": len(measurements),
            "events": len(events),
            "relationships": len(relationships),
        },
    }


def query_world(envelope: dict[str, Any], query: Any) -> dict[str, Any]:
    """Filter a result envelope's claims and observations for inspection.

    This is a deterministic in-memory query over the canonical evidence graph;
    it does not invent or re-rank evidence. Supported filters: ``time_range``,
    ``observation_ids``, ``measurement_ids``, ``quantities``, ``statuses``,
    ``event_statuses``, ``event_types``, ``relationship_predicates``, and
    ``evidence_ids``.
    """
    if query is None:
        query = {}
    if not isinstance(query, dict):
        raise ValueError("query must be a JSON object")
    world = _world(envelope)
    observations = list(world.get("observations", []))
    measurements = list(world.get("measurements", []))
    events = list(world.get("event_hypotheses", []))
    relationships = list(world.get("relationships", []))

    time_range = query.get("time_range")
    if time_range is not None:
        if (
            not isinstance(time_range, (list, tuple))
            or len(time_range) != 2
            or any(not isinstance(value, (int, float)) for value in time_range)
            or time_range[0] > time_range[1]
        ):
            raise ValueError("time_range must be [start_s, end_s] with start <= end")
        start, end = float(time_range[0]), float(time_range[1])
        observations = [
            item for item in observations
            if start <= float(item.get("timestamp_s", 0.0)) <= end
        ]
        events = [
            item for item in events
            if float(item.get("start_time_s", 0.0)) <= end
            and float(item.get("end_time_s", 0.0)) >= start
        ]
    observation_ids = query.get("observation_ids")
    if observation_ids is not None:
        if not isinstance(observation_ids, list):
            raise ValueError("observation_ids must be a list")
        selected = set(str(item) for item in observation_ids)
        observations = [item for item in observations if item.get("id") in selected]
        events = [
            item for item in events
            if set(item.get("evidence_observation_ids", [])) & selected
        ]
    measurement_ids = query.get("measurement_ids")
    if measurement_ids is not None:
        if not isinstance(measurement_ids, list):
            raise ValueError("measurement_ids must be a list")
        selected_measurements = set(str(item) for item in measurement_ids)
        measurements = [item for item in measurements if item.get("id") in selected_measurements]
    quantities = query.get("quantities")
    if quantities is not None:
        if not isinstance(quantities, list):
            raise ValueError("quantities must be a list")
        selected_quantities = set(str(item) for item in quantities)
        measurements = [item for item in measurements if item.get("quantity") in selected_quantities]
    statuses = query.get("statuses")
    if statuses is not None:
        if not isinstance(statuses, list):
            raise ValueError("statuses must be a list")
        selected_statuses = set(str(item) for item in statuses)
        measurements = [item for item in measurements if item.get("status") in selected_statuses]
    event_statuses = query.get("event_statuses")
    if event_statuses is not None:
        if not isinstance(event_statuses, list):
            raise ValueError("event_statuses must be a list")
        selected_event_statuses = set(str(item) for item in event_statuses)
        events = [item for item in events if item.get("event_status") in selected_event_statuses]
    event_types = query.get("event_types")
    if event_types is not None:
        if not isinstance(event_types, list):
            raise ValueError("event_types must be a list")
        selected_event_types = set(str(item) for item in event_types)
        events = [item for item in events if item.get("event_type") in selected_event_types]
    event_ids = query.get("event_ids")
    if event_ids is not None:
        if not isinstance(event_ids, list):
            raise ValueError("event_ids must be a list")
        selected_event_ids = set(str(item) for item in event_ids)
        events = [item for item in events if item.get("id") in selected_event_ids]
    predicates = query.get("relationship_predicates")
    if predicates is not None:
        if not isinstance(predicates, list):
            raise ValueError("relationship_predicates must be a list")
        selected_predicates = set(str(item) for item in predicates)
        relationships = [item for item in relationships if item.get("predicate") in selected_predicates]
    evidence_ids = query.get("evidence_ids")
    if evidence_ids is not None:
        if not isinstance(evidence_ids, list):
            raise ValueError("evidence_ids must be a list")
        selected_evidence = set(str(item) for item in evidence_ids)
        observations = [item for item in observations if item.get("id") in selected_evidence]
        measurements = [
            item for item in measurements
            if selected_evidence & set(item.get("evidence_ids", []))
        ]
        events = [
            item for item in events
            if selected_evidence & set(item.get("evidence_observation_ids", []))
        ]
        relationships = [
            item for item in relationships
            if selected_evidence & set(item.get("evidence_observation_ids", []))
        ]

    supporting: set[str] = set()
    for item in measurements:
        supporting.update(item.get("evidence_ids", []))
    for item in events:
        supporting.update(item.get("evidence_observation_ids", []))
    for item in relationships:
        supporting.update(item.get("evidence_observation_ids", []))
    evidence_links = []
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
        "query": query,
        "observations": observations,
        "measurements": measurements,
        "events": events,
        "relationships": relationships,
        "entities": world.get("entities", []),
        "calibrations": world.get("calibrations", []),
        "evidence_links": evidence_links,
        "supporting_observation_ids": sorted(supporting),
        "counts": {
            "observations": len(observations),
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
