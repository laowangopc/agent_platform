"""TEST_ONLY definitions for the next centralized regression; not run during development."""
import asyncio
import copy
import hashlib
import json
from pathlib import Path

import pytest

from integration_mvp.assets import import_package
from integration_mvp.completion import evaluate_completion, normalize_policy, effective_policy
from integration_mvp.resource_limits import ModelBudget, BudgetExceeded, RESOURCE_DEFAULTS, record_budget, validate_execution_config, dependency_environment
from integration_mvp.runtime import Engine
from integration_mvp.skill_runtime import capture_http_events, freeze_ontology_files, ontology_facts_from_execution, execute_skill, skill_dependencies
from integration_mvp.store import Store, MVPError


def test_policy_requires_only_named_capability_and_verified_report_types():
    policy = {'requiredTools': ['needed'], 'reports': {'minimum': 2, 'types': {'html': 1, 'json': 1}}}
    executed = [{'kind': 'tool', 'id': 'needed', 'status': 'SUCCEEDED', 'callId': 'TEST_ONLY-call'}]
    missing = evaluate_completion(policy, executed, [], [])
    assert not missing['complete'] and {item['kind'] for item in missing['missing']} == {'report', 'report-type'}
    artifacts = [{'artifactId': 'TEST_ONLY-html', 'role': 'PRIMARY', 'logicalPath': '报告.html'},
                 {'artifactId': 'TEST_ONLY-json', 'role': 'ATTACHMENT', 'logicalPath': '数据.json'},
                 {'artifactId': 'TEST_ONLY-manifest', 'role': 'MANIFEST', 'logicalPath': 'manifest.json'}]
    completed = evaluate_completion(policy, executed, [], artifacts,
        compatibility=[{'skillId': 'optional-unused', 'compatible': False}])
    assert completed['complete'] and not completed['businessConclusion']['confirmed']
    assert normalize_policy({'requiredSkills': ['only-this']})['requiredSkills'] == ['only-this']


def test_bank_scenario_default_does_not_accept_an_unrelated_api_as_the_complete_review():
    binding = {'agent': {'config': {}}, 'skills': {'bank-review': {'config': {'adapter': 'bank-acceptance-family-v1'}}}}
    policy, source = effective_policy(binding)
    assert source == 'scenario-default' and policy['requiredSkills'] == ['bank-review']
    completion = evaluate_completion(policy, [{'kind': 'tool', 'id': 'ping', 'status': 'SUCCEEDED'}], [], [])
    assert not completion['complete']
    assert {'skill', 'report', 'report-type'} <= {item['kind'] for item in completion['missing']}
    assert effective_policy({'agent': {'config': {}}, 'skills': {}}) == (None, 'generic-execution-default')


def ontology_events(function_status='COMPUTED', disposition='REJECT'):
    return [{'spanId': 'TEST_ONLY-ontology', 'eventType': 'STARTED', 'stage': 'ontology',
        'data': {'input': {'asset': {'id': 'bank', 'version': '1', 'digest': 'TEST_ONLY-digest'}}}},
        {'spanId': 'TEST_ONLY-ontology', 'eventId': 'TEST_ONLY-evidence', 'eventType': 'SUCCEEDED', 'stage': 'ontology',
        'data': {'output': {'rules': [{'ruleId': 'R1', 'status': 'COMPUTED', 'disposition': disposition}],
                           'functions': [{'functionId': 'FN-1', 'status': function_status}]}}}]


def test_declared_functions_cannot_satisfy_policy_and_actual_rejection_is_a_valid_business_result():
    policy = {'requiredRules': [{'ontologyId': 'bank', 'ruleId': 'R1'}],
              'requiredFunctions': [{'ontologyId': 'bank', 'functionId': 'FN-1'}]}
    executed = [{'kind': 'skill', 'id': 'review', 'status': 'SUCCEEDED'}]
    declared = evaluate_completion(policy, executed, ontology_events('SUPPORTED'), [])
    assert not declared['complete'] and declared['missing'][0]['functionId'] == 'FN-1'
    computed = evaluate_completion(policy, executed, ontology_events(), [])
    assert computed['complete'] and computed['businessConclusion']['confirmed']
    assert computed['businessConclusion']['outcome'] == 'REJECT'
    wrong_ontology = copy.deepcopy(policy)
    wrong_ontology['requiredFunctions'][0]['ontologyId'] = 'another'
    assert not evaluate_completion(wrong_ontology, executed, ontology_events(), [])['complete']


@pytest.mark.asyncio
async def test_engine_does_not_promote_model_statement_or_missing_required_report(tmp_path, monkeypatch):
    store = Store(tmp_path / 'completion')
    try:
        engine = Engine(store)
        binding = {'agent': {'config': {'completionPolicy': {'requiredSkills': ['review'], 'reports': {'types': {'html': 1}}}}},
                   'skills': {'review': {}}, 'tools': {}, 'compatibility': []}
        async def answer(*args):
            return {'answer': 'TEST_ONLY model claims report ready', 'executedCapabilities': [], '_partial': False}
        monkeypatch.setattr(engine, '_agent_loop', answer)
        run = store.create_run({'question': 'TEST_ONLY report'}, binding, 'TEST_ONLY-owner')
        result = await engine.execute(run['runId'])
        assert result['status'] == 'PARTIAL'
        assert not result['completion']['complete'] and not result['businessConclusion']['confirmed']
        assert {'execution', 'skill', 'report-type'} <= {item['kind'] for item in result['completion']['missing']}
    finally:
        store.close()


def test_token_and_fee_budgets_distinguish_estimates_unknown_rates_and_provider_usage():
    limits = {**RESOURCE_DEFAULTS, 'maxTotalTokens': 10_000}
    budget = ModelBudget(limits)
    request = {'model': 'TEST_ONLY', 'messages': [{'role': 'user', 'content': 'TEST_ONLY'}]}
    reservation = budget.reserve(request, None)
    assert request['max_completion_tokens'] > 0 and reservation['reservation']['estimated'] is True
    budget.observe(reservation, None)
    unknown = budget.summary()
    assert unknown['actualTotalTokens'] is None and unknown['actualCostFromConfiguredRates'] is None
    assert unknown['chargedTokens'] > 0 and unknown['actualBudgetVerification'] == 'NOT_VERIFIED'
    priced = ModelBudget({**limits, 'maxEstimatedCost': 1})
    with pytest.raises(BudgetExceeded) as error:
        priced.reserve(copy.deepcopy(request), None)
    assert error.value.code == 'COST_RATE_REQUIRED'
    rates = {'currency': 'TEST_ONLY', 'inputPerMillion': 2, 'outputPerMillion': 4}
    entry = priced.reserve(copy.deepcopy(request), rates)
    priced.observe(entry, {'prompt_tokens': 10, 'completion_tokens': 20, 'total_tokens': 30})
    assert priced.summary()['actualTotalTokens'] == 30
    assert priced.summary()['actualCostFromConfiguredRates'] == pytest.approx(.0001)
    tiny = ModelBudget({**limits, 'maxTotalTokens': 1})
    with pytest.raises(BudgetExceeded):
        tiny.reserve(copy.deepcopy(request), rates)


def test_record_quota_hook_and_supported_read_only_api_configuration():
    limits = {**RESOURCE_DEFAULTS, 'maxEventCount': 2, 'maxEventBytes': 10, 'maxArtifactBytes': 5}
    assert record_budget(limits, 'event', 1, 8, 2)['allowed']
    assert not record_budget(limits, 'event', 2, 8, 1)['allowed']
    assert not record_budget(limits, 'artifact', 0, 0, 6)['allowed']
    assert validate_execution_config('tool', {'method': 'POST', 'readOnly': True, 'path': '/search'})['supported']
    assert not validate_execution_config('tool', {'method': 'DELETE', 'readOnly': True, 'path': '/x'})['supported']
    assert not validate_execution_config('tool', {'method': 'POST', 'readOnly': False, 'path': '/x'})['supported']


def test_pinned_ontology_inventory_is_rechecked_and_function_mapping_copy_is_fixed(tmp_path):
    source = tmp_path / 'ontology-original'
    source.mkdir()
    file = source / 'functions.json'
    file.write_text('{"functions":[]}', encoding='utf-8')
    raw = file.read_bytes()
    ontology = {'id': 'TEST_ONLY-bank', 'version': '1', 'digest': 'TEST_ONLY-config-digest', 'config': {
        'package': {'originalRoot': str(source), 'functionsPath': 'functions.json',
            'files': [{'path': 'functions.json', 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()}]},
        'functionMappings': {'FN-1': {'inputPaths': {'x': '业务.金额'}}}}}
    frozen = freeze_ontology_files(ontology, tmp_path / 'work-1')
    assert Path(frozen['environment']['BANK_ACCEPTANCE_FUNCTIONS']).read_bytes() == raw
    assert json.loads(Path(frozen['environment']['BANK_ACCEPTANCE_FUNCTION_MAPPINGS']).read_text(encoding='utf-8')) == ontology['config']['functionMappings']
    file.write_text('tampered', encoding='utf-8')
    with pytest.raises(MVPError) as error:
        freeze_ontology_files(ontology, tmp_path / 'work-2')
    assert error.value.code == 'ONTOLOGY_ORIGINAL_CHANGED'


@pytest.mark.asyncio
async def test_second_generation_isolated_skill_replay_preserves_precise_http_lineage_without_network(tmp_path, monkeypatch):
    store = Store(tmp_path / 'replay')
    try:
        fixture = Path(__file__).resolve().parents[1] / 'fixtures' / 'report_skill'
        skill = import_package(store, 'skill', 'TEST_ONLY-report', fixture, {
            'entry': 'scripts/report.py', 'trusted': True, 'ontologyMode': 'none',
            'connection': {'id': 'TEST_ONLY-business', 'version': '1'}, 'inputSchema': {'type': 'object'}})
        credential = store.put_credential('TEST_ONLY-key', {'purpose': 'business', 'allowedTarget': 'http://127.0.0.1:1'}, 'TEST_ONLY-not-a-real-key')
        connection = store.put_asset('connection', 'TEST_ONLY-business', {'baseUrl': 'http://127.0.0.1:1',
            'credentialRef': {'id': credential['id'], 'version': credential['version']}})
        arguments = {'applicationId': 'APP', 'revision': 1}
        binding = {'agent': {'config': {}}, 'skills': {skill['id']: skill}, 'tools': {}, 'ontologies': {},
            'connections': {connection['id']: connection}, 'credentials': {'key': credential}}
        source = store.create_run({'debugKind': 'skill', 'debugAsset': {'id': skill['id'], 'version': skill['version']},
            'inputs': arguments, 'question': ''}, binding, 'TEST_ONLY-owner')
        parent = store.start_span(source['runId'], 'skill', {'asset': {key: skill[key] for key in ('id', 'version', 'digest')}, 'arguments': arguments})
        http = store.start_span(source['runId'], 'http', {'url': 'http://127.0.0.1:1/applications/APP/input?revision=1',
            'method': 'GET', 'sourceType': 'platform-observed-urllib-boundary'}, parent_span_id=parent)
        store.finish_span(source['runId'], http, 'SUCCEEDED', output={'httpStatus': 200,
            'response': {'applicationId': 'APP', 'revision': 1}, 'captureCompleteness': 'COMPLETE'})
        store.finish_span(source['runId'], parent, 'SUCCEEDED', output={'status': 'SUCCEEDED'})
        store.update_run(source['runId'], status='SUCCEEDED')
        def no_credentials(*args):
            pytest.fail('Isolated replay must not resolve live credentials')
        monkeypatch.setattr(store, 'resolve_credential', no_credentials)
        engine = Engine(store)
        async def no_model_http(*args, **kwargs):
            pytest.fail('Isolated replay must not issue Engine network requests')
        monkeypatch.setattr(engine, '_request', no_model_http)
        first = await engine.replay(source['runId'], 'TEST_ONLY-owner', mode='isolated')
        second = await engine.replay(first['runId'], 'TEST_ONLY-owner', mode='isolated')
        assert first['status'] == second['status'] == 'SUCCEEDED'
        assert first['runId'] != second['runId'] and len(store.artifacts(second['runId'])) == 3
        capture = capture_http_events(store.events(second['runId']))[0]
        assert len(capture['captureLineage']) == 3
        assert capture['captureOrigin']['runId'] == source['runId']
        assert capture['sourceRunId'] == second['runId']
        assert all(not item['externalRequestExecuted'] for item in capture['captureLineage'][1:])
        assert capture['originalSkillArgumentsDigest']
    finally:
        store.close()


def test_model_arguments_are_not_used_as_authoritative_ontology_facts():
    class EmptyEvidence:
        def events(self, run_id):
            return []
    run = {'runId': 'TEST_ONLY', 'request': {'question': 'TEST_ONLY'}}
    facts, sources, gap = ontology_facts_from_execution(EmptyEvidence(), run, {'ontologyFactMapping': {}}, 'TEST_ONLY-skill')
    assert facts == sources == {} and gap == 'ONTOLOGY_FACT_MAPPING_REQUIRED'


def test_dependency_receipt_does_not_claim_installed_inventory_is_actual_skill_imports(tmp_path):
    root = tmp_path / 'skill'
    root.mkdir()
    (root / 'SKILL.md').write_text('---\nrequires: []\n---\nTEST_ONLY stdlib skill', encoding='utf-8')
    declarations, declared = skill_dependencies({}, root)
    receipt = dependency_environment(declarations, declared=declared)
    assert receipt['declarationStatus'] == 'DECLARED' and receipt['dependenciesSatisfied']
    assert receipt['installedDistributions'] and 'does not claim' in receipt['inventoryScope']
    missing = dependency_environment([{'source': 'config.requires', 'requirement': 'TEST-ONLY-nonexistent-dependency-725154>=999'}], declared=True)
    assert not missing['dependenciesSatisfied'] and missing['dependencyChecks'][0]['status'] == 'MISSING'
    assert dependency_environment([], declared=False)['declarationStatus'] == 'NOT_DECLARED'


@pytest.mark.asyncio
async def test_script_output_budget_refusal_cannot_generate_successful_artifacts(tmp_path):
    store = Store(tmp_path / 'output-budget')
    try:
        fixture = Path(__file__).resolve().parents[1] / 'fixtures' / 'report_skill'
        skill = import_package(store, 'skill', 'TEST_ONLY-small-output', fixture,
            {'entry': 'scripts/report.py', 'trusted': True, 'ontologyMode': 'none', 'inputSchema': {'type': 'object'}})
        run = store.create_run({}, {'agent': {'config': {'limits': {'maxArtifactBytes': 5}}}, 'skills': {skill['id']: skill}}, 'TEST_ONLY-owner')
        with pytest.raises(MVPError) as error:
            await execute_skill(store, run, skill, {'message': 'TEST_ONLY'})
        assert error.value.code == 'ARTIFACT_BUDGET_EXCEEDED'
        assert store.artifact_records(run['runId']) == []
        assert any(event.get('eventType') == 'FAILED' for event in store.events(run['runId']))
    finally:
        store.close()


@pytest.mark.asyncio
async def test_engine_cancellation_cleans_spans_without_claiming_terminal_unknown(tmp_path, monkeypatch):
    store = Store(tmp_path / 'cancel')
    try:
        engine = Engine(store)
        entered = asyncio.Event()
        async def wait(*args):
            entered.set()
            await asyncio.Event().wait()
        monkeypatch.setattr(engine, '_agent_loop', wait)
        run = store.create_run({'question': 'TEST_ONLY'}, {'agent': {'config': {}}}, 'TEST_ONLY-owner')
        task = asyncio.create_task(engine.execute(run['runId']))
        await entered.wait()
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        result = store.get_run(run['runId'])
        assert result['status'] == 'RUNNING' and result['traceCompleteness'] == 'INCOMPLETE'
        assert any(event.get('eventType') == 'INCOMPLETE' for event in store.events(run['runId']))
    finally:
        store.close()


@pytest.mark.asyncio
async def test_debug_observer_exposes_owned_task_before_execution_wait(tmp_path, monkeypatch):
    store = Store(tmp_path / 'debug-observer')
    try:
        engine = Engine(store)
        observed, ready = {}, asyncio.Event()
        def observer(rid, task):
            observed.update(runId=rid, task=task)
        engine.on_run_created = observer
        async def wait(*args):
            ready.set()
            await asyncio.Event().wait()
        monkeypatch.setattr(engine, '_debug_body', wait)
        run = store.create_run({'question': 'TEST_ONLY'}, {'agent': {'config': {}}}, 'TEST_ONLY-owner')
        task = asyncio.create_task(engine._debug_execute(run, 'skill', {}, {}))
        await ready.wait()
        assert observed == {'runId': run['runId'], 'task': task}
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        assert run['runId'] not in engine._active
    finally:
        store.close()
