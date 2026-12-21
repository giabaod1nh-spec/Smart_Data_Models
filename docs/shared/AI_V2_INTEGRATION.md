# AI v2 integration into final

This is a dated integration and recovery log. The current algorithm specification is [TRAINING_OVERVIEW.md](../../AI_Control_Traffic_Light/TRAINING_OVERVIEW.md), and current deployment is in [FINAL_RUNTIME_MANIFEST.md](FINAL_RUNTIME_MANIFEST.md). Earlier pending statements describe the state at that milestone. Later completed-pair evidence remains bounded to its recorded workload.

Base: `final` at `70c0b20ec1dad8f5516c7a495b6ab64286f696c3`.
Feature: `AI_Control_Traffic_Colab_Fix` at `02134c6d6f05dee23843a6def8c57dcf643d0b00`.

## Resolution

- Retain final's ArrivalClock, request identities, retry handling, baseline ownership,
  route/behavior generation, measurements, and run lifecycle. Training stochastic
  demand uses seeded Poisson ArrivalClocks. Curriculum scales profile-minus-baseline
  demand, including explicit rate profiles, without changing baseline demand.
- Combine the backend constructor options. Training passes its step length per backend,
  without changing global environment variables, and derives decision cadence from
  SUMO's actual step. Defaults fit final's 420-second end and 120-second warm-up.
- Keep RL v2's masked two-action controller and 73-value observation. Exclude the
  feature branch's incompatible 41-input/four-action weights and old sample log.
  `RL_MODELS_DIR` selects compatible checkpoints; failed activation retains the
  previous control mode. Temporary random/smoke weights are never installed as a policy.
- Update the frontend consumer to `averageWaitingVehicles`, with vehicle units,
  and remove the obsolete EXTEND action from its explanation.
- Include existing untracked frontend, lifecycle, analytics, and migration dependencies
  that committed final already references. These are copied from the original working
  checkout; its tracked edits, other untracked work, runtime data, and research outputs
  are not imported. The original checkout remains on final with its work intact.

## Historical capture repair

The selected canonical/publisher checks initially reported six topology mismatch
failures. The historical Phase 2 capture is now paired with the byte-identical catalog
from the commit that introduced it. See `phase-2/fixtures/current-sumo-cycle.provenance.md`.
The recorded measurements, current network, and current generated catalog are unchanged.

## Validation on Windows

- Focused AI, demand, retry/removal, behavior/conditions, measurement, and
  observation/control contract checks: the combined run passed 145 tests and skipped
  six opt-in real-SUMO tests, with six stale-capture failures. After the archive repair,
  both affected suites passed all 27 tests, including all six prior failures.
- Runtime lifecycle checks: registry migration, ownership/fencing, heartbeat,
  reconciliation, and projector diagnostics pass. The unrelated Gold/Silver
  end-to-end acceptance is outside this integration's validation boundary.
- Frontend: TypeScript build check passes; four focused control test files pass
  all 27 tests; Vite production bundle builds (existing chunk-size advisory).
- Real SUMO: fixed, actuated, max-pressure, independent DQN, cooperative DQN each
  pass one 120-simulated-second run (20-second warm-up). Fixed took 22 seconds of
  wall time; the other four took 89 seconds total. Learning modes validate finite
  updates, time-limit bootstrap, and checkpoint save/reload.
- Actual runtime mode: one 30-simulated-second check passes missing-model fallback,
  ADAPTIVE activation/deactivation with temporary untrained checkpoints, five agents,
  V1 canonical observations, analytics completion, and shared vehicle subscriptions.
- Pytest reports the existing unknown `asyncio_mode` configuration warning in the
  selected Python environment. No live Kafka, Orion, ClickHouse, or Spring publication
  acceptance, full training, or traffic-policy performance claim is made.

## Reproduce focused integration checks

From the repository root, using a Python environment with Visualize and AI requirements:

```powershell
New-Item -ItemType Directory -Force .pytest_tmp | Out-Null
python -m pytest AI_Control_Traffic_Light/tests tests/test_ai_final_integration.py tests/test_runtime_lifecycle_compatibility.py -q --basetemp=.pytest_tmp/ai-local
cd frontend
npm.cmd run build
npm.cmd test -- src/__tests__/adaptiveControlMetric.test.tsx src/__tests__/manualTrafficLightControl.test.tsx src/__tests__/controlApi.test.ts src/__tests__/controlClosedLoop.test.ts
cd ..
# Opt-in short SUMO acceptance; does not publish to the live data stack.
$env:RUN_SUMO_RL_INTEGRATION = '1'
$env:LIVE_STREAM_ENABLED = 'false'
python -m pytest AI_Control_Traffic_Light/tests/test_sumo_v2_integration.py AI_Control_Traffic_Light/tests/test_runtime_compatibility.py -q --basetemp=.pytest_tmp/sumo-local
```

Full model training and evaluation are separate, as requested. Follow the AI README;
short smoke checkpoints demonstrate compatibility only and are not production policies.

## Experiment runtime repair (2026-12-07)

The experiment checkout now includes the Research analytics controller, DTOs,
repository and service that previously existed only as untracked files in the
original checkout. These restore `/api/analytics/runs` and its dataset routes.
Missing static/API routes return 404 rather than the catch-all 500. Missing DQN
checkpoint files return 409 with the model-directory explanation; failed
activation retains the previous control mode.

Use `task sumo-shared` with an already running Docker stack, or `task sumo-ai`
to start ADAPTIVE directly. The shared launcher checks the existing run bind
mounts and directs the runtime's artifact root there. It does not recreate
containers, reset offsets or remove persistent state. Starting a second runtime
while another runtime owns the shared registry is rejected by its existing fence.
`--control-mode ADAPTIVE` now applies after TraCI/signal initialization and before
registry activation; the initial mode is recorded in the immutable run manifest.

The local policy was copied byte-for-byte from
`C:\Users\ADMIN\Downloads\models-20261206T124431Z-1-001\models` into
`AI_Control_Traffic_Light/models`. All five metadata files identify
`rl-v2-link-pcu`, 73 inputs, two actions, 14,400 training decisions and hidden
layers 128/64/32. No random validation weights were installed and no retraining
was performed. Checkpoints are local files and must be supplied in another clone.

Runtime evidence and the paired seed-101 normal-demand evaluation are saved in
`Visualize/artifacts/ai-acceptance/`. The short comparison used 120 simulated
seconds, a 20-second common fixed warm-up and 0.1-second simulation steps, with
the trained cooperative policy loaded for inference. This is a small diagnostic
sample, not an Official TCCS experiment or a policy-superiority claim. The normal
live runtime retains its configured step and 120-second warm-up defaults.

The initial incorrectly isolated run `817bdb05-9418-41a6-b3f2-c34c89e02459`
was retained as INCOMPLETE. Its generation 1 belongs to the experiment's original
registry, not the shared live selector. Its final artifacts and a consistent
`terminal_registry.sqlite3` snapshot were archived together. The archive reader
accepts this fallback only when the primary registry has no row for that run,
the archived row is terminal, and its original generation and immutable manifest
identity match. It never changes the live selection or renumbers history.

`docker-compose.shared-ai.yml` mounts only this reader file into the existing
Silver/Gold containers. Existing images, checkpoints and data mounts are retained.
`task stack-shared` reapplies the override using the existing Projector's Compose
project labels; use it if those processors are later recreated from the original
Compose file. Recreating them without the override would lose the terminal
archive reader needed for the initial orphan run. No original-checkout source
files were edited.

### Verified repair results

- 25 focused Python tests passed (AI/runtime lifecycle, missing-model API and
  terminal archive authority); 10 Spring controller/service tests passed.
- Authenticated requests through Vite/Spring returned 200 for the run catalog,
  the originally failing historical network endpoint and control-mode changes.
- The trained live run `becd79d0-c2b8-43b8-878e-3a22e69a9866` started directly in
  ADAPTIVE and completed 30 simulated seconds at the normal runtime step of 0.01 s.
  All five agents produced finite Q-values; FIXED/ADAPTIVE switches returned 200.
  Runtime logs show phase switches completing through yellow transitions.
- SUMO and Projector selected the same run. Its final manifest is COMPLETE with
  zero failed cycles; all 153 durable outbox messages are ACKED.
- Its DIAGNOSTIC network rows reached PUBLISHED (observed revision 26) and were
  read through `localhost:5173/api/analytics/runs/{runId}/network`. This short run
  does not have an Official post-warm-up evaluation. Evidence is in
  `live-acceptance.json`, `published-analytics.json`, `checkpoint-hashes.json` and
  `adaptive-startup.log` under `Visualize/artifacts/ai-acceptance/`.
- The seed-101 diagnostic pair had 3186.2 versus 2586.5 vehicle-seconds of waiting
  (fixed/cooperative), but 33 versus 32 completed trips. Its 120-second duration,
  20-second warm-up, 0.1-second step and single seed do not establish superiority
  or represent an Official TCCS comparison. No longer runs or retraining occurred.

## Full comparison preparation and route seed applicability

`route_generation_seed` is not populated by this runtime because preparing its
route files is deterministic: `actuators.demand_inputs.runtime_route_files` removes
baseline-owned flows and applies configured vehicle behavior without random
sampling. `ScenarioDemandActuator._pick_route_vtype` separately derives OD/type
choices from its real `demand_seed`, source ID and request sequence; SUMO's own
randomness uses `sumo_seed`. Assigning an arbitrary value to the unused route
generation seed would misstate provenance.

New manifests therefore retain the null seed and add `route_generation` evidence:
the explicit deterministic method, NOT_APPLICABLE seed applicability, hashes of
the actual runtime route bytes, route-preparer and demand-actuator implementation
hashes, actual demand seed and stochastic-demand flag. Preparation occurs before
the manifest identity is frozen. No old manifest or publication is rewritten.

The comparison policy accepts a missing route seed only when both runs contain
this complete, matching deterministic evidence. Two legacy nulls remain unknown;
different prepared routes or demand identities remain incompatible. Full OFFICIAL
intervals, matching cutoff, network, demand, composition and measurement settings
are still required. A read-only `/api/analytics/comparison-policy` endpoint lets
the launcher reject an outdated Spring process before starting expensive runs.

`task experiment:check` performs preflight only. `task experiment:pair` runs a new
420-second FIXED/ADAPTIVE pair, with common warm-up 120 s and step 0.01 s, saves
checkpoint hashes and run IDs, waits for published OFFICIAL results, checks the
comparison endpoint and prints a Dashboard URL selecting the exact new pair.
`scripts/run_official_comparison.py --resume <evidence directory>` continues
publication checks without repeating completed simulations. No traffic parameters
or model weights are retuned. Restart Spring before using these commands.

For this change the user requested code fixes and commands only. Validation used
route-file preparation, manifest tests, launcher mocks and Spring tests; **no new
SUMO simulation or 420-second pair was run**. End-to-end acceptance of the full pair
remains pending the user's run. Existing short-run evidence above remains a
separate integration check.

## Recovery of a retained archive blocking the full pair

The user's full Fixed run `f9a224d5-0218-41b1-9de3-807356f2ada1` completed 420 s
and acknowledged all 2,103 messages. Silver was blocked earlier in the ordered
journal by run `a4be88e3-1736-4943-b10d-e1b5d01cbdf4`, whose complete archive and
generation-2 registry row existed only in the experiment's local artifact root.

The complete historical run directory and a consistent SQLite backup of its
original terminal registry were restored to the Docker-mounted archive. File
hashes, immutable manifest identity, original generation/status and container-side
archive resolution were verified before accepting recovery. The shared live
registry, source offsets and frozen obligations were not rewritten. Recovery
evidence is in `Visualize/artifacts/official-comparisons/20261207T084754Z/`.

On Windows, `task sumo` now uses the same shared-authority launcher as
`task sumo-shared`, preventing another checkout-local publisher from creating
records whose archive is invisible to the shared consumers. Publication polling
now prints a processor-progress heartbeat and retries temporary 429/502/503/504
or connection failures without repeating a completed simulation. Authentication
and other non-retryable HTTP failures still stop explicitly. Launcher regressions
cover the heartbeat, temporary API failure and authentication behavior.

Recovery verification: Bronze/Silver/Gold all reached journal position 34221,
both processors became READY and backlog reached zero. Fixed run `f9a224d5...`
published revision 123 with `official_evaluation_status=AVAILABLE`, actual cutoff
420 s and matching OFFICIAL evaluation/network windows [120,420). Authenticated
Spring requests returned 200 for both datasets. Waiting, travel, throughput and
completion metrics are AVAILABLE; spatial queue retains its original PARTIAL
quality (`QUEUE_ENVELOPE_CENSORED_OR_LOWER_BOUND`). Evidence is saved as
`fixed-official-after-recovery.json` and `fixed-official-kpis-after-recovery.json`.
The original comparison launcher had exited during recovery; it can continue the
saved pair with `--resume` without repeating the completed Fixed run. No new SUMO
simulation was started by the recovery work.

## Long-run session recovery and completed pair

Adaptive `ff7f76ef-8f49-4ac5-baed-692b80ee46d1` completed 420 s on the user's run,
then the launcher received HTTP 401 when querying publication. A fresh session
read its OFFICIAL result successfully. `SpringSession` now refreshes credentials
once on a 401 GET within the configured `/api/` origin, then retries that read
once. Bad login or a second 401 still fails. It never retries control mutations,
sends credentials to other origins or changes server authentication policy.

`--resume <saved pair> --results-only` requires both run manifests to be COMPLETE
with their expected modes and cannot start a missing run. Collection was completed
using this mode; no simulation was repeated. The saved comparison API response has
`compatible=true`, empty incompatibility reasons, Fixed revision 123 and Adaptive
revision 57. Both have OFFICIAL metrics for [120,420) s. Waiting, travel, throughput
and completion are AVAILABLE; queue is PARTIAL for both, with the original quality
warning retained. `comparison.json` and `dashboard-url.txt` are saved in
`Visualize/artifacts/official-comparisons/20261207T084754Z/`.

All 16 launcher tests passed, including bounded re-login, credential failure,
second-401 termination, origin/mutation restrictions and results-only no-rerun
behavior. Live authentication recovery was also verified against Spring using a
session without cookies. This one scenario/seed pair supports a paired result,
not general policy-superiority conclusions.

## Documentation alignment on 2026-12-17

The shared index, architecture, runtime ports, API specification and AI training overview now describe the working-tree V1 stack. Runtime AI uses masked Double DQN, 73 observation values, two actions, Huber loss, soft target updates and delta stopped-PCU reward. Training YAML uses 0.1-second steps, while the full OFFICIAL pair launcher explicitly uses 0.01-second steps. The direct live telemetry proxy is documented alongside Spring application APIs.

The Gold memory runbook retains December 15 SQL/API acceptance measurements. This alignment performed source, schema-reference and documentation checks only. It neither repeats those runtime tests nor establishes new policy-effectiveness evidence. Existing local artifacts and untracked implementation files still need explicit preservation in a release.
