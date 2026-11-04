package ai.uap.semantic;

import com.apicatalog.jsonld.*;
import com.apicatalog.jsonld.document.JsonDocument;
import com.fasterxml.jackson.databind.SerializationFeature;
import java.io.StringReader;
import java.math.*;
import java.net.URI;
import java.util.*;
import org.apache.jena.query.*;
import org.apache.jena.rdf.model.*;
import org.apache.jena.riot.*;
import org.apache.jena.riot.lang.LangJSONLD11;
import org.apache.jena.vocabulary.RDF;

/** JSON-LD is an exchange syntax; RDF/OWL, SHACL and object policies keep their existing roles. */
final class JsonLdExchange {
 static final String XSD="http://www.w3.org/2001/XMLSchema#";
 private JsonLdExchange() {}
 static Map<String,Object> map(Object x){return OntologyEngine.map(x);}
 static List<Map<String,Object>> maps(Object x){return OntologyEngine.maps(x);}
 static String s(Map<String,Object> x,String k){return Json.string(x,k);}
 static String canonical(Object value)throws Exception{return Json.MAPPER.copy().enable(SerializationFeature.ORDER_MAP_ENTRIES_BY_KEYS).writeValueAsString(value);}
 static String digest(Object value)throws Exception{return OntologyEngine.hash(canonical(value));}
 static JsonLdOptions options(){
  var options=new JsonLdOptions((url,ignored)->{throw new JsonLdError(JsonLdErrorCode.LOADING_REMOTE_CONTEXT_FAILED,"External JSON-LD documents are disabled");});
  options.setProcessingMode(JsonLdVersion.V1_1);options.setOrdered(true);options.setCompactToRelative(false);
  options.setUndefinedTermsPolicy(JsonLdOptions.ProcessingPolicy.Fail);
  return options;
 }
 static Map<String,Object> context(Map<String,Object> locked)throws Exception{
  var context=map(locked.get("context"));
  if(context.isEmpty()||context.size()>256||canonical(context).length()>100_000||!digest(context).equals(s(locked,"digest")))throw new IllegalArgumentException("Invalid locked context");
  for(var entry:context.entrySet()){
   String key=entry.getKey();Object value=entry.getValue();
   if(key.equals("@version")){if(!value.toString().equals("1.1"))throw new IllegalArgumentException("JSON-LD 1.1 required");continue;}
   if(key.equals("@protected")){if(!(value instanceof Boolean))throw new IllegalArgumentException("Invalid @protected");continue;}
   if(key.equals("@vocab")){absolute(value.toString());continue;}
   if(key.startsWith("@")||key.isBlank())throw new IllegalArgumentException("Context directive disabled");
   if(value instanceof String text){if(text.isBlank()||text.startsWith("@")&&!Set.of("@id","@type").contains(text))throw new IllegalArgumentException("Context directive aliases disabled");continue;}
   var term=map(value);if(!(term.get("@id") instanceof String)||!Set.of("@id","@type","@prefix","@container").containsAll(term.keySet()))throw new IllegalArgumentException("Only flat local terms are supported");
   if(s(term,"@id").startsWith("@"))throw new IllegalArgumentException("Context directive aliases disabled");
   if(term.containsKey("@type")&&!(term.get("@type") instanceof String)||term.containsKey("@prefix")&&!(term.get("@prefix") instanceof Boolean)||term.containsKey("@container")&&!Objects.equals(term.get("@container"),"@set"))throw new IllegalArgumentException("Invalid local term option");
  }
  // Compile the context even for empty inputs; malformed or recursive mappings must fail now.
  JsonLd.expand(JsonDocument.of(new StringReader(canonical(Map.of("@context",context))))).options(options()).get();
  return context;
 }
 static void documentGuard(Object value,Map<String,Object> context,int depth)throws Exception{
  if(depth>32)throw new IllegalArgumentException("JSON-LD nesting exceeds 32");
  if(value instanceof Map<?,?> raw){for(var entry:raw.entrySet()){
   String key=entry.getKey().toString();
   if(key.equals("@context")){if(depth!=0||!canonical(entry.getValue()).equals(canonical(context)))throw new IllegalArgumentException("Document context must match the locked local context");continue;}
   if(key.startsWith("@")&&!Set.of("@id","@type","@value","@language","@graph","@list","@set","@index").contains(key))throw new IllegalArgumentException("Unknown or dynamic JSON-LD directive disabled");
   documentGuard(entry.getValue(),context,depth+1);
  }}else if(value instanceof List<?> values){for(Object item:values)documentGuard(item,context,depth+1);}
 }
 static Dataset read(Object document,Map<String,Object> locked)throws Exception{
  var context=context(locked);if(!(document instanceof Map<?,?>)&&!(document instanceof List<?>))throw new IllegalArgumentException("JSON-LD object or array required");
  String text=canonical(document);if(text.getBytes(java.nio.charset.StandardCharsets.UTF_8).length>2_000_000)throw new IllegalArgumentException("JSON-LD import exceeds 2 MB");
  documentGuard(document,context,0);
  // Wrapping an array also makes the selected local context apply to every node.
  Object exact=lexicalNumbers(document,context,"");
  Object prepared=exact instanceof Map<?,?>?new LinkedHashMap<>(map(exact)):new LinkedHashMap<>(Map.of("@graph",exact));
  map(prepared).put("@context",context);
  Dataset data=DatasetFactory.createTxnMem();
  RDFParser.fromString(canonical(prepared)).lang(Lang.JSONLD11).strict(true).set(LangJSONLD11.JSONLD_OPTIONS,options()).parse(data);
  if(data.asDatasetGraph().stream().limit(50_001).count()>50_000)throw new IllegalArgumentException("JSON-LD triple limit exceeded");
  data.asDatasetGraph().stream().forEach(q->{for(var node:List.of(q.getSubject(),q.getPredicate(),q.getObject()))if(node.isURI())absolute(node.getURI());if(!q.isDefaultGraph()&&q.getGraph().isURI())absolute(q.getGraph().getURI());});
  return data;
 }
 // JSON-LD libraries may pass native JSON numbers through doubleValue(). Use the
 // equivalent typed lexical value before expansion or compaction, preserving RDF semantics.
 static Object lexicalNumbers(Object value,Map<String,Object> context,String inheritedType){
  if(value instanceof Number n){var decimal=new BigDecimal(n.toString());if(Math.abs((long)decimal.scale())>1000||decimal.precision()>1000)throw new IllegalArgumentException("Numeric precision or exponent exceeds the exchange limit");String type=inheritedType;if(type.isBlank())type=XSD+(decimal.stripTrailingZeros().scale()>0?"double":"integer");String lexical=type.equals(XSD+"integer")?decimal.toBigIntegerExact().toString():decimal.toPlainString();return Map.of("@value",lexical,"@type",type);}
  if(value instanceof List<?> values)return values.stream().map(v->lexicalNumbers(v,context,inheritedType)).toList();
  if(!(value instanceof Map<?,?>))return value;
  var original=map(value);var result=new LinkedHashMap<String,Object>();
  for(var entry:original.entrySet()){
   String key=entry.getKey();Object item=entry.getValue();
   if(key.equals("@context")){result.put(key,item);continue;}
   if(key.equals("@value")&&item instanceof Number n){var typed=map(lexicalNumbers(n,context,Objects.toString(original.getOrDefault("@type",inheritedType))));result.put(key,typed.get("@value"));if(!original.containsKey("@type"))result.put("@type",typed.get("@type"));continue;}
   String type=s(map(context.get(key)),"@type");result.put(key,lexicalNumbers(item,context,type.startsWith("@")?"":type));
  }
  return result;
 }
 static void absolute(String value){if(!URI.create(value).isAbsolute()||value.matches(".*[<>\\s\"{}].*"))throw new IllegalArgumentException("Absolute RDF IRI required");}
 static String typeIri(Map<String,Object> type,String base){return Objects.toString(type.getOrDefault("classIri",base+s(type,"id")));}
 static String propertyIri(Map<String,Object> field,String base){return Objects.toString(field.getOrDefault("propertyIri",base+Objects.toString(field.getOrDefault("propertyId",field.get("name")))));}
 static String objectId(Resource subject,String base,String type){String prefix=base+type+"/";if(!subject.isURIResource()||!subject.getURI().startsWith(prefix))throw new IllegalArgumentException("Object IRI must use the package's canonical type/id namespace");String id=subject.getURI().substring(prefix.length());if(!id.matches("[A-Za-z0-9][A-Za-z0-9_.-]{0,119}"))throw new IllegalArgumentException("Invalid object identifier");return id;}
 static Object literal(RDFNode node,String type){
  if(!node.isLiteral())throw new IllegalArgumentException("A scalar literal is required");var value=node.asLiteral();String lexical=value.getLexicalForm(),datatype=value.getDatatypeURI();
  if(!value.getLanguage().isEmpty())throw new IllegalArgumentException("Language-tagged strings require a separate configured field");
  if(type.equals("string")){if(!(XSD+"string").equals(datatype))throw new IllegalArgumentException("String datatype mismatch");return lexical;}
  if(type.equals("date")){if(!(XSD+"date").equals(datatype))throw new IllegalArgumentException("Date datatype mismatch");java.time.LocalDate.parse(lexical);return lexical;}
  if(type.equals("boolean")){if(!(XSD+"boolean").equals(datatype)||!Set.of("true","false","1","0").contains(lexical))throw new IllegalArgumentException("Boolean datatype mismatch");return Set.of("true","1").contains(lexical);}
  if(!Set.of(XSD+"integer",XSD+"decimal",XSD+"double").contains(datatype))throw new IllegalArgumentException("Numeric datatype mismatch");
  var number=new BigDecimal(lexical);return type.equals("integer")?number.toBigIntegerExact():number;
 }
 static Map<String,Object> decode(Map<String,Object> request)throws Exception{
  var pkg=map(request.get("package"));String base="urn:uap:"+s(pkg,"id")+":";var data=read(request.get("document"),map(request.get("context")));
  if(data.listNames().hasNext())throw new IllegalArgumentException("Business object import requires a default graph; named graphs belong in an ontology bundle");
  Model model=data.getDefaultModel();var objects=new ArrayList<Map<String,Object>>();
  for(Resource subject:model.listSubjects().toSet().stream().sorted(Comparator.comparing(Resource::toString)).toList()){
   var types=model.listObjectsOfProperty(subject,RDF.type).toList();if(types.size()!=1||!types.getFirst().isURIResource())throw new IllegalArgumentException("Each imported object needs exactly one declared business type");
   var matches=maps(pkg.get("objectTypes")).stream().filter(t->typeIri(t,base).equals(types.getFirst().asResource().getURI())).toList();
   if(matches.size()!=1)throw new IllegalArgumentException("Type IRI must resolve to exactly one declared object type");var type=matches.getFirst();String id=objectId(subject,base,s(type,"id"));
   var values=new LinkedHashMap<String,Object>();var declared=new HashMap<String,Map<String,Object>>();
   for(var field:maps(type.get("fields")))if(declared.putIfAbsent(propertyIri(field,base),field)!=null)throw new IllegalArgumentException("Ambiguous property mapping");
   for(var statement:model.listStatements(subject,null,(RDFNode)null).toList()){
    if(statement.getPredicate().equals(RDF.type))continue;var field=declared.get(statement.getPredicate().getURI());if(field==null)throw new IllegalArgumentException("Unmapped property; refusing silent data loss");
    Object value=s(field,"refType").isBlank()?literal(statement.getObject(),s(field,"type")):objectId(statement.getResource(),base,s(field,"refType"));
    if(values.putIfAbsent(s(field,"name"),value)!=null)throw new IllegalArgumentException("Multiple values for a scalar field");
   }
   objects.add(Map.of("id",id,"type",s(type,"id"),"values",values));
  }
  if(objects.isEmpty()||objects.size()>1000)throw new IllegalArgumentException("Import requires 1..1000 objects");
  return Map.of("objects",objects,"tripleCount",model.size(),"sourceDigest",digest(request.get("document")),"contextDigest",s(map(request.get("context")),"digest"));
 }
 static Map<String,Object> validateContexts(Map<String,Object> request)throws Exception{
  var manifest=new ArrayList<Map<String,Object>>();var seen=new HashSet<String>();
  for(var locked:maps(request.get("contexts"))){if(!seen.add(s(locked,"id")))throw new IllegalArgumentException("Duplicate context id");context(locked);manifest.add(Map.of("id",s(locked,"id"),"version",s(locked,"version"),"digest",s(locked,"digest")));}
  return Map.of("valid",true,"contexts",manifest,"networkAccess",false);
 }
 static Map<String,Object> encode(Map<String,Object> request)throws Exception{
  var locked=map(request.get("context"));var context=context(locked);
  Dataset data=DatasetFactory.createTxnMem();RDFParser.fromString(s(request,"turtle")).lang(Lang.TURTLE).parse(data.getDefaultModel());
  if(data.getDefaultModel().size()>50_000)throw new IllegalArgumentException("JSON-LD export triple limit exceeded");
  String expanded=RDFWriter.source(data).format(RDFFormat.JSONLD11_FLAT).asString();
  Object exact=Json.MAPPER.readerFor(Object.class).with(com.fasterxml.jackson.databind.DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).readValue(expanded);
  var output=JsonLd.compact(JsonDocument.of(new StringReader(canonical(lexicalNumbers(exact,context,"")))),JsonDocument.of(new StringReader(canonical(Map.of("@context",context))))).options(options()).get();
  var document=Json.MAPPER.readValue(output.toString(),Map.class);
  return Map.of("document",document,"documentDigest",digest(document),"tripleCount",data.getDefaultModel().size(),"contextDigest",s(locked,"digest"));
 }
}
