package com.traffic.server.analytics.repository;

import com.traffic.server.analytics.config.AnalyticsProperties;
import com.traffic.server.analytics.config.ClickHouseQueryExecutor;
import com.traffic.server.analytics.service.ResearchAnalyticsService;
import org.junit.jupiter.api.Tag;
import org.junit.jupiter.api.Test;
import tools.jackson.databind.ObjectMapper;

import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;

@Tag("live")
class ResearchComparisonSqlLiveTest {
    private final ClickHouseQueryExecutor executor=new ClickHouseQueryExecutor(new AnalyticsProperties(
        true,false,86400L,new AnalyticsProperties.ClickHouse("localhost",8123,"smart_traffic",
        "gold_dashboard_reader","",3000,15000,true),new AnalyticsProperties.Definition("v1.0",1,0)));
    private final ClickHouseResearchRepository repo=new ClickHouseResearchRepository(executor,new ObjectMapper());
    private final String fixed="f9a224d5-0218-41b1-9de3-807356f2ada1";
    private final String adaptive="ff7f76ef-8f49-4ac5-baed-692b80ee46d1";

    @Test void catalogMatchesPublicationSignatureViewForEveryCurrentRun() {
        var expected=executor.query("SELECT simulation_run_id,result_id,revision,publication_status,reason " +
            "FROM gold_analytics_publication_status_v1");
        var actual=repo.runs(0);
        assertEquals(expected.size(),actual.size());
        for(var row:expected) {
            var publication=actual.stream().filter(r->r.publication().runId().equals(row.get("simulation_run_id")))
                .findFirst().orElseThrow().publication();
            assertEquals(row.get("result_id").toString(),publication.resultId());
            assertEquals(((Number)row.get("revision")).longValue(),publication.revision());
            assertEquals(row.get("publication_status").toString(),publication.status());
            assertEquals(row.get("reason").toString(),publication.reason());
        }
    }

    @Test void selectedPairPreservesOfficialEvidenceAndComparisonRules() {
        var statuses=repo.comparisonStatuses(fixed,adaptive);
        assertEquals(2,statuses.size());
        var evidence=repo.comparisonEvidence(statuses);
        for(String id:new String[]{fixed,adaptive}) {
            var p=statuses.get(id);
            assertEquals("PUBLISHED",p.status());
            var observed=evidence.get(id);
            assertEquals(repo.catalog(p),observed.run());
            assertEquals(repo.rows(p,"evaluation","OFFICIAL",null,null,null,null,0),observed.evaluation());
            assertEquals(repo.rows(p,"network","OFFICIAL",null,null,null,null,0),observed.network());
            assertEquals(1,observed.evaluation().size());
            assertEquals(1,observed.network().size());
        }
        var comparison=new ResearchAnalyticsService(repo).compare(fixed,adaptive);
        assertTrue(comparison.compatible(),comparison.toString());
        assertEquals(5,comparison.metrics().size());
    }

    @Test void missingRunRetainsNotMaterializedStatusWithoutOldEvidence() {
        var missing=repo.comparisonStatuses("codex-absent-comparison-run",adaptive);
        assertEquals("NOT_MATERIALIZED",missing.get("codex-absent-comparison-run").status());
        var evidence=repo.comparisonEvidence(Map.of("codex-absent-comparison-run",missing.get("codex-absent-comparison-run")));
        assertTrue(evidence.get("codex-absent-comparison-run").evaluation().isEmpty());
        assertTrue(evidence.get("codex-absent-comparison-run").network().isEmpty());
    }
}
