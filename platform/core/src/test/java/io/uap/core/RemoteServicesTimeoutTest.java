package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;

import org.junit.jupiter.api.Test;

/** Semantic engine calls use the configurable budget (UAP_SEMANTIC_TIMEOUT_SECONDS); Worker and Harness keep theirs. */
class RemoteServicesTimeoutTest {

    RemoteServices remote(int seconds) {
        return new RemoteServices(null, "http://semantic:8091", "http://worker:8092", "token", seconds);
    }

    @Test
    void semanticCallsUseTheConfiguredBudgetAndOthersKeepTheirs() {
        var remote = remote(175);
        assertEquals(175, remote.timeoutSeconds("http://semantic:8091", "/snapshot"));
        assertEquals(90, remote.timeoutSeconds("http://worker:8092", "/runs"));
        assertEquals(240, remote.timeoutSeconds("http://worker:8092", "/harness/execute"));
        assertEquals(90, remote(90).timeoutSeconds("http://semantic:8091", "/decide"));
    }

    @Test
    void anImpossibleBudgetIsRefusedAtStartup() {
        assertThrows(IllegalArgumentException.class, () -> remote(0));
        assertThrows(IllegalArgumentException.class, () -> remote(601));
    }
}
