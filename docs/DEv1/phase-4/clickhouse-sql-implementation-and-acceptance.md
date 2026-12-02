# ClickHouse Gold implementation and functional acceptance

Status: **GOAL COMPLETE — P1/P2/P3/P4 PASS.** Actual canonical-source SQL computation, independent oracle, physical reconciliation, restart, full frozen replay and real authenticated Spring ADMIN acceptance passed. No production cutover, commit or push was performed.

## Implemented execution path

The isolated Stage A/B drain now creates identity-v2 obligations for new work. Python verifies canonical Silver bundles and measurement provenance, qualifies the window, and durably seals the complete analytical input. SQLite remains the authority for work, generation, metadata, revision and publication. ClickHouse performs every general KPI calculation and all direction/intersection/network rollups. The existing publisher and Gold Reader are reused.

Legacy identity-v1 work retains its Python handler and original result codec. A v2 obligation cannot fall back to general Python computation. Its Pressure mode is immutable and participates once in the sealed hash. Schema v3 requires a non-NULL v2 mode and preserves NULL on legacy rows.

Full physical fact readback happens at first materialization. Later windows reuse the SQLite VERIFIED receipt and transfer only their sealed references and masks into ClickHouse temporary input tables. SQL validates exact membership and physical occurrences before computing from that same session snapshot. Stored hashes are not claimed to detect privileged metric-value tampering; suspected corruption stops affected work for re-attestation.

## Numerical and Pressure policy

Float64 terms are sorted by sealed due tick and reduced with sequential arrayFold. Higher grains reduce direction statistics in lexical identity order. Integer counts/sums, denominators, NULL/status rules and exact nearest-rank queue P95 preserve the Business definitions. V2 low bits may differ from math.fsum; retries of one durable v2 obligation must produce identical canonical bytes.

The deployed ClickHouse 24.3.18.7 native Decimal division returned 0.2666666666666666666666666666 for 0.8/3; Python precision-28 half-even returned 0.2666666666666666666666666667. New Pressure-enabled obligations therefore pin python_decimal_v1 before sealing. ClickHouse supplies the bounded sufficient statistics; Python completes only Pressure direction/classification/intersection/network policy. There is no second SQL round trip for Pressure. sql_decimal_v1 remains fail-closed pending exact parity acceptance. Pressure-disabled work pins disabled_v1.

The tested client is pinned to clickhouse-connect 1.6.0. The physical server supports the required ordered arrayFold and session temporary-table protocol. Reference capabilities: [array functions](https://clickhouse.com/docs/sql-reference/functions/array-functions), [HTTP sessions](https://clickhouse.com/docs/interfaces/http).

## Portable isolated setup

All connection settings are external. No private JSON or absolute Windows path is referenced by the implementation. Allocate a new empty database named stage_a_probe_ followed by 16 lowercase hexadecimal digits. Never use a production database or retained output database as a fresh migration target.

Use the existing Compose ClickHouse service/image. Supply the normal SILVER_CLICKHOUSE_* settings, SILVER_CHECKPOINT_PATH, SILVER_V1_BRONZE_PATH and SILVER_V1_ARCHIVE_ROOT for your own accepted read-only source. Initialize the isolated Gold output and analytical tables once using a separate schema administrator and these Python interfaces:

    target = open_clickhouse_target()
    target.initialize()
    initialize_verified_tables(target.client, target.database)
    target.client.close()

The functions are in de.gold_runtime.stage_a and de.gold_runtime.business_verified_input. The latter remaps migration 009 to the explicitly validated disposable database and verifies every column/type and MergeTree sorting key. It never executes the smart_traffic migration against an existing production store.

Create private operator-managed accounts. Replace the example database/user names with your own; configure authentication privately:

    GRANT SELECT, INSERT ON stage_a_probe_aabbccddeeffaabb.* TO gold_materializer;
    GRANT CREATE TEMPORARY TABLE ON *.* TO gold_materializer;
    GRANT SELECT ON stage_a_probe_aabbccddeeffaabb.* TO gold_computation;
    GRANT CREATE TEMPORARY TABLE ON *.* TO gold_computation;

Normal runtime environment example (password values are placeholders):

    STAGE_A_CH_PROBE=1
    STAGE_A_CH_PROBE_HOST=127.0.0.1
    STAGE_A_CH_PROBE_PORT=8123
    STAGE_A_CH_PROBE_DATABASE=stage_a_probe_aabbccddeeffaabb
    STAGE_A_CH_PROBE_USER=gold_materializer
    STAGE_A_CH_PROBE_PASSWORD=<load privately>
    STAGE_A_CH_SQL_USER=gold_computation
    STAGE_A_CH_SQL_PASSWORD=<load privately>
    STAGE_A_CH_INITIALIZE_SCHEMA=0

Do not grant persistent UPDATE, DELETE, TRUNCATE, DROP, ALTER or ownership to either runtime account. The engine verifies their direct grant scope. Materialization finishes on the append-only connection; selection, validation and aggregation run in one separate SELECT-only persistent-data session with temporary-table privileges. Each computation owns a unique session ID and disables driver retries. Losing the session discards its snapshot; the existing runtime lane retries the same sealed obligation.

Use python -m de.gold_runtime.stage_a allocate followed by drain --help for your own checkpoint, source identities, time budget and optional approved Pressure definition/holdout. Production Core remains schema v1 and rejects the isolated v3 checkpoint. The isolated projection guard is 2 MiB compressed / 16 MiB decoded, with the existing 8 MiB pending budget and memory/disk admission guards retained.

Gold serving continues to use the existing registry and a third account with only the three explicit Gold-table SELECT grants. Spring uses standard SPRING_DATASOURCE_URL, SPRING_DATASOURCE_USERNAME and SPRING_DATASOURCE_PASSWORD. See server/.env.stage-b.example and the existing Stage B setup instructions. Private PostgreSQL configuration is a local acceptance input only and is never required by application code.

## Physical source and Gold reconciliation

Evidence root: `.pytest_cache/gold-sql-acceptance/`. These local raw artifacts and checkpoints are intentionally ignored. This report records their outcomes without embedding private configuration or raw service logs.

The existing Compose service uses `clickhouse/clickhouse-server:24.3`, HTTP `8123:8123` and native `9000:9000`. Docker was initially unavailable. Once available, physical acceptance ran on the repository-configured local HTTP endpoint, using a separate retained-source volume copy. The original stopped source volume was mounted read-only for that copy; its original container was never started or modified. The actual test server reports **24.3.18.7**. New outputs and fault injection are confined to owned `stage_a_probe_*` databases.

Source identity:

- Run: `stage-a-8d902990812544689b9f4668b823c525`, generation 1.
- Run key: `ef54f19d13faa88557383f1841e39480c98270021af89ba9e9eb46d065ac9ebb`.
- Topology: `v1:sha256:ade7ab048d8110ed9bf920696fdfa3d78191e46ac365eecc7af49ca6412b1837`.
- Manifest: `2ae5089b08359d9756acbdef48a27d360930112d2a92911e1575ed8a566c6690`.
- Archive head: `9b218f622e2c13a108460ed6ce37434caf85817cb5338b6338ac810861dd8a66`.
- Approved Pressure definition digest: `6dc7c0aca64d8f1dfedff1c1132ad18c96f836298b3f556cbb1b91c57727f8de`.

Canonical verification consumed **3,000 accepted changes and 3,000 measurement receipts**, covering 600 scheduled seconds, five intersections and 17 directions. Actual input includes 10,200 queue and occupancy samples, with 9,090 queue zeros and 8,952 occupancy zeros. The bounded first drain stopped INCOMPLETE after six publications with no faults. Resuming the same checkpoint with separate restricted materializer/computation accounts completed **DRAINED: 12 publications, no faults, holds or pending work**. The subsequent restart performed no materialization and retained all twelve revision-1 pointers.

`live-reconciliation.json` records every window, obligation, sealed hash, result ID, payload hash, row-manifest hash, scope and effective epoch. It checked all physical rows against saved SQLite canonical bytes and the Gold Reader. Combined publication digest: `ad5651ce1a3faca7160af1c4d7101988f54110d79d251e80585b0b6dba6e5c5c`.

| Physical object | Selected real-source count | Check |
|---|---:|---|
| `gold_verified_direction_fact_v1` | 10,200 | Unique IDs; all ledger receipts VERIFIED |
| `gold_verified_window_member_v1` | 20,400 | Unique exact manifest references; all VERIFIED |
| `gold_verified_window_manifest_v1` | 12 | Exact v2 seal/mode/member identities; all VERIFIED |
| Direction Gold | 204 | Exact saved rows and Reader verification |
| Intersection Gold | 60 | Exact saved rows and Reader verification |
| Network Gold | 12 | Exact saved rows and Reader verification |

All **10,200 fact IDs are reused across the 60s and 300s manifests**. There are ten 60s windows starting at 0, 60, …, 540 and two 300s windows starting at 0 and 300. Each window has 17 direction, five intersection and one network row. The source dataset contributes 276 Gold rows (230 + 46). The database also contains separate controlled fixture rows; its 429-row whole-database preservation check must not be confused with the selected 276 source rows.

`source-oracle.json` reports physical verification PASS: the independent source oracle checks all ten 60s and both 300s windows, all 276 typed physical rows, and exact source lineage (3,000 members per duration). This is new SQL-path evidence, not a reuse of the previous Python-only acceptance.

### Full retained-source replay and restart

The separate replay database/checkpoint reached DRAINED with 12 publications, 276 Gold rows, 6,000 verified source members and no faults, holds or pending work. Replay ID: `fdce6a14b54f0794aa8c9f20514ff3f4e319435d21dfe2f652d0f7ef531c22a7`. `replay-comparison.json` reports **PASS** for all twelve windows: canonical payload bytes, payload hashes, row-manifest bytes/hashes, Core input hashes and computation/Pressure modes are identical to the first source run. Replay uses distinct namespace-bound result IDs; both runs retain revision 1. All 276 replay physical Gold rows and both-duration Gold Reader results match the saved SQLite authority.

`replay-oracle.json` independently verifies the replay against the retained raw/source measurements and actual physical output: ten 60s windows/230 rows, two 300s windows/46 rows, and 3,000 lineage members per duration. `replay-restart.stdout.json` reports DRAINED, unchanged twelve revision-1 publications, no new materialization, faults or holds. The post-restart physical byte/hash comparison passes again. Frozen replay does not resume live metadata ingestion; its terminal metadata-at-tail flag is not a claim about the current live source.

## Real ADMIN and compatibility acceptance

The existing acceptance runner was parameterized to accept the explicit isolated container/database/checkpoint. It launched the actual Gold Reader/FastAPI and Spring services, authenticated an ADMIN through the existing public Spring transport, and used the new v2 SQLite authority and SQL-produced physical Gold. PostgreSQL authentication against `traffic` succeeded with read-only transactions. The private local JSON supplied credentials to process environment only; application code does not reference it.

- `public-v2/runner-result.json`: **SCOPED_PHYSICAL_PASS**. Authority files unchanged. The entire selected database's 429 Gold rows retained the same physical identity/payload digest before and after serving: `a85ec144fef2b53e4865748a819d81850d6fd945849729be27c588f88670c92b`.
- `public-v2/public-probe/probe-result.json`: **PROBE_PASS**, transport `AUTHENTICATED_PUBLIC_SPRING`. Both-duration latest/schema/all-window independent oracle, direction details, chart/ranking/persistence and finite response checks passed.
- `public-v2/live-failures.json`: real ClickHouse outage → 503 `GOLD_CLICKHOUSE_UNAVAILABLE`; same session after recovery → 200; invalid internal token → 401. No scheduled activity observed. Owned Python/Spring processes stopped and their temporary service account was removed.
- `legacy-reader.json`: original schema-2 legacy checkpoint unchanged; physical Reader verifies ten 60s windows/230 rows and two 300s windows/46 rows. An online copy migrated 2 → 3 with identical legacy Business rows, canonical bytes, hashes and effective pointers.

The generic public probe labels long-range capacity NOT_VERIFIED and lists broader historical B-AC gates separately. Capacity testing and benchmarks are outside this functional P1–P4 goal. New SQL fault/recovery evidence below supplies the required functional gates; this report does not relabel the historical full Stage B capacity matrix as newly accepted.

## Functional tests and recovery evidence

Results have overlapping coverage and are **not added into a combined total**. Physical tests actually execute ClickHouse. Controlled synthetic-source vectors are distinguished from the separate full retained canonical-source drain.

| Check | Result | Evidence/scope |
|---|---|---|
| Physical SQL/session/integrity/recovery suite | 60 PASS, 0 FAIL, 0 SKIP | `physical-tests.xml`; both durations, three grains, numeric edge cases, reference corruption, publication and replay |
| Physical quality-to-publication suite | 10 PASS | `quality-tests.xml`; measured zero, unavailable, conflicted/missing slot, invalid time; both durations, physical Gold and Reader |
| Physical resource guards | 1 PASS | `test_physical_query_row_byte_and_memory_guards`; row, byte, memory and query-time failures enforced |
| Identity/migration/qualification/materializer guards | 26 PASS, 3 physical SKIP | `identity-tests-final.xml`; physical tests separately executed above |
| State/runtime/migration after immutable identity guard | 35 PASS | Focused affected suites; legacy bytes and invalid mode/update rejection |
| Reader/identity affected checks | 64 PASS | Focused final compatibility checks |
| Final physical numeric/output/attestation checks | 21 PASS, 2 deselected | Changed validation paths only |
| Affected runtime/serving compatibility | 93 PASS | Host execution; one existing Starlette deprecation warning |
| FastAPI compatibility | 29 PASS | Host execution; sandbox Windows socketpair limitation avoided |
| Registry compatibility | 14 PASS | Schema-2/schema-3 authority validation |
| Physical exact Pressure threshold boundaries | 2 PASS | HIGH boundary at both 60s and 300s under pinned Decimal policy |

Coverage includes session persistence/isolation/concurrent separation/loss/fresh retry; append-only writer and separate SELECT-only computation grants; altered physical values/NaN and identical/conflicting duplicates rejected before VERIFIED; ambiguous INSERT reconciliation and reclaimed WRITING ledger entries; exact cardinality/reference errors in SQL; stale generation/dirty metadata rejection; result validation before save; ambiguous Gold write and crash before CAS recovery; restart after CAS; metadata replacement/withdrawal with durable pointer invalidation; and frozen replay. Existing publisher/Core failure-boundary tests are reused for unchanged code alongside physical SQL integration tests. No new fault test deletes retained business rows.

Numerical tests use the unchanged Python implementation as an independent oracle. Ordered Float64 results permit the documented versioned rounding tolerance; repeated computation with reversed insertion order and changed thread count produces byte-identical v2 output. Counts, P95, identities, NULL/status and deterministic tie rules remain exact. The legacy oracle and Pressure implementation were not edited.

## P1–P4 acceptance matrix

| Criterion | Status | Evidence |
|---|---|---|
| P1 schemas, identity, complete physical fact attestation | PASS | Migration 009; 10,200 VERIFIED facts; first-write negative tests; immutable v2 seal/mode tests |
| P1 reusable facts, manifest/member sets, sessions | PASS | 20,400 members/12 manifests; 10,200 cross-duration reused IDs; physical session/resource/grant tests |
| P1 isolated migration and legacy preservation | PASS | `legacy-reader.json`; rollback/foreign-key/invalid-mode tests |
| P2 SQL numerical computation, all grains/durations | PASS | `source-oracle.json`; physical SQL oracle tests and threshold tests |
| P2 qualification, integrity and deterministic reductions | PASS | Physical quality/reference tests; ordered fold/signed widening checks; repeat/thread-order tests |
| P3 durable v1/v2 routing, publisher and SQLite fences | PASS | Physical engine/coordinator tests; `live-reconciliation.json`; twelve effective revision-1 pointers |
| P3 actual source restart | PASS | `restart.stdout.json`: DRAINED; no materialization, no faults, unchanged pointers |
| P3 full frozen actual source replay | PASS | `replay-comparison.json`, `replay-oracle.json`, `replay-restart.stdout.json`; twelve byte/hash-identical windows and 276 physically verified rows |
| P4 physical Reader and unchanged FastAPI/Spring DTOs | PASS | Source oracle, Reader reconciliation, real `public-v2` ADMIN checks |
| P4 legacy serving and preservation | PASS | Legacy schema-2 and copied schema-3 Reader checks; source and authority preservation proofs |
| P4 complete cross-layer closure | PASS | Full source/replay oracle, actual ADMIN transport, recovery/legacy evidence and `final-scope-audit.json` |

Remaining blockers: **NONE**. Functional acceptance is complete within the authorized isolated scope. Performance/capacity acceptance, SQL-native Decimal Pressure parity and production deployment are not claimed. The approved pinned Python Decimal Pressure policy is the implemented compatibility path, not a general Python numerical fallback.

## Exact implementation file scope

Modified tracked files:

1. `de/gold_runtime/business_clickhouse.py` — validate the three additional analytical tables in an isolated target.
2. `de/gold_runtime/business_materialization.py` — canonical fact/provenance capture, sealed qualification and v2 routing.
3. `de/gold_runtime/business_publication.py` — reject stale v2 Core work or dirty metadata at save.
4. `de/gold_runtime/business_reader.py` — version-aware identity verification, compatible legacy reads.
5. `de/gold_runtime/business_state.py` — isolated schema v3 and canonical v2 sealing.
6. `de/gold_runtime/checkpoint_store.py` — accepted-schema hook; production Core remains v1.
7. `de/gold_runtime/stage_a.py` — isolated SQL runtime connections, mode pinning and external settings.
8. `de/gold_serving/registry.py` — schema-3 authority support with required identity columns.
9. `de/requirements.txt` — pin tested ClickHouse client.
10. `de/tests/gold_runtime/test_stage_a_business_state.py` — updated isolated schema assertions.
11. `de/tests/gold_runtime/test_stage_a_runtime.py` — canonical fixture measurement identity.
12. `scripts/run_stage_b_retained_acceptance.py` — explicit isolated acceptance target parameters.

Created implementation/migration files:

13. `de/gold_runtime/business_identity.py`
14. `de/gold_runtime/business_input.py`
15. `de/gold_runtime/business_schema_v3.py`
16. `de/gold_runtime/business_session.py`
17. `de/gold_runtime/business_sql.py`
18. `de/gold_runtime/business_sql_engine.py`
19. `de/gold_runtime/business_verified_input.py`
20. `de/migrations/009_create_gold_verified_analytics_v1.sql`

Created tests:

21. `de/tests/gold_runtime/test_business_input.py`
22. `de/tests/gold_runtime/test_business_schema_v3.py`
23. `de/tests/gold_runtime/test_business_session.py`
24. `de/tests/gold_runtime/test_business_sql.py`
25. `de/tests/gold_runtime/test_business_sql_engine.py`
26. `de/tests/gold_runtime/test_business_sql_recovery.py`
27. `de/tests/gold_runtime/test_business_verified_input.py`
28. `de/tests/gold_runtime/test_business_verified_input_physical.py`

Ignored documentation edited/created in place:

29. `docs/DEv1/phase-4/clickhouse-sql-optimization-plan.md`
30. `docs/DEv1/phase-4/clickhouse-sql-implementation-and-acceptance.md`

Migration 009 and the isolated SQLite migration are internal only. No public API, shared V1 contract, Realtime source, production schema/data, KPI definition or unrelated file is changed. No benchmark, CPU profile or production cutover was performed.

## Git and portability audit

Working branch: `codex/phase-1-v1-raw`. Unchanged HEAD: `4f9db82e63f268755e31d6c65f7cb621df4cb8b6`. Twelve tracked modifications and sixteen untracked implementation/test files, plus the two ignored documents above. Nothing staged; no commit or push. Both documents match `.gitignore:50:docs/**`; `.gitignore` is unchanged. Raw `.pytest_cache` artifacts, databases, local orchestration scripts and private credentials remain ignored/outside the repository delivery.

The setup uses external environment variables and user-supplied checkpoint/source paths. Runtime source contains no hardcoded acceptance-machine path or private PostgreSQL JSON dependency. Standard Spring datasource environment variables remain supported. See the portable setup above and existing `server/.env.stage-b.example` for placeholders only. `final-scope-audit.json` reports PASS: 30 reviewed files, no files outside scope, no staged files, no private-value matches and no absolute runtime dependencies. A separate private-key/API-token pattern scan found no matches. `git diff --check` passes; Git only reports normal LF-to-CRLF conversion notices.

Acceptance lifecycle: the owned FastAPI/Spring services were stopped, temporary runtime/service accounts removed (final matching account count zero), and the owned `stageb-gold-source` ClickHouse container was stopped after final readbacks to release memory/port 8123. Its separate copied volume and all test evidence/checkpoints are retained. Original retained containers/volumes and PostgreSQL remain untouched by cleanup. To resume this particular local evidence server, the operator may start the retained owned container; a new developer uses the existing Compose ClickHouse service and their own isolated source/configuration instead.

Recommended commands are advisory only: inspect the exact 28 implementation/test paths above, stage them individually or as an explicit reviewed path array, then review `git diff --cached --stat`, `git diff --cached --check` and scan exact staged contents privately before committing. Do not stage raw evidence or private configuration. Because docs are ignored, a later authorized documentation commit would require separately reviewing and explicitly force-adding only the two exact safe Markdown paths; no force-add was performed during this task.



### Advisory selective commands (not executed)

After a separate review/authorization, the following PowerShell commands select only the 28 implementation/test files. They do not include ignored documentation or raw artifacts. Complete a private scan of the exact staged diff before running the commit/push lines. For an authorized documentation delivery, separately review the two exact Markdown paths listed above and stage only those documents explicitly; do not force-add any directory.

```powershell
$stageBFiles = @(
    'de/gold_runtime/business_clickhouse.py'
    'de/gold_runtime/business_materialization.py'
    'de/gold_runtime/business_publication.py'
    'de/gold_runtime/business_reader.py'
    'de/gold_runtime/business_state.py'
    'de/gold_runtime/checkpoint_store.py'
    'de/gold_runtime/stage_a.py'
    'de/gold_serving/registry.py'
    'de/requirements.txt'
    'de/tests/gold_runtime/test_stage_a_business_state.py'
    'de/tests/gold_runtime/test_stage_a_runtime.py'
    'scripts/run_stage_b_retained_acceptance.py'
    'de/gold_runtime/business_identity.py'
    'de/gold_runtime/business_input.py'
    'de/gold_runtime/business_schema_v3.py'
    'de/gold_runtime/business_session.py'
    'de/gold_runtime/business_sql.py'
    'de/gold_runtime/business_sql_engine.py'
    'de/gold_runtime/business_verified_input.py'
    'de/migrations/009_create_gold_verified_analytics_v1.sql'
    'de/tests/gold_runtime/test_business_input.py'
    'de/tests/gold_runtime/test_business_schema_v3.py'
    'de/tests/gold_runtime/test_business_session.py'
    'de/tests/gold_runtime/test_business_sql.py'
    'de/tests/gold_runtime/test_business_sql_engine.py'
    'de/tests/gold_runtime/test_business_sql_recovery.py'
    'de/tests/gold_runtime/test_business_verified_input.py'
    'de/tests/gold_runtime/test_business_verified_input_physical.py'
)
git add -- $stageBFiles
git diff --cached --stat
git diff --cached --check
# Inspect the staged contents and complete the private credential/scope audit.
git commit -m "Implement isolated ClickHouse Gold SQL computation and acceptance"
git push origin HEAD:codex/phase-1-v1-raw
```
