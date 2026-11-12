package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

class ReasoningEngineTest {
    static final String SCHEMA="""
        @prefix :<urn:reason:test:>. @prefix owl:<http://www.w3.org/2002/07/owl#>.
        @prefix rdfs:<http://www.w3.org/2000/01/rdf-schema#>.
        :Person a owl:Class; rdfs:label "客户". :Employee a owl:Class; rdfs:subClassOf :Person.
        :Robot a owl:Class; owl:disjointWith :Person.
        :related a owl:ObjectProperty,owl:TransitiveProperty.
        :part a owl:ObjectProperty. :amount a owl:DatatypeProperty.
        """;
    static final String FACTS="""
        @prefix :<urn:reason:test:>. @prefix owl:<http://www.w3.org/2002/07/owl#>.
        :alice a owl:NamedIndividual,:Employee; :related :bob; :part :bob; :amount 10.
        :bob a owl:NamedIndividual; :related :carol.
        :carol a owl:NamedIndividual,:Robot.
        """;
    static Map<String,Object> request()throws Exception{
        var request=new LinkedHashMap<String,Object>();request.put("id","test-pinned");request.put("turtle",SCHEMA+FACTS);request.put("questionType","entails");request.put("kind","type");request.put("subject","urn:reason:test:alice");request.put("object","urn:reason:test:Person");
        request.put("sourceDocuments",List.of(Map.of("sourceId","schema","path","schema/core.ttl","kind","ONTOLOGY_FILE","content",SCHEMA,"sha256",SnapshotStore.digest(SCHEMA)),Map.of("sourceId","facts","path","business-facts.ttl","kind","BUSINESS_FACTS","content",FACTS,"sha256",SnapshotStore.digest(FACTS),"objects",Map.of("urn:reason:test:alice",Map.of("objectId","alice","objectType","Employee","objectRevision",3)))));
        return request;
    }
    static Map<String,Object> explanation(Map<String,Object> result){return OntologyEngine.map(result.get("explanation"));}
    @Test void realLibraryReturnsSufficientSourceBoundMinimalJustification()throws Exception{
        var result=ReasoningEngine.run(request());assertEquals("TRUE",result.get("truth"));assertEquals("AVAILABLE",explanation(result).get("status"),result.toString());
        var groups=OntologyEngine.maps(explanation(result).get("justifications"));assertEquals(1,groups.size());assertEquals(true,groups.getFirst().get("sufficiencyVerified"));
        var axioms=OntologyEngine.maps(groups.getFirst().get("axioms"));assertEquals(2,axioms.size());var sources=axioms.stream().flatMap(a->OntologyEngine.maps(a.get("sources")).stream()).toList();assertTrue(sources.stream().anyMatch(s->s.get("sourceId").equals("schema")));assertTrue(sources.stream().anyMatch(s->s.get("sourceId").equals("facts")&&!OntologyEngine.array(s.get("objects")).isEmpty()));assertTrue(axioms.stream().anyMatch(a->a.get("description").toString().contains("客户")));assertEquals(false,result.get("proofTreeAvailable"));assertEquals(false,OntologyEngine.map(result.get("graph")).get("proofTree"));assertEquals(false,explanation(result).get("enumerationComplete"));
    }
    @Test void unknownHasNoInventedProofAndFalseRequiresLogicalNegation()throws Exception{
        var q=request();q.put("subject","urn:reason:test:bob");var unknown=ReasoningEngine.run(q);assertEquals("UNKNOWN",unknown.get("truth"));assertEquals("NOT_ENTAILED",explanation(unknown).get("status"));assertTrue(OntologyEngine.maps(explanation(unknown).get("justifications")).isEmpty());
        q.put("subject","urn:reason:test:carol");var negative=ReasoningEngine.run(q);assertEquals("FALSE",negative.get("truth"));assertEquals("AVAILABLE",explanation(negative).get("status"));
    }
    @Test void transitiveObjectAndDataPropertyQueriesUseActualReasoner()throws Exception{
        var q=request();q.put("kind","objectProperty");q.put("predicate","urn:reason:test:related");q.put("object","urn:reason:test:carol");assertEquals("TRUE",ReasoningEngine.run(q).get("truth"));
        q.put("kind","dataProperty");q.remove("object");q.put("predicate","urn:reason:test:amount");q.put("literal",Map.of("value","10","datatype","http://www.w3.org/2001/XMLSchema#integer"));assertEquals("TRUE",ReasoningEngine.run(q).get("truth"));
    }
    @Test void structuredIntersectionsExistentialsAndManchesterExpressionsWork()throws Exception{
        var q=request();q.remove("object");q.put("classExpression",Map.of("op","and","operands",List.of(Map.of("op","class","iri","urn:reason:test:Person"),Map.of("op","some","propertyIri","urn:reason:test:part","operand",Map.of("op","class","iri","http://www.w3.org/2002/07/owl#Thing")))));assertEquals("TRUE",ReasoningEngine.run(q).get("truth"));
        q.remove("classExpression");q.put("expressionText","<urn:reason:test:Person> and (<urn:reason:test:part> some <http://www.w3.org/2002/07/owl#Thing>)");assertEquals("TRUE",ReasoningEngine.run(q).get("truth"));
    }
    @Test void unsatisfiableExpressionAndInconsistencyHaveRealExplanations()throws Exception{
        var q=request();q.remove("object");q.put("questionType","satisfiable");q.put("classExpression",Map.of("op","and","operands",List.of(Map.of("op","class","iri","urn:reason:test:Person"),Map.of("op","class","iri","urn:reason:test:Robot"))));var impossible=ReasoningEngine.run(q);assertEquals(false,impossible.get("satisfiable"));assertEquals("AVAILABLE",explanation(impossible).get("status"));
        q=request();q.put("turtle",q.get("turtle")+"\n<urn:reason:test:alice> a <urn:reason:test:Robot>.");var inconsistent=ReasoningEngine.run(q);assertEquals("INCONSISTENT",inconsistent.get("computeStatus"));assertNull(inconsistent.get("truth"));assertEquals("AVAILABLE",explanation(inconsistent).get("status"),inconsistent.toString());
    }
    @Test void classInclusionIsSeparateFromAnIndividualAssertion()throws Exception{
        var q=request();q.put("kind","subClassOf");q.put("subject","urn:reason:test:Employee");assertEquals("TRUE",ReasoningEngine.run(q).get("truth"));q.put("subject","urn:reason:test:Person");q.put("object","urn:reason:test:Employee");assertEquals("UNKNOWN",ReasoningEngine.run(q).get("truth"));
    }
    @Test void undeclaredEntitiesUnboundedExpressionsAndSpoofedSourcesAreRejected()throws Exception{
        var q=request();q.put("object","urn:other:Private");var outside=q;assertThrows(IllegalArgumentException.class,()->ReasoningEngine.run(outside));
        q=request();q.put("maxExplanations",4);var tooMany=q;assertThrows(IllegalArgumentException.class,()->ReasoningEngine.run(tooMany));
        q=request();q.remove("object");q.put("expressionText","<urn:other:Private>");var unknown=q;assertThrows(Exception.class,()->ReasoningEngine.run(unknown));
        q=request();var docs=OntologyEngine.maps(q.get("sourceDocuments"));q.put("sourceDocuments",List.of(new LinkedHashMap<>(docs.getFirst())));OntologyEngine.maps(q.get("sourceDocuments")).getFirst().put("sha256","0".repeat(64));var tampered=q;assertThrows(IllegalArgumentException.class,()->ReasoningEngine.run(tampered));
    }
    @Test void legacySnapshotsReportSourceCoverageWithoutPretendingFileProvenance()throws Exception{
        var q=request();q.remove("sourceDocuments");var result=ReasoningEngine.run(q);assertEquals("SNAPSHOT_ONLY_OR_PARTIAL",explanation(result).get("sourceCoverage"));
        q=request();q.put("includeExplanation",false);assertEquals("NOT_REQUESTED",explanation(ReasoningEngine.run(q)).get("status"));
    }
    @Test void unsupportedProfileDoesNotBecomeFalse()throws Exception{
        var q=request();q.put("turtle",q.get("turtle")+"\n<urn:reason:test:Bad> a <http://www.w3.org/2002/07/owl#Class>; <http://www.w3.org/2002/07/owl#equivalentClass> [a <http://www.w3.org/2002/07/owl#Restriction>; <http://www.w3.org/2002/07/owl#onProperty> <urn:reason:test:related>; <http://www.w3.org/2002/07/owl#maxCardinality> 1].");var result=ReasoningEngine.run(q);assertEquals("UNSUPPORTED",result.get("computeStatus"));assertNull(result.get("truth"));
    }
}
