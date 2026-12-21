# Active V1 observation delivery contract

The current local task workflow publishes IntersectionObservation schemaVersion 1 to `traffic.observations.v1`. The builder and validator are [traffic_observation.py](../../contracts/traffic_observation.py). The wire schema and metric meanings are documented under [observation/](../../contracts/observation/V1_CONTRACT.md).

| Concern | Current meaning |
|---|---|
| Grain | One declared intersection observation at a sampling cycle |
| Topic | `traffic.observations.v1` |
| Key | `simulationRunId:intersectionId` |
| Simulation clock | `simulationTimeSeconds` in seconds and `simulationStep` |
| Capture clock | `capturedAt` from immutable source capture |
| Identity | run, intersection and cycle-derived eventId |
| Payload integrity | payloadHash over canonical payload bytes |
| Topology | Archived projection-relevant topologyDigest |
| Ordering | Per partition key, without a cross-partition total order |
| Delivery | Durable local outbox with asynchronous retries and consumer idempotence |

The deterministic observation identity is SHA-256 of `1|runId|intersectionId|cycleSequence`. Canonical payload JSON uses sorted keys, Unicode, finite numbers and compact separators as defined by the implementation. A retry preserves the original serialized observation. Same-ID divergent content remains a conflict.

When TCCS measurements are enabled, declared analytics batches are attached to their stable owner observation. Terminal DRAIN captures and supplemental chunks are handled by the existing analytics schema and publisher. They do not imply a fresh complete realtime sampling cycle. Consumers must retain role, batch sequence and source completeness.

The V1 Projector resolves run selection and archived context. Raw V1 preserves transport bytes and lineage. Bronze performs semantic identity handling. Shared run lifecycle behavior is documented in [V1_INTEGRATION_COMPLETION.md](V1_INTEGRATION_COMPLETION.md).

## Historical Entity Events V2

`TrafficEntityObserved` 2.0.0, its RunStarted event and the `traffic.entity-events.v2` topics remain versioned legacy interfaces under `contracts/events/` and `phase-0/`. V1 observation delivery does not use their entity-per-record grain or RunStarted activation rule as its current-run authority. Existing schemas are retained for interpreting historical records and explicit legacy workflows.
