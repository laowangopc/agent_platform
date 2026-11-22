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

    /** Stored run key from before 2026-11-22, still read for old rows (RunService); not a banking dependency. */
    static final Set<String> LEGACY_STORED_KEYS = Set.of("\"_bankClarification\"");

    @Test
    void kernelCodeHasNoBankingWordsAndNeverImportsAnExtension() throws Exception {
        var offenders = new ArrayList<String>();
        try (var files = Files.walk(Path.of("src/main/java/io/uap/core"))) {
            for (Path file : files.filter(f -> f.toString().endsWith(".java")).sorted().toList()) {
                String code = Files.readString(file).replaceAll("(?s)/\\*.*?\\*/", "").replaceAll("//[^\n]*", "");
                for (String allowed : LEGACY_STORED_KEYS) {
                    code = code.replace(allowed, "");
                }
                var word = Pattern.compile("(?i)bank").matcher(code);
                if (word.find()) {
                    offenders.add(file.getFileName() + ": ..." + code.substring(Math.max(0, word.start() - 30), Math.min(code.length(), word.end() + 30)));
                }
                if (code.contains("io.uap.banking")) {
                    offenders.add(file.getFileName() + " names the banking extension package");
                }
            }
        }
        assertEquals(List.of(), offenders);
    }
}
