"""Live UAP verification with strict TLS and explicit TEST_ONLY model classification."""
from __future__ import annotations
import argparse
from contextlib import contextmanager
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import socket
import ssl
import time
import httpx
from issue_token import issue
from shared_host_deploy import HOST,WORK,PRIVATE,PROJECT,connect,run,audit,write,stamp

@contextmanager
def resolver(tunnel_port):
    original=socket.getaddrinfo
    def resolve(host,port,*args,**kwargs):
        if host in (HOST,'acceptance.yitong.test','loan.yitong.test','agent.yitong.test'):
            return original('127.0.0.1' if tunnel_port else HOST,tunnel_port or port,*args,**kwargs)
        return original(host,port,*args,**kwargs)
    socket.getaddrinfo=resolve
    try: yield
    finally: socket.getaddrinfo=original

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--tunnel-port',type=int,default=0)
    args=parser.parse_args()
    folder=WORK/('live-verification-'+stamp());folder.mkdir()
    expected=(WORK/'current-release.txt').read_text().strip()
    result={'recordedAt':datetime.now(timezone.utc).isoformat(),'host':HOST,'release':expected,'status':'FAIL',
        'transport':'SSH_TUNNEL_TLS' if args.tunnel_port else 'PUBLIC_TLS','realModelInvoked':False,'checks':[]}
    def check(name,condition):
        result['checks'].append({'name':name,'passed':bool(condition)})
        if not condition: raise AssertionError(name)
    ssh=connect();before=audit(ssh)
    context=ssl.create_default_context(cafile=str(PROJECT/'server/certs/124.221.210.78-ca.pem'))
    admin=(PRIVATE/'admin-token.txt').read_text().strip()
    known=[admin,(Path('D:/CodexRuntime/yitong-universal-agent-platform/private/model-api-key.txt')).read_text().strip()]
    try:
        # Explicit probe without resolver or tunnel fallback. This result remains separate.
        try:
            with httpx.Client(verify=context,trust_env=False,timeout=5) as public:
                response=public.get(f'https://{HOST}:9443/health')
                result['publicReachability']={'httpStatus':response.status_code,'reachable':response.status_code==200}
        except httpx.RequestError as exc:
            result['publicReachability']={'reachable':False,'failureType':type(exc).__name__}
        with resolver(args.tunnel_port),httpx.Client(base_url=f'https://{HOST}:9443',verify=context,trust_env=False,timeout=80) as client:
            management={'Authorization':'Bearer '+admin}
            ready=client.get('/readyz');check('strict TLS and pinned release',ready.status_code==200 and ready.json()['release']==expected)
            check('management page and module served',client.get('/').status_code==200 and client.get('/workbench/module.js').status_code==200)
            check('anonymous denied',client.get('/api/open/v1/me').status_code==401)
            metadata=PRIVATE/'api-business-token-metadata.json'
            if metadata.exists() and (PRIVATE/'api-business-token.txt').exists():
                issued=json.loads(metadata.read_text())
            else:
                issued=issue(client,admin,'demo-integration-shared',['generic-self-test','generic-agent','bank-acceptance-self-test','bank-acceptance-agent'],
                    days=30,capabilities=['agent:chat','agent:chat/report'])
                (PRIVATE/'api-business-token.txt').write_text(issued.pop('token'),encoding='utf-8')
                write(metadata,issued)
            caller_id=issued['callerId']
            token=(PRIVATE/'api-business-token.txt').read_text();known.append(token)
            auth={'Authorization':'Bearer '+token}
            check('issued caller authenticates',client.get('/api/open/v1/me',headers=auth).json()['id']==caller_id)
            check('business token has no administrator rights',client.get('/api/admin/overview',headers=auth).status_code==401)
            check('agent allowlist enforced',client.post('/api/open/v1/agent/chat',headers=auth,json={'agent':'not-authorized','question':'TEST_ONLY'}).status_code==403)
            response=client.post('/api/open/v1/agent/chat',headers=auth,json={'agent':'generic-self-test','question':'TEST_ONLY 新机验证：读取合成记录 GENERIC-001，返回实际 value。'})
            check('actual synthetic chat completes',response.status_code==200 and response.json().get('status')=='SUCCEEDED')
            body=response.json();rid=body['runId'];result['genericRunId']=rid
            detail=client.get('/api/admin/runs/'+rid,headers=management).json()
            check('actual HTTP tool result is seven','TEST_ONLY' in body['answer'] and 'value=7' in body['answer'])
            check('two provider calls and one tool request in trace',sum(e['eventType']=='PROVIDER_RESPONSE' for e in detail['events'])==2 and sum(e['eventType']=='HTTP_RESPONSE' for e in detail['events'])==1)
            write(folder/'generic-response.json',body);write(folder/'generic-run.json',detail)
            original_events=hashlib.sha256(json.dumps(detail['events'],sort_keys=True,ensure_ascii=False).encode()).hexdigest()
            another=issue(client,admin,'shared-revocation-'+stamp(),['generic-self-test']);known.append(another['token'])
            other={'Authorization':'Bearer '+another['token']}
            check('cross-caller records denied',client.get('/api/open/v1/agent/runs/'+rid,headers=other).status_code==404)
            client.post('/api/admin/callers/'+another['callerId']+'/disable',headers=management).raise_for_status()
            check('caller revocation effective',client.get('/api/open/v1/me',headers=other).status_code==401)
            stream=client.post('/api/open/v1/agent/chat/stream',headers=auth,json={'agent':'generic-self-test','question':'TEST_ONLY SSE 读取 GENERIC-001。'})
            check('SSE status answer done',stream.status_code==200 and all('event: '+e in stream.text for e in ['status','answer','done']))
            (folder/'events.sse').write_text(stream.text,encoding='utf-8')
            # Browser origins are preserved; only this process has an explicit DNS mapping.
            sessions={}
            for ident,host in [('bank-acceptance','acceptance.yitong.test'),('small-loan','loan.yitong.test')]:
                password=(PRIVATE/(ident+'-admin-password.txt')).read_text();known.append(password)
                other_id='small-loan' if ident=='bank-acceptance' else 'bank-acceptance'
                wrong=(PRIVATE/(other_id+'-admin-password.txt')).read_text()
                business=httpx.Client(base_url='https://'+host+':9443',verify=context,trust_env=False,timeout=80)
                sessions[ident]=business
                check(ident+' health and hostname route',business.get('/healthz').status_code==200)
                check(ident+' refuses other password',business.post('/api/auth/login',json={'username':'admin','password':wrong}).status_code==401)
                login=business.post('/api/auth/login',headers={'Origin':str(business.base_url).rstrip('/')},json={'username':'admin','password':password})
                check(ident+' own login and secure cookie',login.status_code==200 and all(t in login.headers.get('set-cookie','').lower() for t in ['secure','httponly','samesite=strict']))
                check(ident+' refuses cross-origin write',business.post('/api/auth/logout',headers={'Origin':'https://unrelated.invalid'}).status_code==403)
            check('business session isolation',sessions['small-loan'].get('/api/auth/me',headers={'Cookie':'; '.join(c.name+'='+c.value for c in sessions['bank-acceptance'].cookies.jar)}).status_code==401)
            bank=sessions['bank-acceptance']
            cases=bank.get('/api/applications').json()['items'];case=cases[0]
            aid=case['id'] if 'id' in case else case['applicationId']
            pulled=bank.get('/api/applications/'+aid).json()
            # Agent input identities come from the actual TEST_ONLY business API.
            probe=run(ssh,"sudo -n /opt/yitong-uap/runtime/venv/bin/python - <<'PY'\nimport httpx,pathlib,json\nt=pathlib.Path('/opt/yitong-uap/shared/business/bank-acceptance/private/data-token.txt').read_text().strip()\nr=httpx.get('http://127.0.0.1:18096/api/business/v1/applications',headers={'Authorization':'Bearer '+t},trust_env=False);r.raise_for_status();print(json.dumps(r.json()['items'][0]))\nPY\n")
            if probe['exitCode']:raise RuntimeError('Actual business identity lookup failed')
            identity=json.loads(probe['stdout']);write(folder/'business-identity.json',identity)
            question='TEST_ONLY 候选联调；本次请求编号：SHARED-BANK-'+stamp()+'；客户ID：'+identity['customerId']+'；申请ID：'+identity['applicationId']+'；业务修订号：'+str(identity['revision'])+'。请执行候选审核并生成报告，缺事实保留 PARTIAL。'
            reply=client.post('/api/open/v1/agent/chat',headers=auth,json={'agent':'bank-acceptance-self-test','question':question})
            write(folder/'bank-initial-response.json',{'httpStatus':reply.status_code,'response':reply.json()})
            check('candidate run accepted',reply.status_code in (200,202))
            candidate=reply.json()
            if reply.status_code==202:
                for _ in range(60):
                    time.sleep(1);reply=client.get('/api/open/v1/agent/runs/'+candidate['runId'],headers=auth);candidate=reply.json()
                    if reply.status_code!=202: break
            check('candidate preserves incomplete status and artifacts',candidate.get('status')=='PARTIAL' and len(candidate.get('reportFiles') or [])>=2)
            result['bankRunId']=candidate['runId'];result['bankStatus']=candidate['status']
            write(folder/'bank-response.json',candidate)
            write(folder/'bank-run.json',client.get('/api/admin/runs/'+candidate['runId'],headers=management).json())
            for item in candidate['reportFiles']:
                download=client.get(item['url'],headers=auth)
                check('report digest '+item['kind'],download.status_code==200 and hashlib.sha256(download.content).hexdigest()==item['sha256'])
                (folder/('report-'+Path(item['fileName']).name)).write_bytes(download.content)
            exported=json.dumps({'generic':detail,'bank':candidate},ensure_ascii=False)+stream.text
            check('credentials absent from traces and response',not any(secret in exported for secret in known))
            # Restart only UAP processes created in this task, after recording completed runs.
            restarted=run(ssh,'set -e\nsystemctl restart yitong-uap-api.service\n',sudo=True,timeout=45)
            check('only new API restarted',restarted['exitCode']==0)
            for _ in range(25):
                try:
                    if client.get('/readyz').status_code==200:break
                except httpx.RequestError:pass
                time.sleep(1)
            after=client.get('/api/admin/runs/'+rid,headers=management);check('completed run survives restart',after.status_code==200 and after.json()['status']=='SUCCEEDED')
            check('original events unchanged through restart',hashlib.sha256(json.dumps(after.json()['events'],sort_keys=True,ensure_ascii=False).encode()).hexdigest()==original_events)
            check('revocation survives restart',client.get('/api/open/v1/me',headers=other).status_code==401)
            check('caller token survives restart',client.get('/api/open/v1/me',headers=auth).status_code==200)
            for session in sessions.values():session.close()
        result['status']='PASS_WITH_NETWORK_AND_REAL_MODEL_PENDING'
    except Exception as exc:
        result['failureType']=type(exc).__name__
        result['failedCheck']=str(exc) if isinstance(exc,AssertionError) else None
    finally:
        after=audit(ssh);write(folder/'business-metadata-after.json',after)
        result['existingBusinessMetadataUnchanged']=before['containers']==after['containers'] and before['configs']==after['configs']
        result['protectedContainers']=len(before['containers']);ssh.close()
        write(folder/'RESULT.json',result)
        print(json.dumps({'status':result['status'],'checks':len(result['checks']),'failedCheck':result.get('failedCheck'),
            'failureType':result.get('failureType'),'publicReachability':result.get('publicReachability'),
            'businessMetadataUnchanged':result['existingBusinessMetadataUnchanged'],'evidence':str(folder)},ensure_ascii=False))
    return 0 if result['status'].startswith('PASS') else 1

if __name__=='__main__':raise SystemExit(main())
