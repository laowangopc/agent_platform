package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import java.nio.charset.StandardCharsets;
import java.security.MessageDigest;
import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.mock.web.MockMultipartFile;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** New contract regressions. Remote engines are stubs, never real-engine qualification. */
@SpringBootTest(properties = {
    "spring.datasource.url=jdbc:h2:mem:core-extension-tests;DB_CLOSE_DELAY=-1",
    "uap.dev-token=extension-test-token-not-production",
    "uap.service-token=extension-service-token-not-production",
    "uap.outbox-enabled=false"
})
class CoreExtensionsIntegrationTest {
    @Autowired PlatformService p;
    @Autowired RunService runs;
    @Autowired TabularImportService tables;
    @Autowired GovernanceService governance;
    @Autowired AssetService assets;
    @Autowired CapabilityResolver capabilities;
    @Autowired ExecutionAuthorizationService authorization;
    @Autowired Json json;
    @Autowired PlatformUserService users;
    @MockitoBean RemoteServices remote;

    final Identity admin = new Identity("extension-tenant", "extension-admin", Set.of("ADMIN"));
    final Identity operator = new Identity("extension-tenant", "extension-operator", Set.of("OPERATOR"));
    static final String PID = "extension-domain", VERSION = "1.0.0";
    static final String READ = "decision.evaluate", WRITE = "fixture.write";

    @BeforeEach void fixtures() {
        for (String table : List.of("tabular_imports", "artifact_revisions", "report_artifacts",
                "approval_bindings", "agent_runs", "mapping_object_ownership", "source_syncs",
                "projection_outbox", "business_objects", "data_snapshots", "deployment_history",
                "package_deployments", "domain_packages", "data_connections", "access_policies", "audit_events")) {
            p.db.update("DELETE FROM " + table);
        }
        reset(remote);
        when(remote.semantic(eq("/validate"), anyMap())).thenReturn(Map.of("valid", true, "consistent", true, "engine", "STUB_CORE_EXTENSIONS"));
        when(remote.semantic(eq("/decide"), anyMap())).thenReturn(Map.of("decisions", List.of(), "engine", Map.of("name", "STUB_CORE_EXTENSIONS")));
        when(remote.semantic(eq("/snapshot"), anyMap())).thenAnswer(inv -> {
            Map<String, Object> body = inv.getArgument(1);
            return Map.of("id", body.get("id"), "status", "READY", "consistent", true, "validation", Map.of("valid", true), "engine", "STUB_CORE_EXTENSIONS");
        });
        when(remote.worker(eq("/packages/validate-definitions"), anyMap())).thenAnswer(inv -> {
            Map<String, Object> body = inv.getArgument(1);
            var pkg = map(body.get("package"));
            var used = new TreeSet<String>();
            for (var skill : list(pkg.get("skills"))) for (Object tool : PlatformService.array(skill.get("toolIds"))) used.add(tool.toString());
            for (var action : list(pkg.get("actions"))) used.add(str(action, "toolId"));
            var specs = new ArrayList<Map<String, Object>>();
            for (String tool : used) {
                if (!Set.of(READ, WRITE).contains(tool)) throw ApiException.bad("Unknown fixture capability");
                specs.add(Map.of("id", tool, "effect", tool.equals(WRITE) ? "write" : "read",
                        "approvalPolicy", tool.equals(WRITE) ? "human" : "none", "configDigest", json.hash("fixture:" + tool)));
            }
            return Map.of("valid", true, "capabilities", specs, "engine", "STUB_CORE_EXTENSIONS");
        });
        when(remote.worker(eq("/execute"), anyMap())).thenAnswer(inv -> new LinkedHashMap<>(Map.of(
                "status", "COMPLETED", "result", Map.of("summary", "Read fixture", "facts", List.of(), "modelUsed", false),
                "reportHtml", "<html><body>Read fixture</body></html>", "evidence", Map.of("testOnly", true))));
        when(remote.worker(eq("/render"), anyMap())).thenAnswer(inv -> renderFixture(inv.getArgument(1)));
    }

    Map<String, Object> pkg() {
        var result = new LinkedHashMap<String, Object>();
        result.put("id", PID); result.put("version", VERSION); result.put("name", "Synthetic extension fixture");
        result.put("ontology", Map.of("turtle", "@prefix ex: <urn:uap:extension-domain:> . ex:Record a <http://www.w3.org/2002/07/owl#Class> .", "shapes", ""));
        result.put("objectTypes", List.of(Map.of("id", "Record", "name", "Record", "fields", List.of(
                Map.of("name", "amount", "type", "number", "required", true), Map.of("name", "label", "type", "string", "required", false)))));
        result.put("seedObjects", List.of(Map.of("type", "Record", "id", "record-1", "values", Map.of("amount", 12, "label", "original"))));
        result.put("rules", List.of()); result.put("tests", List.of());
        result.put("skills", List.of(Map.of("id", "evaluate", "name", "Evaluate", "toolIds", List.of(READ))));
        result.put("agents", List.of(Map.of("id", "analyst", "name", "Analyst", "skillIds", List.of("evaluate"))));
        result.put("report", Map.of("title", "Fixture report", "template", "<html><body>{{ summary }}</body></html>"));
        return result;
    }
    void publish(Map<String, Object> pkg) { p.importPackage(admin, pkg); p.publish(admin, PID, VERSION); p.seed(admin, PID, VERSION); }
    void publish() { publish(pkg()); }
    Map<String, Object> snapshot() { return p.createSnapshot(admin, PID, VERSION); }
    long number(Object value) { return ((Number) value).longValue(); }
    Map<String, Object> renderFixture(Map<String, Object> request) { return Map.of("html", "<html><body>Recovered fixture</body></html>", "templateDigest", json.hash(str(request, "template")), "resultSchemaDigest", json.hash("STUB_COMPLETE_RESULT_SCHEMA"), "resultDigest", json.hash(json.write(map(map(request.get("data")).get("result"))))); }
    long count(String table) { return p.db.queryForObject("SELECT COUNT(*) FROM " + table, Long.class); }
    Map<String, Object> object(String id) { return p.objects(admin, PID, VERSION, "Record").stream().filter(o -> str(o, "id").equals(id)).findFirst().orElseThrow(); }
    @Test void optionalOidcProfileClaimsDoNotPreventDirectoryLoginOrGrantRoles() {
        String external = "missing-profile-" + UUID.randomUUID();
        var upstream = new Identity("extension-identity", external, Set.of("ADMIN"), "https://identity.example.test/realm", null, null);
        var profile = users.ensure(upstream);
        assertEquals("", profile.get("email"));
        assertEquals(external, profile.get("displayName"));
        assertEquals(List.of(), profile.get("roles"));
        assertEquals("JIT_IDP", profile.get("source"));
        assertTrue(users.resolve(upstream).roles().isEmpty());
        assertEquals(profile.get("subject"), users.ensure(upstream).get("subject"));
    }
    Map<String, Object> agentRequest(String sid) { return new LinkedHashMap<>(Map.of("packageId", PID, "version", VERSION, "snapshotId", sid, "agentId", "analyst", "mode", "deterministic", "inputs", Map.of())); }
    Map<String, Object> actionRequest(String sid) { return new LinkedHashMap<>(Map.of("packageId", PID, "version", VERSION, "snapshotId", sid, "actionId", "write-record", "idempotencyKey", "fixture-key-0123456789", "inputs", Map.of())); }
    void publishWriteAction() {
        var pkg = pkg();
        pkg.put("actions", List.of(Map.of("id", "write-record", "name", "Write fixture", "effect", "write", "requiresApproval", true, "toolId", WRITE)));
        publish(pkg);
    }
    String bytesDigest(byte[] bytes) {
        try { return HexFormat.of().formatHex(MessageDigest.getInstance("SHA-256").digest(bytes)); }
        catch (Exception e) { throw new IllegalStateException(e); }
    }
    Map<String, Object> upload(Identity who, List<Map<String, Object>> rows) {
        byte[] bytes = "id,amount,label\nrecord-2,20,uploaded\n".getBytes(StandardCharsets.UTF_8);
        when(remote.workerFile(eq("/tables/parse"), anyString(), any(byte[].class), anyMap())).thenReturn(Map.of(
                "sourceDigest", bytesDigest(bytes), "columns", List.of(Map.of("name", "id"), Map.of("name", "amount"), Map.of("name", "label")),
                "rows", rows, "metadata", Map.of("format", "csv", "testOnly", true)));
        return tables.parse(who, new MockMultipartFile("file", "records.csv", "text/csv", bytes), PID, VERSION, null);
    }
    Map<String, Object> preview(Identity who, String id, String mode, Map<String, Object> fields) {
        return tables.preview(who, id, Map.of("objectType", "Record", "idField", "id", "mode", mode, "fields", fields));
    }
    Map<String, Object> uploadNew(Identity who) { return upload(who, List.of(Map.of("id", "record-2", "amount", "20", "label", "uploaded"))); }

    @Test void anUnlinkedExternalIdentityCannotSupplyItsOwnPlatformRoles(){
        var upstream=new Identity(admin.tenantId(),"unknown-external-"+UUID.randomUUID(),Set.of("ADMIN"),"https://synthetic-idp.example.test/realm");
        assertTrue(users.resolve(upstream).roles().isEmpty());assertTrue(governance.effective(upstream).roles().isEmpty());
        assertThrows(ApiException.class,()->governance.check(upstream,"package.manage",PID,null));
    }
    @Test void legacyLocalExecutionKeepsPersistedOwnerAfterDirectoryLink() {
        publish();
        var legacy=new Identity(admin.tenantId(),"legacy-owner-"+UUID.randomUUID(),Set.of("OPERATOR"));
        var profile=users.ensure(legacy);String directorySubject=str(profile,"subject");
        assertNotEquals(legacy.subject(),directorySubject);
        var captured=snapshot();
        var observed=new java.util.concurrent.atomic.AtomicReference<Map<String,Object>>();
        when(remote.worker(eq("/execute"),anyMap())).thenAnswer(inv->{
            var context=map(map(inv.getArgument(1)).get("context"));observed.set(context);
            var decision=authorization.authorize(str(context,"runId"),context);
            if(!Boolean.TRUE.equals(decision.get("allowed")))throw new ApiException(403,"AUTHORIZATION_REVOKED","Fixture callback refused");
            return new LinkedHashMap<>(Map.of("status","COMPLETED","result",Map.of("summary","Authorized legacy owner","facts",List.of(),"modelUsed",false),"reportHtml","<html>Legacy owner</html>","evidence",Map.of("testOnly",true)));
        });
        var run=runs.create(legacy,agentRequest(str(captured,"id")));String runId=str(run,"id");
        assertEquals(legacy.subject(),str(observed.get(),"subject"));
        assertEquals("COMPLETED",run.get("status"));
        assertEquals(legacy.subject(),p.text(p.one("SELECT subject_id FROM agent_runs WHERE id=?",runId),"subject_id"));
        var inspect=Map.<String,Object>of("tenantId",legacy.tenantId(),"subject",legacy.subject(),"operation","inspect");
        assertEquals(true,authorization.authorize(runId,inspect).get("allowed"));
        var substituted=new LinkedHashMap<>(inspect);substituted.put("subject",directorySubject);
        assertEquals("EXECUTION_OWNER_CHANGED",authorization.authorize(runId,substituted).get("reason"));
        users.update(admin,directorySubject,Map.of("expectedRevision",1,"roles",List.of("REVIEWER")));
        assertEquals(false,authorization.authorize(runId,inspect).get("allowed"));
        users.update(admin,directorySubject,Map.of("expectedRevision",2,"roles",List.of("OPERATOR"),"enabled",false));
        assertEquals(false,authorization.authorize(runId,inspect).get("allowed"));
        assertEquals(legacy.subject(),p.text(p.one("SELECT subject_id FROM agent_runs WHERE id=?",runId),"subject_id"));
    }
    @Test void longRunningCallbacksUseCurrentDirectoryRolesAndEnabledState() {
        publish();var created=users.create(admin,Map.of("subject","callback-"+UUID.randomUUID(),"roles",List.of("OPERATOR"),"identity",Map.of("issuer","https://synthetic-idp.example.test/realm","externalSubject","external-"+UUID.randomUUID())));
        String subject=str(created,"subject");var identity=new Identity(admin.tenantId(),subject,Set.of("OPERATOR"));
        var captured=p.createSnapshot(identity,PID,VERSION);var run=runs.create(identity,agentRequest(str(captured,"id")));String runId=str(run,"id");
        p.db.update("UPDATE agent_runs SET status='RUNNING' WHERE id=?",runId);
        var callback=Map.<String,Object>of("tenantId",identity.tenantId(),"subject",subject);
        assertEquals(true,authorization.authorize(runId,callback).get("allowed"));
        users.update(admin,subject,Map.of("expectedRevision",1,"roles",List.of("REVIEWER")));
        assertEquals(false,authorization.authorize(runId,callback).get("allowed"));
        assertEquals(Set.of("REVIEWER"),governance.effective(identity).roles());
        users.update(admin,subject,Map.of("expectedRevision",2,"roles",List.of("OPERATOR"),"enabled",false));
        assertEquals(false,authorization.authorize(runId,callback).get("allowed"));
        assertTrue(governance.effective(identity).roles().isEmpty());
    }
    @Test void aFormerAdministratorCannotCancelAnotherUsersTaskUsingStaleCallbackRoles() {
        publish();var captured=snapshot();var run=runs.create(admin,agentRequest(str(captured,"id")));String runId=str(run,"id");p.db.update("UPDATE agent_runs SET status='RUNNING' WHERE id=?",runId);
        var created=users.create(admin,Map.of("subject","former-admin-"+UUID.randomUUID(),"roles",List.of("OPERATOR")));
        var callback=Map.<String,Object>of("tenantId",admin.tenantId(),"subject",str(created,"subject"),"operation","cancel","roles",List.of("ADMIN"));
        assertEquals(false,authorization.authorize(runId,callback).get("allowed"));
    }
    @Test void partialFieldImportPreviewNeverReturnsProtectedBeforeValuesOrItsBindingNonce() {
        var pkg=pkg();pkg.put("objectTypes",List.of(Map.of("id","Record","fields",List.of(
            Map.of("name","amount","type","number","required",true),
            Map.of("name","label","type","string","readRoles",List.of("ADMIN"),"writeRoles",List.of("ADMIN"))))));
        pkg.put("seedObjects",List.of(Map.of("type","Record","id","record-1","values",Map.of("amount",12,"label","private-before-marker"))));publish(pkg);
        var parsed=upload(operator,List.of(Map.of("id","record-1","amount","25","label","unused-upload-value")));String importId=str(parsed,"id");
        var first=preview(operator,importId,"upsert",Map.of("amount","amount"));
        assertFalse(json.write(first).contains("private-before-marker"));assertEquals(List.of("label"),list(first.get("objects")).getFirst().get("redactedFields"));
        var stored=p.one("SELECT preview_payload FROM tabular_imports WHERE id=?",importId);String nonce=str(json.read(p.text(stored,"preview_payload")),"_bindingNonce");
        assertFalse(nonce.isBlank());assertFalse(json.write(first).contains(nonce));
        var second=preview(operator,importId,"upsert",Map.of("amount","amount"));assertNotEquals(first.get("digest"),second.get("digest"));assertFalse(json.write(second).contains("private-before-marker"));
        var result=tables.commit(operator,importId,Map.of("expectedDigest",second.get("digest")));assertFalse(json.write(result).contains("private-before-marker"));
        var record=map(object("record-1").get("values"));assertEquals(25,((Number)record.get("amount")).intValue());assertEquals("private-before-marker",record.get("label"));
    }
    @Test void parserDigestMustMatchActualUploadedBytes() {
        publish();
        when(remote.workerFile(eq("/tables/parse"), anyString(), any(byte[].class), anyMap())).thenReturn(Map.of("sourceDigest", "0".repeat(64), "rows", List.of()));
        var error = assertThrows(ApiException.class, () -> tables.parse(admin, new MockMultipartFile("file", "records.csv", "text/csv", new byte[]{1}), PID, VERSION, null));
        assertEquals(502, error.status); assertEquals("TABLE_DIGEST_MISMATCH", error.code);
        assertEquals(0, count("tabular_imports")); assertEquals(1, count("business_objects"));
    }

    @Test void tableCommitUsesPersistedRowsAndBindsSourceAndPreviewDigests() {
        publish(); var parsed = uploadNew(admin); String id = str(parsed, "id");
        var preview = preview(admin, id, "create", Map.of("amount", "amount", "label", "label"));
        assertEquals(true, preview.get("canCommit"));
        var committed = tables.commit(admin, id, Map.of("expectedDigest", preview.get("digest"), "rows", List.of(Map.of("id", "forged", "amount", 999))));
        assertEquals(20, number(map(object("record-2").get("values")).get("amount")));
        assertFalse(p.objects(admin, PID, VERSION, "Record").stream().anyMatch(o -> str(o, "id").equals("forged")));
        var watermark = map(committed.get("sourceWatermark"));
        assertEquals(parsed.get("sourceDigest"), watermark.get("sourceDigest")); assertEquals(preview.get("digest"), watermark.get("previewDigest"));
        assertEquals("READY", map(committed.get("snapshot")).get("status"));
        assertEquals(watermark.get("sourceDigest"), list(map(committed.get("snapshot")).get("sourceSyncs")).getFirst().get("sourceDigest"));
        var repeated = tables.commit(admin, id, Map.of("expectedDigest", preview.get("digest")));
        assertEquals(committed.get("syncId"), repeated.get("syncId")); assertEquals(committed.get("snapshotId"), repeated.get("snapshotId"));
        assertEquals(2, count("business_objects")); assertEquals(1, count("source_syncs")); assertEquals(1, count("data_snapshots"));
        verify(remote, times(1)).workerFile(eq("/tables/parse"), anyString(), any(byte[].class), anyMap());
        verify(remote, times(1)).semantic(eq("/snapshot"), anyMap());
    }

    @Test void stalePreviewDigestCannotCommitARevisedMapping() {
        publish(); String id = str(uploadNew(admin), "id");
        var first = preview(admin, id, "create", Map.of("amount", "amount"));
        var second = preview(admin, id, "create", Map.of("amount", "amount", "label", "label"));
        assertNotEquals(first.get("digest"), second.get("digest"));
        assertEquals(409, assertThrows(ApiException.class, () -> tables.commit(admin, id, Map.of("expectedDigest", first.get("digest")))).status);
        assertEquals(1, count("business_objects")); assertEquals(0, count("source_syncs"));
    }

    @Test void partialUpsertValidatesMergedValuesAndKeepsUnmappedRequiredFields() {
        publish(); String id = str(upload(admin, List.of(Map.of("id", "record-1", "label", "replacement"))), "id");
        var preview = preview(admin, id, "upsert", Map.of("label", "label"));
        assertEquals(true, preview.get("canCommit"));
        tables.commit(admin, id, Map.of("expectedDigest", preview.get("digest")));
        assertEquals(12, number(map(object("record-1").get("values")).get("amount")));
        assertEquals("replacement", map(object("record-1").get("values")).get("label")); assertEquals(2, number(object("record-1").get("revision")));
    }

    @Test void staleObjectCasRollsBackAllRowsAndSnapshotOfTableCommit() {
        publish(); String id = str(upload(admin, List.of(Map.of("id", "record-2", "amount", 20), Map.of("id", "record-1", "amount", 30))), "id");
        var preview = preview(admin, id, "upsert", Map.of("amount", "amount"));
        p.updateObject(admin, PID, VERSION, "Record", "record-1", Map.of("expectedVersion", 1, "values", Map.of("amount", 99)), false);
        assertEquals(409, assertThrows(ApiException.class, () -> tables.commit(admin, id, Map.of("expectedDigest", preview.get("digest")))).status);
        assertEquals(1, count("business_objects")); assertEquals(99, number(map(object("record-1").get("values")).get("amount")));
        assertEquals(0, count("source_syncs")); assertEquals(0, count("data_snapshots"));
    }

    @Test void revocationAfterPreviewPreventsCommitWithoutPartialWrites() {
        publish(); String id = str(uploadNew(operator), "id"); var preview = preview(operator, id, "create", Map.of("amount", "amount"));
        governance.put(admin, operator.subject(), Map.of("expectedRevision", 0, "policy", Map.of("enabled", true, "roles", List.of("OPERATOR"), "deniedActions", List.of("data.read"))));
        assertEquals(403, assertThrows(ApiException.class, () -> tables.commit(operator, id, Map.of("expectedDigest", preview.get("digest")))).status);
        assertEquals(1, count("business_objects")); assertEquals(0, count("source_syncs")); assertEquals(0, count("data_snapshots"));
    }

    @Test void objectCasAndCurrentRoleIntersectionPreventStaleOrRevokedUpdates() {
        publish();
        p.updateObject(operator, PID, VERSION, "Record", "record-1", Map.of("expectedVersion", 1, "values", Map.of("amount", 21)), false);
        assertEquals(409, assertThrows(ApiException.class, () -> p.updateObject(operator, PID, VERSION, "Record", "record-1", Map.of("expectedVersion", 1, "values", Map.of("amount", 22)), false)).status);
        governance.put(admin, operator.subject(), Map.of("expectedRevision", 0, "policy", Map.of("enabled", true, "roles", List.of("REVIEWER"))));
        assertEquals(403, assertThrows(ApiException.class, () -> p.updateObject(operator, PID, VERSION, "Record", "record-1", Map.of("expectedVersion", 2, "values", Map.of("amount", 23)), false)).status);
        assertTrue(governance.effective(operator).roles().isEmpty()); assertEquals(21, number(map(object("record-1").get("values")).get("amount")));
    }

    @Test void publishedPayloadAndCapabilityManifestRemainImmutableAfterRegistryChange() {
        publish(); var before = p.packageData(admin, PID, VERSION); String storedValidation = p.text(p.packageRow(admin, PID, VERSION), "validation");
        assertFalse(list(map(before.get("validation")).get("capabilityManifest")).isEmpty());
        var changed = pkg(); changed.put("name", "Changed published name");
        assertEquals(409, assertThrows(ApiException.class, () -> p.updateDraft(admin, PID, VERSION, Map.of("expectedDigest", before.get("digest"), "package", changed))).status);
        when(remote.worker(eq("/packages/validate-definitions"), anyMap())).thenReturn(Map.of("valid", true, "capabilities", List.of(Map.of("id", READ, "effect", "read", "configDigest", json.hash("changed registry")))));
        assertEquals(409, assertThrows(ApiException.class, () -> p.validatePackage(admin, PID, VERSION)).status);
        var after = p.packageData(admin, PID, VERSION);
        assertEquals(before.get("digest"), after.get("digest")); assertEquals(before.get("name"), after.get("name"));
        assertEquals(storedValidation, p.text(p.packageRow(admin, PID, VERSION), "validation")); assertEquals("PUBLISHED", after.get("status"));
    }

    @Test void connectionRevisionPinnedByCapabilityCannotBeSilentlyRefreshed() {
        assets.saveConnection(admin, null, Map.of("id", "fixture-source", "name", "Fixture source", "adapter", "http", "scope", "personal", "config", Map.of("url", "https://example.invalid/read", "effect", "read")), true);
        var pkg = pkg(); pkg.put("capabilityBindings", List.of(Map.of("id", READ, "connectionId", "fixture-source", "connectionRevision", 1, "effect", "read"))); publish(pkg);
        assets.saveConnection(admin, "fixture-source", Map.of("expectedRevision", 1, "name", "Changed source", "adapter", "http", "scope", "personal", "config", Map.of("url", "https://example.invalid/changed", "effect", "read")), false);
        assertEquals(true, p.validatePackage(admin, PID, VERSION).get("valid"));
        var pinned = list(p.rawPackage(admin, PID, VERSION).get("capabilityBindings")).getFirst();
        assertEquals(1, number(pinned.get("connectionRevision")));
        assertEquals("https://example.invalid/read", capabilities.resolveBinding(admin, pinned, false).get("url"));
        capabilities.history.revoke(admin, "fixture-source", 1);
        assertThrows(ApiException.class, () -> p.validatePackage(admin, PID, VERSION));
    }

    @Test void readOnlyRecoveryCancelsOldRunAndCreatesNewExecutionWithoutWrites() {
        publish(); String sid = str(snapshot(), "id");
        when(remote.worker(eq("/execute"), anyMap())).thenThrow(new ApiException(503, "MODEL_NOT_CONFIGURED", "Fixture failure"));
        var failed = runs.create(admin, agentRequest(sid)); assertEquals("FAILED", failed.get("status"));
        clearInvocations(remote);
        doReturn(Map.of("status", "COMPLETED", "result", Map.of("summary", "Recovered read"), "reportHtml", "<html>Recovered read</html>", "evidence", Map.of())).when(remote).worker(eq("/execute"), anyMap());
        var response = runs.recover(admin, str(failed, "id"), Map.of("expectedRevision", failed.get("revision"))); var recovered = map(response.get("recoveredRun"));
        assertNotEquals(failed.get("id"), recovered.get("id")); assertEquals("COMPLETED", recovered.get("status")); assertEquals("CANCELLED", runs.get(admin, str(failed, "id")).get("status"));
        var saved = json.read(p.text(runs.row(admin, str(recovered, "id")), "request_payload")); assertEquals(failed.get("id"), saved.get("recoveredFrom"));
        assertEquals(false, authorization.authorize(str(failed, "id"), Map.of("tenantId", admin.tenantId(), "subject", admin.subject())).get("allowed"));
        verify(remote, times(1)).worker(eq("/execute"), anyMap()); verify(remote, never()).worker(eq("/actions/execute"), anyMap());
        assertEquals(1, count("business_objects")); assertEquals(1, number(object("record-1").get("revision")));
    }

    @Test void staleRecoveryRevisionAndRevokedIdentityCannotStartAnotherExecution() {
        publish(); when(remote.worker(eq("/execute"), anyMap())).thenThrow(new ApiException(503, "MODEL_NOT_CONFIGURED", "Fixture failure"));
        var failed = runs.create(operator, agentRequest(str(snapshot(), "id"))); clearInvocations(remote);
        assertEquals(409, assertThrows(ApiException.class, () -> runs.recover(operator, str(failed, "id"), Map.of("expectedRevision", number(failed.get("revision")) - 1))).status);
        governance.put(admin, operator.subject(), Map.of("expectedRevision", 0, "policy", Map.of("enabled", false)));
        assertEquals(403, assertThrows(ApiException.class, () -> runs.recover(operator, str(failed, "id"), Map.of("expectedRevision", failed.get("revision")))).status);
        verify(remote, never()).worker(eq("/execute"), anyMap());
    }

    Map<String, Object> approvedAction(String sid) {
        var created = runs.action(admin, actionRequest(sid));
        runs.approve(admin, str(created, "id"), Map.of("expectedRevision", created.get("revision"), "decision", "approve"));
        return runs.resume(admin, str(created, "id"));
    }
    void actionReceiptStub() {
        when(remote.worker(eq("/actions/execute"), anyMap())).thenAnswer(inv -> new LinkedHashMap<>(Map.of(
                "status", "COMPLETED", "result", Map.of("receiptId", "fixture-receipt-1"),
                "evidence", Map.of("testOnly", true, "externalEffect", "STUB_CONFIRMED"))));
    }

    @Test void confirmedReceiptIsCheckpointedBeforeRenderAndRecoveryOnlyRenders() {
        publishWriteAction(); actionReceiptStub();
        when(remote.worker(eq("/render"), anyMap())).thenAnswer(inv -> {
            var savedRow = p.one("SELECT result_payload FROM agent_runs WHERE tenant_id=? AND package_id=? AND status='RUNNING'", admin.tenantId(), PID);
            var receipt = map(json.read(p.text(savedRow, "result_payload")).get("actionReceipt"));
            assertEquals("COMPLETED", receipt.get("status")); assertEquals("fixture-receipt-1", map(receipt.get("result")).get("receiptId"));
            throw new ApiException(502, "TEMPLATE_FAILURE", "Fixture renderer unavailable");
        });
        var failed = approvedAction(str(snapshot(), "id"));
        assertEquals("FAILED", failed.get("status")); assertEquals(true, failed.get("reportGenerationFailed")); assertEquals("COMPLETED", map(failed.get("actionReceipt")).get("status"));
        clearInvocations(remote);
        doAnswer(inv -> renderFixture(inv.getArgument(1))).when(remote).worker(eq("/render"), anyMap());
        var recovered = runs.recover(admin, str(failed, "id"), Map.of("expectedRevision", failed.get("revision")));
        assertEquals(failed.get("id"), recovered.get("id")); assertEquals("COMPLETED", recovered.get("status")); assertFalse(str(recovered, "artifactId").isBlank());
        verify(remote, times(1)).worker(eq("/render"), anyMap()); verify(remote, never()).worker(eq("/actions/execute"), anyMap()); verify(remote, never()).worker(eq("/execute"), anyMap()); verify(remote, never()).semantic(eq("/decide"), anyMap());
        var evidence = json.read(p.text(runs.artifact(admin, str(recovered, "artifactId")), "evidence"));
        assertEquals(false, map(evidence.get("recovery")).get("businessWriteReplayed")); assertEquals(failed.get("actionReceipt"), recovered.get("actionReceipt"));
    }

    @Test void failedReceiptReportRecoveryRetainsReceiptForAnotherAttempt() {
        publishWriteAction(); actionReceiptStub();
        when(remote.worker(eq("/render"), anyMap())).thenThrow(new ApiException(502, "TEMPLATE_FAILURE", "Fixture render failure"));
        var failed = approvedAction(str(snapshot(), "id")); clearInvocations(remote);
        var retried = runs.recover(admin, str(failed, "id"), Map.of("expectedRevision", failed.get("revision")));
        assertEquals("FAILED", retried.get("status")); assertEquals(failed.get("actionReceipt"), retried.get("actionReceipt")); assertEquals(true, retried.get("reportGenerationFailed"));
        assertTrue(number(retried.get("revision")) > number(failed.get("revision"))); assertEquals(0, count("report_artifacts"));
        verify(remote, times(1)).worker(eq("/render"), anyMap()); verify(remote, never()).worker(eq("/actions/execute"), anyMap());
    }

    @Test void unknownWriteEffectCannotBeAutomaticallyReplayed() {
        publishWriteAction();
        when(remote.worker(eq("/actions/execute"), anyMap())).thenThrow(new ApiException(503, "SERVICE_UNAVAILABLE", "Fixture transport lost after dispatch"));
        var uncertain = approvedAction(str(snapshot(), "id")); assertEquals("UNKNOWN_EFFECT", uncertain.get("status")); clearInvocations(remote);
        var error = assertThrows(ApiException.class, () -> runs.recover(admin, str(uncertain, "id"), Map.of("expectedRevision", uncertain.get("revision"))));
        assertEquals(409, error.status); assertEquals("WRITE_RECONCILIATION_REQUIRED", error.code);
        verify(remote, never()).worker(eq("/actions/execute"), anyMap()); verify(remote, never()).worker(eq("/render"), anyMap());
    }

    @Test void interruptedWriteWithoutReceiptBecomesUnknownRatherThanReplayed() {
        publishWriteAction(); var pending = runs.action(admin, actionRequest(str(snapshot(), "id")));
        p.db.update("UPDATE agent_runs SET status='RUNNING',revision=revision+1 WHERE id=?", pending.get("id"));
        var interrupted = runs.get(admin, str(pending, "id")); clearInvocations(remote);
        var unknown = runs.recover(admin, str(interrupted, "id"), Map.of("expectedRevision", interrupted.get("revision")));
        assertEquals("UNKNOWN_EFFECT", unknown.get("status")); assertEquals(interrupted.get("id"), unknown.get("id"));
        verify(remote, never()).worker(eq("/actions/execute"), anyMap()); verify(remote, never()).worker(eq("/render"), anyMap());
    }

    @Test void snapshotRetryReusesOriginalInputWithoutReplayingBusinessMutations() {
        publish(); doThrow(new ApiException(503, "SERVICE_UNAVAILABLE", "Fixture projection failure")).when(remote).semantic(eq("/snapshot"), anyMap());
        var failed = snapshot(); assertEquals("FAILED", failed.get("status")); String sid = str(failed, "id");
        String turtle = p.text(p.one("SELECT turtle FROM data_snapshots WHERE id=?", sid), "turtle"); clearInvocations(remote);
        doAnswer(inv -> {
            Map<String, Object> body = inv.getArgument(1); assertEquals(sid, body.get("id")); assertEquals(turtle, body.get("turtle"));
            return Map.of("status", "READY", "consistent", true, "validation", Map.of("valid", true));
        }).when(remote).semantic(eq("/snapshot"), anyMap());
        var ready = p.retrySnapshot(admin, sid); assertEquals("READY", ready.get("status")); assertEquals(failed.get("digest"), ready.get("digest"));
        assertEquals(1, count("data_snapshots")); assertEquals(1, count("business_objects")); assertEquals(1, number(object("record-1").get("revision")));
        verify(remote, times(1)).semantic(eq("/snapshot"), anyMap()); verify(remote, never()).worker(anyString(), anyMap());
        assertEquals(409, assertThrows(ApiException.class, () -> p.retrySnapshot(admin, sid)).status);
    }

    @Test void snapshotRetryRejectsTamperedPersistedInput() {
        publish(); doThrow(new ApiException(503, "SERVICE_UNAVAILABLE", "Fixture failure")).when(remote).semantic(eq("/snapshot"), anyMap());
        var failed = snapshot(); String sid = str(failed, "id");
        p.db.update("UPDATE data_snapshots SET turtle=? WHERE id=?", "# changed persisted projection input", sid); clearInvocations(remote);
        assertEquals(409, assertThrows(ApiException.class, () -> p.retrySnapshot(admin, sid)).status);
        verify(remote, never()).semantic(eq("/snapshot"), anyMap()); assertEquals("FAILED", p.snapshot(admin, sid).get("status"));
    }

    @Test void reportResultSchemaReachesRendererAndArtifactBindsEveryVersion() {
        var pkg = pkg(); var schema = Map.<String, Object>of("type", "object", "required", List.of("receiptId"), "properties", Map.of("receiptId", Map.of("type", "string")));
        var report = new LinkedHashMap<>(map(pkg.get("report"))); report.put("resultSchema", schema); pkg.put("report", report);
        pkg.put("actions", List.of(Map.of("id", "write-record", "name", "Write fixture", "effect", "write", "requiresApproval", true, "toolId", WRITE)));
        publish(pkg); actionReceiptStub();
        doAnswer(inv -> { Map<String, Object> body = inv.getArgument(1); assertEquals(schema, body.get("resultSchema")); var result = map(map(body.get("data")).get("result")); assertEquals("fixture-receipt-1", result.get("receiptId")); for (String field : List.of("summary", "facts", "decisions", "citations", "limitations", "modelUsed")) assertTrue(result.containsKey(field)); return renderFixture(body); }).when(remote).worker(eq("/render"), anyMap());
        var snap = snapshot(); var run = approvedAction(str(snap, "id")); assertEquals("COMPLETED", run.get("status"));
        var evidence = json.read(p.text(runs.artifact(admin, str(run, "artifactId")), "evidence"));
        assertEquals(snap.get("packageDigest"), evidence.get("packageDigest")); assertEquals(snap.get("digest"), evidence.get("snapshotDigest")); assertEquals(snap.get("id"), evidence.get("snapshotId"));
        assertEquals(json.hash(str(report, "template")), evidence.get("templateDigest")); assertEquals(json.hash("STUB_COMPLETE_RESULT_SCHEMA"), evidence.get("resultSchemaDigest")); assertFalse(str(evidence, "resultDigest").isBlank());
        clearInvocations(remote);
        var revised = assets.revise(admin, str(run, "artifactId"), Map.of("expectedRevision", 1, "editorialNote", "Presentation note", "data", Map.of(), "note", "Fixture revision"));
        assertEquals(2, number(revised.get("revision")));
        var revisionEvidence = json.read(p.text(assets.artifact(admin, str(run, "artifactId"), 2), "evidence"));
        assertEquals(evidence.get("resultSchemaDigest"), revisionEvidence.get("resultSchemaDigest")); assertEquals(evidence.get("snapshotDigest"), revisionEvidence.get("snapshotDigest"));
        verify(remote, times(1)).worker(eq("/render"), anyMap()); verify(remote, never()).worker(eq("/actions/execute"), anyMap());
    }

    Map<String, Object> cancellableRun(boolean workflow, String status) {
        publish(); var completed = runs.create(admin, agentRequest(str(snapshot(), "id"))); String run = str(completed, "id");
        var request = json.read(p.text(runs.row(admin, run), "request_payload"));
        if (workflow) { request.put("kind", "workflow"); request.put("workflowId", "fixture-workflow"); }
        p.db.update("UPDATE agent_runs SET status=?,request_payload=?,result_payload='{}',artifact_id='',revision=revision+1 WHERE id=?", status, json.write(request), run);
        if (workflow) when(remote.workerGet(startsWith("/workflows/" + run + "?"))).thenReturn(Map.of("status", "RUNNING"));
        clearInvocations(remote); return runs.view(runs.row(admin, run));
    }
    long cancellationAuditCount() { return p.db.queryForObject("SELECT COUNT(*) FROM audit_events WHERE action_name LIKE 'RUN_CANCELLATION%'", Long.class); }

    @Test void ordinaryCancellationUsesRevisionAndRecordsNoBusinessRollback() {
        var pending = cancellableRun(false, "WAITING_APPROVAL"); String run = str(pending, "id");
        var cancelled = runs.cancel(admin, run, Map.of("expectedRevision", pending.get("revision"), "reason", "Fixture stop"));
        assertEquals("CANCELLED", cancelled.get("status")); assertEquals(number(pending.get("revision")) + 1, number(cancelled.get("revision")));
        var cancellation = map(cancelled.get("cancellation")); assertEquals("Fixture stop", cancellation.get("reason"));
        assertEquals(false, cancellation.get("externalEffectsReversed")); assertEquals("NOT_APPLICABLE", cancellation.get("delivery"));
        assertEquals(1, cancellationAuditCount()); verify(remote, never()).worker(anyString(), anyMap());
    }

    @Test void cancellationWithoutClientRevisionStillChecksObservedState() {
        var pending = cancellableRun(false, "RUNNING");
        assertEquals("CANCELLED", runs.cancel(admin, str(pending, "id"), Map.of()).get("status"));
    }

    @Test void staleCancellationAndTerminalCancellationDoNotProduceSuccessAudits() {
        var pending = cancellableRun(false, "RUNNING"); String run = str(pending, "id");
        var stale = assertThrows(ApiException.class, () -> runs.cancel(admin, run, Map.of("expectedRevision", number(pending.get("revision")) - 1)));
        assertEquals(409, stale.status); assertEquals("RUN_CANCELLATION_CONFLICT", stale.code); assertEquals(0, cancellationAuditCount());
        p.db.update("UPDATE agent_runs SET status='COMPLETED',revision=revision+1 WHERE id=?", run);
        var terminal = assertThrows(ApiException.class, () -> runs.cancel(admin, run, Map.of()));
        assertEquals(409, terminal.status); assertTrue(terminal.getMessage().contains("status=COMPLETED")); assertEquals(0, cancellationAuditCount());
        assertEquals("COMPLETED", runs.get(admin, run).get("status"));
    }

    @Test void completionBetweenCancellationReadAndCommitCannotBeOverwritten() {
        var pending = cancellableRun(false, "RUNNING"); String run = str(pending, "id");
        var interleaved = new RunService(p, remote, json, governance, authorization) {
            boolean interleave = true;
            @Override public Map<String, Object> row(Identity who, String id) {
                var observed = super.row(who, id);
                if (interleave) { interleave = false; p.db.update("UPDATE agent_runs SET status='COMPLETED',revision=revision+1,result_payload=? WHERE id=?", json.write(Map.of("result", Map.of("summary", "Completed concurrently"))), id); }
                return observed;
            }
        };
        var conflict = assertThrows(ApiException.class, () -> interleaved.cancel(admin, run, Map.of("expectedRevision", pending.get("revision"))));
        assertEquals(409, conflict.status); assertEquals("RUN_CANCELLATION_CONFLICT", conflict.code); assertEquals(0, cancellationAuditCount());
        var completed = runs.get(admin, run); assertEquals("COMPLETED", completed.get("status"));
        assertEquals("Completed concurrently", map(completed.get("result")).get("summary"));
    }

    @Test void workflowCancellationIsDurablyPendingBeforeSendingAndAwaitsTerminalConfirmation() {
        var pending = cancellableRun(true, "RUNNING"); String run = str(pending, "id");
        when(remote.worker(eq("/workflows/" + run + "/cancel"), anyMap())).thenAnswer(inv -> {
            var row = runs.row(admin, run); assertEquals("CANCEL_REQUESTED", p.text(row, "status"));
            assertEquals("PENDING", map(json.read(p.text(row, "result_payload")).get("cancellation")).get("delivery"));
            Map<String, Object> body = inv.getArgument(1); assertEquals(admin.tenantId(), body.get("tenantId")); assertEquals(admin.subject(), body.get("subject"));
            return Map.of("status", "CANCELLING");
        });
        var requested = runs.cancel(admin, run, Map.of("expectedRevision", pending.get("revision")));
        assertEquals("CANCEL_REQUESTED", requested.get("status")); assertEquals("ACCEPTED", map(requested.get("cancellation")).get("delivery"));
        when(remote.workerGet(startsWith("/workflows/" + run + "?"))).thenReturn(Map.of("status", "CANCELLED", "evidence", Map.of("testOnly", true)));
        assertEquals("CANCELLED", runs.get(admin, run).get("status"));
        verify(remote, times(1)).worker(eq("/workflows/" + run + "/cancel"), anyMap());
    }

    @Test void unconfirmedWorkflowCancellationCanRetryUsingLatestRevision() {
        var pending = cancellableRun(true, "RUNNING"); String run = str(pending, "id"); String path = "/workflows/" + run + "/cancel";
        when(remote.worker(eq(path), anyMap())).thenThrow(new ApiException(503, "SERVICE_UNAVAILABLE", "Fixture signal outcome unknown"));
        var uncertain = runs.cancel(admin, run, Map.of("expectedRevision", pending.get("revision")));
        assertEquals("CANCEL_REQUESTED", uncertain.get("status")); assertEquals("UNCONFIRMED", map(uncertain.get("cancellation")).get("delivery"));
        assertEquals("SERVICE_UNAVAILABLE", map(uncertain.get("cancellation")).get("code"));
        assertEquals(409, assertThrows(ApiException.class, () -> runs.cancel(admin, run, Map.of("expectedRevision", pending.get("revision")))).status);
        doReturn(Map.of("status", "CANCELLING")).when(remote).worker(eq(path), anyMap());
        var accepted = runs.cancel(admin, run, Map.of("expectedRevision", uncertain.get("revision")));
        assertEquals("CANCEL_REQUESTED", accepted.get("status")); assertEquals("ACCEPTED", map(accepted.get("cancellation")).get("delivery"));
        assertFalse(map(accepted.get("cancellation")).containsKey("code")); verify(remote, times(2)).worker(eq(path), anyMap());
    }

    @Test void completionDuringWorkflowSignalKeepsConfirmedTerminalPayload() {
        var pending = cancellableRun(true, "RUNNING"); String run = str(pending, "id");
        when(remote.worker(eq("/workflows/" + run + "/cancel"), anyMap())).thenAnswer(inv -> {
            p.db.update("UPDATE agent_runs SET status='COMPLETED',revision=revision+1,result_payload=? WHERE id=?", json.write(Map.of("result", Map.of("summary", "Workflow completed concurrently"))), run);
            return Map.of("status", "CANCELLING");
        });
        var completed = runs.cancel(admin, run, Map.of("expectedRevision", pending.get("revision")));
        assertEquals("COMPLETED", completed.get("status")); assertEquals("Workflow completed concurrently", map(completed.get("result")).get("summary"));
        var event = p.one("SELECT details FROM audit_events WHERE resource_id=? AND action_name='RUN_CANCELLATION_ACCEPTED'", run);
        assertEquals(false, json.read(p.text(event, "details")).get("appliedToCurrentAttempt")); verify(remote, never()).workerGet(anyString());
    }

    @Test void delayedOlderSignalCannotOverwriteNewerCancellationDelivery() {
        var pending = cancellableRun(true, "RUNNING"); String run = str(pending, "id"); var calls = new java.util.concurrent.atomic.AtomicInteger();
        when(remote.worker(eq("/workflows/" + run + "/cancel"), anyMap())).thenAnswer(inv -> {
            if (calls.incrementAndGet() == 1) {
                var current = runs.view(runs.row(admin, run));
                runs.cancel(admin, run, Map.of("expectedRevision", current.get("revision"), "reason", "Newer attempt"));
                throw new ApiException(503, "SERVICE_UNAVAILABLE", "Older response arrived later");
            }
            return Map.of("status", "CANCELLING");
        });
        var result = runs.cancel(admin, run, Map.of("expectedRevision", pending.get("revision"), "reason", "Older attempt"));
        assertEquals("CANCEL_REQUESTED", result.get("status")); assertEquals("ACCEPTED", map(result.get("cancellation")).get("delivery"));
        assertEquals("Newer attempt", map(result.get("cancellation")).get("reason")); assertFalse(map(result.get("cancellation")).containsKey("code")); assertEquals(2, calls.get());
        var event = p.one("SELECT details FROM audit_events WHERE resource_id=? AND action_name='RUN_CANCELLATION_UNCONFIRMED'", run);
        assertEquals(false, json.read(p.text(event, "details")).get("appliedToCurrentAttempt"));
    }

    @Test void workflowRefreshFailureCannotReplaceConcurrentTerminalPayload() {
        var pending = cancellableRun(true, "RUNNING"); String run = str(pending, "id");
        when(remote.workerGet(startsWith("/workflows/" + run + "?"))).thenAnswer(inv -> {
            p.db.update("UPDATE agent_runs SET status='COMPLETED',revision=revision+1,result_payload=? WHERE id=?", json.write(Map.of("result", Map.of("summary", "Confirmed terminal result"))), run);
            throw new ApiException(503, "SERVICE_UNAVAILABLE", "Stale refresh failed");
        });
        var completed = runs.get(admin, run); assertEquals("COMPLETED", completed.get("status"));
        assertEquals("Confirmed terminal result", map(completed.get("result")).get("summary")); assertTrue(map(completed.get("error")).isEmpty());
    }

    @Test void rendererCannotClaimADifferentTemplateDigest() {
        publish();
        doReturn(Map.of("html", "<html>Invalid binding</html>", "templateDigest", "0".repeat(64), "resultSchemaDigest", json.hash("schema"), "resultDigest", json.hash("result"))).when(remote).worker(eq("/render"), anyMap());
        var error = assertThrows(ApiException.class, () -> runs.renderReport(p.rawPackage(admin, PID, VERSION), Map.of("result", Map.of()), Map.of()));
        assertEquals(502, error.status); assertEquals("REPORT_TEMPLATE_BINDING_MISMATCH", error.code);
    }
}
