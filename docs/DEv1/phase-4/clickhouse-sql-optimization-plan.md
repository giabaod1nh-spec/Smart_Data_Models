# ClickHouse-Centric Gold KPI Computation Plan

**Status:** Final implementation plan
**Scope:** Phase 4B Stage B Gold computation
**Architecture:** Approved. This plan closes implementation details and does not reopen architecture selection.

## 1. Decision and boundaries

Python performs canonical source verification, measurement interpretation, window qualification, sealing, orchestration, retry coordination and result validation. SQLite remains authoritative for finality, identity, current generation, revisions, publication eligibility and the one effective result pointer per Business scope. ClickHouse stores immutable reusable verified analytical facts and computes numerical Gold KPIs. The existing publisher persists and physically verifies immutable Gold rows; Gold Reader serves them through existing FastAPI and Spring interfaces.

Route by durable obligation version: identity version 1 remains on the Python compatibility handler; identity version 2 with computation_version clickhouse_gold_v1 uses SQL only. Never fall back to Python for the same SQL obligation. Pressure tries full SQL Decimal parity first; its only fallback is the complete bounded Python Pressure policy from SQL sufficient statistics, with no second SQL call. No input table or query decides finality, revisions or publication.

Do not change KPI definitions, public APIs, shared V1 contracts, Realtime, 60s/300s windows, Gold grains or the SQLite publication CAS.

## 2. Source-backed baseline

- de/silver/canonical_reader.py checks current accepted Bronze revision, archive/topology, frozen expected Silver rows, complete physical event bundles, duplicates/conflicts and full content before returning an ObservationBundle.
- CoreInputStream in de/gold_runtime/processor.py checks the feed event against committed Core identity, revision, transition, run, bundle hash, coordinates and generation. Reuse its verified bundle_hash; do not invent a second source hash.
- de/gold_runtime/business_materialization.py applies the schedule/population, missing/conflict/waiting/invalid states, measurement lookup, method consistency and mixed-method invalidation before sealing. Today it retains an aggregate measurement digest, not per-event measurement run key/revision/digest; the new seal must retain all three per event.
- IsolatedBusinessStore in de/gold_runtime/business_state.py is SQLite schema version 2. Production GoldCoreStore in de/gold_runtime/checkpoint_store.py is schema version 1 and has no additive migration. Keep these schema tracks separate.
- Current scope ID is canonical_hash over stage-a-scope-v1, namespace, binding_id, window_id, definition_set, source_semantics and coverage_policy. Current obligation ID is canonical_hash over stage-a-obligation-v1, namespace, binding_id, window_id, generation, work_id, input_hash, definition_set, source_semantics, coverage_policy, population_digest, metadata_digest and payload codec 1.
- de/gold/business.py is the Python compatibility implementation/oracle. Bounds are 300 slots, 5 intersections, 17 directions, 3,000 claims and 60s/300s windows. de/gold/pressure.py uses Decimal precision 28 and half-even rounding.
- de/gold_runtime/business_publication.py does immutable write/read-back/manifest verification and SQLite scope CAS. de/gold_runtime/business_reader.py currently recomputes v1 identities and verifies physical rows; make it identity-version aware without changing response DTOs.
- de/migrations/008_create_silver_v1.sql uses MergeTree and ORDER BY, which does not enforce uniqueness.
- Reviewed contracts include docs/DEv1/phase-4/phase4b-business-spec/02-metric-specification.md, existing Stage B API contracts and Gold serving OpenAPI files.

Prior Stage B physical baseline and 199 Python PASS / 21 Spring PASS may be reused only for unchanged paths. They do not prove new SQL computation.

## 3. Event facts and window qualification

One immutable event-direction fact can be reused by multiple windows. A window member references a fact and carries only window-specific timing and metric masks. A manifest carries expected schedule, population, slot states, methods and definition. Fact reuse does not imply metric eligibility or status reuse.

| Data/decision | Event fact | Window manifest/member | SQLite authority | SQL responsibility |
|---|---|---|---|---|
| Namespace, binding, run, topology, source manifest | Immutable lineage | Manifest repeats scope | Current binding/run | Require exact sealed scope |
| Event/revision, transition and full bundle hashes | Each direction fact | Member references exact event/revision/fact | Applied Core membership/generation | Exact join and duplicate rejection |
| Intersection/direction/cycle/actual time | Fact | Member stores due_us and intersection | Applied schedule | Associate event to due slot |
| Traffic/measurement values | Normalized nullable values once | Never duplicated in member | Sealed projection and measurement history | Apply masks and aggregate |
| Measurement run/revision/digest/method/scope | Per fact/metric provenance | Member has per-window queue/occupancy masks | business_measurement and sealed metadata | Enforce qualification |
| Expected slots/population and slot states | Not fact data | Canonical topology/slots and unique/missing/waiting/conflict/invalid counters | Applied schedule/sealed projection | Dynamic denominators; preserve counters |
| Timing/method qualification | Actual time/method stay in fact | claim_eligible, queue_eligible, occupancy_eligible | Due time/tolerance/method state | Metric-specific exclusion |
| Finality, revision, publication | Never fact data | Manifest is not authority | SQLite obligation/fence/CAS | Compute only |

Fact identity changes with namespace/binding/run, topology/source manifest, event ID/revision, transition/full-bundle hash, event coordinates, normalized values, measurement run/revision/digest/ID/value/method/scope, or fact schema. It does not change merely because a Business definition, window duration or qualification policy changes. Window identity changes with generation/work, slots, population, slot states, due time, member fact version, method/timing qualification, definition or computation version.

Examples: overlapping 60s/300s windows reference one fact ID with distinct due_us and manifest; a mixed method set disables only that window/metric; measurement correction creates a new fact version; schedule/conflict/generation change creates a new manifest without rewriting facts. Missing/conflict/waiting slots stay in manifest; invalid-time members may remain with claim_eligible=0. NULL is missing; numeric zero is measured zero.

## 4. Canonical hashes and physical verification

Use canonical_bytes/canonical_hash from de/silver/incremental_contract.py: RFC 8785/JCS encoding and SHA-256. Hash objects use explicit domain/version tags and nulls, exclude their own hash/derived ID, reject NaN/infinity and invalid identities, and normalize signed zero. Normalize as de/gold/business.py: counts are nullable UInt32-range integers; speed/queue finite in 0..2^53-1; occupancy finite in 0..100. Preserve source bundle hash when a normalized value is NULL.

Fact content covers schema version; namespace/binding/run/topology/source manifest; event/revision/transition/bundle; event time in microseconds/cycle/intersection/direction; normalized traffic; measurement run/revision/digest; queue/occupancy IDs/methods/scopes/values. Business definition, coverage policy and pressure policy are window-level inputs in the manifest and sealed_input_hash; they are deliberately excluded from fact identity so the same verified event measurement can be reused by windows using different definitions.

    fact_content_hash = canonical_hash(["gold-direction-content-v1", canonical_fact_object])
    fact_version_id = canonical_hash(["gold-direction-fact-id-v1", fact_content_hash])

Member content covers namespace, verified input, event/revision, due_us, intersection/direction, fact ID/hash and all eligibility bits.

    member_content_hash = canonical_hash(["gold-window-member-v1", canonical_member_object])

Manifest hash covers every non-hash column and canonical document, including identities, versions, window fields, expected counts, topology/slots/slot states/qualifications, sorted member-set hash and Pressure definition.

    manifest_content_hash = canonical_hash(["gold-window-manifest-v1", canonical_manifest_object])

Materializer reconstructs expected content from the durable SQLite seal. Before/after INSERT, read every physical column by exact ID; normalize driver values, compare every field, reconstruct canonical object, recompute hash and derived ID, and compare stored hash. Changed metric with unchanged ID/hash fails. Require exactly one physical row; identical duplicates also fail. Never overwrite/delete to repair. Mark ledger VERIFIED only after full read-back. Worker has SELECT/INSERT only on input tables, no UPDATE/DELETE/ALTER/mutation privilege; existing SQLite lease serializes materializers.

## 5. ClickHouse input tables

Add de/migrations/009_create_gold_verified_analytics_v1.sql after 008_create_silver_v1.sql. No partition, retention or cleanup policy is introduced in v1; ORDER BY is a read aid, not uniqueness.

    CREATE DATABASE IF NOT EXISTS smart_traffic;

    CREATE TABLE smart_traffic.gold_verified_direction_fact_v1
    (
        namespace LowCardinality(String), binding_id String, run_key FixedString(64),
        topology_digest String, source_manifest_identity FixedString(64),
        fact_version_id FixedString(64), fact_content_hash FixedString(64),
        fact_schema_version LowCardinality(String), event_id FixedString(64),
        event_revision UInt64, source_transition_hash FixedString(64),
        source_bundle_hash FixedString(64), event_time_us UInt64, cycle UInt64,
        intersection_id String, direction_id String,
        vehicle_count Nullable(UInt32), stopped_count Nullable(UInt32),
        moving_speed_kmh Nullable(Float64),
        measurement_run_key Nullable(FixedString(64)), measurement_revision Nullable(UInt64),
        measurement_digest Nullable(FixedString(64)),
        queue_measurement_id Nullable(FixedString(64)), queue_method Nullable(String),
        queue_scope_digest Nullable(FixedString(64)), queue_value_m Nullable(Float64),
        occupancy_measurement_id Nullable(FixedString(64)), occupancy_method Nullable(String),
        occupancy_scope_digest Nullable(FixedString(64)), occupancy_value_pct Nullable(Float64)
    )
    ENGINE = MergeTree
    ORDER BY (namespace,fact_version_id);

    CREATE TABLE smart_traffic.gold_verified_window_manifest_v1
    (
        namespace LowCardinality(String), verified_input_id FixedString(64),
        obligation_id FixedString(64), identity_version UInt8,
        computation_version LowCardinality(String), sealed_input_hash FixedString(64),
        manifest_content_hash FixedString(64), member_set_hash FixedString(64),
        scope_id FixedString(64), window_id String, generation UInt64, work_id String,
        core_input_hash FixedString(64), projection_hash FixedString(64),
        population_digest FixedString(64), metadata_digest FixedString(64),
        definition_set LowCardinality(String), source_semantics String, coverage_policy String,
        start_us UInt64, duration_s UInt16, expected_slots UInt16,
        expected_intersections UInt8, expected_directions UInt8,
        event_count UInt32, member_count UInt32,
        topology_json String, slots_json String, slot_states_json String, qualification_json String,
        pressure_definition_version Nullable(String),
        pressure_definition_digest Nullable(FixedString(64)), pressure_compute_mode Nullable(String),
        pressure_occupancy_weight_pct Nullable(UInt8),
        pressure_moderate_threshold Nullable(Float64),
        pressure_high_threshold_60 Nullable(Float64),
        pressure_high_threshold_300 Nullable(Float64),
        pressure_empty_policy Nullable(String),
        pressure_occupancy_method Nullable(String),
        pressure_approval_reference Nullable(String),
        pressure_holdout_sha256 Nullable(FixedString(64)),
        manifest_schema_version LowCardinality(String)
    )
    ENGINE = MergeTree
    ORDER BY (verified_input_id,namespace);

    CREATE TABLE smart_traffic.gold_verified_window_member_v1
    (
        namespace LowCardinality(String), verified_input_id FixedString(64),
        event_id FixedString(64), event_revision UInt64, due_us UInt64,
        intersection_id String, direction_id String,
        fact_version_id FixedString(64), fact_content_hash FixedString(64),
        claim_eligible UInt8, queue_eligible UInt8, occupancy_eligible UInt8,
        member_content_hash FixedString(64)
    )
    ENGINE = MergeTree
    ORDER BY (verified_input_id,event_id,intersection_id,direction_id,fact_version_id);

Fact grain is one event-direction version; manifest is one row per verified_input_id; member is one event/intersection/direction reference per window. Max member count is 3,000×17=51,000. Fact ORDER BY (namespace,fact_version_id) supports exact member-to-fact version lookups and adjacent duplicate inspection. It is a sorting key only: MergeTree does not enforce uniqueness, so count every matching physical occurrence and reject repeats. No secondary index is required for v1. Manifest JSON is canonical UTF-8: sorted population, ascending slots, exact per-intersection unique/missing/waiting/conflict/invalid counts, sorted per-direction method/scope sets and decisions. No metric payload is duplicated.

When Pressure is enabled, persist the complete approved Pressure definition in the manifest columns above and recompute its canonical digest during readback. All fields are NULL only when Pressure is disabled; pressure_high_threshold_300 is NULL only when the definition intentionally uses the common high threshold. SQL reads the pinned definition from this manifest, never from mutable runtime configuration. The threshold numbers retain their canonical source representation for Decimal(str(value)) conversion.

### SQLite materialization ledger

    CREATE TABLE business_materialization (
        idempotency_key TEXT PRIMARY KEY,
        object_kind TEXT NOT NULL CHECK(object_kind IN ('FACT','MANIFEST','MEMBER')),
        object_id TEXT NOT NULL, content_hash TEXT NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('PENDING','WRITING','VERIFIED','BLOCKED')),
        attempts INTEGER NOT NULL DEFAULT 0 CHECK(attempts>=0),
        claim_lease_token TEXT, claim_token TEXT, updated_at REAL NOT NULL,
        verified_at REAL, error_code TEXT,
        UNIQUE(object_kind,object_id),
        CHECK(
          (state='PENDING' AND claim_lease_token IS NULL AND claim_token IS NULL AND verified_at IS NULL)
          OR
          (state='WRITING' AND claim_lease_token IS NOT NULL AND claim_token IS NOT NULL AND verified_at IS NULL)
          OR
          (state='VERIFIED' AND claim_lease_token IS NULL AND claim_token IS NULL AND verified_at IS NOT NULL AND error_code IS NULL)
          OR
          (state='BLOCKED' AND claim_lease_token IS NULL AND claim_token IS NULL AND verified_at IS NULL AND error_code IS NOT NULL)
        )
    );

Idempotency key is canonical_hash(["gold-materialization-v1", object_kind, object_id]). FACT ID is fact_version_id; MANIFEST ID is verified_input_id; MEMBER ID is hash of verified_input_id/event/intersection/direction. Transitions: PENDING→WRITING→VERIFIED; WRITING→PENDING on retryable failure after reconciliation; WRITING→BLOCKED on divergence/duplicate/invalid content. VERIFIED and BLOCKED are terminal. Existing SQLite lease owns claims; stale or ambiguously interrupted WRITING is reset to PENDING and reclaimed inside one fenced writer transaction. Retry reads exact identity before insert. No computation until every required item is VERIFIED. SQLite and ClickHouse transactions are not atomic together.


## 6. SQLite obligation identity and migration

Stable scope identity remains canonical_hash(["stage-a-scope-v1", namespace, binding_id, window_id, definition_set, source_semantics, coverage_policy]).

Legacy obligation identity-version 1 remains exactly:

    canonical_hash(["stage-a-obligation-v1", namespace, binding_id, window_id,
                    generation, work_id, input_hash, definition_set, source_semantics,
                    coverage_policy, population_digest, metadata_digest, 1])

For v2 construct sealed_input_hash before obligation ID:

    canonical_hash(["gold-sealed-input-v1", namespace, binding_id, window_id,
                    generation, work_id, input_hash, projection_hash, population_digest,
                    metadata_digest, definition_set, source_semantics, coverage_policy,
                    computation_version, pressure_compute_mode, sorted_member_attestations, canonical_slots,
                    canonical_population, canonical_slot_states,
                    canonical_method_qualification, pressure_definition_digest])

Each sorted member attestation includes event/revision/transition/bundle hashes, due tick, intersection/direction, fact ID/content hash, measurement run/revision/digest and eligibility bits. Exclude obligation ID to avoid a cycle. New identity-version 2 is:

    canonical_hash(["stage-a-obligation-v2", namespace, binding_id, window_id,
                    generation, work_id, input_hash, definition_set, source_semantics,
                    coverage_policy, population_digest, metadata_digest,
                    computation_version, sealed_input_hash, 1])

Final integer 1 is the existing payload codec, distinct from identity/computation version. Initial computation versions are python_v1 for identity v1 and clickhouse_gold_v1 for identity v2. V1 pressure_compute_mode is NULL. V2 pressure_compute_mode is one of sql_decimal_v1, python_decimal_v1 or disabled_v1 and is fixed before sealing. Internal verified_input_id is canonical_hash(["gold-verified-input-v1", obligation_id, computation_version, sealed_input_hash]). Result ID remains canonical_hash(["stage-a-result-v1", obligation_id, revision, 1]). V2 uses the same scope and next monotonically increasing revision; business_scope.result_id/epoch CAS remains the sole effective pointer.

Only IsolatedBusinessStore advances schema 2→3. GoldCoreStore production stays schema 1. Add an isolated accepted-version hook in de/gold_runtime/checkpoint_store.py: production accepts only new/Core-v1; IsolatedBusinessStore accepts versions 1, 2 and 3. Do not broaden production acceptance. From version 1, complete existing 1→2 migration and commit, then 2→3; restart resumes at 2. Run existing v2 additive repairs before the rebuild.

Rebuild the obligation/result/publication/verification FK chain because SQLite cannot drop the existing obligation UNIQUE using ALTER. Before migration, stop claims, hold existing instance lease, quiesce writers, verify disposable-isolation marker and take SQLite online backup. Do not copy a live WAL database as files.

With no active transaction, set foreign_keys=OFF and BEGIN IMMEDIATE. Create replacement chain, copy old columns/bytes exactly, setting old rows identity_version=1, computation_version='python_v1', sealed_input_hash=NULL. Create empty ledger. Drop verification/publication/result/obligation child-first and rename replacements parent-first. Target affected definitions:

    CREATE TABLE business_obligation_v3 (
        id TEXT PRIMARY KEY,
        window_id TEXT NOT NULL,
        generation INTEGER NOT NULL,
        work_id TEXT NOT NULL,
        input_hash TEXT NOT NULL,
        binding_id TEXT NOT NULL,
        scope_id TEXT NOT NULL,
        definition_set TEXT NOT NULL,
        source_semantics TEXT NOT NULL,
        coverage_policy TEXT NOT NULL,
        population_digest TEXT NOT NULL,
        metadata_digest TEXT NOT NULL,
        codec INTEGER NOT NULL,
        state TEXT NOT NULL CHECK(state IN ('PENDING','COMPUTED','SUPERSEDED')),
        projection BLOB NOT NULL,
        projection_hash TEXT NOT NULL,
        remaining_reserve INTEGER NOT NULL CHECK(remaining_reserve>=0),
        created_at REAL NOT NULL,
        identity_version INTEGER NOT NULL CHECK(identity_version IN (1,2)),
        computation_version TEXT NOT NULL CHECK(computation_version IN ('python_v1','clickhouse_gold_v1')),
        sealed_input_hash TEXT,
        pressure_compute_mode TEXT,
        CHECK(
          (identity_version=1 AND computation_version='python_v1' AND sealed_input_hash IS NULL
           AND pressure_compute_mode IS NULL)
          OR
          (identity_version=2 AND computation_version='clickhouse_gold_v1'
           AND sealed_input_hash IS NOT NULL AND length(sealed_input_hash)=64
           AND pressure_compute_mode IS NOT NULL
           AND pressure_compute_mode IN ('sql_decimal_v1','python_decimal_v1','disabled_v1'))
        ),
        FOREIGN KEY(window_id,generation) REFERENCES core_work(window_id,generation)
    );

    CREATE TABLE business_result_v3 (
        id TEXT PRIMARY KEY,
        obligation_id TEXT NOT NULL UNIQUE REFERENCES business_obligation_v3(id),
        scope_id TEXT NOT NULL REFERENCES business_scope(id),
        revision INTEGER NOT NULL,
        payload BLOB NOT NULL,
        payload_hash TEXT NOT NULL,
        row_manifest BLOB NOT NULL,
        manifest_hash TEXT NOT NULL,
        codec INTEGER NOT NULL,
        UNIQUE(scope_id,revision)
    );

    CREATE TABLE business_publication_v3 (
        result_id TEXT PRIMARY KEY REFERENCES business_result_v3(id),
        state TEXT NOT NULL CHECK(state IN ('PENDING','WRITING','PUBLISHED','BLOCKED','INVALIDATED')),
        attempts INTEGER NOT NULL DEFAULT 0,
        claim_token TEXT,
        retry_at REAL NOT NULL DEFAULT 0
    );

    CREATE TABLE business_publication_verification_v3 (
        result_id TEXT PRIMARY KEY REFERENCES business_publication_v3(result_id),
        claim_token TEXT NOT NULL,
        manifest_hash TEXT NOT NULL,
        scope_epoch INTEGER NOT NULL CHECK(scope_epoch>=0),
        verified_at REAL NOT NULL
    );

After rename create exact partial keys and queues:

    CREATE UNIQUE INDEX business_obligation_v1_key
    ON business_obligation(window_id,generation,scope_id,population_digest,metadata_digest,codec)
    WHERE identity_version=1;

    CREATE UNIQUE INDEX business_obligation_v2_key
    ON business_obligation(window_id,generation,scope_id,population_digest,metadata_digest,codec,
                           computation_version,sealed_input_hash)
    WHERE identity_version=2;

    CREATE INDEX business_obligation_queue ON business_obligation(state,created_at,id);
    CREATE INDEX business_publication_queue ON business_publication(state,retry_at,result_id);

Recreate business_core_generation_fence unchanged: when core_window generation rises, clear affected scope pointer, increment epoch and supersede older-generation obligations. Add business_obligation_identity_immutable after validating the copied legacy rows: reject changes to identity, scope, source/metadata keys, projection, computation version, seal hash and Pressure mode while permitting the existing state/reserve updates. Its exact definition is IDENTITY_GUARD in de/gold_runtime/business_schema_v3.py. Existing disposable v3 stores receive this additive guard on open. Do not rebuild unrelated tables.

Before commit compare source/target row counts, every legacy ID and BLOB/hash/state, scope pointers/next_revision, publication verification, indexes/triggers and PRAGMA foreign_key_check. Set user_version=3 and commit only when all checks pass. Re-enable foreign_keys and check again. Any mismatch rolls back all DDL/data. Legacy rows are not reidentified. Reader/router dispatches v1 only to Python and v2 only to SQL. Deploy dual-version reader first; pause sealing during migration; enable v2 only after P1/P2 pass.

Rollback pauses v2 sealing/claims and serves the last verified pointer. Resume the same SQL identity or hold it. No schema downgrade, same-ID Python fallback, revision decrement, row rewrite or v2 backup restore after a v3 write.

## 7. SQL computation contract

### 7.1 Selected execution model

Use a session-scoped ClickHouse temporary snapshot, then validate and compute only from that snapshot. This is the single execution model for v2; do not mix it with direct aggregation against the persistent input tables or a second Python aggregation path.

Precondition: the SQLite materialization ledger says every FACT, MANIFEST and MEMBER required by this sealed input is VERIFIED. The SQLite lease serializes materialization. Persistent input tables are append-only for the v1 protocol; the materializer has SELECT/INSERT only and never repairs by UPDATE or DELETE. No writer may append for a verified_input_id after its ledger becomes terminal VERIFIED. If that rule cannot be enforced operationally, do not run SQL.

On one ClickHouse session:

1. Create temporary Memory relations for the manifest and joined member/fact snapshot. In one INSERT SELECT, select every persistent member with this verified_input_id and LEFT JOIN all fact rows by namespace and fact_version_id. Compare the expected member hash to every physical fact hash after the join. Preserve duplicate physical rows in the temporary relation; do not deduplicate or filter conflicts. Include the fact metric columns needed for computation and version/hash/provenance-reference checks. Canonical full-content attestation belongs to first materialization. Configure join_use_nulls=1 so a missing fact is distinguishable from a real zero.
2. Validate the bounded snapshot in ClickHouse against the sealed manifest and expected-slot lattice: one manifest; exact expected member identities and cardinality; each selected fact ID/version/hash reference present exactly once; no missing, duplicate or unexpected members; exact qualification masks and sealed input identity. Python rechecks current generation/work/metadata in SQLite before SQL, during result save, before CAS and through the existing Reader fence. Return only bounded validation counts/digests and the at-most-23 result rows to Python. Do not transfer full fact rows on each window. This window check relies on the trusted immutable fact boundary established once at materialization; it does not claim to detect arbitrary physical value tampering from stored hashes.
3. If validation succeeds, execute all SQL aggregations against these same immutable session temporary relations. The session relation is the selected data population. Do not issue the aggregate against the persistent tables after verification. If the session is lost, discard it and repeat snapshot capture and validation.
4. Return a bounded result (at most 23 Gold rows plus validation metadata), validate all keys, counts, formulas and canonical output in Python, then save through the existing SQLite result path.

The temporary snapshot is a correctness boundary, not a durable table or authority. The INSERT SELECT is issued only after immutable input materialization is complete. The snapshot is selected and validated as one session-owned population before computation. A prior SELECT never validates a later persistent-table SELECT. CTEs are not used as a materialization guarantee. No FINAL, DISTINCT, argMax, latest-revision filtering, MergeTree uniqueness assumption or distributed lock is permitted.

Use the existing ClickHouse client session support and pin snapshot validation plus aggregation to one session. The snapshot is bounded by 51,000 member rows. If the deployed ClickHouse/client cannot preserve a session-scoped temporary table, fail closed and revise the adapter before enabling v2; do not substitute a second persistent authority.

### 7.2 Snapshot relations and failure contract

Temporary manifest relation columns are the complete manifest table row. Temporary input relation columns include every member column, a fact_found UInt8 marker, the fact hash/version/provenance references and metric columns needed by computation, and every physical occurrence. Full physical-column attestation occurs before the fact ledger becomes VERIFIED. Match facts by namespace and fact ID only, then compare the member's expected hash to every returned physical fact hash in the verifier. This deliberately exposes same-ID conflicting rows instead of filtering them out. Do not join on event ID alone.

Snapshot acceptance requires:

- Exactly one manifest matching verified_input_id, obligation_id, identity_version=2, computation_version=clickhouse_gold_v1 and sealed_input_hash.
- Manifest member_count equals the number of sealed expected references and snapshot member rows.
- Every expected reference tuple occurs exactly once; no unexpected tuple occurs.
- Every member has exactly one matching fact and member fact_content_hash equals the physical fact hash.
- Each referenced fact was physically attested before its ledger reached VERIFIED; per-window SQL compares the sealed version/hash references and physical occurrence counts without transferring metric columns to Python.
- Source/measurement provenance is pinned by the immutable fact identity attested at materialization. Per-window validation checks exact manifest/member references and masks; it does not re-attest physical metric values or infer SQLite currentness.
- Every manifest/member hash and all canonical JSON documents recompute exactly.
- SQL output has the exact expected grain/key set and metric-specific expected/valid counts.

A missing row, extra row, identical duplicate, conflicting duplicate, bad stored hash reference, wrong measurement version, stale manifest or cardinality overflow is an integrity failure. Identical duplicates are rejected because MergeTree does not enforce uniqueness and duplicates can multiply aggregates. Set ledger entry to BLOCKED with a stable error code; preserve the physical rows for diagnosis and do not delete or rewrite them. Transient connection/session loss retries the same sealed identity by rebuilding a fresh snapshot. A deterministic SQL exception retries only if classified transient; syntax/schema/integrity failures block the v2 obligation. Never make a new obligation merely to retry.

Python receives only the selected input manifest, expected member identities, fact-version IDs and content-hash references needed to bind the seal; it does not receive metric payloads. ClickHouse validates exact IDs/cardinality and joins using these references. The trusted Stage B materializer already verified actual physical columns once. The adapter must place a hard limit at 51,000 members and reject over-limit input before aggregation.

### 7.3 Computation inputs and outputs

The sealed manifest supplies duration, ordered slot ticks, expected population/topology, per-intersection expected directions, per-slot unique/missing/waiting/conflict/invalid outcomes, definition/source/coverage versions, method sets, pressure definition, and counts. The member supplies exact event/fact binding, due tick and metric eligibility bits. The fact supplies normalized nullable event values and measurement provenance. SQLite supplies obligation, generation, computation identity, fencing and publication authority. SQL has no authority to infer finality or replace a sealed slot state.

For every expected direction in the sealed topology, emit one direction row; then one row per sealed intersection and one network row. Counts are derived from the manifest topology, not hardcoded. The current five-intersection topology therefore emits 17 direction, 5 intersection and 1 network rows. An empty/invalid expected direction still emits its row with statuses derived from counts. Reject a topology outside existing input bounds before query.

For each direction, form one slot lattice from manifest slots and the unique member at each due tick. Do not count a fact twice if it is referenced by overlapping windows: each computation is keyed by its verified_input_id and consumes each sealed member once. Apply eligibility masks and source-specific measurement method decisions from the manifest/member. Facts are read-only and never rewritten to encode a window decision.

Compute these sufficient statistics from eligible slot rows:

- load: valid count, sum of vehicle_count, expected slot count;
- stopped ratio: valid count, sum stopped_count, sum ratio_vehicle_count;
- speed: valid count, sum of moving_speed_kmh multiplied by moving vehicle count, sum moving vehicles;
- queue: valid count, sum queue, maximum queue and sorted queue values for nearest-rank P95;
- occupancy: valid count and sum occupancy, direction grain only;
- Pressure: joint valid count, sum occupancy, ratio vehicle count, stopped count, load vehicle count, exact applicable method set.

A load-valid slot requires vehicle_count. Ratio-valid requires vehicle_count and stopped_count with stopped_count <= vehicle_count. Speed-valid additionally requires moving_speed_kmh when moving count is positive; zero moving count is speed-valid without a speed value. Queue and occupancy validity are independently determined by their window eligibility mask and non-NULL value. Pressure uses only its strict joint population and approved method gate.

Use manifest expected counts rather than observed rows as denominators. For every metric, status is UNAVAILABLE when valid != expected; when full, return NOT_APPLICABLE for a zero mathematical denominator; otherwise OK. Never turn NULL into zero. Numeric zero is a measured value, not missing. Aggregate defaults such as the zero returned by maxIf for an empty selection are internal only and must serialize as NULL under the corresponding unavailable status.

Definitions preserved from de/gold/business.py:

- Direction load = sum vehicle_count / slot_count. Intersection/network load = sum across constituent directions / slot_count.
- Stopped ratio = 100 × sum stopped_count / sum ratio_vehicle_count.
- Weighted speed = sum(speed × moving vehicles) / sum moving vehicles.
- Direction queue mean = queue sum / slot_count; direction queue max = max slot queue.
- Direction P95 uses exact one-based nearest rank ceil(0.95 × n), index (95*n+99)//100 - 1 after ascending sort. Higher-grain P95 is the maximum of constituent direction P95 values, never a pooled quantile. Equal maximum ties select lexically smallest (intersection_id,direction_id). Higher-grain queue mean/max remain NULL with the existing statuses.
- Occupancy mean and sum are direction-grain only, divided by slot_count for mean; higher grains remain NULL.
- Intersection/network additive vehicle/speed/ratio statistics are rolled from constituent valid sufficient statistics, with expected/valid counts summed from the sealed lattice. Preserve the existing Gold metric/status field names and payload codec.

Generate the expected output key set from sorted manifest topology; require exact set equality, no duplicates and no extra grain. Canonicalize using the existing payload codec and canonical JSON rules. Any discrepancy against Python fixture-oracle values blocks P2; do not silently introduce tolerance, rounding or a Python fallback for general KPIs.

### 7.4 Pressure SQL policy

Implemented release decision: the physical ClickHouse 24.3.18.7 Decimal probe differs from Python precision-28 half-even division. Current Pressure-enabled work therefore pins python_decimal_v1 before sealing. sql_decimal_v1 fails closed until exact parity is separately accepted; disabled work pins disabled_v1. This is the approved bounded compatibility exception, with all general KPIs and non-Pressure rollups remaining in SQL.

Preferred implementation is full ClickHouse Pressure computation, kept in the same SQL execution over the attested snapshot. Require parity with de/gold/pressure.py before selecting it:

- Input method set must equal exactly [[e2_percent_v2,null]] for the current approved Stage A definition. A different or mixed method yields UNAVAILABLE.
- Joint coverage requires pressure_joint_count = occupancy valid = ratio valid = ratio expected = expected slot count, and both base metric statuses must be OK; no partially covered score.
- With weight w_pct, direction pressure is (w_pct/100) × Decimal(occupancy_sum)/expected + (1-w_pct/100) × 100 × stopped_count/ratio_vehicle_count. Empty measured-zero is allowed only when ratio_vehicle_count = load_vehicle_count = occupancy_sum = 0 and the approved definition says MEASURED_ZERO; otherwise empty follows the exact NOT_APPLICABLE policy. Incomplete coverage is UNAVAILABLE.
- Use Decimal, not Float64, for classification. Convert source occupancy_sum from its canonical shortest round-trip decimal text, counts exactly, and thresholds from Decimal(str(threshold)). Match Python Decimal context precision 28 and ROUND_HALF_EVEN; do not round the score before threshold comparison. Return the score as the same normalized Float64 field only after severity is decided.
- Severity boundaries are inclusive: HIGH when score >= duration-specific high threshold, MODERATE when score >= moderate threshold, otherwise LOW. Use the 60s high threshold for 60s and high_threshold_300 for 300s when configured.
- Intersection score is the maximum direction score only when every expected direction has a valid score; otherwise UNAVAILABLE. Tie-break worst direction lexically. Network high_pressure_count is available only when all expected intersections have valid scores; count HIGH intersections and emit the sorted high_intersections list.

Test exact threshold, just-below and just-above values for moderate/high at both durations; weights 0 and 100; full, incomplete, zero-denominator, measured-zero and method mismatch. Compare scores, severity, ties and canonical output to the Python Decimal oracle.

Fallback rule: if ClickHouse cannot reproduce Decimal precision/rounding and threshold behavior exactly, SQL still computes and returns all non-Pressure KPIs plus the bounded Pressure sufficient statistics. Python applies only the complete Pressure policy above, including direction, intersection and network outputs, in one pass. It does not send Pressure results back to ClickHouse and does not calculate vehicle load, speed, ratio, queue, occupancy or general rollups. The selected mode is bound before sealing by pressure_compute_mode, included in sealed_input_hash and recorded in the manifest and obligation. Allowed values are sql_decimal_v1 and python_decimal_v1. The v2 computation_version remains clickhouse_gold_v1; an obligation check constraint ties each mode to the algorithm implementation. Retries and replays use the stored mode only.

### 7.5 Failure and retry boundary

SQL has no durable result state. On retry use the same sealed input, v2 obligation, verified_input_id and immutable snapshot content. A lost temporary session is discarded and recreated; after exact validation, rerun deterministic SQL. If SQL returned but SQLite has not saved the result, validate the bounded result again and save through the existing idempotent obligation/result transaction. If the saved result exists, do not compute a new revision; continue the existing publication state. A different sealed input or computation version requires a distinct obligation identity and normal SQLite revision/CAS ordering.
### 7.6 Concrete query template

Use typed ClickHouse query parameters; never interpolate credential or value strings into SQL. Input columns and types are those in section 5. In one ClickHouse session, create a temporary manifest table with the same types as gold_verified_window_manifest_v1, and a temporary member-fact table containing all member columns, fact_found UInt8, and every fact column under an unambiguous name. Prefix or rename any fact column that collides with a member column. Insert all selected rows without GROUP BY or deduplication so duplicate physical rows remain visible.

    SET join_use_nulls = 1;

    INSERT INTO tmp_manifest_snapshot
    SELECT *
    FROM smart_traffic.gold_verified_window_manifest_v1
    WHERE verified_input_id = {verified_input_id:FixedString(64)};

    INSERT INTO tmp_member_fact_snapshot
    SELECT
        m.namespace, m.verified_input_id, m.event_id, m.event_revision, m.due_us,
        m.intersection_id, m.direction_id, m.fact_version_id, m.fact_content_hash,
        m.claim_eligible, m.queue_eligible, m.occupancy_eligible, m.member_content_hash,
        toUInt8(f.fact_version_id IS NOT NULL) AS fact_found,
        f.namespace AS fact_namespace, f.binding_id AS fact_binding_id,
        f.run_key AS fact_run_key, f.topology_digest AS fact_topology_digest,
        f.source_manifest_identity AS fact_source_manifest_identity,
        f.fact_version_id AS physical_fact_version_id,
        f.fact_content_hash AS physical_fact_content_hash,
        f.fact_schema_version, f.event_id AS fact_event_id,
        f.event_revision AS fact_event_revision,
        f.source_transition_hash, f.source_bundle_hash, f.event_time_us, f.cycle,
        f.intersection_id AS fact_intersection_id, f.direction_id AS fact_direction_id,
        f.vehicle_count AS fact_vehicle_count, f.stopped_count AS fact_stopped_count,
        f.moving_speed_kmh AS fact_moving_speed_kmh,
        f.measurement_run_key, f.measurement_revision, f.measurement_digest,
        f.queue_measurement_id, f.queue_method, f.queue_scope_digest,
        f.queue_value_m AS fact_queue_value_m, f.occupancy_measurement_id,
        f.occupancy_method, f.occupancy_scope_digest,
        f.occupancy_value_pct AS fact_occupancy_value_pct
    FROM smart_traffic.gold_verified_window_member_v1 AS m
    LEFT JOIN smart_traffic.gold_verified_direction_fact_v1 AS f
      ON f.namespace=m.namespace
     AND f.fact_version_id=m.fact_version_id
    WHERE m.verified_input_id={verified_input_id:FixedString(64)};

At first materialization, Python has already compared every physical fact column with the canonical source and marked the fact VERIFIED. Per window, Python transfers only the sealed manifest, expected member keys, fact-version IDs, hashes and masks; SQL checks exact membership/cardinality, one matching physical occurrence, manifest identity and masks in the same session snapshot. Python/SQLite own the currentness fences. Do not return full metric rows. This check detects row-level insert/delete/duplicate/reference faults, but it cannot detect an administrator changing a metric column while preserving identity/hash columns. Such mutation is outside the supported threat model and requires quarantine plus a full Stage B rematerialization/readback before reuse.

Populate a session temporary tmp_expected_slot table from the verified SQLite seal with one row per expected intersection/direction/due tick: namespace, verified_input_id, intersection_id, direction_id, due_us, slot_state, event_id, event_revision, fact_version_id, and claim_eligible, queue_eligible and occupancy_eligible. For a UNIQUE accepted slot, bind its exact event/fact ID and revision. For missing, waiting, invalid or conflict, use NULL IDs and zero masks. This is a bounded lattice of expected_directions × expected_slots and supplies denominators even when no member exists. Do not infer slot status from the presence of a fact.

After SQL validates snapshot membership against the durable seal, first materialize tmp_window_rows using the exact INSERT SELECT below. This is the one-row-per-expected-lattice-cell join. Then insert direction-level sufficient statistics into tmp_direction_stats with one GROUP BY SELECT from tmp_window_rows. Do not issue a second join to the persistent facts or members. The implementation expands the named predicates below into the SQL expressions; they are definitions, not server-side alias references:

- ratio_row_valid = slot_state UNIQUE AND claim_eligible=1 AND fact_found=1 AND vehicle_count IS NOT NULL AND stopped_count IS NOT NULL AND stopped_count <= vehicle_count.
- speed_row_valid = ratio_row_valid AND (vehicle_count=stopped_count OR moving_speed_kmh IS NOT NULL).
- load_row_valid = slot_state UNIQUE AND claim_eligible=1 AND fact_found=1 AND vehicle_count IS NOT NULL.
- queue_row_valid = queue_eligible=1 AND queue_value_m IS NOT NULL.
- occupancy_row_valid = occupancy_eligible=1 AND occupancy_value_pct IS NOT NULL.

Define moving_count as toUInt64(greatest(toInt64(ifNull(vehicle_count,0))-toInt64(ifNull(stopped_count,0)),toInt64(0))); the signed difference is safe for every nullable UInt32 pair, and clamping precedes unsigned conversion. ratio_row_valid still excludes invalid rows from every contribution. For each intersection_id,direction_id group, calculate expected_rows=count(); load_valid=countIf(load_row_valid), load_sum=sumIf(toUInt64(ifNull(vehicle_count,0)),load_row_valid); ratio_valid=countIf(ratio_row_valid), stopped_sum=sumIf(toUInt64(ifNull(stopped_count,0)),ratio_row_valid), ratio_vehicle_sum=sumIf(toUInt64(ifNull(vehicle_count,0)),ratio_row_valid); speed_valid=countIf(speed_row_valid), speed_weighted_sum=arrayFold((a,x)->a+x.2,arraySort(groupArrayIf(tuple(due_us,toFloat64(ifNull(moving_speed_kmh,0))*toFloat64(moving_count)),speed_row_valid)),toFloat64(0)), moving_sum=sumIf(moving_count,speed_row_valid); queue_valid=countIf(queue_row_valid), queue_sum=arrayFold((a,x)->a+x.2,arraySort(groupArrayIf(tuple(due_us,toFloat64(ifNull(queue_value_m,0))),queue_row_valid)),toFloat64(0)), queue_max=maxIf(ifNull(queue_value_m,0),queue_row_valid), sorted_queue=arraySort(groupArrayIf(queue_value_m,queue_row_valid)); occupancy_valid=countIf(occupancy_row_valid), occupancy_sum=arrayFold((a,x)->a+x.2,arraySort(groupArrayIf(tuple(due_us,toFloat64(ifNull(occupancy_value_pct,0))),occupancy_row_valid)),toFloat64(0)); pressure_joint_valid=countIf(ratio_row_valid AND occupancy_row_valid).

The ClickHouse SQL expression for direction P95 is arrayElement(sorted_queue,intDiv(95*queue_valid+99,100)); intDiv yields the one-based nearest-rank position. Denominators and statuses follow section 7.3. SQL computes direction outputs and stores only temporary direction sufficient statistics. Then separate SQL SELECTs over that same temporary direction relation compute intersection and network rows. No SELECT rereads persistent facts or members; no repeated CTE is relied on for snapshot behavior. For additive metrics sum constituent numerators, denominators, expected counts and valid counts, then apply the same status rules. Higher-grain queue P95 is max(direction P95) only when every constituent direction is complete; ties sort by intersection_id,direction_id. Network values are computed directly from direction statistics, not rounded intersection presentation rows. Occupancy remains direction-only.

The temporary join relation projects fact fields with stable names before aggregation. Its row is the expected slot plus at most one accepted fact, as made exact by the preceding verifier:

    INSERT INTO tmp_window_rows
    SELECT
        e.verified_input_id, e.intersection_id, e.direction_id, e.due_us, e.slot_state,
        e.claim_eligible, e.queue_eligible, e.occupancy_eligible,
        f.fact_found,
        f.fact_vehicle_count AS vehicle_count,
        f.fact_stopped_count AS stopped_count,
        f.fact_moving_speed_kmh AS moving_speed_kmh,
        f.fact_queue_value_m AS queue_value_m,
        f.fact_occupancy_value_pct AS occupancy_value_pct
    FROM tmp_expected_slot AS e
    LEFT JOIN tmp_member_fact_snapshot AS f
     ON f.namespace=e.namespace
     AND f.verified_input_id=e.verified_input_id
     AND f.event_id=e.event_id
     AND f.event_revision=e.event_revision
     AND f.due_us=e.due_us
     AND f.intersection_id=e.intersection_id
     AND f.direction_id=e.direction_id
     AND f.fact_version_id=e.fact_version_id
     AND f.fact_found=1;

Build ratio_row_valid, speed_row_valid and other predicates in the aggregate SELECT from the named columns in tmp_window_rows. This relation has exactly one row per expected lattice cell; conflicted candidate rows are retained only in the raw temporary snapshot for integrity verification and have no selected event/fact ID in the lattice.

Pressure uses direction sufficient statistics and the complete rules in section 7.4. Compute intersection/network Pressure from those direction results. Finally return exactly the manifest-derived key set, at most 23 rows. Python checks output keys, row count, status/count coherence and canonical payload shape; it does not perform KPI arithmetic or grain rollups. The Python implementation is only an independent oracle.

### 7.7 Numeric and version contract

Business semantic correctness is invariant across v1/v2: same formulas, integer counts, slot denominators, eligibility, NULL/status rules, exact nearest-rank queue P95, Pressure thresholds and lexical ties. V2 does not promise byte equality with Python-v1 for Float64 fields; the new computation version defines its representation. The payload schema and public KPI meanings stay unchanged. Within one sealed v2 obligation, output bytes and hashes MUST be identical on retries and replay. Any algorithm change that could alter output uses a new computation_version and cannot reroute an existing obligation.

Integer counts and sums use UInt64 only after nullable and range checks. Validate stopped_count <= vehicle_count before subtraction; cast both operands to Int64 first. Define moving_count as toUInt64(greatest(toInt64(ifNull(vehicle_count,0))-toInt64(ifNull(stopped_count,0)),toInt64(0))). Never subtract UInt32 values directly. For weighted speed, form the product only under speed_row_valid and use moving_count=0 otherwise. NULL is filtered by the explicit valid predicate; measured zero remains a valid numeric value. Nonfinite values and out-of-range normalized values block the seal.

Do not use parallel sum/sumKahan as a byte-determinism guarantee. For clickhouse_gold_v1, aggregate each bounded group as canonical (stable_key, Float64) pairs, sort by stable_key, and reduce in that fixed order with a sequential Float64 fold; stable keys are due_us for a direction, then (intersection_id,direction_id) for higher-grain rolls. Use identical fold order on every retry, max_threads=1 and a pinned ClickHouse function/version. The product speed×moving_count is rounded once as Float64 before the ordered fold, then divided once by exact UInt64 moving_count. Queue and occupancy Float64 sums use the same ordered fold. Pressure SQL uses the pinned Decimal(28) half-even semantics and no pre-classification rounding. If the deployed ClickHouse cannot implement and pass this deterministic reducer, P2 is BLOCKED; do not silently fall back to Python for general KPIs.

Pressure mode is selected before creating the v2 obligation. V1 stores NULL. V2 stores sql_decimal_v1, python_decimal_v1, or disabled_v1; disabled_v1 is the deterministic representation when Pressure is off. The SQLite CHECK constraint binds v1 to NULL and v2 to one of those values. The same value is included in sealed_input_hash and the ClickHouse manifest; materialization, window selection and SQL routing reject any mismatch. SQL mode computes Pressure in ClickHouse. Python mode computes Pressure once from SQL sufficient statistics. disabled_v1 emits no Pressure fields. Retries and replays use the stored mode only; result identity inherits it through obligation ID.

Canonical output uses the existing JCS payload codec and SHA-256 result/manifest hashes. V1 bytes remain byte-for-byte intact; v2 is byte-deterministic within its pinned computation version, not required to match v1's Float64 low bits. Reject NaN, infinity, negative zero at ingress by normalizing negative zero to positive zero, empty aggregate output as NULL, and zero denominator as NULL/NOT_APPLICABLE. Oracle acceptance compares integer fields/statuses exactly, P95 and selected ties exactly, and v2 Float64 output exactly to a pinned deterministic SQL fixture generated by the approved v2 reducer; separately compare formula results to v1 using explicit absolute/relative error bounds recorded in the test specification, never to hide a formula/status error. Cancellation vectors, NULL/zero, empty groups, zero denominators, nonfinite input, extrema, negative zero, precision boundaries and Pressure threshold ties are mandatory.

### 7.8 Session lifecycle and threat model

Existing dependency de/requirements.txt declares clickhouse-connect>=0.8.0. Existing GoldSettings supplies host/port/user/password, TLS flag and timeouts; existing isolated client construction uses clickhouse_connect.get_client with connect_timeout, send_receive_timeout and query_retries=0. The existing ClickHouse adapter accepts a caller-owned client, but current code/tests do not prove temporary-table session continuity. Treat that capability as unverified.

P1 adds a small context-managed computation-session adapter in de/gold_runtime/business_clickhouse.py. It creates a fresh client per computation using the configured connection settings, a unique non-secret session_id, query_retries=0 and bounded connect/send/receive/query/memory/row limits. The client is owned by one computation and is never shared with concurrent work. All CREATE/INSERT/validation/aggregate/DROP calls use that same client and session ID. Create uniquely named temporary tables per computation; on success/failure DROP them best-effort, then close the client. Session expiry, server restart or any query reporting missing temporary state invalidates the entire snapshot; close and restart from capture plus SQL integrity validation. Never reconnect midway and continue against persistent tables.

Before enabling v2, P1 runs a physical integration probe with the exact deployed server/client versions: create a temporary table, insert/query it across separate client calls, verify isolation from a second client/session, run concurrent isolated sessions, force client/session loss and prove retry rebuilds, and enforce query timeout, max_memory_usage and 51,000-member/byte caps. Pin the tested clickhouse-connect version in the dependency manifest; a version range alone is not acceptance evidence. If session semantics, settings or limits differ, fail closed and make only the adapter/dependency change needed before P2.

Supported threat model: ordinary pipeline retries/crashes, concurrent application requests, duplicate inserts, stale generations and metadata changes. These are controlled by the SQLite instance/materialization lease, immutable IDs, append-only grants, exact membership validation and SQLite fences. Runtime credentials for materialization have SELECT/INSERT only on verified-input tables; computation credentials are SELECT-only; neither has UPDATE, DELETE, ALTER, DROP or table-ownership rights. Only a separate migration principal may create schema. SQLite seals/ledger are writable only through the existing isolated runtime. No database writer may append to a completed obligation's manifest/member set.

This model protects against supported application behavior and accidental duplicate delivery; it does not claim protection from a privileged ClickHouse administrator, disk-level corruption or storage hardware failure. A stored hash cannot prove physical metric columns remain unchanged. On detected corruption, permission drift or suspected privileged mutation, quarantine the affected fact versions and dependent manifests, pause affected v2 work, restore verified values from canonical Silver/source using the Stage B materialization readback, and resume only after physical attestation. Do not claim per-window hash checks detect value tampering. Full-row verification occurs once at fact materialization; repeat it only for quarantined/repair candidates, not for every overlapping window.
## 8. Runtime and publication transitions

Only the existing Business runtime, SQLite store and publisher coordinate durable work. The materialization ledger records physical input progress; it does not create an independent finality or publication state machine.

| Durable boundary / failure | Owner and durable evidence | Recovery |
|---|---|---|
| Work selected, before seal | Existing SQLite reservation and lease | Resume or release using existing reservation recovery; no v2 identity yet. |
| After SQLite v2 seal, before fact materialization | IsolatedBusinessStore obligation with identity_version=2 and sealed_input_hash | Resume the exact obligation and verified_input_id from the durable seal. Never recompute a different seal under the same ID. |
| During partial FACT inserts | business_materialization PENDING/WRITING plus SQLite lease; immutable physical fact rows | Reacquire claim after lease expiry, read every exact ID, verify canonical fields. Insert only absent expected facts. Exact duplicate or conflict blocks; do not delete/overwrite. |
| Facts complete, before manifest/member completion | Per-object ledger rows; manifest/member identities derive from seal | Resume remaining manifest/member writes, reconcile exact physical readback and mark VERIFIED only after all expected objects pass. |
| After all inputs VERIFIED, before snapshot | Terminal materialization ledger | Capture the session snapshot from the same verified_input_id. |
| During temporary snapshot or SQL aggregation | No durable SQL result state | Discard failed session, recapture and revalidate the same sealed input; deterministic retry uses same identity. |
| SQL result returned, before SQLite save | Existing obligation has no result or has its unique result row | Revalidate the bounded output and call existing idempotent result-save transaction. If result already exists, compare exact bytes/hash and continue it; do not allocate another revision. |
| After SQLite save, before Gold write | business_result and business_publication PENDING | Existing publisher claims and writes the same immutable result ID/manifest. |
| During ambiguous Gold INSERT | Existing publication claim and immutable ClickHouse rows | Existing exact physical readback/manifest reconciliation decides whether write completed. Never issue a replacement result ID to hide ambiguity. |
| After physical Gold verification, before scope CAS | business_publication_verification plus saved epoch/claim | Recheck current Core generation/work, metadata cursor, obligation eligibility, claim token and scope epoch. CAS only if all match; otherwise mark/supersede under existing protocol. |
| After effective pointer CAS | business_scope.result_id and epoch | Existing Gold Reader resolves this exact result and verifies its immutable Gold rows. SQL input tables never answer serving requests. |
| New generation or metadata invalidation at any boundary | Existing generation fence/metadata dirty state | Clear effective pointer/increment epoch and supersede lower generation as current SQLite trigger/protocol specifies. A verified fact remains immutable; new work gets a new seal/manifest/obligation as required. |

Order is Verify current source and measurements → qualify complete window → seal v2 identity in SQLite → materialize and attest immutable input → capture/validate temporary snapshot → compute SQL Gold rows → validate result → save under existing obligation/revision rules → publish immutable Gold and exact-read-back → SQLite scope-pointer CAS → existing Gold Reader. No phase may publish directly from the SQL response. Legacy v1 obligations and published bytes remain on Python-v1 recovery/reader logic.

Rollback is forward-compatible and publication-safe, not a schema downgrade: stop creating v2 obligations; finish or pause v2 rows with their recorded computation version; continue serving the last verified SQLite pointer; preserve v2 ledger/facts and all v1 rows. Resume the same v2 identity with SQL after repair. Never reroute a v2 obligation to Python, lower a revision, restore a pre-v3 backup after v3 writes, or alter a legacy result payload.

## 9. P1–P4 implementation roadmap

New internal interfaces below are proposals for this implementation and do not change public API contracts. Names can follow existing local conventions, but the ownership and inputs/outputs are fixed.

### P1 — Verified analytical input and identity

**Files**

- Create de/migrations/009_create_gold_verified_analytics_v1.sql with exactly the three persistent ClickHouse tables in section 5.
- Extend de/gold_runtime/business_materialization.py to derive fact, manifest and member canonical documents from the verified SQLite seal and perform append-only insert/reconcile/readback.
- Extend de/gold_runtime/business_clickhouse.py for narrowly scoped input-table DDL/insert/select operations and session setup; Gold output publication semantics remain unchanged.
- Extend de/gold_runtime/business_state.py with the materialization ledger, identity-version columns and isolated schema 2→3 rebuild.
- Extend de/gold_runtime/checkpoint_store.py with isolated-only accepted schema versions; production GoldCoreStore remains at schema 1.
- Extend de/gold_runtime/business_reader.py to dispatch identity v1 and v2 and verify their result IDs without changing DTOs. Keep v1 derivation byte-for-byte.
- Add focused tests in de/tests/gold_runtime/test_stage_a_business_state.py, de/tests/gold_runtime/test_stage_a_runtime.py, de/tests/gold_runtime/test_stage_a_business_clickhouse.py, plus a new test_stage_a_verified_materialization.py if the existing files cannot isolate the new cases.

**New internal contracts**

- materialize_verified_input(sealed_obligation) returns the immutable verified_input_id only after all expected facts, members and one manifest have passed exact readback; otherwise it returns a stable blocked/retry classification.
- capture_verified_snapshot(verified_input_id, clickhouse_session) returns only a session handle after snapshot validation against the SQLite seal. It must not return unverified row data as trusted.
- Identity-v2 construction takes the fully ordered sealed attestation list and computation_version before inserting the obligation. The public API and existing result codec remain unchanged.

**Order, dependencies and PASS evidence**

1. Add ClickHouse schema and schema/privilege tests; verify MergeTree keys and absence of persistent mutation privileges.
2. Add canonical object builders and vectors for NULL, zero, integer/float normalization, measurement correction, mixed methods and overlapping windows.
3. Add identity-v2 constructors and schema migration. Test v1 identity/bytes unchanged, v1/v2 same-scope coexistence, indexes, FK chain, scope pointer/epoch, generation trigger, interruption after v1→v2 and before/after v2→v3, backup, rollback on injected mismatch and restart.
4. Add idempotent materialization ledger and lease recovery. Inject crash before INSERT, after ambiguous INSERT, after readback, and stale lease.
5. Add exact materializer readback and snapshot verifier; test a metric changed with unchanged fact ID/hash, hash changed without value change, exact duplicate, conflicting duplicate, missing fact, extra member, wrong manifest, wrong measurement revision, NULL/zero confusion and 51,001-row overflow.

PASS requires every sealed expected reference to be physically attested, a repeated run to be idempotent, all migration invariants to hold, legacy v1 result bytes/pointers unchanged, and every corruption/mismatch to fail closed with no mutation of old data. P1 does not depend on P2 SQL arithmetic or P3 publication changes. It is independently testable using local ClickHouse and isolated SQLite.

### P2 — ClickHouse Gold SQL computation

**Files**

- Create de/gold_runtime/business_sql.py for temporary snapshot schema, one snapshot capture protocol, SQL aggregation statements and bounded typed result decoding.
- Extend de/gold_runtime/business_clickhouse.py only for the session-scoped ClickHouse primitives needed by business_sql.py.
- Extend de/gold_runtime/business_materialization.py only to hand the exact durable seal and verified input identity to the SQL adapter.
- Add focused tests in de/tests/gold_runtime/test_stage_a_business_clickhouse.py and a new de/tests/gold_runtime/test_stage_a_business_sql.py.
- Reuse de/gold/business.py and de/gold/pressure.py as independent numerical oracles; do not modify their accepted definitions to make SQL pass.

**Order, dependencies and PASS evidence**

1. Require P1 schema, ledger and snapshot validation to pass.
2. Implement SQL over temporary relations only; derive expected slots, directions, intersections and output keys from the manifest.
3. Implement metric-specific sufficient statistics and three-grain rows; add exact P95 and deterministic tie selection.
4. Implement full SQL Pressure with Decimal precision/rounding. If the specified parity cannot be achieved, choose the single manifest/identity-pinned narrow Python Pressure fallback from section 7.4 before enabling v2; never use both modes on one obligation.
5. Compare complete rows and canonical bytes with the Python fixture oracle for both durations, all grains, partial/missing/conflict/invalid/zero/empty cases, mixed methods, measurement corrections and max topology. Add randomized deterministic bounded vectors only when stored fixtures lack cases; no benchmarks.
6. Reject physical-value/hash mutations at initial materialization or explicit re-attestation. At window selection inject missing/extra/duplicate/conflicting references, session loss and concurrent retry. Privileged post-verification value mutation with unchanged identity/hash is outside ordinary per-window detection; quarantine dependent work and re-attest before reuse.
7. Verify no data is aggregated from persistent tables after the snapshot is validated and SQL returns no more than 23 KPI rows.

PASS requires exact output key/status/count parity and the existing canonical numeric contract; threshold-boundary Pressure parity; one selected snapshot population; deterministic retries; and rejection of all integrity mutations. No general KPI calculation returns to Python.

### P3 — Gold runtime and publication integration

**Files**

- Extend de/gold_runtime/stage_a.py and de/gold_runtime/processor.py at the current sealed-obligation execution point to dispatch identity v1 to the existing Python handler and identity v2 to business_sql.py.
- Extend de/gold_runtime/business_state.py only for v2 result idempotency and existing publication eligibility/CAS integration already specified in P1.
- Reuse de/gold_runtime/business_publication.py for immutable output write, exact readback and manifest; do not add another publisher.
- Extend de/gold_runtime/business_reader.py for version-aware result verification while preserving public DTOs.
- Add to de/tests/gold_runtime/test_stage_a_runtime.py, de/tests/gold_runtime/test_processor_replay.py and existing publication tests.

**Order, dependencies and PASS evidence**

1. Require P1 and P2 acceptance.
2. Add a version-pinned router. v1 dispatch and output remain byte-compatible. v2 dispatch always uses clickhouse_gold_v1 and cannot fall back to Python.
3. Validate SQL rows against sealed topology and the existing payload schema before saving.
4. Save exactly one result ID per obligation and next SQLite revision per scope. Exercise concurrent/stale generation, metadata invalidation and CAS rejection.
5. Reuse publisher state transitions for write/readback/manifest; exercise ambiguous write recovery and process restart at every boundary in section 8.
6. Roll back by pausing v2 creation and resuming the same v2 identity, while the last effective pointer remains readable.

PASS requires one SQLite authority and one effective pointer per scope; no result-byte mutation; correct revision monotonicity; exact immutable Gold readback; version-aware restart/replay; and unchanged v1 and public response behavior.

### P4 — Gold Reader and functional acceptance

**Files**

- Extend de/gold_runtime/business_reader.py and existing Gold serving registry/selector only if identity-v2 lookup requires an internal selector change. No response field, route, Spring interface, FastAPI contract or shared V1 contract changes.
- Extend de/tests/gold_serving/test_physical.py, test_api.py, test_contracts.py, test_authority_faults.py and relevant Stage A runtime/source-lineage tests.
- Update the existing Phase 4B Stage B acceptance matrix/report with real test and physical ClickHouse evidence. Do not replace earlier evidence; identify reused unchanged 199 Python PASS and 21 Spring PASS separately from new SQL acceptance.

**Order, dependencies and PASS evidence**

1. Require P1–P3 passes and a clean restart with both v1 and v2 obligations present.
2. Verify physical Gold rows and manifest exactly match SQL-computed rows and saved SQLite result.
3. Exercise 60s and 300s, direction/intersection/network grains, all five current intersections and topology-derived counts, invalid/missing/conflict/unavailable/measured-zero/terminal-partial paths, source lineage, correction, generation change, metadata invalidation, replay and restart.
4. Verify FastAPI → Spring contract compatibility with the existing public DTOs and preserved API tests; no Realtime component is started or modified.
5. Verify serving reads only the exact SQLite effective pointer and detects missing, duplicate, stale or mutated Gold rows.
6. Record schema migration, query session/snapshot, result IDs, Gold readback and acceptance outcomes without recording credentials or raw secrets.

PASS requires exact physical/SQLite/API agreement for both windows and all grains, unchanged public contract, legacy v1 serving, restart/replay correctness, fault rejection and Realtime isolation. If any physical row or acceptance criterion is unavailable, mark it BLOCKED; do not infer PASS from unit tests or old Stage B evidence.

## 10. Mandatory consistency resolution

The following statements are normative together and resolve the remaining cross-section ambiguities:

1. A fact is reusable normalized event/measurement content. Definition, duration, due tick, expected population, conflict/coverage decision and metric eligibility are window inputs. Definition changes alter the manifest/seal and verified_input_id, not an otherwise identical fact ID.
2. A measurement correction changes event measurement provenance/content and therefore fact_version_id. A method set can make one window's member ineligible while the same fact remains eligible in another window; no fact mutation records that decision.
3. Python canonical readback attests every physical fact value at first materialization. Each window reuses those immutable attestations and SQL validates exact member/hash references and cardinality in one session snapshot. Aggregation reads that same snapshot. Python/SQLite recheck currentness before SQL, during save, before CAS and in Reader fencing. Snapshot loss means recapture and revalidate membership; it does not require re-transferring every metric row. Stored hashes alone do not detect privileged post-attestation metric tampering.
4. Persistent ClickHouse input is immutable and append-only. Repeated identical rows and conflicting rows both fail closed. SQLite ledger VERIFIED is terminal; no legitimate writer appends to a completed verified_input_id. An unexpected append is detected by snapshot multiset/cardinality comparison.
5. SQLite identity v1 and payload bytes are preserved. V1 routes only to Python compatibility. V2 includes computation_version and sealed_input_hash, uses the same SQLite scope/pointer/revision authority, and routes only to its pinned computation mode.
6. Gold result ID/revision and scope pointer are allocated by existing SQLite logic after the bounded SQL output validates. SQL never decides that a result is current or publishable. Physical Gold is immutable and serving continues to verify the exact effective pointer.
7. Pressure is either full SQL with Python Decimal parity or the one pinned bounded Python Pressure policy over SQL sufficient statistics. The fallback completes Pressure in Python and does not make a second SQL call. No general KPI or three-grain aggregation is moved back to Python.
8. P1 proves schema, identity, materialization and corruption detection without SQL KPI output. P2 consumes only accepted P1 inputs. P3 changes routing/publication only after P2. P4 validates serving/API and physical acceptance after P3. No earlier phase depends on unfinished later-phase behavior.

Before implementation is declared complete, the acceptance matrix must distinguish test evidence from physical deployment evidence. Record each criterion as PASS only with its named artifact and result; use BLOCKED when a required server, migration run, physical row readback or API exercise was not performed.

| Criterion | Required evidence | PASS rule |
|---|---|---|
| Input schema/materialization | Applied migration ID, three ClickHouse schemas, SQLite v3 schema, exact readback ledger | All schema/version and corruption tests pass; legacy rows/pointers preserved |
| Fact reuse/window decisions | 60s and 300s reference same fact ID with separate manifests and masks | Same fact counted once per seal; distinct eligibility and status reproduced |
| SQL KPI computation | Fixture/oracle comparison report with both durations and all grains | Exact expected keys, counts, statuses, formulas and canonical numbers |
| Pressure | Oracle vectors at thresholds and all coverage/method/empty cases | Pinned SQL or fallback mode matches the Decimal oracle |
| Publication/recovery | Restart/fault matrix, immutable Gold readback, SQLite CAS evidence | One effective pointer; replay never changes result bytes or revision order |
| Reader/API | Gold Reader physical verification and FastAPI/Spring contract test report | Existing external DTOs and contracts remain unchanged |
| Scope isolation | Changed-file audit and component inventory | No Realtime/shared-contract change and no unrelated source modification |

## 11. Scope and execution exclusions

This document is the implementation plan, not evidence that P1–P4 have run. No source code, API contract, migration, database, test file, benchmark, profile, Realtime component or Git history is changed by this plan-finalization task. Implementation must stop before serving v2 if a schema migration invariant, exact snapshot verification, numerical oracle comparison, legacy compatibility check or publication CAS check fails. Do not start Stage C, change KPI definitions, commit or push as part of this work.
