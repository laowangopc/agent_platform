"""Typed, medium-independent asset definitions; registration never implies execution."""
from __future__ import annotations

from jsonschema import Draft202012Validator
from .store import MVPError

SCHEMA_VERSION = 'uap-generic-asset/v1'
FORMATS = ['HTML', 'PPTX', 'XLSX', 'DOCX', 'TEXT', 'IMAGE', 'VIDEO', 'PDF', 'DRAWIO']
REFERENCE = {'type':'object','required':['kind','id','version'],'additionalProperties':False,
    'properties':{'kind':{'enum':['design-system','design-template','skill','plugin-workflow','knowledge']},
        'id':{'type':'string','pattern':'^[A-Za-z0-9][A-Za-z0-9_.-]{0,119}$'},
        'version':{'type':'string','pattern':'^[1-9][0-9]*$'},
        'sha256':{'type':'string','pattern':'^[0-9a-f]{64}$'}}}
BINDING_REQUEST={'type':'object','required':['references'],'additionalProperties':False,'properties':{
    'references':{'type':'array','minItems':1,'maxItems':30,'items':REFERENCE},
    'artifactFormat':{'enum':FORMATS},'consumerRef':{'type':'string','minLength':1,'maxLength':200},
    'templateOverrides':{'type':'object','maxProperties':20}}}
COMMON = {'type':'object','required':['assetSchema','name','description','owner','source','formats','scope','dependencies'],
    'properties':{'assetSchema':{'const':SCHEMA_VERSION},'name':{'type':'string','minLength':1,'maxLength':200},
        'description':{'type':'string','minLength':1,'maxLength':10000},'owner':{'type':'string','minLength':1},
        'source':{'type':'object','required':['type','license'],'properties':{'type':{'type':'string'},'license':{'type':'object'}}},
        'formats':{'type':'array','minItems':1,'uniqueItems':True,'items':{'enum':FORMATS}},
        'scope':{'type':'array','items':{'type':'string'}},'dependencies':{'type':'array','maxItems':30,'items':REFERENCE}}}
SPECIFIC = {
    'design-system':{'type':'object','required':['instructions','rules'],'properties':{
        'instructions':{'type':'string','minLength':1},'rules':{'type':'array','items':{'type':'object','required':['id','guidance','evaluation'],
            'properties':{'id':{'type':'string'},'guidance':{'type':'string'},'evaluation':{'enum':['MANUAL','MODEL_ADVICE','CHECKER_REQUIRED']}}}}}},
    'design-template':{'type':'object','required':['inputStructure','placeholders','mutableRegions','examples','builtInDesign','compatibility','overridePolicy'],
        'properties':{'inputStructure':{'type':'object','minProperties':1},'placeholders':{'type':'array'},'mutableRegions':{'type':'array'},
            'examples':{'type':'array'},'builtInDesign':{'type':'object'},'compatibility':{'type':'object'},'overridePolicy':{'type':'object'}}},
    'skill':{'type':'object','required':['adapter','instructions','inputSchema','outputSchema','execution','subworkflow'],
        'properties':{'adapter':{'enum':['instructions-only-v1','controlled-resource-v1']},'instructions':{'type':'string','minLength':1},
            'execution':{'type':'object','required':['runtime','tools'],'properties':{'runtime':{'enum':['uap-guidance/v1','uap-controlled-resources/v1']},'tools':{'type':'array','items':{'type':'string'},'maxItems':1}}},
            'subworkflow':{'type':'array','items':{'type':'object','required':['id','instructions','completionCriteria']}}}},
    'plugin-workflow':{'type':'object','required':['adapter','stages','permissions'],
        'properties':{'adapter':{'type':'string','minLength':1},'stages':{'type':'array'},'permissions':{'type':'array','items':{'type':'string'}}}},
    'knowledge':{'type':'object','required':['records','retrieval','authority'],
        'properties':{'retrieval':{'const':'lexical-fixed-records/v1'},'authority':{'type':'string','minLength':1},
            'records':{'type':'array','minItems':1,'maxItems':1200,'items':{'type':'object','required':['row','content'],
                'additionalProperties':False,'properties':{'row':{'type':'integer','minimum':1},'content':{'type':'object','minProperties':1,'additionalProperties':{'type':'string','maxLength':16000}}}}}}}
}

PROTECTED_OVERRIDES={'permissions','owner','source','dependencies','tools','execution','adapter','credentialRef','workflowRef','model','status','assetSchema'}
COMPATIBILITY={'type':'object','properties':{
    'formats':{'type':'array','items':{'enum':FORMATS}},
    'designSystems':{'type':'array','items':{'type':'object','required':['id','version'],'additionalProperties':False,'properties':{'id':{'type':'string'},'version':{'type':'string','pattern':'^[1-9][0-9]*$'}}}},
    'denyDesignSystems':{'type':'array','items':{'type':'string'}},'styleContract':{'type':'string'}}}

def validate_generic(kind, config):
    for schema in [COMMON, SPECIFIC[kind]]:
        errors=list(Draft202012Validator(schema).iter_errors(config))
        if errors:
            error=errors[0]
            raise MVPError('GENERIC_ASSET_INVALID',error.json_path+': '+error.message[:500],422)
    if kind=='skill':
        execution=config['execution']
        if config['adapter']=='instructions-only-v1' and (execution['runtime']!='uap-guidance/v1' or execution['tools']):raise MVPError('GENERIC_ASSET_INVALID','指引Skill不得声明执行工具',422)
        if config['adapter']=='controlled-resource-v1':
            from .controlled_resources import TOOLS
            if execution['runtime']!='uap-controlled-resources/v1' or len(execution['tools'])!=1 or execution['tools'][0] not in TOOLS:raise MVPError('GENERIC_ASSET_INVALID','受控Skill须绑定一个平台已声明的制作工具',422)
        for field in ['inputSchema','outputSchema']:
            try: Draft202012Validator.check_schema(config[field])
            except Exception: raise MVPError('GENERIC_ASSET_INVALID','Skill 输入输出须为有效 Schema',422) from None
    if kind=='design-template':
        errors=list(Draft202012Validator(COMPATIBILITY).iter_errors(config['compatibility']))
        if errors:raise MVPError('GENERIC_ASSET_INVALID','模板兼容范围格式不正确：'+errors[0].json_path,422)
        allowed=config['overridePolicy'].get('allowed',[])
        if not isinstance(allowed,list) or any(not isinstance(v,str) or v in PROTECTED_OVERRIDES for v in allowed):
            raise MVPError('TEMPLATE_OVERRIDE_INVALID','模板覆盖清单不得包含权限或运行配置',422)
    # A non-Web asset can be published for discovery and fixed binding. Its
    # media-specific executor must still be installed and separately accepted.
    return {'supported':True,'errors':[],'warnings':[],'networkCalled':False,
        'implementation':'uap-reusable-assets/v1','executionReadiness':readiness(kind,config)}

def readiness(kind, config):
    binding=config.get('execution',{}) if kind=='skill' else config.get('resourceBundle',{})
    if config.get('adapter')=='controlled-resource-v1' or binding.get('tool'):
        from .controlled_resources import runtime_status
        status=runtime_status();required=binding.get('tools',[binding.get('tool')]);installed=all(tool in status.get('tools',[]) for tool in required)
        return {'status':'INSTALLED' if installed else 'NOT_INSTALLED','executionMode':'uap-controlled-resources/v1','formats':config.get('formats',[]),'missingDependencies':[] if installed else ['controlled-resource-runtime'],'toolExecution':'NOT_RUN','checked':False}
    if config.get('assetSchema') != SCHEMA_VERSION:
        return {'status':'INSTALLED','executionMode':'platform-fixed-orchestration' if kind in {'skill','plugin-workflow'} else 'bound-input',
            'formats':['HTML'],'missingDependencies':[],'checked':False}
    if kind in {'skill','design-system'}:
        return {'status':'GUIDANCE_ONLY','executionMode':'instructions-only','formats':config['formats'],
            'missingDependencies':[],'toolExecution':'NOT_RUN','checked':False}
    if kind=='knowledge':
        return {'status':'INSTALLED','executionMode':'lexical-fixed-records/v1','formats':config['formats'],
            'missingDependencies':[],'retrievalExecuted':'NOT_RUN','checked':False}
    missing=sorted({'executor:'+fmt.lower() for fmt in config['formats']} | {'checker:'+fmt.lower() for fmt in config['formats']})
    return {'status':'NOT_INSTALLED','executionMode':'definition-and-binding-only','formats':config['formats'],
        'missingDependencies':missing,'checked':False}

def metadata(kind, config):
    classes={'design-system':'design-guidance','design-template':'template-input','skill':'functional-skill','plugin-workflow':'capability-package','knowledge':'knowledge-source'}
    template=None
    if kind=='design-template':
        if config.get('assetSchema')==SCHEMA_VERSION:template={k:config.get(k) for k in ['inputStructure','placeholders','mutableRegions','examples','builtInDesign','compatibility','overridePolicy']}
        else:template={'inputStructure':{'type':'static-html-css-js','parts':['body','css','script'],'layout':config.get('layout')},
            'placeholders':[],'mutableRegions':['business-content','synthetic-data'],'examples':{'type':'actual-preview','scope':'synthetic'},
            'builtInDesign':{'type':'bound-token-contract','tokenContract':config.get('tokenContract')},
            'compatibility':{'formats':['HTML'],'styleContract':config.get('tokenContract')},
            'overridePolicy':{'allowed':['density'],'conflicts':'reject','protected':['required-selectors','token-contract','output-schema']}}
    return {'assetClass':classes[kind],'assetSchema':config.get('assetSchema','uap-web-assets/v1'),
        'formats':config.get('formats',['HTML']),'owner':config.get('owner','platform'),
        'usage':config.get('scope',[]),'executionReadiness':readiness(kind,config),
        'templateContract':template,
        'packageComposition':{'assets':config.get('dependencies',[]),'workflow':{'adapter':config.get('adapter'),'stages':config.get('stages',[])},'permissions':config.get('permissions',[])} if kind=='plugin-workflow' else None,
        'knowledgeRecords':len(config.get('records',[])) if kind=='knowledge' else None,
        'evidenceStates':{'registered':True,'guidanceLoaded':'NOT_RUN','knowledgeRetrieved':'NOT_RUN','toolExecuted':'NOT_RUN','resultChecked':'NOT_RUN'}}


def validate_combination(assets,media=None,overrides=None):
    """Validate declared compatibility before any model call or artifact side effect."""
    systems=[a for a in assets if a['kind']=='design-system'];templates=[a for a in assets if a['kind']=='design-template']
    overrides=overrides or {}
    if overrides and not templates:raise MVPError('TEMPLATE_REQUIRED','模板覆盖须先绑定模板',422)
    for key in overrides:
        if key in PROTECTED_OVERRIDES:raise MVPError('TEMPLATE_OVERRIDE_FORBIDDEN','模板覆盖不能修改权限或执行配置：'+key,403)
    for asset in templates:
        config=asset['config'];compat=config.get('compatibility',{})
        if media and compat.get('formats') and media not in compat['formats']:
            raise MVPError('ASSET_MEDIA_INCOMPATIBLE','模板不支持指定作品格式：'+asset['id'],409)
        for system in systems:
            ref={'id':system['id'],'version':system['version']}
            if system['id'] in compat.get('denyDesignSystems',[]) or compat.get('designSystems') and ref not in compat['designSystems']:
                raise MVPError('TEMPLATE_DESIGN_INCOMPATIBLE',asset['id']+' 与 '+system['id']+'@'+system['version']+' 未声明兼容',409)
            if compat.get('styleContract') and compat['styleContract']!=system['config'].get('tokenContract'):
                raise MVPError('TEMPLATE_DESIGN_INCOMPATIBLE','模板与设计规范的样式契约不一致',409)
        if overrides and set(overrides)-set(config.get('overridePolicy',{}).get('allowed',[])):
            raise MVPError('TEMPLATE_OVERRIDE_FORBIDDEN','模板未允许这些覆盖项：'+','.join(sorted(set(overrides)-set(config.get('overridePolicy',{}).get('allowed',[])))),403)
    return {'compatible':True,'artifactFormat':media,'templateOverrides':overrides,'modelCallPerformed':False}


def product_model():
    return {'schemaVersion':'uap-resource-model/v1','objects':[
        {'type':'skill','label':'Skill','role':'作业方法与完成标准','registry':'existing-skill-assets'},
        {'type':'connector','label':'连接器','role':'外部系统、数据和工具接入','registry':'existing-connections-and-tools'},
        {'type':'ontology','label':'本体','role':'概念、关系与约束','registry':'existing-ontology-assets'},
        {'type':'knowledge','label':'知识库','role':'带来源的事实与资料','registry':'existing-knowledge-documents-and-versioned-reference-records'},
        {'type':'design-system','label':'设计规范','role':'任务绑定的视觉作业规则','registry':'reusable-assets'},
        {'type':'design-template','label':'通用模板','role':'可加工的原始输入，可选','registry':'reusable-assets'},
        {'type':'workflow','label':'工作流','role':'步骤、依赖、检查与交付','registry':'existing-workflows-and-installed-adapters'},
        {'type':'plugin-workflow','label':'能力包（插件）','role':'固定版本能力组成与可选工作流的封装','registry':'reusable-assets'}],
        'runtime':'Existing Agent/Harness, permissions, Run/Span and artifacts; no extra scheduler',
        'executionStates':['REGISTERED','PUBLISHED','BOUND','GUIDANCE_LOADED','KNOWLEDGE_RETRIEVED','TOOL_EXECUTED','RESULT_CHECKED'],
        'formatExecutionBoundary':'Asset registration or binding does not install a media-specific producer, renderer or checker'}

def schemas():
    return {'schemaVersion':SCHEMA_VERSION,'common':COMMON,'byKind':SPECIFIC,
        'formats':FORMATS,'reference':REFERENCE,'bindingRequest':BINDING_REQUEST,'templateCompatibility':COMPATIBILITY,'productModel':product_model(),
        'governance':'Existing immutable Store versions, caller grants, dependency graph and Run/Span/Event/artifacts',
        'executionBoundary':'Schema-valid and AVAILABLE never substitutes for media-specific execution or preview acceptance'}
