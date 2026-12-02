package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import org.junit.jupiter.api.*;
import org.springframework.util.LinkedMultiValueMap;
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;
import static org.junit.jupiter.api.Assertions.*;

class GoldSelectorAndSessionFaultTest {
    private LinkedMultiValueMap<String,String> query(String duration){
        var q=new LinkedMultiValueMap<String,String>();q.add("runKey","a".repeat(64));q.add("duration",duration);return q;
    }
    @Test void rejectsOverflowDuplicateUnknownAndMisalignedSelectors(){
        assertEquals("UNSUPPORTED_DURATION",assertThrows(GoldServingFailure.class,()->GoldSelector.parse(query("4294967356"),false)).code());
        var duplicate=query("60");duplicate.add("duration","60");
        assertThrows(GoldServingFailure.class,()->GoldSelector.parse(duplicate,false));
        var unknown=query("60");unknown.add("sql","DROP");
        assertThrows(GoldServingFailure.class,()->GoldSelector.parse(unknown,false));
        var bad=query("60");bad.add("mode","HISTORICAL");bad.add("selectedStartSec","1");
        assertEquals("INVALID_RANGE",assertThrows(GoldServingFailure.class,()->GoldSelector.parse(bad,false)).code());
    }
    @Test void resolvedUnionIncludesSelectedAndPriorOutsideAnalysis(){
        var q=query("60");q.add("mode","HISTORICAL");q.add("selectedStartSec","6000");
        q.add("range","CUSTOM");q.add("fromSec","0");q.add("toSec","120");
        var selector=GoldSelector.parse(q,false).resolve(null,0,6060,0);
        assertEquals(List.of(0L,60L,5940L,6000L),selector.starts());
    }
    @Test void horizonRangeAndNoAnchorSemantics(){
        var q=query("300");
        assertNull(GoldSelector.parse(q,false).resolve(null,0,600,0));
        var custom=query("60");custom.add("range","CUSTOM");custom.add("fromSec","0");custom.add("toSec","7260");
        assertEquals("RANGE_TOO_LARGE",assertThrows(GoldServingFailure.class,
            ()->GoldSelector.parse(custom,false).resolve(null,0,7320,0)).code());
        assertEquals("RANGE_TOO_LARGE",assertThrows(GoldServingFailure.class,
            ()->GoldSelector.parse(custom,false).resolve(0L,0,7320,0)).code());
        var historic=query("60");historic.add("mode","HISTORICAL");historic.add("selectedStartSec","600");
        assertEquals(404,assertThrows(GoldServingFailure.class,()->GoldSelector.parse(historic,false).resolve(null,0,600,0)).status());
    }
    @Test void sessionRejectsIncorrectFieldsAndOffsets(){
        var tokens=new GoldTokenService("x".repeat(32));var store=new GoldSelectionSessionStore(tokens);
        String selection=store.put(Map.of(),"run","fp",12);
        var fields=(tools.jackson.databind.node.ObjectNode)tokens.verify(selection);
        fields.put("extra","wrong");
        assertEquals(400,assertThrows(GoldServingFailure.class,()->store.get(tokens.sign(fields),"selection")).status());
        assertEquals(400,assertThrows(GoldServingFailure.class,()->store.get(store.pageToken(selection,1,null),"page")).status());
        store.clear();
        assertEquals(410,assertThrows(GoldServingFailure.class,()->store.get(selection,"selection")).status());
    }
    @Test void oversizedSessionAndMalformedSignedJsonDoNotLeakIntegrityErrors(){
        var tokens=new GoldTokenService("x".repeat(32));var store=new GoldSelectionSessionStore(tokens);
        assertEquals(422,assertThrows(GoldServingFailure.class,()->store.put(Map.of("blob","x".repeat(8*1024*1024)),"run","fp",12)).status());
        assertEquals(400,assertThrows(GoldServingFailure.class,()->tokens.verify("%%%")).status());
        assertThrows(GoldServingFailure.class,()->GoldCanonical.parse("{\"a\":1,\"a\":2}"));
    }
}
