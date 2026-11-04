"""Synthetic recovery-driver checks; no running fixture data or service is used."""
import base64
from copy import deepcopy
import importlib.util
import json
from pathlib import Path

import pytest

SPEC = importlib.util.spec_from_file_location('skill_recovery_probe_tests', Path(__file__).resolve().parents[2] / 'local/skill_recovery_probe.py')
probe = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(probe)


def test_fixture_has_all_required_executable_step_types_and_fixed_dependencies():
    body, arguments = probe.fixture()
    main, child = body['package']['skills']
    assert {row['type'] for row in main['skillSpec']['steps']} == {'validate', 'bind', 'tool', 'rule', 'condition', 'skill', 'return'}
    assert main['dependencies'] == [child['id']]
    assert arguments == {'recordId': 'synthetic-record-1'}
    assert body['package']['protocolVersion'] == '2.0'


def test_child_environment_drops_live_platform_secrets_and_selects_isolated_storage(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_SECRET_KEY', 'REAL_CONFIG_MUST_NOT_BE_USED')
    monkeypatch.setenv('UAP_SERVICE_TOKEN', 'REAL_CONFIG_MUST_NOT_BE_USED')
    monkeypatch.setenv('UAP_WORKER_DATA', 'running-worker-storage')
    env = probe.child_environment(tmp_path, 'synthetic-private-key')
    assert env['UAP_WORKER_DATA'] == str(tmp_path / 'worker')
    assert env['UAP_SECRET_KEY'] == 'synthetic-private-key'
    assert 'UAP_SERVICE_TOKEN' not in env
    assert env['UAP_RELEASE_MODE'] == 'strict'


def test_child_command_has_literal_arguments_and_no_credential(tmp_path):
    args = probe.child_command(tmp_path, 'after', step='nested', point='after')
    assert args[args.index('--case') + 1] == str(tmp_path)
    assert args[args.index('--crash-step') + 1] == 'nested'
    assert args[args.index('--crash-point') + 1] == 'after'
    assert all('key' not in arg.lower() for arg in args[2:])


def success_fixture():
    before = {'encrypted': True, 'steps': [{'step_id': 'read'}]}
    resumed = {'exitCode': 0, 'receipt': {'status': 'COMPLETED', 'result': {
        'output': {'recordId': 'synthetic-record-1', 'amount': '125.50', 'currency': 'CNY'},
        'steps': [{'stepId': 'read', 'type': 'tool', 'reused': True}]}}}
    return before, resumed


def test_recovery_asserts_actual_checkpoint_reuse_and_read_count():
    before, resumed = success_fixture()
    result = probe.verify_recovery(before, resumed, 2, 2)
    assert result['rootCheckpointReuse'] == ['read']
    assert result['readDispatches'] == 2


@pytest.mark.parametrize('fault', ['unencrypted', 'output', 'reuse', 'dispatches', 'failed-process'])
def test_recovery_rejects_incorrect_or_unverified_results(fault):
    before, resumed = success_fixture()
    reads = 2
    if fault == 'unencrypted': before['encrypted'] = False
    elif fault == 'output': resumed['receipt']['result']['output']['amount'] = '999'
    elif fault == 'reuse': resumed['receipt']['result']['steps'][0]['reused'] = False
    elif fault == 'dispatches': reads = 3
    elif fault == 'failed-process': resumed['exitCode'] = 1
    with pytest.raises(AssertionError): probe.verify_recovery(before, resumed, 2, reads)


def test_new_output_cannot_overwrite_existing_failure_evidence(tmp_path):
    (tmp_path / 'summary.json').write_text('original failure', encoding='utf-8')
    with pytest.raises(SystemExit): probe.main(['--output', str(tmp_path)])
    assert (tmp_path / 'summary.json').read_text(encoding='utf-8') == 'original failure'


def test_actual_subprocess_duplicates_and_binding_changes_use_encrypted_journal(tmp_path):
    key = base64.b64encode(bytes(range(32))).decode('ascii')
    results = probe.negative_cases(tmp_path / 'isolated', key)
    assert len(results) == 5 and all(row['status'] == 'PASS' for row in results), results
    state = probe.journal_state(tmp_path / 'isolated')
    assert state['encrypted'] and len(state['steps']) == 10
    assert probe.read_count(tmp_path / 'isolated') == 2
    assert all(row['owner'] is None for row in state['leases'])
