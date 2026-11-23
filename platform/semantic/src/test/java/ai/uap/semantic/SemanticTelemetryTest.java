package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;

import com.sun.net.httpserver.HttpServer;
import io.opentelemetry.api.trace.propagation.W3CTraceContextPropagator;
import io.opentelemetry.context.propagation.ContextPropagators;
import io.opentelemetry.sdk.OpenTelemetrySdk;
import io.opentelemetry.sdk.testing.exporter.InMemorySpanExporter;
import io.opentelemetry.sdk.trace.SdkTracerProvider;
import io.opentelemetry.sdk.trace.export.SimpleSpanProcessor;
import java.net.InetSocketAddress;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.Map;
import org.junit.jupiter.api.Test;

/** ADR 0007: a server span joins the caller's trace; attributes are only method, route and status. TEST_ONLY. */
class SemanticTelemetryTest {

    @Test
    void serverSpanContinuesTheCallersTraceWithoutContent() throws Exception {
        var spans = InMemorySpanExporter.create();
        var sdk = OpenTelemetrySdk.builder().setTracerProvider(SdkTracerProvider.builder().addSpanProcessor(SimpleSpanProcessor.create(spans)).build())
                .setPropagators(ContextPropagators.create(W3CTraceContextPropagator.getInstance())).build();
        var telemetry = new SemanticTelemetry(sdk);
        var server = HttpServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.createContext("/", exchange -> telemetry.serve(exchange, e -> {
            byte[] body = "{}".getBytes();
            e.sendResponseHeaders(200, body.length);
            e.getResponseBody().write(body);
            e.close();
        }));
        server.start();
        try {
            String trace = "4bf92f3577b34da6a3ce929d0e0e4736";
            var request = HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + server.getAddress().getPort() + "/validate?x=secret"))
                    .header("traceparent", "00-" + trace + "-00f067aa0ba902b7-01").header("X-UAP-Service-Token", "TEST_ONLY_SECRET_TOKEN_VALUE")
                    .POST(HttpRequest.BodyPublishers.ofString("{\"ontology\":\"TEST_ONLY_CONTENT\"}")).build();
            assertEquals(200, HttpClient.newHttpClient().send(request, HttpResponse.BodyHandlers.ofString()).statusCode());
        } finally {
            server.stop(0);
        }
        var span = spans.getFinishedSpanItems().getFirst();
        assertEquals("4bf92f3577b34da6a3ce929d0e0e4736", span.getTraceId());
        assertEquals("00f067aa0ba902b7", span.getParentSpanId());
        assertEquals("POST /validate", span.getName());
        String attributes = span.getAttributes().toString();
        assertFalse(attributes.contains("TEST_ONLY_SECRET_TOKEN_VALUE") || attributes.contains("TEST_ONLY_CONTENT") || attributes.contains("secret"));
        assertEquals("other", SemanticTelemetry.route("/unknown/123"));
        // Without an endpoint nothing is exported: the API's no-op implementation is used.
        assertSame(io.opentelemetry.api.OpenTelemetry.noop(), SemanticTelemetry.fromEnvironment(Map.of()).otel);
    }
}
