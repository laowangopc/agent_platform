package io.uap.core;

import static io.uap.core.Json.*;
import java.math.BigDecimal;
import java.util.*;
import org.springframework.stereotype.Service;

/** Independent, immutable Agent/Skill releases. Execution remains bound to a DomainPackage. */
@Service
public class AgentAssetService {
    final PlatformService p;
    final RunService runs;
    final Json json;
    final GovernanceService governance;

    public AgentAssetService(PlatformService p, RunService runs, Json json, GovernanceService governance) {
        this.p = p; this.runs = runs; this.json = json; this.governance = governance;
    }

    Map<String,Object> asset(Identity who, String assetId) {
        governance.check(who, "agent_asset.read", null, null);
        return p.one("SELECT * FROM agent_assets WHERE tenant_id=? AND asset_id=?", who.tenantId(), id(assetId));
    }

    Map<String,Object> row(Identity who, String assetId, String version) {
        asset(who, assetId);
        var row = p.one("SELECT * FROM agent_asset_versions WHERE tenant_id=? AND asset_id=? AND asset_version=?", who.tenantId(), assetId, version(version));
        var source = json.read(p.text(row, "source_payload"));
        if (!source.isEmpty()) governance.check(who, "package.read", required(source, "packageId"), null);
        return row;
    }

    void canManage(Identity who, Map<String,Object> asset) {
        governance.effective(who).require("BUILDER");
        governance.check(who, "registry.manage", null, null);
        if (!p.text(asset, "owner_subject").equals(who.subject()) && !governance.effective(who).roles().contains("ADMIN"))
            throw new ApiException(403, "ASSET_OWNER_REQUIRED", "Only the asset owner or current administrator can change this asset");
    }

    public List<Map<String,Object>> list(Identity who) {
        governance.check(who, "agent_asset.read", null, null);
        var out = new ArrayList<Map<String,Object>>();
        for (var a : p.db.queryForList("SELECT * FROM agent_assets WHERE tenant_id=? ORDER BY created_at DESC,asset_id", who.tenantId())) {
            try {
                var versions = versions(who, p.text(a, "asset_id"));
                if (!versions.isEmpty()) {
                    var latest = new LinkedHashMap<>(versions.getFirst());
                    latest.put("versions", versions.stream().map(v -> Map.of("version", v.get("version"), "status", v.get("status"), "digest", v.get("digest"))).toList());
                    out.add(latest);
                }
            } catch (ApiException e) { if (e.status != 403 && e.status != 404) throw e; }
        }
        return out;
    }

    public Map<String,Object> get(Identity who, String assetId) {
        var versions = versions(who, assetId);
        if (versions.isEmpty()) throw ApiException.missing();
        var result = new LinkedHashMap<>(versions.getFirst());
        result.put("versions", versions);
        return result;
    }

    public List<Map<String,Object>> versions(Identity who, String assetId) {
        var a = asset(who, assetId);
        var result = new ArrayList<Map<String,Object>>();
        for (var r : p.db.queryForList("SELECT * FROM agent_asset_versions WHERE tenant_id=? AND asset_id=?", who.tenantId(), assetId)) {
            try { row(who, assetId, p.text(r, "asset_version")); result.add(view(a, r)); }
            catch (ApiException e) { if (e.status != 403 && e.status != 404) throw e; }
        }
        result.sort((a1,b) -> compareVersions(str(b, "version"), str(a1, "version")));
        return result;
    }

    static int compareVersions(String a, String b) {
        var left = a.split("\\."); var right = b.split("\\.");
        for (int i=0;i<3;i++) { int c = new BigDecimal(left[i]).compareTo(new BigDecimal(right[i])); if (c != 0) return c; }
        return 0;
    }

    public Map<String,Object> getVersion(Identity who, String assetId, String version) { return view(asset(who, assetId), row(who, assetId, version)); }

    Map<String,Object> view(Map<String,Object> a, Map<String,Object> r) {
        var out = new LinkedHashMap<String,Object>();
        out.put("id", p.text(a,"asset_id")); out.put("kind", p.text(a,"kind")); out.put("name", p.text(a,"name"));
        out.put("owner", p.text(a,"owner_subject")); out.put("version", p.text(r,"asset_version")); out.put("status", p.text(r,"status"));
        out.put("revision", PlatformService.col(r,"revision")); out.put("digest", p.text(r,"definition_digest"));
        out.put("definition", json.read(p.text(r,"definition_payload"))); out.put("sourcePackage", json.read(p.text(r,"source_payload")));
        out.put("evaluationPolicy", json.read(p.text(r,"policy_payload"))); out.put("review", json.read(p.text(r,"review_payload")));
        out.put("createdBy", p.text(r,"created_by")); out.put("createdAt", p.text(r,"created_at")); out.put("updatedAt", p.text(r,"updated_at"));
        return out;
    }

    public Map<String,Object> create(Identity who, Map<String,Object> request) {
        governance.effective(who).require("BUILDER"); governance.check(who,"registry.manage",null,null);
        String assetId = id(required(request,"id")), kind = required(request,"kind"), name = required(request,"name");
        if (!Set.of("agent","skill").contains(kind) || name.length() > 240) throw ApiException.bad("Asset kind must be agent or skill and name must fit 240 characters");
        String version = version(required(request,"version"));
        var candidate = candidate(who, kind, request);
        return p.tx.execute(tx -> {
            if (!p.db.queryForList("SELECT asset_id FROM agent_assets WHERE tenant_id=? AND asset_id=?", who.tenantId(),assetId).isEmpty()) throw ApiException.conflict("Asset already exists; create a new version instead");
            p.db.update("INSERT INTO agent_assets(tenant_id,asset_id,kind,name,owner_subject,created_at) VALUES (?,?,?,?,?,?)",who.tenantId(),assetId,kind,name,who.subject(),PlatformService.now());
            insertVersion(who,assetId,version,candidate); p.audit(who,"AGENT_ASSET_CREATED",assetId,Map.of("kind",kind,"version",version));
            return getVersion(who,assetId,version);
        });
    }

    public Map<String,Object> newVersion(Identity who, String assetId, Map<String,Object> request) {
        var a=asset(who,assetId);canManage(who,a);String version=version(required(request,"version"));var candidate=candidate(who,p.text(a,"kind"),request);
        return p.tx.execute(tx -> {
            if (!p.db.queryForList("SELECT asset_version FROM agent_asset_versions WHERE tenant_id=? AND asset_id=? AND asset_version=?",who.tenantId(),assetId,version).isEmpty()) throw ApiException.conflict("Asset version already exists");
            insertVersion(who,assetId,version,candidate);p.audit(who,"AGENT_ASSET_VERSION_CREATED",assetId,Map.of("version",version));return getVersion(who,assetId,version);
        });
    }

    Map<String,Object> candidate(Identity who,String kind,Map<String,Object> request) {
        var source=new LinkedHashMap<>(map(request.get("sourcePackage")));var definition=new LinkedHashMap<>(map(request.get("definition")));
        if (!source.isEmpty()) {
            String packageId=id(required(source,"packageId")), version=version(required(source,"version"));p.requirePublished(who,packageId,version);
            var row=p.packageRow(who,packageId,version);source.put("digest",p.text(row,"digest"));
            var pkg=p.rawPackage(who,packageId,version);String definitionId=id(required(source,"definitionId"));
            var original=findDefinition(pkg,kind,definitionId);
            if (definition.isEmpty()) definition.putAll(original);
            if(!str(definition,"id").equals(definitionId))throw ApiException.bad("Candidate definition id must match sourcePackage.definitionId");
            source.put("dependencyDigest",dependencyDigest(pkg,kind,definition));
        }
        validateDefinition(kind,definition);
        var policy=new LinkedHashMap<>(map(request.get("evaluationPolicy")));policy.putIfAbsent("requiredMode","deterministic");policy.putIfAbsent("minimumCases",1);
        if (!Set.of("deterministic","model").contains(str(policy,"requiredMode"))) throw ApiException.bad("evaluationPolicy.requiredMode must be deterministic or model");
        int minimum;try{minimum=new BigDecimal(Objects.toString(policy.get("minimumCases"))).intValueExact();}catch(Exception e){throw ApiException.bad("minimumCases must be an integer");}
        if (minimum<1||minimum>100) throw ApiException.bad("minimumCases must be 1..100");
        if (!Set.of("requiredMode","minimumCases").containsAll(policy.keySet())) throw ApiException.bad("Unsupported evaluation policy key");
        return Map.of("definition",definition,"source",source,"policy",policy);
    }

    void validateDefinition(String kind,Map<String,Object> definition) {
        id(required(definition,"id"));if(str(definition,"name").length()>240)throw ApiException.bad("Definition name exceeds 240 characters");
        if (kind.equals("agent")) { PlatformService.array(definition.get("skillIds"));if(str(definition,"instructions").isBlank())throw ApiException.bad("Agent instructions are required"); }
        else { PlatformService.array(definition.get("toolIds"));PlatformService.array(definition.get("dependencies"));if(!(definition.getOrDefault("inputSchema",Map.of("type","object")) instanceof Map)||!(definition.getOrDefault("outputSchema",Map.of()) instanceof Map))throw ApiException.bad("Skill schemas must be objects"); }
        if (json.write(definition).length()>200000)throw ApiException.bad("Definition exceeds 200000 characters");
    }

    void insertVersion(Identity who,String assetId,String version,Map<String,Object> candidate) {
        String definition=json.write(candidate.get("definition")),now=PlatformService.now();
        p.db.update("INSERT INTO agent_asset_versions(tenant_id,asset_id,asset_version,status,revision,definition_payload,definition_digest,source_payload,policy_payload,review_payload,created_by,created_at,updated_at) VALUES (?,?,?,'DRAFT',1,?,?,?,?,?,?,?,?)",who.tenantId(),assetId,version,definition,json.hash(definition),json.write(candidate.get("source")),json.write(candidate.get("policy")),"{}",who.subject(),now,now);
    }

    public Map<String,Object> update(Identity who,String assetId,String version,Map<String,Object> request) {
        var a=asset(who,assetId);canManage(who,a);var r=row(who,assetId,version);long revision=PlatformService.revision(request.get("expectedRevision"));
        if(!p.text(r,"status").equals("DRAFT"))throw ApiException.conflict("Only DRAFT definitions can be edited; create a new version for an immutable release");
        var body=new LinkedHashMap<>(request);body.putIfAbsent("sourcePackage",json.read(p.text(r,"source_payload")));body.putIfAbsent("evaluationPolicy",json.read(p.text(r,"policy_payload")));
        var candidate=candidate(who,p.text(a,"kind"),body);String definition=json.write(candidate.get("definition"));
        return p.tx.execute(tx -> {if(p.db.update("UPDATE agent_asset_versions SET definition_payload=?,definition_digest=?,source_payload=?,policy_payload=?,review_payload='{}',revision=revision+1,updated_at=? WHERE tenant_id=? AND asset_id=? AND asset_version=? AND status='DRAFT' AND revision=?",definition,json.hash(definition),json.write(candidate.get("source")),json.write(candidate.get("policy")),PlatformService.now(),who.tenantId(),assetId,version,revision)!=1)throw ApiException.conflict("Asset definition revision changed");p.audit(who,"AGENT_ASSET_DRAFT_UPDATED",assetId,Map.of("version",version,"digest",json.hash(definition)));return getVersion(who,assetId,version);});
    }

    public List<Map<String,Object>> evaluations(Identity who,String assetId,String version) {
        row(who,assetId,version);
        return p.db.queryForList("SELECT * FROM agent_asset_evaluations WHERE tenant_id=? AND asset_id=? AND asset_version=? ORDER BY created_at DESC,evaluation_id DESC",who.tenantId(),assetId,version).stream().map(r->{var value=json.read(p.text(r,"result_payload"));value.put("id",p.text(r,"evaluation_id"));value.put("createdAt",p.text(r,"created_at"));return value;}).toList();
    }

    public Map<String,Object> evaluate(Identity who,String assetId,String version,Map<String,Object> request) {
        var a=asset(who,assetId);canManage(who,a);var r=row(who,assetId,version);
        if(!p.text(r,"status").equals("DRAFT"))throw ApiException.conflict("Evaluate the DRAFT before submitting it for review");
        if(request.containsKey("passed")||request.containsKey("status")||request.containsKey("results"))throw ApiException.bad("Evaluation outcomes are computed from persisted runs, not supplied by the caller");
        var runIds=PlatformService.array(request.get("runIds"));var assertions=Json.list(request.get("assertions"));
        if(runIds.isEmpty()||runIds.size()>100||new HashSet<>(runIds).size()!=runIds.size()||assertions.isEmpty()||assertions.size()>50)throw ApiException.bad("Provide 1..100 unique persisted runIds and 1..50 explicit output assertions");
        var policy=json.read(p.text(r,"policy_payload"));String requiredMode=str(policy,"requiredMode");
        var source=json.read(p.text(r,"source_payload"));if(source.isEmpty())throw new ApiException(422,"ASSET_EXECUTABLE_SOURCE_REQUIRED","Bind an immutable published candidate package before evaluating an independent asset");
        var cases=new ArrayList<Map<String,Object>>();boolean passed=true;String definitionDigest=p.text(r,"definition_digest");var definition=json.read(p.text(r,"definition_payload"));
        for(Object runIdValue:runIds){
            String runId=id(Objects.toString(runIdValue));var run=runs.get(who,runId);var pkg=p.rawPackage(who,str(run,"packageId"),str(run,"version"));
            if(!str(run,"packageId").equals(str(source,"packageId"))||!str(run,"version").equals(str(source,"version"))||!p.text(p.packageRow(who,str(run,"packageId"),str(run,"version")),"digest").equals(str(source,"digest")))throw new ApiException(409,"EVALUATION_SOURCE_MISMATCH","Evaluation must use the exact published candidate package and dependency context");
            var actualDefinition=findDefinition(pkg,p.text(a,"kind"),str(definition,"id"));
            if(!json.hash(json.write(actualDefinition)).equals(definitionDigest))throw new ApiException(409,"EVALUATION_DEFINITION_MISMATCH","Persisted run did not execute this exact candidate definition digest");
            if(p.text(a,"kind").equals("agent")&&!str(run,"agentId").equals(str(definition,"id")))throw ApiException.bad("Evaluation run selected a different Agent");
            if(p.text(a,"kind").equals("skill")&&Json.list(map(run.get("result")).get("skills")).stream().noneMatch(s->str(s,"skillId").equals(str(definition,"id"))))throw ApiException.bad("Evaluation run did not execute the selected Skill");
            boolean modeMatches=requiredMode.equals(str(run,"mode"))&&(!requiredMode.equals("model")||Boolean.TRUE.equals(map(run.get("result")).get("modelUsed")));
            var outcomes=new ArrayList<Map<String,Object>>();boolean casePassed="COMPLETED".equals(str(run,"status"))&&modeMatches;
            for(var assertion:assertions){String path=required(assertion,"path"),operator=required(assertion,"operator");if(!path.startsWith("result."))throw ApiException.bad("Assertions must target a result.* output path");Object actual=path(run,path);boolean match=assertion(actual,operator,assertion.get("expected"));casePassed&=match;var item=new LinkedHashMap<String,Object>();item.put("path",path);item.put("operator",operator);item.put("expected",assertion.get("expected"));item.put("actualDigest",json.hash(json.write(actual)));item.put("passed",match);outcomes.add(item);}
            var boundSnapshot=p.snapshot(who,str(run,"snapshotId"));passed&=casePassed;var caseResult=new LinkedHashMap<String,Object>();caseResult.put("runId",runId);caseResult.put("packageId",run.get("packageId"));caseResult.put("packageVersion",run.get("version"));caseResult.put("packageDigest",source.get("digest"));caseResult.put("dependencyDigest",source.get("dependencyDigest"));caseResult.put("snapshotId",run.get("snapshotId"));caseResult.put("snapshotDigest",boundSnapshot.get("digest"));caseResult.put("mode",run.get("mode"));caseResult.put("passed",casePassed);caseResult.put("assertions",outcomes);cases.add(caseResult);
        }
        passed &= cases.size()>=((Number)policy.get("minimumCases")).intValue();
        String evaluationId=PlatformService.uuid();var result=new LinkedHashMap<String,Object>();result.put("name",str(request,"name"));result.put("definitionDigest",definitionDigest);result.put("sourcePackage",source);result.put("passed",passed);result.put("cases",cases);result.put("evaluationPolicy",policy);result.put("evaluator",who.subject());result.put("kind","PERSISTED_RUN_OUTPUT_ASSERTIONS");result.put("limitations",List.of("Output assertions are explicit business checks, not an automatic semantic-quality or model-safety certification","Synthetic and customer data qualification remain separate; run evidence retains its own classification"));
        final boolean outcome=passed;
        p.tx.execute(tx->{var locked=p.one("SELECT status,definition_digest FROM agent_asset_versions WHERE tenant_id=? AND asset_id=? AND asset_version=? FOR UPDATE",who.tenantId(),assetId,version);if(!p.text(locked,"status").equals("DRAFT")||!p.text(locked,"definition_digest").equals(definitionDigest))throw ApiException.conflict("Candidate changed while the evaluation was collected");p.db.update("INSERT INTO agent_asset_evaluations(evaluation_id,tenant_id,asset_id,asset_version,definition_digest,result_payload,passed,evaluator_subject,created_at) VALUES (?,?,?,?,?,?,?,?,?)",evaluationId,who.tenantId(),assetId,version,definitionDigest,json.write(result),outcome,who.subject(),PlatformService.now());p.audit(who,"AGENT_ASSET_EVALUATED",assetId,Map.of("version",version,"evaluationId",evaluationId,"passed",outcome));return null;});result.put("id",evaluationId);return result;
    }

    static Object path(Object root,String path){Object value=root;for(String token:path.split("\\.")){if(value instanceof Map<?,?> m)value=m.get(token);else if(value instanceof List<?> l&&token.matches("[0-9]+")){int i;try{i=Integer.parseInt(token);}catch(Exception e){return null;}value=i<l.size()?l.get(i):null;}else return null;}return value;}
    boolean assertion(Object actual,String operator,Object expected){return switch(operator){case "exists"->actual!=null;case "eq"->actual instanceof Number&&expected instanceof Number?new BigDecimal(actual.toString()).compareTo(new BigDecimal(expected.toString()))==0:Objects.equals(actual,expected);case "contains"->actual instanceof String s&&expected instanceof String e?s.contains(e):actual instanceof Collection<?> c&&c.contains(expected);default->throw ApiException.bad("Assertion operator must be eq, contains or exists");};}

    Map<String,Object> latestPassingEvaluation(Identity who,String assetId,String version,String digest){
        var rows=p.db.queryForList("SELECT * FROM agent_asset_evaluations WHERE tenant_id=? AND asset_id=? AND asset_version=? AND definition_digest=? ORDER BY created_at DESC,evaluation_id DESC",who.tenantId(),assetId,version,digest);
        var policy=json.read(p.text(row(who,assetId,version),"policy_payload"));
        var candidate=row(who,assetId,version);var latest=rows.isEmpty()?Map.<String,Object>of():json.read(p.text(rows.getFirst(),"result_payload"));
        if(rows.isEmpty()||!Boolean.TRUE.equals(PlatformService.col(rows.getFirst(),"passed"))||!json.write(map(latest.get("evaluationPolicy"))).equals(json.write(policy))||!json.write(map(latest.get("sourcePackage"))).equals(p.text(candidate,"source_payload")))throw new ApiException(422,"ASSET_EVALUATION_REQUIRED","The latest evaluation of this exact definition, source package and current policy must pass before submission");
        return rows.getFirst();
    }

    public Map<String,Object> transition(Identity who,String assetId,String version,String operation,Map<String,Object> request){
        var a=asset(who,assetId);long expected=PlatformService.revision(request.get("expectedRevision"));
        boolean review=operation.equals("review");
        if(review){governance.effective(who).require("REVIEWER");governance.check(who,"approval.manage",null,null);}else canManage(who,a);
        return p.tx.execute(tx->{var r=row(who,assetId,version);String status=p.text(r,"status"),next;var reviewData=new LinkedHashMap<>(json.read(p.text(r,"review_payload")));
            if(operation.equals("submit")){if(!status.equals("DRAFT"))throw ApiException.conflict("Only DRAFT can be submitted");validateDefinition(p.text(a,"kind"),json.read(p.text(r,"definition_payload")));var evaluation=latestPassingEvaluation(who,assetId,version,p.text(r,"definition_digest"));reviewData.clear();reviewData.put("submittedBy",who.subject());reviewData.put("submittedAt",PlatformService.now());reviewData.put("evaluationId",p.text(evaluation,"evaluation_id"));next="REVIEW";}
            else if(review){if(!status.equals("REVIEW"))throw ApiException.conflict("Only REVIEW can be approved or rejected");if(who.subject().equals(p.text(a,"owner_subject"))||who.subject().equals(p.text(r,"created_by"))||who.subject().equals(str(reviewData,"submittedBy")))throw new ApiException(403,"ASSET_SELF_REVIEW_DENIED","Release review requires a different authorized reviewer, including for administrators");String decision=required(request,"decision");if(!Set.of("approve","reject").contains(decision))throw ApiException.bad("decision must be approve or reject");latestPassingEvaluation(who,assetId,version,p.text(r,"definition_digest"));reviewData.put("reviewedBy",who.subject());reviewData.put("reviewedAt",PlatformService.now());reviewData.put("decision",decision);reviewData.put("note",str(request,"note"));next=decision.equals("approve")?"RELEASED":"DRAFT";}
            else if(operation.equals("deprecate")){if(!status.equals("RELEASED"))throw ApiException.conflict("Only RELEASED can be deprecated");next="DEPRECATED";reviewData.put("deprecationNote",required(request,"note"));reviewData.put("deprecatedAt",PlatformService.now());}
            else if(operation.equals("retire")){if(!Set.of("RELEASED","DEPRECATED").contains(status))throw ApiException.conflict("Only RELEASED or DEPRECATED can be retired");next="RETIRED";reviewData.put("retirementNote",required(request,"note"));reviewData.put("retiredAt",PlatformService.now());}
            else throw ApiException.bad("Unsupported asset lifecycle operation");
            if(p.db.update("UPDATE agent_asset_versions SET status=?,revision=revision+1,review_payload=?,updated_at=? WHERE tenant_id=? AND asset_id=? AND asset_version=? AND revision=? AND status=?",next,json.write(reviewData),PlatformService.now(),who.tenantId(),assetId,version,expected,status)!=1)throw ApiException.conflict("Asset state or revision changed");p.audit(who,"AGENT_ASSET_"+next,assetId,Map.of("version",version,"definitionDigest",p.text(r,"definition_digest")));return getVersion(who,assetId,version);});
    }

    Map<String,Object> findDefinition(Map<String,Object> pkg,String kind,String definitionId){return Json.list(pkg.get(kind.equals("agent")?"agents":"skills")).stream().filter(v->str(v,"id").equals(definitionId)).findFirst().orElseThrow(()->ApiException.bad("Referenced "+kind+" definition is absent from the package"));}

    String dependencyDigest(Map<String,Object> pkg,String kind,Map<String,Object> definition){
        var skills=new TreeMap<String,Map<String,Object>>();var peers=new TreeMap<String,Map<String,Object>>();var tools=new TreeSet<String>();
        if(kind.equals("skill")){for(Object dependency:PlatformService.array(definition.get("dependencies")))collectSkill(pkg,dependency.toString(),skills,new HashSet<>());for(Object tool:PlatformService.array(definition.get("toolIds")))tools.add(tool.toString());}
        else collectAgent(pkg,definition,skills,peers,new HashSet<>());
        for(var skill:skills.values())for(Object tool:PlatformService.array(skill.get("toolIds")))tools.add(tool.toString());
        var bindings=Json.list(pkg.get("capabilityBindings")).stream().filter(binding->tools.contains(str(binding,"id"))).sorted(Comparator.comparing(binding->str(binding,"id"))).toList();
        var deps=new LinkedHashMap<String,Object>();deps.put("skills",skills);deps.put("experts",peers);deps.put("capabilityBindings",bindings);if(str(pkg,"protocolVersion").equals("2.0")){for(String key:List.of("ontologyReferences","ontology","domainProfileReferences","semanticMappingReferences","rules","dmn","inputBindings","workflows","actions","draftTemplates","report","dependencies","objectTypes","assemblyManifest"))if(pkg.containsKey(key))deps.put(key,pkg.get(key));}else if(!Json.list(pkg.get("ontologyReferences")).isEmpty())deps.put("ontologyReferences",pkg.get("ontologyReferences"));return json.hash(json.write(deps));
    }
    void collectSkill(Map<String,Object> pkg,String skillId,Map<String,Map<String,Object>> output,Set<String> visiting){if(output.containsKey(skillId))return;if(!visiting.add(skillId))throw ApiException.bad("Skill dependency cycle");var skill=findDefinition(pkg,"skill",skillId);for(Object dep:PlatformService.array(skill.get("dependencies")))collectSkill(pkg,dep.toString(),output,visiting);visiting.remove(skillId);output.put(skillId,skill);}
    void collectAgent(Map<String,Object> pkg,Map<String,Object> agent,Map<String,Map<String,Object>> skills,Map<String,Map<String,Object>> peers,Set<String> visiting){String agentId=required(agent,"id");if(!visiting.add(agentId))throw ApiException.bad("Agent collaboration cycle");for(Object skill:PlatformService.array(agent.get("skillIds")))collectSkill(pkg,skill.toString(),skills,new HashSet<>());for(Object peer:PlatformService.array(map(agent.get("collaboration")).get("agents"))){var definition=findDefinition(pkg,"agent",peer.toString());collectAgent(pkg,definition,skills,peers,visiting);peers.put(peer.toString(),definition);}visiting.remove(agentId);}

    /** New assembly accepts RELEASED only; existing pinned packages allow DEPRECATED but never RETIRED. */
    public void validateReferences(Identity who,Map<String,Object> pkg,boolean forAssembly){
        var seen=new HashSet<String>();
        for(var reference:Json.list(pkg.get("assetReferences"))){String assetId=id(required(reference,"assetId")),version=version(required(reference,"version")),kind=required(reference,"kind"),definitionId=id(required(reference,"definitionId"));String key=kind+":"+definitionId;if(!seen.add(key))throw ApiException.bad("Duplicate asset reference for "+key);var a=asset(who,assetId);var r=row(who,assetId,version);
            if(!p.text(a,"kind").equals(kind)||!p.text(r,"definition_digest").equals(required(reference,"digest")))throw ApiException.conflict("Asset reference kind or immutable digest changed");String status=p.text(r,"status");if(!(forAssembly?Set.of("RELEASED"):Set.of("RELEASED","DEPRECATED")).contains(status))throw new ApiException(409,"ASSET_VERSION_UNAVAILABLE",forAssembly?"New assembly requires a RELEASED asset; deprecated or retired releases cannot be newly assembled":"Referenced asset has been retired or is not released; new execution is denied");
            var definition=findDefinition(pkg,kind,definitionId);if(!json.hash(json.write(definition)).equals(p.text(r,"definition_digest")))throw new ApiException(409,"ASSET_DEFINITION_MISMATCH","Embedded definition does not match its pinned independent asset release");
            String dependencies=str(json.read(p.text(r,"source_payload")),"dependencyDigest");if(dependencies.isBlank()||!dependencies.equals(required(reference,"dependencyDigest"))||!dependencies.equals(dependencyDigest(pkg,kind,definition)))throw new ApiException(409,"ASSET_DEPENDENCY_MISMATCH","Embedded Skill, expert or connection bindings differ from the evaluated immutable dependency context");
        }
    }

    public Map<String,Object> export(Identity who,String assetId,String version){var a=asset(who,assetId);var r=row(who,assetId,version);if(!p.text(r,"status").equals("RELEASED"))throw ApiException.conflict("Only RELEASED assets can be newly assembled");var definition=json.read(p.text(r,"definition_payload"));return Map.of("definition",definition,"reference",Map.of("assetId",assetId,"version",version,"kind",p.text(a,"kind"),"definitionId",definition.get("id"),"digest",p.text(r,"definition_digest"),"dependencyDigest",required(json.read(p.text(r,"source_payload")),"dependencyDigest")),"executionBinding","Explicitly embed definition and assetReferences into a new DomainPackage version; existing packages are not modified");}

    public List<Map<String,Object>> usage(Identity who,String assetId){asset(who,assetId);var output=new ArrayList<Map<String,Object>>();for(var pkgRow:p.db.queryForList("SELECT package_id,version,payload,digest,status FROM domain_packages WHERE tenant_id=?",who.tenantId())){String packageId=p.text(pkgRow,"package_id");try{governance.check(who,"package.read",packageId,null);}catch(ApiException e){if(e.status==403)continue;throw e;}var pkg=json.read(p.text(pkgRow,"payload"));for(var reference:Json.list(pkg.get("assetReferences")))if(str(reference,"assetId").equals(assetId)){long runCount=p.db.queryForObject("SELECT COUNT(*) FROM agent_runs WHERE tenant_id=? AND package_id=? AND package_version=?",Long.class,who.tenantId(),packageId,p.text(pkgRow,"version"));output.add(Map.of("packageId",packageId,"packageVersion",p.text(pkgRow,"version"),"packageDigest",p.text(pkgRow,"digest"),"packageStatus",p.text(pkgRow,"status"),"assetVersion",reference.get("version"),"definitionId",reference.get("definitionId"),"runCount",runCount));}}return output;}
}
