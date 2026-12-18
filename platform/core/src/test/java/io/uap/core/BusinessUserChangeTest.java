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
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;

/**
 * 变更与工单 for accounts holding only BUSINESS_USER: they draft, submit, execute their own approved request and follow its
 * reconciliation; someone else always reviews it. Real H2 persistence and access control (no access-policy service, so the
 * in-process role gates apply); no live source system, model or engine.
 */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:business-change;DB_CLOSE_DELAY=-1",
 "uap.dev-token=business-change-not-production","uap.service-token=business-change-service-not-production",
 "uap.secret-key=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA=","uap.outbox-enabled=false","uap.async-enabled=false"})
class BusinessUserChangeTest {
 @Autowired CustomerChangeService changes;@Autowired PlatformService p;@Autowired CapabilityResolver capabilities;
 @MockitoSpyBean GovernanceService governance;
 @MockitoSpyBean RunService runs;
 @MockitoBean RemoteServices remote;
 final Identity builder=new Identity("change-tenant","builder",Set.of("ADMIN"));
 final Identity operator=new Identity("change-tenant","maker",Set.of("OPERATOR"));
 final Identity reviewer=new Identity("change-tenant","checker",Set.of("REVIEWER"));
 final Identity business=new Identity("change-tenant","bauser",Set.of("BUSINESS_USER"));
 final Identity otherBusiness=new Identity("change-tenant","bauser-2",Set.of("BUSINESS_USER"));
 @BeforeEach void setup(){
  for(String table:List.of("change_events","change_reviews","change_requests","change_evidence","change_templates","knowledge_documents","business_objects","data_snapshots","domain_packages","data_connections","access_policies","audit_events","approval_bindings","agent_runs"))p.db.update("DELETE FROM "+table);
  reset(remote);clearInvocations(runs);String now=PlatformService.now();
  var pkg=Map.of("id","change-fixture","version","1.0.0","name","Synthetic change control",
   "objectTypes",List.of(Map.of("id","SourceRecord","fields",List.of(Map.of("name","sourceId","type","string","required",true),Map.of("name","sourceVersion","type","integer","required",true))),Map.of("id","EvidenceItem","fields",List.of())),
   "actions",List.of(Map.of("id","update-record","effect","write","toolId","fixture.update","requiresApproval",false)),
   "capabilityBindings",List.of(Map.of("id","fixture.update","connectionId","fixture-source","connectionRevision",1,"effect","write")));
  String body=p.json.write(pkg);p.db.update("INSERT INTO domain_packages(tenant_id,package_id,version,name,status,payload,digest,created_at) VALUES (?,?,'1.0.0',?,'PUBLISHED',?,?,?)",builder.tenantId(),"change-fixture","Synthetic",body,p.json.hash(body),now);
  var snapshot=new LinkedHashMap<String,Object>();snapshot.put("id","change-snapshot");snapshot.put("packageId","change-fixture");snapshot.put("version","1.0.0");snapshot.put("sourceMode","mock");snapshot.put("digest",p.json.hash("snapshot"));snapshot.put("packageDigest",p.json.hash(body));snapshot.put("objects",List.of(Map.of("id","target-1","type","SourceRecord","revision",1,"values",Map.of("sourceId","source-1","sourceVersion",1)),Map.of("id","proof-1","type","EvidenceItem","revision",1,"values",Map.of("kind","proof","digest",p.json.hash("proof"),"validUntil","2030-12-31"))));
  p.db.update("INSERT INTO data_snapshots(id,tenant_id,package_id,package_version,status,digest,payload,turtle,created_at) VALUES (?,?,?,'1.0.0','READY',?,?,'',?)","change-snapshot",builder.tenantId(),"change-fixture",snapshot.get("digest"),p.json.write(snapshot),now);
  for(var object:Json.list(snapshot.get("objects")))p.db.update("INSERT INTO business_objects(tenant_id,package_id,package_version,object_type,object_id,payload,revision,projection_status,deleted,updated_at) VALUES (?,?,'1.0.0',?,?,?,1,'SYNCED',FALSE,?)",builder.tenantId(),"change-fixture",object.get("type"),object.get("id"),p.json.write(object.get("values")),now);
  connection("fixture-source","write");connection("fixture-effects","read");
 }
 void connection(String id,String effect){var config=new LinkedHashMap<String,Object>();config.put("sourceMode","mock");config.put("provider","fixture");config.put("effect",effect);config.put("requiresChangeControl",true);config.put("writeGuarantees",Map.of("atomicVersionCheck",true,"idempotency",true,"effectQuery",true));p.db.update("INSERT INTO data_connections(id,tenant_id,owner_subject,scope,payload,encrypted_secrets,revision,deleted,updated_at) VALUES (?,?,?,'shared',?,'',1,FALSE,?)",id,builder.tenantId(),builder.subject(),p.json.write(Map.of("adapter","http","config",config)),PlatformService.now());}
 Map<String,Object> definition(boolean external,boolean reviewed){var d=new LinkedHashMap<String,Object>();d.put("executionKind",external?"external_update":"work_item");d.put("allowedPackageIds",List.of("change-fixture"));d.put("allowSourceModes",List.of("mock"));d.put("requireCompleteEvidence",true);d.put("fields",List.of(Map.of("name","profile","type","object","requiredEvidenceKinds",List.of("proof"),"schema",Map.of("type","object","properties",Map.of("number",Map.of("type","string")),"required",List.of("number"),"additionalProperties",false))));d.put("reviewStages",reviewed?List.of(Map.of("id","verify","roles",List.of("REVIEWER"),"distinctFromSubmitter",true)):List.of());if(external){d.put("actionId","update-record");d.put("effectQueryConnectionId","fixture-effects");d.put("effectQueryConnectionRevision",1);d.put("sourceIdentityField","sourceId");d.put("sourceVersionField","sourceVersion");}return d;}
 void template(boolean external,boolean reviewed){var t=changes.saveTemplate(builder,Map.of("id","template-1","version","1.0.0","name","Synthetic fixture","definition",definition(external,reviewed)));changes.publishTemplate(builder,"template-1","1.0.0",Map.of("expectedRevision",t.get("revision")));}
 String proof(){var e=changes.registerEvidence(reviewer,Map.of("kind","proof","packageId","change-fixture","version","1.0.0","snapshotId","change-snapshot","snapshotObjectId","proof-1","subjectObjectId","source-1"));return str(e,"id");}
 Map<String,Object> request(String evidence){var input=new LinkedHashMap<String,Object>();input.put("templateId","template-1");input.put("templateVersion","1.0.0");input.put("packageId","change-fixture");input.put("version","1.0.0");input.put("snapshotId","change-snapshot");input.put("target",Map.of("type","SourceRecord","id","target-1","expectedRevision",1));input.put("sourceObjectId","source-1");input.put("expectedSourceVersion",1);input.put("changes",Map.of("profile",Map.of("number","SYNTHETIC-0001")));input.put("evidenceIds",List.of(evidence));input.put("reason","Synthetic business reason");return input;}
 Map<String,Object> rev(Map<String,Object> current){return Map.of("expectedRevision",current.get("revision"));}
 /** Created by the business user, submitted and approved by a reviewer. */
 Map<String,Object> approved(boolean external){template(external,true);var created=changes.create(business,request(proof()));var submitted=changes.submit(business,str(created,"id"),rev(created));assertEquals("IN_REVIEW",submitted.get("status"));return changes.review(reviewer,str(created,"id"),Map.of("expectedRevision",submitted.get("revision"),"stageId","verify","decision","approve","reason","Synthetic review"));}
 int status(org.junit.jupiter.api.function.Executable call){return assertThrows(ApiException.class,call).status;}
 String code(org.junit.jupiter.api.function.Executable call){return assertThrows(ApiException.class,call).code;}

 @Test void businessUserDraftsSubmitsAndCompletesTheirOwnReviewedWorkItem(){
  template(false,true);var created=changes.create(business,request(proof()));String id=str(created,"id");
  assertEquals("DRAFT",created.get("status"));assertEquals("bauser",created.get("owner"));
  var edited=changes.update(business,id,Map.of("expectedRevision",created.get("revision"),"reason","Corrected synthetic reason"));
  assertEquals("Corrected synthetic reason",edited.get("reason"));
  assertEquals(404,status(()->changes.update(otherBusiness,id,Map.of("expectedRevision",edited.get("revision"),"reason","Not mine"))));
  var submitted=changes.submit(business,id,rev(edited));assertEquals("IN_REVIEW",submitted.get("status"));
  // Business users never review, not even someone else's request; the requester is never its reviewer.
  assertEquals(403,status(()->changes.review(business,id,Map.of("expectedRevision",submitted.get("revision"),"stageId","verify","decision","approve","reason","Self approval"))));
  assertEquals(409,status(()->changes.execute(business,id,rev(submitted))));
  var approved=changes.review(reviewer,id,Map.of("expectedRevision",submitted.get("revision"),"stageId","verify","decision","approve","reason","Synthetic review"));
  assertEquals("APPROVED",approved.get("status"));
  assertEquals(404,status(()->changes.execute(otherBusiness,id,rev(approved))));
  assertEquals(404,status(()->changes.execute(operator,id,rev(approved))));
  var done=changes.execute(business,id,rev(approved));
  assertEquals("COMPLETED",done.get("status"));assertEquals("PLATFORM_WORK_ITEM",map(done.get("receipt")).get("receiptKind"));
  assertEquals(List.of(id),changes.list(business).stream().map(row->str(row,"id")).toList());
  assertTrue(changes.list(otherBusiness).isEmpty());
  verifyNoInteractions(remote);
 }
 @Test void businessRequestsAlwaysPassAReviewerWhileStaffKeepAutomaticApproval(){
  template(false,false);
  var mine=changes.create(business,request(proof()));
  assertEquals("CHANGE_REVIEW_REQUIRED",code(()->changes.submit(business,str(mine,"id"),rev(mine))));
  assertEquals("DRAFT",changes.get(business,str(mine,"id")).get("status"));
  var staff=changes.create(operator,request(proof()));
  assertEquals("APPROVED",changes.submit(operator,str(staff,"id"),rev(staff)).get("status"));
 }
 /** What a completed source update returns: a receipt bound to the approved command. */
 Map<String,Object> completedRun(Map<String,Object> approved){String id=str(approved,"id");var receipt=new LinkedHashMap<String,Object>();receipt.put("receiptId","receipt-"+id);receipt.put("idempotencyKey","change:"+id);receipt.put("changeRequestId",id);receipt.put("templateDigest",approved.get("templateDigest"));receipt.put("approvalDigest",approved.get("approvalDigest"));receipt.put("sourceMode","mock");receipt.put("status","APPLIED");receipt.put("customerId","source-1");receipt.put("previousSourceVersion",1);receipt.put("sourceVersion",2);return Map.of("id","run-"+id,"status","COMPLETED","actionReceipt",receipt);}
 @Test void approvedExternalChangeRunsAsTheUsersBusinessEntryAction(){
  var approved=approved(true);String id=str(approved,"id");
  doReturn(completedRun(approved)).when(runs).createChangeAction(any(),any());
  var done=changes.execute(business,id,rev(approved));
  assertEquals("COMPLETED",done.get("status"));assertEquals("APPLIED",map(done.get("receipt")).get("status"));
  verify(runs).createChangeAction(argThat(who->who.subject().equals("bauser")),argThat(command->id.equals(command.get("_changeRequestId"))&&"update-record".equals(command.get("actionId"))));
  verify(runs,never()).action(any(),any());
 }
 @Test void staffKeepTheGenericActionPath(){
  template(true,true);var created=changes.create(operator,request(proof()));String id=str(created,"id");
  var submitted=changes.submit(operator,id,rev(created));
  var approved=changes.review(reviewer,id,Map.of("expectedRevision",submitted.get("revision"),"stageId","verify","decision","approve","reason","Synthetic review"));
  doReturn(completedRun(approved)).when(runs).action(any(),any());
  assertEquals("COMPLETED",changes.execute(operator,id,rev(approved)).get("status"));
  verify(runs).action(argThat(who->who.subject().equals("maker")),any());
  verify(runs,never()).createChangeAction(any(),any());
 }
 @Test void businessEntryActionsExistOnlyForAnApprovedChangeRequest(){
  var approved=approved(true);var row=changes.row(business,str(approved,"id"));
  var command=changes.command(row,definition(true,true));
  // Without the change request id there is nothing to bind to: refused before any run is stored.
  var bare=new LinkedHashMap<>(command);bare.remove("_changeRequestId");
  assertEquals(400,status(()->runs.createChangeAction(business,bare)));
  // The generic action endpoint stays closed to business users even with a real change request id.
  assertEquals(403,status(()->runs.action(business,command)));
  // Approved but not dispatched by CustomerChangeService.execute: no persisted command to verify.
  assertEquals("CHANGE_CONTROL_REQUIRED",code(()->runs.createChangeAction(business,command)));
  // Another business user cannot run it either.
  assertEquals(404,status(()->runs.createChangeAction(otherBusiness,command)));
  assertEquals(0,p.db.queryForObject("SELECT COUNT(*) FROM agent_runs",Integer.class));
 }
 @Test void businessEntryMarkerCoversOnlyTasksAndChangeActions(){
  assertTrue(RunService.businessEntry(Map.of("_businessEntry",true,"kind","agent")));
  assertTrue(RunService.businessEntry(Map.of("_businessEntry",true,"kind","action","_changeRequestId","c-1")));
  assertFalse(RunService.businessEntry(Map.of("_businessEntry",true,"kind","action")));
  assertFalse(RunService.businessEntry(Map.of("_businessEntry",true,"kind","action","_changeRequestId","")));
  assertFalse(RunService.businessEntry(Map.of("_businessEntry",true,"kind","workflow","_changeRequestId","c-1")));
  assertFalse(RunService.businessEntry(Map.of("kind","action","_changeRequestId","c-1")));
  var action=Map.<String,Object>of("_businessEntry",true,"kind","action","_changeRequestId","c-1");
  assertTrue(ExecutionAuthorizationService.changeOwnedByBusinessUser(business,action,Map.of("changeRequestVerified",true)));
  assertFalse(ExecutionAuthorizationService.changeOwnedByBusinessUser(business,action,Map.of()));
  assertFalse(ExecutionAuthorizationService.changeOwnedByBusinessUser(operator,action,Map.of("changeRequestVerified",true)));
  assertFalse(ExecutionAuthorizationService.changeOwnedByBusinessUser(business,Map.of("_businessEntry",true,"kind","agent"),Map.of("changeRequestVerified",true)));
 }
 Map<String,Object> dispatched(String runStatus){var approved=approved(true);String id=str(approved,"id"),run="run-"+id;var body=new LinkedHashMap<>(changes.command(changes.row(business,id),definition(true,true)));body.put("kind","action");body.put("_businessEntry",true);String now=PlatformService.now();p.db.update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,'change-fixture','1.0.0','change-snapshot',?,1,?,'{}',?,?)",run,business.tenantId(),business.subject(),runStatus,p.storeRunRequest(business,run,body),now,now);p.db.update("UPDATE change_requests SET status='EXECUTING',run_id=?,revision=revision+1 WHERE id=?",run,id);return changes.get(business,id);}
 @Test void businessRunsResolveTheirApplicationsBindingsWithoutConnectionRead(){
  // An access policy that keeps connection.read closed to both accounts (the default policy opens it to staff only).
  var denied=new ApiException(403,"ACCESS_SCOPE_DENIED","External policy denied access");
  doThrow(denied).when(governance).check(eq(business),eq("connection.read"),any(),any());
  doThrow(denied).when(governance).check(eq(operator),eq("connection.read"),any(),any());
  var binding=Map.<String,Object>of("id","fixture.update","connectionId","fixture-source","connectionRevision",1,"effect","write");
  assertEquals("write",str(capabilities.resolveRunBinding(business,binding,false),"effect"));
  assertEquals("ACCESS_SCOPE_DENIED",code(()->capabilities.resolveBinding(business,binding,false)));
  assertEquals("ACCESS_SCOPE_DENIED",code(()->capabilities.resolveRunBinding(operator,binding,false)));
  // Executing the authorized run re-checks the action's write source the same way (RunService.execute).
  var pkg=p.rawPackage(builder,"change-fixture","1.0.0");var snap=p.snapshot(builder,"change-snapshot");
  assertDoesNotThrow(()->runs.checkActionSource(business,Map.of("actionId","update-record"),pkg,snap));
  assertEquals("ACCESS_SCOPE_DENIED",code(()->runs.checkActionSource(operator,Map.of("actionId","update-record"),pkg,snap)));
  // The connection's own scope still applies: another owner's personal connection stays out of reach.
  p.db.update("UPDATE data_connections SET scope='personal' WHERE id='fixture-source'");
  assertEquals("CONNECTION_SCOPE_REVOKED",code(()->capabilities.resolveRunBinding(business,binding,false)));
 }
 @Test void runningChangeStaysPendingAndSourceQueriesStayWithStaff(){
  var running=dispatched("RUNNING");
  assertEquals("EXECUTING",changes.reconcile(business,str(running,"id"),rev(running)).get("status"));
  p.db.update("UPDATE agent_runs SET status='UNKNOWN_EFFECT'");
  var uncertain=changes.get(business,str(running,"id"));assertEquals("RECONCILIATION_REQUIRED",uncertain.get("status"));
  assertEquals("SOURCE_QUERY_REQUIRES_STAFF",code(()->changes.reconcile(business,str(running,"id"),rev(uncertain))));
  verifyNoInteractions(remote);
 }
}
