"""Live standard API/permissions/SSE checks; no generation repeated to resume files."""
import hashlib
import json
from pathlib import Path
import ssl
import time
import httpx
from issue_token import local_tunnel_resolution
from shared_host_deploy import RUNTIME,PROJECT,PRIVATE,write,stamp

def main():
    folder=RUNTIME/'product-studio-integration/protocol-live';folder.mkdir(exist_ok=True)
    root=RUNTIME/'product-studio-integration/real-model'
    token=(RUNTIME/'private/product-studio/business-token.txt').read_text().strip()
    admin=(PRIVATE/'admin-token.txt').read_text().strip()
    other=(PRIVATE/'integration-token.txt').read_text().strip()
    tls=ssl.create_default_context(cafile=str(PROJECT/'server/certs/124.221.210.78-product-ca.pem'))
    result={'status':'FAIL','checks':[],'timestamp':stamp()}
    def check(name,condition):
        result['checks'].append({'name':name,'passed':bool(condition)})
        if not condition:raise AssertionError(name)
    try:
        with local_tunnel_resolution('https://124.221.210.78:9443',19443),httpx.Client(base_url='https://124.221.210.78:9443',verify=tls,trust_env=False,timeout=30) as c:
            auth={'Authorization':'Bearer '+token};mgmt={'Authorization':'Bearer '+admin};foreign={'Authorization':'Bearer '+other}
            for path in ['/health','/readyz','/api/open/v1/me','/openapi.json','/api/open/v1/product-studio/capabilities']:
                r=c.get(path,headers=auth);check(path+' reachable via strict TLS',r.status_code==200);write(folder/(path.split('/')[-1]+'.json'),r.json())
            me=c.get('/api/open/v1/me',headers=auth).json()
            check('dedicated caller and exact agent scope',me['id']=='product-studio' and set(me['agents'])=={'product-research-agent','product-requirements-agent','product-demo-agent'} and set(me['capabilities'])=={'agent:chat','agent:chat/report'})
            check('product caller cannot administer',c.get('/api/admin/overview',headers=auth).status_code==401)
            check('other caller cannot invoke product agent',c.post('/api/open/v1/agent/chat',headers=foreign,json={'agent':'product-demo-agent','question':'must be denied before provider call'}).status_code==403)
            check('product caller cannot invoke bank agent',c.post('/api/open/v1/agent/chat',headers=auth,json={'agent':'bank-acceptance-self-test','question':'must be denied'}).status_code==403)
            demo=json.loads((root/'demo/response.json').read_text());rid=demo['runId'];item=next(x for x in demo['reportFiles'] if x['kind']=='zip')
            check('other caller cannot query run',c.get('/api/open/v1/agent/runs/'+rid,headers=foreign).status_code==404)
            check('other caller cannot download file',c.get('/api/open/v1/report/download',headers=foreign,params={'file':item['file']}).status_code==404)
            check('path traversal denied',c.get('/api/open/v1/report/download',headers=auth,params={'file':'../../private/settings.json'}).status_code>=400)
            detail=lambda:c.get('/api/admin/runs/'+rid,headers=mgmt).json()
            before=sum(e['eventType']=='PROVIDER_RESPONSE' for e in detail()['events'])
            for _ in range(2):
                report=c.get('/api/open/v1/report/download',headers=auth,params={'file':item['file']})
                check('repeat original download digest matches',report.status_code==200 and len(report.content)==item['bytes'] and hashlib.sha256(report.content).hexdigest()==item['sha256'])
            check('repeat file download made no model calls',sum(e['eventType']=='PROVIDER_RESPONSE' for e in detail()['events'])==before)
            a=json.loads((root/'chat1/response.json').read_text());b=json.loads((root/'chat2/response.json').read_text())
            check('two real turns share conversation',a['conversationId']==b['conversationId'])
            second=json.loads((root/'chat2/run-detail.json').read_text())
            context=next(e['data'] for e in second['events'] if e['eventType']=='CONTEXT_ASSEMBLED')
            check('second provider context contains first exchange',context['historyCount']==2 and any(m.get('content')==a['question'] for m in context['messages']))
            with c.stream('POST','/api/open/v1/agent/chat/stream',headers=auth,json={'agent':'product-research-agent','question':'这是SSE断开后恢复验收。请用一句中文确认只做桌面Web、原生HTML/CSS/JS、不联网；不需要追问。'}) as stream:
                captured=[];pending=None
                for line in stream.iter_lines():
                    captured.append(line)
                    if line.startswith('data:'):
                        data=json.loads(line[5:].strip())
                        if data.get('runId'):pending=data;break
            check('SSE gives original run identity before disconnect',bool(pending and pending['runId']))
            write(folder/'sse-before-disconnect.json',{'lines':captured,'run':pending})
            for _ in range(90):
                r=c.get('/api/open/v1/agent/runs/'+pending['runId'],headers=auth)
                if r.status_code!=202:break
                time.sleep(1)
            recovered=r.json();write(folder/'sse-recovered.json',recovered)
            check('disconnected SSE continued same real run',r.status_code==200 and recovered['status']=='SUCCEEDED' and recovered['runId']==pending['runId'])
            rd=c.get('/api/admin/runs/'+pending['runId'],headers=mgmt).json();write(folder/'sse-run-detail.json',rd)
            check('SSE recovery used one model generation',sum(e['eventType']=='PROVIDER_RESPONSE' for e in rd['events'])==1)
            submitted=c.post('/api/open/v1/agent/chat',headers=auth,json={'agent':'product-research-agent','question':'这是一项取消验收，请按章节详细归纳客户回访台账的页面流程与字段，保持自包含桌面要求。'})
            pending_cancel=submitted.json();check('cancellation run returned 202',submitted.status_code==202)
            cancelled=c.post('/api/admin/runs/'+pending_cancel['runId']+'/cancel',headers=mgmt)
            cancel_query=c.get('/api/open/v1/agent/runs/'+pending_cancel['runId'],headers=auth)
            write(folder/'cancel-sample.json',{'initial':pending_cancel,'adminCancelStatus':cancelled.status_code,'httpStatus':cancel_query.status_code,'body':cancel_query.json()})
            check('administrator cancellation has explicit caller-visible status',cancel_query.status_code==409 and cancel_query.json()['status']=='CANCELED')
            result.update(status='PASS',sseRunId=pending['runId'],cancelRunId=pending_cancel['runId'],artifactRunId=rid)
    except Exception as exc:result.update(failureType=type(exc).__name__,failureMessage=str(exc))
    write(folder/'RESULT.json',result);print(json.dumps({k:v for k,v in result.items() if k!='checks'}|{'checks':len(result['checks'])},ensure_ascii=False))
    return 0 if result['status']=='PASS' else 1

if __name__=='__main__':raise SystemExit(main())
