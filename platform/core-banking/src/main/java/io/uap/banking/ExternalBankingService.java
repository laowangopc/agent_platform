package io.uap.banking;

import static io.uap.core.Json.*;
import io.uap.core.Json;
import io.uap.core.ApiException;
import io.uap.core.Identity;
import io.uap.core.spi.ExtensionRuns;
import io.uap.core.spi.ExtensionStore;
import java.util.*;
import org.springframework.stereotype.Service;

/** External session receipts use the existing registry, snapshots, Agent runtime and artifacts. */
@Service
public class ExternalBankingService {
 final ExtensionStore p;final ExtensionRuns runs;final Json json;final BankBusinessSubject subjects;
 public ExternalBankingService(ExtensionStore p,ExtensionRuns runs,Json json,BankBusinessSubject subjects){this.p=p;this.runs=runs;this.json=json;this.subjects=subjects;}
 public Map<String,Object> capabilities(Identity who,String user){
  var app=subjects.application(who);var out=new LinkedHashMap<String,Object>();out.put("protocolVersion","uap.external-banking/2");out.put("applicationId",app.get("applicationId"));out.put("identityBinding","APPLICATION_AND_BANK_USER");out.put("bankUserRequired",true);out.put("platformCustomerAccountRequired",false);out.put("modes",List.of("wealth","loan","auto"));out.put("businessApproval",false);if(user!=null){subjects.resolve(who,user);out.put("userId",user);}return out;
 }
 Map<String,Object> asset(Identity who,String kind,String id){return p.one("SELECT * FROM platform_assets WHERE tenant_id=? AND kind=? AND id=?",who.tenantId(),kind,id);}
 public Map<String,Object> create(Identity who,Map<String,Object> body){
  if(!Set.of("userId","clientSessionId","mode").containsAll(body.keySet()))throw ApiException.bad("会话只接受银行用户编号、会话编号和业务方向");
  var subject=subjects.resolve(who,body.get("userId"));String mode=Objects.toString(body.getOrDefault("mode","auto")),key=id(required(body,"clientSessionId"));if(!Set.of("wealth","loan","auto").contains(mode))throw ApiException.bad("业务方向无效");
  String sid="ebank-"+json.hash(json.write(List.of(who.tenantId(),who.subject(),subject.get("userId"),key))).substring(0,36);
  var old=p.jdbc().queryForList("SELECT id FROM platform_assets WHERE tenant_id=? AND kind='external-bank-session' AND id=?",who.tenantId(),sid);
  if(!old.isEmpty()){var result=session(who,str(subject,"userId"),sid);if(!mode.equals(result.get("requestedMode")))throw ApiException.conflict("会话编号已绑定其他方向");return result;}
  var data=new LinkedHashMap<String,Object>();data.put("id",sid);data.put("owner",who.subject());data.put("businessSubject",subject);data.put("requestedMode",mode);data.put("mode",mode);data.put("intent",Map.of());data.put("state","NEED_INPUT");String now=ExtensionStore.now();
  p.jdbc().update("INSERT INTO platform_assets VALUES (?,?,?, ?,1,?,?)",who.tenantId(),"external-bank-session",sid,json.write(data),now,now);p.audit(who,"EXTERNAL_BANK_SESSION_CREATED",sid,Map.of("businessSubject",subject,"businessApproval",false));return session(who,str(subject,"userId"),sid);
 }
 public Map<String,Object> session(Identity who,String user,String id){
  var subject=subjects.resolve(who,user);var row=asset(who,"external-bank-session",id);var data=json.read(p.text(row,"payload"));
  if(!who.subject().equals(data.get("owner"))||!subject.equals(map(data.get("businessSubject"))))throw ApiException.missing();
  if(data.get("lastRunId")!=null){var latest=run(who,user,data.get("lastRunId").toString());var decision=map(latest.get("decision"));data.put("intent",decision.getOrDefault("intent",data.get("intent")));data.put("state",decision.getOrDefault("state",data.get("state")));data.put("missingQuestions","NEED_INPUT".equals(decision.get("state"))?decision.getOrDefault("missingQuestions",List.of()):List.of());if(Set.of("wealth","loan").contains(str(decision,"mode")))data.put("mode",decision.get("mode"));}
  data.put("revision",p.column(row,"revision"));data.put("userId",user);return data;
 }
 public Map<String,Object> message(Identity who,String sid,Map<String,Object> body){
  if(!Set.of("userId","clientRequestId","expectedRevision","message","intent","executionMode").containsAll(body.keySet()))throw ApiException.bad("消息包含未支持的字段");
  String user=BankBusinessSubject.userId(body.get("userId"));var subject=subjects.resolve(who,user);var current=session(who,user,sid);String question=required(body,"message");if(question.length()>16000)throw ApiException.bad("问题过长");
  String key=id(required(body,"clientRequestId")),requestId="ebreq-"+json.hash(json.write(List.of(who.subject(),user,sid,key))).substring(0,36),binding=json.hash(json.write(body));
  var existing=p.jdbc().queryForList("SELECT payload FROM platform_assets WHERE tenant_id=? AND kind='external-bank-request' AND id=?",who.tenantId(),requestId);
  if(!existing.isEmpty()){var saved=json.read(p.text(existing.getFirst(),"payload"));if(!binding.equals(saved.get("requestDigest")))throw ApiException.conflict("原请求编号对应不同内容");if(saved.get("runId")==null)throw ApiException.conflict("原请求结果未确认，请续查原会话");return run(who,user,saved.get("runId").toString());}
  long expected=ExtensionStore.revision(body.get("expectedRevision"));if(((Number)current.get("revision")).longValue()!=expected)throw ApiException.conflict("会话版本已变化");
  var intent=new LinkedHashMap<>(map(current.get("intent")));intent.putAll(map(body.get("intent")));if(intent.keySet().stream().anyMatch(x->Set.of("userId","customer_id","customerId","businessSubject","context","url","Authorization","facts","atoms","overrides").contains(x)))throw ApiException.bad("业务身份和银行事实不能由意图覆盖");
  String mode=Objects.toString(body.getOrDefault("executionMode","model"));if(!mode.equals("model"))throw ApiException.bad("此调用入口使用平台模型执行");
  var data=new LinkedHashMap<>(current);data.remove("revision");data.put("intent",intent);var planned=new LinkedHashMap<String,Object>();planned.put("owner",who.subject());planned.put("businessSubject",subject);planned.put("sessionId",sid);planned.put("requestDigest",binding);planned.put("state","SUBMITTING");String now=ExtensionStore.now();
  p.inTransaction(()->{if(p.jdbc().update("UPDATE platform_assets SET payload=?,revision=revision+1,updated_at=? WHERE tenant_id=? AND kind='external-bank-session' AND id=? AND revision=?",json.write(data),now,who.tenantId(),sid,expected)!=1)throw ApiException.conflict("会话版本已变化");p.jdbc().update("INSERT INTO platform_assets VALUES (?,?,?, ?,1,?,?)",who.tenantId(),"external-bank-request",requestId,json.write(planned),now,now);return null;});
  var config=subjects.config();String pid=required(config,"packageId"),version=required(config,"packageVersion");var snapshot=p.createSnapshot(who,pid,version);if(!"READY".equals(snapshot.get("status")))throw ApiException.conflict("推荐执行数据版本未就绪");
  var request=new LinkedHashMap<String,Object>();request.put("packageId",pid);request.put("version",version);request.put("snapshotId",snapshot.get("id"));request.put("agentId","wealth-loan-recommender");request.put("mode","model");request.put("inputs",Map.of("mode",current.get("mode"),"intent",intent,"message",question));request.put("prompt",question+"\n本次已确认结构化意图："+json.write(Map.of("mode",current.get("mode"),"intent",intent))+"。必须执行 recommend-products Skill，客户仅由受信业务身份上下文确定，不从问题或模型参数切换客户。依据工具原结果结束，不补造通过或产品卡片。");
  var saved=runs.createForEndUser(who,request,BankBusinessSubject.TYPE,user,Map.of("questions",current.getOrDefault("missingQuestions",List.of()),"sessionId",sid));planned.put("runId",saved.get("id"));planned.put("state","SUBMITTED");data.put("lastRunId",saved.get("id"));p.jdbc().update("UPDATE platform_assets SET payload=?,updated_at=? WHERE tenant_id=? AND kind='external-bank-session' AND id=? AND revision=?",json.write(data),ExtensionStore.now(),who.tenantId(),sid,expected+1);p.jdbc().update("UPDATE platform_assets SET payload=?,revision=revision+1,updated_at=? WHERE tenant_id=? AND kind='external-bank-request' AND id=?",json.write(planned),ExtensionStore.now(),who.tenantId(),requestId);p.audit(who,"EXTERNAL_BANK_MESSAGE_SUBMITTED",sid,Map.of("runId",saved.get("id"),"businessSubject",subject,"requestDigest",binding));return run(who,user,saved.get("id").toString());
 }
 public Map<String,Object> run(Identity who,String user,String id){
  var subject=subjects.resolve(who,user);var row=runs.row(who,id);if(!who.subject().equals(p.text(row,"subject_id"))||!subject.equals(map(p.runRequest(row).get("_businessSubject"))))throw ApiException.missing();
  var original=runs.get(who,id);Map<String,Object> decision=Map.of();for(var f:Json.list(map(original.get("result")).get("facts")))if(Set.of("bank.recommend.evaluate","recommendation.deliver").contains(str(f,"id")))decision=map(f.get("values"));
  var out=new LinkedHashMap<String,Object>();out.put("protocolVersion","uap.external-banking/2");out.put("userId",user);out.put("applicationId",subject.get("applicationId"));out.put("runId",id);out.put("status",original.get("status"));out.put("state",decision.getOrDefault("state",original.get("status")));out.put("decision",decision);out.put("artifactId",original.get("artifactId"));out.put("originalRunPath","/runs/"+id);if(original.get("artifactId")!=null&&!original.get("artifactId").toString().isBlank())out.put("evidencePath","/artifacts/"+original.get("artifactId")+"/evidence");out.put("businessApproval",false);return out;
 }
}
