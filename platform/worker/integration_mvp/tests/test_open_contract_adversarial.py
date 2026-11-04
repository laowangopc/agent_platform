"""TEST_ONLY adversarial gateway boundaries; no real model or business calls."""
import asyncio
import json
from pathlib import Path

import httpx
import pytest
import pytest_asyncio

from integration_mvp.app import create_app


ADMIN = "TEST_ONLY-open-adversarial-admin-" + "a" * 40
ALPHA = "TEST_ONLY-open-adversarial-alpha-" + "b" * 40
BETA = "TEST_ONLY-open-adversarial-beta-" + "c" * 40
AGENT = "TEST_ONLY-open-agent"
REPORT = "agent:chat/report"


@pytest_asyncio.fixture
async def application(tmp_path):
    app = create_app(tmp_path / "r", ADMIN)
    yield app
    tasks = list(app.state.active)
    for task in tasks:
        task.cancel()
    if tasks:
        await asyncio.gather(*tasks, return_exceptions=True)
    app.state.store.close()


def headers(secret):
    return {"Authorization": "bearer " + secret}


def caller(app, name, secret, capabilities=None, wait=0):
    store = app.state.store
    key = store.put_credential(name + "-key", {
        "purpose": "platform", "allowedTarget": "http://testserver",
    }, secret)
    store.put_asset("caller", name, {
        "credentialRef": {"id": key["id"], "version": key["version"]},
        "agents": [AGENT], "capabilities": capabilities or ["agent:chat", REPORT],
        "waitSeconds": wait, "status": "AVAILABLE",
    })


async def terminal(client, payload, secret):
    for _ in range(150):
        response = await client.get(payload["queryURL"], headers=headers(secret))
        if response.status_code != 202:
            return response
        await asyncio.sleep(.01)
    pytest.fail("TEST_ONLY background run did not finish")


def configured_agent(app, business_input):
    store = app.state.store
    key = store.put_credential("TEST_ONLY-model-key", {
        "purpose": "model", "allowedTarget": "https://TEST-ONLY-model.invalid",
    }, "TEST_ONLY-model-secret-never-real")
    store.put_asset("model", "TEST_ONLY-model", {
        "baseUrl": "https://TEST-ONLY-model.invalid/v1", "model": "TEST_ONLY-model",
        "credentialRef": {"id": key["id"], "version": key["version"]},
        "status": "AVAILABLE",
    })
    store.put_asset("connection", "TEST_ONLY-data", {
        "baseUrl": "https://TEST-ONLY-data.invalid", "allowAnonymous": True,
        "status": "AVAILABLE",
    })
    store.put_asset("tool", "TEST_ONLY-lookup", {
        "name": "lookup_application", "connection": {"id": "TEST_ONLY-data", "version": "1"},
        "method": "GET", "path": "/applications/{applicationId}/input", "readOnly": True,
        "businessInput": business_input, "status": "AVAILABLE",
        "inputSchema": {"type": "object", "properties": {
            "customerId": {"type": "string"}, "applicationId": {"type": "string"},
            "revision": {"type": "integer"}},
            "required": ["customerId", "applicationId", "revision"], "additionalProperties": False},
        "identityMapping": {"customerId": "customerId", "applicationId": "applicationId", "revision": "revision"},
    })
    store.put_asset("agent", AGENT, {
        "model": {"id": "TEST_ONLY-model", "version": "1"}, "skills": [],
        "tools": [{"id": "TEST_ONLY-lookup", "version": "1"}], "status": "AVAILABLE",
        "limits": {"maxRounds": 3},
    })


@pytest.mark.asyncio
@pytest.mark.parametrize("business_input", [True, False])
async def test_history_cannot_supply_this_turn_business_identity_but_generic_tools_still_work(application, business_input):
    configured_agent(application, business_input)
    caller(application, "TEST_ONLY-alpha", ALPHA)
    business_calls, captured_messages = [], []

    async def boundary(method, url, request_headers, **kwargs):
        if url.startswith("https://TEST-ONLY-model.invalid/"):
            messages = kwargs["payload"]["messages"]
            captured_messages.append(messages)
            if messages[-1]["role"] == "tool":
                message = {"role": "assistant", "content": "TEST_ONLY completed response"}
                reason = "stop"
            else:
                message = {"role": "assistant", "content": None, "tool_calls": [{
                    "id": "TEST_ONLY-call", "type": "function", "function": {
                        "name": "lookup_application", "arguments": json.dumps({
                            "customerId": "TEST_ONLY-C1", "applicationId": "TEST_ONLY-A1", "revision": 1})}}]}
                reason = "tool_calls"
            body = {"model": "TEST_ONLY-model", "choices": [{"finish_reason": reason, "message": message}]}
        elif url.startswith("https://TEST-ONLY-data.invalid/"):
            business_calls.append(url)
            body = {"customerId": "TEST_ONLY-C1", "applicationId": "TEST_ONLY-A1", "revision": 1}
        else:
            pytest.fail("TEST_ONLY unexpected outbound target")
        response = httpx.Response(200, json=body, request=httpx.Request(method, url))
        return response, response.content

    application.state.engine._request = boundary
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://testserver") as client:
        first = await client.post("/api/open/v1/agent/chat", headers=headers(ALPHA), json={
            "agent": AGENT, "question": "本次请求编号：TEST_ONLY-first；客户ID：TEST_ONLY-C1；申请ID：TEST_ONLY-A1；业务修订号：1。"})
        first = await terminal(client, first.json(), ALPHA) if first.status_code == 202 else first
        assert first.status_code == 200 and first.json()["status"] == "SUCCEEDED"
        assert len(business_calls) == 1
        second = await client.post("/api/open/v1/agent/chat", headers=headers(ALPHA), json={
            "agent": AGENT, "question": "TEST_ONLY 继续刚才那笔，不再重填业务编号。",
            "conversationId": first.json()["conversationId"]})
        second = await terminal(client, second.json(), ALPHA) if second.status_code == 202 else second
        assert second.status_code == 200
        assert any("TEST_ONLY-C1" in str(message.get("content", "")) for message in captured_messages[2])
        if business_input:
            assert len(business_calls) == 1
            assert second.json()["status"] != "SUCCEEDED"
            events = application.state.store.events(second.json()["runId"])
            assert "BUSINESS_REFERENCE_MISSING" in json.dumps(events)
        else:
            assert len(business_calls) == 2 and second.json()["status"] == "SUCCEEDED"


@pytest.mark.asyncio
async def test_foreign_busy_conversation_is_neither_reused_nor_disclosed(application, monkeypatch):
    store, engine = application.state.store, application.state.engine
    store.put_asset("agent", AGENT, {"status": "AVAILABLE"})
    caller(application, "TEST_ONLY-alpha", ALPHA)
    caller(application, "TEST_ONLY-beta", BETA)
    monkeypatch.setattr(engine, "resolve_binding", lambda *args: {})
    pending_started, release = asyncio.Event(), asyncio.Event()
    seen = []

    async def execute(run_id):
        run = store.get_run(run_id)
        seen.append(run)
        store.update_run(run_id, status="RUNNING")
        if run["request"]["question"] == "TEST_ONLY-alpha-pending":
            pending_started.set()
            await release.wait()
        store.update_run(run_id, status="SUCCEEDED", result={"answer": "TEST_ONLY answer " + run["request"]["question"]})
        return store.get_run(run_id)

    monkeypatch.setattr(engine, "execute", execute)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://testserver") as client:
        try:
            first = await client.post("/api/open/v1/agent/chat", headers=headers(ALPHA), json={
                "agent": AGENT, "question": "TEST_ONLY-alpha-private-history"})
            first = await terminal(client, first.json(), ALPHA) if first.status_code == 202 else first
            conversation = first.json()["conversationId"]
            pending = await client.post("/api/open/v1/agent/chat", headers=headers(ALPHA), json={
                "agent": AGENT, "question": "TEST_ONLY-alpha-pending", "conversationId": conversation})
            assert pending.status_code == 202
            await asyncio.wait_for(pending_started.wait(), 2)
            busy = await client.post("/api/open/v1/agent/chat", headers=headers(ALPHA), json={
                "agent": AGENT, "question": "TEST_ONLY-alpha-third", "conversationId": conversation})
            assert busy.status_code == 409 and busy.json()["code"] == "CONVERSATION_BUSY"
            assert len(store.list_runs()) == 2
            foreign = await client.post("/api/open/v1/agent/chat", headers=headers(BETA), json={
                "agent": AGENT, "question": "TEST_ONLY-beta-question", "conversationId": conversation})
            foreign = await terminal(client, foreign.json(), BETA) if foreign.status_code == 202 else foreign
            assert foreign.status_code == 200 and foreign.json()["conversationId"] != conversation
            beta = next(run for run in seen if run["owner"] == "TEST_ONLY-beta")
            assert beta["request"].get("history") == []
            assert "TEST_ONLY-alpha-private-history" not in foreign.text
            assert pending.json()["runId"] not in foreign.text
            denied = await client.get(pending.json()["queryURL"], headers=headers(BETA))
            assert denied.status_code == 404 and "TEST_ONLY-alpha" not in denied.text
        finally:
            release.set()
            if application.state.active:
                await asyncio.gather(*list(application.state.active), return_exceptions=True)


@pytest.mark.asyncio
async def test_foreign_report_alias_and_legacy_id_never_read_original(application, monkeypatch):
    store = application.state.store
    caller(application, "TEST_ONLY-alpha", ALPHA, [REPORT])
    caller(application, "TEST_ONLY-beta", BETA, [REPORT])
    run = store.create_run({"agent": AGENT, "question": "TEST_ONLY"}, {}, "TEST_ONLY-alpha")
    span = store.start_span(run["runId"], "script", {})
    report = Path(run["outputDir"]) / "TEST_ONLY_中文报告.html"
    raw = b"<p>TEST_ONLY owned original</p>"
    report.write_bytes(raw)
    artifact = store.register_artifact(run["runId"], span, report)
    store.finish_span(run["runId"], span, "SUCCEEDED")
    store.update_run(run["runId"], status="SUCCEEDED")
    caller_config = store.get_asset("caller", "TEST_ONLY-alpha")["config"]
    store.put_asset("caller", "TEST_ONLY-alpha", {**caller_config, "agents": ["TEST_ONLY-other-agent"]})
    alias = store.public_report_file(artifact["artifactId"])
    original = store._file_evidence
    reads = []

    def observed(*args, **kwargs):
        reads.append(args[0]["runId"])
        return original(*args, **kwargs)

    monkeypatch.setattr(store, "_file_evidence", observed)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://testserver") as client:
        for file in (alias, artifact["artifactId"], "../" + alias, "C:\\" + alias):
            denied = await client.get("/api/open/v1/report/download", params={"file": file}, headers=headers(BETA))
            assert denied.status_code == 404
            assert "storageRef" not in denied.text and run["runId"] not in denied.text
        assert reads == []
        # Download permission is independent of chat permission and current agent whitelist.
        allowed = await client.get("/api/open/v1/report/download", params={"file": alias}, headers=headers(ALPHA))
        assert allowed.status_code == 200 and allowed.content == raw
        assert "filename*=utf-8''" in allowed.headers["content-disposition"].lower()
        assert reads and set(reads) == {run["runId"]}


@pytest.mark.asyncio
async def test_rejected_gateway_audit_omits_unregistered_header_query_and_body_secrets(application):
    unregistered = "TEST_ONLY-opaque-never-registered-" + "z" * 32
    query_content = "TEST_ONLY-private-query-content"
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://testserver") as client:
        rejected = await client.post("/api/open/v1/agent/chat", headers=headers(unregistered),
            params={"credential": unregistered, "question": query_content},
            json={"agent": AGENT, "question": "TEST_ONLY-private-body-" + unregistered})
        assert rejected.status_code == 401
        audit = await client.get("/api/admin/open-logs", headers=headers(ADMIN))
        assert audit.status_code == 200
        assert unregistered not in audit.text and query_content not in audit.text
        assert "TEST_ONLY-private-body" not in audit.text
        entry = next(row for row in audit.json() if row.get("method") == "POST")
        assert entry["statusCode"] == 401 and entry["callerId"] is None
        assert {"createdAt", "path", "method", "capability", "statusCode", "durationMs"} <= set(entry)
        assert entry["path"] == "/api/open/v1/agent/chat"
        assert not {"headers", "query", "body", "requestBody", "responseBody"}.intersection(entry)
    assert application.state.store.list_runs() == []
