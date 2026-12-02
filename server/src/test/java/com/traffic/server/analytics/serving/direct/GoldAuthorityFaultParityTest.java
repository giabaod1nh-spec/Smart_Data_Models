package com.traffic.server.analytics.serving.direct;

import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;

class GoldAuthorityFaultParityTest {
    @TempDir Path temp;
    @Test void allPythonGapAndGenerationStatesMatchAtBothDurations() throws Exception {
        JsonNode cases;
        try(var stream=getClass().getResourceAsStream("/gold-reader/authority-cases/cases.json")){cases=new ObjectMapper().readTree(stream);}
        for(var c:cases){
            Path root=Files.createDirectory(temp.resolve("stage-a-gold-"+c.path("database").asText()));
            Path db=root.resolve("checkpoint.sqlite3");
            try(var stream=getClass().getResourceAsStream("/gold-reader/authority-cases/"+c.path("database").asText())){Files.copy(stream,db);}
            Files.write(root.resolve(".stage-a-db-identity"),GoldFileIdentity.markerFor(db));
            var reader=new GoldAuthorityReader(db);
            int duration=c.path("duration").asInt();String key=c.path("runKey").asText();
            var snapshot=reader.snapshot(key,duration,0,duration,System.nanoTime()+8_000_000_000L);
            assertEquals(c.path("published").asInt(),snapshot.publications().size(),c.path("fault").asText());
            for(var w:c.path("states")){
                long start=w.path("start").asLong();
                String actual=snapshot.publications().stream().anyMatch(p->p.number("start")==start)?"PUBLISHED":snapshot.gaps().get(start).state();
                assertEquals(w.path("state").asText(),actual,c.path("database").asText());
                if(!actual.equals("PUBLISHED"))assertEquals(w.path("reason").asText(),snapshot.gaps().get(start).reason());
            }
            var metadata=GoldCanonical.parse(GoldCanonical.bytes(reader.metadata(key,System.nanoTime()+8_000_000_000L)));
            JsonNode d=null;
            for(var candidate:metadata.path("durations"))if(candidate.path("duration").asInt()==duration)d=candidate;
            assertNotNull(d);
            if(c.path("latest").isNull())assertTrue(d.path("latest_start").isNull());
            else {
                assertEquals(c.path("latest").path("start").asLong(),d.path("latest_start").asLong());
                long latest=d.path("latest_start").asLong();
                reader.snapshot(key,duration,List.of(latest),latest,System.nanoTime()+8_000_000_000L);
                assertEquals(409,assertThrows(com.traffic.server.analytics.serving.GoldServingFailure.class,
                    ()->reader.snapshot(key,duration,List.of(0L),latest+duration,System.nanoTime()+8_000_000_000L)).status());
            }
        }
    }
}
