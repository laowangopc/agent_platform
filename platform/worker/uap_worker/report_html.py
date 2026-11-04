"""Bounded self-contained report HTML/CSS. Parsing never retrieves external resources."""
from __future__ import annotations

import re

import html5lib
import tinycss2

from .common import WorkerError


REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; img-src data:; base-uri 'none'; form-action 'none'"
CSP_PREFIX = '<meta http-equiv="Content-Security-Policy" content="' + REPORT_CSP + '">'
_WS = r'[\t\n\f\r ]'
_QUOTED = r"(?:\"[^\"<>]*\"|'[^'<>]*')"
_DOCTYPE = re.compile(r'^(\ufeff?' + _WS + r'*(?:<!--[^<>\x00]*?-->' + _WS + r'*)*<!doctype' + _WS + r'+html(?:' + _WS + r'+(?:public' + _WS + r'+' + _QUOTED + r'(?:' + _WS + r'+' + _QUOTED + r')?|system' + _WS + r'+' + _QUOTED + r'))?' + _WS + r'*>)', re.I)

_FORBIDDEN = {'script', 'iframe', 'frame', 'frameset', 'object', 'embed', 'applet', 'base', 'form', 'link',
              'animate', 'animatemotion', 'animatetransform', 'set', 'discard', 'mpath'}
_URL_ATTRIBUTES = {'src', 'href', 'poster', 'background', 'data', 'codebase', 'archive', 'manifest',
                   'profile', 'longdesc', 'cite', 'usemap'}
_CSS_ATTRIBUTES = {'style', 'fill', 'stroke', 'filter', 'mask', 'clip-path', 'cursor', 'marker',
                   'marker-start', 'marker-mid', 'marker-end', 'color-profile', 'shape-outside'}
_IMAGE_FUNCTIONS = {'image-set', '-webkit-image-set', 'image', 'cross-fade', '-webkit-cross-fade', '-moz-image-rect'}
_PNG = r'data:image/png;base64,[A-Za-z0-9+/=]+'
_SRCSET = re.compile(r'\s*' + _PNG + r'(?:\s+[0-9]+(?:\.[0-9]+)?[wx])?(?:\s*,\s*' + _PNG + r'(?:\s+[0-9]+(?:\.[0-9]+)?[wx])?)*\s*')


def _resource_denied():
    raise WorkerError('REMOTE_RESOURCE_DENIED', 'Reports must be self-contained; remote and file resources are prohibited', 422)


def validate_css(css: str) -> None:
    if not css:
        return
    try:
        tokens = tinycss2.parse_component_value_list(css, skip_comments=True)
    except (ValueError, RecursionError) as error:
        raise WorkerError('UNSAFE_HTML', 'Report styles could not be safely parsed', 422) from error
    count = 0

    def walk(items, depth=0, image_source=False):
        nonlocal count
        if depth > 128:
            raise WorkerError('HTML_COMPLEXITY', 'Report styles exceed the nesting budget', 422)
        for token in items:
            count += 1
            if count > 200000:
                raise WorkerError('HTML_COMPLEXITY', 'Report styles exceed the token budget', 422)
            kind = token.type
            if kind == 'error':
                raise WorkerError('UNSAFE_HTML', 'Report styles contain invalid syntax', 422)
            if kind == 'url' or kind == 'at-keyword' and token.lower_value == 'import':
                _resource_denied()
            if kind == 'string' and image_source:
                _resource_denied()
            if kind == 'function':
                name = token.lower_name
                if name in {'url', 'src'}:
                    _resource_denied()
                if name == 'expression':
                    raise WorkerError('UNSAFE_HTML', 'Executable report styles are prohibited', 422)
                if image_source and name in {'var', 'env', 'attr'}:
                    _resource_denied()
                # type("image/png") is MIME metadata, not an image address.
                walk(token.arguments, depth + 1, False if name == 'type' else image_source or name in _IMAGE_FUNCTIONS)
            elif hasattr(token, 'content'):
                walk(token.content, depth + 1, image_source)

    walk(tokens)


def validate_html(html: str) -> None:
    if not isinstance(html, str) or len(html) > 4_000_000:
        raise WorkerError('REPORT_TOO_LARGE', 'Report HTML exceeds the 4 MB budget', 422)
    if html.count('<') > 100000:
        raise WorkerError('HTML_COMPLEXITY', 'Report markup exceeds the node budget', 422)
    try:
        root = html5lib.parse(html, treebuilder='etree', namespaceHTMLElements=True)
    except (ValueError, RecursionError) as error:
        raise WorkerError('UNSAFE_HTML', 'Report markup could not be safely parsed', 422) from error
    pending, count = [(root, 0)], 0
    while pending:
        element, depth = pending.pop()
        if not isinstance(element.tag, str):
            continue
        count += 1
        if count > 100000 or depth > 256:
            raise WorkerError('HTML_COMPLEXITY', 'Report markup exceeds its node or depth budget', 422)
        tag = element.tag.rsplit('}', 1)[-1].lower()
        attrs = {key.rsplit('}', 1)[-1].lower(): value.strip() for key, value in element.attrib.items()}
        if tag in _FORBIDDEN:
            raise WorkerError('UNSAFE_HTML', 'Active elements are prohibited in reports', 422)
        if tag == 'meta':
            charset = set(attrs) == {'charset'} and attrs['charset'].lower() in {'utf-8', 'utf8'}
            policy = set(attrs) == {'http-equiv', 'content'} and attrs['http-equiv'].lower() == 'content-security-policy' and attrs['content'] == REPORT_CSP
            if not (charset or policy):
                raise WorkerError('UNSAFE_HTML', 'Only report encoding and the fixed resource policy are allowed in metadata', 422)
        for original, raw in element.attrib.items():
            name, value = original.rsplit('}', 1)[-1].lower(), raw.strip()
            if name.startswith('on') or name in {'srcdoc', 'action', 'formaction'} or original.lower() in {'xml:base', '{http://www.w3.org/xml/1998/namespace}base'}:
                raise WorkerError('UNSAFE_HTML', 'Active attributes and base-address changes are prohibited', 422)
            if name in {'ping', 'attributionsrc'} and value:
                _resource_denied()
            if name in {'srcset', 'imagesrcset'} and value and not _SRCSET.fullmatch(value):
                _resource_denied()
            if name in _URL_ATTRIBUTES and value:
                fragment = name in {'href', 'usemap'} and value.startswith('#')
                embedded_png = name == 'src' and value.startswith('data:image/png;base64,')
                if not (fragment or embedded_png):
                    _resource_denied()
            if name in _CSS_ATTRIBUTES:
                validate_css(value)
        if tag == 'style':
            validate_css(''.join(element.itertext()))
        pending.extend((child, depth + 1) for child in element)


def protect_html(html: str) -> str:
    validate_html(html)
    # Preserve a well-formed doctype so adding protection does not introduce quirks mode.
    # Only inert, fully recognized preamble text may precede the fixed policy.
    doctype = _DOCTYPE.match(html)
    position = doctype.end() if doctype else 0
    protected = html if html[position:].startswith(CSP_PREFIX) else html[:position] + CSP_PREFIX + html[position:]
    if len(protected) > 4_000_000:
        raise WorkerError('REPORT_TOO_LARGE', 'Protected report HTML exceeds the 4 MB budget', 422)
    return protected
