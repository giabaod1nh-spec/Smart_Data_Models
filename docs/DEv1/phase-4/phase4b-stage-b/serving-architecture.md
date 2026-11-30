# Serving architecture and local operations

The owner authorized this scoped architecture; its components passed isolated physical acceptance. [Execution progress](execution-progress.md) and [functional result](functional-acceptance-result.md) record tested behavior and the measured deployment scope. Existing constraints and historical evidence are classified in [source audit](source-audit.md); authorization is recorded in [ADR](architecture-decision.md). Budgets remain safeguards to measure rather than performance promises.

## Component boundary

```mermaid
flowchart TB
    UI[React historical Analytics]
    Spring[Spring Analytics v1 API / ADMIN session]
    PG[(Existing PostgreSQL accounts / JPA)]
    HTTP[Loopback HTTP JSON / internal bearer]
    Adapter[One FastAPI process / bounded admission]
    Registry[Operator registry / routing and source attestation]
    Reader[GoldReader / composite selection and derivations]
    SQLite[(Authoritative SQLite / read only)]
    CH[(Immutable three-grain ClickHouse rows / read only)]
    UI --> Spring
    Spring --> PG
    Spring --> HTTP --> Adapter
    Registry --> Adapter
    Adapter --> Reader
    Reader --> SQLite
    Reader --> CH
```

Only GoldReader and its Gold query helpers interpret effective pointers, epochs, manifests and metric context. Adapter owns HTTP validation, configuration, auth, exclusive client slots and byte-bounded response-session storage. Spring owns public auth, public contract transport, endpoint metrics and exception translation. React owns selection interactions and formatting; it computes no alternative metric.

## Request and fence sequence

```mermaid
sequenceDiagram
    participant C as React
    participant S as Spring
    participant A as FastAPI
    participant G as GoldReader
    participant Q as SQLite authority
    participant H as ClickHouse
    C->>S: GET overview / ADMIN cookie
    S->>A: GET internal overview / bearer + request ID
    A->>A: Validate selector, resolve registry, acquire bounded slot
    A->>G: query_overview(selector, deadline)
    G->>Q: BEGIN read snapshot, validate identity, pin full union
    Q-->>G: Headers, epochs, exact expected manifests, timeline metadata
    G->>Q: Close read snapshot
    loop groups of at most 12 result IDs
        G->>H: Serial existing read(id, limit=47) calls; exact grains and collective sentinel
        H-->>G: Physical rows
        G->>G: Verify every manifest and result, derive compatible data
    end
    G->>Q: New short snapshot, revalidate complete selector and fence
    Q-->>G: Same fence or changed/unavailable
    G->>Q: Close snapshot
    G-->>A: Verified composite or typed failure
    A->>A: Store bounded session, issue signed selection token/cursor
    A-->>S: Typed JSON + fence + lineage
    S-->>C: ApiResponse success / typed v1 error
```

The linearization point is the last successful authority validation, not HTTP delivery. A later publication can occur immediately after that point; metadata polling detects it. Do not claim a permanently immutable current-effective view from a completed query. Each authority phase retains a raw audit fence (file/runtime/registry identity, both metadata cursors, schedule/lifecycle and pointer/epoch/work/hold headers) and separately computes the canonical effective selection fingerprint. Raw cursor movement forces bounded re-derivation of affected gap/lifecycle states; it is not by itself a data invalidation when the effective fingerprint and physical identities remain unchanged. Stable `publicationToken` is an HMAC of selector scope plus that fingerprint. `/publication` ETag is separately derived from all stable returned metadata fields, including progress cursors and latest summary; it excludes only transport `requestId` and `verifiedAt`. Thus ETag may change while a Historical selection token stays stable.

An unconditioned first request may retry the **whole** pin/read/revalidate attempt once, within the overall deadline. A request conditioned on a publication token, or a cursor/cache hit, must never switch to a changed effective selection silently: return 409 on effective fingerprint change. Cursor-only progress with unchanged derived selection states does not invalidate the page. SQLite closes before ClickHouse calls; no long transaction protects pagination. Cursor pages revalidate the entire original selector, not only the visible slice. Any row-integrity failure aborts the composite; no partially verified session is cached.

## Checkpoint registry and file identity

Use a new private operator config (`GOLD_SERVING_REGISTRY_FILE`) with schema version and max 32 entries, max 256 KiB total. Proposed entry fields:

| Field | Validation and purpose |
|---|---|
| `entryId` | Unique opaque admin identifier; not a public filesystem locator |
| `checkpoint` | Absolute local path; verify allocated name/parent, marker, device/inode, single links, regular files and companions with existing isolation checks |
| `expectedRunKey`, `expectedRunIdentity` | Lowercase SHA-256 + run ID/generation/topology/manifest; match actual canonical identity and runtime binding |
| `namespace` | Exactly `live`; replay namespace/checkpoint rejected |
| `clickhouseTarget` | Operator-defined loopback host, HTTP port, dedicated database, secure flag and RO credential environment names; validate existing database-name constraint |
| `expectedPublishTarget` | Match canonical destination digest `[host, port, database, secure]` from runtime binding; do not treat host aliases as equivalent automatically |
| `expectedPressureDefinitionDigest` | Match approved definition and runtime binding; absence is not a match |
| `sourceApplicability` | Hash-verified archived run manifest and approved fixed-E2 profile attestation; profile digest, qualification reference and evidence hashes |

Startup validates config structure and duplicate identities. Never scan `.pytest_cache` recursively for databases, allocate a new checkpoint, copy/rename an existing checkpoint or rewrite its identity marker. Resolve `gold-checkpoint.txt` during explicit operator setup and register that actual allocated path. File copy identity is different; recovery after moving a checkpoint requires a separately authorized allocation/rebinding workflow, outside serving.

Only routing config is global. Each authority retains its own run/publication truth. Resolve a requested run using configured entries and verified run identity; if duplicate run key authorities are configured, fail startup `CONFIGURATION_INVALID`, rather than pick one or union results. Catalog merges independently validated per-checkpoint metadata sorted by runKey, with registry-version-bound cursors; it is not an atomic multi-checkpoint publication snapshot. Max catalog page 25. One missing configured authority makes the catalog unavailable with a typed error; never present an apparently complete catalog with a missing entry. Unaffected known runs may still be queried through their own ready entry.

Source-profile attestation is needed because existing physical rows expose methods and definition digest but not the full approved detector profile as a first-class serving field. Hash the archived manifest using the existing manifest-identity convention, match its profile to the approved profile digest, and bind that attestation to the run/registry version. This is metadata verification, not metric recomputation or source receipt rescanning. If unavailable, report `sourceProfile.status=UNKNOWN`; withhold Pressure score/severity/high count/rank/persistence with `SOURCE_PROFILE_UNQUALIFIED`, while qualified speed/stops/queue remain visible. Never modify stored Gold values to manufacture compatibility. B-05 must establish the retained run's attestation before four-card acceptance.

## Process lifecycle and connections

FastAPI lifecycle owns the registry, two bounded data-task slots, two exclusive reusable ClickHouse client slots, a separate two-slot metadata admission limit, and response-session cache. GoldReader objects retain only validated path/namespace/physical adapter; SQLite connections are created and closed in the worker that uses them. Never share SQLite connection objects across worker threads.

Use `mode=ro`, `PRAGMA query_only=ON`, normal WAL-aware access and ≤1s busy wait under request deadline. Do not use `immutable=1` against a mutable authority, call `IsolatedBusinessStore.open()`, migrate schema, checkpoint WAL, change journal mode, acquire a lease or call publisher initialization. RO access to active WAL can still depend on readable companions and SQLite's shared-memory handling; verify actual Windows permissions with the writer/retained layout. Do not promise a copied DB without WAL/marker is safe.

Each active full data request has exclusive use of one CH client; never concurrently share that client's session. Reuse its underlying HTTP connections across requests. Client creation is lazy and deadline-bounded so CH outage does not stop adapter process startup. Discard a broken client; a later request can reconnect. Client credentials must have SELECT only on configured Gold tables and minimal schema/ping access, no INSERT/ALTER/CREATE/DROP. Do not invoke `initialize()` or migrations. Python may reuse verification helpers but the serving facade exposes no write methods.

Handle synchronous SQLite/CH operations in a bounded worker executor, outside the async event loop. Cancelled/timed-out HTTP requests retain their admission/client slot until actual blocking I/O exits; cancellation must not create unlimited abandoned worker threads. Check deadline between every batch and before final revalidation. Thread/network deadlines and row/byte caps bound work even if client disconnects.

Startup outcomes: invalid/blank secret, unsafe/duplicate registry or incompatible config → fail startup; unavailable configured file/CH → process alive, entry not ready, typed dependency errors. Recheck file isolation on **every authority phase**, not only startup; replaced path fails closed even with warm cache. On shutdown stop admission, drain bounded in-flight work for at most 10s, close clients, clear ephemeral sessions; never alter persistent stores.

## Security and transport

Listen only on `127.0.0.1:18095`. No public FastAPI CORS. Disable public interactive documentation in acceptance. Authenticate every internal route including health with `Authorization: Bearer <GOLD_SERVING_INTERNAL_TOKEN>`; constant-time comparison, missing/bad token 401 `INTERNAL_UNAUTHORIZED`. Correct token with forbidden route/scope 403 `INTERNAL_FORBIDDEN`. No browser cookies, public Authorization headers or Control token are forwarded to Python.

Spring new config reads `APP_GOLD_SERVING_BASE_URL` (default loopback endpoint), `GOLD_SERVING_INTERNAL_TOKEN` and deadline/cap properties. Validate loopback default; remote host/bind requires new approved TLS/network design. Cursor signing uses a separate `GOLD_SERVING_CURSOR_KEY`; no committed secret/default credential. Do not reuse source/database/control/admin passwords. RO database passwords are environment references in private operator config. Logs omit auth headers, secrets, absolute checkpoint paths, SQL bodies and full payloads.

Use validated `X-Request-Id` (UUID or safe ≤64 ASCII token) and propagate through Spring, adapter, Gold diagnostics and CH query ID where supported. Generate if invalid/missing. Return request ID on errors/success. New v1 error advice handles only new controllers/client exceptions; existing `GlobalExceptionHandler`, Security entry point, Control forwarding and Realtime routes stay unchanged. Map internal auth failure to public 502 `GOLD_UPSTREAM_AUTH_FAILED` so a server misconfiguration does not log the dashboard user out.

## Local retained-data deployment

Minimum processes: existing PostgreSQL account/JPA service, Spring, one Python adapter, one retained ClickHouse service. SQLite is an existing file, not a new service. Stage C adds frontend/browser; no new Kafka, source worker, Gold processor, Orion, Projector, context-provider or Control process is required for these reads. Existing `local` URL settings are still supplied for bean construction. Keep existing Control command-domain/observation flags false; no code changes to those schedulers.

For B-05, first inventory ports, services, available RAM and retained authority identity. Apply existing Stage A 2.5 GB startup reserve and 1 GiB runtime floor. Start only the retained ClickHouse container `stage-a-physical-e2-8d902990` when resources permit; wait for `http://127.0.0.1:18125/ping`. Its database `stage_a_probe_8d90299081254468` and evidence `.pytest_cache/stage-a-e2e-e2-8d902990-isolated/` are **verified local examples**, not generic defaults. Provision a RO user only through separately authorized fixture/operator setup; serving itself never creates users or objects.

Then start Python with its private registry/secrets, verify authenticated `/internal/gold/v1/ready`, start existing Spring with PostgreSQL, `local` plus the new independent serving flag/profile, keep `app.analytics.enabled=false` if legacy marts are absent, and log in through the existing ADMIN mechanism. Query new historical endpoints with SUMO/Kafka/pipeline/Gold writer/Projector/Orion/Control confirmed stopped. Spring must not use `/api/system/health` as an aggregate readiness prerequisite. Stop only services started/owned for this verification afterwards; retain stores and data.

Execution resolved its historical Docker/PG blockers using available resources and the operator's private external configuration. The real PostgreSQL18.3 ADMIN → Spring8081 → Python18095 → retained CH24.3.18.7/SQLite chain passes; additional disposable physical/public cases prove failure/pagination/range behavior and fresh-process memory costs. Existing PG is driver/Hikari read-only with schema validate and existing ADMIN precheck; no original data/schema/password repair or source regeneration. After the explicit pause Docker is unavailable again; completed physical evidence remains indexed, and no workload is restarted just to repeat it. See [evidence](evidence-index.md) and [portable setup](portable-setup.md).

## Readiness, failures and recovery

`/health` is authenticated process liveness: config valid and event loop alive; no network store scan. `/ready` probes bounded RO authority/schema/runtime binding for all configured entries and CH ping/table schema/privileges; records per-entry dependency state. It does not load all Gold rows or prove metric coverage. New public `/readiness` forwards a sanitized readiness report; legacy health/ledger readiness is separate. Global ready 503 if any entry is unready; entry queries can succeed for their own healthy target. Readiness success uses a two-second soft memoization maximum, not stale data authorization; data cache hits still require fresh authority checks and a bounded CH health probe if no physical read occurs.

Dependency recovery is request-driven: release failed clients and retry a new connection on later request/readiness after short backoff. Never run continuous catalog/row scans. Missing/locked SQLite → 503 authority code; CH unavailable → 503; exhausted request deadline → 504 `QUERY_TIMEOUT`; declared row/byte work budget exceeded → 422 `QUERY_BUDGET_EXCEEDED`; unchanged authority plus incomplete/divergent physical row → 502 integrity code; changed selection → 409; expired session → 410; invalid request → 400/422; missing identity → 404. [API contract](api-contract.md) defines exact mappings and successful domain states. No failure is mapped to zero, prior result fallback or unqualified `OK`.
