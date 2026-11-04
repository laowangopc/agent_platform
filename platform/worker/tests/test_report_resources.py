"""Synthetic resource-boundary regressions, deferred until the source-completion gate."""
import pytest

from uap_worker.common import WorkerError, digest
from uap_worker.rendering import render
from uap_worker.report_html import CSP_PREFIX, protect_html, validate_html


PNG = 'data:image/png;base64,iVBORw0KGgo='


def test_report_keeps_print_styles_tables_local_links_and_static_graphics():
    html = '''<!DOCTYPE html><html><head><meta charset="utf-8"><style>
      @page { size: A4; margin: 18mm; }
      table { border-collapse: collapse; width: 100%; }
      td { border: 1px solid #333; padding: 4px; }
      .heading { background: linear-gradient(90deg, #eef, #fff); }
      .heading::after { content: "https://example.invalid is text"; }
    </style></head><body><h1 id="title" class="heading">核验报告</h1>
    <a href="#title">返回标题</a><table><tr><td>金额</td><td>12.50</td></tr></table>
    <svg xmlns="http://www.w3.org/2000/svg" width="80" height="40">
      <rect x="1" y="1" width="70" height="30" fill="#246"/>
    </svg><img alt="内联图" src="''' + PNG + '''" srcset="''' + PNG + ''' 1x, ''' + PNG + ''' 2x">
    </body></html>'''
    protected = protect_html(html)
    assert protected == '<!DOCTYPE html>' + CSP_PREFIX + html[len('<!DOCTYPE html>'):]
    assert protect_html(protected) == protected
    validate_html(protected)


@pytest.mark.parametrize('html', [
    '<img srcset="https://example.invalid/report.png 1x">',
    '<picture><source srcset="file:///C:/private.png 2x"><img alt="x"></picture>',
    '<img src="data:image/png;base64,iVBORw0KGgo=" srcset="data:image/png;base64,iVBORw0KGgo= 1x, //example.invalid/p.png 2x">',
    '<div style="background-image:image-set(\'https://example.invalid/p.png\' 1x)">x</div>',
    '<style>p{background:-webkit-image-set("file:///C:/private.png" 2x)}</style>',
    '<style>p{background:image("https://example.invalid/p.png",red)}</style>',
    r'<style>p{background:u\72l("https://example.invalid/p.png")}</style>',
    r'<style>@\69mport "https://example.invalid/report.css";</style>',
    '<style>:root{--asset:"https://example.invalid/p.png"}p{background:image-set(var(--asset) 1x)}</style>',
    '<style>p{background:image-set(attr(data-picture) 1x)}</style>',
    '<svg xmlns="http://www.w3.org/2000/svg"><image href="https://example.invalid/p.png"/></svg>',
    '<svg xmlns:xlink="http://www.w3.org/1999/xlink"><use xlink:href="file:///C:/private.svg#x"/></svg>',
    '<svg><rect fill="url(https://example.invalid/x.svg#paint)"/></svg>',
    '<div background="//example.invalid/p.png">x</div>',
    '<a href="#local" ping="https://example.invalid/ping">local</a>',
    '<img src="data:image/png;base64,iVBORw0KGgo=" attributionsrc="https://example.invalid/track">',
])
def test_external_file_and_dynamic_resource_sources_are_rejected(html):
    with pytest.raises(WorkerError) as caught:
        validate_html(html)
    assert caught.value.code == 'REMOTE_RESOURCE_DENIED'


@pytest.mark.parametrize('html', [
    '<svg><a href="#x"><animate attributeName="href" values="https://example.invalid"/></a></svg>',
    '<svg><foreignObject><iframe srcdoc="&lt;p&gt;external&lt;/p&gt;"></iframe></foreignObject></svg>',
    '<math><annotation-xml encoding="text/html"><script>run()</script></annotation-xml></math>',
    '<div onclick="run()">x</div>',
    '<meta http-equiv="refresh" content="0;url=https://example.invalid">',
    '<base href="https://example.invalid/"><a href="#x">x</a>',
    '<svg xml:base="https://example.invalid/"><use href="#x"/></svg>',
    '<meta http-equiv="Content-Security-Policy" content="default-src *">',
])
def test_active_markup_foreign_content_and_mutable_base_are_rejected(html):
    with pytest.raises(WorkerError) as caught:
        validate_html(html)
    assert caught.value.code == 'UNSAFE_HTML'


@pytest.mark.parametrize('preamble', [
    '<!DOCTYPE html>',
    '\ufeff \n<!-- report header -->\n<!doctype HTML>',
    '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Transitional//EN" "about:legacy-compat">',
])
def test_policy_insertion_preserves_document_mode_and_original_bytes(preamble):
    original = preamble + '<html><body><p>原始成果</p></body></html>'
    original_digest = digest(original.encode('utf-8'))
    protected = protect_html(original)
    assert protected.startswith(preamble + CSP_PREFIX)
    assert protected.replace(CSP_PREFIX, '', 1) == original
    assert digest(original.encode('utf-8')) == original_digest


def test_render_digest_binds_the_actual_protected_document():
    template = '<!doctype html><html><body><p>{{ title }}</p></body></html>'
    rendered = render(template, {'title': '静态报告'})
    assert rendered['html'].startswith('<!doctype html>' + CSP_PREFIX)
    assert rendered['digest'] == digest(rendered['html'].encode('utf-8'))
    assert rendered['templateDigest'] == digest(template.encode('utf-8'))


def test_markup_and_policy_growth_remain_bounded():
    with pytest.raises(WorkerError) as caught:
        protect_html('x' * 4_000_001)
    assert caught.value.code == 'REPORT_TOO_LARGE'
    with pytest.raises(WorkerError) as caught:
        protect_html('x' * 4_000_000)
    assert caught.value.code == 'REPORT_TOO_LARGE'
    with pytest.raises(WorkerError) as caught:
        validate_html('<div>' * 300 + 'x' + '</div>' * 300)
    assert caught.value.code == 'HTML_COMPLEXITY'
