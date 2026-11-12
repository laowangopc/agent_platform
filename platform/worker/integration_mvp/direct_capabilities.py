"""Direct reusable Skill execution over Harness; no unrelated workflow installation gate."""
from __future__ import annotations
import copy,json,hashlib
from pathlib import Path
from .store import MVPError,_dump,_digest
from .reusable_assets import REF,validate_schema,reject
from .harness_runtime import HarnessExecutor,runtime_binding,KNOWLEDGE_TOOL,tool_definition,search_frozen_knowledge
from .plugin_workflows import PluginCoordinator,REQUEST_SCHEMA,BrowserExecutor
from .product_output import validate_answer,SCHEMAS
from .generic_assets import FORMATS

REQUEST={'type':'object','additionalProperties':False,'required':['requestId','projectRef','skillRef','input'],
 'properties':{'requestId':REQUEST_SCHEMA['properties']['requestId'],'projectRef':REQUEST_SCHEMA['properties']['projectRef'],
 'skillRef':REF,'designSystemRef':REF,'designTemplateRef':REF,'resourceRefs':REQUEST_SCHEMA['properties']['resourceRefs'],
 'artifactFormat':{'enum':FORMATS},'executionMode':{'enum':['model','tools']},
 'input':{'type':'object','additionalProperties':False,'required':['question'],'properties':{'question':{'type':'string','minLength':1,'maxLength':10000},'sourceArtifactRef':{'type':'string','minLength':1,'maxLength':200},'toolInput':{'type':'object'}}}}}

class DirectCapabilities:
    def __init__(self,coordinator):self.coordinator=coordinator;self.store=coordinator.store;self.registry=coordinator.registry

    def reserve(self,body,identity):
        validate_schema(body,REQUEST);self.coordinator.permission(identity,'workflows:execute')
        previous=self.store.protocol_get('plugin_request','direct:'+body['requestId'],identity['id'])
        request_digest=_digest(body)
        if previous:
            if previous['requestDigest']!=request_digest:reject('REQUEST_ID_CONFLICT','请求号对应其他直接能力输入',409)
            run=self.store.get_run(previous['runId']);self.coordinator.check_binding_grants(run,identity);return run,False
        skill=self.registry.resolve('skill',body['skillRef'],identity)
        if skill['config'].get('adapter')=='controlled-resource-v1':
            from .controlled_resources import ControlledCapabilities
            return ControlledCapabilities(self.coordinator).reserve(body,identity,skill)
        if body.get('executionMode')=='tools' or body['input'].get('toolInput') is not None:reject('DIRECT_INPUT_INVALID','普通作业Skill不接受制作工具参数',422)
        references=[{'kind':'skill',**body['skillRef']}]
        for field,kind in [('designSystemRef','design-system'),('designTemplateRef','design-template')]:
            if body.get(field):references.append({'kind':kind,**body[field]})
        references.extend(copy.deepcopy(body.get('resourceRefs',[])))
        binding_request={'references':references,'consumerRef':'direct-skill:'+skill['id']}
        if body.get('artifactFormat'):binding_request['artifactFormat']=body['artifactFormat']
        frozen=self.registry.bind_references(binding_request,identity)
        if any(a['kind']=='plugin-workflow' for a in frozen['assets']):reject('DIRECT_RESOURCE_INVALID','直接Skill不能隐式执行能力包工作流',422)
        declared=skill['config'].get('execution',{}).get('tools',[])
        supported={'requirements.parse','design.contract','source.static-check','browser.check'}
        guidance_only=skill['config'].get('assetSchema')=='uap-generic-asset/v1' and skill['config'].get('execution',{}).get('runtime')=='uap-guidance/v1' and not declared
        if (not declared and not guidance_only) or set(declared)-supported:reject('DIRECT_SKILL_EXECUTOR_UNAVAILABLE','此 Skill 直接执行适配尚未安装；指引加载不等于实际工具执行',409)
        source=None;source_ref=body['input'].get('sourceArtifactRef')
        if source_ref:
            artifact=self.store.artifact_record(source_ref);origin=self.store.get_run(artifact['runId'])
            if origin['owner']!=identity['id'] or origin['request'].get('projectRef')!=body['projectRef']:reject('ARTIFACT_NOT_FOUND','找不到本项目原件',404)
            self.coordinator.check_binding_grants(origin,identity)
            if artifact['name']!='answer.json':reject('SOURCE_ARTIFACT_INVALID','源码检查须引用本项目原 answer.json',422)
            source=self.store.artifact(source_ref);answer=json.loads(Path(source['path']).read_text(encoding='utf-8'));validate_answer('demo',_dump(answer),SCHEMAS['demo'])
            frozen=copy.deepcopy(origin['binding']['reusableAssets']);assets={a['kind']+':'+a['id']:a for a in frozen['assets']}
            for asset in self.registry.bind_references({'references':references},identity)['assets']:
                key=asset['kind']+':'+asset['id']
                if key in assets and assets[key]['version']!=asset['version']:reject('ASSET_DEPENDENCY_CONFLICT','直接能力版本与原源码绑定冲突',409)
                assets[key]=asset
            frozen['assets']=list(assets.values());frozen['sha256']=_digest({k:v for k,v in frozen.items() if k!='sha256'})
        elif set(declared)&{'source.static-check','browser.check'}:reject('SOURCE_ARTIFACT_REQUIRED','此 Skill 须引用本项目获准的 answer.json 原件',422)
        from .model_policy import model_policy
        policy=model_policy(self.store);ref=policy.get('modelRef')
        if not ref:reject('MODEL_NOT_CONFIGURED','平台模型未配置',503)
        config={'name':'平台直接 Skill 执行','status':'AVAILABLE','model':ref,'skills':[{'id':a['id'],'version':a['version']} for a in frozen['assets'] if a['kind']=='skill'],
            'completionPolicy':{},'limits':{'maxRounds':4,'maxToolCalls':12,'callTimeout':180,'maxContextBytes':300000,'maxTotalTokens':100000}}
        agent={'id':'uap-direct-skill-executor','version':'1','kind':'agent','status':'AVAILABLE','config':config,'digest':_digest(config)}
        binding=self.coordinator.engine._freeze(agent);binding.update(reusableAssets=frozen,agentRuntime=runtime_binding(),directSkill=skill,directGuidanceOnly=guidance_only)
        from .reusable_assets import tool_contracts
        binding['directToolContracts']=[t for t in tool_contracts() if t['id'] in set(declared)|{'design.knowledge.search'}]
        binding['directToolExecutor']={'id':'uap-direct-capabilities/v1','sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest()}
        if source:binding['sourceArtifact']={k:source[k] for k in ['artifactId','runId','sha256','bytes','path']}
        request={**copy.deepcopy(body),'executionKind':'harness-capability','businessSystemId':identity['id'],'requiredCapability':'workflows:execute','requestDigest':request_digest,
            'repairPolicy':{'owner':'platform','total':0,'used':0}}
        if identity.get('_management'):request.pop('businessSystemId',None)
        return self.store.create_run(request,binding,identity['id'],idempotency=('direct:'+body['requestId'],request_digest)),True

    async def execute(self,run_id):
        if self.store.get_run(run_id)['binding'].get('controlledTool'):
            from .controlled_resources import ControlledCapabilities
            return await ControlledCapabilities(self.coordinator).execute(run_id)
        async with self.coordinator.semaphore:
            await self._execute(run_id)

    async def _execute(self,run_id):
        run=self.store.get_run(run_id)
        if run['status']!='CREATED':return
        self.store.update_run(run_id,status='RUNNING',currentStage='skill.execute');run=self.store.get_run(run_id)
        skill=run['binding']['directSkill'];declared=skill['config']['execution']['tools'];manifest=run['binding']['reusableAssets'];root=self.coordinator.stage(run,'skill.execute',{'skillRef':{k:skill[k] for k in ['id','version','digest']},'agentRuntime':run['binding']['agentRuntime']})
        source=run['binding'].get('sourceArtifact');completed=[];quality=None
        tools=[KNOWLEDGE_TOOL]
        empty={'type':'object','properties':{},'additionalProperties':False}
        for ident in declared:
            tools.append(tool_definition(ident,'uap_'+ident.replace('.','_').replace('-','_'),{'requirements.parse':'Capture the actual authorized requirement input and project reference for information architecture analysis. Semantic analysis remains the Agent work, not a fabricated parser result.',
                'design.contract':'Read fixed design rules and produce the bound design contract receipt.',
                'source.static-check':'Actually validate the referenced full Demo source with the platform static checker.',
                'browser.check':'Actually run the isolated browser and interactions on the authorized original source; returns real evidence.'}[ident],empty))
        async def invoke(ident,args,span):
            nonlocal quality
            if ident=='design.knowledge.search':
                result=search_frozen_knowledge(manifest,args['query']);self.coordinator.artifact(run,span,'design-knowledge-'+span+'.json',_dump(result).encode(),'KNOWLEDGE_EVIDENCE');return result
            if ident not in declared:reject('TOOL_NOT_BOUND','本次 Skill 未绑定此工具',403)
            if ident=='requirements.parse':
                result={'status':'PASS','requirement':run['request']['input']['question'],'source':'actual-authorized-input','fields':{'projectRef':run['request']['projectRef']},'semanticModelParseClaimed':False}
            elif ident=='design.contract':
                result={'status':'PASS','assets':[{k:a[k] for k in ['kind','id','version','digest']} for a in manifest['assets']],'bindingSha256':manifest['sha256']}
            else:
                artifact=self.store.artifact(source['artifactId']);answer=json.loads(Path(artifact['path']).read_text(encoding='utf-8'));validate_answer('demo',_dump(answer),SCHEMAS['demo'])
                if ident=='source.static-check':result={'status':'PASS','fileCount':len(answer['files']),'sourceRunId':source['runId'],'sourceSha256':source['sha256'],'checks':['strict-schema','safe-static-files','relative-resources','interaction-assertions']}
                else:
                    if not manifest.get('designSystem') or not manifest.get('designTemplate'):reject('BROWSER_CONTRACT_REQUIRED','实际浏览器检查需要原设计契约',422)
                    quality,directory=await self.coordinator.browser.check(run,1,answer,manifest)
                    for path in sorted(directory.iterdir()):
                        if path.is_file():self.coordinator.artifact(run,span,'evidence/'+path.name,path.read_bytes(),'SCREENSHOT' if path.suffix=='.png' else 'QUALITY')
                    result={'status':quality['status'],'sourceRunId':source['runId'],'sourceSha256':source['sha256'],'checks':quality['checks'],'checkerVersion':BrowserExecutor.VERSION}
            completed.append(ident);self.coordinator.artifact(run,span,ident.replace('.','-')+'-'+span+'.json',_dump(result).encode(),'TOOL_EVIDENCE');return result
        try:
            names=[t['name'] for t in tools if t['id'] in declared]
            instructions='你是平台直接 Skill 执行 Agent。按照已加载的作业指引完成用户要求。当前为指引作业，未安装的办公、图片、视频工具不得宣称已执行；需要依据时实际检索冻结的知识。最终交付内容和判断标准，明确未执行检查。' if run['binding'].get('directGuidanceOnly') else '你是平台直接 Skill 执行 Agent。先加载的指引不能代替执行。请实际调用 '+','.join(names)+' 完成本次任务；可先检索固定设计知识。最终简短总结实际工具结果，不编造未执行操作。'
            guidance='\n'.join(a['config'].get('instructions','') for a in manifest['assets'] if a['kind']=='design-system')
            result=await HarnessExecutor(self.store,self.coordinator.engine).execute(run,parent_span=root,system_prompt=instructions+'\n本次绑定的设计作业规范：'+guidance+'\n总模型调用最多4次，不自动修复。',
                question=run['request']['input']['question'],tools=tools,invoke=invoke,max_calls=4)
            passed=set(declared)<=set(completed) and (quality is None or quality['status']=='PASS')
            self.coordinator.artifact(run,root,'binding-manifest.json',_dump(manifest).encode(),'BINDING_MANIFEST')
            self.coordinator.artifact(run,root,'harness-runtime.json',_dump({k:v for k,v in result.items() if k!='answer'}).encode(),'RUNTIME_EVIDENCE')
            self.coordinator.artifact(run,root,'capability-result.json',_dump({'runId':run_id,'answer':result['answer'],'executedTools':result['toolReceipts']}).encode(),'CAPABILITY_RESULT')
            self.store.finish_span(run_id,root,'SUCCEEDED' if passed else 'INCOMPLETE',output={'completedTools':completed,'nativeSessionId':result['sessionId']})
            self.store.update_run(run_id,status='SUCCEEDED' if passed else 'PARTIAL',currentStage='SEALED',result={'answer':result['answer'],'qualityStatus':quality['status'] if quality else 'NOT_RUN','toolCompletion':('PASS' if passed else 'PARTIAL') if declared else 'NOT_APPLICABLE',
                'nativeSessionId':result['sessionId'],'agentRuntime':run['binding']['agentRuntime'],'executedTools':result['toolReceipts'],'guidanceOnly':run['binding'].get('directGuidanceOnly',False),
                'guidanceEvidence':result.get('nativeSkills',[]),'knowledgeRetrieved':any(r.get('id')=='design.knowledge.search' for r in result['toolReceipts']),'repairBudget':run['request']['repairPolicy'],'businessAcceptance':'NOT_RUN'})
        except asyncio.CancelledError:raise
        except Exception as error:
            code=getattr(error,'code','DIRECT_CAPABILITY_FAILED');unknown=code in {'MODEL_TIMEOUT','HARNESS_RESULT_UNKNOWN','BROWSER_RESULT_UNKNOWN'}
            for span in self.store.spans(run_id):
                if span['status']=='STARTED':self.store.finish_span(run_id,span['spanId'],'INCOMPLETE' if unknown else 'FAILED',error={'code':code,'message':self.store.safe(str(error))})
            self.store.update_run(run_id,status='UNKNOWN' if unknown else 'FAILED',currentStage='INTERRUPTED',error={'code':code,'message':self.store.safe(str(error))},result={'qualityStatus':'NOT_RUN','recovery':'Only query original run; do not regenerate'})

import asyncio
