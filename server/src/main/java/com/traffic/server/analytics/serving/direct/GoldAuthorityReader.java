package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import java.nio.file.*;
import java.nio.file.attribute.BasicFileAttributes;
import java.sql.*;
import java.util.*;

/** Read-only SQLite adapter. Each call owns and closes a short JDBC snapshot. */
public final class GoldAuthorityReader {
    private final Path checkpoint;
    private final Object fileKey;
    private final byte[] marker;
    private final GoldAuthoritySchema schema=new GoldAuthoritySchema();
    public GoldAuthorityReader(Path checkpoint) {
        this.checkpoint=checkpoint.toAbsolutePath().normalize();
        try {
            if(!checkpoint.isAbsolute() || checkpoint.toString().startsWith("\\\\") || !this.checkpoint.getFileName().toString().equals("checkpoint.sqlite3")
                    || !this.checkpoint.getParent().getFileName().toString().startsWith("stage-a-gold-"))
                throw GoldCanonical.integrity();
            var attrs=attributes(this.checkpoint);
            this.fileKey=attrs.fileKey();
            this.marker=Files.readAllBytes(this.checkpoint.getParent().resolve(".stage-a-db-identity"));
            if(marker.length>128 || !new String(marker,java.nio.charset.StandardCharsets.US_ASCII).matches("[0-9]+:[0-9]+\\n"))
                throw GoldCanonical.integrity();
            if(!Arrays.equals(marker,GoldFileIdentity.markerFor(this.checkpoint)))throw GoldCanonical.integrity();
        } catch(java.io.IOException e) { throw unavailable(); }
    }
    private static BasicFileAttributes attributes(Path path) throws java.io.IOException {
        var a=Files.readAttributes(path,BasicFileAttributes.class,LinkOption.NOFOLLOW_LINKS);
        if(!a.isRegularFile()||a.isSymbolicLink()) throw GoldCanonical.integrity();
        return a;
    }
    private void validatePath() throws java.io.IOException {
        if(!Objects.equals(fileKey,attributes(checkpoint).fileKey())
                || !Arrays.equals(marker,Files.readAllBytes(checkpoint.getParent().resolve(".stage-a-db-identity")))
                || !Arrays.equals(marker,GoldFileIdentity.markerFor(checkpoint))
                || Files.isSymbolicLink(checkpoint.getParent())) throw GoldCanonical.integrity();
        GoldFileIdentity.safeDirectory(checkpoint.getParent());
        GoldFileIdentity.markerFor(checkpoint.getParent().resolve(".stage-a-db-identity"));
        for(String suffix:List.of("-wal","-shm","-journal")) {
            Path sidecar=Path.of(checkpoint.toString()+suffix);
            if(Files.exists(sidecar,LinkOption.NOFOLLOW_LINKS)) {attributes(sidecar);GoldFileIdentity.markerFor(sidecar);}
        }
    }
    public record Gap(String state,String reason) {}
    public record Snapshot(List<GoldPublication> publications, Map<String,Object> run,
            List<Map<String,Object>> schedules,List<Map<String,Object>> cursors,Map<Long,Gap> gaps,
            GoldSelectionFingerprint fingerprint,String auditFence) {}
    public Snapshot snapshot(String runKey,int duration,long from,long to,long deadline) {
        if(!runKey.matches("[0-9a-f]{64}") || (duration!=60&&duration!=300) || from<0 || to<=from
                || from%duration!=0 || to%duration!=0 || (to-from)/duration>122)
            throw new GoldServingFailure(400,"INVALID_QUERY");
        var starts=new ArrayList<Long>();
        for(long start=from;start<to;start+=duration)starts.add(start);
        return snapshot(runKey,duration,starts,deadline);
    }
    public Snapshot snapshot(String runKey,int duration,List<Long> starts,long deadline) {
        return snapshot(runKey,duration,starts,null,deadline);
    }
    public Snapshot snapshot(String runKey,int duration,List<Long> starts,Long followLatestStart,long deadline) {
        if(!runKey.matches("[0-9a-f]{64}")||(duration!=60&&duration!=300)||starts.isEmpty()||starts.size()>122
                ||starts.stream().anyMatch(t->t==null||t<0||t%duration!=0||t+duration>GoldSelector.MAX_SECONDS)
                ||new HashSet<>(starts).size()!=starts.size())
            throw new GoldServingFailure(400,"INVALID_QUERY");
        long from=Collections.min(starts),to=Collections.max(starts)+duration;
        String startFilter=" AND w.start IN ("+starts.stream().map(String::valueOf).collect(java.util.stream.Collectors.joining(","))+") ";
        GoldReadLimits.deadline(deadline);
        try {
            validatePath();
            try(Connection db=DriverManager.getConnection("jdbc:sqlite:"+checkpoint.toUri()+"?mode=ro")) {
                try(var s=db.createStatement()) { s.execute("PRAGMA query_only=ON"); s.execute("PRAGMA busy_timeout=1000"); }
                db.setAutoCommit(false);
                schema.verify(db);
                var runs=rows(db,"SELECT id,identity FROM core_run WHERE id=?",runKey);
                if(runs.size()!=1) throw new GoldServingFailure(404,"RUN_NOT_FOUND");
                var schedules=rows(db,"SELECT * FROM business_observation_schedule WHERE run_key=?",runKey);
                var cursors=rows(db,"SELECT * FROM business_metadata_cursor WHERE run_key=? ORDER BY stream",runKey);
                var runtime=rows(db,"SELECT * FROM business_runtime_binding");
                var cols=rows(db,"PRAGMA table_info(business_obligation)");
                boolean versioned=cols.stream().anyMatch(r->"identity_version".equals(r.get("name")));
                String versions=versioned ? "o.identity_version,o.computation_version,o.sealed_input_hash,o.pressure_compute_mode,"
                    : "1 AS identity_version,";
                String sql="""
                    SELECT w.id AS window_id,o.id AS obligation_id,r.scope_id,r.codec,o.codec AS obligation_codec,
                      w.start,w.duration,w.generation,r.id AS result_id,r.revision,
                      CASE WHEN length(r.payload)<=32768 THEN r.payload ELSE X'' END AS payload,
                      CASE WHEN length(r.row_manifest)<=32768 THEN r.row_manifest ELSE X'' END AS row_manifest,r.payload_hash,
                    """+versions+"""
                      r.manifest_hash,s.epoch,b.binding_id,o.input_hash,o.work_id,o.population_digest,o.metadata_digest,
                      o.definition_set,o.coverage_policy,o.source_semantics
                    FROM business_scope s JOIN business_result r ON r.id=s.result_id AND r.scope_id=s.id
                    JOIN business_publication p ON p.result_id=r.id AND p.state='PUBLISHED'
                    JOIN business_obligation o ON o.id=r.obligation_id AND o.state='COMPUTED'
                    JOIN core_window w ON w.id=o.window_id AND w.generation=o.generation
                    JOIN core_work c ON c.window_id=w.id AND c.generation=w.generation AND c.state='COMPLETE'
                      AND c.work_id=o.work_id AND c.input_hash=o.input_hash
                    JOIN core_binding b ON b.binding_id=o.binding_id AND b.namespace='live'
                    WHERE w.run_key=? AND w.duration=? AND w.start>=? AND w.start<?
                      AND o.definition_set='stage_a_verified_v2' AND o.source_semantics='silver_observation_metadata_v1'
                      AND o.coverage_policy='isolated_strict_v1'
                    ORDER BY w.start LIMIT 123
                    """;
                sql=sql.replace("ORDER BY w.start LIMIT 123",startFilter+" ORDER BY w.start LIMIT 123");
                var selected=rows(db,sql,runKey,duration,from,to);
                if(followLatestStart!=null){
                    String latestSql=sql.substring(0,sql.indexOf("ORDER BY w.start"))
                        .replace(startFilter,"")+" ORDER BY w.start DESC LIMIT 1";
                    var currentLatest=rows(db,latestSql,runKey,duration,0,GoldSelector.MAX_SECONDS);
                    var past=rows(db,"SELECT MAX(w.start) AS start FROM business_obligation o "
                        +"JOIN core_window w ON w.id=o.window_id JOIN core_binding b ON b.binding_id=o.binding_id "
                        +"JOIN business_result r ON r.obligation_id=o.id JOIN business_publication p ON p.result_id=r.id AND p.state='PUBLISHED' "
                        +"WHERE w.run_key=? AND w.duration=? AND b.namespace='live' AND o.definition_set='stage_a_verified_v2' "
                        +"AND o.source_semantics='silver_observation_metadata_v1' AND o.coverage_policy='isolated_strict_v1'",
                        runKey,duration).getFirst().get("start");
                    Long effective=currentLatest.isEmpty()?null:((Number)currentLatest.getFirst().get("start")).longValue();
                    Long anchor=past!=null&&(effective==null||((Number)past).longValue()>effective)?((Number)past).longValue():effective;
                    if(!followLatestStart.equals(anchor))throw new GoldServingFailure(409,"SELECTION_CHANGED");
                }
                var windows=rows(db,"SELECT w.* FROM core_window w WHERE run_key=? AND duration=? AND start>=? AND start<? "+startFilter+" ORDER BY start",
                    runKey,duration,from,to);
                var work=rows(db,"SELECT c.* FROM core_work c JOIN core_window w ON c.window_id=w.id "
                    +"WHERE w.run_key=? AND w.duration=? AND w.start>=? AND w.start<? "+startFilter+" ORDER BY c.window_id,c.generation",
                    runKey,duration,from,to);
                var headers=rows(db,"SELECT o.id,o.state,o.generation,o.work_id,o.input_hash,s.id AS scope,s.result_id,s.epoch,h.reason "
                    +"FROM business_obligation o JOIN core_window w ON w.id=o.window_id "
                    +"LEFT JOIN business_scope s ON s.id=o.scope_id LEFT JOIN business_hold h "
                    +"ON h.window_id=w.id AND h.generation=w.generation "
                    +"WHERE w.run_key=? AND w.duration=? AND w.start>=? AND w.start<? "+startFilter+" ORDER BY o.id",
                    runKey,duration,from,to);
                var selectedStarts=new HashSet<Long>();
                var publications=new ArrayList<GoldPublication>();
                for(var f:selected) {
                    if(!selectedStarts.add(((Number)f.get("start")).longValue())) throw GoldCanonical.integrity();
                    byte[] payload=(byte[])f.remove("payload"),manifest=(byte[])f.remove("row_manifest");
                    publications.add(new GoldPublication(f,payload,manifest));
                }
                var gaps=new TreeMap<Long,Gap>();
                for(long start:starts)if(!selectedStarts.contains(start)){
                    GoldReadLimits.deadline(deadline);
                    String coverage=GoldCoverage.classify(db,runKey,start,duration,schedules.isEmpty()?null:schedules.getFirst(),cursors);
                    var scopes=rows(db,"SELECT DISTINCT s.id FROM business_scope s JOIN business_obligation o ON o.scope_id=s.id "
                        +"JOIN core_window w ON w.id=o.window_id JOIN core_binding b ON b.binding_id=o.binding_id "
                        +"WHERE w.run_key=? AND w.duration=? AND w.start=? AND b.namespace='live' "
                        +"AND o.definition_set='stage_a_verified_v2' AND o.source_semantics='silver_observation_metadata_v1' "
                        +"AND o.coverage_policy='isolated_strict_v1' LIMIT 2",runKey,duration,start);
                    if(scopes.size()>1)throw GoldCanonical.integrity();
                    var old=rows(db,"SELECT EXISTS(SELECT 1 FROM business_obligation o JOIN core_window w ON w.id=o.window_id "
                        +"JOIN business_result r ON r.obligation_id=o.id JOIN business_publication p ON p.result_id=r.id AND p.state='PUBLISHED' "
                        +"JOIN core_binding b ON b.binding_id=o.binding_id WHERE w.run_key=? AND w.duration=? AND w.start=? "
                        +"AND b.namespace='live' AND o.definition_set='stage_a_verified_v2' AND o.source_semantics='silver_observation_metadata_v1' "
                        +"AND o.coverage_policy='isolated_strict_v1') AS published",runKey,duration,start);
                    boolean wasPublished=((Number)old.getFirst().get("published")).intValue()!=0;
                    String state=coverage.equals("READY")?(wasPublished?"REPROCESSING":"PROCESSING"):
                        coverage.equals("WAITING")&&wasPublished?"REPROCESSING":coverage;
                    var holds=rows(db,"SELECT h.reason FROM business_hold h JOIN core_window w ON w.id=h.window_id "
                        +"AND w.generation=h.generation WHERE w.run_key=? AND w.duration=? AND w.start=?",runKey,duration,start);
                    gaps.put(start,new Gap(state,coverage.equals("READY")&&!holds.isEmpty()?holds.getFirst().get("reason").toString():state));
                }
                // Fingerprint includes effective rows and all metadata, including gap-affecting progress.
                var effectiveSchedule=new ArrayList<Object>();
                for(var schedule:schedules){
                    var stable=new LinkedHashMap<String,Object>();
                    for(String key:List.of("schedule_id","schedule","lifecycle","cutoff","start_tick"))stable.put(key,schedule.get(key));
                    effectiveSchedule.add(stable);
                }
                var effective=new TreeMap<Long,Object>();
                for(var p:publications)effective.put(p.number("start"),GoldCanonical.list("PUBLISHED",null,p.fields()));
                gaps.forEach((start,gap)->effective.put(start,GoldCanonical.list(gap.state(),gap.reason(),null)));
                var fingerprint=GoldSelectionFingerprint.of(GoldCanonical.list(runs,effectiveSchedule,runtime,
                    effective.entrySet().stream().map(e->GoldCanonical.list(e.getKey(),e.getValue())).toList(),
                    Base64.getEncoder().encodeToString(marker),Objects.toString(fileKey)));
                String auditFence=GoldCanonical.hash(GoldCanonical.list(fingerprint.value(),schedules,cursors,windows,work,headers));
                GoldReadLimits.deadline(deadline);
                return new Snapshot(List.copyOf(publications),runs.getFirst(),schedules,cursors,Collections.unmodifiableMap(gaps),fingerprint,auditFence);
            }
        } catch(SQLException e) {
            if(e.getErrorCode()==5||e.getErrorCode()==6) throw new GoldServingFailure(503,"GOLD_AUTHORITY_LOCKED");
            throw GoldCanonical.integrity();
        } catch(java.io.IOException e) { throw unavailable(); }
    }
/** Metadata-only catalog facts with the same eligibility joins as data reads. */
    public Map<String,Object> metadata(String runKey,long deadline) {
        GoldReadLimits.deadline(deadline);
        try {
            validatePath();
            try(var db=DriverManager.getConnection("jdbc:sqlite:"+checkpoint.toUri()+"?mode=ro")) {
                try(var s=db.createStatement()){s.execute("PRAGMA query_only=ON");s.execute("PRAGMA busy_timeout=1000");}
                db.setAutoCommit(false);schema.verify(db);
                var runs=rows(db,"SELECT id,identity FROM core_run ORDER BY id LIMIT 3");
                if(runs.size()!=1||!runKey.equals(runs.getFirst().get("id")))throw GoldCanonical.integrity();
                var bindings=rows(db,"SELECT binding_id FROM core_binding WHERE namespace='live'");
                if(bindings.size()!=1)throw GoldCanonical.integrity();
                var schedules=rows(db,"SELECT * FROM business_observation_schedule WHERE run_key=?",runKey);
                if(schedules.size()!=1)throw GoldCanonical.integrity();
                var schedule=schedules.getFirst();
                var rawSchedule=json(schedule.get("schedule"));
                byte[] scheduleBytes=schedule.get("schedule") instanceof byte[] b?b:
                    schedule.get("schedule").toString().getBytes(java.nio.charset.StandardCharsets.UTF_8);
                GoldCanonical.verify(scheduleBytes,schedule.get("schedule_id").toString(),1024*1024);
                schedule.put("schedule",new String(scheduleBytes,java.nio.charset.StandardCharsets.UTF_8));
                if(rawSchedule.path("schemaVersion").asInt()!=1||!"microsecond".equals(rawSchedule.path("tickUnit").asText())
                    ||rawSchedule.path("periodTicks").asLong()<=0||rawSchedule.path("stepTicks").asLong()<=0)
                    throw GoldCanonical.integrity();
                var cursors=rows(db,"SELECT stream,sequence,digest,settled_ordinal,pending_digest FROM business_metadata_cursor WHERE run_key=? ORDER BY stream",runKey);
                long settled=cursors.stream().filter(c->"SCHEDULE".equals(c.get("stream")))
                    .mapToLong(c->((Number)c.get("settled_ordinal")).longValue()).findFirst().orElse(-1);
                long lifecycle=longOrZero(schedule.get("lifecycle_tick")),cutoff=longOrZero(schedule.get("cutoff"));
                long observed=Math.max(Math.max(lifecycle,cutoff),settled>=0?rawSchedule.path("firstTick").asLong()+settled*rawSchedule.path("periodTicks").asLong():0);
                String join="""
                    FROM business_scope s JOIN business_result r ON r.id=s.result_id AND r.scope_id=s.id
                    JOIN business_publication p ON p.result_id=r.id AND p.state='PUBLISHED'
                    JOIN business_obligation o ON o.id=r.obligation_id AND o.state='COMPUTED'
                    JOIN core_window w ON w.id=o.window_id AND w.generation=o.generation
                    JOIN core_work c ON c.window_id=w.id AND c.generation=w.generation AND c.state='COMPLETE'
                      AND c.work_id=o.work_id AND c.input_hash=o.input_hash
                    JOIN core_binding b ON b.binding_id=o.binding_id AND b.namespace='live'
                    WHERE w.run_key=? AND w.duration=? AND o.definition_set='stage_a_verified_v2'
                      AND o.source_semantics='silver_observation_metadata_v1' AND o.coverage_policy='isolated_strict_v1'
                    """;
                var durations=new ArrayList<Object>();
                for(int duration:List.of(60,300)){
                    var counts=rows(db,"SELECT COUNT(DISTINCT w.start) AS published,MIN(w.start) AS minimum,MAX(w.start) AS maximum "+join,runKey,duration).getFirst();
                    var versionColumns=rows(db,"PRAGMA table_info(business_obligation)").stream()
                        .anyMatch(c->"identity_version".equals(c.get("name")))
                        ?"o.identity_version,o.computation_version,o.sealed_input_hash,o.pressure_compute_mode,":"1 AS identity_version,";
                    var latest=rows(db,"SELECT w.id AS window_id,o.id AS obligation_id,r.scope_id,r.codec,o.codec AS obligation_codec,"
                        +versionColumns+"w.start,w.duration,w.generation,r.id AS result_id,r.revision,r.payload_hash,r.manifest_hash,s.epoch,"
                        +"o.work_id,o.input_hash,o.binding_id,o.population_digest,o.metadata_digest,o.definition_set,o.source_semantics,o.coverage_policy "
                        +join+" ORDER BY w.start DESC LIMIT 1",runKey,duration);
                    var superseded=rows(db,"""
                        SELECT COUNT(DISTINCT w.start) AS count,MAX(w.start) AS maximum
                        FROM business_obligation o JOIN core_window w ON w.id=o.window_id
                        JOIN business_result r ON r.obligation_id=o.id JOIN core_binding b ON b.binding_id=o.binding_id
                        JOIN business_publication p ON p.result_id=r.id AND p.state='PUBLISHED'
                        WHERE w.run_key=? AND w.duration=? AND b.namespace='live'
                        AND o.definition_set='stage_a_verified_v2' AND o.source_semantics='silver_observation_metadata_v1'
                        AND o.coverage_policy='isolated_strict_v1' AND NOT EXISTS (
                            SELECT 1 FROM business_scope s JOIN business_result z ON z.id=s.result_id AND z.scope_id=s.id
                            JOIN business_publication zp ON zp.result_id=z.id AND zp.state='PUBLISHED'
                            JOIN business_obligation q ON q.id=z.obligation_id
                            JOIN core_work proof ON proof.window_id=w.id AND proof.generation=w.generation AND proof.state='COMPLETE'
                              AND proof.work_id=q.work_id AND proof.input_hash=q.input_hash
                            WHERE q.window_id=w.id AND q.generation=w.generation AND q.state='COMPUTED'
                              AND q.binding_id=b.binding_id AND q.definition_set=o.definition_set
                              AND q.source_semantics=o.source_semantics AND q.coverage_policy=o.coverage_policy)
                        """,runKey,duration).getFirst();
                    Object maximum=counts.get("maximum"),oldMaximum=superseded.get("maximum");
                    boolean invalidated=oldMaximum!=null&&(maximum==null||((Number)oldMaximum).longValue()>((Number)maximum).longValue());
                    long quantum=duration*1_000_000L,start=longOrZero(schedule.get("start_tick"));
                    Object latestStart=invalidated?oldMaximum:maximum;
                    long count=((Number)counts.get("published")).longValue();
                    durations.add(GoldProjectionService.object("duration",duration,
                        "first_start",(start+quantum-1)/quantum*duration,"first_interval_start",start/quantum*duration,
                        "horizon_end",((cutoff!=0?cutoff:observed)+quantum-1)/quantum*duration,
                        "closed_through",observed/quantum*duration,"latest_start",latestStart,
                        "latest",!invalidated&&!latest.isEmpty()?latest.getFirst():null,
                        "latest_state",invalidated?"REPROCESSING":latest.isEmpty()?"NO_PUBLISHED_RESULT":"AVAILABLE",
                        "published",count,"first_effective",counts.get("minimum"),"reprocessing",superseded.get("count"),
                        "ever_published_through",latestStart==null?null:((Number)latestStart).longValue()+duration,
                        "contiguous",count>0&&(((Number)maximum).longValue()-((Number)counts.get("minimum")).longValue())/duration+1==count));
                }
                var runtime=rows(db,"SELECT identity FROM business_runtime_binding WHERE singleton=1");
                var progress=cursors.stream().map(c->GoldCanonical.list(c.get("stream"),c.get("sequence"),c.get("digest"),c.get("settled_ordinal"),c.get("pending_digest"))).toList();
                GoldReadLimits.deadline(deadline);
                return GoldProjectionService.object("run_key",runKey,"run",json(runs.getFirst().get("identity")),
                    "schedule",schedule,"participants",rawSchedule.path("participants"),"observed",observed,
                    "durations",durations,"progress",progress,"runtime",runtime.isEmpty()?null:json(runtime.getFirst().get("identity")));
            }
        }catch(SQLException e){
            if(e.getErrorCode()==5||e.getErrorCode()==6)throw new GoldServingFailure(503,"GOLD_AUTHORITY_LOCKED");
            throw GoldCanonical.integrity();
        }catch(java.io.IOException e){throw unavailable();}
    }
    static tools.jackson.databind.JsonNode json(Object raw){
        return raw instanceof byte[] b?GoldCanonical.parse(b):GoldCanonical.parse(raw.toString());
    }
    private static long longOrZero(Object value){return value==null?0:((Number)value).longValue();}
    private static List<Map<String,Object>> rows(Connection db,String sql,Object... args) throws SQLException {
        try(var s=db.prepareStatement(sql)) {
            s.setQueryTimeout(2);
            for(int i=0;i<args.length;i++) s.setObject(i+1,args[i]);
            try(var r=s.executeQuery()) {
                var result=new ArrayList<Map<String,Object>>();
                while(r.next()) {
                    if(result.size()>=4096) throw new GoldServingFailure(422,"QUERY_BUDGET_EXCEEDED");
                    var row=new LinkedHashMap<String,Object>();
                    for(int c=1;c<=r.getMetaData().getColumnCount();c++) row.put(r.getMetaData().getColumnLabel(c),r.getObject(c));
                    result.add(row);
                }
                return result;
            }
        }
    }
    private static GoldServingFailure unavailable() { return new GoldServingFailure(503,"GOLD_AUTHORITY_UNAVAILABLE"); }
}
