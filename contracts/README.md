# Contracts for the V1 application and retained legacy interfaces

Reviewed against the working tree on 2026-12-17. A version belongs to its named interface. Observation V1, NGSI-LD Entity 1.0.0 and legacy Entity Event 2.0.0 are different contracts.

## Active entrypoints

| Interface | Definition | Current consumers |
|---|---|---|
| IntersectionObservation V1 | [V1 contract](observation/V1_CONTRACT.md), [metric semantics](observation/V1_METRIC_CONTRACT.md), [schema](events/intersection-observation-v1.schema.json), [builder](traffic_observation.py) | V1 Projector, Raw/Bronze/Silver/Gold |
| NGSI-LD entities | [Entity contract](entity/entity_contract_v1.md), [simulation](simulation/simulation_contract_v1.md), [traffic lights](trafficlight/trafficlight_contract_v1.md), [topology](topology/topology_contract_v1.md) | Projector output, Orion and Spring realtime APIs |
| Research analytics HTTP | [OpenAPI](analytics-api-v1.openapi.yaml) | Spring and React Research pages |
| Reverse-control HTTP | [OpenAPI](control-command-v1.openapi.yaml) | Authenticated Spring command API |

Runtime overview and delivery are maintained in [the shared documentation](../docs/shared/README.md) and [EVENT_CONTRACT.md](../docs/shared/EVENT_CONTRACT.md). Producer/source metric meanings and Gold aggregate meanings should be read at their own boundaries.

## Retained historical interfaces

`events/` and `kafka/` include the Entity Event Delivery 2.0.0 schemas and historical fixtures. `delivery/` retains the Orion notification schema. They support historical interpretation and explicitly selected legacy/rollback paths. Their existence does not make those transports the active V1 task workflow.

`VERSION` retains the Entity/Notification lineage. It does not override the schemaVersion in IntersectionObservation or version field in an OpenAPI document. Historical phase wording in the initial V1 specification records the migration sequence and is labeled accordingly.

## Change and verification rules

Changing a wire name, identity rule, unit or relationship requires coordinated producer/consumer compatibility handling. Preserve original retry bytes and lineage. Update schema, builders, consumers, examples and documentation together. The current documentation-only alignment changes no JSON schema, builder, runtime config or data.

Offline tests are available through `python -m pytest contracts/tests`. See the [development guide](../docs/shared/DEVELOPMENT_GUIDE.md) for other suites and their boundaries.
