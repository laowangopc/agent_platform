package io.uap.core;

import static io.uap.core.Json.*;

import java.util.*;
import org.springframework.stereotype.Service;

/** Agents of published business applications, executed through the native Harness session protocol. */
@Service
public class HarnessAgentAdapter implements AgentAdapter {

    public static final String ID = "harness";

    final PlatformService p;
    final BusinessApplicationService business;
    final HarnessService harness;

    public HarnessAgentAdapter(PlatformService p, BusinessApplicationService business, HarnessService harness) {
        this.p = p;
        this.business = business;
        this.harness = harness;
    }

    @Override
    public String id() {
        return ID;
    }

    /** Staff run Harness agents on any channel; a business-only account (BUSINESS_USER) only through the business workbench
     *  assistant, as a business entry (business.submit, server-set run marker). Staff keep the Harness manage path unchanged. */
    boolean canRun(AgentCaller caller) {
        return !Collections.disjoint(p.governance.effective(caller.who()).roles(), Set.of("ADMIN", "BUILDER", "OPERATOR"))
                || businessEntry(caller);
    }

    boolean businessEntry(AgentCaller caller) {
        return caller.workbench() && BusinessUserSurface.businessOnly(p.governance.effective(caller.who()).roles());
    }

    /** The skill names an agent of {@code pkg} declares; shared by agent adapters. */
    public static List<String> skillNames(Map<String, Object> pkg, Map<String, Object> agent) {
        var ids = PlatformService.array(agent.get("skillIds"));
        return list(pkg.get("skills")).stream().filter(s -> ids.contains(s.get("id")))
                .map(s -> str(s, "name").isBlank() ? str(s, "id") : str(s, "name")).limit(8).toList();
    }

    @Override
    public List<Map<String, Object>> catalog(AgentCaller caller) {
        if (caller.hasEndUser()) {
            return List.of(); // Harness agents run as the caller; there is no end-user binding to honour.
        }
        Identity who = caller.who();
        var out = new ArrayList<Map<String, Object>>();
        for (var app : business.apps(who)) {
            var pkg = business.latestPackage(who, str(app, "id"));
            var agent = list(pkg.get("agents")).stream().filter(a -> str(a, "id").equals(str(app, "agentId"))).findFirst().orElse(Map.of());
            if (agent.isEmpty()) {
                continue;
            }
            var entry = map(pkg.get("businessApp"));
            boolean configured = !str(entry, "mode").isBlank() && !str(entry, "agentId").isBlank();
            boolean ready = Boolean.TRUE.equals(map(app.get("readiness")).get("ready"));
            boolean runnable = canRun(caller);
            var row = new LinkedHashMap<String, Object>();
            row.put("key", "app:" + str(app, "id"));
            row.put("adapter", ID);
            row.put("name", app.get("agentName"));
            row.put("description", app.getOrDefault("description", ""));
            row.put("packageId", app.get("id"));
            row.put("version", app.get("version"));
            row.put("agentId", app.get("agentId"));
            row.put("skills", skillNames(pkg, agent));
            row.put("ready", configured && runnable && ready);
            row.put("reason", !runnable ? "会话执行权限尚未开通"
                    : !configured ? "此应用尚未配置业务对话入口，请联系维护人员。"
                    : ready ? "" : "应用资料或关联能力尚未就绪");
            row.put("category", "业务助手");
            row.put("inputSchema", app.get("inputSchema"));
            out.add(row);
        }
        return out;
    }

    @Override
    public void checkAccess(AgentCaller caller, Map<String, Object> session) {
        harness.get(caller.who(), required(session, "sourceId"));
    }

    @Override
    public String open(AgentCaller caller, Map<String, Object> agent, String sessionId) {
        var body = new LinkedHashMap<String, Object>();
        body.put("packageId", agent.get("packageId"));
        body.put("version", agent.get("version"));
        body.put("agentId", agent.get("agentId"));
        body.put("title", str(agent, "name"));
        body.put("contextPolicy", Map.of("memoryEnabled", false));
        return str(businessEntry(caller) ? harness.create(caller.who(), body, true) : harness.create(caller.who(), body), "id");
    }

    @Override
    public Map<String, Object> source(AgentCaller caller, Map<String, Object> session) {
        return harness.get(caller.who(), required(session, "sourceId"));
    }

    @Override
    public void validateTurn(AgentCaller caller, Map<String, Object> session, Map<String, Object> inputs) {
        // Inputs are validated by the published input schema inside the Harness turn.
    }

    @Override
    public String submit(AgentCaller caller, Map<String, Object> session, Map<String, Object> source, String clientTurnId,
                         long expectedRevision, String prompt, Map<String, Object> inputs, List<String> pendingPrompts) {
        var body = Map.<String, Object>of("clientTurnId", clientTurnId, "expectedRevision", expectedRevision, "prompt", prompt, "inputs", inputs);
        String sourceId = required(session, "sourceId");
        var turn = businessEntry(caller) ? harness.turn(caller.who(), sourceId, body, true) : harness.turn(caller.who(), sourceId, body);
        return str(map(turn.get("run")), "id");
    }

    @Override
    public String resolveRun(AgentCaller caller, Map<String, Object> session, String clientTurnId) {
        var rows = p.db.queryForList("SELECT run_id FROM harness_turns WHERE tenant_id=? AND session_id=? AND client_turn_id=?",
                caller.who().tenantId(), required(session, "sourceId"), clientTurnId);
        return rows.isEmpty() ? "" : p.text(rows.getFirst(), "run_id");
    }

    @Override
    public Map<String, Object> preflightMessage(String turnId, String status, String errorCode) {
        return Map.of("id", turnId + ":error", "role", "assistant", "content", "请求未能提交，请核对权限和输入后重试。",
                "status", "FAILED", "errorCode", errorCode, "preflightOnly", true);
    }
}
