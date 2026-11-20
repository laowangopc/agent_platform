"""TEST_ONLY cross-process model catalog regressions; no model/bank/service calls."""
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

import pytest

from integration_mvp import postgres_state
from integration_mvp.model_catalog import ModelCatalog
from integration_mvp.store import MVPError, Store
from uap_worker import workbench


SECRET = 'TEST_ONLY_MODEL_CATALOG_SYNTHETIC_VALUE'


@pytest.fixture
def catalog_workspace(tmp_path, monkeypatch):
    legacy = tmp_path / 'legacy'
    monkeypatch.setenv('UAP_WORKBENCH_ENABLED', 'true')
    monkeypatch.setenv('UAP_WORKBENCH_LEGACY_TENANT', 'local')
    monkeypatch.setenv('UAP_WORKBENCH_LEGACY_ROOT', str(legacy))
    monkeypatch.setenv('UAP_WORKBENCH_DATA_ROOT', str(tmp_path / 'tenants'))
    monkeypatch.setenv('UAP_WORKBENCH_PUBLIC_ORIGIN', 'http://127.0.0.1:15173')
    manager = workbench.TenantRuntimes()
    monkeypatch.setattr(workbench, '_manager', manager)
    store = Store(legacy)
    credential = store.put_credential('TEST_ONLY-model-key', {'purpose': 'model',
        'allowedTarget': 'https://synthetic.invalid', 'businessSystemId': 'TEST_ONLY',
        'environment': 'TEST_ONLY'}, SECRET)
    ref = {'id': credential['id'], 'version': credential['version']}
    model = store.put_asset('model', 'TEST_ONLY-model', {'status': 'AVAILABLE',
        'baseUrl': 'https://synthetic.invalid/v1', 'model': 'TEST_ONLY-model', 'credentialRef': ref})
    store.put_workspace_policy('model', {'modelRef': {'id': model['id'], 'version': model['version']},
        'responseFormat': 'json_object', 'thinkingMode': 'default', 'maxOutputTokens': 2048})
    try:
        yield store, manager, ref
    finally:
        manager.close_catalogs()
        store.close()


def test_reader_cannot_write_or_initialize_a_missing_key(catalog_workspace):
    store, manager, ref = catalog_workspace
    catalog = workbench.get_model_catalog('local')
    assert isinstance(catalog, ModelCatalog)
    assert not manager.apps
    assert catalog.resolve_credential(ref, 'https://synthetic.invalid/v1/chat/completions', 'model') == SECRET
    with pytest.raises(MVPError, match='只允许读取') as error:
        catalog.put_asset('model', 'forbidden', {'status': 'AVAILABLE'})
    assert error.value.code == 'MODEL_CATALOG_READ_ONLY'
    with pytest.raises((sqlite3.OperationalError, *postgres_state.database_errors())):  # read-only file / READ ONLY transaction
        catalog._db.execute('UPDATE assets SET status=status')
    manager.close_catalogs()
    key = store.root / 'private' / 'credential-key.bin'
    key.unlink()  # Only this TEST_ONLY fixture's key; the reader must never replace it.
    with pytest.raises(MVPError) as missing:
        workbench.get_model_catalog('local')
    assert missing.value.code == 'SECRET_KEY_UNAVAILABLE'
    assert not key.exists()


def test_missing_catalog_root_accessor_makes_no_files_and_does_not_create_api(catalog_workspace):
    _, manager, _ = catalog_workspace
    target = workbench.get_model_store_root('not-created')
    assert target.name == workbench.tenant_key('not-created')
    assert not target.exists()
    assert workbench.get_model_catalog('not-created') is None
    assert not target.exists()
    assert not manager.apps


def test_reader_sees_live_wal_status_changes_and_reuses_no_writable_store(catalog_workspace):
    store, manager, ref = catalog_workspace
    catalog = workbench.get_model_catalog('local')
    assert workbench.get_model_catalog('local') is catalog
    store.set_asset_status('model', 'TEST_ONLY-model', '1', 'DISABLED')
    assert catalog.get_asset('model', 'TEST_ONLY-model', '1')['status'] == 'DISABLED'
    store.set_credential_status(ref, 'DISABLED')
    with pytest.raises(MVPError) as disabled:
        catalog.resolve_credential(ref, 'https://synthetic.invalid', 'model')
    assert disabled.value.code == 'CREDENTIAL_DISABLED'
    assert not manager.apps


def test_temporal_lazy_model_catalog_in_another_process_preserves_running_api_run(catalog_workspace):
    store, _, ref = catalog_workspace
    run = store.create_run({'question': 'TEST_ONLY active API run'}, {}, 'TEST_ONLY-owner', mode='TEST_ONLY')
    store.update_run(run['runId'], status='RUNNING')
    span = store.start_span(run['runId'], 'model', {'sourceType': 'TEST_ONLY'})
    original_run = store.get_run(run['runId'])
    original_events = store.events(run['runId'])
    original_audit = store._db.execute('SELECT COUNT(*) FROM audit').fetchone()[0]
    original_metadata = store.get_credential(ref)
    original_key = hashlib.sha256((store.root / 'private' / 'credential-key.bin').read_bytes()).hexdigest()
    script = r'''
import asyncio,json,sys
from unittest.mock import AsyncMock
from uap_worker import workbench_models as models,authorization
from uap_worker import workbench
from integration_mvp.store import MVPError
assert models._store_resolver is None
assert 'integration_mvp.app' not in sys.modules
authorization.reauthorize=AsyncMock(return_value={'allowed':True})
@models.with_workspace_model
async def invoke(body):
    configuration=models.configuration()
    assert configuration['model']=='TEST_ONLY-model'
    assert models.secret()=='TEST_ONLY_MODEL_CATALOG_SYNTHETIC_VALUE'
    return configuration['routeId']
assert asyncio.run(invoke({'context':{'tenantId':'local','subject':'TEST_ONLY-core-user','runId':'TEST_ONLY-Temporal-run'}}))=='TEST_ONLY-model'
catalog=workbench.get_model_catalog('local')
assert not workbench.runtimes().apps
assert models._store_resolver is None
assert 'integration_mvp.app' not in sys.modules
try:
    catalog.put_asset('model','forbidden',{})
except MVPError as error:
    assert error.code=='MODEL_CATALOG_READ_ONLY'
else:
    raise AssertionError('read-only catalog accepted a write')
workbench.close_model_catalogs()
print(json.dumps({'ok':True,'apiCreated':False,'resolverInitiallyAbsent':True}))
'''
    allowed = {'SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA',
               'UAP_WORKER_STATE_DSN', 'UAP_WORKER_DB_PASSWORD', 'UAP_WORKBENCH_RUN_LEASE_SECONDS'}
    environment = {name: value for name, value in os.environ.items() if name.upper() in allowed}
    environment.update(PYTHONPATH=str(Path(__file__).resolve().parents[1]), PYTHONUTF8='1',
        PYTHONDONTWRITEBYTECODE='1', UAP_WORKBENCH_ENABLED='true', UAP_WORKBENCH_LEGACY_TENANT='local',
        UAP_WORKBENCH_LEGACY_ROOT=str(store.root), UAP_WORKBENCH_DATA_ROOT=str(store.root.parent / 'tenants'),
        UAP_WORKBENCH_PUBLIC_ORIGIN='http://127.0.0.1:15173')
    result = subprocess.run([sys.executable, '-c', script], env=environment, capture_output=True,
        text=True, encoding='utf-8', timeout=30, check=False)
    (store.root.parent / 'catalog-subprocess.stdout').write_text(result.stdout, encoding='utf-8')
    (store.root.parent / 'catalog-subprocess.stderr').write_text(result.stderr, encoding='utf-8')
    # Output never contains the synthetic credential or any vault contents.
    assert result.returncode == 0, 'TEST_ONLY catalog subprocess failed; inspect the retained test stderr separately'
    assert json.loads(result.stdout) == {'ok': True, 'apiCreated': False, 'resolverInitiallyAbsent': True}
    assert store.get_run(run['runId']) == original_run
    assert store.get_run(run['runId'])['status'] == 'RUNNING'
    assert store.events(run['runId']) == original_events
    assert store._db.execute('SELECT COUNT(*) FROM audit').fetchone()[0] == original_audit
    assert store.get_credential(ref) == original_metadata
    assert 'lastUsedAt' not in store.get_credential(ref)
    assert hashlib.sha256((store.root / 'private' / 'credential-key.bin').read_bytes()).hexdigest() == original_key
