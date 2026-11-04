"""Read visible customer report sections; never manufacture execution details."""
from html.parser import HTMLParser
from decimal import Decimal, InvalidOperation
import re

REPORT_FACTS_VERSION = "visible-report-facts/2026.11.02.2"


def trade_amount_facts(domains):
    """Read explicitly stated amounts in trade evidence, not recommendations."""
    number = r"[-+]?(?:[0-9]{1,3}(?:[,，][0-9]{3})+|[0-9]+)(?:\.[0-9]+)?"
    pattern = re.compile(r"(?<![A-Za-z\u4e00-\u9fff])(?P<label>合同金额|发票金额|合同|发票)\s*[：:]?\s*"
                         r"(?:(?P<number>" + number + r")\s*(?P<unit>万元|元|分)|"
                         r"(?P<unknown>未知|未提供|待核实|无法确认))")
    observed, evidence = {}, {}
    for domain in domains:
        if domain['domain'] != '贸易背景与交易真实性': continue
        for match in pattern.finditer(domain['evidence']):
            field = 'contractAmountMinor' if match['label'].startswith('合同') else 'invoiceAmountMinor'
            value = None
            if not match['unknown']:
                value = Decimal(match['number'].replace(',', '').replace('，', '')) * {'万元':1000000,'元':100,'分':1}[match['unit']]
                if value != value.to_integral_value(): continue
                value = int(value)
            observed.setdefault(field, set()).add(value)
            evidence.setdefault(field, []).append({'section':domain['domain'], 'text':match[0], 'value':value})
    facts, unknown, warnings = {}, [], []
    for field, values in observed.items():
        if len(values) == 1:
            facts[field] = next(iter(values))
            if facts[field] is None: unknown.append(field)
        else:
            facts[field] = None
            warnings.append('报告同名事实存在冲突：' + field)
    return facts, unknown, warnings, evidence


def merge_report_facts(report, facts, unknown=(), warnings=()):
    """Do not overwrite contradictory report observations with another source."""
    values = report.setdefault('facts', {})
    pending = set(report.get('unknownFacts', []))
    messages = report.setdefault('parseWarnings', [])
    for field, value in facts.items():
        conflict = any('冲突' in message and field in message for message in [*messages, *warnings])
        present = field in values and (values[field] is not None or field in pending)
        if conflict or (present and (values[field] != value or ((field in pending) != (field in unknown)))):
            values[field] = None
            pending.discard(field)
            message = '报告同名事实存在冲突：' + field
            if message not in messages: messages.append(message)
        else:
            values[field] = value
            if field in unknown: pending.add(field)
    report['unknownFacts'] = sorted(pending)
    report['parseWarnings'] = list(dict.fromkeys([*messages, *warnings]))


class Node:
    def __init__(self, tag="root", attrs=()):
        self.tag, self.attrs, self.children = tag, dict(attrs), []

    def find(self, tag=None, cls=None, ident=None):
        result = []
        for child in self.children:
            if isinstance(child, Node):
                if (tag is None or child.tag == tag) and (cls is None or cls in child.attrs.get("class", "").split()) and (ident is None or child.attrs.get("id") == ident):
                    result.append(child)
                result.extend(child.find(tag, cls, ident))
        return result

    def text(self):
        if self.tag in ("head", "script", "style", "template") or "hidden" in self.attrs or self.attrs.get("aria-hidden") == "true": return ""
        return re.sub(r"\s+", " ", " ".join(c.text() if isinstance(c, Node) else c for c in self.children)).strip()


class DOM(HTMLParser):
    def __init__(self):
        super().__init__(); self.root = Node(); self.stack = [self.root]

    def handle_starttag(self, tag, attrs):
        node = Node(tag, attrs); self.stack[-1].children.append(node)
        if tag not in ("br", "meta", "link", "img", "hr", "input", "source", "wbr"): self.stack.append(node)

    def handle_endtag(self, tag):
        for i in range(len(self.stack)-1, 0, -1):
            if self.stack[i].tag == tag:
                self.stack = self.stack[:i]; break

    def handle_data(self, data): self.stack[-1].children.append(data)


def one_text(nodes):
    values = list(dict.fromkeys(n.text() for n in nodes if n.text()))
    return values[0] if len(values) == 1 else None


# Phrase matching normalizes an explicitly reported finding. It does not inspect
# business inputs or evaluate a bank rule. Local issue numbers are not risk codes.
PHRASES = {
    "CREDIT_FUNDED_MARGIN": ["保证金资金来源为信贷资金", "贷款资金充当保证金"],
    "DISCOUNT_FUNDED_MARGIN": ["保证金资金来源为贴现资金"],
    "SEVERE_DISHONESTY": ["纳入严重违法失信名单", "被列入严重违法失信名单"],
    "BUSINESS_ABNORMAL": ["被列入经营异常名录", "纳入经营异常名录"],
    "CURRENT_OVERDUE": ["存在当前逾期", "征信存在当前逾期"],
    "MAJOR_LITIGATION": ["存在重大未结诉讼"],
    "INVOICE_OVER_CONTRACT": ["发票金额超过合同", "发票金额高于合同"],
    "BILL_OVER_INVOICE": ["汇票金额超过发票", "汇票金额高于发票"],
    "LICENSE_EXPIRY": ["营业执照有效期不足", "营业执照到期日未晚于", "营业执照早于汇票到期"],
    "MARGIN_SHORTFALL": ["保证金实缴不足", "保证金缴存不足", "保证金不足额"],
    "MARGIN_NOT_FROZEN": ["保证金未冻结"],
    "SOURCE_UNVERIFIABLE": ["保证金来源无法穿透", "保证金来源无法确认", "三手内无法穿透"],
    "ARTICLES_MISSING": ["公司章程缺失", "公司章程未提供"],
    "RESOLUTION_AUTHORITY_MISMATCH": ["决议机构与章程不符", "决议与章程权限不符"],
    "LOGISTICS_DATE_OUT_OF_RANGE": ["物流日期超出容差", "物流日期超出三日容差"],
    "FCF_DEBT_BELOW_10": ["自由现金流对有息债务的覆盖率", "自由现金流债务比低于10%"],
    "DEBT_RATIO_OVER_65": ["资产负债率超过65%"],
    "DEBT_RATIO_OVER_70": ["资产负债率超过70%"],
}

# Extract observed values only. No missing value becomes zero and no ratio is
# recomputed from inputs by the adapter. Configured aliases carry a fixed unit.
DETAIL_FIELDS = {
    "contractAmountMinor": [("合同金额（分）", 1), ("合同金额（元）", 100), ("合同金额（万元）", 1000000)],
    "invoiceAmountMinor": [("发票金额（分）", 1), ("发票金额（元）", 100), ("发票金额（万元）", 1000000)],
    "marginDepositedMinor": [("保证金实缴金额（分）", 1), ("保证金实缴金额（元）", 100)],
    "marginFrozenMinor": [("保证金冻结金额（分）", 1), ("保证金冻结金额（元）", 100)],
    "licenseExpiresOn": [("营业执照到期日", None)],
    "freeCashFlowToDebtPct": [("自由现金流/有息债务（%）", "percent"), ("自由现金流/有息债务", "percent")],
    "assetLiabilityRatioPct": [("资产负债率（%）", "percent"), ("资产负债率", "percent")],
}


def detail_facts(text, config):
    facts, unknown, errors = {}, [], []
    for field, aliases in DETAIL_FIELDS.items():
        custom = config.get("fieldMap", {}).get(field)
        candidates = [(custom, aliases[0][1])] if custom else aliases
        observations = []
        for label, scale in candidates:
            pattern = r"(?:^|\n)[ \t]*" + re.escape(label) + r"[ \t]*(?:[:：][ \t]*(?:\n[ \t]*)?|\n[ \t]*)([^\n]+)"
            for match in re.findall(pattern, text):
                value = match.strip()
                if value in ("未知", "未提供", "待补", "待核实", "无法确认", "UNKNOWN"):
                    observations.append((None, True)); continue
                if scale is None:
                    if re.fullmatch(r"\d{4}-\d{2}-\d{2}", value): observations.append((value, False))
                    continue
                raw = re.sub(r"[,，%％]|(?:万元|元)$", "", value).strip()
                try:
                    n = Decimal(raw)
                    if not n.is_finite(): continue
                    if scale == "percent": observations.append((format(n, "f"), False))
                    elif n*scale == (n*scale).to_integral_value(): observations.append((int(n*scale), False))
                except InvalidOperation: continue
        distinct = set(observations)
        if len(distinct) == 1:
            facts[field], is_unknown = observations[0]
            if is_unknown: unknown.append(field)
        elif len(distinct) > 1:
            facts[field] = None; errors.append("报告同名事实存在冲突：" + field)
    return facts, unknown, errors


def parse_customer_html(content, config):
    dom = DOM(); dom.feed(content); root = dom.root
    from .report_v2 import parse_report_v2
    versioned = parse_report_v2(root, config)
    if versioned is not None: return versioned
    if not root.find(cls="conclusion-label") or not root.find(cls="field-grid"): return None
    warnings = []
    conclusion_nodes = [s for n in root.find(cls="conclusion-label") for s in n.find(cls="status")]
    conclusion = one_text(conclusion_nodes)
    if len({n.text() for n in conclusion_nodes}) > 1: warnings.append("报告最终审核结论存在冲突")
    action = re.split(r"[（(]", conclusion or "")[0].strip()
    actions = {"通过":"PASS", "拒绝":"REJECT", "退回补件":"SUPPLEMENT", "补件":"SUPPLEMENT", "转人工复核":"MANUAL", "转人工":"MANUAL", **config.get("dispositionMap", {})}
    fields = {}
    for n in root.find(cls="field"):
        label = one_text(n.find(cls="field-label")); value = one_text(n.find(cls="field-value"))
        if label:
            if label in fields and fields[label] != value:
                fields[label] = None; warnings.append("报告字段存在冲突：" + label)
            else: fields[label] = value
    def first(label): return (fields.get(label) or "").split(" / ")[0].strip() or None
    amount = None; amount_text = first("申请金额 / 期限")
    if amount_text:
        m = re.fullmatch(r"([\d,]+(?:\.\d+)?)\s*元", amount_text)
        if m:
            try:
                n = Decimal(m[1].replace(",", "")) * 100
                if n == n.to_integral_value(): amount = int(n)
            except InvalidOperation: pass
    issues, rules, risks, citations = [], [], [], []
    for table in root.find(cls="finding-table"):
        for tr in table.find(tag="tr"):
            cells = [n.text() for n in tr.children if isinstance(n, Node) and n.tag == "td"]
            if len(cells) != 5: continue
            ident, severity, title, evidence, recommendation = cells
            rule_ids = list(dict.fromkeys(re.findall(r"\bR\d+\b", title + " " + evidence)))
            paths = list(dict.fromkeys(re.findall(r"acceptanceApplication\.[A-Za-z0-9_]+", title + " " + evidence)))
            refs = list(dict.fromkeys(re.findall(r"\b(?:FLOW|DEP|MARGIN|NC-PUR)-[A-Za-z0-9-]+", evidence)))
            issue = {"id":ident, "severity":severity, "title":title, "evidence":evidence, "recommendation":recommendation,
                "ruleIds":rule_ids, "missingFacts":paths, "evidenceRefs":refs, "source":"DELIVERED_REPORT"}
            issues.append(issue)
            # Only the report's explicit C-items identify individual rules.
            for rid in rule_ids:
                name_match = re.search(r"规则「([^」]+)」", title)
                rules.append({"ruleId":rid, "name":name_match[1] if name_match else rid,
                    "result":"INSUFFICIENT_INFORMATION" if ident.startswith("C-") else "MATCHED",
                    "issueId":ident, "evidence":evidence, "missingFacts":paths, "evidenceRefs":refs,
                    "recommendation":recommendation, "nodeId":None, "source":"DELIVERED_REPORT"})
            if not ident.startswith("C-"):
                explicit = config.get("riskMap", {}).get(title)
                if explicit: risks.append(explicit)
                for code, phrases in PHRASES.items():
                    if code == "FCF_DEBT_BELOW_10" and not re.search(r"低于\s*10\s*%", title): continue
                    if any(p in title for p in phrases): risks.append(code)
            citations.extend(rule_ids + refs)
    counts = {n.find(cls="summary-caption")[0].text(): n.find(cls="summary-value")[0].text()
        for n in root.find(cls="summary-item") if n.find(cls="summary-caption") and n.find(cls="summary-value")}
    domains = []
    for table in root.find(cls="domain-table"):
        for tr in table.find(tag="tr"):
            cells = [n.text() for n in tr.children if isinstance(n, Node) and n.tag == "td"]
            if len(cells) == 5: domains.append(dict(zip(("domain", "scope", "conclusion", "evidence", "issueRefs"), cells)))
    if counts.get("覆盖审核领域", "").isdigit() and int(counts["覆盖审核领域"]) != len(domains):
        warnings.append("报告声明的审核领域数量与分项表行数不一致")
    warnings.append("报告只返回部分规则明细；汇总通过数不能推定为逐规则未命中证据")
    # Domain text has visible numeric observations but may have no line labels.
    # These two report-template phrases carry an explicit percentage sign.
    metric_facts = {}
    for field, label in (("freeCashFlowToDebtPct", "自由现金流/有息债务"), ("assetLiabilityRatioPct", "资产负债率")):
        values = set(re.findall(re.escape(label) + r"[：:\s]+(\d+(?:\.\d+)?)%", root.text()))
        if len(values) == 1: metric_facts[field] = next(iter(values))
    visible = root.text()
    trade_facts, trade_unknown, trade_warnings, trade_evidence = trade_amount_facts(domains)
    metric_facts.update(trade_facts)
    warnings.extend(trade_warnings)
    license_dates = set(re.findall(r"营业执照有效期至\s*(\d{4}-\d{2}-\d{2})", visible))
    if len(license_dates) == 1: metric_facts["licenseExpiresOn"] = next(iter(license_dates))
    # The supplied template has an explicit 'required / deposited' pair in yuan.
    for field, pattern in (
        ("marginDepositedMinor", r"应缴/实缴\s+[\d,]+(?:\.\d+)?\s*/\s*([\d,]+(?:\.\d+)?)\s*元"),
        ("marginFrozenMinor", r"冻结金额\s+([\d,]+(?:\.\d+)?)\s*元"),
    ):
        values = set(re.findall(pattern, visible))
        if len(values) == 1:
            value = Decimal(next(iter(values)).replace(",", "")) * 100
            if value == value.to_integral_value(): metric_facts[field] = int(value)
    return {"disposition":actions.get(action), "riskCodes":list(dict.fromkeys(risks)),
        "warning":True if any(i["id"].startswith("W-") for i in issues) else None,
        "facts":{"applicationId":first("申请编号 / 承兑行"), "applicantName":fields.get("企业名称"), "billAmountMinor":amount, "maturityDate":first("汇票到期日 / 保证金比例"), **metric_facts},
        "riskListObservable": False, "unknownFacts": trade_unknown,
        "citations":list(dict.fromkeys(citations)), "recommendation":"；".join(i["recommendation"] for i in issues) or None,
        "issues":issues, "ruleResults":rules, "reportedCounts":counts, "domainResults":domains,
        "extractionMethod":"VISIBLE_CUSTOMER_REPORT_SECTIONS", "parseWarnings":warnings,
        "factsParserVersion":REPORT_FACTS_VERSION, "factEvidence":trade_evidence}


def parse_rule_table(content):
    dom = DOM(); dom.feed(content); rows = []
    states = {"命中":"MATCHED", "未命中":"NOT_MATCHED", "未执行":"NOT_EXECUTED", "不适用":"NOT_APPLICABLE", "信息不足":"INSUFFICIENT_INFORMATION", "待确认":"INSUFFICIENT_INFORMATION"}
    for table in dom.root.find(tag="table"):
        headers = [n.text() for n in table.find(tag="th")]
        if "规则编号" not in headers or "执行结果" not in headers: continue
        for tr in table.find(tag="tr"):
            values = [n.text() for n in tr.children if isinstance(n, Node) and n.tag == "td"]
            if len(values) != len(headers): continue
            record = dict(zip(headers, values)); state = record["执行结果"]
            rows.append({"ruleId":record["规则编号"], "name":record.get("规则名称"), "result":states.get(state, state if state in states.values() else "INSUFFICIENT_INFORMATION"),
                "evidence":record.get("依据材料", ""), "nodeId":record.get("办理节点"), "source":"DELIVERED_REPORT"})
    return rows
