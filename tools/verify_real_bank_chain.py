"""Real DeepSeek tool/Skill chain on existing synthetic business instance; no business approval claim."""
from pathlib import Path
import json
import hashlib
import ssl
import time
import httpx
from shared_host_deploy import RUNTIME,PROJECT,PRIVATE,write,stamp,connect,run

def main():
    work=RUNTIME/'gap-closure-20261104/real-bank';work.mkdir(parents=True,exist_ok=True)
    secret=(PRIVATE/'api-business-token.txt').read_text().strip();admin=(PRIVATE/'admin-token.txt').read_text().strip()
    tls=ssl.create_default_context(cafile=str(PROJECT/'legacy/certs/124.221.210.78-product-ca.pem'))
    ssh=connect()
    try:
        identity=run(ssh,"""/opt/yitong-uap/runtime/venv/bin/python - <<'PY'
import httpx,json,pathlib
token=pathlib.Path('/opt/yitong-uap/shared/business/bank-acceptance/private/data-token.txt').read_text().strip()
r=httpx.get('http://127.0.0.1:18096/api/business/v1/applications',headers={'Authorization':'Bearer '+token},trust_env=False);r.raise_for_status();print(json.dumps(r.json()['items'][0]))
PY
""",sudo=True)
        if identity['exitCode']:raise ValueError('Independent business identity probe failed')
        identity=json.loads(identity['stdout']);write(work/'business-reference.json',identity)
    finally:ssh.close()
    results=[]
    with httpx.Client(base_url='https://124.221.210.78:9443',verify=tls,trust_env=False,timeout=40) as client:
        auth={'Authorization':'Bearer '+secret};mgmt={'Authorization':'Bearer '+admin}
        for aid in ['generic-agent','bank-acceptance-agent']:
            folder=work/aid;folder.mkdir(exist_ok=True)
            question='本次请求编号：CLOUD-REAL-'+aid+'-20261104；读取合成记录GENERIC-001返回实际value，说明合成数据。' if aid=='generic-agent' else (
                '本次请求编号：CLOUD-REAL-BANK-20261104；客户ID：'+identity['customerId']+'；申请ID：'+identity['applicationId']+'；业务修订号：'+str(identity['revision'])+'。'
                '本次为合成业务数据的真实模型技术联调。请调用 bank_acceptance_review 生成候选审核报告。缺事实逐项保留PARTIAL，不宣称银行批准。不需要再次确认，使用这次固定修订。')
            if (folder/'initial.json').exists():body=json.loads((folder/'initial.json').read_text())['body']
            else:
                request={'agent':aid,'question':question};write(folder/'request.json',request)
                response=client.post('/api/open/v1/agent/chat',headers=auth,json=request);body=response.json();write(folder/'initial.json',{'httpStatus':response.status_code,'body':body})
            rid=body.get('runId')
            if not rid:raise ValueError('Missing original run; do not repeat generation')
            for _ in range(160):
                response=client.get('/api/open/v1/agent/runs/'+rid,headers=auth);body=response.json()
                if response.status_code!=202:break
                time.sleep(2)
            write(folder/'response.json',body)
            detail=client.get('/api/admin/runs/'+rid,headers=mgmt);detail.raise_for_status();detail=detail.json();write(folder/'run-detail.json',detail)
            providers=[e for e in detail['events'] if e['eventType']=='PROVIDER_RESPONSE'];tools=[e for e in detail['events'] if e['stage']=='tool']
            write(folder/'provider-records.json',providers);write(folder/'tool-records.json',tools)
            artifacts=[]
            for item in body.get('reportFiles') or []:
                file=client.get('/api/open/v1/report/download',headers=auth,params={'file':item['file']});file.raise_for_status()
                assert item['runId']==rid and len(file.content)==item['bytes'] and hashlib.sha256(file.content).hexdigest()==item['sha256']
                path=folder/Path(item['fileName']).name;path.write_bytes(file.content);artifacts.append(item)
            actual_models=[e['data']['response'].get('model') for e in providers]
            result={'agent':aid,'runId':rid,'status':body.get('status'),'providerCalls':len(providers),'actualModels':actual_models,
                'realProviderVerified':bool(providers) and all(e['data'].get('newModelCall') and e['data'].get('sourceType')=='provider_return' for e in providers) and all(m=='deepseek-flash' for m in actual_models),
                'artifactsVerified':len(artifacts),'toolEventCount':len(tools),'businessData':'SYNTHETIC_TEST_ONLY','businessApproval':'NOT_ASSERTED',
                'error':body.get('error'),'result':'PASS_REAL_PROVIDER_WITH_PARTIAL_BUSINESS_FACTS' if aid=='bank-acceptance-agent' and body.get('status')=='PARTIAL' and artifacts else 'PASS' if aid=='generic-agent' and body.get('status')=='SUCCEEDED' else 'FAIL'}
            write(folder/'RESULT.json',result);results.append(result)
    write(work/'RESULT.json',{'results':results});print(json.dumps(results,ensure_ascii=False))
    return 0 if all(r['result'].startswith('PASS') for r in results) else 1

if __name__=='__main__':raise SystemExit(main())
