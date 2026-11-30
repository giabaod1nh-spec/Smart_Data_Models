package com.traffic.server.analytics.serving;

import com.github.tomakehurst.wiremock.WireMockServer;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.springframework.util.LinkedMultiValueMap;
import org.springframework.web.reactive.function.client.WebClient;

import static com.github.tomakehurst.wiremock.client.WireMock.*;
import static com.github.tomakehurst.wiremock.core.WireMockConfiguration.options;
import static org.junit.jupiter.api.Assertions.*;

class GoldServingClientTest {
    private WireMockServer upstream;
    private GoldServingClient client;
    private final String token="fixture-internal-token-"+"a".repeat(32);
    @BeforeEach void start() {
        upstream=new WireMockServer(options().dynamicPort());
        upstream.start();
        client=new GoldServingClient(WebClient.builder().baseUrl(upstream.baseUrl()).build(),token);
    }
    @AfterEach void stop() { upstream.stop(); }

    @Test void delegatesExactRouteAndOnlyInternalAuth() {
        upstream.stubFor(get(urlPathEqualTo("/internal/gold/v1/runs"))
                .willReturn(okJson("{\"contractVersion\":\"gold-serving-v1\",\"items\":[],\"nextCursor\":null,"
                        +"\"registryVersion\":\"fixture\",\"requestId\":\"fixture-request\",\"verifiedAt\":\"2026-11-29T00:00:00Z\"}")));
        var query=new LinkedMultiValueMap<String,String>();
        query.add("limit","10");
        var reply=client.get(new String[]{"runs"},query,null,"fixture-request");
        assertEquals(200,reply.status());
        assertTrue(reply.data().path("items").isArray());
        upstream.verify(getRequestedFor(urlPathEqualTo("/internal/gold/v1/runs"))
                .withQueryParam("limit",equalTo("10"))
                .withHeader("Authorization",equalTo("Bearer "+token))
                .withHeader("X-Request-Id",equalTo("fixture-request"))
                .withoutHeader("Cookie"));
    }

    @Test void preservesAlignmentFieldsForPopulatedAndEmptyOverview() throws Exception {
        var mapper=new tools.jackson.databind.json.JsonMapper();
        for (boolean empty:new boolean[]{false,true}) {
            var body=mapper.createObjectNode();
            body.put("contractVersion","gold-serving-v1");
            for (String key:new String[]{"duration","mode","selectionState","selected","selectedOutsideAnalysisRange",
                    "selectionToken","publicationToken","selectionFence","expiresAt","requestId","verifiedAt","latest"}) body.putNull(key);
            for (String key:new String[]{"run","definition","kpis","ranking","analysis","persistence","quality"}) body.putObject(key);
            for (String key:new String[]{"timeline","heatmap","trends","contextMarkers"}) body.putArray(key);
            var load=body.withObject("/kpis").putObject("observedLoad");
            if (empty) load.putNull("value"); else load.put("value",10);
            load.put("unit","vehicles").put("status",empty?"UNAVAILABLE":"OK");
            load.putObject("delta").put("absoluteUnit","vehicles").putNull("relativePct");
            body.withObject("/kpis").putObject("highPressureCount").putNull("value");
            body.withObject("/persistence").putArray("rows").addObject().put("highShare",50)
                    .putArray("segments").addObject().put("fromSec",0).put("toSec",60)
                    .put("status","OBSERVED_HIGH_WINDOWS").put("leftCensored",true).put("rightCensored",false);
            upstream.stubFor(get(anyUrl()).willReturn(okJson(mapper.writeValueAsString(body))));
            var reply=client.get(new String[]{"overview"},new LinkedMultiValueMap<>(),null,"fixture");
            assertEquals(body,reply.data());
        }
    }

    @Test void internalUnauthorizedDoesNotBecomePublicSessionExpiry() {
        upstream.stubFor(get(anyUrl()).willReturn(aResponse().withStatus(401).withBody("secret upstream text")));
        var error=assertThrows(GoldServingFailure.class,()->client.get(new String[]{"runs"},new LinkedMultiValueMap<>(),null,"id"));
        assertEquals(502,error.status());
        assertEquals("GOLD_UPSTREAM_AUTH_FAILED",error.code());
        assertFalse(error.getMessage().contains("secret"));
    }

    @Test void forwardsConditionalMetadata304() {
        upstream.stubFor(get(anyUrl()).willReturn(aResponse().withStatus(304).withHeader("ETag","\"metadata\"")));
        var reply=client.get(new String[]{"publication"},new LinkedMultiValueMap<>(),"\"metadata\"","id");
        assertEquals(304,reply.status());
        assertNull(reply.data());
    }

    @Test void rejectsMalformedOrWrongVersionResponses() {
        for (String body:new String[]{"<html>failure</html>","{}","{\"contractVersion\":\"other\"}","{\"contractVersion\":\"gold-serving-v1\"}"}) {
            upstream.stubFor(get(anyUrl()).willReturn(ok(body)));
            var error=assertThrows(GoldServingFailure.class,()->client.get(new String[]{"overview"},new LinkedMultiValueMap<>(),null,"id"));
            assertEquals(502,error.status());
        }
    }

    @Test void boundsConcurrentRequestsWithoutUnboundedPendingAcquire() throws Exception {
        var started=new java.util.concurrent.CountDownLatch(2);
        var completion=new java.util.concurrent.CompletableFuture<org.springframework.web.reactive.function.client.ClientResponse>();
        WebClient gated=WebClient.builder().baseUrl("http://127.0.0.1")
                .exchangeFunction(request -> { started.countDown(); return reactor.core.publisher.Mono.fromFuture(completion); }).build();
        var bounded=new GoldServingClient(gated,token);
        var pool=java.util.concurrent.Executors.newFixedThreadPool(2);
        try {
            var first=pool.submit(()->bounded.get(new String[]{"runs"},new LinkedMultiValueMap<>(),null,"one"));
            var second=pool.submit(()->bounded.get(new String[]{"runs"},new LinkedMultiValueMap<>(),null,"two"));
            assertTrue(started.await(2,java.util.concurrent.TimeUnit.SECONDS));
            var error=assertThrows(GoldServingFailure.class,()->bounded.get(new String[]{"runs"},new LinkedMultiValueMap<>(),null,"three"));
            assertEquals(429,error.status());
            completion.complete(org.springframework.web.reactive.function.client.ClientResponse.create(org.springframework.http.HttpStatus.OK)
                    .header("Content-Type","application/json")
                    .body("{\"contractVersion\":\"gold-serving-v1\",\"items\":[],\"nextCursor\":null,\"registryVersion\":\"fixture\","
                            +"\"requestId\":\"fixture\",\"verifiedAt\":\"2026-11-29T00:00:00Z\"}").build());
            assertEquals(200,first.get(2,java.util.concurrent.TimeUnit.SECONDS).status());
            assertEquals(200,second.get(2,java.util.concurrent.TimeUnit.SECONDS).status());
        } finally {
            completion.completeExceptionally(new IllegalStateException("fixture stopped"));
            pool.shutdownNow();
        }
    }
}
