"""Prepared browser acceptance for the business portal, asset lifecycle and Harness.

Writing or importing this script performs no browser/API action. Execute only in
the authorized centralized acceptance environment. Uses an existing Chrome and
Python Playwright; it never installs dependencies or starts/restarts services.

UAP_BROWSER_BUILDER_TOKEN is preferred. Otherwise --state-file is read in memory.
UAP_BROWSER_OPERATOR_TOKEN enables the separate ordinary-user checks. Credentials
are never accepted in command arguments, screenshots, traces or result files.

An isolated draft asset and closed Harness session are retained as synthetic test
fixtures. Existing published packages are never modified. --execute-turn runs one
deterministic read task; model-backed applications are refused for that option.
"""
from __future__ import annotations

import argparse
import copy
from datetime import datetime, timezone
import json
import os
import re
from pathlib import Path
import time
import traceback
from urllib.parse import quote
import uuid


SOURCE = Path(__file__).resolve().parents[2]


class Acceptance:
    def __init__(self, args):
        self.args = args
        self.suffix = uuid.uuid4().hex[:10]
        self.builder = os.getenv('UAP_BROWSER_BUILDER_TOKEN', '')
        self.operator = os.getenv('UAP_BROWSER_OPERATOR_TOKEN', '')
        state = {}
        if not self.builder:
            state = json.loads(Path(args.state_file).read_text(encoding='utf-8'))
            self.builder = state.get('devToken', '')
        if not self.builder:
            raise ValueError('Supply an authorized builder token through the environment or protected state file')
        self.secrets = [str(v) for v in (self.builder, self.operator, state.get('serviceToken'), state.get('secretKey')) if v]
        self.output = Path(args.output or SOURCE.parent / 'evidence' / ('dual-role-browser-' + time.strftime('%Y%m%d-%H%M%S') + '-' + self.suffix)).absolute()
        if self.output.exists():
            raise ValueError('Use a new evidence output directory')
        self.screens = self.output / 'output' / 'playwright'
        self.screens.mkdir(parents=True)
        self.started = self.now()
        self.checks, self.errors, self.created = [], [], {}

    @staticmethod
    def now():
        return datetime.now(timezone.utc).isoformat()

    def clean(self, value):
        if isinstance(value, dict):
            return {k: '[REDACTED]' if any(x in k.lower() for x in ('token', 'secret', 'password', 'authorization', 'credential')) else self.clean(v) for k, v in value.items()}
        if isinstance(value, list):
            return [self.clean(v) for v in value]
        if isinstance(value, str):
            for secret in self.secrets:
                value = value.replace(secret, '[REDACTED]')
        return value

    def summary(self):
        counts = {s: sum(c['status'] == s for c in self.checks) for s in ('PASS', 'FAIL', 'SKIP')}
        data = self.clean({'classification': 'SYNTHETIC_LIVE_BROWSER', 'startedAt': self.started,
                           'updatedAt': self.now(), 'checks': self.checks, 'counts': counts,
                           'createdFixtures': self.created, 'pageErrors': self.errors,
                           'scope': 'Actual browser and configured local APIs; no mocked results, dependency installation, customer writes or production qualification. Published package fixtures are unchanged. Draft asset and closed session remain as synthetic acceptance records.'})
        (self.output / 'results.json').write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
        return counts

    def check(self, name, condition, detail=None):
        self.checks.append({'name': name, 'status': 'PASS' if condition else 'FAIL', 'detail': self.clean(detail)})
        self.summary()
        print(('PASS ' if condition else 'FAIL ') + name, flush=True)
        if not condition:
            raise AssertionError(name)

    def skip(self, name, reason):
        self.checks.append({'name': name, 'status': 'SKIP', 'detail': reason})
        self.summary()

    def snapshot(self, page, name):
        if page.get_by_role('textbox', name='访问令牌', exact=True).count():
            return  # Never capture a credential-bearing login form.
        text = self.clean(page.locator('body').aria_snapshot())
        (self.screens / (name + '.yaml')).write_text(text, encoding='utf-8')
        page.screenshot(path=str(self.screens / (name + '.png')), full_page=True)

    def api(self, client, method, path, body=None):
        response = client.request(method, path, json=body) if body is not None else client.request(method, path)
        if response.status_code >= 400:
            raise RuntimeError('API ' + method + ' ' + path + ': HTTP ' + str(response.status_code) + ' ' + self.clean(response.text[:1600]))
        return response.json()

    def login(self, page, token):
        page.goto(self.args.studio_url, wait_until='networkidle')
        field = page.get_by_role('textbox', name='访问令牌', exact=True)
        field.wait_for(state='visible')
        field.fill(token)
        page.get_by_role('button', name='进入工作台', exact=False).click()
        page.locator('.business-shell').wait_for(state='visible', timeout=30000)
        self.check('Login opens the business portal', page.get_by_role('heading', name='业务应用', exact=True).is_visible())

    @staticmethod
    def choose(page, control, text):
        control.locator('xpath=ancestor::div[contains(@class, "ant-select-selector")][1]').click()
        page.locator('.ant-select-dropdown:visible').get_by_text(text, exact=True).click()

    def table_row(self, page, text):
        for _ in range(100):
            row = page.locator('tr').filter(has=page.get_by_text(text, exact=True))
            if row.count():
                return row.first
            next_page = page.locator('.ant-pagination-next').first
            if not next_page.count() or 'ant-pagination-disabled' in (next_page.get_attribute('class') or ''):
                break
            next_page.locator('button').click()
        raise AssertionError('Synthetic fixture row is missing from the UI')

    def run(self):
        import httpx
        from playwright.sync_api import sync_playwright
        with httpx.Client(base_url=self.args.api_base.rstrip('/') + '/', headers={'Authorization': 'Bearer ' + self.builder}, timeout=90, trust_env=False, follow_redirects=False) as client, sync_playwright() as engine:
            identity = self.api(client, 'GET', 'me')
            self.check('Builder fixture has construction role', bool(set(identity.get('roles', [])) & {'ADMIN', 'BUILDER'}))
            browser = engine.chromium.launch(headless=True, channel='chrome')
            context = browser.new_context(viewport={'width': 1600, 'height': 1100}, locale='zh-CN')
            page = context.new_page()
            page.on('pageerror', lambda exc: self.errors.append(self.clean(str(exc))))
            try:
                self.login(page, self.builder)
                self.check('Business portal hides construction navigation and raw package selector', not page.get_by_role('navigation', name='主导航').count() and not page.get_by_role('combobox', name='当前领域包').count())
                self.snapshot(page, '01-business-apps')
                for label in ('我的任务', '我的成果'):
                    page.locator('.business-nav').get_by_role('button', name=label, exact=False).click()
                    page.get_by_role('heading', name=label, exact=True).wait_for(state='visible')
                    self.check('Business navigation/' + label, page.get_by_role('heading', name=label, exact=True).is_visible())
                apps = self.api(client, 'GET', 'business/apps')
                app = next((a for a in apps if self.args.package_id and a.get('readiness', {}).get('ready') and a['id'] == self.args.package_id), None)
                if app:
                    self.business_fixture(page, client, app)
                    self.asset_fixture(page, client, app)
                else:
                    self.skip('Business form, Harness and asset binding', 'No matching ready published business application; supply --package-id after centralized fixture preparation')
                self.check('No uncaught browser exceptions', not self.errors, self.errors)
                if self.operator:
                    self.operator_fixture(browser)
                else:
                    self.skip('Ordinary-user role isolation', 'UAP_BROWSER_OPERATOR_TOKEN was not provided; builder behavior is not ordinary-user authorization evidence')
            except Exception:
                self.snapshot(page, 'failure')
                raise
            finally:
                context.close()
                browser.close()

    def business_fixture(self, page, client, app):
        page.locator('.business-nav').get_by_role('button', name='业务应用', exact=False).click()
        card = page.locator('.business-app-card').filter(has=page.get_by_role('heading', name=app['name'], exact=True))
        card.get_by_role('button', name=re.compile('打\\s*开\\s*应\\s*用$')).click()
        if app['id'].startswith('browser-business-'):
            fixture = self.api(client, 'GET', 'packages/' + quote(app['id'], safe='') + '/versions/' + quote(app['version'], safe=''))
            self.check('Object UI writes use an isolated synthetic fixture', fixture.get('classification') == 'SYNTHETIC_ACCEPTANCE')
            page.get_by_role('columnheader', name='业务编号', exact=True).wait_for(state='visible')
            oid = 'browser-record-' + self.suffix
            page.get_by_role('button', name=re.compile('新建对象$')).click()
            dialog = page.get_by_role('dialog', name='新建业务对象', exact=True)
            dialog.get_by_role('textbox', name='对象标识', exact=True).fill(oid)
            dialog.get_by_placeholder('name', exact=True).fill('浏览器合成记录')
            dialog.get_by_role('spinbutton').fill('21')
            dialog.get_by_role('button', name=re.compile(r'确\s*定$')).click()
            dialog.wait_for(state='hidden')
            row = page.locator('tr').filter(has=page.get_by_text(oid, exact=True))
            row.wait_for(state='visible')
            path = 'business/apps/' + quote(app['id'], safe='') + '/objects/Item?appVersion=' + quote(app['version'], safe='')
            records = self.api(client, 'GET', path)
            self.check('Business object form persists structured values', any(o['id'] == oid and o['values'].get('amount') == 21 for o in records))
            row.get_by_role('button', name='编辑 ' + oid, exact=True).click()
            edit = page.get_by_role('dialog', name='编辑业务对象', exact=True)
            edit.get_by_role('spinbutton').fill('22.5')
            edit.get_by_role('button', name=re.compile(r'确\s*定$')).click()
            edit.wait_for(state='hidden')
            changed = next(o for o in self.api(client, 'GET', path) if o['id'] == oid)
            self.check('Business object edit advances real object revision', changed['values'].get('amount') == 22.5 and changed.get('revision') == 2)
            self.snapshot(page, '02-business-object-crud')
            page.locator('tr').filter(has=page.get_by_text(oid, exact=True)).get_by_role('button', name='删除 ' + oid, exact=True).click()
            page.get_by_role('dialog').filter(has_text='删除 ' + oid + '？').get_by_role('button', name=re.compile(r'确\s*定$')).click()
            row.wait_for(state='hidden')
            self.check('Business object deletion is reflected by the real API', all(o['id'] != oid for o in self.api(client, 'GET', path)))
        page.get_by_role('tab', name='提交事项', exact=True).wait_for(state='visible')
        page.get_by_role('tab', name='提交事项', exact=True).click()
        page.get_by_text('提交业务事项', exact=True).wait_for(state='visible')
        self.check('Business application renders a normal request form', page.get_by_role('textbox', name='业务事项', exact=True).is_visible() and not page.get_by_role('textbox', name='JSON 配置', exact=True).count())
        self.snapshot(page, '02-business-form')
        page.locator('.business-nav').get_by_role('button', name='智能助理', exact=False).click()
        page.get_by_role('button', name=re.compile('新\\s*建\\s*会\\s*话$')).click()
        modal = page.get_by_role('dialog', name='新建业务会话', exact=True)
        self.choose(page, modal.get_by_role('combobox').first, app['name'])
        title = '合成浏览器会话 ' + self.suffix
        modal.get_by_placeholder('便于后续查找').fill(title)
        self.check('Memory context is off by default', modal.get_by_role('switch').get_attribute('aria-checked') == 'false')
        modal.get_by_role('button', name=re.compile('创\\s*建\\s*会\\s*话$')).click()
        page.locator('.harness-conversation').get_by_text(title, exact=True).wait_for(state='visible')
        session = next(s for s in self.api(client, 'GET', 'harness/sessions') if s.get('title') == title)
        self.created['sessionId'] = session['id']
        self.snapshot(page, '03-harness-open')
        if self.args.execute_turn:
            package = self.api(client, 'GET', 'packages/' + quote(app['id'], safe='') + '/versions/' + quote(app['version'], safe=''))
            self.check('Requested browser turn uses a deterministic fixture without write actions', app.get('mode') == 'deterministic' and not package.get('actions') and not app.get('inputSchema', {}).get('required'))
            page.get_by_role('textbox', name='会话请求', exact=True).fill('请基于当前授权数据生成结论，并明确待补信息。')
            page.get_by_role('button', name=re.compile('发\\s*送$')).click()
            page.wait_for_function("() => document.querySelectorAll('.conversation-message.assistant').length > 0", timeout=90000)
            detail = self.api(client, 'GET', 'harness/sessions/' + quote(session['id'], safe=''))
            self.check('Deterministic Harness turn persists assistant output', any(m.get('role') == 'assistant' for m in detail.get('messages', [])))
            self.snapshot(page, '04-harness-turn')
        else:
            self.skip('Harness executing turn', '--execute-turn was not selected; session CRUD is not execution-loop verification')
        page.get_by_text('我的记忆笔记', exact=True).click()
        page.get_by_role('button', name=re.compile('添\\s*加\\s*笔\\s*记$')).click()
        memory = page.get_by_role('dialog', name='添加记忆笔记', exact=True)
        note = '合成浏览器笔记 ' + self.suffix
        memory.get_by_role('textbox', name='记忆笔记内容', exact=True).fill(note)
        memory.get_by_role('button', name=re.compile('保\\s*存\\s*笔\\s*记$')).click()
        page.locator('tr').filter(has_text=note).wait_for(state='visible')
        self.check('User note is persisted with non-authoritative-fact boundary', bool(self.api(client, 'GET', 'harness/sessions/' + quote(session['id'], safe='') + '/memories')))
        page.locator('tr').filter(has_text=note).get_by_role('button', name=re.compile('删\\s*除$')).click()
        page.get_by_role('dialog').filter(has_text='删除这条笔记？').get_by_role('button', name=re.compile('确\\s*定$')).click()
        page.locator('tr').filter(has_text=note).wait_for(state='hidden')
        page.get_by_role('button', name=re.compile('结\\s*束\\s*会\\s*话$')).click()
        page.get_by_role('dialog').filter(has_text='结束此会话？').get_by_role('button', name=re.compile('结\\s*束\\s*会\\s*话$')).click()
        page.locator('.harness-conversation .ant-tag').filter(has_text='已结束').wait_for(state='visible')
        self.check('Harness session closes persistently', self.api(client, 'GET', 'harness/sessions/' + quote(session['id'], safe=''))['status'] == 'CLOSED')

    def asset_fixture(self, page, client, app):
        package = self.api(client, 'GET', 'packages/' + quote(app['id'], safe='') + '/versions/' + quote(app['version'], safe=''))
        definition = next(a for a in package['agents'] if a['id'] == app['agentId'])
        asset_id, asset_name = 'browser-asset-' + self.suffix, '合成浏览器资产 ' + self.suffix
        self.api(client, 'POST', 'agent-assets', {'id': asset_id, 'name': asset_name, 'kind': 'agent', 'version': '1.0.0', 'definition': definition, 'evaluationPolicy': {'requiredMode': 'deterministic', 'minimumCases': 1}})
        self.created['assetId'] = asset_id
        page.get_by_role('button', name=re.compile('建\\s*设\\s*工\\s*作\\s*台$')).click()
        navigation = page.get_by_role('navigation', name='主导航')
        navigation.get_by_role('button', name='Agent 与 Skill', exact=False).click()
        page.get_by_role('combobox', name='资产类别', exact=True).wait_for(state='visible')
        page.get_by_role('button', name=re.compile('创\\s*建\\s*资\\s*产$')).wait_for(state='visible')
        page.locator('.ant-spin-spinning').wait_for(state='hidden')
        self.table_row(page, asset_name).get_by_role('button', name=re.compile('管\\s*理\\s*版\\s*本$')).click()
        page.get_by_role('button', name=re.compile('绑\\s*定\\s*候\\s*选\\s*包$')).click()
        modal = page.get_by_role('dialog', name='绑定候选领域包', exact=True)
        self.choose(page, modal.get_by_role('combobox', name='已发布候选包'), package['name'] + ' · ' + package['version'])
        self.choose(page, modal.get_by_role('combobox', name='候选能力定义'), definition.get('name') or definition['id'])
        modal.get_by_role('button', name=re.compile('同\\s*步\\s*定\\s*义\\s*并\\s*保\\s*存\\s*绑\\s*定$')).click()
        modal.wait_for(state='hidden')
        bound = self.api(client, 'GET', 'agent-assets/' + asset_id + '/versions/1.0.0')
        source = bound.get('sourcePackage', {})
        self.check('Independent draft binds an immutable candidate package', source.get('packageId') == app['id'] and source.get('version') == app['version'] and bool(source.get('digest')) and bool(source.get('dependencyDigest')))
        editor = page.get_by_role('tabpanel', name='定义与依赖', exact=True).get_by_role('textbox', name='JSON 配置', exact=True)
        changed = copy.deepcopy(bound['definition'])
        changed['instructions'] += '\n合成浏览器未保存修改 ' + self.suffix
        editor.fill(json.dumps(changed, ensure_ascii=False, indent=2))
        page.get_by_text('未保存', exact=True).wait_for(state='visible')
        navigation.get_by_role('button', name='会话与运行', exact=False).click()
        confirm = page.get_by_role('dialog').filter(has_text='离开未保存的定义？')
        confirm.wait_for(state='visible')
        self.check('Global construction navigation guards asset edits', confirm.is_visible())
        confirm.get_by_role('button', name=re.compile('取\\s*消$')).click()
        page.get_by_role('heading', name='Agent 与 Skill', exact=True).wait_for(state='visible')
        self.check('Cancelling navigation retains unsaved draft text', self.suffix in editor.input_value())
        self.snapshot(page, '05-asset-binding-and-dirty')
        page.get_by_role('button', name=re.compile('业\\s*务\\s*工\\s*作\\s*台$')).click()
        confirm = page.get_by_role('dialog').filter(has_text='离开未保存的定义？')
        confirm.get_by_role('button', name=re.compile('放\\s*弃\\s*修\\s*改\\s*并\\s*离\\s*开$')).click()
        page.locator('.business-shell').wait_for(state='visible')
        saved = self.api(client, 'GET', 'agent-assets/' + asset_id + '/versions/1.0.0')
        self.check('Discarded edit is absent from persisted asset', self.suffix not in saved['definition'].get('instructions', ''))

    def operator_fixture(self, browser):
        context = browser.new_context(viewport={'width': 1400, 'height': 1000}, locale='zh-CN')
        page = context.new_page()
        routes = []
        page.on('request', lambda request: routes.append(request.url))
        try:
            self.login(page, self.operator)
            self.check('Ordinary-user portal omits construction switch', not page.get_by_role('button', name=re.compile('建\\s*设\\s*工\\s*作\\s*台$')).count())
            self.check('Ordinary-user login avoids construction API enumeration', not any('/api/packages' in url or '/api/runs' in url for url in routes), routes)
            page.evaluate("window.location.hash='/studio'")
            page.locator('.business-shell').wait_for(state='visible')
            self.check('Direct construction hash stays in ordinary business portal', not page.get_by_role('navigation', name='主导航').count())
            self.snapshot(page, '06-ordinary-business-user')
        finally:
            context.close()


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--studio-url', default='http://127.0.0.1:5173/')
    parser.add_argument('--api-base', default='http://127.0.0.1:8088/api/')
    parser.add_argument('--state-file', default=str(SOURCE.parent / 'data/local-launch.json'))
    parser.add_argument('--package-id', help='Ready authorized synthetic business application fixture')
    parser.add_argument('--execute-turn', action='store_true')
    parser.add_argument('--output')
    args = parser.parse_args(argv)
    suite = Acceptance(args)
    try:
        suite.run()
    except Exception as exc:
        suite.checks.append({'name': 'Browser acceptance', 'status': 'FAIL', 'error': suite.clean(str(exc)), 'traceback': suite.clean(traceback.format_exc())})
        print('FAIL browser acceptance: ' + suite.clean(str(exc)), flush=True)
    counts = suite.summary()
    print('Evidence: ' + str(suite.output), flush=True)
    return 1 if counts['FAIL'] else 0


if __name__ == '__main__':
    raise SystemExit(main())
