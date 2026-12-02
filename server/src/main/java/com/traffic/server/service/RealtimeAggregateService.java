package com.traffic.server.service;

import com.traffic.server.config.AppProperties;
import com.traffic.server.exception.RealtimeIdleException;
import com.traffic.server.exception.RealtimeUnavailableException;
import com.traffic.server.exception.RealtimeRunConflictException;
import com.traffic.server.payload.*;
import org.springframework.stereotype.Service;

import java.util.ArrayList;
import java.util.List;
import java.util.Objects;
import java.util.concurrent.atomic.AtomicLong;

@Service
public class RealtimeAggregateService {

    private final OrionService orionService;
    private final ProjectorClient projectorClient;
    private final RealtimeConsistencyChecker consistencyChecker;
    private final long retryDelayMs;
    private final double freshnessThresholdSec;
    private final AtomicLong mismatchCounter = new AtomicLong();

    public RealtimeAggregateService(OrionService orionService,
                                    ProjectorClient projectorClient,
                                    RealtimeConsistencyChecker consistencyChecker,
                                    AppProperties appProperties) {
        this.orionService = orionService;
        this.projectorClient = projectorClient;
        this.consistencyChecker = consistencyChecker;
        this.retryDelayMs = appProperties.realtime().consistencyRetryMs();
        this.freshnessThresholdSec = appProperties.realtime().freshnessThresholdSec();
    }

    public RealtimeIntersectionResponse getIntersectionAggregate(String intersectionId) {
        return getIntersectionAggregate(intersectionId, null);
    }

    public RealtimeIntersectionResponse getIntersectionAggregate(String intersectionId,
                                                                 String requestedRunId) {
        return getIntersectionAggregate(intersectionId, requestedRunId, false);
    }

    /** Monitoring may inspect an older coherent observation; control reads stay strict. */
    public RealtimeIntersectionResponse getIntersectionAggregate(String intersectionId,
                                                                 String requestedRunId,
                                                                 boolean allowStale) {
        for (int attempt = 0; attempt < 3; attempt++) {
            ProjectorClient.CurrentRunResult currentRun = projectorClient.fetchCurrentRun(intersectionId);
            if (currentRun instanceof ProjectorClient.CurrentRunResult.Unavailable) {
                throw new RealtimeUnavailableException("projector current-run unavailable");
            }
            if (currentRun instanceof ProjectorClient.CurrentRunResult.Idle) {
                throw new RealtimeIdleException();
            }
            ProjectorCurrentRunResponse run = ((ProjectorClient.CurrentRunResult.Ok) currentRun).body();
            if (requestedRunId != null && !requestedRunId.equals(run.simulationRunId())) {
                throw new RealtimeRunConflictException(
                        "requested run " + requestedRunId + " != active " + run.simulationRunId());
            }
            if (!"APPLIED".equals(run.projectionStatus())) {
                if (attempt < 2) { sleepQuietly(retryDelayMs); continue; }
                throw new RealtimeUnavailableException("projection " + run.projectionStatus());
            }
            if (!allowStale && "RUNNING".equals(run.status()) && run.freshnessSeconds() != null
                    && run.freshnessSeconds() > freshnessThresholdSec) {
                throw new RealtimeUnavailableException("STALE_OBSERVATION");
            }
            RealtimeIntersectionResponse first = loadAggregate(intersectionId, run);
            ProjectorClient.CurrentRunResult afterResult = projectorClient.fetchCurrentRun(intersectionId);
            if (afterResult instanceof ProjectorClient.CurrentRunResult.Ok after
                    && "APPLIED".equals(after.body().projectionStatus())
                    && Objects.equals(run.simulationRunId(), after.body().simulationRunId())
                    && Objects.equals(run.runGeneration(), after.body().runGeneration())
                    && Objects.equals(run.observationId(), after.body().observationId())
                    && Boolean.TRUE.equals(first.getMetadata().getConsistent())) {
                return first;
            }
            mismatchCounter.incrementAndGet();
            sleepQuietly(retryDelayMs);
        }
        throw new RealtimeUnavailableException("CONCURRENT_PROJECTION: no consistent observation after bounded retries");
    }

    public ProjectorCurrentRunResponse getCurrentRun() {
        var result = projectorClient.fetchCurrentRun();
        if (result instanceof ProjectorClient.CurrentRunResult.Idle) return null;
        if (result instanceof ProjectorClient.CurrentRunResult.Ok ok) return ok.body();
        throw new RealtimeUnavailableException("PROJECTOR_UNAVAILABLE");
    }

    public long getMismatchCount() {
        return mismatchCounter.get();
    }

    public List<IntersectionResponse> getCurrentIntersections() {
        ProjectorClient.CurrentRunResult currentRun = projectorClient.fetchCurrentRun();
        if (currentRun instanceof ProjectorClient.CurrentRunResult.Unavailable) {
            throw new RealtimeUnavailableException("projector current-run unavailable");
        }
        if (currentRun instanceof ProjectorClient.CurrentRunResult.Idle) {
            throw new RealtimeIdleException();
        }
        ProjectorCurrentRunResponse run = ((ProjectorClient.CurrentRunResult.Ok) currentRun).body();
        List<IntersectionResponse> entities = filterCurrentRun(orionService.getIntersections(), run.simulationRunId());
        ProjectorCurrentRunResponse after = getCurrentRun();
        if (after == null || !Objects.equals(run.simulationRunId(), after.simulationRunId())
                || !Objects.equals(run.runGeneration(), after.runGeneration())) {
            throw new RealtimeRunConflictException("active run changed during inventory read");
        }
        if (run.intersections() == null || run.runGeneration() == null)
            throw new RealtimeUnavailableException("missing per-intersection progress or generation");
        List<IntersectionResponse> result = new ArrayList<>();
        for (var entry : run.intersections().entrySet()) {
            String id = "urn:ngsi-ld:Intersection:" + entry.getKey();
            var p = entry.getValue();
            var latest = after.intersections() == null ? null : after.intersections().get(entry.getKey());
            String state = String.valueOf(p.get("projectionStatus"));
            IntersectionResponse entity = entities.stream().filter(e -> id.equals(e.getId()))
                    .findFirst().orElse(null);
            boolean valid = "APPLIED".equals(state) && latest != null
                    && "APPLIED".equals(latest.get("projectionStatus"))
                    && Objects.equals(p.get("observationId"), latest.get("observationId"))
                    && entity != null && run.runGeneration().equals(entity.getRunGeneration())
                    && Objects.equals(p.get("observationId"), entity.getObservationId());
            if (!valid) {
                entity = IntersectionResponse.builder().id(id).type("Intersection")
                        .simulationRunId(run.simulationRunId()).runGeneration(run.runGeneration()).build();
                if ("APPLIED".equals(state)) state = "CONCURRENT_PROJECTION";
            }
            Double age = p.get("freshnessSeconds") instanceof Number n ? n.doubleValue() : null;
            if (valid && "RUNNING".equals(run.status()) && age != null && age > freshnessThresholdSec) {
                entity = IntersectionResponse.builder().id(id).type("Intersection")
                        .simulationRunId(run.simulationRunId()).runGeneration(run.runGeneration()).build();
                state = "STALE_OBSERVATION";
            }
            entity.setProjectionStatus(state);
            entity.setFreshnessSeconds(age);
            result.add(entity);
        }
        return result;
    }

    static List<IntersectionResponse> filterCurrentRun(List<IntersectionResponse> intersections,
                                                        String activeRunId) {
        if (intersections == null || activeRunId == null || activeRunId.isBlank()) {
            return List.of();
        }
        return intersections.stream()
                .filter(Objects::nonNull)
                .filter(item -> activeRunId.equals(item.getSimulationRunId()))
                .toList();
    }

    private RealtimeIntersectionResponse loadAggregate(String intersectionId,
                                                       ProjectorCurrentRunResponse currentRun) {
        IntersectionResponse intersection = orionService.getIntersection(intersectionId);

        List<TrafficLightResponse> trafficLights = new ArrayList<>();
        if (intersection.getRefTrafficLights() != null) {
            for (String urn : intersection.getRefTrafficLights()) {
                trafficLights.add(orionService.getTrafficLight(entityIdFromUrn(urn)));
            }
        }

        List<VehicleSensorResponse> vehicleSensors = new ArrayList<>();
        if (intersection.getRefVehicleSensors() != null) {
            for (String urn : intersection.getRefVehicleSensors()) {
                vehicleSensors.add(orionService.getVehicleSensor(entityIdFromUrn(urn)));
            }
        }

        List<CameraResponse> cameras = new ArrayList<>();
        if (intersection.getRefCameras() != null) {
            for (String urn : intersection.getRefCameras()) {
                cameras.add(orionService.getCamera(entityIdFromUrn(urn)));
            }
        }

        RealtimeMetadata metadata = consistencyChecker.buildMetadata(
                currentRun, intersection, trafficLights, vehicleSensors, cameras);

        return RealtimeIntersectionResponse.builder()
                .intersection(intersection)
                .trafficLights(trafficLights)
                .vehicleSensors(vehicleSensors)
                .cameras(cameras)
                .metadata(metadata)
                .build();
    }

    static String entityIdFromUrn(String urn) {
        if (urn == null) {
            return null;
        }
        if (urn.startsWith("urn:ngsi-ld:")) {
            String rest = urn.substring("urn:ngsi-ld:".length());
            int typeEnd = rest.indexOf(':');
            if (typeEnd >= 0) {
                return rest.substring(typeEnd + 1);
            }
        }
        return urn;
    }

    private static void sleepQuietly(long ms) {
        try {
            Thread.sleep(ms);
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
        }
    }
}
