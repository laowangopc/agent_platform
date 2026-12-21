package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;

import java.sql.DriverManager;
import org.flywaydb.core.Flyway;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;

/**
 * Production database check: the whole migration chain, including V28/V29, on a real empty PostgreSQL database, then
 * the V29 data copy with legacy rows. Runs only when UAP_TEST_POSTGRES_URL points at a disposable database, e.g.
 * {@code jdbc:postgresql://127.0.0.1:55432/uap_migration_check?user=uap}.
 */
@EnabledIfEnvironmentVariable(named = "UAP_TEST_POSTGRES_URL", matches = "jdbc:postgresql:.+")
class PostgresMigrationIT {

    @Test
    void migrationsAndWorkbenchCopyRunOnPostgres() throws Exception {
        String url = System.getenv("UAP_TEST_POSTGRES_URL");
        var flyway = Flyway.configure().dataSource(url, null, null).locations("classpath:db/migration").cleanDisabled(false).load();
        flyway.clean();
        var result = flyway.migrate();
        assertTrue(result.success);
        // V33 (hot query indexes) is the latest migration; this check only runs with UAP_TEST_POSTGRES_URL set.
        assertEquals("33", flyway.info().current().getVersion().getVersion());
        try (var c = DriverManager.getConnection(url)) {
            try (var s = c.createStatement(); var rows = s.executeQuery(
                    "SELECT character_maximum_length FROM information_schema.columns WHERE table_name='strategy_versions' AND column_name='signature'")) {
                assertTrue(rows.next());
                assertEquals(128, rows.getInt(1)); // a Base64 Ed25519 signature is 88 characters
            }
            try (var s = c.createStatement()) {
                s.executeUpdate("INSERT INTO platform_assets VALUES ('t','business-agent-session','chat-pg','{\"owner\":\"u\",\"environmentId\":\"e\","
                        + "\"agentKey\":\"app:x\",\"adapter\":\"harness\",\"packageId\":\"x\",\"version\":\"1.0.0\",\"agentId\":\"a\",\"sourceId\":\"h\","
                        + "\"name\":\"N\"}',1,'2026-11-13T00:00:00Z','2026-11-13T00:00:00Z')");
                s.executeUpdate("INSERT INTO platform_assets VALUES ('t','business-agent-turn','chat-pg:m1','{\"clientTurnId\":\"m1\",\"prompt\":\"p\","
                        + "\"digest\":\"d\",\"status\":\"SUBMITTED\",\"runId\":\"r1\"}',1,'2026-11-13T00:00:01Z','2026-11-13T00:00:01Z')");
            }
            db.migration.V29__copy_workbench_agent_chat.copy(c);
            try (var s = c.createStatement(); var rows = s.executeQuery(
                    "SELECT s.agent_key,t.run_id FROM agent_sessions s JOIN agent_turns t ON t.session_id=s.id WHERE s.id='chat-pg'")) {
                assertTrue(rows.next());
                assertEquals("app:x", rows.getString(1));
                assertEquals("r1", rows.getString(2));
            }
            try (var s = c.createStatement()) {
                s.executeUpdate("INSERT INTO agent_channels VALUES ('t','a','A','application','p','[\"*\"]','none','ACTIVE',1,'n','n')");
                assertThrows(java.sql.SQLException.class, () -> s.executeUpdate(
                        "INSERT INTO agent_channels VALUES ('t','b','B','application','p','[\"*\"]','none','ACTIVE',1,'n','n')"),
                        "one principal per channel is enforced by the database");
            }
            // V33: every hot lookup from the phase 3 audit is served by an index, not a scan of the whole table.
            try (var s = c.createStatement()) {
                s.execute("SET enable_seqscan = off");
                assertPlanUses(s, "SELECT id,subject_id FROM agent_runs WHERE tenant_id='t' AND subject_id='u' AND package_id<>'_platform' ORDER BY created_at DESC LIMIT 500", "idx_runs_subject");
                assertPlanUses(s, "SELECT id,subject_id FROM agent_runs WHERE tenant_id='t' AND status='WAITING_APPROVAL' AND package_id<>'_platform' ORDER BY created_at DESC LIMIT 500", "idx_runs_status");
                assertPlanUses(s, "SELECT r.* FROM agent_runs r LEFT JOIN execution_jobs j ON r.id=j.run_id WHERE r.status='CREATED' AND (j.run_id IS NULL OR j.state IN ('DONE','FAILED')) LIMIT 20", "idx_runs_status");
                assertPlanUses(s, "SELECT id FROM agent_runs WHERE tenant_id='t' AND snapshot_id='s' ORDER BY created_at DESC,id DESC LIMIT 100", "idx_runs_snapshot");
                assertPlanUses(s, "SELECT status,created_at,updated_at,result_payload FROM agent_runs WHERE tenant_id='t' ORDER BY updated_at DESC LIMIT 500", "idx_runs_updated");
                assertPlanUses(s, "SELECT payload FROM collaboration_events WHERE task_id='k' ORDER BY created_at,id", "idx_collaboration_events_task");
                assertPlanUses(s, "SELECT payload FROM collaboration_events WHERE task_id='k' AND run_id='r' ORDER BY created_at,id", "idx_collaboration_events_task");
                assertPlanUses(s, "SELECT name,content,digest,byte_count FROM collaboration_files WHERE task_id='k' AND run_id='r' ORDER BY created_at,id", "idx_collaboration_files_task");
            }
        }
    }

    private static void assertPlanUses(java.sql.Statement s, String sql, String index) throws Exception {
        var plan = new StringBuilder();
        try (var rows = s.executeQuery("EXPLAIN " + sql)) {
            while (rows.next()) {
                plan.append(rows.getString(1)).append('\n');
            }
        }
        assertTrue(plan.toString().contains(index), () -> index + " not used for " + sql + "\n" + plan);
    }
}
