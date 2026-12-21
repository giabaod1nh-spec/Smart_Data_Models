# V1 runtime topology

The current flow and component responsibilities are maintained in [SYSTEM_ARCHITECTURE.md](SYSTEM_ARCHITECTURE.md). This page lists the network boundaries used by the local tasks.

| Connection | Address or transport |
|---|---|
| Host producer to Kafka | `localhost:29092` |
| Container consumers to Kafka | `kafka:9092` |
| Observation topic | `traffic.observations.v1` |
| Projector to Orion | `http://orion:1026` |
| Host Spring to Orion | `http://localhost:1026` |
| DE workers to ClickHouse | `clickhouse:8123` |
| Host Spring to ClickHouse | `127.0.0.1:8123`, database `smart_traffic` |
| Browser application HTTP | Same-origin `/api` through Vite to Spring 8085 |
| Browser live telemetry in development | Vite `/live`, `/ws` and `/rl` to Python 9090 |
| Browser control mutations | Spring `/api/control/**` to the Python Control API |

Projector, Silver and Gold must resolve the same run manifest and archived topology. Shared-checkout launchers discover the existing run bind mounts and set the producer artifact root accordingly.

See [SERVICE_PORTS.md](SERVICE_PORTS.md) for ports and [FINAL_RUNTIME_MANIFEST.md](FINAL_RUNTIME_MANIFEST.md) for persistent state. Old V2 topologies are historical migration material.
