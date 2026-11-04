package io.uap.core;
import static io.uap.core.Json.*;
import java.util.*;
import java.math.BigDecimal;
/** Explicit local CRUD policies. External Action policies remain connector-owned. */
final class ObjectPolicies {
 static final Set<String> KEYS=Set.of("readRoles","createRoles","updateRoles","deleteRoles","fieldRules","stateMachine");
 static final Set<String> ROLES=Set.of("ADMIN","BUILDER","OPERATOR","REVIEWER");
 static Map<String,Object> object(Object value,String label){if(!(value instanceof Map<?,?>))throw ApiException.bad(label+" must be an object");return map(value);}
 static void validateRoles(Object value){for(Object role:PlatformService.array(value))if(!(role instanceof String)||!ROLES.contains(role))throw ApiException.bad("Invalid object policy role");}
 static BigDecimal decimal(Object value){if(!(value instanceof Number))throw ApiException.bad("Constraint must be numeric");return new BigDecimal(value.toString());}
 static void validate(Map<String,Object> type){
  var policy=type.containsKey("policy")?object(type.get("policy"),"Object policy"):Map.<String,Object>of();
  if(!KEYS.containsAll(policy.keySet()))throw ApiException.bad("Unsupported object policy key");
  var fields=new HashMap<String,Map<String,Object>>();for(var field:list(type.get("fields"))){fields.put(str(field,"name"),field);for(String key:List.of("readRoles","writeRoles"))if(field.containsKey(key))validateRoles(field.get(key));if(field.containsKey("sensitive")&&!(field.get("sensitive") instanceof Boolean))throw ApiException.bad("sensitive must be boolean");}
  for(String action:List.of("read","create","update","delete"))if(policy.containsKey(action+"Roles"))validateRoles(policy.get(action+"Roles"));
  var rules=policy.containsKey("fieldRules")?object(policy.get("fieldRules"),"fieldRules"):Map.<String,Object>of();
  for(var entry:rules.entrySet()){
   var field=fields.get(entry.getKey());if(field==null)throw ApiException.bad("Policy references unknown field");
   var rule=object(entry.getValue(),"Field constraint");if(!Set.of("min","max","minLength","maxLength","enum").containsAll(rule.keySet()))throw ApiException.bad("Unsupported field constraint");
   for(String key:List.of("min","max"))if(rule.containsKey(key)){if(!Set.of("integer","number").contains(str(field,"type")))throw ApiException.bad("Numeric constraint requires numeric field");decimal(rule.get(key));}
   for(String key:List.of("minLength","maxLength"))if(rule.containsKey(key)){if(!str(field,"type").equals("string"))throw ApiException.bad("Length constraint requires string field");var number=decimal(rule.get(key));if(number.signum()<0||number.stripTrailingZeros().scale()>0||number.compareTo(BigDecimal.valueOf(Integer.MAX_VALUE))>0)throw ApiException.bad("Length constraint must be a nonnegative integer");}
   for(var pair:List.of(List.of("min","max"),List.of("minLength","maxLength")))if(rule.containsKey(pair.get(0))&&rule.containsKey(pair.get(1))&&decimal(rule.get(pair.get(0))).compareTo(decimal(rule.get(pair.get(1))))>0)throw ApiException.bad("Constraint lower bound exceeds upper bound");
   if(rule.containsKey("enum"))PlatformService.array(rule.get("enum"));
  }
  var machine=policy.containsKey("stateMachine")?object(policy.get("stateMachine"),"stateMachine"):Map.<String,Object>of();
  if(!machine.isEmpty()){
   if(!Set.of("field","initial","transitions").containsAll(machine.keySet()))throw ApiException.bad("Unsupported state machine key");
   String fieldName=required(machine,"field");var field=fields.get(fieldName);if(field==null||!str(field,"type").equals("string")||!str(field,"refType").isBlank()||!Boolean.TRUE.equals(field.get("required")))throw ApiException.bad("State machine field must be a required non-reference string");
   if(!(machine.get("initial") instanceof String))throw ApiException.bad("Initial state must be a string");required(machine,"initial");
   if(!machine.containsKey("transitions"))throw ApiException.bad("State machine requires transitions");var seen=new HashSet<String>();
   for(var transition:list(machine.get("transitions"))){if(!Set.of("from","to","roles").containsAll(transition.keySet()))throw ApiException.bad("Unsupported transition key");String from=required(transition,"from"),to=required(transition,"to");if(!seen.add(from+"\u0000"+to))throw ApiException.bad("Duplicate state transition");if(transition.containsKey("roles"))validateRoles(transition.get("roles"));}
  }
 }
 static boolean canRead(Identity who,Map<String,Object> type){return roles(who,map(type.get("policy")),"readRoles");}
 static boolean allFieldsReadable(Identity who,Map<String,Object> type){return list(type.get("fields")).stream().allMatch(field->roles(who,field,"readRoles"));}
 static Map<String,Object> visible(Identity who,Map<String,Object> type,Map<String,Object> object){
  var out=new LinkedHashMap<>(object);var values=new LinkedHashMap<>(map(object.get("values")));var omitted=new ArrayList<String>();var readOnly=new ArrayList<String>();
  for(var field:list(type.get("fields"))){String name=str(field,"name");if(!roles(who,field,"readRoles")){values.remove(name);omitted.add(name);}if(!roles(who,field,"writeRoles"))readOnly.add(name);}
  out.put("values",values);if(!omitted.isEmpty())out.put("redactedFields",omitted);if(!readOnly.isEmpty())out.put("readOnlyFields",readOnly);return out;
 }
 /** Replacement edits preserve omitted fields that this subject cannot read or write. Explicit values still pass the normal write policy. */
 static Map<String,Object> replacement(Identity who,Map<String,Object> type,Map<String,Object> before,Map<String,Object> submitted){
  var values=new LinkedHashMap<>(submitted);
  for(var field:list(type.get("fields"))){String name=str(field,"name");if(!values.containsKey(name)&&before.containsKey(name)&&(!roles(who,field,"readRoles")||!roles(who,field,"writeRoles")))values.put(name,before.get(name));}
  return values;
 }
 static boolean fieldsReadable(Identity who,Map<String,Object> type,Map<String,Object> object){for(var field:list(type.get("fields")))if(map(object.get("values")).containsKey(str(field,"name"))&&!roles(who,field,"readRoles"))return false;return true;}
 static boolean roles(Identity who,Map<String,Object> policy,String key){return !policy.containsKey(key)||!Collections.disjoint(who.roles(),PlatformService.array(policy.get(key)));}
 static boolean sameValue(Object a,Object b){return a instanceof Number&&b instanceof Number?decimal(a).compareTo(decimal(b))==0:Objects.equals(a,b);}
 static void check(Identity who,Map<String,Object> type,String action,Map<String,Object> oldValues,Map<String,Object> values){
  var policy=map(type.get("policy"));if(!roles(who,policy,action+"Roles"))throw new ApiException(403,"OBJECT_POLICY_DENIED","Object policy denied "+action);if(action.equals("delete"))return;
  for(var field:list(type.get("fields")))if(!roles(who,field,"writeRoles")&&!sameValue(oldValues.get(str(field,"name")),values.get(str(field,"name"))))throw new ApiException(403,"FIELD_WRITE_DENIED","Field write permission denied");
  for(var entry:map(policy.get("fieldRules")).entrySet()){
   Object value=values.get(entry.getKey());if(value==null)continue;var rule=map(entry.getValue());
   if(rule.containsKey("enum")&&PlatformService.array(rule.get("enum")).stream().noneMatch(allowed->sameValue(allowed,value)))throw ApiException.bad("Field violates enum constraint: "+entry.getKey());
   for(String key:List.of("min","max"))if(rule.containsKey(key)){int cmp=decimal(value).compareTo(decimal(rule.get(key)));if(key.equals("min")?cmp<0:cmp>0)throw ApiException.bad("Field violates numeric constraint: "+entry.getKey());}
   for(String key:List.of("minLength","maxLength"))if(rule.containsKey(key)){if(!(value instanceof String text))throw ApiException.bad("Length policy requires string field");int length=text.codePointCount(0,text.length());if(key.equals("minLength")?length<((Number)rule.get(key)).intValue():length>((Number)rule.get(key)).intValue())throw ApiException.bad("Field violates length constraint: "+entry.getKey());}
  }
  var machine=map(policy.get("stateMachine"));if(machine.isEmpty())return;String field=required(machine,"field"),next=Objects.toString(values.get(field),"");
  if(action.equals("create")){if(!next.equals(required(machine,"initial")))throw ApiException.bad("New object must use initial state");return;}
  String before=Objects.toString(oldValues.get(field),"");if(before.equals(next))return;
  for(var transition:list(machine.get("transitions")))if(str(transition,"from").equals(before)&&str(transition,"to").equals(next)&&roles(who,transition,"roles"))return;
  throw ApiException.conflict("State transition is not permitted by object policy");
 }
}
