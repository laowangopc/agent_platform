"""把 report-data.json 渲染成附件同款 HTML 审核报告。

用法：
    python3 build_report_html.py --data report-data.json --out 报告.html
"""
import argparse
import html
import json
from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
CSS = BASE / 'assets' / 'report.css'

def esc(value):
    return html.escape(str(value), quote=True)

def br(value):
    return esc(value).replace('\n\n', '<br><br>').replace('\n', '<br>')

def status_class(status):
    return {'fail': 'fail', 'warn': 'warn', 'pending': 'warn', 'pass': 'pass'}.get(status, 'warn')

def field_attrs(field):
    """把字段语义写进稳定属性：字段名、类型、值、单位/币种/精度/时区/状态。"""
    kind = field.get('kind', 'text')
    state = field.get('state', 'available')
    attrs = [f'''data-field="{esc(field.get('field', ''))}"''', f'data-kind="{kind}"', f'data-state="{state}"']
    value = field.get('value')
    if kind == 'amount':
        attrs += [f'''data-value="{esc(value if value is not None else '')}"''', f'''data-currency="{esc(field.get('currency', 'CNY'))}"''', f'''data-unit="{esc(field.get('unit', '元'))}"''', f'''data-precision="{esc(field.get('precision', 0))}"''']
    elif kind == 'ratio':
        attrs += [f'''data-value="{esc(value if value is not None else '')}"''', 'data-basis="decimal"', 'data-display="percent"']
    elif kind == 'date':
        attrs += [f'''data-value="{esc(value if value is not None else '')}"''', f'''data-timezone="{esc(field.get('timezone', 'Asia/Shanghai'))}"''']
    else:
        attrs.append(f'''data-value="{esc(value if value is not None else '')}"''')
    if kind == 'number' and field.get('unit'):
        attrs.append(f'''data-unit="{esc(field.get('unit'))}"''')
    if state in ('missing', 'invalid', 'uncomputable'):
        attrs.append(f'data-missing-state="{state}"')
    return ' '.join(attrs)

def render_fields(fields):
    cells = []
    for field in fields:
        label = esc(field.get('label', ''))
        display = field.get('display', field.get('value', '待补'))
        state = field.get('state', 'available')
        placeholder = ' placeholder' if state in ('missing', 'invalid', 'uncomputable') else ''
        if field.get('kind') == 'date' and field.get('value'):
            value_html = f'''<time datetime="{esc(field['value'])}">{esc(display)}</time>'''
        else:
            value_html = esc(display)
        cells.append(f'''<div class="field"><span class="field-label" data-label-for="{esc(field.get('field', ''))}">{label}</span><span class="field-value{placeholder}" {field_attrs(field)}>{value_html}</span></div>''')
    return '<div class="field-grid">' + ''.join(cells) + '</div>'

def render_materials(rows):
    if not rows:
        return ''
    body = ''.join((f'''<tr data-material-id="{esc(r.get('materialId', ''))}" data-material-category="{esc(r.get('category', ''))}" data-material-status="{esc(r.get('state', ''))}"><td>{esc(r.get('category', ''))}</td><td>{esc(r.get('items', ''))}</td><td>{esc(r.get('received', ''))}</td><td>{esc(r.get('detail', ''))}</td></tr>''' for r in rows))
    return '<div class="table-wrap"><table class="material-table"><thead><tr><th>资料类别</th><th>材料/数据项</th><th>是否收到</th><th>缺失或异常说明</th></tr></thead><tbody>' + body + '</tbody></table></div>'

def render_findings(rows):
    if not rows:
        return '<div class="table-wrap"><table class="finding-table"><thead><tr><th>问题编号</th><th>规则编号</th><th>风险等级</th><th>不通过点</th><th>不通过原因</th><th>处理建议</th></tr></thead><tbody><tr><td colspan="6">本次未发现问题。</td></tr></tbody></table></div>'
    body = ''.join((f'''<tr data-issue-id="{esc(r.get('issueId', ''))}" data-check-item-id="{esc(r.get('checkItemId', ''))}" data-rule-ids="{esc(' '.join(r.get('ruleIds') or []))}" data-status="{esc(r.get('status', ''))}" data-risk="{esc(r.get('riskLevel', ''))}" data-evidence="{esc(r.get('evidence', ''))}"><td><strong>{esc(r.get('issueId', ''))}</strong></td><td>{esc('、'.join(r.get('ruleIds') or []) or '缺失')}</td><td><span class="status {status_class(r.get('status'))}">{esc(r.get('statusLabel', ''))}</span></td><td>{esc(r.get('point', ''))}</td><td>{br(r.get('reason', ''))}</td><td>{esc(r.get('disposal', ''))}</td></tr>''' for r in rows))
    return '<div class="table-wrap"><table class="finding-table"><thead><tr><th>问题编号</th><th>规则编号</th><th>风险等级</th><th>不通过点</th><th>不通过原因</th><th>处理建议</th></tr></thead><tbody>' + body + '</tbody></table></div>'

def render_domains(rows):
    body = ''.join((f'''<tr data-domain-id="{esc(r.get('domainId', ''))}" data-domain="{esc(r.get('name', ''))}" data-status="{esc(r.get('status', ''))}"><td><strong>{esc(r.get('name', ''))}</strong></td><td>{esc(r.get('content', ''))}</td><td><span class="status {status_class(r.get('status'))}">{esc(r.get('conclusion', ''))}</span></td><td>{esc(r.get('evidence', ''))}</td><td>{esc(r.get('issueIds', '无'))}</td></tr>''' for r in rows))
    return '<div class="table-wrap"><table class="domain-table"><thead><tr><th>审核领域</th><th>主要审查内容</th><th>结论</th><th>关键依据/证据</th><th>问题编号</th></tr></thead><tbody>' + body + '</tbody></table></div>'

def render_objects(objects):
    """业务对象明细：合同、发票、保证金流水各自带 ID 与关联关系。"""
    contracts = objects.get('contracts') or []
    invoices = objects.get('invoices') or []
    flows = objects.get('marginFlows') or []

    def table(cls, headers, rows):
        if not rows:
            return '<p class="subtle-line">无</p>'
        body = ''.join(rows)
        head = ''.join((f'<th>{esc(h)}</th>' for h in headers))
        return f'<div class="table-wrap"><table class="{cls}"><thead><tr>{head}</tr></thead><tbody>{body}</tbody></table></div>'
    contract_rows = [f'''<tr data-object-type="contract" data-object-id="{esc(c.get('objectId', ''))}"><td>{esc(c.get('objectId', ''))}</td><td>{esc(c.get('buyerName'))}</td><td>{esc(c.get('sellerName'))}</td><td>{esc(c.get('signDate'))}</td><td>{esc(c.get('expiryDate'))}</td><td data-field="contract.{esc(c.get('objectId', ''))}.amount" data-kind="amount" data-value="{esc(c.get('amount'))}" data-currency="CNY" data-unit="元">{esc(c.get('amountDisplay'))}</td><td>{esc(c.get('settlementMethod'))}</td></tr>''' for c in contracts]
    invoice_rows = [f'''<tr data-object-type="invoice" data-object-id="{esc(i.get('objectId', ''))}" data-contract-id="{esc(i.get('contractId', ''))}"><td>{esc(i.get('objectId', ''))}</td><td>{esc(i.get('contractId', ''))}</td><td>{esc(i.get('invoiceDate'))}</td><td data-field="invoice.{esc(i.get('objectId', ''))}.amount" data-kind="amount" data-value="{esc(i.get('amount'))}" data-currency="CNY" data-unit="元">{esc(i.get('amountDisplay'))}</td><td>{esc(i.get('verificationStatus'))}</td></tr>''' for i in invoices]
    flow_rows = [f'''<tr data-object-type="margin_flow" data-object-id="{esc(f.get('objectId', ''))}"><td>{esc(f.get('objectId', ''))}</td><td>{esc(f.get('tradeDate'))}</td><td data-field="margin_flow.{esc(f.get('objectId', ''))}.amount" data-kind="amount" data-value="{esc(f.get('amount'))}" data-currency="CNY" data-unit="元">{esc(f.get('amountDisplay'))}</td><td>{esc(f.get('fundNature'))}</td><td>{esc(f.get('payerName'))}</td></tr>''' for f in flows]
    return '<h3>合同</h3>' + table('object-table', ['合同ID', '买方', '卖方', '签订日', '到期日', '合同金额', '结算方式'], contract_rows) + '<h3>发票</h3>' + table('object-table', ['发票ID', '关联合同ID', '开票日', '发票金额', '查验状态'], invoice_rows) + '<h3>保证金流水</h3>' + table('object-table', ['流水ID', '交易日期', '金额', '资金性质', '付款人'], flow_rows)

def render_indicators(rows):
    if not rows:
        return '<p class="subtle-line">无</p>'
    body = ''.join((f'''<tr data-field="{esc(r.get('field', ''))}" data-kind="ratio" data-state="{esc(r.get('state', ''))}" data-value="{esc(r.get('value') if r.get('value') is not None else '')}" data-basis="decimal"><td>{esc(r.get('label', ''))}</td><td>{esc(r.get('display', ''))}</td><td>{esc(r.get('formula', ''))}</td><td>{esc(r.get('period') or '待补')}</td></tr>''' for r in rows))
    return '<div class="table-wrap"><table class="indicator-table"><thead><tr><th>指标</th><th>数值</th><th>计算口径</th><th>数据期间</th></tr></thead><tbody>' + body + '</tbody></table></div>'

def render_summary_strip(summary):

    def item(field, value, caption, cls='', extra=''):
        return f'<div class="summary-item {cls}" data-field="{field}" data-value="{esc(value)}"{extra}><span class="summary-value">{esc(value)}</span><span class="summary-caption">{caption}</span></div>'
    rate_value = summary.get('rateValue')
    rate_extra = f''' data-rate-basis="executed/total" data-rate-value="{esc(rate_value if rate_value is not None else '')}"'''
    overview = '<div class="summary-strip overview-strip">' + item('summary.total', summary['total'], '检查项总数') + item('summary.executed', summary['executed'], '已执行检查项') + item('summary.rate', summary['rate'], '执行率', '', rate_extra) + item('summary.domains', summary['domains'], '覆盖审核领域') + '</div>'
    risk = '<div class="summary-strip risk-strip">' + item('summary.fail', summary['fail'], '高风险 · 不通过', 'fail') + item('summary.medium', summary['medium'], '中风险 · 关注', 'warn') + item('summary.low', summary['low'], '提示 · 关注', 'attention') + item('summary.pending', summary['pending'], '规则适用待确认') + item('summary.blank', summary.get('blank', 0), '未执行/留空') + item('summary.pass', summary['pass'], '通过', 'pass') + '</div>'
    return overview + risk
_CSS_TEXT = None

def render(report_data, css=None, blank=False):
    global _CSS_TEXT
    if css is None:
        if _CSS_TEXT is None:
            _CSS_TEXT = CSS.read_text(encoding='utf-8')
        css = _CSS_TEXT
    r = report_data['report']
    conclusion = report_data['conclusion']
    summary = report_data['summary']
    risk_map = {'高': 'high', '中': 'medium', '低': 'low'}
    risk_level = risk_map.get(conclusion.get('risk'), 'none')
    status_label = f"{conclusion['status']}（风险等级：{conclusion['risk']}）" if conclusion.get('status') else ''
    status_cls = 'fail' if conclusion.get('status') == '拒绝' else 'warn' if conclusion.get('status') not in ('', '放行') else 'pass'
    status_html = f'''<span class="status {status_cls}" data-field="conclusion.disposition" data-value="{esc(conclusion.get('status', ''))}" data-state="decided">{esc(conclusion.get('status', ''))}</span>''' + (f'''<span class="status" data-field="conclusion.risk" data-value="{esc(conclusion.get('risk', ''))}" data-risk-level="{risk_level}">风险等级：{esc(conclusion.get('risk', ''))}</span>''' if conclusion.get('risk') else '') if conclusion.get('status') else ''
    rule_lib_label = f"银承汇票签约审批规则库（{esc(r['ruleLibVersion'])}）" if r.get('ruleLibVersion') else '银承汇票签约审批规则库'
    note_html = '' if blank else f"""<aside class="template-note">{esc(r['templateNote'])}</aside>"""
    intro_html = '' if blank else '<p class="subtle-line">以下逐项列出本次审核发现的不通过与关注事项，说明问题、原因与处理建议；缺业务数据的检查项留空，待补资料后复核。</p>'
    source_html = '' if blank else f'<p class="subtle-line">数据来源：{rule_lib_label}。不通过原因只列系统读取的数据，不标注业务资料文件行号。问题编号说明：F 开头为不通过事项，W 开头为关注或待补充事项，C 开头为规则适用待确认事项；R 开头为规则编号。</p>'
    callout_html = '' if blank else f"""<p class="callout"><strong>关键核验摘要：</strong>{esc(conclusion['callout'])}</p>"""
    warning_html = '' if blank else f"""<p class="callout warning">{esc(r['calloutWarning'])}</p>"""
    footer_html = '' if blank else f'''<footer class="report-footer"><span>{esc(r['footerLeft'])}</span><span>{esc(r['footerRight'])}</span><span data-field="report.schemaVersion" data-value="{esc(r.get('schemaVersion', ''))}">数据格式：{esc(r.get('schemaVersion', ''))} · 技能版本 {esc(r.get('skillVersion', ''))}</span></footer>'''
    root_attrs = ' '.join((f'{name}="{esc(value)}"' for name, value in (('data-report-schema', r.get('schemaVersion', '')), ('data-report-id', r.get('reportId', '')), ('data-business-no', r.get('businessNo', '')), ('data-run-id', r.get('runId', '')), ('data-skill-version', r.get('skillVersion', '')), ('data-rule-lib', r.get('ruleLibVersion', '')), ('data-data-date', r.get('dataDate', '')), ('data-generated-at', r.get('generatedAt', '')), ('data-input-sha256', r.get('inputSha256', ''))) if value not in (None, '')))
    parts = []
    parts.append(f'''<!doctype html>\n<html lang="zh-CN" {root_attrs}>\n<head>\n  <meta charset="utf-8">\n  <meta name="viewport" content="width=device-width, initial-scale=1">\n  <meta name="color-scheme" content="light">\n  <meta name="report-schema" content="{esc(r.get('schemaVersion', ''))}">\n  <title>银行承兑汇票业务审核报告 - {esc(r['reportId'])}</title>\n  <style>\n{css}\n  </style>\n</head>\n<body>\n  <main class="report" data-report-id="{esc(r.get('reportId', ''))}" data-business-no="{esc(r.get('businessNo', ''))}">\n    <header class="report-head">\n      <div>\n        <p class="eyebrow">审核报告 · 银行承兑汇票</p>\n        <h1>银行承兑汇票业务审核报告</h1>\n      </div>\n      <div class="report-id">\n        报告编号\n        <strong data-field="report.reportId" data-value="{esc(r.get('reportId', ''))}">{esc(r['reportId'])}</strong>\n        <span data-field="report.businessNo" data-value="{esc(r.get('businessNo', ''))}">业务编号：{esc(r.get('businessNo', ''))}</span>\n        <span data-field="report.runId" data-value="{esc(r.get('runId', ''))}">运行标识：{esc(r.get('runId', ''))}</span>\n        <span data-field="report.dataDate" data-value="{esc(r.get('dataDate', ''))}">数据日期：{esc(r['dataDate'])}</span>\n      </div>\n    </header>\n\n    {note_html}\n\n    <ul class="contents" aria-label="报告目录">\n      <li><a href="#conclusion">审核结论</a></li>\n      <li><a href="#basic">企业及业务基本信息</a></li>\n      <li><a href="#issues">不通过及关注事项</a></li>\n      <li><a href="#results">分项审核结果</a></li>\n      <li><a href="#objects">业务对象明细</a></li>\n      <li><a href="#indicators">关键指标与计算口径</a></li>\n    </ul>\n\n    <section id="conclusion" data-section="conclusion">\n      <h2>一、审核结论</h2>\n      <div class="conclusion" data-risk-level="{risk_level}" data-disposition="{esc(conclusion.get('status', ''))}">\n        <div class="conclusion-label">审核结论 {status_html}</div>\n        <p class="conclusion-text">{br(conclusion['summary'])}</p>\n      </div>\n      <div class="summary-block">\n        {render_summary_strip(summary)}\n        <p class="summary-note">{esc(summary['note'])}</p>\n        <p class="subtle-line" data-field="approval.ruleId" data-value="{esc((report_data.get('approval') or {}).get('ruleId', ''))}">\n          审批决策依据：{esc((report_data.get('approval') or {}).get('ruleId') or '缺失')}\n          （命中 {esc((report_data.get('approval') or {}).get('hitCount', 0))} 条；5 条审批规则仅合成最终处置，不单列检查项）\n        </p>\n      </div>\n    </section>\n\n    <section id="basic" data-section="basic">\n      <h2>二、企业及业务基本信息</h2>\n      {render_fields(report_data['basicFields'])}\n    </section>\n\n    <section id="issues" data-section="issues">\n      <h2>三、不通过及关注事项</h2>\n      {intro_html}\n      <h3>资料缺失情况</h3>\n      <p class="subtle-line">{esc(report_data.get('report', {}).get('materialNote', ''))}</p>\n      {render_materials(report_data.get('materials', []))}\n      <h3>问题明细</h3>\n      {source_html}\n      {render_findings(report_data['findings'])}\n      {callout_html}\n      {warning_html}\n    </section>\n\n    <section id="results" data-section="results">\n      <h2>四、分项审核结果</h2>\n      {render_domains(report_data['domains'])}\n    </section>\n\n    <section id="objects" data-section="objects">\n      <h2>五、业务对象明细</h2>\n      <p class="subtle-line">合同、发票、保证金流水按各自 ID 列出；金额为单笔原始金额（CNY，元），不包含汇总值。</p>\n      {render_objects(report_data.get('objects', {}))}\n    </section>\n\n    <section id="indicators" data-section="indicators">\n      <h2>六、关键指标与计算口径</h2>\n      <p class="subtle-line">指标按报告声明口径计算，比例以小数存储、按百分数展示（保留两位小数）；无法取得必要输入时显示“待补”，不填零。</p>\n      <p class="subtle-line" id="state-legend">状态说明：available=已提供/已计算；missing=未提供；invalid=格式非法；uncomputable=无法计算；unknown=未核验；received=已收到；partial=部分收到。</p>\n      {render_indicators(report_data.get('indicators', []))}\n    </section>\n\n    {footer_html}\n  </main>\n</body>\n</html>\n''')
    return ''.join(parts)

def main():
    parser = argparse.ArgumentParser(description='渲染银承汇票业务审核报告 HTML')
    parser.add_argument('--data', required=True, help='report-data.json 路径')
    parser.add_argument('--out', required=True, help='输出 HTML 路径')
    args = parser.parse_args()
    if not args.question or not args.run_id or (not args.api_base):
        raise SystemExit('Candidate requires the current platform question, invocation ID and frozen business connection')
    if args.instances or args.request or args.request_json:
        raise SystemExit('Candidate does not consume local/historical business inputs')
    for required in ('MVP_MANAGED_TOKEN', 'BANK_ACCEPTANCE_RULES', 'BANK_ACCEPTANCE_SCHEMA', 'BANK_ACCEPTANCE_FUNCTIONS', 'BANK_ACCEPTANCE_FUNCTION_MAPPINGS'):
        if not os.environ.get(required):
            raise SystemExit('Candidate fixed runtime dependency is missing: ' + required)
    data = json.loads(Path(args.data).read_text(encoding='utf-8'))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(render(data), encoding='utf-8')
    print(f'已生成：{out}')
if __name__ == '__main__':
    main()
