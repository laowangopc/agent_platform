"""银承汇票业务审核报告装配器：业务数据 JSONL → report-data.json → HTML。

用法：
    python3 generate_report.py --business "<业务编号>" --data "<业务数据路径>" [--run-id "<本次请求标识>"]
    python3 generate_report.py --customer "<企业全名>" [--run-id "<本次请求标识>"]

业务数据可用 --data/--instances 或环境变量 BANK_ACCEPTANCE_DATA（兼容
BANK_ACCEPTANCE_INSTANCES）指定；文件可为 .json/.jsonl 明文或 .gz 压缩件（无损解压），
"-" 表示从标准输入读。脚本不扫描目录。输出固定为 outputs/<runId>/ 下三件：
报告 HTML、report-data.json、report-manifest.json。
"""
import argparse
import gzip
import hashlib
import json
import os
import re
import sys
import tempfile
sys.dont_write_bytecode = True
from datetime import date, datetime
from pathlib import Path
from zoneinfo import ZoneInfo
BUSINESS_TZ = ZoneInfo('Asia/Shanghai')
INPUT_ISSUES = []
BASE = Path(__file__).resolve().parent.parent
CHECKITEMS = BASE / 'references' / 'checkitems.json'
MATERIAL_TEMPLATE = BASE / 'references' / 'materials.template.json'
DEFAULT_INSTANCES = None
DEFAULT_RULE_LIB = 'bank-acceptance v1.1.1-candidate'
SKILL_NAME = 'bank-acceptance-review'
SKILL_VERSION = 'v1.5.4-candidate'
ONTOLOGY_ID = 'bank_acceptance'
ONTOLOGY_VERSION = 'v1.1.1-candidate'
DEFAULT_MATERIAL_STATUS = {'营业执照': 'unknown', '法定代表人身份证明': 'unknown', '开户许可证/基本存款账户信息': 'unknown', '征信报告': 'unknown', '涉诉/失信/经营异常查询': 'unknown', '公司章程': 'unknown', '银行承兑汇票申请书': 'unknown', '董事会/股东会决议': 'unknown', '授权委托书': 'unknown', '近三年审计报告及财务报表': 'unknown', '最近一期财务报表': 'unknown', '商品/劳务交易合同（含商品明细）': 'unknown', '增值税发票': 'unknown', '交付佐证（送货单/入库单/验收单等）': 'unknown', '保证金缴存凭证、资金来源说明与流水、专户协议': 'unknown'}
DOMAINS_FILE = BASE / 'references' / 'domains.json'

def load_domains():
    data = json.loads(DOMAINS_FILE.read_text(encoding='utf-8'))
    return data['domains']
DATE_ONLY = re.compile('^\\d{4}-\\d{2}-\\d{2}$')

def event_date(value, field=None):
    """解释业务日期/时间戳，返回 (date|None, 说明|None)。

    - YYYY-MM-DD：直接取日期；
    - 带时区 ISO 8601（+08:00 / Z 等）：换算到业务时区 Asia/Shanghai 后取日期；
    - 无时区时间戳：无法确定业务日，返回 (None, "缺少时区")，不按服务器时区猜；
    - 空值：视为缺失，返回 (None, None)；
    - 非法值：返回 (None, "非法/无法解析")。
    """
    if value in (None, ''):
        return (None, None)
    text = str(value).strip()
    if not text:
        return (None, None)
    if DATE_ONLY.match(text):
        try:
            return (date.fromisoformat(text), None)
        except ValueError:
            return (None, f'非法日期 {text}')
    try:
        moment = datetime.fromisoformat(text.replace('Z', '+00:00'))
    except ValueError:
        return (None, f'无法解析的日期/时间戳 {text}')
    if moment.tzinfo is None:
        return (None, f'时间戳缺少时区，无法确定业务日：{text}')
    return (moment.astimezone(BUSINESS_TZ).date(), None)

def parse_date(value, field=None):
    """严格取日期：无法解析即抛出带字段名的 ValueError（调用方应先用 event_date 判空）。"""
    parsed, issue = event_date(value, field)
    if issue:
        raise ValueError(f"{(field + '：' if field else '')}{issue}")
    if parsed is None:
        raise ValueError(f"{(field + '：' if field else '')}日期缺失")
    return parsed

def record_issue(field, value, reason, affected=None):
    """记录输入问题：字段路径、原始值、原因、受影响检查项；同一字段同一原因合并 affected。"""
    plain_value = value if isinstance(value, (str, int, float, type(None))) else str(value)
    for entry in INPUT_ISSUES:
        if entry['field'] == field and entry['value'] == plain_value and (entry['reason'] == reason):
            for item in affected or []:
                if item not in entry['affected']:
                    entry['affected'].append(item)
            return entry
    entry = {'field': field, 'value': plain_value, 'reason': reason, 'affected': list(affected or [])}
    INPUT_ISSUES.append(entry)
    return entry

def reset_issues():
    INPUT_ISSUES.clear()

def money(value):
    if value is None:
        return '待补'
    return f'{value:,.0f}'

def pct(value):
    if value is None:
        return '待补'
    x = value * 100
    if abs(x - 100) < 1e-09:
        return '100%'
    return f'{x:.2f}%'

def ratio(value):
    if value is None:
        return '待补'
    return f'{value:.2f}'

def text_or(value):
    """文本字段缺失时统一显示“待补”，不要打印 None。"""
    return value if value not in (None, '') else '待补'

def divide(numerator, denominator):
    """除数为 0 或任一为空时返回 None（对应检查项留空），不抛 ZeroDivisionError。"""
    if numerator is None or denominator in (None, 0):
        return None
    return numerator / denominator

def text_field(field, label, value):
    state = 'available' if value not in (None, '') else 'missing'
    return {'field': field, 'label': label, 'kind': 'text', 'value': value if state == 'available' else None, 'display': text_or(value), 'state': state}

def date_field(field, label, value):
    parsed, issue = event_date(value, field)
    if issue or parsed is None:
        return {'field': field, 'label': label, 'kind': 'date', 'value': None, 'display': '待补', 'state': 'invalid' if issue else 'missing', 'raw': value, 'issue': issue, 'timezone': 'Asia/Shanghai'}
    return {'field': field, 'label': label, 'kind': 'date', 'value': parsed.isoformat(), 'display': parsed.isoformat(), 'state': 'available', 'timezone': 'Asia/Shanghai'}

def amount_field(field, label, value, currency='CNY', unit='元', precision=0, state_if_missing='missing'):
    if value is None:
        return {'field': field, 'label': label, 'kind': 'amount', 'value': None, 'display': '待补', 'state': state_if_missing, 'currency': currency, 'unit': unit, 'precision': precision}
    return {'field': field, 'label': label, 'kind': 'amount', 'value': round(float(value), 2), 'display': money(value), 'state': 'available', 'currency': currency, 'unit': unit, 'precision': precision}

def number_field(field, label, value, unit=''):
    if value is None:
        return {'field': field, 'label': label, 'kind': 'number', 'value': None, 'display': '待补', 'state': 'missing', 'unit': unit}
    return {'field': field, 'label': label, 'kind': 'number', 'value': value, 'display': f'{value}', 'state': 'available', 'unit': unit}

def ratio_field(field, label, value):
    if value is None:
        return {'field': field, 'label': label, 'kind': 'ratio', 'value': None, 'display': '待补', 'state': 'uncomputable', 'basis': 'decimal'}
    return {'field': field, 'label': label, 'kind': 'ratio', 'value': round(float(value), 6), 'display': pct(value), 'state': 'available', 'basis': 'decimal'}

def resolve(ctx, path):
    if isinstance(path, (int, float, bool)):
        return path
    if not isinstance(path, str):
        return None
    cur = ctx
    for part in path.split('.'):
        if isinstance(cur, dict) and part in cur:
            cur = cur[part]
        else:
            return None
    return cur

def fmt(template, ctx):
    if not template:
        return ''

    def repl(match):
        prefix = (match.group(1) or '').rstrip(':')
        path = match.group(2)
        value = resolve(ctx, path)
        if value is None:
            return '待补'
        if prefix == 'money' and isinstance(value, (int, float)):
            return money(value)
        if prefix == 'pct' and isinstance(value, (int, float)):
            return pct(value)
        if prefix == 'ratio' and isinstance(value, (int, float)):
            return ratio(value)
        if prefix == 'label':
            return '有' if value else '无'
        if prefix == 'count':
            return str(value)
        return str(value)
    return re.sub('\\{(\\w+:)?([\\w.]+)\\}', repl, template)

def to_number(value, ctx):
    if isinstance(value, (int, float)):
        return float(value)
    if isinstance(value, str):
        resolved = resolve(ctx, value)
        if isinstance(resolved, (int, float)):
            return float(resolved)
        try:
            return float(value)
        except ValueError:
            return None
    return None

def compare(value, op, target):
    if op == '>':
        return value > target
    if op == '>=':
        return value >= target
    if op == '<':
        return value < target
    if op == '<=':
        return value <= target
    if op == '==':
        return value == target
    if op == '!=':
        return value != target
    raise ValueError(f'不支持的比较符：{op}')

def read_input(path):
    """读原始字节：文件或 stdin。"""
    if path == '-':
        return sys.stdin.buffer.read()
    return Path(path).read_bytes()

def decode_input(raw):
    """无损解压 + 解码：gzip 魔数自动识别，UTF-8（容忍 BOM）。"""
    if raw[:2] == b'\x1f\x8b':
        raw = gzip.decompress(raw)
    return raw.decode('utf-8-sig')

def load_source(path):
    """一次装箱输入：整份 JSON（单客户对象/数组）优先，读不了再按 NDJSON/JSONL 逐行解析。

    path 为 "-" 时从标准输入读；文件可以是 .json/.jsonl 明文，也可以是 .gz 压缩件
    （无损，字节级可还原，不删任何字段）。
    返回 (rows, input_meta)；input_meta 记录原始字节数与解码后文本的 sha256。
    """
    raw = read_input(path)
    text = decode_input(raw)
    meta = {'input': path, 'inputBytes': len(raw), 'inputSha256': hashlib.sha256(text.encode('utf-8')).hexdigest()}
    head = text.lstrip()[:1]
    if head in ('{', '['):
        try:
            data = json.loads(text)
        except ValueError:
            data = None
        if isinstance(data, dict):
            return ([data], meta)
        if isinstance(data, list):
            return ([row for row in data if isinstance(row, dict)], meta)
    rows = []
    line_no = 0
    for line in text.splitlines():
        line_no += 1
        line = line.strip()
        if not line:
            continue
        try:
            rows.append(json.loads(line))
        except ValueError as exc:
            raise SystemExit(f'业务数据解析失败：{path} 第 {line_no} 行不是合法 JSON（{exc.msg}）；请检查文件是 JSON、NDJSON 还是 gzip')
    return (rows, meta)

def find_case(rows, business_no):
    for row in rows:
        for business in row.get('acceptanceBusinesses') or []:
            if business.get('businessNo') == business_no:
                return (row, business)
    raise SystemExit(f'未找到业务编号 {business_no} 的业务数据')

def find_case_by_customer(rows, customer_name):
    matches = [(row, business) for row in rows if row.get('customerName') == customer_name for business in row.get('acceptanceBusinesses') or []]
    if not matches:
        raise SystemExit(f'未找到企业名称 {customer_name} 的业务数据')
    if len(matches) > 1:
        candidates = '、'.join((str(business.get('businessNo') or '未编号') for _, business in matches))
        raise SystemExit(f'企业名称 {customer_name} 命中多笔业务：{candidates}；请改用 --business 指定业务编号')
    return matches[0]

def select_case(rows, business_no=None, customer_name=None):
    """单笔装箱数据可省略选择参数；多笔时明确列候选，不替用户选。"""
    if business_no:
        return find_case(rows, business_no)
    if customer_name:
        return find_case_by_customer(rows, customer_name)
    cases = [(row, business) for row in rows for business in row.get('acceptanceBusinesses') or []]
    if len(cases) == 1:
        return cases[0]
    if not cases:
        raise SystemExit('业务数据中没有任何 acceptanceBusinesses 条目')
    numbers = '、'.join((str(business.get('businessNo') or '未编号') for _, business in cases[:20]))
    raise SystemExit(f'业务数据包含 {len(cases)} 笔业务，请用 --business 指定：{numbers}')

def pick_statements(financials):
    latest = None
    for statement in financials:
        if statement.get('statementDate'):
            if latest is None or statement['statementDate'] > latest['statementDate']:
                latest = statement
    if latest is None:
        for statement in financials:
            if statement.get('fiscalYear'):
                if latest is None or statement['fiscalYear'] > latest['fiscalYear']:
                    latest = statement
    prior = None
    for statement in financials:
        if statement.get('fiscalYear'):
            if prior is None or statement['fiscalYear'] > prior['fiscalYear']:
                prior = statement
    industry = None
    for statement in financials:
        if 'capacityUtilization' in statement:
            industry = statement
    return (latest, prior, industry)

def compute_indicators(customer, business, financials):
    latest, prior, industry = pick_statements(financials)
    if not latest:
        raise SystemExit('台账中缺少可用财务报表')
    industry = industry or {}
    required = {'最新报表·总资产': latest.get('totalAssets'), '最新报表·总负债': latest.get('totalLiabilities'), '最新报表·净资产': latest.get('equityTotal'), '最新报表·流动资产': latest.get('currentAssetsTotal'), '最新报表·流动负债': latest.get('currentLiabilitiesTotal'), '最新报表·货币资金': latest.get('cashBalance'), '最新报表·存货': latest.get('inventory'), '最新报表·营业利润': latest.get('operatingProfit'), '最新报表·利息费用': latest.get('interestExpense'), '最新报表·营业收入': latest.get('revenue'), '最新报表·营业成本': latest.get('operatingCost'), '最新报表·经营现金流': latest.get('operatingCashFlowNet'), '最新报表·有息债务': latest.get('interestBearingDebt')}
    missing = [name for name, value in required.items() if value in (None, '')]
    if missing:
        raise SystemExit('数据不足以计算审核指标，缺少：' + '、'.join(missing) + '；请补齐后重试（缺事实不臆造）')
    total_assets = latest['totalAssets']
    total_liabilities = latest['totalLiabilities']
    equity = latest['equityTotal']
    current_assets = latest['currentAssetsTotal']
    current_liabilities = latest['currentLiabilitiesTotal']
    cash = latest['cashBalance']
    inventory = latest['inventory']
    operating_profit = latest['operatingProfit']
    interest_expense = latest['interestExpense']
    revenue = latest['revenue']
    operating_cost = latest['operatingCost']
    operating_cash = latest['operatingCashFlowNet']
    interest_debt = latest['interestBearingDebt']
    capex = latest.get('capex') or 0
    asset_impairment = latest.get('assetImpairment') or 0
    related_party_revenue = latest.get('relatedPartyRevenue') or 0
    goodwill = latest.get('goodwill') or 0
    deferred_tax = latest.get('deferredTaxAsset') or 0
    long_term_prepaid = latest.get('longTermPrepaid') or 0
    due_date, due_issue = event_date(business.get('dueDate'), 'business.dueDate')
    if due_issue:
        record_issue('business.dueDate', business.get('dueDate'), due_issue, ['A01', '时间逻辑校验'])
    license_long_term = bool(customer.get('licenseLongTerm'))
    license_days = None
    if license_long_term:
        license_days = None
    else:
        license_expiry, license_issue = event_date(customer.get('licenseExpiryDate'), 'customer.licenseExpiryDate')
        if license_issue:
            record_issue('customer.licenseExpiryDate', customer.get('licenseExpiryDate'), license_issue, ['A01'])
        if license_expiry is None and customer.get('licenseExpiryDate') in (None, ''):
            record_issue('customer.licenseExpiryDate', None, '证照有效期缺失', ['A01'])
        if license_expiry is not None and due_date is not None:
            license_days = (license_expiry - due_date).days
    fcf = operating_cash - capex
    indicators = {'currentRatio': divide(current_assets, current_liabilities), 'quickRatio': divide(current_assets - inventory, current_liabilities), 'cashRatio': divide(cash, current_liabilities), 'debtRatio': divide(total_liabilities, total_assets), 'equityDebtRatio': divide(total_liabilities, equity), 'tangibleDebtRatio': divide(total_liabilities, equity - goodwill), 'equityMultiplier': divide(total_assets, equity), 'operatingCashFlowNet': operating_cash, 'interestCoverage': divide(operating_profit + interest_expense, interest_expense), 'grossMargin': divide(revenue - operating_cost, revenue), 'impairmentRatio': divide(asset_impairment, operating_profit), 'relatedPartyRevenueRatio': divide(related_party_revenue, revenue), 'invalidAssetRatio': divide(deferred_tax + long_term_prepaid + goodwill, total_assets), 'fcfToDebt': divide(fcf, interest_debt), 'longTermEquityRatio': divide(latest.get('longTermEquityInvestment') or 0, equity), 'licenseDaysToDue': license_days, 'licenseLongTerm': license_long_term, 'licenseValid': True if license_long_term else None if license_days is None else license_days > 0, 'managementChangeCount': industry.get('managementChangeCount', 0)}
    industry['grossMargin'] = industry.get('grossMargin', 0.29)
    return (indicators, industry, latest, prior)

def compute_derived(customer, latest, audit, industry):
    """按标准口径派生本体决策规则所需的事实；口径在报告中注明。"""
    financials = [s for s in customer.get('financialStatements') or [] if s.get('fiscalYear')]
    financials.sort(key=lambda s: s['fiscalYear'])
    prev = financials[-2] if len(financials) >= 2 else None
    audit = audit or (financials[-1] if financials else None)
    derived = {}
    if audit and audit.get('depreciationAmortization') is not None:
        ebitda = (audit.get('operatingProfit') or 0) + audit['depreciationAmortization'] + (audit.get('interestExpense') or 0)
        leverage = divide(audit.get('interestBearingDebt'), ebitda)
        if leverage is not None:
            derived['netLeverage'] = leverage
    if latest.get('currentLiabilitiesTotal'):
        buffer = divide(latest.get('cashBalance'), latest['currentLiabilitiesTotal'])
        if buffer is not None:
            derived['liquidityBuffer'] = buffer
    if latest.get('interestBearingDebt'):
        coverage = divide(latest.get('operatingCashFlowNet'), latest['interestBearingDebt'])
        if coverage is not None:
            derived['debtServiceCoverage'] = coverage

    def period_days(statement):
        if statement.get('statementDate'):
            start = date(int(statement['statementDate'][:4]), 1, 1)
            return max((parse_date(statement['statementDate']) - start).days, 1)
        return 365

    def cycle(statement):
        days = period_days(statement)
        revenue = statement.get('revenue') or 0
        cost = statement.get('operatingCost') or 0
        if not revenue or not cost:
            return None
        dso = statement.get('accountsReceivable', 0) / revenue * days
        dio = statement.get('inventory', 0) / cost * days
        dpo = statement.get('accountsPayable', 0) / cost * days
        return (dso, dio, dso + dio - dpo)
    if audit and latest is not audit:
        base = cycle(audit)
        cur = cycle(latest)
        if base and cur:
            derived['dsoChange'] = cur[0] - base[0]
            derived['dioChange'] = cur[1] - base[1]
            derived['cccChange'] = cur[2] - base[2]
    if audit and prev:

        def growth(key):
            base = prev.get(key) or 0
            return audit.get(key, 0) / base - 1 if base else None
        g_asset, g_liab = (growth('totalAssets'), growth('totalLiabilities'))
        g_rev, g_profit = (growth('revenue'), growth('netProfit'))
        g_cash = growth('operatingCashFlowNet')
        if None not in (g_asset, g_liab, g_rev, g_profit, g_cash):
            derived['fourMatchesCompliant'] = g_liab <= g_asset and g_rev >= g_asset and (g_profit >= g_rev) and (g_cash >= g_profit)
    if audit and audit.get('netProfit'):
        derived['nonOperatingIncomeRatio'] = audit.get('nonRecurringGains', 0) / audit['netProfit']
    return derived

def build_chain(margin):
    flows = sorted(margin.get('marginFlows') or [], key=lambda f: f.get('tradeDate', ''))
    return ' → '.join((f"{f['tradeDate']} {f['fundNature']} {money(f['flowAmount'])} 元（{f['flowNo']}）" for f in flows))
MATERIAL_STATUS_LABELS = {'received': '已收到', 'partial': '部分收到', 'missing': '缺失', 'unknown': '未知'}
MATERIAL_STATE = {'已收到': 'received', '部分收到': 'partial', '缺失': 'missing', '未知': 'unknown'}
REPORT_SCHEMA = 'bank-acceptance-report/v2'

def material_labels():
    try:
        data = json.loads(MATERIAL_TEMPLATE.read_text(encoding='utf-8'))
        return list((data.get('status') or {}).keys())
    except Exception:
        return []

def with_material_categories(materials):
    """--materials 只给 status 时，按模板 15 类补齐表格行，避免“0 类资料”。"""
    if materials.get('categories'):
        return materials
    status = materials.get('status') or {}
    materials['categories'] = [{'label': label, 'items': label, 'status': MATERIAL_STATUS_LABELS.get(status.get(label, 'unknown'), '未知'), 'missing': [label] if status.get(label) == 'missing' else [], 'missingCount': 1 if status.get(label) == 'missing' else 0, 'related': [], 'detail': '按材料清单状态判定'} for label in material_labels()]
    return materials

def load_materials(path):
    if path:
        data = json.loads(Path(path).read_text(encoding='utf-8'))
        data.setdefault('status', {})
        data.setdefault('categories', [])
        data.setdefault('report', {})
        return data
    return {'status': dict(DEFAULT_MATERIAL_STATUS), 'categories': [], 'report': {}}

def build_context(customer, business, materials):
    contracts = business.get('tradeContracts') or []
    contract = contracts[0] if contracts else {}
    invoices = contract.get('invoices') or []
    evidences = contract.get('evidences') or []
    resolution = business.get('internalResolution') or {}
    auth = business.get('authorizationLetter') or {}
    margin = business.get('marginDeposit') or {}
    guarantee = business.get('guarantee') or {}
    group = business.get('groupRelation') or {}
    counterparties = customer.get('counterparties') or []
    counterparty = counterparties[0] if counterparties else {}
    financials = customer.get('financialStatements') or []
    audit = None
    for statement in financials:
        if '审计' in (statement.get('statementType') or '') and statement.get('fiscalYear'):
            if audit is None or statement['fiscalYear'] > audit['fiscalYear']:
                audit = statement
    indicators, industry, latest, prior = compute_indicators(customer, business, financials)
    derived = compute_derived(customer, latest, audit, industry)
    if not margin.get('fundSource'):
        natures = [f.get('fundNature', '') for f in margin.get('marginFlows') or []]
        if any(('贷款' in n or '信贷' in n for n in natures)):
            margin['fundSource'] = '信贷资金'
        elif any(('贴现' in n for n in natures)):
            margin['fundSource'] = '贴现资金'
        elif any(('关联' in n for n in natures)):
            margin['fundSource'] = '关联方划转'
        else:
            margin['fundSource'] = '自有资金'
    margin.setdefault('abnormalInflow', '待补')
    margin['method'] = guarantee.get('guaranteeType', '待补')
    auth_expiry, auth_issue = event_date(auth.get('authorizationExpiryDate'), 'auth.authorizationExpiryDate')
    sign_date, sign_issue = event_date(business.get('applicationSignDate'), 'business.applicationSignDate')
    if auth_issue:
        record_issue('auth.authorizationExpiryDate', auth.get('authorizationExpiryDate'), auth_issue, ['内部授权'])
    if sign_issue:
        record_issue('business.applicationSignDate', business.get('applicationSignDate'), sign_issue, ['内部授权'])
    auth['validUntilBusiness'] = auth_expiry >= sign_date if auth_expiry and sign_date else None
    ctx = {'customer': customer, 'business': business, 'resolution': resolution, 'auth': auth, 'contract': contract, 'invoice': invoices[0] if invoices else {}, 'evidence': evidences[0] if evidences else {}, 'margin': margin, 'guarantee': guarantee, 'group': group, 'counterparty': counterparty, 'financial': latest, 'financials': financials, 'audit': audit or {}, 'industry': industry, 'indicators': indicators, 'derived': derived, 'materials': materials, 'marginChain': build_chain(margin)}
    return ctx

def custom_material_completeness(ctx, item):
    status = ctx['materials'].get('status') or {}
    received = sum((1 for value in status.values() if value == 'received'))
    total = len(status) or 15
    ctx['indicators']['materialCompleteness'] = received
    if received >= total:
        return {'status': 'pass', 'risk': 'info'}
    return {'status': 'warn', 'risk': 'medium'}

def custom_margin_source(ctx, item):
    fund_source = ctx['margin'].get('fundSource')
    if fund_source in ('信贷资金', '贴现资金', '关联方划转'):
        ctx['margin']['fundSource'] = fund_source
        return {'status': 'fail', 'risk': 'high'}
    return {'status': 'pass', 'risk': 'info'}

def custom_margin_flow_days(ctx, item):
    margin = ctx['margin']
    flows = margin.get('marginFlows') or []
    if not flows or not margin.get('arrivalDate'):
        return {'status': 'pending', 'risk': 'info'}
    arrival, arrival_issue = event_date(margin.get('arrivalDate'), 'margin.arrivalDate')
    if arrival_issue:
        record_issue('margin.arrivalDate', margin.get('arrivalDate'), arrival_issue, ['W-02'])
    flow_dates = []
    for flow in flows:
        parsed, issue = event_date(flow.get('tradeDate'), 'margin.marginFlows[].tradeDate')
        if issue or parsed is None:
            record_issue('margin.marginFlows[].tradeDate', flow.get('tradeDate'), issue or '流水日期缺失', ['W-02'])
            return {'status': 'pending', 'risk': 'info'}
        flow_dates.append(parsed)
    if arrival is None:
        return {'status': 'pending', 'risk': 'info'}
    earliest = min(flow_dates)
    natures = [f.get('fundNature', '') for f in flows]
    has_credit = any(('贷款' in n or '信贷' in n or '贴现' in n for n in natures))
    days = (arrival - earliest).days
    if has_credit and 0 <= days <= 3:
        margin['abnormalInflow'] = '是'
        return {'status': 'warn', 'risk': 'medium'}
    margin['abnormalInflow'] = '否'
    return {'status': 'pass', 'risk': 'info'}

def custom_gross_margin(ctx, item):
    gross_margin = ctx['indicators'].get('grossMargin')
    if gross_margin is None:
        return {'status': 'pending', 'risk': 'info'}
    benchmark = ctx['industry'].get('grossMargin', 0.29) * 1.5
    if gross_margin <= benchmark:
        return {'status': 'pass', 'risk': 'info'}
    return {'status': 'warn', 'risk': 'low'}

def _t_subject_contract(ctx):
    contract = ctx['contract'] or {}
    if not contract.get('buyerName') or not contract.get('sellerName'):
        return None
    return contract.get('buyerName') == ctx['customer'].get('customerName') and contract.get('sellerName') == ctx['business'].get('payeeName')

def _t_subject_invoice(ctx):
    invoice = ctx['invoice'] or {}
    if not invoice.get('buyerName') or not invoice.get('sellerName'):
        return None
    return invoice.get('sellerName') == ctx['business'].get('payeeName') and invoice.get('buyerName') == ctx['customer'].get('customerName')

def _t_settlement(ctx):
    contract = ctx['contract'] or {}
    if not contract.get('settlementMethod'):
        return None
    return '银行承兑汇票' in contract['settlementMethod']

def _t_time_logic(ctx):
    contract = ctx['contract'] or {}
    if not contract.get('signDate') or not contract.get('contractExpiryDate'):
        return None
    sign, sign_issue = event_date(contract.get('signDate'), 'contract.signDate')
    expiry, expiry_issue = event_date(contract.get('contractExpiryDate'), 'contract.contractExpiryDate')
    business, business_issue = event_date(ctx['business'].get('applicationSignDate'), 'business.applicationSignDate')
    due, due_issue = event_date(ctx['business'].get('dueDate'), 'business.dueDate')
    for field, raw, issue in (('contract.signDate', contract.get('signDate'), sign_issue), ('contract.contractExpiryDate', contract.get('contractExpiryDate'), expiry_issue), ('business.applicationSignDate', ctx['business'].get('applicationSignDate'), business_issue), ('business.dueDate', ctx['business'].get('dueDate'), due_issue)):
        if issue:
            record_issue(field, raw, issue, ['时间逻辑校验'])
    if None in (sign, expiry, business, due):
        return None
    if ctx['customer'].get('licenseLongTerm'):
        return sign <= business <= expiry
    license_expiry, license_issue = event_date(ctx['customer'].get('licenseExpiryDate'), 'customer.licenseExpiryDate')
    if license_issue:
        record_issue('customer.licenseExpiryDate', ctx['customer'].get('licenseExpiryDate'), license_issue, ['时间逻辑校验'])
    if license_expiry is None:
        return None
    return sign <= business <= expiry and license_expiry > due

def _t_amount_contract(ctx):
    contract = ctx['contract'] or {}
    invoice = ctx['invoice'] or {}
    if contract.get('contractAmount') is None or invoice.get('invoiceAmount') is None:
        return None
    if ctx['business'].get('billAmount') is None:
        return None
    return contract['contractAmount'] >= invoice['invoiceAmount'] >= ctx['business']['billAmount']

def _t_amount_invoice(ctx):
    invoice = ctx['invoice'] or {}
    if invoice.get('invoiceAmount') is None or ctx['business'].get('billAmount') is None:
        return None
    return invoice['invoiceAmount'] >= ctx['business']['billAmount']

def _t_invoice_exceeds_contract(ctx):
    contract = ctx['contract'] or {}
    invoice = ctx['invoice'] or {}
    if contract.get('contractAmount') is None or invoice.get('invoiceAmount') is None:
        return None
    return invoice['invoiceAmount'] <= contract['contractAmount']

def _t_delivery_quantity(ctx):
    evidence = ctx['evidence'] or {}
    invoice = ctx['invoice'] or {}
    if evidence.get('evidenceQuantity') is None or invoice.get('invoiceQuantity') is None:
        return None
    return evidence['evidenceQuantity'] == invoice['invoiceQuantity']

def _t_scope_match(ctx):
    contract = ctx['contract'] or {}
    scope = ctx['customer'].get('businessScope') or ''
    items = contract.get('items') or []
    goods = items[0].get('goodsName') if items else ''
    if not goods or not scope:
        return None
    return goods in scope

def _t_cumulative_cover(ctx):
    contract = ctx['contract'] or {}
    business = ctx['business']
    if contract.get('contractAmount') is None or business.get('cumulativeBillAmount') is None:
        return None
    return contract['contractAmount'] >= business['cumulativeBillAmount']

def _t_invoice_verify(ctx):
    value = (ctx['invoice'] or {}).get('checkCount')
    return None if value is None else value <= 5

def _t_invoice_authentic(ctx):
    value = (ctx['invoice'] or {}).get('verified')
    return None if value is None else bool(value)

def _t_invoice_unique(ctx):
    value = (ctx['invoice'] or {}).get('reused')
    return None if value is None else not bool(value)

def _t_price_deviation(ctx):
    value = (ctx['invoice'] or {}).get('priceDeviationRatio')
    return None if value is None else value <= 0.1
TRADE_FACTS = {'subject_contract': _t_subject_contract, 'subject_invoice': _t_subject_invoice, 'settlement': _t_settlement, 'time_logic': _t_time_logic, 'amount_contract': _t_amount_contract, 'amount_invoice': _t_amount_invoice, 'invoice_exceeds_contract': _t_invoice_exceeds_contract, 'delivery_quantity': _t_delivery_quantity, 'scope_match': _t_scope_match, 'cumulative_cover': _t_cumulative_cover, 'invoice_verify': _t_invoice_verify, 'invoice_authentic': _t_invoice_authentic, 'invoice_unique': _t_invoice_unique, 'price_deviation': _t_price_deviation}
FACT_EVIDENCE = {'subject_contract': '合同买方、合同卖方与申请人、收款人不一致', 'subject_invoice': '发票销方、购方与出票人、收款人不一致', 'settlement': '合同结算方式未明确为银行承兑汇票', 'time_logic': '合同签订日、有效期或营业执照到期日不满足时间逻辑', 'amount_contract': '合同金额、发票金额、汇票金额不满足合同≥发票≥汇票', 'amount_invoice': '发票金额未覆盖汇票金额', 'invoice_exceeds_contract': '发票金额超过合同金额', 'delivery_quantity': '交付数量与发票数量不一致', 'scope_match': '合同商品与经营范围不匹配', 'cumulative_cover': '合同金额未覆盖累计开立银承金额', 'invoice_verify': '发票查验次数超过 5 次', 'invoice_authentic': '发票真伪核验未通过', 'invoice_unique': '发票存在重复使用', 'price_deviation': '发票单价偏离超过 10%'}

def custom_trade_check(ctx, item):
    check = item['check']
    material_status = (ctx['materials'].get('status') or {}).get(check.get('material'))
    if material_status != 'received':
        return {'status': 'pending', 'risk': 'info'}
    value = TRADE_FACTS[check['fact']](ctx)
    if value is None:
        return {'status': 'pending', 'risk': 'info'}
    if value:
        return {'status': 'pass', 'risk': 'info'}
    return {'status': 'fail', 'risk': 'high', 'dropIssue': True, 'point': f"{item['name']}不通过。", 'evidence': FACT_EVIDENCE[check['fact']]}
RULE_DISPOSAL_RISK = {'审核拒绝': 'high', '不通过': 'high', '退回补件': 'medium', '转人工复核': 'medium', '风险预警': 'medium'}

def custom_rule_fact(ctx, item):
    """按本体规则读取 ABox 事实：缺事实判待确认，有事实按阈值判通过/不通过。"""
    check = item['check']
    fact = check.get('fact')
    value = resolve(ctx, fact) if fact else None
    if value is None:
        return {'status': 'pending', 'risk': 'info'}
    op = check.get('op', '==')
    threshold = check.get('threshold')
    if isinstance(value, bool) or isinstance(threshold, bool) or isinstance(threshold, str):
        hit = value == threshold if op in ('==', '=') else value != threshold
    else:
        hit = compare(float(value), op, float(threshold))
    if not hit:
        return {'status': 'pass', 'risk': 'info'}
    disposal = check.get('disposal') or '不通过'
    if disposal == '通过':
        return {'status': 'pass', 'risk': 'info'}
    detail = fmt(item.get('passEvidence', ''), ctx) or fmt(item.get('evidence', ''), ctx)
    return {'status': 'fail', 'risk': RULE_DISPOSAL_RISK.get(disposal, 'high'), 'point': f"规则「{item['name']}」不通过：{detail}", 'evidence': detail, 'disposal': disposal}

def _approval(ctx, predicate):
    if predicate():
        return {'hit': True}
    return {'hit': False}

def custom_approval_reject(ctx, item):
    fails = [r for r in ctx['businessResults'] if r['status'] == 'fail']
    blocking = [r for r in fails if not any((k in (r.get('disposal') or '') for k in ('转人工', '预警', '退回')))]
    return {'hit': bool(blocking), 'reason': f'存在 {len(blocking)} 项高风险不通过事项' if blocking else ''}

def custom_approval_return(ctx, item):
    hits = [r for r in ctx['businessResults'] if r['status'] in ('warn', 'fail') and '退回补件' in (r.get('disposal') or '')]
    return {'hit': bool(hits), 'reason': '必要材料未齐备或规则要求退回补件' if hits else ''}

def custom_approval_manual(ctx, item):
    warns = [r for r in ctx['businessResults'] if r['status'] == 'warn' and r['risk'] == 'medium']
    manual_fails = [r for r in ctx['businessResults'] if r['status'] == 'fail' and '转人工' in (r.get('disposal') or '')]
    hit = bool(warns or manual_fails)
    return {'hit': hit, 'reason': '存在中风险关注事项' if hit else ''}

def custom_approval_warn(ctx, item):
    special = [r for r in ctx['businessResults'] if r['status'] == 'warn']
    warn_fails = [r for r in ctx['businessResults'] if r['status'] == 'fail' and '预警' in (r.get('disposal') or '')]
    hit = bool(special or warn_fails)
    return {'hit': hit, 'reason': '存在提示关注或规则适用待确认事项' if hit else ''}

def custom_approval_pass(ctx, item):
    issues = [r for r in ctx['businessResults'] if r['status'] in ('fail', 'warn')]
    return {'hit': not issues, 'reason': '无阻断事项' if not issues else ''}
CUSTOM = {'material_completeness': custom_material_completeness, 'margin_source': custom_margin_source, 'margin_flow_days': custom_margin_flow_days, 'gross_margin_vs_industry': custom_gross_margin, 'trade_check': custom_trade_check, 'rule_fact': custom_rule_fact, 'approval_reject': custom_approval_reject, 'approval_return': custom_approval_return, 'approval_manual': custom_approval_manual, 'approval_warn': custom_approval_warn, 'approval_pass': custom_approval_pass}

def evaluate(item, ctx):
    """单条检查的字段异常只影响该条（留空并记录），不中断整份报告。"""
    try:
        return _evaluate(item, ctx)
    except Exception as exc:
        item_id = item.get('id')
        record_issue(f'check:{item_id}', item.get('name'), f'字段异常：{exc}', [item_id])
        return {'id': item_id, 'kind': item.get('kind'), 'domain': item.get('domain'), 'name': item.get('name'), 'status': 'pending', 'risk': 'info', 'issueId': None, 'point': '', 'evidence': '', 'disposal': '', 'hit': None}

def _evaluate(item, ctx):
    check = item['check']
    kind = check['type']
    status, risk = ('pass', 'info')
    custom_hit = None
    custom_drop_issue = False
    custom_point = None
    custom_evidence = None
    custom_disposal = None
    if kind == 'always':
        status = check.get('result', 'pass')
    elif kind == 'numeric':
        value = to_number(check['value'], ctx)
        if value is None:
            status = 'pending'
        else:
            fail = check.get('fail')
            warn = check.get('warn')
            pass_spec = check.get('pass') or {}
            pass_target = to_number(pass_spec.get('value'), ctx)
            fail_target = to_number(fail.get('value'), ctx) if fail else None
            warn_target = to_number(warn.get('value'), ctx) if warn else None
            if pass_target is None or (fail and fail_target is None) or (warn and warn_target is None):
                status = 'pending'
            elif fail and compare(value, fail['op'], fail_target):
                status, risk = ('fail', check.get('failRisk', 'high'))
            elif warn and compare(value, warn['op'], warn_target):
                status, risk = ('warn', check.get('warnRisk', 'medium'))
            elif compare(value, pass_spec.get('op'), pass_target):
                status = 'pass'
            elif check.get('onFail') == 'warn':
                status, risk = ('warn', check.get('warnRisk', 'low'))
            else:
                status, risk = ('fail', check.get('failRisk', 'high'))
    elif kind == 'bool':
        value = resolve(ctx, check['value'])
        if value is None:
            status = 'pending'
        elif value == check.get('passValue'):
            status = 'pass'
        else:
            status, risk = ('fail', check.get('failRisk', 'high'))
    elif kind == 'material':
        material_status = (ctx['materials'].get('status') or {}).get(check['material'])
        if material_status == 'received':
            status = 'pass'
        else:
            status, risk = ('pending', check.get('missingRisk', 'info'))
    elif kind == 'custom':
        result = CUSTOM[check['function']](ctx, item)
        status = result.get('status', 'pass')
        risk = result.get('risk', 'info')
        custom_hit = result.get('hit')
        custom_drop_issue = result.get('dropIssue', False)
        custom_point = result.get('point')
        custom_evidence = result.get('evidence')
        custom_disposal = result.get('disposal')
    else:
        raise ValueError(f'未知检查类型：{kind}')
    issue_id = None
    if not custom_drop_issue and status in ('fail', 'warn'):
        issue_id = item.get('issueId') or check.get('missingIssue')
    evidence = ''
    if status == 'pass' and item.get('passEvidence'):
        evidence = fmt(item['passEvidence'], ctx)
    if not evidence:
        evidence = fmt(item.get('evidence', ''), ctx)
    if status == 'fail' and item.get('desc'):
        evidence = evidence or fmt(item['desc'], ctx)
    if status == 'warn' and item.get('desc'):
        evidence = evidence or fmt(item['desc'], ctx)
    if status == 'pending':
        return {'id': item['id'], 'kind': item['kind'], 'domain': item['domain'], 'name': item['name'], 'status': status, 'risk': risk, 'issueId': None, 'point': '', 'evidence': '', 'disposal': '', 'hit': custom_hit}
    return {'id': item['id'], 'kind': item['kind'], 'domain': item['domain'], 'name': item['name'], 'status': status, 'risk': risk, 'issueId': issue_id, 'point': custom_point or fmt(item.get('desc', ''), ctx), 'evidence': custom_evidence or evidence, 'disposal': custom_disposal or fmt(item.get('disposal', ''), ctx), 'hit': custom_hit}

def issue_sort_key(issue_id):
    order = {'F': 0, 'W': 1, 'C': 2}
    prefix = issue_id[0]
    return (order.get(prefix, 9), int(re.sub('\\D', '', issue_id) or 0))

def status_label(result):
    if result['status'] == 'fail':
        return '高风险 · 不通过'
    if result['status'] == 'warn':
        if result['risk'] == 'low':
            return '提示 · 关注'
        disposal = result.get('disposal') or ''
        if '退回补件' in disposal:
            return '中风险 · 关注（退回补件）'
        if '转人工复核' in disposal:
            return '中风险 · 关注（转人工复核）'
        return '中风险 · 关注'
    if result['status'] == 'pending':
        return '规则适用待确认'
    return '通过'

def build_report_data(ctx, checkitems, materials, report_meta):
    customer = ctx['customer']
    business = ctx['business']
    margin = ctx['margin']
    guarantee = ctx['guarantee']
    business_results = [evaluate(item, ctx) for item in checkitems['items'] if item['kind'] == 'business' and item.get('rules')]
    ctx['businessResults'] = business_results
    approval_results = [evaluate(item, ctx) for item in checkitems['items'] if item['kind'] == 'approval']
    approval_hit = None
    approval_meta = {'AD01': ('拒绝', '高', '建议启动风险处置、暂缓签发'), 'AD02': ('退回补件', '中', '建议退回补件，补齐材料后重新提交'), 'AD03': ('转人工复核', '中', '建议转人工复核'), 'AD04': ('风险预警', '低', '建议预警并持续关注'), 'AD05': ('放行', '低', '建议放行出票')}
    for result in approval_results:
        hit = result.get('hit')
        result['hit'] = bool(hit) and approval_hit is None
        if result['hit']:
            approval_hit = result
    if approval_hit is None:
        raise SystemExit('未能合成审批结论')
    approval_label, approval_risk, approval_action = approval_meta[approval_hit['id']]
    approval_hit['disposal'] = approval_action
    fail = sum((1 for r in business_results if r['status'] == 'fail'))
    medium = sum((1 for r in business_results if r['status'] == 'warn' and r['risk'] == 'medium'))
    low = sum((1 for r in business_results if r['status'] == 'warn' and r['risk'] == 'low'))
    blank = sum((1 for r in business_results if r['status'] == 'pending'))
    passed = sum((1 for r in business_results if r['status'] == 'pass'))
    total_items = len(business_results)
    executed_items = total_items - blank
    execute_rate = f'{round(executed_items / total_items * 100)}%' if total_items else '0%'
    note_hint = report_meta.get('templateNote') or ''
    note_match = re.search('本体\\s*(\\d+)\\s*条', note_hint)
    if note_match and int(note_match.group(1)) != total_items:
        raise SystemExit(f'--materials 的 report.templateNote 写的是“本体 {note_match.group(1)} 条规则”，与当前检查项 {total_items} 条不一致；删掉该 templateNote 后重跑，不要手工改条数。')
    pending = 0
    counters = {'F': 1, 'W': 3, 'C': 15}
    for result in business_results:
        if result['status'] in ('pass', 'pending') or result['issueId']:
            continue
        prefix = 'F' if result['status'] == 'fail' else 'W' if result['status'] == 'warn' else 'C'
        counters[prefix] += 1
        result['issueId'] = f'{prefix}-{counters[prefix]:02d}'
    non_pass = [r for r in business_results if r['status'] in ('fail', 'warn')]
    non_pass.sort(key=lambda r: issue_sort_key(r['issueId']))
    findings = []
    for result in non_pass:
        reason = result['evidence']
        point = result['point'] or result['name']
        if reason and point.endswith(reason):
            point = point[:-len(reason)].rstrip('：:；; ')
        if result['issueId'] == 'F-01' or result['issueId'] == 'W-02':
            reason = reason.replace('；保证金资金链：', '\n保证金资金链：')
        item_def = next((i for i in checkitems['items'] if i['id'] == result['id']), {})
        findings.append({'issueId': result['issueId'], 'checkItemId': result['id'], 'ruleIds': list(item_def.get('rules') or []), 'status': result['status'], 'statusLabel': status_label(result), 'riskLevel': result.get('risk', 'info'), 'point': point, 'reason': reason, 'evidence': reason, 'disposal': result['disposal']})
    domains = []
    margin_fail = any((r['issueId'] == 'F-01' and r['status'] == 'fail' for r in business_results))
    domains_def = load_domains()
    if [d['name'] for d in domains_def] != checkitems['domains']:
        raise SystemExit('domains.json 与 checkitems.json 的领域名称不一致，请先重建 domains.json')
    for domain_def in domains_def:
        domain = domain_def['name']
        content = domain_def['content']
        results = [r for r in business_results if r['domain'] == domain]
        fails = [r for r in results if r['status'] == 'fail']
        warns = [r for r in results if r['status'] == 'warn']
        pendings = [r for r in results if r['status'] == 'pending']
        if not results:
            domain_status, conclusion = ('pass', '')
        elif fails:
            domain_status, conclusion = ('fail', '不通过')
        elif domain == '担保及到期兑付' and margin_fail:
            domain_status, conclusion = ('warn', '暂不采信')
        elif warns:
            if any(('退回补件' in (r.get('disposal') or '') for r in warns)):
                domain_status, conclusion = ('warn', '待确认 · 退回补件')
            else:
                domain_status, conclusion = ('warn', '关注')
        elif any((r['status'] == 'pass' for r in results)):
            domain_status, conclusion = ('pass', '通过')
        else:
            domain_status, conclusion = ('pass', '')
        evidence_parts = []
        for result in results:
            if result['status'] in ('fail', 'warn'):
                evidence_parts.append(result['evidence'] or result['point'])
        for result in results:
            if result['status'] == 'pass':
                evidence_parts.append(result['evidence'])
        if domain == '担保及到期兑付' and margin_fail:
            evidence_parts.append('因保证金资金来源不合规，整改前不将该保证金质押视为有效担保')
        merged, seen = ([], set())
        for part in evidence_parts:
            for segment in (s.strip() for s in re.split('[；\\n]', part or '')):
                if segment and segment not in seen:
                    seen.add(segment)
                    merged.append(segment)
        domain_issues = ' / '.join((r['issueId'] for r in results if r['status'] in ('fail', 'warn') and r['issueId'])) or '无'
        domains.append({'domainId': f'domain-{len(domains) + 1}', 'name': domain, 'content': content, 'status': domain_status, 'conclusion': conclusion, 'evidence': '；'.join(merged), 'issueIds': domain_issues})
    categories = materials.get('categories') or []
    all_material_rows = []
    for category in categories:
        all_material_rows.append({'materialId': category.get('materialId') or category.get('label', ''), 'category': category.get('label', ''), 'items': category.get('items', ''), 'received': category.get('status', ''), 'state': MATERIAL_STATE.get(category.get('status', ''), 'unknown'), 'detail': category.get('detail', '')})
    material_rows = [row for row in all_material_rows if row['state'] != 'received']
    received_count = sum((1 for row in all_material_rows if row['state'] == 'received'))
    material_note = f'本次共 {len(all_material_rows)} 类资料，已收到 {received_count} 类；' + (f'下表仅列未收到或状态待确认的 {len(material_rows)} 类。' if material_rows else '无缺失或待确认项；影像件齐备性仍需人工复核。')
    counterparty_missing = any(('交易对手资料' in (c.get('missing') or []) for c in categories))
    term = business.get('termMonths')
    bill_amount = business.get('billAmount')
    basic_fields = [text_field('customer.customerName', '企业名称', customer.get('customerName')), text_field('customer.creditCode', '统一社会信用代码', customer.get('creditCode')), text_field('customer.industry', '行业', customer.get('industry')), text_field('customer.legalRepresentative', '法定代表人', customer.get('legalRepresentative')), text_field('customer.businessStatus', '经营状态', customer.get('businessStatus')), date_field('customer.establishedDate', '成立日期', customer.get('establishedDate')), text_field('business.businessNo', '申请编号', business.get('businessNo')), text_field('business.acceptingBank', '承兑行', business.get('acceptingBank')), amount_field('business.billAmount', '申请金额（单笔）', bill_amount), amount_field('business.cumulativeBillAmount', '累计开立银承金额', business.get('cumulativeBillAmount'), state_if_missing='uncomputable'), number_field('business.termMonths', '期限', term, '个月'), text_field('business.purpose', '业务用途', business.get('purpose')), text_field('business.payeeName', '交易对手', '待补' if counterparty_missing else business.get('payeeName')), date_field('business.dueDate', '汇票到期日', business.get('dueDate')), ratio_field('business.marginRatio', '保证金比例', business.get('marginRatio')), amount_field('business.marginAmount', '保证金金额', margin.get('depositAmount')), date_field('business.applicationSignDate', '申请签署日', business.get('applicationSignDate'))]
    first_three = non_pass[:3]
    remain = max(len(non_pass) - 3, 0)
    remain_text = f'其余 {remain} 项见问题明细。' if remain else ''
    deposit = margin.get('depositAmount')
    term_text = f'期限 {term} 个月' if term else '期限待补'
    margin_text = f'保证金 {money(deposit)} 元已缴存并冻结。' if deposit is not None else '保证金金额与冻结状态待补。'
    summary_text = f"{text_or(customer.get('customerName'))}本次申请银承 {money(bill_amount)} 元、{term_text}，用途为“{text_or(business.get('purpose'))}”。{margin_text}\n\n本次审核发现 {fail} 项不通过、{medium + low} 项关注或补正，另有 {blank} 项缺业务数据留空：" + '；'.join((f"{r['issueId']} {r['point'].rstrip('。')}" for r in first_three)) + f'。{remain_text}审批结论为“{approval_label}”（风险等级：{approval_risk}），{approval_action}。'
    coverage = deposit / bill_amount if deposit is not None and bill_amount else None
    margin_line = f'保证金 {money(deposit)} 元 已足额到账并冻结，覆盖率 {pct(coverage)}，' if deposit is not None else '保证金金额与冻结状态待补，'
    callout = margin_line + f"资金来源为“{text_or(margin.get('fundSource'))}”；资产负债率 {pct(ctx['indicators']['debtRatio'])}，自由现金流对有息债务的覆盖率 {pct(ctx['indicators']['fcfToDebt'])}；系统校验发现 {len(non_pass)} 项风险（{fail} 项不通过、{medium + low} 项关注或待补充），审批结论为“{approval_label}”。"
    input_issue_note = ''
    if INPUT_ISSUES:
        shown = '；'.join((f"{issue['field']}（原值：{issue['value']}）{issue['reason']}" for issue in INPUT_ISSUES[:5]))
        more = f'；另 {len(INPUT_ISSUES) - 5} 项见 report-data.inputIssues' if len(INPUT_ISSUES) > 5 else ''
        input_issue_note = f'\n\n输入字段待确认：{shown}{more}。相关检查项留空，不作为通过或拒绝依据。'
    report = {'schemaVersion': REPORT_SCHEMA, 'reportId': report_meta.get('reportId'), 'businessNo': business.get('businessNo'), 'runId': report_meta.get('runId'), 'skillVersion': SKILL_VERSION, 'inputSha256': report_meta.get('inputSha256'), 'dataDate': report_meta.get('dataDate'), 'generatedAt': report_meta.get('generatedAt'), 'version': report_meta.get('version', 'v1.0'), 'ruleLibVersion': report_meta.get('ruleLibVersion', DEFAULT_RULE_LIB), 'templateNote': (report_meta.get('templateNote') or f"报告说明：本报告由审核系统根据本次提交的业务资料和银承汇票签约审批规则库（{report_meta.get('ruleLibVersion', DEFAULT_RULE_LIB)}）自动生成，由审核结论、企业及业务基本信息、不通过及关注事项、分项审核结果四部分组成。报告结论供审核人员参考；资料真实性、规则适用及需补充核验的事项，应由相关人员复核，最终以有权审批人的审批结论和现行制度为准。") + input_issue_note, 'calloutWarning': '未通过、待补件、关注和人工复核应分别标识。对于触及准入拦截或底线规则的事项，应明确是否阻断办理及解除条件。', 'materialNote': material_note, 'footerLeft': f"报告编号：{report_meta.get('reportId')} · 版本：{report_meta.get('version', 'v1.0')} · 生成时间：{report_meta.get('generatedAt')}", 'footerRight': f"资料来源：银承汇票签约审批业务资料及规则库（{report_meta.get('ruleLibVersion', DEFAULT_RULE_LIB)}）；正式业务须按最新资料和适用规则重新审核。"}
    return {'report': report, 'customer': {'customerName': customer.get('customerName'), 'creditCode': customer.get('creditCode')}, 'business': {'businessNo': business.get('businessNo'), 'billAmount': bill_amount, 'termMonths': term}, 'conclusion': {'status': approval_label, 'risk': approval_risk, 'summary': summary_text, 'callout': callout}, 'summary': {'total': total_items, 'executed': executed_items, 'rate': execute_rate, 'rateValue': round(executed_items / total_items, 4) if total_items else 0, 'rateBasis': 'executed/total', 'domains': len(checkitems['domains']), 'fail': fail, 'medium': medium, 'low': low, 'pending': pending, 'blank': blank, 'pass': passed, 'note': f"检查项共 {total_items} 条（本体规则 {total_items} 条，有结论 {fail + medium + low + passed} 项）；审批决策规则 {len(approval_results)} 条仅用于合成审批结论（本次命中 {sum((1 for r in approval_results if r['hit']))} 条），不单列检查项。" + (f'另有 {blank} 项因缺业务数据留空，未计入待确认，待补资料后复核。' if blank else '') + (f'另有 {len(INPUT_ISSUES)} 项输入字段异常，见 inputIssues，相关检查项留空待核。' if INPUT_ISSUES else '')}, 'basicFields': basic_fields, 'materials': material_rows, 'findings': findings, 'domains': domains, 'inputIssues': list(INPUT_ISSUES), 'objects': build_objects(business), 'indicators': build_indicator_rows(ctx), 'approval': {'label': approval_label, 'risk': approval_risk, 'ruleId': approval_hit['id'], 'hitCount': 1, 'results': [{'id': r['id'], 'name': r['name'], 'hit': r['hit']} for r in approval_results]}}
BUSINESS_IN_NAME = re.compile('(NC-BC-[0-9A-Za-z-]+?)\\.(html|json)$')

def build_objects(business):
    """多对象清单：合同、发票、保证金流水各自保留 ID 与关联关系。"""
    contracts = []
    invoices = []
    for index, contract in enumerate(business.get('tradeContracts') or [], start=1):
        contract_id = contract.get('contractNo') or f'contract-{index}'
        contracts.append({'objectType': 'contract', 'objectId': contract_id, 'label': f'合同 {contract_id}', 'buyerName': contract.get('buyerName'), 'sellerName': contract.get('sellerName'), 'signDate': contract.get('signDate'), 'expiryDate': contract.get('contractExpiryDate'), 'amount': contract.get('contractAmount'), 'amountDisplay': money(contract.get('contractAmount')), 'currency': 'CNY', 'unit': '元', 'settlementMethod': contract.get('settlementMethod')})
        for inv_index, invoice in enumerate(contract.get('invoices') or [], start=1):
            invoice_id = invoice.get('invoiceNo') or f'invoice-{index}-{inv_index}'
            invoices.append({'objectType': 'invoice', 'objectId': invoice_id, 'label': f'发票 {invoice_id}', 'contractId': contract_id, 'invoiceDate': invoice.get('invoiceDate'), 'amount': invoice.get('invoiceAmount'), 'amountDisplay': money(invoice.get('invoiceAmount')), 'currency': 'CNY', 'unit': '元', 'sellerName': invoice.get('sellerName'), 'buyerName': invoice.get('buyerName'), 'verificationStatus': invoice.get('verificationStatus')})
    flows = []
    for index, flow in enumerate((business.get('marginDeposit') or {}).get('marginFlows') or [], start=1):
        flow_id = flow.get('flowNo') or f'flow-{index}'
        flows.append({'objectType': 'margin_flow', 'objectId': flow_id, 'label': f'流水 {flow_id}', 'tradeDate': flow.get('tradeDate'), 'amount': flow.get('flowAmount'), 'amountDisplay': money(flow.get('flowAmount')), 'currency': 'CNY', 'unit': '元', 'fundNature': flow.get('fundNature'), 'payerName': flow.get('payerName'), 'payeeName': flow.get('payeeName')})
    return {'contracts': contracts, 'invoices': invoices, 'marginFlows': flows}

def build_indicator_rows(ctx):
    """关键加工指标：值、口径（公式）、期间、单位，便于追溯。"""
    indicators = ctx.get('indicators') or {}
    latest = ctx.get('financial') or {}
    period = latest.get('statementDate')
    rows = []
    specs = [('debtRatio', '资产负债率', '总负债 / 总资产', 'ratio'), ('currentRatio', '流动比率', '流动资产 / 流动负债', 'ratio_decimal'), ('fcfToDebt', '自由现金流对有息债务覆盖率', '(经营现金流 - 资本开支) / 有息债务', 'ratio'), ('interestCoverage', '利息保障倍数', '(营业利润 + 利息费用) / 利息费用', 'number'), ('grossMargin', '毛利率', '(营业收入 - 营业成本) / 营业收入', 'ratio'), ('depositRatio', '保证金覆盖率', '已缴存保证金 / 申请金额', 'ratio')]
    for field, label, formula, kind in specs:
        value = indicators.get(field)
        period = latest.get('statementDate')
        if field == 'depositRatio':
            margin = ctx.get('margin') or {}
            value = margin.get('depositRatio')
            period = (ctx.get('business') or {}).get('applicationSignDate')
        if kind == 'number':
            display = '待补' if value is None else f'{value:.2f}'
            state = 'available' if value is not None else 'uncomputable'
        else:
            display = pct(value) if value is not None else '待补'
            state = 'available' if value is not None else 'uncomputable'
        rows.append({'field': f'indicators.{field}', 'label': label, 'value': value, 'display': display, 'state': state, 'formula': formula, 'period': period, 'basis': 'decimal'})
    return rows

def validate_report_data(report_data, business_results, checkitems):
    """结构自检：计数、领域、F/W、审批、页脚任一处不一致即中止，不输出可疑报告。"""
    errors = []
    summary = report_data['summary']
    result_ids = [result['id'] for result in business_results]
    expected = [item for item in checkitems['items'] if item['kind'] == 'business' and item.get('rules')]
    if len(business_results) != len(expected) or len(set(result_ids)) != len(result_ids):
        errors.append(f'检查项必须覆盖全部 {len(expected)} 条业务规则且 ID 唯一')
    blank = sum((1 for result in business_results if result['status'] == 'pending'))
    expected_counts = {'total': len(business_results), 'executed': len(business_results) - blank, 'fail': sum((1 for result in business_results if result['status'] == 'fail')), 'medium': sum((1 for result in business_results if result['status'] == 'warn' and result['risk'] == 'medium')), 'low': sum((1 for result in business_results if result['status'] == 'warn' and result['risk'] == 'low')), 'pass': sum((1 for result in business_results if result['status'] == 'pass')), 'pending': 0}
    for key, value in expected_counts.items():
        if summary.get(key) != value:
            errors.append(f'summary.{key} 应为 {value}')
    expected_rate = f"{round(expected_counts['executed'] / expected_counts['total'] * 100)}%" if expected_counts['total'] else '0%'
    if summary.get('rate') != expected_rate:
        errors.append(f'summary.rate 应为 {expected_rate}')
    domains = report_data['domains']
    if [domain['name'] for domain in domains] != checkitems['domains']:
        errors.append('领域名称或顺序与 checkitems.json 不一致')
    known_domains = set(checkitems['domains'])
    if any((result['domain'] not in known_domains for result in business_results)):
        errors.append('存在未归入报告领域的检查项')
    findings = report_data['findings']
    non_pass = [result for result in business_results if result['status'] in ('fail', 'warn')]
    issue_ids = [result.get('issueId') for result in non_pass]
    if len(findings) != len(non_pass) or any((finding['status'] not in ('fail', 'warn') for finding in findings)):
        errors.append('问题明细必须且只能包含全部 F/W 项')
    if any((finding['reason'] and finding['point'].endswith(finding['reason']) for finding in findings)):
        errors.append('不通过点不得不重复不通过原因')
    if any((not issue_id for issue_id in issue_ids)) or len(set(issue_ids)) != len(issue_ids):
        errors.append('F/W 问题编号必须完整且唯一')
    if any((result.get('issueId') for result in business_results if result['status'] == 'pending')):
        errors.append('留空项不得带问题编号')
    approval = report_data['approval']
    hits = [result for result in approval['results'] if result['hit']]
    conclusion = report_data['conclusion']
    if len(hits) != 1 or approval.get('hitCount') != 1:
        errors.append('审批决策必须且只能命中一条')
    if (conclusion['status'], conclusion['risk'], approval['ruleId']) != (approval['label'], approval['risk'], hits[0]['id'] if hits else None):
        errors.append('审批结论、风险等级或规则编号不一致')
    if approval['label'] not in conclusion['summary'] or approval['label'] not in conclusion['callout']:
        errors.append('摘要中的审批结论不一致')
    report = report_data['report']
    footer_values = (report['reportId'], report['version'], report['generatedAt'])
    if any((str(value) not in report['footerLeft'] for value in footer_values)):
        errors.append('页脚报告编号、版本或生成时间不一致')
    if report['ruleLibVersion'] not in report['footerRight']:
        errors.append('页脚规则库版本不一致')
    if errors:
        raise SystemExit('报告结构自检失败：' + '；'.join(errors))

def write_text_lf(path, text):
    """固定 UTF-8 + LF 落盘：Windows 也不会把 \\n 翻成 \\r\\n，内存哈希与磁盘一致。"""
    with open(path, 'w', encoding='utf-8', newline='\n') as handle:
        handle.write(text)

def write_run_manifest(out_dir, run_id, business_no, report_data, in_memory=None, prefix=None):
    """按目录实际内容重建清单；本次刚写的文件直接用内存文本算哈希，不回读。

    prefix 用于扁平布局：只登记本 run 前缀的文件，避免把其他 run 的产物算进来。
    """
    in_memory = in_memory or {}
    files = []
    for path in sorted(out_dir.iterdir()):
        if not path.is_file():
            continue
        if prefix and (not path.name.startswith(prefix)):
            continue
        match = BUSINESS_IN_NAME.search(path.name)
        if not match:
            continue
        text = in_memory.get(path.name)
        if text is None:
            raw = path.read_bytes()
        else:
            raw = text.encode('utf-8')
        is_report = match.group(2) == 'html'
        files.append({'file': path.name, 'businessNo': match.group(1), 'role': 'PRIMARY' if is_report else 'ATTACHMENT', 'mediaType': 'text/html' if is_report else 'application/json', 'bytes': len(raw), 'sha256': hashlib.sha256(raw).hexdigest()})
    files.sort(key=lambda f: (f['role'] != 'PRIMARY', f['businessNo']))
    applications = []
    for name in sorted({f['businessNo'] for f in files}):
        entry = {'businessNo': name}
        if name == business_no:
            entry['reportId'] = (report_data.get('report') or {}).get('reportId')
            entry['customerId'] = (report_data.get('customer') or {}).get('creditCode')
            applications.append(entry)
            continue
        sidecar = out_dir / f'report-data-{name}.json'
        if sidecar.is_file():
            try:
                data = json.loads(sidecar.read_text(encoding='utf-8'))
                entry['reportId'] = (data.get('report') or {}).get('reportId')
                entry['customerId'] = (data.get('customer') or {}).get('creditCode')
            except (ValueError, OSError):
                pass
        applications.append(entry)
    manifest = {'schemaVersion': 'report-manifest/v1', 'runId': run_id, 'applications': applications, 'ontology': {'id': ONTOLOGY_ID, 'version': ONTOLOGY_VERSION}, 'skill': {'name': SKILL_NAME, 'version': SKILL_VERSION}, 'generatedAt': (report_data.get('report') or {}).get('generatedAt'), 'files': files}
    path = out_dir / (f'{prefix}report-manifest.json' if prefix else 'report-manifest.json')
    write_text_lf(path, json.dumps(manifest, ensure_ascii=False, indent=2) + '\n')
    return path

def writable_dir(path):
    """就地探测可写：沙箱里常见的“路径存在但不可写”必须提前暴露，而不是写到一半失败。"""
    try:
        path.mkdir(parents=True, exist_ok=True)
        probe = path / '.write-probe'
        probe.write_text('', encoding='utf-8')
        probe.unlink()
        return True
    except OSError:
        return False

def resolve_out_root(explicit=None):
    """输出根：--out-root > BANK_ACCEPTANCE_OUT > REPORT_DIR > cwd/outputs > 临时目录。

    平台应显式给根目录并把目录放进沙箱可写范围；没给时只选可写位置，
    绝不写进技能包、也不写到沙箱外的家目录。
    """
    value = explicit or os.environ.get('BANK_ACCEPTANCE_OUT') or os.environ.get('REPORT_DIR')
    if value:
        root = Path(value).expanduser()
        if not writable_dir(root):
            raise SystemExit(f'输出根不可写：{root}；请把 BANK_ACCEPTANCE_OUT 指到当前沙箱可写目录（或给进程放开该目录的写权限），不要在只读路径上重试')
        return root
    cwd = Path.cwd().resolve()
    candidates = []
    if not (cwd == BASE or BASE in cwd.parents):
        candidates.append(cwd / 'outputs')
    candidates.append(Path(tempfile.gettempdir()) / 'bank-acceptance' / 'outputs')
    for candidate in candidates:
        if writable_dir(candidate):
            return candidate
    raise SystemExit('找不到可写输出目录：请用 --out-root 或环境变量 BANK_ACCEPTANCE_OUT 指定（须落在当前沙箱允许写入的范围内）')

def reject_inside_skill(path):
    resolved = Path(path).resolve()
    if resolved == BASE or BASE in resolved.parents:
        raise SystemExit(f'输出路径不得位于技能包内：{resolved}；请用 --out-root 或环境变量 BANK_ACCEPTANCE_OUT 指定平台侧输出根目录')

def main():
    reset_issues()
    parser = argparse.ArgumentParser(description='生成银承汇票业务审核报告')
    selector = parser.add_mutually_exclusive_group(required=False)
    selector.add_argument('--business', help='业务编号，如 NC-BC-YYYYMM-NNN；单笔装箱数据可省略')
    selector.add_argument('--customer', help='企业完整名称；仅唯一命中一笔业务时可用')
    parser.add_argument('--run-id', help='本次请求标识（clientRequestId/runId），作输出子目录名；缺省取业务编号')
    parser.add_argument('--data', '--instances', dest='instances', default=None, help='装箱数据：单客户 JSON 对象或业务数据 JSONL；也可用环境变量 BANK_ACCEPTANCE_DATA')
    parser.add_argument('--materials', help='材料收到状态 JSON；缺省视为全部收到')
    parser.add_argument('--report-id', help='报告编号；缺省由业务编号去掉 NC- 前缀')
    parser.add_argument('--data-date', help='数据日期；缺省取客户来源查询日期')
    parser.add_argument('--generated-at', help='生成时间；缺省取当前时间')
    parser.add_argument('--rule-lib', default=DEFAULT_RULE_LIB, help='规则库版本')
    parser.add_argument('--out', help='输出 HTML 路径；缺省 <输出根>/<runId>/银承汇票业务审核报告-<业务编号>.html')
    parser.add_argument('--data-out', help='输出 report-data.json 路径；缺省与 HTML 同目录')
    parser.add_argument('--out-root', help='输出根目录（平台定义）；也可用环境变量 BANK_ACCEPTANCE_OUT 或 REPORT_DIR')
    parser.add_argument('--layout', choices=('run', 'flat'), default='run', help='run=每 run 一个子目录（默认，隔离最好）；flat=单一目录，文件名加 <runId>__ 前缀（适配只收 basename 的下载接口）')
    parser.add_argument('--application-id', help='业务数据接口取数：申请编号（给出则直接从接口取数，无需 --data）')
    parser.add_argument('--revision', type=int, help='业务数据接口取数：业务修订号（可选）')
    parser.add_argument('--api-base', help='业务数据接口前缀；缺省用内置地址')
    parser.add_argument('--material-status-source', choices=('documentStatus', 'status'), default='documentStatus', help='接口取数时用哪个字段判材料是否收到；缺省 documentStatus（UNKNOWN 视为未收到）')
    parser.add_argument('--request', help='审查请求 JSON 文件（旧版 bank-acceptance-review-request/v1）；给出后自动取数并核对')
    parser.add_argument('--request-json', help='审查请求 JSON 字符串（旧版）')
    parser.add_argument('--question', help='平台 question 原文（简洁指令 v2：请求编号/客户ID/申请ID/业务修订号）')
    parser.add_argument('--customer-id', help='客户 ID；用于核对取数结果的客户归属')
    parser.add_argument('--token-file', help='凭据仅由本次平台MVP_MANAGED_TOKEN提供；不读取凭据文件或历史环境变量')
    args = parser.parse_args()
    if not args.question or not args.run_id or (not args.api_base):
        raise SystemExit('Candidate requires the current platform question, invocation ID and frozen business connection')
    if args.instances or args.request or args.request_json:
        raise SystemExit('Candidate does not consume local/historical business inputs')
    for required in ('MVP_MANAGED_TOKEN', 'BANK_ACCEPTANCE_RULES', 'BANK_ACCEPTANCE_SCHEMA', 'BANK_ACCEPTANCE_FUNCTIONS', 'BANK_ACCEPTANCE_FUNCTION_MAPPINGS'):
        if not os.environ.get(required):
            raise SystemExit('Candidate fixed runtime dependency is missing: ' + required)
    request = None
    if args.question:
        from data_api import parse_question
        request = parse_question(args.question)
        args.application_id = request['applicationId']
        args.revision = request['revision']
    elif args.request or args.request_json:
        from data_api import parse_request
        if args.request:
            request_path = Path(args.request)
            if not request_path.is_file():
                raise SystemExit(f'审查请求文件不存在：{request_path}')
            text = request_path.read_text(encoding='utf-8')
        else:
            text = args.request_json
        request = parse_request(text)
        args.application_id = request['applicationId']
        args.revision = request['revision']
    if request and (args.instances or DEFAULT_INSTANCES):
        raise SystemExit('取数指令模式必须从业务数据接口取数：不要同时提供 --data 或 BANK_ACCEPTANCE_DATA（否则跳过客户/申请/修订号核对）')
    if not request and args.application_id and args.customer_id:
        request = {'applicationId': args.application_id, 'revision': args.revision, 'customerId': args.customer_id}
    if args.application_id and args.instances:
        raise SystemExit('--application-id 与 --data 二选一，不能同时提供')
    api_materials = None
    if args.application_id and (not args.instances) and (not DEFAULT_INSTANCES):
        from data_api import adapt, fetch_input, verify_response
        payload, api_meta = fetch_input(args.application_id, args.revision, args.api_base, request_id=args.run_id or (request or {}).get('clientRequestId') or args.application_id, token_file=args.token_file)
        if request:
            verify_response(request, payload, api_meta)
        customer_row, businesses, api_materials = adapt(payload, args.material_status_source)
        rows = [dict(customer_row, acceptanceBusinesses=businesses)]
        input_meta = {'input': api_meta.get('url'), 'inputBytes': api_meta.get('inputBytes'), 'inputSha256': api_meta.get('inputSha256')}
    else:
        instances_path = args.instances or DEFAULT_INSTANCES
        if not instances_path:
            raise SystemExit('未提供业务数据：请用 --data 传入装箱 JSON，或用 --application-id 从业务数据接口取数（脚本不扫描目录）')
        if instances_path != '-' and (not Path(instances_path).exists()):
            raise SystemExit(f'业务数据文件不存在：{instances_path}；请用 --data 传入装箱后的 JSON')
        rows, input_meta = load_source(instances_path)
    checkitems = json.loads(CHECKITEMS.read_text(encoding='utf-8'))
    customer, business = select_case(rows, args.business, args.customer)
    business_no = business.get('businessNo')
    if not business_no:
        raise SystemExit('选中的业务缺少 businessNo')
    run_id = args.run_id or (request or {}).get('clientRequestId') or business_no
    if not re.fullmatch('[A-Za-z0-9._-]{1,120}', run_id):
        raise SystemExit('--run-id 只允许字母、数字、点、下划线、连字符，长度 1~120')
    materials = load_materials(args.materials) if args.materials else api_materials or load_materials(None)
    materials = with_material_categories(materials)
    report_meta = dict(materials.get('report', {}))
    if args.report_id:
        report_meta['reportId'] = args.report_id
    if args.data_date:
        report_meta['dataDate'] = args.data_date
    if args.generated_at:
        report_meta['generatedAt'] = args.generated_at
    report_meta.setdefault('reportId', business_no[3:] if business_no.startswith('NC-') else business_no)
    report_meta.setdefault('dataDate', customer.get('sourceQueryDate') or business.get('applicationSignDate'))
    report_meta.setdefault('generatedAt', datetime.now().strftime('%Y-%m-%d %H:%M'))
    report_meta.setdefault('version', 'v1.0')
    report_meta.setdefault('ruleLibVersion', args.rule_lib)
    report_meta.setdefault('runId', run_id)
    report_meta.setdefault('inputSha256', input_meta.get('inputSha256'))
    ctx = build_context(customer, business, materials)
    report_data = build_report_data(ctx, checkitems, materials, report_meta)
    validate_report_data(report_data, ctx['businessResults'], checkitems)
    from build_report_html import render
    out_root = resolve_out_root(args.out_root)
    flat = args.layout == 'flat'
    prefix = f'{run_id}__' if flat else None
    if args.out:
        out = Path(args.out)
    elif flat:
        out = out_root / f'{prefix}银承汇票业务审核报告-{business_no}.html'
    else:
        out = out_root / run_id / f'银承汇票业务审核报告-{business_no}.html'
    data_out = Path(args.data_out) if args.data_out else out.parent / f'{prefix}report-data-{business_no}.json' if flat else out.parent / f'report-data-{business_no}.json'
    reject_inside_skill(out)
    reject_inside_skill(data_out)
    out.parent.mkdir(parents=True, exist_ok=True)
    data_out.parent.mkdir(parents=True, exist_ok=True)
    html_text = render(report_data)
    data_text = json.dumps(report_data, ensure_ascii=False, indent=2) + '\n'
    write_text_lf(out, html_text)
    write_text_lf(data_out, data_text)
    manifest = write_run_manifest(out.parent, run_id, business_no, report_data, {out.name: html_text, data_out.name: data_text}, prefix=prefix)
    blank = sum((1 for r in ctx['businessResults'] if r['status'] == 'pending'))
    answer = f"报告：{out}\n结论：{report_data['conclusion']['status']}（风险：{report_data['conclusion']['risk']}）；{report_data['summary']['fail']} 项不通过、{report_data['summary']['pass']} 项通过、{blank} 项留空\n声明：草稿，需有权审批人确认；判定未经 Runtime 校验。"
    result = {'status': 'ok', 'businessNo': business_no, 'runId': run_id, 'layout': args.layout, 'conclusion': report_data['conclusion']['status'], 'risk': report_data['conclusion']['risk'], 'fail': report_data['summary']['fail'], 'pass': report_data['summary']['pass'], 'blank': blank, 'total': report_data['summary']['total'], 'html': str(out), 'data': str(data_out), 'manifest': str(manifest), 'answer': answer, 'input': input_meta['input'], 'inputBytes': input_meta['inputBytes'], 'inputSha256': input_meta['inputSha256'], 'inputIssues': len(INPUT_ISSUES)}
    if request:
        result['request'] = {'clientRequestId': request.get('clientRequestId'), 'customerId': request.get('customerId'), 'applicationId': request.get('applicationId'), 'revision': request.get('revision'), 'asOf': request.get('asOf'), 'localSnapshotId': request.get('localSnapshotId')}
    print(f'报告：{out}')
    print(f'数据：{data_out}')
    print(f'清单：{manifest}')
    print('RESULT ' + json.dumps(result, ensure_ascii=False, separators=(',', ':')))
if __name__ == '__main__':
    main()
