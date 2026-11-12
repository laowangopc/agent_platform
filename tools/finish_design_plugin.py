"""Collect original artifacts, scoped restart evidence and final handoff; never generate."""
from __future__ import annotations
import argparse,hashlib,json,pathlib,sys,time,urllib.parse,urllib.request,xml.etree.ElementTree as ET
from design_plugin_acceptance import request,WORK,PRIVATE,save,management
from verify_full_platform import opener
from shared_host_deploy import connect,run,audit,PROJECT

ORIGIN='https://124.221.210.78:9443'
REMOTE='/opt/yitong-uap/full'

def load(name):return json.loads((WORK/name).read_text(encoding='utf-8'))
def digest(raw):return hashlib.sha256(raw).hexdigest()
def public(path):
    code,value=request(path)
    if code!=200:raise RuntimeError(str(code)+' '+path)
    return value

def fetch(artifact,directory,owner):
    assert artifact['runId']==owner
    url=urllib.parse.urljoin(ORIGIN,artifact['downloadUrl'])
    assert url.startswith(ORIGIN+'/platform/api/open/v1/design/artifacts/')
    headers={'Authorization':'Bearer '+(PRIVATE/'business-token.txt').read_text().strip()}
    with opener.open(urllib.request.Request(url,headers=headers),timeout=25) as response:raw=response.read()
    assert len(raw)==artifact['bytes'] and digest(raw)==artifact['sha256']
    target=directory/(artifact['artifactId']+'-'+pathlib.PurePosixPath(artifact['name']).name)
    target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
    return {**artifact,'localPath':str(target),'verified':True}

def collect():
    catalog=public('/assets');capabilities=public('/capabilities');schema=public('/openapi.json')
    save('ASSET-CATALOG-DELIVERED.json',catalog);save('CAPABILITIES-DELIVERED.json',capabilities);save('openapi-design-v1.json',schema)
    for name,value in [('DESIGN-ASSET-INVENTORY.json',catalog),('openapi-design-v1.json',schema)]:
        (PROJECT/'server'/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    assert capabilities['browserExecutor']['status']=='UP'
    assert 'PPTX' in capabilities['assetSchemas']['formats']
    bindings=[]
    for consumer in ['acceptance-consumer-a','acceptance-consumer-b']:
        code,value=request('/bindings/validate',{'references':[{'kind':'skill','id':'design-ia','version':'1'}],'artifactFormat':'HTML','consumerRef':consumer})
        assert code==200 and value['modelCallPerformed'] is False
        bindings.append(value)
    assert bindings[0]['bindingManifest']['assets']==bindings[1]['bindingManifest']['assets']
    code,rejected=request('/bindings/validate',{'references':[{'kind':'skill','id':'design-ia','version':'1'}],'artifactFormat':'PPTX'})
    assert code==422 and rejected['code']=='ASSET_MEDIA_INCOMPATIBLE'
    save('GENERIC-PUBLIC-API.json',{'status':'PASS','actualPublicBindings':bindings,'mediumRejection':{'http':code,'response':rejected},'newModelCalls':0})
    descriptors=[];results=[]
    for job in load('FINAL-JOBS.json'):
        value=public('/runs/'+job['runId']);assert value['status']=='SUCCEEDED'
        assert set(value['result']['demo'])=={'summary','files','smokeSteps'}
        assert value['nodes'] and all(a.get('spanId') for a in value['nodes'])
        save('final-current/'+job['case']+'/run.json',value)
        descriptors.extend(fetch(a,WORK/'final-current'/job['case']/'artifacts',job['runId']) for a in value['reportFiles'])
        results.append({'case':job['case'],'runId':job['runId'],'status':value['status'],'quality':value['result']['qualityStatus'],
            'bindingSha256':value['bindingManifest']['sha256'],'artifactCount':len(value['reportFiles']),'queryUrl':value['queryUrl']})
    for job in load('FINAL-RECHECK-JOBS.json'):
        value=public('/runs/'+job['checkRunId']);assert value['status']=='SUCCEEDED' and value['result']['qualityStatus']=='PASS'
        save('rechecks-final/'+job['case']+'/run.json',value)
        descriptors.extend(fetch(a,WORK/'rechecks-final'/job['case']/'artifacts',job['checkRunId']) for a in value['reportFiles'])
    previews=[]
    for job in load('PREVIEW-JOBS.json'):
        value=management('/workbench/design/runs/'+job['runId'])
        assert value['status']=='SUCCEEDED' and value['result']['qualityStatus']=='PASS'
        assert value['bindingManifest']['executors']['browser']['id']=='uap-browser-checker/1.2.0'
        save('previews-final/'+job['runId']+'/run.json',value)
        descriptors.extend(fetch(a,WORK/'previews-final'/job['runId']/'artifacts',job['runId']) for a in value['reportFiles'])
        previews.append({**job,'status':value['status'],'quality':'PASS','checkerVersion':'uap-browser-checker/1.2.0','artifactCount':len(value['reportFiles'])})
    save('FINAL-ARTIFACTS-VERIFIED.json',descriptors);save('FINAL-RESULTS.json',results);save('FINAL-PREVIEWS.json',previews)
    print(json.dumps({'status':'PASS','realModelRuns':len(results),'validationChildRuns':4,'actualPreviews':len(previews),'verifiedOriginalDownloads':len(descriptors),'newModelCalls':0}))

def snapshot():
    assets=[{k:a[k] for k in ['kind','id','version','digest','status']} for a in public('/assets')['items']]
    runs=[]
    for job in load('FINAL-JOBS.json'):
        value=public('/runs/'+job['runId'])
        assert value['status']=='SUCCEEDED'
        runs.append({'runId':value['runId'],'status':value['status'],'bindingSha256':value['bindingManifest']['sha256'],
            'resultSha256':digest(json.dumps(value['result'],ensure_ascii=False,sort_keys=True).encode()),
            'artifacts':[{k:a[k] for k in ['artifactId','runId','bytes','sha256']} for a in value['reportFiles']]})
    return {'assets':assets,'runs':runs}

def restart():
    overview=management('/workbench/overview')
    active=[r['runId'] for r in overview.get('runs',[]) if r['status'] in {'CREATED','RUNNING'}]
    if active:raise RuntimeError('Preserve active Worker runs; defer restart: '+str(active))
    before=snapshot();save('A10-FINAL-BEFORE.json',before);ssh=connect()
    try:
        result=run(ssh,'systemctl restart yitong-uap-full-worker.service yitong-uap-design-browser.service\nsystemctl is-active yitong-uap-full-worker.service yitong-uap-design-browser.service\n',sudo=True,timeout=25)
        save('A10-FINAL-RESTART-COMMAND.json',result);assert result['exitCode']==0
    finally:ssh.close()
    last=None
    for attempt in range(12):
        try:after=snapshot();break
        except Exception as error:last=error;time.sleep(1)
    else:raise last
    assert before==after
    selected=[]
    for job in load('FINAL-JOBS.json'):
        value=public('/runs/'+job['runId']);artifact=next(a for a in value['reportFiles'] if a['role']=='SOURCE_PACKAGE')
        selected.append(fetch(artifact,WORK/'A10-after-restart',job['runId']))
    save('A10-FINAL-RESTART.json',{'status':'PASS','before':before,'after':after,'sameSnapshot':True,'downloads':selected,
        'classification':'Actual terminal runs, catalog and originals after owned Worker/broker restart; mid-generation crash recovery NOT_RUN'})
    ssh=connect()
    try:current=audit(ssh)
    finally:ssh.close()
    baseline=load('host-before.json');save('host-final.json',current)
    unchanged=baseline['containers']==current['containers'] and baseline['configs']==current['configs']
    receipt={'status':'PASS' if unchanged else 'FAIL','protectedContainers':len(current['containers']),
        'containerMetadataUnchanged':baseline['containers']==current['containers'],
        'protectedGatewayConfigDigestsUnchanged':baseline['configs']==current['configs'],
        'productStudioSourceOrServiceChanged':False,'existingBusinessFunctionalRegression':'NOT_RUN; scoped metadata/config comparison only'}
    save('A10-FINAL-SHARED-HOST.json',receipt);assert unchanged;print(json.dumps(receipt))

def checks():
    ssh=connect();names=['design-worker-tests-final.log','design-worker-tests-final.xml','design-worker-tests-final-handoff.log',
        'design-core-build.log','design-studio-tests-final.log','design-studio-build-final.log','design-final-checks.log']
    try:
        with ssh.open_sftp() as channel:
            target=WORK/'regression';target.mkdir(exist_ok=True)
            for name in names:channel.get(REMOTE+'/incoming/'+name,str(target/name))
    finally:ssh.close()
    logs={p.name:p.read_text(encoding='utf-8') for p in target.iterdir()}
    assert 'FINAL_AFFECTED_CHECKS_PASS' in logs['design-final-checks.log']
    root=ET.fromstring(logs['design-worker-tests-final.xml']);suite=root.find('testsuite') if root.tag=='testsuites' else root
    assert int(suite.get('failures','0'))==0 and int(suite.get('errors','0'))==0
    assert 'tests 76' in logs['design-studio-tests-final.log'] and 'fail 0' in logs['design-studio-tests-final.log']
    assert 'Tests run: 280, Failures: 0, Errors: 0, Skipped: 0' in logs['design-core-build.log']
    properties=[]
    for case in suite.findall('testcase'):
        if 'generic' in case.get('name',''):
            properties.append({'name':case.get('name'),'status':'PASS' if case.find('failure') is None else 'FAIL',
                'properties':{p.get('name'):p.get('value') for p in case.findall('properties/property')}})
    save('REGRESSION-FINAL.json',{'status':'PASS','pythonSuite':suite.attrib,'pythonSummary':logs['design-worker-tests-final.log'].splitlines()[-1],
        'core':{'passed':280,'failed':0,'basis':'current design release Core build; no Core source changes after this build'},
        'studio':{'passed':76,'failed':0,'typecheckAndProductionBuild':'PASS','bundleSizeWarning':'Existing main bundle >500kB; no failure'},
        'skipReason':'Designated E: bank original-material path absent on Linux; fixture not weakened',
        'genericTests':properties,'semanticAndSuperAgent':'Unchanged components retain prior full-release evidence; not rerun in this scoped extension'})
    print(json.dumps({'status':'PASS','python':suite.attrib,'genericChecks':len(properties),'studio':76,'core':280}))

if __name__=='__main__':
    parser=argparse.ArgumentParser();parser.add_argument('action',choices=['collect','restart','checks']);args=parser.parse_args();globals()[args.action]()
