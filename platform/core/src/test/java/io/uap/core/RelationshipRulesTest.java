package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Phase 4 slice 4 item 1: first-class relationships are checked by Core before any engine call. */
@SpringBootTest(properties = {
    "spring.datasource.url=jdbc:h2:mem:relationship-rules-tests;DB_CLOSE_DELAY=-1",
    "uap.dev-token=relationship-fixture-token-not-production",
    "uap.service-token=relationship-fixture-service-not-production",
    "uap.outbox-enabled=false"
})
class RelationshipRulesTest {
    @Autowired PlatformService p;
    @Autowired ModelGenerationController generation;
    @MockitoBean RemoteServices remote;
    final Identity builder = new Identity("relationship-tenant", "author", Set.of("BUILDER"));
    final Identity operator = new Identity("relationship-tenant", "user", Set.of("OPERATOR"));

    static Map<String,Object> field(String name, String refType) {
        var f = new LinkedHashMap<String,Object>(Map.of("name", name, "type", "string", "required", false));
        if (refType != null) f.put("refType", refType);
        return f;
    }

    static List<Map<String,Object>> types() {
        return List.of(Map.of("id", "Customer", "fields", List.of(field("name", null))),
            Map.of("id", "Account", "fields", List.of(field("holder", "Customer"))),
            Map.of("id", "Org", "fields", List.of(field("parent", "Org"))),
            Map.of("id", "Guarantee", "fields", List.of(field("guarantor", "Customer"), field("account", "Account"))));
    }

    static Map<String,Object> rel(Object... kv) {
        var r = new LinkedHashMap<String,Object>(Map.of("id", "heldBy", "source", "Account", "target", "Customer", "sourceField", "holder"));
        for (int i = 0; i < kv.length; i += 2) r.put(kv[i].toString(), kv[i + 1]);
        return r;
    }

    static void check(Map<String,Object>... relationships) { RelationshipRules.validate(Map.of("objectTypes", types(), "relationships", List.of(relationships))); }

    @Test void validRelationshipsPass() {
        assertDoesNotThrow(() -> check(rel("cardinality", "one", "inverse", Map.of("id", "holds", "label", "持有", "required", true), "characteristics", List.of("functional"), "linkObjectType", "Guarantee")));
        assertDoesNotThrow(() -> check(Map.of("id", "partOf", "source", "Org", "target", "Org", "sourceField", "parent", "characteristics", List.of("transitive"))));
        assertDoesNotThrow(() -> RelationshipRules.validate(Map.of("objectTypes", types())));
    }

    @Test void invalidRelationshipsAreRejected() {
        List<Map<String,Object>> bad = List.of(
            rel("sourceField", "name"), rel("target", "Org"), rel("source", "Branch"), rel("cardinality", "several"),
            rel("characteristics", List.of("reflexive")), rel("characteristics", List.of("symmetric", "asymmetric")), rel("characteristics", List.of("symmetric")),
            rel("inverse", Map.of("id", "holder")), rel("inverse", Map.of("id", "holds", "min", 1)), rel("linkObjectType", "Account"), rel("extra", true),
            Map.of("id", "partOf", "source", "Org", "target", "Org", "sourceField", "parent", "characteristics", List.of("transitive", "functional")));
        for (var r : bad) assertThrows(ApiException.class, () -> check(r), r.toString());
        assertThrows(ApiException.class, () -> check(rel(), rel()));
        assertThrows(ApiException.class, () -> check(rel(), rel("id", "other")));
    }

    Map<String,Object> pkg(List<Map<String,Object>> relationships) {
        var pkg = new LinkedHashMap<String,Object>();
        pkg.put("id", "relationship-sample"); pkg.put("version", "1.0.0"); pkg.put("name", "Synthetic relationship package");
        pkg.put("ontology", Map.of("turtle", "", "shapes", "")); pkg.put("objectTypes", types()); pkg.put("relationships", relationships);
        pkg.put("rules", List.of()); pkg.put("tests", List.of());
        return pkg;
    }

    @Test void packageImportEnforcesTheRules() {
        p.db.update("DELETE FROM domain_packages");
        assertThrows(ApiException.class, () -> p.importPackage(builder, pkg(List.of(rel("sourceField", "name")))));
        assertDoesNotThrow(() -> p.importPackage(builder, pkg(List.of(rel("inverse", Map.of("id", "holds"))))));
    }

    @Test void theEndpointChecksThenForwardsToTheEngine() {
        reset(remote);
        when(remote.semantic(eq("/model/generate"), anyMap())).thenReturn(Map.of("valid", true, "turtle", "t", "shapes", "s"));
        var body = Map.<String,Object>of("packageId", "relationship-sample", "objectTypes", types(), "relationships", List.of(rel()), "turtle", "");
        assertEquals(true, ((Map<?,?>) generation.generate(builder, body)).get("valid"));
        verify(remote).semantic(eq("/model/generate"), argThat(m -> "relationship-sample".equals(m.get("packageId")) && m.containsKey("relationships")));
        assertThrows(ApiException.class, () -> generation.generate(builder, Map.of("packageId", "relationship-sample", "objectTypes", types(), "relationships", List.of(rel("target", "Org")))));
        assertThrows(ApiException.class, () -> generation.generate(builder, Map.of("packageId", "relationship-sample", "objectTypes", types(), "status", "PUBLISHED")));
        assertThrows(ApiException.class, () -> generation.generate(operator, body));
        verifyNoMoreInteractions(remote);
    }
}
