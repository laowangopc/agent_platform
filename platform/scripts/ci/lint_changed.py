"""CI: lint only the Python files a change adds or modifies, for real errors only (no formatting, no style).

Rules: E9 (syntax errors), F63 (invalid comparisons), F7 (misplaced statements), F82 (undefined names). Existing
files that are not touched are not judged, so the check never forces a mass reformat of CRLF files whose digests are
recorded in manifests.

  python platform/scripts/ci/lint_changed.py <base-ref> [<head-ref>]   (needs ruff on PATH)
"""
from __future__ import annotations

import shutil
import subprocess
import sys

RULES = 'E9,F63,F7,F82'


def changed_python(base: str, head: str) -> list[str]:
    out = subprocess.run(['git', '-c', 'core.quotepath=off', 'diff', '--name-only', '--diff-filter=AM', '-z', base, head, '--', '*.py'],
                         capture_output=True, check=True).stdout.decode('utf-8')
    # LFS-tracked files (legacy/交付) are checked out as pointer text in CI: there is no Python source to judge.
    return [path for path in out.split('\0') if path and not _lfs_pointer(path)]


def _lfs_pointer(path: str) -> bool:
    try:
        with open(path, 'rb') as handle:
            return handle.read(64).startswith(b'version https://git-lfs.github.com/spec/v1')
    except OSError:
        return False


def main(argv: list[str]) -> int:
    if not 1 <= len(argv) <= 2:
        print(__doc__, file=sys.stderr)
        return 2
    files = changed_python(argv[0], argv[1] if len(argv) == 2 else 'HEAD')
    if not files:
        print('No changed Python files.')
        return 0
    ruff = shutil.which('ruff')
    if ruff is None:
        print('ruff is not installed', file=sys.stderr)
        return 2
    return subprocess.run([ruff, 'check', '--no-cache', '--select', RULES, '--output-format', 'concise', *files]).returncode


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
