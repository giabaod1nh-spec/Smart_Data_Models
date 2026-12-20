# Development guide for the V1 stack

Start with [the documentation index](README.md) and [the project README](../../README.md). Review date is 2026-12-17.

## Source boundaries

The active transport is `traffic.observations.v1`. Projector writes Orion current state. Raw V1 persists transport lineage before commit. Bronze resolves semantic events. Silver validates measurement sources. Gold computes and publishes historical metrics. Spring serves application data and commands. React displays API evidence and development live telemetry.

Use the current [ports](SERVICE_PORTS.md), [runtime manifest](FINAL_RUNTIME_MANIFEST.md) and [AI specification](../../AI_Control_Traffic_Light/TRAINING_OVERVIEW.md). Phase documents and V2/Gold M1 contracts retain historical scope.

## Local workflow

```powershell
Set-Location D:\DO_AN_TTTN_v1\Smart_Data_Models
task stack
```

Then use separate terminals for `task spring`, `task sumo` or `task sumo-ai`, and `task fe`. PostgreSQL and compatible model files are separate prerequisites. When Docker is already owned by another checkout, use the shared-artifact workflow from the project README rather than starting conflicting fixed-name containers.

## Contract changes

1. Identify the source definition, units, run identity and affected consumers.
2. Update the appropriate schema, builder, consumers and fixtures together.
3. Preserve retry bytes and event identity unless a versioned change explicitly requires otherwise.
4. Verify both realtime projection and analytical semantics at their own boundaries.
5. Update current documentation and label retained historical material.

## Verification layers

| Layer | Existing entrypoints | Boundary |
|---|---|---|
| Python DE | `python -m pytest de/tests -q` | Default `pytest.ini` test path |
| AI and runtime | `python -m pytest AI_Control_Traffic_Light/tests tests/test_ai_final_integration.py tests/test_runtime_lifecycle_compatibility.py -q` | Explicit collection |
| Contracts | `python -m pytest contracts/tests -q` | Schema and identity checks |
| Architecture | `python -m pytest tests/architecture -q` | Explicit collection |
| Spring | `server/mvnw.cmd test` from `server/` | Java 21, live-tagged checks excluded by default |
| Frontend | `npm.cmd test` and `npm.cmd run build` from `frontend/` | Component/unit checks and TypeScript/Vite build |
| Runtime health | `task check` | Dependency and service readiness |
| Research API concurrency | `python scripts/verify_analytics_concurrency.py` and `python scripts/verify_comparison_concurrency.py` | Existing authenticated local Vite/Spring/ClickHouse |

Each command has dependency and environment requirements. The local acceptance scripts use existing selected run IDs and save evidence in the workspace. Their success is specific to that dataset. Real-SUMO opt-in tests, training and `task experiment:pair` can be expensive. Estimate workload before running them. No test, service startup or simulation was run as part of this documentation-only update.

## Handover

Keep required code, migrations, XML configuration and tests in the same reviewed revision. Checkpoints may be distributed separately with compatible metadata and hashes. Record the source revision and artifact identities used in an experiment. Preserve local dirty work and persistent runtime data.
