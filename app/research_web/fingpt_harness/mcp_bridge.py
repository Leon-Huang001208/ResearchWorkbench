"""Per-turn scoped /mcp/harness config generator, local token-gated MCP endpoint, and Host-side DataHub recorder."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import io
import json
import os
import re
import secrets
import tempfile
import threading
import time
import xml.etree.ElementTree as ET
import zipfile
from collections.abc import Callable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4
from zoneinfo import ZoneInfo

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from core.observability import get_logger

from ..datahub.contracts import foreign_equity
from ..datahub.task_contracts import (
    TASKS,
    browse_business_domains,
    business_directory,
    business_query,
    describe_business_tool,
)
from ..store import StoreError
from ..tenant_policy import enabled as tenant_mode_enabled
from .events import HarnessRuntimeError, append_source, sanitize_url, utc_now_iso
from .library_picker import FinGPTLibraryPicker

log = get_logger(__name__)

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
    from ..mcp_facade import harness as mcp_harness_facade

    return mcp_harness_facade


def _load_pit_facade() -> Any:
    from ..mcp_facade import pit_routes as mcp_pit_routes

    return mcp_pit_routes


def _load_conditional_default_fields() -> dict[str, Any]:
    from ..mcp_facade.tools import CONDITIONAL_DEFAULT_FIELDS

    return CONDITIONAL_DEFAULT_FIELDS


_WEB_TOOL_PATTERN = re.compile(
    r"(?:^|[._:/-])(web_search|websearch|web_fetch|webfetch|search_web|read_url|google_search|bing_search|tavily|bocha)(?:$|[._:/-])",
    re.IGNORECASE,
)
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s\"'<>)\]]+")
_LOCAL_OBSERVED_ORIGIN_LOCK = threading.RLock()
_LOCAL_OBSERVED_ORIGIN: str | None = None


def set_observed_local_origin(origin: str | None) -> None:
    """Record the active loopback origin (e.g. http://127.0.0.1:18088) observed by single-user main.py."""
    global _LOCAL_OBSERVED_ORIGIN
    if not isinstance(origin, str) or not origin.strip():
        return
    parsed = urlsplit(origin.strip())
    if parsed.scheme != "http" or parsed.hostname not in {"127.0.0.1", "localhost"}:
        return
    if parsed.port is None or not 1 <= parsed.port <= 65535:
        return
    normalized = f"http://127.0.0.1:{parsed.port}"
    with _LOCAL_OBSERVED_ORIGIN_LOCK:
        _LOCAL_OBSERVED_ORIGIN = normalized


def get_observed_local_origin() -> str | None:
    with _LOCAL_OBSERVED_ORIGIN_LOCK:
        return _LOCAL_OBSERVED_ORIGIN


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


@dataclass(frozen=True)
class TurnTokenRecord:
    """Short-lived, per-turn in-memory authorization record for local /mcp/harness."""

    token_hash: str
    session_id: str
    turn_id: str
    harness_id: str
    as_of: str | None
    issued_at: float
    expires_at: float
    expires_at_mono: float


class LocalMCPTokenRegistry:
    """Thread-safe in-memory store for short-lived per-turn bearer tokens (hashed at rest)."""

    def __init__(self, *, default_ttl_seconds: float = DEFAULT_TURN_TOKEN_TTL_SECONDS) -> None:
        self._lock = threading.RLock()
        self._default_ttl_seconds = max(5.0, float(default_ttl_seconds))
        self._tokens: dict[str, TurnTokenRecord] = {}

    @staticmethod
    def _hash(raw_token: str) -> str:
        return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()

    def _prune_expired_locked(self, now_mono: float, now_wall: float) -> None:
        expired = [
            key
            for key, rec in self._tokens.items()
            if now_mono >= rec.expires_at_mono or now_wall >= rec.expires_at
        ]
        for key in expired:
            self._tokens.pop(key, None)

    def issue(
        self,
        *,
        session_id: str,
        turn_id: str,
        harness_id: str,
        as_of: str | None = None,
        ttl_seconds: float | None = None,
        raw_token: str | None = None,
    ) -> tuple[str, TurnTokenRecord]:
        token = (
            raw_token.strip()
            if isinstance(raw_token, str) and raw_token.strip()
            else f"{_TURN_TOKEN_PREFIX}{secrets.token_urlsafe(32)}"
        )
        ttl = self._default_ttl_seconds if ttl_seconds is None else max(0.05, float(ttl_seconds))
        now_wall = time.time()
        now_mono = time.monotonic()
        digest = self._hash(token)
        rec = TurnTokenRecord(
            token_hash=digest,
            session_id=session_id,
            turn_id=turn_id,
            harness_id=harness_id,
            as_of=str(as_of) if as_of else None,
            issued_at=now_wall,
            expires_at=now_wall + ttl,
            expires_at_mono=now_mono + ttl,
        )
        with self._lock:
            self._prune_expired_locked(now_mono, now_wall)
            self._tokens[digest] = rec
        return token, rec

    def verify(self, raw_token: str | None) -> tuple[TurnTokenRecord | None, str | None]:
        """Verify bearer token. Returns (record, None) or (None, error_code)."""
        if not isinstance(raw_token, str) or not raw_token.strip():
            return None, "unauthorized"
        cleaned = raw_token.strip()
        if len(cleaned) > 512 or any(ord(ch) < 33 or ord(ch) == 127 for ch in cleaned):
            return None, "invalid_mcp_token"
        digest = self._hash(cleaned)
        now_wall = time.time()
        now_mono = time.monotonic()
        with self._lock:
            rec = self._tokens.get(digest)
            if rec is None or not hmac.compare_digest(rec.token_hash, digest):
                return None, "invalid_mcp_token"
            if now_mono >= rec.expires_at_mono or now_wall >= rec.expires_at:
                self._tokens.pop(digest, None)
                return None, "expired_mcp_token"
            return rec, None

    def revoke(self, raw_token: str | None) -> bool:
        if not isinstance(raw_token, str) or not raw_token.strip():
            return False
        digest = self._hash(raw_token.strip())
        with self._lock:
            return self._tokens.pop(digest, None) is not None

    def revoke_turn(self, session_id: str, turn_id: str) -> int:
        with self._lock:
            to_drop = [
                key
                for key, rec in self._tokens.items()
                if rec.session_id == session_id and rec.turn_id == turn_id
            ]
            for key in to_drop:
                self._tokens.pop(key, None)
            return len(to_drop)

    def active_count(self) -> int:
        now_wall = time.time()
        now_mono = time.monotonic()
        with self._lock:
            self._prune_expired_locked(now_mono, now_wall)
            return len(self._tokens)


_DEFAULT_TOKEN_REGISTRY = LocalMCPTokenRegistry()


def default_token_registry() -> LocalMCPTokenRegistry:
    return _DEFAULT_TOKEN_REGISTRY


@dataclass(frozen=True)
class TurnMCPConfig:
    """Scoped per-turn /mcp/harness connection config for an external harness process."""

    server_name: str
    url: str
    headers: dict[str, str]
    config_path: Path | None
    env: dict[str, str] = field(default_factory=dict)
    codex_config_args: list[str] = field(default_factory=list)
    enabled: bool = True
    _revoke_callback: Callable[[], None] | None = field(default=None, repr=False, compare=False)

    def cleanup(self) -> None:
        if callable(self._revoke_callback):
            try:
                self._revoke_callback()
            except Exception as exc:  # noqa: BLE001 - cleanup must not fail turn shutdown
                log.warning("fingpt_mcp_token_revoke_failed", error_type=type(exc).__name__)
        if self.config_path is not None:
            try:
                self.config_path.unlink(missing_ok=True)
            except OSError:
                log.warning("fingpt_mcp_config_cleanup_failed")


class HarnessMCPBridge:
    """Generates scoped /mcp/harness configs and intercepts/records DataHub vs Web sources."""

    def __init__(
        self,
        *,
        origin: str | None = None,
        token_provider=None,
        token_registry: LocalMCPTokenRegistry | None = None,
        token_ttl_seconds: float = DEFAULT_TURN_TOKEN_TTL_SECONDS,
    ) -> None:
        self._origin = origin
        self._token_provider = token_provider
        self.token_registry = token_registry or _DEFAULT_TOKEN_REGISTRY
        self._token_ttl_seconds = max(5.0, float(token_ttl_seconds))

    def resolve_endpoint_url(self) -> str:
        origin = (
            self._origin
            or os.environ.get("RESEARCH_WEB_MCP_HARNESS_ORIGIN")
            or os.environ.get("RESEARCH_WEB_INTERNAL_URL")
            or ""
        ).strip()
        if not origin:
            for port_env in ("RWB_DEV_PREVIEW_WEB_PORT", "RESEARCH_WEB_PORT"):
                raw_port = (os.environ.get(port_env) or "").strip()
                if raw_port.isdigit() and 1 <= int(raw_port) <= 65535:
                    origin = f"http://127.0.0.1:{int(raw_port)}"
                    break
        if not origin:
            origin = get_observed_local_origin() or "http://127.0.0.1:8088"
        origin = origin.rstrip("/")
        if origin.endswith(HARNESS_PATH):
            return origin
        return f"{origin}{HARNESS_PATH}"

    def resolve_scoped_token(self, session_id: str, turn_id: str) -> str:
        if callable(self._token_provider):
            try:
                provided = self._token_provider(session_id, turn_id)
                if isinstance(provided, str) and provided.strip():
                    return provided.strip()
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "fingpt_mcp_token_provider_failed",
                    session_id=session_id,
                    error_type=type(exc).__name__,
                )
        return (os.environ.get("RWB_MCP_HARNESS_TOKEN") or "").strip()

    def prepare_turn_config(
        self,
        *,
        session_root: Path,
        session_id: str,
        turn_id: str,
        harness_id: str,
        as_of: str | None = None,
    ) -> TurnMCPConfig:
        """Write a private 0600 per-turn MCP config inside .control/ and bind a short-lived token."""
        url = self.resolve_endpoint_url()
        external_token = self.resolve_scoped_token(session_id, turn_id)
        if external_token:
            token, _rec = self.token_registry.issue(
                session_id=session_id,
                turn_id=turn_id,
                harness_id=harness_id,
                as_of=as_of,
                ttl_seconds=self._token_ttl_seconds,
                raw_token=external_token,
            )
        else:
            token, _rec = self.token_registry.issue(
                session_id=session_id,
                turn_id=turn_id,
                harness_id=harness_id,
                as_of=as_of,
                ttl_seconds=self._token_ttl_seconds,
            )

        def _revoke() -> None:
            self.token_registry.revoke(token)

        headers: dict[str, str] = {
            "X-RWB-Client": harness_id,
            "X-RWB-Session-Id": session_id,
            "X-RWB-Turn-Id": turn_id,
        }
        if as_of:
            headers["X-RWB-As-Of"] = str(as_of)

        file_headers = dict(headers)
        if token:
            file_headers["Authorization"] = f"Bearer {token}"

        mcp_doc = {
            "mcpServers": {
                MCP_SERVER_NAME: {
                    "type": "http",
                    "url": url,
                    "headers": file_headers,
                }
            }
        }

        control_dir = session_root / ".control"
        control_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
        fd, tmp_name = tempfile.mkstemp(
            prefix=f"mcp-{turn_id[:16]}-",
            suffix=".json",
            dir=control_dir,
        )
        config_path = Path(tmp_name)
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as stream:
                json.dump(mcp_doc, stream, ensure_ascii=False, indent=2)
                stream.flush()
            os.chmod(config_path, 0o600)
        except OSError as exc:
            config_path.unlink(missing_ok=True)
            log.warning("fingpt_mcp_config_write_failed", error_type=type(exc).__name__)
            config_path = None

        env: dict[str, str] = {
            "RWB_MCP_HARNESS_URL": url,
            "RWB_SESSION_ID": session_id,
            "RWB_TURN_ID": turn_id,
        }
        if as_of:
            env["RWB_RESEARCH_AS_OF"] = str(as_of)
        if token:
            env[MCP_TOKEN_ENV_VAR] = token

        # For Codex CLI, pass URL and bearer_token_env_var via -c so tokens never appear in ps argv.
        codex_args: list[str] = [
            "-c",
            f'mcp_servers.rwb_datahub.url="{url}"',
        ]
        if token:
            codex_args.extend(
                [
                    "-c",
                    f'mcp_servers.rwb_datahub.bearer_token_env_var="{MCP_TOKEN_ENV_VAR}"',
                ]
            )

        return TurnMCPConfig(
            server_name=MCP_SERVER_NAME,
            url=url,
            headers=headers,
            config_path=config_path,
            env=env,
            codex_config_args=codex_args,
            enabled=True,
            _revoke_callback=_revoke,
        )


def _try_parse_json(raw: Any) -> Any:
    if isinstance(raw, (dict, list)):
        return raw
    if not isinstance(raw, str):
        return None
    stripped = raw.strip()
    if not stripped or stripped[0] not in "{[":
        return None
    try:
        return json.loads(stripped)
    except ValueError:
        return None


def _unwrap_mcp_payload(parsed: Any) -> Any:
    """Unwrap MCP CallToolResult envelopes (`structuredContent`/`structured_content`/`content[].text`)."""
    if not isinstance(parsed, dict):
        return parsed
    for key in ("structuredContent", "structured_content"):
        inner = parsed.get(key)
        if isinstance(inner, (dict, list)) and inner:
            return inner
    content = parsed.get("content")
    if isinstance(content, list) and content:
        for block in content:
            if not isinstance(block, dict):
                continue
            if block.get("type") == "text" and isinstance(block.get("text"), str):
                inner = _try_parse_json(block["text"])
                if inner is not None:
                    return inner
    return parsed


def _build_datahub_excerpt(rec: dict[str, Any]) -> str | None:
    excerpt = rec.get("summary") or rec.get("excerpt")
    if isinstance(excerpt, str) and excerpt.strip():
        return excerpt.strip()
    parts: list[str] = []
    row_count = rec.get("row_count")
    if isinstance(row_count, int):
        parts.append(f"返回 {row_count} 条 DataHub 记录")
    cols = rec.get("columns")
    if isinstance(cols, list) and cols:
        col_names = [str(c) for c in cols[:8] if str(c).strip()]
        if col_names:
            parts.append("字段: " + ", ".join(col_names))
    if not parts and isinstance(rec.get("sample"), list) and rec["sample"]:
        first = rec["sample"][0]
        if isinstance(first, dict):
            col_names = [str(k) for k in list(first.keys())[:8]]
            parts.append(f"样例 {len(rec['sample'])} 条 · 字段: {', '.join(col_names)}")
    return " · ".join(parts) if parts else None


def _is_error_tool_result(result: Any, parsed: Any) -> bool:
    """Return True when a tool call failed, returned an error envelope, or is unconfigured."""
    if isinstance(result, dict):
        if result.get("isError") is True or result.get("is_error") is True:
            return True
        if result.get("error") and not result.get("rows") and not result.get("items"):
            return True
    if not isinstance(parsed, dict):
        return False
    if parsed.get("isError") is True or parsed.get("is_error") is True:
        return True
    if parsed.get("error"):
        return True
    status_low = str(parsed.get("status") or "").strip().lower()
    if status_low in {"error", "failed", "unconfigured", "unavailable", "quiet_hours"}:
        return True
    if parsed.get("available") is False and not parsed.get("items") and not parsed.get("content"):
        return True
    if parsed.get("error_code") and parsed.get("data_success") is not True:
        return True
    return bool(
        parsed.get("data_success") is False
        and not parsed.get("rows")
        and not parsed.get("sample")
        and not parsed.get("items")
    )


def _extract_document_sources(
    ledger: dict[str, Any],
    *,
    turn_id: str,
    tool_name: str,
    parsed: Any,
) -> list[dict[str, Any]]:
    """Record Knowledge Base / Report Library hits into the ledger as source_kind='document'."""
    if not isinstance(parsed, dict):
        return []
    added: list[dict[str, Any]] = []
    is_knowledge = tool_name in {"search_knowledge", "read_knowledge_doc"}
    default_provider = "知识库" if is_knowledge else "内部研报库"

    if tool_name in {"search_knowledge", "search_report_library"}:
        raw_items = parsed.get("items")
        if not isinstance(raw_items, list) or not raw_items:
            return []
        for entry in raw_items[:10]:
            if not isinstance(entry, dict):
                continue
            title = str(
                entry.get("title") or entry.get("source_id") or entry.get("doc_id") or ""
            ).strip()
            if not title:
                continue
            provider = str(entry.get("kb_name") or default_provider).strip() or default_provider
            as_of = entry.get("period_label") or entry.get("updated_at")
            excerpt = str(entry.get("excerpt") or "").strip() or None
            added.append(
                append_source(
                    ledger,
                    turn_id=turn_id,
                    source_kind="document",
                    title=title,
                    provider=provider,
                    as_of=str(as_of) if as_of else None,
                    excerpt=excerpt[:240] if excerpt else None,
                )
            )
        return added

    content = str(parsed.get("content") or "").strip()
    if not content:
        return []
    title = str(
        parsed.get("title")
        or parsed.get("filename")
        or parsed.get("doc_id")
        or parsed.get("run_id")
        or default_provider
    ).strip()
    added.append(
        append_source(
            ledger,
            turn_id=turn_id,
            source_kind="document",
            title=title,
            provider=default_provider,
            as_of=str(parsed.get("version")) if parsed.get("version") else None,
            excerpt=content[:240],
        )
    )
    return added


def extract_sources_from_tool_result(
    ledger: dict[str, Any],
    *,
    turn_id: str,
    tool_name: str,
    arguments: Any = None,
    result: Any = None,
) -> list[dict[str, Any]]:
    """Extract and record DataHub vs Web vs Document sources from a tool result."""
    added: list[dict[str, Any]] = []
    raw_parsed = _try_parse_json(result)
    parsed = _unwrap_mcp_payload(raw_parsed)

    effective_tool, effective_args = unwrap_execute_tool_name(tool_name, arguments, parsed)
    if is_meta_discovery_tool(tool_name) or is_meta_discovery_tool(effective_tool):
        return added
    if _is_error_tool_result(result, parsed) or _is_error_tool_result(raw_parsed, raw_parsed):
        return added

    if is_document_library_tool(effective_tool):
        return _extract_document_sources(
            ledger,
            turn_id=turn_id,
            tool_name=effective_tool,
            parsed=parsed,
        )

    has_dataset_payload = isinstance(parsed, dict) and bool(parsed.get("dataset_id"))
    if is_datahub_tool(effective_tool) or (
        not is_web_search_tool(effective_tool) and has_dataset_payload
    ):
        canon = effective_tool
        records = (
            parsed if isinstance(parsed, list) else ([parsed] if isinstance(parsed, dict) else [])
        )
        for rec in records:
            if not isinstance(rec, dict):
                continue
            dataset_id = (
                rec.get("dataset_id")
                or rec.get("query_id")
                or (rec.get("meta") or {}).get("dataset_id")
                if isinstance(rec.get("meta"), dict)
                else rec.get("dataset_id") or rec.get("query_id")
            )
            provider = str(
                rec.get("provider")
                or rec.get("source")
                or (rec.get("meta") or {}).get("provider", "")
                if isinstance(rec.get("meta"), dict)
                else rec.get("provider") or rec.get("source") or "DataHub"
            )
            as_of = rec.get("as_of") or rec.get("retrieved_at") or rec.get("trade_date")
            rec_rows = rec.get("rows")
            single_notice_title = ""
            if (
                isinstance(rec_rows, list)
                and len(rec_rows) == 1
                and isinstance(rec_rows[0], dict)
                and isinstance(rec_rows[0].get("notice_title"), str)
            ):
                single_notice_title = rec_rows[0]["notice_title"].strip()
            title = str(
                rec.get("title")
                or rec.get("name")
                or (
                    f"DataHub · {canon} ({single_notice_title[:36]})"
                    if single_notice_title
                    else _summarize_tool_title(canon, effective_args)
                )
            )
            excerpt = _build_datahub_excerpt(rec)
            pmeta = (
                rec.get("provider_metadata")
                if isinstance(rec.get("provider_metadata"), dict)
                else {}
            )
            local_lake_hit = bool(
                rec.get("unified_lake_hit")
                or rec.get("local_store_hit")
                or rec.get("warehouse_hit")
                or pmeta.get("unified_lake_hit")
                or pmeta.get("local_store_hit")
                or pmeta.get("warehouse_hit")
                or pmeta.get("local_store_stitched")
            )
            added.append(
                append_source(
                    ledger,
                    turn_id=turn_id,
                    source_kind="datahub",
                    title=title,
                    provider=provider or "DataHub",
                    dataset_id=str(dataset_id) if dataset_id else f"{canon}:{turn_id}",
                    as_of=str(as_of) if as_of else None,
                    excerpt=str(excerpt) if excerpt else None,
                    local_lake_hit=local_lake_hit,
                )
            )
        if not added:
            args_dict = effective_args
            title = _summarize_tool_title(canon, args_dict)
            added.append(
                append_source(
                    ledger,
                    turn_id=turn_id,
                    source_kind="datahub",
                    title=title,
                    provider="DataHub",
                    dataset_id=f"{canon}:{turn_id}",
                    as_of=str(args_dict.get("as_of")) if args_dict.get("as_of") else None,
                    excerpt=(
                        str(result)[:240] if isinstance(result, str) and result.strip() else None
                    ),
                )
            )
        return added

    if is_web_search_tool(effective_tool):
        items: list[dict[str, Any]] = []
        if isinstance(parsed, dict):
            for key in ("results", "items", "sources", "citations", "links"):
                if isinstance(parsed.get(key), list):
                    items.extend(x for x in parsed[key] if isinstance(x, dict))
            if not items and parsed.get("url"):
                items.append(parsed)
        elif isinstance(parsed, list):
            items.extend(x for x in parsed if isinstance(x, dict))

        for entry in items[:15]:
            url = sanitize_url(entry.get("url") or entry.get("href") or entry.get("link"))
            if not url:
                continue
            added.append(
                append_source(
                    ledger,
                    turn_id=turn_id,
                    source_kind="web",
                    title=str(entry.get("title") or entry.get("name") or url),
                    provider=str(entry.get("source") or entry.get("domain") or "外部网页"),
                    url=url,
                    accessed_at=str(entry.get("accessed_at") or utc_now_iso()),
                    excerpt=str(
                        entry.get("snippet") or entry.get("excerpt") or entry.get("summary") or ""
                    )
                    or None,
                )
            )

        if not added and isinstance(result, str):
            for match in _URL_IN_TEXT_RE.findall(result)[:8]:
                url = sanitize_url(match.rstrip(".,;)"))
                if not url:
                    continue
                added.append(
                    append_source(
                        ledger,
                        turn_id=turn_id,
                        source_kind="web",
                        title=url,
                        provider="外部网页",
                        url=url,
                        accessed_at=utc_now_iso(),
                    )
                )
        return added

    return added


# ---------------------------------------------------------------------------
# Controlled Single-User Local `/mcp/harness` Streamable HTTP Endpoint
# ---------------------------------------------------------------------------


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


_BUSINESS_VALUE_ERROR_HINTS: dict[str, str] = {
    "invalid_date_range": (
        "日期区间无效（start_date 晚于 end_date，或超出数据源支持的历史窗口）。"
        "请使用 YYYY-MM-DD 格式并确保 start_date <= end_date，或缩短区间/改用其他周期与工具。"
    ),
    "calendar_dates_required": (
        "当前日历 scope（forexfactory）必须同时提供 start_date 和 end_date（YYYY-MM-DD，间隔不超过 30 天）；"
        "或改用 scope='china_calendar' / 'trading_economics' / 'official_schedule'。"
    ),
    "workload_too_large": (
        "单次查询时间跨度或工作量超出上限（例如超过 30 天），请缩短 start_date 到 end_date 的跨度后重试。"
    ),
    "conflicting_asset_identity": (
        "asset / index 与 windcode 字段互相冲突，请只提供其中一个标准证券代码（如 600519.SH 或 000300.SH）。"
    ),
    "directory_only_index": (
        "当前指数代码仅用于目录查询（.HSID），不支持直接拉取行情，请先用 search_assets 检索可交易指数代码。"
    ),
    "transcript_asset_required": (
        "使用公开纪要源时必须提供明确标的 asset（例如美股/港股代码），请补充 asset 字段后重试。"
    ),
    "public_transcript_filter_unsupported": (
        "公开纪要源不支持 query / start_date / end_date / report_id 过滤，请仅传 asset 与 limit。"
    ),
    "daily_history_requires_prior_session": (
        "历史日线 end_date 不能为标的所在市场当地当日（A股按北京时间、港股按香港时间、美股按美东时间）；"
        "请将 end_date 改为前一交易日/前一天，或改用 get_stock_quote 获取最新行情。"
    ),
    "future_provider_date": (
        "end_date 晚于标的所在市场当前日期（美股按美东时区计算），请调小 end_date 后重试。"
    ),
    "unsupported_overseas_adjustment": (
        "港股与美股历史 K 线仅支持 adjustment='none'（不复权），请改传 adjustment='none'。"
    ),
    "unsupported_cn_financial_dataset": (
        "A 股财务接口不支持 dataset='balance_sheet' 或 'ratios'；"
        "请改用 dataset='financial_highlights'（主要财务摘要，禁传 period/periods）、"
        "'income_statement'（利润表）、'indicators'（多期财务指标）或单期 'cash_flow'/'profitability'。"
    ),
    "financial_period_required": (
        "A 股 dataset='profitability' 或 'cash_flow' 必须传入单元素报告期列表，例如 periods=['2026-09-30']（不可传整数或多个报告期）。"
    ),
    "financial_period_limit": (
        "periods 数量超出限制：A 股 income_statement 最多 8 期，港美股须为 1–20 的整数。"
    ),
    "stock_tool_parameter_mismatch": (
        "存在互斥参数组合：financial_highlights 禁传 period/periods；"
        "get_stock_kline 在 view='history' 日线模式下禁传 count；page 仅 financial_highlights 可传。"
    ),
    "invalid_index_identity": (
        "指数代码不受支持或缺少交易所后缀：沪深指数须用 000xxx.SH / 93xxxx.SH / 399xxx.SZ / 899xxx.BJ，"
        "全球指数用 SP500 / NASDAQ / HSI 等；980xxx 等国证指数请先调 search_assets 或改用中证行业指数/ETF。"
    ),
    "overseas_stock_daily_only": (
        "港美股 K 线仅支持日频（daily），且不支持 aftime / issusp / afdate / count 字段。"
    ),
    "invalid_asset": (
        "证券代码格式无效，请使用标准带后缀代码（如 600519.SH、00700.HK、NVDA.US），或先调用 search_assets 检索。"
    ),
}

_CN_BARE_CODE_SUFFIX_RE = re.compile(r"^([0-9]{6})\.(?:SH|SZ|BJ)$", re.IGNORECASE)
_CN_BARE_INDEX_SH_RE = re.compile(r"^(?:000[0-9]{3}|93[0-9]{4})$")
_CN_BARE_INDEX_SZ_RE = re.compile(r"^399[0-9]{3}$")
_CN_BARE_INDEX_BJ_RE = re.compile(r"^899[0-9]{3}$")


def _normalize_harness_business_args(
    tool_name: str,
    cleaned: dict[str, Any],
) -> list[str]:
    """Safely normalize common cross-market LLM parameter slips on Harness MCP calls."""
    applied: list[str] = []

    if tool_name == "get_intel_feed":
        raw_code = cleaned.get("code")
        if isinstance(raw_code, str):
            m = _CN_BARE_CODE_SUFFIX_RE.match(raw_code.strip())
            if m:
                cleaned["code"] = m.group(1)
                applied.append("strip_intel_code_suffix")

    elif tool_name == "get_index_kline":
        raw_idx = cleaned.get("index")
        if isinstance(raw_idx, str):
            idx_clean = raw_idx.strip()
            if _CN_BARE_INDEX_SH_RE.fullmatch(idx_clean):
                cleaned["index"] = f"{idx_clean}.SH"
                applied.append("append_index_sh_suffix")
            elif _CN_BARE_INDEX_SZ_RE.fullmatch(idx_clean):
                cleaned["index"] = f"{idx_clean}.SZ"
                applied.append("append_index_sz_suffix")
            elif _CN_BARE_INDEX_BJ_RE.fullmatch(idx_clean):
                cleaned["index"] = f"{idx_clean}.BJ"
                applied.append("append_index_bj_suffix")

    elif tool_name == "get_stock_kline":
        if cleaned.get("start_date") and cleaned.get("begin_date"):
            cleaned.pop("begin_date", None)
            applied.append("drop_redundant_begin_date")

        target = str(cleaned.get("asset") or cleaned.get("windcode") or "").strip()
        overseas = foreign_equity(target) if target else None
        view = str(cleaned.get("view") or "history").strip()

        if overseas and cleaned.get("adjustment") not in (None, "none"):
            cleaned["adjustment"] = "none"
            applied.append("overseas_adjustment_none")

        has_wind_only = any(
            cleaned.get(k) is not None for k in ("period", "aftime", "issusp", "afdate")
        )
        if view == "history" and not has_wind_only and "count" in cleaned:
            cleaned.pop("count", None)
            applied.append("drop_history_count")

        raw_end = cleaned.get("end_date")
        if view == "history" and isinstance(raw_end, str) and len(raw_end.strip()) == 10:
            try:
                end_dt = date.fromisoformat(raw_end.strip())
            except ValueError:
                end_dt = None
            if end_dt is not None:
                zone_name = "Asia/Shanghai"
                if overseas:
                    zone_name = "Asia/Hong_Kong" if overseas.endswith(".HK") else "America/New_York"
                market_today = datetime.now(ZoneInfo(zone_name)).date()
                if end_dt == market_today:
                    prev_day = market_today - timedelta(days=1)
                    raw_start = str(
                        cleaned.get("start_date") or cleaned.get("begin_date") or ""
                    ).strip()
                    can_clamp = True
                    if raw_start:
                        try:
                            can_clamp = date.fromisoformat(raw_start) <= prev_day
                        except ValueError:
                            can_clamp = False
                    if can_clamp:
                        cleaned["end_date"] = prev_day.isoformat()
                        applied.append("clamp_market_today_end_date")

    if applied:
        log.info("fingpt_mcp_args_normalized", tool_name=tool_name, adjustments=applied)
    return applied


def _concise_tool_schema(tool_name: str) -> dict[str, Any]:
    """Build a compact parameter schema summary from describe_business_tool for LLM self-correction."""
    try:
        info = describe_business_tool(tool_name)
    except KeyError:
        return {}
    raw_schema = info.get("input_schema") if isinstance(info.get("input_schema"), dict) else {}
    raw_props = (
        raw_schema.get("properties") if isinstance(raw_schema.get("properties"), dict) else {}
    )
    required = [f for f in (raw_schema.get("required") or []) if f != "request_id"]
    compact_props: dict[str, Any] = {}
    for pname, pspec in list(raw_props.items())[:25]:
        if pname == "request_id" or not isinstance(pspec, dict):
            continue
        entry: dict[str, Any] = {}
        if "type" in pspec:
            entry["type"] = pspec["type"]
        elif "anyOf" in pspec:
            entry["anyOf"] = [
                item.get("type") or item.get("enum") or "value"
                for item in pspec["anyOf"]
                if isinstance(item, dict)
            ]
        if "enum" in pspec:
            entry["enum"] = list(pspec["enum"])[:12]
        if "default" in pspec:
            entry["default"] = pspec["default"]
        desc = str(pspec.get("description") or "").strip()
        if desc:
            entry["description"] = desc[:120]
        compact_props[pname] = entry
    return {
        "tool_name": tool_name,
        "domain_id": info.get("domain_id"),
        "description": str(info.get("description") or "")[:200],
        "required": required,
        "parameters": compact_props,
    }


def _build_fallback_guidance(code: str, message: str, tool_name: str) -> str | None:
    """Return explicit non-retry fallback instructions for quiet_hours, invalid_date_range, and outages."""
    hay = f"{code} {message}".lower()
    if "quiet_hours" in hay or "静默" in message:
        return (
            f"数据源处于夜间静默时段（quiet_hours），请勿重复重试 `{tool_name}` 的同一静默数据源；"
            "请改用其他非静默 DataHub 工具（如公告、行情、财务或外部宏观数据）或结合联网搜索补充，并在结论中说明来源与时效。"
        )
    if "invalid_date_range" in hay or "日期区间无效" in message or "date range" in hay:
        return (
            f"`{tool_name}` 拒绝当前日期区间（invalid_date_range，常见于起止倒置或超出 BaoStock 等源支持的历史区间）。"
            "请勿以相同日期区间反复重试；请调整为受支持的起止日期/周期，或改用其他 DataHub 工具或联网搜索补充。"
        )
    if any(
        token in hay
        for token in (
            "source_unavailable",
            "provider_unavailable",
            "upstream_unavailable",
            "rate_limited",
            "timeout",
            "timed out",
        )
    ):
        return (
            f"`{tool_name}` 当前数据源暂不可用（{code or 'unavailable'}），请勿反复重试相同失败参数；"
            "请切换备用工具或使用联网搜索交叉验证，并在回答中注明数据缺口。"
        )
    return None


def _validate_business_tool_args(
    tool_name: str,
    cleaned: dict[str, Any],
    *,
    call_id: str = "tool-exec",
) -> None:
    """Pre-validate DataHub business tool arguments and raise actionable MCPToolError on failure."""
    task_spec = TASKS[tool_name]
    validation_payload = dict(cleaned)
    if "request_id" not in validation_payload:
        sanitized_id = re.sub(r"[^A-Za-z0-9_.:-]", "_", str(call_id))[:64] or "tool-exec"
        validation_payload["request_id"] = sanitized_id
    try:
        task_spec.schema.model_validate(validation_payload)
        business_query(tool_name, validation_payload)
    except ValidationError as exc:
        missing_fields: list[str] = []
        unknown_fields: list[str] = []
        invalid_fields: list[dict[str, str]] = []
        matched_reason: str | None = None
        extra_hints: list[str] = []
        for err in exc.errors():
            loc = ".".join(str(part) for part in (err.get("loc") or ())) or "arguments"
            etype = str(err.get("type") or "")
            emsg = str(err.get("msg") or "invalid value")
            raw_ctx_err = (
                (err.get("ctx") or {}).get("error") if isinstance(err.get("ctx"), dict) else None
            )
            candidate_code = (
                str(raw_ctx_err).strip()
                if isinstance(raw_ctx_err, ValueError)
                else emsg.removeprefix("Value error, ").strip()
            )
            if candidate_code in _BUSINESS_VALUE_ERROR_HINTS:
                matched_reason = matched_reason or candidate_code
                extra_hints.append(_BUSINESS_VALUE_ERROR_HINTS[candidate_code])
            if etype == "missing":
                missing_fields.append(loc)
            elif etype == "extra_forbidden":
                unknown_fields.append(loc)
            else:
                invalid_fields.append({"field": loc, "type": etype, "message": emsg})
        parts: list[str] = []
        if missing_fields:
            parts.append(f"缺少必填字段: {', '.join(missing_fields)}")
        if unknown_fields:
            parts.append(f"不支持的未知字段: {', '.join(unknown_fields)}")
        if invalid_fields:
            bad_summary = "; ".join(
                f"{item['field']} ({item['message']})" for item in invalid_fields[:6]
            )
            parts.append(f"字段格式或取值错误: {bad_summary}")
        if extra_hints:
            parts.extend(dict.fromkeys(extra_hints))
        detail_text = "；".join(parts) or str(exc)
        schema_summary = _concise_tool_schema(tool_name)
        fallback = (
            _build_fallback_guidance(matched_reason, detail_text, tool_name)
            if matched_reason
            else None
        )
        details: dict[str, Any] = {
            "tool_name": tool_name,
            "missing_fields": missing_fields,
            "unknown_fields": unknown_fields,
            "invalid_fields": invalid_fields,
            "schema": schema_summary,
        }
        if matched_reason:
            details["reason"] = matched_reason
        if fallback:
            details["fallback_guidance"] = fallback
            detail_text = f"{detail_text} 建议：{fallback}"
        raise MCPToolError(
            f"工具 `{tool_name}` 参数校验失败：{detail_text}。请对照 schema 字段要求修正后重试。",
            "invalid_tool_arguments",
            400,
            details=details,
        ) from exc
    except ValueError as exc:
        raw_code = str(exc).strip() or "invalid_tool_arguments"
        hint = _BUSINESS_VALUE_ERROR_HINTS.get(raw_code)
        schema_summary = _concise_tool_schema(tool_name)
        fallback = _build_fallback_guidance(raw_code, hint or raw_code, tool_name)
        msg = (
            f"工具 `{tool_name}` 参数校验失败（{raw_code}）：{hint}"
            if hint
            else f"工具 `{tool_name}` 参数校验失败：{raw_code}。请对照 schema 字段要求修正后重试。"
        )
        if fallback:
            msg = f"{msg} 建议：{fallback}"
        details: dict[str, Any] = {
            "tool_name": tool_name,
            "reason": raw_code,
            "schema": schema_summary,
        }
        if fallback:
            details["fallback_guidance"] = fallback
        raise MCPToolError(msg, "invalid_tool_arguments", 400, details=details) from exc


async def _execute_local_datahub_tool(
    research: Any,
    record: TurnTokenRecord,
    tool_name: str,
    arguments: dict[str, Any],
) -> dict[str, Any]:
    datahub = getattr(research, "datahub", None)
    if datahub is None:
        raise StoreError("DataHub 服务未就绪", "datahub_unavailable", 503)

    cleaned = dict(arguments)
    conditional_field = _load_conditional_default_fields().get(tool_name)
    if conditional_field is not None and cleaned.get(conditional_field) is None:
        cleaned.pop(conditional_field, None)
    task_spec = TASKS[tool_name]
    if (
        record.as_of
        and "as_of" not in cleaned
        and "as_of" in getattr(task_spec.schema, "model_fields", {})
    ):
        cleaned["as_of"] = record.as_of

    call_id = f"mcp-{record.turn_id[:16]}-{uuid4().hex[:8]}"
    _normalize_harness_business_args(tool_name, cleaned)
    _validate_business_tool_args(tool_name, cleaned, call_id=call_id)

    try:
        outcome = await datahub.execute_tool(record.session_id, call_id, tool_name, cleaned)
    except StoreError as exc:
        fallback = _build_fallback_guidance(exc.code, str(exc), tool_name)
        details: dict[str, Any] = {"tool_name": tool_name}
        msg = str(exc)
        if exc.code == "invalid_data_query":
            details["schema"] = _concise_tool_schema(tool_name)
        if fallback:
            details["fallback_guidance"] = fallback
            if fallback not in msg:
                msg = f"{msg}。{fallback}"
        raise MCPToolError(msg, exc.code, exc.status, details=details) from exc

    if not isinstance(outcome, dict):
        outcome = {"result": outcome}

    err_code = str(outcome.get("error_code") or outcome.get("failure_code") or "")
    err_msg = str(outcome.get("error") or outcome.get("message") or "")
    fallback_note = _build_fallback_guidance(err_code, err_msg, tool_name)

    dataset_id = str(outcome.get("dataset_id") or "")
    rows_preview: list[dict[str, Any]] = []
    if dataset_id and callable(getattr(datahub, "rows", None)):
        try:
            page = datahub.rows(record.session_id, dataset_id, 0, 20)
            if isinstance(page, dict) and isinstance(page.get("items"), list):
                rows_preview = [r for r in page["items"] if isinstance(r, dict)]
        except (StoreError, OSError, ValueError):
            rows_preview = []
    if not rows_preview and isinstance(outcome.get("sample"), list):
        rows_preview = [r for r in outcome["sample"] if isinstance(r, dict)]

    columns = list(outcome.get("columns") or [])
    if not columns and rows_preview:
        columns = list(rows_preview[0].keys())

    result_payload: dict[str, Any] = {
        **outcome,
        "tool_name": tool_name,
        "title": _summarize_tool_title(tool_name, cleaned),
        "columns": columns,
        "rows": rows_preview,
        "row_count": int(outcome.get("row_count") or len(rows_preview)),
    }
    if fallback_note and (
        outcome.get("data_success") is False
        or str(outcome.get("status") or "").lower() in {"failed", "error", "quiet_hours"}
        or err_code
    ):
        result_payload["fallback_guidance"] = fallback_note
    return result_payload


def _decode_skill_file_bytes(entry: dict[str, Any]) -> bytes | None:
    if isinstance(entry.get("content"), str):
        return entry["content"].encode("utf-8")
    if isinstance(entry.get("base64"), str):
        from ..capabilities.packages import decode_file

        try:
            return decode_file(entry)
        except (ValueError, OSError):
            return None
    return None


def _collect_skill_companion_files(
    capabilities: Any,
    skill_id: str,
    item: dict[str, Any],
) -> list[dict[str, Any]]:
    """Collect all non-SKILL.md companion files from a skill's published version (or draft fallback)."""
    raw_files: list[Any] = []
    if callable(getattr(capabilities, "row", None)):
        try:
            row = capabilities.row(skill_id)
            if isinstance(row, dict):
                ver = row.get("version")
                versions = row.get("versions") if isinstance(row.get("versions"), dict) else {}
                ver_rec = versions.get(str(ver)) if ver else None
                if isinstance(ver_rec, dict) and isinstance(ver_rec.get("files"), list):
                    raw_files = list(ver_rec["files"])
                elif isinstance(row.get("draft"), dict) and isinstance(
                    row["draft"].get("files"), list
                ):
                    raw_files = list(row["draft"]["files"])
        except (StoreError, KeyError, AttributeError, ValueError):
            raw_files = []
    if not raw_files:
        cur = item.get("current_version")
        if isinstance(cur, dict) and isinstance(cur.get("files"), list):
            raw_files = list(cur["files"])
        elif isinstance(item.get("draft"), dict) and isinstance(item["draft"].get("files"), list):
            raw_files = list(item["draft"]["files"])

    collected: list[dict[str, Any]] = []
    seen_paths: set[str] = set()
    for entry in raw_files:
        if not isinstance(entry, dict):
            continue
        raw_path = str(entry.get("path") or "").strip().lstrip("./")
        if not raw_path or raw_path.lower() == "skill.md" or raw_path in seen_paths:
            continue
        raw_bytes = _decode_skill_file_bytes(entry)
        size = len(raw_bytes) if raw_bytes is not None else int(entry.get("size") or 0)
        seen_paths.add(raw_path)
        collected.append({"path": raw_path, "size": size, "raw_bytes": raw_bytes})
    return collected


def _list_local_skills(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    capabilities = getattr(research, "capabilities", None)
    if capabilities is None:
        return {"total": 0, "skills": []}

    raw_items: list[Any] = []
    if (
        callable(getattr(capabilities, "assert_consistent", None))
        and callable(getattr(capabilities, "row", None))
        and getattr(research, "plugins", None) is not None
        and getattr(research, "datahub", None) is not None
    ):
        from ..capabilities.discovery import published_skills

        try:
            listed = published_skills(research)
            raw_items = listed.get("items") if isinstance(listed, dict) else []
        except (StoreError, AttributeError, ValueError):
            raw_items = []
    if not raw_items and callable(getattr(capabilities, "list", None)):
        listed = capabilities.list(kind="skill")
        raw_items = listed.get("items") if isinstance(listed, dict) else []

    q_low = str(arguments.get("query") or "").strip().lower()
    group_low = str(arguments.get("institute_group") or "").strip().lower()
    skills: list[dict[str, Any]] = []
    for item in raw_items or []:
        if not isinstance(item, dict) or not item.get("id"):
            continue
        if item.get("enabled") is False:
            continue
        if item.get("catalog_visibility") == "internal":
            continue
        grp = str(item.get("institute_group") or "")
        if group_low and grp.lower() != group_low:
            continue
        hay = f"{item.get('id', '')} {item.get('name', '')} {item.get('description', '')}".lower()
        if q_low and q_low not in hay:
            continue
        sid = str(item["id"])
        sname = str(item.get("name") or sid)
        skills.append(
            {
                "id": sid,
                "skill_id": sid,
                "name": sname,
                "skill_name": sname,
                "description": str(item.get("description") or ""),
                "institute_group": grp,
                "version": item.get("version"),
            }
        )
    return {"total": len(skills), "skills": skills}


def _resolve_local_skill_item(research: Any, skill_id: str) -> dict[str, Any]:
    capabilities = getattr(research, "capabilities", None)
    if capabilities is None:
        raise StoreError("技能目录未就绪", "skill_not_found", 404)
    if (
        callable(getattr(capabilities, "assert_consistent", None))
        and callable(getattr(capabilities, "row", None))
        and getattr(research, "plugins", None) is not None
        and getattr(research, "datahub", None) is not None
    ):
        from ..capabilities.discovery import published_skills

        try:
            return published_skills(research, skill_id, include_references=False)
        except StoreError:
            raise
        except (AttributeError, ValueError):
            pass
    if not callable(getattr(capabilities, "detail", None)):
        raise StoreError("技能目录未就绪", "skill_not_found", 404)
    item = capabilities.detail(skill_id)
    if not isinstance(item, dict) or item.get("enabled") is False:
        raise StoreError("技能不存在或已停用", "skill_not_found", 404)
    if item.get("catalog_visibility") == "internal":
        raise StoreError("技能未公开", "skill_not_found", 404)
    return item


def _get_local_skill_guide(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    skill_id = str(arguments.get("skill_id") or "").strip()
    if not skill_id or not _SKILL_ID_RE.fullmatch(skill_id):
        raise MCPToolError("skill_id 格式无效", "invalid_skill_id", 422)
    include_references = bool(arguments.get("include_references", False))
    item = _resolve_local_skill_item(research, skill_id)
    current_ver = (
        item.get("current_version") if isinstance(item.get("current_version"), dict) else {}
    )
    draft_ver = item.get("draft") if isinstance(item.get("draft"), dict) else {}
    instructions = str(current_ver.get("instructions") or draft_ver.get("instructions") or "")
    companion_files = _collect_skill_companion_files(
        getattr(research, "capabilities", None),
        skill_id,
        item,
    )
    references: list[dict[str, Any]] = []
    assets: list[dict[str, Any]] = []
    for fobj in companion_files:
        fpath = fobj["path"]
        fsize = fobj["size"]
        assets.append({"path": fpath, "size": fsize})
        if fpath.startswith("references/"):
            ref_entry: dict[str, Any] = {"path": fpath, "size": fsize}
            if include_references and isinstance(fobj["raw_bytes"], bytes):
                try:
                    ref_entry["content"] = fobj["raw_bytes"].decode("utf-8")
                except UnicodeDecodeError:
                    ref_entry["binary"] = True
            references.append(ref_entry)

    skill_name = str(item.get("name") or skill_id)
    return {
        "id": skill_id,
        "skill_id": skill_id,
        "name": skill_name,
        "skill_name": skill_name,
        "version": item.get("version"),
        "description": str(item.get("description") or ""),
        "instructions": instructions,
        "references": references,
        "assets": assets,
    }


def _read_local_skill_asset(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    skill_id = str(arguments.get("skill_id") or "").strip()
    if not skill_id or not _SKILL_ID_RE.fullmatch(skill_id):
        raise MCPToolError("skill_id 格式无效", "invalid_skill_id", 422)
    asset_path = validate_skill_asset_path(arguments.get("asset_path"))
    raw_max = arguments.get("max_chars", 24000)
    if isinstance(raw_max, bool) or not isinstance(raw_max, int):
        raise MCPToolError("max_chars 必须是整数", "invalid_max_chars", 422)
    max_chars = max(256, min(64000, raw_max))

    item = _resolve_local_skill_item(research, skill_id)
    companion_files = _collect_skill_companion_files(
        getattr(research, "capabilities", None),
        skill_id,
        item,
    )
    matched = next((fobj for fobj in companion_files if fobj["path"] == asset_path), None)
    if matched is None:
        raise MCPToolError(
            f"技能 `{skill_id}` 不存在配套文件 `{asset_path}`，请先调用 get_skill_guide 查看 assets 列表。",
            "skill_asset_not_found",
            404,
            details={"skill_id": skill_id, "asset_path": asset_path},
        )
    raw_bytes = matched.get("raw_bytes")
    if not isinstance(raw_bytes, bytes):
        raise MCPToolError("技能配套文件无法解码", "skill_asset_unreadable", 422)
    try:
        full_text = raw_bytes.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise MCPToolError(
            f"技能配套文件 `{asset_path}` 为二进制文件（{len(raw_bytes)} 字节），不支持文本直读。",
            "skill_asset_binary",
            422,
        ) from exc
    truncated = len(full_text) > max_chars
    skill_name = str(item.get("name") or skill_id)
    return {
        "skill_id": skill_id,
        "skill_name": skill_name,
        "asset_path": asset_path,
        "size": len(raw_bytes),
        "total_chars": len(full_text),
        "truncated": truncated,
        "content": full_text[:max_chars],
    }


def _extract_bounded_text_from_bytes(
    raw: bytes,
    filename: str,
    max_chars: int,
) -> tuple[str, bool]:
    """Decode bounded UTF-8 text from document bytes (supporting .docx XML cleanly)."""
    bounded = max(256, min(64000, int(max_chars)))
    ext = Path(filename).suffix.lower()
    text = ""
    if ext == ".docx":
        try:
            with zipfile.ZipFile(io.BytesIO(raw)) as zf:
                xml_bytes = zf.read("word/document.xml")
            root = ET.fromstring(xml_bytes)
            paragraphs: list[str] = []
            for p_elem in root.iter():
                if p_elem.tag.endswith("}p") or p_elem.tag == "p":
                    runs = [
                        t.text
                        for t in p_elem.iter()
                        if (t.tag.endswith("}t") or t.tag == "t") and t.text
                    ]
                    if runs:
                        paragraphs.append("".join(runs))
            text = "\n".join(paragraphs).strip()
        except (zipfile.BadZipFile, KeyError, ET.ParseError, OSError):
            text = ""
    elif ext == ".pdf":
        try:
            from pypdf import PdfReader

            reader = PdfReader(io.BytesIO(raw))
            pages = [(page.extract_text() or "").strip() for page in reader.pages[:40]]
            text = "\n\n".join(p for p in pages if p).strip()
        except Exception:  # noqa: BLE001 - optional PDF parser fallback
            text = ""
        if not text:
            text = (
                f"[PDF 二进制文档 `{filename}`，共 {len(raw)} 字节；"
                "未能直接抽取纯文本，建议在工作台下载或引用后查看。]"
            )
    if not text:
        try:
            decoded = raw.decode("utf-8")
        except UnicodeDecodeError:
            decoded = raw.decode("utf-8", errors="replace")
        # Guard against returning garbled binary content (e.g. xlsx/pptx/images)
        sample = decoded[:2048]
        non_printable = sum(
            1 for ch in sample if ch == "\ufffd" or (ord(ch) < 32 and ch not in "\n\r\t")
        )
        if sample and (non_printable / len(sample)) > 0.15:
            text = (
                f"[二进制文档 `{filename}`，共 {len(raw)} 字节；"
                "不支持直接纯文本展开，请参考其摘要元数据或在工作台查看原文。]"
            )
        else:
            text = decoded.replace("\x00", "")
    truncated = len(text) > bounded
    return text[:bounded], truncated


def _knowledge_is_configured(research: Any) -> bool:
    knowledge = getattr(research, "knowledge", None)
    if knowledge is None:
        return False
    store = getattr(knowledge, "store", None)
    if store is not None and callable(getattr(store, "binding", None)):
        try:
            if store.binding():
                return True
        except (StoreError, OSError, ValueError):
            pass
    return callable(getattr(knowledge, "_authorized", None))


async def _search_local_knowledge(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    query = str(arguments.get("query") or "").strip()
    raw_lim = arguments.get("limit", 10)
    if isinstance(raw_lim, bool) or not isinstance(raw_lim, int):
        raise MCPToolError("limit 必须是整数", "invalid_limit", 422)
    lim = max(1, min(50, raw_lim))

    knowledge = getattr(research, "knowledge", None)
    if knowledge is None:
        return {
            "available": False,
            "status": "unconfigured",
            "message": "知识库服务未配置（WeKnora/本地同步未启用），请改用 DataHub、内部研报库或联网搜索。",
            "total": 0,
            "items": [],
        }

    picker = FinGPTLibraryPicker(research_service=research)
    result = await picker.search_knowledge(query, limit=lim)
    items = [x for x in (result.get("items") or []) if isinstance(x, dict)]
    if not items:
        store = getattr(knowledge, "store", None)
        binding = None
        if store is not None and callable(getattr(store, "binding", None)):
            try:
                binding = store.binding()
            except (StoreError, OSError, ValueError):
                binding = None
        if binding is None and not _knowledge_is_configured(research):
            return {
                "available": False,
                "status": "unconfigured",
                "message": "知识库当前未绑定或不可用，请改用 DataHub、内部研报库或联网搜索。",
                "total": 0,
                "items": [],
            }
        # Distinguish unbound knowledge store (binding is None) from empty query hits
        if store is not None and callable(getattr(store, "binding", None)) and not binding:
            return {
                "available": False,
                "status": "unconfigured",
                "message": "知识库当前未绑定（WeKnora 未配置），请改用 DataHub、内部研报库或联网搜索。",
                "total": 0,
                "items": [],
            }
    return {
        "available": True,
        "status": "ok",
        "total": len(items),
        "items": items,
    }


async def _read_local_knowledge_doc(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    doc_id = str(arguments.get("doc_id") or "").strip()
    if not doc_id or _CONTROL_CHAR_RE.search(doc_id):
        raise MCPToolError("doc_id 不能为空或包含控制字符", "invalid_doc_id", 422)
    version = arguments.get("version")
    raw_max = arguments.get("max_chars", 16000)
    if isinstance(raw_max, bool) or not isinstance(raw_max, int):
        raise MCPToolError("max_chars 必须是整数", "invalid_max_chars", 422)
    max_chars = max(256, min(64000, raw_max))

    if getattr(research, "knowledge", None) is None:
        return {
            "available": False,
            "status": "unconfigured",
            "doc_id": doc_id,
            "message": "知识库服务未配置，无法读取文档。",
            "content": "",
        }

    picker = FinGPTLibraryPicker(research_service=research)
    try:
        raw, desired_name, doc_title, resolved_version = await picker._read_knowledge_source(
            source_id=doc_id,
            version=str(version).strip() if isinstance(version, str) and version.strip() else None,
        )
    except HarnessRuntimeError as exc:
        if exc.code == "knowledge_access_denied":
            return {
                "available": False,
                "status": "unconfigured",
                "doc_id": doc_id,
                "message": str(exc),
                "content": "",
            }
        raise MCPToolError(str(exc), exc.code, exc.status) from exc

    content, truncated = _extract_bounded_text_from_bytes(raw, desired_name, max_chars)
    return {
        "available": True,
        "status": "ok",
        "doc_id": doc_id,
        "title": doc_title,
        "filename": desired_name,
        "version": resolved_version,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "total_chars": len(content),
        "truncated": truncated,
        "content": content,
    }


def _search_local_report_library(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    query = str(arguments.get("query") or "").strip()
    raw_lim = arguments.get("limit", 10)
    if isinstance(raw_lim, bool) or not isinstance(raw_lim, int):
        raise MCPToolError("limit 必须是整数", "invalid_limit", 422)
    lim = max(1, min(50, raw_lim))

    picker = FinGPTLibraryPicker(research_service=research)
    result = picker.search_reports(query, limit=lim)
    items = [x for x in (result.get("items") or []) if isinstance(x, dict)]
    return {
        "available": True,
        "status": "ok",
        "total": len(items),
        "items": items,
    }


def _read_local_report_artifact(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    run_id = str(arguments.get("run_id") or "").strip()
    if not run_id or _CONTROL_CHAR_RE.search(run_id) or "/" in run_id or "\\" in run_id:
        raise MCPToolError("run_id 格式无效", "invalid_run_id", 422)
    filename = arguments.get("filename")
    clean_file = ""
    if filename is not None:
        if not isinstance(filename, str):
            raise MCPToolError("filename 必须是字符串", "invalid_filename", 422)
        clean_file = filename.strip()
        if clean_file and (
            ".." in clean_file
            or "/" in clean_file
            or "\\" in clean_file
            or _CONTROL_CHAR_RE.search(clean_file)
        ):
            raise MCPToolError("filename 包含非法路径字符", "invalid_filename", 422)
    raw_max = arguments.get("max_chars", 16000)
    if isinstance(raw_max, bool) or not isinstance(raw_max, int):
        raise MCPToolError("max_chars 必须是整数", "invalid_max_chars", 422)
    max_chars = max(256, min(64000, raw_max))

    picker = FinGPTLibraryPicker(research_service=research)
    source_id = f"{run_id}::{clean_file}" if clean_file else run_id
    try:
        raw, desired_name, resolved_title, resolved_version = picker._read_report_source(
            source_id=source_id,
        )
    except HarnessRuntimeError as exc:
        raise MCPToolError(str(exc), exc.code, exc.status) from exc

    content, truncated = _extract_bounded_text_from_bytes(raw, desired_name, max_chars)
    return {
        "available": True,
        "status": "ok",
        "run_id": run_id,
        "title": resolved_title,
        "filename": desired_name,
        "version": resolved_version,
        "sha256": hashlib.sha256(raw).hexdigest(),
        "total_chars": len(content),
        "truncated": truncated,
        "content": content,
    }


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
        directory = business_directory(list(TASKS))
        return {
            **(catalog if isinstance(catalog, dict) else {}),
            "business_directory_format": directory["format"],
            "business_domains": directory["domains"],
        }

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
                details={"tool_name": inner_name, "schema": _concise_tool_schema(inner_name)},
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
                    "instructions": (
                        "Research Workbench Local Harness MCP: call the 48 direct named DataHub "
                        "financial tools (prefer direct tools over rwb_datahub_execute_tool), "
                        "8 PIT empirical tools, read-only Knowledge/Report library tools "
                        "(search_knowledge, read_knowledge_doc, search_report_library, read_report_artifact), "
                        "and Research Skills (list_skills, get_skill_guide, read_skill_asset). "
                        "Key DataHub argument rules: "
                        "(1) get_stock_financials for CN stocks supports financial_highlights (no period/periods), "
                        "income_statement (<=8 periods), indicators, and single-period cash_flow/profitability (periods=['YYYY-MM-DD']); "
                        "balance_sheet/ratios are HK/US only. "
                        "(2) get_stock_kline for HK/US stocks uses adjustment='none' and end_date strictly before market local today (US=America/New_York). "
                        "(3) get_intel_feed.code takes a 6-digit stock code without suffix (e.g. '603986'). "
                        "(4) get_index_kline supports 000xxx.SH / 93xxxx.SH / 399xxx.SZ / 899xxx.BJ or global IDs (SP500/HSI)."
                    ),
                },
            )

        if method == "ping":
            return _rpc_result(req_id, {})

        if method == "tools/list":
            facade = _load_mcp_harness_facade()
            directory = business_directory(list(TASKS))
            return _rpc_result(
                req_id,
                {
                    "tools": facade.HARNESS_TOOL_DEFINITIONS,
                    "_meta": {
                        "rwb.business_directory_format": directory["format"],
                        "rwb.business_domains": directory["domains"],
                    },
                },
            )

        if method == "tools/call":
            facade = _load_mcp_harness_facade()
            tool_name = params.get("name")
            tool_args = params.get("arguments")
            if not isinstance(tool_name, str) or tool_name not in facade.HARNESS_TOOL_NAMES:
                return _rpc_error(req_id, -32601, "tool_not_found")
            if tool_args is None:
                tool_args = {}
            if not isinstance(tool_args, dict):
                return _rpc_error(req_id, -32602, "invalid_params")
            try:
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


router = create_local_mcp_harness_router()
