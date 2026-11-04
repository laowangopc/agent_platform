import importlib
import sys
from types import ModuleType, SimpleNamespace
from unittest.mock import AsyncMock, MagicMock

import pytest
from fastapi.testclient import TestClient

from uap_worker.common import WorkerError

pdf_app = importlib.import_module('uap_worker.app')


@pytest.fixture
def renderer(monkeypatch):
    monkeypatch.delenv('UAP_PDF_BROWSER_CHANNEL', raising=False)
    monkeypatch.delenv('UAP_PDF_EXECUTABLE_PATH', raising=False)
    page = SimpleNamespace(route=AsyncMock(), set_content=AsyncMock(), pdf=AsyncMock(return_value=b'%PDF-1.4 synthetic PDF fixture'))
    browser = SimpleNamespace(new_page=AsyncMock(return_value=page), close=AsyncMock())
    launch = AsyncMock(return_value=browser)
    manager = MagicMock()
    manager.__aenter__ = AsyncMock(return_value=SimpleNamespace(chromium=SimpleNamespace(launch=launch)))
    manager.__aexit__ = AsyncMock(return_value=False)
    module = ModuleType('playwright.async_api')
    module.async_playwright = MagicMock(return_value=manager)
    monkeypatch.setitem(sys.modules, 'playwright.async_api', module)
    return SimpleNamespace(page=page, browser=browser, launch=launch, factory=module.async_playwright)


@pytest.mark.asyncio
@pytest.mark.parametrize('channel', ['', 'chrome', 'msedge'], ids=['cached-chromium', 'installed-chrome', 'installed-edge'])
async def test_selected_browser_keeps_report_isolation_and_pdf_contract(renderer, monkeypatch, channel):
    monkeypatch.setenv('UAP_PDF_BROWSER_CHANNEL', channel)
    response = await pdf_app.pdf_endpoint({'html': '<html><body>Self-contained report</body></html>'})
    options = {'headless': True, **({'channel': channel} if channel else {})}
    renderer.launch.assert_awaited_once_with(**options)
    renderer.browser.new_page.assert_awaited_once_with(java_script_enabled=False)
    renderer.page.route.assert_awaited_once()
    pattern, handler = renderer.page.route.call_args.args
    assert pattern == '**/*'
    request = SimpleNamespace(abort=AsyncMock())
    await handler(request)
    request.abort.assert_awaited_once_with()
    renderer.page.set_content.assert_awaited_once_with('<html><body>Self-contained report</body></html>', wait_until='domcontentloaded')
    renderer.page.pdf.assert_awaited_once_with(format='A4', print_background=True)
    renderer.browser.close.assert_awaited_once_with()
    assert response.media_type == 'application/pdf' and response.body.startswith(b'%PDF-')


@pytest.mark.asyncio
async def test_administrator_absolute_executable_is_used_without_client_override(renderer, monkeypatch, tmp_path):
    executable = tmp_path / 'managed-browser.exe'
    executable.write_bytes(b'fixture only; never launched')
    executable.chmod(0o700)
    monkeypatch.setenv('UAP_PDF_EXECUTABLE_PATH', str(executable))
    await pdf_app.pdf_endpoint({'html': '<p>Report</p>', 'channel': 'firefox', 'executable_path': '/untrusted/client/program'})
    renderer.launch.assert_awaited_once_with(headless=True, executable_path=str(executable.resolve()))


@pytest.mark.asyncio
@pytest.mark.parametrize('channel', ['chromium', 'firefox', 'Chrome'])
async def test_invalid_channel_fails_before_starting_browser(renderer, monkeypatch, channel):
    monkeypatch.setenv('UAP_PDF_BROWSER_CHANNEL', channel)
    with pytest.raises(WorkerError) as caught:
        await pdf_app.pdf_endpoint({'html': '<p>Report</p>'})
    assert caught.value.code == 'PDF_BROWSER_CONFIG_INVALID' and caught.value.status == 503
    renderer.factory.assert_not_called()


@pytest.mark.asyncio
async def test_browser_channel_and_executable_are_mutually_exclusive(renderer, monkeypatch):
    monkeypatch.setenv('UAP_PDF_BROWSER_CHANNEL', 'chrome')
    monkeypatch.setenv('UAP_PDF_EXECUTABLE_PATH', '/administrator/browser')
    with pytest.raises(WorkerError) as caught:
        await pdf_app.pdf_endpoint({'html': '<p>Report</p>'})
    assert caught.value.code == 'PDF_BROWSER_CONFIG_INVALID' and 'only one' in caught.value.message
    renderer.factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize('path_kind', ['relative', 'missing', 'directory', 'not-executable'])
async def test_invalid_executable_fails_without_browser_fallback(renderer, monkeypatch, tmp_path, path_kind):
    path = tmp_path / 'browser.exe'
    if path_kind == 'relative':
        configured = 'browser.exe'
    elif path_kind == 'directory':
        configured = str(tmp_path)
    else:
        configured = str(path)
        if path_kind == 'not-executable':
            path.write_bytes(b'fixture')
            monkeypatch.setattr(pdf_app.os, 'access', lambda *args: False)
    monkeypatch.setenv('UAP_PDF_EXECUTABLE_PATH', configured)
    with pytest.raises(WorkerError) as caught:
        await pdf_app.pdf_endpoint({'html': '<p>Report</p>'})
    assert caught.value.code == 'PDF_BROWSER_CONFIG_INVALID' and caught.value.status == 503
    renderer.factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize('html', ['<script>alert(1)</script>', '<img src="https://outside.invalid/image.png">', '<img src="file:///private/file">', '<style>@import "https://outside.invalid/style"</style>'])
async def test_unsafe_html_is_rejected_before_browser_launch(renderer, html):
    with pytest.raises(WorkerError):
        await pdf_app.pdf_endpoint({'html': html})
    renderer.factory.assert_not_called()


@pytest.mark.asyncio
@pytest.mark.parametrize('html', [None, 42, 'x' * 4_000_001], ids=['null', 'number', 'oversize'])
async def test_invalid_html_input_is_rejected(renderer, html):
    with pytest.raises(WorkerError) as caught:
        await pdf_app.pdf_endpoint({'html': html})
    assert caught.value.code == 'PDF_INPUT_INVALID'
    renderer.factory.assert_not_called()


@pytest.mark.asyncio
async def test_unavailable_selected_browser_has_explicit_failure_and_no_fallback(renderer, monkeypatch):
    monkeypatch.setenv('UAP_PDF_BROWSER_CHANNEL', 'msedge')
    renderer.launch.side_effect = RuntimeError('Browser executable unavailable')
    with pytest.raises(WorkerError) as caught:
        await pdf_app.pdf_endpoint({'html': '<p>Report</p>'})
    assert caught.value.code == 'PDF_UNAVAILABLE' and caught.value.status == 503
    assert 'no browser download was attempted' in caught.value.message
    renderer.launch.assert_awaited_once_with(headless=True, channel='msedge')


@pytest.mark.asyncio
async def test_renderer_failure_closes_browser_and_does_not_return_partial_pdf(renderer):
    renderer.page.pdf.side_effect = RuntimeError('Fixture print failure')
    with pytest.raises(WorkerError) as caught:
        await pdf_app.pdf_endpoint({'html': '<p>Report</p>'})
    assert caught.value.code == 'PDF_UNAVAILABLE'
    renderer.browser.close.assert_awaited_once_with()


def test_pdf_endpoint_preserves_service_auth_and_structured_config_errors(renderer, monkeypatch):
    monkeypatch.setenv('UAP_SERVICE_TOKEN', 'pdf-service-test-token')
    monkeypatch.setenv('UAP_PDF_BROWSER_CHANNEL', 'invalid')
    with TestClient(pdf_app.app) as client:
        assert client.post('/pdf', json={'html': '<p>Report</p>'}).status_code == 401
        response = client.post('/pdf', json={'html': '<p>Report</p>'}, headers={'X-UAP-Service-Token': 'pdf-service-test-token'})
    assert response.status_code == 503 and response.json()['code'] == 'PDF_BROWSER_CONFIG_INVALID'
    renderer.factory.assert_not_called()
