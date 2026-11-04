"""Private, verified snapshot after the caller stops all owned data writers.

This tool never starts/stops services. Identity remains an external dependency;
Temporal is backed through SQLite's online backup API without stopping it.
"""
from __future__ import annotations

import argparse
import contextlib
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import sqlite3
import stat
import subprocess

PROJECT = Path(__file__).resolve().parents[2]
RUNTIME = Path(r'D:\CodexRuntime\PRJ-202611-001\platform')
ACTIVE = RUNTIME / 'data/verification/generic-integration-01'
MVP = RUNTIME.parent / 'integration-mvp-20261102'
BACKUPS = RUNTIME / 'backups/private/unification'


def stamp():
    return datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%S%fZ')


def private_directory(path):
    path.mkdir(parents=True, exist_ok=False)
    user = subprocess.check_output(['whoami'], text=True).strip()
    subprocess.run(['icacls', str(path), '/inheritance:r', '/grant:r',
                    user + ':(OI)(CI)F', 'SYSTEM:(OI)(CI)F'],
                   capture_output=True, check=True)


def longpath(path):
    value = str(Path(path).absolute())
    prefix = chr(92) * 2 + '?' + chr(92)
    return prefix + value if os.name == 'nt' and not value.startswith(prefix) else value


def digest(path):
    with open(longpath(path), 'rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()




def snapshot(destination):
    records, skipped = [], []
    roots = {
        'active-generic': ACTIVE,
        'legacy-mvp': MVP,
        'legacy-worker': RUNTIME / 'data/worker',
        'legacy-semantic': RUNTIME / 'data/semantic',
        'runtime-private': RUNTIME / 'runtime/private',
    }

    def copy(source, target, label):
        info = os.stat(longpath(source), follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode) or getattr(info, 'st_file_attributes', 0) & 0x400:
            skipped.append({'source': str(source), 'reason': 'REPARSE_POINT_NOT_FOLLOWED'})
            return
        if stat.S_ISDIR(info.st_mode):
            os.makedirs(longpath(target), exist_ok=True)
            for item in os.scandir(longpath(source)):
                copy(source / item.name, target / item.name, label)
            return
        os.makedirs(longpath(target.parent), exist_ok=True)
        before = digest(source)
        shutil.copy2(longpath(source), longpath(target))
        after, saved = digest(source), digest(target)
        if before != after or before != saved:
            raise RuntimeError('Source changed or backup verification failed: ' + label)
        records.append({'root': label, 'path': str(target.relative_to(destination)),
                        'bytes': info.st_size, 'sha256': saved})

    for label, root in roots.items():
        if not root.is_dir():
            raise RuntimeError('Required backup root missing: ' + label)
        copy(root, destination / label, label)
    for name in ['core.mv.db', 'core.trace.db', 'local-launch.json', 'temporal-execution-worker.json']:
        source = RUNTIME / 'data' / name
        if source.exists():
            copy(source, destination / 'legacy-data' / name, 'legacy-data')
    # Temporal remains running: SQLite's backup API obtains a committed, consistent
    # online snapshot. This does not stop, reset or change its namespace/history.
    source = RUNTIME / 'data/temporal-local-1.9.1/temporal.sqlite'
    if source.exists():
        target = destination / 'shared-dependencies/temporal.sqlite'
        target.parent.mkdir(parents=True)
        with contextlib.closing(sqlite3.connect(source.as_uri() + '?mode=ro', uri=True)) as src:
            with contextlib.closing(sqlite3.connect(target)) as dst:
                src.backup(dst)
                if dst.execute('pragma integrity_check').fetchone()[0] != 'ok':
                    raise RuntimeError('Temporal online snapshot integrity failed')
        records.append({'root': 'shared-dependencies', 'path': str(target.relative_to(destination)),
                        'bytes': target.stat().st_size, 'sha256': digest(target),
                        'consistency': 'SQLITE_ONLINE_BACKUP'})
    return {'roots': {k: str(v) for k, v in roots.items()}, 'files': records,
            'skippedReparsePoints': skipped,
            'identityDatabase': 'UNCHANGED_EXTERNAL_DEPENDENCY_NOT_COPIED_WHILE_RUNNING',
            'temporal': 'SQLITE_ONLINE_BACKUP_SERVER_NOT_STOPPED',
            'ownedDataConsistency': 'OWNED_WRITERS_STOPPED'}




def snapshot_stopped():
    """Final cutover hook: caller stops verified writers; this never restarts them."""
    for port in [18088, 18091, 18092, 15173, 18196]:
        import socket
        try:
            with socket.create_connection(('127.0.0.1', port), timeout=.5):
                raise RuntimeError('Owned data writer/listener still active; stop the old controller before snapshot')
        except OSError:
            pass
    # A queue worker can write without a listener. Verify both controller records.
    for state_path in [ACTIVE / 'processes.json', RUNTIME / 'runtime/unified-stack/processes.json']:
        if state_path.exists():
            data = json.loads(state_path.read_text(encoding='utf-8'))
            for record in data.get('processes', {}).values():
                result = subprocess.run(['tasklist', '/FI', 'PID eq ' + str(int(record['pid'])), '/FO', 'CSV', '/NH'], capture_output=True, text=True)
                if '"' + str(int(record['pid'])) + '"' in result.stdout:
                    raise RuntimeError('Recorded process is still present; no stopped snapshot claimed')
    BACKUPS.mkdir(parents=True, exist_ok=True)
    target = BACKUPS / stamp()
    private_directory(target)
    receipt = {'startedAt': datetime.now(timezone.utc).isoformat(), 'status': 'STARTED',
               'automaticRestart': False, 'mode': 'FINAL_STOPPED_CUTOVER'}
    try:
        manifest = snapshot(target)
        (target / 'snapshot-manifest.json').write_text(json.dumps(manifest, ensure_ascii=False, indent=2), encoding='utf-8')
        receipt.update(status='SNAPSHOT_VERIFIED', fileCount=len(manifest['files']),
                       bytes=sum(item['bytes'] for item in manifest['files']))
    except Exception as exc:
        receipt.update(status='FAILED_SNAPSHOT_NOT_COMPLETE', errorType=type(exc).__name__)
        raise
    finally:
        receipt['finishedAt'] = datetime.now(timezone.utc).isoformat()
        (target / 'maintenance.json').write_text(json.dumps(receipt, indent=2), encoding='utf-8')
    print(json.dumps({'backup': str(target), **receipt}, ensure_ascii=False, indent=2))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('action', choices=['snapshot-stopped'])
    args = parser.parse_args()
    snapshot_stopped()
