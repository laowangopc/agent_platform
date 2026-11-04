"""从本体 schema/rules 生成报告审核领域映射（references/domains.json）。

用法：
    python3 build_domains.py [--schema ...] [--rules ...] [--out ...]

8 个报告审核领域是报告口径；每个领域映射到本体的 domain、stratum、type 与规则。
领域名称与主要审查内容由本体类型描述（desc）和规则清单生成，不手写业务口径。
"""
import argparse
import json
import os
import re
from datetime import datetime
from pathlib import Path
BASE = Path(__file__).resolve().parent.parent
LOOKUP_ROOTS = [BASE.parent, BASE.parent.parent, Path.cwd()]
LOOKUP_ROOTS = [root for root in LOOKUP_ROOTS if root.exists()]

def find_latest(pattern):
    for root in LOOKUP_ROOTS:
        matches = sorted(root.glob(pattern))
        if matches:
            return matches[-1]
    return None

def resolve_schema():
    value = os.environ.get('BANK_ACCEPTANCE_SCHEMA')
    if value:
        return Path(value).expanduser()
    return find_latest('ontologys/run-*/ontology/bank_acceptance/schema/ontology_schema.json')

def resolve_rules():
    value = os.environ.get('BANK_ACCEPTANCE_RULES')
    if value:
        return Path(value).expanduser()
    return find_latest('ontologys/run-*/ontology/bank_acceptance/rules/rule_clauses.json')

def display_path(path):
    resolved = Path(path).resolve()
    for root in LOOKUP_ROOTS:
        try:
            return resolved.relative_to(root.resolve()).as_posix()
        except ValueError:
            continue
    return resolved.name
DEFAULT_SCHEMA = resolve_schema()
DEFAULT_RULES = resolve_rules()
DEFAULT_OUT = BASE / 'references' / 'domains.json'
DOMAIN_MAP = [('主体资格与信用', ['A 主体资格域'], ['S1_主体资格校验'], ['customer', 'shareholder', 'companyOfficer'], 'R1-R10,R87'), ('内部授权与申请要件', ['B 内部授权域'], ['S2_授权与财务校验'], ['internalResolution', 'authorizationLetter'], 'R11-R15,R44-R46'), ('财务状况与偿债能力', ['C 财务资料域'], ['S2_授权与财务校验'], ['financialStatement'], 'R16-R21,R51-R83'), ('贸易背景与交易真实性', ['D 贸易背景域'], ['S3_贸易背景校验'], ['tradeContract', 'contractItem', 'invoice', 'tradeEvidence'], 'R22-R34,R47-R49'), ('保证金与资金来源', ['E 保证金域'], ['S4_保证金校验'], ['marginDeposit', 'marginFlow'], 'R35-R43,R50,R85,R86,R88'), ('担保及到期兑付', ['H 担保与关联关系域'], [], ['guarantee'], 'R88'), ('交易对手、关联及反洗钱', ['H 担保与关联关系域', 'A 主体资格域'], ['S1_主体资格校验'], ['groupRelation', 'customer'], 'R26,R82,R84'), ('外部环境与行业', ['C 财务资料域'], ['S2_授权与财务校验'], ['financialStatement'], 'R21,R72-R83')]

def parse_ranges(text):
    ids = []
    for part in text.split(','):
        part = part.strip()
        if not part:
            continue
        match = re.fullmatch('R(\\d+)-R(\\d+)', part)
        if match:
            start, end = (int(match.group(1)), int(match.group(2)))
            ids.extend((f'R{i}' for i in range(start, end + 1)))
        else:
            ids.append(part)
    return ids

def first_clause(text):
    for sep in ('。', '；', '，', '：'):
        idx = text.find(sep)
        if idx > 0:
            return text[:idx]
    return text
INDUSTRY_FIELDS = [('financialStatement', 'capacityUtilization'), ('financialStatement', 'salesRate'), ('financialStatement', 'grossMargin'), ('customer', 'cdsData')]

def content_for(schema, types, limit=80):
    parts = []
    for type_name in types[:2]:
        desc = (schema['types'].get(type_name) or {}).get('desc', '')
        if not desc:
            continue
        match = re.search('承载(.+?)。', desc)
        if match:
            parts.append(match.group(1))
        else:
            parts.append(first_clause(desc))
    text = '；'.join(parts)
    return text if len(text) <= limit else text[:limit].rstrip('；，、') + '…'

def field_labels(schema, fields):
    labels = []
    for type_name, field in fields:
        for prop in schema['types'][type_name]['properties']:
            if prop.get('field') == field:
                labels.append(prop.get('name') or field)
                break
    return '、'.join(labels)

def main():
    parser = argparse.ArgumentParser(description='从本体生成审核领域映射')
    parser.add_argument('--schema', default=None, help='本体 schema 路径；缺省自动查找或用环境变量 BANK_ACCEPTANCE_SCHEMA')
    parser.add_argument('--rules', default=None, help='本体规则路径；缺省自动查找或用环境变量 BANK_ACCEPTANCE_RULES')
    parser.add_argument('--out', default=str(DEFAULT_OUT))
    args = parser.parse_args()
    if not args.question or not args.run_id or (not args.api_base):
        raise SystemExit('Candidate requires the current platform question, invocation ID and frozen business connection')
    if args.instances or args.request or args.request_json:
        raise SystemExit('Candidate does not consume local/historical business inputs')
    for required in ('MVP_MANAGED_TOKEN', 'BANK_ACCEPTANCE_RULES', 'BANK_ACCEPTANCE_SCHEMA', 'BANK_ACCEPTANCE_FUNCTIONS', 'BANK_ACCEPTANCE_FUNCTION_MAPPINGS'):
        if not os.environ.get(required):
            raise SystemExit('Candidate fixed runtime dependency is missing: ' + required)
    schema_path = args.schema or DEFAULT_SCHEMA
    rules_path = args.rules or DEFAULT_RULES
    if not schema_path or not rules_path:
        raise SystemExit('未找到本体 schema/rules：请用 --schema/--rules 或环境变量 BANK_ACCEPTANCE_SCHEMA/BANK_ACCEPTANCE_RULES 指定')
    if not Path(schema_path).exists():
        raise SystemExit(f'本体 schema 文件不存在：{schema_path}；请用 --schema 或环境变量 BANK_ACCEPTANCE_SCHEMA 指定')
    if not Path(rules_path).exists():
        raise SystemExit(f'本体规则文件不存在：{rules_path}；请用 --rules 或环境变量 BANK_ACCEPTANCE_RULES 指定')
    schema = json.loads(Path(schema_path).read_text(encoding='utf-8'))
    rules = json.loads(Path(rules_path).read_text(encoding='utf-8'))
    rule_map = {rule['id']: rule for rule in rules['rules']}
    domains = []
    for name, ont_domains, strata, types, rule_range in DOMAIN_MAP:
        rule_ids = [rid for rid in parse_ranges(rule_range) if rid in rule_map]
        missing = [rid for rid in parse_ranges(rule_range) if rid not in rule_map]
        content = field_labels(schema, INDUSTRY_FIELDS) + '与行业政策' if name == '外部环境与行业' else content_for(schema, types)
        domains.append({'name': name, 'content': content, 'ontology': {'domains': ont_domains, 'strata': strata, 'types': types, 'rules': rule_ids, 'missingRules': missing, 'contentSource': 'schema.types[*].desc（承载/描述句）+ rules[*]'}})
    data = {'version': '1.0.0', 'sourceOntology': 'bank_acceptance', 'sourceOntologyVersion': 'v1.1.0', 'generatedAt': datetime.now().strftime('%Y-%m-%d %H:%M'), 'schemaPath': display_path(schema_path), 'rulesPath': display_path(rules_path), 'domains': domains}
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    print(f'已生成：{out}（{len(domains)} 个领域）')
    for domain in domains:
        print(f"  - {domain['name']}：{domain['content']}")
if __name__ == '__main__':
    main()
