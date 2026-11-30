package com.traffic.server.analytics.serving;

import jakarta.servlet.http.HttpServletRequest;
import org.springframework.core.annotation.Order;
import org.springframework.http.ResponseEntity;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;
import java.util.Map;

@RestControllerAdvice(assignableTypes=GoldServingController.class)
@Order(-100)
public class GoldServingAdvice {
    @ExceptionHandler(GoldServingFailure.class)
    public ResponseEntity<?> failure(GoldServingFailure error,HttpServletRequest request) {
        String requestId=GoldServingController.requestId(request);
        boolean retryable=SetHolder.RETRY.contains(error.status());
        var body=new ErrorBody(error.status(),null,"Gold serving request failed.",
                new ErrorDetail(error.code(),requestId,retryable,Map.of()));
        var builder=ResponseEntity.status(error.status()).header("X-Request-Id",requestId).header("Cache-Control","no-store");
        if (error.status()==429 || error.status()==503) builder.header("Retry-After",error.status()==429 ? "1" : "2");
        return builder.body(body);
    }
    private static class SetHolder { static final java.util.Set<Integer> RETRY=java.util.Set.of(409,429,503,504); }
    public record ErrorDetail(String code,String requestId,boolean retryable,Map<String,Object> details) {}
    public record ErrorBody(int status,Object data,String message,ErrorDetail error) {}
}
