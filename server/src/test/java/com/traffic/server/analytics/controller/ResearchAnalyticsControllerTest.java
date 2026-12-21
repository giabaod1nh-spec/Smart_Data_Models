package com.traffic.server.analytics.controller;

import com.traffic.server.analytics.dto.research.ResearchAnalytics.*;
import com.traffic.server.analytics.service.ResearchAnalyticsService;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.webmvc.test.autoconfigure.WebMvcTest;
import org.springframework.security.test.context.support.WithMockUser;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.context.TestPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import java.util.List;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@WebMvcTest(ResearchAnalyticsController.class)
@TestPropertySource(properties="app.analytics.enabled=true")
class ResearchAnalyticsControllerTest {
    @Autowired MockMvc mvc;
    @MockitoBean ResearchAnalyticsService service;
    @Test @WithMockUser(roles="ADMIN") void purposeDefaultsToOfficialAndPublicationSurvives() throws Exception {
        when(service.metrics(eq("run"),eq("evaluation"),eq("OFFICIAL"),isNull(),isNull(),isNull(),isNull(),isNull(),eq(0)))
                .thenReturn(new Page(new Publication("run","result",14,"PUBLISHED",""),List.of(),0,false));
        mvc.perform(get("/api/analytics/runs/run/evaluation")).andExpect(status().isOk())
                .andExpect(jsonPath("$.data.publication.revision").value(14)).andExpect(jsonPath("$.data.items").isEmpty());
    }
    @Test void authenticationRemainsRequired() throws Exception {
        mvc.perform(get("/api/analytics/runs")).andExpect(status().isUnauthorized());
    }
    @Test @WithMockUser(roles="ADMIN") void missingRouteIsNotAnInternalServerError() throws Exception {
        mvc.perform(get("/api/analytics/not-a-route")).andExpect(status().isNotFound());
    }
    @Test @WithMockUser(roles="ADMIN") void exposesComparisonPolicyBeforeAnExpensiveRun() throws Exception {
        mvc.perform(get("/api/analytics/comparison-policy")).andExpect(status().isOk())
            .andExpect(jsonPath("$.data.routeGenerationPolicy").value("deterministic-runtime-preparation-v1"));
    }
}
