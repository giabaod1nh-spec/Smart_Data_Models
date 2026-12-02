package com.traffic.server.analytics.serving.direct;

import tools.jackson.databind.JsonNode;
import java.util.*;

/** Transport projections of verified rows; contains no Gold KPI computation. */
public final class GoldProjectionService {
    public record Window(long start,int duration,String state,String reason,GoldPublication publication,
            List<JsonNode> rows,JsonNode slotStates) {}
    private static final LinkedHashMap<String,String> METRICS=new LinkedHashMap<>();
    private static final Map<String,String> UNITS=Map.of("moving_speed","km/h","stopped_ratio","%",
        "observed_load","vehicles","queue_mean","m","queue_p95","m","queue_max","m","occupancy_mean","%",
        "pressure_score","points","high_pressure_count","intersections");
    static {
        METRICS.put("movingSpeed","moving_speed");METRICS.put("stoppedRatio","stopped_ratio");
        METRICS.put("observedLoad","observed_load");METRICS.put("queueMean","queue_mean");
        METRICS.put("queueP95","queue_p95");METRICS.put("queueMax","queue_max");
        METRICS.put("occupancyMean","occupancy_mean");METRICS.put("pressureScore","pressure_score");
        METRICS.put("highPressureCount","high_pressure_count");
    }
    public static Map<String,Object> object(Object... pairs) {
        var m=new LinkedHashMap<String,Object>();
        for(int i=0;i<pairs.length;i+=2)m.put((String)pairs[i],pairs[i+1]);
        return m;
    }
    private static Object nullable(JsonNode node) { return node==null||node.isMissingNode()||node.isNull()?null:node; }
    private static String text(JsonNode node,String field) { return node==null?"":node.path(field).asText(""); }
    private static boolean active(JsonNode pressure){return "ACTIVE".equals(text(pressure,"state"));}
    private static boolean pressureMetric(String name){return Set.of("pressure_score","high_pressure_count").contains(name);}
    public Map<String,Object> runIdentity(String key,JsonNode identity) {
        return object("runKey",key,"simulationRunId",nullable(identity.path("simulation_run_id")),
            "runGeneration",nullable(identity.path("run_generation")),"topologyDigest",nullable(identity.path("topology_digest")),
            "manifestIdentity",nullable(identity.path("manifest_identity")),"sourceNamespace","live");
    }
    public Map<String,Object> definition(JsonNode pressure){
        return object("definitionSet","stage_a_verified_v2","sourceSemantics","silver_observation_metadata_v1",
            "coveragePolicy","isolated_strict_v1","pressure",pressure);
    }
    public Map<String,Object> timeline(Window w) {
        var allowed=Set.of("PUBLISHED","REPROCESSING","PROCESSING","WAITING","MISSING_WINDOW","CONFLICTED_WINDOW",
            "TERMINAL_PARTIAL","PARTIAL_BOUNDARY","OUTSIDE_RUN","UNSUPPORTED_SCHEDULE");
        Map<String,Object> lineage=null;
        var p=w.publication;
        if(p!=null) {
            lineage=object("startSec",w.start,"endSec",w.start+w.duration,"duration",w.duration,
                "coreGeneration",p.number("generation"),"resultId",p.text("result_id"),"revision",p.number("revision"),
                "scopeEpoch",p.number("epoch"),"manifestHash",p.text("manifest_hash"),"payloadHash",p.text("payload_hash"),
                "workId",p.text("work_id"),"inputHash",p.text("input_hash"),"bindingId",p.text("binding_id"),
                "populationDigest",p.text("population_digest"),"metadataDigest",p.text("metadata_digest"),
                "definitionSet",p.text("definition_set"),"sourceSemantics",p.text("source_semantics"),
                "coveragePolicy",p.text("coverage_policy"));
        }
        return object("startSec",w.start,"endSec",w.start+w.duration,"state",allowed.contains(w.state)?w.state:"PROCESSING",
            "reasonCode",w.state.equals("PUBLISHED")?null:w.reason!=null?w.reason:w.state,
            "goldState",w.reason!=null?w.reason:w.state,"publication",lineage);
    }
    private JsonNode find(Window w,String grain,String node,String direction){
        if(w==null)return null;
        return w.rows.stream().filter(r->grain.equals(text(r,"grain"))
            &&Objects.equals(nullableText(r.path("intersection")),node)
            &&Objects.equals(nullableText(r.path("direction")),direction)).findFirst().orElse(null);
    }
    private static String nullableText(JsonNode node){return node.isNull()||node.isMissingNode()?null:node.asText();}
    public Map<String,Object> metric(JsonNode row,String name,Window w,JsonNode pressure) {
        JsonNode item=row==null?null:row.path(name);
        String status=item==null||item.isMissingNode()||item.isNull()
            ?pressureMetric(name)?"CALIBRATION_REQUIRED":"NOT_APPLICABLE":text(item,"status");
        Object value=item==null?null:nullable(item.path("value"));
        String reason=null;
        if(!w.state.equals("PUBLISHED")) {value=null;status="UNAVAILABLE";reason=w.reason==null?w.state:w.reason;}
        else if(pressureMetric(name)&&!active(pressure)){
            value=null;status="INACTIVE".equals(text(pressure,"state"))?"CALIBRATION_REQUIRED":"UNAVAILABLE";
            reason=text(pressure,"reasonCode");
            item=null;
        }
        if(!Set.of("OK","NOT_APPLICABLE","UNAVAILABLE","CALIBRATION_REQUIRED").contains(status))status="UNAVAILABLE";
        String method=switch(name){case "queue_p95","queue_mean","queue_max"->"queue";
            case "occupancy_mean","pressure_score","high_pressure_count"->"occupancy";default->null;};
        var methods=new ArrayList<Object>();
        if(row!=null&&method!=null)for(var scope:row.path("measurement_methods").path(method))
            methods.add(object("method",nullable(scope.path(0)),"scopeDigest",nullable(scope.path(1))));
        return object("value",value,"unit",UNITS.get(name),"status",status,
            "reasonCode",reason!=null?reason:status.equals("OK")?null:item==null?status:nullable(item.path("status")),
            "expected",item==null?null:nullable(item.path("expected")),"valid",item==null?null:nullable(item.path("valid")),
            "severity",active(pressure)&&item!=null?nullable(item.path("severity")):null,
            "definitionRef","stage_a_verified_v2/"+name,"measurementMethods",methods);
    }
    private Object knownContext(Window w,String node) {
        var rows=w.rows.stream().filter(r->"intersection".equals(text(r,"grain"))
            &&(node==null||node.equals(text(r,"intersection")))).sorted(Comparator.comparing(r->text(r,"intersection"))).toList();
        if(rows.isEmpty())return null;
        var signatures=new ArrayList<Object>();
        for(var row:rows){
            long expected=row.path("time_slots").asLong();
            if(expected==0)return null;
            var signature=new ArrayList<Object>();signature.add(text(row,"intersection"));
            for(String key:List.of("scenario_samples","control_samples")){
                var samples=row.path("traffic_context").path(key);
                if(samples.size()!=1)return null;
                var entry=samples.properties().iterator().next();
                if(!entry.getValue().isIntegralNumber()||entry.getValue().asLong()!=expected)return null;
                signature.add(entry.getKey());
            }
            signatures.add(signature);
        }
        return signatures;
    }
    public Map<String,Object> context(Window w,String node) {
        var rows=w.rows.stream().filter(r->"intersection".equals(text(r,"grain"))
            &&(node==null||node.equals(text(r,"intersection")))).toList();
        JsonNode row=rows.size()==1?rows.getFirst():GoldCanonical.parse("{}");
        var ctx=row.path("traffic_context");
        Object signature=knownContext(w,node);
        boolean mixed=rows.stream().anyMatch(r->r.path("traffic_context").path("scenario_samples").size()>1
            ||r.path("traffic_context").path("control_samples").size()>1);
        long scenario=0,control=0;
        for(var v:ctx.path("scenario_samples"))scenario+=v.asLong();
        for(var v:ctx.path("control_samples"))control+=v.asLong();
        return object("status",signature!=null?"KNOWN":mixed?"MIXED":"UNKNOWN",
            "signature",signature==null?null:GoldCanonical.hash(signature),
            "scenarioSamples",ctx.has("scenario_samples")?ctx.path("scenario_samples"):Map.of(),
            "controlSamples",ctx.has("control_samples")?ctx.path("control_samples"):Map.of(),
            "expected",nullable(row.path("time_slots")),"valid",ctx.isObject()&&!ctx.isEmpty()?Math.min(scenario,control):null,
            "incidentObservedCount",nullable(ctx.path("incident_slots")),"spillbackValidCount",nullable(ctx.path("spillback_slots")),
            "spillbackDetectedCount",nullable(ctx.path("spillback_detected_slots")),"evidenceKind","WINDOW_SAMPLES");
    }
    private Object definitionIdentity(Window w,JsonNode run,String name,String node,String direction) {
        var p=w.publication;
        if(p==null)return null;
        var lineage=GoldCanonical.list(p.text("definition_set"),p.text("source_semantics"),p.text("coverage_policy"),p.text("population_digest"));
        if(lineage.stream().anyMatch(Objects::isNull))return null;
        String required=switch(name){case "queue_p95","queue_mean","queue_max"->"queue";
            case "occupancy_mean","pressure_score","high_pressure_count"->"occupancy";default->null;};
        var methods=new ArrayList<Object>();
        if(required!=null){
            var directionRows=w.rows.stream().filter(r->"direction".equals(text(r,"grain"))
                &&(node==null||node.equals(text(r,"intersection")))&&(direction==null||direction.equals(text(r,"direction"))))
                .sorted(Comparator.comparing((JsonNode r)->text(r,"intersection")).thenComparing(r->text(r,"direction"))).toList();
            if(directionRows.isEmpty())return null;
            for(var r:directionRows){
                var method=r.path("measurement_methods").path(required);
                if(!method.isArray()||method.isEmpty())return null;
                methods.add(GoldCanonical.list(r.path("intersection"),r.path("direction"),method));
            }
        }
        var row=find(w,node==null?"network":direction==null?"intersection":"direction",node,direction);
        Object pressure=pressureMetric(name)&&row!=null?nullable(row.path("pressure_definition_digest")):null;
        if(pressureMetric(name)&&pressure==null)return null;
        return GoldCanonical.hash(GoldCanonical.list(run,w.duration,lineage,pressure,methods));
    }
    private Map<String,Object> delta(Window prior,Window selected,JsonNode run,String name,String grain,String node,JsonNode pressure){
        var current=metric(find(selected,grain,node,null),name,selected,pressure);
        var previous=prior==null?null:metric(find(prior,grain,node,null),name,prior,pressure);
        String status=selected.start==0?"NO_PREVIOUS_WINDOW":"PREVIOUS_UNAVAILABLE";
        Double absolute=null,relative=null;
        if(prior!=null){
            Object a=definitionIdentity(prior,run,name,node,null),b=definitionIdentity(selected,run,name,node,null);
            Object ca=knownContext(prior,node),cb=knownContext(selected,node);
            status=a==null||b==null?"DEFINITION_UNKNOWN":ca==null||cb==null?"CONTEXT_UNKNOWN":
                !a.equals(b)?"INCOMPATIBLE_DEFINITION":!ca.equals(cb)?"CONTEXT_CHANGED":"OK";
            if(!"OK".equals(previous.get("status"))||prior.start+prior.duration!=selected.start)status="PREVIOUS_UNAVAILABLE";
            if(status.equals("OK")){
                double old=number(previous.get("value")),now=number(current.get("value"));
                absolute=now-old;if(old!=0)relative=100*(now-old)/old;
            }
        }
        if(!"OK".equals(current.get("status"))){status="CURRENT_UNAVAILABLE";absolute=null;relative=null;}
        return object("previousStartSec",prior==null?null:prior.start,"previousPublication",prior==null?null:timeline(prior).get("publication"),
            "absolute",absolute,"absoluteUnit",name.equals("stopped_ratio")?"pp":UNITS.get(name),"relativePct",relative,
            "status",status,"relativeStatus",relative!=null?"OK":absolute!=null?"ZERO_BASELINE":"UNAVAILABLE");
    }
    private static double number(Object value){return value instanceof JsonNode n?n.asDouble():((Number)value).doubleValue();}
    private Object reference(JsonNode value){
        return value==null||!value.isArray()||value.isEmpty()?null:object("intersectionId",value.path(0),"directionId",value.path(1));
    }
    public void validatePressure(List<Window> windows,JsonNode pressure){
        if(active(pressure))for(var w:windows)for(var row:w.rows)
            if(!row.path("pressure_definition_digest").equals(pressure.path("digest"))
                ||!row.path("pressure_definition_version").equals(pressure.path("version")))
                throw new com.traffic.server.analytics.serving.GoldServingFailure(502,"GOLD_MANIFEST_DIVERGENT");
    }
    public Map<String,Object> detail(String runKey,JsonNode run,JsonNode summary,JsonNode pressure,
            GoldSelector.Resolved selector,List<Window> windows,String node){
        validatePressure(windows,pressure);
        JsonNode participant=null;
        for(var p:summary.path("participants"))if(node.equals(text(p,"intersectionId")))participant=p;
        if(participant==null)throw new com.traffic.server.analytics.serving.GoldServingFailure(404,"INTERSECTION_NOT_FOUND");
        Window selected=windows.stream().filter(w->w.start==selector.selected()).findFirst().orElseThrow();
        var ranged=windows.stream().filter(w->w.start>=selector.from()&&w.start<selector.to()).toList();
        var parent=find(selected,"intersection",node,null);
        var dirs=new ArrayList<Object>();var trends=new ArrayList<Object>();
        for(var d:participant.path("directions")){
            String direction=d.asText();var row=find(selected,"direction",node,direction);
            var metrics=new LinkedHashMap<String,Object>();
            METRICS.forEach((key,name)->{if(!name.equals("high_pressure_count"))metrics.put(key,metric(row,name,selected,pressure));});
            Object worstPressure=parent==null?null:nullable(parent.path("worst_pressure_direction"));
            Object worstQueue=parent==null?null:nullable(parent.path("worst_queue_direction"));
            dirs.add(object("directionId",direction,"metrics",metrics,
                "isWorstPressure",worstPressure==null||!active(pressure)?null:GoldCanonical.hash(worstPressure).equals(GoldCanonical.hash(GoldCanonical.list(node,direction))),
                "isWorstQueue",worstQueue==null?null:GoldCanonical.hash(worstQueue).equals(GoldCanonical.hash(GoldCanonical.list(node,direction)))));
            METRICS.forEach((key,name)->{
                if(!name.equals("high_pressure_count"))trends.add(trend("direction",node,direction,key,name,ranged,pressure));
            });
        }
        return object("run",runIdentity(runKey,run),"duration",selector.duration(),"selected",timeline(selected),
            "definition",definition(pressure),"intersectionId",node,"directions",participant.path("directions"),
            "selectedDirections",dirs,"timeline",ranged.stream().map(this::timeline).toList(),"trends",trends,"context",context(selected,node));
    }
private record Cell(Window window,Map<String,Object> metric,Object definition,Object context) {}
    private Map<String,Object> persistence(List<Cell> cells,int duration) {
        var definitions=new HashSet<Object>();var contexts=new HashSet<Object>();
        int valid=0,high=0,longest=0,streak=0;Long first=null,peakStart=null;Double peak=null;
        Cell prior=null;boolean known=true,adjacent=true;
        for(var cell:cells){
            boolean ok="OK".equals(cell.metric.get("status")),qualified=cell.definition!=null&&cell.context!=null;
            if(!qualified||prior!=null&&(!Objects.equals(prior.context,cell.context)||!Objects.equals(prior.definition,cell.definition)))streak=0;
            if(!ok)streak=0;
            else {
                valid++;if(cell.definition!=null)definitions.add(cell.definition);contexts.add(cell.context);
                if(!qualified)known=false;
                double value=number(cell.metric.get("value"));
                if(peak==null||value>peak){peak=value;peakStart=cell.window.start;}
                if("HIGH".equals(Objects.toString(cell.metric.get("severity"),"").replace("\"",""))){
                    high++;streak=prior!=null&&cell.window.start-prior.window.start==duration?streak+1:1;
                    longest=Math.max(longest,streak);if(first==null)first=cell.window.start;
                } else streak=0;
            }
            if(prior!=null&&cell.window.start-prior.window.start!=duration)adjacent=false;
            prior=cell;
        }
        boolean compatible=known&&definitions.size()<=1&&contexts.size()<=1;
        boolean complete=!cells.isEmpty()&&valid==cells.size()&&compatible&&adjacent;
        String status=definitions.size()>1?"INCOMPATIBLE_DEFINITION":known&&contexts.size()>1?"CONTEXT_CHANGED":
            complete?"OK":"INCOMPLETE_COVERAGE";
        var segments=new ArrayList<Object>();int start=-1;
        if(valid>0&&known&&definitions.size()==1&&contexts.size()==1){
            for(int i=0;i<cells.size();i++){
                var c=cells.get(i);
                boolean isHigh=cellHigh(c);
                if(isHigh&&start<0)start=i;
                Cell next=i+1<cells.size()?cells.get(i+1):null;
                if(isHigh&&!(next!=null&&next.window.start==c.window.start+duration&&cellHigh(next))){
                    Cell before=start>0?cells.get(start-1):null;
                    boolean leftKnown=before!=null&&before.window.start+duration==cells.get(start).window.start
                        &&"OK".equals(before.metric.get("status"))&&!cellHigh(before);
                    boolean rightKnown=next!=null&&next.window.start==c.window.start+duration
                        &&"OK".equals(next.metric.get("status"))&&!cellHigh(next);
                    segments.add(object("fromSec",cells.get(start).window.start,"toSec",c.window.start+duration,
                        "status","OBSERVED_HIGH_WINDOWS","leftCensored",!leftKnown,"rightCensored",!rightKnown));
                    start=-1;
                }
            }
        }
        return object("status",status,"valid",valid,"observedHigh",high,"highShare",complete?100.0*high/valid:null,
            "longestObservedStreak",longest,"currentObservedStreak",streak,"firstHighStartSec",first,
            "peak",peak,"peakStartSec",peakStart,"segments",segments);
    }
    private static boolean cellHigh(Cell c){
        Object severity=c.metric.get("severity");
        String value=severity instanceof JsonNode n?n.asText():Objects.toString(severity,"");
        return "OK".equals(c.metric.get("status"))&&"HIGH".equals(value);
    }
    public Map<String,Object> overview(String runKey,JsonNode run,JsonNode summary,JsonNode pressure,
            GoldSelector.Resolved selector,List<Window> windows) {
        validatePressure(windows,pressure);
        int duration=selector.duration();
        Window selected=windows.stream().filter(w->w.start==selector.selected()).findFirst().orElseThrow();
        Window prior=windows.stream().filter(w->w.start==selector.selected()-duration).findFirst().orElse(null);
        var ranged=windows.stream().filter(w->w.start>=selector.from()&&w.start<selector.to()).toList();
        var network=find(selected,"network",null,null);
        var kpis=new LinkedHashMap<String,Object>();
        for(var entry:METRICS.entrySet()){
            String key=entry.getKey(),name=entry.getValue();
            if(!Set.of("observed_load","moving_speed","stopped_ratio","queue_p95","high_pressure_count").contains(name))continue;
            var metric=metric(network,name,selected,pressure);
            metric.put("delta",delta(prior,selected,run,name,"network",null,pressure));
            metric.put("highIntersectionIds",name.equals("high_pressure_count")&&active(pressure)&&"OK".equals(metric.get("status"))&&network!=null
                ?nullable(network.path("high_pressure_count").path("high_intersections")):null);
            metric.put("worstQueueDirection",name.equals("queue_p95")&&network!=null?reference(network.path("worst_queue_direction")):null);
            kpis.put(key,metric);
        }
        var heatmap=new ArrayList<Object>();var trends=new ArrayList<Object>();var ranking=new ArrayList<Map<String,Object>>();
        var persisted=new ArrayList<Object>();var slots=new ArrayList<Object>();var markers=new ArrayList<Object>();
        boolean inside=selector.selected()>=selector.from()&&selector.selected()<selector.to();
        for(var participant:summary.path("participants")){
            String node=text(participant,"intersectionId");
            var cells=new ArrayList<Cell>();
            for(var w:ranged){
                var row=find(w,"intersection",node,null);
                var score=metric(row,"pressure_score",w,pressure);
                heatmap.add(object("intersectionId",node,"startSec",w.start,"endSec",w.start+duration,
                    "windowState",timeline(w).get("state"),"pressure",score,"worstPressureDirection",
                    active(pressure)&&row!=null?reference(row.path("worst_pressure_direction")):null,
                    "publication",timeline(w).get("publication"),"context",context(w,node)));
                cells.add(new Cell(w,score,definitionIdentity(w,run,"pressure_score",node,null),knownContext(w,node)));
            }
            var stats=persistence(cells,duration);
            var persistence=object("intersectionId",node,"status",active(pressure)?stats.get("status"):"UNAVAILABLE",
                "expected",cells.size());
            for(String key:List.of("valid","observedHigh","highShare","longestObservedStreak","currentObservedStreak",
                    "firstHighStartSec","peak","peakStartSec","segments"))persistence.put(key,stats.get(key));
            persisted.add(persistence);
            var row=find(selected,"intersection",node,null);
            var pressureRef=active(pressure)&&row!=null?row.path("worst_pressure_direction"):null;
            JsonNode diagnostic=pressureRef!=null&&pressureRef.isArray()&&!pressureRef.isEmpty()
                ?find(selected,"direction",pressureRef.path(0).asText(),pressureRef.path(1).asText()):null;
            var prefix=cells.stream().filter(c->c.window.start<=selector.selected()).toList();
            var streak=inside&&active(pressure)?persistence(prefix,duration):Map.<String,Object>of();
            var selectedScore=metric(row,"pressure_score",selected,pressure);var selectedContext=context(selected,node);
            String streakStatus=!inside?"OUTSIDE_ANALYSIS_RANGE":!active(pressure)||!"OK".equals(selectedScore.get("status"))?"UNAVAILABLE":
                !"KNOWN".equals(selectedContext.get("status"))?"CONTEXT_UNKNOWN":
                "INCOMPATIBLE_DEFINITION".equals(streak.get("status"))?"INCOMPATIBLE_DEFINITION":"OK";
            Object streakValue=streakStatus.equals("OK")?streak.get("currentObservedStreak"):null;
            long count=streakValue instanceof Number n?n.longValue():0;
            Long firstStart=null;
            for(var d:summary.path("durations"))if(d.path("duration").asInt()==duration&&!d.path("firstAlignedStartSec").isNull())
                firstStart=d.path("firstAlignedStartSec").asLong();
            Map<String,Object> diagnosticMetrics=null;
            if(diagnostic!=null){
                diagnosticMetrics=new LinkedHashMap<>();
                for(String key:List.of("movingSpeed","stoppedRatio","queueP95","occupancyMean"))
                    diagnosticMetrics.put(key,metric(diagnostic,METRICS.get(key),selected,pressure));
            }
            ranking.add(object("intersectionId",node,"rank",null,"score",selectedScore,
                "pressureDelta",delta(prior,selected,run,"pressure_score","intersection",node,pressure),
                "worstPressureDirection",reference(pressureRef),"worstQueueDirection",row==null?null:reference(row.path("worst_queue_direction")),
                "worstPressureMetrics",diagnosticMetrics,"context",selectedContext,
                "currentHighStreak",object("value",streakValue,"status",streakStatus,
                    "fromSec",count>0?selector.selected()-(count-1)*duration:null,
                    "toSec",count>0?selector.selected()+duration:null,
                    "lowerBound",count>0&&!prefix.isEmpty()&&count==prefix.size()&&firstStart!=null&&selector.from()>firstStart)));
        }
        ranking.sort(Comparator.comparing((Map<String,Object> r)->((Map<?,?>)r.get("score")).get("value")==null)
            .thenComparingDouble(r->{Object value=((Map<?,?>)r.get("score")).get("value");return value==null?0:-number(value);})
            .thenComparing(r->r.get("intersectionId").toString()));
        for(int i=0;i<ranking.size();i++)if("OK".equals(((Map<?,?>)ranking.get(i).get("score")).get("status")))ranking.get(i).put("rank",i+1);
        for(String key:List.of("movingSpeed","stoppedRatio","observedLoad","queueP95","highPressureCount"))
            trends.add(trend("network",null,null,key,METRICS.get(key),ranged,pressure));
        for(var node:summary.path("participants"))for(String key:List.of("movingSpeed","stoppedRatio","observedLoad","queueP95"))
            trends.add(trend("intersection",text(node,"intersectionId"),null,key,METRICS.get(key),ranged,pressure));
        for(var w:ranged)if(w.slotStates!=null)for(var s:w.slotStates){
            long expected=0;for(int i=1;i<6;i++)expected+=s.path(i).asLong();
            slots.add(object("intersectionId",s.path(0),"startSec",w.start,"expected",expected,"unique",s.path(1),
                "missing",s.path(2),"waiting",s.path(3),"conflicted",s.path(4),"invalid",s.path(5)));
        }
        for(int i=1;i<ranged.size();i++){
            var left=ranged.get(i-1);var right=ranged.get(i);
            if(right.start-left.start!=duration)continue;
            for(var p:summary.path("participants")){
                String node=text(p,"intersectionId");var before=context(left,node);var after=context(right,node);
                if("KNOWN".equals(before.get("status"))&&"KNOWN".equals(after.get("status"))
                    &&!Objects.equals(before.get("signature"),after.get("signature")))
                    markers.add(object("intersectionId",node,"startSec",right.start,"endSec",right.start+duration,
                        "kind","OBSERVED_WINDOW_CHANGE","before",before,"after",after));
            }
        }
        boolean ranks=ranking.stream().allMatch(r->r.get("rank")!=null);
        boolean any=ranged.stream().anyMatch(w->w.state.equals("PUBLISHED"));
        boolean all=ranged.stream().allMatch(w->w.state.equals("PUBLISHED"));
        return object("run",summary,"duration",duration,"mode",selector.mode(),"selected",timeline(selected),
            "selectionState",selected.state.equals("PUBLISHED")?"AVAILABLE":selected.state.equals("REPROCESSING")?"REPROCESSING":"NO_PUBLISHED_RESULT",
            "selectedOutsideAnalysisRange",!inside,"definition",definition(pressure),"kpis",kpis,
            "ranking",object("status",!ranking.isEmpty()&&ranks?"AVAILABLE":active(pressure)?"INCOMPLETE_COVERAGE":
                "INACTIVE".equals(text(pressure,"state"))?"CALIBRATION_REQUIRED":"SOURCE_PROFILE_UNQUALIFIED",
                "rankScope",ranks?"FULL_POPULATION":"KNOWN_SUBSET","rows",ranking),
            "timeline",ranged.stream().map(this::timeline).toList(),"heatmap",heatmap,"trends",trends,
            "persistence",object("summaryScope","FULL_ANALYSIS_RANGE","fromSec",selector.from(),"toSec",selector.to(),
                "rows",active(pressure)?persisted:List.of()),"contextMarkers",markers,
            "quality",object("status",!any?"UNAVAILABLE":all?"COMPLETE":"PARTIAL","physicalVerification",any?"VERIFIED":"NO_EFFECTIVE_ROWS",
                "missingWindows",ranged.stream().filter(w->!Set.of("PUBLISHED","REPROCESSING").contains(w.state)).count(),
                "reprocessingWindows",ranged.stream().filter(w->w.state.equals("REPROCESSING")).count(),"slotStates",slots));
    }
public Map<String,Object> summary(JsonNode snapshot,JsonNode profile) {
        var result=runIdentity(snapshot.path("run_key").asText(),snapshot.path("run"));
        var schedule=snapshot.path("schedule");String lifecycle=text(schedule,"lifecycle");
        var participants=new ArrayList<Object>();int approaches=0;
        for(var p:snapshot.path("participants")){
            approaches+=p.path("directions").size();
            participants.add(object("intersectionId",p.path("intersectionId"),"directions",p.path("directions"),"displayName",null));
        }
        result.putAll(object("lifecycle",Set.of("REGISTERED","RUNNING","PAUSED","ENDED","ABORTED").contains(lifecycle)?lifecycle:"UNKNOWN",
            "sourceLifecycleRaw",lifecycle,"sourceStartTick",nullable(schedule.path("start_tick")),
            "sourceObservedThroughTick",snapshot.path("observed"),"cutoffTick",nullable(schedule.path("cutoff")),"ticksPerSecond",1_000_000,
            "sourceFinality",schedule.path("cutoff").isNull()?"OPEN":"TERMINAL","participantCount",participants.size(),
            "approachCount",approaches,"participants",participants,"scheduleId",schedule.path("schedule_id"),
            "sourceProfile",profile,"qualitySummary",object("status","METADATA_ONLY","physicalVerification","NOT_CHECKED")));
        var durations=new ArrayList<Object>();
        for(var d:snapshot.path("durations")){
            Map<String,Object> latest=null;
            if(d.path("latest").isObject()){
                var lineage=d.path("latest");
                latest=object("startSec",lineage.path("start"),"endSec",lineage.path("start").asLong()+d.path("duration").asInt(),
                    "duration",d.path("duration"),"coreGeneration",lineage.path("generation"),
                    "resultId",lineage.path("result_id"),"revision",lineage.path("revision"),"scopeEpoch",lineage.path("epoch"),
                    "manifestHash",lineage.path("manifest_hash"),"payloadHash",lineage.path("payload_hash"),
                    "workId",lineage.path("work_id"),"inputHash",lineage.path("input_hash"),"bindingId",lineage.path("binding_id"),
                    "populationDigest",lineage.path("population_digest"),"metadataDigest",lineage.path("metadata_digest"),
                    "definitionSet",lineage.path("definition_set"),"sourceSemantics",lineage.path("source_semantics"),
                    "coveragePolicy",lineage.path("coverage_policy"));
            }
            durations.add(object("duration",d.path("duration"),"supported",true,"firstAlignedStartSec",d.path("first_start"),
                "closedThroughSec",d.path("closed_through"),"firstEffectiveStartSec",nullable(d.path("first_effective")),
                "latestEffective",latest,"latestSelectionState",d.path("latest_state"),"everPublishedThroughSec",nullable(d.path("ever_published_through")),
                "publishedWindowCount",d.path("published"),"reprocessingWindowCount",d.path("reprocessing"),
                "availableExtentIsContiguous",d.path("contiguous"),"physicalVerification","NOT_CHECKED"));
        }
        result.put("durations",durations);return result;
    }
    public Map<String,Object> pressure(int duration,String digest,JsonNode profile){
        boolean approved=GoldRunRegistry.PRESSURE.equals(digest),qualified="VERIFIED".equals(text(profile,"status"));
        boolean active=approved&&qualified;
        return object("state",active?"ACTIVE":approved?"UNAVAILABLE":"INACTIVE","reasonCode",active?null:
            approved?"SOURCE_PROFILE_UNQUALIFIED":"PRESSURE_DEFINITION_UNAVAILABLE",
            "version",active?"traffic_pressure_e2_stage_a_v1":null,"digest",active?GoldRunRegistry.PRESSURE:null,
            "applicability",profile,"occupancyWeightPct",active?80:null,"stoppedRatioWeightPct",active?20:null,
            "moderateThreshold",active?20:null,"highThreshold",active?(duration==60?25:20.4):null,
            "emptyPolicy",active?"MEASURED_ZERO":null,"occupancyMethod",active?"e2_percent_v2":null);
    }
public Map<String,Object> empty(String runKey,JsonNode run,JsonNode summary,JsonNode pressure,int duration,String mode,String node){
        var dummy=new Window(0,duration,"NO_PUBLISHED_RESULT",null,null,List.of(),null);
        var context=context(dummy,node);
        if(node!=null){
            JsonNode participant=null;
            for(var p:summary.path("participants"))if(node.equals(text(p,"intersectionId")))participant=p;
            if(participant==null)throw new com.traffic.server.analytics.serving.GoldServingFailure(404,"INTERSECTION_NOT_FOUND");
            var dirs=new ArrayList<Object>();
            for(var d:participant.path("directions")){
                var metrics=new LinkedHashMap<String,Object>();
                METRICS.forEach((key,name)->{if(!name.equals("high_pressure_count"))metrics.put(key,metric(null,name,dummy,pressure));});
                dirs.add(object("directionId",d,"metrics",metrics,"isWorstPressure",null,"isWorstQueue",null));
            }
            return object("run",runIdentity(runKey,run),"duration",duration,"selected",null,"definition",definition(pressure),
                "intersectionId",node,"directions",participant.path("directions"),"selectedDirections",dirs,
                "timeline",List.of(),"trends",List.of(),"context",context);
        }
        var kpis=new LinkedHashMap<String,Object>();
        for(var entry:METRICS.entrySet())if(Set.of("observed_load","moving_speed","stopped_ratio","queue_p95","high_pressure_count").contains(entry.getValue())){
            var metric=metric(null,entry.getValue(),dummy,pressure);
            var delta=delta(null,dummy,run,entry.getValue(),"network",null,pressure);
            metric.putAll(object("delta",delta,"highIntersectionIds",null,"worstQueueDirection",null));kpis.put(entry.getKey(),metric);
        }
        var ranking=new ArrayList<Object>();
        for(var p:summary.path("participants"))ranking.add(object("intersectionId",p.path("intersectionId"),"rank",null,
            "score",metric(null,"pressure_score",dummy,pressure),"pressureDelta",delta(null,dummy,run,"pressure_score","intersection",text(p,"intersectionId"),pressure),
            "worstPressureDirection",null,"worstQueueDirection",null,"worstPressureMetrics",null,"context",context,
            "currentHighStreak",object("value",null,"status","UNAVAILABLE","fromSec",null,"toSec",null,"lowerBound",false)));
        return object("run",summary,"duration",duration,"mode",mode,"selectionState","NO_PUBLISHED_RESULT","selected",null,
            "selectedOutsideAnalysisRange",false,"definition",definition(pressure),"kpis",kpis,
            "ranking",object("status","UNAVAILABLE","rankScope","KNOWN_SUBSET","rows",ranking),"timeline",List.of(),"heatmap",List.of(),"trends",List.of(),
            "persistence",object("summaryScope","FULL_ANALYSIS_RANGE","fromSec",null,"toSec",null,"rows",List.of()),
            "contextMarkers",List.of(),"quality",object("status","UNAVAILABLE","physicalVerification","NO_EFFECTIVE_ROWS",
                "missingWindows",0,"reprocessingWindows",0,"slotStates",List.of()));
    }
    private Map<String,Object> trend(String grain,String node,String direction,String key,String name,List<Window> windows,JsonNode pressure){
        return object("grain",grain,"intersectionId",node,"directionId",direction,"metricKey",key,
            "points",windows.stream().map(w->object("startSec",w.start,"endSec",w.start+w.duration,
                "windowState",timeline(w).get("state"),"metric",metric(find(w,grain,node,direction),name,w,pressure),
                "publication",timeline(w).get("publication"),"definitionRef","stage_a_verified_v2/"+name,"context",context(w,node))).toList());
    }
}
