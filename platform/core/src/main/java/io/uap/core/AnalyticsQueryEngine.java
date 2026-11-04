package io.uap.core;

import static io.uap.core.Json.*;
import java.math.BigDecimal;
import java.math.MathContext;
import java.time.LocalDate;
import java.util.*;
import java.util.function.Consumer;
import java.util.function.Predicate;

/** Small deterministic query algebra over an already-authorized immutable snapshot.
 * It deliberately accepts neither SQL nor an expression language. All paths are schema-checked.
 */
final class AnalyticsQueryEngine {
 static final int MAX_OBJECTS=50000, MAX_SOURCE_ROWS=10000, MAX_GROUPS=10000;
 static final Set<String> OPERATIONS=Set.of("count","sum","avg","min","max");
 static final Set<String> FILTERS=Set.of("eq","ne","gt","gte","lt","lte","contains","startsWith","in","isNull","isNotNull");
 static final Set<String> QUERY_KEYS=Set.of("snapshotId","objectType","fields","filters","parameters","groupBy","aggregates","metricRefs","orderBy","offset","limit");

 record Path(String key,String label,String type,List<String> names,List<String> types,String referenceTarget){}
 record Aggregate(String alias,String operation,Path path,String label){}
 record Filter(Path path,String operation,Object value){}
 record Sort(String key,boolean descending){}
 record Plan(String objectType,List<Path> fields,List<Path> groups,List<Aggregate> aggregates,List<Filter> filters,List<Sort> sorts,int offset,int limit){}

 static final class Model {
  final Map<String,Object> pkg;
  final Map<String,Map<String,Object>> definitions=new LinkedHashMap<>();
  final Map<String,Map<String,Map<String,Object>>> index=new LinkedHashMap<>();
  final Consumer<String> authorizeType;
  final Predicate<Map<String,Object>> readableField;
  Model(Map<String,Object> pkg,List<Map<String,Object>> objects,Consumer<String> authorizeType,Predicate<Map<String,Object>> readableField){
   this.pkg=pkg;this.authorizeType=authorizeType;this.readableField=readableField;
   for(var definition:list(pkg.get("objectTypes")))definitions.put(required(definition,"id"),definition);
   if(objects.size()>MAX_OBJECTS)throw limit("Snapshot exceeds the analytics object limit; use a smaller scoped snapshot");
   for(var object:objects){String type=required(object,"type"),id=required(object,"id");var bucket=index.computeIfAbsent(type,k->new LinkedHashMap<>());if(bucket.put(id,object)!=null)throw ApiException.conflict("Snapshot contains duplicate object identifiers");}
  }
  Map<String,Object> definition(String type){var result=definitions.get(type);if(result==null)throw ApiException.bad("Unknown analytics object type");authorizeType.accept(type);return result;}
  Path path(String root,String key){
   if(key==null||key.length()>500)throw ApiException.bad("Invalid field path");String[] parts=key.split("(?<!\\\\)\\.",-1);if(parts.length<1||parts.length>4)throw ApiException.bad("Field paths permit at most three relationships");
   var names=new ArrayList<String>();var types=new ArrayList<String>();var labels=new ArrayList<String>();String type=root,scalar="string",terminalTarget="";
   for(int i=0;i<parts.length;i++){
    var definition=definition(type);String part=parts[i].replace("\\.",".");types.add(type);names.add(part);
    if(part.equals("$id")){if(i!=parts.length-1)throw ApiException.bad("Record identifier cannot be traversed");labels.add("记录编号");scalar="string";continue;}
    if(!part.matches("[A-Za-z0-9_][A-Za-z0-9_.-]{0,119}"))throw ApiException.bad("Invalid analytics field name");
    var field=list(definition.get("fields")).stream().filter(f->str(f,"name").equals(part)).findFirst().orElseThrow(()->ApiException.bad("Unknown analytics field"));
    if(!readableField.test(field))throw new ApiException(403,"ANALYTICS_FIELD_DENIED","The selected field is not readable");
    labels.add(Objects.toString(field.getOrDefault("label",part)));scalar=Objects.toString(field.getOrDefault("type","string"));
    if(i<parts.length-1){type=str(field,"refType");if(type.isBlank())throw ApiException.bad("Only declared relationships may be traversed");}
    else if(!str(field,"refType").isBlank()){terminalTarget=str(field,"refType");definition(terminalTarget);}
   }
   return new Path(key,String.join(" / ",labels),scalar,List.copyOf(names),List.copyOf(types),terminalTarget);
  }
  Object value(Map<String,Object> root,Path path){
   Map<String,Object> object=root;
   for(int i=0;i<path.names.size();i++){
    if(object==null)return null;String name=path.names.get(i);Object value=name.equals("$id")?object.get("id"):map(object.get("values")).get(name);
    if(i==path.names.size()-1){if(!path.referenceTarget.isBlank()&&(value==null||!index.getOrDefault(path.referenceTarget,Map.of()).containsKey(value.toString())))return null;return value;}
    if(value==null)return null;if(!(value instanceof String))throw ApiException.conflict("Snapshot relationship must contain a scalar record identifier");
    object=index.getOrDefault(path.types.get(i+1),Map.of()).get(value.toString());
   }
   return null;
  }
  List<Map<String,Object>> source(String root){definition(root);var rows=new ArrayList<>(index.getOrDefault(root,Map.of()).values());if(rows.size()>MAX_SOURCE_ROWS)throw limit("Object type exceeds the analytics row limit; use a smaller scoped snapshot");return rows;}
 }

 static void keys(Map<String,Object> input,Set<String> allowed){if(!allowed.containsAll(input.keySet()))throw ApiException.bad("Unsupported analytics option");}
 static Map<String,Object> object(Object input,String name){if(!(input instanceof Map<?,?>))throw ApiException.bad(name+" must be an object");return map(input);}
 static List<String> strings(Object input,int max,String name){
  if(input==null)return List.of();if(!(input instanceof List<?> list)||list.size()>max||list.stream().anyMatch(v->!(v instanceof String)))throw ApiException.bad(name+" must be a bounded array of strings");
  var result=list.stream().map(Object::toString).toList();if(new HashSet<>(result).size()!=result.size())throw ApiException.bad("Duplicate "+name);return result;
 }
 static List<Map<String,Object>> objects(Object input,int max,String name){var result=list(input);if(result.size()>max)throw ApiException.bad(name+" exceeds its limit");return result;}
 static int integer(Object input,int fallback,int min,int max,String name){if(input==null)return fallback;try{int n=new BigDecimal(input.toString()).intValueExact();if(n<min||n>max)throw new ArithmeticException();return n;}catch(RuntimeException e){throw ApiException.bad("Invalid "+name);}}
 static ApiException limit(String message){return new ApiException(422,"ANALYTICS_LIMIT_EXCEEDED",message);}
 static String columnKey(String value){if(!value.matches("[A-Za-z$][A-Za-z0-9_.:@$-]{0,199}"))throw ApiException.bad("Invalid aggregate alias");return value;}
 static BigDecimal decimal(Object value){
  if(!(value instanceof Number))throw ApiException.bad("A numeric value is required");try{var d=new BigDecimal(value.toString());if(d.precision()>1000||Math.abs((long)d.scale())>1000)throw ApiException.bad("Number exceeds the analytics precision limit");return d;}catch(NumberFormatException e){throw ApiException.bad("Number must be finite");}
 }
 static void scalar(Object value,String type){
  if(value==null)return;
  switch(type){
   case "number","integer"->{var number=decimal(value);if(type.equals("integer")&&number.stripTrailingZeros().scale()>0)throw ApiException.bad("An integer filter value is required");}
   case "boolean"->{if(!(value instanceof Boolean))throw ApiException.bad("A boolean filter value is required");}
   case "date"->{if(!(value instanceof String text)||text.length()!=10)throw ApiException.bad("A date filter value is required");try{LocalDate.parse(text);}catch(RuntimeException e){throw ApiException.bad("A valid ISO date is required");}}
   default->{if(!(value instanceof String text)||text.length()>4000)throw ApiException.bad("A bounded text filter value is required");}
  }
 }
 static Object filterScalar(Object value,String type){
  if(value==null)return null;
  if(Set.of("number","integer").contains(type)&&value instanceof String text){
   if(text.length()>1100||!text.matches("-?(0|[1-9][0-9]*)(\\.[0-9]+)?"))throw ApiException.bad("A decimal filter value is required");
   value=new BigDecimal(text);
  }
  scalar(value,type);return value;
 }
 static Plan compile(Model model,Map<String,Object> query,boolean allowUnboundParameters){
  keys(query,QUERY_KEYS);String root=id(required(query,"objectType"));model.definition(root);
  var fields=strings(query.get("fields"),30,"fields").stream().map(f->model.path(root,f)).toList();
  var groups=strings(query.get("groupBy"),5,"groupBy").stream().map(f->model.path(root,f)).toList();
  var aggregates=new ArrayList<Aggregate>();var columns=new HashSet<String>();
  for(var group:groups)columns.add(group.key);
  for(var item:objects(query.get("aggregates"),20,"aggregates")){
   keys(item,Set.of("alias","operation","field","label"));String op=required(item,"operation");if(!OPERATIONS.contains(op))throw ApiException.bad("Unsupported aggregate operation");String alias=columnKey(required(item,"alias"));if(!columns.add(alias))throw ApiException.bad("Duplicate output column");
   Path path=str(item,"field").isBlank()?null:model.path(root,required(item,"field"));if(path==null&&!op.equals("count"))throw ApiException.bad("This aggregate requires a field");
   if(path!=null&&Set.of("sum","avg").contains(op)&&!Set.of("number","integer").contains(path.type))throw ApiException.bad("Sum and average require numeric fields");
   String label=Objects.toString(item.getOrDefault("label",alias));if(label.length()>200)throw ApiException.bad("Aggregate label is too long");aggregates.add(new Aggregate(alias,op,path,label));
  }
  boolean grouped=!groups.isEmpty()||!aggregates.isEmpty();
  if(!grouped&&fields.isEmpty())throw ApiException.bad("Select at least one field");
  if(grouped&&fields.stream().anyMatch(f->groups.stream().noneMatch(g->g.key.equals(f.key))))throw ApiException.bad("Grouped queries may only select grouping fields");
  if(!grouped){for(var field:fields)if(!columns.add(field.key))throw ApiException.bad("Duplicate output column");}
  var params=query.containsKey("parameters")?object(query.get("parameters"),"parameters"):Map.<String,Object>of();if(params.size()>20)throw ApiException.bad("Too many query parameters");
  var filters=new ArrayList<Filter>();var usedParams=new HashSet<String>();
  for(var item:objects(query.get("filters"),20,"filters")){
   keys(item,Set.of("field","op","value","parameter"));Path field=model.path(root,required(item,"field"));String op=required(item,"op");if(!FILTERS.contains(op))throw ApiException.bad("Unsupported filter operation");
   if(Set.of("contains","startsWith").contains(op)&&!field.type.equals("string"))throw ApiException.bad("Text matching requires a text field");
   if(Set.of("gt","gte","lt","lte").contains(op)&&field.type.equals("boolean"))throw ApiException.bad("Boolean fields cannot be ordered");
   Object value=item.get("value");boolean unbound=false;
   if(item.containsKey("parameter")){
    if(item.containsKey("value")||Set.of("isNull","isNotNull").contains(op))throw ApiException.bad("Parameter filter is ambiguous");String parameter=id(required(item,"parameter"));usedParams.add(parameter);
    if(!params.containsKey(parameter)){if(!allowUnboundParameters)throw ApiException.bad("A query parameter is missing");unbound=true;}else value=params.get(parameter);
   }else if(!item.containsKey("value")&&!Set.of("isNull","isNotNull").contains(op))throw ApiException.bad("Filter value is missing");
   if(Set.of("isNull","isNotNull").contains(op)){if(item.containsKey("value"))throw ApiException.bad("Null checks do not accept a value");}
   else if(!unbound){
    if(op.equals("in")){if(!(value instanceof List<?> values)||values.isEmpty()||values.size()>100)throw ApiException.bad("IN requires between one and 100 values");value=values.stream().map(candidate->filterScalar(candidate,field.type)).toList();}
    else{value=filterScalar(value,field.type);if(value==null&&!Set.of("eq","ne").contains(op))throw ApiException.bad("Use a null check for missing values");}
   }
   filters.add(new Filter(field,op,value));
  }
  if(!usedParams.containsAll(params.keySet()))throw ApiException.bad("Unused query parameters are not allowed");
  var sorts=new ArrayList<Sort>();for(var item:objects(query.get("orderBy"),5,"orderBy")){
   keys(item,Set.of("field","direction"));String key=required(item,"field"),direction=Objects.toString(item.getOrDefault("direction","asc"));if(!columns.contains(key)||!Set.of("asc","desc").contains(direction))throw ApiException.bad("Sort must reference an output column and valid direction");sorts.add(new Sort(key,direction.equals("desc")));
  }
  return new Plan(root,fields,groups,List.copyOf(aggregates),List.copyOf(filters),List.copyOf(sorts),integer(query.get("offset"),0,0,1000000,"offset"),integer(query.get("limit"),100,1,1000,"limit"));
 }
 static int compare(Object a,Object b){if(a==null)return b==null?0:1;if(b==null)return -1;if(a instanceof Number&&b instanceof Number)return decimal(a).compareTo(decimal(b));if(a instanceof Boolean&&b instanceof Boolean)return Boolean.compare((Boolean)a,(Boolean)b);return a.toString().compareTo(b.toString());}
 static boolean equal(Object a,Object b){return a instanceof Number&&b instanceof Number?decimal(a).compareTo(decimal(b))==0:Objects.equals(a,b);}
 static boolean matches(Object actual,Filter filter){
  Object expected=filter.value;String op=filter.operation;
  if(op.equals("isNull"))return actual==null;if(op.equals("isNotNull"))return actual!=null;
  if(op.equals("eq"))return equal(actual,expected);if(op.equals("ne"))return expected==null?actual!=null:actual!=null&&!equal(actual,expected);
  if(actual==null)return false;
  return switch(op){case "in"->((List<?>)expected).stream().anyMatch(v->v!=null&&equal(actual,v));case "contains"->actual.toString().contains(expected.toString());case "startsWith"->actual.toString().startsWith(expected.toString());case "gt"->compare(actual,expected)>0;case "gte"->compare(actual,expected)>=0;case "lt"->compare(actual,expected)<0;case "lte"->compare(actual,expected)<=0;default->false;};
 }
 static final class Accumulator {
  long count=0;BigDecimal sum=BigDecimal.ZERO;Object edge;
  void add(Aggregate aggregate,Object value){
   if(aggregate.path==null||value!=null)count++;
   if(value==null)return;
   switch(aggregate.operation){case "sum","avg"->sum=sum.add(decimal(value));case "min"->{if(edge==null||compare(value,edge)<0)edge=value;}case "max"->{if(edge==null||compare(value,edge)>0)edge=value;}default->{}}
  }
  Object result(Aggregate aggregate){return switch(aggregate.operation){case "count"->count;case "sum"->count==0?null:sum;case "avg"->count==0?null:sum.divide(BigDecimal.valueOf(count),MathContext.DECIMAL128);default->edge;};}
 }
 static Map<String,Object> execute(Model model,Plan plan){
  var source=model.source(plan.objectType);var matched=new ArrayList<Map<String,Object>>();for(var object:source){boolean accepted=true;for(var filter:plan.filters)if(!matches(model.value(object,filter.path),filter)){accepted=false;break;}if(accepted)matched.add(object);}
  var rows=new ArrayList<Map<String,Object>>();var columns=new ArrayList<Map<String,Object>>();boolean grouped=!plan.groups.isEmpty()||!plan.aggregates.isEmpty();
  if(grouped){
   var buckets=new LinkedHashMap<List<Object>,List<Accumulator>>();
   // A scalar aggregate over zero rows still returns one row, with count=0 and unknown sums.
   if(plan.groups.isEmpty())buckets.put(List.of(),plan.aggregates.stream().map(a->new Accumulator()).toList());
   for(var object:matched){var key=new ArrayList<Object>();for(var field:plan.groups){Object value=model.value(object,field);key.add(value instanceof Number?decimal(value).stripTrailingZeros():value);}var states=buckets.computeIfAbsent(key,k->plan.aggregates.stream().map(a->new Accumulator()).toList());if(buckets.size()>MAX_GROUPS)throw limit("Query creates too many groups; narrow the conditions");for(int i=0;i<states.size();i++){var aggregate=plan.aggregates.get(i);states.get(i).add(aggregate,aggregate.path==null?null:model.value(object,aggregate.path));}}
   for(var bucket:buckets.entrySet()){var row=new LinkedHashMap<String,Object>();for(int i=0;i<plan.groups.size();i++)row.put(plan.groups.get(i).key,bucket.getKey().get(i));for(int i=0;i<plan.aggregates.size();i++)row.put(plan.aggregates.get(i).alias,bucket.getValue().get(i).result(plan.aggregates.get(i)));rows.add(row);}
   for(var field:plan.groups)columns.add(Map.of("key",field.key,"label",field.label,"type",field.type));
   for(var aggregate:plan.aggregates)columns.add(Map.of("key",aggregate.alias,"label",aggregate.label,"type",Set.of("count","sum","avg").contains(aggregate.operation)?"number":aggregate.path.type));
  }else{
   for(var field:plan.fields)columns.add(Map.of("key",field.key,"label",field.label,"type",field.type));for(var object:matched){var row=new LinkedHashMap<String,Object>();for(var field:plan.fields)row.put(field.key,model.value(object,field));rows.add(row);}
  }
  if(!plan.sorts.isEmpty())rows.sort((a,b)->{for(var sort:plan.sorts){int n=compare(a.get(sort.key),b.get(sort.key));if(n!=0)return sort.descending?-n:n;}return 0;});
  int total=rows.size(),from=Math.min(plan.offset,total),to=Math.min(total,from+plan.limit);var out=new LinkedHashMap<String,Object>();out.put("columns",columns);out.put("rows",new ArrayList<>(rows.subList(from,to)));out.put("totalRows",total);out.put("rowCount",to-from);out.put("sourceCount",matched.size());out.put("offset",plan.offset);out.put("limit",plan.limit);out.put("hasMore",to<total);out.put("complete",true);return out;
 }
}
