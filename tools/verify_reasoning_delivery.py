"""Checkpointed TEST_ONLY HTTP acceptance. Never writes to an existing business package."""
from __future__ import annotations
import argparse,hashlib,json,os,ssl,time,urllib.request,urllib.error,uuid
from pathlib import Path

PACKAGE='ontology-reasoning-acceptance'
BASE_IRI='urn:uap:'+PACKAGE+':'

def fixture():
    schema='''@prefix :<BASE>. @prefix owl:<http://www.w3.org/2002/07/owl#>. @prefix rdfs:<http://www.w3.org/2000/01/rdf-schema#>.
:Party a owl:Class; rdfs:label "客户". :Company a owl:Class; rdfs:subClassOf :Party; rdfs:label "企业客户".
:Device a owl:Class; owl:disjointWith :Party; rdfs:label "设备". :Loan a owl:Class; rdfs:label "贷款".
:related a owl:ObjectProperty,owl:TransitiveProperty; rdfs:label "关联".
:name a owl:DatatypeProperty; rdfs:label "名称". :amount a owl:DatatypeProperty; rdfs:label "金额".
'''.replace('BASE',BASE_IRI)
    contract=json.loads((Path(__file__).resolve().parents[1]/'platform/contracts/ReasoningRequest.schema.json').read_text(encoding='utf-8'))
    contract.pop('$id', None)
    contract['properties'].pop('snapshotId');contract['properties'].pop('clientRequestId')
    return {'id':PACKAGE,'version':'1.0.0','name':'TEST_ONLY 本体推理与依据验收','classification':'TEST_ONLY_SYNTHETIC','description':'独立技术联调；没有客户数据、业务审批或外部业务写入。','ontology':{'turtle':schema,'shapes':''},
      'objectTypes':[{'id':'Company','name':'企业客户','fields':[{'name':'name','label':'名称','type':'string','required':True},{'name':'amount','label':'金额','type':'integer'},{'name':'related','label':'关联企业','type':'string','refType':'Company'}]},{'id':'Device','name':'设备','fields':[{'name':'name','label':'名称','type':'string'}]}],
      'seedObjects':[{'type':'Company','id':'alice','values':{'name':'合成企业甲','amount':10,'related':'bob'}},{'type':'Company','id':'bob','values':{'name':'合成企业乙','related':'carol'}},{'type':'Company','id':'carol','values':{'name':'合成企业丙'}},{'type':'Device','id':'device','values':{'name':'合成设备'}}],
      'rules':[],
      'skills':[{'id':'check-ontology','name':'检查本体事实并查询依据','description':'通过实际语义引擎检查固定数据版本，不通过常识猜测结论。','instructions':'将 questionType、kind、subject、object 或组合条件传给 semantic.reason；保留实际 truth、computeStatus、explanation.status、runId 和工件摘要。UNKNOWN 不是 FALSE。','inputSchema':contract,'outputSchema':{'type':'object','required':['runId','status','snapshotId','result','artifact']},'toolIds':['semantic.reason']}],
      'agents':[{'id':'ontology-reviewer','name':'TEST_ONLY 本体核验员','instructions':'只使用 check-ontology Skill 获取实际结果。根据用户请求选择该 Skill，核对返回的原运行和证据。工具成功返回后结束，报告中文且引用 tool-1；不把未知当失败，不宣称真实客户或业务审批。','skillIds':['check-ontology'],'budget':{'maxSteps':4,'maxToolCalls':2,'maxTokens':60000,'timeoutSeconds':180}}],
      'actions':[],'workflows':[],'tests':[]}

class Client:
    def __init__(self,config=None,live=False):
        self.live=live
        if live:
            from verify_full_platform import api
            self.api=api
            self.base='https://124.221.210.78:9443/platform/api'
        else:
            self.config=json.loads(Path(config).read_text());self.base=self.config['baseUrl']
    def request(self,path,body=None):
        if self.live:return self.api(path,body)
        req=urllib.request.Request(self.base+path,data=json.dumps(body,ensure_ascii=False).encode() if body is not None else None,headers={'Authorization':'Bearer '+self.config['token'],'Content-Type':'application/json'})
        try:
            with urllib.request.urlopen(req,timeout=100) as response:return json.load(response)
        except urllib.error.HTTPError as error:raise RuntimeError('HTTP '+str(error.code)+' '+path+' '+error.read().decode()[:1600]) from None
    def download(self,path):
        if self.live:
            from verify_full_platform import PRIVATE,opener
            token=json.loads((PRIVATE/'browser-session.json').read_text())['access_token']
            request=urllib.request.Request(self.base+path,headers={'Authorization':'Bearer '+token})
            with opener.open(request,timeout=30) as response:return response.read()
        request=urllib.request.Request(self.base+path,headers={'Authorization':'Bearer '+self.config['token']})
        with urllib.request.urlopen(request,timeout=30) as response:return response.read()

def main():
    parser=argparse.ArgumentParser();parser.add_argument('--config');parser.add_argument('--live',action='store_true');parser.add_argument('--real-model',action='store_true');parser.add_argument('--output',type=Path,required=True);args=parser.parse_args()
    client=Client(args.config,args.live);output=args.output;output.mkdir(parents=True,exist_ok=True)
    def save(name,value):
        (output/name).write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8');return value
    def checkpoint(name,fn):
        path=output/name
        if path.exists():return json.loads(path.read_text())
        return save(name,fn())
    identity=client.request('/me');save('identity.json',{k:identity[k] for k in ['subject','tenantId','roles']})
    package=fixture();save('test-only-package.json',package)
    records=client.request('/packages');existing=next((p for p in records if p['id']==PACKAGE and p['version']=='1.0.0'),None)
    if existing is None:existing=checkpoint('import.json',lambda:client.request('/packages',package))
    path='/packages/'+PACKAGE+'/versions/1.0.0'
    if existing.get('status')!='PUBLISHED':checkpoint('publish.json',lambda:client.request(path+'/publish',{}))
    checkpoint('seed.json',lambda:client.request(path+'/seed',{}))
    snapshot=checkpoint('snapshot.json',lambda:client.request('/snapshots',{'packageId':PACKAGE,'version':'1.0.0'}))
    assert snapshot['status']=='READY',json.dumps(snapshot,ensure_ascii=False)
    sid=snapshot['id'];save('vocabulary.json',client.request('/semantic/reasoning/vocabulary?snapshotId='+sid))
    query={'questionType':'entails','kind':'type','subject':BASE_IRI+'Company/alice','object':BASE_IRI+'Party'}
    cases=[('inherited_type',query,'TRUE'),('logical_negative',{**query,'subject':BASE_IRI+'Device/device'},'FALSE'),('unknown',{**query,'object':BASE_IRI+'Loan'},'UNKNOWN'),('transitive_relation',{'questionType':'entails','kind':'objectProperty','subject':BASE_IRI+'Company/alice','predicate':BASE_IRI+'related','object':BASE_IRI+'Company/carol'},'TRUE'),('data_property',{'questionType':'entails','kind':'dataProperty','subject':BASE_IRI+'Company/alice','predicate':BASE_IRI+'amount','literal':{'value':'10','datatype':'http://www.w3.org/2001/XMLSchema#integer'}},'TRUE'),('complex_expression',{'questionType':'entails','kind':'type','subject':BASE_IRI+'Company/alice','expressionText':'<'+BASE_IRI+'Party> and (<'+BASE_IRI+'related> some <'+BASE_IRI+'Company>)'},'TRUE'),('unsatisfiable',{'questionType':'satisfiable','classExpression':{'op':'and','operands':[{'op':'class','iri':BASE_IRI+'Party'},{'op':'class','iri':BASE_IRI+'Device'}]}},None),('hierarchy',{'questionType':'classify'},None),('consistency',{'questionType':'consistency'},None)]
    results=[]
    for name,body,truth in cases:
        request={**body,'snapshotId':sid,'clientRequestId':('live' if args.live else 'candidate')+'-'+name+'-20261109'}
        value=checkpoint(name+'.json',lambda:client.request('/semantic/reasoning',request));result=value['result'];assert value['status']=='COMPLETED',value
        if truth is not None:assert result['truth']==truth,value
        if name=='unsatisfiable':assert result['satisfiable'] is False
        if name=='inherited_type':assert result['explanation']['status']=='AVAILABLE' and result['explanation']['sourceCoverage']=='PINNED_DOCUMENTS'
        artifact=value['artifact'];raw=client.download(artifact['downloadPath']);assert len(raw)==artifact['bytes'] and hashlib.sha256(raw).hexdigest()==artifact['sha256'];(output/(name+'-evidence.json')).write_bytes(raw)
        original=client.request('/semantic/reasoning/runs/'+value['runId']);assert original['runId']==value['runId'] and original['artifact']==artifact
        repeated=client.request('/semantic/reasoning',request);assert repeated['runId']==value['runId'] and repeated['artifact']==artifact
        results.append({'case':name,'runId':value['runId'],'status':value['status'],'truth':result.get('truth'),'explanationStatus':result.get('explanation',{}).get('status'),'sha256':artifact['sha256'],'bytes':artifact['bytes'],'downloadVerified':True,'originalRunReused':True})
    save('history.json',client.request('/semantic/reasoning/runs?snapshotId='+sid))
    # Actual legacy endpoints remain executable on the same pinned snapshot.
    old=client.request('/semantic/entails',{'snapshotId':sid,'kind':'type','subject':BASE_IRI+'Company/alice','object':BASE_IRI+'Party'});assert old['truth']=='TRUE';save('legacy-entails.json',old)
    old=client.request('/semantic/query',{'snapshotId':sid,'mode':'materialized','query':'ASK { <'+BASE_IRI+'Company/alice> a <'+BASE_IRI+'Party> }'});assert old['rows'][0]['ask'] is True;save('legacy-query.json',old)
    if args.real_model:
        assert args.live,'Real-model acceptance uses the platform-managed configuration after deployment'
        environment=client.request('/environment-binding');eid=environment['environmentId'];deployments=client.request('/environments/'+eid+'/deployments')
        deployed=next((d for d in deployments if d.get('package_id')==PACKAGE),None)
        if not deployed:checkpoint('test-only-environment-binding.json',lambda:client.request('/environments/'+eid+'/deploy',{'packageId':PACKAGE,'version':'1.0.0','expectedRevision':0}))
        prompt='TEST_ONLY ontology reasoning acceptance 20261109. 对合成企业甲执行一次 check-ontology：questionType=entails，kind=type，subject='+BASE_IRI+'Company/alice，object='+BASE_IRI+'Party。不要只阅读源对象自行回答。必须调用 Skill 获取真实语义结果；收到工具结果后结束。仅引用工具返回的结论和证据，不宣称业务审批，不罗列编号中的数字。'
        planned=output/'model-agent-planned.json';resultfile=output/'model-agent-initial.json'
        if resultfile.exists():agent=json.loads(resultfile.read_text())
        elif planned.exists():
            runs=client.request('/runs');matches=[r for r in runs if r.get('packageId')==PACKAGE and r.get('prompt')==prompt]
            if len(matches)!=1:raise RuntimeError('Original Agent outcome unknown; do not submit another model execution')
            agent=client.request('/runs/'+matches[0]['id']);save('model-agent-initial.json',agent)
        else:
            save(planned.name,{'prompt':prompt,'snapshotId':sid,'noAutomaticReplay':True})
            agent=client.request('/runs',{'packageId':PACKAGE,'version':'1.0.0','snapshotId':sid,'agentId':'ontology-reviewer','mode':'model','prompt':prompt});save(resultfile.name,agent)
        for _ in range(90):
            if agent['status'] not in ['RUNNING','CREATED','QUEUED']:break
            time.sleep(2);agent=client.request('/runs/'+agent['id'])
        save('model-agent-final.json',agent);assert agent['status']=='COMPLETED',agent
        execution=client.request('/artifacts/'+agent['artifactId']+'/evidence');save('model-agent-execution-evidence.json',execution)
        tools=execution.get('toolExecution',[]);reasoning=[r for r in tools if r.get('capabilityId')=='semantic.reason'];assert reasoning,'No actual reasoning tool executed'
        save('model-agent-tools.json',reasoning)
        child=reasoning[0]['result'];raw=client.download(child['artifact']['downloadPath']);assert hashlib.sha256(raw).hexdigest()==child['artifact']['sha256'] and len(raw)==child['artifact']['bytes'];(output/'model-agent-reasoning-evidence.json').write_bytes(raw)
    evidence={'status':'PASS','classification':'REAL_HTTP_AND_REAL_REASONER_ON_TEST_ONLY_SYNTHETIC_DATA','baseUrl':client.base,'packageId':PACKAGE,'version':'1.0.0','snapshotId':sid,'cases':results,'legacyCompatibility':'PASS','realModelRequested':args.real_model,'formalBusinessAcceptance':False}
    save('ACCEPTANCE.json',evidence);print(json.dumps(evidence,ensure_ascii=False))

if __name__=='__main__':main()
