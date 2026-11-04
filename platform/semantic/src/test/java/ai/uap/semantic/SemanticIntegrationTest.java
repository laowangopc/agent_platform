package ai.uap.semantic;

import org.junit.jupiter.api.*;
import org.junit.jupiter.api.io.TempDir;
import java.net.URI;
import java.net.http.*;
import java.nio.file.*;
import java.util.*;
import static org.junit.jupiter.api.Assertions.*;

class SemanticIntegrationTest {
    @TempDir Path temporary;
    private SemanticServer server;
    private final HttpClient client = HttpClient.newHttpClient();
    private static final String TOKEN = "test-token-only-not-production";
    private static final String PREFIX = "@prefix : <urn:test:> . @prefix owl: <http://www.w3.org/2002/07/owl#> . @prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> . @prefix xsd: <http://www.w3.org/2001/XMLSchema#> . ";
    private static final String ONTOLOGY = PREFIX + """
        :Person a owl:Class . :Employee a owl:Class ; rdfs:subClassOf :Person .
        :Robot a owl:Class ; owl:disjointWith :Person .
        :Contractor a owl:Class . :Alice a owl:NamedIndividual, :Employee .
        :Bob a owl:NamedIndividual, :Robot . :Carol a owl:NamedIndividual .
        :knows a owl:ObjectProperty .
        [] a owl:NegativePropertyAssertion ; owl:sourceIndividual :Alice ;
           owl:assertionProperty :knows ; owl:targetIndividual :Bob .
        """;

    @BeforeEach void start() throws Exception { server = new SemanticServer(0, temporary, TOKEN, 40_000); server.start(); }
    @AfterEach void stop() { if (server != null) server.close(); }

    @Test void jsonLdHttpAndIsolatedWorkerPreserveNumericPrecision()throws Exception{
        var fixture=new JsonLdExchangeTest();var doc=fixture.document();doc.put("amount",new java.math.BigDecimal("123456789012345678.123456789"));
        var response=client.send(HttpRequest.newBuilder(URI.create(url("/exchange/jsonld/decode"))).header("X-UAP-Service-Token",TOKEN).header("Content-Type","application/json").POST(HttpRequest.BodyPublishers.ofString(Json.MAPPER.writeValueAsString(Map.of("package",fixture.pkg(),"context",fixture.context(),"document",doc)))).build(),HttpResponse.BodyHandlers.ofString());
        assertEquals(200,response.statusCode(),response.body());var result=Json.MAPPER.readerFor(Map.class).with(com.fasterxml.jackson.databind.DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).readValue(response.body());
        assertEquals(new java.math.BigDecimal("123456789012345678.123456789"),OntologyEngine.map(OntologyEngine.maps(OntologyEngine.map(result).get("objects")).getFirst().get("values")).get("amount"));
    }

    @Test void realOwlEntailmentNegativeUnknownAndDeletion() throws Exception {
        Map<String, Object> first = post("/snapshot", Map.of("id", "first", "turtle", ONTOLOGY), 200);
        assertEquals("READY", first.get("status"));
        assertNotNull(first.get("digest"));
        assertEquals("TRUE", entail("first", "urn:test:Alice", "urn:test:Person").get("truth"));
        assertEquals("FALSE", entail("first", "urn:test:Bob", "urn:test:Person").get("truth"));
        assertEquals("UNKNOWN", entail("first", "urn:test:Carol", "urn:test:Person").get("truth"));
        assertEquals("FALSE", post("/entails", Map.of("id", "first", "kind", "objectProperty", "subject", "urn:test:Alice", "predicate", "urn:test:knows", "object", "urn:test:Bob"), 200).get("truth"));
        assertEquals("UNKNOWN", post("/entails", Map.of("id", "first", "kind", "objectProperty", "subject", "urn:test:Bob", "predicate", "urn:test:knows", "object", "urn:test:Alice"), 200).get("truth"));
        Map<String, Object> asserted = post("/query", Map.of("id", "first", "query", "ASK { <urn:test:Alice> a <urn:test:Person> }", "mode", "asserted"), 200);
        Map<String, Object> materialized = post("/query", Map.of("id", "first", "query", "ASK { <urn:test:Alice> a <urn:test:Person> }", "mode", "materialized"), 200);
        assertEquals(false, row(asserted).get("ask")); assertEquals(true, row(materialized).get("ask"));
        String deleted = ONTOLOGY.replace(":Alice a owl:NamedIndividual, :Employee", ":Alice a owl:NamedIndividual");
        post("/snapshot", Map.of("id", "second", "turtle", deleted), 200);
        assertEquals("UNKNOWN", entail("second", "urn:test:Alice", "urn:test:Person").get("truth"));
        assertEquals(false, row(post("/query", Map.of("id", "second", "query", "ASK { <urn:test:Alice> a <urn:test:Person> }", "mode", "materialized"), 200)).get("ask"));
        post("/snapshot", Map.of("id", "first", "turtle", deleted), 409);
        assertEquals(first.get("digest"), post("/snapshot", Map.of("id", "first", "turtle", ONTOLOGY), 200).get("digest"));
        server.close(); server = new SemanticServer(0, temporary, TOKEN, 40_000); server.start();
        assertEquals("TRUE", entail("first", "urn:test:Alice", "urn:test:Person").get("truth"));
    }

    @Test void beyondOwlRlQualifiedCardinalityAndClassicalNegation() throws Exception {
        String dl = PREFIX + """
            :Person a owl:Class . :hasPart a owl:ObjectProperty .
            :Rich a owl:Class ; owl:equivalentClass [ a owl:Restriction ; owl:onProperty :hasPart ;
              owl:minQualifiedCardinality "2"^^xsd:nonNegativeInteger ; owl:onClass :Person ] .
            :a a owl:NamedIndividual ; :hasPart :b, :c .
            :b a owl:NamedIndividual, :Person ; owl:differentFrom :c .
            :c a owl:NamedIndividual, :Person .
            """;
        assertEquals("READY", post("/snapshot", Map.of("id", "dl", "turtle", dl), 200).get("status"));
        assertEquals("TRUE", entail("dl", "urn:test:a", "urn:test:Rich").get("truth"));
    }

    @Test void inconsistentAndUnsupportedAreNotUnknownOrSuccess() throws Exception {
        String inconsistent = ONTOLOGY + " :Alice a :Robot .";
        Map<String, Object> validation = post("/validate", Map.of("turtle", inconsistent), 200);
        assertEquals(false, validation.get("consistent")); assertEquals(false, validation.get("valid"));
        assertEquals("INVALID", post("/snapshot", Map.of("id", "bad", "turtle", inconsistent), 200).get("status"));
        Map<String, Object> answer = entail("bad", "urn:test:Alice", "urn:test:Person");
        assertEquals("INCONSISTENT", answer.get("computeStatus")); assertNull(answer.get("truth"));
        String illegal = PREFIX + ":p a owl:ObjectProperty, owl:TransitiveProperty . :C a owl:Class ; owl:equivalentClass [ a owl:Restriction ; owl:onProperty :p ; owl:maxCardinality \"1\"^^xsd:nonNegativeInteger ] .";
        assertEquals("UNSUPPORTED", post("/validate", Map.of("turtle", illegal), 200).get("profile"));
        assertEquals("NOT_FOUND", entail("missing", "urn:test:a", "urn:test:Person").get("computeStatus"));
    }

    @Test void shaclFailureAndRemoteImportsAreRejected() throws Exception {
        String shapes = """
            @prefix sh: <http://www.w3.org/ns/shacl#> . @prefix : <urn:test:> .
            :Shape a sh:NodeShape ; sh:targetClass :Employee ; sh:property [ sh:path :name ; sh:minCount 1 ] .
            """;
        Map<String, Object> result = post("/validate", Map.of("turtle", ONTOLOGY, "shapes", shapes), 200);
        assertEquals(false, result.get("valid")); assertEquals(true, result.get("consistent"));
        assertFalse(((List<?>) result.get("violations")).isEmpty());
        post("/validate", Map.of("turtle", PREFIX + ":ont a owl:Ontology ; owl:imports <http://127.0.0.1:1/import> ."), 422);
        post("/validate", Map.of("turtle", ONTOLOGY, "shapes", shapes + " :Shape sh:sparql [ sh:select \"SELECT * WHERE { SERVICE <http://127.0.0.1:1> { ?s ?p ?o } }\" ] ."), 422);
    }

    @Test void localSparqlOnlyAndTokenFailClosed() throws Exception {
        post("/snapshot", Map.of("id", "query", "turtle", ONTOLOGY), 200);
        post("/query", Map.of("id", "query", "query", "SELECT * WHERE { SERVICE <http://127.0.0.1:1> { ?s ?p ?o } }"), 422);
        post("/query", Map.of("id", "query", "query", "SELECT * FROM <http://127.0.0.1:1/private> WHERE { ?s ?p ?o }"), 422);
        post("/query", Map.of("id", "query", "query", "INSERT DATA { <urn:s> <urn:p> <urn:o> }"), 422);
        HttpResponse<String> response = client.send(HttpRequest.newBuilder(URI.create(url("/validate"))).POST(HttpRequest.BodyPublishers.ofString("{}")).build(), HttpResponse.BodyHandlers.ofString());
        assertEquals(401, response.statusCode()); assertFalse(response.body().contains(TOKEN));
        post("/snapshot", Map.of("id", "../escape", "turtle", ONTOLOGY), 400);
    }

    @Test void actualFeelAndDmnWithMissingInputUnknown() throws Exception {
        List<Map<String, Object>> rules = List.of(
            Map.of("id", "eligible", "name", "Eligible", "expression", "amount <= limit"),
            Map.of("id", "missing", "expression", "missingValue > 1"),
            Map.of("id", "calc", "expression", "amount * 2"));
        Map<String, Object> output = post("/decide", Map.of("rules", rules, "inputs", Map.of("amount", 5, "limit", 10), "dmn", dmn()), 200);
        List<Map<String, Object>> decisions = (List<Map<String, Object>>) output.get("decisions");
        assertEquals("pass", decisions.get(0).get("status")); assertEquals(true, decisions.get(0).get("value"));
        assertEquals("unknown", decisions.get(1).get("status")); assertNull(decisions.get(1).get("value"));
        assertEquals(10, ((Number) decisions.get(2).get("value")).intValue());
        assertTrue(decisions.stream().anyMatch(d -> "approval".equals(d.get("id")) && Boolean.TRUE.equals(d.get("value")) && d.get("engine").toString().contains("DMN")));
        output = post("/decide", Map.of("rules", List.of(Map.of("id", "false", "expression", "amount > limit")), "inputs", Map.of("amount", 5, "limit", 10)), 200);
        assertEquals("fail", ((List<Map<String, Object>>) output.get("decisions")).getFirst().get("status"));
    }

    @Test void hardTimeoutTerminatesWorkerRatherThanLeavingEngineThread() throws Exception {
        WorkerRunner runner = new WorkerRunner(temporary.resolve("tiny-budget"), 1);
        long before = ProcessHandle.current().descendants().count();
        assertThrows(WorkerRunner.EngineTimeout.class, () -> runner.call(Map.of("operation", "validate", "turtle", ONTOLOGY)));
        Thread.sleep(200);
        assertTrue(ProcessHandle.current().descendants().count() <= before, "Engine child must be terminated");
        try (var files = Files.list(temporary.resolve("tiny-budget"))) { assertEquals(0, files.count()); }
    }

    @Test void childProtocolUsesUtf8RegardlessOfNativeStdoutEncoding() throws Exception {
        Path output = temporary.resolve("unicode-output.json");
        Path error = temporary.resolve("unicode-error.log");
        Process process = new ProcessBuilder(
            Path.of(System.getProperty("java.home"), "bin", "java").toString(),
            "-Dstdout.encoding=GBK", "-Dfile.encoding=GBK", "-cp",
            System.getProperty("java.class.path"), EngineWorker.class.getName())
            .redirectOutput(output.toFile()).redirectError(error.toFile()).start();
        try {
            try (var input = process.getOutputStream()) {
                Json.MAPPER.writeValue(input, Map.of("operation", "decide", "rules",
                    List.of(Map.of("id", "unicode", "name", "额度校验 \uD83D\uDD0E", "expression", "1 = 1"))));
            }
            assertTrue(process.waitFor(30, java.util.concurrent.TimeUnit.SECONDS));
            assertEquals(0, process.exitValue());
            String protocol = Files.readString(output, java.nio.charset.StandardCharsets.UTF_8);
            assertTrue(protocol.startsWith("UAP_RESULT:"));
            Map<?, ?> result = Json.MAPPER.readValue(protocol.substring(11), Map.class);
            Map<?, ?> decision = (Map<?, ?>) ((List<?>) result.get("decisions")).getFirst();
            assertEquals("额度校验 \uD83D\uDD0E", decision.get("name"));
            assertEquals("pass", decision.get("status"));
        } finally { if (process.isAlive()) { process.destroyForcibly(); process.waitFor(); } }
    }

    private Map<String, Object> entail(String id, String subject, String object) throws Exception {
        return post("/entails", Map.of("id", id, "kind", "type", "subject", subject, "object", object), 200);
    }
    private Map<String, Object> post(String path, Object body, int expected) throws Exception {
        HttpRequest request = HttpRequest.newBuilder(URI.create(url(path))).header("Content-Type", "application/json").header("X-UAP-Service-Token", TOKEN).POST(HttpRequest.BodyPublishers.ofString(Json.MAPPER.writeValueAsString(body))).build();
        HttpResponse<String> response = client.send(request, HttpResponse.BodyHandlers.ofString());
        assertEquals(expected, response.statusCode(), path + ": " + response.body());
        return Json.MAPPER.readValue(response.body(), Map.class);
    }
    private String url(String path) { return "http://127.0.0.1:" + server.port() + path; }
    private Map<?, ?> row(Map<String, Object> result) { return (Map<?, ?>) ((List<?>) result.get("rows")).getFirst(); }
    private String dmn() { return """
        <?xml version="1.0" encoding="UTF-8"?>
        <definitions xmlns="https://www.omg.org/spec/DMN/20191111/MODEL/" id="d" name="SyntheticDecision" namespace="urn:uap:test:decision">
          <inputData id="amount" name="amount"><variable name="amount" typeRef="number"/></inputData>
          <decision id="approval" name="approval"><variable name="approval" typeRef="boolean"/>
            <informationRequirement><requiredInput href="#amount"/></informationRequirement>
            <literalExpression><text>amount &lt;= 10</text></literalExpression>
          </decision>
        </definitions>
        """; }
}
