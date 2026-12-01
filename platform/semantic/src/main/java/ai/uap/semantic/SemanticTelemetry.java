package ai.uap.semantic;

import com.sun.net.httpserver.HttpExchange;
import io.opentelemetry.api.OpenTelemetry;
import io.opentelemetry.api.common.AttributeKey;
import io.opentelemetry.api.common.Attributes;
import io.opentelemetry.api.metrics.DoubleHistogram;
import io.opentelemetry.api.trace.Span;
import io.opentelemetry.api.trace.SpanKind;
import io.opentelemetry.api.trace.StatusCode;
import io.opentelemetry.api.trace.Tracer;
import io.opentelemetry.context.Context;
import io.opentelemetry.context.Scope;
import io.opentelemetry.context.propagation.TextMapGetter;
import io.opentelemetry.sdk.autoconfigure.AutoConfiguredOpenTelemetrySdk;
import java.util.List;
import java.util.Map;
import java.util.Set;

/**
 * Server spans and request durations for the Semantic service (ADR 0007), exported over OTLP only when
 * OTEL_EXPORTER_OTLP_ENDPOINT is set. Attributes are the method, a known route (or "other") and the status code:
 * never request bodies, ontology content or the service token.
 */
final class SemanticTelemetry {

    static final Set<String> ROUTES = Set.of("/health", "/validate", "/snapshot", "/query", "/entails", "/reason", "/reason/vocabulary",
            "/decide", "/rules/validate", "/ontology/compile", "/ontology/preview-query", "/ontology/query");
    static final AttributeKey<String> METHOD = AttributeKey.stringKey("http.request.method");
    static final AttributeKey<String> ROUTE = AttributeKey.stringKey("http.route");
    static final AttributeKey<Long> STATUS = AttributeKey.longKey("http.response.status_code");
    static final TextMapGetter<HttpExchange> HEADERS = new TextMapGetter<>() {
        @Override public Iterable<String> keys(HttpExchange carrier) { return carrier.getRequestHeaders().keySet(); }
        @Override public String get(HttpExchange carrier, String key) { return carrier == null ? null : carrier.getRequestHeaders().getFirst(key); }
    };

    final OpenTelemetry otel;
    final Tracer tracer;
    final DoubleHistogram duration;

    SemanticTelemetry(OpenTelemetry otel) {
        this.otel = otel;
        this.tracer = otel.getTracer("uap-semantic");
        this.duration = otel.getMeter("uap-semantic").histogramBuilder("http.server.request.duration").setUnit("s")
                .setExplicitBucketBoundariesAdvice(List.of(0.05, 0.1, 0.25, 0.5, 1.0, 2.0, 3.0, 5.0, 10.0, 30.0)).build();
    }

    static SemanticTelemetry fromEnvironment(Map<String, String> env) {
        String endpoint = env.getOrDefault("OTEL_EXPORTER_OTLP_ENDPOINT", "");
        if (endpoint.isBlank()) {
            return new SemanticTelemetry(OpenTelemetry.noop());
        }
        var sdk = AutoConfiguredOpenTelemetrySdk.builder()
                .addPropertiesSupplier(() -> Map.of("otel.service.name", env.getOrDefault("OTEL_SERVICE_NAME", "uap-semantic"),
                        "otel.logs.exporter", "none", "otel.exporter.otlp.protocol", "http/protobuf"))
                .build().getOpenTelemetrySdk();
        Runtime.getRuntime().addShutdownHook(new Thread(sdk::close));
        return new SemanticTelemetry(sdk);
    }

    static String route(String path) {
        if (ROUTES.contains(path)) return path;
        return path != null && path.startsWith("/exchange/jsonld/") ? "/exchange/jsonld/{format}" : "other";
    }

    interface Handler { void handle(HttpExchange exchange) throws java.io.IOException; }

    void serve(HttpExchange exchange, Handler handler) throws java.io.IOException {
        String route = route(exchange.getRequestURI().getPath());
        Context parent = otel.getPropagators().getTextMapPropagator().extract(Context.current(), exchange, HEADERS);
        Span span = tracer.spanBuilder(exchange.getRequestMethod() + " " + route).setParent(parent).setSpanKind(SpanKind.SERVER)
                .setAttribute(METHOD, exchange.getRequestMethod()).setAttribute(ROUTE, route).startSpan();
        long started = System.nanoTime();
        try (Scope ignored = span.makeCurrent()) {
            handler.handle(exchange);
        } catch (java.io.IOException | RuntimeException error) {
            span.setStatus(StatusCode.ERROR, error.getClass().getSimpleName());
            throw error;
        } finally {
            long status = exchange.getResponseCode();
            span.setAttribute(STATUS, status);
            if (status >= 500) span.setStatus(StatusCode.ERROR);
            span.end();
            duration.record((System.nanoTime() - started) / 1e9, Attributes.of(METHOD, exchange.getRequestMethod(), ROUTE, route, STATUS, status));
        }
    }
}
