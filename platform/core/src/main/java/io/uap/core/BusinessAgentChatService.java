package io.uap.core;

import java.util.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.stereotype.Service;

/**
 * Compatibility facade for {@code /api/business/agent-chat} (Studio's 智能助理). Every call is the channel-neutral
 * {@link AgentInvocationService} on the built-in workbench channel; request and response shapes are unchanged.
 * New clients use {@code /api/v1}.
 */
@Service
public class BusinessAgentChatService {

    final AgentInvocationService invocation;

    @Autowired
    public BusinessAgentChatService(AgentInvocationService invocation) {
        this.invocation = invocation;
    }

    /** Wiring without Spring (tests): the workbench adapters over the given engines. */
    public BusinessAgentChatService(PlatformService p, RunService runs, BusinessApplicationService business, HarnessService harness,
                                    BankingService bank, EnvironmentBindingService environment, Json json) {
        var bindings = new EndUserBindings(List.of());
        var adapters = List.<AgentAdapter>of(new HarnessAgentAdapter(p, business, harness),
                new BankingAgentAdapter(p, json, bank, environment, unavailable(), unavailable()));
        this.invocation = new AgentInvocationService(p, runs, environment, json, new AgentChannelService(p, json, bindings), bindings, adapters);
    }

    static <T> ObjectProvider<T> unavailable() {
        return new ObjectProvider<>() {
            @Override
            public T getObject() {
                throw new ApiException(503, "END_USER_CHANNEL_UNAVAILABLE", "工作台会话不经过终端用户渠道");
            }

            @Override
            public T getObject(Object... args) {
                return getObject();
            }

            @Override
            public T getIfAvailable() {
                return null;
            }

            @Override
            public T getIfUnique() {
                return null;
            }
        };
    }

    public Map<String, Object> agents(Identity who, String query, int offset) {
        return invocation.agents(invocation.workbench(who), query, offset);
    }

    public Map<String, Object> sessions(Identity who, String agentKey, int offset) {
        return invocation.sessions(invocation.workbench(who), agentKey, offset);
    }

    public Map<String, Object> create(Identity who, Map<String, Object> body) {
        return invocation.create(invocation.workbench(who), body);
    }

    public Map<String, Object> get(Identity who, String sid) {
        return invocation.get(invocation.workbench(who), sid);
    }

    public Map<String, Object> turn(Identity who, String sid, Map<String, Object> body) {
        return invocation.turn(invocation.workbench(who), sid, body);
    }

    public Map<String, Object> process(Identity who, String sid, String runId, long after) {
        return invocation.process(invocation.workbench(who), sid, runId, after);
    }

    static Map<String, Object> safeEvent(Map<String, Object> event) {
        return AgentInvocationService.safeEvent(event);
    }
}
