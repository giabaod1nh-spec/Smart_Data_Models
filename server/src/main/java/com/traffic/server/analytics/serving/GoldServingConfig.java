package com.traffic.server.analytics.serving;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.reactive.ReactorClientHttpConnector;
import org.springframework.web.reactive.function.client.WebClient;
import reactor.netty.http.client.HttpClient;
import reactor.netty.resources.ConnectionProvider;

import java.net.URI;
import java.time.Duration;

@Configuration
@ConditionalOnProperty(name = "app.gold-serving.enabled", havingValue = "true", matchIfMissing = false)
public class GoldServingConfig {
    @Bean(destroyMethod = "dispose")
    public ConnectionProvider goldServingConnections() {
        return ConnectionProvider.builder("gold-serving").maxConnections(2).pendingAcquireMaxCount(1)
                .pendingAcquireTimeout(Duration.ofMillis(100)).build();
    }

    @Bean
    public GoldServingClient goldServingClient(ConnectionProvider goldServingConnections,
            @Value("${app.gold-serving.base-url:http://127.0.0.1:18095}") String baseUrl,
            @Value("${GOLD_SERVING_INTERNAL_TOKEN:}") String token) {
        URI uri = URI.create(baseUrl);
        if (!"http".equals(uri.getScheme()) || !"127.0.0.1".equals(uri.getHost())
                || uri.getUserInfo() != null || uri.getQuery() != null || uri.getFragment() != null
                || (uri.getPath() != null && !uri.getPath().isEmpty()))
            throw new IllegalArgumentException("Gold serving requires the approved loopback HTTP boundary");
        HttpClient transport = HttpClient.create(goldServingConnections)
                .option(io.netty.channel.ChannelOption.CONNECT_TIMEOUT_MILLIS, 500)
                .responseTimeout(Duration.ofSeconds(10));
        WebClient client = WebClient.builder().baseUrl(baseUrl)
                .clientConnector(new ReactorClientHttpConnector(transport))
                .codecs(c -> c.defaultCodecs().maxInMemorySize(512 * 1024)).build();
        return new GoldServingClient(client, token);
    }
}
