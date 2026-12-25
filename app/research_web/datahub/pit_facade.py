"""Formal DataHub read-only PIT lake, external calendar fetch, and legacy query facade.

Centralizes all access to the local PIT SQLite lake (`app.research_web.pit_lake`),
bounded external calendar JSON fetches, and legacy capability -> registered tool
resolution inside `app.research_web.datahub` so non-DataHub business modules never
bypass DataHub or directly open raw storage / external endpoints (R10/R11/R21).
"""

from __future__ import annotations

import json
import sqlite3
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import Any

from core.observability import get_logger

from .. import pit_lake as _pit_lake
from .. import tenant_policy
from .contracts import BusinessQuery

log = get_logger(__name__)

# Re-exported read-only lake contract symbols (dynamic delegation keeps monkeypatches intact).
LakeDenied = _pit_lake.LakeDenied
DB = _pit_lake.DB
DEFAULT_ROOT = _pit_lake.DEFAULT_ROOT
LOCAL_ROOT = _pit_lake.LOCAL_ROOT
ROOT_KEYS = _pit_lake.ROOT_KEYS

_CAPABILITY_DEFAULT_TOOLS: dict[str, str] = {
    "search_assets": "search_assets",
    "trading_calendar": "get_trading_calendar",
    "market_snapshot": "get_stock_quote",
    "market_bars": "get_stock_kline",
    "stock_profile": "get_stock_profile",
    "financials": "get_stock_financials",
    "holders_events": "get_stock_holders_events",
    "flow_margin": "get_stock_flow_margin",
    "stock_board": "get_stock_board",
    "consensus": "get_stock_consensus",
    "risk_metrics": "get_stock_risk_metrics",
    "fund_data": "get_fund_kline",
    "index_data": "get_index_kline",
    "bond_data": "get_bond_market_data",
    "announcements": "search_announcements",
    "search_news": "get_financial_news",
    "search_research": "search_research_reports",
    "economic_data": "get_economic_series",
    "economic_calendar": "get_economic_calendar",
    "database_schema": "get_database_schema",
    "table_query": "query_database_table",
    "external_data": "query_external_dataset",
    "derivatives_data": "get_commodity_spot",
    "industry_alt_data": "get_industry_chain_metrics",
    "quant_factor_data": "search_quant_factors",
}


def private_home() -> Path | None:
    """Return the manager-owned tenant private home if non-primary tenant isolation is active."""
    return _pit_lake.private_home()


def check_private_path(path: Path) -> None:
    """Validate that `path` respects tenant private-home confinement (no symlinks/escapes)."""
    _pit_lake.check_private_path(path)


def select_root() -> Path:
    """Resolve the active PIT lake root directory through DataHub governance."""
    return _pit_lake.select_root()


def resolve_lake_db_path() -> tuple[Path, Path]:
    """Return `(lake_root, sqlite_db_path)` through DataHub governance."""
    root = select_root()
    return root, root / _pit_lake.DB


def open_readonly(path: Path) -> sqlite3.Connection:
    """Open the PIT lake SQLite file strictly in `mode=ro` with audit logging on denial/error."""
    try:
        return _pit_lake.open_readonly(path)
    except _pit_lake.LakeDenied:
        log.warning("datahub_pit_lake_denied", db_name=path.name)
        raise
    except (sqlite3.Error, OSError) as exc:
        log.warning("datahub_pit_lake_open_failed", error_type=type(exc).__name__)
        raise


def open_pit_read_connection(db_path: Path | None = None) -> sqlite3.Connection | None:
    """Resolve and open the PIT lake in read-only mode, returning `None` if absent."""
    resolved = db_path if db_path is not None else (select_root() / _pit_lake.DB)
    check_private_path(resolved)
    if not resolved.is_file():
        return None
    return open_readonly(resolved)


def fetch_calendar_json(
    url: str,
    *,
    allowed_hosts: frozenset[str],
    user_agent: str,
    timeout: float = 4.5,
) -> Any:
    """Fetch bounded public calendar JSON through DataHub with tenant & host allowlist guards."""
    if tenant_policy.local_data_bridge_required():
        log.warning("datahub_calendar_fetch_denied_non_primary_tenant")
        raise PermissionError("calendar_external_fetch_denied_in_non_primary_tenant")
    parsed = urllib.parse.urlparse(url)
    if parsed.scheme != "https" or parsed.hostname not in allowed_hosts:
        log.warning("datahub_calendar_fetch_host_denied", host=str(parsed.hostname or ""))
        raise ValueError(f"calendar_host_not_allowed:{parsed.hostname}")
    req = urllib.request.Request(
        url, headers={"User-Agent": user_agent, "Accept": "application/json"}
    )
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            raw = resp.read().decode("utf-8-sig", errors="ignore")
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        log.warning(
            "datahub_calendar_fetch_failed",
            host=parsed.hostname,
            error_type=type(exc).__name__,
        )
        raise
    return json.loads(raw)


def resolve_registered_tool_for_query(query: BusinessQuery) -> str | None:
    """Map a `BusinessQuery` to its canonical registered DataHub tool name."""
    cap = query.capability
    params = query.parameters or {}
    if cap == "fund_data":
        dataset = str(params.get("dataset") or "").lower()
        if dataset in {"quote", "realtime", "snapshot"}:
            return "get_fund_quote"
        if dataset in {"detail", "profile", "holdings", "basic"}:
            return "get_fund_detail"
        return "get_fund_kline"
    if cap == "index_data":
        dataset = str(params.get("dataset") or "").lower()
        if dataset in {"quote", "snapshot"}:
            return "get_index_quote"
        if dataset in {"constituents", "members", "weights"}:
            return "get_index_constituents"
        if dataset in {"profile", "basic"}:
            return "get_index_profile"
        return "get_index_kline"
    if cap == "external_data" and query.source == "ext_golddata":
        dataset = str(params.get("dataset") or "").lower()
        if dataset == "stock-news":
            return "get_financial_news"
    return _CAPABILITY_DEFAULT_TOOLS.get(cap)


def build_registered_tool_call_for_recipe(
    item: dict[str, Any],
) -> tuple[str, dict[str, Any], dict[str, Any]] | None:
    """Convert a report recipe entry into `(tool_name, arguments, overrides)` when representable."""
    explicit_tool = item.get("tool_name")
    params = dict(item.get("parameters") or {})
    overrides = {
        "source": item["source"],
        "allow_fallback": False,
        "refresh": bool(item.get("refresh", True)),
    }
    if isinstance(explicit_tool, str) and explicit_tool.strip():
        return explicit_tool.strip(), params, overrides
    cap = item.get("capability")
    if cap == "search_news":
        args: dict[str, Any] = {}
        if params.get("query") is not None:
            args["query"] = params["query"]
        if params.get("limit") is not None:
            args["limit"] = params["limit"]
        if item.get("source") == "cnstock":
            args["source"] = "cnstock"
            if params.get("dataset") is not None:
                args["content_type"] = params["dataset"]
            for key in ("channel", "start_date", "end_date"):
                if params.get(key) is not None:
                    args[key] = params[key]
        return "get_financial_news", args, overrides
    if cap == "external_data" and params.get("dataset"):
        args = {"source": item["source"], "dataset": params["dataset"]}
        if params.get("arguments_json") is not None:
            args["arguments_json"] = params["arguments_json"]
        return "query_external_dataset", args, overrides
    return None
