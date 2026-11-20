from __future__ import annotations

import ipaddress
import json
import os
import socket
from urllib.parse import urlsplit, urlunsplit

import httpx
from .schemas import check_schema, validate_value
from .common import scrub_values

from .common import WorkerError, canonical, digest
from . import state_db


def validate_endpoint(url: str, requested_hosts: list[str]) -> str:
    parsed = urlsplit(url)
    if parsed.scheme not in {"http", "https"} or not parsed.hostname or parsed.username or parsed.password or parsed.fragment or parsed.query:
        raise WorkerError("MCP_URL_INVALID", "MCP URL must be HTTP(S) without embedded credentials, query or fragment")
    server_hosts = {h.strip().lower() for h in os.getenv("UAP_MCP_ALLOWED_HOSTS", "").split(",") if h.strip()}
    requested = {h.lower() for h in requested_hosts}
    host = parsed.hostname.lower()
    if host not in server_hosts or (requested and host not in requested):
        raise WorkerError("MCP_HOST_DENIED", "MCP host is absent from the administrator allowlist", 403)
    try:
        addresses = {ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(host, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
    except OSError as exc:
        raise WorkerError("MCP_DNS_FAILED", "Could not resolve MCP host", 502) from exc
    allow_private = os.getenv("UAP_MCP_ALLOW_PRIVATE", "false").lower() == "true"
    if not addresses or any(a.is_unspecified or a.is_multicast or a.is_link_local or (not a.is_global and not allow_private) for a in addresses):
        raise WorkerError("MCP_ADDRESS_DENIED", "MCP address is not allowed; private networks require explicit administrator configuration", 403)
    return urlunsplit((parsed.scheme, parsed.netloc, parsed.path or "/", "", ""))


def _pin_endpoint(url: str) -> tuple[str, str, dict]:
    """Pin a previously validated DNS result for this connection (prevent rebinding)."""
    parsed = urlsplit(url)
    addresses = {ipaddress.ip_address(x[4][0]) for x in socket.getaddrinfo(parsed.hostname, parsed.port or (443 if parsed.scheme == "https" else 80), type=socket.SOCK_STREAM)}
    allow_private = os.getenv("UAP_MCP_ALLOW_PRIVATE", "false").lower() == "true"
    if any(a.is_unspecified or a.is_multicast or a.is_link_local or (not a.is_global and not allow_private) for a in addresses):
        raise WorkerError("MCP_ADDRESS_DENIED", "MCP DNS changed to a prohibited address", 403)
    address = str(sorted(addresses, key=str)[0])
    host = f"[{address}]" if ":" in address else address
    netloc = host + (f":{parsed.port}" if parsed.port else "")
    return urlunsplit((parsed.scheme, netloc, parsed.path, "", "")), parsed.netloc, {"sni_hostname": parsed.hostname}


def _headers(extra: dict) -> dict:
    if any(str(k).lower() in {"host", "content-length", "connection", "transfer-encoding", "proxy-authorization"} for k in extra):
        raise WorkerError("MCP_HEADERS_INVALID", "Transport-control headers cannot be overridden")
    return {**{str(k): str(v) for k, v in extra.items()}, "Content-Type": "application/json", "Accept": "application/json, text/event-stream"}


def _check_jsonrpc(payload: dict, rpc_id: int) -> dict:
    if payload.get("id") != rpc_id:
        raise WorkerError("MCP_PROTOCOL_INVALID", "MCP response did not match request identifier", 502)
    if "error" in payload:
        raise WorkerError("MCP_REMOTE_ERROR", "MCP server returned a protocol error", 502)
    if not isinstance(payload.get("result"), dict):
        raise WorkerError("MCP_PROTOCOL_INVALID", "MCP result must be an object", 502)
    return payload["result"]


async def _rpc(client: httpx.AsyncClient, url: str, headers: dict, method: str, params: dict, rpc_id: int, extensions: dict | None = None) -> tuple[dict, str | None]:
    payload = {"jsonrpc": "2.0", "id": rpc_id, "method": method, "params": params}
    try:
        async with client.stream("POST", url, headers=headers, json=payload, extensions=extensions) as response:
            if response.is_redirect:
                raise WorkerError("MCP_REDIRECT_DENIED", "MCP redirects are prohibited; register the final endpoint", 403)
            response.raise_for_status()
            content_type = response.headers.get("content-type", "")
            size = 0
            if "text/event-stream" in content_type:
                event_lines = []
                async for line in response.aiter_lines():
                    size += len(line)
                    if size > 2_000_000:
                        raise WorkerError("MCP_RESPONSE_TOO_LARGE", "MCP response exceeds 2 MB", 502)
                    if line.startswith("data:"):
                        event_lines.append(line[5:].strip())
                    elif not line and event_lines:
                        event = json.loads("\n".join(event_lines))
                        event_lines = []
                        if event.get("id") == rpc_id:
                            return _check_jsonrpc(event, rpc_id), response.headers.get("Mcp-Session-Id")
                if event_lines:
                    event = json.loads("\n".join(event_lines))
                    return _check_jsonrpc(event, rpc_id), response.headers.get("Mcp-Session-Id")
                raise WorkerError("MCP_PROTOCOL_INVALID", "MCP event stream ended without a matching result", 502)
            chunks = []
            async for chunk in response.aiter_bytes():
                size += len(chunk)
                if size > 2_000_000:
                    raise WorkerError("MCP_RESPONSE_TOO_LARGE", "MCP response exceeds 2 MB", 502)
                chunks.append(chunk)
            return _check_jsonrpc(json.loads(b"".join(chunks)), rpc_id), response.headers.get("Mcp-Session-Id")
    except httpx.TimeoutException as exc:
        raise WorkerError("MCP_TIMEOUT", "MCP request timed out; effects are unknown and were not retried", 504) from exc
    except httpx.HTTPError as exc:
        raise WorkerError("MCP_UNAVAILABLE", "MCP endpoint request failed", 502) from exc
    except (json.JSONDecodeError, UnicodeError) as exc:
        raise WorkerError("MCP_PROTOCOL_INVALID", "MCP response was not valid JSON", 502) from exc


_SNAPSHOTS = "CREATE TABLE IF NOT EXISTS snapshots(url TEXT PRIMARY KEY,digest TEXT NOT NULL,tools TEXT NOT NULL)"
STORE = state_db.Store("mcp-snapshots", "mcp.sqlite", [_SNAPSHOTS], [_SNAPSHOTS], ["snapshots"])


def _store_schema(url: str, tools: list[dict], accept: bool = False) -> str:
    current = digest(tools)
    with state_db.transaction(STORE, lock=url) as db:  # the lock closes the earlier check-then-write race
        prior = db.execute("SELECT digest FROM snapshots WHERE url=?", (url,)).fetchone()
        if prior and prior[0] != current and not accept:
            raise WorkerError("MCP_SCHEMA_DRIFT", "MCP tool schemas changed; administrator must review and accept the new snapshot", 409)
        db.execute("INSERT INTO snapshots (url,digest,tools) VALUES(?,?,?) ON CONFLICT(url) DO UPDATE SET digest=excluded.digest, tools=excluded.tools",
                   (url, current, canonical(tools)))
    return current


async def interact(body: dict, call: bool = False) -> dict:
    url = validate_endpoint(body["url"], body.get("allowedHosts", []))
    headers = _headers(body.get("headers", {}))
    pinned_url, original_host, extensions = _pin_endpoint(url)
    headers["Host"] = original_host
    async with httpx.AsyncClient(timeout=httpx.Timeout(30, read=60), follow_redirects=False, trust_env=False) as client:
        initialized, session = await _rpc(client, pinned_url, headers, "initialize", {"protocolVersion": "2025-03-26", "capabilities": {}, "clientInfo": {"name": "uap-worker", "version": "1.0.0"}}, 1, extensions)
        version = initialized.get("protocolVersion", "2025-03-26")
        headers["MCP-Protocol-Version"] = version
        if session:
            headers["Mcp-Session-Id"] = session
        notice = await client.post(pinned_url, headers=headers, json={"jsonrpc": "2.0", "method": "notifications/initialized"}, extensions=extensions)
        if notice.is_redirect or notice.status_code not in {200, 202, 204}:
            raise WorkerError("MCP_PROTOCOL_INVALID", "MCP initialization notification was rejected", 502)
        listed, _ = await _rpc(client, pinned_url, headers, "tools/list", {}, 2, extensions)
        tools = listed.get("tools", [])
        if not isinstance(tools, list) or len(tools) > 1000:
            raise WorkerError("MCP_PROTOCOL_INVALID", "Invalid MCP tool inventory", 502)
        # First page only is unsafe: fail closed until inventory pagination is deliberately supported.
        if listed.get("nextCursor"):
            raise WorkerError("MCP_INVENTORY_PAGINATED", "Paginated MCP inventories require a dedicated reviewed adapter", 422)
        for tool in tools:
            if not isinstance(tool, dict) or not isinstance(tool.get('name'), str):
                raise WorkerError('MCP_PROTOCOL_INVALID', 'MCP inventory entries require stable tool names', 502)
            check_schema(tool.get('inputSchema', {}), 'MCP tool input')
        if len({tool['name'] for tool in tools}) != len(tools):
            raise WorkerError('MCP_PROTOCOL_INVALID', 'MCP inventory has duplicate tool names', 502)
        schema_digest = _store_schema(url, tools, bool(body.get("acceptSchemaDrift", False)) if not call else False)
        if not call:
            return {"tools": tools, "schemaDigest": schema_digest, "protocolVersion": version, "transport": "streamable-http (JSON or SSE responses)"}
        name = body["name"]
        tool = next((x for x in tools if x.get("name") == name), None)
        if not tool:
            raise WorkerError("MCP_TOOL_NOT_FOUND", "Requested MCP tool was not discovered", 404)
        trusted_reads = {x.strip() for x in os.getenv("UAP_MCP_READ_TOOLS", "").split(",") if x.strip()}
        # Server annotations alone cannot authorize writes. Unknown effects fail closed.
        if name not in trusted_reads:
            raise WorkerError("MCP_EFFECT_POLICY_REQUIRED", "Tool must be explicitly registered as read-only by the administrator; generic write execution is disabled", 403)
        validate_value(tool.get('inputSchema', {}), body.get('arguments', {}), 'MCP arguments')
        result, _ = await _rpc(client, pinned_url, headers, "tools/call", {"name": name, "arguments": body.get("arguments", {})}, 3, extensions)
        if result.get("isError"):
            raise WorkerError("MCP_TOOL_ERROR", "MCP tool reported execution failure", 502)
        # Some connectors echo request headers; strip exact credential values too.
        return {'result': scrub_values(result, [str(v) for v in body.get('headers', {}).values()]), 'schemaDigest': schema_digest, 'modelUsed': False}
