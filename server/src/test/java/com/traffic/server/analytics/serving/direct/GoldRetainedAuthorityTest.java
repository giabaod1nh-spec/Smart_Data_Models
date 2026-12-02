package com.traffic.server.analytics.serving.direct;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfSystemProperty;
import tools.jackson.databind.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import static org.junit.jupiter.api.Assertions.*;

/** Explicit opt-in read-only access to the retained writer-owned authority; never copies it. */
@EnabledIfSystemProperty(named="gold.retained.registry",matches=".+")
class GoldRetainedAuthorityTest {
    @Test void metadataAndPublicationIdentitiesMatchAcceptedPythonAuthority() throws Exception {
        var registry=new GoldRunRegistry(Path.of(System.getProperty("gold.retained.registry")));
        var entry=registry.entries().iterator().next();
        var authority=new GoldAuthorityReader(entry.checkpoint());
        JsonNode cases;
        try(var in=getClass().getResourceAsStream("/gold-reader/retained-projections.json")){
            cases=new ObjectMapper().readTree(in);
        }
        for(var c:cases){
            long deadline=System.nanoTime()+8_000_000_000L;
            var metadata=authority.metadata(entry.key(),deadline);
            assertEquals(new String(GoldCanonical.bytes(c.path("snapshot")),StandardCharsets.UTF_8),
                new String(GoldCanonical.bytes(metadata),StandardCharsets.UTF_8));
            var selector=c.path("selector");
            var snapshot=authority.snapshot(entry.key(),selector.path("duration").asInt(),
                selector.path("from_sec").asLong(),selector.path("to_sec").asLong(),deadline);
            assertEquals(c.path("publications").size(),snapshot.publications().size());
            for(var p:snapshot.publications())assertEquals(23,new GoldManifestVerifier().expected("live",p).size());
        }
    }
}
