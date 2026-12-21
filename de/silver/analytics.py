"""Source measurement normalization, without traffic KPI calculations."""
from __future__ import annotations

import hashlib
import json
import math

from contracts.traffic_observation import canonical_json, validate_observation


FAMILY_TABLES = {
    "lane_samples": "silver_lane_sample_fact_v1",
    "crossings": "silver_crossing_event_fact_v1",
    "signal_intervals": "silver_signal_interval_fact_v1",
    "residual_queues": "silver_residual_queue_fact_v1",
    "trip_outcomes": "silver_trip_outcome_fact_v1",
    "lifecycle": "silver_vehicle_lifecycle_fact_v1",
    "scenario_events": "silver_analytics_metadata_fact_v1",
    "quality_events": "silver_analytics_metadata_fact_v1",
    "terminal": "silver_analytics_metadata_fact_v1",
}
SOURCE_TABLE = "silver_analytics_source_v1"
ANALYTICS_TABLES = frozenset(FAMILY_TABLES.values()) | {SOURCE_TABLE}
FACT_TABLES = ANALYTICS_TABLES - {SOURCE_TABLE}

# These fields are exposed as nullable typed columns, never null-to-zero proxies.
FIELDS = {
    "lane_samples": dict(lane_id="String", measurement_zone_id="String", scopes="JSON",
        zone_length_m="Float64", vehicle_count="UInt64", vehicle_count_by_class="JSON",
        actual_queued_vehicle_count="UInt64", queued_vehicle_count_by_class="JSON",
        queue_spatial_length_m="Float64", speed_sum_all_kmh="Float64", valid_speed_count="UInt64",
        occupancy_percent="Float64", occupancy_native_value="Float64", occupancy_native_unit="String",
        occupancy_method="String", occupancy_scope="String", queue_censored="UInt8", queue_bound="String",
        queue_measurement_method="String", queue_scope="String"),
    "crossings": dict(vehicle_id="String", vehicle_class="String", source_role="String", crossing_type="String",
        boundary_id="String", lane_id="String", movement_id="String", visit_index="UInt64",
        time_lower_bound="Float64", time_upper_bound="Float64"),
    "signal_intervals": dict(tls_id="String", link_index="UInt64", lane_id="String", movement_id="String",
        signal_state="String", start_time="Float64", end_time="Float64", duration_sec="Float64",
        partial_interval="UInt8", left_censored="UInt8", right_censored="UInt8", observation_point="String"),
    "residual_queues": dict(tls_id="String", link_index="UInt64", lane_id="String", green_end_time="Float64",
        scope="String", observation_point="String", actual_queued_vehicle_count="UInt64",
        queued_vehicle_count_by_class="JSON", queue_spatial_length_m="Float64", queue_measurement_method="String",
        queue_scope="String", queue_censored="UInt8", queue_bound="String"),
    "trip_outcomes": dict(vehicle_id="String", vehicle_class="String", source_role="String",
        planned_departure_time="Float64", actual_departure_time="Float64", arrival_time="Float64",
        travel_time_sec="Float64", waiting_time_sec="Float64", time_loss_sec="Float64", departure_delay_sec="Float64",
        sumo_departure_delay_sec="Float64", outcome="String", teleport_flag="UInt8", vaporized_reason="String"),
    "lifecycle": dict(vehicle_id="String", vehicle_class="String", source_role="String", outcome="String",
        planned_departure_time="Float64", actual_departure_time="Float64", arrival_time="Float64",
        teleport_flag="UInt8", attempt="UInt64", retryable="UInt8"),
    "scenario_events": {}, "quality_events": {}, "terminal": {},
}


def digest(value):
    return hashlib.sha256(canonical_json(value).encode("utf-8")).hexdigest()


def contiguous_parents(parents):
    """Return acknowledged batches from 1 without skipping gaps or conflicts."""
    by_sequence = {}
    for parent in parents:
        seq = parent['sequence']
        if type(seq) is not int or seq < 1:
            raise ValueError('INVALID_ANALYTICS_BATCH_SEQUENCE')
        identity = (parent['event_id'], parent['revision'])
        if seq in by_sequence and identity != (by_sequence[seq]['event_id'], by_sequence[seq]['revision']):
            raise ValueError('CONFLICTING_ANALYTICS_BATCH_SEQUENCE')
        by_sequence[seq] = parent
    result, seq = [], 1
    while seq in by_sequence:
        result.append(by_sequence[seq])
        seq += 1
    return result


def logical_key(family, record):
    if family == "lane_samples":
        return digest([record.get(k) for k in ("simulation_time", "lane_id", "measurement_zone_id", "measurement_method")])
    if family == "signal_intervals":
        return digest([record.get(k) for k in ("tls_id", "link_index", "movement_id", "start_time", "end_time")])
    if family == "residual_queues":
        return digest([record.get(k) for k in ("tls_id", "link_index", "lane_id", "green_end_time", "scope")])
    if family == "trip_outcomes":
        return digest([record["vehicle_id"]])
    return record["record_id"]


def validate_measurement(family, record):
    if family == "terminal":
        return
    # Phase 2 reroutes provisional trip records to lifecycle *before* hashing.
    # Hash syntax is enforced by the wire validator; preserve the supplied ID.
    if family == "crossings":
        if record["crossing_type"] not in {"APPROACH_ARRIVAL", "STOP_LINE_CROSSING", "INTERSECTION_DEPARTURE"}:
            raise ValueError("unresolved crossing is not a valid crossing fact")
        if not record["time_lower_bound"] <= record["simulation_time"] <= record["time_upper_bound"]:
            raise ValueError("crossing event is outside its original time bracket")
    if family == "signal_intervals":
        if record["end_time"] < record["start_time"] or not math.isclose(
                record["duration_sec"], record["end_time"] - record["start_time"], abs_tol=1e-7):
            raise ValueError("signal interval duration differs from its boundaries")
    if family == "trip_outcomes" and (record["revision"] != 2 or record["outcome"] == "ACTIVE"):
        raise ValueError("provisional trip is not a final outcome")
    if family == "trip_outcomes" and record["outcome"] == "COMPLETED" and record.get("arrival_time") is None:
        raise ValueError("completed trip lacks native arrival time")
    if family in {"lane_samples", "residual_queues"}:
        classes = record.get("queued_vehicle_count_by_class")
        if classes is not None and sum(classes.values()) != record["actual_queued_vehicle_count"]:
            raise ValueError("queued class population differs from observed count")


def build_analytics_rows(event, context, current, change, created_at):
    validate_observation(event)
    analytics = event["payload"].get("analytics")
    if analytics is None:
        return []
    context.validate_event(event)
    deliveries = json.loads(current["primary_delivery"]["expected_json"])
    primary = next(x["row"] for x in deliveries if x["table"] == "bronze_delivery_dispositions_v1")
    common = dict(namespace=change["namespace"], simulation_run_id=event["simulationRunId"],
        topology_digest=event["topologyDigest"], run_generation=context.generation,
        manifest_identity=context.manifest_identity, event_id=event["eventId"],
        bronze_semantic_revision=change["revision"], bronze_change_sequence=change["change_sequence"],
        bronze_canonical_hash=current["bronze_canonical_hash"], source_payload_hash=event["payloadHash"],
        source_raw_ingestion_id=primary["raw_ingestion_id"], source_topic=primary["topic"],
        source_partition=primary["partition"], source_offset=primary["offset"],
        source_physical_record_hash=primary["physical_record_hash"], source_byte_hash=primary["source_byte_hash"],
        carrier_intersection_id=event["intersectionId"], carrier_simulation_time=event["simulationTimeSeconds"],
        analytics_batch_sequence=analytics["batch_sequence"], snapshot_role=analytics["snapshot_role"],
        measurement_profile=analytics["measurement_profile"], created_at=created_at)
    rows, counts = [], {}
    for family in FAMILY_TABLES:
        if family == "terminal":
            records = []
            if "terminal" in analytics:
                terminal = analytics["terminal"]
                records = [dict(terminal, record_id=digest(terminal), simulation_time=terminal["actual_cutoff"])]
        else:
            records = analytics[family]
            counts[family] = len(records)
        seen = {}
        for record in records:
            validate_measurement(family, record)
            key = logical_key(family, record)
            content_hash = digest({k: v for k, v in record.items() if k != "record_id"})
            if key in seen and seen[key] != content_hash:
                raise ValueError("same analytics logical key has conflicting content")
            seen[key] = content_hash
            scopes = record.get("scopes", [])
            # A lane may have several catalog scopes: retain the full list, do
            # not multiply the measurement or assign the carrier's intersection.
            scope = scopes[0] if len(scopes) == 1 else {}
            actual_node = record.get("intersection_id", scope.get("intersection_id"))
            if actual_node is None and record.get("tls_id"):
                actual_node = next((node for node, tls in context.catalog["node_to_tls"].items()
                                    if tls == record["tls_id"]), None)
            if family == "scenario_events":
                actual_node = record.get("affected_intersection") or record.get("node")
            row = dict(common, family=family, record_id=record["record_id"], logical_key=key,
                record_hash=content_hash, measurement_time=record["simulation_time"],
                intersection_id=actual_node,
                approach_id=record.get("approach_id", scope.get("approach_id")),
                measurement_method=record.get("measurement_method") or record.get("queue_measurement_method"),
                quality=record.get("quality"), record_json=canonical_json(record))
            for field, kind in FIELDS[family].items():
                row[field + "_json" if kind == "JSON" else field] = (
                    canonical_json(record[field]) if kind == "JSON" and field in record else record.get(field))
            rows.append((FAMILY_TABLES[family], row))
    rows.append((SOURCE_TABLE, dict(common, record_counts_json=canonical_json(counts),
        terminal_json=canonical_json(analytics.get("terminal")), source_status="MATERIALIZED")))
    return rows
