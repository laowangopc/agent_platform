#!/usr/bin/env python3
"""Bounded synthetic read-task load; reports the measured profile, never a sizing promise.

Two measurements (2026-12-11, platform SLO: synchronous platform APIs p95 <= 3 s, excluding model generation):
  * syncApi    every synchronous call, timed per endpoint: the 20 online users' workbench reads (/api/me, the
               application list and detail) for the whole duration of the task phase, task submission counted up to
               "accepted" (the POST response), and business task status reads (GET /api/business/tasks/{id}, what the workbench polls) while tasks are polled;
  * tasks      end-to-end time of each submitted task up to its terminal status (reported separately; includes
               model time when the application is in model mode, none in deterministic mode).

Identities (--identities, 100..500 distinct users), either
  [{"tokenEnv": "NAME"}, ...]                          an access token per environment variable (fixed; short runs), or
  [{"username": "...", "passwordFile": "..."}, ...]    TEST_ONLY users signed in through the realm login form with
                                                       Authorization Code + PKCE (--studio-url, --identity-url) and
                                                       signed in again every --refresh-seconds, so tokens never expire
                                                       mid-run. Tokens stay in memory; nothing is written or printed.
"""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import os
from pathlib import Path
import re
import sys
import threading
import time
from release_common import Client, image_ids, new_output, quote, save, utc

SYNC_ENDPOINTS = ('GET /api/me', 'GET /api/business/apps', 'GET /api/business/apps/{id}', 'POST /api/business/apps/{id}/tasks', 'GET /api/business/tasks/{id}')
TERMINAL_WAIT = {'CREATED', 'RUNNING', 'APPROVED'}


def percentile(values, fraction):
    ordered = sorted(values)
    return ordered[max(0, math.ceil(len(ordered) * fraction) - 1)] if ordered else None


class SyncRecorder:
    """Thread-safe samples of synchronous calls: endpoint template, HTTP status (or ERROR), latency; no payloads."""
    def __init__(self):
        self.samples, self.lock = [], threading.Lock()

    def call(self, client, endpoint, method, path, body=None):
        started, status = time.monotonic(), 200
        try:
            return client.call(method, path, body)
        except RuntimeError as failure:
            match = re.search(r'Core HTTP (\d{3})', str(failure))
            status = int(match.group(1)) if match else 'ERROR'
            raise
        finally:
            sample = {'endpoint': endpoint, 'status': status, 'latencyMs': round((time.monotonic() - started) * 1000, 1), 'atMs': round(time.time() * 1000)}
            with self.lock:
                self.samples.append(sample)

    def summary(self, limit_ms):
        endpoints = {}
        for name in SYNC_ENDPOINTS:
            rows = [s for s in self.samples if s['endpoint'] == name]
            ok = [s['latencyMs'] for s in rows if s['status'] == 200]
            endpoints[name] = {'count': len(rows), 'failures': len(rows) - len(ok), 'p50Ms': percentile(ok, .5), 'p95Ms': percentile(ok, .95), 'maximumMs': max(ok) if ok else None}
        ok = [s['latencyMs'] for s in self.samples if s['status'] == 200]
        return {'p95LimitMs': limit_ms, 'excludesModelGeneration': True, 'endpoints': endpoints,
                'overall': {'count': len(self.samples), 'failures': len(self.samples) - len(ok), 'p50Ms': percentile(ok, .5), 'p95Ms': percentile(ok, .95), 'maximumMs': max(ok) if ok else None},
                'samples': self.samples}


class SignedInUsers:
    """PKCE sign-in of TEST_ONLY users; tokens only in memory, renewed before the 5-minute access-token lifetime ends."""
    def __init__(self, rows, studio, identity, refresh_seconds):
        sys.path.insert(0, str(Path(__file__).resolve().parent))
        from oidc_signin import sign_in
        self.sign_in, self.rows, self.studio, self.identity = sign_in, rows, studio, identity
        self.tokens, self.lock, self.stop, self.refresh_seconds = {}, threading.Lock(), threading.Event(), refresh_seconds
        self.refreshes, self.refresh_failures = 0, 0
        self.sign_in_all(initial=True)
        self.thread = threading.Thread(target=self.loop, daemon=True)
        self.thread.start()

    def one(self, row):
        password = Path(row['passwordFile']).read_text(encoding='utf-8').strip()
        return self.sign_in(self.studio, self.identity, row['username'], password)['token']

    def sign_in_all(self, initial=False):
        def renew(row):
            try:
                token = self.one(row)
            except Exception:
                if initial:
                    raise
                with self.lock:
                    self.refresh_failures += 1  # the previous token stays until it expires; failures are reported
                return
            with self.lock:
                self.tokens[row['username']] = token
        with ThreadPoolExecutor(max_workers=10) as pool:
            list(pool.map(renew, self.rows))
        if not initial:
            with self.lock:
                self.refreshes += 1

    def loop(self):
        while not self.stop.wait(self.refresh_seconds):
            self.sign_in_all()

    def source(self, username):
        return lambda: self.tokens[username]

    def close(self):
        self.stop.set()


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--core-url',required=True)
    parser.add_argument('--token-env',default='UAP_ACCESS_TOKEN',help='Token of the operator principal (ignored with --principal-username)')
    parser.add_argument('--principal-username',help='Operator principal signed in like the load users (with --principal-password-file)')
    parser.add_argument('--principal-password-file')
    parser.add_argument('--identities',help='JSON list of 100..500 distinct users (see above); never tokens or passwords')
    parser.add_argument('--studio-url',help='Public Studio URL (redirect URI of the PKCE sign-in)')
    parser.add_argument('--identity-url',help='Public realm URL, e.g. https://id.example/realms/uap')
    parser.add_argument('--refresh-seconds',type=int,default=120)
    parser.add_argument('--app-id',required=True)
    parser.add_argument('--images',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--requests',type=int,default=100)
    parser.add_argument('--concurrency',type=int,default=5)
    parser.add_argument('--timeout-seconds',type=int,default=300)
    parser.add_argument('--p95-ms',type=int,required=True,help='Declared end-to-end task SLO, must be fixed before measuring')
    parser.add_argument('--sync-p95-ms',type=int,default=3000,help='Synchronous API p95 limit; the platform SLO is 3000 and cannot be raised')
    parser.add_argument('--think-seconds',type=float,default=2.0,help='Pause between an online user\'s page views')
    parser.add_argument('--max-failure-rate',type=float,default=0)
    parser.add_argument('--hardware',required=True,help='Observed CPU/RAM/storage and model runtime description; no credentials')
    args = parser.parse_args()
    if not 20 <= args.requests <= 500 or not 1 <= args.concurrency <= min(args.requests,32) or not 5 <= args.timeout_seconds <= 1800 or args.p95_ms <= 0 or not 0 <= args.max_failure_rate <= .05:
        parser.error('Bounded profile requires 20..500 requests, concurrency 1..32, timeout 5..1800s and failure rate 0..0.05')
    if not 0 < args.sync_p95_ms <= 3000 or not .5 <= args.think_seconds <= 30 or not 30 <= args.refresh_seconds <= 240:
        parser.error('Synchronous API limit must be 1..3000 ms, think time 0.5..30 s and token refresh 30..240 s')
    configuration = []
    if args.identities:
        configuration = json.loads(Path(args.identities).read_text(encoding='utf-8'))
        if not isinstance(configuration,list) or not 100 <= len(configuration) <= 500:
            parser.error('--identities must contain 100..500 users')
        kinds = {frozenset(r) if isinstance(r,dict) else None for r in configuration}
        if kinds not in ({frozenset({'tokenEnv'})}, {frozenset({'username','passwordFile'})}):
            parser.error('--identities entries must all be {tokenEnv} or all be {username, passwordFile}')
        keys = [r.get('tokenEnv') or r.get('username') for r in configuration]
        if len(set(keys)) != len(keys):
            parser.error('Identity entries must be distinct')
    signing = bool(configuration and 'username' in configuration[0]) or bool(args.principal_username)
    if signing and not (args.studio_url and args.identity_url):
        parser.error('Signing users in requires --studio-url and --identity-url')
    pool = None
    if signing:
        rows = [dict(r) for r in configuration if 'username' in r]
        if args.principal_username:
            if not args.principal_password_file:
                parser.error('--principal-username requires --principal-password-file')
            rows.append({'username':args.principal_username,'passwordFile':args.principal_password_file})
        pool = SignedInUsers(rows, args.studio_url.rstrip('/'), args.identity_url.rstrip('/'), args.refresh_seconds)
    def client_for(key, timeout=30):
        if pool is not None and key in pool.tokens:
            return Client(args.core_url, timeout=timeout, token_source=pool.source(key))
        return Client(args.core_url, key, timeout=timeout)
    try:
        run(args, configuration, client_for, pool)
    finally:
        if pool is not None:
            pool.close()


def run(args, configuration, client_for, pool):
    client = client_for(args.principal_username or args.token_env)
    app = client.call('GET','/api/business/apps/'+quote(args.app_id))
    setting = client.call('GET','/api/environment-binding')
    if app.get('sourceMode') != 'mock' or setting.get('releaseMode') != 'strict':
        raise SystemExit('Capacity exercise requires an isolated strictly bound synthetic Mock environment')
    output = new_output(args.output)
    principal = client.call('GET','/api/me')
    recorder = SyncRecorder()
    user_keys = [r.get('tokenEnv') or r.get('username') for r in configuration] or [args.principal_username or args.token_env]
    clients = [client_for(key, timeout=60) for key in user_keys]
    if configuration:
        def authenticate(local):
            me = local.call('GET','/api/me')
            deployed = local.call('GET','/api/business/apps/'+quote(args.app_id))
            if me.get('tenantId') != principal.get('tenantId') or deployed.get('packageDigest') != app['packageDigest'] or not me.get('subject'):
                raise ValueError('Every load identity must have access to the same tenant and exact deployed application')
            return {'subject':me['subject'],'tenantId':me['tenantId'],'authorized':True}
        with ThreadPoolExecutor(max_workers=20) as executor:
            identities = list(executor.map(authenticate,clients))
        if len({row['subject'] for row in identities}) != len(identities):
            raise SystemExit('Load credentials must represent distinct actual authenticated users')
    else:
        identities = [{'subject':principal['subject'],'tenantId':principal['tenantId'],'authorized':True}]
    online_count = 20 if configuration else 0
    tasks_done = threading.Event()
    barrier = threading.Barrier(online_count + 1, timeout=60) if online_count else None

    def online(index):
        # One online user browsing the business workbench for the whole task phase (at least 5 page views).
        local = clients[index]
        barrier.wait()
        first, views = time.time()*1000, 0
        while views < 5 or not tasks_done.is_set():
            me = recorder.call(local,'GET /api/me','GET','/api/me')
            recorder.call(local,'GET /api/business/apps','GET','/api/business/apps')
            deployed = recorder.call(local,'GET /api/business/apps/{id}','GET','/api/business/apps/'+quote(args.app_id))
            if me.get('subject') != identities[index]['subject'] or deployed.get('packageDigest') != app['packageDigest']:
                raise ValueError('Identity or deployment changed during online-user measurement')
            views += 1
            time.sleep(args.think_seconds)
        return {'subject':identities[index]['subject'],'authorized':True,'startedAtMs':first,'endedAtMs':time.time()*1000,'pageViews':views}

    def submit(number):
        index = (number-1)%len(clients)
        local = clients[index]
        before = time.monotonic()
        record = {'sequence':number,'subject':identities[index]['subject'],'startedAtMs':time.time()*1000}
        try:
            run = recorder.call(local,'POST /api/business/apps/{id}/tasks','POST','/api/business/apps/'+quote(args.app_id)+'/tasks',
                {'prompt':'依据当前授权快照输出业务规则、来源与信息不足项；仅查询，不提交任何业务写操作。','inputs':{}})
            record['acceptedMs'] = round((time.monotonic()-before)*1000)
            deadline = time.monotonic() + args.timeout_seconds
            while run.get('status') in TERMINAL_WAIT and time.monotonic() < deadline:
                time.sleep(.5)
                run = recorder.call(local,'GET /api/business/tasks/{id}','GET','/api/business/tasks/'+quote(run['id']))
            record.update(runId=run['id'],status=run.get('status'),passed=run.get('status') == 'COMPLETED' and bool(run.get('artifactId')) and not run.get('reportGenerationFailed'))
        except Exception as failure:
            record.update(passed=False,errorType=type(failure).__name__,status='UNVERIFIED_REQUEST_FAILURE')
        record['latencyMs'] = round((time.monotonic()-before)*1000)
        record['endedAtMs'] = time.time()*1000
        return record

    sessions, records = [], []
    with ThreadPoolExecutor(max_workers=max(online_count,1)) as browsers:
        session_futures = [browsers.submit(online,i) for i in range(online_count)]
        if barrier:
            barrier.wait()
        started = time.monotonic()
        try:
            with ThreadPoolExecutor(max_workers=args.concurrency) as executor:
                futures = [executor.submit(submit,n+1) for n in range(args.requests)]
                for future in as_completed(futures):
                    records.append(future.result())
                    save(output/'requests.json',sorted(records,key=lambda r:r['sequence']))
        finally:
            tasks_done.set()
        elapsed = time.monotonic()-started
        sessions = [future.result() for future in session_futures]
    save(output/'user-load.json',{'authenticatedPrincipals':identities,'onlineSessions':sessions})
    latency = sorted(r['latencyMs'] for r in records)
    failures = sum(not r['passed'] for r in records)
    p95 = percentile(latency,.95)
    sync = recorder.summary(args.sync_p95_ms)
    save(output/'sync-api.json',sync)
    sync_passed = all(row['count'] >= 20 and row['p95Ms'] is not None and row['p95Ms'] <= args.sync_p95_ms and row['failures'] <= row['count']*args.max_failure_rate
                      for row in sync['endpoints'].values()) if configuration else False
    report = {'kind':'CAPACITY_EVALUATION','createdAt':utc(),'dataMode':'mock','environmentId':setting['environmentId'],'tenantId':principal['tenantId'],
        'authenticatedPrincipals':identities,'onlineSessions':sessions,
        'imageIds':image_ids(args.images),'appId':args.app_id,'packageDigest':app['packageDigest'],'hardware':args.hardware,
        'profile':{'requests':args.requests,'concurrency':args.concurrency,'taskMode':app['mode'],'p95LimitMs':args.p95_ms,'maxFailureRate':args.max_failure_rate,
                   'syncApiP95LimitMs':args.sync_p95_ms,'thinkSeconds':args.think_seconds,'onlineUsers':online_count},
        'measurements':{'completedRequests':len(records),'failures':failures,'failureRate':failures/len(records),'elapsedSeconds':round(elapsed,3),
                        'throughputPerSecond':len(records)/elapsed,'p50Ms':percentile(latency,.5),'p95Ms':p95,'maximumMs':max(latency),
                        'acceptedP95Ms':percentile([r['acceptedMs'] for r in records if 'acceptedMs' in r],.95),
                        'syncApi':sync},
        'tokenRefresh':{'refreshes':pool.refreshes,'failures':pool.refresh_failures} if pool else None,
        'passed':len(records) == args.requests and failures/len(records) <= args.max_failure_rate and p95 <= args.p95_ms and sync_passed,
        'releaseQualificationScope':'MULTI_USER_PROFILE' if configuration else 'SINGLE_USER_SMOKE_ONLY',
        'scope':'Measured synthetic Agent/report workload at this exact hardware, model, package, image and concurrency; excludes HA, arbitrary graph sizes and real bank throughput'}
    save(output/'capacity.json',report)
    print(json.dumps({'report':str(output/'capacity.json'),'passed':report['passed'],'p95Ms':p95,'syncApiP95Ms':sync['overall']['p95Ms'],'failures':failures}))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    os.environ.setdefault('PYTHONDONTWRITEBYTECODE', '1')
    main()
