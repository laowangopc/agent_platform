package io.uap.core.spi;

import io.uap.core.Identity;
import java.util.Map;

/** Platform runs for extensions (ADR 0004): create, read and resolve runs without kernel internals. */
public interface ExtensionRuns {

    Map<String, Object> get(Identity who, String runId);

    /** The stored run row, after the same ownership and governance checks as {@link #get}. */
    Map<String, Object> row(Identity who, String runId);

    Map<String, Object> create(Identity who, Map<String, Object> request);

    /**
     * A run executed for an end user of a registered channel binding. {@code endUserContext} (for example the
     * clarifying questions of the preceding run) is server-owned and reaches the Worker as {@code endUserContext}.
     */
    Map<String, Object> createForEndUser(Identity who, Map<String, Object> request, String bindingType, String endUserId,
                                         Map<String, Object> endUserContext);
}
