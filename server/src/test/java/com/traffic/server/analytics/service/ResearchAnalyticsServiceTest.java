package com.traffic.server.analytics.service;

import com.traffic.server.analytics.dto.research.ResearchAnalytics.*;
import com.traffic.server.analytics.exception.AnalyticsUnavailableException;
import com.traffic.server.analytics.exception.InvalidAnalyticsQueryException;
import com.traffic.server.analytics.repository.ClickHouseResearchRepository;
import org.junit.jupiter.api.Test;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class ResearchAnalyticsServiceTest {
    @Test void unpublishedStatusDoesNotReadOldRows() {
        var repo=mock(ClickHouseResearchRepository.class);var service=new ResearchAnalyticsService(repo);
        var p=new Publication("r","",9,"REVOKED","source changed");when(repo.status("r")).thenReturn(p);
        var page=service.metrics("r","network","DIAGNOSTIC",null,null,null,null,null,0);
        assertTrue(page.items().isEmpty());assertEquals("REVOKED",page.publication().status());
        verify(repo,never()).rows(any(),anyString(),anyString(),any(),any(),any(),any(),anyInt());
    }
    @Test void publicationRaceRetriesOnceAndThenFailsClearly() {
        var repo=mock(ClickHouseResearchRepository.class);var service=new ResearchAnalyticsService(repo);
        var a=new Publication("r","a",1,"PUBLISHED","");var b=new Publication("r","b",2,"PUBLISHED","");
        var c=new Publication("r","c",3,"PUBLISHED","");when(repo.status("r")).thenReturn(a,b,b,c);
        when(repo.rows(any(),anyString(),anyString(),any(),any(),any(),any(),anyInt())).thenReturn(List.of());
        assertThrows(AnalyticsUnavailableException.class,()->service.metrics("r","network","OFFICIAL",null,null,null,null,null,0));
        verify(repo,times(2)).rows(any(),anyString(),anyString(),any(),any(),any(),any(),anyInt());
    }
    @Test void invalidScopeAndResolutionAreRejectedBeforeSql() {
        var repo=mock(ClickHouseResearchRepository.class);var service=new ResearchAnalyticsService(repo);
        assertThrows(InvalidAnalyticsQueryException.class,()->service.metrics("r","network","DIAGNOSTIC",60,null,null,null,null,0));
        assertThrows(InvalidAnalyticsQueryException.class,()->service.metrics("r","movements","DIAGNOSTIC",null,"A' OR 1=1",null,null,null,0));
        assertThrows(InvalidAnalyticsQueryException.class,()->service.metrics("r","network","OFFICIAL",null,null,null,Double.NaN,110.,0));
        verifyNoInteractions(repo);
    }
    static Metric metric(double value) {return new Metric(value,"s/vehicle","PARTIAL","cohort",value,1,List.of("quality"),Map.of());}
    @Test void relativeChangeRejectsZeroAndKeepsAbsolutePartialMetrics() {
        var delta=ResearchAnalyticsService.delta("average_waiting_time_sec",metric(10),metric(8));
        assertEquals(20,delta.improvementPct());assertEquals("PARTIAL",delta.adaptive().status());
        assertNull(ResearchAnalyticsService.delta("throughput_veh_per_hour",metric(0),metric(8)).improvementPct());
        assertEquals(20,ResearchAnalyticsService.delta("throughput_veh_per_hour",metric(10),metric(12)).improvementPct());
    }
    static Run run(String id,String mode) {
        Map<String,Object> measurement=new HashMap<>();
        measurement.put("traffic_condition","NORMAL");measurement.put("demand_profile_identity",Map.of("profile","demand"));
        measurement.put("vehicle_composition_identity",Map.of("profile_id","composition"));
        measurement.put("measurement_profile","tccs-source-v1");measurement.put("observation_interval_sec",1);
        measurement.put("simulation_step_length",.01);measurement.put("warmup_duration",300);
        measurement.put("evaluation_start",300);measurement.put("evaluation_end",3600);measurement.put("planned_cutoff",3600);
        Map<String,Object> manifest=new HashMap<>(Map.of("control_mode",mode,"actual_network_hash","net","route_hash","route",
                "sumo_seed",42,"demand_seed",42,"python_random_seed",42,"route_generation_seed",42,"measurement",measurement));
        return new Run(new Publication(id,id,1,"PUBLISHED",""),new HashMap<>(Map.of("official_evaluation_status","AVAILABLE",
                "topology_digest","topology","metric_definition_version","tccs-research-v1","actual_cutoff",3600,"manifest",manifest)));
    }
    @Test void compatibleMetadataAllowsDifferentControllersButUnknownSeedBlocks() {
        Run fixed=run("f","FIXED"),adaptive=run("a","ADAPTIVE");
        assertTrue(ResearchAnalyticsService.compatibility(fixed,adaptive).isEmpty());
        Map<String,Object> manifest=ClickHouseResearchRepository.objectValue(adaptive.metadata().get("manifest"));
        manifest.remove("route_generation_seed");
        assertTrue(ResearchAnalyticsService.compatibility(fixed,adaptive).stream().anyMatch(r->r.contains("route_generation_seed")));
    }
    @Test void diagnosticCannotBecomeOfficialJustBecauseItIsPublished() {
        Run fixed=run("f","FIXED"),adaptive=run("a","ADAPTIVE");
        fixed.metadata().put("official_evaluation_status","NOT_APPLICABLE");
        assertFalse(ResearchAnalyticsService.compatibility(fixed,adaptive).isEmpty());
    }
    static Map<String,Object> deterministicRoutes(Run run) {
        Map<String,Object> manifest=ClickHouseResearchRepository.objectValue(run.metadata().get("manifest"));
        manifest.remove("route_generation_seed");
        Map<String,Object> provenance=new HashMap<>(Map.of("method","deterministic-runtime-preparation-v1",
            "seed_applicability","NOT_APPLICABLE","generator_sha256","a".repeat(64),
            "demand_actuator_sha256","b".repeat(64),"runtime_route_hashes",List.of("c".repeat(64)),
            "demand_seed",42,"stochastic_demand",false));
        manifest.put("route_generation",provenance);
        return provenance;
    }
    @Test void explicitDeterministicRoutesDoNotNeedAnInventedSeed() {
        Run fixed=run("f","FIXED"),adaptive=run("a","ADAPTIVE");
        deterministicRoutes(fixed);deterministicRoutes(adaptive);
        assertTrue(ResearchAnalyticsService.compatibility(fixed,adaptive).isEmpty());
    }
    @Test void twoUnknownSeedsAloneDoNotProveReproducibility() {
        Run fixed=run("f","FIXED"),adaptive=run("a","ADAPTIVE");
        ClickHouseResearchRepository.objectValue(fixed.metadata().get("manifest")).remove("route_generation_seed");
        ClickHouseResearchRepository.objectValue(adaptive.metadata().get("manifest")).remove("route_generation_seed");
        assertTrue(ResearchAnalyticsService.compatibility(fixed,adaptive).stream().anyMatch(r->r.contains("explicit deterministic route provenance")));
    }
    @Test void differentPreparedRoutesAreRejected() {
        Run fixed=run("f","FIXED"),adaptive=run("a","ADAPTIVE");
        deterministicRoutes(fixed);deterministicRoutes(adaptive).put("runtime_route_hashes",List.of("d".repeat(64)));
        assertTrue(ResearchAnalyticsService.compatibility(fixed,adaptive).stream().anyMatch(r->r.contains("manifest.route_generation")));
    }
    @Test void unrelatedDemandSeedCannotProveRouteProvenance() {
        Run fixed=run("f","FIXED"),adaptive=run("a","ADAPTIVE");
        deterministicRoutes(fixed);deterministicRoutes(adaptive).put("demand_seed",43);
        assertFalse(ResearchAnalyticsService.compatibility(fixed,adaptive).isEmpty());
    }
    @Test void matchingDeterministicRoutesStillRequireFullOfficialIntervals() {
        Run fixed=run("f","FIXED"),adaptive=run("a","ADAPTIVE");
        deterministicRoutes(fixed);deterministicRoutes(adaptive);
        adaptive.metadata().put("official_evaluation_status","NOT_APPLICABLE");
        adaptive.metadata().put("actual_cutoff",30);
        var reasons=ResearchAnalyticsService.compatibility(fixed,adaptive);
        assertTrue(reasons.stream().anyMatch(r->r.contains("complete official")));
        assertTrue(reasons.stream().anyMatch(r->r.contains("actual_cutoff")));
    }
    @Test void provisionalPrefixCannotBeComparedAsFinalOfficialResult() {
        Run fixed=run("f","FIXED"),adaptive=run("a","ADAPTIVE");
        fixed.metadata().put("provisional",true);
        assertTrue(ResearchAnalyticsService.compatibility(fixed,adaptive).stream().anyMatch(r->r.contains("Provisional")));
    }
}
