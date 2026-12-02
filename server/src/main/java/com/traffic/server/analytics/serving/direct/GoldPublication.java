package com.traffic.server.analytics.serving.direct;

import java.util.*;

/** A detached SQLite snapshot. No JDBC transaction survives this value. */
public record GoldPublication(Map<String,Object> fields, byte[] payload, byte[] manifest) {
    public GoldPublication {
        fields=Collections.unmodifiableMap(new LinkedHashMap<>(fields));
        payload=payload.clone(); manifest=manifest.clone();
    }
    @Override public byte[] payload() { return payload.clone(); }
    @Override public byte[] manifest() { return manifest.clone(); }
    public String text(String key) { return Objects.toString(fields.get(key),null); }
    public long number(String key) { return ((Number)fields.get(key)).longValue(); }
}
