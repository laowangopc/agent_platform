package io.uap.banking;
import io.uap.core.*;
import io.uap.core.spi.ExtensionRuns;
import io.uap.core.spi.ExtensionStore;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import java.util.*;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.ObjectProvider;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/** Channel-neutral invocation: channels, end-user binding, isolation, idempotency, channel admin and V29 data copy. */
@SpringBootTest(classes=CoreApplication.class,properties = {"spring.datasource.url=jdbc:h2:mem:agent-invocation;DB_CLOSE_DELAY=-1", "uap.dev-token=invocation-test-only",
        "uap.service-token=invocation-test-internal", "uap.outbox-enabled=false"})
class AgentInvocationTest {

    static final String TENANT = "invocation-test";

    @Autowired PlatformService platform;@Autowired ExtensionStore p;
    @Autowired Json json;
    @MockitoBean RemoteServices remote;

    Identity admin = new Identity(TENANT, "platform-admin", Set.of("ADMIN"));
    Identity app = new Identity(TENANT, "service-mobile-bank", Set.of("ADMIN"));
    Map<String, Object> grant;
    BankingService bank;
    ExternalBankingService external;
    HarnessService harness;
    BusinessApplicationService business;
    RunService runs;
    EnvironmentBindingService env;
    BankBusinessSubject subjects;
    AgentChannelService channels;
    AgentInvocationService service;

    static <T> ObjectProvider<T> provider(T value) {
        return new ObjectProvider<>() {
            @Override public T getObject() { return value; }
            @Override public T getObject(Object... args) { return value; }
            @Override public T getIfAvailable() { return value; }
            @Override public T getIfUnique() { return value; }
        };
    }

    @BeforeEach
    void setup() {
        for (String table : List.of("agent_turns", "agent_sessions", "agent_channels", "platform_assets")) {
            p.jdbc().update("DELETE FROM " + table + " WHERE tenant_id=?", TENANT);
        }
        grant = new LinkedHashMap<>(Map.of("applicationId", "mobile-bank", "enabled", true, "revision", "1", "expiresAt", "2099-01-01T00:00:00Z",
                "userCustomers", new LinkedHashMap<>(Map.of("user-A", "C1", "user-B", "C2"))));
        subjects = new BankBusinessSubject(p, json) {
            @Override Map<String, Object> config() {
                return Map.of("tenantId", TENANT, "packageId", "_platform", "packageVersion", "0.0.0", "externalApplications", Map.of(app.subject(), grant));
            }
        };
        bank = mock(BankingService.class);
        external = mock(ExternalBankingService.class);
        harness = mock(HarnessService.class);
        business = mock(BusinessApplicationService.class);
        runs = mock(RunService.class);
        env = mock(EnvironmentBindingService.class);
        when(env.environmentId()).thenReturn("test-live");
        when(business.apps(any())).thenReturn(List.of());
        when(env.released(any(), eq("_platform"))).thenReturn(Map.of("id", "_platform", "version", "0.0.0", "metadata",
                Map.of("taskContract", "product-recommendation/1"), "agents", List.of(Map.of("id", "wealth-loan-recommender", "name", "产品助手"))));
        when(bank.customer(any())).thenReturn("C9");
        when(bank.config()).thenReturn(Map.of("packageId", "_platform", "packageVersion", "0.0.0"));
        when(bank.create(any(), any())).thenReturn(Map.of("id", "wb-source", "revision", 1));
        when(bank.session(any(), any())).thenReturn(Map.of("id", "wb-source", "revision", 1));
        when(external.create(any(), any())).thenAnswer(call -> Map.of("id", "ext-" + str(call.getArgument(1), "userId")));
        when(external.session(any(), any(), any())).thenReturn(Map.of("revision", 1));
        var bindings = new EndUserBindings(List.of(subjects));
        channels = new AgentChannelService(platform, json, bindings);
        var adapters = List.<AgentAdapter>of(new HarnessAgentAdapter(platform, business, harness),
                new BankingAgentAdapter(p, json, bank, env, provider(external), provider(subjects)));
        service = new AgentInvocationService(platform, runs, env, json, channels, bindings, adapters);
    }

    Map<String, Object> register(String binding, List<String> agents) {
        return channels.put(admin, "mobile-bank", new LinkedHashMap<>(Map.of("name", "手机银行", "principal", app.subject(), "agents", agents,
                "endUserBinding", binding)));
    }

    AgentCaller user(String endUser) {
        return service.caller(app, "mobile-bank", endUser);
    }

    Map<String, Object> open(String endUser, String client) {
        return service.create(user(endUser), Map.of("agentKey", "bank:recommendation", "clientSessionId", client));
    }

    void stubRun(String rid) {
        when(runs.get(any(), eq(rid))).thenReturn(Map.of("id", rid, "status", "COMPLETED", "result", Map.of("summary", "完成")));
        when(runs.row(any(), eq(rid))).thenReturn(Map.of("subject_id", app.subject(), "result_payload", "{}"));
    }

    @Test
    void namedChannelMustBeRegisteredForThisPrincipalAndActive() {
        assertEquals("CHANNEL_NOT_REGISTERED", assertThrows(ApiException.class, () -> service.caller(app, "mobile-bank", "user-A")).code);
        register("bank-customer", List.of("*"));
        var other = new Identity(TENANT, "another-app", Set.of("ADMIN"));
        assertEquals("CHANNEL_PRINCIPAL_MISMATCH", assertThrows(ApiException.class, () -> service.caller(other, "mobile-bank", "user-A")).code);
        channels.put(admin, "mobile-bank", new LinkedHashMap<>(Map.of("name", "手机银行", "principal", app.subject(), "agents", List.of("*"),
                "endUserBinding", "bank-customer", "status", "DISABLED", "expectedRevision", 1)));
        assertEquals("CHANNEL_DISABLED", assertThrows(ApiException.class, () -> service.caller(app, "mobile-bank", "user-A")).code);
    }

    @Test
    void endUserIsRequiredExactlyWhenTheChannelBindsOne() {
        assertEquals(400, assertThrows(ApiException.class, () -> service.caller(admin, null, "user-A")).status);
        register("bank-customer", List.of("*"));
        assertEquals("END_USER_REQUIRED", assertThrows(ApiException.class, () -> service.caller(app, "mobile-bank", null)).code);
        assertEquals(403, assertThrows(ApiException.class, () -> service.caller(app, "mobile-bank", "unknown-user")).status);
        assertEquals("C1", user("user-A").endUser().get("customerId"));
    }

    @Test
    void channelAllowListAndAdapterBindingDecideTheCatalog() {
        when(business.apps(any())).thenReturn(List.of(Map.of("id", "biz", "version", "1.0.0", "agentId", "a", "agentName", "业务员工", "readiness", Map.of("ready", true))));
        when(business.latestPackage(any(), eq("biz"))).thenReturn(Map.of("businessApp", Map.of("mode", "model", "agentId", "a"), "agents", List.of(Map.of("id", "a"))));
        var workbenchKeys = list(service.agents(service.caller(admin, null, null), "", 0).get("items")).stream().map(r -> str(r, "key")).toList();
        assertEquals(List.of("app:biz", "bank:recommendation"), workbenchKeys);
        register("bank-customer", List.of("*"));
        var endUserKeys = list(service.agents(user("user-A"), "", 0).get("items")).stream().map(r -> str(r, "key")).toList();
        assertEquals(List.of("bank:recommendation"), endUserKeys, "Harness agents run as the caller and are not offered for end users");
        channels.put(admin, "mobile-bank", new LinkedHashMap<>(Map.of("name", "手机银行", "principal", app.subject(), "agents", List.of("app:biz"),
                "endUserBinding", "bank-customer", "expectedRevision", 1)));
        assertTrue(list(service.agents(user("user-A"), "", 0).get("items")).isEmpty());
        assertEquals(404, assertThrows(ApiException.class, () -> open("user-A", "s1")).status);
    }

    @Test
    void sessionsAreIsolatedPerEndUserAndPerChannel() {
        register("bank-customer", List.of("*"));
        var a = open("user-A", "same-client");
        var b = open("user-B", "same-client");
        assertNotEquals(a.get("id"), b.get("id"));
        verify(external).create(eq(app), argThat(body -> "user-A".equals(body.get("userId"))));
        assertEquals(404, assertThrows(ApiException.class, () -> service.get(user("user-B"), str(a, "id"))).status);
        assertEquals(1, list(service.sessions(user("user-A"), "", 0).get("items")).size());
        var workbench = service.create(service.caller(admin, null, null), Map.of("agentKey", "bank:recommendation", "clientSessionId", "same-client"));
        assertTrue(str(workbench, "id").startsWith("chat-"));
        assertEquals(404, assertThrows(ApiException.class, () -> service.get(user("user-A"), str(workbench, "id"))).status);
        assertEquals(404, assertThrows(ApiException.class, () -> service.get(service.caller(admin, null, null), str(a, "id"))).status);
    }

    @Test
    void endUserTurnsAreIdempotentAndRevisionChecked() {
        register("bank-customer", List.of("*"));
        var s = open("user-A", "s1");
        stubRun("r-ext");
        when(external.message(any(), eq("ext-user-A"), any())).thenReturn(Map.of("runId", "r-ext"));
        var body = Map.<String, Object>of("clientTurnId", "t1", "expectedRevision", 1, "prompt", "5万元理财");
        assertEquals("r-ext", service.turn(user("user-A"), str(s, "id"), body).get("lastRunId"));
        assertEquals("r-ext", service.turn(user("user-A"), str(s, "id"), body).get("lastRunId"));
        verify(external, times(1)).message(eq(app), eq("ext-user-A"), argThat(m -> "user-A".equals(m.get("userId")) && "t1".equals(m.get("clientRequestId"))));
        assertEquals(409, assertThrows(ApiException.class, () -> service.turn(user("user-A"), str(s, "id"),
                Map.of("clientTurnId", "t1", "expectedRevision", 1, "prompt", "另一问题"))).status);
        assertEquals(409, assertThrows(ApiException.class, () -> service.turn(user("user-A"), str(s, "id"),
                Map.of("clientTurnId", "t2", "expectedRevision", 9, "prompt", "过期版本"))).status);
        assertEquals(400, assertThrows(ApiException.class, () -> service.turn(user("user-A"), str(s, "id"),
                Map.of("clientTurnId", "t3", "expectedRevision", 1, "prompt", "x", "inputs", Map.of("customerId", "C2")))).status);
        assertEquals("r-ext", service.run(user("user-A"), "r-ext").get("id"));
        assertEquals(404, assertThrows(ApiException.class, () -> service.run(user("user-B"), "r-ext")).status);
        var read = service.get(user("user-A"), str(s, "id"));
        assertEquals("", map(read.get("customerContext")).get("customerId"), "the bound customer is not disclosed to the channel");
    }

    @Test
    void changedEndUserGrantStopsAnExistingSession() {
        register("bank-customer", List.of("*"));
        var s = open("user-A", "s1");
        map(grant.get("userCustomers")).put("user-A", "C2");
        assertEquals("END_USER_BINDING_CHANGED", assertThrows(ApiException.class, () -> service.get(user("user-A"), str(s, "id"))).code);
    }

    @Test
    void channelAdministrationIsAdminOnlyVersionedAndValidated() {
        var operator = new Identity(TENANT, "op", Set.of("OPERATOR"));
        assertEquals(403, assertThrows(ApiException.class, () -> channels.put(operator, "x", Map.of())).status);
        assertEquals(400, assertThrows(ApiException.class, () -> channels.put(admin, "x", new LinkedHashMap<>(Map.of("name", "x", "principal", "p",
                "agents", List.of("*"), "endUserBinding", "no-such-binding")))).status);
        assertEquals(400, assertThrows(ApiException.class, () -> channels.put(admin, "workbench", Map.of())).status);
        assertEquals(1L, ((Number) register("none", List.of("*")).get("revision")).longValue());
        assertEquals(409, assertThrows(ApiException.class, () -> channels.put(admin, "mobile-bank", new LinkedHashMap<>(Map.of("name", "n",
                "principal", app.subject(), "agents", List.of("*"), "expectedRevision", 7)))).status);
        assertEquals(409, assertThrows(ApiException.class, () -> channels.put(admin, "copy", new LinkedHashMap<>(Map.of("name", "n",
                "principal", app.subject(), "agents", List.of("*"))))).status, "one principal belongs to one channel");
        assertEquals(List.of("workbench", "mobile-bank"), channels.list(admin).stream().map(c -> str(c, "id")).toList());
    }

    @Test
    void existingWorkbenchConversationsAreCopiedWithTheirIds() throws Exception {
        String now = ExtensionStore.now(), sid = "chat-legacy-session";
        var session = new LinkedHashMap<String, Object>(Map.of("id", sid, "owner", admin.subject(), "environmentId", "test-live", "agentKey", "bank:recommendation",
                "adapter", "banking", "packageId", "_platform", "version", "0.0.0", "agentId", "wealth-loan-recommender"));
        session.putAll(Map.of("sourceId", "wb-source", "name", "产品助手", "title", "旧对话"));
        p.jdbc().update("INSERT INTO platform_assets VALUES (?,?,?,?,1,?,?)", TENANT, "business-agent-session", sid, json.write(session), now, now);
        p.jdbc().update("INSERT INTO platform_assets VALUES (?,?,?,?,1,?,?)", TENANT, "business-agent-turn", sid + ":m1",
                json.write(Map.of("clientTurnId", "m1", "prompt", "我有5万元", "digest", "d", "status", "AWAITING_CUSTOMER", "runId", "")), now, now);
        try (var connection = p.jdbc().getDataSource().getConnection()) {
            p.jdbc().update("DELETE FROM agent_turns WHERE tenant_id=?", TENANT);
            p.jdbc().update("DELETE FROM agent_sessions WHERE tenant_id=?", TENANT);
            db.migration.V29__copy_workbench_agent_chat.copy(connection);
        }
        var read = service.get(service.caller(admin, null, null), sid);
        assertEquals("bank:recommendation", read.get("agentKey"));
        var messages = list(read.get("messages"));
        assertEquals("我有5万元", messages.getFirst().get("content"));
        assertEquals("NEED_INPUT", messages.getLast().get("status"), "legacy AWAITING_CUSTOMER turns keep their preflight question");
        assertEquals(1, p.jdbc().queryForObject("SELECT count(*) FROM platform_assets WHERE tenant_id=? AND kind='business-agent-session'", Integer.class, TENANT),
                "original rows are kept");
    }
}
