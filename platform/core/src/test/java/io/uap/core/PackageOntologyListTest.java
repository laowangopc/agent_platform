package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;

import java.nio.file.Files;
import java.util.*;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;

/** PackageOntologyIT uses a fixed package list; a package added to either directory must be added there too. */
class PackageOntologyListTest {
    static final Set<String> NOT_PACKAGES = Set.of("examples/manifest.json", "examples/negative-cases.json");

    @Test
    void theListMatchesTheExampleAndBankingPackageDirectories() throws Exception {
        var found = new TreeSet<String>();
        for (String dir : List.of("examples", "banking/packages"))
            try (Stream<java.nio.file.Path> files = Files.list(PackageOntologyIT.PLATFORM.resolve(dir))) {
                files.filter(f -> f.toString().endsWith(".json")).map(f -> dir + "/" + f.getFileName()).filter(f -> !NOT_PACKAGES.contains(f)).forEach(found::add);
            }
        assertEquals(found, new TreeSet<>(PackageOntologyIT.PACKAGES));
    }
}
