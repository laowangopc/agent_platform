"""Read an explicitly selected private server-side model configuration.

This module never expands shell/environment expressions, changes file ACLs,
persists credentials, performs network requests, or logs configuration values.
"""
from __future__ import annotations

import base64
import ipaddress
import json
import os
from pathlib import Path
import re
import shutil
import stat
import subprocess
from urllib.parse import urlsplit


MODEL_ENVIRONMENT_KEYS = frozenset({
    'UAP_MODEL_BASE_URL', 'UAP_MODEL_NAME', 'UAP_MODEL_API_KEY',
    'UAP_MODEL_PROVIDER', 'UAP_MODEL_VERSION', 'UAP_MODEL_ROUTE_ID',
    'UAP_MODEL_MAX_OUTPUT_TOKENS', 'UAP_MODEL_RESPONSE_FORMAT', 'UAP_MODEL_THINKING',
})
REQUIRED_KEYS = frozenset({'UAP_MODEL_BASE_URL', 'UAP_MODEL_NAME', 'UAP_MODEL_API_KEY'})
MAX_CONFIG_BYTES = 16 * 1024


class ModelConfigError(RuntimeError):
    """Only fixed diagnostic codes/messages may be emitted by this loader."""


class ModelConfig:
    __slots__ = ('reference', '__environment')

    def __init__(self, reference: Path, environment: dict[str, str]):
        self.reference = str(reference)
        self.__environment = dict(environment)

    def __repr__(self):
        return '<ModelConfig: restricted server configuration; values withheld>'

    def environment(self) -> dict[str, str]:
        """Only callers launching a model-consuming server should use this."""
        return dict(self.__environment)

    def diagnostic(self) -> dict:
        return {'configured': True, 'status': 'CONFIGURED_NOT_EVALUATED',
                'source': 'RESTRICTED_SERVER_FILE', 'apiKeyPresent': True}


PS_VERIFY = r'''
$ErrorActionPreference='Stop'
[Console]::InputEncoding=[System.Text.UTF8Encoding]::new($false)
[Console]::OutputEncoding=[System.Text.UTF8Encoding]::new($false)
$request=[Console]::In.ReadToEnd()|ConvertFrom-Json
$user=[System.Security.Principal.WindowsIdentity]::GetCurrent().User.Value
$root=[System.IO.Path]::GetPathRoot($request.path)
$drive=[System.IO.DriveInfo]::new($root)
if($drive.DriveType -notin @('Fixed','Removable','Ram')){throw 'Local drive required'}
$acl=Get-Acl -LiteralPath $request.path
$owner=$acl.GetOwner([System.Security.Principal.SecurityIdentifier]).Value
if($owner -notin @($user,'S-1-5-18')){throw 'Private owner required'}
$rules=@($acl.Access)
if(-not $rules.Count){throw 'Private ACL required'}
foreach($entry in $rules) {
  $sid=$entry.IdentityReference.Translate([System.Security.Principal.SecurityIdentifier]).Value
  if($sid -notin @($user,'S-1-5-18') -or $entry.AccessControlType -ne 'Allow'){throw 'Private ACL required'}
}
Write-Output '{"private":true}'
'''


def _private_file(path: Path):
    if os.name == 'nt':
        executable = shutil.which('pwsh') or shutil.which('powershell')
        if not executable:
            raise ModelConfigError('MODEL_CONFIG_PERMISSIONS: local permission verification is unavailable')
        script = base64.b64encode(PS_VERIFY.encode('utf-16le')).decode('ascii')
        try:
            result = subprocess.run([executable, '-NoProfile', '-NonInteractive', '-EncodedCommand', script],
                input=json.dumps({'path': str(path)}, ensure_ascii=True).encode('ascii'),
                capture_output=True, timeout=15, creationflags=subprocess.CREATE_NO_WINDOW)
            valid = result.returncode == 0 and json.loads(result.stdout.decode('utf-8-sig')).get('private') is True
        except (OSError, ValueError, subprocess.SubprocessError):
            valid = False
        if not valid:
            raise ModelConfigError('MODEL_CONFIG_PERMISSIONS: require a local file owned by the current user or SYSTEM with user/SYSTEM-only ACLs')
    else:
        info = path.stat()
        if info.st_uid != os.getuid() or stat.S_IMODE(info.st_mode) & 0o077:
            raise ModelConfigError('MODEL_CONFIG_PERMISSIONS: require a current-user-owned file with mode 0600 or stricter')


def _safe_path(reference, forbidden_roots) -> Path:
    if not isinstance(reference, (str, Path)) or not str(reference).strip():
        raise ModelConfigError('MODEL_CONFIG_PATH: an explicit absolute local file is required')
    path = Path(reference)
    if not path.is_absolute() or str(path).startswith(('\\\\', '//')):
        raise ModelConfigError('MODEL_CONFIG_PATH: an explicit absolute local file is required')
    try:
        for item in (path, *path.parents):
            info = item.lstat()
            if item.is_symlink() or getattr(info, 'st_file_attributes', 0) & getattr(stat, 'FILE_ATTRIBUTE_REPARSE_POINT', 0x400):
                raise ModelConfigError('MODEL_CONFIG_PATH: linked or reparse-point paths are not accepted')
        path = path.resolve(strict=True)
        if not path.is_file() or path.suffix.lower() not in ('.json', '.env'):
            raise ModelConfigError('MODEL_CONFIG_PATH: a JSON or .env regular file is required')
        if any(path.is_relative_to(Path(root).resolve()) for root in forbidden_roots):
            raise ModelConfigError('MODEL_CONFIG_PATH: credentials must stay outside source and evidence directories')
    except (OSError, ValueError):
        raise ModelConfigError('MODEL_CONFIG_PATH: configuration file is unavailable') from None
    return path


def _pairs(items):
    values = {}
    for key, value in items:
        if key in values:
            raise ModelConfigError('MODEL_CONFIG_INVALID: duplicate keys are not accepted')
        values[key] = value
    return values


def _parse(text: str, suffix: str) -> dict:
    if suffix == '.json':
        try:
            values = json.loads(text, object_pairs_hook=_pairs)
        except (ValueError, TypeError):
            raise ModelConfigError('MODEL_CONFIG_INVALID: malformed JSON configuration') from None
    else:
        pairs = []
        for line in text.splitlines():
            line = line.strip()
            if not line or line.startswith('#'):
                continue
            if '=' not in line:
                raise ModelConfigError('MODEL_CONFIG_INVALID: .env requires literal KEY=value entries')
            key, value = line.split('=', 1)
            value = value.strip()
            if value.startswith(('"', "'")):
                if len(value) < 2 or value[-1] != value[0]:
                    raise ModelConfigError('MODEL_CONFIG_INVALID: malformed quoted .env value')
                value = value[1:-1]
            pairs.append((key.strip(), value))
        values = _pairs(pairs)
    if not isinstance(values, dict) or set(values) - MODEL_ENVIRONMENT_KEYS or not REQUIRED_KEYS.issubset(values):
        raise ModelConfigError('MODEL_CONFIG_INVALID: only the documented UAP_MODEL_* keys are accepted; base URL, model name and API key are required')
    if any(not isinstance(value, str) or not value or len(value) > 4096 or
           any(ord(char) < 32 or ord(char) == 127 for char in value) for value in values.values()):
        raise ModelConfigError('MODEL_CONFIG_INVALID: values must be nonempty bounded strings without control characters')
    if any(char.isspace() for char in values['UAP_MODEL_API_KEY']):
        raise ModelConfigError('MODEL_CONFIG_INVALID: API key must not contain whitespace')
    try:
        url = urlsplit(values['UAP_MODEL_BASE_URL'])
        _ = url.port  # Validate the port without returning any supplied value.
        local = url.hostname == 'localhost'
        if not local:
            try:
                local = ipaddress.ip_address(url.hostname or '').is_loopback
            except ValueError:
                pass
        if not url.hostname or url.username or url.password or url.query or url.fragment or \
                (url.scheme != 'https' and not (url.scheme == 'http' and local)) or \
                any(char.isspace() for char in values['UAP_MODEL_BASE_URL']):
            raise ValueError('invalid')
    except ValueError:
        raise ModelConfigError('MODEL_CONFIG_INVALID: model base URL must use HTTPS or loopback HTTP without embedded credentials, query or fragment') from None
    tokens = values.get('UAP_MODEL_MAX_OUTPUT_TOKENS', '2048')
    if not re.fullmatch(r'[0-9]{1,4}', tokens) or not 1 <= int(tokens) <= 8192:
        raise ModelConfigError('MODEL_CONFIG_INVALID: max output tokens must be an integer from 1 to 8192')
    if values.get('UAP_MODEL_RESPONSE_FORMAT', 'json_schema') not in ('json_schema', 'json_object'):
        raise ModelConfigError('MODEL_CONFIG_INVALID: response format must be json_schema or json_object')
    if values.get('UAP_MODEL_THINKING', 'default') not in ('default', 'disabled', 'enabled'):
        raise ModelConfigError('MODEL_CONFIG_INVALID: thinking must be default, disabled or enabled')
    return values


def load_model_config(reference, *, forbidden_roots=()) -> ModelConfig:
    """Read only a validated local private file; errors never include its contents."""
    path = _safe_path(reference, forbidden_roots)
    _private_file(path)
    try:
        before = path.stat()
        flags = os.O_RDONLY | getattr(os, 'O_BINARY', 0) | getattr(os, 'O_NOFOLLOW', 0)
        descriptor = os.open(path, flags)
        with os.fdopen(descriptor, 'rb') as stream:
            opened = os.fstat(stream.fileno())
            raw = stream.read(MAX_CONFIG_BYTES + 1)
        after = path.stat()
        if (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != \
                (opened.st_dev, opened.st_ino, opened.st_size, opened.st_mtime_ns) or \
                (before.st_dev, before.st_ino, before.st_size, before.st_mtime_ns) != \
                (after.st_dev, after.st_ino, after.st_size, after.st_mtime_ns):
            raise ModelConfigError('MODEL_CONFIG_CHANGED: configuration changed during reading; retry explicitly')
        if len(raw) > MAX_CONFIG_BYTES:
            raise ModelConfigError('MODEL_CONFIG_INVALID: configuration exceeds the 16 KiB limit')
        text = raw.decode('utf-8-sig')
    except (OSError, UnicodeError):
        raise ModelConfigError('MODEL_CONFIG_INVALID: configuration is unavailable or is not UTF-8') from None
    return ModelConfig(path, _parse(text, path.suffix.lower()))
