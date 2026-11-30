# Stage C handover — historical Analytics frontend

## SB-ALIGN contract freeze (2026-11-30)

Primary cards, in order: Average Observed Vehicle Load (`observedLoad`, vehicles), Average Moving Speed (`movingSpeed`, km/h), Stopped Vehicle Ratio (`stoppedRatio`, %), Worst Approach P95 Queue (`queueP95`, m). `highPressureCount` remains an additional diagnostic/compatibility field; ranking, heatmap, persistence, trends and detail remain available.

Keep existing Gold formulas, 60s/300s finalized windows and all three grains. Require the entire expected direction-slot population for each metric. Measured empty may be zero; missing is null/unavailable. Moving speed weights moving vehicles only; the capture convention is speed <0.1 m/s stopped and >=0.1 m/s moving. Queue is an approach measurement with retained method/scope, not a proven full-link queue. Adjacent deltas require the exact predecessor and compatible definition/context; load absolute delta is vehicles, stopped ratio is percentage points, and zero-baseline relative delta is null.

`quality.status` describes requested-range publication coverage only: all expected windows published COMPLETE, some PARTIAL, none UNAVAILABLE. Selected/predecessor support windows and individual KPI/Pressure status do not change range quality. Physical verification failures fail closed. Empty Overview retains all KPI keys, null values and unavailable deltas, including observedLoad with vehicles units; it never fabricates zero.

`highShare = 100 * observedHigh / valid`, percentage [0,100], only for complete valid ranges with one known compatible definition/context. Otherwise null; expose actual expected/valid/observedHigh counts. Known context change is CONTEXT_CHANGED; mixed definitions INCOMPATIBLE_DEFINITION. Isolated development correction in existing v1 is owner-authorized. External compatibility not established; no production rollout authorized. Repository consumers are the API test, selection/helper tests, Stage A pressure test and retained verifier; no frontend consumer was found by repository search, which cannot establish the absence of external clients.

Persistence segments are maximal adjacent qualified HIGH windows, inclusive fromSec/exclusive toSec, status OBSERVED_HIGH_WINDOWS. Missing/reprocessing/invalid/non-HIGH windows break runs. No crossing unknown/mixed definition/context; local runs in incomplete ranges require all valid observations to share one known definition/context. leftCensored/rightCensored are true at range edges or adjacent unobserved gaps and false at observed non-HIGH boundaries. These describe classified window coverage, never exact continuous congestion onset or duration. Inactive/unavailable Pressure emits no persistence rows. React only formats returned values/statuses and never infers zero or reconstructs metrics.

Status: **STAGE B FUNCTIONAL ACCEPTANCE PASS — READY FOR STAGE C**. Final audit2026-11-30: real PostgreSQL ADMIN → Spring → persistent Python → GoldReader → retained SQLite/CH passes both durations/all retained windows, independent oracle/charts/lineage, public failure/recovery/cancellation/restart and finite memory cases. AllB-AC-01–25 PASS; see [acceptance](functional-acceptance-result.md) and [evidence](evidence-index.md). Stage C frontend implementation and production cutover remain separate and are not claimed complete.

## Endpoint and ownership boundary

All browser requests go to authenticated Spring `/api/analytics/v1`, with current ADMIN HttpSession and `withCredentials`. No browser call to Python/ClickHouse/SQLite/Orion/Projector for historical Analytics. Use GET `/runs`, `/runs/{runKey}`, `/publication`, `/overview`, `/intersections/{intersectionId}` and `/readiness` as defined in [API contract](api-contract.md). Old `/api/analytics/*` routes are preserved legacy APIs and must not be silently mixed into the new Overview.

`VERIFIED_IN_SOURCE`: current `frontend/src/pages/AnalyticsOverviewPage.tsx` uses Orion-backed `useIntersectionList` and `useRealtimeContextBootstrap`; `api/analyticsApi.ts`, `hooks/useAnalytics.ts`, `types/analytics.ts`, `transforms/analyticsTransforms.ts` implement the old run+scenario/mart contract. Those are Stage C change targets, read-only in this task and Stage B. Existing auth transport, status/card/chart primitives and query infrastructure can be reused; old DTOs/dedup/error classification cannot be blindly reused.

Historical discovery must work with **no active simulation or Realtime services**. Load catalog/topology from new run APIs. Do not show “start SUMO”, require a Realtime intersection list, borrow current-run identity, or require a global scenario to view retained history. Local scenario/control are returned context; no Control command or experiment-mode switch belongs in Overview.

## Selection state machine

1. Default duration60, Follow Latest, Last15m; require an explicit chosen catalog run. If no stored valid run is selected, show catalog selection rather than automatically interpreting hash order as newest. Empty catalog is a real empty state; inaccessible catalog is unavailable.
2. Run change cancels old requests, resets selected/range/token and loads new default selection. Keep duration only if supported. Never let late responses from a prior run overwrite current state.
3. Follow Latest uses **effective publication metadata**, not source time, Core completion or largest CH window. Header distinguishes source observed time, closed horizon, selected/latest published interval, lifecycle/finality, quality and service readiness. New latest selection is allowed only through new validated response group.
4. Previous/next/jump/cell/trend-click pins Historical at exact aligned window. Keep analysis range unchanged. A gap can be selected and has unavailable cards/status rather than jumping over it. Next does not reenable Follow; “Jump to Latest” does.
5. Historical is a pin to window identity, **not** permission to keep an invalidated old result. Same selected start remains pinned when its revision changes, reload same intended start, show reprocessing/null while unavailable. A publication elsewhere does not move the pin.
6. Duration change in Historical maps old start to containing new interval using `floor(start/newDuration)*newDuration`; request the actual 300s/60s stored result, including gap/processing. Follow mode resolves latest for new duration. Preserve custom range only if aligned/within caps; otherwise present an explicit user-visible adjusted range before querying, never quietly fabricate clipped aggregates.
7. Presets are simulation minutes. On first Historical request freeze returned relative bounds as CUSTOM. Selected outside range remains selected; show outside-range notice and marker/action to move range explicitly. Cards/ranking/delta still work; selected streak is null outside analysis range.

Window navigation is arithmetic/topology-aware over the bounded known timeline, not a huge dropdown of all IDs. FULL_RUN ≤120 windows is supported; larger run returns 422 and prompts narrower CUSTOM/zoom. Never truncate, downsample or average 60s metrics into 300s.

## Data structures and rendering

| UI output | API source and required behavior |
|---|---|
| Four KPI cards | `kpis.observedLoad`, `movingSpeed`, `stoppedRatio`, `queueP95` in that order; same `selected.publication`. Load displays vehicles and delta vehicles; highPressureCount is secondary and retains high IDs; speed km/h; stopped ratio % and absolute delta **pp**; worst queue metres + independent worst-queue direction. Format only. |
| Priority Ranking | `ranking.rows`; use server pressure rank/order, unknown rows/status preserved, separate worst-pressure vs worst-queue IDs. Diagnostic speed/stops/queue/occupancy are at worst-pressure direction. No client score/rank formula. |
| Pressure Heatmap | `heatmap` + `timeline`, one cell per archived intersection/expected window, use returned stored severity. Missing/N/A/reprocessing has distinct nonpressure pattern; never green-zero. Click pins exact start without changing range. |
| Historical Trends | Required per-intersection movingSpeed/stoppedRatio/observedLoad/queueP95 series, one unit per chart; compare intersection mode default speed, optional focus small multiples. Use window end for x position and `[start,end)` tooltip. Null/gap breaks line, no interpolation/smoothing. Network series is a different scope. |
| Bottleneck persistence | Full analysis-range summary from server; observed high/valid/expected, official share only when qualified, longest/current-at-range-end/first/peak with interval links. Selected ranking streak is bounded prefix to selected and can be lower bound, not the range-end/full-run streak. |
| Quality / publication | Run/generation/topology/manifest, definition/Pressure digest, coverage/metric reasons, window state, result/revision/epoch/fence, source lifecycle and last successful validation. Healthy service does not imply complete data. |
| P0 direction detail | Session-bound detail route using same token; exact archived direction list even for gaps; speed/stops/load/queue mean/P95/max/occupancy/Pressure and sampled context. Preserve parent run/window/range when navigating/back. |

Remove legacy map/Realtime-derived total/congestion/vehicle cards from the approved new four-card layout; preserve legacy view if still exposed under its own contract. No frontend arithmetic replacing Gold weighted speed/ratio/P95/Pressure/count, no dedup by “highest revision per intersection” across different windows. Format decimals/units and build chart arrays only; server supplies official deltas/rank/persistence/classification.

Observed context markers are window-level sampled changes; label their uncertain interval/evidence. Do not claim exact control-command effective time, causality at neighbors, full incident duration, unique vehicles or trip throughput from observed load.

## Polling, paging and cache

Current `useAnalytics` hooks have `staleTime`, `retry:false` and no interval; Stage C must add explicit metadata `refetchInterval` for the new view. Share one query key per complete selector and deduplicate across components.

- First load and selector changes: request immediately. One composite Overview query supplies cards/rank/first chart page and full-range summary.
- Visible Follow Latest: metadata every10s, no overlapping poll, background interval false. Compare metadata ETag and `publicationToken` separately: changed ETag with unchanged token updates progress/latest labels and causes **no physical Overview reload**; changed token invalidates the whole group and fetches conditioned Overview.
- Historical: no continuous full polling. Metadata revalidate on explicit refresh, resume/focus/reconnect and detail/page navigation. Preserve exact window through revisions. A later unrelated publication can update `latest` and ETag while the Historical token/data remain valid. Completed run normally on demand; explicit Follow may poll for corrections.
- Hidden/unmounted/logout: stop polls/cancel client fetches; backend has no scanning scheduler. No active viewers implies no dashboard-driven backend reads.
- Cache keys include run/duration/mode/selected/resolved range/publication/selection token/page. Proposed new metadata staleTime0, data60s, gcTime5m. Cached content cannot claim current unless authority has just revalidated.
- Pages are12 analysis windows maximum from a60s-lived bounded session. Fetch sequentially under one token, at most one page request at a time. Discard entire assembled group on409;410 restarts the same intended selector. Validate metadata after page assembly before presenting complete range.
- First page summary already covers full requested bounded range; show explicit loading/loaded extent for chart pages. Do not confuse `pageComplete` (last page reached) with all pages received. Missing windows count in page offsets and remain visible.

Pressure values and classifications are usable only when `definition.pressure.state="ACTIVE"` and the verified applicability evidence is present. For `INACTIVE` or `UNAVAILABLE`, show the returned reason and null calibration fields; withhold pressure-dependent score/severity/rank/persistence/high count while continuing independent qualified speed, stopped ratio and queue values. Never render frozen numeric constants from an inactive DTO as thresholds.

Use request generation/abort support so obsolete results cannot overwrite newer selection. Keep historical selection/range in URL or durable view state, with tokens transient; expired tokens must not prevent reopening an intended historical URL.

Use API-specific error code mapping. Current `classifyAnalyticsError` treats every404 as disabled; new404 may mean run/window/intersection missing. 401/403 retain shared auth/access-denied behavior. 409 reload same selection once/reprocessing;410 restart session;422 show narrowing/unsupported guidance or budget detail;429 obey Retry-After;503 unavailable;504 `QUERY_TIMEOUT`;502 integrity/configuration issue without zeros. Retry transient transport at most twice (1s/2s jitter), stop on permanent errors; metadata outage poll backoff10/20/40/60s. Spring/CH do not multiply transport retries.

If old data remains visible during outage, label “last verified/as-of”, mark not current and separate service failure from metric unavailable. Do not turn null into0, use previous available window, carry values across gaps or hide unknown participants. Metric N/A is a valid domain outcome; incompleteness is not a failed login or whole-service offline state.

## Stage C acceptance and deferred UI

Required Stage C checks: no Realtime request on historical entry; catalog and archived topology render with source services stopped; all four cards/ranking selected cell agree on publication; historical pin/outside-range and duration mapping; true visible-only metadata polling; unchanged token no full fetch; same-end correction invalidates all dependent panels; sequential pages reject stale revisions; gap/zero/N/A/unavailable/quality states distinct; stale responses ignored; secure P0 detail preserves context and independent argmax.

`DEFERRED`: P1 storage/sampled signal/exact context enhancements, Adaptive Experiments, trip completion/waiting/crossing, >120-window Full Run, production/cutover readiness and unmeasured performance promises. Existing helpers/old endpoints do not qualify these. Stage C receives the accepted isolated backend contract/evidence; cutover and frontend acceptance require their own work.

## Implemented configuration and startup

The real accepted stack ran existing PostgreSQL18.3, retained CH24.3.18.7, one Python process and Spring8081. PostgreSQL uses read-only driver/Hikari connections and Hibernate `validate`; an existing ADMIN row is prechecked, so acceptance performs no seeding. To repeat, verify approved memory reserve and use only that minimal stack. Keep source/materialization/Realtime/Control services disabled. Do not regenerate retained source or run writer migrations through serving. Docker is currently unavailable after the explicit pause; use recorded completed evidence rather than treating that later environment state as a failed historical test.

From the repository root, use the existing Python environment and install `de/gold_serving/requirements.txt`. For the retained approved example, `python -B -m scripts.configure_stage_b_retained --output .pytest_cache/stage-b-serving-<new-id>/registry.json` discovers the checkpoint through its allocation file, validates the isolation marker/runtime/manifest, and writes only a new private config. It refuses an existing output. For other runs an operator must supply independently verified entries conforming to `registry.py`; HTTP clients cannot choose paths, database or namespace. Registry changes require restarting the process and invalidate old sessions.

Set private environment values outside source control:

| Variable | Meaning |
|---|---|
| `GOLD_SERVING_REGISTRY_FILE` | Absolute path to the validated private JSON registry |
| `GOLD_SERVING_INTERNAL_TOKEN` | Shared printable ASCII bearer secret, 32–1024 characters; same value in Python and Spring |
| `GOLD_SERVING_CURSOR_KEY` | Separate private signing secret, at least32 bytes; never the bearer secret |
| `GOLD_SERVING_CH_USER`, `GOLD_SERVING_CH_PASSWORD` | Retained target's operator-provisioned SELECT-only account; these names are referenced by the example registry |
| `APP_GOLD_SERVING_ENABLED` | `true` only for the new Spring path; absent/false disables it independently of legacy Analytics |
| `APP_GOLD_SERVING_BASE_URL` | Optional Spring override; default `http://127.0.0.1:18095`, loopback HTTP only |

Provision the service account externally with direct SELECT on the three configured `gold_v1_*_window` tables. Readiness conservatively rejects broad database grants, write grants, role inheritance and grant options; it never creates users or tables. Actual24.3.18.7 grants/schema/read-only access passed with uniquely named temporary accounts, removed after each run. SQLite opens with `mode=ro` and `query_only`; registry/catalog are not a new publication ledger. Serving owns a bounded HTTP pool because installed clickhouse-connect1.6.0 coerces fractional constructor timeouts to zero; the public `pool_mgr` seam enforces0.5s connect/2s read on actual requests and cleans the pool on every creation/grant/read failure.

Run `python -B -m de.gold_serving.main` from the repository root. The launcher fixes bind127.0.0.1, port18095, workers1, no reload and startup reserve2,500,000,000B; physical data queries retain1GiB runtime floor. Configure Spring through standard `SPRING_DATASOURCE_URL`, `SPRING_DATASOURCE_USERNAME`, `SPRING_DATASOURCE_PASSWORD` and your existing ADMIN account, with `SERVER_PORT=8081` and `SERVER_ADDRESS=127.0.0.1`. Spring's unchanged generic default is8080; the acceptance runner explicitly chooses8081. With your Java21 JDK on JAVA_HOME/PATH, use the Maven wrapper and new feature flag, disabling legacy/Control flags. No Spring YAML/POM/shared security defaults changed. See [portable setup](portable-setup.md) and [safe environment example](../../../../server/.env.stage-b.example) for a fresh clone/own database.

Internal endpoints under `/internal/gold/v1` are `/runs`, `/runs/{runKey}`, `/publication`, `/overview`, `/intersections/{intersectionId}`, `/health`, `/ready`. Every endpoint, including health/readiness, requires the internal bearer. Public endpoints under `/api/analytics/v1` are `/runs`, `/runs/{runKey}`, `/publication`, `/overview`, `/intersections/{intersectionId}`, `/readiness`; all use the existing ADMIN session. Python returns contract DTOs directly; Spring adds `ApiResponse<T>`. The two OpenAPI documents define the complete DTOs, statuses and nullability.

## Postman/API examples

Log in using the existing `POST /api/auth/login` with an operator ADMIN account and keep its cookie only in the private Postman session. The following requests use that session; do not attach the internal token to browser requests. Let `{{runKey}}` be the chosen catalog key and `{{selectionToken}}` the transient value returned by Overview.

```http
GET http://127.0.0.1:8081/api/analytics/v1/runs?limit=10
GET http://127.0.0.1:8081/api/analytics/v1/runs/{{runKey}}
GET http://127.0.0.1:8081/api/analytics/v1/publication?runKey={{runKey}}&duration=60&mode=FOLLOW_LATEST&range=LAST_5M
GET http://127.0.0.1:8081/api/analytics/v1/overview?runKey={{runKey}}&duration=60&mode=FOLLOW_LATEST&range=CUSTOM&fromSec=0&toSec=600&pageSize=10
GET http://127.0.0.1:8081/api/analytics/v1/overview?runKey={{runKey}}&duration=300&mode=HISTORICAL&selectedStartSec=300&range=CUSTOM&fromSec=0&toSec=600
GET http://127.0.0.1:8081/api/analytics/v1/intersections/A?selectionToken={{selectionToken}}
GET http://127.0.0.1:8081/api/analytics/v1/readiness
```

Condition a new Overview with the metadata `publicationToken`. For the next Overview page send **only** `cursor={{nextCursor}}`; for detail paging send its cursor together with the matching selectionToken. Opaque tokens bind run/duration/selected/range/fingerprint and detail intersection; they expire after60s and are not durable URLs. Custom bounds are aligned; a relative default may retain a partial first boundary while excluding it from full-window analysis. Poll `publication` with its ETag, and compare `publicationToken` independently of that ETag and the cursor-inclusive `selectionFence`.

## Observed limits and diagnostics

Reused199-pass Python/21-pass Spring evidence and affected62+2 overlapping targeted checks are indexed in [evidence](evidence-index.md). Actual public ADMIN/Spring HTTP matches every retained KPI/ranking/direction/chart/persistence result and source-event lineage against independent source samples. All552 original physical rows and SQLite companion hashes remain unchanged. Metadata polling performs0 physical row reads.

Payload-fixture raw JSON sizes for60s were495,798 bytes Overview,392,105 detailA and518,142 detailM;300s were124,256,88,457 and116,178. Spring adds its envelope and enforces the final512KiB cap too. M is close to that limit; choose a smaller `pageSize` for wider/dense detail selections. Up to120 analysis windows is a request-shape bound, not proven capacity. Eight-second data/two-second metadata deadlines and row/byte caps fail with typed errors; there is no silent truncation. The retained600s run cannot prove15/30-minute or near-cap physical capacity.

`gold_query` logs record data-query count/raw rows/payload bytes/physical time, composite SQLite phases/time, current RSS and process-lifetime peak RSS. Counts exclude health/grant/schema probes. Real retained cold/warm/concurrent requests and five fresh-process selected/5m/15m/30m/120-window cases record latency, data cost, Python/Spring lifetime peaks and CH kernel VmHWM. These include startup, use small fixtures and are not17-direction capacity guarantees or an SLA. CH raw process high-water differs from cgroup charge; memory.peak was unavailable,768MiB ceiling and OOM0 remained. Spring exposes bounded-route `gold.serving.upstream` timing.

Use `scripts.run_stage_b_retained_acceptance` for the finite stack/probe/cleanup protocol. It creates and removes one temporary SELECT-only CH account, keeps secrets in memory, starts only its own Python/Spring children, enforces memory floors, validates the existing PG schema and verifies original authority hashes. `--internal-only` explicitly excludes Spring/ADMIN; `--failure-checks` exercises owned CH stop/restart and cache recovery. Disposable physical pytest fixtures create and drop only their uniquely named databases/users, never retained data. The serving package itself performs no DDL or writes.

The operator-provided private datasource resolved the former28P01 blocker; read-only JDBC and actual ADMIN login pass. Applications use standard environment variables and have no dependency on that private file or its Windows path. The optional finite runner can read operator-selected `--connection-file` containing datasource environment keys and optional existing-account `STAGE_B_ADMIN_USERNAME`/`STAGE_B_ADMIN_PASSWORD`; no secret values are copied to evidence/source. Java is discovered from JAVA_HOME/PATH and optional Docker context from STAGE_B_DOCKER_CONTEXT/current context. Fresh development initialization is documented separately and never applied to the owner's existing data. A legacy README password literal matching the private password was exposed in an earlier inspection and removed from the current worktree; rotate it locally before sharing. No assistant password reset, schema repair or original database recreation occurred.
