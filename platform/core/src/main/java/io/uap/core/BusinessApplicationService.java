package io.uap.core;

import static io.uap.core.Json.*;
import java.util.*;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.stereotype.Service;

/** Role-facing facade. Server chooses immutable package and authorized data; clients submit business intent only. */
@Service
public class BusinessApplicationService {
    @org.springframework.beans.factory.annotation.Autowired EnvironmentBindingService environmentBinding;
    @org.springframework.beans.factory.annotation.Autowired ObjectProvider<CustomerChangeService> changes;
    @org.springframework.beans.factory.annotation.Autowired BusinessActionCommands commands;
    final PlatformService p; final RunService runs; final GovernanceService governance; final AgentAssetService assets;
    final ObjectProvider<HarnessService> harness;
    public BusinessApplicationService(PlatformService p,RunService runs,GovernanceService governance,AgentAssetService assets,ObjectProvider<HarnessService> harness){this.p=p;this.runs=runs;this.governance=governance;this.assets=assets;this.harness=harness;}

    public Map<String,Object> latestPackage(Identity who,String appId){return environmentBinding.released(who,appId);}
    public List<Map<String,Object>> apps(Identity who){
        governance.check(who,"business.read",null,null);var seen=new HashSet<String>();var out=new ArrayList<Map<String,Object>>();
        for(var row:p.packages(who))if(str(row,"status").equals("PUBLISHED")&&seen.add(str(row,"id")))try{var app=app(who,str(row,"id"));if(!Boolean.TRUE.equals(app.get("hidden")))out.add(app);}catch(ApiException e){if(e.status!=403&&e.status!=404&&!(environmentBinding.strict()&&e.code.equals("APPLICATION_NOT_DEPLOYED")))throw e;}
        return out;
    }
    public Map<String,Object> app(Identity who,String appId){
        var pkg=latestPackage(who,appId);var config=map(pkg.get("businessApp"));if(str(pkg,"packageKind").equals("industry")||Boolean.FALSE.equals(config.get("enabled")))throw ApiException.missing();
        var agents=Json.list(pkg.get("agents"));String agentId=str(config,"agentId");if(agentId.isBlank())agentId=agents.isEmpty()?"":str(agents.getFirst(),"id");final String selected=agentId;
        var agent=agents.stream().filter(a->str(a,"id").equals(selected)).findFirst().orElse(Map.of());
        var snapshot=latestSnapshot(who,str(pkg,"id"),str(pkg,"version"));String reason=agent.isEmpty()?"AGENT_NOT_CONFIGURED":snapshot.isEmpty()?"AUTHORIZED_DATA_NOT_READY":"READY";
        try{assets.validateReferences(who,pkg,false);}catch(ApiException e){if(e.status==409)reason=e.code;else throw e;}
        var inputSchema=map(config.get("inputSchema"));if(inputSchema.isEmpty())inputSchema=Map.of("type","object","properties",Map.of());
        String mode=str(config,"mode");if(mode.isBlank())mode="deterministic";if(!Set.of("deterministic","model").contains(mode))throw ApiException.bad("businessApp.mode must be deterministic or model");
        var out=new LinkedHashMap<String,Object>();out.put("id",pkg.get("id"));out.put("packageId",pkg.get("id"));out.put("name",config.getOrDefault("name",pkg.get("name")));out.put("description",config.getOrDefault("description",pkg.getOrDefault("description","")));out.put("version",pkg.get("version"));out.put("packageDigest",pkg.get("digest"));out.put("agentId",agentId);out.put("agentName",agent.getOrDefault("name",agentId));out.put("mode",mode);out.put("inputSchema",inputSchema);out.put("readiness",Map.of("ready",reason.equals("READY"),"reason",reason));out.put("pages",Json.list(pkg.get("pages")).stream().map(page->{var item=new LinkedHashMap<String,Object>();for(String key:List.of("id","name","kind","objectType"))if(page.containsKey(key))item.put(key,page.get(key));return item;}).toList());out.put("sourceMode",snapshot.getOrDefault("sourceMode","unknown"));out.put("environment",environmentBinding.binding(who,pkg));out.put("hidden",Boolean.TRUE.equals(config.get("hidden")));out.put("samplePrompts",PlatformService.array(config.get("samplePrompts")));return out;
    }
    Map<String,Object> latestSnapshot(Identity who,String packageId,String version){return p.latestBusinessSnapshot(who,packageId,version);}

    /** A new business command captures current authorized records; existing tasks retain their original snapshot. */
    Map<String,Object> executionSnapshot(Identity who,String packageId,String version){return executionSnapshot(who,packageId,version,false);}
    Map<String,Object> executionSnapshot(Identity who,String packageId,String version,boolean businessEntry){
        var snapshot=p.createSnapshot(who,packageId,version,businessEntry);
        if(!"READY".equals(str(snapshot,"status"))||"CANDIDATE_EVALUATION".equals(str(snapshot,"purpose")))
            throw new ApiException(409,"READY_SNAPSHOT_REQUIRED","Current authorized application data could not be prepared; execution was not started");
        return snapshot;
    }

    public Map<String,Object> task(Identity who,String appId,Map<String,Object> request){
        Set<String> allowed=Set.of("prompt","inputs","sessionId","clientTurnId","expectedRevision");if(!allowed.containsAll(request.keySet()))throw ApiException.bad("Business task accepts business inputs and optional session turn CAS; identity, package versions and execution mode are server-bound");
        String sessionId=str(request,"sessionId");Map<String,Object> run;
        String prompt=str(request,"prompt");if(prompt.length()>16000)throw ApiException.bad("Business request exceeds 16000 characters");if(request.containsKey("inputs")&&!(request.get("inputs") instanceof Map))throw ApiException.bad("inputs must be an object");var inputs=map(request.get("inputs"));
        if(!sessionId.isBlank()){
            var session=harness.getObject().get(who,sessionId);
            if(!str(session,"packageId").equals(id(appId)))throw ApiException.conflict("Conversation belongs to a different business application");
            var fixedPackage=p.rawPackage(who,str(session,"packageId"),str(session,"version"));
            validateInputs(map(fixedPackage.get("businessApp")).getOrDefault("inputSchema",Map.of()),inputs);
            long expected=PlatformService.revision(request.get("expectedRevision"));String clientTurnId=id(required(request,"clientTurnId"));
            var result=harness.getObject().turn(who,sessionId,Map.of("prompt",prompt,"inputs",inputs,"expectedRevision",expected,"clientTurnId",clientTurnId));run=map(result.get("run"));
        }else{
            var manifest=app(who,appId);if(!Boolean.TRUE.equals(map(manifest.get("readiness")).get("ready")))throw new ApiException(409,"BUSINESS_APP_NOT_READY","Application configuration or authorized business data is not ready");
            validateInputs(manifest.get("inputSchema"),inputs);
            if(request.containsKey("clientTurnId")||request.containsKey("expectedRevision"))throw ApiException.bad("Session turn identifiers require sessionId");
            var snapshot=executionSnapshot(who,str(manifest,"id"),str(manifest,"version"),true);
            run=runs.createBusinessTask(who,Map.of("packageId",manifest.get("packageId"),"version",manifest.get("version"),"snapshotId",snapshot.get("id"),"agentId",manifest.get("agentId"),"mode",manifest.get("mode"),"prompt",prompt,"inputs",inputs));
        }
        return safe(who,run);
    }

    /** Published business forms use the same local-only Draft 2020-12 engine as capability inputs. */
    void validateInputs(Object schema,Map<String,Object> inputs){
        if(!(schema instanceof Map)&&!(schema instanceof Boolean))throw ApiException.bad("Business form requires a JSON Schema definition");
        if(p.json.write(inputs).length()>200000)throw ApiException.bad("Business inputs exceed 200000 characters");
        var result=p.remote.worker("/contracts/validate-business-input",Map.of("schema",schema,"inputs",inputs));
        if(!Boolean.TRUE.equals(result.get("valid")))throw new ApiException(422,"BUSINESS_INPUT_INVALID","Business inputs do not match the published form");
    }

    public List<Map<String,Object>> tasks(Identity who,String scope){
        if(!Set.of("mine","approvals").contains(scope))throw ApiException.bad("Task scope must be mine or approvals");
        if(scope.equals("approvals"))governance.effective(who).require("REVIEWER");
        var result=new ArrayList<Map<String,Object>>();
        var rows=scope.equals("mine")?p.db.queryForList("SELECT id,subject_id FROM agent_runs WHERE tenant_id=? AND subject_id=? AND package_id<>'_platform' ORDER BY created_at DESC LIMIT 500",who.tenantId(),who.subject()):p.db.queryForList("SELECT id,subject_id FROM agent_runs WHERE tenant_id=? AND status='WAITING_APPROVAL' AND package_id<>'_platform' ORDER BY created_at DESC LIMIT 500",who.tenantId());
        for(var row:rows){
            try{var run=runs.get(who,p.text(row,"id"));if(scope.equals("approvals")&&!Set.of("WAITING_APPROVAL").contains(str(run,"status")))continue;result.add(safe(who,run));}catch(ApiException e){if(e.status!=403&&e.status!=404)throw e;}
        }
        return result;
    }
    public Map<String,Object> getTask(Identity who,String taskId){
        var run=runs.get(who,taskId);var out=safe(who,run);var history=new ArrayList<Map<String,Object>>();
        var labels=Map.ofEntries(Map.entry("CREATED","请求已受理"),Map.entry("RUNNING","正在处理"),Map.entry("WAITING_APPROVAL","等待审核"),Map.entry("APPROVED","审核已通过"),Map.entry("REJECTED","审核已拒绝"),Map.entry("COMPLETED","处理已完成"),Map.entry("FAILED","处理失败"),Map.entry("UNKNOWN_EFFECT","处理结果待核对"),Map.entry("PAUSED","处理已暂停"),Map.entry("CANCELLED","处理已取消"),Map.entry("CANCEL_REQUESTED","取消请求已记录"),Map.entry("APPROVAL_EXPIRED","审核已过期"));
        var events=p.db.queryForList("SELECT id,action_name,details,created_at FROM audit_events WHERE tenant_id=? AND resource_id=? ORDER BY created_at DESC,id DESC LIMIT 501",who.tenantId(),taskId);
        out.put("olderHistoryArchived",events.size()>500);if(events.size()>500)events.removeLast();Collections.reverse(events);
        for(var event:events){String action=p.text(event,"action_name"),status="",label="";
            if(action.equals("RUN_CREATED"))status=str(p.json.read(p.text(event,"details")),"status");
            else if(action.startsWith("RUN_"))status=action.substring(4);
            if(labels.containsKey(status))label=labels.get(status);
            else if(action.equals("WORKFLOW_APPROVAL_SIGNALED"))label="审核意见已提交";
            else if(action.equals("RUN_REPORT_RECOVERED"))label="成果已补充生成";
            if(!label.isBlank())history.add(Map.of("id",p.text(event,"id"),"status",status,"label",label,"createdAt",p.text(event,"created_at")));
        }
        String current=str(run,"status");String latest=history.isEmpty()?"":str(history.getLast(),"status");
        if(!current.equals(latest)&&labels.containsKey(current))history.add(Map.of("id","current","status",current,"label",labels.get(current),"createdAt",run.getOrDefault("updatedAt",run.get("createdAt")),"currentState",true));
        out.put("history",history);return out;
    }
    Map<String,Object> safe(Identity who,Map<String,Object> run){
        var out=new LinkedHashMap<String,Object>();for(String key:List.of("id","status","revision","packageId","version","kind","createdAt","updatedAt","artifactId"))out.put(key,run.get(key));
        var row=p.one("SELECT * FROM agent_runs WHERE tenant_id=? AND id=?",who.tenantId(),run.get("id"));out.put("subjectId",p.text(row,"subject_id"));
        var request=p.runRequest(row);if(request.containsKey("_assemblyEvaluation"))throw ApiException.missing();var pkg=p.rawPackage(who,str(run,"packageId"),str(run,"version"));var app=map(pkg.get("businessApp"));String appName=Objects.toString(app.getOrDefault("name",pkg.get("name")),"");String prompt=str(request,"prompt").replaceAll("\\s+"," ").strip();out.put("appName",appName);out.put("title",prompt.isBlank()?appName+"业务任务":prompt.substring(0,Math.min(80,prompt.length())));out.put("request",Map.of("prompt",prompt,"inputs",redactBusiness(map(request.get("inputs")))));out.put("inputs",redactBusiness(map(request.get("inputs"))));var taskSchema=map(app.get("inputSchema"));String taskKind=str(run,"kind");if(Set.of("action","workflow").contains(taskKind)){String operationId=str(request,taskKind+"Id");taskSchema=Json.list(pkg.get(taskKind.equals("action")?"actions":"workflows")).stream().filter(operation->str(operation,"id").equals(operationId)).findFirst().map(operation->map(operation.get("inputSchema"))).orElse(Map.of());}out.put("inputSchema",taskSchema);if(!map(request.get("target")).isEmpty())out.put("target",redactBusiness(map(request.get("target"))));
        if(!str(request,"_changeRequestId").isBlank()){var change=changes.getObject().get(who,str(request,"_changeRequestId"));var safeInputs=new LinkedHashMap<>(map(request.get("inputs")));safeInputs.put("changes",change.getOrDefault("changes",Map.of()));out.put("inputs",redactBusiness(safeInputs));out.put("request",Map.of("prompt",prompt,"inputs",redactBusiness(safeInputs)));out.put("redactedFields",change.getOrDefault("redactedFields",List.of()));out.put("changeRequestId",change.get("id"));}
        var result=map(run.get("result"));out.put("skillExecution",skillSummary(who,run,result));out.put("summary",result.getOrDefault("summary",""));out.put("limitations",PlatformService.array(result.get("limitations")).stream().map(value->businessLimitation(Objects.toString(value))).distinct().toList());out.put("modelUsed",Boolean.TRUE.equals(result.get("modelUsed")));if(!str(request,"_changeRequestId").isBlank())out.put("summary","受控业务变更已记录，处理状态和可查看字段以关联事项为准。");
        out.put("sourceMode",str(run,"snapshotId").isBlank()?"unknown":p.snapshot(who,str(run,"snapshotId")).getOrDefault("sourceMode","unknown"));out.put("environmentBinding",request.getOrDefault("_environmentBinding",Map.of()));out.put("pendingApprovals",map(map(run.get("workflow")).get("pendingApprovals")));out.put("reportGenerationFailed",Boolean.TRUE.equals(run.get("reportGenerationFailed")));out.put("requiresReconciliation","UNKNOWN_EFFECT".equals(str(run,"status")));
        if(!map(run.get("error")).isEmpty())out.put("errorCode",str(map(run.get("error")),"code"));return out;
    }
    List<Map<String,Object>> skillSummary(Identity who,Map<String,Object> run,Map<String,Object> result){var stored=p.one("SELECT result_payload FROM agent_runs WHERE tenant_id=? AND id=?",who.tenantId(),str(run,"id"));var source=list(map(p.json.read(p.text(stored,"result_payload")).get("evidence")).get("skillExecution"));if(source.isEmpty())source=list(result.get("skills"));var out=new ArrayList<Map<String,Object>>();for(var skill:source){var steps=new ArrayList<Map<String,Object>>();for(var step:list(skill.get("steps"))){var safe=new LinkedHashMap<String,Object>();for(String key:List.of("stepId","type","status","reused"))if(step.containsKey(key))safe.put(key,step.get(key));safe.put("evidenceRefs",PlatformService.array(step.get("evidenceRefs")).stream().filter(x->x instanceof String).limit(100).toList());steps.add(safe);}out.add(Map.of("skillId",str(skill,"skillId").isBlank()?str(skill,"id"):str(skill,"skillId"),"status",str(skill,"status"),"steps",steps));}return out;}
    public Map<String,Object> approve(Identity who,String taskId,Map<String,Object> request){if(!Set.of("decision","expectedRevision","nodeId","formData").containsAll(request.keySet()))throw ApiException.bad("Unsupported approval fields");return safe(who,runs.approve(who,taskId,request));}
    public Map<String,Object> resume(Identity who,String taskId){return safe(who,runs.resume(who,taskId));}
    String businessLimitation(String value){
        if(value.matches("(?s).*\\p{IsHan}.*"))return value;
        if(value.contains("synthetic"))return "业务样例须视为合成数据，只有独立核实来源后才可作为真实业务依据。";
        if(value.contains("semantic-engine decisions"))return "本次结论依据已配置的业务规则计算，模型解释不能代替规则判断。";
        if(value.contains("unknown")||value.contains("missing evidence"))return "存在信息不足或结果未知的规则，不能据此判定业务通过。";
        if(value.contains("Memory notes and prior conversations"))return "记忆和历史对话仅供理解上下文；业务事实及规则结论以本次数据快照为准。";
        if(value.contains("Extractive context packing"))return "对话摘要可能省略细节，请以归档的原始证据为准。";
        if(value.contains("read-only")||value.startsWith("Write Skills excluded")||value.contains("omitted write Skills"))return "本次会话仅执行查询和分析；业务变更需通过受控动作或流程另行处理。";
        if(value.startsWith("The external action receipt and immutable snapshot"))return "操作结果以回执为准，报告使用本次处理的数据；业务审批仍按流程执行。";
        if(value.contains("approval")||value.contains("No tool, model"))return "本任务尚待授权确认，相关业务操作尚未执行。";
        if(value.contains("reconciliation")||value.contains("unfinished external"))return "外部操作效果尚未确认，需先核对源系统状态，不能直接重复执行。";
        if(value.contains("Workflow completion"))return "流程执行完成并不表示每项业务判断都已通过。";
        return "本次结果仍有适用限制，请结合报告证据及平台维护人员核实后使用。";
    }
    Object redactBusiness(Object value){if(value instanceof Map<?,?> map){var out=new LinkedHashMap<String,Object>();map.forEach((k,v)->{String key=Objects.toString(k);out.put(key,key.matches("(?i).*(password|secret|authorization|api.?key|credential|access.?token|refresh.?token).*")?"[REDACTED]":redactBusiness(v));});return out;}if(value instanceof List<?> list)return list.stream().map(this::redactBusiness).toList();return value;}

    Map<String,Object> releasedApplication(Identity who,String appId,String appVersion){
        var pkg=latestPackage(who,appId);governance.check(who,"business.read",str(pkg,"id"),null);
        if(str(pkg,"packageKind").equals("industry")||Boolean.FALSE.equals(map(pkg.get("businessApp")).get("enabled")))throw ApiException.missing();
        if(appVersion!=null&&!appVersion.equals(str(pkg,"version")))throw ApiException.conflict("Application release changed; refresh the application before editing or executing");
        return pkg;
    }
    Map<String,Object> pick(Map<String,Object> source,String... names){var out=new LinkedHashMap<String,Object>();for(String name:names)if(source.containsKey(name))out.put(name,source.get(name));return out;}
    boolean queryVisible(Identity who,Map<String,Object> pkg,String typeId,Object raw){
        if(!(raw instanceof Map))return false;var query=map(raw);
        if(!Set.of("objectId","filter").containsAll(query.keySet())||query.containsKey("filter")&&!(query.get("filter") instanceof Map))return false;
        var filter=map(query.get("filter"));if(typeId.isBlank())return filter.isEmpty()&&str(query,"objectId").isBlank();
        var definition=Json.list(pkg.get("objectTypes")).stream().filter(t->str(t,"id").equals(typeId)).findFirst().orElse(Map.of());
        var effective=governance.effective(who);
        for(String name:filter.keySet()){
            var field=Json.list(definition.get("fields")).stream().filter(f->str(f,"name").equals(name)).findFirst();
            if(field.isEmpty()||!ObjectPolicies.roles(effective,field.get(),"readRoles"))return false;
        }
        if(!str(query,"objectId").isBlank())try{governance.object(who,"data.read",str(pkg,"id"),typeId,str(query,"objectId"));}catch(ApiException e){if(e.status==403||e.status==404)return false;throw e;}
        return true;
    }
    public Map<String,Object> runtime(Identity who,String appId){
        var pkg=releasedApplication(who,appId,null);var effective=governance.effective(who);var types=new ArrayList<Map<String,Object>>();var permitted=new HashSet<String>();
        for(var type:Json.list(pkg.get("objectTypes")))try{
            governance.check(who,"data.read",str(pkg,"id"),str(type,"id"));if(!ObjectPolicies.canRead(effective,type))continue;permitted.add(str(type,"id"));
            var visible=pick(type,"id","name","description");visible.put("policy",pick(map(type.get("policy")),"readRoles","createRoles","updateRoles","deleteRoles"));
            visible.put("fields",Json.list(type.get("fields")).stream().map(field->{
                boolean readable=ObjectPolicies.roles(effective,field,"readRoles"),writable=ObjectPolicies.roles(effective,field,"writeRoles");
                var projected=readable?new LinkedHashMap<String,Object>(field):pick(field,"name","label","type","required","unit");
                projected.put("readable",readable);projected.put("writable",writable);return projected;
            }).toList());types.add(visible);
        }catch(ApiException e){if(e.status!=403)throw e;}
        var actions=new ArrayList<Map<String,Object>>();for(var a:Json.list(pkg.get("actions")))if(str(a,"objectType").isBlank()||permitted.contains(str(a,"objectType")))actions.add(pick(a,"id","name","description","objectType","effect","requiresApproval","inputSchema"));
        var workflows=Json.list(pkg.get("workflows")).stream().filter(w->str(w,"objectType").isBlank()||permitted.contains(str(w,"objectType"))).map(w->pick(w,"id","name","description","objectType","inputSchema")).toList();
        var actionIds=new HashSet<String>();for(var action:actions)actionIds.add(str(action,"id"));var workflowIds=new HashSet<String>();for(var workflow:workflows)workflowIds.add(str(workflow,"id"));
        var pages=new ArrayList<Map<String,Object>>();
        for(var page:Json.list(pkg.get("pages"))){
            String root=PageDefinitionValidator.rootType(pkg,page);
            if(!root.isBlank()&&!permitted.contains(root)||!queryVisible(who,pkg,root,page.getOrDefault("query",Map.of())))continue;
            var item=pick(page,"id","name","kind","query","columns","pageSize","groupBy","valueField");if(!root.isBlank())item.put("objectType",root);
            var sourceLayout=Json.list(page.get("layout"));item.put("customLayout",!sourceLayout.isEmpty());var layout=new ArrayList<Map<String,Object>>();
            for(var component:sourceLayout){
                String bound=PageDefinitionValidator.boundType(root,component);var roles=PlatformService.array(component.get("roles"));
                if(!bound.isBlank()&&!permitted.contains(bound)||!roles.isEmpty()&&!effective.roles().contains("ADMIN")&&Collections.disjoint(effective.roles(),roles))continue;
                var binding=map(component.get("binding"));
                if(component.containsKey("binding")&&!(component.get("binding") instanceof Map)||binding.containsKey("query")&&!(binding.get("query") instanceof Map)||binding.containsKey("filter")&&!(binding.get("filter") instanceof Map))continue;
                if(!queryVisible(who,pkg,bound,PageDefinitionValidator.query(page,component,root)))continue;
                if(!str(component,"actionId").isBlank()&&!actionIds.contains(str(component,"actionId"))||!str(component,"workflowId").isBlank()&&!workflowIds.contains(str(component,"workflowId")))continue;
                layout.add(pick(component,"id","component","label","text","span","field","actionId","workflowId","readOnly","required","binding"));
            }
            item.put("layout",layout);pages.add(item);
        }
        var out=new LinkedHashMap<String,Object>();out.put("id",pkg.get("id"));out.put("version",pkg.get("version"));out.put("status","PUBLISHED");out.put("name",map(pkg.get("businessApp")).getOrDefault("name",pkg.get("name")));out.put("environment",environmentBinding.binding(who,pkg));out.put("sourceMode",latestSnapshot(who,str(pkg,"id"),str(pkg,"version")).getOrDefault("sourceMode","unknown"));out.put("pages",pages);out.put("objectTypes",types);out.put("actions",actions);out.put("workflows",workflows);return map(redactBusiness(out));
    }

    public List<Map<String,Object>> objects(Identity who,String appId,String appVersion,String type){var pkg=releasedApplication(who,appId,appVersion);return p.objects(who,str(pkg,"id"),str(pkg,"version"),type);}
    public Map<String,Object> createChangeRequest(Identity who,String appId,String appVersion,Map<String,Object> input){
        if(!Set.of("templateId","templateVersion","target","sourceObjectId","expectedSourceVersion","changes","evidenceIds","reason").containsAll(input.keySet()))throw ApiException.bad("Business changes accept application fields only; package and snapshot bindings are server-controlled");
        var pkg=releasedApplication(who,appId,appVersion);var snapshot=latestSnapshot(who,str(pkg,"id"),str(pkg,"version"));if(snapshot.isEmpty())throw new ApiException(409,"READY_SNAPSHOT_REQUIRED","Authorized application data is not ready");
        var body=new LinkedHashMap<String,Object>(input);body.put("packageId",pkg.get("id"));body.put("version",pkg.get("version"));body.put("snapshotId",snapshot.get("id"));return changes.getObject().create(who,body);
    }
    public Map<String,Object> createObject(Identity who,String appId,String appVersion,String type,Map<String,Object> request){
        if(!Set.of("id","values").containsAll(request.keySet()))throw ApiException.bad("Business object create accepts id and values only");var pkg=releasedApplication(who,appId,appVersion);return p.createObject(who,str(pkg,"id"),str(pkg,"version"),type,request);
    }
    public Map<String,Object> updateObject(Identity who,String appId,String appVersion,String type,String object,Map<String,Object> request,boolean delete){
        if(!Set.of("values","expectedVersion").containsAll(request.keySet()))throw ApiException.bad("Business object edit accepts values and object revision only");var pkg=releasedApplication(who,appId,appVersion);return p.updateObject(who,str(pkg,"id"),str(pkg,"version"),type,object,request,delete);
    }
    public Map<String,Object> execute(Identity who,String appId,String appVersion,String kind,String selected,Map<String,Object> request){
        Set<String> allowed=kind.equals("action")?Set.of("inputs","target","idempotencyKey"):Set.of("inputs","target");if(!allowed.containsAll(request.keySet()))throw ApiException.bad("Business execution rejects identity, package, snapshot and mode overrides");
        var pkg=releasedApplication(who,appId,appVersion);assets.validateReferences(who,pkg,false);var definition=Json.list(pkg.get(kind.equals("action")?"actions":"workflows")).stream().filter(v->str(v,"id").equals(selected)).findFirst().orElseThrow(ApiException::missing);
        if(request.containsKey("target")&&!(request.get("target") instanceof Map))throw ApiException.bad("target must be an object");if(request.containsKey("inputs")&&!(request.get("inputs") instanceof Map))throw ApiException.bad("inputs must be an object");var inputs=map(request.get("inputs"));Object schema=definition.get("inputSchema");if(schema==null&&!inputs.isEmpty())throw ApiException.bad("This operation has no published business input form; configure it before accepting parameters");if(schema!=null)validateInputs(schema,inputs);
        governance.effective(who).require("OPERATOR","BUILDER");governance.check(who,"run.manage",str(pkg,"id"),null);
        BusinessActionCommands.Binding command=null;
        if(kind.equals("action")){command=commands.bind(pkg,selected,request);var existing=commands.find(who,command);if(existing.isPresent())return safe(who,runs.get(who,existing.get()));}
        var snapshot=executionSnapshot(who,str(pkg,"id"),str(pkg,"version"));
        var target=map(request.get("target"));if(!str(definition,"objectType").isBlank()&&target.isEmpty())throw ApiException.bad("This business action requires an explicit object target");if(!target.isEmpty()){
            if(!Set.of("type","id","expectedRevision").equals(target.keySet()))throw ApiException.bad("Target requires type, id and object revision");
            if(!str(definition,"objectType").isBlank()&&!str(definition,"objectType").equals(str(target,"type")))throw ApiException.bad("Action target has a different object type");
            long revision=PlatformService.revision(target.get("expectedRevision"));var full=p.snapshot(who,str(snapshot,"id"));var captured=Json.list(full.get("objects")).stream().filter(o->str(o,"id").equals(str(target,"id"))&&str(o,"type").equals(str(target,"type"))).findFirst();
            if(captured.isEmpty()||PlatformService.revision(captured.get().get("revision"))!=revision)throw ApiException.conflict("Business object changed after the available snapshot; synchronize and validate application data before execution");
            runs.checkTarget(who,str(pkg,"id"),str(pkg,"version"),target);
        }
        var run=new LinkedHashMap<String,Object>();run.put("packageId",pkg.get("id"));run.put("version",pkg.get("version"));run.put("snapshotId",snapshot.get("id"));run.put(kind+"Id",selected);run.put("inputs",inputs);run.put("prompt",Objects.toString(definition.getOrDefault("name",selected)));run.put("mode",Objects.toString(map(pkg.get("businessApp")).getOrDefault("mode","deterministic")));if(!target.isEmpty())run.put("target",target);
        if(kind.equals("action"))run.put("idempotencyKey",required(request,"idempotencyKey"));return safe(who,kind.equals("action")?runs.businessAction(who,run,command):runs.workflow(who,run));
    }
}
