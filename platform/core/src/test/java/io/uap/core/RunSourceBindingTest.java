package io.uap.core;
import static org.junit.jupiter.api.Assertions.*;
import static io.uap.core.Json.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:run-source-binding;DB_CLOSE_DELAY=-1","uap.dev-token=source-test-only","uap.service-token=source-test-only-internal","uap.outbox-enabled=false"})
class RunSourceBindingTest {
 @Autowired PlatformService p;@Autowired RunService runs;@Autowired Json json;@MockitoBean RemoteServices remote;
 Identity who=new Identity("source-binding","source-owner",Set.of("ADMIN"));
 @Test void actualExecutionContextBindsCurrentSourceRulesAndKeepsDraftStatusExplicit(){
  String now=PlatformService.now(),digest="a".repeat(64),ruleSha="b".repeat(64),pid="source-test-runtime";var ref=Map.of("bundleId","source-test","version","1.0.0","digest",digest);
  p.db.update("INSERT INTO ontology_bundles VALUES (?,?,?,?,?)",who.tenantId(),"source-test","Fixed source",who.subject(),now);
  p.db.update("INSERT INTO ontology_bundle_versions VALUES (?,?,?,'DRAFT',1,?,?, '{}','{}','{}',?,?)",who.tenantId(),"source-test","1.0.0",json.write(Map.of("files",List.of(Map.of("path","ontology/wealth_loan/rules/rule_clauses.json","sha256",ruleSha,"content","source")))),digest,now,now);
  var pkg=Map.of("id",pid,"version","1.0.0","name","TEST_ONLY source adapter","objectTypes",List.of(),"metadata",Map.of("ontologySourceRefs",List.of(ref)));
  p.db.update("INSERT INTO domain_packages(tenant_id,package_id,version,name,status,payload,digest,validation,created_at,published_at) VALUES (?,?,?,'TEST_ONLY','PUBLISHED',?,?, '{}',?,?)",who.tenantId(),pid,"1.0.0",json.write(pkg),"c".repeat(64),now,now);
  p.db.update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,?,?,?,'CREATED',1,'{}','{}',?,?)","source-bound-run",who.tenantId(),who.subject(),pid,"1.0.0","source-snap",now,now);
  var row=p.one("SELECT * FROM agent_runs WHERE id='source-bound-run'");var snapshot=Map.<String,Object>of("packageDigest","c".repeat(64),"digest","d".repeat(64),"sourceWatermarks",Map.of());var context=runs.context(who,row,Map.of(),snapshot,false);var binding=Json.list(context.get("sourceOntologyBindings")).getFirst();assertEquals("DRAFT",binding.get("sourceStatus"));assertEquals(digest,binding.get("digest"));assertEquals(ruleSha,Json.list(binding.get("sourceFiles")).getFirst().get("sha256"));assertEquals("FIXED_SOURCE_TO_VERSIONED_ADAPTER",binding.get("bindingPurpose"));var partial=new LinkedHashMap<String,Object>();partial.put("status","PARTIAL");partial.put("reportHtml","<html>Missing source data</html>");partial.put("result",Map.of("state","NEED_DATA"));runs.persist(who,"source-bound-run",partial,Map.of("context",context,"sourceState","NEED_DATA"),Set.of("CREATED"));var saved=p.one("SELECT status,artifact_id FROM agent_runs WHERE id='source-bound-run'");assertEquals("PARTIAL",p.text(saved,"status"));assertFalse(p.text(saved,"artifact_id").isBlank());assertEquals(1,p.db.queryForObject("SELECT count(*) FROM report_artifacts WHERE run_id='source-bound-run'",Integer.class));p.governance.put(who,who.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"deniedActions",List.of("ontology.read"))));assertEquals(403,assertThrows(ApiException.class,()->runs.row(who,"source-bound-run")).status);
 }
 /** Server-owned end-user context reaches the Worker as endUserContext; rows stored before 2026-11-22 used _bankClarification. */
 @Test void endUserContextIsServerOwnedAndLegacyRowsStillCarryIt(){
  String now=PlatformService.now(),pid="context-test-runtime";var context=Map.of("questions",List.of("TEST_ONLY question"));
  var pkg=Map.of("id",pid,"version","1.0.0","name","TEST_ONLY context","objectTypes",List.of(),"metadata",Map.of());
  p.db.update("INSERT INTO domain_packages(tenant_id,package_id,version,name,status,payload,digest,validation,created_at,published_at) VALUES (?,?,?,'TEST_ONLY','PUBLISHED',?,?, '{}',?,?)",who.tenantId(),pid,"1.0.0",json.write(pkg),"c".repeat(64),now,now);
  p.db.update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES ('ctx-run',?,?,?,'1.0.0','s','CREATED',1,'{}','{}',?,?)",who.tenantId(),who.subject(),pid,now,now);
  var row=p.one("SELECT * FROM agent_runs WHERE id='ctx-run'");var snapshot=Map.<String,Object>of("packageDigest","c".repeat(64),"digest","d".repeat(64),"sourceWatermarks",Map.of());
  assertEquals(context,runs.context(who,row,Map.of("_endUserContext",context),snapshot,false).get("endUserContext"));
  assertEquals(context,runs.context(who,row,Map.of("_bankClarification",context),snapshot,false).get("endUserContext"));
  assertFalse(runs.context(who,row,Map.of(),snapshot,false).containsKey("endUserContext"));
  for(String forged:List.of("_endUserContext","_bankClarification"))assertEquals(400,assertThrows(ApiException.class,()->runs.create(who,Map.of(forged,context))).status);
 }
}
