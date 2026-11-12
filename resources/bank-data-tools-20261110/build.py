"""Build local UAP HTTP tool definitions from the exact active bank OpenAPI.

Writes only this newly claimed resource directory. Never registers connections,
reads credentials, changes a service, or contacts a customer endpoint.
"""
from __future__ import annotations
from copy import deepcopy
from datetime import datetime, timezone
from pathlib import Path
import argparse
import hashlib
import json
import urllib.request

ROOT = Path(__file__).resolve().parent
PROJECT = ROOT.parents[1]
DOC = PROJECT.parents[1]/'demo/澄川银行/Chengchuan-Banking-Agent/docs/BANK-DATA-SERVICE.md'
BASE = 'http://127.0.0.1:5215/api/data/v1'
VERSION = '1.0.0'
DIALECT = 'https://json-schema.org/draft/2020-12/schema'
ENTITIES = [
    ('customer','customers','客户资料','customers:read'),
    ('account','accounts','账户事实','accounts:read'),
    ('product','products','产品目录','products:read'),
    ('holding','holdings','持仓事实','holdings:read'),
    ('loan','loans','借款事实','loans:read'),
    ('risk_assessment','risk-assessments','风险测评','risk:read'),
    ('label','labels','客户标签','labels:read'),
    ('event','events','业务事件','events:read'),
    ('relationship','relationships','事实关系','relationships:read'),
    ('transaction','transactions','交易事实','transactions:read'),
    ('qualification','qualifications','资格核验事实','checks:read'),
    ('quote','quotes','报价事实','checks:read'),
    ('calendar','calendars','交易日历','checks:read'),
]
ERRORS = {
    '400': {'meaning':'参数不合法','retry':'correct_input'},
    '401': {'meaning':'令牌无效、过期或已撤回','retry':'reauthenticate_server_side_no_blind_retry'},
    '403': {'meaning':'应用、客户或字段没有授权','retry':'do_not_retry_or_use_cached_body'},
    '404': {'meaning':'对象不存在、已删除或无法按当前授权读取','retry':'do_not_invent_facts'},
    '409': {'meaning':'数据版本冲突','retry':'discard_mixed_pages_then_restart_explicitly'},
    '422': {'meaning':'契约不满足或快照超出单域限制','retry':'inspect_source_reason_and_use_version_pinned_pages'},
    '429': {'meaning':'请求受限','retry':'surface_error_no_automatic_retry_in_generic_adapter'},
    '503': {'meaning':'服务或所需来源未就绪','retry':'report_unavailable_no_stale_success'},
}

def write(name, data):
    (ROOT/name).write_text(json.dumps(data, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')

def bundled(schema, components):
    """Bundle reachable OpenAPI refs; embedded platform schemas cannot use $id."""
    definitions, visiting = {}, set()
    def visit(value):
        if isinstance(value,list):return [visit(x) for x in value]
        if not isinstance(value,dict):return value
        result = {}
        for key,item in value.items():
            if key == '$id':raise ValueError('Embedded schema cannot change its reference base')
            if key == '$ref':
                if not item.startswith('#/components/schemas/'):raise ValueError('Only pinned local component refs are accepted')
                name=item.removeprefix('#/components/schemas/')
                if name not in components:raise ValueError('Missing OpenAPI component: '+name)
                result[key]='#/$defs/'+name
                if name not in visiting:
                    visiting.add(name);component=deepcopy(components[name])
                    if name.endswith('Entity') and name[:-6] in {x[0] for x in ENTITIES}:
                        component['properties']['meta']['properties']['entity_type']={'const':name[:-6]}
                    definitions[name]=visit(component)
            else:result[key]=visit(item)
        return result
    result=visit(deepcopy(schema));result['$schema']=DIALECT
    if definitions:result['$defs']=definitions
    return result

def generate(document):
    if document['info']['version'] != VERSION:
        raise ValueError('Active source version changed; preserve this package and create a new version')
    components=document['components']['schemas'];tools=[];connections=[]
    def add(identifier,name,path,method,scope,customer_required=False):
        operation=document['paths'][path][method.lower()]
        if method == 'GET':
            props={p['name']:deepcopy(p['schema']) for p in operation.get('parameters',[]) if p['in']=='query'}
            schema={'type':'object','additionalProperties':False,'properties':props,'required':['customer_id'] if customer_required else []}
            for key,value in props.items():
                if value.get('type')=='string':value['minLength']=1
            if 'cursor' in props:schema['dependentRequired']={'cursor':['expected_revision']}
        else:schema=deepcopy(operation['requestBody']['content']['application/json']['schema'])
        if path=='/query':schema['properties']['ids'].update(minItems=1,uniqueItems=True)
        if path=='/snapshot':schema['properties']['entity_types'].update(minItems=1,uniqueItems=True)
        incoming=bundled(schema,components)
        response=deepcopy(operation['responses']['200']['content']['application/json']['schema'])
        transformations=['Constrain entity envelope meta.entity_type to its declared resource; raw values unchanged']
        if path=='/query':
            # The source union permits id-only projections to satisfy many branches.
            # Discriminate by actual entity_type without modifying or filling values.
            response['properties']['data']['items']={'oneOf':[
                {'allOf':[{'$ref':'#/components/schemas/'+entity+'Entity'},
                  {'properties':{'meta':{'properties':{'entity_type':{'const':entity}}}}}]}
                for entity,_,_,_ in ENTITIES]}
            transformations.append('Response union discriminated by meta.entity_type; raw payload unchanged')
        outgoing=bundled(response,components)
        connection_id='bank-data-'+identifier.removeprefix('bank.').replace('.','-').replace('_','-')
        operation_id=operation.get('operationId') or 'bank_'+identifier.removeprefix('bank.').replace('.','_')
        config={'url':BASE+path,'method':method,'allowedHosts':['127.0.0.1'],'effect':'read',
            'approvalPolicy':'none','version':VERSION,'timeoutSeconds':15,
            'inputSchema':incoming,'outputSchema':outgoing,'requestFields':list(incoming.get('properties',{})),
            'secretHeaders':{'Authorization':'UAP_BANK_DATA_AUTHORIZATION'},
            'sourceMode':'unknown','provider':'bank-data-service','dataVersion':'bank-data/v1'}
        if not config['requestFields']:raise ValueError('No-argument endpoints require a different projection contract')
        if method=='POST':config['operationSpec']={'method':'POST','effect':'read','operationId':operation_id,'administratorVerified':True}
        tools.append({'id':identifier,'name':name,'version':VERSION,'adapter':'http','effect':'read',
            'description':name+'；返回源实例事实及原始元信息，不执行推荐排序或生成产品卡片。',
            'sourcePath':path,'method':method,'sourceOperationId':operation.get('operationId'),
            'localOperationId':operation_id,'bankScopes':scope if isinstance(scope,list) else [scope],
            'customerContext':'SERVER_BOUND_CUSTOMER_AND_BANK_AUTHORIZATION_REQUIRED' if customer_required or path in ['/query','/snapshot','/checks','/changes'] else 'PUBLIC_DOMAIN_WITH_APP_SCOPE',
            'inputSchema':incoming,'outputSchema':outgoing,'connectionId':connection_id,
            'schemaTransformations':transformations,'runtimeStatus':'NOT_REGISTERED_NOT_BANK_AUTHENTICATED'})
        connections.append({'id':connection_id,'name':name,'adapter':'http','scope':'personal','config':config})
    for entity,path,label,scope in ENTITIES:
        add('bank.'+entity+'.list','读取'+label,'/'+path,'GET',scope,entity not in ['product','calendar'])
    add('bank.entities.batch','按稳定编号批量读取','/query','POST',['entityScope(entity_type)','current_customer_and_field_grants'])
    add('bank.snapshot.read','读取跨域一致快照','/snapshot','POST',['entityScope(each entity_type)','current_customer_and_field_grants'],True)
    add('bank.facts.check','核验本笔业务事实','/checks','POST','checks:read',True)
    add('bank.changes.list','读取授权数据变更','/changes','GET','changes:read')
    return tools,connections

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--capture',action='store_true');args=parser.parse_args()
    source=ROOT/'sources/openapi-bank-data-1.0.0.json'
    if args.capture:
        if source.exists():raise ValueError('Pinned source already captured; never overwrite it')
        with urllib.request.urlopen(BASE+'/openapi.json',timeout=5) as response:raw=response.read()
        d=json.loads(raw)
        if d['info']['version']!=VERSION:raise ValueError('Expected active bank 1.0.0')
        source.write_bytes(raw)
    d=json.loads(source.read_text(encoding='utf-8'));tools,connections=generate(d)
    write('tool-definitions.json',{'protocolVersion':'uap.bank-data-tools/1','id':'bank-data-read-tools',
        'version':VERSION,'status':'LOCAL_DEFINED_NOT_REGISTERED','sourceApiVersion':d['info']['version'],
        'ontologyBinding':'PENDING_USER_PACKAGE','errors':ERRORS,'tools':tools})
    write('connection-templates.json',{'status':'LOCAL_TEMPLATES_ONLY','authentication':'Server injected full Authorization header; no credential value included',
        'readPostReview':'operationSpec records local contract classification. Only an actual authorized ADMIN save registers it in Core.',
        'connections':connections})
    write('binding-template.json',{'status':'MERGE_FRAGMENT_NOT_A_COMPLETE_DOMAIN_PACKAGE',
        'connectionRevisionNotice':'1 applies only to a newly created connection; replace with the actual registered revision before publication',
        'capabilityBindings':[{'id':t['id'],'connectionId':t['connectionId'],'connectionRevision':1,'effect':'read'} for t in tools],
        'availableSkillToolIds':[t['id'] for t in tools],
        'skillOutputNotice':'These are tool facts. The future recommendation Skill returns only the ordered product index array.'})
    future=['registered-products','product-shares','product-terms','product-documents','sales-channels',
        'loan-policies','product-identity-mappings','risk-scheme-mappings','label-definitions','organizations',
        'holding-lots','properties','collaterals','guarantees','loan-application-evidence','housing-exceptions',
        'limit-checks','liquidity-quotes','check-definitions','access-context','coverage']
    write('future-tools-1.1.json',{'status':'WAIT_ACTIVE_1.1_OPENAPI_NOT_REGISTERED','resources':[{'path':'/'+x,'reason':'Documented 1.1 extension; absent from captured active 1.0.0 OpenAPI','enabled':False} for x in future],
        'checksExtension':'channel/stage/purchase_stage/product_share_id and other 1.1 fields are not inserted into 1.0.0 input schemas'})
    inputs=[(str(source.relative_to(ROOT)),source), (str(DOC),DOC),
        (str(PROJECT/'platform/contracts/CapabilitySpec.schema.json'),PROJECT/'platform/contracts/CapabilitySpec.schema.json')]
    write('source-manifest.json',{'mode':'Transform/Create tool contracts','recordedAt':datetime.now(timezone.utc).isoformat(),
        'inputs':[{'path':name,'bytes':p.stat().st_size,'sha256':hashlib.sha256(p.read_bytes()).hexdigest()} for name,p in inputs],
        'sourceEndpoint':BASE+'/openapi.json','activeVersionAtCapture':VERSION,
        'notPerformed':['No credentials captured','No application or platform registration','No bank service restart or data mutation']})
    print(json.dumps({'status':'DEFINED','tools':len(tools),'connections':len(connections),'futureResources':len(future),'registered':False}))

if __name__=='__main__':main()
