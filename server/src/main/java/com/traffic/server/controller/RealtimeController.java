package com.traffic.server.controller;

import com.traffic.server.payload.ApiResponse;
import com.traffic.server.payload.IntersectionResponse;
import com.traffic.server.payload.RealtimeIntersectionResponse;
import com.traffic.server.payload.SystemHealthDetailsResponse;
import com.traffic.server.payload.SystemHealthResponse;
import com.traffic.server.service.RealtimeAggregateService;
import com.traffic.server.service.SystemHealthService;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

import java.util.List;

@RestController
@RequestMapping("/api")
public class RealtimeController {

    private final RealtimeAggregateService aggregateService;
    private final SystemHealthService systemHealthService;

    public RealtimeController(RealtimeAggregateService aggregateService,
                              SystemHealthService systemHealthService) {
        this.aggregateService = aggregateService;
        this.systemHealthService = systemHealthService;
    }

    @GetMapping("/realtime/intersections/{intersectionId}")
    public ApiResponse<RealtimeIntersectionResponse> getIntersectionAggregate(
            @PathVariable String intersectionId,
            @RequestParam(name = "simulationRunId", required = false) String simulationRunId,
            @RequestParam(name = "allowStale", defaultValue = "false") boolean allowStale) {
        return ApiResponse.success(
                aggregateService.getIntersectionAggregate(intersectionId, simulationRunId, allowStale));
    }

    /**
     * Current-run-safe list for Dashboard discovery.  The legacy
     * /api/intersections endpoint intentionally remains an unfiltered Orion
     * inventory endpoint and may contain shadow/probe entities.
     */
    @GetMapping("/realtime/intersections")
    public ApiResponse<List<IntersectionResponse>> getCurrentIntersections() {
        return ApiResponse.success(aggregateService.getCurrentIntersections());
    }

    @GetMapping("/system/health")
    public SystemHealthResponse systemHealth() {
        return systemHealthService.publicHealth();
    }

    @GetMapping("/realtime/current-run")
    public ApiResponse<com.traffic.server.payload.ProjectorCurrentRunResponse> currentRun() {
        return ApiResponse.success(aggregateService.getCurrentRun());
    }

    /* System monitoring remains independent of traffic availability. */
    @GetMapping("/system/health/details")
    public ApiResponse<SystemHealthDetailsResponse> systemHealthDetails() {
        return ApiResponse.success(systemHealthService.adminDetails());
    }
}
