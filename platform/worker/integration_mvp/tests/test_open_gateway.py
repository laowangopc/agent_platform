"""TEST_ONLY gateway contract tests. Engine boundaries are local stubs only."""
import asyncio
import hashlib
import json
from pathlib import Path
from urllib.parse import unquote

import httpx
import pytest

from integration_mvp.app import create_app


ADMIN = "TEST_ONLY-gateway-admin-" + "a" * 40
TOKEN = "TEST_ONLY-gateway-caller-" + "b" * 40


@pytest.fixture
def app(tmp_path):
    value = create_app(tmp_path / "TEST_ONLY-gateway", ADMIN)
    store = value.state.store
    credential = store.put_credential("platform-key", {"purpose": "platform", "allowedTarget": "http://testserver"}, TOKEN)
    store.put_asset("caller", "TEST_ONLY-owner", {"status": "AVAILABLE", "agents": ["TEST_ONLY-agent"],
        "capabilities": ["agent:chat", "agent:chat/report"], "waitSeconds": 1,
        "credentialRef": {"id": credential["id"], "version": credential["version"]}})
    store.put_asset("agent", "TEST_ONLY-agent", {"status": "AVAILABLE"})
    yield value
    store.close()


def client(app, token=TOKEN):
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://testserver",
                             headers={"Authorization": "bearer " + token})


def fake_engine(app, monkeypatch, *, gate=None, report=False, failure=False):
    store, engine = app.state.store, app.state.engine
    calls = []
    monkeypatch.setattr(engine, "resolve_binding", lambda aid: {"agent": store.get_asset("agent", aid)})

    async def execute(rid):
        calls.append(rid)
        store.update_run(rid, status="RUNNING")
        if gate:
            await gate.wait()
        if failure:
            store.update_run(rid, status="FAILED", error={"code": "TEST_ONLY_ENGINE_FAILED", "message": "TEST_ONLY failure"})
            return store.get_run(rid)
        span = store.start_span(rid, "tool", {"name": "TEST_ONLY_report"}, call_id="TEST_ONLY-call")
        if report:
            path = Path(store.get_run(rid)["outputDir"]) / "银承报告_TEST_ONLY.html"
            path.write_text("<p>TEST_ONLY 合成报告</p>", encoding="utf-8")
            store.register_artifact(rid, span, path)
        store.finish_span(rid, span, "SUCCEEDED", output={"status": "SUCCEEDED"})
        question = store.get_run(rid)["request"]["question"]
        store.update_run(rid, status="SUCCEEDED", result={"answer": "TEST_ONLY回答：" + question})
        return store.get_run(rid)

    monkeypatch.setattr(engine, "execute", execute)
    return calls


async def drain(app):
    tasks = list(app.state.active)
    if tasks:
        await asyncio.gather(*tasks)


@pytest.mark.asyncio
async def test_standard_response_aliases_and_real_utf8_report_download(app, monkeypatch):
    calls = fake_engine(app, monkeypatch, report=True)
    async with client(app) as http:
        me = await http.get("/open/v1/me")
        assert me.status_code == 200 and me.json()["agents"] == ["TEST_ONLY-agent"]
        reply = await http.post("/api/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "合成报告"})
        assert reply.status_code == 200
        data = reply.json()
        assert {"question", "intent", "hops", "answer", "reportFiles", "drafts", "engine", "conversationId"} <= data.keys()
        assert data["question"] == "合成报告" and data["engine"] == "integration-mvp"
        assert data["drafts"] is None and data["hops"][0]["callId"] == "TEST_ONLY-call"
        item = data["reportFiles"][0]
        assert {"file", "kind", "contract", "sha256", "bytes", "url"} <= set(item)
        assert item["kind"] == "html" and item["contract"] is None
        assert "/" not in item["file"] and "银承" in item["file"]
        download = await http.get("/open/v1/report/download", params={"file": item["file"]})
        assert download.status_code == 200
        assert hashlib.sha256(download.content).hexdigest() == download.headers["x-content-sha256"]
        assert unquote(download.headers["content-disposition"].split("filename*=UTF-8''")[1]) == item["file"]
        fallback = await http.get("/api/reports/download", params={"runId": data["runId"], "file": item["file"]})
        assert fallback.status_code == 200 and fallback.content == download.content
        query = await http.get("/api/open/v1/agent/runs/" + data["runId"])
        assert query.status_code == 200 and query.json() == data
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_multi_turn_history_is_frozen_and_absent_conversation_starts_fresh(app, monkeypatch):
    fake_engine(app, monkeypatch)
    async with client(app) as http:
        first = (await http.post("/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "第一问"})).json()
        second = (await http.post("/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "第二问", "conversationId": first["conversationId"]})).json()
        req = app.state.store.get_run(second["runId"])["request"]
        assert req["history"] == [{"role": "user", "content": "第一问"}, {"role": "assistant", "content": first["answer"]}]
        fresh = (await http.post("/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "独立一问"})).json()
        assert fresh["conversationId"] != first["conversationId"]
        assert app.state.store.get_run(fresh["runId"])["request"]["history"] == []


@pytest.mark.asyncio
async def test_pending_busy_idempotence_query_and_background_completion(app, monkeypatch):
    store = app.state.store
    caller = store.get_asset("caller", "TEST_ONLY-owner")
    store.put_asset("caller", caller["id"], {**caller["config"], "waitSeconds": 0})
    gate = asyncio.Event()
    calls = fake_engine(app, monkeypatch, gate=gate)
    body = {"agent": "TEST_ONLY-agent", "question": "本次请求编号：TEST_ONLY-1；等待合成执行"}
    async with client(app) as http:
        first = await http.post("/api/open/v1/agent/chat", json=body)
        assert first.status_code == 202 and first.json()["pending"] is True
        cid, rid = first.json()["conversationId"], first.json()["runId"]
        same = await http.post("/api/open/v1/agent/chat", json=body)
        assert same.status_code == 202 and same.json()["runId"] == rid
        busy = await http.post("/api/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "下一问", "conversationId": cid})
        assert busy.status_code == 409 and busy.json()["code"] == "CONVERSATION_BUSY"
        assert len(store.list_runs()) == 1
        gate.set()
        await drain(app)
        finished = await http.get(first.json()["queryURL"])
        assert finished.status_code == 200 and finished.json()["answer"]
        history = store.conversation_history(cid, "TEST_ONLY-owner", "TEST_ONLY-agent")
        assert len(history) == 2
        assert (await http.get(first.json()["queryURL"])).status_code == 200
        assert len(store.conversation_history(cid, "TEST_ONLY-owner", "TEST_ONLY-agent")) == 2
        following = await http.post("/api/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "下一问", "conversationId": cid})
        assert following.status_code == 202
        assert store.get_run(following.json()["runId"])["request"]["history"] == history
        await drain(app)
    assert len(calls) == 2


@pytest.mark.asyncio
@pytest.mark.parametrize("body", [None, [], {}, {"agent": "", "question": "x"}, {"agent": "TEST_ONLY-agent", "question": " "},
    {"agent": "TEST_ONLY-agent", "question": "x", "conversationId": 1},
    {"agent": "TEST_ONLY-agent", "question": "x", "history": []}])
async def test_invalid_body_400_never_starts_execution(app, body):
    async with client(app) as http:
        result = await http.post("/api/open/v1/agent/chat", json=body)
        assert result.status_code == 400 and result.json()["code"] == "BAD_REQUEST"
        assert not app.state.store.list_runs()


@pytest.mark.asyncio
async def test_auth_open_agent_status_and_failure_codes_are_audited(app, monkeypatch):
    calls = fake_engine(app, monkeypatch, failure=True)
    async with client(app) as http:
        assert (await http.get("/api/open/v1/me", headers={"Authorization": "Bearer wrong"})).status_code == 401
        denied = await http.post("/api/open/v1/agent/chat", json={"agent": "other", "question": "TEST_ONLY"})
        assert denied.status_code == 403
        app.state.store.set_asset_status("agent", "TEST_ONLY-agent", "1", "DRAFT")
        assert (await http.post("/api/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "TEST_ONLY"})).status_code == 403
        app.state.store.set_asset_status("agent", "TEST_ONLY-agent", "1", "AVAILABLE")
        failed = await http.post("/api/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "TEST_ONLY failed"})
        assert failed.status_code == 503 and failed.json()["code"] == "ENGINE_UNAVAILABLE"
        assert not app.state.store.conversation_history(failed.json()["conversationId"], "TEST_ONLY-owner", "TEST_ONLY-agent")
        logs = await http.get("/api/admin/open-logs", headers={"Authorization": "Bearer " + ADMIN})
        assert logs.status_code == 200
        assert {401, 403, 503} <= {row["statusCode"] for row in logs.json()}
        assert TOKEN not in json.dumps(logs.json()) and "TEST_ONLY failed" not in json.dumps(logs.json())
        assert all({"createdAt", "callerId", "path", "method", "statusCode", "durationMs"} <= row.keys() for row in logs.json())
    assert len(calls) == 1


@pytest.mark.asyncio
async def test_report_only_caller_empty_agents_and_missing_file_contract(app):
    store = app.state.store
    caller = store.get_asset("caller", "TEST_ONLY-owner")
    async with client(app) as http:
        saved = await http.post("/api/admin/callers", headers={"Authorization": "Bearer " + ADMIN}, json={
            "id": caller["id"], "config": {**caller["config"], "agents": [], "capabilities": ["agent:chat/report"]}})
        assert saved.status_code == 200
        missing = await http.get("/api/open/v1/report/download")
        assert missing.status_code == 400 and missing.json()["code"] == "BAD_REQUEST"
        for name in ("../outside", "C:\\outside.html", "sub/file.html", "missing.html"):
            absent = await http.get("/api/open/v1/report/download", params={"file": name})
            assert absent.status_code == 404 and absent.json()["code"] == "NOT_FOUND"
        forbidden = await http.post("/api/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "TEST_ONLY"})
        assert forbidden.status_code == 403


@pytest.mark.asyncio
async def test_stream_actual_progress_complete_answer_done_and_failure_error(app, monkeypatch):
    fake_engine(app, monkeypatch)
    async with client(app) as http:
        reply = await http.post("/open/v1/agent/chat/stream", json={"agent": "TEST_ONLY-agent", "question": "TEST_ONLY stream"})
        assert reply.status_code == 200 and reply.headers["content-type"].startswith("text/event-stream")
        events = [chunk.splitlines()[0][7:] for chunk in reply.text.strip().split("\n\n")]
        assert "status" in events and "tool" in events and events[-2:] == ["answer", "done"]
        assert "delta" not in events
        answer = next(json.loads(chunk.splitlines()[1][6:]) for chunk in reply.text.strip().split("\n\n") if chunk.startswith("event: answer"))
        assert answer["engine"] == "integration-mvp" and answer["reportFiles"] is None
        fake_engine(app, monkeypatch, failure=True)
        failed = await http.post("/api/open/v1/agent/chat/stream", json={"agent": "TEST_ONLY-agent", "question": "TEST_ONLY fail stream"})
        assert "event: error" in failed.text and "event: answer" not in failed.text and "event: done" not in failed.text


@pytest.mark.asyncio
async def test_stream_consumer_disconnect_does_not_cancel_background_run(app, monkeypatch):
    gate = asyncio.Event()
    calls = fake_engine(app, monkeypatch, gate=gate)
    identity = {"id": "TEST_ONLY-owner", "agents": ["TEST_ONLY-agent"], "capabilities": ["agent:chat"]}
    run = await app.state.gateway.submit({"agent": "TEST_ONLY-agent", "question": "TEST_ONLY disconnect"}, identity)

    class Request:
        async def is_disconnected(self):
            return False

    generator = app.state.gateway.stream(Request(), run)
    assert (await anext(generator)).startswith("event: status")
    await generator.aclose()
    gate.set()
    await drain(app)
    assert calls == [run["runId"]]
    assert app.state.store.get_run(run["runId"])["status"] == "SUCCEEDED"
    assert len(app.state.store.conversation_history(run["request"]["conversationId"], "TEST_ONLY-owner", "TEST_ONLY-agent")) == 2


@pytest.mark.asyncio
async def test_unexpected_pre_execution_exception_returns_and_audits_503(app, monkeypatch):
    def unavailable(*args):
        raise RuntimeError("TEST_ONLY-private-internal-detail")

    monkeypatch.setattr(app.state.engine, "resolve_binding", unavailable)
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://testserver", headers={"Authorization": "Bearer " + TOKEN}) as http:
        reply = await http.post("/api/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "TEST_ONLY"})
        assert reply.status_code == 503 and reply.json()["code"] == "ENGINE_UNAVAILABLE"
        assert "TEST_ONLY-private-internal-detail" not in reply.text
        assert reply.headers["cache-control"] == "no-store"
        assert reply.headers["x-content-type-options"] == "nosniff"
        assert reply.headers["referrer-policy"] == "no-referrer"
        rows = app.state.store.list_open_audit()
        assert rows[0]["statusCode"] == 503 and rows[0]["callerId"] == "TEST_ONLY-owner"
        assert rows[0]["interrupted"] is True
        assert not app.state.store.list_runs()


@pytest.mark.asyncio
async def test_missing_registered_report_records_download_failure_and_restores_original(app, monkeypatch):
    calls = fake_engine(app, monkeypatch, report=True)
    store = app.state.store
    async with client(app) as http:
        reply = (await http.post("/api/open/v1/agent/chat", json={"agent": "TEST_ONLY-agent", "question": "TEST_ONLY missing report"})).json()
        artifact = store.artifact_records(reply["runId"])[0]
        path = Path(artifact["storageRef"])
        original = path.read_bytes()
        path.unlink()
        missing = await http.get("/api/open/v1/report/download", params={"file": reply["reportFiles"][0]["file"]})
        assert missing.status_code == 404 and missing.json()["code"] == "NOT_FOUND"
        events = store.events(reply["runId"])
        assert any(e["stage"] == "artifact" and e["eventType"] == "INTEGRITY_FAILED" for e in events)
        assert any(e["stage"] == "download" and e.get("status") == "FAILED" for e in events)
        path.write_bytes(original)
        restored = await http.get("/api/open/v1/report/download", params={"file": reply["reportFiles"][0]["file"]})
        assert restored.status_code == 200 and restored.content == original
    assert calls == [reply["runId"]]
    assert store.get_run(reply["runId"])["status"] == "SUCCEEDED"


@pytest.mark.asyncio
@pytest.mark.parametrize("submitted", [None, "TEST_ONLY-unknown-conversation", "foreign"])
async def test_normalized_conversation_retry_reuses_original_request_and_rejects_unrelated_conversation(app, monkeypatch, submitted):
    calls = fake_engine(app, monkeypatch)
    store = app.state.store
    if submitted == "foreign":
        submitted = store.get_or_create_conversation("TEST_ONLY-other-owner", "TEST_ONLY-agent")["conversationId"]
    body = {"agent": "TEST_ONLY-agent", "question": "本次请求编号：TEST_ONLY-normalized-retry；合成问题"}
    if submitted is not None:
        body["conversationId"] = submitted
    async with client(app) as http:
        first = await http.post("/api/open/v1/agent/chat", json=body)
        assert first.status_code == 200
        original = first.json()
        assert original["conversationId"] != submitted
        for retry in (body, {**body, "conversationId": original["conversationId"]}):
            same = await http.post("/api/open/v1/agent/chat", json=retry)
            assert same.status_code == 200 and same.json()["runId"] == original["runId"]
        unrelated = store.get_or_create_conversation("TEST_ONLY-owner", "TEST_ONLY-agent")["conversationId"]
        conflict = await http.post("/api/open/v1/agent/chat", json={**body, "conversationId": unrelated})
        assert conflict.status_code == 409 and conflict.json()["code"] == "REQUEST_ID_CONFLICT"
    assert calls == [original["runId"]] and len(store.list_runs()) == 1
    assert store.get_run(original["runId"])["request"]["submittedConversationId"] == submitted
