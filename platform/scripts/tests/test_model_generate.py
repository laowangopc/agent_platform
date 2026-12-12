"""The offline generators' bridge to the semantic engine's ModelGenerator (scripts/model_generate.py)."""
from __future__ import annotations

import importlib.util
import json
import subprocess
from pathlib import Path

import pytest

spec = importlib.util.spec_from_file_location('model_generate', Path(__file__).resolve().parents[1] / 'model_generate.py')
model_generate = importlib.util.module_from_spec(spec)
spec.loader.exec_module(model_generate)


def fake_engine(monkeypatch, tmp_path, result, returncode=0):
    jar = tmp_path / 'semantic.jar'
    jar.write_bytes(b'jar')
    seen = {}

    def run(command, input, capture_output, timeout, check):
        seen['command'], seen['request'] = command, json.loads(input)
        out = ('noise\nUAP_RESULT:' + json.dumps(result) + '\n').encode() if result is not None else b''
        return subprocess.CompletedProcess(command, returncode, out, b'')

    monkeypatch.setattr(model_generate.shutil, 'which', lambda name: '/usr/bin/java')
    monkeypatch.setattr(model_generate.subprocess, 'run', run)
    return str(jar), seen


def test_request_and_result(monkeypatch, tmp_path):
    jar, seen = fake_engine(monkeypatch, tmp_path, {'valid': True, 'turtle': 'T', 'shapes': 'S', 'relationships': []})
    types = [{'id': 'A', 'fields': []}]
    package = {'id': 'pkg', 'objectTypes': types, 'relationships': [{'id': 'r'}]}
    model_generate.apply(package, 'hand-turtle', 'hand-shapes', jar)
    assert package['ontology'] == {'turtle': 'T', 'shapes': 'S'}
    assert seen['command'][-1] == 'ai.uap.semantic.EngineWorker'
    assert seen['request'] == {'operation': 'model-generate', 'packageId': 'pkg', 'objectTypes': types, 'relationships': [{'id': 'r'}],
                               'turtle': 'hand-turtle', 'shapes': 'hand-shapes'}


def test_rejected_generation_stops(monkeypatch, tmp_path):
    jar, _ = fake_engine(monkeypatch, tmp_path, {'valid': False, 'errors': [{'code': 'OWL2_DL_PROFILE_VIOLATION', 'message': '不在 OWL 2 DL 内'}]})
    with pytest.raises(model_generate.GenerationError, match='OWL2_DL_PROFILE_VIOLATION'):
        model_generate.generate('pkg', [], jar=jar)


def test_worker_error_and_missing_result(monkeypatch, tmp_path):
    jar, _ = fake_engine(monkeypatch, tmp_path, {'workerError': 'IllegalArgumentException', 'message': 'Engine rejected this input'})
    with pytest.raises(model_generate.GenerationError, match='拒绝'):
        model_generate.generate('pkg', [], jar=jar)
    jar, _ = fake_engine(monkeypatch, tmp_path, None, returncode=1)
    with pytest.raises(model_generate.GenerationError, match='没有返回结果'):
        model_generate.generate('pkg', [], jar=jar)


def test_missing_jar_names_the_build_command(tmp_path, monkeypatch):
    monkeypatch.delenv('UAP_SEMANTIC_JAR', raising=False)
    with pytest.raises(model_generate.GenerationError, match='mvn'):
        model_generate.jar_path(str(tmp_path / 'absent.jar'))
