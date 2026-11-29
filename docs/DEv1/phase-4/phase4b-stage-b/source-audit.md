# Source audit and reconciliation

Baseline: `223acc0d3153e018a9c8cf49ccf6882f4c4b3a90`, 2026-11-29. Anchors below refer to this SHA. Repository-relative code paths are exact. New behavior and fixes are `PROPOSED_FOR_STAGE_B`; none is implemented by this documentation delivery.

## Gold Reader and authority — VERIFIED_IN_SOURCE

| Source anchor | Actual behavior and boundary |
|---|---|
| `de/gold_runtime/business_reader.py:25` `GoldReader.__init__`, `_connection` | Constructor obtains the isolated store's validated path; it does not open/migrate a writer store. Per-phase SQLite `mode=ro`, timeout 2s, `closing()` and independent snapshots. Physical adapter/client lifetime belongs to caller; Reader has no pool or close method. Namespace defaults to `live` but can be supplied by trusted Python callers. |
| Same file `runs()` at line 38 | Keyset by `core_run.id`, default 10/max 25, joined to schedule; run identity, participants, lifecycle and cutoff. No profile/scenario filters, supported-duration availability summaries or global registry. Catalog SQL itself has no namespace filter. |
| `_select()` at line 50 | Joins scope pointer → result → `PUBLISHED` → `COMPUTED` obligation → current Core generation and `COMPLETE` proof/work ID/input hash → matching namespace binding. Filters the implemented definition/source/coverage policy. Physical maximum revision or insertion time is not authority. |
| `_pin()` at line 73 | One SQLite transaction reads run, selected rows, coverage/hold gaps, schedule, SCHEDULE cursor and participants. Latest suppresses fallback when a newer previously published obligation is superseded. Duplicate starts/results are rejected. Returned fence hashes result/start/epoch, gaps and schedule context. It is not yet a public metadata API. |
| `_physical_window()` at line 122 | Canonical payload and manifest hashes checked; durable document window/definition checked; expected rows reconstructed; exact `(grain,key) → payload` map verified against physical rows. Identical duplicates collapse; unexpected/divergent/missing rows fail. Lineage includes result/revision/epoch/generation/binding/work/input/payload/manifest/population/metadata/definition/source/coverage. |
| `windows()` at line 153 | Latest or aligned half-open explicit range of at most 12 windows, durations 60/300, 64-character run key. Two total fence attempts, not unlimited retries. `DivergentResult` rechecks authority to distinguish a changed selection; stable divergence fails. `StaleGoldSelection` after exhausted races. SQLite/transport exceptions otherwise propagate. |
| `metric_status`, `historical_trend`, `overview`, `summarize_persistence`, `intersection_detail` | Logical projection helpers, not HTTP. Four network metrics; stable score/ID ranking; separate pressure/queue argmax; intersection heatmap/trends; gap-aware persistence; direction drill-down. Gaps retain states, not synthetic values. Limitations below prevent assuming the full desired serving contract already exists. |

`de/gold_runtime/business_state.py`: `IsolatedBusinessStore` line 140, `_verify_isolation` line 161 enforce allocated `stage-a-gold-*` directory, `checkpoint.sqlite3`, `.stage-a-db-identity` matching device/inode, regular single-link files and safe SQLite companions; Windows reparse points rejected. `open()` can upgrade disposable schema and must never be called by serving. Generation-fence trigger clears scope pointer and increments epoch; `BusinessState.bind_runtime` persists one exact runtime identity.

`de/gold_runtime/business_publication.py`: `result_rows` line 36 validates all three grains with max 23 rows; `_manifest` line 72 pins canonical grain/key/hash tuples. `BusinessPublisher.save_computed`, `_claim`, `_record_verification`, `commit_verified` retain computed immutable bytes, verified manifest and publication CAS. Four publisher attempts are a writer recovery limit, distinct from Reader's two attempts. Serving must never call publisher methods or acquire the writer lease.

`de/gold_runtime/business_metadata.py:36` `BusinessMetadata.apply` gates receipts on both applied Core CHANGE/INVALIDATION watermarks. `_apply_measurement` at line 151 updates dirty markers, clears affected scope pointers and increments epochs in the same transaction, superseding obligations without changing the Core input proof. Schedule/lifecycle cursor changes can affect gaps even without a new physical result.

`de/gold_runtime/business_materialization.py:57` `applied_window_coverage` derives `WAITING`, `OUTSIDE_RUN`, `PARTIAL_BOUNDARY`, `TERMINAL_PARTIAL`, `MISSING_WINDOW`, `CONFLICTED_WINDOW` or `READY` from applied schedule and suppression evidence, including absent Core windows. `iter_seal_business_work` uses public verified Silver bundles and metadata, retains method sets and sampled scenario/control counts. Mixed measurement methods suppress affected metrics. Serving must not repeat this source traversal.

`de/gold/business.py`: `VERIFIED_DEFINITION`, `WindowResult.encode`, `_direction_stats`, `_metric`, `_make_row` implement weighted moving speed, ratio of sums, slot-normalized observed load, exact per-direction nearest-rank P95 and worst-direction rollups. Payload cap 32 KiB. Context is attached to intersection rows; methods to direction rows, not network trend points. There is no published comprehensive metric registry with all the earlier candidate per-metric names.

`de/gold/pressure.py`: `PressureDefinition.high_for_duration`, `severity`, `_direction`, `add_pressure` enforce duration thresholds, unrounded classification, joint strict coverage, occupancy method and measured-empty rule. The frozen JSON definition pins digest `6dc7c0aca64d8f1dfedff1c1132ad18c96f836298b3f556cbb1b91c57727f8de` and holdout hash `4d1cf14082ee0c3aa3a90ec6a58bedf540266a549deab2c201089816cd094048`. No recalibration is proposed.

`de/gold_runtime/stage_a.py`: `StageABusinessProcessor._bootstrap` rejects another run in the same checkpoint; `bind_runtime` pins run key, namespace, publish-target digest, archive head and optional pressure digest. Thus a generic Reader catalog method is not evidence of a multi-run writer/checkpoint. `open_clickhouse_target` at line 309 validates disposable database name, opt-in, caller-supplied host/port, 2s connect/receive and zero query retries; `load_pressure_definition` checks report bytes and both-duration calibration/holdout. CLI read owns/closes the physical client, catalog does not need ClickHouse. Do not use this writer-oriented CLI as an HTTP per-request launcher.

`de/gold_runtime/business_clickhouse.py:36` `IsolatedClickHouseRows` permits only `stage_a_probe_[0-9a-f]{16}` databases. `read` at line 80 executes a separate exact-result query for each of Direction, Intersection and Network: normally **three ClickHouse queries per result**, not one per 23 rows. Per-result duplicate inspection limit is 47, with >46 rejected. Payload length/hash and 64-hex row identities checked. `initialize`, `insert`, `verify_typed` are writer/audit operations, never serving startup. The adapter's caller owns the timed client; sharing one active client across concurrent requests has no protection here.

`de/gold_runtime/business_experiments.py`: `validate_pair`, `validate_treatment`, `compare` gate paired manifests, treatment decisions, contiguous coverage and final fences. Actual Adaptive evidence remains deferred; comparison Pressure still returns `CALIBRATION_REQUIRED`. Isolated Overview G-CAL does not qualify experiment Pressure.

Upstream contracts inspected: `contracts/observation_schedule.py`, `contracts/observation_measurements.py`, `contracts/observation/V1_METRIC_CONTRACT.md`, `contracts/observation/V1_CONTRACT.md`, `contracts/analytics-api-v1.openapi.yaml`; Silver metadata DTOs in `de/silver/observation_contract.py`, archive verification in `observation_archive.py`, and canonical/source mapping in `fact_builders.py`. These support original V1 identity, integer schedule and verified sidecar methods, not an independent Spring metric implementation.

## Retained evidence — VERIFIED_BY_RETAINED_EVIDENCE

Inspected JSON, not merely prose, under `.pytest_cache/stage-a-e2e-e2-8d902990-isolated/`:

| Artifact | Finding |
|---|---|
| `gold-oracle.json`, `gold-replay-oracle.json` | `physical_verified=true`; 3,000 events; 10,200 occupancy/queue samples; 230 typed rows/ten 60s windows, 46 typed rows/two 300s windows; 3,000 verified memberships per duration. |
| `gold-overview.json`, `gold-overview-derivations.json` | Four latest `OK` metrics, five ranking rows, 50/10 heatmap cells, 200/40 intersection trend points; retained ranking/adjacent arithmetic/persistence checks PASS. These finite cases do not cover arbitrary selected-window deltas or missing context compatibility. |
| `gold-drain.json`, `gold-restart.json` | Both DRAINED, 276 rows, 12 PUBLISHED, pending Core/Business=0, holds/faults empty. Restart CHANGE/INVALIDATION reads=0, discovery/schedule/measurement=1 each. |
| `gold-replay-equality.json` | Exact equality of 12 Core proof/payload/manifest hash triples. |
| `gold-catalog.json`, `gold-checkpoint.txt` | Run key `ef54f19d13faa88557383f1841e39480c98270021af89ba9e9eb46d065ac9ebb`, generation 1, lifecycle ENDED, cutoff 600,000,000 ticks; five participants/17 approaches. Allocation file resolves the authority without moving it. |

This audit also opened the allocated SQLite using `mode=ro`: schema version 2, exactly 12 `PUBLISHED` results, `core_binding.namespace=live`; runtime binding matches run key and frozen Pressure digest and includes publish-target hash. No writer store, physical service, processing pipeline or performance suite was started. Current ClickHouse availability was not re-proven; physical evidence is retained, not a fresh Stage B API pass.

Local development store identifiers are verified documentary examples from Stage A execution status: container `stage-a-physical-e2-8d902990`, loopback port `18125`, database `stage_a_probe_8d90299081254468`. Do not hardcode them into eventual application defaults. Replay results can share physical tables while remaining excluded by authority namespace/result selection.

## Reader gaps and minimal fixes

| ID | Verified defect or limitation | Concrete Stage B disposition |
|---|---|---|
| SB-FIX-01 | `overview.change` is a whole-range array; no selected-card delta DTO. Ranking pressure delta only searches `through_selected`, so an adjacent predecessor outside range is omitted. Available points are checked for adjacency, but no independent predecessor fetch exists. | Pin selected start and exact `start-duration` separately from display range; reuse/deduplicate if overlapping. No earlier-available substitution. At run boundary emit `NO_PREVIOUS_WINDOW`; missing adjacent value is `PREVIOUS_UNAVAILABLE`; stopped absolute delta uses percentage points. |
| SB-FIX-02 | `historical_trend` emits start + metric only. `compare_adjacent` compares `.get('definition')` and `.get('context_key')`; two absent values compare equal. Heatmap context keys use only label keys, omit count/coverage confidence; missing context can look compatible. | Gold derivation attaches explicit definition/source/population identity and scoped, known scenario/control signatures. Require present/complete compatible identities. Unknown → `CONTEXT_UNKNOWN`/`DEFINITION_UNKNOWN`, changed or mixed → suppress comparison; version/context boundaries also break persistence. |
| SB-FIX-03 | `overview(selected_start=...)` raises if selected window is outside pinned range. | New bounded Gold composite-selection method pins union of range + selected + exact predecessor; render cards/ranking from selected, heatmap/trends/persistence from range only. Never expand display range silently. |
| SB-FIX-04 | `_MAX_WINDOWS=12`, no range cursor/session or all-page fence. Joining independently read `windows()` pages is unsafe. | Keep 12-window primitive cap. Add Gold-owned bounded selection plan up to 120 analysis windows + at most two extra selected/predecessor windows. Pin union once, read in bounded batches, final revalidation of the entire union. Paginate an already verified immutable response session; stale fence rejects all pages. |
| SB-FIX-05 | Pressure version/digest/severity stored and correct duration classifier exists. Method gate checks E2, but Reader does not enforce approved profile digest or runtime publish-target binding. Approved profile is not a standalone verified field on every Gold row. | Validate configured checkpoint/run/namespace/destination/runtime definition; attach a hash-verified operator registry attestation linking run manifest and approved fixed-E2 source profile. Unknown applicability withholds Pressure family only, preserving other qualified metrics. Never infer profile equivalence merely from an E2 method label. |
| SB-FIX-06 | No public lightweight publication method. `_select` loads payload/manifest; `windows` always physically reads; latest end alone misses revisions and pointer clearing. | New Gold authority-only snapshot selects pointer including NULL/epoch, current generation/work, publication/obligation states, both metadata cursors, schedule/lifecycle and holds. Hash exact scope headers for selected/range/predecessor plus latest selector in Follow mode. No physical metric or slot scan on unchanged polling. |
| SB-FIX-07 | Spring legacy marts/DTOs use other definitions and cannot consume immutable result payloads or SQLite fences. | Add new namespace/client/DTOs and separate readiness/flag. Preserve old routes with old semantics and limitations. No table rename, automatic redirect, DTO alias or formula translation. Matrix below is binding. |

Read-only AST probes of the actual helper functions reproduced missing-context comparison as `OK`, trend points without identities, and the selected-outside-range ValueError. No source/test files were changed and no full suite was rerun. These probes supplement source inspection; they are not Stage B implementation tests.

Additional small fixes: validate run key as lowercase hex, not length alone; filter/validate live catalog against configured runtime binding; expose schedule lifecycle/finality explicitly; derive detail directions from archived participants even for entirely missing windows (current `intersection_detail` enumerates only observed rows); use typed exceptions rather than parsing `ValueError` messages.

## Spring Analytics — VERIFIED_IN_SOURCE

All existing Analytics controllers/services/repositories/config/query/mapper/DTO/exception/health/metrics files were inspected under `server/src/main/java/com/traffic/server/analytics/`.

Controllers are conditional on `app.analytics.enabled=true`. Default `application.properties` disables them. `application-local.properties` supplies CORS/Orion/Control settings; `application-analytics.properties` enables legacy Analytics, leaves network disabled and selects legacy ClickHouse configuration. Do not assume `local` alone enables Analytics, or that the network property removes the explicit service block.

`AbstractAnalyticsService.validateAndBuild` requires simulationRunId and scenarioId, 60/300, finite optional range, page≥0, pageSize 1–200, allowlisted metric/direction/sort, default maximum range 86400 seconds. Offset pagination lacks publication fencing. `GoldQueryAllowlist` uses uppercase cardinal directions, whereas actual archived Stage A IDs use title case and subset membership. New endpoints must use topology IDs, not this legacy direction enum.

`ClickHouseClientConfig` creates conditional lazy repositories; `ClickHouseQueryExecutor` lazily constructs JDBC datasource, prepared SQL, query/connect/socket deadlines and maps SQL exceptions. `readOnly` is a property but not enforced as database privileges by the executor. No SQLite authority is consulted. Legacy default definition is version `v1.0`, major 1/minor 0; SQL filters major/minor and `namespace=live`.

`AnalyticsReadinessService.requireMartReady` explicitly blocks `network_window`, then requires terminal `gold_processing_ledger` entries (`CHECKPOINTED`, `REPLAYED`, `QUARANTINED`) and per-mart readiness. Its caches retain positive/negative states until explicit `invalidateCache`. `AnalyticsHealthIndicator` is a custom component with `status()`, not an Actuator `HealthIndicator` implementation; it pings only ClickHouse. Neither is appropriate for new Gold readiness.

### Legacy compatibility/migration/defer matrix

Prefix `/api/analytics`; each row preserves current public routes, DTOs, security and flag behavior. Enabled does not imply physically usable against Stage A stores.

| Existing GET suffix | Implementation and dependency | Current status / Stage B migration |
|---|---|---|
| `/intersections/{id}/windows` | `IntersectionAnalyticsController` → `IntersectionAnalyticsService` → `ClickHouseGoldWindowRepository.findIntersectionWindows`; `gold_mart_intersection_window_summary`; `IntersectionWindowDto` | Conditional legacy function; mart/terminal-ledger dependent. Counts/latest state/incident DTO fields are not new P0 metrics. Preserve; new P0 detail separately. |
| `/intersections/{id}/directions/windows` | Same repository `findDirectionWindows`; `gold_mart_direction_window_summary`; `DirectionWindowDto` | Conditional legacy function, old means/PCU/latest fields. Preserve; do not map moving-weighted speed to legacy avg speed silently. |
| `/intersections/{id}/comparisons`, `/trends` | `findComparisons`; `gold_fact_traffic_comparison`; `TrafficComparisonDto`. `trends()` delegates to comparisons. | Conditional legacy function. Codes include `AVG_SPEED_KMH`, mean/max queue, occupancy, vehicle count, arrival rate. New trends are effective physical series, not these old comparisons. Preserve both; no experiment claim. |
| `/congestion` | `KpiAnalyticsService` → `ClickHouseGoldKpiRepository.findCongestion`; `gold_mart_congestion_window`; `CongestionWindowDto`; `CONGESTION_SCORE_WINDOW` | Old formula/definition; not calibrated fixed-E2 Pressure. Preserve; never rename to Pressure. |
| `/priority` | Same repository `findPriority`; `gold_mart_priority_window_ranking`; `PriorityRankingDto`; `INTERSECTION_PRIORITY_WINDOW`/`PRIORITY_RANK`, aggregation by old schema | Old score/rank contract; not new pressure ordering. Preserve; new ranking inside composite Overview. |
| `/network/windows` | `NetworkAnalyticsController` → `KpiAnalyticsService.networkWindows` | After availability check always throws `AnalyticsNotReadyException` for `WHERE 0` scaffold; repository method exists but service does not call it. Keep existing blocked behavior. New `/v1/overview` supplies four cards. |
| `/signals/operation-windows` | `SignalAnalyticsService` → `ClickHouseGoldSignalRepository`; `gold_mart_signal_operation_window`; `SignalOperationWindowDto` | Legacy sampled/configured signal values. Preserve; new P1 signal adoption deferred. |

Disabled legacy controllers are absent (404). Enabled dependency failure is normally 503; network can return unavailable before its scaffold exception if ClickHouse is down. No physical legacy mart functionality was proved during this audit.

Reusable unchanged: ADMIN/session chain (`config/SecurityConfig.java`), CORS and Axios cookie transport, `payload/ApiResponse.java` success wrapper, legacy routes/repositories/mappers/DTOs/allowlists, Control/Realtime behavior. Reuse patterns, not instances: timed dedicated WebClient (`WebClientConfig.java`, `control/ControlApiClient.java`), Micrometer timings (`analytics/metrics/AnalyticsMetrics.java`). Control proxy copies upstream strings/headers and has Control-specific errors; new typed Gold client must not call or extend it.

New implementation: independent serving flag/config, typed Gold client, composite controllers/service/DTOs, scoped exception advice, separate readiness and metrics. `GlobalExceptionHandler.java` currently embeds legacy codes in message and maps Analytics timeout to 503; keep it unchanged and give new controller-specific advice higher precedence so typed errors do not become generic Orion/500 errors.

### Startup and hidden dependencies

`server/pom.xml` has Java 21, Spring Boot parent 4.1.0, MVC/WebFlux/WebClient, Security, Actuator/Micrometer, JPA, PostgreSQL, ClickHouse JDBC/client, test H2/WireMock/security support. Python `de/requirements.txt` already includes FastAPI, Uvicorn, httpx and clickhouse-connect; no new transport dependency is inherently required. Installed dependency compatibility still needs B-03/B-04 smoke verification.

`AdminUserSeeder.seedAdminUser` is an unconditional `CommandLineRunner` using `UserAccountRepository`; session authentication also uses database accounts. JPA datasource initialization and seeding mean **PostgreSQL remains required for the current full Spring app**. Historical serving cannot be promised with only Spring/Python/ClickHouse and no account database. Do not add another database or silently replace auth with H2 in the real acceptance run.

Orion/Control WebClients are constructed without network calls; their configured URLs are still required. `SystemHealthService.publicHealth` probes Orion/context/Control on request and must not be used as Gold readiness. Control reconciliation/observation schedulers exist but short-circuit under their existing false flags. Keep those flags false in isolated testing; do not alter their logic. Source inspection supports starting with Orion/Projector/Control/SUMO/Kafka/workers stopped when PostgreSQL and ordinary Spring config are available; a fresh stopped-services startup/API test is required before claiming that runtime result.

## Frontend — VERIFIED_IN_SOURCE

`frontend/src/api/analyticsApi.ts` calls only old routes through cookie-bearing `httpClient` (15s timeout). `hooks/useAnalytics.ts` gates on run+scenario+duration, has `staleTime` (default 60s), `retry:false`, no `refetchInterval`. `app/queryClient.ts` sets staleTime/focus/reconnect and generic bounded retries; staleTime does not schedule polling.

`pages/AnalyticsOverviewPage.tsx` calls `useIntersectionList` (Orion-backed) and `useRealtimeContextBootstrap`, then independent congestion/priority/trend/signal requests. Current cards are not the approved four-card set; average congestion is computed from legacy rows, other cards include Realtime list/status. `types/analytics.ts` mirrors old DTOs. `transforms/analyticsTransforms.ts` deduplicates by greatest revision per intersection without window identity and classifies every 404 as disabled. These cannot consume the new contract unchanged.

`PROPOSED_FOR_STAGE_B`: hand Stage C historical catalog/topology, composite selection/token, typed metric states and explicit paging. Stage C removes bootstrap dependency for the new view, adds true metadata polling, preserves gaps and stale-response guards, and formats values only. See [handover](stage-c-handover.md).

## Tests and documentation contradictions

Relevant test implementations read: `de/tests/gold_runtime/test_stage_a_runtime.py` (`test_terminal_cutoff_and_physical_reader_fence`, coordinator drain/replay/correction, experiment qualification), `test_stage_a_business_state.py` (atomic rollback, generation/metadata fences, partial repair, duplicate identity/divergence, missing/terminal windows), `test_stage_a_business_clickhouse.py` (fake adapter and opt-in physical probe), `de/tests/gold/test_stage_a_fixture_oracle.py`, `test_stage_a_pressure.py` (duration-specific classification/method gate, gap projection and holdout identity). These do not establish HTTP, arbitrary selection context, global catalog, multi-page coherence or serving concurrency. The opt-in physical test may be skipped without endpoint configuration; never count its existence as a fresh pass.

Spring tests available: `analytics/controller/NetworkAnalyticsControllerTest.java` expects 503 scaffold through mocked service; service/mapper/allowlist/connectivity tests and `integration/SecurityIntegrationTest.java`; Realtime current-run/consistency tests. Frontend has analytics transform/status tests, not the Stage C contract. Reuse them as regressions; add meaningful new cases listed in acceptance plan.

| Conflicting or stale record | Authoritative reconciliation |
|---|---|
| Stage A `handover.md` still says implementation entry blocked/no implementation; mart/publication designs call tables candidates/no active writer | Historical planning text. Actual source and latest dated `execution-status.md` establish the isolated implementation. Do not edit original documents in this task. |
| Stage A `acceptance.md` retains OPEN/PLANNED blanket tables; business spec retains G-CAL pending and illustrative 50/50/70 examples | Retained fixtures and calibrated 2026-11-29 status qualify isolated Overview only. Use frozen 80/20 and 25/20.4, not illustrative values. Full acceptance remains open. |
| `business-to-gold-traceability.md` has stale D-01/experiment “reader pending” cells alongside newer Overview evidence | `intersection_detail` and experiment helpers exist; optional Detail qualification and actual Adaptive acceptance remain deferred. No P1 promise follows from helper existence. |
| Logical serving contract mentions context-incompatible derivations and complete metadata | Source helpers omit trend identities; SB-FIX-02 remains necessary despite finite retained adjacent arithmetic checks passing. |
| Master Plan mentions reuse of old Gold/Spring wherever valid | Its compatibility condition does not authorize bypassing SQLite or equating changed metric definitions. Preserve old API and add a separate explicit contract. |
| Business-spec historical Git prohibition / full Stage A entry wording | This task explicitly authorizes Stage B documentation commit/push only and isolated Overview planning despite deferred gates. It does not authorize source implementation or promote any deferred gate to PASS. |
