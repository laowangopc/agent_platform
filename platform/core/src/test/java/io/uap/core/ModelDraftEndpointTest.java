package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import java.util.*;
import org.junit.jupiter.api.*;
import org.mockito.ArgumentCaptor;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Phase 4 slice 4 item 4: drafting an object model from a connection is BUILDER-only, stores nothing and audits a digest only. */
@SpringBootTest(properties = {
    "spring.datasource.url=jdbc:h2:mem:model-draft-tests;DB_CLOSE_DELAY=-1",
    "uap.dev-token=model-draft-fixture-token-not-production",
    "uap.service-token=model-draft-fixture-service-not-production",
    "uap.outbox-enabled=false"
})
class ModelDraftEndpointTest {
    @Autowired PlatformService p;
    @Autowired AssetService assets;
    @MockitoBean RemoteServices remote;
    final Identity admin = new Identity("draft-tenant", "admin", Set.of("ADMIN", "BUILDER"));
    final Identity operator = new Identity("draft-tenant", "operator", Set.of("OPERATOR"));

    @BeforeEach void connection() {
        p.db.update("DELETE FROM audit_events");
        p.db.update("DELETE FROM connection_revisions");
        p.db.update("DELETE FROM data_connections");
        reset(remote);
        assets.saveConnection(admin, null, Map.of("id", "shop-db", "name", "Shop database", "adapter", "postgresql", "scope", "shared",
            "config", Map.of("effect", "read", "allowedHosts", List.of("db.example.test"), "dsnEnv", "SHOP_DSN")), true);
    }

    @Test @SuppressWarnings("unchecked") void draftIsForwardedAndOnlyADigestIsAudited() {
        var draft = Map.<String,Object>of("objectTypes", List.of(Map.of("id", "Customers", "name", "客户", "fields", List.of())),
            "relationships", List.of(), "findings", List.of(Map.of("code", "NO_PRIMARY_KEY")), "sourceDigest", "sha256:abc", "profile", Map.of("customers", Map.of("rowCount", 3)));
        when(remote.worker(eq("/connections/draft-model"), anyMap())).thenReturn(draft);
        var result = assets.draftModel(admin, "shop-db", Map.of("schema", "sales", "tables", List.of("customers")));
        assertEquals(draft, result);
        var captor = ArgumentCaptor.forClass(Map.class);
        verify(remote).worker(eq("/connections/draft-model"), captor.capture());
        Map<String,Object> body = captor.getValue();
        assertEquals(Map.of("schema", "sales", "tables", List.of("customers")), body.get("request"));
        assertEquals("shop-db", str(map(body.get("connection")), "id"));
        assertEquals("draft-tenant", str(map(body.get("context")), "tenantId"));
        var audit = p.db.queryForList("SELECT action_name, resource_id, details FROM audit_events WHERE action_name='OBJECT_MODEL_DRAFTED'");
        assertEquals(1, audit.size());
        String details = String.valueOf(audit.getFirst().get("details"));
        assertTrue(details.contains("sha256:abc") && details.contains("\"objectTypes\":1"), details);
        assertFalse(details.contains("客户") || details.contains("Customers") || details.contains("rowCount"), details);
    }

    @Test void onlyBuildersMayDraftAndTheRequestIsChecked() {
        assertThrows(ApiException.class, () -> assets.draftModel(operator, "shop-db", Map.of()));
        assertThrows(ApiException.class, () -> assets.draftModel(admin, "shop-db", Map.of("sql", "SELECT 1")));
        assertThrows(ApiException.class, () -> assets.draftModel(admin, "shop-db", Map.of("tables", List.of())));
        var tooMany = new ArrayList<String>();
        for (int i = 0; i < 51; i++) tooMany.add("t" + i);
        assertThrows(ApiException.class, () -> assets.draftModel(admin, "shop-db", Map.of("tables", tooMany)));
        verify(remote, never()).worker(eq("/connections/draft-model"), anyMap());
    }
}
