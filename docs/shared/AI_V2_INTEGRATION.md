# AI v2 integration into final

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
