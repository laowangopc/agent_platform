package io.uap.core.spi;

import io.uap.core.Identity;
import io.uap.core.PlatformAccess;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;
import org.springframework.jdbc.core.JdbcTemplate;

/**
 * Platform data access for extensions (ADR 0004). Extensions are separate modules (for example core-banking) in their
 * own packages; they reach platform storage, governance and audit only through this interface, never through kernel
 * internals. The kernel provides the single implementation as a Spring bean.
 */
public interface ExtensionStore {

    /** Shared JDBC access to the platform database. Every statement must filter by tenant. */
    JdbcTemplate jdbc();

    /** Run {@code work} in one platform transaction. */
    <T> T inTransaction(Supplier<T> work);

    /** Exactly one row, or 404. */
    Map<String, Object> one(String sql, Object... args);

    /** A column as text ("" when null), independent of the database's column-name case. */
    String text(Map<String, Object> row, String column);

    /** A column value, independent of the database's column-name case. */
    Object column(Map<String, Object> row, String column);

    void audit(Identity who, String action, String resource, Map<String, Object> details);

    /** Governance decision for an action on a package; throws 403 when denied. */
    Map<String, Object> check(Identity who, String action, String packageId, String type);

    /** The stored (validated) domain package definition. */
    Map<String, Object> packageDefinition(Identity who, String packageId, String version);

    /** A new READY snapshot of the package's objects. */
    Map<String, Object> createSnapshot(Identity who, String packageId, String version);

    /**
     * Whether the account's effective roles are only BUSINESS_USER (业务用户). Such an account reaches an extension only
     * through the business workbench, where it acts by business.submit instead of run.manage.
     */
    boolean businessOnly(Identity who);

    /** A snapshot for a business-workbench entry ({@link #businessOnly}): the same capture, admitted for BUSINESS_USER. */
    Map<String, Object> createBusinessSnapshot(Identity who, String packageId, String version);

    /** The original request stored with a run row. */
    Map<String, Object> runRequest(Map<String, Object> runRow);

    /** Current time in the platform's ISO-8601 form. */
    static String now() {
        return PlatformAccess.now();
    }

    /** A new random identifier. */
    static String uuid() {
        return PlatformAccess.uuid();
    }

    /** A revision number from a request value, or 400. */
    static long revision(Object value) {
        return PlatformAccess.revision(value);
    }

    /** A JSON array value as a list ([] when absent). */
    static List<?> array(Object value) {
        return PlatformAccess.array(value);
    }
}
