package io.uap.core;

import static io.uap.core.Json.*;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.*;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.scheduling.annotation.Scheduled;
import org.springframework.stereotype.Service;

/** Durable admission and leases. An uncertain business write is never automatically replayed. */
@Service
public class ExecutionJobService {
 final PlatformService p; final ObjectProvider<RunService> runs;
 final boolean enabled; final String owner=UUID.randomUUID().toString();
 final Semaphore slots; final ExecutorService executor=Executors.newVirtualThreadPerTaskExecutor();
 public ExecutionJobService(PlatformService p,ObjectProvider<RunService> runs,
   @Value("${uap.async-enabled:false}") boolean enabled,@Value("${uap.max-active-tasks:5}") int concurrency){
  this.p=p;this.runs=runs;this.enabled=enabled;slots=new Semaphore(Math.max(1,Math.min(concurrency,20)));
 }
 public boolean enabled(){return enabled;}
 public void defer(String run){p.db.update("UPDATE execution_jobs SET state='QUEUED',lease_owner=NULL,lease_until=NULL,updated_at=? WHERE run_id=? AND lease_owner=?",Instant.now().plusSeconds(5).toString(),run,owner);}
 public void submit(Identity who,String run){p.tx.execute(tx->{
  var row=p.one("SELECT status FROM agent_runs WHERE tenant_id=? AND id=? FOR UPDATE",who.tenantId(),run);
  if(!Set.of("CREATED","APPROVED").contains(p.text(row,"status")))throw ApiException.conflict("Execution is not ready to queue");
  var existing=p.db.queryForList("SELECT * FROM execution_jobs WHERE run_id=?",run);
  if(existing.isEmpty())p.db.update("INSERT INTO execution_jobs(run_id,tenant_id,state,attempts,updated_at) VALUES (?,?,'QUEUED',0,?)",run,who.tenantId(),PlatformService.now());
  else if(!Set.of("QUEUED","ACTIVE").contains(p.text(existing.getFirst(),"state")))p.db.update("UPDATE execution_jobs SET state='QUEUED',lease_owner=NULL,lease_until=NULL,updated_at=? WHERE run_id=?",PlatformService.now(),run);
  return null;
 });}
 @Scheduled(fixedDelayString="${uap.job-poll-ms:1000}")
 public void poll(){if(!enabled)return;recoverExpired();for(var orphan:p.db.queryForList("SELECT r.* FROM agent_runs r LEFT JOIN execution_jobs j ON r.id=j.run_id WHERE r.status='CREATED' AND (j.run_id IS NULL OR j.state IN ('DONE','FAILED')) LIMIT 20")){var request=p.runRequest(orphan);submit(runs.getObject().authorization.owner(orphan,request),p.text(orphan,"id"));}
  for(var job:p.db.queryForList("SELECT * FROM execution_jobs WHERE state='QUEUED' AND updated_at<=? ORDER BY updated_at LIMIT 20",PlatformService.now())){
   if(!slots.tryAcquire())break;String run=p.text(job,"run_id"),tenant=p.text(job,"tenant_id");
   if(p.db.update("UPDATE execution_jobs SET state='ACTIVE',lease_owner=?,lease_until=?,attempts=attempts+1,updated_at=? WHERE run_id=? AND state='QUEUED'",owner,Instant.now().plusSeconds(45).toString(),PlatformService.now(),run)!=1){slots.release();continue;}
   executor.submit(()->{try{
    var row=p.one("SELECT * FROM agent_runs WHERE id=? AND tenant_id=?",run,tenant);var request=p.runRequest(row);
    if(Set.of("CREATED","APPROVED").contains(p.text(row,"status"))){var who=runs.getObject().authorization.owner(row,request);runs.getObject().execute(who,run,p.text(row,"status").equals("APPROVED"));}
    p.db.update("UPDATE execution_jobs SET state='DONE',lease_owner=NULL,lease_until=NULL,updated_at=? WHERE run_id=? AND lease_owner=? AND state='ACTIVE'",PlatformService.now(),run,owner);
   }catch(Exception failure){p.db.update("UPDATE agent_runs SET status='FAILED',result_payload=?,revision=revision+1,updated_at=? WHERE id=? AND tenant_id=? AND status IN ('CREATED','APPROVED')",p.json.write(Map.of("error",Map.of("code",failure instanceof ApiException a?a.code:"JOB_DISPATCH_FAILED","message","Execution could not start; no external effect was assumed"))),PlatformService.now(),run,tenant);p.db.update("UPDATE execution_jobs SET state='FAILED',lease_owner=NULL,lease_until=NULL,updated_at=? WHERE run_id=? AND lease_owner=?",PlatformService.now(),run,owner);
   }finally{slots.release();}});
  }
 }
 @Scheduled(fixedDelayString="${uap.job-heartbeat-ms:10000}")
 public void heartbeat(){if(enabled)p.db.update("UPDATE execution_jobs SET lease_until=? WHERE state='ACTIVE' AND lease_owner=?",Instant.now().plusSeconds(45).toString(),owner);}
 void recoverExpired(){for(var job:p.db.queryForList("SELECT * FROM execution_jobs WHERE state='ACTIVE' AND lease_until<?",PlatformService.now()))p.tx.execute(tx->{
  String run=p.text(job,"run_id"),tenant=p.text(job,"tenant_id");var row=p.one("SELECT * FROM agent_runs WHERE id=? AND tenant_id=? FOR UPDATE",run,tenant);String status=p.text(row,"status");
  var current=p.one("SELECT * FROM execution_jobs WHERE run_id=? FOR UPDATE",run);if(!p.text(current,"state").equals("ACTIVE")||Instant.parse(p.text(current,"lease_until")).isAfter(Instant.now()))return null;
  if(!Set.of("RUNNING","CREATED","APPROVED").contains(status)){p.db.update("UPDATE execution_jobs SET state='DONE' WHERE run_id=? AND state='ACTIVE' AND lease_until<?",run,PlatformService.now());return null;}
  var req=p.runRequest(row);boolean resumable=req.containsKey("_harness")||Boolean.TRUE.equals(req.get("_runtimeHarness"))||str(req,"kind").equals("workflow");
  if(resumable){p.db.update("UPDATE agent_runs SET status=?,revision=revision+1,updated_at=? WHERE id=?",status.equals("APPROVED")?status:"CREATED",PlatformService.now(),run);p.db.update("UPDATE execution_jobs SET state='QUEUED',lease_owner=NULL,lease_until=NULL,updated_at=? WHERE run_id=?",PlatformService.now(),run);}
  else{p.db.update("UPDATE agent_runs SET status=?,revision=revision+1,updated_at=? WHERE id=?",str(req,"kind").equals("action")?"UNKNOWN_EFFECT":"FAILED",PlatformService.now(),run);p.db.update("UPDATE execution_jobs SET state='FAILED',lease_owner=NULL,lease_until=NULL,updated_at=? WHERE run_id=?",PlatformService.now(),run);}
  p.audit(new Identity(tenant,"_runtime",Set.of()),"RUN_INTERRUPTION_RECOVERED",run,Map.of("requeued",resumable,"externalWriteReplayed",false));return null;
 });}
 @jakarta.annotation.PreDestroy public void close(){executor.shutdown();}
}
