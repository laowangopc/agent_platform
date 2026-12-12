package ai.uap.semantic;

import com.sun.net.httpserver.*;
import java.io.*;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.time.Instant;
import java.util.*;
import java.util.concurrent.Executors;

public final class SemanticServer implements AutoCloseable {
    private final HttpServer server;
    private final WorkerRunner runner;
    private final SnapshotStore snapshots;
    private final String token;
    private final String build = BuildIdentity.build(System.getProperty("java.class.path"));
    private final String store;
    private final SemanticTelemetry telemetry = SemanticTelemetry.fromEnvironment(System.getenv());

    public SemanticServer(int port, Path data, String token, long timeoutMillis) throws Exception {
        if (token == null || token.length() < 16) throw new IllegalArgumentException("UAP_SERVICE_TOKEN must contain at least 16 characters");
        this.token = token;
        snapshots = new SnapshotStore(data.resolve("snapshots"));
        store = BuildIdentity.store(data);
        runner = new WorkerRunner(data.resolve("worker-temp"), timeoutMillis);
        server = HttpServer.create(new InetSocketAddress(System.getenv().getOrDefault("UAP_SEMANTIC_HOST", "127.0.0.1"), port), 64);
        server.createContext("/", exchange -> telemetry.serve(exchange, this::handle));
        server.setExecutor(Executors.newVirtualThreadPerTaskExecutor());
    }
    public void start() { server.start(); }
    public int port() { return server.getAddress().getPort(); }
    @Override public void close() { server.stop(0); }

    private void handle(HttpExchange exchange) throws IOException {
        String requestId = UUID.randomUUID().toString();
        try {
            String path = exchange.getRequestURI().getPath();
            if ("/health".equals(path) && "GET".equals(exchange.getRequestMethod())) {
                // Liveness and loaded library identities only; this is not a business qualification PASS.
                // build and snapshotStore decide whether Core may reuse a snapshot projected earlier; build is null when unknown.
                Map<String, Object> health = new LinkedHashMap<>(Map.of("status", "UP", "engine", Json.engines(), "capabilities", List.of("rdf", "sparql-local", "shacl-core", "owl2-dl", "feel", "dmn"), "snapshotStore", store));
                health.put("build", build);
                send(exchange, 200, health); return;
            }
            String supplied = exchange.getRequestHeaders().getFirst("X-UAP-Service-Token");
            if (supplied == null || !MessageDigest.isEqual(token.getBytes(StandardCharsets.UTF_8), supplied.getBytes(StandardCharsets.UTF_8)))
                throw new ServiceException(401, "UNAUTHORIZED", "Valid internal service token required");
            if (!"POST".equals(exchange.getRequestMethod())) throw new ServiceException(405, "METHOD_NOT_ALLOWED", "POST required");
            byte[] body = exchange.getRequestBody().readNBytes(12_000_001);
            if (body.length > 12_000_000) throw new ServiceException(413, "REQUEST_TOO_LARGE", "Maximum JSON request size is 12 MB including locked reference modules");
            Map<String, Object> request;
            try { request = path.startsWith("/exchange/jsonld/") ? Json.MAPPER.readerFor(Map.class).with(com.fasterxml.jackson.databind.DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).readValue(body) : Json.MAPPER.readValue(body, Map.class); }
            catch (Exception e) { throw new ServiceException(400, "INVALID_JSON", "A JSON object is required"); }
            Map<String, Object> result = switch (path) {
                case "/validate" -> run("validate", request);
                case "/snapshot" -> snapshot(request);
                case "/query" -> query(request);
                case "/entails" -> entails(request);
                case "/reason" -> reasoning(request);
                case "/reason/vocabulary" -> reasoningVocabulary(request);
                case "/decide" -> run("decide", request);
                case "/rules/validate" -> run("rules-validate", request);
                case "/model/generate" -> run("model-generate", request);
                case "/ontology/compile" -> run("ontology-compile", request);
                case "/ontology/preview-query" -> run("ontology-query", request);
                case "/ontology/query" -> ontologyQuery(request);
                case "/classify" -> reason(request,"classify");
                case "/satisfiable" -> reason(request,"satisfiable");
                case "/exchange/jsonld/decode" -> run("jsonld-decode", request);
                case "/exchange/jsonld/encode" -> run("jsonld-encode", request);
                case "/exchange/jsonld/contexts" -> run("jsonld-contexts", request);
                default -> throw new ServiceException(404, "NOT_FOUND", "Unknown endpoint");
            };
            send(exchange, 200, result);
        } catch (WorkerRunner.EngineTimeout e) {
            send(exchange, 504, Map.of("code", "ENGINE_TIMEOUT", "message", "Isolated engine exceeded its budget and was terminated", "requestId", requestId));
        } catch (ServiceException e) {
            send(exchange, e.status, Map.of("code", e.code, "message", e.getMessage(), "requestId", requestId));
        } catch (Exception e) {
            send(exchange, 500, Map.of("code", "INTERNAL_ERROR", "message", "Semantic service could not complete this request", "requestId", requestId));
        } finally { exchange.close(); }
    }

    private Map<String, Object> run(String operation, Map<String, Object> input) throws Exception {
        Map<String, Object> work = new LinkedHashMap<>(input); work.put("operation", operation);
        return runner.call(work);
    }
    private Map<String, Object> snapshot(Map<String, Object> request) throws Exception {
        try { ReasoningEngine.verifySources(request); }
        catch(IllegalArgumentException invalid) { throw new ServiceException(422,"SOURCE_DOCUMENT_INVALID","Pinned source identity, size or digest is invalid"); }
        String id = Json.string(request, "id");
        String digest = SnapshotStore.inputDigest(request);
        Map<String, Object> existing = snapshots.existing(id, digest);
        if (existing != null) return withStore(SnapshotStore.publicView(existing));
        Map<String, Object> validation = run("snapshot", request);
        Map<String, Object> stored = new LinkedHashMap<>();
        stored.put("id", id); stored.put("digest", digest); stored.put("createdAt", Instant.now().toString());
        stored.put("turtle", Json.string(request, "turtle")); stored.put("shapes", Json.string(request, "shapes"));
        for(String key:List.of("datasetTrig","objectTurtle","validationProfile","resolvedOntologyManifest","queries","projection","asOf","sourceDocuments","validationPlan","aboxManifest"))if(request.containsKey(key))stored.put(key,request.get(key));
        stored.put("derivedTurtle", validation.remove("derivedTurtle"));
        stored.put("assertedCount", validation.get("assertedCount")); stored.put("derivedCount", validation.get("derivedCount"));
        stored.put("consistent", validation.get("consistent")); stored.put("validation", validation); stored.put("engine", Json.engines());
        stored.put("engineBuild", build);
        stored.put("status", Boolean.TRUE.equals(validation.get("valid")) ? "READY" : "INVALID");
        return withStore(SnapshotStore.publicView(snapshots.put(stored)));
    }
    // engineBuild (stored with the snapshot, null when unknown) and snapshotStore let Core decide whether the snapshot may be reused later.
    private Map<String, Object> withStore(Map<String, Object> view) { view.put("snapshotStore", store); return view; }
    private Map<String,Object> ontologyQuery(Map<String,Object> request)throws Exception{
        var stored=snapshots.get(Json.string(request,"id"));
        if(!SnapshotStore.fullyVerified(stored)||!"READY".equals(stored.get("status")))throw new ServiceException(409,"SNAPSHOT_NOT_READY","Ontology queries require fully verified READY snapshot");
        String id=Json.string(request,"queryId");var q=OntologyEngine.maps(stored.get("queries")).stream().filter(x->id.equals(Json.string(x,"id"))).findFirst().orElseThrow(()->new ServiceException(404,"QUERY_NOT_FOUND","Query id is not in pinned snapshot"));
        var work=new LinkedHashMap<>(stored);work.put("query",q);work.put("asOf",Json.string(request,"asOf").isBlank()?stored.get("asOf"):request.get("asOf"));
        var out=new LinkedHashMap<>(run("ontology-query",work));out.put("snapshotId",stored.get("id"));out.put("resolvedOntologyManifest",stored.getOrDefault("resolvedOntologyManifest",List.of()));return out;
    }
    private Map<String,Object> reason(Map<String,Object> request,String operation)throws Exception{
        var stored=snapshots.get(Json.string(request,"id"));if(!SnapshotStore.fullyVerified(stored))throw new ServiceException(409,"SNAPSHOT_LEGACY_REBUILD_REQUIRED","Rebuild legacy snapshot before reasoning");
        var work=new LinkedHashMap<>(request);work.put("turtle",stored.get("turtle"));
        try{return run(operation,work);}catch(WorkerRunner.EngineTimeout e){return EngineWorker.answer(null,"TIMEOUT","Reasoner budget expired; no logical truth is returned",request);}
    }
    private Map<String,Object> reasoning(Map<String,Object> request)throws Exception {
        var stored=snapshots.get(Json.string(request,"id"));
        if(!SnapshotStore.fullyVerified(stored))throw new ServiceException(409,"SNAPSHOT_LEGACY_REBUILD_REQUIRED","Rebuild legacy snapshot before evidence reasoning");
        var work=new LinkedHashMap<>(request);
        work.put("turtle",stored.get("turtle"));
        work.put("sourceDocuments",stored.getOrDefault("sourceDocuments",List.of()));
        work.put("resolvedOntologyManifest",stored.getOrDefault("resolvedOntologyManifest",List.of()));
        Map<String,Object> result;
        try { result=new LinkedHashMap<>(run("reason",work)); }
        catch(WorkerRunner.EngineTimeout e) {
            result=new LinkedHashMap<>(EngineWorker.answer(null,"TIMEOUT","Reasoner budget expired; no logical truth is returned",request));
            result.put("protocolVersion",ReasoningEngine.PROTOCOL);
            result.put("proofTreeAvailable",false);
            result.put("explanation",Map.of("status","TIMEOUT","justifications",List.of()));
        }
        result.put("snapshotIntegrity",SnapshotStore.integrity(stored));
        result.put("semanticSnapshotDigest",stored.get("snapshotDigest"));
        var validation=OntologyEngine.map(stored.get("validation"));boolean current=ValidationViews.VERSION.equals(validation.get("validationProfileVersion"));boolean ready=current&&"READY".equals(stored.get("status"))&&Boolean.TRUE.equals(validation.get("valid"));
        result.put("snapshotStatus",stored.get("status"));result.put("inputQuality",current?(ready?"VERIFIED":"INVALID"):"LEGACY_NOT_REASSESSED");result.put("diagnosticOnly",!ready);result.put("businessAction",null);result.put("purpose",ready?"controlled_read_evidence":"diagnostic");
        return result;
    }
    private Map<String,Object> reasoningVocabulary(Map<String,Object> request)throws Exception {
        var stored=snapshots.get(Json.string(request,"id"));if(!SnapshotStore.fullyVerified(stored))throw new ServiceException(409,"SNAPSHOT_LEGACY_REBUILD_REQUIRED","Rebuild legacy snapshot before reasoning vocabulary queries");
        return run("reason-vocabulary",Map.of("id",stored.get("id"),"turtle",stored.get("turtle"),"search",Json.string(request,"search")));
    }
    private Map<String, Object> query(Map<String, Object> request) throws Exception {
        Map<String, Object> snapshot = snapshots.get(Json.string(request, "id"));
        String mode = Json.string(request, "mode");
        if (mode.isEmpty()) mode = "asserted";
        if (!Set.of("asserted", "materialized").contains(mode)) throw new ServiceException(400, "INVALID_MODE", "Use asserted or materialized mode");
        if ("materialized".equals(mode) && !SnapshotStore.fullyVerified(snapshot))
            throw new ServiceException(409, "SNAPSHOT_LEGACY_REBUILD_REQUIRED", "Legacy derived facts have no full content digest; rebuild under a new snapshot id");
        if ("materialized".equals(mode) && !"READY".equals(snapshot.get("status"))) throw new ServiceException(409, "SNAPSHOT_NOT_READY", "Materialized queries require a valid, consistent snapshot");
        Map<String, Object> work = new LinkedHashMap<>(request);
        work.put("mode", mode); work.put("turtle", snapshot.get("turtle")); work.put("derivedTurtle", snapshot.get("derivedTurtle"));
        Map<String, Object> result = new LinkedHashMap<>(run("query", work));
        result.put("snapshotIntegrity", SnapshotStore.integrity(snapshot));
        return result;
    }
    private Map<String, Object> entails(Map<String, Object> request) throws Exception {
        Map<String, Object> snapshot;
        try { snapshot = snapshots.get(Json.string(request, "id")); }
        catch (ServiceException e) {
            if (e.status == 404) return EngineWorker.answer(null, "NOT_FOUND", "Snapshot does not exist", request);
            throw e;
        }
        if (SnapshotStore.fullyVerified(snapshot) && Boolean.FALSE.equals(snapshot.get("consistent"))) return EngineWorker.answer(null, "INCONSISTENT", "No inference is returned for an inconsistent snapshot", request);
        Map<String, Object> work = new LinkedHashMap<>(request); work.put("turtle", snapshot.get("turtle"));
        Map<String, Object> result;
        try { result = new LinkedHashMap<>(run("entails", work)); }
        catch (WorkerRunner.EngineTimeout e) { result = EngineWorker.answer(null, "TIMEOUT", "Isolated reasoner exceeded its budget and was terminated; no truth conclusion", request); }
        result.put("snapshotIntegrity", SnapshotStore.integrity(snapshot));
        return result;
    }
    private static void send(HttpExchange exchange, int status, Object value) throws IOException {
        byte[] bytes = Json.MAPPER.writeValueAsBytes(value);
        exchange.getResponseHeaders().set("Content-Type", "application/json; charset=utf-8");
        exchange.getResponseHeaders().set("Cache-Control", "no-store");
        exchange.sendResponseHeaders(status, bytes.length);
        exchange.getResponseBody().write(bytes);
    }
    /** A Docker secret file (/run/secrets/NAME) when present, otherwise the environment variable of the same name. */
    static String secret(String name) throws IOException {
        Path file = Path.of("/run/secrets", name);
        if (Files.isReadable(file)) return Files.readString(file, StandardCharsets.UTF_8).replaceFirst("\\r?\\n$", "");
        return System.getenv(name);
    }
    public static void main(String[] args) throws Exception {
        String token = secret("UAP_SERVICE_TOKEN");
        Path data = Path.of(System.getenv().getOrDefault("UAP_SEMANTIC_DATA", "D:/CodexRuntime/universal-agent-platform/data/semantic"));
        long timeout = Long.parseLong(System.getenv().getOrDefault("UAP_ENGINE_TIMEOUT_MS", "30000"));
        SemanticServer service = new SemanticServer(Integer.parseInt(System.getenv().getOrDefault("UAP_SEMANTIC_PORT", "8091")), data, token, timeout);
        service.start();
        Runtime.getRuntime().addShutdownHook(new Thread(service::close));
        System.out.println("Semantic service listening on " + System.getenv().getOrDefault("UAP_SEMANTIC_HOST", "127.0.0.1") + ":" + service.port());
    }
}
