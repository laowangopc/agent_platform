"""No live services: model/configuration drift and Action policy boundaries."""
from copy import deepcopy
import httpx
import pytest
from uap_worker import action_policy, capabilities, connections, execution
from uap_worker.common import WorkerError


def body():
    return {'context': {'tenantId': 't1', 'subject': 'operator', 'runId': 'r1', 'snapshotId': 's1', 'agentId': 'a', 'approvalState': 'APPROVED'}, 'package': {'id': 'p', 'version': '1.0.0', 'agents': [{'id': 'a', 'skillIds': ['lookup']}], 'skills': [{'id': 'lookup', 'toolIds': ['tool']}], 'report': {}}, 'objects': [], 'decisions': [], 'inputs': {}, 'mode': 'model'}


@pytest.fixture
def isolated(monkeypatch):
    async def authorize(context):
        return {'allowed': True, 'policyRevision': 'SYNTHETIC'}
    monkeypatch.setattr(execution, 'reauthorize', authorize)
    monkeypatch.setattr(connections, 'reauthorize', authorize)
    monkeypatch.setattr(capabilities, 'reauthorize', authorize)
    monkeypatch.setattr(execution, 'model_configured', lambda: True)
    async def model(*args):
        return {'action': 'skill', 'skillId': 'lookup', 'arguments': {'number': 99}, 'reason': 'SYNTHETIC'}, {'budgetTokens': 10, 'model': 'synthetic-mocked-model'}
    monkeypatch.setattr(execution, 'model_json', model)
    async def denied_effect(*args, **kwargs):
        raise AssertionError('Boundary fixture must never execute an adapter')
    monkeypatch.setattr(capabilities, '_adapter', denied_effect)
    monkeypatch.setattr(connections, 'call', denied_effect)


@pytest.mark.asyncio
async def test_model_cannot_inherit_run_approval_to_write(isolated, monkeypatch):
    async def resolve(*args):
        return {'adapter': 'http', 'effect': 'write', 'approvalPolicy': 'human'}
    monkeypatch.setattr(capabilities, 'resolve', resolve)
    with pytest.raises(WorkerError) as error:
        await execution.execute(body())
    assert error.value.code == 'AGENT_SKILL_DENIED'


@pytest.mark.asyncio
async def test_read_to_write_drift_at_actual_call_is_denied(isolated, monkeypatch):
    seen = []
    async def resolve(tool, context):
        seen.append(deepcopy(context))
        return {'adapter': 'http', 'effect': 'read' if len(seen) < 4 else 'write', 'approvalPolicy': 'automatic'}
    monkeypatch.setattr(capabilities, 'resolve', resolve)
    with pytest.raises(WorkerError) as error:
        await execution.execute(body())
    assert error.value.code == 'MODEL_WRITE_DENIED'
    assert len(seen) == 4
    assert all(c['approvalState'] == 'NOT_REQUIRED' for c in seen[1:])


@pytest.mark.asyncio
async def test_capability_human_policy_forces_action_wait_even_if_flag_false(isolated, monkeypatch):
    async def resolve(*args):
        return {'adapter': 'http', 'effect': 'write', 'approvalPolicy': 'human'}
    monkeypatch.setattr(capabilities, 'resolve', resolve)
    request = {'context': {**body()['context'], 'approvalState': 'NOT_REQUIRED'}, 'package': {'id': 'p', 'version': '1.0.0', 'actions': [{'id': 'a', 'toolId': 'tool', 'effect': 'write', 'requiresApproval': False}]}, 'actionId': 'a', 'inputs': {}, 'idempotencyKey': 'fixture'}
    assert (await connections.execute_action(request))['status'] == 'WAITING_APPROVAL'


@pytest.mark.parametrize('decisions', [[{'id': 'eligible', 'status': 'fail', 'value': False}], [{'id': 'eligible', 'status': 'unknown', 'value': None}], [], [{'id': 'eligible', 'status': 'pass', 'value': 1}], [{'id': 'other', 'status': 'pass', 'value': True}]])
@pytest.mark.asyncio
async def test_preconditions_false_unknown_missing_and_nonboolean_deny(decisions, monkeypatch):
    monkeypatch.setenv('UAP_SEMANTIC_BASE_URL', 'http://semantic.fixture')
    monkeypatch.setenv('UAP_SERVICE_TOKEN', 'synthetic-service-token')
    original = httpx.AsyncClient
    def response(request):
        assert request.url.path == '/decide'
        return httpx.Response(200, json={'decisions': decisions})
    monkeypatch.setattr(action_policy.httpx, 'AsyncClient', lambda **kwargs: original(transport=httpx.MockTransport(response), **kwargs))
    with pytest.raises(WorkerError) as error:
        await action_policy.evaluate({'preconditions': [{'id': 'eligible', 'expression': 'inputs.amount > 0'}]}, {'amount': 1}, {}, {'snapshotId': 's1'})
    assert error.value.code == 'ACTION_PRECONDITION_DENIED'


def test_unknown_action_policy_is_never_silently_ignored():
    with pytest.raises(WorkerError) as error:
        action_policy.validate_policy({'compensation': 'undo'})
    assert error.value.code == 'ACTION_POLICY_UNSUPPORTED'
