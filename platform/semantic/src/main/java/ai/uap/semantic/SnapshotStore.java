package ai.uap.semantic;

import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.security.MessageDigest;
import java.util.*;

final class SnapshotStore {
    private static final int FORMAT_VERSION = 2;
    private final Path directory;
    SnapshotStore(Path directory) throws Exception { this.directory = directory.toAbsolutePath().normalize(); Files.createDirectories(directory); }
    private Path file(String id) {
        if (!id.matches("[A-Za-z0-9][A-Za-z0-9_-]{0,127}")) throw new ServiceException(400, "INVALID_ID", "Snapshot id must be a bounded safe identifier");
        Path path = directory.resolve(id + ".json").normalize();
        if (!path.getParent().equals(directory)) throw new ServiceException(400, "INVALID_ID", "Invalid snapshot id");
        return path;
    }
    Map<String, Object> get(String id) throws Exception {
        Path path = file(id);
        if (!Files.exists(path)) throw new ServiceException(404, "SNAPSHOT_NOT_FOUND", "Snapshot does not exist");
        if (Files.isSymbolicLink(path)) throw new ServiceException(500, "SNAPSHOT_LINK_REJECTED", "Snapshot storage contains an unexpected link");
        Map<String, Object> snapshot = Json.MAPPER.readValue(Files.readString(path, StandardCharsets.UTF_8), Map.class);
        if (!id.equals(snapshot.get("id"))) throw new ServiceException(500, "SNAPSHOT_INTEGRITY_ERROR", "Stored snapshot identity mismatch");
        String actual = inputDigest(snapshot);
        if (!actual.equals(snapshot.get("digest"))) throw new ServiceException(500, "SNAPSHOT_INTEGRITY_ERROR", "Stored snapshot input digest mismatch");
        if (snapshot.containsKey("formatVersion")) {
            if (!Integer.valueOf(FORMAT_VERSION).equals(snapshot.get("formatVersion")))
                throw new ServiceException(500, "SNAPSHOT_FORMAT_UNSUPPORTED", "Unsupported snapshot format version");
            if (!fullDigest(snapshot).equals(snapshot.get("snapshotDigest")))
                throw new ServiceException(500, "SNAPSHOT_INTEGRITY_ERROR", "Stored snapshot content digest mismatch");
        } else if (snapshot.containsKey("snapshotDigest")) {
            throw new ServiceException(500, "SNAPSHOT_FORMAT_UNSUPPORTED", "Full snapshot digest requires a versioned format");
        }
        return snapshot;
    }
    synchronized Map<String, Object> existing(String id, String digest) throws Exception {
        if (!Files.exists(file(id))) return null;
        Map<String, Object> current = get(id);
        if (!digest.equals(current.get("digest"))) throw new ServiceException(409, "SNAPSHOT_IMMUTABLE", "Snapshot id already exists with a different input digest");
        return current;
    }
    synchronized Map<String, Object> put(Map<String, Object> snapshot) throws Exception {
        String id = Json.string(snapshot, "id");
        Map<String, Object> old = existing(id, Json.string(snapshot, "digest"));
        if (old != null) return old;
        Map<String, Object> stored = new LinkedHashMap<>(snapshot);
        stored.put("formatVersion", FORMAT_VERSION);
        stored.put("snapshotDigest", fullDigest(stored));
        Path target = file(id), temporary = Files.createTempFile(directory, "commit-", ".partial");
        try {
            Files.writeString(temporary, Json.MAPPER.writeValueAsString(stored), StandardCharsets.UTF_8);
            try { Files.move(temporary, target, StandardCopyOption.ATOMIC_MOVE); }
            catch (AtomicMoveNotSupportedException e) { Files.move(temporary, target); }
        } finally { Files.deleteIfExists(temporary); }
        return stored;
    }
    private static String fullDigest(Map<String, Object> snapshot) throws Exception {
        Map<String, Object> payload = new LinkedHashMap<>(snapshot);
        payload.remove("snapshotDigest");
        return digest(Json.MAPPER.writeValueAsString(canonical(payload)));
    }
    private static Object canonical(Object value) {
        if (value instanceof Map<?, ?> map) {
            Map<String, Object> sorted = new TreeMap<>();
            map.forEach((key, item) -> sorted.put(key.toString(), canonical(item)));
            return sorted;
        }
        if (value instanceof List<?> list) return list.stream().map(SnapshotStore::canonical).toList();
        return value;
    }
    static boolean fullyVerified(Map<String, Object> stored) {
        return Integer.valueOf(FORMAT_VERSION).equals(stored.get("formatVersion"));
    }
    static Map<String, Object> integrity(Map<String, Object> stored) {
        return Map.of("status", fullyVerified(stored) ? "FULL_SNAPSHOT_VERIFIED" : "LEGACY_INPUT_ONLY_VERIFIED",
            "formatVersion", fullyVerified(stored) ? FORMAT_VERSION : 1,
            "derivedFactsVerified", fullyVerified(stored),
            "limitations", fullyVerified(stored) ? List.of() : List.of("Legacy input digest excludes derived facts and validation state; rebuild with a new snapshot id for materialized queries"));
    }
    static String digest(String text) throws Exception {
        return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(text.getBytes(StandardCharsets.UTF_8)));
    }
    static String inputDigest(Map<String,Object> input)throws Exception{
        if(!input.containsKey("datasetTrig")&&!input.containsKey("sourceDocuments")&&!input.containsKey("validationPlan")&&!input.containsKey("aboxManifest"))return digest(Json.string(input,"turtle")+"\u0000"+Json.string(input,"shapes"));
        var selected=new LinkedHashMap<String,Object>();for(String key:List.of("turtle","shapes","datasetTrig","objectTurtle","validationProfile","resolvedOntologyManifest","queries","projection","asOf"))selected.put(key,input.get(key));
        if(input.containsKey("sourceDocuments")){selected.put("sourceDocuments",input.get("sourceDocuments"));selected.put("turtle",Json.string(input,"turtle"));selected.put("shapes",Json.string(input,"shapes"));}
        if(input.containsKey("aboxManifest"))selected.put("aboxManifest",input.get("aboxManifest"));
        if(input.containsKey("validationPlan")){selected.put("validationPlan",input.get("validationPlan"));selected.put("turtle",Json.string(input,"turtle"));selected.put("shapes",Json.string(input,"shapes"));}
        return digest(Json.MAPPER.writeValueAsString(canonical(selected)));
    }
    static Map<String, Object> publicView(Map<String, Object> stored) {
        Map<String, Object> out = new LinkedHashMap<>(stored);
        out.put("integrity", integrity(stored));
        out.remove("turtle"); out.remove("shapes"); out.remove("derivedTurtle");out.remove("datasetTrig");out.remove("objectTurtle");out.remove("queries");out.remove("projection");out.remove("sourceDocuments");return out;
    }
}
