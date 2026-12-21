# Current V1 runtime manifest

Reviewed against the working tree on 2026-12-17. The filename is retained for existing links. This manifest describes the current local V1 task workflow.

## Startup

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
task stack
```

The task enables `v1-raw`, `v1-bronze`, `v1-silver` and `v1-gold`. Plain Compose starts only unprofiled services and does not constitute the complete pipeline. Render the same profile set when inspecting startup configuration.

The V1 workflow selects MongoDB, Orion, context server, Dozzle, ClickHouse, Kafka, Kafka init, V1 Projector, V1 migration services, Raw V1, Bronze V1, Silver and Gold. V2 Raw/Bronze workers remain under `v2-legacy`. Replay and rollback services require explicit profiles.

## Migration order

| Stage | Selection |
|---|---|
| Raw | 006 |
| Bronze | 006 and 007 |
| Silver | 008 and 009 |
| Gold | 008, 009, 010 and 011, then configured Gold account provisioning |

`de/scripts/migrate_clickhouse.py` defines the selections. Migration 011 replaces two signature views without rewriting data tables. The shared overlay explicitly runs 011 after the original checkout's Gold migration entrypoint. Gold runtime processes data after migration and does not replace the migration service.

## Identities and persistent authority

| Item | Current selection |
|---|---|
| Main event | IntersectionObservation schemaVersion 1 |
| Main topic | `traffic.observations.v1` |
| Kafka image | `apache/kafka:3.8.1`, single-node KRaft |
| Kafka data | `./data/kafka` bound to `/var/lib/kafka/data` |
| Projector service/group | `orion-projector-v1` / `projector-v1-production-cutover` |
| Projector database | `/app/Visualize/artifacts/projector/v1-production.sqlite3` in a named volume |
| Run archive mount | `/app/Visualize/artifacts/runs` |
| Raw ledger | `/app/de/artifacts/kafka_raw_v1/ledger.sqlite3` |
| Bronze checkpoint | `/app/de/artifacts/bronze_v1/checkpoint.sqlite3` |
| Silver checkpoint | `/app/de/artifacts/silver_v1/checkpoint.sqlite3` |
| Gold checkpoint | `/app/de/artifacts/gold_v1/checkpoint.sqlite3` |
| ClickHouse | Named `clickhouse-data` volume, database `smart_traffic` |
| Application database | External PostgreSQL `traffic`, configurable by Spring |

The named volume's resolved name depends on the Compose project. Shared deployments retain the original project name and mounts. Recover the same authority rather than resetting offsets or deleting databases to bypass a fault.

## Processes outside Docker

Run `task spring`, `task sumo` and `task fe` in separate terminals from the project root. Spring uses `local,analytics` and 8085. Windows SUMO tasks use the shared-authority launcher. `task sumo-ai` requests ADAPTIVE with compatible checkpoints. Vite uses 5173 and proxies application APIs to 8085.

## Resource limits and working-tree completeness

The current ClickHouse files configure 4 GiB container memory, 3 GiB server memory and 1 GiB per query. Spring allows three concurrent ClickHouse queries. These are local resource choices, not measured maximum capacity. See the [memory runbook](../../de/clickhouse/README.memory.md).

The reviewed working tree includes untracked documentation, memory XML files, migration 011, `ResearchGoldSql.java` and acceptance helpers. A release must include referenced files together. This documentation update does not stage or commit them and does not certify a clean-clone deployment.

`task stack-shared` currently reapplies selected processor mounts. It does not itself recreate ClickHouse or execute every migration added to the overlay. Follow the explicit ClickHouse/migration instructions in the memory runbook when those changes need applying to an existing shared stack.
