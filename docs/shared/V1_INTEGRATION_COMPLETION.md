# V1 integration specification and acceptance map

Reviewed against the working tree on 2026-12-17. This page documents implemented boundaries and existing verification entrypoints. Its filename does not assert that every acceptance case was executed or that all deployment gaps are closed.

## Source map

| Concern | Implementation |
|---|---|
| Startup tasks | `Taskfile.yaml`, `scripts/start-shared-sumo.ps1`, `scripts/start-shared-stack.ps1` |
| Runtime and profiles | `docker-compose.yml`, `docker-compose.shared-ai.yml` |
| Observation schema/builder | `contracts/events/intersection-observation-v1.schema.json`, `contracts/traffic_observation.py` |
| V1 capture/outbox | `Visualize/app/traci_runner.py`, `Visualize/integration/kafka/v1_publisher.py` |
| Run lifecycle | `Visualize/runtime/` and archived run manifests/registry |
| Projection | `Visualize/tools/v1_projector_consumer.py` |
| Raw/Bronze/Silver | `de/kafka_raw/v1_consumer.py`, `de/bronze/`, `de/silver/` |
| Gold materialization | `de/gold_runtime/analytics_materializer.py`, `analytics_scheduler.py`, `repositories.py` |
| Gold SQL | `de/migrations/009_create_silver_analytics_v1.sql`, `010_create_gold_analytics_v1.sql`, `011_bound_gold_signature_memory.sql` |
| Research API | `server/src/main/java/com/traffic/server/analytics/controller/ResearchAnalyticsController.java` and corresponding service/repository |
| Session policy | `server/src/main/java/com/traffic/server/config/SecurityConfig.java` |
| Dashboard requests | `frontend/src/api/researchApi.ts`, `frontend/src/api/httpClient.ts`, `frontend/vite.config.ts` |
| AI | `AI_Control_Traffic_Light/agents/`, `environment/`, `config/rl_parameters.yaml` |

## Lifecycle and authority

Each run has a stable ID, generation, manifest and topology archive. Producer and consumers verify the declared participants and topology digest. Shared checkouts must publish into the archive root used by the active consumers. The active-run registry selects current realtime state. Historical research pages retain an explicitly selected run.

Outbox persistence precedes asynchronous Kafka delivery. A delivery timeout does not establish data loss or successful delivery. Use persisted delivery status and consumer boundaries. Raw tracks transport identity and bytes. Bronze tracks semantic event identity. Silver tracks valid sources, journal cursors, terminal measurement completeness and invalidations. Gold uses these sources to publish a result revision after its visibility checks.

## Metrics and publication

| Purpose | Meaning |
|---|---|
| DIAGNOSTIC | Explicit measurements over the available diagnostic interval |
| OPERATIONAL_60 | Published operational windows based on 60-second cadence |
| OPERATIONAL_300 | Published operational windows based on 300-second cadence |
| OFFICIAL | Declared evaluation interval with final publication eligibility |

Windows are half-open simulation-time intervals. Progressive or stopped runs can include a final operational window shorter than the nominal cadence. Zero, unavailable, not applicable, partial coverage and censored measurements retain distinct meanings. The manifest freezes the run's timing and measurement settings.

A source prefix can be PUBLISHED while final trip outcomes remain unavailable. OFFICIAL comparison requires final compatible evidence. A missing run has NOT_MATERIALIZED status. Dataset reads for a non-PUBLISHED run return an empty page with its publication state. Missing or changed signatures can invalidate a previously recorded publication. Read-before/read-after checks prevent returning mixed publication revisions.

Queue values from realtime E2/estimated sensor fields and Gold pooled monitored lane-time spatial queue have different scopes. `waiting_vehicle_count` is a count of vehicles. Completed-trip waiting/travel metrics are seconds and must be interpreted alongside completion and unfinished trips. API serialization does not recompute traffic formulas.

## Research HTTP contract

The current [OpenAPI](../../contracts/analytics-api-v1.openapi.yaml) describes five GET routes for policy, run list, run metadata, datasets and comparison. Spring requires the analytics profile and an authenticated ADMIN session using JSESSIONID. Vite proxies `/api` to 8085. Legacy Gold M1 routes remain gated by `app.analytics.legacy-enabled`, false in the analytics profile.

Pages contain at most 200 items and use zero-based `page`, fixed server page size and `hasMore`. Dataset IDs are evaluation, network, intersections, directions, lanes and movements. Direction filters use North/South/East/West and require an intersection. Time filters select published window boundaries without recomputing windows. Compare validates both current publications and required OFFICIAL evidence.

Comparison checks include mode, topology, definition, network/route hashes, demand/composition identity, seeds, measurement settings, warm-up, evaluation interval, planned/actual cutoff and route-generation provenance. A failed eligibility check returns HTTP 200 with `compatible=false`, reasons and no metric deltas. Dependency/query failures return 503. Only valid AVAILABLE/PARTIAL metrics are compared. Warnings retain partial quality and completed-trip selection effects.

## Runtime resource behavior

ClickHouse is bounded by the current XML/Compose configuration. Spring limits concurrent ClickHouse queries to three. Selected-run SQL places physical run/result filters before aggregation. Catalog validation includes only results referenced by current publications. It still validates source/result signatures. Historical rows and revisions remain stored.

These changes bound local workload. They do not define a general service-level capacity claim. See the [memory runbook](../../de/clickhouse/README.memory.md) for dated measurements and rollback.

## Acceptance cases

The following list is an acceptance map, not a new test report.

1. Render the V1 Compose profiles and verify migration dependencies.
2. Start idle services and distinguish readiness from publication availability.
3. Check shared archive root visibility across producer/Projector/Silver/Gold.
4. Start FIXED with an immutable run ID and archive.
5. Reject ADAPTIVE activation with missing/incompatible checkpoint.
6. Activate compatible 73-input/two-action inference and inspect applied actions.
7. Validate a frozen observation and unchanged retry identity/bytes.
8. Verify Raw persists before broker commit and preserves transport lineage.
9. Classify semantic duplicates and same-ID content conflicts in Bronze.
10. Recover Silver obligations and invalidation cursors without resets.
11. Distinguish live operational publication from final OFFICIAL availability.
12. Preserve interrupted-run identity and acknowledged source-prefix limits.
13. Read catalog through authenticated Spring and Vite proxy.
14. Page through all six datasets with one publication revision.
15. Check intersection/direction/window lane and movement filters.
16. Reject mixed publication revisions during a request.
17. Compare a matched OFFICIAL Fixed/Adaptive pair with quality warnings.
18. Return an explicit incompatible comparison for absent/ineligible runs.
19. Exercise concurrent catalog, comparison and dataset requests within resource limits.
20. Recover dependency outages while retaining data volumes, ledgers, checkpoints and offsets.

Existing entrypoints include the Python suites listed in [DEVELOPMENT_GUIDE.md](DEVELOPMENT_GUIDE.md), Java repository/service/controller/live parity tests, `scripts/verify_analytics_concurrency.py`, `scripts/verify_comparison_concurrency.py`, `scripts/run_official_comparison.py` and health tasks. The concurrency scripts require their retained local run IDs and environment. Do not treat ignored artifacts or untracked source as included in a clean clone.

## Evidence boundary

[AI_V2_INTEGRATION.md](AI_V2_INTEGRATION.md) records the completed single-scenario/seed OFFICIAL pair. The memory runbook records December 15 query/API checks. These dated reports are preserved as historical evidence. The December 17 documentation update performed source/spec/link checks only, without starting services, issuing migrations, running new simulations or retraining.
