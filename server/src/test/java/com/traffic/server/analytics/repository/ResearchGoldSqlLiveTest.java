package com.traffic.server.analytics.repository;

import com.traffic.server.analytics.config.AnalyticsProperties;
import com.traffic.server.analytics.config.ClickHouseQueryExecutor;
import com.traffic.server.analytics.dto.research.ResearchAnalytics.Publication;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;
import java.util.HashSet;

import static org.junit.jupiter.api.Assertions.*;

@Tag("live")
class ResearchGoldSqlLiveTest {
    private final ClickHouseQueryExecutor executor=new ClickHouseQueryExecutor(new AnalyticsProperties(
        true,false,86400L,new AnalyticsProperties.ClickHouse("localhost",8123,"smart_traffic",
        "gold_dashboard_reader","",3000,45000,true),new AnalyticsProperties.Definition("v1.0",1,0)));
    private final ClickHouseResearchRepository repo=new ClickHouseResearchRepository(executor,new ObjectMapper());
    private final String run="668f45ab-c548-46af-91ab-3400190d0458";

    @Test void scopedStatusMatchesOriginalSignatureValidation() {
        var expected=executor.query("SELECT result_id,revision,publication_status AS state,reason " +
            "FROM gold_analytics_publication_status_v1 WHERE simulation_run_id=?",run).getFirst();
        var actual=repo.status(run);
        assertEquals(expected.get("result_id").toString(),actual.resultId());
        assertEquals(((Number)expected.get("revision")).longValue(),actual.revision());
        assertEquals(expected.get("state").toString(),actual.status());
        assertEquals(expected.get("reason").toString(),actual.reason());
    }

    @Test void allDatasetPagesMatchExistingGoldMarts() {
        Publication p=repo.status(run);
        assertEquals("PUBLISHED",p.status());
        var views=Map.of("evaluation","gold_run_metrics","network","gold_network_metrics",
            "intersections","gold_intersection_metrics","directions","gold_direction_metrics",
            "lanes","gold_lane_metrics","movements","gold_movement_metrics");
        for(var entry:views.entrySet()) {
            var expected=executor.query("SELECT row_payload_json,toString(result_id) AS result_id,revision FROM "+entry.getValue()+
                " WHERE simulation_run_id=? AND toString(result_id)=? AND revision=? AND purpose=? " +
                "ORDER BY window_start_sec,window_end_sec,scope_id,row_id LIMIT 201 OFFSET 0",
                run,p.resultId(),p.revision(),"OPERATIONAL_60").stream().map(repo::row).toList();
            var actual=repo.rows(p,entry.getKey(),"OPERATIONAL_60",null,null,null,null,0);
            assertEquals(expected,actual,entry.getKey());
        }
    }

    @Test void scopedLaneFilterMatchesPublishedMovementGeometry() {
        Publication p=repo.status(run);
        var intersections=repo.rows(p,"intersections","OPERATIONAL_60",null,null,null,null,0);
        assertFalse(intersections.isEmpty());
        String intersection=intersections.getFirst().scopeId();
        double start=intersections.getFirst().startTime(),end=intersections.getFirst().endTime();
        // Read the two existing marts separately. Their original nested join
        // exceeds the 1 GiB production query limit before returning any rows.
        var movements=executor.query("""
            SELECT row_payload_json,toString(result_id) AS result_id,revision FROM gold_movement_metrics
            WHERE simulation_run_id=? AND toString(result_id)=? AND revision=? AND purpose='OPERATIONAL_60'
              AND window_start_sec>=? AND window_end_sec<=?
            ORDER BY window_start_sec,window_end_sec,scope_id,row_id LIMIT 10000
            """,run,p.resultId(),p.revision(),start,end).stream().map(repo::row).toList();
        var outgoing=new HashSet<String>();
        for(var row:movements) {
            var engineering=ClickHouseResearchRepository.objectValue(row.details().get("engineering"));
            var parameters=ClickHouseResearchRepository.objectValue(engineering.get("movement_parameters"));
            if(intersection.equals(parameters.get("intersection_id"))) outgoing.add(parameters.get("outgoing_lane_id").toString());
        }
        var expected=executor.query("""
            SELECT row_payload_json,toString(result_id) AS result_id,revision FROM gold_lane_metrics
            WHERE simulation_run_id=? AND toString(result_id)=? AND revision=? AND purpose='OPERATIONAL_60'
              AND window_start_sec>=? AND window_end_sec<=?
            ORDER BY window_start_sec,window_end_sec,scope_id,row_id LIMIT 10000
            """,run,p.resultId(),p.revision(),start,end)
            .stream().map(repo::row).filter(row->{
                var engineering=ClickHouseResearchRepository.objectValue(row.details().get("engineering"));
                var parameters=ClickHouseResearchRepository.objectValue(engineering.get("lane_parameters"));
                if(intersection.equals(parameters.get("intersection_id")) || outgoing.contains(row.scopeId())) return true;
                Object scopes=row.details().get("scopes");
                return scopes instanceof List<?> list && list.stream().anyMatch(scope ->
                    scope instanceof List<?> parts && !parts.isEmpty() && intersection.equals(parts.getFirst()));
            }).limit(201).toList();
        assertEquals(expected,repo.rows(p,"lanes","OPERATIONAL_60",intersection,null,start,end,0));
    }
}
