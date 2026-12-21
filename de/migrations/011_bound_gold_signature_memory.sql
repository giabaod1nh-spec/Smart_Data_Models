-- Count exact (hash,payload) variants before computing signatures. A row is
-- eligible only with one variant whose payload matches its SHA256 hash.
-- Full JSON participates in exact equality but is not carried into subsequent
-- aggregation states. Physical duplicates still contribute one logical row.
CREATE OR REPLACE VIEW smart_traffic.gold_analytics_result_signatures_v1 AS
SELECT simulation_run_id,result_id,count() AS row_count,
 lower(hex(SHA256(arrayStringConcat(arraySort(groupArray(
   concat(toString(row_id),':',toString(row_hash)))),',')))) AS rows_signature
FROM (
 SELECT simulation_run_id,result_id,row_id,any(v.row_hash) AS row_hash
 FROM (
   SELECT simulation_run_id,result_id,row_id,t.row_hash,
     lower(hex(SHA256(t.row_payload_json)))=toString(t.row_hash) AS payload_valid
   FROM smart_traffic.gold_analytics_rows_v1 t
   GROUP BY simulation_run_id,result_id,row_id,t.row_hash,t.row_payload_json
 ) v
 GROUP BY simulation_run_id,result_id,row_id
 HAVING count()=1 AND countIf(v.payload_valid)=1
)
GROUP BY simulation_run_id,result_id;

-- Preserve publication identities and validity rules. Only source columns used
-- by the signature enter the join, avoiding DISTINCT over wide terminal JSON.
-- groupUniqArray already removes duplicate event/revision pairs.
CREATE OR REPLACE VIEW smart_traffic.gold_analytics_source_signatures_v1 AS
SELECT p.simulation_run_id AS simulation_run_id,
 lower(hex(SHA256(arrayStringConcat(arraySort(groupUniqArray(
   concat(toString(s.event_id),':',toString(s.bronze_semantic_revision)))),',')))) AS source_signature
FROM smart_traffic.gold_analytics_current_publication_v1 p
INNER JOIN (
 SELECT namespace,simulation_run_id,event_id,bronze_semantic_revision,analytics_batch_sequence
 FROM smart_traffic.silver_analytics_source_v1
 WHERE source_status='MATERIALIZED' AND namespace='live'
   AND (namespace,event_id) NOT IN (
     SELECT namespace,event_id FROM smart_traffic.silver_invalidation_v1)
   AND (namespace,event_id) NOT IN (
     SELECT namespace,event_id FROM smart_traffic.silver_event_validity_v1
     WHERE validity_state='INVALIDATED')
) s ON p.simulation_run_id=s.simulation_run_id
WHERE p.source_through_batch=0 OR s.analytics_batch_sequence<=p.source_through_batch
GROUP BY p.simulation_run_id;
