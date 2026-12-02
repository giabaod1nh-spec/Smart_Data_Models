package com.traffic.server.analytics.serving.direct;

import org.junit.jupiter.api.*;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import tools.jackson.databind.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.springframework.util.LinkedMultiValueMap;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import static org.mockito.ArgumentMatchers.*;

/** Full serving contract on retained SQLite + Python golden physical row fixtures.
 * Physical ClickHouse acceptance is deliberately a separate test.
 */
@EnabledIfSystemProperty(named="gold.retained.registry",matches=".+")
class GoldDirectBackendTest {
    private static final ObjectMapper JSON=new ObjectMapper();
    @Test void timedOutRequestsRetainAdmissionUntilTheUnderlyingWorkEnds() throws Exception {
        var registry=new GoldRunRegistry(Path.of(System.getProperty("gold.retained.registry")));
        var entered=new java.util.concurrent.CountDownLatch(1);
        var release=new java.util.concurrent.CountDownLatch(1);
        var physical=mock(GoldPhysicalGoldReader.class);
        try(var serving=new GoldDirectBackend(registry,"x".repeat(32),entry->{
            entered.countDown();
            try{if(!release.await(8,java.util.concurrent.TimeUnit.SECONDS))throw new IllegalStateException("fixture release missing");}
            catch(InterruptedException e){Thread.currentThread().interrupt();throw new RuntimeException(e);}
            return physical;
        })){
            var q=new LinkedMultiValueMap<String,String>();
            var first=java.util.concurrent.CompletableFuture.supplyAsync(()->assertThrows(
                com.traffic.server.analytics.serving.GoldServingFailure.class,()->serving.read(new String[]{"ready"},q,null,"timeout-one")));
            assertTrue(entered.await(1,java.util.concurrent.TimeUnit.SECONDS));
            var second=java.util.concurrent.CompletableFuture.supplyAsync(()->assertThrows(
                com.traffic.server.analytics.serving.GoldServingFailure.class,()->serving.read(new String[]{"ready"},q,null,"timeout-two")));
            assertEquals(504,first.get(4,java.util.concurrent.TimeUnit.SECONDS).status());
            assertEquals(504,second.get(4,java.util.concurrent.TimeUnit.SECONDS).status());
            assertEquals(429,assertThrows(com.traffic.server.analytics.serving.GoldServingFailure.class,
                ()->serving.read(new String[]{"ready"},q,null,"busy")).status());
            release.countDown();
            long until=System.nanoTime()+2_000_000_000L;boolean recovered=false;
            while(System.nanoTime()<until){
                try{assertEquals(200,serving.read(new String[]{"ready"},q,null,"recovered").status());recovered=true;break;}
                catch(com.traffic.server.analytics.serving.GoldServingFailure e){if(e.status()!=429)throw e;Thread.sleep(20);}
            }
            assertTrue(recovered);
        }finally{release.countDown();}
    }
    @Test void catalogPublicationOverviewDetailAndPagingUseJavaOnly() throws Exception {
        var registry=new GoldRunRegistry(Path.of(System.getProperty("gold.retained.registry")));
        var entry=registry.entries().iterator().next();
        JsonNode fixtures;
        try(var in=getClass().getResourceAsStream("/gold-reader/retained-projections.json")){fixtures=JSON.readTree(in);}
        var physical=mock(GoldPhysicalGoldReader.class);
        var byId=new HashMap<String,List<GoldPhysicalRow>>();
        for(var c:fixtures)for(var p:c.path("publications")){
            Map<String,Object> fields=JSON.convertValue(p,new tools.jackson.core.type.TypeReference<LinkedHashMap<String,Object>>(){});
            fields.remove("payload");fields.remove("row_manifest");
            var publication=new GoldPublication(fields,p.path("payload").asText().getBytes(StandardCharsets.UTF_8),
                p.path("row_manifest").asText().getBytes(StandardCharsets.UTF_8));
            byId.put(publication.text("result_id"),new GoldManifestVerifier().expected("live",publication));
        }
        when(physical.read(anyString(),anyLong())).thenAnswer(invocation->byId.get(invocation.getArgument(0)));
        try(var serving=new GoldDirectBackend(registry,"x".repeat(32),e->physical)){
            var query=new LinkedMultiValueMap<String,String>();
            var catalog=node(serving.read(new String[]{"runs"},query,null,"catalog").data());
            assertEquals(1,catalog.path("items").size());
            assertEquals(fixtures.get(0).path("summary"),catalog.path("items").get(0));
            var detail=node(serving.read(new String[]{"runs",entry.key()},query,null,"run").data());
            assertEquals(fixtures.get(0).path("summary"),detail.path("run"));
            for(var c:fixtures){
                query.clear();query.add("runKey",entry.key());query.add("duration",c.path("selector").path("duration").asText());
                query.add("mode","HISTORICAL");query.add("selectedStartSec",c.path("selector").path("selected_start").asText());query.add("range","FULL_RUN");
                var publication=serving.read(new String[]{"publication"},query,null,"pub");
                assertEquals(200,publication.status());
                assertEquals(304,serving.read(new String[]{"publication"},query,publication.etag(),"pub2").status());
                var overview=node(serving.read(new String[]{"overview"},query,null,"overview").data());
                var pure=(tools.jackson.databind.node.ObjectNode)overview.deepCopy();
                for(String field:List.of("contractVersion","requestId","verifiedAt","selectionToken","publicationToken","selectionFence","expiresAt","analysis","latest"))pure.remove(field);
                assertParity(c.path("overview"),pure,"overview");
                assertEquals("overview",overview.path("requestId").asText());
                var dq=new LinkedMultiValueMap<String,String>();dq.add("selectionToken",overview.path("selectionToken").asText());
                var child=node(serving.read(new String[]{"intersections","A"},dq,null,"detail").data());
                var pureDetail=(tools.jackson.databind.node.ObjectNode)child.deepCopy();
                for(String field:List.of("contractVersion","requestId","verifiedAt","selectionToken","selectionFence","analysis"))pureDetail.remove(field);
                assertParity(c.path("details").path("A"),pureDetail,"detail");
                query.add("pageSize","1");
                var first=node(serving.read(new String[]{"overview"},query,null,"page1").data());
                assertEquals(1,first.path("timeline").size());
                String next=first.path("analysis").path("nextCursor").asText();
                var pq=new LinkedMultiValueMap<String,String>();pq.add("cursor",next);
                var second=node(serving.read(new String[]{"overview"},pq,null,"page2").data());
                assertEquals(1,second.path("analysis").path("pageOffset").asInt());
                assertEquals(c.path("selector").path("duration").asLong(),second.path("timeline").get(0).path("startSec").asLong());
            }
        }
    }
    private static JsonNode node(Object value){return GoldCanonical.parse(GoldCanonical.bytes(value));}
    private static void assertParity(JsonNode expected,JsonNode actual,String path){
        if(GoldCanonical.hash(expected).equals(GoldCanonical.hash(actual)))return;
        if(expected.isObject()&&actual.isObject()){
            assertEquals(expected.propertyNames(),actual.propertyNames(),path+" keys");
            for(var field:expected.properties())assertParity(field.getValue(),actual.path(field.getKey()),path+"/"+field.getKey());
        }else if(expected.isArray()&&actual.isArray()){
            assertEquals(expected.size(),actual.size(),path+" length");
            for(int i=0;i<expected.size();i++)assertParity(expected.path(i),actual.path(i),path+"/"+i);
        }else assertEquals(expected,actual,path);
    }
}
