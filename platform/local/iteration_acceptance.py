"""Prepared centralized acceptance using real OIDC identities and one Studio origin.

No network, provisioning, tests or browser is started on import, or without
--execute. Supply a private --accounts-file JSON with issuer, tenantId and
accounts.builder/reviewer/operator username/password pairs. --provision-local
explicitly creates dedicated accounts only in a loopback Keycloak uap realm;
its Keycloak administrator and real platform administrator are setup identities,
never the identities under test. Passwords/tokens/browser state are never evidence.

Example (run only during the centralized phase):
  python local/iteration_acceptance.py --execute --accounts-file PRIVATE.json \
    --mock-expectations domains/mock-expectations.json --output NEW_DIRECTORY

The installer publishes by default. Switching application traffic additionally
requires --deploy --environment EXISTING_ENVIRONMENT. A failed install stops
execution. Model quality, production bank rules, capacity and recovery are
separate qualifications and are not implied by a successful deterministic run.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import getpass
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import re
import secrets
import subprocess
import sys
import time
from types import SimpleNamespace
from urllib.parse import quote, urlsplit
import uuid

ROOT = Path(__file__).resolve().parents[1]
DOMAIN_VERSION = json.loads((ROOT / 'domains' / 'manifest.json').read_text(encoding='utf-8'))['version']
ROLES = ('builder', 'reviewer', 'operator')
APP_IDS = frozenset(('bank-corporate-account', 'bank-credit-exposure',
    'bank-credit-materials', 'bank-knowledge', 'bank-sme-presign',
    'bank-wealth-suitability', 'manufacturing', 'human-resources'))
SECRET_KEY = re.compile(r'password|secret|authorization|api.?key|credential|access.?token|refresh.?token', re.I)
SHA256 = re.compile(r'[a-f0-9]{64}')


class AcceptanceError(RuntimeError):
    pass


class MissingInput(AcceptanceError):
    pass


class UnknownMutation(AcceptanceError):
    """Outcome must be inspected; no mutation is automatically replayed."""


def utc():
    return datetime.now(timezone.utc).isoformat()


def checksum(value):
    data = json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(data.encode('utf-8')).hexdigest()


def module_from(path, name):
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def single_origin(value):
    parts = urlsplit(value)
    if parts.scheme != 'http' or parts.hostname not in {'localhost', '127.0.0.1', '::1'} or parts.port != 5173 or parts.path not in {'', '/'} or parts.username or parts.password or parts.query or parts.fragment:
        raise AcceptanceError('This local acceptance uses the single Studio origin on port 5173')
    return value.rstrip('/')


def local_issuer(value):
    parts = urlsplit(value)
    if parts.scheme not in {'http', 'https'} or parts.hostname not in {'localhost', '127.0.0.1', '::1'} or parts.path != '/realms/uap' or parts.username or parts.password or parts.query or parts.fragment:
        raise AcceptanceError('Provisioning is restricted to a loopback Keycloak /realms/uap issuer')
    return value.rstrip('/')


def pair(value):
    if not isinstance(value, dict) or set(value) != {'username', 'password'}:
        raise MissingInput('Account requires exactly username and password')
    if any(not isinstance(value[k], str) or not value[k].strip() or any(x in value[k] for x in '\r\n') for k in ('username', 'password')):
        raise MissingInput('Account username/password is missing or invalid')
    return deepcopy(value)


def validate_accounts(value):
    if not isinstance(value, dict) or set(value) - {'schemaVersion', 'issuer', 'tenantId', 'accounts'}:
        raise MissingInput('Private accounts configuration has unsupported fields')
    issuer = value.get('issuer')
    parts = urlsplit(issuer if isinstance(issuer, str) else '')
    if parts.scheme not in {'http', 'https'} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment or not parts.path.endswith('/realms/uap'):
        raise MissingInput('Expected actual uap realm issuer is required')
    tenant = value.get('tenantId')
    if not isinstance(tenant, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}', tenant):
        raise MissingInput('Actual trusted tenant identifier is required')
    rows = value.get('accounts')
    if not isinstance(rows, dict) or set(rows) != set(ROLES):
        raise MissingInput('Three real builder/reviewer/operator accounts are required')
    rows = {role: pair(rows[role]) for role in ROLES}
    if len({row['username'].casefold() for row in rows.values()}) != 3:
        raise MissingInput('Builder, reviewer and operator must be different accounts')
    return {'schemaVersion': '1.0', 'issuer': issuer.rstrip('/'), 'tenantId': tenant, 'accounts': rows}


def load_accounts(path):
    try:
        raw = json.loads(Path(path).read_text(encoding='utf-8-sig'))
    except (OSError, ValueError):
        raise MissingInput('Private role accounts file is missing or unreadable') from None
    return validate_accounts(raw)


def private_write(path, value):
    """Never overwrite credentials; fail closed if a private ACL cannot be set."""
    target = Path(path).resolve()
    if target.exists() or target.is_relative_to(ROOT):
        raise AcceptanceError('Create private accounts outside source; existing files are retained')
    target.parent.mkdir(parents=True, exist_ok=True)
    descriptor = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(descriptor, 'w', encoding='utf-8') as handle:
        # Establish permissions while the new file still contains no secrets.
        if os.name == 'nt':
            owner = os.environ.get('USERDOMAIN', '') + '\\' + os.environ.get('USERNAME', getpass.getuser())
            result = subprocess.run(['icacls', str(target), '/inheritance:r', '/grant:r', owner + ':(F)', '*S-1-5-18:(F)'], capture_output=True, timeout=20)
            if result.returncode:
                raise AcceptanceError('Private account-file ACL could not be established')
        json.dump(value, handle, ensure_ascii=False, indent=2)
        handle.write('\n')


def verify_identity(role, identity, config):
    required = role.upper() if role in ROLES else 'ADMIN'
    grants = set(identity.get('roles', []))
    if identity.get('issuer') != config['issuer'] or identity.get('tenantId') != config['tenantId'] or not identity.get('subject') or not identity.get('externalSubject') or identity.get('enabled') is not True:
        raise AcceptanceError('Actual server identity does not match the expected trusted issuer/tenant')
    if required not in grants or (role in ROLES and 'ADMIN' in grants):
        raise AcceptanceError('Real acceptance role is missing or has administrator privileges')
    if role == 'operator' and grants != {'OPERATOR'}:
        raise AcceptanceError('Business acceptance requires an ordinary OPERATOR account')
    return {'subjectDigest': checksum(identity['subject']), 'externalSubjectDigest': checksum(identity['externalSubject']), 'roles': sorted(grants), 'issuer': identity['issuer'], 'tenantId': identity['tenantId']}


def verify_distinct(identities):
    if set(identities) != set(ROLES) or len({x['subject'] for x in identities.values()}) != 3 or len({x['externalSubject'] for x in identities.values()}) != 3:
        raise AcceptanceError('Independent review and business use require three actual distinct subjects')


def expectations(path):
    if not path:
        return {}, None
    try:
        data = Path(path).read_bytes()
        value = json.loads(data.decode('utf-8-sig'))
    except (OSError, ValueError):
        raise MissingInput('Independent post-synchronization Mock expectations are unreadable') from None
    rows = value.get('applications', {}) if isinstance(value, dict) else {}
    if not isinstance(value, dict) or value.get('classification') != 'SYNTHETIC_MOCK_SYNC_EXPECTATIONS' or not isinstance(rows, dict) or set(rows) != APP_IDS:
        raise MissingInput('Independent post-sync expectations must cover exactly all eight applications')
    for app, row in rows.items():
        if not isinstance(row, dict) or row.get('version') != DOMAIN_VERSION or not isinstance(row.get('inputs', {}), dict) or not isinstance(row.get('expectedDecisions'), dict) or not row['expectedDecisions']:
            raise MissingInput('Post-sync expectations need an explicit version, inputs and decisions')
        if any(status not in {'pass', 'fail', 'unknown', 'not_applicable'} for status in row['expectedDecisions'].values()):
            raise MissingInput('Unknown expected decision status')
        for key in ('requiredSkillIds', 'requiredStepIds'):
            if key in row and (not isinstance(row[key], list) or any(not isinstance(x, str) or not x for x in row[key])):
                raise MissingInput('Expected Skill/step identifiers must be string arrays')
    return rows, hashlib.sha256(data).hexdigest()


class Evidence:
    def __init__(self, output):
        self.output = Path(output).resolve()
        if self.output.exists():
            raise AcceptanceError('Use a new evidence directory; earlier results are retained')
        self.output.mkdir(parents=True)
        self.result = {'classification': 'SYNTHETIC_REAL_OIDC_ITERATION_ACCEPTANCE', 'startedAt': utc(), 'checks': [], 'tasks': [], 'qualification': {'modelQuality': 'NOT_EVALUATED', 'productionBankPolicy': 'NOT_EVALUATED', 'capacity': 'NOT_RUN', 'recovery': 'NOT_RUN'}, 'releaseEligible': False}

    def record(self, name, status, detail=None):
        if status not in {'PASS', 'FAIL', 'SKIP', 'UNKNOWN_EFFECT'}:
            raise AcceptanceError('Unsupported evidence status')
        row = {'name': name, 'status': status}
        if detail is not None:
            row['detail'] = detail
        self.result['checks'].append(row)
        self.save()
        print(status + ' ' + name, flush=True)

    def save(self):
        self.result['updatedAt'] = utc()
        self.result['counts'] = {status: sum(x['status'] == status for x in self.result['checks']) for status in ('PASS', 'FAIL', 'SKIP', 'UNKNOWN_EFFECT')}
        # All payloads are constructed from whitelisted metadata. Guard against
        # accidentally adding a secret-bearing field during future maintenance.
        def validate(value):
            if isinstance(value, dict):
                for key, child in value.items():
                    if SECRET_KEY.search(key):
                        raise AcceptanceError('Secret-bearing evidence field is forbidden')
                    validate(child)
            elif isinstance(value, list):
                for child in value:
                    validate(child)
        validate(self.result)
        target = self.output / 'results.json'
        temporary = target.with_suffix('.json.tmp')
        temporary.write_text(json.dumps(self.result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        temporary.replace(target)

    def exit_code(self):
        statuses = {x['status'] for x in self.result['checks']}
        return 1 if statuses & {'FAIL', 'UNKNOWN_EFFECT'} else 2 if 'SKIP' in statuses or not statuses else 0


class OidcSessions:
    def __init__(self, browser, origin, config):
        self.browser, self.origin, self.config = browser, origin, config
        self.contexts, self.pages, self.authorization, self.identities = {}, {}, {}, {}

    def login(self, role, account):
        context = self.browser.new_context(viewport={'width': 1600, 'height': 1100}, locale='zh-CN')
        self.contexts[role] = context
        page = context.new_page()
        self.pages[role] = page
        def capture(request):
            if request.url.startswith(self.origin + '/api/'):
                header = request.headers.get('authorization', '')
                if header.startswith('Bearer '):
                    self.authorization[role] = header
        page.on('request', capture)
        page.goto(self.origin + '/#/studio', wait_until='domcontentloaded')
        page.get_by_role('button', name=re.compile('账户登录')).click()
        page.locator('#username').wait_for(timeout=60000)
        if not page.url.startswith(self.config['issuer'] + '/protocol/openid-connect/auth'):
            raise AcceptanceError('Login form is outside the explicitly trusted issuer')
        page.locator('#username').fill(account['username'])
        page.locator('#password').fill(account['password'])
        page.locator('#kc-login').click()
        page.wait_for_url(lambda value: str(value).startswith(self.origin + '/'), timeout=60000)
        page.wait_for_function("document.querySelector('.shell,.business-shell,.business-portal')!==null", timeout=60000)
        deadline = time.monotonic() + 30
        while role not in self.authorization and time.monotonic() < deadline:
            page.wait_for_timeout(100)
        if role not in self.authorization:
            raise AcceptanceError('No genuinely issued authorization observed after OIDC login')
        identity = self.request(role, 'GET', '/api/me')
        verify_identity(role, identity, self.config)
        self.identities[role] = identity
        return identity

    def response(self, role, method, path, body=None):
        if not path.startswith('/api/') or '://' in path:
            raise AcceptanceError('Only same-origin platform API paths are accepted')
        try:
            return self.contexts[role].request.fetch(self.origin + path, method=method, headers={'Authorization': self.authorization[role]}, data=body, timeout=300000, fail_on_status_code=False)
        except Exception:
            if method != 'GET':
                raise UnknownMutation('API mutation outcome is unknown; inspect before any retry') from None
            raise AcceptanceError('API read transport failed') from None

    def request(self, role, method, path, body=None):
        response = self.response(role, method, path, body)
        if response.status < 200 or response.status >= 300:
            raise AcceptanceError('API returned HTTP ' + str(response.status))
        try:
            return response.json() if response.status != 204 else None
        except Exception:
            if method != 'GET':
                raise UnknownMutation('API mutation response unreadable; inspect before retrying') from None
            raise AcceptanceError('API response is not readable JSON') from None

    def close(self):
        for context in self.contexts.values():
            context.close()
        self.authorization.clear()


class InstallerAPI:
    """Use the browser's current issued token, including OIDC refresh rotation."""
    def __init__(self, sessions, role, installer_module):
        self.sessions, self.role, self.module = sessions, role, installer_module

    def call(self, method, path, body=None, missing=False):
        try:
            response = self.sessions.response(self.role, method, path, body)
        except UnknownMutation:
            raise self.module.IndeterminateRequest('API mutation outcome unknown; no automatic replay') from None
        except Exception:
            raise self.module.InstallationError('API read transport failed') from None
        if response.status == 404 and missing:
            return None
        if response.status < 200 or response.status >= 300:
            raise self.module.InstallationError('API HTTP ' + str(response.status))
        try:
            return response.json() if response.status != 204 else None
        except Exception:
            error = self.module.InstallationError if method == 'GET' else self.module.IndeterminateRequest
            raise error('API response not readable; inspect before retrying a mutation') from None


def read_admin(path):
    try:
        text = Path(path).read_text(encoding='utf-8-sig')
        if Path(path).suffix.lower() == '.json':
            return pair(json.loads(text))
        values = {}
        for line in text.splitlines():
            fields = re.split(r'[:：=]', line.strip(), maxsplit=1)
            if len(fields) == 2:
                label = fields[0].strip()
                if label.startswith('平台') and any(word in label for word in ('账号', '用户名')):
                    values['username'] = fields[1].strip()
                elif label.startswith('平台') and '密码' in label:
                    values['password'] = fields[1].strip()
        return pair(values)
    except (OSError, ValueError):
        raise MissingInput('Actual platform administrator credentials were not found') from None


def bootstrap_values(path):
    try:
        values = {}
        for line in Path(path).read_text(encoding='utf-8-sig').splitlines():
            key, separator, value = line.partition('=')
            if separator and key.strip() in {'KC_BOOTSTRAP_ADMIN_USERNAME', 'KC_BOOTSTRAP_ADMIN_PASSWORD'}:
                values[key.strip()] = value.strip().strip('\"').strip("'")
        return pair({'username': values.get('KC_BOOTSTRAP_ADMIN_USERNAME'), 'password': values.get('KC_BOOTSTRAP_ADMIN_PASSWORD')})
    except OSError:
        raise MissingInput('Private local Keycloak bootstrap environment is unavailable') from None


def provision(sessions, config, bootstrap_file):
    """Only setup identities configure real IdP and platform directory accounts."""
    import httpx
    issuer = local_issuer(config['issuer'])
    base = issuer.removesuffix('/realms/uap')
    admin = sessions.identities.get('platformAdmin', {})
    verify_identity('platformAdmin', admin, config)
    bootstrap = bootstrap_values(bootstrap_file)
    with httpx.Client(timeout=30, trust_env=False, follow_redirects=False) as client:
        try:
            response = client.post(base + '/realms/master/protocol/openid-connect/token', data={'grant_type': 'password', 'client_id': 'admin-cli', **bootstrap})
            if response.status_code != 200:
                raise AcceptanceError('Local Keycloak management authentication failed')
            token = response.json()['access_token']
        except AcceptanceError:
            raise
        except Exception:
            raise AcceptanceError('Local Keycloak management authentication unavailable') from None
        client.headers['Authorization'] = 'Bearer ' + token
        def kc(method, path, body=None, params=None):
            try:
                result = client.request(method, base + '/admin/realms/uap' + path, json=body, params=params)
            except httpx.TransportError:
                if method != 'GET':
                    raise UnknownMutation('Local account provisioning outcome is unknown; query before retrying') from None
                raise AcceptanceError('Local account management read failed') from None
            if result.status_code not in {200, 201, 204}:
                raise AcceptanceError('Local account management HTTP ' + str(result.status_code))
            return result.json() if result.status_code == 200 else None
        for role, account in config['accounts'].items():
            if not account['username'].startswith('uap-accept-'):
                raise AcceptanceError('Provisioning may only manage dedicated uap-accept- accounts')
            rows = kc('GET', '/users', params={'username': account['username'], 'exact': 'true'})
            if not rows:
                kc('POST', '/users', {'username': account['username'], 'enabled': True, 'emailVerified': False,
                    'firstName': 'Synthetic', 'lastName': role, 'email': account['username'] + '@example.invalid',
                    'attributes': {'tenant_id': [config['tenantId']]}, 'credentials': [{'type': 'password', 'value': account['password'], 'temporary': False}]})
                rows = kc('GET', '/users', params={'username': account['username'], 'exact': 'true'})
            if len(rows) != 1 or rows[0].get('attributes', {}).get('tenant_id') != [config['tenantId']] or rows[0].get('enabled') is not True:
                raise AcceptanceError('Existing dedicated identity has unexpected tenant or state')
            identifier = quote(rows[0]['id'], safe='')
            # Complete the IdP's first-login profile only for dedicated synthetic
            # acceptance identities; never weaken the realm's profile policy.
            missing_profile = {key: value for key, value in {'firstName': 'Synthetic', 'lastName': role,
                'email': account['username'] + '@example.invalid'}.items() if not rows[0].get(key)}
            if missing_profile:
                kc('PUT', '/users/' + identifier, {**rows[0], **missing_profile})
            grants = kc('GET', '/users/' + identifier + '/role-mappings/realm')
            if any(row.get('name') == 'ADMIN' for row in grants):
                raise AcceptanceError('Dedicated acceptance identity must not be an administrator')
            if role.upper() not in {row['name'] for row in grants}:
                grant = kc('GET', '/roles/' + role.upper())
                kc('POST', '/users/' + identifier + '/role-mappings/realm', [grant])
            users = sessions.request('platformAdmin', 'GET', '/api/users')
            linked = [row for row in users if any(link.get('issuer') == issuer and link.get('externalSubject') == rows[0]['id'] for link in row.get('identities', []))]
            if len(linked) > 1:
                raise AcceptanceError('Dedicated identity has ambiguous platform directory bindings')
            if not linked:
                sessions.request('platformAdmin', 'POST', '/api/users', {'username': account['username'], 'displayName': '集中验收-' + role, 'roles': [role.upper()], 'identity': {'issuer': issuer, 'externalSubject': rows[0]['id']}})
            elif not linked[0].get('roles'):
                sessions.request('platformAdmin', 'PUT', '/api/users/' + quote(linked[0]['subject'], safe=''), {'expectedRevision': linked[0]['revision'], 'roles': [role.upper()], 'enabled': True})
            elif set(linked[0]['roles']) != {role.upper()} or linked[0].get('enabled') is not True:
                raise AcceptanceError('Existing acceptance directory account has unexpected grants')
        client.headers.pop('Authorization', None)


def assert_task(task, full, evidence, package, manifest, expected=None):
    if task.get('status') != 'COMPLETED' or full.get('status') != 'COMPLETED' or task.get('reportGenerationFailed') or not task.get('artifactId'):
        raise AcceptanceError('Business task did not finish with an archived report')
    binding = task.get('environmentBinding', {})
    for key in ('environmentId', 'appId', 'packageId', 'version', 'packageDigest', 'deploymentRevision', 'bindingKind'):
        if binding.get(key) != manifest.get('environment', {}).get(key):
            raise AcceptanceError('Task changed its trusted environment/deployment binding')
    if task.get('packageId') != package['id'] or task.get('version') != package['version'] or binding.get('packageDigest') != package['digest'] or full.get('snapshotId') != package['snapshotId']:
        raise AcceptanceError('Business task is not bound to the installed immutable package and snapshot')
    context = evidence.get('context', {})
    if evidence.get('packageDigest') != package['digest'] or evidence.get('snapshotId') != package['snapshotId'] or evidence.get('packageVersion') != package['version']:
        raise AcceptanceError('Report evidence does not bind the immutable package/snapshot')
    if evidence.get('sourceMode') != 'mock' or task.get('sourceMode') != 'mock' or not evidence.get('sources'):
        raise AcceptanceError('Mock source provenance is missing or inconsistent')
    if not SHA256.fullmatch(evidence.get('templateDigest', '')) or not evidence.get('assemblyManifest') or not evidence.get('resolvedDomainProfiles'):
        raise AcceptanceError('Report omitted template, assembly or domain-profile evidence')
    for key in ('environmentId', 'appId', 'deploymentRevision'):
        if context.get(key) != binding.get(key):
            raise AcceptanceError('Worker context and business task bindings differ')
    if package['id'].startswith('bank-') and not evidence.get('resolvedSemanticMappings'):
        raise AcceptanceError('Bank report omitted its locked semantic mapping evidence')
    skills = evidence.get('skillExecution', [])
    steps = [step for skill in skills for step in skill.get('steps', [])]
    if not skills or not steps or any(step.get('status') != 'COMPLETED' for step in steps):
        raise AcceptanceError('Executable SOP step evidence is missing or incomplete')
    result = full.get('result', {})
    if evidence.get('decisionsDigest') != checksum(result.get('decisions', [])) or evidence.get('resultDigest') != checksum(result):
        raise AcceptanceError('Archived report result/decision digest is inconsistent')
    if expected is not None:
        actual = {row.get('id'): row.get('status') for row in result.get('decisions', [])}
        if actual != expected['expectedDecisions']:
            raise AcceptanceError('Business decisions differ from the independent post-sync oracle')
        if not set(expected.get('requiredSkillIds', [])).issubset({row.get('skillId', row.get('id')) for row in skills}):
            raise AcceptanceError('Required reusable Skill was not executed')
        if not set(expected.get('requiredStepIds', [])).issubset({row.get('stepId') for row in steps}):
            raise AcceptanceError('Required SOP steps were not executed')
    return {'taskId': task['id'], 'artifactId': task['artifactId'], 'packageId': package['id'], 'version': package['version'], 'packageDigest': package['digest'], 'snapshotId': package['snapshotId'], 'evidenceDigest': checksum(evidence), 'sourceMode': 'mock', 'stepCount': len(steps)}


def wait_task(sessions, task, wait_seconds, poll_seconds=1):
    deadline = time.monotonic() + wait_seconds
    while task.get('status') in {'CREATED', 'QUEUED', 'RUNNING'} and time.monotonic() < deadline:
        time.sleep(min(poll_seconds, max(0, deadline - time.monotonic())))
        task = sessions.request('operator', 'GET', '/api/business/tasks/' + quote(task['id'], safe=''))
    return task


def execute_apps(sessions, installed, expected, report, wait_seconds):
    rows = installed.get('applications', [])
    if installed.get('status') != 'COMPLETED' or installed.get('failures') or {row.get('id') for row in rows} != APP_IDS:
        raise AcceptanceError('All eight installations must complete before business execution')
    visible = {row['id']: row for row in sessions.request('operator', 'GET', '/api/business/apps')}
    for package in rows:
        app_id = package['id']
        if app_id not in visible:
            report.record(app_id + '-business-execution', 'FAIL', 'Application absent from ordinary-user directory')
            continue
        manifest = sessions.request('operator', 'GET', '/api/business/apps/' + app_id)
        if manifest.get('version') != package['version'] or manifest.get('packageDigest') != package['digest']:
            report.record(app_id + '-business-execution', 'FAIL', 'Directory deployment does not match installed version; no task started')
            continue
        oracle = expected.get(app_id)
        body = {'prompt': '集中验收：分析合成业务事项，保留未知和来源边界。', 'inputs': oracle.get('inputs', {}) if oracle else {}}
        try:
            task = sessions.request('operator', 'POST', '/api/business/apps/' + app_id + '/tasks', body)
            # Save the identifier immediately, before polling, so a timeout can
            # be inspected without resubmitting the business intent.
            report.result['tasks'].append({'taskId': task['id'], 'packageId': app_id, 'status': task.get('status')})
            report.save()
            task = wait_task(sessions, task, wait_seconds)
            full = sessions.request('operator', 'GET', '/api/runs/' + quote(task['id'], safe=''))
            artifact = quote(task.get('artifactId') or 'missing', safe='')
            evidence = sessions.request('operator', 'GET', '/api/artifacts/' + artifact + '/evidence')
            html = sessions.response('operator', 'GET', '/api/artifacts/' + artifact)
            if html.status != 200 or 'text/html' not in html.headers.get('content-type', '') or not html.text().strip():
                raise AcceptanceError('Authorized user cannot retrieve the report HTML')
            summary = assert_task(task, full, evidence, package, manifest, oracle)
            summary['htmlDigest'] = hashlib.sha256(html.body()).hexdigest()
            report.result['tasks'][-1] = summary
            report.record(app_id + '-chain-and-evidence', 'PASS')
            report.record(app_id + '-independent-business-oracle', 'PASS' if oracle else 'SKIP', None if oracle else 'Independent post-sync Mock expectations not supplied')
        except UnknownMutation:
            report.record(app_id + '-business-execution', 'UNKNOWN_EFFECT', 'Task creation outcome unknown; no replay performed')
        except Exception as exc:
            report.record(app_id + '-business-execution', 'FAIL', type(exc).__name__)


def browser_checks(sessions, args, report):
    module = module_from(ROOT / 'studio/scripts/domain_assembly_browser_acceptance.py', 'iteration_browser_acceptance')
    settings = SimpleNamespace(output=str(report.output / 'browser'), url=args.url, headed=args.headed, browser_executable=args.browser_executable, profile_id='banking-service-domains', mapping_id='banking-core-to-standards', assembly_id='bank-credit-materials-1-1-0', historical_task=args.historical_task, historical_version=args.historical_version)
    suite = module.Acceptance(settings)
    suite.pages, suite.contexts, suite.authorization = sessions.pages, sessions.contexts, sessions.authorization
    suite.run_check('fixed-reviewed-domain-references', suite.reference_fixtures)
    profile = suite.run_check('profile-form-and-author-review-boundary', lambda: suite.create_asset('profile'))
    mapping = suite.run_check('mapping-form-retains-business-review-state', lambda: suite.create_asset('mapping'))
    reviewed = profile and suite.run_check('independent-profile-review-and-immutability', lambda: suite.review_asset('profile'))
    if mapping:
        suite.run_check('technical-review-does-not-approve-business-semantics', lambda: suite.review_asset('mapping'))
    if reviewed and suite.run_check('sop-canvas-form-json-same-definition', suite.sop_fixture):
        suite.run_check('installation-parameter-substitution-forms', suite.installation_forms)
    elif not reviewed:
        suite.record('sop-and-installation-forms', 'SKIP', 'Independent profile review did not complete')
    suite.run_check('ordinary-user-cannot-enter-build-workbench', suite.operator_boundary)
    if args.historical_task:
        suite.run_check('historical-task-binding-request', suite.historical_binding)
    else:
        suite.record('historical-task-binding', 'SKIP', 'Supply a retained task id and original package version')
    for check in suite.checks:
        report.record('browser-' + check['name'], check['status'], check.get('detail'))


def run(args):
    origin = single_origin(args.url)
    report = Evidence(args.output)
    if not args.execute:
        report.record('live-execution', 'SKIP', 'Prepared only; --execute was not selected')
        return report.exit_code()
    if Path(args.accounts_file).resolve().is_relative_to(report.output):
        raise AcceptanceError('Private accounts must stay outside archived acceptance evidence')
    try:
        expected, expected_digest = expectations(args.mock_expectations)
    except MissingInput:
        report.record('independent-mock-oracle-input', 'SKIP', 'Independent post-sync expectation file is missing or incomplete')
        expected, expected_digest = {}, None
    report.result['mockExpectationsDigest'] = expected_digest
    try:
        if Path(args.accounts_file).exists():
            config = load_accounts(args.accounts_file)
        elif args.provision_local:
            issuer = local_issuer(args.issuer)
            if not args.tenant_id:
                raise MissingInput('Explicit tenant id is required for local account provisioning')
            suffix = uuid.uuid4().hex[:10]
            config = validate_accounts({'issuer': issuer, 'tenantId': args.tenant_id, 'accounts': {role: {'username': 'uap-accept-' + role + '-' + suffix, 'password': secrets.token_urlsafe(32)} for role in ROLES}})
        else:
            raise MissingInput('Three real role accounts have not been configured')
    except MissingInput:
        report.record('real-role-accounts', 'SKIP', 'Configure private builder/reviewer/operator accounts or explicitly provision the local realm')
        return report.exit_code()
    from playwright.sync_api import sync_playwright
    installer_module = module_from(ROOT / 'scripts/install_domain_assets.py', 'iteration_domain_installer')
    with sync_playwright() as playwright:
        options = {'headless': not args.headed}
        if args.browser_executable:
            options['executable_path'] = args.browser_executable
        else:
            options['channel'] = 'chrome'
        browser = playwright.chromium.launch(**options)
        sessions = OidcSessions(browser, origin, config)
        try:
            if args.provision_local:
                local_issuer(config['issuer'])
                admin = read_admin(args.admin_credentials_file)
                sessions.login('platformAdmin', admin)
                # Save generated passwords privately before the first mutation,
                # allowing investigation after an unknown provisioning outcome.
                if not Path(args.accounts_file).exists():
                    private_write(args.accounts_file, config)
                provision(sessions, config, args.bootstrap_env)
                report.record('dedicated-real-role-provisioning', 'PASS')
            for role in ROLES:
                identity = sessions.login(role, config['accounts'][role])
                report.record(role + '-real-oidc-role', 'PASS', verify_identity(role, identity, config))
            verify_distinct({role: sessions.identities[role] for role in ROLES})
            report.record('three-independent-real-identities', 'PASS')
            builder = InstallerAPI(sessions, 'builder', installer_module)
            reviewer = InstallerAPI(sessions, 'reviewer', installer_module)
            installer = installer_module.Installer(builder, reviewer, domains_root=args.domains_root, output=report.output / 'installation.json', wait_seconds=args.wait_seconds)
            installed = installer.install(deploy_environment=args.environment if args.deploy else None)
            if installed.get('status') != 'COMPLETED' or installed.get('failures'):
                raise AcceptanceError('Installation failed; no business task or browser fixture executed')
            report.record('eight-application-installation', 'PASS')
            execute_apps(sessions, installed, expected, report, args.wait_seconds)
            browser_checks(sessions, args, report)
        except MissingInput:
            report.record('required-real-input', 'SKIP', 'Required protected identity input is unavailable')
        except UnknownMutation:
            report.record('live-mutation', 'UNKNOWN_EFFECT', 'Inspect retained identifiers and source state before retrying')
        except Exception as exc:
            # Do not serialize exception strings: browser/API errors can contain
            # URLs, filled values and sensitive business response content.
            report.record('live-iteration-acceptance', 'FAIL', type(exc).__name__)
        finally:
            sessions.close()
            browser.close()
            report.result['completedAt'] = utc()
            report.save()
    return report.exit_code()


def main():
    runtime = ROOT.parent / 'runtime/keycloak-local'
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--execute', action='store_true')
    parser.add_argument('--url', default='http://127.0.0.1:5173')
    parser.add_argument('--accounts-file', required=True)
    parser.add_argument('--mock-expectations')
    parser.add_argument('--domains-root', default=str(ROOT / 'domains'))
    parser.add_argument('--output', required=True)
    parser.add_argument('--browser-executable')
    parser.add_argument('--headed', action='store_true')
    parser.add_argument('--wait-seconds', type=float, default=900)
    parser.add_argument('--deploy', action='store_true')
    parser.add_argument('--environment')
    parser.add_argument('--historical-task')
    parser.add_argument('--historical-version')
    parser.add_argument('--provision-local', action='store_true')
    parser.add_argument('--issuer', default='http://localhost:8180/realms/uap')
    parser.add_argument('--tenant-id')
    parser.add_argument('--bootstrap-env', default=str(runtime / 'keycloak-bootstrap.env'))
    parser.add_argument('--admin-credentials-file', default=str(runtime / 'local-login-credentials.txt'))
    args = parser.parse_args()
    if args.deploy != bool(args.environment):
        parser.error('--deploy and an explicit --environment must be supplied together')
    if args.historical_task and not args.historical_version:
        parser.error('--historical-version is required for historical task assertions')
    if not 1 <= args.wait_seconds <= 3600:
        parser.error('--wait-seconds must be between 1 and 3600')
    try:
        code = run(args)
    except Exception as exc:
        print(json.dumps({'status': 'FAILED', 'errorType': type(exc).__name__}))
        code = 1
    raise SystemExit(code)


if __name__ == '__main__':
    main()
