"""Worker traces and metrics (ADR 0007).

Traces: OpenTelemetry, exported over OTLP/HTTP only when OTEL_EXPORTER_OTLP_ENDPOINT is set (the --observability
overlay). Incoming FastAPI requests continue the caller's W3C trace (Core sends `traceparent`); outgoing httpx calls
and Temporal workflows/activities carry it on.

Nothing private leaves the process: every exported span passes `SafeSpanExporter`, which keeps only allow-listed
attributes, reduces URLs to scheme://host:port, and drops exception messages (they can contain provider bodies).
Code in this package sets only low-cardinality, non-content attributes: model and provider names, token counts,
durations, capability ids, status codes. Never prompts, model output, tool arguments, credentials or headers.

Metrics: prometheus_client on UAP_METRICS_HOST:UAP_METRICS_PORT (default 127.0.0.1:9464; the Compose file binds
0.0.0.0 on the internal network). Labels are low-cardinality only.
"""
from __future__ import annotations

import os
import threading
import time
from contextlib import contextmanager
from typing import Iterator, Sequence
from urllib.parse import urlsplit

from opentelemetry import trace
from opentelemetry.sdk.resources import Resource
from opentelemetry.sdk.trace import ReadableSpan, TracerProvider
from opentelemetry.sdk.trace.export import BatchSpanProcessor, SpanExporter, SpanExportResult
from opentelemetry.sdk.trace.sampling import ParentBased, TraceIdRatioBased
from opentelemetry.trace import SpanKind, Status, StatusCode
from prometheus_client import CollectorRegistry, Counter, Gauge, Histogram, start_http_server

# GenAI semantic conventions are still experimental upstream; the attribute names used here follow this version.
GENAI_SEMCONV = '1.37.0'

ALLOWED_ATTRIBUTES = frozenset({
    'http.request.method', 'http.response.status_code', 'http.route', 'http.method', 'http.status_code',
    'url.scheme', 'server.address', 'server.port', 'network.protocol.version', 'error.type', 'exception.type',
    'gen_ai.system', 'gen_ai.operation.name', 'gen_ai.request.model', 'gen_ai.response.finish_reasons',
    'gen_ai.usage.input_tokens', 'gen_ai.usage.output_tokens',
    'uap.capability.id', 'uap.capability.effect', 'uap.outcome', 'uap.harness.node', 'uap.schema',
    # Temporal interceptor (workflow/activity type names and ids are operational identifiers, not content)
    'temporalWorkflowID', 'temporalRunID', 'temporalActivityID',
})
URL_KEYS = ('url.full', 'http.url')

REGISTRY = CollectorRegistry(auto_describe=True)
MODEL_CALLS = Counter('uap_model_calls', 'Model calls by provider, model and outcome', ['provider', 'model', 'outcome'], registry=REGISTRY)
MODEL_SECONDS = Histogram('uap_model_call_seconds', 'Model call duration', ['provider', 'model'], registry=REGISTRY,
                          buckets=(0.5, 1, 2, 3, 5, 10, 20, 30, 60, 120))
MODEL_TOKENS = Counter('uap_model_tokens', 'Tokens reported by the provider', ['provider', 'model', 'direction'], registry=REGISTRY)
TOOL_CALLS = Counter('uap_tool_calls', 'Capability (tool) calls by capability, effect and outcome',
                     ['capability', 'effect', 'outcome'], registry=REGISTRY)
TOOL_SECONDS = Histogram('uap_tool_call_seconds', 'Capability (tool) call duration', ['capability', 'effect'], registry=REGISTRY,
                         buckets=(0.05, 0.1, 0.25, 0.5, 1, 2, 3, 5, 10, 30))
RUNS_RECOVERED = Counter('uap_runs_recovered_unknown', 'Workbench runs marked UNKNOWN by lease recovery', registry=REGISTRY)
AUTHORIZATION_DENIED = Counter('uap_worker_authorization_denied', 'Core re-authorization denials seen by the Worker', registry=REGISTRY)
VOLUME_FREE = Gauge('uap_volume_free_bytes', 'Free bytes on the Worker data volume (backups and upgrades need 5 GiB)', ['volume'], registry=REGISTRY)
VOLUME_FREE.labels('worker-data').set_function(lambda: _free_bytes(os.getenv('UAP_WORKER_DATA', '/var/lib/uap/worker')))
DB_POOL = Gauge('uap_worker_db_pool', 'Worker PostgreSQL connection pools (size, available, waiting requests): state, knowledge, harness',
                ['pool', 'state'], registry=REGISTRY)
POOL_NAMES = {'state': 'uap-worker-state', 'knowledge': 'uap-knowledge', 'harness': 'uap-harness'}
for _pool in POOL_NAMES:
    for _state in ('size', 'available', 'waiting'):
        DB_POOL.labels(_pool, _state).set_function(lambda pool=_pool, state=_state: _pool_stat(pool, state))

_lock = threading.Lock()
_service: str | None = None
_provider: TracerProvider | None = None
_metrics_started = False


def _free_bytes(path: str) -> float:
    try:
        stats = os.statvfs(path)
    except OSError:
        return float('nan')
    return float(stats.f_bavail * stats.f_frsize)


def _pool_stat(pool: str, state: str) -> float:
    """From psycopg_pool's statistics, summed over this process's pools of that kind (none yet, or SQLite: NaN)."""
    from . import state_db
    name = POOL_NAMES[pool]
    pools = [p for p in list(state_db._pools.values()) + state_db.async_pools() if getattr(p, 'name', '') == name]
    if not pools:
        return float('nan')
    key = {'size': 'pool_size', 'available': 'pool_available', 'waiting': 'requests_waiting'}[state]
    return float(sum(p.get_stats().get(key, 0) for p in pools))


def _label(value) -> str:
    text = str(value or '')
    return text if 0 < len(text) <= 64 and text.replace('-', '').replace('_', '').replace('.', '').replace(':', '').replace('@', '').isalnum() else 'other'


class SafeSpanExporter(SpanExporter):
    """Wraps the real exporter; spans leave the process with allow-listed attributes only."""

    def __init__(self, inner: SpanExporter):
        self.inner = inner

    @staticmethod
    def clean(span: ReadableSpan) -> ReadableSpan:
        attributes = {}
        for key, value in (span.attributes or {}).items():
            if key in URL_KEYS and isinstance(value, str):
                parts = urlsplit(value)
                if parts.scheme and parts.hostname:
                    attributes['url.scheme'] = parts.scheme
                    attributes['server.address'] = parts.hostname
                    if parts.port:
                        attributes['server.port'] = parts.port
            elif key in ALLOWED_ATTRIBUTES:
                attributes[key] = value
        events = []
        for event in span.events:
            if event.name == 'exception':
                kept = {k: v for k, v in (event.attributes or {}).items() if k == 'exception.type'}
                events.append(type(event)(event.name, kept, event.timestamp))
        status = span.status
        if status.description:
            status = Status(status.status_code)  # descriptions can carry exception text
        return ReadableSpan(name=span.name, context=span.context, parent=span.parent, resource=span.resource,
                            attributes=attributes, events=events, links=span.links, kind=span.kind, status=status,
                            start_time=span.start_time, end_time=span.end_time, instrumentation_scope=span.instrumentation_scope)

    def export(self, spans: Sequence[ReadableSpan]) -> SpanExportResult:
        return self.inner.export([self.clean(span) for span in spans])

    def shutdown(self) -> None:
        self.inner.shutdown()

    def force_flush(self, timeout_millis: int = 30000) -> bool:
        return self.inner.force_flush(timeout_millis)


def setup(service: str) -> None:
    """Install the tracer provider once per process; spans are exported over OTLP only when it is configured."""
    global _service, _provider
    with _lock:
        if _service is not None:
            return
        try:
            rate = float(os.getenv('UAP_TRACE_SAMPLING', '1.0'))
        except ValueError:
            rate = 1.0
        resource = Resource.create({'service.name': os.getenv('OTEL_SERVICE_NAME') or service, 'service.namespace': 'uap'})
        _provider = TracerProvider(resource=resource, sampler=ParentBased(TraceIdRatioBased(max(0.0, min(1.0, rate)))))
        if os.getenv('OTEL_EXPORTER_OTLP_ENDPOINT'):
            from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
            _provider.add_span_processor(BatchSpanProcessor(SafeSpanExporter(OTLPSpanExporter())))
        trace.set_tracer_provider(_provider)
        _service = service
        from opentelemetry.instrumentation.httpx import HTTPXClientInstrumentor
        instrumentor = HTTPXClientInstrumentor()
        if not instrumentor.is_instrumented_by_opentelemetry:
            instrumentor.instrument(tracer_provider=_provider)


def add_exporter_for_tests(exporter: SpanExporter) -> None:
    """TEST_ONLY: also send every finished span, through the same SafeSpanExporter, to `exporter`."""
    setup('uap-worker-test')
    from opentelemetry.sdk.trace.export import SimpleSpanProcessor
    _provider.add_span_processor(SimpleSpanProcessor(SafeSpanExporter(exporter)))


def start_metrics_server() -> None:
    """Expose /metrics once per process (no-op when UAP_METRICS_PORT is 0 or empty)."""
    global _metrics_started
    port = os.getenv('UAP_METRICS_PORT', '9464')
    with _lock:
        if _metrics_started or not port or port == '0':
            return
        try:
            start_http_server(int(port), addr=os.getenv('UAP_METRICS_HOST', '127.0.0.1'), registry=REGISTRY)
        except OSError:  # a second process on the host (tests, a local run): serve without metrics rather than fail
            import logging
            logging.getLogger(__name__).warning('metrics port %s is in use; /metrics not served by this process', port)
            return
        _metrics_started = True


def instrument_app(app, service: str = 'uap-worker') -> None:
    """FastAPI server spans (continuing the caller's trace) and the metrics endpoint at startup."""
    setup(service)
    from opentelemetry.instrumentation.fastapi import FastAPIInstrumentor
    # /health is traced: Core's /api/system probes it, which makes one Core -> Worker/Semantic trace per probe.
    FastAPIInstrumentor.instrument_app(app, tracer_provider=trace.get_tracer_provider(), exclude_spans=['receive', 'send'])
    app.router.on_startup.append(start_metrics_server)


def temporal_interceptors() -> list:
    from temporalio.contrib.opentelemetry import TracingInterceptor
    return [TracingInterceptor(tracer=trace.get_tracer('uap.temporal'))]


def tracer():
    return trace.get_tracer('uap.worker')


@contextmanager
def model_span(provider: str, model: str) -> Iterator[dict]:
    """One span and the model metrics for a model call. The caller fills `usage` and `finish`; no content."""
    record = {'usage': {}, 'finish': None}
    started = time.monotonic()
    outcome = 'ok'
    with tracer().start_as_current_span('chat ' + _label(model), kind=SpanKind.CLIENT) as span:
        span.set_attribute('gen_ai.operation.name', 'chat')
        span.set_attribute('gen_ai.system', _label(provider))
        span.set_attribute('gen_ai.request.model', _label(model))
        try:
            yield record
        except BaseException as error:
            outcome = _label(getattr(error, 'code', type(error).__name__))
            span.set_attribute('error.type', outcome)
            span.set_status(Status(StatusCode.ERROR))
            raise
        finally:
            usage = record['usage'] if isinstance(record['usage'], dict) else {}
            for key, direction in (('prompt_tokens', 'input'), ('completion_tokens', 'output')):
                value = usage.get(key)
                if isinstance(value, int) and not isinstance(value, bool) and value >= 0:
                    span.set_attribute('gen_ai.usage.' + direction + '_tokens', value)
                    MODEL_TOKENS.labels(_label(provider), _label(model), direction).inc(value)
            if isinstance(record['finish'], str):
                span.set_attribute('gen_ai.response.finish_reasons', [_label(record['finish'])])
            span.set_attribute('uap.outcome', outcome)
            MODEL_CALLS.labels(_label(provider), _label(model), outcome).inc()
            MODEL_SECONDS.labels(_label(provider), _label(model)).observe(time.monotonic() - started)


@contextmanager
def tool_span(capability: str, effect: str) -> Iterator[None]:
    started = time.monotonic()
    outcome = 'ok'
    with tracer().start_as_current_span('tool ' + _label(capability), kind=SpanKind.INTERNAL) as span:
        span.set_attribute('uap.capability.id', _label(capability))
        span.set_attribute('uap.capability.effect', _label(effect))
        try:
            yield
        except BaseException as error:
            outcome = _label(getattr(error, 'code', type(error).__name__))
            span.set_attribute('error.type', outcome)
            span.set_status(Status(StatusCode.ERROR))
            raise
        finally:
            span.set_attribute('uap.outcome', outcome)
            TOOL_CALLS.labels(_label(capability), _label(effect), outcome).inc()
            TOOL_SECONDS.labels(_label(capability), _label(effect)).observe(time.monotonic() - started)


def traced_node(name: str):
    """Decorator for Harness graph nodes: one span per node execution."""
    def wrap(function):
        import functools

        @functools.wraps(function)
        async def run(*args, **kwargs):
            with tracer().start_as_current_span('harness ' + name) as span:
                span.set_attribute('uap.harness.node', name)
                return await function(*args, **kwargs)
        return run
    return wrap
