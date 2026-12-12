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

/** BUSINESS_USER uses the business workbench (submit a one-shot task, follow its own tasks) and nothing else: the generic
 * snapshot and run entries, controlled actions and other users' tasks stay closed. Remote engines are mocked; the
 * external OPA policy is covered by deploy/opa/policy_test.rego. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:business-user-access;DB_CLOSE_DELAY=-1",
 "uap.dev-token=business-user-fixture-not-production","uap.service-token=business-user-service-not-production",
 "uap.outbox-enabled=false","uap.async-enabled=true","uap.job-poll-ms=3600000"})
class BusinessUserAccessTest {
 @Autowired PlatformService p;@Autowired RunService runs;@Autowired BusinessApplicationService business;
 @Autowired ExecutionAuthorizationService authorization;
 @MockitoBean RemoteServices remote;
 Identity admin,operator,customer,otherCustomer,reader;
 static final String PACKAGE="business-user-sample",VERSION="1.0.0",AGENT="assistant";

 @BeforeEach void fixtures(){
  String tenant="business-user-"+UUID.randomUUID();
  admin=new Identity(tenant,"admin",Set.of("ADMIN"));operator=new Identity(tenant,"operator",Set.of("OPERATOR"));
  customer=new Identity(tenant,"customer",Set.of("BUSINESS_USER"));otherCustomer=new Identity(tenant,"customer-2",Set.of("BUSINESS_USER"));
  reader=new Identity(tenant,"reader",Set.of("READER"));
  reset(remote);
  when(remote.worker(eq("/contracts/validate-business-input"),anyMap())).thenReturn(Map.of("valid",true));
  when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true,"engine","MOCK_BUSINESS_USER_FIXTURE"));
  when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(),"engine",Map.of("name","MOCK_BUSINESS_USER_FIXTURE")));
  when(remote.semantic(eq("/snapshot"),anyMap())).thenAnswer(inv->{Map<String,Object> input=inv.getArgument(1);return Map.of("id",input.get("id"),"status","READY","consistent",true,"validation",Map.of("valid",true));});
  when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenReturn(Map.of("valid",true,"capabilities",List.of()));
  var pkg=new LinkedHashMap<String,Object>();pkg.put("id",PACKAGE);pkg.put("version",VERSION);pkg.put("name","Synthetic business application");
  pkg.put("ontology",Map.of("turtle","","shapes",""));pkg.put("objectTypes",List.of());pkg.put("rules",List.of());pkg.put("tests",List.of());pkg.put("skills",List.of());
  pkg.put("agents",List.of(Map.of("id",AGENT,"name","Assistant","instructions","Read authorized snapshot evidence","skillIds",List.of())));
  pkg.put("businessApp",Map.of("agentId",AGENT,"mode","deterministic","inputSchema",Map.of("type","object","properties",Map.of())));
  pkg.put("report",Map.of("template","<html><body>{{ summary }}</body></html>"));
  p.importPackage(admin,pkg);p.publish(admin,PACKAGE,VERSION);p.createSnapshot(admin,PACKAGE,VERSION);
 }
 Map<String,Object> submit(Identity who){return business.task(who,PACKAGE,Map.of("prompt","TEST_ONLY business user request","inputs",Map.of()));}
 Map<String,Object> stored(String run){return p.runRequest(p.one("SELECT * FROM agent_runs WHERE id=?",run));}

 @Test void businessUserListsAppsSubmitsAndFollowsOwnTask(){
  assertEquals(List.of(PACKAGE),business.apps(customer).stream().map(a->str(a,"id")).toList());
  assertEquals(true,map(business.app(customer,PACKAGE).get("readiness")).get("ready"));
  var task=submit(customer);String id=str(task,"id");
  assertEquals("CREATED",task.get("status"));
  assertEquals(customer.subject(),p.text(p.one("SELECT subject_id FROM agent_runs WHERE id=?",id),"subject_id"));
  assertEquals(true,stored(id).get("_businessEntry"));
  assertEquals(id,str(business.getTask(customer,id),"id"));
  assertEquals(List.of(id),business.tasks(customer,"mine").stream().map(t->str(t,"id")).toList());
 }

 @Test void businessUserCannotSeeAnotherUsersTask(){
  String id=str(submit(customer),"id");
  assertTrue(Set.of(403,404).contains(assertThrows(ApiException.class,()->business.getTask(otherCustomer,id)).status));
  assertTrue(business.tasks(otherCustomer,"mine").isEmpty());
  assertEquals(403,assertThrows(ApiException.class,()->business.tasks(customer,"approvals")).status);
 }

 @Test void genericSnapshotRunAndControlledEntriesStayClosed(){
  assertEquals(403,assertThrows(ApiException.class,()->p.createSnapshot(customer,PACKAGE,VERSION)).status);
  String snapshot=str(p.createSnapshot(admin,PACKAGE,VERSION),"id");
  var generic=Map.<String,Object>of("packageId",PACKAGE,"version",VERSION,"snapshotId",snapshot,"agentId",AGENT,"prompt","TEST_ONLY");
  assertEquals(403,assertThrows(ApiException.class,()->runs.create(customer,generic)).status);
  assertEquals(403,assertThrows(ApiException.class,()->p.importPackage(customer,Map.of("id","x","version","1.0.0"))).status);
 }

 @Test void markerIsServerOwnedAndGenericRunsDoNotCarryIt(){
  String snapshot=str(p.createSnapshot(operator,PACKAGE,VERSION),"id");
  var forged=new LinkedHashMap<String,Object>(Map.of("packageId",PACKAGE,"version",VERSION,"snapshotId",snapshot,"agentId",AGENT,"prompt","TEST_ONLY"));
  forged.put("_businessEntry",true);
  assertEquals(400,assertThrows(ApiException.class,()->runs.create(operator,forged)).status);
  forged.remove("_businessEntry");
  String generic=str(runs.create(operator,forged),"id");
  assertNull(stored(generic).get("_businessEntry"));
  assertEquals(true,stored(str(submit(operator),"id")).get("_businessEntry"));
 }

 @Test void readerCannotSubmit(){
  assertEquals(403,assertThrows(ApiException.class,()->submit(reader)).status);
 }

 @Test void executionCallbacksAcceptABusinessOwnerOnlyForBusinessEntryRuns(){
  String id=str(submit(customer),"id");
  var inspect=Map.<String,Object>of("tenantId",customer.tenantId(),"subject",customer.subject(),"operation","inspect");
  assertEquals(true,authorization.authorize(id,inspect).get("allowed"));
  // The same owner on a run without the server-set marker is refused, as before.
  p.db.update("UPDATE agent_runs SET request_payload=? WHERE id=?",p.json.write(withoutMarker(stored(id))),id);
  assertEquals(false,authorization.authorize(id,inspect).get("allowed"));
 }
 @Test void executionStartAcceptsABusinessOwnerOnlyForBusinessEntryRuns(){
  String id=str(submit(customer),"id");
  assertTrue(RunService.businessEntry(stored(id)));
  var action=new LinkedHashMap<>(stored(id));action.put("kind","action");
  assertFalse(RunService.businessEntry(action),"the marker never opens controlled actions");
  assertFalse(RunService.businessEntry(withoutMarker(stored(id))));
  p.db.update("UPDATE agent_runs SET request_payload=? WHERE id=?",p.json.write(withoutMarker(stored(id))),id);
  var refused=assertThrows(ApiException.class,()->runs.execute(customer,id,false));
  assertEquals(403,refused.status);assertEquals("FORBIDDEN",refused.code);
  assertEquals("CREATED",p.text(p.one("SELECT status FROM agent_runs WHERE id=?",id),"status"),"a refused start leaves the run untouched");
  // A marked business run passes the role gate and starts (the mocked worker then decides the outcome).
  String marked=str(submit(customer),"id");
  try{runs.execute(customer,marked,false);}catch(ApiException e){assertNotEquals("FORBIDDEN",e.code);}
  assertNotEquals("CREATED",p.text(p.one("SELECT status FROM agent_runs WHERE id=?",marked),"status"),"the business owner's run started");
 }
 static Map<String,Object> withoutMarker(Map<String,Object> request){var copy=new LinkedHashMap<>(request);copy.remove("_businessEntry");return copy;}
}
