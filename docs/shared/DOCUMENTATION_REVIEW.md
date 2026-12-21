# Documentation source review

Review date is 2026-12-17. Reviewed checkout is `codex/integrate-ai-v2` at `2f406d49e671ea451c028bafa53ade77cf4ceebe` plus its existing working-tree changes. This is a source-alignment record for the documentation-only update.

## Entry points

- [Documentation index](README.md)
- [Current architecture](SYSTEM_ARCHITECTURE.md)
- [V1 integration specification](V1_INTEGRATION_COMPLETION.md)
- [Runtime manifest](FINAL_RUNTIME_MANIFEST.md)
- [AI implementation specification](../../AI_Control_Traffic_Light/TRAINING_OVERVIEW.md)
- [Research OpenAPI](../../contracts/analytics-api-v1.openapi.yaml)
- [Control command OpenAPI](../../contracts/control-command-v1.openapi.yaml)

## Alignment decisions

The task workflow, V1 observation schema and source implementation define the current architecture. Phase snapshots and V2/Gold M1 contracts retain historical scope. They no longer serve as current startup instructions. Existing wire JSON schemas were preserved.

AI is documented as masked Double DQN with 73 inputs, two actions, Huber loss, soft target updates, action masking and delta stopped-PCU reward. Defaults are sourced from the current YAML and CLI. Training step 0.1 s is distinguished from the full OFFICIAL launcher step 0.01 s. Topology-derived neighbors replace the obsolete fixed neighbor table.

The Research OpenAPI describes the five implemented GET routes, all eight Research DTO records, purposes, dataset IDs, filters, pagination, session authentication and publication/comparison outcomes. The command OpenAPI reflects body idempotency, optional X-Request-Id, the HTTP 202/200 response behavior and current command-status DTO. The source JSON command schemas are unchanged.

The Dashboard's development live telemetry proxy is recorded alongside Spring application and command APIs. Current worker ports, profiles, migration 011, persisted authority and shared-checkout limits are documented.

## Checks performed

- Parsed both OpenAPI YAML files and resolved all internal/external schema references.
- Matched Research routes to `ResearchAnalyticsController`.
- Matched Research DTO properties to `ResearchAnalytics` records and purpose/dataset enums to the service.
- Matched command status fields to `ControlCommandStatusResponse` and auth/header behavior to controller/security source.
- Checked relative file links in the changed and new Markdown set.
- Ran `git diff --check`.
- Compared an aggregate SHA-256 over 2159 tracked/nonignored non-document files before and after the update. The two intended OpenAPI documentation files were excluded from that protected set. Source/configuration hashes were identical. Pre-existing dirty/untracked implementation work was retained.

A dedicated OpenAPI meta-schema validator is not installed in the available Python environments. Validation here covers YAML structure, references and the explicit source-parity checks above. No dependency was installed and no network lookup was used.

## Unchanged boundaries and outstanding handover work

No runtime source, configuration, JSON schema, checkpoint, model weight or data file was edited by this update. No services were restarted, migrations applied, tests/builds run or simulations started. The source/spec/link checks do not substitute for runtime acceptance.

Pre-existing untracked implementation dependencies still require deliberate release inclusion. Several historical documents reference implementation files absent from the checkout and are now labeled as historical references. Checkpoint distribution, clean-clone deployment, long-duration load acceptance and multi-seed scientific conclusions retain the limitations documented in the current index and dated evidence logs.
