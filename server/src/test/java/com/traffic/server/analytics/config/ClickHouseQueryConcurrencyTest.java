package com.traffic.server.analytics.config;

import com.clickhouse.jdbc.ClickHouseDataSource;
import com.clickhouse.jdbc.ClickHouseConnection;
import org.junit.jupiter.api.Test;
import org.springframework.test.util.ReflectionTestUtils;

import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.ResultSetMetaData;
import java.util.ArrayList;
import java.util.concurrent.Executors;
import java.util.concurrent.Future;
import java.util.concurrent.TimeUnit;
import java.util.concurrent.atomic.AtomicInteger;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

class ClickHouseQueryConcurrencyTest {
    @Test void concurrentHttpRequestsShareThreeQuerySlotsAndReleaseThem() throws Exception {
        var props=new AnalyticsProperties(true,false,86400L,
            new AnalyticsProperties.ClickHouse("localhost",8123,"smart_traffic","default","",3000,15000,true),
            new AnalyticsProperties.Definition("v1.0",1,0));
        var executor=new ClickHouseQueryExecutor(props);
        var datasource=mock(ClickHouseDataSource.class);
        ReflectionTestUtils.setField(executor,"dataSource",datasource);
        var active=new AtomicInteger();
        var peak=new AtomicInteger();
        when(datasource.getConnection()).thenAnswer(call->{
            Connection connection=mock(ClickHouseConnection.class);
            var statement=mock(PreparedStatement.class);
            var result=mock(ResultSet.class);
            var metadata=mock(ResultSetMetaData.class);
            when(result.getMetaData()).thenReturn(metadata);
            when(connection.prepareStatement(anyString())).thenReturn(statement);
            when(statement.executeQuery()).thenAnswer(run->{
                int now=active.incrementAndGet();
                peak.accumulateAndGet(now,Math::max);
                try {Thread.sleep(40);} finally {active.decrementAndGet();}
                return result;
            });
            return connection;
        });
        try(var pool=Executors.newFixedThreadPool(12)) {
            var requests=new ArrayList<Future<?>>();
            for(int i=0;i<12;i++) requests.add(pool.submit(()->executor.query("SELECT 1")));
            for(var request:requests) request.get(5,TimeUnit.SECONDS);
        }
        assertEquals(3,peak.get());
        assertEquals(0,active.get());
        assertTrue(executor.query("SELECT 1").isEmpty());
    }
}
