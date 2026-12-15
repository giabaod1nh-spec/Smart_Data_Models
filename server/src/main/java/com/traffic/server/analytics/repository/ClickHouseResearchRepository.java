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
    private static final Map<String,String> GRAINS = Map.of(
            "evaluation","run", "network","network", "intersections","intersection",
            "directions","direction", "lanes","lane", "movements","movement");
    public static final int PAGE_SIZE = 200;

    public ClickHouseResearchRepository(ClickHouseQueryExecutor executor, ObjectMapper mapper) {
        this.executor=executor; this.mapper=mapper;
    }

    public List<Run> runs(int page) {
        return executor.query("""
            SELECT p.simulation_run_id AS run_id,p.result_id AS result_id,p.revision AS revision,
                   p.publication_status AS state,p.reason AS reason,
                   p.publication_metadata_json AS metadata_json
            FROM gold_analytics_publication_status_v1 p
            ORDER BY coalesce(nullIf(JSONExtractString(p.publication_metadata_json,'manifest','timestamp'),''),
                     formatDateTime(p.publication_updated_at,'%Y-%m-%dT%H:%i:%S')) DESC,p.simulation_run_id DESC LIMIT 201 OFFSET ?
            """,page*PAGE_SIZE).stream().map(r -> {
                // Publication metadata and the catalog row are committed from
                // the same materializer metadata. Reading the publication avoids
                // evaluating the published marts and signatures a second time.
                Run run = new Run(publication(r),object(r.get("metadata_json")));
                if (run.metadata().isEmpty() && "PUBLISHED".equals(run.publication().status())) {
                    return catalog(run.publication()); // Publications predating metadata_json.
                }
                return run;
            }).toList();
    }

    public record ComparisonEvidence(Run run, List<Row> evaluation, List<Row> network) {}

    public Map<String,Publication> comparisonStatuses(String fixed, String adaptive) {
        var results = new HashMap<String,Publication>();
        for (String id : List.of(fixed, adaptive)) {
            results.put(id, new Publication(id,null,0,"NOT_MATERIALIZED","No Gold publication exists for this run"));
        }
        var rows = executor.query("""
            SELECT simulation_run_id AS run_id,result_id,revision,publication_status AS state,reason
            FROM gold_analytics_publication_status_v1 WHERE simulation_run_id IN (?, ?)
            """, fixed, adaptive);
        for (var row : rows) {
            Publication current = publication(row);
            results.put(current.runId(), current);
        }
        return results;
    }

    public Map<String,ComparisonEvidence> comparisonEvidence(Map<String,Publication> publications) {
        var results = new HashMap<String,ComparisonEvidence>();
        var published = new ArrayList<Publication>();
        for (var p : publications.values()) {
            if ("PUBLISHED".equals(p.status())) published.add(p);
            else results.put(p.runId(), new ComparisonEvidence(catalog(p), List.of(), List.of()));
        }
        if (published.isEmpty()) return results;

        // The catalog, run and network marts are all filters over this published view.
        // Keep a second row per grain so duplicates still fail the cardinality checks.
        var args = new ArrayList<Object>();
        var keys = new StringJoiner(" OR ");
        for (var p : published) {
            keys.add("(simulation_run_id = ? AND toString(result_id) = ? AND revision = ?)");
            args.addAll(List.of(p.runId(), p.resultId(), p.revision()));
        }
        var rows = executor.query("""
            SELECT simulation_run_id AS run_id,toString(result_id) AS result_id,revision,grain,
                   if(grain='catalog',metadata_json,row_payload_json) AS row_payload_json
            FROM gold_analytics_published_v1
            WHERE (grain='catalog' OR (grain IN ('run','network') AND purpose='OFFICIAL'))
              AND (%s)
            LIMIT 2 BY simulation_run_id,grain
            """.formatted(keys), args.toArray());
        for (var p : published) {
            var catalogs = new ArrayList<Run>();
            var evaluation = new ArrayList<Row>();
            var network = new ArrayList<Row>();
            for (var source : rows) {
                if (!p.runId().equals(source.get("run_id"))) continue;
                switch (text(source.get("grain"))) {
                    case "catalog" -> catalogs.add(new Run(p,object(source.get("row_payload_json"))));
                    case "run" -> evaluation.add(row(source));
                    case "network" -> network.add(row(source));
                }
            }
            if (catalogs.size()!=1) throw new AnalyticsUnavailableException("Published catalog changed; refresh the selected run");
            results.put(p.runId(), new ComparisonEvidence(catalogs.getFirst(), evaluation, network));
        }
        return results;
    }

    public Publication status(String run) {
        var rows=executor.query(ResearchGoldSql.STATUS,run,run,run);
        return rows.isEmpty()?new Publication(run,null,0,"NOT_MATERIALIZED","No Gold publication exists for this run"):publication(rows.getFirst());
    }

    public Run catalog(Publication p) {
        if (!p.status().equals("PUBLISHED")) {
            var progress=executor.query("SELECT publication_metadata_json AS metadata_json " +
                    "FROM gold_analytics_current_publication_v1 WHERE simulation_run_id = ? AND revision = ?",
                    p.runId(),p.revision());
            return new Run(p,progress.isEmpty()?Map.of():object(progress.getFirst().get("metadata_json")));
        }
        var rows=executor.query("SELECT JSONExtractRaw(row_payload_json,'metadata') AS metadata_json FROM (" +
                ResearchGoldSql.LOGICAL_ROWS + ") WHERE JSONExtractString(row_payload_json,'grain')='catalog' LIMIT 2",
                p.runId(),p.resultId());
        if (rows.size()!=1) throw new AnalyticsUnavailableException("Published catalog changed; refresh the selected run");
        return new Run(p,object(rows.getFirst().get("metadata_json")));
    }

    public List<Row> rows(Publication publication,String dataset,String purpose,String intersection,String direction,
                          Double start,Double end,int page) {
        String grain=GRAINS.get(dataset);
        if (grain==null) throw new IllegalArgumentException("Unknown analytical dataset");
        StringBuilder sql=new StringBuilder(ResearchGoldSql.ROWS);
        List<Object> args=new ArrayList<>(List.of(publication.runId(),publication.resultId(),publication.revision(),grain,purpose));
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
                           FROM (%s) WHERE JSONExtractString(row_payload_json,'grain')='movement'
                           AND JSONExtractString(row_payload_json,'purpose') = ? AND JSONExtractString(row_payload_json,'engineering','movement_parameters','intersection_id') = ?))
                    """.formatted(ResearchGoldSql.LOGICAL_ROWS));
                args.addAll(List.of(intersection,intersection,publication.runId(),publication.resultId(),purpose,intersection));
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
