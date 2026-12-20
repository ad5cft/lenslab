# LensLab Result Contract

The current wire contract is **v3**: [`schemas/lenslab-result-v3.schema.json`](schemas/lenslab-result-v3.schema.json), with a complete example at [`schemas/examples/bounce-result-v3.json`](schemas/examples/bounce-result-v3.json). The v1 and v2 schemas remain available and immutable. The Rust CLI and Python API emit v3; v3 is a superset of v2 that adds quantified model-based uncertainty, per-event status, and a validated JSON decoder.

## What v3 adds over v2

- Measurements carry `uncertainty` (a per-component half-width vector or
  `null`) alongside `uncertainty_status`. `uncertainty_status` is a tagged union:
  - `{"status": "not_quantified", "reason": "..."}` (v2 shape, still valid), or
  - `{"status": "quantified", "method": "...", "confidence_level": 0.95, "assumptions": ["..."]}`.
- Measurements carry `event_status` (`indeterminate`, `provisional`, or
  `confirmed`) describing the support for an event attached to the measurement.
- Event hypotheses carry `event_status` and an `uncertainty` status record.
- Consistency rules are enforced in both the Rust validator and the schema:
  `not_quantified` requires `uncertainty: null`; `quantified` requires a vector
  of non-negative half-widths matching the value's component count; a
  `confirmed` event requires `quantified` uncertainty; an indeterminate
  measurement has `value: null`.

## Envelope

Every result is an object with:

- `schema_version`: integer `3` for this contract.
- `analysis_id`: stable identifier for the analysis run.
- `world_model`: observations, entities, calibrations, measurements, relationships, and event hypotheses.

The Rust kernel exposes the matching `ResultEnvelope`, validates its version and world-model references, and provides dependency-free `to_json` and `from_json` codecs. `from_json` parses with a strict, depth-bounded decoder and re-validates the decoded model, rejecting unsupported versions and structurally invalid references. The JSON Schema remains the wire-format authority; instance validation in CI uses `jsonschema` Draft 2020-12.

## Observation and score semantics

Each observation includes source identity, source timestamp, coordinates, and coordinate frame. V2 also includes `perception_score`, either null or a record containing a raw score, metric name, and provider name.

A perception score is provider-specific. For the current OpenCV template matcher, `tm_ccoeff_normed` ranges roughly from -1 to 1. It is **not a probability**, not physical measurement uncertainty, and must not be compared to a detector probability without an explicit calibration.

## Measurement semantics

- Measurements include value (or null when indeterminate), uncertainty half-widths (or null), units, coordinate frame, status, event status, method, evidence IDs, limitations, and uncertainty status.
- An indeterminate measurement has `value: null`; never substitute a numeric guess when evidence cannot identify the quantity.
- Calibrations document the limited planar scale model used by metric estimates.
- Events are hypotheses, not asserted ground truth. Confidence, when present, needs an explicit basis and must not be interpreted as calibrated probability unless validated as such.
- Derived measurements, relationships, and events cite evidence. Consumers should resolve these references and preserve source provenance.

## Cross-domain common evidence projection

The v3 wire contract above is unchanged. Alongside it, `lenslab_evidence.py` defines `lenslab.common_evidence.v1`, a non-destructive projection shared by v3 envelopes, `domain_analysis` results and `video_lab` results (also available at `POST /v1/evidence/project`). It carries parameter origins, uncertainty semantics distinguishing statistical intervals from calibration/model/structural uncertainty and identifiability, and a common evidence/model/event/calibration shape. Python-produced domain and Video Lab results embed this projection under `common_evidence`.

## Evolution rules

- v1 is immutable; v2 added explicit perception-score provenance to observations; v3 adds uncertainty, event status, and the validated decoder.
- Do not change the meaning or shape of a published version in place. Use a new version for breaking changes.
- Readers reject unsupported versions (`ResultEnvelope::from_json` returns `UnsupportedSchemaVersion`).
- Keep schemas/examples in sync with Rust result validation and API contracts.

The measurement kernel and API are production-oriented for a single-node
deployment; distributed queues, object storage, multi-tenant authorization,
and real-footage ground-truth validation remain future work.

CI checks JSON syntax, envelope versions, evidence shape, JSON Schema instance
validation, and round-trips scored tracks through the Rust CLI. Published
v1/v2/v3 schemas remain immutable.
