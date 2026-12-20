# Kafka topics for the current V1 local stack

Reviewed against `docker/kafka-init.sh` and `docker-compose.yml` on 2026-12-17.

| Item | Current local value |
|---|---|
| Image | `apache/kafka:3.8.1` |
| Mode | KRaft with one broker/controller |
| Host bootstrap | `localhost:29092` |
| Container bootstrap | `kafka:9092` |
| Data mount | `./data/kafka` to `/var/lib/kafka/data` |
| Init | Create missing topics and verify existing partition count/RF |

The active V1 workflow publishes IntersectionObservation to `traffic.observations.v1`. [The observation contract](../observation/V1_CONTRACT.md) defines its identity, key and payload. Raw V1 and the V1 Projector consume independently.

| Topic | Partitions | Role |
|---|---|---|
| `traffic.observations.v1` | 3 | Active V1 observations, key `simulationRunId:intersectionId` |
| `traffic.entity-events.v2` | 3 | Retained Entity Event 2.0.0 lineage |
| `traffic.entity-events.quarantine.v2` | 1 | Retained legacy quarantine transport |
| `traffic.entity-events.dlq.v2` | 1 | Retained legacy dead-letter transport |

For newly created topics, init supplies `cleanup.policy=delete`, `retention.ms=604800000`, `retention.bytes=1073741824` and `segment.bytes=134217728`, all with RF=1. Kafka's `retention.bytes` applies per partition, so it must not be presented as an exact 1 GiB cap for an entire three-partition topic. The script checks existing topic partition count and RF. It does not overwrite the existing retention settings.

Ordering is per partition key. There is no global cycle order across partitions. Consumers use explicit run/cycle/lineage identities and durable state. Invalid V1 records are classified by Raw's V1 ledger/quarantine boundary. The existence of a V2 quarantine/DLQ topic does not imply V1 uses the old event-routing path.

## Local deployment limits

RF=1 does not provide multi-broker redundancy. Kafka and its consumer ledgers have persistent state that must be preserved through repair. The Windows bind mount has a recorded topic-directory rename failure during diagnostic-topic deletion. See [the memory/recovery runbook](../../de/clickhouse/README.memory.md). Avoid applying destructive cleanup as a readiness repair.

The Entity Event 2.0.0 delivery/compatibility documents in this directory retain their historical interface scope. [The contract index](../README.md) and [current event overview](../../docs/shared/EVENT_CONTRACT.md) identify the current V1 path.
