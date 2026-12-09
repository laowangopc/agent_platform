from __future__ import annotations

import hmac
import json
import importlib.util
import os
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import Depends, FastAPI, File, Form, Header, Request, UploadFile
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .common import WorkerError, redact, digest
from .documents import MAX_BYTES, extract
from .execution import execute, model_configured
from .mcp import interact
from .rendering import render, validate_html
from .capabilities import call as call_capability, registry, safe_spec
from . import connections, knowledge, workflow_api
from .skills import parse_skill
from .authorization import reauthorize
from .definitions import validate_definitions
from .schemas import parse_business_decimal, validate_business_inputs
from .domain_contracts import validate_domain_profile
from .tables import parse_table
from .harness import graph as harness_graph, store as harness_store
from . import schedules
from .ranking import validate_config as validate_strategy_config

app = FastAPI(title="Universal Agent Platform Worker", version="1.0.0")
from . import telemetry
telemetry.instrument_app(app, "uap-worker")  # ADR 0007: traces (OTLP when configured) and /metrics on 9464


@app.on_event("startup")
def _prepare_state() -> None:
    """Worker state tables (and the one-time SQLite import) exist before the first request."""
    from . import state_import
    state_import.prepare()

from .workbench import install_workbench
install_workbench(app)
from .collaboration_gateway import install as install_collaboration_gateway
install_collaboration_gateway(app)


async def service_auth(x_uap_service_token: str | None = Header(default=None)) -> None:
    configured = os.getenv("UAP_SERVICE_TOKEN")
    if not configured:
        raise WorkerError("SERVICE_TOKEN_NOT_CONFIGURED", "UAP_SERVICE_TOKEN must be set by the launcher", 503)
    if not x_uap_service_token or not hmac.compare_digest(configured, x_uap_service_token):
        raise WorkerError("UNAUTHORIZED", "A valid internal service token is required", 401)


@app.post('/schedules/sync', dependencies=[Depends(service_auth)])
async def sync_schedule(body: dict) -> dict:
    return await schedules.sync(body)


@app.post('/schedules/trigger', dependencies=[Depends(service_auth)])
async def trigger_schedule(body: dict) -> dict:
    return await schedules.trigger(body)


@app.post('/strategies/validate', dependencies=[Depends(service_auth)])
async def strategy_validation(body: dict) -> dict:
    # Validation only; nothing is stored. Core's strategy registry stores the returned digest.
    config = body.get('config')
    value = validate_strategy_config(config)
    return {'valid': True, 'configDigest': value, 'strategyId': config['id'], 'version': config['version']}


@app.post('/contracts/validate-domain-profile', dependencies=[Depends(service_auth)])
async def domain_profile_validation(body: dict) -> dict:
    return validate_domain_profile(body)


@app.post('/contracts/validate-business-input', dependencies=[Depends(service_auth)])
async def business_input_validation(request: Request) -> dict:
    # Parse decimal literals exactly: validation must not round a threshold value.
    raw = bytearray()
    async for chunk in request.stream():
        raw.extend(chunk)
        if len(raw) > 2_000_000:
            raise WorkerError('BUSINESS_INPUT_INVALID', 'Business form request exceeds the size limit', 422)
    try:
        def reject_constant(value):
            raise ValueError('Non-finite JSON number')
        body = json.loads(raw, parse_float=parse_business_decimal, parse_constant=reject_constant)
    except (ValueError, UnicodeDecodeError, RecursionError) as exc:
        raise WorkerError('BUSINESS_INPUT_INVALID', 'Business form request must be valid JSON', 422) from exc
    if not isinstance(body, dict):
        raise WorkerError('BUSINESS_INPUT_INVALID', 'Business form request must be an object', 422)
    if set(body) != {'schema', 'inputs'}:
        raise WorkerError('BUSINESS_INPUT_INVALID', 'Expected a business form schema and inputs only', 422)
    validate_business_inputs(body['schema'], body['inputs'])
    return {'valid': True, 'engine': 'jsonschema-draft2020-12', 'formatsChecked': True}


@app.exception_handler(WorkerError)
async def worker_error(request: Request, exc: WorkerError) -> JSONResponse:
    return JSONResponse({"code": exc.code, "message": exc.message, "requestId": str(uuid.uuid4())}, status_code=exc.status)


@app.exception_handler(Exception)
async def unexpected_error(request: Request, exc: Exception) -> JSONResponse:
    return JSONResponse({"code": "WORKER_FAILED", "message": "Worker execution failed; inspect restricted server logs", "requestId": str(uuid.uuid4())}, status_code=500)


class ExecuteRequest(BaseModel):
    context: dict[str, Any]
    package: dict[str, Any]
    objects: list[dict[str, Any]] = Field(default_factory=list)
    decisions: list[dict[str, Any]] = Field(default_factory=list)
    prompt: str = Field(default="", max_length=16000)
    inputs: dict[str, Any] = Field(default_factory=dict)
    mode: Literal["deterministic", "model"] = "deterministic"
    agentId: str | None = None


class RenderRequest(BaseModel):
    template: str
    data: dict[str, Any]
    context: dict[str, Any] = Field(default_factory=dict)
    resultSchema: dict[str, Any] | None = None


class HarnessRequest(ExecuteRequest):
    harness: dict[str, Any] = Field(default_factory=dict)


@app.post('/harness/execute', dependencies=[Depends(service_auth)])
async def harness_execute(body: HarnessRequest) -> dict:
    return redact(await harness_graph.execute(body.model_dump()))


@app.post('/harness/inspect', dependencies=[Depends(service_auth)])
async def harness_inspect(body: dict) -> dict:
    context = {**body.get('context', {}), 'operation': 'inspect'}
    await reauthorize(context)
    return redact(await harness_graph.inspect(context))


@app.post('/harness/events', dependencies=[Depends(service_auth)])
async def harness_events(body: dict) -> dict:
    context = {**body.get('context', {}), 'operation': 'inspect'}
    await reauthorize(context)
    return redact(harness_store.events(context, int(body.get('after', 0))))


@app.post('/harness/control', dependencies=[Depends(service_auth)])
async def harness_control(body: dict) -> dict:
    context = {**body.get('context', {}), 'operation': 'harness.control'}
    await reauthorize(context)
    return harness_store.set_control(context, body.get('action', ''))


class MCPRequest(BaseModel):
    url: str
    allowedHosts: list[str] = Field(default_factory=list)
    headers: dict[str, str] = Field(default_factory=dict)
    acceptSchemaDrift: bool = False
    name: str | None = None
    arguments: dict[str, Any] = Field(default_factory=dict)


@app.get("/health")
async def health() -> dict:
    return {"status": "UP", "modelConfigured": model_configured(), "temporalConfigured": bool(os.getenv("UAP_TEMPORAL_ADDRESS")), "capabilities": {"jinjaReports": True, "documentExtraction": ["pdf", "docx", "html", "md", "csv", "xlsx"], "mcpClient": "streamable-http with JSON/SSE; legacy SSE endpoint transport not implemented", "temporal": "configured" if os.getenv("UAP_TEMPORAL_ADDRESS") else "NOT_CONFIGURED", "model": "configured" if model_configured() else "NOT_CONFIGURED", "pdf": "browser availability checked on use" if importlib.util.find_spec("playwright") else "UNAVAILABLE", "actionExecution": "server-registered HTTP and SQLite adapters; approval and idempotency journal enforced"}}


@app.get("/capabilities", dependencies=[Depends(service_auth)])
async def list_capabilities() -> dict:
    return {'capabilities': [safe_spec(k, v) for k, v in registry().items()]}


@app.post('/packages/validate-definitions', dependencies=[Depends(service_auth)])
async def package_validate_definitions(body: dict) -> dict:
    return validate_definitions(body)


@app.post('/tables/parse', dependencies=[Depends(service_auth)])
async def tables_parse(file: UploadFile = File(...), context: str = Form(...), sheet: str | None = Form(default=None)) -> dict:
    import json
    try:
        identity = json.loads(context)
    except (ValueError, TypeError) as exc:
        raise WorkerError('TABLE_CONTEXT_INVALID', 'context must be a trusted Core JSON object', 422) from exc
    if not isinstance(identity, dict):
        raise WorkerError('TABLE_CONTEXT_INVALID', 'context must be a trusted Core JSON object', 422)
    await reauthorize(identity)
    result = parse_table(file.filename or 'table', await file.read(MAX_BYTES + 1), sheet)
    await reauthorize(identity)
    return result


@app.post("/capabilities/execute", dependencies=[Depends(service_auth)])
async def capability_endpoint(body: dict) -> dict:
    return await call_capability(body.get("capabilityId", ""), body.get("arguments", {}), body.get("context", {}), body.get("idempotencyKey"))


@app.post("/execute", dependencies=[Depends(service_auth)])
async def execute_endpoint(body: ExecuteRequest) -> dict:
    return redact(await execute(body.model_dump()))


@app.post("/render", dependencies=[Depends(service_auth)])
async def render_endpoint(body: RenderRequest) -> dict:
    return render(body.template, body.data, body.context, body.resultSchema, require_result=True)


@app.post("/extract", dependencies=[Depends(service_auth)])
async def extract_endpoint(file: UploadFile = File(...)) -> dict:
    payload = await file.read(MAX_BYTES + 1)
    return extract(file.filename or "upload", payload)


@app.post("/mcp/discover", dependencies=[Depends(service_auth)])
async def discover_endpoint(body: MCPRequest) -> dict:
    return redact(await interact(body.model_dump()))


@app.post("/mcp/call", dependencies=[Depends(service_auth)])
async def call_endpoint(body: MCPRequest) -> dict:
    if not body.name:
        raise WorkerError("MCP_TOOL_REQUIRED", "name is required", 422)
    return redact(await interact(body.model_dump(), call=True))


def _pdf_launch_options() -> dict[str, Any]:
    channel = os.getenv("UAP_PDF_BROWSER_CHANNEL", "").strip()
    executable = os.getenv("UAP_PDF_EXECUTABLE_PATH", "").strip()
    if channel and executable:
        raise WorkerError("PDF_BROWSER_CONFIG_INVALID", "Set only one of UAP_PDF_BROWSER_CHANNEL and UAP_PDF_EXECUTABLE_PATH", 503)
    options: dict[str, Any] = {"headless": True}
    if channel:
        if channel not in {"chrome", "msedge"}:
            raise WorkerError("PDF_BROWSER_CONFIG_INVALID", "UAP_PDF_BROWSER_CHANNEL must be chrome or msedge", 503)
        options["channel"] = channel
    elif executable:
        try:
            path = Path(executable)
            if not path.is_absolute() or not path.is_file() or not os.access(path, os.X_OK):
                raise ValueError("An existing absolute executable path is required")
            options["executable_path"] = str(path.resolve(strict=True))
        except (OSError, ValueError, RuntimeError) as exc:
            raise WorkerError("PDF_BROWSER_CONFIG_INVALID", "UAP_PDF_EXECUTABLE_PATH must identify an existing executable file using an absolute path", 503) from exc
    return options


@app.post("/pdf", dependencies=[Depends(service_auth)])
async def pdf_endpoint(body: dict) -> Response:
    html = body.get("html", "")
    if not isinstance(html, str) or len(html) > 4_000_000:
        raise WorkerError("PDF_INPUT_INVALID", "HTML must be at most 4 MB")
    validate_html(html)
    launch_options = _pdf_launch_options()
    try:
        from playwright.async_api import async_playwright
        async with async_playwright() as p:
            browser = await p.chromium.launch(**launch_options)
            try:
                page = await browser.new_page(java_script_enabled=False)
                await page.route("**/*", lambda route: route.abort())
                await page.set_content(html, wait_until="domcontentloaded")
                pdf = await page.pdf(format="A4", print_background=True)
            finally:
                await browser.close()
    except ImportError as exc:
        raise WorkerError("PDF_UNAVAILABLE", "Install the locked pdf dependency group and provision the configured browser before enabling PDF output; no browser is downloaded by this endpoint", 503) from exc
    except Exception as exc:
        raise WorkerError("PDF_UNAVAILABLE", "PDF renderer or selected browser is unavailable; verify the administrator browser configuration and installed browser. No PDF was generated and no browser download was attempted", 503) from exc
    return Response(pdf, media_type="application/pdf")


@app.post('/connections/discover', dependencies=[Depends(service_auth)])
async def connection_discover(body: dict) -> dict:
    return redact(await connections.discover(body))


@app.post('/connections/draft-model', dependencies=[Depends(service_auth)])
async def connection_draft_model(body: dict) -> dict:
    from . import model_draft
    return redact(await model_draft.draft(body))


@app.post('/connections/execute', dependencies=[Depends(service_auth)])
async def connection_execute(body: dict) -> dict:
    return redact(await connections.execute_connection(body))


@app.post('/actions/execute', dependencies=[Depends(service_auth)])
async def action_execute(body: dict) -> dict:
    return redact(await connections.execute_action(body))


@app.post('/skills/import', dependencies=[Depends(service_auth)])
async def skill_import(body: dict) -> dict:
    await reauthorize(body.get('context', {}))
    configured = set(registry()) | set(body.get('trustedBindingIds', []))
    requested = body.get('allowedToolIds', [])
    if not isinstance(requested, list) or not set(requested).issubset(configured):
        raise WorkerError('SKILL_TOOL_DENIED', 'Import allowlist must be a subset of administrator-registered tools', 403)
    return {'skill': parse_skill(body.get('source', ''), requested, body.get('availableSkillIds', []))}


@app.post('/knowledge/ingest', dependencies=[Depends(service_auth)])
async def knowledge_ingest(body: dict) -> dict:
    return redact(await knowledge.ingest(body))


@app.post('/knowledge/ingest-file', dependencies=[Depends(service_auth)])
async def knowledge_ingest_file(file: UploadFile = File(...), context: str = Form(...), datasetId: str = Form(...), documentId: str = Form(...), allowedSubjects: str | None = Form(default=None)) -> dict:
    import json
    try:
        identity = json.loads(context)
        acl = json.loads(allowedSubjects) if allowedSubjects is not None else None
    except (ValueError, TypeError) as exc:
        raise WorkerError('KNOWLEDGE_CONTEXT_INVALID', 'context and allowedSubjects must be JSON values', 422) from exc
    return redact(await knowledge.ingest_file({'context': identity, 'datasetId': datasetId, 'documentId': documentId, 'allowedSubjects': acl}, file.filename or 'document', await file.read(MAX_BYTES + 1)))


@app.post('/knowledge/search', dependencies=[Depends(service_auth)])
async def knowledge_search(body: dict) -> dict:
    return redact(await knowledge.search(body))


@app.post('/workflows/start', dependencies=[Depends(service_auth)])
async def workflow_start(body: dict) -> dict:
    return await workflow_api.start(body)


@app.get('/workflows/{execution_id}', dependencies=[Depends(service_auth)])
async def workflow_status(execution_id: str, tenantId: str) -> dict:
    return redact(await workflow_api.status(execution_id, tenantId))


@app.post('/workflows/{execution_id}/approve', dependencies=[Depends(service_auth)])
async def workflow_approve(execution_id: str, body: dict) -> dict:
    return await workflow_api.update(execution_id, body, 'approve')


@app.post('/workflows/{execution_id}/cancel', dependencies=[Depends(service_auth)])
async def workflow_cancel(execution_id: str, body: dict) -> dict:
    return await workflow_api.update(execution_id, body, 'cancel')
