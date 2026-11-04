"""Centralized browser acceptance for domain assembly and executable SOP forms.

This file is prepared during development; importing it performs no service call.
Run only in the configured synthetic acceptance stack. It uses the actual OIDC
login UI, never a development bearer or a token-entry screen. Supply the three
role accounts through UAP_ACCEPTANCE_{BUILDER,REVIEWER,OPERATOR}_{USERNAME,PASSWORD}.
Passwords and captured in-memory API authorization are not written to artifacts.
It neither installs a browser nor starts services. No screenshots or HAR/trace
files are captured, so a failed IdP screen cannot leak a credential. Synthetic
drafts and asset-review records remain available for subsequent investigation.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import time
from urllib.parse import quote
import uuid


class Acceptance:
    def __init__(self, args):
        self.args = args
        self.suffix = uuid.uuid4().hex[:10]
        self.profile = 'ui-domain-' + self.suffix
        self.mapping = 'ui-mapping-' + self.suffix
        self.package = 'ui-sop-' + self.suffix
        self.checks, self.created, self.errors = [], {}, []
        self.pages, self.contexts, self.authorization = {}, {}, {}
        self.output = Path(args.output).resolve()
        if self.output.exists():
            raise ValueError('Use a new output directory; existing evidence is retained')
        self.output.mkdir(parents=True)

    def record(self, name, status, detail=''):
        self.checks.append({'name': name, 'status': status, 'detail': detail})
        self.save()
        print(status + ' ' + name, flush=True)

    def save(self):
        result = {'classification': 'SYNTHETIC_OIDC_BROWSER_ACCEPTANCE',
                  'updatedAt': datetime.now(timezone.utc).isoformat(),
                  'checks': self.checks, 'createdFixtures': self.created,
                  'pageErrors': self.errors,
                  'counts': {s: sum(c['status'] == s for c in self.checks) for s in ('PASS', 'FAIL', 'SKIP')},
                  'scope': 'Real UI and authorized APIs in the synthetic stack. No model-quality, real bank data, production deployment, capacity or recovery qualification.'}
        (self.output / 'results.json').write_text(json.dumps(result, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')

    def run_check(self, name, fn):
        try:
            fn()
            self.record(name, 'PASS')
            return True
        except Exception as exc:
            # Browser exception strings can include filled values or URLs. Save
            # the exception class only; inspect the retained synthetic fixtures.
            self.record(name, 'FAIL', type(exc).__name__)
            return False

    def login(self, browser, role):
        username = os.getenv('UAP_ACCEPTANCE_' + role.upper() + '_USERNAME')
        password = os.getenv('UAP_ACCEPTANCE_' + role.upper() + '_PASSWORD')
        if not username or not password:
            self.record(role + '-oidc-login', 'SKIP', 'Role credentials not configured')
            return False
        context = browser.new_context(viewport={'width': 1600, 'height': 1100}, locale='zh-CN')
        page = context.new_page()
        def capture(request):
            if '/api/' in request.url:
                header = request.headers.get('authorization')
                if header and header.startswith('Bearer '):
                    self.authorization[role] = header
        page.on('request', capture)
        page.on('pageerror', lambda error: self.errors.append({'role': role, 'errorType': type(error).__name__}))
        page.goto(self.args.url.rstrip('/') + '/#/studio', wait_until='domcontentloaded')
        page.get_by_role('button', name=re.compile('账户登录')).click()
        page.locator('#username').fill(username)
        page.locator('#password').fill(password)
        page.locator('#kc-login').click()
        page.get_by_role('button', name='账户登录 / 企业 SSO', exact=False).wait_for(state='hidden', timeout=60000)
        page.wait_for_function("document.querySelector('.shell,.business-shell,.business-portal')!==null", timeout=60000)
        self.pages[role], self.contexts[role] = page, context
        assert self.authorization.get(role), 'No authenticated API request observed'
        identity = self.request(role, 'GET', '/me')
        needed = {'builder': 'BUILDER', 'reviewer': 'REVIEWER', 'operator': 'OPERATOR'}[role]
        assert needed in identity.get('roles', []), 'Configured account lacks required role'
        if role == 'operator':
            assert not set(identity.get('roles', [])).intersection({'ADMIN', 'BUILDER', 'REVIEWER'})
        self.record(role + '-oidc-login', 'PASS')
        return True

    def request(self, role, method, path, body=None, expected=200):
        response = self.contexts[role].request.fetch(self.args.url.rstrip('/') + '/api' + path,
                    method=method, headers={'Authorization': self.authorization[role]},
                    data=body, timeout=60000)
        assert response.status == expected, 'Unexpected API status ' + str(response.status)
        return response.json() if response.status != 204 else None

    @staticmethod
    def field(scope, title):
        return scope.locator('.editor-field').filter(has_text=re.compile('^' + re.escape(title))).first

    def navigate(self, role, title):
        page = self.pages[role]
        if page.get_by_role('button', name=re.compile(re.escape('建设工作台') + r'\s*$')).count():
            page.get_by_role('button', name=re.compile(re.escape('建设工作台') + r'\s*$')).click()
        page.get_by_role('navigation', name='主导航').get_by_role('button', name=re.compile(re.escape(title) + r'\s*$')).click()
        return page

    def create_asset(self, kind):
        page = self.navigate('builder', '领域能力模型' if kind == 'profile' else '语义映射')
        page.get_by_role('button', name=re.compile(re.escape('新建版本化资产') + r'\s*$')).click()
        dialog = page.get_by_role('dialog').last
        self.field(dialog, '资产标识').locator('input').fill(self.profile if kind == 'profile' else self.mapping)
        self.field(dialog, '中文名称').locator('input').fill('验收领域能力' if kind == 'profile' else '验收语义映射')
        if kind == 'profile':
            dialog.get_by_role('tab', name='服务域与责任归属', exact=True).click()
            dialog.get_by_role('button', name=re.compile(re.escape('添加服务域') + r'\s*$')).click()
            domain = dialog.locator('.ant-tabs-tabpane-active .asset-content').first
            domain.locator('.asset-fields input').nth(0).fill('review-domain')
            domain.locator('.asset-fields input').nth(1).fill('资料核验服务域')
            self.field(domain, '责任团队').locator('input').fill('验收团队')
            dialog.get_by_role('tab', name='业务操作契约', exact=True).click()
            dialog.get_by_role('button', name=re.compile(re.escape('添加业务操作') + r'\s*$')).click()
            operation = dialog.locator('.ant-tabs-tabpane-active .asset-content').first
            operation.locator('.asset-fields input').nth(0).fill('review-results')
            operation.locator('.asset-fields input').nth(1).fill('读取核验结论')
            self.field(operation, '所属服务域').locator('.ant-select').click()
            page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option').filter(has_text='资料核验服务域').click()
            self.field(operation, '稳定逻辑能力标识').locator('input').fill('decision.results')
        else:
            dialog.get_by_role('tab', name='概念与属性映射', exact=True).click()
            dialog.get_by_role('button', name=re.compile(re.escape('添加语义映射条目') + r'\s*$')).click()
            mapping = dialog.locator('.ant-tabs-tabpane-active .asset-content').first
            self.field(mapping, '平台 / 领域概念或属性 URI').locator('input').fill('urn:acceptance:Customer')
            self.field(mapping, '外部标准概念或属性 URI').locator('input').fill('https://example.org/reviewed/Party')
            self.field(mapping, '映射依据').locator('textarea').fill('合成映射；保持待审，不声明标准等价')
        page.wait_for_timeout(100)
        dialog.get_by_role('button', name=re.compile(re.escape('创建草稿') + r'\s*$')).click()
        dialog.wait_for(state='hidden')
        page.get_by_role('button', name=re.compile(re.escape('验证定义') + r'\s*$')).click()
        page.get_by_role('button', name=re.compile(re.escape('提交独立审核') + r'\s*$')).click()
        family = 'domain-profiles' if kind == 'profile' else 'semantic-mappings'
        identifier = self.profile if kind == 'profile' else self.mapping
        row = self.request('builder', 'GET', '/' + family + '/' + identifier + '/versions/1.0.0')
        assert row['status'] == 'REVIEW'
        assert page.get_by_role('button', name=re.compile(re.escape('审核并发布') + r'\s*$')).is_disabled()
        self.created[kind] = {'id': identifier, 'version': '1.0.0', 'digest': row['digest']}

    def review_asset(self, kind):
        identifier = self.profile if kind == 'profile' else self.mapping
        page = self.navigate('reviewer', '领域能力模型' if kind == 'profile' else '语义映射')
        page.get_by_role('row').filter(has_text=identifier).get_by_role('button', name=re.compile(r'打\s*开\s*$')).click()
        page.get_by_role('button', name=re.compile(re.escape('审核并发布') + r'\s*$')).click()
        dialog = page.get_by_role('dialog').last
        self.field(dialog, '审核说明').locator('textarea').fill('仅技术契约验收，不改变声明业务审阅状态')
        dialog.get_by_role('button', name=re.compile(re.escape('提交审核决定') + r'\s*$')).click()
        dialog.wait_for(state='hidden')
        family = 'domain-profiles' if kind == 'profile' else 'semantic-mappings'
        row = self.request('reviewer', 'GET', '/' + family + '/' + identifier + '/versions/1.0.0')
        assert row['status'] == 'RELEASED'
        if kind == 'mapping':
            assert row['definition']['mappings'][0]['reviewStatus'] == 'pending'
        assert page.get_by_role('button', name=re.compile(re.escape('保存草稿') + r'\s*$')).is_disabled()

    def sop_fixture(self):
        profile = self.request('builder', 'GET', '/domain-profiles/' + self.profile + '/versions/1.0.0')
        definition = {'id': self.package, 'version': '1.0.0', 'name': '合成 SOP 界面验收', 'description': 'SYNTHETIC_ACCEPTANCE',
            'protocolVersion': '2.0', 'packageKind': 'application',
            'domainProfileReferences': [{'profileId': self.profile, 'version': '1.0.0', 'digest': profile['digest']}],
            'ontology': {'turtle': '', 'shapes': ''}, 'objectTypes': [], 'seedObjects': [], 'mappings': [], 'inputBindings': [],
            'rules': [{'id': 'ready', 'name': '合成规则', 'expression': 'true', 'inputs': {}}],
            'skills': [{'id': 'lookup', 'name': '读取核验结论', 'toolIds': ['decision.results'], 'inputSchema': {'type': 'object'}, 'outputSchema': {}}],
            'agents': [{'id': 'main', 'name': '核验助手', 'instructions': '使用获准技能核验', 'skillIds': ['lookup']}],
            'actions': [], 'workflows': [], 'pages': [], 'tests': [{'id': 'one', 'inputs': {}, 'expectedDecisions': {'ready': 'PASS'}}],
            'installation': {'parametersSchema': {'type': 'object', 'properties': {'caption': {'type': 'string', 'title': '报告标题', 'default': '合成报告'}}},
                'parameterBindings': [{'parameter': 'caption', 'resourceKind': 'report', 'field': 'title'}],
                'substitutionSlots': [{'id': 'report-caption', 'resourceKind': 'report', 'allowedFields': ['title']}]},
            'report': {'title': '合成报告', 'template': '<!doctype html><html lang="zh-CN"><meta charset="utf-8"><body>{{ result.summary }}</body></html>'}}
        self.request('builder', 'POST', '/packages', definition)
        self.created['package'] = {'id': self.package, 'version': '1.0.0'}
        page = self.navigate('builder', '构建工作台')
        # The package list is loaded asynchronously by the shell.  A click on
        # the refresh button returns before the new package is present in the
        # Select options, which made this browser check race and report a
        # false SOP failure.  Wait for the actual packages response before
        # opening the selector so the check observes the UI state users see.
        refresh = page.get_by_role('button', name=re.compile(r'刷\s*新\s*$')).first
        with page.expect_response(lambda response: response.url.endswith('/api/packages') and response.request.method == 'GET', timeout=20000):
            refresh.click()
        selector = page.locator('.package-select').first
        selector.click()
        # Ant Design virtualizes long option lists; an unfiltered package can
        # exist in the API response without a corresponding mounted option.
        selector.locator('input').fill(self.package)
        package_option = page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option').filter(has_text=self.package)
        package_option.wait_for(state='visible', timeout=20000)
        package_option.click()
        # Selecting a package triggers a second API read before the workbench
        # tabs are mounted.  Wait for the actual tab rather than assuming the
        # React state update has completed synchronously.
        page.get_by_role('tab', name='技能（Skill）', exact=True).wait_for(state='visible', timeout=20000)
        page.get_by_role('tab', name='技能（Skill）', exact=True).click()
        page.get_by_role('tab', name='可执行 SOP', exact=True).click()
        page.get_by_role('button', name=re.compile(re.escape('启用可执行 SOP') + r'\s*$')).click()
        page.locator('.react-flow__node').filter(has_text='return-1').click()
        self.field(page.locator('.node-config'), '步骤名称').locator('input').fill('形成核验结果')
        page.get_by_role('tab', name='高级：完整 SkillSpec', exact=True).click()
        spec = json.loads(page.get_by_role('tabpanel').filter(has=page.get_by_label('JSON 配置')).last.locator('textarea').input_value())
        assert spec['steps'][0]['name'] == '形成核验结果'
        assert spec['entryStepId'] == 'return-1'
        page.get_by_role('button', name=re.compile(re.escape('保存草稿') + r'\s*$')).click()
        saved = self.request('builder', 'GET', '/packages/' + self.package + '/versions/1.0.0')
        assert saved['skills'][0]['skillSpec'] == spec

    def installation_forms(self):
        page = self.navigate('builder', '安装与装配')
        page.get_by_role('button', name=re.compile(re.escape('新建安装') + r'\s*$')).click()
        application = self.field(page, '业务应用草稿包').locator('.ant-select')
        application.click()
        application.locator('input').fill(self.package)
        page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option').filter(has_text=self.package).wait_for(state='visible', timeout=20000)
        page.locator('.ant-select-dropdown:not(.ant-select-dropdown-hidden) .ant-select-item-option').filter(has_text=self.package).click()
        page.get_by_role('button', name=re.compile(re.escape('填写企业实施配置') + r'\s*$')).click()
        assert page.get_by_text('可替换资产 · report-caption', exact=True).is_visible()
        # The schema declares a short string, so BusinessForm renders an
        # Input, not Input.TextArea.  Target the actual textbox by field label.
        self.field(page, '报告标题').locator('input').fill('安装参数验收报告')
        page.get_by_role('button', name=re.compile(re.escape('保存安装并检查依赖') + r'\s*$')).click()
        page.get_by_text('记录修订', exact=True).wait_for()
        # This test stops before seal/evaluate/publish. The semantic/Worker
        # candidate execution is covered by centralized API tests separately.
        assert page.get_by_role('button', name=re.compile(re.escape('封存候选定义') + r'\s*$')).count() == 1

    def reference_fixtures(self):
        for family, identifier in (('domain-profiles', self.args.profile_id), ('semantic-mappings', self.args.mapping_id)):
            if identifier:
                asset = self.request('builder', 'GET', '/' + family + '/' + quote(identifier, safe=''))
                assert asset.get('digest') and asset.get('versions')
                self.record('fixed-' + family + '-fixture', 'PASS', 'Versioned reference available; existing asset unchanged')
        if self.args.assembly_id:
            assembly = self.request('builder', 'GET', '/package-assemblies/' + quote(self.args.assembly_id, safe=''))
            assert assembly.get('revision') and assembly.get('definition')
            self.record('fixed-assembly-fixture', 'PASS', 'Retained installation is readable; existing candidate unchanged')

    def operator_boundary(self):
        page = self.pages['operator']
        assert page.get_by_role('button', name=re.compile(re.escape('建设工作台') + r'\s*$')).count() == 0
        for path in ('/domain-profiles', '/semantic-mappings', '/package-assemblies'):
            response = self.contexts['operator'].request.get(self.args.url.rstrip('/') + '/api' + path,
                         headers={'Authorization': self.authorization['operator']})
            assert response.status == 403

    def historical_binding(self):
        if not self.args.historical_task:
            self.record('historical-task-binding', 'SKIP', 'Supply an existing historical task id and expected package version')
            return
        row = self.request('operator', 'GET', '/business/tasks/' + quote(self.args.historical_task, safe=''))
        binding = row.get('environmentBinding') or row.get('binding') or row
        assert binding.get('version') == self.args.historical_version
        self.record('historical-task-binding', 'PASS', 'Existing task retains expected version; full old-task-before/after-deploy test belongs to API suite')

    def execute(self):
        from playwright.sync_api import sync_playwright
        with sync_playwright() as playwright:
            options = {'headless': not self.args.headed}
            if self.args.browser_executable:
                options['executable_path'] = self.args.browser_executable
            else:
                options['channel'] = 'chrome'
            browser = playwright.chromium.launch(**options)
            try:
                roles = {}
                for role in ('builder', 'reviewer', 'operator'):
                    try:
                        roles[role] = self.login(browser, role)
                    except Exception as exc:
                        roles[role] = False
                        self.record(role + '-oidc-login', 'FAIL', type(exc).__name__)
                if roles['builder']:
                    self.run_check('optional-reference-fixtures', self.reference_fixtures)
                    profile = self.run_check('profile-created-from-forms-and-author-cannot-review', lambda: self.create_asset('profile'))
                    mapping = self.run_check('mapping-created-from-forms-and-review-state-retained', lambda: self.create_asset('mapping'))
                    if roles['reviewer']:
                        reviewed = profile and self.run_check('independent-profile-review-and-immutability', lambda: self.review_asset('profile'))
                        if mapping:
                            self.run_check('technical-mapping-review-does-not-approve-business-semantics', lambda: self.review_asset('mapping'))
                        if reviewed and self.run_check('sop-form-canvas-advanced-definition-share-value', self.sop_fixture):
                            self.run_check('installation-parameter-and-substitution-forms', self.installation_forms)
                    else:
                        self.record('independent-review-and-sop-installation', 'SKIP', 'Reviewer role not configured')
                if roles['operator']:
                    self.run_check('ordinary-user-cannot-access-build-contracts', self.operator_boundary)
                    self.historical_binding()
            finally:
                for context in self.contexts.values():
                    context.close()
                browser.close()
                self.authorization.clear()
                self.save()
        return 1 if any(check['status'] == 'FAIL' for check in self.checks) else 2 if any(check['status'] == 'SKIP' for check in self.checks) else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:5173')
    parser.add_argument('--output', required=True)
    parser.add_argument('--browser-executable')
    parser.add_argument('--headed', action='store_true')
    parser.add_argument('--profile-id', help='Optional existing profile fixture, e.g. banking-service-domains')
    parser.add_argument('--mapping-id', help='Optional existing mapping fixture, e.g. banking-core-to-standards')
    parser.add_argument('--assembly-id', help='Optional existing assembly fixture, e.g. bank-credit-materials-1-1-0')
    parser.add_argument('--historical-task')
    parser.add_argument('--historical-version')
    args = parser.parse_args()
    if args.historical_task and not args.historical_version:
        parser.error('--historical-version is required when --historical-task is supplied')
    raise SystemExit(Acceptance(args).execute())


if __name__ == '__main__':
    main()
