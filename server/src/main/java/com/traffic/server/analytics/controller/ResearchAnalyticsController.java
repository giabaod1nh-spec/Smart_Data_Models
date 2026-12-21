package com.traffic.server.analytics.controller;

import com.traffic.server.analytics.dto.research.ResearchAnalytics.*;
import com.traffic.server.analytics.service.ResearchAnalyticsService;
import com.traffic.server.payload.ApiResponse;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.web.bind.annotation.*;

@RestController
@RequestMapping("/api/analytics")
@ConditionalOnProperty(name="app.analytics.enabled",havingValue="true")
public class ResearchAnalyticsController {
    private final ResearchAnalyticsService service;
    public ResearchAnalyticsController(ResearchAnalyticsService service) {this.service=service;}
    @GetMapping("/comparison-policy")
    public ApiResponse<java.util.Map<String,String>> comparisonPolicy() {
        return ApiResponse.success(java.util.Map.of("routeGenerationPolicy",ResearchAnalyticsService.ROUTE_PROVENANCE_POLICY));
    }
    @GetMapping("/runs")
    public ApiResponse<ResearchAnalyticsService.RunList> runs(@RequestParam(defaultValue="0") int page) {return ApiResponse.success(service.runs(page));}
    @GetMapping("/runs/{runId}")
    public ApiResponse<Run> run(@PathVariable String runId) {return ApiResponse.success(service.run(runId));}
    @GetMapping("/runs/{runId}/{dataset}")
    public ApiResponse<Page> metrics(@PathVariable String runId,@PathVariable String dataset,
        @RequestParam(defaultValue="OFFICIAL") String purpose,@RequestParam(required=false) Integer resolution,
        @RequestParam(required=false) String intersectionId,@RequestParam(required=false) String directionId,
        @RequestParam(required=false) Double startTime,@RequestParam(required=false) Double endTime,
        @RequestParam(defaultValue="0") int page) {
        return ApiResponse.success(service.metrics(runId,dataset,purpose,resolution,intersectionId,directionId,startTime,endTime,page));
    }
    @GetMapping("/compare")
    public ApiResponse<Comparison> compare(@RequestParam String fixedRunId,@RequestParam String adaptiveRunId) {
        return ApiResponse.success(service.compare(fixedRunId,adaptiveRunId));
    }
}
