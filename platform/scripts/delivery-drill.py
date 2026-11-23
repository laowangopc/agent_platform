#!/usr/bin/env python3
"""Delivery drill: install an offline candidate bundle on a drill deployment and record what actually happened.

  delivery-drill.py --env-file DRILL_ENV --bundle CANDIDATE_BUNDLE --work NEW_DIR --output NEW_EVIDENCE_DIR
                    [--upgrade-bundle CANDIDATE_BUNDLE] [--schema-compatibility-reviewed] [--host localhost]

Every step runs the bundle's own ./uapctl, the tooling a customer receives:
  offline-install                 offline-import --candidate, up, health, every container on a bundle image
  admin-login                     create-admin, then a real Authorization Code + PKCE sign-in carrying tenant_id
  api-v1                          /api/v1 catalogue, channel registration, unauthenticated and wrong-principal denial
  object-storage-least-privilege  the Worker's application identity can put/get but not delete or create buckets
  backup-restore                  backup, change data, restore into a new project, recovery-check, change is absent
  upgrade                         fresh backup, upgrade-check, upgrade --drill, health, data preserved
  rollback                        rollback of the upgrade into a new project, recovery-check, original volumes kept

The result is a DEPLOYMENT_ACCEPTANCE record (simulated:false) with each observation's actual and expected value
and SHA256-hashed evidence files, the input to `release-gate.py --profile platform --operations`. A failed step is
recorded as such and the drill continues collecting evidence. Only deployments whose Compose project and
UAP_ENVIRONMENT_ID both contain a complete `drill` segment are accepted. No model is called; no image is pulled.
Backups go to --work: they contain password hashes and business data and never enter the evidence directory.
Drill projects are stopped at the end; their volumes are kept for inspection (remove them with docker volume rm).
"""
from __future__ import annotations
import argparse
import base64
import hashlib
import html
import importlib.util
import json
import os
import re
import secrets
import subprocess
import sys
import time
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path

# The drill runs from inside a bundle that is verified file by file: never write __pycache__ into it.
sys.dont_write_bytecode = True
os.environ['PYTHONDONTWRITEBYTECODE'] = '1'
SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))
from release_common import file_sha, new_output, save, utc  # noqa: E402

STEPS = ('offline-install', 'admin-login', 'api-v1', 'object-storage-least-privilege', 'backup-restore', 'upgrade', 'rollback')
DRILL_SEGMENT = re.compile(r'(?:^|[-_])drill(?:$|[-_])')
ONE_SHOT = {'storage-init', 'db-bootstrap'}
WORKER_STATE_STORES = 6  # uap_worker.state_import.registered_stores()


def load_deploy_tool():
    spec = importlib.util.spec_from_file_location('uap_deploy_tool_for_drill', SCRIPTS / 'deploy_tool.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


deploy_tool = load_deploy_tool()

STORAGE_PROBE = r'''
import uap_worker  # loads the Docker secret files, exactly as the Worker process does
import json, os, boto3
from botocore.config import Config
ca = os.environ.get('UAP_S3_CA_FILE', '')
verify = ca if ca and os.path.isfile(ca) and os.path.getsize(ca) > 0 else None
c = boto3.client('s3', endpoint_url=os.environ['UAP_S3_ENDPOINT'], verify=verify, aws_access_key_id=os.environ['UAP_S3_ACCESS_KEY'],
                 aws_secret_access_key=os.environ['UAP_S3_SECRET_KEY'], region_name=os.environ.get('UAP_S3_REGION', 'us-east-1'),
                 config=Config(s3={'addressing_style': 'path'}))
bucket, mode, key = os.environ['UAP_S3_BUCKET'], os.environ['DRILL_MODE'], os.environ['DRILL_KEY']
def denied(fn):
    try:
        fn(); return False
    except Exception as error:
        return getattr(error, 'response', {}).get('Error', {}).get('Code') == 'AccessDenied'
result = {}
if mode == 'probe':
    c.put_object(Bucket=bucket, Key=key, Body=b'uap-delivery-drill')
    result['readBack'] = c.get_object(Bucket=bucket, Key=key)['Body'].read().decode()
    result['createBucketDenied'] = denied(lambda: c.create_bucket(Bucket='uap-drill-not-allowed'))
    result['deleteBucketDenied'] = denied(lambda: c.delete_bucket(Bucket=bucket))
    result['deleteObjectDenied'] = denied(lambda: c.delete_object(Bucket=bucket, Key=key))
    result['rootCredentialAbsent'] = not any(name.startswith('MINIO_ROOT') for name in os.environ) and not os.path.exists('/run/secrets/UAP_MINIO_PASSWORD')
elif mode == 'put':
    c.put_object(Bucket=bucket, Key=key, Body=b'x'); result['put'] = True
else:
    keys = [o['Key'] for o in c.list_objects_v2(Bucket=bucket, Prefix=key).get('Contents', [])]
    result['present'] = key in keys
print(json.dumps(result))
'''


JOURNAL_PROBE = r'''
import uap_worker  # loads the Docker secret files, exactly as the Worker process does
import json, sys
from uap_worker.harness import store
context = {'tenantId': 'drill', 'subject': 'drill-admin', 'runId': 'drill-upgrade-probe', 'snapshotId': 'drill', 'snapshotDigest': 'd' * 64}
if sys.argv[1] == 'write':
    store.register({'context': context, 'package': {'id': 'drill', 'version': '1'}, 'objects': []})
    store.event(context, 'probe', 'drill', {'written': 'before-upgrade'})
print(json.dumps([event['data'] for event in store.events(context)['events']]))
'''


# A workbench tenant (assets and an encrypted credential) written by the installed Worker must be readable after the
# upgrade; from this release on it moves from the tenant's SQLite file into its PostgreSQL schema on first open.
WORKBENCH_PROBE = r'''
import uap_worker  # loads the Docker secret files, exactly as the Worker process does
import json, os, sys
from pathlib import Path
from integration_mvp.store import Store
root = Path(os.environ['UAP_WORKBENCH_DATA_ROOT']) / 'drill-probe'  # not a tenant key: never routed to a caller
target, secret = 'https://drill.invalid', 'drill-probe-' + 'synthetic-value'
with Store(root) as store:
    if sys.argv[1] == 'write':
        store.put_asset('model', 'drill-probe', {'status': 'DRAFT', 'written': 'before-upgrade'})
        store.put_credential('drill-probe', {'purpose': 'business', 'allowedTarget': target, 'expiryKnown': False}, secret)
    asset = store.get_asset('model', 'drill-probe', '1')
    readable = store.resolve_credential({'id': 'drill-probe', 'version': '1'}, target, 'business') == secret
    print(json.dumps({'written': asset['config']['written'], 'credentialReadable': readable,
                      'backend': 'postgres' if getattr(store, '_pg', False) else 'sqlite'}))
'''


def has_worker_state_db(bundle):
    return 'UAP_WORKER_STATE_DSN' in (bundle / 'deploy' / 'compose.yaml').read_text(encoding='utf-8')


def has_observability(bundle):
    return (bundle / 'deploy' / 'compose.observability.yaml').is_file()


# Inside the Worker container: the internal metrics endpoints answer (Core's management port, both Worker processes).
METRICS_PROBE = r'''
import json, urllib.request
def ok(url):
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            return response.status == 200 and b'# TYPE' in response.read()
    except Exception:
        return False
print(json.dumps({'core': ok('http://core:9464/actuator/prometheus'), 'worker': ok('http://127.0.0.1:9464/metrics'),
                  'temporal-worker': ok('http://temporal-worker:9464/metrics')}))
'''


def has_workbench_postgres(bundle):
    return 'UAP_WORKBENCH_RUN_LEASE_SECONDS' in (bundle / 'deploy' / 'compose.yaml').read_text(encoding='utf-8')


class Drill:
    def __init__(self, args):
        self.args = args
        self.bundle = self.bundle_root(args.bundle)
        self.upgrade_bundle = self.bundle_root(args.upgrade_bundle) if args.upgrade_bundle else self.bundle
        self.env = Path(args.env_file).expanduser().resolve(strict=True)
        _, self.values = deploy_tool.env_file(self.env)
        self.project = self.values.get('COMPOSE_PROJECT_NAME', '')
        if not DRILL_SEGMENT.search(self.project) or not DRILL_SEGMENT.search(self.values.get('UAP_ENVIRONMENT_ID', '')):
            raise SystemExit('ERROR: the drill only runs on deployments whose COMPOSE_PROJECT_NAME and UAP_ENVIRONMENT_ID both contain a drill segment')
        self.manifest = json.loads((self.bundle / 'manifest.json').read_text(encoding='utf-8'))
        self.upgrade_manifest = json.loads((self.upgrade_bundle / 'manifest.json').read_text(encoding='utf-8'))
        for manifest in (self.manifest, self.upgrade_manifest):
            if manifest.get('type') != 'uap-offline-candidate-images':
                raise SystemExit('ERROR: drills use offline candidate bundles (offline-export-candidate)')
        self.image_ids = sorted(i['id'] for i in self.manifest['images'])
        self.same_version = self.image_ids == sorted(i['id'] for i in self.upgrade_manifest['images'])
        if not self.same_version and not args.schema_compatibility_reviewed:
            raise SystemExit('ERROR: the upgrade bundle has different images; review schema and rollback compatibility and pass --schema-compatibility-reviewed')
        work = Path(args.work).expanduser().absolute()
        if work.exists():
            raise SystemExit('ERROR: --work must be a new directory')
        work.mkdir(parents=True, mode=0o700)
        self.work = work.resolve()
        self.out = new_output(args.output)
        self.studio = 'http://%s:%s' % (args.host, self.values.get('UAP_STUDIO_PORT', '8080'))
        self.idp = 'http://%s:%s/realms/uap' % (args.host, self.values.get('UAP_KEYCLOAK_PORT', '8180'))
        self.checks, self.current = [], None
        self.password, self.token_value, self.token_time = None, None, 0.0

    @staticmethod
    def bundle_root(value):
        root = Path(value).expanduser().resolve(strict=True)
        if not (root / 'uapctl').is_file() or not (root / 'manifest.json').is_file():
            raise SystemExit('ERROR: %s is not a self-contained offline bundle (uapctl and manifest.json required)' % root)
        return root

    # ---- evidence -------------------------------------------------------------------------------------------
    def evidence(self, name, content):
        path = self.out / self.current['id'] / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content if content else '(empty)\n', encoding='utf-8')
        relative = path.relative_to(self.out).as_posix()
        self.current['evidenceFiles'].append({'path': relative, 'sha256': file_sha(path)})
        return path

    def observe(self, name, actual, expected):
        self.current['observations'].append({'name': name, 'actual': actual, 'expected': expected})
        return actual == expected

    def step(self, identifier, function):
        self.current = {'id': identifier, 'simulated': False, 'startedAt': utc(), 'observations': [], 'evidenceFiles': []}
        print('DRILL ' + identifier, flush=True)
        try:
            function()
        except Exception as error:  # record and continue; a later step may still produce evidence
            self.observe('stepCompleted', type(error).__name__ + ': ' + str(error)[:400], True)
        self.current['endedAt'] = utc()
        self.current['status'] = 'PASS' if self.current['observations'] and all(o['actual'] == o['expected'] for o in self.current['observations']) else 'FAIL'
        self.evidence('observations.json', json.dumps(self.current['observations'], ensure_ascii=False, indent=2))
        self.checks.append(self.current)
        print('%s %s' % (self.current['status'], identifier), flush=True)

    # ---- commands ---------------------------------------------------------------------------------------------
    def run(self, label, argv, stdin=None, timeout=1800):
        result = subprocess.run([str(a) for a in argv], input=stdin, capture_output=True, text=True, timeout=timeout)
        self.evidence(label + '.log', '$ ' + ' '.join(self.redact(str(a)) for a in argv) + '\nexit ' + str(result.returncode) + '\n--- stdout\n' + result.stdout[-20000:] + '\n--- stderr\n' + result.stderr[-20000:])
        return result

    def redact(self, text):
        return re.sub(r'(?i)(password|secret|token)=\S+', r'\1=***', text)

    def uapctl(self, label, command, *extra, bundle=None, project=None, root=None, recovery=False):
        argv = [sys.executable, (bundle or self.bundle) / 'uapctl', command, '--env-file', self.env]
        if project:
            argv += ['--project', project]
        if root:
            argv += ['--deployment-root', root]
        if recovery:
            argv.append('--recovery')
        if self.args.external_s3:
            argv.append('--external-s3')
        if self.args.banking:
            argv.append('--banking')
        if self.args.observability:
            argv.append('--observability')
        return self.run(label, argv + list(extra))

    def docker(self, project=None, root=None, recovery=False):
        namespace = argparse.Namespace(env_file=str(self.env), project=project or self.project, deployment_root=str(root or self.bundle),
                                       pdf=False, production=False, egress=False, recovery=recovery, external_s3=self.args.external_s3,
                                       banking=self.args.banking, observability=self.args.observability)
        return deploy_tool.Docker(namespace)

    def sql(self, docker, statement):
        return deploy_tool.run(['docker', 'exec', '-i', docker.container('postgres'), 'psql', '-X', '-q', '-t', '-A', '-U', 'uap_admin', '-d', 'uap',
                                '-v', 'ON_ERROR_STOP=1'], stdin=statement.encode('utf-8'), output=True)

    def channels(self, docker):
        return sorted(line for line in self.sql(docker, 'SELECT id FROM agent_channels ORDER BY id;').splitlines() if line)

    def storage(self, docker, mode, key):
        result = deploy_tool.run(['docker', 'exec', '-i', '-e', 'DRILL_MODE=' + mode, '-e', 'DRILL_KEY=' + key, docker.container('worker'), 'python', '-'],
                                 stdin=STORAGE_PROBE.encode('utf-8'), output=True)
        return json.loads(result.splitlines()[-1])

    def wait_healthy(self, label, timeout=900):
        deadline, last = time.time() + timeout, ''
        while time.time() < deadline:
            status, body = self.http('GET', '/api/health', token=False)
            last = '%s %s' % (status, body[:200])
            if status == 200 and '"status":"UP"' in body.replace(' ', ''):
                status, _ = self.http('GET', '/realms/uap/.well-known/openid-configuration', base=self.idp.rsplit('/realms/', 1)[0], token=False)
                if status == 200:
                    self.evidence(label + '-health.txt', last + '\n')
                    return 'UP'
            time.sleep(5)
        self.evidence(label + '-health.txt', last + '\n')
        return 'NOT_READY: ' + last

    def not_running(self, docker):
        states = []
        for line in docker.compose(['ps', '--all', '--format', 'json'], output=True).splitlines():
            line = line.strip()
            if line:
                value = json.loads(line)
                states.extend(value if isinstance(value, list) else [value])
        self.evidence('containers.json', json.dumps(states, ensure_ascii=False, indent=2))
        bad = []
        for state in states:
            service = state.get('Service')
            if service in ONE_SHOT:
                if state.get('State') != 'exited' or int(state.get('ExitCode', 1)) != 0:
                    bad.append(service)
            elif state.get('State') != 'running' or state.get('Health') not in ('', 'healthy', None):
                bad.append(service)
        return sorted(bad), states

    # ---- identity and HTTP --------------------------------------------------------------------------------------
    def http(self, method, path, body=None, headers=None, token=True, base=None, opener=None):
        headers = dict(headers or {})
        if token:
            headers['Authorization'] = 'Bearer ' + self.token()
        if body is not None:
            headers['Content-Type'] = 'application/json'
        request = urllib.request.Request((base or self.studio) + path, data=json.dumps(body).encode() if body is not None else None, headers=headers, method=method)
        opener = opener or urllib.request.build_opener(urllib.request.ProxyHandler({}))
        try:
            with opener.open(request, timeout=30) as response:
                return response.status, response.read().decode('utf-8', 'replace')
        except urllib.error.HTTPError as error:
            return error.code, error.read().decode('utf-8', 'replace')
        except (urllib.error.URLError, OSError) as error:
            return 0, str(error)

    def sign_in(self, username, password):
        """Authorization Code + PKCE through the realm's login form, exactly as a browser does it."""
        cookies = {}
        studio = self.studio

        class NoStudioRedirect(urllib.request.HTTPRedirectHandler):
            def redirect_request(self, req, fp, code, msg, headers, newurl):
                return None if newurl.startswith(studio) else super().redirect_request(req, fp, code, msg, headers, newurl)
        opener = urllib.request.build_opener(urllib.request.ProxyHandler({}), NoStudioRedirect())

        def call(url, data=None):
            request = urllib.request.Request(url, data=data, headers={'Cookie': '; '.join(k + '=' + v for k, v in cookies.items())} if cookies else {})
            try:
                response = opener.open(request, timeout=30)
            except urllib.error.HTTPError as error:
                response = error
            for value in response.headers.get_all('Set-Cookie') or []:
                name, _, rest = value.partition('=')
                cookies[name.strip()] = rest.split(';', 1)[0]
            return response.status if hasattr(response, 'status') else response.code, dict(response.headers), response.read().decode('utf-8', 'replace')

        def form_action(page):
            match = re.search(r'<form[^>]+action="([^"]+)"', page)
            if not match:
                raise RuntimeError('Sign-in page has no form')
            return html.unescape(match.group(1))
        verifier = secrets.token_urlsafe(48)
        challenge = base64.urlsafe_b64encode(hashlib.sha256(verifier.encode()).digest()).rstrip(b'=').decode()
        query = urllib.parse.urlencode({'client_id': 'uap-studio', 'redirect_uri': studio + '/', 'response_type': 'code', 'scope': 'openid',
                                        'state': secrets.token_hex(8), 'code_challenge': challenge, 'code_challenge_method': 'S256'})
        _, _, page = call(self.idp + '/protocol/openid-connect/auth?' + query)
        _, headers, page = call(form_action(page), urllib.parse.urlencode({'username': username, 'password': password}).encode())
        changed = False
        if 'password-new' in page:  # first sign-in replaces the temporary password
            new_password = secrets.token_urlsafe(18)
            _, headers, page = call(form_action(page), urllib.parse.urlencode({'password-new': new_password, 'password-confirm': new_password}).encode())
            password, changed = new_password, True
        code = urllib.parse.parse_qs(urllib.parse.urlsplit(headers.get('Location', '')).query).get('code', [''])[0]
        if not code:
            raise RuntimeError('No authorization code was issued')
        _, _, body = call(self.idp + '/protocol/openid-connect/token', urllib.parse.urlencode({'grant_type': 'authorization_code', 'code': code,
                          'redirect_uri': studio + '/', 'client_id': 'uap-studio', 'code_verifier': verifier}).encode())
        token = json.loads(body)['access_token']
        claims = json.loads(base64.urlsafe_b64decode(token.split('.')[1] + '=='))
        self.password, self.token_value, self.token_time = password, token, time.time()
        return claims, changed

    def token(self):
        if not self.token_value:
            raise RuntimeError('Not signed in')
        if time.time() - self.token_time > 200:  # default access tokens live five minutes
            self.sign_in('drill-admin', self.password)
        return self.token_value

    # ---- steps -----------------------------------------------------------------------------------------------
    def need(self, name, actual, expected):
        """Observe, and end the step at once when a prerequisite failed (no pointless waiting on a dead stack)."""
        if not self.observe(name, actual, expected):
            raise RuntimeError(name + ' failed; see the step logs')

    def offline_install(self):
        self.need('offlineImportExit', self.uapctl('offline-import', 'offline-import', '--bundle', self.bundle, '--candidate').returncode, 0)
        self.need('upExit', self.uapctl('up', 'up').returncode, 0)
        self.observe('platformHealth', self.wait_healthy('install'), 'UP')
        docker = self.docker()
        bad, states = self.not_running(docker)
        self.observe('servicesNotRunningOrUnhealthy', bad, [])
        used = set()
        for state in states:
            info = json.loads(deploy_tool.run(['docker', 'inspect', state['ID']], output=True))[0]
            used.add(info['Image'])
        self.observe('containersOnlyOnBundleImages', sorted(used - set(self.image_ids)), [])
        # Credentials are delivered as Docker secret files: no container's environment may carry a secret value.
        values = {self.values[key] for key in deploy_tool.SECRET_KEYS + ['UAP_MODEL_API_KEY', 'UAP_EMBEDDING_API_KEY', 'BANKING_MOCK_TOKEN']
                  if len(self.values.get(key, '')) >= 8}
        exposed = []
        for state in states:
            info = json.loads(deploy_tool.run(['docker', 'inspect', state['ID']], output=True))[0]
            environment = info.get('Config', {}).get('Env') or []
            if any(value in entry for entry in environment for value in values):
                exposed.append(state.get('Service'))
        self.observe('secretsNotInContainerEnvironment', sorted(exposed), [])
        if has_worker_state_db(self.bundle):
            self.observe('workerStateStoresInPostgres', self.worker_state_stores(docker), str(WORKER_STATE_STORES))
        if has_observability(self.bundle):
            # Metrics are served on the internal network in every deployment; traces are exported only with the overlay.
            self.observe('metricsEndpointsServing', self.metrics_endpoints(docker), {'core': True, 'worker': True, 'temporal-worker': True})
            exporting = sorted(state.get('Service') for state in states if any(
                entry.startswith(('OTEL_EXPORTER_OTLP_ENDPOINT=', 'MANAGEMENT_OTLP_TRACING_ENDPOINT='))
                for entry in json.loads(deploy_tool.run(['docker', 'inspect', state['ID']], output=True))[0].get('Config', {}).get('Env') or []))
            self.observe('servicesExportingTraces', exporting, ['core', 'semantic', 'temporal-worker', 'worker'] if self.args.observability else [])

    def metrics_endpoints(self, docker):
        result = deploy_tool.run(['docker', 'exec', '-i', docker.container('worker'), 'python', '-'], stdin=METRICS_PROBE.encode('utf-8'), output=True)
        return json.loads(result.splitlines()[-1])

    def observability(self):
        # /api/system makes Core probe the Worker and Semantic: that one request's trace must reach Jaeger whole.
        self.observe('systemProbeStatus', self.http('GET', '/api/system')[0], 200)
        docker = self.docker()
        prometheus = docker.container('prometheus')

        def fetch(url):
            return deploy_tool.run(['docker', 'exec', prometheus, 'wget', '-qO-', url], output=True)
        services, deadline = [], time.time() + 90
        while time.time() < deadline:
            traces = json.loads(fetch('http://jaeger:16686/api/traces?service=uap-core&limit=20&lookback=1h') or '{}').get('data') or []
            for trace in traces:
                names = sorted({process['serviceName'] for process in trace.get('processes', {}).values()})
                if {'uap-core', 'uap-worker', 'uap-semantic'} <= set(names):
                    services = names
                    break
            if services:
                break
            time.sleep(5)
        self.observe('oneTraceAcrossCoreWorkerSemantic', {'uap-core', 'uap-worker', 'uap-semantic'} <= set(services), True)
        self.evidence('trace-services.json', json.dumps(services))
        exported = fetch('http://jaeger:16686/api/traces?service=uap-core&limit=50&lookback=1h') + fetch('http://jaeger:16686/api/traces?service=uap-worker&limit=50&lookback=1h')
        secrets_found = [key for key in deploy_tool.SECRET_KEYS if len(self.values.get(key, '')) >= 8 and self.values[key] in exported]
        self.observe('noSecretValuesInExportedSpans', secrets_found, [])
        down, deadline = None, time.time() + 120
        while time.time() < deadline:
            targets = json.loads(fetch('http://localhost:9090/api/v1/targets?state=active')).get('data', {}).get('activeTargets', [])
            down = sorted(t['labels']['job'] for t in targets if t.get('health') != 'up')
            if targets and not down:
                break
            time.sleep(5)
        self.observe('prometheusTargetsDown', down, [])
        rules = json.loads(fetch('http://localhost:9090/api/v1/rules')).get('data', {}).get('groups', [])
        self.observe('alertRulesLoaded', sum(len(group.get('rules', [])) for group in rules), 10)
        deploy_tool.run(['docker', 'exec', prometheus, 'wget', '-qO-', '--header=Content-Type: application/json',
                         '--post-data=[{"labels":{"alertname":"UapDrillTestAlert","severity":"info"}}]', 'http://alertmanager:9093/api/v2/alerts'], output=True)
        alerts = json.loads(fetch('http://alertmanager:9093/api/v2/alerts'))
        self.observe('testAlertVisibleInAlertmanager', any(a.get('labels', {}).get('alertname') == 'UapDrillTestAlert' for a in alerts), True)
        dashboards = deploy_tool.run(['docker', 'exec', docker.container('grafana'), 'sh', '-c',
                                      'curl -fsS -u "admin:$(cat /run/secrets/UAP_GRAFANA_ADMIN_PASSWORD)" "http://localhost:3000/api/search?tag=uap"'], output=True)
        self.observe('grafanaDashboards', sorted(d.get('uid') for d in json.loads(dashboards)), ['uap-overview', 'uap-runs-models', 'uap-tools'])

    def worker_state_stores(self, docker):
        # Every registered Worker store created its tables (and ran its one-time import) at Worker start.
        return deploy_tool.run(['docker', 'exec', '-i', docker.container('postgres'), 'psql', '-X', '-q', '-t', '-A', '-U', 'uap_admin', '-d', 'uap_worker',
                                '-c', "SELECT count(*) FROM worker_state_imports WHERE store NOT LIKE 'workbench:%'"], output=True).strip()

    def workbench(self, docker, mode):
        result = deploy_tool.run(['docker', 'exec', '-i', docker.container('worker'), 'python', '-', mode], stdin=WORKBENCH_PROBE.encode('utf-8'), output=True)
        return json.loads(result.splitlines()[-1])

    def journal(self, docker, mode):
        result = deploy_tool.run(['docker', 'exec', '-i', docker.container('worker'), 'python', '-', mode], stdin=JOURNAL_PROBE.encode('utf-8'), output=True)
        return json.loads(result.splitlines()[-1])

    def admin_login(self):
        result = self.uapctl('create-admin', 'create-admin', '--username', 'drill-admin', '--tenant', 'drill', '--first-name', 'Drill', '--last-name', 'Admin')
        self.need('createAdminExit', result.returncode, 0)
        temporary = self.env.with_name(self.env.name + '.admin-password').read_text(encoding='utf-8').strip()
        self.observe('temporaryPasswordNotPrinted', temporary in result.stdout or temporary in result.stderr, False)
        self.observe('healthAfterCoreRecreate', self.wait_healthy('admin'), 'UP')
        claims, changed = self.sign_in('drill-admin', temporary)
        self.evidence('token-claims.json', json.dumps({k: claims.get(k) for k in ('iss', 'aud', 'azp', 'tenant_id', 'preferred_username')}, ensure_ascii=False, indent=2))
        self.observe('temporaryPasswordReplaced', changed, True)
        self.observe('tokenTenant', claims.get('tenant_id'), 'drill')
        status, body = self.http('GET', '/api/v1/sessions')
        self.observe('authenticatedApiStatus', status, 200)

    def api_v1(self):
        calls = []

        def call(name, method, path, body=None, headers=None, token=True):
            status, text = self.http(method, path, body, headers, token)
            calls.append({'name': name, 'method': method, 'path': path, 'status': status, 'body': text[:400]})
            return status, text
        self.observe('catalogue', call('catalogue', 'GET', '/api/v1/agents')[0], 200)
        registration = {'name': '演练渠道', 'principal': 'service-drill', 'agents': ['*'], 'endUserBinding': 'none'}
        self.observe('channelRegistration', call('register', 'PUT', '/api/v1/channels/drill-app', registration)[0], 200)
        status, text = call('channels', 'GET', '/api/v1/channels')
        self.observe('channelListed', status == 200 and any(c.get('id') == 'drill-app' for c in json.loads(text)), True)
        self.observe('unauthenticatedDenied', call('anonymous', 'GET', '/api/v1/agents', token=False)[0], 401)
        status, text = call('wrong-principal', 'GET', '/api/v1/agents', headers={'X-UAP-Channel': 'drill-app'})
        self.observe('wrongPrincipalDenied', [status, 'CHANNEL_PRINCIPAL_MISMATCH' in text], [403, True])
        # The banking extension is a separate image (compose.banking.yaml): its routes exist only where it is selected.
        # Bundles from before the split ran it inside the standard Core image.
        expected = self.args.banking or self.values.get('UAP_DATA_MODE') == 'mock' or not (self.bundle / 'deploy' / 'compose.banking.yaml').is_file()
        self.observe('bankingRoutesPresent', call('banking-route', 'GET', '/api/banking/capabilities')[0] != 404, expected)
        self.evidence('calls.json', json.dumps(calls, ensure_ascii=False, indent=2))
        if self.args.observability:
            self.observability()

    def object_storage(self):
        result = self.storage(self.docker(), 'probe', 'drill/least-privilege.txt')
        self.evidence('storage.json', json.dumps(result, indent=2))
        self.observe('putAndReadBack', result.get('readBack'), 'uap-delivery-drill')
        for name in ('createBucketDenied', 'deleteBucketDenied', 'deleteObjectDenied', 'rootCredentialAbsent'):
            self.observe(name, result.get(name), True)

    def backup_restore(self):
        backup = self.work / 'backup-1'
        self.need('backupExit', self.uapctl('backup', 'backup', '--output', backup).returncode, 0)
        self.observe('backupVerifyExit', self.uapctl('verify', 'verify', '--bundle', backup).returncode, 0)
        self.need('restartExit', self.uapctl('restart', 'up').returncode, 0)
        self.observe('healthAfterBackup', self.wait_healthy('after-backup'), 'UP')
        self.sign_in('drill-admin', self.password)
        change = {'name': '备份后新增', 'principal': 'service-drill-after', 'agents': ['*'], 'endUserBinding': 'none'}
        self.observe('changeAfterBackup', self.http('PUT', '/api/v1/channels/drill-after-backup', change)[0], 200)
        self.observe('objectAfterBackup', self.storage(self.docker(), 'put', 'drill/after-backup.txt').get('put'), True)
        self.need('downExit', self.uapctl('down', 'down').returncode, 0)
        restored = self.project + '-restore'
        self.need('restoreExit', self.uapctl('restore', 'restore', '--bundle', backup, '--confirm-backup', backup.name, project=restored).returncode, 0)
        self.need('restoredUpExit', self.uapctl('restored-up', 'up', project=restored, root=backup, recovery=True).returncode, 0)
        self.observe('restoredHealth', self.wait_healthy('restored'), 'UP')
        check = self.out / self.current['id'] / 'recovery-check'
        self.observe('recoveryCheckExit', self.uapctl('recovery-check', 'recovery-check', '--bundle', backup, '--output', check, project=restored, root=backup, recovery=True).returncode, 0)
        for name in ('recovery-check.json', 'manifest.json'):
            if (check / name).is_file():
                self.current['evidenceFiles'].append({'path': (check / name).relative_to(self.out).as_posix(), 'sha256': file_sha(check / name)})
        docker = self.docker(restored, backup, True)
        channels = self.channels(docker)
        self.evidence('restored-channels.txt', '\n'.join(channels) + '\n')
        self.observe('channelBeforeBackupRestored', 'drill-app' in channels, True)
        self.observe('changeAfterBackupAbsent', 'drill-after-backup' in channels, False)
        present = self.storage(docker, 'list', 'drill/after-backup.txt').get('present')
        if self.args.external_s3:
            # The platform does not roll back the customer's bucket; that is the customer's point-in-time restore.
            self.observe('externalObjectsNotRolledBackByPlatform', present, True)
        else:
            self.observe('objectAfterBackupAbsent', present, False)
        self.observe('restoredDownExit', self.uapctl('restored-down', 'down', project=restored, root=backup, recovery=True).returncode, 0)
        self.need('originalUpExit', self.uapctl('original-up', 'up').returncode, 0)
        self.observe('originalHealth', self.wait_healthy('original'), 'UP')

    def upgrade(self):
        # A harness journal entry written by the installed Worker must survive the upgrade (and the storage move).
        self.observe('journalProbeWritten', self.journal(self.docker(), 'write'), [{'written': 'before-upgrade'}])
        before = 'postgres' if has_workbench_postgres(self.bundle) else 'sqlite'
        self.observe('workbenchProbeWritten', self.workbench(self.docker(), 'write'),
                     {'written': 'before-upgrade', 'credentialReadable': True, 'backend': before})
        backup = self.work / 'backup-2'
        self.need('backupExit', self.uapctl('backup', 'backup', '--output', backup).returncode, 0)
        self.observe('upgradeCheckExit', self.uapctl('upgrade-check', 'upgrade-check', '--bundle', backup, '--schema-compatibility-reviewed').returncode, 0)
        if not self.same_version:
            self.observe('releaseImportExit', self.uapctl('release-import', 'offline-import', '--bundle', self.upgrade_bundle, '--candidate', bundle=self.upgrade_bundle).returncode, 0)
        checkpoint = self.work / 'upgrade-1'
        confirm = hashlib.sha256((self.upgrade_bundle / 'manifest.json').read_bytes()).hexdigest()
        result = self.uapctl('upgrade', 'upgrade', '--backup', backup, '--release', self.upgrade_bundle, '--output', checkpoint,
                             '--confirm-release', confirm, '--schema-compatibility-reviewed', '--drill', bundle=self.upgrade_bundle)
        self.need('upgradeExit', result.returncode, 0)
        record = json.loads((checkpoint / 'checkpoint.json').read_text(encoding='utf-8')) if (checkpoint / 'checkpoint.json').is_file() else {}
        self.evidence('checkpoint.json', json.dumps(record, ensure_ascii=False, indent=2))
        self.observe('checkpointClassification', record.get('classification'), 'DRILL_NOT_A_RELEASE')
        self.observe('checkpointState', record.get('state'), 'STARTED_PENDING_ACCEPTANCE')
        self.observe('upgradedHealth', self.wait_healthy('upgraded'), 'UP')
        docker = self.docker(root=self.upgrade_bundle, recovery=True)
        self.observe('dataPreserved', {'drill-app', 'drill-after-backup'} <= set(self.channels(docker)), True)
        self.observe('journalPreservedAcrossUpgrade', self.journal(docker, 'read'), [{'written': 'before-upgrade'}])
        after = 'postgres' if has_workbench_postgres(self.upgrade_bundle) else 'sqlite'
        self.observe('workbenchPreservedAcrossUpgrade', self.workbench(docker, 'read'),
                     {'written': 'before-upgrade', 'credentialReadable': True, 'backend': after})
        if has_worker_state_db(self.upgrade_bundle):
            self.observe('workerStateStoresInPostgres', self.worker_state_stores(docker), str(WORKER_STATE_STORES))
        self.upgrade_backup = backup

    def rollback(self):
        backup = self.upgrade_backup
        self.need('upgradedDownExit', self.uapctl('upgraded-down', 'down', bundle=self.upgrade_bundle, recovery=True).returncode, 0)
        if not self.same_version:
            if 'releaseTag' in self.manifest:
                # Each release tags its platform images itself, so the previous release's images are still here.
                missing = [record['reference'] for record in self.manifest['images']
                           if subprocess.run(['docker', 'image', 'inspect', '--format', '{{.Id}}', record['reference']], capture_output=True, text=True).stdout.strip() != record['id']]
                self.observe('previousReleaseImagesStillPresent', missing, [])
            else:
                # Bundles exported before per-release tags share one tag per image: import the previous bundle again.
                self.need('previousReleaseReimportExit', self.uapctl('previous-import', 'offline-import', '--bundle', self.bundle, '--candidate').returncode, 0)
        target = self.project + '-rollback'
        self.need('rollbackExit', self.uapctl('rollback', 'rollback', '--bundle', backup, '--confirm-backup', backup.name, '--start-restored',
                                                 project=target, root=backup, recovery=True).returncode, 0)
        self.observe('rollbackHealth', self.wait_healthy('rollback'), 'UP')
        check = self.out / self.current['id'] / 'recovery-check'
        self.observe('recoveryCheckExit', self.uapctl('recovery-check', 'recovery-check', '--bundle', backup, '--output', check, project=target, root=backup, recovery=True).returncode, 0)
        for name in ('recovery-check.json', 'manifest.json'):
            if (check / name).is_file():
                self.current['evidenceFiles'].append({'path': (check / name).relative_to(self.out).as_posix(), 'sha256': file_sha(check / name)})
        self.observe('channelsAtBackupState', self.channels(self.docker(target, backup, True)), ['drill-after-backup', 'drill-app'])
        volumes = deploy_tool.run(['docker', 'volume', 'ls', '--quiet', '--filter', 'label=com.docker.compose.project=' + self.project], output=True).split()
        self.observe('originalVolumesKept', any(v.endswith('postgres-data') for v in volumes), True)
        self.observe('rollbackDownExit', self.uapctl('rollback-down', 'down', project=target, root=backup, recovery=True).returncode, 0)

    # ---- report -----------------------------------------------------------------------------------------------
    def execute(self):
        for identifier, function in zip(STEPS, (self.offline_install, self.admin_login, self.api_v1, self.object_storage, self.backup_restore, self.upgrade, self.rollback)):
            self.step(identifier, function)
        save(self.out / 'images.json', self.manifest['images'])
        report = {'kind': 'DEPLOYMENT_ACCEPTANCE', 'profile': 'platform', 'createdAt': utc(), 'dataMode': self.values.get('UAP_DATA_MODE'),
                  'environmentId': self.values.get('UAP_ENVIRONMENT_ID'), 'project': self.project, 'imageIds': self.image_ids,
                  'bundleManifestSha256': file_sha(self.bundle / 'manifest.json'), 'upgradeBundleManifestSha256': file_sha(self.upgrade_bundle / 'manifest.json'),
                  'sameVersionUpgrade': self.same_version, 'objectStorage': 'external' if self.args.external_s3 else 'built-in', 'checks': self.checks,
                  'recoveryCheck': 'backup-restore/recovery-check/recovery-check.json',
                  'scope': 'Candidate bundle on a drill deployment. Exercises the delivered tooling; no model call, no business application, no traffic switch.'
                           + (' The upgrade re-applied the same images (same-version upgrade path).' if self.same_version else '')}
        save(self.out / 'deployment-acceptance.json', report)
        passed = all(check['status'] == 'PASS' for check in self.checks)
        print(json.dumps({'report': str(self.out / 'deployment-acceptance.json'), 'passed': passed,
                          'steps': {c['id']: c['status'] for c in self.checks}}, ensure_ascii=False))
        return 0 if passed else 1


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--env-file', required=True)
    parser.add_argument('--bundle', required=True, help='Offline candidate bundle to install (offline-export-candidate output)')
    parser.add_argument('--upgrade-bundle', help='Candidate bundle to upgrade to; defaults to --bundle (same-version upgrade path)')
    parser.add_argument('--schema-compatibility-reviewed', action='store_true', help='Required when the upgrade bundle has different images')
    parser.add_argument('--work', required=True, help='New directory for backups and checkpoints (sensitive; kept out of the evidence)')
    parser.add_argument('--output', required=True, help='New evidence directory')
    parser.add_argument('--observability', action='store_true', help='Drill a deployment with traces, metrics, alerts and dashboards (compose.observability.yaml)')
    parser.add_argument('--banking', action='store_true', help='Drill a deployment with the banking extension (compose.banking.yaml)')
    parser.add_argument('--external-s3', action='store_true', help="Drill a deployment that uses the customer's S3 storage (compose.external-s3.yaml)")
    parser.add_argument('--host', default='localhost', help='Host name used for Studio and Keycloak; must match the realm redirect URIs')
    return Drill(parser.parse_args(argv)).execute()


if __name__ == '__main__':
    sys.exit(main())
