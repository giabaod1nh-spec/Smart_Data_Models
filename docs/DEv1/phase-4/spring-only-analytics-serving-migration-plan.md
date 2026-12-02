# Spring-Only Analytics Serving Migration Plan

**Status:** implementation plan; no implementation or operational cutover authorized.

**Decision:** Spring Boot is the sole application backend for Analytics requests. The Java serving module will read the Python-owned SQLite publication authority read-only and verify immutable physical Gold rows in ClickHouse. It will not call the Python Gold Serving HTTP process and will not compute Gold KPIs.

**Observed checkout:** branch `codex/phase-1-v1-raw`, HEAD `4f9db82e63f268755e31d6c65f7cb621df4cb8b6`. The worktree contains local, uncommitted P1–P4 implementation changes in Gold runtime/Reader, schema, SQL engine, ClickHouse adapters, tests, and scripts. Git history does not contain a P1–P4 completion commit, and no P1–P4 acceptance report/artifact was found in the inspected phase-4 docs or test tree. Source and opt-in test definitions establish a concrete local implementation contract, but do not establish that the full P1–P4 acceptance suite ran or that production deployment uses it. This plan records that distinction; it does not treat a source file or the Project Owner’s completion statement as test evidence. Only this document is modified by this task.

## 1. Scope and boundary

Move the `de.gold_serving` serving application and its read-side uses of `de.gold_runtime` into internal Spring components. Preserve the public `/api/analytics/v1` contract in `contracts/gold-serving-api-v1.openapi.yaml`. Keep Python simulation and Data Engineering owners, writers, and pipelines intact.

The Dashboard must still reach Analytics only through Spring. The inspected React module `frontend/src/api/analyticsApi.ts` calls the existing `/api/analytics/...` mart routes (without `/v1`); a repository search found no React caller for `/api/analytics/v1`. Those routes are served by separate Java mart controllers and do not currently consume the new published `GoldReader` output. The migration must preserve the v1 public contract while retaining the current React routes. Connecting those React routes to the newly published Gold is a separate data/DTO compatibility dependency described in §4; do not silently claim the FastAPI proxy removal accomplishes that integration.

Out of scope: SUMO/TraCI; the Simulation Control API (including port 9090); Spring reverse-control; Kafka producer, Projector, Realtime; Orion-LD; Outbox; Raw/Bronze/Silver consumers; Gold KPI computation, writer, sealing, orchestration and SQLite publication CAS; public contract redesign; React redesign; database migration. Do not remove the separate Python Gold runtime or simulation-control process.

## 2. Architecture

### Current observed request path

```text
React Dashboard
  ├─ existing /api/analytics/... routes ───────────────┐
  └─ Gold v1 contract /api/analytics/v1/... (where used)│
                                                       v
                                             Spring Boot Analytics API
                                                       |
                                          WebClient HTTP proxy (conditional)
                                                       | 127.0.0.1:18095
                                                       v
                                           Python FastAPI Gold Serving
                                                       |
                                          Python GoldService / GoldReader
                                                /              \
                               SQLite effective pointer     ClickHouse rows
```

`GoldServingController`, `GoldServingService`, and `GoldServingClient` make the v1 path a Spring-mediated proxy. The client adds internal bearer auth, validates the response shape, translates upstream failures, and enforces timeout/admission. The actual publication selection, verification, projection, sessions, and pagination live in Python.

### Target

```text
React Dashboard
  ├─ existing /api/analytics/... routes (preserved)
  └─ Gold v1 contract /api/analytics/v1/...
                    |
                    v
             Spring Boot — sole app backend
                    |
             Spring Analytics API
                    |
             Java Gold Serving module
                    |
          Java Gold Authority Reader
             /                  \
 SQLite publication authority   Java physical Gold Reader
  (Python-owned, read-only)       (ClickHouse read-only)
```

There is no HTTP call from Spring to Python Gold Serving. Python remains the owner of simulation and Data Engineering, including Gold computation and publication writes.

## 3. Source-backed inventory and Java responsibility mapping

| Current source responsibility | Observed behavior | Proposed Java home |
|---|---|---|
| `de/gold_serving/app.py:create_app`, middleware and routes | Internal bearer check occurs before route/query work; validates request IDs; `X-Request-Id`, `Cache-Control: no-store`; health, runs, run detail, publication, overview, intersection detail, readiness; translates failures; applies 2s metadata/8s data worker limits; page JSON ceiling 512 KiB. | Existing `serving/GoldServingController` becomes direct controller; `GoldServingService` calls internal Java services. Retain public `/api/analytics/v1` request semantics and response envelope. Move deadlines, request correlation, no-store headers, and readiness to Spring filters/advice. Remove internal bearer authentication on the private in-process call; retain Spring ADMIN session security. |
| `de/gold_serving/service.py:header`, `Clients`, `RegisteredReader`, `GoldService` | Owns two-client ClickHouse pool, source/registry binding, reader/query cache, run catalog/detail, selection resolution, publication token, overview, cache pages, intersection detail and consistency rechecks. | `GoldServingService` as orchestration; `GoldAuthorityReader`, `GoldPhysicalGoldReader`, `GoldSelectionService`, `GoldProjectionService`, `GoldSelectionSessionStore`. Share existing `ClickHouseQueryExecutor` only after adding the needed read-only, bounded, exact-row methods. |
| `de/gold_serving/registry.py:read_json`, `Entry`, `Registry`, `OwnedClient`, `bounded_http_pool` | Operator JSON with duplicate-key and byte checks; run identity/hash and manifest attestation; checkpoint isolation/schema/runtime-binding checks; source applicability; loopback-only ClickHouse target and credential env references; read-only user verification; bounded HTTP driver pool. Registry is routing/attestation, not publication authority. | Replace operator registry with validated Spring configuration describing approved run/checkpoint/target identities. Keep only source qualification checks that are required by output contract. Java must verify configured identity against SQLite on every bounded authority open; never let request parameters select filesystem paths or CH targets. Keep CH credentials as secret references and enforce ClickHouse read-only mode. |
| `de/gold_serving/selectors.py:parameters`, `integer`, `run_key`, `token`, `Query.resolve`, `selection_query` | Rejects duplicate/unknown params and malformed values; only 60/300-second windows; `FOLLOW_LATEST` or `HISTORICAL`; ranges `LAST_5M/15M/30M`, `CUSTOM`, `FULL_RUN`; aligned ticks; at most 120 windows; page size 1–12. | `GoldSelectionRequest` parser/validator in Java, preserving status/code mapping and all boundaries. |
| `de/gold_serving/sessions.py:Tokens`, `Sessions` | HMAC-SHA256 signed canonical token; separate secret >=32 bytes; session instance binding; at most two sessions, 8 MiB encoded each, 60-second expiry; page/detail cursor offset and intersection ownership validation. No durable session state. | Bounded in-memory `GoldSelectionSessionStore`; signed, versioned opaque selection/cursor values. Revalidate SQLite selection fingerprint on every page and detail request. Process restart invalidates all handles as today; return `SELECTION_EXPIRED` (410). |
| `de/gold_serving/admission.py:BoundedWorkers` | Two metadata workers and two data workers; timed waiting does not release a worker slot until the underlying task ends; close waits boundedly for completion. | Spring bounded executor/semaphore with request deadlines and cancellation-safe permit release; set bounded CH pool and query concurrency separately. |
| `de/gold_serving/privileges.py:verify_read_only`, `errors.py:ServingError/physical_failure` | CH read-only privilege probe and public-safe exception translation. | `GoldPhysicalGoldReader` startup/readiness probe and domain exception hierarchy translated through `GoldServingAdvice`/existing error envelope. |
| `de/gold_runtime/business_reader.py:GoldReader` | SQLite read-only connections, run catalog, effective-result join, scope/result/obligation/generation checks, canonical payload and row-manifest checks, exact CH row comparison, complete window selection, stale-selection retry, overview/trend/persistence/intersection detail functions. | `GoldAuthorityReader` + `GoldPhysicalGoldReader` + `GoldProjectionService`. Do not substitute `ClickHouseGoldKpiRepository`, `ClickHouseGoldWindowRepository`, or `ClickHouseGoldSignalRepository`; those target existing marts and do not implement this authority fence. |
| `de/gold_runtime/business_selection.py:CompositeGoldQuery`, `read_many_exact`, `Selection`, `validate_population`, `project_overview`, `run_snapshot`, DTO helpers | Authority snapshots and fingerprints; bounded result-ID reads in chunks of 12; range/gap projection; population validation against schedule; run summaries and DTO projection. | `GoldSelectionService`, `GoldPublicationSnapshot`, `GoldProjectionService`, and explicit response records. Port DTO fields and null/status semantics from current functions/contracts, not by reusing legacy mart DTOs. |
| `de/gold_runtime/business_publication.py:result_rows`, `_manifest`, `_population_digest`, `BusinessPublisher` | Writer-side payload-to-row projection and manifest digest; SQLite publication/recovery/CAS. Reader imports the shared row projection and manifest helpers. | Serving port only read-side canonical row decoding and independent manifest verification. Do not port/modify `BusinessPublisher`, `save_computed`, recovery, claims, or publication CAS. Freeze shared Python fixtures before Java port. |
| `de/gold_runtime/business_state.py:BusinessState`, `_verify_canonical`, schema | Python writer transaction, checkpoint ownership/isolation, immutable payload checks, business tables, pointer advancement. | Java has no state/writer equivalent. Read via explicit SQLite JDBC read-only connection, supported schema adapters, short snapshots only. |
| `de/gold_runtime/business_clickhouse.py:IsolatedClickHouseRows` | Local P1–P4 source defines three immutable published-result tables `gold_v1_{direction,intersection,network}_window`; base fields `result_id FixedString(64), row_key FixedString(64), row_hash FixedString(64), payload_json String`; `MergeTree ORDER BY (result_id,row_key,row_hash)`. The current Python adapter explicitly restricts its database to `stage_a_probe_<16 hex>`. | Port the exact result-row reader contract. The logical table/row contract is source-backed; production database name, deployment grants and full acceptance status remain unproven by this checkout. |
| `de/gold_serving/main.py:main` | Available-memory startup guard (2.5 GB), registry/secrets, uvicorn loopback `127.0.0.1:18095`. | Remove this serving process requirement after S4. This does not remove any other Python server. |

### Existing Spring components

| Spring source | Plan |
|---|---|
| `analytics/serving/GoldServingController.java` | Keep route ownership and request-validation contract; replace `forward()` with direct `GoldServingService` methods. Retain `/runs`, `/runs/{key}`, `/publication`, `/overview`, `/intersections/{intersectionId}`, `/readiness`; only internal Python health goes away. |
| `GoldServingService.java` | Replace proxy timing/client calls with Java selector/reader/projection orchestration and metrics. |
| `GoldServingClient.java`, `GoldServingConfig.java` | Remove after direct-service cutover; no WebClient, loopback URL, internal token, connection pool, or upstream protocol validation for Gold serving. The separate reverse-control WebClient is out of scope. |
| `GoldServingAdvice.java`, `GoldServingCorrelationFilter.java`, `GoldServingFailure.java` | Extend/retain where they provide v1 correlation, `no-store`, error envelope and retry headers; remove upstream-specific failure cases and keep session/admin security behavior. Avoid broad changes to shared security. |
| `ClickHouseQueryExecutor`, `ClickHouseClientConfig`, `AnalyticsProperties` | Reuse compatible JDBC datasource, credentials, timeout configuration and read-only setting; extend with exact physical row reads, row/byte limits, connection/session concurrency, and schema contract checks. Do not reuse legacy-mart query repositories as the publication reader. |
| `GoldWindowRepository`, `GoldKpiRepository`, `GoldSignalRepository` and current controllers/services | Preserve the existing non-v1 mart API and frontend behavior. They are not the replacement authority reader. |
| `SecurityConfig`, `ApiResponse`, `GlobalExceptionHandler` | Keep `/api/**` ADMIN role and existing `{status,data,message}` envelope. Gold v1 may retain its established structured error body from `GoldServingAdvice`, per OpenAPI; preserve actual public wire compatibility rather than normalizing envelopes. |

## 4. Endpoint and API contract matrix

The source of truth is `contracts/gold-serving-api-v1.openapi.yaml`; the internal contract is `contracts/gold-serving-internal-v1.openapi.yaml`. Spring's public controller translates `/readiness` to the internal `/ready` route. Public access uses the existing ADMIN `HttpSession` security (`SecurityConfig`); internal bearer authentication disappears when the call is in-process.

| Public route | Request | Response / behavior | Java owner |
|---|---|---|---|
| `GET /api/analytics/v1/runs` | optional `limit` 1–25 (default 10), signed `cursor` | catalog items, `nextCursor`, `registryVersion`; catalog cursor expires in 60s and rejects changed registry | catalog service + authority reader |
| `GET /api/analytics/v1/runs/{key}` | 64-char lowercase hex run key | run identity/summary and pressure definition | authority reader + projection |
| `GET /api/analytics/v1/publication` | `runKey`, `duration`, `mode`, optional selected/range fields; conditional `If-None-Match` | selected publication metadata, ETag/304, `X-Verified-At`; no physical metric scan; token binds current authority fingerprint | selection service |
| `GET /api/analytics/v1/overview` | selection fields plus `pageSize` (1–12), optional `publicationToken` and `cursor` | overview, KPI/ranking/analysis/timeline/heatmap/trends/persistence/context/quality; first page carries selection token and next cursor | selection + projection + session store |
| `GET /api/analytics/v1/intersections/{intersectionId}` | required `selectionToken`, optional `cursor`; path max 256 | selected intersection directions, direction metrics, page timeline/trends/context | session store + projection |
| `GET /api/analytics/v1/readiness` | none | READY/NOT_READY; 503 when dependency probe fails; authority/ClickHouse/entry status | readiness service |
| Internal only `GET /internal/gold/v1/health` | bearer required | adapter `UP`, liveness only | removed with FastAPI; Spring liveness remains its standard health mechanism |

Headers: preserve request ID validation/generation, `X-Request-Id`, `Cache-Control: no-store`, ETag and `X-Verified-At` for publication, and retry headers where the contract has them. Preserve status and error code including invalid query/run/range/cursor, missing run/window/intersection, changed selection/cursor, expiration, reprocessing/no-publication states, query budget, busy/timeout, authority integrity/locked/unavailable, physical manifest incomplete/divergent, ClickHouse unavailable, and generic internal failure. Error messages must not disclose SQL, paths, credentials, stack traces, or raw upstream text.

### Projection compatibility

Port response keys and semantics from `business_selection.py` (`run_identity_dto`, `timeline_dto`, `context_dto`, `metric_dto`, `run_summary_dto`, `overview_dto`, `intersection_dto`, `empty_overview_dto`) and the OpenAPI schemas. Preserve metric statuses (`OK`, `NOT_APPLICABLE`, `CALIBRATION_REQUIRED` and quality/slot states), nullable values, selected-window deltas, selected-outside-range semantics, and identity lineage. SQL-v2 may change the producer, not these consumer-facing DTOs without a separately approved contract change.

### Dashboard route and source mapping

The two API families are distinct and must not be merged as part of FastAPI removal. The existing React wrapper `frontend/src/api/analyticsApi.ts` calls the first family. The new Gold Serving routes are implemented by the conditional Spring proxy controller but have no caller in the inspected React source. Current new Gold output is not yet wired into the legacy Java repositories.

| React/public endpoint | Current Java controller → service → repository | Current physical source | After this migration / contract status |
|---|---|---|---|
| `GET /api/analytics/intersections/{id}/windows` | `IntersectionAnalyticsController.windows` → `IntersectionAnalyticsService` → `GoldWindowRepository.findIntersectionWindows` | `gold_mart_intersection_window_summary` | Keep URL/DTO. No current read from published `gold_v1_intersection_window`. Mapping simulationRunId/scenarioId to a registered immutable run and preserving its DTO requires separate compatibility work. |
| `GET /api/analytics/intersections/{id}/directions/windows` | `IntersectionAnalyticsController.directionWindows` → `IntersectionAnalyticsService` → `GoldWindowRepository.findDirectionWindows` | `gold_mart_direction_window_summary` | Keep URL/DTO. Published `gold_v1_direction_window` has related metric rows but is not proven to provide every legacy field/semantics. Separate compatibility work required before claiming it is backed by new Gold. |
| `GET /api/analytics/intersections/{id}/comparisons` | `IntersectionAnalyticsController.comparisons` → `IntersectionAnalyticsService` → `GoldWindowRepository.findComparisons` | `gold_fact_traffic_comparison` | Keep URL/DTO. No equivalent persisted comparison table is produced by the accepted row contract; mapping to Java historical projection needs explicit parity work. |
| `GET /api/analytics/intersections/{id}/trends` | `IntersectionAnalyticsController.trends` → `IntersectionAnalyticsService` → `GoldWindowRepository.findComparisons` | `gold_fact_traffic_comparison` | Keep URL/DTO. The v1 serving projection has trends but its response contract differs; direct replacement is not established. |
| `GET /api/analytics/congestion` | `KpiAnalyticsController.congestion` → `KpiAnalyticsService` → `GoldKpiRepository.findCongestion` | `gold_mart_congestion_window` | Keep URL/DTO. New published rows include traffic metrics but do not prove equivalent legacy congestion status/explanation fields. Separate mapping/parity required. |
| `GET /api/analytics/priority` | `KpiAnalyticsController.priority` → `KpiAnalyticsService` → `GoldKpiRepository.findPriority` | `gold_mart_priority_window_ranking` | Keep URL/DTO. No equivalent general priority ranking is in the three-grain published row DTO. Do not derive a new ranking without contract approval. |
| `GET /api/analytics/signals/operation-windows` | `SignalAnalyticsController.operationWindows` → `SignalAnalyticsService` → `GoldSignalRepository.findSignalWindows` | `gold_mart_signal_operation_window` | Keep URL/DTO. Signal operation output is absent from the new result-row contract; remain on current source unless a separate compatibility project supplies equivalent published data. |
| `GET /api/analytics/network/windows` | `NetworkAnalyticsController.windows` → `KpiAnalyticsService.networkWindows` → `GoldWindowRepository.findNetworkWindows` | `gold_mart_network_window_overview` | Keep URL/DTO. New `gold_v1_network_window` is related but legacy fields and DTO equivalence are unproven. |
| `GET /api/analytics/v1/{runs,publication,overview,intersections,readiness}` | `GoldServingController` → proxy `GoldServingService`/`GoldServingClient` | Python `GoldReader` selects SQLite `business_*` publication, then verifies `gold_v1_*_window` in ClickHouse | Replace proxy with direct Java reader/service; keep URL, v1 DTOs and status semantics. This is the FastAPI-removal scope. |

**Finding:** The current Dashboard does not consume the new Gold Serving contract or the P1–P4 published result rows. Keep the v1 Spring API and legacy React API as distinct contracts. The smallest safe plan is to remove the redundant v1 Spring→FastAPI hop while preserving legacy mart routes and their data source. If the product requirement is that those React routes display P1–P4 published results, that requires a separate, explicitly scoped compatibility work item: run identity resolution, field/status mapping, absent signal/priority/comparison semantics, and DTO parity acceptance. It is a dependency for the broader “Dashboard displays the new published Gold” outcome, not a reason to merge APIs or expand the FastAPI-removal change silently.

## 5. Authority, identity, and physical verification design

### SQLite authority reader

1. Add a pinned `org.xerial:sqlite-jdbc` dependency to `server/pom.xml`; use JDBC directly, never Hibernate/JPA. The serving datasource is read-only (`mode=ro`/driver-supported equivalent plus `PRAGMA query_only=ON`), validates the configured absolute file and isolation marker/identity, and has a short busy timeout. Java never creates tables, runs migrations, checkpoints, vacuums, writes leases, or opens a writer transaction.
2. At configuration validation, bind a configured run key and expected run identity to an explicit checkpoint. Validate the required schema/version and runtime binding. Do not accept request-controlled path, database, namespace, target, or secret values. The current registry only accepts the `live` namespace and its checkpoint must be an allocated `stage-a-gold-*` directory; preserve the approved live-only scope unless an accepted Gold contract changes it.
3. Port the effective selection join in `GoldReader._select`: `business_scope.result_id` must point to a matching `business_result` and scope; `business_publication.state='PUBLISHED'`; `business_obligation.state='COMPUTED'`; matching `core_window` generation and completed `core_work` identity; `core_binding.namespace`; supported definition/source/coverage. The pointer (`business_scope`) is the authority. A ClickHouse row alone is never eligible.
4. A metadata snapshot pins run/schedule/runtime/cursors, the selected effective rows, gap/hold states, and a canonical fingerprint. Keep each SQLite read transaction short. Read and close one transaction, query ClickHouse, then open a second short SQLite transaction to recompute the full fingerprint. Never hold SQLite across ClickHouse I/O.
5. If a row is corrupt while the fingerprint is stable, fail integrity. If the authority fingerprint changes during physical read, retry once where current Python does, otherwise return `SELECTION_CHANGED`/stale cursor; never return mixed revisions. For FOLLOW_LATEST, re-check the selected latest start before response. Historical selections are pinned to the explicitly requested window/range but still revalidate their full authority fingerprint.
6. Treat SQLite lock/busy as retryable service unavailability, missing/permission-denied authority as unavailable, malformed schema/hash/FK/identity as authority integrity. Enforce query deadline with JDBC query/progress cancellation where feasible; do not let timeout release concurrency capacity until the JDBC call ends.

**Local implemented checkpoint contract:** `IsolatedBusinessStore` upgrades the isolated Business database to SQLite `PRAGMA user_version=3`. The v3 migration rebuilds the obligation/result/publication/verification FK chain while preserving v2 rows, `business_scope` pointer values, and old payload bytes; it installs partial uniqueness indexes and an identity guard. This is an opt-in isolated Stage A store (`stage-a-gold-*` + identity marker); the ordinary `GOLD_CHECKPOINT_PATH=/app/de/artifacts/gold_v1/checkpoint.sqlite3` in Compose is not shown to be this v3 authority.

Relevant tables/columns:

- `business_scope(id, next_revision, result_id, epoch)` is the effective pointer and revision allocator.
- `business_result(id, obligation_id, scope_id, revision, payload, payload_hash, row_manifest, manifest_hash, codec)` stores immutable canonical result and manifest bytes.
- `business_publication(result_id, state, attempts, claim_token, retry_at)` records publication lifecycle; only `state='PUBLISHED'` is servable.
- `business_publication_verification(result_id, claim_token, manifest_hash, scope_epoch, verified_at)` is writer evidence. Publication moves scope pointer only after physical result verification and CAS against scope epoch.
- `business_obligation(id, window_id, generation, work_id, input_hash, binding_id, scope_id, definition_set, source_semantics, coverage_policy, population_digest, metadata_digest, codec, state, projection, projection_hash, remaining_reserve, created_at, identity_version, computation_version, sealed_input_hash, pressure_compute_mode)`; v3 identity fields default legacy rows to v1/`python_v1`/NULL/NULL. Identity-v2 requires `computation_version='clickhouse_gold_v1'`, 64-char sealed hash and one allowed Pressure mode.
- `core_window`, `core_work`, `core_binding`, `business_observation_schedule`, `business_metadata_cursor`, `business_hold`, `business_runtime_binding`, and metadata-dirty state provide current generation/work/binding, run schedule and gap fences.

Reader eligibility in `GoldReader._select` is concrete: join `business_scope s` to `business_result r` by `s.result_id=r.id AND r.scope_id=s.id`; join `business_publication p` with `p.state='PUBLISHED'`; join obligation `o` by result obligation with `o.state='COMPUTED'`; match window id and generation; match completed `core_work` on window/generation/work_id/input_hash and `state='COMPLETE'`; match `core_binding` and namespace; constrain run, duration, aligned interval, verified definition set `stage_a_verified_v2`, source semantics `silver_observation_metadata_v1`, and coverage `isolated_strict_v1`. A newer published-but-not-current obligation may make FOLLOW_LATEST report `REPROCESSING`; a null or stale scope pointer never qualifies. Preserve the writer's verification/CAS proof: Java does not read intermediate PENDING/WRITING publication rows.

Current evidence supports legacy schema v2 identity and schema-v3 compatibility logic in source/tests. It does **not** establish an accepted production deployment of v3 or a host-readable live checkpoint. S0 records the fields above and S1's access test gates progress; neither changes the Python writer or migrates an existing DB.

### Canonical identity and hash vectors

`de/silver/incremental_contract.py:canonical_bytes` calls RFC 8785 JCS over the projected value; `canonical_hash` is lowercase SHA-256 of those exact bytes. `_verify_canonical` requires byte-for-byte JCS equality before checking digest. Port using a tested RFC 8785/JCS implementation and checked-in cross-language vectors, not Jackson's default object serialization. The saved canonical payload bytes and manifest bytes are immutable.

Preserve these exact local implementation rules (tests in `test_business_schema_v3.py` assert v1 identity remains unchanged):

- Scope (both identity versions): `canonical_hash(["stage-a-scope-v1", namespace, binding_id, window_id, definition_set, source_semantics, coverage_policy])`.
- Obligation v1: `canonical_hash(["stage-a-obligation-v1", namespace, binding_id, window_id, generation, work_id, input_hash, definition_set, source_semantics, coverage_policy, population_digest, metadata_digest, 1])`.
- Obligation v2: `canonical_hash(["stage-a-obligation-v2", namespace, binding_id, window_id, generation, work_id, input_hash, definition_set, source_semantics, coverage_policy, population_digest, metadata_digest, "clickhouse_gold_v1", sealed_input_hash, 1])`; `pressure_compute_mode` is sealed on the row and validated against definition, but is not an additional item in this identity array.
- Verified input: `canonical_hash(["gold-verified-input-v1", obligation_id, "clickhouse_gold_v1", sealed_input_hash])`.
- Result ID (both obligation versions): `canonical_hash(["stage-a-result-v1", obligation_id, revision, 1])`; result and obligation codecs are 1; canonical result document `codec_version` is 1. V2 does not replace historical IDs or rewrite v1 results.
- Row key: `canonical_hash(["stage-a-row-v1", grain, intersection, direction])`.
- Row hash: SHA-256 of canonical physical `payload_json` bytes. Manifest bytes are RFC 8785 JCS of sorted `[grain,row_key,row_hash]` arrays; manifest hash is SHA-256 of those bytes. `payload_hash` is SHA-256 of canonical result payload bytes. All hashes are lowercase hex.
- The result payload and row manifest are each limited to 32 KiB in current Python; physical result has at most 23 expected rows. Current exact-row read permits inspection to `2 * MAX_ROWS + 1` to detect excessive duplicates.

Pressure modes in schema are `sql_decimal_v1`, `python_decimal_v1`, and `disabled_v1`. `BusinessSqlEngine.objects` validates the pinned mode and sealed input; the present code explicitly rejects `sql_decimal_v1` until exact Decimal parity is accepted. Therefore schema support for a mode is not proof that the mode is enabled for production. Physical v2 acceptance must exercise the actually enabled mode; do not silently enable SQL Decimal parity.

### ClickHouse physical Gold reader

1. Distinguish the **verified SQL inputs** from the **published Gold results**. Migration `009_create_gold_verified_analytics_v1.sql` declares `smart_traffic.gold_verified_direction_fact_v1`, `gold_verified_window_manifest_v1`, and `gold_verified_window_member_v1`; `VerifiedInputMaterializer` populates these in a disposable `stage_a_probe_*` database and `BusinessSqlEngine` snapshots them into temporary ClickHouse tables for SQL computation. They are inputs/provenance, not Java serving tables.
2. The immutable published result contract is three tables `gold_v1_direction_window`, `gold_v1_intersection_window`, `gold_v1_network_window`, with base columns `result_id FixedString(64), row_key FixedString(64), row_hash FixedString(64), payload_json String`, `MergeTree ORDER BY (result_id,row_key,row_hash)`. The current DDL adds typed `MATERIALIZED` projections for intersection/direction IDs, start/duration/definition/pressure severity; each of nine KPI values with valid/expected/status; integer counts (`moving_count`, `stopped_count`, `ratio_vehicle_count`, `load_vehicle_count`, `time_slots`); and sufficient stats (`weighted_speed`, `queue_sum`, `occupancy_sum`). `verify_typed` compares these projections to payload-derived values. `GoldReader` integrity relies on the four base columns and immutable payload; typed projections are an additional physical audit. `IsolatedClickHouseRows` only accepts database regex `stage_a_probe_[0-9a-f]{16}` and creates these tables in that isolated database. Java must query the configured accepted database and these exact table names only; no production database name/credential configuration is evidenced in source.
3. Query every grain with a parameterized exact `result_id FixedString(64)` predicate. Verify `row_key` and `row_hash` are lowercase 64-hex; payload length is positive and <=32 KiB; `SHA256(payload_json bytes)==row_hash`; payload bytes are canonical JCS. Reconstruct expected physical rows from SQLite result payload using the row-key domain and, for verified definition, append `window_start_us`, `window_duration_s`, `definition_set`; recompute manifest bytes/hash and compare exact row set. Require expected set with max 23 rows (direction/intersection/network across full registered population). Extra key, wrong grain, conflicting payload, invalid hash, missing rows or manifest mismatch fails closed.
4. Duplicate semantics in the current Python Reader: same key with the same expected payload is collapsed as one logical row; conflicting/extra rows fail; total inspected rows greater than `2 * 23` fails. Do not use `FINAL`, `argMax`, or SQL `DISTINCT` to conceal physical duplicates. The Java acceptance suite must match this behavior exactly unless a new versioned contract is approved.
5. Readiness performs read-only privilege/ping and schema inspection (`LIMIT 0`), not metric scans. A pointer-authorized result with missing physical rows is `GOLD_MANIFEST_INCOMPLETE`; divergence is `GOLD_MANIFEST_DIVERGENT`. The `gold_verified_*` input tables are never used to serve Dashboard response rows.

### ClickHouse read-only enforcement

Use separate Spring Gold Reader credentials injected as `GOLD_SERVING_CH_USER` and `GOLD_SERVING_CH_PASSWORD` (or their documented Spring property aliases); they must not equal or reuse Gold writer credentials. Configure `app.gold-serving.clickhouse.user`, `.password`, `.host`, `.port`, `.database`, `.connect-timeout-ms`, `.query-timeout-ms`, `.max-rows`, `.max-payload-bytes`, and `.max-concurrent-queries`. The host/database are fixed deployment config, never request inputs. Compile-time table allowlist is exactly the three published `gold_v1_*_window` tables. Parameterize result ID and all value predicates; identifiers come only from that allowlist.

Provision a ClickHouse role/user with SELECT only on the three configured result tables and narrowly required read access to `system.tables`/`system.columns` for readiness. It receives no INSERT, ALTER, CREATE, DROP, TRUNCATE, OPTIMIZE, or grant privileges. Do not treat `app.analytics.clickhouse.read-only=true` or a JDBC query setting as authorization proof. Acceptance must use the actual Spring credential: SELECT the three tables succeeds; INSERT/ALTER/DROP attempts against each result table fail with authorization denied; an unrelated table and intermediate `gold_verified_*` tables are inaccessible; credential introspection confirms no inherited writer grant. Set JDBC connection/query timeouts, explicit page/result byte limits, and bounded concurrency; translate CH auth/schema failures to a non-retryable configuration/integrity readiness failure and connectivity/timeouts to existing unavailable/timeout codes.

### Deployment and checkpoint access

Compose currently gives `de-gold-runtime` `GOLD_CHECKPOINT_PATH=/app/de/artifacts/gold_v1/checkpoint.sqlite3`, mounted from repository-relative `./de/artifacts/gold_v1`; on this Windows workspace the corresponding host path is `D:\DATN\Smart_Data_Models\de\artifacts\gold_v1\checkpoint.sqlite3`. Spring runs on the host via `Taskfile.yaml`. However, P1–P4's `IsolatedBusinessStore` rejects ordinary `gold_v1` paths and requires an allocated `stage-a-gold-*` directory plus marker. No configuration linking the Compose runtime checkpoint to a compatible v3 Business authority was found. Do not point Java at the ordinary runtime file until schema/authority inspection proves it contains the expected Business tables and identities.

Spring property: `app.gold-serving.authority.checkpoint`, injected by `GOLD_SERVING_AUTHORITY_CHECKPOINT`, must name the exact writer-owned authoritative file; never create a second copy. In host mode configure the actual Windows-visible path to that file. In a containerized Spring deployment mount the same writer-owned directory read-only and configure the container-visible path. The Python mount stays read/write. Test read access to `-wal`/`-shm` sidecars and safe concurrent writer/readers on the actual NTFS or chosen container volume; SQLite may need directory write access for shared-memory coordination even when the main DB is opened read-only, so validate OS permissions/driver semantics rather than assuming a read-only file mount is sufficient. Keep DB, WAL, SHM on one local filesystem; network/overlay filesystems without proven SQLite locking are unsupported. Missing, marker-invalid, inaccessible or wrong-schema checkpoint causes fail-closed readiness (`GOLD_AUTHORITY_UNAVAILABLE` or integrity status), never fallback to a copied/stale DB.

## 6. Selection, cache, readiness, and resource behavior

- `FOLLOW_LATEST` resolves latest eligible published window by duration; `HISTORICAL` requires aligned `selectedStartSec`. Duration is only 60 or 300 sec. Preserve custom, fixed 5/15/30-minute and full-run ranges, timeline horizon checks, and 120-window maximum.
- Publication endpoint returns a condition token over canonical selector/fingerprint/definition/source metadata. Overview may present a `publicationToken`; mismatch rejects with 409. Java selection token binds session ID, process instance, scope/run key, authority fingerprint, page size, kind, and expiry. Keep a Java-owned secret at `app.gold-serving.cursor-signing-secret`, injected only through `GOLD_SERVING_CURSOR_SIGNING_SECRET`; require at least 32 UTF-8 bytes, no blank/control chars, never hardcode it, and keep it separate from `GOLD_SERVING_INTERNAL_TOKEN`, Spring `JSESSIONID`/authentication secrets, and ClickHouse credentials.
- Construct tokens using RFC 8785 canonical JSON bytes, base64url without padding, a `.` separator, and HMAC-SHA256 over the encoded body. Secret rotation invalidates all existing selection/page/detail tokens; a Spring restart also changes the in-memory session instance and discards sessions. Deploy rotation as a restart, then clients reopen selectors; invalid signatures/scope are 400 `INVALID_CURSOR`, absent/expired in-memory session is 410 `SELECTION_EXPIRED`.
- Session capacity 2, max 8 MiB each, expiry 60 seconds, `pageSize` 1–12. Cursor offsets are page-aligned; detail cursors are bound to the same session and intersection. Every use recomputes authority fingerprint, checks physical dependency as current code requires, and validates once more immediately before response. Restart intentionally expires all handles.
- Overview pages slice timeline, heatmap, and trend points to the page window set while persistence/quality scopes retain full analysis range as contract defines. Intersection detail uses the same selection and separate intersection-scoped cursor. Empty/no-publication/reprocessing pages preserve explicit states and gap reasons.
- Keep metadata and data resource classes bounded; preserve 2s metadata and 8s data deadlines as the current HTTP adapter's operational baseline, CH target 1s query bound currently configured by Python, result/read caps, 512 KiB serialized page ceiling, two concurrent worker slots per class, and memory pressure guard. Any adjusted numeric budget must be justified by acceptance evidence and reflected in contract tests.
- Readiness reports Spring adapter up independently from authority and CH. It validates configured authority identities and schema, performs CH read-only probe/schema checks without physical scans, and emits per-entry codes. Readiness is not publication eligibility; each selected result is still verified on read.

## 7. Error/status mapping

| Condition | Existing contract result | Java handling |
|---|---|---|
| Invalid or duplicate selector/query/token | 400 (`INVALID_QUERY`, `INVALID_RANGE`, `INVALID_CURSOR`, `INVALID_RUN_KEY`) | Validate before opening dependencies |
| Unknown run/window/intersection | 404 (`RUN_NOT_FOUND`, `WINDOW_NOT_FOUND`, `INTERSECTION_NOT_FOUND`) | Stable non-disclosing body |
| Outside range / >120 windows / encoded page/session too large | 422 (`RANGE_OUTSIDE_RUN`, `RANGE_TOO_LARGE`, `QUERY_BUDGET_EXCEEDED`) | Reject before unbounded reads where possible |
| Selection or publication changed | 409 (`SELECTION_CHANGED`, `STALE_CURSOR`, `STALE_CURSOR` registry) | Reopen metadata; don't return mixed data |
| Expired in-memory selection | 410 (`SELECTION_EXPIRED`) | Ask client to reopen selector |
| Admission full | 429 `GOLD_SERVING_BUSY`, Retry-After 1 | bounded rejection |
| Query deadline | 504 `QUERY_TIMEOUT` | retain permit until JDBC operation actually ends |
| SQLite lock/busy or dependency unavailable | 503 `GOLD_AUTHORITY_LOCKED` / `GOLD_AUTHORITY_UNAVAILABLE`, Retry-After 2 | retryable |
| SQLite identity/schema/canonical/FK corruption | 502 `GOLD_AUTHORITY_INTEGRITY` | fail closed |
| Effective pointer but incomplete physical manifest | 502 `GOLD_MANIFEST_INCOMPLETE` | fail closed |
| Physical duplicates/hash/payload/manifest divergence | 502 `GOLD_MANIFEST_DIVERGENT` | fail closed |
| ClickHouse unavailable | 503 `GOLD_CLICKHOUSE_UNAVAILABLE` | retryable |
| Unanticipated server error | 500 `GOLD_INTERNAL_ERROR` | log correlation ID; do not leak internals |

`GoldServingAdvice` currently marks 409/429/503/504 retryable. Preserve that wire behavior and Retry-After where applicable; reconcile every code against OpenAPI and current `GoldServingClient.CODES` before removing upstream translation.

## 8. S0–S4 implementation roadmap

### S0 — Audit and Contract Baseline

**Files/evidence:** `de/gold_runtime/business_reader.py`, `business_selection.py`, `business_publication.py`, `business_state.py`, `business_clickhouse.py`, `business_identity.py`, `business_schema_v3.py`, `de/gold_serving/*`, `de/tests/gold_serving/*`, `de/tests/gold_runtime/*`, `server/src/main/java/com/traffic/server/analytics/serving/*`, CH config/repos, `server/pom.xml`, both Gold Serving OpenAPI files, `frontend/src/api/analyticsApi.ts`, `frontend/src/types/analytics.ts`, Compose/Taskfile/scripts/env docs.

**Local baseline to verify:** P1–P4 implementation code is present in the current worktree: `business_schema_v3.py` (v2→v3 obligation schema migration and preservation checks), `business_identity.py` (v1/v2), `business_sql_engine.py`/`business_sql.py`, `business_verified_input.py`, `business_publication.py`, `business_reader.py`, and `business_clickhouse.py`. `test_business_schema_v3.py`, `test_business_sql.py`, `test_business_sql_engine.py`, `test_business_verified_input_physical.py`, and Reader/publication tests define evidence paths. Several physical tests are gated by `STAGE_A_CH_PROBE=1`; `test_business_sql_engine.py` explicitly labels its vectors isolated and says real canonical-source acceptance is separate. No passing P1–P4 run artifact was found, and these files are uncommitted. Treat the code contracts in §5 as the implementation baseline, not as verified production acceptance.

**Order (short verification, no architecture selection):** (1) verify worktree revision and expected P1–P4 acceptance evidence; (2) confirm schema-v3 migration/invariants and cross-language identity vectors from source/tests; (3) confirm the three published result tables and intermediate-input distinction; (4) bind the actual writer-owned checkpoint path and deployed ClickHouse database/read-only role; (5) confirm status/error/DTO fixtures. Record the exact test command, environment, result artifact path, source revision, and whether run was isolated or canonical-source. Do not claim pass from test definitions alone.

**Acceptance:** S0 closes when v1/v2 hash vectors, v3 schema/predicates, result row/table contract, duplicate semantics, v1 HTTP goldens, ClickHouse read-only grant plan, and actual checkpoint/CH connection values are recorded and reviewed against source and available acceptance evidence. Record uncommitted source state explicitly. S0 does not redesign architecture. If canonical-source physical acceptance or actual checkpoint/DB access is unavailable, retain it as a named S1 gate.

**Failure/recovery:** if observed v1/v2 identity, schema, row payload or duplicate semantics differ from this plan, update only the contract mapping before S1 and preserve old v1 vectors. Missing acceptance evidence is `BLOCKED`, not a guessed pass. No DB changes.

### S1 — Java Gold Authority and Physical Reader

**Proposed files:** `server/pom.xml`; new `analytics/serving/authority/GoldAuthorityReader.java`, `GoldAuthoritySchema.java`, `GoldPublication.java`, `GoldSelectionFingerprint.java`; new `analytics/serving/physical/GoldPhysicalGoldReader.java`, `GoldPhysicalRow.java`, `GoldManifestVerifier.java`, `GoldReadLimits.java`; existing `ClickHouseQueryExecutor`/`AnalyticsProperties` only where compatible; tests in new `server/src/test/java/.../analytics/serving/{authority,physical}` using shared fixtures.

**Order:** read-only SQLite adapter and schema compatibility; immutable result identity/manifest verifier; read-only exact-result ClickHouse adapter; full SQLite→CH→SQLite fence and one bounded retry; v1 then accepted v2 fixtures. Interfaces: `GoldAuthorityReader.snapshot(Selector)`; `GoldPhysicalGoldReader.readExact(Set<ResultId>, Deadline)`; `GoldManifestVerifier.verify(Publication, rows)`; immutable snapshot includes fingerprint, schedule, gaps, selected lineage.

**Acceptance tests:** same effective selected IDs and DTO-independent rows as Python; v1/v2 obligation and result IDs; v3 `user_version` and legacy payload preservation; absent pointer with physical row invisible; stable missing/extra/conflicting duplicate/wrong grain/hash/manifest rejected; identical duplicate semantics match current Python (same row payload tolerated within the inspection cap, over-cap rejected); generation/revision/pointer switch during CH read never returns mixed rows; SQLite busy/permission/unsupported schema; SQL injection in identifiers impossible. Run JVM read-only JDBC test against the actual authoritative checkpoint while the Python writer is active, or an equivalent approved concurrent-writer integration test on the exact SQLite filesystem/sidecars. This is an S1 PASS gate, not deferred to S4. Confirm queries hit only the three result tables, never `gold_verified_*` inputs.

**PASS:** Java selects and verifies exactly the P1–P4 result rows with the configured DB/role and safely reads the actual authority concurrently with Python. **BLOCKED:** unavailable compatible authority path, absent real physical database/role, missing canonical-source evidence, or behavioral mismatch. **Recovery:** retry only on changed fence; otherwise fail closed; do not mutate SQLite or CH.

### S2 — Java Selection and Serving Projections

**Proposed files:** new `analytics/serving/selection/GoldSelectionService.java`, `GoldSelector.java`, `GoldTokenService.java`, `GoldSelectionSessionStore.java`, `GoldProjectionService.java`, response records under `serving/dto`; add tests under `server/src/test/java/.../analytics/serving/{selection,projection}`. Do not change frontend.

**Order:** selector validation and historical/FOLLOW_LATEST resolution; publication metadata/ETag; canonical fingerprint and signed selection/cursor tokens; bounded cache/session; overview/intersection DTO projection, empty/gap/ranking/heatmap/trend/persistence/quality; fence revalidation on every page; map errors and readiness. Read only `GOLD_SERVING_CURSOR_SIGNING_SECRET`; enforce >=32 bytes and secret separation at startup; expose no default/example credential.

**Acceptance tests:** golden contract serialization for every v1 endpoint and 60/300s durations; first/latest/historical/out-of-range selectors; custom/full-run ranges; page boundaries, wrong-intersection cursor, expired/restart sessions, tamper, session eviction; 512 KiB/8 MiB/120-window limits; all error statuses and null/status quality fields; compare outputs against Python on identical frozen fixtures. Assert exact token bytes, HMAC-SHA256, base64url format, 32-byte startup floor, no hardcoded/fallback secret, separation from auth/internal/CH secrets, rotation invalidates old tokens, restart expires sessions. Existing React mart DTO/routes are preserved separately; they do not become Gold-v1-backed by this phase.

**PASS:** contract-equivalent successful and failure responses; no database/physical access beyond bounded reader. **BLOCKED:** any ambiguous DTO/null/ranking semantics or mismatched golden fixture. **Recovery:** expired sessions require selector reopen; changed fingerprint returns 409; no cached response bypasses authority revalidation.

### S3 — Spring API Integration

**Proposed files:** replace proxy path in `serving/GoldServingController.java` and `GoldServingService.java`; modify `GoldServingAdvice.java`, `GoldServingCorrelationFilter.java`, `GoldServingFailure.java` as necessary; remove `GoldServingClient` and proxy-only `GoldServingConfig` after direct wiring; add properties for `GOLD_SERVING_AUTHORITY_CHECKPOINT`, `GOLD_SERVING_CURSOR_SIGNING_SECRET`, and separate Gold Reader ClickHouse credentials; tests `GoldServingSecurityTest`, replace proxy-focused `GoldServingClientTest` with direct service/controller tests, and add authority/physical security contract tests.

**Order:** run new Java service behind unchanged v1 routes without any outbound HTTP; preserve ADMIN session, request ID, ETag/304, no-store, envelope and error semantics; keep legacy mart controllers/routes and sources untouched. Inject the Java cursor key and read-only Gold CH credentials via environment/secret store. Confirm Spring profiles have only the explicit authority path and Gold reader credentials. Build a temporary comparison mode only in tests, never double-publish or route through Python in production.

**Acceptance tests:** Spring MockMvc against SQLite/CH fixtures; ADMIN required and unauthenticated/USER rejected; all v1 schemas; verify no 18095 client/config/network call; `GOLD_SERVING_CURSOR_SIGNING_SECRET` rotation/startup cases; actual Spring credential can SELECT only allowlisted result tables and is denied INSERT/ALTER/DROP, access to unrelated/intermediate tables; current React `/api/analytics/...` route tests remain green against their existing mart sources. **PASS:** Spring handles v1 with network dependency limited to CH and filesystem SQLite. **BLOCKED:** missing same-host/container checkpoint access, grants, or public envelope compatibility. **Recovery:** retain proxy only for bounded staged rollback while Python is intentionally available; no database rewrite/downgrade.

### S4 — Functional Acceptance and FastAPI Gold Serving Removal

**Safe cleanup rule:** before deleting any module under `de/gold_serving`, search all imports, task/script entrypoints, tests and runtime references; classify module as FastAPI-only or shared; confirm equivalent Java behavior and golden fixture retention; then remove only the FastAPI-only module. `selectors.py`, `sessions.py`, `errors.py`, registry/read-only checks, or shared serving Reader helpers may be referenced by acceptance tools, and must not be bulk-deleted just because they share the package. Preserve fixture payloads/hashes and Python Gold runtime/recovery/writer dependencies used by DE.

**Removal scope after acceptance:** Python FastAPI Gold Serving process/startup, port `18095`, Spring-to-FastAPI `GoldServingClient` and proxy wiring, obsolete `app.gold-serving.base-url`, `APP_GOLD_SERVING_ENABLED`, `GOLD_SERVING_INTERNAL_TOKEN`, `GOLD_SERVING_REGISTRY_FILE` if no longer needed for Python operator tooling, proven serving-only Python dependencies, and serving-only launch/docs. **Keep** `GOLD_SERVING_CURSOR_SIGNING_SECRET` / `app.gold-serving.cursor-signing-secret` for Java HMAC tokens. Do not remove `GOLD_SERVING_CURSOR_KEY` blindly: if it is referenced by Python test/fixture tools, classify and retain for those tests or remove only when refs are eliminated. Keep runtime config that owns Python Gold compute, publication CAS, recovery, shared canonical/hash functions, Simulation Control and Realtime.

**Acceptance matrix:**

| Dimension | Required cases / PASS |
|---|---|
| Windows | 60s and 300s; direction/intersection/network; legacy v1 and implemented SQL-v2 candidate using only a mode enabled by acceptance; null and invalid metric states; match frozen Python vectors. |
| Selection | FOLLOW_LATEST moves as publication changes; historical remains exact; publication revision/generation/work/input/metadata change fences stale page; source schedule/horizon, missing/waiting/reprocessing gaps represented exactly. |
| Integrity | no pointer/no serve; missing/extra/conflicting/wrong-key/wrong-grain/hash/payload/manifest/identity/population failures rejected; identical duplicates follow the current bounded-tolerance rule and over-cap duplicates fail; stable authority corruption never silently retried into success. |
| Concurrency/recovery | Python writer active; pointer changes between two snapshots; SQLite busy/lock; CH timeout/unavailable; Spring restart invalidates sessions; process close drains in-flight workers; no DB mutation by Java. |
| API/UI | endpoint and schema contract golden tests; 304 ETag; headers/error mapping; ADMIN session; pagination/detail cursor ownership/expiry; legacy React-facing `/api/analytics/...` endpoints unchanged and functional. |
| Spring-only / physical security | Stop/disable Python Gold Serving; Spring v1 requests still pass; only the three allowlisted physical result tables are readable; INSERT/ALTER/DROP/unrelated/intermediate-table tests are denied by the actual Spring credential; host/container SQLite path and WAL/SHM access verified; no connection to port 18095; Python Gold compute continues. |
| Dashboard separation | Existing React `/api/analytics/...` routes still return their current Java mart contracts/source. A separate parity work item is required before stating those endpoints consume P1–P4 published Gold. |

**Cutover order:** stage Java without changing public routing; compare Java/Python against the same v1/v2 accepted fixtures; run Spring-only while FastAPI is stopped; pass actual SQLite concurrent-writer and CH SELECT-only/denied-write tests; verify v1 API and legacy React mart APIs separately. Then remove obsolete process/proxy configuration only after each candidate module reference audit and equivalence check. Keep rollback during staged deployment by retaining the old package/config while FastAPI is intentionally available; after cleanup, rollback is application artifact/config restoration, never SQLite data rewrite, migration rollback, or pointer change. The broader Dashboard-to-new-Gold dependency must be separately accepted before changing its existing data source. No operational cutover is performed by this planning task.

**PASS:** Spring's public Gold v1 path works through SQLite authority and ClickHouse published rows only, no Python FastAPI Gold Serving process is required, and legacy React mart routes remain unchanged. This PASS does not claim the existing Dashboard routes consume the P1–P4 Gold output. **BLOCKED:** any vector/fixture mismatch, unresolved exact authority path, incompatible DB/role, dependency on 18095, accepted corruption, or read-only grant failure. Preserve publication data; recover dependencies without pointer edits and reopen selections after restart/secret rotation.

## 9. File-level implementation scope and dependency checkpoint

**Likely Java additions/changes:** `server/src/main/java/com/traffic/server/analytics/serving/**`; `analytics/config/ClickHouseQueryExecutor.java`, `AnalyticsProperties.java`, possibly `ClickHouseClientConfig.java`; `server/pom.xml`; `server/src/main/resources/application*.properties`; direct serving tests/fixtures. Do not create another Spring application/service.

**Likely serving-only removal after S4:** `de/gold_serving/main.py` and only modules proven FastAPI-exclusive by repository reference audit; FastAPI dependency lines; Spring `GoldServingClient` and proxy-only config; `app.gold-serving.base-url`, internal bearer token and registry launch config; serving task/script/docs/18095 references. Keep the Java signing secret. Preserve shared fixtures, Python Gold Reader/runtime used by acceptance or DE, publication writer/CAS, schema recovery, canonical/hash functions, simulation control, and legacy Java mart controllers/repos. Use `rg` import/reference audit before each deletion and delete narrowly.

**P1–P4 reconciliation gate:** the local code contracts are now enumerated in §5; do not wait for another architecture review. Before S1 PASS, bind them to a source revision and available execution evidence. Current repo history ends at `4f9db82` before local P1–P4 changes; worktree changes to Gold Reader/runtime/schema/SQL/tests are uncommitted. `test_business_sql.py`, `test_business_sql_engine.py`, and physical verified-input tests require `STAGE_A_CH_PROBE=1`; the engine test itself identifies its fixtures as isolated and separates real canonical-source acceptance. No passing output artifact was located. Record a verified run/report if one exists outside this checkout; otherwise run the approved isolated and canonical-source acceptance during implementation and retain the output. This is evidence reconciliation, not a request to redesign P1–P4.

**Known deployment/database boundary:** source's P1–P4 database path is allocated isolated `stage-a-gold-*`, and the CH database is restricted to `stage_a_probe_*`; Compose's ordinary runtime checkpoint is `de/artifacts/gold_v1/checkpoint.sqlite3`. No evidence currently links these to a deployed v3 authority plus published result tables. Confirm the exact writer-owned file and deployed database, without copying the authority or changing writer ownership.

**Dashboard data-source dependency:** no frontend call to `/api/analytics/v1` is present. The current Java marts read `gold_mart_*` and `gold_fact_traffic_comparison`; P1–P4 publishes a different three-grain Gold row contract. Signals, priority, comparison DTOs, run identity mapping and legacy field/status semantics are not demonstrated equivalent. Keep legacy API unchanged in S0–S4; track compatible endpoint-to-published-Gold mapping as a separate dependency if required by the product outcome.

## 10. Remaining blockers and readiness

**Readiness: READY WITH EXPLICIT EXTERNAL BLOCKERS.** The architecture and local source contracts are specified; S0–S4 need no new architecture decision. Concrete gates remain:

1. **P1–P4 execution evidence:** local implementation is uncommitted and no P1–P4 pass artifact was found. Test source includes isolated-only vectors and opt-in physical checks; canonical-source / end-to-end completion is not evidenced here. Bind accepted run evidence to a revision before S1 PASS.
2. **Production authority/physical connection:** current source only opens an isolated `stage-a-gold-*` SQLite checkpoint and `stage_a_probe_*` ClickHouse database. Compose's regular Gold runtime path is a different `gold_v1/checkpoint.sqlite3`; no compatible deployed v3 Business authority or production read-only role/table database is configured. Select/validate the exact writer-owned authority and physical DB without copying it before S1 PASS.
3. **Dashboard parity (conditional on product requirement):** current Dashboard consumes legacy mart routes, not v1 serving. These remain unchanged for this FastAPI-removal plan. If acceptance requires Dashboard to display the new P1–P4 results, separately approve/plan the legacy DTO/run-key/data-source mapping, including comparison, priority and signal gaps, before declaring that broader outcome complete.

S0 can verify and record these specific facts and evidence. S1 remains gated by items 1–2; Dashboard parity is an explicit separate dependency, not a hidden part of the FastAPI proxy removal.
