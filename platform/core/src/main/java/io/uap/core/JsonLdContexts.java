package io.uap.core;

import static io.uap.core.Json.*;
import java.util.*;

/** Local, immutable JSON-LD 1.1 contexts. An IRI is a name, never a download URL. */
final class JsonLdContexts {
 private JsonLdContexts() {}
 static void validate(Map<String,Object> pkg,Json json){
  var seen=new HashSet<String>();
  for(var locked:list(pkg.get("jsonLdContexts"))){
   if(!Set.of("id","version","digest","context").containsAll(locked.keySet()))throw ApiException.bad("Unknown JSON-LD context field");
   if(!seen.add(id(required(locked,"id"))))throw ApiException.bad("Duplicate JSON-LD context id");
   version(required(locked,"version"));
   var context=object(locked.get("context"));
   if(context.isEmpty()||context.size()>256||json.write(context).length()>100_000)throw ApiException.bad("JSON-LD context requires 1..256 local terms, at most 100 KB");
   if(!required(locked,"digest").matches("[a-f0-9]{64}")||!json.hash(json.write(context)).equals(str(locked,"digest")))throw new ApiException(400,"JSONLD_CONTEXT_DIGEST_MISMATCH","JSON-LD context digest does not match canonical UTF-8 content");
   for(var term:context.entrySet()){
    if(term.getKey().equals("@version")){if(!Objects.toString(term.getValue()).equals("1.1"))throw ApiException.bad("JSON-LD processing version must be 1.1");continue;}
    if(term.getKey().equals("@protected")){if(!(term.getValue() instanceof Boolean))throw ApiException.bad("JSON-LD @protected must be boolean");continue;}
    if(term.getKey().equals("@vocab")){OntologyBundleService.iri(Objects.toString(term.getValue(),""));continue;}
    if(term.getKey().startsWith("@")||term.getKey().isBlank())throw new ApiException(400,"JSONLD_CONTEXT_UNSAFE","JSON-LD context imports, base changes and scoped contexts are disabled");
    if(term.getValue() instanceof String text){if(text.isBlank()||text.startsWith("@")&&!Set.of("@id","@type").contains(text))throw ApiException.bad("JSON-LD aliases may reference only @id or @type");continue;}
    var definition=object(term.getValue());
    if(!Set.of("@id","@type","@prefix","@container").containsAll(definition.keySet())||!(definition.get("@id") instanceof String))throw new ApiException(400,"JSONLD_CONTEXT_UNSAFE","Use a flat local JSON-LD term definition with an explicit @id");
    if(str(definition,"@id").startsWith("@"))throw ApiException.bad("JSON-LD term IRIs must not alias directives");
    if(definition.containsKey("@type")&&!(definition.get("@type") instanceof String)||definition.containsKey("@prefix")&&!(definition.get("@prefix") instanceof Boolean)||definition.containsKey("@container")&&!Objects.equals(definition.get("@container"),"@set"))throw ApiException.bad("Unsupported local JSON-LD term option");
   }
  }
  if(seen.size()>32)throw ApiException.bad("At most 32 JSON-LD contexts per package");
 }
 static Map<String,Object> object(Object value){if(!(value instanceof Map<?,?>))throw ApiException.bad("JSON-LD context must be a local object");return map(value);}
 static Map<String,Object> select(Map<String,Object> pkg,Map<String,Object> ref,Json json){
  validate(pkg,json);
  var locked=available(pkg,json).stream().filter(c->str(c,"id").equals(required(ref,"id"))).findFirst().orElseThrow(()->ApiException.bad("JSON-LD context is not in this package"));
  if(!required(ref,"version").equals(str(locked,"version"))||!required(ref,"digest").equals(str(locked,"digest")))throw ApiException.conflict("JSON-LD context version or digest changed");
  return locked;
 }
 static List<Map<String,Object>> available(Map<String,Object> pkg,Json json){
  validate(pkg,json);var configured=list(pkg.get("jsonLdContexts"));if(!configured.isEmpty())return configured;
  // Compatibility view derived only from the fixed package, without rewriting its bytes or digest.
  String base="urn:uap:"+required(pkg,"id")+":";var context=new TreeMap<String,Object>();context.put("id","@id");context.put("type","@type");
  for(var type:list(pkg.get("objectTypes"))){String tid=required(type,"id");context.put("type_"+tid,Objects.toString(type.getOrDefault("classIri",base+tid)));
   for(var field:list(type.get("fields"))){String kind=str(field,"type"),datatype=switch(kind){case "number"->"decimal";case "integer"->"integer";case "boolean"->"boolean";case "date"->"date";default->"string";};String iri=Objects.toString(field.getOrDefault("propertyIri",base+Objects.toString(field.getOrDefault("propertyId",field.get("name")))));context.put("field_"+tid.length()+"_"+tid+"_"+required(field,"name"),Map.of("@id",iri,"@type",str(field,"refType").isBlank()?"http://www.w3.org/2001/XMLSchema#"+datatype:"@id"));}
  }
  if(context.size()>256)throw ApiException.bad("Configure explicit JSON-LD contexts for more than 256 generated terms");
  return List.of(Map.of("id","uap-objects","version","1.0.0","digest",json.hash(json.write(context)),"context",context));
 }
 static Map<String,Object> reference(Map<String,Object> locked){return Map.of("id",locked.get("id"),"version",locked.get("version"),"digest",locked.get("digest"));}
}
