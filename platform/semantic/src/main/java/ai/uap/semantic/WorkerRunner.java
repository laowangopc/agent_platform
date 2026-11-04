package ai.uap.semantic;

import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;

final class WorkerRunner {
    static final int PROCESS_LIMIT = 2;
    static final int QUEUE_LIMIT = 32;
    @FunctionalInterface interface ProcessFactory { Process start(ProcessBuilder builder) throws IOException; }
    private final Path work;
    private final long timeoutMillis;
    private final ProcessFactory processes;
    private final Semaphore capacity = new Semaphore(PROCESS_LIMIT, true);
    // A caller retains admission through cleanup: at most two child processes
    // plus thirty-two waiters, including threads entering the fair semaphore.
    private final Semaphore admission = new Semaphore(PROCESS_LIMIT + QUEUE_LIMIT, true);
    WorkerRunner(Path work, long timeoutMillis) throws IOException {
        this(work, timeoutMillis, ProcessBuilder::start);
    }
    WorkerRunner(Path work, long timeoutMillis, ProcessFactory processes) throws IOException {
        if (timeoutMillis < 1 || timeoutMillis > 300_000) throw new IllegalArgumentException("Engine timeout must be 1..300000 milliseconds");
        this.work = work; this.timeoutMillis = timeoutMillis; this.processes = Objects.requireNonNull(processes); Files.createDirectories(work);
    }
    int waitingCalls() { return capacity.getQueueLength(); }
    Map<String, Object> call(Map<String, Object> request) throws Exception {
        long deadline = System.nanoTime() + TimeUnit.MILLISECONDS.toNanos(timeoutMillis);
        if (!admission.tryAcquire()) throw new ServiceException(429, "ENGINE_BUSY", "Isolated engine queue is full (two workers and thirty-two waiting requests)");
        boolean acquired = false;
        Path out = null, err = null;
        Process process = null;
        FutureTask<Void> transfer = null;
        try {
            // Timed acquire respects FIFO fairness; waiting consumes this same
            // deadline, and no child exists when the queue deadline expires.
            if (!capacity.tryAcquire(remaining(deadline), TimeUnit.NANOSECONDS)) throw new EngineTimeout();
            acquired = true;
            remaining(deadline);
            out = Files.createTempFile(work, "engine-", ".out");
            err = Files.createTempFile(work, "engine-", ".err");
            String java = Path.of(System.getProperty("java.home"), "bin", "java").toString();
            ProcessBuilder builder = new ProcessBuilder(java, "-Xmx768m", "-Dfile.encoding=UTF-8", "-Dorg.slf4j.simpleLogger.defaultLogLevel=warn", "-cp", System.getProperty("java.class.path"), EngineWorker.class.getName());
            builder.redirectOutput(out.toFile()); builder.redirectError(err.toFile());
            // Subprocesses receive only runtime configuration; never propagate model/tool credentials.
            Map<String, String> env = builder.environment();
            env.keySet().removeIf(key -> key.matches("(?i).*(TOKEN|SECRET|PASSWORD|API_KEY|CREDENTIAL).*"));
            remaining(deadline);
            process = processes.start(builder);
            Process child = process;
            transfer = new FutureTask<>(() -> {
                try (OutputStream input = child.getOutputStream()) { Json.MAPPER.writeValue(input, request); }
                return null;
            });
            Thread.ofVirtual().name("semantic-input-transfer").start(transfer);
            try { transfer.get(remaining(deadline), TimeUnit.NANOSECONDS); }
            catch (TimeoutException e) { throw new EngineTimeout(); }
            catch (ExecutionException e) { throw new ServiceException(422, "ENGINE_INPUT_TRANSFER_FAILED", "Isolated engine could not receive this request"); }
            if (!process.waitFor(remaining(deadline), TimeUnit.NANOSECONDS)) throw new EngineTimeout();
            if (Files.size(out) > 32_000_000) throw new ServiceException(422, "ENGINE_RESULT_LIMIT", "Engine output exceeded the configured response limit");
            String output = Files.readString(out, StandardCharsets.UTF_8);
            int marker = output.lastIndexOf("UAP_RESULT:");
            if (marker < 0) throw new ServiceException(422, "ENGINE_FAILED", "Isolated engine did not complete a valid response");
            String payload=output.substring(marker+11).trim();
            Map<String, Object> response = Json.string(request,"operation").startsWith("jsonld-") ? Json.MAPPER.readerFor(Map.class).with(com.fasterxml.jackson.databind.DeserializationFeature.USE_BIG_DECIMAL_FOR_FLOATS).readValue(payload) : Json.MAPPER.readValue(payload, Map.class);
            if (response.containsKey("workerError")) throw new ServiceException(422, "ENGINE_INPUT_REJECTED", String.valueOf(response.get("message")));
            return response;
        } finally {
            if (acquired) finish(process, transfer, out, err);
            else admission.release();
        }
    }
    private void finish(Process process, FutureTask<Void> transfer, Path out, Path err) {
        try {
            if (process != null && process.isAlive()) {
                process.descendants().forEach(ProcessHandle::destroyForcibly);
                process.destroyForcibly();
                process.waitFor(5, TimeUnit.SECONDS);
            }
        } catch (InterruptedException interrupted) {
            Thread.currentThread().interrupt();
        } finally {
            if (transfer != null) transfer.cancel(true);
            if (process != null && process.isAlive()) {
                // Never return a live child's permit. At most PROCESS_LIMIT
                // bounded reapers can exist, and no third child can be spawned.
                Thread.ofVirtual().name("semantic-exit-reaper").start(() -> {
                    while (process.isAlive()) {
                        try { process.waitFor(); } catch (InterruptedException ignored) { /* retain permit until exit */ }
                    }
                    release(out, err);
                });
            } else release(out, err);
        }
    }
    private void release(Path out, Path err) {
        try { if (out != null) cleanup(out); if (err != null) cleanup(err); }
        finally { capacity.release(); admission.release(); }
    }
    private static long remaining(long deadline) throws EngineTimeout {
        long nanos = deadline - System.nanoTime();
        if (nanos <= 0) throw new EngineTimeout();
        return nanos;
    }
    private void cleanup(Path path) {
        for (int attempt = 0; attempt < 20; attempt++) {
            try { Files.deleteIfExists(path); return; }
            catch (IOException e) {
                try { Thread.sleep(50); } catch (InterruptedException interrupted) { Thread.currentThread().interrupt(); break; }
            }
        }
        // Preserve a bounded cleanup record and do not replace an engine timeout with a Windows sharing violation.
        try { Files.writeString(work.resolve("cleanup-pending.log"), path.toAbsolutePath() + System.lineSeparator(), StandardCharsets.UTF_8, StandardOpenOption.CREATE, StandardOpenOption.APPEND); }
        catch (IOException ignored) { System.err.println("Temporary engine output could not be reclaimed; inspect worker-temp"); }
    }
    static final class EngineTimeout extends Exception {}
}
