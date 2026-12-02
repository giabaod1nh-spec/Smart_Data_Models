package com.traffic.server.analytics.serving.direct;

import org.junit.jupiter.api.Test;
import tools.jackson.databind.*;
import tools.jackson.core.type.TypeReference;
import java.nio.charset.StandardCharsets;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;

class GoldProjectionParityTest {
    @Test void allFiveIntersectionDetailsMatchRetainedPython60And300Seconds() throws Exception {
        var mapper=new ObjectMapper();var service=new GoldProjectionService();var verifier=new GoldManifestVerifier();
        JsonNode cases;
        try(var in=getClass().getResourceAsStream("/gold-reader/retained-projections.json")){cases=mapper.readTree(in);}
        for(var c:cases){
            var windows=new ArrayList<GoldProjectionService.Window>();
            for(var p:c.path("publications")){
                Map<String,Object> fields=mapper.convertValue(p,new TypeReference<LinkedHashMap<String,Object>>(){});
                fields.remove("payload");fields.remove("row_manifest");
                var publication=new GoldPublication(fields,p.path("payload").asText().getBytes(StandardCharsets.UTF_8),
                    p.path("row_manifest").asText().getBytes(StandardCharsets.UTF_8));
                var rows=verifier.expected("live",publication).stream().map(r->GoldCanonical.parse(r.payload())).toList();
                var doc=GoldCanonical.parse(publication.payload());
                windows.add(new GoldProjectionService.Window(publication.number("start"),(int)publication.number("duration"),
                    "PUBLISHED",null,publication,rows,doc.path("slot_states")));
            }
            windows.sort(Comparator.comparingLong(GoldProjectionService.Window::start));
            var s=c.path("selector");
            var selector=new GoldSelector.Resolved(s.path("run_key").asText(),s.path("duration").asInt(),
                s.path("selected_start").asLong(),s.path("from_sec").asLong(),s.path("to_sec").asLong(),s.path("mode").asText());
            assertEquals(new String(GoldCanonical.bytes(c.path("overview")),StandardCharsets.UTF_8),
                new String(GoldCanonical.bytes(service.overview(c.path("runKey").asText(),c.path("run"),c.path("summary"),
                    c.path("pressure"),selector,windows)),StandardCharsets.UTF_8),"overview duration="+selector.duration());
            for(var entry:c.path("details").properties()){
                var actual=service.detail(c.path("runKey").asText(),c.path("run"),c.path("summary"),c.path("pressure"),selector,windows,entry.getKey());
                assertEquals(new String(GoldCanonical.bytes(entry.getValue()),StandardCharsets.UTF_8),
                    new String(GoldCanonical.bytes(actual),StandardCharsets.UTF_8),"duration="+selector.duration()+" node="+entry.getKey());
            }
        }
    }
}
