"""Shared version/permission/dependency contracts, independent of any business workflow."""
from __future__ import annotations
import copy,re,hashlib,os,base64,json
from pathlib import Path
from jsonschema import Draft202012Validator
from .store import MVPError,_digest,_dump
from .design_seeds import TOKEN_CONTRACT,fixtures

KINDS={'design-system','design-template','plugin-workflow','skill','knowledge'}
TOOLS={'requirements.parse','design.contract','source.generate','source.static-check','browser.check','artifact.seal','design.knowledge.search'}
def tool_contracts():
    from .product_output import SCHEMAS
    artifact={'type':'object','required':['artifactId','runId','sha256','bytes'],'properties':{'artifactId':{'type':'string'},'runId':{'type':'string'},'sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'},'bytes':{'type':'integer','minimum':0}}}
    definitions={
      'requirements.parse':({'type':'object','required':['requirement','requirementRevision'],'properties':{'requirement':{'type':'string','minLength':1,'maxLength':30000},'requirementRevision':{'type':'integer','minimum':1}}},{'type':'object','required':['layout','inputDigest']},['assigned-input:read']),
      'design.contract':({'type':'object','required':['bindingManifest','designOverrides']},{'type':'object','required':['tokensCss','designSystem','designTemplate','viewport']},['asset-fixed-version:read','assigned-artifact:write']),
      'source.generate':({'type':'object','required':['contract','requirement','frozenModelRef']},SCHEMAS['demo'],['managed-model:invoke','assigned-input:read']),
      'source.static-check':(SCHEMAS['demo'],{'type':'object','required':['files','checks']},['assigned-artifact:read']),
      'browser.check':({'type':'object','required':['files','tokens','smokeSteps','layout']},{'type':'object','required':['status','checks','viewport','checkerVersion'],'properties':{'status':{'enum':['PASS','FAIL']},'checks':{'type':'array'},'viewport':{'const':[1440,900]},'checkerVersion':{'type':'string'}}},['browser:networkless','assigned-artifact:read','assigned-evidence:write']),
      'artifact.seal':({'type':'object','required':['validatedSource','qualityReport','bindingManifest']},{'type':'array','items':artifact},['assigned-artifact:write']),
      'design.knowledge.search':({'type':'object','required':['query'],'additionalProperties':False,'properties':{'query':{'type':'string','minLength':1,'maxLength':300}}},{'type':'object','required':['method','matches','bindingSha256'],'properties':{'method':{'const':'lexical-fixed-asset-v1'},'matches':{'type':'array'},'bindingSha256':{'type':'string'}}},['asset-fixed-version:read'])}
    return [{'id':ident,'version':'1','runtime':'uap-web-demo/v1','invocation':'platform-fixed-orchestration','inputSchema':inp,'outputSchema':out,'permissions':permissions} for ident,(inp,out,permissions) in definitions.items()]
def executors():
    root=Path(__file__).parent
    return {'workflow':{'id':'web-demo-v1','sha256':hashlib.sha256((root/'plugin_workflows.py').read_bytes()).hexdigest()},'static':{'id':'product-output-v1','sha256':hashlib.sha256((root/'product_output.py').read_bytes()).hexdigest()},'browser':{'id':'uap-browser-checker/1.2.0','sha256':hashlib.sha256((root/'web_demo_check.mjs').read_bytes()).hexdigest()},'artifact':{'id':'integration-mvp-artifacts-v1'}}
TOKEN_NAMES={'background','surface','ink','muted','accent','accent-soft','on-accent','border','danger','focus','radius','gap','body-size','cell-pad','font-body','font-heading','shadow'}
OVERRIDES={'type':'object','additionalProperties':False,'properties':{'density':{'enum':['comfortable','compact']}}}
REF={'type':'object','required':['id','version'],'additionalProperties':False,'properties':{'id':{'type':'string','pattern':'^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$'},'version':{'type':'string','pattern':'^[1-9][0-9]*$'},'sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'}}}

def reject(code,message,status=422):raise MVPError(code,message,status)

def validate_schema(value,schema):
    errors=list(Draft202012Validator(schema).iter_errors(value))
    if errors:reject('DESIGN_INPUT_INVALID',errors[0].json_path+': '+errors[0].message[:500])

def is_design(kind,config):return kind in KINDS-{'skill'} or kind=='skill' and (config.get('functionSkill') is True or config.get('assetSchema')=='uap-generic-asset/v1')

def preflight(kind,config):
    if kind not in KINDS or not isinstance(config,dict):reject('ASSET_KIND_INVALID','不支持的可复用资产类型')
    from .generic_assets import SCHEMA_VERSION,validate_generic
    if config.get('assetSchema')==SCHEMA_VERSION:
        if len(_dump(config))>500000:reject('DESIGN_ASSET_TOO_LARGE','单份资产内容超过限额')
        return validate_generic(kind,config)
    if kind=='knowledge':reject('GENERIC_ASSET_INVALID','版本化知识须采用通用知识Schema')
    for field in ['name','description','source','dependencies','tokenContract']:
        if field not in config:reject('DESIGN_ASSET_INVALID','缺少资产字段：'+field)
    if config['tokenContract']!=TOKEN_CONTRACT:reject('ASSET_INCOMPATIBLE','设计 token 契约版本不兼容')
    if len(_dump(config))>500000:reject('DESIGN_ASSET_TOO_LARGE','单份资产内容超过限额')
    if not isinstance(config['dependencies'],list) or len(config['dependencies'])>30:reject('DESIGN_DEPENDENCIES_INVALID','资产依赖格式不正确')
    for dependency in config['dependencies']:
        if not isinstance(dependency,dict) or dependency.get('kind') not in KINDS:reject('DESIGN_DEPENDENCIES_INVALID','依赖须固定类型和版本')
        validate_schema({k:v for k,v in dependency.items() if k!='kind'},REF)
    if kind=='design-system':
        tokens=config.get('tokens',{})
        if set(tokens)!=TOKEN_NAMES:reject('DESIGN_TOKENS_INVALID','设计 token 集须完整且不包含额外执行字段')
        for key,value in tokens.items():
            if not isinstance(value,str) or len(value)>200 or re.search(r'[{};<>@]|url\(|https?:|javascript:',value,re.I):reject('DESIGN_TOKENS_INVALID','token 不得包含可执行内容或外部依赖')
            if key in {'background','surface','ink','muted','accent','accent-soft','on-accent','border','danger','focus'} and not re.fullmatch('#[0-9a-fA-F]{6}',value):reject('DESIGN_TOKENS_INVALID','颜色须为六位 HEX')
        for field in ['states','components','grid','accessibility','scope']:
            if field not in config:reject('DESIGN_ASSET_INVALID','缺少设计规范：'+field)
    elif kind=='design-template':
        if config.get('layout') not in {'ledger','form-detail','kanban'}:reject('DESIGN_TEMPLATE_INVALID','未知初版布局类型')
        if not all(isinstance(config.get(k),str) and config[k] for k in ['body','script','css']):reject('DESIGN_TEMPLATE_INVALID','模板须有可运行 HTML/CSS/JS')
        from .design_seeds import preview_answer
        from .product_output import validate_answer,SCHEMAS
        example=next(x[2] for x in fixtures() if x[0]=='design-system')
        validate_answer('demo',_dump(preview_answer(config,example)),SCHEMAS['demo'])
    elif kind=='skill':
        if config.get('adapter')!='instructions-only-v1' or not isinstance(config.get('instructions'),str):reject('SKILL_GUIDE_INVALID','功能 Skill 须有明确指引')
        execution=config.get('execution',{})
        if execution.get('runtime')!='uap-web-demo/v1' or not execution.get('tools') or set(execution['tools'])-TOOLS:reject('SKILL_EXECUTOR_UNAVAILABLE','Skill 工具尚未安装或未经许可')
        for field in ('inputSchema','outputSchema'):Draft202012Validator.check_schema(config.get(field))
    elif kind=='plugin-workflow':
        if config.get('adapter') not in {'web-demo-v1','web-demo-harness-v1'} or config.get('protocol')!='uap-web-demo/v1':reject('PLUGIN_NOT_INSTALLED','该插件执行适配器未安装')
        if config.get('stages')!=['requirements.parse','design.contract','source.generate','source.static-check','browser.check','repair.once','artifact.seal']:reject('PLUGIN_WORKFLOW_INVALID','初版使用已安装的受控步骤，不接受任意代码/命令')
        if config.get('resourceLimits',{}).get('maxRepairRounds') not in {0,1}:reject('REPAIR_BUDGET_INVALID','总修复次数不得超过一轮')
    return {'supported':True,'errors':[],'warnings':[],'networkCalled':False,'implementation':'uap-reusable-assets/v1'}

class AssetRegistry:
    def __init__(self,store):self.store=store

    @staticmethod
    def permit(identity,kind,ident):
        grants=identity.get('assetGrants',{})
        if ident not in grants.get(kind,[]):reject('ASSET_NOT_FOUND','找不到获准使用的资产版本',404)

    def resolve(self,kind,ref,identity=None,new_use=True):
        if kind not in KINDS:reject('ASSET_KIND_INVALID','不支持的资产类型')
        validate_schema(ref,REF)
        if identity:self.permit(identity,kind,ref['id'])
        asset=self.store.get_asset(kind,ref['id'],ref['version'])
        if not is_design(kind,asset['config']):reject('ASSET_NOT_FOUND','指定版本不是通用设计资产',404)
        if ref.get('sha256') and ref['sha256']!=asset['digest']:reject('ASSET_DIGEST_MISMATCH','资产版本摘要不一致',409)
        if new_use and asset['status']!='AVAILABLE':reject('ASSET_NOT_AVAILABLE','该资产版本禁止用于新执行',409)
        preflight(kind,asset['config']);return asset

    def catalog(self,identity=None):
        values=[]
        for kind in sorted(KINDS):
            for asset in self.store.list_assets(kind):
                if not is_design(kind,asset['config']):continue
                if identity:
                    try:self.permit(identity,kind,asset['id'])
                    except MVPError:continue
                values.append(self.view(asset,identity=identity))
        return values

    def catalog_page(self,limit=20,cursor='',kind='',q='',format='',include_history=False,identity=None):
        if type(limit) is not int or not 1<=limit<=100 or len(q)>200 or kind and kind not in KINDS:
            reject('INVALID_ASSET_PAGE','资源分页参数无效',400)
        signature=_digest({'kind':kind,'q':q,'format':format,'history':include_history,'identity':identity})
        before=None
        if cursor:
            try:
                if len(cursor)>2048:raise ValueError()
                value=json.loads(base64.urlsafe_b64decode(cursor+'='*(-len(cursor)%4)))
                if value['signature']!=signature or type(value['before']) is not int:raise ValueError()
                before=value['before']
            except (ValueError,KeyError,TypeError):reject('INVALID_ASSET_CURSOR','分页位置不属于当前筛选，请从首页重新查看',400)
        values=[];last=None;more=False
        while len(values)<=limit:
            rows=self.store.asset_page_candidates([kind] if kind else sorted(KINDS),before,min(limit+1,100),not include_history)
            if not rows:break
            for rowid,asset in rows:
                before=rowid
                if not is_design(asset['kind'],asset['config']):continue
                if identity:
                    try:self.permit(identity,asset['kind'],asset['id'])
                    except MVPError:continue
                config=asset['config']
                if q and q.casefold() not in ' '.join(str(config.get(k,'')) for k in ['name','description']).casefold() and q.casefold() not in asset['id'].casefold():continue
                if format and format not in self.view(asset,identity=identity).get('formats',[]):continue
                if len(values)==limit:more=True;break
                item=self.view(asset,identity=identity)
                # Screenshots and full dependency contracts are fetched only for the chosen version.
                item['previewCount']=len(item.pop('previews',[]));item.pop('installedToolContracts',None)
                values.append(item);last=rowid
            if more or len(rows)<min(limit+1,100):break
        next_cursor=base64.urlsafe_b64encode(json.dumps({'before':last,'signature':signature}).encode()).decode().rstrip('=') if more else ''
        return {'items':values,'limit':limit,'hasMore':more,'nextCursor':next_cursor,'pagination':'KEYSET','totalKnown':False}

    def view(self,asset,details=False,identity=None):
        config=asset['config'];value={k:copy.deepcopy(asset[k]) for k in ['kind','id','version','digest','status','createdAt']}
        value.update(sha256=asset['digest'],name=config['name'],description=config['description'],source=config['source'],scope=config.get('scope',[]),dependencies=config.get('dependencies',[]),tokenContract=config.get('tokenContract'))
        from .generic_assets import metadata
        value.update(metadata(asset['kind'],config))
        value['evidenceStates']['published']=asset['status']=='AVAILABLE'
        if details:value['content']=copy.deepcopy(config)
        if config.get('libraryFiles'):value['libraryFiles']=copy.deepcopy(config['libraryFiles'])
        if details and asset['kind']=='skill':value['installedToolContracts']=[t for t in tool_contracts() if t['id'] in config.get('execution',{}).get('tools',[])]
        if asset['kind'] in {'design-template','design-system'}:
            value['previews']=[r for r in (self.store.get_workspace_policy('design-previews') or {}).get('items',[]) if r.get('assetKind')==asset['kind'] and r.get('assetId')==asset['id'] and r.get('assetVersion')==asset['version'] and r.get('assetDigest')==asset['digest'] and (identity is None or r.get('designSystemRef',{}).get('id') in identity.get('assetGrants',{}).get('design-system',[]) and r.get('designTemplateRef',{}).get('id') in identity.get('assetGrants',{}).get('design-template',[]))]
            for preview in value['previews']:
                for artifact in preview.get('artifacts',[]):artifact['downloadUrl']=os.getenv('UAP_DESIGN_PUBLIC_PREFIX','').rstrip('/')+'/api/open/v1/design/artifacts/'+artifact['artifactId']
        return value

    def save(self,kind,ident,config):
        preflight(kind,config)
        if kind=='design-template' and config.get('status')=='AVAILABLE' and config.get('assetSchema')!='uap-generic-asset/v1':reject('PREVIEW_REQUIRED','新模板版本先保存草稿并取得实际预览，然后发布')
        for ref in config['dependencies']:self.resolve(ref['kind'],{k:v for k,v in ref.items() if k!='kind'},new_use=config.get('status')=='AVAILABLE')
        return self.view(self.store.put_asset(kind,ident,config),True)

    def status(self,kind,ref,status):
        asset=self.resolve(kind,ref,new_use=False)
        if status not in {'DRAFT','AVAILABLE','DISABLED','ARCHIVED'}:reject('ASSET_STATUS_INVALID','不支持的生命周期')
        if status=='AVAILABLE':
            for dep in asset['config']['dependencies']:self.resolve(dep['kind'],{k:v for k,v in dep.items() if k!='kind'})
            if kind=='design-template' and asset['config'].get('assetSchema')!='uap-generic-asset/v1' and not self.view(asset)['previews']:reject('PREVIEW_REQUIRED','请先完成当前版本实际浏览器预览，再发布')
        return self.view(self.store.set_asset_status(kind,ref['id'],ref['version'],status),True)

    def bind(self,body,identity=None):
        default_workflow=self.store.get_workspace_policy('design-default-workflow') or {'id':'uap-web-demo','version':'1'}
        workflow=self.resolve('plugin-workflow',body.get('workflowRef',default_workflow),identity)
        if workflow['config'].get('adapter') not in {'web-demo-v1','web-demo-harness-v1'} or workflow['config'].get('assetSchema')=='uap-generic-asset/v1':reject('PLUGIN_NOT_INSTALLED','此能力包没有已安装并验收的 Web Demo 执行器')
        defaults=workflow['config']['defaults']
        system=self.resolve('design-system',body.get('designSystemRef',defaults['designSystemRef']),identity)
        template=self.resolve('design-template',body.get('designTemplateRef',defaults['designTemplateRef']),identity)
        if any(a['config'].get('tokenContract')!=TOKEN_CONTRACT or a['config'].get('assetSchema')=='uap-generic-asset/v1' for a in [system,template]):reject('ASSET_MEDIA_INCOMPATIBLE','Web Demo 必须绑定兼容 HTML 及当前设计契约的规范与模板')
        from .generic_assets import REFERENCE,validate_combination,metadata
        supplemental=body.get('resourceRefs',[])
        validate_schema(supplemental,{'type':'array','maxItems':16,'items':REFERENCE})
        extra=[self.resolve(ref['kind'],{k:v for k,v in ref.items() if k!='kind'},identity) for ref in supplemental]
        if any(a['kind'] not in {'skill','knowledge','design-system'} for a in extra):reject('RESOURCE_BINDING_INVALID','补充资源仅接受作业Skill、知识依据或设计指引')
        if any('HTML' not in metadata(a['kind'],a['config'])['formats'] for a in extra):reject('ASSET_MEDIA_INCOMPATIBLE','补充资产不支持本次HTML作品')
        if any(a['kind']=='design-system' and a['config'].get('assetSchema')!='uap-generic-asset/v1' for a in extra):reject('DESIGN_SYSTEM_CONFLICT','一次Web任务只能有一套结构化样式；补充规范须为作业指引')
        overrides=body.get('designOverrides',{});validate_schema(overrides,OVERRIDES)
        graph=self._graph([workflow,system,template,*extra],identity);validate_combination(graph,'HTML')
        pinned={'schemaVersion':'uap-asset-binding/v1','workflow':workflow,'designSystem':system,'designTemplate':template,'assets':graph,'toolContracts':tool_contracts(),'executors':executors(),'designOverrides':copy.deepcopy(overrides)}
        pinned['sha256']=_digest(pinned);return pinned

    def _graph(self,roots,identity=None):
        graph={};visiting=set();versions={}
        def visit(asset):
            key=asset['kind']+':'+asset['id']+'@'+asset['version']
            identity_key=asset['kind']+':'+asset['id']
            if identity_key in versions and versions[identity_key]!=asset['version']:reject('ASSET_DEPENDENCY_CONFLICT','同一资产在一次执行中不能混用不同版本')
            versions[identity_key]=asset['version']
            if key in visiting:reject('ASSET_DEPENDENCY_CYCLE','资产依赖存在环')
            if key in graph:return
            visiting.add(key)
            for dependency in asset['config']['dependencies']:visit(self.resolve(dependency['kind'],{k:v for k,v in dependency.items() if k!='kind'},identity))
            visiting.remove(key);graph[key]=copy.deepcopy(asset)
        for asset in roots:visit(asset)
        return list(graph.values())

    def bind_references(self,body,identity=None):
        from .generic_assets import BINDING_REQUEST,metadata,validate_combination
        validate_schema(body,BINDING_REQUEST)
        assets=self._graph([self.resolve(r['kind'],{k:v for k,v in r.items() if k!='kind'},identity) for r in body['references']],identity)
        media=body.get('artifactFormat');rows=[]
        for asset in assets:
            info=metadata(asset['kind'],asset['config'])
            if media and media not in info['formats']:reject('ASSET_MEDIA_INCOMPATIBLE',asset['kind']+':'+asset['id']+'@'+asset['version']+' 与 '+media+' 不兼容')
            rows.append({'kind':asset['kind'],'id':asset['id'],'version':asset['version'],'sha256':asset['digest'],**info})
        compatibility=validate_combination(assets,media,body.get('templateOverrides'))
        pinned={'schemaVersion':'uap-generic-binding/v1','consumerRef':body.get('consumerRef'),
            'artifactFormat':media,'assets':assets,'capabilities':rows,'modelCallPerformed':False,
            'knowledgeSources':[],'guidanceLoaded':False,'toolExecuted':False,'resultChecked':False}
        if body.get('templateOverrides'):pinned['templateOverrides']=copy.deepcopy(body['templateOverrides'])
        pinned['compatibility']=compatibility
        pinned['sha256']=_digest(pinned);return pinned

    def seed(self):
        created=[]
        for kind,ident,config in fixtures():
            try:
                existing=self.store.get_asset(kind,ident,'1');created.append(self.view(existing));continue
            except MVPError as error:
                if error.code!='ASSET_NOT_FOUND':raise
            config=copy.deepcopy(config);config['status']='DRAFT' if kind in {'design-template','plugin-workflow'} else 'AVAILABLE'
            created.append(self.save(kind,ident,config))
        return created
