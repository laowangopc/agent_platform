package io.uap.core;

import static io.uap.core.Json.*;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.function.Function;
import org.springframework.stereotype.Service;

/** Bounded keyset reads. Authorization precedes emission; hidden rows never enter counts. */
@Service
public class CollectionPageService {
 final PlatformService p;final RunService runs;final AssetService assets;final AuditAccessService audit;final BusinessApplicationService business;
 public CollectionPageService(PlatformService p,RunService r,AssetService a,AuditAccessService audit,BusinessApplicationService b){this.p=p;runs=r;assets=a;this.audit=audit;business=b;}

 public Map<String,Object> page(Identity who,String kind,Map<String,String> query){
  int limit=integer(query.getOrDefault("limit","20"),1,100);
  String search=query.getOrDefault("q","").strip();if(search.length()>200)throw ApiException.bad("Search is limited to 200 characters");
  var args=new ArrayList<Object>();args.add(who.tenantId());
  String table,time="created_at",key="id",where="tenant_id=?",searchSql="",select="*";
  Function<Map<String,Object>,Map<String,Object>> project;
  switch(kind){
   case "packages","business-apps" -> {
    p.governance.check(who,kind.equals("business-apps")?"business.read":"package.read",null,null);
    table="domain_packages";key="package_id || '@' || version";searchSql="package_id || ' ' || name || ' ' || version";
    filter(query,"packageId","package_id",args);if(query.containsKey("packageId"))where+=" AND package_id=?";
    if(kind.equals("business-apps"))where+=" AND status='PUBLISHED'";
    if(kind.equals("business-apps")||Boolean.parseBoolean(query.getOrDefault("latestOnly","false")))where+=" AND NOT EXISTS (SELECT 1 FROM domain_packages newer WHERE newer.tenant_id=domain_packages.tenant_id AND newer.package_id=domain_packages.package_id"+(kind.equals("business-apps")?" AND newer.status='PUBLISHED'":"")+" AND (newer.created_at>domain_packages.created_at OR (newer.created_at=domain_packages.created_at AND newer.version>domain_packages.version)))";
    project=row->{String id=p.text(row,"package_id");p.governance.check(who,"package.read",id,null);if(kind.equals("business-apps")){var value=business.app(who,id);return Boolean.TRUE.equals(value.get("hidden"))?null:value;}var out=p.lower(row);out.put("id",out.remove("package_id"));var definition=p.json.read(p.text(row,"payload"));out.remove("tenant_id");out.remove("payload");out.remove("validation");for(String field:List.of("protocolVersion","packageKind"))if(definition.containsKey(field))out.put(field,definition.get(field));return out;};
   }
   case "runs","business-tasks" -> {
    p.governance.check(who,"run.read",null,null);table="agent_runs";searchSql="id || ' ' || package_id || ' ' || status";
    boolean reviewer=p.governance.effective(who).roles().contains("REVIEWER"),admin=p.governance.effective(who).roles().contains("ADMIN");
    if(!admin&&!reviewer||kind.equals("business-tasks")&&!query.getOrDefault("scope","mine").equals("approvals")){where+=" AND subject_id=?";args.add(who.subject());}
    if(kind.equals("business-tasks")){if(!Set.of("mine","approvals").contains(query.getOrDefault("scope","mine")))throw ApiException.bad("Task scope must be mine or approvals");where+=" AND package_id<>'_platform'";}
    if(kind.equals("business-tasks")&&query.getOrDefault("scope","mine").equals("approvals")){p.governance.effective(who).require("REVIEWER");where+=" AND status='WAITING_APPROVAL'";}
    if(query.getOrDefault("reportsOnly","false").equals("true"))where+=" AND artifact_id IS NOT NULL AND artifact_id<>''";
    if(!Boolean.parseBoolean(query.getOrDefault("includeArchived","false")))where+=" AND NOT EXISTS (SELECT 1 FROM history_archives h WHERE h.tenant_id=agent_runs.tenant_id AND h.category='run' AND h.resource_id=agent_runs.id)";
    if(query.containsKey("packageId")){where+=" AND package_id=?";args.add(query.get("packageId"));}
    if(query.containsKey("status")){where+=" AND status=?";args.add(query.get("status"));}
    project=row->{runs.row(who,p.text(row,"id"));var summary=RunService.listSummary(runs.summaryView(row));if(kind.equals("business-tasks")){var request=p.runRequest(row);if(request.containsKey("_assemblyEvaluation"))return null;var pkg=p.rawPackage(who,p.text(row,"package_id"),p.text(row,"package_version"));summary.put("appName",map(pkg.get("businessApp")).getOrDefault("name",pkg.get("name")));summary.put("title",summary.get("appName"));summary.put("subjectId",p.text(row,"subject_id"));}return summary;};
   }
   case "audit" -> {
    p.governance.effective(who).require("BUILDER","REVIEWER");p.governance.check(who,"audit.read",null,null);
    table="audit_events";searchSql="action_name || ' ' || resource_id || ' ' || subject_id";
    project=row->audit.visible(who,row)?p.lower(row):null;
   }
   case "connections" -> {
    p.governance.check(who,"connection.read",null,null);table="data_connections";time="updated_at";where+=" AND deleted=FALSE";searchSql="id || ' ' || payload";
    if(!p.governance.effective(who).roles().contains("ADMIN")){where+=" AND (scope='shared' OR owner_subject=?)";args.add(who.subject());}
    project=assets::connectionView;
   }
   case "knowledge" -> {
    p.governance.check(who,"knowledge.read",null,null);table="knowledge_documents";where+=" AND (scope='shared' OR owner_subject=?)";args.add(who.subject());searchSql="id || ' ' || payload";
    if(query.containsKey("packageId")){where+=" AND dataset_id=?";args.add(query.get("packageId"));}
    project=row->{p.governance.check(who,"knowledge.read",p.text(row,"dataset_id").equals("default")?null:p.text(row,"dataset_id"),null);return p.json.read(p.text(row,"payload"));};
   }
   case "snapshots" -> {
    p.governance.check(who,"snapshot.read",query.get("packageId"),null);table="data_snapshots";select="id,tenant_id,package_id,package_version,status,digest,created_at";searchSql="id || ' ' || package_id";
    if(query.containsKey("packageId")){where+=" AND package_id=?";args.add(query.get("packageId"));}
    if(query.containsKey("version")){where+=" AND package_version=?";args.add(query.get("version"));}
    project=row->{var detail=p.snapshot(who,p.text(row,"id"));var summary=new LinkedHashMap<String,Object>();for(String name:List.of("id","packageId","version","status","digest","packageDigest","createdAt","objectCount","sourceMode","purpose"))if(detail.containsKey(name))summary.put(name,detail.get(name));return summary;};
   }
   case "objects" -> {
    String pkg=required(query,"packageId"),version=required(query,"version"),type=required(query,"type");
    if(Boolean.parseBoolean(query.getOrDefault("business","false")))business.releasedApplication(who,pkg,version);
    var definition=p.rawPackage(who,pkg,version);var objectType=p.findType(definition,type);var effective=p.governance.effective(who);
    p.governance.check(who,"data.read",pkg,type);if(!ObjectPolicies.canRead(effective,objectType))throw new ApiException(403,"OBJECT_ACCESS_DENIED","Object type is outside the current grant");
    table="business_objects";time="updated_at";key="object_id";where+=" AND package_id=? AND package_version=? AND object_type=? AND deleted=FALSE";args.addAll(List.of(pkg,version,type));searchSql="object_id || ' ' || payload";
    String authored=query.getOrDefault("viewQuery","{}");if(authored.length()>8000)throw ApiException.bad("Object filter exceeds limit");var viewQuery=p.json.readRequestData(authored);
    var policy=p.governance.policy(who);project=row->{var value=p.objectView(row);if(!p.governance.objectAllowed(policy,type,str(value,"id")))return null;value=ObjectPolicies.visible(effective,objectType,value);return !matches(value,viewQuery)||!search.isEmpty()&&!p.json.write(value).toLowerCase(Locale.ROOT).contains(search.toLowerCase(Locale.ROOT))?null:value;};searchSql="";
   }
   default -> throw ApiException.missing();
  }
  if(!search.isEmpty()&&!searchSql.isEmpty()){where+=" AND LOWER("+searchSql+") LIKE ? ESCAPE '!'";args.add("%"+search.toLowerCase(Locale.ROOT).replace("!","!!").replace("%","!%").replace("_","!_")+"%");}
  String signature=p.json.hash(p.json.write(new TreeMap<>(query.entrySet().stream().filter(e->!Set.of("cursor","limit").contains(e.getKey())).collect(java.util.stream.Collectors.toMap(Map.Entry::getKey,Map.Entry::getValue))))+who.tenantId()+":"+who.subject()+":"+kind);
  String[] cursor=decode(query.get("cursor"),signature);var output=new ArrayList<Map<String,Object>>();String next="";boolean more=false;int scanned=0;
  while(output.size()<=limit){
   var values=new ArrayList<>(args);String after="";if(cursor!=null){after=" AND ("+time+"<? OR ("+time+"=? AND ("+key+")<?))";values.addAll(List.of(cursor[0],cursor[0],cursor[1]));}
   int chunk=Math.min(100,limit+1);var rows=p.db.queryForList("SELECT "+select+",("+key+") AS page_key,"+time+" AS page_time FROM "+table+" WHERE "+where+after+" ORDER BY "+time+" DESC,("+key+") DESC LIMIT "+chunk,values.toArray());
   if(rows.isEmpty())break;
   for(var row:rows){scanned++;cursor=new String[]{p.text(row,"page_time"),p.text(row,"page_key")};Map<String,Object> value;
    try{value=project.apply(row);}catch(ApiException e){if(Set.of(403,404).contains(e.status)||e.code.equals("APPLICATION_NOT_DEPLOYED"))continue;throw e;}
    if(value==null)continue;
    if(output.size()==limit){more=true;break;}
    value.remove("page_key");value.remove("page_time");output.add(value);next=encode(cursor,signature);
   }
   if(more||rows.size()<chunk)break;
   if(scanned>=10000){more=true;next=encode(cursor,signature);break;}
  }
  return Map.of("items",output,"limit",limit,"hasMore",more,"nextCursor",more?next:"","pagination","KEYSET","totalKnown",false);
 }
 static void filter(Map<String,String> query,String name,String column,List<Object> args){if(query.containsKey(name))args.add(query.get(name));}
 static String required(Map<String,String> query,String key){String value=query.get(key);if(value==null||value.isBlank())throw ApiException.bad(key+" is required");return value;}
 static int integer(String value,int min,int max){try{int n=Integer.parseInt(value);if(n<min||n>max)throw new NumberFormatException();return n;}catch(NumberFormatException e){throw ApiException.bad("Page size must be between "+min+" and "+max);}}
 static String encode(String[] cursor,String signature){return Base64.getUrlEncoder().withoutPadding().encodeToString((cursor[0]+"\n"+cursor[1]+"\n"+signature).getBytes(StandardCharsets.UTF_8));}
 static String[] decode(String value,String signature){if(value==null||value.isBlank())return null;try{if(value.length()>2048)throw new IllegalArgumentException();String[] parts=new String(Base64.getUrlDecoder().decode(value),StandardCharsets.UTF_8).split("\n",-1);if(parts.length!=3||!parts[2].equals(signature))throw new IllegalArgumentException();return new String[]{parts[0],parts[1]};}catch(IllegalArgumentException e){throw ApiException.bad("Page cursor does not match this query; restart from the first page");}}
 static boolean matches(Map<String,Object> value,Map<String,Object> query){if(!str(query,"objectId").isBlank()&&!str(value,"id").equals(str(query,"objectId")))return false;var fields=map(value.get("values"));for(var entry:map(query.get("filter")).entrySet()){if(PlatformService.array(value.get("redactedFields")).contains(entry.getKey())||!fields.containsKey(entry.getKey()))return false;Object actual=fields.get(entry.getKey()),expected=entry.getValue();if(actual instanceof Number a&&expected instanceof Number b){if(new java.math.BigDecimal(a.toString()).compareTo(new java.math.BigDecimal(b.toString()))!=0)return false;}else if(!Objects.equals(actual,expected))return false;}return true;}
 public Map<String,Object> statistic(Identity who,Map<String,String> query){
  String pkg=required(query,"packageId"),version=required(query,"version"),type=required(query,"type"),method=required(query,"method"),field=query.getOrDefault("field","");
  if(!Set.of("sum","avg","min","max","count").contains(method))throw ApiException.bad("Unknown statistic");
  if(Boolean.parseBoolean(query.getOrDefault("business","false")))business.releasedApplication(who,pkg,version);
  var definition=p.findType(p.rawPackage(who,pkg,version),type);var effective=p.governance.effective(who);var policy=p.governance.check(who,"data.read",pkg,type);
  if(!ObjectPolicies.canRead(effective,definition))throw new ApiException(403,"OBJECT_ACCESS_DENIED","Object type is outside the current grant");
  String filter=query.getOrDefault("viewQuery","{}");if(filter.length()>8000)throw ApiException.bad("Statistic filter exceeds limit");var view=p.json.readRequestData(filter);var accumulator=new java.math.BigDecimal[]{java.math.BigDecimal.ZERO,null,null};long[] counts={0,0,0};boolean[] denied={false};
  var requiredFields=new HashSet<>(map(view.get("filter")).keySet());if(!method.equals("count"))requiredFields.add(field);for(String name:requiredFields){var spec=list(definition.get("fields")).stream().filter(f->str(f,"name").equals(name)).findFirst().orElseThrow(()->ApiException.bad("Unknown statistic field"));if(!ObjectPolicies.roles(effective,spec,"readRoles"))throw new ApiException(403,"FIELD_ACCESS_DENIED","Statistic field is outside the current grant");}
  p.db.query(connection->{var statement=connection.prepareStatement("SELECT * FROM business_objects WHERE tenant_id=? AND package_id=? AND package_version=? AND object_type=? AND deleted=FALSE ORDER BY object_id LIMIT 100001");statement.setString(1,who.tenantId());statement.setString(2,pkg);statement.setString(3,version);statement.setString(4,type);statement.setFetchSize(200);return statement;},(org.springframework.jdbc.core.RowCallbackHandler)rs->{
   counts[2]++;if(counts[2]>100000)return;var source=new LinkedHashMap<String,Object>();for(String name:List.of("object_id","object_type","payload","revision","projection_status"))source.put(name,rs.getObject(name));var object=p.objectView(source);if(!p.governance.objectAllowed(policy,type,str(object,"id")))return;object=ObjectPolicies.visible(effective,definition,object);
   for(String name:map(view.get("filter")).keySet())if(PlatformService.array(object.get("redactedFields")).contains(name))denied[0]=true;
   if(!matches(object,view))return;counts[0]++;if(!method.equals("count")&&PlatformService.array(object.get("redactedFields")).contains(field)){denied[0]=true;return;}
   Object raw=map(object.get("values")).get(field);if(raw instanceof Number number){var n=new java.math.BigDecimal(number.toString());counts[1]++;accumulator[0]=accumulator[0].add(n);accumulator[1]=accumulator[1]==null?n:accumulator[1].min(n);accumulator[2]=accumulator[2]==null?n:accumulator[2].max(n);}
  });
  if(denied[0])throw new ApiException(403,"FIELD_ACCESS_DENIED","Statistic includes a field outside the current grant");
  var result=new LinkedHashMap<String,Object>();result.put("status",counts[2]>100000?"PARTIAL":"COMPLETE");result.put("rowCount",counts[0]);result.put("numericCount",counts[1]);result.put("missingCount",counts[0]-counts[1]);result.put("scannedLimit",100000);
  if(counts[2]<=100000){Object value=method.equals("count")?counts[0]:counts[1]==0?null:switch(method){case "avg"->accumulator[0].divide(java.math.BigDecimal.valueOf(counts[1]),20,java.math.RoundingMode.HALF_UP).stripTrailingZeros().toPlainString();case "min"->accumulator[1].toPlainString();case "max"->accumulator[2].toPlainString();default->accumulator[0].toPlainString();};result.put("value",value);}
  return result;
 }
}
