package com.traffic.server.analytics.serving;

import org.springframework.http.HttpHeaders;
import org.springframework.http.ResponseEntity;
import org.springframework.util.MultiValueMap;
import org.springframework.web.reactive.function.client.WebClient;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;

import java.time.Duration;
import java.util.Set;

/** A transport boundary only; publication and metric decisions remain in Gold. */
public class GoldServingClient {
    private final WebClient client;
    private final String token;
    private final ObjectMapper mapper = new ObjectMapper();
    private final java.util.concurrent.Semaphore admission = new java.util.concurrent.Semaphore(2);
    private static final Set<String> CODES = Set.of("INVALID_QUERY", "INVALID_RUN_KEY", "INVALID_RANGE", "INVALID_CURSOR",
            "RUN_NOT_FOUND", "WINDOW_NOT_FOUND", "INTERSECTION_NOT_FOUND", "SELECTION_CHANGED", "STALE_CURSOR",
            "REPROCESSING", "SELECTION_EXPIRED", "UNSUPPORTED_DURATION", "RANGE_TOO_LARGE", "RANGE_OUTSIDE_RUN",
            "QUERY_BUDGET_EXCEEDED", "UNSUPPORTED_METRIC", "GOLD_SERVING_BUSY", "GOLD_MANIFEST_INCOMPLETE",
            "GOLD_MANIFEST_DIVERGENT", "GOLD_AUTHORITY_INTEGRITY", "GOLD_AUTHORITY_UNAVAILABLE",
            "GOLD_AUTHORITY_LOCKED", "GOLD_CLICKHOUSE_UNAVAILABLE", "GOLD_SERVING_UNAVAILABLE", "GOLD_NOT_READY",
            "QUERY_TIMEOUT", "GOLD_INTERNAL_ERROR");

    public GoldServingClient(WebClient client, String token) {
        if (token == null || token.length()<32 || token.length()>1024 || token.chars().anyMatch(c -> c<33 || c>126)) {
            throw new IllegalArgumentException("Gold Serving requires an independent internal token of at least 32 bytes");
        }
        this.client = client;
        this.token = token;
    }

    public record Reply(int status, JsonNode data, String etag, String verifiedAt, String retryAfter) {}

    public Reply get(String[] segments, MultiValueMap<String, String> query, String etag, String requestId) {
        if (!admission.tryAcquire()) throw new GoldServingFailure(429,"GOLD_SERVING_BUSY");
        try {
            var request = client.get().uri(builder -> builder.pathSegment("internal", "gold", "v1")
                    .pathSegment(segments).queryParams(query).build())
                    .header(HttpHeaders.AUTHORIZATION, "Bearer " + token)
                    .header("X-Request-Id", requestId);
            if (etag != null && etag.length() <= 256) request.header(HttpHeaders.IF_NONE_MATCH, etag);
            ResponseEntity<String> response = request.exchangeToMono(r -> r.toEntity(String.class))
                    .timeout(Duration.ofSeconds(10)).block();
            if (response == null) throw new GoldServingFailure(502, "GOLD_UPSTREAM_PROTOCOL");
            int status = response.getStatusCode().value();
            if (status == 401 || status == 403) throw new GoldServingFailure(502, "GOLD_UPSTREAM_AUTH_FAILED");
            if (status == 304) {
                String returnedEtag = response.getHeaders().getETag();
                if (etag == null || !etag.equals(returnedEtag) || segments.length != 1 || !segments[0].equals("publication"))
                    throw new GoldServingFailure(502, "GOLD_UPSTREAM_PROTOCOL");
                return new Reply(304, null, returnedEtag, response.getHeaders().getFirst("X-Verified-At"), null);
            }
            JsonNode body = mapper.readTree(response.getBody());
            if (body == null || !body.isObject()) throw new GoldServingFailure(502, "GOLD_UPSTREAM_PROTOCOL");
            if (status == 503 && segments.length == 1 && segments[0].equals("ready")
                    && "gold-serving-v1".equals(body.path("contractVersion").asText())
                    && "NOT_READY".equals(body.path("state").asText()))
            {
                validateShape(segments,body);
                return new Reply(503, body, null, null, "2");
            }
            if (status >= 400) {
                String code = body.path("error").path("code").asText();
                if (!CODES.contains(code)) throw new GoldServingFailure(502, "GOLD_UPSTREAM_PROTOCOL");
                // Do not forward upstream text, paths, SQL, stacks or credentials.
                throw new GoldServingFailure(status, code);
            }
            if (status != 200 || !"gold-serving-v1".equals(body.path("contractVersion").asText()))
                throw new GoldServingFailure(502, "GOLD_UPSTREAM_PROTOCOL");
            validateShape(segments,body);
            return new Reply(200, body, response.getHeaders().getETag(),
                    response.getHeaders().getFirst("X-Verified-At"), response.getHeaders().getFirst("Retry-After"));
        } catch (GoldServingFailure e) {
            throw e;
        } catch (Exception e) {
            Throwable cause = e;
            while (cause != null) {
                if (cause instanceof java.util.concurrent.TimeoutException || cause instanceof java.net.SocketTimeoutException
                        || cause instanceof io.netty.handler.timeout.ReadTimeoutException
                        || cause instanceof io.netty.channel.ConnectTimeoutException)
                    throw new GoldServingFailure(504, "QUERY_TIMEOUT");
                cause = cause.getCause();
            }
            if (e instanceof org.springframework.web.reactive.function.client.WebClientRequestException)
                throw new GoldServingFailure(503, "GOLD_SERVING_UNAVAILABLE");
            throw new GoldServingFailure(502, "GOLD_UPSTREAM_PROTOCOL");
        } finally {
            admission.release();
        }
    }

    private void validateShape(String[] path,JsonNode body) {
        String route=path[0];
        Set<String> fields=switch(route) {
            case "runs" -> path.length==1 ? Set.of("items","nextCursor","registryVersion","requestId","verifiedAt") :
                    Set.of("run","definition","requestId","verifiedAt");
            case "publication" -> Set.of("run","duration","mode","selectionState","selected","analysis","latest",
                    "publicationToken","selectionFence","progress","sourceLifecycle","sourceFinality",
                    "sourceObservedThroughTick","cutoffTick","definition","physicalVerification");
            case "overview" -> Set.of("run","duration","mode","selectionState","selected","selectedOutsideAnalysisRange",
                    "definition","selectionToken","publicationToken","selectionFence","expiresAt","kpis","ranking",
                    "analysis","timeline","heatmap","trends","persistence","quality","contextMarkers","requestId","verifiedAt","latest");
            case "intersections" -> Set.of("run","duration","selected","definition","selectionToken","selectionFence",
                    "intersectionId","directions","selectedDirections","analysis","timeline","trends","context","requestId","verifiedAt");
            case "ready" -> Set.of("state","adapter","authority","clickhouse","entries","legacyMartReadiness",
                    "physicalCoverage","requestId","verifiedAt");
            default -> throw new GoldServingFailure(502,"GOLD_UPSTREAM_PROTOCOL");
        };
        if (fields.stream().anyMatch(name -> !body.has(name))) throw new GoldServingFailure(502,"GOLD_UPSTREAM_PROTOCOL");
        for (String name:Set.of("items","timeline","trends","heatmap","directions","selectedDirections","entries","contextMarkers")) {
            if (fields.contains(name) && !body.path(name).isArray()) throw new GoldServingFailure(502,"GOLD_UPSTREAM_PROTOCOL");
        }
        for (String name:Set.of("run","definition","kpis","ranking","analysis","persistence","quality","context","progress")) {
            if (fields.contains(name) && !body.path(name).isObject()) throw new GoldServingFailure(502,"GOLD_UPSTREAM_PROTOCOL");
        }
    }
}
