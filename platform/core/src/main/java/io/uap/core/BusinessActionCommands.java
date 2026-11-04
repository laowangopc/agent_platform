package io.uap.core;

import static io.uap.core.Json.*;
import java.util.*;
import org.springframework.stereotype.Service;

/** Stable business intent is bound to the first persisted task, not a newly captured retry snapshot. */
@Service
public class BusinessActionCommands {
 final PlatformService p;
 BusinessActionCommands(PlatformService p){this.p=p;}

 record Binding(String keyDigest,String intentDigest,String packageId,String version,String actionId) {}

 Binding bind(Map<String,Object> pkg,String actionId,Map<String,Object> request){
  String key=required(request,"idempotencyKey");
  if(key.length()<16||key.length()>200)throw ApiException.bad("idempotencyKey must contain 16..200 characters");
  var intent=new LinkedHashMap<String,Object>();
  intent.put("packageId",pkg.get("id"));intent.put("version",pkg.get("version"));intent.put("packageDigest",pkg.get("digest"));
  intent.put("actionId",actionId);intent.put("inputs",map(request.get("inputs")));intent.put("target",map(request.get("target")));
  return new Binding(p.json.hash(key),p.json.hash(p.json.write(intent)),str(pkg,"id"),str(pkg,"version"),actionId);
 }

 Optional<String> find(Identity who,Binding binding){
  var rows=p.db.queryForList("SELECT subject_id,intent_digest,run_id FROM business_action_commands WHERE tenant_id=? AND key_digest=?",who.tenantId(),binding.keyDigest());
  if(rows.isEmpty())return Optional.empty();var row=rows.getFirst();
  if(!p.text(row,"subject_id").equals(who.subject())||!p.text(row,"intent_digest").equals(binding.intentDigest()))
   throw new ApiException(409,"IDEMPOTENCY_CONFLICT","Submission identifier is already bound to a different business request");
  return Optional.of(p.text(row,"run_id"));
 }

 /** Must share the transaction that creates the agent_run and approval binding. */
 void reserve(Identity who,Binding binding,String runId){
  if(!org.springframework.transaction.support.TransactionSynchronizationManager.isActualTransactionActive())throw new IllegalStateException("Business command reservation requires the task transaction");
  p.db.update("INSERT INTO business_action_commands(tenant_id,key_digest,subject_id,package_id,package_version,action_id,intent_digest,run_id,created_at) VALUES (?,?,?,?,?,?,?,?,?)",
      who.tenantId(),binding.keyDigest(),who.subject(),binding.packageId(),binding.version(),binding.actionId(),binding.intentDigest(),runId,PlatformService.now());
 }
}
