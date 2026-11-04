package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import static io.uap.core.Json.*;
import java.time.Instant;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Real queue persistence and source policy checks; no external system or model qualification. */
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:source-queue;DB_CLOSE_DELAY=-1",
 "uap.dev-token=queue-fixture-not-production","uap.service-token=queue-service-not-production",
 "uap.outbox-enabled=false","uap.async-enabled=true","uap.job-poll-ms=3600000"})
class SourceAndQueueTest {
 @Autowired PlatformService p;@Autowired ExecutionJobService jobs;@Autowired RunService runs;
 @MockitoBean RemoteServices remote;
 final Identity user=new Identity("queue-tenant","operator",Set.of("OPERATOR"));
 @BeforeEach void clear(){p.db.update("DELETE FROM execution_jobs WHERE tenant_id=?",user.tenantId());p.db.update("DELETE FROM agent_runs WHERE tenant_id=?",user.tenantId());}
 String insert(String status,Map<String,Object> request){String run=PlatformService.uuid(),now=PlatformService.now();var body=new LinkedHashMap<>(request);body.put("roles",user.roles());p.db.update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,'_platform','0.0.0','',?,1,?,'{}',?,?)",run,user.tenantId(),user.subject(),status,p.json.write(body),now,now);return run;}
 @Test void enqueueIsIdempotentAndDoesNotResetAnActiveLease(){String run=insert("CREATED",Map.of("kind","agent"));jobs.submit(user,run);jobs.submit(user,run);assertEquals(1,p.db.queryForObject("SELECT COUNT(*) FROM execution_jobs WHERE run_id=?",Integer.class,run));p.db.update("UPDATE execution_jobs SET state='ACTIVE',lease_owner='existing',attempts=1 WHERE run_id=?",run);jobs.submit(user,run);assertEquals("existing",p.text(p.one("SELECT lease_owner FROM execution_jobs WHERE run_id=?",run),"lease_owner"));}
 @Test void queuedPauseResumeAndCancelNeverContactWorker(){String run=insert("CREATED",Map.of("kind","agent","_harness",Map.of("sessionId","fixture")));jobs.submit(user,run);assertEquals("PAUSED",runs.controlHarnessQueued(user,run,"pause").get("status"));assertEquals("HELD",p.text(p.one("SELECT state FROM execution_jobs WHERE run_id=?",run),"state"));assertEquals("CREATED",runs.controlHarnessQueued(user,run,"resume").get("status"));assertEquals("CANCELLED",runs.controlHarnessQueued(user,run,"cancel").get("status"));assertEquals("DONE",p.text(p.one("SELECT state FROM execution_jobs WHERE run_id=?",run),"state"));org.mockito.Mockito.verifyNoInteractions(remote);}
 @Test void queuedControlDoesNotRaceAlreadyDispatchedRuntime(){String run=insert("CREATED",Map.of("kind","agent","_harness",Map.of()));jobs.submit(user,run);p.db.update("UPDATE execution_jobs SET state='ACTIVE',attempts=1 WHERE run_id=?",run);assertTrue(runs.controlHarnessQueued(user,run,"cancel").isEmpty());assertEquals("CREATED",p.text(p.one("SELECT status FROM agent_runs WHERE id=?",run),"status"));}
 @Test void expiredWriteLeaseBecomesUnknownAndIsNotRequeued(){String run=insert("CREATED",Map.of("kind","action"));jobs.submit(user,run);expire(run);jobs.recoverExpired();assertEquals("UNKNOWN_EFFECT",p.text(p.one("SELECT status FROM agent_runs WHERE id=?",run),"status"));assertEquals("FAILED",p.text(p.one("SELECT state FROM execution_jobs WHERE run_id=?",run),"state"));}
 @Test void interruptedCheckpointedAgentKeepsRunIdentityAndRequeues(){String run=insert("CREATED",Map.of("kind","agent","_runtimeHarness",true));jobs.submit(user,run);p.db.update("UPDATE agent_runs SET status='RUNNING' WHERE id=?",run);expire(run);jobs.recoverExpired();assertEquals("CREATED",p.text(p.one("SELECT status FROM agent_runs WHERE id=?",run),"status"));assertEquals("QUEUED",p.text(p.one("SELECT state FROM execution_jobs WHERE run_id=?",run),"state"));}
 void expire(String run){p.db.update("UPDATE execution_jobs SET state='ACTIVE',lease_owner='dead',lease_until=?,attempts=1 WHERE run_id=?",Instant.now().minusSeconds(5).toString(),run);}
 @Test void unknownAndMixedInputsNeverAuthorizeLiveMutation(){var config=Map.<String,Object>of("sourceMode","live","writeGuarantees",Map.of("atomicVersionCheck",true,"idempotency",true,"effectQuery",true));for(String mode:List.of("mock","mixed","unknown"))assertEquals("LIVE_SOURCE_REQUIRED",assertThrows(ApiException.class,()->SourceProvenance.requireWrite(config,Map.of("sourceMode",mode),"live")).code);assertDoesNotThrow(()->SourceProvenance.requireWrite(config,Map.of("sourceMode","live"),"live"));}
 @Test void liveMutationRequiresAllThreeSourceGuarantees(){assertEquals("LIVE_WRITE_GUARANTEES_REQUIRED",assertThrows(ApiException.class,()->SourceProvenance.requireWrite(Map.of("sourceMode","live","writeGuarantees",Map.of("idempotency",true)),Map.of("sourceMode","live"),"live")).code);}
 @Test void editedSourceObjectLosesOldLiveProvenance(){var object=Map.<String,Object>of("id","c1","type","Customer","revision",2);var owner=Map.<String,Object>of("object_type","Customer","object_id","c1","object_revision",1,"sync_id","sync1");var sync=Map.<String,Object>of("syncId","sync1","sourceProvenance",Map.of("sourceMode","live","provider","source-bank"));assertEquals("unknown",SourceProvenance.capture(Map.of(),List.of(object),List.of(sync),List.of(owner)).get("sourceMode"));}
 @Test void explicitRuntimeDeniesUnknownTargetAndMockInputHistory(){assertEquals("WRITE_SOURCE_MODE_REQUIRED",assertThrows(ApiException.class,()->SourceProvenance.requireWrite(Map.of(),Map.of("sourceMode","mock"),"mock")).code);assertEquals("MOCK_SOURCE_REQUIRED",assertThrows(ApiException.class,()->SourceProvenance.requireWrite(Map.of("sourceMode","mock"),Map.of("sourceMode","unknown"),"mock")).code);}
 @Test void sensitiveShortValuesCannotLeakThroughSummaryOrAlias(){var safe=SensitiveData.mask(Map.of("contact",Map.of("name","张三"),"summary","联系人张三","html","<p>张三</p>"),Map.of("sensitiveFieldNames",List.of("contact")));assertEquals("[REDACTED]",safe.get("contact"));assertEquals("联系人[REDACTED]",safe.get("summary"));assertEquals("<p>[REDACTED]</p>",safe.get("html"));}
 @Test void actualCommandArgumentsNormalizeJsonNumbersWithoutTrustingWorkerDigest(){var original=p.json.read("{\"ownership\":1.0E-7,\"amount\":12.5}");var callback=p.json.read("{\"amount\":12.5,\"ownership\":1e-07}");assertEquals(p.json.hash(p.json.write(original)),p.json.hash(p.json.write(callback)));callback.put("ownership",2e-7);assertNotEquals(p.json.hash(p.json.write(original)),p.json.hash(p.json.write(callback)));}
}
