"""The CI guards themselves (platform/scripts/ci): line endings kept per file, lint limited to changed Python files."""
import importlib.util
import subprocess
from pathlib import Path

CI = Path(__file__).resolve().parents[1] / 'ci'


def load(name):
    spec = importlib.util.spec_from_file_location('ci_' + name, CI / (name + '.py'))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def git(repo, *args):
    subprocess.run(['git', '-c', 'user.name=t', '-c', 'user.email=t@example.invalid', *args], cwd=repo, check=True, capture_output=True)


def test_line_endings_must_stay_as_they_were(tmp_path, monkeypatch):
    line_endings = load('line_endings')
    git(tmp_path, 'init', '-q')
    (tmp_path / '.gitattributes').write_bytes(b'* -text\n')
    (tmp_path / 'crlf.txt').write_bytes(b'a\r\nb\r\n')
    (tmp_path / 'lf.txt').write_bytes(b'a\nb\n')
    git(tmp_path, 'add', '.')
    git(tmp_path, 'commit', '-q', '-m', 'base')
    (tmp_path / 'crlf.txt').write_bytes(b'a\r\nb\r\nc\n')     # one LF line added to a CRLF file
    (tmp_path / 'lf.txt').write_bytes(b'a\r\nb\r\n')          # converted
    (tmp_path / 'new.txt').write_bytes(b'x\r\ny\r\n')         # new files may use either style
    git(tmp_path, 'add', '.')
    git(tmp_path, 'commit', '-q', '-m', 'change')
    monkeypatch.chdir(tmp_path)
    found = line_endings.problems('HEAD~1', 'HEAD')
    assert found == ['crlf.txt: mixes CRLF and LF line endings (was crlf)', 'lf.txt: line endings changed from lf to crlf']


def test_lint_looks_only_at_changed_python_files(tmp_path, monkeypatch):
    lint = load('lint_changed')
    git(tmp_path, 'init', '-q')
    (tmp_path / 'old.py').write_text('print(undefined_name)\n')  # pre-existing problems are not judged
    git(tmp_path, 'add', '.')
    git(tmp_path, 'commit', '-q', '-m', 'base')
    (tmp_path / 'new.py').write_text('x = 1\n')
    # Found in the first CI run (2026-11-28): LFS-tracked .py files are pointer text without LFS checkout.
    (tmp_path / 'evidence.py').write_text('version https://git-lfs.github.com/spec/v1\noid sha256:' + 'a' * 64 + '\nsize 12\n')
    (tmp_path / 'notes.md').write_text('# notes\n')
    git(tmp_path, 'add', '.')
    git(tmp_path, 'commit', '-q', '-m', 'change')
    monkeypatch.chdir(tmp_path)
    assert lint.changed_python('HEAD~1', 'HEAD') == ['new.py']


SHA = 'a' * 40
DIGEST = 'b' * 64


def test_pinned_actions_accepts_sha_and_digest_pins(tmp_path):
    pinned = load('pinned_actions')
    workflow = tmp_path / 'ok.yml'
    workflow.write_text(
        'jobs:\n'
        '  a:\n'
        '    services:\n'
        f'      postgres:\n        image: postgres:16@sha256:{DIGEST}\n'
        '    steps:\n'
        f'      - uses: actions/checkout@{SHA} # v4.4.0\n'
        '      - uses: ./.github/actions/local\n'
        f'      - uses: docker://alpine:3.20@sha256:{DIGEST}\n'
        '      - run: |\n'
        f'          docker run --rm -v "$PWD:/repo:ro" -e A=1 zricethezav/gitleaks:v8.28.0@sha256:{DIGEST} \\\n'
        '            git /repo\n',
        encoding='utf-8')
    assert pinned.problems(workflow) == []
    assert pinned.main([str(tmp_path)]) == 0


def test_pinned_actions_rejects_tags_missing_comments_and_unparsable_runs(tmp_path):
    pinned = load('pinned_actions')
    workflow = tmp_path / 'bad.yml'
    workflow.write_text(
        'jobs:\n'
        '  a:\n'
        '    container: node:20\n'
        '    services:\n'
        '      postgres:\n        image: postgres:16\n'
        '    steps:\n'
        '      - uses: actions/checkout@v4\n'
        f'      - uses: actions/setup-node@{SHA}\n'
        f'      - uses: actions/setup-java@{SHA[:7]} # v4.9.1\n'
        '      - uses: docker://alpine:3.20\n'
        '      - run: docker run --rm aquasec/trivy:0.63.0 fs /src\n'
        f'      - run: docker run --unknown-option x img@sha256:{DIGEST}\n',
        encoding='utf-8')
    found = pinned.problems(workflow)
    assert len(found) == 8, found
    for fragment in ('container not pinned by digest: node:20', 'image not pinned by digest: postgres:16',
                     'actions/checkout@v4', f'actions/setup-node@{SHA}', 'actions/setup-java@', 'docker://alpine:3.20',
                     'docker run image not pinned by digest: aquasec/trivy:0.63.0', 'cannot find the image'):
        assert any(fragment in problem for problem in found), fragment
    assert pinned.main([str(workflow)]) == 1


def test_repository_workflows_are_pinned():
    pinned = load('pinned_actions')
    workflows = Path(__file__).resolve().parents[3] / '.github' / 'workflows'
    assert pinned.main([str(workflows)]) == 0
