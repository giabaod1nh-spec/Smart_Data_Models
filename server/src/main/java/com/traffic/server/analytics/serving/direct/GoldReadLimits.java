package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;

public final class GoldReadLimits {
    public static final int RESULT_BYTES=32768, MANIFEST_BYTES=32768, EXPECTED_ROWS=23, INSPECTION_ROWS=47;
    public static final int PAGE_BYTES=512*1024, SESSION_BYTES=8*1024*1024, WINDOWS=120;
    private GoldReadLimits() {}
    public static void deadline(long nanos) {
        if (Thread.currentThread().isInterrupted() || System.nanoTime() >= nanos)
            throw new GoldServingFailure(504,"QUERY_TIMEOUT");
    }
    public static void memoryFloor(){
        var os=java.lang.management.ManagementFactory.getOperatingSystemMXBean();
        if(os instanceof com.sun.management.OperatingSystemMXBean physical&&physical.getFreeMemorySize()<1024L*1024*1024)
            throw new GoldServingFailure(429,"GOLD_SERVING_BUSY");
    }
    public static void startupMemoryReserve(){
        var os=java.lang.management.ManagementFactory.getOperatingSystemMXBean();
        if(os instanceof com.sun.management.OperatingSystemMXBean physical&&physical.getFreeMemorySize()<2_500_000_000L)
            throw new IllegalStateException("Gold serving startup requires 2.5 GB available-memory reserve");
    }
}
