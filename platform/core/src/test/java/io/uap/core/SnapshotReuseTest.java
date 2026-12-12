package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Business task submission reuses the latest READY business snapshot with the same content digest, and builds a new
 * one whenever objects, source syncs, purpose, status or the control gate say otherwise. Remote engines are mocked. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:snapshot-reuse;DB_CLOSE_DELAY=-1",
 "uap.dev-token=snapshot-reuse-fixture-not-production","uap.service-token=snapshot-reuse-service-not-production",
 "uap.outbox-enabled=false","uap.async-enabled=true","uap.job-poll-ms=3600000"})
class SnapshotReuseTest {
 @Autowired PlatformService p;@Autowired BusinessApplicationService business;
 @MockitoBean RemoteServices remote;
 Identity admin,operator,customer;
 static final String PACKAGE="snapshot-reuse-sample",VERSION="1.0.0",AGENT="assistant";

 @BeforeEach void fixtures(){
  String tenant="snapshot-reuse-"+UUID.randomUUID();
  admin=new Identity(tenant,"admin",Set.of("ADMIN"));operator=new Identity(tenant,"operator",Set.of("OPERATOR"));
  customer=new Identity(tenant,"customer",Set.of("BUSINESS_USER"));
  reset(remote);
  when(remote.worker(eq("/contracts/validate-business-input"),anyMap())).thenReturn(Map.of("valid",true));
  when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true,"engine","MOCK_SNAPSHOT_REUSE_FIXTURE"));
  when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(),"engine",Map.of("name","MOCK_SNAPSHOT_REUSE_FIXTURE")));
  when(remote.semantic(eq("/snapshot"),anyMap())).thenAnswer(inv->{Map<String,Object> input=inv.getArgument(1);return Map.of("id",input.get("id"),"status","READY","consistent",true,"validation",Map.of("valid",true));});
  when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenReturn(Map.of("valid",true,"capabilities",List.of()));
  var pkg=new LinkedHashMap<String,Object>();pkg.put("id",PACKAGE);pkg.put("version",VERSION);pkg.put("name","Synthetic business application");
  pkg.put("ontology",Map.of("turtle","","shapes",""));
  pkg.put("objectTypes",List.of(Map.of("id","Record","name","Record","fields",List.of(Map.of("name","amount","type","number","required",true)))));
  pkg.put("rules",List.of());pkg.put("tests",List.of());pkg.put("skills",List.of());
  pkg.put("agents",List.of(Map.of("id",AGENT,"name","Assistant","instructions","Read authorized snapshot evidence","skillIds",List.of())));
  pkg.put("businessApp",Map.of("agentId",AGENT,"mode","deterministic","inputSchema",Map.of("type","object","properties",Map.of())));
  pkg.put("report",Map.of("template","<html><body>{{ summary }}</body></html>"));
  p.importPackage(admin,pkg);p.publish(admin,PACKAGE,VERSION);
  p.createObject(admin,PACKAGE,VERSION,"Record",Map.of("id","record-1","values",Map.of("amount",1)));
  baseline=str(p.createSnapshot(admin,PACKAGE,VERSION),"id");
  // Readiness needs a READY snapshot; this one keeps the application ready but never matches a digest, so it is never reused.
  String holder=str(p.createSnapshot(admin,PACKAGE,VERSION),"id");
  p.db.update("UPDATE data_snapshots SET digest='TEST_ONLY-readiness-holder' WHERE id=?",holder);
  clearInvocations(remote);
 }
 String baseline;
 String submit(Identity who){return snapshotOf(str(business.task(who,PACKAGE,Map.of("prompt","TEST_ONLY reuse request","inputs",Map.of())),"id"));}
 String snapshotOf(String run){return p.text(p.one("SELECT snapshot_id FROM agent_runs WHERE id=?",run),"snapshot_id");}
 String digest(String sid){return p.text(p.one("SELECT digest FROM data_snapshots WHERE id=?",sid),"digest");}
 void projections(int expected){verify(remote,times(expected)).semantic(eq("/snapshot"),anyMap());}
 long reusedAudits(String sid){return p.db.queryForObject("SELECT COUNT(*) FROM audit_events WHERE resource_id=? AND action_name='SNAPSHOT_REUSED'",Long.class,sid);}
 List<String> sameContent(){return p.db.queryForList("SELECT id FROM data_snapshots WHERE tenant_id=? AND digest=?",String.class,customer.tenantId(),digest(baseline));}
 void editPayloads(java.util.function.Consumer<Map<String,Object>> edit){for(String id:sameContent()){var payload=p.json.read(p.text(p.one("SELECT payload FROM data_snapshots WHERE id=?",id),"payload"));edit.accept(payload);p.db.update("UPDATE data_snapshots SET payload=? WHERE id=?",p.json.write(payload),id);}}

 @Test void unchangedDataReusesTheSnapshotAndProjectsOnce(){
  assertEquals(baseline,submit(customer));assertEquals(baseline,submit(customer));assertEquals(baseline,submit(operator));
  projections(0);
  assertEquals(3,reusedAudits(baseline));
  var audit=p.json.read(p.text(p.one("SELECT details FROM audit_events WHERE resource_id=? AND action_name='SNAPSHOT_REUSED' ORDER BY created_at LIMIT 1",baseline),"details"));
  assertEquals(Set.of("digest"),audit.keySet(),"the audit records the digest only");
  assertEquals(digest(baseline),audit.get("digest"));
  assertEquals("READY",str(p.snapshot(customer,baseline),"status"));
 }

 @Test void changedObjectRevisionBuildsANewSnapshot(){
  p.updateObject(admin,PACKAGE,VERSION,"Record","record-1",Map.of("expectedVersion",1,"values",Map.of("amount",2)),false);
  String changed=submit(customer);
  assertNotEquals(baseline,changed);assertNotEquals(digest(baseline),digest(changed));projections(1);
  assertEquals(changed,submit(customer),"the new content is reused in turn");projections(1);
 }

 @Test void changedSourceSyncBuildsANewSnapshot(){
  p.db.update("INSERT INTO source_syncs VALUES (?,?,?,?,?,?,?)",UUID.randomUUID().toString(),customer.tenantId(),PACKAGE,VERSION,"TEST_ONLY-sync",p.json.write(Map.of("syncId","TEST_ONLY-sync-1")),PlatformService.now());
  assertNotEquals(baseline,submit(customer));projections(1);
 }

 @Test void onlyReadyBusinessSnapshotsAreReused(){
  int built=0;
  for(String status:List.of("INVALID","FAILED","PENDING")){
   var excluded=sameContent();p.db.update("UPDATE data_snapshots SET status='"+status+"' WHERE tenant_id=? AND digest=?",customer.tenantId(),digest(baseline));
   assertFalse(excluded.contains(submit(customer)),status+" snapshots are never reused");projections(++built);
  }
  var excluded=sameContent();editPayloads(payload->payload.put("purpose","CANDIDATE_EVALUATION"));
  assertFalse(excluded.contains(submit(customer)),"candidate evaluation snapshots are never reused");projections(++built);
 }

 @Test void controlGateIsReassessedAndMustStillBeEligible(){
  // Stored engine validation that no longer passes the gate (legacy protocol) is not reused, even though the row is READY.
  editPayloads(payload->{var semantic=new LinkedHashMap<String,Object>(map(payload.get("semantic")));semantic.put("validation",Map.of("valid",true,"controlProtocol","uap.semantic-controls/0"));payload.put("semantic",semantic);});
  assertNotEquals(baseline,submit(customer));projections(1);
 }

 @Test void snapshotsProjectedBeforeThisCoreStartedAreNotReused(){
  p.db.update("UPDATE data_snapshots SET created_at='2000-01-01T00:00:00Z' WHERE tenant_id=? AND digest=?",customer.tenantId(),digest(baseline));
  String fresh=submit(customer);assertNotEquals(baseline,fresh);projections(1);
  assertEquals(fresh,submit(customer));projections(1);
 }
 @Test void explicitSnapshotsAlwaysBuildNew(){
  String explicit=str(p.createSnapshot(operator,PACKAGE,VERSION),"id");
  assertNotEquals(baseline,explicit);assertEquals(digest(baseline),digest(explicit));projections(1);
  assertEquals(0,reusedAudits(explicit));
 }
}
