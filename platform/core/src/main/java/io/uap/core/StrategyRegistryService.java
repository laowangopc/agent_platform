package io.uap.core;

import static io.uap.core.Json.*;

import java.nio.charset.StandardCharsets;
import java.security.*;
import java.security.spec.NamedParameterSpec;
import java.time.Instant;
import java.util.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

/**
 * Ranking strategy registry (refactor phase 4, slice 3).
 *
 * <p>A strategy version is registered from a configuration the Worker has validated, submitted by its
 * owner, and approved by a different reviewer (the owner, the creator and the submitter may not review,
 * administrators included). On approval Core signs a canonical claim with Ed25519; UAP_STRATEGY_SIGNING_KEY
 * is the 32-byte private seed and only Core holds it. The Worker and a bank verify with the public key
 * (UAP_STRATEGY_VERIFY_KEY, or GET /api/strategy-signing-key), offline if they wish. Versions approved
 * before 2026-12-21 carry an HMAC-SHA256 signature (protocol /1): they stay readable and are marked, but
 * cannot be activated; register a new version and approve it again. After a key rotation the previous public
 * keys stay trusted while listed in UAP_STRATEGY_RETIRED_VERIFY_KEYS (keyStatus retired); a version signed
 * with a key in neither place is untrusted and has to be approved again. An operator activates an approved version inside its effective
 * period; a rollback activates the version named by the active one's rollbackTo. Activations are
 * append-only. A run receives the active version as a signed grant; the Worker verifies it and refuses
 * to rank without one.
 */
@Service
public class StrategyRegistryService {
    static final String CLAIM_PROTOCOL = "uap.strategy-grant/2", LEGACY_PROTOCOL = "uap.strategy-grant/1", ALGORITHM = "Ed25519";
    static final byte[] SPKI_PREFIX = HexFormat.of().parseHex("302a300506032b6570032100");
    final PlatformService p;
    final Json json;
    final GovernanceService governance;
    final RemoteServices remote;
    final String signingKey;
    /** keyId -> raw 32-byte public key of the keys retired by a rotation and still trusted during the transition. */
    final Map<String,byte[]> retiredKeys;

    @Autowired
    public StrategyRegistryService(PlatformService p, Json json, GovernanceService governance, RemoteServices remote,
                                   @Value("${uap.strategy-signing-key:}") String signingKey,
                                   @Value("${uap.strategy-retired-verify-keys:}") String retiredVerifyKeys) {
        this.p = p; this.json = json; this.governance = governance; this.remote = remote; this.signingKey = signingKey;
        this.retiredKeys = retired(retiredVerifyKeys);
    }

    public StrategyRegistryService(PlatformService p, Json json, GovernanceService governance, RemoteServices remote, String signingKey) {
        this(p, json, governance, remote, signingKey, "");
    }

    /** Comma-separated Base64 raw Ed25519 public keys; a malformed entry stops start-up rather than being ignored. */
    static Map<String,byte[]> retired(String value) {
        var out = new LinkedHashMap<String,byte[]>();
        for (String item : value == null ? new String[0] : value.split(",")) {
            if (item.isBlank()) continue;
            byte[] raw;
            try { raw = Base64.getDecoder().decode(item.strip()); } catch (IllegalArgumentException e) { raw = new byte[0]; }
            if (raw.length != 32) throw new IllegalStateException("UAP_STRATEGY_RETIRED_VERIFY_KEYS entries must be Base64-encoded 32-byte Ed25519 public keys");
            out.put(keyId(raw), raw);
        }
        return Collections.unmodifiableMap(out);
    }

    // ---- reading ------------------------------------------------------------------------------------

    void canRead(Identity who) {
        governance.effective(who).require("ADMIN", "BUILDER", "OPERATOR", "REVIEWER");
        governance.check(who, "strategy.read", null, null);
    }

    Map<String,Object> row(Identity who, String strategyId, String version) {
        return p.one("SELECT * FROM strategy_versions WHERE tenant_id=? AND strategy_id=? AND strategy_version=?", who.tenantId(), id(strategyId), version(version));
    }

    Map<String,Object> view(Map<String,Object> row) {
        var out = new LinkedHashMap<String,Object>();
        out.put("strategyId", p.text(row, "strategy_id"));
        out.put("version", p.text(row, "strategy_version"));
        out.put("status", p.text(row, "status"));
        out.put("owner", p.text(row, "owner_subject"));
        out.put("createdBy", p.text(row, "created_by"));
        out.put("configDigest", p.text(row, "config_digest"));
        out.put("config", json.read(p.text(row, "config_payload")));
        out.put("source", json.read(p.text(row, "source_payload")));
        out.put("effectiveFrom", p.text(row, "effective_from"));
        out.put("effectiveTo", PlatformService.col(row, "effective_to"));
        out.put("rollbackTo", PlatformService.col(row, "rollback_to"));
        out.put("review", json.read(p.text(row, "review_payload")));
        boolean signed = !p.text(row, "signature").isBlank();
        out.put("signed", signed);
        String algorithm = signed ? algorithm(row) : null;
        out.put("signatureAlgorithm", algorithm);
        out.put("offlineVerifiable", ALGORITHM.equals(algorithm));
        out.put("keyStatus", ALGORITHM.equals(algorithm) ? keyStatus(row) : null);
        out.put("revision", ((Number) PlatformService.col(row, "revision")).longValue());
        out.put("createdAt", p.text(row, "created_at"));
        out.put("updatedAt", p.text(row, "updated_at"));
        return out;
    }

    Map<String,Object> activation(String tenant, String strategyId) {
        var rows = p.db.queryForList("SELECT * FROM strategy_activations WHERE tenant_id=? AND strategy_id=? ORDER BY seq DESC", tenant, strategyId);
        return rows.isEmpty() ? null : rows.getFirst();
    }

    Map<String,Object> activationView(Map<String,Object> row) {
        var out = new LinkedHashMap<String,Object>();
        out.put("id", p.text(row, "id"));
        out.put("seq", ((Number) PlatformService.col(row, "seq")).longValue());
        out.put("version", p.text(row, "strategy_version"));
        out.put("operation", p.text(row, "operation"));
        out.put("previousVersion", PlatformService.col(row, "previous_version"));
        out.put("actor", p.text(row, "actor_subject"));
        out.put("reason", p.text(row, "reason"));
        out.put("createdAt", p.text(row, "created_at"));
        return out;
    }

    public List<Map<String,Object>> list(Identity who) {
        canRead(who);
        var out = new ArrayList<Map<String,Object>>();
        for (var r : p.db.queryForList("SELECT strategy_id,COUNT(*) AS versions FROM strategy_versions WHERE tenant_id=? GROUP BY strategy_id ORDER BY strategy_id", who.tenantId())) {
            String sid = p.text(r, "strategy_id");
            var active = activation(who.tenantId(), sid);
            var item = new LinkedHashMap<String,Object>();
            item.put("strategyId", sid);
            item.put("versions", ((Number) PlatformService.col(r, "versions")).longValue());
            item.put("activeVersion", active == null ? null : p.text(active, "strategy_version"));
            out.add(item);
        }
        return out;
    }

    public Map<String,Object> get(Identity who, String strategyId) {
        canRead(who);
        var versions = p.db.queryForList("SELECT * FROM strategy_versions WHERE tenant_id=? AND strategy_id=? ORDER BY created_at,strategy_version", who.tenantId(), id(strategyId));
        if (versions.isEmpty()) throw ApiException.missing();
        var active = activation(who.tenantId(), strategyId);
        var out = new LinkedHashMap<String,Object>();
        out.put("strategyId", strategyId);
        out.put("activeVersion", active == null ? null : p.text(active, "strategy_version"));
        out.put("versions", versions.stream().map(this::view).toList());
        var activations = p.db.queryForList("SELECT * FROM strategy_activations WHERE tenant_id=? AND strategy_id=? ORDER BY seq", who.tenantId(), strategyId).stream().map(this::activationView).toList();
        out.put("activations", activations);
        out.put("people", people(who.tenantId(), versions, activations));
        return out;
    }

    /** Display names for the subjects named in this strategy's records, from the same tenant's user directory only.
     * Subjects that are not platform users (for example a free-text owner) are left out; the page shows the raw value. */
    Map<String,String> people(String tenant, List<Map<String,Object>> versions, List<Map<String,Object>> activations) {
        var subjects = new TreeSet<String>();
        for (var r : versions) {
            subjects.add(p.text(r, "owner_subject"));
            subjects.add(p.text(r, "created_by"));
            var review = json.read(p.text(r, "review_payload"));
            for (String key : List.of("submittedBy", "approvedBy", "rejectedBy", "retiredBy")) subjects.add(str(review, key));
        }
        for (var a : activations) subjects.add(String.valueOf(a.get("actor")));
        subjects.removeIf(String::isBlank);
        var out = new TreeMap<String,String>();
        if (subjects.isEmpty()) return out;
        var args = new ArrayList<Object>(List.of(tenant));
        args.addAll(subjects);
        String marks = String.join(",", Collections.nCopies(subjects.size(), "?"));
        for (var r : p.db.queryForList("SELECT subject_id,display_name FROM platform_users WHERE tenant_id=? AND subject_id IN (" + marks + ")", args.toArray())) {
            String name = p.text(r, "display_name");
            if (!name.isBlank()) out.put(p.text(r, "subject_id"), name);
        }
        return out;
    }

    public Map<String,Object> getVersion(Identity who, String strategyId, String version) {
        canRead(who);
        return view(row(who, strategyId, version));
    }

    // ---- registration and review ----------------------------------------------------------------------

    static Instant instant(String value, String field) {
        try { return Instant.parse(value); }
        catch (Exception e) { throw ApiException.bad(field + " must be an ISO-8601 instant, for example 2026-12-01T00:00:00Z"); }
    }

    /** Register a DRAFT version from {config} or {fromPackage:{packageId,version}}; the Worker validates it and computes its digest. */
    public Map<String,Object> register(Identity who, Map<String,Object> body) {
        governance.effective(who).require("BUILDER");
        governance.check(who, "registry.manage", null, null);
        for (String key : body.keySet())
            if (!Set.of("config", "fromPackage", "owner", "effectiveFrom", "effectiveTo", "rollbackTo").contains(key)) throw ApiException.bad("Unsupported field: " + key);
        if (body.containsKey("config") == body.containsKey("fromPackage")) throw ApiException.bad("Provide exactly one of config or fromPackage");
        Map<String,Object> config;
        Map<String,Object> source = new LinkedHashMap<>();
        String expectedDigest = null;
        if (body.containsKey("fromPackage")) {
            var ref = map(body.get("fromPackage"));
            String packageId = required(ref, "packageId"), packageVersion = version(required(ref, "version"));
            governance.check(who, "package.read", packageId, null);
            var pkg = p.packageRow(who, packageId, packageVersion);
            if (!p.text(pkg, "status").equals("PUBLISHED")) throw ApiException.conflict("Strategies are imported only from a published package");
            var strategy = map(map(map(p.rawPackage(who, packageId, packageVersion).get("metadata")).get("recommendationAssets")).get("strategy"));
            config = map(strategy.get("config"));
            if (config.isEmpty()) throw ApiException.bad("The package has no recommendation strategy");
            expectedDigest = str(strategy, "sha256");
            source.put("packageId", packageId);
            source.put("version", packageVersion);
            source.put("packageDigest", p.text(pkg, "digest"));
        } else config = map(body.get("config"));
        var checked = remote.worker("/strategies/validate", Map.of("config", config));
        if (!Boolean.TRUE.equals(checked.get("valid"))) throw new ApiException(422, "STRATEGY_INVALID", "The Worker did not accept this strategy configuration");
        String digest = str(checked, "configDigest");
        if (!digest.matches("[a-f0-9]{64}")) throw new ApiException(502, "STRATEGY_DIGEST_INVALID", "The Worker returned no configuration digest");
        if (expectedDigest != null && !expectedDigest.equals(digest)) throw ApiException.conflict("The package's pinned strategy digest does not match its configuration");
        String strategyId = id(required(config, "id")), version = version(required(config, "version"));
        String from = required(body, "effectiveFrom");
        Instant start = instant(from, "effectiveFrom");
        String to = str(body, "effectiveTo");
        if (!to.isBlank() && !instant(to, "effectiveTo").isAfter(start)) throw ApiException.bad("effectiveTo must be after effectiveFrom");
        String rollbackTo = str(body, "rollbackTo");
        if (!rollbackTo.isBlank()) {
            version(rollbackTo);
            if (rollbackTo.equals(version)) throw ApiException.bad("rollbackTo must name another version");
            if (p.db.queryForList("SELECT 1 FROM strategy_versions WHERE tenant_id=? AND strategy_id=? AND strategy_version=?", who.tenantId(), strategyId, rollbackTo).isEmpty())
                throw ApiException.bad("rollbackTo names an unregistered version");
        }
        String owner = str(body, "owner").isBlank() ? who.subject() : str(body, "owner");
        String now = PlatformService.now();
        if (!p.db.queryForList("SELECT 1 FROM strategy_versions WHERE tenant_id=? AND strategy_id=? AND strategy_version=?", who.tenantId(), strategyId, version).isEmpty())
            throw ApiException.conflict("This strategy version is already registered; register a new version");
        p.db.update("INSERT INTO strategy_versions(tenant_id,strategy_id,strategy_version,config_payload,config_digest,source_payload,owner_subject,effective_from,effective_to,rollback_to,status,review_payload,claim,signature,created_by,revision,created_at,updated_at) VALUES (?,?,?,?,?,?,?,?,?,?,'DRAFT','{}',NULL,NULL,?,1,?,?)",
            who.tenantId(), strategyId, version, json.write(config), digest, json.write(source), owner, start.toString(), to.isBlank() ? null : instant(to, "effectiveTo").toString(), rollbackTo.isBlank() ? null : rollbackTo, who.subject(), now, now);
        p.audit(who, "STRATEGY_REGISTERED", strategyId + "@" + version, Map.of("configDigest", digest, "source", source));
        return view(row(who, strategyId, version));
    }

    void canManage(Identity who, Map<String,Object> row) {
        governance.effective(who).require("BUILDER");
        governance.check(who, "registry.manage", null, null);
        if (!p.text(row, "owner_subject").equals(who.subject()) && !governance.effective(who).roles().contains("ADMIN"))
            throw new ApiException(403, "STRATEGY_OWNER_REQUIRED", "Only the strategy owner or an administrator can change this strategy version");
    }

    /** submit (DRAFT->REVIEW), review (REVIEW->APPROVED|REJECTED, signs on approval), retire (APPROVED->RETIRED). */
    public Map<String,Object> transition(Identity who, String strategyId, String version, String operation, Map<String,Object> body) {
        long expected = PlatformService.revision(body.get("expectedRevision"));
        boolean review = operation.equals("review");
        if (review) {
            governance.effective(who).require("REVIEWER");
            governance.check(who, "approval.manage", null, null);
        }
        return p.tx.execute(tx -> {
            var r = row(who, strategyId, version);
            if (!review) canManage(who, r);
            String status = p.text(r, "status"), next;
            var reviewData = new LinkedHashMap<>(json.read(p.text(r, "review_payload")));
            String claim = null, signature = null;
            switch (operation) {
                case "submit" -> {
                    if (!status.equals("DRAFT")) throw ApiException.conflict("Only DRAFT can be submitted");
                    reviewData.clear();
                    reviewData.put("submittedBy", who.subject());
                    reviewData.put("submittedAt", PlatformService.now());
                    next = "REVIEW";
                }
                case "review" -> {
                    if (!status.equals("REVIEW")) throw ApiException.conflict("Only REVIEW can be approved or rejected");
                    if (who.subject().equals(p.text(r, "owner_subject")) || who.subject().equals(p.text(r, "created_by")) || who.subject().equals(str(reviewData, "submittedBy")))
                        throw new ApiException(403, "STRATEGY_SELF_REVIEW_DENIED", "Strategy approval requires a different authorized reviewer, including for administrators");
                    String decision = required(body, "decision");
                    if (decision.equals("approve")) {
                        reviewData.put("approvedBy", who.subject());
                        reviewData.put("approvedAt", PlatformService.now());
                        if (!str(body, "note").isBlank()) reviewData.put("note", str(body, "note"));
                        claim = json.write(claim(who.tenantId(), r, reviewData));
                        signature = sign(claim);
                        next = "APPROVED";
                    } else if (decision.equals("reject")) {
                        reviewData.put("rejectedBy", who.subject());
                        reviewData.put("rejectedAt", PlatformService.now());
                        reviewData.put("reason", required(body, "reason"));
                        next = "REJECTED";
                    } else throw ApiException.bad("decision must be approve or reject");
                }
                case "retire" -> {
                    if (!status.equals("APPROVED")) throw ApiException.conflict("Only APPROVED can be retired");
                    var active = activation(who.tenantId(), strategyId);
                    if (active != null && p.text(active, "strategy_version").equals(version)) throw ApiException.conflict("The active version cannot be retired; activate another version first");
                    reviewData.put("retiredBy", who.subject());
                    reviewData.put("retiredAt", PlatformService.now());
                    reviewData.put("retirementNote", required(body, "note"));
                    next = "RETIRED";
                }
                default -> throw ApiException.bad("Unsupported strategy lifecycle operation");
            }
            int changed = claim == null
                ? p.db.update("UPDATE strategy_versions SET status=?,review_payload=?,revision=revision+1,updated_at=? WHERE tenant_id=? AND strategy_id=? AND strategy_version=? AND revision=? AND status=?",
                    next, json.write(reviewData), PlatformService.now(), who.tenantId(), strategyId, version, expected, status)
                : p.db.update("UPDATE strategy_versions SET status=?,review_payload=?,claim=?,signature=?,revision=revision+1,updated_at=? WHERE tenant_id=? AND strategy_id=? AND strategy_version=? AND revision=? AND status=?",
                    next, json.write(reviewData), claim, signature, PlatformService.now(), who.tenantId(), strategyId, version, expected, status);
            if (changed != 1) throw ApiException.conflict("Strategy state or revision changed");
            p.audit(who, "STRATEGY_" + next, strategyId + "@" + version, Map.of("operation", operation, "configDigest", p.text(r, "config_digest")));
            return view(row(who, strategyId, version));
        });
    }

    // ---- signing --------------------------------------------------------------------------------------

    Map<String,Object> claim(String tenant, Map<String,Object> r, Map<String,Object> reviewData) {
        var c = new LinkedHashMap<String,Object>();
        c.put("protocol", CLAIM_PROTOCOL);
        c.put("alg", ALGORITHM);
        c.put("keyId", keyId(signer().getPublic()));
        c.put("tenantId", tenant);
        c.put("strategyId", p.text(r, "strategy_id"));
        c.put("strategyVersion", p.text(r, "strategy_version"));
        c.put("configDigest", p.text(r, "config_digest"));
        c.put("owner", p.text(r, "owner_subject"));
        c.put("effectiveFrom", p.text(r, "effective_from"));
        c.put("effectiveTo", PlatformService.col(r, "effective_to"));
        c.put("rollbackTo", PlatformService.col(r, "rollback_to"));
        c.put("submittedBy", reviewData.get("submittedBy"));
        c.put("approvedBy", reviewData.get("approvedBy"));
        c.put("approvedAt", reviewData.get("approvedAt"));
        return c;
    }

    /** Ed25519 for protocol /2 claims, HMAC-SHA256 for the legacy protocol /1 ones. */
    String algorithm(Map<String,Object> row) {
        String claim = p.text(row, "claim");
        return !claim.isBlank() && LEGACY_PROTOCOL.equals(json.read(claim).get("protocol")) ? "HMAC-SHA256" : ALGORITHM;
    }

    /** The key pair derived from the configured 32-byte seed (RFC 8032: the seed is the private key). */
    KeyPair signer() {
        byte[] seed;
        try {
            seed = Base64.getDecoder().decode(signingKey.strip());
            if (seed.length != 32) throw new IllegalArgumentException();
        } catch (Exception e) {
            throw new ApiException(503, "STRATEGY_SIGNING_NOT_CONFIGURED", "Configure UAP_STRATEGY_SIGNING_KEY as the Base64-encoded 32-byte Ed25519 seed; no strategy is approved without it");
        }
        try {
            var generator = KeyPairGenerator.getInstance(ALGORITHM);
            generator.initialize(NamedParameterSpec.ED25519, new SecureRandom() {
                @Override public void nextBytes(byte[] out) {
                    if (out.length != seed.length) throw new IllegalStateException("Unexpected Ed25519 seed request");
                    System.arraycopy(seed, 0, out, 0, out.length);
                }
            });
            return generator.generateKeyPair();
        } catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
    }

    static byte[] rawPublic(PublicKey key) {
        byte[] encoded = key.getEncoded();
        return Arrays.copyOfRange(encoded, encoded.length - 32, encoded.length);
    }

    static String keyId(PublicKey key) { return keyId(rawPublic(key)); }

    static String keyId(byte[] raw) {
        try {
            return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(raw)).substring(0, 16);
        } catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
    }

    /** current: signed with the configured key; retired: with a key still trusted after a rotation; untrusted: neither. */
    String keyStatus(Map<String,Object> row) {
        Object id = json.read(p.text(row, "claim")).get("keyId");
        String current;
        try { current = keyId(signer().getPublic()); } catch (ApiException e) { current = null; }
        if (id != null && id.equals(current)) return "current";
        return id != null && retiredKeys.containsKey(id.toString()) ? "retired" : "untrusted";
    }

    static String pem(byte[] raw) {
        byte[] spki = new byte[SPKI_PREFIX.length + raw.length];
        System.arraycopy(SPKI_PREFIX, 0, spki, 0, SPKI_PREFIX.length);
        System.arraycopy(raw, 0, spki, SPKI_PREFIX.length, raw.length);
        return "-----BEGIN PUBLIC KEY-----\n" + Base64.getEncoder().encodeToString(spki) + "\n-----END PUBLIC KEY-----\n";
    }

    String sign(String claim) {
        try {
            var signature = Signature.getInstance(ALGORITHM);
            signature.initSign(signer().getPrivate());
            signature.update(claim.getBytes(StandardCharsets.UTF_8));
            return Base64.getEncoder().encodeToString(signature.sign());
        } catch (GeneralSecurityException e) { throw new IllegalStateException(e); }
    }

    /** The public verification key, for the Worker's configuration and for banks verifying grants offline. */
    public Map<String,Object> signingKey(Identity who) {
        canRead(who);
        var pair = signer();
        byte[] raw = rawPublic(pair.getPublic());
        var out = new LinkedHashMap<String,Object>();
        out.put("algorithm", ALGORITHM);
        out.put("keyId", keyId(pair.getPublic()));
        out.put("publicKey", Base64.getEncoder().encodeToString(raw));
        out.put("publicKeyPem", pem(raw));
        var retired = new ArrayList<Map<String,Object>>();
        retiredKeys.forEach((id, key) -> retired.add(Map.of("keyId", id, "publicKey", Base64.getEncoder().encodeToString(key), "publicKeyPem", pem(key))));
        out.put("retiredKeys", retired);
        return out;
    }

    /** The signed claim of one approved version, exactly as signed, for offline verification. */
    public Map<String,Object> signedGrant(Identity who, String strategyId, String version) {
        canRead(who);
        var r = row(who, strategyId, version);
        if (p.text(r, "signature").isBlank()) throw new ApiException(409, "STRATEGY_NOT_APPROVED", "This strategy version has not been approved and signed");
        String claim = p.text(r, "claim");
        var out = new LinkedHashMap<String,Object>();
        out.put("strategyId", p.text(r, "strategy_id"));
        out.put("version", p.text(r, "strategy_version"));
        out.put("signatureAlgorithm", algorithm(r));
        out.put("keyId", json.read(claim).get("keyId"));
        out.put("offlineVerifiable", ALGORITHM.equals(algorithm(r)));
        out.put("keyStatus", ALGORITHM.equals(algorithm(r)) ? keyStatus(r) : null);
        out.put("claim", claim);
        out.put("signature", p.text(r, "signature"));
        return out;
    }

    // ---- activation and rollback ----------------------------------------------------------------------

    void canActivate(Identity who) {
        governance.effective(who).require("OPERATOR", "ADMIN");
        governance.check(who, "strategy.manage", null, null);
    }

    void usable(Map<String,Object> r) {
        if (!p.text(r, "status").equals("APPROVED") || p.text(r, "signature").isBlank()) throw new ApiException(409, "STRATEGY_NOT_APPROVED", "Only an approved, signed strategy version can be activated");
        if (!ALGORITHM.equals(algorithm(r))) throw new ApiException(409, "STRATEGY_RESIGN_REQUIRED", "This version carries a legacy HMAC signature; register a new version and approve it again");
        if (keyStatus(r).equals("untrusted")) throw new ApiException(409, "STRATEGY_RESIGN_REQUIRED", "This version was signed with a key that is no longer trusted; register a new version and approve it again");
        Instant now = Instant.now();
        Object to = PlatformService.col(r, "effective_to");
        if (now.isBefore(Instant.parse(p.text(r, "effective_from"))) || (to != null && !now.isBefore(Instant.parse(to.toString()))))
            throw new ApiException(409, "STRATEGY_NOT_EFFECTIVE", "The strategy version is outside its effective period");
    }

    Map<String,Object> record(Identity who, String strategyId, String version, String operation, String reason, Map<String,Object> active) {
        long seq = active == null ? 1 : ((Number) PlatformService.col(active, "seq")).longValue() + 1;
        String activationId = PlatformService.uuid();
        try {
            p.db.update("INSERT INTO strategy_activations(id,tenant_id,strategy_id,seq,strategy_version,operation,previous_version,actor_subject,reason,created_at) VALUES (?,?,?,?,?,?,?,?,?,?)",
                activationId, who.tenantId(), strategyId, seq, version, operation, active == null ? null : p.text(active, "strategy_version"), who.subject(), reason, PlatformService.now());
        } catch (org.springframework.dao.DataIntegrityViolationException e) {
            throw ApiException.conflict("The active strategy changed concurrently; read it again");
        }
        p.audit(who, operation.equals("ROLLBACK") ? "STRATEGY_ROLLED_BACK" : "STRATEGY_ACTIVATED", strategyId + "@" + version,
            Map.of("activationId", activationId, "previousVersion", active == null ? "" : p.text(active, "strategy_version"), "reason", reason));
        return get(who, strategyId);
    }

    public Map<String,Object> activate(Identity who, String strategyId, Map<String,Object> body) {
        canActivate(who);
        String version = version(required(body, "version")), reason = required(body, "reason");
        return p.tx.execute(tx -> {
            var r = row(who, strategyId, version);
            usable(r);
            var active = activation(who.tenantId(), strategyId);
            if (active != null && p.text(active, "strategy_version").equals(version)) throw ApiException.conflict("This version is already active");
            return record(who, strategyId, version, "ACTIVATE", reason, active);
        });
    }

    public Map<String,Object> rollback(Identity who, String strategyId, Map<String,Object> body) {
        canActivate(who);
        String reason = required(body, "reason");
        return p.tx.execute(tx -> {
            var active = activation(who.tenantId(), id(strategyId));
            if (active == null) throw ApiException.conflict("No active version to roll back from");
            var current = row(who, strategyId, p.text(active, "strategy_version"));
            Object target = PlatformService.col(current, "rollback_to");
            if (target == null || target.toString().isBlank()) throw new ApiException(409, "STRATEGY_ROLLBACK_UNDEFINED", "The active version names no rollbackTo version");
            var r = row(who, strategyId, target.toString());
            usable(r);
            return record(who, strategyId, target.toString(), "ROLLBACK", reason, active);
        });
    }

    // ---- run context ----------------------------------------------------------------------------------

    /** The signed grant for the active version of a strategy, or null when none is active. No user permission check: the run already holds the package. */
    public Map<String,Object> grant(String tenant, String strategyId) {
        var active = activation(tenant, strategyId);
        if (active == null) return null;
        var rows = p.db.queryForList("SELECT * FROM strategy_versions WHERE tenant_id=? AND strategy_id=? AND strategy_version=?", tenant, strategyId, p.text(active, "strategy_version"));
        if (rows.isEmpty() || p.text(rows.getFirst(), "signature").isBlank()) return null;
        var r = rows.getFirst();
        var grant = new LinkedHashMap<String,Object>();
        grant.put("claim", p.text(r, "claim"));
        grant.put("signature", p.text(r, "signature"));
        grant.put("config", json.read(p.text(r, "config_payload")));
        grant.put("status", p.text(r, "status"));
        grant.put("activationId", p.text(active, "id"));
        grant.put("activationOperation", p.text(active, "operation"));
        return grant;
    }
}
