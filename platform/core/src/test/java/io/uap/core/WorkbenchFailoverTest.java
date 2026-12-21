package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;

import com.sun.net.httpserver.HttpServer;
import java.io.ByteArrayOutputStream;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.nio.charset.StandardCharsets;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.Test;
import org.springframework.mock.env.MockEnvironment;
import org.springframework.mock.web.MockHttpServletRequest;

/** TEST_ONLY: the workspace proxy uses the Worker list too, skipping a Worker that cannot be reached. */
class WorkbenchFailoverTest {
    @Test
    void theWorkspaceIsServedByTheNextReachableWorker() throws Exception {
        var hits = new AtomicInteger();
        HttpServer live = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        live.createContext("/", exchange -> {
            hits.incrementAndGet();
            byte[] body = ("{\"path\":\"" + exchange.getRequestURI().getPath() + "\"}").getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, body.length);
            exchange.getResponseBody().write(body);
            exchange.close();
        });
        live.start();
        String refused;
        try (ServerSocket socket = new ServerSocket(0)) {
            refused = "http://127.0.0.1:" + socket.getLocalPort();
        }
        try {
            var env = new MockEnvironment().withProperty("uap.service-token", "TEST_ONLY_SERVICE_TOKEN")
                    .withProperty("UAP_WORKBENCH_PUBLIC_ORIGIN", "http://127.0.0.1:15173");
            var workers = new WorkerEndpoints(List.of(refused, "http://127.0.0.1:" + live.getAddress().getPort()));
            var service = new WorkbenchService(env, null, workers);
            for (int i = 0; i < 4; i++) {
                var request = new MockHttpServletRequest("GET", "/open/v1/design/capabilities");
                var response = service.external(request);
                assertEquals(200, response.getStatusCode().value());
                var out = new ByteArrayOutputStream();
                response.getBody().writeTo(out);
                assertEquals("{\"path\":\"/internal/workbench/public/legacy/open/v1/design/capabilities\"}", out.toString(StandardCharsets.UTF_8));
            }
            assertEquals(4, hits.get());
        } finally {
            live.stop(0);
        }
    }
}
