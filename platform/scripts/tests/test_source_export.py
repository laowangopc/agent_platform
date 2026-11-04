"""Synthetic source export naming tests; no real credential is read or created."""
import importlib.util
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1]
spec = importlib.util.spec_from_file_location('source_release_security_test', SCRIPTS/'source-release.py')
exporter = importlib.util.module_from_spec(spec)
spec.loader.exec_module(exporter)


@pytest.fixture
def project(tmp_path, monkeypatch):
    monkeypatch.setattr(exporter, 'ROOT', tmp_path)
    return tmp_path


@pytest.mark.parametrize('filename', ['.env', '.ENV', '.Env.local', 'TLS.KEY', 'CERT.PEM', 'store.PFX', 'store.P12', 'signing.P8', 'trust.JKS', 'private.KEYSTORE', 'runtime.LOG', 'compiled.PYC'])
def test_environment_and_key_names_are_excluded_case_insensitively(project, filename):
    (project/filename).write_text('SYNTHETIC_NOT_A_CREDENTIAL', encoding='utf-8')
    assert list(exporter.inputs()) == []


@pytest.mark.parametrize('filename', ['credentials.json', 'Credentials.Yaml', 'SECRETS.YML', 'credential.toml', 'SECRET.INI', 'local-launch.JSON', 'credentials', '.netrc', 'id_rsa', 'id_ecdsa', 'id_ed25519', 'id_ecdsa_sk', 'id_ed25519_sk'])
def test_runtime_credential_configs_refuse_export_without_reading_values(project, filename):
    sentinel = 'SYNTHETIC_NOT_A_CREDENTIAL_DO_NOT_ECHO'
    (project/filename).write_text(sentinel, encoding='utf-8')
    with pytest.raises(ValueError, match='Runtime credential file') as error:
        list(exporter.inputs())
    assert sentinel not in str(error.value)


def test_examples_and_real_source_survive_while_mixed_case_runtime_dirs_do_not(project):
    expected = ['.ENV.EXAMPLE', 'README.md', 'credentials.example.yaml', 'source.py']
    for filename in expected:
        (project/filename).write_text('SYNTHETIC_TEMPLATE_ONLY', encoding='utf-8')
    for directory in ['Data', 'CACHE', 'Node_Modules', 'TARGET', 'Evidence', '__PYCACHE__']:
        path = project/directory
        path.mkdir()
        (path/'credentials.yaml').write_text('SYNTHETIC_NOT_A_CREDENTIAL', encoding='utf-8')
    assert sorted(name for name, _ in exporter.inputs()) == sorted(expected)
