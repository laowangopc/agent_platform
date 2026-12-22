package io.uap.core;

import static io.uap.core.Json.*;

import java.io.IOException;
import java.io.InputStream;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpRequest;
import java.net.http.HttpResponse;
import java.nio.charset.StandardCharsets;
import java.time.Duration;
import java.util.*;
import java.util.regex.Pattern;
import org.springframework.core.env.Environment;
import org.springframework.http.HttpHeaders;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.stereotype.Service;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

/**
 * Product-studio agents (research, requirements, demo, materials) for registered application channels.
 *
 * <p>Execution stays in the accepted product engine of the Worker ({@code integration_mvp}): its frozen output contract,
 * schema validation, artifact sealing and conversation history are unchanged. Core authenticates the channel principal and
 * calls the Worker over the service-token bridge in {@code channel} mode; the Worker caller registered under the same id as
 * the channel decides which product agents and capabilities apply. Runs, conversations and files stay in the Worker, so this
 * adapter {@link #ownsRuns() owns its runs}.
 */
@Service
public class ProductStudioAgentAdapter implements AgentAdapter {

    public static final String ID = "product-studio";
    static final String KEY_PREFIX = "product:";
    /** Same ceiling as the product gateway (170000 characters); larger requests are refused, never truncated. */
    static final int MAX_QUESTION = 170000;
    static final Pattern SEGMENT = Pattern.compile("[A-Za-z0-9][A-Za-z0-9_.-]{0,127}");
    static final Pattern FILE = Pattern.compile("[A-Za-z0-9][A-Za-z0-9_.-]{0,254}");
    static final long DOWNLOAD_LIMIT = 300L * 1024 * 1024;

    final Json json;
    final WorkerEndpoints workers;
    final String serviceToken;
    final HttpClient client;

    public ProductStudioAgentAdapter(Environment env, Json json, WorkerEndpoints workers) {
        this.json = json;
        this.workers = workers;
        this.client = workers.secure(HttpClient.newBuilder().version(HttpClient.Version.HTTP_1_1).connectTimeout(Duration.ofSeconds(5))
                .followRedirects(HttpClient.Redirect.NEVER)).build();
        this.serviceToken = env.getProperty("uap.service-token", "");
    }

    @Override
    public String id() {
        return ID;
    }

    /** Only registered application channels without end users; the workbench keeps using published business apps. */
    static boolean eligible(AgentCaller caller) {
        return !caller.workbench() && !caller.hasEndUser() && "none".equals(caller.binding());
    }

    // ------------------------------------------------------------------ Worker bridge

    static String encoded(String text) {
        return Base64.getUrlEncoder().withoutPadding().encodeToString(text.getBytes(StandardCharsets.UTF_8));
    }

    static String segment(String value) {
        if (value == null || !SEGMENT.matcher(value).matches()) {
            throw ApiException.missing();
        }
        return value;
    }

    HttpRequest.Builder request(AgentCaller caller, String path) {
        if (serviceToken.isBlank()) {
            throw new ApiException(503, "PRODUCT_STUDIO_UNAVAILABLE", "产研智能体暂不可用：未配置内部服务身份");
        }
        return HttpRequest.newBuilder(URI.create(workers.primary() + "/internal/workbench/channel/" + path)).timeout(Duration.ofSeconds(60))
                .header("X-UAP-Service-Token", serviceToken).header("X-UAP-Workbench-Mode", "channel")
                .header("X-UAP-Tenant", encoded(caller.who().tenantId())).header("X-UAP-Channel", encoded(caller.channelId()));
    }

    <T> HttpResponse<T> send(HttpRequest.Builder builder, String path, HttpResponse.BodyHandler<T> handler) {
        try {
            // Any Worker serves the channel (shared state database and files); the next one is tried only when no connection opened.
            return workers.call(base -> OutboundTracing.send(client, builder.copy().uri(URI.create(base + "/internal/workbench/channel/" + path)),
                    "uap-worker", "/internal/workbench/channel/" + path, handler));
        } catch (InterruptedException e) {
            Thread.currentThread().interrupt();
            throw new ApiException(503, "PRODUCT_STUDIO_UNAVAILABLE", "产研智能体请求被中断");
        } catch (IOException e) {
            throw new ApiException(503, "PRODUCT_STUDIO_UNAVAILABLE", "产研智能体暂时不可用，请稍后查询原会话");
        }
    }

    ApiException failure(int status, String body) {
        Map<String, Object> error = Map.of();
        try {
            error = map(json.readAny(body));
        } catch (RuntimeException ignored) {
            // Non-JSON failure bodies are not forwarded.
        }
        if (status == 404) {
            return ApiException.missing();
        }
        if (status >= 500) {
            return new ApiException(503, "PRODUCT_STUDIO_UNAVAILABLE", "产研智能体暂时不可用，请稍后查询原会话");
        }
        String code = str(error, "code").isBlank() ? "PRODUCT_STUDIO_REJECTED" : str(error, "code");
        String message = str(error, "message").isBlank() ? "产研智能体拒绝了本次请求" : str(error, "message");
        return new ApiException(status, code, message);
    }

    Map<String, Object> call(AgentCaller caller, String method, String path, Map<String, Object> body) {
        var builder = request(caller, path);
        if (body == null) {
            builder.method(method, HttpRequest.BodyPublishers.noBody());
        } else {
            builder.header("Content-Type", "application/json").method(method, HttpRequest.BodyPublishers.ofString(json.write(body)));
        }
        var response = send(builder, path, HttpResponse.BodyHandlers.ofString());
        if (response.statusCode() >= 300) {
            throw failure(response.statusCode(), response.body());
        }
        try {
            return map(json.readAny(response.body()));
        } catch (RuntimeException e) {
            throw new ApiException(503, "PRODUCT_STUDIO_UNAVAILABLE", "产研智能体返回了无法识别的结果");
        }
    }

    // ------------------------------------------------------------------ AgentAdapter

    @Override
    public int maxPrompt() {
        return MAX_QUESTION;
    }

    @Override
    public List<Map<String, Object>> catalog(AgentCaller caller) {
        if (!eligible(caller)) {
            return List.of();
        }
        Map<String, Object> result;
        try {
            result = call(caller, "GET", "agents", null);
        } catch (ApiException e) {
            // No Worker caller registered under this channel id (or the Worker is down): no product agents, other adapters unaffected.
            return List.of();
        }
        var out = new ArrayList<Map<String, Object>>();
        for (var agent : list(result.get("agents"))) {
            String agentId = str(agent, "id");
            if (!SEGMENT.matcher(agentId).matches()) {
                continue;
            }
            var row = new LinkedHashMap<String, Object>();
            row.put("key", KEY_PREFIX + agentId);
            row.put("adapter", ID);
            row.put("name", str(agent, "name").isBlank() ? agentId : str(agent, "name"));
            row.put("description", "产研" + str(agent, "mode") + "智能体；输出按固定契约校验并封存工件");
            row.put("packageId", ID);
            row.put("version", str(agent, "version"));
            row.put("agentId", agentId);
            row.put("skills", List.of());
            row.put("ready", true);
            row.put("reason", "");
            row.put("category", "产研助手");
            row.put("mode", str(agent, "mode"));
            row.put("reports", Boolean.TRUE.equals(agent.get("reports")));
            row.put("inputSchema", Map.of("type", "object", "properties", Map.of(), "additionalProperties", false));
            out.add(row);
        }
        return out;
    }

    @Override
    public void checkAccess(AgentCaller caller, Map<String, Object> session) {
        if (!eligible(caller)) {
            throw ApiException.missing();
        }
        call(caller, "GET", "conversations/" + segment(str(session, "sourceId")), null);
    }

    @Override
    public String open(AgentCaller caller, Map<String, Object> agent, String sessionId) {
        var created = call(caller, "POST", "conversations", Map.of("agent", required(agent, "agentId")));
        return segment(str(created, "conversationId"));
    }

    @Override
    public Map<String, Object> source(AgentCaller caller, Map<String, Object> session) {
        return call(caller, "GET", "conversations/" + segment(str(session, "sourceId")), null);
    }

    @Override
    public void validateTurn(AgentCaller caller, Map<String, Object> session, Map<String, Object> inputs) {
        if (!inputs.isEmpty()) {
            throw ApiException.bad("产研智能体只接受问题正文；项目输入请写在问题中");
        }
    }

    @Override
    public String submit(AgentCaller caller, Map<String, Object> session, Map<String, Object> source, String clientTurnId,
                         long expectedRevision, String prompt, Map<String, Object> inputs, List<String> pendingPrompts) {
        var body = new LinkedHashMap<String, Object>();
        body.put("question", prompt);
        body.put("clientTurnId", clientTurnId);
        body.put("expectedRevision", expectedRevision);
        var run = call(caller, "POST", "conversations/" + segment(str(session, "sourceId")) + "/turns", body);
        return segment(str(run, "runId"));
    }

    @Override
    public String resolveRun(AgentCaller caller, Map<String, Object> session, String clientTurnId) {
        try {
            var found = call(caller, "GET", "conversations/" + segment(str(session, "sourceId")) + "/turns/" + segment(clientTurnId), null);
            String runId = str(found, "runId");
            return runId.isBlank() || !SEGMENT.matcher(runId).matches() ? "" : runId;
        } catch (ApiException e) {
            return ""; // still unknown; the turn keeps SUBMISSION_UNKNOWN and is resolved on a later read
        }
    }

    @Override
    public Map<String, Object> preflightMessage(String turnId, String status, String errorCode) {
        return Map.of("id", turnId + ":error", "role", "assistant", "content", "请求未能提交，请核对权限和问题后重试。",
                "status", "FAILED", "errorCode", errorCode, "preflightOnly", true);
    }

    @Override
    public boolean ownsRuns() {
        return true;
    }

    @Override
    public Map<String, Object> runSummary(AgentCaller caller, Map<String, Object> session, String runId) {
        var payload = call(caller, "GET", "runs/" + segment(runId), null);
        String answer = str(payload, "answer");
        var out = new LinkedHashMap<String, Object>();
        out.put("id", runId);
        out.put("status", str(payload, "status"));
        out.put("summary", answer);
        out.put("modelUsed", !answer.isBlank());
        out.put("errorCode", str(map(payload.get("error")), "code"));
        var files = new ArrayList<Map<String, Object>>();
        for (var item : payload.get("reportFiles") instanceof List<?> ? list(payload.get("reportFiles")) : List.<Map<String, Object>>of()) {
            String file = str(item, "file");
            if (!FILE.matcher(file).matches()) {
                continue;
            }
            var entry = new LinkedHashMap<String, Object>();
            entry.put("file", file);
            entry.put("fileName", str(item, "fileName"));
            entry.put("kind", str(item, "kind"));
            entry.put("sha256", str(item, "sha256"));
            entry.put("bytes", item.get("bytes"));
            entry.put("downloadPath", "/api/v1/runs/" + runId + "/files/" + file);
            files.add(entry);
        }
        var decision = new LinkedHashMap<String, Object>();
        decision.put("answer", answer);
        decision.put("reportFiles", files);
        for (String k : List.of("completion", "artifactDelivery", "artifactErrors", "traceCompleteness")) {
            if (payload.get(k) != null) {
                decision.put(k, payload.get(k));
            }
        }
        out.put("decision", decision);
        return out;
    }

    @Override
    public Map<String, Object> process(AgentCaller caller, Map<String, Object> session, String runId, long after) {
        var out = new LinkedHashMap<String, Object>();
        out.put("run", runSummary(caller, session, runId));
        try {
            var result = call(caller, "GET", "runs/" + segment(runId) + "/events?after=" + after, null);
            var events = new ArrayList<Map<String, Object>>();
            for (var event : list(result.get("events"))) {
                var value = new LinkedHashMap<String, Object>();
                value.put("seq", event.get("seq"));
                value.put("type", str(event, "type"));
                value.put("node", str(event, "stage"));
                value.put("createdAt", str(event, "createdAt"));
                var data = new LinkedHashMap<String, Object>();
                if (!str(event, "status").isBlank()) {
                    data.put("status", str(event, "status"));
                }
                if (!str(event, "name").isBlank()) {
                    data.put("action", str(event, "name"));
                }
                value.put("data", data);
                events.add(value);
            }
            out.put("events", events);
            out.put("nextCursor", result.getOrDefault("nextCursor", after));
        } catch (ApiException e) {
            out.put("events", List.of());
            out.put("nextCursor", after);
            out.put("eventsUnavailable", true);
            out.put("eventsErrorCode", e.code);
        }
        out.put("steps", List.of());
        out.put("skills", List.of());
        out.put("models", List.of());
        return out;
    }

    @Override
    public ResponseEntity<StreamingResponseBody> download(AgentCaller caller, Map<String, Object> session, String runId, String file) {
        if (file == null || !FILE.matcher(file).matches()) {
            throw ApiException.missing();
        }
        var files = list(map(runSummary(caller, session, runId).get("decision")).get("reportFiles"));
        if (files.stream().noneMatch(f -> file.equals(str(f, "file")))) {
            throw ApiException.missing();
        }
        String path = "files/" + file;
        var response = send(request(caller, path).timeout(Duration.ofSeconds(600)).GET(), path, HttpResponse.BodyHandlers.ofInputStream());
        if (response.statusCode() != 200) {
            String body;
            try (InputStream input = response.body()) {
                body = new String(input.readNBytes(64 * 1024), StandardCharsets.UTF_8);
            } catch (IOException e) {
                body = "";
            }
            throw failure(response.statusCode(), body);
        }
        var headers = new HttpHeaders();
        headers.setCacheControl("no-store");
        headers.set("X-Content-Type-Options", "nosniff");
        headers.set("Referrer-Policy", "no-referrer");
        for (String name : List.of("content-type", "content-disposition", "x-content-sha256", "content-length")) {
            response.headers().firstValue(name).ifPresent(value -> headers.set(name, value));
        }
        StreamingResponseBody body = output -> {
            try (InputStream input = response.body()) {
                byte[] buffer = new byte[64 * 1024];
                long count = 0;
                int read;
                while ((read = input.read(buffer)) != -1) {
                    count += read;
                    if (count > DOWNLOAD_LIMIT) {
                        throw new IOException("Product artifact exceeds the download limit");
                    }
                    output.write(buffer, 0, read);
                }
            }
        };
        return new ResponseEntity<>(body, headers, HttpStatus.OK);
    }
}
