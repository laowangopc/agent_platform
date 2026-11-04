"""Versioned pure functions transcribed from the supplied ontology declarations.

These are platform implementations, not executable code claimed to exist in the
original package. Declaration fingerprints prevent an unrelated FN-n from
silently receiving bank-specific semantics. No clock, network or model is used.
"""
from __future__ import annotations

from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
import hashlib
import json
from zoneinfo import ZoneInfo

VERSION = 'bank-declared-functions-v1'
DECLARATION_DIGESTS = {
    'FN-1': '296b3cebdeb4d30ab457c08766ad93c9e5813f76aa1a22b594c8856acf186805',
    'FN-2': '145970631a697de4c06a0e5d8064f78728a5941d5be7c04ecb6c17501b9290dd',
    'FN-3': '60d2e76f3b6e02018c34251a82fc5b34afb95ba1704bb10216596633b318b4d4',
    'FN-4': '4c4ea6ebac0e2948a4ba1f0f03849c7f215e925e04477d3da460985ec5789a53',
    'FN-5': '81b25403bc610d226e9f1c4ecedb88d94ca16165b1c6acdd5577ce6d96f166f6',
    'FN-6': 'c7d3c847e4c5099ede7c9345aef262734c29d88181b95c2f1000800ca8bfd1e2',
    'FN-7': '5d33c663605c7021818cf7140cf656ff2f7b98ac665021eaef713a797c34308c',
    'FN-8': 'c2c2164680fbc0d130f92e8f457e09c88fe721cee3263f57e12509f8258abe74',
    'FN-9': '93da91c2ea5ae2ff04e85dc1aa67e5b7959c227ea2e3bb90239cef3044c7a193',
    'FN-10': 'd3d6a7dddf949eae4cf0e6c99d5d2eff767b00c8eb9b71ff54fca3ac1eabc5be',
    'FN-11': '6b48e8cb9c8c61a555e67da5bd7e81db20aca03b3adfe8896ea8128f60991496',
    'FN-12': '4a84e0a9c6ae780a5e03816d65146324ca795c370b2e324d36b6efb2f437958f',
    'FN-13': '110381f58d90e2657f5a08947c73f393f2fd45f385b358ef00b41cb00cdc0cce',
    'FN-14': '27f534575bf7a02d678be004bcd253c82ea75e3c0720b0e518a0d262d05520f8',
}

# Paths backed by the original T-Box properties/links. Missing T-Box fields use
# an explicitly named functionInputs namespace, never a guessed business alias.
INPUT_PATHS = {
 'FN-1': {'合同买方':'tradeContract.buyerRef','合同卖方':'tradeContract.sellerRef',
          '发票销方':'invoice.sellerRef','发票购方':'invoice.buyerRef',
          '银承申请人':'acceptanceBusiness.applicantRef','银承收款人':'acceptanceBusiness.payeeRef'},
 'FN-2': {'合同签订日':'tradeContract.signDate','合同到期日':'tradeContract.contractExpiryDate',
          '营业执照到期日':'customer.licenseExpiryDate','业务日期':'acceptanceBusiness.businessDate','汇票到期日':'acceptanceBusiness.dueDate'},
 'FN-3': {'合同金额':'tradeContract.contractAmount','发票金额':'invoice.invoiceAmount','汇票金额':'acceptanceBusiness.billAmount'},
 'FN-4': {'合同金额':'tradeContract.contractAmount','累计开立银承金额':'acceptanceBusiness.cumulativeBillAmount'},
 'FN-5': {'保证金到账金额':'marginDeposit.depositAmount','汇票金额':'acceptanceBusiness.billAmount','保证金比例':'acceptanceBusiness.marginRatio'},
 'FN-6': {'委托有效期截止日':'authorizationLetter.authorizationExpiryDate','业务日期':'acceptanceBusiness.businessDate'},
 'FN-7': {'章程规定决议权限':'customer.charterAuthority','决议类型':'internalResolution.resolutionType','决议签署人':'internalResolution.signerName'},
 'FN-8': {'申请书签署日期':'acceptanceBusiness.applicationSignDate','业务日期':'acceptanceBusiness.businessDate','汇票到期日':'acceptanceBusiness.dueDate'},
 'FN-9': {'出票日':'acceptanceBusiness.draftIssueDate','基准日':'context.asOfDate'},
 'FN-10': {'单据日期':'tradeEvidence.evidenceDate','合同签订日':'tradeContract.signDate','发票开具日':'invoice.issueDate'},
 'FN-11': {'溯源手数':'marginDeposit.traceHands','最终资金来源':'marginDeposit.fundSource'},
 'FN-12': {'成立日期':'customer.establishedDate','基准日':'context.asOfDate'},
 'FN-13': {'债务增速':'financialStatement.debtGrowth','资产增速':'financialStatement.assetGrowth',
           '收入增速':'financialStatement.revenueGrowth','利润增速':'financialStatement.profitGrowth','现金流增速':'financialStatement.cashFlowGrowth'},
 'FN-14': {'是否有子公司':'customer.hasSubsidiary','并表报告已提供':'financialStatement.consolidatedReportProvided',
           '内部交易抵销干净':'financialStatement.internalTransactionClean'},
}
EXTRA_INPUTS = {'FN-9':['基准日'], 'FN-11':['溯源手数上限']}


def declaration_digest(declaration):
    body = {key: declaration.get(key) for key in ('name','signature','inputs','outputs','boundary')}
    return hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def supported(declaration):
    return DECLARATION_DIGESTS.get(declaration.get('functionId')) == declaration_digest(declaration)


def compile_mappings(functions, rules):
    """Record exact input paths and sourced constants as versioned configuration."""
    result = {}
    for function in functions:
        if not supported(function):
            continue
        fid = function['functionId']
        paths = {item['name']: INPUT_PATHS.get(fid, {}).get(item['name'],
                 'functionInputs.'+fid+'.'+item['name']) for item in function.get('inputs', [])}
        paths.update({name: INPUT_PATHS.get(fid, {}).get(name, 'functionInputs.'+fid+'.'+name)
                      for name in EXTRA_INPUTS.get(fid, [])})
        constants = {}
        # Values copied from the supplied source, not from platform defaults.
        if fid == 'FN-9':
            constants['候补期限天数'] = {'value':30,'source':'sources/低风险银承汇票判定口径补充.md#一、3','basis':'自汇票出票日起30天内'}
        for rule in rules:
            for param in rule.get('params', []):
                if fid == 'FN-10' and rule.get('id') == 'R49' and param.get('key') == '容差天数':
                    constants['容差天数'] = {'value':param['value'],'source':param.get('source'),'ruleId':'R49','parameter':'容差天数'}
                if fid == 'FN-11' and rule.get('id') == 'R50' and param.get('key') == '溯源手数上限':
                    constants['溯源手数上限'] = {'value':param['value'],'source':param.get('source'),'ruleId':'R50','parameter':'溯源手数上限'}
        result[fid] = {'implementationId': VERSION+'/'+fid, 'declarationDigest':declaration_digest(function),
                       'inputPaths':paths,'constants':constants,'outputPaths':function.get('outputs', []),
                       'source':'original functions.json boundary + T-Box properties/links + cited rule params',
                       'declaredStatus':function.get('status'),'platformImplemented':True}
    return result


class FunctionInputMissing(Exception):
    def __init__(self, names):
        self.names = names if isinstance(names, list) else [names]


def calendar(value,allow_long_term=False):
    if value == '长期':
        if allow_long_term:return date.max
        raise ValueError('只有有效期截止日可以使用长期，业务日/基准日/成立日必须明确')
    if not isinstance(value, str):
        raise ValueError('日期必须为ISO日期或带时区时间戳；长期有效可填写“长期”')
    if len(value) == 10:
        return date.fromisoformat(value)
    instant = datetime.fromisoformat(value.replace('Z','+00:00'))
    if instant.tzinfo is None:
        raise ValueError('时间戳必须显式携带时区')
    return instant.astimezone(ZoneInfo('Asia/Shanghai')).date()


def number(value):
    if isinstance(value, bool):
        raise ValueError('数值输入不能使用布尔值')
    result = Decimal(str(value))
    if not result.is_finite():
        raise ValueError('数值必须为有限值')
    return result


def compute(fid, values):
    """Compute using explicit values only; None represents unknown, never False."""
    def require(*names):
        absent = [name for name in names if name not in values or values[name] is None or isinstance(values[name],str) and not values[name].strip()]
        if absent:
            raise FunctionInputMissing(absent)
        return [values[name] for name in names]
    def dates(*names): return [calendar(value,name in {'合同到期日','营业执照到期日','委托有效期截止日'}) for name,value in zip(names,require(*names))]
    def numbers(*names): return [number(value) for value in require(*names)]
    if fid == 'FN-1':
        a,b,c,d,e,f,g = require('合同买方','合同卖方','发票销方','发票购方','银承申请人','银承收款人','票据出票人')
        if not all(isinstance(value,str) for value in (a,b,c,d,e,f,g)):
            raise ValueError('主体必须是明确的字符串标识')
        return a==e and b==f and c==g and d==f
    if fid == 'FN-2':
        signed,expiry,license_expiry,business,due = dates('合同签订日','合同到期日','营业执照到期日','业务日期','汇票到期日')
        return signed < business <= expiry and license_expiry > due
    if fid == 'FN-3':
        contract,invoice,bill=numbers('合同金额','发票金额','汇票金额'); return contract >= invoice >= bill
    if fid == 'FN-4':
        contract,cumulative=numbers('合同金额','累计开立银承金额'); return contract >= cumulative
    if fid == 'FN-5':
        actual,bill,percent=numbers('保证金到账金额','汇票金额','保证金比例'); return actual >= bill*percent/Decimal(100)
    if fid == 'FN-6':
        expiry,business=dates('委托有效期截止日','业务日期'); return business <= expiry
    if fid == 'FN-7':
        authority,=require('章程规定决议权限')
        # Person names cannot establish institutional authority by fuzzy text matching.
        if '决议类型' not in values or '决议签署人' not in values:
            raise FunctionInputMissing([name for name in ('决议类型','决议签署人') if name not in values])
        kind,signer=values['决议类型'],values['决议签署人']
        if kind in (None,'') or signer in (None,''): return False
        institutions={'董事会决议':'董事会','股东会决议':'股东会','法定代表人决定':'法定代表人','执行董事决定':'执行董事'}
        allowed={'董事会或股东会决议':{'董事会','股东会'},'董事会决议':{'董事会'},'股东会决议':{'股东会'},
                 '法定代表人决定':{'法定代表人'},'执行董事决定':{'执行董事'}}.get(authority)
        if allowed is None: raise FunctionInputMissing('章程中可明确识别的决议权限角色')
        role=institutions.get(kind)
        if role is None or role not in allowed: return False
        if signer in {'董事会','股东会','法定代表人','执行董事'}: return signer == role
        expected=values.get('章程要求签署人')
        if expected is None or expected=='' or expected==[]: raise FunctionInputMissing('章程要求签署人（签署人为个人姓名时必须提供）')
        if not isinstance(expected,(str,list)): raise ValueError('章程要求签署人须为明确姓名或姓名列表')
        return signer in expected if isinstance(expected,list) else signer==expected
    if fid == 'FN-8':
        signed,business,due=dates('申请书签署日期','业务日期','汇票到期日'); return signed <= business < due
    if fid == 'FN-9':
        issued,=dates('出票日')
        if '补交日' not in values: raise FunctionInputMissing('补交日（未补交请显式传null）')
        if values['补交日'] not in (None,''):
            calendar(values['补交日']); return False
        baseline,=dates('基准日'); days,=numbers('候补期限天数')
        if days < 0 or days != days.to_integral_value(): raise ValueError('候补期限须为非负整数天')
        return Decimal((baseline-issued).days) > days
    if fid == 'FN-10':
        actual,signed,invoiced=dates('单据日期','合同签订日','发票开具日'); tolerance,=numbers('容差天数')
        if tolerance < 0 or tolerance != tolerance.to_integral_value(): raise ValueError('容差须为非负整数天')
        return signed-timedelta(days=int(tolerance)) <= actual <= invoiced+timedelta(days=int(tolerance))
    if fid == 'FN-11':
        steps,limit=numbers('溯源手数','溯源手数上限'); account,source=require('穿透账户性质','最终资金来源')
        if steps < 0 or limit < 0 or steps != steps.to_integral_value() or limit != limit.to_integral_value():
            raise ValueError('溯源手数和上限须为非负整数')
        if source not in {'自有资金','信贷资金','贴现资金','理财资金','其他','关联方划转'}:
            raise FunctionInputMissing('可明确识别的最终资金来源类别')
        return steps <= limit and account in {'企业同名自有账户','非关联方经营账户'} and source not in {'信贷资金','贴现资金','理财资金'}
    if fid == 'FN-12':
        established,baseline=dates('成立日期','基准日')
        if baseline < established: raise FunctionInputMissing('不早于成立日期的基准日')
        return (baseline.year-established.year)*12+baseline.month-established.month-(baseline.day < established.day)
    if fid == 'FN-13':
        debt,assets,revenue,profit,cash=numbers('债务增速','资产增速','收入增速','利润增速','现金流增速')
        return debt <= assets and revenue <= profit and cash >= profit and debt <= revenue
    if fid == 'FN-14':
        subsidiary,provided,clean=require('是否有子公司','并表报告已提供','内部交易抵销干净')
        if not all(isinstance(value,bool) for value in (subsidiary,provided,clean)): raise ValueError('并表输入须为布尔值')
        return not subsidiary or provided and clean
    raise ValueError('No installed implementation for function')
