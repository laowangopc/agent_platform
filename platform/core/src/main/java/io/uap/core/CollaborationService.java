package io.uap.core;

import static io.uap.core.Json.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.springframework.stereotype.Service;

/** Project facts remain in Core; Super-agent owns assignment routing, DSH owns each Team. */
@Service
public class CollaborationService {
 final PlatformService p;final GovernanceService governance;final RegistryService registry;
 static final Set<String> TYPES=Set.of("requirements","design","web","mobile","pad","test");
 static final Set<String> TERMINAL=Set.of("SUCCEEDED","PARTIAL","FAILED","CANCELED");
 public CollaborationService(PlatformService p,GovernanceService g,RegistryService r){this.p=p;governance=g;registry=r;}
 Identity check(Identity identity,String project,boolean write){
  var who=governance.effective(identity);governance.check(who,write?"collaboration.manage":"collaboration.read",null,null);
  p.one("SELECT id FROM platform_assets WHERE tenant_id=? AND kind='project' AND id=?",who.tenantId(),id(project));
  if(!who.roles().contains("ADMIN")){
   var members=p.db.queryForList("SELECT role_name FROM collaboration_members WHERE tenant_id=? AND project_id=? AND subject_id=?",who.tenantId(),project,who.subject());
   if(members.isEmpty()||write&&!Set.of("OWNER","EDITOR").contains(p.text(members.getFirst(),"role_name")))throw ApiException.missing();
  }return who;
 }
 Map<String,Object> taskRow(String task){return p.one("SELECT * FROM collaboration_tasks WHERE id=?",task);}
 Map<String,Object> authorized(Identity who,String task,boolean write){var r=taskRow(task);if(!who.tenantId().equals(p.text(r,"tenant_id")))throw ApiException.missing();check(who,p.text(r,"project_id"),write);return r;}
 /** Business-only accounts hold no registry read; they list just the projects an ADMIN made them a member of. */
 List<Map<String,Object>> candidates(Identity who){
  if(!BusinessUserSurface.businessOnly(governance.effective(who).roles()))return registry.list(who,"project");
  governance.check(who,"collaboration.read",null,null);
  return p.db.queryForList("SELECT a.* FROM platform_assets a JOIN collaboration_members m ON m.tenant_id=a.tenant_id AND m.project_id=a.id WHERE a.tenant_id=? AND a.kind='project' AND m.subject_id=? ORDER BY a.updated_at DESC",who.tenantId(),who.subject()).stream().map(registry::view).toList();
 }
 public List<Map<String,Object>> projects(Identity who){return candidates(who).stream().filter(r->{try{check(who,str(r,"id"),false);return true;}catch(ApiException e){if(e.status==403||e.status==404)return false;throw e;}}).toList();}
 public Map<String,Object> project(Identity who,Map<String,Object> body){
  return p.tx.execute(tx->{var r=registry.save(who,"project",null,body);p.db.update("INSERT INTO collaboration_members VALUES (?,?,?,'OWNER')",who.tenantId(),str(r,"id"),who.subject());return r;});
 }
 public void member(Identity identity,String project,Map<String,Object> body){
  var who=check(identity,project,true);who.require("ADMIN");String subject=required(body,"subject"),role=required(body,"role");
  if(!Set.of("OWNER","EDITOR","VIEWER").contains(role))throw ApiException.bad("Invalid project role");
  p.one("SELECT subject_id FROM platform_users WHERE tenant_id=? AND subject_id=? AND enabled=true",who.tenantId(),subject);
  p.tx.execute(tx->{p.db.update("DELETE FROM collaboration_members WHERE tenant_id=? AND project_id=? AND subject_id=?",who.tenantId(),project,subject);p.db.update("INSERT INTO collaboration_members VALUES (?,?,?,?)",who.tenantId(),project,subject,role);p.audit(who,"PROJECT_MEMBER_UPDATED",project,Map.of("subject",subject,"role",role));return null;});
 }
 public List<Map<String,Object>> tasks(Identity who,String project){check(who,project,false);return p.db.queryForList("SELECT * FROM collaboration_tasks WHERE tenant_id=? AND project_id=? ORDER BY created_at,id",who.tenantId(),project).stream().map(this::view).toList();}
 public Map<String,Object> get(Identity who,String task){return view(authorized(who,task,false));}
 public List<Map<String,Object>> decisions(Identity who,String project){check(who,project,false);var output=new ArrayList<Map<String,Object>>();for(var task:tasks(who,project))if(str(task,"status").equals("PARTIAL")){var questions=PlatformService.array(map(task.get("result")).getOrDefault("questions",List.of()));for(int i=0;i<questions.size();i++)output.add(Map.of("id",p.json.hash(str(task,"runId")+":"+i),"taskId",task.get("id"),"taskTitle",task.get("title"),"runId",task.get("runId"),"expectedRevision",task.get("revision"),"question",questions.get(i).toString(),"index",i));}return output;}
 public List<Map<String,Object>> answer(Identity who,String project,Map<String,Object> body){
  check(who,project,true);var replies=list(body.get("answers"));if(replies.isEmpty()||replies.size()>40)throw ApiException.bad("Supply 1 to 40 project answers");
  return p.tx.execute(tx->{var grouped=new LinkedHashMap<String,List<Map<String,Object>>>();for(var reply:replies)grouped.computeIfAbsent(required(reply,"taskId"),x->new ArrayList<>()).add(reply);var output=new ArrayList<Map<String,Object>>();
   for(var entry:grouped.entrySet()){
    var r=authorized(who,entry.getKey(),true);if(!p.text(r,"project_id").equals(project)||!p.text(r,"status").equals("PARTIAL"))throw ApiException.conflict("Decision task is no longer waiting for answers");
    var questions=PlatformService.array(p.json.read(p.text(r,"result_payload")).getOrDefault("questions",List.of()));if(questions.isEmpty())throw ApiException.conflict("Task has no unanswered questions");
    var answers=new TreeMap<Integer,String>();long expected=PlatformService.revision(entry.getValue().getFirst().get("expectedRevision"));
    for(var reply:entry.getValue()){
     int index=((Number)reply.getOrDefault("index",-1)).intValue();String value=required(reply,"answer");if(index<0||index>=questions.size()||value.length()>4000||PlatformService.revision(reply.get("expectedRevision"))!=expected||answers.put(index,value)!=null)throw ApiException.bad("Invalid or duplicate project answer");
     if(!p.json.hash(p.text(r,"run_id")+":"+index).equals(required(reply,"id")))throw ApiException.conflict("Decision reference changed");
    }
    if(answers.size()!=questions.size())throw ApiException.bad("Answer all questions for each selected task in one batch");
    var input=p.json.read(p.text(r,"input_payload"));var notes=new ArrayList<Map<String,Object>>();answers.forEach((index,value)->notes.add(Map.of("question",questions.get(index),"answer",value,"answeredBy",who.subject(),"sourceRunId",p.text(r,"run_id"))));input.put("decisions",notes);
    input.put("previousAttempt",Map.of("runId",p.text(r,"run_id"),"summary",p.json.read(p.text(r,"result_payload")).getOrDefault("summary",""),"files",dependencyInput(entry.getKey()).get("files")));
    String digest=p.json.hash(p.json.write(Map.of("input",input,"dependencies",dependencies(r))));String now=PlatformService.now();
    if(p.db.update("UPDATE collaboration_tasks SET status='WAITING_DEPENDENCY',revision=revision+1,attempt_no=attempt_no+1,input_payload=?,input_digest=?,event_id=?,ticket_id=NULL,assignment_id=NULL,activation_id=NULL,run_id=NULL,session_id=NULL,result_payload='{}',updated_at=? WHERE id=? AND revision=? AND status='PARTIAL'",p.json.write(input),digest,PlatformService.uuid(),now,entry.getKey(),expected)!=1)throw ApiException.conflict("Project decision revision changed");
    refresh(entry.getKey());p.audit(who,"PROJECT_DECISIONS_ANSWERED",entry.getKey(),Map.of("answers",notes,"executionMode","new-attempt-with-explicit-answers"));output.add(view(taskRow(entry.getKey())));
   }return output;
  });
 }
 static final String TRACE_CONTEXT="_traceContext";
 public Map<String,Object> create(Identity who,String project,Map<String,Object> body){
  check(who,project,true);
  if(!Set.of("type","title","prompt","dependencies","clientTaskId").containsAll(body.keySet()))throw ApiException.bad("Task rejects authority, model and runtime overrides");
  String type=required(body,"type"),title=required(body,"title"),prompt=required(body,"prompt");
  if(!TYPES.contains(type)||title.length()>300||prompt.length()>24000)throw ApiException.bad("Invalid task type or input size");
  var dependencies=PlatformService.array(body.getOrDefault("dependencies",List.of()));
  if(dependencies.size()>20||new HashSet<>(dependencies).size()!=dependencies.size())throw ApiException.bad("Invalid dependencies");
  // New tasks reference only existing same-project tasks. There is no edge-update endpoint: cycles cannot be introduced.
  for(Object dependency:dependencies){var r=authorized(who,dependency.toString(),false);if(!p.text(r,"project_id").equals(project))throw ApiException.bad("Dependencies must belong to this project");}
  String client=id(required(body,"clientTaskId"));String key=p.json.hash(who.tenantId()+":"+project+":"+client).substring(0,40);
  var input=Map.<String,Object>of("prompt",prompt,"type",type,"title",title);String digest=p.json.hash(p.json.write(Map.of("input",input,"dependencies",dependencies)));
  return p.tx.execute(tx->{
   var existing=p.db.queryForList("SELECT * FROM collaboration_tasks WHERE id=?",key);
   if(!existing.isEmpty()){var r=existing.getFirst();if(!digest.equals(p.text(r,"input_digest")))throw ApiException.conflict("Task idempotency key has different inputs");return view(r);}
   // The creating request's trace context travels with the task, so the collaboration host's calls join that trace
   // (ADR 0007). It is not part of the input digest and is not shown with the task.
   var stored=new LinkedHashMap<String,Object>(input);String traceparent=OutboundTracing.currentTraceparent();if(!traceparent.isBlank())stored.put(TRACE_CONTEXT,traceparent);
   String now=PlatformService.now();p.db.update("INSERT INTO collaboration_tasks(id,tenant_id,project_id,owner_subject,task_type,title,status,revision,attempt_no,input_payload,input_digest,dependencies,event_id,result_payload,created_at,updated_at) VALUES (?,?,?,?,?,?,'WAITING_DEPENDENCY',1,1,?,?,?,?,'{}',?,?)",key,who.tenantId(),project,who.subject(),type,title,p.json.write(stored),digest,p.json.write(Map.of("ids",dependencies)),PlatformService.uuid(),now,now);
   refresh(key);p.audit(who,"PROJECT_TASK_CREATED",key,Map.of("projectId",project,"inputDigest",digest));return view(taskRow(key));
  });
 }
 List<String> dependencies(Map<String,Object> row){return PlatformService.array(p.json.read(p.text(row,"dependencies")).get("ids")).stream().map(Object::toString).toList();}
 void refresh(String task){var r=taskRow(task);if(!p.text(r,"status").equals("WAITING_DEPENDENCY"))return;
  if(dependencies(r).stream().allMatch(d->Set.of("SUCCEEDED","ACCEPTED").contains(p.text(taskRow(d),"status"))))p.db.update("UPDATE collaboration_tasks SET status='READY',revision=revision+1,updated_at=? WHERE id=? AND status='WAITING_DEPENDENCY'",PlatformService.now(),task);
 }
 Map<String,Object> view(Map<String,Object> r){
  var result=new LinkedHashMap<String,Object>();
  for(String[] f:new String[][]{{"id","id"},{"projectId","project_id"},{"type","task_type"},{"title","title"},{"status","status"},{"inputDigest","input_digest"},{"eventId","event_id"},{"ticketId","ticket_id"},{"assignmentId","assignment_id"},{"activationId","activation_id"},{"runId","run_id"},{"rootSessionId","session_id"},{"createdAt","created_at"},{"updatedAt","updated_at"}})result.put(f[0],p.text(r,f[1]));
  result.put("revision",PlatformService.col(r,"revision"));result.put("attempt",PlatformService.col(r,"attempt_no"));var input=new LinkedHashMap<>(p.json.read(p.text(r,"input_payload")));input.remove(TRACE_CONTEXT);result.put("input",input);result.put("dependencies",dependencies(r));result.put("result",p.json.read(p.text(r,"result_payload")));
  result.put("reportFiles",files(p.text(r,"id"),p.text(r,"run_id")));
  result.put("runHistory",p.db.queryForList("SELECT id,status,created_at FROM agent_runs WHERE tenant_id=? AND package_id='_platform' AND request_payload LIKE ? ORDER BY created_at DESC",p.text(r,"tenant_id"),"%\"taskId\":\""+p.text(r,"id")+"\"%").stream().map(h->Map.of("runId",p.text(h,"id"),"status",p.text(h,"status"),"createdAt",p.text(h,"created_at"))).toList());return result;
 }
 List<Map<String,Object>> files(String task,String run){return p.db.queryForList("SELECT id,name,run_id,digest,byte_count FROM collaboration_files WHERE task_id=? AND run_id=? ORDER BY created_at,id",task,run).stream().map(f->Map.<String,Object>of("artifactId",p.text(f,"id"),"name",p.text(f,"name"),"runId",p.text(f,"run_id"),"sha256",p.text(f,"digest"),"bytes",PlatformService.col(f,"byte_count"),"downloadPath","/api/collaboration/tasks/"+task+"/files/"+p.text(f,"id"))).toList();}
 public Map<String,Object> historicalRun(Identity who,String task,String run){authorized(who,task,false);var r=p.one("SELECT * FROM agent_runs WHERE id=? AND tenant_id=? AND package_id='_platform'",run,who.tenantId());if(!task.equals(str(p.runRequest(r),"taskId")))throw ApiException.missing();return Map.of("runId",run,"status",p.text(r,"status"),"result",p.json.read(p.text(r,"result_payload")),"reportFiles",files(task,run),"events",p.db.queryForList("SELECT payload FROM collaboration_events WHERE task_id=? AND run_id=? ORDER BY created_at,id",task,run).stream().map(e->p.json.read(p.text(e,"payload"))).toList());}
 public Map<String,Object> action(Identity who,String task,Map<String,Object> body){
  var r=authorized(who,task,true);String action=required(body,"action");long expected=PlatformService.revision(body.get("expectedRevision"));String old=p.text(r,"status");String next;
  if(action.equals("accept")){governance.effective(who).require("REVIEWER");if(!old.equals("SUCCEEDED"))throw ApiException.conflict("Only a complete execution may be accepted");next="ACCEPTED";}
  else if(action.equals("cancel")){if(TERMINAL.contains(old)||old.equals("ACCEPTED"))throw ApiException.conflict("Terminal execution cannot be canceled");next="CANCELED";}
  else if(action.equals("retry")){if(!TERMINAL.contains(old))throw ApiException.conflict("Retry requires a terminal attempt");next="WAITING_DEPENDENCY";}
  else throw ApiException.bad("Unsupported task action");
  return p.tx.execute(tx->{
   if(action.equals("retry")){
    var input=p.json.read(p.text(r,"input_payload"));input.put("previousAttempt",Map.of("runId",p.text(r,"run_id"),"summary",p.json.read(p.text(r,"result_payload")).getOrDefault("summary",""),"files",dependencyInput(task).get("files")));input.put("continuationReason",p.json.read(p.text(r,"result_payload")).getOrDefault("summary",""));
    String digest=p.json.hash(p.json.write(Map.of("input",input,"dependencies",dependencies(r))));
    if(p.db.update("UPDATE collaboration_tasks SET status=?,revision=revision+1,attempt_no=attempt_no+1,input_payload=?,input_digest=?,event_id=?,ticket_id=NULL,assignment_id=NULL,activation_id=NULL,run_id=NULL,session_id=NULL,result_payload='{}',updated_at=? WHERE id=? AND revision=?",next,p.json.write(input),digest,PlatformService.uuid(),PlatformService.now(),task,expected)!=1)throw ApiException.conflict("Task revision changed");refresh(task);
   }else{
    if(p.db.update("UPDATE collaboration_tasks SET status=?,revision=revision+1,updated_at=? WHERE id=? AND revision=?",next,PlatformService.now(),task,expected)!=1)throw ApiException.conflict("Task revision changed");
    if(action.equals("cancel")&&!p.text(r,"run_id").isBlank())p.db.update("UPDATE agent_runs SET status='CANCELED',revision=revision+1,updated_at=? WHERE id=? AND status='RUNNING'",PlatformService.now(),p.text(r,"run_id"));
    if(action.equals("accept"))for(var child:p.db.queryForList("SELECT id FROM collaboration_tasks WHERE tenant_id=? AND project_id=? AND status='WAITING_DEPENDENCY'",who.tenantId(),p.text(r,"project_id")))refresh(p.text(child,"id"));
   }
   p.audit(who,"PROJECT_TASK_"+action.toUpperCase(),task,Map.of("previousStatus",old));return view(taskRow(task));
  });
 }
 // Internal calls have service authentication and always recheck the originating user's current grants.
 Identity owner(Map<String,Object> r){var user=p.one("SELECT roles FROM platform_users WHERE tenant_id=? AND subject_id=? AND enabled=true",p.text(r,"tenant_id"),p.text(r,"owner_subject"));var roles=new HashSet<String>();PlatformService.array(p.json.read("{\"roles\":"+p.text(user,"roles")+"}").get("roles")).forEach(v->roles.add(v.toString()));var who=new Identity(p.text(r,"tenant_id"),p.text(r,"owner_subject"),roles);check(who,p.text(r,"project_id"),true);return who;}
 Map<String,Object> dependencyInput(String task){var r=taskRow(task);var result=view(r);result.put("files",p.db.queryForList("SELECT name,content,digest,byte_count FROM collaboration_files WHERE task_id=? AND run_id=? ORDER BY created_at,id",task,p.text(r,"run_id")).stream().map(f->Map.of("name",p.text(f,"name"),"content",p.text(f,"content"),"sha256",p.text(f,"digest"),"bytes",PlatformService.col(f,"byte_count"))).toList());return result;}
 public List<Map<String,Object>> ready(){var out=new ArrayList<Map<String,Object>>();for(var r:p.db.queryForList("SELECT * FROM collaboration_tasks WHERE status IN ('READY','RUNNING') ORDER BY created_at LIMIT 20")){try{owner(r);var v=view(r);v.put("tenantId",p.text(r,"tenant_id"));Object trace=p.json.read(p.text(r,"input_payload")).get(TRACE_CONTEXT);if(trace instanceof String t&&t.matches("00-[0-9a-f]{32}-[0-9a-f]{16}-0[01]"))v.put("traceContext",t);v.put("ownerSubject",p.text(r,"owner_subject"));v.put("dependencyResults",dependencies(r).stream().map(this::dependencyInput).toList());out.add(v);}catch(ApiException e){if(e.status!=403&&e.status!=404)throw e;}}return out;}
 public Map<String,Object> activate(String task,Map<String,Object> body){return p.tx.execute(tx->{var r=taskRow(task);var who=owner(r);
  String activation=required(body,"activationId"),assignment=required(body,"assignmentId"),ticket=required(body,"ticketId"),session=required(body,"rootSessionId");
  if(p.text(r,"activation_id").equals(activation))return view(r);
  if(!p.text(r,"status").equals("READY")||!p.text(r,"event_id").equals(required(body,"eventId")))throw ApiException.conflict("Task is not ready for this event");
  for(String value:List.of(activation,assignment,ticket,session))if(!value.matches("[A-Za-z0-9_.:-]{1,100}"))throw ApiException.bad("Invalid runtime identifier");
  String run=PlatformService.uuid(),now=PlatformService.now();long revision=((Number)PlatformService.col(r,"revision")).longValue();
  if(p.db.update("UPDATE collaboration_tasks SET status='RUNNING',revision=revision+1,ticket_id=?,assignment_id=?,activation_id=?,run_id=?,session_id=?,updated_at=? WHERE id=? AND revision=? AND status='READY'",ticket,assignment,activation,run,session,now,task,revision)!=1)throw ApiException.conflict("Task claimed concurrently");
  var request=Map.<String,Object>of("kind","collaboration","projectId",p.text(r,"project_id"),"taskId",task,"inputDigest",p.text(r,"input_digest"),"activationId",activation,"rootSessionId",session,"runtime","DeepSeek Harness + Super-agent");
  p.db.update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,'_platform','1.0.0','','RUNNING',1,?,'{}',?,?)",run,who.tenantId(),who.subject(),p.json.write(request),now,now);return view(taskRow(task));
 });}
 Map<String,Object> active(String task,Map<String,Object> body){var r=taskRow(task);owner(r);if(!p.text(r,"run_id").equals(required(body,"runId"))||!p.text(r,"activation_id").equals(required(body,"activationId"))||!p.text(r,"status").equals("RUNNING"))throw ApiException.conflict("Activation is no longer running");return r;}
 public Map<String,Object> inspect(String task,Map<String,Object> body){return view(active(task,body));}
 public void event(String task,Map<String,Object> body){var r=active(task,body);String event=required(body,"eventId");if(event.length()>120||p.json.write(body).length()>200000)throw ApiException.bad("Event exceeds bounds");var old=p.db.queryForList("SELECT payload FROM collaboration_events WHERE id=?",event);if(!old.isEmpty()){if(!p.text(old.getFirst(),"payload").equals(p.json.write(body)))throw ApiException.conflict("Event id reused");return;}p.db.update("INSERT INTO collaboration_events VALUES (?,?,?,?,?)",event,task,p.text(r,"run_id"),p.json.write(body),PlatformService.now());}
 public List<Map<String,Object>> events(Identity who,String task){authorized(who,task,false);return p.db.queryForList("SELECT payload FROM collaboration_events WHERE task_id=? ORDER BY created_at,id",task).stream().map(r->p.json.read(p.text(r,"payload"))).toList();}
 public Map<String,Object> finish(String task,Map<String,Object> body){return p.tx.execute(tx->{var r=taskRow(task);String status=required(body,"status");
  if(TERMINAL.contains(p.text(r,"status"))&&p.text(r,"run_id").equals(str(body,"runId"))&&p.text(r,"activation_id").equals(str(body,"activationId"))){owner(r);return view(r);}
  active(task,body);if(!TERMINAL.contains(status))throw ApiException.bad("Invalid execution result");var result=map(body.get("result"));if(p.json.write(result).length()>2000000)throw ApiException.bad("Result too large");
  var files=list(body.get("files"));if(files.size()>40)throw ApiException.bad("Too many artifacts");long total=0;
  for(var f:files){String name=required(f,"name"),content=required(f,"content");if(name.length()>300||!name.matches("[A-Za-z0-9_./-]+")||name.startsWith("/")||Arrays.asList(name.split("/")).contains(".."))throw ApiException.bad("Unsafe artifact name");byte[] bytes=content.getBytes(StandardCharsets.UTF_8);total+=bytes.length;if(total>4000000)throw ApiException.bad("Artifact budget exceeded");p.db.update("INSERT INTO collaboration_files VALUES (?,?,?,?,?,?,?,?,?)",PlatformService.uuid(),p.text(r,"tenant_id"),task,p.text(r,"run_id"),name,content,p.json.hash(content),bytes.length,PlatformService.now());}
  p.db.update("UPDATE collaboration_tasks SET status=?,revision=revision+1,result_payload=?,updated_at=? WHERE id=? AND status='RUNNING'",status,p.json.write(result),PlatformService.now(),task);
  p.db.update("UPDATE agent_runs SET status=?,revision=revision+1,result_payload=?,updated_at=? WHERE id=? AND status='RUNNING'",status,p.json.write(Map.of("result",result,"runtime","dsh-superagent","taskId",task)),PlatformService.now(),p.text(r,"run_id"));
  if(status.equals("SUCCEEDED"))for(var child:p.db.queryForList("SELECT id FROM collaboration_tasks WHERE tenant_id=? AND project_id=? AND status='WAITING_DEPENDENCY'",p.text(r,"tenant_id"),p.text(r,"project_id")))refresh(p.text(child,"id"));return view(taskRow(task));
 });}
 public Map<String,Object> file(Identity who,String task,String file){authorized(who,task,false);return p.one("SELECT * FROM collaboration_files WHERE id=? AND task_id=? AND tenant_id=?",file,task,who.tenantId());}
}
