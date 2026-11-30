package com.traffic.server.analytics.serving;

public class GoldServingFailure extends RuntimeException {
    private final int status;
    private final String code;
    public GoldServingFailure(int status, String code) {
        super("Gold serving request failed.");
        this.status = status;
        this.code = code;
    }
    public int status() { return status; }
    public String code() { return code; }
}
