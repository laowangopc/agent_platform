"""Versioned report-only audit metadata; complete execution evidence stays archived."""
from __future__ import annotations
from .common import digest

IDENTITY = ('tenantId', 'subject', 'runId', 'environmentId', 'appId', 'deploymentRevision',
            'packageId', 'version', 'packageDigest', 'snapshotId', 'snapshotDigest', 'sourceMode')

def references(rows):
    return [{key: item[key] for key in ('id', 'bundleId', 'version', 'digest', 'compiledDigest', 'sourceStatus') if key in item}
            for item in rows if isinstance(item, dict)]

def context_metadata(context):
    result = {key: context[key] for key in IDENTITY if key in context}
    result['sources'] = context.get('sources', [])
    result['ontologyManifest'] = references(context.get('ontologyManifest', []))
    for key in ('resolvedDomainProfiles', 'resolvedSemanticMappings'):
        result[key] = references(context.get(key, []))
    assembly = context.get('assemblyManifest')
    if assembly:
        result['assemblyManifest'] = {key: assembly[key] for key in ('id', 'assemblyId', 'revision', 'digest', 'candidateDigest') if key in assembly}
        result['assemblyManifest']['manifestDigest'] = digest(assembly)
    result['contextDigest'] = digest(context)
    return result

def report_metadata(data, context):
    """Never mutate result/evidence or replace their binding digests."""
    if not context or not context.get('assemblyManifest'):
        return data, context
    result = dict(data)
    original = data.get('evidence')
    if isinstance(original, dict):
        metadata = {key: value for key, value in original.items() if value is None or isinstance(value, (str, int, float, bool))}
        metadata.update(reportProjectionVersion='1.0', fullEvidenceDigest=digest(original),
                        fullEvidenceAvailable='authorized-artifact-evidence-endpoint')
        for key in ('sources', 'factReferences', 'decisionClaims', 'decisionClaimsValidation', 'modelRoute', 'modelRoutes', 'narrativeValidation'):
            if key in original: metadata[key] = original[key]
        metadata['context'] = context_metadata(original.get('context', context))
        for key in ('ontologyManifest', 'resolvedDomainProfiles', 'resolvedSemanticMappings'):
            metadata[key] = references(original.get(key, context.get(key, [])))
        for key in ('skillExecution', 'toolExecution', 'expertDelegations', 'agentTrace', 'contextPacking'):
            if key in original:
                rows = original[key]
                metadata[key + 'Reference'] = {'digest': digest(rows), 'count': len(rows) if isinstance(rows, (list, dict)) else 1}
        metadata['skillExecution'] = [{key: row[key] for key in ('skillId', 'status', 'planDigest') if key in row}
                                     | {'outputDigest': digest(row.get('output')), 'stepsDigest': digest(row.get('steps', []))}
                                     for row in original.get('skillExecution', []) if isinstance(row, dict)]
        metadata['toolExecution'] = [{key: row[key] for key in ('capabilityId', 'effect', 'argumentsDigest', 'sourceProvenance') if key in row}
                                    | {'resultDigest': digest(row.get('result'))}
                                    for row in original.get('toolExecution', []) if isinstance(row, dict)]
        result['evidence'] = metadata
    projected_context = context_metadata(context)
    if 'context' in result: result['context'] = projected_context
    return result, projected_context


def template_data(ast, data, context):
    """Project statically referenced template fields; direct/dynamic access stays whole."""
    from jinja2 import nodes
    needs = {}
    def mark(path, full=True):
        item = needs
        for key in path: item = item.setdefault(key, {})
        if full: item[None] = True
    def path(node, aliases):
        if isinstance(node, nodes.Name):
            if node.name in aliases: return aliases[node.name]
            return () if node.name == 'data' else None if node.name == 'loop' else (node.name,)
        if isinstance(node, nodes.Getattr):
            base = path(node.node, aliases)
            return None if base is None else (*base, node.attr)
        if isinstance(node, nodes.Getitem) and isinstance(node.arg, nodes.Const) and isinstance(node.arg.value, str):
            base = path(node.node, aliases)
            return None if base is None else (*base, node.arg.value)
        return None
    def visit(node, aliases):
        if isinstance(node, nodes.For):
            collection = path(node.iter, aliases)
            if collection is not None and isinstance(node.target, nodes.Name):
                mark((*collection, '*'), False)
                nested = {**aliases, node.target.name: (*collection, '*')}
                for child in [*node.body, *node.else_]: visit(child, nested)
                if node.test is not None: visit(node.test, nested)
                return
        accessed = path(node, aliases)
        if accessed is not None:
            mark(accessed)
            return
        for child in node.iter_child_nodes(): visit(child, aliases)
    visit(ast, {})
    def project(value, selected):
        if None in selected: return value
        if isinstance(value, dict):
            output = {key: project(value[key], subtree) for key, subtree in selected.items() if key in value}
            # The shared result contract makes fact.revision optional. Keep it
            # absent from API/evidence; when a template explicitly requests it,
            # render a blank instead of aborting the otherwise valid report.
            if 'revision' in selected and 'revision' not in value and value.get('kind') in {'asserted', 'source_tool', 'agent_analysis'}:
                output['revision'] = ''
            return output
        if isinstance(value, list):
            return [project(row, selected['*']) for row in value] if '*' in selected else value
        return value
    source = {**data, 'context': context or {}}
    projected = project(source, needs)
    return projected, projected.get('context', {})
