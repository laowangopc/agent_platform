package io.uap.core;

import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.core.env.Environment;
import org.springframework.stereotype.Component;

import java.io.IOException;
import java.net.ConnectException;
import java.net.URI;
import java.net.http.HttpConnectTimeoutException;
import java.util.ArrayList;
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
 */
@Component
public class WorkerEndpoints {
    /** One attempt against one Worker base URL. */
    @FunctionalInterface
    public interface Attempt<T> {
        T apply(String base) throws IOException, InterruptedException;
    }

    private final List<String> urls;
    private final AtomicInteger cursor = new AtomicInteger();

    @Autowired
    public WorkerEndpoints(Environment env) {
        this(parse(env.getProperty("uap.worker-urls", ""), env.getProperty("uap.worker-url", "http://127.0.0.1:8092")));
    }

    WorkerEndpoints(List<String> urls) {
        if (urls.isEmpty()) {
            throw new IllegalArgumentException("uap.worker-urls must name at least one Worker");
        }
        this.urls = List.copyOf(urls);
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
