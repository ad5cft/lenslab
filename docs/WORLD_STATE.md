# World-State Engine, Revisions, and Entity Resolution

LensLab keeps three related layers separate:

1. **Result envelope (JSON Schema v3, immutable).** A self-contained observation
   → world-model record: observations, entities, calibrations, measurements,
   relationships, event hypotheses. v3 does not gain undeclared fields.
2. **SQLite world store (store schema version 2).** Durable revisions, audit
   metadata, entity identity catalog, aliases, and world-to-catalog links.
3. **Projections (`lenslab_api/world.py`).** Timeline view, query results,
   evidence lookup, and typed property graph. Projections cite the envelope;
   they do not invent evidence.

## Store schema and migrations

The store metadata is in `store_meta(key='schema_version')` (also exposed as
`WorldStore.schema_version` and `store_schema_version` on `GET /v1/worlds`).

| Version | Change |
| --- | --- |
| 1 | `analyses` and `revisions` tables (immutable JSON snapshots). |
| 2 | Adds `store_meta`, `entities`, `entity_aliases`, `world_entity_links` tables/indexes. |

Migration rules:

- DDL is idempotent (`CREATE TABLE IF NOT EXISTS`) and runs on store open.
- Envelope JSON schemas remain immutable v3; store migrations never rewrite
  existing revision JSON.
- Future migrations must be additive or explicitly version-keyed in
  `WorldStore._migrate`; existing worlds must remain readable.
- Deleting a world cascades to its revisions and world-entity links; catalog
  canonical entities are deleted explicitly via `DELETE /v1/entities/{id}`.

## Revisions and corrections

Every analysis import or correction writes a new immutable revision and records
parent revision, reason, `changes`, and metadata. Supported correction kinds:

- `observation_correction` / `observations` — edit coordinates/timestamps or
  remove observations, then re-run the measurement kernel.
- `calibration_update` — replace planar calibration and recompute.
- `recompute` / `reanalyze` — re-run with new confidence/significance settings.
- `entity_update` — relabel or retype an entity in a copy.
- `add_hypothesis` — add a user-supplied competing event hypothesis with
  evidence observation IDs, optional participating entities, confidence, and
  uncertainty status. Competing hypotheses are retained alongside existing ones.
- `update_hypothesis` — change status/confidence/window; confirming requires a
  quantified uncertainty object.
- `remove_hypothesis` — remove a hypothesis from the new revision while the
  old revision still preserves it.

## Entity-resolution catalog

Endpoints:

- `POST /v1/entities` — create/update canonical entity (`canonical_id`,
  `entity_type`, `label`, `aliases`, `metadata`).
- `GET /v1/entities`, `GET/PATCH/DELETE /v1/entities/{canonical_id}`.
- `POST /v1/entities/resolve` — resolve exact canonical ID, alias, or
  case/format-normalized alias (`" Ball One "` → alias `"ball one"`).
- `POST /v1/worlds/{analysis_id}/entities/resolve` — map world-local entity IDs
  (e.g. `track-1`, `object-0:track-1`) to canonical catalog entities; missing
  canonical IDs are created with a `world::entity` alias when requested.
- `GET /v1/worlds/{analysis_id}/entities` — list world entities with catalog
  links and registration status.

Alias conflicts (same normalized alias on another canonical ID) return `409`.

## Graph projection

`GET /v1/worlds/{analysis_id}/graph?revision=N` (and `graph` inside
`POST /v1/world-view`) returns nodes for entities, observations, measurements,
event hypotheses, and calibrations, plus edges:

- `observation -> measurement` and `observation -> event_hypothesis` with
  predicate `supports` and cited evidence IDs.
- `event_hypothesis -> entity` with predicate `participant_entity`.
- `entity -> entity` for relationships with the relationship predicate.

## Multi-object namespacing

For `max_objects > 1`, each object still gets an independent v3 envelope, but
its observation, entity, calibration, measurement, relationship, and event IDs
are prefixed `object-<index>:` and all internal references are rewritten
consistently. This makes entities such as `object-0:track-1` and
`object-1:track-1` stable and collision-free while preserving the single-track
kernel contract.
