package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.Mockito.*;

import com.sun.net.httpserver.HttpExchange;
import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayOutputStream;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.util.*;
import java.util.concurrent.ConcurrentHashMap;
import java.util.concurrent.CopyOnWriteArrayList;
import java.util.concurrent.atomic.AtomicBoolean;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/**
 * TEST_ONLY: the product-studio adapter against a loopback stand-in for the Worker channel bridge. No model, no product
 * engine and no network beyond 127.0.0.1; the Worker side of the contract is tested in
 * {@code integration_mvp/tests/test_channel_routes.py} with the real product engine.
 */
@SpringBootTest(properties = {"spring.datasource.url=jdbc:h2:mem:product-studio-adapter;DB_CLOSE_DELAY=-1", "uap.dev-token=product-test-only",
        "uap.service-token=product-test-internal", "uap.outbox-enabled=false"})
class ProductStudioAgentAdapterTest {

    static final String TENANT = "product-studio-test", SERVICE = "TEST_ONLY_PRODUCT_SERVICE_TOKEN";
    static final byte[] FILE = "{\"requirement\":\"TEST_ONLY\"}".getBytes(StandardCharsets.UTF_8);

    @Autowired PlatformService p;
    @Autowired Json json;
    @MockitoBean RemoteServices remote;

    Identity admin = new Identity(TENANT, "platform-admin", Set.of("ADMIN"));
    Identity app = new Identity(TENANT, "svc-product-studio", Set.of());
    AgentChannelService channels;
    AgentInvocationService service;
    HttpServer worker;
    final List<Map<String, String>> seen = new CopyOnWriteArrayList<>();
    final Map<String, List<String>> conversations = new ConcurrentHashMap<>();
    final Map<String, String> turns = new ConcurrentHashMap<>();
    final AtomicBoolean loseNextSubmission = new AtomicBoolean();

    static String decode(String value) {
        return value == null ? "" : new String(Base64.getUrlDecoder().decode(value), StandardCharsets.UTF_8);
    }

    void reply(HttpExchange exchange, int status, Object body) throws IOException {
        byte[] bytes = (body instanceof byte[] raw ? raw : json.write(body).getBytes(StandardCharsets.UTF_8));
        exchange.getResponseHeaders().set("Content-Type", body instanceof byte[] ? "application/json" : "application/json");
        if (body instanceof byte[]) {
            exchange.getResponseHeaders().set("Content-Disposition", "attachment; filename=\"requirements.json\"");
            exchange.getResponseHeaders().set("X-Content-SHA256", json.hash(new String(FILE, StandardCharsets.UTF_8)));
        }
        exchange.sendResponseHeaders(status, bytes.length);
        exchange.getResponseBody().write(bytes);
        exchange.close();
    }

    /** Minimal stateful stand-in for integration_mvp.channel_routes behind the Worker bridge. */
    void handle(HttpExchange exchange) throws IOException {
        var request = new HashMap<String, String>();
        request.put("method", exchange.getRequestMethod());
        request.put("path", exchange.getRequestURI().toString());
        for (String name : List.of("X-UAP-Service-Token", "X-UAP-Workbench-Mode", "X-UAP-Tenant", "X-UAP-Channel", "Authorization")) {
            request.put(name, Objects.toString(exchange.getRequestHeaders().getFirst(name), ""));
        }
        var body = new String(exchange.getRequestBody().readAllBytes(), StandardCharsets.UTF_8);
        request.put("body", body);
        seen.add(request);
        if (!SERVICE.equals(request.get("X-UAP-Service-Token")) || !"channel".equals(request.get("X-UAP-Workbench-Mode"))) {
            reply(exchange, 401, Map.of("code", "SERVICE_UNAUTHENTICATED"));
            return;
        }
        if (!"product-studio".equals(decode(request.get("X-UAP-Channel")))) {
            reply(exchange, 403, Map.of("code", "CHANNEL_CALLER_UNAVAILABLE", "message", "此渠道没有可用的产研调用方登记"));
            return;
        }
        var path = exchange.getRequestURI().getPath().substring("/internal/workbench/channel/".length());
        var parts = path.split("/");
        if (path.equals("agents")) {
            reply(exchange, 200, Map.of("agents", List.of(Map.of("id", "product-requirements-agent", "name", "需求整理", "mode", "requirements",
                    "version", "2", "reports", true))));
        } else if (path.equals("conversations")) {
            String cid = "conversation_" + (conversations.size() + 1);
            conversations.put(cid, new CopyOnWriteArrayList<>());
            reply(exchange, 200, Map.of("conversationId", cid, "revision", 1, "busy", false));
        } else if (parts[0].equals("conversations") && !conversations.containsKey(parts[1])) {
            reply(exchange, 404, Map.of("code", "NOT_FOUND"));
        } else if (parts[0].equals("conversations") && parts.length == 2) {
            reply(exchange, 200, Map.of("conversationId", parts[1], "revision", conversations.get(parts[1]).size() + 1, "busy", false));
        } else if (parts[0].equals("conversations") && parts.length == 3) {
            var turn = json.read(body);
            var runs = conversations.get(parts[1]);
            if (((Number) turn.get("expectedRevision")).intValue() != runs.size() + 1) {
                reply(exchange, 409, Map.of("code", "REVISION_CONFLICT", "message", "会话已有更新"));
                return;
            }
            String runId = "run_" + parts[1] + "_" + (runs.size() + 1);
            runs.add(runId);
            turns.put(parts[1] + "/" + turn.get("clientTurnId"), runId);
            if (loseNextSubmission.getAndSet(false)) {
                reply(exchange, 502, Map.of("code", "ENGINE_UNAVAILABLE")); // created, but the reply is lost
                return;
            }
            reply(exchange, 200, Map.of("runId", runId, "status", "RUNNING"));
        } else if (parts[0].equals("conversations") && parts.length == 4) {
            reply(exchange, 200, Map.of("runId", turns.getOrDefault(parts[1] + "/" + parts[3], "")));
        } else if (parts[0].equals("runs") && parts.length == 2) {
            reply(exchange, 200, Map.of("runId", parts[1], "status", "SUCCEEDED", "answer", "{\"requirement\":\"TEST_ONLY\"}",
                    "reportFiles", List.of(Map.of("file", "artifact_1_requirements.json", "fileName", "requirements.json", "kind", "json",
                            "sha256", json.hash(new String(FILE, StandardCharsets.UTF_8)), "bytes", FILE.length,
                            "url", "/api/open/v1/report/download?file=artifact_1_requirements.json")),
                    "error", Map.of(), "completion", Map.of("status", "COMPLETE")));
        } else if (parts[0].equals("runs") && parts.length == 3) {
            reply(exchange, 200, Map.of("events", List.of(Map.of("seq", 1, "stage", "tool", "type", "STARTED", "status", "",
                    "name", "product-output-runtime", "createdAt", "2026-12-21T00:00:00Z")), "nextCursor", 1));
        } else if (parts[0].equals("files") && parts[1].equals("artifact_1_requirements.json")) {
            reply(exchange, 200, FILE);
        } else {
            reply(exchange, 404, Map.of("code", "NOT_FOUND"));
        }
    }

    @BeforeEach
    void setup() throws IOException {
        for (String table : List.of("agent_turns", "agent_sessions", "agent_channels")) {
            p.db.update("DELETE FROM " + table + " WHERE tenant_id=?", TENANT);
        }
        worker = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        worker.createContext("/", this::handle);
        worker.start();
        var env = new MockEnvironment().withProperty("uap.worker-url", "http://127.0.0.1:" + worker.getAddress().getPort())
                .withProperty("uap.service-token", SERVICE);
        var adapter = new ProductStudioAgentAdapter(env, json, new WorkerEndpoints(env));
        var environment = mock(EnvironmentBindingService.class);
        when(environment.environmentId()).thenReturn("test-live");
        var bindings = new EndUserBindings(List.of());
        channels = new AgentChannelService(p, json, bindings);
        service = new AgentInvocationService(p, mock(RunService.class), environment, json, channels, bindings, List.of(adapter));
        channels.put(admin, "product-studio", new LinkedHashMap<>(Map.of("name", "产研平台", "principal", app.subject(),
                "agents", List.of("product:product-requirements-agent"), "endUserBinding", "none")));
    }

    @Test
    void anyWorkerServesTheChannelAndAnUnreachableOneIsSkipped() throws IOException {
        String refused;
        try (var socket = new java.net.ServerSocket(0)) {
            refused = "http://127.0.0.1:" + socket.getLocalPort();
        }
        var env = new MockEnvironment().withProperty("uap.service-token", SERVICE)
                .withProperty("uap.worker-urls", refused + ",http://127.0.0.1:" + worker.getAddress().getPort());
        var adapter = new ProductStudioAgentAdapter(env, json, new WorkerEndpoints(env));
        int before = seen.size();
        for (int i = 0; i < 2; i++) { // each address comes first once
            var builder = java.net.http.HttpRequest.newBuilder(java.net.URI.create(refused + "/ignored")).header("X-UAP-Service-Token", SERVICE)
                    .header("X-UAP-Workbench-Mode", "channel")
                    .header("X-UAP-Channel", Base64.getUrlEncoder().withoutPadding().encodeToString("product-studio".getBytes(StandardCharsets.UTF_8)));
            assertEquals(200, adapter.send(builder, "agents", java.net.http.HttpResponse.BodyHandlers.ofString()).statusCode());
        }
        assertEquals(before + 2, seen.size());
    }

    @AfterEach
    void stop() {
        worker.stop(0);
    }

    AgentCaller studio() {
        return service.caller(app, "product-studio", null);
    }

    @Test
    void catalogOnlyForTheRegisteredApplicationChannel() {
        assertEquals(List.of("product:product-requirements-agent"),
                list(service.agents(studio(), "", 0).get("items")).stream().map(r -> str(r, "key")).toList());
        // The workbench never reaches the product engine.
        int before = seen.size();
        assertTrue(list(service.agents(service.caller(admin, null, null), "", 0).get("items")).isEmpty());
        assertEquals(before, seen.size());
        // A channel without a Worker caller of the same id lists nothing.
        var other = new Identity(TENANT, "svc-other", Set.of());
        channels.put(admin, "other-studio", new LinkedHashMap<>(Map.of("name", "其他", "principal", other.subject(), "agents", List.of("*"),
                "endUserBinding", "none")));
        assertTrue(list(service.agents(service.caller(other, "other-studio", null), "", 0).get("items")).isEmpty());
    }

    @Test
    void sessionTurnRunProcessAndFileGoThroughTheChannelBridge() throws IOException {
        var session = service.create(studio(), Map.of("agentKey", "product:product-requirements-agent", "clientSessionId", "s-1"));
        String sid = str(session, "id");
        assertEquals("conversation_1", session.get("sourceId"));
        assertEquals(1, ((Number) session.get("revision")).intValue());
        String longPrompt = "需求".repeat(10000); // 20000 characters: beyond the 16000 default, within the product limit
        var after = service.turn(studio(), sid, Map.of("clientTurnId", "t-1", "expectedRevision", 1, "prompt", longPrompt));
        var submitted = seen.stream().filter(r -> r.get("path").endsWith("/turns")).findFirst().orElseThrow();
        assertEquals("POST", submitted.get("method"));
        assertEquals(TENANT, decode(submitted.get("X-UAP-Tenant")));
        assertEquals("product-studio", decode(submitted.get("X-UAP-Channel")));
        assertEquals("", submitted.get("Authorization"));
        assertEquals(Map.of("question", longPrompt, "clientTurnId", "t-1", "expectedRevision", 1), json.read(submitted.get("body")));

        var answer = list(after.get("messages")).get(1);
        assertEquals("run_conversation_1_1", answer.get("runId"));
        assertEquals("{\"requirement\":\"TEST_ONLY\"}", answer.get("content"));
        var files = list(map(answer.get("decision")).get("reportFiles"));
        assertEquals("/api/v1/runs/run_conversation_1_1/files/artifact_1_requirements.json", files.getFirst().get("downloadPath"));
        assertFalse(files.getFirst().containsKey("url"), "old /api/open/v1 links are not forwarded");
        assertEquals(2, ((Number) after.get("revision")).intValue());
        assertEquals(sid, service.run(studio(), "run_conversation_1_1").get("sessionId"));

        var process = service.process(studio(), sid, "run_conversation_1_1", 0);
        assertEquals("product-output-runtime", map(list(process.get("events")).getFirst().get("data")).get("action"));

        var download = service.download(studio(), "run_conversation_1_1", "artifact_1_requirements.json");
        var bytes = new ByteArrayOutputStream();
        download.getBody().writeTo(bytes);
        assertArrayEquals(FILE, bytes.toByteArray());
        assertEquals(json.hash(new String(FILE, StandardCharsets.UTF_8)), download.getHeaders().getFirst("x-content-sha256"));
        assertEquals(404, assertThrows(ApiException.class, () -> service.download(studio(), "run_conversation_1_1", "artifact_9.json")).status);
        assertEquals(404, assertThrows(ApiException.class, () -> service.download(studio(), "run_other", "artifact_1_requirements.json")).status);

        // Replaying the same clientTurnId never submits again.
        int posts = (int) seen.stream().filter(r -> r.get("path").endsWith("/turns")).count();
        service.turn(studio(), sid, Map.of("clientTurnId", "t-1", "expectedRevision", 1, "prompt", longPrompt));
        assertEquals(posts, seen.stream().filter(r -> r.get("path").endsWith("/turns")).count());
    }

    @Test
    void lostSubmissionReplyIsResolvedThroughTheClientTurnId() {
        String sid = str(service.create(studio(), Map.of("agentKey", "product:product-requirements-agent", "clientSessionId", "s-2")), "id");
        loseNextSubmission.set(true);
        assertEquals(503, assertThrows(ApiException.class,
                () -> service.turn(studio(), sid, Map.of("clientTurnId", "t-1", "expectedRevision", 1, "prompt", "TEST_ONLY"))).status);
        var session = service.get(studio(), sid);
        assertEquals("run_conversation_1_1", list(session.get("messages")).get(1).get("runId"));
        assertEquals(Boolean.FALSE, session.get("submissionUnknown"));
    }

    @Test
    void formInputsAndOtherChannelsAreRefused() {
        String sid = str(service.create(studio(), Map.of("agentKey", "product:product-requirements-agent", "clientSessionId", "s-3")), "id");
        assertEquals(400, assertThrows(ApiException.class, () -> service.turn(studio(), sid,
                Map.of("clientTurnId", "t-1", "expectedRevision", 1, "prompt", "TEST_ONLY", "inputs", Map.of("customerId", "x")))).status);
        assertEquals(400, assertThrows(ApiException.class, () -> service.turn(studio(), sid,
                Map.of("clientTurnId", "t-2", "expectedRevision", 1, "prompt", "x".repeat(170001)))).status);
        var other = new Identity(TENANT, "svc-other", Set.of());
        channels.put(admin, "other-studio", new LinkedHashMap<>(Map.of("name", "其他", "principal", other.subject(), "agents", List.of("*"),
                "endUserBinding", "none")));
        assertEquals(404, assertThrows(ApiException.class, () -> service.get(service.caller(other, "other-studio", null), sid)).status);
    }
}
