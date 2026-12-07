package com.traffic.server.analytics.dto.research;

import java.util.List;
import java.util.Map;

/** Published Gold values, not a second implementation of traffic formulas. */
public final class ResearchAnalytics {
    private ResearchAnalytics() {}

    public record Publication(String runId, String resultId, long revision, String status, String reason) {}
    public record Run(Publication publication, Map<String, Object> metadata) {}
    public record Metric(Object value, String unit, String status, String population,
                         Object numerator, Object denominator, List<String> reasons, Map<String, Object> evidence) {}
    public record Row(String grain, String scopeId, String purpose, double startTime, double endTime,
                      String populationScope, String definitionVersion, String resultId, long revision,
                      Map<String, Metric> metrics, Map<String, Object> details) {}
    public record Page(Publication publication, List<Row> items, int page, boolean hasMore) {}
    public record Delta(String metric, String unit, Metric fixed, Metric adaptive,
                        Double improvementPct, String reason) {}
    public record Comparison(boolean compatible, List<String> reasons, Run fixed, Run adaptive,
                             List<Delta> metrics, List<String> warnings,
                             Map<String,Object> fixedCohort, Map<String,Object> adaptiveCohort) {}
}
