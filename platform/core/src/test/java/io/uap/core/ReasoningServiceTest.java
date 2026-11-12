package io.uap.core;
import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import static org.mockito.ArgumentMatchers.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Core governance/storage tests. Actual HermiT explanations are tested in Semantic and live HTTP acceptance. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:reasoning-evidence;DB_CLOSE_DELAY=-1","uap.dev-token=reasoning-test-only-development-token","uap.service-token=reasoning-test-only-service-token","uap.outbox-enabled=false"})
class ReasoningServiceTest {
    @Autowired ReasoningService reasoning;@Autowired PlatformService p;@Autowired Json json;@Autowired GovernanceService governance;
    @MockitoBean RemoteServices remote;
    Identity who=new Identity("reason-test","operator",Set.of("ADMIN"));
    @BeforeEach void setup(){
        for(String table:List.of("report_artifacts","agent_runs","data_snapshots","domain_packages","ontology_bundle_versions","ontology_bundles","access_policies","audit_events"))p.db.update("DELETE FROM "+table);
        reset(remote);
        var pkg=new LinkedHashMap<String,Object>();pkg.put("id","reason-test");pkg.put("version","1.0.0");pkg.put("objectTypes",List.of());pkg.put("skills",List.of(Map.of("id","reason","toolIds",List.of("semantic.reason"))));
        var manifest=Map.of("capabilityManifest",List.of(Map.of("id","semantic.reason","effect","read","configDigest","test-pinned")));
        p.db.update("INSERT INTO domain_packages(tenant_id,package_id,version,name,status,payload,digest,validation,created_at,published_at) VALUES (?,?,?,'TEST_ONLY reasoning','PUBLISHED',?,?,?, ?,?)",who.tenantId(),"reason-test","1.0.0",json.write(pkg),"a".repeat(64),json.write(manifest),PlatformService.now(),PlatformService.now());
        var snapshot=Map.of("id","reason-snapshot","packageId","reason-test","version","1.0.0","packageDigest","a".repeat(64),"digest","b".repeat(64),"objects",List.of(),"sourceMode","synthetic","resolvedOntologyManifest",List.of());
        p.db.update("INSERT INTO data_snapshots VALUES (?,?,?,?,?,?,?,?,?)","reason-snapshot",who.tenantId(),"reason-test","1.0.0","READY",json.write(snapshot),"","b".repeat(64),PlatformService.now());
        when(remote.semantic(eq("/reason"),anyMap())).thenReturn(Map.of("computeStatus","COMPLETE","truth","TRUE","explanation",Map.of("status","AVAILABLE","justifications",List.of()),"proofTreeAvailable",false));
    }
    Map<String,Object> request(String id){return Map.of("snapshotId","reason-snapshot","clientRequestId",id,"questionType","entails","kind","type","subject","urn:reason:a","object","urn:reason:Person");}
    @Test void sealsReadableOriginalEvidenceWithExactDigestAndReusesExistingRun(){
        var first=reasoning.start(who,request("reason-first"));assertEquals("COMPLETED",first.get("status"));assertEquals("TRUE",map(first.get("result")).get("truth"));
        byte[] bytes=reasoning.evidence(who,"reason-first");var artifact=map(first.get("artifact"));assertEquals(bytes.length,((Number)artifact.get("bytes")).intValue());assertEquals(json.hash(new String(bytes,StandardCharsets.UTF_8)),artifact.get("sha256"));assertTrue(new String(bytes,StandardCharsets.UTF_8).contains("reason-snapshot"));
        assertEquals(first,reasoning.start(who,request("reason-first")));verify(remote,times(1)).semantic(eq("/reason"),anyMap());assertEquals(1,reasoning.history(who,"reason-snapshot").size());
    }
    @Test void changedRequestCannotReuseOriginalIdentity(){reasoning.start(who,request("reason-repeat"));var changed=new LinkedHashMap<>(request("reason-repeat"));changed.put("object","urn:reason:Other");assertEquals(409,assertThrows(ApiException.class,()->reasoning.start(who,changed)).status);}
    @Test void selectedAboxManifestIsSealedAndReturnedWithoutLosingOriginalSourceDigests(){
        var row=p.one("SELECT * FROM data_snapshots WHERE id='reason-snapshot'");var snapshot=json.read(p.text(row,"payload"));var manifest=List.of(Map.of("bundleId","file-facts","version","1.0.0","bundleDigest","a".repeat(64),"projection",Map.of("selectedGraphs",List.of("urn:test:approved"),"sources",List.of(Map.of("originalPath","abox/facts.trig","originalSha256","c".repeat(64))))));snapshot.put("aboxManifest",manifest);p.db.update("UPDATE data_snapshots SET payload=? WHERE id='reason-snapshot'",json.write(snapshot));
        var saved=reasoning.start(who,request("reason-file-manifest"));assertEquals(manifest,map(saved.get("binding")).get("aboxManifest"));var evidence=json.read(new String(reasoning.evidence(who,"reason-file-manifest"),StandardCharsets.UTF_8));assertEquals(manifest,map(evidence.get("binding")).get("aboxManifest"));
    }
    @Test void invalidQualityDiagnosticPurposeAndGateAreSealedInOriginalArtifact(){
        var row=p.one("SELECT * FROM data_snapshots WHERE id='reason-snapshot'");var snapshot=json.read(p.text(row,"payload"));snapshot.put("semantic",Map.of("validation",Map.of("validationProfileVersion","uap.semantic-validation/2","valid",false)));p.db.update("UPDATE data_snapshots SET status='INVALID',payload=? WHERE id='reason-snapshot'",json.write(snapshot));
        var record=reasoning.start(who,request("reason-invalid-quality"));assertEquals("COMPLETED",record.get("status"));var result=map(record.get("result"));assertEquals("TRUE",result.get("truth"));assertEquals(true,result.get("diagnosticOnly"));assertEquals(false,result.get("businessUseEligible"));assertEquals("INVALID",result.get("inputQuality"));assertEquals("blocked",map(result.get("controlGate")).get("gateDecision"));
        var original=json.read(new String(reasoning.evidence(who,"reason-invalid-quality"),StandardCharsets.UTF_8));assertEquals(true,map(original.get("binding")).get("diagnosticOnly"));assertEquals("INVALID",map(original.get("binding")).get("snapshotStatus"));assertNull(map(original.get("result")).get("businessAction"));
    }
    @Test void explanationFailureIsPartialAndUnknownIsNotFalse(){
        when(remote.semantic(eq("/reason"),anyMap())).thenReturn(Map.of("computeStatus","COMPLETE","truth","TRUE","explanation",Map.of("status","TIMEOUT")));
        var partial=reasoning.start(who,request("reason-partial"));assertEquals("PARTIAL",partial.get("status"));assertEquals("TRUE",map(partial.get("result")).get("truth"));assertTrue(reasoning.evidence(who,"reason-partial").length>0);
        when(remote.semantic(eq("/reason"),anyMap())).thenReturn(Map.of("computeStatus","COMPLETE","truth","UNKNOWN","explanation",Map.of("status","NOT_ENTAILED")));
        assertEquals("UNKNOWN",map(reasoning.start(who,request("reason-unknown")).get("result")).get("truth"));
    }
    @Test void serviceFailureIsSealedAndNeverAutomaticallyRetried(){
        when(remote.semantic(eq("/reason"),anyMap())).thenThrow(new ApiException(503,"SERVICE_UNAVAILABLE","Service unavailable"));
        assertEquals("FAILED",reasoning.start(who,request("reason-failed")).get("status"));assertTrue(reasoning.evidence(who,"reason-failed").length>0);
        assertEquals("FAILED",reasoning.start(who,request("reason-failed")).get("status"));verify(remote,times(1)).semantic(eq("/reason"),anyMap());
    }
    @Test void tenantScopeAndEvidenceIntegrityRemainEnforced(){
        var record=reasoning.start(who,request("reason-integrity"));assertThrows(ApiException.class,()->reasoning.get(new Identity("another-tenant","operator",Set.of("ADMIN")),"reason-integrity"));
        p.db.update("UPDATE report_artifacts SET evidence='changed' WHERE id=?",map(record.get("artifact")).get("id"));assertEquals("REASONING_EVIDENCE_INTEGRITY_ERROR",assertThrows(ApiException.class,()->reasoning.evidence(who,"reason-integrity")).code);
    }
    @Test void revokedKnowledgeScopeBlocksSavedEvidenceToo(){
        var pkg=p.rawPackage(who,"reason-test","1.0.0");pkg.put("ontologyReferences",List.of(Map.of("bundleId","schema","version","1.0.0","digest","c".repeat(64))));
        p.db.update("UPDATE domain_packages SET payload=?",json.write(pkg));p.db.update("INSERT INTO ontology_bundles VALUES (?,?,?,?,?)",who.tenantId(),"schema","TEST_ONLY schema",who.subject(),PlatformService.now());
        p.db.update("INSERT INTO ontology_bundle_versions VALUES (?,?,?,'RELEASED',1,?,?,?,?,'{}',?,?)",who.tenantId(),"schema","1.0.0",json.write(Map.of("accessPolicy",Map.of("readRoles",List.of("ADMIN")))),"c".repeat(64),json.write(Map.of("valid",true)),json.write(Map.of("validation",Map.of("valid",true))),PlatformService.now(),PlatformService.now());
        reasoning.start(who,request("reason-revoked"));governance.put(who,who.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"deniedActions",List.of("ontology.read"))));assertEquals(403,assertThrows(ApiException.class,()->reasoning.evidence(who,"reason-revoked")).status);assertEquals(403,assertThrows(ApiException.class,()->reasoning.runs.get(who,"reason-revoked")).status);
    }
    @Test void agentCallUsesServerSnapshotAndCreatesIdempotentChildRun(){
        String parent="reason-parent";var saved=Map.of("kind","agent","roles",List.of("ADMIN"),"mode","deterministic");
        p.db.update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,?,?,?,'RUNNING',1,?,'{}',?,?)",parent,who.tenantId(),who.subject(),"reason-test","1.0.0","reason-snapshot",json.write(saved),PlatformService.now(),PlatformService.now());
        var query=new LinkedHashMap<>(request("unused"));query.remove("snapshotId");query.remove("clientRequestId");var body=Map.<String,Object>of("tenantId",who.tenantId(),"subject",who.subject(),"query",query);
        var first=reasoning.forExecution(parent,body);assertEquals("reason-snapshot",first.get("snapshotId"));assertEquals(parent,map(first.get("binding")).get("parentRunId"));assertEquals(first,reasoning.forExecution(parent,body));verify(remote,times(1)).semantic(eq("/reason"),anyMap());
        query.put("snapshotId","outside");assertThrows(ApiException.class,()->reasoning.forExecution(parent,body));
    }
}
