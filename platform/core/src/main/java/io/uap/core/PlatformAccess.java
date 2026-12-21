package io.uap.core;

import io.uap.core.spi.ExtensionRuns;
import io.uap.core.spi.ExtensionStore;
import java.util.List;
import java.util.Map;
import java.util.function.Supplier;
import org.springframework.jdbc.core.JdbcTemplate;
import org.springframework.stereotype.Component;

/** The kernel's implementation of the extension SPI ({@link ExtensionStore}, {@link ExtensionRuns}). */
@Component
public class PlatformAccess implements ExtensionStore, ExtensionRuns {

    final PlatformService p;
    final RunService runs;

    public PlatformAccess(PlatformService p, RunService runs) {
        this.p = p;
        this.runs = runs;
    }

    public static String now() {
        return PlatformService.now();
    }

    public static String uuid() {
        return PlatformService.uuid();
    }

    public static long revision(Object value) {
        return PlatformService.revision(value);
    }

    public static List<?> array(Object value) {
        return PlatformService.array(value);
    }

    @Override public JdbcTemplate jdbc() { return p.db; }
    @Override public <T> T inTransaction(Supplier<T> work) { return p.tx.execute(status -> work.get()); }
    @Override public Map<String, Object> one(String sql, Object... args) { return p.one(sql, args); }
    @Override public String text(Map<String, Object> row, String column) { return p.text(row, column); }
    @Override public Object column(Map<String, Object> row, String column) { return PlatformService.col(row, column); }
    @Override public void audit(Identity who, String action, String resource, Map<String, Object> details) { p.audit(who, action, resource, details); }
    @Override public Map<String, Object> check(Identity who, String action, String packageId, String type) { return p.governance.check(who, action, packageId, type); }
    @Override public Map<String, Object> packageDefinition(Identity who, String packageId, String version) { return p.rawPackage(who, packageId, version); }
    @Override public Map<String, Object> createSnapshot(Identity who, String packageId, String version) { return p.createSnapshot(who, packageId, version); }
    @Override public boolean businessOnly(Identity who) { return BusinessUserSurface.businessOnly(p.governance.effective(who).roles()); }
    @Override public Map<String, Object> createBusinessSnapshot(Identity who, String packageId, String version) { return p.createSnapshot(who, packageId, version, true); }
    @Override public Map<String, Object> runRequest(Map<String, Object> runRow) { return p.runRequest(runRow); }

    @Override public Map<String, Object> get(Identity who, String runId) { return runs.get(who, runId); }
    @Override public Map<String, Object> row(Identity who, String runId) { return runs.row(who, runId); }
    @Override public Map<String, Object> create(Identity who, Map<String, Object> request) { return runs.create(who, request); }
    @Override public Map<String, Object> createBusinessEntry(Identity who, Map<String, Object> request) { return runs.createBusinessTask(who, request); }
    @Override public Map<String, Object> createForEndUser(Identity who, Map<String, Object> request, String bindingType, String endUserId,
                                                          Map<String, Object> endUserContext) {
        return runs.createForEndUser(who, request, bindingType, endUserId, endUserContext);
    }
}
