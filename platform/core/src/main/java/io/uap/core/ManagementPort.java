package io.uap.core;

import jakarta.servlet.http.HttpServletRequest;
import java.util.Set;
import org.springframework.core.env.Environment;

/** The internal management port serves only health and Prometheus metrics, without login (ADR 0007). */
final class ManagementPort {

    static final Set<String> PATHS = Set.of("/actuator/health", "/actuator/prometheus");

    private ManagementPort() {
    }

    static boolean isManagementRequest(HttpServletRequest request, Environment env) {
        // local.management.port is the port actually bound (it differs from the configured one when that is 0).
        String management = env.getProperty("local.management.port", env.getProperty("management.server.port", ""));
        String application = env.getProperty("local.server.port", env.getProperty("server.port", "8088"));
        return !management.isBlank() && !management.equals(application) && management.equals(String.valueOf(request.getLocalPort()))
                && PATHS.contains(request.getRequestURI());
    }
}
