package com.traffic.server.analytics.serving.direct;

import tools.jackson.databind.JsonNode;
import tools.jackson.databind.ObjectMapper;
import java.nio.charset.StandardCharsets;
import java.math.BigDecimal;
import java.util.*;

/** Python manifest JSON uses sorted keys with preserved floating-point type, not JCS.
 * This serializer is used only for archive attestation. Durable Gold always uses GoldCanonical.
 * A nonmatching archive fails closed against the operator-pinned manifest digest.
 */
final class GoldArchiveJson {
    private static final ObjectMapper JSON=new ObjectMapper();
    static byte[] bytes(JsonNode value){return encode(value).getBytes(StandardCharsets.UTF_8);}
    private static String encode(JsonNode value){
        if(value.isObject()){
            var keys=new ArrayList<>(value.propertyNames());
            keys.sort((a,b)->{
                var left=a.codePoints().iterator();var right=b.codePoints().iterator();
                while(left.hasNext()&&right.hasNext()){int cmp=Integer.compare(left.nextInt(),right.nextInt());if(cmp!=0)return cmp;}
                return Boolean.compare(left.hasNext(),right.hasNext());
            });
            var parts=new ArrayList<String>();
            for(String key:keys)parts.add(quote(key)+":"+encode(value.path(key)));
            return "{"+String.join(",",parts)+"}";
        }
        if(value.isArray()){
            var parts=new ArrayList<String>();for(var child:value)parts.add(encode(child));
            return "["+String.join(",",parts)+"]";
        }
        if(value.isString())return quote(value.asText());
        if(value.isFloatingPointNumber()){
            double number=value.asDouble();
            if(!Double.isFinite(number))throw GoldCanonical.integrity();
            if(number==0)return Double.doubleToRawLongBits(number)<0?"-0.0":"0.0";
            var decimal=BigDecimal.valueOf(number).stripTrailingZeros();
            double absolute=Math.abs(number);
            if(absolute>=1e-4&&absolute<1e16){
                String fixed=decimal.toPlainString();return fixed.contains(".")?fixed:fixed+".0";
            }
            int exponent=decimal.precision()-decimal.scale()-1;
            String mantissa=decimal.movePointLeft(exponent).toPlainString();
            return mantissa+"e"+(exponent<0?"-":"+")+String.format(Locale.ROOT,"%02d",Math.abs(exponent));
        }
        if(value.isIntegralNumber()||value.isBoolean()||value.isNull())return value.toString();
        throw GoldCanonical.integrity();
    }
    private static String quote(String value){
        try{return JSON.writeValueAsString(value);}catch(Exception e){throw GoldCanonical.integrity();}
    }
}
