package com.traffic.server.service;

import com.traffic.server.config.AppProperties;
import com.traffic.server.payload.*;
import org.junit.jupiter.api.Test;

import java.util.List;

import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;

class RealtimeConsistencyCheckerTest {

    private final RealtimeConsistencyChecker checker = new RealtimeConsistencyChecker(
            new AppProperties(
                    new AppProperties.ControlApi("http://localhost:9090", 5000, 65536, ""),
                    new AppProperties.Control(false, false, true),
                    new AppProperties.ContextProvider("http://localhost:3004/x"),
                    new AppProperties.Realtime(150L, 0.0001, 2.0),
                    new AppProperties.Security(new AppProperties.Security.Admin("admin", "admin123"))
            ));

    @Test
    void consistentWhenMetadataMatches() {
        ProjectorCurrentRunResponse currentRun = currentRun();
        IntersectionResponse intersection = baseIntersection();
        TrafficLightResponse tl = trafficLightMatching(intersection);
        RealtimeMetadata meta = checker.buildMetadata(
                currentRun, intersection, List.of(tl), List.of(), List.of());
        assertTrue(meta.getConsistent());
    }

    @Test
    void inconsistentWhenSimulationTimeDiffers() {
        ProjectorCurrentRunResponse currentRun = currentRun();
        IntersectionResponse intersection = baseIntersection();
        TrafficLightResponse tl = trafficLightMatching(intersection);
        tl.setSimulationTime(999.0);
        RealtimeMetadata meta = checker.buildMetadata(
                currentRun, intersection, List.of(tl), List.of(), List.of());
        assertFalse(meta.getConsistent());
        assertTrue(meta.getConsistencyIssues().stream()
                .anyMatch(s -> s.contains("simulationTime")));
    }

    @Test
    void missingOrDifferentObservationIdentityFailsClosed() {
        var intersection = baseIntersection();
        var light = trafficLightMatching(intersection);
        light.setObservationId(null);
        assertFalse(checker.buildMetadata(currentRun(), intersection, List.of(light), List.of(), List.of()).getConsistent());
        light.setObservationId("different-cycle");
        assertFalse(checker.buildMetadata(currentRun(), intersection, List.of(light), List.of(), List.of()).getConsistent());
    }

    private static ProjectorCurrentRunResponse currentRun() {
        return new ProjectorCurrentRunResponse(
                "run-1",
                "normal",
                120.5,
                "ACTIVE",
                120,
                0.5,
                "2026-08-05T00:00:00Z", 1L, "APPLIED", "RUNNING",
                "observation-120", "2026-08-05T00:00:00Z", "2026-08-05T00:00:00Z", null, null, null
        );
    }

    private static IntersectionResponse baseIntersection() {
        return IntersectionResponse.builder()
                .id("urn:ngsi-ld:Intersection:A")
                .runGeneration(1L).cycleSequence(120L).observationId("observation-120")
                .refTrafficLights(List.of("urn:ngsi-ld:TrafficLight:A-North"))
                .refVehicleSensors(List.of("urn:ngsi-ld:VehicleSensor:A:NORTHBOUND"))
                .refCameras(List.of("urn:ngsi-ld:Camera:A"))
                .simulationRunId("run-1")
                .simulationTime(120.5)
                .scenarioId("normal")
                .build();
    }

    private static TrafficLightResponse trafficLightMatching(IntersectionResponse intersection) {
        return TrafficLightResponse.builder()
                .id("urn:ngsi-ld:TrafficLight:A-North")
                .runGeneration(1L).cycleSequence(120L).observationId("observation-120")
                .simulationRunId(intersection.getSimulationRunId())
                .simulationTime(intersection.getSimulationTime())
                .scenarioId(intersection.getScenarioId())
                .build();
    }
}
