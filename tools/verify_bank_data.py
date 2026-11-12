"""Live platform acceptance with checkpoints; never replays an unknown model request."""
from pathlib import Path
import argparse,json,hashlib,time
from verify_full_platform import api,opener,BASE

WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/bank-data-integration-20261112')
ROOT=Path(__file__).resolve().parents[1]
def write(path,value):path.parent.mkdir(parents=True,exist_ok=True);path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def intent(mode):
 return {'amount':{'amount_minor':10000000,'currency':'CNY','scale':2},'channel':'mobile','stage':'consultation','purchase_stage':'initial','principal_requirement':'accept_fluctuation','purpose':'decoration' if mode=='loan' else 'investment','guarantee':'credit','term_months':36,'external_share':False,'entry':'user_initiated','uses_existing_lots':False,'uses_professional_treatment':False,'requires_redemption':False,'new_assessment_requested':False,'compares_actual_cost':False,'decoration_house_relation':'self_owned'}
def configure():
 package=json.loads((ROOT/'resources/wealth-loan-runtime-20261112/package.json').read_text(encoding='utf-8'));records=api('/packages');existing=next((p for p in records if p['id']==package['id'] and p['version']==package['version']),None)
 if not existing:existing=api('/packages',package);write(WORK/'PACKAGE-IMPORTED.json',existing)
 if existing['status']!='PUBLISHED':write(WORK/'PACKAGE-PUBLISHED.json',api('/packages/'+package['id']+'/versions/'+package['version']+'/publish',{}))
 write(WORK/'BANKING-CAPABILITIES.json',api('/banking/capabilities'));print(json.dumps({'status':'CONFIGURED','package':package['id']+'@'+package['version']}))
def execute(mode,model=False):
 kind=('model-' if model else 'deterministic-')+mode;directory=WORK/'live'/kind;directory.mkdir(parents=True,exist_ok=True)
 session=api('/banking/sessions',{'clientSessionId':'acceptance-'+kind+'-v3-20261112','mode':mode});write(directory/'session.json',session);planned=directory/'request-planned.json';first=directory/'initial.json'
 body={'clientRequestId':'request-2' if (directory/'request-failed-application-not-deployed.json').exists() else 'request-1','expectedRevision':session['revision'],'message':'联调案例：为当前已授权客户查询'+('理财' if mode=='wealth' else '装修贷款')+'，按固定本体和银行原始状态核验。未知或过期保留NEED_DATA，不补造推荐。','intent':intent(mode),'executionMode':'model' if model else 'deterministic'}
 if first.exists():
  saved=json.loads(first.read_text(encoding='utf-8'));record=api('/banking/runs/'+saved['runId'])
 elif planned.exists():
  prior=json.loads(planned.read_text(encoding='utf-8'));record=api('/banking/sessions/'+session['id']+'/messages',prior);write(first,record)
 else:
  write(planned,body);record=api('/banking/sessions/'+session['id']+'/messages',body);write(first,record)
 if 'runId' not in record:raise RuntimeError('Submission outcome unknown; preserve original request, do not use another request id')
 for _ in range(120):
  if record['status'] not in {'CREATED','RUNNING','QUEUED','APPROVED'}:break
  time.sleep(1);record=api('/banking/runs/'+record['runId']);write(directory/'current.json',record)
 write(directory/'final.json',record)
 if record.get('state')!='NEED_DATA' or record.get('status')!='PARTIAL':raise AssertionError(json.dumps({'runId':record.get('runId'),'status':record.get('status'),'state':record.get('state'),'decision':list(record.get('decision',{}))}))
 decision=record['decision'];assert decision['product_indices']==[] and decision['businessApproval'] is False;assert decision['ontologyBinding']['platformSourceBindings'][0]['bundleId']=='wealth-loan';assert len(decision['toolRecords'])>5;assert decision['authorizationRevision'] and decision['authorizationRevision']!='[REDACTED]'
 evidence=api(record['evidencePath']);write(directory/'evidence.json',evidence);raw=(directory/'evidence.json').read_bytes();assert evidence.get('toolExecution');assert evidence.get('skillExecution');original=api('/runs/'+record['runId']);write(directory/'original-run.json',original)
 if model:assert original['result']['modelUsed'] is True and (evidence.get('modelRoute') or evidence.get('modelRoutes'))
 repeated=api('/banking/sessions/'+session['id']+'/messages',json.loads(planned.read_text(encoding='utf-8')));assert repeated['runId']==record['runId'] and repeated['artifactId']==record['artifactId']
 value={'status':'PASS','mode':mode,'realModel':model,'runId':record['runId'],'runStatus':record['status'],'businessState':record['state'],'candidateCount':decision['candidateCount'],'confirmedCount':decision['confirmedCount'],'unknownCount':decision['unknownCount'],'sourceRevision':decision['sourceRevision'],'authorizationRevision':decision['authorizationRevision'],'toolRecords':len(decision['toolRecords']),'artifactId':record['artifactId'],'evidencePath':record['evidencePath'],'savedEvidenceFileSha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'sourceModes':decision['quality']['dataModes'],'businessApproval':False,'idempotentOriginalRunReused':True};write(directory/'ACCEPTANCE.json',value);print(json.dumps(value,ensure_ascii=False))
def main():
 p=argparse.ArgumentParser();p.add_argument('action',choices=['configure','wealth','loan','model-wealth','model-loan']);a=p.parse_args()
 if a.action=='configure':configure()
 else:execute(a.action.replace('model-',''),a.action.startswith('model-'))
if __name__=='__main__':main()
