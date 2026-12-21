# V1 ownership matrix

Reviewed against the current V1 workflow. Ownership describes component boundaries and persisted authority.

| Surface | Writer | Readers and constraints |
|---|---|---|
| Simulation state | SUMO via TraCI | Sampling, controller and measurement collectors |
| Observation capture | Canonical capture and V1 publisher | Frozen run/cycle identity and payload |
| V1 outbox | SUMO publisher and delivery worker | Retry exact serialized events |
| Kafka observations | V1 outbox worker | Independent Projector and Raw V1 consumers |
| Orion traffic entities | V1 Projector | Spring current-run-safe reads |
| Raw transport ledger | Raw V1 consumer | Bronze reads persisted bytes and safe boundaries |
| Bronze semantic history | Bronze V1 worker | Silver consumes changes and invalidations |
| Silver valid measurements | Silver worker | Gold reads acknowledged source facts and journals |
| Gold rows/publications | Gold analytics writer | Dashboard reader performs SELECT and signature validation |
| Run archives/registry | Owning simulation runtime | Projector, Silver and Gold resolve verified run identity |
| Authentication/application state | Spring and PostgreSQL | Browser uses ADMIN session APIs |
| Control mutations | Spring proxy and Python command handling | SUMO applies commands at its drain boundary |
| UI state | React | Displays publication, freshness and measurement quality |

Schema ownership is shared across the producer and affected consumers. Active observation schemas live under `contracts/observation/` with the builder in `contracts/traffic_observation.py`. NGSI-LD projection shapes retain their entity-contract lineage. Entity Event V2 schemas remain available for historical interpretation.

The Dashboard uses Spring for application HTTP and reverse control. Development live telemetry uses Vite's `/live`, `/ws` and `/rl` proxies to Python 9090. Neither path grants the browser direct access to Kafka or ClickHouse.

Preserve manifests, original generations, archived topology, frozen delivery bytes, offsets and checkpoint identities through repair. Replay is isolated from the live authority. See the [V1 integration specification](V1_INTEGRATION_COMPLETION.md) and [Silver runbook](SILVER_RUNBOOK.md).
