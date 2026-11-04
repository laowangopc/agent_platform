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

/** Core admission/permission tests; Temporal is deliberately stubbed here. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:schedule-admission;DB_CLOSE_DELAY=-1",
 "uap.dev-token=schedule-local-test-token","uap.service-token=schedule-service-test-token","uap.outbox-enabled=false"})
class ScheduleServiceTest {
 @Autowired PlatformService p;@Autowired ScheduleService schedules;@Autowired PlatformUserService users;
 @Autowired GovernanceService governance;@Autowired Json json;@Autowired AuditAccessService audit;
 @MockitoBean RemoteServices remote;@MockitoBean ExecutionJobService jobs;
 Identity admin,operator;String tenant,snapshot;
 static final String PID="scheduled-records",VERSION="1.0.0";
 @BeforeEach void fixture(){
  tenant="schedule-"+UUID.randomUUID();admin=new Identity(tenant,"admin",Set.of("ADMIN"));operator=new Identity(tenant,"owner",Set.of("OPERATOR"));
  users.create(admin,Map.of("subject","owner","displayName","Synthetic schedule owner","roles",List.of("OPERATOR")));
  when(jobs.enabled()).thenReturn(true);
  when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true,"engine","STUB_SCHEDULE"));
  when(remote.semantic(eq("/snapshot"),anyMap())).thenAnswer(inv->{Map<String,Object> body=inv.getArgument(1);return Map.of("id",body.get("id"),"status","READY","consistent",true,"validation",Map.of("valid",true),"engine","STUB_SCHEDULE");});
  when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenAnswer(inv->{Map<String,Object> body=inv.getArgument(1);var pkg=map(body.get("package"));var specs=new ArrayList<Map<String,Object>>();for(var skill:list(pkg.get("skills")))for(Object tool:PlatformService.array(skill.get("toolIds")))specs.add(Map.of("id",tool,"effect",tool.toString().equals("fixture.write")?"write":"read","approvalPolicy","none","configDigest",json.hash(tool.toString())));return Map.of("valid",true,"capabilities",specs);});
  when(remote.worker(eq("/schedules/sync"),anyMap())).thenReturn(Map.of("engine","TEMPORAL_STUB_TEST_ONLY","paused",true,"nextRuns",List.of()));
  when(remote.worker(eq("/schedules/trigger"),anyMap())).thenReturn(Map.of("status","SUBMITTED"));
  publish(false);snapshot=str(p.createSnapshot(operator,PID,VERSION),"id");
 }
 void publish(boolean write){var pkg=new LinkedHashMap<String,Object>();pkg.put("id",PID);pkg.put("version",VERSION);pkg.put("name","Scheduled synthetic records");pkg.put("ontology",Map.of("turtle","@prefix ex: <urn:uap:scheduled-records:> . ex:Record a <http://www.w3.org/2002/07/owl#Class> .","shapes",""));pkg.put("objectTypes",List.of(Map.of("id","Record","fields",List.of(Map.of("name","amount","type","number")))));pkg.put("skills",List.of(Map.of("id","read","name","Read","toolIds",List.of(write?"fixture.write":"decision.evaluate"))));pkg.put("agents",List.of(Map.of("id","analyst","skillIds",List.of("read"))));pkg.put("report",Map.of("title","Synthetic","template","<html><body>{{ summary }}</body></html>"));p.importPackage(admin,pkg);p.publish(admin,PID,VERSION);}
 Map<String,Object> definition(){return new LinkedHashMap<>(Map.of("name","Daily synthetic review","packageId",PID,"version",VERSION,"snapshotId",snapshot,"agentId","analyst","inputs",Map.of(),"timing",Map.of("kind","DAILY","timeZone","Asia/Manila","hour",9,"minute",15)));}
 Map<String,Object> create(){return schedules.create(operator,definition());}
 Map<String,Object> enable(Map<String,Object> schedule){return schedules.state(operator,str(schedule,"id"),Map.of("expectedRevision",schedule.get("revision")),true);}
 Map<String,Object> fire(Map<String,Object> schedule,String key){return schedules.dispatch(str(schedule,"id"),Map.of("tenantId",tenant,"revision",schedule.get("revision"),"fireKey",key));}
 long countRuns(){return p.db.queryForObject("SELECT COUNT(*) FROM agent_runs WHERE tenant_id=?",Long.class,tenant);}
 @Test void newScheduleIsPausedAndKeepsFixedBindingsAndVersion(){var saved=create();assertEquals(false,saved.get("enabled"));assertEquals("SYNCED",saved.get("syncState"));assertEquals("deterministic",saved.get("mode"));assertEquals("SKIP",saved.get("overlapPolicy"));assertEquals(json.read(p.text(p.one("SELECT payload FROM data_snapshots WHERE id=?",snapshot),"payload")).get("digest"),saved.get("snapshotDigest"));assertEquals(1,schedules.versions(operator,str(saved,"id")).size());}
 @Test void scheduleCannotInjectModelOrChangeOwnedContext(){var body=definition();body.put("mode","model");assertThrows(ApiException.class,()->schedules.create(operator,body));body.remove("mode");body.put("ownerSubject","admin");assertThrows(ApiException.class,()->schedules.create(operator,body));}
 @Test void pauseAndOldRevisionBothPreventNewTask(){var original=create();assertEquals("DENIED",fire(original,"paused-fire").get("status"));var active=enable(original);assertEquals("DENIED",fire(original,"stale-fire").get("status"));var paused=schedules.state(operator,str(active,"id"),Map.of("expectedRevision",active.get("revision")),false);assertEquals("DENIED",fire(paused,"later-paused-fire").get("status"));assertEquals(0,countRuns());}
 @Test void repeatedDispatchRetainsOneTaskAndOverlapSkipsOtherFire(){var active=enable(create());var first=fire(active,"stable-fire");assertEquals("CREATED",first.get("status"));assertEquals(first.get("id"),fire(active,"stable-fire").get("id"));assertEquals("SKIPPED",fire(active,"other-fire").get("status"));assertEquals(1,countRuns());verify(jobs,times(1)).submit(any(),anyString());}
 @Test void terminalTaskAllowsNextBatchAndBatchHistoryTracksRealStatus(){var active=enable(create());var first=fire(active,"first");p.db.update("UPDATE agent_runs SET status='COMPLETED' WHERE tenant_id=? AND id=?",tenant,first.get("runId"));assertEquals("CREATED",fire(active,"second").get("status"));assertEquals(2,countRuns());assertTrue(schedules.batches(operator,str(active,"id")).stream().anyMatch(batch->str(batch,"id").equals(first.get("id"))&&str(batch,"status").equals("COMPLETED")));}
 @Test void disabledDirectoryOwnerCannotRunEvenWhenScheduleRemainsEnabled(){var active=enable(create());p.db.update("UPDATE platform_users SET enabled=FALSE WHERE tenant_id=? AND subject_id='owner'",tenant);var denied=fire(active,"disabled-owner");assertEquals("DENIED",denied.get("status"));assertEquals("SCHEDULE_OWNER_DISABLED",denied.get("errorCode"));assertEquals(0,countRuns());}
 @Test void currentPolicyScopeRevocationPreventsDispatch(){var active=enable(create());governance.put(admin,"owner",Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"packageIds",List.of("other-domain"))));assertEquals("DENIED",fire(active,"revoked-scope").get("status"));assertEquals(0,countRuns());}
 @Test void wrongTenantAndDifferentOwnerCannotReadOrUpdateSchedule(){var saved=create();assertThrows(ApiException.class,()->schedules.get(new Identity("other-tenant","owner",Set.of("OPERATOR")),str(saved,"id")));assertThrows(ApiException.class,()->schedules.get(new Identity(tenant,"other-owner",Set.of("OPERATOR")),str(saved,"id")));assertTrue(schedules.list(new Identity("other-tenant","owner",Set.of("OPERATOR"))).isEmpty());}
 @Test void editUsesCASAndPreservesHistory(){var saved=create();var edit=definition();edit.put("expectedRevision",saved.get("revision"));edit.put("name","Changed synthetic schedule");var changed=schedules.update(operator,str(saved,"id"),edit);assertEquals(2L,((Number)changed.get("revision")).longValue());assertThrows(ApiException.class,()->schedules.update(operator,str(saved,"id"),edit));assertEquals(2,schedules.versions(operator,str(saved,"id")).size());}
 @Test void invalidTimeZoneAndIntervalAreRejected(){var body=definition();body.put("timing",Map.of("kind","DAILY","timeZone","Mars/Olympus","hour",9,"minute",0));assertThrows(ApiException.class,()->schedules.create(operator,body));body.put("timing",Map.of("kind","INTERVAL","timeZone","UTC","intervalMinutes",0));assertThrows(ApiException.class,()->schedules.create(operator,body));}
 @Test void pausedManualTriggerCannotUseNativeTemporalBypass(){var saved=create();assertThrows(ApiException.class,()->schedules.trigger(operator,str(saved,"id"),Map.of("expectedRevision",saved.get("revision"),"requestId",UUID.randomUUID().toString())));verify(remote,never()).worker(eq("/schedules/trigger"),anyMap());}
 @Test void syncFailureIsSavedWithoutClaimingSchedulerSuccess(){when(remote.worker(eq("/schedules/sync"),anyMap())).thenThrow(new ApiException(503,"TEMPORAL_UNAVAILABLE","Stub outage"));var saved=create();assertEquals("ERROR",saved.get("syncState"));assertEquals(false,saved.get("enabled"));assertEquals("TEMPORAL_UNAVAILABLE",map(saved.get("scheduler")).get("code"));}
 @Test void scheduleAuditUsesCurrentOwnerReviewerAndTenantAccess(){
  var saved=create();var event=p.one("SELECT * FROM audit_events WHERE tenant_id=? AND resource_id=? AND action_name='SCHEDULE_CREATED'",tenant,saved.get("id"));
  var reviewer=new Identity(tenant,"reviewer",Set.of("REVIEWER"));var peer=new Identity(tenant,"unrelated-builder",Set.of("BUILDER"));
  assertTrue(audit.visible(operator,event));assertTrue(audit.visible(reviewer,event));assertFalse(audit.visible(peer,event));assertFalse(audit.visible(new Identity("another-tenant","owner",Set.of("ADMIN")),event));
  assertTrue(audit.list(reviewer).stream().anyMatch(row->str(row,"resource_id").equals(saved.get("id"))&&str(row,"action_name").equals("SCHEDULE_CREATED")));
  governance.put(admin,reviewer.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",true,"packageIds",List.of("another-package"))));assertFalse(audit.visible(reviewer,event));
  governance.put(admin,operator.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",false)));assertFalse(audit.visible(operator,event));
 }
}
