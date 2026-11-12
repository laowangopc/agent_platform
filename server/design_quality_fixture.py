"""A04 TEST_ONLY source generator + actual networkless browser; zero vendor requests."""
import asyncio,copy,json,os,pathlib
from integration_mvp.store import Store
from integration_mvp.runtime import Engine
from integration_mvp.reusable_assets import AssetRegistry
from integration_mvp.design_seeds import fixtures,preview_answer
from integration_mvp.plugin_workflows import PluginCoordinator

async def main():
    root=pathlib.Path(os.environ['UAP_WORKER_DATA']).parent/'design-quality-fixtures';root.mkdir(exist_ok=True)
    output=root/'A04-v2'
    if (output/'receipt.json').exists():print((output/'receipt.json').read_text());return
    store=Store(output);registry=AssetRegistry(store);registry.seed()
    for kind in ['design-template','plugin-workflow']:
        for asset in store.list_assets(kind):store.set_asset_status(kind,asset['id'],asset['version'],'AVAILABLE')
    secret=store.put_credential('fixture-model',{'purpose':'model','allowedTarget':['https://api.deepseek.com'],'scope':'TEST_ONLY-no-vendor','expiryKnown':False},'TEST_ONLY_MODEL_DISABLED_BY_FIXTURE')
    store.put_asset('model','fixture-model',{'status':'AVAILABLE','baseUrl':'https://api.deepseek.com','model':'TEST_ONLY','credentialRef':{'id':secret['id'],'version':'1'},'parameters':{'max_tokens':8192}})
    store.put_workspace_policy('model',{'modelRef':{'id':'fixture-model','version':1},'responseFormat':'json_object','thinkingMode':'disabled','maxOutputTokens':8192})
    credential=store.put_credential('fixture-caller',{'purpose':'platform','allowedTarget':['https://124.221.210.78:9443'],'scope':'TEST_ONLY','expiryKnown':False},'TEST_ONLY_CALLER_NOT_REAL')
    grants={}
    for kind,ident,cfg in fixtures():grants.setdefault(kind,[]).append(ident)
    identity={'id':'TEST_ONLY-visual-fault','capabilities':['assets:read','workflows:execute','agent:chat/report'],'assetGrants':grants,'credentialRef':{'id':credential['id'],'version':'1'}}
    store.put_asset('caller',identity['id'],{**identity,'status':'AVAILABLE'})
    coordinator=PluginCoordinator(store,Engine(store));run,_=coordinator.reserve({'requestId':'A04-fault-v1','projectRef':'TEST_ONLY-visual-fault','requirementRevision':1,'input':{'requirement':'TEST_ONLY injected horizontal overflow and occlusion; deterministic repair fixture, no model'}},identity)
    calls=[]
    async def generation(run,contract,attempt,failure):
        calls.append(attempt);manifest=run['binding']['reusableAssets'];answer=preview_answer(manifest['designTemplate']['config'],manifest['designSystem']['config'])
        if attempt==1:answer['files'][1]['content']+='\nbody{min-width:1900px}.page-head button{position:fixed;left:1900px;top:10px}.toolbar:after{content:"TEST_ONLY covering layer";position:absolute;inset:0;background:#eee;z-index:500}'
        store.event(run['runId'],'fixture','TEST_ONLY_GENERATOR',{'attempt':attempt,'newModelCall':False,'source':'independent deterministic fault fixture'})
        return answer
    coordinator.generate=generation;await coordinator.execute(run['runId']);result=store.get_run(run['runId']);records=store.artifact_records(run['runId'])
    first=next(a for a in records if a['logicalPath']=='attempt-1/evidence/quality.json');second=next(a for a in records if a['logicalPath']=='attempt-2/evidence/quality.json');bad=json.loads(pathlib.Path(first['path']).read_text());good=json.loads(pathlib.Path(second['path']).read_text());assert bad['status']=='FAIL' and good['status']=='PASS' and result['status']=='SUCCEEDED' and calls==[1,2]
    receipt={'case':'A04','status':'PASS','classification':'TEST_ONLY_GENERATOR_ACTUAL_BROWSER','realModelCalls':0,'runId':run['runId'],'generatorAttempts':calls,'repairBudget':result['result']['repairBudget'],'beforeIssues':[c for c in bad['checks'] if c['status']=='FAIL'],'afterStatus':good['status'],'files':records,'events':store.events(run['runId'])}
    (output/'receipt.json').write_text(json.dumps(receipt,ensure_ascii=False,indent=2));print(json.dumps({k:v for k,v in receipt.items() if k not in ['files','events']},ensure_ascii=False));store.close()

if __name__=='__main__':asyncio.run(main())
