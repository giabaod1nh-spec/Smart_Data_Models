# Query, refresh, cache and pagination contract

Status: `PROPOSED_FOR_STAGE_B`. Existing per-result read behavior and limits are `VERIFIED_IN_SOURCE` in [audit](source-audit.md). Numeric defaults below are admission/measurement candidates, not measured performance SLAs.

## Four different clocks

SUMO observation cadence is the verified schedule (the retained source samples at one simulation-second cadence). Window duration is 60 or 300 **simulation seconds**. Gold publication occurs later in wall time after proof, materialization and verification. Dashboard polling is a **wall-clock** request cadence, initially 10 seconds while visible and following. None implies another; a paused source may publish after draining, and an ended run can still receive a correction. Do not derive freshness from Realtime's two-second policy.

## Complete selection before any physical page

Implement a new Gold-owned `plan_selection` / `query_overview` interface in `de/gold_runtime/business_reader.py` or a focused Gold query module imported by it. Private names in existing Reader are reusable internals, not a stable HTTP port. Preserve `windows()`'s existing 12-window guard for its callers.

1. Resolve configured run authority; verify file/runtime/run/namespace/target identities. Validate selector and finite budgets.
2. In one short SQLite read snapshot resolve FOLLOW_LATEST or exact HISTORICAL selected start, analysis range, participant topology, lifecycle, each expected window's current generation/proof/hold state, scope result pointer (including NULL), epoch and effective result headers. Include exact selected predecessor at `selectedStart-duration` if inside run; never choose the nearest available earlier result. Union/deduplicate range + selected + predecessor: at most **122 distinct windows**.
3. Snapshot payload/manifests only for required effective results, bounded by existing 32 KiB per result/manifest. Close SQLite. Store ordered expected starts and explicit gap reasons, not just available physical results. Both metadata cursor identities and all relevant scope epochs/generations are part of the plan. Snapshot no unrelated run data.
4. Fetch exact result IDs in batches of ≤12. Verify per-result canonical hashes, identities, key sets, bytes, duplicate cap and all three grains. Derive the whole Overview in Gold: four cards/ranking from selected; full-range heatmap/trends/persistence from range; selected deltas from exact predecessor. No physical page is individually declared current yet.
5. Open a new short SQLite snapshot and reproduce the entire metadata fence, including latest selector if Follow mode. If unchanged, commit an immutable bounded response session in memory. If changed, discard **all** derived data and retry whole unconditioned request once if deadline remains. Conditioned tokens/cursors return 409 immediately. Authority loss fails closed, even if bytes were previously verified.
6. Return a slice (≤12 analysis windows) with the same selected cards/ranking/full-range summary and a signed token. Subsequent slices are from this already verified session, with whole-plan revalidation after copying/slicing data and before response. No new selection is silently joined onto an existing session.

There is no transaction across CH I/O or pages, no independent Spring ledger, and no cache-based alternative authority. Different windows may have different revision numbers legitimately; equality of revision numbers is not the consistency criterion. Exact `(window, generation, resultId, scopeEpoch, manifestHash)` plus selector/gap/lifecycle identities are.

## Publication metadata without physical reads

Add a Gold `publication_snapshot(selector)` method, not an HTTP-layer rewrite of SQL. It uses the same effective-selection predicates as full reads but selects **headers only**: no `payload`, `row_manifest` or CH query. Bound to 120 analysis windows + selected/predecessor. Hash sorted headers for all relevant scopes, including cleared NULL pointers, result/revision/generation/work state, hold reason, both SCHEDULE/MEASUREMENT cursors, schedule/participants, cutoff/lifecycle and runtime/registry identity.

For latest, determine highest currently effective published start and highest formerly published superseded start. Preserve Reader's no-silent-fallback rule: a newer invalidated latest produces selected `REPROCESSING`, not an older card. First-ever staged/future windows do not replace a valid published latest; their source/processing horizon is separate metadata. A metadata token must change on same-window revision replacement, pointer clearing, lifecycle/gap-state change and any relevant earlier analysis-window correction, even if latest end stays fixed.

Gap-detail classification may require `applied_window_coverage` during a full plan, but unchanged metadata polling must not traverse every slot, physical payload or metric. Hash the small schedule/cursor/state inputs that drive that classification. If they change, return a changed token and let the on-demand full query classify gaps. Expose metadata-only availability as header-derived, never as physical manifest verification.

For HISTORICAL, `publicationToken` covers only its resolved analysis/selected/predecessor scope. A newer publication outside that scope updates separate `latest` metadata but does not invalidate pinned historical data. For FOLLOW_LATEST, latest selector identity is included; new latest invalidates old cursor/selection. Registry change or file/runtime identity change invalidates all affected sessions. Header status cache cannot authorize a data response.

## Range and cursor bounds

| Limit | Initial choice |
|---|---|
| Analysis windows per session | 1–120; separate from 12-window primitive/batch cap |
| Physical result IDs per batch | ≤12; no unbounded IN list |
| Analysis windows per response page | Default/max 12; includes gaps in page count |
| Extra selected/predecessor windows | ≤2, deduplicated; not rendered as added range cells |
| Catalog entries / page | Registry max 32; default page 10/max 25; sorted keyset |
| Encoded verified response-session size | ≤8 MiB each, two entries/16 MiB total, TTL 60s, LRU eviction |
| Encoded response page | ≤512 KiB; fail typed `QUERY_BUDGET_EXCEEDED`, never truncate rows/cells |
| Transient decoded allocation | Target cap 64 MiB/data request, max two requests; record actual RSS, stop admission if unsafe |

Cache stores encoded immutable verified session data and bounded headers; do not keep unaccounted decoded copies or full raw event sets. Hard byte guards apply before cache insertion; serialized bytes are not an estimate of Python RSS, so B-05 must measure amplification and tune downward as needed. No cache is stored in a database or on disk. If even an unpaged small response cannot be admitted under byte cap, return 422, not an incomplete `OK` object.

Relative ranges are simulation-time presets ending at resolved selected end on initial HISTORICAL selection or latest published end in FOLLOW_LATEST: Last 5m/15m/30m. Clamp start to first full aligned run window. Range can include missing expected windows. CUSTOM requires exact aligned from/to. FULL_RUN starts at first full aligned run window, ends at resolved anchor, and is supported only when ≤120 windows; otherwise 422 `RANGE_TOO_LARGE` with maxWindows and narrowing guidance. Larger full-run browsing is `DEFERRED`, not achieved by removing caps or chaining incompatible sessions.

Tokens are opaque authenticated handles. Selection session contains random ID, service-instance ID, registry generation, canonical selector, resolved analysis range, full fence, selected/predecessor identities, definition/applicability identity, expiry and authorized caller scope. Cursor binds session ID, page offset/page size, selection fingerprint, instance and expiry with HMAC. Never encode paths/credentials/database names. Unknown/forged cursor → 400; expired/evicted/restarted known session → 410; current authority mismatch → 409 `STALE_CURSOR`; store unavailable → 503, not 410. Reject mismatching selector/token combinations. Spring forwards tokens without interpreting Gold epochs.

Page one already contains full-range persistence computed from the full bounded plan, even though only its first 12 chart windows are included. `analysis.pageComplete` says whether all chart pages have been obtained; `summaryScope` explicitly describes the full range. Stage C must not show a page subset as a full heatmap/trend range. It may assemble background pages under the same token, max one page fetch at a time, then revalidate metadata and publish the complete group. A mid-assembly 409 discards the entire assembled group. If a user stops page loading, label the visible subrange/loaded count explicitly.

Selected ranking `pressureDelta` always uses selected/predecessor. `currentHighStreak` is a **range-bounded prefix ending at selected** when selected is in the analysis range; it reports its start, valid coverage and `lowerBound=true` if it reaches the range boundary without proving a prior non-high/run-start. Selected outside range gets null `OUTSIDE_ANALYSIS_RANGE` for streak, while cards/rank/deltas remain valid. It is not a promise of an unbounded full-run streak. Persistence summary longest/current-at-range-end is a separate range statistic. This avoids an unbounded hidden history read.

## Delta and context rules

Gold, not Spring/React, supplies deltas. Compatibility requires same run/generation/topology/manifest, duration, adjacent boundaries, definition set and applicable metric/Pressure digest, source semantics/method scope, coverage policy and population. Scenario/control evidence must be known and compatible at the relevant scope. Network comparison uses the complete intersection context vector; an intersection uses its own context; a direction inherits the verified intersection context plus method identity.

Here generation means **runGeneration**. Core per-window generations and business revisions can legitimately differ between adjacent corrected windows; they must each match their own current authority, not each other. Do not suppress an otherwise compatible adjacent comparison solely because one window was recomputed. Definition/source/population/context compatibility and current-effective lineage are the relevant checks.

Current stored context has sampled label counts, not exact intervention timing. Mark known single-label complete windows compatible if labels match and context observation coverage is complete. Mixed labels, incomplete/unknown context or changed labels suppress comparisons; do not infer chronology from identical mixed label sets/counts. Counts vary with duration/coverage, so they prove completeness, not arbitrary equality across unlike populations. No context is fabricated for network rows: derive a signature from the verified intersection context vector in the same selected result.

Attach identity/context fields to **every** trend point, including null/gap points, with explicit known/unknown state. `compare_adjacent` must require known fields instead of treating `None==None` as compatibility. Absolute delta is current−previous; speed km/h, queue metres, high count intersections, pressure points, stopped ratio **percentage points**. Relative percent uses previous nonzero value only; a valid zero baseline has valid absolute delta and null relative with `ZERO_BASELINE`. Missing/incompatible predecessor gives null changes with reason, never an older substitute. Persistence breaks at gaps, incompatible definitions/context and unqualified scores; report segments and withhold whole-range official share if required compatibility/coverage is incomplete.

## Refresh and request policy

| UI/event | Required behavior |
|---|---|
| First mount / explicit refresh | Fetch catalog as needed and full Overview immediately; no wait for poll |
| Run/duration/selected window/range change | Cancel obsolete client request; on-demand query with new complete key; discard late old responses |
| Visible FOLLOW_LATEST, run may publish/revise | One deduplicated metadata request every 10s; pause while prior poll in flight |
| Metadata token unchanged | Keep verified selection; zero full GoldReader/CH row reads |
| Relevant token changed | Invalidate entire old response group and fetch conditioned Overview against new token |
| HISTORICAL | No periodic full-data polling; revalidate on explicit refresh, resume/focus/reconnect, detail navigation or cursor request; stay on same start under revisions |
| Completed run | No continuous full-data polling; on-demand metadata revalidation; explicit Follow Latest can poll because revisions are still possible |
| Hidden/unmounted/logout | Stop interval and cancel obsolete fetch; no server background scanning |
| Dependency failure | Show unavailable/unverified stale UI if retained for display; never label it current. Bounded backoff below |

TanStack `staleTime` alone does not poll. Stage C needs explicit `refetchInterval`, `refetchIntervalInBackground:false`, mount/visibility gating, shared query keys and cancellation. Proposed metadata `staleTime=0`; data key includes run/duration/mode/selected/resolved range/token/page, `staleTime=60s`, `gcTime=5m`; every reuse that claims current must metadata-revalidate. Historical loaded bytes can remain on screen as last verified/as-of when offline, with stale label and no current-effective claim. Spring sends `Cache-Control: no-store` to prevent shared HTTP caches bypassing validation; application-level session caching remains explicitly fenced.

Use conditional metadata ETag/`If-None-Match`; authority is checked before 304. A 304 validates only publication metadata, not CH physical availability. Readiness is separate; data-page cache hits require bounded CH health access as described in serving architecture. HTTP clients never use a 304 as proof all physical rows still exist.

Client transient retries: at most two after initial attempt, delays 1s then 2s plus ≤20% jitter, within the same selection generation; no retry for 400/401/403/404/410/422/502 integrity. On 409 restart metadata+selection once; repeated churn shows reprocessing. On 429 honor bounded Retry-After. Persistent outage slows metadata polling 10→20→40→60s; successful request resets to 10s. No multiplying nested retries: Spring transport retry zero, CH driver query retries zero, Gold fence attempts maximum two total; clients own transport retry. No active viewers means no scheduled metadata/full reads; explicit ops readiness requests remain allowed.

## Query efficiency and measurement budget

Existing `read(result_id)` executes three table queries for each normal complete window, and `windows` reads every selected result even when only KPI needs one grain because the manifest covers the complete family. One 60s or 300s selected result therefore costs 23 rows/**3 queries**. Query-count calculations below assume all windows published and selected/predecessor already within range unless noted.

| Query | 60s windows / rows / current CH queries | 300s windows / rows / current CH queries | Proposed ≤12-ID batched queries |
|---|---|---|---|
| Selected only | 1 / 23 / 3 | 1 / 23 / 3 | 3; selected+predecessor = 46 rows, still 3 in one batch |
| 5m | 5 / 115 / 15 | 1 / 23 / 3 | 3 / 3 (extra predecessor may be needed) |
| 10m | 10 / 230 / 30 | 2 / 46 / 6 | 3 / 3 |
| 15m | 15 / 345 / 45, requires orchestration | 3 / 69 / 9 | 6 / 3 |
| 30m | 30 / 690 / 90, requires orchestration | 6 / 138 / 18 | 9 / 3 |
| Maximum bounded union | ≤122 / ≤2806 / ≤366 | Same window-count cap | ≤33 queries per complete attempt |

The retained run contains only ten 60s/two 300s windows; 15/30-minute rows above are capacity arithmetic, not retained physical evidence. Range gaps add timeline cells but no nonexistent physical rows. Additional independent selected/predecessor results increase unique result count U by at most two. Batched physical queries = `3*ceil(U/12)` for complete nonempty batches, at most double on an allowed full fence retry. Concurrent two cold requests can double query work and memory; dedup identical in-flight selectors to one session-producing task. Cursor hit does not reread all rows, only authority and bounded CH health probe; health query counts are recorded separately.

Add `read_many(result_ids)` in the existing physical adapter, preserving `read()` compatibility. Parameterize result IDs; select result_id/grain/key/hash/length/payload. Each grain query has ≤12 IDs, per-result limit 47 (e.g. deterministic `LIMIT 47 BY result_id`) and overall ≤564 rows. Global 1 MiB returned-byte guard per batch, ≤64 KiB duplicate payload bytes/result, existing 32 KiB canonical result limit, max_threads=1, query deadline. Count before dedup; >46 per result fails, all absent IDs fail manifest verification. Global overflow/error mode must throw rather than silently truncate. Partition/group by exact result ID and run the existing per-result verifier; no FINAL or merge-based dedup, arbitrary GROUP BY winner, aggregate metric SQL or revised schema. Verify behavior against installed ClickHouse before choosing final SQL syntax.

Initial admission/deadlines: two data tasks, two lightweight metadata tasks, no pending data queue (immediate 429 + Retry-After:1). Spring dedicated Gold connection pool ≤2; no unbounded pending acquire (≤100ms). Python metadata deadline 2s, full query 8s, Spring response deadline 10s, browser existing 15s. CH connect ≤0.5s, receive ≤2s and server execution ≤1s; SQLite busy wait ≤1s with overall checks. Worst-case batch latency can exhaust the overall deadline well before all 122 results; return 504 rather than promise completion or drop windows. B-05 measures normal retained and bounded synthetic behavior before final cap/deadline tuning. Deadline expiration never releases a still-running I/O worker's concurrency slot early.

Record request/endpoint/mode/duration/range-size/outcome, end-to-end and Gold latency, Gold invocation and physical query counts, rows/bytes, SQLite pin/revalidation time, attempts/stale events, pool/admission/cache state, RSS and host available memory, error codes and request correlation. Histograms/tags use bounded labels; run/result IDs go in structured logs, not unbounded metric labels. Capture p50/p95 only for the observed finite sample with sample count/config; no SLA inference. Do not benchmark ingestion or restart source producers for these measurements.
