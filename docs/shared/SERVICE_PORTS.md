# Current local service ports

Reviewed against the top-level Compose file, Taskfile and Vite configuration on 2026-12-17.

| Service | Host port | Container port | Health or access |
|---|---|---|---|
| Orion MongoDB | 27017 | 27017 | MongoDB protocol |
| Orion | 1026 | 1026 | `GET /version` |
| Context server | 3004 | 80 | `GET /datamodels.context-ngsi.jsonld` |
| ClickHouse HTTP | 8123 | 8123 | `GET /ping` |
| ClickHouse native | 9000 | 9000 | Native protocol |
| Kafka external | 29092 | 29092 | Kafka protocol |
| Kafka internal | None | 9092 | Container Kafka protocol |
| Raw V1 | 8097 | 8097 | `GET /health`, `/ready`, `/metrics` |
| Bronze V1 | 8098 | 8098 | `GET /health`, `/ready` |
| Silver | 8095 | 8095 | `GET /health`, `/ready` |
| Gold | 8096 | 8096 | `GET /health`, `/ready` |
| V1 Projector | 8094 | 8092 | `GET /health`, `/ready`, `/current-run` |
| Dozzle | 8090 | 8080 | Container log UI |
| Python SUMO Control API | 9090 | Host process | `GET /health`, `/rl/status` |
| Spring with `task spring` | 8085 | Host process | `GET /api/system/health` |
| React/Vite with `task fe` | 5173 | Host process | Browser UI and development proxy |
| PostgreSQL | 5432 unless overridden | External dependency | Database protocol |

Kafka init and migrations are one-shot services. Their successful completion is checked through container exit status rather than an HTTP port. V1 Raw/Bronze/Silver/Gold require their Compose profiles, selected together by `task stack`.

The profiled legacy Raw and Bronze services retain 8091 and 8092. They are not V1 readiness endpoints. Replay and rollback services are opt-in and have separate identities.

Host clients retrieve the context at `http://localhost:3004/datamodels.context-ngsi.jsonld`. Orion in Docker must use a URL reachable from its container, such as the local profile's `host.docker.internal` address.

Authentication details are in [server/README.md](../../server/README.md). A healthy infrastructure endpoint does not by itself establish that a selected run has a complete OFFICIAL publication.
