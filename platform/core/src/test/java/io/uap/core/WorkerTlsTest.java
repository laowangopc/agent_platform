package io.uap.core;

import static org.junit.jupiter.api.Assertions.*;
import static org.junit.jupiter.api.Assumptions.assumeTrue;

import com.fasterxml.jackson.databind.ObjectMapper;
import com.sun.net.httpserver.HttpsConfigurator;
import com.sun.net.httpserver.HttpsExchange;
import com.sun.net.httpserver.HttpsParameters;
import com.sun.net.httpserver.HttpsServer;
import java.io.IOException;
import java.net.InetSocketAddress;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.util.ArrayList;
import java.util.List;
import java.util.Map;
import java.util.concurrent.atomic.AtomicReference;
import javax.net.ssl.SSLContext;
import org.junit.jupiter.api.AfterEach;
import org.junit.jupiter.api.BeforeAll;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/**
 * Workers on other hosts are reached over https with mutual TLS. The certificates are TEST_ONLY and generated at run
 * time with the openssl command; none is committed.
 */
class WorkerTlsTest {
    @TempDir
    static Path pki;

    private final List<HttpsServer> servers = new ArrayList<>();

    private static void openssl(String... args) throws Exception {
        List<String> command = new ArrayList<>();
        command.add("openssl");
        command.addAll(List.of(args));
        Process process = new ProcessBuilder(command).directory(pki.toFile()).redirectErrorStream(true).start();
        String output = new String(process.getInputStream().readAllBytes(), StandardCharsets.UTF_8);
        assertEquals(0, process.waitFor(), output);
    }

    private static void issue(String name, String sans, String ca, String usage) throws Exception {
        Files.writeString(pki.resolve(name + ".ext"), "subjectAltName=" + sans + "\nextendedKeyUsage=" + usage + "\n");
        openssl("req", "-new", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", name + ".key",
                "-subj", "/CN=" + name, "-out", name + ".csr");
        openssl("x509", "-req", "-in", name + ".csr", "-CA", ca + ".pem", "-CAkey", ca + ".key", "-CAcreateserial", "-days", "2",
                "-extfile", name + ".ext", "-out", name + ".pem");
    }

    @BeforeAll
    static void certificates() throws Exception {
        boolean available;
        try {
            available = new ProcessBuilder("openssl", "version").start().waitFor() == 0;
        } catch (IOException e) {
            available = false;
        }
        assumeTrue(available, "needs the openssl command");
        for (String ca : List.of("ca", "other-ca")) {
            openssl("req", "-x509", "-newkey", "ec", "-pkeyopt", "ec_paramgen_curve:P-256", "-nodes", "-keyout", ca + ".key",
                    "-subj", "/CN=TEST_ONLY " + ca, "-days", "2", "-out", ca + ".pem");
        }
        issue("core", "IP:10.20.0.11,DNS:uap-main.bank.internal", "ca", "serverAuth,clientAuth");
        issue("worker", "IP:127.0.0.1", "ca", "serverAuth,clientAuth");
        issue("worker-wrong-address", "IP:10.20.0.12", "ca", "serverAuth,clientAuth");
        issue("intruder", "IP:127.0.0.1", "other-ca", "serverAuth,clientAuth");
        openssl("ec", "-in", "core.key", "-out", "core-sec1.key");
    }

    private static String file(String name) {
        return pki.resolve(name).toString();
    }

    private static SSLContext context(String name, String ca) {
        return WorkerEndpoints.tls(file(ca + ".pem"), file(name + ".pem"), file(name + ".key"));
    }

    @AfterEach
    void stop() {
        servers.forEach(server -> server.stop(0));
    }

    /** A Worker behind the secondary host's gateway: TLS with its own certificate, a client certificate required. */
    private String worker(String name, AtomicReference<String> client) throws IOException {
        HttpsServer server = HttpsServer.create(new InetSocketAddress("127.0.0.1", 0), 0);
        server.setHttpsConfigurator(new HttpsConfigurator(context(name, "ca")) {
            @Override
            public void configure(HttpsParameters params) {
                var parameters = getSSLContext().getDefaultSSLParameters();
                parameters.setNeedClientAuth(true);
                params.setSSLParameters(parameters);
            }
        });
        server.createContext("/", exchange -> {
            try {
                var peer = ((HttpsExchange) exchange).getSSLSession().getPeerCertificates()[0];
                client.set(((java.security.cert.X509Certificate) peer).getSubjectX500Principal().getName());
            } catch (javax.net.ssl.SSLPeerUnverifiedException e) {
                client.set("none");
            }
            exchange.getRequestBody().readAllBytes();
            byte[] body = "{\"ok\":true}".getBytes(StandardCharsets.UTF_8);
            exchange.getResponseHeaders().set("Content-Type", "application/json");
            exchange.sendResponseHeaders(200, body.length);
            exchange.getResponseBody().write(body);
            exchange.close();
        });
        server.start();
        servers.add(server);
        return "https://127.0.0.1:" + server.getAddress().getPort();
    }

    private static RemoteServices remote(SSLContext tls, String... urls) {
        return new RemoteServices(new Json(new ObjectMapper()), "http://127.0.0.1:1", new WorkerEndpoints(List.of(urls), tls), "token", 90);
    }

    @Test
    void coreReachesAnHttpsWorkerWithItsClientCertificate() throws IOException {
        var client = new AtomicReference<String>();
        String url = worker("worker", client);
        assertEquals(Map.of("ok", true), remote(context("core", "ca"), url).worker("/run", Map.of()));
        assertEquals("CN=core", client.get());
        assertEquals("REACHABLE", remote(context("core", "ca"), url).health(url).get("status"));
    }

    @Test
    void workerCertificateMustChainToTheClusterCaAndNameTheAddress() throws IOException {
        var client = new AtomicReference<String>();
        String wrongAddress = worker("worker-wrong-address", client);
        var error = assertThrows(ApiException.class, () -> remote(context("core", "ca"), wrongAddress).worker("/run", Map.of()));
        assertEquals("SERVICE_UNAVAILABLE", error.code);
        // Core trusts only the cluster CA: a Worker certificate from another CA is refused, and nothing reaches it.
        String intruder = worker("worker", client);
        var otherCa = WorkerEndpoints.tls(file("other-ca.pem"), file("core.pem"), file("core.key"));
        assertThrows(ApiException.class, () -> remote(otherCa, intruder).worker("/run", Map.of()));
        assertNull(client.get());
    }

    @Test
    void workerRefusesACoreCertificateFromAnotherCa() throws IOException {
        var client = new AtomicReference<String>();
        String url = worker("worker", client);
        var intruder = WorkerEndpoints.tls(file("ca.pem"), file("intruder.pem"), file("intruder.key"));
        assertThrows(ApiException.class, () -> remote(intruder, url).worker("/run", Map.of()));
        assertNull(client.get());
    }

    @Test
    void httpsAddressesRequireCompleteTlsSettings() {
        var urls = WorkerEndpoints.parse("http://worker:8092,https://10.20.0.12:8443", "");
        var error = assertThrows(IllegalArgumentException.class, () -> new WorkerEndpoints(urls));
        assertTrue(error.getMessage().contains("uap.worker-tls-ca-file"));
        assertNull(WorkerEndpoints.tls("", " ", ""));
        assertThrows(IllegalArgumentException.class, () -> WorkerEndpoints.tls(file("ca.pem"), file("core.pem"), ""));
        var sec1 = assertThrows(IllegalArgumentException.class,
                () -> WorkerEndpoints.tls(file("ca.pem"), file("core.pem"), file("core-sec1.key")));
        assertTrue(sec1.getMessage().contains("PKCS#8"));
        assertThrows(IllegalArgumentException.class, () -> WorkerEndpoints.tls(file("missing.pem"), file("core.pem"), file("core.key")));
        assertThrows(IllegalArgumentException.class, () -> WorkerEndpoints.tls(file("core.key"), file("core.pem"), file("core.key")));
    }

    @Test
    void plainHttpWorkersNeedNoTls() {
        var endpoints = new WorkerEndpoints(WorkerEndpoints.parse("", "http://worker:8092"));
        var builder = java.net.http.HttpClient.newBuilder();
        assertSame(builder, endpoints.secure(builder));
    }
}
