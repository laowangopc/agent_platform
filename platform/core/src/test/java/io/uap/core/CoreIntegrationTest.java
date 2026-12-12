package io.uap.core;
import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import static org.springframework.test.web.servlet.request.MockMvcRequestBuilders.*;
import static org.springframework.test.web.servlet.result.MockMvcResultMatchers.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.autoconfigure.web.servlet.AutoConfigureMockMvc;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.web.servlet.MockMvc;
import org.springframework.http.MediaType;

/** Core tests stub the remote engines. Real engine qualification is separate. */
@SpringBootTest(properties={
 "spring.datasource.url=jdbc:h2:mem:core-tests;DB_CLOSE_DELAY=-1",
 "uap.dev-token=test-token-not-production",
 "uap.service-token=test-service-token-not-production",
 "uap.outbox-enabled=false"})
@AutoConfigureMockMvc
class CoreIntegrationTest {
 @Autowired PlatformService p; @Autowired RunService runs; @Autowired Json json; @Autowired MockMvc http;
 @Autowired BusinessApplicationService business;
 @MockitoBean RemoteServices remote;
 Identity admin=new Identity("tenant-a","builder-a",Set.of("ADMIN"));
 Identity other=new Identity("tenant-b","builder-b",Set.of("ADMIN"));
 @BeforeEach void setUp(){
  for(String table:List.of("business_action_commands","tabular_imports","artifact_revisions","report_artifacts","approval_bindings","agent_runs","mapping_object_ownership","source_syncs","projection_outbox","business_objects","data_snapshots","domain_packages","access_policies","data_connections","audit_events"))p.db.update("DELETE FROM "+table);
  reset(remote);
  // Control-plane stub only; full form semantics are defined in Worker tests.
  when(remote.worker(eq("/contracts/validate-business-input"),anyMap())).thenReturn(Map.of("valid",true));
  when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenAnswer(inv->{Map<String,Object> body=inv.getArgument(1);var pkg=map(body.get("package"));var used=new TreeSet<String>();for(var sk:list(pkg.get("skills")))for(Object tool:PlatformService.array(sk.get("toolIds")))used.add(tool.toString());for(var action:list(pkg.get("actions")))used.add(str(action,"toolId"));var specs=new ArrayList<Map<String,Object>>();for(String tool:used){if(!Set.of("decision.evaluate","fixture.write").contains(tool))throw ApiException.bad("Unknown fixture capability");specs.add(Map.of("id",tool,"effect",tool.equals("fixture.write")?"write":"read","approvalPolicy",tool.equals("fixture.write")?"human":"none","configDigest",json.hash("fixture:"+tool)));}return Map.of("valid",true,"capabilities",specs,"engine","STUB_CORE_TEST");});
  when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true,"engine","STUB_CORE_TEST"));
  when(remote.semantic(eq("/snapshot"),anyMap())).thenAnswer(inv->{Map<String,Object> body=inv.getArgument(1);return Map.of("id",body.get("id"),"status","READY","consistent",true,"validation",Map.of("valid",true),"engine","STUB_CORE_TEST");});
  when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(Map.of("id","threshold","status","pass","engine","STUB_CORE_TEST")),"engine",Map.of("name","STUB_CORE_TEST")));
  when(remote.worker(eq("/execute"),anyMap())).thenReturn(Map.of("status","COMPLETED","result",Map.of("summary","Core test only","facts",List.of(),"decisions",List.of(),"citations",List.of(),"limitations",List.of("Engine stub"),"modelUsed",false),"reportHtml","<!doctype html><html><body>Core test only</body></html>","evidence",Map.of("testOnly",true)));
 }
 Map<String,Object> pkg(){return new LinkedHashMap<>(Map.of(
  "id","test-domain","version","1.0.0","name","Synthetic integration fixture",
  "ontology",Map.of("turtle","@prefix ex: <urn:uap:test-domain:> . ex:Record a <http://www.w3.org/2002/07/owl#Class> .","shapes",""),
  "objectTypes",List.of(Map.of("id","Record","name","Record","fields",List.of(Map.of("name","amount","type","number","required",true)))),
  "seedObjects",List.of(Map.of("type","Record","id","record-1","values",Map.of("amount",12))),
  "rules",List.of(Map.of("id","threshold","name","threshold","expression","amount > 10")),
  "skills",List.of(Map.of("id","evaluate","name","Evaluate","toolIds",List.of("decision.evaluate"))),
  "agents",List.of(Map.of("id","analyst","name","Analyst","skillIds",List.of("evaluate"))),
  "tests",List.of(Map.of("id","positive","inputs",Map.of("amount",12),"expectedDecisions",Map.of("threshold","pass")))));}
 void published(){p.importPackage(admin,pkg());p.publish(admin,"test-domain","1.0.0");p.seed(admin,"test-domain","1.0.0");}
 Map<String,Object> snap(){return p.createSnapshot(admin,"test-domain","1.0.0");}
 Map<String,Object> request(String snapshot){return new LinkedHashMap<>(Map.of("packageId","test-domain","version","1.0.0","snapshotId",snapshot,"agentId","analyst","prompt","Evaluate synthetic records","inputs",Map.of("amount",12),"mode","deterministic"));}
 void storedSnapshot(String sid,String tenant,String version,String status,String payload){p.db.update("INSERT INTO data_snapshots(id,tenant_id,package_id,package_version,status,payload,turtle,digest,created_at) VALUES (?,?,?,?,?,?,?,? ,?)",sid,tenant,"test-domain",version,status,payload,"unused graph",json.hash(payload),"2026-10-27T12:00:00Z");}
 Map<String,Object> snapshotData(String sid,String objectId,String purpose){return new LinkedHashMap<>(Map.of("id",sid,"packageId","test-domain","version","1.0.0","purpose",purpose,"sourceMode","mock","objects",List.of(Map.of("id",objectId,"type","Record","values",Map.of("amount",12)))));}
 @Test void latestSnapshotSkipsUnauthorizedAndCandidatePagesAndNeverHydratesOldHistory(){
  published();storedSnapshot("a-allowed",admin.tenantId(),"1.0.0","READY",json.write(snapshotData("a-allowed","record-1","BUSINESS")));
  for(int i=0;i<40;i++)storedSnapshot("z-"+String.format("%03d",i),admin.tenantId(),"1.0.0","READY",json.write(snapshotData("z-"+String.format("%03d",i),i%2==0?"hidden":"record-1",i%2==0?"BUSINESS":"CANDIDATE_EVALUATION")));
  // Invalid payloads prove irrelevant versions, failed snapshots and older results are not hydrated.
  storedSnapshot("zz-other-version",admin.tenantId(),"0.9.0","READY","not-json");storedSnapshot("zz-failed",admin.tenantId(),"1.0.0","FAILED","not-json");storedSnapshot("0-old-history",admin.tenantId(),"1.0.0","READY","not-json");storedSnapshot("zz-other-tenant",other.tenantId(),"1.0.0","READY","not-json");
  p.governance.put(admin,"scoped-reader",Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"objectIds",Map.of("Record",List.of("record-1")))));
  var reader=new Identity(admin.tenantId(),"scoped-reader",Set.of("READER"));var result=business.latestSnapshot(reader,"test-domain","1.0.0");assertEquals("a-allowed",result.get("id"));assertFalse(result.containsKey("objects"));assertEquals("mock",result.get("sourceMode"));
 }
 @Test void snapshotListIsCompactButAuthorizedDetailKeepsTheCompleteGraph(){
  published();var data=snapshotData("graph-snapshot","record-1","BUSINESS");for(String key:List.of("datasetTrig","objectTurtle","shapes"))data.put(key,"x".repeat(300000));data.put("resolvedOntologyManifest",Map.of("fixture","retained in detail"));storedSnapshot("graph-snapshot",admin.tenantId(),"1.0.0","READY",json.write(data));
  var summary=p.snapshots(admin,"test-domain").getFirst();assertTrue(json.write(summary).length()<2000);assertFalse(summary.containsKey("datasetTrig"));assertFalse(summary.containsKey("objects"));assertEquals(300000,str(p.snapshot(admin,"graph-snapshot"),"datasetTrig").length());
 }
 @Test void latestSnapshotRechecksCurrentFieldPermissionsAndRevocation(){
  published();var pkg=p.rawPackage(admin,"test-domain","1.0.0");list(list(pkg.get("objectTypes")).getFirst().get("fields")).getFirst().put("readRoles",List.of("BUILDER","ADMIN"));p.db.update("UPDATE domain_packages SET payload=? WHERE tenant_id=? AND package_id='test-domain'",json.write(pkg),admin.tenantId());
  storedSnapshot("sensitive",admin.tenantId(),"1.0.0","READY",json.write(snapshotData("sensitive","record-1","BUSINESS")));var reader=new Identity(admin.tenantId(),"reader",Set.of("READER"));assertTrue(business.latestSnapshot(reader,"test-domain","1.0.0").isEmpty());assertEquals("sensitive",business.latestSnapshot(admin,"test-domain","1.0.0").get("id"));
  p.governance.put(admin,admin.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",false)));assertTrue(business.latestSnapshot(admin,"test-domain","1.0.0").isEmpty());
 }
 @Test void newBusinessTaskUsesCurrentRecordsAndKeepsHistoricalSnapshot(){
  published();var original=snap();
  p.updateObject(admin,"test-domain","1.0.0","Record","record-1",Map.of("expectedVersion",1,"values",Map.of("amount",99)),false);
  var task=business.task(admin,"test-domain",Map.of("prompt","Evaluate the current synthetic record","inputs",Map.of()));
  var run=runs.get(admin,str(task,"id"));var current=p.snapshot(admin,str(run,"snapshotId"));
  assertNotEquals(original.get("id"),current.get("id"));
  assertEquals(99,map(list(current.get("objects")).getFirst().get("values")).get("amount"));
  assertEquals(12,map(list(p.snapshot(admin,str(original,"id")).get("objects")).getFirst().get("values")).get("amount"));
 }
 @Test void businessPageProjectionHidesRestrictedQueriesAndRetainsEmptyCustomLayouts(){
  var definition=pkg();definition.put("objectTypes",List.of(
   Map.of("id","Record","fields",List.of(Map.of("name","amount","type","number","required",true),Map.of("name","privateNote","type","string","readRoles",List.of("ADMIN")))),
   Map.of("id","Restricted","policy",Map.of("readRoles",List.of("ADMIN")),"fields",List.of(Map.of("name","value","type","string")))));
  definition.put("pages",List.of(
   Map.of("id","private-query","name","Private","kind","list","objectType","Record","query",Map.of("filter",Map.of("privateNote","private-query-marker"))),
   Map.of("id","private-id","name","Private record","kind","list","objectType","Record","query",Map.of("objectId","private-object-marker")),
   Map.of("id","custom","name","Custom","kind","list","objectType","Record","layout",List.of(
    Map.of("id","review","component","text","text","private-review-marker","roles",List.of("REVIEWER")),
    Map.of("id","filtered","component","table","binding",Map.of("filter",Map.of("privateNote","private-component-marker"))),
    Map.of("id","restricted","component","table","binding",Map.of("objectType","Restricted"))))));
  p.importPackage(admin,definition);p.publish(admin,"test-domain","1.0.0");p.seed(admin,"test-domain","1.0.0");snap();
  var operator=new Identity(admin.tenantId(),"page-operator",Set.of("OPERATOR"));p.governance.put(admin,operator.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"objectIds",Map.of("Record",List.of("record-1")))));
  var runtime=business.runtime(operator,"test-domain");String encoded=json.write(runtime);
  for(String marker:List.of("private-query-marker","private-object-marker","private-review-marker","private-component-marker"))assertFalse(encoded.contains(marker));
  var pages=list(runtime.get("pages"));assertEquals(1,pages.size());assertEquals("custom",pages.getFirst().get("id"));assertEquals(true,pages.getFirst().get("customLayout"));assertTrue(list(pages.getFirst().get("layout")).isEmpty());
 }
 @Test void businessSubmissionRetryReusesTheOriginalTaskAndSnapshot(){
  var definition=pkg();definition.put("actions",List.of(Map.of("id","save","name","Save","effect","write","requiresApproval",true,"toolId","fixture.write","inputSchema",Map.of("type","object"))));
  p.importPackage(admin,definition);p.publish(admin,"test-domain","1.0.0");p.seed(admin,"test-domain","1.0.0");snap();
  var input=Map.<String,Object>of("idempotencyKey","synthetic-business-retry-001","inputs",Map.of("value",12));
  var first=business.execute(admin,"test-domain","1.0.0","action","save",input);var original=runs.get(admin,str(first,"id"));
  int snapshots=p.db.queryForObject("SELECT COUNT(*) FROM data_snapshots",Integer.class);
  p.updateObject(admin,"test-domain","1.0.0","Record","record-1",Map.of("expectedVersion",1,"values",Map.of("amount",99)),false);
  var again=business.execute(admin,"test-domain","1.0.0","action","save",input);
  assertEquals(first.get("id"),again.get("id"));assertEquals(original.get("snapshotId"),runs.get(admin,str(again,"id")).get("snapshotId"));
  assertEquals(snapshots,p.db.queryForObject("SELECT COUNT(*) FROM data_snapshots",Integer.class));
  assertEquals(1,p.db.queryForObject("SELECT COUNT(*) FROM agent_runs",Integer.class));
  var changed=new LinkedHashMap<String,Object>(input);changed.put("inputs",Map.of("value",13));
  assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->business.execute(admin,"test-domain","1.0.0","action","save",changed)).code);
  verify(remote,never()).worker(eq("/actions/execute"),anyMap());
 }
 @Test void concurrentBusinessSubmissionsCreateOnlyOneTask() throws Exception {
  var definition=pkg();definition.put("actions",List.of(Map.of("id","save","name","Save","effect","write","requiresApproval",true,"toolId","fixture.write","inputSchema",Map.of("type","object"))));
  p.importPackage(admin,definition);p.publish(admin,"test-domain","1.0.0");p.seed(admin,"test-domain","1.0.0");snap();
  var input=Map.<String,Object>of("idempotencyKey","synthetic-business-concurrent-001","inputs",Map.of());
  try(var pool=java.util.concurrent.Executors.newFixedThreadPool(2)){
   var start=new java.util.concurrent.CountDownLatch(1);var futures=new ArrayList<java.util.concurrent.Future<Map<String,Object>>>();
   for(int i=0;i<2;i++)futures.add(pool.submit(()->{start.await();return business.execute(admin,"test-domain","1.0.0","action","save",input);}));
   start.countDown();var first=futures.getFirst().get(20,java.util.concurrent.TimeUnit.SECONDS);var second=futures.getLast().get(20,java.util.concurrent.TimeUnit.SECONDS);
   assertEquals(first.get("id"),second.get("id"));
  }
  assertEquals(1,p.db.queryForObject("SELECT COUNT(*) FROM agent_runs",Integer.class));
  assertEquals(1,p.db.queryForObject("SELECT COUNT(*) FROM business_action_commands",Integer.class));
  verify(remote,never()).worker(eq("/actions/execute"),anyMap());
 }
 @Test void failedTaskTransactionDoesNotLeaveAClaimedSubmissionIdentifier(){
  var command=business.commands.bind(Map.of("id","test-domain","version","1.0.0","digest","a".repeat(64)),"save",Map.of("idempotencyKey","synthetic-rollback-command-001","inputs",Map.of()));
  assertThrows(IllegalStateException.class,()->p.tx.execute(state->{business.commands.reserve(admin,command,"not-committed");throw new IllegalStateException("synthetic transaction failure");}));
  assertTrue(business.commands.find(admin,command).isEmpty());
 }
 @Test void commandOwnershipAndUnknownEffectsNeverCreateAReplacementTask(){
  var definition=pkg();definition.put("actions",List.of(Map.of("id","save","name","Save","effect","write","requiresApproval",true,"toolId","fixture.write","inputSchema",Map.of("type","object"))));
  p.importPackage(admin,definition);p.publish(admin,"test-domain","1.0.0");p.seed(admin,"test-domain","1.0.0");snap();
  var input=Map.<String,Object>of("idempotencyKey","synthetic-business-unknown-001","inputs",Map.of());
  var first=business.execute(admin,"test-domain","1.0.0","action","save",input);p.db.update("UPDATE agent_runs SET status='UNKNOWN_EFFECT' WHERE id=?",first.get("id"));
  var repeated=business.execute(admin,"test-domain","1.0.0","action","save",input);assertEquals(first.get("id"),repeated.get("id"));assertEquals("UNKNOWN_EFFECT",repeated.get("status"));
  var peer=new Identity(admin.tenantId(),"peer",Set.of("OPERATOR"));
  assertEquals("IDEMPOTENCY_CONFLICT",assertThrows(ApiException.class,()->business.execute(peer,"test-domain","1.0.0","action","save",input)).code);
  assertEquals(1,p.db.queryForObject("SELECT COUNT(*) FROM agent_runs",Integer.class));verify(remote,never()).worker(eq("/actions/execute"),anyMap());
 }
 @Test void businessTaskHistoryIsAuthorizedAndDoesNotExposeAuditDetails(){
  published();snap();var task=business.task(admin,"test-domain",Map.of("prompt","History example","inputs",Map.of()));String taskId=str(task,"id");
  p.audit(admin,"RUN_COMPLETED",taskId,Map.of("credential","private-audit-marker","internalMessage","must-not-be-shown"));
  var detail=business.getTask(admin,taskId);var history=list(detail.get("history"));
  assertFalse(history.isEmpty());assertEquals(detail.get("status"),history.getLast().get("status"));
  assertFalse(json.write(detail).contains("private-audit-marker"));assertFalse(json.write(detail).contains("must-not-be-shown"));
  var peer=new Identity(admin.tenantId(),"unrelated-operator",Set.of("OPERATOR"));
  assertThrows(ApiException.class,()->business.getTask(peer,taskId));
 }
 @Test void businessTaskDoesNotFallBackToOldDataWhenCurrentValidationFails(){
  published();var original=snap();clearInvocations(remote);
  // Current data differs from the READY snapshot (a new source sync), so the task must validate it afresh; an unchanged
  // content digest would reuse the READY snapshot instead (PlatformService.reusableSnapshot, SnapshotReuseTest).
  p.db.update("INSERT INTO source_syncs VALUES (?,?,?,?,?,?,?)",java.util.UUID.randomUUID().toString(),admin.tenantId(),"test-domain","1.0.0","TEST_ONLY-sync",p.json.write(Map.of("syncId","TEST_ONLY-current-change")),PlatformService.now());
  when(remote.semantic(eq("/snapshot"),anyMap())).thenReturn(Map.of("status","INVALID","consistent",false,"validation",Map.of("valid",false)));
  var failure=assertThrows(ApiException.class,()->business.task(admin,"test-domain",Map.of("prompt","Use current data","inputs",Map.of())));
  assertEquals(409,failure.status);assertEquals("READY_SNAPSHOT_REQUIRED",failure.code);
  assertEquals(0,p.db.queryForObject("SELECT COUNT(*) FROM agent_runs",Integer.class));
  assertEquals("READY",p.snapshot(admin,str(original,"id")).get("status"));
  verify(remote,never()).worker(eq("/execute"),anyMap());
 }
 @Test void actionReceiptCautionDoesNotClaimExecutionIsStillPending(){
  String caution=business.businessLimitation("The external action receipt and immutable snapshot are distinct evidence; this report does not refresh source state or confer business approval");
  assertFalse(caution.contains("尚待"));assertFalse(caution.contains("尚未执行"));assertTrue(caution.contains("回执"));
  var result=runs.actionResult(Map.of(),Map.of("objects",List.of()),Map.of("decisions",List.of()));
  assertEquals("业务操作结果已记录，请结合回执核对实际结果。",result.get("summary"));
 }
 @Test void authenticationAndIdentityHeadersAreNotTrusted()throws Exception{
  http.perform(get("/api/health")).andExpect(status().isOk());
  http.perform(get("/api/packages").header("X-Tenant-Id","tenant-a").header("X-Role","ADMIN")).andExpect(status().isUnauthorized());
  http.perform(get("/api/me").header("Authorization","Bearer test-token-not-production").header("X-Tenant-Id","attacker")).andExpect(status().isOk()).andExpect(jsonPath("$.tenantId").value("local"));
 }
 @Test void tenantIsolationAppliesToPackagesObjectsSnapshotsRunsArtifacts(){published();assertTrue(p.packages(other).isEmpty());assertEquals(404,assertThrows(ApiException.class,()->p.packageData(other,"test-domain","1.0.0")).status);var snapshot=snap();assertEquals(404,assertThrows(ApiException.class,()->p.snapshot(other,str(snapshot,"id"))).status);var run=runs.create(admin,request(str(snapshot,"id")));assertEquals(404,assertThrows(ApiException.class,()->runs.get(other,str(run,"id"))).status);assertEquals(404,assertThrows(ApiException.class,()->runs.artifact(other,str(run,"artifactId"))).status);}
 @Test void publishedVersionsAreImmutableAndRollbackCreatesDraft(){published();assertThrows(org.springframework.dao.DuplicateKeyException.class,()->p.importPackage(admin,pkg()));assertEquals(409,assertThrows(ApiException.class,()->p.importSkills(admin,Map.of("packageId","test-domain","version","1.0.0","skills",List.of(),"expectedDigest",p.packageData(admin,"test-domain","1.0.0").get("digest")))).status);var rollback=p.rollback(admin,"test-domain","1.0.0",Map.of("newVersion","1.0.1"));assertEquals("DRAFT",rollback.get("status"));assertEquals("PUBLISHED",p.packageData(admin,"test-domain","1.0.0").get("status"));}
 @Test void goldenFailuresBlockPublicationAndRemainVisible(){p.importPackage(admin,pkg());when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(Map.of("id","threshold","status","fail"))));assertEquals(422,assertThrows(ApiException.class,()->p.publish(admin,"test-domain","1.0.0")).status);var data=p.packageData(admin,"test-domain","1.0.0");assertEquals("DRAFT",data.get("status"));assertEquals(false,map(data.get("validation")).get("valid"));}
 @Test void optimisticConcurrencyAndSnapshotRevisions(){published();var s1=snap();p.updateObject(admin,"test-domain","1.0.0","Record","record-1",Map.of("expectedVersion",1,"values",Map.of("amount",22)),false);assertEquals(409,assertThrows(ApiException.class,()->p.updateObject(admin,"test-domain","1.0.0","Record","record-1",Map.of("expectedVersion",1,"values",Map.of("amount",99)),false)).status);var s2=snap();assertEquals(12,list(p.snapshot(admin,str(s1,"id")).get("objects")).getFirst().get("values") instanceof Map<?,?> val?val.get("amount"):null);assertNotEquals(s1.get("digest"),s2.get("digest"));assertEquals(2L,((Number)map(s2.get("sourceWatermarks")).get("Record/record-1")).longValue());}
 @Test void requiredFieldsAndMutationRolesAreEnforced(){published();assertEquals(403,assertThrows(ApiException.class,()->p.createObject(new Identity("tenant-a","reader",Set.of("READER")),"test-domain","1.0.0","Record",Map.of("id","x","values",Map.of("amount",1)))).status);assertEquals(400,assertThrows(ApiException.class,()->p.createObject(admin,"test-domain","1.0.0","Record",Map.of("id","x","values",Map.of()))).status);}
 @Test void humanApprovalIsRecordedAndCannotRaceOrBypass(){var draft=pkg();draft.put("skills",List.of(Map.of("id","evaluate","name","Write fixture","toolIds",List.of("fixture.write"))));draft.put("actions",List.of(Map.of("id","write-record","effect","write","requiresApproval",true,"toolId","fixture.write")));p.importPackage(admin,draft);p.publish(admin,"test-domain","1.0.0");var run=runs.create(admin,request(str(snap(),"id")));assertEquals("WAITING_APPROVAL",run.get("status"));verify(remote,never()).worker(eq("/execute"),anyMap());assertEquals(409,assertThrows(ApiException.class,()->runs.resume(admin,str(run,"id"))).status);runs.approve(admin,str(run,"id"),Map.of("decision","approve","expectedRevision",1));assertEquals(409,assertThrows(ApiException.class,()->runs.approve(admin,str(run,"id"),Map.of("decision","reject","expectedRevision",1))).status);assertEquals("COMPLETED",runs.resume(admin,str(run,"id")).get("status"));}
 @Test void approvalPolicyAllowsExplicitAutoWriteAndManualWrite(){var pkg=pkg();pkg.put("actions",List.of(Map.of("id","write-record","name","Write","effect","write","requiresApproval",false,"toolId","decision.evaluate")));p.importPackage(admin,pkg);assertFalse(runs.requiresApproval(pkg,list(pkg.get("agents")).getFirst()));pkg.put("actions",List.of(Map.of("id","write-record","name","Write","effect","write","requiresApproval",true,"toolId","decision.evaluate")));assertTrue(runs.requiresApproval(pkg,list(pkg.get("agents")).getFirst()));}
 @Test void failedServicesAndUnknownEffectsAreNeverSuccessfulRuns(){published();var request=request(str(snap(),"id"));request.put("mode","model");when(remote.worker(eq("/execute"),anyMap())).thenThrow(new ApiException(503,"MODEL_NOT_CONFIGURED","Configure model gateway"));var run=runs.create(admin,request);assertEquals("FAILED",run.get("status"));assertEquals("",run.get("artifactId"));assertEquals("MODEL_NOT_CONFIGURED",map(run.get("error")).get("code"));assertEquals(409,assertThrows(ApiException.class,()->runs.resume(admin,str(run,"id"))).status);}
 @Test void reportEvidenceBindsPackageSnapshotAndSourceWatermarks(){published();var snap=snap();var run=runs.create(admin,request(str(snap,"id")));assertEquals("COMPLETED",run.get("status"));var evidence=json.read(p.text(runs.artifact(admin,str(run,"artifactId")),"evidence"));assertEquals(snap.get("digest"),evidence.get("snapshotDigest"));assertEquals(snap.get("packageDigest"),evidence.get("packageDigest"));assertEquals(snap.get("sourceWatermarks"),map(evidence.get("context")).get("sourceWatermarks"));}
 @Test void runListOmitsLargeBodiesWhileAuthorizedDetailsRemainComplete(){
  published();var run=runs.create(admin,request(str(snap(),"id")));String rid=str(run,"id"),body="SYNTHETIC-LARGE-REPORT-".repeat(10000);
  var result=Map.of("result",Map.of("summary","摘要".repeat(1000),"facts",List.of(Map.of("body",body)),"modelUsed",false),"reportHtml","<html>"+body+"</html>","execution",Map.of("inputs",body),"workflow",Map.of("status","COMPLETED","outputs",Map.of("body",body)),"actionReceipt",Map.of("body",body));
  p.db.update("UPDATE agent_runs SET result_payload=? WHERE id=?",json.write(result),rid);
  var listed=runs.list(admin);assertEquals(1,listed.size());var brief=listed.getFirst();
  assertEquals(rid,brief.get("id"));assertEquals(run.get("artifactId"),brief.get("artifactId"));assertEquals("COMPLETED",brief.get("status"));assertEquals(false,map(brief.get("result")).get("modelUsed"));
  assertEquals(512,str(map(brief.get("result")),"summary").length());assertEquals(Map.of("status","COMPLETED"),brief.get("workflow"));
  assertFalse(brief.containsKey("reportHtml"));assertFalse(brief.containsKey("execution"));assertFalse(brief.containsKey("actionReceipt"));assertFalse(map(brief.get("result")).containsKey("facts"));assertTrue(json.write(listed).length()<3000);
  var detail=runs.get(admin,rid);assertEquals("<html>"+body+"</html>",detail.get("reportHtml"));assertEquals(body,map(list(map(detail.get("result")).get("facts")).getFirst()).get("body"));assertEquals(body,map(detail.get("execution")).get("inputs"));
 }
 @Test void runListStillChecksOwnerTenantPackageAndSnapshotObjectScope(){
  published();var run=runs.create(admin,request(str(snap(),"id")));assertEquals(1,runs.list(admin).size());assertTrue(runs.list(other).isEmpty());
  var bystander=new Identity(admin.tenantId(),"list-bystander",Set.of("OPERATOR"));assertTrue(runs.list(bystander).isEmpty());assertEquals(404,assertThrows(ApiException.class,()->runs.get(bystander,str(run,"id"))).status);
  var packageRestricted=new Identity(admin.tenantId(),"list-package-reviewer",Set.of("REVIEWER"));p.governance.put(admin,packageRestricted.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"packageIds",List.of())));assertTrue(runs.list(packageRestricted).isEmpty());
  var objectRestricted=new Identity(admin.tenantId(),"list-object-reviewer",Set.of("REVIEWER"));p.governance.put(admin,objectRestricted.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"objectIds",Map.of("Record",List.of()))));assertTrue(runs.list(objectRestricted).isEmpty());assertEquals(403,assertThrows(ApiException.class,()->runs.get(objectRestricted,str(run,"id"))).status);
 }
 @Test void inconsistentSnapshotsCannotBeUsedForRuns(){published();doReturn(Map.of("status","INVALID","consistent",false,"validation",Map.of("valid",false))).when(remote).semantic(eq("/snapshot"),anyMap());var s=snap();assertEquals("INVALID",s.get("status"));assertEquals(409,assertThrows(ApiException.class,()->runs.create(admin,request(str(s,"id")))).status);}
 @Test void openApiIsRealAndAuthenticated()throws Exception{http.perform(get("/api/openapi")).andExpect(status().isUnauthorized());http.perform(get("/api/openapi").header("Authorization","Bearer test-token-not-production")).andExpect(status().isOk()).andExpect(jsonPath("$.openapi").exists()).andExpect(jsonPath("$.paths['/api/runs']").exists()).andExpect(jsonPath("$.paths['/api/events']").exists());}
 @Test void sseReplayCursorRoundTripsAndRejectsMalformedValues(){String timestamp="2026-10-23T12:00:00Z";assertArrayEquals(new String[]{timestamp,"event-1"},EventStreamController.decode(EventStreamController.encode(timestamp,"event-1")));assertEquals(400,assertThrows(ApiException.class,()->EventStreamController.decode("malformed")).status);}
 @Test void workflowsRejectUnreachableNodesAndUnboundedCycles(){var indexes=Map.of("rules",Set.of("threshold"),"skills",Set.of("evaluate"),"agents",Set.of("analyst"),"actions",Set.<String>of());var unreachable=Map.<String,Object>of("id","bad","nodes",List.of(Map.of("id","start","type","start","next",List.of("end")),Map.of("id","orphan","type","end","next",List.of()),Map.of("id","end","type","end","next",List.of())));assertThrows(ApiException.class,()->WorkflowValidator.validate(unreachable,indexes));var cycleNode=new LinkedHashMap<String,Object>(Map.of("id","loop","type","condition","next",List.of(),"expression","amount > 10","onTrue","loop","onFalse","end"));var workflow=Map.<String,Object>of("id","cycle","nodes",List.of(Map.of("id","start","type","start","next",List.of("loop")),cycleNode,Map.of("id","end","type","end","next",List.of())));assertThrows(ApiException.class,()->WorkflowValidator.validate(workflow,indexes));cycleNode.put("maxIterations",3);assertDoesNotThrow(()->WorkflowValidator.validate(workflow,indexes));}
 @Test void snapshotBindingsOverrideUserInputsAndRetainUnknown(){var pkg=pkg();pkg.put("inputBindings",List.of(Map.of("name","total","expression","sum(objects.values.amount)"),Map.of("name","missing","expression","null")));var snap=Map.<String,Object>of("id","snapshot-binding-test","digest","digest","objects",List.of(Map.of("values",Map.of("amount",12))));when(remote.semantic(eq("/decide"),anyMap())).thenAnswer(inv->{Map<String,Object> body=inv.getArgument(1);String ruleId=str(list(body.get("rules")).getFirst(),"id");var decision=new LinkedHashMap<String,Object>();decision.put("id",ruleId);decision.put("status",ruleId.equals("binding-total")?"pass":"unknown");decision.put("value",ruleId.equals("binding-total")?12:null);return Map.of("decisions",List.of(decision));});var bound=runs.bindInputs(pkg,snap,Map.of("total",999,"missing",888));assertEquals(12,map(bound.get("inputs")).get("total"));assertTrue(map(bound.get("inputs")).containsKey("missing"));assertNull(map(bound.get("inputs")).get("missing"));assertEquals("unknown",list(bound.get("evidence")).get(1).get("status"));assertEquals(true,list(bound.get("evidence")).getFirst().get("overrodeRequestInput"));}
 @Test void objectReferenceFieldsProjectToRelationships(){var pkg=pkg();var type=new LinkedHashMap<String,Object>(list(pkg.get("objectTypes")).getFirst());type.put("fields",List.of(Map.of("name","parent","type","string","required",false,"refType","Record")));pkg.put("objectTypes",List.of(type));String ttl=p.turtle(pkg,List.of(Map.of("id","child","type","Record","values",Map.of("parent","parent"))));assertTrue(ttl.contains("<urn:uap:test-domain:parent> <urn:uap:test-domain:Record/parent>"));}
}
