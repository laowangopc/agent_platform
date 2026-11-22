package io.uap.core;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.nio.file.*;
import java.util.*;
import java.util.regex.Pattern;
import org.junit.jupiter.api.Test;

/**
 * ADR 0004: business code stays out of the kernel. The banking extension is its own Maven module
 * (platform/core-banking) and is not in the standard image; the kernel reaches it only through the AgentAdapter and
 * EndUserBinding extension points, so no kernel source may name a banking class or contain one.
 */
class KernelBoundaryTest {

    static final Pattern BANKING_CLASS = Pattern.compile(
            "\\b(BankingService|BankBusinessSubject|BankCustomerScope|BankQuestionIdentity|ExternalBankingService|BankingAgentAdapter|BankingController|ExternalBankingController)\\b");
    static final Pattern EXTENSION = Pattern.compile("^(Bank[A-Z].*|Banking[A-Z].*|ExternalBanking[A-Z].*)\\.java$");

    @Test
    void kernelContainsAndReferencesNoBankingClass() throws Exception {
        var offenders = new ArrayList<String>();
        for (String root : List.of("src/main/java/io/uap/core", "src/test/java/io/uap/core")) {
            try (var files = Files.list(Path.of(root))) {
                for (Path file : files.filter(f -> f.toString().endsWith(".java")).sorted().toList()) {
                    String name = file.getFileName().toString();
                    if (name.equals("KernelBoundaryTest.java")) {
                        continue;
                    }
                    if (EXTENSION.matcher(name).matches()) {
                        offenders.add(root + "/" + name + " (banking source in the kernel module)");
                        continue;
                    }
                    var matcher = BANKING_CLASS.matcher(Files.readString(file));
                    if (matcher.find()) {
                        offenders.add(name + " -> " + matcher.group(1));
                    }
                }
            }
        }
        assertEquals(List.of(), offenders);
    }
}
