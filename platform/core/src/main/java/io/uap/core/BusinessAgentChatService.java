package io.uap.core;

import static io.uap.core.Json.*;
import java.util.*;
import org.springframework.stereotype.Service;

/** Business presentation over the existing Harness and bank session protocols. No model or fact credentials cross this boundary. */
@Service
public class BusinessAgentChatService {
 final PlatformService p;final RunService runs;final BusinessApplicationService business;final HarnessService harness;final BankingService bank;final EnvironmentBindingService environment;final Json json;
 public BusinessAgentChatService(PlatformService p,RunService runs,BusinessApplicationService business,HarnessService harness,BankingService bank,EnvironmentBindingService environment,Json json){this.p=p;this.runs=runs;this.business=business;this.harness=harness;this.bank=bank;this.environment=environment;this.json=json;}
 void access(Identity who){p.governance.check(who,"business.read",null,null);}
 boolean canRun(Identity who){return !Collections.disjoint(p.governance.effective(who).roles(),Set.of("ADMIN","BUILDER","OPERATOR"));}
 Map<String,Object> page(List<Map<String,Object>> rows,int offset){if(offset<0||offset>10000)throw ApiException.bad("分页位置无效");int end=Math.min(rows.size(),offset+12);return Map.of("items",offset>=rows.size()?List.of():rows.subList(offset,end),"hasMore",end<rows.size(),"nextOffset",end,"scope","CURRENT_AUTHORIZED_CATALOG");}
 List<Map<String,Object>> catalog(Identity who){
  access(who);var out=new ArrayList<Map<String,Object>>();
  for(var app:business.apps(who)){
   var pkg=business.latestPackage(who,str(app,"id"));var agent=list(pkg.get("agents")).stream().filter(a->str(a,"id").equals(str(app,"agentId"))).findFirst().orElse(Map.of());
   boolean configured=!str(map(pkg.get("businessApp")),"mode").isBlank()&&!str(map(pkg.get("businessApp")),"agentId").isBlank();
   if(agent.isEmpty())continue;var row=new LinkedHashMap<String,Object>();row.put("key","app:"+str(app,"id"));row.put("adapter","harness");row.put("name",app.get("agentName"));row.put("description",app.getOrDefault("description",""));row.put("packageId",app.get("id"));row.put("version",app.get("version"));row.put("agentId",app.get("agentId"));row.put("skills",skillNames(pkg,agent));row.put("ready",configured&&canRun(who)&&Boolean.TRUE.equals(map(app.get("readiness")).get("ready")));row.put("reason",!canRun(who)?"会话执行权限尚未开通":!configured?"此应用尚未配置业务对话入口，请联系维护人员。":Boolean.TRUE.equals(map(app.get("readiness")).get("ready"))?"":"应用资料或关联能力尚未就绪");row.put("category","业务助手");row.put("inputSchema",app.get("inputSchema"));out.add(row);
  }
  try{
   bank.customer(who);var cfg=bank.config();var pkg=environment.released(who,required(cfg,"packageId"));
   if(!str(pkg,"version").equals(required(cfg,"packageVersion")))throw ApiException.conflict("银行运行版本与已部署版本不一致");
   if(!"product-recommendation/1".equals(str(map(pkg.get("metadata")),"taskContract")))throw ApiException.conflict("银行会话能力未配置");
   var agent=list(pkg.get("agents")).stream().filter(a->str(a,"id").equals("wealth-loan-recommender")).findFirst().orElseThrow(ApiException::missing);
   out.add(new LinkedHashMap<>(Map.of("key","bank:recommendation","adapter","banking","name",agent.getOrDefault("name","理财与贷款助手"),"description","查询当前已授权客户的理财与贷款，核对规则、排序及推荐依据。","packageId",pkg.get("id"),"version",pkg.get("version"),"agentId",agent.get("id"),"skills",skillNames(pkg,agent),"ready",true)));
   out.getLast().put("category","金融助手");out.getLast().put("reason","");out.getLast().put("inputSchema",Map.of("type","object","properties",Map.of()));
  }catch(ApiException e){if(e.status!=403&&e.status!=404&&e.status!=503)throw e;}
  out.sort(Comparator.comparing(r->str(r,"key")));return out;
 }
 List<String> skillNames(Map<String,Object> pkg,Map<String,Object> agent){var ids=PlatformService.array(agent.get("skillIds"));return list(pkg.get("skills")).stream().filter(s->ids.contains(s.get("id"))).map(s->str(s,"name").isBlank()?str(s,"id"):str(s,"name")).limit(8).toList();}
 public Map<String,Object> agents(Identity who,String query,int offset){String q=query.strip().toLowerCase(Locale.ROOT);return page(catalog(who).stream().filter(r->q.isBlank()||(str(r,"name")+str(r,"description")+r.get("skills")).toLowerCase(Locale.ROOT).contains(q)).toList(),offset);}
 Map<String,Object> binding(Identity who,String id){
  access(who);var rows=p.db.queryForList("SELECT * FROM platform_assets WHERE tenant_id=? AND kind='business-agent-session' AND id=?",who.tenantId(),id);
  if(rows.isEmpty())throw ApiException.missing();var value=json.read(p.text(rows.getFirst(),"payload"));
  if(!who.subject().equals(value.get("owner"))||!environment.environmentId().equals(value.get("environmentId")))throw ApiException.missing();
  p.governance.check(who,"business.read",required(value,"packageId"),null);
  if(str(value,"adapter").equals("banking"))bank.customer(who);else harness.get(who,required(value,"sourceId"));return value;
 }
 public Map<String,Object> create(Identity who,Map<String,Object> body){
  if(!Set.of("agentKey","clientSessionId").containsAll(body.keySet()))throw ApiException.bad("只接受数字员工与本次会话编号");
  String key=required(body,"agentKey"),client=id(required(body,"clientSessionId")),sid="chat-"+json.hash(who.subject()+"\u0000"+environment.environmentId()+"\u0000"+client).substring(0,36);
  var old=p.db.queryForList("SELECT id FROM platform_assets WHERE tenant_id=? AND kind='business-agent-session' AND id=?",who.tenantId(),sid);
  if(!old.isEmpty()){var current=binding(who,sid);if(!key.equals(current.get("agentKey")))throw ApiException.conflict("此会话编号已绑定其他数字员工");return get(who,sid);}
  var agent=catalog(who).stream().filter(a->str(a,"key").equals(key)).findFirst().orElseThrow(ApiException::missing);
  if(!Boolean.TRUE.equals(agent.get("ready")))throw new ApiException(409,"AGENT_NOT_READY",str(agent,"reason"));
  try{p.tx.execute(tx->{
   var source=str(agent,"adapter").equals("banking")?bank.create(who,Map.of("clientSessionId",sid,"mode","auto")):harness.create(who,Map.of("packageId",agent.get("packageId"),"version",agent.get("version"),"agentId",agent.get("agentId"),"title",str(agent,"name"),"contextPolicy",Map.of("memoryEnabled",false)));
   var data=new LinkedHashMap<>(agent);data.put("agentKey",key);data.put("id",sid);data.put("sourceId",source.get("id"));data.put("owner",who.subject());data.put("environmentId",environment.environmentId());data.put("createdAt",PlatformService.now());
   p.db.update("INSERT INTO platform_assets VALUES (?,?,?, ?,1,?,?)",who.tenantId(),"business-agent-session",sid,json.write(data),PlatformService.now(),PlatformService.now());return null;
  });}catch(org.springframework.dao.DuplicateKeyException e){var current=binding(who,sid);if(!key.equals(current.get("agentKey")))throw ApiException.conflict("会话编号冲突");}
  return get(who,sid);
 }
 public Map<String,Object> sessions(Identity who,String agentKey,int offset){
  access(who);var all=new ArrayList<Map<String,Object>>();
  for(var row:p.db.queryForList("SELECT id,payload,updated_at FROM platform_assets WHERE tenant_id=? AND kind='business-agent-session' ORDER BY updated_at DESC,id DESC LIMIT 500",who.tenantId())){
   var value=json.read(p.text(row,"payload"));if(!who.subject().equals(value.get("owner"))||!environment.environmentId().equals(value.get("environmentId"))||!agentKey.isBlank()&&!agentKey.equals(value.get("agentKey")))continue;
   try{binding(who,p.text(row,"id"));all.add(Map.of("id",row.get("id"),"agentKey",value.get("agentKey"),"name",value.get("name"),"title",value.getOrDefault("title",value.get("name")),"updatedAt",p.text(row,"updated_at")));}catch(ApiException e){if(e.status!=403&&e.status!=404)throw e;}
  }var result=page(all,offset);var out=new LinkedHashMap<>(result);out.put("scope","LATEST_500_SESSION_RECORDS_FILTERED_BY_CURRENT_OWNER_AND_ENVIRONMENT");return out;
 }
 List<Map<String,Object>> turns(Identity who,String sid){return p.db.queryForList("SELECT * FROM platform_assets WHERE tenant_id=? AND kind='business-agent-turn' AND id LIKE ? ORDER BY created_at,id",who.tenantId(),sid+":%");}
 String resolveRun(Identity who,Map<String,Object> b,Map<String,Object> turn){
  if(!str(turn,"runId").isBlank())return str(turn,"runId");
  String sid=required(b,"sourceId"),key=required(turn,"clientTurnId");
  if(str(b,"adapter").equals("banking")){
   String id="breq-"+json.hash(who.subject()+"\u0000"+sid+"\u0000"+key).substring(0,36);var rows=p.db.queryForList("SELECT payload FROM platform_assets WHERE tenant_id=? AND kind='bank-request' AND id=?",who.tenantId(),id);
   return rows.isEmpty()?"":str(json.read(p.text(rows.getFirst(),"payload")),"runId");
  }var rows=p.db.queryForList("SELECT run_id FROM harness_turns WHERE tenant_id=? AND session_id=? AND client_turn_id=?",who.tenantId(),sid,key);return rows.isEmpty()?"":p.text(rows.getFirst(),"run_id");
 }
 Map<String,Object> runSummary(Identity who,String runId){
  var run=runs.get(who,runId);if(!who.subject().equals(p.text(runs.row(who,runId),"subject_id")))throw ApiException.missing();
  var out=new LinkedHashMap<String,Object>();for(String k:List.of("id","status","createdAt","updatedAt","artifactId","version","sourceMode"))out.put(k,run.get(k));out.put("summary",str(map(run.get("result")),"summary"));out.put("modelUsed",Boolean.TRUE.equals(map(run.get("result")).get("modelUsed")));out.put("errorCode",str(map(run.get("error")),"code"));
  var last=list(map(run.get("result")).get("facts")).stream().filter(f->str(f,"id").equals("recommendation.deliver")).findFirst().orElse(Map.of());var decision=map(last.get("values"));if(!decision.isEmpty())out.put("decision",safeDecision(decision));return out;
 }
 static Map<String,Object> safeDecision(Map<String,Object> decision){
  var out=new LinkedHashMap<String,Object>();for(String k:List.of("state","candidateCount","confirmedCount","unknownCount","candidateScopeComplete","businessApproval","missingQuestions","product_indices"))if(decision.containsKey(k))out.put(k,decision.get(k));
  var names=new HashMap<String,String>();for(var row:list(decision.get("evaluations")))names.put(str(row,"product_id"),str(row,"productName"));
  out.put("recommendations",list(decision.get("product_indices")).stream().map(item->{var card=new LinkedHashMap<>(item);card.put("name",names.getOrDefault(str(item,"product_id"),str(item,"product_id")));return card;}).toList());return out;
 }
 public Map<String,Object> get(Identity who,String sid){
  var b=binding(who,sid);var source=str(b,"adapter").equals("banking")?bank.session(who,required(b,"sourceId")):harness.get(who,required(b,"sourceId"));
  var messages=new ArrayList<Map<String,Object>>();boolean busy=false,unknown=false;String latest="";
  var savedTurns=turns(who,sid);int start=Math.max(0,savedTurns.size()-100);
  for(var row:savedTurns.subList(start,savedTurns.size())){
   var t=json.read(p.text(row,"payload"));String rid=resolveRun(who,b,t);var message=new LinkedHashMap<String,Object>();message.put("id",p.text(row,"id"));message.put("role","user");message.put("content",t.get("prompt"));message.put("createdAt",p.text(row,"created_at"));message.put("runId",rid);messages.add(message);
   if(rid.isBlank()){
    if(str(t,"status").equals("AWAITING_CUSTOMER"))messages.add(Map.of("id",p.text(row,"id")+":identity","role","assistant","content","请在问题中提供本次服务对象的客户身份ID。确认客户授权后，我会沿用你刚才的需求继续处理。","status","NEED_INPUT","preflightOnly",true,"modelUsed",false,"decision",Map.of("state","NEED_INPUT","missingQuestions",List.of("本次服务对象的客户身份ID"))));
    else if(str(t,"status").equals("REJECTED"))messages.add(Map.of("id",p.text(row,"id")+":error","role","assistant","content",identityError(str(t,"errorCode")),"status","FAILED","errorCode",t.getOrDefault("errorCode",""),"preflightOnly",true));else{unknown=true;busy=true;}continue;
   }
   latest=rid;var run=runSummary(who,rid);boolean running=Set.of("CREATED","RUNNING","APPROVED","WAITING_APPROVAL","CANCEL_REQUESTED").contains(str(run,"status"));busy|=running;
   var answer=new LinkedHashMap<>(run);answer.put("runId",rid);answer.put("id",rid);answer.put("role","assistant");answer.put("content",run.get("summary"));messages.add(answer);
  }
  var result=new LinkedHashMap<String,Object>();for(String k:List.of("id","agentKey","name","agentId","packageId","version","adapter","inputSchema"))result.put(k,b.get(k));result.put("messages",messages);result.put("revision",source.get("revision"));result.put("lastRunId",latest);result.put("busy",busy);result.put("submissionUnknown",unknown);result.put("olderMessagesAvailable",start>0);result.put("sourceId",b.get("sourceId"));
  if(str(b,"adapter").equals("banking")){boolean confirmed=Boolean.TRUE.equals(source.get("customerConfirmed"));result.put("customerContext",Map.of("confirmed",confirmed,"customerId",confirmed?str(source,"customerId"):"","confirmationSource",confirmed?"QUESTION_EXPLICIT_ID":"REQUIRED_IN_QUESTION","authorizationBasis","SERVER_SCOPE_RECHECKED"));}
  return result;
 }
 static String identityError(String code){return switch(code){case "BANK_CUSTOMER_DENIED"->"问题中的客户不在当前调用方授权范围内，本轮未取数或执行推荐。";case "BANK_SOURCE_AUTHORIZATION_PENDING"->"平台已允许查询该客户，银行数据服务的读取授权尚待同步。本轮未调用模型或执行推荐；同步后可在本会话重新提交。";case "CUSTOMER_ID_AMBIGUOUS"->"问题中有多个客户编号，请明确本次服务对象；不同客户请分别新建对话。";case "CUSTOMER_CONTEXT_CHANGED"->"当前会话客户与授权范围不一致，请保留原会话并新建对话。";default->"请求未能提交，请核对权限和输入后重试。";};}
 public Map<String,Object> turn(Identity who,String sid,Map<String,Object> body){
  if(!Set.of("prompt","inputs","expectedRevision","clientTurnId").containsAll(body.keySet()))throw ApiException.bad("消息只接受本次问题与表单资料");
  var b=binding(who,sid);String key=id(required(body,"clientTurnId")),prompt=required(body,"prompt");if(prompt.length()>16000)throw ApiException.bad("问题不能超过16000字");
  if(body.containsKey("inputs")&&!(body.get("inputs") instanceof Map))throw ApiException.bad("表单资料格式无效");
  var inputs=map(body.get("inputs"));if(str(b,"adapter").equals("banking")&&!inputs.isEmpty())throw ApiException.bad("银行事实与身份由服务器绑定，请在对话中补充本次需求");
  long expected=PlatformService.revision(body.get("expectedRevision"));String turnId=sid+":"+key,digest=json.hash(json.write(Map.of("prompt",prompt,"inputs",inputs,"revision",expected)));
  var old=p.db.queryForList("SELECT payload FROM platform_assets WHERE tenant_id=? AND kind='business-agent-turn' AND id=?",who.tenantId(),turnId);
  if(!old.isEmpty()){if(!digest.equals(str(json.read(p.text(old.getFirst(),"payload")),"digest")))throw ApiException.conflict("同一消息编号不能对应不同内容");return get(who,sid);}
  if(Boolean.TRUE.equals(get(who,sid).get("busy")))throw ApiException.conflict("上一轮仍在处理或提交结果待确认，请查询原会话");
  var source=str(b,"adapter").equals("banking")?bank.session(who,required(b,"sourceId")):harness.get(who,required(b,"sourceId"));if(((Number)source.get("revision")).longValue()!=expected)throw ApiException.conflict("会话已更新，请读取当前进度");
  if(str(b,"adapter").equals("banking")&&!str(b,"version").equals(str(bank.config(),"packageVersion")))throw ApiException.conflict("数字员工已升级，请保留本会话并开始新对话");
  var data=new LinkedHashMap<String,Object>();data.put("clientTurnId",key);data.put("prompt",prompt);data.put("digest",digest);data.put("status","SUBMITTING");data.put("runId","");
  p.db.update("INSERT INTO platform_assets VALUES (?,?,?, ?,1,?,?)",who.tenantId(),"business-agent-turn",turnId,json.write(data),PlatformService.now(),PlatformService.now());
  try{
   String forwarded=prompt;
   if(str(b,"adapter").equals("banking")&&!Boolean.TRUE.equals(source.get("customerConfirmed"))){
    var pending=new ArrayList<String>();for(var t:turns(who,sid)){var value=json.read(p.text(t,"payload"));if(str(value,"status").equals("AWAITING_CUSTOMER"))pending.add(str(value,"prompt"));}
    if(!pending.isEmpty())forwarded="本会话此前待确认的需求（尚未取数）：\n"+String.join("\n",pending)+"\n本轮补充：\n"+prompt;
    if(forwarded.length()>16000)throw new ApiException(422,"QUESTION_CONTEXT_TOO_LONG","待确认问题过长，请在新问题中完整提供客户ID和本次需求");
   }
   var response=str(b,"adapter").equals("banking")?bank.message(who,required(b,"sourceId"),Map.of("clientRequestId",key,"expectedRevision",expected,"message",forwarded,"intent",Map.of(),"executionMode","model")):harness.turn(who,required(b,"sourceId"),Map.of("clientTurnId",key,"expectedRevision",expected,"prompt",prompt,"inputs",inputs));
   data.put("runId",str(b,"adapter").equals("banking")?response.get("runId"):map(response.get("run")).get("id"));data.put("status","SUBMITTED");
  }catch(ApiException e){String rid=resolveRun(who,b,data);data.put("runId",rid);data.put("status",e.code.equals("CUSTOMER_ID_REQUIRED")?"AWAITING_CUSTOMER":rid.isBlank()&&e.status>=400&&e.status<500?"REJECTED":"SUBMISSION_UNKNOWN");data.put("errorCode",e.code);if(!e.code.equals("CUSTOMER_ID_REQUIRED"))throw e;
  }finally{p.db.update("UPDATE platform_assets SET payload=?,revision=revision+1,updated_at=? WHERE tenant_id=? AND kind='business-agent-turn' AND id=?",json.write(data),PlatformService.now(),who.tenantId(),turnId);}
  if(!b.containsKey("title")){b.put("title",prompt.substring(0,Math.min(prompt.length(),60)));}
  p.db.update("UPDATE platform_assets SET payload=?,revision=revision+1,updated_at=? WHERE tenant_id=? AND kind='business-agent-session' AND id=?",json.write(b),PlatformService.now(),who.tenantId(),sid);return get(who,sid);
 }
 static Map<String,Object> safeEvent(Map<String,Object> event){
  var value=new LinkedHashMap<String,Object>();for(String k:List.of("seq","type","node","createdAt"))if(event.containsKey(k))value.put(k,event.get(k));
  var data=map(event.get("data"));var safe=new LinkedHashMap<String,Object>();for(String k:List.of("step","action","skillId","capabilityId","effect","code","status","argumentsDigest","outputDigest","resultDigest","planDigest","artifactDigest"))if(data.get(k) instanceof String||data.get(k) instanceof Number)safe.put(k,data.get(k));value.put("data",safe);return value;
 }
 public Map<String,Object> process(Identity who,String sid,String runId,long after){
  if(after<0)throw ApiException.bad("执行事件位置无效");var b=binding(who,sid);var ids=new HashSet<String>();for(var row:turns(who,sid)){String rid=resolveRun(who,b,json.read(p.text(row,"payload")));if(!rid.isBlank())ids.add(rid);}
  if(runId.isBlank())return Map.of("events",List.of(),"nextCursor",after,"steps",List.of());if(!ids.contains(runId))throw ApiException.missing();
  var run=runs.get(who,runId);var row=runs.row(who,runId);var request=p.runRequest(row);var out=new LinkedHashMap<String,Object>();out.put("run",runSummary(who,runId));out.put("events",List.of());out.put("nextCursor",after);
  if(!str(run,"status").equals("CREATED"))try{
   var ctx=runs.context(who,row,request,p.snapshot(who,str(run,"snapshotId")),false);ctx.put("operation","inspect");var result=p.remote.worker("/harness/events",Map.of("context",ctx,"after",after));out.put("events",list(result.get("events")).stream().map(BusinessAgentChatService::safeEvent).toList());out.put("nextCursor",result.getOrDefault("nextCursor",after));
  }catch(ApiException e){out.put("eventsUnavailable",true);out.put("eventsErrorCode",e.code);}
  var stored=json.read(p.text(row,"result_payload"));var evidence=map(stored.get("evidence"));var steps=new ArrayList<Map<String,Object>>();
  for(var tool:list(evidence.get("toolExecution"))){var step=new LinkedHashMap<String,Object>();for(String k:List.of("capabilityId","status","effect","argumentsDigest","replayedReceipt"))if(tool.containsKey(k))step.put(k,tool.get(k));var result=map(tool.get("result"));for(String k:List.of("checkedFocusCount","shapeVersion","shapeDigest","state","candidateCount","unknownCount","receiptDigest"))if(result.containsKey(k))step.put(k,result.get(k));steps.add(step);}
  out.put("steps",steps);out.put("skills",list(evidence.get("skillExecution")).stream().map(s->{var safe=new LinkedHashMap<String,Object>();for(String k:List.of("skillId","id","guidanceLoaded","guidanceDigest","status"))if(s.containsKey(k))safe.put(k,s.get(k));return safe;}).toList());
  out.put("models",list(evidence.get("modelRoutes")).stream().map(m->{var safe=new LinkedHashMap<String,Object>();for(String k:List.of("provider","providerResponseModel","schema","providerResponseId"))if(m.containsKey(k))safe.put(k,m.get(k));return safe;}).toList());
  var delivered=list(map(run.get("result")).get("facts")).stream().filter(f->str(f,"id").equals("recommendation.deliver")).findFirst().orElse(Map.of());
  var evaluation=list(map(delivered.get("values")).get("evaluations"));
  var ruleCounts=new LinkedHashMap<String,Object>();for(String id:List.of("A31","D12","D17","D27")){var counts=new LinkedHashMap<String,Integer>();for(var candidate:evaluation)for(var fact:list(candidate.get(id.startsWith("A")?"atoms":"decisions")))if(id.equals(fact.get("id")))counts.merge(str(fact,"truth"),1,Integer::sum);if(!counts.isEmpty())ruleCounts.put(id,counts);}out.put("ruleCounts",ruleCounts);return out;
 }
}
