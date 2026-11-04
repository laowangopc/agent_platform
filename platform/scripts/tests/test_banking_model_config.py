"""Synthetic model configuration checks; no service starts or paid model calls."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys

import pytest

LOCAL = Path(__file__).resolve().parents[2]/'local'
sys.path.insert(0, str(LOCAL))
import model_config
import banking_fixture as fixture

SECRET = 'synthetic-not-a-real-provider-key'


def values():
    return {'UAP_MODEL_BASE_URL': 'https://api.deepseek.com',
            'UAP_MODEL_NAME': 'deepseek-flash', 'UAP_MODEL_API_KEY': SECRET,
            'UAP_MODEL_PROVIDER': 'deepseek', 'UAP_MODEL_RESPONSE_FORMAT': 'json_object',
            'UAP_MODEL_THINKING': 'disabled', 'UAP_MODEL_MAX_OUTPUT_TOKENS': '2048'}


@pytest.fixture
def config_file(tmp_path, monkeypatch):
    # Content and propagation tests isolate platform ACL verification below.
    monkeypatch.setattr(model_config, '_private_file', lambda path: None)
    # The centralized runner may place all synthetic files beneath its real
    # evidence root. Model this fixture's installation separately so positive
    # cases exercise propagation without weakening the production path guard.
    monkeypatch.setattr(fixture, 'RUNTIME', tmp_path/'synthetic-installation')
    path = tmp_path/'model.json'
    path.write_text(json.dumps(values()), encoding='utf-8')
    return path


def test_explicit_json_values_are_private_and_do_not_change_process_environment(config_file, capsys):
    before = dict(os.environ)
    loaded = model_config.load_model_config(config_file)
    assert loaded.environment() == values()
    assert loaded.reference == str(config_file.resolve())
    assert SECRET not in repr(loaded) + json.dumps(loaded.diagnostic())
    assert loaded.diagnostic()['status'] == 'CONFIGURED_NOT_EVALUATED'
    assert dict(os.environ) == before
    assert capsys.readouterr() == ('', '')


def test_literal_dotenv_does_not_execute_or_expand_values(tmp_path, monkeypatch):
    monkeypatch.setattr(model_config, '_private_file', lambda path: None)
    path = tmp_path/'model.env'
    configured = values()
    configured['UAP_MODEL_API_KEY'] = '${ENV_SECRET}$(not-executed)`still-literal`'
    path.write_text('\ufeff# private fixture\n' + '\n'.join(
        f'{key}="{value}"' for key, value in configured.items()), encoding='utf-8')
    loaded = model_config.load_model_config(path)
    assert loaded.environment() == configured


@pytest.mark.parametrize('change', [
    {'PYTHONPATH': SECRET}, {'UAP_MODEL_UNREVIEWED_OPTION': SECRET},
    {'UAP_SERVICE_TOKEN': SECRET}, {'UAP_MODEL_API_KEY': ''},
    {'UAP_MODEL_API_KEY': 'newline\n'+SECRET}, {'UAP_MODEL_API_KEY': 'space '+SECRET},
    {'UAP_MODEL_NAME': 8}, {'UAP_MODEL_MAX_OUTPUT_TOKENS': '0'},
    {'UAP_MODEL_MAX_OUTPUT_TOKENS': '8193'}, {'UAP_MODEL_MAX_OUTPUT_TOKENS': '2.5'},
    {'UAP_MODEL_RESPONSE_FORMAT': 'arbitrary'}, {'UAP_MODEL_THINKING': 'sometimes'},
    {'UAP_MODEL_BASE_URL': 'http://api.deepseek.com'},
    {'UAP_MODEL_BASE_URL': 'https://user:'+SECRET+'@api.deepseek.com'},
    {'UAP_MODEL_BASE_URL': 'https://api.deepseek.com?key='+SECRET},
    {'UAP_MODEL_BASE_URL': 'https://api.deepseek.com#'+SECRET},
    {'UAP_MODEL_BASE_URL': 'https://api.deepseek.com:invalid'},
])
def test_invalid_or_unapproved_configuration_never_echoes_values(config_file, change, capsys):
    config_file.write_text(json.dumps({**values(), **change}), encoding='utf-8')
    with pytest.raises(model_config.ModelConfigError) as error:
        model_config.load_model_config(config_file)
    assert SECRET not in str(error.value)
    assert capsys.readouterr() == ('', '')


@pytest.mark.parametrize('body', [
    '[]', '{"invalid":"'+SECRET+'"}', '{"invalid":"'+SECRET+'",}',
    '{"UAP_MODEL_API_KEY":"'+SECRET+'","UAP_MODEL_API_KEY":"duplicate"}',
    '"'+SECRET+'"',
])
def test_malformed_or_duplicate_json_is_rejected_without_values(config_file, body):
    config_file.write_text(body, encoding='utf-8')
    with pytest.raises(model_config.ModelConfigError) as error:
        model_config.load_model_config(config_file)
    assert SECRET not in str(error.value)


@pytest.mark.parametrize('base', ['http://127.0.0.1:8997/v1', 'http://[::1]:8997/v1', 'http://localhost:8997'])
def test_explicit_loopback_gateway_can_use_http(config_file, base):
    config_file.write_text(json.dumps({**values(), 'UAP_MODEL_BASE_URL': base}), encoding='utf-8')
    assert model_config.load_model_config(config_file).environment()['UAP_MODEL_BASE_URL'] == base


def test_size_unicode_source_and_evidence_boundaries(config_file, tmp_path):
    for content in (b'\xff', b'x'*(model_config.MAX_CONFIG_BYTES+1)):
        config_file.write_bytes(content)
        with pytest.raises(model_config.ModelConfigError):
            model_config.load_model_config(config_file)
    config_file.write_text(json.dumps(values()), encoding='utf-8')
    with pytest.raises(model_config.ModelConfigError, match='outside source and evidence'):
        model_config.load_model_config(config_file, forbidden_roots=[tmp_path])
    with pytest.raises(model_config.ModelConfigError):
        model_config.load_model_config('relative-model.json')


def test_fixture_model_configuration_rejects_its_evidence_root(config_file, monkeypatch):
    evidence = fixture.RUNTIME/'evidence'
    evidence.mkdir(parents=True)
    forbidden = evidence/'synthetic-model.json'
    forbidden.write_text(json.dumps(values()), encoding='utf-8')
    monkeypatch.setattr(model_config, '_private_file', lambda path: pytest.fail('evidence must be rejected before reading'))
    with pytest.raises(model_config.ModelConfigError, match='outside source and evidence'):
        fixture.model_configuration(str(forbidden))


def test_dotenv_duplicate_and_malformed_entries_are_safe(config_file):
    path = config_file.with_suffix('.env')
    for content in (f'UAP_MODEL_API_KEY={SECRET}\nUAP_MODEL_API_KEY=duplicate',
                    f'export UAP_MODEL_API_KEY={SECRET}',
                    f'UAP_MODEL_API_KEY="{SECRET}', SECRET):
        path.write_text(content, encoding='utf-8')
        with pytest.raises(model_config.ModelConfigError) as error:
            model_config.load_model_config(path)
        assert SECRET not in str(error.value)


def test_file_permission_verification_precedes_read(config_file, monkeypatch):
    def reject(path):
        raise model_config.ModelConfigError('MODEL_CONFIG_PERMISSIONS: denied')
    monkeypatch.setattr(model_config, '_private_file', reject)
    monkeypatch.setattr(model_config.os, 'open', lambda *args: pytest.fail('unverified secret read'))
    with pytest.raises(model_config.ModelConfigError, match='MODEL_CONFIG_PERMISSIONS'):
        model_config.load_model_config(config_file)


def test_real_platform_permission_check_accepts_only_private_file(tmp_path):
    path = tmp_path/'model.env'
    path.write_text('synthetic permission fixture, no credentials', encoding='utf-8')
    if os.name == 'nt':
        fixture.powershell({'operation':'restrict', 'path':str(path), 'directory':False})
    else:
        path.chmod(0o600)
    model_config._private_file(path)
    if os.name == 'nt':
        result = subprocess.run(['icacls.exe',str(path),'/grant','*S-1-1-0:R'],capture_output=True,timeout=10,
                                creationflags=subprocess.CREATE_NO_WINDOW)
        assert result.returncode == 0
        try:
            with pytest.raises(model_config.ModelConfigError, match='MODEL_CONFIG_PERMISSIONS'):
                model_config._private_file(path)
        finally:
            fixture.powershell({'operation':'restrict', 'path':str(path), 'directory':False})
    else:
        path.chmod(0o644)
        with pytest.raises(model_config.ModelConfigError):
            model_config._private_file(path)


def test_link_is_rejected_before_permissions_or_read(config_file, monkeypatch):
    monkeypatch.setattr(Path, 'is_symlink', lambda path: path == config_file)
    monkeypatch.setattr(model_config, '_private_file', lambda path: pytest.fail('linked path must be rejected first'))
    with pytest.raises(model_config.ModelConfigError, match='reparse-point'):
        model_config.load_model_config(config_file)


def runtime_state(tmp_path):
    return {'instanceId':'synthetic-fixture-instance', 'serviceToken':'synthetic-service',
            'secretKey':'synthetic-state-key', 'databasePassword':'synthetic-db',
            'bankingMockToken':'synthetic-mock', 'processes':{},
            'inputs':{'core':{'path':'synthetic-core.jar'}, 'semantic':{'path':'synthetic-semantic.jar'}}}


def test_fixture_bootstrap_admin_requires_explicit_state_and_cannot_be_inherited(tmp_path, monkeypatch):
    monkeypatch.setenv('UAP_BOOTSTRAP_ADMIN_ISSUER', 'https://untrusted.invalid')
    monkeypatch.setenv('UAP_BOOTSTRAP_ADMIN_SUBJECT', 'untrusted-subject')
    state = runtime_state(tmp_path)
    environment = fixture.runtime_environment(state, 'core')
    assert environment['UAP_BOOTSTRAP_ADMIN_ISSUER'] == ''
    assert environment['UAP_BOOTSTRAP_ADMIN_SUBJECT'] == ''
    state['bootstrapAdminSubject'] = 'fixture-explicit-bootstrap'
    environment = fixture.runtime_environment(state, 'core')
    assert environment['UAP_BOOTSTRAP_ADMIN_ISSUER'] == fixture.URLS['issuer']
    assert environment['UAP_BOOTSTRAP_ADMIN_SUBJECT'] == 'fixture-explicit-bootstrap'


@pytest.mark.parametrize('service', [None, 'worker', 'temporal-worker', 'core', 'semantic', 'mock', 'issuer'])
def test_inherited_model_variables_never_enable_legacy_fixture(tmp_path, monkeypatch, service):
    for key, value in values().items():
        monkeypatch.setenv(key, value)
    monkeypatch.setenv('UAP_MODEL_UNREVIEWED_OPTION', SECRET)
    environment = fixture.runtime_environment(runtime_state(tmp_path), service)
    assert not any(key.startswith('UAP_MODEL_') for key in environment)


@pytest.mark.parametrize('service', ['worker', 'temporal-worker', 'core', 'semantic', 'mock', 'issuer'])
def test_explicit_model_values_only_reach_model_workers(tmp_path, service):
    environment = fixture.runtime_environment(runtime_state(tmp_path), service,
                                              {**values(), 'UNTRUSTED_ENV': SECRET})
    assert {key:value for key,value in environment.items() if key.startswith('UAP_MODEL_')} == (
        values() if service in fixture.MODEL_SERVICES else {})
    assert 'UNTRUSTED_ENV' not in environment


@pytest.mark.parametrize('service', ['worker', 'temporal-worker', 'core', 'mock'])
@pytest.mark.parametrize('configured', [True, False])
def test_child_entrypoint_discards_inherited_values_and_reloads_only_worker_reference(config_file, monkeypatch, service, configured):
    for key in model_config.MODEL_ENVIRONMENT_KEYS:
        monkeypatch.setenv(key, 'inherited-value-must-not-survive')
    monkeypatch.setenv('UAP_MODEL_UNREVIEWED_OPTION', 'inherited-value-must-not-survive')
    state = {'modelConfigReference':str(config_file)} if configured else {}
    fixture.configure_child_model(service, state)
    current = {key:value for key,value in os.environ.items() if key.startswith('UAP_MODEL_')}
    assert current == (values() if configured and service in fixture.MODEL_SERVICES else {})


def test_selected_worker_restart_preserves_reference_without_copying_key(config_file, tmp_path, monkeypatch, capsys):
    state = runtime_state(tmp_path)
    state.update(modelConfigReference=str(config_file), modelsConfigured=True,
                 identityReadiness={'checks':{'synthetic':True}})
    monkeypatch.setattr(fixture, 'read', lambda: copy.deepcopy(state))
    monkeypatch.setattr(fixture, 'restrict', lambda path: None)
    captured = []
    monkeypatch.setattr(fixture, 'launch_services', lambda saved,names: captured.append((saved,names)))
    fixture.start(names=['worker'])
    restarted, names = captured[0]
    assert restarted['modelConfigReference'] == str(config_file)
    assert names == ['worker'] and restarted['modelsConfigured'] is True
    assert SECRET not in json.dumps(restarted) + capsys.readouterr().out


def test_explicit_reconfiguration_requires_both_model_workers(config_file, tmp_path, monkeypatch):
    state = runtime_state(tmp_path)
    state['withTemporal'] = True
    monkeypatch.setattr(fixture, 'read', lambda: state)
    monkeypatch.setattr(fixture, 'restrict', lambda path: pytest.fail('must reject before side effects'))
    with pytest.raises(RuntimeError, match='MODEL_CONFIG_RESTART'):
        fixture.start(names=['worker'], model_config=str(config_file))


def test_launch_does_not_put_model_secrets_in_state_commands_or_other_services(config_file, tmp_path, monkeypatch):
    (tmp_path/'logs').mkdir()
    monkeypatch.setattr(fixture, 'ROOT', tmp_path)
    state = runtime_state(tmp_path)
    state['modelConfigReference'] = str(config_file)
    commands = {service:['synthetic-python',service] for service in ('worker','temporal-worker','core')}
    monkeypatch.setattr(fixture, 'commands_for', lambda saved: commands)
    monkeypatch.setattr(fixture, 'health', lambda *args: True)
    monkeypatch.setattr(fixture, 'process_info', lambda pid: {'CreationDate':'synthetic'})
    persisted, spawned = [], []
    monkeypatch.setattr(fixture, 'save', lambda path,value: persisted.append(copy.deepcopy(value)))
    class FakeProcess:
        pid = 123456
        def poll(self):
            return None
    def launch(command, **kwargs):
        spawned.append((command,kwargs['env']))
        return FakeProcess()
    monkeypatch.setattr(fixture.subprocess, 'Popen', launch)
    fixture.launch_services(state, ['worker','temporal-worker','core'])
    assert all(environment.get('UAP_MODEL_API_KEY') == SECRET for command,environment in spawned[:2])
    assert not any(key.startswith('UAP_MODEL_') for key in spawned[2][1])
    assert SECRET not in json.dumps(persisted) + json.dumps(commands)
    assert all(path.stat().st_size == 0 for path in (tmp_path/'logs').iterdir())


def test_diagnostic_is_safe_and_never_claims_model_evaluation(config_file, monkeypatch):
    configured = fixture.model_diagnostic({'modelConfigReference':str(config_file)})
    assert configured['configured'] and configured['status'] == 'CONFIGURED_NOT_EVALUATED'
    missing = fixture.model_diagnostic({})
    assert missing['status'] == 'NOT_CONFIGURED'
    config_file.unlink()
    failed = fixture.model_diagnostic({'modelConfigReference':str(config_file)})
    assert failed['status'] == 'MODEL_CONFIG_PATH' and failed['configured'] is False
    assert SECRET not in json.dumps([configured, missing, failed])
