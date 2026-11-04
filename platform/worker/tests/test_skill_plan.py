"""Executable Skill contracts and journal recovery; all fixtures are synthetic."""
import base64
from copy import deepcopy
from unittest.mock import AsyncMock

import pytest

from uap_worker import skill_plan as plans
from uap_worker.common import WorkerError, digest
from uap_worker.skills import parse_skill


def skill(steps=None):
    return {'id': 'inspect-record', 'name': '通用记录核验', 'version': '1.0.0',
            'inputSchema': {'type': 'object'}, 'outputSchema': {'type': 'object'},
            'toolIds': ['read-record'], 'dependencies': [],
            'skillSpec': {'schemaVersion': '1.0', 'entryStepId': 'read', 'steps': steps or [
                {'id': 'read', 'type': 'tool', 'toolId': 'read-record', 'inputs': {}, 'next': 'finish'},
                {'id': 'finish', 'type': 'return', 'value': {'$path': 'steps.read'}}]}}


@pytest.fixture
def body(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_WORKER_DATA', str(tmp_path))
    monkeypatch.setenv('UAP_SECRET_KEY', base64.b64encode(bytes(range(32))).decode('ascii'))
    monkeypatch.setattr(plans, 'reauthorize', AsyncMock(return_value={'allowed': True}))
    monkeypatch.setattr(plans.capabilities, 'reauthorize', AsyncMock(return_value={'allowed': True}))
    monkeypatch.setattr(plans.capabilities, 'resolve', AsyncMock(return_value={'id': 'read-record', 'effect': 'read'}))
    monkeypatch.setattr(plans.capabilities, 'call', AsyncMock(return_value={
        'capabilityId': 'read-record', 'effect': 'read', 'argumentsDigest': digest({}),
        'result': {'value': 7, 'currency': 'CNY'},
        'sourceProvenance': {'sourceDigest': 'a' * 64, 'sourceMode': 'mock'}}))
    definition = skill()
    return {'context': {'tenantId': 't', 'subject': 'u', 'runId': 'r', 'snapshotId': 's',
                        'packageId': 'example', 'version': '2.0.0', 'agentId': 'agent',
                        'snapshotDigest': 'b' * 64, 'assemblyManifest': {'digest': 'c' * 64}},
            'package': {'id': 'example', 'version': '2.0.0', 'protocolVersion': '2.0',
                        'skills': [definition], 'rules': []}}


@pytest.mark.asyncio
async def test_completed_steps_are_reused_with_same_inputs_and_authorization(body):
    first = await plans.run_plan(body['package']['skills'][0], {}, body, 'one')
    second = await plans.run_plan(body['package']['skills'][0], {}, body, 'one')
    assert first['output'] == second['output'] == {'value': 7, 'currency': 'CNY'}
    assert plans.capabilities.call.await_count == 1
    assert all(x['reused'] for x in second['steps'])
    assert plans.reauthorize.await_count >= 6
    with plans.journal() as db:
        payload = db.execute('SELECT payload FROM skill_steps LIMIT 1').fetchone()['payload']
    assert payload.startswith('aes:') and 'currency' not in payload


@pytest.mark.asyncio
async def test_resume_changed_inputs_and_same_invocation_conflicts(body):
    definition = body['package']['skills'][0]
    await plans.run_plan(definition, {'id': 'first'}, body, 'one')
    with pytest.raises(WorkerError) as error:
        await plans.run_plan(definition, {'id': 'second'}, body, 'one')
    assert error.value.code == 'SKILL_BINDING_CHANGED'
    assert plans.capabilities.call.await_count == 1


@pytest.mark.asyncio
@pytest.mark.parametrize('field', ['snapshotId', 'snapshotDigest', 'packageId', 'version', 'deploymentRevision'])
async def test_resume_changed_snapshot_or_deployment_does_not_create_fresh_invocation(body, field):
    definition = body['package']['skills'][0]
    await plans.run_plan(definition, {}, body, 'bound-invocation')
    changed = deepcopy(body)
    changed['context'][field] = 'changed-binding'
    with pytest.raises(WorkerError) as error:
        await plans.run_plan(definition, {}, changed, 'bound-invocation')
    assert error.value.code == 'SKILL_BINDING_CHANGED'
    assert plans.capabilities.call.await_count == 1
    with plans.journal() as db:
        assert db.execute('SELECT count(*) FROM skill_invocations').fetchone()[0] == 1


@pytest.mark.asyncio
async def test_failure_after_committed_read_resumes_only_unfinished_read(body):
    definition = body['package']['skills'][0]
    definition['skillSpec']['steps'][0]['next'] = 'second'
    definition['skillSpec']['steps'].insert(1, {'id': 'second', 'type': 'tool', 'toolId': 'read-record',
        'inputs': {'id': {'$literal': 'next'}}, 'next': 'finish'})
    okay = deepcopy(plans.capabilities.call.return_value)
    plans.capabilities.call.side_effect = [okay, WorkerError('READ_UNAVAILABLE', 'Unavailable', 503), okay]
    with pytest.raises(WorkerError): await plans.run_plan(definition, {}, body, 'one')
    result = await plans.run_plan(definition, {}, body, 'one')
    assert result['steps'][0]['reused']
    assert plans.capabilities.call.await_count == 3


@pytest.mark.asyncio
async def test_tool_budget_is_persisted_across_failures(body):
    plans.capabilities.call.side_effect = WorkerError('READ_UNAVAILABLE', 'Unavailable', 503)
    for _ in range(2):
        with pytest.raises(WorkerError): await plans.run_plan(body['package']['skills'][0], {}, body, 'one', max_tools=2)
    with pytest.raises(WorkerError) as error:
        await plans.run_plan(body['package']['skills'][0], {}, body, 'one', max_tools=2)
    assert error.value.code == 'AGENT_TOOL_BUDGET'
    assert plans.capabilities.call.await_count == 2


@pytest.mark.asyncio
async def test_revocation_stops_cached_results_and_writes_are_never_called(body):
    definition = body['package']['skills'][0]
    plans.capabilities.resolve.return_value = {'effect': 'write'}
    with pytest.raises(WorkerError) as error: await plans.run_plan(definition, {}, body, 'one')
    assert error.value.code == 'SKILL_WRITE_DENIED'
    plans.capabilities.call.assert_not_awaited()
    plans.capabilities.resolve.return_value = {'effect': 'read'}
    await plans.run_plan(definition, {}, body, 'two')
    plans.reauthorize.side_effect = WorkerError('AUTHORIZATION_REVOKED', 'Revoked', 403)
    with pytest.raises(WorkerError) as error: await plans.run_plan(definition, {}, body, 'two')
    assert error.value.code == 'AUTHORIZATION_REVOKED'


@pytest.mark.parametrize('mutation,code', [
    (lambda s: s['skillSpec']['steps'][0].update(next='read'), 'SKILL_PLAN_CYCLE'),
    (lambda s: s['skillSpec']['steps'][0].update(toolId='unregistered'), 'SKILL_TOOL_DENIED'),
    (lambda s: s['skillSpec']['steps'][0].update(inputs={'x': {'$path': 'steps.finish.value'}}), 'SKILL_REFERENCE_ORDER'),
    (lambda s: s['skillSpec']['steps'][0].update(inputs={'x': {'$path': 'context.subject'}}), 'SKILL_REFERENCE_INVALID'),
    (lambda s: s['skillSpec']['steps'].append({'id': 'orphan', 'type': 'return', 'value': {'$literal': {}}}), 'SKILL_STEP_UNREACHABLE'),
    (lambda s: s['skillSpec']['steps'][0].update(script='print(1)'), 'SKILL_STEP_INVALID'),
])
def test_invalid_plans_rejected_before_execution(body, mutation, code):
    definition = deepcopy(body['package']['skills'][0]); mutation(definition)
    with pytest.raises(WorkerError) as error: plans.compile_plan(definition, body['package'])
    assert error.value.code == code


def test_branch_output_must_dominate_its_reader(body):
    definition = skill([
        {'id': 'start', 'type': 'condition', 'expression': 'true', 'onTrue': 'left', 'onFalse': 'right'},
        {'id': 'left', 'type': 'bind', 'values': {'x': {'$literal': 1}}, 'next': 'finish'},
        {'id': 'right', 'type': 'bind', 'values': {}, 'next': 'finish'},
        {'id': 'finish', 'type': 'return', 'value': {'$path': 'steps.left'}}])
    definition['skillSpec']['entryStepId'] = 'start'
    with pytest.raises(WorkerError) as error: plans.compile_plan(definition, body['package'])
    assert error.value.code == 'SKILL_REFERENCE_ORDER'


@pytest.mark.asyncio
async def test_unknown_condition_uses_explicit_branch_and_real_decision_adapter(body, monkeypatch):
    from uap_worker import workflow_engine
    decide = AsyncMock(return_value={'decisions': [{'id': 'check', 'status': 'unknown', 'value': None}]})
    monkeypatch.setattr(workflow_engine, 'semantic_decide', decide)
    definition = skill([
        {'id': 'check', 'type': 'condition', 'inputs': {'record': {'$path': 'input.record'}},
         'expression': 'record = null', 'onTrue': 'yes', 'onFalse': 'no', 'onUnknown': 'missing'},
        {'id': 'yes', 'type': 'return', 'value': {'$literal': {'status': 'yes'}}},
        {'id': 'no', 'type': 'return', 'value': {'$literal': {'status': 'no'}}},
        {'id': 'missing', 'type': 'return', 'value': {'$literal': {'status': 'information_insufficient'}}}])
    definition['skillSpec']['entryStepId'] = 'check'
    result = await plans.run_plan(definition, {'record': None}, body, 'one')
    assert result['output']['status'] == 'information_insufficient'
    assert decide.await_args.args[0][0]['expression'] == 'record = null'
    assert decide.await_args.args[1]['record'] is None
    assert result['steps'][0]['decisionEvidence']['result']['decisions'][0]['status'] == 'unknown'


@pytest.mark.asyncio
async def test_fixed_rule_is_executed_and_service_failure_is_not_success(body, monkeypatch):
    from uap_worker import workflow_engine
    definition = skill([{'id': 'rule', 'type': 'rule', 'ruleId': 'r1', 'inputs': {'amount': {'$path': 'input.amount'}}, 'next': 'end'},
                        {'id': 'end', 'type': 'return', 'value': {'$path': 'steps.rule'}}])
    definition['skillSpec']['entryStepId'] = 'rule'
    body['package']['rules'] = [{'id': 'r1', 'expression': 'amount > 10'}]
    response = {'decisions': [{'id': 'r1', 'status': 'pass', 'value': True}]}
    adapter = AsyncMock(return_value=response); monkeypatch.setattr(workflow_engine, 'semantic_decide', adapter)
    result = await plans.run_plan(definition, {'amount': 15}, body, 'one')
    assert result['output'] == response and adapter.await_args.args[1] == {'amount': 15}
    adapter.side_effect = WorkerError('SEMANTIC_NOT_CONFIGURED', 'Actual service required', 503)
    with pytest.raises(WorkerError) as error: await plans.run_plan(definition, {'amount': 15}, body, 'two')
    assert error.value.code == 'SEMANTIC_NOT_CONFIGURED'


@pytest.mark.asyncio
async def test_mapping_version_and_currency_conflict(body):
    definition = body['package']['skills'][0]
    definition['skillSpec']['outputSemanticBindings'] = [{'path': 'value', 'propertyIri': 'urn:local:amount',
        'mappingId': 'amount-map', 'currency': 'USD', 'sourceRequired': True}]
    body['context']['resolvedSemanticMappings'] = [{'id': 'finance-map', 'version': '1.0.0', 'digest': 'f' * 64,
        'definition': {'mappings': [{'id': 'amount-map', 'sourceIri': 'urn:local:amount',
            'targetIri': 'urn:standard:amount', 'relation': 'related', 'reviewStatus': 'APPROVED'}]}}]
    with pytest.raises(WorkerError) as error: await plans.run_plan(definition, {}, body, 'one')
    assert error.value.code == 'SKILL_SEMANTIC_CONFLICT'


@pytest.mark.asyncio
async def test_literal_cannot_borrow_unrelated_tool_source(body):
    definition = body['package']['skills'][0]
    definition['skillSpec']['steps'][0]['next'] = 'bind'
    definition['skillSpec']['steps'].insert(1, {'id': 'bind', 'type': 'bind', 'values': {
        'real': {'$path': 'steps.read.value'}, 'fabricated': {'$literal': 999}}, 'next': 'finish'})
    definition['skillSpec']['steps'][-1]['value'] = {'$path': 'steps.bind'}
    definition['skillSpec']['outputSemanticBindings'] = [{'path': 'fabricated', 'sourceRequired': True}]
    with pytest.raises(WorkerError) as error: await plans.run_plan(definition, {}, body, 'one')
    assert error.value.code == 'SKILL_SOURCE_REQUIRED'
    definition['skillSpec']['outputSemanticBindings'] = [{'path': 'real', 'sourceRequired': True}]
    result = await plans.run_plan(definition, {}, body, 'two')
    assert result['semanticBindings']['output'][0]['sourceReferences'] == ['a' * 64]


@pytest.mark.asyncio
async def test_model_input_source_claim_does_not_become_trusted(body):
    definition = body['package']['skills'][0]
    definition['skillSpec']['inputSemanticBindings'] = [{'path': 'amount', 'sourceRequired': True}]
    with pytest.raises(WorkerError) as error:
        await plans.run_plan(definition, {'amount': 999, 'sources': [{'sourceDigest': 'x' * 64}]}, body, 'one')
    assert error.value.code == 'SKILL_SOURCE_REQUIRED'
    plans.capabilities.call.assert_not_awaited()


@pytest.mark.asyncio
async def test_legacy_multitool_shape_preserved_in_new_protocol(body):
    definition = body['package']['skills'][0]; definition.pop('skillSpec')
    definition['toolIds'] = ['read-record', 'read-record']
    result = await plans.run_plan(definition, {}, body, 'one')
    assert result['output'] == {'outputs': [{'value': 7, 'currency': 'CNY'}, {'value': 7, 'currency': 'CNY'}]}
    assert len(result['toolResults']) == 2


def test_open_skill_document_fields_are_preserved_without_executing_scripts():
    source = '---\nname: common-check\ndescription: Validate input\nlicense: MIT\ncompatibility: uap protocol 2\nmetadata:\n  author: example\nallowed-tools: read-record\n---\n# 检查\nRead authorized facts.'
    result = parse_skill(source, ['read-record'])
    assert result['sourceDocument'] == source and result['sourceDigest'] == digest(source)
    assert result['license'] == 'MIT' and result['metadata'] == {'author': 'example'}
    with pytest.raises(WorkerError): parse_skill(source.replace('license: MIT', 'hooks: run.sh'), ['read-record'])


@pytest.mark.asyncio
async def test_nested_skill_receives_trusted_field_lineage_and_is_not_a_second_entry(body):
    outer = body['package']['skills'][0]
    child = {'id': 'generic-value', 'name': '通用值核验', 'dependencies': [], 'toolIds': [],
             'inputSchema': {'type': 'object'}, 'outputSchema': {'type': 'object'},
             'inputSemanticBindings': [{'path': 'value', 'sourceRequired': True}],
             'outputSemanticBindings': [{'path': 'value', 'sourceRequired': True}],
             'skillSpec': {'schemaVersion': '1.0', 'entryStepId': 'return', 'steps': [
                 {'id': 'return', 'type': 'return', 'value': {'$path': 'input'}}]}}
    outer['dependencies'] = [child['id']]
    outer['skillSpec']['steps'][0]['next'] = 'nested'
    outer['skillSpec']['steps'].insert(1, {'id': 'nested', 'type': 'skill', 'skillId': child['id'],
        'inputs': {'value': {'$path': 'steps.read.value'}}, 'next': 'finish'})
    outer['skillSpec']['steps'][-1]['value'] = {'$path': 'steps.nested'}
    body['package']['skills'].append(child)
    assert plans.entry_skills({s['id']: s for s in body['package']['skills']}, body['package']) == [outer['id']]
    first = await plans.run_plan(outer, {}, body, 'one')
    second = await plans.run_plan(outer, {}, body, 'one')
    assert first['output'] == second['output'] == {'value': 7}
    assert first['steps'][1]['skillExecution']['skillId'] == child['id']
    assert plans.capabilities.call.await_count == 1
    assert len(second['_toolCalls']) == 1


@pytest.mark.asyncio
async def test_rule_cannot_borrow_source_from_unrelated_prior_read(body, monkeypatch):
    from uap_worker import workflow_engine
    outer = body['package']['skills'][0]
    outer['skillSpec']['steps'][0]['next'] = 'rule'
    outer['skillSpec']['steps'].insert(1, {'id': 'rule', 'type': 'rule', 'ruleId': 'r1',
        'inputs': {'amount': {'$literal': 999}}, 'next': 'finish'})
    outer['skillSpec']['steps'][-1]['value'] = {'$path': 'steps.rule'}
    outer['skillSpec']['outputSemanticBindings'] = [{'path': 'decisions.0.value', 'sourceRequired': True}]
    body['package']['rules'] = [{'id': 'r1', 'expression': 'amount > 10'}]
    monkeypatch.setattr(workflow_engine, 'semantic_decide', AsyncMock(return_value={
        'decisions': [{'id': 'r1', 'status': 'pass', 'value': True}]}))
    with pytest.raises(WorkerError) as error:
        await plans.run_plan(outer, {}, body, 'one')
    assert error.value.code == 'SKILL_SOURCE_REQUIRED'


@pytest.mark.asyncio
async def test_harness_pause_resume_reuses_sop_checkpoints(body, monkeypatch):
    from uap_worker.harness import graph, store
    monkeypatch.setattr(graph, 'reauthorize', AsyncMock(return_value={'allowed': True}))
    body['mode'] = 'deterministic'
    body['harness'] = {'sessionId': 'session', 'history': [], 'memories': []}
    body['package']['agents'] = [{'id': 'agent', 'name': '测试智能体', 'skillIds': ['inspect-record']}]
    body['package']['report'] = {'template': '<html lang="zh-CN"><body>{{ result.summary }}</body></html>'}
    old_event = store.event
    paused = False
    def pause_after_read(context, kind, node, data):
        nonlocal paused
        old_event(context, kind, node, data)
        if kind == 'skill-step-completed' and data['stepId'] == 'read' and not paused:
            paused = True
            store.set_control(context, 'pause')
    monkeypatch.setattr(store, 'event', pause_after_read)
    assert (await graph.execute(body))['status'] == 'PAUSED'
    assert plans.capabilities.call.await_count == 1
    store.set_control(body['context'], 'resume')
    result = await graph.execute(body)
    assert result['status'] == 'COMPLETED' and plans.capabilities.call.await_count == 1
    execution = result['evidence']['skillExecution'][0]
    assert execution['steps'][0]['reused'] and execution['planDigest']
    assert '_toolCalls' not in execution and 'lineage' not in execution


@pytest.mark.asyncio
async def test_domain_operation_schemas_and_evidence_are_enforced(body):
    cap = plans.capabilities
    operation = {'id': 'op', 'capabilityId': 'read-record', 'effect': 'read',
                 'serviceDomainId': 'record', 'profileId': 'generic', 'profileDigest': 'a' * 64,
                 'inputSchema': {'type': 'object', 'required': ['id']},
                 'outputSchema': {'type': 'object', 'required': ['value']},
                 'evidenceRequirements': ['sourceProvenance.sourceDigest']}
    cap.reauthorize.return_value = {'allowed': True, 'domainOperation': operation}
    config = {'id': 'read-record', 'effect': 'read'}
    with pytest.raises(WorkerError) as missing_input:
        await cap._policy(config, body['context'], {})
    assert missing_input.value.code == 'CAPABILITY_SCHEMA_INVALID'
    trusted = await cap._policy(config, body['context'], {'id': 'r'})
    assert trusted['_domainOperation']['id'] == 'op'
    with pytest.raises(WorkerError) as missing_output:
        cap._domain_output(operation, {}, {})
    assert missing_output.value.code == 'CAPABILITY_SCHEMA_INVALID'
    with pytest.raises(WorkerError) as missing_evidence:
        cap._domain_output(operation, {'result': {'value': 7}}, {'value': 7})
    assert missing_evidence.value.code == 'DOMAIN_EVIDENCE_REQUIRED'
    cap._domain_output(operation, {'result': {'value': 7}, 'sourceProvenance': {'sourceDigest': 'b' * 64}}, {'value': 7})
    operation['evidenceRequirements'] = {'source': True}
    with pytest.raises(WorkerError) as invalid:
        await cap._policy(config, body['context'], {'id': 'r'})
    assert invalid.value.code == 'DOMAIN_EVIDENCE_CONTRACT_INVALID'


@pytest.mark.asyncio
async def test_workflow_skill_activity_binds_stable_invocation_only_for_new_protocol(body, monkeypatch):
    from uap_worker import workflow_engine
    monkeypatch.setattr(workflow_engine, 'reauthorize', AsyncMock(return_value={'allowed': True}))
    executor = AsyncMock(return_value={'status': 'COMPLETED', 'result': {}})
    monkeypatch.setattr(workflow_engine, 'execute', executor)
    payload = {'body': body, 'node': {'id': 'check', 'type': 'skill', 'skillId': 'inspect-record'},
               'inputs': {}, 'invocationId': 'workflow:check:1', 'outputs': {}}
    await workflow_engine.execute_node(payload)
    first = executor.await_args.args[0]
    await workflow_engine.execute_node(payload)
    second = executor.await_args.args[0]
    assert first['context']['workflowInvocationId'] == second['context']['workflowInvocationId'] == 'workflow:check:1'
    body['package'].pop('protocolVersion')
    await workflow_engine.execute_node(payload)
    assert 'workflowInvocationId' not in executor.await_args.args[0]['context']


def conversion_skill(conversion, value=None, *, rate_read=False):
    binding = {'id': 'convert', 'type': 'bind', 'values': {'amount': value or {'$path': 'input.amount'}},
               'conversions': [conversion], 'next': 'finish'}
    steps = ([{'id': 'read', 'type': 'tool', 'toolId': 'read-record', 'inputs': {}, 'next': 'convert'}] if rate_read else [])
    result = skill([*steps, binding, {'id': 'finish', 'type': 'return', 'value': {'$path': 'steps.convert'}}])
    result['skillSpec']['entryStepId'] = 'read' if rate_read else 'convert'
    return result


@pytest.mark.asyncio
async def test_unit_conversion_is_exact_explicit_and_checkpointed(body):
    conversion = {'field': 'amount', 'kind': 'unit', 'dimension': 'mass', 'from': 'kg', 'to': 'g',
                  'factor': {'$literal': '1000'}, 'scale': 2, 'rounding': 'half_even'}
    definition = conversion_skill(conversion)
    arguments = {'amount': {'value': '1.25', 'unit': 'kg'}}
    first = await plans.run_plan(definition, arguments, body, 'convert-unit')
    second = await plans.run_plan(definition, arguments, body, 'convert-unit')
    assert first['output'] == second['output'] == {'amount': {'value': '1250.00', 'unit': 'g'}}
    assert second['steps'][0]['reused']
    record = first['steps'][0]['conversions'][0]
    assert record == second['steps'][0]['conversions'][0]
    assert record['dimension'] == 'mass' and record['factor'] == '1000' and record['sourceReferences'] == []
    plans.capabilities.call.assert_not_awaited()


@pytest.mark.parametrize('changes,code', [
    ({'to': 'm'}, 'SKILL_CONVERSION_DIMENSION_INVALID'),
    ({'dimension': 'length'}, 'SKILL_CONVERSION_DIMENSION_INVALID'),
    ({'factor': {'$literal': '2'}}, 'SKILL_CONVERSION_FACTOR_INVALID'),
    ({'factor': {'$literal': '-1000'}}, 'SKILL_CONVERSION_FACTOR_INVALID'),
    ({'scale': 2}, 'SKILL_CONVERSION_INVALID'),
    ({'rounding': 'random'}, 'SKILL_CONVERSION_INVALID'),
])
def test_invalid_conversion_rejected_during_compilation(body, changes, code):
    conversion = {'field': 'amount', 'kind': 'unit', 'dimension': 'mass', 'from': 'kg', 'to': 'g', 'factor': {'$literal': '1000'}}
    conversion.update(changes)
    with pytest.raises(WorkerError) as error: plans.compile_plan(conversion_skill(conversion), body['package'])
    assert error.value.code == code


def currency_conversion():
    return {'field': 'amount', 'kind': 'currency', 'from': 'USD', 'to': 'CNY',
            'factor': {'$path': 'steps.read.rate'}, 'evidence': {'$path': 'steps.read'},
            'scale': 2, 'rounding': 'half_up'}


@pytest.mark.asyncio
async def test_currency_conversion_uses_tool_rate_date_and_audit_source(body):
    plans.capabilities.call.return_value['result'] = {'from': 'USD', 'to': 'CNY', 'rate': '7.111', 'asOf': '2026-10-27'}
    definition = conversion_skill(currency_conversion(), rate_read=True)
    arguments = {'amount': {'value': '10.05', 'currency': 'USD'}}
    result = await plans.run_plan(definition, arguments, body, 'exchange')
    assert result['output'] == {'amount': {'value': '71.47', 'currency': 'CNY'}}
    record = result['steps'][1]['conversions'][0]
    assert record['factor'] == '7.111' and record['asOf'] == '2026-10-27'
    assert record['sourceReferences'] == ['a' * 64] and record['inputSourceReferences'] == []
    assert record['evidenceDigest'] == digest(plans.capabilities.call.return_value['result'])


@pytest.mark.asyncio
async def test_currency_conversion_rejects_model_supplied_rate_basis(body):
    conversion = currency_conversion()
    conversion.update(factor={'$path': 'input.rate.rate'}, evidence={'$path': 'input.rate'})
    definition = conversion_skill(conversion)
    with pytest.raises(WorkerError) as error:
        await plans.run_plan(definition, {'amount': '10', 'rate': {'from': 'USD', 'to': 'CNY', 'rate': '7.1', 'asOf': '2026-10-27'}}, body, 'untrusted-rate')
    assert error.value.code == 'SKILL_CURRENCY_SOURCE_REQUIRED'


@pytest.mark.parametrize('basis,code', [
    ({'from': 'EUR', 'to': 'CNY', 'rate': '7.1', 'asOf': '2026-10-27'}, 'SKILL_CURRENCY_BASIS_INVALID'),
    ({'from': 'USD', 'to': 'CNY', 'rate': '7.1'}, 'SKILL_CURRENCY_BASIS_INVALID'),
    ({'from': 'USD', 'to': 'CNY', 'rate': '7.1', 'asOf': '2026-10'}, 'SKILL_CURRENCY_BASIS_INVALID'),
    ({'from': 'USD', 'to': 'CNY', 'rate': '7.1', 'asOf': '2026-10-27T00:00:00'}, 'SKILL_CURRENCY_BASIS_INVALID'),
    ({'from': 'USD', 'to': 'CNY', 'rate': '7.1', 'asOf': '2026-10-27', 'sourceDigest': 'f' * 64}, 'SKILL_CURRENCY_SOURCE_REQUIRED'),
])
@pytest.mark.asyncio
async def test_currency_conversion_rejects_incomplete_or_conflicting_evidence(body, basis, code):
    plans.capabilities.call.return_value['result'] = basis
    with pytest.raises(WorkerError) as error:
        await plans.run_plan(conversion_skill(currency_conversion(), rate_read=True), {'amount': '10'}, body, 'bad-rate')
    assert error.value.code == code


@pytest.mark.asyncio
async def test_rate_source_does_not_certify_an_untrusted_amount(body):
    plans.capabilities.call.return_value['result'] = {'from': 'USD', 'to': 'CNY', 'rate': '7.1', 'asOf': '2026-10-27'}
    definition = conversion_skill(currency_conversion(), {'$literal': '100'}, rate_read=True)
    definition['skillSpec']['outputSemanticBindings'] = [{'path': 'amount', 'sourceRequired': True}]
    with pytest.raises(WorkerError) as error: await plans.run_plan(definition, {}, body, 'invented-amount')
    assert error.value.code == 'SKILL_SOURCE_REQUIRED'


@pytest.mark.asyncio
async def test_quantity_cannot_misstate_its_source_unit(body):
    conversion = {'field': 'amount', 'kind': 'unit', 'dimension': 'mass', 'from': 'kg', 'to': 'g', 'factor': {'$literal': '1000'}}
    with pytest.raises(WorkerError) as error:
        await plans.run_plan(conversion_skill(conversion), {'amount': {'value': '1', 'unit': 'm'}}, body, 'wrong-unit')
    assert error.value.code == 'SKILL_CONVERSION_SOURCE_MISMATCH'


def test_conversion_reference_must_dominate_binding(body):
    definition = conversion_skill(currency_conversion())
    with pytest.raises(WorkerError) as error: plans.compile_plan(definition, body['package'])
    assert error.value.code == 'SKILL_REFERENCE_ORDER'
