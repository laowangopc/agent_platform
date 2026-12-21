package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import java.nio.charset.StandardCharsets;
import java.time.Instant;
import java.time.temporal.ChronoUnit;
import java.util.*;
import java.security.KeyFactory;
import java.security.Signature;
import java.security.spec.PKCS8EncodedKeySpec;
import java.security.spec.X509EncodedKeySpec;
import org.junit.jupiter.api.*;
import org.mockito.ArgumentCaptor;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Phase 4 slice 3: the ranking strategy registry. Worker validation and execution are mocked; the signature is checked here independently. */
@SpringBootTest(properties = {
    "spring.datasource.url=jdbc:h2:mem:strategy-registry-tests;DB_CLOSE_DELAY=-1",
    "uap.dev-token=strategy-fixture-token-not-production",
    "uap.service-token=strategy-fixture-service-not-production",
    "uap.outbox-enabled=false"
})
class StrategyRegistryTest {
    // TEST_ONLY Ed25519 seed, derived at run time so no key literal is stored in the repository.
    static final String KEY = Base64.getEncoder().encodeToString("TEST_ONLY-strategy-signing-key-0".getBytes(StandardCharsets.US_ASCII));
    @DynamicPropertySource static void signingKey(DynamicPropertyRegistry registry) { registry.add("uap.strategy-signing-key", () -> KEY); }
    static final String TENANT = "strategy-tenant", STRATEGY = "wealth-loan-ranking", PACKAGE = "strategy-sample";
    @Autowired PlatformService p;
    @Autowired StrategyRegistryService strategies;
    @Autowired GovernanceService governance;
    @Autowired RunService runs;
    @Autowired Json json;
    @MockitoBean RemoteServices remote;
    final Identity builder = new Identity(TENANT, "strategy-author", Set.of("ADMIN", "BUILDER", "REVIEWER"));
    final Identity reviewer = new Identity(TENANT, "risk-reviewer", Set.of("REVIEWER"));
    final Identity operator = new Identity(TENANT, "operations", Set.of("OPERATOR"));

    @BeforeEach void fixtures() {
        for (String table : List.of("strategy_activations", "strategy_versions", "agent_runs", "data_snapshots", "deployment_history", "package_deployments", "domain_packages", "access_policies", "audit_events"))
            p.db.update("DELETE FROM " + table);
        p.db.update("DELETE FROM platform_users WHERE tenant_id IN (?,?)", TENANT, "other-tenant");
        reset(remote);
        when(remote.worker(eq("/strategies/validate"), anyMap())).thenAnswer(inv -> {
            Map<String,Object> body = inv.getArgument(1);
            return Map.of("valid", true, "configDigest", json.hash(json.write(body.get("config"))));
        });
    }

    Map<String,Object> config(String version) {
        return Map.of("id", STRATEGY, "version", version, "profiles", Map.of("wealth", Map.of("id", "wealth-source-ranking", "version", "1.0.0")), "rollout", Map.of("percent", 0));
    }

    Map<String,Object> register(String version, Map<String,Object> extra) {
        var body = new LinkedHashMap<String,Object>(Map.of("config", config(version), "effectiveFrom", Instant.now().minus(1, ChronoUnit.DAYS).toString()));
        body.putAll(extra);
        return strategies.register(builder, body);
    }

    long rev(Map<String,Object> view) { return ((Number) view.get("revision")).longValue(); }

    Map<String,Object> approve(String version) {
        var submitted = strategies.transition(builder, STRATEGY, version, "submit", Map.of("expectedRevision", 1));
        return strategies.transition(reviewer, STRATEGY, version, "review", Map.of("expectedRevision", rev(submitted), "decision", "approve"));
    }

    /** Ed25519 is deterministic: re-sign with a private key built straight from the seed (PKCS#8), independently of the service's key derivation. */
    static String ed25519(String claim) throws Exception {
        byte[] pkcs8 = HexFormat.of().parseHex("302e020100300506032b657004220420" + HexFormat.of().formatHex(Base64.getDecoder().decode(KEY)));
        var signer = Signature.getInstance("Ed25519");
        signer.initSign(KeyFactory.getInstance("Ed25519").generatePrivate(new PKCS8EncodedKeySpec(pkcs8)));
        signer.update(claim.getBytes(StandardCharsets.UTF_8));
        return Base64.getEncoder().encodeToString(signer.sign());
    }

    /** Verify with nothing but the published PEM, as a bank would offline. */
    boolean verifiesWithPublishedKey(String claim, String signature) throws Exception {
        String pem = str(strategies.signingKey(reviewer), "publicKeyPem");
        byte[] spki = Base64.getDecoder().decode(pem.replace("-----BEGIN PUBLIC KEY-----", "").replace("-----END PUBLIC KEY-----", "").strip());
        var verifier = Signature.getInstance("Ed25519");
        verifier.initVerify(KeyFactory.getInstance("Ed25519").generatePublic(new X509EncodedKeySpec(spki)));
        verifier.update(claim.getBytes(StandardCharsets.UTF_8));
        return verifier.verify(Base64.getDecoder().decode(signature));
    }

    @Test void approvalNeedsADifferentReviewerEvenForAnAdministrator() {
        register("2.0.0", Map.of());
        var submitted = strategies.transition(builder, STRATEGY, "2.0.0", "submit", Map.of("expectedRevision", 1));
        var error = assertThrows(ApiException.class, () -> strategies.transition(builder, STRATEGY, "2.0.0", "review", Map.of("expectedRevision", rev(submitted), "decision", "approve")));
        assertEquals("STRATEGY_SELF_REVIEW_DENIED", error.code);
        var otherOwner = new Identity(TENANT, "named-owner", Set.of("REVIEWER"));
        register("2.0.1", Map.of("owner", otherOwner.subject()));
        var second = strategies.transition(builder, STRATEGY, "2.0.1", "submit", Map.of("expectedRevision", 1));
        assertEquals("STRATEGY_SELF_REVIEW_DENIED", assertThrows(ApiException.class, () -> strategies.transition(otherOwner, STRATEGY, "2.0.1", "review", Map.of("expectedRevision", rev(second), "decision", "approve"))).code);
        assertThrows(ApiException.class, () -> strategies.transition(operator, STRATEGY, "2.0.1", "review", Map.of("expectedRevision", rev(second), "decision", "approve")));
    }

    @Test void approvalSignsAClaimThatBindsTheConfigurationAndThePeople() throws Exception {
        var registered = register("2.0.0", Map.of());
        assertEquals("DRAFT", registered.get("status"));
        assertEquals(json.hash(json.write(config("2.0.0"))), registered.get("configDigest"));
        var approved = approve("2.0.0");
        assertEquals("APPROVED", approved.get("status"));
        assertEquals(true, approved.get("signed"));
        var row = p.one("SELECT * FROM strategy_versions WHERE tenant_id=? AND strategy_id=? AND strategy_version=?", TENANT, STRATEGY, "2.0.0");
        String claim = p.text(row, "claim");
        assertEquals(ed25519(claim), p.text(row, "signature"));
        assertTrue(verifiesWithPublishedKey(claim, p.text(row, "signature")));
        assertEquals("Ed25519", approved.get("signatureAlgorithm"));
        assertEquals(true, approved.get("offlineVerifiable"));
        var c = json.read(claim);
        assertEquals("uap.strategy-grant/2", c.get("protocol"));
        assertEquals("Ed25519", c.get("alg"));
        assertEquals(strategies.signingKey(reviewer).get("keyId"), c.get("keyId"));
        assertEquals(TENANT, c.get("tenantId"));
        assertEquals(registered.get("configDigest"), c.get("configDigest"));
        assertEquals(builder.subject(), c.get("submittedBy"));
        assertEquals(reviewer.subject(), c.get("approvedBy"));
        assertFalse(verifiesWithPublishedKey(claim.replace("2.0.0", "2.0.9"), p.text(row, "signature")));
        var exported = strategies.signedGrant(reviewer, STRATEGY, "2.0.0");
        assertEquals(claim, exported.get("claim"));
        assertEquals(p.text(row, "signature"), exported.get("signature"));
        assertEquals(c.get("keyId"), exported.get("keyId"));
        assertEquals(true, exported.get("offlineVerifiable"));
        register("2.0.1", Map.of());
        assertEquals("STRATEGY_NOT_APPROVED", assertThrows(ApiException.class, () -> strategies.signedGrant(reviewer, STRATEGY, "2.0.1")).code);
    }

    @Test void publishedKeyMatchesTheSeedAndIsReadOnlyForStrategyRoles() {
        var key = strategies.signingKey(operator);
        assertEquals("Ed25519", key.get("algorithm"));
        byte[] raw = Base64.getDecoder().decode(str(key, "publicKey"));
        assertEquals(32, raw.length);
        String pem = str(key, "publicKeyPem");
        assertTrue(pem.startsWith("-----BEGIN PUBLIC KEY-----\n") && pem.endsWith("-----END PUBLIC KEY-----\n"));
        var outsider = new Identity(TENANT, "business-only", Set.of("BUSINESS_USER"));
        assertThrows(ApiException.class, () -> strategies.signingKey(outsider));
    }

    @SuppressWarnings("unchecked")
    @Test void afterARotationTheOldKeyStaysTrustedWhileRetiredAndIsRefusedOnceRemoved() {
        register("2.0.0", Map.of());
        approve("2.0.0");
        assertEquals("current", strategies.getVersion(reviewer, STRATEGY, "2.0.0").get("keyStatus"));
        String oldKey = str(strategies.signingKey(reviewer), "publicKey");
        String oldKeyId = str(strategies.signingKey(reviewer), "keyId");
        // TEST_ONLY rotated seed, derived at run time.
        String newSeed = Base64.getEncoder().encodeToString("TEST_ONLY-strategy-rotated-seed1".getBytes(StandardCharsets.US_ASCII));
        var rotated = new StrategyRegistryService(p, json, governance, remote, newSeed, " " + oldKey + " ,");
        assertEquals("retired", rotated.getVersion(reviewer, STRATEGY, "2.0.0").get("keyStatus"));
        assertEquals("retired", rotated.signedGrant(reviewer, STRATEGY, "2.0.0").get("keyStatus"));
        var published = rotated.signingKey(reviewer);
        assertNotEquals(oldKeyId, published.get("keyId"));
        var retired = (List<Map<String,Object>>) published.get("retiredKeys");
        assertEquals(1, retired.size());
        assertEquals(oldKeyId, retired.getFirst().get("keyId"));
        assertEquals(oldKey, retired.getFirst().get("publicKey"));
        assertEquals(strategies.signingKey(reviewer).get("publicKeyPem"), retired.getFirst().get("publicKeyPem"));
        rotated.activate(operator, STRATEGY, Map.of("version", "2.0.0", "reason", "still trusted during the transition"));

        var ended = new StrategyRegistryService(p, json, governance, remote, newSeed, "");
        assertEquals("untrusted", ended.getVersion(reviewer, STRATEGY, "2.0.0").get("keyStatus"));
        assertEquals(List.of(), ended.signingKey(reviewer).get("retiredKeys"));
        assertEquals("STRATEGY_RESIGN_REQUIRED", assertThrows(ApiException.class, () -> ended.activate(operator, STRATEGY, Map.of("version", "2.0.0", "reason", "after the transition"))).code);
        for (String bad : List.of("not-base64!", Base64.getEncoder().encodeToString(new byte[31])))
            assertThrows(IllegalStateException.class, () -> new StrategyRegistryService(p, json, governance, remote, newSeed, bad));
    }

    @Test void aLegacyHmacVersionStaysReadableButCannotBeActivated() {
        register("1.9.0", Map.of());
        String legacyClaim = json.write(Map.of("protocol", "uap.strategy-grant/1", "tenantId", TENANT, "strategyId", STRATEGY, "strategyVersion", "1.9.0"));
        p.db.update("UPDATE strategy_versions SET status='APPROVED',claim=?,signature=? WHERE tenant_id=? AND strategy_id=? AND strategy_version=?",
            legacyClaim, "ab".repeat(32), TENANT, STRATEGY, "1.9.0");
        var view = strategies.getVersion(reviewer, STRATEGY, "1.9.0");
        assertEquals(true, view.get("signed"));
        assertEquals("HMAC-SHA256", view.get("signatureAlgorithm"));
        assertEquals(false, view.get("offlineVerifiable"));
        assertEquals(false, strategies.signedGrant(reviewer, STRATEGY, "1.9.0").get("offlineVerifiable"));
        assertEquals("STRATEGY_RESIGN_REQUIRED", assertThrows(ApiException.class, () -> strategies.activate(operator, STRATEGY, Map.of("version", "1.9.0", "reason", "legacy"))).code);
    }

    @Test void rejectionNeedsAReasonAndARejectedVersionCannotBeActivated() {
        register("2.0.0", Map.of());
        var submitted = strategies.transition(builder, STRATEGY, "2.0.0", "submit", Map.of("expectedRevision", 1));
        assertThrows(ApiException.class, () -> strategies.transition(reviewer, STRATEGY, "2.0.0", "review", Map.of("expectedRevision", rev(submitted), "decision", "reject")));
        strategies.transition(reviewer, STRATEGY, "2.0.0", "review", Map.of("expectedRevision", rev(submitted), "decision", "reject", "reason", "weights not justified"));
        assertEquals("STRATEGY_NOT_APPROVED", assertThrows(ApiException.class, () -> strategies.activate(operator, STRATEGY, Map.of("version", "2.0.0", "reason", "go live"))).code);
    }

    @Test void onlyAnApprovedVersionInsideItsEffectivePeriodCanBeActivated() {
        register("2.0.0", Map.of());
        assertEquals("STRATEGY_NOT_APPROVED", assertThrows(ApiException.class, () -> strategies.activate(operator, STRATEGY, Map.of("version", "2.0.0", "reason", "go live"))).code);
        strategies.register(builder, Map.of("config", config("2.1.0"), "effectiveFrom", Instant.now().plus(1, ChronoUnit.DAYS).toString()));
        approve("2.1.0");
        assertEquals("STRATEGY_NOT_EFFECTIVE", assertThrows(ApiException.class, () -> strategies.activate(operator, STRATEGY, Map.of("version", "2.1.0", "reason", "too early"))).code);
        assertThrows(ApiException.class, () -> strategies.register(builder, Map.of("config", config("2.2.0"), "effectiveFrom", "2026-12-02T00:00:00Z", "effectiveTo", "2026-12-01T00:00:00Z")));
        assertThrows(ApiException.class, () -> strategies.activate(new Identity(TENANT, "viewer", Set.of("REVIEWER")), STRATEGY, Map.of("version", "2.1.0", "reason", "x")));
    }

    @Test void rollbackActivatesTheNamedApprovedVersionAndKeepsTheHistory() {
        register("1.0.0", Map.of());
        approve("1.0.0");
        register("2.0.0", Map.of("rollbackTo", "1.0.0"));
        approve("2.0.0");
        assertEquals("STRATEGY_ROLLBACK_UNDEFINED", assertThrows(ApiException.class, () -> {
            strategies.activate(operator, STRATEGY, Map.of("version", "1.0.0", "reason", "baseline"));
            strategies.rollback(operator, STRATEGY, Map.of("reason", "1.0.0 names no rollback"));
        }).code);
        strategies.activate(operator, STRATEGY, Map.of("version", "2.0.0", "reason", "new weights"));
        var after = strategies.rollback(operator, STRATEGY, Map.of("reason", "conversion complaint"));
        assertEquals("1.0.0", after.get("activeVersion"));
        var history = Json.list(after.get("activations"));
        assertEquals(List.of("ACTIVATE", "ACTIVATE", "ROLLBACK"), history.stream().map(h -> h.get("operation")).toList());
        assertEquals("2.0.0", history.get(2).get("previousVersion"));
        assertEquals(List.of(1L, 2L, 3L), history.stream().map(h -> h.get("seq")).toList());
        var audit = p.db.queryForList("SELECT action_name FROM audit_events WHERE tenant_id=? ORDER BY created_at", TENANT).stream().map(r -> p.text(r, "action_name")).toList();
        assertTrue(audit.containsAll(List.of("STRATEGY_REGISTERED", "STRATEGY_REVIEW", "STRATEGY_APPROVED", "STRATEGY_ACTIVATED", "STRATEGY_ROLLED_BACK")), audit.toString());
        assertEquals("CONFLICT", assertThrows(ApiException.class, () -> strategies.transition(builder, STRATEGY, "1.0.0", "retire", Map.of("expectedRevision", 3, "note", "x"))).code);
    }

    @Test void detailNamesThePeopleFromTheSameTenantDirectoryOnly() {
        String now = PlatformService.now();
        // Directory rows carry the same roles as the fixtures, because a directory row is the source of a subject's roles.
        for (var row : List.of(List.of(TENANT, builder, "TEST_ONLY 作者"), List.of(TENANT, reviewer, "TEST_ONLY 复核人"), List.of("other-tenant", operator, "TEST_ONLY 其他租户"))) {
            var who = (Identity) row.get(1);
            p.db.update("INSERT INTO platform_users(tenant_id,subject_id,username,display_name,email,roles,enabled,source,revision,created_at,updated_at) VALUES (?,?,?,?,'',?,TRUE,'ADMIN_MANAGED',1,?,?)", row.get(0), who.subject(), who.subject(), row.get(2), json.write(new ArrayList<>(who.roles())), now, now);
        }
        register("1.0.0", Map.of());
        approve("1.0.0");
        var detail = strategies.activate(operator, STRATEGY, Map.of("version", "1.0.0", "reason", "baseline"));
        @SuppressWarnings("unchecked") var people = (Map<String,String>) detail.get("people");
        assertEquals(Map.of(builder.subject(), "TEST_ONLY 作者", reviewer.subject(), "TEST_ONLY 复核人"), people, "the operator is only in another tenant's directory and stays unnamed");
        assertEquals(builder.subject(), Json.list(detail.get("versions")).getFirst().get("owner"), "record fields keep the subject");
    }

    @Test void rollbackToAnUnapprovedVersionIsRefused() {
        register("1.0.0", Map.of());
        register("2.0.0", Map.of("rollbackTo", "1.0.0"));
        approve("2.0.0");
        strategies.activate(operator, STRATEGY, Map.of("version", "2.0.0", "reason", "go live"));
        assertEquals("STRATEGY_NOT_APPROVED", assertThrows(ApiException.class, () -> strategies.rollback(operator, STRATEGY, Map.of("reason", "x"))).code);
        assertThrows(ApiException.class, () -> register("3.0.0", Map.of("rollbackTo", "9.9.9")));
    }

    @Test void registeredVersionsAreImmutableAndMustBeValidated() {
        register("2.0.0", Map.of());
        assertEquals("CONFLICT", assertThrows(ApiException.class, () -> register("2.0.0", Map.of())).code);
        when(remote.worker(eq("/strategies/validate"), anyMap())).thenThrow(new ApiException(422, "STRATEGY_INVALID", "marketing metric"));
        assertEquals("STRATEGY_INVALID", assertThrows(ApiException.class, () -> register("2.1.0", Map.of())).code);
        assertThrows(ApiException.class, () -> strategies.register(builder, Map.of("config", config("2.2.0"), "effectiveFrom", Instant.now().toString(), "status", "APPROVED")));
    }

    @Test void noSigningKeyMeansNoApproval() {
        var unsigned = new StrategyRegistryService(p, json, governance, remote, "");
        unsigned.register(builder, Map.of("config", config("2.0.0"), "effectiveFrom", Instant.now().toString()));
        var submitted = unsigned.transition(builder, STRATEGY, "2.0.0", "submit", Map.of("expectedRevision", 1));
        assertEquals("STRATEGY_SIGNING_NOT_CONFIGURED", assertThrows(ApiException.class, () -> unsigned.transition(reviewer, STRATEGY, "2.0.0", "review", Map.of("expectedRevision", rev(submitted), "decision", "approve"))).code);
        assertEquals("REVIEW", strategies.getVersion(builder, STRATEGY, "2.0.0").get("status"));
    }

    Map<String,Object> pkg() {
        var pkg = new LinkedHashMap<String,Object>();
        pkg.put("id", PACKAGE); pkg.put("version", "1.0.0"); pkg.put("name", "Synthetic strategy package");
        pkg.put("ontology", Map.of("turtle", "", "shapes", "")); pkg.put("objectTypes", List.of()); pkg.put("rules", List.of()); pkg.put("tests", List.of());
        pkg.put("skills", List.of(Map.of("id", "probe", "name", "Probe", "toolIds", List.of(), "inputSchema", Map.of("type", "object"), "outputSchema", Map.of("type", "object"))));
        pkg.put("agents", List.of(Map.of("id", "analyst", "name", "Analysis", "instructions", "Use the authorized snapshot", "skillIds", List.of("probe"))));
        pkg.put("metadata", Map.of("recommendationAssets", Map.of("strategy", Map.of("id", STRATEGY, "version", "2.0.0", "sha256", json.hash(json.write(config("2.0.0"))), "config", config("2.0.0")))));
        return pkg;
    }

    @SuppressWarnings("unchecked")
    @Test void aRunCarriesTheActiveSignedGrantAndNothingWithoutAnActivation() {
        when(remote.semantic(eq("/validate"), anyMap())).thenReturn(Map.of("valid", true, "consistent", true, "engine", "MOCK_STRATEGY_TEST"));
        when(remote.semantic(eq("/decide"), anyMap())).thenReturn(Map.of("decisions", List.of(), "engine", Map.of("name", "MOCK_STRATEGY_TEST")));
        when(remote.semantic(eq("/snapshot"), anyMap())).thenAnswer(inv -> { Map<String,Object> body = inv.getArgument(1); return Map.of("id", body.get("id"), "status", "READY", "consistent", true, "validation", Map.of("valid", true)); });
        when(remote.worker(eq("/packages/validate-definitions"), anyMap())).thenReturn(Map.of("valid", true, "capabilities", List.of()));
        when(remote.worker(eq("/execute"), anyMap())).thenReturn(Map.of("status", "COMPLETED", "result", Map.of("summary", "fixture", "modelUsed", false, "skills", List.of())));
        p.importPackage(builder, pkg());
        p.publish(builder, PACKAGE, "1.0.0");
        p.createSnapshot(builder, PACKAGE, "1.0.0");
        String snapshot = str(p.snapshots(builder, PACKAGE).getFirst(), "id");
        Runnable run = () -> runs.create(builder, Map.of("packageId", PACKAGE, "version", "1.0.0", "snapshotId", snapshot, "agentId", "analyst", "mode", "deterministic", "inputs", Map.of()));
        var captor = ArgumentCaptor.forClass(Map.class);

        run.run();
        verify(remote, atLeastOnce()).worker(eq("/execute"), captor.capture());
        var context = map(captor.getValue().get("context"));
        assertTrue(context.containsKey("recommendationAssets"));
        assertFalse(context.containsKey("strategyGrant"));

        var imported = strategies.register(builder, Map.of("fromPackage", Map.of("packageId", PACKAGE, "version", "1.0.0"), "effectiveFrom", Instant.now().minus(1, ChronoUnit.HOURS).toString()));
        assertEquals(Map.of("packageId", PACKAGE, "version", "1.0.0", "packageDigest", p.text(p.packageRow(builder, PACKAGE, "1.0.0"), "digest")), imported.get("source"));
        approve("2.0.0");
        strategies.activate(operator, STRATEGY, Map.of("version", "2.0.0", "reason", "go live"));
        clearInvocations(remote);
        run.run();
        verify(remote, atLeastOnce()).worker(eq("/execute"), captor.capture());
        var grant = map(map(captor.getValue().get("context")).get("strategyGrant"));
        assertEquals(config("2.0.0"), grant.get("config"));
        assertEquals("APPROVED", grant.get("status"));
        assertDoesNotThrow(() -> assertTrue(verifiesWithPublishedKey(str(grant, "claim"), str(grant, "signature"))));
    }
}
