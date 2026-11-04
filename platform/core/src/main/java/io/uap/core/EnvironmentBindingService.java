package io.uap.core;

import static io.uap.core.Json.*;
import java.util.*;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

/** Server-owned application routing. A deployment pointer selects new work; history binds existing work. */
@Service
public class EnvironmentBindingService {
 final PlatformService p; final GovernanceService governance; final String environment; final String mode;
 public EnvironmentBindingService(PlatformService p,GovernanceService governance,
   @Value("${UAP_ENVIRONMENT_ID:}") String environment,@Value("${UAP_RELEASE_MODE:local}") String mode){
  this.p=p;this.governance=governance;this.mode=mode.strip().toLowerCase(Locale.ROOT);
  if(!Set.of("local","strict").contains(this.mode))throw new IllegalStateException("UAP_RELEASE_MODE must be local or strict");
  if(strict()&&environment.isBlank())throw new IllegalStateException("Strict release mode requires UAP_ENVIRONMENT_ID");
  this.environment=id(environment.isBlank()?"local":environment.strip());
 }
 public boolean strict(){return mode.equals("strict");}
 public String environmentId(){return environment;}
 public Map<String,Object> settings(){return Map.of("environmentId",environment,"releaseMode",mode,"deploymentRequired",strict());}
 public void requireEnvironment(String requested){if(strict()&&!environment.equals(requested))throw new ApiException(403,"ENVIRONMENT_MISMATCH","This server manages only its configured environment");}
 Map<String,Object> deployment(Identity who,String app){
  var rows=p.db.queryForList("SELECT * FROM package_deployments WHERE tenant_id=? AND environment_id=? AND package_id=?",who.tenantId(),environment,id(app));
  return rows.isEmpty()?Map.of():rows.getFirst();
 }
 public Map<String,Object> released(Identity who,String app){
  String packageId=id(app);governance.check(who,"business.read",packageId,null);var pointer=deployment(who,packageId);
  if(!pointer.isEmpty()){
   String version=p.text(pointer,"package_version");p.requirePublished(who,packageId,version);var pkg=p.packageData(who,packageId,version);
   if(!str(pkg,"digest").equals(p.text(pointer,"package_digest")))throw ApiException.conflict("Deployment digest does not match its immutable package");
   return pkg;
  }
  if(strict())throw new ApiException(409,"APPLICATION_NOT_DEPLOYED","Application has no deployment in this server environment");
  var candidates=p.packages(who).stream().filter(v->str(v,"id").equals(packageId)&&str(v,"status").equals("PUBLISHED")).sorted((a,b)->AgentAssetService.compareVersions(str(b,"version"),str(a,"version"))).toList();
  if(candidates.isEmpty())throw ApiException.missing();return p.packageData(who,packageId,str(candidates.getFirst(),"version"));
 }
 public Map<String,Object> binding(Identity who,Map<String,Object> pkg){
  String app=id(required(pkg,"id")),version=required(pkg,"version"),digest=p.text(p.packageRow(who,app,version),"digest");var current=deployment(who,app);if(p.candidateActive(who,app,version)){var out=new LinkedHashMap<String,Object>();out.put("environmentId",environment);out.put("appId",app);out.put("packageId",app);out.put("version",version);out.put("packageDigest",digest);out.put("deploymentRevision",0);out.put("releaseMode",mode);out.put("bindingKind","CANDIDATE_EVALUATION");out.put("assemblyId",p.candidateScope.get().get("assembly"));out.put("evaluationRevision",p.candidateScope.get().get("evaluationRevision"));return out;}long revision=0;String kind="LOCAL_LATEST_PUBLISHED";
  if(!current.isEmpty()){
   if(!version.equals(p.text(current,"package_version"))||!digest.equals(p.text(current,"package_digest")))throw ApiException.conflict("Application deployment changed; refresh before starting new work");
   revision=((Number)PlatformService.col(current,"revision")).longValue();kind="ENVIRONMENT_DEPLOYMENT";
  }else if(strict())throw new ApiException(409,"APPLICATION_NOT_DEPLOYED","No active deployment exists in this environment");
  var out=new LinkedHashMap<String,Object>();out.put("environmentId",environment);out.put("appId",app);out.put("packageId",app);out.put("version",version);out.put("packageDigest",digest);out.put("deploymentRevision",revision);out.put("releaseMode",mode);out.put("bindingKind",kind);return out;
 }
 public Map<String,Object> validateBound(Identity who,Map<String,Object> saved,Map<String,Object> pkg){
  pkg=p.packageData(who,required(pkg,"id"),required(pkg,"version"));
  if(saved.isEmpty()){
   if(strict())throw new ApiException(409,"ENVIRONMENT_BINDING_REQUIRED","Execution has no trusted environment binding");
   return legacyBinding(pkg);
  }
  if(!environment.equals(str(saved,"environmentId")))throw new ApiException(403,"ENVIRONMENT_MISMATCH","Execution belongs to a different server environment");
  if(!str(saved,"appId").equals(str(pkg,"id"))||!str(saved,"packageId").equals(str(pkg,"id"))||!str(saved,"version").equals(str(pkg,"version"))||!str(saved,"packageDigest").equals(str(pkg,"digest")))throw ApiException.conflict("Execution environment binding does not match its package");
  if(str(saved,"bindingKind").equals("CANDIDATE_EVALUATION")){if(!p.candidateRequest(who,Map.of("_assemblyEvaluation",required(saved,"assemblyId"),"_assemblyEvaluationRevision",required(saved,"evaluationRevision")),required(pkg,"id"),required(pkg,"version")))throw ApiException.conflict("Candidate evaluation is no longer active");return new LinkedHashMap<>(saved);}long revision;try{revision=new java.math.BigDecimal(Objects.toString(saved.get("deploymentRevision"),"0")).longValueExact();}catch(Exception e){throw ApiException.bad("Invalid deployment revision");}
  if(revision<0||(strict()&&revision==0))throw new ApiException(409,"DEPLOYMENT_BINDING_REQUIRED","Strict execution requires a deployment revision");
  if(revision>0&&p.db.queryForList("SELECT id FROM deployment_history WHERE tenant_id=? AND environment_id=? AND package_id=? AND package_version=? AND package_digest=? AND revision=?",who.tenantId(),environment,str(pkg,"id"),str(pkg,"version"),str(pkg,"digest"),revision).isEmpty())throw ApiException.conflict("Deployment history no longer proves this execution binding");
  return new LinkedHashMap<>(saved);
 }
 Map<String,Object> legacyBinding(Map<String,Object> pkg){var out=new LinkedHashMap<String,Object>();out.put("environmentId",environment);out.put("appId",pkg.get("id"));out.put("packageId",pkg.get("id"));out.put("version",pkg.get("version"));out.put("packageDigest",pkg.get("digest"));out.put("deploymentRevision",0);out.put("releaseMode",mode);out.put("bindingKind","LOCAL_LEGACY_EXECUTION");return out;}
 public Map<String,Object> sessionBinding(Identity who,Map<String,Object> session){
  String stamp=p.text(session,"environment_id");if(!stamp.isBlank()&&!stamp.equals(environment))throw new ApiException(403,"ENVIRONMENT_MISMATCH","Session belongs to another environment");
  var pkg=p.packageData(who,p.text(session,"package_id"),p.text(session,"package_version"));return validateBound(who,p.json.read(p.text(session,"environment_binding")),pkg);
 }
 /** Call with the original request, before RunService adds generated run metadata. */
 public Map<String,Object> bindRequest(Identity who,Map<String,Object> request,Map<String,Object> pkg){
  Map<String,Object> result;
  if(request.containsKey("_environmentBinding")){
   var h=map(request.get("_harness"));if(h.isEmpty())throw ApiException.bad("Environment bindings are server owned");
   var session=p.one("SELECT * FROM harness_sessions WHERE id=? AND tenant_id=? AND subject_id=?",required(h,"sessionId"),who.tenantId(),who.subject());
   var turn=p.one("SELECT request_payload FROM harness_turns WHERE id=? AND tenant_id=? AND session_id=?",required(h,"turnId"),who.tenantId(),required(h,"sessionId"));
   if(!p.json.hash(p.json.write(request)).equals(p.json.hash(p.text(turn,"request_payload"))))throw ApiException.conflict("Environment binding must come from the persisted session turn");
   result=sessionBinding(who,session);if(!p.json.write(result).equals(p.json.write(map(request.get("_environmentBinding")))))throw ApiException.conflict("Turn environment binding differs from its session");
  }else result=binding(who,pkg);
  request.put("_environmentBinding",result);return result;
 }
 public void decorateContext(Identity who,Map<String,Object> request,Map<String,Object> pkg,Map<String,Object> context){
  var saved=validateBound(who,map(request.get("_environmentBinding")),pkg);context.putAll(saved);
 }
}
