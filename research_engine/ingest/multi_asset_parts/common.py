"""Shared schema columns, asset specs, and pure-stdlib helpers for multi-asset sync."""

from __future__ import annotations

import importlib
import math
import sys
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

_FACADE_MODULE_NAME = "research_engine.ingest.multi_asset_sync"


def _facade() -> Any:
    """Return the multi_asset_sync facade module so monkeypatching always works."""
    mod = sys.modules.get(_FACADE_MODULE_NAME)
    if mod is None:
        mod = importlib.import_module(_FACADE_MODULE_NAME)
    return mod


DEFAULT_RESEARCH_WEB_ROOT = Path.home() / ".research-workbench" / "research-web"

BAR_COLS: list[str] = [
    "symbol",
    "trade_date",
    "asset_type",
    "open",
    "high",
    "low",
    "close",
    "preclose",
    "volume",
    "amount",
    "turnover_rate_pct",
    "pct_chg",
    "pe_ttm",
    "pb_mrq",
    "ps_ttm",
    "is_st",
    "available_at",
    "pit_basis",
    "source",
    "extra_json",
]

DIM_ASSET_COLS: list[str] = [
    "symbol",
    "code",
    "name",
    "asset_type",
    "exchange",
    "board_type",
    "sector_sw1",
    "sector_sw2",
    "list_date",
    "delist_date",
    "is_st",
    "is_golden_50",
    "tag",
    "as_of_date",
    "source",
    "extra_json",
]

ADJ_FACTOR_COLS: list[str] = [
    "symbol",
    "trade_date",
    "adj_factor",
    "cum_factor",
    "ex_div_date",
    "div_cash_ps",
    "bonus_share_ps",
    "split_ratio",
    "factor_contract",
    "available_at",
    "pit_basis",
    "source",
    "extra_json",
]

DERIV_COLS: list[str] = [
    "symbol",
    "trade_date",
    "contract_type",
    "open",
    "high",
    "low",
    "close",
    "settle",
    "volume",
    "open_interest",
    "amount",
    "pct_chg",
    "available_at",
    "pit_basis",
    "source",
    "extra_json",
]

SPOT_COLS: list[str] = [
    "series_id",
    "business_date",
    "available_at",
    "pit_basis",
    "commodity",
    "metric_type",
    "value",
    "unit",
    "extra_json",
    "source",
]

BOND_COLS: list[str] = [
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
]

FUND_RECORD_COLS: list[str] = [
    "symbol",
    "business_date",
    "available_at",
    "pit_basis",
    "record_type",
    "item_key",
    "unit_nav",
    "acc_nav",
    "shares",
    "payload_json",
    "source",
]

# (canonical_symbol, sina_main_code, name, exchange, category)
DOMESTIC_FUTURES_SPECS: tuple[tuple[str, str, str, str, str], ...] = (
    # Existing 8 commodity main continuous contracts
    ("CU0.FUT", "CU0", "沪铜主连", "SHFE", "commodity_futures"),
    ("AU0.FUT", "AU0", "沪金主连", "SHFE", "commodity_futures"),
    ("RB0.FUT", "RB0", "螺纹钢主连", "SHFE", "commodity_futures"),
    ("JM0.FUT", "JM0", "焦煤主连", "DCE", "commodity_futures"),
    ("JD0.FUT", "JD0", "鸡蛋主连", "DCE", "commodity_futures"),
    ("SC0.FUT", "SC0", "原油主连", "INE", "commodity_futures"),
    ("LH0.FUT", "LH0", "生猪主连", "DCE", "commodity_futures"),
    ("LC0.FUT", "LC0", "碳酸锂主连", "GFEX", "commodity_futures"),
    # P1: 4 Stock Index Futures main continuous contracts
    ("IF0.FUT", "IF0", "沪深300股指主连", "CFFEX", "index_futures"),
    ("IH0.FUT", "IH0", "上证50股指主连", "CFFEX", "index_futures"),
    ("IC0.FUT", "IC0", "中证500股指主连", "CFFEX", "index_futures"),
    ("IM0.FUT", "IM0", "中证1000股指主连", "CFFEX", "index_futures"),
    # P1: 4 Treasury Bond Futures main continuous contracts
    ("TL0.FUT", "TL0", "30年期国债主连", "CFFEX", "bond_futures"),
    ("T0.FUT", "T0", "10年期国债主连", "CFFEX", "bond_futures"),
    ("TF0.FUT", "TF0", "5年期国债主连", "CFFEX", "bond_futures"),
    ("TS0.FUT", "TS0", "2年期国债主连", "CFFEX", "bond_futures"),
)

# (canonical_symbol, sina_symbol, name, exchange, spot_series_id, commodity_tag, unit)
GLOBAL_COMMODITY_SPECS: tuple[tuple[str, str, str, str, str, str, str], ...] = (
    ("XAUUSD", "XAU", "伦敦金现 (XAU/USD)", "LBMA", "GLOBAL_XAUUSD_SPOT", "gold", "usd_oz"),
    ("XAGUSD", "XAG", "伦敦银现 (XAG/USD)", "LBMA", "GLOBAL_XAGUSD_SPOT", "silver", "usd_oz"),
    ("BRENT", "OIL", "布伦特原油", "ICE", "GLOBAL_BRENT_CRUDE_SPOT", "crude_brent", "usd_bbl"),
    ("LMECU", "CAD", "LME 伦铜", "LME", "GLOBAL_LME_COPPER_SPOT", "copper", "usd_ton"),
    ("WTI", "CL", "WTI 纽约原油", "NYMEX", "GLOBAL_WTI_SINA_SPOT", "crude_wti", "usd_bbl"),
    ("GC.CMX", "GC", "COMEX 黄金", "COMEX", "GLOBAL_COMEX_GOLD_FUT", "gold", "usd_oz"),
    ("COMEXSI", "SI", "COMEX 白银", "COMEX", "GLOBAL_COMEX_SILVER_FUT", "silver", "usd_oz"),
    ("COMEXHG", "HG", "COMEX 美铜", "COMEX", "GLOBAL_COMEX_COPPER_FUT", "copper", "usd_lb"),
)


def _f(val: Any) -> float | None:
    if val is None or isinstance(val, bool) or val == "":
        return None
    try:
        num = float(str(val).replace(",", "").strip())
        return num if math.isfinite(num) else None
    except (TypeError, ValueError):
        return None


def _no_proxy_get(
    url: str, *, timeout: float = 12.0, headers: dict[str, str] | None = None
) -> bytes:
    opener = urllib.request.build_opener(urllib.request.ProxyHandler({}))
    hdrs = {"User-Agent": "Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36"}
    if headers:
        hdrs.update(headers)
    req = urllib.request.Request(url, headers=hdrs)
    with opener.open(req, timeout=timeout) as resp:
        return resp.read()


def _shanghai_today() -> date:
    return (datetime.now(UTC) + timedelta(hours=8)).date()


def _latest_benchmark_date(
    conn: Any,
    symbol: str = "000300.SH",
    fallback: str | None = None,
) -> str:
    row = conn.execute(
        "SELECT MAX(trade_date) FROM bars_daily_raw WHERE symbol = ?",
        (symbol,),
    ).fetchone()
    if row and row[0]:
        return str(row[0])[:10]
    return fallback or _facade()._shanghai_today().isoformat()


def _normalize_cn_prefixed_symbol(raw_sym: str) -> tuple[str, str, str] | None:
    s = str(raw_sym or "").strip().lower()
    if len(s) >= 8 and s[:2] in {"sh", "sz", "bj"}:
        exch = s[:2].upper()
        code = s[2:]
        return f"{code}.{exch}", code, exch
    return None
