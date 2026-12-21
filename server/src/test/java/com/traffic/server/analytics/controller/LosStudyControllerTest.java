package com.traffic.server.analytics.controller;

import com.traffic.server.analytics.config.AnalyticsProperties;
import com.traffic.server.analytics.config.ClickHouseQueryExecutor;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.security.test.context.support.WithMockUser;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.test.web.servlet.setup.MockMvcBuilders;
import tools.jackson.databind.ObjectMapper;
import java.util.List;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@WebMvcTest(LosStudyController.class)
@TestPropertySource(properties="app.analytics.enabled=true")
class LosStudyControllerTest {
    @Autowired MockMvc mvc;
    @MockitoBean ClickHouseQueryExecutor db;
    @Autowired ObjectMapper mapper;

    @Test void authenticationRequired() throws Exception {
        mvc.perform(get("/api/analytics/los23")).andExpect(status().isUnauthorized());
        verifyNoInteractions(db);
    }

    @Test @WithMockUser(roles="ADMIN") void emptyStudies() throws Exception {
        when(db.query(anyString())).thenReturn(List.of());
        mvc.perform(get("/api/analytics/los23")).andExpect(status().isOk())
            .andExpect(jsonPath("$.data").isEmpty());
    }

    @Test @WithMockUser(roles="ADMIN") void filtersByExactRun() throws Exception {
        when(db.query(anyString(), eq("requested"))).thenReturn(List.of());
        mvc.perform(get("/api/analytics/los23").param("runId", "requested"))
            .andExpect(status().isOk()).andExpect(jsonPath("$.data").isEmpty());
        verify(db).query(contains("simulation_run_id"), eq("requested"));
    }

    @Test @EnabledIfSystemProperty(named="los23.integration", matches="true")
    void clickHouseReadBack() throws Exception {
        var ch = new AnalyticsProperties.ClickHouse("127.0.0.1",8123,"smart_traffic",
            "gold_dashboard_reader",System.getenv().getOrDefault("GOLD_SERVING_CLICKHOUSE_PASSWORD",""),
            3000,10000,true);
        var executor = new ClickHouseQueryExecutor(new AnalyticsProperties(true,false,0,ch,null));
        var real = MockMvcBuilders.standaloneSetup(new LosStudyController(executor, mapper)).build();
        var response = real.perform(get("/api/analytics/los23")).andExpect(status().isOk())
            .andExpect(jsonPath("$.data[0].snapshot.lanes.length()").value(23))
            .andExpect(jsonPath("$.data[0].snapshot.demand.target_vph").value(4800))
            .andReturn().getResponse().getContentAsByteArray();
        String run = System.getProperty("los23.run");
        if (run != null) {
            real.perform(get("/api/analytics/los23").param("runId",run))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.length()").value(1))
                .andExpect(jsonPath("$.data[0].snapshot.demand.simulation_run_id").value(run))
                .andExpect(jsonPath("$.data[0].snapshot.windows[0].lanes.length()").value(23));
        }
        java.nio.file.Files.write(java.nio.file.Path.of("target/los23-response.json"),response);
    }
}
