package io.uap.banking;

import static io.uap.core.Json.*;
import io.uap.core.ApiException;
import io.uap.core.Identity;
import io.uap.core.spi.ExtensionStore;
import java.time.Instant;
import java.util.*;

/** Operator query scope is separate from the particular customer named in a question. */
final class BankCustomerScope {
 private BankCustomerScope(){}
 static Map<String,Object> application(Map<String,Object> config,String subject){
  var app=map(map(config.get("externalApplications")).get(subject));
  return "PLATFORM_BANK_CUSTOMER_QUERY".equals(str(app,"purpose"))?app:Map.of();
 }
 static Set<String> allowed(Map<String,Object> config,Identity who){
  if(!who.tenantId().equals(str(config,"tenantId")))throw new ApiException(403,"BANK_CUSTOMER_DENIED","当前租户没有银行数据读取授权");
  var app=application(config,who.subject());
  if(!app.isEmpty()){
   try{if(!Boolean.TRUE.equals(app.get("enabled"))||!Instant.parse(required(app,"expiresAt")).isAfter(Instant.now()))throw denied();}catch(ApiException e){throw e;}catch(Exception e){throw denied();}
   var ids=new LinkedHashSet<String>();
   for(var entry:map(app.get("userCustomers")).entrySet()){
    if(!(entry.getValue() instanceof String cid)||cid.isBlank()||!entry.getKey().equals(cid))throw new ApiException(503,"BANK_CUSTOMER_SCOPE_INVALID","平台客户范围配置不一致");
    ids.add(cid);
   }
   if(ids.isEmpty())throw denied();return Collections.unmodifiableSet(ids);
  }
  Object legacy=map(config.get("subjectCustomers")).get(who.subject());
  if(!(legacy instanceof String cid)||cid.isBlank())throw denied();return Set.of(cid);
 }
 static boolean trustedExecution(Map<String,Object> config,Identity who,String customer){return !application(config,who.subject()).isEmpty()&&allowed(config,who).contains(customer);}
 static Set<String> sourceConfirmed(Map<String,Object> config,Identity who){
  var app=application(config,who.subject());if(app.isEmpty())return allowed(config,who);
  var values=new LinkedHashSet<String>();for(Object id:ExtensionStore.array(app.get("sourceConfirmedCustomerIds")))if(id instanceof String cid&&allowed(config,who).contains(cid))values.add(cid);return Collections.unmodifiableSet(values);
 }
 static void assertSourceReady(Map<String,Object> config,Identity who,String customer){if(!sourceConfirmed(config,who).contains(customer))throw new ApiException(409,"BANK_SOURCE_AUTHORIZATION_PENDING","平台已允许查询该客户，但银行数据服务的客户读取授权尚未同步；本轮未调用模型或执行推荐");}
 static ApiException denied(){return new ApiException(403,"BANK_CUSTOMER_DENIED","当前调用方没有有效的银行客户查询范围");}
}
