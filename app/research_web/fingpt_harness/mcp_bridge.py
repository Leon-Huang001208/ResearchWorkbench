"""Per-turn scoped /mcp/harness config generator, local token-gated MCP endpoint, and Host-side DataHub recorder."""

from __future__ import annotations

import json
import os
import tempfile
import threading
from pathlib import Path
from urllib.parse import urlsplit

from core.observability import get_logger

from .library_picker import FinGPTLibraryPicker
from .mcp_bridge_parts.constants import (
    _CONTROL_CHAR_RE,
    _DATA_RECORDING_TOOLS,
    _DATAHUB_TOOL_NAMES,
    _MACRO_TOOL_NAMES,
    _MARKET_ARG_KEYS,
    _PIT_TOOL_NAMES,
    _SKILL_ID_RE,
    _TURN_TOKEN_PREFIX,
    _URL_IN_TEXT_RE,
    _WEB_TOOL_PATTERN,
    DEFAULT_TURN_TOKEN_TTL_SECONDS,
    DOCUMENT_LIBRARY_TOOLS,
    HARNESS_PATH,
    MCP_SERVER_NAME,
    MCP_TOKEN_ENV_VAR,
    META_EXCLUDED_TOOLS,
    MCPToolError,
    _load_conditional_default_fields,
    _load_mcp_harness_facade,
    _load_pit_facade,
    _summarize_tool_title,
    canonical_tool_name,
    is_datahub_tool,
    is_document_library_tool,
    is_meta_discovery_tool,
    is_web_search_tool,
    unwrap_execute_tool_name,
    validate_skill_asset_path,
)
from .mcp_bridge_parts.local_datahub import (
    _detect_market_hint,
    _execute_local_datahub_tool,
    _record_rsi_telemetry,
    _validate_business_tool_args,
)
from .mcp_bridge_parts.local_library import (
    _collect_skill_companion_files,
    _decode_skill_file_bytes,
    _extract_bounded_text_from_bytes,
    _get_local_skill_guide,
    _knowledge_is_configured,
    _list_local_skills,
    _read_local_knowledge_doc,
    _read_local_report_artifact,
    _read_local_skill_asset,
    _resolve_local_skill_item,
    _search_local_knowledge,
    _search_local_report_library,
)
from .mcp_bridge_parts.local_router import (
    _dispatch_local_tool_call,
    _extract_bearer,
    _local_mcp_access_allowed,
    _negotiate_protocol,
    _rpc_error,
    _rpc_result,
    create_local_mcp_harness_router,
)
from .mcp_bridge_parts.source_extraction import (
    _build_datahub_excerpt,
    _extract_document_sources,
    _is_error_tool_result,
    _try_parse_json,
    _unwrap_mcp_payload,
    extract_sources_from_tool_result,
)
from .mcp_bridge_parts.token_registry import (
    _DEFAULT_TOKEN_REGISTRY,
    LocalMCPTokenRegistry,
    TurnMCPConfig,
    TurnTokenRecord,
    default_token_registry,
)

log = get_logger(__name__)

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
        allow_subagents: bool = False,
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
                allow_subagents=allow_subagents,
            )
        else:
            token, _rec = self.token_registry.issue(
                session_id=session_id,
                turn_id=turn_id,
                harness_id=harness_id,
                as_of=as_of,
                ttl_seconds=self._token_ttl_seconds,
                allow_subagents=allow_subagents,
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


router = create_local_mcp_harness_router()

__all__ = [
    "DEFAULT_TURN_TOKEN_TTL_SECONDS",
    "DOCUMENT_LIBRARY_TOOLS",
    "HARNESS_PATH",
    "MCP_SERVER_NAME",
    "MCP_TOKEN_ENV_VAR",
    "META_EXCLUDED_TOOLS",
    "_CONTROL_CHAR_RE",
    "_DATAHUB_TOOL_NAMES",
    "_DATA_RECORDING_TOOLS",
    "_DEFAULT_TOKEN_REGISTRY",
    "_LOCAL_OBSERVED_ORIGIN",
    "_LOCAL_OBSERVED_ORIGIN_LOCK",
    "_MACRO_TOOL_NAMES",
    "_MARKET_ARG_KEYS",
    "_PIT_TOOL_NAMES",
    "_SKILL_ID_RE",
    "_TURN_TOKEN_PREFIX",
    "_URL_IN_TEXT_RE",
    "_WEB_TOOL_PATTERN",
    "FinGPTLibraryPicker",
    "HarnessMCPBridge",
    "LocalMCPTokenRegistry",
    "MCPToolError",
    "TurnMCPConfig",
    "TurnTokenRecord",
    "_build_datahub_excerpt",
    "_collect_skill_companion_files",
    "_decode_skill_file_bytes",
    "_detect_market_hint",
    "_dispatch_local_tool_call",
    "_execute_local_datahub_tool",
    "_extract_bearer",
    "_extract_bounded_text_from_bytes",
    "_extract_document_sources",
    "_get_local_skill_guide",
    "_is_error_tool_result",
    "_knowledge_is_configured",
    "_list_local_skills",
    "_load_conditional_default_fields",
    "_load_mcp_harness_facade",
    "_load_pit_facade",
    "_local_mcp_access_allowed",
    "_negotiate_protocol",
    "_read_local_knowledge_doc",
    "_read_local_report_artifact",
    "_read_local_skill_asset",
    "_record_rsi_telemetry",
    "_resolve_local_skill_item",
    "_rpc_error",
    "_rpc_result",
    "_search_local_knowledge",
    "_search_local_report_library",
    "_summarize_tool_title",
    "_try_parse_json",
    "_unwrap_mcp_payload",
    "_validate_business_tool_args",
    "canonical_tool_name",
    "create_local_mcp_harness_router",
    "default_token_registry",
    "extract_sources_from_tool_result",
    "get_observed_local_origin",
    "is_datahub_tool",
    "is_document_library_tool",
    "is_meta_discovery_tool",
    "is_web_search_tool",
    "router",
    "set_observed_local_origin",
    "unwrap_execute_tool_name",
    "validate_skill_asset_path",
]
