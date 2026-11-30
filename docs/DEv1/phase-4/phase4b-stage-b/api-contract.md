# Gold serving API contract, version 1

## SB-ALIGN contract freeze (2026-11-30)

Primary cards, in order: Average Observed Vehicle Load (`observedLoad`, vehicles), Average Moving Speed (`movingSpeed`, km/h), Stopped Vehicle Ratio (`stoppedRatio`, %), Worst Approach P95 Queue (`queueP95`, m). `highPressureCount` remains an additional diagnostic/compatibility field; ranking, heatmap, persistence, trends and detail remain available.

Keep existing Gold formulas, 60s/300s finalized windows and all three grains. Require the entire expected direction-slot population for each metric. Measured empty may be zero; missing is null/unavailable. Moving speed weights moving vehicles only; the capture convention is speed <0.1 m/s stopped and >=0.1 m/s moving. Queue is an approach measurement with retained method/scope, not a proven full-link queue. Adjacent deltas require the exact predecessor and compatible definition/context; load absolute delta is vehicles, stopped ratio is percentage points, and zero-baseline relative delta is null.

`quality.status` describes requested-range publication coverage only: all expected windows published COMPLETE, some PARTIAL, none UNAVAILABLE. Selected/predecessor support windows and individual KPI/Pressure status do not change range quality. Physical verification failures fail closed. Empty Overview retains all KPI keys, null values and unavailable deltas, including observedLoad with vehicles units; it never fabricates zero.

`highShare = 100 * observedHigh / valid`, percentage [0,100], only for complete valid ranges with one known compatible definition/context. Otherwise null; expose actual expected/valid/observedHigh counts. Known context change is CONTEXT_CHANGED; mixed definitions INCOMPATIBLE_DEFINITION. Isolated development correction in existing v1 is owner-authorized. External compatibility not established; no production rollout authorized. Repository consumers are the API test, selection/helper tests, Stage A pressure test and retained verifier; no frontend consumer was found by repository search, which cannot establish the absence of external clients.

Persistence segments are maximal adjacent qualified HIGH windows, inclusive fromSec/exclusive toSec, status OBSERVED_HIGH_WINDOWS. Missing/reprocessing/invalid/non-HIGH windows break runs. No crossing unknown/mixed definition/context; local runs in incomplete ranges require all valid observations to share one known definition/context. leftCensored/rightCensored are true at range edges or adjacent unobserved gaps and false at observed non-HIGH boundaries. These describe classified window coverage, never exact continuous congestion onset or duration. Inactive/unavailable Pressure emits no persistence rows. React only formats returned values/statuses and never infers zero or reconstructs metrics.

Status: **FUNCTIONALLY_ACCEPTED_ISOLATED_STAGE_B**. Separate OpenAPI files, internal routes and additive Spring controllers implement this contract. Real PostgreSQL ADMIN/Spring/retained Gold, fixture/regression and public failure evidence passes; see [evidence](evidence-index.md) and [acceptance](functional-acceptance-result.md). Source baseline/old endpoint inventory: [audit](source-audit.md). Selection algorithm/budgets: [query contract](query-refresh-and-pagination.md). Stage C UI and production deployment are separate.

## Namespace, security and encoding

Public prefix `/api/analytics/v1`. Existing `/api/analytics/{congestion,priority,network,...}` routes remain unchanged. No legacy mapping conflicts with this prefix. Existing `contracts/analytics-api-v1.openapi.yaml` has an unversioned route inventory and `info.version: v1` and is preserved. Separate `contracts/gold-serving-api-v1.openapi.yaml` and `contracts/gold-serving-internal-v1.openapi.yaml` now define the new schemas. `contractVersion="gold-serving-v1"` is unrelated to V1 observation wire format, `stage_a_verified_v2` or Pressure definition versions.

Every public route below requires existing Spring ADMIN HttpSession, same CORS/cookie model. No public token/API key replacement. Success uses existing `ApiResponse<T>`: `{status:200,data:T,message:"Success"}`. Error adds a structured `error` field through a new v1-specific error DTO/advice while retaining `status`, `data:null`, `message`. Do not change old error responses. `X-Request-Id` returned on all new responses, safe correlation ≤64 characters. Public HTTP cache policy `Cache-Control:no-store`.

JSON uses camelCase, finite numbers or null, no NaN/Infinity, UTC ISO8601 for wall timestamps. All window bounds are integer **simulation seconds**, half-open `[startSec,endSec)`, `endSec=startSec+duration`; ticks, when returned, are integer microseconds with `ticksPerSecond=1000000`. Bounds must satisfy the source safe-integer maximum: boundary seconds ≤`floor((2^53-1)/1000000)`. Validate integer query syntax (reject floats, bools and exponent forms), aligned multiples of duration, nonnegative bounds and supported topology IDs. Run key is exactly `[0-9a-f]{64}`; generation is positive integer. Tokens/cursors ≤2048 URL-safe characters, signed/opaque; no public paths, raw SQL, namespaces, database names or target selectors. Reject unknown and duplicate scalar query parameters as 400 `INVALID_QUERY`.

## Route inventory

| Public GET | Purpose | Success data type |
|---|---|---|
| `/runs` | Bounded historical catalog from explicitly registered authorities | `RunPage` |
| `/runs/{runKey}` | Full run identity/topology/lifecycle and per-duration availability | `RunDetail` |
| `/publication` | Authority-only selection metadata, revision/invalidation detection | `Publication` or 304 |
| `/overview` | Atomic selected-window cards/ranking and paged range datasets | `OverviewPage` |
| `/intersections/{intersectionId}` | P0 selected direction breakdown and paged direction trends, same session | `IntersectionDetailPage` |
| `/readiness` | Sanitized new Gold-serving dependency readiness | `Readiness`; 200/503 |

No standalone card/ranking/heatmap/trend endpoints in P0. They are one response group. Drill-down requires the Overview selection token so it cannot silently switch revisions.

### Run catalog and detail

`GET /runs?limit=10&cursor=...`: limit integer 1–25, default 10; cursor optional, bound to registry generation and last runKey; deterministic ascending runKey. No wall-clock “newest” default based on hash ordering. `nextCursor` null when complete. No filters are claimed for scenario/profile. A valid empty registry returns 200/items=[]; a configured but inaccessible authority returns 503, not empty history. Registry max 32 entries. Changed registry cursor → 409 `STALE_CURSOR`; malformed cursor 400; expiry 410. Catalog availability is metadata-only and not a physical verification certificate.

`GET /runs/{runKey}`: no query parameters. Unknown key → 404 `RUN_NOT_FOUND`. Missing/unreadable registered checkpoint → 503. Invalid path key → 400. Do not choose a new run or a Realtime run as fallback.

Run types (required unless marked `?`):

```typescript
type Header = { contractVersion: "gold-serving-v1"; requestId: string; verifiedAt: string };
type Participant = { intersectionId: string; displayName: string | null; directions: string[] };
type SourceProfile = {
  status: "VERIFIED" | "UNKNOWN" | "UNQUALIFIED";
  digest: string | null; qualificationReference: string | null;
};
type VerifiedSourceProfile = {
  status: "VERIFIED"; digest: string; qualificationReference: string;
};
type RunIdentity = {
  runKey: string; simulationRunId: string; runGeneration: number;
  topologyDigest: string; manifestIdentity: string; sourceNamespace: "live";
};
type DurationAvailability = {
  duration: 60 | 300; supported: boolean;
  firstAlignedStartSec: number | null; closedThroughSec: number | null;
  firstEffectiveStartSec: number | null; latestEffective: WindowIdentity | null;
  latestSelectionState: SelectionState; everPublishedThroughSec: number | null;
  publishedWindowCount: number; reprocessingWindowCount: number;
  availableExtentIsContiguous: boolean; physicalVerification: "NOT_CHECKED";
};
type RunSummary = RunIdentity & {
  lifecycle: "REGISTERED" | "RUNNING" | "PAUSED" | "ENDED" | "ABORTED" | "UNKNOWN";
  sourceLifecycleRaw: string | null; sourceStartTick: number | null;
  sourceObservedThroughTick: number | null; cutoffTick: number | null;
  ticksPerSecond: 1000000; sourceFinality: "TERMINAL" | "OPEN" | "UNKNOWN";
  participantCount: number; approachCount: number; participants: Participant[];
  scheduleId: string | null; sourceProfile: SourceProfile;
  durations: DurationAvailability[];
  qualitySummary: { status: "METADATA_ONLY"; physicalVerification: "NOT_CHECKED" };
};
type RunPage = Header & { items: RunSummary[]; nextCursor: string | null; registryVersion: string };
type RunDetail = Header & { run: RunSummary; definition: DefinitionIdentity };
```

Map actual source lifecycle values explicitly, preserve raw value and UNKNOWN for unmapped/new states; do not manufacture PAUSED/terminal from absence of events. Counts use bounded aggregate metadata queries, not physical table scans. Availability extents do not imply every intermediate window is valid. Source finality means lifecycle evidence only; final publication/metric completeness is independent. Wall publication timestamps absent in current result schema are null, never inferred from read time.

### Common selection query

Used by first `/overview` and `/publication` requests:

| Parameter | Required/default | Exact rule |
|---|---|---|
| `runKey` | Required | Registered lowercase 64-hex identity |
| `duration` | Required | 60 or 300; unsupported → 422 `UNSUPPORTED_DURATION` |
| `mode` | Default `FOLLOW_LATEST` | `FOLLOW_LATEST` or `HISTORICAL` |
| `selectedStartSec` | Required only HISTORICAL | Aligned exact start; forbidden in Follow mode |
| `range` | Default `LAST_15M` | `LAST_5M`, `LAST_15M`, `LAST_30M`, `CUSTOM`, `FULL_RUN` |
| `fromSec`, `toSec` | Both required only CUSTOM | Aligned, 0≤from<to; max 120 windows; forbidden otherwise |
| `pageSize` | Overview only, default/max 12 | Integer 1–12, fixed for session |
| `publicationToken` | Optional Overview only | Condition full query on exact prior effective selection identity; mismatch →409 `SELECTION_CHANGED` |

`/publication` additionally accepts `If-None-Match` for conditional 304, not `pageSize` or `publicationToken` query arguments. It returns current metadata; no full Gold row load. If desired selection has no anchor yet (no publication in Follow mode), return 200 with no selected window/range for relative presets and explicit `NO_PUBLISHED_RESULT`. CUSTOM can still return its bounded expected timeline metadata. Do not arbitrarily anchor at wall time or a different duration's latest result.

Relative ranges end at selected end for an initial historical query and latest effective/invalidated-latest selected end in Follow mode; start is clamped to first full run boundary. In Historical the frontend freezes resolved bounds by subsequently using CUSTOM. Run change resets selection/range. Duration change: Historical maps old selected **start** to containing new-duration interval, requests exactly that start and preserves its unavailable/processing state; Follow resolves new duration's latest. Never average five 60s results to synthesize 300s.

A requested start inside the known run timeline with no Gold row is a **domain state** (missing/processing/reprocessing), not 404. Exact start outside a terminal run (start≥cutoff) or beyond the known running/open interval →404 `WINDOW_NOT_FOUND`. A terminal partial interval starting before cutoff is valid selection with `TERMINAL_PARTIAL`; no finalized KPI. CUSTOM may include the current open/terminal partial slot but cannot extend beyond the last interval intersecting known source horizon; out-of-scope range →422 `RANGE_OUTSIDE_RUN`. Max 120 windows applies even if all missing. Misalignment/reversed/incomplete bounds →400 `INVALID_RANGE`. FULL_RUN beyond cap →422 `RANGE_TOO_LARGE`, never silent truncation.

Later `GET /overview?cursor=<cursor>` accepts **only cursor**; all original selectors/page size/tokens are already bound. Repeating or changing them is invalid. `selectionToken` is the short-lived verified response-session handle reused for detail/pages; `publicationToken` is the effective-selection condition used for metadata comparison and conditioned reload. Neither token is authorization or an arbitrary historical-as-of capability.

## Identity, quality and publication DTOs

```typescript
type DefinitionIdentity = {
  definitionSet: string; sourceSemantics: string; coveragePolicy: string;
  pressure: ActivePressureDefinition | InactivePressureDefinition;
};
type ActivePressureDefinition = {
  state: "ACTIVE"; reasonCode: null; version: string; digest: string;
  applicability: VerifiedSourceProfile;
  occupancyWeightPct: 80; stoppedRatioWeightPct: 20;
  moderateThreshold: 20; highThreshold: 25 | 20.4;
  emptyPolicy: "MEASURED_ZERO"; occupancyMethod: "e2_percent_v2";
};
type InactivePressureDefinition = {
  state: "INACTIVE" | "UNAVAILABLE"; reasonCode: string;
  version: null; digest: null; applicability: SourceProfile;
  occupancyWeightPct: null; stoppedRatioWeightPct: null;
  moderateThreshold: null; highThreshold: null;
  emptyPolicy: null; occupancyMethod: null;
};
type WindowIdentity = {
  startSec: number; endSec: number; duration: 60 | 300;
  coreGeneration: number; resultId: string; revision: number; scopeEpoch: number;
  manifestHash: string; payloadHash: string; workId: string; inputHash: string;
  bindingId: string; populationDigest: string; metadataDigest: string;
  definitionSet: string; sourceSemantics: string; coveragePolicy: string;
};
type SelectionState = "AVAILABLE" | "REPROCESSING" | "NO_PUBLISHED_RESULT";
type WindowState = "PUBLISHED" | "WAITING" | "PROCESSING" | "REPROCESSING"
  | "MISSING_WINDOW" | "CONFLICTED_WINDOW" | "PARTIAL_BOUNDARY" | "TERMINAL_PARTIAL"
  | "OUTSIDE_RUN" | "UNSUPPORTED_SCHEDULE" | "HELD" | "UNKNOWN";
type TimelineWindow = {
  startSec: number; endSec: number; state: WindowState;
  reasonCode: string | null; goldState: string; publication: WindowIdentity | null;
};
type Metric = {
  value: number | null; unit: "km/h" | "%" | "m" | "vehicles" | "intersections" | "points";
  status: "OK" | "NOT_APPLICABLE" | "UNAVAILABLE" | "CALIBRATION_REQUIRED";
  reasonCode: string | null; expected: number | null; valid: number | null;
  severity: "LOW" | "MODERATE" | "HIGH" | null;
  definitionRef: string; measurementMethods: Array<{method:string; scopeDigest:string|null}>;
};
type Delta = {
  previousStartSec: number | null; previousPublication: WindowIdentity | null;
  absolute: number | null; absoluteUnit: "vehicles" | "km/h" | "pp" | "m" | "intersections" | "points";
  relativePct: number | null;
  status: "OK" | "NO_PREVIOUS_WINDOW" | "PREVIOUS_UNAVAILABLE" | "CURRENT_UNAVAILABLE"
    | "DEFINITION_UNKNOWN" | "INCOMPATIBLE_DEFINITION" | "CONTEXT_UNKNOWN" | "CONTEXT_CHANGED";
  relativeStatus: "OK" | "ZERO_BASELINE" | "UNAVAILABLE";
};
type Context = {
  status: "KNOWN" | "MIXED" | "UNKNOWN"; signature: string | null;
  scenarioSamples: Record<string, number>; controlSamples: Record<string, number>;
  expected: number | null; valid: number | null;
  incidentObservedCount: number | null; spillbackValidCount: number | null;
  spillbackDetectedCount: number | null; evidenceKind: "WINDOW_SAMPLES";
};
type Publication = {
  contractVersion: "gold-serving-v1";
  run: RunIdentity; duration: 60 | 300; mode: "FOLLOW_LATEST" | "HISTORICAL";
  selectionState: SelectionState; selected: TimelineWindow | null;
  analysis: { fromSec:number|null; toSec:number|null; expectedWindows:number };
  latest: TimelineWindow | null; publicationToken: string; selectionFence: string;
  progress: { scheduleCursor: string | null; measurementCursor: string | null };
  sourceLifecycle: string; sourceFinality: "TERMINAL" | "OPEN" | "UNKNOWN";
  sourceObservedThroughTick: number | null; cutoffTick: number | null;
  definition: DefinitionIdentity; physicalVerification: "NOT_CHECKED";
};
```

Freeze implemented `definitionSet/sourceSemantics/coveragePolicy` from stored lineage; return their actual identities, not candidate registry names. `definitionRef` identifies that set plus metric key. Pressure is explicitly discriminated: `ACTIVE` is allowed only when the stored version/digest match the approved frozen definition and verified source-profile attestation, runtime binding and duration applicability all pass. Only then return the actual verified version/digest, `applicability.status=VERIFIED`, qualification reference/evidence identity, and approved weights 80/20, Moderate 20, High 25 at 60s or 20.4 at 300s, `MEASURED_ZERO` and `e2_percent_v2`. For a missing/unapproved Pressure definition return `INACTIVE` with `PRESSURE_DEFINITION_UNAVAILABLE`; for unknown/unqualified/source-inapplicable profile return `UNAVAILABLE` with `SOURCE_PROFILE_UNQUALIFIED`. Both inactive states return null for version, digest, weights, thresholds, empty policy and method: numeric constants must never look active. Withhold Pressure score/severity, pressure ranking/order, Pressure-dependent persistence and high-pressure count according to existing qualification rules, while retaining independently qualified speed, stopped ratio and queue. No profile evidence or calibration is inferred or created by this API.

Metric expected/valid count units depend on metric/grain: source approach slots for speed/stops/queue; approaches for intersection Pressure; intersections for high count. Units and scope must not be conflated. For missing window no metric denominator is fabricated; null expected/valid plus timeline reason is valid. Structural `slotStates` is forwarded as named counters after verifying the stored tuple layout; do not invent unavailable/invalid counts that were not persisted. `Metric.status=NOT_APPLICABLE` is not transport error; measured zero remains `value:0,status:OK`. Gaps use `Metric.status=UNAVAILABLE` with exact window reason. Stored source statuses are preserved in reason fields where normalization occurs.

For this composite API, `selectionState` describes the **selected** window: AVAILABLE iff it is PUBLISHED; REPROCESSING iff it is REPROCESSING; otherwise NO_PUBLISHED_RESULT. It is not copied from the existing range-level `windows().state`, which may be AVAILABLE because other windows in the range are published. Nonpublished selected states remain in `selected.state` and per-metric reason codes, even when the range contains valid charts. A missing entire selected window cannot borrow cards from a published range neighbor.

`selectionFence` is an opaque integrity fingerprint of the complete authority audit snapshot; public clients never generate or compare it to decide whether to reload data. It may change when raw cursors or unrelated returned metadata change. The **effective selection fingerprint** is SHA-256 over canonical selector/range, relevant registry-entry/file/runtime/namespace/target-binding identity, selected and exact predecessor identities, each expected range window's current effective result/revision/manifest identity or explicit gap/reprocessing state, relevant definition/source-profile applicability, lifecycle/finality and relevant derived cursor/schedule states. It excludes raw cursor values and unrelated latest metadata in Historical mode. `publicationToken` is a stable opaque HMAC over the selector scope plus this fingerprint; it contains no wall-clock or expiry component, so raw cursor progress alone cannot change it. It changes on same-window revision replacement, cleared pointer, relevant gap/lifecycle/finality/applicability change or any in-scope correction, even when latest end is unchanged.

`/publication` also returns informational `progress.scheduleCursor` and `progress.measurementCursor`, plus `latest` even in Historical mode. The `Publication` entity omits per-request `requestId` and wall-clock `verifiedAt`; those are sent only as response headers (`X-Request-Id`, `X-Verified-At`). Its strong HTTP ETag is computed from canonical JSON for the complete stable `Publication` data object (and stable `ApiResponse` envelope), including cursor values, latest metadata, effective token, selection fence, run/registry/runtime identities and resolved range. Return 304 only on exact ETag equality after reopening/revalidating SQLite and recomputing the full projection. A cursor-only advance or later unrelated publication can therefore change the ETag while leaving Historical `publicationToken` unchanged: update metadata without reloading physical Overview rows. If the selection token changes, fetch a conditioned full Overview. Authority unavailable/locked/replaced returns a typed failure, never 304 or a successful stale-current response. Neither ETag nor token certifies ClickHouse availability or exact physical rows.

## Overview response shape

```typescript
type ScopeRef = { intersectionId:string; directionId:string };
type Kpi = Metric & { delta:Delta; highIntersectionIds:string[]|null; worstQueueDirection:ScopeRef|null };
type RankingRow = {
  intersectionId:string; rank:number|null; score:Metric; pressureDelta:Delta;
  worstPressureDirection:ScopeRef|null; worstQueueDirection:ScopeRef|null;
  worstPressureMetrics: { movingSpeed:Metric; stoppedRatio:Metric; queueP95:Metric; occupancyMean:Metric } | null;
  context:Context;
  currentHighStreak:{value:number|null;
    status:"OK"|"UNAVAILABLE"|"INCOMPATIBLE_DEFINITION"|"CONTEXT_UNKNOWN"|"CONTEXT_CHANGED"|"OUTSIDE_ANALYSIS_RANGE";
    fromSec:number|null;toSec:number|null;lowerBound:boolean};
};
type HeatmapCell = {
  intersectionId:string; startSec:number; endSec:number; windowState:WindowState;
  pressure:Metric; worstPressureDirection:ScopeRef|null;
  publication:WindowIdentity|null; context:Context;
};
type TrendPoint = {
  startSec:number;endSec:number;windowState:WindowState;metric:Metric;
  publication:WindowIdentity|null;definitionRef:string;context:Context;
};
type TrendSeries = {
  grain:"network"|"intersection"|"direction";
  intersectionId:string|null;directionId:string|null;
  metricKey:"movingSpeed"|"stoppedRatio"|"observedLoad"|"queueP95"|"occupancyMean"|"pressureScore"|"highPressureCount";
  points:TrendPoint[];
};
type PersistenceRow = {
  intersectionId:string;status:"OK"|"INCOMPLETE_COVERAGE"|"INCOMPATIBLE_DEFINITION"|"CONTEXT_CHANGED"|"UNAVAILABLE";
  expected:number;valid:number;observedHigh:number;
  highShare:number|null;longestObservedStreak:number;currentObservedStreak:number;
  firstHighStartSec:number|null;peak:number|null;peakStartSec:number|null;
  segments:Array<{fromSec:number;toSec:number;status:"OBSERVED_HIGH_WINDOWS";leftCensored:boolean;rightCensored:boolean}>;
};
type OverviewPage = Header & {
  run:RunSummary;duration:60|300;mode:"FOLLOW_LATEST"|"HISTORICAL";
  selectionState:SelectionState;selected:TimelineWindow|null;
  selectedOutsideAnalysisRange:boolean;latest:TimelineWindow|null;
  definition:DefinitionIdentity;
  selectionToken:string;publicationToken:string;selectionFence:string;expiresAt:string;
  kpis:{observedLoad:Kpi;movingSpeed:Kpi;stoppedRatio:Kpi;queueP95:Kpi;highPressureCount:Kpi};
  ranking:{status:"AVAILABLE"|"INCOMPLETE_COVERAGE"|"CALIBRATION_REQUIRED"|"SOURCE_PROFILE_UNQUALIFIED"|"UNAVAILABLE";
    rankScope:"FULL_POPULATION"|"KNOWN_SUBSET";rows:RankingRow[]};
  analysis:{fromSec:number|null;toSec:number|null;expectedWindows:number;pageOffset:number;
    pageSize:number;returnedWindows:number;pageComplete:boolean;nextCursor:string|null};
  timeline:TimelineWindow[];heatmap:HeatmapCell[];trends:TrendSeries[];
  persistence:{summaryScope:"FULL_ANALYSIS_RANGE";fromSec:number|null;toSec:number|null;rows:PersistenceRow[]};
  contextMarkers:Array<{intersectionId:string;startSec:number;endSec:number;
    kind:"OBSERVED_WINDOW_CHANGE";before:Context;after:Context}>;
  quality:{status:"COMPLETE"|"PARTIAL"|"UNAVAILABLE";physicalVerification:"VERIFIED"|"NO_EFFECTIVE_ROWS";
    missingWindows:number;reprocessingWindows:number;slotStates:Array<{intersectionId:string;startSec:number;
      expected:number;unique:number;missing:number;waiting:number;conflicted:number;invalid:number}>};
};
```

`de/gold/business.py:compute_fixture_window` stores `(intersection, unique, missing, waiting, conflict, invalid)`. Map those exact counters to `slotStates`, with `expected` their sum and `startSec` from the window. `unique` is structural claim validity, not proof that every metric input is valid. No distinct received count is persisted here; do not invent one or relabel `unique` as received/metric-valid. API metric coverage is each metric's valid/expected; structural coverage is separate. Gap windows without a result have no fabricated slot tuple.

Ranking always includes archived participants. Valid scores descending unrounded, stable ID ties; unavailable rows last, rank null; `KNOWN_SUBSET` and quality identify incomplete population. Do not label unknown rows as zero/high/low. A Pressure score can be valid while a diagnostic speed is N/A. Queue diagnosis is a separate argmax; do not substitute it for worst-pressure diagnostics.

Overview network trend series: movingSpeed, stoppedRatio, observedLoad, queueP95, highPressureCount. Per-intersection series: movingSpeed, stoppedRatio, observedLoad, queueP95 (four physical trend metrics required by Overview). Pressure is in heatmap/ranking; optional trend display can reuse those values, no new formula. Each requested page has one point per expected window per series and one cell per intersection/window, including explicit gaps. Chart x-position is window end; retain start/end tooltip.

Page one full-range persistence and selected ranking are complete for the bounded selection; chart data is paged. `pageComplete=true` means the current page ends the range, not proof that the client has fetched earlier pages. Full group completeness is the client's count of contiguous pages with one token. Streak is range-bounded as defined in query contract; selected outside range gives null streak with `OUTSIDE_ANALYSIS_RANGE`. Markers describe observed window-level sample changes, not exact command time or causal propagation.

### Success examples

These are **DTO projections**, not complete responses or executable tokens. The values below are verified retained latest KPIs; full responses must contain all fields above, actual issued tokens and stored lineage.

```json
{
  "status": 200,
  "data": {
    "contractVersion": "gold-serving-v1",
    "duration": 60,
    "selected": {"startSec":540,"endSec":600,"state":"PUBLISHED"},
    "kpis": {
      "highPressureCount": {"value":0,"status":"OK","expected":5,"valid":5,"unit":"intersections"},
      "movingSpeed": {"value":43.3441651613235,"status":"OK","expected":1020,"valid":1020,"unit":"km/h"},
      "stoppedRatio": {"value":64.26116838487972,"status":"OK","expected":1020,"valid":1020,"unit":"%"},
      "queueP95": {"value":9.5,"status":"OK","expected":1020,"valid":1020,"unit":"m",
        "worstQueueDirection":{"intersectionId":"B","directionId":"East"}}
    }
  },
  "message": "Success"
}
```

At 300s selected `[300,600)`: highPressureCount 1/5 (C), movingSpeed `43.73115628583342`, stoppedRatio `68.00766283524904`, queueP95 `17` at C/South, all `OK`, source-slot valid/expected 5100 for speed/stops/queue. Pressure High threshold is 20.4, not 25. A measured-empty synthetic direction may have pressure/queue/load zero `OK`, speed/stopped ratio null `NOT_APPLICABLE`; a missing direction instead has null `UNAVAILABLE` with its reason.

Example first request (run key from retained catalog):

```http
GET /api/analytics/v1/overview?runKey=ef54f19d13faa88557383f1841e39480c98270021af89ba9e9eb46d065ac9ebb&duration=60&mode=HISTORICAL&selectedStartSec=540&range=CUSTOM&fromSec=0&toSec=600&pageSize=12
```

## P0 intersection detail

`GET /intersections/{intersectionId}?selectionToken=<token>` requires the active Overview token. Optional `cursor` is a detail cursor bound to that token, intersection and page size (12); no run/duration/path/database/filter override. Invalid topology member →404 `INTERSECTION_NOT_FOUND`; direction filtering is not part of P0. Returning direction IDs is topology-based, including unknown rows for missing windows. If token expired/invalidated, do not resolve an independent latest window; return 410/409 and have client reload the same intended selection first.

`IntersectionDetailPage = Header & {run:RunIdentity,duration,selected,definition,selectionToken,selectionFence,intersectionId,directions,selectedDirections,analysis,timeline,trends,context}`. `directions` is the archived string list; `selectedDirections` has one object per direction with `directionId`, metrics `{movingSpeed,stoppedRatio,observedLoad,queueMean,queueP95,queueMax,occupancyMean,pressureScore}`, `isWorstPressure`, `isWorstQueue`, and the same selected publication reference. Metrics use the `Metric` schema; flags are null if their argmax is unknown. `analysis` and timeline page match the Overview session. `trends` gives all eight named metrics where applicable at direction grain; extend `TrendSeries.metricKey` for `queueMean` and `queueMax` **on detail only**. Use source method/coverage from verified direction rows, never reconstruct P95 or pressure in Spring.

Context is only existing sampled scenario/control/incident/spillback evidence with confidence. P1 storage utilization, sampled-signal operation, exact incident timelines, throughput/trip completion/waiting and experiment comparison are **DEFERRED**. No fields or routes promise them in this P0 contract; requesting an unknown optional metric returns 422 `UNSUPPORTED_METRIC` in a future explicit metric-selector route, not fabricated zero. Do not quietly repurpose the legacy signal/arrival-rate DTO.

## Errors and successful domain states

```json
{
  "status": 409,
  "data": null,
  "message": "Gold publication changed; reload the same intended selection.",
  "error": {
    "code": "STALE_CURSOR",
    "requestId": "6a74db60-9213-4b20-a905-8fc773feefb0",
    "retryable": true,
    "details": {"action":"RELOAD_SELECTION"}
  }
}
```

Error schema: `status` equals HTTP status; `error.code` stable string; safe message; requestId; retryable boolean; bounded `details` object containing allowlisted fields (`parameter`, `maxWindows`, `maxPageSize`, `action`, sanitized dependency/status). No credentials, paths, SQL, stack traces or prior metric values. v1 binding/validation and upstream errors must not fall through to the global exception handler's generic raw exception message.

| HTTP | Stable code(s) | Trigger / behavior |
|---|---|---|
| 400 | `INVALID_QUERY`, `INVALID_RUN_KEY`, `INVALID_RANGE`, `INVALID_CURSOR` | Malformed, missing, duplicate/unknown params, noninteger/misaligned range, forged/mismatched cursor; no retry |
| 401 | `UNAUTHENTICATED` | Missing/expired public session, through existing security entry point; old security envelope may remain its existing shape, status is authoritative |
| 403 | `FORBIDDEN` | Public authenticated non-ADMIN, existing security handler; no adapter call |
| 404 | `RUN_NOT_FOUND`, `WINDOW_NOT_FOUND`, `INTERSECTION_NOT_FOUND`, `ANALYTICS_V1_DISABLED` | Identity not registered/outside run, unknown topology member, or v1 feature disabled. If controller absent when flag off, ordinary 404 is sufficient; do not promise a typed disabled body without a handler. |
| 409 | `SELECTION_CHANGED`, `STALE_CURSOR`, `REPROCESSING` | Condition mismatch; cursor's whole fence changed; exhausted unconditioned revision churn. Retry metadata/reselect once; never return old current data. Successful stable reprocessing state can also be HTTP 200, distinguished below. |
| 410 | `SELECTION_EXPIRED` | Expired/evicted/restarted response session, reissue same selection on demand |
| 422 | `UNSUPPORTED_DURATION`, `RANGE_TOO_LARGE`, `RANGE_OUTSIDE_RUN`, `QUERY_BUDGET_EXCEEDED`, `UNSUPPORTED_METRIC` | Syntactically valid unsupported capability or semantic/byte budget; do not retry unchanged |
| 429 | `GOLD_SERVING_BUSY` | Data/metadata admission or upstream-pool saturation; Retry-After:1, bounded retry |
| 502 | `GOLD_MANIFEST_INCOMPLETE`, `GOLD_MANIFEST_DIVERGENT`, `GOLD_AUTHORITY_INTEGRITY`, `GOLD_UPSTREAM_PROTOCOL`, `GOLD_UPSTREAM_AUTH_FAILED` | Stable-authority exact-row mismatch, unsafe/changed file identity, malformed upstream contract, internal auth rejection seen by Spring; fail closed, no normal automatic retry |
| 503 | `GOLD_AUTHORITY_UNAVAILABLE`, `GOLD_AUTHORITY_LOCKED`, `GOLD_CLICKHOUSE_UNAVAILABLE`, `GOLD_SERVING_UNAVAILABLE`, `GOLD_NOT_READY` | Missing/unreadable/locked dependency, connection refusal, adapter absent, readiness not met; Retry-After:2 where useful |
| 504 | `QUERY_TIMEOUT` | Metadata/full/CH request deadline exhausted; fail entire composite |
| 500 | `GOLD_INTERNAL_ERROR` | Unexpected implementation defect only, safe correlated message |

Catch `DivergentResult` separately from base `CoreStateFault`, then map explicit causes; source validation exceptions need typed subclasses, not string heuristics. Existing `_verify_canonical` raises `CoreStateFault`, so stable durable-byte corruption maps authority integrity. SQLite OperationalError locked/busy maps 503 locked; missing/permission maps 503 unavailable; confirmed wrong schema/hash/identity maps 502 integrity. CH transport failure maps 503, deadline 504, malformed/divergent returned bytes 502. Different CH driver exceptions must be covered beyond the current `OperationalError` wrapper.

Stable domain outcomes return **200** with explicit null metrics/reasons: no publication, stable REPROCESSING, PROCESSING/WAITING, incomplete source/MISSING_WINDOW, terminal partial and N/A. These are valid observations of Gold state, not transport faults. An API response can be `quality:PARTIAL` with queue valid and speed withheld. Reprocessing or gap state never causes fallback to another selected window. Physical/authority verification failure is an HTTP failure and cannot be hidden inside a successful partial-data object.

## Internal adapter API

Prefix `/internal/gold/v1`, localhost only, internal bearer required on every route. Internal successful body is the exact public `data` DTO, without a second Spring wrapper. Internal errors use the structured error envelope above. Spring validates contract version/JSON bounds, wraps success once and maps errors using the table; does not recompute or parse formulas.

| Internal GET suffix | Parameters and DTO |
|---|---|
| `/runs` | Same bounded catalog params, returns `RunPage` |
| `/runs/{runKey}` | Same identity validation, returns `RunDetail` |
| `/publication` | Same selection query/conditional ETag, returns `Publication`/304 |
| `/overview` | Same first-query or exclusive cursor shape, returns `OverviewPage` |
| `/intersections/{intersectionId}` | Same session-bound detail query, returns `IntersectionDetailPage` |
| `/health` | No params, returns Header + `{state:"UP"}`; process-only authenticated liveness |
| `/ready` | No params, returns `Readiness`/503; bounded dependency/schema probes |

Direct unauthenticated Python request →401 `INTERNAL_UNAUTHORIZED`; forbidden authenticated scope →403 `INTERNAL_FORBIDDEN`. Spring maps these to 502 upstream auth failure, never public user-session 401/403. No forwarded user cookie or Control credentials. Internal unknown route 404; Python validation is normalized to the same documented 400/422 split instead of exposing default framework errors.

`Readiness = Header & {state:"READY"|"NOT_READY",adapter:"UP"|"DOWN",authority:"UP"|"DOWN"|"DEGRADED",clickhouse:"UP"|"DOWN"|"DEGRADED",entries:Array<{runKey:string|null,ready:boolean,code:string|null}>,legacyMartReadiness:"NOT_EVALUATED",physicalCoverage:"NOT_EVALUATED"}`. Public report excludes paths, target names, credentials and SQL. Readiness success is neither metric completeness nor full Stage A/performance acceptance.

### SB-ALIGN examples (illustrative partial objects)

Published fixture: `observedLoad: {value:10,unit:"vehicles",status:"OK",delta:{absolute:0,absoluteUnit:"vehicles",relativePct:0}}`. This is a synthetic example, not retained-run measurement evidence.

Empty/unpublished: `observedLoad: {value:null,unit:"vehicles",status:"UNAVAILABLE",delta:{absolute:null,absoluteUnit:"vehicles",relativePct:null,status:"CURRENT_UNAVAILABLE",relativeStatus:"UNAVAILABLE"}}`. Both response paths retain the full Kpi/Delta schema, all required keys and existing reasons.
