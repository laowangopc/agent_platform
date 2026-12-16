"""Pinned, bounded protocol adapters for the existing authenticated chat gateway.

MCP: 2025-11-25 Streamable HTTP, initialization/tools subset; not 2026-07-28.
A2A: legacy 0.1.0 tasks/*, text input; deliberately not modern message/send.
Primary specifications and unsupported optional features: gap-closure-20261103/PROTOCOLS.md.
No adapter fetches client URLs or executes arbitrary tool names.
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import hashlib
import inspect
import json
import math
import re
from urllib.parse import quote
import uuid

from fastapi import Request
from fastapi.responses import JSONResponse, Response, StreamingResponse

from .store import MVPError


MCP_VERSION = "2025-11-25"
A2A_VERSION = "0.1.0"
MAX_RPC_BYTES = 256 * 1024
MAX_TEXT_BYTES = 64 * 1024
MAX_SESSION_CALLS = 128
PENDING = {"CREATED", "RUNNING"}
MCP_PATHS = ("/api/open/v1/mcp/agent", "/open/v1/mcp/agent")


class RpcFault(Exception):
    def __init__(self, code, message, data=None, http=200):
        super().__init__(message)
        self.code, self.message, self.data, self.http = code, message, data, http


def _hash(*values):
    return hashlib.sha256(json.dumps(values, ensure_ascii=False, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _object(value, allowed, required=()):
    if not isinstance(value, dict) or set(value) - set(allowed) or not set(required) <= set(value):
        raise RpcFault(-32602, "Invalid method parameters")
    return value


def _text(value, maximum=200, *, multiline=False):
    if (not isinstance(value, str) or not value.strip() or len(value.encode("utf-8")) > maximum
            or any(ord(c) < 32 and not (multiline and c in "\n\r\t") for c in value)):
        raise RpcFault(-32602, "Invalid text parameter")
    return value


def _metadata(value):
    if value is not None and (not isinstance(value, dict) or len(json.dumps(value, ensure_ascii=False).encode()) > 8192):
        raise RpcFault(-32602, "Invalid metadata")


def _history_length(value):
    if value is None:
        return 0
    if isinstance(value, bool) or not isinstance(value, int) or not 0 <= value <= 64:
        raise RpcFault(-32602, "historyLength must be an integer between 0 and 64")
    return value


def _envelope(request_id, *, result=None, error=None):
    return {"jsonrpc": "2.0", "id": request_id, **({"error": error} if error is not None else {"result": result})}


def _fault_response(request_id, fault):
    error = {"code": fault.code, "message": fault.message}
    if fault.data is not None:
        error["data"] = fault.data
    return JSONResponse(_envelope(request_id, error=error), status_code=fault.http)


async def _await(value):
    return await value if inspect.isawaitable(value) else value


def _pairs(items):
    value = {}
    for key, item in items:
        if key in value:
            raise ValueError("duplicate JSON member")
        value[key] = item
    return value


def _float(value):
    result = float(value)
    if not math.isfinite(result): raise ValueError("non-finite JSON number")
    return result


async def _read_rpc(request, store, *, notifications=False, a2a=False):
    if request.headers.get("content-type", "").split(";", 1)[0].strip().lower() != "application/json":
        raise RpcFault(-32600, "Content-Type must be application/json", http=415)
    chunks, count = [], 0
    async for chunk in request.stream():
        count += len(chunk)
        if count > MAX_RPC_BYTES:
            raise RpcFault(-32600, "JSON-RPC request is too large", http=413)
        chunks.append(chunk)
    try:
        value = json.loads(b"".join(chunks).decode("utf-8"), object_pairs_hook=_pairs, parse_float=_float,
                           parse_constant=lambda _: (_ for _ in ()).throw(ValueError()))
    except (ValueError, UnicodeError, RecursionError):
        raise RpcFault(-32700, "Parse error", http=400) from None
    if (not isinstance(value, dict) or set(value) - {"jsonrpc", "id", "method", "params"}
            or value.get("jsonrpc") != "2.0" or not isinstance(value.get("method"), str)
            or not value["method"] or len(value["method"]) > 100):
        raise RpcFault(-32600, "Invalid JSON-RPC request", http=400)
    if "id" not in value:
        if not notifications:
            raise RpcFault(-32600, "A request id is required", http=400)
    else:
        rid = value["id"]
        if (isinstance(rid, bool) or not (isinstance(rid, (str, int)) or a2a and (rid is None or isinstance(rid, float)))
                or isinstance(rid, str) and (not rid or len(rid.encode()) > 200)
                or store.safe(rid) != rid):
            raise RpcFault(-32600, "Invalid JSON-RPC request id", http=400)
    return value


class Protocols:
    def __init__(self, gateway, caller, cancel_run):
        self.gateway, self.store, self.caller, self.cancel_run = gateway, gateway.store, caller, cancel_run
        from .cluster_lock import AdmissionLock
        self.admission = AdmissionLock(self.store, 'protocol-admission')  # also across Worker replicas

    async def identity(self, request):
        identity = await _await(self.caller(request))
        self.gateway.require_chat(identity)
        return identity

    def origin(self, request):
        supplied = request.headers.get("origin")
        if supplied and supplied != str(request.base_url).rstrip("/"):
            raise RpcFault(-32008, "Origin is not allowed", http=403)

    def get(self, namespace, key, owner):
        return self.store.protocol_get(namespace, key, owner)

    def put(self, namespace, key, owner, value):
        return self.store.protocol_put(namespace, key, owner, value)

    def identifier(self, value):
        value = _text(value)
        if self.store.safe(value) != value:
            raise RpcFault(-32602, "An identifier must not contain a managed secret")
        return value

    def _translate(self, exc, a2a=False):
        if isinstance(exc, RpcFault):
            return exc
        if isinstance(exc, MVPError):
            if exc.status == 401:
                return RpcFault(-32007 if a2a else -32001, "Authentication required", http=401)
            if exc.status == 403:
                return RpcFault(-32008, "Authorization failed", http=403)
            if exc.status == 404:
                return RpcFault(-32001, "Task not found" if a2a else "Session not found", http=200 if a2a else 404)
            if exc.status == 429:
                return RpcFault(-32010, "Resource limit exceeded", http=429)
        return RpcFault(-32011 if a2a else -32603, "Service temporarily unavailable", http=503)

    def public(self, run):
        # Whitelist fields: executor stack traces, paths and raw evidence never cross this adapter.
        response = self.gateway.response(run)
        raw = json.loads(response.body)
        allowed = {"question", "intent", "hops", "answer", "reportFiles", "drafts", "engine",
                   "conversationId", "runId", "taskId", "status", "pending", "queryURL", "message", "code"}
        result = {key: raw[key] for key in allowed if key in raw}
        result["httpStatus"] = response.status_code
        return self.store.safe(result)

    def _recover(self, reference, identity, agent):
        matches = [run for run in self.store.list_runs() if run.get("owner") == identity["id"]
                   and run.get("request", {}).get("protocolRef") == reference]
        if len(matches) != 1 or matches[0].get("request", {}).get("agent") != agent:
            return None
        return matches[0]

    async def _submit(self, body, identity, reference):
        result = await self.gateway.submit(body, identity, protocol_ref=reference)
        if isinstance(result, JSONResponse):
            payload = json.loads(result.body)
            raise RpcFault(-32009, "Conversation is busy", {key: payload[key] for key in
                           ("runId", "queryURL", "conversationId") if key in payload})
        return result

    # MCP 2025-11-25: optional HTTP sessions are deliberately implemented, GET streams are not.
    def mcp_headers(self, request):
        self.origin(request)
        version = request.headers.get("mcp-protocol-version")
        if version and version != MCP_VERSION:
            raise RpcFault(-32600, "Unsupported MCP protocol version", {"supported": [MCP_VERSION]}, http=400)
        accepts = {item.split(";", 1)[0].strip().lower() for item in request.headers.get("accept", "").split(",")}
        if not {"application/json", "text/event-stream"} <= accepts:
            raise RpcFault(-32600, "Accept must include application/json and text/event-stream", http=406)

    def mcp_session(self, request, identity):
        sid = request.headers.get("mcp-session-id", "")
        if not sid or len(sid) > 128 or not all(0x21 <= ord(c) <= 0x7e for c in sid):
            raise RpcFault(-32600, "Mcp-Session-Id is required", http=400)
        session = self.get("mcp_session", sid, identity["id"])
        if not session or session.get("closed"):
            raise RpcFault(-32001, "Session not found", http=404)
        try:
            expired = datetime.fromisoformat(session["expiresAt"]) <= datetime.now(timezone.utc)
        except (ValueError, KeyError, TypeError):
            expired = True
        if expired:
            raise RpcFault(-32001, "Session not found", http=404)
        return sid, session

    def mcp_tools(self, identity):
        result = {}
        for agent in sorted(set(identity.get("agents", []))):
            try:
                self.gateway.guard_agent(identity, agent)
            except MVPError as exc:
                if exc.status in {403, 404}:
                    continue
                raise
            name = "ask_" + agent
            if len(name) > 128 or not re.fullmatch(r"[A-Za-z0-9_.-]+", name):
                name = "ask_" + re.sub(r"[^A-Za-z0-9_.-]", "_", agent)[:90] + "_" + _hash(agent)[:20]
            result[name] = agent
        return result

    async def mcp(self, request):
        rid = None
        try:
            self.mcp_headers(request)
            identity = await self.identity(request)
            rpc = await _read_rpc(request, self.store, notifications=True)
            rid, method, params = rpc.get("id"), rpc["method"], rpc.get("params", {})
            if not isinstance(params, dict):
                raise RpcFault(-32602, "Parameters must be an object")
            if method == "initialize":
                if "id" not in rpc:
                    raise RpcFault(-32600, "initialize must be a request", http=400)
                _object(params, {"protocolVersion", "capabilities", "clientInfo"}, {"protocolVersion", "capabilities", "clientInfo"})
                _text(params["protocolVersion"], 100)
                if not isinstance(params["capabilities"], dict):
                    raise RpcFault(-32602, "Invalid client capabilities")
                info = _object(params["clientInfo"], {"name", "version", "title", "description", "icons", "websiteUrl"}, {"name", "version"})
                _text(info["name"]); _text(info["version"])
                sid = uuid.uuid4().hex
                self.put("mcp_session", sid, identity["id"], {"initialized": False, "calls": {},
                    "expiresAt": (datetime.now(timezone.utc) + timedelta(hours=1)).isoformat()})
                result = {"protocolVersion": MCP_VERSION, "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "integration_mvp_mcp", "version": "0.1.0"},
                    "instructions": "Authenticated agent tools only. Pending tool results include an owned REST queryURL; no native MCP tasks or URL tools."}
                return JSONResponse(_envelope(rid, result=result), headers={"Mcp-Session-Id": sid, "MCP-Protocol-Version": MCP_VERSION})
            if method == "ping":
                _object(params, {"_meta"}); _metadata(params.get("_meta"))
                return Response(status_code=202) if "id" not in rpc else JSONResponse(_envelope(rid, result={}))
            sid, session = self.mcp_session(request, identity)
            if method == "notifications/initialized":
                if "id" in rpc:
                    raise RpcFault(-32600, "initialized must be a notification", http=400)
                _object(params, {"_meta"}); _metadata(params.get("_meta"))
                async with self.admission:
                    session = self.mcp_session(request, identity)[1]
                    session["initialized"] = True
                    self.put("mcp_session", sid, identity["id"], session)
                return Response(status_code=202)
            if method == "notifications/cancelled":
                if "id" in rpc:
                    raise RpcFault(-32600, "cancelled must be a notification", http=400)
                _object(params, {"requestId", "reason", "_meta"}, {"requestId"})
                request_id = params["requestId"]
                if isinstance(request_id, bool) or not isinstance(request_id, (int, str)):
                    raise RpcFault(-32602, "Invalid cancellation request id")
                if "reason" in params: _text(params["reason"], 1000, multiline=True)
                _metadata(params.get("_meta"))
                call = session.get("calls", {}).get(_hash(request_id))
                if call and call.get("runId"):
                    run = self.gateway.own_run(call["runId"], identity)
                    if run["status"] in PENDING:
                        await _await(self.cancel_run(run["runId"], identity))
                return Response(status_code=202)
            if "id" not in rpc:
                return Response(status_code=202)  # Unknown notifications never execute tools.
            if not session.get("initialized"):
                raise RpcFault(-32600, "Send notifications/initialized before normal operation", http=400)
            if method == "tools/list":
                _object(params, {"cursor", "_meta"}); _metadata(params.get("_meta"))
                cursor = params.get("cursor", "0")
                if not isinstance(cursor, str) or not re.fullmatch(r"[0-9]{1,7}", cursor):
                    raise RpcFault(-32602, "Invalid cursor")
                items = sorted(self.mcp_tools(identity).items())
                offset = int(cursor)
                if offset > len(items):
                    raise RpcFault(-32602, "Invalid cursor")
                tools = [{"name": name, "description": "Ask authorized agent " + agent + ". May create reports and use model quota.",
                    "inputSchema": {"type": "object", "properties": {"question": {"type": "string", "minLength": 1},
                        "conversation_id": {"type": "string", "minLength": 1}}, "required": ["question"], "additionalProperties": False},
                    "annotations": {"readOnlyHint": False, "destructiveHint": True, "idempotentHint": False, "openWorldHint": True}}
                    for name, agent in items[offset:offset + 50]]
                result = {"tools": tools}
                if offset + len(tools) < len(items): result["nextCursor"] = str(offset + len(tools))
                return JSONResponse(_envelope(rid, result=result))
            if method != "tools/call":
                raise RpcFault(-32601, "Method not found")
            _object(params, {"name", "arguments", "_meta"}, {"name", "arguments"}); _metadata(params.get("_meta"))
            agent = self.mcp_tools(identity).get(_text(params["name"], 128))
            if not agent:
                raise RpcFault(-32602, "Unknown or unavailable tool")
            arguments = _object(params["arguments"], {"question", "conversation_id"}, {"question"})
            question = _text(arguments["question"], MAX_TEXT_BYTES, multiline=True)
            body = {"agent": agent, "question": question}
            if "conversation_id" in arguments: body["conversationId"] = _text(arguments["conversation_id"])
            call_key, fingerprint = _hash(rid), _hash(agent, arguments)
            reference = "mcp:" + _hash(identity["id"], sid, rid)
            async with self.admission:
                session = self.mcp_session(request, identity)[1]
                calls = session.setdefault("calls", {})
                previous = calls.get(call_key)
                if previous and previous.get("fingerprint") != fingerprint:
                    raise RpcFault(-32602, "Request id was already used for different arguments")
                run = self.gateway.own_run(previous["runId"], identity) if previous and previous.get("runId") else self._recover(reference, identity, agent)
                if not run:
                    if previous and previous.get("state") != "RETRYABLE":
                        raise RpcFault(-32603, "Admission outcome is unknown; no duplicate execution was started")
                    if not previous and len(calls) >= MAX_SESSION_CALLS:
                        raise RpcFault(-32010, "Session call limit reached; initialize a new session")
                    calls[call_key] = {"fingerprint": fingerprint, "state": "ADMITTING"}
                    self.put("mcp_session", sid, identity["id"], session)
                    try:
                        run = await self._submit(body, identity, reference)
                    except RpcFault as exc:
                        if exc.code == -32009:
                            calls[call_key]["state"] = "RETRYABLE"
                            self.put("mcp_session", sid, identity["id"], session)
                        raise
                    except MVPError as exc:
                        if exc.code in {"FORBIDDEN", "ENGINE_UNAVAILABLE", "REQUEST_ID_CONFLICT"}:
                            calls[call_key]["state"] = "RETRYABLE"
                            self.put("mcp_session", sid, identity["id"], session)
                        raise
                calls[call_key] = {"fingerprint": fingerprint, "runId": run["runId"], "state": "LINKED"}
                self.put("mcp_session", sid, identity["id"], session)
            run = await self.gateway.wait(run, identity)
            public = self.public(run)
            result = {"content": [{"type": "text", "text": json.dumps(public, ensure_ascii=False)}],
                      "structuredContent": public, "isError": public["httpStatus"] >= 400 or run["status"] in {"PARTIAL", "CANCELED", "CANCELLED"}}
            return JSONResponse(_envelope(rid, result=result))
        except Exception as exc:
            return _fault_response(rid, self._translate(exc))

    async def mcp_end(self, request):
        try:
            self.origin(request)
            if request.headers.get("mcp-protocol-version", MCP_VERSION) != MCP_VERSION:
                raise RpcFault(-32600, "Unsupported MCP protocol version", http=400)
            identity = await self.identity(request)
            async with self.admission:
                sid, _ = self.mcp_session(request, identity)
                self.store.protocol_delete("mcp_session", sid, identity["id"])
            return Response(status_code=204)
        except Exception as exc:
            return _fault_response(None, self._translate(exc))

    # A2A 0.1.0: task id/session id are scoped to caller and agent, never path names.
    def a2a_key(self, owner, agent, external, session=False):
        return ("session_" if session else "task_") + _hash(owner, agent, external)

    def a2a_record(self, identity, agent, external):
        record = self.get("a2a_task", self.a2a_key(identity["id"], agent, external), identity["id"])
        if not record or record.get("kind") != "task":
            raise RpcFault(-32001, "Task not found")
        run = self.gateway.own_run(record["runId"], identity) if record.get("runId") else self._recover(record["reference"], identity, agent)
        if not run:
            raise RpcFault(-32011, "Task admission outcome is not confirmed; no duplicate execution was started")
        if run.get("request", {}).get("agent") != agent:
            raise RpcFault(-32001, "Task not found")
        return record, run

    def a2a_guard(self, identity, agent, *, new=False):
        self.gateway.require_chat(identity)
        if agent not in identity.get("agents", []):
            raise RpcFault(-32008, "Authorization failed", http=403)
        if new: self.gateway.guard_agent(identity, agent)

    async def a2a_submit(self, agent, params, identity):
        _object(params, {"id", "sessionId", "message", "historyLength", "metadata", "pushNotification"}, {"id", "message"})
        external = self.identifier(params["id"])
        external_session = params.get("sessionId")
        if external_session is not None: self.identifier(external_session)
        _metadata(params.get("metadata")); _history_length(params.get("historyLength"))
        if params.get("pushNotification") is not None:
            raise RpcFault(-32003, "Push Notification is not supported")
        message = _object(params["message"], {"role", "parts", "metadata"}, {"role", "parts"})
        _metadata(message.get("metadata"))
        if message["role"] != "user" or not isinstance(message["parts"], list) or not 1 <= len(message["parts"]) <= 16:
            raise RpcFault(-32602, "A user message with 1 to 16 text parts is required")
        texts = []
        for part in message["parts"]:
            if not isinstance(part, dict) or part.get("type") != "text":
                raise RpcFault(-32005, "Only text/plain message parts are supported")
            _object(part, {"type", "text", "metadata"}, {"type", "text"}); _metadata(part.get("metadata"))
            texts.append(_text(part["text"], MAX_TEXT_BYTES, multiline=True))
        question = _text("\n".join(texts), MAX_TEXT_BYTES, multiline=True)
        key = self.a2a_key(identity["id"], agent, external)
        reference = "a2a:" + _hash(identity["id"], agent, external)
        async with self.admission:
            old = self.get("a2a_task", key, identity["id"])
            if old:
                if old.get("questionDigest") != _hash(question) or external_session not in {None, old.get("sessionId"), old.get("clientSessionId")}:
                    raise RpcFault(-32009, "Existing task cannot be restarted with a different message or session")
                if old.get("state") != "RETRYABLE":
                    return self.a2a_record(identity, agent, external)
            session_id = external_session or (old or {}).get("sessionId") or "a2s_" + uuid.uuid4().hex
            session_key = self.a2a_key(identity["id"], agent, session_id, session=True)
            session = self.get("a2a_task", session_key, identity["id"])
            conversation = session.get("conversationId") if session else None
            if session and not conversation:
                prior = self.get("a2a_task", session.get("pendingTaskKey", ""), identity["id"])
                recovered = self._recover(prior["reference"], identity, agent) if prior else None
                if not recovered:
                    raise RpcFault(-32011, "Session admission outcome is not confirmed")
                conversation = recovered["request"]["conversationId"]
            self.a2a_guard(identity, agent, new=True)
            record = {"kind": "task", "id": external, "agent": agent, "sessionId": session_id,
                "clientSessionId": external_session, "questionDigest": _hash(question), "reference": reference, "state": "ADMITTING"}
            self.put("a2a_task", key, identity["id"], record)
            self.put("a2a_task", session_key, identity["id"], {"kind": "session", "pendingTaskKey": key, "conversationId": conversation})
            body = {"agent": agent, "question": question}
            if conversation: body["conversationId"] = conversation
            try:
                run = await self._submit(body, identity, reference)
            except RpcFault as exc:
                if exc.code == -32009:
                    record["state"] = "RETRYABLE"
                    self.put("a2a_task", key, identity["id"], record)
                raise
            except MVPError as exc:
                if exc.code in {"FORBIDDEN", "ENGINE_UNAVAILABLE", "REQUEST_ID_CONFLICT"}:
                    record["state"] = "RETRYABLE"
                    self.put("a2a_task", key, identity["id"], record)
                raise
            record.update(runId=run["runId"], conversationId=run["request"]["conversationId"], state="LINKED")
            self.put("a2a_task", key, identity["id"], record)
            self.put("a2a_task", session_key, identity["id"], {"kind": "session", "conversationId": record["conversationId"]})
            return record, run

    def a2a_task(self, record, run, identity, history_length=0):
        public = self.public(run)
        state = {"CREATED": "submitted", "RUNNING": "working", "SUCCEEDED": "completed",
                 "CANCELED": "canceled", "CANCELLED": "canceled", "FAILED": "failed", "PARTIAL": "failed"}.get(run["status"], "unknown")
        answer = public.get("answer") or public.get("message") or ("执行未完成，请查询平台运行记录。" if state in {"failed", "unknown"} else "")
        status = {"state": state, "timestamp": run.get("endedAt") or run.get("startedAt") or run["createdAt"]}
        if answer: status["message"] = {"role": "agent", "parts": [{"type": "text", "text": answer}]}
        artifacts = []
        for item in public.get("reportFiles") or []:
            if not isinstance(item.get("file"), str) or any(c in item["file"] for c in ("/", "\\")):
                continue
            artifacts.append({"name": item["file"], "index": len(artifacts), "append": False, "lastChunk": True,
                "parts": [{"type": "file", "file": {"name": item["file"],
                    "uri": "/api/open/v1/report/download?file=" + quote(item["file"], safe="")}}],
                "metadata": {"sha256": item.get("sha256"), "bytes": item.get("bytes"), "authentication": "Bearer; report capability required"}})
        value = {"id": record["id"], "sessionId": record["sessionId"], "status": status, "artifacts": artifacts or None,
            "metadata": {"protocolVersion": A2A_VERSION, "runId": run["runId"], "platformTaskId": run["taskId"],
                "platformStatus": run["status"], "conversationId": run["request"]["conversationId"], "queryURL": self.gateway.query_url(run["runId"])}}
        if history_length:
            history = [{"role": "agent" if m["role"] == "assistant" else "user", "parts": [{"type": "text", "text": m["content"]}]}
                       for m in run["request"].get("history", [])]
            history.append({"role": "user", "parts": [{"type": "text", "text": run["request"]["question"]}]})
            if public.get("answer"): history.append({"role": "agent", "parts": [{"type": "text", "text": public["answer"]}]})
            value["history"] = history[-history_length:]
        return self.store.safe(value)

    async def a2a_stream(self, request, rpc_id, record, run, identity):
        previous, artifacts_sent = None, set()
        try:
            while True:
                if await request.is_disconnected(): return
                run = self.gateway.own_run(run["runId"], identity)
                task = self.a2a_task(record, run, identity)
                for artifact in task.get("artifacts") or []:
                    if artifact["name"] not in artifacts_sent:
                        artifacts_sent.add(artifact["name"])
                        yield "data: " + json.dumps(_envelope(rpc_id, result={"id": record["id"], "artifact": artifact}), ensure_ascii=False) + "\n\n"
                terminal = run["status"] not in PENDING
                signature = json.dumps(task["status"], sort_keys=True)
                if signature != previous or terminal:
                    previous = signature
                    yield "data: " + json.dumps(_envelope(rpc_id, result={"id": record["id"], "status": task["status"], "final": terminal}), ensure_ascii=False) + "\n\n"
                if terminal: return
                await asyncio.sleep(.05)
        except asyncio.CancelledError:
            raise  # Disconnect never cancels the independently scheduled run.
        except Exception:
            yield "data: " + json.dumps(_envelope(rpc_id, error={"code": -32011, "message": "Task stream interrupted; use tasks/get"})) + "\n\n"

    async def a2a(self, request, agent):
        rid = None
        try:
            self.origin(request)
            identity = await self.identity(request)
            self.a2a_guard(identity, agent)
            rpc = await _read_rpc(request, self.store, a2a=True)
            rid, method, params = rpc["id"], rpc["method"], rpc.get("params", {})
            if not isinstance(params, dict):
                raise RpcFault(-32602, "Parameters must be an object")
            if rid is None and method in {"tasks/sendSubscribe", "tasks/resubscribe"}:
                raise RpcFault(-32600, "Streaming requires a non-null request id", http=400)
            if method in {"tasks/send", "tasks/sendSubscribe"}:
                record, run = await self.a2a_submit(agent, params, identity)
                if method == "tasks/sendSubscribe":
                    return StreamingResponse(self.a2a_stream(request, rid, record, run, identity), media_type="text/event-stream",
                        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
                run = await self.gateway.wait(run, identity)
                return JSONResponse(_envelope(rid, result=self.a2a_task(record, run, identity, _history_length(params.get("historyLength")))))
            if method in {"tasks/get", "tasks/cancel", "tasks/resubscribe"}:
                _object(params, {"id", "metadata", "historyLength"} if method != "tasks/cancel" else {"id", "metadata"}, {"id"})
                _metadata(params.get("metadata")); length = _history_length(params.get("historyLength"))
                record, run = self.a2a_record(identity, agent, _text(params["id"]))
                if method == "tasks/cancel":
                    if run["status"] not in PENDING:
                        raise RpcFault(-32002, "Task cannot be canceled")
                    run = await _await(self.cancel_run(run["runId"], identity))
                    if run.get("status") not in {"CANCELED", "CANCELLED"}:
                        raise RpcFault(-32002, "Cancellation outcome could not be confirmed", {"runId": run["runId"], "platformStatus": run.get("status")})
                if method == "tasks/resubscribe":
                    return StreamingResponse(self.a2a_stream(request, rid, record, run, identity), media_type="text/event-stream",
                        headers={"Cache-Control": "no-store", "X-Accel-Buffering": "no"})
                return JSONResponse(_envelope(rid, result=self.a2a_task(record, run, identity, length)))
            if method.startswith("tasks/pushNotification/"):
                raise RpcFault(-32003, "Push Notification is not supported")
            raise RpcFault(-32601, "Method not found")
        except Exception as exc:
            return _fault_response(rid, self._translate(exc, a2a=True))

    async def card(self, request, agent):
        try:
            self.origin(request)
            identity = await self.identity(request)
            self.a2a_guard(identity, agent, new=True)
            asset = self.store.get_asset("agent", agent)
            card = {"name": asset["config"].get("displayName") or asset["config"].get("name") or agent,
                "description": "A2A 0.1.0 legacy task compatibility. Text input only; newer message/send and push notifications are not implemented.",
                "url": str(request.base_url).rstrip("/") + "/a2a/" + quote(agent, safe=""),
                "version": "integration-mvp-a2a-0.1.0", "capabilities": {"streaming": True, "pushNotifications": False, "stateTransitionHistory": False},
                "authentication": {"schemes": ["Bearer"]}, "defaultInputModes": ["text/plain"], "defaultOutputModes": ["text/plain"],
                "skills": [{"id": "ask", "name": "Ask agent", "description": "Run the authorized configured agent; may generate authenticated report links.", "tags": ["chat"]}]}
            return JSONResponse(self.store.safe(card), headers={"Cache-Control": "no-store"})
        except Exception as exc:
            return _fault_response(None, self._translate(exc, a2a=True))


def install_protocol_routes(app, gateway, caller, cancel_run):
    """Install once; Store persistence and actual run cancellation are supplied by the app."""
    adapter = Protocols(gateway, caller, cancel_run)
    app.state.protocols = adapter

    async def mcp_post(request: Request):
        return await adapter.mcp(request)

    async def mcp_get(request: Request):
        try:
            adapter.origin(request)
            if request.headers.get("mcp-protocol-version", MCP_VERSION) != MCP_VERSION:
                raise RpcFault(-32600, "Unsupported MCP protocol version", http=400)
            await adapter.identity(request)
            return Response(status_code=405, headers={"Allow": "POST, DELETE"})
        except Exception as exc:
            return _fault_response(None, adapter._translate(exc))

    async def mcp_delete(request: Request):
        return await adapter.mcp_end(request)

    async def a2a_rpc(agent: str, request: Request):
        return await adapter.a2a(request, agent)

    async def a2a_card(agent: str, request: Request):
        return await adapter.card(request, agent)

    for path in MCP_PATHS:
        app.add_api_route(path, mcp_post, methods=["POST"])
        app.add_api_route(path, mcp_get, methods=["GET"])
        app.add_api_route(path, mcp_delete, methods=["DELETE"])
    app.add_api_route("/a2a/{agent}", a2a_rpc, methods=["POST"])
    app.add_api_route("/a2a/{agent}/.well-known/agent.json", a2a_card, methods=["GET"])
    return adapter
