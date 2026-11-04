package io.uap.core;

import static io.uap.core.Json.*;
import java.time.ZoneId;
import java.util.*;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

/** Core owns identities and admissions; real Temporal Schedules own timing and durable dispatch. */
@Service
public class ScheduleService {
 static final Set<String> TERMINAL=Set.of("COMPLETED","FAILED","CANCELLED","DENIED","SKIPPED","REJECTED","APPROVAL_EXPIRED","UNKNOWN_EFFECT");
 final PlatformService p;final RunService runs;final GovernanceService governance;final Json json;final RemoteServices remote;
 public ScheduleService(PlatformService p,RunService runs,GovernanceService governance,Json json,RemoteServices remote){this.p=p;this.runs=runs;this.governance=governance;this.json=json;this.remote=remote;}
 Map<String,Object> row(String tenant,String id){return p.one("SELECT * FROM business_schedules WHERE tenant_id=? AND id=?",tenant,id);}
 Map<String,Object> checked(Identity supplied,String id,boolean manage){
  var who=governance.effective(supplied);var row=row(who.tenantId(),id);var config=json.read(p.text(row,"payload"));
  governance.check(who,manage?"schedule.manage":"schedule.read",str(config,"packageId"),null);
  if(!p.text(row,"owner_subject").equals(who.subject())&&!who.roles().contains("ADMIN")&&!(who.roles().contains("REVIEWER")&&!manage))throw ApiException.missing();
  if(manage)who.require("OPERATOR","BUILDER");return row;
 }
 Identity owner(Map<String,Object> row){
  String tenant=p.text(row,"tenant_id"),subject=p.text(row,"owner_subject");
  var directory=p.db.queryForList("SELECT enabled FROM platform_users WHERE tenant_id=? AND subject_id=?",tenant,subject);
  if(directory.isEmpty()||!Boolean.TRUE.equals(PlatformService.col(directory.getFirst(),"enabled")))throw new ApiException(403,"SCHEDULE_OWNER_DISABLED","Schedule owner must be an enabled platform user");
  var current=governance.effective(new Identity(tenant,subject,Set.of()));current.require("OPERATOR","BUILDER");return current;
 }
 static void keys(Map<String,Object> body,Set<String> allowed){if(!allowed.containsAll(body.keySet()))throw ApiException.bad("Unsupported schedule field");}
 static int integer(Map<String,Object> body,String key,int minimum,int maximum){try{var number=new java.math.BigDecimal(Objects.toString(body.get(key),""));int value=number.intValueExact();if(value<minimum||value>maximum)throw new IllegalArgumentException();return value;}catch(Exception invalid){throw ApiException.bad(key+" is outside the allowed integer range");}}
 static long revision(Map<String,Object> row){return ((Number)PlatformService.col(row,"revision")).longValue();}
 static void expected(Map<String,Object> row,Map<String,Object> body){if(PlatformService.revision(body.get("expectedRevision"))!=revision(row))throw ApiException.conflict("Schedule changed; refresh before saving");}
 Map<String,Object> definition(Identity who,Map<String,Object> body){
  keys(body,Set.of("name","description","packageId","version","snapshotId","agentId","inputs","prompt","timing","expectedRevision"));
  String name=required(body,"name").trim();if(name.isBlank()||name.length()>160||str(body,"description").length()>2000||str(body,"prompt").length()>16000)throw ApiException.bad("Schedule text exceeds the allowed length");
  var timing=new LinkedHashMap<>(map(body.get("timing")));keys(timing,Set.of("kind","timeZone","hour","minute","intervalMinutes"));
  String kind=required(timing,"kind"),zone=required(timing,"timeZone");if(!ZoneId.getAvailableZoneIds().contains(zone))throw ApiException.bad("An IANA time zone is required");
  var schedule=new LinkedHashMap<String,Object>();schedule.put("kind",kind);schedule.put("timeZone",zone);
  if(kind.equals("DAILY")){schedule.put("hour",integer(timing,"hour",0,23));schedule.put("minute",integer(timing,"minute",0,59));}
  else if(kind.equals("INTERVAL"))schedule.put("intervalMinutes",integer(timing,"intervalMinutes",1,10080));
  else throw ApiException.bad("Schedule timing must be DAILY or INTERVAL");
  var config=new LinkedHashMap<String,Object>();config.put("name",name);config.put("description",str(body,"description"));
  for(String key:List.of("packageId","version","snapshotId","agentId"))config.put(key,required(body,key));
  if(body.containsKey("inputs")&&!(body.get("inputs") instanceof Map<?,?>))throw ApiException.bad("Schedule inputs must be an object");
  config.put("mode","deterministic");config.put("overlapPolicy","SKIP");config.put("timing",schedule);config.put("prompt",str(body,"prompt"));config.put("inputs",new LinkedHashMap<>(map(body.get("inputs"))));
  if(json.write(config.get("inputs")).length()>100_000)throw ApiException.bad("Schedule inputs exceed the size limit");
  validateTask(who,config);var snapshot=p.snapshot(who,str(config,"snapshotId"));config.put("packageDigest",snapshot.get("packageDigest"));config.put("snapshotDigest",snapshot.get("digest"));return config;
 }
 void validateTask(Identity who,Map<String,Object> config){
  who=governance.effective(who);who.require("OPERATOR","BUILDER");governance.check(who,"schedule.manage",required(config,"packageId"),null);governance.check(who,"run.manage",str(config,"packageId"),null);
  if(!runs.jobs.getObject().enabled())throw new ApiException(503,"SCHEDULE_QUEUE_REQUIRED","Enable the durable execution queue before scheduling tasks");
  String packageId=required(config,"packageId"),version=required(config,"version");p.requirePublished(who,packageId,version);var snapshot=p.snapshot(who,required(config,"snapshotId"));
  if(!str(snapshot,"status").equals("READY")||!str(snapshot,"packageId").equals(packageId)||!str(snapshot,"version").equals(version)||str(snapshot,"purpose").equals("CANDIDATE_EVALUATION"))throw ApiException.conflict("Schedule requires an exact READY business snapshot");
  if(config.containsKey("packageDigest")&&!str(snapshot,"packageDigest").equals(str(config,"packageDigest")))throw ApiException.conflict("Scheduled package content changed");
  if(config.containsKey("snapshotDigest")&&!str(snapshot,"digest").equals(str(config,"snapshotDigest")))throw ApiException.conflict("Scheduled snapshot content changed");
  var pkg=p.rawPackage(who,packageId,version);var request=new LinkedHashMap<>(config);request.put("kind","agent");
  if(!runs.readOnly(request,pkg,who))throw new ApiException(403,"SCHEDULE_READ_ONLY_REQUIRED","Scheduled Agents must use only published read-only capabilities");
  var agent=Json.list(pkg.get("agents")).stream().filter(a->str(a,"id").equals(str(config,"agentId"))).findFirst().orElseThrow(ApiException::missing);
  if(runs.requiresApproval(pkg,agent))throw new ApiException(403,"SCHEDULE_APPROVAL_UNSUPPORTED","Scheduled reads cannot bypass human approval");
  runs.agentAssets.getObject().validateReferences(who,pkg,false);runs.ontologies.getObject().assertExecutable(who,pkg);
 }
 public Map<String,Object> create(Identity supplied,Map<String,Object> body){
  var who=governance.effective(supplied);who.require("OPERATOR","BUILDER");var config=definition(who,body);String id=PlatformService.uuid(),now=PlatformService.now();
  // Persist the stable platform directory subject, never an upstream bearer token.
  if(p.db.queryForList("SELECT subject_id FROM platform_users WHERE tenant_id=? AND subject_id=? AND enabled=TRUE",who.tenantId(),who.subject()).isEmpty())throw new ApiException(403,"SCHEDULE_DIRECTORY_REQUIRED","Register an enabled platform account before scheduling");
  p.tx.execute(tx->{p.db.update("INSERT INTO business_schedules(id,tenant_id,owner_subject,revision,payload,enabled,sync_state,sync_payload,created_at,updated_at) VALUES (?,?,?,1,?,FALSE,'PENDING','{}',?,?)",id,who.tenantId(),who.subject(),json.write(config),now,now);history(who,id,1,config,false);p.audit(who,"SCHEDULE_CREATED",id,Map.of("enabled",false,"packageId",config.get("packageId"),"snapshotId",config.get("snapshotId")));return null;});
  synchronize(row(who.tenantId(),id));return get(who,id);
 }
 public Map<String,Object> update(Identity supplied,String id,Map<String,Object> body){
  var observed=checked(supplied,id,true);expected(observed,body);var who=owner(observed);var config=definition(who,body);
  p.tx.execute(tx->{var current=lock(who.tenantId(),id);expected(current,body);boolean enabled=Boolean.TRUE.equals(PlatformService.col(current,"enabled"));p.db.update("UPDATE business_schedules SET payload=?,revision=revision+1,sync_state='PENDING',updated_at=? WHERE tenant_id=? AND id=?",json.write(config),PlatformService.now(),who.tenantId(),id);history(governance.effective(supplied),id,revision(current)+1,config,enabled);p.audit(supplied,"SCHEDULE_UPDATED",id,Map.of("revision",revision(current)+1));return null;});
  synchronize(row(who.tenantId(),id));return get(supplied,id);
 }
 public Map<String,Object> state(Identity supplied,String id,Map<String,Object> body,boolean enabled){
  keys(body,Set.of("expectedRevision"));var observed=checked(supplied,id,true);expected(observed,body);
  if(enabled)validateTask(owner(observed),json.read(p.text(observed,"payload")));
  p.tx.execute(tx->{var current=lock(supplied.tenantId(),id);expected(current,body);var config=json.read(p.text(current,"payload"));p.db.update("UPDATE business_schedules SET enabled=?,revision=revision+1,sync_state='PENDING',updated_at=? WHERE tenant_id=? AND id=?",enabled,PlatformService.now(),supplied.tenantId(),id);history(governance.effective(supplied),id,revision(current)+1,config,enabled);p.audit(supplied,enabled?"SCHEDULE_RESUMED":"SCHEDULE_PAUSED",id,Map.of("revision",revision(current)+1));return null;});
  synchronize(row(supplied.tenantId(),id));return get(supplied,id);
 }
 void history(Identity who,String id,long revision,Map<String,Object> config,boolean enabled){var saved=new LinkedHashMap<>(config);saved.put("enabled",enabled);String payload=json.write(saved);p.db.update("INSERT INTO business_schedule_versions(tenant_id,schedule_id,revision,payload,digest,changed_by,created_at) VALUES (?,?,?,?,?,?,?)",who.tenantId(),id,revision,payload,json.hash(payload),who.subject(),PlatformService.now());}
 Map<String,Object> lock(String tenant,String id){return p.one("SELECT * FROM business_schedules WHERE tenant_id=? AND id=? FOR UPDATE",tenant,id);}
 public List<Map<String,Object>> list(Identity supplied){var who=governance.effective(supplied);governance.check(who,"schedule.read",null,null);var output=new ArrayList<Map<String,Object>>();for(var row:p.db.queryForList("SELECT * FROM business_schedules WHERE tenant_id=? ORDER BY updated_at DESC LIMIT 500",who.tenantId()))try{checked(who,p.text(row,"id"),false);output.add(view(row));}catch(ApiException denied){if(denied.status!=403&&denied.status!=404)throw denied;}return output;}
 public Map<String,Object> get(Identity who,String id){return view(checked(who,id,false));}
 Map<String,Object> view(Map<String,Object> row){var out=new LinkedHashMap<>(json.read(p.text(row,"payload")));out.put("id",p.text(row,"id"));out.put("ownerSubject",p.text(row,"owner_subject"));out.put("revision",revision(row));out.put("enabled",Boolean.TRUE.equals(PlatformService.col(row,"enabled")));out.put("syncState",p.text(row,"sync_state"));out.put("scheduler",json.read(p.text(row,"sync_payload")));out.put("createdAt",p.text(row,"created_at"));out.put("updatedAt",p.text(row,"updated_at"));return out;}
 public List<Map<String,Object>> versions(Identity who,String id){checked(who,id,false);var result=new ArrayList<Map<String,Object>>();for(var row:p.db.queryForList("SELECT * FROM business_schedule_versions WHERE tenant_id=? AND schedule_id=? ORDER BY revision DESC LIMIT 100",who.tenantId(),id))result.add(Map.of("revision",PlatformService.col(row,"revision"),"definition",json.read(p.text(row,"payload")),"digest",p.text(row,"digest"),"changedBy",p.text(row,"changed_by"),"createdAt",p.text(row,"created_at")));return result;}
 public Map<String,Object> sync(Identity who,String id,Map<String,Object> body){keys(body,Set.of("expectedRevision"));var current=checked(who,id,true);expected(current,body);synchronize(current);return get(who,id);}
 void synchronize(Map<String,Object> row){String tenant=p.text(row,"tenant_id"),id=p.text(row,"id");long revision=revision(row);try{var response=remote.worker("/schedules/sync",Map.of("tenantId",tenant,"scheduleId",id,"revision",revision));p.db.update("UPDATE business_schedules SET sync_state='SYNCED',sync_payload=? WHERE tenant_id=? AND id=? AND revision=?",json.write(response),tenant,id,revision);}catch(Exception failure){String code=failure instanceof ApiException api?api.code:"SCHEDULE_SYNC_FAILED";p.db.update("UPDATE business_schedules SET sync_state='ERROR',sync_payload=? WHERE tenant_id=? AND id=? AND revision=?",json.write(Map.of("code",code)),tenant,id,revision);}}
 @Scheduled(fixedDelayString="${uap.schedule-reconcile-ms:30000}") public void reconcile(){for(var row:p.db.queryForList("SELECT * FROM business_schedules WHERE sync_state IN ('PENDING','ERROR') ORDER BY updated_at LIMIT 10"))synchronize(row);}
 public Map<String,Object> configuration(String id,Map<String,Object> body){var current=row(required(body,"tenantId"),id);if(PlatformService.revision(body.get("revision"))!=revision(current))throw ApiException.conflict("Schedule revision changed");return view(current);}
 public Map<String,Object> trigger(Identity who,String id,Map<String,Object> body){
  keys(body,Set.of("expectedRevision","requestId"));var current=checked(who,id,true);expected(current,body);if(!Boolean.TRUE.equals(PlatformService.col(current,"enabled")))throw ApiException.conflict("Resume the schedule before running it");validateTask(owner(current),json.read(p.text(current,"payload")));
  String key=required(body,"requestId");if(!key.matches("[A-Za-z0-9_-]{16,160}"))throw ApiException.bad("A stable request identifier is required");
  var result=remote.worker("/schedules/trigger",Map.of("tenantId",who.tenantId(),"scheduleId",id,"revision",revision(current),"requestId",key));p.audit(who,"SCHEDULE_TRIGGER_REQUESTED",id,Map.of("revision",revision(current),"requestDigest",json.hash(key)));return result;
 }
 Map<String,Object> task(Map<String,Object> config){var request=new LinkedHashMap<String,Object>();for(String key:List.of("packageId","version","snapshotId","agentId","inputs","prompt"))request.put(key,config.get(key));request.put("mode","deterministic");return request;}
 public Map<String,Object> dispatch(String id,Map<String,Object> body){
  String tenant=required(body,"tenantId"),fire=required(body,"fireKey");if(fire.length()>500)throw ApiException.bad("Dispatch identifier is too long");String digest=json.hash(fire);long expected=PlatformService.revision(body.get("revision"));
  return p.tx.execute(tx->{var current=lock(tenant,id);var existing=p.db.queryForList("SELECT * FROM business_schedule_batches WHERE tenant_id=? AND schedule_id=? AND fire_digest=?",tenant,id,digest);if(!existing.isEmpty())return batchView(refreshBatch(existing.getFirst()));
   String batch=PlatformService.uuid(),now=PlatformService.now(),run="",status="DENIED",code="";var config=json.read(p.text(current,"payload"));
   try{if(expected!=revision(current))throw new ApiException(409,"SCHEDULE_REVISION_CHANGED","Dispatch uses an old schedule revision");if(!Boolean.TRUE.equals(PlatformService.col(current,"enabled")))throw new ApiException(403,"SCHEDULE_PAUSED","Schedule is paused");var who=owner(current);validateTask(who,config);
    boolean active=false;for(var prior:p.db.queryForList("SELECT * FROM business_schedule_batches WHERE tenant_id=? AND schedule_id=? AND status IN ('CREATED','RUNNING','WAITING_APPROVAL','APPROVED','PAUSED','RECOVERING','CANCEL_REQUESTED')",tenant,id))if(!TERMINAL.contains(p.text(refreshBatch(prior),"status")))active=true;
    if(active){status="SKIPPED";code="SCHEDULE_OVERLAP_SKIPPED";}
    else{var created=runs.create(who,task(config));run=str(created,"id");status=str(created,"status");p.audit(who,"SCHEDULE_DISPATCHED",id,Map.of("batchId",batch,"runId",run,"revision",expected,"fireDigest",digest));}
   }catch(ApiException denied){code=denied.code;}
   p.db.update("INSERT INTO business_schedule_batches(id,tenant_id,schedule_id,schedule_revision,fire_digest,run_id,status,error_code,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?)",batch,tenant,id,expected,digest,run,status,code,now,now);
   if(!code.isBlank())p.audit(new Identity(tenant,p.text(current,"owner_subject"),Set.of()),"SCHEDULE_DISPATCH_"+status,id,Map.of("batchId",batch,"code",code,"revision",expected));
   return batchView(p.one("SELECT * FROM business_schedule_batches WHERE tenant_id=? AND id=?",tenant,batch));
  });
 }
 Map<String,Object> refreshBatch(Map<String,Object> batch){String run=p.text(batch,"run_id");if(!run.isBlank()&&!TERMINAL.contains(p.text(batch,"status"))){var states=p.db.queryForList("SELECT status,result_payload FROM agent_runs WHERE tenant_id=? AND id=?",p.text(batch,"tenant_id"),run);if(!states.isEmpty()){var current=states.getFirst();String state=p.text(current,"status"),code=str(map(json.read(p.text(current,"result_payload")).get("error")),"code");p.db.update("UPDATE business_schedule_batches SET status=?,error_code=?,updated_at=? WHERE tenant_id=? AND id=?",state,code,PlatformService.now(),p.text(batch,"tenant_id"),p.text(batch,"id"));return p.one("SELECT * FROM business_schedule_batches WHERE tenant_id=? AND id=?",p.text(batch,"tenant_id"),p.text(batch,"id"));}}return batch;}
 Map<String,Object> batchView(Map<String,Object> batch){return Map.of("id",p.text(batch,"id"),"scheduleId",p.text(batch,"schedule_id"),"scheduleRevision",PlatformService.col(batch,"schedule_revision"),"runId",p.text(batch,"run_id"),"status",p.text(batch,"status"),"errorCode",p.text(batch,"error_code"),"createdAt",p.text(batch,"created_at"),"updatedAt",p.text(batch,"updated_at"));}
 public List<Map<String,Object>> batches(Identity who,String id){checked(who,id,false);return p.db.queryForList("SELECT * FROM business_schedule_batches WHERE tenant_id=? AND schedule_id=? ORDER BY created_at DESC LIMIT 200",who.tenantId(),id).stream().map(this::refreshBatch).map(this::batchView).toList();}
 public Map<String,Object> batchStatus(String id,String batch,Map<String,Object> body){String tenant=required(body,"tenantId");row(tenant,id);return batchView(refreshBatch(p.one("SELECT * FROM business_schedule_batches WHERE tenant_id=? AND schedule_id=? AND id=?",tenant,id,batch)));}
}
