package com.traffic.server.analytics.repository;

import com.traffic.server.analytics.config.ClickHouseQueryExecutor;
import org.junit.jupiter.api.Test;
import org.mockito.ArgumentCaptor;
import tools.jackson.databind.ObjectMapper;

import java.util.List;
import java.util.Map;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class ClickHouseResearchRepositoryTest {
    @Test void catalogUsesCommittedMetadataAndOneStatusQuery() {
        var executor=mock(ClickHouseQueryExecutor.class);
        var repo=new ClickHouseResearchRepository(executor,new ObjectMapper());
        when(executor.query(anyString(),eq(200))).thenReturn(List.of(Map.of(
            "run_id","run-1","result_id","result-1","revision",4L,"state","PUBLISHED","reason","",
            "metadata_json","{\"manifest\":{\"timestamp\":\"2026-12-15T12:00:00Z\"},\"actual_cutoff\":70}")));
        var result=repo.runs(1);
        assertEquals(1,result.size());
        assertEquals(70,result.getFirst().metadata().get("actual_cutoff"));
        assertEquals("PUBLISHED",result.getFirst().publication().status());
        var sql=ArgumentCaptor.forClass(String.class);
        verify(executor).query(sql.capture(),eq(200));
        assertTrue(sql.getValue().contains("gold_analytics_current_publication_v1"));
        assertFalse(sql.getValue().contains("gold_run_catalog"));
        assertTrue(sql.getValue().contains("LIMIT 201 OFFSET ?"));
        assertEquals(1,sql.getValue().chars().filter(c->c=='?').count());
        verifyNoMoreInteractions(executor);
    }

    @Test void legacyPublicationReadsItsCatalogMetadata() {
        var executor=mock(ClickHouseQueryExecutor.class);
        var repo=new ClickHouseResearchRepository(executor,new ObjectMapper());
        when(executor.query(anyString(),eq(0))).thenReturn(List.of(Map.of(
            "run_id","old-run","result_id","old-result","revision",1L,"state","PUBLISHED","reason","",
            "metadata_json","{}")));
        when(executor.query(anyString(),eq("old-run"),eq("old-result")))
            .thenReturn(List.of(Map.of("metadata_json","{\"actual_cutoff\":420}")));
        assertEquals(420,repo.runs(0).getFirst().metadata().get("actual_cutoff"));
        verify(executor).query(contains("JSONExtractRaw(row_payload_json,'metadata')"),eq("old-run"),eq("old-result"));
    }

    @Test void waitingPublicationDoesNotReadAnOldCatalog() {
        var executor=mock(ClickHouseQueryExecutor.class);
        var repo=new ClickHouseResearchRepository(executor,new ObjectMapper());
        when(executor.query(anyString(),eq(0))).thenReturn(List.of(Map.of(
            "run_id","pending","result_id","","revision",2L,"state","WAITING_FOR_SILVER","reason","waiting",
            "metadata_json","{}")));
        assertTrue(repo.runs(0).getFirst().metadata().isEmpty());
        verify(executor).query(anyString(),eq(0));
        verifyNoMoreInteractions(executor);
    }
}
