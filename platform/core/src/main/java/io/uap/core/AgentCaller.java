package io.uap.core;

import java.util.Map;

/**
 * Who is invoking an agent, through which channel, and for which end user.
 *
 * @param who          authenticated caller (a workbench user or an application principal)
 * @param channel      resolved channel row: id, type, endUserBinding, allowedAgents
 * @param endUserRef   end-user id supplied by the channel, or "" when the channel binds no end user
 * @param endUser      server-resolved end-user binding, or an empty map
 * @param environmentId deployment environment the session belongs to
 */
public record AgentCaller(Identity who, Map<String, Object> channel, String endUserRef, Map<String, Object> endUser,
                          String environmentId) {

    public String channelId() {
        return Json.str(channel, "id");
    }

    public boolean workbench() {
        return AgentChannelService.WORKBENCH.equals(channelId());
    }

    /** End-user binding type of the channel ({@code none} when there is no end user). */
    public String binding() {
        return Json.str(channel, "endUserBinding");
    }

    public boolean hasEndUser() {
        return !endUserRef.isEmpty();
    }
}
