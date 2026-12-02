package com.traffic.server.analytics.serving.direct;

import java.sql.*;
import java.util.*;

public final class GoldAuthoritySchema {
    private static final Set<String> REQUIRED=Set.of("core_run","core_binding","core_work","core_window",
        "business_scope","business_result","business_publication","business_obligation",
        "business_runtime_binding","business_metadata_cursor","business_observation_schedule","business_hold");
    public void verify(Connection connection) throws SQLException {
        int version;
        try(var s=connection.createStatement(); var r=s.executeQuery("PRAGMA user_version")) {
            if(!r.next() || (r.getInt(1)!=2 && r.getInt(1)!=3)) throw GoldCanonical.integrity();
            version=r.getInt(1);
        }
        var found=new HashSet<String>();
        try(var s=connection.createStatement();var r=s.executeQuery("SELECT name FROM sqlite_master WHERE type='table'")) {
            while(r.next()) found.add(r.getString(1));
        }
        if(!found.containsAll(REQUIRED)) throw GoldCanonical.integrity();
        if(version==3) {
            var columns=new HashSet<String>();
            try(var s=connection.createStatement();var r=s.executeQuery("PRAGMA table_info(business_obligation)")){
                while(r.next())columns.add(r.getString("name"));
            }
            if(!columns.containsAll(Set.of("identity_version","computation_version","sealed_input_hash","pressure_compute_mode")))
                throw GoldCanonical.integrity();
        }
        try(var s=connection.createStatement();var r=s.executeQuery("PRAGMA foreign_key_check")) {
            if(r.next()) throw GoldCanonical.integrity();
        }
    }
}
