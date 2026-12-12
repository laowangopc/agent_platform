package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;

import java.nio.file.Files;
import java.nio.file.Path;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.condition.EnabledIfEnvironmentVariable;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.DynamicPropertyRegistry;
import org.springframework.test.context.DynamicPropertySource;

/**
 * Ontology validation of the example and banking packages through Core's own path, against the real semantic engine.
 * The rule golden cases (scripts/eval_rules.py) call the engine directly and cannot reproduce this: these packages carry
 * seedObjects, so Core builds the seed snapshot first (OntologyBundleService.buildSnapshot), and the banking packages
 * reference china-banking-ontology, which has to be compiled, independently reviewed and released before import.
 * validatePackage also runs Worker's executable-definition check (/packages/validate-definitions, no network access)
 * and resolves the banking packages' capability bindings, so the Mock connections are registered as banking/install.py
 * does, with a placeholder host that is never contacted and a TEST_ONLY credential.
 * Nothing is mocked. Runs only when UAP_TEST_SEMANTIC_URL, UAP_TEST_WORKER_URL and UAP_TEST_SERVICE_TOKEN point at a
 * running semantic engine and Worker sharing that service token.
 */
@EnabledIfEnvironmentVariable(named = "UAP_TEST_SEMANTIC_URL", matches = "https?://.+")
@EnabledIfEnvironmentVariable(named = "UAP_TEST_WORKER_URL", matches = "https?://.+")
@SpringBootTest(properties = {"spring.datasource.url=jdbc:h2:mem:package-ontology;DB_CLOSE_DELAY=-1",
        "uap.dev-token=package-ontology-test-token-not-production", "uap.outbox-enabled=false",
        "uap.secret-key=AAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAAA="})
class PackageOntologyIT {
    /** Fixed list, as in eval_rules.PACKAGES; PackageOntologyListTest keeps it in step with the directories. */
    static final List<String> PACKAGES = List.of(
            "examples/finance.json", "examples/manufacturing.json", "examples/human-resources.json",
            "banking/packages/bank-corporate-account.json", "banking/packages/bank-credit-exposure.json",
            "banking/packages/bank-credit-materials.json", "banking/packages/bank-knowledge.json",
            "banking/packages/bank-sme-presign.json", "banking/packages/bank-wealth-suitability.json");
    static final Path PLATFORM = Path.of("..").toAbsolutePath().normalize();

    @DynamicPropertySource
    static void engine(DynamicPropertyRegistry registry) {
        registry.add("uap.semantic-url", () -> System.getenv("UAP_TEST_SEMANTIC_URL"));
        registry.add("uap.worker-url", () -> System.getenv("UAP_TEST_WORKER_URL"));
        registry.add("uap.service-token", () -> System.getenv("UAP_TEST_SERVICE_TOKEN"));
    }

    @Autowired PlatformService platform;
    @Autowired OntologyBundleService bundles;
    @Autowired Json json;
    @Autowired AssetService assets;
    final Identity author = new Identity("package-ontology", "author", Set.of("ADMIN"));
    final Identity reviewer = new Identity("package-ontology", "reviewer", Set.of("REVIEWER"));

    Map<String, Object> read(String relative) throws Exception {
        return json.read(Files.readString(PLATFORM.resolve(relative)));
    }

    /** The same steps as banking/install.py --stage ontology: create, validate, submit, review by another identity. */
    String releaseBankingOntology() throws Exception {
        var bundle = read("banking/ontology/reference-1.0.1/bundle.json");
        String id = str(bundle, "id"), version = str(bundle, "version");
        var created = bundles.create(author, bundle);
        var checked = bundles.validate(author, id, version, Map.of("expectedRevision", created.get("revision")));
        assertEquals(true, map(checked.get("validation")).get("valid"), "china-banking-ontology@" + version + " compile: " + checked.get("validation"));
        var submitted = bundles.transition(author, id, version, "submit", Map.of("expectedRevision", checked.get("revision")));
        var released = bundles.transition(reviewer, id, version, "review",
                Map.of("expectedRevision", submitted.get("revision"), "decision", "approve", "note", "PackageOntologyIT"));
        assertEquals("RELEASED", released.get("status"));
        return str(released, "digest");
    }

    /** banking/install.py connections(): the versioned Mock connections; the placeholder host is never contacted. */
    Map<String, Object> registerBankingConnections() throws Exception {
        String host = "banking-mock.invalid";
        String text = Files.readString(PLATFORM.resolve("banking/connections.json")).replace("__MOCK_BASE_URL__", "http://" + host + ":8095")
                .replace("__MOCK_HOST__", host).replace("__TENANT__", author.tenantId());
        var revisions = new LinkedHashMap<String, Object>();
        for (var connection : list(json.read(text).get("connections"))) {
            var input = new LinkedHashMap<>(connection);
            input.put("secrets", Map.of("headers", Map.of("Authorization", "Bearer TEST_ONLY-never-sent")));
            var saved = assets.saveConnection(author, null, input, true);
            revisions.put(str(connection, "id"), saved.get("revision"));
        }
        return revisions;
    }

    static List<String> failures(Map<String, Object> result) {
        var failed = new ArrayList<String>();
        if (!Boolean.TRUE.equals(result.get("valid"))) failed.add("valid=" + result.get("valid"));
        if (!Boolean.TRUE.equals(result.get("consistent"))) failed.add("consistent=" + result.get("consistent"));
        var shacl = map(result.get("shapeValidation"));
        if (!Boolean.TRUE.equals(shacl.get("violationFree"))) failed.add("shapeValidation.violationFree=" + shacl.get("violationFree") + " " + result.get("violations"));
        if (!Boolean.TRUE.equals(shacl.get("coverageComplete"))) failed.add("shapeValidation.coverageComplete=" + shacl.get("coverageComplete") + " " + shacl.get("targetCoverage"));
        for (var test : list(result.get("testResults")))
            if (!Boolean.TRUE.equals(test.get("passed"))) failed.add("case " + test.get("id") + " expected " + test.get("expected") + " actual " + test.get("actual"));
        return failed;
    }

    @Test
    void everyExampleAndBankingPackageValidatesThroughCore() throws Exception {
        String bundleDigest = releaseBankingOntology();
        var revisions = registerBankingConnections();
        var report = new LinkedHashMap<String, List<String>>();
        for (String relative : PACKAGES) {
            var pkg = read(relative);
            // banking/install.py apps(): pin the released ontology digest and the registered connection revisions.
            for (var reference : list(pkg.get("ontologyReferences"))) reference.put("digest", bundleDigest);
            for (var binding : list(pkg.get("capabilityBindings"))) binding.put("connectionRevision", revisions.get(str(binding, "connectionId")));
            platform.importPackage(author, pkg);
            var result = platform.validatePackage(author, str(pkg, "id"), str(pkg, "version"));
            assertTrue(list(result.get("testResults")).size() > 0, relative + " ran no rule cases");
            var failed = failures(result);
            if (!failed.isEmpty()) report.put(relative, failed);
        }
        assertTrue(report.isEmpty(), "Packages failing ontology validation through Core: " + report);
    }
}
