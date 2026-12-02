package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import org.erdtman.jcs.JsonCanonicalizer;
import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;

/** RFC 8785 bytes are part of the durable Gold contract, independent of HTTP serialization. */
public final class GoldCanonical {
    private static final ObjectMapper JSON = new ObjectMapper(tools.jackson.core.json.JsonFactory.builder()
        .enable(tools.jackson.core.StreamReadFeature.STRICT_DUPLICATE_DETECTION).build());
    private GoldCanonical() {}
    public static byte[] bytes(Object value) {
        try {
            // The library accepts containers at its root; wrapping also supports RFC 8785 scalar values.
            byte[] wrapped=new JsonCanonicalizer("["+JSON.writeValueAsString(value)+"]").getEncodedUTF8();
            return Arrays.copyOfRange(wrapped,1,wrapped.length-1);
        }
        catch (Exception e) { throw integrity(); }
    }
    public static JsonNode parse(byte[] raw) {
        try { return JSON.readTree(raw); } catch (Exception e) { throw integrity(); }
    }
    public static JsonNode parse(String raw) { return parse(raw.getBytes(StandardCharsets.UTF_8)); }
    public static String hash(Object value) { return digest(bytes(value)); }
    public static String digest(byte[] raw) {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(raw)); }
        catch (Exception e) { throw new IllegalStateException(e); }
    }
    public static JsonNode verify(byte[] raw, String hash, int cap) {
        if (raw == null || raw.length == 0 || raw.length > cap) throw integrity();
        var node = parse(raw);
        if (!Arrays.equals(raw, bytes(node)) || !digest(raw).equals(hash)) throw integrity();
        return node;
    }
    public static List<Object> list(Object... values) { return Arrays.asList(values); }
    public static GoldServingFailure integrity() { return new GoldServingFailure(502,"GOLD_AUTHORITY_INTEGRITY"); }
}
