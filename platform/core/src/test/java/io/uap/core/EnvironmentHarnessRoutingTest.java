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
import org.springframework.test.util.ReflectionTestUtils;

/** Routing and queue persistence fixtures with mocked remote engines; not bank-system acceptance. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:environment-harness;DB_CLOSE_DELAY=-1",
 "uap.dev-token=environment-fixture-not-production","uap.service-token=environment-service-not-production",
 "uap.outbox-enabled=false","uap.async-enabled=true","uap.job-poll-ms=3600000"})
class EnvironmentHarnessRoutingTest {
 @Autowired PlatformService p;@Autowired HarnessService harness;@Autowired RunService runs;
 @Autowired BusinessApplicationService business;@Autowired EnvironmentBindingService environments;
 @MockitoBean RemoteServices remote;
 Identity admin,user;
 static final String PACKAGE="routing-sample",AGENT="analyst",ENV="bank-fixture";

 @BeforeEach void fixtures(){
  String tenant="routing-"+UUID.randomUUID();admin=new Identity(tenant,"builder",Set.of("ADMIN"));user=new Identity(tenant,"operator",Set.of("OPERATOR"));
  // Exercise the real strict routing service while local test authentication remains a separate boundary.
  ReflectionTestUtils.setField(environments,"environment",ENV);ReflectionTestUtils.setField(environments,"mode","strict");
  reset(remote);
  // Control-plane stub only; full form semantics are defined in Worker tests.
  when(remote.worker(eq("/contracts/validate-business-input"),anyMap())).thenReturn(Map.of("valid",true));
  when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true,"engine","MOCK_ROUTING_FIXTURE"));
  when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(),"engine",Map.of("name","MOCK_ROUTING_FIXTURE")));
  when(remote.semantic(eq("/snapshot"),anyMap())).thenAnswer(inv->{Map<String,Object> input=inv.getArgument(1);return Map.of("id",input.get("id"),"status","READY","consistent",true,"validation",Map.of("valid",true));});
  when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenReturn(Map.of("valid",true,"capabilities",List.of()));
  publish("1.0.0");
 }
 @AfterEach void restore(){ReflectionTestUtils.setField(environments,"environment","local");ReflectionTestUtils.setField(environments,"mode","local");}
 void publish(String version){
  var pkg=new LinkedHashMap<String,Object>();pkg.put("id",PACKAGE);pkg.put("version",version);pkg.put("name","Synthetic routing application");pkg.put("ontology",Map.of("turtle","","shapes",""));pkg.put("objectTypes",List.of());pkg.put("rules",List.of());pkg.put("tests",List.of());pkg.put("skills",List.of());pkg.put("agents",List.of(Map.of("id",AGENT,"name","Analyst","instructions","Read authorized snapshot evidence","skillIds",List.of())));pkg.put("businessApp",Map.of("agentId",AGENT,"mode","deterministic","inputSchema",Map.of("type","object","properties",Map.of("releaseField",Map.of("type","string","title","Field for "+version)))));pkg.put("report",Map.of("template","<html><body>{{ summary }}</body></html>"));
  p.importPackage(admin,pkg);p.publish(admin,PACKAGE,version);p.createSnapshot(admin,PACKAGE,version);
 }
 void deploy(String version,long revision){String digest=p.text(p.packageRow(admin,PACKAGE,version),"digest"),now=PlatformService.now();
  p.db.update("DELETE FROM package_deployments WHERE tenant_id=? AND environment_id=? AND package_id=?",admin.tenantId(),ENV,PACKAGE);
  p.db.update("INSERT INTO package_deployments(tenant_id,environment_id,package_id,package_version,package_digest,revision,updated_at) VALUES (?,?,?,?,?,?,?)",admin.tenantId(),ENV,PACKAGE,version,digest,revision,now);
  p.db.update("INSERT INTO deployment_history(id,tenant_id,environment_id,package_id,package_version,package_digest,revision,subject_id,created_at) VALUES (?,?,?,?,?,?,?,?,?)",PlatformService.uuid(),admin.tenantId(),ENV,PACKAGE,version,digest,revision,admin.subject(),now);
 }
 Map<String,Object> session(){return harness.create(user,Map.of("packageId",PACKAGE,"version","1.0.0","agentId",AGENT));}
 Map<String,Object> turn(Map<String,Object> s,String key){return harness.turn(user,str(s,"id"),Map.of("prompt","Inspect the bound business evidence","inputs",Map.of(),"expectedRevision",s.get("revision"),"clientTurnId",key));}
 Map<String,Object> control(Map<String,Object> s,String operation){return harness.control(user,str(s,"id"),operation,Map.of("expectedRevision",s.get("revision")));}

 @Test void strictRoutingNeverFallsBackToNewestPublishedPackage(){assertEquals("APPLICATION_NOT_DEPLOYED",assertThrows(ApiException.class,()->environments.released(user,PACKAGE)).code);assertTrue(business.apps(user).isEmpty());assertEquals("APPLICATION_NOT_DEPLOYED",assertThrows(ApiException.class,this::session).code);}
 @Test void strictServiceCannotStartWithoutEnvironment(){assertThrows(IllegalStateException.class,()->new EnvironmentBindingService(p,p.governance,"","strict"));}
 @Test void deploymentPointerSelectsAnOlderPublishedVersion(){publish("1.1.0");deploy("1.0.0",1);assertEquals("1.0.0",environments.released(user,PACKAGE).get("version"));assertEquals("1.0.0",business.app(user,PACKAGE).get("version"));}
 @Test void existingConversationKeepsPackageAndDeploymentAfterUpgrade(){deploy("1.0.0",1);var old=session();publish("1.1.0");deploy("1.1.0",2);assertEquals("1.1.0",business.app(user,PACKAGE).get("version"));var continued=harness.get(user,str(old,"id"));assertEquals("1.0.0",continued.get("version"));assertEquals(1L,((Number)map(continued.get("environmentBinding")).get("deploymentRevision")).longValue());assertEquals("Field for 1.0.0",str(map(map(map(continued.get("inputSchema")).get("properties")).get("releaseField")),"title"));var response=turn(continued,"after-upgrade");assertEquals("1.0.0",map(response.get("run")).get("version"));assertEquals("BUSY",map(response.get("session")).get("status"));}
 @Test void conversationFromAnotherEnvironmentIsRejected(){deploy("1.0.0",1);var s=session();ReflectionTestUtils.setField(environments,"environment","other-bank");assertEquals("ENVIRONMENT_MISMATCH",assertThrows(ApiException.class,()->harness.get(user,str(s,"id"))).code);assertTrue(harness.list(user).isEmpty());}
 @Test void historicalDeploymentBindingMustBeProvable(){deploy("1.0.0",1);var s=session();p.db.update("DELETE FROM deployment_history WHERE tenant_id=?",user.tenantId());assertEquals(409,assertThrows(ApiException.class,()->harness.get(user,str(s,"id"))).status);}
 @Test void callerCannotSupplyATrustedEnvironmentBinding(){deploy("1.0.0",1);var request=new LinkedHashMap<String,Object>();request.put("_environmentBinding",Map.of("environmentId",ENV));assertEquals(400,assertThrows(ApiException.class,()->environments.bindRequest(user,request,p.rawPackage(user,PACKAGE,"1.0.0"))).status);}
 @Test void queuedTurnStaysBusyWithoutPrematurePause(){deploy("1.0.0",1);var response=turn(session(),"queued");assertEquals("CREATED",map(response.get("run")).get("status"));assertEquals("BUSY",map(response.get("session")).get("status"));String id=str(map(response.get("session")),"id");assertEquals(false,harness.inspect(user,id).get("runtimeRegistered"));assertEquals(List.of(),harness.events(user,id,0).get("events"));verify(remote,never()).worker(eq("/harness/execute"),anyMap());}
 @Test void queuedPauseResumeCancelUseCoreStateBeforeWorkerRegistration(){deploy("1.0.0",1);var response=turn(session(),"queued-control");var s=map(response.get("session"));String run=str(map(response.get("run")),"id");s=control(s,"pause");assertEquals("PAUSED",s.get("status"));assertEquals("HELD",p.text(p.one("SELECT state FROM execution_jobs WHERE run_id=?",run),"state"));var resumed=control(s,"resume");s=map(resumed.get("session"));assertEquals("BUSY",s.get("status"));assertEquals("CREATED",map(resumed.get("run")).get("status"));assertEquals("OPEN",control(s,"cancel").get("status"));assertEquals("CANCELLED",runs.get(user,run).get("status"));verify(remote,never()).worker(eq("/harness/control"),anyMap());verify(remote,never()).worker(eq("/harness/inspect"),anyMap());}
 @Test void readingSessionArchivesAsyncCompletionExactlyOnce(){deploy("1.0.0",1);var response=turn(session(),"complete-later");String sid=str(map(response.get("session")),"id"),run=str(map(response.get("run")),"id");p.db.update("UPDATE agent_runs SET status='COMPLETED',revision=revision+1,result_payload=? WHERE id=?",p.json.write(Map.of("result",Map.of("summary","Synthetic async fixture completed"))),run);var completed=harness.get(user,sid);assertEquals("OPEN",completed.get("status"));assertEquals(2,Json.list(completed.get("messages")).size());assertEquals(2,Json.list(harness.get(user,sid).get("messages")).size());assertEquals("COMPLETED",p.text(p.one("SELECT status FROM harness_turns WHERE run_id=?",run),"status"));}
}
