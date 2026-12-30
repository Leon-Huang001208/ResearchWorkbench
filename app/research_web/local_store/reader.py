"""Read-only priority hit layer for WorkDisk-backed LocalDataStore."""

from __future__ import annotations

import bisect
import json
import math
import os
import re
import sqlite3
import threading
import uuid
import zlib
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from core.observability import get_logger

from ..datahub import providers
from ..datahub.contracts import RAW_STOCK_SEMANTICS, BusinessQuery, is_concrete_source
from ..datahub.providers import ProviderError, cn_stock_identity
from ..datahub.providers_akshare import (
    CHINA_MACRO_SCHEMA,
    FUND_FLOW_SCHEMA,
    SINA_FINANCIAL_SCHEMA,
)
from ..datahub.providers_baostock import FINANCIAL_SCHEMA as BAOSTOCK_FINANCIAL_SCHEMA
from ..datahub.providers_baostock_cashflow import CASH_FLOW_SCHEMA
from ..datahub.providers_bea_archive import SCHEMA as BEA_ARCHIVE_SCHEMA
from ..datahub.providers_external import (
    EXTERNAL_ENVELOPE_CONTRACT,
    EXTERNAL_ENVELOPES,
    OFFICIAL_NUMERIC,
    SPDR_NUMERIC_CONTRACT,
    official_numeric_contract,
)
from ..datahub.providers_kapsarc import KAPSARC_NUMERIC_CONTRACT
from ..datahub.providers_public_phase2 import resolve_global_commodity
from ..datahub.providers_wgc import WGC_DATASETS, WGC_NUMERIC_CONTRACT
from .models import (
    BEA_ARCHIVE_SERIES,
    LocalStoreError,
    canonical_json_bytes,
    normalize_date_str,
    parse_utc_datetime,
)
from .storage import LocalDataStore
from .workdisk import verify_workdisk_root

log = get_logger(__name__)

_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
DEFAULT_UNIFIED_LAKE_ROOT = Path("/Volumes/WorkDisk/Data/RWB/a_share_research_lake")

_LAKE_SOURCE_TO_DATAHUB: dict[str, str] = {
    "baostock": "baostock",
    "baostock_gap_backfill": "baostock",
    "akshare": "akshare",
    "akshare_csindex": "akshare",
    "akshare_cni": "akshare",
    "csindex_daily_snapshot": "akshare",
    "cnindex_daily_snapshot": "akshare",
    "huazheng_daily_snapshot": "akshare",
    "sina_global_index_daily": "global_indices",
    "akshare_bond_china_yield": "akshare",
    "akshare_sina_bj": "akshare",
    "akshare_sina_etf": "akshare",
    "akshare_sina_etf_daily": "akshare",
    "akshare_sina_etf_category": "akshare",
    "akshare_sina": "akshare",
    "akshare_sina_fut": "ext_global_commodity",
    "akshare_futures_main_sina": "ext_global_commodity",
    "akshare_sw": "akshare",
    "akshare_sw_daily": "akshare",
    "akshare_em": "akshare",
    "akshare_em_lhb": "akshare",
    "akshare_macro": "akshare",
    "akshare_bond_zh_us": "akshare",
    "akshare_bond_cb_sina": "akshare",
    "akshare_lpr": "akshare",
    "akshare_fund_exchange_nav_em": "eastmoney_fund",
    "sina_market_center_daily": "akshare",
    "sina_hk_market_center": "global_indices",
    "sina_us_category": "global_indices",
    "sina_global_futures": "ext_global_commodity",
    "tencent_fqkline": "akshare",
    "tencent_fqkline_bj": "akshare",
    "tencent_fqkline_overseas": "global_indices",
    "wind": "wind",
    "tinysoft": "tinysoft",
    "ext_finance_mcp": "ext_finance_mcp",
}


def _lake_asset_list_date(conn: sqlite3.Connection, symbol: str) -> str | None:
    """Read official listing date from `dim_assets` when present (never synthesize from MIN(trade_date))."""
    try:
        row = conn.execute(
            "SELECT list_date FROM dim_assets WHERE symbol = ? LIMIT 1",
            (symbol,),
        ).fetchone()
    except sqlite3.Error:
        return None
    if not row or not row["list_date"]:
        return None
    raw = str(row["list_date"]).strip()[:10]
    try:
        date.fromisoformat(raw)
        return raw
    except ValueError:
        return None


def _lake_window_has_coverage_gap(
    present_dates: Sequence[str] | set[str],
    *,
    start_d: str | None,
    end_d: str | None,
    list_date: str | None = None,
    as_of: Any = None,
    max_holiday_slack_days: int = 10,
    min_unbounded_rows: int = 5,
) -> bool:
    """Return True when lake rows do not cover the requested window and should miss to upstream.

    Prevents newly-ingested 1-day closing snapshots (e.g. full-market HK/US equities, new ETFs,
    convertible bonds, or fund NAVs) from short-circuiting multi-week/multi-month history queries.
    """
    if not present_dates:
        return True
    first_bar = min(present_dates)
    last_bar = max(present_dates)
    try:
        first_dt = date.fromisoformat(first_bar[:10])
        last_dt = date.fromisoformat(last_bar[:10])
    except ValueError:
        return True

    if start_d is not None:
        effective_start = start_d[:10]
        if list_date is not None and list_date[:10] > effective_start:
            effective_start = list_date[:10]
        try:
            start_dt = date.fromisoformat(effective_start)
        except ValueError:
            return True
        if (end_d is None or effective_start <= end_d[:10]) and (
            first_dt - start_dt
        ).days > max_holiday_slack_days:
            return True

    if end_d is not None and as_of is None:
        try:
            end_dt = date.fromisoformat(end_d[:10])
        except ValueError:
            return True
        if (end_dt - last_dt).days > max_holiday_slack_days:
            return True

    if (
        start_d is None
        and end_d is None
        and as_of is None
        and min_unbounded_rows > 1
        and len(present_dates) < min_unbounded_rows
    ):
        if list_date is None:
            return True
        try:
            list_dt = date.fromisoformat(list_date[:10])
            if (last_dt - list_dt).days > max_holiday_slack_days:
                return True
        except ValueError:
            return True

    return False


def _resolve_global_commodity_lake_candidates(
    raw_asset: str,
) -> tuple[str, tuple[str, ...]] | None:
    """Resolve DataHub global commodity codes/aliases (incl. COMEXGC <-> GC.CMX) to lake symbols."""
    cleaned = str(raw_asset or "").strip().upper()
    if not cleaned:
        return None
    if cleaned == "GC.CMX":
        return ("GC.CMX", ("GC.CMX", "COMEXGC"))
    resolved = resolve_global_commodity(cleaned)
    if resolved is None:
        return None
    canonical = resolved[0]
    if canonical == "COMEXGC":
        return ("COMEXGC", ("COMEXGC", "GC.CMX"))
    return (canonical, (canonical,))


@dataclass(frozen=True)
class LocalReadThroughPlan:
    """Read-through execution plan returned by `LocalDataReader.plan_read_through`."""

    status: str  # "complete" | "partial_gaps"
    local_result: providers.Result
    missing_ranges: tuple[tuple[str, str], ...] = ()
    missing_dates: tuple[str, ...] = ()
    expected_dates: tuple[str, ...] = ()
    source: str = ""


def _map_lake_source(raw_source: str) -> str:
    cleaned = str(raw_source or "").strip().lower()
    source = _LAKE_SOURCE_TO_DATAHUB.get(cleaned, cleaned)
    return source if is_concrete_source(source) else ""


def _is_live_stock_quote_query(query: BusinessQuery) -> bool:
    """Live stock quote queries (`get_stock_quote`) must bypass local read-through and hit upstream."""
    if query.capability != "market_snapshot":
        return False
    if query.as_of is not None:
        return False
    params = query.parameters
    return bool(params.get("assets") or params.get("asset") or params.get("quote_mode"))


def _group_contiguous_date_ranges(
    missing_dates: Sequence[str],
    *,
    max_bridge_days: int = 3,
) -> tuple[tuple[str, str], ...]:
    """Coalesce sorted ISO dates into compact `(start_date, end_date)` ranges."""
    unique = sorted({str(d)[:10] for d in missing_dates if d})
    if not unique:
        return ()
    ranges: list[tuple[str, str]] = []
    cur_start = unique[0]
    cur_end = unique[0]
    prev_d = date.fromisoformat(unique[0])
    for raw in unique[1:]:
        d = date.fromisoformat(raw)
        if (d - prev_d).days <= max_bridge_days:
            cur_end = raw
        else:
            ranges.append((cur_start, cur_end))
            cur_start = raw
            cur_end = raw
        prev_d = d
    ranges.append((cur_start, cur_end))
    return tuple(ranges)


def _lake_dynamic_adjust_rows(
    bars: list[dict[str, Any]],
    factors: list[tuple[str, float, float]],
    *,
    adjust: str,
    as_of: str | None = None,
    used_indices: set[int] | None = None,
) -> list[dict[str, Any]]:
    """Pure-stdlib dynamic QFQ/HFQ calculation matching `lake_store.apply_dynamic_adjustment`."""
    if not bars:
        return []
    adj_mode = str(adjust or "none").strip().lower()
    f_dates = [f[0] for f in factors]
    f_adj = [f[1] for f in factors]
    f_cum = [f[2] for f in factors]

    step_adj: list[float] = []
    step_cum: list[float] = []
    for bar in bars:
        dt = str(bar["trade_date"])
        if not f_dates:
            step_adj.append(1.0)
            step_cum.append(1.0)
        else:
            pos = bisect.bisect_right(f_dates, dt) - 1
            pos = max(pos, 0)
            if used_indices is not None:
                used_indices.add(pos)
            step_adj.append(f_adj[pos])
            step_cum.append(f_cum[pos])

    has_non_unit_tail = bool(step_adj and abs(step_adj[-1] - 1.0) > 1e-9)
    if as_of is not None:
        as_of_day = str(as_of)[:10]
        anchor_idx = -1
        for i, bar in enumerate(bars):
            if str(bar["trade_date"]) <= as_of_day:
                anchor_idx = i
        if anchor_idx < 0:
            return []
        anchor_cum = step_cum[anchor_idx] or 1.0
        qfq_mults = [c / anchor_cum for c in step_cum]
    elif has_non_unit_tail:
        qfq_mults = list(step_adj)
    else:
        tail_cum = step_cum[-1] or 1.0
        qfq_mults = [c / tail_cum for c in step_cum]

    mults = (
        qfq_mults if adj_mode == "qfq" else (step_cum if adj_mode == "hfq" else [1.0] * len(bars))
    )
    out: list[dict[str, Any]] = []
    for bar, mult in zip(bars, mults, strict=True):
        row = dict(bar)
        if adj_mode in {"qfq", "hfq"}:
            for col in ("open", "high", "low", "close", "preclose"):
                val = row.get(col)
                if val is not None:
                    row[col] = float(val) * mult
        row["adjustment"] = adj_mode
        out.append(row)
    return out


def _parse_intraday_bound(raw: str | None) -> datetime | None:
    if not raw or not isinstance(raw, str):
        return None
    text = raw.strip()
    if not text:
        return None
    if len(text) == 10 and text[4:5] == "-" and text[7:8] == "-":
        return None
    try:
        dt = datetime.fromisoformat(text)
    except ValueError:
        return parse_utc_datetime(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=_SHANGHAI_TZ)
    return dt.astimezone(UTC)


_CN_STOCK_VERIFIED_SOURCES = frozenset({"akshare", "baostock", "wind", "ext_finance_mcp"})
_SOURCE_PRIORITY: tuple[str, ...] = (
    "akshare",
    "baostock",
    "ext_finance_mcp",
    "wind",
    "eastmoney_fund",
    "eastmoney",
    "bea_archive",
    "ext_fred",
    "ext_nyfed",
    "ext_treasury",
    "ext_worldbank",
    "ext_wgc",
    "ext_spdr",
    "ext_kapsarc",
    "ext_bls",
    "cls",
    "ext_wallstreetcn",
    "ext_jin10",
    "ext_fed",
    "ext_eastmoney",
    "ext_aihot",
    "akshare_minute",
    "tinysoft",
    "local_cache",
    "local_archive",
)

_CNY_STOCK_FIELDS: dict[str, dict[str, str | None]] = {
    "open": {"unit": "currency_per_share", "currency": "CNY"},
    "high": {"unit": "currency_per_share", "currency": "CNY"},
    "low": {"unit": "currency_per_share", "currency": "CNY"},
    "close": {"unit": "currency_per_share", "currency": "CNY"},
    "volume": {"unit": "share", "currency": None},
    "turnover": {"unit": "currency", "currency": "CNY"},
}


def _utc_now(clock: Callable[[], datetime] | None = None) -> datetime:
    dt = clock() if clock is not None else datetime.now(UTC)
    if dt.tzinfo is None:
        return dt.replace(tzinfo=UTC)
    return dt.astimezone(UTC)


def _weekday_dates(start_str: str, end_str: str) -> list[str]:
    start = date.fromisoformat(start_str)
    end = date.fromisoformat(end_str)
    out: list[str] = []
    cur = start
    while cur <= end:
        if cur.weekday() < 5:
            out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _all_dates(start_str: str, end_str: str) -> list[str]:
    start = date.fromisoformat(start_str)
    end = date.fromisoformat(end_str)
    out: list[str] = []
    cur = start
    while cur <= end:
        out.append(cur.isoformat())
        cur += timedelta(days=1)
    return out


def _units_dict(raw: Any) -> dict[str, Any]:
    if isinstance(raw, dict):
        return raw
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = json.loads(raw)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            return {}
    return {}


def _unit_name_and_currency(val: Any) -> tuple[str | None, str | None]:
    if isinstance(val, dict):
        unit = val.get("unit")
        cur = val.get("currency")
        return (
            str(unit).strip() if unit is not None else None,
            str(cur).strip() if cur is not None else None,
        )
    if isinstance(val, str):
        text = val.strip()
        return (text, "CNY" if text in {"CNY", "CNY/share"} else None)
    return (None, None)


def _is_verified_cny_stock_record(row: dict[str, Any]) -> bool:
    if row.get("source") not in _CN_STOCK_VERIFIED_SOURCES:
        return False
    units = _units_dict(row.get("units_json"))
    if not units:
        return False
    price_spec = units.get("price") if "price" in units else units.get("close")
    price_unit, price_cur = _unit_name_and_currency(price_spec)
    if price_unit not in {"CNY", "CNY/share", "currency_per_share"}:
        return False
    if price_cur is not None and price_cur != "CNY":
        return False
    for key in ("open", "high", "low", "close"):
        if key in units:
            k_unit, k_cur = _unit_name_and_currency(units[key])
            if k_unit not in {"CNY", "CNY/share", "currency_per_share"}:
                return False
            if k_cur is not None and k_cur != "CNY":
                return False
    vol_unit, _ = _unit_name_and_currency(units.get("volume"))
    if vol_unit != "share":
        return False
    for amt_key in ("amount", "turnover"):
        if amt_key in units:
            a_unit, a_cur = _unit_name_and_currency(units[amt_key])
            if a_unit not in {"CNY", "currency"}:
                return False
            if a_cur is not None and a_cur != "CNY":
                return False
    for val in units.values():
        u_name, _ = _unit_name_and_currency(val)
        if u_name in {"unverified", "provider_defined", None, ""}:
            return False
    for key in ("open", "high", "low", "close", "volume"):
        val = row.get(key)
        if (
            val is None
            or isinstance(val, bool)
            or not isinstance(val, (int, float))
            or not math.isfinite(float(val))
            or float(val) < 0
        ):
            return False
    try:
        cn_stock_identity(row.get("symbol"))
    except ProviderError:
        return False
    return True


def _source_rank(source: str) -> tuple[int, str]:
    try:
        idx = _SOURCE_PRIORITY.index(source)
    except ValueError:
        idx = len(_SOURCE_PRIORITY)
    return (idx, source)


class LocalDataReader:
    """Fast, read-only WorkDisk local-store reader with strict PIT, semantics, and TTL gates."""

    def __init__(
        self,
        root: Path | str | None = None,
        *,
        lake_root: Path | str | None = None,
        enabled: bool | None = None,
        require_workdisk: bool | None = None,
        market_ttl_seconds: float = 900.0,
        news_ttl_seconds: float = 60.0,
        allow_stale_ttl_seconds: float = 7 * 86400.0,
        clock: Callable[[], datetime] | None = None,
    ) -> None:
        if enabled is None:
            env_val = os.environ.get("RWB_LOCAL_DATA_READ_ENABLED", "").strip().lower()
            self.enabled = env_val not in {"0", "false", "no", "off"}
        else:
            self.enabled = bool(enabled)

        self._store = LocalDataStore(root, require_workdisk=require_workdisk)
        self.root = self._store.root
        self.require_workdisk = require_workdisk
        self.market_ttl_seconds = max(1.0, float(market_ttl_seconds))
        self.news_ttl_seconds = max(1.0, float(news_ttl_seconds))
        self.allow_stale_ttl_seconds = max(1.0, float(allow_stale_ttl_seconds))
        self.clock = clock or (lambda: datetime.now(UTC))
        self._lake_tls = threading.local()
        self._lake_conns_lock = threading.Lock()
        self._lake_conns: set[sqlite3.Connection] = set()

        # Option-A unified research lake root (pure stdlib read-only SQLite WAL).
        # Explicitly isolated when `root` is provided in unit tests unless `lake_root` or env is set.
        if lake_root is not None:
            self.lake_root: Path | None = Path(os.path.abspath(os.path.expanduser(str(lake_root))))
        else:
            env_lake = (
                os.environ.get("RWB_PIT_LAKE_ROOT", "").strip()
                or os.environ.get("RWB_RESEARCH_LAKE_ROOT", "").strip()
            )
            if env_lake:
                self.lake_root = Path(os.path.abspath(os.path.expanduser(env_lake)))
            elif root is None:
                self.lake_root = DEFAULT_UNIFIED_LAKE_ROOT
            else:
                self.lake_root = None

    def _store_ready(self) -> bool:
        if not self.enabled:
            return False
        if not self.root.is_symlink() and not self.root.exists():
            return False
        try:
            self._store.verify_root(use_cache=True)
            manifest = self._store.manifest_path
            catalog = self._store.catalog_path
            if (
                manifest.is_symlink()
                or catalog.is_symlink()
                or not manifest.is_file()
                or not catalog.is_file()
            ):
                return False
            return self._store._read_manifest_store_id() is not None
        except (LocalStoreError, OSError) as exc:
            log.debug("local_data_reader_unavailable", error=str(exc))
            return False

    def _read_raw_originals(
        self, records: Sequence[dict[str, Any]], fallback_rows: list[dict[str, Any]]
    ) -> list[bytes]:
        raw_list: list[bytes] = []
        seen_hashes: set[str] = set()
        for rec in records:
            raw_hash = str(rec.get("raw_hash") or "").strip().lower()
            if not raw_hash or raw_hash in seen_hashes:
                continue
            seen_hashes.add(raw_hash)
            orig_path = self._store.root / "originals" / raw_hash[:2] / f"{raw_hash}.zlib"
            try:
                if orig_path.is_file() and not orig_path.is_symlink():
                    raw_list.append(zlib.decompress(orig_path.read_bytes()))
            except (OSError, zlib.error):
                continue
        if not raw_list:
            raw_list.append(canonical_json_bytes(fallback_rows))
        return raw_list

    def _calendar_dates_from_store(
        self, start_str: str, end_str: str
    ) -> tuple[list[str], list[str]] | None:
        try:
            cal = self._store.query_records(
                "market_quotes_indices.trading_calendar",
                symbol="CN",
                start_date=start_str,
                end_date=end_str,
                limit=5000,
                table_name="trading_calendar",
            )
        except (LocalStoreError, sqlite3.Error, OSError):
            return None
        if not cal.records:
            return None
        trading: set[str] = set()
        non_trading: set[str] = set()
        for row in cal.records:
            day = str(row["trade_date"])
            if int(row.get("is_trading_day", 0)) == 1:
                trading.add(day)
            else:
                non_trading.add(day)
        if not (trading | non_trading):
            return None
        return sorted(trading), sorted(non_trading)

    def _has_open_gaps(
        self,
        dataset_id: str,
        scope_key: str | None,
        source: str,
        start_str: str | None,
        end_str: str | None,
        expected_set: set[str] | None,
    ) -> bool:
        try:
            gaps = self._store.list_open_gaps(
                dataset_id,
                scope_key=scope_key,
                source=source,
                limit=1000,
            )
            if not gaps and scope_key is not None:
                gaps = self._store.list_open_gaps(
                    dataset_id,
                    scope_key="*",
                    source=source,
                    limit=1000,
                )
        except (LocalStoreError, sqlite3.Error, OSError):
            return False
        for g in gaps:
            day = str(g.get("missing_date") or "")
            if not day:
                continue
            if expected_set is not None and day in expected_set:
                return True
            if start_str is not None and end_str is not None and start_str <= day <= end_str:
                return True
            if expected_set is None and start_str is None and end_str is None:
                return True
        return False

    def _resolve_targets(
        self, query: BusinessQuery, exact_source: str | None
    ) -> list[dict[str, Any]]:
        """Map a BusinessQuery to candidate `(dataset_id, table_name, symbol, start, end, extra)`."""
        params = query.parameters
        cap = query.capability

        if cap == "market_bars":
            asset_type = str(params.get("asset_type", "stock")).lower()
            freq = str(params.get("frequency", "daily")).lower()
            adj = str(params.get("adjustment", "none")).lower()
            asset = str(params.get("asset", "")).strip() or None
            start_d = params.get("start_date")
            end_d = params.get("end_date")
            if freq in {"1m", "5m", "15m", "30m", "60m", "120m"}:
                prefix = "etf_minute" if asset_type == "etf" else "stock_minute"
                return [
                    {
                        "dataset_id": f"market_quotes_indices.{prefix}.{freq}.{adj}",
                        "table_name": "bars_minute",
                        "symbol": asset,
                        "start_date": start_d,
                        "end_date": end_d,
                        "cycle": freq,
                        "adjustment": adj,
                        "asset_type": asset_type,
                    }
                ]
            if freq in {"daily", "day", "1d"}:
                prefix = (
                    "etf_daily"
                    if asset_type == "etf"
                    else ("index_daily" if asset_type == "index" else "stock_daily")
                )
                return [
                    {
                        "dataset_id": f"market_quotes_indices.{prefix}.{adj}",
                        "table_name": "bars_daily",
                        "symbol": asset,
                        "start_date": start_d,
                        "end_date": end_d,
                        "frequency": freq,
                        "adjustment": adj,
                        "asset_type": asset_type,
                    }
                ]
            return []

        if cap == "market_intraday":
            asset_type = str(params.get("asset_type", "stock")).lower()
            if asset_type not in {"stock", "etf", "fund"}:
                return []
            freq = str(params.get("cycle") or params.get("frequency") or "1m").lower()
            if freq not in {"1m", "5m", "15m", "30m", "60m", "120m"}:
                return []
            adj = str(params.get("adjustment", "none")).lower()
            if adj not in {"none", "qfq", "hfq"}:
                return []
            asset = str(params.get("asset", "")).strip() or None
            begin_raw = str(params.get("begin") or "").strip() or None
            end_raw = str(params.get("end") or "").strip() or None
            start_d = params.get("start_date") or (
                begin_raw[:10] if begin_raw and len(begin_raw) >= 10 else None
            )
            end_d = params.get("end_date") or (
                end_raw[:10] if end_raw and len(end_raw) >= 10 else None
            )
            prefix = "etf_minute" if asset_type in {"etf", "fund"} else "stock_minute"
            return [
                {
                    "dataset_id": f"market_quotes_indices.{prefix}.{freq}.{adj}",
                    "table_name": "bars_minute",
                    "symbol": asset,
                    "start_date": start_d,
                    "end_date": end_d,
                    "begin_ts": begin_raw,
                    "end_ts": end_raw,
                    "cycle": freq,
                    "adjustment": adj,
                    "asset_type": asset_type,
                }
            ]

        if cap == "trading_calendar":
            return [
                {
                    "dataset_id": "market_quotes_indices.trading_calendar",
                    "table_name": "trading_calendar",
                    "symbol": str(params.get("market", "CN")).strip() or "CN",
                    "start_date": params.get("start_date"),
                    "end_date": params.get("end_date"),
                }
            ]

        if cap == "financials":
            return [
                {
                    "dataset_id": "financials_fundamentals.financial_statements",
                    "table_name": "financial_records",
                    "symbol": str(params.get("asset", "")).strip() or None,
                    "start_date": None,
                    "end_date": None,
                    "statements": params.get("statements"),
                    "periods": params.get("periods"),
                }
            ]

        if cap == "market_activity":
            ds_name = str(params.get("dataset", "")).strip() or None
            dates = params.get("dates")
            start_d = min(dates) if isinstance(dates, list) and dates else params.get("start_date")
            end_d = max(dates) if isinstance(dates, list) and dates else params.get("end_date")
            asset = str(params.get("asset", "")).strip() or None
            return [
                {
                    "dataset_id": "financials_fundamentals.financial_statements",
                    "table_name": "financial_records",
                    "symbol": asset,
                    "start_date": start_d,
                    "end_date": end_d,
                    "statements": [ds_name] if ds_name else None,
                    "activity_dataset": ds_name,
                },
                {
                    "dataset_id": "market_quotes_indices.market_overview",
                    "table_name": "market_snapshots",
                    "symbol": ds_name,
                    "start_date": start_d,
                    "end_date": end_d,
                    "asset": asset,
                },
            ]

        if cap == "fund_data":
            code = str(params.get("code", "")).strip() or None
            ds_param = str(params.get("dataset", "fund_nav")).strip()
            rec_type_map = {
                "fund_nav": "nav",
                "fund_profile": "profile",
                "fund_distributions": "distributions",
                "fund_holdings": "holdings",
            }
            candidate_codes: list[str | None] = [code]
            if code and "." in code:
                bare_code = code.split(".", 1)[0].strip()
                if bare_code and bare_code not in candidate_codes:
                    candidate_codes.append(bare_code)
            return [
                {
                    "dataset_id": "financials_fundamentals.fund_nav",
                    "table_name": "fund_records",
                    "symbol": sym,
                    "start_date": params.get("start_date"),
                    "end_date": params.get("end_date"),
                    "record_type": rec_type_map.get(ds_param, ds_param),
                    "limit": int(params.get("limit") or 100),
                }
                for sym in candidate_codes
            ]

        if cap == "factor_macro":
            series = params.get("series")
            if series in {"adjustment_metadata", "listing_date", "adjustment_factors"}:
                assets = params.get("assets")
                sym = (
                    str(assets[0]).strip()
                    if isinstance(assets, list) and len(assets) == 1
                    else None
                )
                dates = params.get("dates")
                return [
                    {
                        "dataset_id": "market_quotes_indices.adjustment_factors",
                        "table_name": "adjustment_factors",
                        "symbol": sym,
                        "start_date": (
                            min(dates)
                            if isinstance(dates, list) and dates
                            else params.get("start_date")
                        ),
                        "end_date": (
                            max(dates)
                            if isinstance(dates, list) and dates
                            else params.get("end_date")
                        ),
                        "dates": dates,
                        "series": series,
                    }
                ]
            if series == BEA_ARCHIVE_SERIES or exact_source == "bea_archive":
                return [
                    {
                        "dataset_id": "macro_edb.bea_archive",
                        "table_name": "macro_series",
                        "symbol": str(series) if series else BEA_ARCHIVE_SERIES,
                        "start_date": params.get("start_date"),
                        "end_date": params.get("end_date"),
                    }
                ]
            if series in {"cpi", "gdp", "pmi", "m2"} or exact_source == "akshare":
                return [
                    {
                        "dataset_id": "macro_edb.cn_macro",
                        "table_name": "macro_series",
                        "symbol": str(series) if series else None,
                        "start_date": params.get("start_date"),
                        "end_date": params.get("end_date"),
                    }
                ]
            return [
                {
                    "dataset_id": "macro_edb.global_edb",
                    "table_name": "macro_series",
                    "symbol": str(series) if series else None,
                    "start_date": params.get("start_date"),
                    "end_date": params.get("end_date"),
                }
            ]

        if cap == "external_data":
            ds_param = str(params.get("dataset", "")).strip()
            series_key: str | None = None
            args_raw = params.get("arguments_json")
            if isinstance(args_raw, str) and args_raw.strip():
                try:
                    parsed_args = json.loads(args_raw)
                    if isinstance(parsed_args, dict):
                        p_obj = parsed_args.get("params") or parsed_args.get("query") or parsed_args
                        if isinstance(p_obj, dict) and p_obj.get("series"):
                            series_key = str(p_obj["series"]).strip()
                except ValueError:
                    series_key = None
            limit_val = int(params.get("limit") or 500)
            targets: list[dict[str, Any]] = []
            if ds_param in {"lives", "hot", "news", "items"} or exact_source in {
                "cls",
                "ext_wallstreetcn",
                "ext_jin10",
                "ext_fed",
                "ext_eastmoney",
                "ext_aihot",
                "aihot",
            }:
                targets.append(
                    {
                        "dataset_id": "news_text_kb.news_telegraph",
                        "table_name": "text_items",
                        "symbol": None,
                        "start_date": None,
                        "end_date": None,
                        "limit": limit_val,
                    }
                )
            else:
                targets.append(
                    {
                        "dataset_id": "macro_edb.global_edb",
                        "table_name": "macro_series",
                        "symbol": series_key,
                        "start_date": None,
                        "end_date": None,
                        "limit": limit_val,
                        "ext_dataset": ds_param,
                    }
                )
            return targets

        if cap in {"index_data", "market_snapshot", "search_assets"}:
            snap_key = None
            if cap == "index_data":
                snap_key = str(params.get("dataset") or "indices").strip()
            elif cap == "search_assets":
                snap_key = "asset_directory"
            return [
                {
                    "dataset_id": "market_quotes_indices.market_overview",
                    "table_name": "market_snapshots",
                    "symbol": snap_key,
                    "start_date": params.get("date"),
                    "end_date": params.get("date"),
                    "assets": params.get("assets"),
                    "index": params.get("index"),
                    "keyword": params.get("query"),
                }
            ]

        if cap in {"search_news", "search_announcements", "search_research"}:
            start_d = params.get("start_date")
            end_d = params.get("end_date")
            asset = str(params.get("asset", "")).strip() or None
            keyword = str(params.get("query", "")).strip() or None
            limit_val = int(params.get("limit") or 50)
            if cap == "search_news":
                return [
                    {
                        "dataset_id": "news_text_kb.news_telegraph",
                        "table_name": "text_items",
                        "symbol": asset,
                        "start_date": start_d,
                        "end_date": end_d,
                        "keyword": keyword,
                        "limit": limit_val,
                    },
                    {
                        "dataset_id": "news_text_kb.knowledge_archive",
                        "table_name": "text_items",
                        "symbol": asset,
                        "start_date": start_d,
                        "end_date": end_d,
                        "keyword": keyword,
                        "limit": limit_val,
                    },
                ]
            return [
                {
                    "dataset_id": "news_text_kb.knowledge_archive",
                    "table_name": "text_items",
                    "symbol": asset,
                    "start_date": start_d,
                    "end_date": end_d,
                    "keyword": keyword,
                    "limit": limit_val,
                    "document_type": params.get("document_type"),
                }
            ]

        return []

    def _filter_target_records(
        self,
        records: Sequence[dict[str, Any]],
        query: BusinessQuery,
        target: dict[str, Any],
        *,
        allowed_sources: set[str] | None,
    ) -> list[dict[str, Any]]:
        table_name = target["table_name"]
        as_of_dt = parse_utc_datetime(query.as_of) if query.as_of is not None else None
        out: list[dict[str, Any]] = []

        for rec in records:
            src = str(rec.get("source") or "")
            if allowed_sources is not None and src not in allowed_sources:
                continue

            # Strict PIT check when as_of is provided
            if as_of_dt is not None:
                avail_raw = rec.get("available_at")
                if avail_raw is None or int(rec.get("historical_pit_verified", 0)) != 1:
                    continue
                avail_dt = parse_utc_datetime(str(avail_raw))
                if avail_dt is None or avail_dt > as_of_dt:
                    continue

            # Strict semantics check for raw CNY/share stock daily
            if query.required_semantics == RAW_STOCK_SEMANTICS and (
                table_name != "bars_daily" or not _is_verified_cny_stock_record(rec)
            ):
                continue

            if table_name == "bars_minute":
                req_cycle = target.get("cycle")
                req_adj = target.get("adjustment")
                if req_cycle and rec.get("cycle") != req_cycle:
                    continue
                if req_adj and rec.get("adjustment") != req_adj:
                    continue
                begin_dt = _parse_intraday_bound(target.get("begin_ts"))
                end_dt = _parse_intraday_bound(target.get("end_ts"))
                if begin_dt is not None or end_dt is not None:
                    bar_dt = _parse_intraday_bound(str(rec.get("bar_ts") or ""))
                    if bar_dt is None:
                        continue
                    if begin_dt is not None and bar_dt < begin_dt:
                        continue
                    if end_dt is not None and bar_dt > end_dt:
                        continue

            if table_name == "bars_daily":
                req_adj = target.get("adjustment")
                if req_adj and rec.get("adjustment") != req_adj:
                    continue

            if table_name == "financial_records":
                stmts = target.get("statements")
                if isinstance(stmts, list) and stmts and rec.get("statement") not in stmts:
                    continue
                periods = target.get("periods")
                if (
                    isinstance(periods, list)
                    and periods
                    and rec.get("report_period") not in periods
                ):
                    continue

            if table_name == "fund_records":
                rec_type = target.get("record_type")
                if rec_type and rec.get("record_type") != rec_type:
                    continue

            if table_name == "macro_series":
                ext_ds = str(target.get("ext_dataset") or "").strip()
                if ext_ds:
                    uid = str(rec.get("upstream_id") or "")
                    if uid != f"{src}:{ext_ds}" and not uid.endswith(f":{ext_ds}"):
                        continue

            if table_name == "adjustment_factors":
                dates = target.get("dates")
                if isinstance(dates, list) and dates and rec.get("trade_date") not in dates:
                    continue

            if table_name == "market_snapshots":
                assets = target.get("assets")
                if (
                    isinstance(assets, list)
                    and assets
                    and rec.get("item_key") not in set(map(str, assets))
                ):
                    continue
                idx_id = target.get("index")
                if idx_id and rec.get("item_key") != str(idx_id):
                    payload = _units_dict(rec.get("payload_json"))
                    if payload.get("index_id") != idx_id and payload.get("code") != idx_id:
                        continue
                kw = target.get("keyword")
                if kw:
                    needle = str(kw).strip().casefold()
                    haystack = f"{rec.get('item_key', '')} {rec.get('payload_json', '')}".casefold()
                    if needle not in haystack:
                        continue

            if table_name == "text_items":
                kw = target.get("keyword")
                if kw:
                    needle = str(kw).strip().casefold()
                    haystack = " ".join(
                        str(rec.get(k) or "") for k in ("title", "summary", "body_text", "symbol")
                    ).casefold()
                    if needle not in haystack:
                        continue
                doc_type = target.get("document_type")
                if doc_type and rec.get("category") != doc_type:
                    continue

            out.append(rec)
        return out

    def _ranked_source_candidates(
        self,
        records: list[dict[str, Any]],
        exact_source: str | None,
        preferred_source: str | None = None,
    ) -> list[tuple[str, list[dict[str, Any]]]]:
        if not records:
            return []
        if exact_source is not None:
            matched = [r for r in records if r.get("source") == exact_source]
            return [(exact_source, matched)] if matched else []

        by_source: dict[str, list[dict[str, Any]]] = {}
        for rec in records:
            src = str(rec.get("source") or "")
            if src:
                by_source.setdefault(src, []).append(rec)
        if not by_source:
            return []

        ranked_sources = sorted(
            by_source.keys(),
            key=lambda s: (
                0 if preferred_source is not None and s == preferred_source else 1,
                _source_rank(s)[0],
                -len(by_source[s]),
                s,
            ),
        )
        return [(src, by_source[src]) for src in ranked_sources]

    def _check_coverage_and_freshness(
        self,
        query: BusinessQuery,
        target: dict[str, Any],
        chosen_source: str,
        chosen_records: Sequence[dict[str, Any]],
        expected_dates: Sequence[date | str] | None,
    ) -> bool:
        table_name = target["table_name"]
        dataset_id = target["dataset_id"]
        start_d = target.get("start_date")
        end_d = target.get("end_date")
        start_str = normalize_date_str(start_d) if start_d else None
        end_str = normalize_date_str(end_d) if end_d else None
        scope_key = target.get("symbol")

        date_col_map = {
            "bars_daily": "trade_date",
            "bars_minute": "trade_date",
            "trading_calendar": "trade_date",
            "fund_records": "business_date",
            "macro_series": "business_date",
            "financial_records": "business_date",
            "market_snapshots": "business_date",
            "text_items": "business_date",
            "adjustment_factors": "trade_date",
        }
        d_col = date_col_map.get(table_name, "business_date")
        present_dates = {str(r.get(d_col)) for r in chosen_records if r.get(d_col)}

        exp_list: list[str] | None = None
        if expected_dates is not None and len(expected_dates) > 0:
            exp_list = sorted({normalize_date_str(d) for d in expected_dates})
        elif (
            query.quality == "strict"
            and start_str is not None
            and end_str is not None
            and table_name in {"bars_daily", "bars_minute", "trading_calendar"}
        ):
            if table_name == "trading_calendar":
                exp_list = _all_dates(start_str, end_str)
            else:
                cal = self._calendar_dates_from_store(start_str, end_str)
                if cal is not None and cal[0]:
                    exp_list = cal[0]
                else:
                    exp_list = _weekday_dates(start_str, end_str)

        if query.quality == "strict":
            if self._has_open_gaps(
                dataset_id,
                scope_key,
                chosen_source,
                start_str,
                end_str,
                set(exp_list) if exp_list is not None else None,
            ):
                return False
            if exp_list is not None and not set(exp_list).issubset(present_dates):
                return False

        # Freshness TTL check when as_of is None
        if query.as_of is None:
            now_utc = _utc_now(self.clock)
            today_sh = now_utc.astimezone(_SHANGHAI_TZ).date().isoformat()
            is_current_or_unbounded = (
                end_str is None
                or end_str >= today_sh
                or query.capability in {"market_snapshot", "index_data", "search_assets"}
            )
            if is_current_or_unbounded:
                ingested_times = [
                    dt
                    for r in chosen_records
                    if r.get("ingested_at")
                    and (dt := parse_utc_datetime(str(r["ingested_at"]))) is not None
                ]
                if not ingested_times:
                    return False
                newest = max(ingested_times)
                age_seconds = (now_utc - newest).total_seconds()
                if age_seconds < 0:
                    age_seconds = 0.0
                if query.quality == "strict":
                    ttl = (
                        self.news_ttl_seconds
                        if (table_name == "text_items" or query.capability == "search_news")
                        else self.market_ttl_seconds
                    )
                    if age_seconds > ttl:
                        return False
                else:
                    if age_seconds > self.allow_stale_ttl_seconds:
                        return False

        return True

    def _build_provider_result(
        self,
        query: BusinessQuery,
        target: dict[str, Any],
        chosen_source: str,
        chosen_records: list[dict[str, Any]],
    ) -> providers.Result:
        table_name = target["table_name"]
        dataset_id = target["dataset_id"]
        rows: list[dict[str, Any]] = []
        fields: dict[str, dict[str, str | None]] = {}
        schema_version: str | None = None

        if table_name == "bars_daily":
            for r in chosen_records:
                extra = _units_dict(r.get("extra_json"))
                row = {
                    "asset": r["symbol"],
                    "date": r["trade_date"],
                    "open": r.get("open"),
                    "high": r.get("high"),
                    "low": r.get("low"),
                    "close": r.get("close"),
                    "volume": r.get("volume"),
                    "turnover": r.get("amount"),
                    "turnover_rate_pct": r.get("turnover_rate_pct"),
                    "adjustment": r.get("adjustment"),
                    **extra,
                }
                rows.append(row)
            if query.required_semantics == RAW_STOCK_SEMANTICS or _is_verified_cny_stock_record(
                chosen_records[0]
            ):
                fields = dict(_CNY_STOCK_FIELDS)
            else:
                units = _units_dict(chosen_records[0].get("units_json"))
                fields = {
                    k: {"unit": str(v), "currency": "CNY" if v == "CNY" else None}
                    for k, v in units.items()
                }
            status = "complete"
            as_of_val = max((r["date"] for r in rows), default=None)

        elif table_name == "bars_minute":
            for r in chosen_records:
                rows.append(
                    {
                        "asset": r["symbol"],
                        "bar_ts": r["bar_ts"],
                        "date": r["trade_date"],
                        "cycle": r["cycle"],
                        "open": r.get("open"),
                        "high": r.get("high"),
                        "low": r.get("low"),
                        "close": r.get("close"),
                        "volume": r.get("volume"),
                        "amount": r.get("amount"),
                        "vwap": r.get("vwap"),
                        "adjustment": r.get("adjustment"),
                    }
                )
            fields = {
                "open": {"unit": "currency_per_share", "currency": "CNY"},
                "close": {"unit": "currency_per_share", "currency": "CNY"},
                "volume": {"unit": "provider_defined", "currency": None},
            }
            status = "complete"
            as_of_val = max((r["bar_ts"] for r in rows), default=None)

        elif table_name == "trading_calendar":
            for r in chosen_records:
                rows.append(
                    {
                        "market": r["market"],
                        "date": r["trade_date"],
                        "is_trading_day": bool(int(r.get("is_trading_day", 0))),
                    }
                )
            fields = {"is_trading_day": {"unit": "boolean", "currency": None}}
            status = "complete"
            as_of_val = max((r["date"] for r in rows), default=None)

        elif table_name == "adjustment_factors":
            for r in chosen_records:
                extra = _units_dict(r.get("extra_json"))
                rows.append(
                    {
                        "asset": r["symbol"],
                        "date": r["trade_date"],
                        "factor": r["factor"],
                        "factor_contract": r.get("factor_contract"),
                        "listing_date": r.get("listing_date"),
                        **extra,
                    }
                )
            fields = {"factor": {"unit": "ratio", "currency": None}}
            status = "complete"
            as_of_val = max((r["date"] for r in rows), default=None)

        elif table_name == "financial_records":
            grouped: dict[tuple[str, str], dict[str, Any]] = {}
            for r in chosen_records:
                gk = (str(r["report_period"]), str(r["statement"]))
                entry = grouped.setdefault(
                    gk,
                    {
                        "asset": r["symbol"],
                        "report_period": r["report_period"],
                        "statement": r["statement"],
                        "pub_date": r.get("pub_date"),
                    },
                )
                entry[str(r["metric"])] = (
                    r["value_num"] if r.get("value_num") is not None else r.get("value_text")
                )
            rows = list(grouped.values())
            if chosen_source == "baostock":
                stmt = chosen_records[0].get("statement")
                schema_version = (
                    CASH_FLOW_SCHEMA if stmt == "cash_flow" else BAOSTOCK_FINANCIAL_SCHEMA
                )
            elif chosen_source == "akshare":
                stmt = chosen_records[0].get("statement")
                if stmt == "income_statement":
                    schema_version = SINA_FINANCIAL_SCHEMA
                elif stmt == "fund_flow":
                    schema_version = FUND_FLOW_SCHEMA
            status = "complete"
            as_of_val = max((r["report_period"] for r in rows), default=None)

        elif table_name == "fund_records":
            limit_val = int(target.get("limit") or 100)
            for r in chosen_records[-limit_val:]:
                payload = _units_dict(r.get("payload_json"))
                if payload:
                    rows.append(payload)
                else:
                    rows.append(
                        {
                            "fund_code": r["fund_code"],
                            "record_type": r["record_type"],
                            "date": r["business_date"],
                        }
                    )
            fields = {
                "unit_nav": {"unit": "currency/share", "currency": "CNY"},
                "cumulative_nav": {"unit": "currency/share", "currency": "CNY"},
            }
            status = (
                "complete" if (target.get("start_date") and target.get("end_date")) else "snapshot"
            )
            as_of_val = max((str(r.get("date") or "") for r in rows), default=None) or None

        elif table_name == "macro_series":
            for r in chosen_records:
                payload = _units_dict(r.get("payload_json"))
                val = r["value_num"] if r.get("value_num") is not None else r.get("value_text")
                row = dict(payload) if payload else {}
                row.setdefault("series", r["series_key"])
                row.setdefault("date", r["business_date"])
                row.setdefault("report_period", r["reference_period"])
                row.setdefault("release_id", r["release_version"])
                if "value" not in row and val is not None:
                    row["value"] = val
                if r.get("available_at"):
                    row.setdefault("published_at", r["available_at"])
                rows.append(row)
            if chosen_source == "bea_archive":
                schema_version = BEA_ARCHIVE_SCHEMA
            elif chosen_source == "akshare":
                schema_version = CHINA_MACRO_SCHEMA
            elif chosen_source == "ext_spdr":
                schema_version = SPDR_NUMERIC_CONTRACT
            elif chosen_source == "ext_wgc" and target.get("ext_dataset") in WGC_DATASETS:
                schema_version = WGC_NUMERIC_CONTRACT
            elif chosen_source == "ext_kapsarc" and target.get("ext_dataset") == "production":
                schema_version = KAPSARC_NUMERIC_CONTRACT
            elif (chosen_source, target.get("ext_dataset")) in OFFICIAL_NUMERIC:
                schema_version = official_numeric_contract(chosen_source, target.get("ext_dataset"))
            elif (chosen_source, target.get("ext_dataset")) in EXTERNAL_ENVELOPES:
                schema_version = EXTERNAL_ENVELOPE_CONTRACT
            units = _units_dict(chosen_records[0].get("units_json"))
            fields = {
                "value": {"unit": str(units.get("value") or "provider_native"), "currency": None}
            }
            status = "snapshot"
            as_of_val = max(
                (str(r.get("published_at") or r.get("date") or "") for r in rows), default=None
            )

        elif table_name == "market_snapshots":
            for r in chosen_records:
                payload = _units_dict(r.get("payload_json"))
                row = dict(payload) if payload else {}
                row.setdefault("item_key", r["item_key"])
                row.setdefault("date", r["business_date"])
                rows.append(row)
            status = "snapshot"
            as_of_val = max((str(r.get("date") or "") for r in rows), default=None) or None

        elif table_name == "text_items":
            limit_val = int(target.get("limit") or 50)
            sorted_recs = sorted(
                chosen_records,
                key=lambda r: str(r.get("published_at") or r.get("business_date") or ""),
                reverse=True,
            )[:limit_val]
            for r in sorted_recs:
                rows.append(
                    {
                        "id": r["item_id"],
                        "category": r.get("category"),
                        "symbol": r.get("symbol"),
                        "title": r.get("title"),
                        "publisher": r.get("publisher"),
                        "content": r.get("body_text") or r.get("summary") or r.get("title"),
                        "summary": r.get("summary"),
                        "published_at": r.get("published_at"),
                        "date": r.get("business_date"),
                        "source_url": r.get("url") or "",
                    }
                )
            fields = {
                "title": {"unit": "text", "currency": None},
                "content": {"unit": "text", "currency": None},
            }
            status = "snapshot"
            as_of_val = max(
                (str(r.get("published_at") or r.get("date") or "") for r in rows), default=None
            )
        else:
            status = "snapshot"
            as_of_val = None

        if query.as_of is not None:
            as_of_val = query.as_of.astimezone(UTC).isoformat()

        raw_bytes_list = self._read_raw_originals(chosen_records, rows)
        all_pit_verified = all(
            int(r.get("historical_pit_verified", 0)) == 1 and r.get("available_at") is not None
            for r in chosen_records
        )
        metadata: dict[str, Any] = {
            "local_store_hit": True,
            "local_store_dataset_id": dataset_id,
            "availability_basis": str(chosen_records[0].get("basis") or "first_observed"),
            "historical_point_in_time": all_pit_verified,
            "quality_accepted": True,
        }
        if schema_version is not None:
            metadata["schema_version"] = schema_version

        return providers.Result(
            rows=rows,
            raw=raw_bytes_list,
            source_url=f"local-store://{dataset_id}/{chosen_source}",
            status=status,
            pages_fetched=1,
            provider_total=len(rows),
            pagination_complete=True,
            fields=fields,
            as_of=as_of_val,
            raw_bytes=sum(len(b) for b in raw_bytes_list),
            provider_id=chosen_source,
            metadata=metadata,
        )

    # ------------------------------------------------------------------
    # Option-A Unified Research Lake Read-Through (pure stdlib sqlite3 RO)
    # ------------------------------------------------------------------

    def _lake_db_path(self) -> Path | None:
        if not self.enabled or self.lake_root is None:
            return None
        db_path = self.lake_root / "lake" / "research.sqlite3"
        try:
            verify_workdisk_root(
                self.lake_root,
                require_workdisk=self.require_workdisk,
                use_cache=True,
            )
            if db_path.is_symlink() or not db_path.is_file():
                return None
            return db_path
        except (LocalStoreError, OSError) as exc:
            log.debug("unified_lake_unavailable", error=str(exc))
            return None

    @staticmethod
    def _apply_lake_ro_pragmas(conn: sqlite3.Connection) -> None:
        """Tune read-only SQLite connection for multi-GB WAL reads."""
        try:
            cache_kb = max(2000, int(os.environ.get("RWB_SQLITE_RO_CACHE_KB", "131072")))
        except ValueError:
            cache_kb = 131072
        try:
            mmap_bytes = max(
                0,
                int(os.environ.get("RWB_SQLITE_RO_MMAP_BYTES", str(2 * 1024**3))),
            )
        except ValueError:
            mmap_bytes = 2 * 1024**3

        for stmt in (
            "PRAGMA query_only=ON",
            f"PRAGMA cache_size=-{cache_kb}",
            f"PRAGMA mmap_size={mmap_bytes}",
            "PRAGMA temp_store=MEMORY",
            "PRAGMA busy_timeout=5000",
        ):
            try:
                conn.execute(stmt)
            except sqlite3.Error:
                continue

    def _open_lake_ro(self) -> sqlite3.Connection | None:
        db_path = self._lake_db_path()
        if db_path is None:
            return None
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
            self._apply_lake_ro_pragmas(conn)
            conn.row_factory = sqlite3.Row
            has_v2 = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bars_daily_raw'"
            ).fetchone()
            if has_v2 is None:
                conn.close()
                return None
            return conn
        except sqlite3.Error as exc:
            log.debug("unified_lake_open_failed", error=str(exc))
            return None

    def _invalidate_lake_ro(self) -> None:
        """Drop and close the calling thread's cached unified-lake RO connection."""
        cached_conn: sqlite3.Connection | None = getattr(self._lake_tls, "conn", None)
        self._lake_tls.conn = None
        self._lake_tls.file_key = None
        self._lake_tls.non_v2_sig = None
        if cached_conn is not None:
            with self._lake_conns_lock:
                self._lake_conns.discard(cached_conn)
            try:
                cached_conn.close()
            except sqlite3.Error:
                pass

    def _get_lake_ro(self) -> sqlite3.Connection | None:
        """Borrow a thread-local cached RO connection to the unified lake (auto-heals on inode change)."""
        db_path = self._lake_db_path()
        if db_path is None:
            self._invalidate_lake_ro()
            return None
        try:
            st = db_path.stat()
        except OSError:
            self._invalidate_lake_ro()
            return None

        file_key = (str(db_path), st.st_dev, st.st_ino)
        cached_conn: sqlite3.Connection | None = getattr(self._lake_tls, "conn", None)
        if cached_conn is not None and getattr(self._lake_tls, "file_key", None) == file_key:
            return cached_conn

        non_v2_sig = (file_key, st.st_mtime_ns, st.st_size)
        if cached_conn is None and getattr(self._lake_tls, "non_v2_sig", None) == non_v2_sig:
            return None

        self._invalidate_lake_ro()
        try:
            conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
            self._apply_lake_ro_pragmas(conn)
            conn.row_factory = sqlite3.Row
            has_v2 = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type='table' AND name='bars_daily_raw'"
            ).fetchone()
            if has_v2 is None:
                conn.close()
                self._lake_tls.non_v2_sig = non_v2_sig
                return None
            self._lake_tls.conn = conn
            self._lake_tls.file_key = file_key
            self._lake_tls.non_v2_sig = None
            with self._lake_conns_lock:
                self._lake_conns.add(conn)
            return conn
        except sqlite3.Error as exc:
            log.debug("unified_lake_open_failed", error=str(exc))
            return None

    def close(self) -> None:
        """Close all cached thread-local unified-lake read-only connections."""
        with self._lake_conns_lock:
            conns = list(self._lake_conns)
            self._lake_conns.clear()
        self._lake_tls.conn = None
        self._lake_tls.file_key = None
        self._lake_tls.non_v2_sig = None
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error:
                pass

    def __del__(self) -> None:
        try:
            self.close()
        except Exception as exc:  # noqa: BLE001 - interpreter shutdown safety
            log.debug("local_data_reader_del_cleanup_ignored", error=str(exc))

    @staticmethod
    def _lake_has_market_calendar(conn: sqlite3.Connection, market: str) -> bool:
        try:
            row = conn.execute(
                "SELECT 1 FROM trading_calendar WHERE market = ? AND is_trading_day = 1 LIMIT 1",
                (market,),
            ).fetchone()
            return row is not None
        except sqlite3.Error:
            return False

    @staticmethod
    def _lake_calendar_dates(
        conn: sqlite3.Connection,
        start_str: str,
        end_str: str,
        *,
        market: str = "CN",
    ) -> list[str]:
        rows = conn.execute(
            """
            SELECT trade_date FROM trading_calendar
            WHERE market = ? AND is_trading_day = 1 AND trade_date >= ? AND trade_date <= ?
            ORDER BY trade_date ASC
            """,
            (market, start_str, end_str),
        ).fetchall()
        dates = [str(r["trade_date"]) for r in rows]
        max_row = conn.execute(
            "SELECT MAX(trade_date) AS mx FROM trading_calendar WHERE market = ? AND is_trading_day = 1",
            (market,),
        ).fetchone()
        max_cal = str(max_row["mx"]) if (max_row and max_row["mx"]) else None
        if not dates and max_cal is None:
            return _weekday_dates(start_str, end_str)
        # If query extends beyond the calendar watermark (e.g. today), append weekdays after max_cal
        if max_cal is not None and end_str > max_cal:
            tail_start_d = max(
                date.fromisoformat(start_str), date.fromisoformat(max_cal) + timedelta(days=1)
            )
            if tail_start_d <= date.fromisoformat(end_str):
                dates.extend(_weekday_dates(tail_start_d.isoformat(), end_str))
        return sorted(set(dates))

    def _lake_plan_bars_daily(
        self,
        conn: sqlite3.Connection,
        query: BusinessQuery,
        *,
        exact_source: str | None,
        allowed_sources: set[str] | None,
        expected_dates: Sequence[date | str] | None,
    ) -> LocalReadThroughPlan | None:
        params = query.parameters
        freq = str(params.get("frequency", "daily")).lower()
        if freq not in {"daily", "day", "1d"}:
            return None
        asset_type = str(params.get("asset_type", "stock")).lower()
        adj = str(params.get("adjustment", "none")).lower()
        if adj not in {"none", "qfq", "hfq"}:
            return None
        asset = str(params.get("asset", "")).strip().upper()
        if not asset:
            return None
        if "." not in asset and len(asset) == 6 and asset.isdigit():
            if asset.startswith(("60", "68", "90", "51", "56", "58")):
                asset = f"{asset}.SH"
            elif asset.startswith(("00", "30", "20", "15", "16", "39")):
                asset = f"{asset}.SZ"
            elif asset.startswith(("92", "8", "4")):
                asset = f"{asset}.BJ"

        start_d = normalize_date_str(params.get("start_date")) if params.get("start_date") else None
        end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None
        as_of_dt = parse_utc_datetime(query.as_of)
        as_of_day = as_of_dt.astimezone(_SHANGHAI_TZ).date().isoformat() if as_of_dt else None

        # Asset type mapping in bars_daily_raw (unary + forces SQLite to use PRIMARY KEY (symbol, trade_date))
        market_code = "CN"
        currency_code = "CNY"
        is_commodity = False
        query_symbols: list[str] = [asset]
        out_asset_symbol = asset
        commodity_match = _resolve_global_commodity_lake_candidates(asset)
        if asset_type == "commodity" or commodity_match is not None:
            type_clause = "+asset_type = 'commodity'"
            market_code = "US"
            currency_code = "USD"
            is_commodity = True
            if commodity_match is not None:
                out_asset_symbol, cand_tuple = commodity_match
                query_symbols = list(cand_tuple)
        elif asset_type == "hk_stock" or (asset_type == "stock" and asset.endswith(".HK")):
            type_clause = "+asset_type = 'hk_stock'"
            market_code = "HK"
            currency_code = "HKD"
        elif asset_type == "us_stock" or (asset_type == "stock" and asset.endswith(".US")):
            type_clause = "+asset_type = 'us_stock'"
            market_code = "US"
            currency_code = "USD"
        elif asset_type == "stock":
            type_clause = "+asset_type = 'stock'"
        elif asset_type == "etf":
            type_clause = "+asset_type = 'etf'"
        elif asset_type == "index":
            type_clause = "+asset_type IN ('benchmark', 'sw1', 'global_index', 'index')"
            # Price-index .SH <-> .CSI equivalence in lake (never cross-match H/N total-return).
            if re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.SH", asset):
                query_symbols = [asset, f"{asset[:6]}.CSI"]
            elif re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.CSI", asset):
                query_symbols = [asset, f"{asset[:6]}.SH"]
        else:
            return None

        if len(query_symbols) == 1:
            clauses = ["symbol = ?", type_clause]
            sql_params: list[Any] = [query_symbols[0]]
        else:
            placeholders = ",".join("?" for _ in query_symbols)
            clauses = [f"symbol IN ({placeholders})", type_clause]
            sql_params = list(query_symbols)
        if start_d is not None:
            clauses.append("trade_date >= ?")
            sql_params.append(start_d)
        if end_d is not None:
            clauses.append("trade_date <= ?")
            sql_params.append(end_d)
        if as_of_day is not None:
            clauses.append("available_at <= ?")
            sql_params.append(as_of_day)

        raw_rows = conn.execute(
            f"""
            SELECT symbol, trade_date, asset_type, open, high, low, close, preclose,
                   volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                   is_st, available_at, pit_basis, source
            FROM bars_daily_raw
            WHERE {' AND '.join(clauses)}
            ORDER BY trade_date ASC
            """,
            sql_params,
        ).fetchall()
        if not raw_rows:
            return None
        matched_lake_symbol = str(raw_rows[0]["symbol"])

        row_sources = {_map_lake_source(r["source"]) for r in raw_rows}
        if "" in row_sources:
            return None
        if exact_source is not None and row_sources != {exact_source}:
            return None
        if allowed_sources is not None and not row_sources.issubset(allowed_sources):
            return None
        mapped_source = (
            exact_source
            if exact_source is not None
            else _map_lake_source(str(raw_rows[-1]["source"]))
        )
        if query.required_semantics == RAW_STOCK_SEMANTICS:
            if (
                asset_type != "stock"
                or currency_code != "CNY"
                or is_commodity
                or adj != "none"
                or not row_sources.issubset(_CN_STOCK_VERIFIED_SOURCES)
            ):
                return None
            try:
                cn_stock_identity(asset)
            except ProviderError:
                return None

        bars_dicts = [dict(r) for r in raw_rows]
        if adj in {"qfq", "hfq"}:
            fac_clauses = ["symbol = ?"]
            fac_params: list[Any] = [matched_lake_symbol]
            if as_of_day is not None:
                fac_clauses.append("available_at <= ?")
                fac_params.append(as_of_day)
            fac_rows = conn.execute(
                f"""
                SELECT trade_date, adj_factor, cum_factor, source
                FROM adjustment_factors
                WHERE {' AND '.join(fac_clauses)}
                ORDER BY trade_date ASC
                """,
                fac_params,
            ).fetchall()
            factors = [
                (str(r["trade_date"]), float(r["adj_factor"]), float(r["cum_factor"]))
                for r in fac_rows
            ]
            used_indices: set[int] = set()
            bars_dicts = _lake_dynamic_adjust_rows(
                bars_dicts, factors, adjust=adj, as_of=as_of_day, used_indices=used_indices
            )
            row_sources.update(_map_lake_source(fac_rows[i]["source"]) for i in used_indices)
            if "" in row_sources or (exact_source is not None and row_sources != {exact_source}):
                return None
            if allowed_sources is not None and not row_sources.issubset(allowed_sources):
                return None
            if not bars_dicts:
                return None
        else:
            for b in bars_dicts:
                b["adjustment"] = "none"

        # Determine expected dates & open gaps using trading_calendar
        present_dates = {str(b["trade_date"]) for b in bars_dicts}
        list_date = _lake_asset_list_date(conn, matched_lake_symbol)
        if _lake_window_has_coverage_gap(
            present_dates,
            start_d=start_d,
            end_d=end_d,
            list_date=list_date,
            as_of=query.as_of,
            min_unbounded_rows=5,
        ):
            return None

        now_utc = _utc_now(self.clock)
        today_sh = now_utc.astimezone(_SHANGHAI_TZ).date().isoformat()

        exp_dates: list[str] = []
        if expected_dates is not None and len(expected_dates) > 0:
            exp_dates = sorted({normalize_date_str(d) for d in expected_dates})
        elif start_d is not None and end_d is not None:
            if self._lake_has_market_calendar(conn, market_code):
                exp_dates = self._lake_calendar_dates(conn, start_d, end_d, market=market_code)
                # Only trim days strictly before a verified official listing date (never MIN(trade_date))
                if list_date is not None:
                    exp_dates = [d for d in exp_dates if d >= list_date]
                # If the lake has a leading gap and covers less than half the requested range, miss cleanly
                # to upstream instead of stitching a tiny local tail onto a large upstream backfill.
                if (
                    exp_dates
                    and min(present_dates) > exp_dates[0]
                    and len(present_dates) * 2 < len(exp_dates)
                ):
                    return None
            else:
                # Markets without a verified trading_calendar in the lake (e.g. HK/US):
                # avoid treating public holidays as missing gaps; leading/trailing coverage is
                # already verified by `_lake_window_has_coverage_gap`, so guard only against sparse history.
                weekdays = _weekday_dates(start_d, end_d)
                if list_date is not None:
                    weekdays = [d for d in weekdays if d >= list_date]
                if len(weekdays) >= 10 and len(present_dates) * 2 < len(weekdays):
                    return None
        elif (
            end_d is None
            and query.as_of is None
            and date.fromisoformat(today_sh).weekday() < 5
            and today_sh not in present_dates
        ):
            # Unbounded latest query: if today is a weekday and not present in lake, treat today as missing tail
            exp_dates = sorted(present_dates | {today_sh})

        # Open gaps explicitly tracked in sync_gaps
        open_gap_dates: set[str] = set()
        gap_clauses = ["symbol = ?", "state = 'open'", "dataset_key = 'bars_daily_raw'"]
        gap_params: list[Any] = [matched_lake_symbol]
        if start_d is not None:
            gap_clauses.append("missing_date >= ?")
            gap_params.append(start_d)
        if end_d is not None:
            gap_clauses.append("missing_date <= ?")
            gap_params.append(end_d)
        try:
            for gr in conn.execute(
                f"SELECT missing_date FROM sync_gaps WHERE {' AND '.join(gap_clauses)}",
                gap_params,
            ).fetchall():
                open_gap_dates.add(str(gr["missing_date"]))
        except sqlite3.Error:
            pass

        missing_set = set(open_gap_dates)
        if exp_dates:
            missing_set |= set(exp_dates) - present_dates
        # Current-day freshness: if query covers today (weekday) and today is not yet in lake, fetch today upstream
        if (
            query.as_of is None
            and end_d is not None
            and end_d >= today_sh
            and date.fromisoformat(today_sh).weekday() < 5
            and today_sh not in present_dates
        ):
            missing_set.add(today_sh)

        missing_sorted = sorted(missing_set)

        out_rows = [
            {
                "asset": out_asset_symbol if is_commodity else b["symbol"],
                "date": b["trade_date"],
                "open": b.get("open"),
                "high": b.get("high"),
                "low": b.get("low"),
                "close": b.get("close"),
                "volume": b.get("volume"),
                "turnover": b.get("amount"),
                "turnover_rate_pct": b.get("turnover_rate_pct"),
                "pct_chg": b.get("pct_chg"),
                "pe_ttm": b.get("pe_ttm"),
                "pb_mrq": b.get("pb_mrq"),
                "ps_ttm": b.get("ps_ttm"),
                "adjustment": b.get("adjustment", adj),
            }
            for b in bars_dicts
        ]
        raw_bytes = [canonical_json_bytes(out_rows)]
        if is_commodity:
            fields: dict[str, dict[str, str | None]] = {
                "open": {"unit": "currency", "currency": currency_code},
                "high": {"unit": "currency", "currency": currency_code},
                "low": {"unit": "currency", "currency": currency_code},
                "close": {"unit": "currency", "currency": currency_code},
                "volume": {"unit": "contract", "currency": None},
                "turnover": {"unit": "currency", "currency": currency_code},
            }
        elif asset_type == "stock" and currency_code == "CNY":
            fields = dict(_CNY_STOCK_FIELDS)
        else:
            fields = {
                "open": {"unit": "currency_per_share", "currency": currency_code},
                "high": {"unit": "currency_per_share", "currency": currency_code},
                "low": {"unit": "currency_per_share", "currency": currency_code},
                "close": {"unit": "currency_per_share", "currency": currency_code},
                "volume": {"unit": "share", "currency": None},
                "turnover": {"unit": "currency", "currency": currency_code},
            }
        as_of_val = (
            query.as_of.astimezone(UTC).isoformat()
            if query.as_of is not None
            else max((r["date"] for r in out_rows), default=None)
        )
        local_result = providers.Result(
            rows=out_rows,
            raw=raw_bytes,
            source_url=f"unified-lake://bars_daily_raw/{mapped_source}",
            status="complete" if not missing_sorted else "partial",
            pages_fetched=1,
            provider_total=len(out_rows),
            pagination_complete=not missing_sorted,
            fields=fields,
            as_of=as_of_val,
            raw_bytes=sum(len(b) for b in raw_bytes),
            provider_id=mapped_source,
            metadata={
                "local_store_hit": True,
                "unified_lake_hit": True,
                "local_store_sources": sorted(row_sources),
                "local_store_dataset_id": f"unified_lake.bars_daily_raw.{adj}",
                "availability_basis": str(raw_rows[0]["pit_basis"] or "vendor_native"),
                "historical_point_in_time": True,
                "quality_accepted": not missing_sorted,
            },
        )

        if not missing_sorted:
            return LocalReadThroughPlan(
                status="complete",
                local_result=local_result,
                expected_dates=tuple(exp_dates),
                source=mapped_source,
            )

        # Partial hit: only allow gap-only upstream patching when local has real coverage & bounded ranges
        if query.as_of is not None:
            # Strict historical as_of with missing dates cannot be patched from live upstream
            return None
        gap_ranges = _group_contiguous_date_ranges(missing_sorted)
        if not gap_ranges or len(gap_ranges) > 8:
            return None
        return LocalReadThroughPlan(
            status="partial_gaps",
            local_result=local_result,
            missing_ranges=gap_ranges,
            missing_dates=tuple(missing_sorted),
            expected_dates=tuple(exp_dates),
            source=mapped_source,
        )

    def _lake_plan_non_bar_query(
        self,
        conn: sqlite3.Connection,
        query: BusinessQuery,
        *,
        exact_source: str | None,
        allowed_sources: set[str] | None,
    ) -> LocalReadThroughPlan | None:
        cap = query.capability
        params = query.parameters
        as_of_dt = parse_utc_datetime(query.as_of)
        as_of_day = as_of_dt.astimezone(_SHANGHAI_TZ).date().isoformat() if as_of_dt else None

        if cap == "trading_calendar":
            market = str(params.get("market", "CN")).strip().upper() or "CN"
            start_d = (
                normalize_date_str(params.get("start_date")) if params.get("start_date") else None
            )
            end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None
            clauses = ["market = ?"]
            sql_params: list[Any] = [market]
            if start_d:
                clauses.append("trade_date >= ?")
                sql_params.append(start_d)
            if end_d:
                clauses.append("trade_date <= ?")
                sql_params.append(end_d)
            rows_db = conn.execute(
                f"SELECT market, trade_date, is_trading_day, source FROM trading_calendar WHERE {' AND '.join(clauses)} ORDER BY trade_date ASC",
                sql_params,
            ).fetchall()
            if not rows_db:
                return None
            # This result carries one authorization fingerprint. Never relabel a calendar.
            if any(not str(row["source"] or "").strip() for row in rows_db):
                return None
            sources = {_map_lake_source(row["source"]) for row in rows_db}
            if len(sources) != 1 or "" in sources:
                return None
            mapped_source = sources.pop()
            if exact_source is not None and mapped_source != exact_source:
                return None
            if allowed_sources is not None and mapped_source not in allowed_sources:
                return None
            out_rows = [
                {
                    "market": str(r["market"]),
                    "date": str(r["trade_date"]),
                    "is_trading_day": bool(int(r["is_trading_day"])),
                }
                for r in rows_db
            ]
            raw_bytes = [canonical_json_bytes(out_rows)]
            res = providers.Result(
                rows=out_rows,
                raw=raw_bytes,
                source_url=f"unified-lake://trading_calendar/{mapped_source}",
                status="complete",
                pages_fetched=1,
                provider_total=len(out_rows),
                pagination_complete=True,
                fields={"is_trading_day": {"unit": "boolean", "currency": None}},
                as_of=max((str(r["trade_date"]) for r in rows_db), default=None),
                raw_bytes=sum(len(b) for b in raw_bytes),
                provider_id=mapped_source,
                metadata={
                    "local_store_hit": True,
                    "unified_lake_hit": True,
                    "local_store_sources": [mapped_source],
                    "local_store_dataset_id": "unified_lake.trading_calendar",
                    "availability_basis": "official_release",
                    "historical_point_in_time": True,
                    "quality_accepted": True,
                },
            )
            return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)

        if cap == "financials":
            asset = str(params.get("asset", "")).strip().upper()
            if not asset:
                return None

            raw_stmts = params.get("statements")
            req_stmts: set[str] = set()
            if isinstance(raw_stmts, str) and raw_stmts.strip():
                req_stmts.add(raw_stmts.strip())
            elif isinstance(raw_stmts, (list, tuple, set)):
                req_stmts = {str(s).strip() for s in raw_stmts if str(s).strip()}
            ds_param = str(params.get("dataset") or "").strip()
            if ds_param:
                req_stmts.add(ds_param)

            raw_periods = params.get("periods")
            req_periods: set[str] = set()
            period_limit: int | None = None
            if isinstance(raw_periods, int) and not isinstance(raw_periods, bool):
                if raw_periods > 0:
                    period_limit = raw_periods
            elif isinstance(raw_periods, str) and raw_periods.strip():
                req_periods.add(normalize_date_str(raw_periods.strip()))
            elif isinstance(raw_periods, (list, tuple, set)):
                req_periods = {
                    normalize_date_str(str(p).strip()) for p in raw_periods if str(p).strip()
                }

            req_schema = str(params.get("schema_version") or "").strip() or None

            # CN A-share `indicators` / `metrics` read-through from WorkDisk `financial_records_pit`
            # (`eastmoney_pit_cpd` rows carry ROE, gross/net margin, revenue, net profit, YoY, BPS, OCF/share).
            if (
                req_stmts in ({"indicators"}, {"metrics"})
                and req_schema is None
                and asset.endswith((".SH", ".SZ", ".BJ"))
                and exact_source in (None, "akshare")
                and (allowed_sources is None or "akshare" in allowed_sources)
            ):
                ind_clauses = [
                    "symbol = ?",
                    "report_type = 'profit'",
                    "source = 'eastmoney_pit_cpd'",
                ]
                ind_params: list[Any] = [asset]
                if as_of_day is not None:
                    ind_clauses.append("available_at <= ?")
                    ind_clauses.append("business_date <= ?")
                    ind_params.extend([as_of_day, as_of_day])
                if req_periods:
                    ordered_p = sorted(req_periods)
                    ind_clauses.append(f"business_date IN ({','.join(['?'] * len(ordered_p))})")
                    ind_params.extend(ordered_p)

                ind_rows_db = conn.execute(
                    f"""
                    SELECT symbol, business_date, available_at, pit_basis,
                           roe_avg, net_profit, np_margin, gp_margin, eps_ttm,
                           yoy_ni, raw_json, source
                    FROM financial_records_pit
                    WHERE {' AND '.join(ind_clauses)}
                    ORDER BY business_date DESC, available_at DESC
                    """,
                    ind_params,
                ).fetchall()
                if ind_rows_db:
                    # Deduplicate by reporting period keeping latest available_at within PIT cutoff
                    dedup_rows: list[Any] = []
                    seen_dates: set[str] = set()
                    for row in ind_rows_db:
                        bdate = str(row["business_date"])
                        if bdate in seen_dates:
                            continue
                        seen_dates.add(bdate)
                        dedup_rows.append(row)
                        if period_limit is not None and len(dedup_rows) >= period_limit:
                            break
                    if not req_periods or req_periods.issubset(seen_dates):

                        def _opt_f(val: Any) -> float | None:
                            if val is None or isinstance(val, bool):
                                return None
                            try:
                                num = float(val)
                            except (TypeError, ValueError):
                                return None
                            return num if math.isfinite(num) else None

                        def _pct_or_ratio(pct_val: Any, ratio_val: Any) -> float | None:
                            pv = _opt_f(pct_val)
                            if pv is not None:
                                return round(pv, 4)
                            rv = _opt_f(ratio_val)
                            return round(rv * 100.0, 4) if rv is not None else None

                        ind_out: list[dict[str, Any]] = []
                        for r in dedup_rows:
                            rj: dict[str, Any] = {}
                            raw_txt = r["raw_json"]
                            if isinstance(raw_txt, str) and raw_txt.strip():
                                try:
                                    parsed_rj = json.loads(raw_txt)
                                    if isinstance(parsed_rj, dict):
                                        rj = parsed_rj
                                except ValueError:
                                    rj = {}
                            np_m = _opt_f(r["np_margin"])
                            ind_out.append(
                                {
                                    "asset": str(r["symbol"]),
                                    "report_period": str(r["business_date"]),
                                    "pub_date": str(r["available_at"]),
                                    "statement": "indicators",
                                    "revenue": _opt_f(rj.get("revenue")),
                                    "net_profit": (
                                        _opt_f(rj.get("parent_netprofit"))
                                        if _opt_f(rj.get("parent_netprofit")) is not None
                                        else _opt_f(r["net_profit"])
                                    ),
                                    "roe": _pct_or_ratio(rj.get("weightavg_roe_pct"), r["roe_avg"]),
                                    "gross_profit_margin": _pct_or_ratio(
                                        rj.get("gross_margin_pct"), r["gp_margin"]
                                    ),
                                    "net_profit_margin": (
                                        round(np_m * 100.0, 4) if np_m is not None else None
                                    ),
                                    "revenue_yoy": _opt_f(rj.get("yoy_rev_pct")),
                                    "net_profit_yoy": _pct_or_ratio(
                                        rj.get("yoy_ni_pct"), r["yoy_ni"]
                                    ),
                                    "eps": _opt_f(rj.get("basic_eps")),
                                    "eps_ttm": _opt_f(r["eps_ttm"]),
                                    "bps": _opt_f(rj.get("bps")),
                                    "ocf_per_share": _opt_f(rj.get("ocf_ps")),
                                    # Not stored in `eastmoney_pit_cpd`; strictly None (never fabricated)
                                    "debt_to_assets": None,
                                }
                            )
                        raw_bytes = [canonical_json_bytes(ind_out)]
                        ind_res = providers.Result(
                            rows=ind_out,
                            raw=raw_bytes,
                            source_url="unified-lake://financial_records_pit/eastmoney_pit_cpd",
                            status="complete",
                            pages_fetched=1,
                            provider_total=len(ind_out),
                            pagination_complete=True,
                            fields={},
                            as_of=max((str(r["business_date"]) for r in dedup_rows), default=None),
                            raw_bytes=sum(len(b) for b in raw_bytes),
                            provider_id="akshare",
                            metadata={
                                "local_store_hit": True,
                                "unified_lake_hit": True,
                                "local_store_sources": ["akshare"],
                                "local_store_dataset_id": "unified_lake.financial_records_pit.indicators",
                                "lake_raw_source": "eastmoney_pit_cpd",
                                "availability_basis": str(
                                    dedup_rows[0]["pit_basis"] or "official_release"
                                ),
                                "historical_point_in_time": True,
                                "quality_accepted": True,
                            },
                        )
                        return LocalReadThroughPlan(
                            status="complete", local_result=ind_res, source="akshare"
                        )

            clauses = ["symbol = ?"]
            sql_params = [asset]
            if as_of_day is not None:
                clauses.append("available_at <= ?")
                sql_params.append(as_of_day)
            if req_stmts:
                ordered_stmts = sorted(req_stmts)
                clauses.append(f"report_type IN ({','.join(['?'] * len(ordered_stmts))})")
                sql_params.extend(ordered_stmts)
            if req_periods:
                ordered_periods = sorted(req_periods)
                clauses.append(f"business_date IN ({','.join(['?'] * len(ordered_periods))})")
                sql_params.extend(ordered_periods)

            rows_db = conn.execute(
                f"""
                SELECT symbol, business_date, available_at, pit_basis, report_type,
                       roe_avg, net_profit, np_margin, gp_margin, eps_ttm,
                       yoy_ni, yoy_equity, cash_div_ps, forecast_type,
                       forecast_chg_up, forecast_chg_down, source
                FROM financial_records_pit
                WHERE {' AND '.join(clauses)}
                ORDER BY business_date ASC, available_at ASC
                """,
                sql_params,
            ).fetchall()
            if not rows_db:
                return None

            row_sources = {_map_lake_source(r["source"]) for r in rows_db}
            if "" in row_sources:
                return None
            if exact_source is not None and row_sources != {exact_source}:
                return None
            if allowed_sources is not None and not row_sources.issubset(allowed_sources):
                return None
            mapped_source = (
                exact_source
                if exact_source is not None
                else _map_lake_source(str(rows_db[-1]["source"]))
            )

            found_stmts = {str(r["report_type"]) for r in rows_db}
            found_periods = {str(r["business_date"]) for r in rows_db}
            found_pairs = {(str(r["report_type"]), str(r["business_date"])) for r in rows_db}
            if req_stmts and not req_stmts.issubset(found_stmts):
                return None
            if req_periods and not req_periods.issubset(found_periods):
                return None
            if req_stmts and req_periods:
                required_pairs = {(s, p) for s in req_stmts for p in req_periods}
                if not required_pairs.issubset(found_pairs):
                    return None

            schema_version: str | None = None
            if mapped_source == "baostock":
                if found_stmts == {"cash_flow"}:
                    schema_version = CASH_FLOW_SCHEMA
                elif found_stmts.issubset({"profit", "profitability", "growth", "dividend"}):
                    schema_version = BAOSTOCK_FINANCIAL_SCHEMA
            elif mapped_source == "akshare" and found_stmts == {"income_statement"}:
                schema_version = SINA_FINANCIAL_SCHEMA
            if req_schema is not None and schema_version != req_schema:
                return None

            out_rows = [
                {
                    "asset": str(r["symbol"]),
                    "report_period": str(r["business_date"]),
                    "pub_date": str(r["available_at"]),
                    "statement": str(r["report_type"]),
                    "roe_avg": r["roe_avg"],
                    "net_profit": r["net_profit"],
                    "np_margin": r["np_margin"],
                    "gp_margin": r["gp_margin"],
                    "eps_ttm": r["eps_ttm"],
                    "yoy_ni": r["yoy_ni"],
                    "yoy_equity": r["yoy_equity"],
                    "cash_div_ps": r["cash_div_ps"],
                }
                for r in rows_db
            ]
            raw_bytes = [canonical_json_bytes(out_rows)]
            metadata: dict[str, Any] = {
                "local_store_hit": True,
                "unified_lake_hit": True,
                "local_store_sources": sorted(row_sources),
                "local_store_dataset_id": "unified_lake.financial_records_pit",
                "availability_basis": str(rows_db[0]["pit_basis"] or "official_release"),
                "historical_point_in_time": True,
                "quality_accepted": True,
            }
            if schema_version is not None:
                metadata["schema_version"] = schema_version
            res = providers.Result(
                rows=out_rows,
                raw=raw_bytes,
                source_url=f"unified-lake://financial_records_pit/{mapped_source}",
                status="complete",
                pages_fetched=1,
                provider_total=len(out_rows),
                pagination_complete=True,
                fields={},
                as_of=max((str(r["business_date"]) for r in rows_db), default=None),
                raw_bytes=sum(len(b) for b in raw_bytes),
                provider_id=mapped_source,
                metadata=metadata,
            )
            return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)

        if (
            cap == "external_data"
            and query.source == "ext_eastmoney"
            and str(params.get("dataset") or "").strip() == "stock-financial-highlights"
            and exact_source in (None, "ext_eastmoney")
            and (allowed_sources is None or "ext_eastmoney" in allowed_sources)
        ):
            args_raw = params.get("arguments_json")
            code6 = ""
            page_num = 1
            if isinstance(args_raw, str) and args_raw.strip():
                try:
                    parsed_args = json.loads(args_raw)
                    inner = parsed_args.get("params") if isinstance(parsed_args, dict) else None
                    if isinstance(inner, dict):
                        code6 = str(inner.get("code") or "").strip().upper().split(".")[0]
                        page_num = int(inner.get("page") or 1)
                except (ValueError, TypeError):
                    code6 = ""
            if len(code6) == 6 and code6.isdigit() and page_num == 1:
                hl_clauses = [
                    "symbol IN (?, ?, ?)",
                    "report_type = 'profit'",
                    "source = 'eastmoney_pit_cpd'",
                ]
                hl_params: list[Any] = [f"{code6}.SH", f"{code6}.SZ", f"{code6}.BJ"]
                if as_of_day is not None:
                    hl_clauses.append("available_at <= ?")
                    hl_clauses.append("business_date <= ?")
                    hl_params.extend([as_of_day, as_of_day])
                hl_rows_db = conn.execute(
                    f"""
                    SELECT symbol, business_date, available_at, pit_basis,
                           roe_avg, net_profit, np_margin, gp_margin, yoy_ni, raw_json
                    FROM financial_records_pit
                    WHERE {' AND '.join(hl_clauses)}
                    ORDER BY business_date DESC, available_at DESC
                    """,
                    hl_params,
                ).fetchall()
                if hl_rows_db:
                    dedup_hl: list[Any] = []
                    seen_hl_dates: set[str] = set()
                    for row in hl_rows_db:
                        sym_str = str(row["symbol"]).upper()
                        if not sym_str.endswith((".SH", ".SZ", ".BJ")):
                            continue
                        bdate = str(row["business_date"])
                        if bdate in seen_hl_dates:
                            continue
                        seen_hl_dates.add(bdate)
                        dedup_hl.append(row)
                        if len(dedup_hl) >= 20:
                            break
                    if dedup_hl:

                        def _opt_hl(val: Any) -> float | None:
                            if val is None or isinstance(val, bool):
                                return None
                            try:
                                num = float(val)
                            except (TypeError, ValueError):
                                return None
                            return num if math.isfinite(num) else None

                        def _pct_hl(pct_val: Any, ratio_val: Any) -> float | None:
                            pv = _opt_hl(pct_val)
                            if pv is not None:
                                return round(pv, 4)
                            rv = _opt_hl(ratio_val)
                            return round(rv * 100.0, 4) if rv is not None else None

                        hl_out: list[dict[str, Any]] = []
                        for r in dedup_hl:
                            rj = {}
                            raw_txt = r["raw_json"]
                            if isinstance(raw_txt, str) and raw_txt.strip():
                                try:
                                    parsed_rj = json.loads(raw_txt)
                                    if isinstance(parsed_rj, dict):
                                        rj = parsed_rj
                                except ValueError:
                                    rj = {}
                            np_m = _opt_hl(r["np_margin"])
                            hl_out.append(
                                {
                                    "SECURITY_CODE": code6,
                                    "REPORTDATE": f"{r['business_date']} 00:00:00",
                                    "NOTICE_DATE": str(r["available_at"]),
                                    "TOTAL_OPERATE_INCOME": _opt_hl(rj.get("revenue")),
                                    "PARENT_NETPROFIT": (
                                        _opt_hl(rj.get("parent_netprofit"))
                                        if _opt_hl(rj.get("parent_netprofit")) is not None
                                        else _opt_hl(r["net_profit"])
                                    ),
                                    "WEIGHTAVG_ROE": _pct_hl(
                                        rj.get("weightavg_roe_pct"), r["roe_avg"]
                                    ),
                                    "XSMLL": _pct_hl(rj.get("gross_margin_pct"), r["gp_margin"]),
                                    "XSJLL": round(np_m * 100.0, 4) if np_m is not None else None,
                                    "TOTALOPERATEREVETZ": _opt_hl(rj.get("yoy_rev_pct")),
                                    "PARENTNETPROFITTZ": _pct_hl(rj.get("yoy_ni_pct"), r["yoy_ni"]),
                                    "BPS": _opt_hl(rj.get("bps")),
                                    "MGJYXJJE": _opt_hl(rj.get("ocf_ps")),
                                }
                            )
                        raw_bytes = [canonical_json_bytes(hl_out)]
                        hl_res = providers.Result(
                            rows=hl_out,
                            raw=raw_bytes,
                            source_url="unified-lake://financial_records_pit/eastmoney_pit_cpd",
                            status="complete",
                            pages_fetched=1,
                            provider_total=len(hl_out),
                            pagination_complete=True,
                            fields={},
                            as_of=max((str(r["business_date"]) for r in dedup_hl), default=None),
                            raw_bytes=sum(len(b) for b in raw_bytes),
                            provider_id="ext_eastmoney",
                            metadata={
                                "local_store_hit": True,
                                "unified_lake_hit": True,
                                "local_store_sources": ["ext_eastmoney"],
                                "local_store_dataset_id": "unified_lake.financial_records_pit.highlights",
                                "lake_raw_source": "eastmoney_pit_cpd",
                                "availability_basis": str(
                                    dedup_hl[0]["pit_basis"] or "official_release"
                                ),
                                "historical_point_in_time": True,
                                "quality_accepted": True,
                            },
                        )
                        return LocalReadThroughPlan(
                            status="complete", local_result=hl_res, source="ext_eastmoney"
                        )

        if cap == "derivatives_data":
            raw_asset = str(params.get("asset") or params.get("symbol") or "").strip().upper()
            if not raw_asset:
                return None
            start_d = (
                normalize_date_str(params.get("start_date")) if params.get("start_date") else None
            )
            end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None

            # Global spot & benchmark commodities (XAUUSD, COMEXGC <-> GC.CMX, BRENT, WTI, LMECU, etc.)
            commodity_match = _resolve_global_commodity_lake_candidates(raw_asset)
            if commodity_match is not None:
                canonical_sym, cand_symbols = commodity_match
                placeholders = ",".join("?" for _ in cand_symbols)
                c_clauses = [f"symbol IN ({placeholders})", "+asset_type = 'commodity'"]
                c_params: list[Any] = list(cand_symbols)
                if start_d:
                    c_clauses.append("trade_date >= ?")
                    c_params.append(start_d)
                if end_d:
                    c_clauses.append("trade_date <= ?")
                    c_params.append(end_d)
                if as_of_day is not None:
                    c_clauses.append("available_at <= ?")
                    c_params.append(as_of_day)
                try:
                    c_rows = conn.execute(
                        f"""
                        SELECT symbol, trade_date, open, high, low, close, volume, amount,
                               pct_chg, available_at, pit_basis, source
                        FROM bars_daily_raw
                        WHERE {' AND '.join(c_clauses)}
                        ORDER BY trade_date ASC
                        """,
                        c_params,
                    ).fetchall()
                except sqlite3.Error:
                    return None
                if not c_rows:
                    return None
                c_dates = {str(r["trade_date"]) for r in c_rows}
                if _lake_window_has_coverage_gap(
                    c_dates,
                    start_d=start_d,
                    end_d=end_d,
                    as_of=query.as_of,
                    min_unbounded_rows=5,
                ):
                    return None
                c_sources = {_map_lake_source(r["source"]) for r in c_rows}
                if "" in c_sources:
                    return None
                if exact_source is not None and c_sources != {exact_source}:
                    return None
                if allowed_sources is not None and not c_sources.issubset(allowed_sources):
                    return None
                mapped_source = (
                    exact_source
                    if exact_source is not None
                    else _map_lake_source(str(c_rows[-1]["source"]))
                )
                c_out_rows = [
                    {
                        "asset": canonical_sym,
                        "date": str(r["trade_date"]),
                        "open": r["open"],
                        "high": r["high"],
                        "low": r["low"],
                        "close": r["close"],
                        "volume": r["volume"],
                        "turnover": r["amount"],
                        "pct_chg": r["pct_chg"],
                    }
                    for r in c_rows
                ]
                c_raw_bytes = [canonical_json_bytes(c_out_rows)]
                c_res = providers.Result(
                    rows=c_out_rows,
                    raw=c_raw_bytes,
                    source_url=f"unified-lake://bars_daily_raw/{mapped_source}",
                    status="complete",
                    pages_fetched=1,
                    provider_total=len(c_out_rows),
                    pagination_complete=True,
                    fields={
                        "open": {"unit": "currency", "currency": "USD"},
                        "high": {"unit": "currency", "currency": "USD"},
                        "low": {"unit": "currency", "currency": "USD"},
                        "close": {"unit": "currency", "currency": "USD"},
                    },
                    as_of=max((str(r["trade_date"]) for r in c_rows), default=None),
                    raw_bytes=sum(len(b) for b in c_raw_bytes),
                    provider_id=mapped_source,
                    metadata={
                        "local_store_hit": True,
                        "unified_lake_hit": True,
                        "local_store_sources": sorted(c_sources),
                        "local_store_dataset_id": "unified_lake.bars_daily_raw.commodity",
                        "availability_basis": str(c_rows[0]["pit_basis"] or "exchange_close"),
                        "historical_point_in_time": True,
                        "quality_accepted": True,
                    },
                )
                return LocalReadThroughPlan(
                    status="complete", local_result=c_res, source=mapped_source
                )

            sym = raw_asset if "." in raw_asset else f"{raw_asset}.FUT"
            clauses = ["symbol = ?"]
            sql_params = [sym]
            if start_d:
                clauses.append("trade_date >= ?")
                sql_params.append(start_d)
            if end_d:
                clauses.append("trade_date <= ?")
                sql_params.append(end_d)
            if as_of_day is not None:
                clauses.append("available_at <= ?")
                sql_params.append(as_of_day)
            try:
                rows_db = conn.execute(
                    f"""
                    SELECT symbol, trade_date, contract_type, open, high, low, close, settle,
                           volume, open_interest, amount, pct_chg, available_at, pit_basis, source
                    FROM derivatives_daily_raw
                    WHERE {' AND '.join(clauses)}
                    ORDER BY trade_date ASC
                    """,
                    sql_params,
                ).fetchall()
            except sqlite3.Error:
                return None
            if not rows_db:
                return None
            fut_dates = {str(r["trade_date"]) for r in rows_db}
            if _lake_window_has_coverage_gap(
                fut_dates,
                start_d=start_d,
                end_d=end_d,
                as_of=query.as_of,
                min_unbounded_rows=5,
            ):
                return None
            row_sources = {_map_lake_source(r["source"]) for r in rows_db}
            if "" in row_sources:
                return None
            if exact_source is not None and row_sources != {exact_source}:
                return None
            if allowed_sources is not None and not row_sources.issubset(allowed_sources):
                return None
            mapped_source = (
                exact_source
                if exact_source is not None
                else _map_lake_source(str(rows_db[-1]["source"]))
            )
            out_rows = [
                {
                    "asset": str(r["symbol"]),
                    "date": str(r["trade_date"]),
                    "contract_type": str(r["contract_type"]),
                    "open": r["open"],
                    "high": r["high"],
                    "low": r["low"],
                    "close": r["close"],
                    "settle": r["settle"],
                    "volume": r["volume"],
                    "open_interest": r["open_interest"],
                    "turnover": r["amount"],
                    "pct_chg": r["pct_chg"],
                }
                for r in rows_db
            ]
            raw_bytes = [canonical_json_bytes(out_rows)]
            res = providers.Result(
                rows=out_rows,
                raw=raw_bytes,
                source_url=f"unified-lake://derivatives_daily_raw/{mapped_source}",
                status="complete",
                pages_fetched=1,
                provider_total=len(out_rows),
                pagination_complete=True,
                fields={},
                as_of=max((str(r["trade_date"]) for r in rows_db), default=None),
                raw_bytes=sum(len(b) for b in raw_bytes),
                provider_id=mapped_source,
                metadata={
                    "local_store_hit": True,
                    "unified_lake_hit": True,
                    "local_store_sources": sorted(row_sources),
                    "local_store_dataset_id": "unified_lake.derivatives_daily_raw",
                    "availability_basis": str(rows_db[0]["pit_basis"] or "exchange_close"),
                    "historical_point_in_time": True,
                    "quality_accepted": True,
                },
            )
            return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)

        if cap == "bond_data":
            raw_asset = str(params.get("asset") or params.get("code") or "").strip().upper()
            if not raw_asset:
                return None
            candidates = [raw_asset]
            if "." not in raw_asset and len(raw_asset) == 6 and raw_asset.isdigit():
                candidates.extend([f"{raw_asset}.SH", f"{raw_asset}.SZ", f"{raw_asset}.BJ"])
            start_d = (
                normalize_date_str(params.get("start_date")) if params.get("start_date") else None
            )
            end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None
            placeholders = ",".join("?" for _ in candidates)
            clauses = [f"symbol IN ({placeholders})"]
            sql_params = list(candidates)
            if start_d:
                clauses.append("trade_date >= ?")
                sql_params.append(start_d)
            if end_d:
                clauses.append("trade_date <= ?")
                sql_params.append(end_d)
            if as_of_day is not None:
                clauses.append("available_at <= ?")
                sql_params.append(as_of_day)
            try:
                rows_db = conn.execute(
                    f"""
                    SELECT symbol, trade_date, bond_type, open, high, low, close,
                           clean_price, dirty_price, ytm, volume, amount,
                           conv_premium_pct, available_at, pit_basis, source
                    FROM bond_daily_raw
                    WHERE {' AND '.join(clauses)}
                    ORDER BY trade_date ASC
                    """,
                    sql_params,
                ).fetchall()
            except sqlite3.Error:
                return None
            if not rows_db:
                return None
            bond_dates = {str(r["trade_date"]) for r in rows_db}
            if _lake_window_has_coverage_gap(
                bond_dates,
                start_d=start_d,
                end_d=end_d,
                as_of=query.as_of,
                min_unbounded_rows=5,
            ):
                return None
            row_sources = {_map_lake_source(r["source"]) for r in rows_db}
            if "" in row_sources:
                return None
            if exact_source is not None and row_sources != {exact_source}:
                return None
            if allowed_sources is not None and not row_sources.issubset(allowed_sources):
                return None
            mapped_source = (
                exact_source
                if exact_source is not None
                else _map_lake_source(str(rows_db[-1]["source"]))
            )
            out_rows = [
                {
                    "asset": str(r["symbol"]),
                    "date": str(r["trade_date"]),
                    "bond_type": str(r["bond_type"]),
                    "open": r["open"],
                    "high": r["high"],
                    "low": r["low"],
                    "close": r["close"],
                    "clean_price": r["clean_price"],
                    "dirty_price": r["dirty_price"],
                    "ytm": r["ytm"],
                    "volume": r["volume"],
                    "turnover": r["amount"],
                    "conv_premium_pct": r["conv_premium_pct"],
                }
                for r in rows_db
            ]
            raw_bytes = [canonical_json_bytes(out_rows)]
            res = providers.Result(
                rows=out_rows,
                raw=raw_bytes,
                source_url=f"unified-lake://bond_daily_raw/{mapped_source}",
                status="complete",
                pages_fetched=1,
                provider_total=len(out_rows),
                pagination_complete=True,
                fields={},
                as_of=max((str(r["trade_date"]) for r in rows_db), default=None),
                raw_bytes=sum(len(b) for b in raw_bytes),
                provider_id=mapped_source,
                metadata={
                    "local_store_hit": True,
                    "unified_lake_hit": True,
                    "local_store_sources": sorted(row_sources),
                    "local_store_dataset_id": "unified_lake.bond_daily_raw",
                    "availability_basis": str(rows_db[0]["pit_basis"] or "exchange_close"),
                    "historical_point_in_time": True,
                    "quality_accepted": True,
                },
            )
            return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)

        if cap == "fund_data":
            raw_code = str(params.get("code") or params.get("asset") or "").strip().upper()
            if not raw_code:
                return None
            candidates = [raw_code]
            if "." not in raw_code and len(raw_code) == 6 and raw_code.isdigit():
                candidates.extend([f"{raw_code}.SH", f"{raw_code}.SZ"])
            elif "." in raw_code:
                candidates.append(raw_code.split(".", 1)[0])
            start_d = (
                normalize_date_str(params.get("start_date")) if params.get("start_date") else None
            )
            end_d = normalize_date_str(params.get("end_date")) if params.get("end_date") else None
            placeholders = ",".join("?" for _ in candidates)
            clauses = [f"symbol IN ({placeholders})", "record_type = 'nav'"]
            sql_params = list(candidates)
            if start_d:
                clauses.append("business_date >= ?")
                sql_params.append(start_d)
            if end_d:
                clauses.append("business_date <= ?")
                sql_params.append(end_d)
            if as_of_day is not None:
                clauses.append("available_at <= ?")
                sql_params.append(as_of_day)
            try:
                rows_db = conn.execute(
                    f"""
                    SELECT symbol, business_date, available_at, pit_basis,
                           unit_nav, acc_nav, shares, source
                    FROM fund_records_pit
                    WHERE {' AND '.join(clauses)}
                    ORDER BY business_date ASC
                    """,
                    sql_params,
                ).fetchall()
            except sqlite3.Error:
                return None
            if not rows_db:
                return None
            nav_dates = {str(r["business_date"]) for r in rows_db}
            if (start_d is not None or end_d is not None) and _lake_window_has_coverage_gap(
                nav_dates,
                start_d=start_d,
                end_d=end_d,
                as_of=query.as_of,
                min_unbounded_rows=1,
            ):
                return None
            row_sources = {_map_lake_source(r["source"]) for r in rows_db}
            if "" in row_sources:
                return None
            if exact_source is not None and row_sources != {exact_source}:
                return None
            if allowed_sources is not None and not row_sources.issubset(allowed_sources):
                return None
            mapped_source = (
                exact_source
                if exact_source is not None
                else _map_lake_source(str(rows_db[-1]["source"]))
            )
            out_rows = [
                {
                    "code": str(r["symbol"]).split(".", 1)[0],
                    "asset": str(r["symbol"]),
                    "date": str(r["business_date"]),
                    "unit_nav": r["unit_nav"],
                    "acc_nav": r["acc_nav"],
                    "shares": r["shares"],
                }
                for r in rows_db
            ]
            raw_bytes = [canonical_json_bytes(out_rows)]
            res = providers.Result(
                rows=out_rows,
                raw=raw_bytes,
                source_url=f"unified-lake://fund_records_pit/{mapped_source}",
                status="complete",
                pages_fetched=1,
                provider_total=len(out_rows),
                pagination_complete=True,
                fields={
                    "unit_nav": {"unit": "currency/share", "currency": "CNY"},
                    "acc_nav": {"unit": "currency/share", "currency": "CNY"},
                },
                as_of=max((str(r["business_date"]) for r in rows_db), default=None),
                raw_bytes=sum(len(b) for b in raw_bytes),
                provider_id=mapped_source,
                metadata={
                    "local_store_hit": True,
                    "unified_lake_hit": True,
                    "local_store_sources": sorted(row_sources),
                    "local_store_dataset_id": "unified_lake.fund_records_pit",
                    "availability_basis": str(rows_db[0]["pit_basis"] or "official_release"),
                    "historical_point_in_time": True,
                    "quality_accepted": True,
                },
            )
            return LocalReadThroughPlan(status="complete", local_result=res, source=mapped_source)

        return None

    def plan_read_through(
        self,
        query: BusinessQuery,
        *,
        allowed_sources: set[str] | None = None,
        expected_dates: Sequence[date | str] | None = None,
    ) -> LocalReadThroughPlan | None:
        """Build a local-first read-through plan (`complete` or `partial_gaps` for upstream stitching).

        Rules (Track A / M1 · V2-0.3):
        - `refresh=True` and live `get_stock_quote` queries always bypass local storage (`None`).
        - Historical windows fully covered locally return `status='complete'` in milliseconds.
        - Windows with local historical coverage plus today/calendar gaps return `status='partial_gaps'`
          with exact contiguous `missing_ranges` so DataHub only fetches those missing ranges upstream.
        """
        if (
            not isinstance(query, BusinessQuery)
            or query.refresh
            or not self.enabled
            or _is_live_stock_quote_query(query)
        ):
            return None

        exact_source = (
            query.source if (query.source != "auto" and not query.allow_fallback) else None
        )
        if (
            exact_source is not None
            and allowed_sources is not None
            and exact_source not in allowed_sources
        ):
            return None

        # 1. Try Option-A Unified Research Lake (if configured/mounted)
        lake_conn = self._get_lake_ro()
        if lake_conn is not None:
            try:
                if query.capability == "market_bars":
                    plan = self._lake_plan_bars_daily(
                        lake_conn,
                        query,
                        exact_source=exact_source,
                        allowed_sources=allowed_sources,
                        expected_dates=expected_dates,
                    )
                    if plan is not None:
                        return plan
                else:
                    plan = self._lake_plan_non_bar_query(
                        lake_conn,
                        query,
                        exact_source=exact_source,
                        allowed_sources=allowed_sources,
                    )
                    if plan is not None:
                        return plan
            except sqlite3.Error as exc:
                self._invalidate_lake_ro()
                log.debug("unified_lake_read_miss", capability=query.capability, error=str(exc))
            except (ValueError, LocalStoreError) as exc:
                log.debug("unified_lake_read_miss", capability=query.capability, error=str(exc))

        # 2. Fall back to partitioned LocalDataStore (preserving 100% existing behavior + partial gap planning)
        if not self._store_ready():
            return None

        targets = self._resolve_targets(query, exact_source)
        if not targets:
            return None

        partial_candidate: LocalReadThroughPlan | None = None
        for target in targets:
            try:
                read_res = self._store.query_records(
                    target["dataset_id"],
                    symbol=target.get("symbol"),
                    start_date=target.get("start_date"),
                    end_date=target.get("end_date"),
                    as_of=query.as_of,
                    source=exact_source,
                    limit=max(int(target.get("limit") or 5000), 5000),
                    table_name=target["table_name"],
                )
            except (LocalStoreError, sqlite3.Error, OSError, ValueError) as exc:
                log.debug(
                    "local_data_reader_query_miss",
                    dataset_id=target["dataset_id"],
                    error=str(exc),
                )
                continue

            if not read_res.records:
                continue

            filtered = self._filter_target_records(
                read_res.records,
                query,
                target,
                allowed_sources=allowed_sources,
            )
            if not filtered:
                continue

            preferred_source = (
                query.source if (query.source != "auto" and query.allow_fallback) else None
            )
            candidates = self._ranked_source_candidates(
                filtered, exact_source, preferred_source=preferred_source
            )
            if not candidates:
                continue

            for chosen_source, chosen_records in candidates:
                if self._check_coverage_and_freshness(
                    query,
                    target,
                    chosen_source,
                    chosen_records,
                    expected_dates,
                ):
                    result = self._build_provider_result(
                        query, target, chosen_source, chosen_records
                    )
                    if result.rows:
                        return LocalReadThroughPlan(
                            status="complete",
                            local_result=result,
                            source=chosen_source,
                        )

                # If daily bars have partial coverage in LocalDataStore, emit partial_gaps plan
                if (
                    partial_candidate is None
                    and target["table_name"] == "bars_daily"
                    and query.as_of is None
                    and target.get("start_date")
                    and target.get("end_date")
                ):
                    start_str = normalize_date_str(target["start_date"])
                    end_str = normalize_date_str(target["end_date"])
                    cal = self._calendar_dates_from_store(start_str, end_str)
                    exp_list = (
                        cal[0]
                        if (cal is not None and cal[0])
                        else _weekday_dates(start_str, end_str)
                    )
                    present = {
                        str(r.get("trade_date")) for r in chosen_records if r.get("trade_date")
                    }
                    missing = sorted(set(exp_list) - present)
                    if present and missing and len(missing) < len(exp_list):
                        gap_ranges = _group_contiguous_date_ranges(missing)
                        if gap_ranges and len(gap_ranges) <= 8:
                            partial_res = self._build_provider_result(
                                query, target, chosen_source, chosen_records
                            )
                            if partial_res.rows:
                                partial_candidate = LocalReadThroughPlan(
                                    status="partial_gaps",
                                    local_result=partial_res,
                                    missing_ranges=gap_ranges,
                                    missing_dates=tuple(missing),
                                    expected_dates=tuple(exp_list),
                                    source=chosen_source,
                                )

        return partial_candidate

    def read_for_business_query(
        self,
        query: BusinessQuery,
        *,
        allowed_sources: set[str] | None = None,
        expected_dates: Sequence[date | str] | None = None,
    ) -> providers.Result | None:
        """Attempt to satisfy a BusinessQuery completely from local storage; return None on miss/partial."""
        plan = self.plan_read_through(
            query,
            allowed_sources=allowed_sources,
            expected_dates=expected_dates,
        )
        if plan is not None and plan.status == "complete":
            return plan.local_result
        return None

    def read_market_overview(self, section: str, key: str = "*") -> dict[str, Any] | None:
        """Cold-start read fallback for MarketService from local market_snapshots."""
        if not self.enabled or not self._store_ready():
            return None
        snapshot_key = key if key and key != "*" else section
        try:
            read_res = self._store.query_records(
                "market_quotes_indices.market_overview",
                symbol=snapshot_key,
                limit=20000,
                table_name="market_snapshots",
            )
        except (LocalStoreError, sqlite3.Error, OSError, ValueError) as exc:
            log.debug("local_data_reader_overview_miss", key=snapshot_key, error=str(exc))
            return None

        if not read_res.records:
            return None

        latest_date = max(str(r.get("business_date") or "") for r in read_res.records)
        day_rows = [r for r in read_res.records if str(r.get("business_date") or "") == latest_date]
        if not day_rows:
            return None

        rows: list[dict[str, Any]] = []
        summary: dict[str, Any] = {}
        for rec in day_rows:
            payload = _units_dict(rec.get("payload_json"))
            if rec.get("item_key") == "summary" and isinstance(payload.get("summary"), dict):
                summary.update(payload["summary"])
            elif payload:
                rows.append(payload)

        raw_snap_id = str(day_rows[0].get("snapshot_id") or "")
        try:
            snap_uuid = str(uuid.UUID(raw_snap_id))
        except ValueError:
            snap_uuid = str(
                uuid.uuid5(uuid.NAMESPACE_URL, f"local-store:{snapshot_key}:{latest_date}")
            )

        newest_ingested = max(
            (str(r.get("ingested_at") or "") for r in day_rows),
            default=_utc_now(self.clock).isoformat(),
        )
        as_of_val = max(
            (str(row.get("as_of") or "") for row in rows if row.get("as_of")),
            default=f"{latest_date}T15:00:00+08:00",
        )
        result: dict[str, Any] = {
            "snapshot_id": snap_uuid,
            "provider": str(day_rows[0].get("source") or "local_cache"),
            "source_url": f"local-store://market_quotes_indices.market_overview/{snapshot_key}",
            "as_of": as_of_val,
            "retrieved_at": newest_ingested,
            "rows": rows,
            "summary": summary,
            "complete": True,
            "pagination_complete": True,
            "local_store_hit": True,
        }
        if ":" in snapshot_key and snapshot_key.startswith("indices:"):
            result["index_set"] = snapshot_key.split(":", 1)[1]
        return result


__all__ = ["LocalDataReader", "LocalReadThroughPlan"]
