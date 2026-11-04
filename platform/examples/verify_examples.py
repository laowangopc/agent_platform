"""Run synthetic golden decisions against an actual semantic HTTP service."""
from __future__ import annotations
import argparse
import hashlib
import json
import os
from pathlib import Path
import urllib.error
import urllib.request
from datetime import datetime, timezone

ROOT=Path(__file__).resolve().parent

def main():
    parser=argparse.ArgumentParser()
    parser.add_argument('--base-url',default='http://127.0.0.1:8091')
    parser.add_argument('--output',required=True)
    args=parser.parse_args()
    token=os.environ.get('UAP_SERVICE_TOKEN')
    if not token:
        raise SystemExit('UAP_SERVICE_TOKEN is required; no engine test was run')
    results=[]
    for filename in ('finance.json','manufacturing.json','human-resources.json'):
        raw=(ROOT/filename).read_bytes()
        package=json.loads(raw.decode('utf-8'))
        def call(path,body):
            request=urllib.request.Request(args.base_url+path,data=json.dumps(body).encode('utf-8'),headers={'Content-Type':'application/json','X-UAP-Service-Token':token})
            try:
                with urllib.request.urlopen(request,timeout=100) as response:
                    return json.load(response)
            except urllib.error.HTTPError as error:
                return {'httpStatus':error.code,'error':json.loads(error.read().decode('utf-8'))}
        validation=call('/validate',package['ontology'])
        cases=[]
        for case in package['tests']:
            response=call('/decide',{'rules':package['rules'],'inputs':case['inputs']})
            actual={d['id']:d['status'] for d in response.get('decisions',[])}
            cases.append({'id':case['id'],'passed':actual==case['expectedDecisions'],'expected':case['expectedDecisions'],'actual':actual,'response':response})
        passed=validation.get('valid') is True and validation.get('consistent') is True and all(c['passed'] for c in cases)
        results.append({'domain':package['id'],'classification':'SYNTHETIC_GOLDEN_REAL_ENGINE','packageSha256':hashlib.sha256(raw).hexdigest(),'ontologyValidation':validation,'cases':cases,'passed':passed})
        print(json.dumps({'domain':package['id'],'passed':passed,'goldenCases':len(cases),'successfulCases':sum(c['passed'] for c in cases)},ensure_ascii=False),flush=True)
    evidence={'generatedAt':datetime.now(timezone.utc).isoformat(),'scope':'Actual semantic HTTP engine, synthetic domain golden rules; no model or external business system','results':results,'passed':all(r['passed'] for r in results)}
    output=Path(args.output)
    output.parent.mkdir(parents=True,exist_ok=True)
    output.write_text(json.dumps(evidence,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    raise SystemExit(0 if evidence['passed'] else 1)

if __name__=='__main__':
    main()
