package io.uap.core;

import java.util.Map;

/**
 * Extension point (ADR 0004): how an application channel's end user is bound to a business subject.
 *
 * <p>The binding is always resolved on the server from the caller's identity and registered grants; a client
 * never supplies the business subject itself. A saved binding is re-validated before every execution step so a
 * revoked grant or a changed mapping stops the run instead of executing for a stale subject.
 */
public interface EndUserBinding {

    /** Binding type referenced by {@code agent_channels.end_user_binding}, e.g. {@code bank-customer}. */
    String type();

    /** Value of {@code protocolVersion} inside bindings this implementation produces. */
    String protocol();

    /** Resolve the end user supplied by the channel (for example a mobile-bank user id) for this caller. */
    Map<String, Object> resolve(Identity caller, Object endUserId);

    /** Re-check a previously saved binding against current grants; throws 403 when it no longer holds. */
    Map<String, Object> revalidate(Identity caller, Map<String, Object> saved);

    /** Reject run requests this binding may not execute (for example a package outside the grant). */
    void authorizeRun(Identity caller, Map<String, Object> request);
}
