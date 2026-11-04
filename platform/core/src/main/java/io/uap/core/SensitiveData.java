package io.uap.core;
import static io.uap.core.Json.*;
import java.util.*;

/** Business field policy comes from the pinned package/template, never hard-coded bank names. */
final class SensitiveData {
 static List<String> fields(Map<String,Object> pkg){var names=new TreeSet<String>();for(var type:list(pkg.get("objectTypes")))for(var field:list(type.get("fields")))if(Boolean.TRUE.equals(field.get("sensitive")))names.add(required(field,"name"));return new ArrayList<>(names);}
 @SuppressWarnings("unchecked") static Map<String,Object> mask(Map<String,Object> value,Map<String,Object> context){var fields=new HashSet<String>();for(Object field:PlatformService.array(context.get("sensitiveFieldNames")))fields.add(field.toString().toLowerCase(Locale.ROOT));var values=new TreeSet<String>(Comparator.comparingInt(String::length).reversed().thenComparing(Comparator.naturalOrder()));collect(value,fields,values,false);return (Map<String,Object>)walk(value,fields,values);}
 static void collect(Object value,Set<String> fields,Set<String> values,boolean sensitive){if(value instanceof Map<?,?> source){for(var item:source.entrySet())collect(item.getValue(),fields,values,sensitive||fields.contains(item.getKey().toString().toLowerCase(Locale.ROOT)));}else if(value instanceof Collection<?> source){for(Object item:source)collect(item,fields,values,sensitive);}else if(sensitive&&value instanceof String text&&!text.isBlank()&&!text.equals("[REDACTED]"))values.add(text);}
 static Object walk(Object value,Set<String> fields,Set<String> values){if(value instanceof Map<?,?> source){var out=new LinkedHashMap<String,Object>();for(var item:source.entrySet()){String key=item.getKey().toString();out.put(key,fields.contains(key.toLowerCase(Locale.ROOT))?"[REDACTED]":walk(item.getValue(),fields,values));}return out;}if(value instanceof List<?> source)return source.stream().map(v->walk(v,fields,values)).toList();if(value instanceof String text){for(String sensitive:values)text=text.replace(sensitive,"[REDACTED]");return text;}return value;}
}
