"""TEST_ONLY: every outbound address check uses MockTransport, never a real service."""
import httpx
import pytest

from integration_mvp import app as app_module
from integration_mvp.app import create_app
from integration_mvp.connection_checks import check_connection, MAX_RESPONSE_BYTES
from integration_mvp.store import Store, MVPError

ADMIN = "TEST_ONLY-connection-check-" + "a" * 40


@pytest.fixture
def store(tmp_path):
    value = Store(tmp_path / "TEST_ONLY-connection-check")
    yield value
    value.close()


def saved(store, target="https://TEST-ONLY.invalid/service"):
    return store.put_asset("connection", "TEST_ONLY-business", {
        "baseUrl": target, "credentialRef": {"id": "TEST_ONLY-not-resolved", "version": "1"},
        "businessSystemId": "TEST_ONLY", "environment": "TEST_ONLY"})


@pytest.mark.asyncio
@pytest.mark.parametrize("status", [200, 401, 403, 404, 405, 500])
async def test_service_response_is_not_auth_or_business_acceptance(store, monkeypatch, status):
    asset = saved(store)
    seen = []
    def boundary(request):
        seen.append(request)
        assert request.method == "HEAD"
        assert "authorization" not in request.headers and "cookie" not in request.headers
        assert not request.content
        return httpx.Response(status)
    def no_secret(*args, **kwargs):
        pytest.fail("Reachability check must not resolve any credential")
    monkeypatch.setattr(store, "resolve_credential", no_secret)
    result = await check_connection(store, {"id": asset["id"], "version": asset["version"]},
                                    transport=httpx.MockTransport(boundary))
    assert result["reachability"] == "RESPONDED" and result["reachable"] is True
    assert result["httpStatus"] == status and result["credentialsSent"] is False
    assert result["authentication"] == result["businessAccess"] == "NOT_CHECKED"
    assert len(seen) == 1
    record = store.get_run(result["runId"])
    assert record["businessConclusion"]["confirmed"] is False
    assert record["binding"]["connections"][asset["id"]]["version"] == asset["version"]
    assert store.events(result["runId"])[0]["seq"] == 1


@pytest.mark.asyncio
async def test_redirect_never_follows_another_origin(store):
    asset = saved(store)
    seen = []
    def boundary(request):
        seen.append(str(request.url))
        return httpx.Response(302, headers={"Location": "https://TEST-ONLY-other.invalid/forbidden"})
    result = await check_connection(store, {"id": asset["id"], "version": "1"}, transport=httpx.MockTransport(boundary))
    assert len(seen) == 1 and "other.invalid" not in seen[0]
    assert result["reachability"] == "RESPONDED" and result["redirectBlocked"] is True
    assert "forbidden" not in str(result)


@pytest.mark.asyncio
@pytest.mark.parametrize("extra", [{"url": "http://TEST-ONLY-other.invalid"}, {"headers": {"Authorization": "x"}}, {"timeout": 100}])
async def test_body_cannot_override_saved_target_headers_or_limits(store, extra):
    asset = saved(store)
    with pytest.raises(MVPError) as exc:
        await check_connection(store, {"id": asset["id"], "version": "1", **extra})
    assert exc.value.code == "CONNECTION_VERSION_REQUIRED"
    assert store.list_runs() == []


@pytest.mark.asyncio
@pytest.mark.parametrize("target", ["ftp://TEST-ONLY.invalid", "https://TEST-ONLY.invalid?revision=1",
                                    "https://TEST-ONLY.invalid#fragment", "https://user:pass@TEST-ONLY.invalid"])
async def test_target_rules_reject_before_outbound_request(store, target):
    asset = saved(store, target)
    with pytest.raises(MVPError):
        await check_connection(store, {"id": asset["id"], "version": "1"})
    assert store.list_runs() == []


@pytest.mark.asyncio
async def test_timeout_is_persisted_without_retry(store):
    asset = saved(store)
    seen = []
    def boundary(request):
        seen.append(request)
        raise httpx.ReadTimeout("TEST_ONLY injected timeout", request=request)
    result = await check_connection(store, {"id": asset["id"], "version": "1"}, transport=httpx.MockTransport(boundary))
    assert result["reachability"] == "TIMED_OUT" and result["reachable"] is False
    assert len(seen) == 1 and store.get_run(result["runId"])["status"] == "FAILED"


@pytest.mark.asyncio
async def test_response_limit_has_no_business_success_claim(store):
    asset = saved(store)
    def boundary(request):
        return httpx.Response(200, content=b"x" * (MAX_RESPONSE_BYTES + 2048))
    result = await check_connection(store, {"id": asset["id"], "version": "1"}, transport=httpx.MockTransport(boundary))
    assert result["reachability"] == "RESPONSE_LIMIT"
    assert result["businessAccess"] == "NOT_CHECKED"
    assert store.get_run(result["runId"])["status"] == "PARTIAL"


@pytest.mark.asyncio
async def test_check_uses_explicit_saved_version_not_latest(store):
    first = saved(store, "https://TEST-ONLY-first.invalid/base")
    saved(store, "https://TEST-ONLY-latest.invalid/base")
    seen = []
    def boundary(request):
        seen.append(str(request.url))
        return httpx.Response(405)
    result = await check_connection(store, {"id": first["id"], "version": "1"}, transport=httpx.MockTransport(boundary))
    assert seen == ["https://test-only-first.invalid/base"]
    assert result["connection"]["version"] == "1"


@pytest.mark.asyncio
async def test_route_requires_admin_and_existing_same_origin_policy(tmp_path, monkeypatch):
    application = create_app(tmp_path / "TEST_ONLY-route", ADMIN)
    called = []
    async def probe(store, reference):
        called.append(reference)
        return {"reachability": "RESPONDED", "credentialsSent": False,
                "authentication": "NOT_CHECKED", "businessAccess": "NOT_CHECKED"}
    monkeypatch.setattr(app_module, "check_connection", probe)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://testserver") as client:
            body = {"id": "TEST_ONLY-business", "version": "1"}
            assert (await client.post("/api/admin/connections/check", json=body)).status_code == 401
            forbidden = await client.post("/api/admin/connections/check", json=body,
                headers={"Authorization": "Bearer " + ADMIN, "Origin": "http://untrusted.invalid"})
            assert forbidden.status_code == 403 and not called
            okay = await client.post("/api/admin/connections/check", json=body, headers={"Authorization": "Bearer " + ADMIN})
            assert okay.status_code == 200 and called == [body]
            assert okay.json()["businessAccess"] == "NOT_CHECKED"
    finally:
        application.state.store.close()


@pytest.mark.asyncio
async def test_start_recording_failure_prevents_network_request(store, monkeypatch):
    asset = saved(store)
    seen = []
    def boundary(request):
        seen.append(request)
        return httpx.Response(200)
    def cannot_record(*args, **kwargs):
        raise MVPError("PERSISTENCE_FAILED", "TEST_ONLY injected start record failure", 500)
    monkeypatch.setattr(store, "start_span", cannot_record)
    with pytest.raises(MVPError) as exc:
        await check_connection(store, {"id": asset["id"], "version": "1"}, transport=httpx.MockTransport(boundary))
    assert exc.value.code == "PERSISTENCE_FAILED" and not seen
    record = store.list_runs()[0]
    assert record["status"] == "UNKNOWN" and record["traceCompleteness"] == "INCOMPLETE"


@pytest.mark.asyncio
async def test_final_recording_failure_preserves_observation_and_marks_gap(store, monkeypatch):
    asset = saved(store)
    original_update = store.update_run
    failed = False
    def write_once_failed(run_id, **fields):
        nonlocal failed
        if fields.get("status") == "SUCCEEDED" and not failed:
            failed = True
            raise MVPError("PERSISTENCE_FAILED", "TEST_ONLY injected final record failure", 500)
        return original_update(run_id, **fields)
    monkeypatch.setattr(store, "update_run", write_once_failed)
    with pytest.raises(MVPError) as exc:
        await check_connection(store, {"id": asset["id"], "version": "1"},
                               transport=httpx.MockTransport(lambda request: httpx.Response(200)))
    assert exc.value.code == "PERSISTENCE_FAILED"
    record = store.list_runs()[0]
    assert record["status"] == "UNKNOWN" and record["traceCompleteness"] == "INCOMPLETE"
    assert any(event["eventType"] == "SUCCEEDED" and event["stage"] == "connection-check"
               for event in store.events(record["runId"]))


@pytest.mark.asyncio
async def test_connection_check_replay_rejected_before_engine_and_no_fake_run(tmp_path, monkeypatch):
    application = create_app(tmp_path / "TEST_ONLY-replay", ADMIN)
    store = application.state.store
    run = store.create_run({"debugKind": "connection", "debugAsset": {"id": "TEST_ONLY-business", "version": "1"}},
                           {"connections": {}}, "administrator", mode="debug")
    store.update_run(run["runId"], status="SUCCEEDED")
    before = store.list_runs()
    called = []
    async def never_replay(*args, **kwargs):
        called.append(args)
        pytest.fail("Connection HEAD records must not be dispatched through model/ontology replay")
    monkeypatch.setattr(application.state.engine, "replay", never_replay)
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=application), base_url="http://testserver",
                                     headers={"Authorization": "Bearer " + ADMIN}) as client:
            for mode in ("isolated", "live"):
                response = await client.post("/api/admin/runs/" + run["runId"] + "/replay", json={"mode": mode})
                assert response.status_code == 409
                assert response.json()["code"] == "CONNECTION_CHECK_REPLAY_UNSUPPORTED"
                assert "再次检查地址" in response.json()["message"]
        assert not called and store.list_runs() == before
    finally:
        store.close()
