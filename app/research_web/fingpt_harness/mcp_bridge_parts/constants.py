"""Shared constants, error types, tool classifiers, and lazy facade loaders for MCP harness bridge."""

from __future__ import annotations

import re
from typing import Any

from ...datahub.task_contracts import TASKS
from ...store import StoreError

HARNESS_PATH = "/mcp/harness"
MCP_SERVER_NAME = "rwb-datahub"
MCP_TOKEN_ENV_VAR = "RWB_MCP_HARNESS_TOKEN"
DEFAULT_TURN_TOKEN_TTL_SECONDS = 1800.0
_TURN_TOKEN_PREFIX = "rwb_turn_"

_PIT_TOOL_NAMES = frozenset(
    {
        "rwb_pit_allocate",
        "rwb_pit_diagnose_stock",
        "rwb_pit_query_stock_waves",
        "rwb_pit_pattern_probabilities",
        "rwb_pit_industry_cycles",
        "rwb_pit_wisdom_audit",
        "rwb_pit_dynamic_frameworks",
        "rwb_pit_quant_factors",
    }
)

META_EXCLUDED_TOOLS = frozenset(
    {
        "rwb_datahub_browse_domains",
        "rwb_datahub_describe_tool",
        "rwb_datahub_catalog",
        "list_mcp_resources",
        "list_mcp_resource_templates",
        "read_mcp_resource",
        "list_skills",
        "get_skill_guide",
        "read_skill_asset",
        "tool_search",
    }
)

DOCUMENT_LIBRARY_TOOLS = frozenset(
    {
        "search_knowledge",
        "read_knowledge_doc",
        "search_report_library",
        "read_report_artifact",
    }
)

_DATAHUB_TOOL_NAMES = (
    frozenset(TASKS.keys())
    | _PIT_TOOL_NAMES
    | frozenset(
        {
            "rwb_datahub_browse_domains",
            "rwb_datahub_describe_tool",
            "rwb_datahub_catalog",
            "rwb_datahub_execute_tool",
            "rwb_datahub_status",
            "rwb_datahub_cancel",
            "list_skills",
            "get_skill_guide",
            "read_skill_asset",
        }
    )
)

_DATA_RECORDING_TOOLS = (
    frozenset(TASKS.keys())
    | _PIT_TOOL_NAMES
    | frozenset({"rwb_datahub_execute_tool", "rwb_datahub_status"})
    | DOCUMENT_LIBRARY_TOOLS
)

_SKILL_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,99}\Z", re.ASCII)
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x1f\x7f]")


class MCPToolError(StoreError):
    """Structured MCP tool error carrying actionable field/schema/fallback details."""

    def __init__(
        self,
        message: str,
        code: str = "invalid_tool_arguments",
        status: int = 400,
        *,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message, code, status)
        self.details = dict(details or {})


def validate_skill_asset_path(raw_path: Any) -> str:
    """Strictly validate a relative POSIX companion asset path inside a skill package."""
    if not isinstance(raw_path, str):
        raise MCPToolError(
            "asset_path 必须是非空相对路径字符串",
            "invalid_asset_path",
            422,
        )
    cleaned = raw_path.strip()
    if not cleaned or len(cleaned) > 260:
        raise MCPToolError(
            "asset_path 不能为空且长度不得超过 260 个字符",
            "invalid_asset_path",
            422,
        )
    if "\\" in cleaned or cleaned.startswith("/") or cleaned.endswith("/"):
        raise MCPToolError(
            "asset_path 必须是相对 POSIX 路径，禁止绝对路径或反斜杠",
            "invalid_asset_path",
            422,
        )
    if _CONTROL_CHAR_RE.search(cleaned):
        raise MCPToolError(
            "asset_path 包含非法控制字符",
            "invalid_asset_path",
            422,
        )
    parts = cleaned.split("/")
    if ":" in parts[0]:
        raise MCPToolError(
            "asset_path 禁止包含驱动器前缀或协议头",
            "invalid_asset_path",
            422,
        )
    for seg in parts:
        if not seg or seg in {".", ".."}:
            raise MCPToolError(
                "asset_path 禁止包含 '..'、'.' 或空路径段（路径穿越已拦截）",
                "invalid_asset_path",
                422,
            )
    return "/".join(parts)


def _load_mcp_harness_facade() -> Any:
    """Lazy-load mcp_facade.harness so importing main.py on Windows never triggers mcp.server.stdio (fcntl)."""
    from ...mcp_facade import harness as mcp_harness_facade

    return mcp_harness_facade


def _load_pit_facade() -> Any:
    from ...mcp_facade import pit_routes as mcp_pit_routes

    return mcp_pit_routes


def _load_conditional_default_fields() -> dict[str, Any]:
    from ...mcp_facade.tools import CONDITIONAL_DEFAULT_FIELDS

    return CONDITIONAL_DEFAULT_FIELDS


_WEB_TOOL_PATTERN = re.compile(
    r"(?:^|[._:/-])(web_search|websearch|web_fetch|webfetch|search_web|read_url|google_search|bing_search|tavily|bocha)(?:$|[._:/-])",
    re.IGNORECASE,
)
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s\"'<>)\]]+")


_MACRO_TOOL_NAMES = frozenset(
    {
        "get_economic_series",
        "get_economic_calendar",
        "get_public_macro_series",
        "get_commodity_series",
        "get_macro_indicators",
        "get_china_macro",
        "get_global_macro",
    }
)
_MARKET_ARG_KEYS = (
    "asset",
    "assets",
    "windcode",
    "symbol",
    "symbols",
    "ticker",
    "stock_code",
    "secid",
    "code",
    "codes",
    "index",
    "indexes",
)


def is_meta_discovery_tool(tool_name: str | None) -> bool:
    if not tool_name:
        return False
    return canonical_tool_name(tool_name).lower() in META_EXCLUDED_TOOLS


def is_document_library_tool(tool_name: str | None) -> bool:
    if not tool_name:
        return False
    return canonical_tool_name(tool_name) in DOCUMENT_LIBRARY_TOOLS


def is_datahub_tool(tool_name: str | None) -> bool:
    if not tool_name:
        return False
    if is_document_library_tool(tool_name):
        return False
    cleaned = str(tool_name).strip()
    if cleaned in _DATAHUB_TOOL_NAMES:
        return True
    low = cleaned.lower()
    if low.startswith(("mcp__rwb", "rwb_datahub_", "rwb_pit_", "rwb-datahub")):
        return True
    if "__" in cleaned:
        tail = cleaned.rsplit("__", 1)[-1]
        if tail in _DATAHUB_TOOL_NAMES:
            return True
    return False


def is_web_search_tool(tool_name: str | None) -> bool:
    if not tool_name:
        return False
    if (
        is_datahub_tool(tool_name)
        or is_document_library_tool(tool_name)
        or is_meta_discovery_tool(tool_name)
    ):
        return False
    return bool(_WEB_TOOL_PATTERN.search(str(tool_name).strip()))


def canonical_tool_name(tool_name: str | None) -> str:
    cleaned = str(tool_name or "").strip()
    if "__" in cleaned:
        return cleaned.rsplit("__", 1)[-1]
    return cleaned


def unwrap_execute_tool_name(
    tool_name: str | None,
    arguments: Any = None,
    parsed_result: Any = None,
) -> tuple[str, dict[str, Any]]:
    """Unwrap rwb_datahub_execute_tool(tool_name=..., arguments=...) to the real business tool."""
    canon = canonical_tool_name(tool_name)
    args_dict = dict(arguments) if isinstance(arguments, dict) else {}
    if canon != "rwb_datahub_execute_tool":
        return canon, args_dict
    inner = args_dict.get("tool_name")
    if (not isinstance(inner, str) or not inner.strip()) and isinstance(parsed_result, dict):
        candidate = parsed_result.get("inner_tool_name") or parsed_result.get("tool_name")
        if isinstance(candidate, str) and candidate.strip() and candidate != canon:
            inner = candidate
    inner_name = str(inner).strip() if isinstance(inner, str) and inner.strip() else canon
    inner_args = args_dict.get("arguments")
    return inner_name, dict(inner_args) if isinstance(inner_args, dict) else {}


def _summarize_tool_title(tool_name: str, arguments: dict[str, Any]) -> str:
    primary = (
        arguments.get("windcode")
        or arguments.get("symbol")
        or arguments.get("asset")
        or arguments.get("assets")
        or arguments.get("symbols")
        or arguments.get("query")
        or arguments.get("keyword")
        or arguments.get("index_set")
        or arguments.get("index")
        or arguments.get("indexes")
        or arguments.get("code")
        or arguments.get("codes")
        or arguments.get("dataset")
        or arguments.get("board_type")
        or arguments.get("board")
        or arguments.get("feed")
        or arguments.get("scope")
        or arguments.get("view")
        or arguments.get("article_id")
        or ""
    )
    if isinstance(primary, list):
        primary = ", ".join(str(x) for x in primary[:3] if str(x).strip())
    clean_hint = str(primary).strip()[:64]
    secondary_raw = arguments.get("dataset") or arguments.get("board_type") or ""
    secondary = str(secondary_raw).strip()[:32]
    if (
        clean_hint
        and secondary
        and secondary.lower() != clean_hint.lower()
        and secondary.lower() not in clean_hint.lower()
    ):
        clean_hint = f"{clean_hint} · {secondary}"[:64]
    return f"DataHub · {tool_name} ({clean_hint})" if clean_hint else f"DataHub · {tool_name}"
