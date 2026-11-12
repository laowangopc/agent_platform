package io.uap.core;
import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
@SpringBootTest(properties={"spring.datasource.url=jdbc:h2:mem:collaboration;DB_CLOSE_DELAY=-1","uap.dev-token=collaboration-test-only","uap.service-token=collaboration-service-test-only","uap.outbox-enabled=false"})
class CollaborationIntegrationTest {
 @Autowired CollaborationService s;@Autowired PlatformService p;
 final Identity admin=new Identity("team-tenant","owner",Set.of("ADMIN"));
 @BeforeEach void setup(){
  for(String t:List.of("collaboration_files","collaboration_events","collaboration_tasks","collaboration_members","agent_runs","platform_assets","platform_users"))p.db.update("DELETE FROM "+t);
  String now=PlatformService.now();p.db.update("INSERT INTO platform_users VALUES (?,?,?,?,?,?,?,?,?,?,?)",admin.tenantId(),admin.subject(),"owner","Owner","",p.json.write(List.of("ADMIN")),true,"TEST_ONLY",1,now,now);
  s.project(admin,Map.of("id","project-a","name","Project A"));
 }
 Map<String,Object> task(String key,List<String> deps){return s.create(admin,"project-a",Map.of("clientTaskId",key,"type","web","title",key,"prompt","Build a static task board","dependencies",deps));}
 Map<String,Object> activate(Map<String,Object> t){return s.activate(str(t,"id"),Map.of("eventId",t.get("eventId"),"activationId",t.get("eventId"),"assignmentId","assignment-"+t.get("eventId"),"ticketId","ticket-"+t.get("eventId"),"rootSessionId","team-"+t.get("eventId")));}
 Map<String,Object> finish(Map<String,Object> t,String status){return s.finish(str(t,"id"),Map.of("runId",t.get("runId"),"activationId",t.get("activationId"),"status",status,"result",Map.of("summary","model result"),"files",List.of(Map.of("name","index.html","content","<h1>示例</h1>"))));}
 @Test void dependenciesRequireSuccessfulExecutionAndReplayKeepsRun(){
  var a=task("a",List.of());var b=task("b",List.of(str(a,"id")));assertEquals("WAITING_DEPENDENCY",b.get("status"));
  assertThrows(ApiException.class,()->activate(b));assertEquals(0,p.db.queryForObject("SELECT count(*) FROM agent_runs",Integer.class));
  var running=activate(a);assertEquals(running.get("runId"),activate(a).get("runId"));var done=finish(running,"SUCCEEDED");
  assertEquals("READY",s.get(admin,str(b,"id")).get("status"));
  s.action(admin,str(a,"id"),Map.of("action","accept","expectedRevision",done.get("revision")));assertEquals("READY",s.get(admin,str(b,"id")).get("status"));
  var f=list(done.get("reportFiles")).getFirst();byte[] bytes="<h1>示例</h1>".getBytes(java.nio.charset.StandardCharsets.UTF_8);assertEquals(bytes.length,((Number)f.get("bytes")).intValue());assertEquals(p.json.hash("<h1>示例</h1>"),f.get("sha256"));
 }
 @Test void projectAndTenantIsolationAndLiveRevocation(){
  var task=task("protected",List.of());assertThrows(ApiException.class,()->s.get(new Identity("other-tenant","owner",Set.of("ADMIN")),str(task,"id")));
  assertThrows(ApiException.class,()->s.get(new Identity(admin.tenantId(),"outsider",Set.of("BUILDER")),str(task,"id")));
  var running=activate(task);p.db.update("UPDATE platform_users SET enabled=false WHERE tenant_id=? AND subject_id=?",admin.tenantId(),admin.subject());assertThrows(ApiException.class,()->finish(running,"SUCCEEDED"));
 }
 @Test void cancelRetryPreservesOldRunAndRejectsLateWrites(){
  var running=activate(task("retry",List.of()));var canceled=s.action(admin,str(running,"id"),Map.of("action","cancel","expectedRevision",running.get("revision")));
  assertThrows(ApiException.class,()->s.event(str(running,"id"),Map.of("runId",running.get("runId"),"activationId",running.get("activationId"),"eventId","late")));
  var retry=s.action(admin,str(running,"id"),Map.of("action","retry","expectedRevision",canceled.get("revision")));var next=activate(retry);assertNotEquals(next.get("runId"),running.get("runId"));assertEquals("CANCELED",p.text(p.one("SELECT status FROM agent_runs WHERE id=?",running.get("runId")),"status"));assertEquals("CANCELED",s.historicalRun(admin,str(running,"id"),str(running,"runId")).get("status"));assertEquals(2,list(next.get("runHistory")).size());
  var partial=finish(next,"PARTIAL");assertThrows(ApiException.class,()->s.action(admin,str(next,"id"),Map.of("action","accept","expectedRevision",partial.get("revision"))));
 }
 @Test void decisionsAreDurableGroupedAndAnswersCreateExplicitNewAttempt(){
  var running=activate(task("decision",List.of()));
  s.finish(str(running,"id"),Map.of("runId",running.get("runId"),"activationId",running.get("activationId"),"status","PARTIAL","result",Map.of("summary","Needs a limit","questions",List.of("Which concurrency limit?","Which timeout?")),"files",List.of()));
  var questions=s.decisions(admin,"project-a");assertEquals(2,questions.size());
  var first=new LinkedHashMap<>(questions.getFirst());first.put("answer","2");var second=new LinkedHashMap<>(questions.getLast());second.put("answer","30 seconds");
  assertThrows(ApiException.class,()->s.answer(admin,"project-a",Map.of("answers",List.of(first))));
  var next=s.answer(admin,"project-a",Map.of("answers",List.of(first,second))).getFirst();assertEquals("READY",next.get("status"));assertNotEquals(running.get("inputDigest"),next.get("inputDigest"));assertEquals(2,list(map(next.get("input")).get("decisions")).size());assertTrue(s.decisions(admin,"project-a").isEmpty());assertEquals("PARTIAL",s.historicalRun(admin,str(running,"id"),str(running,"runId")).get("status"));
  assertThrows(ApiException.class,()->s.answer(admin,"project-a",Map.of("answers",List.of(first,second))));
 }
}
