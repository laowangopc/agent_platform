"""In-process protocol fixtures only: no provider account, credentials or network calls."""
import json

import httpx
import pytest

from uap_worker import model_gateway as gateway
from uap_worker.common import WorkerError, digest, redact
from uap_worker.execution import AGENT_STEP_SCHEMA, NARRATIVE_SCHEMA, narrate


SYNTHETIC_KEY = "synthetic-gateway-key-not-a-real-account"
STEP = {"action": "finish", "skillId": "", "arguments": {}, "reason": "Evidence is sufficient"}


@pytest.fixture
def gateway_config(monkeypatch):
    for key in ("UAP_MODEL_RESPONSE_FORMAT", "UAP_MODEL_THINKING", "UAP_MODEL_MAX_OUTPUT_TOKENS"):
        monkeypatch.delenv(key, raising=False)
    for key, value in {
        "UAP_MODEL_BASE_URL": "https://gateway.synthetic.invalid/v1",
        "UAP_MODEL_NAME": "synthetic-model", "UAP_MODEL_API_KEY": SYNTHETIC_KEY,
        "UAP_MODEL_PROVIDER": "synthetic-provider", "UAP_MODEL_VERSION": "synthetic-declared-version",
        "UAP_MODEL_ROUTE_ID": "synthetic-route",
    }.items():
        monkeypatch.setenv(key, value)


@pytest.fixture
def transport(monkeypatch):
    original_client = httpx.AsyncClient
    requests, options = [], []

    def install(payload=None, status=200, exception=None):
        if payload is None:
            payload = {
                "id": "synthetic-response", "model": "synthetic-observed-model",
                "system_fingerprint": "synthetic-fingerprint",
                "choices": [{"finish_reason": "stop", "message": {
                    "content": json.dumps(STEP), "reasoning_content": "PRIVATE SYNTHETIC REASONING NOT ARCHIVED"}}],
                "usage": {"total_tokens": 31},
            }

        def handle(request):
            requests.append(request)
            if exception:
                raise exception
            return httpx.Response(status, json=payload)

        def client(**kwargs):
            options.append(kwargs)
            return original_client(transport=httpx.MockTransport(handle), **kwargs)

        monkeypatch.setattr(gateway.httpx, "AsyncClient", client)
        return requests, options

    return install


async def invoke():
    return await gateway.model_json("agent_step", AGENT_STEP_SCHEMA, "Choose a permitted Skill.", {"task": "Explain evidence"})


async def test_default_openai_schema_contract_and_observed_route(gateway_config, transport):
    requests, options = transport()
    value, route = await invoke()
    payload = json.loads(requests[0].content)
    assert value == STEP and len(requests) == 1
    assert str(requests[0].url) == "https://gateway.synthetic.invalid/v1/chat/completions"
    assert requests[0].headers["Authorization"] == "Bearer " + SYNTHETIC_KEY
    assert payload["response_format"] == {"type": "json_schema", "json_schema": {
        "name": "agent_step", "strict": True, "schema": AGENT_STEP_SCHEMA}}
    assert "thinking" not in payload
    assert options == [{"timeout": 60, "follow_redirects": False, "trust_env": False}]
    assert route["responseFormat"] == "json_schema" and route["thinkingMode"] == "default"
    assert route["maxOutputTokens"] == 2048 and redact(route)["maxOutputTokens"] == 2048
    assert route["providerResponseModel"] == "synthetic-observed-model"
    assert route["providerSystemFingerprint"] == "synthetic-fingerprint"
    assert route["budgetTokens"] == 31 and route["budgetAccounting"] == "provider-reported-total"
    assert route["modelVersion"] == "synthetic-declared-version"
    assert route["modelVersionSource"] == "configuration-declaration" and route["modelVersionPinnedByProvider"] is False
    assert route["configurationDigest"] == digest(gateway.configuration())
    assert "reasoning_content" not in json.dumps(route) and SYNTHETIC_KEY not in json.dumps(route)


async def test_character_estimate_is_used_only_when_provider_omits_token_usage(gateway_config, transport):
    payload = {"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(STEP)}}]}
    transport(payload)
    _, route = await invoke()
    assert route["budgetTokens"] > 31
    assert route["budgetAccounting"] == "conservative-character-upper-bound"


def test_request_budget_reserves_the_complete_serialized_json_mode_schema(gateway_config, monkeypatch):
    monkeypatch.setenv("UAP_MODEL_RESPONSE_FORMAT", "json_object")
    schema = {"type": "object", "properties": {"answer": {"type": "string"}}, "required": ["answer"]}
    instructions = "Return the constrained answer."
    data = {"facts": ["固定快照" * 120]}
    config = gateway.configuration()
    prompt = gateway.estimated_input_tokens(config, "test", schema, instructions, data)
    reserved, output_limit = gateway.allocate_request_budget("test", schema, instructions, data, prompt + 777)
    assert reserved == prompt + 777 and output_limit == 777
    with pytest.raises(WorkerError) as failure:
        gateway.allocate_request_budget("test", schema, instructions, data, prompt + 127)
    assert failure.value.code == "AGENT_TOKEN_BUDGET"


async def test_json_object_injects_complete_schema_and_disables_thinking(gateway_config, transport, monkeypatch):
    monkeypatch.setenv("UAP_MODEL_BASE_URL", "https://api.deepseek.com")
    monkeypatch.setenv("UAP_MODEL_RESPONSE_FORMAT", "json_object")
    monkeypatch.setenv("UAP_MODEL_THINKING", "disabled")
    requests, _ = transport()
    value, route = await invoke()
    payload = json.loads(requests[0].content)
    assert value == STEP and payload["response_format"] == {"type": "json_object"}
    assert payload["thinking"] == {"type": "disabled"}
    system = payload["messages"][0]["content"]
    assert "json object" in system and json.loads(system.split("\nJSON Schema:\n", 1)[1]) == AGENT_STEP_SCHEMA
    assert json.loads(payload["messages"][1]["content"]) == {"task": "Explain evidence"}
    assert route["responseFormat"] == "json_object" and route["thinkingMode"] == "disabled"


async def test_output_limit_records_effective_cap(gateway_config, transport, monkeypatch):
    monkeypatch.setenv("UAP_MODEL_MAX_OUTPUT_TOKENS", "20000")
    requests, _ = transport()
    _, route = await invoke()
    assert json.loads(requests[0].content)["max_tokens"] == 8192
    assert route["maxOutputTokens"] == 8192 and redact(route)["maxOutputTokens"] == 8192


async def test_per_call_output_ceiling_is_context_local(gateway_config, transport):
    requests, _ = transport()
    token = gateway.model_output_limit.set(333)
    try:
        _, route = await invoke()
    finally:
        gateway.model_output_limit.reset(token)
    assert json.loads(requests[0].content)["max_tokens"] == 333
    assert route["maxOutputTokens"] == 333


@pytest.mark.parametrize("variable,value", [
    ("UAP_MODEL_RESPONSE_FORMAT", "json_object"), ("UAP_MODEL_THINKING", "disabled"),
    ("UAP_MODEL_THINKING", "enabled"), ("UAP_MODEL_MAX_OUTPUT_TOKENS", "4096"),
])
async def test_mode_and_output_limit_change_route_digest(gateway_config, transport, monkeypatch, variable, value):
    transport()
    _, first = await invoke()
    monkeypatch.setenv(variable, value)
    _, second = await invoke()
    assert second["configurationDigest"] != first["configurationDigest"]
    assert second["configurationDigest"] == digest(gateway.configuration())


async def test_json_syntax_does_not_bypass_local_schema(gateway_config, transport, monkeypatch):
    monkeypatch.setenv("UAP_MODEL_RESPONSE_FORMAT", "json_object")
    requests, _ = transport({"choices": [{"message": {"content": json.dumps({**STEP, "action": "invented", "extra": True})}}]})
    with pytest.raises(WorkerError) as failure:
        await invoke()
    assert failure.value.code == "MODEL_OUTPUT_INVALID" and len(requests) == 1


@pytest.mark.parametrize("reason,content,code", [
    ("length", json.dumps(STEP), "MODEL_OUTPUT_TRUNCATED"),
    ("stop", "", "MODEL_OUTPUT_EMPTY"), ("stop", " \n ", "MODEL_OUTPUT_EMPTY"),
    ("stop", None, "MODEL_OUTPUT_EMPTY"),
    ("content_filter", json.dumps(STEP), "MODEL_OUTPUT_INCOMPLETE"),
    ("tool_calls", json.dumps(STEP), "MODEL_OUTPUT_INCOMPLETE"),
    ("stop", "{invalid-json", "MODEL_CALL_FAILED"),
])
async def test_incomplete_and_malformed_output_is_never_retried(gateway_config, transport, reason, content, code):
    requests, _ = transport({"choices": [{"finish_reason": reason, "message": {"content": content}}]})
    with pytest.raises(WorkerError) as failure:
        await invoke()
    assert failure.value.code == code and len(requests) == 1


@pytest.mark.parametrize("status", [400, 401, 402, 429, 500])
async def test_provider_failure_has_no_retry_or_sensitive_error(gateway_config, transport, caplog, status):
    private_text = "SYNTHETIC PRIVATE RESPONSE " + SYNTHETIC_KEY
    requests, _ = transport({"error": private_text}, status=status)
    with pytest.raises(WorkerError) as failure:
        await invoke()
    assert failure.value.code == "MODEL_CALL_FAILED" and len(requests) == 1
    assert SYNTHETIC_KEY not in str(failure.value) + caplog.text
    assert private_text not in str(failure.value) + caplog.text


async def test_timeout_has_no_retry(gateway_config, transport):
    requests, _ = transport(exception=httpx.ReadTimeout("SYNTHETIC TIMEOUT"))
    with pytest.raises(WorkerError) as failure:
        await invoke()
    assert failure.value.code == "MODEL_TIMEOUT" and len(requests) == 1


@pytest.mark.parametrize("variable,value", [
    ("UAP_MODEL_RESPONSE_FORMAT", "automatic"), ("UAP_MODEL_THINKING", "sometimes"),
    ("UAP_MODEL_MAX_OUTPUT_TOKENS", "0"), ("UAP_MODEL_MAX_OUTPUT_TOKENS", "-1"),
    ("UAP_MODEL_MAX_OUTPUT_TOKENS", "not-a-number"),
    ("UAP_MODEL_BASE_URL", "https://user:synthetic-secret@gateway.synthetic.invalid"),
    ("UAP_MODEL_BASE_URL", "https://gateway.synthetic.invalid?key=synthetic-secret"),
    ("UAP_MODEL_BASE_URL", "https://gateway.synthetic.invalid#synthetic-secret"),
])
async def test_invalid_configuration_fails_before_request(gateway_config, transport, monkeypatch, variable, value):
    requests, _ = transport()
    monkeypatch.setenv(variable, value)
    with pytest.raises(WorkerError) as failure:
        await invoke()
    assert failure.value.code == "MODEL_CONFIG_INVALID" and requests == []
    assert "synthetic-secret" not in str(failure.value)


@pytest.mark.parametrize("summary,citations,code", [
    ("Verified amount 7.", ["absent-source"], "MODEL_CITATIONS_INVALID"),
    ("Verified amount 99.", ["source-1"], "NARRATIVE_NUMBER_UNSUPPORTED"),
])
async def test_json_mode_retains_citation_and_number_checks(gateway_config, transport, monkeypatch, summary, citations, code):
    monkeypatch.setenv("UAP_MODEL_RESPONSE_FORMAT", "json_object")
    narrative = {"summary": summary, "citations": citations, "limitations": []}
    transport({"choices": [{"finish_reason": "stop", "message": {"content": json.dumps(narrative)}}]})
    with pytest.raises(WorkerError) as failure:
        await narrate("Explain source", [{"amount": 7}], [], [{"id": "source-1"}])
    assert failure.value.code == code
