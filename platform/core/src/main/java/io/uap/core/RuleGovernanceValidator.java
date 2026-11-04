package io.uap.core;

import static io.uap.core.Json.*;
import java.util.*;

/** Rule provenance is descriptive; it never grants access or writes a business object. */
final class RuleGovernanceValidator {
 private RuleGovernanceValidator() {}
 static void validate(Map<String,Object> pkg) {
  Set<String> fields=new HashSet<>(),bindings=new HashSet<>();
  for(var type:list(pkg.get("objectTypes")))for(var field:list(type.get("fields")))fields.add(str(type,"id")+"."+str(field,"name"));
  for(var binding:list(pkg.get("inputBindings")))bindings.add(str(binding,"name"));
  for(var rule:list(pkg.get("rules"))){
   if(rule.containsKey("governance")&&!(rule.get("governance") instanceof Map<?,?>))throw ApiException.bad("Rule governance must be an object");
   var governance=map(rule.get("governance"));
   if(!Set.of("purpose","businessBasis","owner","parameterSources","readFields","resultFields").containsAll(governance.keySet()))throw ApiException.bad("Unsupported rule governance field");
   boundedText(governance,"purpose",2000);boundedText(governance,"businessBasis",4000);boundedText(governance,"owner",120);
   for(String key:List.of("readFields","resultFields")){
    Set<String> seen=new HashSet<>();
    Object declared=governance.get(key);
    if(governance.containsKey(key)&&(!(declared instanceof List<?> references)||references.size()>200))throw ApiException.bad("Rule field references must be a bounded array");
    if(declared instanceof List<?> references)for(Object reference:references){
     if(!(reference instanceof String field)||!fields.contains(field)||!seen.add(field))throw ApiException.bad("Rule governance requires unique declared object fields");
    }
   }
   Set<String> names=new HashSet<>();
   if(governance.containsKey("parameterSources")&&(!(governance.get("parameterSources") instanceof List<?> sources)||sources.size()>100||sources.stream().anyMatch(source->!(source instanceof Map<?,?>))))throw ApiException.bad("Rule parameter sources must be a bounded object array");
   for(var parameter:list(governance.get("parameterSources"))){
    if(!Set.of("name","source","reference","description").containsAll(parameter.keySet()))throw ApiException.bad("Unsupported rule parameter source field");
    boundedText(parameter,"name",120);boundedText(parameter,"reference",240);boundedText(parameter,"description",2000);
    String name=required(parameter,"name"),source=required(parameter,"source"),reference=required(parameter,"reference");
    if(!names.add(name))throw ApiException.bad("Duplicate rule parameter source");
    boolean valid=switch(source){
     case "object"->fields.contains(reference);
     case "binding"->bindings.contains(reference);
     case "constant"->map(rule.get("inputs")).containsKey(reference);
     case "request"->reference.length()<=120;
     default->false;
    };
    if(!valid)throw ApiException.bad("Rule parameter source must reference a declared field, binding or constant");
   }
  }
 }
 private static void boundedText(Map<String,Object> item,String key,int limit){if(item.containsKey(key)&&(!(item.get(key) instanceof String value)||value.length()>limit))throw ApiException.bad("Rule explanation must contain bounded text");}
}
