# Stage B execution evidence index

Final pre-push evidence audit: 2026-11-30, Asia/Bangkok. **STAGE B FUNCTIONAL ACCEPTANCE PASS — READY FOR STAGE C** at the recorded isolated configuration. Actual physical runs are dated2026-11-29. Implementation baseline `3633cf861de94c41de1133b19ffba9d3b75b6792`, branch `codex/phase-1-v1-raw`. [Acceptance](functional-acceptance-result.md) records every B-AC expected/observed result; [inventory](change-inventory.md) gives exact paths/purposes/hashes. Test reports, raw logs and retained physical artifacts remain local ignored evidence and are not included in the Git delivery; the IDs below identify the inspected evidence used for these recorded results.

## Authoritative final evidence

| ID / artifact | Result | Scope / limit |
|---|---|---|
| T199 combined Python (local ignored evidence; not committed) |199 PASS,0 FAIL/ERROR,1 SKIP;43.33s | New serving/reader and existing Stage A runtime/state/CH/Pressure tests, including11 explicitly enabled disposable physical cases. The pre-existing opt-in Stage A physical skip grants no credit. |
| S21 Spring reports (local ignored evidence; not committed) |21 PASS,0 FAIL/ERROR/SKIP;20.104s,21:41:51+07:00 | Nine explicitly selected classes, including existing security/legacy and Realtime4/4. Java production sources unchanged since these tests. Subsequent package build skips tests intentionally and succeeds. |
| T62 affected helper/path checks (local ignored evidence; not committed) |62 PASS,0 FAIL/ERROR/SKIP;4.31s | Only affected duration/population fixture and portable registry-path tests after the199 run; overlaps T199, not additional unique coverage. |
| T2 affected physical-range checks (local ignored evidence; not committed) |2 PASS,0 FAIL/ERROR/SKIP;26.16s | Only actual30/120-window tests affected by the generalized fixture builder,9 deselected. Overlaps T199. |
| P07 real public runner (local ignored evidence; not committed), public probe (local ignored evidence; not committed) |SCOPED_PHYSICAL_PASS / AUTHENTICATED_PUBLIC_SPRING | Existing PostgreSQL ADMIN → Spring8081 → persistent Python18095 → GoldReader → retained SQLite/CH24.3.18.7. Both durations/all12 windows; full independent source comparison. Original authority/physical hashes match. |
| P07 readiness (local ignored evidence; not committed), service inventory (local ignored evidence; not committed) |HTTP200 READY, minimal stack | Existing PG + owned Python/Spring + retained CH only; source/Realtime/Control disabled. Actual explicit SELECT grants, schema/type and health checks. |
| P07 60s oracle (local ignored evidence; not committed), 300s oracle (local ignored evidence; not committed) |10/2 windows match3000 source events | Selected KPI coverage/status/values, all ranks/order/severity, independent pressure/queue argmax and every retained selected direction metric. |
| P07 chart60 (local ignored evidence; not committed), chart300 (local ignored evidence; not committed) |50/10 heatmap cells,250/50 total trend points,5 persistence rows each | Every metric/status/argmax, boundary/publication and complete compatible retained persistence count/share/streak/first/peak independently verified; warm responses also checked. Intersection-only trend counts200/40. |
| P07 source lineage (local ignored evidence; not committed) |3000 event payload hashes;3000 memberships per duration | Independent retained Outbox versus actual Core proofs; no re-ingestion/materialization. |
| P07 request samples (local ignored evidence; not committed), query logs (local ignored evidence; not committed) | Cold/warm60/300, retained ranges, two concurrent requests PASS | Warm repeated selectors reuse connections but may reread rows; session page/detail reuse is separately revalidated. Request/query/row/byte/SQLite/RSS observations are finite, not an SLA. |
| P14 public cases (local ignored evidence; not committed) |PASS | Real ADMIN/Spring + new disposable17-approach authority/physical DB/proxy. Historical1320 outside0–600 preserved, publish1440 leaves token stable, Follow1440, explicit300s1200 WAITING/nulls. Actual400/404/409/410/422/429/503/504; dense512KiB failure, transport deadlines, canceled-client admission/recovery, metadata0 data queries, cached outage/recovery0 row rereads. |
| P14 restart (local ignored evidence; not committed) |Old token410, fresh selection200 | Real adapter restart with same secrets; no durable session mutation. |
| P14 upstream-auth isolation (local ignored evidence; not committed) |Wrong internal token502 GOLD_UPSTREAM_AUTH_FAILED, dashboard session200, restored catalog200 | Actual public session remains valid; upstream token failure never masquerades as dashboard401. |
| P14 runner/preservation (local ignored evidence; not committed), inventory (local ignored evidence; not committed) |SCOPED_PHYSICAL_PASS; originals unchanged; cleanup complete | External datasource environment, read-only PG/Hikari, schema validate, existing ADMIN precheck, Spring launched from a non-checkout working directory, Java via JAVA_HOME/PATH. Temporary account/database and owned children cleaned. |
| M15 complete finite cases (local ignored evidence; not committed), costs and peaks (local ignored evidence; not committed) |Five PASS cases: selected60,5m60,15m60,30m60,120-window300 | Fresh owned Python/Spring/CH processes per case including startup, cold/warm requests; latency/queries/rows/bytes/composite SQLite phase time/current+peak RSS. One-intersection fixtures; no general17-direction capacity guarantee. Retained rows fingerprint equal, PostgreSQL read-only. |
| M15 container accounting (local ignored evidence; not committed) |memory.max805306368B, OOM/OOM-kill0, memory.peak unavailable | Kernel VmHWM is raw process lifetime high-water, not cgroup charge; max events575 indicate limit pressure. Do not equate raw process peaks to the768MiB charged-memory ceiling or claim no pressure. |
| L4 actual SQLite locks (local ignored evidence; not committed) |4 PASS | Exclusive locks on fresh rollback-journal authority copies: conditional/cold/warm/post-CH phases503, release/recovery/no leaked transaction. No journal changes on retained originals. |
| Two physical registries (local ignored evidence; not committed) |PASS, included in T199 | Actual production Registry routes separate run/window identities, checkpoint files, runtime-bound DBs and RO users: native30/50 km/h, catalog pagination, cross-run token409, A-only invalidation/B-cache200. |
| Unsupported methods (local ignored evidence; not committed) |2 PASS, included in T199 |60+300 HTTP Overview/detail unsupported occupancy method preserves qualified native speed/stops/queue; Pressure stays null/unranked. |
| PORT portability audit (local ignored evidence; not committed), final source/doc/secret audit (local ignored evidence; not committed) |PASS | No machine-specific runtime/JDK/private-JSON path; actual external-config Spring startup from separate working directory. Final64-file/19-log scan has no literal private-password match and the safe example has no filled secrets. Static path/config audit + actual Windows run, not Linux/macOS certification. |
| [Portable setup](portable-setup.md), [safe environment reference](../../../../server/.env.stage-b.example) |Delivered and source-checked | Fresh own-development DB/login/schema/ADMIN initialization, validate-mode serving, environment configuration, own registry/CH credentials, optional Docker context and no fixed Windows user paths. Private JSON is optional acceptance-helper input only. |

Earlier metadata-only/payload/internal probes and failed attempts remain preserved under their original ignored directories. They are historical steps, not replacements for the final public evidence. The previous PostgreSQL28P01 blocker and sandbox-only “not listening” conclusion are superseded by successful host read-only JDBC18.3, existing ADMIN precheck and real public runs. No old credential was retried after the owner marked it outdated.

## Commands and evidence reuse

T199 is intentionally reused; its exact original scoped command was:

```powershell
$env:STAGE_B_PHYSICAL_FIXTURES = '1'
$env:PYTHONPATH = (Join-Path (Get-Location) '.pytest_cache/stage-b-dependencies')
python -B -m pytest de/tests/gold_serving de/tests/gold_runtime/test_business_serving_selection.py de/tests/gold_runtime/test_business_serving_batch.py de/tests/gold_runtime/test_stage_a_runtime.py de/tests/gold_runtime/test_stage_a_business_state.py de/tests/gold_runtime/test_stage_a_business_clickhouse.py de/tests/gold/test_stage_a_pressure.py -q -o junit_family=xunit1 --basetemp=.pytest_cache/stage-b-physical-final-regression-v3 --junitxml=.pytest_cache/stage-b-physical-final-scoped-v3.xml
```

S21 used:

```powershell
# From server/, with your own Java21 configured:
.\mvnw.cmd '-Dtest=GoldServingClientTest,GoldServingSecurityTest,NetworkAnalyticsControllerTest,IntersectionAnalyticsServiceTest,GoldAnalyticsMapperTest,GoldQueryAllowlistTest,SecurityIntegrationTest,RealtimeAggregateServiceCurrentRunTest,RealtimeConsistencyCheckerTest' test
.\mvnw.cmd '-DskipTests' package
```

Spring counts: GoldServingClient5, GoldServingSecurity5, NetworkAnalyticsController1, GoldAnalyticsMapper1, GoldQueryAllowlist1, IntersectionAnalyticsService2, SecurityIntegration2, RealtimeAggregateServiceCurrentRun2, RealtimeConsistencyChecker2.

Final physical command forms (repository root; set private path/JDK using your own environment, never password literals):

```powershell
$env:PYTHONPATH = (Join-Path (Get-Location) '.pytest_cache/stage-b-dependencies')
python -B -m scripts.run_stage_b_retained_acceptance --connection-file $privateConnectionPath --registry .pytest_cache/stage-b-serving-local/registry.json --evidence-dir .pytest_cache/stage-b-physical-public-07
python -B -m scripts.run_stage_b_retained_acceptance --public-cases --connection-file $privateConnectionPath --registry .pytest_cache/stage-b-serving-local/registry.json --evidence-dir .pytest_cache/stage-b-public-final-14
python -B -m scripts.verify_stage_b_memory_cases --connection-file $privateConnectionPath --evidence-dir .pytest_cache/stage-b-memory-cases-15
python -B -m pytest de/tests/gold_serving/test_registry.py de/tests/gold_serving/test_api.py de/tests/gold_runtime/test_business_serving_selection.py -q --basetemp=.pytest_cache/stage-b-portability-targeted --junitxml=.pytest_cache/stage-b-portability-targeted.xml
# Physical range helper check explicitly enabled STAGE_B_PHYSICAL_FIXTURES=1:
python -B -m pytest de/tests/gold_serving/test_physical.py -k full_union -q -o junit_family=xunit1 --basetemp=.pytest_cache/stage-b-affected-physical-helper --junitxml=.pytest_cache/stage-b-affected-physical-helper.xml
```

Indexed outputs already exist; choose fresh evidence/basetemp paths if deliberately rerunning. Do not delete historical evidence or treat replayed samples as new independent datasets. Standard application startup needs no private JSON or local retained-example script. The private override is never copied into Git/logs/reports; helper logs omit credentials/cookies, and the application receives standard environment variables.

Windows sandbox cannot reliably access host TCP/CIM/Docker; actual host verification ran outside it with authorization. The private file was read there without exposing its content. Existing local packages were reused; missing existing pin rfc8785==0.1.4 was installed only in an ignored task dependency directory. No global dependency/POM change.

## Recorded finite cost and memory samples

Values below come from M15 cold/warm public requests; process peaks include each fresh case's startup. CH VmHWM is reported raw inKiB as provided by the kernel. Each row is one sample pair, not a percentile or SLA.

| Case | Windows | Cold/warm seconds | Cold data queries / raw rows / payload bytes | Python peak B | Spring peak B | CH VmHWM KiB |
|---|---:|---|---|---:|---:|---:|
| Selected60s (selected+exact predecessor) |1 analysis|0.786 /0.099|6 /6 /6286|72478720|363147264|777520|
| Last5m60s |5|0.910 /0.211|15 /15 /15715|72728576|349835264|937068|
| Last15m60s |15|1.118 /0.381|45 /45 /47139|73654272|351371264|1045452|
| Last30m60s |30|1.373 /0.747|90 /90 /94212|74678272|350793728|782612|
| Near-cap300s |120|3.301 /2.965|360 /360 /383382|81338368|346705920|929328|

The full raw cold/warm diagnostic dictionaries include sqlitePhases/sqliteSeconds and both process fields. Python query counts exclude setup/grant/schema/health calls and cannot be treated as all wire requests. The container's configured limit stayed768MiB; cgroup memory.peak was unavailable and OOM counters0, so no claim of an exact cgroup peak. Runtime host1GiB floor and startup2,500,000,000B reserve remained enforced.

## Retained identity and preservation

Run `ef54f19d13faa88557383f1841e39480c98270021af89ba9e9eb46d065ac9ebb`; simulation `stage-a-8d902990812544689b9f4668b823c525`. Allocation file `.pytest_cache/stage-a-e2e-e2-8d902990-isolated/gold-checkpoint.txt` plus its isolation marker identifies the authority. Target `stage_a_probe_8d90299081254468` at127.0.0.1:18125, retained CH24.3.18.7 and original volume. No original source/Gold pipeline or data was regenerated.

Manifest `2ae5089b08359d9756acbdef48a27d360930112d2a92911e1575ed8a566c6690`; approved Pressure `6dc7c0aca64d8f1dfedff1c1132ad18c96f836298b3f556cbb1b91c57727f8de`; fixed-E2 profile `3ada79ad168b56f1b60f29de9b9221ebaa61df7c1cb3c9a0151f989fc649a789`. Public physical ACTIVE qualification matches.

Checkpoint SHA256 `5b12bb716ada989c70086f15f4be9d21c998046fc8db56adf998a8613fe60d99`; marker `aedd3fca7aab5fc24fcde70d1cd75d2bdbdc3fbb57504414730fa9d0337b1243`; empty WAL `e3b0c44298fc1c149afbf4c8996fb92427ae41e4649b934ca495991b7852b855`; any SHM also compared. All552 physical rows including duplicates have identical sorted identity/stored-hash/actual-payload-SHA256 stream digest `924b80918bce15c698cf3f1e63667357328a01d5e4a887e090f203cabc001aed` before/after P07/P14/M15.

Successful runner finalizers close owned children and remove temporary users/databases; no owned acceptance process remains after pause. The Docker Linux engine is currently unavailable and the retained container's present state cannot be queried. No restart is needed to recertify already-completed read-only evidence. Existing host PG and source services were not stopped or altered by cleanup.

## Known issues without acceptance overclaim

All mandatory B-AC gates pass at the tested scope. Stage C UI and production/Phase5 remain outside this acceptance. General capacity, representative performance/coexistence/operations and Linux/macOS execution are not certified.

Real loopback checks found and fixed clickhouse-connect1.6.0 fractional timeout coercion and causal wrapper mappings. The public owned HTTP pool enforces0.5s connect/2s read and cleanup; installed driver special stale-connection logic may still make a bounded second attempt. Error identifiers158/159/209 were checked against the [official registry](https://github.com/ClickHouse/ClickHouse/blob/master/src/Common/ErrorCodes.cpp).

A legacy README password literal matched the supplied private password and appeared in an earlier inspection. It was removed from the current worktree documentation and current checked files/logs contain no literal copy. The user should rotate it locally before sharing; no assistant password change or history rewrite was performed.
