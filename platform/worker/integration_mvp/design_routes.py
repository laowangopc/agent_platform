"""Versioned caller APIs and native management routes; original chat contract stays unchanged."""
from __future__ import annotations
import copy,json
from pathlib import Path
from fastapi import Depends,Request
from fastapi.responses import JSONResponse,Response
from .store import MVPError
from .plugin_workflows import PluginCoordinator,REQUEST_SCHEMA
from .reusable_assets import AssetRegistry,preflight,tool_contracts,validate_schema

def install(app,store,engine,admin,caller,schedule,cancel_run,submission_lock):
    coordinator=PluginCoordinator(store,engine);app.state.plugin_coordinator=coordinator;registry=coordinator.registry
    from .direct_capabilities import DirectCapabilities,REQUEST as DIRECT_REQUEST
    direct=DirectCapabilities(coordinator);app.state.direct_capabilities=direct
    def scope(identity,permission):coordinator.permission(identity,permission);return identity
    def own_artifact(ident,identity):
        record=store.artifact_record(ident);run=store.get_run(record['runId'])
        if run['request'].get('executionKind')=='design-preview':
            manifest=run['binding']['reusableAssets']
            for key,kind in [('designSystem','design-system'),('designTemplate','design-template')]:registry.permit(identity,kind,manifest[key]['id'])
        else:coordinator.owned(record['runId'],identity)
        return store.artifact(ident)
    def download(record):
        item=store.artifact(record['artifactId']);raw=Path(item['path']).read_bytes()
        import hashlib
        if len(raw)!=item['bytes'] or hashlib.sha256(raw).hexdigest()!=item['sha256']:raise MVPError('ARTIFACT_DIGEST_MISMATCH','工件缺失或已变化，未交付篡改内容',409)
        # Downloads never inline generated HTML in the platform identity origin.
        name=item['name'].replace('"','');media=item.get('mediaType','application/octet-stream')
        # The authenticated Core bridge rewrites JSON metadata. Original JSON artifacts
        # must use the same byte-preserving download channel as ZIP/source files.
        media=media if media in {'image/png','image/jpeg','image/webp'} else 'application/octet-stream'
        return Response(raw,media_type=media,headers={'Content-Disposition':'attachment; filename="'+name+'"','X-Content-SHA256':item['sha256'],'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

    def library_file(kind,ident,version,file_id,identity=None):
        import hashlib,os
        asset=registry.resolve(kind,{'id':ident,'version':version},identity,new_use=False)
        if file_id not in [row['id'] for row in asset['config'].get('libraryFiles',[])]:raise MVPError('LIBRARY_FILE_NOT_FOUND','此版本没有获准的原件',404)
        from .controlled_resources import runtime_status,ROOT_DEFAULT
        item=runtime_status().get('libraryFiles',{}).get(file_id)
        if not item:raise MVPError('LIBRARY_FILE_NOT_FOUND','原件尚未安装',404)
        root=Path(os.getenv('UAP_RESOURCE_BASE_RUNTIME',os.getenv('UAP_CONTROLLED_RUNTIME',ROOT_DEFAULT)) if item.get('sourceRoot')=='base' else os.getenv('UAP_CONTROLLED_RUNTIME',ROOT_DEFAULT)).resolve();path=root/item['path']
        if path.is_symlink() or not path.resolve().is_relative_to(root):raise MVPError('LIBRARY_PATH_INVALID','原件路径无效',409)
        raw=path.read_bytes()
        if len(raw)!=item['bytes'] or hashlib.sha256(raw).hexdigest()!=item['sha256']:raise MVPError('LIBRARY_DIGEST_CHANGED','原件摘要发生变化',409)
        return Response(raw,media_type='application/octet-stream',headers={'Content-Disposition':'attachment; filename="'+item['name']+'"','X-Content-SHA256':item['sha256'],'Cache-Control':'no-store','X-Content-Type-Options':'nosniff'})

    @app.get('/api/open/v1/design/capabilities')
    async def capabilities(identity=Depends(caller)):
        scope(identity,'assets:read');assets=registry.catalog(identity);browser=await coordinator.browser.available()
        from .model_policy import model_policy
        policy=model_policy(store);ref=policy.get('modelRef');model_status='NOT_CONFIGURED'
        if ref:
            try:model_status=store.get_asset('model',ref['id'],ref['version'])['status']
            except MVPError:model_status='UNAVAILABLE'
        readiness=[]
        for plugin in [a for a in assets if a['kind']=='plugin-workflow' and a['status']=='AVAILABLE']:
            try:registry.bind({'workflowRef':{'id':plugin['id'],'version':plugin['version']}},identity);ready=True;reason=None
            except MVPError as error:ready=False;reason=error.code
            readiness.append({'id':plugin['id'],'version':plugin['version'],'ready':ready and browser.get('status')=='UP' and model_status=='AVAILABLE','reason':reason,'modelStatus':model_status,'browserStatus':browser.get('status')})
        from .generic_assets import schemas,product_model
        from .harness_runtime import runtime_binding
        return {'schemaVersion':'uap-design-capabilities/v1','assets':assets,'assetSchemas':schemas(),'plugins':[a for a in assets if a['kind']=='plugin-workflow' and a['status']=='AVAILABLE'],'browserExecutor':browser,
          'agentRuntime':runtime_binding(),'defaultWorkflowRef':store.get_workspace_policy('design-default-workflow') or {'id':'uap-web-demo','version':'1'},'directCapabilities':{'executePath':'/api/open/v1/design/capabilities/execute','supportedTools':['requirements.parse','design.contract','source.static-check','browser.check'],'permission':'workflows:execute'},
          'resourceModel':product_model(),'taskCapabilities':[{'id':p['id'],'version':p['version'],'name':p['name'],'workflow':p.get('packageComposition',{}).get('workflow'),'execution':next((r for r in readiness if r['id']==p['id'] and r['version']==p['version']),{})} for p in assets if p['kind']=='plugin-workflow' and p['status']=='AVAILABLE'],
          'executionReadiness':readiness,'tools':tool_contracts(),
          'controlledResources':__import__(__package__+'.controlled_resources',fromlist=['contracts']).contracts(),
          'agent':{'id':'uap-web-demo-executor','modelSelection':'platform-workspace-fixed-version','supplierKeyRequiredByCaller':False},
          'repairPolicy':{'totalMaximum':1,'defaultOwner':'platform','callerMustDisableNestedRepair':True,'formatAndDesignShareBudget':True},'originalAgentChatSchema':'agent/question/conversationId unchanged','legacyDemoAnswer':'summary/files/smokeSteps unchanged','limits':{'maxFiles':40,'answerCharacters':100000,'browserSeconds':75,'retained':'No automatic deletion; original runs retained under platform policy'}}
    @app.get('/api/open/v1/design/assets')
    def assets(identity=Depends(caller)):
        scope(identity,'assets:read');return {'items':registry.catalog(identity)}
    @app.get('/api/open/v1/design/assets/{kind}/{ident}/{version}')
    def detail(kind:str,ident:str,version:str,identity=Depends(caller)):
        scope(identity,'assets:read');return registry.view(registry.resolve(kind,{'id':ident,'version':version},identity,new_use=False),True,identity=identity)
    @app.get('/api/open/v1/design/assets/{kind}/{ident}/{version}/previews')
    def previews(kind:str,ident:str,version:str,identity=Depends(caller)):
        scope(identity,'assets:read');return {'items':registry.view(registry.resolve(kind,{'id':ident,'version':version},identity,new_use=False),identity=identity).get('previews',[])}

    @app.get('/api/open/v1/design/assets/{kind}/{ident}/{version}/files/{file_id}')
    def source_file(kind:str,ident:str,version:str,file_id:str,identity=Depends(caller)):
        scope(identity,'agent:chat/report');return library_file(kind,ident,version,file_id,identity)
    @app.post('/api/open/v1/design/bindings/validate')
    async def binding(request:Request,identity=Depends(caller)):
        scope(identity,'assets:read');body=await request.json()
        if isinstance(body,dict) and 'references' in body:
            return {'valid':True,'bindingManifest':registry.bind_references(body,identity),'modelCallPerformed':False}
        if not isinstance(body,dict) or set(body)-{'workflowRef','designSystemRef','designTemplateRef','designOverrides','resourceRefs'}:raise MVPError('DESIGN_INPUT_INVALID','绑定仅接受固定资产引用与设计覆盖项')
        return {'valid':True,'bindingManifest':registry.bind(body,identity),'modelCallPerformed':False}
    @app.post('/api/open/v1/design/workflows/execute')
    async def execute(request:Request,identity=Depends(caller)):
        body=await request.json()
        async with submission_lock:
            run,created=coordinator.reserve(body,identity)
            if created:schedule(run['runId'])
        return JSONResponse(coordinator.public(run),status_code=202 if run['status'] in {'CREATED','RUNNING'} else 200,headers={'Location':coordinator.public(run)['queryUrl']})
    @app.post('/api/open/v1/design/capabilities/execute')
    async def execute_capability(request:Request,identity=Depends(caller)):
        async with submission_lock:
            run,created=direct.reserve(await request.json(),identity)
            if created:schedule(run['runId'])
        return JSONResponse(coordinator.public(run),status_code=202 if run['status'] in {'CREATED','RUNNING'} else 200,headers={'Location':coordinator.public(run)['queryUrl']})
    @app.get('/api/open/v1/design/runs/{run_id}')
    def query(run_id:str,identity=Depends(caller)):
        scope(identity,'workflows:execute');return coordinator.public(coordinator.owned(run_id,identity))
    @app.post('/api/open/v1/design/runs/{run_id}/cancel')
    async def cancel(run_id:str,identity=Depends(caller)):
        scope(identity,'workflows:execute');coordinator.owned(run_id,identity);return coordinator.public(await cancel_run(run_id,identity))
    @app.get('/api/open/v1/design/artifacts/{ident}')
    def artifact(ident:str,identity=Depends(caller)):
        scope(identity,'agent:chat/report');return download(own_artifact(ident,identity))
    @app.get('/api/open/v1/design/openapi.json')
    def openapi(identity=Depends(caller)):
        scope(identity,'assets:read');schema=copy.deepcopy(app.openapi());schema['paths']={p:v for p,v in schema['paths'].items() if p.startswith('/api/open/v1/design/')};schema.setdefault('components',{}).setdefault('securitySchemes',{})['BearerAuth']={'type':'http','scheme':'bearer'}
        error={'type':'object','required':['code','message'],'properties':{'code':{'type':'string'},'message':{'type':'string'}}}
        from .product_output import SCHEMAS
        artifact_schema={'type':'object','required':['artifactId','runId','producerSpanId','sha256','bytes','downloadUrl'],'properties':{'artifactId':{'type':'string'},'runId':{'type':'string'},'producerSpanId':{'type':'string'},'role':{'type':'string'},'name':{'type':'string'},'logicalPath':{'type':'string'},'sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'},'bytes':{'type':'integer','minimum':0},'downloadUrl':{'type':'string','description':'Origin-relative path including the deployment prefix; use exactly as returned'}}}
        asset_schema={'type':'object','required':['kind','id','version','sha256','status','dependencies'],'properties':{'kind':{'enum':['design-system','design-template','skill','plugin-workflow','knowledge']},'id':{'type':'string'},'version':{'type':'string'},'sha256':{'type':'string'},'digest':{'type':'string'},'status':{'enum':['DRAFT','AVAILABLE','DISABLED','ARCHIVED']},'name':{'type':'string'},'dependencies':{'type':'array','items':{'type':'object'}},'previews':{'type':'array','items':{'type':'object'}},'content':{'type':'object'}}}
        binding_schema={'type':'object','required':['schemaVersion','assets','sha256'],'properties':{'schemaVersion':{'const':'uap-asset-binding/v1'},'assets':{'type':'array','items':{'type':'object'}},'sha256':{'type':'string'},'designOverrides':REQUEST_SCHEMA['properties']['designOverrides'],'executors':{'type':'object'},'toolContracts':{'type':'array','items':{'type':'object'}}}}
        run_schema={'type':'object','required':['schemaVersion','runId','taskId','status','phase','bindingManifest','nodes','reportFiles','queryUrl'],'properties':{'schemaVersion':{'const':'uap-workflow-result/v1'},'runId':{'type':'string'},'taskId':{'type':'string'},'requestId':{'type':'string'},'projectRef':{'type':'string'},'status':{'enum':['CREATED','RUNNING','SUCCEEDED','PARTIAL','FAILED','UNKNOWN','CANCELED']},'phase':{'type':'string'},'bindingManifest':binding_schema,'nodes':{'type':'array','items':{'type':'object','properties':{'spanId':{'type':'string'},'callId':{'type':['string','null']},'stage':{'type':'string'},'status':{'type':'string'},'actualModel':{'type':['string','null']}}}},'result':{'type':'object','properties':{'demo':{'anyOf':[SCHEMAS['demo'],{'type':'null'}]},'qualityStatus':{'enum':['PASS','FAIL','NOT_RUN']},'repairBudget':{'type':'object'}}},'reportFiles':{'type':'array','items':artifact_schema},'qualityPassed':{'type':'boolean'},'clientAutoRepairAllowed':{'const':False},'queryUrl':{'type':'string'}}}
        from .generic_assets import schemas,BINDING_REQUEST
        generic=schemas();generic_binding_schema={'type':'object','required':['schemaVersion','assets','sha256'],'properties':{'schemaVersion':{'const':'uap-generic-binding/v1'},'assets':{'type':'array','items':{'type':'object'}},'sha256':{'type':'string'},'guidanceLoaded':{'const':False},'toolExecuted':{'const':False},'resultChecked':{'const':False},'capabilities':{'type':'array','items':{'type':'object'}}}}
        run_schema['properties']['bindingManifest']={'oneOf':[binding_schema,generic_binding_schema]}
        schema.setdefault('components',{}).setdefault('schemas',{}).update(ReusableAsset=asset_schema,WorkflowRun=run_schema,BindingManifest=binding_schema,ArtifactDescriptor=artifact_schema,GenericAsset=generic['common'],GenericAssetBinding=generic_binding_schema,GenericBindingRequest=BINDING_REQUEST)
        schema['info']={'title':'UAP reusable resources and task capabilities','version':'1.1.0','description':'Compatible v1 routes; fixed resourceRefs and knowledge provenance added. Original chat answer schema and byte-preserving artifact downloads unchanged.'}
        schema['servers']=[{'url':str(getattr(app.state,'public_origin','') or 'https://124.221.210.78:9443/platform')}]
        for path,verbs in schema['paths'].items():
            for method,operation in verbs.items():
                operation['security']=[{'BearerAuth':[]}]
                for code,description in [('400','Invalid JSON or request fields'),('401','Invalid/expired caller token'),('403','Missing capability'),('404','No authorized asset, run or artifact'),('409','Version, digest, idempotency or lifecycle conflict'),('422','Invalid binding/schema/overrides'),('503','Executor/model unavailable or original result UNKNOWN')]:operation['responses'][code]={'description':description,'content':{'application/json':{'schema':error}}}
                if path.endswith(('/workflows/execute','/capabilities/execute')):operation['requestBody']={'required':True,'content':{'application/json':{'schema':DIRECT_REQUEST if path.endswith('/capabilities/execute') else REQUEST_SCHEMA}}};operation['responses']['202']={'description':'Original asynchronous run; poll Location; never repost on timeout'}
                if path.endswith(('/workflows/execute','/capabilities/execute')) or '/runs/' in path:
                    operation['responses']['200']={'description':'Authorized original workflow run','content':{'application/json':{'schema':run_schema}}}
                    if path.endswith(('/workflows/execute','/capabilities/execute')):operation['responses']['202']['content']={'application/json':{'schema':run_schema}}
                elif path.endswith('/bindings/validate'):operation['responses']['200']={'description':'Validated fixed binding; no model called','content':{'application/json':{'schema':{'type':'object','required':['valid','bindingManifest','modelCallPerformed'],'properties':{'valid':{'const':True},'bindingManifest':binding_schema,'modelCallPerformed':{'const':False}}}}}}
                elif path.endswith('/assets'):operation['responses']['200']={'description':'Authorized versioned assets','content':{'application/json':{'schema':{'type':'object','required':['items'],'properties':{'items':{'type':'array','items':asset_schema}}}}}}
                elif '/assets/' in path and not path.endswith('/previews'):operation['responses']['200']={'description':'Authorized exact version detail','content':{'application/json':{'schema':asset_schema}}}
                if path.endswith('/bindings/validate'):
                    original={'type':'object','additionalProperties':False,'properties':{k:REQUEST_SCHEMA['properties'][k] for k in ['workflowRef','designSystemRef','designTemplateRef','designOverrides','resourceRefs']}}
                    operation['requestBody']={'required':True,'content':{'application/json':{'schema':{'oneOf':[original,BINDING_REQUEST]}}}}
                    operation['responses']['200']['content']['application/json']['schema']['properties']['bindingManifest']={'oneOf':[binding_schema,generic_binding_schema]}
                if '/artifacts/' in path or '/files/' in path:operation['responses']['200']={'description':'Original artifact or fixed library bytes; verify X-Content-SHA256 and descriptor bytes','content':{'application/octet-stream':{'schema':{'type':'string','format':'binary'}},'image/png':{'schema':{'type':'string','format':'binary'}}},'headers':{'X-Content-SHA256':{'schema':{'type':'string'}}}}
        schema['x-uap-limits']={'maxFiles':40,'maxAnswerCharacters':100000,'maxRequirementCharacters':30000,'modelCallsPerGeneration':{'legacyWorkflowV1':2,'harnessWorkflowV2':6,'directSkill':4},'controlledToolCallsPerRun':12,'totalRepairRounds':1,'browserDeadlineSeconds':75,'retention':'Original assets, runs and artifacts retained; no automatic delete configured','onTimeout':'Save original runId; GET only; never start another generation','runtimeCancellation':'Confirmed cancellation becomes CANCELED; interrupted unknown effect stays UNKNOWN','repairOwner':'platform by default; caller repair loop must be disabled'}
        return schema

    @app.get('/api/admin/design/assets',dependencies=[Depends(admin)])
    async def management(limit:int|None=None,cursor:str='',kind:str='',q:str='',format:str='',includeHistory:bool=False):
        from .harness_runtime import runtime_binding
        from .generic_assets import product_model,schemas
        page=registry.catalog_page(limit,cursor,kind,q,format,includeHistory) if limit is not None else {'items':registry.catalog()}
        return {**page,'browserExecutor':await coordinator.browser.available(),'agentRuntime':runtime_binding(),'resourceModel':product_model(),'assetSchemas':schemas()}

    @app.get('/api/admin/design/controlled-tools',dependencies=[Depends(admin)])
    def controlled_tools():
        from .controlled_resources import contracts,runtime_status
        return {'tools':contracts(),'runtime':runtime_status(),'figma':store.get_workspace_policy('figma-optional') or {'configured':False,'required':['platformCredentialRef','authorizedFileKey','nodeId'],'mode':'optional-read-connector','writeEnabled':False}}

    @app.put('/api/admin/design/connectors/figma',dependencies=[Depends(admin)])
    async def configure_figma(request:Request):
        import re
        value=await request.json()
        if not isinstance(value,dict) or set(value)-{'credentialRef','fileKey','allowedNodeIds'} or not re.fullmatch(r'[A-Za-z0-9_-]{6,100}',value.get('fileKey','')):raise MVPError('FIGMA_CONFIGURATION_INVALID','仅接受固定文件编号、节点白名单和平台凭据引用',422)
        if not isinstance(value.get('allowedNodeIds',[]),list) or len(value.get('allowedNodeIds',[]))>30 or any(not re.fullmatch(r'[0-9]+:[0-9]+',v) for v in value.get('allowedNodeIds',[])):raise MVPError('FIGMA_CONFIGURATION_INVALID','节点白名单格式不正确',422)
        store.resolve_credential(value.get('credentialRef'),'https://api.figma.com','business')
        store.put_workspace_policy('figma-optional',{**value,'configured':True,'mode':'optional-read-connector','writeEnabled':False})
        return {'configured':True,'fileKey':value['fileKey'],'allowedNodeIds':value.get('allowedNodeIds',[]),'writeEnabled':False,'networkCalled':False}

    @app.put('/api/admin/design/media-binding',dependencies=[Depends(admin)])
    async def resource_media_binding(request:Request):
        value=await request.json()
        if not isinstance(value,dict) or set(value)!={'imageModelRef'}:raise MVPError('IMAGE_MODEL_BINDING_INVALID','只接受平台图片模型的固定版本引用',422)
        ref=value['imageModelRef'];validate_schema(ref,{'type':'object','required':['id','version'],'additionalProperties':False,'properties':{'id':{'type':'string'},'version':{'type':['string','integer']}}})
        model=store.get_asset('model',ref['id'],str(ref['version']))
        if model['status']!='AVAILABLE' or model['config'].get('protocol')!='siliconflow-images':raise MVPError('IMAGE_MODEL_BINDING_INVALID','模型须为已启用的硅基流动图片协议',409)
        from .network import freeze_profile
        frozen={};freeze_profile(store,frozen,model['config']);store.put_workspace_policy('siliconflow',{**(store.get_workspace_policy('siliconflow') or {}),'imageModelRef':{'id':model['id'],'version':model['version']}})
        return {'imageModelRef':{'id':model['id'],'version':model['version']},'networkCalled':False}

    @app.get('/api/admin/design/assets/{kind}/{ident}/{version}/files/{file_id}',dependencies=[Depends(admin)])
    def management_source_file(kind:str,ident:str,version:str,file_id:str):return library_file(kind,ident,version,file_id)

    @app.post('/api/admin/design/capabilities/execute',dependencies=[Depends(admin)])
    async def management_execute(request:Request):
        from .workbench_auth import current_owner
        try:owner=current_owner()
        except MVPError:owner='administrator'
        grants={}
        for item in registry.catalog():grants.setdefault(item['kind'],[]).append(item['id'])
        identity={'id':owner,'capabilities':['assets:read','workflows:execute','agent:chat/report'],'mediaCapabilities':['images:generate'],'assetGrants':grants,'_management':True}
        async with submission_lock:
            run,created=direct.reserve(await request.json(),identity)
            if created:schedule(run['runId'])
        return JSONResponse(coordinator.public(run),status_code=202 if run['status'] in {'CREATED','RUNNING'} else 200)
    @app.post('/api/admin/design/assets/{kind}/{ident}',dependencies=[Depends(admin)])
    async def save(kind:str,ident:str,request:Request):return registry.save(kind,ident,await request.json())
    @app.get('/api/admin/design/assets/{kind}/{ident}/{version}',dependencies=[Depends(admin)])
    def get(kind:str,ident:str,version:str):return registry.view(registry.resolve(kind,{'id':ident,'version':version},new_use=False),True)
    @app.post('/api/admin/design/assets/{kind}/{ident}/{version}/status',dependencies=[Depends(admin)])
    async def status(kind:str,ident:str,version:str,request:Request):return registry.status(kind,{'id':ident,'version':version},(await request.json())['status'])
    @app.post('/api/admin/design/seed',dependencies=[Depends(admin)])
    def seed():return {'items':registry.seed()}
    @app.post('/api/admin/design/default-workflow',dependencies=[Depends(admin)])
    async def set_default_workflow(request:Request):
        from .reusable_assets import REF,validate_schema
        value=await request.json();validate_schema(value,REF);registry.resolve('plugin-workflow',value)
        store.put_workspace_policy('design-default-workflow',value)
        return {'defaultWorkflowRef':value,'previousRunsUnchanged':True}
    @app.post('/api/admin/design/previews',dependencies=[Depends(admin)])
    async def make_preview(request:Request):
        from .workbench_auth import current_owner
        owner=current_owner() if app.state.integrated_design else 'administrator'
        async with submission_lock:
            run=coordinator.reserve_preview(await request.json(),owner)
            if run['status']=='CREATED':schedule(run['runId'])
        return JSONResponse(coordinator.public(run),status_code=202 if run['status'] in {'CREATED','RUNNING'} else 200)
    @app.get('/api/admin/design/runs/{run_id}',dependencies=[Depends(admin)])
    def admin_query(run_id:str):return coordinator.public(store.get_run(run_id))
    @app.post('/api/admin/design/runs/{run_id}/recheck',dependencies=[Depends(admin)])
    async def admin_recheck(run_id:str):return await coordinator.recheck(run_id)
    @app.get('/api/admin/design/artifacts/{ident}',dependencies=[Depends(admin)])
    def admin_artifact(ident:str):return download(store.artifact_record(ident))
    app.state.integrated_design=type(store).__name__=='TenantStore'
