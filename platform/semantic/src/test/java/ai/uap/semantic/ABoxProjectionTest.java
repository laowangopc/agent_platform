package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

/** Same entry points on the baseline expose the missing ABox-to-DL bridge. */
class ABoxProjectionTest {
    static final String BASE="urn:abox:test:";
    static final String SCHEMA="@prefix :<urn:abox:test:>. @prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix rdfs:<http://www.w3.org/2000/01/rdf-schema#>. :Party a owl:Class. :Company a owl:Class;rdfs:subClassOf :Party. :Device a owl:Class;owl:disjointWith :Party. :related a owl:ObjectProperty,owl:TransitiveProperty. :amount a owl:DatatypeProperty. :name a owl:DatatypeProperty.";
    static final String FACTS="<urn:abox:test:a> a <urn:abox:test:Company>; <urn:abox:test:related> <urn:abox:test:b>; <urn:abox:test:amount> 12.50; <urn:abox:test:name> \"企业甲\"@zh. <urn:abox:test:b> <urn:abox:test:related> <urn:abox:test:c>.";
    static Map<String,Object> file(String path,String text)throws Exception{return Map.of("path",path,"content",text,"sha256",OntologyEngine.hash(text));}
    static Map<String,Object> definition(String text)throws Exception{
        var d=new LinkedHashMap<String,Object>();d.put("asOf","2026-11-10");d.put("files",List.of(file("schema/core.ttl",SCHEMA),file("abox/facts.trig",text)));d.put("projection",Map.of("abox",Map.of("version","1","graphs",List.of(BASE+"selected"))));return d;
    }
    static Map<String,Object> compile(Map<String,Object> definition)throws Exception{return OntologyEngine.compile(Map.of("definition",definition));}
    static Map<String,Object> query(Map<String,Object> c,String subject,String target)throws Exception{
        var q=new LinkedHashMap<String,Object>();q.put("id","test-file-abox");q.put("turtle",c.get("dlTurtle"));q.put("sourceDocuments",c.getOrDefault("aboxSourceDocuments",List.of()));q.put("questionType","entails");q.put("kind","type");q.put("subject",subject);q.put("object",target);return ReasoningEngine.run(q);
    }
    @Test void trigInstancesActuallyParticipateInDlReasoning()throws Exception{
        var c=compile(definition("<"+BASE+"selected> {"+FACTS+"}"));var r=assertDoesNotThrow(()->query(c,BASE+"a",BASE+"Party"));assertEquals("TRUE",r.get("truth"));
        assertEquals("AVAILABLE",OntologyEngine.map(r.get("explanation")).get("status"));assertFalse(OntologyEngine.maps(c.get("aboxSourceDocuments")).isEmpty());
    }
    @Test void unselectedConflictingGraphsCannotPolluteReasoningOrValidation()throws Exception{
        var c=compile(definition("<"+BASE+"selected> {"+FACTS+"} <"+BASE+"research> {<"+BASE+"a> a <"+BASE+"Device>.}"));assertEquals(true,OntologyEngine.map(c.get("validation")).get("valid"));assertEquals("TRUE",query(c,BASE+"a",BASE+"Party").get("truth"));
    }
    @Test void fileInstancesWithoutExplicitSelectionStayEvidenceOnly()throws Exception{
        var d=definition("<"+BASE+"selected> {"+FACTS+" <"+BASE+"a> a <"+BASE+"Device>.}");d.remove("projection");var c=compile(d);assertEquals(true,OntologyEngine.map(c.get("validation")).get("valid"));assertFalse(c.get("dlTurtle").toString().contains(BASE+"a>"));assertEquals("EVIDENCE_ONLY",OntologyEngine.map(c.get("aboxProjection")).get("status"));
    }
    @Test void missingGraphsUnknownVersionsAndDuplicateSelectionsAreRejected()throws Exception{
        for(var config:List.of(Map.of("version","1","graphs",List.of(BASE+"missing")),Map.of("version","9","graphs",List.of(BASE+"selected")),Map.of("version","1","graphs",List.of(BASE+"selected",BASE+"selected")),Map.of("version","1","graphs",List.of(BASE+"selected"),"magic",true))){var d=definition("<"+BASE+"selected> {"+FACTS+"}");d.put("projection",Map.of("abox",config));assertThrows(Exception.class,()->compile(d));}
    }
    @Test void defaultGraphIsIncludedOnlyWhenExplicitlySelected()throws Exception{
        var d=definition(FACTS);d.put("projection",Map.of("abox",Map.of("version","1","includeDefaultGraph",true)));assertEquals("TRUE",query(compile(d),BASE+"a",BASE+"Party").get("truth"));
    }
    @Test void originalHashesGraphsAndSelectedContentAreBoundToEvidence()throws Exception{
        String original="<"+BASE+"selected> {"+FACTS+"} <"+BASE+"private> {<"+BASE+"private-object> a <"+BASE+"Device>.}";var c=compile(definition(original));var docs=OntologyEngine.maps(c.get("aboxSourceDocuments"));assertEquals(1,docs.size());var doc=docs.getFirst();assertEquals(OntologyEngine.hash(original),doc.get("originalSha256"));assertEquals(List.of(BASE+"selected"),doc.get("graphIris"));assertEquals(OntologyEngine.hash(doc.get("content").toString()),doc.get("sha256"));assertFalse(doc.get("content").toString().contains("private-object"));
    }
    @Test void instanceFilesCannotInjectNewSchemaOrUndeclaredProperties()throws Exception{
        for(String facts:List.of("<"+BASE+"Company> <http://www.w3.org/2000/01/rdf-schema#subClassOf> <"+BASE+"Device>.","<"+BASE+"a> <urn:foreign:undeclared> 42.","<"+BASE+"a> <http://www.w3.org/2002/07/owl#imports> <https://example.invalid/private>.")){var d=definition("<"+BASE+"selected> {"+facts+"}");assertThrows(Exception.class,()->compile(d));}
    }
    @Test void identityAndNegativeAssertionsArePreserved()throws Exception{
        String facts=FACTS+"<"+BASE+"alias> <http://www.w3.org/2002/07/owl#sameAs> <"+BASE+"a>. [] a <http://www.w3.org/2002/07/owl#NegativePropertyAssertion>; <http://www.w3.org/2002/07/owl#sourceIndividual> <"+BASE+"c>; <http://www.w3.org/2002/07/owl#assertionProperty> <"+BASE+"related>; <http://www.w3.org/2002/07/owl#targetIndividual> <"+BASE+"a>.";
        var c=compile(definition("<"+BASE+"selected> {"+facts+"}"));assertEquals("TRUE",query(c,BASE+"alias",BASE+"Party").get("truth"));
        var q=new LinkedHashMap<String,Object>(Map.of("turtle",c.get("dlTurtle"),"questionType","entails","kind","objectProperty","subject",BASE+"c","predicate",BASE+"related","object",BASE+"a","includeExplanation",false));assertEquals("FALSE",ReasoningEngine.run(q).get("truth"));
    }
    @Test void jsonLdUsesItsLockedContextAndProducesReasonableIndividuals()throws Exception{
        var f=new JsonLdExchangeTest();var context=f.context();var json=f.document();json.remove("asOf");String text=JsonLdExchange.canonical(Map.of("@id",BASE+"selected","@graph",List.of(json)));String schema="<urn:test:Customer> a <http://www.w3.org/2002/07/owl#Class>. <urn:test:name> a <http://www.w3.org/2002/07/owl#DatatypeProperty>. <urn:test:amount> a <http://www.w3.org/2002/07/owl#DatatypeProperty>. <urn:test:active> a <http://www.w3.org/2002/07/owl#DatatypeProperty>. <urn:test:parent> a <http://www.w3.org/2002/07/owl#ObjectProperty>. <urn:test:asOf> a <http://www.w3.org/2002/07/owl#DatatypeProperty>.";
        var d=new LinkedHashMap<String,Object>();d.put("asOf","2026-11-10");d.put("jsonLdContexts",List.of(context));d.put("files",List.of(file("schema/core.ttl",schema),file("abox/facts.jsonld",text)));d.put("projection",Map.of("abox",Map.of("version","1","graphs",List.of(BASE+"selected"))));var c=compile(d);assertFalse(OntologyEngine.maps(c.get("aboxSourceDocuments")).isEmpty());assertEquals("TRUE",query(c,"urn:uap:exchange-test:Customer/child","urn:test:Customer").get("truth"));
    }
    @Test void releaseSelectionUsesReviewedTimeBoundFactsWithoutPromotingPendingAssertions()throws Exception{
        var fields=Map.<String,Object>ofEntries(Map.entry("assertionClass",BASE+"Assertion"),Map.entry("subject",BASE+"subject"),Map.entry("predicate",BASE+"predicate"),Map.entry("object",BASE+"object"),Map.entry("scope",BASE+"scope"),Map.entry("review",BASE+"review"),Map.entry("rights",BASE+"rights"),Map.entry("source",BASE+"source"),Map.entry("locator",BASE+"locator"),Map.entry("precision",BASE+"precision"),Map.entry("factualTime",BASE+"factualTime"),Map.entry("validFrom",BASE+"from"),Map.entry("validThrough",BASE+"through"),Map.entry("temporalStatus",BASE+"temporal"),Map.entry("allowedScopes",List.of("TEST_ONLY")),Map.entry("approvedReview","approved"),Map.entry("approvedRights",List.of("permitted")));
        String assertions="@prefix :<urn:abox:test:>. @prefix rdf:<http://www.w3.org/1999/02/22-rdf-syntax-ns#>. <urn:abox:test:candidates> { :s1 a :Assertion;:subject :a;:predicate rdf:type;:object :Company;:scope \"TEST_ONLY\";:review \"approved\";:rights \"permitted\";:source :document;:locator \"p1\";:precision \"day\";:factualTime \"2026-11-01\";:from \"2026-11-01\";:temporal \"event-day\". :s2 a :Assertion;:subject :a;:predicate rdf:type;:object :Device;:scope \"TEST_ONLY\";:review \"pending\";:rights \"permitted\";:source :document;:locator \"p2\";:precision \"day\";:factualTime \"2026-11-01\";:temporal \"event-day\". }";
        var d=definition(assertions);d.put("projection",Map.of("graphs",Map.of("candidates",BASE+"candidates","research",BASE+"research","release",BASE+"release"),"evidenceModel",fields,"abox",Map.of("version","1","graphs",List.of(BASE+"release"))));var c=compile(d);assertEquals(true,OntologyEngine.map(c.get("validation")).get("valid"));assertEquals("TRUE",query(c,BASE+"a",BASE+"Party").get("truth"));assertEquals(1L,((Number)OntologyEngine.map(c.get("aboxProjection")).get("factCount")).longValue());assertEquals(List.of(BASE+"s1"),OntologyEngine.maps(c.get("aboxSourceDocuments")).getFirst().get("sourceAssertionIds"));
        d.put("asOf","2026-10-01");var past=compile(d);assertEquals(0L,((Number)OntologyEngine.map(past.get("aboxProjection")).get("factCount")).longValue());assertFalse(past.get("dlTurtle").toString().contains(BASE+"a>"));
    }
    @Test void transitiveAndPreciseLiteralFactsUseTheSelectedFile()throws Exception{
        var c=compile(definition("<"+BASE+"selected> {"+FACTS+"}"));var q=new LinkedHashMap<String,Object>(Map.of("turtle",c.get("dlTurtle"),"questionType","entails","kind","objectProperty","subject",BASE+"a","predicate",BASE+"related","object",BASE+"c","includeExplanation",false));assertEquals("TRUE",ReasoningEngine.run(q).get("truth"));q.put("kind","dataProperty");q.remove("object");q.put("predicate",BASE+"amount");q.put("literal",Map.of("value","12.50","datatype","http://www.w3.org/2001/XMLSchema#decimal"));assertEquals("TRUE",ReasoningEngine.run(q).get("truth"));
    }
    @Test void orphanRdfListsAreNotSilentlyAcceptedAsLogicalFacts()throws Exception{
        var d=definition("<"+BASE+"selected> { [] <http://www.w3.org/1999/02/22-rdf-syntax-ns#first> <"+BASE+"a>; <http://www.w3.org/1999/02/22-rdf-syntax-ns#rest> <http://www.w3.org/1999/02/22-rdf-syntax-ns#nil>. }");assertThrows(Exception.class,()->compile(d));
    }
    @Test void aboxManifestAlwaysContributesToInputIdentity()throws Exception{
        var one=new LinkedHashMap<String,Object>(Map.of("turtle",SCHEMA,"shapes","","aboxManifest",List.of(Map.of("selectedGraphs",List.of(BASE+"one")))));String hash=SnapshotStore.inputDigest(one);one.put("aboxManifest",List.of(Map.of("selectedGraphs",List.of(BASE+"two"))));assertNotEquals(hash,SnapshotStore.inputDigest(one));
    }
}
