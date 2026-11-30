package com.traffic.server.analytics.serving;

import com.traffic.server.payload.ApiResponse;
import jakarta.servlet.http.HttpServletRequest;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.http.ResponseEntity;
import org.springframework.util.MultiValueMap;
import org.springframework.web.bind.annotation.*;

import java.util.Set;
import java.util.UUID;

@RestController
@RequestMapping("/api/analytics/v1")
@ConditionalOnProperty(name = "app.gold-serving.enabled", havingValue = "true", matchIfMissing = false)
public class GoldServingController {
    private final GoldServingService service;
    private final tools.jackson.databind.ObjectMapper mapper;
    public GoldServingController(GoldServingService service, tools.jackson.databind.ObjectMapper mapper) {
        this.service = service;
        this.mapper = mapper;
    }

    @GetMapping("/runs")
    public ResponseEntity<?> runs(@RequestParam MultiValueMap<String,String> query, HttpServletRequest request) {
        validate(query, Set.of("limit","cursor"));
        return forward(new String[]{"runs"},query,request);
    }
    @GetMapping("/runs/{key}")
    public ResponseEntity<?> run(@PathVariable String key, @RequestParam MultiValueMap<String,String> query, HttpServletRequest request) {
        validate(query,Set.of());
        if (!key.matches("[0-9a-f]{64}")) throw new GoldServingFailure(400,"INVALID_RUN_KEY");
        return forward(new String[]{"runs",key},query,request);
    }
    @GetMapping({"/overview","/publication"})
    public ResponseEntity<?> selection(@RequestParam MultiValueMap<String,String> query, HttpServletRequest request) {
        boolean metadata=request.getRequestURI().endsWith("/publication");
        validate(query,metadata ? Set.of("runKey","duration","mode","selectedStartSec","range","fromSec","toSec") :
                Set.of("runKey","duration","mode","selectedStartSec","range","fromSec","toSec","pageSize","publicationToken","cursor"));
        return forward(new String[]{metadata ? "publication" : "overview"},query,request);
    }
    @GetMapping("/intersections/{intersectionId}")
    public ResponseEntity<?> detail(@PathVariable String intersectionId,@RequestParam MultiValueMap<String,String> query,HttpServletRequest request) {
        validate(query,Set.of("selectionToken","cursor"));
        if (intersectionId.length()>256 || !query.containsKey("selectionToken")) throw new GoldServingFailure(400,"INVALID_QUERY");
        return forward(new String[]{"intersections",intersectionId},query,request);
    }
    @GetMapping("/readiness")
    public ResponseEntity<?> readiness(@RequestParam MultiValueMap<String,String> query,HttpServletRequest request) {
        validate(query,Set.of());
        return forward(new String[]{"ready"},query,request);
    }

    private void validate(MultiValueMap<String,String> query,Set<String> allowed) {
        query.forEach((key,values) -> {
            if (!allowed.contains(key) || values.size()!=1 || values.getFirst().length()>2048)
                throw new GoldServingFailure(400,"INVALID_QUERY");
        });
    }

    private ResponseEntity<?> forward(String[] segments,MultiValueMap<String,String> query,HttpServletRequest request) {
        String requestId = requestId(request);
            GoldServingClient.Reply reply=service.read(segments,query,request.getHeader("If-None-Match"),requestId);
            var builder=ResponseEntity.status(reply.status()).header("X-Request-Id",requestId).header("Cache-Control","no-store");
            if (reply.etag()!=null) builder.header("ETag",reply.etag());
            if (reply.verifiedAt()!=null) builder.header("X-Verified-At",reply.verifiedAt());
            if (reply.status()==304) return builder.build();
            if (reply.retryAfter()!=null) builder.header("Retry-After",reply.retryAfter());
            Object envelope=reply.status()==200 ? ApiResponse.success(reply.data()) :
                    new ApiResponse<>(reply.status(),reply.data(),"Gold serving is not ready.");
            byte[] encoded;
            try { encoded=mapper.writeValueAsBytes(envelope); }
            catch (Exception e) { throw new GoldServingFailure(502,"GOLD_UPSTREAM_PROTOCOL"); }
            if (encoded.length>512*1024) throw new GoldServingFailure(422,"QUERY_BUDGET_EXCEEDED");
            return builder.contentType(org.springframework.http.MediaType.APPLICATION_JSON).body(encoded);
    }

    static String requestId(HttpServletRequest request) {
        if (request.getAttribute("gold.requestId") instanceof String existing) return existing;
        String value=request.getHeader("X-Request-Id");
        return value!=null && value.matches("[A-Za-z0-9_.-]{1,64}") ? value : UUID.randomUUID().toString();
    }
}
