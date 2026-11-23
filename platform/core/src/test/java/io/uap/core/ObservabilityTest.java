package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;

import com.sun.net.httpserver.HttpServer;
import io.micrometer.tracing.Tracer;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.concurrent.atomic.AtomicReference;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.boot.test.web.server.LocalManagementPort;
import org.springframework.boot.test.web.server.LocalServerPort;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** ADR 0007: request ids, W3C trace context on internal calls, and the internal metrics port. TEST_ONLY servers. */
@org.springframework.boot.test.autoconfigure.actuate.observability.AutoConfigureObservability
@SpringBootTest(webEnvironment = SpringBootTest.WebEnvironment.RANDOM_PORT, properties = {
        "spring.datasource.url=jdbc:h2:mem:observability;DB_CLOSE_DELAY=-1", "uap.local-oidc-enabled=false", "uap.outbox-enabled=false",
        "uap.dev-token=TEST_ONLY_OBSERVABILITY_TOKEN", "uap.dev-tenant=observability", "uap.dev-subject=observability-admin",
        "uap.dev-roles=ADMIN", "uap.service-token=TEST_ONLY_OBSERVABILITY_SERVICE_TOKEN"})
class ObservabilityTest {

    @LocalServerPort int port;
    @LocalManagementPort int managementPort;
    @Autowired Tracer tracer;
    @MockitoBean RemoteServices remote;
    @Autowired CollaborationService collaboration;
    @Autowired PlatformService platform;
    final HttpClient client = HttpClient.newHttpClient();

    HttpResponse<String> get(int target, String path, String... headers) throws Exception {
        var builder = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + target + path));
        for (int i = 0; i < headers.length; i += 2) builder.header(headers[i], headers[i + 1]);
        return client.send(builder.build(), HttpResponse.BodyHandlers.ofString());
    }

    @Test
    void requestIdIsKeptWhenWellFormedAndMatchesTheErrorBody() throws Exception {
        var kept = get(port, "/api/no-such-resource", "Authorization", "Bearer TEST_ONLY_OBSERVABILITY_TOKEN", "X-Request-Id", "client-req-0001");
        assertEquals(404, kept.statusCode());
        assertEquals("client-req-0001", kept.headers().firstValue("X-Request-Id").orElseThrow());
        assertTrue(kept.body().contains("\"requestId\":\"client-req-0001\""));
        var replaced = get(port, "/api/health", "X-Request-Id", "bad id\" with spaces");
        String generated = replaced.headers().firstValue("X-Request-Id").orElseThrow();
        assertNotEquals("bad id\" with spaces", generated);
        assertTrue(RequestIdFilter.VALID.matcher(generated).matches());
        var denied = get(port, "/api/users/me");
        assertEquals(401, denied.statusCode());
        assertTrue(denied.body().contains("\"requestId\":\"" + denied.headers().firstValue("X-Request-Id").orElseThrow() + "\""));
    }

    @Test
    void metricsAndHealthOnlyOnTheManagementPortAndWithoutOtherActuatorEndpoints() throws Exception {
        assertNotEquals(port, managementPort);
        get(port, "/api/health");
        var metrics = get(managementPort, "/actuator/prometheus");
        assertEquals(200, metrics.statusCode());
        assertTrue(metrics.body().contains("http_server_requests_seconds"));
        assertTrue(metrics.body().contains("application=\"uap-core\""));
        assertEquals(200, get(managementPort, "/actuator/health").statusCode());
        for (String hidden : new String[] {"/actuator/env", "/actuator/beans", "/actuator/heapdump", "/actuator/loggers"}) {
            int status = get(managementPort, hidden).statusCode();
            assertTrue(status == 404 || status == 401 || status == 403, hidden + " -> " + status);
        }
        assertNotEquals(200, get(port, "/actuator/prometheus").statusCode(), "metrics are not on the application port");
    }

    @Test
    void internalCallsCarryTheCurrentTraceAndOnlyARouteTemplate() throws Exception {
        var received = new AtomicReference<String>();
        var stub = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        stub.createContext("/", exchange -> {
            received.set(exchange.getRequestHeaders().getFirst("traceparent"));
            exchange.sendResponseHeaders(200, 2);
            exchange.getResponseBody().write("{}".getBytes());
            exchange.close();
        });
        stub.start();
        var parent = tracer.nextSpan().name("TEST_ONLY parent").start();
        try (var scope = tracer.withSpan(parent)) {
            var builder = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + stub.getAddress().getPort() + "/runs/9f3c2a1b-0000-4000-8000-000000000001?token=secret"));
            assertEquals(200, OutboundTracing.send(client, builder, "uap-worker", "/runs/9f3c2a1b-0000-4000-8000-000000000001?token=secret",
                    HttpResponse.BodyHandlers.ofString()).statusCode());
        } finally {
            parent.end();
            stub.stop(0);
        }
        assertNotNull(received.get(), "traceparent header sent");
        assertTrue(received.get().matches("00-" + parent.context().traceId() + "-[0-9a-f]{16}-0[01]"), received.get());
        assertEquals("/runs/{id}", OutboundTracing.route("/runs/9f3c2a1b-0000-4000-8000-000000000001?token=secret"));
        assertEquals("/harness/execute", OutboundTracing.route("/harness/execute"));
        assertEquals("/workflows/{id}", OutboundTracing.route("/workflows/run_20261123120000?tenantId=t"));
    }

    @Test
    void collaborationTasksCarryTheirCreatorsTraceToTheHostButDoNotShowIt() {
        var owner = new Identity("observability-team", "owner", java.util.Set.of("ADMIN"));
        String now = PlatformService.now();
        platform.db.update("INSERT INTO platform_users VALUES (?,?,?,?,?,?,?,?,?,?,?)", owner.tenantId(), owner.subject(), "owner", "Owner", "",
                platform.json.write(java.util.List.of("ADMIN")), true, "TEST_ONLY", 1, now, now);
        collaboration.project(owner, java.util.Map.of("id", "trace-project", "name", "Trace project"));
        var parent = tracer.nextSpan().name("TEST_ONLY create task").start();
        java.util.Map<String, Object> created;
        try (var scope = tracer.withSpan(parent)) {
            created = collaboration.create(owner, "trace-project", java.util.Map.of("clientTaskId", "traced", "type", "web", "title", "traced",
                    "prompt", "TEST_ONLY task", "dependencies", java.util.List.of()));
        } finally {
            parent.end();
        }
        assertFalse(((java.util.Map<?, ?>) created.get("input")).containsKey("_traceContext"), "not shown with the task");
        var ready = collaboration.ready().stream().filter(t -> created.get("id").equals(t.get("id"))).findFirst().orElseThrow();
        assertTrue(String.valueOf(ready.get("traceContext")).startsWith("00-" + parent.context().traceId() + "-"), String.valueOf(ready.get("traceContext")));
    }
}
