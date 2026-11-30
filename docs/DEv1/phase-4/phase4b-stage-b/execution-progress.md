# Stage B execution progress

Final pre-push audit2026-11-30, Asia/Bangkok; physical verification2026-11-29. Branch `codex/phase-1-v1-raw`, implementation baseline `3633cf861de94c41de1133b19ffba9d3b75b6792`. The acceptance worktree was audited before staging; this report describes the accepted implementation state. Stage C source and Realtime/Control/producer/shared-event/calibration code are unchanged.

**B-01 through B-06 PASS. B-AC-01–25 PASS at the recorded isolated configuration.** [Acceptance](functional-acceptance-result.md), [evidence](evidence-index.md), [exact inventory](change-inventory.md) and [portable setup](portable-setup.md) define the completed scope and limits.

## B-01 — PASS

- Implemented: separate public/internal OpenAPI3.1 contracts, frozen DTO/schema compilation, Pressure active/inactive nullability, readiness/errors/query truth table and reusable retained expectations.
- Files: new `contracts/gold-serving-*.openapi.yaml`, schema generator, selector/contracts tests and expectation fixture. Legacy Analytics OpenAPI untouched.
- Tests/evidence: schema references/constraints plus real internal and public HTTP response validation. Covered by reused199-pass Python scope and public physical P07.
- Remaining scoped work: none. General frontend implementation remains Stage C.

## B-02 — PASS

- Implemented: Gold-owned independent selected/range/exact predecessor, up to120 analysis windows plus deduplicated selected/predecessor, whole-selection fence/revalidation, context/method/definition compatibility, null deltas and Gold projections/topology detail.
- Implemented: metadata-only headers, stable publication token versus cursor-inclusive audit/ETag, bounded gap memo after fresh authority check, safe serial ≤12-ID work groups, unchanged primitive read behavior, collective47th-row sentinel and exact physical identity/manifest/row/byte/deadline guards.
- Files: `business_reader.py`, `business_clickhouse.py`, new `business_selection.py` and scoped tests.
- Tests/evidence: exact predecessor/pp/zero baseline, unknown/mixed/network context, race/revision/pointer clearing/no-fallback, real physical missing/unexpected/divergent/identical/overflow cases; actual30/120-window pages and stale full-selector rejection. Public all-retained oracle P07 and public Historical/duration navigation P14 PASS.
- Remaining scoped work: none. Multi-ID SQL optimization and capacity promises deferred.

## B-03 — PASS

- Implemented: persistent loopback single-worker FastAPI, bearer auth before dependency access, no public docs/CORS, private bounded registry/runtime/target/profile validation, read-only connections, two data/two metadata workers, exclusive reusable clients, deadlines, safe structured errors, request IDs/health/readiness.
- Implemented: independent publication/ETag/session identities, signed scoped TTL/LRU cursors, whole-selector cache checks, deduplicated cold requests, cancellation/timeout holds capacity until actual I/O exits, bounded resource cleanup.
- Files: `de/gold_serving/`, new HTTP/registry/token/admission tests and additive requirements.
- Actual driver issues found/fixed:1.6.0 coerces fractional constructor timeout to zero; owned public HTTP pool applies0.5s connect/2s receive. Causal transport/server timeout/budget errors map504/422 safely; refusal stays503; all failure paths release owned clients/pools.
- Tests/evidence: both-duration quality/profile/method cases, source qualification, known/missing authority, actual SQLite locks, metadata conditional304 safety, actual read-only grant/schema/write denial, physical cache outage/recovery and adapter restart. Public timeout/admission/cancellation and internal-auth isolation P14 PASS.
- Remaining scoped work: none. No scheduler/Redis/source consumer introduced.

## B-04 — PASS

- Implemented: additive `/api/analytics/v1` facade with dedicated bounded loopback WebClient, internal bearer only, existing ADMIN session, safe errors/304/envelope budget, independent readiness/feature flag disabled by default and bounded Micrometer route timing.
- Files: new `server/.../analytics/serving/` production/tests. No existing Spring security/resources/POM/Realtime/Control source changed. Server README/example additions are solely the explicitly requested portability documentation.
- Reused tests:21/21 scoped Maven PASS,0 failures/errors/skips; includes Realtime4/4 and existing legacy Analytics/security behavior. Production Java sources unchanged since those tests.
- Physical evidence: PostgreSQL18.3 read-only/existing-ADMIN preflight, full real public catalog/Overview/detail/readiness P07, public error/navigation/restart/token-isolation P14 PASS.
- Remaining scoped work: none.

## B-05 — PASS

- Delivered: retained-registry/metadata/projection helpers, independent public source-oracle verifier, optional finite owned-process acceptance runner, explicit disposable public failure and memory verifiers, read-only JDBC preflight. Secrets remain external/in memory and never become runtime source defaults.
- Physical retained PASS: PostgreSQL ADMIN → Spring8081 → Python18095 → GoldReader → original SQLite/CH24.3.18.7; latest60/300 exact four cards/coverage/status, all10+2 retained windows/ranks/directions,50/10 heatmap cells,200/40 intersection+50/10 network trend points, persistence and3000 original source-event hashes/memberships per duration.
- Failure/isolation PASS: actual SQLite lock phases/replacement/loss; real disposable CH manifest/duplicate/sentinel cases; revision2/later publication/no-fallback; real two-run Registry30/50 km/h and cross-run tokens; actual public400/404/409/410/422/429/503/504, dense detail budget, slow endpoint, canceled-client slot retention, cached physical outage/recovery0 row rereads, wrong adapter bearer502 while ADMIN session stays200, real restart410/fresh200.
- Finite cost/memory PASS: retained cold/warm/concurrent reads plus five fresh-process selected/5m/15m/30m/120-window cases. Latency, data queries/raw rows/payload bytes, composite SQLite phase time, Python/Spring lifetime peak working set and CH kernel VmHWM indexed in M15. Preserve distinction from cgroup charge;768MiB cgroup ceiling and OOM0 recorded, no exact cgroup peak when unavailable.
- Evidence counts reused:199 Python PASS/0 FAIL/1 pre-existing opt-in skip;21 Spring PASS/0 FAIL/ERROR/SKIP. Only affected path/population helper cases rerun:62 PASS and2 physical PASS, overlapping the199; no unnecessary broad rerun.
- Preservation: original authority/marker/WAL/SHM unchanged; all552 original physical rows including duplicates retain digest924b80918bce15c698cf3f1e63667357328a01d5e4a887e090f203cabc001aed. Existing PG connections read-only, schema validate, existing ADMIN row prechecked, no business data/reset/recreation. Only new fixture users/databases receive injected changes and are removed.
- Historical blockers resolved: sandbox reachability did not represent host state; operator-provided private credential enabled read-only PG18.3. Acceptance launcher port explicitly8081; Java via JAVA_HOME/PATH. No source pipeline started or resource floor reduced.
- Cleanup boundary: successful verifiers close owned processes/remove fixture resources. No owned acceptance processes remain after pause. Docker Linux engine is now unavailable, so retained container's present state cannot be queried; no completed workload is restarted. Existing host PG is not stopped.
- Remaining scoped work: none. General17-direction near-cap capacity, representative ingestion/coexistence/operations and production SLA remain deferred.

## B-06 — PASS

- Delivered: all25 expected/observed PASS dispositions with concrete artifact references, final evidence index, exact source/purpose/package/test inventory and hashes, current API/startup/Postman/historical/poll/page/quality/error handover.
- Additional owner-requested portability: credential-free `server/.env.stage-b.example`, discoverable server README link, fresh own-development PostgreSQL initialization and standard external datasource guide. No hard dependency on the owner's private JSON/JDK/home/checkpoint; optional acceptance helpers resolve native paths/Java/current Docker context.
- Audited secrets: a legacy README password matching the private password appeared in an earlier inspection and was removed from the worktree; user should rotate locally before sharing. Current new/modified files and checked run logs pass literal secret audit. Assistant made no password change or history rewrite.
- Result: **STAGE B FUNCTIONAL ACCEPTANCE PASS — READY FOR STAGE C**. Stage C receives a verified isolated backend API/contract/evidence. No frontend completion, production deployment, Phase5 or broader operational acceptance is implied.
