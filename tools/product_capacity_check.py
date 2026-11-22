"""Real input boundary sample, no invented provider context-window guarantee."""
import json
import ssl
import time
import httpx
from issue_token import local_tunnel_resolution
from shared_host_deploy import PROJECT,RUNTIME,PRIVATE,write,stamp

def main():
    folder=RUNTIME/'product-studio-integration/capacity';folder.mkdir(exist_ok=True)
    token=(RUNTIME/'private/product-studio/business-token.txt').read_text().strip();admin=(PRIVATE/'admin-token.txt').read_text().strip()
    tls=ssl.create_default_context(cafile=str(PROJECT/'legacy/certs/124.221.210.78-product-ca.pem'))
    result={'status':'FAIL','scope':'One real 160000-character input sample, not maximum-window or maximum-output proof'}
    try:
        with local_tunnel_resolution('https://124.221.210.78:9443',19443),httpx.Client(base_url='https://124.221.210.78:9443',verify=tls,trust_env=False,timeout=30) as c:
            auth={'Authorization':'Bearer '+token};mgmt={'Authorization':'Bearer '+admin}
            over=c.post('/api/open/v1/agent/chat',headers=auth,json={'agent':'product-research-agent','question':'容'*170001})
            write(folder/'over-limit-response.json',{'httpStatus':over.status_code,'body':over.json(),'inputCharacters':170001})
            assert over.status_code==413 and over.json()['code']=='QUESTION_TOO_LARGE'
            prefix='这是明确的合成容量输入测试，不是客户业务资料。开头标记为CAPACITY_START_160K。请不要整理下面的重复材料。\n'
            suffix='\n结尾标记为CAPACITY_END_160K。请仅回复一句话，同时精确包含开头与结尾两个标记，证明两端资料均可观察，不需要追问。'
            text=prefix+('合成容量材料，仅测试长度，不用于业务判断。'*10000)[:160000-len(prefix)-len(suffix)]+suffix
            assert len(text)==160000
            request={'agent':'product-research-agent','question':text};write(folder/'request.json',request)
            if (folder/'initial.json').exists():body=json.loads((folder/'initial.json').read_text())['body']
            else:
                response=c.post('/api/open/v1/agent/chat',headers=auth,json=request);body=response.json()
                write(folder/'initial.json',{'httpStatus':response.status_code,'body':body})
            rid=body['runId']
            for _ in range(160):
                response=c.get('/api/open/v1/agent/runs/'+rid,headers=auth);body=response.json()
                if response.status_code!=202:break
                time.sleep(2)
            write(folder/'response.json',body)
            detail=c.get('/api/admin/runs/'+rid,headers=mgmt).json();write(folder/'run-detail.json',detail)
            assert body['status']=='SUCCEEDED'
            assert 'CAPACITY_START_160K' in body['answer'] and 'CAPACITY_END_160K' in body['answer']
            context=next(e['data'] for e in detail['events'] if e['eventType']=='CONTEXT_ASSEMBLED')
            assert context['messages'][-1]['content']==text
            provider=next(e['data']['response'] for e in detail['events'] if e['eventType']=='PROVIDER_RESPONSE')
            result.update(status='PASS',runId=rid,inputCharacters=160000,inputUtf8Bytes=len(text.encode()),
                forwardedWithoutTruncation=True,actualModel=provider.get('model'),usage=provider.get('usage'),
                outputMaxTokens=4096,maximumProviderContext='NOT_CLAIMED',max100000CharacterDemoOutput='NOT_VERIFIED')
    except Exception as exc:result.update(failureType=type(exc).__name__,failureMessage=str(exc))
    write(folder/'RESULT.json',result);print(json.dumps(result,ensure_ascii=False))
    return 0 if result['status']=='PASS' else 1

if __name__=='__main__':raise SystemExit(main())
