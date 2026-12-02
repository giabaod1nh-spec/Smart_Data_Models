package com.traffic.server.analytics.serving.direct;

import com.traffic.server.analytics.serving.GoldServingFailure;
import tools.jackson.databind.JsonNode;
import java.nio.file.*;
import java.util.*;

/** Operator routing and source attestation, never an independent publication ledger. */
public final class GoldRunRegistry {
    public static final String PROFILE="3ada79ad168b56f1b60f29de9b9221ebaa61df7c1cb3c9a0151f989fc649a789";
    public static final String PRESSURE="6dc7c0aca64d8f1dfedff1c1132ad18c96f836298b3f556cbb1b91c57727f8de";
    public record Entry(JsonNode config) {
        public String key(){return config.path("expectedRunKey").asText();}
        public Path checkpoint(){return Path.of(config.path("checkpoint").asText());}
        public JsonNode target(){return config.path("clickhouseTarget");}
        public String publishTarget(){return config.path("expectedPublishTarget").asText();}
        public String pressureDigest(){return config.path("expectedPressureDefinitionDigest").isNull()?null:config.path("expectedPressureDefinitionDigest").asText();}
        public Map<String,Object> qualification() {
            var unknown=GoldProjectionService.object("status","UNKNOWN","digest",null,"qualificationReference",null);
            var spec=config.path("sourceApplicability");
            if(spec.isNull())return unknown;
            byte[] bytes;
            try { bytes=bounded(Path.of(spec.path("manifestPath").asText()),1024*1024); }
            catch(GoldServingFailure e){if(e.status()==503)return unknown;throw e;}
            if(!GoldCanonical.digest(bytes).equals(spec.path("manifestSha256").asText()))throw GoldCanonical.integrity();
            var manifest=GoldCanonical.parse(bytes);
            var identity=config.path("expectedRunIdentity");
            var immutable=(tools.jackson.databind.node.ObjectNode)manifest.deepCopy();
            immutable.remove("runStatus");immutable.remove("failedCycleCount");
            if(!identity.path("manifest_identity").asText().equals(GoldCanonical.digest(GoldArchiveJson.bytes(immutable))))
                throw GoldCanonical.integrity();
            if(!manifest.path("simulationRunId").equals(identity.path("simulation_run_id"))
                ||!manifest.path("runGeneration").equals(identity.path("run_generation"))
                ||!manifest.path("topologyDigest").equals(identity.path("topology_digest")))throw GoldCanonical.integrity();
            var profile=manifest.path("stage_a_detector_profile");
            if(profile.isObject()){
                var body=(tools.jackson.databind.node.ObjectNode)profile.deepCopy();body.remove("digest");
                if(PROFILE.equals(profile.path("digest").asText())&&!PROFILE.equals(GoldCanonical.hash(body)))
                    throw GoldCanonical.integrity();
            }
            if(!PROFILE.equals(profile.path("digest").asText())||!PROFILE.equals(spec.path("profileDigest").asText())
                ||!"stage_a_detector_geometry_v5_fixed_e2".equals(profile.path("version").asText())
                ||!"ratio".equals(profile.path("lane_api_unit").asText())
                ||!"e2_percent_v2".equals(profile.path("occupancy").path("method").asText())
                ||!"FIXED".equals(manifest.path("control_mode").asText())){
                unknown.put("status","UNQUALIFIED");return unknown;
            }
            // Exact manifest SHA-256 above pins the operator-attested profile body.
            return GoldProjectionService.object("status","VERIFIED","digest",PROFILE,
                "qualificationReference",spec.path("qualificationReference").asText());
        }
    }
    private final SortedMap<String,Entry> entries=new TreeMap<>();
    private final String version;
    public GoldRunRegistry(Path file) {
        byte[] raw=bounded(file,256*1024);
        var document=GoldCanonical.parse(raw);
        if(!document.isObject()||!document.propertyNames().equals(Set.of("version","entries"))
            ||document.path("version").asInt()!=1||!document.path("entries").isArray()||document.path("entries").size()>32)
            throw new IllegalArgumentException("Unsupported Gold authority registry");
        Set<String> paths=new HashSet<>(),ids=new HashSet<>();
        for(var c:document.path("entries")){
            var required=Set.of("entryId","checkpoint","expectedRunKey","expectedRunIdentity","namespace","clickhouseTarget",
                "expectedPublishTarget","expectedPressureDefinitionDigest","sourceApplicability");
            var entry=new Entry(c);
            var identity=c.path("expectedRunIdentity");
            if(!identity.isObject()||!identity.propertyNames().equals(Set.of("source_namespace","simulation_run_id",
                    "run_generation","topology_digest","manifest_identity"))
                ||!"live".equals(identity.path("source_namespace").asText())
                ||!identity.path("run_generation").isIntegralNumber()||identity.path("run_generation").asLong()<1
                ||!identity.path("simulation_run_id").isString()||identity.path("simulation_run_id").asText().isBlank()
                ||identity.path("simulation_run_id").asText().length()>256
                ||!identity.path("topology_digest").asText().matches("v1:sha256:[0-9a-f]{64}")
                ||!identity.path("manifest_identity").asText().matches("[0-9a-f]{64}"))
                throw new IllegalArgumentException("Invalid Gold run identity");
            if(!c.propertyNames().equals(required)||!"live".equals(c.path("namespace").asText())
                ||!entry.key().matches("[0-9a-f]{64}")||!GoldCanonical.hash(c.path("expectedRunIdentity")).equals(entry.key())
                ||!ids.add(c.path("entryId").asText())||entries.putIfAbsent(entry.key(),entry)!=null
                ||!entry.checkpoint().isAbsolute()||!paths.add(entry.checkpoint().normalize().toString().toLowerCase(Locale.ROOT)))
                throw new IllegalArgumentException("Invalid or duplicate Gold registry identity");
            var t=entry.target();
            if(!t.propertyNames().equals(Set.of("host","port","database","secure","usernameEnv","passwordEnv"))
                ||!t.path("port").isIntegralNumber()||!c.path("entryId").asText().matches("[A-Za-z0-9_-]{1,64}"))
                throw new IllegalArgumentException("Invalid registry target or entry");
            var applicability=c.path("sourceApplicability");
            if(!applicability.isNull()&&(!applicability.isObject()
                ||!applicability.propertyNames().equals(Set.of("manifestPath","manifestSha256","profileDigest","qualificationReference"))
                ||!Path.of(applicability.path("manifestPath").asText()).isAbsolute()
                ||!applicability.path("manifestSha256").asText().matches("[0-9a-f]{64}")
                ||!applicability.path("profileDigest").asText().matches("[0-9a-f]{64}")
                ||applicability.path("qualificationReference").asText().isBlank()
                ||applicability.path("qualificationReference").asText().length()>256))
                throw new IllegalArgumentException("Invalid source applicability attestation");
            if(!Set.of("localhost","127.0.0.1","::1").contains(t.path("host").asText())
                ||!t.path("database").asText().matches("stage_a_probe_[0-9a-f]{16}")
                ||t.path("port").asInt()<1||t.path("port").asInt()>65535||!t.path("secure").isBoolean()
                ||!t.path("usernameEnv").asText().matches("[A-Z][A-Z0-9_]{1,127}")
                ||!t.path("passwordEnv").asText().matches("[A-Z][A-Z0-9_]{1,127}")
                ||!entry.publishTarget().equals(GoldCanonical.hash(GoldCanonical.list(t.path("host"),
                    t.path("port"),t.path("database"),t.path("secure")))))
                throw new IllegalArgumentException("Invalid Gold target binding");
            if(entry.pressureDigest()!=null&&!PRESSURE.equals(entry.pressureDigest()))throw new IllegalArgumentException("Unknown Pressure definition");
        }
        version=GoldCanonical.hash(document);
    }
    public String version(){return version;}
    public Collection<Entry> entries(){return Collections.unmodifiableCollection(entries.values());}
    public Entry entry(String key){var e=entries.get(key);if(e==null)throw new GoldServingFailure(404,"RUN_NOT_FOUND");return e;}
    static byte[] bounded(Path file,int cap){
        try(var stream=Files.newInputStream(file)){
            byte[] bytes=stream.readNBytes(cap+1);if(bytes.length>cap)throw GoldCanonical.integrity();return bytes;
        }catch(java.io.IOException e){throw new GoldServingFailure(503,"GOLD_AUTHORITY_UNAVAILABLE");}
    }
}
