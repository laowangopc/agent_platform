package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.math.BigDecimal;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.apache.jena.query.DatasetFactory;
import org.apache.jena.riot.*;

class JsonLdExchangeTest {
 @Test void localContextNeverFetchesDocumentsOrIris()throws Exception{
  var hits=new java.util.concurrent.atomic.AtomicInteger();
  var server=com.sun.net.httpserver.HttpServer.create(new java.net.InetSocketAddress("127.0.0.1",0),0);
  server.createContext("/",request->{hits.incrementAndGet();request.sendResponseHeaders(200,2);request.getResponseBody().write("{}".getBytes(java.nio.charset.StandardCharsets.UTF_8));request.close();});server.start();
  try{
   String url="http://127.0.0.1:"+server.getAddress().getPort()+"/context";
   var remote=document();remote.put("@context",url);assertThrows(Exception.class,()->JsonLdExchange.read(remote,context()));
   assertThrows(Exception.class,()->com.apicatalog.jsonld.JsonLd.expand(java.net.URI.create(url)).options(JsonLdExchange.options()).get());
   var local=document();local.put("parent",url);assertFalse(JsonLdExchange.read(local,context()).getDefaultModel().isEmpty());assertEquals(0,hits.get());
  }finally{server.stop(0);}
 }
 static final String BASE="urn:uap:exchange-test:";
 Map<String,Object> context()throws Exception{
  var c=Map.of("id","@id","type","@type","Customer","urn:test:Customer","name","urn:test:name","amount",Map.of("@id","urn:test:amount","@type",JsonLdExchange.XSD+"decimal"),"active",Map.of("@id","urn:test:active","@type",JsonLdExchange.XSD+"boolean"),"asOf",Map.of("@id","urn:test:asOf","@type",JsonLdExchange.XSD+"date"),"parent",Map.of("@id","urn:test:parent","@type","@id"));
  return Map.of("id","test-context","version","1.0.0","digest",JsonLdExchange.digest(c),"context",c);
 }
 Map<String,Object> pkg(){return Map.of("id","exchange-test","objectTypes",List.of(Map.of("id","Customer","classIri","urn:test:Customer","fields",List.of(Map.of("name","name","type","string","propertyIri","urn:test:name"),Map.of("name","amount","type","number","propertyIri","urn:test:amount"),Map.of("name","active","type","boolean","propertyIri","urn:test:active"),Map.of("name","asOf","type","date","propertyIri","urn:test:asOf"),Map.of("name","parent","type","string","refType","Customer","propertyIri","urn:test:parent")))));}
 Map<String,Object> document(){return new LinkedHashMap<>(Map.of("id",BASE+"Customer/child","type","Customer","name","客户甲","amount","123456789012345678.123456789","active",true,"asOf","2026-10-29","parent",BASE+"Customer/parent"));}
 @Test void preciseScalarsDatesAndObjectLinksRoundTripWithoutInference()throws Exception{
  var context=context();var input=document();var decoded=JsonLdExchange.decode(Map.of("package",pkg(),"context",context,"document",input));var object=OntologyEngine.maps(decoded.get("objects")).getFirst();var values=OntologyEngine.map(object.get("values"));assertEquals("客户甲",values.get("name"));assertEquals(new BigDecimal("123456789012345678.123456789"),values.get("amount"));assertEquals("parent",values.get("parent"));assertEquals(true,values.get("active"));assertEquals("2026-10-29",values.get("asOf"));
  var dataset=JsonLdExchange.read(input,context);String turtle=OntologyEngine.ttl(dataset.getDefaultModel());var exported=JsonLdExchange.encode(Map.of("context",context,"turtle",turtle));var restored=JsonLdExchange.read(exported.get("document"),context);assertTrue(dataset.getDefaultModel().isIsomorphicWith(restored.getDefaultModel()));assertEquals(6L,exported.get("tripleCount"));assertEquals(context.get("digest"),exported.get("contextDigest"));
 }
 @Test void remoteNestedAndChangedContextsAreRejected()throws Exception{
  var original=context();for(Object unsafe:List.of("http://127.0.0.1:1/secret","file:///C:/secret",Map.of("name","urn:forged:name"),List.of(original.get("context"),"https://example.invalid/context"))){var d=document();d.put("@context",unsafe);assertThrows(Exception.class,()->JsonLdExchange.read(d,original));}
  var d=document();d.put("parent",Map.of("@id",BASE+"Customer/parent","@context",original.get("context")));assertThrows(Exception.class,()->JsonLdExchange.read(d,original));
 }
 @Test void contextImportsAndDigestTamperingFailBeforeParsing()throws Exception{
  var ctx=new LinkedHashMap<>(context());ctx.put("digest","0".repeat(64));assertThrows(Exception.class,()->JsonLdExchange.context(ctx));
  var unsafe=Map.of("@import","https://example.invalid/context");ctx.put("context",unsafe);ctx.put("digest",JsonLdExchange.digest(unsafe));assertThrows(Exception.class,()->JsonLdExchange.context(ctx));
 }
 @Test void unknownKeysTypesMultipleScalarValuesAndForeignIdsCannotDisappear()throws Exception{
  var context=context();for(var patch:List.of(Map.of("@unmapped","lost"),Map.of("unmapped","lost"),Map.of("type","urn:test:Unmapped"),Map.of("amount",List.of(1,2)),Map.of("id","urn:foreign:Customer/child"),Map.of("amount",Map.of("@value","text","@type",JsonLdExchange.XSD+"string")))){
   var input=document();input.putAll(patch);assertThrows(Exception.class,()->JsonLdExchange.decode(Map.of("package",pkg(),"context",context,"document",input)));
  }
 }
 @Test void namedGraphsArePreservedByDatasetReaderButDeniedForObjectImport()throws Exception{
  var doc=Map.of("@id","urn:test:research","@graph",List.of(document()));var context=context();var data=JsonLdExchange.read(doc,context);assertTrue(data.containsNamedModel("urn:test:research"));assertThrows(Exception.class,()->JsonLdExchange.decode(Map.of("package",pkg(),"context",context,"document",doc)));
 }
 @Test void lockedBundleAboxRetainsNamedGraphsSourceAndContextManifest()throws Exception{
  var locked=context();var doc=Map.of("@id","urn:test:research","@graph",List.of(document()));String content=JsonLdExchange.canonical(doc),schema="<urn:test:Customer> a <http://www.w3.org/2002/07/owl#Class> .";
  var definition=Map.of("asOf","2026-10-29","jsonLdContexts",List.of(locked),"files",List.of(Map.of("path","schema/test.ttl","content",schema,"sha256",OntologyEngine.hash(schema)),Map.of("path","abox/test.jsonld","content",content,"sha256",OntologyEngine.hash(content),"contextId","test-context")));
  var result=OntologyEngine.compile(Map.of("definition",definition));var data=OntologyEngine.dataset(result.get("datasetTrig").toString());assertEquals(6L,data.getNamedModel("urn:test:research").size());assertEquals(locked.get("digest"),OntologyEngine.maps(result.get("jsonLdContextManifest")).getFirst().get("digest"));assertEquals(2,OntologyEngine.maps(result.get("sourceManifest")).size());
 }
}
