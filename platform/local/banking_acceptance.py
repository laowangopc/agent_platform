"""Create a fresh synthetic acceptance tenant on an existing isolated runtime.

Credentials are retained solely under the restricted fixture root; no key or JWT
is accepted on the command line or printed. Existing tenant releases are kept.
This is a fixture launcher, not a customer identity administration mechanism.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

import banking_fixture as helper


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tenant',required=True)
    parser.add_argument('--output',required=True)
    parser.add_argument('--workflow',action='store_true')
    parser.add_argument('--bootstrap',action='store_true')
    parser.add_argument('--exercise-restart',action='store_true')
    parser.add_argument('--case',action='append',default=[])
    args=parser.parse_args()
    if not re.fullmatch(r'bank-fixture-r[1-9][0-9]*',args.tenant):
        parser.error('Only a separately named synthetic bank-fixture-rN tenant is supported')
    state=helper.read()
    if state.get('lifecycle')!='RUNNING':
        raise SystemExit('Existing isolated fixture is not RUNNING; no credential was printed')
    private=helper.ROOT/('acceptance-'+args.tenant.removeprefix('bank-fixture-')+'.json')
    if private.exists():
        record=json.loads(helper.path_guard(private).read_text(encoding='utf-8'))
        if record.get('tenantId')!=args.tenant:
            raise SystemExit('Existing private acceptance state does not match the requested fixture tenant')
    else:
        parameters=json.loads(helper.path_guard(helper.ROOT/'rsa-private.json').read_text(encoding='utf-8'))
        kid=json.loads(helper.path_guard(helper.ROOT/'jwks.json').read_text(encoding='utf-8'))['keys'][0]['kid']
        tokens={name:helper.issue(parameters,kid,name,args.tenant,roles,int(time.time())+172800)
                for name,roles in [('builder',['ADMIN','BUILDER']),('operator',['OPERATOR']),('reviewer',['REVIEWER']),('second',['REVIEWER'])]}
        record={'tenantId':args.tenant,'classification':helper.CLASSIFICATION,'tokens':tokens,'createdAt':int(time.time())}
        helper.save(private,record)
    parameters=json.loads(helper.path_guard(helper.ROOT/'rsa-private.json').read_text(encoding='utf-8'))
    kid=json.loads(helper.path_guard(helper.ROOT/'jwks.json').read_text(encoding='utf-8'))['keys'][0]['kid']
    record['directoryIdentities']=helper.register_directory(state,parameters,kid,args.tenant,record['tokens'])
    helper.save(private,record)
    env=os.environ.copy()
    env.update(UAP_VERIFY_BEARER_TOKEN=record['tokens']['builder'],
               UAP_VERIFY_OPERATOR_BEARER_TOKEN=record['tokens']['operator'],
               UAP_VERIFY_SECOND_BEARER_TOKEN=record['tokens']['reviewer'],
               UAP_VERIFY_FINAL_REVIEWER_BEARER_TOKEN=record['tokens']['second'],
               BANKING_MOCK_TOKEN=state['bankingMockToken'])
    program='verify_banking_workflow.py' if args.workflow else 'verify_banking.py'
    command=[sys.executable,str(helper.SOURCE/'local'/program),'--api-base',helper.URLS['core'],
             '--output',args.output,'--allow-fixture-mutation']
    if args.workflow and args.exercise_restart:command.append('--exercise-restart')
    if not args.workflow:
        command.extend(['--mock-url',helper.URLS['mock']])
        if args.bootstrap:command.append('--bootstrap')
        for case in args.case:command.extend(['--case',case])
    print(json.dumps({'tenant':args.tenant,'classification':helper.CLASSIFICATION,'program':program,'credentialsPrinted':False}),flush=True)
    result=subprocess.run(command,cwd=helper.SOURCE,env=env)
    raise SystemExit(result.returncode)


if __name__=='__main__':main()
