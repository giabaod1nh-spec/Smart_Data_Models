CREATE DATABASE IF NOT EXISTS smart_traffic;

CREATE TABLE smart_traffic.gold_verified_direction_fact_v1
(
    namespace LowCardinality(String), binding_id String, run_key FixedString(64),
    topology_digest String, source_manifest_identity FixedString(64),
    fact_version_id FixedString(64), fact_content_hash FixedString(64),
    fact_schema_version LowCardinality(String), event_id FixedString(64),
    event_revision UInt64, source_transition_hash FixedString(64),
    source_bundle_hash FixedString(64), event_time_us UInt64, cycle UInt64,
    intersection_id String, direction_id String,
    vehicle_count Nullable(UInt32), stopped_count Nullable(UInt32),
    moving_speed_kmh Nullable(Float64),
    measurement_run_key Nullable(FixedString(64)), measurement_revision Nullable(UInt64),
    measurement_digest Nullable(FixedString(64)),
    queue_measurement_id Nullable(FixedString(64)), queue_method Nullable(String),
    queue_scope_digest Nullable(FixedString(64)), queue_value_m Nullable(Float64),
    occupancy_measurement_id Nullable(FixedString(64)), occupancy_method Nullable(String),
    occupancy_scope_digest Nullable(FixedString(64)), occupancy_value_pct Nullable(Float64)
)
ENGINE = MergeTree
ORDER BY (namespace,fact_version_id);

CREATE TABLE smart_traffic.gold_verified_window_manifest_v1
(
    namespace LowCardinality(String), verified_input_id FixedString(64),
    obligation_id FixedString(64), identity_version UInt8,
    computation_version LowCardinality(String), sealed_input_hash FixedString(64),
    manifest_content_hash FixedString(64), member_set_hash FixedString(64),
    scope_id FixedString(64), window_id String, generation UInt64, work_id String,
    core_input_hash FixedString(64), projection_hash FixedString(64),
    population_digest FixedString(64), metadata_digest FixedString(64),
    definition_set LowCardinality(String), source_semantics String, coverage_policy String,
    start_us UInt64, duration_s UInt16, expected_slots UInt16,
    expected_intersections UInt8, expected_directions UInt8,
    event_count UInt32, member_count UInt32,
    topology_json String, slots_json String, slot_states_json String, qualification_json String,
    pressure_definition_version Nullable(String),
    pressure_definition_digest Nullable(FixedString(64)), pressure_compute_mode Nullable(String),
    pressure_occupancy_weight_pct Nullable(UInt8),
    pressure_moderate_threshold Nullable(Float64),
    pressure_high_threshold_60 Nullable(Float64),
    pressure_high_threshold_300 Nullable(Float64),
    pressure_empty_policy Nullable(String),
    pressure_occupancy_method Nullable(String),
    pressure_approval_reference Nullable(String),
    pressure_holdout_sha256 Nullable(FixedString(64)),
    manifest_schema_version LowCardinality(String)
)
ENGINE = MergeTree
ORDER BY (verified_input_id,namespace);

CREATE TABLE smart_traffic.gold_verified_window_member_v1
(
    namespace LowCardinality(String), verified_input_id FixedString(64),
    event_id FixedString(64), event_revision UInt64, due_us UInt64,
    intersection_id String, direction_id String,
    fact_version_id FixedString(64), fact_content_hash FixedString(64),
    claim_eligible UInt8, queue_eligible UInt8, occupancy_eligible UInt8,
    member_content_hash FixedString(64)
)
ENGINE = MergeTree
ORDER BY (verified_input_id,event_id,intersection_id,direction_id,fact_version_id);
