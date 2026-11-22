"""Read the Skill's versioned visible HTML contract, without business/gold data."""
from datetime import date
from decimal import Decimal, InvalidOperation
import re

SCHEMA = 'bank-acceptance-report/v2'
FIELD_MAP = {
    'customer.customerName': ('applicantName', 'text'),
    'business.businessNo': ('applicationId', 'text'),
    'business.billAmount': ('billAmountMinor', 'amount'),
    'business.dueDate': ('maturityDate', 'date'),
    'business.marginAmount': ('marginDepositedMinor', 'amount'),
}


def visible_nodes(node):
    attrs = getattr(node, 'attrs', {})
    if (getattr(node, 'tag', '') in ('head', 'script', 'style', 'template') or 'hidden' in attrs
        or attrs.get('aria-hidden') == 'true'
        or re.search(r'(?:display\s*:\s*none|visibility\s*:\s*hidden)', attrs.get('style', ''), re.I)):
        return
    yield node
    for child in getattr(node, 'children', ()):
        if hasattr(child, 'attrs'): yield from visible_nodes(child)


def numeric(text):
    raw = re.sub(r'[,，\s]', '', text)
    raw = re.sub(r'(?:万元|元|分)$', '', raw)
    if not re.fullmatch(r'[-+]?[0-9]+(?:\.[0-9]+)?', raw): raise ValueError('not a stated number')
    value = Decimal(raw)
    if not value.is_finite(): raise ValueError('non-finite number')
    return value


def observation(node, kind):
    """A hidden value or metadata/display disagreement is not a report fact."""
    attrs, text = node.attrs, node.text().strip()
    state = attrs.get('data-state', 'available')
    if state not in ('available', 'decided'):
        return None, state == 'unknown', None
    raw = attrs.get('data-value')
    if raw is None or not text: return None, False, '字段缺少可核验的值或可见内容'
    try:
        if kind == 'amount':
            if attrs.get('data-currency') != 'CNY': raise ValueError('金额币种不是CNY或未声明')
            scale = {'分':1, '元':100, '万元':1000000}.get(attrs.get('data-unit'))
            if scale is None: raise ValueError('金额单位未声明')
            value, shown = numeric(raw), numeric(text)
            precision = attrs.get('data-precision')
            if precision is not None:
                if not re.fullmatch(r'[0-9]|1[0-2]', precision): raise ValueError('展示精度无效')
                same = value.quantize(Decimal(1).scaleb(-int(precision))) == shown
            else: same = value == shown
            if not same: raise ValueError('金额标识值与可见数字冲突')
            minor = value * scale
            if minor != minor.to_integral_value(): raise ValueError('金额无法精确表示为分')
            return int(minor), False, None
        if raw.strip() != text: raise ValueError('字段标识值与可见内容冲突')
        if kind == 'date': date.fromisoformat(raw)
        return raw.strip(), False, None
    except (InvalidOperation, ValueError) as error:
        return None, False, str(error)


def positive_risks(issue, config, phrases):
    """Normalize only explicitly reported issues, not absent checks or inputs."""
    title, evidence = issue['title'], issue['evidence']
    text = title + ' ' + evidence
    risks = set()
    custom = config.get('riskMap', {}).get(title)
    if custom: risks.add(custom)
    for code, values in phrases.items():
        if any(value in title for value in values): risks.add(code)
    for code, pattern in [
        ('BUSINESS_ABNORMAL', r'经营异常(?:记录)?\s*[：:]?\s*(?:有|是|存在|已纳入)'),
        ('SEVERE_DISHONESTY', r'严重违法失信(?:记录)?\s*[：:]?\s*(?:有|是|存在|已纳入)'),
        ('MAJOR_LITIGATION', r'重大未结诉讼(?:记录)?\s*[：:]?\s*(?:有|是|存在)'),
        ('CURRENT_OVERDUE', r'(?:存在当前逾期|征信存在当前逾期|当前逾期(?:记录)?\s*[：:]?\s*(?:有|是|存在))'),
        ('CREDIT_FUNDED_MARGIN', r'保证金资金来源\s*[：:]\s*(?:贷款|信贷)资金'),
        ('DISCOUNT_FUNDED_MARGIN', r'保证金资金来源\s*[：:]\s*贴现资金'),
        ('BILL_OVER_INVOICE', r'发票金额未覆盖汇票金额'),
    ]:
        if re.search(pattern, text): risks.add(code)
    if 'DISCOUNT_FUNDED_MARGIN' in risks and not re.search(r'保证金资金来源\s*[：:]\s*(?:贷款|信贷)资金', evidence):
        risks.discard('CREDIT_FUNDED_MARGIN')
    if '资产负债率' in title and 'R16' in issue['ruleIds']:
        risks.add('DEBT_RATIO_OVER_70' if issue['status'] == 'fail' else 'DEBT_RATIO_OVER_65')
    return risks


def parse_report_v2(root, config):
    from .report_html import (PHRASES, REPORT_FACTS_VERSION, merge_report_facts,
                              trade_amount_facts)
    nodes = list(visible_nodes(root))
    if not any(n.attrs.get('data-report-schema') == SCHEMA for n in nodes): return None
    visible = {id(n) for n in nodes}
    result = {'disposition':None, 'riskCodes':[], 'facts':{}, 'unknownFacts':[],
        'warning':None, 'riskListObservable':False, 'citations':[], 'recommendation':None,
        'issues':[], 'ruleResults':[], 'reportedCounts':{}, 'domainResults':[],
        'extractionMethod':'VISIBLE_CUSTOMER_REPORT_SECTIONS', 'parseWarnings':[],
        'factsParserVersion':REPORT_FACTS_VERSION, 'reportSchema':SCHEMA, 'factEvidence':{}}
    facts, unknown, warnings, evidence = result['facts'], result['unknownFacts'], result['parseWarnings'], result['factEvidence']
    values, object_values = {}, {'contract':{}, 'invoice':{}}
    actions = []
    for node in nodes:
        name = node.attrs.get('data-field', '')
        if name == 'conclusion.disposition':
            value, _, error = observation(node, 'text')
            if error: warnings.append('报告最终审核结论标识与可见内容冲突')
            actions.append(value)
        entry = FIELD_MAP.get(name)
        match = re.fullmatch(r'(contract|invoice)\.(.+)\.amount', name)
        if match:
            field = 'contractAmountMinor' if match[1] == 'contract' else 'invoiceAmountMinor'
            value, is_unknown, error = observation(node, 'amount')
            object_values[match[1]].setdefault(match[2], []).append((value, is_unknown, error, node))
        elif entry:
            field, kind = entry
            value, is_unknown, error = observation(node, kind)
            values.setdefault(field, []).append((value, is_unknown, error, node))
    for category, items in object_values.items():
        # Multiple contracts/invoices do not imply a total or a chosen primary.
        if len(items) == 1:
            values.setdefault('contractAmountMinor' if category == 'contract' else 'invoiceAmountMinor', []).extend(next(iter(items.values())))
    for field, observations in values.items():
        distinct = {(value,is_unknown) for value,is_unknown,_,_ in observations}
        errors = [error for _,_,error,_ in observations if error]
        if len(distinct) != 1 or errors:
            facts[field] = None
            warnings.append('报告同名事实存在冲突：' + field if len(distinct) != 1 else '报告字段不可核验：' + field + '；' + '；'.join(errors))
        else:
            facts[field], is_unknown = next(iter(distinct))
            if is_unknown: unknown.append(field)
        evidence[field] = [{'section':'HTML_V2_FIELD', 'field':node.attrs.get('data-field'), 'text':node.text(),
                            'value':value, 'state':node.attrs.get('data-state','available')} for value,_,_,node in observations]
    mapping = {'拒绝':'REJECT','通过':'PASS','放行':'PASS','退回补件':'SUPPLEMENT','补件':'SUPPLEMENT',
               '转人工复核':'MANUAL','转人工':'MANUAL','风险预警':'PASS', **config.get('dispositionMap',{})}
    if actions and len(set(actions)) == 1 and actions[0] is not None:
        result['disposition'] = mapping.get(actions[0])
    elif len(set(actions)) > 1: warnings.append('报告最终审核结论存在冲突')
    risk_codes, citations = set(), set()
    for table in root.find(cls='finding-table'):
        if id(table) not in visible: continue
        for tr in table.find(tag='tr'):
            if id(tr) not in visible: continue
            cells = [n.text() for n in tr.children if getattr(n,'tag',None)=='td' and id(n) in visible]
            if len(cells) != 6: continue
            ident, rule_column, severity, title, reason, recommendation = cells
            rule_ids = list(dict.fromkeys(re.findall(r'\bR\d+\b', rule_column)))
            attrs = tr.attrs
            if attrs.get('data-rule-ids'):
                stated = list(dict.fromkeys(re.findall(r'\bR\d+\b', attrs['data-rule-ids'])))
                if set(stated) != set(rule_ids): warnings.append('报告规则标识与可见规则编号冲突：'+ident)
            status = attrs.get('data-status') or ('warn' if ident.startswith('W-') else 'fail')
            issue = {'id':ident, 'severity':severity, 'title':title, 'evidence':reason,
                'recommendation':recommendation, 'ruleIds':rule_ids, 'missingFacts':[],
                'evidenceRefs':list(dict.fromkeys(re.findall(r'\b(?:FLOW|DEP|MARGIN|NC-PUR)-[A-Za-z0-9-]+',reason))),
                'source':'DELIVERED_REPORT', 'status':status, 'checkItemId':attrs.get('data-check-item-id')}
            result['issues'].append(issue)
            if status in ('fail','warn'): risk_codes.update(positive_risks(issue,config,PHRASES))
            for rid in rule_ids:
                result['ruleResults'].append({'ruleId':rid,'name':title,'result':'MATCHED',
                    'issueId':ident,'evidence':reason,'missingFacts':[],'evidenceRefs':issue['evidenceRefs'],
                    'recommendation':recommendation,'nodeId':None,'source':'DELIVERED_REPORT'})
            citations.update(rule_ids + issue['evidenceRefs'])
    for table in root.find(cls='domain-table'):
        if id(table) not in visible: continue
        for tr in table.find(tag='tr'):
            if id(tr) not in visible: continue
            cells=[n.text() for n in tr.children if getattr(n,'tag',None)=='td' and id(n) in visible]
            if len(cells)==5:result['domainResults'].append(dict(zip(('domain','scope','conclusion','evidence','issueRefs'),cells)))
    trade, trade_unknown, trade_warnings, trade_evidence = trade_amount_facts(result['domainResults'])
    merge_report_facts(result,trade,trade_unknown,trade_warnings)
    for field, rows in trade_evidence.items():evidence.setdefault(field,[]).extend(rows)
    text = root.text()
    for field, pattern in [
        ('marginDepositedMinor',r'应缴/实缴\s+[\d,]+(?:\.\d+)?\s*/\s*([\d,]+(?:\.\d+)?)\s*元'),
        ('marginFrozenMinor',r'冻结金额\s+([\d,]+(?:\.\d+)?)\s*元'),
    ]:
        numbers={int(numeric(v)*100) for v in re.findall(pattern,text) if (numeric(v)*100).to_integral_value()==numeric(v)*100}
        if len(numbers)==1:merge_report_facts(result,{field:next(iter(numbers))})
        elif numbers:merge_report_facts(result,{field:None},warnings=['报告同名事实存在冲突：'+field])
    dates=set(re.findall(r'营业执照有效期至\s*(\d{4}-\d{2}-\d{2})',text))
    if len(dates)==1:merge_report_facts(result,{'licenseExpiresOn':next(iter(dates))})
    for node in nodes:
        field={'indicators.debtRatio':'assetLiabilityRatioPct','indicators.fcfToDebt':'freeCashFlowToDebtPct'}.get(node.attrs.get('data-field'))
        if field and node.attrs.get('data-state')=='available' and node.attrs.get('data-basis')=='decimal':
            try:
                value=numeric(node.attrs['data-value'])*100
                shown=re.search(r'([-+]?[\d,]+(?:\.\d+)?)\s*%',node.text())
                if not shown:continue
                display=numeric(shown[1]);precision=max(0,-display.as_tuple().exponent)
                if value.quantize(Decimal(1).scaleb(-precision))!=display:
                    result['parseWarnings'].append('报告字段不可核验：'+field);continue
                merge_report_facts(result,{field:format(value,'f')})
            except (KeyError,ValueError,InvalidOperation):result['parseWarnings'].append('报告字段不可核验：'+field)
    result['riskCodes']=sorted(risk_codes);result['citations']=sorted(citations)
    result['warning']=actions==['风险预警'] or any(x['status']=='warn' for x in result['issues'])
    result['recommendation']='；'.join(x['recommendation'] for x in result['issues'] if x['recommendation']) or None
    result['parseWarnings']=list(dict.fromkeys(result['parseWarnings']+['报告只返回部分规则明细；汇总通过数不能推定为逐规则未命中证据']))
    return result
