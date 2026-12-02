package com.traffic.server.analytics.serving.direct;

import com.clickhouse.jdbc.ClickHouseDataSource;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.webmvc.test.autoconfigure.AutoConfigureMockMvc;
import org.springframework.test.context.ActiveProfiles;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.mock.web.MockHttpSession;
import tools.jackson.databind.ObjectMapper;
import tools.jackson.databind.JsonNode;
import java.nio.file.*;
import java.util.*;
import java.sql.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;

/** Runs only through the owned disposable setup in run_java_gold_physical_acceptance.py. */
@EnabledIfEnvironmentVariable(named="GOLD_JAVA_PHYSICAL_REGISTRY",matches=".+")
@SpringBootTest(webEnvironment=SpringBootTest.WebEnvironment.RANDOM_PORT,properties="app.gold-serving.enabled=true")
@AutoConfigureMockMvc
@ActiveProfiles("test")
@TestMethodOrder(MethodOrderer.OrderAnnotation.class)
class GoldPhysicalAcceptanceTest {
    @Autowired MockMvc mvc;
    private final ObjectMapper json=new ObjectMapper();
    @DynamicPropertySource static void properties(DynamicPropertyRegistry properties){
        properties.add("app.gold-serving.registry-file",()->System.getenv("GOLD_JAVA_PHYSICAL_REGISTRY"));
        properties.add("app.gold-serving.cursor-signing-secret",()->System.getenv("GOLD_SERVING_CURSOR_SIGNING_SECRET"));
    }
    private GoldRunRegistry.Entry entry(){
        return new GoldRunRegistry(Path.of(System.getenv("GOLD_JAVA_PHYSICAL_REGISTRY"))).entries().iterator().next();
    }
    @Test @Order(1) void realAdminSpringOnlyRoutesReadPhysicalV1V2WithoutFastApi() throws Exception {
        try(var unusedFastApiPort=new java.net.ServerSocket(18095,1,java.net.InetAddress.getLoopbackAddress())){
        unusedFastApiPort.setSoTimeout(100);
        mvc.perform(get("/api/analytics/v1/runs")).andExpect(status().isUnauthorized());
        var login=mvc.perform(post("/api/auth/login").contentType("application/json")
            .content("{\"username\":\"admin\",\"password\":\"admin123\"}"))
            .andExpect(status().isOk()).andReturn();
        var session=(MockHttpSession)login.getRequest().getSession(false);
        assertNotNull(session);
        record("Readiness",mvc.perform(get("/api/analytics/v1/readiness").session(session)).andExpect(status().isOk())
            .andExpect(jsonPath("$.data.state").value("READY")).andReturn());
        record("RunPage",mvc.perform(get("/api/analytics/v1/runs").session(session)).andExpect(status().isOk())
            .andExpect(jsonPath("$.data.items[0].runKey").value(entry().key())).andReturn());
        record("RunDetail",mvc.perform(get("/api/analytics/v1/runs/"+entry().key()).session(session)).andExpect(status().isOk()).andReturn());
        for(int duration:List.of(60,300)){
            String start=duration==60?"0":"300",end=duration==60?"60":"600";
            var publication=mvc.perform(get("/api/analytics/v1/publication").session(session)
                .param("runKey",entry().key()).param("duration",String.valueOf(duration)).param("mode","HISTORICAL")
                .param("selectedStartSec",start).param("range","CUSTOM").param("fromSec",start).param("toSec",end))
                .andExpect(status().isOk()).andReturn();
            assertNotNull(publication.getResponse().getHeader("ETag"));
            record("Publication-"+duration,publication);
            mvc.perform(get("/api/analytics/v1/publication").session(session)
                .param("runKey",entry().key()).param("duration",String.valueOf(duration)).param("mode","HISTORICAL")
                .param("selectedStartSec",start).param("range","CUSTOM").param("fromSec",start).param("toSec",end)
                .header("If-None-Match",publication.getResponse().getHeader("ETag")))
                .andExpect(status().isNotModified());
            var overview=mvc.perform(get("/api/analytics/v1/overview").session(session)
                .param("runKey",entry().key()).param("duration",String.valueOf(duration)).param("mode","HISTORICAL")
                .param("selectedStartSec",start).param("range","CUSTOM").param("fromSec",start).param("toSec",end))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.quality.physicalVerification").value("VERIFIED"))
                .andReturn();
            record("OverviewPage-"+duration,overview);
            String token=json.readTree(overview.getResponse().getContentAsByteArray()).path("data").path("selectionToken").asText();
            record("IntersectionDetailPage-"+duration,mvc.perform(get("/api/analytics/v1/intersections/A").session(session).param("selectionToken",token))
                .andExpect(status().isOk()).andExpect(jsonPath("$.data.selectedDirections[0].directionId").value("east")).andReturn());
        }
        assertThrows(java.net.SocketTimeoutException.class,unusedFastApiPort::accept,"No request may reach FastAPI port 18095");
        }
    }
    @Test @Order(2) void actualReaderCredentialCannotMutateAnyGoldResultOrReadInputTables() throws Exception {
        var e=entry();String database=e.target().path("database").asText();
        assertEquals(System.getenv("GOLD_JAVA_PHYSICAL_OWNED_DATABASE"),database,"Only test-owned disposable database is allowed");
        assertTrue(database.matches("stage_a_probe_[0-9a-f]{16}"));
        var properties=new Properties();
        properties.setProperty("user",System.getenv("JAVA_GOLD_READ_USER"));
        properties.setProperty("password",System.getenv("JAVA_GOLD_READ_PASSWORD"));
        properties.setProperty("connection_timeout","500");properties.setProperty("socket_timeout","2000");
        var source=new ClickHouseDataSource("jdbc:clickhouse://"+e.target().path("host").asText()+":"
            +e.target().path("port").asInt()+"/"+database,properties);
        new GoldPhysicalGoldReader(source,database).readiness(System.nanoTime()+8_000_000_000L);
        try(var db=source.getConnection();var statement=db.createStatement()){
            statement.setQueryTimeout(1);
            for(String table:GoldPhysicalGoldReader.TABLES){
                try(var rows=statement.executeQuery("SELECT result_id FROM "+database+"."+table+" LIMIT 1")){assertTrue(rows.next());}
                for(String sql:List.of(
                    "INSERT INTO "+database+"."+table+" (result_id,row_key,row_hash,payload_json) VALUES ('"+"0".repeat(64)+"','"+"0".repeat(64)+"','"+"0".repeat(64)+"','{}')",
                    "ALTER TABLE "+database+"."+table+" ADD COLUMN __test_write_denied UInt8",
                    "DROP TABLE "+database+"."+table)){
                    SQLException error=assertThrows(SQLException.class,()->statement.execute(sql));
                    assertTrue(error.getMessage().contains("ACCESS_DENIED")||error.getMessage().contains("497"),
                        "Must fail for authorization, not SQL syntax or a missing table");
                }
            }
            for(String table:List.of("gold_verified_direction_fact_v1","gold_verified_window_manifest_v1","gold_verified_window_member_v1","java_unrelated_input")){
                SQLException denied=assertThrows(SQLException.class,()->statement.executeQuery("SELECT * FROM "+database+"."+table+" LIMIT 1"));
                assertTrue(denied.getMessage().contains("ACCESS_DENIED")||denied.getMessage().contains("497"));
            }
        }
    }
    @Test @Order(3) void physicalMissingDuplicateConflictExtraAndHashCorruptionAreRejected() throws Exception {
        var e=entry();String database=e.target().path("database").asText();
        assertEquals(System.getenv("GOLD_JAVA_PHYSICAL_OWNED_DATABASE"),database);
        String url="jdbc:clickhouse://"+e.target().path("host").asText()+":"+e.target().path("port").asInt()+"/"+database;
        var adminProperties=new Properties();
        adminProperties.setProperty("user",System.getenv("JAVA_GOLD_TEST_ADMIN_USER"));
        adminProperties.setProperty("password",System.getenv("JAVA_GOLD_TEST_ADMIN_PASSWORD"));
        var readProperties=new Properties();
        readProperties.setProperty("user",System.getenv("JAVA_GOLD_READ_USER"));
        readProperties.setProperty("password",System.getenv("JAVA_GOLD_READ_PASSWORD"));
        var adminSource=new ClickHouseDataSource(url,adminProperties);
        var reader=new GoldPhysicalGoldReader(new ClickHouseDataSource(url,readProperties),database);
        JsonNode vectors;
        try(var stream=getClass().getResourceAsStream("/gold-reader/vectors.json")){vectors=json.readTree(stream);}
        var verifier=new GoldManifestVerifier();
        try(var admin=adminSource.getConnection()){
            for(var vector:vectors.path("vectors")){
                Map<String,Object> fields=json.convertValue(vector.path("fields"),
                    new tools.jackson.core.type.TypeReference<LinkedHashMap<String,Object>>(){});
                var publication=new GoldPublication(fields,vector.path("payload").asText().getBytes(java.nio.charset.StandardCharsets.UTF_8),
                    vector.path("manifest").asText().getBytes(java.nio.charset.StandardCharsets.UTF_8));
                String result=publication.text("result_id");
                var expected=verifier.expected("live",publication);
                assertEquals("GOLD_MANIFEST_INCOMPLETE",assertThrows(com.traffic.server.analytics.serving.GoldServingFailure.class,
                    ()->verifier.verify("live",publication,reader.read(result,deadline()))).code());
                insert(admin,database,result,expected.getFirst());
                assertEquals("GOLD_MANIFEST_INCOMPLETE",assertThrows(com.traffic.server.analytics.serving.GoldServingFailure.class,
                    ()->verifier.verify("live",publication,reader.read(result,deadline()))).code());
                for(var row:expected.subList(1,expected.size()))insert(admin,database,result,row);
                assertEquals(3,verifier.verify("live",publication,reader.read(result,deadline())).size());
                insert(admin,database,result,expected.getFirst());
                assertEquals(3,verifier.verify("live",publication,reader.read(result,deadline())).size());
                var first=expected.getFirst();
                byte[] altered="{\"corruption\":true}".getBytes(java.nio.charset.StandardCharsets.UTF_8);
                insert(admin,database,result,new GoldPhysicalRow(first.grain(),first.key(),GoldCanonical.digest(altered),altered));
                assertEquals("GOLD_MANIFEST_DIVERGENT",assertThrows(com.traffic.server.analytics.serving.GoldServingFailure.class,
                    ()->verifier.verify("live",publication,reader.read(result,deadline()))).code());
            }
            String corrupt="e".repeat(64),extra="d".repeat(64),overCap="c".repeat(64);
            byte[] payload=GoldCanonical.bytes(Map.of("valid","canonical"));
            insert(admin,database,corrupt,new GoldPhysicalRow("direction","f".repeat(64),"0".repeat(64),payload));
            assertEquals("GOLD_MANIFEST_DIVERGENT",assertThrows(com.traffic.server.analytics.serving.GoldServingFailure.class,
                ()->reader.read(corrupt,deadline())).code());
            var v=vectors.path("vectors").get(0);
            Map<String,Object> fields=json.convertValue(v.path("fields"),new tools.jackson.core.type.TypeReference<LinkedHashMap<String,Object>>(){});
            var publication=new GoldPublication(fields,v.path("payload").asText().getBytes(java.nio.charset.StandardCharsets.UTF_8),
                v.path("manifest").asText().getBytes(java.nio.charset.StandardCharsets.UTF_8));
            insert(admin,database,extra,new GoldPhysicalRow("direction","f".repeat(64),GoldCanonical.digest(payload),payload));
            assertEquals("GOLD_MANIFEST_DIVERGENT",assertThrows(com.traffic.server.analytics.serving.GoldServingFailure.class,
                ()->verifier.verify("live",publication,reader.read(extra,deadline()))).code());
            for(int i=0;i<47;i++)insert(admin,database,overCap,new GoldPhysicalRow("direction","f".repeat(64),GoldCanonical.digest(payload),payload));
            assertEquals(47,reader.read(overCap,deadline()).size());
            assertEquals("GOLD_MANIFEST_DIVERGENT",assertThrows(com.traffic.server.analytics.serving.GoldServingFailure.class,
                ()->verifier.verify("live",publication,reader.read(overCap,deadline()))).code());
        }
    }
    private static long deadline(){return System.nanoTime()+8_000_000_000L;}
    private MockHttpSession login() throws Exception {
        return (MockHttpSession)mvc.perform(post("/api/auth/login").contentType("application/json")
            .content("{\"username\":\"admin\",\"password\":\"admin123\"}"))
            .andExpect(status().isOk()).andReturn().getRequest().getSession(false);
    }
    @Test @Order(4) void cachedSessionFailsClosedWhenPrivilegesDisappearAndRecovers() throws Exception {
        var session=login();
        var overview=mvc.perform(get("/api/analytics/v1/overview").session(session).param("runKey",entry().key())
            .param("duration","60").param("range","CUSTOM").param("fromSec","0").param("toSec","60"))
            .andExpect(status().isOk()).andReturn();
        String token=json.readTree(overview.getResponse().getContentAsByteArray()).path("data").path("selectionToken").asText();
        var e=entry();String database=e.target().path("database").asText();
        var properties=new Properties();properties.setProperty("user",System.getenv("JAVA_GOLD_TEST_ADMIN_USER"));
        properties.setProperty("password",System.getenv("JAVA_GOLD_TEST_ADMIN_PASSWORD"));
        var adminSource=new ClickHouseDataSource("jdbc:clickhouse://"+e.target().path("host").asText()+":"
            +e.target().path("port").asInt()+"/"+database,properties);
        String user=System.getenv("JAVA_GOLD_READ_USER");
        assertTrue(user.matches("java_gold_reader_[0-9a-f]{16}"));
        try(var admin=adminSource.getConnection();var statement=admin.createStatement()){
            statement.execute("REVOKE SELECT ON "+database+".gold_v1_direction_window FROM "+user);
            try{
                mvc.perform(get("/api/analytics/v1/intersections/A").session(session).param("selectionToken",token))
                    .andExpect(status().isServiceUnavailable()).andExpect(jsonPath("$.error.code").value("GOLD_NOT_READY"));
            }finally{statement.execute("GRANT SELECT ON "+database+".gold_v1_direction_window TO "+user);}
        }
        mvc.perform(get("/api/analytics/v1/intersections/A").session(session).param("selectionToken",token))
            .andExpect(status().isOk());
    }
    @Test @Order(5) void pythonGenerationChangeInvalidatesSessionAndLatestDoesNotFallBack() throws Exception {
        var session=login();
        var overview=mvc.perform(get("/api/analytics/v1/overview").session(session).param("runKey",entry().key())
            .param("duration","60").param("range","CUSTOM").param("fromSec","0").param("toSec","60"))
            .andExpect(status().isOk()).andReturn();
        String token=json.readTree(overview.getResponse().getContentAsByteArray()).path("data").path("selectionToken").asText();
        Path command=Path.of(System.getenv("GOLD_JAVA_WRITER_COMMAND")),ack=command.resolveSibling("writer-command.ack");
        Files.writeString(command,"{\"action\":\"invalidate\"}");
        long until=System.nanoTime()+5_000_000_000L;
        while(!Files.exists(ack)&&System.nanoTime()<until)Thread.sleep(20);
        assertTrue(Files.exists(ack),"Python writer must acknowledge generation invalidation");
        mvc.perform(get("/api/analytics/v1/intersections/A").session(session).param("selectionToken",token))
            .andExpect(status().isConflict()).andExpect(jsonPath("$.error.code").value("STALE_CURSOR"));
        mvc.perform(get("/api/analytics/v1/publication").session(session).param("runKey",entry().key()).param("duration","60"))
            .andExpect(status().isOk()).andExpect(jsonPath("$.data.selectionState").value("REPROCESSING"))
            .andExpect(jsonPath("$.data.selected.publication").doesNotExist());
    }
    private static void record(String schema,org.springframework.test.web.servlet.MvcResult result) throws Exception {
        var output=Path.of("target","java-gold-public-contracts");Files.createDirectories(output);
        Files.write(output.resolve(schema+".json"),result.getResponse().getContentAsByteArray());
    }
    private static void insert(Connection admin,String database,String result,GoldPhysicalRow row) throws SQLException {
        assertTrue(GoldPhysicalGoldReader.TABLES.contains("gold_v1_"+row.grain()+"_window"));
        try(var insert=admin.prepareStatement("INSERT INTO "+database+".gold_v1_"+row.grain()+"_window (result_id,row_key,row_hash,payload_json) VALUES (?,?,?,?)")){
            insert.setString(1,result);insert.setString(2,row.key());insert.setString(3,row.hash());
            insert.setString(4,new String(row.payload(),java.nio.charset.StandardCharsets.UTF_8));insert.executeUpdate();
        }
    }
}
