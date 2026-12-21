# Current project documentation

Reviewed against the working tree on 2026-12-17. This index describes the V1 local demo and experiment stack. Versioned source schemas and implementation remain authoritative when a document disagrees with them.

## Reading order

| Document | Purpose |
|---|---|
| [Documentation review](DOCUMENTATION_REVIEW.md) | Source alignment, checks and remaining handover limits |
| [Project README](../../README.md) | Installation, Windows tasks and paired experiments |
| [Product scope](../../PRODUCT.md) | Users, goals and presentation constraints |
| [System architecture](SYSTEM_ARCHITECTURE.md) | V1 observations, realtime, analytics and reverse control |
| [Runtime manifest](FINAL_RUNTIME_MANIFEST.md) | Compose profiles, migrations and persistent authority |
| [Ports](SERVICE_PORTS.md) | Host/container endpoints |
| [Ownership](FINAL_OWNERSHIP_MATRIX.md) | Writers, readers and recovery boundaries |
| [Development guide](DEVELOPMENT_GUIDE.md) | Commands and verification boundaries |
| [V1 integration specification](V1_INTEGRATION_COMPLETION.md) | Lifecycle, publication, API and acceptance mapping |
| [Event contract](EVENT_CONTRACT.md) | Active wire contract and legacy separation |
| [Research analytics API](../../contracts/analytics-api-v1.openapi.yaml) | Current HTTP request and response shapes |
| [AI training overview](../../AI_Control_Traffic_Light/TRAINING_OVERVIEW.md) | Masked Double DQN, 73 inputs and two actions |
| [AI integration evidence](AI_V2_INTEGRATION.md) | Dated integration and paired-run results |
| [Gold memory runbook](../../de/clickhouse/README.memory.md) | Resource limits, scoped queries and prior acceptance |

## Start the current stack

From the repository root on Windows, use separate terminals for long-running processes.

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
task stack
task spring
task sumo
task fe
```

`task stack` enables `v1-raw`, `v1-bronze`, `v1-silver` and `v1-gold`. Plain `docker compose up -d` does not enable these profiled workers. Spring uses `local,analytics` on 8085. React/Vite runs from `frontend/` on 5173.

When reusing the original checkout's running Docker stack, follow the shared-stack section of the project README. Both checkouts use fixed container names and ports. Run archives and the live registry must be visible to Projector, Silver and Gold through the same mounted authority.

## Historical documents

Files under `phase-0` through `phase-4` record migration milestones. Entity Events V2 and Gold M1 documents describe retained legacy interfaces. Their old startup commands and ports do not override this index. A dated acceptance report establishes only the workload and boundaries it actually tested.

This documentation update does not start services, migrate a database, retrain policies or establish new runtime acceptance.
