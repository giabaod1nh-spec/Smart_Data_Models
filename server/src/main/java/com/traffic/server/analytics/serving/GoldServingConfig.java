package com.traffic.server.analytics.serving;

import com.clickhouse.jdbc.ClickHouseDataSource;
import com.traffic.server.analytics.serving.direct.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.boot.autoconfigure.condition.ConditionalOnProperty;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import java.nio.file.Path;
import java.util.Properties;

/** In-process Java Gold reader wiring. No HTTP proxy or internal transport token. */
@Configuration
@ConditionalOnProperty(name="app.gold-serving.enabled",havingValue="true",matchIfMissing=false)
public class GoldServingConfig {
    @Bean(destroyMethod="close")
    public GoldDirectBackend goldDirectBackend(
            @Value("${app.gold-serving.registry-file:${GOLD_SERVING_AUTHORITY_REGISTRY:}}") String registryFile,
            @Value("${app.gold-serving.cursor-signing-secret:${GOLD_SERVING_CURSOR_SIGNING_SECRET:}}") String cursorSecret,
            @Value("${app.security.admin.password:}") String adminPassword) {
        if(registryFile.isBlank())throw new IllegalArgumentException("GOLD_SERVING_AUTHORITY_REGISTRY is required");
        GoldReadLimits.startupMemoryReserve();
        if(!adminPassword.isBlank()&&adminPassword.equals(cursorSecret))
            throw new IllegalArgumentException("Gold cursor secret must be independent from authentication");
        return new GoldDirectBackend(new GoldRunRegistry(Path.of(registryFile)),cursorSecret,entry->{
            var target=entry.target();
            String username=System.getenv(target.path("usernameEnv").asText());
            String password=System.getenv(target.path("passwordEnv").asText());
            if(username==null||username.isBlank()||password==null)throw new GoldServingFailure(503,"GOLD_NOT_READY");
            if(password.equals(cursorSecret))throw new GoldServingFailure(503,"GOLD_NOT_READY");
            String host=target.path("host").asText();
            if(host.contains(":"))host="["+host+"]";
            String url="jdbc:clickhouse://"+host+":"+target.path("port").asInt()+"/"+target.path("database").asText()
                +"?ssl="+target.path("secure").asBoolean();
            var properties=new Properties();
            properties.setProperty("user",username);properties.setProperty("password",password);
            properties.setProperty("connection_timeout","500");properties.setProperty("socket_timeout","2000");
            properties.setProperty("readonly","1");properties.setProperty("max_threads","1");
            properties.setProperty("max_execution_time","1");
            try {return new GoldPhysicalGoldReader(new ClickHouseDataSource(url,properties),target.path("database").asText());}
            catch(java.sql.SQLException e){throw new GoldServingFailure(503,"GOLD_CLICKHOUSE_UNAVAILABLE");}
        });
    }
}
