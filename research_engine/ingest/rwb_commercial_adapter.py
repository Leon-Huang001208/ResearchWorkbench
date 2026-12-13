"""Sanctioned RWB Commercial Data Source Adapter (Wind / Tinysoft / Huayuan / Guosheng / Guojin / Zhiqiu).

Strict security boundary:
- NEVER reads, probes, or bypasses OS Keychain or credential files directly.
- Connects ONLY via the user's explicitly configured RWB Harness MCP endpoint
  (`RWB_HARNESS_URL`, e.g. `http://127.0.0.1:3081/mcp/harness`) and revocable Bearer PAT
  (`RWB_HARNESS_PAT`).
- Fails closed with a structured readiness report when credentials/PAT are absent.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any

import httpx

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH
from research_engine.ingest.lake_store import connect_research, upsert_many, utc_now_iso

DEFAULT_HARNESS_URL = "http://127.0.0.1:3081/mcp/harness"


def _mcp_call(
    url: str,
    token: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    timeout: float = 20.0,
) -> dict[str, Any]:
    payload = {
        "jsonrpc": "2.0",
        "id": 1,
        "method": "tools/call",
        "params": {"name": tool_name, "arguments": arguments or {}},
    }
    resp = httpx.post(
        url,
        json=payload,
        headers={"Authorization": f"Bearer {token}", "Content-Type": "application/json"},
        timeout=timeout,
    )
    resp.raise_for_status()
    body = resp.json()
    if "error" in body:
        raise RuntimeError(f"MCP error: {body['error']}")
    res = body.get("result") or {}
    if res.get("isError"):
        raise RuntimeError(f"MCP tool error: {res.get('content')}")
    return res.get("structuredContent") or json.loads(res["content"][0]["text"])


def probe_rwb_commercial_readiness(
    harness_url: str | None = None,
    pat_token: str | None = None,
) -> dict[str, Any]:
    """Check which RWB commercial DataHub sources are callable via authorized Harness PAT."""
    url = harness_url or os.environ.get("RWB_HARNESS_URL") or DEFAULT_HARNESS_URL
    token = pat_token or os.environ.get("RWB_HARNESS_PAT") or ""
    if not token:
        return {
            "authorized": False,
            "reason": "RWB_HARNESS_PAT_NOT_SET",
            "harness_url": url,
            "callable_commercial_sources": [],
            "guidance": (
                "商业数据源受系统凭据库保护。请在 RWB 网页端「设置 → MCP 接入」签发个人 Bearer PAT，"
                "设置环境变量 RWB_HARNESS_PAT=rwb_pat_... 后执行本适配器即可通过正式 DataHub 同步一致预期与深度研报。"
            ),
        }
    try:
        catalog = _mcp_call(url, token, "rwb_datahub_catalog", {})
    except Exception as exc:
        return {
            "authorized": False,
            "reason": f"HARNESS_CALL_FAILED:{type(exc).__name__}",
            "detail": str(exc)[:200],
            "harness_url": url,
            "callable_commercial_sources": [],
        }

    sources = catalog.get("sources") or []
    callable_comm = [
        {
            "id": s.get("id"),
            "name": s.get("name"),
            "fee": s.get("fee"),
            "callable": bool((s.get("readiness") or {}).get("callable")),
            "allowed": bool((s.get("readiness") or {}).get("allowed")),
        }
        for s in sources
        if (s.get("readiness") or {}).get("callable") and (s.get("readiness") or {}).get("allowed")
    ]
    return {
        "authorized": True,
        "harness_url": url,
        "total_sources": len(sources),
        "callable_commercial_sources": callable_comm,
        "checked_at": utc_now_iso(),
    }


def sync_consensus_via_rwb_harness(
    symbols: list[str],
    *,
    harness_url: str | None = None,
    pat_token: str | None = None,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Optionally enrich PIT consensus & analyst forecasts when RWB_HARNESS_PAT is explicitly provided."""
    status = probe_rwb_commercial_readiness(harness_url=harness_url, pat_token=pat_token)
    if not status.get("authorized"):
        return {"synced": 0, "status": status}

    url = status["harness_url"]
    token = pat_token or os.environ["RWB_HARNESS_PAT"]
    rows_to_insert: list[tuple[Any, ...]] = []
    errors: list[str] = []

    for sym in symbols:
        try:
            res = _mcp_call(
                url,
                token,
                "rwb_datahub_execute_tool",
                {"tool_name": "get_stock_research_reports", "arguments": {"asset": sym, "limit": 20}},
            )
            items = res.get("rows") or res.get("items") or []
            for it in items:
                pub = str(it.get("published_at") or it.get("date") or "")[:10]
                if not pub:
                    continue
                rows_to_insert.append(
                    (
                        sym, pub, pub, "consensus_report",
                        None, None, None, None, None, None, None, None,
                        str(it.get("rating") or ""),
                        None, None,
                        json.dumps(it, ensure_ascii=False),
                        "rwb_harness_commercial",
                    )
                )
        except Exception as exc:
            errors.append(f"{sym}:{type(exc).__name__}")

    inserted = 0
    if rows_to_insert:
        fin_cols = [
            "symbol", "stat_date", "available_at", "report_type",
            "roe_avg", "net_profit", "np_margin", "gp_margin", "eps_ttm",
            "yoy_ni", "yoy_equity", "cash_div_ps", "forecast_type",
            "forecast_chg_up", "forecast_chg_down", "raw_json", "source",
        ]
        with connect_research(db_path=db_path) as conn:
            inserted = upsert_many(conn, "financials_pit", fin_cols, rows_to_insert)

    return {
        "synced": inserted,
        "symbols_attempted": len(symbols),
        "errors": errors[:10],
        "status": status,
    }
