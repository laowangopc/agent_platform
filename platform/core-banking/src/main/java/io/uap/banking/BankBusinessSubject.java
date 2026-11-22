package io.uap.banking;

import static io.uap.core.Json.*;
import io.uap.core.Json;
import io.uap.core.ApiException;
import io.uap.core.EndUserBinding;
import io.uap.core.Identity;
import io.uap.core.spi.ExtensionStore;
import java.nio.file.*;
import java.time.Instant;
import java.util.*;
import org.springframework.stereotype.Service;

/**
 * Banking extension: binds an application channel's mobile-bank user to a bank customer (EndUserBinding
 * {@code bank-customer}). Application authority and bank customer identity are independent; no UAP customer account.
 */
@Service
public class BankBusinessSubject implements EndUserBinding {
 static final String TYPE="bank-customer",PROTOCOL="uap.bank-business-subject/1";
 @Override public String type(){return TYPE;}
 @Override public String protocol(){return PROTOCOL;}
 @Override public void authorizeRun(Identity who,Map<String,Object> request){
  var config=config();
  if(!str(config,"packageId").equals(str(request,"packageId"))||!"wealth-loan-recommender".equals(str(request,"agentId")))throw denied();
 }
 final ExtensionStore p;final Json json;
 public BankBusinessSubject(ExtensionStore p,Json json){this.p=p;this.json=json;}
 Map<String,Object> config(){
  try{String path=System.getenv("UAP_BANK_PROFILE_FILE");if(path==null||path.isBlank())throw new IllegalArgumentException();Path f=Path.of(path);if(Files.isSymbolicLink(f))throw new IllegalArgumentException();return json.read(Files.readString(f));}
  catch(Exception e){throw new ApiException(503,"BANK_NOT_CONFIGURED","银行接入配置不可读取");}
 }
 static String userId(Object value){if(!(value instanceof String id)||!id.matches("[A-Za-z0-9][A-Za-z0-9_.:@-]{0,127}"))throw new ApiException(422,"BANK_USER_ID_REQUIRED","请传入手机银行当前登录用户的身份编号");return id;}
 Map<String,Object> application(Identity who){
  var cfg=config();p.check(who,"run.manage",required(cfg,"packageId"),null);
  var app=map(map(cfg.get("externalApplications")).get(who.subject()));
  if(!who.tenantId().equals(cfg.get("tenantId"))||!Boolean.TRUE.equals(app.get("enabled"))||str(app,"applicationId").isBlank())throw denied();
  try{if(!Instant.parse(required(app,"expiresAt")).isAfter(Instant.now()))throw denied();}catch(ApiException e){throw e;}catch(Exception e){throw denied();}
  return app;
 }
 static ApiException denied(){return new ApiException(403,"BANK_USER_DENIED","当前应用未获准访问此银行用户");}
 @Override public Map<String,Object> resolve(Identity who,Object supplied){
  String uid=userId(supplied);var app=application(who);Object customer=map(app.get("userCustomers")).get(uid);
  if(!(customer instanceof String cid)||cid.isBlank())throw denied();
  var binding=new LinkedHashMap<String,Object>();binding.put("protocolVersion",PROTOCOL);binding.put("tenantId",who.tenantId());binding.put("applicationId",app.get("applicationId"));binding.put("applicationSubject",who.subject());binding.put("userId",uid);binding.put("customerId",cid);binding.put("grantRevision",required(app,"revision"));binding.put("expiresAt",app.get("expiresAt"));binding.put("identitySource","MOBILE_BANK_BFF_SESSION");return Collections.unmodifiableMap(binding);
 }
 @Override public Map<String,Object> revalidate(Identity who,Map<String,Object> saved){
  var current=resolve(who,saved.get("userId"));if(!current.equals(saved))throw new ApiException(403,"BANK_USER_BINDING_CHANGED","原运行的银行身份或应用授权已变化");return current;
 }
}
