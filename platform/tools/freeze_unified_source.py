"""Deterministically hash the canonical G: source; no product import or execution."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
PROJECT = ROOT.parent
EXCLUDED = {'.git', 'target', 'node_modules', 'dist', '.venv', 'venv', '__pycache__',
            '.pytest_cache', '.playwright-cli', '.mypy_cache', '.ruff_cache', 'coverage'}


def source_state():
    files = []
    for directory, names, filenames in os.walk(ROOT, followlinks=False):
        names[:] = sorted(n for n in names if n.casefold() not in EXCLUDED)
        for path in [Path(directory)] + [Path(directory, n) for n in names]:
            if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
                raise ValueError('Canonical source must not contain links: ' + str(path))
        for name in sorted(filenames):
            path = Path(directory, name)
            folded = name.casefold()
            if folded.endswith(('.pyc', '.tsbuildinfo', '.log', '.partial')):
                continue
            if ((folded.startswith('.env') and folded != '.env.example') or
                    folded.endswith(('.pem', '.key', '.pfx', '.p12', '.p8', '.jks', '.keystore', '.mv.db')) or
                    folded in {'credentials.json', 'secrets.json', 'credential-key.bin', 'controller.json', 'state.sqlite3'}):
                raise ValueError('Private runtime input is outside canonical source: ' + str(path))
            if path.is_symlink() or getattr(path.lstat(), 'st_file_attributes', 0) & 0x400:
                raise ValueError('Canonical source file must not be linked: ' + str(path))
            if not path.resolve(strict=True).is_relative_to(ROOT.resolve(strict=True)):
                raise ValueError('Canonical source escaped its root')
            data = path.read_bytes()
            files.append({'path': path.relative_to(ROOT).as_posix(),
                          'sha256': hashlib.sha256(data).hexdigest(), 'bytes': len(data)})
    files.sort(key=lambda entry: entry['path'])
    digest = hashlib.sha256()
    for entry in files:
        digest.update(entry['path'].encode('utf-8') + b'\0' + entry['sha256'].encode('ascii') + b'\n')
    return {'sourceSha256': digest.hexdigest(), 'fileCount': len(files), 'files': files}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    args = parser.parse_args()
    output = Path(args.output).absolute()
    if not output.resolve().is_relative_to(PROJECT.resolve()):
        raise ValueError('Freeze evidence must remain in this project')
    value = source_state()
    value.update(sourceRoot=str(ROOT), recordedAt=datetime.now(timezone.utc).isoformat(),
                 modulesImported=False, testsExecuted=False, runtimeActivated=False)
    output.parent.mkdir(parents=True, exist_ok=True)
    with output.open('x', encoding='utf-8') as stream:
        json.dump(value, stream, ensure_ascii=False, indent=2)
    print(json.dumps({k: value[k] for k in ['sourceSha256', 'fileCount']}))


if __name__ == '__main__':
    main()
