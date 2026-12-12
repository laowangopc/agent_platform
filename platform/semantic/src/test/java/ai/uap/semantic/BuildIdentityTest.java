package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.net.*;
import java.net.http.*;
import java.nio.file.*;
import java.util.*;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

class BuildIdentityTest {
    @TempDir Path temporary;
    static final String TOKEN = ABoxHttpTest.TOKEN;

    @Test void runningJarHasADigestAndAnythingElseIsUnknown() throws Exception {
        Path jar = temporary.resolve("engine.jar");
        Files.writeString(jar, "TEST_ONLY jar bytes");
        String digest = BuildIdentity.build(jar.toString());
        assertEquals("sha256:" + OntologyEngine.hash("TEST_ONLY jar bytes"), digest);
        Files.writeString(jar, "TEST_ONLY other jar bytes");
        assertNotEquals(digest, BuildIdentity.build(jar.toString()));
        assertNull(BuildIdentity.build(temporary.toString()));
        assertNull(BuildIdentity.build(temporary.resolve("missing.jar").toString()));
        assertNull(BuildIdentity.build(jar + java.io.File.pathSeparator + jar));
        assertNull(BuildIdentity.build(""));
        assertNull(BuildIdentity.build(null));
    }

    @Test void storeIdentitySurvivesRestartAndChangesWithANewVolume() throws Exception {
        String first = BuildIdentity.store(temporary.resolve("a"));
        assertEquals(first, BuildIdentity.store(temporary.resolve("a")));
        assertNotEquals(first, BuildIdentity.store(temporary.resolve("b")));
        Files.writeString(temporary.resolve("a").resolve("snapshot-store.id"), "not-an-id");
        assertThrows(IllegalStateException.class, () -> BuildIdentity.store(temporary.resolve("a")));
    }

    @Test void healthAndSnapshotCarryTheIdentitiesCoreReusesBy() throws Exception {
        String store;
        try (var server = new SemanticServer(0, temporary, TOKEN, 30000)) {
            server.start();
            var health = get(server);
            store = (String) health.get("snapshotStore");
            assertNotNull(store);
            assertTrue(health.containsKey("build"), "build is reported, null when the engine does not run from a single jar");
            var created = ABoxHttpTest.post(server, "/snapshot", Map.of("id", "build-identity", "turtle", "", "shapes", ""), 200);
            assertEquals(store, created.get("snapshotStore"));
            assertTrue(created.containsKey("engineBuild"));
            assertEquals(health.get("build"), created.get("engineBuild"));
        }
        try (var server = new SemanticServer(0, temporary, TOKEN, 30000)) {
            server.start();
            assertEquals(store, get(server).get("snapshotStore"));
            assertEquals(store, ABoxHttpTest.post(server, "/snapshot", Map.of("id", "build-identity", "turtle", "", "shapes", ""), 200).get("snapshotStore"));
        }
    }

    static Map<String, Object> get(SemanticServer server) throws Exception {
        var r = HttpClient.newHttpClient().send(HttpRequest.newBuilder(URI.create("http://127.0.0.1:" + server.port() + "/health")).GET().build(), HttpResponse.BodyHandlers.ofString());
        assertEquals(200, r.statusCode(), r.body());
        return Json.MAPPER.readValue(r.body(), Map.class);
    }
}
