package com.traffic.server.analytics.serving.direct;

import java.sql.*;
import java.util.*;
import java.nio.charset.StandardCharsets;

/** Read-only port of applied_window_coverage. It classifies evidence, never computes KPIs. */
final class GoldCoverage {
    static String classify(Connection db,String run,long start,int duration,Map<String,Object> schedule,
            List<Map<String,Object>> cursors) throws SQLException {
        var cursor=cursors.stream().filter(c->"SCHEDULE".equals(c.get("stream"))).findFirst().orElse(null);
        if(schedule==null||cursor==null)return "UNSUPPORTED_SCHEDULE";
        long begin=start*1_000_000L,end=(start+duration)*1_000_000L;
        Long started=n(schedule.get("start_tick")),cutoff=n(schedule.get("cutoff"));
        if(started==null)return cutoff!=null?"OUTSIDE_RUN":"WAITING";
        if(end<=started||cutoff!=null&&begin>=cutoff)return "OUTSIDE_RUN";
        if(begin<started)return "PARTIAL_BOUNDARY";
        if(cutoff!=null&&end>cutoff)return "TERMINAL_PARTIAL";
        var document=GoldAuthorityReader.json(schedule.get("schedule"));
        long firstTick=document.path("firstTick").asLong(),period=document.path("periodTicks").asLong();
        if(period<=0)throw GoldCanonical.integrity();
        long first=Math.max(0,ceilDiv(begin-firstTick,period)),stop=Math.max(0,ceilDiv(end-firstTick,period));
        if(stop-first<2||stop-first>300)throw new com.traffic.server.analytics.serving.GoldServingFailure(422,"QUERY_BUDGET_EXCEEDED");
        long settled=((Number)cursor.get("settled_ordinal")).longValue();
        long observed=Math.max(schedule.get("lifecycle_tick")==null?0:n(schedule.get("lifecycle_tick")),
            Math.max(cutoff==null?0:cutoff,settled<0?0:firstTick+settled*period));
        if(stop-1>settled||observed<end)return "WAITING";
        Set<String> suppressions=new HashSet<>();
        try(var s=db.prepareStatement("SELECT event_id FROM core_suppression WHERE run_key=? AND simulation_time>=? AND simulation_time<? LIMIT 3001")){
            s.setString(1,run);s.setLong(2,start);s.setLong(3,start+duration);
            try(var r=s.executeQuery()){while(r.next()){if(suppressions.size()>=3000)throw GoldCanonical.integrity();suppressions.add(r.getString(1));}}
        }
        boolean due=false,conflict=false;
        try(var s=db.prepareStatement("SELECT ordinal,outcome FROM business_observation_slot WHERE run_key=? AND ordinal>=? AND ordinal<? ORDER BY ordinal LIMIT 301")){
            s.setString(1,run);s.setLong(2,first);s.setLong(3,stop);
            try(var r=s.executeQuery()){
                long ordinal=first;
                while(r.next()){
                    if(r.getLong(1)!=ordinal)throw GoldCanonical.integrity();
                    var outcome=GoldAuthorityReader.json(r.getObject(2));
                    var events=outcome.path("events");
                    String kind=outcome.path("outcome").asText();
                    if(Set.of("CAPTURE_FAILED","MISSED_TICK","CLOCK_MISMATCH").contains(kind)&&events.isEmpty()){ordinal++;continue;}
                    var expected=new HashSet<String>();
                    long cycle=document.path("cycleBase").asLong()+ordinal;
                    for(var p:document.path("participants")){
                        String id="1|"+document.path("simulationRunId").asText()+"|"+p.path("intersectionId").asText()+"|"+cycle;
                        expected.add(GoldCanonical.digest(id.getBytes(StandardCharsets.UTF_8)));
                    }
                    var seen=new HashSet<String>();
                    if(!"DELIVERED".equals(kind)||events.size()!=expected.size())throw GoldCanonical.integrity();
                    for(var event:events){
                        String id=event.path("eventId").asText(),disposition=event.path("disposition").asText();
                        if(!expected.contains(id)||!seen.add(id))throw GoldCanonical.integrity();
                        if(disposition.equals("BUNDLE_VALID")&&!suppressions.contains(id))due=true;
                        else if(Set.of("BUNDLE_VALID","CONFLICTED","SUPERSEDED_BY_CONFLICT").contains(disposition))conflict=true;
                        else throw GoldCanonical.integrity();
                    }
                    ordinal++;
                }
                if(ordinal!=stop)throw GoldCanonical.integrity();
            }
        }
        return due?"READY":conflict?"CONFLICTED_WINDOW":"MISSING_WINDOW";
    }
    private static Long n(Object value){return value==null?null:((Number)value).longValue();}
    private static long ceilDiv(long numerator,long denominator){return -Math.floorDiv(-numerator,denominator);}
}
