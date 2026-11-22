"""Example platform caller. Supply an authorized platform token file, never the bank app secret.

Examples:
 python client_example.py submit --token-file <restricted-platform-token-file> --state original-request.json --mode loan
 python client_example.py poll --token-file <restricted-platform-token-file> --state original-request.json
 python client_example.py download --token-file <restricted-platform-token-file> --state original-request.json

Unknown submission stays UNKNOWN; this script does not automatically repeat it.
"""
from pathlib import Path
import argparse,hashlib,json,ssl,urllib.request,urllib.error

BASE='https://124.221.210.78:9443/platform/api'
ROOT=Path(__file__).resolve().parent
def write(p,v):p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

def main():
 p=argparse.ArgumentParser(description=__doc__)
 p.add_argument('action',choices=['submit','poll','download']);p.add_argument('--token-file',required=True,type=Path);p.add_argument('--state',required=True,type=Path)
 p.add_argument('--ca',type=Path,default=ROOT/'124.221.210.78-product-ca.pem');p.add_argument('--mode',choices=['loan','wealth'],default='loan');p.add_argument('--session-id',default='mobile-consultation-001');args=p.parse_args()
 token=args.token_file.read_text('utf-8').strip()
 def call(path,body=None):
  request=urllib.request.Request(BASE+path,data=json.dumps(body).encode() if body is not None else None,headers={'Authorization':'Bearer '+token,'Content-Type':'application/json'})
  with urllib.request.urlopen(request,context=ssl.create_default_context(cafile=str(args.ca)),timeout=35) as r:return r.read()
 def api(path,body=None):return json.loads(call(path,body))
 if args.action=='submit':
  if args.state.exists():raise RuntimeError('Original checkpoint already exists; query its original run instead of submitting again')
  session=api('/banking/sessions',{'clientSessionId':args.session_id,'mode':args.mode})
  intent={'amount':{'amount_minor':10000000,'currency':'CNY','scale':2},'channel':'mobile','stage':'consultation'}
  intent.update({'term_months':36,'purpose':'decoration','guarantee':'credit','decoration_house_relation':'self_owned'} if args.mode=='loan' else {'purchase_stage':'initial','principal_requirement':'accept_fluctuation','purpose':'investment'})
  request={'clientRequestId':'message-001','expectedRevision':session['revision'],'message':'联调案例，按已确认意图执行，未知保留待补充。','executionMode':'model','intent':intent}
  state={'sessionId':session['id'],'request':request,'state':'SUBMISSION_UNKNOWN'};write(args.state,state)
  result=api('/banking/sessions/'+session['id']+'/messages',request);state['runId']=result.get('runId');state['response']=result;state['state']=result.get('status',result.get('state'));write(args.state,state)
  print(json.dumps({k:state.get(k) for k in ['runId','state']},ensure_ascii=False));return
 state=json.loads(args.state.read_text('utf-8'))
 if not state.get('runId'):raise RuntimeError('Submission remains unknown; inspect the original session/request journal. Do not change request ID or auto-resubmit')
 response=api('/banking/runs/'+state['runId']);state['response']=response;state['state']=response['status'];write(args.state,state)
 if args.action=='poll':
  print(json.dumps({k:response.get(k) for k in ['runId','status','state','artifactId','evidencePath']},ensure_ascii=False));return
 if not response.get('evidencePath'):raise RuntimeError('Original run has no evidence artifact yet; continue polling that run')
 raw=call(response['evidencePath']);out=args.state.with_name(state['runId']+'-evidence.json');out.write_bytes(raw)
 print(json.dumps({'path':str(out.resolve()),'sha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'runId':state['runId']},ensure_ascii=False))

if __name__=='__main__':main()
