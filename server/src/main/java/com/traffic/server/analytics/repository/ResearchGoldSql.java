package com.traffic.server.analytics.repository;

/** Keep run/result predicates at the physical scan, before aggregation and joins. */
final class ResearchGoldSql {
    private ResearchGoldSql() {}

    static final String LOGICAL_ROWS = """
        SELECT simulation_run_id,result_id,row_id,
               any(t.row_hash) AS row_hash,any(t.row_payload_json) AS row_payload_json
        FROM gold_analytics_rows_v1 t
        WHERE t.simulation_run_id = ? AND toString(t.result_id) = ?
        GROUP BY simulation_run_id,result_id,row_id
        HAVING uniqExact(tuple(t.row_hash,t.row_payload_json))=1
           AND lower(hex(SHA256(any(t.row_payload_json))))=toString(any(t.row_hash))
        """;

    static final String ROWS = """
        WITH logical AS (%s)
        SELECT row_payload_json,toString(result_id) AS result_id,revision
        FROM (
          SELECT l.*,toUInt64(?) AS revision,
                 JSONExtractString(row_payload_json,'grain') AS grain,
                 JSONExtractString(row_payload_json,'scope_id') AS scope_id,
                 JSONExtractString(row_payload_json,'purpose') AS purpose,
                 JSONExtractFloat(row_payload_json,'window_start') AS window_start_sec,
                 JSONExtractFloat(row_payload_json,'window_end') AS window_end_sec
          FROM logical l
        ) WHERE grain = ? AND purpose = ?
        """.formatted(LOGICAL_ROWS);

    static final String STATUS = """
        WITH selected AS (
          SELECT * FROM gold_analytics_current_publication_v1 WHERE simulation_run_id = ?
        ), source AS (
          SELECT s.simulation_run_id AS simulation_run_id,
            lower(hex(SHA256(arrayStringConcat(arraySort(groupUniqArray(
              concat(toString(s.event_id),':',toString(s.bronze_semantic_revision)))),',')))) AS source_signature
          FROM (
            SELECT simulation_run_id,event_id,bronze_semantic_revision,analytics_batch_sequence
            FROM silver_analytics_source_v1
            WHERE simulation_run_id = ? AND namespace='live' AND source_status='MATERIALIZED'
              AND (namespace,event_id) NOT IN (SELECT namespace,event_id FROM silver_invalidation_v1)
              AND (namespace,event_id) NOT IN (
                SELECT namespace,event_id FROM silver_event_validity_v1 WHERE validity_state='INVALIDATED')
          ) s INNER JOIN selected p ON p.simulation_run_id=s.simulation_run_id
          WHERE p.source_through_batch=0 OR s.analytics_batch_sequence<=p.source_through_batch
          GROUP BY s.simulation_run_id
        ), result AS (
          SELECT simulation_run_id,result_id,count() AS row_count,
            lower(hex(SHA256(arrayStringConcat(arraySort(groupArray(
              concat(toString(row_id),':',toString(row_hash)))),',')))) AS rows_signature
          FROM (
            SELECT simulation_run_id,result_id,row_id,any(v.row_hash) AS row_hash
            FROM (
              SELECT simulation_run_id,result_id,row_id,t.row_hash,
                lower(hex(SHA256(t.row_payload_json)))=toString(t.row_hash) AS payload_valid
              FROM gold_analytics_rows_v1 t
              WHERE t.simulation_run_id = ?
                AND toString(t.result_id) IN (SELECT publication.1 FROM selected)
              GROUP BY simulation_run_id,result_id,row_id,t.row_hash,t.row_payload_json
            ) v
            GROUP BY simulation_run_id,result_id,row_id
            HAVING count()=1 AND countIf(v.payload_valid)=1
          ) GROUP BY simulation_run_id,result_id
        )
        SELECT p.simulation_run_id AS run_id,p.publication.1 AS result_id,p.revision AS revision,
          p.publication_metadata_json AS metadata_json,p.publication_updated_at AS updated_at,
          if(p.publication.2='PUBLISHED' AND p.publication.3=s.source_signature
             AND p.publication.4=r.row_count AND p.publication.5=r.rows_signature,'PUBLISHED',
             if(p.publication.2='PUBLISHED','INVALIDATED',p.publication.2)) AS state,
          if(p.publication.2='PUBLISHED' AND (p.publication.3!=s.source_signature
             OR p.publication.4!=r.row_count OR p.publication.5!=r.rows_signature),
             'SOURCE_OR_RESULT_SIGNATURE_CHANGED',p.publication.6) AS reason
        FROM selected p
        LEFT JOIN source s ON p.simulation_run_id=s.simulation_run_id
        LEFT JOIN result r ON p.simulation_run_id=r.simulation_run_id AND p.publication.1=toString(r.result_id)
        """;

    // The catalog validates only the result referenced by each current
    // publication. Historical result revisions remain stored but are not
    // reaggregated to serve the current publication list.
    static final String CATALOG_STATUS = STATUS
        .replace("WHERE simulation_run_id = ? AND namespace", "WHERE namespace")
        .replace("WHERE simulation_run_id = ?", "")
        .replace("WHERE t.simulation_run_id = ?\n        AND toString(t.result_id) IN (SELECT publication.1 FROM selected)",
                 "WHERE (t.simulation_run_id,toString(t.result_id)) IN (SELECT simulation_run_id,publication.1 FROM selected)");
}
