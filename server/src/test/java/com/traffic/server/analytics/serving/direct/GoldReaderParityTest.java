package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import tools.jackson.databind.*;
import java.nio.file.*;
import java.nio.charset.StandardCharsets;
import java.sql.*;
import java.util.*;
import java.util.concurrent.atomic.AtomicLong;
import static org.junit.jupiter.api.Assertions.*;

class GoldReaderParityTest {
    private static final ObjectMapper JSON=new ObjectMapper();
    private static JsonNode fixtures;
    @TempDir Path temp;
    @BeforeAll static void load() throws Exception {
        try(var in=GoldReaderParityTest.class.getResourceAsStream("/gold-reader/vectors.json")) {
            fixtures=JSON.readTree(in);
        }
    }
    private static GoldPublication publication(JsonNode vector) {
        Map<String,Object> f=JSON.convertValue(vector.path("fields"),new tools.jackson.core.type.TypeReference<LinkedHashMap<String,Object>>(){});
        return new GoldPublication(f,vector.path("payload").asText().getBytes(StandardCharsets.UTF_8),
            vector.path("manifest").asText().getBytes(StandardCharsets.UTF_8));
    }
    private static List<GoldPhysicalRow> rows(JsonNode vector) {
        var rows=new ArrayList<GoldPhysicalRow>();
        for(var r:vector.path("rows")) rows.add(new GoldPhysicalRow(r.path("grain").asText(),r.path("key").asText(),
            r.path("hash").asText(),r.path("payload").asText().getBytes(StandardCharsets.UTF_8)));
        return rows;
    }
    @Test void rfc8785MatchesPython() {
        for(var v:fixtures.path("canonical")) {
            assertEquals(v.path("canonical").asText(),new String(GoldCanonical.bytes(v.path("input")),StandardCharsets.UTF_8));
            assertEquals(v.path("hash").asText(),GoldCanonical.hash(v.path("input")));
        }
    }
    @Test void v1v2ManifestAndThreeGrainsMatchPython() {
        var verifier=new GoldManifestVerifier();
        for(var v:fixtures.path("vectors")) {
            var expected=rows(v);
            var actual=verifier.verify("live",publication(v),expected);
            assertEquals(3,actual.size());
            for(int i=0;i<3;i++) {
                assertEquals(expected.get(i).key(),actual.get(i).key());
                assertArrayEquals(expected.get(i).payload(),actual.get(i).payload());
            }
        }
    }
    @Test void missingExtraConflictAndExcessDuplicatesFailClosed() {
        var v=fixtures.path("vectors").get(0); var p=publication(v);var verifier=new GoldManifestVerifier();
        var observed=rows(v);
        assertEquals("GOLD_MANIFEST_INCOMPLETE",assertThrows(GoldServingFailure.class,
            ()->verifier.verify("live",p,observed.subList(0,2))).code());
        var identical=new ArrayList<>(observed);identical.add(observed.getFirst());
        assertEquals(3,verifier.verify("live",p,identical).size());
        var extra=new ArrayList<>(observed);
        extra.add(new GoldPhysicalRow("direction","f".repeat(64),"e".repeat(64),new byte[]{1}));
        assertEquals("GOLD_MANIFEST_DIVERGENT",assertThrows(GoldServingFailure.class,
            ()->verifier.verify("live",p,extra)).code());
        var conflict=new ArrayList<>(observed);
        conflict.add(new GoldPhysicalRow(observed.getFirst().grain(),observed.getFirst().key(),"e".repeat(64),new byte[]{1}));
        assertThrows(GoldServingFailure.class,()->verifier.verify("live",p,conflict));
        var cap=new ArrayList<>(observed);while(cap.size()<47)cap.add(observed.getFirst());
        assertThrows(GoldServingFailure.class,()->verifier.verify("live",p,cap));
    }
    @Test void changedIdentityAndNonCanonicalPayloadFail() {
        var p=publication(fixtures.path("vectors").get(0));
        var f=new LinkedHashMap<>(p.fields());f.put("generation",2);
        var verifier=new GoldManifestVerifier();
        assertThrows(GoldServingFailure.class,()->verifier.expected("live",new GoldPublication(f,p.payload(),p.manifest())));
        assertThrows(GoldServingFailure.class,()->verifier.expected("live",new GoldPublication(p.fields(),
            (" "+new String(p.payload(),StandardCharsets.UTF_8)).getBytes(StandardCharsets.UTF_8),p.manifest())));
    }
    @Test void tokensMatchPythonAndRejectTamperingAndRotation() {
        var t=fixtures.path("token");var tokens=new GoldTokenService(t.path("secret").asText());
        String signed=tokens.sign(t.path("fields"));
        assertEquals(t.path("signed").asText(),signed);
        assertEquals(t.path("fields"),tokens.verify(signed));
        assertThrows(GoldServingFailure.class,()->tokens.verify(signed.substring(1)));
        assertThrows(GoldServingFailure.class,()->new GoldTokenService("b".repeat(32)).verify(signed));
        assertThrows(IllegalArgumentException.class,()->new GoldTokenService("short"));
    }
    @Test void sessionsExpireEvictAndBindDetailCursor() {
        var time=new AtomicLong(0);var tokens=new GoldTokenService("x".repeat(32));
        var sessions=new GoldSelectionSessionStore(tokens,java.time.Clock.systemUTC(),time::get);
        String first=sessions.put(Map.of("a",1),"scope","fp",12);
        String detail=sessions.pageToken(first,12,"A");
        assertEquals("A",sessions.get(detail,"detail").fields().path("intersection").asText());
        assertThrows(GoldServingFailure.class,()->sessions.get(detail,"page"));
        sessions.put(Map.of(),"scope","fp",12);sessions.put(Map.of(),"scope","fp",12);
        assertEquals(410,assertThrows(GoldServingFailure.class,()->sessions.get(first,"selection")).status());
        String fresh=sessions.put(Map.of(),"scope","fp",12);
        time.set(60_000_000_000L);
        assertEquals(410,assertThrows(GoldServingFailure.class,()->sessions.get(fresh,"selection")).status());
        assertEquals(410,assertThrows(GoldServingFailure.class,()->new GoldSelectionSessionStore(tokens).get(fresh,"selection")).status());
    }
    private Path database() throws Exception {
        Path dir=Files.createDirectory(temp.resolve("stage-a-gold-fixture"));
        Path path=dir.resolve("checkpoint.sqlite3");
        try(var in=getClass().getResourceAsStream("/gold-reader/schema3.sqlite3")) { Files.copy(in,path); }
        Files.write(dir.resolve(".stage-a-db-identity"),GoldFileIdentity.markerFor(path));
        return path;
    }
    private static long deadline() {return System.nanoTime()+8_000_000_000L;}
    @Test void readsActualPythonSchema3AndNeverCreatesOrWritesDatabase() throws Exception {
        Path path=database();byte[] before=Files.readAllBytes(path);
        var reader=new GoldAuthorityReader(path);
        var snapshot=reader.snapshot("a".repeat(64),60,0,60,deadline());
        assertEquals(1,snapshot.publications().size());
        new GoldManifestVerifier().expected("live",snapshot.publications().getFirst());
        assertArrayEquals(before,Files.readAllBytes(path));
        try(var db=DriverManager.getConnection("jdbc:sqlite:"+path.toUri()+"?mode=ro");var s=db.createStatement()) {
            assertThrows(SQLException.class,()->s.executeUpdate("UPDATE business_scope SET result_id=NULL"));
        }
    }
    @Test void pointerInvalidationAndConcurrentWriterChangeFence() throws Exception {
        Path path=database();var reader=new GoldAuthorityReader(path);
        var before=reader.snapshot("a".repeat(64),60,0,60,deadline());
        try(var writer=DriverManager.getConnection("jdbc:sqlite:"+path);var s=writer.createStatement()) {
            s.execute("PRAGMA journal_mode=WAL");
            s.executeUpdate("UPDATE business_scope SET result_id=NULL,epoch=epoch+1");
            var after=reader.snapshot("a".repeat(64),60,0,60,deadline());
            assertTrue(after.publications().isEmpty());
            assertNotEquals(before.fingerprint(),after.fingerprint());
        }
    }
    @Test void stablePhysicalCorruptionFailsAndChangedPublicationRetries() throws Exception {
        Path path=database();var reader=new GoldAuthorityReader(path);
        var verifier=new GoldManifestVerifier();var snapshot=reader.snapshot("a".repeat(64),60,0,60,deadline());
        var actual=verifier.expected("live",snapshot.publications().getFirst());
        var normal=new GoldSelectionService(reader,(id,d)->actual,verifier);
        assertEquals(1,normal.read("a".repeat(64),60,0,60,null,deadline()).results().size());
        var corrupt=new GoldSelectionService(reader,(id,d)->List.of(),verifier);
        assertEquals("GOLD_MANIFEST_INCOMPLETE",assertThrows(GoldServingFailure.class,
            ()->corrupt.read("a".repeat(64),60,0,60,null,deadline())).code());
        var changing=new GoldSelectionService(reader,(id,d)->{
            try(var db=DriverManager.getConnection("jdbc:sqlite:"+path);var s=db.createStatement()){
                s.executeUpdate("UPDATE business_scope SET result_id=NULL,epoch=epoch+1");
            }catch(SQLException e){throw new RuntimeException(e);}
            return actual;
        },verifier);
        assertTrue(changing.read("a".repeat(64),60,0,60,null,deadline()).results().isEmpty());
        assertEquals(409,assertThrows(GoldServingFailure.class,
            ()->normal.read("a".repeat(64),60,0,60,snapshot.fingerprint().value(),deadline())).status());
    }
    @Test void wrongSchemaAndReplacedPathFailClosed() throws Exception {
        Path path=database();var reader=new GoldAuthorityReader(path);
        try(var db=DriverManager.getConnection("jdbc:sqlite:"+path);var s=db.createStatement()){s.execute("PRAGMA user_version=99");}
        assertThrows(GoldServingFailure.class,()->reader.snapshot("a".repeat(64),60,0,60,deadline()));
        Files.writeString(path.getParent().resolve(".stage-a-db-identity"),"2:2\n");
        assertThrows(GoldServingFailure.class,()->reader.snapshot("a".repeat(64),60,0,60,deadline()));
    }
}
