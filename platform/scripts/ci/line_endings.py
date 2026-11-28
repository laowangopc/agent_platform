"""CI guard: a change must keep each existing file's line endings (CRLF or LF).

The repository stores original bytes (`* -text` in .gitattributes) and many SHA256 manifests record them, so silently
converting a CRLF file to LF (or mixing the two) breaks those records. New files may use either style, but not both.

  python platform/scripts/ci/line_endings.py <base-ref> [<head-ref>]
"""
from __future__ import annotations

import subprocess
import sys


def blob(ref: str, path: str) -> bytes | None:
    result = subprocess.run(['git', 'show', f'{ref}:{path}'], capture_output=True)
    return result.stdout if result.returncode == 0 else None


def style(data: bytes) -> str:
    if b'\0' in data[:8000]:
        return 'binary'
    crlf = data.count(b'\r\n')
    lf = data.count(b'\n') - crlf
    if crlf and lf:
        return 'mixed'
    return 'crlf' if crlf else 'lf' if lf else 'none'


def problems(base: str, head: str) -> list[str]:
    changed = subprocess.run(['git', '-c', 'core.quotepath=off', 'diff', '--name-only', '--diff-filter=AM', '-z', base, head],
                             capture_output=True, check=True).stdout.decode('utf-8').split('\0')
    found = []
    for path in filter(None, changed):
        after = blob(head, path)
        if after is None or after.startswith(b'version https://git-lfs.github.com/spec/v1'):
            continue
        before = blob(base, path)
        new, old = style(after), style(before) if before is not None else None
        if new == 'mixed' and old != 'mixed':
            found.append(f'{path}: mixes CRLF and LF line endings' + (f' (was {old})' if old else ''))
        elif old in ('crlf', 'lf') and new in ('crlf', 'lf') and new != old:
            found.append(f'{path}: line endings changed from {old} to {new}')
    return found


def main(argv: list[str]) -> int:
    if not 1 <= len(argv) <= 2:
        print(__doc__, file=sys.stderr)
        return 2
    found = problems(argv[0], argv[1] if len(argv) == 2 else 'HEAD')
    for line in found:
        print('LINE_ENDINGS', line)
    return 1 if found else 0


if __name__ == '__main__':
    sys.exit(main(sys.argv[1:]))
