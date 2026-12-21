package ai.uap.semantic;

import org.junit.jupiter.api.Test;
import org.apache.jena.rdf.model.*;
import org.apache.jena.query.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;

/** Tests are authored during development; execute only in the centralized verification phase. */
class OntologyEngineTest {
 @Test void standardReferencesKeepInternalNamespaceConstantsButRejectExternalEntities(){
  String xml="<?xml version=\"1.0\"?><!DOCTYPE rdf:RDF [<!ENTITY test \"urn:ref:\">]><rdf:RDF xmlns:rdf=\"http://www.w3.org/1999/02/22-rdf-syntax-ns#\" xmlns:owl=\"http://www.w3.org/2002/07/owl#\"><owl:Class rdf:about=\"&test;Concept\"/></rdf:RDF>";
  assertTrue(OntologyEngine.referenceXml(xml).containsResource(ModelFactory.createDefaultModel().createResource("urn:ref:Concept")));
  for(String bad:List.of("<!DOCTYPE x SYSTEM \"file:///private\"><x/>","<!DOCTYPE x [<!ENTITY evil SYSTEM \"https://example.com/private\">]><x>&evil;</x>","<!DOCTYPE x [<!ENTITY % evil \"urn:bad\">]><x/>"))assertThrows(IllegalArgumentException.class,()->OntologyEngine.referenceXml(bad));
 }
 @Test void pinnedStandardAlignmentCompilesWithoutClaimingFiboDlEquivalence()throws Exception{
  var path=Path.of("../domains/banking/1.1.0/ontology-bundle.json");var bundle=Json.MAPPER.readValue(Files.readString(path),Map.class);
  var compiled=OntologyEngine.compile(Map.of("definition",bundle.get("definition")));var validation=OntologyEngine.map(compiled.get("validation"));assertEquals(true,validation.get("valid"),Json.MAPPER.writeValueAsString(validation));
  assertEquals(2,OntologyEngine.maps(validation.get("queries")).size());assertFalse(compiled.get("dlTurtle").toString().contains("equivalentClass"));
  Dataset ds=OntologyEngine.dataset(compiled.get("datasetTrig").toString());var names=new ArrayList<String>();ds.listNames().forEachRemaining(names::add);assertTrue(names.stream().anyMatch(x->x.startsWith("urn:uap:graph:standard-reference:")));
 }
 @Test void rejectsServiceHostFunctionAndFromRecursively(){
  for(String q:List.of("SELECT * WHERE { SERVICE <http://example.com> { ?s ?p ?o } }","SELECT * FROM <http://example.com> WHERE { ?s ?p ?o }","SELECT (<urn:evil:fn>(?s) AS ?x) WHERE { ?s ?p ?o }","SELECT * WHERE { { SELECT * WHERE { SERVICE <http://example.com> {?s ?p ?o} } } }"))assertThrows(IllegalArgumentException.class,()->OntologyEngine.safeQuery(q,false));
 }
 @Test void fullShaclSparqlConstraintsAreExecuted(){
  String shapes="@prefix sh:<http://www.w3.org/ns/shacl#>. @prefix :<urn:t:>. :S a sh:NodeShape; sh:targetNode :a; sh:sparql [sh:select \"SELECT $this WHERE { $this <urn:t:bad> true }\"; sh:message \"bad\"].";
  Model model=EngineWorker.rdf(shapes);assertEquals(1,OntologyEngine.guardTrustedShapes(model));
  assertEquals(true,OntologyEngine.shacl(model,EngineWorker.rdf("<urn:t:a> <urn:t:ok> true."),true).get("valid"));
  assertEquals(false,OntologyEngine.shacl(model,EngineWorker.rdf("<urn:t:a> <urn:t:bad> true."),true).get("valid"));
  assertThrows(IllegalArgumentException.class,()->OntologyEngine.shacl(model,ModelFactory.createDefaultModel(),false));
 }
 @Test void classifiesAndChecksUnsatisfiableConceptWithoutTreatingOntologyAsInconsistent()throws Exception{
  String ttl="@prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix :<urn:t:>. :A a owl:Class. :B a owl:Class; owl:disjointWith :A. :Impossible a owl:Class; owl:intersectionOf (:A :B).";
  var result=OntologyEngine.reason(Map.of("turtle",ttl,"classIri","urn:t:Impossible"),false);assertEquals("COMPLETE",result.get("computeStatus"));assertEquals(false,result.get("satisfiable"));assertFalse(OntologyEngine.maps(OntologyEngine.reason(Map.of("turtle",ttl),true).get("classes")).isEmpty());
 }
 @Test void bankingOntologyWithTestOnlySyntheticInstancesExecutesEveryInstanceShape()throws Exception{
  // 1.0.1 = 1.0.0 plus one TEST_ONLY synthetic instance graph selected as the ABox. Instance-level shapes must have
  // targets and conform; only the four evidence-envelope shapes (metadata terms, never instance facts) may be empty.
  var path=Path.of("../banking/ontology/reference-1.0.1/bundle.json");var bundle=Json.MAPPER.readValue(Files.readString(path),Map.class);
  var validation=OntologyEngine.map(OntologyEngine.compile(Map.of("definition",bundle.get("definition"))).get("validation"));
  assertEquals(true,validation.get("valid"),Json.MAPPER.writeValueAsString(validation.get("shacl")));
  var evidence=Set.of("AssertionShape","TemporalEvidenceShape","SourceDocumentVersionShape","ReleasedAssertionShape");int covered=0;
  for(var shape:OntologyEngine.maps(OntologyEngine.map(validation.get("shacl")).get("targetCoverage"))){
   String name=shape.get("shapeIri").toString().substring("urn:china-banking:core:".length());assertEquals("COMPLETE",shape.get("coverageStatus"),name);assertEquals(true,shape.get("conforms"),name);
   if(evidence.contains(name))assertEquals("not_applicable",shape.get("applicability"),name);else{assertTrue(((Number)shape.get("actualCount")).intValue()>0,name);covered++;}
  }
  assertEquals(13,covered);assertEquals(18,OntologyEngine.maps(validation.get("queries")).size());assertTrue(OntologyEngine.maps(validation.get("queries")).stream().allMatch(q->Boolean.TRUE.equals(q.get("passed"))));
 }
 @Test void bankingOntologyAccessVersionOnlyAddsBusinessReaders()throws Exception{
  // 1.0.2 = 1.0.1 with BUSINESS_USER added to accessPolicy.readRoles; every locked file and projection stays the same.
  var previous=Path.of("../banking/ontology/reference-1.0.1");var next=Path.of("../banking/ontology/reference-1.0.2");
  var before=OntologyEngine.map(Json.MAPPER.readValue(Files.readString(previous.resolve("bundle.json")),Map.class).get("definition"));
  var after=OntologyEngine.map(Json.MAPPER.readValue(Files.readString(next.resolve("bundle.json")),Map.class).get("definition"));
  assertEquals(List.of("BUILDER","REVIEWER","OPERATOR","BUSINESS_USER"),OntologyEngine.map(after.get("accessPolicy")).get("readRoles"));
  var expected=new LinkedHashMap<>(before);expected.remove("accessPolicy");var actual=new LinkedHashMap<>(after);actual.remove("accessPolicy");assertEquals(expected,actual);
  for(var file:OntologyEngine.maps(after.get("files")))assertArrayEquals(Files.readAllBytes(previous.resolve("originals").resolve(file.get("path").toString())),Files.readAllBytes(next.resolve("originals").resolve(file.get("path").toString())),file.get("path").toString());
 }
 @Test void originalBankingInputsKeepExecutedQueriesButDoNotPassUnconfirmedEmptyTargets()throws Exception{
  var path=Path.of("../banking/ontology/reference-1.0.0/bundle.json");assertTrue(Files.isRegularFile(path));var bundle=Json.MAPPER.readValue(Files.readString(path),Map.class);var compiled=OntologyEngine.compile(Map.of("definition",bundle.get("definition")));var validation=OntologyEngine.map(compiled.get("validation"));assertEquals(false,validation.get("valid"),Json.MAPPER.writeValueAsString(validation));var quality=OntologyEngine.map(validation.get("shacl"));assertEquals(true,quality.get("conforms"));assertEquals(false,quality.get("coverageComplete"));assertTrue(OntologyEngine.maps(quality.get("targetCoverage")).stream().anyMatch(s->s.get("coverageStatus").equals("TARGET_COVERAGE_UNCONFIRMED")));assertEquals(5,quality.get("sparqlConstraintCount"));assertEquals(18,OntologyEngine.maps(validation.get("queries")).size());assertTrue(OntologyEngine.maps(validation.get("queries")).stream().allMatch(q->Boolean.TRUE.equals(q.get("passed"))));
  Dataset ds=OntologyEngine.dataset(compiled.get("datasetTrig").toString());assertEquals(0,ds.getNamedModel("urn:china-banking:graph:release:boc:v0.1").size());
  var query=OntologyEngine.maps(compiled.get("queries")).stream().filter(q->q.get("id").equals("CQ02")).findFirst().orElseThrow();var historic=OntologyEngine.query(Map.of("datasetTrig",compiled.get("datasetTrig"),"query",query,"asOf","2025-08-31"));assertEquals("not_yet_effective_as_of",historic.get("state"));assertTrue(OntologyEngine.maps(historic.get("rows")).isEmpty());
 }
 @Test void datasetAndQueryAreIncludedInSnapshotInputDigest()throws Exception{
  var one=new LinkedHashMap<String,Object>(Map.of("turtle","","shapes","","datasetTrig","<urn:g>{<urn:a> <urn:b> <urn:c>}"));String first=SnapshotStore.inputDigest(one);one.put("datasetTrig","<urn:g>{<urn:a> <urn:b> <urn:d>}");assertNotEquals(first,SnapshotStore.inputDigest(one));one.put("queries",List.of(Map.of("id","other")));assertNotEquals(first,SnapshotStore.inputDigest(one));
 }
 @Test void lockedBankingPositiveAndNegativeShapesRemainEffective()throws Exception{
  var root=Path.of("../banking/ontology/reference-1.0.0/originals");Model schema=ModelFactory.createDefaultModel(),shapes=ModelFactory.createDefaultModel();try(var paths=Files.walk(root.resolve("schema"))){for(var path:paths.filter(p->p.toString().endsWith(".ttl")).toList())schema.add(EngineWorker.rdf(Files.readString(path)));}try(var paths=Files.list(root.resolve("shapes"))){for(var path:paths.filter(p->p.toString().endsWith(".ttl")).toList())shapes.add(EngineWorker.rdf(Files.readString(path)));}
  for(int i=1;i<=8;i++){
   String id="F"+String.format("%02d",i);
   Model good=EngineWorker.rdf(Files.readString(root.resolve("tests/fixtures/test-only/"+id+"-positive.ttl"))),bad=EngineWorker.rdf(Files.readString(root.resolve("tests/fixtures/test-only/"+id+"-negative.ttl")));
   // Match compile()/validate(): sh:class Participation->Party needs the pinned
   // Person/Organization subclass axioms, not an isolated raw fixture graph.
   Model goodTyped=ModelFactory.createInfModel(org.apache.jena.reasoner.ReasonerRegistry.getRDFSReasoner(),schema,good);
   Model badTyped=ModelFactory.createInfModel(org.apache.jena.reasoner.ReasonerRegistry.getRDFSReasoner(),schema,bad);
   var goodQuality=OntologyEngine.shacl(shapes,goodTyped,true);
   var badQuality=OntologyEngine.shacl(shapes,badTyped,true);
   assertEquals(true,goodQuality.get("valid"),id+" positive: "+Json.MAPPER.writeValueAsString(goodQuality));
   assertEquals(!Set.of(1,2,6,8).contains(i),badQuality.get("valid"),id+" expected quality boundary: "+Json.MAPPER.writeValueAsString(badQuality));
   Model closure=ModelFactory.createInfModel(org.apache.jena.reasoner.ReasonerRegistry.getOWLMiniReasoner(),schema,bad);
   if(i==3)assertFalse(closure.contains(null,closure.createProperty("urn:china-banking:core:reportsTo")));
   if(i==4)for(String name:List.of("decisionOutcome","agreementStatus","disbursedAt"))assertFalse(closure.contains(null,closure.createProperty("urn:china-banking:core:"+name)));
   if(i==5)assertFalse(closure.contains(null,closure.createProperty("urn:china-banking:core:approvalAuthority")));
   if(i==7)assertTrue(closure.contains(closure.createResource("urn:china-banking:test:person1"),org.apache.jena.vocabulary.OWL.sameAs,closure.createResource("urn:china-banking:test:person2")));
  }
 }
 @Test void failedProjectionDoesNotReportSuccess()throws Exception{
  String ttl="@prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix xsd:<http://www.w3.org/2001/XMLSchema#>. <urn:p> a owl:DatatypeProperty; <http://www.w3.org/2000/01/rdf-schema#range> xsd:date.";
  var def=Map.of("asOf","2026-10-24","files",List.of(Map.of("path","schema/core.ttl","content",ttl,"sha256",OntologyEngine.hash(ttl))),"projection",Map.of());var compiled=OntologyEngine.compile(Map.of("definition",def));assertEquals(false,OntologyEngine.map(compiled.get("validation")).get("valid"));
 }
}
