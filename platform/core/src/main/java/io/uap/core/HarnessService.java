package io.uap.core;

import static io.uap.core.Json.*;
import java.time.Instant;
import java.util.*;
import org.springframework.stereotype.Service;

/** Platform-owned conversation protocol. LangGraph types never cross this boundary. */
@Service
public class HarnessService {
 @org.springframework.beans.factory.annotation.Autowired org.springframework.beans.factory.ObjectProvider<BusinessApplicationService> business;
 @org.springframework.beans.factory.annotation.Autowired EnvironmentBindingService environments;
 final PlatformService p; final RunService runs; final GovernanceService governance;
 final RemoteServices remote; final Json json;
 public HarnessService(PlatformService p,RunService runs,GovernanceService governance,RemoteServices remote,Json json){
  this.p=p;this.runs=runs;this.governance=governance;this.remote=remote;this.json=json;
 }
 Map<String,Object> row(Identity who,String session){
  var row=p.one("SELECT * FROM harness_sessions WHERE id=? AND tenant_id=?",session,who.tenantId());
  if(!p.text(row,"subject_id").equals(who.subject()))throw ApiException.missing();
  governance.check(who,"harness.read",p.text(row,"package_id"),null);
  var pkg=p.packageRow(who,p.text(row,"package_id"),p.text(row,"package_version"));
  if(!p.text(pkg,"digest").equals(p.text(row,"package_digest")))throw ApiException.conflict("Session package digest changed");
  environments.sessionBinding(who,row);p.snapshot(who,p.text(row,"snapshot_id"));return row;
 }
 public List<Map<String,Object>> list(Identity who){
  governance.check(who,"harness.read",null,null);var result=new ArrayList<Map<String,Object>>();
  for(var r:p.db.queryForList("SELECT id FROM harness_sessions WHERE tenant_id=? AND subject_id=? AND environment_id=? ORDER BY updated_at DESC LIMIT 200",who.tenantId(),who.subject(),environments.environmentId())){
   try{result.add(get(who,p.text(r,"id")));}catch(ApiException e){if(e.status!=403&&e.status!=404)throw e;}
  }return result;
 }
 public Map<String,Object> get(Identity who,String session){
  var r=row(who,session);
  if(Set.of("BUSY","PAUSE_REQUESTED").contains(p.text(r,"status"))&&!p.text(r,"active_run_id").isBlank()){
   var active=runs.get(who,p.text(r,"active_run_id"));
   if(!Set.of("CREATED","RUNNING","APPROVED").contains(str(active,"status"))){var saved=p.runRequest(runs.row(who,str(active,"id")));complete(who,session,str(map(saved.get("_harness")),"turnId"),active);r=row(who,session);}
  }
  var out=new LinkedHashMap<String,Object>();
  String[][] fields={{"id","id"},{"packageId","package_id"},{"version","package_version"},{"agentId","agent_id"},{"snapshotId","snapshot_id"},{"title","title"},{"status","status"},{"lastRunId","active_run_id"},{"createdAt","created_at"},{"updatedAt","updated_at"}};
  for(var k:fields)out.put(k[0],p.text(r,k[1]));
  out.put("environmentBinding",environments.sessionBinding(who,r));out.put("sourceMode",p.snapshot(who,p.text(r,"snapshot_id")).getOrDefault("sourceMode","unknown"));out.put("inputSchema",map(map(p.rawPackage(who,p.text(r,"package_id"),p.text(r,"package_version"))).get("businessApp")).getOrDefault("inputSchema",Map.of("type","object","properties",Map.of())));out.put("revision",PlatformService.col(r,"revision"));out.put("contextPolicy",json.read(p.text(r,"policy_payload")));
  var messages=new ArrayList<Map<String,Object>>();
  for(var m:p.db.queryForList("SELECT * FROM (SELECT * FROM harness_messages WHERE tenant_id=? AND session_id=? ORDER BY created_at DESC,id DESC LIMIT 500) recent ORDER BY created_at,id",who.tenantId(),session)){
   if(!p.text(m,"run_id").isBlank())runs.row(who,p.text(m,"run_id"));
   messages.add(Map.of("id",p.text(m,"id"),"role",p.text(m,"role_name"),"content",p.text(m,"content"),"runId",p.text(m,"run_id"),"createdAt",p.text(m,"created_at")));
  }
  out.put("messages",messages);out.put("olderMessagesArchived",p.db.queryForObject("SELECT COUNT(*) FROM harness_messages WHERE tenant_id=? AND session_id=?",Long.class,who.tenantId(),session)>messages.size());out.put("memoryPolicy","explicit-user-notes-only; never authoritative business facts");return out;
 }
 public Map<String,Object> create(Identity who,Map<String,Object> input){return create(who,input,false);}
 /** businessEntry: opened from the business workbench assistant (/api/business/agent-chat). BUSINESS_USER may then open and
  * drive its own sessions through business.submit, as with a one-shot business task; /api/harness stays OPERATOR/BUILDER. */
 void authorizeEntry(Identity who,String pkg,boolean businessEntry){var effective=governance.effective(who);
  if(!businessEntry){effective.require("OPERATOR","BUILDER");governance.check(who,"harness.manage",pkg,null);return;}
  effective.require("OPERATOR","BUILDER","BUSINESS_USER");governance.check(who,"business.submit",pkg,null);
  if(!Collections.disjoint(effective.roles(),Set.of("ADMIN","OPERATOR","BUILDER")))governance.check(who,"harness.manage",pkg,null);}
 Map<String,Object> create(Identity who,Map<String,Object> input,boolean businessEntry){
  if(!Set.of("packageId","version","agentId","snapshotId","title","contextPolicy").containsAll(input.keySet()))throw ApiException.bad("Session creation rejects identity and environment overrides");
  String pkg=id(required(input,"packageId")),version=version(required(input,"version"));
  authorizeEntry(who,pkg,businessEntry);p.requirePublished(who,pkg,version);var definition=p.rawPackage(who,pkg,version);String agent=id(required(input,"agentId"));
  if(Json.list(definition.get("agents")).stream().noneMatch(a->str(a,"id").equals(agent)))throw ApiException.bad("Unknown Agent");
  String primary=str(map(definition.get("businessApp")),"agentId");if(primary.isBlank()&&!Json.list(definition.get("agents")).isEmpty())primary=str(Json.list(definition.get("agents")).getFirst(),"id");
  if(environments.strict()&&!agent.equals(primary))throw ApiException.bad("Strict application sessions must use their published primary Agent");
  var environment=environments.binding(who,p.packageData(who,pkg,version));
  String snapshot=str(input,"snapshotId");if(snapshot.isBlank())snapshot=latestSnapshot(who,pkg,version);
  var snap=p.snapshot(who,snapshot);if(str(snap,"purpose").equals("CANDIDATE_EVALUATION"))throw ApiException.conflict("Candidate snapshots cannot start business sessions");if(!str(snap,"status").equals("READY")||!str(snap,"packageId").equals(pkg)||!str(snap,"version").equals(version))throw ApiException.conflict("Session requires an authorized READY snapshot of its package version");
  var policy=new LinkedHashMap<String,Object>();var requested=map(input.get("contextPolicy"));
  for(String key:requested.keySet())if(!Set.of("maxCharacters","recentTurns","memoryEnabled").contains(key))throw ApiException.bad("Unknown context policy field");
  policy.put("maxCharacters",bounded(requested,"maxCharacters",24000,4000,80000));policy.put("recentTurns",bounded(requested,"recentTurns",6,1,20));
  if(requested.containsKey("memoryEnabled")&&!(requested.get("memoryEnabled") instanceof Boolean))throw ApiException.bad("memoryEnabled must be a boolean");
  policy.put("memoryEnabled",Boolean.TRUE.equals(requested.get("memoryEnabled")));policy.put("strategy","extractive-relevance-and-recent-turns-v1");
  String session=PlatformService.uuid(),now=PlatformService.now(),title=str(input,"title");if(title.isBlank())title=str(definition,"name")+" · 业务会话";if(title.length()>300)throw ApiException.bad("Title exceeds 300 characters");
  p.db.update("INSERT INTO harness_sessions(id,tenant_id,subject_id,package_id,package_version,package_digest,agent_id,snapshot_id,title,status,revision,policy_payload,active_run_id,created_at,updated_at,environment_id,app_id,deployment_revision,environment_binding) VALUES (?,?,?,?,?,?,?,?,?,'OPEN',1,?,NULL,?,?,?,?,?,?)",session,who.tenantId(),who.subject(),pkg,version,snap.get("packageDigest"),agent,snapshot,title,json.write(policy),now,now,environments.environmentId(),pkg,environment.get("deploymentRevision"),json.write(environment));
  p.audit(who,"HARNESS_SESSION_CREATED",session,Map.of("packageId",pkg,"version",version,"agentId",agent));return get(who,session);
 }
 String latestSnapshot(Identity who,String pkg,String version){
  for(var s:p.snapshots(who,pkg))if(str(s,"version").equals(version)&&str(s,"status").equals("READY")&&!str(s,"purpose").equals("CANDIDATE_EVALUATION"))return str(s,"id");
  throw new ApiException(409,"READY_SNAPSHOT_REQUIRED","Application data is not ready; ask its maintainer to synchronize and validate data");
 }
 int bounded(Map<String,Object> values,String key,int fallback,int low,int high){Object value=values.getOrDefault(key,fallback);if(!(value instanceof Number n)||n.doubleValue()!=n.intValue()||n.intValue()<low||n.intValue()>high)throw ApiException.bad(key+" is outside its supported range");return ((Number)value).intValue();}
 public Map<String,Object> turn(Identity who,String session,Map<String,Object> input){return turn(who,session,input,false);}
 Map<String,Object> turn(Identity who,String session,Map<String,Object> input,boolean businessEntry){
  if(!Set.of("prompt","inputs","expectedRevision","clientTurnId").containsAll(input.keySet()))throw ApiException.bad("Session turns reject trusted binding and identity overrides");
  var current=row(who,session);authorizeEntry(who,p.text(current,"package_id"),businessEntry);
  String prompt=required(input,"prompt"),client=id(required(input,"clientTurnId"));if(prompt.length()>16000)throw ApiException.bad("Prompt exceeds 16000 characters");
  if(input.containsKey("inputs")&&!(input.get("inputs") instanceof Map))throw ApiException.bad("inputs must be an object");
  var incoming=Map.of("prompt",prompt,"inputs",map(input.get("inputs")));String digest=json.hash(json.write(incoming));
  var existing=p.db.queryForList("SELECT * FROM harness_turns WHERE tenant_id=? AND session_id=? AND client_turn_id=?",who.tenantId(),session,client);
  if(!existing.isEmpty()){
   var old=existing.getFirst();if(!p.text(old,"request_digest").equals(digest))throw ApiException.conflict("Turn idempotency key was used for different inputs");
   return Map.of("session",get(who,session),"run",p.text(old,"run_id").isBlank()?Map.of("status",p.text(old,"status")):runs.get(who,p.text(old,"run_id")),"reused",true);
  }
  if(!p.text(current,"status").equals("OPEN"))throw ApiException.conflict("Session is closed or has an unfinished turn");
  var form=p.rawPackage(who,p.text(current,"package_id"),p.text(current,"package_version"));
  business.getObject().validateInputs(map(map(form.get("businessApp")).get("inputSchema")),map(input.get("inputs")));
  long expected=PlatformService.revision(input.get("expectedRevision"));String turn=PlatformService.uuid(),now=PlatformService.now();
  var request=new LinkedHashMap<String,Object>();request.put("packageId",p.text(current,"package_id"));request.put("version",p.text(current,"package_version"));request.put("snapshotId",p.text(current,"snapshot_id"));request.put("agentId",p.text(current,"agent_id"));request.put("prompt",prompt);request.put("inputs",incoming.get("inputs"));
  var pkg=p.rawPackage(who,p.text(current,"package_id"),p.text(current,"package_version"));String mode=str(map(pkg.get("businessApp")),"mode");if(mode.isBlank())mode="deterministic";if(!Set.of("model","deterministic").contains(mode))throw ApiException.bad("Application execution mode is invalid");request.put("mode",mode);
  var harness=new LinkedHashMap<String,Object>();harness.put("sessionId",session);harness.put("turnId",turn);harness.put("contextPolicy",json.read(p.text(current,"policy_payload")));
  harness.put("history",get(who,session).get("messages"));harness.put("memories",Boolean.TRUE.equals(map(harness.get("contextPolicy")).get("memoryEnabled"))?memories(who,session):List.of());request.put("_harness",harness);request.put("_environmentBinding",environments.sessionBinding(who,current));
  p.tx.execute(tx->{
   if(p.db.update("UPDATE harness_sessions SET status='BUSY',revision=revision+1,active_run_id=NULL,updated_at=? WHERE id=? AND tenant_id=? AND subject_id=? AND revision=? AND status='OPEN'",now,session,who.tenantId(),who.subject(),expected)!=1)throw ApiException.conflict("Session changed or has an unfinished turn");
   p.db.update("INSERT INTO harness_turns VALUES (?,?,?,?,?,?,'RUNNING',NULL,?,?)",turn,who.tenantId(),session,client,digest,json.write(request),now,now);
   p.db.update("INSERT INTO harness_messages VALUES (?,?,?,?,?,?,NULL,?)",PlatformService.uuid(),who.tenantId(),session,turn,"user",prompt,now);return null;
  });
  try{var run=businessEntry?runs.createHarnessBusinessTurn(who,request):runs.create(who,request);complete(who,session,turn,run);return Map.of("session",get(who,session),"run",run);}
  catch(RuntimeException e){p.db.update("UPDATE harness_sessions SET status='OPEN',revision=revision+1,updated_at=? WHERE id=? AND tenant_id=? AND status='BUSY' AND revision=? AND active_run_id IS NULL",PlatformService.now(),session,who.tenantId(),expected+1);p.db.update("UPDATE harness_turns SET status='FAILED',updated_at=? WHERE id=? AND run_id IS NULL",PlatformService.now(),turn);throw e;}
 }
 void validateRequest(Identity who,Map<String,Object> request){
  var h=map(request.get("_harness"));var session=row(who,required(h,"sessionId"));
  var turn=p.one("SELECT * FROM harness_turns WHERE id=? AND tenant_id=? AND session_id=?",required(h,"turnId"),who.tenantId(),p.text(session,"id"));
  if(!p.text(turn,"run_id").isBlank())throw ApiException.conflict("This persisted turn already owns a run; use its idempotent turn endpoint or checkpoint resume");
  if(!json.hash(json.write(request)).equals(json.hash(p.text(turn,"request_payload"))))throw ApiException.conflict("Harness inputs must match the server-persisted turn");
  if(!Set.of("BUSY","PAUSED","PAUSE_REQUESTED").contains(p.text(session,"status")))throw ApiException.conflict("Harness session is not active");
 }
 void bindRun(Identity who,Map<String,Object> request,String run){
  var h=map(request.get("_harness"));
  var session=p.one("SELECT * FROM harness_sessions WHERE id=? AND tenant_id=? FOR UPDATE",required(h,"sessionId"),who.tenantId());
  if(!p.text(session,"subject_id").equals(who.subject())||!p.text(session,"status").equals("BUSY")||!p.text(session,"active_run_id").isBlank())throw ApiException.conflict("Session no longer owns the unbound turn");
  if(p.db.update("UPDATE harness_turns SET run_id=? WHERE id=? AND tenant_id=? AND session_id=? AND status='RUNNING' AND run_id IS NULL",run,required(h,"turnId"),who.tenantId(),required(h,"sessionId"))!=1)throw ApiException.conflict("Turn already owns an execution");
  p.db.update("UPDATE harness_sessions SET active_run_id=?,updated_at=? WHERE id=? AND tenant_id=?",run,PlatformService.now(),required(h,"sessionId"),who.tenantId());
  p.db.update("UPDATE harness_messages SET run_id=? WHERE turn_id=? AND tenant_id=?",run,required(h,"turnId"),who.tenantId());
 }
 void complete(Identity who,String session,String turn,Map<String,Object> run){
  String status=str(run,"status"),now=PlatformService.now();if(Set.of("CREATED","RUNNING","APPROVED").contains(status))return;boolean resumable=Set.of("PAUSED","FAILED").contains(status);String next=resumable?"PAUSED":"OPEN";
  p.tx.execute(tx->{
   var current=p.one("SELECT * FROM harness_sessions WHERE id=? AND tenant_id=? FOR UPDATE",session,who.tenantId());
   if(!p.text(current,"active_run_id").equals(str(run,"id"))||!Set.of("BUSY","PAUSE_REQUESTED").contains(p.text(current,"status")))return null;
   p.db.update("UPDATE harness_turns SET status=?,updated_at=? WHERE id=? AND tenant_id=?",status,now,turn,who.tenantId());
   if(status.equals("COMPLETED")&&p.db.queryForObject("SELECT COUNT(*) FROM harness_messages WHERE tenant_id=? AND turn_id=? AND role_name='assistant'",Integer.class,who.tenantId(),turn)==0)p.db.update("INSERT INTO harness_messages VALUES (?,?,?,?,?,?,?,?)",PlatformService.uuid(),who.tenantId(),session,turn,"assistant",str(map(run.get("result")),"summary"),str(run,"id"),now);
   p.db.update("UPDATE harness_sessions SET status=?,revision=revision+1,updated_at=? WHERE id=? AND tenant_id=? AND status<>'CLOSED'",next,now,session,who.tenantId());
   p.audit(who,"HARNESS_TURN_"+status,session,Map.of("runId",str(run,"id"),"turnId",turn));return null;
  });
 }
 Map<String,Object> runtimeContext(Identity who,Map<String,Object> session,String operation){
  String run=p.text(session,"active_run_id");if(run.isBlank())throw ApiException.conflict("Session has no runtime yet");var row=runs.row(who,run);var req=p.runRequest(row);
  var context=runs.context(who,row,req,p.snapshot(who,p.text(row,"snapshot_id")),false);context.put("operation",operation);return context;
 }
 boolean awaitingRuntime(Identity who,Map<String,Object> session){String run=p.text(session,"active_run_id");if(run.isBlank())return true;if(p.text(runs.row(who,run),"status").equals("CREATED"))return true;var jobs=p.db.queryForList("SELECT state,attempts FROM execution_jobs WHERE tenant_id=? AND run_id=?",who.tenantId(),run);return !jobs.isEmpty()&&((Number)PlatformService.col(jobs.getFirst(),"attempts")).longValue()==0&&!p.text(jobs.getFirst(),"state").equals("ACTIVE");}
 public Map<String,Object> events(Identity who,String session,long after){var row=row(who,session);if(awaitingRuntime(who,row))return Map.of("events",List.of(),"nextCursor",after,"runtimeRegistered",false);return remote.worker("/harness/events",Map.of("context",runtimeContext(who,row,"inspect"),"after",after));}
 public Map<String,Object> inspect(Identity who,String session){var row=row(who,session);if(awaitingRuntime(who,row))return Map.of("runtimeRegistered",false,"status",p.text(row,"status"),"contextPacking",List.of(),"budget",Map.of(),"leaseActive",false);return remote.worker("/harness/inspect",Map.of("context",runtimeContext(who,row,"inspect")));}
 public Map<String,Object> control(Identity who,String session,String action,Map<String,Object> input){
  var observed=row(who,session);governance.effective(who).require("OPERATOR","BUILDER");governance.check(who,"harness.manage",p.text(observed,"package_id"),null);
  long expected=PlatformService.revision(input.get("expectedRevision"));String old=p.text(observed,"status");
  if(!Set.of("pause","resume","cancel","close").contains(action))throw ApiException.bad("Unknown session control");
  if(old.equals("CLOSED"))throw ApiException.conflict("Closed sessions cannot be reopened or controlled");
  if(Set.of("BUSY","PAUSE_REQUESTED").contains(old)&&p.text(observed,"active_run_id").isBlank())throw ApiException.conflict("Turn is being bound to its runtime; retry control after binding completes");
  if(action.equals("cancel")&&!Set.of("BUSY","PAUSED","PAUSE_REQUESTED").contains(old))throw ApiException.conflict("There is no active turn to cancel");
  if(action.equals("close")&&!Set.of("OPEN","PAUSED").contains(old))throw ApiException.conflict("Finish or pause this turn before closing the session");
  if(action.equals("pause")&&!old.equals("BUSY"))throw ApiException.conflict("Only a running turn may pause");
  if(action.equals("resume")&&!Set.of("PAUSED","BUSY","PAUSE_REQUESTED").contains(old))throw ApiException.conflict("No recoverable turn in this session");
  String next=action.equals("close")?"CLOSED":action.equals("pause")?"PAUSE_REQUESTED":action.equals("resume")?"BUSY":"OPEN";
  if(p.db.update("UPDATE harness_sessions SET status=?,revision=revision+1,updated_at=? WHERE id=? AND tenant_id=? AND revision=? AND status=?",next,PlatformService.now(),session,who.tenantId(),expected,old)!=1)throw ApiException.conflict("Session revision changed");
  try{
   if(!p.text(observed,"active_run_id").isBlank()){
    var queued=runs.controlHarnessQueued(who,p.text(observed,"active_run_id"),action.equals("close")?"cancel":action);
    if(!queued.isEmpty()){
     var saved=p.runRequest(runs.row(who,str(queued,"id")));
     if(action.equals("pause"))complete(who,session,str(map(saved.get("_harness")),"turnId"),queued);
     if(action.equals("cancel")||action.equals("close"))p.db.update("UPDATE harness_turns SET status='CANCELLED',updated_at=? WHERE tenant_id=? AND run_id=?",PlatformService.now(),who.tenantId(),str(queued,"id"));
     p.audit(who,"HARNESS_SESSION_"+action.toUpperCase(Locale.ROOT),session,Map.of("queuedBeforeDispatch",true,"externalEffectsReversed",false));
     return action.equals("resume")?Map.of("session",get(who,session),"run",queued):get(who,session);
    }
    if(p.text(runs.row(who,p.text(observed,"active_run_id")),"status").equals("CREATED"))throw new ApiException(409,"HARNESS_RUNTIME_REGISTERING","Runtime dispatch is in progress; retry control after registration");
    var request=Map.of("context",runtimeContext(who,observed,"harness.control"),"action",action.equals("close")?"cancel":action);
    if(!action.equals("close")||!old.equals("OPEN"))remote.worker("/harness/control",request);
    if(action.equals("cancel")||(action.equals("close")&&old.equals("PAUSED"))){var run=runs.get(who,p.text(observed,"active_run_id"));if(Set.of("RUNNING","PAUSED","FAILED").contains(str(run,"status")))runs.cancelHarness(who,str(run,"id"));p.db.update("UPDATE harness_turns SET status='CANCELLED',updated_at=? WHERE tenant_id=? AND run_id=?",PlatformService.now(),who.tenantId(),str(run,"id"));}
    if(action.equals("resume")){
     var run=runs.resumeHarness(who,p.text(observed,"active_run_id"));var saved=p.runRequest(runs.row(who,str(run,"id")));complete(who,session,str(map(saved.get("_harness")),"turnId"),run);return Map.of("session",get(who,session),"run",run);
    }
   }
  }catch(RuntimeException e){p.db.update("UPDATE harness_sessions SET status=?,revision=revision+1,updated_at=? WHERE id=? AND tenant_id=? AND status=? AND revision=?",old,PlatformService.now(),session,who.tenantId(),next,expected+1);throw e;}
  p.audit(who,"HARNESS_SESSION_"+action.toUpperCase(Locale.ROOT),session,Map.of("nextSafeBoundary",true,"externalEffectsReversed",false));return get(who,session);
 }
 public List<Map<String,Object>> memories(Identity who,String session){
  var row=row(who,session);var output=new ArrayList<Map<String,Object>>();
  for(var m:p.db.queryForList("SELECT * FROM harness_memories WHERE tenant_id=? AND subject_id=? AND package_id=? AND deleted=FALSE AND source_session_id IN (SELECT id FROM harness_sessions WHERE tenant_id=? AND environment_id=?) ORDER BY updated_at DESC LIMIT 100",who.tenantId(),who.subject(),p.text(row,"package_id"),who.tenantId(),environments.environmentId())){
   String expiry=p.text(m,"expires_at");if(!expiry.isBlank()&&Instant.parse(expiry).isBefore(Instant.now()))continue;
   output.add(Map.of("id",p.text(m,"id"),"content",p.text(m,"content"),"revision",PlatformService.col(m,"revision"),"kind","user_note_not_verified_fact","createdAt",p.text(m,"created_at"),"expiresAt",expiry));
  }return output;
 }
 public Map<String,Object> saveMemory(Identity who,String session,Map<String,Object> input){
  var row=row(who,session);governance.effective(who).require("OPERATOR","BUILDER");governance.check(who,"harness.manage",p.text(row,"package_id"),null);
  String content=required(input,"content");if(content.length()>4000)throw ApiException.bad("Memory note exceeds 4000 characters");String expiry=str(input,"expiresAt");if(!expiry.isBlank())try{if(!Instant.parse(expiry).isAfter(Instant.now()))throw ApiException.bad("Expiry must be in the future");}catch(java.time.format.DateTimeParseException e){throw ApiException.bad("Expiry must be an ISO instant");}
  String id=PlatformService.uuid(),now=PlatformService.now();p.db.update("INSERT INTO harness_memories VALUES (?,?,?,?,?,1,?,?,FALSE,?,?)",id,who.tenantId(),who.subject(),p.text(row,"package_id"),content,session,expiry,now,now);p.audit(who,"HARNESS_MEMORY_SAVED",id,Map.of("sessionId",session,"kind","user-note"));return Map.of("id",id,"revision",1,"kind","user_note_not_verified_fact");
 }
 public Map<String,Object> deleteMemory(Identity who,String session,String memory,long expected){var row=row(who,session);governance.check(who,"harness.manage",p.text(row,"package_id"),null);if(p.db.update("UPDATE harness_memories SET deleted=TRUE,revision=revision+1,updated_at=? WHERE id=? AND tenant_id=? AND subject_id=? AND package_id=? AND revision=? AND deleted=FALSE AND source_session_id IN (SELECT id FROM harness_sessions WHERE tenant_id=? AND environment_id=?)",PlatformService.now(),memory,who.tenantId(),who.subject(),p.text(row,"package_id"),expected,who.tenantId(),environments.environmentId())!=1)throw ApiException.conflict("Memory changed or is outside this scope");p.audit(who,"HARNESS_MEMORY_DELETED",memory,Map.of("futureContextUse",false));return Map.of("deleted",true,"historicalEvidenceRewritten",false);}
 public Map<String,Object> updateMemory(Identity who,String session,String memory,Map<String,Object> input){
  var row=row(who,session);governance.effective(who).require("OPERATOR","BUILDER");governance.check(who,"harness.manage",p.text(row,"package_id"),null);
  String content=required(input,"content"),expiry=str(input,"expiresAt");if(content.length()>4000)throw ApiException.bad("Memory note exceeds 4000 characters");
  if(!expiry.isBlank())try{if(!Instant.parse(expiry).isAfter(Instant.now()))throw ApiException.bad("Expiry must be in the future");}catch(java.time.format.DateTimeParseException e){throw ApiException.bad("Expiry must be an ISO instant");}
  long expected=PlatformService.revision(input.get("expectedRevision"));
  if(p.db.update("UPDATE harness_memories SET content=?,expires_at=?,revision=revision+1,updated_at=? WHERE id=? AND tenant_id=? AND subject_id=? AND package_id=? AND revision=? AND deleted=FALSE AND source_session_id IN (SELECT id FROM harness_sessions WHERE tenant_id=? AND environment_id=?)",content,expiry,PlatformService.now(),memory,who.tenantId(),who.subject(),p.text(row,"package_id"),expected,who.tenantId(),environments.environmentId())!=1)throw ApiException.conflict("Memory changed or is outside this scope");
  p.audit(who,"HARNESS_MEMORY_UPDATED",memory,Map.of("historicalEvidenceRewritten",false));return Map.of("id",memory,"revision",expected+1,"kind","user_note_not_verified_fact");
 }
}
