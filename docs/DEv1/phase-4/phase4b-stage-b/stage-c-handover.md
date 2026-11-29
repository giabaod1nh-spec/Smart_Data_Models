# Stage C handover — historical Analytics frontend

Status: `PROPOSED_FOR_STAGE_B`. This document specifies what Stage C may consume **after B-06 functional acceptance**. No new serving endpoint or UI is implemented by this planning delivery. Stage C must use the final accepted OpenAPI/actual evidence indexed by B-06 if implementation refines this draft.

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
| Four KPI cards | `kpis.highPressureCount`, `movingSpeed`, `stoppedRatio`, `queueP95`; same `selected.publication`. Count displays valid expected population and high IDs; speed km/h; stopped ratio % and absolute delta **pp**; worst queue metres + independent worst-queue direction. Format only. |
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

`DEFERRED`: P1 storage/sampled signal/exact context enhancements, Adaptive Experiments, trip completion/waiting/crossing, >120-window Full Run, production/cutover readiness and unmeasured performance promises. Existing Gold helper or old endpoint existence does not qualify these features. Stage C starts against accepted B-06 contract/evidence; this planning handover does not claim the API is ready to run now.
