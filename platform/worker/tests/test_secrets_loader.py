"""Docker secret files become the Worker's configuration without overriding explicit variables."""
from uap_worker import secrets


def test_secret_files_are_loaded_and_explicit_variables_win(tmp_path, monkeypatch):
    (tmp_path / 'UAP_SERVICE_TOKEN').write_text('token-from-file\n', encoding='utf-8')
    (tmp_path / 'UAP_SECRET_KEY').write_text('key-from-file', encoding='utf-8')
    (tmp_path / 'lowercase').write_text('ignored', encoding='utf-8')
    (tmp_path / 'UAP_MODEL_API_KEY').write_text('', encoding='utf-8')  # an unset optional key stays empty
    monkeypatch.delenv('UAP_SERVICE_TOKEN', raising=False)
    monkeypatch.delenv('UAP_MODEL_API_KEY', raising=False)
    monkeypatch.setenv('UAP_SECRET_KEY', 'explicit')
    loaded = secrets.load(tmp_path)
    import os
    assert os.environ['UAP_SERVICE_TOKEN'] == 'token-from-file' and os.environ['UAP_SECRET_KEY'] == 'explicit'
    assert os.environ['UAP_MODEL_API_KEY'] == '' and 'lowercase' not in os.environ
    assert loaded == ['UAP_MODEL_API_KEY', 'UAP_SERVICE_TOKEN']
    monkeypatch.delenv('UAP_SERVICE_TOKEN')
    monkeypatch.delenv('UAP_MODEL_API_KEY')


def test_missing_directory_loads_nothing(tmp_path):
    assert secrets.load(tmp_path / 'absent') == []
