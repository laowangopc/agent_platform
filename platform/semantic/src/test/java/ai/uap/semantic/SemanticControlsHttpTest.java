package ai.uap.semantic;
import static org.junit.jupiter.api.Assertions.*;
import java.net.*;
import java.net.http.*;
import java.nio.file.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class SemanticControlsHttpTest {
    @TempDir Path temporary;static final String TOKEN="test-only-quality-controls-token";
    @Test void invalidInputCanBeDiagnosedButNeverAdvertisesBusinessUse()throws Exception{
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){
            server.start();var snapshot=post(server,"/snapshot",Map.of("id","controls-invalid","turtle",SemanticControlsTest.MODEL,"shapes",SemanticControlsTest.SHAPES),200);assertEquals("INVALID",snapshot.get("status"));
            var answer=post(server,"/reason",Map.of("id","controls-invalid","questionType","entails","kind","type","subject","urn:controls:L","object","urn:controls:Secured"),200);assertEquals("TRUE",answer.get("truth"));assertEquals("COMPLETE",answer.get("computeStatus"));assertEquals(true,answer.get("diagnosticOnly"));assertEquals("INVALID",answer.get("inputQuality"));assertNull(answer.get("businessAction"));
            post(server,"/query",Map.of("id","controls-invalid","query","ASK {?s ?p ?o}","mode","materialized"),409);
        }
    }
    @Test void planAndOriginalEvidenceAreImmutableAcrossRestart()throws Exception{
        var plan=Map.of("version","1","defaultView","derived");var input=Map.<String,Object>of("id","controls-good","turtle",SemanticControlsTest.MODEL+" <urn:controls:L> <urn:controls:status> \"received\".","shapes",SemanticControlsTest.SHAPES,"validationPlan",plan);
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){server.start();var result=post(server,"/snapshot",input,200);assertEquals("READY",result.get("status"));var changed=new LinkedHashMap<>(input);changed.put("validationPlan",Map.of("version","1","defaultView","asserted"));post(server,"/snapshot",changed,409);}
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){server.start();var result=post(server,"/reason",Map.of("id","controls-good","questionType","consistency"),200);assertEquals(false,result.get("diagnosticOnly"));assertEquals("VERIFIED",result.get("inputQuality"));}
    }
    @Test void snapshotRerunsItsFixedQueriesRatherThanTrustingOldCompilerPass()throws Exception{
        var q=Map.<String,Object>of("id","CQ-fixed","query","SELECT ?x WHERE {VALUES ?x {<urn:controls:AB>}}","bundleAsOf","2026-11-10","required_values",List.of("urn:controls:A"));
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){server.start();var result=post(server,"/snapshot",Map.of("id","bad-cq","turtle",SemanticControlsTest.PREFIX+":A a owl:Class.","datasetTrig","","queries",List.of(q)),200);assertEquals("INVALID",result.get("status"));var validation=OntologyEngine.map(result.get("validation"));assertEquals(1,validation.get("declaredQueryCount"));assertEquals(1,validation.get("executedQueryCount"));assertEquals(false,OntologyEngine.maps(validation.get("queries")).getFirst().get("passed"));}
    }
    @Test void realCompilerRejectsUndeclaredEmptyResultsButAcceptsExplicitEmptyExpectations()throws Exception{
        var definition=new LinkedHashMap<String,Object>();definition.put("asOf","2026-11-10");definition.put("files",List.of(SemanticControlsTest.file("schema/core.ttl",SemanticControlsTest.PREFIX+":A a owl:Class."),SemanticControlsTest.file("queries/cq/test.rq","SELECT ?x WHERE {VALUES ?x {}}")));
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){
            server.start();definition.put("queries",List.of(SemanticControlsTest.q("required_columns",List.of("x"))));var invalid=post(server,"/ontology/compile",Map.of("definition",definition),200);assertEquals(false,OntologyEngine.map(invalid.get("validation")).get("valid"));
            definition.put("queries",List.of(SemanticControlsTest.q("comparison","exact_set","expectedBindings",List.of())));var valid=post(server,"/ontology/compile",Map.of("definition",definition),200);assertEquals(true,OntologyEngine.map(valid.get("validation")).get("valid"));
        }
    }
    static Map<String,Object> post(SemanticServer server,String path,Map<String,Object> input,int expected)throws Exception{
        var request=HttpRequest.newBuilder(URI.create("http://127.0.0.1:"+server.port()+path)).header("Content-Type","application/json").header("X-UAP-Service-Token",TOKEN).POST(HttpRequest.BodyPublishers.ofString(Json.MAPPER.writeValueAsString(input))).build();var response=HttpClient.newHttpClient().send(request,HttpResponse.BodyHandlers.ofString());assertEquals(expected,response.statusCode(),response.body());return Json.MAPPER.readValue(response.body(),Map.class);
    }
}
