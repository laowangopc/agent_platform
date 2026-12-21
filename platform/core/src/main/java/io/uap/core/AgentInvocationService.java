package io.uap.core;

import static io.uap.core.Json.*;

import java.util.*;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.stereotype.Service;

/**
 * Channel-neutral agent invocation (ADR 0003): one session/turn protocol for every channel and every kind of agent.
 *
 * <p>This class owns what is identical everywhere — session identity and isolation, turn idempotency, revision
 * checks, unknown-submission handling and the auditable process view. {@link AgentAdapter}s map that onto an execution
 * engine; {@link AgentChannelService} decides which agents a channel may reach and how its end users are bound. No model
 * or fact credentials cross this boundary and the client never supplies a business subject.
 */
@Service
public class AgentInvocationService {

    /** Turn statuses; public because adapters (AgentAdapter#awaitingInput) report into them. */
    public static final String SUBMITTING = "SUBMITTING", SUBMITTED = "SUBMITTED", AWAITING_INPUT = "AWAITING_INPUT",
            REJECTED = "REJECTED", UNKNOWN = "SUBMISSION_UNKNOWN";
    static final Set<String> RUNNING = Set.of("CREATED", "RUNNING", "APPROVED", "WAITING_APPROVAL", "CANCEL_REQUESTED");
    static final int PAGE = 12, MESSAGES = 100, MAX_PROMPT = 16000;

    final PlatformService p;
    final RunService runs;
    final EnvironmentBindingService environment;
    final Json json;
    final AgentChannelService channels;
    final EndUserBindings bindings;
    final Map<String, AgentAdapter> adapters = new LinkedHashMap<>();

    public AgentInvocationService(PlatformService p, RunService runs, EnvironmentBindingService environment, Json json,
                                  AgentChannelService channels, EndUserBindings bindings, List<AgentAdapter> adapters) {
        this.p = p;
        this.runs = runs;
        this.environment = environment;
        this.json = json;
        this.channels = channels;
        this.bindings = bindings;
        for (AgentAdapter adapter : adapters) {
            if (this.adapters.put(adapter.id(), adapter) != null) {
                throw new IllegalStateException("Duplicate agent adapter " + adapter.id());
            }
        }
    }

    // ------------------------------------------------------------------ caller

    /** Resolve channel and end user for a request. The end user is mandatory exactly when the channel binds one. */
    public AgentCaller caller(Identity who, String channelId, String endUserId) {
        var channel = channels.resolve(who, channelId);
        String binding = str(channel, "endUserBinding");
        boolean supplied = endUserId != null && !endUserId.isBlank();
        if ("none".equals(binding)) {
            if (supplied) {
                throw ApiException.bad("此渠道不绑定终端用户，请不要传入 endUserId");
            }
            if (AgentChannelService.WORKBENCH.equals(str(channel, "id"))) {
                p.governance.check(who, "business.read", null, null);
            }
            return new AgentCaller(who, channel, "", Map.of(), environment.environmentId());
        }
        if (!supplied) {
            throw new ApiException(422, "END_USER_REQUIRED", "此渠道需要传入当前终端用户 endUserId");
        }
        var resolved = bindings.byType(binding).resolve(who, endUserId);
        return new AgentCaller(who, channel, endUserId, resolved, environment.environmentId());
    }

    /** Workbench caller for the legacy /api/business/agent-chat facade. */
    AgentCaller workbench(Identity who) {
        return caller(who, AgentChannelService.WORKBENCH, null);
    }

    AgentAdapter adapter(String id) {
        var adapter = adapters.get(id);
        if (adapter == null) {
            throw new ApiException(503, "AGENT_ADAPTER_UNAVAILABLE", "数字员工执行方式不可用：" + id);
        }
        return adapter;
    }

    // ------------------------------------------------------------------ catalog

    List<Map<String, Object>> catalog(AgentCaller caller) {
        var out = new ArrayList<Map<String, Object>>();
        for (var adapter : adapters.values()) {
            for (var row : adapter.catalog(caller)) {
                if (AgentChannelService.allows(caller.channel(), str(row, "key"))) {
                    out.add(row);
                }
            }
        }
        out.sort(Comparator.comparing(r -> str(r, "key")));
        return out;
    }

    static Map<String, Object> page(List<Map<String, Object>> rows, int offset) {
        if (offset < 0 || offset > 10000) {
            throw ApiException.bad("分页位置无效");
        }
        int end = Math.min(rows.size(), offset + PAGE);
        var out = new LinkedHashMap<String, Object>();
        out.put("items", offset >= rows.size() ? List.of() : rows.subList(offset, end));
        out.put("hasMore", end < rows.size());
        out.put("nextOffset", end);
        out.put("scope", "CURRENT_AUTHORIZED_CATALOG");
        return out;
    }

    public Map<String, Object> agents(AgentCaller caller, String query, int offset) {
        String q = query.strip().toLowerCase(Locale.ROOT);
        return page(catalog(caller).stream()
                .filter(r -> q.isBlank() || (str(r, "name") + str(r, "description") + r.get("skills")).toLowerCase(Locale.ROOT).contains(q))
                .toList(), offset);
    }

    // ------------------------------------------------------------------ sessions

    String sessionId(AgentCaller caller, String clientSessionId) {
        Identity who = caller.who();
        if (caller.workbench()) {
            // Same derivation as the original workbench chat, so existing conversations keep their ids.
            return "chat-" + json.hash(who.subject() + "\u0000" + caller.environmentId() + "\u0000" + clientSessionId).substring(0, 36);
        }
        return "ses-" + json.hash(String.join("\u0000", who.tenantId(), caller.channelId(), who.subject(), caller.endUserRef(),
                caller.environmentId(), clientSessionId)).substring(0, 36);
    }

    Map<String, Object> sessionView(Map<String, Object> row) {
        var value = new LinkedHashMap<String, Object>(json.read(p.text(row, "descriptor")));
        value.put("id", p.text(row, "id"));
        value.put("channelId", p.text(row, "channel_id"));
        value.put("owner", p.text(row, "caller_subject"));
        value.put("endUserRef", p.text(row, "end_user_ref"));
        value.put("endUserBinding", json.read(p.text(row, "end_user_binding")));
        value.put("environmentId", p.text(row, "environment_id"));
        value.put("agentKey", p.text(row, "agent_key"));
        value.put("adapter", p.text(row, "adapter"));
        value.put("packageId", p.text(row, "package_id"));
        value.put("version", p.text(row, "package_version"));
        value.put("agentId", p.text(row, "agent_id"));
        value.put("sourceId", p.text(row, "source_id"));
        value.put("title", p.text(row, "title"));
        value.put("updatedAt", p.text(row, "updated_at"));
        return value;
    }

    /** Load a session the caller owns, re-checking channel, end user, environment and current grants. */
    Map<String, Object> load(AgentCaller caller, String sid) {
        Identity who = caller.who();
        var rows = p.db.queryForList("SELECT * FROM agent_sessions WHERE tenant_id=? AND id=?", who.tenantId(), sid);
        if (rows.isEmpty()) {
            throw ApiException.missing();
        }
        var session = sessionView(rows.getFirst());
        if (!who.subject().equals(session.get("owner")) || !caller.channelId().equals(session.get("channelId"))
                || !caller.endUserRef().equals(session.get("endUserRef")) || !caller.environmentId().equals(session.get("environmentId"))) {
            throw ApiException.missing();
        }
        if (caller.hasEndUser() && !caller.endUser().equals(session.get("endUserBinding"))) {
            throw new ApiException(403, "END_USER_BINDING_CHANGED", "终端用户授权已变化，请新建会话");
        }
        if (caller.workbench()) {
            p.governance.check(who, "business.read", str(session, "packageId"), null);
        }
        adapter(str(session, "adapter")).checkAccess(caller, session);
        return session;
    }

    public Map<String, Object> create(AgentCaller caller, Map<String, Object> body) {
        if (!Set.of("agentKey", "clientSessionId").containsAll(body.keySet())) {
            throw ApiException.bad("只接受数字员工与本次会话编号");
        }
        String key = required(body, "agentKey"), client = id(required(body, "clientSessionId"));
        String sid = sessionId(caller, client);
        if (exists(caller, sid)) {
            return existing(caller, sid, key);
        }
        var agent = catalog(caller).stream().filter(a -> str(a, "key").equals(key)).findFirst().orElseThrow(ApiException::missing);
        if (!Boolean.TRUE.equals(agent.get("ready"))) {
            throw new ApiException(409, "AGENT_NOT_READY", str(agent, "reason"));
        }
        var adapter = adapter(str(agent, "adapter"));
        try {
            p.tx.execute(tx -> {
                String sourceId = adapter.open(caller, agent, sid);
                var descriptor = new LinkedHashMap<String, Object>();
                for (String k : List.of("name", "description", "category", "skills", "inputSchema")) {
                    if (agent.containsKey(k)) {
                        descriptor.put(k, agent.get(k));
                    }
                }
                String now = PlatformService.now();
                p.db.update("INSERT INTO agent_sessions VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,1,?,?)", sid, caller.who().tenantId(),
                        caller.channelId(), caller.who().subject(), caller.endUserRef(), json.write(caller.endUser()), caller.environmentId(),
                        caller.workbench() ? sid : client, key, adapter.id(), str(agent, "packageId"), str(agent, "version"),
                        str(agent, "agentId"), sourceId, "", json.write(descriptor), now, now);
                return null;
            });
        } catch (DuplicateKeyException e) {
            return existing(caller, sid, key); // concurrent create with the same client session id
        }
        p.audit(caller.who(), "AGENT_SESSION_CREATED", sid, Map.of("channel", caller.channelId(), "agentKey", key, "endUserBound", caller.hasEndUser()));
        return get(caller, sid);
    }

    boolean exists(AgentCaller caller, String sid) {
        return !p.db.queryForList("SELECT id FROM agent_sessions WHERE tenant_id=? AND id=?", caller.who().tenantId(), sid).isEmpty();
    }

    Map<String, Object> existing(AgentCaller caller, String sid, String key) {
        var current = load(caller, sid);
        if (!key.equals(current.get("agentKey"))) {
            throw ApiException.conflict("此会话编号已绑定其他数字员工");
        }
        return get(caller, sid);
    }

    public Map<String, Object> sessions(AgentCaller caller, String agentKey, int offset) {
        Identity who = caller.who();
        var all = new ArrayList<Map<String, Object>>();
        for (var row : p.db.queryForList("SELECT * FROM agent_sessions WHERE tenant_id=? AND channel_id=? AND caller_subject=? AND end_user_ref=? "
                        + "AND environment_id=? ORDER BY updated_at DESC,id DESC LIMIT 500",
                who.tenantId(), caller.channelId(), who.subject(), caller.endUserRef(), caller.environmentId())) {
            if (!agentKey.isBlank() && !agentKey.equals(p.text(row, "agent_key"))) {
                continue;
            }
            try {
                var session = load(caller, p.text(row, "id"));
                String title = str(session, "title").isBlank() ? str(session, "name") : str(session, "title");
                all.add(Map.of("id", session.get("id"), "agentKey", session.get("agentKey"), "name", str(session, "name"),
                        "title", title, "updatedAt", session.get("updatedAt")));
            } catch (ApiException e) {
                if (e.status != 403 && e.status != 404) {
                    throw e;
                }
            }
        }
        var out = new LinkedHashMap<>(page(all, offset));
        out.put("scope", "LATEST_500_SESSION_RECORDS_FILTERED_BY_CURRENT_OWNER_AND_ENVIRONMENT");
        return out;
    }

    // ------------------------------------------------------------------ turns

    List<Map<String, Object>> turns(String sid) {
        return p.db.queryForList("SELECT * FROM agent_turns WHERE session_id=? ORDER BY created_at,client_turn_id", sid);
    }

    String runOf(AgentCaller caller, Map<String, Object> session, Map<String, Object> turn) {
        String rid = p.text(turn, "run_id");
        return rid.isBlank() ? adapter(str(session, "adapter")).resolveRun(caller, session, p.text(turn, "client_turn_id")) : rid;
    }

    public Map<String, Object> turn(AgentCaller caller, String sid, Map<String, Object> body) {
        if (!Set.of("prompt", "inputs", "expectedRevision", "clientTurnId").containsAll(body.keySet())) {
            throw ApiException.bad("消息只接受本次问题与表单资料");
        }
        var session = load(caller, sid);
        var adapter = adapter(str(session, "adapter"));
        String key = id(required(body, "clientTurnId")), prompt = required(body, "prompt");
        if (prompt.length() > adapter.maxPrompt()) {
            throw ApiException.bad("问题不能超过" + adapter.maxPrompt() + "字");
        }
        if (body.containsKey("inputs") && !(body.get("inputs") instanceof Map)) {
            throw ApiException.bad("表单资料格式无效");
        }
        var inputs = map(body.get("inputs"));
        adapter.validateTurn(caller, session, inputs);
        long expected = PlatformService.revision(body.get("expectedRevision"));
        String digest = json.hash(json.write(Map.of("prompt", prompt, "inputs", inputs, "revision", expected)));
        var old = p.db.queryForList("SELECT digest FROM agent_turns WHERE session_id=? AND client_turn_id=?", sid, key);
        if (!old.isEmpty()) {
            if (!digest.equals(p.text(old.getFirst(), "digest"))) {
                throw ApiException.conflict("同一消息编号不能对应不同内容");
            }
            return get(caller, sid); // idempotent replay: never a second execution
        }
        if (Boolean.TRUE.equals(get(caller, sid).get("busy"))) {
            throw ApiException.conflict("上一轮仍在处理或提交结果待确认，请查询原会话");
        }
        var source = adapter.source(caller, session);
        if (((Number) source.get("revision")).longValue() != expected) {
            throw ApiException.conflict("会话已更新，请读取当前进度");
        }
        var pending = new ArrayList<String>();
        for (var t : turns(sid)) {
            if (AWAITING_INPUT.equals(p.text(t, "status"))) {
                pending.add(p.text(t, "prompt"));
            }
        }
        String now = PlatformService.now();
        p.db.update("INSERT INTO agent_turns VALUES (?,?,?,?,?,?,'','',?,?)", sid, key, caller.who().tenantId(), prompt, digest, SUBMITTING, now, now);
        String status = SUBMITTING, runId = "", errorCode = "";
        try {
            runId = adapter.submit(caller, session, source, key, expected, prompt, inputs, pending);
            status = SUBMITTED;
        } catch (ApiException e) {
            runId = adapter.resolveRun(caller, session, key);
            errorCode = e.code;
            if (adapter.awaitingInput(e)) {
                status = AWAITING_INPUT;
            } else {
                status = runId.isBlank() && e.status >= 400 && e.status < 500 ? REJECTED : UNKNOWN;
                throw e;
            }
        } finally {
            p.db.update("UPDATE agent_turns SET status=?,run_id=?,error_code=?,updated_at=? WHERE session_id=? AND client_turn_id=?",
                    status.equals(SUBMITTING) ? UNKNOWN : status, runId, errorCode, PlatformService.now(), sid, key);
            PlatformMetrics.agentTurn(adapter.id(), status.equals(SUBMITTING) ? UNKNOWN : status);
            touch(sid, str(session, "title").isBlank() ? prompt.substring(0, Math.min(prompt.length(), 60)) : str(session, "title"));
        }
        return get(caller, sid);
    }

    void touch(String sid, String title) {
        p.db.update("UPDATE agent_sessions SET title=?,revision=revision+1,updated_at=? WHERE id=?", title, PlatformService.now(), sid);
    }

    // ------------------------------------------------------------------ reads

    Map<String, Object> runSummary(AgentCaller caller, Map<String, Object> session, String runId) {
        var owner = adapter(str(session, "adapter"));
        if (owner.ownsRuns()) {
            return owner.runSummary(caller, session, runId);
        }
        var run = runs.get(caller.who(), runId);
        if (!caller.who().subject().equals(p.text(runs.row(caller.who(), runId), "subject_id"))) {
            throw ApiException.missing();
        }
        var out = new LinkedHashMap<String, Object>();
        for (String k : List.of("id", "status", "createdAt", "updatedAt", "artifactId", "version", "sourceMode")) {
            out.put(k, run.get(k));
        }
        var result = map(run.get("result"));
        out.put("summary", str(result, "summary"));
        out.put("modelUsed", Boolean.TRUE.equals(result.get("modelUsed")));
        out.put("errorCode", str(map(run.get("error")), "code"));
        var decision = adapter(str(session, "adapter")).decision(run);
        if (!decision.isEmpty()) {
            out.put("decision", decision);
        }
        return out;
    }

    public Map<String, Object> get(AgentCaller caller, String sid) {
        var session = load(caller, sid);
        var adapter = adapter(str(session, "adapter"));
        var source = adapter.source(caller, session);
        var messages = new ArrayList<Map<String, Object>>();
        boolean busy = false, unknown = false;
        String latest = "";
        var saved = turns(sid);
        int start = Math.max(0, saved.size() - MESSAGES);
        for (var row : saved.subList(start, saved.size())) {
            String turnId = sid + ":" + p.text(row, "client_turn_id"), rid = runOf(caller, session, row), status = p.text(row, "status");
            var message = new LinkedHashMap<String, Object>();
            message.put("id", turnId);
            message.put("role", "user");
            message.put("content", p.text(row, "prompt"));
            message.put("createdAt", p.text(row, "created_at"));
            message.put("runId", rid);
            messages.add(message);
            if (rid.isBlank()) {
                if (AWAITING_INPUT.equals(status) || REJECTED.equals(status)) {
                    messages.add(adapter.preflightMessage(turnId, status, p.text(row, "error_code")));
                } else {
                    unknown = true;
                    busy = true;
                }
                continue;
            }
            latest = rid;
            var run = runSummary(caller, session, rid);
            busy |= RUNNING.contains(str(run, "status"));
            var answer = new LinkedHashMap<>(run);
            answer.put("runId", rid);
            answer.put("id", rid);
            answer.put("role", "assistant");
            answer.put("content", run.get("summary"));
            messages.add(answer);
        }
        var result = new LinkedHashMap<String, Object>();
        for (String k : List.of("id", "agentKey", "name", "agentId", "packageId", "version", "adapter", "inputSchema", "channelId")) {
            result.put(k, session.get(k));
        }
        result.put("messages", messages);
        result.put("revision", source.get("revision"));
        result.put("lastRunId", latest);
        result.put("busy", busy);
        result.put("submissionUnknown", unknown);
        result.put("olderMessagesAvailable", start > 0);
        result.put("sourceId", session.get("sourceId"));
        adapter.decorateSession(caller, source, result);
        return result;
    }

    /** A run reached through one of the caller's sessions. */
    public Map<String, Object> run(AgentCaller caller, String runId) {
        var rows = p.db.queryForList("SELECT session_id FROM agent_turns WHERE tenant_id=? AND run_id=?", caller.who().tenantId(), runId);
        for (var row : rows) {
            try {
                var session = load(caller, p.text(row, "session_id"));
                var out = new LinkedHashMap<>(runSummary(caller, session, runId));
                out.put("sessionId", session.get("id"));
                return out;
            } catch (ApiException e) {
                if (e.status != 403 && e.status != 404) {
                    throw e;
                }
            }
        }
        throw ApiException.missing();
    }

    /** A file of a run reached through one of the caller's sessions; only adapters that own their runs serve files. */
    public org.springframework.http.ResponseEntity<org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody> download(
            AgentCaller caller, String runId, String file) {
        for (var row : p.db.queryForList("SELECT session_id FROM agent_turns WHERE tenant_id=? AND run_id=?", caller.who().tenantId(), runId)) {
            Map<String, Object> session;
            try {
                session = load(caller, p.text(row, "session_id"));
            } catch (ApiException e) {
                if (e.status != 403 && e.status != 404) {
                    throw e;
                }
                continue;
            }
            var owner = adapter(str(session, "adapter"));
            if (owner.ownsRuns()) {
                return owner.download(caller, session, runId, file);
            }
        }
        throw ApiException.missing();
    }

    static Map<String, Object> safeEvent(Map<String, Object> event) {
        var value = new LinkedHashMap<String, Object>();
        for (String k : List.of("seq", "type", "node", "createdAt")) {
            if (event.containsKey(k)) {
                value.put(k, event.get(k));
            }
        }
        var data = map(event.get("data"));
        var safe = new LinkedHashMap<String, Object>();
        for (String k : List.of("step", "action", "skillId", "capabilityId", "effect", "code", "status", "argumentsDigest", "outputDigest",
                "resultDigest", "planDigest", "artifactDigest")) {
            if (data.get(k) instanceof String || data.get(k) instanceof Number) {
                safe.put(k, data.get(k));
            }
        }
        value.put("data", safe);
        return value;
    }

    /** Auditable execution process of one run of this session: event metadata, tool steps, skills and model routes only. */
    public Map<String, Object> process(AgentCaller caller, String sid, String runId, long after) {
        if (after < 0) {
            throw ApiException.bad("执行事件位置无效");
        }
        var session = load(caller, sid);
        var ids = new HashSet<String>();
        for (var row : turns(sid)) {
            String rid = runOf(caller, session, row);
            if (!rid.isBlank()) {
                ids.add(rid);
            }
        }
        if (runId.isBlank()) {
            return Map.of("events", List.of(), "nextCursor", after, "steps", List.of());
        }
        if (!ids.contains(runId)) {
            throw ApiException.missing();
        }
        var owner = adapter(str(session, "adapter"));
        if (owner.ownsRuns()) {
            return owner.process(caller, session, runId, after);
        }
        Identity who = caller.who();
        var run = runs.get(who, runId);
        var row = runs.row(who, runId);
        var request = p.runRequest(row);
        var out = new LinkedHashMap<String, Object>();
        out.put("run", runSummary(caller, session, runId));
        out.put("events", List.of());
        out.put("nextCursor", after);
        if (!str(run, "status").equals("CREATED")) {
            try {
                var ctx = runs.context(who, row, request, p.snapshot(who, str(run, "snapshotId")), false);
                ctx.put("operation", "inspect");
                var result = p.remote.worker("/harness/events", Map.of("context", ctx, "after", after));
                out.put("events", list(result.get("events")).stream().map(AgentInvocationService::safeEvent).toList());
                out.put("nextCursor", result.getOrDefault("nextCursor", after));
            } catch (ApiException e) {
                out.put("eventsUnavailable", true);
                out.put("eventsErrorCode", e.code);
            }
        }
        var evidence = map(json.read(p.text(row, "result_payload")).get("evidence"));
        var steps = new ArrayList<Map<String, Object>>();
        for (var tool : list(evidence.get("toolExecution"))) {
            var step = new LinkedHashMap<String, Object>();
            for (String k : List.of("capabilityId", "status", "effect", "argumentsDigest", "replayedReceipt")) {
                if (tool.containsKey(k)) {
                    step.put(k, tool.get(k));
                }
            }
            var result = map(tool.get("result"));
            for (String k : List.of("checkedFocusCount", "shapeVersion", "shapeDigest", "state", "candidateCount", "unknownCount", "receiptDigest")) {
                if (result.containsKey(k)) {
                    step.put(k, result.get(k));
                }
            }
            steps.add(step);
        }
        out.put("steps", steps);
        out.put("skills", list(evidence.get("skillExecution")).stream().map(s -> pick(s, "skillId", "id", "guidanceLoaded", "guidanceDigest", "status")).toList());
        out.put("models", list(evidence.get("modelRoutes")).stream().map(m -> pick(m, "provider", "providerResponseModel", "schema", "providerResponseId")).toList());
        adapter(str(session, "adapter")).decorateProcess(run, out);
        return out;
    }

    static Map<String, Object> pick(Map<String, Object> source, String... keys) {
        var out = new LinkedHashMap<String, Object>();
        for (String k : keys) {
            if (source.containsKey(k)) {
                out.put(k, source.get(k));
            }
        }
        return out;
    }
}
