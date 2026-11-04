"""Local OIDC session regression with real Keycloak and read-only platform APIs.

Credentials stay in a private local file. No token, cookie, HAR, trace or password
is recorded. A single read response is intentionally replaced with HTTP 401 to
exercise recovery; refresh requests are sent to the actual identity service.
No realm policy is changed and no bank data or business write is performed.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import importlib.util
import json
import re
from pathlib import Path
import time
from urllib.parse import parse_qs, urlsplit


ROOT = Path(__file__).resolve().parents[2]
ORIGIN = 'http://127.0.0.1:5173'
ISSUER = 'http://localhost:8180/realms/uap'


def credentials(path):
    spec = importlib.util.spec_from_file_location('session_regression_private_input', ROOT / 'local/iteration_acceptance.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module.read_admin(path)


def run(args):
    from playwright.sync_api import sync_playwright
    output = Path(args.output).resolve()
    if output.exists():
        raise ValueError('Use a new output directory; original evidence is retained')
    output.mkdir(parents=True)
    account = credentials(args.credentials_file)
    report = {'classification': 'LOCAL_REAL_OIDC_READONLY_SESSION_REGRESSION',
        'startedAt': datetime.now(timezone.utc).isoformat(), 'checks': [],
        'scope': 'Real PKCE login, actual refresh endpoint, real logout; injected 401/403 reads only. No natural-expiry wait, bank business write, model evaluation or production qualification.',
        'passwordsOrTokensRecorded': False}
    current = 'browser-start'
    def record(name, value):
        if not value:
            raise AssertionError(name)
        report['checks'].append({'name': name, 'status': 'PASS' if value else 'FAIL'})
        save()
        print(('PASS ' if value else 'FAIL ') + name, flush=True)
    def save():
        report['counts'] = {state: sum(c['status'] == state for c in report['checks']) for state in ('PASS', 'FAIL')}
        (output / 'results.json').write_text(json.dumps(report, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    with sync_playwright() as playwright:
        browser = playwright.chromium.launch(headless=True, channel='chrome')
        context = browser.new_context(locale='zh-CN', viewport={'width': 1440, 'height': 1000})
        page = context.new_page()
        refreshes, authorizations = [], []
        http_statuses = []
        navigation = {'platform': 0, 'logoutRequests': 0}
        def navigated(frame):
            if frame == page.main_frame and frame.url.startswith(ORIGIN + '/'):
                navigation['platform'] += 1
        page.on('framenavigated', navigated)
        def response_status(response):
            url = urlsplit(response.url)
            if url.path.startswith('/api/') or url.path == '/realms/uap/protocol/openid-connect/token':
                http_statuses.append({'path': url.path, 'status': response.status})
        page.on('response', response_status)
        def observe(req):
            if req.url.startswith(ISSUER + '/protocol/openid-connect/logout'):
                navigation['logoutRequests'] += 1
            if req.url.startswith(ISSUER + '/protocol/openid-connect/token') and req.method == 'POST':
                if parse_qs(req.post_data or '').get('grant_type') == ['refresh_token']:
                    refreshes.append(True)
            if req.url.startswith(ORIGIN + '/api/'):
                token = req.headers.get('authorization', '')
                if token.startswith('Bearer '):
                    authorizations.append(token)
        page.on('request', observe)
        def login_from_form():
            report['lastStage'] = 'waiting-for-identity-login-form'
            page.locator('#username').wait_for(timeout=30000)
            if not page.url.startswith(ISSUER + '/protocol/openid-connect/auth'):
                raise AssertionError('Issuer mismatch')
            page.locator('#username').fill(account['username'])
            page.locator('#password').fill(account['password'])
            report['lastStage'] = 'submitting-identity-login'
            page.locator('#kc-login').click()
            report['lastStage'] = 'waiting-for-platform-callback'
            page.wait_for_url(lambda url: str(url).startswith(ORIGIN + '/'), timeout=30000)
            report['lastStage'] = 'waiting-for-workbench'
            page.wait_for_function("document.querySelector('.shell') || Array.from(document.querySelectorAll('button')).some(b=>b.textContent.includes('建设工作台'))", timeout=30000)
            if not page.locator('.shell').count():
                page.get_by_role('button', name=re.compile('建设工作台')).click()
            page.locator('.shell').wait_for(timeout=30000)
            page.locator('header button').filter(has_text='刷新').first.wait_for(timeout=20000)
            page.wait_for_function("!document.querySelector('header .ant-btn-loading')", timeout=30000)
        def await_logged_out(before):
            deadline = time.monotonic() + 40
            confirmed = False
            while time.monotonic() < deadline:
                if navigation['logoutRequests'] > before['logoutRequests'] and navigation['platform'] > before['platform'] and page.url.startswith(ORIGIN + '/') and page.locator('.login').count():
                    return confirmed
                if page.locator('#kc-logout').count():
                    page.locator('#kc-logout').click()
                    confirmed = True
                page.wait_for_timeout(100)
            raise AssertionError('End-session redirect did not return to platform')
        try:
            current = 'login-screen-recovery-button'
            page.goto(ORIGIN + '/#/studio', wait_until='domcontentloaded')
            page.get_by_role('button', name=re.compile('退出并清除身份会话')).wait_for(state='visible', timeout=30000)
            record(current, page.get_by_role('button', name=re.compile('退出并清除身份会话')).is_visible())
            current = 'actual-admin-pkce-login'
            page.get_by_role('button', name='账户登录 / 企业 SSO', exact=False).click()
            login_from_form()
            record(current, bool(authorizations))

            for index in range(2):
                current = 'real-refresh-after-rejected-read-' + str(index + 1)
                before = len(refreshes)
                before_token = authorizations[-1]
                async_response = {'rejected': False}
                def expired_read(route):
                    if not async_response['rejected']:
                        async_response['rejected'] = True
                        route.fulfill(status=401, content_type='application/json', body='{"code":"UNAUTHENTICATED","message":"Synthetic expired read"}')
                    else:
                        route.continue_()
                page.route('**/api/packages', expired_read)
                with page.expect_response(lambda response: response.url == ORIGIN + '/api/packages' and response.status == 200, timeout=30000):
                    page.locator('header button').filter(has_text='刷新').first.click()
                page.wait_for_function("!document.querySelector('header .ant-btn-loading')", timeout=30000)
                page.unroute('**/api/packages', expired_read)
                record(current, len(refreshes) == before + 1 and authorizations[-1] != before_token and page.locator('.shell').count() == 1)

            current = 'forbidden-read-does-not-log-out'
            before = len(refreshes)
            page.route('**/api/packages', lambda route: route.fulfill(status=403, content_type='application/json', body='{"code":"FORBIDDEN"}'))
            with page.expect_response(lambda response: response.url == ORIGIN + '/api/packages' and response.status == 403, timeout=20000):
                page.locator('header button').filter(has_text='刷新').first.click()
            page.wait_for_function("!document.querySelector('header .ant-btn-loading')", timeout=20000)
            page.unroute('**/api/packages')
            record(current, len(refreshes) == before and page.locator('.shell').count() == 1)

            current = 'actual-end-session-logout'
            # Logout must remain usable even when another API request is still loading.
            held = []
            page.route('**/api/packages', lambda route: held.append(route))
            page.locator('header button').filter(has_text='刷新').first.click()
            page.wait_for_selector('header .ant-btn-loading', timeout=10000)
            before_logout = dict(navigation)
            page.get_by_title('退出并清除身份会话', exact=True).click()
            for route in held:
                try:
                    route.abort()
                except Exception:
                    # Navigation may already have canceled this deliberately held test request.
                    pass
            page.unroute('**/api/packages')
            await_logged_out(before_logout)
            record(current, page.locator('.login').count() == 1)
            current = 'logout-requires-credentials-for-next-login'
            page.get_by_role('button', name='账户登录 / 企业 SSO', exact=False).click()
            page.locator('#username').wait_for(timeout=30000)
            record(current, page.url.startswith(ISSUER + '/protocol/openid-connect/auth'))
            current = 'actual-login-after-logout'
            login_from_form()
            record(current, page.locator('.shell').count() == 1)

            current = 'no-persisted-tokens-after-page-reload'
            page.reload(wait_until='domcontentloaded')
            page.locator('.login').wait_for(timeout=30000)
            token_storage = page.evaluate("Object.values(sessionStorage).concat(Object.values(localStorage)).some(value=>/access_token|refresh_token|Bearer eyJ/.test(value))")
            record(current, not token_storage)
            current = 'login-screen-logout-without-id-token'
            before_logout = dict(navigation)
            page.get_by_role('button', name=re.compile('退出并清除身份会话')).click()
            confirmed = await_logged_out(before_logout)
            record(current, page.locator('.login').count() == 1)
            report['identityProviderLogoutConfirmationShown'] = confirmed
            page.screenshot(path=str(output / 'login-with-session-reset.png'), full_page=True)
            current = 'session-reset-requires-credentials'
            page.get_by_role('button', name='账户登录 / 企业 SSO', exact=False).click()
            page.locator('#username').wait_for(timeout=30000)
            record(current, page.url.startswith(ISSUER + '/protocol/openid-connect/auth'))
        except Exception as exc:
            report['checks'].append({'name': current, 'status': 'FAIL', 'errorType': type(exc).__name__})
            url = urlsplit(page.url)
            report['diagnostic'] = {'lastOrigin': url.scheme + '://' + url.netloc, 'lastPath': url.path, 'authHttpStatuses': http_statuses}
            print('FAIL ' + current + ' ' + type(exc).__name__, flush=True)
        finally:
            authorizations.clear()
            context.close()
            browser.close()
            report['finishedAt'] = datetime.now(timezone.utc).isoformat()
            report['status'] = 'PASS' if report['checks'] and all(c['status'] == 'PASS' for c in report['checks']) else 'FAIL'
            save()
    return 0 if report['status'] == 'PASS' else 1


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--credentials-file', required=True)
    parser.add_argument('--output', required=True)
    raise SystemExit(run(parser.parse_args()))
