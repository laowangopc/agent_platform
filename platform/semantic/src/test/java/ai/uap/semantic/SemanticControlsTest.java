package ai.uap.semantic;
import static org.junit.jupiter.api.Assertions.*;
import java.util.*;
import org.junit.jupiter.api.Test;

/** Counterexamples use existing entry points, and can be run unchanged against the baseline. */
class SemanticControlsTest {
    static final String PREFIX="@prefix :<urn:controls:>. @prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix rdfs:<http://www.w3.org/2000/01/rdf-schema#>. ";
    static final String MODEL=PREFIX+":Loan a owl:Class. :Estate a owl:Class. :Factory a owl:Class; rdfs:subClassOf :Estate. :collateral a owl:ObjectProperty. :Secured a owl:Class; owl:equivalentClass [a owl:Class; owl:intersectionOf (:Loan [a owl:Restriction;owl:onProperty :collateral;owl:someValuesFrom :Estate])]. :L a owl:NamedIndividual,:Loan; :collateral :P. :P a owl:NamedIndividual,:Factory. :status a owl:DatatypeProperty.";
    static final String SHAPES="@prefix :<urn:controls:>. @prefix sh:<http://www.w3.org/ns/shacl#>. :Registration a sh:NodeShape;sh:targetClass :Secured;sh:property [sh:path :status;sh:minCount 1].";
    static Map<String,Object> file(String path,String content)throws Exception{return Map.of("path",path,"content",content,"sha256",OntologyEngine.hash(content));}
    static Map<String,Object> compile(Map<String,Object> q,String query,boolean alias)throws Exception{
        var def=new LinkedHashMap<String,Object>();def.put("asOf","2026-11-10");def.put("files",List.of(file("schema/core.ttl",PREFIX+":A a owl:Class."),file("queries/cq/test.rq",query)));def.put(alias?"queries":"queryContracts",alias?List.of(q):Map.of("queries",List.of(q)));return OntologyEngine.compile(Map.of("definition",def));
    }
    static Map<String,Object> q(Object... fields){var q=new LinkedHashMap<String,Object>();q.put("id","CQ-1");q.put("file","test.rq");for(int i=0;i<fields.length;i+=2)q.put(fields[i].toString(),fields[i+1]);return q;}
    static Map<String,Object> term(String type,String value){return Map.of("termType",type,"value",value);}
    static Map<String,Object> validation(Map<String,Object> compiled){return OntologyEngine.map(compiled.get("validation"));}

    @Test void inferredTargetsAreCheckedAfterDlClassification()throws Exception{
        var result=EngineWorker.validate(Map.of("operation","snapshot","turtle",MODEL,"shapes",SHAPES));assertEquals(false,result.get("valid"));var quality=OntologyEngine.map(result.get("shapeValidation"));assertEquals(false,quality.get("conforms"));var coverage=OntologyEngine.maps(quality.get("targetCoverage")).getFirst();assertEquals(List.of("urn:controls:L"),coverage.get("actualFocusNodes"));assertEquals("derived",coverage.get("validationView"));
    }
    @Test void explicitSourceChecksCannotBeSatisfiedByDerivedValues()throws Exception{
        var plan=Map.of("version","1","defaultView","asserted","shapes",List.of(Map.of("shapeIri","urn:controls:Registration","expectedFocusNodes",List.of("urn:controls:L"))));
        var result=EngineWorker.validate(Map.of("operation","validate","turtle",MODEL,"shapes",SHAPES,"validationPlan",plan));assertEquals(false,result.get("valid"));var shape=OntologyEngine.maps(OntologyEngine.map(result.get("shapeValidation")).get("targetCoverage")).getFirst();assertEquals("TARGET_COVERAGE_GAP",shape.get("coverageStatus"));assertEquals(List.of(),shape.get("actualFocusNodes"));
    }
    @Test void emptyTargetIsUnconfirmedUnlessAReviewedScopeBasisIsRecorded()throws Exception{
        String ttl=PREFIX+":Secured a owl:Class. :status a owl:DatatypeProperty.";
        var empty=EngineWorker.validate(Map.of("operation","validate","turtle",ttl,"shapes",SHAPES));assertEquals(false,empty.get("valid"));
        var plan=Map.of("version","1","shapes",List.of(Map.of("shapeIri","urn:controls:Registration","allowEmpty",true,"scopeReason","TEST_ONLY no secured objects in declared scope")));
        var approved=EngineWorker.validate(Map.of("operation","validate","turtle",ttl,"shapes",SHAPES,"validationPlan",plan));assertEquals(true,approved.get("valid"));assertEquals("not_applicable",OntologyEngine.maps(OntologyEngine.map(approved.get("shapeValidation")).get("targetCoverage")).getFirst().get("applicability"));
    }
    @Test void explicitViewStillChecksRequiredSourceValues()throws Exception{
        String ttl=MODEL+" <urn:controls:L> a <urn:controls:Secured>.";
        var result=EngineWorker.validate(Map.of("operation","validate","turtle",ttl,"shapes",SHAPES,"validationPlan",Map.of("version","1","defaultView","asserted")));assertEquals(false,result.get("valid"));assertFalse(((List<?>)result.get("violations")).isEmpty());
    }
    @Test void publicQueriesAliasExecutesEveryDeclaredQuery()throws Exception{
        var result=validation(compile(q("min_rows",1),"SELECT ?x WHERE { VALUES ?x { <urn:controls:A> } }",true));assertEquals(1,result.get("declaredQueryCount"));assertEquals(1,result.get("executedQueryCount"));assertEquals(1,OntologyEngine.maps(result.get("queries")).size());
    }
    @Test void requiredAbsoluteIriNeverMatchesALongerPrefix()throws Exception{
        var result=validation(compile(q("required_values",List.of("urn:controls:A")),"SELECT ?x WHERE { VALUES ?x { <urn:controls:AB> } }",false));assertEquals(false,result.get("valid"));assertEquals(false,OntologyEngine.maps(result.get("queries")).getFirst().get("passed"));
    }
    @Test void exactSetRejectsExtraRowsAndLiteralIriConfusion()throws Exception{
        var q=q("comparison","exact_set","expectedBindings",List.of(Map.of("x",term("iri","urn:controls:A"))));
        assertEquals(true,validation(compile(q,"SELECT ?x WHERE { VALUES ?x { <urn:controls:A> } }",false)).get("valid"));
        assertEquals(false,validation(compile(q,"SELECT ?x WHERE { VALUES ?x { <urn:controls:A> <urn:controls:B> } }",false)).get("valid"));
        assertEquals(false,validation(compile(q,"SELECT ?x WHERE { VALUES ?x { \"urn:controls:A\" } }",false)).get("valid"));
    }
    @Test void multisetPreservesDuplicateCountsAndOrderedPreservesSequence()throws Exception{
        var expected=List.of(Map.of("x",term("iri","urn:controls:A")));
        assertEquals(false,validation(compile(q("comparison","multiset","expectedBindings",expected),"SELECT ?x WHERE { VALUES ?x { <urn:controls:A> <urn:controls:A> } }",false)).get("valid"));
        var reverse=List.of(Map.of("x",term("iri","urn:controls:B")),Map.of("x",term("iri","urn:controls:A")));
        assertEquals(false,validation(compile(q("comparison","ordered","expectedBindings",reverse),"SELECT ?x WHERE { VALUES ?x { <urn:controls:B> <urn:controls:A> } } ORDER BY ?x",false)).get("valid"));
    }
    @Test void datatypeLanguageAndNumericToleranceAreExplicit()throws Exception{
        var chinese=Map.of("termType","literal","value","客户","language","zh");
        assertEquals(false,validation(compile(q("comparison","exact_set","expectedBindings",List.of(Map.of("x",chinese))),"SELECT ?x WHERE { VALUES ?x { \"客户\"@en } }",false)).get("valid"));
        var number=Map.of("termType","literal","value","1.00","datatype","http://www.w3.org/2001/XMLSchema#decimal");
        assertEquals(true,validation(compile(q("comparison","numeric_tolerance","tolerances",Map.of("x","0.01"),"expectedBindings",List.of(Map.of("x",number))),"SELECT ?x WHERE { VALUES ?x { 1.005 } }",false)).get("valid"));
        assertEquals(false,validation(compile(q("comparison","numeric_tolerance","tolerances",Map.of("x","0.001"),"expectedBindings",List.of(Map.of("x",number))),"SELECT ?x WHERE { VALUES ?x { 1.005 } }",false)).get("valid"));
    }
    @Test void askAndNegativeCompetencyTestsCompareTheirOwnExpectation()throws Exception{
        assertEquals(true,validation(compile(q("comparison","ask","expectedBoolean",false),"ASK { <urn:controls:missing> a <urn:controls:A> }",false)).get("valid"));
        assertEquals(false,validation(compile(q("comparison","ask","expectedBoolean",true),"ASK { <urn:controls:missing> a <urn:controls:A> }",false)).get("valid"));
    }
    @Test void columnsAloneCannotVacuouslyPassAnUnexpectedEmptyResult()throws Exception{
        String query="SELECT ?x WHERE {VALUES ?x {}}";
        assertEquals(false,validation(compile(q("required_columns",List.of("x")),query,false)).get("valid"));
        assertEquals(true,validation(compile(q("required_columns",List.of("x"),"min_rows",0),query,false)).get("valid"));
        assertEquals(true,validation(compile(q("comparison","exact_set","expectedBindings",List.of()),query,false)).get("valid"));
    }
    @Test void unsupportedOrAmbiguousConfigurationIsNeverIgnored()throws Exception{
        assertThrows(Exception.class,()->compile(q("comparison","made_up","expectedBindings",List.of()),"SELECT * WHERE { ?s ?p ?o }",false));
        assertThrows(Exception.class,()->compile(q("comparison","ordered","expectedBindings",List.of()),"SELECT * WHERE { ?s ?p ?o }",false));
        assertThrows(Exception.class,()->compile(q("comparison","ordered","expectedBindings",List.of()),"SELECT * WHERE { ?s ?p ?o } # ORDER BY ?s",false));
        var def=new LinkedHashMap<String,Object>();def.put("asOf","2026-11-10");def.put("files",List.of(file("schema/core.ttl",PREFIX+":A a owl:Class."),file("queries/cq/test.rq","SELECT * WHERE {?s ?p ?o}")));def.put("queries",List.of(q("min_rows",1)));def.put("queryContracts",Map.of("queries",List.of()));assertThrows(Exception.class,()->OntologyEngine.compile(Map.of("definition",def)));
        def.remove("queries");assertThrows(Exception.class,()->OntologyEngine.compile(Map.of("definition",def)));
    }
}
