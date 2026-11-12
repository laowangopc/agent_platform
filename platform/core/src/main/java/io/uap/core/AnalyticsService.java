package io.uap.core;

import static io.uap.core.Json.*;
import static io.uap.core.AnalyticsQueryEngine.*;
import java.util.*;
import org.springframework.stereotype.Service;
import org.springframework.dao.DuplicateKeyException;

/** User-owned query cards and immutable published metric definitions. Results are never shared or cached. */
@Service
public class AnalyticsService {
 final PlatformService p;
 static final Set<String> METRIC_KEYS=Set.of("id","version","name","description","packageId","packageVersion","objectType","aggregation","field","allowedDimensions","source");
 static final Set<String> CARD_KEYS=Set.of("id","name","description","visibility","query","parameterDefinitions");
 record Context(Identity who,Map<String,Object> snapshot,Map<String,Object> pkg,Model model,String authorizationDigest){}
 record Prepared(Context context,Map<String,Object> normalized,Plan plan,List<Map<String,Object>> metrics){}
 public AnalyticsService(PlatformService p){this.p=p;}

 Identity current(Identity who){p.governance.check(who,"analytics.read",null,null);return p.governance.effective(who);}
 void manage(Identity who,String pkg){current(who).require("BUILDER");p.governance.check(who,"analytics.manage",pkg,null);p.governance.check(who,"package.manage",pkg,null);}
 Model model(Identity who,Map<String,Object> pkg,List<Map<String,Object>> objects){
  var effective=current(who);String packageId=required(pkg,"id");
  return new Model(pkg,objects,type->{p.governance.check(who,"data.read",packageId,type);if(!ObjectPolicies.canRead(effective,p.findType(pkg,type)))throw new ApiException(403,"ANALYTICS_OBJECT_DENIED","The selected object type is not readable");},field->ObjectPolicies.roles(effective,field,"readRoles"));
 }
 Context context(Identity who,String snapshotId){
  var effective=current(who);var stored=p.one("SELECT * FROM data_snapshots WHERE tenant_id=? AND id=?",who.tenantId(),snapshotId);var snap=p.readSnapshotData(p.text(stored,"payload"));if(!p.text(stored,"status").equals("READY"))throw ApiException.conflict("Select a ready snapshot");
  if(!snapshotId.equals(str(snap,"id"))||!p.text(stored,"package_id").equals(str(snap,"packageId"))||!p.text(stored,"package_version").equals(str(snap,"version")))throw ApiException.conflict("Snapshot identity binding has changed");
  if(str(snap,"purpose").equals("CANDIDATE_EVALUATION"))throw ApiException.conflict("Candidate evaluation snapshots are not analytics inputs");
  String packageId=required(snap,"packageId"),version=required(snap,"version");p.governance.check(who,"snapshot.read",packageId,null);p.governance.check(who,"analytics.query",packageId,null);p.requirePublished(who,packageId,version);var row=p.packageRow(who,packageId,version);
  if(!p.text(row,"digest").equals(str(snap,"packageDigest")))throw ApiException.conflict("Snapshot package binding has changed");
  var digestInput=new LinkedHashMap<String,Object>();digestInput.put("packageDigest",snap.get("packageDigest"));digestInput.put("objects",snap.get("objects"));digestInput.put("turtle",p.text(stored,"turtle"));
  if(snap.containsKey("sourceOwnership")){digestInput.put("sourceSyncs",snap.get("sourceSyncs"));digestInput.put("sourceOwnership",snap.get("sourceOwnership"));}
  for(String key:List.of("numericEncoding","purpose","assemblyId","sourceMode","sources","datasetTrig","objectTurtle","resolvedOntologyManifest","validationProfile","queries","asOf","shapes","sourceDocuments","validationPlan","aboxManifest"))if(snap.containsKey(key))digestInput.put(key,snap.get(key));
  if(!p.text(stored,"digest").equals(str(snap,"digest"))||!p.json.hash(p.json.write(digestInput)).equals(str(snap,"digest")))throw ApiException.conflict("Snapshot input integrity check failed");
  var pkg=p.rawPackage(who,packageId,version);var objects=list(snap.get("objects"));if(objects.size()>MAX_OBJECTS)throw limit("Snapshot exceeds the analytics object limit; use a smaller scoped snapshot");
  // Unlike the full-graph endpoint, analytics projects the archived snapshot through today's grants.
  // Never look up relations in the unprojected snapshot or return its original counts/provenance.
  var scoped=p.governance.scope(who,packageId,objects).stream().filter(o->ObjectPolicies.canRead(effective,p.findType(pkg,str(o,"type")))).map(o->ObjectPolicies.visible(effective,p.findType(pkg,str(o,"type")),o)).toList();
  var policy=p.governance.check(who,"data.read",packageId,null);String authorization=p.json.hash(p.json.write(Map.of("objects",scoped,"roles",effective.roles().stream().sorted().toList(),"policyRevision",policy.get("revision"))));
  return new Context(who,snap,pkg,model(who,pkg,scoped),authorization);
 }
 String bounded(Map<String,Object> input,String key,int max,boolean mandatory){Object value=input.get(key);if(value!=null&&!(value instanceof String))throw ApiException.bad(key+" must be text");String text=Objects.toString(value,"").trim();if(text.length()>max||mandatory&&text.isBlank())throw ApiException.bad("Invalid "+key);return text;}
 long expected(Map<String,Object> input){return PlatformService.revision(input.get("expectedRevision"));}

 /** The most recent 100 accessible analytics inputs, without unprojected object counts. */
 public List<Map<String,Object>> snapshots(Identity who){
  current(who);var out=new ArrayList<Map<String,Object>>();String cursorTime=null,cursorId=null;
  while(out.size()<100){
   var args=new ArrayList<Object>();args.add(who.tenantId());String after="";if(cursorTime!=null){after=" AND (created_at<? OR (created_at=? AND id<?))";args.add(cursorTime);args.add(cursorTime);args.add(cursorId);}
   var rows=p.db.queryForList("SELECT id,created_at FROM data_snapshots WHERE tenant_id=? AND status='READY'"+after+" ORDER BY created_at DESC,id DESC LIMIT 32",args.toArray());if(rows.isEmpty())break;
   for(var row:rows){cursorTime=p.text(row,"created_at");cursorId=p.text(row,"id");try{var ctx=context(who,cursorId);boolean readable=false;for(String type:ctx.model.definitions.keySet())try{ctx.model.definition(type);readable=true;break;}catch(ApiException e){if(e.status!=403)throw e;}if(!readable)continue;
     var summary=new LinkedHashMap<String,Object>();for(String key:List.of("id","packageId","version","packageDigest","digest","createdAt","sourceMode"))if(ctx.snapshot.containsKey(key))summary.put(key,ctx.snapshot.get(key));summary.put("status","READY");summary.put("scope","current-grants-intersection");out.add(summary);if(out.size()==100)break;
    }catch(ApiException e){if(!Set.of(403,404,409,422).contains(e.status))throw e;}
   }
  }return out;
 }

 public Map<String,Object> catalog(Identity who,String snapshotId){
  var ctx=context(who,snapshotId);var types=new ArrayList<Map<String,Object>>();
  for(var definition:list(ctx.pkg.get("objectTypes"))){String type=str(definition,"id");try{ctx.model.definition(type);}catch(ApiException e){if(e.status==403)continue;throw e;}
   var fields=new ArrayList<Map<String,Object>>();fields.add(Map.of("name","$id","label","记录编号","type","string"));
   for(var field:list(definition.get("fields"))){if(!ctx.model.readableField.test(field))continue;String target=str(field,"refType");if(!target.isBlank())try{ctx.model.definition(target);}catch(ApiException e){if(e.status==403)continue;throw e;}
    var f=new LinkedHashMap<String,Object>();f.put("name",str(field,"name").replace(".","\\."));f.put("sourceName",str(field,"name"));f.put("label",Objects.toString(field.getOrDefault("label",field.get("name"))));f.put("type",Objects.toString(field.getOrDefault("type","string")));if(!target.isBlank())f.put("refType",target);fields.add(f);
   }
   types.add(Map.of("id",type,"name",Objects.toString(definition.getOrDefault("name",type)),"fields",fields));
  }
  var snapshot=new LinkedHashMap<String,Object>();for(String key:List.of("id","packageId","version","packageDigest","digest","createdAt","sourceMode"))if(ctx.snapshot.containsKey(key))snapshot.put(key,ctx.snapshot.get(key));
  var metrics=metrics(who,str(ctx.snapshot,"packageId"),str(ctx.snapshot,"version")).stream().filter(m->str(m,"status").equals("PUBLISHED")).toList();
  return Map.of("snapshot",snapshot,"objectTypes",types,"metrics",metrics,"operators",FILTERS.stream().sorted().toList(),"limits",Map.of("relationshipHops",3,"resultRows",1000,"sourceRows",MAX_SOURCE_ROWS,"snapshotObjects",MAX_OBJECTS));
 }
 Map<String,Object> metricDefinition(Identity who,Map<String,Object> input,boolean publishing){
  keys(input,METRIC_KEYS);String metricId=id(required(input,"id")),version=version(required(input,"version")),packageId=id(required(input,"packageId")),packageVersion=version(required(input,"packageVersion"));if(version.length()>40||packageVersion.length()>40)throw ApiException.bad("Version exceeds the supported length");
  p.requirePublished(who,packageId,packageVersion);var pkg=p.rawPackage(who,packageId,packageVersion);var model=model(who,pkg,List.of());String type=id(required(input,"objectType"));model.definition(type);String aggregation=required(input,"aggregation");if(!OPERATIONS.contains(aggregation))throw ApiException.bad("Unsupported metric aggregation");String field=str(input,"field");
  if(!field.isBlank()){var path=model.path(type,field);if(Set.of("sum","avg").contains(aggregation)&&!Set.of("number","integer").contains(path.type()))throw ApiException.bad("Metric requires a numeric field");}else if(!aggregation.equals("count"))throw ApiException.bad("Metric aggregation requires a field");
  var dimensions=strings(input.get("allowedDimensions"),20,"allowedDimensions");for(String dimension:dimensions)model.path(type,dimension);
  var result=new LinkedHashMap<String,Object>();result.put("id",metricId);result.put("version",version);result.put("name",bounded(input,"name",200,true));result.put("description",bounded(input,"description",4000,false));result.put("packageId",packageId);result.put("packageVersion",packageVersion);result.put("objectType",type);result.put("aggregation",aggregation);if(!field.isBlank())result.put("field",field);result.put("allowedDimensions",dimensions);result.put("source",bounded(input,"source",2000,publishing));
  return result;
 }
 Map<String,Object> metricRow(Identity who,String id,String version){current(who);return p.one("SELECT * FROM analytics_metrics WHERE tenant_id=? AND metric_id=? AND metric_version=?",who.tenantId(),Json.id(id),Json.version(version));}
 Map<String,Object> metricView(Identity who,Map<String,Object> row){
  var definition=p.json.read(p.text(row,"payload"));if(!p.text(row,"status").equals("PUBLISHED"))current(who).require("BUILDER");metricDefinition(who,definition,p.text(row,"status").equals("PUBLISHED"));
  var out=new LinkedHashMap<>(definition);out.put("status",p.text(row,"status"));out.put("digest",p.text(row,"digest"));out.put("revision",PlatformService.col(row,"revision"));out.put("owner",p.text(row,"owner_subject"));out.put("createdAt",p.text(row,"created_at"));out.put("updatedAt",p.text(row,"updated_at"));return out;
 }
 public Map<String,Object> metric(Identity who,String id,String version){return metricView(who,metricRow(who,id,version));}
 public List<Map<String,Object>> metrics(Identity who,String packageId,String version){
  current(who);var args=new ArrayList<Object>();args.add(who.tenantId());String sql="SELECT * FROM analytics_metrics WHERE tenant_id=?";if(packageId!=null&&!packageId.isBlank()){sql+=" AND package_id=?";args.add(Json.id(packageId));}if(version!=null&&!version.isBlank()){sql+=" AND package_version=?";args.add(Json.version(version));}sql+=" ORDER BY updated_at DESC,metric_id,metric_version LIMIT 501";var rows=p.db.queryForList(sql,args.toArray());if(rows.size()>500)throw limit("Too many metric versions; select a package");
  var out=new ArrayList<Map<String,Object>>();for(var row:rows)try{out.add(metricView(who,row));}catch(ApiException e){if(e.status!=403&&e.status!=404)throw e;}return out;
 }
 public Map<String,Object> createMetric(Identity who,Map<String,Object> input){
  var definition=metricDefinition(who,input,false);manage(who,str(definition,"packageId"));String id=str(definition,"id"),version=str(definition,"version"),payload=p.json.write(definition),digest=p.json.hash(payload),now=PlatformService.now();
  return p.tx.execute(tx->{try{p.db.update("INSERT INTO analytics_metrics(tenant_id,metric_id,metric_version,package_id,package_version,owner_subject,status,payload,digest,revision,created_at,updated_at) VALUES (?,?,?,?,?,?,'DRAFT',?,?,1,?,?)",who.tenantId(),id,version,str(definition,"packageId"),str(definition,"packageVersion"),who.subject(),payload,digest,now,now);}catch(DuplicateKeyException e){throw ApiException.conflict("Metric version already exists; choose a new version");}p.audit(who,"ANALYTICS_METRIC_CREATED",id+"@"+version,Map.of("digest",digest));return metric(who,id,version);});
 }
 public Map<String,Object> updateMetric(Identity who,String id,String version,Map<String,Object> input){
  keys(input,Set.of("expectedRevision","definition"));var row=metricRow(who,id,version);var before=p.json.read(p.text(row,"payload"));manage(who,str(before,"packageId"));var definition=metricDefinition(who,object(input.get("definition"),"definition"),false);
  if(!id.equals(str(definition,"id"))||!version.equals(str(definition,"version"))||!str(before,"packageId").equals(str(definition,"packageId"))||!str(before,"packageVersion").equals(str(definition,"packageVersion")))throw ApiException.bad("Metric identity and package binding cannot change");String payload=p.json.write(definition);
  return p.tx.execute(tx->{if(p.db.update("UPDATE analytics_metrics SET payload=?,digest=?,revision=revision+1,updated_at=? WHERE tenant_id=? AND metric_id=? AND metric_version=? AND status='DRAFT' AND revision=?",payload,p.json.hash(payload),PlatformService.now(),who.tenantId(),id,version,expected(input))!=1)throw ApiException.conflict("Metric changed or is already published; reload it");p.audit(who,"ANALYTICS_METRIC_UPDATED",id+"@"+version,Map.of("digest",p.json.hash(payload)));return metric(who,id,version);});
 }
 public Map<String,Object> publishMetric(Identity who,String id,String version,Map<String,Object> input){
  keys(input,Set.of("expectedRevision"));var row=metricRow(who,id,version);var definition=metricDefinition(who,p.json.read(p.text(row,"payload")),true);manage(who,str(definition,"packageId"));
  return p.tx.execute(tx->{if(p.db.update("UPDATE analytics_metrics SET status='PUBLISHED',revision=revision+1,updated_at=? WHERE tenant_id=? AND metric_id=? AND metric_version=? AND status='DRAFT' AND revision=? AND digest=?",PlatformService.now(),who.tenantId(),id,version,expected(input),p.text(row,"digest"))!=1)throw ApiException.conflict("Metric changed or is already published; reload it");p.audit(who,"ANALYTICS_METRIC_PUBLISHED",id+"@"+version,Map.of("digest",p.text(row,"digest"),"packageDigest",p.text(p.packageRow(who,str(definition,"packageId"),str(definition,"packageVersion")),"digest")));return metric(who,id,version);});
 }

 Prepared prepare(Identity who,Map<String,Object> original,boolean unbound){
  keys(original,QUERY_KEYS);var ctx=context(who,required(original,"snapshotId"));var query=new LinkedHashMap<>(original);var aggregateList=new ArrayList<>(objects(original.get("aggregates"),20,"aggregates"));var bindings=new ArrayList<Map<String,Object>>();var seen=new HashSet<String>();
  for(var ref:objects(original.get("metricRefs"),10,"metricRefs")){
   keys(ref,Set.of("id","version"));String id=required(ref,"id"),version=required(ref,"version");if(!seen.add(id+"@"+version))throw ApiException.bad("Duplicate metric reference");var metric=metric(who,id,version);
   if(!str(metric,"status").equals("PUBLISHED"))throw ApiException.conflict("Queries require a published metric version");
   if(!str(metric,"packageId").equals(str(ctx.snapshot,"packageId"))||!str(metric,"packageVersion").equals(str(ctx.snapshot,"version"))||!str(metric,"objectType").equals(str(original,"objectType")))throw ApiException.bad("Metric and query must share the package version and object type");
   var dimensions=strings(original.get("groupBy"),5,"groupBy");if(!strings(metric.get("allowedDimensions"),20,"allowedDimensions").containsAll(dimensions))throw ApiException.bad("This metric does not allow a selected dimension");
   var aggregate=new LinkedHashMap<String,Object>();aggregate.put("alias","metric:"+id+"@"+version);aggregate.put("operation",str(metric,"aggregation"));aggregate.put("label",str(metric,"name"));if(metric.containsKey("field"))aggregate.put("field",metric.get("field"));aggregateList.add(aggregate);bindings.add(Map.of("id",id,"version",version,"digest",str(metric,"digest")));
  }
  query.put("aggregates",aggregateList);query.remove("metricRefs");var plan=compile(ctx.model,query,unbound);return new Prepared(ctx,query,plan,List.copyOf(bindings));
 }
 public Map<String,Object> query(Identity who,Map<String,Object> input){return execute(who,input,"",0);}
 Map<String,Object> execute(Identity who,Map<String,Object> input,String cardId,long cardRevision){
  long started=System.nanoTime();var prepared=prepare(who,input,false);var out=AnalyticsQueryEngine.execute(prepared.context.model,prepared.plan);var snapshot=prepared.context.snapshot;var bindings=new LinkedHashMap<String,Object>();for(String key:List.of("packageId","packageDigest"))bindings.put(key,snapshot.get(key));bindings.put("packageVersion",snapshot.get("version"));bindings.put("snapshotId",snapshot.get("id"));bindings.put("snapshotDigest",snapshot.get("digest"));bindings.put("metrics",prepared.metrics);if(!cardId.isBlank()){bindings.put("cardId",cardId);bindings.put("cardRevision",cardRevision);}
  // JSON clients commonly parse numbers as binary doubles. Preserve exact decimal cells as text.
  for(var row:list(out.get("rows")))row.replaceAll((key,value)->value instanceof Number?decimal(value).toPlainString():value);
  var displayedPlan=new LinkedHashMap<>(prepared.normalized);displayedPlan.put("calculationPolicy",Map.of("numericEncoding","exact-decimal-string-v1","sumMinMax","exact","averageRounding","DECIMAL128_34_SIGNIFICANT_DIGITS","nullInputs","excluded; empty sum/avg/min/max stays unknown"));
  bindings.put("authorizationDigest",prepared.context.authorizationDigest);out.put("numericEncoding","exact-decimal-string-v1");out.put("averageRounding","DECIMAL128_34_SIGNIFICANT_DIGITS");out.put("scope","current-grants-intersection");out.put("bindings",bindings);out.put("plan",displayedPlan);out.put("queryDigest",p.json.hash(p.json.write(input)));long latency=(System.nanoTime()-started)/1000000;out.put("durationMs",latency);
  // Recheck current grants after computation; revocation during an expensive query fails closed.
  if(!prepared.context.authorizationDigest.equals(context(who,str(snapshot,"id")).authorizationDigest))throw new ApiException(403,"ANALYTICS_SCOPE_CHANGED","Access changed while the query was running; run it again");for(var metric:prepared.metrics)metric(who,str(metric,"id"),str(metric,"version"));
  var auditDetails=new LinkedHashMap<>(bindings);auditDetails.put("queryDigest",out.get("queryDigest"));auditDetails.put("rowCount",out.get("rowCount"));auditDetails.put("totalRows",out.get("totalRows"));auditDetails.put("durationMs",latency);auditDetails.put("cardId",cardId);
  p.audit(who,"ANALYTICS_QUERY_EXECUTED",str(snapshot,"id"),auditDetails);return out;
 }

 /** A query audit is count-bearing data. Only its original actor under the same
  * current projection can read it; pre-binding historical events fail closed. */
 boolean auditQueryVisible(Identity who,String snapshotId,Map<String,Object> details){
  String expected=str(details,"authorizationDigest");if(!expected.matches("[a-f0-9]{64}")||!snapshotId.equals(str(details,"snapshotId")))return false;
  var ctx=context(who,snapshotId);if(!ctx.authorizationDigest.equals(expected)||!str(ctx.snapshot,"digest").equals(str(details,"snapshotDigest"))||!str(ctx.snapshot,"packageId").equals(str(details,"packageId"))||!str(ctx.snapshot,"version").equals(str(details,"packageVersion"))||!str(ctx.snapshot,"packageDigest").equals(str(details,"packageDigest")))return false;
  for(var reference:objects(details.get("metrics"),10,"metrics")){var metric=metric(who,required(reference,"id"),required(reference,"version"));if(!str(metric,"status").equals("PUBLISHED")||!str(metric,"digest").equals(str(reference,"digest")))return false;}
  return true;
 }

 List<Map<String,Object>> parameters(Object raw){
  var definitions=objects(raw,20,"parameterDefinitions");var names=new HashSet<String>();var out=new ArrayList<Map<String,Object>>();
  for(var item:definitions){keys(item,Set.of("name","type","required","defaultValue"));String name=id(required(item,"name")),type=required(item,"type");if(!names.add(name)||!Set.of("string","number","integer","boolean","date").contains(type))throw ApiException.bad("Invalid parameter definition");if(item.containsKey("required")&&!(item.get("required") instanceof Boolean))throw ApiException.bad("Parameter required must be boolean");var result=new LinkedHashMap<>(item);result.put("required",Boolean.TRUE.equals(item.get("required")));if(item.containsKey("defaultValue")){Object value=filterScalar(item.get("defaultValue"),type);result.put("defaultValue",value instanceof java.math.BigDecimal decimal?decimal.toPlainString():value);}out.add(result);}return out;
 }
 Map<String,Object> parameterValues(List<Map<String,Object>> definitions,Map<String,Object> supplied,boolean permitMissing){
  var result=new LinkedHashMap<String,Object>();var names=new HashSet<String>();for(var definition:definitions){String name=str(definition,"name");names.add(name);Object value=supplied.containsKey(name)?supplied.get(name):definition.get("defaultValue");boolean present=supplied.containsKey(name)||definition.containsKey("defaultValue");if(!present){if(!permitMissing&&Boolean.TRUE.equals(definition.get("required")))throw ApiException.bad("A required card parameter is missing");if(permitMissing)continue;value=null;}
   if(Boolean.TRUE.equals(definition.get("required"))&&value==null&&!permitMissing)throw ApiException.bad("A required card parameter is missing");result.put(name,filterScalar(value,str(definition,"type")));
  }if(!names.containsAll(supplied.keySet()))throw ApiException.bad("Unknown card parameter");return result;
 }
 Map<String,Object> cardDefinition(Identity who,Map<String,Object> input){
  keys(input,CARD_KEYS);String visibility=Objects.toString(input.getOrDefault("visibility","PRIVATE"));if(!Set.of("PRIVATE","TENANT").contains(visibility))throw ApiException.bad("Invalid card visibility");if(visibility.equals("TENANT"))current(who).require("BUILDER");var definitions=parameters(input.get("parameterDefinitions"));var query=new LinkedHashMap<>(object(input.get("query"),"query"));if(query.containsKey("parameters"))throw ApiException.bad("Store card defaults in parameter definitions");var declared=new HashSet<String>();for(var definition:definitions)declared.add(str(definition,"name"));var used=new HashSet<String>();for(var filter:objects(query.get("filters"),20,"filters"))if(filter.containsKey("parameter"))used.add(required(filter,"parameter"));if(!declared.equals(used))throw ApiException.bad("Every card parameter must match a query parameter");
  var checked=new LinkedHashMap<>(query);checked.put("parameters",parameterValues(definitions,Map.of(),true));var prepared=prepare(who,checked,true);
  for(var filter:objects(query.get("filters"),20,"filters"))if(filter.containsKey("parameter")){
   if(str(filter,"op").equals("in"))throw ApiException.bad("Card IN filters require literal values, not scalar parameters");String name=required(filter,"parameter");String declaredType=str(definitions.stream().filter(d->str(d,"name").equals(name)).findFirst().orElseThrow(),"type");String fieldType=prepared.context.model.path(str(query,"objectType"),required(filter,"field")).type();
   if(!declaredType.equals(fieldType)&&!(Set.of("number","integer").contains(declaredType)&&Set.of("number","integer").contains(fieldType)))throw ApiException.bad("Card parameter type does not match its field");
  }
  var result=new LinkedHashMap<String,Object>();if(input.containsKey("id"))result.put("id",id(required(input,"id")));result.put("name",bounded(input,"name",200,true));result.put("description",bounded(input,"description",4000,false));result.put("visibility",visibility);result.put("query",query);result.put("parameterDefinitions",definitions);return result;
 }
 Map<String,Object> cardRow(Identity who,String id){current(who);var row=p.one("SELECT * FROM analytics_cards WHERE tenant_id=? AND id=?",who.tenantId(),Json.id(id));if(!p.text(row,"owner_subject").equals(who.subject())&&!p.text(row,"visibility").equals("TENANT"))throw ApiException.missing();return row;}
 Map<String,Object> cardView(Identity who,Map<String,Object> row){
  var definition=p.json.readData(p.text(row,"payload"));var query=new LinkedHashMap<>(object(definition.get("query"),"query"));query.put("parameters",parameterValues(parameters(definition.get("parameterDefinitions")),Map.of(),true));prepare(who,query,true);
  var out=new LinkedHashMap<>(definition);out.put("id",p.text(row,"id"));out.put("owner",p.text(row,"owner_subject"));out.put("canEdit",p.text(row,"owner_subject").equals(who.subject()));out.put("revision",PlatformService.col(row,"revision"));out.put("digest",p.text(row,"digest"));out.put("createdAt",p.text(row,"created_at"));out.put("updatedAt",p.text(row,"updated_at"));return out;
 }
 public Map<String,Object> card(Identity who,String id){return cardView(who,cardRow(who,id));}
 public List<Map<String,Object>> cards(Identity who){
  current(who);var rows=p.db.queryForList("SELECT * FROM analytics_cards WHERE tenant_id=? AND (owner_subject=? OR visibility='TENANT') ORDER BY updated_at DESC,id LIMIT 501",who.tenantId(),who.subject());if(rows.size()>500)throw limit("Too many query cards; archive unused cards");var out=new ArrayList<Map<String,Object>>();for(var row:rows)try{out.add(cardView(who,row));}catch(ApiException e){if(e.status!=403&&e.status!=404)throw e;}return out;
 }
 public Map<String,Object> createCard(Identity who,Map<String,Object> input){
  current(who).require("OPERATOR","BUILDER");p.governance.check(who,"analytics.card.manage",null,null);var definition=cardDefinition(who,input);String id=Objects.toString(definition.getOrDefault("id",PlatformService.uuid()));definition.put("id",id);String payload=p.json.write(definition),digest=p.json.hash(payload),now=PlatformService.now();
  return p.tx.execute(tx->{try{p.db.update("INSERT INTO analytics_cards(tenant_id,id,owner_subject,visibility,payload,digest,revision,created_at,updated_at) VALUES (?,?,?,?,?,?,1,?,?)",who.tenantId(),id,who.subject(),str(definition,"visibility"),payload,digest,now,now);}catch(DuplicateKeyException e){throw ApiException.conflict("Query card already exists");}p.audit(who,"ANALYTICS_CARD_CREATED",id,Map.of("digest",digest,"visibility",str(definition,"visibility")));return card(who,id);});
 }
 public Map<String,Object> updateCard(Identity who,String id,Map<String,Object> input){
  keys(input,Set.of("expectedRevision","definition"));current(who).require("OPERATOR","BUILDER");p.governance.check(who,"analytics.card.manage",null,null);var row=cardRow(who,id);if(!p.text(row,"owner_subject").equals(who.subject()))throw ApiException.missing();var definition=cardDefinition(who,object(input.get("definition"),"definition"));if(definition.containsKey("id")&&!str(definition,"id").equals(id))throw ApiException.bad("Card identifier cannot change");definition.put("id",id);String payload=p.json.write(definition);
  return p.tx.execute(tx->{if(p.db.update("UPDATE analytics_cards SET visibility=?,payload=?,digest=?,revision=revision+1,updated_at=? WHERE tenant_id=? AND id=? AND owner_subject=? AND revision=?",str(definition,"visibility"),payload,p.json.hash(payload),PlatformService.now(),who.tenantId(),id,who.subject(),expected(input))!=1)throw ApiException.conflict("Query card changed; reload it");p.audit(who,"ANALYTICS_CARD_UPDATED",id,Map.of("digest",p.json.hash(payload),"visibility",str(definition,"visibility")));return card(who,id);});
 }
 public Map<String,Object> executeCard(Identity who,String id,Map<String,Object> input){
  keys(input,Set.of("parameters","offset","limit"));var row=cardRow(who,id);var definition=p.json.readData(p.text(row,"payload"));var query=new LinkedHashMap<>(object(definition.get("query"),"query"));query.put("parameters",parameterValues(parameters(definition.get("parameterDefinitions")),input.containsKey("parameters")?object(input.get("parameters"),"parameters"):Map.of(),false));for(String key:List.of("offset","limit"))if(input.containsKey(key))query.put(key,input.get(key));
  var result=execute(who,query,id,((Number)PlatformService.col(row,"revision")).longValue());var current=cardRow(who,id);if(!Objects.equals(PlatformService.col(row,"revision"),PlatformService.col(current,"revision")))throw ApiException.conflict("Query card changed while running; reload it");return result;
 }
}
