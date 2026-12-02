package com.traffic.server.analytics.serving.direct;

import org.junit.jupiter.api.Test;
import tools.jackson.databind.*;
import tools.jackson.core.type.TypeReference;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;

class GoldProjectionQualityTest {
    @Test void nullUnqualifiedInactiveMissingWaitingReprocessingAndEmptyMatchPython() throws Exception {
        var json=new ObjectMapper();var projection=new GoldProjectionService();JsonNode cases;
        try(var in=getClass().getResourceAsStream("/gold-reader/retained-quality.json")){cases=json.readTree(in);}
        assertEquals(12,cases.size());
        for(var c:cases){
            var windows=new ArrayList<GoldProjectionService.Window>();
            for(var w:c.path("windows")){
                GoldPublication p=null;
                if(w.path("lineage").isObject())p=new GoldPublication(json.convertValue(w.path("lineage"),
                    new TypeReference<LinkedHashMap<String,Object>>(){}),new byte[0],new byte[0]);
                var rows=new ArrayList<JsonNode>();w.path("rows").forEach(rows::add);
                windows.add(new GoldProjectionService.Window(w.path("start").asLong(),w.path("duration").asInt(),
                    w.path("state").asText(),w.path("reason").isMissingNode()?null:w.path("reason").asText(),p,rows,w.path("slot_states")));
            }
            var s=c.path("selector");
            var selector=new GoldSelector.Resolved(s.path("run_key").asText(),s.path("duration").asInt(),s.path("selected_start").asLong(),
                s.path("from_sec").asLong(),s.path("to_sec").asLong(),s.path("mode").asText());
            String label=c.path("name").asText()+"/"+selector.duration();
            parity(c.path("overview"),projection.overview(c.path("runKey").asText(),c.path("run"),c.path("summary"),c.path("pressure"),selector,windows),label+"/overview");
            parity(c.path("detail"),projection.detail(c.path("runKey").asText(),c.path("run"),c.path("summary"),c.path("pressure"),selector,windows,"A"),label+"/detail");
            parity(c.path("empty"),projection.empty(c.path("runKey").asText(),c.path("run"),c.path("summary"),c.path("pressure"),selector.duration(),"HISTORICAL",null),label+"/empty");
            parity(c.path("emptyDetail"),projection.empty(c.path("runKey").asText(),c.path("run"),c.path("summary"),c.path("pressure"),selector.duration(),"HISTORICAL","A"),label+"/emptyDetail");
        }
    }
    private static void parity(JsonNode expected,Object actual,String label){
        var node=GoldCanonical.parse(GoldCanonical.bytes(actual));
        compare(expected,node,label);
    }
    private static void compare(JsonNode expected,JsonNode actual,String path){
        if(GoldCanonical.hash(expected).equals(GoldCanonical.hash(actual)))return;
        if(expected.isObject()&&actual.isObject()){
            assertEquals(expected.propertyNames(),actual.propertyNames(),path);
            for(var field:expected.properties())compare(field.getValue(),actual.path(field.getKey()),path+"/"+field.getKey());
        }else if(expected.isArray()&&actual.isArray()){
            assertEquals(expected.size(),actual.size(),path);
            for(int i=0;i<expected.size();i++)compare(expected.path(i),actual.path(i),path+"/"+i);
        }else assertEquals(expected,actual,path);
    }
}
