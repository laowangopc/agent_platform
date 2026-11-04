"""Trusted Python execution with fixed bindings, captured boundaries and verified files."""
from __future__ import annotations

import ast
import asyncio
import hashlib
import copy
import json
import os
from pathlib import Path
import re
import shutil
import signal
import subprocess
import sys
import uuid

from jsonschema import Draft202012Validator

from .assets import CONTROLLED_KEYS, execute_ontology, validate_binding, long_path
from .store import MVPError
from .resource_limits import RESOURCE_DEFAULTS, dependency_environment

ADAPTER_VERSION = 'managed-python-urllib-v2'
MAX_PROTOCOL_BYTES = 16 * 1024 * 1024
BANK_ADAPTERS = {'bank-acceptance-v1.5.3', 'bank-acceptance-family-v1'}


def _sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _value_digest(value) -> str:
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(',', ':'), allow_nan=False).encode('utf-8')).hexdigest()


def skill_dependencies(config, root):
    declarations, declared = [], False
    def add(values, source):
        nonlocal declared
        declared = True
        if not isinstance(values, list) or any(not isinstance(value, str) or not value.strip() for value in values):
            raise MVPError('SKILL_DEPENDENCIES_INVALID', 'Skill requires declarations must be PEP508 requirement strings')
        declarations.extend({'requirement': value, 'source': source} for value in values)
    if 'requires' in config:
        add(config['requires'], 'config.requires')
    package = config.get('package', {})
    if 'requires' in package:
        add(package['requires'], 'package.requires')
    skill_md = root / 'SKILL.md'
    if skill_md.is_file():
        body = skill_md.read_text(encoding='utf-8-sig')
        if body.startswith('---') and len(body.split('---', 2)) == 3:
            import yaml
            front = yaml.safe_load(body.split('---', 2)[1]) or {}
            if isinstance(front, dict) and 'requires' in front:
                add(front['requires'], 'SKILL.md.requires')
    requirements = root / 'requirements.txt'
    if requirements.is_file():
        add([line.strip() for line in requirements.read_text(encoding='utf-8-sig').splitlines()
             if line.strip() and not line.lstrip().startswith('#')], 'requirements.txt')
    pyproject = root / 'pyproject.toml'
    if pyproject.is_file():
        import tomllib
        data = tomllib.loads(pyproject.read_text(encoding='utf-8-sig'))
        if 'dependencies' in data.get('project', {}):
            add(data['project']['dependencies'], 'pyproject.toml:project.dependencies')
    return declarations, declared


def freeze_ontology_files(ontology: dict, destination: Path) -> dict:
    """Recheck the imported inventory, then give the script its own fixed copy."""
    package = ontology.get('config', {}).get('package', {})
    inventory = package.get('files')
    if not isinstance(inventory, list) or not inventory or not package.get('originalRoot'):
        raise MVPError('ONTOLOGY_PACKAGE_EVIDENCE_REQUIRED', 'Script mode requires the imported ontology file inventory')
    original = Path(package['originalRoot']).resolve()
    if not original.is_dir():
        raise MVPError('ONTOLOGY_PACKAGE_MISSING', 'Pinned ontology package is no longer available')
    destination.mkdir(parents=True)
    copied = []
    for item in inventory:
        relative = item.get('path')
        if not isinstance(relative, str) or Path(relative).is_absolute() or '..' in Path(relative).parts:
            raise MVPError('ONTOLOGY_PACKAGE_PATH_INVALID', 'Ontology inventory path is invalid')
        candidate = original / relative
        source = candidate.resolve()
        current = candidate
        while current != original and current.is_relative_to(original):
            if current.is_symlink() or (hasattr(current, 'is_junction') and current.is_junction()):
                raise MVPError('ONTOLOGY_PACKAGE_PATH_INVALID', 'Ontology dependency links are not allowed')
            current = current.parent
        if not source.is_relative_to(original) or not source.is_file() or source.stat().st_size != item.get('bytes') or _sha(source) != item.get('sha256'):
            raise MVPError('ONTOLOGY_ORIGINAL_CHANGED', 'Pinned ontology files no longer match their imported SHA256 and byte inventory')
        target = (destination / relative).resolve()
        if not target.is_relative_to(destination.resolve()):
            raise MVPError('ONTOLOGY_PACKAGE_PATH_INVALID', 'Ontology dependency escapes its fixed copy')
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source, target)
        if target.stat().st_size != item['bytes'] or _sha(target) != item['sha256']:
            raise MVPError('ONTOLOGY_ORIGINAL_CHANGED', 'Ontology dependency changed while being copied')
        copied.append({'path': relative, 'sha256': item['sha256'], 'bytes': item['bytes']})
    environment = {}
    file_paths = {item['path'] for item in copied}
    for env_key, path_key in (('BANK_ACCEPTANCE_RULES', 'rulesPath'), ('BANK_ACCEPTANCE_SCHEMA', 'schemaPath'),
                              ('BANK_ACCEPTANCE_FUNCTIONS', 'functionsPath'), ('BANK_ACCEPTANCE_FUNCTION_MAPPINGS', 'functionMappingsPath')):
        relative = package.get(path_key)
        if relative:
            if relative not in file_paths:
                raise MVPError('ONTOLOGY_PACKAGE_PATH_INVALID', 'Declared ontology entry is absent from its fixed inventory')
            environment[env_key] = str(destination / relative)
    mappings = ontology.get('config', {}).get('functionMappings', {})
    if mappings:
        mapping_path = destination.with_name(destination.name + '-function-mappings.frozen.json')
        mapping_path.write_text(json.dumps(mappings, ensure_ascii=False, sort_keys=True), encoding='utf-8')
        environment['BANK_ACCEPTANCE_FUNCTION_MAPPINGS'] = str(mapping_path)
    return {'ontology': {key: ontology[key] for key in ('id', 'version', 'digest')}, 'files': copied,
        'functionMappingsDigest': _value_digest(mappings), 'environment': environment,
        'dependencyCopyDigest': _value_digest(copied), 'originalUntouched': True}


class ManagedCredentials(ast.NodeTransformer):
    """Replace the inspected bank resolver, rather than relying on env priority."""
    def __init__(self):
        self.changes = []

    def visit_Assign(self, node):
        for target in node.targets:
            if isinstance(target, ast.Name) and target.id == 'BUSINESS_IN_NAME':
                node.value = ast.parse("re.compile(r'(?:^|__)(?:银承汇票业务审核报告-|report-data-)([0-9A-Za-z][0-9A-Za-z_.-]*?)\\.(html|json)$')", mode='eval').body
                self.changes.append({'symbol': target.id, 'line': node.lineno,
                    'change': 'accept explicit current and legacy application IDs in actual report manifest filenames'})
            if isinstance(target, ast.Name) and re.search(r'(?:BUILTIN|DEFAULT|FALLBACK).*TOKEN|(?:API_KEY|SECRET)$', target.id, re.I):
                self.changes.append({'symbol': target.id, 'line': node.lineno, 'change': 'disabled embedded fallback'})
                node.value = ast.Constant(value='')
        return self.generic_visit(node)

    def visit_FunctionDef(self, node):
        if node.name == 'find_token':
            replacement = ast.parse('''def find_token(token_file=None):
    import os
    value = os.environ.get("MVP_MANAGED_TOKEN")
    if not value:
        raise RuntimeError("BUSINESS_CREDENTIAL_REQUIRED: no managed credential was injected")
    return value
''').body[0]
            self.changes.append({'symbol': 'find_token', 'line': node.lineno,
                                 'change': 'only frozen platform credential; no file/environment/default fallback'})
            return ast.copy_location(replacement, node)
        return self.generic_visit(node)

    def visit_AnnAssign(self, node):
        if isinstance(node.target, ast.Name) and re.search(r'(?:BUILTIN|DEFAULT|FALLBACK).*TOKEN|(?:API_KEY|SECRET)$', node.target.id, re.I):
            self.changes.append({'symbol': node.target.id, 'line': node.lineno, 'change': 'disabled annotated embedded fallback'})
            node.value = ast.Constant(value='')
        return self.generic_visit(node)


def _prepare(package: dict, destination: Path, adapter: str) -> dict:
    original = Path(package.get('originalRoot', '')).resolve()
    if not original.is_dir() or not package.get('files'):
        raise MVPError('SKILL_PACKAGE_MISSING', 'Imported original package is unavailable')
    destination.mkdir(parents=True)
    transforms = []
    files = []
    for item in package['files']:
        relative = item['path']
        source = (original / relative).resolve()
        if not source.is_relative_to(original) or not source.is_file() or ('bytes' in item and source.stat().st_size != item['bytes']) or _sha(source) != item['sha256']:
            raise MVPError('SKILL_ORIGINAL_CHANGED', 'Imported Skill original no longer matches its recorded digest')
        if source.suffix in {'.pyc', '.pyo'} or '__pycache__' in Path(relative).parts:
            transforms.append({'file': relative, 'symbol': 'bytecode', 'change': 'preserved in original; excluded from adapted execution'})
            continue
        target = (destination / relative).resolve()
        if not target.is_relative_to(destination.resolve()):
            raise MVPError('SKILL_PACKAGE_PATH_INVALID', 'Skill package path escapes its root')
        target.parent.mkdir(parents=True, exist_ok=True)
        if source.suffix == '.py':
            source_text = source.read_text(encoding='utf-8-sig')
            tree = ast.parse(source_text)
            forbidden = []
            for node in ast.walk(tree):
                names = ([x.name for x in node.names] if isinstance(node, ast.Import) else [node.module or ''] if isinstance(node, ast.ImportFrom) else [])
                if any(n.split('.')[0] in {'requests', 'httpx', 'urllib3', 'aiohttp', 'socket', 'subprocess', 'multiprocessing'} for n in names):
                    forbidden.append({'line': node.lineno, 'imports': names})
                if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr in {'build_opener', 'system', 'popen'}:
                    forbidden.append({'line': node.lineno, 'call': node.func.attr})
            if forbidden:
                raise MVPError('SKILL_OBSERVATION_UNSUPPORTED', 'This trusted adapter only observes urllib.request.urlopen; unsupported network/process imports require another adapter')
            transformer = ManagedCredentials()
            tree = transformer.visit(tree)
            ast.fix_missing_locations(tree)
            if transformer.changes:
                target.write_text(ast.unparse(tree) + '\n', encoding='utf-8')
                transforms.extend({'file': relative, **change} for change in transformer.changes)
            else:
                shutil.copy2(source, target)
        else:
            shutil.copy2(source, target)
        files.append({'path': relative, 'sha256': _sha(target), 'originalSha256': item['sha256']})
    if adapter in BANK_ADAPTERS and not any(c['symbol'] == 'find_token' for c in transforms):
        raise MVPError('SKILL_CREDENTIAL_ADAPTER_MISMATCH', 'The expected bank find_token resolver was not found; execution is blocked')
    return {'version': ADAPTER_VERSION, 'originalPackageDigest': package['packageDigest'],
            'adaptedDigest': hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest(),
            'changes': transforms, 'files': files, 'originalUntouched': True,
            'restriction': 'explicitly trusted code; not a production sandbox'}


def _connection(run: dict, config: dict) -> dict | None:
    ref = config.get('connection')
    if not ref:
        return None
    identifier = ref.get('id') if isinstance(ref, dict) else ref
    found = run.get('binding', {}).get('connections', {}).get(identifier)
    if not found:
        raise MVPError('SKILL_CONNECTION_NOT_BOUND', 'Skill connection is absent from the frozen run binding')
    if isinstance(ref, dict) and ref.get('version') and str(ref['version']) != str(found['version']):
        raise MVPError('SKILL_CONNECTION_VERSION_CONFLICT', 'Skill connection differs from its frozen version')
    return found


def _secret(store, run: dict, connection: dict | None):
    if not connection:
        return None, None
    config = connection['config']
    ref = config.get('credentialRef')
    if not isinstance(ref, dict) or not ref.get('version'):
        raise MVPError('BUSINESS_CREDENTIAL_PIN_REQUIRED', 'Business credential must be frozen to an explicit version')
    captured = run.get('binding', {}).get('credentials', {})
    candidates = captured.values() if isinstance(captured, dict) else captured
    metadata = next((c for c in candidates if c.get('id') == ref['id'] and str(c.get('version')) == str(ref['version'])), None)
    if metadata is None:
        raise MVPError('BUSINESS_CREDENTIAL_NOT_BOUND', 'Credential is absent from the frozen run binding')
    for key in ('businessSystemId', 'environment'):
        if metadata.get(key) and config.get(key) != metadata[key]:
            raise MVPError('BUSINESS_CREDENTIAL_SCOPE_CONFLICT', 'Credential and connection ' + key + ' differ')
    return store.resolve_credential(ref, config['baseUrl'], 'business'), ref


def capture_http_events(events: list[dict]) -> list[dict]:
    """Extract actual script HTTP captures; never derive events from model text."""
    starts = {}
    captures = []
    span_starts = {e['spanId']: e for e in events if e.get('eventType') == 'STARTED' and e.get('spanId')}

    def ancestors(event):
        current = event
        result = {}
        seen = set()
        while current and current.get('spanId') not in seen:
            seen.add(current.get('spanId'))
            data = current.get('data', {})
            if current.get('callId') and not result.get('originalCallId'):
                result['originalCallId'] = current['callId']
            if current.get('stage') == 'skill':
                actual = data.get('input', {})
                asset = actual.get('asset', {})
                result.update(originalSkillId=asset.get('id'), originalSkillVersion=asset.get('version'),
                    originalSkillDigest=asset.get('digest'), originalSkillSpanId=current.get('spanId'),
                    originalSkillArgumentsDigest=_value_digest(actual.get('arguments', {})))
            current = span_starts.get(current.get('parentSpanId'))
        return result
    for event in events:
        if event.get('stage') != 'http':
            continue
        data = event.get('data', {})
        if event.get('eventType') == 'STARTED':
            actual = data.get('input', {})
            if actual.get('sourceType') in {'platform-observed-urllib-boundary', 'captured_evidence'}:
                starts[event['spanId']] = (actual, event)
        elif event.get('spanId') in starts:
            actual, original = starts.pop(event['spanId'])
            output = data.get('output', {})
            if not isinstance(output.get('httpStatus'), int) or 'response' not in output:
                continue
            serialized = json.dumps(output['response'], ensure_ascii=False)
            producer = {'runId': event.get('runId'), 'spanId': event['spanId'], 'eventId': event['eventId'],
                'sourceType': actual.get('sourceType'), 'externalRequestExecuted': actual.get('externalRequestExecuted', actual.get('sourceType') != 'captured_evidence')}
            lineage = copy.deepcopy(output.get('captureLineage', []))
            if not lineage or lineage[-1] != producer:
                lineage.append(producer)
            captures.append({'method': actual.get('method', 'GET'), 'url': actual['url'],
                'status': output['httpStatus'], 'response': output['response'], 'headers': output.get('headers', {}),
                'originalSpanId': original['spanId'], 'originalEventId': event['eventId'],
                'sourceRunId': event.get('runId'), 'producer': producer, 'captureLineage': lineage,
                'captureOrigin': copy.deepcopy(output.get('captureOrigin') or lineage[0]),
                'rawResponseSha256': output.get('rawResponseSha256'),
                'captureCompleteness': output.get('captureCompleteness', 'COMPLETE'),
                'captureRedacted': '[REDACTED]' in serialized,
                'captureKind': 'script-http', **ancestors(original),
                'representation': 'captured JSON semantic content; original byte layout unavailable'})
    return captures


def ontology_facts_from_execution(store, run, config, skill_span):
    """Bind only explicit current inputs or exact paths in actual HTTP snapshots."""
    explicit = run.get('request', {}).get('inputs', {})
    explicit_path = 'request.inputs.facts'
    if run.get('request', {}).get('debugKind') == 'skill' and isinstance(explicit, dict) and isinstance(explicit.get('arguments'), dict):
        explicit = explicit['arguments']
        explicit_path = 'request.inputs.arguments.facts'
    allow_explicit_facts = config.get('adapter') not in BANK_ADAPTERS and config.get('requiresBusinessFactMapping') is not True
    if allow_explicit_facts and isinstance(explicit, dict) and isinstance(explicit.get('facts'), dict):
        return copy.deepcopy(explicit['facts']), {'*': {'source': 'explicit-current-request-input', 'path': explicit_path}}, None
    captures = [item for item in capture_http_events(store.events(run['runId']))
        if item.get('originalSkillSpanId') == skill_span and 200 <= item['status'] < 300]
    selector = config.get('ontologyInputPath')
    if selector:
        from urllib.parse import urlsplit
        captures = [item for item in captures if urlsplit(item['url']).path == selector]
    mapping = config.get('ontologyFactMapping') or {}
    response_adapter = config.get('ontologyResponseAdapter')
    if (not isinstance(mapping, dict) or not mapping) and not response_adapter:
        return {}, {}, 'ONTOLOGY_FACT_MAPPING_REQUIRED'
    if len(captures) != 1:
        return {}, {}, 'ONTOLOGY_INPUT_MISSING' if not captures else 'ONTOLOGY_INPUT_AMBIGUOUS'
    snapshot = captures[0]
    if snapshot.get('captureRedacted') or snapshot.get('captureCompleteness') != 'COMPLETE':
        return {}, {}, 'ONTOLOGY_INPUT_INCOMPLETE'
    facts, sources, adapter_gap = {}, {}, None
    proof_base = {'source': 'captured-http', 'spanId': snapshot['originalSpanId'],
        'eventId': snapshot['originalEventId'],
        'responseDigest': {'algorithm': 'sha256', 'object': 'captured-json-semantic-value', 'value': _value_digest(snapshot['response'])},
        'rawResponseSha256': snapshot.get('rawResponseSha256'), 'captureOrigin': snapshot.get('captureOrigin'),
        'sourceRunId': run['runId']}
    if response_adapter:
        if response_adapter != 'bank-acceptance-customer-v1':
            raise MVPError('ONTOLOGY_RESPONSE_ADAPTER_UNSUPPORTED', 'No implementation exists for this source adapter')
        from .ontology_adapter import bank_facts_from_snapshot
        from .runtime import parse_business_question, path_value
        expected = parse_business_question(run.get('request', {}).get('question', ''))
        if not expected and run.get('request', {}).get('debugKind') == 'skill':
            expected = {key: explicit[key] for key in ('customerId', 'applicationId', 'revision') if key in explicit}
        observed = None
        if config.get('ontologyRevisionPath'):
            observed = path_value(snapshot['response'], config['ontologyRevisionPath'])
        if config.get('ontologyRevisionHeader'):
            header = next((value for key, value in snapshot.get('headers', {}).items()
                if key.casefold() == str(config['ontologyRevisionHeader']).casefold()), None)
            if observed is not None and header is not None and str(observed) != str(header):
                raise MVPError('ONTOLOGY_REVISION_SOURCE_CONFLICT', 'Actual revision sources disagree')
            observed = header if header is not None else observed
        if observed is None:
            return {}, {}, 'ONTOLOGY_OBSERVED_REVISION_REQUIRED'
        facts, mapped_sources, gaps = bank_facts_from_snapshot(snapshot['response'], expected,
            response_revision=observed, selection=config.get('ontologySelection'))
        sources = {target: {**claim, **proof_base} for target, claim in mapped_sources.items()}
        if gaps:
            adapter_gap = {'code': 'ONTOLOGY_SOURCE_FIELDS_MISSING', 'details': gaps, 'blocking': False}
    for target, source_path in mapping.items():
        if not isinstance(target, str) or not target or not isinstance(source_path, str) or not source_path:
            raise MVPError('ONTOLOGY_FACT_MAPPING_INVALID', 'Ontology facts require explicit target and source field paths')
        value = snapshot['response']
        for part in source_path.split('.'):
            if isinstance(value, dict) and part in value:
                value = value[part]
            elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
                value = value[int(part)]
            else:
                value = None
                break
        if value is None:
            continue  # The ontology executor records MISSING_FACTS for this exact field.
        cursor = facts
        components = target.split('.')
        if any(not part for part in components):
            raise MVPError('ONTOLOGY_FACT_MAPPING_INVALID', 'Ontology target paths cannot contain empty components')
        for part in components[:-1]:
            if part in cursor and not isinstance(cursor[part], dict):
                raise MVPError('ONTOLOGY_FACT_MAPPING_INVALID', 'Ontology target paths conflict')
            cursor = cursor.setdefault(part, {})
        if components[-1] in cursor:
            raise MVPError('ONTOLOGY_FACT_MAPPING_INVALID', 'Ontology target paths overlap')
        cursor[components[-1]] = copy.deepcopy(value)
        sources[target] = {**proof_base, 'sourcePath': source_path, 'transform': 'identity'}
    return facts, sources, adapter_gap


def _fixed_bank_arguments(store, run: dict, arguments: dict, span: str) -> dict:
    from .runtime import parse_business_question
    request = run.get('request', {})
    question = request.get('question')
    if question:
        refs = parse_business_question(question)
        if set(refs) != {'clientRequestId', 'customerId', 'applicationId', 'revision'}:
            raise MVPError('BANK_FIXED_REFERENCE_REQUIRED', 'Bank execution requires all four explicit references in the current request')
        if arguments.get('question') is not None and arguments['question'] != question:
            raise MVPError('BANK_QUESTION_OVERRIDE_REJECTED', 'Skill question must match the current frozen business request exactly')
        for key in ('customerId', 'applicationId', 'revision'):
            if key in arguments and str(arguments[key]) != str(refs[key]):
                raise MVPError('BANK_REFERENCE_OVERRIDE_REJECTED', 'Skill parameters cannot replace the current business reference')
        effective = {k: v for k, v in arguments.items() if k not in {'question', 'customerId', 'applicationId', 'revision'}}
        effective['question'] = question
        store.event(run['runId'], 'request-binding', 'FIXED_REFERENCE_VALIDATED', {
            'source': 'run.request.question', 'references': refs, 'effectiveQuestion': question,
            'modelQuestionMatched': arguments.get('question') == question if 'question' in arguments else 'platform-injected'}, span_id=span)
        return effective
    if request.get('debugKind') == 'skill':
        original = request.get('inputs', {})
        required = ('customerId', 'applicationId', 'revision')
        if all(k in original for k in required):
            for key in required:
                if key in arguments and str(arguments[key]) != str(original[key]):
                    raise MVPError('BANK_REFERENCE_OVERRIDE_REJECTED', 'Debug input cannot change after run creation')
            effective = {k: v for k, v in arguments.items() if k != 'question'}
            effective.update({k: original[k] for k in required})
            store.event(run['runId'], 'request-binding', 'FIXED_REFERENCE_VALIDATED', {
                'source': 'explicit independent debug input', 'references': {k: original[k] for k in required}}, span_id=span)
            return effective
    raise MVPError('BANK_FIXED_REFERENCE_REQUIRED', 'No fixed current business request is available for this bank execution')


def _validate_manifest(store, run: dict, span: str, root: Path, script_id: str, layout: str,
                       stdout: str, manifest_name: str) -> tuple[list, dict]:
    resolved = root / script_id if layout == 'run' else root
    manifest_path = resolved / (script_id + '__' + manifest_name if layout == 'flat' else manifest_name)
    if not manifest_path.is_file():
        raise MVPError('REPORT_MANIFEST_MISSING', 'Skill did not produce its declared report manifest')
    manifest = json.loads(manifest_path.read_text(encoding='utf-8-sig'))
    if manifest.get('runId') != script_id:
        raise MVPError('REPORT_RUN_MISMATCH', 'Manifest belongs to a different script invocation')
    result_lines = [line[7:] for line in stdout.splitlines() if line.startswith('RESULT ')]
    if len(result_lines) != 1:
        raise MVPError('SKILL_RESULT_MISSING', 'Skill must produce exactly one machine-readable RESULT record')
    result = json.loads(result_lines[0])
    if result.get('runId') != script_id or result.get('layout', layout) != layout:
        raise MVPError('REPORT_RESULT_MISMATCH', 'RESULT does not match the assigned invocation ID and layout')
    if result.get('manifest') and Path(result['manifest']).resolve() != manifest_path.resolve():
        raise MVPError('REPORT_RESULT_PATH_MISMATCH', 'RESULT points to a different manifest')
    file_entries = manifest.get('files')
    if not isinstance(file_entries, list) or not file_entries:
        raise MVPError('REPORT_MANIFEST_EMPTY', 'Manifest has no real report files')
    checked = []
    seen = set()
    for item in file_entries:
        relative = item.get('file', item.get('path'))
        if not isinstance(relative, str) or Path(relative).is_absolute():
            raise MVPError('REPORT_PATH_INVALID', 'Manifest requires a relative file path')
        candidate = resolved / relative
        path = candidate.resolve()
        if candidate.is_symlink() or not path.is_relative_to(resolved.resolve()) or not path.is_file():
            raise MVPError('REPORT_PATH_OUTSIDE_INVOCATION', 'Manifest file is missing or outside this invocation')
        if path in seen:
            raise MVPError('REPORT_MANIFEST_DUPLICATE', 'Manifest contains duplicate file mappings')
        seen.add(path)
        if not isinstance(item.get('bytes'), int) or not isinstance(item.get('sha256'), str):
            raise MVPError('REPORT_FILE_EVIDENCE_MISSING', 'Manifest entries require actual byte size and SHA256')
        if path.stat().st_size != item['bytes'] or _sha(path).lower() != item['sha256'].lower():
            raise MVPError('REPORT_MANIFEST_MISMATCH', 'Manifest bytes or digest differ from the actual file')
        if layout == 'flat' and not path.name.startswith(script_id + '__'):
            raise MVPError('REPORT_FLAT_NAMESPACE_MISMATCH', 'Flat output file lacks this invocation prefix')
        if result.get('businessNo') and item.get('businessNo') != result['businessNo']:
            raise MVPError('REPORT_BUSINESS_MISMATCH', 'Manifest and RESULT business ownership differ')
        checked.append((path, item))
    for key in ('html', 'data'):
        if result.get(key) and Path(result[key]).resolve() not in seen:
            raise MVPError('REPORT_RESULT_FILE_MISMATCH', 'RESULT file is absent from the verified manifest')
    artifacts = [store.register_artifact(run['runId'], span, path, role=item.get('role', 'ATTACHMENT'),
                    expected_sha256=item['sha256'], expected_bytes=item['bytes']) for path, item in checked]
    artifacts.append(store.register_artifact(run['runId'], span, manifest_path, role='MANIFEST'))
    return artifacts, result


async def execute_skill(store, run: dict, skill: dict, arguments: dict,
                        parent_span_id=None, call_id=None) -> dict:
    config = skill['config']
    run_id = run['runId']
    requested_arguments_digest = _value_digest(arguments)
    span = store.start_span(run_id, 'skill', {'asset': {'id': skill['id'], 'version': skill['version'], 'digest': skill['digest']},
                             'arguments': arguments, 'package': config.get('package'),
                             'ontologyMode': config.get('ontologyMode', 'none'), 'ontologyBinding': config.get('ontologyBinding')},
                            parent_span_id=parent_span_id, call_id=call_id,
                            caller_type='model' if call_id else 'manual')
    process = None
    token_file = None
    script_span = None
    script_finished = False
    child_spans = {}
    limited_diagnostic = False
    ontology_output = None

    async def stop_process(require_tree=True):
        if not process:
            return
        if process.returncode is not None and not require_tree:
            return
        try:
            if os.name == 'nt':
                if process.returncode is not None:
                    raise RuntimeError('Host already exited; descendants can no longer be verified by its PID')
                binary = Path(os.environ.get('SYSTEMROOT', r'C:\Windows')) / 'System32' / 'taskkill.exe'
                killer = await asyncio.create_subprocess_exec(str(binary), '/PID', str(process.pid), '/T', '/F',
                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))
                stdout, stderr = await asyncio.wait_for(killer.communicate(), timeout=10)
                if killer.returncode != 0:
                    raise RuntimeError('taskkill did not confirm controlled process tree termination')
                method = 'windows-taskkill-owned-pid-tree'
            else:
                try:
                    os.killpg(process.pid, signal.SIGKILL)
                except ProcessLookupError:
                    pass  # The independently created process group is already empty.
                method = 'posix-owned-process-session-killpg'
            await asyncio.wait_for(process.wait(), timeout=10)
            store.event(run_id, 'script-cleanup', 'PROCESS_TREE_CLEANED', {
                'pid': process.pid, 'method': method, 'confirmed': True,
                'scope': 'controlled host and descendants; not an arbitrary-code sandbox'}, parent_span_id=span)
        except Exception as exc:
            store.update_run(run_id, traceCompleteness='INCOMPLETE')
            error = MVPError('SKILL_CLEANUP_UNCONFIRMED', 'Controlled execution tree cleanup could not be confirmed; result remains unknown', 500)
            error.details = {'pid': process.pid, 'hostReturnCode': process.returncode,
                'cleanupConfirmed': False, 'causeType': type(exc).__name__}
            raise error from exc

    def close_incomplete(reason):
        nonlocal script_finished
        pending = bool(child_spans) or bool(script_span and not script_finished)
        for key, child in list(child_spans.items()):
            store.finish_span(run_id, child, 'INCOMPLETE', error={'code': reason})
            child_spans.pop(key)
        if script_span and not script_finished:
            store.finish_span(run_id, script_span, 'INCOMPLETE', error={'code': reason})
            script_finished = True
        if pending:
            store.update_run(run_id, traceCompleteness='INCOMPLETE')
    try:
        if not config.get('trusted'):
            raise MVPError('SKILL_TRUST_REQUIRED', 'An administrator must explicitly mark the imported Skill as trusted')
        forbidden = sorted(CONTROLLED_KEYS & arguments.keys())
        if forbidden:
            raise MVPError('SKILL_CONTROLLED_PARAMETER', 'Model parameters cannot override run, path, credential or connection controls')
        errors = list(Draft202012Validator(config.get('inputSchema', {'type': 'object'})).iter_errors(arguments))
        if errors:
            raise MVPError('SKILL_ARGUMENT_INVALID', 'Skill input does not satisfy its versioned JSON Schema')
        if config.get('ontologyMode', 'none') == 'none':
            independent = validate_binding(store, config)
            if not independent['compatible']:
                raise MVPError('SKILL_PACKAGE_BINDING_CONFLICT', 'The package declares an ontology dependency; changing the switch does not remove it')
        if config.get('ontologyMode', 'none') == 'pinned':
            binding = config.get('ontologyBinding', {})
            ontology = run.get('binding', {}).get('ontologies', {}).get(binding.get('id'))
            if not ontology or str(ontology['version']) != str(binding.get('version')):
                raise MVPError('SKILL_ONTOLOGY_NOT_BOUND', 'Fixed ontology is absent from this run')
            # The immutable binding was resolved before execution. Availability
            # changes do not replace the original version while a run is active.
            validation = validate_binding(store, config)
            blocking = [g for g in validation.get('gaps', []) if g.get('code') != 'ONTOLOGY_NOT_AVAILABLE']
            limited_diagnostic = bool(blocking)
            if blocking and not config.get('allowIncompatibleDiagnostic'):
                raise MVPError('SKILL_ONTOLOGY_INCOMPATIBLE', 'Skill and ontology are incompatible; use an explicitly limited diagnostic version')
            store.event(run_id, 'skill-binding', 'BINDING_VALIDATED', {'validation': validation,
                        'limitedDiagnostic': bool(blocking), 'actualExecutionMode': binding.get('executionMode', 'script')},
                        span_id=span, caller_type='platform')
            # Rules execute after actual script HTTP captures. Model-supplied
            # arguments.facts never replace current business source evidence.
        adapter = config.get('adapter', 'trusted-python-v1')
        if adapter not in {'trusted-python-v1', *BANK_ADAPTERS}:
            raise MVPError('SKILL_ADAPTER_UNSUPPORTED', 'No installed execution adapter supports this Skill package')
        if adapter in BANK_ADAPTERS:
            arguments = _fixed_bank_arguments(store, run, arguments, span)
        invocation = uuid.uuid4().hex
        # The platform identity remains runId; this independent script ID is
        # mapped in the persisted span and need not repeat a long platform ID.
        script_id = 's_' + invocation[:20]
        root = long_path(Path(run['outputDir']) / invocation)
        work = long_path(Path(run['outputDir']).parent / 'work' / invocation)
        root.mkdir(parents=True)
        work.mkdir(parents=True)
        prepared = _prepare(config.get('package', {}), work / 'skill', adapter)
        declarations, dependencies_declared = skill_dependencies(config, work / 'skill')
        dependency_receipt = dependency_environment(declarations, declared=dependencies_declared)
        env_span = store.start_span(run_id, 'script-environment', {'interpreter': sys.executable,
            'entry': config['package']['entry'], 'declarationStatus': dependency_receipt['declarationStatus']}, parent_span_id=span)
        store.finish_span(run_id, env_span, 'SUCCEEDED' if dependency_receipt['dependenciesSatisfied'] else 'REJECTED', output=dependency_receipt)
        if not dependency_receipt['dependenciesSatisfied']:
            raise MVPError('SKILL_DEPENDENCY_UNAVAILABLE', 'Declared Skill dependencies are missing, incompatible or unsupported; no script was started')
        entry = (work / 'skill' / config['package']['entry']).resolve()
        if not entry.is_relative_to((work / 'skill').resolve()):
            raise MVPError('SKILL_ENTRY_INVALID', 'Skill entry escapes the adapted package')
        connection = _connection(run, config)
        isolated = run.get('mode') == 'isolated'
        replay_capture = run.get('binding', {}).get('replayCapture', {})
        if isolated:
            if not run.get('replayOf'):
                raise MVPError('REPLAY_SOURCE_REQUIRED', 'Isolated execution requires an original run')
            credential_ref = connection['config'].get('credentialRef') if connection else None
            secret = None
            captured_http = replay_capture.get('httpResponses')
            if captured_http is None:
                captured_http = capture_http_events(store.events(run['replayOf']))
            source = store.get_run(run['replayOf'])
            expected_skill = source.get('binding', {}).get('skills', {}).get(skill['id'])
            captured_http = [c for c in captured_http if
                c.get('captureKind') == 'script-http' and c.get('sourceRunId') == source['runId'] and
                c.get('originalSkillId') == skill['id'] and c.get('originalCallId') == call_id and
                c.get('originalSkillArgumentsDigest') == requested_arguments_digest and expected_skill and
                str(c.get('originalSkillVersion')) == str(expected_skill['version']) and
                c.get('originalSkillDigest') == expected_skill['digest']]
            if len({c.get('originalSkillSpanId') for c in captured_http}) > 1:
                raise MVPError('REPLAY_CAPTURE_AMBIGUOUS', 'More than one original Skill invocation matches; select an unambiguous run/call')
        else:
            secret, credential_ref = _secret(store, run, connection)
            captured_http = None
        network_route = None
        if connection and not isolated:
            from .network import resolve_route
            network_route = resolve_route(store, run['binding'], connection['config'], connection['config']['baseUrl'])
            store.event(run_id, 'network', 'ROUTE_SELECTED', network_route.public, span_id=span)
        if adapter in BANK_ADAPTERS and not connection:
            raise MVPError('BANK_CONNECTION_REQUIRED', 'Bank Skill must use an explicit frozen business connection')
        token_file = work / 'managed-data-token' if secret and adapter != 'bank-acceptance-family-v1' else None
        if token_file:
            token_file.write_text(secret, encoding='utf-8')
            token_file.chmod(0o400)
        input_file = work / 'input.json'
        input_file.write_text(json.dumps(arguments, ensure_ascii=False), encoding='utf-8')
        layout = config.get('layout', 'run')
        if layout not in {'run', 'flat'}:
            raise MVPError('SKILL_LAYOUT_INVALID', 'Unsupported Skill output layout')
        argv = ['--run-id', script_id, '--out-root', str(root), '--layout', layout]
        mapping = config.get('argumentMapping', {})
        if adapter in BANK_ADAPTERS:
            mapping = {'question': '--question', 'applicationId': '--application-id', 'customerId': '--customer-id',
                       'revision': '--revision', 'businessNo': '--business', **mapping}
            if connection: argv.extend(['--api-base', connection['config']['baseUrl']])
            if token_file: argv.extend(['--token-file', str(token_file)])
        elif not mapping:
            argv.extend(['--input-file', str(input_file)])
        for key, flag in mapping.items():
            if key not in arguments: continue
            if key in CONTROLLED_KEYS or not isinstance(flag, str) or not flag.startswith('--') or flag in {'--out', '--data-out', '--data', '--request', '--token-file', '--api-base', '--run-id', '--out-root', '--layout'}:
                raise MVPError('SKILL_MAPPING_CONTROLLED', 'Argument mapping attempts to override a platform-controlled parameter')
            value = arguments[key]
            argv.extend([flag, json.dumps(value, ensure_ascii=False) if isinstance(value, (dict, list)) else str(value)])
        supported = set(config.get('package', {}).get('supportedFlags', []))
        if supported and any(x.startswith('--') and x not in supported for x in argv):
            raise MVPError('SKILL_ARGUMENT_CONTRACT_MISMATCH', 'Configured adapter flags are not declared by this actual entry script')
        environment = {}
        ontology_dependencies = None
        if config.get('ontologyMode') == 'pinned':
            ontology = run['binding']['ontologies'][config['ontologyBinding']['id']]
            package = ontology['config'].get('package', {})
            if config['ontologyBinding'].get('executionMode', 'script') == 'script' or package.get('files'):
                ontology_dependencies = freeze_ontology_files(ontology, work / 'ontology')
                environment.update(ontology_dependencies['environment'])
                store.event(run_id, 'skill-binding', 'ONTOLOGY_FILES_VERIFIED', ontology_dependencies, span_id=span)
        host_job = {'entry': str(entry), 'packageRoot': str(work / 'skill'), 'argv': argv,
                    'outputRoot': str(root), 'workRoot': str(work), 'tokenFile': str(token_file) if token_file else None,
                    'runOutputRoot': run['outputDir'],
                    'resourceLimits': {**RESOURCE_DEFAULTS, **run.get('binding', {}).get('agent', {}).get('config', {}).get('limits', {})},
                    'declaredDependencies': declarations, 'dependenciesDeclared': dependencies_declared,
                    'connection': connection['config'] if connection else None,
                    'credentialRef': credential_ref, 'secret': secret, 'environment': environment,
                    'executionMode': 'isolated' if isolated else 'live', 'capturedHttp': captured_http,
                    'sourceRunId': run.get('replayOf'), 'runId': run_id,
                    'credentialInjection': 'captured-http-replay-no-secret' if isolated else ('managed-read-only-file' if token_file else 'managed-process-input'),
                    'httpTimeout': min(float(config.get('httpTimeout', 20)), 120),
                    'networkRoute': network_route.subprocess_value() if network_route else None}
        script_span = store.start_span(run_id, 'script', {'entry': config['package']['entry'], 'argv': argv,
                            'workDir': str(work), 'scriptRunId': script_id, 'layout': layout, 'outputRoot': str(root),
                            'resolvedOutputDir': str(root / script_id if layout == 'run' else root),
                            'interpreter': sys.executable, 'pythonVersion': sys.version,
                            'adapter': prepared, 'ontologyDependencies': ontology_dependencies, 'credentialRef': credential_ref,
                            'dependencyEnvironment': dependency_receipt,
                            'injectedVia': host_job['credentialInjection']},
                           parent_span_id=span, caller_type='skill', implementation=prepared)
        # Do not inherit server secrets, proxies, historical package or output env.
        child_env = {k: v for k, v in os.environ.items() if k.upper() in {'SYSTEMROOT', 'WINDIR', 'PATH', 'TEMP', 'TMP', 'COMSPEC', 'PATHEXT', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA'}}
        child_env.update(PYTHONIOENCODING='utf-8', PYTHONDONTWRITEBYTECODE='1')
        spawn_options = {'creationflags': getattr(subprocess, 'CREATE_NEW_PROCESS_GROUP', 0)} if os.name == 'nt' else {'start_new_session': True}
        spawning = asyncio.create_task(asyncio.create_subprocess_exec(sys.executable, '-u', str(Path(__file__).with_name('script_host.py')),
                    stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                    cwd=work, env=child_env, limit=MAX_PROTOCOL_BYTES, **spawn_options))
        try:
            process = await asyncio.shield(spawning)
        except asyncio.CancelledError:
            process = await spawning  # Retain ownership before cancellation cleanup.
            raise
        process.stdin.write((json.dumps(host_job, ensure_ascii=False) + '\n').encode())
        await process.stdin.drain()
        outcome = None

        async def receive():
            nonlocal outcome
            while True:
                line = await process.stdout.readline()
                if not line: break
                message = json.loads(line)
                kind, data = message['kind'], message['data']
                if kind == 'ENVIRONMENT_RECEIPT':
                    store.event(run_id, 'script-environment', 'INTERPRETER_ENVIRONMENT', data, span_id=script_span)
                    if not data.get('dependenciesSatisfied'):
                        raise MVPError('SKILL_DEPENDENCY_UNAVAILABLE', 'Actual child interpreter cannot satisfy declared Skill dependencies')
                elif kind in {'HTTP_START', 'NODE_START'}:
                    key = ('http:' + data['httpId']) if kind == 'HTTP_START' else ('node:' + data['nodeId'])
                    observed_parent = child_spans.get('node:' + str(data.get('parentNodeId')), script_span)
                    child = store.start_span(run_id, 'http' if kind == 'HTTP_START' else data['stage'], data,
                                parent_span_id=observed_parent, caller_type='skill', implementation=data.get('implementation'))
                    child_spans[key] = child
                elif kind in {'HTTP_END', 'NODE_END'}:
                    key = ('http:' + data['httpId']) if kind == 'HTTP_END' else ('node:' + data['nodeId'])
                    child = child_spans.pop(key, None)
                    if not child:
                        raise MVPError('SKILL_TRACE_PARENT_MISSING', 'An observed script result has no persisted start boundary')
                    store.finish_span(run_id, child, data.get('status', 'FAILED'), output=data, error=data.get('error'))
                    if not isolated and credential_ref and data.get('httpStatus') in {401, 403}:
                        store.set_credential_status(credential_ref, 'REMOTE_REJECTED')
                    if data.get('captureCompleteness') == 'INCOMPLETE':
                        store.update_run(run_id, traceCompleteness='INCOMPLETE', traceGaps=[{
                            'spanId': child, 'reason': 'HTTP response exceeded the capture limit; any digest covers captured bytes only'}])
                elif kind == 'HTTP_REJECTED':
                    rejected = store.start_span(run_id, 'http', data, parent_span_id=script_span, caller_type='skill')
                    store.finish_span(run_id, rejected, 'REJECTED', error=data)
                elif kind == 'SCRIPT_END':
                    outcome = data
                    break
                else:
                    raise MVPError('SKILL_HOST_PROTOCOL_INVALID', 'Unexpected subprocess tracing protocol event')
                process.stdin.write(b'ACK\n')
                await process.stdin.drain()
            await process.wait()

        try:
            await asyncio.wait_for(receive(), timeout=min(float(config.get('timeout', 60)), 600))
        except asyncio.TimeoutError as exc:
            await stop_process()
            store.finish_span(run_id, script_span, 'TIMED_OUT', error={'code': 'SKILL_TIMEOUT', 'message': 'Trusted script exceeded its total execution budget'})
            script_finished = True
            store.update_run(run_id, traceCompleteness='INCOMPLETE')
            raise MVPError('SKILL_TIMEOUT', 'Skill exceeded its configured execution budget', 504) from exc
        finally:
            if token_file and token_file.exists():
                token_file.chmod(0o600)
                token_file.unlink()
        for key, child in list(child_spans.items()):
            store.finish_span(run_id, child, 'INCOMPLETE', error={'code': 'SCRIPT_INTERRUPTED'})
            child_spans.pop(key)
            store.update_run(run_id, traceCompleteness='INCOMPLETE')
        if not outcome:
            host_stderr = (await process.stderr.read()).decode('utf-8', errors='replace')
            store.finish_span(run_id, script_span, 'FAILED', error={'code': 'SKILL_HOST_FAILED', 'stderr': host_stderr})
            script_finished = True
            raise MVPError('SKILL_HOST_FAILED', 'Script host ended without a complete execution receipt')
        store.finish_span(run_id, script_span, 'SUCCEEDED' if outcome['exitCode'] == 0 else 'FAILED', output=outcome, error=outcome.get('exception'))
        script_finished = True
        if outcome['exitCode'] != 0:
            failure_text = str(outcome.get('exception', {})) + outcome.get('stderr', '')
            if 'ARTIFACT_BUDGET_EXCEEDED' in failure_text:
                raise MVPError('ARTIFACT_BUDGET_EXCEEDED', 'Script output exceeded this run artifact file/byte budget')
            output = {'status': 'FAILED', 'content': outcome['stderr'] or outcome.get('exception', {}).get('message') or 'Skill script failed',
                      'exitCode': outcome['exitCode'], 'artifacts': [], 'spanId': span}
            store.finish_span(run_id, span, 'FAILED', output=output, error=outcome.get('exception'))
            return output
        if config.get('ontologyMode') == 'pinned' and config['ontologyBinding'].get('executionMode') == 'rules':
            facts, fact_sources, fact_gap = ontology_facts_from_execution(store, run, config, span)
            store.event(run_id, 'ontology-input', 'FACTS_BOUND', {'facts': facts, 'factSources': fact_sources,
                'gap': fact_gap, 'sourceType': 'platform_observation', 'modelFactsUsed': False}, span_id=span)
            ontology_arguments = {'facts': facts, 'factSources': fact_sources}
            scope = config.get('ontologyExecutionScope')
            if scope is not None:
                if not isinstance(scope, dict) or not scope or set(scope) - {'ruleIds', 'functionIds'}:
                    raise MVPError('ONTOLOGY_SCOPE_INVALID', 'Fixed ontology execution scope requires explicit ruleIds/functionIds')
                ontology_arguments.update(scope)
            ontology_output = await execute_ontology(store, run, ontology, ontology_arguments, parent_span_id=span)
            blocking_gap = bool(fact_gap) and not (isinstance(fact_gap, dict) and fact_gap.get('blocking') is False)
            if blocking_gap or not ontology_output.get('complete'):
                limited_diagnostic = True
                ontology_output['inputGap'] = fact_gap
        report_span = store.start_span(run_id, 'report-validation', {'scriptRunId': script_id, 'layout': layout}, parent_span_id=span, caller_type='platform')
        try:
            artifacts, result = _validate_manifest(store, run, report_span, root, script_id, layout,
                                        outcome['stdout'], config.get('manifestName', 'report-manifest.json'))
            store.finish_span(run_id, report_span, 'SUCCEEDED', output={'artifacts': artifacts, 'result': result})
        except (MVPError, ValueError, OSError) as exc:
            store.finish_span(run_id, report_span, 'FAILED', error={'code': getattr(exc, 'code', 'REPORT_MANIFEST_INVALID'), 'message': str(exc)})
            raise
        output = {'status': 'PARTIAL' if limited_diagnostic else 'SUCCEEDED', 'content': result.get('answer', 'Report files generated and verified'),
                  'result': result, 'artifacts': artifacts, 'spanId': span,
                  'limitedDiagnostic': limited_diagnostic,
                  'ontologyExecution': ('declarative-rules-and-skill-script' if ontology_output else 'skill-script-calculation') if config.get('ontologyMode') == 'pinned' else 'none',
                  'ontologyEvidence': ontology_output,
                  'onlineOntologyRuntimeExecuted': False}
        if isolated:
            output.update(replayed=True, sourceRunId=run['replayOf'], scriptActuallyExecuted=True,
                          externalHttpExecuted=False, replayScope='captured JSON semantic input replay; new script execution and report artifacts')
        store.finish_span(run_id, span, 'PARTIAL' if limited_diagnostic else 'SUCCEEDED', output=output)
        return output
    except asyncio.CancelledError:
        try:
            await stop_process(require_tree=True)
        except MVPError as cleanup_error:
            close_incomplete('TREE_CLEANUP_UNCONFIRMED')
            store.finish_span(run_id, span, 'INCOMPLETE', error={'code': cleanup_error.code, 'message': str(cleanup_error), 'details': cleanup_error.details})
            raise
        close_incomplete('SCRIPT_CANCELLED')
        store.finish_span(run_id, span, 'INCOMPLETE', error={'code': 'SCRIPT_CANCELLED', 'message': 'Execution was cancelled; no automatic replay was started'})
        store.update_run(run_id, traceCompleteness='INCOMPLETE')
        raise
    except Exception as exc:
        cleanup_error = None
        try:
            await stop_process(require_tree=not script_finished)
        except MVPError as failure:
            cleanup_error = failure
        close_incomplete('SCRIPT_INTERRUPTED')
        failure = cleanup_error or exc
        store.finish_span(run_id, span, 'INCOMPLETE' if cleanup_error else 'FAILED', error={'code': getattr(failure, 'code', type(failure).__name__), 'message': str(failure)})
        if cleanup_error:
            raise cleanup_error
        if isinstance(exc, MVPError): raise
        raise MVPError('SKILL_EXECUTION_FAILED', 'Trusted Skill execution or artifact verification failed') from exc
    finally:
        if token_file and token_file.exists():
            token_file.chmod(0o600)
            token_file.unlink()
