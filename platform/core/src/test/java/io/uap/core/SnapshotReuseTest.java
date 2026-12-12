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
 // Unknown identities by default (current() and record() return null), as in development: only same-process reuse.
 @MockitoBean SnapshotReuseIdentity identity;
 Identity admin,operator,customer;
 static final String PACKAGE="snapshot-reuse-sample",VERSION="1.0.0",AGENT="assistant";

 @BeforeEach void fixtures(){
  String tenant="snapshot-reuse-"+UUID.randomUUID();
  admin=new Identity(tenant,"admin",Set.of("ADMIN"));operator=new Identity(tenant,"operator",Set.of("OPERATOR"));
  customer=new Identity(tenant,"customer",Set.of("BUSINESS_USER"));
  reset(remote);reset(identity);unknownIdentity();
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
  assertEquals(Set.of("digest","matchedBy"),audit.keySet(),"the audit records the digest and how the snapshot qualified only");
  assertEquals(digest(baseline),audit.get("digest"));assertEquals("process",audit.get("matchedBy"));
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
  // Identities unknown (the default here): a snapshot from before this process is not reused.
  p.db.update("UPDATE data_snapshots SET created_at='2000-01-01T00:00:00Z' WHERE tenant_id=? AND digest=?",customer.tenantId(),digest(baseline));
  String fresh=submit(customer);assertNotEquals(baseline,fresh);projections(1);
  assertEquals(fresh,submit(customer));projections(1);
 }
 @Test void explicitSnapshotsAlwaysBuildNew(){
  String explicit=str(p.createSnapshot(operator,PACKAGE,VERSION),"id");
  assertNotEquals(baseline,explicit);assertEquals(digest(baseline),digest(explicit));projections(1);
  assertEquals(0,reusedAudits(explicit));
 }

 // Mockito would answer an empty map; null is what SnapshotReuseIdentity returns for unknown identities.
 void unknownIdentity(){when(identity.current()).thenReturn(null);when(identity.record(anyMap())).thenReturn(null);}
 static final String CORE="sha256:"+"1".repeat(64),ENGINE="sha256:"+"2".repeat(64),STORE="00000000-0000-4000-8000-000000000001";
 static Map<String,Object> ids(String core,String engine,String store){var m=new LinkedHashMap<String,Object>();m.put("coreBuild",core);m.put("engineBuild",engine);m.put("snapshotStore",store);return m;}
 void projectedBefore(Map<String,Object> recorded){
  editPayloads(payload->payload.put("reuseIdentity",recorded));
  p.db.update("UPDATE data_snapshots SET created_at='2000-01-01T00:00:00Z' WHERE tenant_id=? AND digest=?",customer.tenantId(),digest(baseline));
 }
 String lastReuseMatch(String sid){return str(p.json.read(p.text(p.one("SELECT details FROM audit_events WHERE resource_id=? AND action_name='SNAPSHOT_REUSED' ORDER BY created_at DESC LIMIT 1",sid),"details")),"matchedBy");}

 @Test void sameBuildsReuseAcrossRestartsAndInstances(){
  // Projected by an earlier Core process (or another Core instance) of the same Core build, engine build and engine store.
  projectedBefore(ids(CORE,ENGINE,STORE));when(identity.current()).thenReturn(ids(CORE,ENGINE,STORE));
  assertEquals(baseline,submit(customer));assertEquals(baseline,submit(operator));projections(0);
  assertEquals("build",lastReuseMatch(baseline));
 }

 @Test void anyChangedBuildOrEngineStoreProjectsAgain(){
  for(var now:List.of(ids("sha256:"+"9".repeat(64),ENGINE,STORE),ids(CORE,"sha256:"+"9".repeat(64),STORE),ids(CORE,ENGINE,"00000000-0000-4000-8000-000000000009"))){
   unknownIdentity();projectedBefore(ids(CORE,ENGINE,STORE));when(identity.current()).thenReturn(now);
   var before=sameContent();String fresh=submit(customer);assertFalse(before.contains(fresh),"changed identity "+now+" must not reuse");
  }
  projections(3);
 }

 @Test void aKnownDifferentIdentityIsNotReusedEvenWithinThisProcess(){
  // The engine was replaced while this Core kept running: same process, but the recorded engine build differs.
  editPayloads(payload->payload.put("reuseIdentity",ids(CORE,ENGINE,STORE)));
  when(identity.current()).thenReturn(ids(CORE,"sha256:"+"9".repeat(64),STORE));
  assertNotEquals(baseline,submit(customer));projections(1);
 }

 @Test void unknownCurrentIdentityFallsBackToThisProcessOnly(){
  // Engine health unreachable or Core not running from the delivery jar: current() is null.
  projectedBefore(ids(CORE,ENGINE,STORE));
  assertNotEquals(baseline,submit(customer));projections(1);
  editPayloads(payload->payload.put("reuseIdentity",ids(CORE,ENGINE,STORE)));
  p.db.update("UPDATE data_snapshots SET created_at=? WHERE id=?",PlatformService.now(),baseline);
  assertEquals(baseline,submit(customer));assertEquals("process",lastReuseMatch(baseline));projections(1);
 }

 @Test void snapshotsWithoutRecordedIdentityUseTheProcessRule(){
  when(identity.current()).thenReturn(ids(CORE,ENGINE,STORE));
  assertEquals(baseline,submit(customer),"created in this process before identities were recorded");assertEquals("process",lastReuseMatch(baseline));
  p.db.update("UPDATE data_snapshots SET created_at='2000-01-01T00:00:00Z' WHERE tenant_id=? AND digest=?",customer.tenantId(),digest(baseline));
  var before=sameContent();assertFalse(before.contains(submit(customer)),"older and without identity: not reused");projections(1);
 }

 @Test void newSnapshotsRecordTheIdentityTheEngineReported(){
  when(remote.semantic(eq("/snapshot"),anyMap())).thenAnswer(inv->{Map<String,Object> input=inv.getArgument(1);return Map.of("id",input.get("id"),"status","READY","consistent",true,"validation",Map.of("valid",true),"engineBuild",ENGINE,"snapshotStore",STORE);});
  when(identity.record(anyMap())).thenAnswer(inv->{Map<String,Object> projected=inv.getArgument(0);return ENGINE.equals(projected.get("engineBuild"))?ids(CORE,ENGINE,str(projected,"snapshotStore")):null;});
  p.updateObject(admin,PACKAGE,VERSION,"Record","record-1",Map.of("expectedVersion",1,"values",Map.of("amount",3)),false);
  String fresh=submit(customer);
  assertEquals(ids(CORE,ENGINE,STORE),map(p.json.read(p.text(p.one("SELECT payload FROM data_snapshots WHERE id=?",fresh),"payload")).get("reuseIdentity")));
  assertEquals(digest(fresh),p.text(p.one("SELECT digest FROM data_snapshots WHERE id=?",fresh),"digest"),"the recorded identity is outside the content digest");
 }
}
