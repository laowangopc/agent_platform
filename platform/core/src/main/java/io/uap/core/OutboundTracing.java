package io.uap.core;

import io.micrometer.tracing.Span;
import io.micrometer.tracing.Tracer;
import io.micrometer.tracing.propagation.Propagator;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import java.io.IOException;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.util.regex.Pattern;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.stereotype.Component;

/**
 * Client spans and W3C trace context for Core's internal calls (Worker, Semantic, OPA), which use the JDK HttpClient
 * that Spring does not instrument. Spans carry only the peer service, method, a route template (identifiers and the
 * query string removed) and the status code: never headers, bodies or credentials (ADR 0007).
 */
@Component
public class OutboundTracing {

    static final Pattern IDENTIFIER = Pattern.compile("[0-9a-fA-F-]{16,}|.*\\d.*\\d.*\\d.*|.{41,}");
    private static volatile OutboundTracing current;

    final ObjectProvider<Tracer> tracer;
    final ObjectProvider<Propagator> propagator;

    public OutboundTracing(ObjectProvider<Tracer> tracer, ObjectProvider<Propagator> propagator) {
        this.tracer = tracer;
        this.propagator = propagator;
    }

    @PostConstruct
    void register() {
        current = this;
    }

    @PreDestroy
    void unregister() {
        if (current == this) {
            current = null;
        }
    }

    /** The current span as a W3C traceparent, or "" when there is none (stored with work handed to other processes). */
    public static String currentTraceparent() {
        var self = current;
        Tracer tracer = self == null ? null : self.tracer.getIfAvailable();
        var span = tracer == null ? null : tracer.currentSpan();
        if (span == null) {
            return "";
        }
        var context = span.context();
        return "00-" + context.traceId() + "-" + context.spanId() + "-" + (Boolean.TRUE.equals(context.sampled()) ? "01" : "00");
    }

    /** "/runs/9f3c.../events?after=3" -> "/runs/{id}/events". */
    static String route(String path) {
        String bare = path == null ? "" : path.split("[?#]", 2)[0];
        var out = new StringBuilder();
        for (String segment : bare.split("/")) {
            if (segment.isEmpty()) {
                continue;
            }
            out.append('/').append(IDENTIFIER.matcher(segment).matches() ? "{id}" : segment);
        }
        return out.isEmpty() ? "/" : out.toString();
    }

    /** Send {@code builder} with a client span named "METHOD route" for {@code peer}; plain send when tracing is off. */
    public static <T> HttpResponse<T> send(HttpClient client, HttpRequest.Builder builder, String peer, String path,
                                           HttpResponse.BodyHandler<T> handler) throws IOException, InterruptedException {
        var self = current;
        Tracer tracer = self == null ? null : self.tracer.getIfAvailable();
        Propagator propagator = self == null ? null : self.propagator.getIfAvailable();
        if (tracer == null || propagator == null) {
            return client.send(builder.build(), handler);
        }
        HttpRequest probe = builder.copy().build();
        String route = route(path);
        Span.Builder spanBuilder = tracer.spanBuilder().name(probe.method() + " " + route).kind(Span.Kind.CLIENT)
                .tag("peer.service", peer).tag("http.request.method", probe.method()).tag("url.template", route);
        if (tracer.currentTraceContext().context() != null) {
            spanBuilder.setParent(tracer.currentTraceContext().context());
        }
        Span span = spanBuilder.start();
        try (Tracer.SpanInScope ignored = tracer.withSpan(span)) {
            propagator.inject(span.context(), builder, HttpRequest.Builder::setHeader);
            HttpResponse<T> response = client.send(builder.build(), handler);
            span.tag("http.response.status_code", String.valueOf(response.statusCode()));
            if (response.statusCode() >= 500) {
                span.error(new IllegalStateException("HTTP " + response.statusCode()));
            }
            return response;
        } catch (IOException | InterruptedException | RuntimeException error) {
            span.tag("error.type", error.getClass().getSimpleName());
            span.error(error);
            throw error;
        } finally {
            span.end();
        }
    }
}
