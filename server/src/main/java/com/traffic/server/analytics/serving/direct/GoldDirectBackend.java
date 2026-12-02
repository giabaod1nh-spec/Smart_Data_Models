package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.*;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.core.type.TypeReference;
import org.springframework.util.MultiValueMap;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import java.util.function.Function;
import static com.traffic.server.analytics.serving.direct.GoldProjectionService.object;

/** In-process serving orchestration. All inputs are operator-registered and reader verified. */
public final class GoldDirectBackend implements AutoCloseable {
    public record Reply(int status,Object data,String etag,String verifiedAt,String retryAfter) {}
    private final GoldRunRegistry registry;
    private final GoldTokenService tokens;
    private final GoldSelectionSessionStore sessions;
    private final GoldProjectionService projection=new GoldProjectionService();
    private final GoldManifestVerifier verifier=new GoldManifestVerifier();
    private final Function<GoldRunRegistry.Entry,GoldPhysicalGoldReader> factory;
    private final Map<String,GoldAuthorityReader> authorities=new ConcurrentHashMap<>();
    private final Map<String,GoldPhysicalGoldReader> physicals=new ConcurrentHashMap<>();
    private final ConcurrentHashMap<String,CompletableFuture<Object>> inflight=new ConcurrentHashMap<>();
    private final ExecutorService metadataWorkers=Executors.newFixedThreadPool(2);
    private final ExecutorService dataWorkers=Executors.newFixedThreadPool(2);
    private final Semaphore metadataSlots=new Semaphore(2),dataSlots=new Semaphore(2);
    private final ObjectMapper json=new ObjectMapper();
    private volatile boolean closed;
    public GoldDirectBackend(GoldRunRegistry registry,String signingSecret,Function<GoldRunRegistry.Entry,GoldPhysicalGoldReader> factory) {
        this.registry=registry;this.tokens=new GoldTokenService(signingSecret);
        this.sessions=new GoldSelectionSessionStore(tokens);this.factory=factory;
    }
    private JsonNode node(Object value){return GoldCanonical.parse(GoldCanonical.bytes(value));}
    private GoldAuthorityReader authority(GoldRunRegistry.Entry entry) {
        return authorities.computeIfAbsent(entry.key(),k->new GoldAuthorityReader(entry.checkpoint()));
    }
    private GoldPhysicalGoldReader physical(GoldRunRegistry.Entry entry) {
        return physicals.computeIfAbsent(entry.key(),k->factory.apply(entry));
    }
    private JsonNode metadata(GoldRunRegistry.Entry entry,long deadline){
        var result=node(authority(entry).metadata(entry.key(),deadline));
        if(!result.path("run").equals(entry.config().path("expectedRunIdentity")))throw GoldCanonical.integrity();
        var runtime=result.path("runtime");
        if(!entry.key().equals(runtime.path("run_key").asText())||!"live".equals(runtime.path("namespace").asText())
            ||!runtime.path("archive_head").isNull()||!entry.publishTarget().equals(runtime.path("publish_target").asText())
            ||entry.pressureDigest()!=null&&!entry.pressureDigest().equals(runtime.path("pressure_definition").asText()))
            throw GoldCanonical.integrity();
        return result;
    }
    private static Map<String,Object> header(String requestId){
        return object("contractVersion","gold-serving-v1","requestId",requestId,"verifiedAt",Instant.now().toString());
    }
    public Reply read(String[] route,MultiValueMap<String,String> query,String etag,String requestId) {
        boolean data=Set.of("overview","intersections").contains(route[0]);
        if(data)GoldReadLimits.memoryFloor();
        var slots=data?dataSlots:metadataSlots;var executor=data?dataWorkers:metadataWorkers;
        if(closed||!slots.tryAcquire())throw new GoldServingFailure(429,"GOLD_SERVING_BUSY");
        Future<Reply> future;
        try {future=executor.submit(()->{try{return execute(route,query,etag,requestId,System.nanoTime()+(data?8:2)*1_000_000_000L);}
            finally{slots.release();}});}
        catch(RuntimeException e){slots.release();throw e;}
        try{return future.get(data?8:2,TimeUnit.SECONDS);}
        catch(TimeoutException e){throw new GoldServingFailure(504,"QUERY_TIMEOUT");}
        catch(InterruptedException e){Thread.currentThread().interrupt();throw new GoldServingFailure(504,"QUERY_TIMEOUT");}
        catch(ExecutionException e){
            if(e.getCause() instanceof GoldServingFailure f)throw f;
            throw new GoldServingFailure(500,"GOLD_INTERNAL_ERROR");
        }
    }
    private Reply execute(String[] route,MultiValueMap<String,String> query,String etag,String requestId,long deadline) {
        return switch(route[0]){
            case "runs"->new Reply(200,route.length==1?catalog(query,requestId,deadline):run(route[1],requestId,deadline),null,null,null);
            case "publication"->{
                var publication=publication(GoldSelector.parse(query,true),deadline);
                String tag="\""+GoldCanonical.hash(object("status",200,"data",publication,"message","Success"))+"\"";
                yield new Reply(tag.equals(etag)?304:200,tag.equals(etag)?null:publication,tag,Instant.now().toString(),null);
            }
            case "overview"->new Reply(200,overview(query,requestId,deadline),null,null,null);
            case "intersections"->new Reply(200,detail(route[1],query,requestId,deadline),null,null,null);
            case "ready"->readiness(requestId,deadline);
            default->throw new GoldServingFailure(404,"RUN_NOT_FOUND");
        };
    }
    private Object catalog(MultiValueMap<String,String> query,String requestId,long deadline){
        int limit=query.containsKey("limit")?integer(query.getFirst("limit"),1,25):10;
        String after="";
        if(query.containsKey("cursor")){
            var cursor=tokens.verify(query.getFirst("cursor"));
            if(!cursor.propertyNames().equals(Set.of("kind","registry","after","expires"))
                ||!"catalog".equals(cursor.path("kind").asText())||!cursor.path("expires").isIntegralNumber())throw GoldTokenService.invalid();
            if(!registry.version().equals(cursor.path("registry").asText()))throw new GoldServingFailure(409,"STALE_CURSOR");
            if(Instant.now().getEpochSecond()>=cursor.path("expires").asLong())throw new GoldServingFailure(410,"SELECTION_EXPIRED");
            after=cursor.path("after").asText();
        }
        var all=new TreeMap<String,Object>();
        for(var entry:registry.entries()){
            var meta=metadata(entry,deadline);
            all.put(entry.key(),projection.summary(meta,node(entry.qualification())));
        }
        var remaining=all.tailMap(after,false).entrySet().stream().toList();
        var page=remaining.subList(0,Math.min(limit,remaining.size()));
        String cursor=remaining.size()>limit?tokens.sign(object("kind","catalog","registry",registry.version(),
            "after",page.getLast().getKey(),"expires",Instant.now().getEpochSecond()+60)):null;
        var response=header(requestId);response.putAll(object("items",page.stream().map(Map.Entry::getValue).toList(),
            "nextCursor",cursor,"registryVersion",registry.version()));return response;
    }
    private Object run(String key,String requestId,long deadline){
        var entry=registry.entry(key);var meta=metadata(entry,deadline);var profile=node(entry.qualification());
        var summary=projection.summary(meta,profile);
        String digest=Objects.equals(entry.pressureDigest(),meta.path("runtime").path("pressure_definition").asText())?entry.pressureDigest():null;
        var result=header(requestId);result.putAll(object("run",summary,"definition",projection.definition(node(projection.pressure(60,digest,profile)))));return result;
    }
    private record Selection(GoldRunRegistry.Entry entry,JsonNode meta,JsonNode summary,JsonNode pressure,
        GoldSelector query,GoldSelector.Resolved selector,GoldAuthorityReader.Snapshot snapshot,boolean anchorAbsent) {}
    private Selection resolve(GoldSelector query,long deadline){
        var entry=registry.entry(query.runKey());var meta=metadata(entry,deadline);var profile=node(entry.qualification());
        JsonNode duration=null;for(var d:meta.path("durations"))if(d.path("duration").asInt()==query.duration())duration=d;
        if(duration==null)throw GoldCanonical.integrity();
        Long latest=duration.path("latest_start").isNull()?null:duration.path("latest_start").asLong();
        var selector=query.resolve(latest,duration.path("first_start").asLong(),duration.path("horizon_end").asLong(),
            duration.path("first_interval_start").asLong());
        boolean anchorAbsent=selector==null;
        if(selector==null&&query.range().equals("CUSTOM"))selector=new GoldSelector.Resolved(query.runKey(),query.duration(),query.from(),query.from(),query.to(),"HISTORICAL");
        var snapshot=selector==null?null:authority(entry).snapshot(query.runKey(),query.duration(),selector.starts(),
            !anchorAbsent&&query.mode().equals("FOLLOW_LATEST")?selector.selected():null,deadline);
        var summary=node(projection.summary(meta,profile));
        String digest=Objects.equals(entry.pressureDigest(),meta.path("runtime").path("pressure_definition").asText())?entry.pressureDigest():null;
        var pressure=node(projection.pressure(query.duration(),digest,profile));
        return new Selection(entry,meta,summary,pressure,query,selector,snapshot,anchorAbsent);
    }
    private String fingerprint(Selection selection){
        Object authorityIdentity=selection.snapshot==null?GoldCanonical.list(selection.meta.path("run"),
            selection.meta.path("schedule").path("lifecycle"),selection.meta.path("schedule").path("cutoff"),
            selection.pressure):selection.snapshot.fingerprint().value();
        return GoldCanonical.hash(GoldCanonical.list(registry.version(),selection.entry.qualification(),
            authorityIdentity,selection.query.runKey(),
            selection.query.duration(),selection.query.mode(),selection.query.selectedStart(),selection.query.range(),selection.query.from(),selection.query.to()));
    }
    private List<GoldProjectionService.Window> windows(Selection selection,Map<String,List<GoldPhysicalRow>> physical){
        var windows=new ArrayList<GoldProjectionService.Window>();
        if(selection.snapshot==null)return windows;
        for(var p:selection.snapshot.publications()){
            var rows=physical.getOrDefault(p.text("result_id"),List.of()).stream().map(r->GoldCanonical.parse(r.payload())).toList();
            windows.add(new GoldProjectionService.Window(p.number("start"),(int)p.number("duration"),"PUBLISHED",null,p,rows,
                GoldCanonical.parse(p.payload()).path("slot_states")));
        }
        selection.snapshot.gaps().forEach((start,gap)->windows.add(new GoldProjectionService.Window(start,selection.query.duration(),
            gap.state(),gap.reason(),null,List.of(),null)));
        windows.sort(Comparator.comparingLong(GoldProjectionService.Window::start));return windows;
    }
    private Object latest(Selection selection){
        JsonNode duration=null;for(var d:selection.meta.path("durations"))if(d.path("duration").asInt()==selection.query.duration())duration=d;
        if(duration==null||duration.path("latest_start").isNull())return null;
        var latest=duration.path("latest");
        GoldPublication p=null;
        if(latest.isObject()){
            Map<String,Object> f=json.convertValue(latest,new TypeReference<LinkedHashMap<String,Object>>(){});
            p=new GoldPublication(f,new byte[0],new byte[0]);
        }
        return projection.timeline(new GoldProjectionService.Window(duration.path("latest_start").asLong(),selection.query.duration(),
            latest.isObject()?"PUBLISHED":"REPROCESSING",null,p,List.of(),null));
    }
    private Map<String,Object> publication(GoldSelector query,long deadline){return publication(resolve(query,deadline));}
    private Map<String,Object> publication(Selection selection){
        var query=selection.query;var selector=selection.selector;
        Object selected=null;String state="NO_PUBLISHED_RESULT";
        if(selector!=null&&!selection.anchorAbsent){
            var w=windows(selection,Map.of()).stream().filter(v->v.start()==selector.selected()).findFirst().orElseThrow();
            selected=projection.timeline(w);state=w.state().equals("PUBLISHED")?"AVAILABLE":w.state().equals("REPROCESSING")?"REPROCESSING":"NO_PUBLISHED_RESULT";
        }
        var progress=object("scheduleCursor",null,"measurementCursor",null);
        for(var cursor:selection.meta.path("progress")){
            if(cursor.path(0).asText().equals("SCHEDULE"))progress.put("scheduleCursor",GoldCanonical.hash(cursor));
            if(cursor.path(0).asText().equals("MEASUREMENT"))progress.put("measurementCursor",GoldCanonical.hash(cursor));
        }
        Object from=selector==null?query.from():selector.from(),to=selector==null?query.to():selector.to();
        long count=selector==null?(query.range().equals("CUSTOM")?(query.to()-query.from())/query.duration():0):(selector.to()-selector.from())/query.duration();
        var schedule=selection.meta.path("schedule");
        return object("contractVersion","gold-serving-v1","run",projection.runIdentity(query.runKey(),selection.meta.path("run")),
            "duration",query.duration(),"mode",query.mode(),"selectionState",state,"selected",selected,
            "analysis",object("fromSec",from,"toSec",to,"expectedWindows",count),"latest",latest(selection),
            "publicationToken",tokens.fingerprintToken(query.runKey(),fingerprint(selection)),
            "selectionFence",selection.snapshot==null?fingerprint(selection):selection.snapshot.auditFence(),"progress",progress,
            "sourceLifecycle",schedule.path("lifecycle"),"sourceFinality",schedule.path("cutoff").isNull()?"OPEN":"TERMINAL",
            "sourceObservedThroughTick",selection.meta.path("observed"),"cutoffTick",schedule.path("cutoff"),
            "definition",projection.definition(selection.pressure),"physicalVerification","NOT_CHECKED");
    }
    private Object overview(MultiValueMap<String,String> query,String requestId,long deadline){
        if(query.containsKey("cursor")){
            if(query.size()!=1)throw new GoldServingFailure(400,"INVALID_QUERY");
            return page(sessions.get(query.getFirst("cursor"),"page"),requestId,null,deadline);
        }
        String key=GoldCanonical.hash(query);
        var mine=new CompletableFuture<Object>();var owner=inflight.putIfAbsent(key,mine);
        if(owner!=null){
            try{
                ObjectNode result=(ObjectNode)node(owner.get(Math.max(1,deadline-System.nanoTime()),TimeUnit.NANOSECONDS));
                result.put("requestId",requestId);return result;
            }catch(InterruptedException e){Thread.currentThread().interrupt();throw new GoldServingFailure(504,"QUERY_TIMEOUT");}
            catch(TimeoutException e){throw new GoldServingFailure(504,"QUERY_TIMEOUT");}
            catch(ExecutionException e){if(e.getCause() instanceof GoldServingFailure f)throw f;throw new GoldServingFailure(500,"GOLD_INTERNAL_ERROR");}
        }
        try{var result=newOverview(query,requestId,deadline);mine.complete(result);return result;}
        catch(RuntimeException e){mine.completeExceptionally(e);throw e;}
        finally{inflight.remove(key,mine);}
    }
    private Object newOverview(MultiValueMap<String,String> query,String requestId,long deadline){
        GoldSelector parsed=GoldSelector.parse(query,false);Selection selection=resolve(parsed,deadline);
        var publication=publication(selection);
        if(parsed.publicationToken()!=null&&!parsed.publicationToken().equals(publication.get("publicationToken")))
            throw new GoldServingFailure(409,"SELECTION_CHANGED");
        Map<String,List<GoldPhysicalRow>> results=Map.of();
        if(selection.selector!=null&&!selection.anchorAbsent){
            var reader=new GoldSelectionService(authority(selection.entry),physical(selection.entry)::read,verifier);
            var verified=reader.read(selection.selector,selection.snapshot.fingerprint().value(),deadline);
            results=verified.results();
        }
        var serializedWindows=new ArrayList<Object>();
        for(var w:windows(selection,results))serializedWindows.add(object("start",w.start(),"duration",w.duration(),"state",w.state(),"reason",w.reason(),
            "lineage",w.publication()==null?null:w.publication().fields(),"rows",w.rows(),"slotStates",w.slotStates()));
        var value=object("query",parsed,"selector",selection.selector,"summary",selection.summary,"pressure",selection.pressure,
            "run",selection.meta.path("run"),"publication",publication,"windows",serializedWindows,"anchorAbsent",selection.anchorAbsent);
        String handle=sessions.put(value,parsed.runKey(),fingerprint(selection),parsed.pageSize());
        return page(sessions.get(handle,"selection"),requestId,null,deadline);
    }
    private GoldSelector storedQuery(JsonNode value){
        return json.convertValue(value.path("query"),GoldSelector.class);
    }
    private Object detail(String node,MultiValueMap<String,String> query,String requestId,long deadline){
        String selection=query.getFirst("selectionToken"),cursor=query.getFirst("cursor");
        var owner=sessions.get(selection,"selection");
        var current=cursor==null?owner:sessions.get(cursor,"detail");
        if(!owner.fields().path("session").equals(current.fields().path("session"))
            ||cursor!=null&&!node.equals(current.fields().path("intersection").asText()))throw GoldTokenService.invalid();
        return page(current,requestId,node,deadline);
    }
    private Object page(GoldSelectionSessionStore.Session session,String requestId,String nodeId,long deadline){
        var value=session.value();var query=storedQuery(value);var selection=resolve(query,deadline);
        if(!fingerprint(selection).equals(session.fields().path("fingerprint").asText()))throw new GoldServingFailure(409,"STALE_CURSOR");
        if(!value.path("anchorAbsent").asBoolean())physical(selection.entry).readiness(deadline);
        var windows=new ArrayList<GoldProjectionService.Window>();
        for(var w:value.path("windows")){
            GoldPublication publication=null;
            if(w.path("lineage").isObject())publication=new GoldPublication(json.convertValue(w.path("lineage"),
                new TypeReference<LinkedHashMap<String,Object>>(){}),new byte[0],new byte[0]);
            var rows=new ArrayList<JsonNode>();w.path("rows").forEach(rows::add);
            windows.add(new GoldProjectionService.Window(w.path("start").asLong(),w.path("duration").asInt(),w.path("state").asText(),
                w.path("reason").isNull()?null:w.path("reason").asText(),publication,rows,w.path("slotStates")));
        }
        var selector=selection.selector;
        boolean empty=value.path("anchorAbsent").asBoolean();
        Map<String,Object> projected=empty?projection.empty(query.runKey(),value.path("run"),value.path("summary"),value.path("pressure"),query.duration(),query.mode(),nodeId):
            nodeId==null?projection.overview(query.runKey(),value.path("run"),value.path("summary"),value.path("pressure"),selector,windows):
            projection.detail(query.runKey(),value.path("run"),value.path("summary"),value.path("pressure"),selector,windows,nodeId);
        if(empty&&selector!=null&&!windows.isEmpty()){
            var gapWindows=windows.stream().map(w->new GoldProjectionService.Window(w.start(),w.duration(),w.state(),w.reason(),null,List.<JsonNode>of(),null)).toList();
            var charts=nodeId==null?projection.overview(query.runKey(),value.path("run"),value.path("summary"),value.path("pressure"),selector,gapWindows):
                projection.detail(query.runKey(),value.path("run"),value.path("summary"),value.path("pressure"),selector,gapWindows,nodeId);
            for(String key:nodeId==null?List.of("timeline","trends","heatmap","persistence","quality"):List.of("timeline","trends"))
                projected.put(key,charts.get(key));
        }
        ObjectNode response=(ObjectNode)node(projected);
        int offset=session.fields().path("offset").asInt(0),size=session.fields().path("pageSize").asInt();
        int count=selector==null?0:(int)((selector.to()-selector.from())/selector.duration());
        if(offset>0&&offset>=count)throw GoldTokenService.invalid();
        var timeline=response.path("timeline");ArrayNode sliced=json.createArrayNode();Set<Long> starts=new HashSet<>();
        for(int i=offset;i<Math.min(timeline.size(),offset+size);i++){sliced.add(timeline.path(i));starts.add(timeline.path(i).path("startSec").asLong());}
        response.set("timeline",sliced);
        if(nodeId==null){ArrayNode heatmap=json.createArrayNode();for(var cell:response.path("heatmap"))if(starts.contains(cell.path("startSec").asLong()))heatmap.add(cell);response.set("heatmap",heatmap);}
        for(var series:response.path("trends")){
            ArrayNode points=json.createArrayNode();for(var point:series.path("points"))if(starts.contains(point.path("startSec").asLong()))points.add(point);
            ((ObjectNode)series).set("points",points);
        }
        var fields=(ObjectNode)session.fields().deepCopy();fields.remove("offset");fields.remove("intersection");fields.put("kind","selection");
        String handle=tokens.sign(fields);
        String next=offset+size<count?sessions.pageToken(handle,offset+size,nodeId):null;
        header(requestId).forEach((k,v)->response.set(k,node(v)));
        response.put("selectionToken",handle);response.put("selectionFence",Objects.toString(publication(selection).get("selectionFence")));
        response.set("analysis",node(object("fromSec",selector==null?query.from():selector.from(),"toSec",selector==null?query.to():selector.to(),
            "expectedWindows",count,"pageOffset",offset,"pageSize",size,"returnedWindows",starts.size(),"pageComplete",offset+size>=count,"nextCursor",next)));
        if(nodeId==null){
            response.set("latest",node(value.path("publication").path("latest")));
            response.set("publicationToken",value.path("publication").path("publicationToken"));
            response.put("expiresAt",Instant.ofEpochSecond(fields.path("expires").asLong()).toString());
        }
        if(GoldCanonical.bytes(response).length>GoldReadLimits.PAGE_BYTES)throw new GoldServingFailure(422,"QUERY_BUDGET_EXCEEDED");
        if(!fingerprint(resolve(query,deadline)).equals(session.fields().path("fingerprint").asText()))throw new GoldServingFailure(409,"STALE_CURSOR");
        return response;
    }
    private Reply readiness(String requestId,long deadline){
        boolean authorityUp=true,physicalUp=true;var entries=new ArrayList<Object>();
        for(var entry:registry.entries()){
            String code=null;
            try{metadata(entry,deadline);entry.qualification();}catch(GoldServingFailure e){authorityUp=false;code="GOLD_AUTHORITY_UNAVAILABLE";}
            try{physical(entry).readiness(deadline);}catch(GoldServingFailure e){physicalUp=false;if(code==null)code="GOLD_CLICKHOUSE_UNAVAILABLE";}
            entries.add(object("runKey",entry.key(),"ready",code==null,"code",code));
        }
        boolean ready=authorityUp&&physicalUp;var response=header(requestId);
        response.putAll(object("state",ready?"READY":"NOT_READY","adapter","UP","authority",authorityUp?"UP":"DOWN",
            "clickhouse",physicalUp?"UP":"DOWN","entries",entries,"legacyMartReadiness","NOT_EVALUATED","physicalCoverage","NOT_EVALUATED"));
        return new Reply(ready?200:503,response,null,null,ready?null:"2");
    }
    private static int integer(String value,int min,int max){
        if(value==null||!value.matches("0|[1-9][0-9]{0,15}"))throw new GoldServingFailure(400,"INVALID_QUERY");
        try{int n=Integer.parseInt(value);if(n<min||n>max)throw new NumberFormatException();return n;}
        catch(NumberFormatException e){throw new GoldServingFailure(400,"INVALID_QUERY");}
    }
    @Override public void close(){
        closed=true;metadataWorkers.shutdown();dataWorkers.shutdown();
        try{metadataWorkers.awaitTermination(10,TimeUnit.SECONDS);dataWorkers.awaitTermination(10,TimeUnit.SECONDS);}
        catch(InterruptedException e){Thread.currentThread().interrupt();}
        finally{sessions.clear();}
    }
}
