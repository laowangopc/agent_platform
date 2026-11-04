package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;
import java.math.BigDecimal;
import java.math.BigInteger;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import com.fasterxml.jackson.databind.ObjectMapper;
import org.junit.jupiter.api.Test;

/** Actual Core RDF producers; generated fixtures feed the separate real Semantic regression. */
class NumericTurtleLexicalTest {
 static final Path OUTPUT=Path.of(System.getProperty("uap.numeric-turtle-output","target/numeric-turtle-regression"));
 static Map<String,Object> pkg(){
  String base="urn:uap:numeric-turtle:";StringBuilder ontology=new StringBuilder("@prefix ex: <"+base+"> . @prefix owl: <http://www.w3.org/2002/07/owl#> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . @prefix xsd: <http://www.w3.org/2001/XMLSchema#> . ex:Record a owl:Class . ");
  var fields=new ArrayList<Map<String,Object>>();
  for(String name:List.of("tiny","huge","precise","negative","floating")){fields.add(Map.of("name",name,"type","number"));ontology.append("ex:").append(name).append(" a owl:DatatypeProperty ; rdfs:range xsd:decimal . ");}
  for(String name:List.of("whole","bigInteger","plainLong")){fields.add(Map.of("name",name,"type","integer"));ontology.append("ex:").append(name).append(" a owl:DatatypeProperty ; rdfs:range xsd:integer . ");}
  fields.add(Map.of("name","note","type","string"));ontology.append("ex:note a owl:DatatypeProperty ; rdfs:range xsd:string . ");
  return Map.of("id","numeric-turtle","version","1.0.0","name","Synthetic exact number literals","ontology",Map.of("turtle",ontology.toString(),"shapes",""),"objectTypes",List.of(Map.of("id","Record","fields",fields)));
 }
 static List<Map<String,Object>> objects(){
  var values=new LinkedHashMap<String,Object>();values.put("tiny",new BigDecimal("1E-9"));values.put("huge",new BigDecimal("1E+28"));values.put("precise",new BigDecimal("9007199254740993.123456789"));values.put("negative",new BigDecimal("-1E-12"));values.put("floating",1E-9d);values.put("whole",new BigDecimal("1.20E+3"));values.put("bigInteger",new BigInteger("1000000000000000000000000000000007"));values.put("plainLong",9007199254740993L);values.put("note","1E-9 is text");
  return List.of(Map.of("id","record-a","type","Record","values",values));
 }
 @Test void numericLexicalFormsArePlainAndIntegralValuesAreNotRounded(){
  assertEquals("0.000000001",PlatformService.literalLexical(new BigDecimal("1E-9"),"decimal"));
  assertEquals("10000000000000000000000000000",PlatformService.literalLexical(new BigDecimal("1E+28"),"decimal"));
  assertEquals("9007199254740993.123456789",PlatformService.literalLexical(new BigDecimal("9007199254740993.123456789"),"decimal"));
  assertEquals("1200",PlatformService.literalLexical(new BigDecimal("1.20E+3"),"integer"));
  assertEquals("1000000000000000000000000000000007",PlatformService.literalLexical(new BigInteger("1000000000000000000000000000000007"),"integer"));
  assertEquals("0.0000000010",PlatformService.literalLexical(1E-9d,"decimal"));
  assertEquals("-0.000000000001",PlatformService.literalLexical(new BigDecimal("-1E-12"),"decimal"));
 }
 @Test void numericRenderingRejectsNonFiniteFractionalIntegerAndUnboundedExponent(){
  assertThrows(ApiException.class,()->PlatformService.literalLexical(Double.NaN,"decimal"));assertThrows(ApiException.class,()->PlatformService.literalLexical(Double.POSITIVE_INFINITY,"decimal"));
  assertThrows(ApiException.class,()->PlatformService.literalLexical(new BigDecimal("1.25"),"integer"));assertThrows(ApiException.class,()->PlatformService.literalLexical(new BigDecimal("1E-1000000000"),"decimal"));
  assertThrows(ApiException.class,()->PlatformService.literalLexical("1E-9","decimal"));
  assertEquals("1E-9",PlatformService.literalLexical("1E-9","string"));assertEquals("true",PlatformService.literalLexical(true,"boolean"));
 }
 @Test void bothRealSnapshotProducersGenerateExactPlainLexicalFixtures()throws Exception{
  var platform=mock(PlatformService.class,CALLS_REAL_METHODS);var json=new Json(new ObjectMapper());var pkg=pkg();var objects=objects();
  String legacy=platform.turtle(pkg,objects);
  var ontology=new OntologyBundleService(platform,json,null,null);var built=ontology.buildSnapshot(new Identity("numeric-tests","builder",Set.of("BUILDER")),pkg,objects);String bundle=str(built,"turtle");
  assertTrue(legacy.contains("\"0.000000001\"^^xsd:decimal"));assertTrue(legacy.contains("\"1200\"^^xsd:integer"));
  assertTrue(bundle.contains("\"0.000000001\"^^<http://www.w3.org/2001/XMLSchema#decimal>"));assertTrue(bundle.contains("\"1200\"^^<http://www.w3.org/2001/XMLSchema#integer>"));
  for(String result:List.of(legacy,bundle)){assertFalse(result.contains("\"1E-9\""));assertFalse(result.contains("\"1E+28\""));assertTrue(result.contains("9007199254740993.123456789"));assertTrue(result.contains("1E-9 is text"));}
  Files.createDirectories(OUTPUT);Files.writeString(OUTPUT.resolve("legacy.ttl"),legacy);Files.writeString(OUTPUT.resolve("bundle.ttl"),bundle);
  Files.writeString(OUTPUT.resolve("manifest.json"),json.write(Map.of("producerClass","io.uap.core.NumericTurtleLexicalTest","producerMethods",List.of("PlatformService.turtle","OntologyBundleService.buildSnapshot"),"classification","SYNTHETIC_REGRESSION_FIXTURE","files",Map.of("legacy.ttl",json.hash(legacy),"bundle.ttl",json.hash(bundle)))));
 }
}
