import ast
import re
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / 'platform/worker'))
from integration_mvp.assets import import_package
from integration_mvp.skill_runtime import _prepare
from integration_mvp.store import Store


def test_bank_manifest_recognizes_current_application_ids_and_legacy_ids(tmp_path):
    source = Path(__file__).resolve().parents[1] / 'platform/banking/integration-candidates/bank-acceptance-review-1.5.4-candidate'
    store = Store(tmp_path / 'data')
    skill = import_package(store, 'skill', 'manifest-regression', source, {'entry': 'scripts/generate_report.py'})
    target = tmp_path / 'prepared'
    receipt = _prepare(skill['config']['package'], target, 'bank-acceptance-family-v1')
    script = target / 'scripts/generate_report.py'
    tree = ast.parse(script.read_text(encoding='utf-8'))
    expression = next(node.value for node in tree.body if isinstance(node, ast.Assign) and
                      any(isinstance(t, ast.Name) and t.id == 'BUSINESS_IN_NAME' for t in node.targets))
    pattern = eval(compile(ast.Expression(expression), '<tested-fixed-pattern>', 'eval'), {'re': re})
    for name, expected in [('银承汇票业务审核报告-YC-20261028-0900-0.html', 'YC-20261028-0900-0'),
                           ('report-data-YC-20261028-0900-0.json', 'YC-20261028-0900-0'),
                           ('script123__report-data-NC-BC-123.json', 'NC-BC-123')]:
        match = pattern.search(name)
        assert match and match.group(1) == expected
    assert any(item['symbol'] == 'BUSINESS_IN_NAME' for item in receipt['changes'])
