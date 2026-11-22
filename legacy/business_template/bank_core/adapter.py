"""Generic HTTP adapter. It does not contain ontology rules or a report template."""
import base64
import hashlib
import html
from html.parser import HTMLParser
import io
import json
import os
import re
import ssl
from functools import lru_cache
from urllib.parse import urlsplit
import httpx
from .common import dumps
from .reports import normalize_report
from .network import options as network_options

DEFAULT_CONFIG = {
    "protocol": "agent-chat", "agentKey": "", "downloadPath": "/api/open/v1/report/download", "primaryReportKind": "",
    "enabled": False, "baseUrl": "", "submitPath": "/api/open/v1/agent/chat", "statusPath": "/report-tasks/{id}", "connectionTestPath": "",
    "authEnv": "BANK_PLATFORM_TOKEN", "authHeader": "Authorization", "authPrefix": "Bearer ",
    "skillId": "", "templateId": "", "platformVersion": "", "ontologyVersion": "", "skillVersion": "", "templateVersion": "",
    "timeoutSeconds": 20, "pollIntervalSeconds": 2, "maxPolls": 30,
    "payloadPath": "inputs", "submitDefaults": {}, "resultPath": "", "idPath": "id", "statusField": "status",
    "reportPath": "report", "fieldMap": {}, "riskMap": {}, "dispositionMap": {},
}
ACTIVE = {"QUEUED", "PENDING", "RUNNING", "PROCESSING", "SUBMITTED"}
DONE = {"COMPLETED", "SUCCEEDED", "SUCCESS"}
FAILED = {"FAILED", "CANCELLED", "REJECTED", "ERROR"}


@lru_cache(maxsize=1)
def verified_tls_context():
    return ssl.create_default_context(cafile=os.environ.get('BANK_PLATFORM_CA_FILE') or None)


def at(data, path, default=None):
    if not path: return data
    for part in path.split("."):
        if not isinstance(data, dict) or part not in data: return default
        data = data[part]
    return data


def put(data, path, value):
    parts = path.split(".")
    for part in parts[:-1]:
        data = data.setdefault(part, {})
        if not isinstance(data, dict): raise ValueError("配置的请求路径与默认参数冲突")
    data[parts[-1]] = value


def validate_config(config):
    if not isinstance(config, dict): raise ValueError("平台配置须为JSON对象")
    c = dict(DEFAULT_CONFIG, **config)
    forbidden = {"token", "password", "secret", "apiKey", "headers"}
    if forbidden.intersection(config): raise ValueError("请通过独立令牌入口或服务端环境变量配置凭据，不能写入普通接入配置")
    if not isinstance(c["enabled"], bool): raise ValueError("启用平台调用须为布尔值")
    if c["protocol"] not in ("task", "agent-chat"): raise ValueError("不支持的平台接口协议")
    if not isinstance(c["agentKey"], str) or (c["enabled"] and c["protocol"] == "agent-chat" and not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", c["agentKey"])): raise ValueError("请配置当前业务的智能体Key")
    if not isinstance(c["primaryReportKind"], str) or len(c["primaryReportKind"]) > 120: raise ValueError("主报告类型无效")
    for pathkey in ("submitPath", "statusPath", "downloadPath", "connectionTestPath"):
        path = c[pathkey]
        if pathkey == "connectionTestPath" and path == "": continue
        if not isinstance(path, str) or not path.startswith("/") or "://" in path or path.startswith("//") or ".." in path or any(x in path for x in ("?", "#", "\\", "\r", "\n")):
            raise ValueError("平台接口必须是站内绝对路径")
    if "{id}" not in c["statusPath"]: raise ValueError("状态查询路径须包含{id}")
    if not isinstance(c["authEnv"], str) or not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_]*", c["authEnv"]): raise ValueError("鉴权环境变量名称无效")
    if not isinstance(c["authHeader"], str) or not re.fullmatch(r"[!#$%&'*+.^_`|~0-9A-Za-z-]+", c["authHeader"]): raise ValueError("鉴权请求头名称无效")
    if not isinstance(c["authPrefix"], str) or any(ord(x) < 32 or ord(x) > 126 for x in c["authPrefix"]): raise ValueError("鉴权前缀须为不含控制字符的ASCII文本")
    for key, low, high in [("timeoutSeconds", 1, 600), ("pollIntervalSeconds", 0.05, 30), ("maxPolls", 1, 120)]:
        if not isinstance(c[key], (int, float)) or isinstance(c[key], bool) or not low <= c[key] <= high: raise ValueError(f"{key}超出范围")
    if not isinstance(c["maxPolls"], int): raise ValueError("maxPolls须为整数")
    if not isinstance(c["submitDefaults"], dict): raise ValueError("submitDefaults须为对象")
    if not all(isinstance(c[k], dict) for k in ("fieldMap", "riskMap", "dispositionMap")): raise ValueError("结果映射须为对象")
    if any(v not in ("PASS", "SUPPLEMENT", "REJECT", "MANUAL") for v in c["dispositionMap"].values()): raise ValueError("处置映射值必须是PASS/SUPPLEMENT/REJECT/MANUAL")
    if not re.fullmatch(r"[A-Za-z_][A-Za-z0-9_.]*", c["payloadPath"]): raise ValueError("结构化数据请求路径无效")
    # A fixed allowlist prevents configuration typos from becoming hidden credentials.
    if set(config) - set(DEFAULT_CONFIG): raise ValueError("包含未知配置项")
    if c["enabled"]:
        u = urlsplit(c["baseUrl"])
        if u.scheme not in ("http", "https") or not u.hostname or u.username or u.password or u.query or u.fragment or u.path not in ("", "/"):
            raise ValueError("平台地址须为不含凭据和路径的HTTP(S)源地址")
        if c["protocol"] == "task" and (not c["skillId"] or not c["templateId"]): raise ValueError("须绑定已有Skill和报告模板")
    # No expected labels, source-case metadata or credentials can be injected as defaults.
    text = dumps(c["submitDefaults"]).lower()
    if any(x in text for x in ["expected", "gold", "criticalrisks", "scenario", "holdout", "token", "password", "secret", "authorization", "api_key", "apikey"]):
        raise ValueError("默认参数不得包含标准答案、测试标签或凭据")
    return c


def binding(c):
    out = {k: c.get(k) for k in ("baseUrl", "skillId", "templateId", "platformVersion", "ontologyVersion", "skillVersion", "templateVersion")}
    if c.get("protocol") == "agent-chat":
        out.update(protocol="agent-chat", agentKey=c["agentKey"], submitPath=c["submitPath"], downloadPath=c["downloadPath"], primaryReportKind=c["primaryReportKind"])
    return out


def request_payload(c, business, job_id, snapshot_digest, *, domain=None, revision=None, snapshot_id=None):
    # Only business snapshot enters the request. Gold is neither accepted nor read.
    if c.get("protocol") == "agent-chat":
        from .agent_chat import chat_payload
        if domain is None: raise ValueError("通用问答须绑定当前业务定义")
        return chat_payload(c, business, job_id, snapshot_digest, domain=domain, revision=revision, snapshot_id=snapshot_id)
    payload = json.loads(dumps(c.get("submitDefaults", {})))
    payload.update(skillId=c["skillId"], templateId=c["templateId"], clientRequestId=job_id, inputDigest=snapshot_digest,
        requestedVersions={k: c[k] for k in ("platformVersion", "ontologyVersion", "skillVersion", "templateVersion")})
    put(payload, c["payloadPath"], business)
    return payload


def redact(value, config):
    secret = os.environ.get(config["authEnv"], "")
    # Also redact credential-like fields echoed by a remote endpoint.
    def scrub(x):
        if isinstance(x, dict):
            return {k: "[REDACTED]" if re.search(r"token|password|secret|api.?key|authorization", k, re.I) else scrub(v) for k, v in x.items()}
        if isinstance(x, list): return [scrub(v) for v in x]
        if isinstance(x, str) and secret: return x.replace(secret, "[REDACTED]")
        return x
    return scrub(value)


async def http_request(c, method, path, payload=None, job_id=None):
    headers = {"Accept": "application/json"}
    token = os.environ.get(c["authEnv"], "")
    if token: headers[c["authHeader"]] = c["authPrefix"] + token
    if job_id: headers["Idempotency-Key"] = job_id
    async with httpx.AsyncClient(timeout=c["timeoutSeconds"], verify=verified_tls_context(), **network_options(c['baseUrl'])) as client:
        response = await client.request(method, c["baseUrl"].rstrip("/") + path, json=payload, headers=headers)
        if len(response.content) > 12 * 1024 * 1024: raise ValueError("平台JSON响应超过12MiB")
        if not 200 <= response.status_code < 300: raise ValueError(f"平台HTTP {response.status_code}；请核对服务端接口与权限")
        raw = response.json()
        if not isinstance(raw, dict): raise ValueError("平台响应须为JSON对象")
        return raw


class TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(); self.parts = []; self.skip = 0
    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "template", "head"): self.skip += 1
        if tag in ("p", "div", "br", "tr", "td", "th", "li", "h1", "h2", "h3"): self.parts.append("\n")
    def handle_endtag(self, tag):
        if tag in ("script", "style", "template", "head"): self.skip = max(0, self.skip - 1)
        if tag in ("p", "div", "tr", "li"): self.parts.append("\n")
    def handle_data(self, data):
        if not self.skip: self.parts.append(data)


