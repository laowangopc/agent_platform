"""业务数据接口取数 + 平台标准输入 → Skill 内部结构适配。

只做一个 GET（/applications/{id}/input），不做目录枚举；金额统一 amountMinor/100（分→元）。
"""
import hashlib
import json
import os
import re
import sys
import urllib.error
import urllib.parse
import urllib.request
from datetime import datetime
from zoneinfo import ZoneInfo
DEFAULT_API_BASE = ''
REQUEST_SCHEMA = 'bank-acceptance-review-request/v1'
INPUT_SCHEMA = 'bank-acceptance-customer/v1'
TOKEN_ENVS = ('MVP_MANAGED_TOKEN',)
BUILTIN_TOKEN = ''
MATERIAL_MAP = {'营业执照': ['营业执照'], '法定代表人身份证明': ['法人身份证明'], '开户许可证/基本存款账户信息': ['开户证明'], '征信报告': ['征信报告'], '涉诉/失信/经营异常查询': ['外部风险记录'], '公司章程': ['公司章程'], '银行承兑汇票申请书': ['银承申请书', '签约申请'], '董事会/股东会决议': ['股东董事决议'], '授权委托书': ['授权委托书'], '近三年审计报告及财务报表': ['近三年审计财报'], '最近一期财务报表': ['最近一期财报'], '商品/劳务交易合同（含商品明细）': ['购销合同', '购销合同商品'], '增值税发票': ['增值税发票'], '交付佐证（送货单/入库单/验收单等）': ['交付佐证'], '保证金缴存凭证、资金来源说明与流水、专户协议': ['保证金凭证', '保证金流水', '保证金专户协议']}

def money(obj):
    if isinstance(obj, dict):
        value = obj.get('amountMinor')
        if value is not None:
            return value / 100.0
    return None

def text(value):
    return value if isinstance(value, str) and value.strip() else None

def _cumulative_bill_amount(app):
    """累计开立银承金额：历史记录完整时可用；完整性未知且无记录时返回 None（不填 0）。"""
    records = [money(item.get('amount')) for item in app.get('historicalAcceptances') or [] if (item.get('amount') or {}).get('amountMinor') is not None]
    if records:
        return sum(records)
    complete = str(app.get('historyCompleteness') or '').upper() in ('COMPLETE', 'FULL', 'AVAILABLE')
    return 0 if complete else None

def _ratio(numerator, denominator):
    """缺任一值就返回 None（留空），不要把缺失当成 0 参与判定。"""
    if numerator is None or not denominator:
        return None
    return numerator / denominator
LONG_TERM_WORDS = ('长期', '永久', '无固定期限', '无期限')

def _long_term(value):
    raw = text(value)
    return bool(raw) and any((word in raw for word in LONG_TERM_WORDS))

def _date(value):
    """日期归一：纯日期原样；带时区 ISO 时间戳按 Asia/Shanghai 取日期；
    无时区时间戳或非法值原样保留，由报告脚本标记待确认，不猜时区。"""
    raw = text(value)
    if not raw:
        return None
    if re.fullmatch('\\d{4}-\\d{2}-\\d{2}', raw):
        return raw
    try:
        moment = datetime.fromisoformat(raw.replace('Z', '+00:00'))
    except ValueError:
        return raw
    if moment.tzinfo is None:
        return raw
    return moment.astimezone(ZoneInfo('Asia/Shanghai')).date().isoformat()
DEFAULT_TOKEN_FILES = ''

def find_token(token_file=None):
    value = os.environ.get('MVP_MANAGED_TOKEN')
    if not value:
        raise RuntimeError('BUSINESS_CREDENTIAL_REQUIRED: only the current managed credential is accepted')
    return value

def canonical_digest(payload):
    """按接口文档规范计算 JSON 摘要：键排序、UTF-8、不转义中文、无空白、禁 NaN。"""
    text = json.dumps(payload, sort_keys=True, ensure_ascii=False, separators=(',', ':'), allow_nan=False)
    return hashlib.sha256(text.encode('utf-8')).hexdigest()

def parse_request(text):
    """解析平台下发的审查请求 JSON（bank-acceptance-review-request/v1）。"""
    try:
        request = json.loads(text)
    except ValueError as exc:
        raise SystemExit(f'审查请求 JSON 解析失败：{exc}')
    required = ('schemaVersion', 'clientRequestId', 'customerId', 'applicationId', 'revision', 'snapshotDigest', 'inputDigest')
    missing = [name for name in required if request.get(name) in (None, '')]
    if missing:
        raise SystemExit(f"审查请求缺少字段：{'、'.join(missing)}")
    if request['schemaVersion'] != REQUEST_SCHEMA:
        raise SystemExit(f"审查请求 schemaVersion 不是 {REQUEST_SCHEMA}：{request['schemaVersion']}")
    return request

def parse_question(text):
    """解析“简洁指令 v2”版 question：一句话里四个值。

    示例：请执行银承风险审查并生成报告。本次请求编号：review-001；客户ID：9136…；
          申请ID：NC-BC-202610-001；业务修订号：1。
    """
    patterns = {'clientRequestId': '本次请求编号\\s*[：:]\\s*([^\\s；;，,。]+)', 'customerId': '客户ID\\s*[：:]\\s*([^\\s；;，,。]+)', 'applicationId': '申请ID\\s*[：:]\\s*([^\\s；;，,。]+)', 'revision': '业务修订号\\s*[：:]\\s*(\\d+)'}
    parsed = {}
    missing = []
    for name, pattern in patterns.items():
        match = re.search(pattern, text)
        if not match:
            missing.append(name)
        else:
            parsed[name] = match.group(1)
    if missing:
        raise SystemExit(f"question 中未找到：{'、'.join(missing)}；请检查指令格式")
    parsed['revision'] = int(parsed['revision'])
    return parsed

def verify_response(request, payload, meta):
    """按约定核对客户、申请、修订号；请求带摘要时再核对摘要。任一不符即失败。"""
    errors = []
    if payload.get('schemaVersion') != INPUT_SCHEMA:
        errors.append(f'取数响应 schemaVersion 不是 {INPUT_SCHEMA}')
    scope = payload.get('reportScope') or {}
    request_asof = request.get('asOf')
    scope_asof = scope.get('asOf')
    if request_asof and scope_asof and (request_asof != scope_asof):
        errors.append(f'取数业务时点 {scope_asof} 与请求 {request_asof} 不符')
    applications = (payload.get('businessData') or {}).get('applications') or []
    if len(applications) != 1:
        errors.append(f'取数响应应只含一笔申请，实际 {len(applications)} 笔')
    elif applications[0].get('applicationId') != request['applicationId']:
        errors.append(f"取数申请 {applications[0].get('applicationId')} 与请求 {request['applicationId']} 不符")
    if request.get('customerId') and scope.get('customerId') != request['customerId']:
        errors.append(f"取数客户 {scope.get('customerId')} 与请求 {request['customerId']} 不符")
    if scope.get('applicationIds') != [request['applicationId']]:
        errors.append(f"取数范围 {scope.get('applicationIds')} 与请求 {request['applicationId']} 不符")
    if request.get('revision') is not None and str(meta.get('applicationRevision') or '') != str(request['revision']):
        errors.append(f"响应修订号 {meta.get('applicationRevision')} 与请求 {request['revision']} 不符")
    if request.get('snapshotDigest') and (meta.get('businessDigest') or '') != request['snapshotDigest']:
        errors.append('业务快照摘要与请求不一致')
    if request.get('inputDigest'):
        input_digest = meta.get('inputSha256') or canonical_digest(payload)
        if input_digest != request['inputDigest']:
            errors.append('标准输入摘要与请求不一致')
    if errors:
        raise SystemExit('取数核对失败：' + '；'.join(errors) + '；未生成报告，未改用其他客户/申请/版本')
    return True

def fetch_input(application_id, revision=None, base=None, token=None, request_id=None, timeout=10, token_file=None):
    """一次 GET 取标准输入；返回 (payload, meta)。"""
    if not base:
        raise RuntimeError('FROZEN_CONNECTION_REQUIRED: no ambient API address fallback')
    base = str(base or '').rstrip('/')
    token = find_token()
    if not token:
        raise SystemExit('凭据仅由本次平台MVP_MANAGED_TOKEN提供；不读取凭据文件或历史环境变量')
    url = f'{base}/applications/{urllib.parse.quote(str(application_id))}/input'
    if revision is not None:
        url += f'?revision={urllib.parse.quote(str(revision))}'
    headers = {'Authorization': f'Bearer {token}', 'Accept': 'application/json'}
    if request_id:
        headers['X-Request-Id'] = str(request_id)[:64]
    request = urllib.request.Request(url, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=timeout) as response:
            body = response.read()
            meta = {'inputBytes': len(body), 'inputSha256': response.headers.get('X-Input-Digest') or '', 'applicationRevision': response.headers.get('X-Application-Revision') or '', 'businessDigest': response.headers.get('X-Business-Digest') or '', 'source': 'data-api', 'url': url}
    except urllib.error.HTTPError as exc:
        detail = ''
        try:
            detail = exc.read().decode('utf-8', 'replace')[:300]
        except Exception:
            pass
        if exc.code == 401:
            raise SystemExit('业务数据接口返回 HTTP 401：Token 无效或已过期；请平台刷新 Token 后重试（不重试、不匿名访问）')
        raise SystemExit(f'业务数据接口返回 HTTP {exc.code}：{detail or exc.reason}；不重试，请核对 Token/编号/修订号')
    except urllib.error.URLError as exc:
        raise SystemExit(f'业务数据接口不可达：{exc.reason}；请确认出站网络已放行')
    return (json.loads(body.decode('utf-8')), meta)

def _party(parties, party_id):
    for party in parties:
        if party.get('id') == party_id:
            return party
    return {}

def adapt(payload, material_source='documentStatus'):
    """平台标准输入 → (customer, businesses, materials)。"""
    business_data = payload.get('businessData') or {}
    scope = payload.get('reportScope') or {}
    app = (business_data.get('applications') or [{}])[0]
    application = app.get('application') or {}
    parties = app.get('parties') or []
    customer_ref = business_data.get('customer') or {}
    applicant = _party(parties, customer_ref.get('id')) or (parties[0] if parties else {})
    payee = _party(parties, application.get('payeeId'))
    banks = {b.get('id'): b for b in app.get('banks') or []}
    accounts = app.get('accounts') or []
    settlement = next((a for a in accounts if a.get('id') == application.get('drawerAccountId')), accounts[0] if accounts else {})
    checks = app.get('externalChecks') or {}
    charter = (app.get('articles') or [{}])[0]
    permit = (app.get('industryPermits') or [{}])[0]
    ident = (app.get('identifications') or [{}])[0]
    bill = (app.get('bills') or [{}])[0]
    agreement = (app.get('acceptanceAgreements') or [{}])[0]
    margin = app.get('margin') or {}
    margin_agreement = (app.get('marginAgreements') or [{}])[0]
    guarantee = (app.get('guarantees') or [{}])[0]
    group = (app.get('groupProfiles') or [{}])[0]
    resolution = (app.get('corporateResolutions') or [{}])[0]
    authorization = (app.get('authorizations') or [{}])[0]
    repayment = app.get('repaymentPlan') or {}
    financials = app.get('financials') or []
    statements = [_statement(item) for item in financials]
    industry_statement = _industry_statement((app.get('operatingMetrics') or [{}])[0])
    if industry_statement:
        statements.append(industry_statement)
    license_raw = applicant.get('licenseExpiresOn')
    license_long_term = _long_term(license_raw)
    customer = {'customerName': text(customer_ref.get('name')) or text(applicant.get('name')), 'creditCode': text(applicant.get('id')) or text(customer_ref.get('id')), 'registrationAddress': text(applicant.get('registeredAddress')), 'industry': text(applicant.get('industry')), 'legalRepresentative': text(applicant.get('legalRepresentative')), 'actualController': text(applicant.get('actualControllerName')), 'establishedDate': _date(applicant.get('foundedOn')), 'businessStatus': text(applicant.get('operatingStatus')), 'licenseNo': text(applicant.get('registrationCode')), 'businessScope': '；'.join(applicant.get('businessScope') or []) or None, 'licenseExpiryDate': None if license_long_term else _date(license_raw), 'licenseExpiryText': '长期有效' if license_long_term else _date(license_raw), 'licenseLongTerm': license_long_term, 'legalRepIdType': text(ident.get('type')), 'legalRepIdNo': text(ident.get('number')), 'legalRepIdExpiry': _date(ident.get('validUntil')), 'legalRepProof': text(ident.get('qualificationProof')), 'accountBank': text((banks.get(settlement.get('bankId')) or {}).get('name')), 'bankAccountNo': text(settlement.get('accountNo')), 'accountStatus': text(settlement.get('status')), 'accountType': text(settlement.get('type')), 'accountName': text(applicant.get('name')), 'taxRating': text(checks.get('taxRating')), 'creditQueryDate': _date(checks.get('checkedOn')), 'currentOverdueAmount': 0 if checks.get('currentOverdue') is False else None, 'inDishonestList': checks.get('dishonesty'), 'inBusinessAbnormalList': checks.get('businessAbnormal'), 'inSeriousIllegalList': checks.get('severeDishonesty'), 'hasMajorPendingLitigation': checks.get('majorUnresolvedLitigation'), 'specialLicenseName': text(permit.get('name')), 'specialLicenseScope': text(permit.get('scope')), 'specialLicenseNo': text(permit.get('id')), 'specialLicenseExpiry': _date(permit.get('validUntil')), 'charterVersion': text(charter.get('version')), 'charterEffectiveDate': _date(charter.get('effectiveOn')), 'charterAuthority': text(charter.get('decisionBody')), 'guaranteeDecisionRequirement': text(charter.get('guaranteeRequirement')), 'amountAuthority': money(charter.get('amountLimit')), 'signAuthority': text(charter.get('signingAuthority')), 'sourceQueryDate': text(scope.get('asOf')), 'riskQueryDate': text(checks.get('checkedOn')), 'shareholders': [{'shareholderName': s.get('name'), 'holderType': s.get('partyType'), 'shareRatio': float(s['shareRatio']) if str(s.get('shareRatio') or '').replace('.', '', 1).isdigit() else None, 'subscribedAmount': money(s.get('subscribedCapital'))} for s in app.get('shareholders') or []], 'officers': [{'officerName': o.get('name'), 'position': o.get('position')} for o in app.get('officers') or []], 'financialStatements': statements, 'counterparties': [{'customerName': text(payee.get('name')), 'creditCode': text(payee.get('id')), 'businessStatus': text(payee.get('operatingStatus'))}] if payee else []}
    business = {'businessNo': app.get('applicationId') or application.get('applicationId'), 'acceptingBank': text(application.get('branchName')), 'bankBranch': text(application.get('branchName')), 'applicationSignDate': _date(application.get('submittedAt')), 'plannedSignDate': text(application.get('proposedSigningOn')), 'billAmount': money(application.get('billAmount')), 'termMonths': int(application['termMonths']) if str(application.get('termMonths') or '').isdigit() else None, 'purpose': text(application.get('purpose')), 'marginRatio': application.get('marginRatioBp') / 10000.0 if application.get('marginRatioBp') is not None else None, 'handlerName': text(application.get('operator')), 'acceptanceContractNo': text(agreement.get('id')), 'acceptanceContractDate': _date(agreement.get('signedOn')), 'draftAccountNo': text(settlement.get('accountNo')), 'draftIssueDate': _date(bill.get('issuedOn')), 'draftPackageNo': text(bill.get('id')), 'rangeNo': text(bill.get('intervalNo')), 'dueDate': _date(application.get('maturityDate')), 'payeeName': text(payee.get('name')), 'paymentCommitment': text(application.get('paymentCommitmentText')), 'cumulativeBillAmount': _cumulative_bill_amount(app), 'internalResolution': {'resolutionNo': resolution.get('id'), 'resolutionOrg': resolution.get('body'), 'resolutionDate': resolution.get('date'), 'approvesAcceptance': resolution.get('acceptanceApprovedText') == '是', 'approvalAmount': money(resolution.get('approvedAmount')), 'approvesGuarantee': resolution.get('guaranteeApprovedText') == '是', 'votingResult': resolution.get('votingResult'), 'signerName': resolution.get('signer')}, 'authorizationLetter': {'letterNo': authorization.get('id'), 'principalName': authorization.get('authorizer'), 'agentName': authorization.get('agentName'), 'agentIdNo': authorization.get('agentIdNumber'), 'authorizedMatter': authorization.get('scope'), 'authorizationAmount': money(authorization.get('amountLimit')), 'authorizationStartDate': _date(authorization.get('validFrom')), 'authorizationExpiryDate': _date(authorization.get('validUntil'))}, 'tradeContracts': _contracts(app), 'marginDeposit': {'depositNo': margin.get('freezeReference'), 'depositRatio': _ratio(money(margin.get('depositedAmount')), money(application.get('billAmount'))), 'requiredAmount': money(margin.get('requiredAmount')), 'depositAmount': money(margin.get('depositedAmount')), 'arrivalDate': _date(margin.get('depositedOn')), 'frozenAmount': money(margin.get('frozenAmount')), 'frozenDate': _date(margin.get('frozenOn')), 'freezeStatus': margin.get('freezeStatus'), 'agreementNo': margin_agreement.get('id'), 'segregatedAgreement': margin_agreement.get('independentManagementText'), 'nonTransferAgreement': margin_agreement.get('noDiversionText'), 'nonEarlyWithdrawal': margin_agreement.get('noEarlyWithdrawalText'), 'agreementEffectiveDate': _date(margin_agreement.get('effectiveOn')), 'marginFlows': [{'flowNo': t.get('id'), 'tradeDate': _date(t.get('bookedAt')), 'flowAmount': money(t.get('amount')), 'fundNature': t.get('sourceNatureText') or t.get('purpose'), 'payerName': t.get('payerName'), 'payeeName': t.get('payeeName')} for t in app.get('transactions') or []]}, 'guarantee': {'repaymentSource': text(repayment.get('source')), 'availableAmount': money(repayment.get('estimatedAvailable')), 'guaranteeType': guarantee.get('type'), 'guarantorName': guarantee.get('providerName'), 'collateralName': guarantee.get('collateralName'), 'ownershipProof': guarantee.get('titleEvidence'), 'appraisedValue': money(guarantee.get('valuation')), 'coveredAmount': money(guarantee.get('coverage'))}, 'groupRelation': {'groupNo': group.get('id'), 'parentCompanyName': group.get('parentName'), 'counterpartyName': group.get('counterpartyName'), 'relatedPartyAmount': money(group.get('relatedTradeAmount')), 'relatedFundsOccupation': money(group.get('relatedFundsOccupied')), 'fairnessProofNo': group.get('fairPriceEvidence'), 'consolidationScope': group.get('consolidationScope')}}
    return (customer, [business], _materials(app.get('materials') or [], material_source))

def _statement(financial):
    period = financial.get('period') or ''
    return {'fiscalYear': period[:4] if len(period) >= 4 else None, 'statementDate': _date(period), 'statementType': '审计报告' if '审计' in (financial.get('reportType') or '') else financial.get('reportType') or None, 'auditReportNo': financial.get('auditReportId'), 'auditOpinion': financial.get('auditOpinion'), 'totalAssets': money(financial.get('assets')), 'totalLiabilities': money(financial.get('liabilities')), 'equityTotal': money(financial.get('equity')), 'currentAssetsTotal': money(financial.get('currentAssets')), 'currentLiabilitiesTotal': money(financial.get('currentLiabilities')), 'cashBalance': money(financial.get('cash')), 'inventory': money(financial.get('inventory')), 'accountsReceivable': money(financial.get('receivables')), 'accountsPayable': money(financial.get('payables')), 'interestBearingDebt': money(financial.get('interestBearingDebt')), 'revenue': money(financial.get('revenue')), 'operatingCost': money(financial.get('cost')), 'operatingProfit': money(financial.get('operatingProfit')), 'netProfit': money(financial.get('netProfit')), 'interestExpense': money(financial.get('interestExpense')), 'operatingCashFlowNet': money(financial.get('operatingCashFlow')), 'capex': money(financial.get('capitalExpenditure')) or 0, 'assetImpairment': money(financial.get('impairment')) or 0, 'goodwill': money(financial.get('goodwill')) or 0, 'longTermEquityInvestment': money(financial.get('longTermEquityInvestment')) or 0, 'otherReceivables': money(financial.get('otherReceivables')), 'relatedPartyReceivables': money(financial.get('relatedPartyReceivables')), 'depreciationAmortization': money(financial.get('depreciationAmortization')) or 0, 'deferredTaxAsset': money(financial.get('deferredTaxAsset')) or 0, 'longTermPrepaid': money(financial.get('longTermPrepaid')) or 0, 'relatedPartyRevenue': money(financial.get('relatedPartyRevenue')) or 0, 'nonRecurringGains': money(financial.get('nonRecurringGains')) or 0}

def _industry_statement(metrics):
    if not metrics:
        return None

    def number(value):
        try:
            return float(value)
        except (TypeError, ValueError):
            return None
    return {'capacityUtilization': number(metrics.get('capacityUtilization')), 'grossMargin': number(metrics.get('grossMargin')), 'managementChangeCount': number(metrics.get('managementChanges')) or 0, 'industry': metrics.get('industry'), 'cashCollectionRatio': number(metrics.get('cashRecoveryRatio')), 'salesRate': number(metrics.get('productionSalesRatio')), 'period': metrics.get('period')}

def _contracts(app):
    invoices = app.get('invoices') or []
    logistics = app.get('logistics') or []
    result = []
    for contract in app.get('contracts') or []:
        contract_id = contract.get('id')
        result.append({'contractNo': contract_id, 'buyerName': contract.get('buyerName'), 'sellerName': contract.get('sellerName'), 'signDate': _date(contract.get('signedOn')), 'contractExpiryDate': _date(contract.get('validUntil')), 'settlementMethod': contract.get('settlementMethod'), 'contractAmount': money(contract.get('amount')), 'items': [{'itemSeqNo': index + 1, 'goodsName': goods.get('name'), 'specification': goods.get('specification'), 'measureUnit': goods.get('unit'), 'quantity': goods.get('quantity'), 'unitPrice': money(goods.get('unitPrice')), 'amount': money(goods.get('grossAmount'))} for index, goods in enumerate(contract.get('goods') or [])], 'invoices': [{'invoiceNo': invoice.get('invoiceNo') or invoice.get('id'), 'invoiceDate': _date(invoice.get('issuedOn')), 'invoiceAmount': money(invoice.get('amount')), 'sellerName': invoice.get('sellerName'), 'buyerName': invoice.get('buyerName'), 'verificationStatus': (invoice.get('verification') or {}).get('status'), 'queryCount': (invoice.get('verification') or {}).get('queryCount'), 'items': [{'goodsName': goods.get('name'), 'quantity': goods.get('quantity'), 'unitPrice': money(goods.get('unitPrice')), 'amount': money(goods.get('grossAmount'))} for goods in invoice.get('goods') or []]} for invoice in invoices if invoice.get('contractId') == contract_id], 'evidences': [{'evidenceNo': item.get('id'), 'evidenceType': item.get('type'), 'evidenceDate': _date(item.get('deliveredOn')), 'goodsName': item.get('goodsName'), 'quantity': item.get('quantity'), 'receiver': item.get('receivedBy')} for item in logistics if item.get('contractId') == contract_id]})
    return result

def _materials(records, source):
    """材料状态：documentStatus=影像件/原件是否收到（默认），status=是否有结构化数据。

    语义来自数据侧实现：PROVIDED/MISSING 是结构化记录有无；documentStatus 默认 UNKNOWN
    （原件未核验）。UNKNOWN 一律按“未知”处理，不能当成缺失或已收到。
    """
    if source == 'status':
        received_values = {'PROVIDED', 'NOT_APPLICABLE'}
        missing_values = {'MISSING'}
    else:
        received_values = {'RECEIVED', 'NOT_APPLICABLE'}
        missing_values = {'MISSING', 'NOT_RECEIVED'}
    status = {}
    categories = []
    for category, kinds in MATERIAL_MAP.items():
        matched = [r for r in records if r.get('kind') in kinds or r.get('name') in kinds]
        values = [str(r.get(source) or '').upper() for r in matched]
        if not matched:
            state = 'unknown'
        elif all((v in received_values for v in values)):
            state = 'received'
        elif all((v in missing_values for v in values)):
            state = 'missing'
        elif any((v in received_values for v in values)):
            state = 'partial'
        else:
            state = 'unknown'
        status[category] = state
        categories.append({'label': category, 'items': '、'.join(sorted({r.get('name') or r.get('kind') or '' for r in matched})) or '—', 'status': {'received': '已收到', 'partial': '部分收到', 'missing': '缺失', 'unknown': '未知'}[state], 'missing': [category] if state == 'missing' else [], 'missingCount': 1 if state == 'missing' else 0, 'related': [], 'detail': '未提供该类别材料记录，按未知处理' if state == 'unknown' and (not matched) else '原件/影像件状态未知，需人工核验' if state == 'unknown' else '按业务数据接口的材料状态判定'})
    return {'status': status, 'categories': categories, 'report': {}}
