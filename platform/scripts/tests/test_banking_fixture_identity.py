"""Directory-backed fixture identities; no service, real JWT or database access."""
from copy import deepcopy
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / 'local'))
import banking_fixture as fixture


def directory(monkeypatch, existing=None):
    calls = []
    users = deepcopy(existing or [])
    state = {'bootstrapAdminSubject': 'explicit-bootstrap', 'expiresAt': 2000000000}
    monkeypatch.setattr(fixture, 'issue', lambda parameters,kid,subject,tenant,roles,expires,overrides=None: 'bootstrap-token')
    def request(token, method, path, body=None):
        calls.append((method,path,body))
        if path == '/api/me':
            if token == 'bootstrap-token':
                return {'tenantId':'bank-fixture-r27','externalSubject':'explicit-bootstrap','subject':'usr-admin','roles':['ADMIN']}
            return {'tenantId':'bank-fixture-r27','externalSubject':'fixture-operator','subject':'usr-operator','roles':['OPERATOR']}
        if method == 'GET':
            return users
        user = {'subject':'usr-operator','enabled':True,'roles':body['roles'],'identities':[body['identity']]}
        users.append(user)
        return user
    monkeypatch.setattr(fixture, 'directory_request', request)
    return state,calls


def test_fixture_registers_grants_via_platform_directory_and_keeps_platform_subject(monkeypatch):
    state,calls = directory(monkeypatch)
    identities = fixture.register_directory(state,{},'kid','bank-fixture-r27',{'operator':'operator-token'})
    posts = [body for method,path,body in calls if method == 'POST']
    assert posts == [{'username':'fixture-operator','displayName':'fixture-operator','roles':['OPERATOR'],
                      'identity':{'issuer':fixture.URLS['issuer'],'externalSubject':'fixture-operator'}}]
    assert identities['operator']['subject'] == 'usr-operator'
    assert 'operator-token' not in str(identities)


@pytest.mark.parametrize('user', [
    {'enabled':False,'roles':['OPERATOR']},
    {'enabled':True,'roles':[]},
    {'enabled':True,'roles':['ADMIN','OPERATOR']},
])
def test_restart_does_not_restore_revoked_or_changed_directory_grants(monkeypatch,user):
    user['identities'] = [{'issuer':fixture.URLS['issuer'],'externalSubject':'fixture-operator'}]
    state,calls = directory(monkeypatch,[user])
    with pytest.raises(RuntimeError, match='not overwritten'):
        fixture.register_directory(state,{},'kid','bank-fixture-r27',{'operator':'operator-token'})
    assert not any(method in {'POST','PUT'} for method,path,body in calls)


def test_fixture_requires_explicit_bootstrap_and_synthetic_tenant(monkeypatch):
    monkeypatch.setattr(fixture,'directory_request',lambda *args: pytest.fail('reject before HTTP'))
    with pytest.raises(RuntimeError):
        fixture.register_directory({}, {},'kid','bank-fixture-r27',{'operator':'operator-token'})
    with pytest.raises(RuntimeError):
        fixture.register_directory({'bootstrapAdminSubject':'explicit'}, {},'kid','customer-bank',{'operator':'operator-token'})


def test_existing_directory_identity_is_reused_without_reshaping_role_grants(monkeypatch):
    user = {'enabled':True,'roles':['OPERATOR'],'identities':[{'issuer':fixture.URLS['issuer'],'externalSubject':'fixture-operator'}]}
    state,calls = directory(monkeypatch,[user])
    fixture.register_directory(state,{},'kid','bank-fixture-r27',{'operator':'operator-token'})
    assert all(method == 'GET' for method,path,body in calls)
