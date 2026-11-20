"""Harness engine checks use synthetic read tools; no model quality claim."""
import asyncio
import base64
from copy import deepcopy
import time
from uap_worker import state_db
from unittest.mock import AsyncMock

import pytest

from uap_worker.common import WorkerError, digest
from uap_worker.harness import context as packing, graph, store


@pytest.fixture
def body(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path))
    monkeypatch.setenv('UAP_SECRET_KEY', base64.b64encode(bytes(range(32))).decode('ascii'))
    monkeypatch.setattr(graph, 'reauthorize', AsyncMock(return_value={'allowed': True}))
    monkeypatch.setattr(graph.capabilities, 'resolve', AsyncMock(return_value={'effect': 'read'}))
    monkeypatch.setattr(graph.capabilities, 'call', AsyncMock(return_value={
        'capabilityId': 'read-one', 'effect': 'read', 'argumentsDigest': 'a' * 64, 'result': {'count': 3}}))
    return {'context': {'tenantId': 't1', 'subject': 'u1', 'runId': 'run1', 'snapshotId': 's1',
                        'packageId': 'example', 'version': '1.0.0', 'agentId': 'a1', 'snapshotDigest': 'b' * 64},
            'package': {'id': 'example', 'version': '1.0.0', 'name': 'Harness fixture',
                        'agents': [{'id': 'a1', 'instructions': 'Analyze authorized evidence', 'skillIds': ['s']}],
                        'skills': [{'id': 's', 'toolIds': ['read-one', 'read-two'], 'inputSchema': {'type': 'object'}}],
                        'report': {'template': '<html><body>{{ result.summary }}</body></html>'}},
            'objects': [{'id': 'o1', 'type': 'Item', 'revision': 1, 'values': {'count': 3}}],
            'decisions': [], 'prompt': 'Count items', 'inputs': {}, 'mode': 'deterministic',
            'harness': {'sessionId': 'session1', 'history': [], 'memories': []}}


@pytest.mark.asyncio
async def test_real_langgraph_checkpoints_reuse_completed_run_without_tools(body):
    output = await graph.execute(body)
    assert output['status'] == 'COMPLETED' and output['result']['modelUsed'] is False
    assert output['evidence']['runtime']['engine'] == 'langgraph'
    assert output['evidence']['runtime']['durability'] == 'sync'
    assert graph.capabilities.call.await_count == 2
    assert (await graph.inspect(body['context']))['hasCheckpoint']
    repeated = await graph.execute(body)
    assert repeated['artifactDigest'] == output['artifactDigest']
    assert graph.capabilities.call.await_count == 2


@pytest.mark.asyncio
async def test_pause_resume_preserves_first_tool_checkpoint(body, monkeypatch):
    original = store.event
    armed = True
    def pause_after_first(context, kind, node, data):
        nonlocal armed
        original(context, kind, node, data)
        if kind == 'tool-completed' and armed:
            armed = False
            store.set_control(context, 'pause')
    monkeypatch.setattr(store, 'event', pause_after_first)
    assert (await graph.execute(body))['status'] == 'PAUSED'
    assert graph.capabilities.call.await_count == 1
    store.set_control(body['context'], 'resume')
    assert (await graph.execute(body))['status'] == 'COMPLETED'
    assert graph.capabilities.call.await_count == 2
    assert any(e['type'] == 'resumed' for e in store.events(body['context'])['events'])


@pytest.mark.asyncio
async def test_failed_read_node_resumes_last_checkpoint_not_finished_read(body):
    success = {'capabilityId': 'read-one', 'effect': 'read', 'argumentsDigest': 'a' * 64, 'result': {'count': 3}}
    graph.capabilities.call.side_effect = [success, WorkerError('READ_UNAVAILABLE', 'Synthetic read failure', 503), success]
    with pytest.raises(WorkerError, match='Synthetic'):
        await graph.execute(body)
    assert graph.capabilities.call.await_count == 2
    assert (await graph.execute(body))['status'] == 'COMPLETED'
    assert graph.capabilities.call.await_count == 3


@pytest.mark.asyncio
async def test_binding_and_owner_scope_reject_changed_resume(body):
    await graph.execute(body)
    changed = deepcopy(body)
    changed['inputs'] = {'amount': 123}
    with pytest.raises(WorkerError) as error:
        await graph.execute(changed)
    assert error.value.code == 'HARNESS_BINDING_CHANGED'
    stranger = {**body['context'], 'subject': 'another-user'}
    with pytest.raises(WorkerError) as error:
        store.events(stranger)
    assert error.value.status == 404


@pytest.mark.asyncio
async def test_write_tools_never_enter_checkpointed_harness(body):
    graph.capabilities.resolve.return_value = {'effect': 'write'}
    with pytest.raises(WorkerError) as error:
        await graph.execute(body)
    assert error.value.code == 'HARNESS_WRITE_DENIED'
    graph.capabilities.call.assert_not_awaited()


@pytest.mark.asyncio
async def test_unconfigured_model_fails_without_tool_or_fake_answer(body, monkeypatch):
    for key in ('UAP_MODEL_BASE_URL', 'UAP_MODEL_NAME', 'UAP_MODEL_API_KEY'):
        monkeypatch.delenv(key, raising=False)
    body['mode'] = 'model'
    with pytest.raises(WorkerError) as error:
        await graph.execute(body)
    assert error.value.code == 'MODEL_NOT_CONFIGURED'
    graph.capabilities.call.assert_not_awaited()


@pytest.mark.asyncio
async def test_cancel_is_terminal_at_safe_boundary(body):
    store.register(body)
    store.set_control(body['context'], 'cancel')
    with pytest.raises(WorkerError) as error:
        await graph.execute(body)
    assert error.value.code == 'HARNESS_CANCELLED'
    with pytest.raises(WorkerError):
        store.set_control(body['context'], 'resume')
    graph.capabilities.call.assert_not_awaited()


def test_context_packing_keeps_rules_and_marks_omitted_facts(body):
    body['decisions'] = [{'id': 'threshold', 'status': 'unknown', 'value': None}]
    body['objects'] = [{'id': str(i), 'type': 'Thing', 'values': {'text': '资料' * 1500}} for i in range(20)]
    body['harness']['history'] = [{'role': 'user', 'content': 'past-' + str(i)} for i in range(50)]
    body['harness']['memories'] = [{'id': 'm1', 'content': 'User preference'}]
    data, report = packing.pack(body, [], [], 10000)
    assert data['ruleDecisions'] == body['decisions']
    assert report['sourceObjectsOmitted'] > 0 and report['semanticSummaryGenerated'] is False
    assert report['historyMessagesOriginal'] == 50
    assert all('digest' in e for e in data['omittedEvidence'])
    assert data['memoryNotes'][0]['kind'] == 'user_note_not_verified_fact'
    assert report['characters'] <= report['limitCharacters']


def test_context_packing_rejects_oversized_mandatory_instructions(body):
    body['prompt'] = 'x' * 100000
    with pytest.raises(WorkerError) as error:
        packing.pack(body, [], [], 10000)
    assert error.value.code == 'HARNESS_CONTEXT_REQUIRED_TOO_LARGE'


def test_context_packing_deduplicates_exact_snapshot_inputs(body):
    source = {'id': 'customer-1', 'type': 'Customer', 'values': {'name': '甲方', 'revisioned': True}, 'revision': 3}
    body['objects'] = [source]
    body['inputs'] = {'customers': [dict(source)], 'targetCustomerId': 'customer-1', 'flag': True}
    data, report = packing.pack(body, [], [], 10000)
    assert report['inputObjectReferences'] == 1
    assert data['inputs']['customers'][0]['citationId'] == 'fact-1'
    assert set(data['inputs']['customers'][0]) == {'citationId'}


@pytest.mark.parametrize('difference', [{'revision': 2}, {'sourceAsOf': '2026-01-01'}, {'extraBusinessField': 'review-needed'}, {'values': {'name': '甲方', 'flag': 1}}])
def test_context_packing_preserves_objects_with_different_metadata(body, difference):
    source = {'id': 'customer-1', 'type': 'Customer', 'values': {'name': '甲方', 'flag': True}, 'revision': 3}
    different = {**source, **difference}
    body['objects'] = [source]
    body['inputs'] = {'customers': [different]}
    data, report = packing.pack(body, [], [], 10000)
    assert data['inputs']['customers'][0] == different
    assert report['inputObjectReferences'] == 0


def test_runtime_lease_excludes_concurrent_executors(body):
    store.register(body)
    lease = store.acquire(body['context'])
    assert store.lease_active(body['context'])
    with pytest.raises(WorkerError) as active:
        store.set_control(body['context'], 'resume')
    assert active.value.code == 'HARNESS_BUSY'
    with pytest.raises(WorkerError) as error:
        store.acquire(body['context'])
    assert error.value.code == 'HARNESS_BUSY'
    store.release(body['context'], lease)
    assert not store.lease_active(body['context'])
    store.release(body['context'], store.acquire(body['context']))


def test_runtime_lease_renewal_excludes_competitor_past_original_expiry(body, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    monkeypatch.setattr(state_db.Connection, 'now', lambda self: clock[0])  # leases use the database clock
    context = body['context']
    store.register(body)
    lease = store.acquire(context, 240)
    clock[0] += 239
    store.renew(context, lease, 240)
    clock[0] += 2
    store.assert_owner(context, lease)
    with pytest.raises(WorkerError) as competitor:
        store.acquire(context)
    assert competitor.value.code == 'HARNESS_BUSY'
    store.release(context, lease)
    assert not store.lease_active(context)


def test_expired_or_wrong_owner_cannot_renew_or_release_successor(body, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    monkeypatch.setattr(state_db.Connection, 'now', lambda self: clock[0])  # leases use the database clock
    context = body['context']
    store.register(body)
    expired = store.acquire(context, 240)
    clock[0] += 240
    with pytest.raises(WorkerError) as lost:
        store.renew(context, expired)
    assert lost.value.code == 'HARNESS_LEASE_LOST'
    replacement = store.acquire(context)
    with pytest.raises(WorkerError) as impostor:
        store.renew(context, expired)
    assert impostor.value.code == 'HARNESS_LEASE_LOST'
    store.release(context, expired)
    store.assert_owner(context, replacement)
    store.release(context, replacement)


def test_runtime_lease_preserves_existing_checkpoint_thread_identity(body):
    expected = digest({'tenant': 't1', 'subject': 'u1', 'run': 'run1'})
    assert store.thread(body['context']) == expected
    compatible = {**body['context'], 'environmentId': 'bank-uat', 'legacyRuntimeIdentity': True}
    assert store.thread(compatible) == expected
    assert store.binding({**body, 'context': compatible}) == store.binding(body)
    assert store.thread({**body['context'], 'environmentId': 'bank-uat'}) != expected


@pytest.mark.asyncio
async def test_runtime_heartbeat_renews_during_blocked_read_and_releases(body, monkeypatch):
    clock = [1000.0]
    monkeypatch.setattr(time, 'time', lambda: clock[0])
    monkeypatch.setattr(state_db.Connection, 'now', lambda self: clock[0])  # leases use the database clock
    monkeypatch.setattr(graph, 'LEASE_RENEW_INTERVAL_SECONDS', 0)
    renewed = asyncio.Event()
    original = store.renew
    def renew(context, lease, ttl):
        original(context, lease, ttl)
        if clock[0] >= 1239:
            renewed.set()
    monkeypatch.setattr(store, 'renew', renew)
    async def read(*args, **kwargs):
        if graph.capabilities.call.await_count == 1:
            clock[0] += 239
            await asyncio.wait_for(renewed.wait(), 2)
            clock[0] += 2
            with pytest.raises(WorkerError) as competitor:
                store.acquire(body['context'])
            assert competitor.value.code == 'HARNESS_BUSY'
        return {'capabilityId': args[0], 'effect': 'read', 'argumentsDigest': 'a' * 64, 'result': {'count': 3}}
    graph.capabilities.call.side_effect = read
    assert (await asyncio.wait_for(graph.execute(body), 5))['status'] == 'COMPLETED'
    assert renewed.is_set() and graph.capabilities.call.await_count == 2
    assert not store.lease_active(body['context'])
    assert not any(t.get_name().startswith('harness-lease-') for t in asyncio.all_tasks())


@pytest.mark.asyncio
async def test_runtime_lease_failure_cancels_inflight_read_before_next_node(body, monkeypatch):
    monkeypatch.setattr(graph, 'LEASE_RENEW_INTERVAL_SECONDS', 0)
    started, cancelled = asyncio.Event(), asyncio.Event()
    original = store.renew
    def renew(context, lease, ttl):
        if started.is_set():
            raise WorkerError('HARNESS_LEASE_LOST', 'Synthetic renewal lost ownership', 409)
        original(context, lease, ttl)
    monkeypatch.setattr(store, 'renew', renew)
    async def blocked_read(*args, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
    graph.capabilities.call.side_effect = blocked_read
    with pytest.raises(WorkerError) as lost:
        await asyncio.wait_for(graph.execute(body), 5)
    assert lost.value.code == 'HARNESS_LEASE_LOST'
    assert cancelled.is_set() and graph.capabilities.call.await_count == 1
    assert not store.lease_active(body['context'])
    assert not any(t.get_name().startswith('harness-') for t in asyncio.all_tasks())


@pytest.mark.asyncio
async def test_runtime_cancellation_joins_read_and_releases_owner(body, monkeypatch):
    monkeypatch.setattr(graph, 'LEASE_RENEW_INTERVAL_SECONDS', 0)
    started, cancelled = asyncio.Event(), asyncio.Event()
    async def blocked_read(*args, **kwargs):
        started.set()
        try:
            await asyncio.Event().wait()
        finally:
            cancelled.set()
    graph.capabilities.call.side_effect = blocked_read
    execution = asyncio.create_task(graph.execute(body))
    await asyncio.wait_for(started.wait(), 5)
    execution.cancel()
    with pytest.raises(asyncio.CancelledError):
        await execution
    assert cancelled.is_set() and not store.lease_active(body['context'])
    assert not any(t.get_name().startswith('harness-') for t in asyncio.all_tasks())


@pytest.mark.asyncio
async def test_runtime_expired_owner_cannot_commit_read_or_clear_replacement_lease(body):
    replacement = []
    async def takeover(*args, **kwargs):
        with store.database() as db:
            db.execute('UPDATE harness_runs SET lease_until=0 WHERE thread_id=?', (store.thread(body['context']),))
        replacement.append(store.acquire(body['context']))
        return {'capabilityId': args[0], 'effect': 'read', 'argumentsDigest': 'a' * 64, 'result': {'count': 3}}
    graph.capabilities.call.side_effect = takeover
    with pytest.raises(WorkerError) as lost:
        await graph.execute(body)
    assert lost.value.code == 'HARNESS_LEASE_LOST'
    assert graph.capabilities.call.await_count == 1
    assert not any(e['type'] == 'tool-completed' for e in store.events(body['context'])['events'])
    store.assert_owner(body['context'], replacement[0])
    store.release(body['context'], replacement[0])


def test_token_metrics_remain_numeric_while_credentials_are_redacted():
    from uap_worker.common import redact
    value = redact({'maxTokens': 2048, 'budgetTokens': 123, 'total_tokens': 42,
                    'accessToken': 'fixture-secret', 'apiKey': 'fixture-key',
                    'tokens': 'a-string-credential', 'nested': {'password': 'fixture'}})
    assert value['maxTokens'] == 2048 and value['budgetTokens'] == 123
    assert value['total_tokens'] == 42
    assert all(value[k] == '[REDACTED]' for k in ('accessToken', 'apiKey', 'tokens'))
    assert value['nested']['password'] == '[REDACTED]'


@pytest.mark.asyncio
async def test_failed_attempts_cannot_reset_tool_budget_on_resume(body):
    body['package']['agents'][0]['budget'] = {'maxToolCalls': 1}
    graph.capabilities.call.side_effect = WorkerError('READ_UNAVAILABLE', 'Synthetic read failure', 503)
    with pytest.raises(WorkerError):
        await graph.execute(body)
    with pytest.raises(WorkerError) as error:
        await graph.execute(body)
    assert error.value.code == 'AGENT_TOOL_BUDGET'
    assert graph.capabilities.call.await_count == 1
    assert (await graph.inspect(body['context']))['attemptUsage']['tool_attempts'] == 1


@pytest.mark.asyncio
async def test_structured_model_loop_uses_whitelist_and_records_context(body, monkeypatch):
    body['mode'] = 'model'
    monkeypatch.setattr(graph, 'model_configured', lambda: True)
    model = AsyncMock(side_effect=[
        ({'action': 'skill', 'skillId': 's', 'arguments': {}, 'reason': 'Read evidence'}, {'budgetTokens': 100}),
        ({'action': 'finish', 'skillId': '', 'arguments': {}, 'reason': 'Evidence collected'}, {'budgetTokens': 100}),
        ({'summary': 'Synthetic model fixture explains count 3', 'citations': ['fact-1', 'tool-1'], 'limitations': []}, {'budgetTokens': 100})])
    monkeypatch.setattr(graph, 'model_json', model)
    output = await graph.execute(body)
    assert output['status'] == 'COMPLETED'
    assert output['result']['modelUsed'] is True
    assert output['result']['skills'][0]['outputCitationIds'] == ['tool-1', 'tool-2']
    assert model.await_count == 3 and graph.capabilities.call.await_count == 2
    runtime = await graph.inspect(body['context'])
    assert runtime['attemptUsage']['model_attempts'] == 3
    assert runtime['attemptUsage']['charged_tokens'] == 300
    assert runtime['contextPacking'][0]['semanticSummaryGenerated'] is False


@pytest.mark.asyncio
async def test_authority_is_rechecked_before_each_tool(body):
    async def revoke_after_first(*args, **kwargs):
        if graph.capabilities.call.await_count > 0:
            raise WorkerError('EXECUTION_DENIED', 'Fixture authority revoked', 403)
        return {'allowed': True}
    graph.reauthorize.side_effect = revoke_after_first
    with pytest.raises(WorkerError) as error:
        await graph.execute(body)
    assert error.value.code == 'EXECUTION_DENIED'
    assert graph.capabilities.call.await_count == 1


@pytest.mark.asyncio
async def test_protocol2_model_claims_are_kept_in_result_evidence_and_checkpoint(body, monkeypatch):
    body['package']['protocolVersion'] = '2.0'
    body['mode'] = 'model'
    body['decisions'] = [{'id': 'check', 'status': 'unknown', 'value': None}]
    claims = [{'ruleId': 'check', 'status': 'unknown', 'citations': ['decision-1']}]
    monkeypatch.setattr(graph, 'model_configured', lambda: True)
    model = AsyncMock(side_effect=[
        ({'action': 'finish', 'skillId': '', 'arguments': {}, 'reason': '已有规则证据'}, {'budgetTokens': 100}),
        ({'summary': '材料不足，当前不能判断业务通过。', 'citations': ['decision-1'], 'limitations': [], 'decisionClaims': claims}, {'budgetTokens': 100})])
    monkeypatch.setattr(graph, 'model_json', model)
    output = await graph.execute(body)
    assert output['result']['decisionClaims'] == output['evidence']['decisionClaims'] == claims
    assert output['evidence']['decisionClaimsDigest'] == digest(claims)
    assert output['evidence']['decisionsDigest'] == digest(body['decisions'])
    assert output['evidence']['packageVersion'] == body['package']['version']
    assert output['evidence']['resultDigest'] == digest(output['result'])
    assert not output['evidence']['decisionClaimsValidation']['arbitraryNarrativeQualityQualified']
    assert 'decisionClaims' in model.await_args.args[1]['required']
    repeated = await graph.execute(body)
    assert repeated['result']['decisionClaims'] == claims and model.await_count == 2


@pytest.mark.asyncio
async def test_protocol2_model_cannot_report_success_without_its_own_claims(body, monkeypatch):
    body['package']['protocolVersion'] = '2.0'
    body['mode'] = 'model'
    body['decisions'] = [{'id': 'check', 'status': 'fail', 'value': False}]
    monkeypatch.setattr(graph, 'model_configured', lambda: True)
    monkeypatch.setattr(graph, 'model_json', AsyncMock(side_effect=[
        ({'action': 'finish', 'skillId': '', 'arguments': {}, 'reason': '已有规则证据'}, {'budgetTokens': 100}),
        ({'summary': '业务核验已经完成。', 'citations': ['decision-1'], 'limitations': []}, {'budgetTokens': 100})]))
    with pytest.raises(WorkerError) as error: await graph.execute(body)
    assert error.value.code == 'MODEL_DECISION_CLAIMS_INVALID'
    assert not any(item['type'] == 'completed' for item in store.events(body['context'])['events'])
