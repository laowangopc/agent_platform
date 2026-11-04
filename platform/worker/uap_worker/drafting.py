"""Deterministic draft documents from Core-pinned, currently authorized fields."""
from __future__ import annotations

import json
import os
from html import escape, unescape
from urllib.parse import quote

import httpx
from jsonschema import Draft202012Validator

from .common import WorkerError, digest, redact
from .rendering import render
from .schemas import check_schema


def validate_templates(package: dict) -> None:
    templates = package.get('draftTemplates', [])
    if not isinstance(templates, list) or len(templates) > 100:
        raise WorkerError('DRAFT_DEFINITION_INVALID', 'draftTemplates must be a bounded list', 422)
    seen = set()
    from jinja2 import meta
    from .rendering import ReportEnvironment
    for template in templates:
        if not isinstance(template, dict) or not isinstance(template.get('id'), str) or template['id'] in seen:
            raise WorkerError('DRAFT_DEFINITION_INVALID', 'Draft templates require unique identities', 422)
        seen.add(template['id'])
        schema, bindings = template.get('inputSchema'), template.get('bindings')
        check_schema(schema, 'Draft inputSchema')
        if not isinstance(schema, dict) or schema.get('type') != 'object' or not isinstance(bindings, dict) or not bindings or set(schema.get('properties', {})) != set(bindings):
            raise WorkerError('DRAFT_DEFINITION_INVALID', 'Every draft input must bind a snapshot field', 422)
        if set(bindings).intersection({'data', 'context', 'result', 'self', 'loop', 'super', 'cycler', 'joiner', 'namespace', 'range', 'dict', 'lipsum'}) or not set(schema.get('required', [])).issubset(bindings):
            raise WorkerError('DRAFT_DEFINITION_INVALID', 'Draft input uses a reserved name or an unbound required field', 422)
        source = template.get('template')
        if not isinstance(source, str) or not source.strip() or len(source) > 100000:
            raise WorkerError('DRAFT_DEFINITION_INVALID', 'Draft template must contain bounded text', 422)
        try:
            names = meta.find_undeclared_variables(ReportEnvironment().parse(source))
        except Exception as exc:
            raise WorkerError('DRAFT_TEMPLATE_INVALID', 'Draft template contains invalid Jinja syntax', 422) from exc
        if not names.issubset(bindings):
            raise WorkerError('DRAFT_TEMPLATE_INVALID', 'Draft template can only refer to bound fields', 422)
        # Run the same sandbox/complexity checks used in production. Templates are
        # text: literal markup and field values both become inert HTML text.
        render('<pre>' + escape(source, quote=False) + '</pre>', {name: '预览' for name in bindings})


def render_binding(response: dict, args: dict, context: dict) -> dict:
    """Validate the exact Core serialization rather than reserializing Java floats."""
    try:
        encoded = response['bindingJson']
        if not isinstance(encoded, str) or len(encoded) > 500000 or digest(encoded.encode('utf-8')) != response['bindingDigest']:
            raise ValueError('binding digest')
        binding = json.loads(encoded)
        template_json, input_json = binding['templateCanonicalJson'], binding['inputCanonicalJson']
        if digest(template_json.encode('utf-8')) != binding['templateDigest'] or digest(input_json.encode('utf-8')) != binding['inputDigest']:
            raise ValueError('content digest')
        template, inputs = json.loads(template_json), json.loads(input_json)
        if template['id'] != args['templateId'] or template['version'] != args['templateVersion'] or context.get('agentId') not in template['agentIds']:
            raise ValueError('template identity')
        for field in ('runId', 'snapshotId'):
            if binding[field] != context[field]:
                raise ValueError('run or snapshot identity')
        if context.get('snapshotDigest') and binding['snapshotDigest'] != context['snapshotDigest']:
            raise ValueError('snapshot digest')
        if binding['packageId'] != context['packageId'] or binding['packageVersion'] != context['version']:
            raise ValueError('package identity')
        fields = set(template['bindings'])
        missing = binding['missingFields']
        if not isinstance(inputs, dict) or not isinstance(missing, list) or len(set(missing)) != len(missing) or set(inputs).intersection(missing) or set(inputs).union(missing) != fields:
            raise ValueError('input field coverage')
    except (KeyError, TypeError, ValueError, AttributeError) as exc:
        raise WorkerError('DRAFT_BINDING_INVALID', 'Core draft binding identity or content digest failed verification', 502) from exc
    check_schema(template['inputSchema'], 'Draft inputSchema')
    errors = list(Draft202012Validator(template['inputSchema']).iter_errors(inputs))
    if any(error.validator != 'required' for error in errors):
        raise WorkerError('DRAFT_INPUT_SCHEMA_INVALID', 'A bound snapshot value violates the draft input schema', 422)
    required = set(template['inputSchema'].get('required', []))
    if not required.issubset(fields):
        raise WorkerError('DRAFT_INPUT_SCHEMA_INVALID', 'Required fields must have snapshot bindings', 422)
    prepared = {**redact(inputs), **{name: '【待补：' + name + '】' for name in missing}}
    rendered = render('<pre>' + escape(template['template'], quote=False) + '</pre>', prepared)
    text = unescape(rendered['html'][5:-6])
    # Keep digest and final persisted content consistent after privacy scrubbing.
    text = redact(text)
    complete = not missing
    notice = '草稿，仅供业务复核，不能签署。' if complete else '资料未齐备草稿：' + '、'.join(missing) + '；不能签署。'
    draft = {'templateId': template['id'], 'templateVersion': template['version'],
             'draftText': notice + '\n\n' + text,
             'draftHtml': '<article data-uap-document-status="DRAFT_ONLY"><p>' + escape(notice) + '</p><pre>' + escape(text) + '</pre></article>',
             'status': 'DRAFT_ONLY', 'signable': False, 'complete': complete,
             'missingFields': missing, 'templateDigest': binding['templateDigest'],
             'inputDigest': binding['inputDigest'], 'snapshotDigest': binding['snapshotDigest'],
             'bindingDigest': response['bindingDigest'], 'snapshotId': binding['snapshotId'],
             'runId': binding['runId'], 'packageId': binding['packageId'],
             'packageVersion': binding['packageVersion'], 'citations': binding['citations'],
             'sourceMode': binding.get('sourceMode', 'unknown')}
    draft['draftDigest'] = digest(draft)
    return draft


async def generate(args: dict, context: dict) -> dict:
    base, token = os.getenv('UAP_CORE_BASE_URL', '').rstrip('/'), os.getenv('UAP_SERVICE_TOKEN', '')
    if not base or not token or not all(context.get(k) for k in ('runId', 'tenantId', 'subject', 'agentId')):
        raise WorkerError('DRAFT_BINDING_UNAVAILABLE', 'Drafting requires the authenticated Core and persisted execution', 503)
    body = {key: context[key] for key in ('tenantId', 'subject', 'agentId')}
    body.update(args)
    if context.get('workflowInvocationId'):
        body['workflowInvocationId'] = context['workflowInvocationId']
    try:
        async with httpx.AsyncClient(timeout=20, trust_env=False, follow_redirects=False) as client:
            response = await client.post(base + '/api/internal/executions/' + quote(context['runId'], safe='') + '/document-draft', headers={'X-UAP-Service-Token': token}, json=body)
            if response.status_code >= 400:
                raise WorkerError('DRAFT_BINDING_DENIED', 'Current authorization or immutable draft binding was rejected by Core', response.status_code)
            if len(response.content) > 600000:
                raise WorkerError('DRAFT_BINDING_INVALID', 'Draft binding exceeds its payload limit', 413)
            return render_binding(response.json(), args, context)
    except (httpx.HTTPError, ValueError) as exc:
        raise WorkerError('DRAFT_BINDING_UNAVAILABLE', 'Core draft binding could not be verified', 503) from exc


def collect(results: list[dict]) -> list[dict]:
    """Only completed tool/node results supply document drafts, never model prose."""
    found = {}
    for result in results:
        candidates = [result] if result.get('status') == 'DRAFT_ONLY' else result.get('documentDrafts', [])
        for draft in candidates:
            if not isinstance(draft, dict) or draft.get('status') != 'DRAFT_ONLY' or draft.get('signable') is not False:
                continue
            if draft.get('draftDigest') != digest({k: v for k, v in draft.items() if k != 'draftDigest'}):
                raise WorkerError('DRAFT_DIGEST_INVALID', 'Persisted draft body differs from its digest', 409)
            found[draft['draftDigest']] = draft
    return list(found.values())


def attach(result: dict, candidates: list[dict]) -> None:
    drafts = collect(candidates)
    if drafts:
        result['documentDrafts'] = drafts
        result['documentDraft'] = drafts[-1]
        result.setdefault('limitations', []).append('Draft documents require business review and remain unsigned; completeness does not grant signing authority.')
