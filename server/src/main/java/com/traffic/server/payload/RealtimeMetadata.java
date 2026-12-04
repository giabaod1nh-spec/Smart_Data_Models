package com.traffic.server.payload;

import com.fasterxml.jackson.annotation.JsonInclude;
import lombok.*;

import java.util.List;

@Setter
@Getter
@NoArgsConstructor
@AllArgsConstructor
@Builder
@JsonInclude(JsonInclude.Include.NON_NULL)
public class RealtimeMetadata {

    private String simulationRunId;
    private Long runGeneration;
    private Long cycleSequence;
    private String observationId;
    private String lifecycleStatus;
    private String runtimeLiveness;
    private String lastHeartbeatAt;
    private String terminatedAt;
    private String terminationReason;
    private String projectionStatus;
    private String capturedAt;
    private String appliedAt;
    private Double simulationTime;
    private String scenarioId;
    private Boolean consistent;
    private List<String> consistencyIssues;
    private String projectorStatus;
    private Double freshnessSeconds;
}
