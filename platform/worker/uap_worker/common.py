from __future__ import annotations

import hashlib
import json
import os
import re
from contextlib import contextmanager
from contextvars import ContextVar
from functools import wraps
from pathlib import Path
from typing import Any


class WorkerError(Exception):
    def __init__(self, code: str, message: str, status: int = 400):
        self.code, self.message, self.status = code, message, status
        super().__init__(message)


def canonical(value: Any) -> str:
    return json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":"), allow_nan=False)


def digest(value: Any) -> str:
    return hashlib.sha256((value if isinstance(value, bytes) else canonical(value).encode("utf-8"))).hexdigest()


def state_path(name: str) -> Path:
    root = Path(os.getenv("UAP_WORKER_DATA", "D:/CodexRuntime/universal-agent-platform/data/worker"))
    root.mkdir(parents=True, exist_ok=True)
    return root / name


_SECRET_KEY = re.compile(r"(?:token|password|secret|authorization|api.?key|credential)", re.I)
_TOKEN_COUNT_KEYS = frozenset({'budgetTokens', 'maxTokens', 'maxOutputTokens', 'tokens', 'totalTokens', 'inputTokens',
                              'outputTokens', 'prompt_tokens', 'completion_tokens', 'total_tokens'})
_PRIVATE_FIELDS = ContextVar('uap_private_fields', default=frozenset())
_PRIVATE_VALUES = ContextVar('uap_private_values', default=())


@contextmanager
def privacy_scope(body: dict):
    """Trusted package/template field policy is scoped to one asynchronous execution."""
    body = body.get('body', body)
    fields = set(_PRIVATE_FIELDS.get())
    fields.update(str(k).casefold() for k in body.get('context', {}).get('sensitiveFieldNames', []))
    for definition in body.get('package', {}).get('objectTypes', []):
        fields.update(str(f['name']).casefold() for f in definition.get('fields', []) if f.get('sensitive') is True)
    values = set(_PRIVATE_VALUES.get())
    def collect(value):
        if isinstance(value, dict):
            for key, item in value.items():
                if str(key).casefold() in fields:
                    def strings(v):
                        if isinstance(v, str) and v.strip() and v != '[REDACTED]':
                            values.add(v)
                        elif isinstance(v, dict):
                            for child in v.values(): strings(child)
                        elif isinstance(v, list):
                            for child in v: strings(child)
                    strings(item)
                else:
                    collect(item)
        elif isinstance(value, list):
            for child in value: collect(child)
    collect(body)
    names_token = _PRIVATE_FIELDS.set(frozenset(fields))
    values_token = _PRIVATE_VALUES.set(tuple(sorted(values, key=len, reverse=True)))
    try:
        yield
    finally:
        _PRIVATE_FIELDS.reset(names_token)
        _PRIVATE_VALUES.reset(values_token)


def private_execution(fn):
    @wraps(fn)
    async def wrapped(body, *args, **kwargs):
        with privacy_scope(body):
            return await fn(body, *args, **kwargs)
    return wrapped


def redact(value: Any) -> Any:
    """Never persist connector secrets in evidence or return them as business facts."""
    if isinstance(value, dict):
        return {k: "[REDACTED]" if str(k).casefold() in _PRIVATE_FIELDS.get() or _SECRET_KEY.search(str(k)) and not
                ((k in _TOKEN_COUNT_KEYS and isinstance(v, (int, float)) and not isinstance(v, bool)) or (k in {"authorizationRevision", "authorization_revision"} and isinstance(v,str) and re.fullmatch(r"[a-f0-9]{64}",v)))
                else redact(v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact(v) for v in value]
    if isinstance(value, str):
        for sensitive in _PRIVATE_VALUES.get():
            value = value.replace(sensitive, '[REDACTED]')
        for key in ("UAP_SERVICE_TOKEN", "UAP_MODEL_API_KEY"):
            secret = os.getenv(key)
            if secret and len(secret) >= 8:
                value = value.replace(secret, "[REDACTED]")
    return value


def scrub_values(value: Any, secrets: list[str]) -> Any:
    """Scrub credentials before JSON encoding, including secrets containing quote characters."""
    if isinstance(value, dict):
        return {str(k): scrub_values(v, secrets) for k, v in value.items()}
    if isinstance(value, list):
        return [scrub_values(v, secrets) for v in value]
    if isinstance(value, str):
        for secret in secrets:
            if len(secret) >= 4:
                value = value.replace(secret, '[REDACTED]')
    return value
