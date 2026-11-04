"""Document drafting uses synthetic callback envelopes, never a real business signature."""
from copy import deepcopy
import json
from unittest.mock import AsyncMock

import httpx
import pytest

from uap_worker import capabilities, drafting
from uap_worker.common import WorkerError, canonical, digest
from uap_worker.definitions import validate_definitions
from uap_worker.rendering import validate_html


@pytest.fixture
def bound():
    template = {'id': 'contract-draft', 'version': '1.0.0', 'agentIds': ['drafter'],
                'template': '客户：{{ customerName }}\n金额：{{ amount }}',
                'inputSchema': {'type': 'object', 'properties': {'customerName': {'type': 'string'}, 'amount': {'type': 'number', 'minimum': 0}}, 'required': ['customerName', 'amount'], 'additionalProperties': False},
                'bindings': {key: {'objectType': 'Record', 'objectIdInput': 'recordId', 'field': key} for key in ('customerName', 'amount')}}
    binding = {'templateCanonicalJson': canonical(template), 'inputCanonicalJson': '{"amount":1.0E-7,"customerName":"张三 <script>alert(1)</script>"}',
               'runId': 'r1', 'snapshotId': 's1', 'snapshotDigest': 'b' * 64, 'packageId': 'example', 'packageVersion': '1.0.0', 'sourceMode': 'mock', 'missingFields': [], 'citations': [{'input': 'customerName', 'objectId': 'record-1', 'revision': 2}]}
    context = {'tenantId': 't1', 'subject': 'operator', 'runId': 'r1', 'snapshotId': 's1', 'snapshotDigest': 'b' * 64, 'packageId': 'example', 'version': '1.0.0', 'agentId': 'drafter'}
    return template, binding, context, {'templateId': 'contract-draft', 'templateVersion': '1.0.0'}


def envelope(binding):
    value = deepcopy(binding)
    for key in ('template', 'input'):
        value[key + 'Digest'] = digest(value[key + 'CanonicalJson'].encode('utf-8'))
    encoded = canonical(value)
    return {'bindingJson': encoded, 'bindingDigest': digest(encoded.encode('utf-8'))}


def test_real_body_html_escaping_exact_java_float_and_stable_digests(bound):
    _, binding, context, args = bound
    result = drafting.render_binding(envelope(binding), args, context)
    assert '张三 <script>alert(1)</script>' in result['draftText']
    assert '<script>' not in result['draftHtml'] and '&lt;script&gt;' in result['draftHtml']
    validate_html(result['draftHtml'])
    assert result['complete'] and result['signable'] is False and result['status'] == 'DRAFT_ONLY'
    assert result['draftDigest'] == digest({k: v for k, v in result.items() if k != 'draftDigest'})
    assert result == drafting.render_binding(envelope(binding), args, context)
    assert result['inputDigest'] == digest(binding['inputCanonicalJson'].encode('utf-8'))


def test_missing_material_creates_explicit_incomplete_unsigned_body(bound):
    _, binding, context, args = bound
    binding['inputCanonicalJson'] = '{"amount":3}'
    binding['missingFields'] = ['customerName']
    result = drafting.render_binding(envelope(binding), args, context)
    assert result['complete'] is False and result['missingFields'] == ['customerName']
    assert '资料未齐备' in result['draftText'] and '【待补：customerName】' in result['draftText']
    assert result['signable'] is False


@pytest.mark.parametrize('key,value', [('templateId', 'wrong-template'), ('templateVersion', '2.0.0')])
def test_wrong_template_identity_denied(bound, key, value):
    _, binding, context, args = bound
    args[key] = value
    with pytest.raises(WorkerError, match='identity or content digest'):
        drafting.render_binding(envelope(binding), args, context)


@pytest.mark.parametrize('key,value', [('runId', 'other-run'), ('snapshotId', 'other-snapshot'), ('snapshotDigest', 'c' * 64), ('packageId', 'other'), ('packageVersion', '2.0.0')])
def test_execution_identity_cannot_be_rebound(bound, key, value):
    _, binding, context, args = bound
    binding[key] = value
    with pytest.raises(WorkerError):
        drafting.render_binding(envelope(binding), args, context)


def test_unlisted_agent_and_tampered_envelope_denied(bound):
    _, binding, context, args = bound
    context['agentId'] = 'other'
    with pytest.raises(WorkerError): drafting.render_binding(envelope(binding), args, context)
    context['agentId'] = 'drafter'
    response = envelope(binding)
    response['bindingJson'] = response['bindingJson'].replace('张三', '篡改')
    with pytest.raises(WorkerError): drafting.render_binding(response, args, context)
    response = envelope(binding)
    inner = json.loads(response['bindingJson']);inner['inputCanonicalJson'] = '{}'
    response['bindingJson'] = canonical(inner);response['bindingDigest'] = digest(response['bindingJson'].encode())
    with pytest.raises(WorkerError): drafting.render_binding(response, args, context)


@pytest.mark.parametrize('inputs', [{'customerName': 'SOURCE', 'amount': '100'}, {'customerName': 'SOURCE', 'amount': -1}, {'customerName': 'SOURCE', 'amount': 3, 'injected': 'spoof'}])
def test_present_invalid_or_extra_values_fail_schema(bound, inputs):
    _, binding, context, args = bound
    binding['inputCanonicalJson'] = canonical(inputs)
    with pytest.raises(WorkerError): drafting.render_binding(envelope(binding), args, context)


def test_body_change_requires_new_digest_and_old_draft_cannot_be_collected(bound):
    _, binding, context, args = bound
    first = drafting.render_binding(envelope(binding), args, context)
    binding['inputCanonicalJson'] = '{"amount":20,"customerName":"另一个客户"}'
    second = drafting.render_binding(envelope(binding), args, context)
    assert first['draftDigest'] != second['draftDigest']
    first['draftText'] += '篡改'
    with pytest.raises(WorkerError) as error: drafting.collect([first])
    assert error.value.code == 'DRAFT_DIGEST_INVALID'


def test_template_publication_rejects_unbound_names_code_and_reserved_inputs(bound):
    template, _, _, _ = bound
    for source in ('{{ unboundName }}', '{{ customerName.__class__ }}', '{{ range(1000) }}', '{% for a in customerName %}{% for b in customerName %}x{% endfor %}{% endfor %}'):
        value = deepcopy(template);value['template'] = source
        with pytest.raises(WorkerError): drafting.validate_templates({'draftTemplates': [value]})
    value = deepcopy(template);value['bindings']['result'] = value['bindings'].pop('amount')
    with pytest.raises(WorkerError): drafting.validate_templates({'draftTemplates': [value]})


def test_document_tool_is_readonly_publishable_and_rejects_input_override(bound):
    template, _, _, _ = bound
    body = {'context': {'tenantId': 't1', 'subject': 'operator'}, 'package': {'draftTemplates': [template], 'skills': [{'id': 'draft', 'toolIds': ['document.draft']}], 'agents': [{'id': 'drafter', 'skillIds': ['draft']}]}}
    specs = validate_definitions(body)['capabilities']
    assert specs[0]['id'] == 'document.draft' and specs[0]['effect'] == 'read'
    with pytest.raises(WorkerError): capabilities._schema(capabilities.registry()['document.draft']['inputSchema'], {'templateId': 'contract-draft', 'templateVersion': '1.0.0', 'amount': 999}, 'Draft args')


@pytest.mark.asyncio
async def test_callback_only_sends_ids_and_persisted_context_and_denies_revocation(bound, monkeypatch):
    _, binding, context, args = bound
    monkeypatch.setenv('UAP_CORE_BASE_URL', 'http://core.invalid')
    monkeypatch.setenv('UAP_SERVICE_TOKEN', 'fixture-service-secret')
    seen = []
    def handler(request):
        seen.append(json.loads(request.content))
        return httpx.Response(200, json=envelope(binding))
    original = httpx.AsyncClient
    monkeypatch.setattr(drafting.httpx, 'AsyncClient', lambda **kwargs: original(transport=httpx.MockTransport(handler), **kwargs))
    result = await drafting.generate(args, context)
    assert result['complete'] and set(seen[0]) == {'tenantId', 'subject', 'agentId', 'templateId', 'templateVersion'}
    monkeypatch.setattr(drafting.httpx, 'AsyncClient', lambda **kwargs: original(transport=httpx.MockTransport(lambda _: httpx.Response(403)), **kwargs))
    with pytest.raises(WorkerError) as error: await drafting.generate(args, context)
    assert error.value.code == 'DRAFT_BINDING_DENIED'


@pytest.mark.asyncio
async def test_execution_and_harness_publish_actual_draft_into_report_and_checkpoint(bound, monkeypatch, tmp_path):
    from uap_worker import execution
    from uap_worker.harness import graph
    import base64
    _, binding, context, args = bound
    draft = drafting.render_binding(envelope(binding), args, context)
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path));monkeypatch.setenv('UAP_SECRET_KEY', base64.b64encode(bytes(range(32))).decode())
    monkeypatch.setattr(execution, 'reauthorize', AsyncMock(return_value={'allowed': True}));monkeypatch.setattr(graph, 'reauthorize', AsyncMock(return_value={'allowed': True}))
    monkeypatch.setattr(capabilities, 'resolve', AsyncMock(return_value={'effect': 'read'}))
    call = AsyncMock(return_value={'capabilityId': 'document.draft', 'effect': 'read', 'argumentsDigest': digest(args), 'result': draft})
    monkeypatch.setattr(capabilities, 'call', call)
    package = {'id': 'example', 'version': '1.0.0', 'name': 'Draft fixture', 'agents': [{'id': 'drafter', 'skillIds': ['draft']}], 'skills': [{'id': 'draft', 'toolIds': ['document.draft']}], 'report': {}}
    body = {'context': context, 'package': package, 'inputs': {'skills': {'draft': {'tools': {'document.draft': args}}}}, 'objects': [], 'decisions': [], 'mode': 'deterministic'}
    for runner in (execution.execute, graph.execute):
        output = await runner(deepcopy(body))
        assert output['result']['documentDraft']['draftDigest'] == draft['draftDigest']
        assert '草稿，仅供业务复核' in output['reportHtml'] and '&lt;script&gt;' in output['reportHtml']
        assert '<script>' not in output['reportHtml']
    calls = call.await_count
    repeated = await graph.execute(deepcopy(body))
    assert repeated['result']['documentDraft']['draftText'] == draft['draftText'] and call.await_count == calls


@pytest.mark.asyncio
async def test_workflow_report_and_human_pending_bind_exact_document_digest(bound, monkeypatch):
    from uap_worker import workflow_engine as engine
    _, binding, context, args = bound
    draft = drafting.render_binding(envelope(binding), args, context)
    monkeypatch.setattr(engine, 'reauthorize', AsyncMock(return_value={'allowed': True}))
    output = await engine.finish_domain({'body': {'context': context, 'package': {'id': 'example', 'version': '1.0.0'}, 'objects': [], 'inputs': {}}, 'outputs': {'root:draft:1': {'result': {'documentDrafts': [draft]}, 'evidence': {}}}, 'states': {}, 'finishedAt': '2026-10-24T00:00:00Z'})
    assert output['result']['documentDraft']['draftDigest'] == draft['draftDigest']
    assert '草稿，仅供业务复核' in output['reportHtml']
    instance = engine.DomainWorkflow();instance.states['root:review:1'] = {}
    instance.check = AsyncMock(return_value={'allowed': True})
    async def resolve(*args, **kwargs):
        pending = instance.pending['root:review:1']
        assert pending['draftDigest'] == draft['draftDigest'] and pending['draftDigests'] == [draft['draftDigest']]
        assert pending['documentDrafts'][0]['draftText'] == draft['draftText']
        instance.decisions['root:review:1'] = {'decision': 'approve', 'subject': 'reviewer'}
    monkeypatch.setattr(engine.workflow, 'wait_condition', resolve)
    await instance.approval('root:review:1', {'id': 'review'}, 'prior-output-revision', context, [draft])
    assert not instance.pending
