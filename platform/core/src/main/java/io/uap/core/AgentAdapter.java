package io.uap.core;

import java.util.List;
import java.util.Map;
import org.springframework.http.ResponseEntity;
import org.springframework.web.servlet.mvc.method.annotation.StreamingResponseBody;

/**
 * Extension point (ADR 0004): how one kind of agent is listed, opened and executed.
 *
 * <p>{@link AgentInvocationService} owns everything that is the same for every agent and channel: sessions, turn
 * idempotency, revision checks, unknown-submission handling, process projection. An adapter only maps those onto its
 * own execution engine (the Harness session protocol, the banking recommendation flow, ...). Adapters never receive
 * provider credentials and never accept a business subject from the client.
 */
public interface AgentAdapter {

    /** Adapter id stored with each session, e.g. {@code harness}. */
    String id();

    /** Catalog entries offered to this caller. Each entry carries at least key, adapter, name, packageId, version, agentId, ready. */
    List<Map<String, Object>> catalog(AgentCaller caller);

    /** Re-check that the caller may still use an existing session; throws 403/404 when not. */
    void checkAccess(AgentCaller caller, Map<String, Object> session);

    /** Open the engine-side session for a new conversation and return its id. */
    String open(AgentCaller caller, Map<String, Object> agent, String sessionId);

    /** Engine-side session state. Must contain a numeric {@code revision}. */
    Map<String, Object> source(AgentCaller caller, Map<String, Object> session);

    /** Reject turn inputs or stale sessions before anything is submitted. */
    void validateTurn(AgentCaller caller, Map<String, Object> session, Map<String, Object> inputs);

    /**
     * Submit one turn and return the run id it created.
     *
     * @param pendingPrompts prompts of earlier turns that are still waiting for input, oldest first
     */
    String submit(AgentCaller caller, Map<String, Object> session, Map<String, Object> source, String clientTurnId,
                  long expectedRevision, String prompt, Map<String, Object> inputs, List<String> pendingPrompts);

    /** Run created for a turn whose submission outcome was not recorded, or "" when there is none. */
    String resolveRun(AgentCaller caller, Map<String, Object> session, String clientTurnId);

    /** True when the error means "the agent needs more input from the user" rather than a failure. */
    default boolean awaitingInput(ApiException error) {
        return false;
    }

    /** Assistant message shown for a turn that produced no run (waiting for input or rejected before execution). */
    Map<String, Object> preflightMessage(String turnId, String status, String errorCode);

    /** Adapter-specific session fields (for example the confirmed customer context). */
    default void decorateSession(AgentCaller caller, Map<String, Object> source, Map<String, Object> out) {
    }

    /** Safe, client-visible decision projection of a run result, or an empty map. */
    default Map<String, Object> decision(Map<String, Object> run) {
        return Map.of();
    }

    /** Adapter-specific additions to the process view (for example rule outcome counts). */
    default void decorateProcess(Map<String, Object> run, Map<String, Object> out) {
    }

    /** Longest accepted prompt, in characters. */
    default int maxPrompt() {
        return AgentInvocationService.MAX_PROMPT;
    }

    /**
     * True when the runs of this adapter live in its own engine instead of Core's run table. Such an adapter answers
     * {@link #runSummary}, {@link #process} and {@link #download} itself; the session/turn protocol is unchanged.
     */
    default boolean ownsRuns() {
        return false;
    }

    /** Client-visible summary of a run this adapter owns (id, status, summary, modelUsed, errorCode, decision). */
    default Map<String, Object> runSummary(AgentCaller caller, Map<String, Object> session, String runId) {
        throw ApiException.missing();
    }

    /** Process view of a run this adapter owns. */
    default Map<String, Object> process(AgentCaller caller, Map<String, Object> session, String runId, long after) {
        throw ApiException.missing();
    }

    /** One file of a run this adapter owns; other adapters have no run files on this API. */
    default ResponseEntity<StreamingResponseBody> download(AgentCaller caller, Map<String, Object> session, String runId, String file) {
        throw ApiException.missing();
    }
}
