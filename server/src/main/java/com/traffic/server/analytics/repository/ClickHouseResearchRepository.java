package com.traffic.server.analytics.repository;

import com.traffic.server.analytics.config.ClickHouseQueryExecutor;
import com.traffic.server.analytics.dto.research.ResearchAnalytics.*;
import com.traffic.server.analytics.exception.AnalyticsUnavailableException;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Repository;
import tools.jackson.core.type.TypeReference;
import tools.jackson.databind.ObjectMapper;

import java.util.*;

@Repository
@ConditionalOnProperty(name="app.analytics.enabled", havingValue="true")
public class ClickHouseResearchRepository {
    private final ClickHouseQueryExecutor executor;
    private final ObjectMapper mapper;
    private static final Map<String,String> VIEWS = Map.of(
            "evaluation","gold_run_metrics", "network","gold_network_metrics",
            "intersections","gold_intersection_metrics", "directions","gold_direction_metrics",
            "lanes","gold_lane_metrics", "movements","gold_movement_metrics");
    public static final int PAGE_SIZE = 200;

    public ClickHouseResearchRepository(ClickHouseQueryExecutor executor, ObjectMapper mapper) {
        this.executor=executor; this.mapper=mapper;
    }

    public List<Run> runs(int page) {
        return executor.query("""
            SELECT p.simulation_run_id AS run_id,p.result_id AS result_id,p.revision AS revision,
                   p.publication_status AS state,p.reason AS reason,
                   coalesce(nullIf(nullIf(c.metadata_json,''),'{}'),p.publication_metadata_json) AS metadata_json
            FROM gold_analytics_publication_status_v1 p LEFT JOIN gold_run_catalog c
              ON p.simulation_run_id=c.simulation_run_id AND p.result_id=toString(c.result_id) AND p.revision=c.revision
            ORDER BY coalesce(nullIf(JSONExtractString(c.metadata_json,'manifest','timestamp'),''),
                     nullIf(JSONExtractString(p.publication_metadata_json,'manifest','timestamp'),''),
                     formatDateTime(p.publication_updated_at,'%Y-%m-%dT%H:%i:%S')) DESC,p.simulation_run_id DESC LIMIT 201 OFFSET ?
            """,page*PAGE_SIZE).stream().map(r -> new Run(publication(r),object(r.get("metadata_json")))).toList();
    }

    public Publication status(String run) {
        var rows=executor.query("SELECT simulation_run_id AS run_id,result_id,revision,publication_status AS state,reason " +
                "FROM gold_analytics_publication_status_v1 WHERE simulation_run_id = ?",run);
        return rows.isEmpty()?new Publication(run,null,0,"NOT_MATERIALIZED","No Gold publication exists for this run"):publication(rows.getFirst());
    }

    public Run catalog(Publication p) {
        if (!p.status().equals("PUBLISHED")) {
            var progress=executor.query("SELECT publication_metadata_json AS metadata_json " +
                    "FROM gold_analytics_publication_status_v1 WHERE simulation_run_id = ? AND revision = ?",
                    p.runId(),p.revision());
            return new Run(p,progress.isEmpty()?Map.of():object(progress.getFirst().get("metadata_json")));
        }
        var rows=executor.query("SELECT metadata_json FROM gold_run_catalog WHERE simulation_run_id = ? " +
                "AND toString(result_id) = ? AND revision = ? LIMIT 2",p.runId(),p.resultId(),p.revision());
        if (rows.size()!=1) throw new AnalyticsUnavailableException("Published catalog changed; refresh the selected run");
        return new Run(p,object(rows.getFirst().get("metadata_json")));
    }

    public List<Row> rows(Publication publication,String dataset,String purpose,String intersection,String direction,
                          Double start,Double end,int page) {
        String view=VIEWS.get(dataset);
        if (view==null) throw new IllegalArgumentException("Unknown analytical dataset");
        StringBuilder sql=new StringBuilder("SELECT row_payload_json,toString(result_id) AS result_id,revision FROM "+view+
                " WHERE simulation_run_id = ? AND toString(result_id) = ? AND revision = ? AND purpose = ?");
        List<Object> args=new ArrayList<>(List.of(publication.runId(),publication.resultId(),publication.revision(),purpose));
        if (start!=null) { sql.append(" AND window_start_sec >= ?");args.add(start); }
        if (end!=null) { sql.append(" AND window_end_sec <= ?");args.add(end); }
        if (intersection!=null) {
            if (dataset.equals("intersections")) { sql.append(" AND scope_id = ?");args.add(intersection); }
            else if (dataset.equals("directions")) {sql.append(" AND splitByChar('/',scope_id)[1] = ?");args.add(intersection);}
            else if (dataset.equals("movements")) {
                sql.append(" AND JSONExtractString(row_payload_json,'engineering','movement_parameters','intersection_id') = ?");args.add(intersection);
            } else if (dataset.equals("lanes")) {
                // Map boundary-only outgoing lanes through the published movement geometry.
                // Queue sensing scopes also include upstream segments, retained independently.
                sql.append("""
                     AND (arrayExists(s -> JSONExtractString(s,1) = ?,JSONExtractArrayRaw(row_payload_json,'scopes'))
                       OR JSONExtractString(row_payload_json,'engineering','lane_parameters','intersection_id') = ?
                       OR scope_id IN (SELECT JSONExtractString(row_payload_json,'engineering','movement_parameters','outgoing_lane_id')
                           FROM gold_movement_metrics WHERE simulation_run_id = ? AND toString(result_id) = ? AND revision = ?
                           AND purpose = ? AND JSONExtractString(row_payload_json,'engineering','movement_parameters','intersection_id') = ?))
                    """);
                args.addAll(List.of(intersection,intersection,publication.runId(),publication.resultId(),publication.revision(),purpose,intersection));
            }
        }
        if (direction!=null) {
            if (dataset.equals("directions")) {sql.append(" AND splitByChar('/',scope_id)[2] = ?");args.add(direction);}
            else if (dataset.equals("movements")) {
                sql.append(" AND JSONExtractString(row_payload_json,'engineering','movement_parameters','approach_id') = ?");args.add(direction);
            } else if (dataset.equals("lanes")) {
                sql.append(" AND (arrayExists(s -> JSONExtractString(s,2) = ?,JSONExtractArrayRaw(row_payload_json,'scopes')) " +
                        "OR JSONExtractString(row_payload_json,'engineering','lane_parameters','approach_id') = ?)");
                args.add(direction);args.add(direction);
            }
        }
        sql.append(" ORDER BY window_start_sec,window_end_sec,scope_id,row_id LIMIT ? OFFSET ?");
        args.add(PAGE_SIZE+1);args.add(page*PAGE_SIZE);
        return executor.query(sql.toString(),args.toArray()).stream().map(this::row).toList();
    }

    public Row row(Map<String,Object> source) {
        Map<String,Object> payload=object(source.get("row_payload_json"));
        Map<String,Metric> metrics=new LinkedHashMap<>();
        String grain=text(payload.get("grain")),population=text(payload.get("population_scope"));
        objectValue(payload.get("metrics")).forEach((name,value)->{
            Map<String,Object> evidence=objectValue(value);
            String scope=population;
            if (grain.equals("run")) scope=switch(name) {
                case "average_waiting_time_sec","average_travel_time_sec","average_time_loss_sec","median_travel_time_sec" -> "COMPLETED_DEPARTURE_COHORT";
                case "throughput_veh_per_hour" -> "NETWORK_ELIGIBLE_COMPLETIONS_IN_ARRIVAL_WINDOW";
                default -> "INTENDED_DEPARTURE_COHORT";
            };
            metrics.put(name,new Metric(evidence.get("value"),unit(name),text(evidence.get("status")),scope,
                    evidence.get("numerator"),evidence.get("denominator"),strings(evidence.get("reasons")),evidence));
        });
        payload.remove("metrics");
        return new Row(grain,text(payload.get("scope_id")),text(payload.get("purpose")),
                decimal(payload.get("window_start")),decimal(payload.get("window_end")),population,
                text(payload.get("metric_definition_version")),text(source.get("result_id")),
                ((Number)source.get("revision")).longValue(),metrics,payload);
    }

    public static String unit(String name) {
        if (name.equals("average_queue_spatial_length_m")||name.equals("p95_queue_spatial_length_m")||name.equals("maximum_queue_spatial_length_m")) return "m/monitored lane";
        if (name.contains("pcu_h")) return "PCU/h";
        if (name.equals("throughput_veh_per_hour")||name.endsWith("veh_h")) return "veh/h";
        if (name.equals("average_waiting_time_sec")||name.equals("average_travel_time_sec")||name.equals("average_time_loss_sec")||name.equals("median_travel_time_sec")) return "s/completed vehicle";
        if (name.equals("average_departure_delay_sec")) return "s/inserted vehicle";
        if (name.equals("model_delay_sec")) return "s/vehicle";
        if (name.endsWith("_pct")) return "%";
        if (name.endsWith("_kmh")) return "km/h";
        if (Set.of("protected_green_sec","permissive_green_sec","red_sec","yellow_sec").contains(name)) return "physical-link-seconds";
        if (name.endsWith("_sec")) return "s";
        if (name.contains("queued_vehicle_count")) return "veh/monitored lane";
        if (name.equals("observed_residual_queue_veh")) return "veh/green-end lane observation";
        if (name.equals("degree_of_saturation")||name.equals("effective_green_ratio")) return "ratio";
        return name.equals("los")?"LOS":"count";
    }

    public Map<String,Object> object(Object raw) {
        String value=text(raw);
        if (value.isBlank()||value.equals("null")) return new LinkedHashMap<>();
        try { return mapper.readValue(value,new TypeReference<LinkedHashMap<String,Object>>(){}); }
        catch (RuntimeException e) { throw new AnalyticsUnavailableException("Malformed published Gold payload"); }
    }
    @SuppressWarnings("unchecked")
    public static Map<String,Object> objectValue(Object value) {return value instanceof Map<?,?>?(Map<String,Object>)value:Map.of();}
    private static List<String> strings(Object v) {return v instanceof List<?> list?list.stream().map(String::valueOf).toList():List.of();}
    public static String text(Object v) {return v==null?"":String.valueOf(v);}
    private static double decimal(Object v) {return v instanceof Number n?n.doubleValue():0;}
    private static Publication publication(Map<String,Object> r) {return new Publication(text(r.get("run_id")),text(r.get("result_id")),((Number)r.get("revision")).longValue(),text(r.get("state")),text(r.get("reason")));}
}
