"""Validate the local exchange contract, without changing execution JSON or fetching context URLs."""
import re
from .common import WorkerError, canonical, digest


def validate_contexts(package: dict) -> None:
    contexts = package.get('jsonLdContexts', [])
    if not isinstance(contexts, list) or len(contexts) > 32:
        raise WorkerError('JSONLD_CONTEXT_INVALID', 'At most 32 local JSON-LD contexts are permitted', 422)
    seen = set()
    for locked in contexts:
        if not isinstance(locked, dict) or set(locked) != {'id', 'version', 'digest', 'context'}:
            raise WorkerError('JSONLD_CONTEXT_INVALID', 'A locked JSON-LD context requires id, version, digest and context', 422)
        identity, version, context = locked['id'], locked['version'], locked['context']
        if not isinstance(identity, str) or not re.fullmatch(r'[A-Za-z0-9][A-Za-z0-9_.-]{0,119}', identity) or identity in seen or not isinstance(version, str) or not re.fullmatch(r'(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)', version):
            raise WorkerError('JSONLD_CONTEXT_INVALID', 'Context identifiers must be unique and versions must use major.minor.patch', 422)
        seen.add(identity)
        if not isinstance(context, dict) or not 1 <= len(context) <= 256 or len(canonical(context)) > 100_000:
            raise WorkerError('JSONLD_CONTEXT_INVALID', 'Context must contain bounded local terms', 422)
        if digest(context) != locked['digest']:
            raise WorkerError('JSONLD_CONTEXT_DIGEST_MISMATCH', 'Context digest does not match canonical UTF-8 content', 422)
        for key, value in context.items():
            if key == '@version' and value == 1.1 or key == '@protected' and isinstance(value, bool):
                continue
            if key == '@vocab' and isinstance(value, str) and re.fullmatch(r'[A-Za-z][A-Za-z0-9+.-]*:[^\s<>"{}]+', value):
                continue
            if key.startswith('@') or not key:
                raise WorkerError('JSONLD_CONTEXT_UNSAFE', 'Remote imports, base changes and scoped contexts are disabled', 422)
            if isinstance(value, str) and value and (not value.startswith('@') or value in {'@id', '@type'}):
                continue
            if not isinstance(value, dict) or not isinstance(value.get('@id'), str) or value['@id'].startswith('@') or not set(value) <= {'@id', '@type', '@prefix', '@container'} or '@type' in value and not isinstance(value['@type'], str) or '@prefix' in value and not isinstance(value['@prefix'], bool) or '@container' in value and value['@container'] != '@set':
                raise WorkerError('JSONLD_CONTEXT_UNSAFE', 'Only flat local JSON-LD term definitions are supported', 422)
