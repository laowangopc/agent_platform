"""Exercise blank identities and finance periods against the real FEEL service.

Synthetic deterministic engine evidence only; this does not qualify model output,
identity integration, durable workflows or a real bank's policy.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import sys
import urllib.request
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from banking.generate_business_cases import base_objects, decisions


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--semantic-base',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    parts=urlsplit(args.semantic_base)
    if parts.scheme not in {'http','https'} or not parts.hostname or parts.username or parts.password or parts.query or parts.fragment:
        parser.error('Semantic address must not contain credentials or query parameters')
    token=os.getenv('UAP_VERIFY_SERVICE_TOKEN','')
    if not token:parser.error('Configure UAP_VERIFY_SERVICE_TOKEN in the process environment')
    opener=urllib.request.build_opener(urllib.request.ProxyHandler({}))
    def evaluate(bindings,inputs):
        request=urllib.request.Request(args.semantic_base.rstrip('/')+'/decide',method='POST',
            data=json.dumps({'rules':[{'id':b['name'],'name':b['name'],'expression':b['expression']} for b in bindings],'inputs':inputs}).encode('utf-8'),
            headers={'X-UAP-Service-Token':token,'Content-Type':'application/json'})
        with opener.open(request,timeout=45) as response:return json.loads(response.read(1000000))['decisions']
    records=[];digests={}
    for app in ['bank-credit-materials','bank-credit-exposure']:
        path=ROOT/'banking/packages'/f'{app}.json'
        package=json.loads(path.read_text(encoding='utf-8'));digests[app]=hashlib.sha256(path.read_bytes()).hexdigest()
        bindings={b['name']:b for b in package['inputBindings']}
        if app=='bank-credit-materials':
            expression=bindings['financialPeriodMatches']
            for label,periods,expected in [('single-period',['2025'],True),('same-periods',['2025','2025'],True),('conflicting-periods',['2025','2024'],False),('no-finance',[],None),('missing-period',[None],None),('empty-period',[''],None),('blank-period',[' \t '],None)]:
                actual=evaluate([expression],{'financials':[{'values':{'period':p}} for p in periods]})[0]
                status='unknown' if expected is None else 'pass' if expected else 'fail'
                records.append({'appId':app,'caseId':label,'expectedStatus':status,'actualStatus':actual.get('status'),'passed':actual.get('value') is expected and actual.get('status')==status})
        else:
            names=['subjectLinked','currencyConsistent','timeConsistent','sourceComplete','noDoubleCounting']
            variants=[('complete-baseline',None,None)]
            for key in ['customerId','currency','asOf','sourceFacilityId']:
                variants.extend((f'{label}-{key}',key,value) for label,value in [('null',None),('empty',''),('blank',' \t ')])
            variants.extend([('missing-drawn','drawnAmount',None),('missing-guarantee','guaranteeAmount',None),('missing-limit','creditLimit',None)])
            for label,key,value in variants:
                objects=deepcopy(base_objects(app))
                if key:next(o['values'] for o in objects if o['type']=='ExposureItem')[key]=value
                expected=decisions(app,objects);inputs={'objects':objects};actual={}
                for group in [names,['drawnAmount','guaranteeAmount','creditLimit'],['totalExposure']]:
                    results=evaluate([bindings[name] for name in group],inputs)
                    inputs.update({d['id']:d.get('value') for d in results});actual.update({d['id']:d for d in results})
                results=evaluate([{'name':r['id'],'expression':r['expression']} for r in package['rules']],inputs)
                outcomes={d['id']:d.get('status') for d in results}
                amounts={name:inputs[name] for name in ['drawnAmount','guaranteeAmount','creditLimit','totalExposure']}
                blocked=all(v is None for v in amounts.values()) if key else all(v is not None for v in amounts.values())
                records.append({'appId':app,'caseId':label,'expectedDecisions':expected,'actualDecisions':outcomes,
                                'bindingStatuses':{name:actual[name].get('status') for name in names},
                                'amountsCorrectlyGated':blocked,'passed':outcomes==expected and blocked})
    report={'kind':'REAL_FEEL_BANKING_DATA_BINDINGS','classification':'SYNTHETIC_NOT_BANK_POLICY_OR_CUSTOMER_ACCEPTANCE',
            'packageSha256':digests,'cases':records,'passed':all(r['passed'] for r in records)}
    output=Path(args.output).absolute()
    if output.exists():raise ValueError('Do not overwrite prior verification evidence')
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'passed':report['passed'],'cases':len(records),'output':str(output)}))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
