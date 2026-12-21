package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;

import com.zaxxer.hikari.HikariDataSource;
import java.util.HashSet;
import java.util.Set;
import javax.sql.DataSource;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;

/**
 * Phase 3 performance audit: the Core connection pool is explicit and tunable from the deployment environment, and the
 * hot-query indexes of V33 exist on the embedded database too (PostgresMigrationIT checks the planner uses them).
 */
@SpringBootTest(properties = {"spring.datasource.url=jdbc:h2:mem:db-performance;DB_CLOSE_DELAY=-1",
        "uap.dev-token=db-performance-local-test-token", "uap.service-token=db-performance-service-test-token",
        "uap.outbox-enabled=false", "UAP_DATABASE_POOL_SIZE=7", "UAP_DATABASE_CONNECTION_TIMEOUT_MS=4000"})
class DatabasePerformanceConfigTest {
    @Autowired DataSource dataSource;
    @Autowired Flyway flyway;

    @Test
    void poolIsNamedAndSizedFromTheEnvironment() {
        var pool = assertInstanceOf(HikariDataSource.class, dataSource);
        assertEquals("uap-core", pool.getPoolName());
        assertEquals(7, pool.getMaximumPoolSize());
        assertEquals(2, pool.getMinimumIdle());
        assertEquals(4000, pool.getConnectionTimeout());
    }

    @Test
    void hotQueryIndexesExist() throws Exception {
        assertEquals("33", flyway.info().current().getVersion().getVersion());
        var found = new HashSet<String>();
        try (var c = dataSource.getConnection(); var s = c.createStatement(); var rows = s.executeQuery(
                "SELECT LOWER(INDEX_NAME) FROM INFORMATION_SCHEMA.INDEXES WHERE LOWER(TABLE_NAME) IN ('agent_runs','collaboration_events','collaboration_files')")) {
            while (rows.next()) {
                found.add(rows.getString(1));
            }
        }
        assertTrue(found.containsAll(Set.of("idx_runs_subject", "idx_runs_status", "idx_runs_snapshot", "idx_runs_updated",
                "idx_collaboration_events_task", "idx_collaboration_files_task")), found::toString);
    }
}
