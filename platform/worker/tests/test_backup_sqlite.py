"""Frozen Worker volume inventory, including crash-retained SkillPlan WAL."""
import importlib.util
from pathlib import Path
import subprocess
import sys
import tarfile

import pytest


def deployment_module():
    path = Path(__file__).resolve().parents[2] / 'scripts' / 'deploy_tool.py'
    spec = importlib.util.spec_from_file_location('uap_deployment_sqlite_check', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def archive_files(root, destination):
    with tarfile.open(destination, 'w:gz') as archive:
        for path in sorted(root.iterdir()):
            archive.add(path, arcname=path.name)


def test_frozen_skill_journal_wal_is_preserved_and_checked_without_mutating_archive(tmp_path):
    module = deployment_module()
    source = tmp_path / 'source'
    source.mkdir()
    database = source / 'skill-plans.sqlite3'
    code = ('import os, sqlite3, sys; db=sqlite3.connect(sys.argv[1]); '
            'db.execute("PRAGMA journal_mode=WAL"); db.execute("PRAGMA wal_autocheckpoint=0"); '
            'db.execute("CREATE TABLE checkpoints(id TEXT PRIMARY KEY, payload TEXT)"); '
            'db.execute("INSERT INTO checkpoints VALUES (?,?)", ("step-1","encrypted-payload")); '
            'db.commit(); os._exit(0)')
    subprocess.run([sys.executable, '-c', code, str(database)], check=True)
    assert database.with_name(database.name + '-wal').is_file()
    bundle = tmp_path / 'worker-data.tgz'
    archive_files(source, bundle)
    before = module.digest(bundle)
    first = module.worker_sqlite_inventory(bundle)
    second = module.worker_sqlite_inventory(bundle)
    assert first == second and before == module.digest(bundle)
    assert first['skillPlanJournal'] == 'present'
    assert first['databases'][0]['integrity'] == 'ok'
    assert any(sidecar['path'].endswith('-wal') for sidecar in first['databases'][0]['sidecars'])


def test_orphan_wal_is_rejected(tmp_path):
    module = deployment_module()
    source = tmp_path / 'source'
    source.mkdir()
    (source / 'skill-plans.sqlite3-wal').write_bytes(b'not-a-complete-family')
    bundle = tmp_path / 'worker-data.tgz'
    archive_files(source, bundle)
    with pytest.raises(RuntimeError, match='orphan SQLite'):
        module.worker_sqlite_inventory(bundle)


def test_live_volume_mount_blocks_backup_before_archival(monkeypatch):
    module = deployment_module()
    monkeypatch.setattr(module, 'run', lambda *args, **kwargs: 'running-container')
    with pytest.raises(RuntimeError, match='still mounted'):
        module.require_quiescent_volumes(['worker-volume'])
