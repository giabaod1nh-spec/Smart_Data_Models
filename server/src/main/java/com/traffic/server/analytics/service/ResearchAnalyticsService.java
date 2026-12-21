package com.traffic.server.analytics.service;

import com.traffic.server.analytics.dto.research.ResearchAnalytics.*;
import com.traffic.server.analytics.exception.AnalyticsUnavailableException;
import com.traffic.server.analytics.exception.InvalidAnalyticsQueryException;
import com.traffic.server.analytics.repository.ClickHouseResearchRepository;
import com.traffic.server.analytics.repository.ClickHouseResearchRepository.ComparisonEvidence;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Service;

import java.util.*;
import java.util.function.Function;

import static com.traffic.server.analytics.repository.ClickHouseResearchRepository.objectValue;

@Service
@ConditionalOnProperty(name="app.analytics.enabled",havingValue="true")
public class ResearchAnalyticsService {
    public static final String ROUTE_PROVENANCE_POLICY = "deterministic-runtime-preparation-v1";
    private final ClickHouseResearchRepository repo;
    public static final Set<String> PURPOSES=Set.of("OFFICIAL","DIAGNOSTIC","OPERATIONAL_60","OPERATIONAL_300");
    private static final Set<String> DATASETS=Set.of("evaluation","network","intersections","directions","lanes","movements");
    public record RunList(List<Run> items,int page,boolean hasMore) {}
    public ResearchAnalyticsService(ClickHouseResearchRepository repo) {this.repo=repo;}

    public RunList runs(int page) {
        validatePage(page);
        var items=repo.runs(page);
        return new RunList(items.stream().limit(200).toList(),page,items.size()>200);
    }
    public Run run(String run) { validateId(run);return consistent(run,repo::catalog); }
    public Page metrics(String run,String dataset,String purpose,Integer resolution,String intersection,String direction,
                        Double start,Double end,int page) {
        validateId(run);validatePage(page);
        if (!DATASETS.contains(dataset)) invalid("Unknown dataset");
        if (!PURPOSES.contains(purpose)) invalid("Unsupported Gold purpose");
        if (resolution!=null && ((!Set.of(60,300).contains(resolution)) || !purpose.equals("OPERATIONAL_"+resolution)))
            invalid("resolution must match OPERATIONAL_60 or OPERATIONAL_300 purpose");
        if (intersection!=null && !intersection.matches("[A-Za-z0-9._-]{1,64}")) invalid("Invalid intersection identity");
        if (direction!=null && (!Set.of("North","South","East","West").contains(direction)||intersection==null)) invalid("Direction requires its intersection");
        if (direction!=null && !Set.of("directions","lanes","movements").contains(dataset)) invalid("This dataset has no direction scope");
        if (start!=null && (!Double.isFinite(start)||start<0)) invalid("startTime must be finite and nonnegative");
        if (end!=null && (!Double.isFinite(end)||end<=0)) invalid("endTime must be finite and positive");
        if (start!=null && end!=null && (end<=start||end-start>86400)) invalid("Invalid analysis range");
        if ((dataset.equals("evaluation")||dataset.equals("network"))&&(intersection!=null||direction!=null)) invalid("Network/cohort datasets have no intersection filter");
        return consistent(run,p->{
            if (!p.status().equals("PUBLISHED")) return new Page(p,List.of(),page,false);
            var rows=repo.rows(p,dataset,purpose,intersection,direction,start,end,page);
            return new Page(p,rows.stream().limit(200).toList(),page,rows.size()>200);
        });
    }

    private <T> T consistent(String run,Function<Publication,T> action) {
        for(int attempt=0;attempt<2;attempt++) {
            Publication before=repo.status(run);
            T result;
            try {result=action.apply(before);}
            catch(AnalyticsUnavailableException e) {if(!before.equals(repo.status(run)))continue;throw e;}
            if (before.equals(repo.status(run))) return result;
        }
        throw new AnalyticsUnavailableException("Gold publication changed during the response; refresh and retry");
    }

    private record Pair(Publication fixed, Publication adaptive) {}
    // Only reuse successful comparisons after checking both live Gold signatures and revisions.
    private final Map<Pair,Comparison> comparisons = Collections.synchronizedMap(new LinkedHashMap<>(16,0.75f,true) {
        @Override protected boolean removeEldestEntry(Map.Entry<Pair,Comparison> entry) { return size()>32; }
    });

    public Comparison compare(String fixedId,String adaptiveId) {
        validateId(fixedId);
        validateId(adaptiveId);
        var before = repo.comparisonStatuses(fixedId,adaptiveId);
        for (int attempt=0; attempt<2; attempt++) {
            var key = new Pair(before.get(fixedId),before.get(adaptiveId));
            var cached = comparisons.get(key);
            if (cached!=null) return cached;
            Comparison result;
            try {
                var evidence = repo.comparisonEvidence(before);
                result = compareEvidence(evidence.get(fixedId),evidence.get(adaptiveId));
            } catch (AnalyticsUnavailableException e) {
                var after = repo.comparisonStatuses(fixedId,adaptiveId);
                if (before.equals(after)) throw e;
                before = after;
                continue;
            }
            var after = repo.comparisonStatuses(fixedId,adaptiveId);
            if (before.equals(after)) {
                if (result.compatible()) comparisons.put(key,result);
                return result;
            }
            before = after;
        }
        throw new AnalyticsUnavailableException("A compared publication changed; refresh both runs");
    }

    private Comparison compareEvidence(ComparisonEvidence fixed,ComparisonEvidence adaptive) {
        List<String> reasons=new ArrayList<>(compatibility(fixed.run(),adaptive.run()));
        if (fixed.run().publication().runId().equals(adaptive.run().publication().runId())) reasons.add("Select two different runs");
        for(var evidence:List.of(fixed,adaptive)) {
            if (evidence.evaluation().size()!=1||evidence.network().size()!=1) reasons.add("A complete OFFICIAL run evaluation and matching network window are required for "+evidence.run().publication().runId());
            else {
                Row r=evidence.evaluation().getFirst(),n=evidence.network().getFirst();
                if(r.startTime()!=n.startTime()||r.endTime()!=n.endTime()) reasons.add("Run and queue evaluation intervals do not match");
            }
        }
        if(!reasons.isEmpty())return new Comparison(false,List.copyOf(reasons),fixed.run(),adaptive.run(),List.of(),List.of(),Map.of(),Map.of());
        List<Delta> deltas=new ArrayList<>();
        for(String name:List.of("average_waiting_time_sec","average_queue_spatial_length_m","average_travel_time_sec","throughput_veh_per_hour","completion_ratio_pct")) {
            Metric f=(name.contains("queue")?fixed.network():fixed.evaluation()).getFirst().metrics().get(name);
            Metric a=(name.contains("queue")?adaptive.network():adaptive.evaluation()).getFirst().metrics().get(name);
            deltas.add(delta(name,f,a));
        }
        if(deltas.stream().anyMatch(d->d.fixed()==null||d.adaptive()==null||!validMetric(d.fixed())||!validMetric(d.adaptive())))
            return new Comparison(false,List.of("Required OFFICIAL metrics are unavailable; no diagnostic substitution is allowed"),fixed.run(),adaptive.run(),List.of(),List.of(),Map.of(),Map.of());
        List<String> warnings=new ArrayList<>();
        Delta completion=deltas.getLast();
        if(value(completion.adaptive())<value(completion.fixed()) && deltas.stream().filter(d->d.metric().contains("waiting")||d.metric().contains("travel")).anyMatch(d->value(d.adaptive())<value(d.fixed())))
            warnings.add("Lower completed-trip waiting/travel time accompanies a lower completion ratio. Inspect unfinished trips; this does not establish superiority.");
        if(deltas.stream().anyMatch(d->d.fixed().status().equals("PARTIAL")||d.adaptive().status().equals("PARTIAL")))warnings.add("PARTIAL measurement quality is retained in this comparison.");
        return new Comparison(true,List.of(),fixed.run(),adaptive.run(),deltas,warnings,
                objectValue(fixed.evaluation().getFirst().details().get("counts")),objectValue(adaptive.evaluation().getFirst().details().get("counts")));
    }

    public static List<String> compatibility(Run fixed,Run adaptive) {
        List<String> reasons=new ArrayList<>();
        if(Boolean.TRUE.equals(fixed.metadata().get("provisional"))||Boolean.TRUE.equals(adaptive.metadata().get("provisional")))
            reasons.add("Provisional or interrupted source prefixes cannot be used as final official comparisons");
        if(!fixed.publication().status().equals("PUBLISHED")||!adaptive.publication().status().equals("PUBLISHED")) reasons.add("Both runs must have a current PUBLISHED analytical result");
        Object fixedMode=path(fixed.metadata(),"manifest","control_mode"),adaptiveMode=path(adaptive.metadata(),"manifest","control_mode");
        if(!Set.of("FIXED","FIXED_TIME").contains(String.valueOf(fixedMode))||!"ADAPTIVE".equals(adaptiveMode))reasons.add("Select a Fixed-Time baseline and an Adaptive run");
        if(!"AVAILABLE".equals(path(fixed.metadata(),"official_evaluation_status"))||!"AVAILABLE".equals(path(adaptive.metadata(),"official_evaluation_status")))
            reasons.add("Both runs require complete official evaluation intervals");
        String[][] fields={
            {"topology_digest"},{"metric_definition_version"},
            {"manifest","actual_network_hash"},{"manifest","route_hash"},
            {"manifest","measurement","traffic_condition"},{"manifest","measurement","demand_profile_identity"},
            {"manifest","measurement","vehicle_composition_identity"},{"manifest","sumo_seed"},
            {"manifest","demand_seed"},{"manifest","python_random_seed"},
            {"manifest","measurement","measurement_profile"},{"manifest","measurement","observation_interval_sec"},
            {"manifest","measurement","simulation_step_length"},{"manifest","measurement","warmup_duration"},
            {"manifest","measurement","evaluation_start"},{"manifest","measurement","evaluation_end"},
            {"manifest","measurement","planned_cutoff"},{"actual_cutoff"}
        };
        for(String[] key:fields) {
            Object a=path(fixed.metadata(),key),b=path(adaptive.metadata(),key);
            String label=String.join(".",key);
            if(unknown(a)||unknown(b))reasons.add("Unknown comparison requirement: "+label);
            else if(!a.equals(b))reasons.add("Incompatible comparison requirement: "+label);
        }
        Object routeSeedA=path(fixed.metadata(),"manifest","route_generation_seed");
        Object routeSeedB=path(adaptive.metadata(),"manifest","route_generation_seed");
        if(!unknown(routeSeedA)||!unknown(routeSeedB)) {
            if(unknown(routeSeedA)||unknown(routeSeedB))reasons.add("Unknown comparison requirement: manifest.route_generation_seed");
            else if(!routeSeedA.equals(routeSeedB))reasons.add("Incompatible comparison requirement: manifest.route_generation_seed");
        } else if(!deterministicRoutes(fixed)||!deterministicRoutes(adaptive)) {
            reasons.add("Unknown comparison requirement: manifest.route_generation_seed; explicit deterministic route provenance is required when no separate seed applies. Run a new matched pair.");
        } else if(!path(fixed.metadata(),"manifest","route_generation").equals(path(adaptive.metadata(),"manifest","route_generation"))) {
            reasons.add("Incompatible comparison requirement: manifest.route_generation");
        }
        return reasons;
    }
    private static boolean deterministicRoutes(Run run) {
        Map<String,Object> p=objectValue(path(run.metadata(),"manifest","route_generation"));
        return ROUTE_PROVENANCE_POLICY.equals(p.get("method"))
            && "NOT_APPLICABLE".equals(p.get("seed_applicability"))
            && p.get("generator_sha256") instanceof String generator && generator.matches("[a-f0-9]{64}")
            && p.get("demand_actuator_sha256") instanceof String actuator && actuator.matches("[a-f0-9]{64}")
            && p.get("runtime_route_hashes") instanceof List<?> hashes && !hashes.isEmpty()
            && hashes.stream().allMatch(h->h instanceof String s&&s.matches("[a-f0-9]{64}"))
            && p.get("demand_seed") instanceof Number
            && p.get("demand_seed").equals(path(run.metadata(),"manifest","demand_seed"))
            && p.get("stochastic_demand") instanceof Boolean;
    }
    private static boolean unknown(Object v) {return v==null||(v instanceof String s&&s.isBlank())||(v instanceof Map<?,?> m&&(m.isEmpty()||m.values().stream().anyMatch(ResearchAnalyticsService::unknown)));}
    public static Object path(Map<String,Object> root,String... keys) {Object value=root;for(String k:keys)value=objectValue(value).get(k);return value;}
    public static Delta delta(String name,Metric fixed,Metric adaptive) {
        Double improvement=null;String reason="";
        if(!validMetric(fixed)||!validMetric(adaptive))reason="Published values are missing or invalid";
        else if(value(fixed)==0)reason="Relative change is unavailable for a zero baseline";
        else improvement=(name.equals("throughput_veh_per_hour")||name.equals("completion_ratio_pct")?
                    value(adaptive)-value(fixed):value(fixed)-value(adaptive))/value(fixed)*100;
        return new Delta(name,fixed==null?ClickHouseResearchRepository.unit(name):fixed.unit(),fixed,adaptive,improvement,reason);
    }
    private static boolean validMetric(Metric m) {return m!=null&&Set.of("AVAILABLE","PARTIAL").contains(m.status())&&m.value() instanceof Number n&&Double.isFinite(n.doubleValue())&&n.doubleValue()>=0;}
    private static double value(Metric m) {return ((Number)m.value()).doubleValue();}
    private static void validateId(String id) {if(id==null||!id.matches("[A-Za-z0-9][A-Za-z0-9._-]{0,127}"))invalid("Invalid simulation run identity");}
    private static void validatePage(int page) {if(page<0||page>10000)invalid("Invalid result page");}
    private static void invalid(String reason) {throw new InvalidAnalyticsQueryException("INVALID_QUERY",reason);}
}
