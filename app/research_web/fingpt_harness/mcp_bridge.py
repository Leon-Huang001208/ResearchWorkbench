"""Per-turn scoped /mcp/harness config generator, local token-gated MCP endpoint, and Host-side DataHub recorder."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import json
import os
import re
import secrets
import tempfile
import threading
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit
from uuid import uuid4

from fastapi import APIRouter, Request
from fastapi.responses import JSONResponse, Response
from pydantic import ValidationError

from core.observability import get_logger

from ..datahub.task_contracts import (
    TASKS,
    browse_business_domains,
    business_directory,
    describe_business_tool,
)
from ..store import StoreError
from ..tenant_policy import enabled as tenant_mode_enabled
from .events import append_source, sanitize_url, utc_now_iso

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
        }
    )
)

_DATA_RECORDING_TOOLS = (
    frozenset(TASKS.keys())
    | _PIT_TOOL_NAMES
    | frozenset({"rwb_datahub_execute_tool", "rwb_datahub_status"})
)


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


def is_datahub_tool(tool_name: str | None) -> bool:
    if not tool_name:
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
    if is_datahub_tool(tool_name):
        return False
    return bool(_WEB_TOOL_PATTERN.search(str(tool_name).strip()))


def canonical_tool_name(tool_name: str | None) -> str:
    cleaned = str(tool_name or "").strip()
    if "__" in cleaned:
        return cleaned.rsplit("__", 1)[-1]
    return cleaned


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
    parsed = _unwrap_mcp_payload(_try_parse_json(result))

    has_dataset_payload = isinstance(parsed, dict) and bool(parsed.get("dataset_id"))
    if is_datahub_tool(tool_name) or (not is_web_search_tool(tool_name) and has_dataset_payload):
        canon = canonical_tool_name(tool_name)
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
            title = str(rec.get("title") or rec.get("name") or f"DataHub · {canon}")
            excerpt = _build_datahub_excerpt(rec)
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
                )
            )
        if not added:
            args_dict = arguments if isinstance(arguments, dict) else {}
            hint = (
                args_dict.get("symbol")
                or args_dict.get("asset")
                or args_dict.get("query")
                or args_dict.get("tool_name")
                or ""
            )
            title = f"DataHub · {canon}" + (f" ({hint})" if hint else "")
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

    if is_web_search_tool(tool_name):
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
    hint = (
        arguments.get("symbol")
        or arguments.get("asset")
        or arguments.get("query")
        or arguments.get("index")
        or arguments.get("code")
        or ""
    )
    if isinstance(hint, list):
        hint = ", ".join(str(x) for x in hint[:3])
    clean_hint = str(hint).strip()[:64]
    return f"DataHub · {tool_name} ({clean_hint})" if clean_hint else f"DataHub · {tool_name}"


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
    outcome = await datahub.execute_tool(record.session_id, call_id, tool_name, cleaned)
    if not isinstance(outcome, dict):
        outcome = {"result": outcome}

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

    return {
        **outcome,
        "tool_name": tool_name,
        "title": _summarize_tool_title(tool_name, cleaned),
        "columns": columns,
        "rows": rows_preview,
        "row_count": int(outcome.get("row_count") or len(rows_preview)),
    }


def _list_local_skills(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    capabilities = getattr(research, "capabilities", None)
    if capabilities is None or not callable(getattr(capabilities, "list", None)):
        return {"total": 0, "skills": []}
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
        grp = str(item.get("institute_group") or "")
        if group_low and grp.lower() != group_low:
            continue
        hay = f"{item.get('id', '')} {item.get('name', '')} {item.get('description', '')}".lower()
        if q_low and q_low not in hay:
            continue
        skills.append(
            {
                "id": str(item["id"]),
                "name": str(item.get("name") or item["id"]),
                "description": str(item.get("description") or ""),
                "institute_group": grp,
            }
        )
    return {"total": len(skills), "skills": skills}


def _get_local_skill_guide(research: Any, arguments: dict[str, Any]) -> dict[str, Any]:
    skill_id = str(arguments.get("skill_id") or "").strip()
    if not skill_id:
        raise ValueError("invalid_skill_id")
    capabilities = getattr(research, "capabilities", None)
    if capabilities is None or not callable(getattr(capabilities, "detail", None)):
        raise StoreError("技能目录未就绪", "skill_not_found", 404)
    item = capabilities.detail(skill_id)
    if not isinstance(item, dict):
        raise StoreError("技能不存在", "skill_not_found", 404)
    current_ver = (
        item.get("current_version") if isinstance(item.get("current_version"), dict) else {}
    )
    return {
        "id": skill_id,
        "name": str(item.get("name") or skill_id),
        "description": str(item.get("description") or ""),
        "instructions": str(current_ver.get("instructions") or ""),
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
            raise StoreError("未知业务数据工具", "unknown_business_tool", 404)
        if inner_args is not None and not isinstance(inner_args, dict):
            raise ValueError("invalid_tool_arguments")
        effective_name = inner_name
        effective_args = dict(inner_args or {})
        payload = await _execute_local_datahub_tool(research, record, inner_name, effective_args)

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
    if tool_name in _DATA_RECORDING_TOOLS and callable(recorder):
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
                        "Research Workbench Local Harness MCP: DataHub financial data tools "
                        "(8 domains), 8 PIT empirical tools, and read-only Research Skills."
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
                msg_text = str(exc) if isinstance(exc, StoreError) else code
                log.warning("local_mcp_harness_tool_failed", tool=tool_name, code=code)
                err_payload = {"error": {"code": code, "message": msg_text}}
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
