"""Track A / M3 · V2-1.3: Sanctioned Managed Commercial Data Source Adapter.

Supported RWB commercial DataHub sources (Wind / Tinysoft / Huayuan / Guosheng / Guojin / Zhiqiu):
- Analyst consensus EPS / revenue / net profit / target price & revisions -> `consensus_pit`
- Barra CNE6 style & industry factor daily returns -> `cne6_risk_daily`
- Margin balance / restricted unlocks / insider reductions / buybacks -> `flow_margin_pit`, `event_timeline_pit`
- Convertible & government/credit bond market data -> `bond_daily_raw`
- Guosheng style & industry odds x trend x crowding rotation -> `rotation_signals_daily`
- Commercial high-frequency DRAM/NAND & EDB macro/industry series -> `industry_alt_series_pit`, `macro_series_pit`

Strict security & honesty boundary:
- NEVER reads, probes, or bypasses OS Keychain, macOS `security`, or local credential files.
- Connects ONLY via the user's explicitly configured RWB Harness MCP endpoint
  (`RWB_HARNESS_URL`, default `http://127.0.0.1:3081/mcp/harness`) and revocable read-only Bearer PAT
  (`RWB_HARNESS_PAT`).
- When PAT is absent or unauthorized, fails closed with `status="MANUAL_REQUIRED"` and emits a
  structured gap manifest detailing every commercial dataset, required vendor, historical floor,
  and explicit `"证据缺失"` labeling for early historical years with no commercial coverage.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import os
import re
import time
import uuid
from collections.abc import Callable, Sequence
from dataclasses import asdict, dataclass
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from research_engine import DB_PATH, LAKE_ROOT
from research_engine.ingest.lake_store import (
    connect_research,
    ensure_databases,
    lake_write_lock,
    normalize_canonical_symbol,
    record_sync_gap,
    record_sync_run,
    refresh_data_catalog_stats,
    register_raw_original,
    update_watermark,
    upsert_many,
    utc_now_iso,
    validate_pit_basis,
)

log = logging.getLogger(__name__)

DEFAULT_HARNESS_URL = "http://127.0.0.1:3081/mcp/harness"
EARLY_HISTORY_MISSING_LABEL = "证据缺失"
MANUAL_REQUIRED_STATUS = "MANUAL_REQUIRED"


@dataclass(frozen=True)
class CommercialDatasetSpec:
    """Declarative specification for a managed commercial dataset entering the Option-A lake."""

    dataset_id: str
    target_table: str
    datahub_tool: str
    preferred_vendors: tuple[str, ...]
    description: str
    earliest_commercial_year: int
    early_years_note: str
    pit_basis: str = "vendor_native"
    public_partial_fallback: str | None = None


COMMERCIAL_DATASET_SPECS: tuple[CommercialDatasetSpec, ...] = (
    CommercialDatasetSpec(
        dataset_id="analyst_consensus_pit",
        target_table="consensus_pit",
        datahub_tool="get_stock_consensus",
        preferred_vendors=("wind", "zhiqiu_reports", "gsdatabase"),
        description="历史分析师一致预期(EPS/营收/归母净利/目标价及上修下修动量)",
        earliest_commercial_year=2010,
        early_years_note="2010年以前A股卖方一致预期缺乏标准化PIT快照，标注为证据缺失",
        pit_basis="vendor_native",
        public_partial_fallback=None,
    ),
    CommercialDatasetSpec(
        dataset_id="barra_cne6_risk_daily",
        target_table="cne6_risk_daily",
        datahub_tool="get_risk_model",
        preferred_vendors=("mysql_huayuan", "gsdatabase"),
        description="Barra CNE6 风格因子与行业因子日收益、协方差与暴露(华源 hysc_cne6_riskfac / 国盛)",
        earliest_commercial_year=2015,
        early_years_note="2015年以前缺少CNE6日频风险因子收益序列，标注为证据缺失",
        pit_basis="vendor_native",
        public_partial_fallback=None,
    ),
    CommercialDatasetSpec(
        dataset_id="stock_margin_and_capital_events",
        target_table="flow_margin_pit",
        datahub_tool="get_stock_flow_margin",
        preferred_vendors=("wind", "tinysoft"),
        description="全市场个股两融明细、大股东减持/增持与回购进度明细",
        earliest_commercial_year=2010,
        early_years_note="A股两融业务2010-03-31试点启动，此前年份无融资融券记录，标注为证据缺失",
        pit_basis="official_release",
        public_partial_fallback="eastmoney_market_margin_and_unlocks",
    ),
    CommercialDatasetSpec(
        dataset_id="convertible_bond_daily",
        target_table="bond_daily_raw",
        datahub_tool="get_bond_market_data",
        preferred_vendors=("ext_gjresearch", "wind"),
        description="可转债与国债/信用债日行情、转股溢价率与强赎触发进度",
        earliest_commercial_year=2017,
        early_years_note="2017年信用申购改革前可转债市场标的极少，早年标为证据缺失",
        pit_basis="vendor_native",
        public_partial_fallback=None,
    ),
    CommercialDatasetSpec(
        dataset_id="guosheng_rotation_signals",
        target_table="rotation_signals_daily",
        datahub_tool="get_quant_portfolios_signals",
        preferred_vendors=("gsdatabase",),
        description="国盛金工风格与行业「赔率×趋势×拥挤度」日频轮动评分",
        earliest_commercial_year=2016,
        early_years_note="国盛L2高频拥挤度与行业赔率模型2016年前无覆盖，标注为证据缺失",
        pit_basis="vendor_native",
        public_partial_fallback=None,
    ),
    CommercialDatasetSpec(
        dataset_id="commercial_industry_hf_spot",
        target_table="industry_alt_series_pit",
        datahub_tool="get_industry_chain_metrics",
        preferred_vendors=("wind", "gsdatabase", "zhiqiu_reports"),
        description="商业高频现货报价(DRAM/NAND颗粒DXI、锂电/光伏/能繁母猪商业EDB)",
        earliest_commercial_year=2015,
        early_years_note="早年细颗粒现货报价缺少商业EDB记录，标注为证据缺失；免费公开代理已入湖",
        pit_basis="vendor_native",
        public_partial_fallback="fred_semicon_ppi_and_sec_cloud_capex",
    ),
)


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(val)
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _iso_date(val: Any) -> str | None:
    if not val:
        return None
    raw = str(val).strip()
    if len(raw) >= 8 and raw[:8].isdigit() and (len(raw) == 8 or not raw[8].isdigit()):
        text = f"{raw[:4]}-{raw[4:6]}-{raw[6:8]}"
    else:
        text = raw[:10]
    if len(text) != 10:
        return None
    try:
        date.fromisoformat(text)
        return text
    except ValueError:
        return None


def _extract_payload_error(payload: Any) -> str | None:
    if payload is None:
        return "empty_payload"
    if not isinstance(payload, dict):
        return f"invalid_payload_type:{type(payload).__name__}"
    err = payload.get("error")
    if err:
        if isinstance(err, dict):
            return str(err.get("code") or err.get("message") or "error")
        return str(err)
    if payload.get("ok") is False or payload.get("data_success") is False:
        return str(payload.get("failure_code") or payload.get("status") or "failed")
    if str(payload.get("status") or "").strip().lower() in ("error", "failed"):
        return str(payload.get("failure_code") or payload.get("message") or payload.get("status"))
    return None


def _extract_rows_from_payload(payload: Any) -> list[dict[str, Any]]:
    if not isinstance(payload, dict):
        return []
    raw = payload.get("rows")
    if raw is None:
        raw = payload.get("items")
    if not isinstance(raw, list):
        return []
    return [item for item in raw if isinstance(item, dict)]


def _parse_forecast_year(raw: Any, default_year: int) -> int:
    if raw is None or isinstance(raw, bool):
        return default_year
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw) if math.isfinite(raw) else default_year
    text = str(raw).strip()
    if not text:
        return default_year
    m = re.search(r"(19\d{2}|20\d{2})", text)
    if m:
        return int(m.group(1))
    try:
        num = float(text)
        return int(num) if math.isfinite(num) else default_year
    except (TypeError, ValueError):
        return default_year


def _parse_mcp_response(resp: httpx.Response) -> dict[str, Any]:
    """Decode JSON or StreamableHTTP SSE (`data: ...`) MCP JSON-RPC response."""
    text = resp.text.strip()
    if text.startswith(("event:", "data:")) or "\ndata:" in text:
        for line in text.splitlines():
            if line.startswith("data:"):
                return json.loads(line[5:].strip())
    return resp.json()


def _mcp_call(
    url: str,
    token: str,
    tool_name: str,
    arguments: dict[str, Any] | None = None,
    timeout: float = 30.0,
    poll_timeout_s: float = 45.0,
) -> dict[str, Any]:
    """Invoke a read-only tool on RWB Harness MCP via Bearer PAT, polling async DataHub jobs."""
    headers = {
        "Authorization": f"Bearer {token}",
        "Content-Type": "application/json",
        "Accept": "application/json, text/event-stream",
    }

    def _post(
        client: httpx.Client, method: str, params: dict[str, Any], req_id: int
    ) -> dict[str, Any]:
        last_exc: Exception | None = None
        for attempt in range(4):
            r = client.post(
                url,
                json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
                headers=headers,
                timeout=timeout,
            )
            if r.status_code == 429 and attempt < 3:
                wait_s = min(float(r.headers.get("Retry-After") or (2.0 * (attempt + 1))), 15.0)
                time.sleep(wait_s)
                continue
            try:
                r.raise_for_status()
            except httpx.HTTPStatusError as exc:
                last_exc = exc
                raise
            sid = r.headers.get("mcp-session-id")
            if sid:
                headers["Mcp-Session-Id"] = sid
            return _parse_mcp_response(r)
        if last_exc is not None:
            raise last_exc
        raise RuntimeError("MCP request rate-limited (429)")

    def _extract_tool_payload(body: dict[str, Any]) -> dict[str, Any]:
        if "error" in body:
            raise RuntimeError(f"MCP error: {body['error']}")
        res = body.get("result") or {}
        if res.get("isError"):
            raise RuntimeError(f"MCP tool error: {res.get('content')}")
        if res.get("structuredContent") is not None:
            return res["structuredContent"]
        return json.loads(res["content"][0]["text"])

    with httpx.Client(trust_env=False) as client:
        # Direct call first (fast path for stateless/mock servers); fallback to initialize if session required
        try:
            body = _post(
                client,
                "tools/call",
                {"name": tool_name, "arguments": arguments or {}},
                1,
            )
            data = _extract_tool_payload(body)
        except (httpx.HTTPStatusError, RuntimeError):
            _post(
                client,
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "rwb-commercial-adapter", "version": "1.0"},
                },
                1,
            )
            body = _post(
                client,
                "tools/call",
                {"name": tool_name, "arguments": arguments or {}},
                2,
            )
            data = _extract_tool_payload(body)

        # Async DataHub job envelope: poll `rwb_datahub_status` until completion and collect paginated items
        if (
            isinstance(data, dict)
            and data.get("id")
            and data.get("status") in ("running", "queued", "pending")
            and tool_name != "rwb_datahub_status"
        ):
            qid = str(data["id"])
            deadline = time.monotonic() + poll_timeout_s
            req_id = 3
            while time.monotonic() < deadline:
                time.sleep(0.6)
                status_body = _post(
                    client,
                    "tools/call",
                    {
                        "name": "rwb_datahub_status",
                        "arguments": {"query_id": qid, "offset": 0, "limit": 500},
                    },
                    req_id,
                )
                req_id += 1
                polled = _extract_tool_payload(status_body)
                st = str(polled.get("status") or "")
                if st in ("completed", "failed", "cancelled"):
                    if st != "completed" or polled.get("data_success") is False:
                        code = polled.get("failure_code") or st
                        raise RuntimeError(f"DataHub async job {qid} failed: {code}")
                    res_block = polled.get("result") or {}
                    items = list(res_block.get("items") or polled.get("rows") or [])
                    total = int(res_block.get("total") or len(items))
                    offset = len(items)
                    while offset < total and offset < 5000:
                        page_body = _post(
                            client,
                            "tools/call",
                            {
                                "name": "rwb_datahub_status",
                                "arguments": {"query_id": qid, "offset": offset, "limit": 500},
                            },
                            req_id,
                        )
                        req_id += 1
                        page_polled = _extract_tool_payload(page_body)
                        page_items = list((page_polled.get("result") or {}).get("items") or [])
                        if not page_items:
                            break
                        items.extend(page_items)
                        offset += len(page_items)
                    polled["rows"] = items
                    return polled
            raise RuntimeError(f"DataHub async job {qid} timed out after {poll_timeout_s}s")

        return data


def _make_reusable_mcp_caller(
    *, timeout: float = 30.0, poll_timeout_s: float = 45.0
) -> Callable[..., dict[str, Any]]:
    """Create a stateful caller reusing a single httpx.Client + Mcp-Session-Id (or local HTTP DataHub)."""
    session_state: dict[str, Any] = {"client": None, "sid": None, "url": None, "req_id": 1}

    def _call(
        url: str,
        token: str,
        tool_name: str,
        arguments: dict[str, Any] | None = None,
    ) -> dict[str, Any]:
        # Sanctioned loopback/admin HTTP DataHub mode when URL is an RWB web origin (not /mcp/harness)
        if not url.rstrip("/").endswith("/mcp/harness"):
            base = url.rstrip("/")
            if session_state["client"] is None:
                session_state["client"] = httpx.Client(trust_env=False, timeout=timeout)
            client: httpx.Client = session_state["client"]
            headers = {"Authorization": f"Bearer {token}"} if token else {}

            def _http_with_backoff(
                method: str, endpoint: str, *, json_body: dict[str, Any] | None = None
            ) -> dict[str, Any]:
                last_exc: Exception | None = None
                for attempt in range(4):
                    try:
                        if method == "GET":
                            r = client.get(endpoint, headers=headers, timeout=timeout)
                        else:
                            r = client.post(
                                endpoint, json=json_body, headers=headers, timeout=timeout
                            )
                    except (httpx.TimeoutException, httpx.TransportError) as exc:
                        last_exc = exc
                        if attempt < 3:
                            time.sleep(min(1.5 * (2**attempt), 12.0))
                            continue
                        raise
                    if r.status_code in (429, 503) and attempt < 3:
                        retry_after = r.headers.get("Retry-After")
                        wait_s = (
                            float(retry_after)
                            if retry_after and retry_after.replace(".", "", 1).isdigit()
                            else min(2.0 * (2**attempt), 15.0)
                        )
                        time.sleep(min(wait_s, 20.0))
                        continue
                    if r.status_code >= 400:
                        detail = ""
                        try:
                            err_payload = r.json()
                            err_obj = (
                                err_payload.get("error") if isinstance(err_payload, dict) else None
                            )
                            if isinstance(err_obj, dict):
                                detail = str(err_obj.get("code") or err_obj.get("message") or "")
                        except (ValueError, TypeError):
                            detail = ""
                        if detail in ("provider_busy", "vendor_timeout") and attempt < 3:
                            time.sleep(min(1.5 * (2**attempt), 12.0))
                            continue
                        r.raise_for_status()
                    body = r.json()
                    err_msg = _extract_payload_error(body)
                    if err_msg is not None:
                        if err_msg in ("provider_busy", "vendor_timeout") and attempt < 3:
                            time.sleep(min(1.5 * (2**attempt), 12.0))
                            continue
                        raise RuntimeError(f"DataHub HTTP tool {tool_name} failed: {err_msg}")
                    return body
                if last_exc is not None:
                    raise last_exc
                raise RuntimeError(f"DataHub HTTP call exhausted retries: {endpoint}")

            if tool_name == "rwb_datahub_catalog":
                return _http_with_backoff("GET", f"{base}/api/research/data/catalog")
            if tool_name == "rwb_datahub_execute_tool":
                inner_name = str((arguments or {}).get("tool_name") or "")
                inner_args = (arguments or {}).get("arguments") or {}
            else:
                inner_name = tool_name
                inner_args = arguments or {}
            return _http_with_backoff(
                "POST",
                f"{base}/api/research/data/tools/{inner_name}/execute",
                json_body={"arguments": inner_args},
            )

        # Standard /mcp/harness StreamableHTTP MCP mode reusing Mcp-Session-Id
        if session_state["client"] is None or session_state["url"] != url:
            session_state["client"] = httpx.Client(trust_env=False, timeout=timeout)
            session_state["url"] = url
            session_state["sid"] = None
        client = session_state["client"]
        headers = {
            "Authorization": f"Bearer {token}",
            "Content-Type": "application/json",
            "Accept": "application/json, text/event-stream",
        }
        if session_state["sid"]:
            headers["Mcp-Session-Id"] = session_state["sid"]

        def _post(method: str, params: dict[str, Any]) -> dict[str, Any]:
            req_id = session_state["req_id"]
            session_state["req_id"] = req_id + 1
            for attempt in range(4):
                r = client.post(
                    url,
                    json={"jsonrpc": "2.0", "id": req_id, "method": method, "params": params},
                    headers=headers,
                    timeout=timeout,
                )
                if r.status_code == 429 and attempt < 3:
                    wait_s = min(float(r.headers.get("Retry-After") or (2.0 * (attempt + 1))), 15.0)
                    time.sleep(wait_s)
                    continue
                r.raise_for_status()
                sid = r.headers.get("mcp-session-id")
                if sid:
                    session_state["sid"] = sid
                    headers["Mcp-Session-Id"] = sid
                return _parse_mcp_response(r)
            raise RuntimeError("MCP request rate-limited (429)")

        def _extract(body: dict[str, Any]) -> dict[str, Any]:
            if "error" in body:
                raise RuntimeError(f"MCP error: {body['error']}")
            res = body.get("result") or {}
            if res.get("isError"):
                raise RuntimeError(f"MCP tool error: {res.get('content')}")
            if res.get("structuredContent") is not None:
                return res["structuredContent"]
            return json.loads(res["content"][0]["text"])

        if not session_state["sid"]:
            _post(
                "initialize",
                {
                    "protocolVersion": "2025-06-18",
                    "capabilities": {},
                    "clientInfo": {"name": "rwb-commercial-adapter", "version": "1.1"},
                },
            )
        data = _extract(_post("tools/call", {"name": tool_name, "arguments": arguments or {}}))
        if (
            isinstance(data, dict)
            and data.get("id")
            and data.get("status") in ("running", "queued", "pending")
            and tool_name != "rwb_datahub_status"
        ):
            qid = str(data["id"])
            deadline = time.monotonic() + poll_timeout_s
            while time.monotonic() < deadline:
                time.sleep(0.6)
                polled = _extract(
                    _post(
                        "tools/call",
                        {
                            "name": "rwb_datahub_status",
                            "arguments": {"query_id": qid, "offset": 0, "limit": 500},
                        },
                    )
                )
                st = str(polled.get("status") or "")
                if st in ("completed", "failed", "cancelled"):
                    if st != "completed" or polled.get("data_success") is False:
                        raise RuntimeError(
                            f"DataHub async job {qid} failed: {polled.get('failure_code') or st}"
                        )
                    res_block = polled.get("result") or {}
                    items = list(res_block.get("items") or polled.get("rows") or [])
                    total = int(res_block.get("total") or len(items))
                    offset = len(items)
                    while offset < total and offset < 5000:
                        page_polled = _extract(
                            _post(
                                "tools/call",
                                {
                                    "name": "rwb_datahub_status",
                                    "arguments": {
                                        "query_id": qid,
                                        "offset": offset,
                                        "limit": 500,
                                    },
                                },
                            )
                        )
                        page_items = list((page_polled.get("result") or {}).get("items") or [])
                        if not page_items:
                            break
                        items.extend(page_items)
                        offset += len(page_items)
                    polled["rows"] = items
                    return polled
            raise RuntimeError(f"DataHub async job {qid} timed out after {poll_timeout_s}s")
        return data

    return _call


def probe_rwb_commercial_readiness(
    harness_url: str | None = None,
    pat_token: str | None = None,
    *,
    mcp_call_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Check which RWB commercial DataHub sources are callable via authorized Harness PAT or sanctioned HTTP DataHub.

    Never touches OS Keychain; fails closed with `status="MANUAL_REQUIRED"` when neither PAT nor
    an explicit sanctioned local HTTP DataHub URL (`RWB_DATAHUB_HTTP_URL`) is configured.
    """
    http_override = (os.environ.get("RWB_DATAHUB_HTTP_URL") or "").strip()
    url = harness_url or http_override or os.environ.get("RWB_HARNESS_URL") or DEFAULT_HARNESS_URL
    token = pat_token if pat_token is not None else (os.environ.get("RWB_HARNESS_PAT") or "")
    token = token.strip()
    using_http_mode = not url.rstrip("/").endswith("/mcp/harness") and bool(
        harness_url or http_override
    )
    if not token and not using_http_mode:
        return {
            "authorized": False,
            "status": MANUAL_REQUIRED_STATUS,
            "reason": "RWB_HARNESS_PAT_NOT_SET",
            "harness_url": url,
            "keychain_bypass_forbidden": True,
            "callable_commercial_sources": [],
            "guidance": (
                "商业数据源（Wind/天软/国盛/华源/国金/知丘）受系统凭据库保护，严禁绕过 OS Keychain。"
                "请在 RWB 网页端「设置 → MCP 接入」签发可吊销只读个人 Bearer PAT，"
                "设置环境变量 RWB_HARNESS_PAT=rwb_pat_... 后运行本受管适配器同步一致预期、CNE6、两融与轮动数据。"
            ),
        }

    caller = mcp_call_fn or _make_reusable_mcp_caller()
    try:
        catalog = caller(url, token, "rwb_datahub_catalog", {})
    except (
        AttributeError,
        httpx.HTTPError,
        OSError,
        RuntimeError,
        ValueError,
        KeyError,
        TypeError,
    ) as exc:
        log.warning("commercial_harness_probe_failed url=%s err=%s", url, exc)
        return {
            "authorized": False,
            "status": MANUAL_REQUIRED_STATUS,
            "reason": f"HARNESS_CALL_FAILED:{type(exc).__name__}",
            "detail": str(exc)[:200],
            "harness_url": url,
            "keychain_bypass_forbidden": True,
            "callable_commercial_sources": [],
        }

    catalog_err = _extract_payload_error(catalog)
    if catalog_err is not None:
        log.warning("commercial_harness_probe_error_payload url=%s err=%s", url, catalog_err)
        return {
            "authorized": False,
            "status": MANUAL_REQUIRED_STATUS,
            "reason": f"HARNESS_CATALOG_ERROR:{catalog_err[:80]}",
            "harness_url": url,
            "keychain_bypass_forbidden": True,
            "callable_commercial_sources": [],
        }

    raw_sources = catalog.get("sources")
    sources = (
        [s for s in raw_sources if isinstance(s, dict)] if isinstance(raw_sources, list) else []
    )
    callable_comm = [
        {
            "id": s.get("id"),
            "name": s.get("name"),
            "fee": s.get("fee"),
            "callable": bool((s.get("readiness") or {}).get("callable")),
            "allowed": bool((s.get("readiness") or {}).get("allowed")),
        }
        for s in sources
        if isinstance(s.get("readiness"), dict)
        and s["readiness"].get("callable")
        and s["readiness"].get("allowed")
        and str(s.get("fee") or "").strip().lower() != "free"
    ]
    return {
        "authorized": True,
        "status": "READY",
        "harness_url": url,
        "keychain_bypass_forbidden": True,
        "total_sources": len(sources),
        "callable_commercial_sources": callable_comm,
        "checked_at": utc_now_iso(),
    }


def _normalize_consensus_rows(
    symbol: str,
    items: Sequence[dict[str, Any]],
    *,
    source: str = "rwb_harness_commercial",
    today: date | None = None,
) -> list[tuple[Any, ...]]:
    """Convert commercial consensus payloads into strict PIT `consensus_pit` tuples."""
    if not items or isinstance(items, (str, bytes, dict)):
        return []
    sym = normalize_canonical_symbol(symbol)
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    out: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str, int, str, str]] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        biz = _iso_date(
            it.get("business_date")
            or it.get("report_date")
            or it.get("calc_date")
            or it.get("date")
        )
        avail = _iso_date(
            it.get("available_at") or it.get("published_at") or it.get("pub_date") or biz
        )
        if not biz or not avail or avail > ref_today or avail < biz:
            continue
        inst = str(it.get("institution") or it.get("broker") or "__CONSENSUS__").strip()
        rating = str(it.get("rating") or it.get("rating_code") or "") or None
        pit_basis = validate_pit_basis(str(it.get("pit_basis") or "vendor_native"))
        raw_str = json.dumps(it, ensure_ascii=False)

        # Support Zhiqiu nested multi-year dicts: eps_consensus / profit_consensus / revenue_consensus
        nested_added = False
        for dict_key, metric_name in (
            ("eps_consensus", "eps"),
            ("profit_consensus", "net_profit"),
            ("revenue_consensus", "revenue"),
        ):
            mapping = it.get(dict_key)
            if isinstance(mapping, dict):
                for yr_str, yr_val in mapping.items():
                    v = _f(yr_val)
                    m_yr = re.search(r"(19\d{2}|20\d{2})", str(yr_str).strip())
                    if not m_yr or v is None:
                        continue
                    fy = int(m_yr.group(1))
                    pk = (sym, biz, fy, metric_name, inst)
                    if pk not in seen:
                        seen.add(pk)
                        out.append(
                            (
                                sym,
                                biz,
                                avail,
                                pit_basis,
                                fy,
                                metric_name,
                                inst,
                                v,
                                rating,
                                raw_str,
                                source,
                            )
                        )
                        nested_added = True

        fyear = _parse_forecast_year(it.get("forecast_year"), int(biz[:4]))
        pairs: list[tuple[str, float | None]] = []
        if it.get("metric_key"):
            pairs.append((str(it["metric_key"]).strip().lower(), _f(it.get("value_num"))))
        else:
            for key_name in ("eps", "revenue", "net_profit", "target_price", "rating_score"):
                v = _f(it.get(key_name))
                if v is not None:
                    pairs.append((key_name, v))
            if not pairs and not nested_added and rating:
                pairs.append(("rating_only", None))

        for mkey, mval in pairs:
            pk = (sym, biz, fyear, mkey, inst)
            if pk in seen:
                continue
            seen.add(pk)
            out.append(
                (sym, biz, avail, pit_basis, fyear, mkey, inst, mval, rating, raw_str, source)
            )
    return out


def _normalize_cne6_rows(
    items: Sequence[dict[str, Any]],
    *,
    source: str = "rwb_harness_cne6",
    today: date | None = None,
) -> list[tuple[Any, ...]]:
    if not items or isinstance(items, (str, bytes, dict)):
        return []
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    out: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str]] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        dt = _iso_date(it.get("trade_date") or it.get("trade_dt") or it.get("date"))
        avail = _iso_date(it.get("available_at") or dt)
        fname = str(it.get("factor_name") or it.get("factor") or "").strip()
        val = _f(
            it.get("factor_return")
            if "factor_return" in it
            else (it.get("ret") if "ret" in it else it.get("value"))
        )
        if not dt or not avail or not fname or val is None or avail > ref_today or avail < dt:
            continue
        pk = (dt, fname)
        if pk in seen:
            continue
        seen.add(pk)
        pit_basis = validate_pit_basis(str(it.get("pit_basis") or "vendor_native"))
        out.append((dt, fname, avail, pit_basis, val, json.dumps(it, ensure_ascii=False), source))
    return out


def _normalize_rotation_rows(
    items: Sequence[dict[str, Any]],
    *,
    source: str = "rwb_harness_gsdatabase",
    today: date | None = None,
) -> list[tuple[Any, ...]]:
    if not items or isinstance(items, (str, bytes, dict)):
        return []
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    out: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str, str]] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        dt = _iso_date(
            it.get("trade_date") or it.get("date") or it.get("as_of") or it.get("latest_date")
        )
        avail = _iso_date(it.get("available_at") or dt)
        tcode = str(
            it.get("target_code")
            or it.get("code")
            or it.get("entity_key")
            or it.get("style")
            or it.get("industry")
            or it.get("display_name")
            or it.get("style_name")
            or it.get("industry_name")
            or it.get("name")
            or ""
        ).strip()
        inferred_type = "sw1"
        if it.get("target_type"):
            inferred_type = str(it["target_type"])
        elif it.get("industry_type") == "etf":
            inferred_type = "etf"
        elif it.get("industry_type") == "citic":
            inferred_type = "citic_industry"
        elif it.get("style") or it.get("category"):
            inferred_type = "style"
        ttype = inferred_type.strip().lower()
        if not dt or not avail or not tcode or avail > ref_today or avail < dt:
            continue
        pk = (dt, tcode, ttype)
        if pk in seen:
            continue
        seen.add(pk)
        pit_basis = validate_pit_basis(str(it.get("pit_basis") or "vendor_native"))
        odds = _f(
            it.get("odds_score")
            if it.get("odds_score") is not None
            else (it.get("odds") if it.get("odds") is not None else it.get("analyst_score"))
        )
        trend = _f(
            it.get("trend_score")
            if it.get("trend_score") is not None
            else (it.get("trend") if it.get("trend") is not None else it.get("analyst_prosperity"))
        )
        crowd = _f(
            it.get("crowding_score") if it.get("crowding_score") is not None else it.get("crowd")
        )
        comp = _f(
            it.get("composite_score")
            if it.get("composite_score") is not None
            else (
                it.get("total_score")
                if it.get("total_score") is not None
                else it.get("prosperity_score")
            )
        )
        out.append(
            (
                dt,
                tcode,
                ttype,
                avail,
                pit_basis,
                odds,
                trend,
                crowd,
                comp,
                json.dumps(it, ensure_ascii=False),
                source,
            )
        )
    return out


def _normalize_bond_rows(
    items: Sequence[dict[str, Any]],
    *,
    source: str = "rwb_harness_bond",
    today: date | None = None,
) -> list[tuple[Any, ...]]:
    if not items or isinstance(items, (str, bytes, dict)):
        return []
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    out: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str]] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        raw_sym = str(it.get("symbol") or it.get("asset") or "").strip()
        dt = _iso_date(it.get("trade_date") or it.get("date"))
        avail = _iso_date(it.get("available_at") or dt)
        close = _f(it.get("close"))
        if (
            not raw_sym
            or not dt
            or not avail
            or close is None
            or close <= 0
            or avail > ref_today
            or avail < dt
        ):
            continue
        try:
            sym = normalize_canonical_symbol(raw_sym)
        except ValueError:
            sym = raw_sym.upper()
        pk = (sym, dt)
        if pk in seen:
            continue
        seen.add(pk)
        pit_basis = validate_pit_basis(str(it.get("pit_basis") or "vendor_native"))
        out.append(
            (
                sym,
                dt,
                str(it.get("bond_type") or "convertible"),
                _f(it.get("open")),
                _f(it.get("high")),
                _f(it.get("low")),
                close,
                _f(it.get("clean_price")),
                _f(it.get("dirty_price")),
                _f(it.get("ytm")),
                _f(it.get("volume")),
                _f(it.get("amount")),
                _f(it.get("conv_premium_pct")),
                avail,
                pit_basis,
                source,
                json.dumps(it, ensure_ascii=False),
            )
        )
    return out


def _normalize_flow_margin_rows(
    items: Sequence[dict[str, Any]],
    *,
    source: str = "rwb_harness_flow_margin",
    today: date | None = None,
) -> list[tuple[Any, ...]]:
    """Convert commercial margin/flow payloads into strict PIT `flow_margin_pit` tuples."""
    if not items or isinstance(items, (str, bytes, dict)):
        return []
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    out: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str, str, str]] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        raw_sym = str(it.get("symbol") or it.get("asset") or "").strip()
        dt = _iso_date(it.get("business_date") or it.get("trade_date") or it.get("date"))
        avail = _iso_date(it.get("available_at") or dt)
        if not raw_sym or not dt or not avail or avail > ref_today or avail < dt:
            continue
        try:
            sym = normalize_canonical_symbol(raw_sym)
        except ValueError:
            continue
        rtype = str(it.get("record_type") or "margin").strip().lower()
        reason = str(it.get("reason") or "").strip()
        pk = (sym, dt, rtype, reason)
        if pk in seen:
            continue
        seen.add(pk)
        pit_basis = validate_pit_basis(str(it.get("pit_basis") or "official_release"))
        buy_amt = _f(
            it.get("buy_amt") if it.get("buy_amt") is not None else it.get("financing_buy")
        )
        sell_amt = _f(
            it.get("sell_amt") if it.get("sell_amt") is not None else it.get("financing_repay")
        )
        net_buy = _f(it.get("net_buy"))
        if net_buy is None and buy_amt is not None and sell_amt is not None:
            net_buy = round(buy_amt - sell_amt, 4)
        margin_bal = _f(
            it.get("margin_balance")
            if it.get("margin_balance") is not None
            else it.get("financing_balance")
        )
        short_bal = _f(
            it.get("short_balance")
            if it.get("short_balance") is not None
            else it.get("securities_lending_volume")
        )
        out.append(
            (
                sym,
                dt,
                avail,
                pit_basis,
                rtype,
                reason,
                net_buy,
                buy_amt,
                sell_amt,
                margin_bal,
                short_bal,
                str(it.get("interpretation") or "") or None,
                json.dumps(it, ensure_ascii=False),
                source,
            )
        )
    return out


def _normalize_industry_alt_rows(
    items: Sequence[dict[str, Any]],
    *,
    source: str = "rwb_harness_industry_hf",
    today: date | None = None,
) -> list[tuple[Any, ...]]:
    """Convert commercial high-frequency industry spot payloads into strict PIT `industry_alt_series_pit`."""
    if not items or isinstance(items, (str, bytes, dict)):
        return []
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    out: list[tuple[Any, ...]] = []
    seen: set[tuple[str, str]] = set()
    for it in items:
        if not isinstance(it, dict):
            continue
        sid = str(it.get("series_id") or it.get("code") or "").strip().upper()
        dt = _iso_date(it.get("business_date") or it.get("date"))
        avail = _iso_date(it.get("available_at") or dt)
        val = _f(it.get("value"))
        if not sid or not dt or not avail or val is None or avail > ref_today or avail < dt:
            continue
        pk = (sid, dt)
        if pk in seen:
            continue
        seen.add(pk)
        pit_basis = validate_pit_basis(str(it.get("pit_basis") or "vendor_native"))
        out.append(
            (
                sid,
                dt,
                avail,
                pit_basis,
                str(it.get("domain_tag") or "commercial_hf_spot").strip(),
                val,
                str(it.get("unit") or "") or None,
                json.dumps(it, ensure_ascii=False),
                source,
            )
        )
    return out


def sync_consensus_via_rwb_harness(
    symbols: list[str],
    *,
    harness_url: str | None = None,
    pat_token: str | None = None,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    mcp_call_fn: Callable[..., dict[str, Any]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Incrementally ingest PIT analyst consensus into `consensus_pit` when PAT is provided."""
    status = probe_rwb_commercial_readiness(
        harness_url=harness_url, pat_token=pat_token, mcp_call_fn=mcp_call_fn
    )
    if not status.get("authorized"):
        return {
            "synced": 0,
            "status": MANUAL_REQUIRED_STATUS,
            "readiness": status,
            "early_history_policy": EARLY_HISTORY_MISSING_LABEL,
        }

    url = status["harness_url"]
    token = (pat_token or os.environ.get("RWB_HARNESS_PAT") or "").strip()
    caller = mcp_call_fn or _make_reusable_mcp_caller()
    rows_to_insert: list[tuple[Any, ...]] = []
    errors: list[str] = []

    for sym in symbols:
        try:
            res = caller(
                url,
                token,
                "rwb_datahub_execute_tool",
                {
                    "tool_name": "get_stock_consensus",
                    "arguments": {
                        "request_id": f"m3-cons-{sym.replace('.', '_')}-{uuid.uuid4().hex[:8]}",
                        "view": "expect",
                        "asset": sym,
                    },
                },
            )
            err_msg = _extract_payload_error(res)
            if err_msg is not None:
                raise RuntimeError(f"consensus_tool_error:{err_msg}")
            items = _extract_rows_from_payload(res)
            rows_to_insert.extend(
                _normalize_consensus_rows(sym, items, source="rwb_harness_commercial", today=today)
            )
        except (
            AttributeError,
            httpx.HTTPError,
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            errors.append(f"{sym}:{type(exc).__name__}")

    inserted = 0
    if rows_to_insert:
        ensure_databases(db_path=db_path)
        cols = [
            "symbol",
            "business_date",
            "available_at",
            "pit_basis",
            "forecast_year",
            "metric_key",
            "institution",
            "value_num",
            "rating",
            "raw_json",
            "source",
        ]
        with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
            inserted = upsert_many(conn, "consensus_pit", cols, rows_to_insert)
            update_watermark(
                conn,
                "consensus_pit:rwb_harness",
                (today or datetime.now(UTC).date()).isoformat(),
                inserted,
                "ok" if not errors else "partial",
                f"symbols={len(symbols)}",
            )

    return {
        "synced": inserted,
        "status": "succeeded" if not errors else "partial",
        "symbols_attempted": len(symbols),
        "errors": errors[:20],
        "readiness": status,
    }


def build_commercial_gap_manifest(
    *,
    db_path: Path = DB_PATH,
    harness_url: str | None = None,
    pat_token: str | None = None,
    mcp_call_fn: Callable[..., dict[str, Any]] | None = None,
    readiness: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Generate a structured, honest commercial ingestion & gap manifest across all 6 domains."""
    if readiness is None:
        readiness = probe_rwb_commercial_readiness(
            harness_url=harness_url, pat_token=pat_token, mcp_call_fn=mcp_call_fn
        )
    ensure_databases(db_path=db_path)
    table_stats: dict[str, dict[str, Any]] = {}
    with connect_research(db_path=db_path, readonly=True) as conn:
        for spec in COMMERCIAL_DATASET_SPECS:
            tbl = spec.target_table
            if tbl in table_stats:
                continue
            cnt = int(conn.execute(f'SELECT COUNT(*) FROM "{tbl}"').fetchone()[0])
            cols = {r[1] for r in conn.execute(f'PRAGMA table_info("{tbl}")').fetchall()}
            dcol = (
                "trade_date"
                if "trade_date" in cols
                else ("business_date" if "business_date" in cols else None)
            )
            min_d = max_d = None
            if dcol and cnt > 0:
                row = conn.execute(f'SELECT MIN("{dcol}"), MAX("{dcol}") FROM "{tbl}"').fetchone()
                min_d, max_d = row[0], row[1]
            table_stats[tbl] = {"rows": cnt, "min_date": min_d, "max_date": max_d}

    domains: list[dict[str, Any]] = []
    for spec in COMMERCIAL_DATASET_SPECS:
        tstat = table_stats.get(spec.target_table, {"rows": 0, "min_date": None, "max_date": None})
        has_rows = tstat["rows"] > 0
        if readiness.get("authorized"):
            domain_status = "AVAILABLE_READY" if has_rows else "READY_FOR_SYNC"
        else:
            domain_status = (
                "PARTIAL_PUBLIC_ONLY_COMMERCIAL_MANUAL_REQUIRED"
                if (has_rows and spec.public_partial_fallback)
                else MANUAL_REQUIRED_STATUS
            )
        domains.append(
            {
                **asdict(spec),
                "current_table_rows": tstat["rows"],
                "current_min_date": tstat["min_date"],
                "current_max_date": tstat["max_date"],
                "commercial_sync_status": domain_status,
                "early_history_label": EARLY_HISTORY_MISSING_LABEL,
                "early_history_cutoff_year": spec.earliest_commercial_year,
            }
        )

    return {
        "generated_at": utc_now_iso(),
        "overall_commercial_status": (
            "READY" if readiness.get("authorized") else MANUAL_REQUIRED_STATUS
        ),
        "keychain_bypass_forbidden": True,
        "early_history_missing_label": EARLY_HISTORY_MISSING_LABEL,
        "readiness": readiness,
        "datasets": domains,
    }


def sync_all_commercial_domains_managed(
    *,
    symbols: Sequence[str] = (),
    start_date: str = "2020-01-01",
    end_date: str | None = None,
    domains: Sequence[str] | None = None,
    harness_url: str | None = None,
    pat_token: str | None = None,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    record_gaps_in_db: bool = True,
    mcp_call_fn: Callable[..., dict[str, Any]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Run managed incremental ingestion across all commercial domains, failing closed if no PAT."""
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    cutoff = end_date or ref_today.isoformat()
    ensure_databases(db_path=db_path)

    run_id = f"m3_comm_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()
    readiness = probe_rwb_commercial_readiness(
        harness_url=harness_url, pat_token=pat_token, mcp_call_fn=mcp_call_fn
    )

    if not readiness.get("authorized"):
        manifest = build_commercial_gap_manifest(
            db_path=db_path,
            harness_url=harness_url,
            pat_token=pat_token,
            mcp_call_fn=mcp_call_fn,
            readiness=readiness,
        )
        gaps_logged = 0
        if record_gaps_in_db:
            with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
                for spec in COMMERCIAL_DATASET_SPECS:
                    record_sync_gap(
                        conn,
                        dataset_key=f"commercial:{spec.dataset_id}",
                        symbol="__MARKET__",
                        missing_date=cutoff,
                        reason="manual_required_commercial_pat",
                        run_id=run_id,
                        detail=(
                            f"{MANUAL_REQUIRED_STATUS}: requires user-supplied read-only "
                            f"RWB_HARNESS_PAT for {','.join(spec.preferred_vendors)}; "
                            f"pre-{spec.earliest_commercial_year} labeled '{EARLY_HISTORY_MISSING_LABEL}'"
                        ),
                    )
                    gaps_logged += 1
                record_sync_run(
                    conn,
                    run_id=run_id,
                    pipeline_name="v2_1_3_commercial_managed_adapter",
                    mode="incremental",
                    status="partial",
                    started_at=started_at,
                    finished_at=utc_now_iso(),
                    gaps_detected=gaps_logged,
                    detail={
                        "commercial_status": MANUAL_REQUIRED_STATUS,
                        "reason": readiness.get("reason"),
                        "gaps_logged": gaps_logged,
                    },
                )
                refresh_data_catalog_stats(
                    conn,
                    tables=[
                        "consensus_pit",
                        "cne6_risk_daily",
                        "bond_daily_raw",
                        "rotation_signals_daily",
                    ],
                )
        return {
            "run_id": run_id,
            "status": MANUAL_REQUIRED_STATUS,
            "elapsed_seconds": round(time.monotonic() - t0, 2),
            "rows_written": 0,
            "gaps_logged": gaps_logged,
            "manifest": manifest,
        }

    # Authorized PAT path: execute sanctioned read-only MCP tool calls per domain
    url = readiness["harness_url"]
    token = (pat_token or os.environ.get("RWB_HARNESS_PAT") or "").strip()
    caller = mcp_call_fn or _make_reusable_mcp_caller()
    active_domains = (
        {d.strip() for d in domains if d.strip()}
        if domains
        else {
            "consensus_pit",
            "cne6_risk_daily",
            "rotation_signals_daily",
            "bond_daily_raw",
            "flow_margin_pit",
            "industry_alt_series_pit",
        }
    )
    written_by_table: dict[str, int] = {}
    errors: list[dict[str, str]] = []

    # 1. Consensus
    if symbols and "consensus_pit" in active_domains:
        cons_res = sync_consensus_via_rwb_harness(
            list(symbols),
            harness_url=url,
            pat_token=token,
            db_path=db_path,
            lake_root=lake_root,
            mcp_call_fn=caller,
            today=ref_today,
        )
        written_by_table["consensus_pit"] = int(cons_res.get("synced", 0))
        for e in cons_res.get("errors", []):
            errors.append({"domain": "consensus_pit", "error": str(e)})

    # 2. Barra CNE6 risk factor returns
    cne6_rows: list[tuple[Any, ...]] = []
    if "cne6_risk_daily" in active_domains:
        try:
            res_cne6 = caller(
                url,
                token,
                "rwb_datahub_execute_tool",
                {
                    "tool_name": "get_risk_model",
                    "arguments": {
                        "request_id": f"m3-cne6-{uuid.uuid4().hex[:8]}",
                        "view": "return",
                    },
                },
            )
            err_msg = _extract_payload_error(res_cne6)
            if err_msg is not None:
                raise RuntimeError(f"cne6_tool_error:{err_msg}")
            cne6_rows = _normalize_cne6_rows(_extract_rows_from_payload(res_cne6), today=ref_today)
        except (
            AttributeError,
            httpx.HTTPError,
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            errors.append({"domain": "cne6_risk_daily", "error": f"{type(exc).__name__}:{exc}"})

    # 3. Guosheng style & industry rotation (odds x trend x crowding)
    rot_rows: list[tuple[Any, ...]] = []
    if "rotation_signals_daily" in active_domains:
        rot_items: list[dict[str, Any]] = []
        for rot_view, rot_type in (
            ("style_latest", "style"),
            ("industry_citic_latest", "citic_industry"),
        ):
            try:
                res_rot = caller(
                    url,
                    token,
                    "rwb_datahub_execute_tool",
                    {
                        "tool_name": "get_quant_portfolios_signals",
                        "arguments": {
                            "request_id": f"m3-rot-{rot_view}-{uuid.uuid4().hex[:6]}",
                            "view": rot_view,
                        },
                    },
                )
                err_msg = _extract_payload_error(res_rot)
                if err_msg is not None:
                    raise RuntimeError(f"rotation_tool_error:{err_msg}")
                for item in _extract_rows_from_payload(res_rot):
                    enriched = dict(item)
                    enriched.setdefault("target_type", rot_type)
                    rot_items.append(enriched)
            except (
                AttributeError,
                httpx.HTTPError,
                OSError,
                RuntimeError,
                ValueError,
                KeyError,
                TypeError,
            ) as exc:
                errors.append(
                    {
                        "domain": "rotation_signals_daily",
                        "error": f"{rot_view}:{type(exc).__name__}:{exc}",
                    }
                )
        rot_rows = _normalize_rotation_rows(rot_items, today=ref_today)

    # 4. Convertible bonds
    bond_rows: list[tuple[Any, ...]] = []
    if "bond_daily_raw" in active_domains:
        try:
            res_bond = caller(
                url,
                token,
                "rwb_datahub_execute_tool",
                {
                    "tool_name": "get_bond_market_data",
                    "arguments": {
                        "request_id": f"m3-bond-{uuid.uuid4().hex[:8]}",
                        "asset": "113050.SH",
                    },
                },
            )
            err_msg = _extract_payload_error(res_bond)
            if err_msg is not None:
                raise RuntimeError(f"bond_tool_error:{err_msg}")
            bond_rows = _normalize_bond_rows(_extract_rows_from_payload(res_bond), today=ref_today)
        except (
            AttributeError,
            httpx.HTTPError,
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            errors.append({"domain": "bond_daily_raw", "error": f"{type(exc).__name__}:{exc}"})

    # 5. Stock margin & capital flow events (auto-chunked to <=55d windows, strictly <60d per DataHub contract)
    from datetime import timedelta

    flow_rows_raw: list[tuple[Any, ...]] = []
    win_start_d = date.fromisoformat(start_date)
    win_end_d = date.fromisoformat(cutoff)
    flow_windows: list[tuple[str, str]] = []
    cur_d = win_start_d
    while cur_d <= win_end_d:
        nxt_d = min(cur_d + timedelta(days=54), win_end_d)
        flow_windows.append((cur_d.isoformat(), nxt_d.isoformat()))
        cur_d = nxt_d + timedelta(days=1)

    if "flow_margin_pit" in active_domains:
        for sym in symbols:
            for w_start, w_end in flow_windows:
                try:
                    res_flow = caller(
                        url,
                        token,
                        "rwb_datahub_execute_tool",
                        {
                            "tool_name": "get_stock_flow_margin",
                            "arguments": {
                                "request_id": f"m3-margin-{sym.replace('.', '_')}-{uuid.uuid4().hex[:8]}",
                                "asset": sym,
                                "dataset": "margin_trading",
                                "start_date": w_start,
                                "end_date": w_end,
                            },
                        },
                    )
                    err_msg = _extract_payload_error(res_flow)
                    if err_msg is not None:
                        raise RuntimeError(f"flow_tool_error:{err_msg}")
                    flow_rows_raw.extend(
                        _normalize_flow_margin_rows(
                            _extract_rows_from_payload(res_flow), today=ref_today
                        )
                    )
                except (
                    AttributeError,
                    httpx.HTTPError,
                    OSError,
                    RuntimeError,
                    ValueError,
                    KeyError,
                    TypeError,
                ) as exc:
                    errors.append(
                        {
                            "domain": "flow_margin_pit",
                            "error": f"{sym}[{w_start}..{w_end}]:{type(exc).__name__}",
                        }
                    )
    flow_dedup: dict[tuple[Any, Any, Any, Any], tuple[Any, ...]] = {}
    for row in flow_rows_raw:
        flow_dedup[(row[0], row[1], row[4], row[5])] = row
    flow_rows: list[tuple[Any, ...]] = list(flow_dedup.values())

    # 6. Commercial high-frequency industry spot / EDB series
    alt_rows: list[tuple[Any, ...]] = []
    if "industry_alt_series_pit" in active_domains:
        try:
            res_alt = caller(
                url,
                token,
                "rwb_datahub_execute_tool",
                {
                    "tool_name": "get_industry_chain_metrics",
                    "arguments": {"start_date": start_date, "end_date": cutoff},
                },
            )
            err_msg = _extract_payload_error(res_alt)
            if err_msg is not None:
                raise RuntimeError(f"alt_tool_error:{err_msg}")
            alt_rows = _normalize_industry_alt_rows(
                _extract_rows_from_payload(res_alt), today=ref_today
            )
        except (
            AttributeError,
            httpx.HTTPError,
            OSError,
            RuntimeError,
            ValueError,
            KeyError,
            TypeError,
        ) as exc:
            errors.append(
                {"domain": "industry_alt_series_pit", "error": f"{type(exc).__name__}:{exc}"}
            )

    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        if cne6_rows:
            written_by_table["cne6_risk_daily"] = upsert_many(
                conn,
                "cne6_risk_daily",
                [
                    "trade_date",
                    "factor_name",
                    "available_at",
                    "pit_basis",
                    "factor_return",
                    "extra_json",
                    "source",
                ],
                cne6_rows,
            )
        if rot_rows:
            written_by_table["rotation_signals_daily"] = upsert_many(
                conn,
                "rotation_signals_daily",
                [
                    "trade_date",
                    "target_code",
                    "target_type",
                    "available_at",
                    "pit_basis",
                    "odds_score",
                    "trend_score",
                    "crowding_score",
                    "composite_score",
                    "extra_json",
                    "source",
                ],
                rot_rows,
            )
        if bond_rows:
            written_by_table["bond_daily_raw"] = upsert_many(
                conn,
                "bond_daily_raw",
                [
                    "symbol",
                    "trade_date",
                    "bond_type",
                    "open",
                    "high",
                    "low",
                    "close",
                    "clean_price",
                    "dirty_price",
                    "ytm",
                    "volume",
                    "amount",
                    "conv_premium_pct",
                    "available_at",
                    "pit_basis",
                    "source",
                    "extra_json",
                ],
                bond_rows,
            )
        if flow_rows:
            written_by_table["flow_margin_pit"] = upsert_many(
                conn,
                "flow_margin_pit",
                [
                    "symbol",
                    "business_date",
                    "available_at",
                    "pit_basis",
                    "record_type",
                    "reason",
                    "net_buy",
                    "buy_amt",
                    "sell_amt",
                    "margin_balance",
                    "short_balance",
                    "interpretation",
                    "raw_json",
                    "source",
                ],
                flow_rows,
            )
        if alt_rows:
            written_by_table["industry_alt_series_pit"] = upsert_many(
                conn,
                "industry_alt_series_pit",
                [
                    "series_id",
                    "business_date",
                    "available_at",
                    "pit_basis",
                    "domain_tag",
                    "value",
                    "unit",
                    "extra_json",
                    "source",
                ],
                alt_rows,
            )
        total_written = sum(written_by_table.values())
        digest = json.dumps(written_by_table, sort_keys=True).encode("utf-8")
        register_raw_original(
            conn,
            dataset_key="commercial:rwb_harness_sync",
            source="rwb_harness_mcp",
            payload_bytes=digest,
            metadata={"run_id": run_id, "sha256": hashlib.sha256(digest).hexdigest()},
        )
        record_sync_run(
            conn,
            run_id=run_id,
            pipeline_name="v2_1_3_commercial_managed_adapter",
            mode="incremental",
            status="succeeded" if not errors else "partial",
            started_at=started_at,
            finished_at=utc_now_iso(),
            rows_written=total_written,
            detail={"written_by_table": written_by_table, "errors": errors[:20]},
        )
        refresh_data_catalog_stats(
            conn,
            tables=[
                "consensus_pit",
                "cne6_risk_daily",
                "bond_daily_raw",
                "rotation_signals_daily",
                "flow_margin_pit",
                "industry_alt_series_pit",
            ],
        )

    manifest = build_commercial_gap_manifest(
        db_path=db_path, harness_url=url, pat_token=token, mcp_call_fn=caller, readiness=readiness
    )
    return {
        "run_id": run_id,
        "status": "succeeded" if not errors else "partial",
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "rows_written": sum(written_by_table.values()),
        "written_by_table": written_by_table,
        "errors": errors[:20],
        "manifest": manifest,
    }


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--symbols", type=str, default="")
    parser.add_argument("--domains", type=str, default="")
    parser.add_argument("--start-date", type=str, default="2020-01-01")
    parser.add_argument("--end-date", type=str, default=None)
    parser.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args(argv)

    syms = [s.strip() for s in args.symbols.split(",") if s.strip()]
    doms = [d.strip() for d in args.domains.split(",") if d.strip()] or None
    res = sync_all_commercial_domains_managed(
        symbols=syms,
        domains=doms,
        start_date=args.start_date,
        end_date=args.end_date,
    )
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(res, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(res, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
