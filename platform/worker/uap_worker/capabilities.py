from __future__ import annotations

import csv
import json
import os
import sqlite3
import re
import time
from functools import lru_cache
from pathlib import Path
from urllib.parse import urlsplit

import httpx
from jsonschema import Draft202012Validator

from .common import WorkerError, canonical, digest, redact, scrub_values, state_path
from .mcp import _pin_endpoint
from .authorization import reauthorize
from .schemas import validate_value
from . import provenance
from . import state_db

_ACTIONS = "CREATE TABLE IF NOT EXISTS actions(k TEXT PRIMARY KEY,args_digest TEXT,status TEXT,result TEXT)"
# Idempotency receipts of registered write actions (platform state; the sqlite *adapter* below is a customer data source).
ACTIONS = state_db.Store("actions", "actions.sqlite", [_ACTIONS], [_ACTIONS], ["actions"])


def configuration_digest(config: dict) -> str:
    return digest({k: v for k, v in config.items() if k not in {'id', '_secrets', 'configDigest'}})


def safe_spec(capability_id: str, config: dict) -> dict:
    return {'id': capability_id, **{field: config[field] for field in ('effect', 'adapter', 'inputSchema', 'outputSchema', 'tenants', 'subjects', 'version', 'sourceMode', 'provider', 'dataVersion', 'writeGuarantees', 'requiresChangeControl') if field in config and config[field] is not None}, 'approvalPolicy': config.get('approvalPolicy', 'human' if config.get('effect') == 'write' else 'none'), 'configDigest': configuration_digest(config)}


@lru_cache(maxsize=1)
def _reasoning_schema() -> dict:
    contract = json.loads((Path(__file__).resolve().parents[2] / 'contracts' / 'ReasoningRequest.schema.json').read_text(encoding='utf-8'))
    contract.pop('$id', None)  # Embedded tool schemas keep local fragment resolution; the public contract retains its identity.
    contract['properties'].pop('snapshotId', None)
    contract['properties'].pop('clientRequestId', None)
    return contract


def registry() -> dict:
    builtins = {
        'knowledge.search': {'adapter': 'knowledge', 'effect': 'read', 'inputSchema': {'type': 'object', 'required': ['query'], 'properties': {'query': {'type': 'string', 'minLength': 1, 'maxLength': 16000}, 'datasetIds': {'type': 'array', 'items': {'type': 'string'}, 'maxItems': 100}, 'topK': {'type': 'integer', 'minimum': 1, 'maximum': 50}, 'minScore': {'type': 'number', 'minimum': -1, 'maximum': 1}}, 'additionalProperties': False}, 'outputSchema': {'type': 'object', 'required': ['results']}},
        'semantic.query': {'adapter': 'semantic', 'operation': 'query', 'effect': 'read', 'inputSchema': {'type': 'object', 'required': ['query'], 'properties': {'query': {'type': 'string', 'maxLength': 32000}, 'mode': {'enum': ['asserted', 'materialized']}}, 'additionalProperties': False}},
        'semantic.entails': {'adapter': 'semantic', 'operation': 'entails', 'effect': 'read', 'inputSchema': {'type': 'object', 'required': ['kind', 'subject', 'predicate', 'object'], 'properties': {'kind': {'enum': ['type', 'objectProperty']}, 'subject': {'type': 'string', 'maxLength': 2000}, 'predicate': {'type': 'string', 'maxLength': 2000}, 'object': {'type': 'string', 'maxLength': 2000}}, 'additionalProperties': False}},
    }
    builtins['ontology.query'] = {'adapter': 'ontology', 'effect': 'read', 'inputSchema': {'type': 'object', 'required': ['queryId'], 'properties': {'queryId': {'type': 'string', 'minLength': 1, 'maxLength': 120}, 'parameters': {'type': 'object'}}, 'additionalProperties': False}}
    builtins['semantic.reason'] = {'adapter': 'reasoning', 'effect': 'read', 'version': '1.0.0', 'inputSchema': _reasoning_schema(), 'outputSchema': {'type': 'object', 'required': ['runId', 'status', 'snapshotId', 'result', 'artifact']}}
    builtins['document.draft'] = {'adapter': 'document', 'effect': 'read', 'inputSchema': {'type': 'object', 'required': ['templateId', 'templateVersion'], 'properties': {'templateId': {'type': 'string', 'pattern': '^[A-Za-z0-9][A-Za-z0-9._-]{0,119}$'}, 'templateVersion': {'type': 'string', 'pattern': r'^(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)\.(0|[1-9][0-9]*)$'}}, 'additionalProperties': False}, 'outputSchema': {'type': 'object', 'required': ['draftText', 'draftHtml', 'draftDigest', 'complete', 'missingFields', 'signable']}}
    for capability in ('decision.results', 'decision.issues'):
        builtins[capability] = {'adapter':'decision', 'operation':capability.split('.')[1], 'effect':'read', 'inputSchema':{'type':'object'}, 'outputSchema':{'type':'object','required':['decisions','snapshotId']}}
    from .bank_data import specifications as bank_specifications
    builtins.update(bank_specifications())
    path = os.getenv("UAP_CAPABILITY_REGISTRY_FILE")
    if not path:
        return builtins
    try:
        config = json.loads(Path(path).read_text(encoding="utf-8-sig"))
        configured = config.get('capabilities', config)
        if not isinstance(configured, dict) or set(configured).intersection(builtins):
            raise WorkerError('CAPABILITY_REGISTRY_INVALID', 'Registry must be an object and cannot override built-in read capabilities', 503)
        return {**builtins, **configured}
    except (OSError, ValueError) as exc:
        raise WorkerError("CAPABILITY_REGISTRY_INVALID", "Administrator capability registry is unavailable", 503) from exc


async def resolve(capability_id: str, context: dict) -> dict:
    configured = registry().get(capability_id)
    if configured:
        expected = context.get('expectedCapabilityDigests')
        if expected is not None and (not isinstance(expected, dict) or expected.get(capability_id) != configuration_digest(configured)):
            raise WorkerError('CAPABILITY_CONFIGURATION_CHANGED', 'Capability configuration differs from the published manifest; publish a new package version', 409)
        return {**configured, 'id': capability_id}
    base, token = os.getenv('UAP_CORE_BASE_URL', '').rstrip('/'), os.getenv('UAP_SERVICE_TOKEN')
    if not base or not token or not context.get('runId'):
        raise WorkerError('CAPABILITY_NOT_REGISTERED', 'Capability has no administrator adapter or authenticated package binding', 422)
    from urllib.parse import quote
    try:
        async with httpx.AsyncClient(timeout=8, trust_env=False, follow_redirects=False) as client:
            response = await client.get(f"{base}/api/internal/executions/{quote(context['runId'], safe='')}/capabilities/{quote(capability_id, safe='')}", headers={'X-UAP-Service-Token': token}, params={'tenantId': context['tenantId'], 'subject': context['subject']})
            response.raise_for_status()
            result = response.json()
    except (httpx.HTTPError, ValueError, KeyError) as exc:
        raise WorkerError('CAPABILITY_BINDING_UNAVAILABLE', 'Current package capability binding could not be verified', 503) from exc
    if not isinstance(result, dict) or result.get('id') != capability_id:
        raise WorkerError('CAPABILITY_BINDING_INVALID', 'Core returned an invalid capability binding', 502)
    from .connections import specification
    spec = specification({'id': capability_id, 'adapter': result.get('adapter'), 'config': {k: v for k, v in result.items() if k not in {'id', 'adapter', '_secrets'}}, 'secrets': result.get('_secrets', {})}, result.get('effect', 'read'), context)
    expected = context.get('expectedCapabilityDigests')
    if expected is not None and (not isinstance(expected, dict) or expected.get(capability_id) != configuration_digest(spec)):
        raise WorkerError('CAPABILITY_CONFIGURATION_CHANGED', 'Resolved connection differs from the published capability manifest', 409)
    return spec


def _schema(schema: dict, value: object, label: str) -> None:
    validate_value(schema, value, label)

async def query_projection(turtle: str, query: str, context: dict) -> dict:
    """Internal bounded projection owned by an authorized run, using snapshot/query."""
    await reauthorize(context)
    if len(turtle.encode())>2_000_000 or re.search(r'\b(SERVICE|LOAD|INSERT|DELETE|CLEAR|DROP|CREATE|COPY|MOVE|ADD)\b',query,re.I):raise WorkerError('SEMANTIC_QUERY_DENIED','投影查询超限或含非只读语句',403)
    base=os.getenv('UAP_SEMANTIC_BASE_URL','').rstrip('/');token=os.getenv('UAP_SERVICE_TOKEN')
    if not base or not token:raise WorkerError('SEMANTIC_NOT_CONFIGURED','语义服务未配置',503)
    source_digest=digest(turtle.encode());ident='projection-'+digest([context['tenantId'],context['subject'],context['runId'],source_digest])
    request={'id':ident,'turtle':turtle,'shapes':'','sourceDocuments':[{'sourceId':'bank-projection-'+source_digest,'kind':'RUN_BOUND_TOOL_FACT_PROJECTION','path':'tool-projection.ttl','content':turtle,'sha256':source_digest}]}
    async with httpx.AsyncClient(timeout=55,trust_env=False,follow_redirects=False) as client:
        response=await client.post(base+'/snapshot',headers={'X-UAP-Service-Token':token},json=request)
        if response.status_code!=200 or response.json().get('status')!='READY':raise WorkerError('SEMANTIC_PROJECTION_REJECTED','运行投影未形成有效固定语义快照',502)
        snapshot=response.json();response=await client.post(base+'/query',headers={'X-UAP-Service-Token':token},json={'id':ident,'query':query,'mode':'asserted'})
        if response.status_code!=200:raise WorkerError('SEMANTIC_QUERY_FAILED','固定运行投影查询失败',502)
        if len(response.content)>1_000_000:raise WorkerError('SEMANTIC_QUERY_LIMIT','图谱查询结果超限',413)
        return {**response.json(),'projectionSnapshotId':ident,'projectionSnapshotDigest':snapshot.get('snapshotDigest',snapshot.get('digest')),'sourceGraphSha256':source_digest}


def _file(config: dict, key: str) -> Path:
    path, root = Path(config[key]).resolve(strict=True), Path(config["root"]).resolve(strict=True)
    if not path.is_relative_to(root) or not path.is_file():
        raise WorkerError("CONNECTOR_PATH_DENIED", "Connector path is outside its administrator-owned root", 403)
    return path


async def _policy(config: dict, context: dict, args: dict, idempotency_key: str | None = None) -> dict:
    authorization = await reauthorize({**context, 'capabilityId': config['id'], 'effect': config['effect'], 'argumentsDigest': digest(args), 'arguments': args, 'idempotencyKey': idempotency_key})
    # A grant is valid for this capability only; never carry a broad marker to the next call.
    context = {k: v for k, v in context.items() if k not in {'approvalPolicy', 'automaticGrantVerified', 'changeRequestVerified', 'changeRequestId', '_domainOperation', 'domainOperation'}}
    if 'domainOperation' in authorization:
        operation = authorization['domainOperation']
        if not isinstance(operation, dict) or operation.get('capabilityId') != config['id'] or operation.get('effect') != config['effect']:
            raise WorkerError('DOMAIN_OPERATION_INVALID', 'Authorized domain operation does not match the actual capability', 502)
        requirements = operation.get('evidenceRequirements', [])
        if not isinstance(requirements, list) or len(requirements) > 128 or any(
                not isinstance(path, str) or len(path) > 256 or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]*(?:\.[A-Za-z0-9_-]+)*', path) for path in requirements):
            raise WorkerError('DOMAIN_EVIDENCE_CONTRACT_INVALID', 'Evidence requirements must be a bounded array of explicit local JSON paths', 502)
        _schema(operation.get('inputSchema', {'type': 'object'}), args, 'Domain operation inputs')
        context['_domainOperation'] = operation
    if authorization.get('automaticGrantVerified') is True:
        context.update(approvalPolicy='automatic', automaticGrantVerified=True)
    for key in ('sourceMode', 'sources', 'changeRequestVerified', 'changeRequestId', 'templateDigest', 'approvalDigest'):
        if key in authorization:
            context[key] = authorization[key]
    if authorization.get('changeRequestVerified') is True:
        context['approvalState'] = 'APPROVED'
    # Tenant and subject originate from the authenticated Core, never model arguments.
    if not context.get("tenantId") or not context.get("subject"):
        raise WorkerError("IDENTITY_REQUIRED", "Execution requires authenticated tenant and subject", 403)
    if config.get("tenants") and context["tenantId"] not in config["tenants"]:
        raise WorkerError("CAPABILITY_TENANT_DENIED", "Capability is not granted to this tenant", 403)
    if config.get("subjects") and context["subject"] not in config["subjects"]:
        raise WorkerError("CAPABILITY_SUBJECT_DENIED", "Capability is not granted to this subject", 403)
    opa = os.getenv("UAP_OPA_DECISION_URL")
    if opa:
        try:
            async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
                response = await client.post(opa, json={"input": {"context": context, "capabilityId": config["id"], "effect": config["effect"], "arguments": redact(args)}})
                response.raise_for_status()
                if response.json().get("result") is not True:
                    raise WorkerError("OPA_DENIED", "Policy engine denied capability execution", 403)
        except httpx.HTTPError as exc:
            raise WorkerError("OPA_UNAVAILABLE", "Policy engine unavailable; execution denied", 503) from exc
    return context


def _domain_output(operation: dict | None, receipt: dict, result: object) -> None:
    if operation is None:
        return
    _schema(operation.get('outputSchema', {}), result, 'Domain operation output')
    missing = object()
    def read(value, path):
        for part in path.split('.'):
            if isinstance(value, dict) and part in value:
                value = value[part]
            elif isinstance(value, list) and part.isdigit() and int(part) < len(value):
                value = value[int(part)]
            else:
                return missing
        return value
    for path in operation.get('evidenceRequirements', []):
        value = read({**receipt, 'tool': receipt}, path)
        if value is missing:
            value = read(result, path)
        if value is missing or value is None or value == '' or value == [] or value == {}:
            raise WorkerError('DOMAIN_EVIDENCE_REQUIRED', 'Capability output omitted evidence required by the authorized domain operation', 502)


async def validate_reuse(outcome: dict, args: dict, context: dict, idempotency_key: str | None = None) -> None:
    """Cached reads retain their original arguments and face current policy again."""
    config = {**await resolve(outcome['capabilityId'], context), 'id': outcome['capabilityId']}
    if config.get('effect') != 'read' or outcome.get('effect') != 'read':
        raise WorkerError('SKILL_WRITE_DENIED', 'A resumed Skill capability must remain read-only', 403)
    if digest(args) != outcome.get('argumentsDigest'):
        raise WorkerError('SKILL_JOURNAL_INVALID', 'Cached capability arguments do not match their original evidence digest', 409)
    _schema(config.get('inputSchema', {'type': 'object'}), args, 'Cached capability inputs')
    trusted_context = await _policy(config, context, args, idempotency_key)
    _schema(config.get('outputSchema', {}), outcome.get('result'), 'Cached capability output')
    _domain_output(trusted_context.get('_domainOperation'), outcome, outcome.get('result'))


async def _adapter(config: dict, args: dict, context: dict, idempotency_key: str | None) -> dict | list:
    adapter = config.get("adapter")
    if adapter == 'recommendation':
        from .recommendation_runtime import execute as execute_recommendation
        return await execute_recommendation(config['operation'], args, context)
    if adapter == 'banking':
        from .bank_data import execute as execute_bank
        return await execute_bank(config, args, context)
    parameters = {**args, "_tenant": context["tenantId"], "_subject": context["subject"]}
    if adapter == 'reasoning':
        base, token = os.getenv('UAP_CORE_BASE_URL', '').rstrip('/'), os.getenv('UAP_SERVICE_TOKEN', '')
        if not base or not token or not context.get('runId') or not context.get('snapshotId'):
            raise WorkerError('REASONING_NOT_CONFIGURED', 'Reasoning requires Core authorization and a pinned execution snapshot', 503)
        from urllib.parse import quote
        async with httpx.AsyncClient(timeout=95, trust_env=False, follow_redirects=False) as client:
            response = await client.post(base + '/api/internal/executions/' + quote(context['runId'], safe='') + '/reasoning', headers={'X-UAP-Service-Token': token}, json={'tenantId': context['tenantId'], 'subject': context['subject'], 'query': args})
            if response.status_code >= 400:
                raise WorkerError('REASONING_EXECUTION_REJECTED', 'Server-bound reasoning authorization or execution was rejected', response.status_code)
            if len(response.content) > 2_000_000:
                raise WorkerError('REASONING_RESULT_LIMIT', 'Reasoning result exceeds the response budget', 413)
            return response.json()
    if adapter == 'document':
        from .drafting import generate
        return await generate(args, context)
    if adapter == 'decision':
        if not isinstance(context.get('ruleDecisions'), list):
            raise WorkerError('DECISION_CONTEXT_REQUIRED', 'Decision tools require server-computed rules from the pinned execution', 422)
        decisions = context['ruleDecisions']
        result = {'decisions':decisions, 'snapshotId':context.get('snapshotId'), 'sourceMode':provenance.mode(context.get('sourceMode'))}
        if config.get('operation') == 'issues':
            result['issues'] = [{'ruleId':d['id'], 'status':d['status'], 'reason':d.get('reason', ''), 'requiresEvidence':d['status']=='unknown', 'kind':'rule-derived-remediation'} for d in decisions if d.get('status') in {'fail','unknown'}]
        return result
    if adapter == 'ontology':
        base, token = os.getenv('UAP_CORE_BASE_URL', '').rstrip('/'), os.getenv('UAP_SERVICE_TOKEN', '')
        from urllib.parse import quote
        if not base or not token:
            raise WorkerError('ONTOLOGY_QUERY_UNAVAILABLE', 'Core ontology query service is unavailable', 503)
        async with httpx.AsyncClient(timeout=40, trust_env=False, follow_redirects=False) as client:
            response = await client.post(base + '/api/internal/executions/' + quote(context['runId'], safe='') + '/ontology-query', headers={'X-UAP-Service-Token': token}, json={'tenantId': context['tenantId'], 'subject': context['subject'], **args})
            if response.status_code >= 400:
                raise WorkerError('ONTOLOGY_QUERY_FAILED', 'Authorized ontology query was rejected', response.status_code)
            return response.json()
    if adapter == 'sandbox':
        if config['effect'] != 'read' or not isinstance(config.get('script'), str) or not config['script'].strip():
            raise WorkerError('SANDBOX_POLICY_INVALID', 'Sandbox computation is read-only and requires an administrator-registered script', 403)
        from .sandbox import run_python
        if not isinstance(config.get('image'), str) or not re.fullmatch(r'[^\s]+@sha256:[a-f0-9]{64}', config['image']):
            raise WorkerError('SANDBOX_POLICY_INVALID', 'Capability must pin its own sandbox image by SHA256 digest', 403)
        execution = await run_python(config['script'], min(max(int(config.get('timeoutSeconds', 20)), 1), 60), args, config['image'])
        try:
            output = json.loads(execution['stdout'])
            if execution.get('truncated') or not isinstance(output, dict) or set(output) != {'result'}:
                raise ValueError('invalid result')
        except (ValueError, TypeError) as exc:
            raise WorkerError('SANDBOX_OUTPUT_INVALID', 'Registered sandbox main(inputs) must return one JSON result without extra stdout', 502) from exc
        return {'result': output['result'], 'sandbox': {k: execution[k] for k in ('image', 'exitCode', 'containerName')}}
    if adapter == 'knowledge':
        from .knowledge import search
        return await search({**args, 'context': context})
    if adapter == 'semantic':
        base = os.getenv('UAP_SEMANTIC_BASE_URL', '').rstrip('/')
        token = os.getenv('UAP_SERVICE_TOKEN')
        if not base or not token or not context.get('snapshotId'):
            raise WorkerError('SEMANTIC_NOT_CONFIGURED', 'Semantic capability requires a service and bound snapshot', 503)
        operation = config.get('operation')
        if operation not in {'query', 'entails'} or config['effect'] != 'read':
            raise WorkerError('SEMANTIC_OPERATION_DENIED', 'Only read-only semantic operations are supported', 403)
        if operation == 'query' and re.search(r'\b(SERVICE|LOAD|INSERT|DELETE|CLEAR|DROP|CREATE|COPY|MOVE|ADD)\b', args.get('query', ''), re.I):
            raise WorkerError('SEMANTIC_QUERY_DENIED', 'Only local read-only SPARQL is permitted', 403)
        async with httpx.AsyncClient(timeout=35, trust_env=False, follow_redirects=False) as client:
            response = await client.post(f'{base}/{operation}', headers={'X-UAP-Service-Token': token}, json={**args, 'id': context['snapshotId']})
            response.raise_for_status()
            if len(response.content) > 1_000_000:
                raise WorkerError('CONNECTOR_RESULT_LIMIT', 'Semantic result exceeds 1 MB', 413)
            return response.json()
    if adapter == "csv":
        if config["effect"] != "read":
            raise WorkerError("CONNECTOR_EFFECT_INVALID", "CSV connector is read-only")
        path = _file(config, "path")
        if path.stat().st_size > 20_000_000:
            raise WorkerError("CONNECTOR_SIZE_LIMIT", "CSV exceeds 20 MB", 413)
        with path.open(encoding="utf-8-sig", newline="") as f:
            rows = []
            for index, row in enumerate(csv.DictReader(f)):
                if index >= 100_000:
                    raise WorkerError("CONNECTOR_ROW_LIMIT", "CSV exceeds 100000 rows")
                tenant_column = config.get("tenantColumn")
                if tenant_column and row.get(tenant_column) != context["tenantId"]:
                    continue
                filters = config.get("filters", {})
                if all(str(row.get(column, "")) == str(parameters.get(argument, "")) for column, argument in filters.items()):
                    rows.append(row)
                if len(rows) > int(config.get("maxRows", 1000)):
                    raise WorkerError('CONNECTOR_RESULT_LIMIT', 'CSV exceeds configured result limit; no complete dataset is returned', 413)
        return {"rows": rows, "sourceDigest": digest(path.read_bytes()), 'complete': True}
    if adapter == "sqlite":
        path = _file(config, "database")
        sql = config.get("sql", "")
        if not sql:
            raise WorkerError("CONNECTOR_SQL_MISSING", "Only administrator-registered SQL may execute")
        if "_tenant" not in sql and config.get("tenantScoped", True):
            raise WorkerError("CONNECTOR_SCOPE_INVALID", "Tenant-scoped SQL must bind :_tenant")
        db = sqlite3.connect(path.as_uri() + ("?mode=ro" if config["effect"] == "read" else "?mode=rw"), uri=True, timeout=5)
        db.row_factory = sqlite3.Row
        try:
            deadline = time.monotonic() + 10
            db.set_progress_handler(lambda: int(time.monotonic() > deadline), 10000)
            if config["effect"] == "read":
                db.execute("PRAGMA query_only=ON")
            def authorizer(action, arg1, arg2, database, source):
                denied = {sqlite3.SQLITE_ATTACH, sqlite3.SQLITE_DETACH, sqlite3.SQLITE_ALTER_TABLE, sqlite3.SQLITE_DROP_TABLE, sqlite3.SQLITE_DROP_INDEX, sqlite3.SQLITE_CREATE_TABLE, sqlite3.SQLITE_CREATE_TRIGGER, sqlite3.SQLITE_PRAGMA}
                if action in denied or (action == sqlite3.SQLITE_FUNCTION and str(arg2).lower() in {"load_extension", "writefile", "readfile"}):
                    return sqlite3.SQLITE_DENY
                return sqlite3.SQLITE_OK
            db.set_authorizer(authorizer)
            cursor = db.execute(sql, parameters)
            if cursor.description:
                rows = [dict(row) for row in cursor.fetchmany(int(config.get("maxRows", 1000)) + 1)]
                if len(rows) > int(config.get("maxRows", 1000)):
                    raise WorkerError("CONNECTOR_RESULT_LIMIT", "Query exceeded configured row limit")
                result = {"rows": rows, 'complete': True}
            else:
                result = {"affectedRows": cursor.rowcount, "lastInsertId": cursor.lastrowid}
            db.commit()
            return result
        finally:
            db.close()
    if adapter in {"postgresql", "mysql"}:
        if config["effect"] != "read":
            raise WorkerError("CONNECTOR_EFFECT_INVALID", "PostgreSQL/MySQL adapters are read-only")
        if config.get('governedQuery') is not None:
            # Phase 4 slice 4 item 5: the agent's SQL over the business model, executed by WrenAI under the platform's tenant rule.
            from . import governed_query
            return await governed_query.run(config, args, context)
        sql = config.get("sql", "")
        if not re.match(r"^\s*SELECT\b", sql, re.I) or ";" in sql.rstrip().rstrip(";") or re.search(r"\b(FOR\s+UPDATE|INTO\s+(?:OUTFILE|DUMPFILE)|SLEEP\s*\(|PG_SLEEP\s*\(|DBLINK|COPY|LOAD_FILE)\b", sql, re.I):
            raise WorkerError("CONNECTOR_SQL_DENIED", "Read-only DB adapters accept one administrator-registered SELECT")
        if "%(_tenant)s" not in sql and config.get("tenantScoped", True):
            raise WorkerError("CONNECTOR_SCOPE_INVALID", "Tenant-scoped SQL must bind %(_tenant)s")
        dsn = config.get('_secrets', {}).get('dsn') or os.getenv(config.get("dsnEnv", ""))
        if not dsn:
            raise WorkerError("CONNECTOR_CREDENTIAL_MISSING", "Database DSN must be configured in a server environment variable", 503)
        if adapter == "postgresql":
            import psycopg
            from psycopg.rows import dict_row
            with psycopg.connect(dsn, connect_timeout=5, row_factory=dict_row) as db:
                db.execute("SET TRANSACTION READ ONLY")
                db.execute("SET LOCAL statement_timeout = '10s'")
                rows = db.execute(sql, parameters).fetchmany(int(config.get("maxRows", 1000)) + 1)
        else:
            import pymysql
            from urllib.parse import unquote
            parsed = urlsplit(dsn)
            if parsed.scheme != "mysql" or not parsed.hostname:
                raise WorkerError("CONNECTOR_DSN_INVALID", "MySQL DSN must use mysql://", 503)
            db = pymysql.connect(host=parsed.hostname, port=parsed.port or 3306, user=unquote(parsed.username or ""), password=unquote(parsed.password or ""), database=parsed.path.lstrip("/"), connect_timeout=5, read_timeout=10, write_timeout=10, cursorclass=pymysql.cursors.DictCursor, autocommit=False)
            try:
                with db.cursor() as cursor:
                    cursor.execute("SET TRANSACTION READ ONLY")
                    cursor.execute("START TRANSACTION READ ONLY")
                    cursor.execute(sql, parameters)
                    rows = list(cursor.fetchmany(int(config.get("maxRows", 1000)) + 1))
                db.rollback()
            finally:
                db.close()
        if len(rows) > int(config.get("maxRows", 1000)):
            raise WorkerError("CONNECTOR_RESULT_LIMIT", "Database query exceeded configured row limit")
        # Convert driver values such as Decimal, datetime, UUID without leaking DSNs.
        return {"rows": json.loads(json.dumps(rows, default=str)), 'complete': True}
    if adapter == "http":
        # Transport projection belongs to the registered connection revision.
        # Approval/policy still covers the complete unprojected command above.
        request_fields = config.get('requestFields')
        if request_fields is not None:
            if not isinstance(request_fields,list) or not request_fields or len(request_fields) > 256 or any(not isinstance(key,str) or not re.fullmatch(r'[A-Za-z_][A-Za-z0-9_-]{0,127}',key) for key in request_fields) or len(request_fields) != len(set(request_fields)):
                raise WorkerError('CONNECTOR_REQUEST_MAPPING_INVALID', 'Registered HTTP requestFields must contain distinct simple field names', 422)
            parameters = {key:parameters[key] for key in request_fields if key in parameters}
        url = config["url"]
        parsed = urlsplit(url)
        if parsed.scheme not in {"http", "https"} or parsed.username or parsed.password or parsed.query or parsed.fragment or parsed.hostname not in config.get("allowedHosts", []):
            raise WorkerError("CONNECTOR_HOST_DENIED", "HTTP connector URL is outside its administrator allowlist", 403)
        # DNS pinning shares the same private-network flag as internal MCP connectors.
        pinned, host, extensions = _pin_endpoint(url)
        headers = {"Host": host}
        for header, value in config.get('_secrets', {}).get('headers', {}).items():
            if header.lower() in {'host', 'connection', 'content-length', 'transfer-encoding', 'proxy-authorization'}:
                raise WorkerError('CONNECTOR_HEADERS_INVALID', 'Transport-control headers cannot be overridden')
            headers[str(header)] = str(value)
        for header, env_name in config.get("secretHeaders", {}).items():
            value = os.getenv(env_name)
            if not value:
                raise WorkerError("CONNECTOR_CREDENTIAL_MISSING", "Connector credential is not configured", 503)
            headers[header] = value
        if idempotency_key:
            headers["Idempotency-Key"] = idempotency_key
        method = config.get("method", "GET").upper()
        if config["effect"] == "read" and method != "GET":
            registered = config.get('operationSpec', {})
            if not (method == 'POST' and registered.get('method') == 'POST'
                    and registered.get('effect') == 'read' and registered.get('administratorVerified') is True
                    and isinstance(registered.get('operationId'), str) and registered['operationId']):
                raise WorkerError("CONNECTOR_EFFECT_INVALID", "Read POST requires an administrator-verified operation contract", 403)
        async with httpx.AsyncClient(timeout=min(int(config.get("timeoutSeconds", 15)), 60), trust_env=False, follow_redirects=False) as client:
            response = await client.request(method, pinned, headers=headers, params=parameters if method == "GET" else None, json=parameters if method != "GET" else None, extensions=extensions)
            response.raise_for_status()
            if len(response.content) > 2_000_000:
                raise WorkerError("CONNECTOR_RESULT_LIMIT", "HTTP result exceeds 2 MB")
            result = response.json()
            if config["effect"] == "write" and not (isinstance(result, dict) and result.get(config.get("receiptField", "receiptId"))):
                raise WorkerError("ACTION_RECEIPT_MISSING", "Source system returned no business receipt; effect is unknown", 502)
            secrets = [os.getenv(name, '') for name in config.get('secretHeaders', {}).values()] + [str(value) for value in config.get('_secrets', {}).get('headers', {}).values()]
            return scrub_values(result, secrets)
    if adapter == "mcp":
        if config["effect"] != "read":
            raise WorkerError("MCP_EFFECT_POLICY_REQUIRED", "MCP capabilities must currently be registered as read-only", 403)
        from .mcp import interact
        headers = dict(config.get('_secrets', {}).get('headers', {}))
        for header, env_name in config.get("secretHeaders", {}).items():
            value = os.getenv(env_name)
            if not value:
                raise WorkerError("CONNECTOR_CREDENTIAL_MISSING", "MCP connector credential is not configured", 503)
            headers[header] = value
        result = await interact({"url": config["url"], "allowedHosts": config.get("allowedHosts", []), "headers": headers, "name": config["toolName"], "arguments": args}, call=True)
        return scrub_values(result['result'], [str(secret) for secret in headers.values()])
    raise WorkerError("CAPABILITY_ADAPTER_UNSUPPORTED", "Registered adapter is unsupported", 422)


async def call(capability_id: str, args: dict, context: dict, idempotency_key: str | None = None, trusted_config: dict | None = None, required_effect: str | None = None) -> dict:
    from . import telemetry
    with telemetry.tool_span(capability_id, required_effect or 'resolved'):
        return await _call(capability_id, args, context, idempotency_key, trusted_config, required_effect)


async def _call(capability_id: str, args: dict, context: dict, idempotency_key: str | None = None, trusted_config: dict | None = None, required_effect: str | None = None) -> dict:
    config = trusted_config if trusted_config is not None else await resolve(capability_id, context)
    if not config:
        raise WorkerError("CAPABILITY_NOT_REGISTERED", f"Capability {capability_id} has no administrator-approved adapter", 422)
    config = {**config, "id": capability_id}
    if config.get("effect") not in {"read", "write"}:
        raise WorkerError("CAPABILITY_EFFECT_REQUIRED", "Registered capability must declare read or write")
    if required_effect is not None and config['effect'] != required_effect:
        raise WorkerError('MODEL_WRITE_DENIED', 'Resolved model capability must remain read-only immediately before execution', 403)
    _schema(config.get("inputSchema", {"type": "object"}), args, "Capability inputs")
    context = await _policy(config, context, args, idempotency_key)
    action = config["effect"] == "write"
    key = None
    args_digest = digest({"args": args, "capability": {k:v for k,v in config.items() if k != '_secrets'}, "snapshotId": context.get("snapshotId")})
    if action:
        provenance.require_write_source(config, context)
        policy = config.get("approvalPolicy", "human")
        if policy not in {"human", "automatic"}:
            raise WorkerError("ACTION_POLICY_INVALID", "Write adapter requires explicit human or automatic policy", 403)
        if policy == "human" and context.get("approvalState") != "APPROVED":
            raise WorkerError("ACTION_APPROVAL_REQUIRED", "Registered write action requires persisted human approval", 403)
        if policy == "automatic" and not (config.get("tenants") and config.get("subjects")):
            raise WorkerError("ACTION_POLICY_INVALID", "Automatic writes require explicit tenant and subject grants", 403)
        if policy == 'automatic' and (context.get('approvalPolicy') != 'automatic' or context.get('automaticGrantVerified') is not True):
            raise WorkerError('ACTION_POLICY_INVALID', 'Automatic writes require a current server-verified automatic grant', 403)
        if not idempotency_key:
            raise WorkerError("IDEMPOTENCY_KEY_REQUIRED", "Write actions require a stable idempotency key", 422)
        key = digest([context["tenantId"], capability_id, idempotency_key] if not context.get("environmentId") or context.get("legacyRuntimeIdentity") else [context["environmentId"], context["tenantId"], capability_id, idempotency_key])
        with state_db.transaction(ACTIONS, lock=key) as db:
            prior = db.execute("SELECT args_digest,status,result FROM actions WHERE k=?", (key,)).fetchone()
            if prior:
                if prior[0] != args_digest:
                    raise WorkerError("IDEMPOTENCY_CONFLICT", "Idempotency key is already bound to different arguments or snapshot", 409)
                if prior[1] == "COMPLETED":
                    cached = {**json.loads(prior[2]), "replayedReceipt": True}
                    _domain_output(context.get('_domainOperation'), cached, cached.get('result'))
                    return cached
                raise WorkerError("UNKNOWN_EFFECT", "Prior execution is unfinished or has unknown effects; reconcile source system before any new action", 409)
            db.execute("INSERT INTO actions (k,args_digest,status,result) VALUES(?,?,?,?)", (key, args_digest, "RUNNING", "{}"))
    try:
        result = await _adapter(config, args, context, idempotency_key)
        _schema(config.get("outputSchema", {}), result, "Capability output")
        source = provenance.record(config, result, context)
        output = {"capabilityId": capability_id, "effect": config["effect"], "result": redact(result), "adapter": config["adapter"], "argumentsDigest": digest(args), "status": "COMPLETED", "replayedReceipt": False, "sourceProvenance": source, "sourceMode": source['sourceMode']}
        operation = context.get('_domainOperation')
        _domain_output(operation, {**output, 'result': result}, result)
        if operation is not None:
            output['domainOperation'] = {key: operation[key] for key in ('id', 'serviceDomainId', 'capabilityId', 'effect', 'profileId', 'profileDigest') if key in operation}
            output['domainOperation']['contractDigest'] = digest(operation)
        if action:
            with state_db.transaction(ACTIONS) as db:
                db.execute("UPDATE actions SET status='COMPLETED',result=? WHERE k=?", (canonical(output), key))
        return output
    except BaseException as exc:
        if action:
            with state_db.transaction(ACTIONS) as db:
                db.execute("UPDATE actions SET status='UNKNOWN_EFFECT' WHERE k=?", (key,))
            if not isinstance(exc, Exception):
                raise
            raise WorkerError("UNKNOWN_EFFECT", "Action did not produce a verified completion receipt; blind retry is prohibited", 502) from exc
        if not isinstance(exc, Exception):
            raise
        if isinstance(exc, WorkerError):
            raise
        raise WorkerError("CONNECTOR_FAILED", "Registered source connector failed; no business success is assumed", 502) from exc
