package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.node.ObjectNode;
import java.security.SecureRandom;
import java.time.Clock;
import java.util.*;
import java.util.function.LongSupplier;

public final class GoldSelectionSessionStore {
    private record Item(long until,byte[] payload,String scope,String fingerprint,int pageSize) {}
    public record Session(JsonNode fields,JsonNode value) {}
    private final GoldTokenService tokens;
    private final Clock clock;
    private final LongSupplier monotonic;
    private final String instance=random();
    private final LinkedHashMap<String,Item> items=new LinkedHashMap<>(4,.75f,true);
    public GoldSelectionSessionStore(GoldTokenService tokens) { this(tokens,Clock.systemUTC(),System::nanoTime); }
    public GoldSelectionSessionStore(GoldTokenService tokens,Clock clock,LongSupplier monotonic) {
        this.tokens=tokens;this.clock=clock;this.monotonic=monotonic;
    }
    private static String random() { byte[] b=new byte[16];new SecureRandom().nextBytes(b);return HexFormat.of().formatHex(b); }
    public synchronized String put(Object value,String scope,String fingerprint,int pageSize) {
        if(pageSize<1||pageSize>12) throw new IllegalArgumentException("Invalid page size");
        byte[] encoded=GoldCanonical.bytes(value);
        if(encoded.length>GoldReadLimits.SESSION_BYTES) throw new GoldServingFailure(422,"QUERY_BUDGET_EXCEEDED");
        String sid=random();
        items.put(sid,new Item(monotonic.getAsLong()+60_000_000_000L,encoded,scope,fingerprint,pageSize));
        while(items.size()>2) items.remove(items.keySet().iterator().next());
        return tokens.sign(Map.of("session",sid,"instance",instance,"scope",scope,"fingerprint",fingerprint,
            "pageSize",pageSize,"kind","selection","expires",clock.instant().getEpochSecond()+60));
    }
    public synchronized Session get(String token,String kind) {
        var f=tokens.verify(token);
        var required=new HashSet<>(Set.of("session","instance","scope","fingerprint","pageSize","kind","expires"));
        if(Set.of("page","detail").contains(kind)) required.add("offset");
        if("detail".equals(kind)) required.add("intersection");
        if(!f.propertyNames().equals(required)||!kind.equals(f.path("kind").asText())) throw GoldTokenService.invalid();
        Item item=items.get(f.path("session").asText());
        if(!instance.equals(f.path("instance").asText())||item==null||monotonic.getAsLong()>=item.until) {
            items.remove(f.path("session").asText());
            throw new GoldServingFailure(410,"SELECTION_EXPIRED");
        }
        if(!item.scope.equals(f.path("scope").asText())||!item.fingerprint.equals(f.path("fingerprint").asText())
                ||!f.path("pageSize").isIntegralNumber()||item.pageSize!=f.path("pageSize").asInt()) throw GoldTokenService.invalid();
        if(required.contains("offset")&&(!f.path("offset").isIntegralNumber()||f.path("offset").asLong()<0
                ||f.path("offset").asLong()%item.pageSize!=0)) throw GoldTokenService.invalid();
        return new Session(f,GoldCanonical.parse(item.payload));
    }
    public String pageToken(String selection,int offset,String intersection) {
        var session=get(selection,"selection");
        ObjectNode f=(ObjectNode)session.fields.deepCopy();
        f.put("kind",intersection==null?"page":"detail");f.put("offset",offset);
        if(intersection!=null) f.put("intersection",intersection);
        return tokens.sign(f);
    }
    public synchronized void clear() { items.clear(); }
}
