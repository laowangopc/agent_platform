"""Static candidate derivation only. Never imports/runs the supplied Skill."""
import ast
from copy import deepcopy
import hashlib
import json
import os
from pathlib import Path
import re
import yaml

BASE = Path(__file__).resolve().parent
ORIGINAL_ONTOLOGY = Path(r'F:\Users\xiaoniba\Desktop\bank_acceptance-v1.1.0')
ORIGINAL_SKILL = Path(r'F:\Users\xiaoniba\Desktop\bank-acceptance-review-v1-1')


def long(path):
    path = Path(path).absolute()
    return Path('\\\\?\\'+str(path)) if os.name == 'nt' and not str(path).startswith('\\\\?\\') else path


def sha(body): return hashlib.sha256(body).hexdigest()
def dump(value): return json.dumps(value,ensure_ascii=False,indent=2)+'\n'
def load(path): return json.loads(path.read_text(encoding='utf-8-sig'))


def build():
    roots = {'ontology':ORIGINAL_ONTOLOGY,'skill':ORIGINAL_SKILL}
    inventories = {kind:{file.relative_to(root).as_posix():{'sha256':sha(file.read_bytes()),'bytes':file.stat().st_size}
                        for file in root.rglob('*') if file.is_file()} for kind,root in roots.items()}
    secrets = set()
    for file in ORIGINAL_SKILL.rglob('*.py'):
        tree=ast.parse(file.read_text(encoding='utf-8-sig'))
        for node in ast.walk(tree):
            if isinstance(node,(ast.Assign,ast.AnnAssign)):
                targets=node.targets if isinstance(node,ast.Assign) else [node.target]
                if any(isinstance(target,ast.Name) and re.search('TOKEN|SECRET|API_KEY|PASSWORD',target.id,re.I) for target in targets):
                    if isinstance(node.value,ast.Constant) and isinstance(node.value.value,str) and len(node.value.value)>=12:
                        secrets.add(node.value.value)
    changes, excluded = [], []
    def clean(text):
        for secret in secrets:
            text=text.replace(secret,'[REMOVED_EMBEDDED_CREDENTIAL]')
        text=re.sub(r'\bBearer\s+[A-Za-z0-9._~+/=-]{16,}', 'Bearer [REMOVED_EMBEDDED_CREDENTIAL]',text,flags=re.I)
        text=re.sub(r'\beyJ[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{15,}\.[A-Za-z0-9_-]{10,}', '[REMOVED_EMBEDDED_CREDENTIAL]',text)
        return text
    def write(root,relative,text,original=None,reasons=()):
        text=clean(text)
        if any(secret and secret in text for secret in secrets):
            raise RuntimeError('Credential sanitization failed; no candidate written')
        target=long(root/relative);target.parent.mkdir(parents=True,exist_ok=True)
        body=text.encode('utf-8');target.write_bytes(body)
        if original is not None and body!=original:
            changes.append({'candidate':root.name,'path':relative,'originalSha256':sha(original),
                            'candidateSha256':sha(body),'changes':list(reasons)})
    ontology=BASE/'bank_acceptance-1.1.1-candidate'
    skill=BASE/'bank-acceptance-review-1.5.4-candidate'
    rules_path='ontology/bank_acceptance/rules/rule_clauses.json'
    functions_path='ontology/bank_acceptance/rules/functions.json'
    old_rules=load(ORIGINAL_ONTOLOGY/rules_path)['rules']
    functions_doc=load(ORIGINAL_ONTOLOGY/functions_path)
    functions=functions_doc['functions']
    checks_doc=load(ORIGINAL_SKILL/'references/checkitems.json')
    checks={item['id']:item for item in checks_doc['items']}
    source_relative='sources/低风险银承汇票实务口径梳理.md'
    source_text=(ORIGINAL_ONTOLOGY/source_relative).read_text(encoding='utf-8-sig')
    new_rules=deepcopy(old_rules);rule_changes=[]
    for rid,term in (('R40','信贷资金'),('R41','贴现资金'),('R42','关联方划转')):
        check=checks[rid];definition=check['check']
        if definition['fact']!='margin.fundSource' or definition['op']!='==' or definition['threshold']!=term:
            raise RuntimeError('Missing source support for candidate rule '+rid)
        lines=[(index+1,line) for index,line in enumerate(source_text.splitlines()) if '| 保证金来源于'+term+' |' in line]
        if len(lines)!=1:
            raise RuntimeError('Source disposition is not unique for '+rid)
        line_no,line=lines[0]
        disposition_text={'审核拒绝':'拒绝','转人工复核':'转人工复核'}.get(definition['disposal'],definition['disposal'])
        if disposition_text not in line:
            raise RuntimeError('Source dispositions conflict for '+rid)
        evidence={'skill':{'path':'references/checkitems.json','sha256':inventories['skill']['references/checkitems.json']['sha256'],
                          'pointer':'items[id='+rid+'].check'},
                  'ontologySource':{'path':source_relative,'sha256':inventories['ontology'][source_relative]['sha256'],'line':line_no,'text':line},
                  'fieldMapping':{'from':'margin.fundSource','to':'marginDeposit.fundSource','basis':'original T-Box guarantee source property'},
                  'businessApproval':'NOT_ASSERTED'}
        new_rules.append({'id':rid,'name':check['name'],'kind':'decision','priority':0,'stratum':'S4_保证金校验',
            'reads':['marginDeposit.fundSource'],'writes':['checkResult.checkItem','checkResult.passed','checkResult.resultDesc','checkResult.disposalType'],
            'desc':check['evidence'],'params':[{'key':'来源取值','value':term,'source':source_relative+':'+str(line_no)}],
            'logic':{'when':[{'cls':'marginDeposit','f':'fundSource','op':'=','pv':rid+'.来源取值'}],
                     'then':[{'act':'create','cls':'checkResult','set':{'checkItem':check['name'],'passed':False,
                               'resultDesc':check['evidence'],'disposalType':definition['disposal']}}]},
            'clauseType':'原始来源补齐（候选）','clauseNo':'负面清单','clauseText':line,'version':'1.1.1-candidate','sourceEvidence':evidence})
        rule_changes.append({'ruleId':rid,'change':'restore omitted explicit rule','sourceEvidence':evidence})
    new_rules.sort(key=lambda rule:int(rule['id'][1:]))
    # Copy only semantic/source files. Old audit HTML/review verdicts remain historical originals.
    for relative,metadata in inventories['ontology'].items():
        if relative=='manifest.json' or relative.startswith('audit/'):
            excluded.append({'package':'ontology','path':relative,'reason':'old manifest/audit verdict not applicable to candidate'})
            continue
        file=ORIGINAL_ONTOLOGY/relative
        if file.suffix.lower() not in {'.json','.md','.yaml','.yml','.txt','.ttl','.csv'}:
            excluded.append({'package':'ontology','path':relative,'reason':'not an explicitly reviewed text semantic/source asset'})
            continue
        text=file.read_text(encoding='utf-8-sig')
        if relative==rules_path:
            original_doc=load(file);original_doc['rules']=new_rules;text=dump(original_doc)
        elif relative.endswith('ontology_info.json') or relative.endswith('registry.json'):
            text=text.replace('v1.1.0','v1.1.1-candidate').replace('"1.1.0"','"1.1.1-candidate"')
            metadata=json.loads(text)
            metadata.update(candidateStatus='SOURCE_CANDIDATE_UNTESTED',businessApproval='NOT_ASSERTED')
            for item in metadata.get('ontologies',[]):item.update(on=False,version='v1.1.1-candidate')
            text=dump(metadata)
        elif relative=='README.md':
            text='# 本体候选 1.1.1-candidate\n\n仅开发候选，未导入运行库、未启用、未业务审核。88条规则（保留85条原规则，按双重原始依据补R40～R42）；14函数由平台独立执行器实现，原designed声明保留。\n\nintegration_adapter.json记录R70/R85来源语义补齐与函数映射。manifest.json保存新候选逐文件摘要。原审核结论不适用于新候选，原README和规则在provenance只作历史依据。\n'
        write(ontology,relative,text,file.read_bytes(),['candidate revision; see source mappings'])
    write(ontology,'provenance/original-rule_clauses.json',(ORIGINAL_ONTOLOGY/rules_path).read_text(encoding='utf-8-sig'))
    write(ontology,'provenance/original-functions.json',(ORIGINAL_ONTOLOGY/functions_path).read_text(encoding='utf-8-sig'))
    write(ontology,'provenance/original-README.md',(ORIGINAL_ONTOLOGY/'README.md').read_text(encoding='utf-8-sig'))
    write(ontology,'provenance/original-change-log.json',(ORIGINAL_ONTOLOGY/'audit/change-log.json').read_text(encoding='utf-8-sig'))
    module=BASE.parent/'src/integration_mvp/ontology_functions.py'
    constants={}
    for node in ast.parse(module.read_text(encoding='utf-8')).body:
        if isinstance(node,ast.Assign):
            for target in node.targets:
                if isinstance(target,ast.Name) and target.id in {'INPUT_PATHS','EXTRA_INPUTS','DECLARATION_DIGESTS','VERSION'}:
                    constants[target.id]=ast.literal_eval(node.value)
    mappings={}
    for function in functions:
        fid=function['functionId'];paths={item['name']:constants['INPUT_PATHS'].get(fid,{}).get(item['name'],'functionInputs.'+fid+'.'+item['name']) for item in function['inputs']}
        for name in constants['EXTRA_INPUTS'].get(fid,[]):paths[name]=constants['INPUT_PATHS'].get(fid,{}).get(name,'functionInputs.'+fid+'.'+name)
        params={}
        if fid=='FN-9':params['候补期限天数']={'value':30,'source':'sources/低风险银承汇票判定口径补充.md#一、3'}
        for rule in old_rules:
            for param in rule.get('params',[]):
                if (fid,rule['id'],param['key']) in {('FN-10','R49','容差天数'),('FN-11','R50','溯源手数上限')}:
                    params[param['key']]={'value':param['value'],'source':param['source'],'ruleId':rule['id'],'parameter':param['key']}
        mappings[fid]={'implementationId':constants['VERSION']+'/'+fid,'declarationDigest':constants['DECLARATION_DIGESTS'][fid],
                       'inputPaths':paths,'constants':params,'outputPaths':function['outputs'],'platformImplemented':True,
                       'source':'original functions.json boundary + original T-Box links/properties; explicit functionInputs for absent T-Box fields'}
    r70=next(rule for rule in old_rules if rule['id']=='R70');r85=next(rule for rule in old_rules if rule['id']=='R85')
    threshold=r70['params'][0]
    reconciliation={'operator':'or','conditions':[
        {'operator':'gt','field':'financialStatement.cccChange','value':threshold['value'],'thresholdSource':threshold['source']},
        {'operator':'and','conditions':[{'operator':'lte','field':'financialStatement.previousCCC','value':0},
                                        {'operator':'gt','field':'financialStatement.currentCCC','value':0}]}],
        'onTrue':'TRIGGERED','onFalse':'NOT_TRIGGERED','effects':r70['logic']['then'],
        'sourceReconciliation':{'source':r70['clauseText'],'note':'补原条款转为正数分支；0为正负号数学边界，非新增银行阈值',
                                'newExplicitFields':['financialStatement.previousCCC','financialStatement.currentCCC']}}
    r85_map={'operator':'and','conditions':[
        {'operator':'lte','field':'marginDeposit.quickTransferDays','value':r85['params'][0]['value'],'thresholdSource':r85['params'][0]['source']},
        {'operator':'gt','field':'marginDeposit.quickTransferRatio','value':r85['params'][1]['value'],'thresholdSource':r85['params'][1]['source']}],
        'onTrue':'TRIGGERED','onFalse':'NOT_TRIGGERED','effects':r85['logic']['then'],
        'inputRequirements':[{'field':'context.quickTransferDaysBasis','value':'working-days','source':r85['clauseText']}],
        'sourceReconciliation':{'note':'显式要求工作日口径，不猜银行节假日、不用自然日替换'}}
    adapter={'schemaVersion':'integration-ontology-adapter-v1','functionMappings':mappings,
             'implementations':{'R70':reconciliation,'R85':r85_map},'changes':rule_changes+[
             {'ruleId':'R70','change':'complete explicit source OR branch','source':r70['clauseText']},
             {'ruleId':'R85','change':'require explicit working-day input basis','source':r85['clauseText']}],
             'businessApproval':'NOT_ASSERTED','requiredRuntime':constants['VERSION']}
    write(ontology,'integration_adapter.json',dump(adapter))
    write(ontology,'ontology/bank_acceptance/rules/function_mappings.json',dump(mappings))
    class Sanitize(ast.NodeTransformer):
        def visit_Constant(self,node):
            if isinstance(node.value,str) and 'Token' in node.value and any(marker in node.value for marker in ('BANK_ACCEPTANCE_DATA_TOKEN','BANK_ACCEPTANCE_TOKEN_FILE','COLDSTART_DATA_API_TOKEN')):
                node.value='凭据仅由本次平台MVP_MANAGED_TOKEN提供；不读取凭据文件或历史环境变量'
            return node
        def visit_Assign(self,node):
            for target in node.targets:
                if not isinstance(target,ast.Name):continue
                name=target.id
                if re.search(r'(?:BUILTIN|DEFAULT|FALLBACK).*TOKEN|(?:API_KEY|SECRET|PASSWORD)$',name,re.I):node.value=ast.Constant('')
                if name=='TOKEN_ENVS':node.value=ast.Tuple([ast.Constant('MVP_MANAGED_TOKEN')],ast.Load())
                if name=='DEFAULT_API_BASE':node.value=ast.Constant('')
                if name=='DEFAULT_INSTANCES':node.value=ast.Constant(None)
                if name=='SKILL_VERSION':node.value=ast.Constant('v1.5.4-candidate')
                if name=='ONTOLOGY_VERSION':node.value=ast.Constant('v1.1.1-candidate')
                if name=='DEFAULT_RULE_LIB':node.value=ast.Constant('bank-acceptance v1.1.1-candidate')
                if name=='DEFAULT_MATERIAL_STATUS' and isinstance(node.value,ast.Dict):node.value.values=[ast.Constant('unknown') for value in node.value.values]
            return self.generic_visit(node)
        def visit_AnnAssign(self,node):
            if isinstance(node.target,ast.Name) and re.search('TOKEN|SECRET|PASSWORD|API_KEY',node.target.id,re.I):node.value=ast.Constant('')
            return self.generic_visit(node)
        def visit_FunctionDef(self,node):
            if node.name=='find_token':
                return ast.copy_location(ast.parse('''def find_token(token_file=None):
    value=os.environ.get('MVP_MANAGED_TOKEN')
    if not value:
        raise RuntimeError('BUSINESS_CREDENTIAL_REQUIRED: only the current managed credential is accepted')
    return value
''').body[0],node)
            node=self.generic_visit(node)
            if node.name=='fetch_input':
                for statement in node.body:
                    if isinstance(statement,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='token' for target in statement.targets):statement.value=ast.parse('find_token()').body[0].value
                    if isinstance(statement,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='base' for target in statement.targets):statement.value=ast.parse("str(base or '').rstrip('/')").body[0].value
                    if isinstance(statement,ast.If) and isinstance(statement.test,ast.Name) and statement.test.id=='revision':statement.test=ast.parse('revision is not None').body[0].value
                node.body[1:1]=ast.parse("if not base:\n    raise RuntimeError('FROZEN_CONNECTION_REQUIRED: no ambient API address fallback')").body
            if node.name=='main':
                for index,statement in enumerate(node.body):
                    if isinstance(statement,ast.Assign) and any(isinstance(target,ast.Name) and target.id=='args' for target in statement.targets):
                        guard=ast.parse('''if not args.question or not args.run_id or not args.api_base:
    raise SystemExit('Candidate requires the current platform question, invocation ID and frozen business connection')
if args.instances or args.request or args.request_json:
    raise SystemExit('Candidate does not consume local/historical business inputs')
for required in ('MVP_MANAGED_TOKEN','BANK_ACCEPTANCE_RULES','BANK_ACCEPTANCE_SCHEMA','BANK_ACCEPTANCE_FUNCTIONS','BANK_ACCEPTANCE_FUNCTION_MAPPINGS'):
    if not os.environ.get(required):
        raise SystemExit('Candidate fixed runtime dependency is missing: '+required)
''').body
                        node.body[index+1:index+1]=guard
                        break
            return node
    allowed={'SKILL.md','agents/openai.yaml','assets/report-template.html','assets/report.css','references/checkitems.json',
             'references/domains.json','references/materials.template.json','references/ontology-binding.yaml',
             'scripts/build_domains.py','scripts/build_report_html.py','scripts/data_api.py','scripts/generate_report.py'}
    for relative in inventories['skill']:
        if relative not in allowed:
            excluded.append({'package':'skill','path':relative,'reason':'not required runtime source; no cache/history/local key/identity example copied'})
            continue
        file=ORIGINAL_SKILL/relative;original=file.read_bytes()
        try:text=original.decode('utf-8-sig')
        except UnicodeError:
            excluded.append({'package':'skill','path':relative,'reason':'not safely reviewable text'});continue
        text=clean(text)
        if file.suffix=='.py':
            tree=Sanitize().visit(ast.parse(text));ast.fix_missing_locations(tree);text=ast.unparse(tree)+'\n'
        elif relative=='references/ontology-binding.yaml':
            binding=yaml.safe_load(text);binding.update(ontologyVersion='v1.1.1-candidate',versionPolicy='pinned',executionMode='rules',status='candidate')
            binding['dataSource']['businessData']={'lookup':'explicit-frozen-connection','tokenEnv':'MVP_MANAGED_TOKEN','credentialFallback':False}
            binding['unresolved']=['候选尚未业务审核/测试；必须显式导入固定本体版本。','必须配置真实业务HTTP响应到TBox原始事实的ontologyFactMapping；没有映射或事实不全保持PARTIAL。']
            text=yaml.safe_dump(binding,allow_unicode=True,sort_keys=False)
        elif relative=='SKILL.md':
            text='''---
name: bank_acceptance_review
version: 1.5.4-candidate
entry: scripts/generate_report.py
requires: []
---
# 银承审核 Skill 1.5.4-candidate

这是从原1.5.3受控衍生的开发候选，未测试、未启用、未业务审核。
固定依赖 bank_acceptance / v1.1.1-candidate，执行适配器 bank-acceptance-family-v1；本体使用方式 rules。
只使用本次平台question、固定业务连接和MVP_MANAGED_TOKEN；无内置Token、文件/历史环境凭据兜底，不落明文密钥。
缺失材料默认unknown。没有真实响应字段到TBox事实的显式映射时不得宣称完成本体闭环。
实际运行须先由管理员提供入口、信任、固定本体库版本、连接和业务事实映射；建议配置见candidate-config.json。
'''
        else:text=text.replace('v1.5.3','v1.5.4-candidate').replace('v1.1.0','v1.1.1-candidate')
        if re.search(r'(?<!\d)\d{17}[\dXx](?!\d)',text):
            excluded.append({'package':'skill','path':relative,'reason':'unclassified identity-like sample; excluded instead of guessing'});continue
        write(skill,relative,text,original,['in-memory credential/fallback removal','candidate revision','explicit frozen runtime only'])
    write(skill,'candidate-config.json',dump({'schemaVersion':'integration-skill-adapter-v1','name':'bank_acceptance_review','displayName':'银承审核候选1.5.4',
        'entry':'scripts/generate_report.py','adapter':'bank-acceptance-family-v1','trusted':False,'status':'DRAFT','requires':[],
        'ontologyMode':'pinned','ontologyBinding':{'id':'bank_acceptance','version':'SELECT_EXPLICIT_IMPORTED_LIBRARY_VERSION','executionMode':'rules'},
        'ontologyFactMapping':{},'requiresBusinessFactMapping':True,'ontologyResponseAdapter':'bank-acceptance-customer-v1',
        'ontologyRevisionHeader':'X-Application-Revision','ontologySelection':{},
        'inputSchema':{'type':'object','properties':{},'additionalProperties':False},
        'businessApproval':'NOT_ASSERTED'}))
    for root,version in ((ontology,'1.1.1-candidate'),(skill,'1.5.4-candidate')):
        records=[]
        for file in sorted(long(root).rglob('*')):
            if file.is_file() and file.name!='manifest.json':records.append({'path':file.relative_to(long(root)).as_posix(),'sha256':sha(file.read_bytes()),'bytes':file.stat().st_size})
        write(root,'manifest.json',dump({'version':version,'status':'SOURCE_CANDIDATE_UNTESTED','businessApproval':'NOT_ASSERTED',
             'counts':{'rules':88,'functions':14},'files':records}))
    write(BASE,'ORIGINALS.json',dump({'sources':{kind:{'path':str(root),'files':inventories[kind]} for kind,root in roots.items()},
          'originalRules':85,'skillReferencedRules':88,'originalMissingRules':['R40','R41','R42'],'sourceOnly':True}))
    write(BASE,'CHANGES.json',dump({'status':'SOURCE_CANDIDATES_UNTESTED','changes':changes,'ruleMappings':rule_changes,
          'excluded':excluded,'secretLiteralCountRemoved':len(secrets),'secretValuesRecorded':False,'runtimeImported':False,'businessApproved':False,
          'originalHistoryConflict':{'path':'audit/change-log.json','entry':'AS-3','originalDecision':'2026-10-28保留R39/R43并删除R40–R42',
             'candidatePolicy':'按用户2026-11-03授权、Skill实际检查定义与原来源负面清单恢复；未冒充原包已有或业务复核通过'}}))
    write(BASE,'README.md','''# 2026-11-03 兼容资产开发候选

未运行测试、未导入18196运行库、未启用、未业务审核。原F盘包保持只读。

bank_acceptance-1.1.1-candidate：保留原85规则，依据Skill检查定义与原本体负面清单补R40～R42；补R70转正分支，R85要求显式工作日口径。14函数仍保留原designed声明，实际执行由平台版本化函数适配器提供，映射包含源声明摘要和TBox路径。

bank-acceptance-review-1.5.4-candidate：仅复制必要文本运行文件，每个文件在内存先移除已知内置凭据再写；AST禁用历史凭据/业务数据兜底；只接受当前受管唯一凭据，不写明文密钥。新固定本体强依赖保持。原始材料未核验时默认为unknown。

必须补真实HTTP响应→TBox事实映射、多发票归集口径及个人签署权限事实。缺失时保持PARTIAL/MISSING_FACTS，不能由模型提供派生bool替代。candidate-config.json是待管理员填写的配置提案，不是可直接启用的记录。

ORIGINALS.json保存原文件摘要；CHANGES.json保存受控差异、逐规则来源与排除项。原包审核文档/缓存/历史数据/证件样例未伪装为候选审核结果。
''')
    for kind,root in roots.items():
        for relative,metadata in inventories[kind].items():
            if sha((root/relative).read_bytes())!=metadata['sha256']:raise RuntimeError('Original source changed during derivation')
    print('Static candidates generated; no runtime import, test or business execution. Original source hashes unchanged.')


if __name__=='__main__':build()
