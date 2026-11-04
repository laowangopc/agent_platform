from copy import deepcopy
from uap_worker.common import digest
from uap_worker.rendering import render
from uap_worker.report_projection import report_metadata
from uap_worker.common import WorkerError
import pytest


def test_sealed_report_keeps_business_result_and_full_evidence_binding_without_trace_duplication():
    result = {'summary': '已核验', 'facts': [], 'decisions': [], 'citations': [], 'limitations': [], 'modelUsed': False}
    context = {'runId': 'run-a', 'snapshotId': 'snapshot-a', 'snapshotDigest': 'a' * 64,
               'sourceMode': 'mock', 'environmentId': 'isolated-mock',
               'assemblyManifest': {'id': 'assembly-a', 'digest': 'b' * 64, 'source': 'x' * 2_100_000},
               'resolvedSemanticMappings': [{'id': 'm', 'version': '1.1.0', 'digest': 'c' * 64, 'definition': {'raw': 'x' * 1000}}]}
    evidence = {'context': context, 'resultDigest': digest(result), 'snapshotId': 'snapshot-a',
                'skillExecution': [{'skillId': 'inspect', 'status': 'COMPLETED', 'planDigest': 'd' * 64,
                                    'output': {'largeEvidence': 'y' * 2_100_000}, 'steps': []}],
                'toolExecution': [{'capabilityId': 'read', 'argumentsDigest': 'e' * 64,
                                   'sourceProvenance': {'sourceMode': 'mock', 'sourceDigest': 'f' * 64},
                                   'result': {'raw': 'z' * 1000}}]}
    data = {'result': result, 'evidence': evidence, 'evidenceDigest': digest(evidence), 'context': context}
    before = deepcopy(data)
    projected, bound_context = report_metadata(data, context)
    assert data == before
    assert projected['result'] is result
    assert projected['evidenceDigest'] == projected['evidence']['fullEvidenceDigest'] == digest(evidence)
    assert projected['evidence']['skillExecution'][0]['outputDigest'] == digest(evidence['skillExecution'][0]['output'])
    assert projected['evidence']['toolExecution'][0]['sourceProvenance']['sourceDigest'] == 'f' * 64
    assert 'definition' not in bound_context['resolvedSemanticMappings'][0]
    assert bound_context['contextDigest'] == digest(context)
    rendered = render('<html><body>{{ result.summary }} {{ evidence.fullEvidenceDigest }}</body></html>', data, context, require_result=True)
    assert '已核验' in rendered['html'] and digest(evidence) in rendered['html']
    assert rendered['resultDigest'] == digest(result)
    assert len(str(projected)) < 10_000


def test_unsealed_legacy_report_scope_is_unchanged():
    evidence = {'skillExecution': [{'output': {'requiredLegacyField': 4}}]}
    data, context = {'evidence': evidence}, {'runId': 'legacy'}
    projected, projected_context = report_metadata(data, context)
    assert projected is data and projected_context is context


def test_template_field_projection_keeps_required_values_loops_and_source_banner():
    result = {'summary': '核验结论', 'facts': [{'id': 'customer-a', 'type': '客户', 'values': {'raw': 'x' * 2_100_000}}],
              'decisions': [], 'citations': [], 'limitations': [], 'modelUsed': False,
              'skills': [{'skillId': 'inspect', 'status': 'COMPLETED', 'output': {'needed': '保留', 'raw': 'y' * 2_100_000}}]}
    context = {'assemblyManifest': {'id': 'sealed'}, 'sourceMode': 'mock', 'environmentId': 'fixture'}
    data = {**result, 'result': result, 'objects': result['facts']}
    template = '<html><body>{{ data.result.summary }} {% for f in result.facts %}{{ f.id }}:{{ f.type }}{% endfor %}</body></html>'
    rendered = render(template, data, context, require_result=True)
    assert '核验结论' in rendered['html'] and 'customer-a:客户' in rendered['html']
    assert 'data-uap-source-mode="mock"' in rendered['html'] and 'fixture' in rendered['html']
    assert rendered['resultDigest'] == digest(result)
    assert result['facts'][0]['values']['raw'] == 'x' * 2_100_000


@pytest.mark.parametrize('expression', ['{{ result | tojson }}', '{{ result.facts[inputs.key] | tojson }}'])
def test_explicit_whole_or_dynamic_value_keeps_size_guard(expression):
    result = {'summary': 'large', 'facts': [{'id': 'large-source', 'type': 'source', 'values': {'raw': 'x' * 2_100_000}}],
              'decisions': [], 'citations': [], 'limitations': [], 'modelUsed': False}
    with pytest.raises(WorkerError) as error:
        render('<html><body>' + expression + '</body></html>', {'result': result, 'inputs': {'key': 0}},
               {'assemblyManifest': {'id': 'sealed'}}, require_result=True)
    assert error.value.code == 'RENDER_DATA_TOO_LARGE'
