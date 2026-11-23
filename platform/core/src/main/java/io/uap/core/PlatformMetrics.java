package io.uap.core;

import io.micrometer.core.instrument.MeterRegistry;
import jakarta.annotation.PostConstruct;
import jakarta.annotation.PreDestroy;
import java.util.Set;
import java.util.regex.Pattern;
import org.springframework.stereotype.Component;

/**
 * Business counters for alerts and dashboards (ADR 0007). Tags are low-cardinality values only (kinds, statuses,
 * reason codes): never tenants, subjects, identifiers or content. No-op outside a Spring context (unit tests).
 */
@Component
public class PlatformMetrics {

    static final Pattern CODE = Pattern.compile("[A-Za-z][A-Za-z0-9_.-]{0,63}");
    private static volatile MeterRegistry registry;
    final MeterRegistry own;

    public PlatformMetrics(MeterRegistry registry) {
        this.own = registry;
    }

    @PostConstruct
    void register() {
        registry = own;
    }

    @PreDestroy
    void unregister() {
        if (registry == own) {
            registry = null;
        }
    }

    static String tag(String value) {
        return value != null && CODE.matcher(value).matches() ? value : "other";
    }

    /** uap_runs_created_total{kind}. */
    public static void runCreated(String kind) {
        var r = registry;
        if (r != null) r.counter("uap.runs.created", "kind", tag(kind)).increment();
    }

    /** uap_runs_finished_total{status}: COMPLETED, PARTIAL, FAILED, UNKNOWN_EFFECT, ... */
    public static void runFinished(String status) {
        var r = registry;
        if (r != null) r.counter("uap.runs.finished", "status", tag(status)).increment();
    }

    /** uap_agent_turns_total{adapter,status}. */
    public static void agentTurn(String adapter, String status) {
        var r = registry;
        if (r != null) r.counter("uap.agent.turns", "adapter", tag(adapter), "status", tag(status)).increment();
    }

    /** uap_authorization_denied_total{reason}. */
    public static void authorizationDenied(String reason) {
        var r = registry;
        if (r != null) r.counter("uap.authorization.denied", "reason", tag(reason)).increment();
    }

    static final Set<String> TERMINAL = Set.of("COMPLETED", "PARTIAL", "FAILED", "CANCELLED", "UNKNOWN_EFFECT", "REJECTED", "APPROVAL_EXPIRED");
}
