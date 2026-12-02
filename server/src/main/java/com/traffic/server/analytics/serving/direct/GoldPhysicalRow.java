package com.traffic.server.analytics.serving.direct;

public record GoldPhysicalRow(String grain, String key, String hash, byte[] payload) {
    public GoldPhysicalRow { payload=payload.clone(); }
    @Override public byte[] payload() { return payload.clone(); }
}
