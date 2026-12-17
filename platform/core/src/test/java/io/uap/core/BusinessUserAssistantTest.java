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

/** BUSINESS_USER uses the business workbench assistant (智能助理): lists the published assistants, opens its own session and
 * submits turns through the business entry (business.submit plus the server-set run marker). The Harness management entry
 * (/api/harness, session control, memories) stays OPERATOR/BUILDER, other users' sessions stay closed, and staff keep the
 * unchanged Harness path. Remote execution is mocked (TEST_ONLY); the external OPA policy is covered by
 * deploy/opa/policy_test.rego and the HTTP guard by BusinessUserSurfaceTest. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:business-user-assistant;DB_CLOSE_DELAY=-1",
 "uap.dev-token=business-assistant-fixture-not-production","uap.service-token=business-assistant-service-not-production",
 "uap.outbox-enabled=false"})
class BusinessUserAssistantTest {
 @Autowired PlatformService p;@Autowired BusinessAgentChatService chat;@Autowired HarnessService harness;
 @Autowired ExecutionAuthorizationService authorization;
 @MockitoBean RemoteServices remote;
 Identity admin,operator,customer,otherCustomer,reader;
 static final String PACKAGE="business-assistant-sample",VERSION="1.0.0",AGENT="assistant";

 @BeforeEach void fixtures(){
  String tenant="business-assistant-"+UUID.randomUUID();
  admin=new Identity(tenant,"admin",Set.of("ADMIN"));operator=new Identity(tenant,"operator",Set.of("OPERATOR"));
  customer=new Identity(tenant,"customer",Set.of("BUSINESS_USER"));otherCustomer=new Identity(tenant,"customer-2",Set.of("BUSINESS_USER"));
  reader=new Identity(tenant,"reader",Set.of("READER"));
  reset(remote);
  when(remote.worker(eq("/contracts/validate-business-input"),anyMap())).thenReturn(Map.of("valid",true));
  when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true,"engine","MOCK_BUSINESS_ASSISTANT"));
  when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(),"engine",Map.of("name","MOCK_BUSINESS_ASSISTANT")));
  when(remote.semantic(eq("/snapshot"),anyMap())).thenAnswer(inv->{Map<String,Object> input=inv.getArgument(1);return Map.of("id",input.get("id"),"status","READY","consistent",true,"validation",Map.of("valid",true));});
  when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenReturn(Map.of("valid",true,"capabilities",List.of()));
  when(remote.worker(eq("/harness/execute"),anyMap())).thenReturn(Map.of("status","COMPLETED","result",Map.of("summary","TEST_ONLY 已依据合成样例回答","modelUsed",false,"skills",List.of()),
   "reportHtml","<html><body>TEST_ONLY</body></html>","evidence",Map.of("classification","SYNTHETIC_MOCK_EXECUTION")));
  var pkg=new LinkedHashMap<String,Object>();pkg.put("id",PACKAGE);pkg.put("version",VERSION);pkg.put("name","Synthetic assistant application");
  pkg.put("ontology",Map.of("turtle","","shapes",""));pkg.put("objectTypes",List.of());pkg.put("rules",List.of());pkg.put("tests",List.of());pkg.put("skills",List.of());
  pkg.put("agents",List.of(Map.of("id",AGENT,"name","Assistant","instructions","Read authorized snapshot evidence","skillIds",List.of())));
  pkg.put("businessApp",Map.of("agentId",AGENT,"mode","deterministic","inputSchema",Map.of("type","object","properties",Map.of())));
  pkg.put("report",Map.of("template","<html><body>{{ summary }}</body></html>"));
  p.importPackage(admin,pkg);p.publish(admin,PACKAGE,VERSION);p.createSnapshot(admin,PACKAGE,VERSION);
 }
 Map<String,Object> agent(Identity who){
  return list(chat.agents(who,"",0).get("items")).stream().filter(a->str(a,"packageId").equals(PACKAGE)).findFirst().orElseThrow();
 }
 Map<String,Object> open(Identity who){return chat.create(who,Map.of("agentKey",str(agent(who),"key"),"clientSessionId","session-"+UUID.randomUUID()));}
 Map<String,Object> turn(Identity who,Map<String,Object> session){
  return chat.turn(who,str(session,"id"),Map.of("prompt","TEST_ONLY 请说明当前业务事项","inputs",Map.of(),"expectedRevision",session.get("revision"),"clientTurnId","turn-"+UUID.randomUUID()));
 }
 String harnessSession(Map<String,Object> session){
  return p.text(p.one("SELECT source_id FROM agent_sessions WHERE id=?",str(session,"id")),"source_id");
 }
 Map<String,Object> stored(String run){return p.runRequest(p.one("SELECT * FROM agent_runs WHERE id=?",run));}
 String runOf(String harnessSession){return p.text(p.one("SELECT run_id FROM harness_turns WHERE session_id=?",harnessSession),"run_id");}

 @Test void businessUserOpensAnAssistantAndSubmitsATurnThroughTheBusinessEntry(){
  var row=agent(customer);
  assertEquals(true,row.get("ready"),String.valueOf(row.get("reason")));
  var session=open(customer);
  turn(customer,session);
  String source=harnessSession(session),run=runOf(source);
  assertFalse(run.isBlank());
  assertEquals(customer.subject(),p.text(p.one("SELECT subject_id FROM agent_runs WHERE id=?",run),"subject_id"));
  assertEquals(true,stored(run).get("_businessEntry"));
  assertEquals("COMPLETED",p.text(p.one("SELECT status FROM agent_runs WHERE id=?",run),"status"));
  assertEquals(str(session,"id"),str(chat.get(customer,str(session,"id")),"id"));
  assertNotNull(chat.process(customer,str(session,"id"),run,0));
  var inspect=Map.<String,Object>of("tenantId",customer.tenantId(),"subject",customer.subject(),"operation","inspect");
  assertEquals(true,authorization.authorize(run,inspect).get("allowed"));
 }

 @Test void sessionsStayWithTheirOwner(){
  var session=open(customer);
  assertTrue(Set.of(403,404).contains(assertThrows(ApiException.class,()->chat.get(otherCustomer,str(session,"id"))).status));
  assertTrue(Set.of(403,404).contains(assertThrows(ApiException.class,()->turn(otherCustomer,session)).status));
 }

 @Test void harnessManagementEntryStaysClosedToBusinessUsers(){
  var session=open(customer);String source=harnessSession(session);
  var direct=Map.<String,Object>of("packageId",PACKAGE,"version",VERSION,"agentId",AGENT,"contextPolicy",Map.of("memoryEnabled",false));
  assertEquals(403,assertThrows(ApiException.class,()->harness.create(customer,direct)).status);
  assertEquals(403,assertThrows(ApiException.class,()->harness.turn(customer,source,Map.of("prompt","TEST_ONLY","inputs",Map.of(),"expectedRevision",1,"clientTurnId","direct-turn"))).status);
  assertEquals(403,assertThrows(ApiException.class,()->harness.control(customer,source,"close",Map.of())).status);
  assertEquals(403,assertThrows(ApiException.class,()->harness.saveMemory(customer,source,Map.of("content","TEST_ONLY"))).status);
 }

 @Test void readerCannotRunTheAssistant(){
  var row=agent(reader);
  assertEquals(false,row.get("ready"));
  assertEquals(409,assertThrows(ApiException.class,()->open(reader)).status);
 }

 @Test void staffKeepTheHarnessPathWithoutTheBusinessMarker(){
  var session=open(operator);
  turn(operator,session);
  String run=runOf(harnessSession(session));
  assertNull(stored(run).get("_businessEntry"));
  assertEquals("COMPLETED",p.text(p.one("SELECT status FROM agent_runs WHERE id=?",run),"status"));
 }
}
