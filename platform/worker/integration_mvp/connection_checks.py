"""Credential-free reachability checks for an explicitly saved connection version."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
import time
from urllib.parse import urlsplit

import httpx

from .runtime import origin
from .store import MVPError
from .network import freeze_profile, resolve_route, transport_error, check_proxy_response


HEAD_TIMEOUT_SECONDS = 5
TOTAL_TIMEOUT_SECONDS = 6
MAX_RESPONSE_BYTES = 8192


def _now():
    return datetime.now(timezone.utc).isoformat()


def _saved_target(store, reference):
    if (not isinstance(reference, dict) or set(reference) != {"id", "version"}
            or not isinstance(reference.get("id"), str) or not reference["id"]
            or isinstance(reference.get("version"), bool)
            or not str(reference.get("version", "")).isdigit()
            or int(reference["version"]) < 1):
        raise MVPError("CONNECTION_VERSION_REQUIRED", "请先保存业务连接，再选择明确版本检查地址是否响应。")
    connection = store.get_asset("connection", reference["id"], str(reference["version"]))
    base = connection["config"].get("baseUrl")
    if not isinstance(base, str) or not base:
        raise MVPError("CONNECTION_TARGET_REQUIRED", "该连接尚未填写服务地址，请先保存地址。")
    target = base.rstrip("/")
    origin(target)  # Use the same HTTP(S), hostname, port and user-info rules as execution.
    parsed = urlsplit(target)
    if parsed.query or parsed.fragment:
        raise MVPError("CONNECTION_TARGET_INVALID", "服务地址不能包含查询参数或片段，请保存不含密钥的基础地址。")
    return connection, target


async def _head(target, *, transport=None, route=None):
    """The optional transport is for TEST_ONLY callers; it is never accepted by the API."""
    result = {
        "method": "HEAD", "target": target, "checkedAt": _now(),
        "reachability": "UNREACHABLE", "reachable": False, "httpStatus": None,
        "redirectBlocked": False, "credentialsSent": False,
        "authentication": "NOT_CHECKED", "businessAccess": "NOT_CHECKED",
        "responseBytesRead": 0,
    }
    started = time.monotonic()
    try:
        async with asyncio.timeout(TOTAL_TIMEOUT_SECONDS):
            options = route.client_options() if route else {'follow_redirects': False, 'trust_env': False}
            async with httpx.AsyncClient(transport=transport, timeout=httpx.Timeout(HEAD_TIMEOUT_SECONDS), **options) as client:
                # No Authorization, Cookie, supplied headers, request body or credential resolution.
                async with client.stream("HEAD", target) as response:
                    check_proxy_response(response, route)
                    result.update(httpStatus=response.status_code, reachable=True,
                                  redirectBlocked=300 <= response.status_code < 400)
                    async for chunk in response.aiter_bytes(chunk_size=1024):
                        result["responseBytesRead"] += len(chunk)
                        if result["responseBytesRead"] > MAX_RESPONSE_BYTES:
                            result.update(reachability="RESPONSE_LIMIT",
                                message="服务已响应，但返回内容超过检查限制，检查未完整完成。")
                            break
                    else:
                        result["reachability"] = "RESPONDED"
                        result["message"] = (
                            "服务已响应并返回跳转，检查已停止，未跟随跳转。"
                            if result["redirectBlocked"] else
                            "服务已响应；访问权限和业务数据尚未核验。"
                        )
    except (httpx.TimeoutException, TimeoutError):
        if route and route.proxy_url:
            raise transport_error(httpx.ConnectTimeout('managed proxy timeout'), route) from None
        result.update(reachability="TIMED_OUT", message="地址检查超时，请核对服务地址和网络后重试。")
    except (httpx.ProxyError, httpx.ConnectError) as exc:
        if route and route.public.get('networkProfileRef'):
            raise transport_error(exc, route) from None
        result.update(reachability='UNREACHABLE', message='暂时无法连接该地址，请核对服务地址和网络后重试。')
    except httpx.RequestError:
        result.update(reachability="RESPONSE_INCOMPLETE" if result["reachable"] else "UNREACHABLE",
            message="服务已响应，但检查未完整结束，请稍后重试。" if result["reachable"] else
                    "暂时无法连接该地址，请核对服务地址和网络后重试。")
    except httpx.InvalidURL as exc:
        raise MVPError("CONNECTION_TARGET_INVALID", "服务地址格式无效，请修正后重新保存。") from exc
    finally:
        result["durationMs"] = round((time.monotonic() - started) * 1000, 3)
    return result


async def check_connection(store, reference, *, transport=None):
    """Persist the exact saved target before one bounded, unauthenticated HEAD request."""
    connection, target = _saved_target(store, reference)
    fixed = {"id": connection["id"], "version": str(connection["version"])}
    request = {"debugKind": "connection", "debugAsset": fixed, "method": "HEAD"}
    binding = {"connections": {connection["id"]: connection},
               "executionQualification": "credential-free-reachability-only",
               "checkImplementation": "connection-head-v1"}
    freeze_profile(store, binding, connection['config'])
    run = store.create_run(request, binding, "administrator", mode="debug")
    run_id = run["runId"]
    span_id = None
    span_finished = False
    try:
        store.update_run(run_id, status="RUNNING", startedAt=_now())
        span_id = store.start_span(run_id, "connection-check", {
            "connection": fixed, "method": "HEAD", "target": target,
            "credentialsSent": False, "authentication": "NOT_CHECKED", "businessAccess": "NOT_CHECKED",
            "timeoutSeconds": HEAD_TIMEOUT_SECONDS, "totalTimeoutSeconds": TOTAL_TIMEOUT_SECONDS,
            "maxResponseBytes": MAX_RESPONSE_BYTES, "sourceType": "platform_observation",
        }, caller_type="human_debug", implementation={"id": "connection-head-v1"})
        route = resolve_route(store, binding, connection['config'], target)
        store.event(run_id, 'network', 'ROUTE_SELECTED', route.public, span_id=span_id)
        result = await _head(target, transport=transport, route=route)
        result['networkRoute'] = route.public
        result["connection"] = fixed
        status = "SUCCEEDED" if result["reachability"] == "RESPONDED" else "PARTIAL" if result["reachable"] else "FAILED"
        store.finish_span(run_id, span_id, status, output=result)
        span_finished = True
        store.update_run(run_id, status=status, technicalResult=status, result=result,
            endedAt=_now(), durationMs=result["durationMs"],
            businessConclusion={"confirmed": False, "note": "本次只检查地址是否响应，未验证访问权限或业务数据。"},
            deliveryStatus="NOT_GENERATED")
        return store.safe({**result, "runId": run_id, "taskId": run["taskId"]})
    except asyncio.CancelledError:
        store.finish_span(run_id, span_id, "INCOMPLETE", error={
            "code": "CONNECTION_CHECK_INTERRUPTED", "message": "地址检查已中断，未自动重试。"})
        store.update_run(run_id, status="UNKNOWN", technicalResult="UNKNOWN", endedAt=_now(),
                         traceCompleteness="INCOMPLETE")
        raise
    except Exception as exc:
        uncertain = getattr(exc, "code", "") == "PERSISTENCE_FAILED"
        error = {"code": getattr(exc, "code", type(exc).__name__), "message": "地址检查未完成。"}
        if hasattr(exc, 'details'):
            error['details'] = exc.details
        if span_id and not span_finished:
            store.finish_span(run_id, span_id, "INCOMPLETE" if uncertain else "FAILED", error=error)
        elif span_finished:
            store.event(run_id, "connection-check", "RECORDING_INCOMPLETE", error, span_id=span_id)
        store.update_run(run_id, status="UNKNOWN" if uncertain else "FAILED", endedAt=_now(),
                         traceCompleteness="INCOMPLETE" if uncertain else "COMPLETE")
        raise
