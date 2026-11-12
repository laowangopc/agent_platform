package ai.uap.semantic;
import static org.junit.jupiter.api.Assertions.*;
import java.nio.file.*;
import java.net.*;
import java.net.http.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class ReasoningHttpTest {
    @TempDir Path temporary;
    static final String TOKEN="test-only-reasoning-service-secret";
    @Test void pinnedSnapshotOverridesInjectedContentAndSurvivesRestart()throws Exception{
        var input=ReasoningEngineTest.request();input.remove("questionType");
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){
            server.start();assertEquals("READY",post(server,"/snapshot",input,200).get("status"));
            var disk=Json.MAPPER.readValue(Files.readString(temporary.resolve("snapshots/test-pinned.json")),Map.class);
            assertEquals(SnapshotStore.inputDigest(input),SnapshotStore.inputDigest(disk),Json.MAPPER.writeValueAsString(disk));
            var query=new LinkedHashMap<String,Object>(Map.of("id","test-pinned","questionType","entails","kind","type","subject","urn:reason:test:alice","object","urn:reason:test:Person","turtle","INVALID INJECTED INPUT","sourceDocuments",List.of()));
            var result=post(server,"/reason",query,200);assertEquals("TRUE",result.get("truth"));assertEquals("PINNED_DOCUMENTS",ReasoningEngineTest.explanation(result).get("sourceCoverage"));assertTrue(result.containsKey("semanticSnapshotDigest"));
            var changed=new LinkedHashMap<>(input);changed.put("sourceDocuments",List.of());post(server,"/snapshot",changed,409);
        }
        try(var restarted=new SemanticServer(0,temporary,TOKEN,30000)){restarted.start();assertEquals("TRUE",post(restarted,"/reason",Map.of("id","test-pinned","questionType","entails","kind","type","subject","urn:reason:test:alice","object","urn:reason:test:Person"),200).get("truth"));}
    }
    @Test void invalidSourceDigestAndMissingSnapshotAreNotSuccessfulQueries()throws Exception{
        try(var server=new SemanticServer(0,temporary,TOKEN,30000)){server.start();var q=ReasoningEngineTest.request();q.put("sourceDocuments",List.of(Map.of("sourceId","bad","content","x","sha256","0".repeat(64))));post(server,"/snapshot",q,422);post(server,"/reason",Map.of("id","missing"),404);}
    }
    static Map<String,Object> post(SemanticServer server,String path,Map<String,Object> body,int expected)throws Exception{
        var request=HttpRequest.newBuilder(URI.create("http://127.0.0.1:"+server.port()+path)).header("Content-Type","application/json").header("X-UAP-Service-Token",TOKEN).POST(HttpRequest.BodyPublishers.ofString(Json.MAPPER.writeValueAsString(body))).build();var response=HttpClient.newHttpClient().send(request,HttpResponse.BodyHandlers.ofString());assertEquals(expected,response.statusCode(),response.body());return Json.MAPPER.readValue(response.body(),Map.class);
    }
}
