"""Generate reproducible, explicitly synthetic banking application and template assets.

The six bundles are separate applications. Shared method definitions are emitted once
in skills.json and embedded verbatim into each immutable bundle for the current
platform assembly protocol. No bank regulation or product threshold is asserted.
"""
from __future__ import annotations

from copy import deepcopy
import hashlib
import json
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
sys.path.insert(0, str(ROOT.parent / 'scripts'))
import model_generate  # noqa: E402  (semantic engine's single object-model generator)
VERSION = '1.0.0'
# The six application packages and their banking ontology reference moved to 1.0.1 on 2026-11-29: the ontology 1.0.1 adds
# a TEST_ONLY synthetic instance graph so its shapes execute on a fresh deployment. Shared skills, templates and Mock
# connection definitions are unchanged and keep VERSION (their installed 1.0.0 versions stay valid). 1.0.2 (2026-12-09):
# ontology and shapes come from the semantic engine's ModelGenerator, ReviewFinding.draftId is a declared relationship.
PACKAGE_VERSION = '1.0.2'
ONTOLOGY_VERSION = '1.0.1'
CLASSIFICATION = 'SYNTHETIC_BANKING_ACCEPTANCE_NOT_BANK_POLICY'
PUBLIC_DATA_MANIFEST = ROOT/'public-data'/'sources.json'


def sha(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def save(path: Path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    data = (json.dumps(value, ensure_ascii=False, indent=2) + '\n').encode('utf-8')
    path.write_bytes(data)
    assert path.read_bytes() == data


def field(name, typ='string', **options):
    return {'name': name, 'label': name, 'type': typ, 'required': False, **options}


def boolean_rule(identifier, name, key, good=True):
    literal = 'true' if good else 'false'
    return (identifier, name, f'if {key} = null then null else {key} = {literal}', key, good, not good)


def comparison(identifier, name, key, operand, operator='<='):
    if operator == '<=':
        positive, negative = operand, operand + 1
    else:
        positive, negative = operand, operand - 1
    return (identifier, name, f'if {key} = null then null else {key} {operator} {operand}', key, positive, negative)


SCENARIOS = [
    ('bank-knowledge', '银行知识助手', '概念、来源、审阅状态、时间与知识缺口；不把候选提升为制度', [
        boolean_rule('source-located', '来源可定位', 'sourceLocated'),
        boolean_rule('reviewed-claim', '发布事实已审阅', 'claimReviewed'),
        boolean_rule('scope-applicable', '机构与业务适用范围匹配', 'scopeApplicable'),
        boolean_rule('time-current', '来源时点匹配', 'timeApplicable'),
        boolean_rule('candidate-isolated', '候选图与业务图隔离', 'candidateIsolated'),
        boolean_rule('gap-explicit', '信息不足显式标记', 'gapExplicit'),
        boolean_rule('rights-known', '用途权利边界已说明', 'rightsRecorded'),
        boolean_rule('term-distinct', '术语与业务概念未混同', 'termBoundaryPreserved')]),
    ('bank-corporate-account', '对公开户资料核验', '核验材料、生成补件及复核工单，不执行真实开户', [
        boolean_rule('registration-proof', '主体登记材料存在', 'registrationProvided'),
        boolean_rule('representative-proof', '法定代表人身份证明存在', 'representativeProvided'),
        boolean_rule('authority-proof', '办理授权及签字资料存在', 'authorizationProvided'),
        boolean_rule('ubo-proof', '受益所有人材料完整', 'uboProvided'),
        boolean_rule('evidence-current', '材料在有效期内', 'evidenceCurrent'),
        boolean_rule('identity-consistent', '名称与身份标识一致', 'identityConsistent'),
        boolean_rule('template-applicable', '开户材料模板适用', 'templateApplicable'),
        boolean_rule('no-account-open', '操作止于资料和工单', 'opensRealAccount', False)]),
    ('bank-credit-materials', '信贷资料核验', '企业、人员、财务和担保材料核验，保留冲突及缺口', [
        boolean_rule('enterprise-proof', '企业主体证明', 'enterpriseProvided'),
        boolean_rule('person-proof', '关联人员身份及授权', 'personsProvided'),
        boolean_rule('finance-period', '财务材料期间一致', 'financialPeriodMatches'),
        boolean_rule('finance-balanced', '财务勾稽校验', 'financialReconciled'),
        boolean_rule('guarantee-subject', '担保主体关联明确', 'guaranteeSubjectMatches'),
        boolean_rule('guarantee-rights', '担保权属材料存在', 'guaranteeTitleProvided'),
        boolean_rule('material-current', '资料未过期', 'materialsCurrent'),
        boolean_rule('conflict-resolved', '多源冲突已处理', 'conflictResolved')]),
    ('bank-credit-exposure', '授信敞口分析', '按主体、币种及数据时点计算敞口，金额来源为快照', [
        boolean_rule('subject-linked', '客户及担保关联主体明确', 'subjectLinked'),
        boolean_rule('currency-consistent', '币种相同或有已审汇率', 'currencyConsistent'),
        boolean_rule('time-consistent', '数据时点可比', 'timeConsistent'),
        boolean_rule('source-complete', '额度及用信数据完整', 'sourceComplete'),
        comparison('drawn-limit', '用信不超过样例额度', 'drawnAmount', 1000000),
        comparison('guarantee-positive', '担保暴露非负', 'guaranteeAmount', 0, '>='),
        comparison('exposure-limit', '敞口不超过样例限额', 'totalExposure', 1000000),
        boolean_rule('no-double-count', '交叉担保未重复计数', 'noDoubleCounting')]),
    ('bank-wealth-suitability', '理财代销适当性辅助', '依据适用模板检查风险匹配和披露，不下单不承诺收益', [
        boolean_rule('assessment-current', '风险测评未失效', 'assessmentCurrent'),
        boolean_rule('product-current', '产品和披露版本有效', 'productCurrent'),
        boolean_rule('risk-match', '客户与产品风险等级匹配', 'riskMatches'),
        boolean_rule('investor-type', '投资者类别匹配', 'investorTypeMatches'),
        boolean_rule('liquidity-match', '期限和流动性需求匹配', 'liquidityMatches'),
        boolean_rule('disclosure-provided', '风险揭示和费用材料存在', 'disclosureProvided'),
        boolean_rule('template-current', '适当性规则模板已批准', 'templateApplicable'),
        boolean_rule('no-trade', '操作不构成交易委托', 'placesOrder', False)]),
    ('bank-sme-presign', '小微企业贷签前合同', '起草、要素核验、专业审查、整改、签前决定和定稿归档', [
        boolean_rule('approved-offer', '已取得适用授信要素', 'offerApproved'),
        boolean_rule('parties-match', '主体和角色与材料一致', 'partiesMatch'),
        boolean_rule('loan-elements', '金额期限利率和币种完整', 'loanElementsComplete'),
        boolean_rule('guarantee-clauses', '担保条款与批准条件相符', 'guaranteeClausesMatch'),
        boolean_rule('professional-review', '专业审查已完成', 'professionalReviewComplete'),
        boolean_rule('rectification-closed', '整改事项已关闭', 'rectificationClosed'),
        boolean_rule('presign-decision', '签前决定绑定当前正文版本', 'presignDecisionBound'),
        boolean_rule('no-sign-disburse', '范围不含签署用印放款', 'executesSigningOrDisbursement', False)])
]

SHARED_SKILLS = [
    {'id': 'trace-source-evidence', 'name': '查询授权快照与来源', 'version': VERSION,
     'instructions': '查询固定快照；返回来源、审阅状态、数据时点和缺口。用户材料和候选不自动成为已审事实。',
     'inputSchema': {'type': 'object'}, 'outputSchema': {'type': 'object', 'required':['rows','sourceMode'], 'properties':{'rows':{'type':'array'},'sourceMode':{'enum':['mock','live']}}}, 'toolIds': ['bank.customer.read'], 'dependencies': []},
    {'id': 'assess-configured-rules', 'name': '执行版本化确定性规则', 'version': VERSION,
     'instructions': '读取引擎决策，不自行计算、改写阈值或将unknown转为fail。阈值来自适用模板，不来自通用常识。',
     'inputSchema': {'type': 'object'}, 'outputSchema': {'type': 'object','required':['decisions','snapshotId','sourceMode']}, 'toolIds': ['decision.results'], 'dependencies': ['trace-source-evidence']},
    {'id': 'prepare-remediation', 'name': '生成补件与整改建议', 'version': VERSION,
     'instructions': '仅提出缺项、责任角色、所需证据与可追溯建议；持久工单由平台变更请求接口创建。',
     'inputSchema': {'type': 'object'}, 'outputSchema': {'type': 'object','required':['decisions','snapshotId','sourceMode','issues']}, 'toolIds': ['decision.issues'], 'dependencies': ['assess-configured-rules']},
    {'id':'read-material-source','name':'读取授权材料数据','version':VERSION,'instructions':'读取材料清单和来源，正式核验状态仅取真实授权复核记录。','inputSchema':{'type':'object'},'outputSchema':{'type':'object','required':['rows','sourceMode']},'toolIds':['bank.documents.read'],'dependencies':['trace-source-evidence']},
    {'id':'read-customer-network','name':'读取客户关系网络','version':VERSION,
     'instructions':'读取固定快照中的法定代表人、实际控制人、受益所有人、保证人与授权经办人关系；关系缺失保持未知，不从姓名推断。',
     'inputSchema':{'type':'object'},'outputSchema':{'type':'object','required':['rows','sourceMode']},
     'toolIds':['bank.relationships.read'],'dependencies':['trace-source-evidence']},
    {'id':'read-account-activity','name':'读取账户与交易活动','version':VERSION,
     'instructions':'读取授权账户及已入账交易，保留币种、业务日期、方向、金额和对手方；不能把交易样例当作正式流水。',
     'inputSchema':{'type':'object'},'outputSchema':{'type':'object','required':['rows','sourceMode']},
     'toolIds':['bank.accounts.read','bank.transactions.read'],'dependencies':['trace-source-evidence']},
    {'id':'read-credit-security','name':'读取授信与担保物','version':VERSION,
     'instructions':'读取固定快照中的授信、用信、担保和担保物；金额汇总须按主体、币种和时点校验，不能把合成额度解释为授信批准。',
     'inputSchema':{'type':'object'},'outputSchema':{'type':'object','required':['rows','sourceMode']},
     'toolIds':['bank.facilities.read','bank.collaterals.read'],'dependencies':['trace-source-evidence']},
    {'id':'read-kyc-timeline','name':'读取 KYC 审查和业务事件','version':VERSION,
     'instructions':'读取客户 KYC 审查状态及业务事件时间线；待补材料、待复核和已完成必须分开呈现。',
     'inputSchema':{'type':'object'},'outputSchema':{'type':'object','required':['rows','sourceMode']},
     'toolIds':['bank.kyc_reviews.read','bank.business_events.read'],'dependencies':['trace-source-evidence']}
]
for _shared in SHARED_SKILLS:
    _shared['metadata'] = {'classification': CLASSIFICATION, 'sharedLibrary': 'banking-foundation', 'sharedVersion': VERSION}

REPORT = '''<!doctype html><html lang="zh-CN"><meta charset="utf-8"><title>{{ title }}</title><style>body{font:15px sans-serif;max-width:1100px;margin:32px auto;color:#18324c}table{border-collapse:collapse;width:100%}td,th{border:1px solid #bbc9d8;padding:8px}.notice{padding:16px;background:#fff1c2}.unknown{color:#886000}.fail{color:#a02020}.pass{color:#176845}</style><body><h1>{{ title }}</h1><p class="notice">来源模式：{{ context.sourceMode | default('unknown') }}。本包为银行业务合成验收模板，不代表任何银行正式制度或真实客户结论；缺少已批准正式模板时不得正式执行。</p><p>{{ result.summary }}</p><p>包：{{ context.packageId }} / {{ context.version }}；快照：{{ context.snapshotId }}；证据摘要：{{ evidenceDigest }}</p><h2>确定性结果</h2><table><tr><th>检查</th><th>状态</th><th>说明</th></tr>{% for d in result.decisions %}<tr><td>{{ d.name | default(d.id) }}</td><td class="{{ d.status }}">{{ d.status }}</td><td>{{ d.reason | default('') }}</td></tr>{% endfor %}</table><h2>来源与证据</h2><ul>{% for f in result.facts %}<li>{{ f.id }} · {{ f.type }} · {{ f.citationId | default('') }}</li>{% endfor %}</ul><h2>边界及缺项</h2><ul>{% for l in result.limitations %}<li>{{ l }}</li>{% endfor %}</ul><p>报告完成不代表开户、授信批准、交易、合同生效、签署、用印或放款。</p></body></html>'''

SME_DRAFT_TEMPLATE = '''【合成小微企业贷合同草稿：仅供试点演示】
模板不是任何银行正式合同，正文必须经有权人员复核。本产物不可直接签署、用印或放款。

贷款人：{{ lenderName }}
借款人：{{ borrowerName }}
合成授信要素参考：{{ sourceApprovalReference }}（引用不构成授信批准）
借款币种及金额：{{ currency }} {{ principal }}
期限：{{ termMonths }}个月
年利率：{{ annualRate }}（小数值；0.031表示3.1%，不表示利率已正式批准）
还款安排：{{ repaymentTerms }}
费用约定：{{ feeTerms }}
担保范围及条款：{{ guaranteeTerms }}
先决条件：{{ conditions }}
补充约定：{{ supplementalClauses }}

本草稿按版本化模板和固定快照生成。任何缺失均须补足；任何正文、材料或要素变化必须重新起草并复核。
本流程止于签前审阅及归档；不产生签署、用印、合同生效或放款授权。'''

SME_REPORT = REPORT.replace('<h2>边界及缺项</h2>', '''{% if result.documentDraft is defined %}<h2>模板生成的合同草稿</h2><p>模板：{{ result.documentDraft.templateId }} / {{ result.documentDraft.templateVersion }}；草稿摘要：{{ result.documentDraft.draftDigest }}；本产物不可签署。</p><pre style="white-space:pre-wrap">{{ result.documentDraft.draftText }}</pre>{% endif %}<h2>边界及缺项</h2>''')


def relationship(source, field_name, target, label):
    """Reference fields are many-to-one: many source objects may point at the same target."""
    return {'id': field_name, 'label': label, 'source': source, 'target': target, 'sourceField': field_name, 'cardinality': 'many'}


def cases(rules, baseline):
    answer = {r[0]: 'pass' for r in rules}
    result = [{'id':'complete-rule-vector','description':'所有样例规则满足的独立基准向量','inputs':dict(baseline),'expectedDecisions':dict(answer),'classification':CLASSIFICATION}]
    # Eight separate business dimensions; violations and missing evidence are materially different outcomes.
    for rid, title, expression, key, positive, negative in rules:
        for label, value, expected in [('violation', negative, 'fail'), ('missing-evidence', None, 'unknown')]:
            values = dict(baseline)
            values[key] = value
            outcomes = dict(answer)
            outcomes[rid] = expected
            result.append({'id': rid + '-' + label, 'description': title + '：' + label,
                           'inputs': values, 'expectedDecisions': outcomes, 'classification': CLASSIFICATION})
    # Multi-defect cases verify that one missing field does not suppress an independent failed rule.
    for i in range(4):
        values, outcomes = dict(baseline), dict(answer)
        values[rules[i][3]] = rules[i][5]
        values[rules[i + 4][3]] = None
        outcomes[rules[i][0]], outcomes[rules[i + 4][0]] = 'fail', 'unknown'
        result.append({'id': f'compound-defect-{i+1}', 'description': rules[i][1] + '违规同时' + rules[i+4][1] + '信息不足',
                       'inputs': values, 'expectedDecisions': outcomes, 'classification': CLASSIFICATION})
    return result


def business_bindings(identifier, bindings):
    pre=[{'name':'targetCustomerId','expression':'if count(objects[type = "BankingCase"]) != 1 then null else objects[type = "BankingCase"][1].values.targetCustomerId'},
         {'name':'evaluationDate','expression':'if count(objects[type = "BankingCase"]) != 1 then null else objects[type = "BankingCase"][1].values.evaluationDate'},
         {'name':'documents','expression':'objects[type = "EvidenceItem" and values.subjectObjectId = targetCustomerId]'},
         {'name':'customers','expression':'objects[type = "Customer" and values.customerId = targetCustomerId]'}]
    presence=lambda kind:f'if count(documents[values.kind = "{kind}"]) = 0 then null else true'
    # KIE quantifiers can ignore null members. Check incomplete inputs before
    # aggregating, so a missing/invalid date never becomes a positive conclusion.
    current='if count(documents) = 0 or evaluationDate = null or evaluationDate = "" or date(evaluationDate) = null then null else if some document in documents satisfies document.values.validUntil = null or document.values.validUntil = "" or date(document.values.validUntil) = null then null else every document in documents satisfies date(document.values.validUntil) >= date(evaluationDate)'
    replacements={}
    if identifier=='bank-corporate-account':
        replacements={'registrationProvided':presence('registration-proof'),'representativeProvided':presence('identity-proof'),'authorizationProvided':presence('authority-proof'),'uboProvided':presence('ownership-proof'),
                      'evidenceCurrent':current,'identityConsistent':'if count(customers) != 1 or count(documents) = 0 then null else every document in documents satisfies document.values.subjectObjectId = customers[1].values.customerId','opensRealAccount':'false'}
    elif identifier=='bank-credit-materials':
        pre.extend([{'name':'financials','expression':'documents[values.kind = "financial-statement"]'},{'name':'guarantees','expression':'documents[values.kind = "guarantee-proof"]'}])
        replacements={'enterpriseProvided':presence('registration-proof'),'personsProvided':presence('identity-proof'),
                      'financialPeriodMatches':'if count(financials) = 0 then null else if some document in financials satisfies document.values.period = null or matches(document.values.period, "^\\\\s*$") then null else count(distinct values((for document in financials return document.values.period))) = 1',
                      'financialReconciled':'if count(financials) = 0 then null else if some document in financials satisfies document.values.assets = null or document.values.liabilities = null or document.values.equity = null then null else every document in financials satisfies document.values.assets = document.values.liabilities + document.values.equity',
                      'guaranteeSubjectMatches':'if count(guarantees) = 0 or targetCustomerId = null or targetCustomerId = "" then null else if some document in guarantees satisfies document.values.relatedSubjectId = null or document.values.relatedSubjectId = "" then null else every document in guarantees satisfies document.values.relatedSubjectId = targetCustomerId',
                      'guaranteeTitleProvided':presence('guarantee-title-proof'),'materialsCurrent':current,
                      'conflictResolved':'if count(documents) = 0 then null else if some document in documents satisfies document.values.evidenceStatus = null or document.values.evidenceStatus = "" then null else every document in documents satisfies document.values.evidenceStatus != "CONFLICT"'}
    elif identifier=='bank-wealth-suitability':
        pre.extend([{'name':'selectedProductId','expression':'if count(objects[type = "BankingCase"]) != 1 then null else objects[type = "BankingCase"][1].values.selectedProductId'},
                    {'name':'products','expression':'objects[type = "Product" and values.productId = selectedProductId]'}])
        guard='count(customers) != 1 or count(products) != 1'
        replacements={'assessmentCurrent':'if count(customers) != 1 or evaluationDate = null or customers[1].values.assessmentValidUntil = null then null else date(customers[1].values.assessmentValidUntil) >= date(evaluationDate)',
                      'productCurrent':'if count(products) != 1 or evaluationDate = null or products[1].values.productValidUntil = null or products[1].values.productStatus = null then null else date(products[1].values.productValidUntil) >= date(evaluationDate) and products[1].values.productStatus = "available"',
                      'riskMatches':f'if {guard} or customers[1].values.riskTolerance = null or products[1].values.productRiskLevel = null then null else customers[1].values.riskTolerance >= products[1].values.productRiskLevel',
                      'investorTypeMatches':f'if {guard} or products[1].values.requiresProfessionalInvestor = null then null else if products[1].values.requiresProfessionalInvestor = false then true else customers[1].values.professionalInvestor',
                      'liquidityMatches':f'if {guard} or customers[1].values.maximumTermMonths = null or products[1].values.productTermMonths = null then null else products[1].values.productTermMonths <= customers[1].values.maximumTermMonths',
                      'disclosureProvided':'if count(products) != 1 or products[1].values.disclosureVersion = null then null else string length(products[1].values.disclosureVersion) > 0','placesOrder':'false'}
    for binding in bindings:
        if binding['name'] in replacements:binding['expression']=replacements[binding['name']]
    return pre+bindings


def build_package(identifier, name, description, rules):
    baseline = {r[3]: r[4] for r in rules}
    if identifier == 'bank-credit-exposure':
        baseline['creditLimit'] = 1000000
    fs = [field(key, 'boolean' if isinstance(value, bool) else 'number') for key, value in baseline.items()]
    object_types = [
        {'id': 'BankingCase', 'name': '业务事项', 'fields': [field('caseTitle'), field('caseStatus'),field('targetCustomerId'),field('selectedProductId'),field('evaluationDate'),field('requestedTermMonths','integer'),*fs]},
        {'id': 'Customer', 'name': '客户来源记录', 'fields': [field('customerId'), field('customerName'), field('sourceVersion','integer'), field('sourceAsOf'), field('customerActive','boolean'),field('riskTolerance','number'),field('professionalInvestor','boolean'),field('assessmentValidUntil'),field('maximumTermMonths','integer')]},
        {'id': 'EvidenceItem', 'name': '材料证据', 'fields': [field('kind'), field('digest'), field('validUntil'), field('evidenceStatus'), field('subjectObjectId'),field('period'),field('assets','number'),field('liabilities','number'),field('equity','number'),field('relatedSubjectId')]}
    ]
    if identifier=='bank-wealth-suitability':
        object_types.append({'id':'Product','name':'代销产品来源','fields':[field('productId'),field('productRiskLevel','number'),field('productValidUntil'),field('requiresProfessionalInvestor','boolean'),field('productTermMonths','integer'),field('disclosureVersion'),field('productStatus')]})
    if identifier == 'bank-credit-exposure':
        object_types.append({'id': 'ExposureItem', 'name': '用信与担保敞口', 'classIri':'urn:china-banking:core:LoanExposure', 'fields': [field('sourceFacilityId'),field('customerId'), field('currency'), field('asOf'), field('drawnAmount','number'), field('guaranteeAmount','number'), field('creditLimit','number')]})
    if identifier == 'bank-sme-presign':
        object_types.extend([
            {'id':'ContractDraft','name':'签前合同正文版本','fields':[field('title',required=True),field('draftText',required=True),field('draftStatus',required=True),field('currency'),field('principal','number'),field('termMonths','integer'),field('annualRate','number'),*[field(key) for key in ['lenderName','borrowerName','sourceApprovalReference','repaymentTerms','feeTerms','guaranteeTerms','conditions','supplementalClauses']]],
             'policy':{'readRoles':['ADMIN','BUILDER','OPERATOR','REVIEWER'],'createRoles':['ADMIN','OPERATOR'],'updateRoles':['ADMIN','OPERATOR'],'deleteRoles':['ADMIN'],'stateMachine':{'field':'draftStatus','initial':'DRAFT','transitions':[{'from':'DRAFT','to':'IN_REVIEW','roles':['ADMIN','OPERATOR']},{'from':'IN_REVIEW','to':'RECTIFYING','roles':['ADMIN','OPERATOR']},{'from':'RECTIFYING','to':'IN_REVIEW','roles':['ADMIN','OPERATOR']}]}}},
            {'id':'ReviewFinding','name':'专业审查与整改事项','fields':[field('draftId',refType='ContractDraft',required=True),field('reviewedDraftRevision','integer',required=True),field('description',required=True),field('findingStatus',required=True),field('resolution'),field('evidenceReference')],
             'policy':{'createRoles':['ADMIN','REVIEWER'],'updateRoles':['ADMIN','OPERATOR','REVIEWER'],'deleteRoles':['ADMIN']}},
        ])
    input_schema = {'type':'object', 'properties': {k:{'type':['boolean' if isinstance(v,bool) else 'number','null']} for k,v in baseline.items()}, 'additionalProperties': False}
    skills = deepcopy(SHARED_SKILLS)
    for skill in skills:
        skill['metadata'] = {'classification': CLASSIFICATION, 'sharedLibrary': 'banking-foundation', 'sharedVersion': VERSION}
    agent_id = identifier + '-agent'
    seeds = [
        {'type':'BankingCase','id':'synthetic-case-001','values':{'caseTitle': name+'合成事项','caseStatus':'DRAFT','targetCustomerId':'synthetic-person-001' if identifier=='bank-wealth-suitability' else 'synthetic-enterprise-001','selectedProductId':'synthetic-product-001','evaluationDate':'2026-10-24','requestedTermMonths':12,**baseline}},
    ]
    if identifier == 'bank-sme-presign':
        seeds.append({'type':'ContractDraft','id':'synthetic-contract-draft-001','values':{
            'title':'合成小微贷签前审阅稿','draftStatus':'DRAFT','currency':'CNY','principal':500000,'termMonths':12,'annualRate':.031,
            'lenderName':'合成试点贷款机构','borrowerName':'合成小微企业甲','sourceApprovalReference':'SYNTHETIC-NOT-A-BANK-APPROVAL',
            'repaymentTerms':'合成样例：按月付息，到期偿还本金；须以正式批准条件核定。','feeTerms':'合成样例未配置费用；不得据此认定正式业务零费用。',
            'guaranteeTerms':'合成样例担保范围待专业审查；不据此认定担保已经设立。','conditions':'完成专业审查、逐项整改及签前终审；签署用印放款均不在本流程。','supplementalClauses':'合成演示，不采用任何未经授权的正式银行条款。',
            'draftText':'【合成审阅稿，不构成正式合同】借款人：合成小微企业甲。金额人民币500000元，期限12个月，样例年利率3.1%。还款安排、费用、担保范围、先决条件及违约条款待适用正式模板和授信要素补足。本稿仅供签前核验，不签署、不用印、不放款。'}})
        # TEST_ONLY seed so the package's ReviewFindingShape has a target on a fresh deployment. Real findings are
        # created by reviewers at run time; the rectification decisions read the workflow's own form data, never these
        # objects, so this seed changes no decision.
        seeds.append({'type':'ReviewFinding','id':'synthetic-seed-review-finding-001','values':{
            'draftId':'synthetic-contract-draft-001','reviewedDraftRevision':1,'description':'TEST_ONLY 合成审查事项，仅用于形状校验，不是专业审查意见。',
            'findingStatus':'SYNTHETIC_SEED_NOT_A_REVIEW'}})
    if identifier == 'bank-wealth-suitability':
        # TEST_ONLY seed so the package's ProductShape has a target on a fresh deployment. Real products come only from
        # the Mock mapping. Its productId differs from every case's selectedProductId, so the products binding never
        # selects it and no decision changes.
        seeds.append({'type':'Product','id':'synthetic-seed-product-001','values':{
            'productId':'synthetic-seed-only-product','productRiskLevel':1,'productValidUntil':'2030-12-31','requiresProfessionalInvestor':False,
            'productTermMonths':12,'disclosureVersion':'SYNTHETIC-SEED','productStatus':'SYNTHETIC_SEED_FOR_SHAPE_COVERAGE'}})
    for kind in ('change-request','work-item-proof'):
        seeds.append({'type':'EvidenceItem','id':'synthetic-'+kind,'values':{'kind':kind,'digest':sha(('TEST_ONLY:'+kind).encode()),'validUntil':'2030-12-31','evidenceStatus':'SYNTHETIC_VERIFICATION_FIXTURE','subjectObjectId':'synthetic-enterprise-001'}})
    # External facility objects are created only by the mapping, never shadow-seeded
    # under the same identifiers or counted twice beside the source-owned records.
    bindings = [{'name':key,'expression':f'if count(objects[type = "BankingCase"]) != 1 then null else objects[type = "BankingCase"][1].values.{key}'} for key in baseline]
    if identifier in {'bank-corporate-account','bank-credit-materials','bank-wealth-suitability'}:
        bindings=business_bindings(identifier,bindings)
    if identifier=='bank-knowledge':
        for b in bindings:
            b['expression']='true' if b['name']=='candidateIsolated' else 'null'
    if identifier=='bank-sme-presign':
        for b in bindings:
            if b['name'] in {'offerApproved','guaranteeClausesMatch','professionalReviewComplete','rectificationClosed','presignDecisionBound'}:
                b['expression']='null'
            elif b['name']=='partiesMatch':
                b['expression']='if count(objects[type = "Customer"]) = 0 then null else count(objects[type = "Customer" and values.customerId = "synthetic-enterprise-001"]) = 1'
            elif b['name']=='loanElementsComplete':
                b['expression']='if count(objects[type = "ContractDraft"]) != 1 then null else every draft in objects[type = "ContractDraft"] satisfies draft.values.principal != null and draft.values.termMonths != null and draft.values.annualRate != null and draft.values.currency != null'
            elif b['name']=='executesSigningOrDisbursement':b['expression']='false'
    if identifier == 'bank-credit-exposure':
        exposure_rows='objects[type = "ExposureItem"]'
        blank=lambda key:f'item.values.{key} = null or matches(item.values.{key}, "^\\\\s*$")'
        projection=lambda typ,key:f'(for item in objects[type = "{typ}"] return item.values.{key})'
        for b in bindings:
            if b['name'] in {'drawnAmount','guaranteeAmount','totalExposure','creditLimit'}: continue
            if b['name'] == 'subjectLinked': b['expression']=f'if count({exposure_rows}) = 0 or (some item in {exposure_rows} satisfies {blank("customerId")}) then null else every item in {exposure_rows} satisfies list contains({projection("Customer","customerId")}, item.values.customerId)'
            elif b['name'] == 'currencyConsistent': b['expression']=f'if count({exposure_rows}) = 0 or (some item in {exposure_rows} satisfies {blank("currency")}) then null else count(distinct values({projection("ExposureItem","currency")})) = 1'
            elif b['name'] == 'timeConsistent': b['expression']=f'if count({exposure_rows}) = 0 or (some item in {exposure_rows} satisfies {blank("asOf")}) then null else count(distinct values({projection("ExposureItem","asOf")})) = 1'
            elif b['name'] == 'noDoubleCounting': b['expression']=f'if count({exposure_rows}) = 0 or (some item in {exposure_rows} satisfies {blank("sourceFacilityId")}) then null else count(distinct values({projection("ExposureItem","sourceFacilityId")})) = count({exposure_rows})'
            elif b['name'] == 'sourceComplete':
                incomplete=' or '.join([f'item.values.{key} = null' for key in ['drawnAmount','guaranteeAmount','creditLimit']]+[blank(key) for key in ['currency','asOf','sourceFacilityId','customerId']])
                b['expression']=f'if count({exposure_rows}) = 0 or (some item in {exposure_rows} satisfies {incomplete}) then null else true'
        bindings=[b for b in bindings if b['name'] not in {'drawnAmount','guaranteeAmount','totalExposure','creditLimit'}]
        guard='subjectLinked = true and currencyConsistent = true and timeConsistent = true and sourceComplete = true and noDoubleCounting = true'
        for key in ['drawnAmount','guaranteeAmount','creditLimit']:
            bindings.append({'name':key,'expression':f'if {guard} then sum({projection("ExposureItem",key)}) else null'})
        bindings.append({'name':'totalExposure','expression':'if drawnAmount = null or guaranteeAmount = null then null else drawnAmount + guaranteeAmount'})
    if identifier == 'bank-knowledge':
        skills.append({'id':'query-banking-ontology','name':'查询银行概念及来源审阅状态','version':VERSION,'toolIds':['ontology.query'],'dependencies':[],
                       'inputSchema':{'type':'object','properties':{'queryId':{'type':'string'}},'required':['queryId'],'additionalProperties':False},
                       'outputSchema':{'type':'object'},'instructions':'仅执行已发布本体中的固定CQ，保留候选与知识缺口；绝不据空发布图认定银行没有该业务。'})
        bindings.append({'name':'skills','expression':'{ "query-banking-ontology": { queryId: if requestInputs.queryId = null then "CQ07" else requestInputs.queryId } }'})
    workflows = []
    draft_templates=[]
    main_skill_ids=[s['id'] for s in skills]
    extra_agents=[]
    if identifier == 'bank-sme-presign':
        drafter_id='bank-sme-presign-drafter'
        draft_skill_id='draft-synthetic-sme-contract'
        template_id='synthetic-sme-contract-template'
        draft_fields={key:{'type':typ} for key,typ in [('lenderName','string'),('borrowerName','string'),('sourceApprovalReference','string'),('currency','string'),('principal','number'),('termMonths','integer'),('annualRate','number'),('repaymentTerms','string'),('feeTerms','string'),('guaranteeTerms','string'),('conditions','string'),('supplementalClauses','string')]}
        draft_templates=[{'id':template_id,'version':VERSION,'agentIds':[drafter_id],'template':SME_DRAFT_TEMPLATE,
                          'inputSchema':{'type':'object','properties':draft_fields,'required':list(draft_fields),'additionalProperties':False},
                          'bindings':{key:{'objectType':'ContractDraft','objectIdInput':'draftObjectId','field':key} for key in draft_fields}}]
        skills.append({'id':draft_skill_id,'name':'从固定快照生成合成合同草稿','version':VERSION,'instructions':'仅调用本发布包中的合成模板并从服务端固定快照绑定要素；缺失展示待补。生成草稿不代表授信、专业审查、合同生效或签署授权。','toolIds':['document.draft'],'dependencies':[],
                       'inputSchema':{'type':'object'},'outputSchema':{'type':'object'},'metadata':{'classification':CLASSIFICATION}})
        extra_agents=[{'id':drafter_id,'name':'合成合同模板起草员','instructions':'使用获准版本化模板生成可追溯草稿；始终不可签署。禁止以模型推测金额、利率、主体或批准条件。','skillIds':[draft_skill_id]}]
        finding={'type':'object','properties':{'findingId':{'type':'string','minLength':1},'severity':{'enum':['blocking','warning','information']},'description':{'type':'string','minLength':1},'evidenceReference':{'type':'string','minLength':1}},'required':['findingId','severity','description','evidenceReference'],'additionalProperties':False}
        professional={'type':'object','properties':{'reviewOpinion':{'type':'string','minLength':1},'reviewedScope':{'type':'string','minLength':1},'findings':{'type':'array','items':finding},'materialReferences':{'type':'array','items':{'type':'string','minLength':1},'minItems':1}},'required':['reviewOpinion','reviewedScope','findings','materialReferences'],'additionalProperties':False}
        rectification={'type':'object','properties':{'resolutionSummary':{'type':'string','minLength':1},'resolutions':{'type':'array','items':{'type':'object','properties':{'findingId':{'type':'string','minLength':1},'disposition':{'enum':['resolved','accepted-with-conditions','unresolved']},'evidenceReference':{'type':'string','minLength':1},'explanation':{'type':'string','minLength':1}},'required':['findingId','disposition','evidenceReference','explanation'],'additionalProperties':False}}},'required':['resolutionSummary','resolutions'],'additionalProperties':False}
        presign={'type':'object','properties':{'decision':{'enum':['ready-for-signing-process','rectification-required','rejected']},'decisionReason':{'type':'string','minLength':1},'remainingConditions':{'type':'array','items':{'type':'string','minLength':1}},'professionalReviewConfirmed':{'const':True},'rectificationConfirmed':{'const':True},'doesNotAuthorizeSigningOrDisbursement':{'const':True}},'required':['decision','decisionReason','remainingConditions','professionalReviewConfirmed','rectificationConfirmed','doesNotAuthorizeSigningOrDisbursement'],'additionalProperties':False}
        findings='get value(nodesById, "professional-review").formData.findings'
        resolutions='get value(nodesById, "rectification").formData.resolutions'
        ready='get value(nodesById, "presign-decision").formData.decision = "ready-for-signing-process"'
        closed=f'(every finding in {findings} satisfies (some resolution in {resolutions} satisfies resolution.findingId = finding.findingId and resolution.disposition != "unresolved" and (finding.severity != "blocking" or resolution.disposition = "resolved")))'
        generated_draft='get value(nodesById, "draft").result.documentDraft'
        finding_ids=f'(for finding in {findings} return finding.findingId)'
        resolution_ids=f'(for resolution in {resolutions} return resolution.findingId)'
        complete=f'{generated_draft}.complete = true and {generated_draft}.signable = false and loanElementsComplete = true and partiesMatch = true and {ready} and {closed} and count(distinct values({finding_ids})) = count({findings}) and count(distinct values({resolution_ids})) = count({resolutions}) and count({findings}) = count({resolutions})'
        # Each review is a durable human node. No node signs, seals or disburses.
        nodes = [{'id':'start','type':'start','next':['draft']},
                 {'id':'draft','type':'agent','agentId':drafter_id,'mode':'deterministic','inputs':{'skills':{draft_skill_id:{'tools':{'document.draft':{'templateId':template_id,'templateVersion':VERSION}}}}},'next':['element-check']},
                 {'id':'element-check','type':'rule','ruleId':'loan-elements','next':['professional-review']},
                 {'id':'professional-review','type':'human','name':'专业审查','inputSchema':professional,'reviewPolicy':{'roles':['REVIEWER'],'distinctFromSubmitter':True},'instructions':'核对固定快照中的合同正文、授信要素和证据，结构化记录专业审查意见。任何正文或资料变化须重建快照并重启审查。','next':['rectification']},
                 {'id':'rectification','type':'human','name':'整改闭环','inputSchema':rectification,'reviewPolicy':{'roles':['REVIEWER'],'distinctFromSubmitter':True},'instructions':'读取nodesById.professional-review.formData.findings，逐项记录处置和证据。修改正文须新建快照与流程，不能在旧审批上覆盖。','next':['presign-decision']},
                 {'id':'presign-decision','type':'human','name':'签前决定','inputSchema':presign,'reviewPolicy':{'roles':['REVIEWER'],'distinctFromSubmitter':True,'distinctFromPrevious':True},'instructions':'核对前序专业意见、每项整改及当前固定正文版本。阻断问题未解决则选择整改或拒绝。决定不产生签署、用印或放款授权。','next':['validate-presign-evidence']},
                 {'id':'validate-presign-evidence','type':'condition','name':'逐项核验整改与签前决定','expression':complete,'onTrue':'archive','onFalse':'not-ready'},
                 {'id':'archive','type':'agent','agentId':agent_id,'next':['end']},
                 {'id':'not-ready','type':'agent','name':'归档整改或未通过结论','agentId':agent_id,'next':['end']},
                 {'id':'end','type':'end'}]
        workflows.append({'id':'presign-review','name':'小微贷签前审查','nodes':nodes,'maxNodeExecutions':30,
                          'inputSchema':{'type':'object','properties':{'draftObjectId':{'type':'string','minLength':1}},'required':['draftObjectId'],'additionalProperties':False}})
    for obj in object_types:
        if obj['id']=='Customer':obj['classIri']='urn:china-banking:core:Party'
    relationships = [relationship('ReviewFinding', 'draftId', 'ContractDraft', '审查的合同草稿')] if identifier == 'bank-sme-presign' else []
    # Only the alignment to the reference ontology is hand-written; classes, properties and shapes come from the semantic
    # engine's ModelGenerator (scripts/model_generate.py) between the BEGIN/END UAP GENERATED markers.
    # The reference class is declared here because the generator checks the package ontology on its own (OWL 2 DL needs
    # declared entities); it is a class of the banking reference ontology as well, so the declaration changes nothing.
    hand = '<urn:china-banking:core:Entity> a <http://www.w3.org/2002/07/owl#Class> .\n' + ''.join(f'<urn:uap:{identifier}:{obj["id"]}> <http://www.w3.org/2000/01/rdf-schema#subClassOf> <urn:china-banking:core:Entity> .\n'
                   for obj in object_types if obj['id'] in {'BankingCase','EvidenceItem'})
    ontology = model_generate.generate(identifier, object_types, relationships, hand, '')
    ontology = {'turtle': ontology['turtle'], 'shapes': ontology['shapes']}
    return {'id':identifier,'version':PACKAGE_VERSION,'name':name,'description':description+'。合成业务验收包，正式银行模板待提供。',
            'classification':CLASSIFICATION,'dataSource':{'sourceMode':'mock','description':'Mock acceptance data combines public reference context with explicitly synthetic bank records; public-derived rows are not bank customer facts and formal source release requires a new package version and live bindings'},'ontology':ontology,'ontologyReferences':[{'bundleId':'china-banking-ontology','version':ONTOLOGY_VERSION,'digest':'0'*64}],'objectTypes':object_types,
            **({'relationships':relationships} if relationships else {}),'seedObjects':seeds,
            'rules':[{'id':rid,'name':title,'expression':('if '+key+' = null or creditLimit = null then null else '+key+' <= creditLimit') if identifier=='bank-credit-exposure' and rid in {'drawn-limit','exposure-limit'} else expr,'inputs':{}} for rid,title,expr,key,*_ in rules],
            'skills':skills,'agents':[{'id':agent_id,'name':name,'instructions':description+'。使用已发布模板、固定快照和授权数据；缺材料为未知。禁止把候选、公网说明或模型建议当银行正式规则。禁止签署、用印、开户、交易和放款。','skillIds':main_skill_ids},*extra_agents],
            **({'draftTemplates':draft_templates} if draft_templates else {}),
            'actions':[{'id':'update-customer-record','name':'受控客户资料变更','toolId':'bank.customer.update','effect':'write','requiresApproval':False,
                        'inputSchema':{'type':'object','required':['customerId','expectedSourceVersion','changes','changeRequestId','templateDigest','approvalDigest'],
                        'properties':{'customerId':{'type':'string'},'expectedSourceVersion':{'type':'integer','minimum':1},'changes':{'type':'object'},'changeRequestId':{'type':'string'},'templateDigest':{'type':'string'},'approvalDigest':{'type':'string'},'expectedRevision':{'type':'integer','minimum':1}},'additionalProperties':False}}],'workflows':workflows,
            'pages':[{'id':'cases','name':'业务事项','kind':'list','objectType':'BankingCase'}, {'id':'customers','name':'客户记录','kind':'list','objectType':'Customer'}, {'id':'evidence','name':'资料证据','kind':'list','objectType':'EvidenceItem'}, {'id':'report','name':'结论与依据','kind':'report','objectType':'BankingCase'}]+([{'id':'contract-drafts','name':'合同正文及版本','kind':'form','objectType':'ContractDraft'},{'id':'professional-findings','name':'专业问题与整改','kind':'list','objectType':'ReviewFinding'}] if identifier=='bank-sme-presign' else []),
            'report':{'title':name+' · 来源与结论','template':SME_REPORT if identifier=='bank-sme-presign' else REPORT},'inputBindings':bindings,
            'tests':cases(rules,baseline),'businessApp':{'name':name,'description':description,'agentId':agent_id,'mode':'deterministic','inputSchema':{'type':'object','properties':{'queryId':{'enum':[f'CQ{i:02}' for i in range(1,19)]}} if identifier=='bank-knowledge' else {},'additionalProperties':False},'samplePrompts':['分析当前事项，说明来源、缺失材料和适用边界。']},
            'mappings':[{'id':'customers-sync','connectionId':'bank-customers-mock','objectType':'Customer','idField':'id','mode':'replace','fields':{'customerId':'id','customerName':'name','sourceVersion':'sourceVersion','sourceAsOf':'asOf','customerActive':'active','riskTolerance':'riskTolerance','professionalInvestor':'professionalInvestor','assessmentValidUntil':'assessmentValidUntil','maximumTermMonths':'maximumTermMonths'}}, {'id':'documents-sync','connectionId':'bank-documents-mock','objectType':'EvidenceItem','idField':'id','mode':'replace','fields':{'kind':'kind','digest':'digest','validUntil':'validUntil','evidenceStatus':'status','subjectObjectId':'customerId','period':'period','assets':'assets','liabilities':'liabilities','equity':'equity','relatedSubjectId':'relatedSubjectId'}}]+([{'id':'facilities-sync','connectionId':'bank-facilities-mock','objectType':'ExposureItem','idField':'id','mode':'replace','fields':{'sourceFacilityId':'id','customerId':'customerId','currency':'currency','asOf':'asOf','drawnAmount':'drawnAmount','guaranteeAmount':'guaranteeAmount','creditLimit':'limit'}}] if identifier=='bank-credit-exposure' else [])+([{'id':'products-sync','connectionId':'bank-products-mock','objectType':'Product','idField':'id','mode':'replace','fields':{'productId':'id','productRiskLevel':'riskLevel','productValidUntil':'validUntil','requiresProfessionalInvestor':'requiresProfessionalInvestor','productTermMonths':'termMonths','disclosureVersion':'disclosureVersion','productStatus':'status'}}] if identifier=='bank-wealth-suitability' else []),
             'dependencies':[],'capabilityBindings':[
                 {'id':'bank.customer.read','connectionId':'bank-customers-mock','connectionRevision':1,'effect':'read'},
                 {'id':'bank.accounts.read','connectionId':'bank-accounts-mock','connectionRevision':1,'effect':'read'},
                 {'id':'bank.facilities.read','connectionId':'bank-facilities-mock','connectionRevision':1,'effect':'read'},
                 {'id':'bank.documents.read','connectionId':'bank-documents-mock','connectionRevision':1,'effect':'read'},
                 {'id':'bank.transactions.read','connectionId':'bank-transactions-mock','connectionRevision':1,'effect':'read'},
                 {'id':'bank.relationships.read','connectionId':'bank-relationships-mock','connectionRevision':1,'effect':'read'},
                 {'id':'bank.collaterals.read','connectionId':'bank-collaterals-mock','connectionRevision':1,'effect':'read'},
                 {'id':'bank.kyc_reviews.read','connectionId':'bank-kyc_reviews-mock','connectionRevision':1,'effect':'read'},
                 {'id':'bank.business_events.read','connectionId':'bank-business_events-mock','connectionRevision':1,'effect':'read'},
                 {'id':'bank.customer.update','connectionId':'bank-customer-update-mock','connectionRevision':1,'effect':'write'}],
            'exampleRun':{'agentId':agent_id,'mode':'deterministic','prompt':'核验合成业务事项，生成带来源和缺口说明的报告。','inputs':baseline}}


def templates(package_ids):
    common = {'executionKind':'external_update','allowedPackageIds':package_ids,'actionId':'update-customer-record',
              'effectQueryConnectionId':'bank-effect-query-mock','effectQueryConnectionRevision':1,'sourceIdentityField':'customerId','sourceVersionField':'sourceVersion','allowSourceModes':['mock'],'requireCompleteEvidence':True,
              'sourceCapabilities':{'compareAndSet':True,'idempotency':True,'effectQuery':True},
              'businessStatus':'SYNTHETIC_TEMPLATE_NOT_BANK_INSTRUCTION'}
    person_schema={'type':'object','properties':{'name':{'type':'string'},'documentNumber':{'type':'string'}},'required':['name','documentNumber'],'additionalProperties':False}
    fields = [
        {'name':'contact','label':'联系方式','type':'object','requiredPaths':['phone'],'requiredEvidenceKinds':['change-request']},
        {'name':'identity','label':'身份资料','type':'object','requiredPaths':['documentType','documentNumber','validUntil'],'requiredEvidenceKinds':['identity-proof','change-request']},
        {'name':'legalRepresentative','label':'法定代表人','type':'object','requiredPaths':['name','documentNumber'],'requiredEvidenceKinds':['identity-proof','authority-proof','change-request']},
        {'name':'actualController','label':'实际控制人','type':'object','requiredPaths':['name','documentNumber'],'requiredEvidenceKinds':['identity-proof','ownership-proof','change-request']},
        {'name':'beneficialOwners','label':'受益所有人','type':'array','minItems':1,'schema':{'type':'array','minItems':1,'maxItems':100,'items':{'type':'object','properties':{'name':{'type':'string'},'documentNumber':{'type':'string'},'ownershipPercent':{'type':'number','minimum':0,'maximum':100}},'required':['name','documentNumber','ownershipPercent'],'additionalProperties':False}},'requiredEvidenceKinds':['identity-proof','ownership-proof','change-request']}
    ]
    fields[0]['schema']={'type':'object','properties':{'phone':{'type':'string'},'address':{'type':'string'}},'required':['phone'],'additionalProperties':False}
    fields[1]['schema']={'type':'object','properties':{'documentType':{'type':'string'},'documentNumber':{'type':'string'},'validUntil':{'type':'string','format':'date'}},'required':['documentType','documentNumber','validUntil'],'additionalProperties':False}
    fields[2]['schema']=person_schema
    fields[3]['schema']=person_schema
    for sensitive in fields:
        sensitive['sensitive']=True
        sensitive['readRoles']=['ADMIN','REVIEWER']
    matrix = [
        {'id':'contact-review','name':'联系资料核验','roles':['REVIEWER'],'triggerFields':['contact'],'distinctFromSubmitter':True},
        {'id':'identity-review','name':'身份与授权核验','roles':['REVIEWER'],'triggerFields':['identity','legalRepresentative','actualController','beneficialOwners'],'distinctFromSubmitter':True},
        {'id':'ownership-review','name':'控制关系与受益所有人核验','roles':['REVIEWER'],'triggerFields':['actualController','beneficialOwners'],'distinctFromSubmitter':True,'distinctFromPrevious':True}
    ]
    result = [{'id':'synthetic-customer-profile-change','version':VERSION,'name':'合成客户资料变更模板','definition':{**common,'fields':fields,'reviewStages':matrix}}]
    for identifier,name in [('materials-supplement','补件工单'),('materials-review','材料复核工单'),('contract-rectification','签前合同整改工单')]:
        result.append({'id':identifier,'version':VERSION,'name':name+'合成模板','definition':{'executionKind':'work_item','allowedPackageIds':package_ids,'allowSourceModes':['mock'],'requireCompleteEvidence':True,
            'fields':[{'name':'items','label':'事项清单','type':'array','required':True,'sensitive':True,'readRoles':['ADMIN','REVIEWER'],'schema':{'type':'array','items':{'type':'string'},'minItems':1,'maxItems':100},'requiredEvidenceKinds':['work-item-proof']},{'name':'assigneeRole','label':'处理角色','type':'string','required':True,'maxLength':100}],
            'reviewStages':[{'id':'work-review','name':'事项处理复核','roles':['REVIEWER'],'distinctFromSubmitter':True}], 'businessStatus':'SYNTHETIC_WORK_ITEM_NOT_EXTERNAL_BANK_RECEIPT'}})
    return result


def connections():
    common = {'sourceMode':'mock','provider':'banking-mock','dataVersion':VERSION,'tenants':['__TENANT__'],
              'allowedHosts':['__MOCK_HOST__'],'timeoutSeconds':3,'effect':'read','method':'GET',
              'inputSchema':{'type':'object'},'outputSchema':{'type':'object','required':['rows','sourceMode'],
              'properties':{'rows':{'type':'array','items':{'type':'object'}},'sourceMode':{'const':'mock'}}}}
    result=[]
    for resource in ['customers','accounts','facilities','products','rates','documents',
                     'transactions','relationships','collaterals','kyc_reviews','business_events']:
        result.append({'id':f'bank-{resource}-mock','name':'银行 Mock 统一业务快照 / '+resource,'adapter':'http','scope':'shared',
                       'config':{**deepcopy(common),'url':'__MOCK_BASE_URL__/v1/'+resource,'requestFields':['id','customerId']}})
    result.append({'id':'bank-effect-query-mock','name':'银行合成变更效果对账','adapter':'http','scope':'shared',
                   'config':{**deepcopy(common),'url':'__MOCK_BASE_URL__/v1/effects','requestFields':['idempotencyKey'],'outputSchema':{'type':'object','required':['status','sourceMode'],
                              'properties':{'status':{'enum':['APPLIED','NOT_FOUND']},'sourceMode':{'const':'mock'}}}}})
    result.append({'id':'bank-customer-update-mock','name':'银行合成客户资料受控变更','adapter':'http','scope':'shared',
                   'config':{**deepcopy(common),'url':'__MOCK_BASE_URL__/v1/customer-updates','method':'POST','effect':'write','idempotency':'required',
                             'requestFields':['customerId','expectedSourceVersion','changes','changeRequestId','templateDigest','approvalDigest','expectedRevision'],
                             'approvalPolicy':'human','requiresChangeControl':True,'writeGuarantees':{'atomicVersionCheck':True,'idempotency':True,'effectQuery':True},
                             'operationSpec':{'method':'POST','effect':'write','administratorVerified':True,'operationId':'syntheticCustomerUpdate'},
                             'outputSchema':{'type':'object','required':['receiptId','status','sourceMode','previousSourceVersion','sourceVersion','changeRequestId','templateDigest','approvalDigest','idempotencyKey'],
                                             'properties':{'status':{'const':'APPLIED'},'sourceMode':{'const':'mock'},'receiptId':{'type':'string'}}}}})
    return result


def main():
    packages = [build_package(*scenario) for scenario in SCENARIOS]
    files = {}
    for package in packages:
        path = ROOT/'packages'/(package['id']+'.json');save(path,package)
        files[path.relative_to(ROOT).as_posix()] = {'sha256':sha(path.read_bytes()),'goldenCases':len(package['tests'])}
    save(ROOT/'skills.json',{'id':'banking-foundation','version':VERSION,'classification':CLASSIFICATION,'skills':SHARED_SKILLS})
    save(ROOT/'rule_vectors.json',{'version':VERSION,'scope':'SCALAR_RULE_INPUT_VECTORS_ONLY_NOT_BUSINESS_CHAIN_ACCEPTANCE','executionStatus':'NOT_RUN','packages':{p['id']:p['tests'] for p in packages}})
    save(ROOT/'templates.json',{'templates':templates([p['id'] for p in packages]),'classification':CLASSIFICATION})
    save(ROOT/'connections.json',{'connections':connections(),'sourceMode':'mock','credentialEnvironment':'BANKING_MOCK_TOKEN'})
    save(ROOT/'manifest.json',{'id':'banking-applications','version':VERSION,'classification':CLASSIFICATION,'sourceMode':'mock','applications':files,
                             'sharedSkills':{'path':'skills.json','sha256':sha((ROOT/'skills.json').read_bytes())},
                             'templates':{'path':'templates.json','sha256':sha((ROOT/'templates.json').read_bytes())},
                             'connections':{'path':'connections.json','sha256':sha((ROOT/'connections.json').read_bytes())},
                             'ruleVectors':{'path':'rule_vectors.json','scope':'SCALAR_RULE_INPUTS_ONLY','sha256':sha((ROOT/'rule_vectors.json').read_bytes())},
                             'publicData':{'path':'public-data/sources.json','sha256':sha(PUBLIC_DATA_MANIFEST.read_bytes())},
                             'formalBankRulesIncluded':False,'formalGate':'approved templates, genuine evidence, source CAS/idempotency/effect query and application acceptance required'})
    print(json.dumps({'packages':len(packages),'goldenCases':sum(len(p['tests']) for p in packages),'sourceMode':'mock','status':'GENERATED_NOT_TESTED'}))


if __name__ == '__main__':
    main()
