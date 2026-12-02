package com.traffic.server.analytics.serving;

import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Service;
import org.springframework.util.MultiValueMap;
import com.traffic.server.analytics.serving.direct.GoldDirectBackend;

/** Direct Java serving orchestration; Python remains the Gold computation and publication writer. */
@Service
@ConditionalOnProperty(name="app.gold-serving.enabled",havingValue="true",matchIfMissing=false)
public class GoldServingService {
    private final GoldDirectBackend backend;
    private final MeterRegistry metrics;
    public GoldServingService(GoldDirectBackend backend,MeterRegistry metrics) {
        this.backend=backend;
        this.metrics=metrics;
    }
    public GoldDirectBackend.Reply read(String[] path,MultiValueMap<String,String> query,String etag,String requestId) {
        long started=System.nanoTime();
        try { return backend.read(path,query,etag,requestId); }
        finally {
            String route=java.util.Set.of("runs","overview","publication","intersections","ready").contains(path[0]) ? path[0] : "unknown";
            metrics.timer("gold.serving.request","route",route).record(System.nanoTime()-started,
                    java.util.concurrent.TimeUnit.NANOSECONDS);
        }
    }
}
