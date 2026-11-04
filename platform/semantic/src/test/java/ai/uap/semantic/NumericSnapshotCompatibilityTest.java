package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.net.URI;
import java.net.http.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;
import org.junit.jupiter.api.Test;

/** Uses Core-generated Turtle, then the current real isolated Jena/OWLAPI/HermiT snapshot path. */
class NumericSnapshotCompatibilityTest {
 static final String TOKEN="numeric-synthetic-service-token";
 static final String XSD="http://www.w3.org/2001/XMLSchema#";
 @Test void actualCoreNumericTurtleIsReadyAndQueryableWithoutChangingOntologyRules()throws Exception{
  Path input=Path.of(System.getProperty("uap.numeric-turtle-input","../core/target/numeric-turtle-regression"));
  assertTrue(Files.isRegularFile(input.resolve("manifest.json")),"Run Core NumericTurtleLexicalTest before Semantic compatibility; a missing producer fixture is not a pass");
  var manifest=Json.MAPPER.readValue(Files.readString(input.resolve("manifest.json")),Map.class);
  assertEquals("io.uap.core.NumericTurtleLexicalTest",manifest.get("producerClass"));
  Path work=Path.of(System.getProperty("uap.numeric-semantic-work","target/numeric-semantic-regression"));Files.createDirectories(work);Path temporary=Files.createTempDirectory(work,"snapshot-");
  try(var server=new SemanticServer(0,temporary,TOKEN,40_000)){
   server.start();var client=HttpClient.newHttpClient();
   for(String name:List.of("legacy","bundle")){
    String turtle=Files.readString(input.resolve(name+".ttl"));String digest=HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(turtle.getBytes(StandardCharsets.UTF_8)));
    assertEquals(((Map<?,?>)manifest.get("files")).get(name+".ttl"),digest,"Semantic fixture must be the exact Core producer output");
    var snapshot=post(client,server,"/snapshot",Map.of("id","numeric-"+name,"turtle",turtle));assertEquals("READY",snapshot.get("status"),snapshot.toString());
    var result=post(client,server,"/query",Map.of("id","numeric-"+name,"mode","asserted","query","SELECT ?p ?v WHERE { <urn:uap:numeric-turtle:Record/record-a> ?p ?v FILTER(isLiteral(?v)) }"));
    var values=new HashMap<String,String>();for(Object raw:(List<?>)result.get("rows")){var row=(Map<?,?>)raw;var predicate=(Map<?,?>)row.get("p");var literal=(Map<?,?>)row.get("v");String predicateIri=predicate.get("value").toString();values.put(predicateIri,literal.get("value").toString());if(predicateIri.endsWith("whole")||predicateIri.endsWith("bigInteger")||predicateIri.endsWith("plainLong"))assertEquals(XSD+"integer",literal.get("datatype"));else if(!predicateIri.endsWith("note"))assertEquals(XSD+"decimal",literal.get("datatype"));}
    assertEquals("0.000000001",values.get("urn:uap:numeric-turtle:tiny"));assertEquals("10000000000000000000000000000",values.get("urn:uap:numeric-turtle:huge"));assertEquals("9007199254740993.123456789",values.get("urn:uap:numeric-turtle:precise"));assertEquals("1200",values.get("urn:uap:numeric-turtle:whole"));assertEquals("1000000000000000000000000000000007",values.get("urn:uap:numeric-turtle:bigInteger"));assertEquals("9007199254740993",values.get("urn:uap:numeric-turtle:plainLong"));assertEquals("-0.000000000001",values.get("urn:uap:numeric-turtle:negative"));
   }
  }
 }
 static Map<String,Object> post(HttpClient client,SemanticServer server,String path,Map<String,Object> body)throws Exception{
  var request=HttpRequest.newBuilder(URI.create("http://127.0.0.1:"+server.port()+path)).header("Content-Type","application/json").header("X-UAP-Service-Token",TOKEN).POST(HttpRequest.BodyPublishers.ofString(Json.MAPPER.writeValueAsString(body))).build();var response=client.send(request,HttpResponse.BodyHandlers.ofString());assertEquals(200,response.statusCode(),response.body());return Json.MAPPER.readValue(response.body(),Map.class);
 }
}
