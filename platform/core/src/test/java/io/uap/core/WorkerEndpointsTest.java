package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.net.ServerSocket;
import java.nio.charset.StandardCharsets;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.Test;

/** Core spreads Worker calls over uap.worker-urls and moves on only when a connection could not be opened. */
class WorkerEndpointsTest {
    private final List<HttpServer> servers = new ArrayList<>();
    private final List<ServerSocket> sockets = new ArrayList<>();

    @AfterEach
    void stop() throws IOException {
        servers.forEach(server -> server.stop(0));
        for (ServerSocket socket : sockets) {
            socket.close();
        }
    }

    private String worker(AtomicInteger hits, int status) throws IOException {
        HttpServer server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> {
            hits.incrementAndGet();
            exchange.getRequestBody().readAllBytes();
            byte[] body = (status == 200 ? "{\"ok\":true}" : "{\"code\":\"WORKER_BROKEN\"}").getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(status, body.length);
            exchange.getResponseBody().write(body);
            exchange.close();
        });
        server.start();
        servers.add(server);
        return "http://127.0.0.1:" + server.getAddress().getPort();
    }

    /** An address where nothing listens: the connection is refused before anything is sent. */
    private static String refused() throws IOException {
        try (ServerSocket socket = new ServerSocket(0)) {
            return "http://127.0.0.1:" + socket.getLocalPort();
        }
    }

    /** A Worker that accepts the connection, reads the request and drops it: the request was sent. */
    private String dropsAfterRequest(AtomicInteger hits) throws IOException {
        ServerSocket socket = new ServerSocket(0);
        sockets.add(socket);
        Thread thread = new Thread(() -> {
            while (!socket.isClosed()) {
                try (var connection = socket.accept()) {
                    hits.incrementAndGet();
                    connection.getInputStream().read(new byte[4096]);
                } catch (IOException ignored) {
                    // socket closed at the end of the test
                }
            }
        });
        thread.setDaemon(true);
        thread.start();
        return "http://127.0.0.1:" + socket.getLocalPort();
    }

    private static RemoteServices remote(String... urls) {
        return new RemoteServices(new Json(new ObjectMapper()), "http://127.0.0.1:1", new WorkerEndpoints(List.of(urls)), "token", 90);
    }

    @Test
    void callsAreSpreadRoundRobin() throws IOException {
        var a = new AtomicInteger();
        var b = new AtomicInteger();
        var remote = remote(worker(a, 200), worker(b, 200));
        for (int i = 0; i < 6; i++) {
            assertEquals(Map.of("ok", true), i % 2 == 0 ? remote.workerGet("/runs/x") : remote.worker("/runs", Map.of("n", i)));
        }
        assertEquals(3, a.get());
        assertEquals(3, b.get());
    }

    @Test
    void anUnreachableWorkerIsSkipped() throws IOException {
        var live = new AtomicInteger();
        var remote = remote(refused(), worker(live, 200), refused());
        for (int i = 0; i < 6; i++) {
            assertEquals(Map.of("ok", true), remote.worker("/runs", Map.of("n", i)));
        }
        assertEquals(6, live.get());
    }

    @Test
    void aSentRequestIsNeverRetriedOnAnotherWorker() throws IOException {
        var broken = new AtomicInteger();
        var dropped = new AtomicInteger();
        var other = new AtomicInteger();
        // The Worker answered with an error: reported as it is.
        var answered = remote(worker(broken, 500), worker(other, 200));
        var rejection = assertThrows(ApiException.class, () -> answered.worker("/runs", Map.of()));
        assertEquals("WORKER_BROKEN", rejection.code);
        // The connection dropped after the request went out: the effect is unknown, so no second Worker runs it.
        var lost = remote(dropsAfterRequest(dropped), worker(other, 200));
        var unavailable = assertThrows(ApiException.class, () -> lost.worker("/runs", Map.of()));
        assertEquals("SERVICE_UNAVAILABLE", unavailable.code);
        assertEquals(1, broken.get());
        assertEquals(1, dropped.get());
        assertEquals(0, other.get());
    }

    @Test
    void noReachableWorkerIsReportedAsUnavailable() throws IOException {
        var remote = remote(refused(), refused());
        assertEquals("SERVICE_UNAVAILABLE", assertThrows(ApiException.class, () -> remote.workerGet("/runs/x")).code);
    }

    @Test
    void aSingleWorkerUrlKeepsTheOldBehaviour() {
        assertEquals(List.of("http://worker:8092"), WorkerEndpoints.parse("", "http://worker:8092/"));
        assertEquals(List.of("http://worker:8092"), WorkerEndpoints.parse(null, "http://worker:8092"));
        var legacy = new RemoteServices(null, "http://semantic:8091", "http://worker:8092", "token", 90);
        assertEquals("http://worker:8092", legacy.worker);
        assertEquals("uap-worker", legacy.peer("http://worker:8092"));
    }

    @Test
    void theListIsParsedStrictly() {
        assertEquals(List.of("http://worker:8092", "http://10.0.0.12:8092"),
                WorkerEndpoints.parse(" http://worker:8092, http://10.0.0.12:8092/ ,,http://worker:8092", "http://ignored:1"));
        var endpoints = new WorkerEndpoints(WorkerEndpoints.parse("http://worker:8092,http://10.0.0.12:8092", ""));
        assertEquals("http://worker:8092", endpoints.primary());
        assertTrue(endpoints.contains("http://10.0.0.12:8092"));
        assertEquals(List.of(List.of("http://worker:8092", "http://10.0.0.12:8092"), List.of("http://10.0.0.12:8092", "http://worker:8092")),
                List.of(endpoints.order(), endpoints.order()));
        for (String bad : List.of("ftp://worker:8092", "http://user:pass@worker:8092", "http://worker:8092?x=1", "worker:8092", "http://")) {
            assertThrows(IllegalArgumentException.class, () -> WorkerEndpoints.parse(bad, ""), bad);
        }
        assertThrows(IllegalArgumentException.class, () -> new WorkerEndpoints(WorkerEndpoints.parse(" , ", "")));
    }
}
