# Spring-only Gold serving execution record

Status: **SPRING-ONLY GOLD SERVING MIGRATION — PASS (isolated functional acceptance)**

Branch: `codex/phase-1-v1-raw`; HEAD: `4f9db82e63f268755e31d6c65f7cb621df4cb8b6`. No commit, push, production migration or production deployment.

## Architecture and scope

The Gold v1 routes run `GoldServingController → GoldServingService → GoldDirectBackend → GoldAuthorityReader + GoldPhysicalGoldReader`. Spring has no Gold HTTP proxy, no internal transport bearer dependency, and no runtime dependency on port 18095. Existing ADMIN session authentication, response envelopes, request IDs, ETag/304, no-store, retry headers and public contracts remain in place.

The React-facing `/api/analytics/...` mart routes were preserved. React still uses that family; this migration does not connect it to the new immutable published Gold. Python continues Gold computation, sealing, writer/CAS, recovery, simulation and DE. No numerical Gold KPI computation moved to Java.

## S0–S4 evidence

| Phase | Result and implemented scope | Evidence / counts |
|---|---|---|
| S0 | PASS. Read the local P1–P4 schema-v3/identity/Reader/manifest/physical contracts and found its ignored completed acceptance evidence. Identified both original schema-2 v1 and schema-3 SQL-v2 authorities plus their physical databases. | `.pytest_cache/gold-sql-acceptance/final-scope-audit.json`, source/replay oracle/reconciliation and implementation report. Existing Gold runtime source hashes still match the P1–P4 audit after this task. |
| S1 | PASS. Direct read-only SQLite JDBC snapshots, native Windows file identity and sidecar checks, schema v2/v3, v1/v2 identity verification, exact physical rows, canonical JCS/SHA-256, manifests/population, gaps and publication fences. | Ten reader tests; one authority-fault test covers 12 Python-generated states across both durations. Actual original v1 and SQL-v2 canonical-source physical runs each verify 276 selected rows. |
| S2 | PASS. Java selectors, source-attested catalog/detail, publication, overview/detail projections, HMAC tokens, two-session/60-second/8-MiB cache, pagination, stale selection, admission/timeouts, memory and byte limits. | Python-to-Java canonical token/identity fixtures; overview and five intersection details at 60s/300s; 12 quality/empty/null/inactive/unqualified/gap variants; selector/session faults; direct backend test includes timeout capacity retention. |
| S3 | PASS. Existing Spring v1 controller directly invokes Java. Proxy client/config and transport token removed; ADMIN and headers/envelopes retained. | Focused Java regression: 58 discovered, **52 passed**, 0 failures/errors, 6 conditional physical tests skipped there and executed separately below. Includes legacy Analytics, security/CORS, Realtime and Control tests. |
| S4 | PASS. Real isolated Spring + SQLite + ClickHouse acceptance, corruption and permission denial, concurrent Python writer, credential recovery, generation invalidation, port trap, contract schemas, and safe retirement of old launch defaults. | Final physical runner: **5 passed**, 0 skipped/failures/errors; **9 public response schemas validated**; Python writer made 306 commits during Java acceptance. Retained SQL-v2 and legacy physical runners: **1 passed each**, unchanged authority and physical inventories. |

Counts from overlapping invocations are deliberately not summed. Physical runners are opt-in and run separately against explicit isolated targets; their skips in the general suite are not claimed as physical passes.

Physical artifacts (local, ignored build outputs):

- `server/target/java-gold-physical-verified/result.json`, `java-physical-tests.xml`, `java-physical.log`: owned fresh synthetic v1/v2 published fixtures, actual databases, real Spring ADMIN login and routes, read-only grants, missing/identical/conflicting/extra/hash/over-cap faults, Python writer, generation stale-session rejection, grants lost/recovered. Port 18095 was reserved by a non-HTTP socket and received zero connections.
- `server/target/java-gold-retained-final/result.json`, `java-retained-tests.xml`: schema-3 SQL-v2 canonical-source output. All 276 selected Gold rows, both overview projections and all five intersection details at both durations match Python. Full 429-row physical inventory unchanged.
- `server/target/java-gold-legacy-final/result.json`, `java-retained-tests.xml`: original schema-2 identity-v1 source output. All 276 selected Gold rows and both-duration serving projections match Python. Full 552-row physical inventory unchanged.
- `server/target/surefire-reports/`: focused Java tests. The deleted historical `GoldServingClientTest` report from earlier runs is stale and excluded from final counts.
- `server/target/python-gold-sync-final.xml`: **79 passed, 2 deselected** (Python Reader/selection/batch plus token/selector checks).
- `server/target/python-serving-synchronous.xml`: **55 passed, 8 opt-in physical skips, 72 deselected** (synchronous Python reference suite).
- `server/target/python-schema-regression.xml`: **8 passed**.

Two historical Python async worker cancellation/timeout tests stalled on this Python 3.14 environment and their broad invocations were interrupted. They are not counted as passes; no Python worker/runtime code was changed. The replacement Java admission/timeout behavior has its own passing test. The Java public and physical serving checks do not use the Python HTTP reference.

## Exact physical/identity behavior

SQLite is authoritative through `business_scope.result_id`, PUBLISHED publication, COMPUTED obligation, matching window generation, COMPLETE Core work/work_id/input_hash and live namespace. Java closes SQLite before ClickHouse and reopens a short snapshot for fencing. FOLLOW_LATEST rechecks its anchor inside the SQLite snapshot. A stable corrupt physical result fails closed; only a changed fence gets the bounded retry.

Both obligation identity versions use result codec 1 and the existing `stage-a-result-v1` identity. V1 bytes are preserved. V2 binds `clickhouse_gold_v1` and its sealed input; the Pressure-enabled accepted path remains `python_decimal_v1` upstream. Java does not enable `sql_decimal_v1`.

Java reads only `gold_v1_direction_window`, `gold_v1_intersection_window`, and `gold_v1_network_window`. It never queries `gold_verified_*` inputs as serving data. Identical duplicates are tolerated only within Python's row/byte inspection caps; conflicting/extra/missing/noncanonical/hash-divergent rows fail. A dedicated credential is checked for explicit table-level SELECT grants; physical tests prove it cannot insert/alter/drop or read input/unrelated tables.

## Cleanup and preserved references

Deleted `GoldServingClient.java` and its HTTP-proxy test. Replaced `GoldServingConfig` with direct Java wiring; removed port/base-URL/internal-token defaults from `server/.env.stage-b.example`. The historical Python launcher refuses ordinary startup, and the old retained runner defaults to Java acceptance. Historical Python reference/capacity execution requires explicit opt-in.

The Python serving library and its test helpers remain because existing tests and golden exporters import its registry/selectors/serialization. Their FastAPI transport token is reference-only; it is absent from Spring runtime. The shared FastAPI dependency remains for Simulation Control/webhook and the explicitly retained reference suite. No broad package deletion was performed.

New configuration: `GOLD_SERVING_AUTHORITY_REGISTRY` and `GOLD_SERVING_CURSOR_SIGNING_SECRET`, plus separate CH credentials referenced by each registry entry. The signing secret must have at least 32 UTF-8 bytes and differ from authentication and CH secrets. See `server/GOLD_SERVING.md`.

Retained source acceptance used a temporary container on port 18126 with the stopped acceptance volume, avoiding the running development ClickHouse on 8123. Only the test connection used the port alias; the authority was not copied or rewritten. Temporary users and disposable databases were removed. The helper container is stopped after acceptance; the original acceptance container remains stopped.

## Remaining limitations

There is no unresolved Java implementation or physical acceptance blocker in the tested isolated scope. Production rollout, a future containerized Spring filesystem layout, and connecting the legacy React mart API to the new published Gold are separate work. The current adapter intentionally accepts only the approved isolated authority/database contracts.

Pre-existing uncommitted P1–P4 work was preserved. The historical retained runner received only the scoped direct-Java default/reference-opt-in changes on top of that existing work. No Gold runtime, publication writer/CAS, React, Realtime, Control, or shared event contract was modified.
