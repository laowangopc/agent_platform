"""Real HTTP KYC change qualification against isolated synthetic banking data.

Uses the existing RSA fixture identities and services, but a separately owned
loopback Mock process and SQLite database. Never modifies the six published bank
apps, their connections/templates, or port 8999. No model or live-bank call.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import secrets
import socket
import sqlite3
import subprocess
import sys
import time
import traceback
import urllib.error
import urllib.request

SOURCE = Path(__file__).resolve().parents[1]
RUNTIME = SOURCE.parent
sys.path.insert(0, str(SOURCE/'scripts'))
from release_common import digest, file_sha, new_output, save, utc
from verified_http import ApiFailure, Client
from banking_fixture import path_guard, process_info, same_process, restrict

CLASSIFICATION = 'SYNTHETIC_HTTP_MOCK_NOT_CUSTOMER_OR_KEYCLOAK_QUALIFICATION'
FIXTURE = RUNTIME/'data'/'banking-fixture'/'state.json'
DATA = RUNTIME/'data'/'banking-kyc-fixture'
MOCK_PORT = 9009


def selected_tokens(state, supplied=None):
    tokens = state.get('tokens', {}) if supplied is None else supplied
    roles = ('builder', 'operator', 'reviewer', 'second')
    if not isinstance(tokens, dict) or any(not isinstance(tokens.get(role), str) or not tokens[role] for role in roles):
        raise ValueError('Four explicit fixture identities, including a separate second reviewer, are required')
    return {role: tokens[role] for role in roles}


def port_open(port):
    with socket.socket() as stream:
        stream.settimeout(.2)
        return stream.connect_ex(('127.0.0.1', port)) == 0


class Qualification:
    def __init__(self, output, *, fixture=FIXTURE, tokens_file=None, tenant_id=None, mock_port=MOCK_PORT, install_reference_ontology=False):
        if not 1024 <= mock_port <= 65535:
            raise ValueError('Independent Mock port must be 1024..65535')
        self.mock_port = mock_port
        self.mock_url = 'http://127.0.0.1:'+str(mock_port)
        self.install_reference_ontology = install_reference_ontology
        self.output = output
        self.results = []
        self.operations = []
        self.counter = 0
        self.process = None
        self.process_record = None
        self.stamp = datetime.now(timezone.utc).strftime('%Y%m%d-%H%M%S')
        self.data = path_guard(DATA/self.stamp)
        self.data.mkdir(parents=True, exist_ok=False)
        restrict(self.data)
        self.database = self.data/'banking-mock.sqlite'
        self.mock_token = secrets.token_urlsafe(32)
        self.state = json.loads(Path(fixture).read_text(encoding='utf-8'))
        supplied = json.loads(Path(tokens_file).read_text(encoding='utf-8')) if tokens_file else None
        self.tokens = selected_tokens(self.state, supplied)
        self.tenant_id = tenant_id or self.state['tenantId']
        if not isinstance(self.tenant_id, str) or not self.tenant_id:
            raise ValueError('An exact fixture tenant is required')
        self.clients = {}
        self.secrets = [self.mock_token, *self.tokens.values(),
                        self.state.get('serviceToken', ''), self.state.get('secretKey', ''),
                        self.state.get('databasePassword', ''), self.state.get('bankingMockToken', '')]
        self.opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        for role in ('builder', 'operator', 'reviewer', 'second'):
            key = 'UAP_KYC_'+role.upper()+'_TOKEN'
            os.environ[key] = self.tokens[role]
            self.clients[role] = Client(self.state['urls']['core'], key, timeout=60)
            del os.environ[key]
        self.apps = {}

    def call(self, role, method, path, body=None):
        started = time.monotonic()
        try:
            value = self.clients[role].call(method, path, body)
            self.operations.append({'role':role, 'method':method, 'path':path,
                                    'httpStatus':200, 'seconds':round(time.monotonic()-started, 3)})
            return value
        except ApiFailure as error:
            self.operations.append({'role':role, **error.operation,
                                    'seconds':round(time.monotonic()-started, 3)})
            raise

    def check(self, name, condition, **evidence):
        self.results.append({'id':name, 'status':'PASS' if condition else 'FAIL', **evidence})
        print(name+': '+self.results[-1]['status'], flush=True)
        return condition

    def rejected(self, name, role, method, path, body, statuses=(403,409,422,404), code=None):
        try:
            value = self.call(role, method, path, body)
            self.check(name, False, actualStatus=value.get('status'), reason='Unexpectedly accepted')
            return None
        except ApiFailure as error:
            self.check(name, error.operation['httpStatus'] in statuses and
                       (code is None or error.operation['code'] == code), operation=error.operation)
            return error

    def mock(self, method, path, body=None, key=None):
        headers = {'Authorization':'Bearer '+self.mock_token, 'Content-Type':'application/json'}
        if key:
            headers['Idempotency-Key'] = key
        request = urllib.request.Request(self.mock_url+path, method=method, headers=headers,
                    data=None if body is None else json.dumps(body).encode())
        with self.opener.open(request, timeout=15) as response:
            return json.loads(response.read(1000000))

    def counts(self):
        with sqlite3.connect(self.database, timeout=15) as db:
            return {'effects':db.execute('SELECT COUNT(*) FROM effects').fetchone()[0],
                    'events':db.execute('SELECT COUNT(*) FROM events').fetchone()[0]}

    def start(self):
        if port_open(self.mock_port):
            raise RuntimeError('Independent Mock port '+str(self.mock_port)+' is occupied; no service adopted')
        command = [str(RUNTIME/'venv'/'Scripts'/'python.exe'), '-m', 'uvicorn',
                   'banking.mock.app:app', '--host', '127.0.0.1', '--port', str(self.mock_port)]
        environment = {k:v for k,v in os.environ.items()
                       if not k.upper().startswith(('UAP_', 'BANKING_', 'LANGSMITH_', 'LANGCHAIN_'))}
        environment.update(BANKING_MOCK_DATA=str(self.database), BANKING_MOCK_TOKEN=self.mock_token,
                           BANKING_MOCK_FAULT_DELAY='6', PYTHONPATH=str(SOURCE),
                           PYTHONUTF8='1', PYTHONDONTWRITEBYTECODE='1')
        self.stdout = (self.output/'mock.stdout.log').open('wb')
        self.stderr = (self.output/'mock.stderr.log').open('wb')
        self.process = subprocess.Popen(command, cwd=SOURCE, env=environment, stdin=subprocess.DEVNULL,
                        stdout=self.stdout, stderr=self.stderr,
                        creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        info = process_info(self.process.pid)
        if not info:
            raise RuntimeError('Owned Mock process identity was not observable')
        self.process_record = {'pid':self.process.pid, 'command':command,
                              'creationDate':info['CreationDate']}
        save(self.data/'activity.json', {'status':'RUNNING', 'startedAt':utc(),
             'process':self.process_record, 'database':str(self.database), 'source':str(SOURCE),
             'evidence':str(self.output), 'classification':CLASSIFICATION})
        deadline = time.monotonic()+25
        while time.monotonic() < deadline:
            try:
                with self.opener.open(self.mock_url+'/health', timeout=1) as response:
                    if json.load(response).get('authenticationConfigured'):
                        return
            except (OSError, ValueError):
                pass
            time.sleep(.25)
        raise RuntimeError('Owned Mock did not become healthy')

    def identity_checks(self):
        expected = {'operator':{'OPERATOR'}, 'reviewer':{'REVIEWER'}, 'second':{'REVIEWER'}}
        identities = {}
        builder = self.call('builder', 'GET', '/api/me')
        self.check('builder-tenant-context', builder['tenantId']==self.tenant_id and bool(set(builder['roles']) & {'ADMIN','BUILDER'}), identity=builder)
        for role, roles in expected.items():
            value = self.call(role, 'GET', '/api/me')
            identities[role] = value
            self.check(role+'-pure-role', set(value['roles']) == roles and value['tenantId']==self.tenant_id, identity=value)
        self.check('distinct-reviewer-identities', len({v['subject'] for v in identities.values()}) == 3)
        self.check('builder-distinct-from-reviewers', builder['subject'] not in {v['subject'] for v in identities.values()})
        if any(row['status']!='PASS' for row in self.results):
            raise RuntimeError('Actual fixture identities do not match the selected tenant and independent roles')

    def setup(self, fault='normal'):
        if fault in self.apps:
            return self.apps[fault]
        suffix = self.stamp.replace('-', '')+'-'+fault.replace('_', '-')
        pkg = json.loads((SOURCE/'banking'/'packages'/'bank-corporate-account.json').read_text(encoding='utf-8'))
        pkg['id'] = 'kyc-http-'+suffix
        pkg['name'] = '独立合成客户变更验收 '+fault
        # Generated object IRIs use the package namespace. Clone that namespace
        # as well as the ID so the new package retains valid OWL declarations.
        pkg = json.loads(json.dumps(pkg, ensure_ascii=False).replace(
                         'urn:uap:bank-corporate-account:', 'urn:uap:'+pkg['id']+':'))
        bundle = self.call('builder', 'GET', '/api/ontology-bundles/china-banking-ontology/versions/' + pkg['ontologyReferences'][0]['version'])
        if bundle['status'] != 'RELEASED':
            raise RuntimeError('Existing banking ontology is not RELEASED')
        pkg['ontologyReferences'][0]['digest'] = bundle['digest']
        original = json.loads((SOURCE/'banking'/'connections.json').read_text(encoding='utf-8'))['connections']
        selected = {binding['connectionId'] for binding in pkg['capabilityBindings']} | {mapping['connectionId'] for mapping in pkg['mappings']} | {'bank-effect-query-mock'}
        connection_ids = {}
        revisions = {}
        for source in original:
            if source['id'] not in selected:
                continue
            connection = deepcopy(source)
            source_id = source['id']
            connection['id'] = 'kyc-'+source_id+'-'+suffix
            connection = json.loads(json.dumps(connection).replace('__MOCK_BASE_URL__', self.mock_url)
                         .replace('__MOCK_HOST__', '127.0.0.1').replace('__TENANT__', self.tenant_id))
            connection['secrets'] = {'headers':{'Authorization':'Bearer '+self.mock_token}}
            if source_id == 'bank-customer-update-mock':
                connection['config']['requestFields'] = ['customerId', 'expectedSourceVersion', 'changes',
                            'changeRequestId', 'templateDigest', 'approvalDigest', 'expectedRevision']
            if source_id == 'bank-customer-update-mock' and fault != 'normal':
                connection['secrets']['headers']['X-Mock-Scenario'] = fault
            created = self.call('builder', 'POST', '/api/connections', connection)
            connection_ids[source_id] = created['id']
            revisions[source_id] = created['revision']
        if selected != set(connection_ids):
            raise RuntimeError('Independent package has an unresolved source connection')
        for binding in pkg['capabilityBindings']:
            source_id = binding['connectionId']
            binding['connectionId'] = connection_ids[source_id]
            binding['connectionRevision'] = revisions[source_id]
        for mapping in pkg['mappings']:
            source_id = mapping['connectionId']
            mapping['connectionId'] = connection_ids[source_id]
            mapping['connectionRevision'] = revisions[source_id]
        self.call('builder', 'POST', '/api/packages', pkg)
        route = '/api/packages/'+pkg['id']+'/versions/'+pkg['version']
        released = self.call('builder', 'POST', route+'/publish')
        for mapping in pkg['mappings']:
            self.call('builder', 'POST', '/api/mappings/sync',
                      {'packageId':pkg['id'], 'version':pkg['version'], 'mappingId':mapping['id']})
        template = deepcopy(json.loads((SOURCE/'banking'/'templates.json').read_text(encoding='utf-8'))['templates'][0])
        template['id'] = 'kyc-template-'+suffix
        template['definition']['allowedPackageIds'] = [pkg['id']]
        template['definition']['effectQueryConnectionId'] = connection_ids['bank-effect-query-mock']
        template['definition']['effectQueryConnectionRevision'] = revisions['bank-effect-query-mock']
        draft = self.call('builder', 'POST', '/api/change-templates', template)
        published = self.call('builder', 'POST', '/api/change-templates/'+template['id']+'/versions/'+template['version']+'/publish',
                              {'expectedRevision':draft['revision']})
        env = self.call('builder', 'GET', '/api/environment-binding')['environmentId']
        self.call('builder', 'POST', '/api/environments/'+env+'/deploy',
                  {'packageId':pkg['id'], 'version':pkg['version'], 'expectedRevision':0})
        app = {'id':pkg['id'], 'version':pkg['version'], 'packageDigest':released['digest'],
               'templateId':template['id'], 'templateVersion':template['version'],
               'templateDigest':published['digest'], 'connections':connection_ids, 'fault':fault}
        self.apps[fault] = app
        save(self.output/('setup-'+fault+'.json'), {'app':app, 'package':pkg, 'template':template})
        return app

    def object_base(self, app, kind):
        return '/api/business/apps/'+app['id']+'/objects/'+kind

    def new_request(self, app, name, field='contact', evidence=True):
        self.counter += 1
        identifier = 'kyc-proof-'+self.stamp+'-'+str(self.counter)
        values = {'kind':'change-request', 'digest':digest(['synthetic-proof', identifier]),
                  'validUntil':'2030-12-31', 'evidenceStatus':'SYNTHETIC_VERIFICATION_FIXTURE',
                  'subjectObjectId':'synthetic-enterprise-001'}
        proof = self.call('operator', 'POST', self.object_base(app, 'EvidenceItem')+'?appVersion='+app['version'],
                          {'id':identifier, 'values':values})
        snapshot = self.call('operator', 'POST', '/api/snapshots', {'packageId':app['id'], 'version':app['version']})
        deadline = time.monotonic()+45
        while snapshot.get('status') == 'PENDING' and time.monotonic() < deadline:
            time.sleep(.3)
            snapshot = self.call('operator', 'GET', '/api/snapshots/'+snapshot['id'])
        if snapshot.get('status') != 'READY' or snapshot.get('sourceMode') != 'mock':
            save(self.output/('snapshot-failed-'+str(self.counter)+'.json'), snapshot)
            raise RuntimeError('KYC requires an actual READY Mock snapshot')
        customer = next(o for o in snapshot['objects'] if o['type']=='Customer' and o['id']=='synthetic-enterprise-001')
        kinds = ['change-request'] if field == 'contact' else ['change-request', 'identity-proof', 'ownership-proof']
        evidence_ids = []
        for kind in kinds if evidence else []:
            source = identifier if kind == 'change-request' else 'mock-material-'+kind
            verified = self.call('reviewer', 'POST', '/api/change-evidence',
                       {'kind':kind, 'packageId':app['id'], 'version':app['version'], 'snapshotId':snapshot['id'],
                        'snapshotObjectId':source, 'subjectObjectId':'synthetic-enterprise-001',
                        'note':'Synthetic reviewer HTTP qualification; not automated bank certification'})
            evidence_ids.append(verified['id'])
        changes = {'contact':{'phone':'TEST-KYC-'+str(self.counter)}} if field=='contact' else {
                      'actualController':{'name':'合成控制人专项', 'documentNumber':'TEST-KYC-CONTROLLER'}}
        body = {'templateId':app['templateId'], 'templateVersion':app['templateVersion'],
                'packageId':app['id'], 'version':app['version'], 'snapshotId':snapshot['id'],
                'target':{'type':'Customer', 'id':customer['id'], 'expectedRevision':customer['revision']},
                'sourceObjectId':'synthetic-enterprise-001', 'expectedSourceVersion':customer['values']['sourceVersion'],
                'changes':changes, 'evidenceIds':evidence_ids, 'reason':'Synthetic HTTP case '+name}
        request = self.call('operator', 'POST', '/api/change-requests', body)
        return {'request':request, 'body':body, 'proof':proof, 'proofValues':values, 'proofId':identifier,
                'snapshotId':snapshot['id'], 'app':app}

    def route(self, case):
        return '/api/change-requests/'+case['request']['id']

    def submit(self, case):
        case['request'] = self.call('operator', 'POST', self.route(case)+'/submit',
                                    {'expectedRevision':case['request']['revision']})
        return case['request']

    def approve(self, case, stage='contact-review', role='reviewer'):
        case['request'] = self.call(role, 'POST', self.route(case)+'/review',
                   {'expectedRevision':case['request']['revision'], 'stageId':stage,
                    'decision':'approve', 'reason':'Independent synthetic review'})
        return case['request']

    def execute(self, case):
        try:
            case['request'] = self.call('operator', 'POST', self.route(case)+'/execute',
                                        {'expectedRevision':case['request']['revision']})
        except ApiFailure as error:
            case['executeError'] = error.operation
            case['request'] = self.call('operator', 'GET', self.route(case))
        deadline = time.monotonic()+45
        while case['request']['status'] == 'EXECUTING' and time.monotonic() < deadline:
            current = case['request']
            if current.get('runId'):
                run = self.call('operator', 'GET', '/api/runs/'+current['runId'])
                if run['status'] not in {'CREATED', 'RUNNING', 'APPROVED'}:
                    case['run'] = run
                    case['request'] = self.call('operator', 'POST', self.route(case)+'/reconcile',
                                        {'expectedRevision':current['revision']})
                    break
            time.sleep(.3)
            case['request'] = self.call('operator', 'GET', self.route(case))
        return case['request']

    def record(self, name, case):
        case['events'] = self.call('operator', 'GET', self.route(case)+'/events')
        save(self.output/(name+'.json'), case)

    def sync_customer(self, app):
        self.call('builder', 'POST', '/api/mappings/sync',
                  {'packageId':app['id'], 'version':app['version'], 'mappingId':'customers-sync'})

    def exercises(self):
        self.identity_checks()
        if self.install_reference_ontology:
            from banking.install import Client as InstallerClient, ontology
            bundle = ontology(InstallerClient(self.state['urls']['core'], self.tokens['builder']), self.tokens['reviewer'], self.state['urls']['core'])
            if bundle['status'] != 'RELEASED':
                raise RuntimeError('Reference ontology was not independently released')
            save(self.output/'reference-ontology.json', bundle)
        app = self.setup()
        case = self.new_request(app, 'happy-and-distinct-review', 'actualController')
        self.submit(case)
        self.rejected('operator-cannot-review-own-request', 'operator', 'POST', self.route(case)+'/review',
               {'expectedRevision':case['request']['revision'], 'stageId':'identity-review',
                'decision':'approve', 'reason':'Must be denied'}, statuses=(403,))
        self.approve(case, 'identity-review')
        self.rejected('second-stage-requires-another-reviewer', 'reviewer', 'POST', self.route(case)+'/review',
               {'expectedRevision':case['request']['revision'], 'stageId':'ownership-review',
                'decision':'approve', 'reason':'Must be denied'}, statuses=(403,), code='SEPARATE_REVIEWER_REQUIRED')
        self.approve(case, 'ownership-review', 'second')
        before = self.counts()
        result = self.execute(case)
        receipt = result.get('receipt', {})
        self.check('approved-change-real-mock-receipt', result['status']=='COMPLETED' and receipt.get('status')=='APPLIED'
             and receipt.get('changeRequestId')==result['id'] and receipt.get('sourceMode')=='mock'
             and self.counts()['effects']==before['effects']+1, receipt=receipt)
        self.rejected('completed-request-not-dispatched-again', 'operator', 'POST', self.route(case)+'/execute',
                      {'expectedRevision':result['revision']}, statuses=(409,))
        # Independently verify the source's same-key receipt replay contract.
        if result['status']=='COMPLETED':
            command = {'customerId':case['body']['sourceObjectId'],
                       'expectedSourceVersion':case['body']['expectedSourceVersion'],
                       'changes':case['body']['changes'], 'changeRequestId':result['id'],
                       'templateDigest':result['templateDigest'], 'approvalDigest':result['approvalDigest'],
                       'expectedRevision':case['body']['target']['expectedRevision']}
            count = self.counts()
            replay = self.mock('POST', '/v1/customer-updates', command, 'change:'+result['id'])
            self.check('mock-same-key-idempotent-receipt', replay.get('replayedReceipt') is True
                       and replay['receiptId']==receipt['receiptId'] and self.counts()==count,
                       receiptId=replay.get('receiptId'), counts=self.counts())
        else:
            self.results.append({'id':'mock-same-key-idempotent-receipt', 'status':'NOT_RUN',
                                 'reason':'No confirmed initial source receipt'})
        self.record('happy', case)
        self.sync_customer(app)
        missing = self.new_request(app, 'missing-evidence', evidence=False)
        self.rejected('missing-evidence-submit-denied', 'operator', 'POST', self.route(missing)+'/submit',
                      {'expectedRevision':missing['request']['revision']}, statuses=(422,), code='CHANGE_EVIDENCE_REQUIRED')
        self.record('missing-evidence', missing)
        revoked = self.new_request(app, 'revoked-evidence')
        self.submit(revoked)
        self.approve(revoked)
        self.call('reviewer', 'DELETE', '/api/change-evidence/'+revoked['body']['evidenceIds'][0])
        count = self.counts()
        self.rejected('revoked-evidence-execute-denied', 'operator', 'POST', self.route(revoked)+'/execute',
                      {'expectedRevision':revoked['request']['revision']})
        self.check('revoked-evidence-no-external-effect', self.counts()==count, counts=self.counts())
        self.record('revoked-evidence', revoked)
        changed = self.new_request(app, 'changed-material')
        self.submit(changed)
        self.approve(changed)
        changed_values = {**changed['proofValues'], 'digest':digest(['synthetic-proof-updated', changed['proofId']])}
        self.call('operator', 'PUT', self.object_base(app, 'EvidenceItem')+'/'+changed['proofId']+'?appVersion='+app['version'],
                  {'values':changed_values, 'expectedVersion':changed['proof']['revision']})
        count = self.counts()
        self.rejected('changed-material-execute-denied', 'operator', 'POST', self.route(changed)+'/execute',
                      {'expectedRevision':changed['request']['revision']})
        # Wait for any incorrectly accepted asynchronous write before asserting no effect.
        changed['request'] = self.call('operator', 'GET', self.route(changed))
        if changed['request'].get('runId'):
            self.execute_wait_only(changed)
        self.check('changed-material-no-external-effect', self.counts()==count, counts=self.counts())
        self.record('changed-material', changed)
        self.sync_customer(app)
        conflict_app = self.setup('version_conflict')
        conflict = self.new_request(conflict_app, 'source-version-conflict')
        self.submit(conflict)
        self.approve(conflict)
        count = self.counts()
        result = self.execute(conflict)
        self.check('source-conflict-no-effect', result['status']=='RECONCILIATION_REQUIRED'
                   and self.counts()==count, actualStatus=result['status'], counts=self.counts())
        self.record('source-version-conflict', conflict)
        timeout_app = self.setup('timeout_after_commit')
        timeout = self.new_request(timeout_app, 'timeout-after-commit')
        self.submit(timeout)
        self.approve(timeout)
        count = self.counts()
        # Observe the failed run before invoking read-only effect reconciliation.
        timeout['request'] = self.call('operator', 'POST', self.route(timeout)+'/execute',
                                      {'expectedRevision':timeout['request']['revision']})
        self.execute_wait_only(timeout)
        current = timeout['request']
        self.check('timeout-after-commit-effect-uncertain', current['status'] in {'EXECUTING','RECONCILIATION_REQUIRED'}
                   and timeout.get('run',{}).get('status')=='UNKNOWN_EFFECT'
                   and self.counts()['effects']==count['effects']+1,
                   requestStatus=current['status'], runStatus=timeout.get('run',{}).get('status'), counts=self.counts())
        self.rejected('uncertain-effect-cannot-reexecute', 'operator', 'POST', self.route(timeout)+'/execute',
                      {'expectedRevision':current['revision']}, statuses=(409,))
        committed = self.counts()
        timeout['request'] = self.call('operator', 'POST', self.route(timeout)+'/reconcile',
                                      {'expectedRevision':current['revision']})
        result = timeout['request']
        self.check('read-only-reconciliation-real-receipt', result['status']=='COMPLETED'
                   and result.get('receipt',{}).get('effectQuery') is True and self.counts()==committed,
                   receipt=result.get('receipt'), counts=self.counts())
        self.record('timeout-after-commit', timeout)

    def execute_wait_only(self, case):
        deadline = time.monotonic()+45
        while time.monotonic() < deadline:
            current = self.call('operator', 'GET', self.route(case))
            case['request'] = current
            if current.get('runId'):
                case['run'] = self.call('operator', 'GET', '/api/runs/'+current['runId'])
                if case['run']['status'] not in {'CREATED','RUNNING','APPROVED'}:
                    return
            if current['status'] not in {'EXECUTING','APPROVED'}:
                return
            time.sleep(.3)

    def finish(self):
        stopped = self.process is None
        if self.process_record and same_process(self.process_record):
            result = subprocess.run(['taskkill','/PID',str(self.process.pid),'/T','/F'], capture_output=True)
            deadline = time.monotonic()+10
            while port_open(self.mock_port) and time.monotonic() < deadline:
                time.sleep(.2)
            stopped = not port_open(self.mock_port) and not process_info(self.process.pid)
        if hasattr(self, 'stdout'):
            self.stdout.close()
            self.stderr.close()
        activity = {'status':'STOPPED_DATA_RETAINED' if stopped else 'STOP_UNCONFIRMED',
                    'finishedAt':utc(), 'process':self.process_record, 'database':str(self.database),
                    'evidence':str(self.output), 'mockPortClosed':not port_open(self.mock_port),
                    'activeReferences':[] if stopped else ['owned-mock'], 'classification':CLASSIFICATION}
        save(self.data/'activity.json', activity)
        save(self.output/'activity.json', activity)
        save(self.output/'operations.json', self.operations)
        result = {'classification':CLASSIFICATION, 'createdAt':utc(), 'results':self.results,
                  'counts':{s:sum(r['status']==s for r in self.results) for s in ('PASS','FAIL','NOT_RUN')},
                  'apps':self.apps, 'database':str(self.database),
                  'limitations':['Synthetic RSA fixture issuer; Keycloak and real bank source NOT_RUN.',
                                 'Independent synthetic HTTP change flow only; no model call.',
                                 'Source version conflict is the source atomic-CAS fault scenario.'],
                  'runtimeStopped':stopped, 'tenantId':self.tenant_id, 'mockPort':self.mock_port,
                  'qualificationScope':'Independent legacy reference-package KYC mechanism; not protocol 2.0 assembly acceptance'}
        save(self.output/'result.json', result)
        for path in self.output.rglob('*'):
            if path.is_file():
                data = path.read_bytes()
                if any(secret.encode() in data for secret in self.secrets if len(secret)>8):
                    raise RuntimeError('Secret-value scan failed; evidence retained restricted, do not publish')
        save(self.output/'manifest.json', {'classification':CLASSIFICATION, 'status':'COMPLETED',
             'secretValueScan':'PASS', 'source':str(SOURCE/'local'/'verify_banking_kyc.py'),
             'sourceSha256':file_sha(SOURCE/'local'/'verify_banking_kyc.py'),
             'files':[{'path':p.relative_to(self.output).as_posix(), 'bytes':p.stat().st_size,
                       'sha256':file_sha(p)} for p in self.output.rglob('*') if p.is_file()]})
        print(json.dumps({'evidence':str(self.output), 'counts':result['counts'], 'runtimeStopped':stopped}), flush=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--output', required=True)
    parser.add_argument('--fixture-state', type=Path, default=FIXTURE)
    parser.add_argument('--tokens-file', type=Path)
    parser.add_argument('--tenant-id')
    parser.add_argument('--mock-port', type=int, default=MOCK_PORT)
    parser.add_argument('--install-reference-ontology', action='store_true')
    args = parser.parse_args()
    output = new_output(args.output)
    restrict(output)
    exercise = Qualification(output, fixture=args.fixture_state, tokens_file=args.tokens_file, tenant_id=args.tenant_id, mock_port=args.mock_port, install_reference_ontology=args.install_reference_ontology)
    try:
        exercise.start()
        exercise.exercises()
    except ApiFailure as error:
        exercise.results.append({'id':'qualification-interrupted', 'status':'FAIL', 'operation':error.operation})
        print('HTTP qualification interrupted; safe error identity recorded', flush=True)
    except Exception as error:
        exercise.results.append({'id':'qualification-interrupted', 'status':'FAIL', 'errorType':type(error).__name__,
              'locations':[{'file':Path(f.filename).name, 'line':f.lineno, 'function':f.name}
                           for f in traceback.extract_tb(error.__traceback__)]})
        print('Qualification interrupted: '+type(error).__name__+'; payload omitted', flush=True)
    finally:
        exercise.finish()
    return 1 if any(r['status']=='FAIL' for r in exercise.results) else 0


if __name__ == '__main__':
    raise SystemExit(main())
