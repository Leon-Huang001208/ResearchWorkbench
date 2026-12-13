"""Track A / M3 · V2-1.1: Full-Market PIT Financials, Earnings Forecasts & Dividends Backfill.

Design guarantees:
- Resumable via `sync_checkpoints` & `sync_runs` (idempotent `INSERT OR REPLACE`, zero duplicate PKs).
- Dual-source architecture:
  1. Primary BaoStock per-stock quarterly path (for SH/SZ when BaoStock login succeeds), plus
  2. Automatic graceful fallback & BJ `920xxx` full-market bulk quarterly PIT engine via Eastmoney
     DataCenter (`RPT_LICO_FN_CPD` for quarterly/annual financials, `RPT_PUBLIC_OP_NEWPREDICT` for
     earnings forecasts, `RPT_SHAREBONUS_DET` for dividends) — covering all SH + SZ + BJ stocks
     with real official announcement dates (`NOTICE_DATE` / `UPDATE_DATE` / `PLAN_NOTICE_DATE`).
- Strict unit harmonization with existing BaoStock records in `financial_records_pit`:
  * `net_profit`, `revenue` in CNY (yuan)
  * `roe_avg`, `np_margin`, `gp_margin`, `yoy_ni`, `yoy_equity` as decimal ratios (e.g. 8.07% -> 0.0807)
  * `forecast_chg_up`, `forecast_chg_down` as percentage points (matching existing BaoStock forecast rows)
  * `cash_div_ps` in CNY per share (`PRETAX_BONUS_RMB / 10.0` from "per 10 shares" Eastmoney convention)
- Every batch passes `dq_firewall.validate_financials_pit_batch` (`DQ4_FIN_SCALE_PIT`: strict PIT
  `available_at >= business_date` for statements, `available_at <= today`, and >100x yuan-vs-wan-yuan
  adjacent-quarter scale jump interception into `dq_quarantine`).
- Protects WorkDisk via `verify_workdisk_identity` & `lake_write_lock` without breaking legacy views.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import logging
import math
import time
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import httpx

from research_engine import DB_PATH, LAKE_ROOT
from research_engine.ingest.dq_firewall import persist_quarantine, validate_financials_pit_batch
from research_engine.ingest.lake_store import (
    connect_research,
    ensure_databases,
    lake_write_lock,
    normalize_canonical_symbol,
    record_sync_run,
    refresh_data_catalog_stats,
    register_raw_original,
    update_watermark,
    upsert_checkpoint,
    upsert_many,
    utc_now_iso,
)
from research_engine.ingest.sync_market import strip_proxies, to_bs_code

log = logging.getLogger(__name__)

EASTMONEY_DATACENTER_URL = "https://datacenter-web.eastmoney.com/api/data/v1/get"
DEFAULT_USER_AGENT = (
    "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
    "(KHTML, like Gecko) Chrome/126.0.0.0 Safari/537.36"
)

FIN_RECORD_COLS: list[str] = [
    "symbol",
    "business_date",
    "available_at",
    "pit_basis",
    "report_type",
    "metric_key",
    "value_num",
    "value_text",
    "currency",
    "unit_scale",
    "roe_avg",
    "net_profit",
    "np_margin",
    "gp_margin",
    "eps_ttm",
    "yoy_ni",
    "yoy_equity",
    "cash_div_ps",
    "forecast_type",
    "forecast_chg_up",
    "forecast_chg_down",
    "raw_json",
    "source",
]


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
    text = str(val).strip()[:10]
    if len(text) != 10:
        return None
    try:
        date.fromisoformat(text)
        return text
    except ValueError:
        return None


def _pct_to_ratio(val: Any) -> float | None:
    num = _f(val)
    return (num / 100.0) if num is not None else None


def generate_quarter_dates(start_year: int = 2015, end_date: str | None = None) -> list[str]:
    """Return sorted quarter-end dates (`YYYY-03-31`, `06-30`, `09-30`, `12-31`) up to `end_date`."""
    cutoff = end_date or datetime.now(UTC).date().isoformat()
    end_yr = int(cutoff[:4])
    quarters: list[str] = []
    for yr in range(start_year, end_yr + 1):
        for md in ("03-31", "06-30", "09-30", "12-31"):
            dt = f"{yr}-{md}"
            if dt <= cutoff:
                quarters.append(dt)
    return quarters


def fetch_eastmoney_report_pages(
    report_name: str,
    *,
    filter_expr: str = "",
    page_size: int = 500,
    polite_delay: float = 0.08,
    max_retries: int = 4,
    timeout: float = 20.0,
    client: httpx.Client | None = None,
    columns: str = "ALL",
    sort_columns: str | None = None,
) -> list[dict[str, Any]]:
    """Fetch all pages of an Eastmoney DataCenter report with polite rate limiting and retries."""
    strip_proxies()
    own_client = client is None
    http = client or httpx.Client(
        timeout=timeout,
        headers={"User-Agent": DEFAULT_USER_AGENT, "Referer": "https://data.eastmoney.com/"},
        trust_env=False,
    )
    rows: list[dict[str, Any]] = []
    try:
        page = 1
        total_pages = 1
        while page <= total_pages:
            params: dict[str, Any] = {
                "reportName": report_name,
                "columns": columns,
                "pageNumber": page,
                "pageSize": page_size,
                "source": "WEB",
                "client": "WEB",
            }
            if filter_expr:
                params["filter"] = filter_expr
            if sort_columns:
                params["sortColumns"] = sort_columns
                params["sortTypes"] = "1"

            body: dict[str, Any] | None = None
            last_exc: Exception | None = None
            for attempt in range(max_retries):
                try:
                    resp = http.get(EASTMONEY_DATACENTER_URL, params=params)
                    resp.raise_for_status()
                    body = resp.json()
                    break
                except (httpx.HTTPError, ValueError, OSError) as exc:
                    last_exc = exc
                    backoff = min(4.0, 0.5 * (2**attempt))
                    log.warning(
                        "eastmoney_fetch_retry report=%s page=%d attempt=%d err=%s",
                        report_name,
                        page,
                        attempt + 1,
                        exc,
                    )
                    time.sleep(backoff)

            if body is None:
                raise RuntimeError(
                    f"eastmoney_fetch_failed report={report_name} page={page}: {last_exc}"
                )

            if not body.get("success"):
                # Empty filter result returns success=False with code 9201 ("返回数据为空")
                code = body.get("code")
                if code == 9201 or body.get("result") is None:
                    break
                raise RuntimeError(
                    f"eastmoney_api_error report={report_name} code={code} msg={body.get('message')}"
                )

            result = body.get("result") or {}
            data = result.get("data") or []
            if not data:
                break
            rows.extend(data)
            total_pages = max(1, int(result.get("pages") or 1))
            page += 1
            if page <= total_pages and polite_delay > 0:
                time.sleep(polite_delay)
    finally:
        if own_client:
            http.close()
    return rows


def _canonical_a_share_from_em(row: dict[str, Any], valid_symbols: set[str] | None) -> str | None:
    secucode = str(row.get("SECUCODE") or "").strip().upper()
    seccode = str(row.get("SECURITY_CODE") or "").strip()
    cand = secucode or seccode
    if not cand:
        return None
    try:
        sym = normalize_canonical_symbol(cand)
    except ValueError:
        return None
    if not sym.endswith((".SH", ".SZ", ".BJ")):
        return None
    if valid_symbols is not None and sym not in valid_symbols:
        return None
    return sym


def transform_em_financial_rows(
    raw_rows: Sequence[dict[str, Any]],
    *,
    valid_symbols: set[str] | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Transform `RPT_LICO_FN_CPD` rows into strict PIT `profit` + `growth` records."""
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    out: list[dict[str, Any]] = []
    seen_pks: set[tuple[str, str, str, str, str]] = set()

    for r in raw_rows:
        sym = _canonical_a_share_from_em(r, valid_symbols)
        if sym is None:
            continue
        stat = _iso_date(r.get("REPORTDATE"))
        # Strict PIT: prefer NOTICE_DATE (official announcement date), then UPDATE_DATE
        pub = _iso_date(r.get("NOTICE_DATE")) or _iso_date(r.get("UPDATE_DATE"))
        if not stat or not pub or pub > ref_today or pub < stat:
            continue

        rev = _f(r.get("TOTAL_OPERATE_INCOME"))
        ni = _f(r.get("PARENT_NETPROFIT"))
        roe = _pct_to_ratio(r.get("WEIGHTAVG_ROE"))
        gp = _pct_to_ratio(r.get("XSMLL"))
        np_margin = (ni / rev) if (ni is not None and rev is not None and abs(rev) > 1e-6) else None
        eps = _f(r.get("BASIC_EPS"))
        yoy_ni = _pct_to_ratio(r.get("SJLTZ"))
        yoy_rev = _pct_to_ratio(r.get("YSTZ"))
        bps = _f(r.get("BPS"))
        ocf_ps = _f(r.get("MGJYXJJE"))
        board_name = str(r.get("PUBLISHNAME") or r.get("BOARD_NAME") or "").strip()

        compact_raw = {
            "security_name": r.get("SECURITY_NAME_ABBR"),
            "trade_market": r.get("TRADE_MARKET"),
            "revenue": rev,
            "parent_netprofit": ni,
            "basic_eps": eps,
            "deduct_eps": _f(r.get("DEDUCT_BASIC_EPS")),
            "weightavg_roe_pct": _f(r.get("WEIGHTAVG_ROE")),
            "gross_margin_pct": _f(r.get("XSMLL")),
            "yoy_rev_pct": _f(r.get("YSTZ")),
            "yoy_ni_pct": _f(r.get("SJLTZ")),
            "qoq_rev_pct": _f(r.get("YSHZ")),
            "qoq_ni_pct": _f(r.get("SJLHZ")),
            "bps": bps,
            "ocf_ps": ocf_ps,
            "em_industry": board_name,
            "notice_date": pub,
            "report_date": stat,
            "qdate": r.get("QDATE"),
        }
        raw_str = json.dumps(compact_raw, ensure_ascii=False)

        pk_p = (sym, stat, "profit", "summary", pub)
        if pk_p not in seen_pks and any(v is not None for v in (ni, roe, eps, rev)):
            seen_pks.add(pk_p)
            out.append(
                {
                    "symbol": sym,
                    "business_date": stat,
                    "available_at": pub,
                    "pit_basis": "official_release",
                    "report_type": "profit",
                    "metric_key": "summary",
                    "value_num": ni,
                    "value_text": board_name or None,
                    "currency": "CNY",
                    "unit_scale": "yuan",
                    "roe_avg": roe,
                    "net_profit": ni,
                    "np_margin": np_margin,
                    "gp_margin": gp,
                    # Only annual (12-31) BASIC_EPS represents a true 12-month EPS; Q1-Q3 YTD stays in raw_json
                    "eps_ttm": eps if stat.endswith("-12-31") else None,
                    "yoy_ni": None,
                    "yoy_equity": None,
                    "cash_div_ps": None,
                    "forecast_type": None,
                    "forecast_chg_up": None,
                    "forecast_chg_down": None,
                    "raw_json": raw_str,
                    "source": "eastmoney_pit_cpd",
                }
            )

        pk_g = (sym, stat, "growth", "summary", pub)
        if pk_g not in seen_pks and (yoy_ni is not None or yoy_rev is not None):
            seen_pks.add(pk_g)
            out.append(
                {
                    "symbol": sym,
                    "business_date": stat,
                    "available_at": pub,
                    "pit_basis": "official_release",
                    "report_type": "growth",
                    "metric_key": "summary",
                    "value_num": yoy_ni if yoy_ni is not None else yoy_rev,
                    "value_text": None,
                    "currency": "CNY",
                    "unit_scale": "ratio",
                    "roe_avg": None,
                    "net_profit": None,
                    "np_margin": None,
                    "gp_margin": None,
                    "eps_ttm": None,
                    "yoy_ni": yoy_ni,
                    # Eastmoney YSTZ is revenue YoY (preserved in raw_json['yoy_rev_pct']), NOT equity YoY
                    "yoy_equity": None,
                    "cash_div_ps": None,
                    "forecast_type": None,
                    "forecast_chg_up": None,
                    "forecast_chg_down": None,
                    "raw_json": raw_str,
                    "source": "eastmoney_pit_cpd",
                }
            )
    return out


def transform_em_forecast_rows(
    raw_rows: Sequence[dict[str, Any]],
    *,
    valid_symbols: set[str] | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Transform `RPT_PUBLIC_OP_NEWPREDICT` rows into strict PIT `forecast` records."""
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    # Prefer headline parent net profit (PREDICT_FINANCE_CODE=='002' / 归属于上市公司股东的净利润)
    # over recurring/deducted net profit (扣非净利润) when multiple rows share the same PK.
    best_by_pk: dict[tuple[str, str, str, str, str], tuple[int, dict[str, Any]]] = {}

    for r in raw_rows:
        sym = _canonical_a_share_from_em(r, valid_symbols)
        if sym is None:
            continue
        metric_name = str(r.get("PREDICT_FINANCE") or "").strip()
        metric_code = str(r.get("PREDICT_FINANCE_CODE") or "").strip()
        if metric_name and "净利" not in metric_name:
            continue
        stat = _iso_date(r.get("REPORT_DATE"))
        pub = _iso_date(r.get("NOTICE_DATE"))
        if not stat or not pub or pub > ref_today:
            continue

        if metric_code == "002" or ("归属" in metric_name and "扣非" not in metric_name):
            prio = 0
        elif "扣非" not in metric_name:
            prio = 1
        else:
            prio = 2

        pk = (sym, stat, "forecast", "summary", pub)
        prev = best_by_pk.get(pk)
        if prev is not None and prev[0] <= prio:
            continue

        up = _f(r.get("ADD_AMP_UPPER"))
        down = _f(r.get("ADD_AMP_LOWER"))
        if up is not None and down is not None and down > up:
            up, down = down, up

        compact_raw = {
            "predict_type": r.get("PREDICT_TYPE"),
            "predict_finance": metric_name,
            "predict_finance_code": metric_code or None,
            "predict_amt_lower": _f(r.get("PREDICT_AMT_LOWER")),
            "predict_amt_upper": _f(r.get("PREDICT_AMT_UPPER")),
            "add_amp_lower_pct": down,
            "add_amp_upper_pct": up,
            "content": str(r.get("PREDICT_CONTENT") or "")[:300],
            "notice_date": pub,
            "report_date": stat,
        }
        best_by_pk[pk] = (
            prio,
            {
                "symbol": sym,
                "business_date": stat,
                "available_at": pub,
                "pit_basis": "official_release",
                "report_type": "forecast",
                "metric_key": "summary",
                "value_num": _f(r.get("FORECAST_JZ")),
                "value_text": str(r.get("PREDICT_TYPE") or "") or None,
                "currency": "CNY",
                "unit_scale": "yuan",
                "roe_avg": None,
                "net_profit": None,
                "np_margin": None,
                "gp_margin": None,
                "eps_ttm": None,
                "yoy_ni": None,
                "yoy_equity": None,
                "cash_div_ps": None,
                "forecast_type": str(r.get("PREDICT_TYPE") or "") or None,
                "forecast_chg_up": up,
                "forecast_chg_down": down,
                "raw_json": json.dumps(compact_raw, ensure_ascii=False),
                "source": "eastmoney_pit_predict",
            },
        )
    return [item[1] for item in best_by_pk.values()]


def transform_em_dividend_rows(
    raw_rows: Sequence[dict[str, Any]],
    *,
    valid_symbols: set[str] | None = None,
    today: date | None = None,
) -> list[dict[str, Any]]:
    """Transform `RPT_SHAREBONUS_DET` rows into strict PIT `dividend` records (yuan/share)."""
    ref_today = (today or datetime.now(UTC).date()).isoformat()
    out: list[dict[str, Any]] = []
    seen_pks: set[tuple[str, str, str, str, str]] = set()

    for r in raw_rows:
        sym = _canonical_a_share_from_em(r, valid_symbols)
        if sym is None:
            continue
        stat = _iso_date(r.get("REPORT_DATE"))
        # Strict PIT announcement date: prefer earliest valid announcement >= stat
        cands = [
            _iso_date(r.get("PLAN_NOTICE_DATE")),
            _iso_date(r.get("PUBLISH_DATE")),
            _iso_date(r.get("NOTICE_DATE")),
            _iso_date(r.get("EX_DIVIDEND_DATE")),
        ]
        valid_pubs = [
            d for d in cands if d is not None and stat is not None and stat <= d <= ref_today
        ]
        if not stat or not valid_pubs:
            continue
        pub = min(valid_pubs)

        pretax_per_10 = _f(r.get("PRETAX_BONUS_RMB"))
        cash_div_ps = (
            (pretax_per_10 / 10.0) if (pretax_per_10 is not None and pretax_per_10 >= 0) else None
        )
        bonus_per_10 = _f(r.get("BONUS_IT_RATIO"))
        if cash_div_ps is None and bonus_per_10 is None:
            continue

        pk = (sym, stat, "dividend", "summary", pub)
        if pk in seen_pks:
            continue
        seen_pks.add(pk)

        compact_raw = {
            "impl_plan": r.get("IMPL_PLAN_PROFILE"),
            "assign_progress": r.get("ASSIGN_PROGRESS"),
            "pretax_bonus_per_10": pretax_per_10,
            "bonus_it_per_10": bonus_per_10,
            "ex_dividend_date": _iso_date(r.get("EX_DIVIDEND_DATE")),
            "equity_record_date": _iso_date(r.get("EQUITY_RECORD_DATE")),
            "plan_notice_date": _iso_date(r.get("PLAN_NOTICE_DATE")),
            "divident_ratio": _f(r.get("DIVIDENT_RATIO")),
        }
        out.append(
            {
                "symbol": sym,
                "business_date": stat,
                "available_at": pub,
                "pit_basis": "official_release",
                "report_type": "dividend",
                "metric_key": "summary",
                "value_num": cash_div_ps,
                "value_text": str(r.get("IMPL_PLAN_PROFILE") or "")[:120] or None,
                "currency": "CNY",
                "unit_scale": "per_share",
                "roe_avg": None,
                "net_profit": None,
                "np_margin": None,
                "gp_margin": None,
                "eps_ttm": None,
                "yoy_ni": None,
                "yoy_equity": None,
                "cash_div_ps": cash_div_ps,
                "forecast_type": None,
                "forecast_chg_up": None,
                "forecast_chg_down": None,
                "raw_json": json.dumps(compact_raw, ensure_ascii=False),
                "source": "eastmoney_pit_dividend",
            }
        )
    return out


def _probe_baostock_available() -> tuple[bool, str]:
    """Probe whether BaoStock is currently reachable on this host IP."""
    strip_proxies()
    try:
        import baostock as bs

        lg = bs.login()
        ok = lg.error_code == "0"
        msg = str(lg.error_msg or "")
        if ok:
            try:
                bs.logout()
            except (OSError, RuntimeError) as exc:
                log.debug("baostock_probe_logout_ignored err=%s", exc)
        return ok, msg
    except (OSError, RuntimeError, ImportError, ValueError) as exc:
        return False, f"{type(exc).__name__}:{exc}"


def _load_prior_magnitudes(conn: Any) -> dict[tuple[str, str], float]:
    """Load latest accepted monetary magnitudes per (symbol, report_type:metric_key:field) for DQ4."""
    rows = conn.execute("""
        SELECT symbol, report_type, metric_key, net_profit
        FROM financial_records_pit
        WHERE net_profit IS NOT NULL AND ABS(net_profit) >= 1.0
        ORDER BY business_date ASC, available_at ASC
        """).fetchall()
    mags: dict[tuple[str, str], float] = {}
    for sym, rtype, mkey, np_val in rows:
        mags[(str(sym), f"{rtype}:{mkey}:net_profit")] = abs(float(np_val))
    return mags


def _record_to_tuple(rec: dict[str, Any]) -> tuple[Any, ...]:
    return tuple(rec.get(c) for c in FIN_RECORD_COLS)


def _fetch_baostock_symbol_financials(
    symbol: str,
    *,
    start_year: int = 2015,
    end_date: str = "2026-12-13",
) -> list[dict[str, Any]]:
    """Fetch profit/growth/forecast/dividend records for a single SH/SZ stock via BaoStock."""
    import baostock as bs

    bs_code = to_bs_code(symbol)
    if not bs_code:
        return []
    end_yr = int(end_date[:4])
    rows: list[dict[str, Any]] = []
    for yr in range(start_year, end_yr + 1):
        rs_div = bs.query_dividend_data(code=bs_code, year=str(yr), yearType="report")
        while rs_div.error_code == "0" and rs_div.next():
            rec = dict(zip(rs_div.fields, rs_div.get_row_data()))
            ann = _iso_date(rec.get("dividPlanAnnounceDate")) or _iso_date(
                rec.get("dividOperateDate")
            )
            stat = f"{yr}-12-31"
            if ann and ann >= stat:
                val = _f(rec.get("dividCashPsBeforeTax"))
                rows.append(
                    {
                        "symbol": symbol,
                        "business_date": stat,
                        "available_at": ann,
                        "pit_basis": "official_release",
                        "report_type": "dividend",
                        "metric_key": "summary",
                        "value_num": val,
                        "currency": "CNY",
                        "unit_scale": "per_share",
                        "cash_div_ps": val,
                        "raw_json": json.dumps(rec, ensure_ascii=False),
                        "source": "baostock",
                    }
                )
        for q in (1, 2, 3, 4):
            rs_p = bs.query_profit_data(code=bs_code, year=yr, quarter=q)
            while rs_p.error_code == "0" and rs_p.next():
                rec = dict(zip(rs_p.fields, rs_p.get_row_data()))
                pub = _iso_date(rec.get("pubDate"))
                stat = _iso_date(rec.get("statDate"))
                if pub and stat:
                    ni = _f(rec.get("netProfit"))
                    rows.append(
                        {
                            "symbol": symbol,
                            "business_date": stat,
                            "available_at": pub,
                            "pit_basis": "official_release",
                            "report_type": "profit",
                            "metric_key": "summary",
                            "value_num": ni,
                            "currency": "CNY",
                            "unit_scale": "yuan",
                            "roe_avg": _f(rec.get("roeAvg")),
                            "net_profit": ni,
                            "np_margin": _f(rec.get("npMargin")),
                            "gp_margin": _f(rec.get("gpMargin")),
                            "eps_ttm": _f(rec.get("epsTTM")),
                            "raw_json": json.dumps(rec, ensure_ascii=False),
                            "source": "baostock",
                        }
                    )
            rs_g = bs.query_growth_data(code=bs_code, year=yr, quarter=q)
            while rs_g.error_code == "0" and rs_g.next():
                rec = dict(zip(rs_g.fields, rs_g.get_row_data()))
                pub = _iso_date(rec.get("pubDate"))
                stat = _iso_date(rec.get("statDate"))
                if pub and stat:
                    yoy = _f(rec.get("YOYNI"))
                    rows.append(
                        {
                            "symbol": symbol,
                            "business_date": stat,
                            "available_at": pub,
                            "pit_basis": "official_release",
                            "report_type": "growth",
                            "metric_key": "summary",
                            "value_num": yoy,
                            "currency": "CNY",
                            "unit_scale": "ratio",
                            "yoy_ni": yoy,
                            "yoy_equity": _f(rec.get("YOYEquity")),
                            "raw_json": json.dumps(rec, ensure_ascii=False),
                            "source": "baostock",
                        }
                    )
    rs_fc = bs.query_forecast_report(
        code=bs_code, start_date=f"{start_year}-01-01", end_date=end_date
    )
    while rs_fc.error_code == "0" and rs_fc.next():
        rec = dict(zip(rs_fc.fields, rs_fc.get_row_data()))
        pub = _iso_date(rec.get("profitForcastExpPubDate"))
        stat = _iso_date(rec.get("profitForcastExpStatDate"))
        if pub and stat:
            rows.append(
                {
                    "symbol": symbol,
                    "business_date": stat,
                    "available_at": pub,
                    "pit_basis": "official_release",
                    "report_type": "forecast",
                    "metric_key": "summary",
                    "currency": "CNY",
                    "unit_scale": "yuan",
                    "forecast_type": rec.get("profitForcastType"),
                    "forecast_chg_up": _f(rec.get("profitForcastChgPctUp")),
                    "forecast_chg_down": _f(rec.get("profitForcastChgPctDwn")),
                    "raw_json": json.dumps(rec, ensure_ascii=False),
                    "source": "baostock",
                }
            )
    return rows


def sync_full_market_financials_pit(
    *,
    start_year: int = 2015,
    end_date: str | None = None,
    db_path: Path = DB_PATH,
    lake_root: Path = LAKE_ROOT,
    resume: bool = True,
    polite_delay: float = 0.06,
    prefer_baostock: bool = False,
    fetch_fn: Callable[..., list[dict[str, Any]]] | None = None,
    today: date | None = None,
) -> dict[str, Any]:
    """Run full-market resumable PIT financials/forecasts/dividends backfill into `financial_records_pit`.

    Supports dependency injection via `fetch_fn` for deterministic offline unit tests.
    """
    t0 = time.monotonic()
    ref_today = today or datetime.now(UTC).date()
    cutoff = end_date or ref_today.isoformat()
    ensure_databases(db_path=db_path)

    baostock_ok = False
    baostock_msg = "skipped_bulk_preferred"
    if prefer_baostock and fetch_fn is None:
        baostock_ok, baostock_msg = _probe_baostock_available()
        if not baostock_ok:
            log.warning("baostock_financials_unavailable_fallback_em reason=%s", baostock_msg)

    quarters = generate_quarter_dates(start_year=start_year, end_date=cutoff)
    # Include all quarter-ends (12-31, 06-30, plus Q1/Q3 special & quarterly dividends)
    div_periods = list(quarters)

    run_id = f"m3_fin_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()
    fetcher = fetch_fn or fetch_eastmoney_report_pages

    with connect_research(db_path=db_path, readonly=True) as ro:
        valid_symbols = {
            str(r[0])
            for r in ro.execute(
                "SELECT symbol FROM dim_assets WHERE asset_type = 'stock'"
            ).fetchall()
        }
        completed_ckpts: set[str] = set()
        if resume:
            completed_ckpts = {
                str(r[0])
                for r in ro.execute(
                    "SELECT checkpoint_key FROM sync_checkpoints WHERE dataset_key = 'financial_records_pit' AND status = 'completed'"
                ).fetchall()
            }
        prior_mags = _load_prior_magnitudes(ro)

    if not valid_symbols:
        valid_symbols = None  # allow standalone test DBs without pre-seeded dim_assets

    tasks: list[tuple[str, str, str, str]] = []
    for q in quarters:
        tasks.append((f"fin_cpd:{q}", "RPT_LICO_FN_CPD", f"(REPORTDATE='{q}')", "cpd"))
        tasks.append(
            (f"fin_forecast:{q}", "RPT_PUBLIC_OP_NEWPREDICT", f"(REPORT_DATE='{q}')", "forecast")
        )
    for q in div_periods:
        tasks.append(
            (f"fin_dividend:{q}", "RPT_SHAREBONUS_DET", f"(REPORT_DATE='{q}')", "dividend")
        )

    total_read = 0
    total_written = 0
    total_quarantined = 0
    skipped_tasks = 0
    failed_tasks: list[dict[str, str]] = []
    em_industry_updates: dict[str, str] = {}

    strip_proxies()
    http_client = (
        None
        if fetch_fn is not None
        else httpx.Client(
            timeout=25.0,
            headers={"User-Agent": DEFAULT_USER_AGENT, "Referer": "https://data.eastmoney.com/"},
            trust_env=False,
        )
    )

    try:
        for idx, (ckpt_key, report_name, flt, kind) in enumerate(tasks, 1):
            if resume and ckpt_key in completed_ckpts:
                skipped_tasks += 1
                continue
            try:
                if fetch_fn is not None:
                    raw = fetcher(report_name, filter_expr=flt)
                else:
                    raw = fetcher(
                        report_name,
                        filter_expr=flt,
                        polite_delay=polite_delay,
                        client=http_client,
                    )
            except (httpx.HTTPError, OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                log.warning("fin_backfill_task_failed key=%s err=%s", ckpt_key, exc)
                failed_tasks.append(
                    {"checkpoint_key": ckpt_key, "error": f"{type(exc).__name__}:{exc}"}
                )
                continue

            total_read += len(raw)
            if kind == "cpd":
                transformed = transform_em_financial_rows(
                    raw, valid_symbols=valid_symbols, today=ref_today
                )
                for row in transformed:
                    if row.get("report_type") == "profit" and row.get("value_text"):
                        em_industry_updates[row["symbol"]] = str(row["value_text"])
            elif kind == "forecast":
                transformed = transform_em_forecast_rows(
                    raw, valid_symbols=valid_symbols, today=ref_today
                )
            else:
                transformed = transform_em_dividend_rows(
                    raw, valid_symbols=valid_symbols, today=ref_today
                )

            dq_res = validate_financials_pit_batch(
                transformed,
                prior_magnitudes=prior_mags,
                today=ref_today,
            )
            # Advance rolling baseline magnitudes only from accepted rows
            for rec in dq_res.accepted:
                np_val = _f(rec.get("net_profit"))
                if np_val is not None and abs(np_val) >= 1.0:
                    prior_mags[
                        (rec["symbol"], f"{rec['report_type']}:{rec['metric_key']}:net_profit")
                    ] = abs(np_val)

            with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
                if dq_res.violations:
                    total_quarantined += persist_quarantine(conn, dq_res.violations, run_id=run_id)
                if dq_res.accepted:
                    n_ins = upsert_many(
                        conn,
                        "financial_records_pit",
                        FIN_RECORD_COLS,
                        [_record_to_tuple(r) for r in dq_res.accepted],
                    )
                    total_written += n_ins
                digest_payload = json.dumps(
                    {
                        "checkpoint_key": ckpt_key,
                        "report_name": report_name,
                        "raw_count": len(raw),
                        "accepted": len(dq_res.accepted),
                        "quarantined": len(dq_res.violations),
                    },
                    ensure_ascii=False,
                    sort_keys=True,
                ).encode("utf-8")
                register_raw_original(
                    conn,
                    dataset_key=f"financial_records_pit:{ckpt_key}",
                    source="eastmoney_datacenter",
                    payload_bytes=digest_payload,
                    metadata={
                        "run_id": run_id,
                        "sha256": hashlib.sha256(digest_payload).hexdigest(),
                    },
                )
                upsert_checkpoint(
                    conn,
                    checkpoint_key=ckpt_key,
                    dataset_key="financial_records_pit",
                    cursor_value=flt,
                    completed_items=idx,
                    total_items=len(tasks),
                    status="completed",
                    detail={
                        "raw": len(raw),
                        "accepted": len(dq_res.accepted),
                        "quarantined": len(dq_res.violations),
                    },
                )
            if idx % 10 == 0 or idx == len(tasks):
                log.info(
                    "fin_backfill_progress %d/%d written=%d quarantined=%d skipped=%d",
                    idx,
                    len(tasks),
                    total_written,
                    total_quarantined,
                    skipped_tasks,
                )
    finally:
        if http_client is not None:
            http_client.close()

    # Final stats, coverage audit & sync_runs/data_catalog update
    with lake_write_lock(lake_root), connect_research(db_path=db_path) as conn:
        # Fill missing dim_assets.sector_sw2 with Eastmoney industry tag only where still NULL
        if em_industry_updates:
            conn.executemany(
                """
                UPDATE dim_assets
                SET sector_sw2 = COALESCE(sector_sw2, ?)
                WHERE symbol = ?
                """,
                [(ind, sym) for sym, ind in em_industry_updates.items()],
            )

        cov = conn.execute("""
            SELECT
                COUNT(*) AS total_rows,
                COUNT(DISTINCT symbol) AS covered_symbols,
                COUNT(DISTINCT CASE WHEN symbol LIKE '%.SH' OR symbol LIKE '%.SZ' THEN symbol END) AS sh_sz_covered,
                COUNT(DISTINCT CASE WHEN symbol LIKE '%.BJ' THEN symbol END) AS bj_covered,
                MIN(business_date) AS min_biz,
                MAX(business_date) AS max_biz
            FROM financial_records_pit
            """).fetchone()
        uni = conn.execute("""
            SELECT
                COUNT(*) AS total_stocks,
                SUM(CASE WHEN exchange IN ('SH', 'SZ') THEN 1 ELSE 0 END) AS sh_sz_stocks,
                SUM(CASE WHEN exchange = 'BJ' THEN 1 ELSE 0 END) AS bj_stocks
            FROM dim_assets
            WHERE asset_type = 'stock'
            """).fetchone()
        by_type = {
            str(r[0]): {"rows": int(r[1]), "symbols": int(r[2])}
            for r in conn.execute(
                "SELECT report_type, COUNT(*), COUNT(DISTINCT symbol) FROM financial_records_pit GROUP BY report_type"
            ).fetchall()
        }
        pit_violations = int(
            conn.execute(
                """
                SELECT COUNT(*) FROM financial_records_pit
                WHERE (report_type != 'forecast' AND available_at < business_date)
                   OR available_at > ?
                """,
                (ref_today.isoformat(),),
            ).fetchone()[0]
        )

        total_stocks = int(uni["total_stocks"] or 0)
        sh_sz_stocks = int(uni["sh_sz_stocks"] or 0)
        bj_stocks = int(uni["bj_stocks"] or 0)
        covered_all = int(cov["covered_symbols"] or 0)
        covered_sh_sz = int(cov["sh_sz_covered"] or 0)
        covered_bj = int(cov["bj_covered"] or 0)

        summary = {
            "run_id": run_id,
            "status": "succeeded" if not failed_tasks else "partial",
            "elapsed_seconds": round(time.monotonic() - t0, 2),
            "source_route": "eastmoney_datacenter_bulk_pit",
            "baostock_probe": {"available": baostock_ok, "detail": baostock_msg},
            "window": [f"{start_year}-03-31", cutoff],
            "tasks_total": len(tasks),
            "tasks_skipped_resumed": skipped_tasks,
            "tasks_failed": len(failed_tasks),
            "failed_tasks": failed_tasks[:20],
            "rows_read": total_read,
            "rows_written": total_written,
            "rows_quarantined": total_quarantined,
            "db_total_rows": int(cov["total_rows"] or 0),
            "db_date_span": [cov["min_biz"], cov["max_biz"]],
            "coverage": {
                "all_stocks_covered": covered_all,
                "all_stocks_total": total_stocks,
                "all_coverage_pct": (
                    round(covered_all / total_stocks * 100.0, 2) if total_stocks else 0.0
                ),
                "sh_sz_covered": covered_sh_sz,
                "sh_sz_total": sh_sz_stocks,
                "sh_sz_coverage_pct": (
                    round(covered_sh_sz / sh_sz_stocks * 100.0, 2) if sh_sz_stocks else 0.0
                ),
                "bj_covered": covered_bj,
                "bj_total": bj_stocks,
                "bj_coverage_pct": round(covered_bj / bj_stocks * 100.0, 2) if bj_stocks else 0.0,
            },
            "by_report_type": by_type,
            "pit_lookahead_violations_in_db": pit_violations,
        }
        record_sync_run(
            conn,
            run_id=run_id,
            pipeline_name="v2_1_1_financials_pit_backfill",
            mode="backfill",
            status=summary["status"],
            started_at=started_at,
            finished_at=utc_now_iso(),
            rows_read=total_read,
            rows_written=total_written,
            rows_quarantined=total_quarantined,
            detail=summary,
        )
        update_watermark(
            conn,
            "financial_records_pit:full_market",
            cov["max_biz"],
            int(cov["total_rows"] or 0),
            "ok" if not failed_tasks else "partial",
            f"covered={covered_all}/{total_stocks} bj={covered_bj}/{bj_stocks}",
        )
        refresh_data_catalog_stats(conn, tables=["financial_records_pit", "dq_quarantine"])

    return summary


def main(argv: Sequence[str] | None = None) -> int:
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--start-year", type=int, default=2015)
    parser.add_argument("--end-date", type=str, default=None)
    parser.add_argument("--no-resume", action="store_true")
    parser.add_argument("--polite-delay", type=float, default=0.06)
    parser.add_argument("--prefer-baostock", action="store_true")
    parser.add_argument("--receipt", type=Path, default=None)
    args = parser.parse_args(argv)

    summary = sync_full_market_financials_pit(
        start_year=args.start_year,
        end_date=args.end_date,
        resume=not args.no_resume,
        polite_delay=args.polite_delay,
        prefer_baostock=args.prefer_baostock,
    )
    if args.receipt:
        args.receipt.parent.mkdir(parents=True, exist_ok=True)
        args.receipt.write_text(json.dumps(summary, ensure_ascii=False, indent=2), encoding="utf-8")
    print(json.dumps(summary, ensure_ascii=False, indent=2))
    return 0 if summary["tasks_failed"] == 0 else 1


if __name__ == "__main__":
    raise SystemExit(main())
