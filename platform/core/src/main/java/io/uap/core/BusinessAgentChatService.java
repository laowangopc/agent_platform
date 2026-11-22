package io.uap.core;

import java.util.*;
import org.springframework.beans.factory.annotation.Autowired;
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

    public static Map<String, Object> safeEvent(Map<String, Object> event) {
        return AgentInvocationService.safeEvent(event);
    }
}
