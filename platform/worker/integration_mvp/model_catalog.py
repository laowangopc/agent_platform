"""Recovery-free, read-only model/vault access for independent execution processes.

This intentionally does not inherit Store's initialization or mutation surface.
SQLite reads its live WAL normally; immutable mode would hide recent API updates.
"""
from __future__ import annotations

from contextlib import contextmanager
import json
import os
from pathlib import Path
import sqlite3
import stat
import threading

from . import postgres_state
from .store import MVPError, Store, _dpapi


def _unlinked(path):
    for candidate in (path, *path.parents):
        if candidate.is_symlink() or getattr(candidate, 'is_junction', lambda: False)():
            raise MVPError('MODEL_CATALOG_UNSAFE', '模型目录不能通过链接访问。', 503)


class ModelCatalog:
    """Only existing metadata and keys may be read; no schema/key/recovery writes."""
    _secret_keys = Store._secret_keys
    _asset = Store._asset
    _credential = Store._credential
    _credential_row = Store._credential_row
    _expiry = Store._expiry
    _decrypt = Store._decrypt
    _redact = Store._redact
    safe = Store.safe
    get_asset = Store.get_asset
    list_assets = Store.list_assets
    get_credential = Store.get_credential
    list_credentials = Store.list_credentials
    close = Store.close
    __enter__ = Store.__enter__
    __exit__ = Store.__exit__

    def __init__(self, root):
        requested = Path(root)
        if not requested.is_absolute():
            raise MVPError('MODEL_CATALOG_UNSAFE', '模型目录必须为明确的绝对路径。', 503)
        _unlinked(requested)
        self.root = requested.resolve(strict=True)
        self._lock = threading.RLock()
        self._known_secrets = set()
        self._closed = True
        self._key = self._existing_key()
        if postgres_state.enabled():
            # Delivery mode: the tenant's existing schema, read in READ ONLY transactions (no table creation/import).
            try:
                self._db = postgres_state.Database(self.root, readonly=True)
            except (LookupError, ValueError, OSError) as exc:
                raise MVPError('MODEL_CATALOG_UNAVAILABLE', '模型目录暂时无法读取。', 503) from exc
            self._closed = False
            return
        database = self.root / 'state.sqlite3'
        _unlinked(database)
        if not stat.S_ISREG(database.stat().st_mode) or database.resolve(strict=True).parent != self.root:
            raise MVPError('MODEL_CATALOG_UNSAFE', '模型目录数据不可用。', 503)
        try:
            self._db = sqlite3.connect(database.as_uri() + '?mode=ro', uri=True,
                timeout=30, check_same_thread=False, isolation_level=None)
            self._db.row_factory = sqlite3.Row
            self._db.execute('PRAGMA query_only=ON')
            self._closed = False
        except sqlite3.Error as exc:
            if hasattr(self, '_db'):
                self._db.close()
            raise MVPError('MODEL_CATALOG_UNAVAILABLE', '模型目录暂时无法读取。', 503) from exc

    def _existing_key(self):
        key_path = self.root / 'private' / 'credential-key.bin'
        _unlinked(key_path)
        try:
            info = key_path.stat()
            if not stat.S_ISREG(info.st_mode) or not 7 < info.st_size <= 4096:
                raise ValueError('Invalid key storage')
            content = key_path.read_bytes()
            if content.startswith(b'DPAPI1:') and os.name == 'nt':
                key = _dpapi(content[7:], False)
            elif content.startswith(b'LOCAL1:') and os.name != 'nt':
                key = content[7:]
            else:
                raise ValueError('Key belongs to a different operating-system identity')
            if len(key) != 32:
                raise ValueError('Invalid key size')
            return key
        except (OSError, ValueError) as exc:
            raise MVPError('SECRET_KEY_UNAVAILABLE', '已有凭据密钥不可读取，未生成或替换密钥。', 503) from exc

    def get_workspace_policy(self, name):
        Store._protocol_identity('workspace_policy', name, 'administrator')
        with self._lock, self._read_errors():
            row = self._db.execute('SELECT data FROM protocol_records WHERE namespace=? AND owner=? AND id=?',
                ('workspace_policy', 'administrator', name)).fetchone()
            return json.loads(row['data']) if row else None

    @staticmethod
    @contextmanager
    def _read_errors():
        try:
            yield
        except postgres_state.database_errors() as exc:
            raise MVPError('MODEL_CATALOG_UNAVAILABLE', '模型目录暂时无法读取。', 503) from exc

    def resolve_credential(self, ref, target, purpose):
        with self._lock, self._read_errors():
            _, secret = Store._resolve_credential_row(self, ref, target, purpose)
            return secret

    def _readonly(self, *args, **kwargs):
        raise MVPError('MODEL_CATALOG_READ_ONLY', '此模型目录只允许读取。', 403)

    put_asset = put_credential = put_workspace_policy = _readonly
    set_asset_status = set_credential_status = _readonly
    create_run = update_run = interrupt_run = _readonly
    event = start_span = finish_span = register_artifact = _readonly
    protocol_put = protocol_delete = _readonly
