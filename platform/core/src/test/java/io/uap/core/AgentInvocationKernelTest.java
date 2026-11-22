package io.uap.core;

import static io.uap.core.Json.*;
import static org.junit.jupiter.api.Assertions.*;
import static org.mockito.ArgumentMatchers.*;
import static org.mockito.Mockito.*;

import java.util.*;
import java.util.concurrent.atomic.AtomicInteger;
import org.junit.jupiter.api.*;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.boot.test.context.SpringBootTest;
import org.springframework.test.context.bean.override.mockito.MockitoBean;

/**
 * The channel-neutral invocation kernel with a test adapter only (no business extension on the classpath): session
 * and turn idempotency, revision checks and unknown submissions are the kernel's, whatever the adapter is.
 * The banking module repeats these guarantees through its real adapter (core-banking AgentInvocationTest).
 */
@SpringBootTest(properties = {"spring.datasource.url=jdbc:h2:mem:agent-invocation-kernel;DB_CLOSE_DELAY=-1", "uap.dev-token=kernel-test-only",
        "uap.service-token=kernel-test-internal", "uap.outbox-enabled=false"})
class AgentInvocationKernelTest {

    static final String TENANT = "kernel-invocation-test";

    @Autowired PlatformService p;
    @Autowired Json json;
    @MockitoBean RemoteServices remote;

    Identity admin = new Identity(TENANT, "platform-admin", Set.of("ADMIN"));
    FakeAdapter fake;
    RunService runs;
    AgentInvocationService service;

    /** A test-only agent engine: one agent, revision 1, records every submission. */
    static class FakeAdapter implements AgentAdapter {
        final AtomicInteger opened = new AtomicInteger(), submitted = new AtomicInteger();
        ApiException failure;
        String resolved = "";

        public String id() { return "fake"; }
        public List<Map<String, Object>> catalog(AgentCaller caller) {
            return List.of(Map.of("key", "fake:helper", "adapter", "fake", "name", "测试助手", "packageId", "p", "version", "1.0.0",
                    "agentId", "helper", "ready", true));
        }
        public void checkAccess(AgentCaller caller, Map<String, Object> session) { }
        public String open(AgentCaller caller, Map<String, Object> agent, String sessionId) { opened.incrementAndGet(); return "src-" + sessionId; }
        public Map<String, Object> source(AgentCaller caller, Map<String, Object> session) { return Map.of("revision", 1); }
        public void validateTurn(AgentCaller caller, Map<String, Object> session, Map<String, Object> inputs) {
            if (inputs.containsKey("customerId")) throw ApiException.bad("不接受客户端身份");
        }
        public String submit(AgentCaller caller, Map<String, Object> session, Map<String, Object> source, String clientTurnId,
                             long expectedRevision, String prompt, Map<String, Object> inputs, List<String> pendingPrompts) {
            submitted.incrementAndGet();
            if (failure != null) throw failure;
            return "run-" + clientTurnId;
        }
        public String resolveRun(AgentCaller caller, Map<String, Object> session, String clientTurnId) { return resolved; }
        public Map<String, Object> preflightMessage(String turnId, String status, String errorCode) {
            return Map.of("id", turnId, "role", "assistant", "status", status, "errorCode", errorCode);
        }
    }

    @BeforeEach
    void setup() {
        for (String table : List.of("agent_turns", "agent_sessions", "agent_channels")) {
            p.db.update("DELETE FROM " + table + " WHERE tenant_id=?", TENANT);
        }
        fake = new FakeAdapter();
        runs = mock(RunService.class);
        var env = mock(EnvironmentBindingService.class);
        when(env.environmentId()).thenReturn("test-live");
        var bindings = new EndUserBindings(List.of());
        service = new AgentInvocationService(p, runs, env, json, new AgentChannelService(p, json, bindings), bindings, List.of(fake));
    }

    AgentCaller workbench() {
        return service.caller(admin, null, null);
    }

    Map<String, Object> create(String client) {
        return service.create(workbench(), Map.of("agentKey", "fake:helper", "clientSessionId", client));
    }

    void stubRun(String rid) {
        when(runs.get(any(), eq(rid))).thenReturn(Map.of("id", rid, "status", "COMPLETED", "result", Map.of("summary", "完成")));
        when(runs.row(any(), eq(rid))).thenReturn(Map.of("subject_id", admin.subject(), "result_payload", "{}"));
    }

    @Test
    void catalogComesFromTheRegisteredAdapters() {
        var keys = list(service.agents(workbench(), "", 0).get("items")).stream().map(r -> str(r, "key")).toList();
        assertEquals(List.of("fake:helper"), keys);
        assertEquals(404, assertThrows(ApiException.class, () -> service.create(workbench(),
                Map.of("agentKey", "bank:recommendation", "clientSessionId", "s1"))).status);
    }

    @Test
    void createIsIdempotentPerClientSessionAndRejectsExtraFields() {
        var one = create("s1");
        assertEquals(one.get("id"), create("s1").get("id"));
        assertEquals(1, fake.opened.get());
        assertThrows(ApiException.class, () -> service.create(workbench(), Map.of("agentKey", "fake:helper", "clientSessionId", "s2", "version", "0")));
    }

    @Test
    void turnReplayNeverSubmitsTwiceAndDifferentContentConflicts() {
        String sid = str(create("s1"), "id");
        stubRun("run-m1");
        var body = Map.<String, Object>of("clientTurnId", "m1", "expectedRevision", 1, "prompt", "你好");
        assertEquals("run-m1", service.turn(workbench(), sid, body).get("lastRunId"));
        assertEquals("run-m1", service.turn(workbench(), sid, body).get("lastRunId"));
        assertEquals(1, fake.submitted.get());
        assertEquals(409, assertThrows(ApiException.class, () -> service.turn(workbench(), sid,
                Map.of("clientTurnId", "m1", "expectedRevision", 1, "prompt", "另一个问题"))).status);
    }

    @Test
    void staleRevisionAndAdapterRejectionStopBeforeSubmission() {
        String sid = str(create("s1"), "id");
        assertEquals(409, assertThrows(ApiException.class, () -> service.turn(workbench(), sid,
                Map.of("clientTurnId", "m1", "expectedRevision", 2, "prompt", "请求"))).status);
        assertThrows(ApiException.class, () -> service.turn(workbench(), sid,
                Map.of("clientTurnId", "m1", "expectedRevision", 1, "prompt", "请求", "inputs", Map.of("customerId", "C2"))));
        assertEquals(0, fake.submitted.get());
    }

    @Test
    void unknownSubmissionStaysQueryableAndBlocksANewExecution() {
        String sid = str(create("s1"), "id");
        fake.failure = new ApiException(503, "TIMEOUT", "结果未知");
        var body = Map.<String, Object>of("clientTurnId", "m1", "expectedRevision", 1, "prompt", "处理事项");
        assertThrows(ApiException.class, () -> service.turn(workbench(), sid, body));
        var read = service.get(workbench(), sid);
        assertEquals(true, read.get("submissionUnknown"));
        assertEquals(true, read.get("busy"));
        service.turn(workbench(), sid, body); // replay of the same turn: answered from the record
        assertEquals(1, fake.submitted.get());
        assertThrows(ApiException.class, () -> service.turn(workbench(), sid, Map.of("clientTurnId", "m2", "expectedRevision", 1, "prompt", "再试一次")));
    }
}
