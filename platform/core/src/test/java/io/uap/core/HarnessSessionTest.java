package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;
import java.time.Instant;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Real control-plane persistence with explicitly mocked remote execution; no model-quality claim. */
@SpringBootTest(properties={
    "spring.datasource.url=jdbc:h2:mem:harness-session-tests;DB_CLOSE_DELAY=-1",
    "uap.dev-token=harness-fixture-token-not-production",
    "uap.service-token=harness-fixture-service-not-production",
    "uap.outbox-enabled=false"
})
class HarnessSessionTest {
    @Autowired PlatformService p;
    @Autowired HarnessService harness;
    @Autowired RunService runs;
    @Autowired GovernanceService governance;
    @Autowired Json json;
    @MockitoBean RemoteServices remote;
    final Identity builder=new Identity("harness-tenant","builder",Set.of("ADMIN"));
    final Identity user=new Identity("harness-tenant","business-user",Set.of("OPERATOR"));
    final Identity other=new Identity("harness-tenant","another-user",Set.of("OPERATOR"));
    static final String PACKAGE="conversation-sample", VERSION="1.0.0", AGENT="analyst";

    @BeforeEach void fixtures(){
        for(String table:List.of("harness_memories","harness_messages","harness_turns","harness_sessions","agent_asset_evaluations","agent_asset_versions","agent_assets","tabular_imports","artifact_revisions","report_artifacts","approval_bindings","agent_runs","mapping_object_ownership","source_syncs","projection_outbox","business_objects","data_snapshots","deployment_history","package_deployments","domain_packages","data_connections","access_policies","audit_events"))p.db.update("DELETE FROM "+table);
        reset(remote);
        // Control-plane fixture only; actual form validation has separate Worker cases.
        when(remote.worker(eq("/contracts/validate-business-input"),anyMap())).thenReturn(Map.of("valid",true));
        when(remote.semantic(eq("/validate"),anyMap())).thenReturn(Map.of("valid",true,"consistent",true,"engine","MOCK_HARNESS_TEST"));
        when(remote.semantic(eq("/decide"),anyMap())).thenReturn(Map.of("decisions",List.of(),"engine",Map.of("name","MOCK_HARNESS_TEST")));
        when(remote.semantic(eq("/snapshot"),anyMap())).thenAnswer(inv->{Map<String,Object> body=inv.getArgument(1);return Map.of("id",body.get("id"),"status","READY","consistent",true,"validation",Map.of("valid",true));});
        when(remote.worker(eq("/packages/validate-definitions"),anyMap())).thenReturn(Map.of("valid",true,"capabilities",List.of()));
        when(remote.worker(eq("/harness/execute"),anyMap())).thenReturn(completed());
        when(remote.worker(eq("/harness/control"),anyMap())).thenReturn(Map.of("accepted",true));
        publish(PACKAGE,"deterministic");
    }

    Map<String,Object> completed(){return Map.of("status","COMPLETED","result",Map.of("summary","已依据合成样例完成分析","modelUsed",false,"skills",List.of()),"reportHtml","<html><body>TEST_ONLY</body></html>","evidence",Map.of("classification","SYNTHETIC_MOCK_EXECUTION"));}
    void publish(String id,String mode){
        var pkg=new LinkedHashMap<String,Object>();pkg.put("id",id);pkg.put("version",VERSION);pkg.put("name","Synthetic conversation application");pkg.put("ontology",Map.of("turtle","","shapes",""));pkg.put("objectTypes",List.of());pkg.put("rules",List.of());pkg.put("tests",List.of());pkg.put("skills",List.of());pkg.put("agents",List.of(Map.of("id",AGENT,"name","Analysis","instructions","Use the authorized immutable snapshot and cite source evidence","skillIds",List.of())));pkg.put("report",Map.of("template","<html><body>{{ summary }}</body></html>"));if(mode!=null)pkg.put("businessApp",Map.of("mode",mode));p.importPackage(builder,pkg);p.publish(builder,id,VERSION);p.createSnapshot(builder,id,VERSION);
    }
    Map<String,Object> session(){return session(user,PACKAGE,false);}
    Map<String,Object> session(Identity who,String pkg,boolean memory){return harness.create(who,Map.of("packageId",pkg,"version",VERSION,"agentId",AGENT,"contextPolicy",Map.of("memoryEnabled",memory)));}
    Map<String,Object> turn(Map<String,Object> session,String client){return harness.turn(user,str(session,"id"),Map.of("prompt","请分析当前业务证据","inputs",Map.of("request","check"),"expectedRevision",session.get("revision"),"clientTurnId",client));}
    long revision(Map<String,Object> value){return ((Number)value.get("revision")).longValue();}
    long count(String table){return p.db.queryForObject("SELECT COUNT(*) FROM "+table,Long.class);}

    @Test void creationPinsAuthorizedPackageAgentAndSnapshot(){
        var s=session();assertEquals("OPEN",s.get("status"));assertEquals(PACKAGE,s.get("packageId"));assertEquals(AGENT,s.get("agentId"));assertEquals(VERSION,s.get("version"));assertFalse(str(s,"snapshotId").isBlank());assertEquals(false,map(s.get("contextPolicy")).get("memoryEnabled"));assertEquals(1,harness.list(user).size());
    }
    @Test void sessionOwnerBoundaryAlsoAppliesToAdministrators(){
        var s=session();assertEquals(404,assertThrows(ApiException.class,()->harness.get(other,str(s,"id"))).status);assertEquals(404,assertThrows(ApiException.class,()->harness.get(builder,str(s,"id"))).status);assertTrue(harness.list(other).isEmpty());
    }
    @Test void foreignTenantCannotReadOrMutateSession(){
        var s=session();var foreign=new Identity("foreign-tenant",user.subject(),Set.of("ADMIN"));assertEquals(404,assertThrows(ApiException.class,()->harness.get(foreign,str(s,"id"))).status);assertEquals(404,assertThrows(ApiException.class,()->harness.saveMemory(foreign,str(s,"id"),Map.of("content","outside scope"))).status);
    }
    @Test void revokedUserCannotReadContinueOrRetrieveMemory(){
        var s=session();governance.put(builder,user.subject(),Map.of("expectedRevision",0,"policy",Map.of("enabled",false,"roles",List.of("OPERATOR"))));assertEquals(403,assertThrows(ApiException.class,()->harness.get(user,str(s,"id"))).status);assertEquals(403,assertThrows(ApiException.class,()->turn(s,"revoked-turn")).status);assertEquals(403,assertThrows(ApiException.class,()->harness.memories(user,str(s,"id"))).status);assertEquals(0,count("agent_runs"));
    }
    @Test void staleSessionRevisionDoesNotCreateTurnOrExecution(){
        var s=session();assertThrows(ApiException.class,()->harness.turn(user,str(s,"id"),Map.of("prompt","check","expectedRevision",0,"clientTurnId","stale-turn")));assertEquals(0,count("harness_turns"));assertEquals(0,count("agent_runs"));verify(remote,never()).worker(eq("/harness/execute"),anyMap());
    }
    @Test void completedTurnPersistsBothMessagesAndBusinessRun(){
        var s=session();var response=turn(s,"first-turn");var run=map(response.get("run"));assertEquals("COMPLETED",run.get("status"));assertEquals("OPEN",map(response.get("session")).get("status"));assertTrue(revision(map(response.get("session")))>revision(s));assertEquals(2,Json.list(harness.get(user,str(s,"id")).get("messages")).size());assertEquals(1,count("agent_runs"));assertEquals(1,count("report_artifacts"));
    }
    @Test void identicalClientTurnRetryReusesExactlyOnePersistedRun(){
        var s=session();var first=turn(s,"same-turn");var second=turn(s,"same-turn");assertEquals(map(first.get("run")).get("id"),map(second.get("run")).get("id"));assertEquals(true,second.get("reused"));assertEquals(1,count("agent_runs"));assertEquals(1,count("harness_turns"));assertEquals(2,count("harness_messages"));verify(remote,times(1)).worker(eq("/harness/execute"),anyMap());
    }
    @Test void reusingClientTurnIdWithDifferentInputsIsRejected(){
        var s=session();turn(s,"bound-turn");assertEquals(409,assertThrows(ApiException.class,()->harness.turn(user,str(s,"id"),Map.of("prompt","different request","inputs",Map.of("request","different"),"expectedRevision",1,"clientTurnId","bound-turn"))).status);assertEquals(1,count("agent_runs"));verify(remote,times(1)).worker(eq("/harness/execute"),anyMap());
    }
    @Test void runAndWorkerModeComeFromReleasedBusinessConfiguration(){
        var s=session();var response=turn(s,"business-mode");assertEquals("deterministic",map(response.get("run")).get("mode"));verify(remote).worker(eq("/harness/execute"),argThat(body->"deterministic".equals(body.get("mode"))&&user.subject().equals(map(body.get("context")).get("subject"))));
    }
    @Test void missingBusinessModeUsesSameDeterministicDefaultAsBusinessTasks(){
        publish("mode-default",null);var s=session(user,"mode-default",false);var response=turn(s,"mode-default-turn");assertEquals("deterministic",map(response.get("run")).get("mode"));verify(remote).worker(eq("/harness/execute"),argThat(body->"deterministic".equals(body.get("mode"))));
    }
    @Test void memoryCrudUsesRevisionsAndDoesNotRewritePriorExecutionEvidence(){
        var s=session(user,PACKAGE,true);String sid=str(s,"id");var note=harness.saveMemory(user,sid,Map.of("content","请优先展示证据"));assertEquals("user_note_not_verified_fact",note.get("kind"));var response=turn(s,"memory-before-edit");String runId=str(map(response.get("run")),"id");var saved=json.read(p.text(runs.row(user,runId),"request_payload"));assertEquals("请优先展示证据",Json.list(map(saved.get("_harness")).get("memories")).getFirst().get("content"));
        var updated=harness.updateMemory(user,sid,str(note,"id"),Map.of("content","同时展示信息缺口","expectedRevision",1));assertEquals(2L,revision(updated));assertThrows(ApiException.class,()->harness.updateMemory(user,sid,str(note,"id"),Map.of("content","stale","expectedRevision",1)));assertThrows(ApiException.class,()->harness.deleteMemory(user,sid,str(note,"id"),1));assertEquals(true,harness.deleteMemory(user,sid,str(note,"id"),2).get("deleted"));assertTrue(harness.memories(user,sid).isEmpty());assertEquals("请优先展示证据",Json.list(map(json.read(p.text(runs.row(user,runId),"request_payload")).get("_harness")).get("memories")).getFirst().get("content"));
    }
    @Test void expiredMemoryIsExcludedWithoutDeletingHistoricalRecord(){
        var s=session(user,PACKAGE,true);String sid=str(s,"id");var note=harness.saveMemory(user,sid,Map.of("content","临时偏好","expiresAt",Instant.now().plusSeconds(3600).toString()));p.db.update("UPDATE harness_memories SET expires_at=? WHERE id=?",Instant.now().minusSeconds(1).toString(),note.get("id"));assertTrue(harness.memories(user,sid).isEmpty());assertEquals(1,count("harness_memories"));
    }
    @Test void invalidOrPastMemoryExpiryIsRejected(){
        var s=session();String sid=str(s,"id");assertThrows(ApiException.class,()->harness.saveMemory(user,sid,Map.of("content","note","expiresAt","tomorrow")));assertThrows(ApiException.class,()->harness.saveMemory(user,sid,Map.of("content","note","expiresAt",Instant.now().minusSeconds(1).toString())));assertEquals(0,count("harness_memories"));
    }
    @Test void memoriesAreScopedToSubjectAndApplication(){
        publish("other-application","deterministic");var s=session();harness.saveMemory(user,str(s,"id"),Map.of("content","private preference"));var otherUser=session(other,PACKAGE,true);var otherApp=session(user,"other-application",true);assertTrue(harness.memories(other,str(otherUser,"id")).isEmpty());assertTrue(harness.memories(user,str(otherApp,"id")).isEmpty());
    }
    @Test void disabledMemoryPolicyNeverSuppliesStoredNotesToWorker(){
        var s=session();harness.saveMemory(user,str(s,"id"),Map.of("content","not opted in"));turn(s,"memory-disabled-turn");verify(remote).worker(eq("/harness/execute"),argThat(body->Json.list(map(body.get("harness")).get("memories")).isEmpty()));
    }
    @Test void unsupportedContextPolicyAndOutOfRangeBudgetsAreRejected(){
        for(var policy:List.of(Map.of("maxCharacters",3999),Map.of("recentTurns",0),Map.of("memoryEnabled","yes"),Map.of("trustedIdentity","admin")))assertThrows(ApiException.class,()->harness.create(user,Map.of("packageId",PACKAGE,"version",VERSION,"agentId",AGENT,"contextPolicy",policy)));assertEquals(0,count("harness_sessions"));
    }
    @Test void closingIdleSessionPreservesHistoryAndPreventsNewTurns(){
        var s=session();var response=turn(s,"before-close");var current=map(response.get("session"));var closed=harness.control(user,str(s,"id"),"close",Map.of("expectedRevision",current.get("revision")));assertEquals("CLOSED",closed.get("status"));assertEquals(2,Json.list(closed.get("messages")).size());assertEquals(409,assertThrows(ApiException.class,()->turn(closed,"after-close")).status);assertEquals(1,count("agent_runs"));
    }
    @Test void closedSessionCannotBeReopenedByCancelOrResume(){
        var s=session();var closed=harness.control(user,str(s,"id"),"close",Map.of("expectedRevision",s.get("revision")));assertThrows(ApiException.class,()->harness.control(user,str(s,"id"),"cancel",Map.of("expectedRevision",closed.get("revision"))));assertThrows(ApiException.class,()->harness.control(user,str(s,"id"),"resume",Map.of("expectedRevision",closed.get("revision"))));assertEquals("CLOSED",harness.get(user,str(s,"id")).get("status"));
    }
    @Test void busySessionCannotCloseWhileItsTurnIsInFlight(){
        var s=session();p.db.update("UPDATE harness_sessions SET status='BUSY',revision=revision+1 WHERE id=?",s.get("id"));var busy=harness.get(user,str(s,"id"));assertThrows(ApiException.class,()->harness.control(user,str(s,"id"),"close",Map.of("expectedRevision",busy.get("revision"))));assertEquals("BUSY",harness.get(user,str(s,"id")).get("status"));
    }
    @Test void closingPausedSessionCancelsRuntimeWithoutClaimingToReverseEffects(){
        when(remote.worker(eq("/harness/execute"),anyMap())).thenReturn(Map.of("status","PAUSED","result",Map.of("summary","Paused at safe boundary"),"evidence",Map.of("testOnly",true)));var s=session();var response=turn(s,"paused-turn");var paused=map(response.get("session"));String runId=str(map(response.get("run")),"id");assertEquals("PAUSED",paused.get("status"));var closed=harness.control(user,str(s,"id"),"close",Map.of("expectedRevision",paused.get("revision")));assertEquals("CLOSED",closed.get("status"));assertEquals("CANCELLED",runs.get(user,runId).get("status"));verify(remote).worker(eq("/harness/control"),argThat(body->"cancel".equals(body.get("action"))));
    }
    @Test void lateCompletionCannotUndoCancellationOrReplaceTheNewActiveTurn(){
        when(remote.worker(eq("/harness/execute"),anyMap())).thenReturn(Map.of("status","PAUSED","result",Map.of("summary","Paused fixture"),"evidence",Map.of("testOnly",true)));
        var s=session();String sid=str(s,"id");var first=turn(s,"cancelled-before-late-complete");var firstRun=map(first.get("run"));String firstRunId=str(firstRun,"id");var saved=json.read(p.text(runs.row(user,firstRunId),"request_payload"));String firstTurnId=str(map(saved.get("_harness")),"turnId");
        var cancelled=harness.control(user,sid,"cancel",Map.of("expectedRevision",map(first.get("session")).get("revision")));var late=Map.<String,Object>of("id",firstRunId,"status","COMPLETED","result",Map.of("summary","This late result must not replace cancelled work"));harness.complete(user,sid,firstTurnId,late);
        var afterLate=harness.get(user,sid);assertEquals("OPEN",afterLate.get("status"));assertEquals(cancelled.get("revision"),afterLate.get("revision"));assertEquals("CANCELLED",p.text(p.one("SELECT status FROM harness_turns WHERE id=?",firstTurnId),"status"));assertEquals(1,Json.list(afterLate.get("messages")).size());
        var second=turn(afterLate,"newer-active-turn");String secondRunId=str(map(second.get("run")),"id");p.db.update("UPDATE harness_sessions SET status='BUSY' WHERE id=?",sid);var newer=harness.get(user,sid);harness.complete(user,sid,firstTurnId,late);
        // GET reconciles the newer run's persisted PAUSED state before an obsolete completion arrives.
        // The old completion must preserve that state, its revision, the new run binding and cancellation.
        var afterSecondLate=harness.get(user,sid);assertEquals("PAUSED",afterSecondLate.get("status"));assertEquals(newer.get("revision"),afterSecondLate.get("revision"));assertEquals(secondRunId,afterSecondLate.get("lastRunId"));assertEquals("CANCELLED",runs.get(user,firstRunId).get("status"));assertEquals(2,Json.list(afterSecondLate.get("messages")).size());
    }
    @Test void runtimeControlsCannotChangeAnUnboundTurnReservation(){
        var s=session();String sid=str(s,"id");p.db.update("UPDATE harness_sessions SET status='BUSY',revision=revision+1,active_run_id=NULL WHERE id=?",sid);var binding=harness.get(user,sid);
        for(String action:List.of("pause","resume","cancel","close"))assertEquals(409,assertThrows(ApiException.class,()->harness.control(user,sid,action,Map.of("expectedRevision",binding.get("revision")))).status);
        var unchanged=harness.get(user,sid);assertEquals("BUSY",unchanged.get("status"));assertEquals(binding.get("revision"),unchanged.get("revision"));assertEquals("",unchanged.get("lastRunId"));assertEquals(0,count("agent_runs"));verify(remote,never()).worker(eq("/harness/control"),anyMap());
    }
    @Test void genericRunCancelAndRecoveryCannotBypassHarnessSessionControls(){
        when(remote.worker(eq("/harness/execute"),anyMap())).thenReturn(Map.of("status","FAILED","error",Map.of("code","FIXTURE_FAILURE"),"evidence",Map.of("testOnly",true)));var s=session();var response=turn(s,"failed-runtime-turn");var run=map(response.get("run"));String runId=str(run,"id");assertEquals("FAILED",run.get("status"));
        assertEquals(409,assertThrows(ApiException.class,()->runs.cancel(user,runId,Map.of("expectedRevision",run.get("revision")))).status);assertEquals(409,assertThrows(ApiException.class,()->runs.recover(user,runId,Map.of("expectedRevision",run.get("revision")))).status);
        var unchanged=runs.get(user,runId);assertEquals("FAILED",unchanged.get("status"));assertEquals(run.get("revision"),unchanged.get("revision"));assertEquals(1,count("agent_runs"));assertEquals("PAUSED",harness.get(user,str(s,"id")).get("status"));verify(remote,times(1)).worker(eq("/harness/execute"),anyMap());verify(remote,never()).worker(eq("/execute"),anyMap());
    }
}
