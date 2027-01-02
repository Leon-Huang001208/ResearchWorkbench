"""Controlled single-user `/mcp/harness` Streamable HTTP JSON-RPC router and dispatcher."""

from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from core.observability import get_logger

from ...datahub.contract_policy import (
    build_compact_catalog,
    build_mcp_instructions,
    concise_tool_schema,
)
from ...datahub.task_contracts import (
    TASKS,
    browse_business_domains,
    business_directory,
    describe_business_tool,
)
from ...store import StoreError
from ...tenant_policy import enabled as tenant_mode_enabled
from .constants import (
    _DATA_RECORDING_TOOLS,
    MCPToolError,
    _load_mcp_harness_facade,
    _load_pit_facade,
    _summarize_tool_title,
    is_document_library_tool,
)
from .local_datahub import _execute_local_datahub_tool
from .local_library import (
    _get_local_skill_guide,
    _list_local_skills,
    _read_local_knowledge_doc,
    _read_local_report_artifact,
    _read_local_skill_asset,
    _search_local_knowledge,
    _search_local_report_library,
)
from .rsi600_tools import (
    dispatch_rsi600_mcp_tool,
    is_rsi600_mcp_tool,
    list_rsi600_mcp_tools,
)
from .source_extraction import _is_error_tool_result
from .token_registry import (
    _DEFAULT_TOKEN_REGISTRY,
    LocalMCPTokenRegistry,
    TurnTokenRecord,
)

log = get_logger(__name__)


def _rpc_result(req_id: Any, result: Any) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "result": result}


def _rpc_error(req_id: Any, code: int, message: str) -> dict[str, Any]:
    return {"jsonrpc": "2.0", "id": req_id, "error": {"code": code, "message": message}}


def _negotiate_protocol(requested: Any) -> str:
    facade = _load_mcp_harness_facade()
    if isinstance(requested, str) and requested in facade.SUPPORTED_PROTOCOLS:
        return requested
    return str(facade.DEFAULT_PROTOCOL)


def _extract_bearer(request: Request) -> str | None:
    auth = request.headers.get("authorization", "")
    parts = auth.split(None, 1)
    if len(parts) != 2 or parts[0].lower() != "bearer":
        return None
    token = parts[1].strip()
    return token or None


def _local_mcp_access_allowed(*, service_only: bool) -> bool:
    if service_only or tenant_mode_enabled():
        return False
    if os.environ.get("RWB_EXTERNAL_HARNESS_DISABLED") == "1":
        return False
    return os.environ.get("RWB_EXTERNAL_HARNESS_ENABLED") != "0"


def _resolve_local_mcp_owner(record: TurnTokenRecord, research: Any) -> str:
    """Resolve authenticated tenant owner for RSI-600 MCP dispatch (fail-closed)."""
    explicit_owner = getattr(record, "owner", None)
    if explicit_owner is not None:
        return str(explicit_owner)
    if tenant_mode_enabled():
        return ""
    research_owner = getattr(research, "owner", None)
    if isinstance(research_owner, str) and research_owner.strip():
        return research_owner.strip()
    return "local_primary"


async def _dispatch_local_tool_call(
    research: Any,
    orchestrator: Any,
    record: TurnTokenRecord,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    started = time.monotonic()
    effective_name = tool_name
    effective_args = dict(arguments)

    if tool_name == "rwb_datahub_browse_domains":
        domain_id = arguments.get("domain_id")
        if domain_id is not None and not isinstance(domain_id, str):
            raise ValueError("invalid_domain_id")
        try:
            return browse_business_domains(domain_id)
        except KeyError:
            raise StoreError("未知业务数据域", "unknown_business_domain", 404) from None

    if tool_name == "rwb_datahub_describe_tool":
        target_name = arguments.get("tool_name")
        if not isinstance(target_name, str) or not target_name:
            raise ValueError("invalid_tool_name")
        try:
            return describe_business_tool(target_name)
        except KeyError:
            raise StoreError("未知业务数据工具", "unknown_business_tool", 404) from None

    if tool_name == "rwb_datahub_catalog":
        datahub = getattr(research, "datahub", None)
        catalog = (
            datahub.catalog()
            if datahub is not None and callable(getattr(datahub, "catalog", None))
            else {}
        )
        facade = _load_mcp_harness_facade()
        return build_compact_catalog(
            catalog if isinstance(catalog, dict) else {},
            max_response_bytes=facade.HARNESS_RESPONSE_BYTES,
        )

    if tool_name == "rwb_datahub_execute_tool":
        inner_name = arguments.get("tool_name")
        inner_args = arguments.get("arguments")
        if not isinstance(inner_name, str) or inner_name not in TASKS:
            raise MCPToolError(
                f"未知业务数据工具 `{inner_name}`。请改用 tools/list 中直接注册的命名工具，或先调用 rwb_datahub_browse_domains 浏览工具名。",
                "unknown_business_tool",
                404,
            )
        if inner_args is not None and not isinstance(inner_args, dict):
            raise MCPToolError(
                "arguments 必须是 JSON 对象（dict）",
                "invalid_tool_arguments",
                400,
                details={"tool_name": inner_name, "schema": concise_tool_schema(inner_name)},
            )
        effective_name = inner_name
        effective_args = dict(inner_args or {})
        payload = await _execute_local_datahub_tool(research, record, inner_name, effective_args)
        payload["inner_tool_name"] = inner_name

    elif tool_name == "rwb_datahub_status":
        query_id = arguments.get("query_id")
        offset = arguments.get("offset", 0)
        limit = arguments.get("limit", 100)
        if not isinstance(query_id, str) or not query_id.strip():
            raise ValueError("invalid_query_id")
        if isinstance(offset, bool) or not isinstance(offset, int) or offset < 0:
            raise ValueError("invalid_offset")
        if isinstance(limit, bool) or not isinstance(limit, int) or not 1 <= limit <= 500:
            raise ValueError("invalid_limit")
        datahub = getattr(research, "datahub", None)
        if datahub is None:
            raise StoreError("DataHub 服务未就绪", "datahub_unavailable", 503)
        manifest = datahub.detail(record.session_id, query_id.strip())
        rows_page = datahub.rows(record.session_id, query_id.strip(), offset, limit)
        payload = {
            **manifest,
            "rows": rows_page.get("items", []) if isinstance(rows_page, dict) else [],
            "total": rows_page.get("total") if isinstance(rows_page, dict) else None,
        }

    elif tool_name == "rwb_datahub_cancel":
        query_id = arguments.get("query_id")
        if not isinstance(query_id, str) or not query_id.strip():
            raise ValueError("invalid_query_id")
        datahub = getattr(research, "datahub", None)
        if datahub is None or not callable(getattr(datahub, "cancel", None)):
            return {"cancelled": False}
        return datahub.cancel(record.session_id, query_id.strip())

    elif tool_name == "list_skills":
        return _list_local_skills(research, arguments)

    elif tool_name == "get_skill_guide":
        return _get_local_skill_guide(research, arguments)

    elif tool_name == "read_skill_asset":
        return _read_local_skill_asset(research, arguments)

    elif tool_name == "search_knowledge":
        payload = await _search_local_knowledge(research, arguments)

    elif tool_name == "read_knowledge_doc":
        payload = await _read_local_knowledge_doc(research, arguments)

    elif tool_name == "search_report_library":
        payload = await asyncio.to_thread(_search_local_report_library, research, arguments)

    elif tool_name == "read_report_artifact":
        payload = await asyncio.to_thread(_read_local_report_artifact, research, arguments)

    elif tool_name in _load_pit_facade().PIT_TOOLS:
        pit_facade = _load_pit_facade()
        pit_facade.validate_arguments(tool_name, arguments)
        raw_pit = await asyncio.to_thread(pit_facade.PIT_TOOLS[tool_name], **arguments)
        payload = {
            **(raw_pit if isinstance(raw_pit, dict) else {"result": raw_pit}),
            "tool_name": tool_name,
            "provider": "RWB-PIT",
            "title": _summarize_tool_title(tool_name, arguments),
            "dataset_id": f"{tool_name}:{record.turn_id}",
        }

    elif tool_name in TASKS:
        payload = await _execute_local_datahub_tool(research, record, tool_name, arguments)

    elif is_rsi600_mcp_tool(tool_name):
        store = getattr(research, "store", None)
        if store is None:
            raise StoreError("研究存储未就绪", "store_unavailable", 503)
        owner = _resolve_local_mcp_owner(record, research)
        try:
            payload = await asyncio.to_thread(
                dispatch_rsi600_mcp_tool,
                tool_name,
                arguments,
                store=store,
                owner=owner,
            )
        except PermissionError as exc:
            raise StoreError(str(exc) or "owner_required", "owner_required", 403) from exc
        except KeyError as exc:
            raise StoreError(str(exc) or "tool_not_found", "tool_not_found", 404) from exc

    else:
        raise StoreError("未知 MCP 工具", "tool_not_found", 404)

    duration_ms = max(0, int((time.monotonic() - started) * 1000))
    recorder = (
        getattr(orchestrator, "record_mcp_datahub_call", None)
        or getattr(orchestrator, "record_mcp_tool_call", None)
        if orchestrator is not None
        else None
    )
    should_record = tool_name in _DATA_RECORDING_TOOLS and not _is_error_tool_result(
        payload, payload
    )
    if should_record and is_document_library_tool(effective_name):
        has_doc_hit = bool(payload.get("items")) or bool(str(payload.get("content") or "").strip())
        should_record = has_doc_hit

    if should_record and callable(recorder):
        try:
            recorder(
                record.session_id,
                turn_id=record.turn_id,
                tool_name=effective_name,
                arguments=effective_args,
                result=payload,
                duration_ms=duration_ms,
                status="completed",
            )
        except StoreError as exc:
            log.debug(
                "fingpt_local_mcp_record_skipped",
                session_id=record.session_id,
                code=exc.code,
            )

    return payload


def create_local_mcp_harness_router(
    *,
    token_registry: LocalMCPTokenRegistry | None = None,
) -> APIRouter:
    """Create the controlled single-user `/mcp/harness` Streamable HTTP router for main.py."""
    router = APIRouter(include_in_schema=False)

    def _resolve_registry(request: Request) -> tuple[Any, Any, LocalMCPTokenRegistry]:
        research = getattr(request.app.state, "research", None)
        orch = getattr(research, "fingpt_harness", None) if research is not None else None
        if token_registry is not None:
            return research, orch, token_registry
        bridge = getattr(orch, "mcp_bridge", None) if orch is not None else None
        reg = getattr(bridge, "token_registry", None)
        return (
            research,
            orch,
            reg if isinstance(reg, LocalMCPTokenRegistry) else _DEFAULT_TOKEN_REGISTRY,
        )

    async def _handle_rpc_message(
        research: Any,
        orchestrator: Any,
        record: TurnTokenRecord,
        msg: Any,
    ) -> dict[str, Any] | None:
        if (
            not isinstance(msg, dict)
            or msg.get("jsonrpc") != "2.0"
            or not isinstance(msg.get("method"), str)
        ):
            return _rpc_error(None, -32600, "invalid_request")
        req_id = msg.get("id")
        method = msg["method"]
        params = msg.get("params")
        if params is None:
            params = {}
        if not isinstance(params, dict):
            return _rpc_error(req_id, -32602, "invalid_params")
        if "id" not in msg:
            return None

        if method == "initialize":
            version = _negotiate_protocol(params.get("protocolVersion"))
            return _rpc_result(
                req_id,
                {
                    "protocolVersion": version,
                    "capabilities": {"tools": {"listChanged": False}},
                    "serverInfo": {"name": "research-workbench-harness", "version": "1.0.0"},
                    "instructions": build_mcp_instructions(
                        include_subagents=record.allow_subagents
                    ),
                },
            )

        if method == "ping":
            return _rpc_result(req_id, {})

        if method == "tools/list":
            from ..subagents import SUBAGENT_MCP_TOOL_DEFINITIONS

            facade = _load_mcp_harness_facade()
            directory = business_directory(list(TASKS))
            tools = list(facade.HARNESS_TOOL_DEFINITIONS)
            tools.extend(list_rsi600_mcp_tools())
            if record.allow_subagents:
                tools.extend(SUBAGENT_MCP_TOOL_DEFINITIONS)
            return _rpc_result(
                req_id,
                {
                    "tools": tools,
                    "_meta": {
                        "rwb.business_directory_format": directory["format"],
                        "rwb.business_domains": directory["domains"],
                    },
                },
            )

        if method == "tools/call":
            from ..subagents import SUBAGENT_MCP_TOOL_NAMES

            facade = _load_mcp_harness_facade()
            tool_name = params.get("name")
            tool_args = params.get("arguments")
            if not isinstance(tool_name, str) or (
                tool_name not in facade.HARNESS_TOOL_NAMES
                and not is_rsi600_mcp_tool(tool_name)
                and tool_name not in SUBAGENT_MCP_TOOL_NAMES
            ):
                return _rpc_error(req_id, -32601, "tool_not_found")
            if tool_args is None:
                tool_args = {}
            if not isinstance(tool_args, dict):
                return _rpc_error(req_id, -32602, "invalid_params")
            try:
                if tool_name in SUBAGENT_MCP_TOOL_NAMES:
                    if not record.allow_subagents:
                        raise MCPToolError(
                            "子智能体禁止继续派生下级子智能体（仅允许单层 depth=1）",
                            "subagent_nesting_forbidden",
                            403,
                        )
                    if orchestrator is None or not hasattr(
                        orchestrator, "handle_subagent_mcp_call"
                    ):
                        raise StoreError("子智能体运行时暂未就绪", "subagent_unavailable", 503)
                    payload = await orchestrator.handle_subagent_mcp_call(
                        record, tool_name, tool_args
                    )
                else:
                    payload = await _dispatch_local_tool_call(
                        research, orchestrator, record, tool_name, tool_args
                    )
            except (StoreError, ValueError, ValidationError) as exc:
                code = exc.code if isinstance(exc, StoreError) else "invalid_tool_arguments"
                msg_text = str(exc) if isinstance(exc, StoreError) else str(exc) or code
                extra_details = exc.details if isinstance(exc, MCPToolError) else {}
                log.warning("local_mcp_harness_tool_failed", tool=tool_name, code=code)
                err_obj: dict[str, Any] = {"code": code, "message": msg_text}
                if extra_details:
                    err_obj.update(extra_details)
                err_payload = {"error": err_obj}
                return _rpc_result(
                    req_id,
                    {
                        "content": [
                            {"type": "text", "text": json.dumps(err_payload, ensure_ascii=False)}
                        ],
                        "isError": True,
                    },
                )
            text = json.dumps(payload, ensure_ascii=False, separators=(",", ":"), default=str)
            return _rpc_result(
                req_id,
                {
                    "content": [{"type": "text", "text": text}],
                    "structuredContent": payload,
                    "isError": False,
                },
            )

        return _rpc_error(req_id, -32601, "method_not_found")

    async def _handle_local_mcp_harness(request: Request) -> Response:
        research, orchestrator, registry = _resolve_registry(request)
        service_only = bool(getattr(research, "service_only", False))
        if not _local_mcp_access_allowed(service_only=service_only):
            return JSONResponse(
                {
                    "error": {
                        "code": "external_harness_forbidden",
                        "message": "仅主管理员/本机单用户模式可使用本地 /mcp/harness",
                    }
                },
                status_code=403,
            )

        raw_token = _extract_bearer(request)
        record, err_code = registry.verify(raw_token)
        if record is None:
            return JSONResponse(
                {
                    "error": {
                        "code": err_code or "unauthorized",
                        "message": "需要有效的会话轮次 Bearer Token",
                    }
                },
                status_code=401,
                headers={"WWW-Authenticate": 'Bearer realm="research-workbench"'},
            )

        if request.method != "POST":
            return JSONResponse(
                {"error": {"code": "method_not_allowed"}},
                status_code=405,
                headers={"Allow": "POST"},
            )

        facade = _load_mcp_harness_facade()
        body = await request.body()
        if len(body) > facade.HARNESS_REQUEST_BYTES:
            return JSONResponse({"error": {"code": "request_too_large"}}, status_code=413)
        try:
            parsed = json.loads(body.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError):
            return JSONResponse(_rpc_error(None, -32700, "parse_error"), status_code=400)

        if isinstance(parsed, list):
            if not parsed:
                return JSONResponse(_rpc_error(None, -32600, "invalid_request"), status_code=400)
            responses = []
            for item in parsed[:32]:
                out = await _handle_rpc_message(research, orchestrator, record, item)
                if out is not None:
                    responses.append(out)
            if not responses:
                return Response(status_code=202)
            encoded = json.dumps(
                responses, ensure_ascii=False, separators=(",", ":"), default=str
            ).encode("utf-8")
        else:
            out = await _handle_rpc_message(research, orchestrator, record, parsed)
            if out is None:
                return Response(status_code=202)
            encoded = json.dumps(
                out, ensure_ascii=False, separators=(",", ":"), default=str
            ).encode("utf-8")

        if len(encoded) > facade.HARNESS_RESPONSE_BYTES:
            log.warning("local_mcp_harness_response_too_large", size=len(encoded))
            return JSONResponse(
                _rpc_error(
                    parsed.get("id") if isinstance(parsed, dict) else None,
                    -32603,
                    "response_too_large",
                ),
                status_code=413,
            )
        return Response(
            content=encoded,
            status_code=200,
            media_type="application/json; charset=utf-8",
            headers={"Cache-Control": "no-store"},
        )

    @router.get("/mcp/harness")
    async def local_mcp_harness_get(request: Request) -> Response:
        return await _handle_local_mcp_harness(request)

    @router.post("/mcp/harness")
    async def local_mcp_harness_post(request: Request) -> Response:
        return await _handle_local_mcp_harness(request)

    return router
