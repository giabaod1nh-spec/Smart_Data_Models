package com.traffic.server.analytics.serving;

import jakarta.servlet.FilterChain;
import jakarta.servlet.ServletException;
import jakarta.servlet.http.HttpServletRequest;
import jakarta.servlet.http.HttpServletResponse;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.core.Ordered;
import org.springframework.core.annotation.Order;
import org.springframework.stereotype.Component;
import org.springframework.web.filter.OncePerRequestFilter;
import java.io.IOException;

/** Correlate even security rejections without changing shared authentication. */
@Component
@Order(Ordered.HIGHEST_PRECEDENCE+10)
@ConditionalOnProperty(name="app.gold-serving.enabled",havingValue="true",matchIfMissing=false)
public class GoldServingCorrelationFilter extends OncePerRequestFilter {
    @Override protected boolean shouldNotFilter(HttpServletRequest request) {
        String base=request.getContextPath()+"/api/analytics/v1";
        return !(request.getRequestURI().equals(base) || request.getRequestURI().startsWith(base+"/"));
    }
    @Override protected void doFilterInternal(HttpServletRequest request,HttpServletResponse response,FilterChain chain)
            throws ServletException,IOException {
        String requestId=GoldServingController.requestId(request);
        request.setAttribute("gold.requestId",requestId);
        response.setHeader("X-Request-Id",requestId);
        response.setHeader("Cache-Control","no-store");
        chain.doFilter(request,response);
    }
}
