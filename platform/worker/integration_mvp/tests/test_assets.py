from pathlib import Path
import json
import hashlib

import pytest

from integration_mvp.assets import import_package, validate_binding, execute_ontology
from integration_mvp.store import Store, MVPError


def test_import_actual_counts_without_claiming_compatibility(tmp_path):
    store = Store(tmp_path / 'runtime')
    ontology_root = tmp_path / 'ontology'
    ontology_root.mkdir()
    rules = [{'id': f'R{i}'} for i in range(1, 89) if i not in (40, 41, 42)]
    functions = [{'functionId': f'FN-{i}', 'status': 'designed'} for i in range(1, 15)]
    (ontology_root / 'rule_clauses.json').write_text(json.dumps({'rules': rules}), encoding='utf-8')
    (ontology_root / 'functions.json').write_text(json.dumps({'functions': functions}), encoding='utf-8')
    original = {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in ontology_root.iterdir()}
    ontology = import_package(store, 'ontology', 'bank_acceptance', ontology_root,
                              {'status': 'AVAILABLE', 'internalVersion': 'v1.1.0'})
    skill_root = tmp_path / 'skill'
    skill_root.mkdir()
    (skill_root / 'SKILL.md').write_text('---\nversion: v1.5.3\n---\n88 条 rules', encoding='utf-8')
    (skill_root / 'ontology-binding.yaml').write_text('ontologyId: bank_acceptance\nontologyVersion: v1.1.0\nallowReasoning: false\n', encoding='utf-8')
    skill = import_package(store, 'skill', 'review', skill_root,
                          {'ontologyBinding': {'id': 'bank_acceptance', 'version': ontology['version'], 'executionMode': 'script'}})
    validation = skill['config']['bindingValidation']
    assert skill['status'] == 'DRAFT'
    assert skill['config']['executionSupport']['status'] == 'UNSUPPORTED'
    assert not skill['config']['executionSupport']['entryAvailable']
    assert not skill['config']['executionSupport']['executionVerified']
    with pytest.raises(MVPError, match='启用前请指定'):
        import_package(store, 'skill', 'review-no-entry-active', skill_root,
                       {'status':'AVAILABLE','trusted':True})
    difference = next(g for g in validation['gaps'] if g['code'] == 'RULE_SET_MISMATCH')
    assert difference['missingInOntology'] == ['R40', 'R41', 'R42']
    assert difference['skillRuleCount'] == 88
    assert difference['ontologyRuleCount'] == 85
    assert not validation['compatible']
    assert len(validation['support']['functions']) == 14
    assert {f['status'] for f in validation['support']['functions']} == {'DESIGNED'}
    assert {p.name: hashlib.sha256(p.read_bytes()).hexdigest() for p in ontology_root.iterdir()} == original


def test_manifest_mismatch_refused(tmp_path):
    store = Store(tmp_path / 'runtime')
    root = tmp_path / 'package'
    root.mkdir()
    (root / 'rule_clauses.json').write_text('{"rules":[]}', encoding='utf-8')
    (root / 'manifest.json').write_text(json.dumps({'files': [{'path': 'rule_clauses.json', 'sha256': '0' * 64}]}), encoding='utf-8')
    with pytest.raises(MVPError, match='Manifest content'):
        import_package(store, 'ontology', 'bad', root)


def test_declared_dependency_cannot_be_switched_off(tmp_path):
    store = Store(tmp_path / 'runtime')
    validation = validate_binding(store, {'ontologyMode': 'none', 'package': {'declaration': {'ontologyId': 'required'}}})
    assert not validation['compatible']
    assert validation['gaps'][0]['code'] == 'PACKAGE_REQUIRES_ONTOLOGY'


@pytest.mark.asyncio
async def test_actual_rule_semantics_and_missing_facts(tmp_path):
    store = Store(tmp_path / 'runtime')
    ontology = store.put_asset('ontology', 'example', {'status': 'AVAILABLE',
        'rules': [{'id': 'R1'}, {'id': 'R2'}, {'id': 'R3', 'functionIds': ['FN-1']}, {'id': 'R4'}],
        'functions': [{'functionId': 'FN-1', 'status': 'designed'}],
        'implementations': {'R1': {'operator': 'gte', 'field': 'amount', 'value': 10},
                            'R2': {'operator': 'date_validity', 'field': 'expiry', 'asOfField': 'asOf'}}})
    run = store.create_run({}, {'ontologies': {'example': ontology}}, 'tester')
    result = await execute_ontology(store, run, ontology, {'facts': {'amount': 10, 'expiry': '长期'}})
    assert [r['status'] for r in result['rules']] == ['COMPUTED', 'COMPUTED', 'DESIGNED', 'UNSUPPORTED']
    assert result['functions'][0]['status'] == 'DESIGNED'
    assert result['functions'][0]['executionEvidence'] is False
    assert result['rules'][0]['truth'] is True
    assert result['rules'][1]['truth'] is True
    assert not result['complete']
    assert result['businessConclusion'] == 'UNDETERMINED'
    other = store.create_run({}, {'ontologies': {'example': ontology}}, 'tester')
    missing = await execute_ontology(store, other, ontology, {'ruleId': 'R1', 'facts': {}})
    assert missing['rules'][0]['status'] == 'MISSING_FACTS'


@pytest.mark.asyncio
async def test_zoned_dates_use_shanghai_calendar(tmp_path):
    store = Store(tmp_path / 'runtime')
    ontology = store.put_asset('ontology', 'date', {'rules': [{'id': 'DATE'}], 'implementations': {
        'DATE': {'operator': 'date_days_lte', 'field': 'end', 'fromField': 'start', 'value': 0}}})
    run = store.create_run({}, {}, 'tester')
    output = await execute_ontology(store, run, ontology, {'ruleId': 'DATE', 'facts': {
        'start': '2026-11-02T00:30:00+08:00', 'end': '2026-11-01T17:00:00Z'}})
    assert output['rules'][0]['truth'] is True
    assert output['rules'][0]['fieldEvidence'][-1]['timeZone'] == 'Asia/Shanghai'


@pytest.mark.asyncio
async def test_compiled_when_then_false_is_not_business_pass(tmp_path):
    store = Store(tmp_path / 'runtime')
    root = tmp_path / 'ontology'
    root.mkdir()
    rule = {'id': 'R1', 'params': [{'key': 'limit', 'value': 10, 'source': 'TEST_ONLY threshold'}],
            'logic': {'when': [{'cls': 'business', 'f': 'amount', 'op': '>', 'pv': 'R1.limit'}],
                      'then': [{'act': 'create', 'set': {'passed': False}}]}}
    (root / 'rule_clauses.json').write_text(json.dumps({'rules': [rule]}), encoding='utf-8')
    ontology = import_package(store, 'ontology', 'bank', root)
    run = store.create_run({}, {}, 'tester')
    result = await execute_ontology(store, run, ontology, {'facts': {'business': {'amount': 5}}})
    assert result['rules'][0]['truth'] is False
    assert result['rules'][0]['disposition'] == 'NOT_TRIGGERED'
    assert result['businessConclusion'] != 'PASS'
