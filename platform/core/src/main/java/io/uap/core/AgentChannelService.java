package io.uap.core;

import static io.uap.core.Json.*;

import java.util.*;
import org.springframework.stereotype.Service;

/**
 * Channel registry (ADR 0003). A channel says who calls (an application principal), which agents it may use and how
 * its end users are bound. The built-in {@code workbench} channel is every signed-in platform user and is never stored.
 */
@Service
public class AgentChannelService {

    public static final String WORKBENCH = "workbench";
    static final Set<String> FIELDS = Set.of("name", "principal", "agents", "endUserBinding", "status", "expectedRevision");

    final PlatformService p;
    final Json json;
    final EndUserBindings bindings;

    public AgentChannelService(PlatformService p, Json json, EndUserBindings bindings) {
        this.p = p;
        this.json = json;
        this.bindings = bindings;
    }

    static Map<String, Object> workbench() {
        var channel = new LinkedHashMap<String, Object>();
        channel.put("id", WORKBENCH);
        channel.put("name", "平台工作台");
        channel.put("type", "workbench");
        channel.put("agents", List.of("*"));
        channel.put("endUserBinding", "none");
        channel.put("status", "ACTIVE");
        return channel;
    }

    /**
     * Channel for this request. Without a channel header the caller uses the workbench channel. A named channel must be
     * registered, active and bound to exactly this principal; anything else is refused rather than downgraded.
     */
    public Map<String, Object> resolve(Identity who, String requested) {
        if (requested == null || requested.isBlank() || WORKBENCH.equals(requested)) {
            return workbench();
        }
        var rows = p.db.queryForList("SELECT * FROM agent_channels WHERE tenant_id=? AND id=?", who.tenantId(), id(requested));
        if (rows.isEmpty()) {
            throw new ApiException(403, "CHANNEL_NOT_REGISTERED", "调用渠道未登记");
        }
        var channel = view(rows.getFirst());
        if (!who.subject().equals(channel.get("principal"))) {
            throw new ApiException(403, "CHANNEL_PRINCIPAL_MISMATCH", "当前调用方不是该渠道登记的应用身份");
        }
        if (!"ACTIVE".equals(channel.get("status"))) {
            throw new ApiException(403, "CHANNEL_DISABLED", "调用渠道已停用");
        }
        return channel;
    }

    Map<String, Object> view(Map<String, Object> row) {
        var channel = new LinkedHashMap<String, Object>();
        channel.put("id", p.text(row, "id"));
        channel.put("name", p.text(row, "name"));
        channel.put("type", p.text(row, "channel_type"));
        channel.put("principal", p.text(row, "principal_subject"));
        channel.put("agents", json.read("{\"a\":" + p.text(row, "allowed_agents") + "}").get("a"));
        channel.put("endUserBinding", p.text(row, "end_user_binding"));
        channel.put("status", p.text(row, "status"));
        channel.put("revision", PlatformService.col(row, "revision"));
        channel.put("updatedAt", p.text(row, "updated_at"));
        return channel;
    }

    static boolean allows(Map<String, Object> channel, String agentKey) {
        Object agents = channel.get("agents");
        return agents instanceof List<?> list && (list.contains("*") || list.contains(agentKey));
    }

    public List<Map<String, Object>> list(Identity who) {
        who.require("ADMIN");
        var out = new ArrayList<Map<String, Object>>();
        out.add(workbench());
        for (var row : p.db.queryForList("SELECT * FROM agent_channels WHERE tenant_id=? ORDER BY id", who.tenantId())) {
            out.add(view(row));
        }
        return out;
    }

    /** Create or update an application channel (ADMIN). Optimistic concurrency through expectedRevision. */
    public Map<String, Object> put(Identity who, String channelId, Map<String, Object> body) {
        who.require("ADMIN");
        String cid = id(channelId);
        if (WORKBENCH.equals(cid)) {
            throw ApiException.bad("内置工作台渠道不能修改");
        }
        if (!FIELDS.containsAll(body.keySet())) {
            throw ApiException.bad("渠道只接受 name、principal、agents、endUserBinding、status、expectedRevision");
        }
        String name = required(body, "name"), principal = required(body, "principal");
        String binding = Objects.toString(body.getOrDefault("endUserBinding", "none"));
        String status = Objects.toString(body.getOrDefault("status", "ACTIVE"));
        if (!"none".equals(binding) && !bindings.has(binding)) {
            throw ApiException.bad("未知的终端用户绑定方式：" + binding);
        }
        if (!Set.of("ACTIVE", "DISABLED").contains(status)) {
            throw ApiException.bad("渠道状态只能是 ACTIVE 或 DISABLED");
        }
        if (!(body.get("agents") instanceof List<?> agents) || agents.isEmpty()
                || agents.stream().anyMatch(a -> !(a instanceof String s) || s.isBlank())) {
            throw ApiException.bad("agents 必须是非空的智能体编号列表，或 [\"*\"]");
        }
        String now = PlatformService.now();
        var existing = p.db.queryForList("SELECT revision FROM agent_channels WHERE tenant_id=? AND id=?", who.tenantId(), cid);
        try {
            p.tx.execute(tx -> {
                if (existing.isEmpty()) {
                    if (body.get("expectedRevision") != null) {
                        throw ApiException.conflict("渠道不存在，不能按版本修改");
                    }
                    p.db.update("INSERT INTO agent_channels VALUES (?,?,?,?,?,?,?,?,1,?,?)", who.tenantId(), cid, name, "application",
                            principal, json.write(body.get("agents")), binding, status, now, now);
                } else {
                    long expected = PlatformService.revision(body.get("expectedRevision"));
                    int updated = p.db.update("UPDATE agent_channels SET name=?,principal_subject=?,allowed_agents=?,end_user_binding=?,status=?,"
                                    + "revision=revision+1,updated_at=? WHERE tenant_id=? AND id=? AND revision=?",
                            name, principal, json.write(body.get("agents")), binding, status, now, who.tenantId(), cid, expected);
                    if (updated != 1) {
                        throw ApiException.conflict("渠道已被修改，请读取最新版本");
                    }
                }
                return null;
            });
        } catch (org.springframework.dao.DuplicateKeyException e) {
            throw ApiException.conflict("该应用身份已登记在另一个渠道");
        }
        p.audit(who, "AGENT_CHANNEL_SAVED", cid, Map.of("principal", principal, "endUserBinding", binding, "status", status));
        return view(p.one("SELECT * FROM agent_channels WHERE tenant_id=? AND id=?", who.tenantId(), cid));
    }
}
