package com.traffic.server.service;

import com.traffic.server.payload.ProjectorCurrentRunResponse;
import java.net.URI;
import java.net.URLEncoder;
import java.nio.charset.StandardCharsets;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.web.client.RestClient;
import org.springframework.web.client.RestClientException;

@Service
public class ProjectorClient {

    private final RestClient restClient;
    private final String baseUrl;

    public ProjectorClient(
            RestClient.Builder builder,
            @Value("${projector.base-url:http://localhost:8094}") String baseUrl) {
        this.baseUrl = baseUrl.replaceAll("/+$", "");
        var transport = new org.springframework.http.client.SimpleClientHttpRequestFactory();
        transport.setConnectTimeout(2000);
        transport.setReadTimeout(3000);
        this.restClient = builder.requestFactory(transport).build();
    }

    public sealed interface CurrentRunResult {
        record Ok(ProjectorCurrentRunResponse body) implements CurrentRunResult {}
        record Idle() implements CurrentRunResult {}
        record Unavailable() implements CurrentRunResult {}
    }

    public CurrentRunResult fetchCurrentRun() {
        return fetchCurrentRun(null);
    }

    public CurrentRunResult fetchCurrentRun(String intersectionId) {
        try {
            // The query is already encoded. Use the URI overload so RestClient
            // does not escape '%' again and send the wrong intersection ID.
            URI uri = URI.create(baseUrl + "/current-run" + (intersectionId == null ? "" :
                    "?intersectionId=" + URLEncoder.encode(intersectionId, StandardCharsets.UTF_8)));
            return restClient.get()
                    .uri(uri)
                    .exchange((request, response) -> {
                        if (response.getStatusCode() == HttpStatus.NO_CONTENT) {
                            return new CurrentRunResult.Idle();
                        }
                        if (response.getStatusCode() == HttpStatus.SERVICE_UNAVAILABLE) {
                            return new CurrentRunResult.Unavailable();
                        }
                        if (response.getStatusCode().is2xxSuccessful()) {
                            ProjectorCurrentRunResponse body =
                                    response.bodyTo(ProjectorCurrentRunResponse.class);
                            if (body != null) {
                                return new CurrentRunResult.Ok(body);
                            }
                        }
                        return new CurrentRunResult.Unavailable();
                    });
        } catch (RestClientException ex) {
            return new CurrentRunResult.Unavailable();
        }
    }
}
