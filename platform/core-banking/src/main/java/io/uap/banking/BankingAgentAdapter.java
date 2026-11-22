package io.uap.banking;

import static io.uap.core.Json.*;
import io.uap.core.Json;
import io.uap.core.AgentAdapter;
import io.uap.core.AgentCaller;
import io.uap.core.AgentInvocationService;
import io.uap.core.ApiException;
import io.uap.core.EnvironmentBindingService;
import io.uap.core.HarnessAgentAdapter;
import io.uap.core.Identity;
import io.uap.core.spi.ExtensionStore;

import java.util.*;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.stereotype.Service;

/**
 * Banking extension: the wealth/loan recommendation agent.
 *
 * <p>Two execution paths share this adapter. A workbench user is bound to a customer by the platform customer scope
 * ({@link BankingService}); an application channel's end user is bound by {@link BankBusinessSubject} and executed through
 * {@link ExternalBankingService}. Bank facts and identity are always server bound; turns may not carry inputs.
 */
@Service
public class BankingAgentAdapter implements AgentAdapter {

    public static final String ID = "banking";
    static final String KEY = "bank:recommendation";
    static final String AGENT = "wealth-loan-recommender";

    final ExtensionStore p;
    final Json json;
    final BankingService bank;
    final EnvironmentBindingService environment;
    final ObjectProvider<ExternalBankingService> external;
    final ObjectProvider<BankBusinessSubject> subjects;

    public BankingAgentAdapter(ExtensionStore p, Json json, BankingService bank, EnvironmentBindingService environment,
                               ObjectProvider<ExternalBankingService> external, ObjectProvider<BankBusinessSubject> subjects) {
        this.p = p;
        this.json = json;
        this.bank = bank;
        this.environment = environment;
        this.external = external;
        this.subjects = subjects;
    }

    @Override
    public String id() {
        return ID;
    }

    boolean endUser(AgentCaller caller) {
        return caller.hasEndUser();
    }

    Map<String, Object> config(AgentCaller caller) {
        return endUser(caller) ? subjects.getObject().config() : bank.config();
    }

    @Override
    public List<Map<String, Object>> catalog(AgentCaller caller) {
        if (endUser(caller) && !BankBusinessSubject.TYPE.equals(caller.binding())) {
            return List.of();
        }
        Identity who = caller.who();
        try {
            if (endUser(caller)) {
                subjects.getObject().application(who);
            } else {
                bank.customer(who);
            }
            var cfg = config(caller);
            var pkg = environment.released(who, required(cfg, "packageId"));
            if (!str(pkg, "version").equals(required(cfg, "packageVersion"))) {
                throw ApiException.conflict("银行运行版本与已部署版本不一致");
            }
            if (!"product-recommendation/1".equals(str(map(pkg.get("metadata")), "taskContract"))) {
                throw ApiException.conflict("银行会话能力未配置");
            }
            var agent = list(pkg.get("agents")).stream().filter(a -> str(a, "id").equals(AGENT)).findFirst().orElseThrow(ApiException::missing);
            var row = new LinkedHashMap<String, Object>();
            row.put("key", KEY);
            row.put("adapter", ID);
            row.put("name", agent.getOrDefault("name", "理财与贷款助手"));
            row.put("description", "查询当前已授权客户的理财与贷款，核对规则、排序及推荐依据。");
            row.put("packageId", pkg.get("id"));
            row.put("version", pkg.get("version"));
            row.put("agentId", agent.get("id"));
            row.put("skills", HarnessAgentAdapter.skillNames(pkg, agent));
            row.put("ready", true);
            row.put("category", "金融助手");
            row.put("reason", "");
            row.put("inputSchema", Map.of("type", "object", "properties", Map.of()));
            return List.of(row);
        } catch (ApiException e) {
            if (e.status != 403 && e.status != 404 && e.status != 503) {
                throw e;
            }
            return List.of(); // not granted here: the agent is simply not offered
        }
    }

    @Override
    public void checkAccess(AgentCaller caller, Map<String, Object> session) {
        if (endUser(caller)) {
            external.getObject().session(caller.who(), caller.endUserRef(), required(session, "sourceId"));
        } else {
            bank.customer(caller.who());
        }
    }

    @Override
    public String open(AgentCaller caller, Map<String, Object> agent, String sessionId) {
        if (endUser(caller)) {
            var body = Map.<String, Object>of("userId", caller.endUserRef(), "clientSessionId", sessionId, "mode", "auto");
            return str(external.getObject().create(caller.who(), body), "id");
        }
        return str(bank.create(caller.who(), Map.of("clientSessionId", sessionId, "mode", "auto")), "id");
    }

    @Override
    public Map<String, Object> source(AgentCaller caller, Map<String, Object> session) {
        String sourceId = required(session, "sourceId");
        return endUser(caller) ? external.getObject().session(caller.who(), caller.endUserRef(), sourceId) : bank.session(caller.who(), sourceId);
    }

    @Override
    public void validateTurn(AgentCaller caller, Map<String, Object> session, Map<String, Object> inputs) {
        if (!inputs.isEmpty()) {
            throw ApiException.bad("银行事实与身份由服务器绑定，请在对话中补充本次需求");
        }
        if (!str(session, "version").equals(str(config(caller), "packageVersion"))) {
            throw ApiException.conflict("数字员工已升级，请保留本会话并开始新对话");
        }
    }

    @Override
    public String submit(AgentCaller caller, Map<String, Object> session, Map<String, Object> source, String clientTurnId,
                         long expectedRevision, String prompt, Map<String, Object> inputs, List<String> pendingPrompts) {
        String sourceId = required(session, "sourceId");
        if (endUser(caller)) {
            var body = new LinkedHashMap<String, Object>();
            body.put("userId", caller.endUserRef());
            body.put("clientRequestId", clientTurnId);
            body.put("expectedRevision", expectedRevision);
            body.put("message", prompt);
            body.put("intent", Map.of());
            body.put("executionMode", "model");
            return str(external.getObject().message(caller.who(), sourceId, body), "runId");
        }
        String forwarded = prompt;
        if (!Boolean.TRUE.equals(source.get("customerConfirmed")) && !pendingPrompts.isEmpty()) {
            // The customer id was asked for earlier; keep the business question that has not been executed yet.
            forwarded = "本会话此前待确认的需求（尚未取数）：\n" + String.join("\n", pendingPrompts) + "\n本轮补充：\n" + prompt;
            if (forwarded.length() > 16000) {
                throw new ApiException(422, "QUESTION_CONTEXT_TOO_LONG", "待确认问题过长，请在新问题中完整提供客户ID和本次需求");
            }
        }
        var body = Map.<String, Object>of("clientRequestId", clientTurnId, "expectedRevision", expectedRevision, "message", forwarded,
                "intent", Map.of(), "executionMode", "model");
        return str(bank.message(caller.who(), sourceId, body), "runId");
    }

    @Override
    public String resolveRun(AgentCaller caller, Map<String, Object> session, String clientTurnId) {
        Identity who = caller.who();
        String sourceId = required(session, "sourceId");
        String kind, requestId;
        if (endUser(caller)) {
            kind = "external-bank-request";
            requestId = "ebreq-" + json.hash(json.write(List.of(who.subject(), caller.endUserRef(), sourceId, clientTurnId))).substring(0, 36);
        } else {
            kind = "bank-request";
            requestId = "breq-" + json.hash(who.subject() + "\u0000" + sourceId + "\u0000" + clientTurnId).substring(0, 36);
        }
        var rows = p.jdbc().queryForList("SELECT payload FROM platform_assets WHERE tenant_id=? AND kind=? AND id=?", who.tenantId(), kind, requestId);
        return rows.isEmpty() ? "" : str(json.read(p.text(rows.getFirst(), "payload")), "runId");
    }

    @Override
    public boolean awaitingInput(ApiException error) {
        return "CUSTOMER_ID_REQUIRED".equals(error.code);
    }

    @Override
    public Map<String, Object> preflightMessage(String turnId, String status, String errorCode) {
        if (AgentInvocationService.AWAITING_INPUT.equals(status)) {
            return Map.of("id", turnId + ":identity", "role", "assistant",
                    "content", "请在问题中提供本次服务对象的客户身份ID。确认客户授权后，我会沿用你刚才的需求继续处理。",
                    "status", "NEED_INPUT", "preflightOnly", true, "modelUsed", false,
                    "decision", Map.of("state", "NEED_INPUT", "missingQuestions", List.of("本次服务对象的客户身份ID")));
        }
        return Map.of("id", turnId + ":error", "role", "assistant", "content", identityError(errorCode), "status", "FAILED",
                "errorCode", errorCode, "preflightOnly", true);
    }

    static String identityError(String code) {
        return switch (code) {
            case "BANK_CUSTOMER_DENIED" -> "问题中的客户不在当前调用方授权范围内，本轮未取数或执行推荐。";
            case "BANK_SOURCE_AUTHORIZATION_PENDING" -> "平台已允许查询该客户，银行数据服务的读取授权尚待同步。本轮未调用模型或执行推荐；同步后可在本会话重新提交。";
            case "CUSTOMER_ID_AMBIGUOUS" -> "问题中有多个客户编号，请明确本次服务对象；不同客户请分别新建对话。";
            case "CUSTOMER_CONTEXT_CHANGED" -> "当前会话客户与授权范围不一致，请保留原会话并新建对话。";
            default -> "请求未能提交，请核对权限和输入后重试。";
        };
    }

    @Override
    public void decorateSession(AgentCaller caller, Map<String, Object> source, Map<String, Object> out) {
        if (endUser(caller)) {
            // Bound by the channel's end-user grant; the customer id itself is not disclosed to the channel.
            out.put("customerContext", Map.of("confirmed", true, "customerId", "", "confirmationSource", "CHANNEL_END_USER_BINDING",
                    "authorizationBasis", "SERVER_SCOPE_RECHECKED"));
            return;
        }
        boolean confirmed = Boolean.TRUE.equals(source.get("customerConfirmed"));
        out.put("customerContext", Map.of("confirmed", confirmed, "customerId", confirmed ? str(source, "customerId") : "",
                "confirmationSource", confirmed ? "QUESTION_EXPLICIT_ID" : "REQUIRED_IN_QUESTION", "authorizationBasis", "SERVER_SCOPE_RECHECKED"));
    }

    static Map<String, Object> delivered(Map<String, Object> run) {
        return list(map(run.get("result")).get("facts")).stream().filter(f -> str(f, "id").equals("recommendation.deliver")).findFirst().orElse(Map.of());
    }

    @Override
    public Map<String, Object> decision(Map<String, Object> run) {
        var decision = map(delivered(run).get("values"));
        if (decision.isEmpty()) {
            return Map.of();
        }
        var out = new LinkedHashMap<String, Object>();
        for (String k : List.of("state", "candidateCount", "confirmedCount", "unknownCount", "candidateScopeComplete", "businessApproval", "missingQuestions", "product_indices")) {
            if (decision.containsKey(k)) {
                out.put(k, decision.get(k));
            }
        }
        var names = new HashMap<String, String>();
        for (var row : list(decision.get("evaluations"))) {
            names.put(str(row, "product_id"), str(row, "productName"));
        }
        out.put("recommendations", list(decision.get("product_indices")).stream().map(item -> {
            var card = new LinkedHashMap<>(item);
            card.put("name", names.getOrDefault(str(item, "product_id"), str(item, "product_id")));
            return card;
        }).toList());
        return out;
    }

    @Override
    public void decorateProcess(Map<String, Object> run, Map<String, Object> out) {
        var evaluation = list(map(delivered(run).get("values")).get("evaluations"));
        var ruleCounts = new LinkedHashMap<String, Object>();
        for (String id : List.of("A31", "D12", "D17", "D27")) {
            var counts = new LinkedHashMap<String, Integer>();
            for (var candidate : evaluation) {
                for (var fact : list(candidate.get(id.startsWith("A") ? "atoms" : "decisions"))) {
                    if (id.equals(fact.get("id"))) {
                        counts.merge(str(fact, "truth"), 1, Integer::sum);
                    }
                }
            }
            if (!counts.isEmpty()) {
                ruleCounts.put(id, counts);
            }
        }
        out.put("ruleCounts", ruleCounts);
    }
}
