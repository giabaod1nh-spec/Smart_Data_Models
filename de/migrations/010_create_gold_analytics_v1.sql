-- Phase 4: one analytical row store, one append-only publication log, seven logical marts.
-- No dependency on Python/SQLite in the SQL serving boundary.
CREATE TABLE IF NOT EXISTS smart_traffic.gold_analytics_rows_v1
(
 simulation_run_id String,
 result_id FixedString(64),
 row_id FixedString(64),
 row_hash FixedString(64),
 row_payload_json String
)
ENGINE = MergeTree ORDER BY (simulation_run_id,result_id,row_id);

CREATE TABLE IF NOT EXISTS smart_traffic.gold_analytics_publications_v1
(
 simulation_run_id String,
 revision UInt64,
 result_id String,
 state LowCardinality(String),
 source_signature String,
 expected_rows UInt64,
 rows_signature String,
 reason String
)
ENGINE = MergeTree ORDER BY (simulation_run_id,revision);

-- Additive integration metadata: legacy rows and publication identities survive.
ALTER TABLE smart_traffic.gold_analytics_publications_v1
 ADD COLUMN IF NOT EXISTS updated_at DateTime64(6,'UTC') DEFAULT now64(6);
ALTER TABLE smart_traffic.gold_analytics_publications_v1
 ADD COLUMN IF NOT EXISTS source_through_batch UInt64 DEFAULT 0;
ALTER TABLE smart_traffic.gold_analytics_publications_v1
 ADD COLUMN IF NOT EXISTS metadata_json String DEFAULT '{}';

CREATE OR REPLACE VIEW smart_traffic.gold_analytics_logical_rows_v1 AS
SELECT simulation_run_id,result_id,row_id,any(t.row_hash) AS row_hash,any(t.row_payload_json) AS row_payload_json
FROM smart_traffic.gold_analytics_rows_v1 t
GROUP BY simulation_run_id,result_id,row_id
HAVING uniqExact(tuple(t.row_hash,t.row_payload_json))=1
   AND lower(hex(SHA256(any(t.row_payload_json))))=toString(any(t.row_hash));

CREATE OR REPLACE VIEW smart_traffic.gold_analytics_current_publication_v1 AS
SELECT simulation_run_id,max(p.revision) AS revision,
 argMax(p.updated_at,p.revision) AS publication_updated_at,
 argMax(p.source_through_batch,p.revision) AS source_through_batch,
 argMax(p.metadata_json,p.revision) AS publication_metadata_json,
 argMax(tuple(result_id,state,source_signature,expected_rows,rows_signature,reason),p.revision) AS publication
FROM smart_traffic.gold_analytics_publications_v1 p GROUP BY simulation_run_id;

CREATE OR REPLACE VIEW smart_traffic.gold_analytics_source_signatures_v1 AS
SELECT p.simulation_run_id AS simulation_run_id,lower(hex(SHA256(arrayStringConcat(
 arraySort(groupUniqArray(concat(toString(s.event_id),':',toString(s.bronze_semantic_revision)))),',')))) AS source_signature
FROM smart_traffic.gold_analytics_current_publication_v1 p
INNER JOIN smart_traffic.silver_analytics_valid_sources_v1 s ON p.simulation_run_id=s.simulation_run_id
WHERE s.namespace='live' AND (p.source_through_batch=0 OR s.analytics_batch_sequence<=p.source_through_batch)
GROUP BY p.simulation_run_id;

CREATE OR REPLACE VIEW smart_traffic.gold_analytics_result_signatures_v1 AS
SELECT simulation_run_id,result_id,count() AS row_count,
 lower(hex(SHA256(arrayStringConcat(arraySort(groupArray(concat(toString(row_id),':',toString(row_hash)))),',')))) AS rows_signature
FROM smart_traffic.gold_analytics_logical_rows_v1 GROUP BY simulation_run_id,result_id;

CREATE OR REPLACE VIEW smart_traffic.gold_analytics_publication_status_v1 AS
SELECT p.simulation_run_id AS simulation_run_id,p.revision AS revision,p.publication.1 AS result_id,
 p.publication_updated_at AS publication_updated_at,
 p.source_through_batch AS source_through_batch,p.publication_metadata_json AS publication_metadata_json,
 p.publication.2 AS recorded_state,
 if(p.publication.2='PUBLISHED' AND (p.publication.3!=s.source_signature
    OR p.publication.4!=r.row_count OR p.publication.5!=r.rows_signature),
    'SOURCE_OR_RESULT_SIGNATURE_CHANGED',p.publication.6) AS reason,
 if(p.publication.2='PUBLISHED' AND p.publication.3=s.source_signature
    AND p.publication.4=r.row_count AND p.publication.5=r.rows_signature,'PUBLISHED',
    if(p.publication.2='PUBLISHED','INVALIDATED',p.publication.2)) AS publication_status
FROM smart_traffic.gold_analytics_current_publication_v1 p
LEFT JOIN smart_traffic.gold_analytics_source_signatures_v1 s ON p.simulation_run_id=s.simulation_run_id
LEFT JOIN smart_traffic.gold_analytics_result_signatures_v1 r
 ON p.simulation_run_id=r.simulation_run_id AND p.publication.1=toString(r.result_id);

CREATE OR REPLACE VIEW smart_traffic.gold_analytics_published_v1 AS
SELECT l.simulation_run_id AS simulation_run_id,l.result_id AS result_id,l.row_id AS row_id,p.revision AS revision,
 JSONExtractString(l.row_payload_json,'grain') AS grain,
 JSONExtractString(l.row_payload_json,'scope_id') AS scope_id,
 JSONExtractString(l.row_payload_json,'purpose') AS purpose,
 JSONExtractString(l.row_payload_json,'population_scope') AS population_scope,
 JSONExtractString(l.row_payload_json,'metric_definition_version') AS metric_definition_version,
 JSONExtractFloat(l.row_payload_json,'window_start') AS window_start_sec,
 JSONExtractFloat(l.row_payload_json,'window_end') AS window_end_sec,
 JSONExtractRaw(l.row_payload_json,'metrics') AS metrics_json,
 JSONExtractRaw(l.row_payload_json,'counts') AS counts_json,
 JSONExtractRaw(l.row_payload_json,'metadata') AS metadata_json,
 l.row_payload_json AS row_payload_json,
 JSONExtract(l.row_payload_json,'metrics','average_waiting_time_sec','value','Nullable(Float64)') AS average_waiting_time_sec,
 JSONExtractString(l.row_payload_json,'metrics','average_waiting_time_sec','status') AS average_waiting_time_sec_status,
 JSONExtract(l.row_payload_json,'metrics','average_travel_time_sec','value','Nullable(Float64)') AS average_travel_time_sec,
 JSONExtractString(l.row_payload_json,'metrics','average_travel_time_sec','status') AS average_travel_time_sec_status,
 JSONExtract(l.row_payload_json,'metrics','median_travel_time_sec','value','Nullable(Float64)') AS median_travel_time_sec,
 JSONExtractString(l.row_payload_json,'metrics','median_travel_time_sec','status') AS median_travel_time_sec_status,
 JSONExtract(l.row_payload_json,'metrics','average_time_loss_sec','value','Nullable(Float64)') AS average_time_loss_sec,
 JSONExtractString(l.row_payload_json,'metrics','average_time_loss_sec','status') AS average_time_loss_sec_status,
 JSONExtract(l.row_payload_json,'metrics','average_departure_delay_sec','value','Nullable(Float64)') AS average_departure_delay_sec,
 JSONExtractString(l.row_payload_json,'metrics','average_departure_delay_sec','status') AS average_departure_delay_sec_status,
 JSONExtract(l.row_payload_json,'metrics','throughput_veh_per_hour','value','Nullable(Float64)') AS throughput_veh_per_hour,
 JSONExtractString(l.row_payload_json,'metrics','throughput_veh_per_hour','status') AS throughput_veh_per_hour_status,
 JSONExtract(l.row_payload_json,'metrics','completion_ratio_pct','value','Nullable(Float64)') AS completion_ratio_pct,
 JSONExtractString(l.row_payload_json,'metrics','completion_ratio_pct','status') AS completion_ratio_pct_status,
 JSONExtract(l.row_payload_json,'metrics','insertion_ratio_pct','value','Nullable(Float64)') AS insertion_ratio_pct,
 JSONExtractString(l.row_payload_json,'metrics','insertion_ratio_pct','status') AS insertion_ratio_pct_status,
 JSONExtract(l.row_payload_json,'metrics','inserted_completion_ratio_pct','value','Nullable(Float64)') AS inserted_completion_ratio_pct,
 JSONExtractString(l.row_payload_json,'metrics','inserted_completion_ratio_pct','status') AS inserted_completion_ratio_pct_status,
 JSONExtract(l.row_payload_json,'metrics','average_queue_spatial_length_m','value','Nullable(Float64)') AS average_queue_spatial_length_m,
 JSONExtractString(l.row_payload_json,'metrics','average_queue_spatial_length_m','status') AS average_queue_spatial_length_m_status,
 JSONExtract(l.row_payload_json,'metrics','average_queued_vehicle_count','value','Nullable(Float64)') AS average_queued_vehicle_count,
 JSONExtractString(l.row_payload_json,'metrics','average_queued_vehicle_count','status') AS average_queued_vehicle_count_status,
 JSONExtract(l.row_payload_json,'metrics','p95_queue_spatial_length_m','value','Nullable(Float64)') AS p95_queue_spatial_length_m,
 JSONExtractString(l.row_payload_json,'metrics','p95_queue_spatial_length_m','status') AS p95_queue_spatial_length_m_status,
 JSONExtract(l.row_payload_json,'metrics','maximum_queue_spatial_length_m','value','Nullable(Float64)') AS maximum_queue_spatial_length_m,
 JSONExtractString(l.row_payload_json,'metrics','maximum_queue_spatial_length_m','status') AS maximum_queue_spatial_length_m_status,
 JSONExtract(l.row_payload_json,'metrics','maximum_queued_vehicle_count','value','Nullable(Float64)') AS maximum_queued_vehicle_count,
 JSONExtractString(l.row_payload_json,'metrics','maximum_queued_vehicle_count','status') AS maximum_queued_vehicle_count_status,
 JSONExtract(l.row_payload_json,'metrics','average_speed_kmh','value','Nullable(Float64)') AS average_speed_kmh,
 JSONExtractString(l.row_payload_json,'metrics','average_speed_kmh','status') AS average_speed_kmh_status,
 JSONExtract(l.row_payload_json,'metrics','stopped_vehicle_ratio_pct','value','Nullable(Float64)') AS stopped_vehicle_ratio_pct,
 JSONExtractString(l.row_payload_json,'metrics','stopped_vehicle_ratio_pct','status') AS stopped_vehicle_ratio_pct_status,
 JSONExtract(l.row_payload_json,'metrics','valid_queue_coverage_pct','value','Nullable(Float64)') AS valid_queue_coverage_pct,
 JSONExtractString(l.row_payload_json,'metrics','valid_queue_coverage_pct','status') AS valid_queue_coverage_pct_status,
 JSONExtract(l.row_payload_json,'metrics','censored_queue_duration_sec','value','Nullable(Float64)') AS censored_queue_duration_sec,
 JSONExtractString(l.row_payload_json,'metrics','censored_queue_duration_sec','status') AS censored_queue_duration_sec_status,
 JSONExtract(l.row_payload_json,'metrics','approach_arrival_flow_veh_h','value','Nullable(Float64)') AS approach_arrival_flow_veh_h,
 JSONExtractString(l.row_payload_json,'metrics','approach_arrival_flow_veh_h','status') AS approach_arrival_flow_veh_h_status,
 JSONExtract(l.row_payload_json,'metrics','stop_line_served_flow_veh_h','value','Nullable(Float64)') AS stop_line_served_flow_veh_h,
 JSONExtractString(l.row_payload_json,'metrics','stop_line_served_flow_veh_h','status') AS stop_line_served_flow_veh_h_status,
 JSONExtract(l.row_payload_json,'metrics','intersection_departure_flow_veh_h','value','Nullable(Float64)') AS intersection_departure_flow_veh_h,
 JSONExtractString(l.row_payload_json,'metrics','intersection_departure_flow_veh_h','status') AS intersection_departure_flow_veh_h_status,
 JSONExtract(l.row_payload_json,'metrics','protected_green_sec','value','Nullable(Float64)') AS protected_green_sec,
 JSONExtractString(l.row_payload_json,'metrics','protected_green_sec','status') AS protected_green_sec_status,
 JSONExtract(l.row_payload_json,'metrics','permissive_green_sec','value','Nullable(Float64)') AS permissive_green_sec,
 JSONExtractString(l.row_payload_json,'metrics','permissive_green_sec','status') AS permissive_green_sec_status,
 JSONExtract(l.row_payload_json,'metrics','red_sec','value','Nullable(Float64)') AS red_sec,
 JSONExtractString(l.row_payload_json,'metrics','red_sec','status') AS red_sec_status,
 JSONExtract(l.row_payload_json,'metrics','yellow_sec','value','Nullable(Float64)') AS yellow_sec,
 JSONExtractString(l.row_payload_json,'metrics','yellow_sec','status') AS yellow_sec_status,
 JSONExtract(l.row_payload_json,'metrics','observed_green_service_ratio_pct','value','Nullable(Float64)') AS observed_green_service_ratio_pct,
 JSONExtractString(l.row_payload_json,'metrics','observed_green_service_ratio_pct','status') AS observed_green_service_ratio_pct_status,
 JSONExtract(l.row_payload_json,'metrics','completed_service_episodes','value','Nullable(Float64)') AS completed_service_episodes,
 JSONExtractString(l.row_payload_json,'metrics','completed_service_episodes','status') AS completed_service_episodes_status,
 JSONExtract(l.row_payload_json,'metrics','observed_residual_queue_veh','value','Nullable(Float64)') AS observed_residual_queue_veh,
 JSONExtractString(l.row_payload_json,'metrics','observed_residual_queue_veh','status') AS observed_residual_queue_veh_status,
 JSONExtract(l.row_payload_json,'metrics','approach_arrival_flow_pcu_h','value','Nullable(Float64)') AS approach_arrival_flow_pcu_h,
 JSONExtractString(l.row_payload_json,'metrics','approach_arrival_flow_pcu_h','status') AS approach_arrival_flow_pcu_h_status,
 JSONExtract(l.row_payload_json,'metrics','stop_line_served_flow_pcu_h','value','Nullable(Float64)') AS stop_line_served_flow_pcu_h,
 JSONExtractString(l.row_payload_json,'metrics','stop_line_served_flow_pcu_h','status') AS stop_line_served_flow_pcu_h_status,
 JSONExtract(l.row_payload_json,'metrics','intersection_departure_flow_pcu_h','value','Nullable(Float64)') AS intersection_departure_flow_pcu_h,
 JSONExtractString(l.row_payload_json,'metrics','intersection_departure_flow_pcu_h','status') AS intersection_departure_flow_pcu_h_status,
 JSONExtract(l.row_payload_json,'metrics','saturation_headway_sec','value','Nullable(Float64)') AS saturation_headway_sec,
 JSONExtractString(l.row_payload_json,'metrics','saturation_headway_sec','status') AS saturation_headway_sec_status,
 JSONExtract(l.row_payload_json,'metrics','shared_lane_saturation_flow_pcu_h','value','Nullable(Float64)') AS shared_lane_saturation_flow_pcu_h,
 JSONExtractString(l.row_payload_json,'metrics','shared_lane_saturation_flow_pcu_h','status') AS shared_lane_saturation_flow_pcu_h_status,
 JSONExtract(l.row_payload_json,'metrics','effective_green_ratio','value','Nullable(Float64)') AS effective_green_ratio,
 JSONExtractString(l.row_payload_json,'metrics','effective_green_ratio','status') AS effective_green_ratio_status,
 JSONExtract(l.row_payload_json,'metrics','pcu_flow_pcu_h','value','Nullable(Float64)') AS pcu_flow_pcu_h,
 JSONExtractString(l.row_payload_json,'metrics','pcu_flow_pcu_h','status') AS pcu_flow_pcu_h_status,
 JSONExtract(l.row_payload_json,'metrics','saturation_flow_pcu_h','value','Nullable(Float64)') AS saturation_flow_pcu_h,
 JSONExtractString(l.row_payload_json,'metrics','saturation_flow_pcu_h','status') AS saturation_flow_pcu_h_status,
 JSONExtract(l.row_payload_json,'metrics','empirical_saturation_flow_pcu_h','value','Nullable(Float64)') AS empirical_saturation_flow_pcu_h,
 JSONExtractString(l.row_payload_json,'metrics','empirical_saturation_flow_pcu_h','status') AS empirical_saturation_flow_pcu_h_status,
 JSONExtract(l.row_payload_json,'metrics','effective_green_sec','value','Nullable(Float64)') AS effective_green_sec,
 JSONExtractString(l.row_payload_json,'metrics','effective_green_sec','status') AS effective_green_sec_status,
 JSONExtract(l.row_payload_json,'metrics','capacity_pcu_h','value','Nullable(Float64)') AS capacity_pcu_h,
 JSONExtractString(l.row_payload_json,'metrics','capacity_pcu_h','status') AS capacity_pcu_h_status,
 JSONExtract(l.row_payload_json,'metrics','degree_of_saturation','value','Nullable(Float64)') AS degree_of_saturation,
 JSONExtractString(l.row_payload_json,'metrics','degree_of_saturation','status') AS degree_of_saturation_status,
 JSONExtract(l.row_payload_json,'metrics','model_delay_sec','value','Nullable(Float64)') AS model_delay_sec,
 JSONExtractString(l.row_payload_json,'metrics','model_delay_sec','status') AS model_delay_sec_status,
 JSONExtract(l.row_payload_json,'metrics','los','value','Nullable(String)') AS los,
 JSONExtractString(l.row_payload_json,'metrics','los','status') AS los_status
FROM smart_traffic.gold_analytics_logical_rows_v1 l
INNER JOIN smart_traffic.gold_analytics_publication_status_v1 p
 ON l.simulation_run_id=p.simulation_run_id AND toString(l.result_id)=p.result_id
WHERE p.publication_status='PUBLISHED';

CREATE OR REPLACE VIEW smart_traffic.gold_lane_metrics AS
SELECT * FROM smart_traffic.gold_analytics_published_v1 WHERE grain='lane';

CREATE OR REPLACE VIEW smart_traffic.gold_movement_metrics AS
SELECT * FROM smart_traffic.gold_analytics_published_v1 WHERE grain='movement';

CREATE OR REPLACE VIEW smart_traffic.gold_direction_metrics AS
SELECT * FROM smart_traffic.gold_analytics_published_v1 WHERE grain='direction';

CREATE OR REPLACE VIEW smart_traffic.gold_intersection_metrics AS
SELECT * FROM smart_traffic.gold_analytics_published_v1 WHERE grain='intersection';

CREATE OR REPLACE VIEW smart_traffic.gold_network_metrics AS
SELECT * FROM smart_traffic.gold_analytics_published_v1 WHERE grain='network';

CREATE OR REPLACE VIEW smart_traffic.gold_run_metrics AS
SELECT * FROM smart_traffic.gold_analytics_published_v1 WHERE grain='run';

CREATE OR REPLACE VIEW smart_traffic.gold_run_catalog AS
SELECT * FROM smart_traffic.gold_analytics_published_v1 WHERE grain='catalog';
