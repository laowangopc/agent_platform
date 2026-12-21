"""Durable, versioned state and evidence for the independent integration MVP."""
from __future__ import annotations

import ctypes
import hashlib
import json
import os
import re
import sqlite3
import subprocess
import threading
import time
import uuid
from contextlib import contextmanager
from datetime import datetime, timezone
from pathlib import Path, PureWindowsPath
from urllib.parse import urlsplit

from Crypto.Cipher import AES

from . import postgres_state

_ACTIVE = {"CREATED", "RUNNING"}


class MVPError(Exception):
    def __init__(self, code: str, message: str, status: int = 422):
        super().__init__(message)
        self.code = code
        self.message = message
        self.status = status


def _now():
    return datetime.now(timezone.utc).isoformat()


def _dump(value):
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), default=str)


def _digest(value):
    return hashlib.sha256(_dump(value).encode("utf-8")).hexdigest()


def _id(prefix):
    return f"{prefix}_{uuid.uuid4().hex}"


def _count_recovered():
    """uap_runs_recovered_unknown_total (ADR 0007); the store also runs without the Worker package installed."""
    try:
        from uap_worker.telemetry import RUNS_RECOVERED
    except ImportError:
        return
    RUNS_RECOVERED.inc()


def _version_arg(value):
    """A stored version number to compare with; text that is not a version matches nothing (on either database)."""
    text = str(value)
    return int(text) if text.isascii() and text.isdigit() and len(text) < 19 else -1


def _identifier(value, name="identifier"):
    value = str(value or "")
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.:@-]{0,199}", value):
        raise MVPError("INVALID_IDENTIFIER", f"{name}格式无效")
    return value


def _long_path(value):
    """Use extended Win32 paths for file I/O without changing SQLite/root identity."""
    path = Path(value)
    if os.name != "nt":
        return path
    text = os.path.abspath(str(path))
    if text.startswith("\\\\?\\"):
        return Path(text)
    if text.startswith("\\\\"):
        return Path("\\\\?\\UNC\\" + text[2:])
    return Path("\\\\?\\" + text)


def _origin(value):
    """Compare complete URLs by exact HTTP origin, including effective port."""
    if not isinstance(value, str) or not value:
        raise MVPError("INVALID_TARGET", "必须配置明确的 HTTP 服务地址")
    try:
        parsed = urlsplit(value)
        if parsed.scheme.lower() not in {"http", "https"} or not parsed.hostname:
            raise ValueError("scheme/host")
        if parsed.username is not None or parsed.password is not None or parsed.fragment:
            raise ValueError("userinfo/fragment")
        port = parsed.port or (443 if parsed.scheme.lower() == "https" else 80)
        host = parsed.hostname.encode("idna").decode("ascii").lower()
        return parsed.scheme.lower(), host, port
    except (ValueError, UnicodeError) as exc:
        raise MVPError("INVALID_TARGET", "服务地址无效或包含不允许的身份信息") from exc


def _private(path):
    try:
        path.chmod(0o700 if path.is_dir() else 0o600)
    except OSError as exc:
        raise MVPError("PRIVATE_STORAGE_FAILED", "无法设置私密存储访问权限", 500) from exc


def _protect_runtime_root(path):
    """Apply access control before any raw imported package or secret is stored."""
    if os.name != "nt":
        _private(path)
        return
    system = Path(os.environ.get("SYSTEMROOT", r"C:\Windows")) / "System32"
    try:
        identity = subprocess.run([str(system / "whoami.exe")], check=True,
                                  capture_output=True, text=True, encoding="utf-8", timeout=15).stdout.strip()
        if not identity or "\n" in identity or "\r" in identity:
            raise ValueError("invalid current identity")
        subprocess.run([str(system / "icacls.exe"), str(path), "/inheritance:r",
                        "/grant:r", f"{identity}:(OI)(CI)F", "*S-1-5-18:(OI)(CI)F"],
                       check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                       timeout=15)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        raise MVPError("PRIVATE_STORAGE_FAILED", "无法将运行目录限制为当前用户和系统账户访问", 500) from exc


def _dpapi(data, protect):
    """Protect the at-rest AES key for the current Windows user."""
    class Blob(ctypes.Structure):
        _fields_ = [("size", ctypes.c_ulong), ("data", ctypes.POINTER(ctypes.c_ubyte))]
    buffer = ctypes.create_string_buffer(data)
    source = Blob(len(data), ctypes.cast(buffer, ctypes.POINTER(ctypes.c_ubyte)))
    target = Blob()
    crypt32 = ctypes.windll.crypt32
    function = crypt32.CryptProtectData if protect else crypt32.CryptUnprotectData
    # CRYPTPROTECT_UI_FORBIDDEN prevents a service from displaying a prompt.
    if not function(ctypes.byref(source), None, None, None, None, 1, ctypes.byref(target)):
        raise MVPError("SECRET_KEY_UNAVAILABLE", "当前系统用户无法访问凭据加密密钥", 500)
    try:
        return ctypes.string_at(target.data, target.size)
    finally:
        ctypes.windll.kernel32.LocalFree(target.data)


class Store:
    """Each mutation commits before returning; trace write errors are never ignored."""

    REDACTION_VERSION = "capture-v1"
    _secret_keys = {
        "secret", "secrets", "password", "passwd", "passphrase", "authorization",
        "proxyauthorization", "cookie", "setcookie", "apikey", "accesskey",
        "token", "accesstoken", "refreshtoken", "idtoken", "bearertoken",
        "builtintoken", "clientsecret", "privatekey", "secretvalue", "credentialvalue",
        "bankacceptancetoken", "openaiapikey", "xapikey", "xauthtoken",
    }
    _run_fields = {
        "status", "technicalResult", "businessConclusion", "artifactDelivery",
        "traceCompleteness", "startedAt", "endedAt", "durationMs", "result", "error",
        "summary", "failureStage", "changedFactors", "comparisonGaps", "inputDigest",
        "replayEvidence", "redaction", "completedAt", "limits", "output",
        "externalCorrelation", "deliveryStatus", "diagnosis", "traceGaps",
        "clientRequestId", "businessSystemId", "environment", "businessNo",
        "currentStage", "actualBindings", "verificationLayers", "reasoningVisibility",
        "replayOf", "replayScope", "completion", "resourceUsage", "cancellation",
    }

    def __init__(self, root: Path):
        requested = Path(root).expanduser()
        if not requested.is_absolute():
            raise MVPError("RUNTIME_ROOT_REQUIRED", "运行根目录必须为显式绝对路径")
        requested.mkdir(parents=True, exist_ok=True)
        self.root = requested.resolve(strict=True)
        _protect_runtime_root(self.root)
        self._lock = threading.RLock()
        self._known_secrets = set()
        self._span_clocks = {}
        for name in ("runs", "assets", "exports", "private"):
            location = self.root / name
            location.mkdir(exist_ok=True)
            if location.resolve(strict=True).parent != self.root:
                raise MVPError("UNSAFE_RUNTIME_ROOT", "运行目录不能链接到受控根之外")
            _private(location)
        self._key = self._load_key()
        self._tx_depth = 0
        self._pg = postgres_state.enabled()
        if self._pg:
            self._open_postgres()
            return
        self._db = sqlite3.connect(str(self.root / "state.sqlite3"), timeout=30, check_same_thread=False)
        self._closed = False
        self._db.row_factory = sqlite3.Row
        self._db.execute("PRAGMA journal_mode=WAL")
        self._db.execute("PRAGMA synchronous=FULL")
        self._db.execute("PRAGMA foreign_keys=ON")
        self._db.executescript("""
            CREATE TABLE IF NOT EXISTS assets (
                kind TEXT NOT NULL, id TEXT NOT NULL, version INTEGER NOT NULL,
                config TEXT NOT NULL, digest TEXT NOT NULL, created_at TEXT NOT NULL,
                status TEXT NOT NULL, PRIMARY KEY(kind,id,version));
            CREATE TABLE IF NOT EXISTS credentials (
                id TEXT NOT NULL, version INTEGER NOT NULL, metadata TEXT NOT NULL,
                nonce BLOB NOT NULL, ciphertext BLOB NOT NULL, tag BLOB NOT NULL,
                status TEXT NOT NULL, created_at TEXT NOT NULL,
                PRIMARY KEY(id,version));
            CREATE TABLE IF NOT EXISTS runs (id TEXT PRIMARY KEY, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS spans (
                id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id), data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS events (
                run_id TEXT NOT NULL REFERENCES runs(id), seq INTEGER NOT NULL,
                data TEXT NOT NULL, PRIMARY KEY(run_id,seq));
            CREATE TABLE IF NOT EXISTS artifacts (
                id TEXT PRIMARY KEY, run_id TEXT NOT NULL REFERENCES runs(id),
                path TEXT NOT NULL UNIQUE, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS audit (
                id INTEGER PRIMARY KEY AUTOINCREMENT, created_at TEXT NOT NULL,
                action TEXT NOT NULL, data TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS protocol_records (
                namespace TEXT NOT NULL, owner TEXT NOT NULL, id TEXT NOT NULL,
                data TEXT NOT NULL, updated_at TEXT NOT NULL,
                PRIMARY KEY(namespace,owner,id));
            CREATE TABLE IF NOT EXISTS resource_counters (
                run_id TEXT PRIMARY KEY REFERENCES runs(id), event_count INTEGER NOT NULL,
                event_bytes INTEGER NOT NULL, artifact_count INTEGER NOT NULL, artifact_bytes INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS maintenance_counters (
                run_id TEXT PRIMARY KEY REFERENCES runs(id), record_count INTEGER NOT NULL, record_bytes INTEGER NOT NULL);
            CREATE TABLE IF NOT EXISTS open_conversations (
                id TEXT PRIMARY KEY, owner TEXT NOT NULL, agent TEXT NOT NULL,
                created_at TEXT NOT NULL);
            CREATE TABLE IF NOT EXISTS open_conversation_turns (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                conversation_id TEXT NOT NULL REFERENCES open_conversations(id),
                run_id TEXT NOT NULL UNIQUE REFERENCES runs(id),
                question TEXT NOT NULL, answer TEXT NOT NULL, created_at TEXT NOT NULL);
            CREATE INDEX IF NOT EXISTS open_turns_by_conversation
                ON open_conversation_turns(conversation_id,id);
            CREATE TABLE IF NOT EXISTS public_reports (
                file TEXT PRIMARY KEY, artifact_id TEXT NOT NULL UNIQUE REFERENCES artifacts(id),
                created_at TEXT NOT NULL);
        """)
        for row in self._db.execute("SELECT * FROM credentials").fetchall():
            self._known_secrets.add(self._decrypt(row))
        self._recover()

    def _open_postgres(self):
        """Delivery mode: this tenant's schema on the Worker PostgreSQL (see postgres_state)."""
        try:
            self._db = postgres_state.Database(self.root)
            self._owner = _id("worker")  # this Store's lease identity; a restarted process gets a new one
            self._lease_seconds = postgres_state.lease_seconds()
            self._secrets_checked, self._secret_count = 0.0, -1
            self._closed = False
            with self._transaction():
                pass  # creates the schema and tables, imports the tenant's SQLite rows once
            self._refresh_secrets(force=True)
            self._recover()
        except MVPError:
            raise
        except (LookupError, ValueError, OSError) as exc:
            raise MVPError("PERSISTENCE_FAILED", "工作台记录库不可用", 500) from exc
        self._heartbeat_stop = threading.Event()
        if self._lease_seconds > 0:
            self._heartbeat_thread = threading.Thread(target=self._heartbeat, name="workbench-run-lease", daemon=True)
            self._heartbeat_thread.start()

    def _refresh_secrets(self, force=False):
        """Another Worker may have saved a credential: reload the redaction set when the credential count changes."""
        if not getattr(self, "_pg", False):
            return
        now = time.monotonic()
        if not force and now - self._secrets_checked < 2:
            return
        self._secrets_checked = now
        count = self._db.execute("SELECT count(*) FROM credentials").fetchone()[0]
        if count != self._secret_count:
            for row in self._db.execute("SELECT * FROM credentials").fetchall():
                self._known_secrets.add(self._decrypt(row))
            self._secret_count = count

    def _heartbeat(self):
        """Keep this Store's runs leased; take over (mark UNKNOWN) runs whose owner stopped renewing."""
        interval = max(1.0, self._lease_seconds / 3)
        while not self._heartbeat_stop.wait(interval):
            try:
                with self._transaction() as db:
                    db.execute("UPDATE runs SET lease_until=? WHERE owner_instance=?",
                               (db.now() + self._lease_seconds, self._owner))
                self._recover()
            except Exception:  # noqa: BLE001 - the next beat retries; a failed beat only shortens the lease
                import logging
                logging.getLogger(__name__).warning("workbench run lease renewal failed", exc_info=True)

    def _lease(self, db, run_id):
        """PostgreSQL: this Store owns the run while it has live work, unless a live owner already holds it."""
        if self._pg:
            now = db.now()
            db.execute("UPDATE runs SET owner_instance=?,lease_until=? WHERE id=? AND "
                       "(owner_instance IS NULL OR owner_instance=? OR lease_until IS NULL OR lease_until<?)",
                       (self._owner, now + self._lease_seconds, run_id, self._owner, now))

    def _settle(self, db, run):
        """PostgreSQL: release the lease once the run has ended and no call node is still open."""
        if not self._pg or run["status"] in _ACTIVE:
            return
        for row in db.execute("SELECT data FROM spans WHERE run_id=?", (run["runId"],)).fetchall():
            if json.loads(row["data"])["status"] == "STARTED":
                return
        db.execute("UPDATE runs SET owner_instance=NULL,lease_until=NULL,cancel_requested_at=NULL WHERE id=?",
                   (run["runId"],))

    def request_cancel(self, run_id):
        """PostgreSQL: record a cancel request for a run that another live Worker executes (it polls for it, see
        `cancel_requests`). False when no live owner other than this process holds the run."""
        if not self._pg:
            return False
        with self._transaction() as db:
            run = self._run(db, run_id)
            if run["status"] not in _ACTIVE:
                return False
            now = db.now()
            row = db.execute("UPDATE runs SET cancel_requested_at=COALESCE(cancel_requested_at,?) WHERE id=? AND "
                             "owner_instance IS NOT NULL AND owner_instance<>? AND lease_until>=? RETURNING id",
                             (now, run_id, self._owner, now)).fetchone()
        return row is not None

    def cancel_requests(self):
        """PostgreSQL: runs this process owns that another Worker has asked to cancel."""
        if not self._pg:
            return []
        rows = self._db.execute("SELECT id FROM runs WHERE owner_instance=? AND cancel_requested_at IS NOT NULL "
                                "ORDER BY row_order", (self._owner,)).fetchall()
        return [row["id"] for row in rows]

    def _load_key(self):
        path = self.root / "private" / "credential-key.bin"
        if path.exists():
            if path.is_symlink() or path.resolve().parent != (self.root / "private").resolve():
                raise MVPError("SECRET_KEY_UNAVAILABLE", "凭据密钥存储位置无效", 500)
            content = path.read_bytes()
            if content.startswith(b"DPAPI1:") and os.name == "nt":
                key = _dpapi(content[7:], False)
            elif content.startswith(b"LOCAL1:") and os.name != "nt":
                key = content[7:]
            else:
                raise MVPError("SECRET_KEY_UNAVAILABLE", "凭据密钥不能由当前系统用户读取", 500)
            if len(key) != 32:
                raise MVPError("SECRET_KEY_UNAVAILABLE", "凭据密钥完整性校验失败", 500)
            return key
        key = os.urandom(32)
        content = b"DPAPI1:" + _dpapi(key, True) if os.name == "nt" else b"LOCAL1:" + key
        try:
            with path.open("xb") as handle:
                handle.write(content)
                handle.flush()
                os.fsync(handle.fileno())
        except FileExistsError:
            return self._load_key()
        _private(path)
        return key

    @contextmanager
    def _transaction(self):
        """One write transaction; a nested call joins the outer one. PostgreSQL also serializes the tenant's
        writers across Worker processes (advisory lock), as the single SQLite file did."""
        with self._lock:
            if self._pg:
                try:
                    with self._db.transaction():
                        yield self._db
                except postgres_state.database_errors() as exc:
                    raise MVPError("PERSISTENCE_FAILED", "记录未能保存，执行已停止", 500) from exc
                return
            if self._tx_depth:
                yield self._db
                return
            self._tx_depth = 1
            try:
                self._db.execute("BEGIN IMMEDIATE")
                yield self._db
                self._db.commit()
            except sqlite3.Error as exc:
                self._db.rollback()
                raise MVPError("PERSISTENCE_FAILED", "记录未能保存，执行已停止", 500) from exc
            except BaseException:
                self._db.rollback()
                raise
            finally:
                self._tx_depth = 0

    def close(self):
        stop = getattr(self, "_heartbeat_stop", None)
        if stop is not None:
            stop.set()
            thread = getattr(self, "_heartbeat_thread", None)
            if thread is not None and thread is not threading.current_thread():
                thread.join(timeout=5)
        with self._lock:
            if not self._closed:
                self._db.close()
                self._closed = True

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        self.close()
        return False

    def _redact(self, value, location="$"):
        changed = []
        if isinstance(value, dict):
            result = {}
            for key, item in value.items():
                label = str(key)
                normalized = re.sub(r"[^a-z0-9]", "", label.lower())
                path = f"{location}.{label}"
                is_secret = normalized in self._secret_keys or normalized.endswith(
                    ("apikey", "authtoken", "accesstoken", "refreshtoken", "password", "clientsecret"))
                if is_secret and item is not None:
                    result[label] = "[REDACTED]"
                    changed.append(path)
                else:
                    result[label], updates = self._redact(item, path)
                    changed.extend(updates)
            return result, changed
        if isinstance(value, (list, tuple, set)):
            result = []
            for index, item in enumerate(value):
                clean, updates = self._redact(item, f"{location}[{index}]")
                result.append(clean)
                changed.extend(updates)
            return result, changed
        if isinstance(value, bytes):
            value = value.decode("utf-8", errors="replace")
        if isinstance(value, (Path, datetime)):
            value = str(value)
        if isinstance(value, str):
            original = value
            for secret in sorted(self._known_secrets, key=len, reverse=True):
                if secret and (len(secret) >= 4 or value == secret):
                    value = value.replace(secret, "[REDACTED]")
            # Covers observed headers and token-bearing URLs without retaining them.
            value = re.sub(r"(?i)\bBearer\s+[A-Za-z0-9._~+/\-=]+", "Bearer [REDACTED]", value)
            value = re.sub(
                r"(?i)([?&](?:token|api[_-]?key|access[_-]?token|secret|password)=)[^&#\s]*",
                r"\1[REDACTED]", value)
            value = re.sub(
                r"""(?i)(\b(?:BUILTIN_TOKEN|API_KEY|ACCESS_TOKEN|CLIENT_SECRET|PASSWORD)\s*=\s*)["'][^"'\r\n]*["']""",
                r'\1"[REDACTED]"', value)
            if value != original:
                changed.append(location)
            return value, changed
        return value, changed

    def safe(self, value):
        with self._lock:
            self._refresh_secrets()
            return self._redact(value)[0]

    def register_secret(self, secret):
        """Remember an inspected embedded literal for capture redaction; never persist it."""
        if not isinstance(secret, str) or not secret:
            return
        with self._lock:
            self._known_secrets.add(secret)

    def protocol_get(self, namespace, record_id, owner):
        self._protocol_identity(namespace, record_id, owner)
        with self._lock:
            row = self._db.execute('SELECT data FROM protocol_records WHERE namespace=? AND owner=? AND id=?',
                                   (namespace, owner, record_id)).fetchone()
            return json.loads(row['data']) if row else None

    @staticmethod
    def _protocol_identity(namespace, record_id, owner):
        if namespace not in {'mcp_session', 'a2a_task', 'mcp', 'a2a', 'workspace_policy','plugin_request','harness_dispatch','harness_model','harness_tool'} or any(
                not isinstance(value, str) or not value or len(value) > 512 for value in (record_id, owner)):
            raise MVPError('PROTOCOL_RECORD_INVALID', '协议会话标识不正确', 400)

    def protocol_put(self, namespace, record_id, owner, data):
        self._protocol_identity(namespace, record_id, owner)
        if not isinstance(data, dict):
            raise MVPError('PROTOCOL_RECORD_INVALID', '协议记录须为对象', 400)
        clean = self.safe(data)
        serialized = _dump(clean)
        if len(serialized.encode('utf-8')) > 2 * 1024 * 1024:
            raise MVPError('PROTOCOL_RECORD_TOO_LARGE', '协议会话内容过大，请新建会话', 413)
        with self._transaction() as db:
            db.execute('INSERT INTO protocol_records VALUES (?,?,?,?,?) ON CONFLICT(namespace,owner,id) '
                       'DO UPDATE SET data=excluded.data,updated_at=excluded.updated_at',
                       (namespace, owner, record_id, serialized, _now()))
        return clean

    def protocol_delete(self, namespace, record_id, owner):
        self._protocol_identity(namespace, record_id, owner)
        with self._transaction() as db:
            result = db.execute('DELETE FROM protocol_records WHERE namespace=? AND owner=? AND id=?',
                                (namespace, owner, record_id))
            return result.rowcount > 0

    def get_protocol_record(self, protocol, owner, key):
        return self.protocol_get(protocol, key, owner)

    def put_protocol_record(self, protocol, owner, key, data):
        return self.protocol_put(protocol, key, owner, data)

    def get_workspace_policy(self, name):
        return self.protocol_get('workspace_policy', name, 'administrator')

    def put_workspace_policy(self, name, value):
        self._protocol_identity('workspace_policy', name, 'administrator')
        if not isinstance(value, dict):
            raise MVPError('POLICY_INVALID', '策略须为对象', 400)
        result = self.safe(value)
        serialized = _dump(result)
        if len(serialized.encode('utf-8')) > 128 * 1024:
            raise MVPError('POLICY_INVALID', '策略内容过大，请简化配置', 400)
        with self._transaction() as db:
            db.execute('INSERT INTO protocol_records VALUES (?,?,?,?,?) ON CONFLICT(namespace,owner,id) '
                       'DO UPDATE SET data=excluded.data,updated_at=excluded.updated_at',
                       ('workspace_policy', 'administrator', name, serialized, _now()))
            self._audit(db, 'workspace.policy.updated', {'name':name, 'policy':result})
        return result

    def interrupt_run(self, run_id, *, canceled=False, message='运行中断，结果尚未确认'):
        """Persist interrupted nodes after the owning task has completed cleanup."""
        with self._transaction() as db:
            run = self._run(db, run_id)
            if run['status'] not in {'CREATED', 'RUNNING'}:
                return run
            error = {'code': 'RUN_CANCELED' if canceled else 'PROCESS_INTERRUPTED', 'message': message}
            for row in db.execute('SELECT id,data FROM spans WHERE run_id=?', (run_id,)).fetchall():
                span = json.loads(row['data'])
                if span['status'] != 'STARTED':
                    continue
                span.update(status='INCOMPLETE', endedAt=_now(), error=error)
                db.execute('UPDATE spans SET data=? WHERE id=?', (_dump(span), row['id']))
                self._append_event(db, run, span['stage'], 'INCOMPLETE', span, row['id'],
                                   span.get('parentSpanId'), span.get('callId'), span.get('callerType', 'platform'))
            run.update(status='CANCELED' if canceled else 'UNKNOWN', endedAt=_now(),
                       technicalResult='CANCELED' if canceled else 'UNKNOWN', traceCompleteness='INCOMPLETE',
                       error=error, cancellation={'requested': canceled, 'cleanupCompleted': canceled,
                                                  'confirmedAt': _now() if canceled else None})
            self._save_run(db, run)
            self._append_event(db, run, 'run', 'UPDATED', {'fields': {'status': run['status'], 'error': error},
                                                         'sourceType': 'platform-observed'})
            self._settle(db, run)
            return run

    def _capture(self, value):
        with self._lock:
            self._refresh_secrets()
        clean, changed = self._redact(value)
        return clean, {"version": self.REDACTION_VERSION, "changedFields": changed,
                       "hasRedactions": bool(changed), "truncated": False}

    def _audit(self, db, action, data):
        db.execute("INSERT INTO audit(created_at,action,data) VALUES (?,?,?)",
                   (_now(), action, _dump(self.safe(data))))

    def get_or_create_conversation(self, owner: str, agent: str, conversation_id=None) -> dict:
        """Reuse only an exact owner/agent match; supplied foreign IDs are never echoed."""
        if not isinstance(owner, str) or not owner or not isinstance(agent, str) or not agent:
            raise MVPError("INVALID_CONVERSATION", "会话归属和智能体不能为空")
        with self._transaction() as db:
            row = None
            if isinstance(conversation_id, str) and conversation_id:
                row = db.execute(
                    "SELECT id,owner,agent FROM open_conversations WHERE id=? AND owner=? AND agent=?",
                    (conversation_id, owner, agent)).fetchone()
            if row is None:
                conversation_id = _id("conversation")
                db.execute("INSERT INTO open_conversations VALUES (?,?,?,?)",
                           (conversation_id, owner, agent, _now()))
                return {"conversationId": conversation_id, "owner": owner, "agent": agent}
            return {"conversationId": row["id"], "owner": row["owner"], "agent": row["agent"]}

    def channel_conversation(self, conversation_id, owner):
        """An existing conversation of exactly this owner, or None; never creates one."""
        if not isinstance(conversation_id, str) or not conversation_id or not isinstance(owner, str) or not owner:
            return None
        with self._lock:
            row = self._db.execute("SELECT id,owner,agent FROM open_conversations WHERE id=? AND owner=?",
                                   (conversation_id, owner)).fetchone()
        return None if row is None else {"conversationId": row["id"], "owner": row["owner"], "agent": row["agent"]}

    def conversation_history(self, conversation_id, owner, agent, limit=8) -> list:
        """Return complete pairs in completion order, never a partial user/assistant pair."""
        try:
            count = max(0, min(int(limit), 2**31-1))
        except (TypeError, ValueError, OverflowError) as exc:
            raise MVPError("INVALID_HISTORY_LIMIT", "历史问答数量必须为整数") from exc
        if not count or not isinstance(conversation_id, str):
            return []
        with self._lock:
            row = self._db.execute(
                "SELECT id FROM open_conversations WHERE id=? AND owner=? AND agent=?",
                (conversation_id, owner, agent)).fetchone()
            if row is None:
                return []
            rows = self._db.execute(
                "SELECT question,answer FROM open_conversation_turns "
                "WHERE conversation_id=? ORDER BY id DESC LIMIT ?",
                (conversation_id, count)).fetchall()
            return [message for turn in reversed(rows) for message in (
                {"role": "user", "content": turn["question"]},
                {"role": "assistant", "content": turn["answer"]})]

    def complete_conversation(self, conversation_id, owner, agent, run_id, question, answer) -> None:
        """Commit one successful exchange atomically; a run can contribute at most once."""
        if not isinstance(conversation_id, str) or not isinstance(run_id, str):
            raise MVPError("NOT_FOUND", "记录不存在", 404)
        with self._transaction() as db:
            conversation = db.execute(
                "SELECT id FROM open_conversations WHERE id=? AND owner=? AND agent=?",
                (conversation_id, owner, agent)).fetchone()
            row = db.execute("SELECT data FROM runs WHERE id=?", (run_id,)).fetchone()
            if conversation is None or row is None:
                raise MVPError("NOT_FOUND", "记录不存在", 404)
            run = json.loads(row["data"])
            request = run.get("request", {})
            bound_agent = run.get("binding", {}).get("agent", {})
            bound_agent = bound_agent.get("id") if isinstance(bound_agent, dict) else None
            actual_agent = bound_agent or request.get("agent")
            if run.get("owner") != owner or actual_agent != agent or (
                    request.get("agent") and request["agent"] != agent) or (
                    request.get("conversationId") and request["conversationId"] != conversation_id):
                raise MVPError("NOT_FOUND", "记录不存在", 404)
            if run.get("status") != "SUCCEEDED" or not all(
                    isinstance(value, str) and value.strip() for value in (question, answer)):
                return
            # The terminal run status is immutable; only successful, nonempty pairs enter this table.
            question, answer = self.safe(question), self.safe(answer)
            db.execute("INSERT INTO open_conversation_turns "
                       "(conversation_id,run_id,question,answer,created_at) VALUES (?,?,?,?,?) ON CONFLICT DO NOTHING",
                       (conversation_id, run_id, question, answer, _now()))

    def add_open_audit(self, data: dict) -> None:
        if not isinstance(data, dict):
            raise MVPError("INVALID_OPEN_AUDIT", "调用审计必须是对象")
        with self._transaction() as db:
            clean = self.safe(data)
            clean.pop("createdAt", None)
            if "statusCode" not in clean and "httpStatus" in clean:
                clean["statusCode"] = clean["httpStatus"]
            self._audit(db, "open.api", clean)

    def list_open_audit(self, limit=200) -> list:
        """One row per call for the UI; the underlying STARTED/FINAL evidence is append-only."""
        try:
            count = max(0, min(int(limit), 2**31-1))
        except (TypeError, ValueError, OverflowError) as exc:
            raise MVPError("INVALID_AUDIT_LIMIT", "审计数量必须为整数") from exc
        if not count:
            return []
        with self._lock:
            calls = {}
            for row in self._db.execute(
                    "SELECT id,created_at,data FROM audit WHERE action='open.api' ORDER BY id DESC"):
                data = json.loads(row["data"])
                audit_id = data.get("auditId")
                key = ("call", _dump(audit_id)) if audit_id is not None and audit_id != "" else ("row", row["id"])
                final = str(data.get("phase", "")).upper() == "FINAL"
                if key not in calls:
                    if len(calls) >= count:
                        continue
                    calls[key] = ({**data, "createdAt": row["created_at"]}, final)
                elif final and not calls[key][1]:
                    calls[key] = ({**data, "createdAt": row["created_at"]}, True)
                if len(calls) == count and all(item[1] for item in calls.values()):
                    break
            return [item[0] for item in calls.values()]

    def _asset(self, row):
        return {"kind": row["kind"], "id": row["id"], "version": str(row["version"]),
                "config": json.loads(row["config"]), "digest": row["digest"],
                "createdAt": row["created_at"], "status": row["status"]}

    def put_asset(self, kind, asset_id, config: dict):
        kind, asset_id = _identifier(kind, "kind"), _identifier(asset_id, "assetId")
        if not isinstance(config, dict):
            raise MVPError("INVALID_ASSET", "资产配置必须是对象")
        clean, redaction = self._capture(config)
        # Any inline credential must be migrated to protected storage, never used masked.
        if redaction["hasRedactions"]:
            raise MVPError("INLINE_SECRET_FORBIDDEN", "请先保存凭据，再在资产配置中引用凭据编号")
        with self._transaction() as db:
            version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM assets WHERE kind=? AND id=?",
                                 (kind, asset_id)).fetchone()[0]
            timestamp = _now()
            status = str(clean.get("status", "DRAFT")).upper()
            db.execute("INSERT INTO assets VALUES (?,?,?,?,?,?,?)",
                       (kind, asset_id, version, _dump(clean), _digest(clean), timestamp, status))
            self._audit(db, "asset.created", {"kind": kind, "id": asset_id, "version": str(version),
                                           "digest": _digest(clean)})
        return self.get_asset(kind, asset_id, str(version))

    def get_asset(self, kind, id, version=None):
        with self._lock:
            if version is None:
                row = self._db.execute("SELECT * FROM assets WHERE kind=? AND id=? ORDER BY version DESC LIMIT 1",
                                       (kind, id)).fetchone()
            else:
                row = self._db.execute("SELECT * FROM assets WHERE kind=? AND id=? AND version=?",
                                       (kind, id, _version_arg(version))).fetchone()
            if row is None:
                raise MVPError("ASSET_NOT_FOUND", "指定资产版本不存在", 404)
            return self._asset(row)

    def list_assets(self, kind):
        with self._lock:
            return [self._asset(row) for row in self._db.execute(
                "SELECT * FROM assets WHERE kind=? ORDER BY id,version DESC", (kind,)).fetchall()]

    def asset_page_candidates(self, kinds, before=None, limit=50, latest=True):
        """A bounded SQLite keyset read; legacy list contracts remain available."""
        kinds=tuple(kinds)
        if not kinds or len(kinds)>16 or type(limit) is not int or not 1<=limit<=100:
            raise MVPError('INVALID_ASSET_PAGE','资源分页参数无效',400)
        sql='SELECT rowid AS page_row,* FROM assets a WHERE kind IN ('+','.join('?' for _ in kinds)+')'
        args=list(kinds)
        if before is not None:
            sql+=' AND rowid<?';args.append(int(before))
        if latest:
            sql+=' AND NOT EXISTS (SELECT 1 FROM assets newer WHERE newer.kind=a.kind AND newer.id=a.id AND newer.version>a.version)'
        sql+=' ORDER BY rowid DESC LIMIT ?';args.append(limit)
        with self._lock:
            return [(row['page_row'],self._asset(row)) for row in self._db.execute(sql,args).fetchall()]

    def set_asset_status(self, kind, id, version, status):
        status = str(status).upper()
        if status not in {"DRAFT", "AVAILABLE", "ACTIVE", "ENABLED", "DISABLED", "INACTIVE", "ARCHIVED"}:
            raise MVPError("INVALID_STATUS", "不支持此资产状态")
        with self._transaction() as db:
            row = db.execute("SELECT status FROM assets WHERE kind=? AND id=? AND version=?",
                             (kind, id, _version_arg(version))).fetchone()
            if row is None:
                raise MVPError("ASSET_NOT_FOUND", "指定资产版本不存在", 404)
            db.execute("UPDATE assets SET status=? WHERE kind=? AND id=? AND version=?",
                       (status, kind, id, _version_arg(version)))
            self._audit(db, "asset.status", {"kind": kind, "id": id, "version": str(version),
                                          "before": row["status"], "after": status})
        return self.get_asset(kind, id, version)

    def _decrypt(self, row):
        try:
            cipher = AES.new(self._key, AES.MODE_GCM, nonce=bytes(row["nonce"]))
            cipher.update(f'{row["id"]}:{row["version"]}'.encode())
            return cipher.decrypt_and_verify(bytes(row["ciphertext"]), bytes(row["tag"])).decode("utf-8")
        except (ValueError, UnicodeDecodeError) as exc:
            raise MVPError("SECRET_INTEGRITY_FAILED", "凭据完整性校验失败", 500) from exc

    def _credential(self, row):
        result = json.loads(row["metadata"])
        result.update({"id": row["id"], "credentialId": row["id"], "version": str(row["version"]),
                       "status": row["status"], "createdAt": row["created_at"],
                       "maskedValue": "••••••••",
                       "secretStorageRef": f'credential:{row["id"]}:{row["version"]}'})
        return result

    def put_credential(self, credential_id, metadata: dict, secret: str):
        credential_id = _identifier(credential_id, "credentialId")
        if not isinstance(metadata, dict) or not isinstance(secret, str) or not secret.strip():
            raise MVPError("INVALID_CREDENTIAL", "凭据元信息和秘密值不能为空")
        purpose = metadata.get("purpose")
        if purpose not in {"business", "model", "platform", "proxy"}:
            raise MVPError("INVALID_PURPOSE", "凭据用途须为 business、model、platform 或独立 proxy 认证")
        targets = metadata.get("allowedTarget")
        targets = targets if isinstance(targets, list) else [targets]
        if not targets:
            raise MVPError("INVALID_TARGET", "凭据必须绑定获准服务地址")
        for target in targets:
            _origin(target)
        clean = self.safe(metadata)
        for key in ("secretStorageRef", "maskedValue", "version", "id", "credentialId"):
            clean.pop(key, None)
        clean["expiryKnown"] = bool(clean.get("expiryKnown", False))
        if clean["expiryKnown"]:
            self._expiry(clean.get("expiresAt"))
        with self._transaction() as db:
            version = db.execute("SELECT COALESCE(MAX(version),0)+1 FROM credentials WHERE id=?",
                                 (credential_id,)).fetchone()[0]
            cipher = AES.new(self._key, AES.MODE_GCM)
            cipher.update(f"{credential_id}:{version}".encode())
            ciphertext, tag = cipher.encrypt_and_digest(secret.encode("utf-8"))
            status = str(clean.pop("status", "CONFIGURED")).upper()
            timestamp = _now()
            clean.update({"updatedAt": timestamp,
                          "supersedes": {"id": credential_id, "version": str(version-1)} if version > 1 else None})
            db.execute("INSERT INTO credentials VALUES (?,?,?,?,?,?,?,?)",
                       (credential_id, version, _dump(clean), cipher.nonce, ciphertext, tag, status, timestamp))
            self._known_secrets.add(secret)
            if self._pg:
                self._secret_count = -1  # re-count on the next redaction
            self._audit(db, "credential.created", {"id": credential_id, "version": str(version),
                                                "purpose": purpose})
        return self.get_credential({"id": credential_id, "version": str(version)})

    def _credential_row(self, ref, require_version=False):
        if not isinstance(ref, dict) or not ref.get("id"):
            raise MVPError("CREDENTIAL_REF_REQUIRED", "必须配置凭据引用")
        if require_version and not ref.get("version"):
            raise MVPError("CREDENTIAL_VERSION_REQUIRED", "运行必须固定凭据版本")
        if ref.get("version") is None:
            row = self._db.execute("SELECT * FROM credentials WHERE id=? ORDER BY version DESC LIMIT 1",
                                   (str(ref["id"]),)).fetchone()
        else:
            row = self._db.execute("SELECT * FROM credentials WHERE id=? AND version=?",
                                   (str(ref["id"]), _version_arg(ref["version"]))).fetchone()
        if row is None:
            raise MVPError("CREDENTIAL_NOT_FOUND", "指定凭据版本不存在", 404)
        return row

    def list_credentials(self):
        with self._lock:
            return [self._credential(row) for row in self._db.execute(
                "SELECT * FROM credentials ORDER BY id,version DESC").fetchall()]

    def get_credential(self, ref):
        with self._lock:
            return self._credential(self._credential_row(ref))

    def _expiry(self, value):
        try:
            parsed = datetime.fromisoformat(str(value).replace("Z", "+00:00"))
            if parsed.tzinfo is None:
                raise ValueError("timezone required")
            return parsed.astimezone(timezone.utc)
        except (TypeError, ValueError) as exc:
            raise MVPError("INVALID_EXPIRY", "已知有效期须包含日期、时间和时区") from exc

    def _resolve_credential_row(self, ref, target: str, purpose: str):
        """Shared validation for the writer and the recovery-free read-only catalog."""
        row = self._credential_row(ref, require_version=True)
        metadata = self._credential(row)
        if row["status"] not in {"CONFIGURED", "ACTIVE", "ENABLED", "AVAILABLE"}:
            raise MVPError("CREDENTIAL_DISABLED", "此凭据版本已停用或不可用", 403)
        if metadata.get("purpose") != purpose:
            raise MVPError("CREDENTIAL_PURPOSE_MISMATCH", "凭据用途不匹配", 403)
        targets = metadata.get("allowedTarget")
        targets = targets if isinstance(targets, list) else [targets]
        if _origin(target) not in {_origin(allowed) for allowed in targets}:
            raise MVPError("CREDENTIAL_TARGET_MISMATCH", "目标服务不在此凭据的授权范围", 403)
        if metadata.get("expiryKnown") and self._expiry(metadata.get("expiresAt")) <= datetime.now(timezone.utc):
            raise MVPError("CREDENTIAL_EXPIRED", "此凭据已超过已知有效期", 403)
        secret = self._decrypt(row)
        self._known_secrets.add(secret)
        return row, secret

    def resolve_credential(self, ref, target: str, purpose: str):
        with self._transaction() as db:
            row, secret = self._resolve_credential_row(ref, target, purpose)
            stored_metadata = json.loads(row["metadata"])
            stored_metadata["lastUsedAt"] = _now()
            db.execute("UPDATE credentials SET metadata=? WHERE id=? AND version=?",
                       (_dump(stored_metadata), row["id"], row["version"]))
            return secret

    def set_credential_status(self, ref, status):
        status = str(status).upper()
        if status not in {"CONFIGURED", "ACTIVE", "ENABLED", "AVAILABLE", "DISABLED",
                          "INACTIVE", "EXPIRED", "REJECTED", "REMOTE_REJECTED", "REVOKED"}:
            raise MVPError("INVALID_STATUS", "不支持此凭据状态")
        with self._transaction() as db:
            row = self._credential_row(ref, require_version=True)
            db.execute("UPDATE credentials SET status=? WHERE id=? AND version=?",
                       (status, row["id"], row["version"]))
            self._audit(db, "credential.status", {"id": row["id"], "version": str(row["version"]),
                                                "before": row["status"], "after": status})
        return self.get_credential(ref)

    def _run(self, db, run_id):
        row = db.execute("SELECT data FROM runs WHERE id=?", (run_id,)).fetchone()
        if row is None:
            raise MVPError("RUN_NOT_FOUND", "运行记录不存在", 404)
        return json.loads(row["data"])

    def _save_run(self, db, run):
        db.execute("UPDATE runs SET data=? WHERE id=?", (_dump(run), run["runId"]))

    def create_run(self, request: dict, binding: dict, owner: str, task_id=None,
                   replay_of=None, mode="live", idempotency=None):
        if mode not in {"live", "isolated", "replay", "debug", "TEST_ONLY", "test"}:
            raise MVPError("INVALID_EXECUTION_MODE", "执行模式无效")
        if not isinstance(request, dict) or not isinstance(binding, dict) or not owner:
            raise MVPError("INVALID_RUN", "请求、固定绑定及运行归属不能为空")
        run_id = _id("run")
        task_id = _identifier(task_id, "taskId") if task_id else _id("task")
        run_dir = self.root / "runs" / run_id
        output = run_dir / "output"
        output.mkdir(parents=True, exist_ok=False)
        _private(run_dir)
        _private(output)
        probe = output / f".write-probe-{uuid.uuid4().hex}"
        try:
            with probe.open("xb") as handle:
                handle.write(b"writable")
                handle.flush()
                os.fsync(handle.fileno())
            probe.unlink()
        except OSError as exc:
            raise MVPError("OUTPUT_NOT_WRITABLE", "本次运行输出目录不可写", 500) from exc
        clean_request, request_redaction = self._capture(request)
        clean_binding, binding_redaction = self._capture(binding)
        run = {"runId": run_id, "taskId": task_id, "status": "CREATED", "owner": str(owner),
               "request": clean_request, "binding": clean_binding, "mode": mode,
               "replayOf": replay_of, "createdAt": _now(), "startedAt": None, "endedAt": None,
               "outputDir": str(output.resolve()), "workDir": str(run_dir.resolve()),
               "outputRoot": str((self.root / "runs").resolve()),
               "resolvedOutputDir": str(output.resolve()), "platformInstanceId": self._instance_id(),
               "traceCompleteness": "COMPLETE", "technicalResult": None,
               "businessConclusion": None, "artifactDelivery": "NOT_GENERATED",
               "inputDigest": _digest(clean_request), "inputDigestObject": "captured-redacted-request",
               "clientRequestId": request.get("clientRequestId"),
               "businessSystemId": request.get("businessSystemId", "unspecified"),
               "environment": request.get("environment", "unspecified"),
               "redaction": {"request": request_redaction, "binding": binding_redaction}}
        with self._transaction() as db:
            if idempotency is not None:
                request_id,request_digest=idempotency
                self._protocol_identity('plugin_request',request_id,str(owner))
                previous=db.execute("SELECT data FROM protocol_records WHERE namespace='plugin_request' AND owner=? AND id=?",(str(owner),request_id)).fetchone()
                if previous:
                    record=json.loads(previous['data'])
                    if record['requestDigest']!=request_digest:raise MVPError('REQUEST_ID_CONFLICT','请求编号已用于不同输入或资产绑定',409)
                    existing=self._run(db,record['runId'])
                    # Only the newly created, still-empty directory belongs to this failed reservation.
                    probe_root=run_dir.resolve();expected_root=(self.root/'runs').resolve()
                    if probe_root.parent==expected_root and not any(output.iterdir()):output.rmdir();run_dir.rmdir()
                    return existing
            if replay_of is not None:
                self._run(db, replay_of)
            db.execute("INSERT INTO runs VALUES (?,?)", (run_id, _dump(run)))
            self._lease(db, run_id)
            if idempotency is not None:
                db.execute("INSERT INTO protocol_records VALUES ('plugin_request',?,?,?,?)",(str(owner),request_id,_dump({'runId':run_id,'requestDigest':request_digest}),_now()))
            self._append_event(db, run, "run", "CREATED", {"mode": mode, "replayOf": replay_of})
        return run

    def _instance_id(self):
        path = self.root / "private" / "instance-id"
        if not path.exists():
            try:
                with path.open("x", encoding="utf-8") as handle:
                    handle.write(_id("platform"))
            except FileExistsError:
                pass
            _private(path)
        return path.read_text(encoding="utf-8").strip()

    def get_run(self, run_id):
        with self._lock:
            return self._run(self._db, run_id)

    def list_runs(self, filters=None):
        filters = filters or {}
        if not isinstance(filters, dict):
            raise MVPError("INVALID_RUN_FILTER", "运行筛选条件必须是对象")
        with self._lock:
            rows = [json.loads(row["data"]) for row in self._db.execute(
                "SELECT data FROM runs ORDER BY rowid DESC").fetchall()]
        result = []
        for run in rows:
            match = True
            for key, value in filters.items():
                if value is None or value == "":
                    continue
                if key in {"q", "query", "businessNo", "requestId", "assetVersion"}:
                    match = str(value).lower() in _dump(run).lower()
                elif key in {"limit", "offset"}:
                    continue
                else:
                    match = run.get(key, run.get("request", {}).get(key)) == value
                if not match:
                    break
            if match:
                result.append(run)
        try:
            offset = max(0, int(filters.get("offset", 0)))
            limit = filters.get("limit")
            return result[offset:offset+max(0, int(limit))] if limit is not None else result[offset:]
        except (TypeError, ValueError) as exc:
            raise MVPError("INVALID_RUN_FILTER", "分页数量必须为整数") from exc

    def update_run(self, run_id, **fields):
        unknown = set(fields) - self._run_fields
        if unknown:
            raise MVPError("IMMUTABLE_RUN_FIELD", "不可修改运行身份、请求、路径或固定绑定")
        clean, redaction = self._capture(fields)
        with self._transaction() as db:
            run = self._run(db, run_id)
            if run["status"] != "CREATED" and set(clean) & {
                    "clientRequestId", "businessSystemId", "environment", "businessNo"}:
                raise MVPError("IMMUTABLE_RUN_FIELD", "运行开始后不能更改业务归属")
            if "replayOf" in clean and clean["replayOf"] != run.get("replayOf"):
                raise MVPError("IMMUTABLE_RUN_FIELD", "不能更改重放来源")
            if "status" in clean:
                target = str(clean["status"]).upper()
                if target not in {"CREATED", "RUNNING", "SUCCEEDED", "PARTIAL", "FAILED", "UNKNOWN", "CANCELED"}:
                    raise MVPError("INVALID_STATUS", "运行状态无效")
                if run["status"] in {"SUCCEEDED", "PARTIAL", "FAILED", "UNKNOWN", "CANCELED"} and target != run["status"]:
                    raise MVPError("RUN_ALREADY_FINISHED", "已结束的运行不能重新执行")
                clean["status"] = target
                if target == "RUNNING" and run.get("startedAt") is None:
                    clean.setdefault("startedAt", _now())
                if target in {"SUCCEEDED", "PARTIAL", "FAILED", "UNKNOWN", "CANCELED"} and run.get("endedAt") is None:
                    clean.setdefault("endedAt", _now())
            if run.get("traceCompleteness") == "INCOMPLETE" and clean.get("traceCompleteness") == "COMPLETE":
                raise MVPError("TRACE_GAP_IMMUTABLE", "已有轨迹缺口不能改为完整")
            run.update(clean)
            self._save_run(db, run)
            self._append_event(db, run, "run", "UPDATED",
                               {"fields": clean, "captureRedaction": redaction})
            if "status" in clean:
                self._settle(db, run)
        return run

    def _resource_counts(self, db, run_id):
        row = db.execute('SELECT * FROM resource_counters WHERE run_id=?', (run_id,)).fetchone()
        if row is None:
            events = db.execute('SELECT COUNT(*),COALESCE(SUM(length(CAST(data AS BLOB))),0) FROM events WHERE run_id=?',
                                (run_id,)).fetchone()
            artifacts = [json.loads(item['data']) for item in db.execute(
                'SELECT data FROM artifacts WHERE run_id=?', (run_id,)).fetchall()]
            db.execute('INSERT INTO resource_counters VALUES (?,?,?,?,?)',
                       (run_id, int(events[0]), int(events[1]), len(artifacts), sum(int(item.get('bytes',0)) for item in artifacts)))
            row = db.execute('SELECT * FROM resource_counters WHERE run_id=?', (run_id,)).fetchone()
        return dict(row)

    @staticmethod
    def _run_limits(run):
        limits = run.get('limits')
        if isinstance(limits, dict) and limits:
            return limits
        agent = run.get('binding', {}).get('agent') or {}
        config = agent.get('config') or {} if isinstance(agent, dict) else {}
        limits = config.get('limits')
        return limits if isinstance(limits, dict) else {}

    def run_resource_usage(self, run_id):
        with self._transaction() as db:
            self._run(db, run_id)
            value = self._resource_counts(db, run_id)
            maintenance = db.execute('SELECT record_count,record_bytes FROM maintenance_counters WHERE run_id=?', (run_id,)).fetchone()
            return {'eventCount':value['event_count'],'eventBytes':value['event_bytes'],
                    'artifactCount':value['artifact_count'],'artifactBytes':value['artifact_bytes'],
                    'maintenanceEventCount':maintenance[0] if maintenance else 0,
                    'maintenanceEventBytes':maintenance[1] if maintenance else 0,
                    'sourceType':'persisted-record-measurement'}

    def _append_event(self, db, run, stage, event_type, data, span_id=None,
                      parent_span_id=None, call_id=None, caller_type="platform"):
        if span_id:
            row = db.execute("SELECT run_id FROM spans WHERE id=?", (span_id,)).fetchone()
            if row is None or row["run_id"] != run["runId"]:
                raise MVPError("SPAN_RUN_MISMATCH", "调用节点不属于本次运行")
        if parent_span_id:
            row = db.execute("SELECT run_id FROM spans WHERE id=?", (parent_span_id,)).fetchone()
            if row is None or row["run_id"] != run["runId"]:
                raise MVPError("SPAN_PARENT_MISMATCH", "父调用节点不属于本次运行")
        clean, redaction = self._capture(data)
        seq = db.execute("SELECT COALESCE(MAX(seq),0)+1 FROM events WHERE run_id=?",
                         (run["runId"],)).fetchone()[0]
        event = {"eventId": _id("evt"), "taskId": run["taskId"], "runId": run["runId"],
                 "spanId": span_id, "parentSpanId": parent_span_id, "callId": call_id,
                 "seq": seq, "eventType": str(event_type), "stage": str(stage),
                 "callerType": caller_type, "executor": "integration-mvp",
                 "executionMode": run["mode"], "timestamp": _now(), "data": clean,
                 "sourceType": clean.get("sourceType", "platform-observed") if isinstance(clean, dict) else "platform-observed",
                 "status": clean.get("status") if isinstance(clean, dict) else None,
                 "attemptNo": clean.get("attemptNo", 1) if isinstance(clean, dict) else 1,
                 "bindingRef": {"runId": run["runId"], "digest": _digest(run["binding"])},
                 "visibility": {"audience": "authorized-diagnostic", "credentials": "excluded"},
                 "redaction": redaction, "traceCompleteness": run["traceCompleteness"],
                 "digests": {"data": {"algorithm": "sha256", "object": "captured-redacted-data",
                                      "value": _digest(clean)}}}
        from .resource_limits import record_budget
        limits = self._run_limits(run)
        usage = self._resource_counts(db, run['runId'])
        serialized = _dump(event)
        maintenance = (stage in {'download', 'export', 'archive', 'diagnosis'} or
                       stage == 'artifact' and event_type in {'INTEGRITY_FAILED','INTEGRITY_RESTORED'}) and run['status'] not in {'CREATED','RUNNING'}
        if maintenance:
            db.execute('INSERT INTO maintenance_counters VALUES (?,0,0) ON CONFLICT DO NOTHING', (run['runId'],))
            current = db.execute('SELECT record_count,record_bytes FROM maintenance_counters WHERE run_id=?', (run['runId'],)).fetchone()
            budget = record_budget({'maxEventCount':2000,'maxEventBytes':8*1024*1024}, 'event', current[0], current[1], len(serialized.encode('utf-8')))
            if not budget['allowed']:
                raise MVPError('MAINTENANCE_BUDGET_EXCEEDED', '本运行的下载与排查记录达到限额，请联系管理员处理', 422)
        else:
            budget = record_budget(limits, 'event', usage['event_count'], usage['event_bytes'], len(serialized.encode('utf-8')))
        if not budget['allowed']:
            fields = clean.get('fields', {}) if isinstance(clean, dict) else {}
            closing = event_type in {'FAILED', 'REJECTED', 'TIMED_OUT', 'INCOMPLETE', 'SKIPPED'} or (
                stage == 'run' and event_type == 'UPDATED' and fields.get('status') in
                {'FAILED', 'UNKNOWN', 'PARTIAL', 'CANCELED'})
            if not closing:
                error = MVPError(budget['code'], '运行过程记录达到限额，执行已停止', 422)
                error.details = budget
                raise error
            # Only a small failure/termination receipt may exceed the normal quota.
            error = clean.get('error') or fields.get('error') or {} if isinstance(clean, dict) else {}
            event['data'] = {'resourceControl': True, 'status': event.get('status') or fields.get('status'),
                'spanId':span_id, 'parentSpanId':parent_span_id, 'callId':call_id,
                'error': {'code': error.get('code', budget['code']), 'message': str(error.get('message', '记录达到限额'))[:400]}
                         if isinstance(error, dict) else {'code': budget['code'], 'message': '记录达到限额'},
                'budget': budget, 'omittedPayload': True}
            event.update(traceCompleteness='INCOMPLETE', sourceType='platform-observed')
            event['digests']['data']['value'] = _digest(event['data'])
            event['resourceControl'] = True
            run['traceCompleteness'] = 'INCOMPLETE'
            self._save_run(db, run)
            serialized = _dump(event)
        db.execute("INSERT INTO events VALUES (?,?,?)", (run["runId"], seq, serialized))
        if maintenance:
            db.execute('UPDATE maintenance_counters SET record_count=record_count+1,record_bytes=record_bytes+? WHERE run_id=?',
                       (len(serialized.encode('utf-8')), run['runId']))
        else:
            db.execute('UPDATE resource_counters SET event_count=event_count+1,event_bytes=event_bytes+? WHERE run_id=?',
                       (len(serialized.encode('utf-8')), run['runId']))
        return event

    def event(self, run_id, stage, event_type, data: dict, span_id=None,
              parent_span_id=None, call_id=None, caller_type="platform"):
        if not isinstance(data, dict):
            raise MVPError("INVALID_EVENT", "事件数据必须是对象")
        with self._transaction() as db:
            return self._append_event(db, self._run(db, run_id), stage, event_type, data,
                                      span_id, parent_span_id, call_id, caller_type)

    def events(self, run_id, after=0):
        try:
            after = int(after)
        except (TypeError, ValueError) as exc:
            raise MVPError("INVALID_EVENT_CURSOR", "事件游标必须为整数") from exc
        with self._lock:
            self._run(self._db, run_id)
            return [json.loads(row["data"]) for row in self._db.execute(
                "SELECT data FROM events WHERE run_id=? AND seq>? ORDER BY seq",
                (run_id, int(after))).fetchall()]

    def spans(self,run_id):
        with self._lock:
            self._run(self._db,run_id)
            return [json.loads(r['data']) for r in self._db.execute('SELECT data FROM spans WHERE run_id=? ORDER BY rowid',(run_id,)).fetchall()]

    def start_span(self, run_id, stage, inputs: dict, parent_span_id=None,
                   call_id=None, caller_type="platform", implementation=None):
        if not isinstance(inputs, dict) or not isinstance(stage, str) or not stage:
            raise MVPError("INVALID_SPAN", "调用阶段和输入对象不能为空")
        span_id = _id("span")
        with self._transaction() as db:
            run = self._run(db, run_id)
            if run["status"] not in {"CREATED", "RUNNING"} and stage not in {"download", "export"}:
                raise MVPError("RUN_ALREADY_FINISHED", "已结束的运行不能发起新的执行")
            clean, redaction = self._capture(inputs)
            span = {"spanId": span_id, "runId": run_id, "taskId": run["taskId"], "stage": stage,
                    "parentSpanId": parent_span_id, "callId": call_id, "callerType": caller_type,
                    "executor": "integration-mvp", "executionMode": run["mode"], "status": "STARTED",
                    "startedAt": _now(), "endedAt": None, "attemptNo": int(inputs.get("attemptNo", 1)),
                    "input": clean, "inputDigest": _digest(clean), "redaction": redaction,
                    "implementationRef": self.safe(implementation)}
            if self._pg:  # the database clock: another Worker process can finish this span and still time it
                db.execute("INSERT INTO spans(id,run_id,data,started_epoch) VALUES (?,?,?,?)",
                           (span_id, run_id, _dump(span), db.now()))
            else:
                db.execute("INSERT INTO spans VALUES (?,?,?)", (span_id, run_id, _dump(span)))
            self._lease(db, run_id)
            self._append_event(db, run, stage, "STARTED", span, span_id,
                               parent_span_id, call_id, caller_type)
            self._span_clocks[span_id] = time.monotonic()
        return span_id

    def finish_span(self, run_id, span_id, status, output=None, error=None):
        status = str(status).upper()
        if status not in {"SUCCEEDED", "FAILED", "TIMED_OUT", "REJECTED", "INCOMPLETE", "SKIPPED", "PARTIAL"}:
            raise MVPError("INVALID_STATUS", "调用结果状态无效")
        with self._transaction() as db:
            run = self._run(db, run_id)
            row = db.execute("SELECT data FROM spans WHERE id=? AND run_id=?", (span_id, run_id)).fetchone()
            if row is None:
                raise MVPError("SPAN_NOT_FOUND", "调用节点不存在", 404)
            span = json.loads(row["data"])
            if span["status"] != "STARTED":
                raise MVPError("SPAN_ALREADY_FINISHED", "调用节点结果已保存，不能覆盖")
            clean_output, output_redaction = self._capture(output)
            clean_error, error_redaction = self._capture(error)
            ended = _now()
            start_clock = self._span_clocks.pop(span_id, None)
            duration = (time.monotonic() - start_clock)*1000 if start_clock is not None else None
            if duration is None and self._pg:  # started by another Worker process (or before a restart)
                started = db.execute("SELECT started_epoch FROM spans WHERE id=?", (span_id,)).fetchone()
                if started is not None and started["started_epoch"] is not None:
                    duration = max(0.0, (db.now() - started["started_epoch"]) * 1000)
            span.update({"status": status, "endedAt": ended,
                         "durationMs": round(duration, 3) if duration is not None else None,
                         "output": clean_output, "outputDigest": _digest(clean_output), "error": clean_error,
                         "outputRedaction": output_redaction, "errorRedaction": error_redaction})
            db.execute("UPDATE spans SET data=? WHERE id=?", (_dump(span), span_id))
            if status == "INCOMPLETE":
                run["traceCompleteness"] = "INCOMPLETE"
                self._save_run(db, run)
            self._append_event(db, run, span["stage"], status, span, span_id,
                               span["parentSpanId"], span["callId"], span["callerType"])
            self._settle(db, run)
        return span

    def _recover(self):
        """Mark runs whose process ended as UNKNOWN (never re-run them). SQLite: every unfinished run, when the file
        is opened. PostgreSQL: only runs whose owner's lease expired, so other live Workers keep their runs."""
        with self._transaction() as db:
            if self._pg:
                rows = db.execute("SELECT id,data FROM runs WHERE lease_until IS NOT NULL AND lease_until<? "
                                  "AND owner_instance IS DISTINCT FROM ? ORDER BY row_order",
                                  (db.now(), self._owner)).fetchall()
            else:
                rows = db.execute("SELECT id,data FROM runs").fetchall()
            for row in rows:
                run = json.loads(row["data"])
                unfinished = []
                for item in db.execute("SELECT id,data FROM spans WHERE run_id=?", (run["runId"],)).fetchall():
                    span = json.loads(item["data"])
                    if span["status"] == "STARTED":
                        unfinished.append(span)
                if run["status"] not in {"CREATED", "RUNNING"} and not unfinished:
                    self._settle(db, run)
                    continue
                if run["status"] in {"CREATED", "RUNNING"}:
                    run["status"] = "UNKNOWN"
                    run["technicalResult"] = "UNKNOWN"
                    run["endedAt"] = _now()
                    run["error"] = {"code": "PROCESS_INTERRUPTED", "message": "上次服务结束时运行结果尚未确认"}
                run["traceCompleteness"] = "INCOMPLETE"
                self._save_run(db, run)
                for span in unfinished:
                    span.update({"status": "INCOMPLETE", "endedAt": None,
                                 "error": {"code": "PROCESS_INTERRUPTED", "message": "未取得调用结束回执"}})
                    db.execute("UPDATE spans SET data=? WHERE id=?", (_dump(span), span["spanId"]))
                    self._append_event(db, run, span["stage"], "INCOMPLETE", span,
                                       span["spanId"], span["parentSpanId"], span["callId"], span["callerType"])
                self._append_event(db, run, "run", "RECOVERED_UNKNOWN",
                                   {"unfinishedSpans": len(unfinished), "automaticRetry": False})
                _count_recovered()
                self._settle(db, run)

    def _file_evidence(self, run, path):
        output = _long_path(run["outputDir"])
        try:
            candidate = Path(path)
        except TypeError as exc:
            raise MVPError("ARTIFACT_PATH_REJECTED", "产物路径格式无效") from exc
        if not candidate.is_absolute():
            candidate = output / candidate
        candidate = _long_path(candidate)
        try:
            absolute_candidate = candidate.absolute()
            comparison_root = _long_path(self.root)
            absolute_candidate.relative_to(comparison_root)
            current = comparison_root
            for component in absolute_candidate.relative_to(comparison_root).parts:
                current = current / component
                if current.is_symlink() or (hasattr(current, "is_junction") and current.is_junction()):
                    raise ValueError("linked artifact path")
            resolved_root = output.resolve(strict=True)
            resolved = candidate.resolve(strict=True)
            resolved.relative_to(resolved_root)
            # A moved output root cannot turn an old mapping into access to another tree.
            expected = (comparison_root / "runs" / run["runId"] / "output").absolute()
            if resolved_root != expected:
                raise ValueError("output root replaced")
            if not resolved.is_file():
                raise ValueError("not a regular file")
            digest = hashlib.sha256()
            with resolved.open("rb") as handle:
                before = os.fstat(handle.fileno())
                while chunk := handle.read(1024*1024):
                    digest.update(chunk)
                after = os.fstat(handle.fileno())
            final = resolved.stat()
            if (before.st_size, before.st_mtime_ns, before.st_ino) != (
                    after.st_size, after.st_mtime_ns, after.st_ino) or (
                    final.st_size, final.st_mtime_ns, final.st_ino) != (
                    after.st_size, after.st_mtime_ns, after.st_ino):
                raise MVPError("ARTIFACT_CHANGED_DURING_READ", "文件读取时发生变化")
            return resolved, final.st_size, digest.hexdigest()
        except FileNotFoundError as exc:
            raise MVPError("ARTIFACT_MISSING", "产物文件不存在", 404) from exc
        except (ValueError, RuntimeError, OSError) as exc:
            raise MVPError("ARTIFACT_PATH_REJECTED", "产物路径超出授权目录或无法读取", 403) from exc

    def register_artifact(self, run_id, producer_span_id, path: Path, role="PRIMARY",
                          expected_sha256=None, expected_bytes=None):
        with self._transaction() as db:
            run = self._run(db, run_id)
            row = db.execute("SELECT data FROM spans WHERE id=? AND run_id=?",
                             (producer_span_id, run_id)).fetchone()
            if row is None:
                raise MVPError("PRODUCER_SPAN_REQUIRED", "产物必须关联本次运行的真实生成节点")
            db.execute('SAVEPOINT artifact_admission')
            try:
                resolved, size, sha = self._file_evidence(run, path)
                if expected_sha256 is not None and str(expected_sha256).lower() != sha:
                    raise MVPError("ARTIFACT_DIGEST_MISMATCH", "产物摘要与清单不一致")
                if expected_bytes is not None:
                    try:
                        manifest_size = int(expected_bytes)
                    except (TypeError, ValueError) as exc:
                        raise MVPError("ARTIFACT_MANIFEST_INVALID", "清单中的文件大小格式无效") from exc
                    if manifest_size != size:
                        raise MVPError("ARTIFACT_SIZE_MISMATCH", "产物大小与清单不一致")
                if db.execute("SELECT id FROM artifacts WHERE path=?", (str(resolved),)).fetchone():
                    raise MVPError("ARTIFACT_ALREADY_REGISTERED", "此原件已登记，不能覆盖登记记录", 409)
                artifact_id = _id("artifact")
                from .resource_limits import record_budget
                usage = self._resource_counts(db, run_id)
                limits = self._run_limits(run)
                budget = record_budget(limits, 'artifact', usage['artifact_count'], usage['artifact_bytes'], size)
                if not budget['allowed']:
                    error = MVPError(budget['code'], '本次报告数量或总大小达到限额，未登记新文件', 422)
                    error.details = budget
                    raise error
                import mimetypes
                item = {"artifactId": artifact_id, "runId": run_id, "taskId": run["taskId"],
                        "producerSpanId": producer_span_id, "role": str(role).upper(),
                        "owner": run["owner"], "businessNo": run["request"].get("businessNo", ""),
                        "logicalPath": resolved.relative_to(_long_path(run["outputDir"]).resolve(strict=True)).as_posix(),
                        "storageRef": str(resolved), "path": str(resolved), "name": resolved.name,
                        "mediaType": mimetypes.guess_type(resolved.name)[0] or "application/octet-stream",
                        "bytes": size, "sha256": sha, "artifactState": "AVAILABLE", "createdAt": _now(),
                        "downloadMapping": {"file": artifact_id, "runId": run_id},
                        "manifestValidation": {"exists": True, "withinOutput": True,
                            "digestMatched": expected_sha256 is not None,
                            "bytesMatched": expected_bytes is not None},
                        "manifestRef": None, "archiveRef": None, "retentionState": "RETAINED"}
                db.execute("INSERT INTO artifacts VALUES (?,?,?,?)",
                           (artifact_id, run_id, str(resolved), _dump(item)))
                db.execute('UPDATE resource_counters SET artifact_count=artifact_count+1,artifact_bytes=artifact_bytes+? WHERE run_id=?',
                           (size, run_id))
                self._append_event(db, run, "artifact", "REGISTERED", item, producer_span_id)
                run["artifactDelivery"] = "GENERATED"
                self._save_run(db, run)
                db.execute('RELEASE artifact_admission')
                return item
            except MVPError as exc:
                db.execute('ROLLBACK TO artifact_admission')
                db.execute('RELEASE artifact_admission')
                failure = exc
                self._append_event(db, run, "artifact", "REJECTED",
                    {"code": failure.code, "message": failure.message, "path": str(path),
                     "expectedSha256": expected_sha256, "expectedBytes": expected_bytes},
                    span_id=producer_span_id)
        # Rejection evidence has committed, but the incorrect mapping was not registered.
        raise failure

    def artifacts(self, run_id):
        with self._lock:
            self._run(self._db, run_id)
            ids = [row["id"] for row in self._db.execute(
                "SELECT id FROM artifacts WHERE run_id=? ORDER BY rowid", (run_id,)).fetchall()]
        return [self.artifact(identifier) for identifier in ids]

    def artifact_records(self, run_id):
        """Registration evidence only; callers must use artifact() before serving bytes."""
        with self._lock:
            self._run(self._db, run_id)
            return [{**json.loads(row["data"]), "verification": "REGISTRATION_ONLY"}
                    for row in self._db.execute(
                        "SELECT data FROM artifacts WHERE run_id=? ORDER BY rowid", (run_id,)).fetchall()]

    def artifact_record(self, artifact_id):
        """Look up ownership before any file access; this does not verify the original."""
        with self._lock:
            row = self._db.execute("SELECT data FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
            if row is None:
                raise MVPError("ARTIFACT_NOT_FOUND", "产物记录不存在", 404)
            return {**json.loads(row["data"]), "verification": "REGISTRATION_ONLY"}

    def public_report_file(self, artifact_id) -> str:
        """Persist a readable, unique public basename without changing old artifact records."""
        with self._transaction() as db:
            existing = db.execute("SELECT file FROM public_reports WHERE artifact_id=?",
                                  (artifact_id,)).fetchone()
            if existing is not None:
                return existing["file"]
            row = db.execute("SELECT data FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
            if row is None:
                raise MVPError("NOT_FOUND", "记录不存在", 404)
            item = json.loads(row["data"])
            name = self.safe(str(item.get("name") or item.get("logicalPath") or "report"))
            name = name.replace("\\", "/").rsplit("/", 1)[-1]
            name = re.sub(r'[<>:"/\\|?*\x00-\x1f\x7f]', "_", name).strip(". ") or "report"
            prefix = str(artifact_id) + "_"
            stem, extension = os.path.splitext(name)
            # Leave room for clients that save the public name as a local basename.
            budget = max(1, 240 - len((prefix + extension).encode("utf-8")))
            stem = stem.encode("utf-8")[:budget].decode("utf-8", errors="ignore") or "report"
            filename = prefix + stem + extension
            db.execute("INSERT INTO public_reports VALUES (?,?,?)", (filename, artifact_id, _now()))
            return filename

    def find_public_report(self, file, owner) -> dict:
        """Authorize a registration only; the audited download must verify original bytes."""
        if (not isinstance(file, str) or not file or file in {".", ".."}
                or any(character in file for character in ("/", "\\", "\x00"))
                or Path(file).is_absolute() or PureWindowsPath(file).drive):
            raise MVPError("NOT_FOUND", "记录不存在", 404)
        with self._lock:
            row = self._db.execute(
                "SELECT a.id,a.data,r.data AS run_data FROM public_reports p "
                "JOIN artifacts a ON a.id=p.artifact_id JOIN runs r ON r.id=a.run_id WHERE p.file=?",
                (file,)).fetchone()
            if row is None:
                # Legacy URLs contain an artifact ID, never a non-unique original basename.
                row = self._db.execute(
                    "SELECT a.id,a.data,r.data AS run_data FROM artifacts a "
                    "JOIN runs r ON r.id=a.run_id WHERE a.id=?", (file,)).fetchone()
            if row is None:
                raise MVPError("NOT_FOUND", "记录不存在", 404)
            item, run = json.loads(row["data"]), json.loads(row["run_data"])
            if item.get("owner") != owner or run.get("owner") != owner:
                raise MVPError("NOT_FOUND", "记录不存在", 404)
            return {**item, "verification": "REGISTRATION_ONLY"}

    def artifact(self, artifact_id):
        with self._lock:
            row = self._db.execute("SELECT data FROM artifacts WHERE id=?", (artifact_id,)).fetchone()
            if row is None:
                raise MVPError("ARTIFACT_NOT_FOUND", "产物记录不存在", 404)
            item = json.loads(row["data"])
            run = self._run(self._db, item["runId"])
            try:
                _, size, sha = self._file_evidence(run, Path(item["storageRef"]))
                if sha != item["sha256"] or size != item["bytes"]:
                    raise MVPError("ARTIFACT_ORIGINAL_CHANGED", "已登记原件发生变化，已阻止下载", 409)
            except MVPError as exc:
                # Recording a failure must itself succeed before evidence is returned.
                with self._transaction() as db:
                    item["artifactState"] = "MISSING" if exc.code == "ARTIFACT_MISSING" else "INTEGRITY_FAILED"
                    item["integrityError"] = {"code": exc.code, "message": exc.message, "observedAt": _now()}
                    db.execute("UPDATE artifacts SET data=? WHERE id=?", (_dump(item), artifact_id))
                    self._append_event(db, run, "artifact", "INTEGRITY_FAILED",
                               {"artifactId": artifact_id, "code": exc.code, "message": exc.message},
                               span_id=item["producerSpanId"])
                raise
            if item.get("artifactState") in {"MISSING", "INTEGRITY_FAILED"}:
                with self._transaction() as db:
                    item["artifactState"] = "AVAILABLE"
                    item["integrityError"] = None
                    db.execute("UPDATE artifacts SET data=? WHERE id=?", (_dump(item), artifact_id))
                    self._append_event(db, run, "artifact", "INTEGRITY_RESTORED",
                                       {"artifactId": artifact_id, "sha256": item["sha256"]},
                                       span_id=item["producerSpanId"])
            return item
