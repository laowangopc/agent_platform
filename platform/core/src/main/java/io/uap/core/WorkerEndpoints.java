package io.uap.core;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

import javax.net.ssl.KeyManagerFactory;
import javax.net.ssl.SSLContext;
import javax.net.ssl.TrustManager;
import java.io.ByteArrayInputStream;
import java.io.IOException;
import java.net.ConnectException;
import java.net.URI;
import java.net.http.HttpClient;
import java.net.http.HttpConnectTimeoutException;
import java.nio.charset.StandardCharsets;
import java.nio.file.Files;
import java.nio.file.Path;
import java.security.GeneralSecurityException;
import java.security.KeyFactory;
import java.security.KeyStore;
import java.security.PrivateKey;
import java.security.cert.Certificate;
import java.security.cert.CertificateFactory;
import java.security.spec.PKCS8EncodedKeySpec;
import java.util.ArrayList;
import java.util.Base64;
import java.util.List;
import java.util.concurrent.atomic.AtomicInteger;

/**
 * The Worker addresses Core sends requests to: {@code uap.worker-urls} (comma separated, UAP_WORKER_URLS) when set,
 * otherwise the single {@code uap.worker-url}. Requests are spread round-robin. Every Worker shares the state database
 * and the worker-data directory, so any of them can serve any request and no session affinity is needed.
 *
 * <p>A request moves to the next address only when the connection could not be opened (refused, unreachable, connect
 * timeout), i.e. nothing was sent. Once a request has been sent, a failure is reported as it is and never retried, so
 * a call is not run twice.
 *
 * <p>Workers on other hosts are reached over https with mutual TLS (delivery manual 8.3.2): {@code uap.worker-tls-ca-file}
 * is the only trusted CA, and Core presents {@code uap.worker-tls-cert-file} with its unencrypted PKCS#8
 * {@code uap.worker-tls-key-file}; certificates revoked in {@code uap.worker-tls-crl-file} are refused. An https address without these files stops Core at startup.
 */
@Component
public class WorkerEndpoints {
    /** One attempt against one Worker base URL. */
    @FunctionalInterface
    public interface Attempt<T> {
        T apply(String base) throws IOException, InterruptedException;
    }

    private final List<String> urls;
    private final SSLContext tls;
    private final AtomicInteger cursor = new AtomicInteger();

    @Autowired
    public WorkerEndpoints(Environment env) {
        this(parse(env.getProperty("uap.worker-urls", ""), env.getProperty("uap.worker-url", "http://127.0.0.1:8092")),
                tls(env.getProperty("uap.worker-tls-ca-file", ""), env.getProperty("uap.worker-tls-cert-file", ""),
                        env.getProperty("uap.worker-tls-key-file", ""), env.getProperty("uap.worker-tls-crl-file", "")));
    }

    WorkerEndpoints(List<String> urls) {
        this(urls, null);
    }

    WorkerEndpoints(List<String> urls, SSLContext tls) {
        if (urls.isEmpty()) {
            throw new IllegalArgumentException("uap.worker-urls must name at least one Worker");
        }
        if (tls == null && urls.stream().anyMatch(url -> url.startsWith("https:"))) {
            throw new IllegalArgumentException("https Worker addresses require uap.worker-tls-ca-file, uap.worker-tls-cert-file,"
                    + " uap.worker-tls-key-file and uap.worker-tls-crl-file");
        }
        this.urls = List.copyOf(urls);
        this.tls = tls;
    }

    /**
     * The TLS context for Workers on other hosts, or null when none of the four files is configured. Only the given CA
     * is trusted (not the JDK's public CAs); the client certificate is offered to every Worker that asks for one.
     * Certificates revoked in the CRL file are refused; see {@link ClusterTrustManager}.
     */
    static SSLContext tls(String caFile, String certFile, String keyFile, String crlFile) {
        List<String> files = List.of(caFile.strip(), certFile.strip(), keyFile.strip(), crlFile.strip());
        if (files.stream().allMatch(String::isEmpty)) {
            return null;
        }
        if (files.stream().anyMatch(String::isEmpty)) {
            throw new IllegalArgumentException("uap.worker-tls-ca-file, uap.worker-tls-cert-file, uap.worker-tls-key-file"
                    + " and uap.worker-tls-crl-file must be configured together");
        }
        try {
            CertificateFactory factory = CertificateFactory.getInstance("X.509");
            KeyStore trust = KeyStore.getInstance("PKCS12");
            trust.load(null, null);
            int index = 0;
            for (Certificate ca : factory.generateCertificates(new ByteArrayInputStream(Files.readAllBytes(Path.of(files.get(0)))))) {
                trust.setCertificateEntry("cluster-ca-" + index++, ca);
            }
            if (index == 0) {
                throw new IllegalArgumentException("uap.worker-tls-ca-file contains no certificate");
            }
            Certificate[] chain = factory.generateCertificates(new ByteArrayInputStream(Files.readAllBytes(Path.of(files.get(1)))))
                    .toArray(Certificate[]::new);
            if (chain.length == 0) {
                throw new IllegalArgumentException("uap.worker-tls-cert-file contains no certificate");
            }
            char[] password = new char[0];
            KeyStore identity = KeyStore.getInstance("PKCS12");
            identity.load(null, null);
            identity.setKeyEntry("core", privateKey(Files.readString(Path.of(files.get(2)), StandardCharsets.US_ASCII)), password, chain);
            KeyManagerFactory keyManagers = KeyManagerFactory.getInstance(KeyManagerFactory.getDefaultAlgorithm());
            keyManagers.init(identity, password);
            SSLContext context = SSLContext.getInstance("TLS");
            context.init(keyManagers.getKeyManagers(), new TrustManager[] {new ClusterTrustManager(trust, Path.of(files.get(3)))}, null);
            // A resumed session skips the certificate check, so a revoked Worker must not be resumed (0 would mean no limit).
            context.getClientSessionContext().setSessionTimeout(1);
            return context;
        } catch (IOException | GeneralSecurityException e) {
            throw new IllegalArgumentException("Worker TLS files could not be loaded: " + e.getClass().getSimpleName());
        }
    }

    static PrivateKey privateKey(String pem) throws GeneralSecurityException {
        String begin = "-----BEGIN PRIVATE KEY-----";
        String end = "-----END PRIVATE KEY-----";
        int start = pem.indexOf(begin);
        int stop = pem.indexOf(end);
        if (start < 0 || stop < start) {
            throw new IllegalArgumentException("uap.worker-tls-key-file must be an unencrypted PKCS#8 key (BEGIN PRIVATE KEY)");
        }
        byte[] der = Base64.getMimeDecoder().decode(pem.substring(start + begin.length(), stop));
        GeneralSecurityException last = null;
        for (String algorithm : List.of("EC", "RSA", "Ed25519")) {
            try {
                return KeyFactory.getInstance(algorithm).generatePrivate(new PKCS8EncodedKeySpec(der));
            } catch (GeneralSecurityException e) {
                last = e;
            }
        }
        throw last;
    }

    /** Applies the Worker TLS context, if any, to a client used for Worker calls. */
    public HttpClient.Builder secure(HttpClient.Builder builder) {
        return tls == null ? builder : builder.sslContext(tls);
    }

    static List<String> parse(String list, String single) {
        List<String> parsed = new ArrayList<>();
        String source = list == null || list.isBlank() ? single : list;
        for (String item : source.split(",")) {
            String url = item.strip().replaceAll("/+$", "");
            if (url.isEmpty()) {
                continue;
            }
            URI uri;
            try {
                uri = URI.create(url);
            } catch (IllegalArgumentException e) {
                throw new IllegalArgumentException("uap.worker-urls contains an invalid address");
            }
            if (!List.of("http", "https").contains(uri.getScheme()) || uri.getHost() == null || uri.getUserInfo() != null
                    || uri.getQuery() != null || uri.getFragment() != null) {
                throw new IllegalArgumentException("uap.worker-urls entries must be plain http(s)://host:port addresses");
            }
            if (!parsed.contains(url)) {
                parsed.add(url);
            }
        }
        return parsed;
    }

    public List<String> urls() {
        return urls;
    }

    /** The first configured address (health checks, tracing peer); with one Worker this is the only address. */
    public String primary() {
        return urls.get(0);
    }

    public boolean contains(String base) {
        return urls.contains(base);
    }

    /** Addresses to try for one request: the next one in turn first, then the others in order. */
    List<String> order() {
        int size = urls.size();
        int start = Math.floorMod(cursor.getAndIncrement(), size);
        List<String> order = new ArrayList<>(size);
        for (int i = 0; i < size; i++) {
            order.add(urls.get((start + i) % size));
        }
        return order;
    }

    /** Run {@code attempt} against the next Worker, moving on only when a connection could not be opened. */
    public <T> T call(Attempt<T> attempt) throws IOException, InterruptedException {
        List<String> order = order();
        IOException last = null;
        for (String base : order) {
            try {
                return attempt.apply(base);
            } catch (IOException e) {
                if (!notSent(e)) {
                    throw e;
                }
                last = e;
            }
        }
        throw last;
    }

    /** True when the failure happened while opening the connection, before any request bytes left Core. */
    static boolean notSent(Throwable error) {
        for (Throwable cause = error; cause != null; cause = cause.getCause()) {
            if (cause instanceof ConnectException || cause instanceof HttpConnectTimeoutException) {
                return true;
            }
        }
        return false;
    }
}
