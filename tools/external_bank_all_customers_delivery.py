"""Add bank-authorized users to the existing mobile-bank application without restarting services."""
from pathlib import Path
from datetime import datetime,timezone
from urllib.parse import urlencode
import argparse,hashlib,importlib.util,json,sys
from bank_data_delivery import connect,run,audit

PROJECT=Path(__file__).resolve().parents[1]
WORK=Path('D:/CodexRuntime/yitong-universal-agent-platform/external-bank-all-customers-20261112')
SCOPE=PROJECT/'resources/bank-all-customers-20261112/authorization-update.json'
PRIVATE=Path('D:/CodexRuntime/yitong-universal-agent-platform/private/external-bank-api-side-20261112')

def read(p):return json.loads(p.read_text(encoding='utf-8-sig'))
def write(p,v):p.parent.mkdir(parents=True,exist_ok=True);p.write_text(json.dumps(v,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def sha(v):return hashlib.sha256(v).hexdigest()
def remote(code,label,timeout=50):
 s=connect()
 try:r=run(s,"python3 - <<'PY'\n"+code+'\nPY',sudo=True,timeout=timeout)
 finally:s.close()
 if r['exitCode']:
  write(WORK/(label+'-FAILURE.json'),r);raise RuntimeError('Remote '+label+' failed: '+r['stderr'][-1200:])
 v=json.loads(r['stdout']);write(WORK/(label+'.json'),v);return v

def client():
 spec=importlib.util.spec_from_file_location('mobile_bank_client',PROJECT/'resources/bank-external-api-20261112/client.py');module=importlib.util.module_from_spec(spec);spec.loader.exec_module(module)
 return module.AgentClient('https://124.221.210.78:9443/api/open/v1',PRIVATE/'business-token.txt',PROJECT/'legacy/certs/124.221.210.78-product-ca.pem')

def sync():
 if (WORK/'SCOPE-SYNC.json').exists():print('Existing synchronization receipt retained; verify current scope instead');return
 source=read(SCOPE);manifest=read(SCOPE.parent/'manifest.json')
 for row in manifest['files']:
  f=SCOPE.parent/row['path'];assert f.is_file() and not f.is_symlink() and f.stat().st_size==row['bytes'] and sha(f.read_bytes())==row['sha256']
 ids=source['authorizedCustomerIds'];assert len(ids)==len(set(ids))==22 and source['authorizationExpiresAt']=='2026-12-11T00:49:22.641Z'
 write(WORK/'AUTHORIZED-INPUT.json',{'package':str(SCOPE.parent/source['archive'].replace('\\','/').split('/')[-1]),'packageSha256':source['sha256'],'authorizationDocumentSha256':sha(SCOPE.read_bytes()),'customerIds':ids,'expiresAt':source['authorizationExpiresAt'],'userConfirmation':'2026-11-12 current side-conversation confirmation; mobile-bank application access for the bank-authorized 22 only'})
 s=connect()
 try:write(WORK/'PROTECTED-BEFORE.json',audit(s))
 finally:s.close()
 code=r'''from pathlib import Path
from datetime import datetime,timezone
import copy,fcntl,hashlib,json,os,subprocess,urllib.request
ids=__IDS__;expected_expiry=__EXPIRY__;package_digest=__PACKAGE_DIGEST__
root=Path('/opt/yitong-uap/full');private=root/'shared/external-bank-private-20261112';profile=root/'shared/bank-data-private-20261112/profile.json'
assert profile.is_file() and not profile.is_symlink() and not private.is_symlink()
def units():return {u:{k:subprocess.check_output(['systemctl','show',u,'-p',k,'--value'],text=True).strip() for k in ['MainPID','ActiveState','WorkingDirectory']} for u in ['yitong-uap-api','yitong-uap-full-core','yitong-uap-full-worker','yitong-uap-full-temporal-worker','yitong-product-studio','yitong-uap-full-dsh']}
def request(base,path,body=None,token=None):
 headers={'Content-Type':'application/json','Accept':'application/json'}
 if token:headers['Authorization']='Bearer '+token
 with urllib.request.urlopen(urllib.request.Request(base+path,data=json.dumps(body).encode() if body is not None else None,headers=headers),timeout=25) as response:return json.load(response)
lock=private/'mobile-bank-scope-update.lock'
with lock.open('a') as held:
 lock.chmod(0o600);fcntl.flock(held,fcntl.LOCK_EX)
 original=profile.read_bytes();cfg=json.loads(original);external_raw=(private/'profile.json').read_bytes();external=json.loads(external_raw)
 caller=next(v for v in external['callers'] if v.get('applicationId')=='mobile-bank-bff');principal=external['principals'][caller['principalRef']];subject=principal['coreSubject'];app=cfg['externalApplications'][subject]
 assert app['applicationId']=='mobile-bank-bff' and app['enabled'] is True and app['expiresAt']==caller['expiresAt']==expected_expiry
 assert app['userCustomers']=={'P3401000002':'P3401000002'} and app['revision']=='1','Unexpected mobile-bank scope; inspect before writing'
 credentials=json.loads(Path(cfg['credentialFile']).read_text());auth=request(cfg['baseUrl'],'/auth/token',{'client_id':credentials['client_id'],'client_secret':credentials['client_secret'],'purpose':'核对已授权22客户并同步手机银行应用映射'})['data'];access=request(cfg['baseUrl'],'/access-context',token=auth['access_token'])['data']
 grants=access['customers'];live={v['customer_id']:v for v in grants};assert set(live)==set(ids) and len(grants)==22,'Bank live grants differ from authorization package'
 assert all(v['authorization_expires_at']==expected_expiry for v in grants)
 before_units=units();assert all(x['ActiveState']=='active' for x in before_units.values())
 backup=private/'mobile-all22-20261112';assert not backup.exists();backup.mkdir(mode=0o700)
 saved=backup/'bank-profile-before.json';saved.write_bytes(original);saved.chmod(0o600);assert saved.read_bytes()==original
 changed=copy.deepcopy(cfg);newapp=changed['externalApplications'][subject];newapp['userCustomers']={uid:uid for uid in ids}
 newapp.update(scopeRevision='20261112-mobile-bank-all22-r1',scopeUpdatedAt=datetime.now(timezone.utc).isoformat(),bankAuthorizationRevision=access['authorization_revision'],authorizationPackageSha256=package_digest,sourceConfirmedCustomerIds=sorted(ids),sourceScopeState='BANK_SOURCE_SCOPE_VERIFIED',authorizationBasis='USER_CONFIRMED_20261112_MOBILE_BANK_AUTHORIZED_22_CUSTOMERS',existingUserBindingRevisionPreserved=True)
 # Adding separately authorized users must not invalidate the original user's immutable run binding.
 for key in ['applicationId','enabled','revision','expiresAt']:assert newapp[key]==app[key]
 assert newapp['userCustomers']['P3401000002']==app['userCustomers']['P3401000002']
 comparison=copy.deepcopy(changed);comparison['externalApplications'][subject]=app;assert comparison==cfg
 assert profile.read_bytes()==original,'Concurrent profile change; refuse stale overwrite'
 temp=profile.with_suffix('.mobile-all22-partial');assert not temp.exists();temp.write_text(json.dumps(changed,ensure_ascii=False,indent=2)+'\n');os.chown(temp,profile.stat().st_uid,profile.stat().st_gid);temp.chmod(0o600)
 assert profile.read_bytes()==original,'Concurrent profile change while staging'
 os.replace(temp,profile)
 current=json.loads(profile.read_bytes());assert current==changed and (private/'profile.json').read_bytes()==external_raw
 after_units=units();assert after_units==before_units,'Unexpected service restart or source change'
 receipt={'status':'MOBILE_BANK_ALL_22_SCOPE_SYNCHRONIZED','applicationId':'mobile-bank-bff','applicationSubject':subject,'customerCount':22,'userCustomers':newapp['userCustomers'],'scopeRevision':newapp['scopeRevision'],'existingUserBindingRevision':newapp['revision'],'bankAuthorizationRevision':access['authorization_revision'],'expiresAt':expected_expiry,'backup':str(saved),'profileFile':str(profile),'beforeSha256':hashlib.sha256(original).hexdigest(),'afterSha256':hashlib.sha256(profile.read_bytes()).hexdigest(),'beforeUnits':before_units,'afterUnits':after_units,'unrelatedProfileSectionsUnchanged':True,'externalTokenProfileUnchanged':True,'serviceRestarts':0,'bankSourceAuthorizationChanged':False,'newPublicPorts':[],'rollback':'Under an exclusive file lock, verify current afterSha256; restore only externalApplications.'+subject+' from the private backup while preserving all other current sections. Do not restore the full profile over other work or delete historical runs.'}
 auditfile=backup/'scope-sync-receipt.json';auditfile.write_text(json.dumps(receipt,ensure_ascii=False,indent=2)+'\n');auditfile.chmod(0o600)
 print(json.dumps(receipt))
'''.replace('__IDS__',repr(ids)).replace('__EXPIRY__',repr(source['authorizationExpiresAt'])).replace('__PACKAGE_DIGEST__',repr(source['sha256']))
 v=remote(code,'SCOPE-SYNC');print(json.dumps({k:v[k] for k in ['status','applicationId','customerCount','scopeRevision','expiresAt','serviceRestarts']}))

def verify_public():
 c=client();ids=read(WORK/'AUTHORIZED-INPUT.json')['customerIds'];results=[]
 # Nonexistent original IDs exercise real authorization without creating model runs or sessions.
 for uid in ids:
  r=c.original_run('scope_probe_no_generation_20261112',user_id=uid);assert r['httpStatus']==404 and r['response']['code']=='NOT_FOUND',(uid,r)
  results.append({'userId':uid,'scopeAccepted':True,'nonexistentRunHttpStatus':404,'generationRequests':0})
 for uid in ['P3401000021','cust_not_in_bank_authorization']:
  r=c.original_run('scope_probe_no_generation_20261112',user_id=uid);assert r['httpStatus']==403 and r['response']['code']=='BANK_USER_DENIED',(uid,r);results.append({'userId':uid,'scopeAccepted':False,'httpStatus':403,'code':r['response']['code']})
 r=c.request('/agent/runs/scope_probe_no_generation_20261112');assert r['httpStatus']==422;results.append({'name':'missing-user-denied','httpStatus':422})
 me=c.request('/me');assert me['httpStatus']==200 and me['response']['applicationId']=='mobile-bank-bff';write(WORK/'LIVE-ME.json',me)
 write(WORK/'PUBLIC-ALL-22-AUTHORIZATION.json',{'status':'PASS_REAL_PUBLIC_APPLICATION_SCOPE','acceptedCustomerCount':22,'results':results,'realModelRunsStarted':0,'applicationTokenUnchanged':True});print(json.dumps({'accepted':22,'outOfScopeRejected':2,'missingUserRejected':True,'generationRequests':0}))

def verify_bank():
 ids=read(WORK/'AUTHORIZED-INPUT.json')['customerIds']
 code=r'''from pathlib import Path
import asyncio,hashlib,json,os,subprocess,sys,urllib.request,urllib.parse
root=Path('/opt/yitong-uap/full');unit='yitong-uap-full-worker';pid=subprocess.check_output(['systemctl','show',unit,'-p','MainPID','--value'],text=True).strip();env=dict(x.split('=',1) for x in (Path('/proc')/pid/'environ').read_bytes().decode().strip(chr(0)).split(chr(0)));os.environ.update(env)
sys.path.insert(0,subprocess.check_output(['systemctl','show',unit,'-p','WorkingDirectory','--value'],text=True).strip())
from uap_worker.bank_data import client,profile,canonical
ids=__IDS__;cfg=profile();appsubject='mobile-bank-p3401000002';app=cfg['externalApplications'][appsubject];private=root/'shared/external-bank-private-20261112';ep=json.loads((private/'profile.json').read_text());caller=next(x for x in ep['callers'] if x['applicationId']=='mobile-bank-bff');principal=ep['principals'][caller['principalRef']];credentials=json.loads(Path(principal['credentialFile']).read_text())
request=urllib.request.Request(ep['tokenEndpoint'],data=urllib.parse.urlencode({'grant_type':'client_credentials',**credentials}).encode())
with urllib.request.urlopen(request,timeout=15) as response:coretoken=json.load(response)['access_token']
async def check():
 c=client();results=[]
 for uid in ids:
  path='/external/banking/capabilities?'+urllib.parse.urlencode({'userId':uid});request=urllib.request.Request(ep['coreBase']+path,headers={'Authorization':'Bearer '+coretoken})
  with urllib.request.urlopen(request,timeout=15) as response:cap=json.load(response);status=response.status
  assert status==200 and cap['applicationId']=='mobile-bank-bff' and cap['userId']==uid
  context={'tenantId':cfg['tenantId'],'subject':appsubject,'businessSubject':{'protocolVersion':'uap.bank-business-subject/1','tenantId':cfg['tenantId'],'applicationId':'mobile-bank-bff','applicationSubject':appsubject,'userId':uid,'customerId':uid,'grantRevision':app['revision'],'expiresAt':app['expiresAt'],'identitySource':'MOBILE_BANK_BFF_SESSION'}}
  before=len(c.calls);record=await c.call('bank.customer.get',{'id':uid},context);envelope=record.get('data',{});entity=envelope.get('data',envelope);assert entity.get('id')==uid,(uid,list(entity));raw=canonical(record).encode();results.append({'userId':uid,'customerId':entity['id'],'coreCapabilitiesHttpStatus':status,'customerHttpStatus':200,'sourceEnvelopeSha256':hashlib.sha256(raw).hexdigest(),'canonicalBytes':len(raw),'authorizationRevision':record.get('meta',{}).get('authorization_revision'),'dataMode':envelope.get('meta',{}).get('data_mode'),'connectorHttpRecords':c.calls[before:]})
 print(json.dumps({'status':'PASS_PLATFORM_CLOUD_CONNECTOR_ALL_22_CUSTOMER_READS','applicationId':'mobile-bank-bff','count':len(results),'results':results,'httpRecords':len(c.calls),'generationRequests':0,'credentialValuesPrinted':False}))
asyncio.run(check())
'''.replace('__IDS__',repr(ids))
 # Run in the already-installed Worker venv; no dependency install or copied runtime.
 s=connect()
 try:r=run(s,"/opt/yitong-uap/full/runtime/worker-venv/bin/python - <<'PY'\n"+code+'\nPY',sudo=True,timeout=55)
 finally:s.close()
 if r['exitCode']:write(WORK/'BANK-READS-FAILURE.json',r);raise RuntimeError(r['stderr'][-1200:])
 v=json.loads(r['stdout']);write(WORK/'CLOUD-ALL-22-BANK-READS.json',v);print(json.dumps({'status':v['status'],'customers':v['count'],'httpRecords':v['httpRecords'],'realModelRunsStarted':0}))

def verify_history():
 c=client();old='6614d064-6b4c-4079-9827-4d8922014deb';v=c.original_run(old,user_id='P3401000002');assert v['httpStatus']==200 and v['response']['runId']==old
 write(WORK/'HISTORICAL-RUN-READBACK.json',v);folder=WORK/'history';folder.mkdir(exist_ok=True);file=v['response']['reportFiles'][0];r=c.download(file,folder/'original-evidence.json',user_id='P3401000002');assert r['sha256']=='caa750ef81f1b34f747ee05cebcd57c0881750dcd63c69b594f095aca0033379';write(folder/'receipt.json',r)
 checks=[]
 for uid in ['P3401000001','cust_27183384b96277b0c23d4d19']:
  denied=c.original_run(old,user_id=uid);assert denied['httpStatus']==404;checks.append({'name':'other-authorized-user-original-run-denied','userId':uid,'httpStatus':404})
  denied=c.request('/report/download?'+urlencode({'file':file['file'],'userId':uid}));assert denied['httpStatus']==404;checks.append({'name':'other-authorized-user-original-file-denied','userId':uid,'httpStatus':404})
  denied=c.request('/agent/chat',{'agent':'bank-wealth-agent','userId':uid,'question':'继续之前的需求','requestId':'all22-deny-other-session','conversationId':v['response']['conversationId']});assert denied['httpStatus']==404;checks.append({'name':'other-authorized-user-session-denied','userId':uid,'httpStatus':404,'modelStarted':False})
 write(WORK/'HISTORY-ISOLATION-ACCEPTANCE.json',{'historicalOriginalBytesUnchanged':True,'originalReceipt':r,'checks':checks,'modelRunsStarted':0});print(json.dumps({'historicalEvidenceSha256':r['sha256'],'isolationChecks':len(checks),'modelRunsStarted':0}))

def start_sample(name,user):
 c=client();folder=WORK/'real-runs';folder.mkdir(exist_ok=True);initial=folder/(name+'-initial.json');attempt=folder/(name+'-request.json')
 if initial.exists():print('Original '+name+' sample already submitted; query original only');return
 body={'agent':'bank-wealth-agent','userId':user,'question':'我有5万元闲钱，90天以内，首次购买，可以接受本金随市场波动，偏好收益。','requestId':'mobile-all22-same-request-key-20261112'}
 if attempt.exists():value=c.original_run(body['requestId'],user_id=user)
 else:write(attempt,body);value=c.request('/agent/chat',body)
 write(initial,value);v=value['response'];assert 'runId' in v,(name,value);print(json.dumps({'case':name,'userId':user,'httpStatus':value['httpStatus'],'runId':v['runId'],'status':v['status']},ensure_ascii=False))

def start_first():start_sample('p1-wealth','P3401000001')
def start_second():
 previous=read(WORK/'real-runs/p1-wealth-current.json')['response'];assert previous['status'] not in ['CREATED','RUNNING','UNKNOWN','APPROVED','CANCEL_REQUESTED']
 start_sample('cust-wealth','cust_27183384b96277b0c23d4d19')

def poll():
 c=client();out=[]
 for name in ['p1-wealth','cust-wealth']:
  initial=WORK/'real-runs'/(name+'-initial.json')
  if not initial.exists():continue
  old=read(initial)['response'];v=c.original_run(old['runId'],user_id=old['userId']);write(WORK/'real-runs'/(name+'-current.json'),v);r=v['response'];out.append({'case':name,'userId':r.get('userId'),'runId':r.get('runId'),'status':r.get('status'),'businessState':r.get('businessState'),'cards':r.get('cards'),'error':r.get('error')})
 print(json.dumps(out,ensure_ascii=False))

def verify_runs():
 c=client();summaries=[];checks=[];folder=WORK/'real-runs'
 for name in ['p1-wealth','cust-wealth']:
  value=read(folder/(name+'-current.json'));v=value['response'];assert v['status'] not in ['CREATED','RUNNING','UNKNOWN','APPROVED','CANCEL_REQUESTED']
  request=read(folder/(name+'-request.json'));assert v['userId']==request['userId'] and v['applicationId']=='mobile-bank-bff'
  repeat=c.request('/agent/chat',request);assert repeat['response']['runId']==v['runId'];write(folder/(name+'-repeat-original.json'),repeat)
  row={k:v.get(k) for k in ['runId','userId','applicationId','requestId','conversationId','status','businessState','answer','error','source','reportFiles']};row['case']=name
  if v['reportFiles']:
   target=folder/v['runId'];target.mkdir(exist_ok=True);receipt=c.download(v['reportFiles'][0],target/'evidence.json',user_id=v['userId']);write(target/'download-receipt.json',receipt);e=read(target/'evidence.json');binding=e['context']['businessSubject'];assert binding['applicationId']=='mobile-bank-bff' and binding['userId']==binding['customerId']==v['userId'];decision=next(s['output'] for s in e['skillExecution'] if s['skillId']=='recommend-products');row.update(businessSubject=binding,modelRoutes=[{k:m.get(k) for k in ['provider','model','schema','providerResponseId']} for m in e.get('modelRoutes',[])],skills=[{k:s.get(k) for k in ['skillId','guidanceLoaded','toolExecuted','outputChecked','status']} for s in e.get('skillExecution',[])],tools=[{k:t.get(k) for k in ['capabilityId','status']} for t in e.get('toolExecution',[])],bankHttpRecords=len(decision.get('toolRecords',[])),candidateCount=decision.get('candidateCount'),unknownCount=decision.get('unknownCount'),receipt=receipt)
  summaries.append(row)
 a,b=summaries;assert a['runId']!=b['runId'] and a['conversationId']!=b['conversationId'] and a['requestId']==b['requestId']
 for current,other in [(a,b),(b,a)]:
  r=c.original_run(current['runId'],user_id=other['userId']);assert r['httpStatus']==404;checks.append({'name':'sampled-other-customer-run-denied','runId':current['runId'],'requestingUser':other['userId'],'httpStatus':404})
  r=c.request('/agent/chat',{'agent':'bank-wealth-agent','userId':other['userId'],'question':'继续这段对话','requestId':'all22-sampled-session-isolation','conversationId':current['conversationId']});assert r['httpStatus']==404;checks.append({'name':'sampled-other-customer-session-denied','httpStatus':404})
  for f in current['reportFiles']:
   r=c.request('/report/download?'+urlencode({'file':f['file'],'userId':other['userId']}));assert r['httpStatus']==404;checks.append({'name':'sampled-other-customer-file-denied','runId':current['runId'],'httpStatus':404})
 result={'status':'PASS_REAL_APPLICATION_IDENTITY_ROUTING_WITH_RECORDED_BUSINESS_GATE_FAILURE','applicationId':'mobile-bank-bff','realRequests':2,'all22ModelRecommendationsTested':False,'sameRequestIdAcrossBankUsersCreatesSeparateOriginalRuns':True,'samples':summaries,'isolationChecks':checks,'automaticGenerationRetries':0,'outcomeBoundary':'Customer scope, actual authorized data reads and isolation passed. Business recommendation outcomes remain PARTIAL/NEED_DATA or FAILED and are not rewritten.'}
 write(WORK/'REAL-RUN-ACCEPTANCE.json',result);print(json.dumps({'samples':[{k:r.get(k) for k in ['userId','runId','status','businessState','bankHttpRecords','candidateCount']} for r in summaries],'isolationChecks':len(checks),'automaticGenerationRetries':0},ensure_ascii=False))

def final_verify():
 ids=read(WORK/'AUTHORIZED-INPUT.json')['customerIds'];original=read(WORK/'SCOPE-SYNC.json');sample=read(WORK/'REAL-RUN-ACCEPTANCE.json');rids=[v['runId'] for v in sample['samples']]
 code=r'''from pathlib import Path
import copy,json,hashlib,subprocess
root=Path('/opt/yitong-uap/full');private=root/'shared/external-bank-private-20261112';p=root/'shared/bank-data-private-20261112/profile.json';current=json.loads(p.read_bytes());old=json.loads((private/'mobile-all22-20261112/bank-profile-before.json').read_bytes());subject='mobile-bank-p3401000002';app=current['externalApplications'][subject]
assert len(app['userCustomers'])==22 and set(app['userCustomers'])==set(__IDS__)
assert all(uid==cid for uid,cid in app['userCustomers'].items()) and app['revision']=='1' and app['scopeRevision']=='20261112-mobile-bank-all22-r1'
other=copy.deepcopy(current);other['externalApplications'][subject]=old['externalApplications'][subject];assert other==old,'Unrelated profile sections changed'
units={u:{k:subprocess.check_output(['systemctl','show',u,'-p',k,'--value'],text=True).strip() for k in ['MainPID','ActiveState','WorkingDirectory']} for u in __UNITS__}
assert units==__UNITS__,'Protected service PID, source or state changed'
runs=[]
for rid in __RIDS__:
 sql="SELECT json_build_object('status',status,'request',request_payload::jsonb,'result',result_payload::jsonb) FROM agent_runs WHERE id='"+rid+"'";v=json.loads(subprocess.check_output(['docker','exec','yitong-uap-full-live-postgres-1','psql','-U','uap_admin','-d','uap','-t','-A','-c',sql],text=True));binding=v['request']['_businessSubject'];assert binding['applicationId']=='mobile-bank-bff' and binding['userId']==binding['customerId'] and binding['userId'] in app['userCustomers'];runs.append({'runId':rid,'status':v['status'],'bankUser':binding,'questionContainsUserId':binding['userId'] in v['request'].get('inputs',{}).get('message',''),'error':v['result'].get('error')})
print(json.dumps({'status':'FINAL_LIVE_SCOPE_AND_IDENTITY_VERIFIED','currentProfileSha256':hashlib.sha256(p.read_bytes()).hexdigest(),'customerCount':len(app['userCustomers']),'scopeRevision':app['scopeRevision'],'bindingRevisionPreserved':app['revision'],'unrelatedProfileSectionsUnchanged':True,'servicesUnchanged':True,'units':units,'runs':runs,'serviceRestarts':0}))
'''.replace('__IDS__',repr(ids)).replace('__UNITS__',repr(original['beforeUnits'])).replace('__RIDS__',repr(rids))
 result=remote(code,'FINAL-CLOUD-VERIFICATION',timeout=25)
 s=connect()
 try:after=audit(s)
 finally:s.close()
 write(WORK/'PROTECTED-AFTER.json',after);before=read(WORK/'PROTECTED-BEFORE.json');assert before['containers']==after['containers'] and before['configs']==after['configs'],'Other business containers differ from baseline'
 protection={'status':'PASS_UNCHANGED_SERVICES_AND_BUSINESS_CONTAINERS','otherBusinessContainers':len(after['containers']),'containerMetadataAndGatewayConfigsUnchanged':True,'platformServicesUnchanged':len(result['units']),'serviceRestarts':0,'publicPortsAdded':[]};write(WORK/'SERVICE-PROTECTION.json',protection);print(json.dumps(protection))

if __name__=='__main__':
 parser=argparse.ArgumentParser();parser.add_argument('action',choices=['sync','verify_public','verify_bank','verify_history','start_first','start_second','poll','verify_runs','final_verify']);globals()[parser.parse_args().action]()
