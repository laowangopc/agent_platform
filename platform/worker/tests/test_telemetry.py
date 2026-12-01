"""ADR 0007: Worker spans continue the caller's trace, carry it onward, and never export content or credentials.

TEST_ONLY local servers; no model or business service is contacted.
"""
import asyncio
import http.server
import threading

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient
from opentelemetry.sdk.trace.export.in_memory_span_exporter import InMemorySpanExporter

from uap_worker import telemetry

SECRET = 'TEST_ONLY_secret_value_0123456789'
TRACE = '4bf92f3577b34da6a3ce929d0e0e4736'


@pytest.fixture(scope='module')
def spans():
    exporter = InMemorySpanExporter()
    telemetry.add_exporter_for_tests(exporter)
    return exporter


@pytest.fixture
def stub():
    seen = {}

    class Handler(http.server.BaseHTTPRequestHandler):
        def do_GET(self):
            seen['traceparent'] = self.headers.get('traceparent')
            self.send_response(200)
            self.send_header('Content-Length', '2')
            self.end_headers()
            self.wfile.write(b'{}')

        def log_message(self, *args):
            pass
    server = http.server.ThreadingHTTPServer(('127.0.0.1', 0), Handler)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    yield f'http://127.0.0.1:{server.server_address[1]}', seen
    server.shutdown()


def test_request_continues_the_callers_trace_and_carries_it_to_outgoing_calls(spans, stub):
    base, seen = stub
    app = FastAPI()
    telemetry.instrument_app(app, 'uap-worker-test')

    @app.get('/call')
    async def call():
        async with httpx.AsyncClient(trust_env=False) as client:
            await client.get(base + '/tool?token=' + SECRET, headers={'Authorization': 'Bearer ' + SECRET})
        return {'ok': True}
    spans.clear()
    response = TestClient(app).get('/call?api_key=' + SECRET, headers={'traceparent': f'00-{TRACE}-00f067aa0ba902b7-01'})
    assert response.status_code == 200
    assert seen['traceparent'].startswith('00-' + TRACE + '-')
    finished = spans.get_finished_spans()
    assert {span.context.trace_id for span in finished} == {int(TRACE, 16)}
    assert any(span.kind.name == 'CLIENT' and span.attributes.get('server.address') == '127.0.0.1' for span in finished)
    exported = repr([(s.name, dict(s.attributes), [dict(e.attributes) for e in s.events]) for s in finished])
    assert SECRET not in exported and 'token=' not in exported and 'api_key' not in exported


def test_model_and_tool_spans_record_counts_not_content(spans):
    spans.clear()

    async def run():
        with telemetry.model_span('deepseek', 'deepseek-flash') as observed:
            observed['usage'] = {'prompt_tokens': 120, 'completion_tokens': 30, 'secret': SECRET}
            observed['finish'] = 'stop'
        with pytest.raises(RuntimeError):
            with telemetry.tool_span('bank.facts.query', 'read'):
                raise RuntimeError('provider said ' + SECRET)
    before = telemetry.TOOL_CALLS.labels('bank.facts.query', 'read', 'RuntimeError')._value.get()
    asyncio.run(run())
    model, tool = sorted(spans.get_finished_spans(), key=lambda s: s.name)
    assert model.name == 'chat deepseek-flash' and model.attributes['gen_ai.usage.input_tokens'] == 120
    assert model.attributes['gen_ai.usage.output_tokens'] == 30 and model.attributes['gen_ai.system'] == 'deepseek'
    assert tool.attributes['uap.capability.id'] == 'bank.facts.query' and tool.attributes['uap.outcome'] == 'RuntimeError'
    assert telemetry.TOOL_CALLS.labels('bank.facts.query', 'read', 'RuntimeError')._value.get() == before + 1
    exported = repr([(dict(s.attributes), [dict(e.attributes) for e in s.events], s.status.description) for s in (model, tool)])
    assert SECRET not in exported and 'provider said' not in exported


def test_labels_and_attributes_stay_low_cardinality():
    assert telemetry._label('deepseek-flash') == 'deepseek-flash'
    assert telemetry._label('a b/c?d') == 'other' and telemetry._label('x' * 65) == 'other' and telemetry._label(None) == 'other'
