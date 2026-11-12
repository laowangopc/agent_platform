package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.net.*;
import java.net.http.*;
import java.nio.file.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class ABoxHttpTest {
    @TempDir Path temporary;
    static final String TOKEN="test-only-abox-token";
    static Map<String,Object> snapshot(Map<String,Object> c,String id)throws Exception{
        var input=new LinkedHashMap<String,Object>();input.put("id",id);input.put("turtle",c.get("dlTurtle"));input.put("datasetTrig",c.get("datasetTrig"));input.put("shapes",c.get("shapes"));input.put("validationPlan",c.get("validationPlan"));input.put("aboxManifest",List.of(Map.of("bundleId","test-bundle","version","1.0.0","projection",c.get("aboxProjection"))));
        var docs=new ArrayList<>(OntologyEngine.maps(c.get("aboxSourceDocuments")));docs.add(Map.of("sourceId","schema","kind","ONTOLOGY_FILE","path","schema/core.ttl","content",ABoxProjectionTest.SCHEMA,"sha256",OntologyEngine.hash(ABoxProjectionTest.SCHEMA)));input.put("sourceDocuments",docs);return input;
    }
    @Test void selectedFileInstancesHaveRealExplanationsAndSurviveSnapshotRestart()throws Exception{
        var def=ABoxProjectionTest.definition("<urn:abox:test:selected> {"+ABoxProjectionTest.FACTS+"}");
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){
            server.start();var compiled=post(server,"/ontology/compile",Map.of("definition",def),200);var created=post(server,"/snapshot",snapshot(compiled,"file-abox"),200);assertEquals("READY",created.get("status"));
            var value=post(server,"/reason",request("file-abox"),200);assertEquals("TRUE",value.get("truth"));assertEquals("PINNED_DOCUMENTS",OntologyEngine.map(value.get("explanation")).get("sourceCoverage"));var sources=OntologyEngine.maps(OntologyEngine.map(value.get("explanation")).get("justifications")).stream().flatMap(g->OntologyEngine.maps(g.get("axioms")).stream()).flatMap(a->OntologyEngine.maps(a.get("sources")).stream()).toList();assertTrue(sources.stream().anyMatch(s->"abox/facts.trig".equals(s.get("originalPath"))&&s.get("originalSha256")!=null));
            var changed=new LinkedHashMap<>(snapshot(compiled,"file-abox"));changed.put("aboxManifest",List.of(Map.of("tampered",true)));post(server,"/snapshot",changed,409);
        }
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){server.start();assertEquals("TRUE",post(server,"/reason",request("file-abox"),200).get("truth"));}
    }
    @Test void datasetOnlyInstancesCannotSilentlyChangeSelectedLogicalValidation()throws Exception{
        var def=ABoxProjectionTest.definition("<urn:abox:test:selected> {"+ABoxProjectionTest.FACTS+"} <urn:abox:test:research> {<urn:abox:test:a> a <urn:abox:test:Device>.}");
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){server.start();var compiled=post(server,"/ontology/compile",Map.of("definition",def),200);assertEquals("READY",post(server,"/snapshot",snapshot(compiled,"isolated-abox"),200).get("status"));assertEquals("TRUE",post(server,"/reason",request("isolated-abox"),200).get("truth"));}
    }
    @Test void changedFilesRequireNewSnapshotAndOldResultDoesNotChange()throws Exception{
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){
            server.start();var one=post(server,"/ontology/compile",Map.of("definition",ABoxProjectionTest.definition("<urn:abox:test:selected> {"+ABoxProjectionTest.FACTS+"}")),200);post(server,"/snapshot",snapshot(one,"before"),200);
            var two=post(server,"/ontology/compile",Map.of("definition",ABoxProjectionTest.definition("<urn:abox:test:selected> {<urn:abox:test:a> a <http://www.w3.org/2002/07/owl#NamedIndividual>.}")),200);post(server,"/snapshot",snapshot(two,"before"),409);post(server,"/snapshot",snapshot(two,"after"),200);assertEquals("UNKNOWN",post(server,"/reason",request("after"),200).get("truth"));assertEquals("TRUE",post(server,"/reason",request("before"),200).get("truth"));
        }
    }
    static Map<String,Object> request(String id){return Map.of("id",id,"questionType","entails","kind","type","subject","urn:abox:test:a","object","urn:abox:test:Party");}
    static Map<String,Object> post(SemanticServer server,String path,Map<String,Object> body,int status)throws Exception{
        var q=HttpRequest.newBuilder(URI.create("http://127.0.0.1:"+server.port()+path)).header("X-UAP-Service-Token",TOKEN).header("Content-Type","application/json").POST(HttpRequest.BodyPublishers.ofString(Json.MAPPER.writeValueAsString(body))).build();var r=HttpClient.newHttpClient().send(q,HttpResponse.BodyHandlers.ofString());assertEquals(status,r.statusCode(),r.body());return Json.MAPPER.readValue(r.body(),Map.class);
    }
}
