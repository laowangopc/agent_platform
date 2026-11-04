import json
import pytest
from uap_worker import capabilities, sandbox
from uap_worker.common import WorkerError, digest
from uap_worker.rendering import render
from uap_worker.results import DEFAULT_RESULT_SCHEMA, validate_result


def result():
    return {'summary': 'Verified fixture', 'facts': [], 'decisions': [], 'citations': [], 'limitations': ['SYNTHETIC'], 'modelUsed': False}


def test_report_requires_full_result_and_custom_schema_cannot_weaken_it():
    narrative = {'summary': 'Narrative only', 'citations': [], 'limitations': []}
    for custom in (None, {}):
        with pytest.raises(WorkerError):
            render('<p>{{ result.summary }}</p>', {'result': narrative}, result_schema=custom, require_result=True)
    with pytest.raises(WorkerError):
        render('<p>missing result</p>', {}, require_result=True)
    assert validate_result(result())['resultSchemaDigest'] == digest(DEFAULT_RESULT_SCHEMA)


def test_report_local_reference_and_exact_digest_binding():
    schema = {'type': 'object', 'properties': {'summary': {'$ref': '#/$defs/title'}}, '$defs': {'title': {'const': 'Verified fixture'}}}
    template = '<p>{{ result.summary }}</p>'
    rendered = render(template, {'result': result()}, result_schema=schema, require_result=True)
    assert rendered['templateDigest'] == digest(template.encode('utf-8'))
    assert rendered['resultDigest'] == digest(result())
    assert len(rendered['resultSchemaDigest']) == 64
    invalid = result(); invalid['summary'] = 'Other'
    with pytest.raises(WorkerError):
        validate_result(invalid, schema)
    # Plain local anchors keep their document meaning after composition.
    anchored = {'type': 'object', 'properties': {'summary': {'$ref': '#title'}}, '$defs': {'title': {'$anchor': 'title', 'const': 'Verified fixture'}}}
    assert validate_result(result(), anchored)['resultDigest'] == digest(result())


@pytest.mark.parametrize('template', ['{{ value.__class__ }}', '{{ range(10) }}', '{{ value * 1000000 }}', '<img src="file:///secret">', '<a href="https://remote.example">remote</a>', '<div onmouseover="run()">x</div>', '{% for x in xs %}{% for y in xs %}x{% endfor %}{% endfor %}', '{{ value|replace("a", replacement) }}'])
def test_template_code_host_and_growth_boundaries(template):
    with pytest.raises(WorkerError):
        render(template, {'value': 'a' * 10000, 'replacement': 'b' * 10000, 'xs': [1]})
    assert '&lt;script&gt;' in render('<p>{{ value }}</p>', {'value': '<script>'})['html']


@pytest.mark.asyncio
async def test_sandbox_administrator_script_and_image_are_separate_from_user_data(monkeypatch):
    image = 'python@sha256:' + 'a' * 64
    admin_script = 'def main(inputs): return inputs["value"] + 1'
    observed = []
    async def fake_run(script, timeout, inputs, configured_image):
        observed.append((script, inputs, configured_image))
        return {'stdout': json.dumps({'result': 8}), 'truncated': False, 'image': image, 'exitCode': 0, 'containerName': 'synthetic-container'}
    monkeypatch.setattr(sandbox, 'run_python', fake_run)
    config = {'adapter': 'sandbox', 'effect': 'read', 'script': admin_script, 'image': image}
    output = await capabilities._adapter(config, {'value': 7, 'script': 'untrusted text'}, {'tenantId': 't1', 'subject': 'operator'}, None)
    assert output['result'] == 8
    assert observed == [(admin_script, {'value': 7, 'script': 'untrusted text'}, image)]
    for invalid in ({**config, 'effect': 'write'}, {**config, 'image': 'python:latest'}):
        with pytest.raises(WorkerError) as error:
            await capabilities._adapter(invalid, {}, {'tenantId': 't1', 'subject': 'operator'}, None)
        assert error.value.code == 'SANDBOX_POLICY_INVALID'
    assert len(observed) == 1


@pytest.mark.asyncio
async def test_unknown_sandbox_image_is_denied_before_docker(monkeypatch):
    monkeypatch.setenv('UAP_SANDBOX_ALLOWED_IMAGES', '')
    async def forbidden(*args, **kwargs):
        raise AssertionError('Docker must not start for a non-allowlisted image')
    monkeypatch.setattr(sandbox.asyncio, 'create_subprocess_exec', forbidden)
    with pytest.raises(WorkerError) as error:
        await sandbox.run_python('def main(inputs): return inputs', configured_image='python@sha256:' + 'a' * 64)
    assert error.value.code == 'SANDBOX_NOT_CONFIGURED'
