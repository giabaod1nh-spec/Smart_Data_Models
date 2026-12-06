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
