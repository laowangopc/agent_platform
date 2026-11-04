"""Isolated KYC driver configuration checks using synthetic identities only."""
import importlib.util
import json
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / 'local'))
SPEC = importlib.util.spec_from_file_location('banking_kyc_driver_tests', ROOT / 'local/verify_banking_kyc.py')
driver = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(driver)


def tokens(prefix='synthetic'):
    return {role: prefix + '-' + role for role in ('builder', 'operator', 'reviewer', 'second')}


def test_supplied_identity_set_never_falls_back_to_other_tenant_tokens():
    assert driver.selected_tokens({'tokens': tokens('old')}, tokens('new')) == tokens('new')
    with pytest.raises(ValueError) as error:
        driver.selected_tokens({'tokens': tokens('old')}, {'builder': 'PRIVATE_SYNTHETIC_VALUE'})
    assert 'PRIVATE_SYNTHETIC_VALUE' not in str(error.value)


@pytest.mark.parametrize('role', ['builder', 'operator', 'reviewer', 'second'])
def test_every_required_identity_including_second_reviewer_is_required(role):
    supplied = tokens()
    del supplied[role]
    with pytest.raises(ValueError): driver.selected_tokens({}, supplied)


def test_selected_tenant_port_and_credentials_are_isolated(tmp_path, monkeypatch):
    state = tmp_path / 'state.json'
    state.write_text(json.dumps({'tenantId': 'old-tenant', 'tokens': tokens('old'), 'urls': {'core': 'http://127.0.0.1:8188'}}), encoding='utf-8')
    supplied = tmp_path / 'tokens.json'
    supplied.write_text(json.dumps(tokens('new')), encoding='utf-8')
    monkeypatch.setattr(driver, 'DATA', tmp_path / 'runtime')
    monkeypatch.setattr(driver, 'path_guard', lambda p: p)
    monkeypatch.setattr(driver, 'restrict', lambda p: None)
    monkeypatch.setattr(driver, 'Client', lambda *a, **k: object())
    instance = driver.Qualification(tmp_path, fixture=state, tokens_file=supplied, tenant_id='new-tenant', mock_port=9019)
    assert instance.tenant_id == 'new-tenant'
    assert instance.mock_url == 'http://127.0.0.1:9019'
    assert instance.tokens == tokens('new')
    assert instance.database.is_relative_to(tmp_path / 'runtime')
    assert not any(name.startswith('UAP_KYC_') for name in driver.os.environ)


@pytest.mark.parametrize('port', [1, 80, 65536])
def test_invalid_mock_ports_are_rejected_before_any_state_or_data_read(tmp_path, port):
    with pytest.raises(ValueError):
        driver.Qualification(tmp_path, fixture=tmp_path / 'does-not-exist', mock_port=port)
