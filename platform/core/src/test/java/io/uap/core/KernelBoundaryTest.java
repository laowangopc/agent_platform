package io.uap.core;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.nio.file.*;
import java.util.*;
import java.util.regex.Pattern;
import org.junit.jupiter.api.Test;

/**
 * ADR 0004: business code stays out of the kernel. Only the banking extension may reference banking classes; the
 * kernel reaches banking only through the AgentAdapter and EndUserBinding extension points.
 */
class KernelBoundaryTest {

    static final Pattern BANKING_CLASS = Pattern.compile(
            "\\b(BankingService|BankBusinessSubject|BankCustomerScope|BankQuestionIdentity|ExternalBankingService|BankingAgentAdapter|BankingController|ExternalBankingController)\\b");
    /** Banking extension sources (same package until the extension becomes its own module). */
    static final Pattern EXTENSION = Pattern.compile("^(Bank[A-Z].*|Banking[A-Z].*|ExternalBanking[A-Z].*)\\.java$");
    /** Legacy facade kept for /api/business/agent-chat; its test-only wiring constructor builds the banking adapter. */
    static final Set<String> LEGACY_FACADES = Set.of("BusinessAgentChatService.java");

    @Test
    void kernelDoesNotReferenceBankingClasses() throws Exception {
        var offenders = new ArrayList<String>();
        try (var files = Files.list(Path.of("src/main/java/io/uap/core"))) {
            for (Path file : files.filter(f -> f.toString().endsWith(".java")).sorted().toList()) {
                String name = file.getFileName().toString();
                if (EXTENSION.matcher(name).matches() || LEGACY_FACADES.contains(name)) {
                    continue;
                }
                var matcher = BANKING_CLASS.matcher(Files.readString(file));
                if (matcher.find()) {
                    offenders.add(name + " -> " + matcher.group(1));
                }
            }
        }
        assertEquals(List.of(), offenders);
    }
}
