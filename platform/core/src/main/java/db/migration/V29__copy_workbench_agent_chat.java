package db.migration;

import com.fasterxml.jackson.core.type.TypeReference;
import com.fasterxml.jackson.databind.ObjectMapper;
import java.sql.Connection;
import java.sql.PreparedStatement;
import java.sql.ResultSet;
import java.util.*;
import org.flywaydb.core.api.migration.BaseJavaMigration;
import org.flywaydb.core.api.migration.Context;

/**
 * Copy workbench conversations stored as JSON rows in platform_assets (kinds business-agent-session / business-agent-turn)
 * into the typed agent_sessions / agent_turns tables of V28. Ids are kept, so Studio links and turn idempotency survive.
 * The original rows are left in place; nothing is deleted.
 */
public class V29__copy_workbench_agent_chat extends BaseJavaMigration {

    static final ObjectMapper MAPPER = new ObjectMapper();
    static final Set<String> DESCRIPTOR = Set.of("name", "description", "category", "skills", "inputSchema");

    @Override
    public void migrate(Context context) throws Exception {
        copy(context.getConnection());
    }

    static Map<String, Object> read(String json) throws Exception {
        return json == null || json.isBlank() ? new LinkedHashMap<>() : MAPPER.readValue(json, new TypeReference<LinkedHashMap<String, Object>>() {});
    }

    static String text(Map<String, Object> m, String k) {
        return Objects.toString(m.get(k), "");
    }

    public static void copy(Connection connection) throws Exception {
        var sessions = new LinkedHashMap<String, String>(); // session id -> tenant
        try (PreparedStatement select = connection.prepareStatement(
                "SELECT tenant_id,id,payload,created_at,updated_at FROM platform_assets WHERE kind='business-agent-session'");
             ResultSet rows = select.executeQuery();
             PreparedStatement insert = connection.prepareStatement(
                     "INSERT INTO agent_sessions VALUES (?,?,'workbench',?,'','{}',?,?,?,?,?,?,?,?,?,?,1,?,?)")) {
            while (rows.next()) {
                String tenant = rows.getString(1), id = rows.getString(2);
                var value = read(rows.getString(3));
                var descriptor = new LinkedHashMap<String, Object>();
                for (String k : DESCRIPTOR) {
                    if (value.containsKey(k)) {
                        descriptor.put(k, value.get(k));
                    }
                }
                insert.setString(1, id);
                insert.setString(2, tenant);
                insert.setString(3, text(value, "owner"));
                insert.setString(4, text(value, "environmentId"));
                insert.setString(5, id); // the original client session id was not stored; the derived id is unique
                insert.setString(6, text(value, "agentKey"));
                insert.setString(7, text(value, "adapter"));
                insert.setString(8, text(value, "packageId"));
                insert.setString(9, text(value, "version"));
                insert.setString(10, text(value, "agentId"));
                insert.setString(11, text(value, "sourceId"));
                insert.setString(12, text(value, "title"));
                insert.setString(13, MAPPER.writeValueAsString(descriptor));
                insert.setString(14, rows.getString(4));
                insert.setString(15, rows.getString(5));
                insert.addBatch();
                sessions.put(id, tenant);
            }
            insert.executeBatch();
        }
        try (PreparedStatement select = connection.prepareStatement(
                "SELECT tenant_id,id,payload,created_at,updated_at FROM platform_assets WHERE kind='business-agent-turn'");
             ResultSet rows = select.executeQuery();
             PreparedStatement insert = connection.prepareStatement("INSERT INTO agent_turns VALUES (?,?,?,?,?,?,?,?,?,?)")) {
            while (rows.next()) {
                String id = rows.getString(2);
                int split = id.indexOf(':');
                if (split < 0 || !sessions.containsKey(id.substring(0, split))) {
                    continue; // orphan turn without a copied session
                }
                var value = read(rows.getString(3));
                String status = text(value, "status");
                insert.setString(1, id.substring(0, split));
                insert.setString(2, id.substring(split + 1));
                insert.setString(3, rows.getString(1));
                insert.setString(4, text(value, "prompt"));
                insert.setString(5, text(value, "digest"));
                insert.setString(6, "AWAITING_CUSTOMER".equals(status) ? "AWAITING_INPUT" : status.isBlank() ? "SUBMISSION_UNKNOWN" : status);
                insert.setString(7, text(value, "runId"));
                insert.setString(8, text(value, "errorCode"));
                insert.setString(9, rows.getString(4));
                insert.setString(10, rows.getString(5));
                insert.addBatch();
            }
            insert.executeBatch();
        }
    }
}
