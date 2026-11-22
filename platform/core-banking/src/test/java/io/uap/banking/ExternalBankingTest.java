package io.uap.banking;
import io.uap.core.*;
import io.uap.core.spi.ExtensionRuns;
import io.uap.core.spi.ExtensionStore;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;
import org.springframework.test.context.bean.override.mockito.MockitoSpyBean;

/** TEST_ONLY H2/remote fixtures: application authority does not become a bank-customer account. */
@SpringBootTest(classes=CoreApplication.class,properties={"spring.datasource.url=jdbc:h2:mem:external-bank-user;DB_CLOSE_DELAY=-1","uap.dev-token=external-bank-fixture","uap.service-token=external-bank-internal-fixture","uap.outbox-enabled=false"})
class ExternalBankingTest {
 @Autowired PlatformService platform;@Autowired ExtensionStore p;@Autowired Json json;@Autowired ExtensionRuns runs;@Autowired ExecutionAuthorizationService authorization;@MockitoBean RemoteServices remote;@MockitoSpyBean BankBusinessSubject contextSubjects;
 Identity app=new Identity("bank-external-fixture","service-mobile-bank",Set.of("ADMIN"));BankBusinessSubject subjects;ExternalBankingService service;Map<String,Object> grant;
 @BeforeEach void setup(){
  p.jdbc().update("DELETE FROM platform_assets WHERE tenant_id=?",app.tenantId());p.jdbc().update("DELETE FROM agent_runs WHERE tenant_id=?",app.tenantId());
  grant=new LinkedHashMap<>(Map.of("applicationId","bank-app","enabled",true,"revision","1","expiresAt","2099-01-01T00:00:00Z","userCustomers",Map.of("bank-user-A","C1","bank-user-B","C2")));
  subjects=new BankBusinessSubject(p,json){@Override Map<String,Object> config(){return Map.of("tenantId",app.tenantId(),"packageId","_platform","packageVersion","0.0.0","externalApplications",Map.of(app.subject(),grant));}};
  service=new ExternalBankingService(p,runs,json,subjects);
 }
 Map<String,Object> create(String user){return service.create(app,Map.of("userId",user,"clientSessionId","same-client-key","mode","wealth"));}
 @Test void applicationCanBindTwoBankUsersWithoutAnyPlatformCustomerUser(){
  var a=create("bank-user-A");var b=create("bank-user-B");assertNotEquals(a.get("id"),b.get("id"));assertEquals("C1",map(a.get("businessSubject")).get("customerId"));assertEquals("C2",map(b.get("businessSubject")).get("customerId"));assertEquals(app.subject(),a.get("owner"));assertEquals(app.subject(),b.get("owner"));assertEquals(0,p.jdbc().queryForObject("SELECT count(*) FROM platform_users WHERE tenant_id=?",Integer.class,app.tenantId()));
 }
 @Test void bankIdentityDoesNotHaveToAppearInQuestion(){
  var s=create("bank-user-A");assertEquals("bank-user-A",s.get("userId"));assertFalse(service.capabilities(app,null).containsKey("authorizedCustomer"));assertEquals(false,service.capabilities(app,null).get("platformCustomerAccountRequired"));
 }
 @Test void sessionCannotBeReusedByAnotherBankUserOrAnotherApplication(){
  var s=create("bank-user-A");assertEquals(404,assertThrows(ApiException.class,()->service.session(app,"bank-user-B",str(s,"id"))).status);
  assertEquals(403,assertThrows(ApiException.class,()->service.session(new Identity(app.tenantId(),"other-app",Set.of("ADMIN")),"bank-user-A",str(s,"id"))).status);
 }
 @Test void missingOrUnauthorizedUserCannotCreateSession(){
  assertEquals(422,assertThrows(ApiException.class,()->service.create(app,Map.of("clientSessionId","missing"))).status);assertEquals(403,assertThrows(ApiException.class,()->create("unknown-user")).status);assertEquals(0,p.jdbc().queryForObject("SELECT count(*) FROM platform_assets WHERE tenant_id=?",Integer.class,app.tenantId()));verifyNoInteractions(remote);
 }
 @Test void bindingCannotBeChangedByModelOrReusedAfterGrantChange(){
  var bound=subjects.resolve(app,"bank-user-A");var fake=new LinkedHashMap<>(bound);fake.put("customerId","C2");assertEquals(403,assertThrows(ApiException.class,()->subjects.revalidate(app,fake)).status);grant.put("enabled",false);assertEquals(403,assertThrows(ApiException.class,()->subjects.revalidate(app,bound)).status);
 }
 @Test void directRuntimeClientCannotInjectTrustedBusinessIdentity(){
  assertEquals(400,assertThrows(ApiException.class,()->runs.create(app,Map.of("_businessSubject",subjects.resolve(app,"bank-user-A")))).status);verifyNoInteractions(remote);
 }
 @Test void directRuntimeClientCannotForgePreviousBankQuestions(){assertEquals(400,assertThrows(ApiException.class,()->runs.create(app,Map.of("_endUserContext",Map.of("questions",List.of("fake"))))).status);verifyNoInteractions(remote);}
 @Test void nextMessageUsesActualMissingQuestionsFromTheOriginalRun(){
  var session=create("bank-user-A");String id=ExtensionStore.uuid(),now=ExtensionStore.now();var questions=List.of("您是否接受本金随市场波动？","本次是首次购买、追加购买还是赎回？");var request=Map.of("kind","agent","_businessSubject",subjects.resolve(app,"bank-user-A"));var result=Map.of("result",Map.of("facts",List.of(Map.of("id","recommendation.deliver","values",Map.of("state","NEED_INPUT","mode","wealth","intent",Map.of("amount",Map.of("amount_minor",1000000,"currency","CNY","scale",2)),"missingQuestions",questions)))));
  p.jdbc().update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,'_platform','0.0.0','','PARTIAL',1,?,?,?,?)",id,app.tenantId(),app.subject(),json.write(request),json.write(result),now,now);var data=new LinkedHashMap<>(session);data.put("lastRunId",id);data.remove("revision");p.jdbc().update("UPDATE platform_assets SET payload=? WHERE tenant_id=? AND kind='external-bank-session' AND id=?",json.write(data),app.tenantId(),session.get("id"));var continued=service.session(app,"bank-user-A",str(session,"id"));assertEquals(questions,continued.get("missingQuestions"));assertEquals(1000000,map(map(continued.get("intent")).get("amount")).get("amount_minor"));verifyNoInteractions(remote);
 }
 @Test void originalRunQueryChecksBankUserBeforeReturningResults(){
  String id=ExtensionStore.uuid(),now=ExtensionStore.now();var bound=subjects.resolve(app,"bank-user-A");var body=Map.of("kind","agent","_businessSubject",bound);p.jdbc().update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,'_platform','0.0.0','','COMPLETED',1,?,'{}',?,?)",id,app.tenantId(),app.subject(),json.write(body),now,now);
  assertEquals(404,assertThrows(ApiException.class,()->service.run(app,"bank-user-B",id)).status);assertEquals("bank-user-A",service.run(app,"bank-user-A",id).get("userId"));verifyNoInteractions(remote);
 }
 @Test void intentCannotSmuggleFactOrIdentityReplacement(){
  var s=create("bank-user-A");for(String key:List.of("userId","customer_id","customerId","businessSubject","context","facts","overrides")){var request=Map.<String,Object>of("userId","bank-user-A","clientRequestId","m1","expectedRevision",1,"message","我想买理财","intent",Map.of(key,"C2"));assertEquals(400,assertThrows(ApiException.class,()->service.message(app,str(s,"id"),request)).status);}assertEquals(1,((Number)service.session(app,"bank-user-A",str(s,"id")).get("revision")).intValue());verifyNoInteractions(remote);
 }
 @Test void everyToolAuthorizationIsBoundToThePersistedBankUserAndCurrentGrant(){
  // The context's bank-customer binding (registered by BankingAutoConfiguration) answers with this test's grant.
  doAnswer(call->subjects.config()).when(contextSubjects).config();
  {
   String id=ExtensionStore.uuid(),now=ExtensionStore.now();var bankUser=subjects.resolve(app,"bank-user-A");var request=Map.of("kind","agent","roles",app.roles(),"_businessSubject",bankUser);p.jdbc().update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,'_platform','0.0.0','','RUNNING',1,?,'{}',?,?)",id,app.tenantId(),app.subject(),json.write(request),now,now);
   var call=new LinkedHashMap<String,Object>(Map.of("tenantId",app.tenantId(),"subject",app.subject(),"businessSubject",bankUser));assertEquals(true,authorization.authorize(id,call).get("allowed"));
   call.put("businessSubject",subjects.resolve(app,"bank-user-B"));assertEquals(false,authorization.authorize(id,call).get("allowed"));call.remove("businessSubject");assertEquals(false,authorization.authorize(id,call).get("allowed"));call.put("businessSubject",bankUser);grant.put("enabled",false);assertEquals(false,authorization.authorize(id,call).get("allowed"));verifyNoInteractions(remote);
  }
 }
}
