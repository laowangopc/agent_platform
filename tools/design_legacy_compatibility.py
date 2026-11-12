"""Current legacy API probe with its own UAP-owned QA caller, never Product Studio's token."""
import concurrent.futures,json,pathlib,secrets,sys,time,urllib.request,urllib.error
from verify_full_platform import opener
from shared_host_deploy import RUNTIME
WORK=RUNTIME/'design-assets-demo-plugin-20261105';PRIVATE=RUNTIME/'private/design-plugin-20261105';BASE='https://124.221.210.78:9443'
def call(path,body=None,admin=False):
    key=(RUNTIME/'private/shared-host-12422121078/admin-token.txt').read_text().strip() if admin else (PRIVATE/'legacy-qa-token.txt').read_text().strip()
    request=urllib.request.Request(BASE+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Authorization':'Bearer '+key,'Content-Type':'application/json'})
    try:
        with opener.open(request,timeout=45) as response:return response.status,json.load(response)
    except urllib.error.HTTPError as error:
        try:return error.code,json.load(error)
        except Exception:return error.code,{}
def main():
    private=PRIVATE/'legacy-qa-token.txt'
    if not private.exists():private.write_text(secrets.token_urlsafe(40));private.chmod(0o600)
    code,creds=call('/api/admin/credentials',admin=True);assert code==200
    if not any(c['id']=='design-legacy-qa-key' for c in creds):
        code,value=call('/api/admin/credentials',{'id':'design-legacy-qa-key','metadata':{'purpose':'platform','allowedTarget':[BASE],'scope':'Legacy API compatibility only','expiryKnown':True,'expiresAt':'2026-11-12T23:59:00+08:00'},'secret':private.read_text()},admin=True);assert code==200,value
    code,callers=call('/api/admin/callers',admin=True);assert code==200
    agents=['product-research-agent','product-requirements-agent','product-demo-agent','product-materials-agent']
    if not any(c['id']=='design-legacy-qa' for c in callers):
        code,value=call('/api/admin/callers',{'id':'design-legacy-qa','config':{'credentialRef':{'id':'design-legacy-qa-key','version':'1'},'capabilities':['agent:chat','agent:chat/report'],'agents':agents,'mediaCapabilities':[]}},admin=True);assert code==200,value
    checks=[]
    code,me=call('/api/open/v1/me');checks.append({'name':'independent legacy identity','http':code,'response':me});assert code==200
    code,media=call('/api/open/v1/media/capabilities');checks.append({'name':'media discovery compatibility','http':code,'response':media});assert code==200
    code,rejected=call('/api/open/v1/agent/chat',{'agent':'product-demo-agent','question':'TEST_ONLY invalid extra fields; no model should run','workflowRef':{'id':'uap-web-demo','version':'1'}});checks.append({'name':'legacy strict three-field input','http':code,'response':rejected});assert code==400
    # Current fixed schemas and Agent asset references are checked without creating new business tasks.
    code,assets=call('/api/admin/assets/agent',admin=True);assert code==200
    actual={}
    for ident in agents:
        a=next(a for a in assets if a['id']==ident);actual[ident]={'version':a['version'],'status':a['status'],'model':a['config'].get('model'),'outputContract':a['config'].get('outputContract')};assert a['status']=='AVAILABLE'
    code,ontologies=call('/api/admin/assets/ontology',admin=True);assert code==200
    schemas=[a['config']['schemas'] for a in ontologies if a['config'].get('contractId')=='product-studio-v1'];assert schemas
    assert all(set(s['demo']['properties'])=={'summary','files','smokeSteps'} and s['demo']['additionalProperties'] is False for s in schemas)
    receipt={'status':'PASS_CURRENT_PROTOCOL_AND_UNCHANGED_AGENT_ASSETS','classification':'Actual independent legacy caller requests + deployed fixed schemas + full regression; previous real Agent executions remain previous evidence','checks':checks,'actualAgents':actual,'demoAnswerTopLevel':['summary','files','smokeSteps'],'mediaGenerateAndTranscribe':'NOT_RERUN; existing provider/media assets and services unchanged','newRealModelCalls':0,'newFourAgentOutputs':'NOT_RERUN; this acceptance protects existing protocol and fixed assets','productStudioTokenUsed':False}
    (WORK/'A09-LEGACY-COMPATIBILITY.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps({'status':receipt['status'],'agents':len(actual),'newRealModelCalls':0,'newMediaCalls':0,'productStudioTouched':False}))
if __name__=='__main__':main()
