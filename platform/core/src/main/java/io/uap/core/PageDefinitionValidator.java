package io.uap.core;

import static io.uap.core.Json.*;
import java.math.BigDecimal;
import java.util.*;

/** Publication-time validation of the bounded, declarative page protocol. No executable plugins. */
final class PageDefinitionValidator {
 static final Set<String> KINDS=Set.of("list","form","detail","kanban","chart","graph","tasks","report");
 static final Set<String> COMPONENTS=Set.of("heading","text","field","table","chart","statistic","action","relation","tasks","report");
 static final Set<String> BINDING_KEYS=Set.of("objectType","query","columns","pageSize","groupBy","valueField","aggregate","scope","filter","precision","unit");
 static Map<String,Object> object(Object value){if(!(value instanceof Map))throw ApiException.bad("Page configuration must be an object");return map(value);}
 static String identifier(Map<String,Object> value,String key,boolean required){
  if(!value.containsKey(key)||str(value,key).isBlank()){if(required)throw ApiException.bad("Page configuration requires "+key);return "";}
  if(!(value.get(key) instanceof String))throw ApiException.bad("Page reference must be a string");return id(str(value,key));
 }
 static void text(Map<String,Object> value,String key){if(value.containsKey(key)&&!(value.get(key) instanceof String))throw ApiException.bad("Page text must be a string");}
 static void bool(Map<String,Object> value,String key){if(value.containsKey(key)&&!(value.get(key) instanceof Boolean))throw ApiException.bad("Page flag must be boolean");}
 static BigDecimal number(Object value){try{if(!(value instanceof Number))throw new NumberFormatException();return new BigDecimal(value.toString());}catch(NumberFormatException e){throw ApiException.bad("Page numeric configuration must be finite");}}
 static void range(Map<String,Object> value,String key,int min,int max){if(!value.containsKey(key))return;var n=number(value.get(key));if(n.stripTrailingZeros().scale()>0||n.compareTo(BigDecimal.valueOf(min))<0||n.compareTo(BigDecimal.valueOf(max))>0)throw ApiException.bad("Page numeric configuration is outside its bounds");}
 static Map<String,Object> type(Map<String,Object> pkg,String name){return list(pkg.get("objectTypes")).stream().filter(t->str(t,"id").equals(name)).findFirst().orElseThrow(()->ApiException.bad("Page references an unknown object type"));}
 static Map<String,Object> field(Map<String,Object> type,String name){return list(type.get("fields")).stream().filter(f->str(f,"name").equals(name)).findFirst().orElseThrow(()->ApiException.bad("Page references an unknown field"));}
 static String rootType(Map<String,Object> pkg,Map<String,Object> page){
  String name=str(page,"objectType");if(!name.isBlank())return name;
  if(Set.of("tasks","report").contains(str(page,"kind")))return "";
  var types=list(pkg.get("objectTypes"));return types.isEmpty()?"":str(types.getFirst(),"id");
 }
 static String boundType(String root,Map<String,Object> component){String bound=str(map(component.get("binding")),"objectType");return bound.isBlank()?root:bound;}
 static Map<String,Object> query(Map<String,Object> page,Map<String,Object> component,String root){
  var binding=map(component.get("binding"));String bound=boundType(root,component);
  var source=binding.containsKey("query")?map(binding.get("query")):bound.equals(root)?map(page.get("query")):Map.<String,Object>of();
  var result=new LinkedHashMap<>(source);var filter=new LinkedHashMap<>(map(source.get("filter")));filter.putAll(map(binding.get("filter")));result.put("filter",filter);return result;
 }
 static void filter(Map<String,Object> type,Object raw){
  for(var entry:object(raw).entrySet()){
   var definition=field(type,id(entry.getKey()));Object value=entry.getValue();if(value==null)continue;
   boolean valid=switch(str(definition,"type")){
    case "string"->value instanceof String;
    case "date"->{try{if(!(value instanceof String))yield false;java.time.LocalDate.parse((String)value);yield true;}catch(Exception e){yield false;}}
    case "boolean"->value instanceof Boolean;
    case "integer"->value instanceof Number&&number(value).stripTrailingZeros().scale()<=0;
    case "number"->value instanceof Number;
    default->false;
   };
   if(!valid)throw ApiException.bad("Page filter value does not match its field type");if(value instanceof Number)number(value);
  }
 }
 static void query(Map<String,Object> type,Object raw){var query=object(raw);if(!Set.of("objectId","filter").containsAll(query.keySet()))throw ApiException.bad("Unsupported page query property");identifier(query,"objectId",false);if(query.containsKey("filter"))filter(type,query.get("filter"));}
 static void fields(Map<String,Object> type,Map<String,Object> config){
  if(config.containsKey("query"))query(type,config.get("query"));
  if(config.containsKey("columns")){var seen=new HashSet<String>();for(Object name:PlatformService.array(config.get("columns"))){if(!(name instanceof String)||!seen.add(name.toString()))throw ApiException.bad("Page columns require unique field names");field(type,id(name.toString()));}}
  for(String key:List.of("groupBy","valueField")){String name=identifier(config,key,false);if(!name.isBlank()){var definition=field(type,name);if(key.equals("valueField")&&!Set.of("number","integer").contains(str(definition,"type")))throw ApiException.bad("Chart value field must be numeric");}}
  range(config,"pageSize",1,10000);
 }
 static void validate(Map<String,Object> pkg){
  for(var page:list(pkg.get("pages"))){
   if(!Set.of("id","name","kind","objectType","options","layout","query","columns","pageSize","groupBy","valueField").containsAll(page.keySet()))throw ApiException.bad("Unsupported page property");
   identifier(page,"id",true);if(!page.containsKey("name"))throw ApiException.bad("Page requires a name");text(page,"name");if(!KINDS.contains(str(page,"kind")))throw ApiException.bad("Unsupported page kind");identifier(page,"objectType",false);
   if(page.containsKey("options"))object(page.get("options"));
   String root=rootType(pkg,page);Map<String,Object> rootDefinition=root.isBlank()?Map.of("fields",List.of()):type(pkg,root);fields(rootDefinition,page);
   var components=list(page.get("layout"));if(components.size()>1000)throw ApiException.bad("Page component limit exceeded");var ids=new HashSet<String>();
   if(components.isEmpty()&&!Set.of("tasks","report").contains(str(page,"kind"))&&root.isBlank())throw ApiException.bad("Object page requires a declared object type");
   for(var component:components){
    if(!Set.of("id","component","label","text","span","field","actionId","workflowId","readOnly","required","roles","binding").containsAll(component.keySet()))throw ApiException.bad("Unsupported page component property");
    if(!ids.add(identifier(component,"id",true)))throw ApiException.bad("Duplicate page component identifier");String kind=str(component,"component");if(!COMPONENTS.contains(kind))throw ApiException.bad("Unsupported page component");
    text(component,"label");text(component,"text");bool(component,"readOnly");bool(component,"required");range(component,"span",1,12);if(component.containsKey("roles"))ObjectPolicies.validateRoles(component.get("roles"));
    var binding=component.containsKey("binding")?object(component.get("binding")):Map.<String,Object>of();if(!BINDING_KEYS.containsAll(binding.keySet()))throw ApiException.bad("Unsupported page binding property");identifier(binding,"objectType",false);
    String bound=boundType(root,component);var definition=bound.isBlank()?Map.<String,Object>of("fields",List.of()):type(pkg,bound);fields(definition,binding);if(binding.containsKey("filter"))filter(definition,binding.get("filter"));
    if(binding.containsKey("aggregate")&&!Set.of("sum","avg","min","max","count").contains(str(binding,"aggregate")))throw ApiException.bad("Unsupported page aggregate");
    if(binding.containsKey("scope")&&!Set.of("all","selected").contains(str(binding,"scope")))throw ApiException.bad("Unsupported page data scope");range(binding,"precision",0,20);text(binding,"unit");if(str(binding,"unit").length()>100)throw ApiException.bad("Page unit label exceeds its limit");
    if(Set.of("field","table","chart","statistic","relation").contains(kind)&&bound.isBlank())throw ApiException.bad("Data component requires an object binding");
    if(kind.equals("field")&&!bound.equals(root))throw ApiException.bad("An editable field must use its page object; use a separate object form for another type");
    if(kind.equals("statistic")&&str(binding,"scope").equals("selected")&&!bound.equals(root))throw ApiException.bad("Selected-record statistics must use the selected page object type");
    String field=identifier(component,"field",kind.equals("field")||kind.equals("statistic")&&!str(binding,"aggregate").equals("count"));
    if(!field.isBlank()){var f=field(definition,field);if((kind.equals("chart")||kind.equals("statistic")&&!str(binding,"aggregate").equals("count"))&&!Set.of("number","integer").contains(str(f,"type")))throw ApiException.bad("Numeric page component requires a numeric field");}
    String action=identifier(component,"actionId",false),workflow=identifier(component,"workflowId",false);
    if(kind.equals("action")){if(action.isBlank()==workflow.isBlank())throw ApiException.bad("Action component requires exactly one action or workflow reference");var operation=list(pkg.get(action.isBlank()?"workflows":"actions")).stream().filter(a->str(a,"id").equals(action.isBlank()?workflow:action)).findFirst().orElseThrow(()->ApiException.bad("Page references an unknown operation"));String target=str(operation,"objectType");if(!target.isBlank()&&!target.equals(root))throw ApiException.bad("Object operation must use the selected page object type");}
    else if(!action.isBlank()||!workflow.isBlank())throw ApiException.bad("Operation references belong to an action component");
   }
  }
 }
}
