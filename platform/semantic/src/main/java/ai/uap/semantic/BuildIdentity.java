package ai.uap.semantic;

import java.io.InputStream;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.HexFormat;
import java.util.UUID;

/**
 * Identities that decide whether Core may reuse a snapshot projected earlier (PlatformService.reusableSnapshot).
 * build: SHA-256 of the running jar when the engine runs as `java -jar` (the delivery image); null when it runs from a
 * class directory or a multi-entry class path, meaning "unknown build", so Core falls back to same-process reuse.
 * store: a random id created once with the snapshot store; a wiped or replaced data volume gets a new id, so Core never
 * reuses a snapshot this engine no longer holds.
 */
final class BuildIdentity {
    private BuildIdentity() {}

    static String build(String classPath) {
        if (classPath == null || classPath.isBlank() || classPath.contains(java.io.File.pathSeparator)) return null;
        Path jar = Path.of(classPath);
        if (!jar.getFileName().toString().endsWith(".jar") || !Files.isRegularFile(jar)) return null;
        try (InputStream in = Files.newInputStream(jar)) {
            MessageDigest sha = MessageDigest.getInstance("SHA-256");
            byte[] buffer = new byte[65536];
            for (int n; (n = in.read(buffer)) > 0; ) sha.update(buffer, 0, n);
            return "sha256:" + HexFormat.of().formatHex(sha.digest());
        } catch (Exception e) {
            return null;
        }
    }

    static String store(Path data) throws Exception {
        Files.createDirectories(data);
        Path file = data.resolve("snapshot-store.id");
        if (Files.isSymbolicLink(file)) throw new IllegalStateException("Snapshot store identity must not be a link");
        if (!Files.exists(file)) {
            Path temp = Files.createTempFile(data, "snapshot-store", ".tmp");
            Files.writeString(temp, UUID.randomUUID().toString(), StandardCharsets.UTF_8);
            try { Files.move(temp, file, StandardCopyOption.ATOMIC_MOVE); }
            catch (FileAlreadyExistsException raced) { Files.deleteIfExists(temp); }
        }
        String id = Files.readString(file, StandardCharsets.UTF_8).trim();
        if (!id.matches("[0-9a-f-]{36}")) throw new IllegalStateException("Snapshot store identity is malformed");
        return id;
    }
}
