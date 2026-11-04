"""Execute final SME workflow expression against the real FEEL service.

This checks complete, unresolved and duplicate review evidence without replacing
the actual Temporal exercise. Service authentication is environment-only.
"""
from __future__ import annotations

import argparse
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import urllib.error
import urllib.request
from urllib.parse import urlsplit

ROOT=Path(__file__).resolve().parents[1]


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--semantic-base',required=True)
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    address=urlsplit(args.semantic_base)
    if address.scheme not in {'http','https'} or not address.hostname or address.username or address.password or address.query or address.fragment:
        parser.error('Explicit semantic address must not contain credentials or query parameters')
    token=os.getenv('UAP_VERIFY_SERVICE_TOKEN','')
    if not token:parser.error('Configure UAP_VERIFY_SERVICE_TOKEN in the process environment')
    source=ROOT/'banking/packages/bank-sme-presign.json'
    package=json.loads(source.read_text(encoding='utf-8'))
    workflow=next(w for w in package['workflows'] if w['id']=='presign-review')
    expression=next(n['expression'] for n in workflow['nodes'] if n['id']=='validate-presign-evidence')
    base={'loanElementsComplete':True,'partiesMatch':True,'nodesById':{
        'draft':{'result':{'documentDraft':{'complete':True,'signable':False}}},
        'professional-review':{'formData':{'findings':[{'findingId':'synthetic-finding','severity':'blocking'}]}},
        'rectification':{'formData':{'resolutions':[{'findingId':'synthetic-finding','disposition':'resolved'}]}},
        'presign-decision':{'formData':{'decision':'ready-for-signing-process'}}}}
    cases=[]
    for name,expected in [('complete-reviewed-evidence',True),('unresolved-blocking-finding',False),('duplicate-finding-id',False),('duplicate-resolution-id',False),('unmatched-resolution',False),('missing-template-field',False),('non-ready-human-decision',False)]:
        inputs=deepcopy(base);nodes=inputs['nodesById']
        findings=nodes['professional-review']['formData']['findings'];resolutions=nodes['rectification']['formData']['resolutions']
        if name=='unresolved-blocking-finding':resolutions[0]['disposition']='unresolved'
        elif name=='duplicate-finding-id':findings.append(deepcopy(findings[0]));resolutions.append({'findingId':'second-id','disposition':'resolved'})
        elif name=='duplicate-resolution-id':resolutions.append(deepcopy(resolutions[0]));findings.append({'findingId':'second-id','severity':'blocking'})
        elif name=='unmatched-resolution':resolutions[0]['findingId']='wrong-id'
        elif name=='missing-template-field':nodes['draft']['result']['documentDraft']['complete']=False
        elif name=='non-ready-human-decision':nodes['presign-decision']['formData']['decision']='rectification-required'
        request=urllib.request.Request(args.semantic_base.rstrip('/')+'/decide',method='POST',
            data=json.dumps({'rules':[{'id':name,'name':name,'expression':expression}],'inputs':inputs}).encode('utf-8'),
            headers={'X-UAP-Service-Token':token,'Content-Type':'application/json'})
        try:
            with urllib.request.build_opener(urllib.request.ProxyHandler({})).open(request,timeout=60) as response:
                result=json.loads(response.read(1000000))['decisions'][0]
            cases.append({'id':name,'expectedValue':expected,'expectedStatus':'pass' if expected else 'fail','actual':result,
                          'passed':result.get('value') is expected and result.get('status')==('pass' if expected else 'fail')})
        except (urllib.error.URLError,ValueError,KeyError) as error:
            cases.append({'id':name,'passed':False,'errorType':type(error).__name__})
    report={'kind':'REAL_FEEL_SME_WORKFLOW_GOLDEN','classification':'SYNTHETIC_NOT_CUSTOMER_APPROVAL',
            'packageSha256':hashlib.sha256(source.read_bytes()).hexdigest(),
            'expressionSha256':hashlib.sha256(expression.encode('utf-8')).hexdigest(),'cases':cases,'passed':all(c['passed'] for c in cases)}
    output=Path(args.output).absolute()
    if output.exists():raise ValueError('Do not overwrite prior verification evidence')
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'passed':report['passed'],'cases':len(cases),'output':str(output)}))
    if not report['passed']:raise SystemExit(1)


if __name__=='__main__':main()
