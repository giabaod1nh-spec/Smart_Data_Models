package com.traffic.server.analytics.serving;

import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.security.test.context.support.WithMockUser;
import tools.jackson.databind.ObjectMapper;

import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.get;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

@SpringBootTest(properties={"app.gold-serving.enabled=true","GOLD_SERVING_INTERNAL_TOKEN=fixture-token-aaaaaaaaaaaaaaaaaaaaaaaaaaaaaaaa"})
@AutoConfigureMockMvc
@ActiveProfiles("test")
class GoldServingSecurityTest {
    @Autowired MockMvc mvc;
    @MockitoBean GoldServingClient client;

    @Test void anonymousCannotReachAdapter() throws Exception {
        mvc.perform(get("/api/analytics/v1/runs")).andExpect(status().isUnauthorized())
                .andExpect(header().exists("X-Request-Id")).andExpect(header().string("Cache-Control","no-store"));
        verifyNoInteractions(client);
    }
    @Test @WithMockUser(roles="USER") void nonAdminCannotReachAdapter() throws Exception {
        mvc.perform(get("/api/analytics/v1/runs")).andExpect(status().isForbidden());
        verifyNoInteractions(client);
    }
    @Test @WithMockUser(roles="ADMIN") void adminUsesIndependentServingPath() throws Exception {
        when(client.get(any(),any(),any(),any())).thenReturn(new GoldServingClient.Reply(200,
            new ObjectMapper().readTree("{\"contractVersion\":\"gold-serving-v1\",\"items\":[]}"),null,null,null));
        mvc.perform(get("/api/analytics/v1/runs")).andExpect(status().isOk())
                .andExpect(jsonPath("$.status").value(200)).andExpect(jsonPath("$.data.items").isArray());
    }
    @Test @WithMockUser(roles="ADMIN") void arbitraryQueryIsRejectedBeforeAdapter() throws Exception {
        mvc.perform(get("/api/analytics/v1/runs").param("checkpoint","forbidden"))
                .andExpect(status().isBadRequest()).andExpect(jsonPath("$.error.code").value("INVALID_QUERY"));
        verifyNoInteractions(client);
    }

    @Test @WithMockUser(roles="ADMIN") void encodedPublicEnvelopeCannotExceedBudget() throws Exception {
        var oversized=new ObjectMapper().readTree("{\"blob\":\""+"x".repeat(512*1024)+"\"}");
        when(client.get(any(),any(),any(),any())).thenReturn(new GoldServingClient.Reply(200,oversized,null,null,null));
        mvc.perform(get("/api/analytics/v1/overview").param("runKey","a".repeat(64)).param("duration","60"))
                .andExpect(status().isUnprocessableEntity()).andExpect(jsonPath("$.error.code").value("QUERY_BUDGET_EXCEEDED"));
    }
}
