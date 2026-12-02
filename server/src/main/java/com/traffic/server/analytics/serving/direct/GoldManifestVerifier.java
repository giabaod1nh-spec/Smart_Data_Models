package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ObjectNode;
import java.util.*;

/** Verifies authority identity and the exact physical manifest without concealing duplicate rows. */
public final class GoldManifestVerifier {
    private static final Set<String> GRAINS=Set.of("direction","intersection","network");
    private static GoldServingFailure divergent() { return new GoldServingFailure(502,"GOLD_MANIFEST_DIVERGENT"); }
    public String obligation(String namespace, GoldPublication p) {
        var f=p.fields();
        var parts=new ArrayList<>(GoldCanonical.list(namespace, f.get("binding_id"),f.get("window_id"),
            f.get("generation"),f.get("work_id"),f.get("input_hash"),f.get("definition_set"),
            f.get("source_semantics"),f.get("coverage_policy"),f.get("population_digest"),f.get("metadata_digest")));
        long version=p.number("identity_version");
        if(version==1) { parts.addFirst("stage-a-obligation-v1"); parts.add(1); }
        else if(version==2 && "clickhouse_gold_v1".equals(p.text("computation_version"))
                && Set.of("sql_decimal_v1","python_decimal_v1","disabled_v1").contains(p.text("pressure_compute_mode"))
                && p.text("sealed_input_hash")!=null && p.text("sealed_input_hash").matches("[0-9a-f]{64}")) {
            parts.addFirst("stage-a-obligation-v2"); parts.add(p.text("computation_version"));
            parts.add(p.text("sealed_input_hash")); parts.add(1);
        } else throw divergent();
        return GoldCanonical.hash(parts);
    }
    public List<GoldPhysicalRow> expected(String namespace, GoldPublication p) {
        try{return expectedChecked(namespace,p);}
        catch(GoldServingFailure e){throw e;}
        catch(RuntimeException e){throw divergent();}
    }
    private List<GoldPhysicalRow> expectedChecked(String namespace, GoldPublication p) {
        var scope=GoldCanonical.hash(GoldCanonical.list("stage-a-scope-v1",namespace,p.text("binding_id"),
            p.text("window_id"),p.text("definition_set"),p.text("source_semantics"),p.text("coverage_policy")));
        var obligation=obligation(namespace,p);
        var result=GoldCanonical.hash(GoldCanonical.list("stage-a-result-v1",obligation,p.number("revision"),1));
        if(p.number("codec")!=1 || p.number("obligation_codec")!=1 || !scope.equals(p.text("scope_id"))
                || !obligation.equals(p.text("obligation_id")) || !result.equals(p.text("result_id"))) throw divergent();
        var doc=GoldCanonical.verify(p.payload(),p.text("payload_hash"),GoldReadLimits.RESULT_BYTES);
        GoldCanonical.verify(p.manifest(),p.text("manifest_hash"),GoldReadLimits.MANIFEST_BYTES);
        if(!doc.path("codec_version").isIntegralNumber() || doc.path("codec_version").asInt()!=1
                || doc.path("start_us").asLong()!=p.number("start")*1_000_000L
                || doc.path("duration_s").asLong()!=p.number("duration")
                || !doc.path("definition_set").asText().equals(p.text("definition_set"))) throw divergent();
        var rows=new ArrayList<GoldPhysicalRow>();
        var keys=new HashSet<String>(); var nodes=new HashSet<String>(); var referenced=new HashSet<String>();
        int networks=0,directions=0;
        for(var row:doc.path("rows")) {
            String grain=row.path("grain").asText();
            JsonNode node=row.path("intersection"), direction=row.path("direction");
            if(!GRAINS.contains(grain)) throw divergent();
            switch(grain) {
                case "direction" -> { if(!node.isString()||node.asText().isEmpty()||!direction.isString()||direction.asText().isEmpty()) throw divergent(); directions++; referenced.add(node.asText()); }
                case "intersection" -> { if(!node.isString()||node.asText().isEmpty()||!direction.isNull()) throw divergent(); nodes.add(node.asText()); }
                case "network" -> { if(!node.isNull()||!direction.isNull()) throw divergent(); networks++; }
            }
            String key=GoldCanonical.hash(GoldCanonical.list("stage-a-row-v1",grain,node,direction));
            if(!keys.add(key)) throw divergent();
            ObjectNode physical=(ObjectNode)row.deepCopy();
            if("stage_a_verified_v2".equals(p.text("definition_set"))) {
                physical.put("window_start_us",doc.path("start_us").asLong());
                physical.put("window_duration_s",doc.path("duration_s").asInt());
                physical.put("definition_set",p.text("definition_set"));
            }
            byte[] raw=GoldCanonical.bytes(physical);
            rows.add(new GoldPhysicalRow(grain,key,GoldCanonical.digest(raw),raw));
        }
        if(rows.isEmpty()||rows.size()>GoldReadLimits.EXPECTED_ROWS||networks!=1||directions==0||!nodes.equals(referenced)) throw divergent();
        rows.sort(Comparator.comparing(GoldPhysicalRow::grain).thenComparing(GoldPhysicalRow::key));
        var manifest=rows.stream().map(r->GoldCanonical.list(r.grain(),r.key(),r.hash())).toList();
        if(!Arrays.equals(GoldCanonical.bytes(manifest),p.manifest())) throw divergent();
        return List.copyOf(rows);
    }
    public List<GoldPhysicalRow> verify(String namespace,GoldPublication publication,List<GoldPhysicalRow> observed) {
        var expected=expected(namespace,publication);
        if(observed.size()>2*GoldReadLimits.EXPECTED_ROWS) throw divergent();
        long rawBytes=observed.stream().mapToLong(r->r.payload().length).sum();
        if(rawBytes>96*1024) throw new GoldServingFailure(422,"QUERY_BUDGET_EXCEEDED");
        Map<String,GoldPhysicalRow> wanted=new HashMap<>();
        expected.forEach(r->wanted.put(r.grain()+":"+r.key(),r));
        var seen=new HashSet<String>();
        long duplicateBytes=0;
        for(var r:observed) {
            String key=r.grain()+":"+r.key(); var correct=wanted.get(key);
            if(correct==null || !r.hash().equals(correct.hash()) || !Arrays.equals(r.payload(),correct.payload())) throw divergent();
            if(!seen.add(key)) duplicateBytes+=r.payload().length;
        }
        if(duplicateBytes>64*1024 || expected.stream().mapToLong(r->r.payload().length).sum()>32*1024)
            throw new GoldServingFailure(422,"QUERY_BUDGET_EXCEEDED");
        if(!seen.equals(wanted.keySet())) throw new GoldServingFailure(502,"GOLD_MANIFEST_INCOMPLETE");
        return expected;
    }
    public void verifyPopulation(GoldPublication publication,List<GoldPhysicalRow> rows,tools.jackson.databind.JsonNode schedule){
        var expected=new HashSet<String>();var population=new ArrayList<Object>();
        expected.add(GoldCanonical.hash(GoldCanonical.list("network",null,null)));
        for(var participant:schedule.path("participants")){
            String node=participant.path("intersectionId").asText();
            var directions=new ArrayList<String>();
            for(var d:participant.path("directions")){
                directions.add(d.asText());expected.add(GoldCanonical.hash(GoldCanonical.list("direction",node,d.asText())));
            }
            expected.add(GoldCanonical.hash(GoldCanonical.list("intersection",node,null)));
            population.add(GoldCanonical.list(node,directions));
        }
        var actual=new HashSet<String>();
        for(var physical:rows){
            var row=GoldCanonical.parse(physical.payload());
            actual.add(GoldCanonical.hash(GoldCanonical.list(row.path("grain"),row.path("intersection"),row.path("direction"))));
        }
        if(!actual.equals(expected)||rows.size()!=expected.size()||!GoldCanonical.hash(population).equals(publication.text("population_digest")))
            throw divergent();
    }
}
