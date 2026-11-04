import json
from pathlib import Path
import sys

import pytest
from fastapi.testclient import TestClient

PROJECT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PROJECT / 'server/business_template'))
from server.business_template.bank_core.app import create_app


def make_instance(tmp_path, ident, domain):
    path = tmp_path / (ident + '.json')
    path.write_text(json.dumps({
        'id': ident,
        'domain': domain,
        'title': ident,
        'runtime': str(tmp_path / ident / 'data'),
        'version': 'TEST_ONLY',
        'features': {'evaluation': True},
    }), encoding='utf-8')
    return path


def login(client, password):
    return client.post('/api/auth/login', json={'username': 'admin', 'password': password})


def test_business_instances_reject_each_others_admin_password_and_session(tmp_path):
    acceptance_password = 'TEST_ONLY-acceptance-admin-' + 'a' * 32
    loan_password = 'TEST_ONLY-loan-admin-' + 'b' * 32
    acceptance = create_app(make_instance(tmp_path, 'acceptance-mvp', 'bank_acceptance'),
                            tmp_path / 'acceptance-runtime', admin_password=acceptance_password)
    loan = create_app(make_instance(tmp_path, 'loan-mvp', 'small_business_loan'),
                      tmp_path / 'loan-runtime', admin_password=loan_password)

    with TestClient(acceptance, base_url='https://acceptance.yitong.test') as client:
        accepted = login(client, acceptance_password)
        assert accepted.status_code == 200
        assert 'secure' in accepted.headers['set-cookie'].lower()
        acceptance_session = client.cookies.get('bank_acceptance_mvp')

    with TestClient(loan, base_url='https://loan.yitong.test') as client:
        assert login(client, acceptance_password).status_code == 401
        assert login(client, loan_password).status_code == 200
        assert client.get('/api/auth/me', headers={
            'Cookie': 'bank_small_loan_mvp=' + acceptance_session,
        }).status_code == 401


def test_configured_password_rotates_existing_account_and_revokes_sessions(tmp_path):
    old_password = 'TEST_ONLY-old-admin-' + 'c' * 32
    new_password = 'TEST_ONLY-new-admin-' + 'd' * 32
    instance = make_instance(tmp_path, 'acceptance-mvp', 'bank_acceptance')
    runtime = tmp_path / 'acceptance-runtime'

    first = create_app(instance, runtime, admin_password=old_password)
    with TestClient(first, base_url='https://acceptance.yitong.test') as client:
        assert login(client, old_password).status_code == 200
        old_session = client.cookies.get('bank_acceptance_mvp')

    second = create_app(instance, runtime, admin_password=new_password)
    with TestClient(second, base_url='https://acceptance.yitong.test') as client:
        assert client.get('/api/auth/me', headers={
            'Cookie': 'bank_acceptance_mvp=' + old_session,
        }).status_code == 401
        assert login(client, old_password).status_code == 401
        assert login(client, new_password).status_code == 200


def test_business_admin_requires_a_provisioned_password(tmp_path):
    instance = make_instance(tmp_path, 'acceptance-mvp', 'bank_acceptance')
    with pytest.raises(ValueError, match='administrator password'):
        create_app(instance, tmp_path / 'acceptance-runtime', admin_password='')
