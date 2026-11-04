package ai.uap.semantic;

import static org.junit.jupiter.api.Assertions.*;
import java.io.*;
import java.nio.charset.StandardCharsets;
import java.nio.file.*;
import java.util.*;
import java.util.concurrent.*;
import java.util.concurrent.atomic.*;
import java.util.function.BooleanSupplier;
import java.util.stream.Stream;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.io.TempDir;

/** Controlled child processes exercise real admission/deadlines without loading extra reasoners. */
class WorkerRunnerAdmissionTest {
    @TempDir Path temporary;

    @Test void thirdCallWaitsPastOldOneSecondRejectionAndNeverStartsAThirdProcess() throws Exception {
        var factory = new ControlledFactory();
        var runner = new WorkerRunner(temporary, 5_000, factory);
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            try {
                var first = submit(pool, runner, 1); await(() -> factory.inputs.contains(1));
                var second = submit(pool, runner, 2); await(() -> factory.inputs.contains(2));
                var third = submit(pool, runner, 3); await(() -> runner.waitingCalls() == 1);
                assertThrows(TimeoutException.class, () -> third.get(1_200, TimeUnit.MILLISECONDS));
                assertEquals(2, factory.created.size());
                factory.created.getFirst().complete(); await(() -> factory.inputs.contains(3));
                factory.completeAll();
                assertEquals(true, first.get(2, TimeUnit.SECONDS).get("ok"));
                assertEquals(true, second.get(2, TimeUnit.SECONDS).get("ok"));
                assertEquals(true, third.get(2, TimeUnit.SECONDS).get("ok"));
                assertEquals(2, factory.peak.get());
                try (var files = Files.list(temporary)) { assertEquals(0, files.count()); }
            } finally { factory.automatic = true; factory.completeAll(); }
        }
    }

    @Test void queuedCallsKeepFifoOrderWhenSlotsBecomeFree() throws Exception {
        var factory = new ControlledFactory(); var runner = new WorkerRunner(temporary, 5_000, factory);
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            try {
                var first = submit(pool, runner, 1); await(() -> factory.inputs.contains(1));
                var second = submit(pool, runner, 2); await(() -> factory.inputs.contains(2));
                var third = submit(pool, runner, 3); await(() -> runner.waitingCalls() == 1);
                var fourth = submit(pool, runner, 4); await(() -> runner.waitingCalls() == 2);
                factory.created.get(0).complete(); await(() -> factory.inputs.contains(3));
                assertFalse(factory.inputs.contains(4));
                factory.created.get(1).complete(); await(() -> factory.inputs.contains(4));
                factory.completeAll();
                for (var future : List.of(first, second, third, fourth)) future.get(2, TimeUnit.SECONDS);
                assertEquals(List.of(1, 2, 3, 4), factory.inputs);
                assertEquals(2, factory.peak.get());
            } finally { factory.automatic = true; factory.completeAll(); }
        }
    }

    @Test void exactlyThirtyTwoWaitersFitAndOverflowFailsWithoutSpawningAChild() throws Exception {
        var factory = new ControlledFactory(); var runner = new WorkerRunner(temporary, 10_000, factory);
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            try {
                var jobs = new ArrayList<Future<Map<String,Object>>>();
                jobs.add(submit(pool, runner, 1)); jobs.add(submit(pool, runner, 2));
                await(() -> factory.inputs.containsAll(List.of(1,2)));
                for (int id = 3; id <= 34; id++) jobs.add(submit(pool, runner, id));
                await(() -> runner.waitingCalls() == WorkerRunner.QUEUE_LIMIT);
                var rejection = assertThrows(ServiceException.class, () -> runner.call(Map.of("id", 35)));
                assertEquals(429, rejection.status); assertEquals("ENGINE_BUSY", rejection.code);
                assertEquals(2, factory.created.size());
                factory.automatic = true; factory.completeAll();
                for (var job : jobs) assertEquals(true, job.get(3, TimeUnit.SECONDS).get("ok"));
                assertEquals(true, runner.call(Map.of("id", 36)).get("ok"));
                assertEquals(2, factory.peak.get()); assertEquals(0, runner.waitingCalls());
            } finally { factory.automatic = true; factory.completeAll(); }
        }
    }

    @Test void expiredQueuedCallDoesNotCreateOrKillAProcessAndItsAdmissionIsReturned() throws Exception {
        var factory = new ControlledFactory(); factory.slowTermination = true;
        var runner = new WorkerRunner(temporary, 1_200, factory);
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            try {
                var first = submit(pool, runner, 1); var second = submit(pool, runner, 2);
                await(() -> factory.inputs.containsAll(List.of(1,2)));
                var waiting = submit(pool, runner, 3); await(() -> runner.waitingCalls() == 1);
                var failure = assertThrows(ExecutionException.class, () -> waiting.get(3, TimeUnit.SECONDS));
                assertInstanceOf(WorkerRunner.EngineTimeout.class, failure.getCause());
                assertEquals(2, factory.created.size());
                factory.completeAll();
                for (var job : List.of(first, second)) assertInstanceOf(WorkerRunner.EngineTimeout.class, assertThrows(ExecutionException.class, () -> job.get(2, TimeUnit.SECONDS)).getCause());
                assertEquals(2, factory.kills.get(), "Only the two timed-out existing children may be terminated");
                factory.automatic = true;
                assertEquals(true, runner.call(Map.of("id", 4)).get("ok"));
                assertEquals(2, factory.peak.get());
            } finally { factory.automatic = true; factory.completeAll(); }
        }
    }

    @Test void waitingConsumesTheExecutionBudgetInsteadOfStartingANewTimeout() throws Exception {
        var factory = new ControlledFactory(); var runner = new WorkerRunner(temporary, 1_000, factory);
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            try {
                var first = submit(pool, runner, 1);
                await(() -> factory.inputs.contains(1));
                var second = submit(pool, runner, 2);
                await(() -> factory.inputs.contains(2));
                var began = new AtomicLong();var third = pool.submit(() -> { began.set(System.nanoTime());return runner.call(Map.of("id",3)); });
                await(() -> runner.waitingCalls() == 1); Thread.sleep(350);
                factory.created.getFirst().complete(); await(() -> factory.inputs.contains(3));
                var failure = assertThrows(ExecutionException.class, () -> third.get(2, TimeUnit.SECONDS));
                long elapsed = TimeUnit.NANOSECONDS.toMillis(System.nanoTime() - began.get());
                assertInstanceOf(WorkerRunner.EngineTimeout.class, failure.getCause());
                assertTrue(elapsed >= 900 && elapsed < 1_250, "Queue and execution must share 1000ms, observed " + elapsed);
                factory.completeAll(); first.get(2, TimeUnit.SECONDS);
                assertInstanceOf(WorkerRunner.EngineTimeout.class, assertThrows(ExecutionException.class, () -> second.get(2, TimeUnit.SECONDS)).getCause());
                assertEquals(2, factory.peak.get());
                factory.automatic = true;
                assertEquals(true, runner.call(Map.of("id", 4)).get("ok"));
            } finally { factory.automatic = true; factory.completeAll(); }
        }
    }

    @Test void interruptedWaiterDoesNotLeakAdmissionOrStartAChild() throws Exception {
        var factory = new ControlledFactory(); var runner = new WorkerRunner(temporary, 5_000, factory);
        try (var pool = Executors.newVirtualThreadPerTaskExecutor()) {
            try {
                var first = submit(pool, runner, 1); var second = submit(pool, runner, 2);
                await(() -> factory.inputs.containsAll(List.of(1,2)));
                var waiting = submit(pool, runner, 3); await(() -> runner.waitingCalls() == 1);
                waiting.cancel(true); await(() -> runner.waitingCalls() == 0);
                assertEquals(2, factory.created.size());
                factory.automatic = true; factory.completeAll();
                first.get(2, TimeUnit.SECONDS); second.get(2, TimeUnit.SECONDS);
                assertEquals(true, runner.call(Map.of("id", 4)).get("ok"));
            } finally { factory.automatic = true; factory.completeAll(); }
        }
    }

    private static Future<Map<String,Object>> submit(ExecutorService pool, WorkerRunner runner, int id) {
        return pool.submit(() -> runner.call(Map.of("id", id)));
    }
    private static void await(BooleanSupplier condition) throws InterruptedException {
        long until = System.nanoTime() + TimeUnit.SECONDS.toNanos(3);
        while (!condition.getAsBoolean() && System.nanoTime() < until) Thread.sleep(5);
        assertTrue(condition.getAsBoolean(), "Concurrent test state did not become ready");
    }
    private static final class ControlledFactory implements WorkerRunner.ProcessFactory {
        final List<ControlledProcess> created = new CopyOnWriteArrayList<>();
        final List<Integer> inputs = new CopyOnWriteArrayList<>();
        final AtomicInteger active = new AtomicInteger(), peak = new AtomicInteger(), kills = new AtomicInteger();
        volatile boolean automatic, slowTermination;
        public Process start(ProcessBuilder builder) {
            var child = new ControlledProcess(this, builder.redirectOutput().file().toPath());
            created.add(child); peak.accumulateAndGet(active.incrementAndGet(), Math::max);
            if (automatic) child.complete();
            return child;
        }
        void completeAll() { for (var child : created) child.complete(); }
    }
    private static final class ControlledProcess extends Process {
        final ControlledFactory factory; final Path output;
        final AtomicBoolean alive = new AtomicBoolean(true), killed = new AtomicBoolean();
        final AtomicBoolean recorded = new AtomicBoolean();
        final CountDownLatch exited = new CountDownLatch(1);
        final OutputStream input;
        ControlledProcess(ControlledFactory factory, Path output) {
            this.factory = factory; this.output = output;
            input = new ByteArrayOutputStream() {
                public void close() throws IOException {
                    super.close(); if(recorded.compareAndSet(false,true)){var request = Json.MAPPER.readValue(toByteArray(), Map.class);
                    factory.inputs.add(((Number) request.get("id")).intValue());}
                }
            };
        }
        void complete() {
            if (alive.compareAndSet(true, false)) {
                try { Files.writeString(output, "UAP_RESULT:{\"ok\":true}\n", StandardCharsets.UTF_8); }
                catch (IOException failure) { throw new UncheckedIOException(failure); }
                finally { alive.set(false); factory.active.decrementAndGet(); exited.countDown(); }
            }
        }
        public OutputStream getOutputStream() { return input; }
        public InputStream getInputStream() { return InputStream.nullInputStream(); }
        public InputStream getErrorStream() { return InputStream.nullInputStream(); }
        public boolean waitFor(long time, TimeUnit unit) throws InterruptedException { return exited.await(time, unit); }
        public int waitFor() throws InterruptedException { exited.await(); return 0; }
        public int exitValue() { if (alive.get()) throw new IllegalThreadStateException(); return 0; }
        public boolean isAlive() { return alive.get(); }
        public Stream<ProcessHandle> descendants() { return Stream.empty(); }
        public void destroy() { if (killed.compareAndSet(false, true)) factory.kills.incrementAndGet(); if (!factory.slowTermination) complete(); }
        public Process destroyForcibly() { destroy(); return this; }
    }
}
