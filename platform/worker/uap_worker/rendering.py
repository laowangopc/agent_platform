from __future__ import annotations

import re
from html import escape
from typing import Any

from jinja2 import StrictUndefined, TemplateError
from jinja2.sandbox import ImmutableSandboxedEnvironment

from .common import WorkerError, digest, redact
from .results import validate_result
from .report_html import protect_html, validate_html


class ReportEnvironment(ImmutableSandboxedEnvironment):
    def is_safe_attribute(self, obj: Any, attr: str, value: Any) -> bool:
        return False

    def is_safe_callable(self, obj: Any) -> bool:
        return False


def render(template: str, data: dict, context: dict | None = None, result_schema: dict | None = None, require_result: bool = False) -> dict:
    from .common import privacy_scope
    with privacy_scope({'context': context or {}, 'data': data}):
        return _render(template, data, context, result_schema, require_result)


def _render(template: str, data: dict, context: dict | None = None, result_schema: dict | None = None, require_result: bool = False) -> dict:
    result_binding = {}
    if require_result or result_schema is not None or 'result' in data:
        result_binding = validate_result(data.get('result'), result_schema)
    # Sealed applications render the structured business result plus bound
    # audit references. Full tool/Skill traces remain in artifact evidence, not
    # duplicated in the HTML template scope. Retain the existing size budget.
    from .report_projection import report_metadata
    data, context = report_metadata(data, context)
    if len(template) > 256_000:
        raise WorkerError("TEMPLATE_TOO_LARGE", "Template exceeds 256 KB")
    # Scope expansion is bounded before rendering; untrusted templates cannot call functions.
    env = ReportEnvironment(autoescape=True, undefined=StrictUndefined)
    env.globals.clear()
    env.filters = {k: v for k, v in env.filters.items() if k in {
        "escape", "e", "default", "d", "length", "join", "round", "int", "float",
        "string", "lower", "upper", "title", "trim", "replace", "tojson",
    }}
    original_join, original_replace = env.filters['join'], env.filters['replace']
    from jinja2 import pass_eval_context
    @pass_eval_context
    def bounded_join(evaluation, value, delimiter='', attribute=None):
        if attribute is not None or not isinstance(value, (list, tuple, str)):
            raise WorkerError('TEMPLATE_FILTER_INVALID', 'join accepts a concrete list without attribute lookup')
        if sum(len(str(item)) for item in value) + len(str(delimiter)) * max(0, len(value) - 1) > 4_000_000:
            raise WorkerError('REPORT_TOO_LARGE', 'join would exceed the report output budget')
        return original_join(evaluation, value, delimiter)
    @pass_eval_context
    def bounded_replace(evaluation, value, old, new, count=None):
        source, pattern, replacement = str(value), str(old), str(new)
        replacements = source.count(pattern)
        if count is not None:
            if isinstance(count, bool) or not isinstance(count, int) or count < 0:
                raise WorkerError('TEMPLATE_FILTER_INVALID', 'replace count must be a nonnegative integer')
            replacements = min(replacements, count)
        if len(source) + replacements * max(0, len(replacement) - len(pattern)) > 4_000_000:
            raise WorkerError('REPORT_TOO_LARGE', 'replace would exceed the report output budget')
        return original_replace(evaluation, source, pattern, replacement, count)
    env.filters.update(join=bounded_join, replace=bounded_replace)
    try:
        ast = env.parse(template)
    except (TemplateError, RecursionError) as exc:
        raise WorkerError("TEMPLATE_INVALID", "Report template contains invalid Jinja syntax") from exc
    # No nested loops; loop depth/output can otherwise grow exponentially in a sandbox.
    from jinja2 import nodes
    node_count = 0
    def check(node: nodes.Node, loop_depth: int = 0, tree_depth: int = 0) -> None:
        nonlocal node_count
        node_count += 1
        if node_count > 10000 or tree_depth > 64:
            raise WorkerError('TEMPLATE_COMPLEXITY', 'Template syntax exceeds the node/depth budget')
        if isinstance(node, (nodes.BinExpr, nodes.Call, nodes.Assign, nodes.AssignBlock, nodes.Macro, nodes.CallBlock, nodes.Include, nodes.Import, nodes.FromImport, nodes.Extends)):
            raise WorkerError('TEMPLATE_COMPLEXITY', 'Templates may format prepared values but cannot calculate, assign, call or import code')
        if isinstance(node, nodes.For) and node.recursive:
            raise WorkerError('TEMPLATE_COMPLEXITY', 'Recursive loops are unsupported')
        depth = loop_depth + int(isinstance(node, nodes.For))
        if depth > 1:
            raise WorkerError("TEMPLATE_COMPLEXITY", "Nested loops are not supported; flatten rows before rendering")
        for child in node.iter_child_nodes():
            check(child, depth, tree_depth + 1)
    check(ast)
    source_context = context
    if context and context.get('contextDigest'):
        from .report_projection import template_data
        data, context = template_data(ast, data, context)
    if len(str(data)) > 2_000_000:
        import logging
        safe_fields = ('summary', 'facts', 'decisions', 'citations', 'limitations', 'skills', 'result', 'objects', 'inputs', 'evidence', 'context')
        sizes = {key: len(str(data[key])) for key in safe_fields if key in data}
        if isinstance(data.get('result'), dict):
            sizes['resultFields'] = {key: len(str(data['result'][key])) for key in safe_fields if key in data['result']}
        logging.getLogger(__name__).warning('Report scope size rejection; characters=%s; publicFieldCharacterCounts=%s', len(str(data)), sizes)
        raise WorkerError("RENDER_DATA_TOO_LARGE", "Report data exceeds 2 MB")
    clean_data = redact(data)
    # Existing scene templates commonly use {{ result.summary }} while some use {{ summary }}.
    scope = {**clean_data, "data": clean_data, "context": redact(context or {})}
    try:
        chunks, size = [], 0
        for chunk in env.from_string(template).generate(**scope):
            size += len(chunk)
            if size > 4_000_000:
                raise WorkerError("REPORT_TOO_LARGE", "Rendered report exceeds 4 MB")
            chunks.append(chunk)
        html = "".join(chunks)
    except TemplateError as exc:
        raise WorkerError("TEMPLATE_INVALID", "Report template is invalid or references an absent field") from exc
    if source_context and 'sourceMode' in source_context:
        from .provenance import mode
        actual_mode = mode(data.get('result', {}).get('sourceMode', source_context.get('sourceMode')))
        label = {'mock': 'Mock 模拟数据', 'live': '正式来源数据', 'mixed': '混合来源数据', 'unknown': '来源模式未知'}[actual_mode]
        banner = '<aside data-uap-source-mode="' + actual_mode + '" style="padding:12px;border:1px solid #888;margin:12px 0">数据模式：' + escape(label) + '；环境：' + escape(str(source_context.get('environmentId', 'unknown'))) + '</aside>'
        body_tag = re.search(r'<body\b[^>]*>', html, re.I)
        html = html[:body_tag.end()] + banner + html[body_tag.end():] if body_tag else banner + html
    html = protect_html(html)
    return {'html': html, 'digest': digest(html.encode('utf-8')), 'templateDigest': digest(template.encode('utf-8')), **result_binding}
