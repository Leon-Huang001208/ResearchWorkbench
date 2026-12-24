"""Per-turn scoped /mcp/harness config generator and Host-side DataHub call recorder."""

from __future__ import annotations

import json
import os
import re
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ..datahub.task_contracts import TASKS
from .events import append_source, sanitize_url, utc_now_iso

log = get_logger(__name__)

MCP_SERVER_NAME = "rwb-datahub"
MCP_TOKEN_ENV_VAR = "RWB_MCP_HARNESS_TOKEN"

_DATAHUB_TOOL_NAMES = frozenset(TASKS.keys()) | frozenset(
    {
        "rwb_datahub_browse_domains",
        "rwb_datahub_describe_tool",
        "rwb_datahub_catalog",
        "rwb_datahub_execute_tool",
        "rwb_datahub_status",
        "rwb_datahub_cancel",
        "rwb_pit_allocate",
        "rwb_pit_diagnose_stock",
        "rwb_pit_query_stock_waves",
        "rwb_pit_pattern_probabilities",
        "rwb_pit_industry_cycles",
        "rwb_pit_wisdom_audit",
        "rwb_pit_dynamic_frameworks",
        "rwb_pit_quant_factors",
        "list_skills",
        "get_skill_guide",
    }
)

_WEB_TOOL_PATTERN = re.compile(
    r"(?:^|[._:/-])(web_search|websearch|web_fetch|webfetch|search_web|read_url|google_search|bing_search|tavily|bocha)(?:$|[._:/-])",
    re.IGNORECASE,
)
_URL_IN_TEXT_RE = re.compile(r"https?://[^\s\"'<>)\]]+")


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
class TurnMCPConfig:
    """Scoped per-turn /mcp/harness connection config for an external harness process."""

    server_name: str
    url: str
    headers: dict[str, str]
    config_path: Path | None
    env: dict[str, str] = field(default_factory=dict)
    codex_config_args: list[str] = field(default_factory=list)
    enabled: bool = True

    def cleanup(self) -> None:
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
    ) -> None:
        self._origin = origin
        self._token_provider = token_provider

    def resolve_endpoint_url(self) -> str:
        origin = (
            self._origin
            or os.environ.get("RESEARCH_WEB_MCP_HARNESS_ORIGIN")
            or os.environ.get("RESEARCH_WEB_INTERNAL_URL")
            or "http://127.0.0.1:8088"
        ).rstrip("/")
        if origin.endswith("/mcp/harness"):
            return origin
        return f"{origin}/mcp/harness"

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
        """Write a private 0600 per-turn MCP config inside .control/ (never in user workspace)."""
        url = self.resolve_endpoint_url()
        token = self.resolve_scoped_token(session_id, turn_id)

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
    parsed = _try_parse_json(result)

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
            excerpt = rec.get("summary") or rec.get("excerpt")
            if not excerpt and isinstance(rec.get("row_count"), int):
                excerpt = f"返回 {rec['row_count']} 条 DataHub 记录"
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
