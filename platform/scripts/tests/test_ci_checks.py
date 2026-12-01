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
