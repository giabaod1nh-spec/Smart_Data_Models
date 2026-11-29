# Stage A execution status

Reviewed baseline and initial local/remote: `05c592d30faa9ace6cdb589d0a771f7031f01a0a`, branch `codex/phase-1-v1-raw`, clean working tree/index.

## Current Analytics Overview delivery checkpoint — 2026-11-29

The owner approved G-CAL `traffic_pressure_e2_stage_a_v1` and isolated disposable publication. The [metric contract](metric-contract.md#g-cal-owner-approval--isolated-analytics-overview-2026-11-29) records the exact 80/20 definition, 60s/300s thresholds, strict population and empty handling. The immutable definition and holdout report are retained in `de/gold/pressure_definitions/`. The report hash is `4d1cf14082ee0c3aa3a90ec6a58bedf540266a549deab2c201089816cd094048`; its seven source prefixes and reference hashes are pinned. Holdout false-high is 5/75 at 60s and 7/73 at 300s, with 0/8 and 0/6 missed bottlenecks. This supersedes earlier pending-G-CAL entries for isolated Overview only.

The qualified fixed-E2 nominal capture has 3,000 real V1 events over 600s, 10,200 valid Occupancy samples and 10,200 valid Queue samples. The actual calibrated source-to-Reader drain, physical oracle and Reader verification passed on separate disposable stores: ten 60s windows plus two 300s windows, each with 17 Direction, five Intersection and one Network row (276 physical rows: 204 Direction, 60 Intersection, 12 Network). All 12 effective revisions are 1. Restart retained the exact replay capture and 276 effective rows without any canonical change/member read or recomputation. Separate-checkpoint frozen replay also passed, including its physical oracle and exact equality of all 12 Core proof, payload and row-manifest hashes. The owner-prioritized isolated Analytics Overview functional milestone is complete; original full Stage A acceptance remains open for deferred requirements.

| Latest published KPI | 60s, 540–600s | 300s, 300–600s |
|---|---|---|
| High-Pressure Intersection Count | 0 of 5, `OK` | 1 of 5 (C), `OK` |
| Average Moving Speed | 43.3441651613235 km/h, `OK` | 43.73115628583342 km/h, `OK` |
| Stopped Vehicle Ratio | 64.26116838487972%, `OK` | 68.00766283524904%, `OK` |
| Worst Queue P95 | 9.5 m, B–East, `OK` | 17 m, C–South, `OK` |

At each duration the Reader returns five qualified ranking rows. The 60s/300s ranges contain 50/10 qualified heatmap cells and 200/40 per-intersection trend metric points. Pressure varies from 0 to 34.90789610389611 over the 60s cells and from 9.060309677419355 to 20.85160459770115 over 300s cells. High counts by 60s window are `[0,0,0,0,0,0,1,0,0,0]`, and by 300s window `[0,1]`; the demo includes genuine traffic variation. Independent derivations checked stable ranking, adjacent absolute/relative changes, high-window share, first high, peak and contiguous persistence. These are logical Gold Reader datasets; Spring/React implementation remains deferred.

The physical oracle verified all 230 typed 60s rows and 46 typed 300s rows, metric values including calibrated Pressure/severity/argmax/count, 3,000 original event IDs and payload hashes, and exactly 3,000 source memberships at each duration. Drain ended with zero pending Core/Business work, no holds or faults, all 12 publications `PUBLISHED`, both source/metadata at tail and no oldest pending age. Diagnostics recorded 775 bounded materialization page reads, 6,000 verified members and 115,883,361 encoded proof bytes. Materialization wall times were 19.923–21.823s for 60s windows and 101.654–102.279s for 300s windows. These finite-workload diagnostics are not representative performance qualification. Restart made zero change/invalidation reads and only one discovery, schedule-tail and measurement-tail request, with no materialization work.

Retained evidence is under `.pytest_cache/stage-a-e2e-e2-8d902990-isolated/`: `gold-drain.json`, `gold-oracle.json`, `gold-overview.json`, `gold-overview-derivations.json`, `gold-restart.json`, `replay-capture.json`, `gold-checkpoint.txt` and `replay-checkpoint.txt`. The nominal source remains `.pytest_cache/stage-a-schedule-2xvrnf5p`, run `stage-a-8d902990812544689b9f4668b823c525`, manifest `2ae5089b08359d9756acbdef48a27d360930112d2a92911e1575ed8a566c6690`. Archive-head SHA256 is `9b218f622e2c13a108460ed6ce37434caf85817cb5338b6338ac810861dd8a66`, and the fixed-E2 profile digest is `3ada79ad168b56f1b60f29de9b9221ebaa61df7c1cb3c9a0151f989fc649a789`. The Gold checkpoint is identified by its allocation file; its disposable identity marker must remain intact.

Replay ID is `fdce6a14b54f0794aa8c9f20514ff3f4e319435d21dfe2f652d0f7ef531c22a7`. `gold-replay.json`, `gold-replay-oracle.json` and `gold-replay-equality.json` retain the completed rebuild and comparison. Replay also ended with 12 `PUBLISHED` results, 276 typed physical rows, 6,000 verified memberships and zero pending work, holds or faults. It used the same 775 bounded materialization page reads and 115,883,361 proof bytes as the original drain. The owned disposable ClickHouse service was stopped after verification; both source fixtures, brokers, physical stores and all checkpoints remain retained.

The first attempt against the retained 1,500-event physical store was rejected by Raw's `topic_identity` reconciliation. Its faulted checkpoint remains unchanged at `.pytest_cache/stage-a-e2e-e2-8d902990`; it contains one `PERSISTENCE_ATTEMPTED` record and no committed delivery. All three broker partitions had no committed history. The retained 3,000-event broker is now paired with its own owned ClickHouse disposable store at loopback port 18125 and fresh checkpoint root `.pytest_cache/stage-a-e2e-e2-8d902990-isolated`. Raw's fixed `smart_traffic` namespace and consumer group are unchanged. The old 1,500-event broker, ClickHouse data, checkpoint and verification evidence are preserved. This is physical test isolation, with no additional production pipeline or modified transport guards.

On that isolated store, Kafka delivery ACKed all 3,000 events, Raw committed all 3,000, and Bronze completed all 3,000 as `ACCEPTED_NEW`, with no pending intent, reconciliation or integrity fault. Silver reached `(CHANGE=3000, INVALIDATION=0)` with exactly 3,000 `VALID` events. Silver resumed its retained prefix after the fixture's 900s stage budget and an HTTP transport interruption; Raw and Bronze were not rerun. ClickHouse remained running without an OOM, with host memory above the approved floor. The retained checkpoint completed on the next bounded Silver-only invocation. The HTTP interruption's cause is not established by the available server log; no transport guard, memory limit or pipeline implementation was changed to complete it. Raw, Bronze and Silver results are retained as `raw-stats.json`, `bronze-stats.json` and `silver-stats.json` in the new checkpoint root.

Actual Adaptive experiment execution/acceptance remains **DEFERRED_EXTERNAL_DEPENDENCY** by owner decision. Trained models are unavailable; no training, random treatment or AI-controller change is authorized. Representative performance, coexistence qualification, production throughput tuning, operational cutover, Spring API and React Dashboard remain deferred. The current delivery milestone is isolated Analytics Overview data and available functional correctness; it does not close original full Stage A acceptance.

### Reading the retained calibrated data

Use the existing dependencies/PYTHONPATH described below and run from the repository root. The owned disposable ClickHouse store is `stage-a-physical-e2-8d902990`, loopback port 18125, Gold database `stage_a_probe_8d90299081254468`. Keep the original 1,500-event store separate. Apply the 2.5 GB startup reserve before starting it and the 1 GiB runtime floor while using it. After `docker start`, wait for HTTP 200 from `http://127.0.0.1:18125/ping` before issuing the Reader commands. Only this ClickHouse service is needed to serve the completed Gold selection; Reader does not rescan source, Raw, Bronze or Silver.

```powershell
$evidence = Join-Path (Get-Location) '.pytest_cache/stage-a-e2e-e2-8d902990-isolated'
$gold = (Get-Content (Join-Path $evidence 'gold-checkpoint.txt')).Trim()
$env:STAGE_A_CH_PROBE = '1'
$env:STAGE_A_CH_PROBE_HOST = '127.0.0.1'
$env:STAGE_A_CH_PROBE_PORT = '18125'
$env:STAGE_A_CH_PROBE_USER = 'default'
$env:STAGE_A_CH_PROBE_PASSWORD = ''
$env:STAGE_A_CH_PROBE_SECURE = '0'
$env:STAGE_A_CH_PROBE_DATABASE = 'stage_a_probe_8d90299081254468'
docker start stage-a-physical-e2-8d902990
# Wait for the readiness response above before reading.
$catalog = python -m de.gold_runtime.stage_a catalog --checkpoint $gold | ConvertFrom-Json
$runKey = $catalog.runs[0].run_key
python -m de.gold_runtime.stage_a read --checkpoint $gold --run-key $runKey --duration 60 --start 0 --end 600
python -m de.gold_runtime.stage_a read --checkpoint $gold --run-key $runKey --duration 300 --start 0 --end 600
docker stop stage-a-physical-e2-8d902990
```

For a future drain/replay of this calibrated checkpoint, supply both `--pressure-definition de/gold/pressure_definitions/traffic_pressure_e2_stage_a_v1.json` and `--pressure-holdout de/gold/pressure_definitions/traffic_pressure_e2_stage_a_v1.holdout.json`, with the exact original run coordinates and Silver checkpoint/archive environment. Runtime binding rejects a changed definition. The approved holdout's exact bytes are preserved by the directory's LF Git attribute; both index and Windows checkout-filter hashes were verified against the owner's approved SHA256. The oracle diagnostic now reports `OWNER_APPROVED_ISOLATED` when this definition is supplied, retaining `CALIBRATION_REQUIRED` when none is supplied.

### Stage B/C handover of the implemented Gold port

This is the actual isolated Stage A interface at the verified delivery checkpoint, complementing the [logical serving contract](serving-contract.md). It records existing capabilities and prerequisites; Stage B/C implementation and operational cutover remain deferred.

```text
Isolated Fixed-Time SUMO -> original V1 Outbox -> Kafka -> Raw -> Bronze
                                                              |
Original-event-linked archive sidecars -> Silver verification <-+
                                            |
                    public canonical feed --+--> Gold Core
                    public metadata feed ---+--> Gold Business metadata
                                                  |
                           Core proof + durable Business projection
                                                  |
                      immutable Direction / Intersection / Network rows
                                                  |
                  SQLite PUBLISHED pointer + epoch / exact row verification
                                                  |
                              GoldReader -> future Stage B/C adapter
```

The available physical products are `gold_v1_direction_window`, `gold_v1_intersection_window` and `gold_v1_network_window`, with 204/60/12 effective rows respectively in this run's original Gold `live` selection. Physical tables also retain separate immutable replay results; those are outside that selection. Rows retain immutable `result_id`, row hash and canonical payload plus typed metric values, valid/expected counts and sufficient statistics. No chart-specific tables are required. SQLite is the publication authority; a raw ClickHouse table query cannot establish whether rows are currently effective. Incomplete/staged results remain outside the published selector. Bounded admission/hold states and durable obligations retain unfinished work; restart reconciles immutable results, while replay pins the source boundary/archive head and uses a separate namespace.

The actual metric definition set is `stage_a_verified_v2`, source-semantics identifier `silver_observation_metadata_v1`, and coverage identifier `isolated_strict_v1`. Pressure separately pins `traffic_pressure_e2_stage_a_v1` and its digest recorded above. Consumers must retain these returned identities rather than substitute the candidate registry names in earlier design records. M-01/02/03/04/07 carry their sufficient statistics; M-05/06 use the approved fixed-E2 definition; M-08 is derived from compatible adjacent effective windows. Preserve metric status and denominator, including N/A for zero numerical exposure and the explicitly approved fully measured empty-Pressure rule. Classification uses the stored unrounded score and duration-specific thresholds.

| Existing Python interface | Supported selection / output | Current bound or limitation |
|---|---|---|
| `GoldReader(checkpoint, physical_rows, namespace="live")` | Read-only isolated SQLite authority plus the existing ClickHouse rows adapter | The Gold `live` namespace is local to this isolated store; it does not select or alter the protected Realtime current run. Replay uses its explicit separate namespace. |
| `reader.runs(after="", limit=10)` | Historical run identities, topology/manifest, archived participants and lifecycle; cursor pagination | Maximum 25 runs per page. Scenario/profile search filters in the logical contract are not implemented by this method. |
| `reader.windows(run_key, duration)` | Latest effective published selection for an explicit historical run | Duration 60 or 300; no dependency on an active simulation. Returns an explicit no-result/reprocessing state if appropriate. |
| `reader.windows(run_key, duration, start, end)` | Aligned half-open simulation-second range, physical rows, visible gaps, lineage and fence | Both bounds required, nonnegative and aligned to duration; at most 12 windows. Current demo range is `[0,600)`. |
| `overview(selection, selected_start=None)` | Four cards, stable Pressure ranking, Heatmap, network/intersection trends, change and persistence from the same selection | Ranking is the bounded participant set sorted by Pressure and stable ID; arbitrary sort/page arguments are not part of this function. |
| `historical_trend(selection, metric=..., grain=..., intersection=..., direction=...)` | Network, intersection or direction points for existing speed/stops/load/queue/occupancy/Pressure/count metrics | Scope arguments must match grain; preserve missing intervals and applicability. |
| `intersection_detail(selection, intersection)` | Existing topology-backed direction breakdown and trends | Preserved implementation; additional optional Detail qualification/enhancements are deferred. |
| `business_experiments.compare(...)` / CLI `compare` | Two qualified pinned runs, both manifests and actual treatment evidence, common duration/range; weighted speed/stops/load and worst-window queue summaries/deltas | Metadata mismatches fail closed. Actual Adaptive acceptance is `DEFERRED_EXTERNAL_DEPENDENCY`; this comparison implementation still returns Pressure as `CALIBRATION_REQUIRED`. Overview G-CAL approval does not qualify paired Pressure experiments. |

`GoldReader.windows` returns selection states such as `AVAILABLE`, `REPROCESSING` and `NO_PUBLISHED_RESULT`. Each interval retains its own `PUBLISHED` or coverage/hold state, including `WAITING`, `MISSING_WINDOW`, `TERMINAL_PARTIAL` or `OUTSIDE_RUN` where applicable. Metrics retain `OK`, `NOT_APPLICABLE`, `UNAVAILABLE` or `CALIBRATION_REQUIRED`; derivations additionally distinguish incompatible definitions/context. Invalid selectors raise `ValueError`; a changing fence after the bounded retry raises `StaleGoldSelection`; an invalid or divergent physical manifest raises `DivergentResult`. Storage/transport failure must remain an unavailable/error outcome at the future adapter, never a zero or previous incompatible KPI.

The Reader pins effective result IDs/epochs and gap metadata, checks exact physical row sets, then revalidates the selection fence using short independent authority snapshots. No SQLite transaction spans ClickHouse I/O. Keep returned lineage/fence with the whole Overview response. A new request or cache hit must use the Gold port's revalidation; the backend must not maintain a second publication pointer or read staged rows directly. Cross-run comparison revalidates both selections.

Backend prerequisites remain an approved transport/deployment boundary for this in-process Python port, access to the authoritative checkpoint with its isolation marker intact, bounded read-only ClickHouse credentials and the applicable deployment read-consistency approval. Copying the checkpoint into an unrelated service does not transfer its file-identity authority. Spring endpoints/DTOs, React rendering, new IPC/service infrastructure and live source activation are not part of this delivered implementation. Actual Adaptive evidence requires the trained-model owner and matched qualified runs at the later milestone; optional trip/waiting/crossing research and representative performance/operational acceptance remain deferred.

Verified implementation commits: [G-CAL definition and evidence, 39280e0](https://github.com/giabaod1nh-spec/Smart_Data_Models/commit/39280e05cf4efef78e686c128cb9268b06bcf478) and [physical Overview/restart/replay, 09632c4](https://github.com/giabaod1nh-spec/Smart_Data_Models/commit/09632c403826b87dc7721df12efad94c1c290742). The published delivery range was `ef4ad341ea12ee15ae1bf2af8c83b3e41c579d39..09632c403826b87dc7721df12efad94c1c290742`: two commits, eight related files, no deletions, protected Realtime edits or unrelated commits. The retained `outgoing-git-audit.json` and patch record the exact files, messages and range. The 46-file baseline inventory with per-file purpose, work package, evidence and last commit is retained at `.pytest_cache/stage-a-delivery-file-inventory.md`; that broader inventory includes previously reviewed history and is not the newly outgoing range.

## Approval record

On 2026-11-27 (Asia/Bangkok), the Project Owner and Performance Acceptance Owner extended D-A14 to UP-01, UP-02A/B and A-I01–A-I07 functional implementation and correctness in isolated, disposable development environments. A finite source workload may drain sequentially. Physical source-to-Gold verification and approved metric/coverage semantics remain mandatory. Phase 4A performance qualification, representative performance tests, coexistence, resource capacity and operational acceptance remain open for the later milestone. See the [authoritative amendment](../performance/acceptance-result.md).

On 2026-11-27 (Asia/Bangkok), the requester confirmed both the project owner and Performance Acceptance owner roles and approved the frozen D-A14 exception. The effective amendment is in [Phase 4A Performance Acceptance](../performance/acceptance-result.md). The requester separately confirmed authority and approval for UP-01 (source, contract and Silver) and UP-02A/B in the frozen isolated scope. The requester also approved G-MART/G-REV design for A-I03 on disposable stores only. Official source adoption, G-COV, live publication, full-entry performance and operational gates retain their requirements.

## Implementation and evidence

| Package | Current status | Evidence / next dependency |
|---|---|---|
| A-I01a | Implemented; isolated source-to-Gold arithmetic verified | The 12 independent reducer fixtures retain quality, empty, alignment, exact P95 and deterministic-byte evidence. The calibrated 3,000-event physical oracle additionally verified all required metrics at both durations and all three grains. |
| UP-01 | Isolated end-to-end path and recovery verified | Integer schedule, atomic participant-complete Outbox, durable Windows-safe sidecar export outside writer transactions, Silver authority and separate Gold metadata cursors. Actual Kafka→Raw→Bronze→Silver drain passed for 3,000 genuine events. Original source/Gold process-recovery and revision evidence is retained. Live source activation remains gated. |
| UP-02A/B | Qualified fixed-E2/queue source and Silver verification completed for isolated Overview | Raw native units, topology, detector geometry and qualified route membership are verified before public Silver exposure. The actual 600s run has all 10,200 Occupancy and Queue samples. Shared V1 retains original bytes/values. Unqualified lane profiles and out-of-domain evidence are rejected. Broader source adoption remains open. |
| A-I02 | Isolated durable handoff verified physically | Atomic Core proof and durable bounded Business projection completed 12 windows and 6,000 verified memberships. Existing lease, migration, metadata-only wake-up and correction fixtures remain valid. Capacity qualification and operational deployment are deferred. |
| A-I03 | Immutable three-grain physical publication verified | All 276 typed rows, exact row manifests, publication fences, lineage and effective revisions passed independent physical verification. Existing partial-write/retry and correction evidence is retained. Publication remains disposable only. |
| A-I04 | Analytics Overview Reader completed and physically verified | Four `OK` cards, five-row calibrated ranking, heatmap and historical trends at both durations, with independent change/persistence derivations. Existing Intersection Detail is preserved. No Spring/React work is included. |
| A-I05 | Implementation preserved; actual Adaptive acceptance deferred | Experiment comparability and treatment contracts remain. Actual Fixed-Time versus Adaptive execution is **DEFERRED_EXTERNAL_DEPENDENCY** by owner decision; trained checkpoints are unavailable. |
| A-I06 | Physical restart and calibrated frozen replay passed | Restart made zero canonical/member reads or recomputation. The new approved-definition 12-window replay passed physical oracle and all proof/payload/manifest hashes matched. Original actual withdrawal/replacement recovery evidence is preserved. |
| A-I07 | Analytics Overview physical correctness passed; remaining qualification deferred | Source→Kafka→Raw→Bronze→Silver→Gold→ClickHouse→Reader reconciled at both durations. Finite-workload drain passed with no pending/hold/fault. Representative performance, coexistence and operational qualification remain deferred and carry no acceptance credit here. |

Host Python lacked the repository-pinned `rfc8785==0.1.4`. Tests use the unchanged dependency installed in ignored `.pytest_cache/phase4b-deps` (add to PYTHONPATH). Phase 4A representative Performance Acceptance remains deferred and unqualified. These fixture and finite-workload results carry no PA-01–12 credit.

## Realtime compatibility evidence

The owner instructed the implementation to preserve the existing Realtime capture, delivery and projection behavior. Corrected source measurements and schedule capture are explicit isolated paths. They have no activation in the default provider, active run, or V1 publisher. Historical V1 shape, event identity and retry rules retain their behavior. Projector, Orion-LD, Realtime API and Dashboard source are unchanged.

| Source behavior | Observed impact and isolation |
|---|---|
| E2 Occupancy and Spillback | The legacy heuristic treats an E2 reading of `0.8%` as `80%` inbound and `0.8` outbound pressure. Qualified isolated E2 evidence gives `0.8%` inbound and `0.008` outbound pressure. This can change threshold outcomes. The default provider retains the legacy conversions and emits no new provenance. |
| Native lane units | SUMO 1.27.1 lane occupancy is a ratio, so native `0.8` gives `80%` Occupancy and `0.8` lane pressure in the new explicit methods. Ratios above 1 remain unqualified. The existing default magnitude heuristic is unchanged; no attempt was made to repair or activate new Realtime semantics. |
| Queue Length | The live provider historically uses the nonzero E2 queue when present and otherwise uses the route estimate. The isolated method fixes the population per configured approach, preserves a complete E2 zero, and marks an incomplete or unavailable measurement accordingly. The same stopped-vehicle fixture gives 13 m by the existing fallback and 0 m by the isolated complete E2 method. Qualification requires separate evidence for each method and scope. |
| Observation cadence | Existing real-run evidence includes clock drift, such as nominal 60 s with actual 60.04 s. The isolated producer rejects mismatched clock/step and can seal an explicit failure without creating a V1 event. This can change which cycles appear if adopted. The current sampler, run selection, freshness and event-ID rule continue unchanged. |
| Wire compatibility | The owner selected archive sidecars. Shared V1 schema, serializer, canonical cycle and run manifest match baseline `05c592d` exactly. Corrected measurement records carry original event ID and payload hash, run and generation, archived manifest and topology, measurement method, scope and revision. The shared V1 event and Silver V1 facts retain their original bytes and values. |

Python regressions for the existing projector, canonical cycle, observation contract and Silver plus the source fixtures passed 78 tests. The existing Dashboard freshness policy and transforms passed 28 tests in a disposable copy. The architecture keyword scan produced its existing non-blocking warning.

The previous projector microbenchmark evaluated an in-envelope option that was subsequently removed. The latest differential check ran the exact source and Outbox modules from `05c592d` and compared 192 capture combinations covering E2 availability, mixed/dedicated lanes, jam zero/positive, occupancy edge and error values and quality flags. The default Outbox insert, pending retry and already-delivered ACK traces also matched the baseline. Projector, Orion-LD, Realtime API, Dashboard and AI controller were untouched. Representative Realtime coexistence belongs to integrated acceptance.

## Metadata authority and completion boundaries

Producer checkpoints and raw measurement revision rows share the dedicated isolated Outbox transaction with frozen V1 bytes on original capture. The bounded export writes and synchronizes immutable objects first, then advances its head. Windows uses a write-through rename and a non-replacing move for immutable files. The archive I/O runs outside SQLite writer transactions. Only the new disposable factory stamps the application identity, and reopening compares that identity and the saved schedule binding before applying schemas. Export remains off the Realtime runner.

The Silver public sidecar API verifies archived run identity, contiguous schedule and measurement revisions, linked canonical Bronze evidence, Silver's validity and effective or conflicted dispositions, and a final source boundary. Corrected measurement values are recalculated from archived raw components. A metadata cursor is separate from the existing public feed. Gold uses the public Silver interface and its own SQLite cursor, verifies required Core watermarks, and suppresses stale Business pointers in the same transaction as a correction. The tested path uses disposable SQLite, an explicit canonical-authority fixture at the Silver boundary and a ClickHouse adapter test double. Official proof requires a physical run with independent source oracle and retention/failure cases.

Legacy observations without direct raw evidence cannot be corrected from their published values. A schedule with strict clock/step checks can omit a shared V1 observation at a mismatched tick. The isolated source therefore remains separate from the default Realtime capture, and Stage A publication remains gated. A terminal window with members needs the approved Core eligibility path when the Core watermark cannot reach its end. D-A14 permits only the isolated subpackages, and full A-I04–A-I07 remain subject to full entry and respective gates.

On 2026-11-27 the first isolated SUMO run stopped at the 2.5 GB host guard (2,499,563,520 available bytes). After host memory recovered, SUMO 1.27.1 ran with seed 42, 0.01 s steps and no Realtime services on a scratch copy of the same pinned E-01 inputs. The oracle found two stopped-vehicle samples whose current route index did not prove approach membership. The isolated route code now marks these samples unavailable. The rerun took 13.557 s with a minimum 5,020,585,984 available host bytes. All 301 tested 1 Hz ticks matched the integer schedule, including 59.01/60.01 and 299.01/300.01. Direct raw getter arithmetic matched 119 inbound E2, 119 inbound lane, 35 outbound E2 and 35 outbound lane results. The independent vehicle/route oracle across 17 approaches found 108 measured queue zeros, 9 matching positive queues and 2 correctly unavailable route samples. This probe sampled seven capture times and supplies source evidence for the frozen scenario. It does not establish physical Silver persistence, live source adoption, coverage authority or pressure calibration.

The isolated Gold reducer profile used five intersections, 17 approaches, 23 result rows and 12 repeated computations at each duration. Every run matched independent output values and produced byte-identical results. At 60 s, 300 members took a median 15.23 ms and a maximum 15.92 ms, with a 14,341-byte result and 105,156 peak newly traced bytes. At 300 s, 1,500 members took a median 70.99 ms and a maximum 80.35 ms, with a 14,675-byte result and 584,080 peak newly traced bytes. This profile measures computation and encoding. DE I/O, backlog stability and drain need representative integrated evidence.

At that earlier checkpoint, the Docker Linux API was unavailable and WSL listed only the Docker Desktop system distro. No disposable ClickHouse endpoint was available, so the physical adapter fixture was skipped then. The subsequent physical adapter and source-to-Reader results above supersede that environment blocker. Official source-adoption and Phase 4A paced performance gates remain open.

## Isolated A-I02/A-I03 recovery verification

- Disposable Gold checkpoints require a dedicated directory and file-identity marker before SQLite opens them for writing. The v1 rehearsal and earlier v2 fixture shape both retain Core rows and Business result bytes. A current-generation change clears the Business pointer and advances its epoch inside the Core SQLite transaction for the isolated schema. An over-limit member count holds its work before reservation, and the next admissible window can proceed. Business materialization checks the cumulative encoded receipt and wall-time budgets.
- Exact read-back and effective publication now use two SQLite transactions. A durable verification record binds the row-manifest digest and claim to the scope epoch. The pointer can advance only while that epoch, the Gold lease and the current Core proof still match. After interruption, reconcilable staged results keep the same payload and revision. The fourth claim is reserved for exact read-only reconciliation. Both identical recovery and stale-generation suppression were exercised across reopening the disposable checkpoint.
- The relevant Gold suites passed 31 cases with one physical test skipped. The physical test now uses the real three-grain adapter and the SQLite publication protocol together. It stages one physical grain, interrupts, reconnects and reconciles the remaining grains, then interrupts again after durable verification and checks the effective pointer on restart. The test requires an explicitly configured disposable `STAGE_A_CH_PROBE` endpoint. Its database name must match `stage_a_probe_<16 lowercase hex digits>`. The fixture uses `STAGE_A_CH_PROBE_HOST`, `STAGE_A_CH_PROBE_PORT`, `STAGE_A_CH_PROBE_DATABASE`, `STAGE_A_CH_PROBE_USER` and `STAGE_A_CH_PROBE_PASSWORD` from the process environment and checks the frozen host, disk and wall-time guards.

## UP-01 horizon and process-recovery fixtures

- Gold classifies an aligned 60 s or 300 s interval from the locally applied schedule, slot evidence and lifecycle clock, including intervals without a Core window. A complete slot list alone remains `WAITING` while the clock is short of the boundary. An applied metadata-only terminal receipt makes a full interval of explicit missing outcomes `MISSING_WINDOW`, and marks an interval that ends beyond the cutoff `TERMINAL_PARTIAL`. Reopen checks retained the classifications without creating Core windows, advancing the canonical cursors, or writing a Business result. For member-bearing intervals, Core still owns admission to the verified proof path.
- Silver-reported conflict and later Core suppression retain distinct conflict status and consume their expected slots without metric credit. A window containing only those claims reports `CONFLICTED_WINDOW`. A mixed fixture keeps the measured-zero slot as valid coverage and reports the network result unavailable when its expected coverage is incomplete.
- A child process abruptly exited before commit, after commit, and after writing immutable archive files before replacing the head. Disposable reopening verified atomic Outbox rows, settled horizon and measurement evidence, byte-identical V1 retry, and no premature head advance. All 43 tests in the affected Gold oracle, Gold state and UP-01 Outbox suites passed. These runs exercise FZ-02 and FZ-03 in isolation. Full source and integrated acceptance remains open.

## Runnable functional checkpoint

### Owner decision — Analytics Overview delivery

On 2026-11-27 the owner prioritized the four Overview KPI cards and the Priority Ranking, Traffic Pressure Heatmap and Historical Traffic Performance Trends datasets. M-01–08 remain in scope, including actual Fixed-Time physical verification and G-CAL. Actual Adaptive execution and acceptance are **DEFERRED_EXTERNAL_DEPENDENCY**. The approved trained checkpoints for A, B, C, D and M are unavailable. This deferral does not block Overview. Preserve the comparison contract and fail-closed treatment validation. Production acceptance, cutover, Spring and React implementation remain deferred.

The owner approved G-CAL screening on independent phase/trajectory reference evidence with false-high at or below 10% on normal-red cases and missed bottlenecks at or below 20%, reported for both durations. The approval covers the evaluation criteria. Scoring parameters and official severity publication remain subject to calibration evidence and owner approval.

### Source qualification and physical verification

- The retained original dataset reproduced all 53 missing queues. At A–West and B–South, SUMO confirms TLS-controlled U-turn connections for 13 and 30 samples. At C–South and M–South, the 7 and 3 upstream observations are within the configured sensing population with verified straight continuation into the terminal segment. The isolated route method v2 checks actual lane, road and position, an exact route suffix through the sensing segments, and one unambiguous lane-connected turn at the TLS. Outside-scope vehicles receive no queue credit. Ambiguity still suppresses queue.
- The isolated detector profile `stage_a_detector_geometry_v2` authenticates the actual network and detector files. The exact SUMO topology matched the catalog. All 69 detector IDs, lanes, offsets and lengths matched the configured geometry and fell within their lanes. The previous expected network digest is unchanged in the default profile and remains visible in the run manifest. It did not match the actual bytes under either LF or CRLF normalization.
- Qualified run `stage-a-70af99db82f146968a2d95c1abc88359` captured 1,500 original V1 events at 300 slots. The independent source reducer verified 5,100 queue samples. For the previously missing slots it observed queues of 3.5 m at A–West and B–South, 10.5 m at C–South and 17 m at M–South. The complete V1 direction payloads matched the previous run at the same coordinates. The old dataset was retained with its missing values.
- The authoritative memory policy separates the 2.5 GB startup/readiness reserve from the 1 GiB runtime floor. The isolated runners now enforce this distinction. With it, a disposable ClickHouse 24.3.18.7 probe verified the physical three-grain restart and reconciliation path. On the qualified run Kafka ACKed 1,500 events, Raw committed 1,500, Bronze accepted 1,500 as new with zero pending intents or integrity faults, and Silver marked all 1,500 events valid at change/invalidation prefixes 1,500/0. This probe does not substitute for the full integrated drain, typed row audit or independent Reader reconciliation.

### G-CAL screening

The first phase/trajectory reference cases with seeds 42/73 under nominal and heavy demand yielded no bottleneck positives. A phase-complete obstruction reproduction then yielded actual residual queues in the calibration seed 342 and independent holdout seed 373. At each duration the experiment has one positive window per split. None of the 12 screened combinations met both error limits on both durations in both splits. For 25/75 and a high threshold of 70, the 60s calibration false-high count was 4/12. For 50/50 and a high threshold of 60, the 300s calibration missed count was 1/1, and the holdout missed count was 1/1 at both durations.

For a new independent holdout, fix the candidate at 50% Occupancy and 50% Stopped Ratio with high threshold 52. The previously observed 60s and 300s data put the largest normal-red score at 51.354 and the smallest bottleneck score at 53.384. That separation was observed in a small development sample after screening and gives no official approval. The Moderate threshold of 40 remains the candidate from the Business Spec. Recommend the measured-empty rule only with full joint coverage, zero vehicle exposure and measured zero occupancy. Unknown or incomplete windows stay unavailable. Release of any official Pressure version still requires fresh holdout results and owner approval.

The fresh holdout for that fixed 50/50 candidate used seeds 473 and 573. At 60s it recorded 0/14 false-high cases and 0/1 missed bottlenecks. At 300s it recorded 0/17 false-high cases and 1/1 missed bottlenecks. The missed bottleneck score was 50.904116252821666. The 50/50 candidate with High 52 therefore failed the approved 300s screening target. These are small, direction-window samples, including one independently observed bottleneck per duration in the holdout. No official severity qualification follows from them.

The owner subsequently chose a common threshold and approved 75% Occupancy, 25% Stopped Ratio, Moderate 20 and High 29. The independent 673/773 holdout missed its only 300s bottleneck (score 25.71364814814815). The next common candidate, High 25.5, was fixed with owner approval before seeds 873/973 were captured. Across the 11 development seeds, false-high was 7/73 at 60s and 3/97 at 300s; missed was 0/4 at each duration.

The final common-threshold holdout (retained locally at `.pytest_cache/stage-a-pressure-75-25_5-final-holdout.json`) failed. False-high was 1/13 at 60s and 1/19 at 300s. At 300s the only bottleneck was missed, with Occupancy 3.859%, Stopped Ratio 87.02928870292887% and score 24.651572175732216. The full reference green was 225.01–264.01s with three entering vehicles and three residual vehicles. That phase crosses the 240s window boundary, so neither 60s window has a complete positive reference. A zero-positive split does not pass. Lowering the common threshold to 24.5 catches the bottleneck but gives 16/86 false-high at 60s across the 13 observed seeds, exceeding 10%. The 300s averaging and short phase-reference horizon create a demonstrated calibration conflict; unavailable reference labels remain excluded, never fabricated.

On 2026-11-28 the owner authorized testing duration-specific High thresholds (60s 25.5, 300s 24.5), weights 75/25 and Moderate 20. This authorizes evaluation, not official publication. Before inspecting new outcomes, fix seeds 1073 (normal), 1173 and 1273 (isolated obstruction), each at demand scale 3 for 600 seconds, as the new holdout. The existing 13 seeds become development evidence for this revised candidate. Both duration splits still require actual positive references, full joint measurement coverage and the unchanged error limits. If reference evidence is insufficient or targets fail, retain G-CAL open. Final weights, duration thresholds, empty policy and version still require owner approval.

That holdout also failed. At 60s, false-high was 9/68 (13.2353%) and missed bottleneck 0/6. At 300s, false-high was 6/56 (10.7143%) and missed 0/4. Each duration had one unavailable normal-red window. In seed 1273, C–South switched from E2 to lane Occupancy at samples 466–496: 269 E2 and 31 lane samples in the second 300s window. Strict method compatibility correctly suppressed that window. No reference label, missing observation or coverage rule was changed to pass calibration. The report is retained at `.pytest_cache/stage-a-pressure-duration-final-holdout.json`.

The owner then approved verification of fixed `lane_percent_v2` Occupancy across all archived inbound sensing lanes, requiring fresh calibration/versioning. Only the isolated Analytics launcher replaces its raw Occupancy evidence; it never changes the original V1 event. The profile `stage_a_detector_geometry_v3_fixed_lane` pins each lane and has digest `f5f2914e1c88a9c4aff8985158b95d919aabb1b77e69e58799bc78ae152d640a`. A missing or invalid lane read suppresses Occupancy without E2 fallback. Silver independently checks the profile digest, lane inventory against archived topology, method and raw sample cardinality before exposing it. Gold requires the calibrated Occupancy method and rejects a mismatched holdout definition. The shared provider, detector manager, canonical cycle and V1 serializer were not edited for this change.

Development captures use seeds 2042 (nominal), 2073 (heavy) and 2173 (heavy with independently observed obstruction), each for 600s. E2 development evidence remains separate. The first two runs each contain 3,000 original events and 10,200 raw lane Occupancy samples with one method. Their independent source oracle preserves one and 38 unavailable queue samples respectively; queue gaps are not inferred or filled. Silver archive verification accepted the real fixed lane inventory and sampled immutable evidence. The third run was interrupted at slot 527 during pause, with no resumable SUMO process/state and no completed reference document; it is retained and excluded from calibration. Resume uses a fresh run with the same seed. Official calibration and publication remain open.

### Native getter correction and fixed E2 qualification — 2026-11-29

The completed fresh seed 2173 run supplied 3,000 events and 10,200 lane observations, but source qualification found that the lane method above had misidentified native units. SUMO 1.27.1 [`Lane::getLastStepOccupancy`](https://github.com/eclipse-sumo/sumo/blob/v1_27_1/src/libsumo/Lane.cpp#L205-L208) returns [`getNettoOccupancy`](https://github.com/eclipse-sumo/sumo/blob/v1_27_1/src/microsim/MSLane.cpp#L3324-L3335), a ratio; E2 computes [percentage directly](https://github.com/eclipse-sumo/sumo/blob/v1_27_1/src/microsim/output/MSE2Collector.cpp#L913-L918). The Python lane docstring says percent and did not establish the actual native unit. A disposable one-vehicle probe independently confirmed 4 m / 27.64 m = 0.1447178002894356 native lane ratio (14.47178002894356%), while the 27.44 m E2 detector returned 14.577259475218659%. The retained probe is `.pytest_cache/stage-a-native-getter-result.json`.

The v3 fixed-lane arithmetic matched its encoded values but those values were not qualified percentages. That profile and its screening are invalid for G-CAL. All original files remain immutable. Silver and calibration now reject that profile rather than silently reinterpreting its values. Known SUMO v2 profiles also reject mislabelled lane fallback evidence; explicit legacy percent evidence outside those source profiles retains its wire semantics. The already verified 1,500-event source contains only E2 evidence (5,100 Occupancy and 1,500 Spillback), so its physical arithmetic, typed-column and lineage results are unaffected.

The corrected opt-in lane profile is `stage_a_detector_geometry_v4_fixed_lane`; raw `lane_fraction_v3` and `lane_ratio_v3` evidence keeps native fractions and derives percent/ratio values in Silver's shared sidecar verifier. Raw lane values outside [0,1] remain unavailable without clamping. A 60s capture produced 300 unchanged V1 events, 1,020 qualified Occupancy/Queue samples and 300 Spillback samples. The independent raw reducer and Silver archive verifier accepted its actual scope and evidence. This is source-unit verification, not G-CAL acceptance. In the three retained 600s lane runs, 91/461/464 approach samples had at least one native ratio above 1; that proposed scope cannot promise full-window coverage under the approved domain.

The owner therefore approved verification of fixed E2 Occupancy with no lane fallback, retaining all existing coverage and error limits. `stage_a_detector_geometry_v5_fixed_e2` pins the detector IDs and uses native E2 percentages; an incomplete E2 population remains unavailable. The isolated launcher reuses already captured E2 evidence and adds no lane polling for Occupancy. Its fallback lane Spillback evidence uses the explicit native-ratio method. No shared Realtime implementation was edited. Nine targeted profile, cardinality, native-unit, sidecar-compatibility and pressure-definition tests passed. Calibration uses fresh 600s Fixed-Time runs with seeds 42/73/342 (nominal/heavy/obstruction). The seed 42 run has all 3,000 events, 10,200 E2 Occupancy samples and 10,200 Queue samples qualified; Silver accepted its actual profile `3ada79ad168b56f1b60f29de9b9221ebaa61df7c1cb3c9a0151f989fc649a789`. Scoring parameters and publication remain unapproved.

All three fixed-E2 development runs completed with 3,000 events, 10,200 Occupancy samples and 10,200 Queue samples each. Seed 73 preserves two unavailable Spillback samples. At 80% Occupancy / 20% Stopped Ratio, High 25 (60s), High 20.4 (300s) and Moderate 20, development false-high is 4/66 and 5/63, with missed bottlenecks 0/3 and 0/2. The known weak legacy E2 300s case has score 20.493057740585773 at these weights, above the proposed High 20.4. This comparison retains an earlier hard case rather than using the invalid lane calibration.

On 2026-11-29 the owner approved fixing this candidate for a fresh independent holdout. Before collecting its outcomes, pin seeds 3073 (normal), 3173/3273/3373 (phase-complete obstruction), demand scale 3, duration 600s and fixed E2 profile above. The 10% false-high, 20% missed, fully scored reference and strict publication-coverage requirements remain unchanged. This authorizes the trial only; the final definition/version, empty-traffic policy and publication still require approval after evidence. The CLI accepts integer percentage weights in the existing metric domain [0,100]; its default exploratory grid is unchanged.

### Qualified physical drain and restart — 2026-11-28

The retained qualified run completed the sequential physical path through Kafka, Raw, Bronze, public Silver, Core, Business and ClickHouse. Gold finalized five 60s windows and one 300s window, with 138 immutable rows (17 directions, five intersections and one network per window). The independent physical oracle (retained at `.pytest_cache/stage-a-e2e-70af99/gold-oracle.json`) reconciled source arithmetic, all 138 typed rows and exact event-ID/payload-hash lineage. Each duration has 1,500 verified members; all 5,100 queue and Occupancy samples were qualified. At drain, pending Core/Business work, holds and faults were zero.

The physical restart (retained at `.pytest_cache/stage-a-e2e-70af99/gold-restart.json`) retained all six published results and the exact replay capture, with zero canonical member reads and no recomputation. It made one discovery, one schedule and one measurement tail request. Recovery now loads active persisted lane faults so a successful retry clears the prior process's fault. The targeted coordinator suite passed three tests.

The frozen replay `1e057cd242293cdb90f8c6ea1f96bb4c0f140c7868e18ebb5f65033137779c8e` completed in its separately allocated checkpoint and namespace with 138 published rows, 3,000 verified memberships and zero pending work, holds or faults. The independent physical oracle passed for every row and typed column. Across all six effective windows the replay exactly matched the original Core input hash, Business payload hash and row-manifest hash. Retained artifacts are `gold-replay.json`, `gold-replay-oracle.json` and `gold-replay-equality.json` under `.pytest_cache/stage-a-e2e-70af99`.

On a separate disposable source/checkpoint copy, withdrawal of one complete measurement advanced only the affected 60s and 300s results from revision 1 to 2. A replacement on another effective identity then explicitly removed one Occupancy component while retaining its other genuine raw evidence, advancing those scopes to revision 3. Both drains reached zero backlog and passed the full physical oracle, including unavailable values and typed columns. All six Core proofs and all 1,500 original V1 payloads/hashes were unchanged. The previously captured replay rejected the advanced archive head. The probe's attempted restoration after a terminal withdrawal was correctly rejected; no tombstone was resurrected. These are component/record withdrawal and replacement checks, not fabricated corrected numerical observations. Results are retained in `gold-withdrawal*`, `gold-replacement*`, `old-replay-head-rejected.txt` and `physical-correction-proof.json`. Pressure qualification and deferred production/performance acceptance remain open.

After the source changes, a differential run compared the default provider against the exact `05c592d` source over 224 combinations of occupancy, detector availability, lane movement, jam, route index and quality collection. Direction outputs, Spillback outputs and quality flags matched. A direct payload admission check on retained qualified observations produced 24,871–25,720 bytes per 60s result and 26,240 bytes for the 300s result with candidate pressure and method metadata, within the existing 32 KiB result cap. This check establishes admission size and does not replace physical publication verification.

| Package | Implemented and verified at this checkpoint | Remaining evidence |
|---|---|---|
| UP-01 | Qualified run: 1,500 original V1 events at 300 slots, 22 schedule segments and 1,500 immutable measurement revisions. The dedicated Kafka/Raw/Bronze/Silver path drained all 1,500 events; Gold consumed the public Silver receipts. | Broader source adoption and operational acceptance remain gated. |
| UP-02A/B | Qualified v2 evidence reconciled 5,100 Occupancy, 5,100 Queue and 1,500 Spillback samples. The old 53 missing queues remain missing in the original capture; the qualified recapture supplies actual raw evidence for those coordinates. Physical Gold arithmetic and lineage passed. | Pressure weights, duration thresholds, empty-traffic policy and version require G-CAL and final approval. |
| A-I01–03 | Terminal evidence made full member-bearing windows eligible without fake events. One bounded public Silver traversal per window serves all metrics and grains. Six physical results, 138 rows and typed columns reconciled. Restart and separate-namespace replay passed. | Official calibrated Pressure publication and broader acceptance remain gated. |
| A-I04 | Physical Gold Reader verified catalog, selected 60s/300s results, three KPI values, five ranking rows, 25/5 heatmap cells and intersection trends. It reads only pinned Gold revisions and exact physical manifests. | Official High-Pressure Count, ranking scores, heatmap scores and persistence require G-CAL. |
| A-I05 | The implemented comparison path validates pinned manifests and actual treatment evidence before computing matched effective Gold summaries. | Actual Adaptive execution/acceptance is DEFERRED_EXTERNAL_DEPENDENCY by owner decision. |
| A-I06 | Physical restart, frozen replay, replacement, terminal withdrawal and old-archive-head rejection passed. All six Core proofs and original V1 identities stayed unchanged; only the two affected scopes advanced revisions. | Calibrated Pressure replay and broader operational acceptance remain open/deferred respectively. |
| A-I07 | The finite 1,500-event workload drained through Kafka to Gold with zero pending/blocked work. Independent values, typed columns and event/payload lineage reconciled for five 60s and one 300s window. | G-CAL and final pressure-dependent verification remain open. Representative performance and operational acceptance are deferred. |

Core retains original event-ID proof order. Stage A groups up to eight contiguous change sequences and lets the public Silver reader enforce its lower configured caps. With a three-entry fixture cap, 12 members required four page requests and produced the same proof digest as 12 single-member requests. The isolated 60-second per-work deadline still applies to the original fixture entry point. The runnable drain uses its explicit wall budget and releases an unsealed claim on expiry. Projection encoding on the retained dataset produced 18,218–20,254 bytes for the 60-second windows and 99,034 bytes for the 300-second window before optional window context. The raw 300-second projection was 252,798 bytes. The original durable 256 KiB cap still applies to compressed bytes. The 600-slot, five-intersection source cap admits at most 3,000 initial measurement receipts plus schedule pages below the existing 4,096-receipt and 32 MiB bounds.

The expanded suites recorded 48 passes and one skipped physical ClickHouse test. A separate affected Core/Foundation run recorded 47 passes, including tests that overlap the expanded suite. The Docker Linux pipe was absent, and the session had no `STAGE_A_CH_PROBE*` configuration. No physical acceptance was recorded. The pinned catalog matched the actual SUMO network. Its detector profile declares a different expected file hash, which remains visible in the source manifest and blocks any assumption of broader detector/source qualification.

In a later checkpoint, Docker Linux became reachable. A dedicated ClickHouse 24.3 container published only on loopback. Available host memory fell to 1,651,863,552 bytes after launch, so the probe stopped its container before creating the test database or writing probe data. Physical acceptance remains open. No separately provisioned `STAGE_A_CH_PROBE*` endpoint was configured in the session.

The correction command commits a replacement or withdrawal against the last accepted measurement digest and exports it with the original V1 event unchanged. The source oracle verifies every measurement revision and both predecessor links, then computes expected metrics from the effective revision. The fixture verifies a corrected zero and an explicit withdrawal and rejects a damaged index. The Gold coordinator regression verifies both changes fence the previous result, publish a new revision with the same Core proof, and produce identical effective rows on replay. The unchanged actual Outbox still matches its recorded source counts.

## Reproduce the disposable physical validation

Run from the repository root with the existing DE and Visualize dependencies, SUMO and `psutil`. Use a new ignored scratch directory. Require the 2.5 GB startup/readiness reserve, the 1 GiB runtime floor and 512 MiB free scratch disk. Each worker runs in the foreground. Record its counters in a second terminal and stop that worker after it drains before starting the next one. Use the dedicated stack and confirm its ports are free before starting it.

1. Use the retained Outbox where available, or make a new fixed-time capture. Keep the JSON output with run ID, generation, topology and manifest digest.

   ```powershell
   $scratch = (New-Item -ItemType Directory -Path (Join-Path .pytest_cache ("stage-a-verify-" + [guid]::NewGuid().ToString("N")))).FullName
   python -m Visualize.tools.stage_a_source capture $scratch --duration 300 --seconds 300
   python -m Visualize.tools.stage_a_source export $outbox
   python -m de.gold_runtime.stage_a_oracle $outbox
   ```

   Set `$outbox` and `$archive` from the launcher output. For the retained local dataset, the archive is `.pytest_cache/stage-a-schedule-xj1wv3tl` and the Outbox is its `scheduled-outbox.sqlite3`. Use a resolved absolute path for `$archive`.

2. Start Kafka and ClickHouse using a new Compose project. This stack uses Kafka port 39092 and ClickHouse HTTP port 18124. Check the existing V1 topic and copy the cluster ID printed by the container into `$clusterId`.

   ```powershell
   $project = "stage-a-" + [guid]::NewGuid().ToString("N").Substring(0,8)
   docker compose -p $project -f docker-compose.v1-acceptance.yml up -d --wait kafka clickhouse
   docker compose -p $project -f docker-compose.v1-acceptance.yml run --rm init
   docker compose -p $project -f docker-compose.v1-acceptance.yml exec kafka /opt/kafka/bin/kafka-cluster.sh cluster-id --bootstrap-server kafka:9092
   python -m Visualize.tools.stage_a_source deliver $outbox --bootstrap localhost:39092 --cluster-id $clusterId
   ```

3. Apply the existing V1 migrations to this ClickHouse only. Run Raw until `http://localhost:18097/cutover-ready` reports caught up and `/health` accounts for all 1,500 durable events.

   ```powershell
   $env:K4_CLICKHOUSE_HOST = 'localhost'
   $env:K4_CLICKHOUSE_PORT = '18124'
   python -m de.scripts.migrate_clickhouse --v1-bronze
   python -m de.scripts.migrate_clickhouse --v1-silver
   $env:DE_V1_RAW_BOOTSTRAP_SERVERS = 'localhost:39092'
   $env:DE_V1_RAW_CLICKHOUSE_HOST = 'localhost'
   $env:DE_V1_RAW_CLICKHOUSE_PORT = '18124'
   $env:DE_V1_RAW_LEDGER_PATH = Join-Path $scratch 'kafka_raw_v1/ledger.sqlite3'
   $env:DE_V1_RAW_HEALTH_PORT = '18097'
   python -m de.kafka_raw.v1_main
   ```

4. Run Bronze then Silver with their own disposable checkpoints. Save Bronze `/health` once partitions reach the retained Raw boundary. Save Silver `/health` once it reaches the resulting Bronze prefix. Retain both SQLite checkpoints and ClickHouse tables for Gold.

   ```powershell
   $env:DE_BRONZE_RAW_LEDGER_PATH = $env:DE_V1_RAW_LEDGER_PATH
   $env:DE_BRONZE_CHECKPOINT_PATH = Join-Path $scratch 'bronze_v1/checkpoint.sqlite3'
   $env:DE_BRONZE_CLICKHOUSE_HOST = 'localhost'
   $env:DE_BRONZE_CLICKHOUSE_PORT = '18124'
   $env:DE_BRONZE_HEALTH_PORT = '18098'
   python -m de.bronze.main

   $env:SILVER_V1_BRONZE_PATH = $env:DE_BRONZE_CHECKPOINT_PATH
   $env:SILVER_CHECKPOINT_PATH = Join-Path $scratch 'silver_v1/checkpoint.sqlite3'
   $env:SILVER_CLICKHOUSE_HOST = 'localhost'
   $env:SILVER_CLICKHOUSE_PORT = '18124'
   $env:SILVER_V1_ARCHIVE_ROOT = $archive
   $env:SILVER_HEALTH_HOST = '127.0.0.1'
   $env:SILVER_HEALTH_PORT = '18096'
   python -m de.silver.main
   ```

5. On that disposable ClickHouse server, allocate a database named `stage_a_probe_<16 lowercase hex digits>` and set the six `STAGE_A_CH_PROBE*` variables named in the physical probe above, including the opt-in. Set `$runId`, `$generation`, `$topology` and `$manifest` from the capture. Run the drain, record its JSON, and take `$runKey` from the catalog. The oracle fails if any of the six physical windows, 138 rows or physical metric values differ. Save the `replay_capture` object from the drain JSON and pass it using `--replay-capture` on a separately allocated checkpoint to run the frozen rebuild.

   ```powershell
   $gold = python -m de.gold_runtime.stage_a allocate $scratch
   python -m de.gold_runtime.stage_a drain --checkpoint $gold --run-id $runId --generation $generation --topology $topology --manifest $manifest --seconds 1800
   python -m de.gold_runtime.stage_a catalog --checkpoint $gold
   python -m de.gold_runtime.stage_a read --checkpoint $gold --run-key $runKey --duration 60 --start 0 --end 300
   python -m de.gold_runtime.stage_a read --checkpoint $gold --run-key $runKey --duration 300
   python -m de.gold_runtime.stage_a_oracle $outbox --checkpoint $gold
   python -m pytest de/tests/gold_runtime/test_stage_a_business_clickhouse.py -q
   ```

   For a ClickHouse service explicitly bound to loopback, omit `STAGE_A_CH_PROBE_PASSWORD` when the test user uses no password. Windows may omit empty variables when it starts a child process. Other hosts still require the explicit password variable.

   For physical replay verification, allocate a new checkpoint, pass the saved capture document to drain, and use the returned replay ID for the Reader and oracle. Use the original run coordinates and matching pressure definition when the capture included one.

   ```powershell
   $replay = python -m de.gold_runtime.stage_a allocate $scratch
   python -m de.gold_runtime.stage_a drain --checkpoint $replay --run-id $runId --generation $generation --topology $topology --manifest $manifest --seconds 1800 --replay-capture $captureManifest
   python -m de.gold_runtime.stage_a_oracle $outbox --checkpoint $replay --replay-id $replayId
   ```

   Capture the output revisions, result and manifest hashes, duplicate/conflict outcomes and remaining work. The full pipeline run can be staged sequentially while Kafka and ClickHouse retain their durable data.

6. On a designated disposable validation copy, qualify correction or withdrawal against the currently effective measurement digest. Supply the actual replacement evidence for `--evidence`, or exercise withdrawal with `--withdraw` on that copy. Preserve the original retained capture. Run the same Gold drain and oracle again. Check that the affected window revision advances and its Core input proof is unchanged. A frozen replay captured before the correction must reject the advanced archive head. A replay pinned after correction must match the new effective rows.

   ```powershell
   python -m Visualize.tools.stage_a_source correct $disposableOutbox --event-id $eventId --previous-digest $measurementDigest --withdraw
   python -m de.gold_runtime.stage_a drain --checkpoint $gold --run-id $runId --generation $generation --topology $topology --manifest $manifest --seconds 1800
   python -m de.gold_runtime.stage_a_oracle $disposableOutbox --checkpoint $gold
   ```


The physical Gold Reader selected the latest 60s window (240–300s) with Moving Speed 42.09082984181393 km/h, Stopped Ratio 53.35463258785943% and Worst Queue P95 13.5 m at B–South. The 300s window gave 45.040847467873434 km/h, 62.527716186252775% and 7 m at A–South. Both selections retained the fourth KPI as CALIBRATION_REQUIRED. The Reader returned five ranking rows at each duration, 25/5 heatmap cells and 100/20 intersection trend metric points. Full output is retained at `.pytest_cache/stage-a-e2e-70af99/gold-overview.json`. Shape verification does not qualify unavailable Pressure values.
