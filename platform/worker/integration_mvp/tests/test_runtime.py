"""TEST_ONLY boundary tests; no external model or business services are contacted."""
import json
from pathlib import Path

import httpx
import pytest

from integration_mvp.runtime import Engine, compare_runs, parse_business_question
from integration_mvp.store import Store, MVPError


QUESTION = "请执行审查。本次请求编号：TEST_ONLY-REQ-1；客户ID：TEST_ONLY-C1；申请ID：TEST_ONLY-A1；业务修订号：1。"
MODEL_URL = "http://127.0.0.1:19991"
BUSINESS_URL = "http://127.0.0.1:19992"


@pytest.fixture
def prepared(tmp_path):
    store = Store(tmp_path / "TEST_ONLY-runtime")
    model_credential = store.put_credential("TEST_ONLY-model-key", {
        "purpose": "model", "allowedTarget": MODEL_URL, "scope": "TEST_ONLY",
        "businessSystemId": "TEST_ONLY", "environment": "TEST_ONLY", "expiryKnown": False,
    }, "TEST_ONLY-model-secret-not-real")
    business_credential = store.put_credential("TEST_ONLY-business-key", {
        "purpose": "business", "allowedTarget": BUSINESS_URL, "scope": "TEST_ONLY-read",
        "businessSystemId": "TEST_ONLY", "environment": "TEST_ONLY", "expiryKnown": False,
    }, "TEST_ONLY-business-secret-not-real")
    store.put_asset("model", "TEST_ONLY-model", {"baseUrl": MODEL_URL + "/v1", "model": "TEST_ONLY-native-tools",
        "credentialRef": {"id":model_credential["id"]}, "protocol":"chat-completions", "testOnly":True})
    store.put_asset("connection", "TEST_ONLY-connection", {"baseUrl": BUSINESS_URL,
        "credentialRef": {"id": business_credential["id"]}, "businessSystemId":"TEST_ONLY", "environment":"TEST_ONLY"})
    store.put_asset("tool", "TEST_ONLY-tool", {"name":"lookup_application", "description":"TEST_ONLY fixed revision input",
        "connection":{"id":"TEST_ONLY-connection","version":"1"}, "method":"GET",
        "path":"/api/business/v1/applications/{applicationId}/input", "readOnly":True, "businessInput":True,
        "inputSchema":{"type":"object","properties":{"customerId":{"type":"string"},"applicationId":{"type":"string"},"revision":{"type":"integer"}},
                       "required":["customerId","applicationId","revision"],"additionalProperties":False},
        "identityMapping":{"customerId":"customerId","applicationId":"applicationId","revision":"revision"}})
    store.put_asset("agent", "TEST_ONLY-agent", {"model":{"id":"TEST_ONLY-model","version":"1"},
        "skills":[],"tools":[{"id":"TEST_ONLY-tool","version":"1"}],"limits":{"maxRounds":3}})
    for kind, aid in (("model","TEST_ONLY-model"),("connection","TEST_ONLY-connection"),
                      ("tool","TEST_ONLY-tool"),("agent","TEST_ONLY-agent")):
        store.set_asset_status(kind, aid, "1", "AVAILABLE")
    return store, Engine(store)


def response(url, body, status=200, headers=None):
    r = httpx.Response(status, json=body, headers=headers, request=httpx.Request("POST",url))
    return r, r.content


def provider_call(name="lookup_application", arguments=None, call_id="TEST_ONLY-call-1", reasoning=False):
    message = {"role":"assistant","content":None,"tool_calls":[{"id":call_id,"type":"function",
        "function":{"name":name,"arguments":json.dumps(arguments if arguments is not None else
            {"customerId":"TEST_ONLY-C1","applicationId":"TEST_ONLY-A1","revision":1})}}]}
    if reasoning:
        message["reasoning_summary"] = "TEST_ONLY provider-returned visible summary"
    return {"id":"TEST_ONLY-provider-1","model":"TEST_ONLY-native-tools","choices":[{"finish_reason":"tool_calls","message":message}],
            "usage":{"prompt_tokens":23,"completion_tokens":11,"total_tokens":34}}


def provider_final(text="TEST_ONLY complete"):
    return {"id":"TEST_ONLY-provider-2","model":"TEST_ONLY-native-tools","choices":[{"finish_reason":"stop",
        "message":{"role":"assistant","content":text}}]}


def new_run(store, engine, question=QUESTION):
    return store.create_run({"agent":"TEST_ONLY-agent","question":question}, engine.resolve_binding("TEST_ONLY-agent"), "TEST_ONLY-owner", mode="TEST_ONLY")


def test_request_business_version_is_current_explicit_only():
    assert parse_business_question(QUESTION)["revision"] == "1"
    assert parse_business_question("普通问答") == {}
    with pytest.raises(MVPError, match="修订号"):
        parse_business_question(QUESTION.replace("业务修订号：1", "业务修订号：latest"))
    with pytest.raises(MVPError, match="重复"):
        parse_business_question(QUESTION + "客户ID：OTHER；")


@pytest.mark.asyncio
async def test_native_tool_loop_records_exact_request_response_and_feedback(prepared):
    store, engine = prepared
    requests = []
    async def boundary(method,url,headers,**kwargs):
        requests.append((method,url,dict(headers),kwargs))
        if url.startswith(MODEL_URL):
            return response(url, provider_call(reasoning=True) if sum(u.startswith(MODEL_URL) for _,u,_,_ in requests) == 1 else provider_final())
        return response(url,{"customerId":"TEST_ONLY-C1","applicationId":"TEST_ONLY-A1","revision":1,"amount":125})
    engine._request = boundary
    run = new_run(store,engine)
    finished = await engine.execute(run["runId"])
    assert finished["status"] == "SUCCEEDED"
    assert finished["result"]["toolCalls"] == 1
    assert [url for _,url,_,_ in requests] == [MODEL_URL+"/v1/chat/completions", BUSINESS_URL+"/api/business/v1/applications/TEST_ONLY-A1/input", MODEL_URL+"/v1/chat/completions"]
    assert requests[1][3]["params"]["revision"] == 1
    assert requests[2][3]["payload"]["messages"][-1]["tool_call_id"] == "TEST_ONLY-call-1"
    events = store.events(run["runId"])
    model_ends = [e for e in events if e["stage"] == "model" and e["eventType"] == "SUCCEEDED"]
    assert model_ends[0]["data"]["output"]["reasoningStatus"] == "provider_visible"
    assert model_ends[1]["data"]["output"]["reasoningStatus"] == "provider_not_provided"
    assert model_ends[1]["data"]["output"]["usage"] is None
    serialized = json.dumps(events)
    assert "TEST_ONLY-model-secret-not-real" not in serialized
    assert "TEST_ONLY-business-secret-not-real" not in serialized
    assert any(e["eventType"] == "TOOL_RESULT_FEEDBACK" and e["callId"] == "TEST_ONLY-call-1" for e in events)


@pytest.mark.asyncio
@pytest.mark.parametrize("name,arguments,error", [
    ("unbound", {}, "TOOL_NOT_BOUND"),
    ("lookup_application", {"revision":"latest"}, "TOOL_ARGUMENT_INVALID"),
    ("lookup_application", {"customerId":"OTHER","applicationId":"TEST_ONLY-A1","revision":1}, "BUSINESS_REFERENCE_MISMATCH"),
])
async def test_rejected_tools_preserve_callid_and_do_not_execute(prepared,name,arguments,error):
    store,engine = prepared
    calls = []
    async def boundary(method,url,headers,**kwargs):
        assert url.startswith(MODEL_URL)
        calls.append(kwargs["payload"])
        return response(url,provider_call(name,arguments) if len(calls)==1 else provider_final("模型已完成（自述）"))
    engine._request=boundary
    run=new_run(store,engine)
    finished=await engine.execute(run["runId"])
    assert finished["status"] == "PARTIAL"
    feedback=json.loads(calls[-1]["messages"][-1]["content"])
    assert feedback["error"]["code"] == error
    assert calls[-1]["messages"][-1]["tool_call_id"] == "TEST_ONLY-call-1"


@pytest.mark.asyncio
async def test_revision_response_conflict_is_not_replaced_by_latest(prepared):
    store,engine=prepared
    calls=[]
    async def boundary(method,url,headers,**kwargs):
        calls.append(url)
        if url.startswith(MODEL_URL):
            return response(url,provider_call() if len(calls)==1 else provider_final())
        return response(url,{"customerId":"TEST_ONLY-C1","applicationId":"TEST_ONLY-A1","revision":2})
    engine._request=boundary
    run=new_run(store,engine)
    result=await engine.execute(run["runId"])
    assert result["status"] == "PARTIAL"
    assert sum(url.startswith(BUSINESS_URL) for url in calls)==1
    assert "BUSINESS_IDENTITY_MISMATCH" in json.dumps(store.events(run["runId"]))


@pytest.mark.asyncio
async def test_inflight_configuration_keeps_original_credential_version(prepared):
    store,engine=prepared
    run=new_run(store,engine)
    old_ref=run["binding"]["connections"]["TEST_ONLY-connection"]["config"]["credentialRef"]
    store.put_credential("TEST_ONLY-business-key",{"purpose":"business","allowedTarget":BUSINESS_URL,"scope":"TEST_ONLY-read",
        "businessSystemId":"TEST_ONLY","environment":"TEST_ONLY","expiryKnown":False},"TEST_ONLY-new-business-secret")
    assert old_ref["version"] == "1"
    new_binding=engine.resolve_binding("TEST_ONLY-agent")
    assert new_binding["connections"]["TEST_ONLY-connection"]["config"]["credentialRef"]["version"] == "2"
    received=[]
    async def boundary(method,url,headers,**kwargs):
        if url.startswith(MODEL_URL):
            return response(url,provider_call() if not received else provider_final())
        received.append(headers["Authorization"])
        return response(url,{"customerId":"TEST_ONLY-C1","applicationId":"TEST_ONLY-A1","revision":1})
    engine._request=boundary
    assert (await engine.execute(run["runId"]))["status"]=="SUCCEEDED"
    assert received == ["Bearer TEST_ONLY-business-secret-not-real"]


@pytest.mark.asyncio
async def test_isolated_replay_is_audited_and_never_issues_network(prepared):
    store,engine=prepared
    called=[]
    async def first_execution(method,url,headers,**kwargs):
        called.append(url)
        if url.startswith(MODEL_URL):
            return response(url,provider_call() if len(called)==1 else provider_final())
        return response(url,{"customerId":"TEST_ONLY-C1","applicationId":"TEST_ONLY-A1","revision":1})
    engine._request=first_execution
    original=new_run(store,engine)
    await engine.execute(original["runId"])
    async def no_external(*args,**kwargs):
        raise AssertionError("isolated replay contacted an external service")
    engine._request=no_external
    replay=await engine.replay(original["runId"],"TEST_ONLY-owner",mode="isolated")
    assert replay["runId"] != original["runId"]
    assert replay["taskId"] == original["taskId"]
    assert replay["status"] == "PARTIAL"
    assert replay["result"]["modelOutputSource"] == "captured_evidence"
    assert replay["result"]["finalModelTextRecomputed"] is False
    assert replay["result"]["executedCapabilities"][0]["status"] == "SUCCEEDED"
    assert store.get_run(original["runId"])["status"] == "SUCCEEDED"
    comparison=compare_runs(store,original["runId"],replay["runId"])
    assert comparison["rootCauseConfirmed"] is False


@pytest.mark.asyncio
async def test_redirect_does_not_follow_or_retry_with_credentials(prepared):
    store,engine=prepared
    called=[]
    async def boundary(method,url,headers,**kwargs):
        called.append(url)
        if url.startswith(MODEL_URL):
            return response(url,provider_call() if len(called)==1 else provider_final())
        return response(url,{},302,{"location":"http://127.0.0.1:19993/steal"})
    engine._request=boundary
    run=new_run(store,engine)
    result=await engine.execute(run["runId"])
    assert result["status"]=="PARTIAL"
    assert "HTTP_REDIRECT_REJECTED" in json.dumps(store.events(run["runId"]))
    assert all("19993" not in url for url in called)


@pytest.mark.asyncio
async def test_original_run_cannot_be_executed_twice(prepared):
    store,engine=prepared
    async def boundary(method,url,headers,**kwargs):
        return response(url,provider_final("TEST_ONLY no tool"))
    engine._request=boundary
    run=new_run(store,engine)
    await engine.execute(run["runId"])
    before=len(store.events(run["runId"]))
    with pytest.raises(MVPError) as exc:
        await engine.execute(run["runId"])
    assert exc.value.code=="RUN_NOT_NEW"
    assert len(store.events(run["runId"]))==before


@pytest.mark.asyncio
async def test_live_replay_cannot_bypass_later_disabled_dependency(prepared):
    store,engine=prepared
    original=new_run(store,engine)
    store.update_run(original["runId"],status="FAILED")
    store.set_asset_status("connection","TEST_ONLY-connection","1","DISABLED")
    with pytest.raises(MVPError) as exc:
        await engine.replay(original["runId"],"TEST_ONLY-owner",mode="live")
    assert exc.value.code == "DEPENDENCY_DISABLED"


@pytest.mark.asyncio
async def test_isolated_ontology_actually_recalculates_new_version_frozen_facts(prepared):
    store,engine=prepared
    original_config={"rules":[{"id":"R1"}],"implementations":{"R1":{"operator":"gte","field":"amount","value":10}}}
    store.put_asset("ontology","TEST_ONLY-rule",original_config)
    original=await engine.debug("ontology","TEST_ONLY-rule","1",{"facts":{"amount":12}},"TEST_ONLY-owner")
    assert original["result"]["rules"][0]["truth"] is True
    changed_config={"rules":[{"id":"R1"}],"implementations":{"R1":{"operator":"gte","field":"amount","value":20}}}
    store.put_asset("ontology","TEST_ONLY-rule",changed_config)
    rerun=await engine.replay(original["runId"],"TEST_ONLY-owner",mode="isolated",changes={"ontology":{"id":"TEST_ONLY-rule","version":"2"}})
    assert rerun["runId"] != original["runId"]
    assert rerun["result"]["rules"][0]["truth"] is False
    assert store.get_run(original["runId"])["result"]["rules"][0]["truth"] is True
    assert rerun["binding"]["ontologies"]["TEST_ONLY-rule"]["version"] == "2"


@pytest.mark.asyncio
async def test_trace_capture_failure_stops_external_effects_and_keeps_unknown(prepared):
    store,engine=prepared
    network=[]
    async def boundary(method,url,headers,**kwargs):
        network.append(url)
        if url.startswith(MODEL_URL):
            return response(url,provider_call())
        return response(url,{"customerId":"TEST_ONLY-C1","applicationId":"TEST_ONLY-A1","revision":1})
    engine._request=boundary
    event_impl=store.event
    failed=False
    def capture_failure(run_id,stage,event_type,data,**kwargs):
        nonlocal failed
        if event_type=="HTTP_RESPONSE" and not failed:
            failed=True
            raise MVPError("PERSISTENCE_FAILED","TEST_ONLY injected trace failure",500)
        return event_impl(run_id,stage,event_type,data,**kwargs)
    store.event=capture_failure
    run=new_run(store,engine)
    result=await engine.execute(run["runId"])
    assert result["status"]=="UNKNOWN"
    assert result["traceCompleteness"]=="INCOMPLETE"
    assert len(network)==2


@pytest.mark.asyncio
async def test_read_request_validated_before_any_business_call(prepared):
    store,engine=prepared
    bad_tool=store.get_asset("tool","TEST_ONLY-tool","1")
    bad_tool["config"]["path"]="/api/applications/{application_id}/input"
    run=new_run(store,engine)
    async def forbidden(*args,**kwargs):
        raise AssertionError("Invalid business mapping contacted network")
    engine._request=forbidden
    parent=store.start_span(run["runId"],"debug",{})
    with pytest.raises(MVPError) as exc:
        await engine._http_tool(run,bad_tool,{"customerId":"TEST_ONLY-C1","applicationId":"TEST_ONLY-A1","revision":1},parent,engine._limits(run))
    assert exc.value.code=="BUSINESS_REQUEST_MAPPING_REQUIRED"


@pytest.mark.asyncio
async def test_completion_asset_ids_are_mapped_to_actual_callable_function_names(prepared):
    store, engine = prepared
    config = dict(store.get_asset('agent', 'TEST_ONLY-agent')['config'])
    config['completionPolicy'] = {'requiredTools': ['TEST_ONLY-tool']}
    asset = store.put_asset('agent', 'TEST_ONLY-agent', config)
    store.set_asset_status('agent', asset['id'], asset['version'], 'AVAILABLE')
    model_requests = []

    async def boundary(method, url, headers, **kwargs):
        if url.startswith(MODEL_URL):
            model_requests.append(kwargs['payload'])
            return response(url, provider_call() if len(model_requests) == 1 else provider_final())
        return response(url, {'customerId': 'TEST_ONLY-C1', 'applicationId': 'TEST_ONLY-A1', 'revision': 1})

    engine._request = boundary
    run = new_run(store, engine)
    assert (await engine.execute(run['runId']))['status'] == 'SUCCEEDED'
    policy_message = next(message['content'] for message in model_requests[0]['messages']
                          if message['role'] == 'system' and '本次完成条件' in message['content'])
    assert '\n可调用能力映射：' in policy_message, 'The model cannot resolve an internal completion-policy ID to its callable function'
    mappings = json.loads(policy_message.split('\n可调用能力映射：', 1)[1])
    assert {'kind': 'tool', 'assetId': 'TEST_ONLY-tool', 'version': '1', 'functionName': 'lookup_application'} in mappings
    assert {item['functionName'] for item in mappings} == {tool['function']['name'] for tool in model_requests[0]['tools']}
