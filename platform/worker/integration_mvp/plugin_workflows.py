"""Installed workflow adapters over the existing Store, Engine models, spans and artifacts."""
from __future__ import annotations
import asyncio,copy,hashlib,io,json,os,re,shutil,uuid,zipfile
from pathlib import Path
import httpx
from .store import MVPError,_digest,_dump,_now
from .reusable_assets import AssetRegistry,REF,OVERRIDES,validate_schema,reject,executors
from .design_seeds import preview_answer,token_css
from .product_output import validate_answer,SCHEMAS,safe_path
from .generic_assets import REFERENCE

REQUEST_SCHEMA={'type':'object','additionalProperties':False,'required':['requestId','projectRef','requirementRevision','input'],
 'properties':{'requestId':{'type':'string','pattern':'^[A-Za-z0-9][A-Za-z0-9_.:-]{0,119}$'},'projectRef':{'type':'string','minLength':1,'maxLength':160},
  'requirementRevision':{'type':'integer','minimum':1},'workflowRef':REF,'designSystemRef':REF,'designTemplateRef':REF,'designOverrides':OVERRIDES,
  'resourceRefs':{'type':'array','maxItems':16,'items':REFERENCE},
  'input':{'type':'object','required':['requirement'],'additionalProperties':False,'properties':{'requirement':{'type':'string','minLength':1,'maxLength':30000},'existingDemoArtifactRef':{'type':['string','null'],'maxLength':200}}},
  'repairPolicy':{'type':'object','required':['owner','total','used'],'additionalProperties':False,'properties':{'owner':{'enum':['platform','caller']},'total':{'type':'integer','minimum':0,'maximum':1},'used':{'type':'integer','minimum':0,'maximum':1}}}}}

class BrowserExecutor:
    VERSION='uap-browser-checker/1.2.0'
    def __init__(self):
        self.base=os.getenv('UAP_BROWSER_URL','http://127.0.0.1:19449');self.root=Path(os.getenv('UAP_BROWSER_JOBS','D:/CodexRuntime/yitong-universal-agent-platform/data/browser-jobs'))
    async def available(self):
        if not os.getenv('UAP_BROWSER_TOKEN'):return {'status':'NOT_CONFIGURED','checkerVersion':self.VERSION}
        try:
            async with httpx.AsyncClient(trust_env=False,timeout=4) as client:
                r=await client.get(self.base+'/health',headers={'X-UAP-Browser-Token':os.environ['UAP_BROWSER_TOKEN']});r.raise_for_status();return r.json()
        except (httpx.HTTPError,ValueError):return {'status':'UNAVAILABLE','checkerVersion':self.VERSION}
    async def check(self,run,attempt,answer,manifest):
        frozen=manifest.get('executors',{}).get('browser',{}).get('sha256')
        if frozen and frozen!=executors()['browser']['sha256']:raise MVPError('EXECUTOR_VERSION_CHANGED','固定浏览器执行器摘要发生变化，请保留原运行并核对发布版本',409)
        if not os.getenv('UAP_BROWSER_TOKEN'):raise MVPError('BROWSER_NOT_CONFIGURED','实际浏览器执行器尚未配置',503)
        ident=run['runId']+'_'+str(attempt);self.root.mkdir(parents=True,exist_ok=True);directory=self.root/ident
        if directory.exists():
            if not (directory/'broker-result.json').exists():raise MVPError('BROWSER_RESULT_UNKNOWN','浏览器任务结果待确认；只续查原运行',503)
        else:
            directory.mkdir(mode=0o700);(directory/'source').mkdir(mode=0o700);(directory/'evidence').mkdir(mode=0o700)
            for item in answer['files']:
                target=directory/'source'/safe_path(item['path']);target.parent.mkdir(parents=True,exist_ok=True);target.write_text(item['content'],encoding='utf-8')
            values=dict(manifest['designSystem']['config']['tokens']);overrides=manifest['designOverrides']
            if overrides.get('density')=='compact':values.update({'gap':'14px','cell-pad':'8px'})
            layout=manifest['designTemplate']['config']['layout'];required={'ledger':['#rows','#search','#status-filter'],'form-detail':['#record-form','#title','#record-detail'],'kanban':['#board','#todo','#doing','#done']}[layout]
            (directory/'job.json').write_text(_dump({'files':[f['path'] for f in answer['files']],'tokens':values,'smokeSteps':answer['smokeSteps'],'layout':layout,'requiredSelectors':required}),encoding='utf-8')
        headers={'X-UAP-Browser-Token':os.environ['UAP_BROWSER_TOKEN']}
        async with httpx.AsyncClient(trust_env=False,timeout=8) as client:
            # One submission; reconnects below only query the exact id.
            try:r=await client.post(self.base+'/jobs',headers=headers,json={'jobId':ident});r.raise_for_status()
            except httpx.HTTPError as error:raise MVPError('BROWSER_RESULT_UNKNOWN','浏览器提交未确认；只续查原运行',503) from error
            for _ in range(75):
                await asyncio.sleep(1)
                try:r=await client.get(self.base+'/jobs/'+ident,headers=headers);r.raise_for_status();status=r.json().get('status')
                except httpx.HTTPError:continue
                if status=='COMPLETED':
                    value=json.loads((directory/'evidence/quality.json').read_text(encoding='utf-8'));return value,directory/'evidence'
                if status in {'UNKNOWN','FAILED'}:raise MVPError('BROWSER_RESULT_UNKNOWN','浏览器未返回可验证完整结果；不重新生成',503)
        raise MVPError('BROWSER_RESULT_UNKNOWN','浏览器等待超时，请续查原运行；未重新生成',503)

class PluginCoordinator:
    """No second scheduler: create_app schedules this adapter using its existing run task owner."""
    def __init__(self,store,engine,browser=None):self.store=store;self.engine=engine;self.registry=AssetRegistry(store);self.browser=browser or BrowserExecutor();self.semaphore=asyncio.Semaphore(2);self.public_prefix=os.getenv('UAP_DESIGN_PUBLIC_PREFIX','').rstrip('/')

    def current_caller(self,identity):
        current=self.store.get_asset('caller',identity['id'])
        if current['status']!='AVAILABLE':reject('CALLER_REVOKED','调用方已停用',403)
        config=current['config'];ref=config.get('credentialRef');metadata=self.store.get_credential(ref);targets=metadata['allowedTarget'];target=targets[0] if isinstance(targets,list) else targets
        self.store.resolve_credential(ref,target,'platform')
        return {**config,'id':current['id']}

    @staticmethod
    def permission(identity,capability):
        if capability not in identity.get('capabilities',[]):reject('FORBIDDEN','缺少权限：'+capability,403)

    def model_binding(self,manifest):
        from .model_policy import model_policy
        policy=model_policy(self.store)
        if not policy['modelRef']:reject('MODEL_NOT_CONFIGURED','平台共享模型尚未配置',503)
        agent_id='uap-web-demo-executor'
        try:agent=self.store.get_asset('agent',agent_id)
        except MVPError:
            agent=None
        config={'name':'Web Demo 插件执行 Agent','status':'AVAILABLE','model':policy['modelRef'],
          'skills':[{'id':a['id'],'version':a['version']} for a in manifest['assets'] if a['kind']=='skill'],
          'limits':{'maxRounds':2,'maxToolCalls':16,'callTimeout':180,'maxContextBytes':300000,'maxTotalTokens':100000,'maxArtifactCount':100,'maxArtifactBytes':16000000}}
        if not agent or agent['config']!=config:agent=self.store.put_asset('agent',agent_id,config)
        binding=self.engine._freeze(agent);binding['reusableAssets']=copy.deepcopy(manifest);binding['pluginModelPolicy']=copy.deepcopy(policy)
        if manifest['workflow']['config'].get('adapter')=='web-demo-harness-v1':
            from .harness_runtime import runtime_binding
            binding['agentRuntime']=runtime_binding()
            binding['agent']['config']['limits'].update(maxRounds=8,maxToolCalls=12,maxTotalTokens=200000)
        return binding

    def reserve(self,body,identity):
        validate_schema(body,REQUEST_SCHEMA);self.permission(identity,'workflows:execute')
        if body.get('repairPolicy',{}).get('used',0)>body.get('repairPolicy',{}).get('total',1):reject('REPAIR_BUDGET_INVALID','已用修复次数超过总预算')
        request_digest=_digest(body)
        previous=self.store.protocol_get('plugin_request',body['requestId'],identity['id'])
        if previous:
            if previous['requestDigest']!=request_digest:reject('REQUEST_ID_CONFLICT','请求号对应的输入或资产引用发生变化',409)
            run=self.store.get_run(previous['runId']);self.check_binding_grants(run,identity);return run,False
        manifest=self.registry.bind(body,identity);binding=self.model_binding(manifest)
        existing=body['input'].get('existingDemoArtifactRef')
        if existing:
            artifact=self.store.artifact_record(existing);source_run=self.store.get_run(artifact['runId'])
            if source_run['owner']!=identity['id'] or source_run['request'].get('projectRef')!=body['projectRef']:reject('ARTIFACT_NOT_FOUND','找不到本项目获准的迭代原件',404)
            if artifact['name']!='answer.json':reject('ITERATION_SOURCE_INVALID','迭代须引用本项目原运行的 answer.json 工件')
            path=self.store.artifact(existing)['path'];value=json.loads(Path(path).read_text(encoding='utf-8'));validate_answer('demo',_dump(value),SCHEMAS['demo']);binding['iterationSource']={'artifactId':existing,'runId':source_run['runId'],'sha256':artifact['sha256'],'answer':value}
        request={**copy.deepcopy(body),'executionKind':'plugin-workflow','requestDigest':request_digest,'agent':binding['agent']['id'],'businessSystemId':identity['id'],'environment':'cloud','repairPolicy':body.get('repairPolicy',{'owner':'platform','total':1,'used':0})}
        return self.store.create_run(request,binding,identity['id'],idempotency=(body['requestId'],request_digest)),True

    def check_binding_grants(self,run,identity):
        for asset in run['binding']['reusableAssets']['assets']:self.registry.permit(identity,asset['kind'],asset['id'])

    def owned(self,run_id,identity):
        run=self.store.get_run(run_id)
        if run['owner']!=identity['id'] or run['request'].get('executionKind') not in {'plugin-workflow','design-validation','harness-capability'}:reject('RUN_NOT_FOUND','找不到获准的插件运行',404)
        self.check_binding_grants(run,identity);return run

    def descriptor(self,artifact):
        return {k:artifact[k] for k in ['artifactId','runId','producerSpanId','role','name','logicalPath','mediaType','sha256','bytes']}|{'downloadUrl':self.public_prefix+'/api/open/v1/design/artifacts/'+artifact['artifactId']}

    def public(self,run):
        result=run.get('result') or {};nodes=[]
        for span in self.store.spans(run['runId']):
            node={k:span.get(k) for k in ['spanId','parentSpanId','callId','callerType','executionMode','stage','status','startedAt','endedAt','inputDigest','outputDigest','implementationRef']}
            if span['stage']=='model':node.update(actualModel=(span.get('output') or {}).get('actualModel'),providerUsage=(span.get('output') or {}).get('usage'))
            nodes.append(node)
        return {'schemaVersion':'uap-workflow-result/v1','runId':run['runId'],'taskId':run['taskId'],'requestId':run['request'].get('requestId'),'projectRef':run['request'].get('projectRef'),'status':run['status'],'phase':run.get('currentStage','QUEUED'),'inputDigest':run['inputDigest'],'bindingManifest':run['binding'].get('reusableAssets'),'agentRuntime':run['binding'].get('agentRuntime',{'id':'legacy-python-fixed-flow','compatibility':True}),'nodes':nodes,'result':result,'error':run.get('error'),'reportFiles':[self.descriptor(a) for a in self.store.artifact_records(run['runId'])],
          'qualityPassed':result.get('qualityStatus')=='PASS','clientAutoRepairAllowed':False,'queryUrl':self.public_prefix+'/api/open/v1/design/runs/'+run['runId'],'completionMeaning':'Execution and quality are separate from Product Studio business acceptance'}

    def artifact(self,run,span,name,raw,role):
        target=Path(run['outputDir'])/name
        if target.exists():reject('ARTIFACT_ALREADY_EXISTS','封存文件已存在，不覆写')
        target.parent.mkdir(parents=True,exist_ok=True);target.write_bytes(raw)
        return self.store.register_artifact(run['runId'],span,target,role=role,expected_sha256=hashlib.sha256(raw).hexdigest(),expected_bytes=len(raw))

    def stage(self,run,name,inputs):
        self.store.update_run(run['runId'],currentStage=name);return self.store.start_span(run['runId'],name,inputs,caller_type='platform',call_id=run['runId']+':'+name+':'+uuid.uuid4().hex[:8])

    def design_contract(self,run):
        manifest=run['binding']['reusableAssets'];system=manifest['designSystem'];template=manifest['designTemplate']
        return {'schemaVersion':'uap-design-contract/v1','runId':run['runId'],'projectRef':run['request'].get('projectRef'),'requirementRevision':run['request'].get('requirementRevision'),
          'requirement':run['request'].get('input',{}).get('requirement'),'bindingSha256':manifest['sha256'],
          'designSystem':{k:system[k] for k in ['id','version','digest']},'designTemplate':{k:template[k] for k in ['id','version','digest']},'density':manifest['designOverrides'].get('density',system['config']['density']),
          'tokensCss':token_css(system['config'],manifest['designOverrides']),'components':template['config']['components'],'overrides':manifest['designOverrides'],'viewport':[1440,900],
          'resourceGuidance':[{'kind':a['kind'],'id':a['id'],'version':a['version'],'sha256':a['digest'],'rules':a['config'].get('rules',[])} for a in manifest['assets'] if a['kind'] in {'skill','design-system','knowledge'}],
          'responsibility':{'platform':'asset binding, generation, static/browser quality and at most one repair','productStudio':'requirements/project/source version/final preview/download/business template review'},'dataMode':'synthetic'}

    async def execute(self,run_id):
        async with self.semaphore:
            run=self.store.get_run(run_id)
            if run['status']!='CREATED':return
            self.store.update_run(run_id,status='RUNNING',currentStage='requirements.parse')
            preview=run['request'].get('executionKind')=='design-preview';manifest=run['binding']['reusableAssets'];policy=run['request'].get('repairPolicy',{'owner':'platform','total':0,'used':0});budget=max(0,policy['total']-policy['used']) if policy['owner']=='platform' else 0
            contract=self.design_contract(run);root=self.stage(run,'requirements.parse',{'source':'platform-fixed-orchestration','requirementRevision':run['request'].get('requirementRevision'),'inputDigest':run['inputDigest']})
            self.store.finish_span(run_id,root,'SUCCEEDED',output={'requirementCharacters':len(contract.get('requirement') or ''),'layout':manifest['designTemplate']['config']['layout'],'parsedBy':'platform schema and installed workflow; no separate model parser claimed'})
            span=self.stage(run,'design.contract',{'bindingSha256':manifest['sha256']})
            for name,value in [('binding-manifest.json',manifest),('design-contract.json',contract),('asset-inventory.json',[{k:a[k] for k in ['kind','id','version','digest']} for a in manifest['assets']])]:self.artifact(run,span,name,_dump(value).encode(),name.split('.')[0].upper())
            self.store.finish_span(run_id,span,'SUCCEEDED',output={'contractSha256':_digest(contract)})
            loaded=[{'id':a['id'],'version':a['version'],'digest':a['digest'],'guideLoaded':True,'declaredTools':a['config'].get('execution',{}).get('tools',[]),'executionEvidence':'See matching actual platform spans; registration is not execution'} for a in manifest['assets'] if a['kind']=='skill']
            self.store.event(run_id,'skill','GUIDES_LOADED',{'skills':loaded,'source':'platform-frozen-assets'})
            final_answer=None;quality=None;repairs=0;failure=None
            try:
                for attempt in range(1,budget+2):
                    if not preview:
                        identity=self.current_caller({'id':run['owner']});self.permission(identity,'workflows:execute');self.check_binding_grants(run,identity)
                    try:
                        if preview:answer=preview_answer(manifest['designTemplate']['config'],manifest['designSystem']['config'],manifest['designOverrides'])
                        else:answer=await self.generate(run,contract,attempt,failure)
                        span=self.stage(run,'source.static-check',{'attempt':attempt,'checkerVersion':'product-output-v1+uap-token-contract/v1','sourceType':'actual-python-validation'})
                        validate_answer('demo',_dump(answer),SCHEMAS['demo']);self.store.finish_span(run_id,span,'SUCCEEDED',output={'files':len(answer['files']),'checks':['strict old answer schema','local static resources','safe paths','offline restrictions','smoke result assertion']})
                        for file in answer['files']:self.artifact(run,span,'attempt-'+str(attempt)+'/source/'+file['path'],file['content'].encode('utf-8'),'SOURCE')
                        self.artifact(run,span,'attempt-'+str(attempt)+'/answer.json',_dump(answer).encode(),'ANSWER')
                        browser_span=self.stage(run,'browser.check',{'attempt':attempt,'checkerVersion':BrowserExecutor.VERSION,'sourceType':'actual-browser','viewport':[1440,900]})
                        quality,evidence=await self.browser.check(run,attempt,answer,manifest)
                        for path in sorted(evidence.iterdir()):
                            if path.is_file():self.artifact(run,browser_span,'attempt-'+str(attempt)+'/evidence/'+path.name,path.read_bytes(),'SCREENSHOT' if path.suffix=='.png' else 'QUALITY')
                        self.store.finish_span(run_id,browser_span,'SUCCEEDED' if quality['status']=='PASS' else 'FAILED',output={'qualityStatus':quality['status'],'checks':quality['checks']})
                        final_answer=answer
                        if quality['status']=='PASS':break
                        failure={'code':'QUALITY_FAILED','issues':[c for c in quality['checks'] if c['status']=='FAIL'],'previousAnswer':answer}
                    except MVPError as error:
                        if not error.code.startswith(('OUTPUT_','DEMO_')) or error.code=='OUTPUT_NOT_WRITABLE':raise
                        for opened in self.store.spans(run_id):
                            if opened['status']=='STARTED' and opened['stage'] in {'source.generate','source.static-check','browser.check'}:self.store.finish_span(run_id,opened['spanId'],'FAILED',error={'code':error.code,'message':error.message})
                        failure={'code':error.code,'issues':[{'location':'output','description':error.message}],'previousAnswer':locals().get('answer')}
                        self.store.event(run_id,'validation','ATTEMPT_FAILED',{'attempt':attempt,'code':error.code,'message':error.message})
                    if attempt<=budget and not preview:
                        repairs+=1;self.store.event(run_id,'repair','BOUNDED_REPAIR_REQUESTED',{'totalBudget':policy['total'],'usedByCaller':policy['used'],'platformRepairs':repairs,'formatAndVisualShareOneBudget':True,'attempt':attempt})
                    else:break
                span=self.stage(run,'artifact.seal',{'qualityStatus':quality['status'] if quality else 'NOT_RUN','repairCount':repairs})
                if final_answer:
                    package=io.BytesIO()
                    with zipfile.ZipFile(package,'w',zipfile.ZIP_DEFLATED) as archive:
                        for file in final_answer['files']:archive.writestr(file['path'],file['content'].encode('utf-8'))
                    self.artifact(run,span,'demo-source.zip',package.getvalue(),'SOURCE_PACKAGE')
                    self.artifact(run,span,'answer.json',_dump(final_answer).encode(),'FINAL_ANSWER')
                rule_checks=[{'assetId':a['id'],'version':a['version'],'ruleId':rule['id'],'evaluation':rule['evaluation'],'status':'NOT_RUN','reason':'No media-specific automated checker was bound for this guidance rule; browser checks are listed separately'} for a in manifest['assets'] for rule in a['config'].get('rules',[]) if a['kind']=='design-system']
                quality_summary={'schemaVersion':'uap-quality-summary/v1','runId':run_id,'status':quality['status'] if quality else 'NOT_RUN','checks':quality['checks'] if quality else [],'guidanceRuleChecks':rule_checks,'failure':failure if not final_answer else None,'modelSelfEvaluation':{'status':'NOT_RUN','reason':'No model aesthetic judgement substituted for browser evidence'},'repairBudget':{'total':policy['total'],'usedByCaller':policy['used'],'platformFormatOrDesignRepairs':repairs,'owner':policy['owner'],'remaining':max(0,policy['total']-policy['used']-repairs)},'browserExecuted':quality is not None}
                self.artifact(run,span,'quality-report.json',_dump(quality_summary).encode(),'QUALITY_REPORT')
                skill_evidence={**quality_summary['repairBudget'],'skills':loaded,'toolSpans':[{'spanId':s['spanId'],'stage':s['stage'],'status':s['status']} for s in self.store.spans(run_id)]}
                self.artifact(run,span,'skill-execution.json',_dump(skill_evidence).encode(),'SKILL_EVIDENCE')
                success=bool(final_answer and quality and quality['status']=='PASS');status='SUCCEEDED' if success else 'PARTIAL' if final_answer else 'FAILED'
                self.store.finish_span(run_id,span,'SUCCEEDED',output={'artifactCount':len(self.store.artifact_records(run_id)),'qualityPassed':success})
                self.store.update_run(run_id,status=status,technicalResult='PASS' if success else 'FAIL',currentStage='SEALED',summary='设计插件完成并取得实际浏览器证据' if success else '本次未通过全部质量检查，原产物和失败证据已保留',result={'schemaVersion':'uap-web-demo/v1','demo':final_answer,'qualityStatus':quality_summary['status'],'repairBudget':quality_summary['repairBudget'],'skillEvidence':loaded,'realModelInvoked':not preview,'formalBusinessAcceptance':False})
                if preview and success:self.register_preview(run)
            except asyncio.CancelledError:raise
            except Exception as error:
                code=getattr(error,'code','PLUGIN_EXECUTION_FAILED');unknown=code in {'MODEL_TIMEOUT','BROWSER_RESULT_UNKNOWN','PERSISTENCE_FAILED','HARNESS_RESULT_UNKNOWN'}
                for opened in self.store.spans(run_id):
                    if opened['status']=='STARTED':self.store.finish_span(run_id,opened['spanId'],'INCOMPLETE' if unknown else 'FAILED',error={'code':code,'message':self.store.safe(str(error))})
                self.store.update_run(run_id,status='UNKNOWN' if unknown else 'FAILED',traceCompleteness='INCOMPLETE' if unknown else 'COMPLETE',error={'code':code,'message':self.store.safe(str(error))},currentStage='INTERRUPTED',result={'qualityStatus':'NOT_RUN','realModelInvoked':not preview,'repairBudget':{'total':policy['total'],'usedByCaller':policy['used'],'platformFormatOrDesignRepairs':repairs,'owner':policy['owner']},'recovery':'Query this original run and retrieve original artifacts; do not repeat generation'})

    async def generate(self,run,contract,attempt,failure):
        span=self.stage(run,'source.generate',{'attempt':attempt,'adapter':'web-demo-v1','modelRef':{k:run['binding']['model'][k] for k in ['id','version','digest']}})
        manifest=run['binding']['reusableAssets'];template=manifest['designTemplate']['config'];system=manifest['designSystem']['config']
        guides='\n'.join(a['config'].get('instructions','') for a in manifest['assets'] if a['kind'] in {'skill','design-system'})
        example=preview_answer(template,system,manifest['designOverrides'])
        prompt='你是平台受控 Web Demo 开发 Agent。输出必须是 JSON，仅 summary/files/smokeSteps 三个顶层字段；files 项仅 path/encoding/content，完整源码，禁止 Markdown 围栏。生成一次可直接离线运行的桌面 Demo，合成业务数据。不得访问任何外部服务或假称已通过浏览器。使用给定设计契约和模板真实结构及组件，允许按需求改文案和合成数据，但保留关键选择器及可操作行为。每次返回全量源码，至少3步且含真实结果断言，最多15步。smokeSteps 中 fill/select/assertText 的 value 必须是非空字符串（绝不能填空字符串），assertCount 的 value 必须是 JSON 整数例如 1（不能是字符串 "1"）。click 不需要 value。请选择无需清空输入的简洁主流程。必须包含用户可见结果的 assertText 或 assertCount。尽量紧凑，HTML/CSS/JS 合计不超过22000字符。修复格式/设计共享一次预算。\n平台固定 Skill 指引：'+guides
        payload={'contract':contract,'legacyAnswerSchema':SCHEMAS['demo'],'layout':template['layout'],'starterCompleteSource':example,'requirement':run['request']['input']['requirement'],'instructions':'请实际编写满足需求的完整源码和与业务数据一致的 smokeSteps，保持所有 design tokens 声明原值并实际使用它们。至少覆盖该布局的搜索/表单校验/详情或状态推进。不要引入网络、CDN、后端、构建或新依赖。'}
        if run['binding'].get('iterationSource'):payload['existingSource']=run['binding']['iterationSource']['answer']
        if failure:payload['repair']={'issues':failure['issues'],'previousAnswer':failure.get('previousAnswer'),'instruction':'仅修复指出问题，返回全量文件；这就是本任务唯一一次修复。'}
        if run['binding'].get('agentRuntime'):
            from .harness_runtime import HarnessExecutor,KNOWLEDGE_TOOL,search_frozen_knowledge
            async def invoke(ident,arguments,tool_span):
                if ident!='design.knowledge.search':raise MVPError('TOOL_NOT_BOUND','本次生成未绑定此工具',403)
                output=search_frozen_knowledge(manifest,arguments['query'])
                self.artifact(run,tool_span,'attempt-'+str(attempt)+'/design-knowledge-'+tool_span+'.json',_dump(output).encode(),'KNOWLEDGE_EVIDENCE')
                return output
            result=await HarnessExecutor(self.store,self.engine).execute(run,parent_span=span,system_prompt=prompt+'\n先实际调用 uap_design_knowledge_search 检索本次设计约束（查询颜色、字体或设计），检索一次获得回执后立即生成全量源码。工具回执只证明知识检索，不代表浏览器已执行。',
                question=_dump(payload),tools=[KNOWLEDGE_TOOL],invoke=invoke,attempt=attempt,max_calls=3)
            if not result['toolReceipts']:raise MVPError('HARNESS_TOOL_EVIDENCE_MISSING','未实际检索绑定设计知识，不能完成本次生成',422)
            self.artifact(run,span,'attempt-'+str(attempt)+'/harness-runtime.json',_dump({k:v for k,v in result.items() if k!='answer'}).encode(),'RUNTIME_EVIDENCE')
            answer=validate_answer('demo',result['answer'],SCHEMAS['demo'])
            self.store.finish_span(run['runId'],span,'SUCCEEDED',output={'runtime':run['binding']['agentRuntime'],'nativeSessionId':result['sessionId'],'modelCalls':result['modelCalls'],'toolReceipts':result['toolReceipts'],'schema':'legacy-demo-top-level-preserved'})
            return answer
        limits=self.engine._limits(run);result,model_span=await self.engine._model(run,run['binding']['model'],[{'role':'system','content':prompt},{'role':'user','content':_dump(payload)}],[],attempt,span,limits)
        answer=validate_answer('demo',result['message'].get('content',''),SCHEMAS['demo']);self.store.finish_span(run['runId'],span,'SUCCEEDED',output={'modelSpanId':model_span,'actualModel':result['observed'].get('actualModel'),'schema':'legacy-demo-top-level-preserved'})
        return answer

    def reserve_preview(self,body,owner):
        allowed={'designSystemRef','designTemplateRef','designOverrides'}
        if set(body)-allowed:reject('DESIGN_INPUT_INVALID','预览参数包含不支持字段')
        system=self.registry.resolve('design-system',body['designSystemRef']);template=self.registry.resolve('design-template',body['designTemplateRef'],new_use=False);validate_schema(body.get('designOverrides',{}),OVERRIDES)
        manifest={'schemaVersion':'uap-asset-binding/v1','workflow':None,'designSystem':system,'designTemplate':template,'assets':[system,template],'executors':executors(),'designOverrides':body.get('designOverrides',{})};manifest['sha256']=_digest(manifest)
        request={'executionKind':'design-preview','requestId':'preview-'+manifest['sha256'],'input':{'requirement':'项目原生模板实际浏览器预览；合成数据，不调用模型'},'projectRef':'asset-previews','requirementRevision':1,'repairPolicy':{'owner':'platform','total':0,'used':0}}
        return self.store.create_run(request,{'reusableAssets':manifest},owner,idempotency=(request['requestId'],manifest['sha256']))

    def register_preview(self,run):
        manifest=run['binding']['reusableAssets'];items=(self.store.get_workspace_policy('design-previews') or {}).get('items',[]);artifacts=[self.descriptor(a) for a in self.store.artifact_records(run['runId']) if a['role'] in {'SOURCE_PACKAGE','SCREENSHOT','QUALITY_REPORT','FINAL_ANSWER'}]
        for kind,key in [('design-template','designTemplate'),('design-system','designSystem')]:
            asset=manifest[key];entry={'assetKind':kind,'assetId':asset['id'],'assetVersion':asset['version'],'assetDigest':asset['digest'],'designSystemRef':{k:manifest['designSystem'][k] for k in ['id','version','digest']},'designTemplateRef':{k:manifest['designTemplate'][k] for k in ['id','version','digest']},'runId':run['runId'],'artifacts':artifacts,'actualBrowser':True,'syntheticData':True,'realModelInvoked':False}
            if not any(i['assetKind']==kind and i['runId']==run['runId'] for i in items):items.append(entry)
        self.store.put_workspace_policy('design-previews',{'items':items})

    async def recheck(self,run_id):
        """Explicit validation-only child Run. Original terminal execution never reopens."""
        original=self.store.get_run(run_id)
        if original['status'] not in {'SUCCEEDED','PARTIAL','FAILED'}:reject('RUN_NOT_TERMINAL','仅对已结束且有源码的原运行补充检查',409)
        refs=[a for a in self.store.artifact_records(run_id) if a['logicalPath']=='answer.json']
        if len(refs)!=1:reject('SOURCE_NOT_AVAILABLE','原 answer 工件未唯一封存')
        source=self.store.artifact(refs[0]['artifactId']);answer=json.loads(Path(source['path']).read_text(encoding='utf-8'))
        manifest=copy.deepcopy(original['binding']['reusableAssets']);manifest['executors']=executors();ident='recheck-'+run_id+'-'+manifest['executors']['browser']['sha256'][:16]
        request={'executionKind':'design-validation','originalRunId':run_id,'originalAnswerSha256':source['sha256'],'projectRef':original['request'].get('projectRef'),'requestId':ident,'newModelCall':False}
        run=self.store.create_run(request,{'reusableAssets':manifest},original['owner'],idempotency=(ident,_digest(request)))
        if run['status']!='CREATED':return self.public(run)
        self.store.update_run(run['runId'],status='RUNNING',currentStage='browser.recheck')
        span=self.store.start_span(run['runId'],'browser.recheck',{'originalRunId':run_id,'originalSha256':source['sha256'],'actualChecker':manifest['executors']['browser'],'newModelCall':False},caller_type='platform')
        try:
            quality,evidence=await self.browser.check(run,1,answer,manifest)
            for path in sorted(evidence.iterdir()):
                if path.is_file():self.artifact(run,span,'recheck/'+path.name,path.read_bytes(),'SCREENSHOT' if path.suffix=='.png' else 'QUALITY')
            self.store.finish_span(run['runId'],span,'SUCCEEDED' if quality['status']=='PASS' else 'FAILED',output={'status':quality['status'],'newModelCall':False})
            self.store.update_run(run['runId'],status='SUCCEEDED' if quality['status']=='PASS' else 'PARTIAL',currentStage='SEALED',result={'qualityStatus':quality['status'],'newModelCall':False,'originalRunId':run_id,'originalAnswerSha256':source['sha256']})
        except BaseException:
            self.store.interrupt_run(run['runId'],message='补充检查中断，原生成运行不变；只查询原检查编号');raise
        return self.public(self.store.get_run(run['runId']))
