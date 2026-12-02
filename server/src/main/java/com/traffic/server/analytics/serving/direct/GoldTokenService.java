package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import javax.crypto.Mac;
import javax.crypto.spec.SecretKeySpec;
import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import tools.jackson.databind.JsonNode;

public final class GoldTokenService {
    private final byte[] secret;
    public GoldTokenService(String secret) {
        if(secret==null||secret.isBlank()||secret.getBytes(StandardCharsets.UTF_8).length<32
                ||secret.chars().anyMatch(Character::isISOControl))
            throw new IllegalArgumentException("GOLD_SERVING_CURSOR_SIGNING_SECRET requires at least 32 UTF-8 bytes");
        this.secret=secret.getBytes(StandardCharsets.UTF_8);
    }
    private byte[] mac(byte[] bytes) {
        try {
            var hmac=Mac.getInstance("HmacSHA256");
            hmac.init(new SecretKeySpec(secret,"HmacSHA256"));
            return hmac.doFinal(bytes);
        } catch(Exception e) { throw new IllegalStateException(e); }
    }
    public String fingerprintToken(String scope,String fingerprint) {
        return HexFormat.of().formatHex(mac(GoldCanonical.bytes(GoldCanonical.list(scope,fingerprint))));
    }
    public String sign(Object fields) {
        var encoder=Base64.getUrlEncoder().withoutPadding();
        String body=encoder.encodeToString(GoldCanonical.bytes(fields));
        String token=body+"."+encoder.encodeToString(mac(body.getBytes(StandardCharsets.US_ASCII)));
        if(token.length()>2048) throw invalid();
        return token;
    }
    public JsonNode verify(String token) {
        if(token==null||!token.matches("[A-Za-z0-9_.-]{1,2048}")) throw invalid();
        String[] parts=token.split("\\.",-1);
        if(parts.length!=2) throw invalid();
        try {
            var decoder=Base64.getUrlDecoder();
            byte[] signature=decoder.decode(parts[1]);
            if(!MessageDigest.isEqual(signature,mac(parts[0].getBytes(StandardCharsets.US_ASCII)))) throw invalid();
            var fields=GoldCanonical.parse(decoder.decode(parts[0]));
            if(!fields.isObject()) throw invalid();
            return fields;
        } catch(IllegalArgumentException | GoldServingFailure e) { throw invalid(); }
    }
    static GoldServingFailure invalid() { return new GoldServingFailure(400,"INVALID_CURSOR"); }
}
