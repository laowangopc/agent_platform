"""Documented open chat gateway; execution remains in the isolated MVP Engine."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import json
from pathlib import Path
import re
import time
from urllib.parse import quote
import uuid

from fastapi import Depends, Request
from fastapi.responses import JSONResponse, StreamingResponse

from .store import MVPError


CHAT = "agent:chat"
REPORT = "agent:chat/report"
REPORT_CAPABILITIES = {REPORT, "report:download"}
PENDING = {"CREATED", "RUNNING"}
FAILED = {"FAILED", "UNKNOWN"}
OPEN_PREFIXES = ("/api/open/v1/", "/open/v1/")
PRIVATE_HEADERS = {"Cache-Control": "no-store", "X-Content-Type-Options": "nosniff", "Referrer-Policy": "no-referrer"}


def is_open_path(path):
    return path.startswith(OPEN_PREFIXES) or path.startswith('/a2a/') or path == "/api/reports/download"


def capability_for(path):
    if path.endswith("/me"):
        return None
    if path.endswith("/report/download") or path == "/api/reports/download":
        return REPORT
    if "/agent/" in path or path.endswith('/mcp/agent') or path.startswith('/a2a/'):
        return CHAT
    return None


class OpenAuditMiddleware:
    """Audit metadata only, including rejected calls and full SSE duration.

    A durable STARTED record precedes route execution. FINAL records share its
    auditId, so an interrupted process retains an explicitly unfinished call.
    Neither headers, query strings, bodies nor response content are captured.
    """
    def __init__(self, app, store):
        self.app, self.store = app, store

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or not is_open_path(scope.get("path", "")):
            return await self.app(scope, receive, send)
        started = time.monotonic()
        path = scope.get("path", "")
        common = {"auditId": "oca_" + uuid.uuid4().hex,
                  "time": datetime.now(timezone.utc).isoformat(),
                  "callerId": None, "path": path[:500],
                  "method": scope.get("method"), "capability": capability_for(path)}
        try:
            self.store.add_open_audit({**common, "phase": "STARTED", "statusCode": None, "durationMs": 0})
        except Exception:
            response = JSONResponse({"code": "ENGINE_UNAVAILABLE", "message": "调用记录暂时无法保存，请稍后重试。"}, status_code=503, headers=PRIVATE_HEADERS)
            return await response(scope, receive, send)
        status = None
        response_started = False
        interrupted = False

        async def observed_send(message):
            nonlocal status, response_started
            if message["type"] == "http.response.start":
                status = message["status"]
                response_started = True
            await send(message)

        try:
            await self.app(scope, receive, observed_send)
        except Exception:
            interrupted = True
            if response_started:
                raise  # A started SSE response retains its actual HTTP status.
            response = JSONResponse({"code": "ENGINE_UNAVAILABLE", "message": "服务暂时无法完成本次请求，请查询已有运行或联系管理员。"},
                                    status_code=503, headers=PRIVATE_HEADERS)
            await response(scope, receive, observed_send)
        except BaseException:
            interrupted = True
            raise
        finally:
            route = scope.get("route")
            self.store.add_open_audit({**common,
                "path": getattr(route, "path", common["path"]),
                "callerId": scope.get("state", {}).get("open_caller_id"),
                "phase": "FINAL", "statusCode": status,
                "durationMs": round((time.monotonic() - started) * 1000, 3),
                "interrupted": interrupted})


class OpenGateway:
    def __init__(self, store, engine, schedule, submission_lock):
        self.store, self.engine, self.schedule = store, engine, schedule
        self.submission_lock = submission_lock

    @staticmethod
    def require_chat(identity):
        if CHAT not in identity.get("capabilities", []):
            raise MVPError("FORBIDDEN", "此接入方没有问答权限。", 403)

    @staticmethod
    def require_report(identity):
        if not REPORT_CAPABILITIES.intersection(identity.get("capabilities", [])):
            raise MVPError("FORBIDDEN", "此接入方没有报告下载权限。", 403)

    async def body(self, request):
        try:
            value = await request.json()
        except (ValueError, UnicodeError, RecursionError):
            raise MVPError("BAD_REQUEST", "请提交有效的 JSON 请求。", 400) from None
        if not isinstance(value, dict) or not {"agent", "question"} <= set(value) or set(value) - {"agent", "question", "conversationId"}:
            raise MVPError("BAD_REQUEST", "请求只支持 agent、question 和可选的 conversationId。", 400)
        if any(not isinstance(value[k], str) or not value[k].strip() for k in ("agent", "question")):
            raise MVPError("BAD_REQUEST", "agent 和 question 须为非空文本。", 400)
        if "conversationId" in value and (not isinstance(value["conversationId"], str) or not value["conversationId"].strip()):
            raise MVPError("BAD_REQUEST", "conversationId 须为非空文本；新会话请省略此字段。", 400)
        return value

    def guard_agent(self, identity, agent):
        self.require_chat(identity)
        if agent not in identity.get("agents", []):
            raise MVPError("FORBIDDEN", "此接入方无权使用该智能体。", 403)
        try:
            asset = self.store.get_asset("agent", agent)
        except MVPError as exc:
            if exc.code == "ASSET_NOT_FOUND":
                raise MVPError("FORBIDDEN", "该智能体尚未开放。", 403) from None
            raise
        if asset.get("status") != "AVAILABLE":
            raise MVPError("FORBIDDEN", "该智能体尚未开放或已停用。", 403)

    def complete_run(self, run_id):
        run = self.store.get_run(run_id)
        request = run.get("request", {})
        conversation = request.get("conversationId")
        answer = (run.get("result") or {}).get("answer") if isinstance(run.get("result"), dict) else None
        if conversation and run.get("status") == "SUCCEEDED" and isinstance(answer, str) and answer.strip():
            self.store.complete_conversation(conversation, run["owner"], request["agent"],
                run_id, request["question"], answer)

    async def submit(self, body, identity, protocol_ref=None):
        self.guard_agent(identity, body["agent"])
        match = re.search(r"本次请求编号\s*[:：]\s*([^；;\s。]+)", body["question"])
        request_id = match[1] if match else None
        async with self.submission_lock:
            runs = self.store.list_runs()
            if protocol_ref is not None:
                if not isinstance(protocol_ref, str) or not protocol_ref or len(protocol_ref) > 256:
                    raise MVPError('BAD_REQUEST', '协议请求标识不正确', 400)
                for previous in runs:
                    if previous.get('owner') == identity['id'] and previous.get('request', {}).get('protocolRef') == protocol_ref:
                        original = previous['request']
                        if original.get('agent') != body['agent'] or original.get('question') != body['question']:
                            raise MVPError('REQUEST_ID_CONFLICT', '该协议请求编号已用于其他问题', 409)
                        submitted = body.get('conversationId')
                        if submitted and submitted not in {original.get('conversationId'), original.get('submittedConversationId')}:
                            raise MVPError('REQUEST_ID_CONFLICT', '该协议请求编号已用于其他会话', 409)
                        return previous
            if request_id:
                for run in runs:
                    if run.get("owner") != identity["id"] or run.get("clientRequestId") != request_id:
                        continue
                    original = run["request"]
                    accepted_conversations = {original.get("conversationId"), original.get("submittedConversationId")}
                    if original.get("agent") != body["agent"] or original.get("question") != body["question"] or (
                        body.get("conversationId") and body["conversationId"] not in accepted_conversations):
                        raise MVPError("REQUEST_ID_CONFLICT", "请求编号已用于不同内容或会话，请核对原请求。", 409)
                    return run
            conversation = self.store.get_or_create_conversation(identity["id"], body["agent"], body.get("conversationId"))
            cid = conversation["conversationId"]
            for previous in runs:
                req = previous.get("request", {})
                if previous.get("owner") != identity["id"] or req.get("agent") != body["agent"] or req.get("conversationId") != cid:
                    continue
                if previous.get("status") in PENDING:
                    return JSONResponse({"code": "CONVERSATION_BUSY", "message": "此会话上一轮仍在执行，请查询原运行，完成后再发送新问题。",
                        "runId": previous["runId"], "conversationId": cid,
                        "queryURL": self.query_url(previous["runId"])}, status_code=409)
                self.complete_run(previous["runId"])
            history = self.store.conversation_history(cid, identity["id"], body["agent"], limit=8)
            try:
                binding = self.engine.resolve_binding(body["agent"])
            except MVPError as exc:
                raise MVPError("ENGINE_UNAVAILABLE", "智能体执行配置暂不可用，请联系管理员。", 503) from exc
            if binding.get('reusableAssets'):
                from .reusable_assets import AssetRegistry
                for asset in binding['reusableAssets']['assets']:
                    AssetRegistry.permit(identity,asset['kind'],asset['id'])
            if binding.get('agent', {}).get('config', {}).get('outputContract'):
                from .product_output import MAX_QUESTION
                if len(body['question']) > MAX_QUESTION:
                    raise MVPError('QUESTION_TOO_LARGE', '产研请求超过 170000 字符，未静默截断或发起模型调用。', 413)
            request = {"agent": body["agent"], "question": body["question"], "conversationId": cid,
                       "submittedConversationId": body.get("conversationId"), "history": history}
            if binding.get('agent',{}).get('config',{}).get('agentRuntime')=='deepseek-harness':
                request.update(executionKind='product-harness',businessSystemId=identity['id'],requiredCapability='agent:chat')
            if protocol_ref is not None:
                request['protocolRef'] = protocol_ref
            run = self.store.create_run(request, binding, identity["id"])
            self.store.update_run(run["runId"], clientRequestId=request_id,
                businessSystemId=identity.get("businessSystemId"), environment=identity.get("environment"))
            self.schedule(run["runId"])
            return self.store.get_run(run["runId"])

    @staticmethod
    def query_url(run_id):
        return "/api/open/v1/agent/runs/" + quote(run_id, safe="")

    def own_run(self, run_id, identity):
        self.require_chat(identity)
        try:
            run = self.store.get_run(run_id)
        except MVPError as exc:
            if exc.status == 404:
                raise MVPError("NOT_FOUND", "找不到此运行。", 404) from None
            raise
        if run.get("owner") != identity["id"] or not run.get("request", {}).get("conversationId"):
            raise MVPError("NOT_FOUND", "找不到此运行。", 404)
        return run

    def hops(self, run_id):
        nodes = {}
        for event in self.store.events(run_id):
            if event.get("stage") != "tool" or not event.get("spanId"):
                continue
            span = event["spanId"]
            node = nodes.setdefault(span, {"spanId": span, "callId": event.get("callId")})
            data = event.get("data", {})
            if event.get("eventType") == "STARTED":
                node.update(name=data.get("input", {}).get("name"), status="RUNNING")
            else:
                node["status"] = event.get("status") or event.get("eventType")
        return list(nodes.values())

    def payload(self, run):
        rid, request = run["runId"], run["request"]
        self.complete_run(rid)
        valid, errors = [], []
        for record in self.store.artifact_records(rid):
            try:
                item = self.store.artifact(record["artifactId"])
                name = self.store.public_report_file(item["artifactId"])
                valid.append({"file": name, "kind": Path(name).suffix.lstrip(".").lower() or "file", "contract": None,
                    "fileName": Path(item.get("logicalPath", name)).name, "runId": rid,
                    "sha256": item["sha256"], "bytes": item["bytes"],
                    "url": "/api/open/v1/report/download?file=" + quote(name, safe="")})
            except MVPError as exc:
                errors.append({"artifactId": record["artifactId"], "code": exc.code, "message": exc.message})
        result = run.get("result")
        answer = result.get("answer") if isinstance(result, dict) else result
        return self.store.safe({"question": request["question"], "intent": "agent", "hops": self.hops(rid),
            "answer": answer if isinstance(answer, str) else "", "reportFiles": valid or None,
            "drafts": None, "engine": "integration-mvp", "conversationId": request["conversationId"],
            "runId": rid, "taskId": run["taskId"], "status": run["status"],
            "error": run.get("error"), "artifactErrors": errors, 'completion':run.get('completion'),
            'businessConclusion':run.get('businessConclusion'), 'artifactDelivery':run.get('artifactDelivery'),
            'traceCompleteness':run.get('traceCompleteness')})

    def response(self, run):
        if run.get('status') == 'CANCELED':
            return JSONResponse({**self.payload(run), 'code':'RUN_CANCELED', 'message':'运行已取消，已保留此前记录。',
                'queryURL':self.query_url(run['runId'])}, status_code=409)
        if run.get("status") in FAILED:
            return JSONResponse({**self.payload(run), "code": "ENGINE_UNAVAILABLE", "message": "本次执行未完成，已保留运行记录，请按运行编号查询详情。",
                "queryURL": self.query_url(run["runId"])}, status_code=503)
        payload = self.payload(run)
        if run.get("status") in PENDING:
            payload.update(pending=True, queryURL=self.query_url(run["runId"]),
                message="运行仍在继续；请查询本运行，不要重新发起生成。")
            return JSONResponse(payload, status_code=202)
        if not payload["answer"]:
            return JSONResponse({"code": "ENGINE_UNAVAILABLE", "message": "引擎未返回有效回答，请联系管理员核对本次运行。",
                "runId": run["runId"], "conversationId": run["request"]["conversationId"]}, status_code=503)
        return JSONResponse(payload)

    async def wait(self, run, identity):
        raw = identity.get("waitSeconds", 60)
        seconds = min(max(float(raw), 0), 120) if isinstance(raw, (float, int)) and not isinstance(raw, bool) else 60
        deadline = time.monotonic() + seconds
        while run.get("status") in PENDING and time.monotonic() < deadline:
            await asyncio.sleep(min(.05, max(0, deadline - time.monotonic())))
            run = self.store.get_run(run["runId"])
        return run

    @staticmethod
    def frame(event, data):
        return "event: " + event + "\ndata: " + json.dumps(data, ensure_ascii=False, separators=(",", ":")) + "\n\n"

    async def stream(self, request, run):
        rid, seq, state = run["runId"], 0, None
        try:
            while True:
                if await request.is_disconnected():
                    return  # The independent background task continues.
                run = self.store.get_run(rid)
                if run.get("status") != state:
                    state = run["status"]
                    yield self.frame("status", {"runId": rid, "status": state,
                        "conversationId": run["request"]["conversationId"], "queryURL": self.query_url(rid)})
                for event in self.store.events(rid, seq):
                    seq = max(seq, event["seq"])
                    if event.get("stage") == "tool":
                        data = event.get("data", {})
                        yield self.frame("tool", {"runId": rid, "seq": seq, "spanId": event.get("spanId"),
                            "callId": event.get("callId"), "status": event.get("status") or event.get("eventType"),
                            "name": data.get("input", {}).get("name")})
                if state not in PENDING:
                    response = self.response(run)
                    body = json.loads(response.body)
                    if response.status_code >= 400:
                        yield self.frame("error", body)
                    else:
                        yield self.frame("answer", body)
                        yield self.frame("done", {"runId": rid, "status": state})
                    return
                await asyncio.sleep(.05)
        except asyncio.CancelledError:
            raise
        except Exception:
            yield self.frame("error", {"code": "ENGINE_UNAVAILABLE", "message": "进度连接暂不可用，请查询已创建的运行。",
                "runId": rid, "queryURL": self.query_url(rid)})


def install_open_routes(app, gateway, caller, admin, download):
    @app.get("/api/admin/open-logs", dependencies=[Depends(admin)])
    def logs(limit: int = 200):
        # Store keeps append-only receipts and merges STARTED/FINAL by auditId.
        return gateway.store.list_open_audit(limit=min(max(limit, 1), 1000))

    @app.get("/api/open/v1/me")
    @app.get("/open/v1/me")
    def me(identity=Depends(caller)):
        return {"id": identity["id"], "capabilities": identity.get("capabilities", []), "agents": identity.get("agents", [])}

    @app.post("/api/open/v1/agent/chat")
    @app.post("/open/v1/agent/chat")
    async def chat(request: Request, identity=Depends(caller)):
        run = await gateway.submit(await gateway.body(request), identity)
        if isinstance(run, JSONResponse):
            return run
        return gateway.response(await gateway.wait(run, identity))

    @app.post("/api/open/v1/agent/chat/stream")
    @app.post("/open/v1/agent/chat/stream")
    async def chat_stream(request: Request, identity=Depends(caller)):
        run = await gateway.submit(await gateway.body(request), identity)
        if isinstance(run, JSONResponse):
            return run
        return StreamingResponse(gateway.stream(request, run), media_type="text/event-stream",
            headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})

    @app.get("/api/open/v1/agent/runs/{run_id}")
    @app.get("/open/v1/agent/runs/{run_id}")
    def run_query(run_id: str, identity=Depends(caller)):
        return gateway.response(gateway.own_run(run_id, identity))

    @app.get("/api/open/v1/report/download")
    @app.get("/open/v1/report/download")
    def report_download(file: str | None = None, identity=Depends(caller)):
        gateway.require_report(identity)
        if file is None or not file.strip():
            raise MVPError("BAD_REQUEST", "请提供 reportFiles 清单中的 file。", 400)
        try:
            artifact = gateway.store.find_public_report(file, identity["id"])
        except MVPError as exc:
            if exc.status == 404:
                raise MVPError("NOT_FOUND", "找不到此报告文件。", 404) from None
            raise
        return download(artifact, gateway.store.get_run(artifact["runId"]),
            gateway.store.public_report_file(artifact["artifactId"]))
