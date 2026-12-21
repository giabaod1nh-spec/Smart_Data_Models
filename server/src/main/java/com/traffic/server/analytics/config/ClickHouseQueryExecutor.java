package com.traffic.server.analytics.config;

import com.clickhouse.jdbc.ClickHouseDataSource;
import com.clickhouse.client.http.config.ClickHouseHttpOption;
import com.clickhouse.client.http.config.HttpConnectionProvider;
import com.traffic.server.analytics.exception.AnalyticsQueryTimeoutException;
import com.traffic.server.analytics.exception.AnalyticsUnavailableException;

import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.sql.ResultSetMetaData;
import java.sql.SQLException;
import java.sql.SQLTimeoutException;
import java.util.ArrayList;
import java.util.LinkedHashMap;
import java.util.List;
import java.util.Map;
import java.util.function.Function;
import java.util.concurrent.Semaphore;
import java.util.concurrent.TimeUnit;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;

/** Parameterized read-only ClickHouse query executor (BS-2). */
public class ClickHouseQueryExecutor {

    private static final Logger log = LoggerFactory.getLogger(ClickHouseQueryExecutor.class);

    private final AnalyticsProperties properties;
    private volatile ClickHouseDataSource dataSource;
    // Leave query capacity for Raw, Bronze, Silver and Gold in the shared server.
    private final Semaphore querySlots = new Semaphore(3, true);

    public ClickHouseQueryExecutor(AnalyticsProperties properties) {
        this.properties = properties;
    }

    public boolean ping() {
        try {
            scalar("SELECT 1");
            return true;
        } catch (RuntimeException e) {
            log.warn("ClickHouse ping failed: {}", e.getMessage());
            return false;
        }
    }

    public long scalar(String sql, Object... params) {
        List<Map<String, Object>> rows = query(sql, params);
        if (rows.isEmpty() || rows.getFirst().isEmpty()) {
            return 0L;
        }
        Object v = rows.getFirst().values().iterator().next();
        if (v instanceof Number n) {
            return n.longValue();
        }
        return Long.parseLong(String.valueOf(v));
    }

    public List<Map<String, Object>> query(String sql, Object... params) {
        boolean acquired = false;
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(properties.clickhouse().queryTimeoutMs());
        try {
            acquired = querySlots.tryAcquire(properties.clickhouse().queryTimeoutMs(), TimeUnit.MILLISECONDS);
            if (!acquired) throw new AnalyticsQueryTimeoutException("ClickHouse query capacity wait timed out");
            try (Connection conn = dataSource().getConnection();
                 PreparedStatement ps = conn.prepareStatement(sql)) {
                long remaining = deadline - System.nanoTime();
                if (remaining <= 0) throw new AnalyticsQueryTimeoutException("ClickHouse query deadline exceeded");
                ps.setQueryTimeout((int)Math.max(1, TimeUnit.NANOSECONDS.toSeconds(remaining)));
                bind(ps, params);
                try (ResultSet rs = ps.executeQuery()) {
                    return mapRows(rs);
                }
            }
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new AnalyticsUnavailableException("ClickHouse query interrupted while waiting for capacity");
        } catch (SQLTimeoutException e) {
            throw new AnalyticsQueryTimeoutException("ClickHouse query timed out");
        } catch (SQLException e) {
            throw new AnalyticsUnavailableException("ClickHouse query failed: " + e.getMessage());
        } finally {
            if (acquired) querySlots.release();
        }
    }

    public <T> List<T> queryMapped(String sql, Function<Map<String, Object>, T> mapper, Object... params) {
        return query(sql, params).stream().map(mapper).toList();
    }

    private ClickHouseDataSource dataSource() {
        if (dataSource == null) {
            synchronized (this) {
                if (dataSource == null) {
                    dataSource = createDataSource();
                }
            }
        }
        return dataSource;
    }

    private ClickHouseDataSource createDataSource() {
        AnalyticsProperties.ClickHouse ch = properties.clickhouse();
        String url = String.format(
                "jdbc:clickhouse://%s:%d/%s?ssl=false",
                ch.host(), ch.port(), ch.database());
        java.util.Properties props = new java.util.Properties();
        props.setProperty("user", ch.user());
        props.setProperty("password", ch.password());
        props.setProperty("socket_timeout", String.valueOf(ch.queryTimeoutMs()));
        props.setProperty("connection_timeout", String.valueOf(ch.connectTimeoutMs()));
        // Use the driver's supported JDK transport. Apache HttpClient is optional
        // and is absent from this application's unshaded runtime classpath.
        props.setProperty(ClickHouseHttpOption.CONNECTION_PROVIDER.getKey(),
                HttpConnectionProvider.HTTP_URL_CONNECTION.name());
        try {
            return new ClickHouseDataSource(url, props);
        } catch (SQLException e) {
            throw new AnalyticsUnavailableException("ClickHouse datasource init failed: " + e.getMessage());
        }
    }

    private static void bind(PreparedStatement ps, Object[] params) throws SQLException {
        for (int i = 0; i < params.length; i++) {
            ps.setObject(i + 1, params[i]);
        }
    }

    private static List<Map<String, Object>> mapRows(ResultSet rs) throws SQLException {
        ResultSetMetaData meta = rs.getMetaData();
        int cols = meta.getColumnCount();
        List<Map<String, Object>> out = new ArrayList<>();
        while (rs.next()) {
            Map<String, Object> row = new LinkedHashMap<>();
            for (int c = 1; c <= cols; c++) {
                row.put(meta.getColumnLabel(c), rs.getObject(c));
            }
            out.add(row);
        }
        return out;
    }
}
