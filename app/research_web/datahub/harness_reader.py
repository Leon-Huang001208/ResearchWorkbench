"""Read existing, bounded business tools on the owner's configured RWB Harness."""

import asyncio
import json
import re
import socket
import tomllib
from pathlib import Path
from urllib.parse import urlsplit
from uuid import uuid4

import httpx

from core.observability import get_logger

from .desk_sources import _clean
from .providers import MAX_RESPONSE_BYTES, ProviderError, Result
from .task_contracts import TASKS, business_query

log = get_logger(__name__)
ALLOWED = frozenset(name for name, t in TASKS.items()
                    if t.capability not in {"table_query", "database_schema", "search_web"}
                    and name not in {"query_external_dataset", "read_research_report"})


def _credentials(host, port):
    import keyring

    if keyring.get_keyring().__class__.__module__ != "keyring.backends.macOS":
        raise ProviderError("blocked_config")
    try:
        token = keyring.get_password(f"org.research-workbench.codex.harness.{port}", host)
    except (keyring.errors.KeyringError, OSError, RuntimeError, ValueError):
        raise ProviderError("blocked_config") from None
    if not token or not re.fullmatch(r"rwb_pat_[A-Za-z0-9_-]{35,80}", token):
        raise ProviderError("blocked_config")
    return token


async def _rpc(client, endpoint, token, method, params):
    identifier = uuid4().hex
    headers = {"Authorization": "Bearer " + token, "X-RWB-Client": "Codex",
               "Accept": "application/json, text/event-stream"}
    body = {"jsonrpc": "2.0", "id": identifier, "method": method, "params": params}
    async with client.stream("POST", endpoint, headers=headers, json=body) as response:
        if response.status_code in {401, 403}:
            raise ProviderError("vendor_permission_denied")
        if response.status_code != 200:
            raise ProviderError("vendor_unreachable")
        raw = bytearray()
        async for block in response.aiter_bytes(chunk_size=65536):
            if len(raw) + len(block) > 4 * MAX_RESPONSE_BYTES:
                raise ProviderError("response_too_large")
            raw.extend(block)
    data = json.loads(raw)
    if data.get("id") != identifier or data.get("error") or token in str(data):
        raise ProviderError("invalid_response")
    reply = data["result"]
    if reply.get("isError"):
        try:
            code = json.loads(reply["content"][0]["text"])["error"]["code"]
            if isinstance(code, str) and re.fullmatch("[a-z_]{1,55}", code):
                log.warning("datahub_remote_harness_error", code=code)
        except (ValueError, IndexError, KeyError, TypeError):
            log.warning("datahub_remote_harness_invalid_error")
        raise ProviderError("harness_tool_unavailable")
    return reply if method != "tools/call" else reply["structuredContent"]


async def fetch_harness(query, transport, text):
    from .alphadesk_fallback import check_backup
    from .external_sources import local_research_allowed

    check_backup(query)
    if not local_research_allowed() or transport is not None or query.as_of or query.purpose != "research":
        raise ProviderError("data_source_unavailable")
    path = Path.home() / ".codex/config.toml"
    if not path.is_file():
        raise ProviderError("blocked_config")
    conf = tomllib.loads(path.read_text(encoding="utf-8")).get("mcp_servers", {}).get("rwb", {})
    endpoint = conf.get("url", "")
    url = urlsplit(endpoint)
    if not conf.get("enabled", True) or endpoint != "https://www.huaanifd.com/rwb/mcp/harness":
        raise ProviderError("blocked_config")
    port = url.port or 443
    try:
        hosts = await asyncio.get_running_loop().getaddrinfo(url.hostname, port, type=socket.SOCK_STREAM)
    except socket.gaierror:
        raise ProviderError("harness_dns_unavailable") from None
    if not hosts or any(h[4][0] in {"::1", "127.0.0.1"} for h in hosts):
        raise ProviderError("harness_dns_unavailable")
    token = await asyncio.to_thread(_credentials, url.hostname, port)
    metadata = {}
    async with httpx.AsyncClient(trust_env=False, follow_redirects=False, timeout=12) as client:
        if query.parameters["dataset"] == "rwb_sources":
            result = await _rpc(client, endpoint, token, "tools/call", {
                "name": "rwb_datahub_catalog", "arguments": {},
            })
            rows = [{"id": s["id"], "name": text(s["name"]), "health": s["readiness"].get("health"),
                     "capabilities": sorted({b["capability_id"] for b in result["bindings"] if b["source_id"] == s["id"]})}
                    for s in result["sources"] if s["readiness"].get("callable") and s["readiness"].get("allowed")]
        elif query.parameters["dataset"] == "rwb_directory":
            result = await _rpc(client, endpoint, token, "tools/list", {})
            rows = [{"name": t["name"], "description": text(t.get("description"), 200)}
                    for t in result["tools"] if t.get("name") in ALLOWED or str(t.get("name")).startswith("rwb_pit_")]
        else:
            args = json.loads(query.parameters["arguments_json"])
            name = args["tool"]
            if name not in ALLOWED:
                raise ProviderError("external_tool_forbidden")
            inputs = {**args["arguments"], "request_id": "fg-" + uuid4().hex}
            _, checked = business_query(name, inputs)
            if checked.source == query.source or checked.as_of or "arguments_json" in args["arguments"]:
                raise ProviderError("external_tool_forbidden")
            request = await _rpc(client, endpoint, token, "tools/call", {
                "name": "rwb_datahub_execute_tool", "arguments": {"tool_name": name, "arguments": inputs},
            })
            for delay in (0.1, 0.3, 0.65, 1, 1.5, 2.0, 2.5):
                await asyncio.sleep(delay)
                value = await _rpc(client, endpoint, token, "tools/call", {
                    "name": "rwb_datahub_status", "arguments": {"query_id": request["id"], "limit": 60},
                })
                if value.get("status") not in {"running", "queued", "pending"}:
                    break
            if value.get("status") != "completed" or value.get("data_success") is not True:
                log.warning("datahub_remote_harness_not_ready", tool=name)
                raise ProviderError("harness_data_unavailable")
            page = value["result"]
            manifest = page["manifest"]
            rows = [_clean(r, text) for r in page["items"] if isinstance(r, dict)]
            metadata = {"provider": text(manifest.get("provider"), 60), "as_of": text(manifest.get("as_of"), 40),
                        "partial_page": bool(page.get("partial")), "tool": name}
    raw = json.dumps(rows, ensure_ascii=False, allow_nan=False).encode()
    if len(raw) > MAX_RESPONSE_BYTES:
        raise ProviderError("response_too_large")
    log.info("datahub_harness_complete", count=len(rows))
    return Result(provider_id=query.source, rows=rows, raw=[raw], raw_bytes=len(raw),
                  status="snapshot" if rows else "empty", pages_fetched=1, metadata=metadata,
                  source_url="local://research-workbench/rwb", as_of=metadata.get("as_of") or None,
                  limitations=["个人 RWB 授权，只读补查。以实际数据期及返回页为准。"])
