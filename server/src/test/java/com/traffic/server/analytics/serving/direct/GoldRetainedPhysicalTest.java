package com.traffic.server.analytics.serving.direct;

import com.clickhouse.jdbc.ClickHouseDataSource;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import tools.jackson.databind.*;
import java.nio.file.*;
import java.util.*;
import org.springframework.util.LinkedMultiValueMap;
import static org.junit.jupiter.api.Assertions.*;

@EnabledIfEnvironmentVariable(named="GOLD_JAVA_RETAINED_REGISTRY",matches=".+")
class GoldRetainedPhysicalTest {
    @Test void allCanonicalSourceSqlV2RowsOverviewAndDetailsMatchPythonWithoutFastApi() throws Exception {
        var registry=new GoldRunRegistry(Path.of(System.getenv("GOLD_JAVA_RETAINED_REGISTRY")));
        var entry=registry.entries().iterator().next();
        var t=entry.target();var props=new Properties();
        props.setProperty("user",System.getenv("JAVA_GOLD_READ_USER"));props.setProperty("password",System.getenv("JAVA_GOLD_READ_PASSWORD"));
        props.setProperty("connection_timeout","500");props.setProperty("socket_timeout","2000");
        String port=System.getenv().getOrDefault("GOLD_JAVA_RETAINED_PORT",t.path("port").asText());
        var source=new ClickHouseDataSource("jdbc:clickhouse://"+t.path("host").asText()+":"+port+"/"+t.path("database").asText(),props);
        var physical=new GoldPhysicalGoldReader(source,t.path("database").asText());
        JsonNode cases;
        String expected=System.getenv("GOLD_JAVA_RETAINED_EXPECTED");
        try(var in=expected==null?getClass().getResourceAsStream("/gold-reader/retained-projections.json"):Files.newInputStream(Path.of(expected))){
            cases=new ObjectMapper().readTree(in);
        }
        var authority=new GoldAuthorityReader(entry.checkpoint());int verifiedRows=0;
        for(var c:cases){
            int duration=c.path("selector").path("duration").asInt();
            var verified=new GoldSelectionService(authority,physical::read,new GoldManifestVerifier())
                .read(entry.key(),duration,0,600,null,System.nanoTime()+8_000_000_000L);
            for(var rows:verified.results().values())verifiedRows+=rows.size();
        }
        assertEquals(276,verifiedRows);
        try(var backend=new GoldDirectBackend(registry,"x".repeat(32),e->physical)){
            for(var c:cases){
                var q=new LinkedMultiValueMap<String,String>();
                q.add("runKey",entry.key());q.add("duration",c.path("selector").path("duration").asText());
                q.add("range","FULL_RUN");q.add("mode","HISTORICAL");q.add("selectedStartSec",c.path("selector").path("selected_start").asText());
                var overview=(tools.jackson.databind.node.ObjectNode)GoldCanonical.parse(GoldCanonical.bytes(
                    backend.read(new String[]{"overview"},q,null,"physical").data()));
                String token=overview.path("selectionToken").asText();
                for(String field:List.of("contractVersion","requestId","verifiedAt","selectionToken","publicationToken","selectionFence","expiresAt","analysis","latest"))overview.remove(field);
                assertEquals(GoldCanonical.hash(c.path("overview")),GoldCanonical.hash(overview),"overview "+q.getFirst("duration"));
                for(var p:c.path("summary").path("participants")){
                    String node=p.path("intersectionId").asText();
                    var detailQuery=new LinkedMultiValueMap<String,String>();detailQuery.add("selectionToken",token);
                    var detail=(tools.jackson.databind.node.ObjectNode)GoldCanonical.parse(GoldCanonical.bytes(
                        backend.read(new String[]{"intersections",node},detailQuery,null,"physical-detail").data()));
                    for(String field:List.of("contractVersion","requestId","verifiedAt","selectionToken","selectionFence","analysis"))detail.remove(field);
                    assertEquals(GoldCanonical.hash(c.path("details").path(node)),GoldCanonical.hash(detail),"detail "+node);
                }
            }
        }
    }
}
