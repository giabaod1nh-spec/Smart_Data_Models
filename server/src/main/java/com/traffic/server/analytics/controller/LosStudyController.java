package com.traffic.server.analytics.controller;

import com.traffic.server.analytics.config.ClickHouseQueryExecutor;
import com.traffic.server.payload.ApiResponse;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.HttpStatus;
import org.springframework.web.bind.annotation.*;
import org.springframework.web.server.ResponseStatusException;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.util.List;

@RestController
@RequestMapping("/api/analytics/los23")
@ConditionalOnProperty(name = "app.analytics.enabled", havingValue = "true")
public class LosStudyController {
    private final ClickHouseQueryExecutor db;
    private final ObjectMapper mapper;

    public LosStudyController(ClickHouseQueryExecutor db, ObjectMapper mapper) {
        this.db = db;
        this.mapper = mapper;
    }

    public record Study(String id, String publishedAt, JsonNode snapshot) {}

    @GetMapping
    public ApiResponse<List<Study>> recent(@RequestParam(required = false) String runId) {
        String sql = """
            SELECT study_id, formatDateTime(published_at, '%Y-%m-%dT%H:%i:%SZ', 'UTC') AS stamp, payload
            FROM gold_los23_studies_v1 FINAL
            """;
        var rows = runId == null
            ? db.query(sql + " ORDER BY published_at DESC, study_id DESC LIMIT 10")
            : db.query(sql + " WHERE JSONExtractString(payload, 'demand', 'simulation_run_id') = ?"
                    + " ORDER BY JSONExtractUInt(payload, 'seconds') DESC,"
                    + " JSONExtractBool(payload, 'progressive') ASC, published_at DESC, study_id DESC LIMIT 1", runId);
        return ApiResponse.success(rows.stream().map(row -> {
            var data = mapper.readTree(row.get("payload").toString());
            if (!"los23.v1".equals(data.path("schema").asText()) || data.path("lanes").size() != 23) {
                throw new ResponseStatusException(HttpStatus.SERVICE_UNAVAILABLE, "Invalid study snapshot");
            }
            return new Study(row.get("study_id").toString(), row.get("stamp").toString(), data);
        }).toList());
    }
}
