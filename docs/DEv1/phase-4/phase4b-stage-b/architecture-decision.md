# ADR B-01 — Persistent local Gold serving adapter

Status: **IMPLEMENTED_AND_FUNCTIONALLY_ACCEPTED_FOR_ISOLATED_STAGE_B** at the owner's authorized baseline `3633cf861de94c41de1133b19ffba9d3b75b6792`. All25 scoped acceptance gates pass with actual public physical evidence. See [execution result](functional-acceptance-result.md). Historical recommendation/approval wording below records the frozen decision, not a renewed approval request or production authorization.

## Frozen constraints

`VERIFIED_IN_SOURCE` and established Stage A contracts: SQLite alone decides effective publication; immutable ClickHouse bytes must match the pinned manifest; GoldReader owns pin/read/revalidate; no SQLite transaction spans ClickHouse I/O; staged/superseded/replay results cannot leak into the live selection; authority failures fail closed. Serving uses published Gold, never recomputes metrics from source layers. Public authentication remains Spring ADMIN sessions. React never accesses stores or the internal adapter.

The approved isolated Pressure definition and strict source/coverage rules are frozen; this ADR does not change formulas, calibration, schemas or source qualification. Backend transport, additive public API, local process lifetime and resource budgets are new Stage B decisions.

## Alternatives

| Criterion | A: Spring direct ClickHouse | B: Java reimplementation | C: Python CLI per request | D: persistent FastAPI + GoldReader |
|---|---|---|---|---|
| Effective-publication correctness | Insufficient alone: ClickHouse has no SQLite effective pointer | Possible only by reproducing full authority/fence/isolation/manifest protocol | Existing Python semantics reusable, but CLI composition is not composite serving | Reuses owning Gold protocol, adds bounded composite query in Gold |
| Business/publication duplication | SQL/table rename would redefine semantics and ignore fences | High: SQLite schema, canonical JSON/hash, coverage, replay, compatibility and derivations twice | Low in reducer; high orchestration/serialization glue | Low; adapter validates/translates, Gold owns derivations |
| Latency/I/O | Few calls possible but incorrect selection | Potential efficient batched Java reads after substantial work | Python startup/imports, fresh connections and process management each request | One local JSON hop; persistent connections and bounded physical batches |
| Windows/limited RAM | Existing JVM only, but correctness unresolved | JVM only, driver and cross-language maintenance | Process spikes with concurrent requests; cancellation/quoting/stdout handling | One additional Python process/worker; bounded two clients/tasks/cache |
| Connections/lifetime | Existing JDBC uses legacy tables | New SQLite and CH ownership in JVM | Repeated creation/destruction; request kill can leave subprocess work | Explicit startup/config, request-scoped SQLite, reusable exclusive CH clients |
| Security | New CH privileges in Spring; needs safe authority access too | Spring owns filesystem/CH permissions and two authority implementations | Command/path injection and credential/env inheritance must be controlled | Loopback binding, independent internal bearer, operator registry, RO stores |
| Errors/restart | Physical rows cannot distinguish reprocessing reliably | Must reproduce typed distinctions and recovery | CLI exit code/stdout insufficient; process crashes hard to distinguish | Stable JSON error codes, bounded retries, no writer recovery, readiness on demand |
| Testability | SQL mocks cannot prove fence semantics | Large cross-language parity and race matrix | Per-process tests slower and awkward for multi-page sessions | Existing Python fixtures + HTTP tests + Spring WireMock + retained physical API |
| Deployment/compatibility | Table names look reusable but payload/definitions differ | Highest implementation/migration risk | Simple first script, complex persistent usage | Small independent service, additive Spring feature flag, old routes unchanged |
| Future Phase 5 | Would need authority redesign | Two implementations to keep synchronized | Poor process/control boundary for concurrent runtime | Can later containerize the same port; new remote/replica model still needs approval |

Recommendation: **D**. A cannot satisfy the invariants without becoming B. B duplicates the highest-risk semantics already tested in Python. C is useful for diagnostics, not a stable request-driven serving API. D introduces one modest process and HTTP boundary while keeping the publication decision in the existing owner.

This recommendation follows actual dependencies: Python already declares FastAPI/Uvicorn/httpx/clickhouse-connect; Spring already supports timed WebClient, ADMIN cookies and metrics. No Redis, gRPC, queue, gateway or additional persistent store is justified.

## Concrete decisions

1. Add `/api/analytics/v1` alongside the current unversioned legacy endpoints. Existing OpenAPI `info.version: v1` describes the old Business Service document, not the new metric contract. New HTTP namespace version 1 and response `contractVersion: gold-serving-v1` identify this serving schema; metric/Pressure identities remain independent. New OpenAPI will be a separate file when implementation is authorized; do not overwrite `contracts/analytics-api-v1.openapi.yaml`.
2. One FastAPI process on `127.0.0.1:18095`, one worker, no reload in acceptance. Check port availability; collision fails startup, never chooses a public interface or random port silently. Spring remains on its configured public port. Port 18095 is a proposed local allocation, not a claim it is free now.
3. An operator-owned, bounded registry maps public run identities to validated checkpoint and physical target. No request-supplied paths/database/namespace/SQL. Normal namespace is only `live`; replay checkpoints are refused for this registry. Duplicate run key entries fail configuration rather than merge authorities. Registry is routing configuration, not a second revision ledger.
4. Gold adds an authority-only publication snapshot and a composite selection plan. Keep 12-window primitive/batch limit and add a separate cap of 120 analysis windows + selected/predecessor union. Same final fence covers all data, independent selected window and range. Cursor pages come from the same verified bounded session and revalidate every hit.
5. New readiness is independent of `gold_processing_ledger` and legacy marts. Adapter can start degraded with a missing store; invalid credentials/unsafe registry fail configuration. Dependency rechecks happen on requests/readiness, not a background full scan.
6. Minimal runtime includes existing PostgreSQL for Spring auth/JPA, Spring, Python, retained ClickHouse + authoritative SQLite files. Frontend is needed only for Stage C UI. SUMO/Kafka/pipeline/Projector/Orion/Control can remain stopped. No H2 substitution in physical functional acceptance.

## Consequences and risk controls

An extra service requires process startup, internal credentials and request correlation. Bind loopback, require a nonblank independent internal secret even locally, validate caller before catalog/health data, use RO ClickHouse account and SQLite connections, and expose no adapter CORS/public route. Remote deployment would require a reviewed TLS/network boundary, not merely changing bind host.

Reader extensions are correctness work, not a port of business formulas into HTTP. Existing `overview`/trend helpers need explicit selected/predecessor and identity propagation. Add bounded batch reads because current three-query-per-result design leads to 90 physical queries for a complete 30-minute 60s range before retry. Maintain per-result exact-manifest checks; batching must fail the whole selection on any incomplete result. Keep the old per-result primitive as a diagnostic fallback under the same deadline.

Ephemeral selection cache loses cursors on restart/eviction and responds 410; clients restart selection. It is not durable publication state. Every cache hit requires live authority validation, so SQLite outage still fails closed. No long-lived SQLite transaction or source checkpoint copy is introduced.

Initial deadlines/admission/memory caps are safeguards to measure in B-05. They provide no p95 or production-throughput promise. Limited RAM favors stopping unrelated services and measuring Python/JVM/ClickHouse/PostgreSQL RSS together; existing Stage A 2.5 GB startup reserve and 1 GiB runtime floor are preserved during physical verification.

## Approval and deferred decisions

`OWNER_APPROVAL_REQUIRED`: approve D's local transport/security boundary and execute the six scoped implementation packages; approve non-replicated retained ClickHouse as initial exact-read deployment scope. This documentation task does not grant application-code authorization.

`DEFERRED`: larger than 120-window Full Run sessions, multi-host/replica consistency, shared production activation, global dynamic registration/discovery, extended metrics, Adaptive acceptance and Phase 5 operational/capacity qualification. Do not introduce placeholder implementations that pretend those gates passed. Routine timeout/cap values can be revised from bounded measurements with documented rationale, without reopening architecture selection.
