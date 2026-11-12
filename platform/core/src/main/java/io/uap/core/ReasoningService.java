package io.uap.core;

import static io.uap.core.Json.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import org.springframework.stereotype.Service;

/** Uses existing immutable snapshots, agent_runs and report_artifacts. No parallel credential/model store. */
@Service
public class ReasoningService {
    @org.springframework.beans.factory.annotation.Autowired ControlGateService controlGates;
    static final Set<String> FIELDS=Set.of("snapshotId","clientRequestId","questionType","kind","subject","predicate","object","literal","classIri","classExpression","subClassExpression","expressionText","subExpressionText","includeExplanation","maxExplanations","explanationTimeoutMs");
    final PlatformService p; final RemoteServices remote; final Json json; final RunService runs;
    final GovernanceService governance; final OntologyBundleService ontologies; final ExecutionAuthorizationService authorization;
    public ReasoningService(PlatformService p,RemoteServices remote,Json json,RunService runs,GovernanceService governance,OntologyBundleService ontologies,ExecutionAuthorizationService authorization){this.p=p;this.remote=remote;this.json=json;this.runs=runs;this.governance=governance;this.ontologies=ontologies;this.authorization=authorization;}

    Map<String,Object> authorize(Identity who,String sid){
        var snapshot=p.snapshot(who,sid);
        governance.check(who,"semantic.read",str(snapshot,"packageId"),null);
        p.requirePublished(who,str(snapshot,"packageId"),str(snapshot,"version"));
        ontologies.assertExecutable(who,p.rawPackage(who,str(snapshot,"packageId"),str(snapshot,"version")));
        if(!Set.of("READY","INVALID").contains(str(snapshot,"status")))throw ApiException.conflict("Snapshot must be READY or INVALID for read-only diagnosis");
        return snapshot;
    }
    static Object canonical(Object input){if(input instanceof Map<?,?> m){var sorted=new TreeMap<String,Object>();m.forEach((k,v)->sorted.put(k.toString(),canonical(v)));return sorted;}if(input instanceof List<?> l)return l.stream().map(ReasoningService::canonical).toList();return input;}

    public Map<String,Object> start(Identity who,Map<String,Object> input){return start(who,input,null);}
    public Map<String,Object> vocabulary(Identity who,String sid,String search){authorize(who,sid);return remote.semantic("/reason/vocabulary",Map.of("id",sid,"search",search));}
    Map<String,Object> start(Identity who,Map<String,Object> input,String parent){
        if(!FIELDS.containsAll(input.keySet()))throw ApiException.bad("Unsupported reasoning request fields");
        String sid=required(input,"snapshotId");var snapshot=authorize(who,sid);
        var request=new LinkedHashMap<>(input);String run=str(request,"clientRequestId");request.remove("clientRequestId");
        if(run.isBlank())run=PlatformService.uuid();
        if(!run.matches("[A-Za-z0-9][A-Za-z0-9_-]{0,49}"))throw ApiException.bad("clientRequestId must be a bounded identifier");
        request.putIfAbsent("questionType","entails");
        if(!Set.of("entails","satisfiable","classify","consistency").contains(str(request,"questionType")))throw ApiException.bad("Unsupported reasoning question type");
        String requestDigest=json.hash(json.write(canonical(request)));
        var prior=p.db.queryForList("SELECT * FROM agent_runs WHERE id=?",run);
        if(!prior.isEmpty())return repeat(who,run,prior.getFirst(),requestDigest);
        var saved=new LinkedHashMap<>(request);saved.put("kind","reasoning");saved.put("questionKind",request.get("kind"));saved.put("queryRequest",request);saved.put("requestDigest",requestDigest);saved.put("roles",who.roles());saved.put("mode","deterministic");if(parent!=null)saved.put("parentRunId",parent);
        String now=PlatformService.now();
        try{p.db.update("INSERT INTO agent_runs(id,tenant_id,subject_id,package_id,package_version,snapshot_id,status,revision,request_payload,result_payload,created_at,updated_at) VALUES (?,?,?,?,?,?,'RUNNING',1,?,'{}',?,?)",run,who.tenantId(),who.subject(),snapshot.get("packageId"),snapshot.get("version"),sid,json.write(saved),now,now);}
        catch(org.springframework.dao.DuplicateKeyException conflict){return repeat(who,run,p.one("SELECT * FROM agent_runs WHERE id=?",run),requestDigest);}
        p.audit(who,"REASONING_STARTED",run,Map.of("snapshotId",sid,"requestDigest",requestDigest));
        Map<String,Object> result;String status;
        try{
            var engine=new LinkedHashMap<>(request);engine.remove("snapshotId");engine.put("id",sid);
            result=new LinkedHashMap<>(remote.semantic("/reason",engine));
            String compute=str(result,"computeStatus");
            if(!Set.of("COMPLETE","INCONSISTENT","UNSUPPORTED","TIMEOUT","RESOURCE_LIMIT").contains(compute))throw new ApiException(502,"REASONING_RESPONSE_INVALID","Semantic service did not return a supported compute state");
            if(!compute.equals("COMPLETE"))result.put("truth",null);
            String explanation=str(map(result.get("explanation")),"status");
            status=Set.of("TIMEOUT","RESOURCE_LIMIT").contains(compute)||Set.of("TIMEOUT","RESOURCE_LIMIT","ERROR").contains(explanation)?"PARTIAL":Set.of("COMPLETE","INCONSISTENT").contains(compute)?"COMPLETED":"FAILED";
        }catch(ApiException error){result=new LinkedHashMap<>();result.put("computeStatus","FAILED");result.put("truth",null);result.put("error",Map.of("code",error.code,"message",error.getMessage()));status="FAILED";}
        catch(Exception error){result=new LinkedHashMap<>();result.put("computeStatus","FAILED");result.put("truth",null);result.put("error",Map.of("code","REASONING_EXECUTION_FAILED","message","Reasoning could not finish; inspect the original restricted run record"));status="FAILED";}
        result.put("protocolVersion","uap.semantic-reasoning/1");result.put("snapshotId",sid);result.put("proofTreeAvailable",false);
        result.put("summary",summary(result));var use=controlGates.diagnostic(snapshot,result,!Boolean.FALSE.equals(request.get("includeExplanation")));result.putAll(use);
        var binding=new LinkedHashMap<String,Object>();
        for(String key:List.of("packageId","version","packageDigest","digest","sourceMode","sources","sourceWatermarks","resolvedOntologyManifest","aboxManifest"))if(snapshot.containsKey(key))binding.put(key,snapshot.get(key));
        binding.put("snapshotId",sid);binding.put("snapshotStatus",snapshot.get("status"));binding.put("inputQuality",result.get("inputQuality"));binding.put("diagnosticOnly",result.get("diagnosticOnly"));binding.put("purpose",result.get("purpose"));binding.put("businessUseEligible",result.get("businessUseEligible"));binding.put("requestDigest",requestDigest);if(parent!=null)binding.put("parentRunId",parent);
        var document=new LinkedHashMap<String,Object>();document.put("protocolVersion","uap.semantic-reasoning-evidence/1");document.put("runId",run);document.put("status",status);document.put("request",request);document.put("binding",binding);document.put("result",new LinkedHashMap<>(result));document.put("createdAt",now);document.put("completedAt",PlatformService.now());
        String evidence=json.write(document);byte[] bytes=evidence.getBytes(StandardCharsets.UTF_8);String artifact=PlatformService.uuid(),sha=json.hash(evidence);
        String html=html(document);var artifactMeta=Map.of("id",artifact,"name","reasoning-evidence.json","sha256",sha,"bytes",bytes.length,"mediaType","application/json","downloadPath","/semantic/reasoning/runs/"+run+"/evidence");
        var output=new LinkedHashMap<String,Object>();result.put("artifact",artifactMeta);output.put("result",result);output.put("execution",binding);output.put("evidence",document);output.put("reportHtml",html);if(result.containsKey("error"))output.put("error",result.get("error"));
        final String id=run,terminal=status;
        p.tx.execute(tx->{p.db.update("INSERT INTO report_artifacts VALUES (?,?,?,?,?,?,?)",artifact,who.tenantId(),id,html,evidence,json.hash(html),PlatformService.now());p.db.update("UPDATE agent_runs SET status=?,revision=revision+1,result_payload=?,artifact_id=?,updated_at=? WHERE tenant_id=? AND id=? AND status='RUNNING'",terminal,json.write(output),artifact,PlatformService.now(),who.tenantId(),id);p.audit(who,"REASONING_"+terminal,id,Map.of("artifactId",artifact,"sha256",sha,"bytes",bytes.length));return null;});
        return get(who,run);
    }
    Map<String,Object> repeat(Identity who,String id,Map<String,Object> row,String hash){
        if(!who.tenantId().equals(p.text(row,"tenant_id"))||!who.subject().equals(p.text(row,"subject_id"))||!hash.equals(str(p.runRequest(row),"requestDigest")))throw ApiException.conflict("clientRequestId is already bound to a different immutable request");
        return get(who,id);
    }
    public Map<String,Object> get(Identity who,String id){
        var row=runs.row(who,id);if(!str(p.runRequest(row),"kind").equals("reasoning"))throw ApiException.missing();
        var snapshot=authorize(who,p.text(row,"snapshot_id"));var output=json.read(p.text(row,"result_payload"));var result=new LinkedHashMap<String,Object>();
        result.put("runId",id);result.put("status",p.text(row,"status"));result.put("snapshotId",snapshot.get("id"));result.put("createdAt",p.text(row,"created_at"));result.put("updatedAt",p.text(row,"updated_at"));result.put("result",output.getOrDefault("result",Map.of()));result.put("binding",output.getOrDefault("execution",Map.of()));result.put("artifact",map(output.get("result")).getOrDefault("artifact",Map.of()));
        return result;
    }
    public List<Map<String,Object>> history(Identity who,String sid){
        authorize(who,sid);var out=new ArrayList<Map<String,Object>>();
        for(var row:p.db.queryForList("SELECT id FROM agent_runs WHERE tenant_id=? AND snapshot_id=? ORDER BY created_at DESC,id DESC LIMIT 100",who.tenantId(),sid))try{var value=get(who,p.text(row,"id"));var item=new LinkedHashMap<String,Object>();for(String key:List.of("runId","status","snapshotId","createdAt"))item.put(key,value.get(key));for(String key:List.of("computeStatus","truth","summary"))item.put(key,map(value.get("result")).get(key));out.add(item);}catch(ApiException error){if(error.status!=403&&error.status!=404)throw error;}
        return out;
    }
    public byte[] evidence(Identity who,String run){
        var result=get(who,run);var metadata=map(result.get("artifact"));if(metadata.isEmpty())throw ApiException.conflict("Original run has no sealed evidence yet; continue querying this run");
        var artifact=runs.artifact(who,required(metadata,"id"));String payload=p.text(artifact,"evidence");byte[] bytes=payload.getBytes(StandardCharsets.UTF_8);
        if(!json.hash(payload).equals(str(metadata,"sha256"))||bytes.length!=((Number)metadata.get("bytes")).longValue())throw new ApiException(409,"REASONING_EVIDENCE_INTEGRITY_ERROR","Original evidence digest/length mismatch");
        return bytes;
    }
    public Map<String,Object> forExecution(String run,Map<String,Object> input){
        String tenant=required(input,"tenantId"),subject=required(input,"subject");var query=map(input.get("query"));
        var decision=authorization.authorize(run,Map.of("tenantId",tenant,"subject",subject,"capabilityId","semantic.reason","effect","read","arguments",query));
        if(!Boolean.TRUE.equals(decision.get("allowed")))throw new ApiException(403,"EXECUTION_AUTHORIZATION_DENIED","Current execution cannot invoke semantic.reason");
        if(query.containsKey("snapshotId")||query.containsKey("clientRequestId"))throw ApiException.bad("Agent reasoning must use its server-bound snapshot and request identity");
        var row=p.one("SELECT * FROM agent_runs WHERE tenant_id=? AND id=?",tenant,run);var who=authorization.owner(row,p.runRequest(row));
        var request=new LinkedHashMap<>(query);request.put("snapshotId",p.text(row,"snapshot_id"));request.put("clientRequestId",UUID.nameUUIDFromBytes((run+"\u0000"+json.write(canonical(query))).getBytes(StandardCharsets.UTF_8)).toString());
        return start(who,request,run);
    }
    static String summary(Map<String,Object> result){
        String compute=str(result,"computeStatus"),truth=str(result,"truth");
        if(compute.equals("INCONSISTENT"))return "发现逻辑矛盾";
        if(!compute.equals("COMPLETE"))return switch(compute){case "TIMEOUT"->"查询超时，未返回逻辑结论";case "UNSUPPORTED"->"超出当前支持范围";case "RESOURCE_LIMIT"->"超出本次计算预算";default->"查询未完成，请查看失败记录";};
        if(truth.equals("TRUE"))return "现有依据可以证明成立";if(truth.equals("FALSE"))return "现有依据可以证明不成立";if(truth.equals("UNKNOWN"))return "现有依据不足，结论未知";
        if(result.containsKey("satisfiable"))return Boolean.TRUE.equals(result.get("satisfiable"))?"概念在当前规则下可能成立":"概念在当前规则下无法成立";
        return result.containsKey("classes")?"概念层级检查完成":"一致性检查完成";
    }
    static String escape(String value){return value.replace("&","&amp;").replace("<","&lt;").replace(">","&gt;").replace("\"","&quot;").replace("'","&#39;");}
    String html(Map<String,Object> evidence){return "<!doctype html><html lang=\"zh-CN\"><meta charset=\"utf-8\"><title>本体查询证据</title><body><h1>"+escape(str(map(evidence.get("result")),"summary"))+"</h1><p>运行编号："+escape(str(evidence,"runId"))+"</p><p>展示最小依据集合，不代表逐步证明树或业务审批。</p><pre>"+escape(json.write(evidence))+"</pre></body></html>";}
}
