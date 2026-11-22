package io.uap.banking;

import org.springframework.boot.autoconfigure.AutoConfiguration;
import org.springframework.context.annotation.ComponentScan;

/**
 * Registers the banking extension when its jar is on Core's classpath (LOADER_PATH=/app/extensions in the
 * uap/core-banking image). Listed in META-INF/spring/...AutoConfiguration.imports, so the kernel never names it.
 */
@AutoConfiguration
@ComponentScan("io.uap.banking")
public class BankingAutoConfiguration {
}
