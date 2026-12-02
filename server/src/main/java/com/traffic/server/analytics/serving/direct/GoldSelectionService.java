package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import java.util.*;

/** SQLite → physical rows → SQLite. No transaction spans network I/O. */
public final class GoldSelectionService {
    @FunctionalInterface public interface PhysicalRead {
        List<GoldPhysicalRow> read(String resultId,long deadline);
    }
    public record VerifiedSelection(GoldAuthorityReader.Snapshot snapshot,Map<String,List<GoldPhysicalRow>> results) {}
    private final GoldAuthorityReader authority;
    private final PhysicalRead physical;
    private final GoldManifestVerifier verifier;
    public GoldSelectionService(GoldAuthorityReader authority,PhysicalRead physical,GoldManifestVerifier verifier) {
        this.authority=authority;this.physical=physical;this.verifier=verifier;
    }
    public VerifiedSelection read(String run,int duration,long from,long to,String condition,long deadline) {
        var starts=new ArrayList<Long>();
        if((duration!=60&&duration!=300)||from<0||to<=from||(to-from)/duration>122)
            throw new GoldServingFailure(400,"INVALID_QUERY");
        for(long start=from;start<to;start+=duration)starts.add(start);
        return read(run,duration,starts,condition,deadline);
    }
    public VerifiedSelection read(GoldSelector.Resolved selector,String condition,long deadline) {
        return read(selector.runKey(),selector.duration(),selector.starts(),condition,deadline);
    }
    private VerifiedSelection read(String run,int duration,List<Long> starts,String condition,long deadline) {
        for(int attempt=0;attempt<2;attempt++) {
            GoldReadLimits.deadline(deadline);
            var before=authority.snapshot(run,duration,starts,deadline);
            if(condition!=null&&!condition.equals(before.fingerprint().value())) throw stale();
            Map<String,List<GoldPhysicalRow>> results=new LinkedHashMap<>();
            GoldServingFailure failure=null;
            try {
                for(var publication:before.publications()) {
                    GoldReadLimits.deadline(deadline);
                    GoldReadLimits.memoryFloor();
                    var rows=physical.read(publication.text("result_id"),deadline);
                    var verified=verifier.verify("live",publication,rows);
                    if(before.schedules().size()!=1)throw GoldCanonical.integrity();
                    verifier.verifyPopulation(publication,verified,GoldAuthorityReader.json(before.schedules().getFirst().get("schedule")));
                    results.put(publication.text("result_id"),verified);
                }
            } catch(GoldServingFailure e) {
                if(e.status()!=502) throw e;
                failure=e;
            }
            var after=authority.snapshot(run,duration,starts,deadline);
            if(!before.fingerprint().equals(after.fingerprint())) {
                if(condition==null&&attempt==0) continue;
                throw stale();
            }
            if(failure!=null) throw failure;
            GoldReadLimits.deadline(deadline);
            return new VerifiedSelection(before,Collections.unmodifiableMap(results));
        }
        throw stale();
    }
    private static GoldServingFailure stale(){return new GoldServingFailure(409,"SELECTION_CHANGED");}
}
