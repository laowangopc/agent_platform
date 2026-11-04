#!/usr/bin/env python3
"""Bounded synthetic read-task load; reports the measured profile, never a sizing promise."""
from __future__ import annotations
import argparse
from concurrent.futures import ThreadPoolExecutor, as_completed
import json
import math
import os
from pathlib import Path
import threading
import time
from release_common import Client, image_ids, new_output, quote, save, utc


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--core-url',required=True)
    parser.add_argument('--token-env',default='UAP_ACCESS_TOKEN')
    parser.add_argument('--identities',help='JSON list of tokenEnv names for 100 distinct authorized users; never tokens')
    parser.add_argument('--app-id',required=True)
    parser.add_argument('--images',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--requests',type=int,default=100)
    parser.add_argument('--concurrency',type=int,default=5)
    parser.add_argument('--timeout-seconds',type=int,default=300)
    parser.add_argument('--p95-ms',type=int,required=True,help='Declared profile SLO, must be fixed before measuring')
    parser.add_argument('--max-failure-rate',type=float,default=0)
    parser.add_argument('--hardware',required=True,help='Observed CPU/RAM/storage and model runtime description; no credentials')
    args = parser.parse_args()
    if not 20 <= args.requests <= 500 or not 1 <= args.concurrency <= min(args.requests,32) or not 5 <= args.timeout_seconds <= 1800 or args.p95_ms <= 0 or not 0 <= args.max_failure_rate <= .05:
        parser.error('Bounded profile requires 20..500 requests, concurrency 1..32, timeout 5..1800s and failure rate 0..0.05')
    client = Client(args.core_url,args.token_env)
    app = client.call('GET','/api/business/apps/'+quote(args.app_id))
    setting = client.call('GET','/api/environment-binding')
    if app.get('sourceMode') != 'mock' or setting.get('releaseMode') != 'strict':
        parser.error('Capacity exercise requires an isolated strictly bound synthetic Mock environment')
    output = new_output(args.output)
    principal = client.call('GET','/api/me')
    identities = []
    user_tokens = [args.token_env]
    sessions = []
    if args.identities:
        configuration = json.loads(Path(args.identities).read_text(encoding='utf-8'))
        if not isinstance(configuration,list) or not 100 <= len(configuration) <= 500 or any(not isinstance(r,dict) or set(r) != {'tokenEnv'} for r in configuration):
            parser.error('--identities must contain 100..500 objects with only tokenEnv names')
        user_tokens = [row['tokenEnv'] for row in configuration]
        if len(set(user_tokens)) != len(user_tokens):
            parser.error('Identity environment variable names must be distinct')
        def authenticate(token_env):
            local = Client(args.core_url,token_env)
            me = local.call('GET','/api/me')
            deployed = local.call('GET','/api/business/apps/'+quote(args.app_id))
            if me.get('tenantId') != principal.get('tenantId') or deployed.get('packageDigest') != app['packageDigest'] or not me.get('subject'):
                raise ValueError('Every load identity must have access to the same tenant and exact deployed application')
            return {'subject':me['subject'],'tenantId':me['tenantId'],'authorized':True}
        with ThreadPoolExecutor(max_workers=20) as pool:
            identities = list(pool.map(authenticate,user_tokens))
        if len({row['subject'] for row in identities}) != len(identities):
            parser.error('Load credentials must represent distinct actual authenticated users')
        barrier = threading.Barrier(20,timeout=30)
        def online(index):
            local = Client(args.core_url,user_tokens[index])
            barrier.wait()
            first = time.time()*1000
            for _ in range(5):
                me = local.call('GET','/api/me')
                deployed = local.call('GET','/api/business/apps/'+quote(args.app_id))
                if me.get('subject') != identities[index]['subject'] or deployed.get('packageDigest') != app['packageDigest']:
                    raise ValueError('Identity or deployment changed during online-user measurement')
                time.sleep(.5)
            return {'subject':me['subject'],'authorized':True,'startedAtMs':first,'endedAtMs':time.time()*1000}
        with ThreadPoolExecutor(max_workers=20) as pool:
            sessions = list(pool.map(online,range(20)))
    else:
        identities = [{'subject':principal['subject'],'tenantId':principal['tenantId'],'authorized':True}]
    save(output/'user-load.json',{'authenticatedPrincipals':identities,'onlineSessions':sessions})
    started = time.monotonic()
    def submit(number):
        index = (number-1)%len(user_tokens)
        local = Client(args.core_url,user_tokens[index],timeout=60)
        before = time.monotonic()
        record = {'sequence':number,'subject':identities[index]['subject'],'startedAtMs':time.time()*1000}
        try:
            run = local.call('POST','/api/business/apps/'+quote(args.app_id)+'/tasks',
                {'prompt':'依据当前授权快照输出业务规则、来源与信息不足项；仅查询，不提交任何业务写操作。','inputs':{}})
            finished = local.completed_run(run,args.timeout_seconds)
            record.update(runId=finished['id'],status=finished.get('status'),passed=finished.get('status') == 'COMPLETED' and bool(finished.get('artifactId')) and not finished.get('reportGenerationFailed'))
        except Exception as failure:
            record.update(passed=False,errorType=type(failure).__name__,status='UNVERIFIED_REQUEST_FAILURE')
        record['latencyMs'] = round((time.monotonic()-before)*1000)
        record['endedAtMs'] = time.time()*1000
        return record
    records = []
    with ThreadPoolExecutor(max_workers=args.concurrency) as pool:
        futures = [pool.submit(submit,n+1) for n in range(args.requests)]
        for future in as_completed(futures):
            records.append(future.result())
            save(output/'requests.json',sorted(records,key=lambda r:r['sequence']))
    elapsed = time.monotonic()-started
    latency = sorted(r['latencyMs'] for r in records)
    failures = sum(not r['passed'] for r in records)
    p95 = latency[max(0,math.ceil(len(latency)*.95)-1)]
    report = {'kind':'CAPACITY_EVALUATION','createdAt':utc(),'dataMode':'mock','environmentId':setting['environmentId'],'tenantId':principal['tenantId'],
        'authenticatedPrincipals':identities,'onlineSessions':sessions,
        'imageIds':image_ids(args.images),'appId':args.app_id,'packageDigest':app['packageDigest'],'hardware':args.hardware,
        'profile':{'requests':args.requests,'concurrency':args.concurrency,'taskMode':app['mode'],'p95LimitMs':args.p95_ms,'maxFailureRate':args.max_failure_rate},
        'measurements':{'completedRequests':len(records),'failures':failures,'failureRate':failures/len(records),'elapsedSeconds':round(elapsed,3),
                        'throughputPerSecond':len(records)/elapsed,'p50Ms':latency[max(0,math.ceil(len(latency)*.5)-1)],'p95Ms':p95,'maximumMs':max(latency)},
        'passed':len(records) == args.requests and failures/len(records) <= args.max_failure_rate and p95 <= args.p95_ms,
        'releaseQualificationScope':'MULTI_USER_PROFILE' if args.identities else 'SINGLE_USER_SMOKE_ONLY',
        'scope':'Measured synthetic Agent/report workload at this exact hardware, model, package, image and concurrency; excludes HA, arbitrary graph sizes and real bank throughput'}
    save(output/'capacity.json',report)
    print(json.dumps({'report':str(output/'capacity.json'),'passed':report['passed'],'p95Ms':p95,'failures':failures}))
    if not report['passed']:
        raise SystemExit(1)


if __name__ == '__main__':
    main()
