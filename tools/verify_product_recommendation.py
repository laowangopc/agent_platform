"""Live platform acceptance with persistent original-run checkpoints; no paid replay."""
from pathlib import Path
import argparse,json,hashlib,time,sys
from verify_full_platform import api
from product_recommendation_delivery import WORK,PROJECT,write

ROOT=PROJECT/'resources/product-recommendation-20261112'

def publish():
    for filename in ['package.json','package-canary.json']:
        package=json.loads((ROOT/filename).read_text('utf-8'));path='/packages/'+package['id']+'/versions/'+package['version'];known=next((r for r in api('/packages') if r['id']==package['id'] and r['version']==package['version']),None)
        if known is None:write(WORK/(package['id']+'-imported.json'),api('/packages',package))
        current=api(path)
        if current['status']!='PUBLISHED':current=api(path+'/publish',{});write(WORK/(package['id']+'-published.json'),current)
        assert current['status']=='PUBLISHED'
        deployments=api('/environments/yitong-live/deployments');old=next((r for r in deployments if r.get('package_id',r.get('packageId'))==package['id']),None)
        if old and old.get('package_version',old.get('version'))==package['version']:continue
        revision=old['revision'] if old else 0;result=api('/environments/yitong-live/deploy',{'packageId':package['id'],'version':package['version'],'expectedRevision':revision});write(WORK/(package['id']+'-deployed.json'),result)
    print(json.dumps({'status':'PACKAGES_PUBLISHED_DEPLOYED','businessApproval':False}))

def wait(directory,run_id):
    record=api('/banking/runs/'+run_id)
    for _ in range(140):
        if record['status'] not in {'CREATED','RUNNING','APPROVED'}:break
        time.sleep(1);record=api('/banking/runs/'+run_id);write(directory/'current.json',record)
    write(directory/'final.json',record)
    if record['status'] in {'CREATED','RUNNING','APPROVED'}:raise RuntimeError('Original run still active; poll it, do not submit another request')
    original=api('/runs/'+run_id);write(directory/'original-run.json',original)
    if record.get('artifactId'):write(directory/'evidence.json',api(record['evidencePath']))
    if record['status']=='FAILED':raise RuntimeError(json.dumps({'runId':run_id,'error':original.get('error')}))
    return record,original

def execute(kind):
    directory=WORK/'live'/kind;directory.mkdir(parents=True,exist_ok=True)
    mode='loan' if kind in {'loan','loan-model','loan-unsupported-channel'} else 'auto' if kind=='dialogue-first' else 'wealth'
    session_file=directory/'session.json'
    if session_file.exists():session=json.loads(session_file.read_text('utf-8'))
    else:session=api('/banking/sessions',{'clientSessionId':'product-recommendation-'+kind+'-20261112-v1','mode':mode});write(session_file,session)
    if kind=='dialogue-followup':
        first=json.loads((WORK/'live/dialogue-first/session.json').read_text('utf-8'));session=api('/banking/sessions/'+first['id']);write(session_file,session)
    intent={};message='';execution='model' if kind in {'loan-model','dialogue-first','dialogue-followup','wealth-model'} else 'deterministic'
    if kind in {'loan','loan-model','loan-unsupported-channel'}:
        intent={'amount':{'amount_minor':10000000,'currency':'CNY','scale':2},'term_months':36,'purpose':'decoration','guarantee':'credit','channel':'mobile' if kind!='loan-unsupported-channel' else 'unknown_ungranted_channel','stage':'consultation','decoration_house_relation':'self'}
        message='咨询装修贷款，金额10万元，36个月，信用方式，自有住房。'
    elif kind=='dialogue-first':message='我有5万元，想买90天以内的高收益理财产品。'
    elif kind=='dialogue-followup':message='我接受本金随市场波动，本次是首次购买，金额5万元、90天以内继续保留。'
    else:
        intent={'amount':{'amount_minor':5000000,'currency':'CNY','scale':2},'principal_requirement':'accept_fluctuation','purchase_stage':'initial','cash_need_date':'2027-12-31','channel':'mobile','stage':'consultation'}
        message='理财咨询，金额5万元，首次购买，我接受本金波动，最晚用款日2027年12月31日。'
    planned=directory/'request-planned.json';initial=directory/'initial.json'
    if initial.exists():record=json.loads(initial.read_text('utf-8'))
    else:
        body=json.loads(planned.read_text('utf-8')) if planned.exists() else {'clientRequestId':'request-2' if kind=='dialogue-followup' else 'request-1','expectedRevision':session['revision'],'message':message,'intent':intent,'executionMode':execution}
        if not planned.exists():write(planned,body)
        record=api('/banking/sessions/'+session['id']+'/messages',body);write(initial,record)
    if not record.get('runId'):raise RuntimeError('Unknown submission; preserve original request ID')
    record,original=wait(directory,record['runId']);evidence=json.loads((directory/'evidence.json').read_text('utf-8'));decision=record['decision']
    tools=[x['capabilityId'] for x in evidence['toolExecution']];assert tools==['bank.recommend.prepare','semantic.shacl.validate','strategy.rank','recommendation.deliver'],tools
    assert decision['businessApproval'] is False and decision['gateReceipts'];assert (decision.get('ontologyBinding') or {}).get('sourceBundle')=='wealth-loan@1.0.2' or decision['state']=='NEED_INPUT'
    if kind=='dialogue-first':assert decision['state']=='NEED_INPUT' and decision['intent']['amount']['amount_minor']==5000000 and decision['intent']['max_term_days']==90 and decision['missingQuestions']
    if kind=='dialogue-followup':assert decision['intent']['max_term_days']==90 and decision['intent']['principal_requirement']=='accept_fluctuation'
    if kind in {'loan','loan-model'}:assert decision['state']=='RECOMMENDED' and decision['confirmedCount']>0 and decision['compliance']['checkedFocusCount']>0
    if execution=='model':assert original['result']['modelUsed'] is True and any(x['schema']=='product_recommendation_intent' for x in evidence['modelRoutes'])
    repeated=api('/banking/sessions/'+session['id']+'/messages',json.loads(planned.read_text('utf-8')));assert repeated['runId']==record['runId'] and repeated['artifactId']==record['artifactId']
    raw=(directory/'evidence.json').read_bytes();result={'status':'PASS_TECHNICAL','kind':kind,'runId':record['runId'],'runStatus':record['status'],'state':decision['state'],'candidateCount':decision['candidateCount'],'confirmedCount':decision['confirmedCount'],'unknownCount':decision['unknownCount'],'artifactId':record['artifactId'],'evidenceSha256':hashlib.sha256(raw).hexdigest(),'bytes':len(raw),'modelResponses':len(evidence.get('modelRoutes',[])),'tools':tools,'shaclStatus':decision['compliance']['status'],'shaclFocusCount':decision['compliance']['checkedFocusCount'],'strategy':decision['ranking']['assignment'],'idempotentOriginalReused':True,'businessApproval':False};write(directory/'ACCEPTANCE.json',result);print(json.dumps(result,ensure_ascii=False))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['publish','loan','loan-model','wealth','wealth-model','dialogue-first','dialogue-followup','loan-unsupported-channel']);args=p.parse_args();publish() if args.action=='publish' else execute(args.action)
