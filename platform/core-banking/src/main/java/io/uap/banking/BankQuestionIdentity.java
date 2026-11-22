package io.uap.banking;
import io.uap.core.ApiException;

import java.util.*;
import java.util.regex.Pattern;

/** Exact opaque identifier extraction, never a model guess or an authorization grant. */
final class BankQuestionIdentity {
 private BankQuestionIdentity(){}
 static final Pattern LABEL=Pattern.compile("(?i)(?:客户(?:身份)?(?:编号|ID|号)|用户(?:身份)?(?:编号|ID|号)|customer[_ -]?id|user[_ -]?id)[\\s：:=]*[`\"']?([A-Za-z0-9][A-Za-z0-9_.:-]{0,100})");
 static Map<String,Object> resolve(String question,String authorized,String confirmed){
  if(authorized==null||authorized.isBlank())throw new ApiException(403,"BANK_CUSTOMER_DENIED","当前调用身份没有可用客户授权");
  return resolve(question,Set.of(authorized),confirmed);
 }
 static Map<String,Object> resolve(String question,Set<String> authorized,String confirmed){
  if(authorized==null||authorized.isEmpty())throw new ApiException(403,"BANK_CUSTOMER_DENIED","当前调用身份没有可用客户授权");
  var ids=new LinkedHashSet<String>();String text=Objects.toString(question,"");var labelled=LABEL.matcher(text);while(labelled.find())ids.add(labelled.group(1));
  // Match bare bank identifiers using the shape of the actual server grant, rather than treating amounts or product IDs as customers.
  var expressions=new HashSet<String>();for(String customer:authorized){
   var shape=Pattern.compile("([A-Za-z_-]+)([0-9]+)").matcher(customer);
   expressions.add(shape.matches()?"(?<![A-Za-z0-9_.:-])"+Pattern.quote(shape.group(1))+"[0-9]{"+shape.group(2).length()+"}(?![A-Za-z0-9_.:-])":"(?<![A-Za-z0-9_.:-])"+Pattern.quote(customer)+"(?![A-Za-z0-9_.:-])");
  }
  for(String expression:expressions){var matched=Pattern.compile(expression).matcher(text);while(matched.find())ids.add(matched.group());}
  if(ids.size()>1)throw new ApiException(422,"CUSTOMER_ID_AMBIGUOUS","问题中包含多个客户编号，请明确一个服务对象，并为不同客户分别新建对话");
  String specified=ids.isEmpty()?"":ids.iterator().next();
  if(!specified.isBlank()&&!authorized.contains(specified))throw new ApiException(403,"BANK_CUSTOMER_DENIED","问题中的客户不在当前调用方授权范围内，未取数或执行推荐");
  if(confirmed!=null&&!confirmed.isBlank()&&(!authorized.contains(confirmed)||!specified.isBlank()&&!specified.equals(confirmed)))throw new ApiException(409,"CUSTOMER_CONTEXT_CHANGED","会话客户与当前授权不一致，请保留原会话并新建对话");
  if(specified.isBlank()&&(confirmed==null||confirmed.isBlank()))throw new ApiException(422,"CUSTOMER_ID_REQUIRED","请在问题中提供本次服务对象的客户身份ID，确认授权后再查询和推荐");
  return Map.of("customerId",specified.isBlank()?confirmed:specified,"source",specified.isBlank()?"PRIOR_CONFIRMED_QUESTION":"QUESTION_EXPLICIT_ID","explicitInThisQuestion",!specified.isBlank(),"authorizationBasis","SERVER_SCOPE_VERIFIED");
 }
}
