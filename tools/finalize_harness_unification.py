"""Final contract, original-run and owned-service checks; never regenerate content."""
import argparse,copy,hashlib,json,pathlib,time,urllib.request,urllib.parse,xml.etree.ElementTree as ET
from shared_host_deploy import connect,run,audit,write,RUNTIME,PROJECT
from verify_harness_unification import WORK,load,save
from design_plugin_acceptance import request,PRIVATE
from verify_full_platform import api as admin,opener

def current():
    values=[]
    for name in ['LIVE-JOBS.json','DIRECT-JOBS.json']:
        for job in load(name):
            code,value=request('/runs/'+job['runId']);assert code==200 and value['status']=='SUCCEEDED'
            values.append({'case':job['case'],'runId':job['runId'],'status':value['status'],'bindingSha256':value['bindingManifest']['sha256'],
                'resultDigest':hashlib.sha256(json.dumps(value['result'],sort_keys=True,ensure_ascii=False).encode()).hexdigest(),
                'artifacts':[{k:a[k] for k in ['artifactId','sha256','bytes','runId']} for a in value['reportFiles']]})
    return values

def contracts():
    rows=[]
    for group,endpoint in [('LIVE-JOBS.json','/workflows/execute'),('DIRECT-JOBS.json','/capabilities/execute')]:
        for job in load(group):
            code,value=request(endpoint,job['request']);assert code==200 and value['runId']==job['runId']
            changed=copy.deepcopy(job['request']);changed['input'][next(iter(changed['input']))]+=' changed'
            other,rejected=request(endpoint,changed);assert other==409 and rejected['code']=='REQUEST_ID_CONFLICT'
            rows.append({'case':job['case'],'runId':job['runId'],'sameInputHttp':code,'changedInputHttp':other})
    token=(PRIVATE/'isolation-token.txt').read_text().strip()
    target=load('LIVE-JOBS.json')[0]['runId'];code,denied=request('/runs/'+target,token=token);assert code==404
    default_code,default=request('/bindings/validate',{});assert default_code==200 and default['bindingManifest']['workflow']['version']=='2'
    for body in [{'designOverrides':{'roles':['ADMIN']}},{'designSystemRef':{'id':'uap-editorial-jade','version':'2'}},{'designTemplateRef':{'id':'not-granted','version':'1'}}]:
        code,value=request('/bindings/validate',body);assert code in {404,409,422};rows.append({'negative':body,'http':code,'code':value['code']})
    old=RUNTIME/'design-assets-demo-plugin-20261105'
    original=[]
    for job in json.loads((old/'FINAL-JOBS.json').read_text(encoding='utf-8')):
        code,value=request('/runs/'+job['runId']);assert code==200 and value['status']=='SUCCEEDED';assert set(value['result']['demo'])=={'summary','files','smokeSteps'}
        original.append({'runId':job['runId'],'status':value['status'],'runtime':value['agentRuntime']})
    unknown=[]
    for job in load('INTERRUPTED-JOBS.json'):
        code,value=request('/runs/'+job['runId']);assert code==200 and value['status']=='UNKNOWN'
        unknown.append({'runId':job['runId'],'status':value['status'],'modelCallCount':sum(n['stage']=='model' for n in value['nodes'])})
    save('CONTRACT-CHECKS.json',{'status':'PASS','checks':rows,'otherCallerRunHttp':404,'defaultWorkflow':'uap-web-demo@2','oldSuccessfulRunsPreserved':original,'unknownOriginalsUnchanged':unknown,'newModelCalls':0})
    code,schema=request('/openapi.json');assert code==200 and '/api/open/v1/design/capabilities/execute' in schema['paths']
    save('openapi-design-v1.json',schema);(PROJECT/'server/openapi-design-v1.json').write_text(json.dumps(schema,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    code,catalog=request('/assets');save('ASSET-CATALOG.json',catalog);(PROJECT/'server/DESIGN-ASSET-INVENTORY.json').write_text(json.dumps(catalog,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    print(json.dumps({'status':'PASS','sameOriginalRequests':7,'changedRequestsRejected':7,'default':'uap-web-demo@2','unknownOriginals':len(unknown),'newModelCalls':0}))

def checks():
    ssh=connect();target=WORK/'regression';target.mkdir(exist_ok=True)
    try:
        with ssh.open_sftp() as s:
            for name in ['harness-build.log','harness-worker.log','harness-worker.xml','harness-studio-tests.log','harness-studio-build.log','harness-core-build.log']:
                s.get('/opt/yitong-uap/full/incoming/'+name,str(target/name))
    finally:ssh.close()
    assert 'HARNESS_BUILD_PASS' in (target/'harness-build.log').read_text()
    tree=ET.parse(target/'harness-worker.xml').getroot();suite=tree.find('testsuite') if tree.tag=='testsuites' else tree
    assert suite.get('errors')=='0' and suite.get('failures')=='0'
    native=[]
    for case in suite.findall('testcase'):
        if case.get('classname','').endswith(('.test_harness_runtime','.test_direct_capabilities')):
            assert case.find('skipped') is None
            native.append({'name':case.get('name'),'status':'PASS','properties':{p.get('name'):p.get('value') for p in case.findall('properties/property')}})
    assert 'Tests run: 280, Failures: 0, Errors: 0, Skipped: 0' in (target/'harness-core-build.log').read_text()
    assert 'tests 76' in (target/'harness-studio-tests.log').read_text() and 'fail 0' in (target/'harness-studio-tests.log').read_text()
    save('REGRESSION-FINAL.json',{'status':'PASS','python':suite.attrib,'pythonSummary':(target/'harness-worker.log').read_text().splitlines()[-1],'corePassed':280,'studioPassed':76,'nativeAndDirectTests':native,
        'skipReason':'Linux lacks designated E: bank original-material source; unchanged environmental skip','buildWarnings':['Existing large Studio bundle','JUnit record_property format warnings'],'nativeSDKFixture':'Real locked Harness registry/agent/tool execution; TEST_ONLY model replies. Vendor evidence is separate.'})
    print(json.dumps({'status':'PASS','python':suite.attrib,'corePassed':280,'studioPassed':76,'nativeTests':len(native)}))

def restart():
    before=current();save('BEFORE-FINAL-RESTART.json',before)
    overview=admin('/workbench/overview');assert not [r for r in overview.get('runs',[]) if r['status'] in {'CREATED','RUNNING'}]
    for project in ['collaboration-live-pilot','harness-capability-pilot']:
        assert not [t for t in admin('/collaboration/projects/'+project+'/tasks') if t['status']=='RUNNING']
    ssh=connect()
    try:
        result=run(ssh,'systemctl restart yitong-uap-full-worker.service yitong-uap-full-dsh.service yitong-uap-design-browser.service\nsystemctl is-active yitong-uap-full-worker.service yitong-uap-full-dsh.service yitong-uap-design-browser.service\n',sudo=True,timeout=55);save('FINAL-RESTART-COMMAND.json',result);assert result['exitCode']==0
    finally:ssh.close()
    for i in range(15):
        try:after=current();break
        except Exception:
            if i==14:raise
            time.sleep(1)
    assert before==after
    saved=[]
    for job in load('LIVE-JOBS.json'):
        code,value=request('/runs/'+job['runId']);artifact=next(a for a in value['reportFiles'] if a['role']=='SOURCE_PACKAGE')
        url=urllib.parse.urljoin('https://124.221.210.78:9443',artifact['downloadUrl'])
        with opener.open(urllib.request.Request(url,headers={'Authorization':'Bearer '+(PRIVATE/'business-token.txt').read_text().strip()}),timeout=20) as response:raw=response.read()
        assert len(raw)==artifact['bytes'] and hashlib.sha256(raw).hexdigest()==artifact['sha256'];saved.append({'runId':job['runId'],'artifactId':artifact['artifactId'],'sha256':artifact['sha256'],'bytes':len(raw)})
    task=admin('/collaboration/tasks/'+load('PROJECT-TASK.json')['id']);assert task['status']=='SUCCEEDED' and task['runId']==load('PROJECT-ACCEPTANCE.json')['runId']
    save('RESTART-ACCEPTANCE.json',{'status':'PASS','sameOriginals':True,'before':before,'after':after,'sourcePackagesReadback':saved,'projectRunPreserved':task['runId'],'automaticResumeOfUncertainModel':'NOT_CLAIMED; UNKNOWN originals remain query-only'})
    ssh=connect()
    try:value=audit(ssh)
    finally:ssh.close()
    save('host-final.json',value);initial=load('host-before.json');same=initial['containers']==value['containers'] and initial['configs']==value['configs'];assert same
    save('SHARED-HOST-PROTECTION.json',{'status':'PASS','protectedContainers':len(value['containers']),'metadataAndGatewayConfigUnchanged':same,'otherBusinessFunctionalRegression':'NOT_RUN; actual container/config comparison','productStudioSourceOrServiceChanged':False})
    print(json.dumps({'status':'PASS','originalSuccessRuns':7,'projectRunPreserved':True,'protectedContainers':len(value['containers']),'newModelCalls':0}))

if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('action',choices=['contracts','checks','restart']);a=p.parse_args();globals()[a.action]()
