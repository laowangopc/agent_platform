#!/usr/bin/env python3
"""Evaluation layer 2: the domain applications' deterministic execution cases through Core's assembly evaluation.

  eval_domains.py --env-file ENV --admin-username NAME --admin-password-file FILE --output NEW_DIR
                  [--studio http://localhost:8080] [--identity http://localhost:8180/realms/uap]

Runs on a mock-mode deployment (UAP_DATA_MODE=mock: Mock bank source and banking extension) whose first administrator
was created with `uapctl create-admin`. Every step uses the real public APIs and gates; nothing is faked:
  1. the administrator signs in (Authorization Code + PKCE; a temporary password is replaced);
  2. a separate reviewer is created in this deployment's Keycloak and in the platform with only the REVIEWER role,
     so asset reviews are made by a different real identity (self-review is refused by Core);
  3. platform/banking/install.py --stage ontology has Core validate the banking reference ontology and the reviewer
     release it (the banking foundation references it); --stage connections creates the versioned Mock connections;
  4. platform/scripts/install_domain_assets.py reviews the domain assets, publishes the foundations, then seals,
     evaluates (POST /api/package-assemblies/{id}/evaluate) and publishes every application;
  5. each application's assembly must be EVALUATED-and-PUBLISHED with every case passing and the published digest
     equal to the evaluated candidate.

No model is called: the cases are deterministic (`mode: deterministic`), and the result says
modelAnswerQualityQualified=false. Passwords and tokens stay in memory or in --work files (mode 0600); the evidence
in --output contains neither, and is checked for them before the tool ends.
"""
from __future__ import annotations

import argparse
import json
import os
import secrets
import subprocess
import sys
import threading
import time
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
PLATFORM = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
import oidc_signin  # noqa: E402

DOMAINS = ('banking', 'manufacturing', 'human-resources')
DEFAULT_DOMAINS = DOMAINS
# The domain version installed and evaluated: the current one in domains/manifest.json (install_domain_assets.py reads it).
DOMAIN_VERSION = json.loads((PLATFORM / 'domains' / 'manifest.json').read_text(encoding='utf-8'))['version']
REVIEWER = 'eval-reviewer'


def env_values(path: Path) -> dict:
    values = {}
    for line in path.read_text(encoding='utf-8').splitlines():
        if line and not line.lstrip().startswith('#') and '=' in line:
            key, value = line.split('=', 1)
            values[key.strip()] = value.strip()
    return values


def private_file(path: Path, text: str) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w', encoding='utf-8') as stream:
        stream.write(text)


class Evaluation:
    def __init__(self, args):
        self.args = args
        self.env = Path(args.env_file).expanduser().resolve(strict=True)
        self.values = env_values(self.env)
        if self.values.get('UAP_DATA_MODE') != 'mock':
            raise SystemExit('ERROR: domain evaluation runs only on a mock-mode deployment (UAP_DATA_MODE=mock)')
        self.out = Path(args.output).expanduser().absolute()
        if self.out.exists():
            raise SystemExit('ERROR: --output must be a new directory')
        self.out.mkdir(parents=True)
        self.work = self.out.parent / (self.out.name + '.work')
        self.work.mkdir(mode=0o700)
        os.environ.setdefault('UAP_SECRETS_DIR', str(self.env) + '.secrets')
        files = ['deploy/compose.yaml', 'deploy/compose.mock.yaml', 'deploy/compose.banking.yaml']
        self.compose = ['docker', 'compose', '--env-file', str(self.env)] + [x for f in files for x in ('-f', str(PLATFORM / f))]
        self.secrets: list[str] = []
        self.declared = {}  # application id -> number of executionTests in its checked-in definition
        self.app_domain = {}
        for domain in args.domains:
            for path in (PLATFORM / 'domains' / domain / DOMAIN_VERSION / 'applications').glob('*.json'):
                definition = json.loads(path.read_text(encoding='utf-8'))
                self.declared[definition['id']] = len(definition.get('executionTests', []))
                self.app_domain[definition['id']] = domain
        self.expected = len(self.declared)
        self.passwords: dict[str, str] = {}
        self.steps: list[dict] = []

    # ---- helpers -------------------------------------------------------------------------------------------------
    def keep_secret(self, value: str) -> str:
        if value:
            self.secrets.append(value)
        return value

    def step(self, name, ok, detail=None):
        self.steps.append({'step': name, 'status': 'PASS' if ok else 'FAIL', **({'detail': detail} if detail is not None else {})})
        print('%s %s' % ('PASS' if ok else 'FAIL', name), flush=True)
        if not ok:
            raise RuntimeError(name + ' failed')

    def keycloak(self, *command, stdin=None):
        result = subprocess.run(self.compose + ['exec', '-T', 'keycloak', *command], input=stdin, capture_output=True, text=True)
        if result.returncode:
            raise RuntimeError('Keycloak command failed: ' + (result.stderr.strip().splitlines() or ['unknown error'])[-1][:300])
        return result.stdout

    def login(self, username, password):
        result = oidc_signin.sign_in(self.args.studio, self.args.identity, username, password)
        self.passwords[username] = self.keep_secret(result['password'])
        if result['changed']:  # the replaced password is the only valid one now: keep it privately for later runs
            path = self.work / (username + '.password')
            path.unlink(missing_ok=True)
            private_file(path, result['password'] + '\n')
        return self.keep_secret(result['token']), result['claims']

    def api(self, token, method, path, body=None):
        import urllib.error
        import urllib.request
        request = urllib.request.Request(self.args.studio + path, data=json.dumps(body).encode() if body is not None else None, method=method,
                                         headers={'Authorization': 'Bearer ' + token, **({'Content-Type': 'application/json'} if body is not None else {})})
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=60) as response:
                return response.status, json.loads(response.read() or b'null')
        except urllib.error.HTTPError as error:
            text = error.read().decode('utf-8', 'replace')
            try:
                return error.code, json.loads(text)
            except ValueError:
                return error.code, {'raw': text[:300]}

    def tool(self, label, argv, tokens):
        env = dict(os.environ, UAP_CORE_URL=self.args.studio, UAP_ACCESS_TOKEN=tokens[0], UAP_REVIEWER_ACCESS_TOKEN=tokens[1],
                   BANKING_MOCK_TOKEN=self.values.get('BANKING_MOCK_TOKEN', ''), UAP_ENVIRONMENT_ID=self.values.get('UAP_ENVIRONMENT_ID', ''),
                   NO_PROXY='*', no_proxy='*')
        result = subprocess.run([sys.executable, *map(str, argv)], env=env, capture_output=True, text=True, timeout=self.args.timeout)
        log = '$ %s\nexit %d\n--- stdout\n%s\n--- stderr\n%s' % (' '.join(map(str, argv)), result.returncode, result.stdout[-20000:], result.stderr[-20000:])
        (self.out / (label + '.log')).write_text(log, encoding='utf-8')
        return result

    # ---- steps -------------------------------------------------------------------------------------------------
    def reviewer(self, admin_token, issuer):
        kcadm, config = '/opt/keycloak/bin/kcadm.sh', '/tmp/uap-eval-kcadm.config'
        self.keycloak('bash', '-c', f'read -r secret; {kcadm} config credentials --config {config} --server http://127.0.0.1:8080 --realm master '
                      f'--user "$KC_BOOTSTRAP_ADMIN_USERNAME" --password "$secret" >/dev/null',
                      stdin=self.keep_secret(self.values.get('UAP_KEYCLOAK_ADMIN_PASSWORD', '')) + '\n')
        try:
            if json.loads(self.keycloak(kcadm, 'get', 'users', '--config', config, '-r', 'uap', '-q', 'exact=true', '-q', 'username=' + REVIEWER) or '[]'):
                raise RuntimeError('The evaluation reviewer already exists; evaluate on a fresh deployment')
            user = {'username': REVIEWER, 'enabled': True, 'firstName': 'Eval', 'lastName': 'Reviewer',
                    'attributes': {'tenant_id': [self.args.tenant]}, 'requiredActions': ['UPDATE_PASSWORD']}
            self.keycloak(kcadm, 'create', 'users', '--config', config, '-r', 'uap', '-f', '-', stdin=json.dumps(user))
            external = json.loads(self.keycloak(kcadm, 'get', 'users', '--config', config, '-r', 'uap', '-q', 'exact=true', '-q', 'username=' + REVIEWER))[0]['id']
            password = self.keep_secret(secrets.token_urlsafe(18))
            self.keycloak('bash', '-c', f'read -r secret; {kcadm} set-password --config {config} -r uap --userid {external} --new-password "$secret" --temporary',
                          stdin=password + '\n')
        finally:
            subprocess.run(self.compose + ['exec', '-T', 'keycloak', 'rm', '-f', config], capture_output=True)
        status, created = self.api(admin_token, 'POST', '/api/users', {'username': REVIEWER, 'displayName': '评测复核人', 'roles': ['REVIEWER'],
                                                                       'identity': {'issuer': issuer, 'externalSubject': external}})
        self.step('reviewer-registered-with-reviewer-role-only', status in (200, 201) and created.get('roles') == ['REVIEWER'],
                  {'status': status, 'roles': created.get('roles') if isinstance(created, dict) else None})
        token, claims = self.login(REVIEWER, password)
        return token, claims

    def write_credentials(self, path):
        """Fresh tokens for both identities, replaced atomically in a 0600 file (never printed or put in evidence)."""
        value = json.dumps({'accessToken': self.login(self.args.admin_username, self.passwords[self.args.admin_username])[0],
                            'reviewerAccessToken': self.login(REVIEWER, self.passwords[REVIEWER])[0]})
        temporary = path.with_name(path.name + '.tmp')
        temporary.unlink(missing_ok=True)
        private_file(temporary, value)
        os.replace(temporary, path)

    def refresh_credentials(self, path, stop, interval=120):
        while not stop.wait(interval):
            try:
                self.write_credentials(path)
            except Exception as error:  # the next request fails visibly with 401; keep trying
                print('WARN credential refresh failed: ' + type(error).__name__, flush=True)

    @staticmethod
    def case_summary(case):
        """One evaluation case: pass/fail, the decisions that differ (ids and status values only) and the failed
        assertions (path, operator, expected). Actual assertion values and object content are not recorded."""
        expected, actual = case.get('expectedDecisions') or {}, case.get('actualDecisions') or {}
        return {'runId': case.get('runId'), 'mode': case.get('mode'), 'passed': case.get('passed'),
                'error': {k: (case.get('error') or {}).get(k) for k in ('code', 'message')} if isinstance(case.get('error'), dict) else None,
                'decisionDifferences': {key: {'expected': expected.get(key), 'actual': actual.get(key)}
                                        for key in sorted(set(expected) | set(actual)) if expected.get(key) != actual.get(key)},
                'failedAssertions': [{k: a.get(k) for k in ('path', 'operator', 'expected')} for a in case.get('assertions', [])
                                     if isinstance(a, dict) and a.get('passed') is not True]}

    def diagnose(self, token, application):
        """Read-only: why a failed application stopped. Status and error codes only, never object content."""
        assembly_id = application + '-' + DOMAIN_VERSION.replace('.', '-')
        status, assembly = self.api(token, 'GET', '/api/package-assemblies/' + assembly_id)
        evaluation = (assembly.get('evaluation') or {}) if status == 200 and isinstance(assembly, dict) else {}
        row = {'applicationId': application, 'assemblyHttpStatus': status, 'assemblyStatus': assembly.get('status') if isinstance(assembly, dict) else None,
               'evaluationError': {k: (evaluation.get('error') or {}).get(k) for k in ('code', 'message')} if evaluation.get('error') else None,
               'evaluatedAt': evaluation.get('evaluatedAt'), 'evaluationValid': evaluation.get('valid'),
               'candidateDigestMatchesAssembly': evaluation.get('candidateDigest') == (assembly.get('digest') if isinstance(assembly, dict) else None),
               'cases': [self.case_summary(case) for case in evaluation.get('caseResults', []) if isinstance(case, dict)]}
        snapshot = evaluation.get('snapshotId')
        if snapshot:
            status, body = self.api(token, 'GET', '/api/snapshots/' + snapshot)
            body = body if isinstance(body, dict) else {}
            row['snapshot'] = {'httpStatus': status, 'status': body.get('status'), 'errorCode': (body.get('error') or {}).get('code'),
                               'createdAt': body.get('createdAt')}
        return row

    def applications(self, admin_token, report):
        results = []
        for app in report.get('applications', []):
            status, assembly = self.api(admin_token, 'GET', '/api/package-assemblies/' + app['assemblyId'])
            evaluation = assembly.get('evaluation', {}) if status == 200 else {}
            cases = evaluation.get('caseResults', [])
            row = {'id': app['id'], 'version': app['version'], 'status': app['status'], 'assemblyStatus': assembly.get('status'),
                   'cases': [{'runId': c.get('runId'), 'mode': c.get('mode'), 'passed': c.get('passed'),
                              'assertionsPassed': sum(1 for a in c.get('assertions', []) if a.get('passed') is True),
                              'assertionsTotal': len(c.get('assertions', []))} for c in cases],
                   'declaredCases': self.declared.get(app['id'], 0),
                   'casesPassed': sum(1 for c in cases if c.get('passed') is True), 'casesTotal': len(cases),
                   'evaluationValid': evaluation.get('valid'), 'candidateDigestMatchesPublished': evaluation.get('candidateDigest') == app['digest'],
                   'modelAnswerQualityQualified': evaluation.get('modelAnswerQualityQualified')}
            row['passed'] = (row['status'] == 'PUBLISHED' and row['casesTotal'] > 0 and row['casesPassed'] == row['casesTotal'] == row['declaredCases']
                             and row['evaluationValid'] is True and row['candidateDigestMatchesPublished'] and row['modelAnswerQualityQualified'] is False)
            results.append(row)
        return results

    def run(self):
        admin_password = Path(self.args.admin_password_file).read_text(encoding='utf-8').strip()
        self.keep_secret(admin_password)
        admin_token, claims = self.login(self.args.admin_username, admin_password)
        self.step('administrator-signed-in', claims.get('tenant_id') == self.args.tenant, {'tenant': claims.get('tenant_id')})
        reviewer_token, reviewer_claims = self.reviewer(admin_token, claims.get('iss'))
        self.step('reviewer-signed-in-as-a-different-identity', reviewer_claims.get('sub') != claims.get('sub')
                  and reviewer_claims.get('tenant_id') == self.args.tenant)
        tokens = (admin_token, reviewer_token)
        if 'banking' in self.args.domains:
            # The banking foundation references the banking reference ontology: validated by Core, reviewed by the
            # separate reviewer identity, released (banking/install.py --stage ontology).
            result = self.tool('banking-ontology', [PLATFORM / 'banking/install.py', '--stage', 'ontology'], tokens)
            self.step('banking-ontology-validated-and-released-by-the-reviewer', result.returncode == 0 and json.loads(result.stdout).get('status') == 'RELEASED')
        result = self.tool('mock-connections', [PLATFORM / 'banking/install.py', '--stage', 'connections'], tokens)
        self.step('mock-connections-created', result.returncode == 0)
        # One installer run per application. Access tokens live five minutes and one application can take longer on a
        # small host, so the installer re-reads a private credentials file before every request while a background
        # thread signs both identities in again every two minutes. The installer is idempotent: released assets and
        # published packages are compared and reused, never overwritten.
        report = {'status': 'COMPLETED', 'applications': [], 'failures': []}
        credentials = self.work / 'credentials.json'
        self.write_credentials(credentials)
        stop = threading.Event()
        refresher = threading.Thread(target=self.refresh_credentials, args=(credentials, stop), daemon=True)
        refresher.start()
        try:
            for domain in self.args.domains:
                for application in sorted(a for a, d in self.app_domain.items() if d == domain):
                    install_report = self.work / ('install-' + application + '.json')
                    result = self.tool('install-' + application, [PLATFORM / 'scripts/install_domain_assets.py', '--output', install_report,
                                                                  '--domains', domain, '--application', application, '--credentials-file', credentials,
                                                                  '--wait-seconds', str(self.args.timeout)], ('', ''))
                    part = json.loads(install_report.read_text(encoding='utf-8')) if install_report.is_file() else {}
                    report['applications'] += part.get('applications', [])
                    report['failures'] += part.get('failures', []) or ([] if result.returncode == 0 else [{'applicationId': application, 'reason': 'installer exit %d' % result.returncode}])
                    print('%s install %s' % ('PASS' if result.returncode == 0 and part.get('status') == 'COMPLETED' else 'FAIL', application), flush=True)
        finally:
            stop.set()
            refresher.join(timeout=60)
        diagnostics = []
        if report['failures']:
            report['status'] = 'FAILED'
            token = self.login(self.args.admin_username, self.passwords[self.args.admin_username])[0]
            diagnostics = [self.diagnose(token, f['applicationId']) for f in report['failures'] if f.get('applicationId')]
        self.step('domain-applications-installed', report['status'] == 'COMPLETED',
                  {'status': report['status'], 'failures': report['failures'], 'diagnostics': diagnostics})
        admin_token, _ = self.login(self.args.admin_username, self.passwords[self.args.admin_username])
        apps = self.applications(admin_token, report)
        self.step('every-application-evaluated-and-published', len(apps) == self.expected and all(a['passed'] for a in apps),
                  {'applications': len(apps), 'casesPassed': sum(a['casesPassed'] for a in apps), 'casesTotal': sum(a['casesTotal'] for a in apps)})
        return apps

    def execute(self) -> int:
        self.started = time.time()
        apps, error = [], None
        try:
            apps = self.run()
        except Exception as exc:  # the report records how far it got
            error = type(exc).__name__ + ': ' + str(exc)[:400]
        evidence = {'kind': 'DOMAIN_EXECUTION_EVALUATION', 'classification': 'SYNTHETIC_DETERMINISTIC_MOCK_SOURCE',
                    'scope': 'Deterministic execution cases of the checked-in domain applications through Core assembly evaluation on a '
                             'mock-mode deployment; no model call; not business acceptance; model answer quality not qualified',
                    'environmentId': self.values.get('UAP_ENVIRONMENT_ID'), 'steps': self.steps, 'applications': apps,
                    'casesPassed': sum(a['casesPassed'] for a in apps), 'casesTotal': sum(a['casesTotal'] for a in apps),
                    'error': error, 'passed': error is None and len(apps) == self.expected and all(a['passed'] for a in apps)}
        (self.out / 'domain-evaluation.json').write_text(json.dumps(evidence, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        leaked = sorted({p.name for p in self.out.iterdir() if p.is_file() for s in self.secrets if len(s) >= 8 and s in p.read_text(encoding='utf-8', errors='replace')})
        if leaked:
            evidence['passed'] = False
            print('FAIL evidence contains a secret value: ' + ', '.join(leaked))
        print(json.dumps({'report': str(self.out / 'domain-evaluation.json'), 'passed': evidence['passed'], 'casesPassed': evidence['casesPassed'],
                          'casesTotal': evidence['casesTotal'], 'error': error}, ensure_ascii=False))
        return 0 if evidence['passed'] else 1


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--env-file', required=True)
    parser.add_argument('--admin-username', required=True)
    parser.add_argument('--admin-password-file', required=True, help='Temporary password file written by uapctl create-admin')
    parser.add_argument('--tenant', required=True)
    parser.add_argument('--output', required=True, help='New evidence directory (a sibling <name>.work directory holds private files)')
    parser.add_argument('--studio', default='http://localhost:8080')
    parser.add_argument('--identity', default='http://localhost:8180/realms/uap')
    parser.add_argument('--timeout', type=int, default=1800)
    parser.add_argument('--domains', nargs='+', choices=DOMAINS, default=list(DEFAULT_DOMAINS),
                        help='Domains to install and evaluate (default: all three)')
    return Evaluation(parser.parse_args(argv)).execute()


if __name__ == '__main__':
    sys.exit(main())
