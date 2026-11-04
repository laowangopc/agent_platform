"""Verify the imported source baseline without importing or executing product code."""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path, PurePosixPath

PROJECT = Path(__file__).resolve().parents[1]


def verify():
    root = PROJECT / 'platform'
    manifest_path = PROJECT / 'SOURCE-MANIFEST.json'
    manifest = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
    errors, expected = [], set()
    entries = {entry['path']: entry for entry in manifest['files']}
    revision = None
    revision_path = PROJECT / 'SOURCE-REVISION.json'
    if revision_path.exists():
        revision = json.loads(revision_path.read_text(encoding='utf-8'))
        if revision.get('basedOnSourceSha256') != manifest['sourceSha256']:
            errors.append({'reason': 'current revision is not based on the imported source manifest'})
        else:
            changed_paths = set()
            for entry in revision.get('changes', []):
                is_addition = entry.get('operation') == 'add' and entry.get('path') not in entries
                if (entry.get('path') not in entries and not is_addition) or entry['path'] in changed_paths:
                    errors.append({'path': entry.get('path'), 'reason': 'revision must name unique existing source files'})
                    continue
                changed_paths.add(entry['path'])
                entries[entry['path']] = entry
    for entry in entries.values():
        relative = PurePosixPath(entry['path'])
        if relative.is_absolute() or '..' in relative.parts or '\\' in str(relative):
            errors.append({'path': entry['path'], 'reason': 'invalid manifest path'})
            continue
        expected.add(relative.as_posix())
        path = root.joinpath(*relative.parts)
        try:
            if not path.resolve(strict=True).is_relative_to(root.resolve(strict=True)):
                raise ValueError('path escaped source root')
            for component in [path, *path.parents]:
                if component == root.parent:
                    break
                if component.is_symlink() or getattr(component.lstat(), 'st_file_attributes', 0) & 0x400:
                    raise ValueError('linked source input')
            raw = path.read_bytes()
            if len(raw) != entry['bytes'] or hashlib.sha256(raw).hexdigest() != entry['sha256']:
                raise ValueError('size or SHA256 mismatch')
        except (OSError, ValueError) as exc:
            errors.append({'path': entry['path'], 'reason': str(exc)})
    actual = set()
    for directory, names, filenames in os.walk(root, followlinks=False):
        names[:] = sorted(n for n in names if n not in {'.git', '__pycache__', '.pytest_cache', 'node_modules', 'target', 'dist', '.venv'})
        for name in filenames:
            if not name.endswith(('.pyc', '.tsbuildinfo')):
                actual.add((Path(directory) / name).relative_to(root).as_posix())
    for path in sorted(actual - expected):
        errors.append({'path': path, 'reason': 'not listed in imported manifest'})
    aggregate = hashlib.sha256()
    for entry in sorted(manifest['files'], key=lambda item: item['path']):
        aggregate.update(entry['path'].encode('utf-8') + b'\0' + entry['sha256'].encode('ascii') + b'\n')
    if aggregate.hexdigest() != manifest['sourceSha256']:
        errors.append({'reason': 'manifest aggregate digest mismatch'})
    if len(expected) != len(entries):
        errors.append({'reason': 'manifest file count mismatch or duplicate path'})
    current_aggregate = hashlib.sha256()
    for entry in sorted(entries.values(), key=lambda item: item['path']):
        current_aggregate.update(entry['path'].encode('utf-8') + b'\0' + entry['sha256'].encode('ascii') + b'\n')
    return {'recordedAt': datetime.now(timezone.utc).isoformat(), 'status': 'PASS' if not errors else 'FAIL',
            'sourceRoot': str(root), 'gitCommit': manifest['gitCommit'], 'fileCount': len(entries), 'importFileCount': manifest['fileCount'],
            'sourceSha256': current_aggregate.hexdigest(), 'importSourceSha256': manifest['sourceSha256'],
            'revision': revision, 'manifestSha256': hashlib.sha256(manifest_path.read_bytes()).hexdigest(),
            'testsExecuted': False, 'runtimeActivated': False, 'errors': errors}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--runtime-root', type=Path, default=Path('D:/CodexRuntime/yitong-universal-agent-platform'))
    args = parser.parse_args()
    report = verify()
    directory = args.runtime_root / 'evidence'
    directory.mkdir(parents=True, exist_ok=True)
    output = directory / ('source-' + datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ') + '.json')
    output.write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(json.dumps({'status': report['status'], 'fileCount': report['fileCount'], 'report': str(output), 'errors': report['errors']}, ensure_ascii=False))
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    raise SystemExit(main())
