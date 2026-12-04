package com.traffic.server.payload;

import com.fasterxml.jackson.annotation.JsonIgnoreProperties;
import com.fasterxml.jackson.annotation.JsonInclude;
import java.util.Map;

@JsonInclude(JsonInclude.Include.NON_NULL)
@JsonIgnoreProperties(ignoreUnknown = true)
public record ProjectorCurrentRunResponse(
        String simulationRunId, String scenarioId, Double simulationTime, String status,
        Integer lastAppliedCycle, Double freshnessSeconds, String updatedAt,
        Long runGeneration, String projectionStatus, String lifecycleStatus,
        String observationId, String capturedAt, String appliedAt, String topologyDigest,
        Map<String, Map<String, Object>> intersections, String fault,
        String runtimeLiveness, String lastHeartbeatAt, String terminatedAt, String terminationReason) {
    public ProjectorCurrentRunResponse(String run, String scenario, Double time, String status,
                                      Integer cycle, Double freshness, String updated) {
        this(run, scenario, time, status, cycle, freshness, updated,
                null, null, status, null, null, null, null, null, null,
                null, null, null, null);
    }

    public ProjectorCurrentRunResponse(
            String simulationRunId, String scenarioId, Double simulationTime, String status,
            Integer lastAppliedCycle, Double freshnessSeconds, String updatedAt,
            Long runGeneration, String projectionStatus, String lifecycleStatus,
            String observationId, String capturedAt, String appliedAt, String topologyDigest,
            Map<String, Map<String, Object>> intersections, String fault) {
        this(simulationRunId, scenarioId, simulationTime, status, lastAppliedCycle, freshnessSeconds, updatedAt,
                runGeneration, projectionStatus, lifecycleStatus, observationId, capturedAt, appliedAt, topologyDigest,
                intersections, fault, null, null, null, null);
    }
}
