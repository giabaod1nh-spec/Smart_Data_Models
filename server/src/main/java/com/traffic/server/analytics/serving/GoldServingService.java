package com.traffic.server.analytics.serving;

import io.micrometer.core.instrument.MeterRegistry;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.stereotype.Service;
import org.springframework.util.MultiValueMap;

/** Application orchestration; all metric/publication semantics stay in Gold. */
@Service
@ConditionalOnProperty(name="app.gold-serving.enabled",havingValue="true",matchIfMissing=false)
public class GoldServingService {
    private final GoldServingClient client;
    private final MeterRegistry metrics;
    public GoldServingService(GoldServingClient client,MeterRegistry metrics) {
        this.client=client;
        this.metrics=metrics;
    }
    public GoldServingClient.Reply read(String[] path,MultiValueMap<String,String> query,String etag,String requestId) {
        long started=System.nanoTime();
        try { return client.get(path,query,etag,requestId); }
        finally {
            String route=java.util.Set.of("runs","overview","publication","intersections","ready").contains(path[0]) ? path[0] : "unknown";
            metrics.timer("gold.serving.upstream","route",route).record(System.nanoTime()-started,
                    java.util.concurrent.TimeUnit.NANOSECONDS);
        }
    }
}
