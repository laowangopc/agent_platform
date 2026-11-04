"""TEST_ONLY protocol contracts. Written for the later centralized test phase.

The execution boundary is local and deterministic; no model/business server is used.
"""
import asyncio
import json

import httpx
import pytest
import pytest_asyncio

from integration_mvp.app import create_app
from integration_mvp.protocols import MCP_VERSION, MAX_TEXT_BYTES


ADMIN = "TEST_ONLY-protocol-admin-" + "a" * 40
ALPHA = "TEST_ONLY-protocol-alpha-" + "b" * 40
BETA = "TEST_ONLY-protocol-beta-" + "c" * 40
AGENT = "TEST_ONLY-agent"
MCP = "/api/open/v1/mcp/agent"
A2A = "/a2a/" + AGENT


def auth(secret=ALPHA):
    return {"Authorization": "Bearer " + secret}


def mcp_headers(session=None, secret=ALPHA):
    value = {**auth(secret), "Accept": "application/json, text/event-stream", "MCP-Protocol-Version": MCP_VERSION}
    if session: value["Mcp-Session-Id"] = session
    return value


def rpc(method, params=None, request_id=1):
    return {"jsonrpc": "2.0", "id": request_id, "method": method, "params": params or {}}


def send(task, text="TEST_ONLY question", session=None):
    value = {"id": task, "message": {"role": "user", "parts": [{"type": "text", "text": text}]}}
    if session: value["sessionId"] = session
    return value


@pytest_asyncio.fixture
async def harness(tmp_path, monkeypatch):
    app = create_app(tmp_path / "r", ADMIN)
    store, engine = app.state.store, app.state.engine
    assert hasattr(app.state, "protocols"), "The app must install the standalone protocol adapters"
    store.put_asset("agent", AGENT, {"status": "AVAILABLE", "name": "TEST_ONLY agent"})
    for name, secret in (("TEST_ONLY-alpha", ALPHA), ("TEST_ONLY-beta", BETA)):
        key = store.put_credential(name + "-key", {"purpose": "platform", "allowedTarget": "http://testserver"}, secret)
        store.put_asset("caller", name, {"status": "AVAILABLE", "agents": [AGENT],
            "capabilities": ["agent:chat", "agent:chat/report"], "waitSeconds": 0,
            "credentialRef": {"id": key["id"], "version": key["version"]}})
    executions, started, release, cleaned = [], asyncio.Event(), asyncio.Event(), asyncio.Event()
    monkeypatch.setattr(engine, "resolve_binding", lambda *args: {})

    async def execute(run_id):
        run = store.get_run(run_id)
        executions.append(run)
        store.update_run(run_id, status="RUNNING")
        try:
            if run["request"]["question"] == "TEST_ONLY hold":
                started.set()
                await release.wait()
            store.update_run(run_id, status="SUCCEEDED", result={"answer": "TEST_ONLY answer: " + run["request"]["question"]})
            return store.get_run(run_id)
        finally:
            cleaned.set()

    monkeypatch.setattr(engine, "execute", execute)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver") as client:
        yield app, client, executions, started, release, cleaned
    release.set()
    tasks = list(app.state.active)
    for task in tasks: task.cancel()
    if tasks: await asyncio.gather(*tasks, return_exceptions=True)
    store.close()


async def drain(app):
    if app.state.active:
        await asyncio.gather(*list(app.state.active))


async def initialize(client, secret=ALPHA):
    response = await client.post(MCP, headers=mcp_headers(secret=secret), json=rpc("initialize", {
        "protocolVersion": MCP_VERSION, "capabilities": {}, "clientInfo": {"name": "TEST_ONLY", "version": "1"}}))
    assert response.status_code == 200 and response.json()["result"]["protocolVersion"] == MCP_VERSION
    session = response.headers["mcp-session-id"]
    ready = await client.post(MCP, headers=mcp_headers(session, secret), json={"jsonrpc": "2.0", "method": "notifications/initialized"})
    assert ready.status_code == 202 and ready.content == b""
    return session


@pytest.mark.asyncio
async def test_mcp_initialized_discovery_native_result_and_request_retries_do_not_duplicate(harness):
    app, client, executions, *_ = harness
    session = await initialize(client)
    listed = await client.post(MCP, headers=mcp_headers(session), json=rpc("tools/list", request_id=2))
    tool = listed.json()["result"]["tools"][0]
    assert tool["name"] == "ask_" + AGENT
    assert tool["inputSchema"]["additionalProperties"] is False
    call = rpc("tools/call", {"name": tool["name"], "arguments": {"question": "TEST_ONLY mcp"}}, 3)
    first = await client.post(MCP, headers=mcp_headers(session), json=call)
    assert first.status_code == 200
    pending = first.json()["result"]["structuredContent"]
    assert pending["status"] in {"CREATED", "RUNNING", "SUCCEEDED"}
    await drain(app)
    again = await client.post(MCP, headers=mcp_headers(session), json=call)
    result = again.json()["result"]
    assert result["structuredContent"]["runId"] == pending["runId"]
    assert result["structuredContent"]["answer"] == "TEST_ONLY answer: TEST_ONLY mcp"
    assert result["isError"] is False and len(executions) == 1
    changed = await client.post(MCP, headers=mcp_headers(session), json=rpc("tools/call", {
        "name": tool["name"], "arguments": {"question": "TEST_ONLY different"}}, 3))
    assert changed.json()["error"]["code"] == -32602 and len(executions) == 1


@pytest.mark.asyncio
async def test_mcp_session_owner_origin_version_and_explicit_termination(harness):
    _, client, executions, *_ = harness
    session = await initialize(client)
    foreign = await client.post(MCP, headers=mcp_headers(session, BETA), json=rpc("tools/list"))
    assert foreign.status_code == 404
    bad_version = await client.post(MCP, headers={**mcp_headers(session), "MCP-Protocol-Version": "2026-07-28"}, json=rpc("ping"))
    assert bad_version.status_code == 400
    origin = await client.get(MCP, headers={**mcp_headers(session), "Origin": "http://TEST-ONLY-foreign.invalid"})
    assert origin.status_code == 403
    get = await client.get(MCP, headers=mcp_headers(session))
    assert get.status_code == 405 and "POST" in get.headers["allow"]
    assert (await client.delete(MCP, headers=mcp_headers(session))).status_code == 204
    deleted = await client.post(MCP, headers=mcp_headers(session), json=rpc("tools/list"))
    assert deleted.status_code == 404 and executions == []


@pytest.mark.asyncio
@pytest.mark.parametrize("payload,code", [
    ([rpc("ping")], -32600),
    ({"jsonrpc": "2.0", "id": True, "method": "ping"}, -32600),
    ({"jsonrpc": "2.0", "id": 7, "method": "ping", "params": []}, -32602),
    (rpc("tools/call", {"name": "https://TEST-ONLY.invalid/tool", "arguments": {"question": "x"}}), -32602),
    (rpc("tools/call", {"name": "ask_" + AGENT, "arguments": {"question": "x", "url": "http://TEST-ONLY.invalid"}}), -32602),
    (rpc("tools/call", {"name": "ask_" + AGENT, "arguments": {"question": "x" * (MAX_TEXT_BYTES + 1)}}), -32602),
])
async def test_mcp_invalid_input_never_admits_a_run(harness, payload, code):
    app, client, executions, *_ = harness
    session = await initialize(client)
    response = await client.post(MCP, headers=mcp_headers(session), json=payload)
    assert response.json()["error"]["code"] == code
    if isinstance(payload, dict) and payload.get("id") == 7:
        assert response.json()["id"] == 7
    assert executions == [] and app.state.store.list_runs() == []


@pytest.mark.asyncio
async def test_a2a_legacy_card_persistent_task_id_ownership_and_multiturn_session(harness):
    app, client, executions, *_ = harness
    card = await client.get(A2A + "/.well-known/agent.json", headers=auth())
    assert card.status_code == 200
    assert "0.1.0" in card.json()["version"] and card.json()["capabilities"]["streaming"]
    assert card.json()["capabilities"]["pushNotifications"] is False
    first_params = send("TEST_ONLY-task-1", "TEST_ONLY private alpha turn")
    first = await client.post(A2A, headers=auth(), json=rpc("tasks/send", first_params, "q1"))
    first_task = first.json()["result"]
    await drain(app)
    retried = await client.post(A2A, headers=auth(), json=rpc("tasks/send", first_params, "retry"))
    assert retried.json()["result"]["metadata"]["runId"] == first_task["metadata"]["runId"]
    assert len(executions) == 1
    foreign = await client.post(A2A, headers=auth(BETA), json=rpc("tasks/get", {"id": "TEST_ONLY-task-1"}))
    assert foreign.json()["error"]["code"] == -32001 and "private alpha" not in foreign.text
    second = await client.post(A2A, headers=auth(), json=rpc("tasks/send", send("TEST_ONLY-task-2", "TEST_ONLY next", first_task["sessionId"])))
    assert "result" in second.json()
    await drain(app)
    assert len(executions) == 2
    assert executions[1]["request"]["history"] == [
        {"role": "user", "content": "TEST_ONLY private alpha turn"},
        {"role": "assistant", "content": "TEST_ONLY answer: TEST_ONLY private alpha turn"},
    ]
    changed = await client.post(A2A, headers=auth(), json=rpc("tasks/send", send("TEST_ONLY-task-1", "TEST_ONLY changed")))
    assert changed.json()["error"]["code"] == -32009 and len(executions) == 2


@pytest.mark.asyncio
async def test_a2a_real_background_cancel_waits_for_cleanup_and_sse_reconnect_does_not_execute(harness):
    app, client, executions, started, _, cleaned = harness
    stream = asyncio.create_task(client.post(A2A, headers=auth(), json=rpc("tasks/sendSubscribe", send("TEST_ONLY-cancel", "TEST_ONLY hold"), 41)))
    await asyncio.wait_for(started.wait(), 2)
    canceled = await client.post(A2A, headers=auth(), json=rpc("tasks/cancel", {"id": "TEST_ONLY-cancel"}, 42))
    assert cleaned.is_set() and canceled.json()["result"]["status"]["state"] == "canceled"
    finished_stream = await asyncio.wait_for(stream, 2)
    frames = [json.loads(line[6:]) for line in finished_stream.text.splitlines() if line.startswith("data: ")]
    assert frames[-1]["id"] == 41
    assert frames[-1]["result"]["final"] is True and frames[-1]["result"]["status"]["state"] == "canceled"
    resumed = await client.post(A2A, headers=auth(), json=rpc("tasks/resubscribe", {"id": "TEST_ONLY-cancel"}, 43))
    assert resumed.status_code == 200 and '"final": true' in resumed.text
    assert len(executions) == 1
    terminal_cancel = await client.post(A2A, headers=auth(), json=rpc("tasks/cancel", {"id": "TEST_ONLY-cancel"}))
    assert terminal_cancel.json()["error"]["code"] == -32002


@pytest.mark.asyncio
async def test_a2a_file_urls_push_and_modern_methods_are_rejected_before_execution(harness):
    app, client, executions, *_ = harness
    bad_file = {"id": "TEST_ONLY-file", "message": {"role": "user", "parts": [
        {"type": "file", "file": {"uri": "http://TEST-ONLY.invalid/private"}}]}}
    file_response = await client.post(A2A, headers=auth(), json=rpc("tasks/send", bad_file))
    assert file_response.json()["error"]["code"] == -32005
    push = await client.post(A2A, headers=auth(), json=rpc("tasks/send", {**send("TEST_ONLY-push"), "pushNotification": {"url": "http://TEST-ONLY.invalid/hook"}}))
    assert push.json()["error"]["code"] == -32003
    modern = await client.post(A2A, headers=auth(), json=rpc("message/send", {}))
    assert modern.json()["error"]["code"] == -32601
    assert executions == [] and app.state.store.list_runs() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("request_id", [None, 2.5])
async def test_legacy_a2a_jsonrpc_id_is_preserved_even_on_task_not_found(harness, request_id):
    _, client, executions, *_ = harness
    response = await client.post(A2A, headers=auth(), json=rpc("tasks/get", {"id": "TEST_ONLY-unknown"}, request_id))
    assert response.json()["id"] == request_id
    assert response.json()["error"]["code"] == -32001 and executions == []


@pytest.mark.asyncio
async def test_a2a_failed_link_recovers_immutable_protocol_ref_without_resubmission(harness, monkeypatch):
    app, client, executions, *_ = harness
    store = app.state.store
    original = store.protocol_put
    failed = False

    def interrupted(namespace, key, owner, data):
        nonlocal failed
        if namespace == "a2a_task" and data.get("kind") == "task" and data.get("runId") and not failed:
            failed = True
            raise OSError("TEST_ONLY failed protocol link persistence")
        return original(namespace, key, owner, data)

    monkeypatch.setattr(store, "protocol_put", interrupted)
    params = send("TEST_ONLY-link-recovery", "TEST_ONLY immutable submitted request")
    first = await client.post(A2A, headers=auth(), json=rpc("tasks/send", params))
    assert first.status_code == 503
    await drain(app)
    retried = await client.post(A2A, headers=auth(), json=rpc("tasks/send", params))
    assert retried.status_code == 200 and retried.json()["result"]["status"]["state"] == "completed"
    assert len(executions) == 1 and len(store.list_runs()) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize("protocol", ["mcp", "a2a"])
async def test_busy_admission_can_retry_after_previous_turn_without_an_orphan_claim(harness, protocol):
    app, client, executions, started, release, _ = harness
    if protocol == "mcp":
        session = await initialize(client)
        hold = await client.post(MCP, headers=mcp_headers(session), json=rpc("tools/call", {
            "name": "ask_" + AGENT, "arguments": {"question": "TEST_ONLY hold"}}, 11))
        conversation = hold.json()["result"]["structuredContent"]["conversationId"]
        retry = rpc("tools/call", {"name": "ask_" + AGENT,
            "arguments": {"question": "TEST_ONLY after hold", "conversation_id": conversation}}, 12)
        path, request_headers = MCP, mcp_headers(session)
    else:
        hold = await client.post(A2A, headers=auth(), json=rpc("tasks/send", send("TEST_ONLY-hold", "TEST_ONLY hold")))
        session = hold.json()["result"]["sessionId"]
        retry = rpc("tasks/send", send("TEST_ONLY-after", "TEST_ONLY after hold", session), 12)
        path, request_headers = A2A, auth()
    await asyncio.wait_for(started.wait(), 2)
    rejected = await client.post(path, headers=request_headers, json=retry)
    assert rejected.json()["error"]["code"] == -32009
    assert len(app.state.store.list_runs()) == 1
    release.set()
    await drain(app)
    retried = await client.post(path, headers=request_headers, json=retry)
    assert "result" in retried.json()
    await drain(app)
    assert len(executions) == 2 and len(app.state.store.list_runs()) == 2
