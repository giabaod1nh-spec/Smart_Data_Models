package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import javax.sql.DataSource;
import java.sql.*;
import java.util.*;
import java.util.concurrent.Semaphore;
import java.nio.charset.StandardCharsets;

/** Exact immutable-row reads using a dedicated SELECT-only credential. */
public final class GoldPhysicalGoldReader {
    public static final Set<String> TABLES=Set.of("gold_v1_direction_window","gold_v1_intersection_window","gold_v1_network_window");
    private final DataSource source;
    private final String database;
    private final Semaphore permits=new Semaphore(2);
    public GoldPhysicalGoldReader(DataSource source,String database) {
        if(!database.matches("stage_a_probe_[0-9a-f]{16}")) throw new IllegalArgumentException("Unapproved Gold database");
        this.source=source;this.database=database;
    }
    public List<GoldPhysicalRow> read(String resultId,long deadline) {
        if(!resultId.matches("[0-9a-f]{64}")) throw GoldCanonical.integrity();
        if(!permits.tryAcquire()) throw new GoldServingFailure(429,"GOLD_SERVING_BUSY");
        try(Connection db=source.getConnection()) {
            verifyGrants(db);
            var rows=new ArrayList<GoldPhysicalRow>();
            for(String grain:List.of("direction","intersection","network")) {
                GoldReadLimits.deadline(deadline);
                try(var s=db.prepareStatement("SELECT row_key,row_hash,length(payload_json),"
                        +"if(length(payload_json)<=32768,payload_json,'') FROM "+database+".gold_v1_"+grain
                        +"_window WHERE result_id=? LIMIT ? SETTINGS max_execution_time=1,max_threads=1,readonly=1,"
                        +"max_result_rows=47,max_result_bytes=2097152,result_overflow_mode='throw'")) {
                    s.setString(1,resultId);s.setInt(2,GoldReadLimits.INSPECTION_ROWS-rows.size());s.setQueryTimeout(1);
                    try(var r=s.executeQuery()) {
                        while(r.next()) {
                            String key=r.getString(1),hash=r.getString(2),payload=r.getString(4);
                            if(payload==null)throw divergent();
                            byte[] raw=payload.getBytes(StandardCharsets.UTF_8);
                            if(key==null||hash==null||!key.matches("[0-9a-f]{64}")||!hash.matches("[0-9a-f]{64}")
                                    ||raw.length!=r.getLong(3)||raw.length==0||raw.length>GoldReadLimits.RESULT_BYTES)
                                throw divergent();
                            try { GoldCanonical.verify(raw,hash,GoldReadLimits.RESULT_BYTES); }
                            catch(GoldServingFailure e) { throw divergent(); }
                            rows.add(new GoldPhysicalRow(grain,key,hash,raw));
                        }
                    }
                }
                if(rows.size()>=GoldReadLimits.INSPECTION_ROWS) break;
            }
            return List.copyOf(rows);
        } catch(SQLTimeoutException e) { throw new GoldServingFailure(504,"QUERY_TIMEOUT"); }
        catch(SQLException e) { throw new GoldServingFailure(503,"GOLD_CLICKHOUSE_UNAVAILABLE"); }
        finally { permits.release(); }
    }
    public void readiness(long deadline) {
        if(!permits.tryAcquire())throw new GoldServingFailure(429,"GOLD_SERVING_BUSY");
        try(var db=source.getConnection()){
            verifyGrants(db);
            for(String table:TABLES){
                GoldReadLimits.deadline(deadline);
                try(var s=db.createStatement()){
                    s.setQueryTimeout(1);
                    try(var r=s.executeQuery("SELECT result_id,row_key,row_hash,payload_json FROM "+database+"."+table+" LIMIT 0")){
                        if(r.getMetaData().getColumnCount()!=4)throw notReady();
                        for(int i=1;i<=4;i++)if(!List.of("result_id","row_key","row_hash","payload_json").get(i-1)
                            .equals(r.getMetaData().getColumnLabel(i)))throw notReady();
                        for(int i=1;i<=4;i++)if(!List.of("FixedString(64)","FixedString(64)","FixedString(64)","String").get(i-1)
                            .equals(r.getMetaData().getColumnTypeName(i)))throw notReady();
                    }
                }
            }
        }catch(SQLTimeoutException e){throw new GoldServingFailure(504,"QUERY_TIMEOUT");}
        catch(SQLException e){throw new GoldServingFailure(503,"GOLD_CLICKHOUSE_UNAVAILABLE");}
        finally{permits.release();}
    }
    private void verifyGrants(Connection db) throws SQLException {
        var allowed=new HashSet<String>();
        try(var s=db.createStatement()) {
            s.setQueryTimeout(1);
            try(var r=s.executeQuery("SHOW GRANTS")) {
                int count=0;
                while(r.next()) {
                    if(++count>8) throw notReady();
                    String grant=r.getString(1);
                    if(grant==null||grant.length()>4096||grant.contains("WITH GRANT OPTION")||grant.contains("WITH ADMIN OPTION")) throw notReady();
                    if(grant.matches("GRANT USAGE ON \\*\\.\\* TO .+")) continue;
                    var m=java.util.regex.Pattern.compile("GRANT SELECT ON (.+) TO .+").matcher(grant);
                    if(!m.matches()) throw notReady();
                    for(String scope:m.group(1).split(",")) {
                        String clean=scope.trim().replace("`","").replace("\"","");
                        if(!clean.startsWith(database+".")) throw notReady();
                        String table=clean.substring(database.length()+1);
                        if(!TABLES.contains(table)) throw notReady();
                        allowed.add(table);
                    }
                }
            }
        }
        if(!allowed.equals(TABLES)) throw notReady();
    }
    private static GoldServingFailure notReady(){ return new GoldServingFailure(503,"GOLD_NOT_READY"); }
    private static GoldServingFailure divergent(){ return new GoldServingFailure(502,"GOLD_MANIFEST_DIVERGENT"); }
}
