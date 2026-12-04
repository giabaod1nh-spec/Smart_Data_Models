package com.traffic.server.service;

import com.traffic.server.config.AppProperties;
import com.traffic.server.payload.*;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.List;

@Service
public class RealtimeConsistencyChecker {

    private final double tolerance;

    public RealtimeConsistencyChecker(AppProperties appProperties) {
        this.tolerance = appProperties.realtime().simulationTimeTolerance();
    }

    public RealtimeMetadata buildMetadata(ProjectorCurrentRunResponse currentRun,
                                          IntersectionResponse intersection,
                                          List<TrafficLightResponse> trafficLights,
                                          List<VehicleSensorResponse> vehicleSensors,
                                          List<CameraResponse> cameras) {
        List<String> issues = new ArrayList<>();
        if (intersection.getRefTrafficLights() == null || intersection.getRefTrafficLights().isEmpty()
                || intersection.getRefVehicleSensors() == null || intersection.getRefVehicleSensors().isEmpty()
                || intersection.getRefCameras() == null || intersection.getRefCameras().isEmpty()) {
            issues.add("Intersection missing required entity references");
        }
        String runId = currentRun.simulationRunId();
        Double simTime = currentRun.simulationTime();
        String scenarioId = currentRun.scenarioId();

        checkEntity("Intersection", intersection.getId(), runId, simTime, scenarioId,
                intersection.getSimulationRunId(), intersection.getSimulationTime(), intersection.getScenarioId(), currentRun, intersection.getRunGeneration(), intersection.getCycleSequence(), intersection.getObservationId(),
                issues);

        for (TrafficLightResponse tl : trafficLights) {
            checkEntity("TrafficLight", tl.getId(), runId, simTime, scenarioId,
                    tl.getSimulationRunId(), tl.getSimulationTime(), tl.getScenarioId(), currentRun, tl.getRunGeneration(), tl.getCycleSequence(), tl.getObservationId(), issues);
        }
        for (VehicleSensorResponse vs : vehicleSensors) {
            checkEntity("VehicleSensor", vs.getId(), runId, simTime, scenarioId,
                    vs.getSimulationRunId(), vs.getSimulationTime(), vs.getScenarioId(), currentRun, vs.getRunGeneration(), vs.getCycleSequence(), vs.getObservationId(), issues);
        }
        for (CameraResponse cam : cameras) {
            checkEntity("Camera", cam.getId(), runId, simTime, scenarioId,
                    cam.getSimulationRunId(), cam.getSimulationTime(), cam.getScenarioId(), currentRun, cam.getRunGeneration(), cam.getCycleSequence(), cam.getObservationId(), issues);
        }

        boolean consistent = issues.isEmpty();
        return RealtimeMetadata.builder()
                .simulationRunId(runId)
                .runGeneration(currentRun.runGeneration())
                .observationId(currentRun.observationId())
                .cycleSequence(currentRun.lastAppliedCycle() == null ? null : currentRun.lastAppliedCycle().longValue())
                .simulationTime(simTime)
                .scenarioId(scenarioId)
                .consistent(consistent)
                .consistencyIssues(consistent ? null : issues)
                .projectorStatus(currentRun.projectionStatus())
                .projectionStatus(currentRun.projectionStatus())
                .lifecycleStatus(currentRun.status())
                .runtimeLiveness(currentRun.runtimeLiveness())
                .lastHeartbeatAt(currentRun.lastHeartbeatAt())
                .terminatedAt(currentRun.terminatedAt())
                .terminationReason(currentRun.terminationReason())
                .capturedAt(currentRun.capturedAt())
                .appliedAt(currentRun.appliedAt())
                .freshnessSeconds(currentRun.freshnessSeconds())
                .build();
    }

    private void checkEntity(String type,
                             String id,
                             String expectedRunId,
                             Double expectedSimTime,
                             String expectedScenario,
                             String actualRunId,
                             Double actualSimTime,
                             String actualScenario,
                             ProjectorCurrentRunResponse expected, Long generation, Long cycle,
                             String observation, List<String> issues) {
        String label = type + " " + (id != null ? id : "?");
        if (expected.runGeneration() == null || expected.observationId() == null
                || expected.lastAppliedCycle() == null || cycle == null
                || expectedRunId == null || expectedSimTime == null || expectedScenario == null
                || !java.util.Objects.equals(expected.runGeneration(), generation)
                || !java.util.Objects.equals(expected.observationId(), observation)
                || !java.util.Objects.equals(expected.lastAppliedCycle() == null ? null : expected.lastAppliedCycle().longValue(), cycle)) {
            issues.add(label + " missing or mismatched applied observation identity");
        }
        if (actualRunId == null || actualSimTime == null || actualScenario == null) {
            issues.add(label + " missing simulation metadata");
            return;
        }
        if (expectedRunId != null && !expectedRunId.equals(actualRunId)) {
            issues.add(label + " simulationRunId " + actualRunId + " != current-run " + expectedRunId);
        }
        if (expectedScenario != null && !expectedScenario.equals(actualScenario)) {
            issues.add(label + " scenarioId " + actualScenario + " != current-run " + expectedScenario);
        }
        if (expectedSimTime != null && !timesEqual(expectedSimTime, actualSimTime)) {
            issues.add(label + " simulationTime " + actualSimTime + " != current-run " + expectedSimTime);
        }
    }

    private boolean timesEqual(double a, double b) {
        return Math.abs(a - b) <= tolerance;
    }
}
