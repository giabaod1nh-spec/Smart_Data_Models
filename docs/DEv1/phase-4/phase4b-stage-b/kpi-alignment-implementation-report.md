# SB-ALIGN implementation and acceptance evidence

2026-11-30 — **SB-ALIGN FUNCTIONAL ACCEPTANCE PASS**

Current decision: T-17 physical acceptance passed on 2026-11-30. Earlier implementation-attempt resource blockers below are historical checkpoints superseded by the physical evidence section at the end.

## Repository baseline

Branch codex/phase-1-v1-raw; starting/final HEAD 4f5ee59342bd7e1e0dbbc5c2ebe7918b1e34b278. No source modifications at entry. Approved plan read directly at docs/DEv1/phase-4/phase4b-stage-b/kpi-alignment-correctness-plan.md; unchanged during implementation. Final state: 15 tracked files modified plus this new ignored report. No staging, commit, push or PR.

## Implementation gates

| Gate | Completed work / verification | Status |
|---|---|---|
| 1 SB-ALIGN-01 | Metric/Overview, API, Stage C documents freeze four cards, threshold, strict coverage, Quality, share and segments; historical traceability annotated without rewriting evidence. Repository consumer inventory checked. | PASS document review; isolated development v1 percentage correction explicitly owner-authorized |
| 2 SB-ALIGN-02/03 | observedLoad added to both active DTO paths; legacy business_reader.overview KPI map unchanged. Canonical schema updated; generated OpenAPI deterministic by byte equality. Both schemas validate populated/empty HTTP fixtures. Spring exact JsonNode passthrough for populated/empty/new segment data. | PASS: 10 contract, 21 selection, 1 HTTP fixture; 11 Spring tests |
| 3 SB-ALIGN-04/05 | Range-only quality and slotStates; empty_page reuses computed range Quality. highShare percentage/null semantics and counts; maximal HIGH segments with censor flags and compatibility guards. | PASS unit/API checks, both 60/300s |
| 4 SB-ALIGN-06/07 | Targeted independent math/oracle, API/contract/security tests and Stage C handover completed. | PASS: targeted evidence retained; T-17 authenticated public physical acceptance completed (see final section) |

## KPI outputs (synthetic fixtures, not new retained physical measurements)

- Primary card order: observedLoad (vehicles), movingSpeed (km/h), stoppedRatio (%), queueP95 (m). highPressureCount remains diagnostic in both responses.
- observedLoad: HTTP fixture 10 vehicles; selected/prior fixture 20 vehicles with absolute delta 0 vehicles, relative 0. Missing predecessor null delta/PREVIOUS_UNAVAILABLE. Empty value null, unit vehicles, UNAVAILABLE, null absolute/relative delta, absoluteUnit vehicles, CURRENT_UNAVAILABLE/UNAVAILABLE. No fabricated zero. Both schemas validate.
- movingSpeed: HTTP fixture 30 km/h; independent weighted oracle 32.4 km/h. Empty moving exposure N/A; missing speed unavailable. Existing exact-predecessor/context/zero-baseline checks retained.
- stoppedRatio: independent oracle 37.5%; API all-stopped 100%, empty N/A; compatible fixture delta 5 pp and relative 25%.
- queueP95: independent nearest-rank/max-approach oracle 12 m and exact worst-direction identity. Lexical equal-max tie tested at 60/300s. Zero-baseline relative delta null.
- highPressureCount: qualified, inactive, unqualified and missing-input regressions pass; ranking, heatmap, trends and direction detail retained.
- highShare: complete HIGH/LOW 50%, LOW/LOW 0%, HIGH/HIGH 100%; incomplete/zero-valid/incompatible/unknown context or definition null. HTTP all-HIGH fixture returns 100 with one fully range-censored segment for both durations.

## Quality and Persistence

Selected/predecessor support windows excluded from range quality and slotStates. Tests cover all/some/no published range windows giving COMPLETE/PARTIAL/UNAVAILABLE, exact gap/reprocessing counters and VERIFIED/NO_EFFECTIVE_ROWS. Fully published ranges remain COMPLETE even with unavailable KPI or inactive/unqualified Pressure. Existing manifest/integrity failures remain fail-closed through unchanged reader verification.

No-anchor HTTP tests for 60/300s cover three missing/reprocessing windows: timeline/counters agree, counters sum to three, status UNAVAILABLE, physicalVerification NO_EFFECTIVE_ROWS, no fabricated slot tuples. Both generated schemas validate.

Independent segment fixtures: H,H,gap,H,L gives [0,2D) censored both sides and [3D,4D) left censored/right observed LOW; L,H,L gives [D,2D) bounded both sides; all HIGH is censored at both range edges. No gaps/non-HIGH/nonadjacent windows bridged; incompatible/unknown valid definition/context suppresses segments. Actual expected/valid/observedHigh counts preserved on incompatible rows. Pressure inactive/unavailable continues to emit no persistence rows. Summary statuses distinguish CONTEXT_CHANGED and INCOMPATIBLE_DEFINITION.

## Verification evidence

- Main affected Python execution: **138 PASS in 21.64s**, .pytest_cache/sb-align-final.xml. Covers selection, API, public/internal contracts, selectors, Stage A fixture oracle, business state and pressure. Separate from historical 199 Python PASS.
- Added load-delta and HTTP-segment assertions: **3 PASS**, .pytest_cache/sb-align-delta-segments.xml (overlap main suite).
- Final unknown-context/definition and incompatibility tests: **8 PASS**, .pytest_cache/sb-align-unknown.xml (six overlap main suite, two new cases).
- Spring: **11 PASS**, server/target/surefire-reports/TEST-com.traffic.server.analytics.serving.GoldServingClientTest.xml (6) and GoldServingSecurityTest.xml (5). Separate from historical 21 Spring PASS.
- Contract generator rerun: byte-identical public/internal output. Real fixture HTTP payloads validate against both schemas, including empty Overview and new segment fields.
- Initial Python missing rfc8785 installed into ignored .pytest_cache/sb-align-deps only; manifests unchanged. Initial sandbox loopback failure and fixture stall superseded by passing runs with normal host access. New Java test import and P95 fixture-field typos corrected and rerun.
- PostgreSQL host TCP reachable and service running. Private connection used only in child environment: CONNECTED_READ_ONLY, transactionReadOnly=true, PostgreSQL 18.3, EXISTING_ADMIN_PRECHECK_PASS. No password values printed or saved.
- Physical checkpoint: .pytest_cache/sb-align-environment.json. RAM 1,672,073,216 bytes vs required startup reserve 2,500,000,000. Retained ClickHouse container exited; Spring/FastAPI not listening. Docker engine initially absent inside/outside sandbox; task-started Docker Desktop restored engine but RAM reserve prevented starting the retained stack. No data stores, source writers, SUMO/Kafka/Realtime processes started.
- SQLite checkpoint read-only SHA256 snapshot recorded in .pytest_cache/sb-align-retained-snapshot.json. No retained data modified. No ClickHouse before/after physical hash comparison acquired; do not infer new physical integrity PASS from historical evidence.

| Test obligations | Evidence status |
|---|---|
| T-01/02/04/05/07/08/09 | Existing independent oracle/business/pressure tests executed; tie regression added |
| T-03/10/11/12/13/14/15/16 | New/existing DTO, both schemas, pressure, quality/range, segment/share and Spring regressions PASS |
| T-06 | Conditional source test not required; producer convention frozen |
| T-17 | PASS: authenticated public ADMIN→Spring→FastAPI→GoldReader→SQLite/ClickHouse for both durations, independent oracle/lineage and unchanged hashes; new evidence below |
| T-18 | Scope/diff/credential comparison PASS; no staged paths |

Retained verifier updated to check observedLoad, percentage share, independent source-derived segment intervals and complete Quality. Physical execution has not occurred. Completion requires the stopped retained ClickHouse service and sufficient RAM, then read-only acceptance with independent oracle and before/after physical hashes. No production rollout is authorized.

## Compatibility and release

Existing v1 highShare implements the approved isolated development percentage target. Producers: business_reader.summarize_persistence and business_selection.overview_dto. Consumers verified: de/tests/gold_serving/test_api.py, de/tests/gold_runtime/test_business_serving_selection.py, de/tests/gold/test_stage_a_pressure.py, scripts/verify_stage_b_gold_serving.py. Fraction-specific API/verifier expectations updated; null-only helper tests retained. No Stage C/frontend persistence consumer found by repository search. External/deployed consumers remain unknown; no incompatible deployed client identified from available evidence.

**External compatibility not established; no production rollout authorized.**

## Scope protection

Realtime, SUMO/producer, Kafka/Raw/Bronze/Silver, shared event contracts, Gold computation/physical schemas, publication authority, FastAPI architecture, Spring runtime/security and React unchanged. No retained data writes. Private credentials not copied into source/reports/logs. Exact diff privately compared to credential values: no matches. No unrelated source changes. No commit/push.

## Exact changed files

- `contracts/gold-serving-api-v1.openapi.yaml`
- `contracts/gold-serving-internal-v1.openapi.yaml`
- `de/gold_runtime/business_reader.py`
- `de/gold_runtime/business_selection.py`
- `de/gold_serving/service.py`
- `de/tests/gold/test_stage_a_fixture_oracle.py`
- `de/tests/gold_runtime/test_business_serving_selection.py`
- `de/tests/gold_serving/test_api.py`
- `docs/DEv1/phase-4/phase4b-business-spec/02-metric-specification.md`
- `docs/DEv1/phase-4/phase4b-business-spec/03-analytics-overview.md`
- `docs/DEv1/phase-4/phase4b-stage-a/business-to-gold-traceability.md`
- `docs/DEv1/phase-4/phase4b-stage-b/api-contract.md`
- `docs/DEv1/phase-4/phase4b-stage-b/stage-c-handover.md`
- `scripts/verify_stage_b_gold_serving.py`
- `server/src/test/java/com/traffic/server/analytics/serving/GoldServingClientTest.java`
- `docs/DEv1/phase-4/phase4b-stage-b/kpi-alignment-implementation-report.md` (new; ignored by .gitignore:50 docs/**)

Cleanup: task-started Docker Desktop stopped after verifying no containers were running; retained container never started. Final SQLite SHA256 matches the read-only snapshot taken during this task (not a pre-task or ClickHouse hash proof). Final git diff --check PASS; index remains empty; HEAD unchanged.


## T-17 physical acceptance — 2026-11-30

**T-17 PHYSICAL ACCEPTANCE PASS — SB-ALIGN FUNCTIONAL ACCEPTANCE PASS.** This section supersedes the earlier unavailable-environment checkpoint, not historical test results.

### Environment and execution

Initial host available RAM 7,617,024,000 bytes; startup guard 2,500,000,000 bytes PASSED. PostgreSQL service running/TCP5432 reachable. Docker Desktop initially stopped; task started Desktop and existing retained container `stage-a-physical-e2-8d902990`. After container startup available RAM 3,157,434,368 bytes; minimum during acceptance 2,535,227,392 bytes (runtime floor 1,073,741,824). Guards were unchanged.

Reused registry `.pytest_cache/stage-b-serving-local/registry.json`, retained database `stage_a_probe_8d90299081254468`, checkpoint `.pytest_cache/stage-a-e2e-e2-8d902990-isolated/stage-a-gold-or1jqzlg/checkpoint.sqlite3`, original source outbox/archive, Java21 packaged existing Spring runtime and current Python source. No Spring runtime source changed since package; Python imports current uncommitted alignment changes. Used the existing finite runner with additional ignored focused assertions; checked-in scripts/source were not edited in T-17.

Spring bound 127.0.0.1:8081 and FastAPI 127.0.0.1:18095. Real existing PostgreSQL ADMIN login HTTP200; public physical readiness HTTP200. Existing runner configured Hibernate validate, read-only JDBC/pool with default_transaction_read_only=on and disabled legacy Analytics/Control flags. Credentials loaded from the private operator file in memory, never copied to evidence. Runner provisioned a uniquely named temporary SELECT-only account, then removed it; final system.users contained only pre-existing `default`. No retained source/Gold/PostgreSQL business-data writes or migrations.

### Real public API and oracle comparison

Run key `ef54f19d13faa88557383f1841e39480c98270021af89ba9e9eb46d065ac9ebb`. Public route `/api/analytics/v1/overview` with duration=60/300, range=CUSTOM, fromSec=0, toSec=600. Latest requests run cold/warm; explicit HISTORICAL selectors cover every retained window.

| Duration / selected | HTTP | observedLoad (vehicles) | Valid/expected | Speed km/h | Stopped % | Queue P95 m | High count | Load delta vehicles / relative % | Oracle |
|---|---|---|---|---|---|---|---|---|---|
| 60s / [540,600) | 200 | 4.85, OK | 1020/1020 | 43.3441651613235 | 64.26116838487972 | 9.5 (B/East) | 0/5 | +3.283333333333333 / +209.57446808510636 | PASS |
| 300s / [300,600) | 200 | 3.48, OK | 5100/5100 | 43.73115628583342 | 68.00766283524904 | 17 (C/South) | 1/5 | -1.0299999999999998 / -22.83813747228381 | PASS |

Every primary/diagnostic KPI status above is OK; high count has valid/expected5/5. Delta unit vehicles verified. Prior starts are480 and0 respectively, with matching publication identities. Across all ten60s and two300s selected windows, observedLoad value/status/expected/valid and exact adjacent delta match independent source reconstruction. First-window delta is null with NO_PREVIOUS_WINDOW, not fabricated zero. The300s oracle reads original samples independently, never aggregates60s API responses.

Main probe:90 public data requests, all HTTP200, plus login/readiness. Focused extension:12 historical Overview and2 outside-range Overview requests, all HTTP200, plus a separate real ADMIN login200. Both public/internal generated schemas validate all12 focused payloads. All-window ranking/diagnostics/direction details, heatmap and trend points matched the independent oracle. Source lineage verifies3000 original events and3000 members per duration.

### Quality, percentage and Persistence

Full [0,600) range: Quality COMPLETE, physicalVerification VERIFIED, missingWindows0, reprocessingWindows0 at both durations. Focused requests select0 while range starts atD; selectedOutsideAnalysisRange true, timeline/slotStates exclude selected support window and quality remains COMPLETE. Readers verify actual physical rows/manifests before these claims.

For intersectionC:60s observedHigh1/valid10 → highShare10%, segment[360,420), both censor flags false.300s observedHigh1/valid2 → highShare50%, segment[300,600), leftCensored false/rightCensored true. Other intersections have0% and no segments. All returned shares/intervals/flags agree with independently reconstructed HIGH windows. Segments remain classified window spans, not exact real congestion onset/duration.

This retained run has complete published coverage and known compatible contexts; no physical gap/unpublished result was manufactured or publication pointers changed. Empty/unpublished schema/null behavior and incomplete/context/gap cases retain the previously executed both-schema/API/unit evidence (138-test run and focused follow-ups); they are not claimed as new retained physical gap observations. No missing value was converted into numeric zero.

### Data integrity and publication identity

Before/after checkpoint SHA256: `5b12bb716ada989c70086f15f4be9d21c998046fc8db56adf998a8613fe60d99` (equal). Identity marker, WAL and SHM hashes also equal. Physical direction/intersection/network counts408/120/24, total552 including duplicates; sorted row identities + stored row hashes + actual payload SHA256 aggregate before/after `924b80918bce15c698cf3f1e63667357328a01d5e4a887e090f203cabc001aed` (equal).

60s selected resultId `20dc4f2d718929f1d8f42c588d334159d561df87a6add80d1e14e1b399b7684a`, revision1, scopeEpoch1, coreGeneration300, manifest `c9fdf60608c669bcd991e0e72d00c90e7c26989c076a04cfa0eb03fcf11c393e`.

300s selected resultId `0d20b32cd6d0a2457c54bb9cdd1d3fbeb6944c5bb6d97e773d70b3ffaa2f3251`, revision1, scopeEpoch1, coreGeneration1500, manifest `4b6290794eb020935344ba1be02469494f24cf7c452e7605003db401989d82a1`.

Effective-publication predicates, payload/manifest checks and independent source lineage all passed; unchanged authority hashes preserve publication pointers/revisions. No mismatch detected.

### Evidence and scope

Private local evidence directory `.pytest_cache/sb-align-t17-01/`: `physical/runner-result.json`, `physical/public-probe/probe-result.json`, `physical/public-probe/source-lineage.json`, `physical/public-probe/oracle-60.json`, `oracle-300.json`, `overview-60-cold.json`, `overview-300-cold.json`, all-window payloads, request/process-memory diagnostics, and `focused-physical.json`. Supporting execution wrappers/assertions are ignored local evidence artifacts, not application code. No credentials printed or included in the report; auth cookies/login responses were not persisted.

Only this ignored report changed in T-17; all15 pre-existing tracked changes and the approved plan were hash-checked unchanged. No commit/push. No new architecture, source producers, Realtime, Control, Kafka or materialization process. Runner stopped owned Spring/FastAPI processes and removed temporary account. Task stops only its own ClickHouse/Desktop startup. External compatibility remains unestablished and production rollout remains unauthorized. SB-ALIGN acceptance is closed; separate architecture optimization can be considered under its own authorization.

Final cleanup verified: owned process PIDs absent; ports8081/18095 closed, pre-existing PostgreSQL5432 still reachable. Task-started ClickHouse container and Docker Desktop stopped. All pre-existing source and plan hashes unchanged; index empty and HEAD unchanged.
