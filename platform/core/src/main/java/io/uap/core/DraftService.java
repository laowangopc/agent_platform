package io.uap.core;

import static io.uap.core.Json.*;
import java.util.*;
import org.springframework.stereotype.Service;

/** A draft is a derived document, never a signature or an external business write. */
@Service
public class DraftService {
 final PlatformService p; final ExecutionAuthorizationService authorization; final Json json;
 public DraftService(PlatformService p,ExecutionAuthorizationService a,Json j){this.p=p;authorization=a;json=j;}
 static void validate(Map<String,Object> pkg){
  var seen=new HashSet<String>();var agents=new HashSet<String>();for(var agent:list(pkg.get("agents")))agents.add(str(agent,"id"));
  var templates=list(pkg.get("draftTemplates"));if(templates.size()>100)throw ApiException.bad("At most 100 draft templates are supported");
  for(var d:templates){
   if(!Set.of("id","version","template","inputSchema","bindings","agentIds").containsAll(d.keySet()))throw ApiException.bad("Unsupported draft template property");
   if(!seen.add(id(required(d,"id"))))throw ApiException.bad("Duplicate draft template id");version(required(d,"version"));
   if(!(d.get("template") instanceof String)||required(d,"template").length()>100000)throw ApiException.bad("Draft template must contain at most 100000 characters");
   var permitted=PlatformService.array(d.get("agentIds"));if(permitted.isEmpty()||permitted.size()>100||new HashSet<>(permitted).size()!=permitted.size()||permitted.stream().anyMatch(a->!(a instanceof String)||!agents.contains(a)))throw ApiException.bad("Draft template requires an explicit known Agent whitelist");
   if(!(d.get("inputSchema") instanceof Map<?,?>)||!str(map(d.get("inputSchema")),"type").equals("object"))throw ApiException.bad("Draft inputSchema must describe an object");
   if(!(d.get("bindings") instanceof Map<?,?>)||map(d.get("bindings")).isEmpty()||map(d.get("bindings")).size()>100)throw ApiException.bad("Draft requires 1..100 field bindings");
   var properties=map(map(d.get("inputSchema")).get("properties"));
   if(!properties.keySet().equals(map(d.get("bindings")).keySet()))throw ApiException.bad("Every draft input must bind exactly one snapshot field");
   if(!properties.keySet().containsAll(PlatformService.array(map(d.get("inputSchema")).get("required"))))throw ApiException.bad("Every required draft input must bind a snapshot field");
   for(var entry:map(d.get("bindings")).entrySet()){
    id(entry.getKey());if(Set.of("data","context","result","self","loop","super","cycler","joiner","namespace","range","dict","lipsum").contains(entry.getKey()))throw ApiException.bad("Draft input uses a reserved rendering name");if(!(entry.getValue() instanceof Map<?,?>))throw ApiException.bad("Draft binding must be an object");var b=map(entry.getValue());
    if(!Set.of("objectType","objectId","objectIdInput","field").containsAll(b.keySet())||b.containsKey("objectId")==b.containsKey("objectIdInput"))throw ApiException.bad("Draft binding requires exactly one fixed object id or persisted input id selector");
    String type=id(required(b,"objectType")),field=id(required(b,"field"));var object=list(pkg.get("objectTypes")).stream().filter(t->str(t,"id").equals(type)).findFirst().orElseThrow(()->ApiException.bad("Draft references an unknown object type"));
    if(list(object.get("fields")).stream().noneMatch(f->str(f,"name").equals(field)))throw ApiException.bad("Draft references an unknown top-level field");
    id(required(b,b.containsKey("objectId")?"objectId":"objectIdInput"));
    if(b.containsKey("objectIdInput")&&!required(b,"objectIdInput").matches("[A-Za-z0-9][A-Za-z0-9_-]{0,119}"))throw ApiException.bad("Draft id selector must be a simple top-level input key");
   }
  }
 }
 public Map<String,Object> binding(String run,Map<String,Object> body){
  if(!Set.of("tenantId","subject","templateId","templateVersion","agentId","workflowInvocationId").containsAll(body.keySet()))throw ApiException.bad("Draft input cannot supply template text, data or execution identity overrides");
  var decision=authorization.authorize(run,new LinkedHashMap<>(Map.of("tenantId",required(body,"tenantId"),"subject",required(body,"subject"),"capabilityId","document.draft","effect","read","arguments",Map.of("templateId",required(body,"templateId"),"templateVersion",required(body,"templateVersion")))));
  if(!Boolean.TRUE.equals(decision.get("allowed")))throw new ApiException(403,"DRAFT_AUTHORIZATION_DENIED","Current execution cannot generate this draft");
  var row=p.one("SELECT * FROM agent_runs WHERE id=? AND tenant_id=?",run,body.get("tenantId"));var request=p.runRequest(row);var who=authorization.owner(row,request);var effective=p.governance.effective(who);
  var packageRow=p.packageRow(who,p.text(row,"package_id"),p.text(row,"package_version"));
  if(!(p.text(packageRow,"status").equals("PUBLISHED")||p.candidateRequest(who,request,p.text(row,"package_id"),p.text(row,"package_version")))||!json.hash(p.text(packageRow,"payload")).equals(p.text(packageRow,"digest")))throw ApiException.conflict("Immutable package integrity changed");
  var pkg=json.read(p.text(packageRow,"payload"));String agent=required(body,"agentId");
  var selectedAgent=list(pkg.get("agents")).stream().filter(a->str(a,"id").equals(agent)).findFirst().orElseThrow(()->new ApiException(403,"DRAFT_AGENT_DENIED","Draft Agent is absent from the package release"));
  if(list(pkg.get("skills")).stream().noneMatch(s->PlatformService.array(selectedAgent.get("skillIds")).contains(str(s,"id"))&&PlatformService.array(s.get("toolIds")).contains("document.draft")))throw new ApiException(403,"DRAFT_CAPABILITY_DENIED","This Agent is not granted the document drafting capability");
  if(str(request,"kind").equals("workflow")){
   var wf=list(pkg.get("workflows")).stream().filter(w->str(w,"id").equals(str(request,"workflowId"))).findFirst().orElseThrow(ApiException::missing);
   var parts=str(body,"workflowInvocationId").split(":");String node=parts.length>=3?parts[parts.length-2]:"";
   if(list(wf.get("nodes")).stream().noneMatch(n->str(n,"id").equals(node)&&str(n,"type").equals("agent")&&str(n,"agentId").equals(agent)))throw new ApiException(403,"DRAFT_AGENT_DENIED","Draft Agent is outside the persisted workflow invocation");
  }else if(!str(request,"agentId").equals(agent))throw new ApiException(403,"DRAFT_AGENT_DENIED","Draft Agent differs from the persisted run");
  var template=list(pkg.get("draftTemplates")).stream().filter(d->str(d,"id").equals(required(body,"templateId"))&&str(d,"version").equals(required(body,"templateVersion"))).findFirst().orElseThrow(()->new ApiException(403,"DRAFT_TEMPLATE_DENIED","Template is absent from this immutable package release"));
  if(!PlatformService.array(template.get("agentIds")).contains(agent))throw new ApiException(403,"DRAFT_TEMPLATE_DENIED","This Agent is not granted the requested draft template");
  var snap=p.snapshot(who,p.text(row,"snapshot_id"));if(!str(snap,"status").equals("READY"))throw ApiException.conflict("Draft requires a READY immutable snapshot");
  if(!p.text(packageRow,"digest").equals(str(snap,"packageDigest")))throw ApiException.conflict("Draft snapshot belongs to another package definition");
  var snapshotRow=p.one("SELECT * FROM data_snapshots WHERE tenant_id=? AND id=?",who.tenantId(),snap.get("id"));var snapshotDigestInput=new LinkedHashMap<String,Object>();
  snapshotDigestInput.put("packageDigest",snap.get("packageDigest"));snapshotDigestInput.put("objects",snap.get("objects"));snapshotDigestInput.put("turtle",p.text(snapshotRow,"turtle"));
  if(snap.containsKey("sourceOwnership")){snapshotDigestInput.put("sourceSyncs",snap.get("sourceSyncs"));snapshotDigestInput.put("sourceOwnership",snap.get("sourceOwnership"));}
  for(String key:List.of("numericEncoding","purpose","assemblyId","sourceMode","sources","datasetTrig","objectTurtle","resolvedOntologyManifest","validationProfile","queries","asOf","shapes","sourceDocuments","validationPlan","aboxManifest"))if(snap.containsKey(key))snapshotDigestInput.put(key,snap.get(key));
  if(!json.hash(json.write(snapshotDigestInput)).equals(p.text(snapshotRow,"digest"))||!str(snap,"digest").equals(p.text(snapshotRow,"digest")))throw ApiException.conflict("Immutable draft snapshot integrity changed");
  var values=new LinkedHashMap<String,Object>();var missing=new ArrayList<String>();var citations=new ArrayList<Map<String,Object>>();
  for(var entry:map(template.get("bindings")).entrySet()){
   var b=map(entry.getValue());String type=str(b,"objectType"),field=str(b,"field");var definition=p.findType(pkg,type);var declared=list(definition.get("fields")).stream().filter(f->str(f,"name").equals(field)).findFirst().orElseThrow(ApiException::missing);
   if(!ObjectPolicies.canRead(effective,definition)||!ObjectPolicies.roles(effective,declared,"readRoles"))throw new ApiException(403,"DRAFT_FIELD_DENIED","Current identity cannot read a bound draft field");
   Object selected=b.containsKey("objectId")?b.get("objectId"):map(request.get("inputs")).get(str(b,"objectIdInput"));String oid=selected instanceof String?selected.toString():"";
   var object=list(snap.get("objects")).stream().filter(o->str(o,"type").equals(type)&&str(o,"id").equals(oid)).findFirst().orElse(Map.of());Object value=map(object.get("values")).get(field);
   if(value==null||value instanceof String text&&text.isBlank()){missing.add(entry.getKey());continue;}
   values.put(entry.getKey(),value);citations.add(Map.of("input",entry.getKey(),"objectType",type,"objectId",oid,"field",field,"revision",object.get("revision"),"snapshotId",snap.get("id")));
  }
  String templateJson=json.write(template),inputJson=json.write(values);var binding=new LinkedHashMap<String,Object>();
  binding.put("templateCanonicalJson",templateJson);binding.put("templateDigest",json.hash(templateJson));binding.put("inputCanonicalJson",inputJson);binding.put("inputDigest",json.hash(inputJson));binding.put("missingFields",missing);binding.put("citations",citations);
  binding.put("runId",run);binding.put("packageId",p.text(row,"package_id"));binding.put("packageVersion",p.text(row,"package_version"));binding.put("snapshotId",snap.get("id"));binding.put("snapshotDigest",snap.get("digest"));binding.put("sourceMode",SourceProvenance.mode(snap.get("sourceMode")));
  String canonical=json.write(binding);return Map.of("bindingJson",canonical,"bindingDigest",json.hash(canonical));
 }
}
