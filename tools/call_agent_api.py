"""Call a digital employee once; optional polling never resubmits generation."""
import argparse
import json
from pathlib import Path
import ssl
import time
import httpx
from issue_token import local_tunnel_resolution

def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--base-url',default='https://124.221.210.78:9443')
    parser.add_argument('--ca',type=Path,default=Path(__file__).resolve().parents[1]/'legacy/certs/124.221.210.78-ca.pem')
    parser.add_argument('--token-file',type=Path,required=True)
    parser.add_argument('--local-tunnel-port',type=int,default=0)
    parser.add_argument('--agent',default='generic-self-test')
    parser.add_argument('--question',default='TEST_ONLY：读取合成记录 GENERIC-001，返回实际 value。')
    parser.add_argument('--out',type=Path)
    args=parser.parse_args()
    if args.out and args.out.exists(): raise ValueError('Preserve existing evidence; use a new output path')
    token=args.token_file.read_text(encoding='utf-8-sig').strip()
    if not token or any(c.isspace() for c in token): raise ValueError('Malformed caller credential file')
    context=ssl.create_default_context(cafile=str(args.ca))
    with local_tunnel_resolution(args.base_url,args.local_tunnel_port),httpx.Client(base_url=args.base_url,
            verify=context,trust_env=False,timeout=80,headers={'Authorization':'Bearer '+token}) as client:
        response=client.post('/api/open/v1/agent/chat',json={'agent':args.agent,'question':args.question})
        if token in response.text: raise RuntimeError('Credential detected in response; output suppressed')
        body=response.json()
        if response.status_code==202 and body.get('runId'):
            rid=body['runId']
            for _ in range(60):
                time.sleep(1)
                response=client.get('/api/open/v1/agent/runs/'+rid)
                if token in response.text: raise RuntimeError('Credential detected in response; output suppressed')
                body=response.json()
                if response.status_code!=202:break
        result={'httpStatus':response.status_code,'response':body}
        if args.out:
            args.out.parent.mkdir(parents=True,exist_ok=True)
            with args.out.open('x',encoding='utf-8') as out:json.dump(result,out,ensure_ascii=False,indent=2)
        print(json.dumps(result,ensure_ascii=False))
        return 0 if response.status_code==200 and body.get('status') in ('SUCCEEDED','PARTIAL') else 1

if __name__=='__main__':raise SystemExit(main())
