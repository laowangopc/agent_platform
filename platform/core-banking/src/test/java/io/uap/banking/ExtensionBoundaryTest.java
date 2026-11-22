package io.uap.banking;

import static org.junit.jupiter.api.Assertions.assertEquals;

import java.nio.file.*;
import java.util.*;
import java.util.regex.Pattern;
import org.junit.jupiter.api.Test;

/**
 * ADR 0004: the banking extension reaches the kernel only through the extension SPI (io.uap.core.spi) and the public
 * contract types listed here; it never uses kernel internals or lives in the kernel package.
 */
class ExtensionBoundaryTest {

    static final Set<String> KERNEL_CONTRACT = Set.of(
            "io.uap.core.spi.ExtensionStore", "io.uap.core.spi.ExtensionRuns",
            "io.uap.core.AgentAdapter", "io.uap.core.AgentCaller", "io.uap.core.EndUserBinding",
            "io.uap.core.Identity", "io.uap.core.ApiException", "io.uap.core.Json", "io.uap.core.Json.*",
            "io.uap.core.EnvironmentBindingService", "io.uap.core.AgentInvocationService", "io.uap.core.HarnessAgentAdapter");
    static final Pattern IMPORT = Pattern.compile("(?m)^import\\s+(?:static\\s+)?(io\\.uap\\.[A-Za-z0-9_.*]+);");

    @Test
    void extensionUsesOnlyTheSpiAndPublicContractTypes() throws Exception {
        var offenders = new ArrayList<String>();
        try (var files = Files.walk(Path.of("src/main/java"))) {
            for (Path file : files.filter(f -> f.toString().endsWith(".java")).sorted().toList()) {
                String source = Files.readString(file);
                if (!source.contains("package io.uap.banking;")) {
                    offenders.add(file + " is outside io.uap.banking");
                }
                var imports = IMPORT.matcher(source);
                while (imports.find()) {
                    if (!imports.group(1).startsWith("io.uap.banking") && !KERNEL_CONTRACT.contains(imports.group(1))) {
                        offenders.add(file.getFileName() + " imports " + imports.group(1));
                    }
                }
            }
        }
        assertEquals(List.of(), offenders);
    }
}
