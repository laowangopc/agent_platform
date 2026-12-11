"""Shared bounded HTTP and evidence primitives for deferred release exercises."""
from __future__ import annotations
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import re
import time
import urllib.error
import urllib.parse
import urllib.request


def utc():
    return datetime.now(timezone.utc).isoformat()


def digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':')).encode()).hexdigest()


def file_sha(path):
    with Path(path).open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def new_output(value):
    target = Path(value).expanduser().absolute()
    for parent in (target, *target.parents):
        if parent.is_symlink() or hasattr(parent, 'is_junction') and parent.is_junction():
            raise ValueError('Evidence path must not traverse symlinks/junctions')
    if target.exists():
        raise ValueError('Evidence output must be a new directory')
    target.mkdir(parents=True, mode=0o700)
    return target.resolve()


def save(path, value):
    Path(path).write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')


def load_json_input(path):
    """Read once so parsed assertions and the archived identity use the same bytes."""
    raw = Path(path).read_bytes()
    return json.loads(raw.decode('utf-8-sig')), raw


def archive_json_input(path, raw):
    """Preserve input formatting, including newline/BOM, in a new evidence file."""
    if not isinstance(raw, bytes):
        raise TypeError('Evidence input must be the original bytes')
    json.loads(raw.decode('utf-8-sig'))
    with Path(path).open('xb') as stream:
        stream.write(raw)
    expected = hashlib.sha256(raw).hexdigest()
    if file_sha(path) != expected:
        raise ValueError('Archived input differs from the evaluated bytes')
    return expected


class NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Client:
    def __init__(self, url, token_env='UAP_ACCESS_TOKEN', timeout=30, token_source=None):
        """token_source: optional callable returning the current access token before every request (kept in memory and
        refreshed by the caller), instead of a fixed token from the environment variable token_env."""
        parts = urllib.parse.urlsplit(url)
        if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
            raise ValueError('Service URL must be http(s), without credentials, query or fragment')
        if token_source is None:
            if not re.fullmatch(r'[A-Z][A-Z0-9_]{1,79}', token_env):
                raise ValueError('Token variable name is invalid')
            token = os.getenv(token_env, '')
            if not token or '\n' in token or '\r' in token:
                raise ValueError('Authorized access token must be supplied through ' + token_env)
            token_source = lambda: token  # noqa: E731
        self.base = url.rstrip('/')
        self.token_source = token_source
        self.timeout = timeout
        # Explicit URLs only; no inherited proxy or redirect can receive the token.
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoRedirect())

    @property
    def token(self):
        return self.current_token()

    def current_token(self):
        token = self.token_source()
        if not isinstance(token, str) or not token or '\n' in token or '\r' in token:
            raise ValueError('Authorized access token is unavailable')
        return token

    def call(self, method, path, body=None, *, text=False):
        if not path.startswith('/api/') or '://' in path or '\\' in path:
            raise ValueError('Release exercise only calls the configured Core API')
        request = urllib.request.Request(self.base + path, method=method,
            data=None if body is None else json.dumps(body).encode(),
            headers={'Authorization':'Bearer ' + self.current_token(), 'Content-Type':'application/json'})
        try:
            with self.opener.open(request, timeout=self.timeout) as response:
                data = response.read(8_000_001)
                if len(data) > 8_000_000:
                    raise ValueError('Release response exceeded the evidence size limit')
                value = data.decode('utf-8')
                return value if text else json.loads(value)
        except urllib.error.HTTPError as error:
            raise RuntimeError(f'Core HTTP {error.code}; credentials and business payload omitted') from None
        except (urllib.error.URLError, TimeoutError) as error:
            raise RuntimeError('Core request failed or timed out; do not infer success') from None

    def completed_run(self, run, timeout=300):
        deadline = time.monotonic() + timeout
        while run.get('status') in {'CREATED','RUNNING','APPROVED'} and time.monotonic() < deadline:
            time.sleep(.5)
            run = self.call('GET', '/api/runs/' + quote(run['id']))
        return run


def quote(value):
    return urllib.parse.quote(str(value), safe='')


def field(value, path):
    for key in path.split('.'):
        if isinstance(value, list) and key.isdigit():
            value = value[int(key)]
        elif isinstance(value, dict) and key in value:
            value = value[key]
        else:
            raise KeyError(path)
    return value


def assertion(value, spec):
    if not spec.get('path', '').startswith('result.'):
        raise ValueError('Output assertions must address result.*')
    operator = spec.get('operator')
    if operator not in {'eq','contains','exists'}:
        raise ValueError('Output assertions require eq, contains or exists')
    try:
        actual = field(value, spec['path'])
    except (KeyError, IndexError):
        return False
    expected = spec.get('expected')
    return actual == expected if operator == 'eq' else actual is not None if operator == 'exists' else expected in actual


def image_ids(path):
    records = json.loads(Path(path).read_text(encoding='utf-8'))
    values = [r.get('id', r.get('Id')) if isinstance(r, dict) else r for r in records]
    if not values or len(values) != len(set(values)) or any(not re.fullmatch(r'sha256:[0-9a-f]{64}', str(v)) for v in values):
        raise ValueError('Supply exact distinct image IDs from docker image inspect/export metadata')
    return sorted(values)
