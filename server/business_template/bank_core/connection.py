"""Read-only gateway/authentication probe; never submits an agent or report job."""
import asyncio
import json
import os
import time
from urllib.parse import urlsplit

import httpx

from .adapter import validate_config, verified_tls_context
from .common import now
from .network import options as network_options

REQUIRED_CAPABILITIES = ("agent:chat", "agent:chat/report")
MAX_RESPONSE_BYTES = 64 * 1024
MAX_TIMEOUT_SECONDS = 10
SCOPE_NOTE = "仅检查只读接口与授权；报告生成、Skill及模板绑定、实际版本和业务正确性需由实际审查另行验证。"


def validate_connection_config(value):
    if not isinstance(value, dict):
        raise ValueError("平台配置须为JSON对象")
    if "enabled" in value and not isinstance(value["enabled"], bool):
        raise ValueError("启用平台调用须为布尔值")
    # Connectivity can be tested before enabling calls or binding a task Skill.
    c = validate_config({**value, "enabled": False})
    if not isinstance(c["baseUrl"], str):
        raise ValueError("请填写平台HTTP(S)源地址")
    try:
        u = urlsplit(c["baseUrl"])
        port = u.port
    except ValueError:
        raise ValueError("平台地址或端口无效") from None
    if (u.scheme not in ("http", "https") or not u.hostname or u.username or u.password
            or u.query or u.fragment or u.path not in ("", "/")
            or any(ord(x) <= 32 or ord(x) == 127 for x in c["baseUrl"])
            or "\\" in c["baseUrl"] or (port is not None and port == 0)):
        raise ValueError("平台地址须为不含凭据和路径的HTTP(S)源地址")
    return c


async def test_connection(c):
    started = time.perf_counter()
    path = c["connectionTestPath"] or ("/api/open/v1/me" if c["protocol"] == "agent-chat" else "")
    token = os.environ.get(c["authEnv"], "")
    result = {"ok": False, "status": "FAILED", "code": "", "message": "",
              "checkedAt": now(), "elapsedMs": 0, "endpoint": c["baseUrl"].rstrip("/") + path,
              "method": "GET", "protocol": c["protocol"], "httpStatus": None,
              "credentialConfigured": bool(token), "authorizationVerified": False,
              "capabilitiesVerified": False, "capabilities": [], "missingCapabilities": [],
              "checks": [{"label": "配置校验", "status": "PASS", "detail": "平台地址和只读请求配置有效"}],
              "note": SCOPE_NOTE}

    def check(label, status, detail):
        result["checks"].append({"label": label, "status": status, "detail": detail})

    def finish(code, message, status="FAILED"):
        result.update(code=code, message=message, status=status, ok=status == "PASSED",
                      elapsedMs=round((time.perf_counter() - started) * 1000))
        # No remote identity, headers, body, exception text or raw token is returned.
        # This is a fixed public schema, not an arbitrary remote response.
        # Preserve boolean flags such as authorizationVerified while masking
        # any literal credential in text (e.g. a misconfigured hostname).
        def scrub(value):
            if isinstance(value, dict): return {key: scrub(v) for key, v in value.items()}
            if isinstance(value, list): return [scrub(v) for v in value]
            if isinstance(value, str) and token: return value.replace(token, "[REDACTED]")
            return value
        return scrub(result)

    if not path:
        check("只读接口", "FAIL", "通用任务协议需填写获准的只读检测路径，例如平台健康检查接口")
        return finish("PROBE_NOT_CONFIGURED", "请填写连通检测路径后重试")
    if c["protocol"] == "agent-chat" and not token:
        check("服务端鉴权", "FAIL", "配置指定的服务端环境变量中未读取到令牌")
        return finish("MISSING_CREDENTIAL", "服务端尚未配置平台令牌，请配置后重试")
    check("服务端鉴权", "PASS" if token else "UNKNOWN", "已读取服务端令牌" if token else "未配置令牌，本次以匿名方式探测只读接口")
    headers = {"Accept": "application/json"}
    if token:
        headers[c["authHeader"]] = c["authPrefix"] + token
    timeout = min(c["timeoutSeconds"], MAX_TIMEOUT_SECONDS)
    try:
        # Enforce a total wall-clock bound as well as httpx's inactivity timeout.
        async with asyncio.timeout(timeout):
            async with httpx.AsyncClient(timeout=timeout, verify=verified_tls_context(), **network_options(c['baseUrl'])) as client:
                async with client.stream("GET", result["endpoint"], headers=headers) as response:
                    status = result["httpStatus"] = response.status_code
                    if 300 <= status < 400:
                        check("网关响应", "FAIL", f"HTTP {status} 重定向，未跟随跳转或转发凭据")
                        return finish("REDIRECT", "检测接口发生重定向，请核对网关路径和登录拦截")
                    if status in (401, 403):
                        check("网关响应", "PASS", f"收到 HTTP {status} 响应")
                        check("平台鉴权", "FAIL", "令牌无效、过期或未获接口访问权限")
                        return finish("UNAUTHORIZED" if status == 401 else "FORBIDDEN", "平台鉴权失败" if status == 401 else "平台拒绝访问，请核对令牌权限")
                    if not 200 <= status < 300:
                        check("网关响应", "FAIL", f"HTTP {status}")
                        return finish("HTTP_ERROR", "检测路径不存在，请核对接口路径" if status == 404 else f"平台返回 HTTP {status}，请检查网关或平台服务")
                    check("网关响应", "PASS", f"收到 HTTP {status} 响应")
                    media = response.headers.get("content-type", "").split(";", 1)[0].strip().lower()
                    if media != "application/json" and not media.endswith("+json"):
                        check("接口响应", "FAIL", "返回内容不是JSON，可能是网关首页或登录页")
                        return finish("UNEXPECTED_RESPONSE", "地址可达，但未返回预期的JSON接口数据")
                    body = bytearray()
                    async for chunk in response.aiter_bytes():
                        body.extend(chunk)
                        if len(body) > MAX_RESPONSE_BYTES:
                            check("接口响应", "FAIL", "只读检测响应超过64KiB")
                            return finish("RESPONSE_TOO_LARGE", "检测接口响应过大，请核对路径")
                    try:
                        data = json.loads(body)
                    except (ValueError, UnicodeError):
                        check("接口响应", "FAIL", "返回内容无法解析为JSON")
                        return finish("INVALID_JSON", "平台返回的JSON无法解析")
    except (TimeoutError, httpx.TimeoutException):
        check("接口响应", "FAIL", f"检测超过 {timeout:g} 秒，已停止等待")
        return finish("TIMEOUT", "连接检测超时，请检查平台或网关状态后重试")
    except httpx.ConnectError as exc:
        certificate_error = "CERTIFICATE_VERIFY_FAILED" in str(exc)
        check("网关连接", "FAIL", "HTTPS证书校验失败" if certificate_error else "无法建立连接，请核对地址、端口和网络")
        return finish("TLS_ERROR" if certificate_error else "UNREACHABLE", "HTTPS证书校验失败" if certificate_error else "无法连接平台服务")
    except (httpx.RequestError, ValueError, UnicodeError):
        check("接口请求", "FAIL", "请求未完成，请核对服务端鉴权配置和网关状态")
        return finish("REQUEST_FAILED", "连接检测请求未完成")
    if not isinstance(data, dict):
        check("接口响应", "FAIL", "预期JSON对象，实际返回其他类型")
        return finish("UNEXPECTED_RESPONSE", "平台响应结构与检测接口不符")
    if c["protocol"] != "agent-chat":
        check("业务授权", "UNKNOWN", "通用只读接口已响应，不能据此核实任务提交、Skill或报告读取权限")
        return finish("READ_ONLY_REACHABLE", "只读接口已连通，业务权限尚未验证", "PARTIAL")
    # The real /me contract exposes id and capabilities at the top level.
    # An HTML 200 or a generic {status: ok} is insufficient proof of auth.
    caps = data.get("capabilities")
    if not isinstance(data.get("id"), str) or not data["id"].strip() or not isinstance(caps, list) or not all(isinstance(x, str) for x in caps):
        check("授权自查", "FAIL", "未取得预期的授权身份和capabilities清单")
        return finish("INVALID_AUTH_RESPONSE", "接口已响应，但未取得有效的授权自查结果")
    result["authorizationVerified"] = True
    check("平台鉴权", "PASS", "授权自查已返回有效身份，身份信息仅保留在平台")
    result["capabilities"] = [x for x in REQUIRED_CAPABILITIES if x in caps]
    result["missingCapabilities"] = missing = [x for x in REQUIRED_CAPABILITIES if x not in caps]
    if missing:
        check("业务权限", "FAIL", "缺少 " + "、".join(missing))
        return finish("MISSING_CAPABILITIES", "平台已连通，但问答或报告读取权限不足")
    result["capabilitiesVerified"] = True
    check("问答权限", "PASS", "agent:chat 已授权")
    check("报告读取权限", "PASS", "agent:chat/report 已授权")
    return finish("CONNECTED", "测试连通成功：平台鉴权、问答和报告读取权限均已验证", "PASSED")
