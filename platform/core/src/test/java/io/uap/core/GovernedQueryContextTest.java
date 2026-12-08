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

/** Phase 4 slice 4 item 5: a package that declares metadata.governedQuery gives its runs the object model (meaning only). */
@SpringBootTest(properties = {
    "spring.datasource.url=jdbc:h2:mem:governed-query-context-tests;DB_CLOSE_DELAY=-1",
    "uap.dev-token=governed-fixture-token-not-production",
    "uap.service-token=governed-fixture-service-not-production",
    "uap.outbox-enabled=false"
})
class GovernedQueryContextTest {
    @Autowired PlatformService p;
    @Autowired RunService runs;
    @MockitoBean RemoteServices remote;
    final Identity builder = new Identity("governed-tenant", "author", Set.of("ADMIN", "BUILDER"));

    Map<String,Object> pkg(String id, boolean governed) {
        var pkg = new LinkedHashMap<String,Object>();
        pkg.put("id", id); pkg.put("version", "1.0.0"); pkg.put("name", "Synthetic governed-query package");
        pkg.put("ontology", Map.of("turtle", "", "shapes", "")); pkg.put("rules", List.of()); pkg.put("tests", List.of());
        pkg.put("objectTypes", List.of(Map.of("id", "Branch", "name", "支行", "fields", List.of(Map.of("name", "region", "type", "string", "required", false, "label", "区域"))),
            Map.of("id", "Loan", "fields", List.of(Map.of("name", "branch_id", "type", "string", "required", true, "refType", "Branch")))));
        pkg.put("relationships", List.of(Map.of("id", "atBranch", "source", "Loan", "target", "Branch", "sourceField", "branch_id")));
        pkg.put("skills", List.of(Map.of("id", "probe", "name", "Probe", "toolIds", List.of(), "inputSchema", Map.of("type", "object"), "outputSchema", Map.of("type", "object"))));
        pkg.put("agents", List.of(Map.of("id", "analyst", "name", "Analysis", "instructions", "Use the authorized snapshot", "skillIds", List.of("probe"))));
        if (governed) pkg.put("metadata", Map.of("governedQuery", Map.of("description", "TEST_ONLY")));
        return pkg;
    }

    @SuppressWarnings("unchecked")
    Map<String,Object> contextOf(String id, boolean governed) {
        for (String table : List.of("agent_runs", "data_snapshots", "deployment_history", "package_deployments", "domain_packages")) p.db.update("DELETE FROM " + table);
        reset(remote);
        when(remote.semantic(eq("/validate"), anyMap())).thenReturn(Map.of("valid", true, "consistent", true, "engine", "MOCK"));
        when(remote.semantic(eq("/decide"), anyMap())).thenReturn(Map.of("decisions", List.of(), "engine", Map.of("name", "MOCK")));
        when(remote.semantic(eq("/snapshot"), anyMap())).thenAnswer(inv -> { Map<String,Object> body = inv.getArgument(1); return Map.of("id", body.get("id"), "status", "READY", "consistent", true, "validation", Map.of("valid", true)); });
        when(remote.worker(eq("/packages/validate-definitions"), anyMap())).thenReturn(Map.of("valid", true, "capabilities", List.of()));
        when(remote.worker(eq("/execute"), anyMap())).thenReturn(Map.of("status", "COMPLETED", "result", Map.of("summary", "fixture", "modelUsed", false, "skills", List.of())));
        p.importPackage(builder, pkg(id, governed));
        p.publish(builder, id, "1.0.0");
        p.createSnapshot(builder, id, "1.0.0");
        String snapshot = str(p.snapshots(builder, id).getFirst(), "id");
        runs.create(builder, Map.of("packageId", id, "version", "1.0.0", "snapshotId", snapshot, "agentId", "analyst", "mode", "deterministic", "inputs", Map.of()));
        var captor = ArgumentCaptor.forClass(Map.class);
        verify(remote, atLeastOnce()).worker(eq("/execute"), captor.capture());
        return map(captor.getValue().get("context"));
    }

    @Test void onlyAGovernedPackageGivesItsRunsTheObjectModel() {
        assertFalse(contextOf("plain-sample", false).containsKey("objectModel"));
        var model = map(contextOf("governed-sample", true).get("objectModel"));
        var types = Json.list(model.get("objectTypes"));
        assertEquals(List.of("Branch", "Loan"), types.stream().map(t -> t.get("id")).toList());
        assertEquals(Map.of("name", "region", "type", "string", "label", "区域"), Json.list(types.getFirst().get("fields")).getFirst());
        assertEquals("atBranch", Json.list(model.get("relationships")).getFirst().get("id"));
    }
}
