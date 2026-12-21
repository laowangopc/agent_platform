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
     * An agent run entered through the business workbench (业务用户's assistant turn): checked by business.submit, with the
     * server-set business entry marker, so a BUSINESS_USER account may run it without run.manage. Staff accounts that use
     * this entry are still checked for run.manage as well.
     */
    Map<String, Object> createBusinessEntry(Identity who, Map<String, Object> request);

    /**
     * A run executed for an end user of a registered channel binding. {@code endUserContext} (for example the
     * clarifying questions of the preceding run) is server-owned and reaches the Worker as {@code endUserContext}.
     */
    Map<String, Object> createForEndUser(Identity who, Map<String, Object> request, String bindingType, String endUserId,
                                         Map<String, Object> endUserContext);
}
