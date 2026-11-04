"""Explicit, bounded package ingestion and declarative ontology diagnostics.

Original packages are never executed or rewritten. Executable mappings are
separate, versioned configuration; importing declarations proves no execution.
"""
from __future__ import annotations

import ast
from copy import deepcopy
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import stat
import uuid
from typing import Any
from zoneinfo import ZoneInfo

import yaml

from .store import MVPError
from . import ontology_adapter, ontology_functions

MAX_PACKAGE_BYTES = 64 * 1024 * 1024
MAX_PACKAGE_FILES = 1000
OPERATORS = {'eq', 'ne', 'gt', 'gte', 'lt', 'lte', 'in', 'contains',
             'required', 'is_not_set', 'and', 'or', 'not', 'date_days_lte', 'date_validity'}
CONTROLLED_KEYS = {'runId', 'run_id', 'outRoot', 'out_root', 'outputRoot',
                   'outputDir', 'token', 'tokenFile', 'token_file', 'credentialRef',
                   'baseUrl', 'url', 'connection', 'entry', 'adapter', 'layout'}


def long_path(path) -> Path:
    """Use native extended-length Windows paths without changing global policy."""
    p = Path(path).absolute()
    raw = str(p)
    if os.name != 'nt' or raw.startswith('\\\\?\\'):
        return p
    return Path('\\\\?\\UNC\\' + raw[2:] if raw.startswith('\\\\') else '\\\\?\\' + raw)


def _digest(value: bytes) -> str:
    return hashlib.sha256(value).hexdigest()


def _read_json(path: Path) -> Any:
    try:
        return json.loads(path.read_text(encoding='utf-8-sig'))
    except (ValueError, UnicodeError, OSError) as exc:
        raise MVPError('PACKAGE_JSON_INVALID', 'Package JSON is unreadable: ' + path.name) from exc


def _records(value: Any, id_keys: tuple[str, ...]) -> list[dict]:
    """Discover actual records without inventing absent IDs or executable bodies."""
    found: dict[str, dict] = {}
    def walk(item):
        if isinstance(item, list):
            for x in item:
                walk(x)
        elif isinstance(item, dict):
            identifier = next((item[k] for k in id_keys if isinstance(item.get(k), (str, int))), None)
            if identifier is not None:
                found.setdefault(str(identifier), item)
            else:
                for k, x in item.items():
                    if re.fullmatch(r'R\d+', str(k)) and isinstance(x, dict):
                        found.setdefault(str(k), {'id': str(k), **x})
                    else:
                        walk(x)
    walk(value)
    return list(found.values())


def _id(record: dict) -> str:
    return str(next((record[k] for k in ('ruleId', 'functionId', 'id', 'code', 'name') if record.get(k) is not None), ''))


def _manifest_check(root: Path, inventory: dict[str, dict]) -> dict:
    manifest_path = root / 'manifest.json'
    if not manifest_path.is_file():
        return {'status': 'NOT_PROVIDED', 'verifiedFiles': 0}
    manifest = _read_json(manifest_path)
    records = manifest.get('files', manifest.get('artifacts', [])) if isinstance(manifest, dict) else []
    if isinstance(records, dict):
        records = [{'path': k, **(v if isinstance(v, dict) else {'sha256': v})} for k, v in records.items()]
    verified = 0
    for item in records if isinstance(records, list) else []:
        if not isinstance(item, dict):
            raise MVPError('PACKAGE_MANIFEST_INVALID', 'Manifest file entries must be objects')
        relative = item.get('path', item.get('file', item.get('relativePath')))
        expected = item.get('sha256', item.get('hash'))
        if not relative or not expected:
            raise MVPError('PACKAGE_MANIFEST_INVALID', 'Manifest entries require a path and SHA256')
        relative = str(relative).replace('\\', '/')
        actual = inventory.get(relative)
        if not actual or actual['sha256'].lower() != str(expected).removeprefix('sha256:').lower():
            raise MVPError('PACKAGE_MANIFEST_MISMATCH', 'Manifest content does not match ' + relative)
        if item.get('bytes') is not None and item['bytes'] != actual['bytes']:
            raise MVPError('PACKAGE_MANIFEST_MISMATCH', 'Manifest byte size does not match ' + relative)
        verified += 1
    return {'status': 'VERIFIED' if verified else 'NO_FILE_HASHES', 'verifiedFiles': verified,
            'manifestPath': 'manifest.json'}


def _inspect_skill(root: Path, inventory: dict[str, dict], config: dict) -> dict:
    path = root / 'SKILL.md'
    instructions = path.read_text(encoding='utf-8-sig') if path.is_file() else ''
    front = {}
    if instructions.startswith('---'):
        parts = instructions.split('---', 2)
        if len(parts) == 3:
            front = yaml.safe_load(parts[1]) or {}
            if not isinstance(front, dict):
                front = {}
    version = str(front.get('version', config.get('internalVersion', 'unknown')))
    match = re.search(r'(?im)(?:version\s*[:：=]|版本\s*[:：=]?|^#+\s*.*?)\s*[vV]?(\d+\.\d+(?:\.\d+)?)', instructions)
    if version == 'unknown' and match:
        version = match.group(1)
    declaration = {}
    binding_files = [name for name in inventory if Path(name).name == 'ontology-binding.yaml']
    if len(binding_files) > 1:
        raise MVPError('PACKAGE_BINDING_AMBIGUOUS', 'Multiple ontology binding declarations require an explicit package revision')
    if binding_files:
        declaration = yaml.safe_load((root / binding_files[0]).read_text(encoding='utf-8-sig')) or {}
        if not isinstance(declaration, dict):
            raise MVPError('PACKAGE_BINDING_INVALID', 'Ontology binding declaration must be an object')
    entry = config.get('entry', 'scripts/generate_report.py' if (root / 'scripts/generate_report.py').is_file() else front.get('entry'))
    if entry:
        candidate = (root / str(entry)).resolve()
        if not candidate.is_relative_to(root.resolve()) or not candidate.is_file() or candidate.suffix != '.py':
            raise MVPError('SKILL_ENTRY_INVALID', 'Skill Python entry must exist inside its package')
        script_text = candidate.read_text(encoding='utf-8-sig')
        script_version = re.search(r'(?m)(?:__version__|VERSION)\s*=\s*[\'"]v?(\d+\.\d+(?:\.\d+)?(?:[-+][A-Za-z0-9.-]+)?)', script_text)
        if script_version:
            version = script_version.group(1)
    issues = []
    discovered_secrets = []
    for relative in inventory:
        if not relative.endswith('.py'):
            continue
        try:
            tree = ast.parse((root / relative).read_text(encoding='utf-8-sig'))
        except (SyntaxError, UnicodeError) as exc:
            raise MVPError('SKILL_SCRIPT_INVALID', 'Skill Python cannot be parsed: ' + relative) from exc
        for node in ast.walk(tree):
            if isinstance(node, (ast.Assign, ast.AnnAssign)):
                targets = node.targets if isinstance(node, ast.Assign) else [node.target]
                for target in targets:
                    name = target.id if isinstance(target, ast.Name) else ''
                    if re.search(r'(?:BUILTIN|DEFAULT|FALLBACK).*TOKEN|(?:API_KEY|SECRET)$', name, re.I):
                        val = node.value
                        if isinstance(val, ast.Constant) and isinstance(val.value, str) and val.value:
                            discovered_secrets.append(val.value)
                            issues.append({'file': relative, 'line': node.lineno, 'symbol': name,
                                           'issue': 'EMBEDDED_CREDENTIAL', 'value': '[REDACTED]'})
    check_files = [p for p in inventory if Path(p).name == 'checkitems.json']
    checkitems = _records(_read_json(root / check_files[0]), ('id', 'ruleId', 'checkId', 'code')) if len(check_files) == 1 else []
    report_rules = []
    for item in checkitems:
        for k in ('ruleId', 'ontologyRuleId', 'id', 'code'):
            if re.fullmatch(r'R\d+', str(item.get(k, ''))):
                report_rules.append(str(item[k]))
                break
        for rid in item.get('rules', []):
            if re.fullmatch(r'R\d+', str(rid)):
                report_rules.append(str(rid))
    expected_rules = config.get('expectedRuleIds', sorted(set(report_rules), key=lambda x: int(x[1:])))
    if not expected_rules:
        # A text declaration is recorded as a declaration, not an actual mapping.
        declared_count = re.search(r'\b88\b\s*(?:条|rules)', instructions, re.I)
        expected_rules = [f'R{i}' for i in range(1, 89)] if declared_count else []
    supported_flags = []
    if entry:
        for node in ast.walk(ast.parse((root / entry).read_text(encoding='utf-8-sig'))):
            if isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute) and node.func.attr == 'add_argument':
                supported_flags.extend(a.value for a in node.args if isinstance(a, ast.Constant) and isinstance(a.value, str) and a.value.startswith('--'))
    return {'internalVersion': version, 'entry': entry, 'instructions': instructions,
            'requires':front.get('requires',[]),
            'declaration': declaration, 'declarationPath': binding_files[0] if binding_files else None,
            'credentialIssues': issues, 'expectedRuleIds': expected_rules,
            'checkitemCount': len(checkitems), 'checkitemsPath': check_files[0] if len(check_files) == 1 else None,
            'supportedFlags': sorted(set(supported_flags)), '_discoveredSecrets': discovered_secrets}


def import_package(store, kind: str, asset_id: str, path, config: dict | None = None) -> dict:
    if kind not in {'skill', 'ontology'}:
        raise MVPError('PACKAGE_KIND_INVALID', 'Only Skill and ontology packages can be imported')
    config = dict(config or {})
    try:
        source = long_path(path).resolve(strict=True)
    except (OSError, RuntimeError) as exc:
        raise MVPError('PACKAGE_NOT_FOUND', 'The explicitly selected package directory is unavailable', 404) from exc
    if not source.is_dir():
        raise MVPError('PACKAGE_DIRECTORY_REQUIRED', 'Select an explicit package directory')
    inventory = {}
    total = 0
    for directory, names, filenames in os.walk(source, followlinks=False):
        for p in [Path(directory)] + [Path(directory, n) for n in names + filenames]:
            info = p.lstat()
            if p.is_symlink() or getattr(info, 'st_file_attributes', 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
                raise MVPError('PACKAGE_LINK_REJECTED', 'Package links are not supported')
        names[:] = sorted(n for n in names if n not in {'.git', 'node_modules', '.venv'})
        for name in sorted(filenames):
            p = Path(directory, name)
            total += p.stat().st_size
            if total > MAX_PACKAGE_BYTES or len(inventory) >= MAX_PACKAGE_FILES:
                raise MVPError('PACKAGE_LIMIT', 'Package exceeds the configured file or byte limit')
            relative = p.relative_to(source).as_posix()
            data = p.read_bytes()
            inventory[relative] = {'path': relative, 'sha256': _digest(data), 'bytes': len(data)}
    if not inventory:
        raise MVPError('PACKAGE_EMPTY', 'Package contains no files')
    integrity = _manifest_check(source, inventory)
    package_digest = _digest(json.dumps(inventory, sort_keys=True).encode())
    dest = long_path(store.root / 'assets' / kind / uuid.uuid4().hex)
    original = dest / 'original'
    original.mkdir(parents=True)
    for relative, metadata in inventory.items():
        target = original / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(source / relative, target)
        if _digest(target.read_bytes()) != metadata['sha256']:
            raise MVPError('PACKAGE_CHANGED_DURING_IMPORT', 'Package changed while being imported')
    package = {'originalRoot': str(original), 'packageDigest': package_digest,
               'files': list(inventory.values()), 'sourceDirectoryName': source.name,
               'integrity': integrity, 'source': str(source), 'importMode': 'RESTRICTED_ORIGINAL'}
    if kind == 'skill':
        inspected = _inspect_skill(original, inventory, config)
        for secret in inspected.pop('_discoveredSecrets'):
            store.register_secret(secret)
        instructions = inspected.pop('instructions')
        package.update(inspected)
        if 'candidate-config.json' in inventory:
            suggestion=_read_json(original/'candidate-config.json')
            if suggestion.get('schemaVersion')=='integration-skill-adapter-v1':
                for key in ('ontologyResponseAdapter','ontologyRevisionHeader','ontologySelection','requiresBusinessFactMapping','requires'):
                    if key in suggestion:config.setdefault(key,suggestion[key])
                package['adapterProposalSource']={'path':'candidate-config.json','sha256':inventory['candidate-config.json']['sha256'],
                                                  'trustedAndStatusNotApplied':True}
        config.setdefault('name', asset_id)
        config.setdefault('instructions', instructions)
        declaration = package['declaration']
        nested = declaration.get('ontology', declaration.get('binding', declaration))
        declared_id = nested.get('ontologyId', nested.get('id')) if isinstance(nested, dict) else None
        required_flags={'--question','--application-id','--customer-id','--revision','--api-base','--run-id','--out-root','--layout'}
        bank_family=declared_id=='bank_acceptance' and Path(package.get('entry') or '').name=='generate_report.py' and required_flags <= set(package['supportedFlags'])
        config.setdefault('adapter','bank-acceptance-v1.5.3' if bank_family else 'trusted-python-v1')
        package['adapterIdentification']={'bankFamily':bank_family,'basis':'declared ontology + actual entry + actual argparse flags',
                                          'matchedFlags':sorted(required_flags) if bank_family else []}
        if bank_family and (config.get('inputSchema') is None or config.get('inputSchema')=={'type':'object'}):
            config['inputSchema']={'type':'object','properties':{'question':{'type':'string'},'customerId':{'type':'string'},
                'applicationId':{'type':'string'},'revision':{'type':'integer','minimum':0},
                'facts':{'type':'object','description':'仅限当前人工明确输入；模型提出的facts不作为业务原始事实'}},'additionalProperties':False}
        config.setdefault('inputSchema', {'type': 'object', 'additionalProperties': False})
        config.setdefault('ontologyMode', 'pinned' if declared_id else 'none')
        if declared_id:
            declared_version=nested.get('ontologyVersion',nested.get('version'))
            matches=[asset for asset in store.list_assets('ontology') if asset['id']==declared_id and
                     str(asset['config'].get('package',{}).get('internalVersion',asset['version'])).lstrip('v')==str(declared_version).lstrip('v')]
            resolved=matches[0] if len(matches)==1 else None
            config.setdefault('ontologyBinding', {'id': declared_id,
                               'version': resolved['version'] if resolved else declared_version,
                               'executionMode': nested.get('executionMode','script'),
                               **({'digest':resolved['digest']} if resolved else {})})
        config['package'] = package
        # The original can contain credentials. Only the restricted path is kept;
        # no Python source body is ever included in an asset preview or model prompt.
        config['bindingValidation'] = validate_binding(store, config)
    else:
        rule_files = [name for name in inventory if Path(name).name == 'rule_clauses.json']
        function_files = [name for name in inventory if Path(name).name == 'functions.json']
        if len(rule_files) > 1 or len(function_files) > 1:
            raise MVPError('ONTOLOGY_PATH_AMBIGUOUS', 'Multiple rule/function paths require explicit package separation')
        manifest = _read_json(original / 'manifest.json') if 'manifest.json' in inventory else {}
        package['internalVersion'] = str(manifest.get('version', config.get('internalVersion', 'unknown'))) if isinstance(manifest, dict) else 'unknown'
        package['registryPaths'] = [n for n in inventory if Path(n).name in {'registry.json', 'schema.json', 'schema.yaml', 'ontology_schema.json'}]
        schemas = [n for n in inventory if Path(n).name in {'schema.json', 'schema.yaml', 'ontology_schema.json'}]
        package['schemaPath'] = schemas[0] if len(schemas) == 1 else None
        package['rulesPath'] = rule_files[0] if rule_files else None
        package['functionsPath'] = function_files[0] if function_files else None
        mapping_files = [name for name in inventory if Path(name).name == 'function_mappings.json']
        package['functionMappingsPath'] = mapping_files[0] if len(mapping_files)==1 else None
        rules = _records(_read_json(original / rule_files[0]), ('ruleId', 'id', 'code')) if rule_files else config.get('rules', [])
        functions = _records(_read_json(original / function_files[0]), ('functionId', 'id', 'name')) if function_files else config.get('functions', [])
        config.update(package=package, rules=rules, functions=functions)
        explicit_implementations = dict(config.get('implementations',{}))
        explicit_function_mappings = dict(config.get('functionMappings',{}))
        if config.get('compileSourceRules', True):
            source_maps = compile_source_rules(rules)
            config['implementations'] = {**source_maps, **config.get('implementations', {})}
        outputs = {output: _id(f) for f in functions for output in f.get('outputs', []) if isinstance(output, str)}
        config['ruleFunctionDependencies'] = {_id(r): sorted({outputs[x] for x in r.get('reads', []) if x in outputs}) for r in rules}
        config['functionMappings'] = {**ontology_functions.compile_mappings(functions,rules), **config.get('functionMappings',{})}
        if 'integration_adapter.json' in inventory:
            adapter = _read_json(original/'integration_adapter.json')
            if adapter.get('schemaVersion') != 'integration-ontology-adapter-v1':
                raise MVPError('ONTOLOGY_ADAPTER_INVALID','本体适配映射版本不支持')
            for key in ('implementations','functionMappings'):
                if not isinstance(adapter.get(key,{}),dict):
                    raise MVPError('ONTOLOGY_ADAPTER_INVALID','本体适配映射须为对象')
                if key == 'functionMappings':
                    config[key] = {**config.get(key,{}),**adapter.get(key,{}),**explicit_function_mappings}
            # Explicit candidate mappings override only automatically compiled source mappings.
            for rid,spec in adapter.get('implementations',{}).items():
                if rid not in explicit_implementations:
                    config['implementations'][rid] = spec
            config['adapterSource'] = {'path':'integration_adapter.json', 'sha256':inventory['integration_adapter.json']['sha256'],
                                       'businessApproval':'NOT_ASSERTED','changes':adapter.get('changes',[])}
        config['support'] = ontology_support(config)
    if kind == 'skill':
        package_entry = config.get('package',{}).get('entry')
        config['executionSupport']={'entryAvailable':bool(package_entry),'executionVerified':False,
            'status':'DECLARED_NOT_EXECUTED' if package_entry else 'UNSUPPORTED',
            'issues':[] if package_entry else [{'code':'SKILL_ENTRY_REQUIRED','message':'原件已受限保存，尚无可执行Python入口'}]}
        if str(config.get('status','DRAFT')).upper() == 'AVAILABLE':
            if not package_entry:
                raise MVPError('SKILL_ENTRY_REQUIRED','启用前请指定包内实际存在的Python入口；原件可先保存草稿')
            validation = config['bindingValidation']
            if not validation.get('compatible') and not config.get('allowIncompatibleDiagnostic'):
                raise MVPError('SKILL_BINDING_INCOMPATIBLE','技能关联不一致，请修正固定依赖或保存草稿')
            if not config.get('trusted'):
                raise MVPError('SKILL_TRUST_REQUIRED','启用前请先确认脚本包来源和行为可信')
    from .configuration import preflight_asset
    preflight_asset(store,None,kind,asset_id,config)
    # Configuration contains paths and declarations, never secret source text.
    return store.put_asset(kind, asset_id, store.safe(config))


def compile_source_rules(rules: list[dict]) -> dict:
    """Map only the explicit package when/then subset, preserving params/effects.

    Function outputs are populated by separately observed platform executors.
    A false condition means NOT_TRIGGERED, never an invented business PASS.
    """
    operators = {'=': 'eq', '!=': 'ne', '>': 'gt', '>=': 'gte', '<': 'lt', '<=': 'lte', 'in': 'in', 'is not set':'is_not_set'}
    mapped = {}
    for rule in rules:
        rid = _id(rule)
        logic = rule.get('logic', {})
        clauses = logic.get('when') if isinstance(logic, dict) else None
        effects = logic.get('then') if isinstance(logic, dict) else None
        if not isinstance(clauses, list) or not clauses or not isinstance(effects, list):
            continue
        params = {str(x.get('key')): x for x in rule.get('params', []) if isinstance(x, dict)}
        conditions = []
        for clause in clauses:
            if not isinstance(clause, dict) or clause.get('op') not in operators or not clause.get('cls') or not clause.get('f'):
                break
            parameter = str(clause.get('pv', '')).removeprefix(rid + '.')
            if parameter not in params:
                break
            conditions.append({'operator': operators[clause['op']], 'field': clause['cls'] + '.' + clause['f'],
                               'value': params[parameter].get('value'), 'thresholdSource': params[parameter].get('source'),
                               'sourceParameter': clause.get('pv')})
        else:
            mapped[rid] = {'operator': 'and', 'conditions': conditions, 'onTrue': 'TRIGGERED',
                           'onFalse': 'NOT_TRIGGERED', 'effects': effects,
                           'implementation': 'package-when-then-subset-v1',
                           'sourceDefinitionDigest': _digest(json.dumps(rule, sort_keys=True, ensure_ascii=False).encode())}
    return mapped


def ontology_support(config: dict) -> dict:
    implementations = config.get('implementations', {})
    def supported(spec):
        if not isinstance(spec, dict) or spec.get('operator') not in OPERATORS:
            return False
        if spec['operator'] in {'and', 'or'}:
            return bool(spec.get('conditions')) and all(supported(c) for c in spec['conditions'])
        if spec['operator'] == 'not':
            return supported(spec.get('condition'))
        return True
    result = []
    for rule in config.get('rules', []):
        rid = _id(rule)
        implementation = implementations.get(rid)
        op = implementation.get('operator') if isinstance(implementation, dict) else None
        semantic_gaps = []
        if rid == 'R70' and '转为正数' in rule.get('clauseText','') and not (implementation or {}).get('sourceReconciliation'):
            semantic_gaps.append({'code':'CCC_SIGN_CROSSING_NOT_MAPPED','source':'clauseText','detail':'原when仅含恶化天数，来源还要求现金循环周期转正分支'})
        if rid == 'R85' and '工作日' in rule.get('clauseText','') and not (implementation or {}).get('inputRequirements'):
            semantic_gaps.append({'code':'WORKDAY_BASIS_NOT_EXPLICIT','source':'clauseText','detail':'原字段仅标天，来源要求工作日；不得自行使用自然日替代'})
        result.append({'ruleId': rid, 'status': 'SUPPORTED' if supported(implementation) else 'UNSUPPORTED',
                       'semanticGaps':semantic_gaps,
                       'operator': op, 'implementationDigest': _digest(json.dumps(implementation, sort_keys=True).encode()) if implementation else None})
    mappings = ontology_adapter.mappings(config)
    functions = [ontology_adapter.function_support(f,mappings.get(_id(f))) for f in config.get('functions', [])]
    function_index = {f['functionId']:f for f in functions}
    outputs = {path:_id(f) for f in config.get('functions',[]) for path in f.get('outputs',[])}
    for item,rule in zip(result,config.get('rules',[])):
        refs = rule.get('functionIds',rule.get('functions',config.get('ruleFunctionDependencies',{}).get(_id(rule),[])))
        refs = [refs] if isinstance(refs,str) else list(refs or [])
        refs = sorted(set(refs+[outputs[path] for path in rule.get('reads',[]) if path in outputs]))
        item['functionIds'] = refs
        if any(function_index.get(fid,{}).get('status') != 'IMPLEMENTED' for fid in refs):
            item['status'] = 'UNSUPPORTED'
    return {'rules': result, 'functions': functions,
            'complete': bool(result) and all(r['status'] == 'SUPPORTED' for r in result)
                        and not any(r['semanticGaps'] for r in result)
                        and all(f['status'] == 'IMPLEMENTED' for f in functions)}


def validate_binding(store, skill_config: dict) -> dict:
    mode = skill_config.get('ontologyMode', 'none')
    package = skill_config.get('package', {})
    declaration = package.get('declaration', {})
    declaration = declaration.get('ontology', declaration.get('binding', declaration)) if isinstance(declaration, dict) else {}
    declared_id = declaration.get('ontologyId', declaration.get('id'))
    declared_version = declaration.get('ontologyVersion', declaration.get('version'))
    gaps = []
    if mode not in {'none', 'pinned'}:
        gaps.append({'code': 'ONTOLOGY_MODE_INVALID'})
    if mode == 'none':
        if declared_id:
            gaps.append({'code': 'PACKAGE_REQUIRES_ONTOLOGY', 'declaredId': declared_id, 'declaredVersion': declared_version})
        return {'compatible': not gaps, 'mode': mode, 'packageDeclaration': declaration, 'gaps': gaps}
    ref = skill_config.get('ontologyBinding') or {}
    ontology = None
    if not ref.get('id') or not ref.get('version'):
        gaps.append({'code': 'ONTOLOGY_PIN_REQUIRED'})
    else:
        try:
            ontology = store.get_asset('ontology', ref['id'], ref['version'])
        except MVPError as exc:
            gaps.append({'code': 'ONTOLOGY_DEPENDENCY_UNAVAILABLE', 'detail': exc.code})
    if declared_id and (ref.get('id') != declared_id):
        gaps.append({'code': 'PACKAGE_ONTOLOGY_ID_CONFLICT', 'declaredId': declared_id, 'configuredId': ref.get('id')})
    if ontology:
        config = ontology['config']
        actual_version = config.get('package', {}).get('internalVersion', config.get('internalVersion', ontology['version']))
        if declared_version and str(declared_version).lstrip('v') != str(actual_version).lstrip('v'):
            gaps.append({'code': 'PACKAGE_ONTOLOGY_VERSION_CONFLICT', 'declaredVersion': declared_version, 'actualVersion': actual_version})
        if ref.get('digest') and ref['digest'] != ontology['digest']:
            gaps.append({'code': 'ONTOLOGY_DIGEST_CONFLICT'})
        if ontology.get('status') != 'AVAILABLE':
            gaps.append({'code': 'ONTOLOGY_NOT_AVAILABLE', 'status': ontology.get('status')})
        expected = set(package.get('expectedRuleIds', skill_config.get('expectedRuleIds', [])))
        actual = {_id(r) for r in config.get('rules', [])}
        missing = sorted(expected - actual, key=lambda x: (len(x), x))
        extra = sorted(actual - expected) if expected else []
        if missing or extra:
            gaps.append({'code': 'RULE_SET_MISMATCH', 'missingInOntology': missing, 'onlyInOntology': extra,
                         'skillRuleCount': len(expected), 'ontologyRuleCount': len(actual)})
        support = ontology_support(config)
        execution_scope=skill_config.get('ontologyExecutionScope')
        scope_executable=support['complete']
        if execution_scope is not None:
            if not isinstance(execution_scope,dict) or set(execution_scope)-{'ruleIds','functionIds'} or not execution_scope:
                gaps.append({'code':'ONTOLOGY_SCOPE_INVALID'})
                scope_executable=False
            else:
                selected_rules=execution_scope.get('ruleIds',[])
                selected_functions=execution_scope.get('functionIds',[])
                if not all(isinstance(values,list) and all(isinstance(value,str) for value in values) for values in (selected_rules,selected_functions)) or not (selected_rules or selected_functions):
                    gaps.append({'code':'ONTOLOGY_SCOPE_INVALID'});scope_executable=False
                else:
                    rule_support={item['ruleId']:item for item in support['rules']}
                    function_support={item['functionId']:item for item in support['functions']}
                    unknown_rules=sorted(set(selected_rules)-rule_support.keys())
                    unknown_functions=sorted(set(selected_functions)-function_support.keys())
                    if unknown_rules or unknown_functions:gaps.append({'code':'ONTOLOGY_SCOPE_UNKNOWN','ruleIds':unknown_rules,'functionIds':unknown_functions})
                    dependencies={fid for rid in selected_rules for fid in rule_support.get(rid,{}).get('functionIds',[])}
                    scope_executable=(not unknown_rules and not unknown_functions
                        and all(rule_support[rid]['status']=='SUPPORTED' and not rule_support[rid].get('semanticGaps') for rid in selected_rules)
                        and all(function_support.get(fid,{}).get('status')=='IMPLEMENTED' for fid in set(selected_functions)|dependencies))
        return {'compatible': not gaps, 'mode': mode, 'packageDeclaration': declaration,
                'configuredBinding': ref, 'resolvedOntology': {'id': ontology['id'], 'version': ontology['version'], 'digest': ontology['digest']},
                'support': support, 'gaps': gaps,
                'executionMode': ref.get('executionMode', 'script'),
                'executionScope':execution_scope or {'mode':'all'},'scopeExecutable':not gaps and scope_executable,
                'fullOntologyExecutable': not gaps and support['complete']}
    return {'compatible': False, 'mode': mode, 'packageDeclaration': declaration, 'configuredBinding': ref, 'gaps': gaps}


class MissingFact(Exception):
    def __init__(self, path):
        self.path = path


def _field(facts: dict, path: str):
    value = facts
    for piece in str(path).split('.'):
        if not isinstance(value, dict) or piece not in value or value[piece] is None:
            raise MissingFact(path)
        value = value[piece]
    return value


def _calendar(value) -> date:
    if isinstance(value, str):
        if len(value) == 10:
            return date.fromisoformat(value)
        instant = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if instant.tzinfo is None:
            raise ValueError('Timestamp must carry a time zone')
        return instant.astimezone(ZoneInfo('Asia/Shanghai')).date()
    raise ValueError('Date value must be an ISO date or zoned timestamp')


def _evaluate(spec: dict, facts: dict, evidence: list) -> bool:
    operator = spec.get('operator')
    if operator not in OPERATORS:
        raise MVPError('ONTOLOGY_OPERATOR_UNSUPPORTED', 'Rule operator has no executable implementation')
    for requirement in spec.get('inputRequirements',[]):
        observed = _field(facts,requirement['field'])
        evidence.append({'fieldPath':requirement['field'],'value':observed,'source':'arguments.facts',
                         'requiredValue':requirement['value'],'requirementSource':requirement.get('source')})
        if observed != requirement['value']:
            raise ValueError('输入计数口径与规则来源不一致：'+requirement['field'])
    if operator in {'and', 'or'}:
        results = [_evaluate(s, facts, evidence) for s in spec.get('conditions', [])]
        if not results:
            raise ValueError('Logical rule requires conditions')
        return all(results) if operator == 'and' else any(results)
    if operator == 'not':
        return not _evaluate(spec['condition'], facts, evidence)
    path = spec.get('field')
    if not path:
        raise ValueError('Rule field path is required')
    if operator == 'is_not_set':
        value = ontology_adapter.lookup(facts,path)
        evidence.append({'fieldPath':path,'value':None if value is ontology_adapter.MISSING else value,
                         'source':'arguments.facts','operation':'explicit-is-not-set',
                         'fieldPresent':value is not ontology_adapter.MISSING})
        return value is ontology_adapter.MISSING or value is None or value == ''
    left = _field(facts, path)
    right = _field(facts, spec['valueField']) if 'valueField' in spec else spec.get('value')
    evidence.append({'fieldPath': path, 'value': left, 'source': 'arguments.facts', 'threshold': right,
                     'thresholdSource': 'arguments.facts.'+spec['valueField'] if 'valueField' in spec else spec.get('thresholdSource','versioned-implementation.value'),
                     'sourceParameter':spec.get('sourceParameter')})
    if operator == 'required':
        return left not in ('', [], {})
    if operator in {'gt', 'gte', 'lt', 'lte'}:
        if isinstance(left, bool) or isinstance(right, bool):
            raise ValueError('Numeric rule does not accept booleans')
        left, right = Decimal(str(left)), Decimal(str(right))
        if not left.is_finite() or not right.is_finite():
            raise ValueError('Numeric rule requires finite values')
    if operator in {'eq','ne'} and (isinstance(left,bool) != isinstance(right,bool)) and (isinstance(left,bool) or isinstance(right,bool)):
        raise ValueError('布尔规则不能用数字或文字冒充布尔值')
    if operator == 'eq': return left == right
    if operator == 'ne': return left != right
    if operator == 'gt': return left > right
    if operator == 'gte': return left >= right
    if operator == 'lt': return left < right
    if operator == 'lte': return left <= right
    if operator == 'in': return left in right
    if operator == 'contains': return right in left
    if operator == 'date_days_lte':
        origin = _field(facts, spec['fromField'])
        days = (_calendar(left) - _calendar(origin)).days
        evidence.append({'operation': 'calendar-day-difference', 'timeZone': 'Asia/Shanghai', 'from': origin, 'to': left, 'days': days})
        return days <= int(right)
    if operator == 'date_validity':
        if left == '长期':
            evidence.append({'operation': 'long-term-validity', 'result': 'NO_EXPIRY'})
            return True
        as_of = _field(facts, spec['asOfField'])
        return _calendar(left) >= _calendar(as_of)
    raise ValueError('Unsupported operation')


async def execute_ontology(store, run: dict, ontology: dict, arguments: dict,
                           parent_span_id=None) -> dict:
    """Execute the selected version, with function outputs linked to actual child spans."""
    run_id, config = run['runId'], ontology['config']
    identity = {key:ontology[key] for key in ('id','version','digest')}
    span = store.start_span(run_id,'ontology',{'asset':identity,'arguments':arguments,
        'executionMode':'declarative-rules-and-functions','executor':'integration-mvp-ontology-v2'},
        parent_span_id=parent_span_id,caller_type='manual' if parent_span_id is None else 'skill')
    try:
        if not isinstance(arguments,dict) or not isinstance(arguments.get('facts',{}),dict):
            raise MVPError('ONTOLOGY_INPUT_INVALID','本体输入与facts必须是对象')
        arguments=deepcopy(arguments)
        arguments['_verifiedFactSources']=ontology_adapter.verify_fact_sources(store,run,arguments)
        package_span = store.start_span(run_id,'ontology-package-verification',
            {'ontology':identity,'packageDigest':config.get('package',{}).get('packageDigest')},parent_span_id=span)
        try:
            verification = ontology_adapter.verify_package(config,long_path)
            store.finish_span(run_id,package_span,'SUCCEEDED',output=verification)
        except Exception as exc:
            store.finish_span(run_id,package_span,'REJECTED',error={'code':getattr(exc,'code','ONTOLOGY_PACKAGE_INVALID'),'message':str(exc)})
            raise
        requested, requested_function = arguments.get('ruleId'), arguments.get('functionId')
        if any(value is not None and not isinstance(value,str) for value in (requested,requested_function)):
            raise MVPError('ONTOLOGY_SCOPE_INVALID','规则和函数编号必须为文本')
        if requested and requested_function:
            raise MVPError('ONTOLOGY_SCOPE_INVALID','一次请选择规则或函数，不能同时指定两者')
        rule_ids,function_ids=arguments.get('ruleIds'),arguments.get('functionIds')
        scoped=rule_ids is not None or function_ids is not None
        if scoped and (requested or requested_function):
            raise MVPError('ONTOLOGY_SCOPE_INVALID','单项编号不能与执行范围数组同时使用')
        for values in (rule_ids,function_ids):
            if values is not None and (not isinstance(values,list) or not all(isinstance(value,str) and value for value in values)):
                raise MVPError('ONTOLOGY_SCOPE_INVALID','规则和函数范围须为编号数组')
        all_functions = arguments.get('mode') == 'functions' or requested_function in {'*','all'}
        functions = {_id(function):function for function in config.get('functions',[])}
        function_mappings = ontology_adapter.mappings(config)
        if requested_function and not all_functions and requested_function not in functions:
            raise MVPError('ONTOLOGY_FUNCTION_UNKNOWN','本次固定版本没有此函数')
        if function_ids is not None and set(function_ids)-functions.keys():
            raise MVPError('ONTOLOGY_FUNCTION_UNKNOWN','执行范围含固定版本之外的函数')
        if rule_ids is not None and set(rule_ids)-{_id(rule) for rule in config.get('rules',[])}:
            raise MVPError('ONTOLOGY_RULE_UNKNOWN','执行范围含固定版本之外的规则')
        rules = [] if requested_function or all_functions or scoped and rule_ids is None else [rule for rule in config.get('rules',[]) if (_id(rule) in rule_ids if rule_ids is not None else not requested or _id(rule)==requested)]
        if requested and not rules:
            raise MVPError('ONTOLOGY_RULE_UNKNOWN','本次固定版本没有此规则')
        working = deepcopy(arguments.get('facts',{}))
        computed_functions, function_sources, results = {}, {}, []
        output_functions = {path:fid for fid,function in functions.items() for path in function.get('outputs',[])}
        def compute_function(fid,parent):
            if fid in computed_functions:
                return computed_functions[fid]
            declaration = functions.get(fid)
            function_span = store.start_span(run_id,'ontology-function',{'ontology':identity,'functionId':fid,
                'declaration':declaration,'mapping':function_mappings.get(fid)},parent_span_id=parent,
                implementation={'executor':ontology_functions.VERSION,'functionId':fid})
            if declaration is None:
                result = {'functionId':fid,'status':'UNSUPPORTED','value':None,'reason':'固定版本缺少函数声明','sourceEvidence':{}}
            else:
                try:
                    result = ontology_adapter.execute_function(declaration,function_mappings.get(fid),arguments,working)
                except (TypeError,ValueError,KeyError,AttributeError) as exc:
                    result = {'functionId':fid,'status':'ERROR','value':None,'reason':'函数映射格式无效：'+str(exc),'sourceEvidence':{}}
            result.update(spanId=function_span,ontologyId=ontology['id'])
            result['sourceEvidence'].update(ontology=identity,packageVerificationSpanId=package_span,
                packageDigest=verification.get('packageDigest'),sourceType='actual-platform-function-execution')
            if result['status']=='COMPUTED':
                for path,value in result.get('outputs',{}).items():
                    ontology_adapter.assign(working,path,value)
                    function_sources[path] = {'functionId':fid,'spanId':function_span,'ontologyId':ontology['id']}
            store.finish_span(run_id,function_span,'SUCCEEDED' if result['status']=='COMPUTED' else 'REJECTED',output=result)
            computed_functions[fid] = result
            return result
        if requested_function or all_functions:
            for fid in functions if all_functions else [requested_function]:
                compute_function(fid,span)
        for fid in function_ids or []:compute_function(fid,span)
        support = ontology_support(config)
        support_by_rule = {item['ruleId']:item for item in support['rules']}
        for rule in rules:
            rid = _id(rule)
            implementation = config.get('implementations',{}).get(rid)
            rule_span = store.start_span(run_id,'ontology-rule',{'ontology':identity,'ruleId':rid,'definition':rule,
                'facts':arguments.get('facts',{})},parent_span_id=span,caller_type='executor',implementation=implementation)
            evidence = []
            result = {'ruleId':rid,'ontologyId':ontology['id'],'spanId':rule_span,'truth':None,
                'disposition':'UNDETERMINED','fieldEvidence':evidence,
                'implementationDigest':_digest(json.dumps(implementation,sort_keys=True).encode()) if implementation else None,
                'sourceEvidence':{'ontology':identity,'packageVerificationSpanId':package_span,
                    'ruleDefinitionDigest':_digest(json.dumps(rule,sort_keys=True,ensure_ascii=False).encode()),
                    'clauseType':rule.get('clauseType'),'clauseNo':rule.get('clauseNo'),'sourceType':'versioned-rule-definition',
                    'businessApproval':'NOT_ASSERTED'}}
            refs = rule.get('functionIds',rule.get('functions',config.get('ruleFunctionDependencies',{}).get(rid,[])))
            refs = [refs] if isinstance(refs,str) else list(refs or [])
            refs = sorted(set(refs+[output_functions[path] for path in rule.get('reads',[]) if path in output_functions]))
            dependencies = [compute_function(fid,rule_span) for fid in refs]
            incomplete = [value for value in dependencies if value['status']!='COMPUTED']
            result['functionIds'] = refs
            result['functionSpanRefs'] = [value['spanId'] for value in dependencies]
            semantic_gaps = support_by_rule.get(rid,{}).get('semanticGaps',[])
            if semantic_gaps:
                result.update(status='UNSUPPORTED',semanticGaps=semantic_gaps,reason='来源条款仍有未映射语义，未当作完整计算')
            elif incomplete:
                statuses = {value['status'] for value in incomplete}
                result.update(status='ERROR' if 'ERROR' in statuses else 'MISSING_FACTS' if 'MISSING_FACTS' in statuses else 'DESIGNED' if statuses=={'DESIGNED'} else 'UNSUPPORTED',
                    reason='依赖函数没有形成实际计算结果',dependencyResults=[{'functionId':value['functionId'],
                    'status':value['status'],'missingInputs':value.get('missingInputs',[]),'spanId':value['spanId']} for value in incomplete])
            elif not implementation or implementation.get('operator') not in OPERATORS:
                result.update(status='UNSUPPORTED',reason='没有受支持的规则执行映射')
            else:
                try:
                    truth = _evaluate(implementation,working,evidence)
                    for field in evidence:
                        if field.get('fieldPath') in arguments['_verifiedFactSources']:
                            field['origin']=arguments['_verifiedFactSources'][field['fieldPath']]
                        elif '*' in arguments['_verifiedFactSources']:
                            field['origin']=arguments['_verifiedFactSources']['*']
                        if field.get('fieldPath') in function_sources:
                            field.update(source='ontology-function-output',functionSource=function_sources[field['fieldPath']])
                    result.update(status='COMPUTED',truth=truth,
                        disposition=implementation.get('onTrue','PASS') if truth else implementation.get('onFalse','REJECT'),
                        effects=implementation.get('effects',[]) if truth else [])
                except MissingFact as exc:
                    result.update(status='MISSING_FACTS',missingField=exc.path,reason='缺少本次规则所需事实')
                except MVPError as exc:
                    result.update(status='UNSUPPORTED',reason=exc.message)
                except (ValueError,TypeError,KeyError,InvalidOperation,OverflowError) as exc:
                    result.update(status='ERROR',reason=str(exc))
            store.finish_span(run_id,rule_span,'SUCCEEDED' if result['status']=='COMPUTED' else 'REJECTED',output=result)
            results.append(result)
        executed = results+list(computed_functions.values())
        complete = bool(executed) and all(item['status']=='COMPUTED' for item in executed)
        dispositions = {item.get('disposition') for item in results}
        conclusion = 'UNDETERMINED' if not complete or not results else 'PASS' if dispositions=={'PASS'} else 'NO_RULE_TRIGGERED' if dispositions=={'NOT_TRIGGERED'} else 'REVIEW'
        output = {'status':'SUCCEEDED' if complete else 'PARTIAL','executionMode':'declarative-rules-and-functions',
            'ontology':identity,'complete':complete,'scope':'selected-rules-and-functions' if scoped else 'all-functions' if all_functions else 'single-function' if requested_function else 'single-rule' if requested else 'all-configured-rules',
            'executionScope':{'ruleIds':rule_ids or [],'functionIds':function_ids or []} if scoped else {'mode':'all-functions' if all_functions else 'single' if requested or requested_function else 'all'},
            'businessConclusion':conclusion,'businessApproval':'NOT_ASSERTED','rules':results,
            'functions':list(computed_functions.values()),'packageVerification':verification,
            'factSourceVerification':arguments['_verifiedFactSources'],
            'support':support,'spanId':span}
        store.finish_span(run_id,span,'SUCCEEDED' if complete else 'REJECTED',output=output)
        return output
    except BaseException as exc:
        store.finish_span(run_id,span,'REJECTED',error={'code':getattr(exc,'code','ONTOLOGY_EXECUTION_FAILED'),'message':str(exc)})
        raise
