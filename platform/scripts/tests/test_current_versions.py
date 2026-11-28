"""docs/CURRENT.md versions block: generated from the pinning files, and --check catches drift."""
import importlib.util
import json
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / 'current_versions.py'
spec = importlib.util.spec_from_file_location('current_versions', SCRIPT)
cv = importlib.util.module_from_spec(spec)
spec.loader.exec_module(cv)

POM = ('<project xmlns="http://maven.apache.org/POM/4.0.0">%s<version>%s</version></project>')


def fake_repo(root: Path, core_image='uap/core:1.0.0') -> Path:
    deploy = root / 'platform/deploy'
    deploy.mkdir(parents=True)
    (deploy / 'compose.yaml').write_text('{"services":{"core":{"image":"%s"},"db":{"image":"postgres:16"}}}\n' % core_image)
    (deploy / 'compose.extra.yaml').write_text('services:\n  ui:\n    image: grafana/grafana:12.0.2\n  db:\n    image: postgres:16\n')
    (deploy / 'Dockerfile.core').write_text('ARG JRE=21\nFROM maven:3 AS build\nFROM eclipse-temurin:${JRE}-jre\n')
    (deploy / 'Dockerfile.core.dockerignore').write_text('FROM not-a-dockerfile:1\n')
    for name, parent in (('core', '<parent><artifactId>spring-boot-starter-parent</artifactId><version>3.4.6</version></parent>'),
                         ('semantic', '')):
        (root / 'platform' / name).mkdir()
        (root / 'platform' / name / 'pom.xml').write_text(POM % (parent, '1.0.0'))
    (root / 'platform/worker').mkdir()
    (root / 'platform/worker/uv.lock').write_text('version = 1\n\n[[package]]\nname = "temporalio"\nversion = "1.34.0"\n\n'
                                                   '[[package]]\nname = "uap-worker"\nversion = "1.0.0"\n')
    (root / 'platform/studio').mkdir()
    (root / 'platform/studio/package-lock.json').write_text(json.dumps({'packages': {'node_modules/react': {'version': '19.2.0'}}}))
    (root / 'platform/collaboration').mkdir()
    (root / 'platform/collaboration/orchestration.lock.json').write_text(json.dumps({
        'runtimeId': 'deepseek-harness@0.2/uap-v1', 'node': '24.11.1',
        'harness': {'packages': {'@deepseek-ai/dsh-sdk-minimal': '0.2', 'tsx': '4'}},
        'superagent': {'repo': 'org/superagent', 'commit': 'abc', 'adapter': 'superagent-abc'}}))
    (root / 'docs').mkdir()
    (root / 'docs/CURRENT.md').write_text('# t\n\n%s\nold\n%s\n\nafter\n' % (cv.BEGIN, cv.END))
    return root


def test_block_reads_every_pinning_file(tmp_path):
    text = cv.block(fake_repo(tmp_path))
    assert '| `uap/core:1.0.0` | compose.yaml |' in text
    assert '| `postgres:16` | compose.yaml, compose.extra.yaml |' in text  # listed once, every file that uses it
    assert '| `Dockerfile.core` | `eclipse-temurin:21-jre` |' in text     # last FROM, ARG default resolved
    assert 'not-a-dockerfile' not in text
    assert '1.0.0（spring-boot-starter-parent 3.4.6）' in text
    assert 'temporalio 1.34.0' in text and 'fastapi ?' in text           # a missing package shows as ?, not dropped
    assert 'react 19.2.0' in text and 'antd ?' in text
    assert '0.2（运行时 `deepseek-harness@0.2/uap-v1`，Node 24.11.1）' in text
    assert '`org/superagent` 提交 `abc`' in text


def test_write_then_check_and_drift_fails(tmp_path, capsys):
    repo = fake_repo(tmp_path)
    assert cv.main(['--check'], repo=repo) == 1
    assert cv.main(['--write'], repo=repo) == 0
    document = (repo / 'docs/CURRENT.md').read_text()
    assert document.startswith('# t\n') and document.endswith('\nafter\n') and 'old' not in document
    assert cv.main(['--check'], repo=repo) == 0
    (repo / 'platform/deploy/compose.yaml').write_text('{"services":{"core":{"image":"uap/core:1.0.1"}}}\n')
    capsys.readouterr()
    assert cv.main(['--check'], repo=repo) == 1
    assert 'uap/core:1.0.1' in capsys.readouterr().out


def test_missing_markers_are_refused(tmp_path):
    repo = fake_repo(tmp_path)
    (repo / 'docs/CURRENT.md').write_text('# no block\n')
    try:
        cv.main(['--check'], repo=repo)
    except SystemExit as error:
        assert 'markers missing' in str(error)
    else:
        raise AssertionError('expected SystemExit')


def test_repository_document_is_current():
    assert cv.main(['--check']) == 0
