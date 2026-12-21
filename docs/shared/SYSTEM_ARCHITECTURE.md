# System architecture for the V1 local stack

Reviewed against the working tree on 2026-12-17. Startup is defined by [Taskfile.yaml](../../Taskfile.yaml) and [docker-compose.yml](../../docker-compose.yml).

## End-to-end flow

```mermaid
flowchart TD
    SUMO[SUMO and TraCI] --> CAPTURE[Canonical sampling and measurement capture]
    CAPTURE --> OUTBOX[Durable SQLite V1 outbox]
    OUTBOX --> KAFKA[Kafka traffic.observations.v1]
    KAFKA --> PROJECTOR[V1 Projector]
    PROJECTOR --> ORION[Orion current context]
    ORION --> SPRING[Spring APIs]
    KAFKA --> RAW[Raw V1 ledger and ClickHouse]
    RAW --> BRONZE[Bronze V1 semantic history]
    BRONZE --> SILVER[Silver validity and measurement facts]
    SILVER --> GOLD[Gold analytics and publication barrier]
    GOLD --> SPRING
    SPRING --> UI[React Dashboard]
    UI --> CONTROL[Spring reverse control]
    CONTROL --> PYTHON[Python Control API and command drain]
    PYTHON --> SUMO
    SUMO --> STREAM[Direct live telemetry and RL status]
    STREAM --> PROXY[Vite live / ws / rl proxy in development]
    PROXY --> UI
```

## Components and authority

| Component | Responsibility | Authoritative state |
|---|---|---|
| SUMO/TraCI | Advance traffic and apply signal/scenario commands | Simulation clock, network and vehicle state |
| Canonical observation capture | Capture an internally consistent sampling cycle and source measurements | Run identity, archived topology and captured values |
| V1 outbox | Freeze, persist and retry the same serialized event | SQLite rows and delivery status |
| Kafka | Transport observations independently to consumers | Topic identity and partition offsets |
| V1 Projector | Project coherent current-run observations into Orion | Projector SQLite state plus verified run archive/registry |
| Orion | Serve current NGSI-LD entities | Current projected context |
| Raw V1 | Retain transport bytes, lineage and classification before commit | Raw SQLite ledger and ClickHouse Raw/quarantine |
| Bronze V1 | Resolve semantic identities, duplicates and conflicts | Bronze checkpoint, observations and change/invalidation journals |
| Silver | Build valid source measurements and lifecycle-aware analytical inputs | Silver checkpoint, journals, facts and source validity |
| Gold | Materialize metrics and publish a validated result revision | Gold checkpoint plus append-only rows/publications and signature views |
| Spring | Session authentication, application APIs, analytics and reverse control | PostgreSQL users/application state, upstream observations and published Gold |
| React | Present observations, evidence and supported commands | API responses with explicit freshness, publication and quality |

`traffic.observations.v1` carries `IntersectionObservation` envelopes with schemaVersion 1. V1 is the observation generation name. It is independent of the retained NGSI-LD entity contract version and the old Kafka Entity Event 2.0.0 contract.

## Realtime and historical analysis

Realtime follows Projector to Orion and Spring. Gold uses the Raw/Bronze/Silver branch and does not read Orion as its analytical source. Sensor-derived fields in realtime observations and source measurement-based Gold KPIs may have different scopes and definitions. Preserve their declared units and quality.

The Dashboard's application HTTP requests and control mutations use Spring. Development Vite additionally proxies `/live` and `/ws` to TraCI telemetry and `/rl` to read-only agent status on 9090. This implemented telemetry path is distinct from Spring reverse-control mutations. The browser does not query Kafka or ClickHouse directly.

## Adaptive control

The Python runtime loads compatible checkpoints and executes masked Double DQN inference through TraCI. Five configured agents share one simulation and exchange link-specific messages through an in-memory bus. Each has 73 inputs and two actions. Training, live inference and scientific evaluation are different workflows. See the [AI specification](../../AI_Control_Traffic_Light/TRAINING_OVERVIEW.md).

## Lifecycle and publication

A run owns an immutable manifest, archived topology, generation and registry identity. Normal shutdown may produce COMPLETE or STOPPED. Interrupted execution may remain INCOMPLETE. Current-run selection and archived analytical-run selection have different purposes.

With TCCS measurements enabled, Gold can publish acknowledged provisional operational prefixes. OFFICIAL evaluation requires its declared final interval and completeness. A successful comparison additionally checks both publications, source/result signatures, modes, seeds, network, demand, route provenance, measurement settings and cutoff. Neither an HTTP 200 nor a PUBLISHED prefix alone proves comparison readiness.

## Failure and preservation boundaries

Consumers persist their durable obligations before advancing the applicable offset or journal cursor. Delivery may repeat, so duplicates and conflicts are explicit. Missing archives or dependencies can produce unavailable/degraded states. Keep Kafka offsets, ledgers, checkpoints, manifests and data volumes when diagnosing failures.

The local stack uses one Kafka broker with replication factor 1. Resource and concurrency limits bound the shared ClickHouse workload. This topology describes a local demonstration and experiment environment without a high-availability claim.

[Runtime identities and migrations](FINAL_RUNTIME_MANIFEST.md) document the deployed source selections. V2 workers remain under explicit legacy profiles.
