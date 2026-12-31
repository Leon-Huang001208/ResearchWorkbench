"""Option-A Unified Research Lake read-through mixin (pure stdlib RO SQLite WAL).

Extracted from `reader.py` so the active WorkDisk PIT lake read-through engine
stays decoupled from the legacy partitioned `market-data` store.
"""

from __future__ import annotations

import bisect
import json
import math
import os
import re
import sqlite3
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any, ClassVar
from zoneinfo import ZoneInfo

from core import lake_common as _lake_common
from core.observability import get_logger

from ..datahub import providers
from ..datahub.contracts import RAW_STOCK_SEMANTICS, BusinessQuery, is_concrete_source
from ..datahub.providers import ProviderError, cn_stock_identity
from ..datahub.providers_akshare import SINA_FINANCIAL_SCHEMA
from ..datahub.providers_baostock import FINANCIAL_SCHEMA as BAOSTOCK_FINANCIAL_SCHEMA
from ..datahub.providers_baostock_cashflow import CASH_FLOW_SCHEMA
from ..datahub.providers_public_phase2 import resolve_global_commodity
from .models import (
    LocalStoreError,
    canonical_json_bytes,
    normalize_date_str,
    parse_utc_datetime,
)
from .workdisk import verify_workdisk_root

log = get_logger(__name__)

_LAKE_SOURCE_TO_DATAHUB = _lake_common.LAKE_SOURCE_TO_DATAHUB
apply_sqlite_perf_pragmas = _lake_common.apply_sqlite_perf_pragmas

_DISK_USAGE_CACHE_TTL_SECONDS: float = 60.0
_DISK_USAGE_FALLBACK_LOCK = threading.Lock()
_BATCH_SQL_CHUNK_SIZE: int = 400
_DIM_ASSETS_QUERY_CACHE_MAX: int = 256
_PREVIEW_LIMIT_MIN: int = 1
_PREVIEW_LIMIT_MAX: int = 20
_SAFE_SQL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_PREVIEW_FALLBACK_ORDER_COLS: tuple[str, ...] = (
    "trade_date",
    "updated_at",
    "started_at",
    "as_of_date",
    "available_at",
    "detected_at",
    "event_date",
)

_ASSET_COVERAGE_GROUPS: tuple[tuple[str, str, str], ...] = (
    ("a_shares", "stock", "A股"),
    ("csi_indices", "csi_index", "中证指数"),
    ("cni_indices", "cni_index", "国证指数"),
    ("sw_indices", "sw_index", "申万行业"),
    ("cn_indices", "cn_index", "沪深北指数"),
    ("etfs", "etf", "ETF"),
    ("funds", "fund", "公募基金"),
    ("bonds", "bond", "债券/可转债"),
    ("overseas", "overseas", "港美及海外"),
    ("derivatives", "derivatives", "期货与商品"),
)

_SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
_CN_STOCK_VERIFIED_SOURCES = frozenset({"akshare", "baostock", "wind", "ext_finance_mcp"})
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


def _lake_asset_list_date(conn: sqlite3.Connection, symbol: str) -> str | None:
    """Read official listing date from `dim_assets` when present (never synthesize from MIN(trade_date))."""
    try:
        row = conn.execute(
            "SELECT list_date FROM dim_assets WHERE symbol = ? LIMIT 1",
            (symbol,),
        ).fetchone()
    except sqlite3.Error as exc:
        log.debug("unified_lake_list_date_lookup_failed", symbol=symbol, error=str(exc))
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


def _deduplicate_rows_by_date(
    rows: Sequence[sqlite3.Row],
    *,
    date_col: str,
    symbol_order: Sequence[str],
) -> list[sqlite3.Row]:
    """Deduplicate multi-symbol SQLite rows by date, preferring earlier `symbol_order` entries."""
    if len(rows) <= 1:
        return list(rows)
    priority = {sym: idx for idx, sym in enumerate(symbol_order)}
    fallback_rank = len(symbol_order)
    by_date: dict[str, sqlite3.Row] = {}
    for row in rows:
        key = str(row[date_col])
        existing = by_date.get(key)
        if existing is None or priority.get(str(row["symbol"]), fallback_rank) < priority.get(
            str(existing["symbol"]), fallback_rank
        ):
            by_date[key] = row
    return [by_date[k] for k in sorted(by_date)]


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


class UnifiedLakeReaderMixin:
    """Thread-local RO connection pool and Option-A unified lake read-through methods."""

    enabled: bool
    lake_root: Path | None
    require_workdisk: bool | None
    clock: Callable[[], datetime]
    _lake_tls: threading.local
    _lake_conns_lock: threading.Lock
    _lake_conns: set[sqlite3.Connection]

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
        """Tune read-only SQLite connection for multi-GB WAL reads via shared L0 kernel."""
        apply_sqlite_perf_pragmas(
            conn,
            readonly=True,
            cache_kb_env="RWB_SQLITE_RO_CACHE_KB",
            mmap_bytes_env="RWB_SQLITE_RO_MMAP_BYTES",
        )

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
        lock = getattr(self, "_lake_conns_lock", _DISK_USAGE_FALLBACK_LOCK)
        with lock:
            if cached_conn is not None:
                self._lake_conns.discard(cached_conn)
            self._dim_assets_search_cache = None
        if cached_conn is not None:
            try:
                cached_conn.close()
            except sqlite3.Error as exc:
                log.debug("unified_lake_conn_close_failed", error=str(exc))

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
            self._dim_assets_search_cache = None
        self._lake_tls.conn = None
        self._lake_tls.file_key = None
        self._lake_tls.non_v2_sig = None
        for conn in conns:
            try:
                conn.close()
            except sqlite3.Error as exc:
                log.debug("unified_lake_conn_close_failed", error=str(exc))

    def __del__(self) -> None:
        try:
            self.close()
        except (sqlite3.Error, RuntimeError, AttributeError) as exc:
            log.debug("local_data_reader_del_cleanup_ignored", error=str(exc))

    @staticmethod
    def _lake_has_market_calendar(conn: sqlite3.Connection, market: str) -> bool:
        try:
            row = conn.execute(
                "SELECT 1 FROM trading_calendar WHERE market = ? AND is_trading_day = 1 LIMIT 1",
                (market,),
            ).fetchone()
            return row is not None
        except sqlite3.Error as exc:
            log.debug("unified_lake_calendar_check_failed", market=market, error=str(exc))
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
            # Price-index .SH <-> .CSI and .SZ <-> .CNI equivalence in lake (never cross-match H/N total-return).
            if re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.SH", asset):
                query_symbols = [asset, f"{asset[:6]}.CSI"]
            elif re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.CSI", asset):
                query_symbols = [asset, f"{asset[:6]}.SH"]
            elif re.fullmatch(r"399[0-9]{3}\.SZ", asset):
                query_symbols = [asset, f"{asset[:6]}.CNI"]
            elif re.fullmatch(r"399[0-9]{3}\.CNI", asset):
                query_symbols = [asset, f"{asset[:6]}.SZ"]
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
        if len(query_symbols) > 1:
            raw_rows = _deduplicate_rows_by_date(
                raw_rows, date_col="trade_date", symbol_order=query_symbols
            )
        matched_lake_symbol = (
            query_symbols[0]
            if any(str(r["symbol"]) == query_symbols[0] for r in raw_rows)
            else str(raw_rows[0]["symbol"])
        )
        if asset_type == "index" and str(raw_rows[0]["asset_type"]) == "global_index":
            if asset in {"HSI", "HSCEI", "HSTECH"}:
                market_code = "HK"
                currency_code = "HKD"
            else:
                market_code = "US"
                currency_code = "USD"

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
        except sqlite3.Error as exc:
            log.debug(
                "unified_lake_open_gaps_lookup_failed",
                symbol=matched_lake_symbol,
                error=str(exc),
            )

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
                "asset": (
                    out_asset_symbol if (is_commodity or len(query_symbols) > 1) else b["symbol"]
                ),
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
                except sqlite3.Error as exc:
                    log.debug(
                        "unified_lake_commodity_query_failed",
                        symbol=canonical_sym,
                        error=str(exc),
                    )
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
            except sqlite3.Error as exc:
                log.debug("unified_lake_derivatives_query_failed", symbol=sym, error=str(exc))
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
            except sqlite3.Error as exc:
                log.debug("unified_lake_bond_query_failed", symbol=raw_asset, error=str(exc))
                return None
            if not rows_db:
                return None
            if len(candidates) > 1:
                rows_db = _deduplicate_rows_by_date(
                    rows_db, date_col="trade_date", symbol_order=candidates
                )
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
            except sqlite3.Error as exc:
                log.debug("unified_lake_fund_query_failed", code=raw_code, error=str(exc))
                return None
            if not rows_db:
                return None
            if len(candidates) > 1:
                rows_db = _deduplicate_rows_by_date(
                    rows_db, date_col="business_date", symbol_order=candidates
                )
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

    @staticmethod
    def _normalize_batch_symbol_candidates(raw_symbol: str) -> tuple[str, tuple[str, ...]]:
        """Normalize a caller symbol and return `(canonical_symbol, lake_candidates)`."""
        sym = str(raw_symbol or "").strip().upper()
        if not sym:
            return ("", ())
        if "." not in sym and len(sym) == 6 and sym.isdigit():
            if sym.startswith(("60", "68", "90", "51", "56", "58")):
                sym = f"{sym}.SH"
            elif sym.startswith(("00", "30", "20", "15", "16", "39")):
                sym = f"{sym}.SZ"
            elif sym.startswith(("92", "8", "4")):
                sym = f"{sym}.BJ"
        commodity_match = _resolve_global_commodity_lake_candidates(sym)
        if commodity_match is not None:
            return commodity_match
        if re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.SH", sym):
            return (sym, (sym, f"{sym[:6]}.CSI"))
        if re.fullmatch(r"(?:000[0-9]{3}|93[0-9]{4})\.CSI", sym):
            return (sym, (sym, f"{sym[:6]}.SH"))
        if re.fullmatch(r"399[0-9]{3}\.SZ", sym):
            return (sym, (sym, f"{sym[:6]}.CNI"))
        if re.fullmatch(r"399[0-9]{3}\.CNI", sym):
            return (sym, (sym, f"{sym[:6]}.SZ"))
        return (sym, (sym,))

    def read_bars_batch(
        self,
        symbols: Sequence[str],
        start_date: str | date | None = None,
        end_date: str | date | None = None,
        adjust: str = "qfq",
        *,
        as_of: str | datetime | None = None,
        asset_types: Sequence[str] | None = None,
    ) -> dict[str, list[dict[str, Any]]]:
        """Batch read daily bars for multiple symbols using a single `WHERE symbol IN (...)` query.

        Applies dynamic QFQ/HFQ adjustment from a single batched `adjustment_factors` query,
        eliminating N+1 SQLite round-trips for multi-asset compare and portfolio workflows.
        """
        adj_mode = str(adjust or "none").strip().lower()
        if adj_mode not in {"none", "qfq", "hfq"}:
            raise ValueError(f"unsupported_adjustment:{adjust}")
        if not symbols:
            return {}

        conn = self._get_lake_ro()
        if conn is None:
            return {}

        requested_order: list[tuple[str, tuple[str, ...]]] = []
        seen_req: set[str] = set()
        all_candidates: list[str] = []
        seen_cands: set[str] = set()
        for raw_sym in symbols:
            canonical, cands = self._normalize_batch_symbol_candidates(raw_sym)
            if not canonical or canonical in seen_req:
                continue
            seen_req.add(canonical)
            requested_order.append((canonical, cands))
            for cand in cands:
                if cand not in seen_cands:
                    seen_cands.add(cand)
                    all_candidates.append(cand)
        if not all_candidates:
            return {}

        start_d = normalize_date_str(start_date) if start_date is not None else None
        end_d = normalize_date_str(end_date) if end_date is not None else None
        as_of_day: str | None = None
        if as_of is not None:
            if isinstance(as_of, datetime):
                as_of_dt = parse_utc_datetime(as_of)
                as_of_day = (
                    as_of_dt.astimezone(_SHANGHAI_TZ).date().isoformat() if as_of_dt else None
                )
            elif isinstance(as_of, date):
                as_of_day = as_of.isoformat()
            else:
                as_of_raw = str(as_of).strip()
                if len(as_of_raw) == 10 and as_of_raw[4:5] == "-" and as_of_raw[7:8] == "-":
                    as_of_day = normalize_date_str(as_of_raw)
                else:
                    as_of_dt = parse_utc_datetime(as_of_raw)
                    as_of_day = (
                        as_of_dt.astimezone(_SHANGHAI_TZ).date().isoformat()
                        if as_of_dt is not None
                        else normalize_date_str(as_of_raw)
                    )

        norm_types = (
            tuple(str(t).strip().lower() for t in asset_types if str(t).strip())
            if asset_types
            else ()
        )

        bars_by_lake_sym: dict[str, list[dict[str, Any]]] = {}
        try:
            for idx in range(0, len(all_candidates), _BATCH_SQL_CHUNK_SIZE):
                chunk = all_candidates[idx : idx + _BATCH_SQL_CHUNK_SIZE]
                placeholders = ",".join("?" for _ in chunk)
                clauses = [f"symbol IN ({placeholders})"]
                sql_params: list[Any] = list(chunk)
                if norm_types:
                    type_ph = ",".join("?" for _ in norm_types)
                    clauses.append(f"+asset_type IN ({type_ph})")
                    sql_params.extend(norm_types)
                if start_d is not None:
                    clauses.append("trade_date >= ?")
                    sql_params.append(start_d)
                if end_d is not None:
                    clauses.append("trade_date <= ?")
                    sql_params.append(end_d)
                if as_of_day is not None:
                    clauses.append("available_at <= ?")
                    sql_params.append(as_of_day)

                rows_db = conn.execute(
                    f"""
                    SELECT symbol, trade_date, asset_type, open, high, low, close, preclose,
                           volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                           is_st, available_at, pit_basis, source
                    FROM bars_daily_raw
                    WHERE {' AND '.join(clauses)}
                    ORDER BY symbol ASC, trade_date ASC
                    """,
                    sql_params,
                ).fetchall()
                for row in rows_db:
                    row_dict = dict(row)
                    lake_sym = str(row_dict["symbol"])
                    bars_by_lake_sym.setdefault(lake_sym, []).append(row_dict)

            if not bars_by_lake_sym:
                return {}

            factors_by_sym: dict[str, list[tuple[str, float, float]]] = {}
            if adj_mode in {"qfq", "hfq"}:
                matched_syms = list(bars_by_lake_sym.keys())
                for idx in range(0, len(matched_syms), _BATCH_SQL_CHUNK_SIZE):
                    f_chunk = matched_syms[idx : idx + _BATCH_SQL_CHUNK_SIZE]
                    f_ph = ",".join("?" for _ in f_chunk)
                    f_clauses = [f"symbol IN ({f_ph})"]
                    f_params: list[Any] = list(f_chunk)
                    if as_of_day is not None:
                        f_clauses.append("available_at <= ?")
                        f_params.append(as_of_day)
                    fac_rows = conn.execute(
                        f"""
                        SELECT symbol, trade_date, adj_factor, cum_factor
                        FROM adjustment_factors
                        WHERE {' AND '.join(f_clauses)}
                        ORDER BY symbol ASC, trade_date ASC
                        """,
                        f_params,
                    ).fetchall()
                    for fr in fac_rows:
                        factors_by_sym.setdefault(str(fr["symbol"]), []).append(
                            (
                                str(fr["trade_date"]),
                                float(fr["adj_factor"]),
                                float(fr["cum_factor"]),
                            )
                        )
        except sqlite3.Error as exc:
            self._invalidate_lake_ro()
            log.warning(
                "unified_lake_batch_bars_failed",
                symbol_count=len(requested_order),
                error=str(exc),
            )
            return {}

        out: dict[str, list[dict[str, Any]]] = {}
        for req_sym, cands in requested_order:
            matched_lake_sym = next((c for c in cands if c in bars_by_lake_sym), None)
            if matched_lake_sym is None:
                continue
            if adj_mode == "none" and len(cands) > 1:
                merged_by_date: dict[str, dict[str, Any]] = {}
                for cand in cands:
                    for bar in bars_by_lake_sym.get(cand, ()):
                        td = str(bar["trade_date"])
                        if td not in merged_by_date:
                            merged_by_date[td] = bar
                raw_bars = [merged_by_date[td] for td in sorted(merged_by_date)]
            else:
                dedup_by_date: dict[str, dict[str, Any]] = {}
                for bar in bars_by_lake_sym[matched_lake_sym]:
                    td = str(bar["trade_date"])
                    if td not in dedup_by_date:
                        dedup_by_date[td] = bar
                raw_bars = [dedup_by_date[td] for td in sorted(dedup_by_date)]
            if adj_mode in {"qfq", "hfq"}:
                adjusted = _lake_dynamic_adjust_rows(
                    raw_bars,
                    factors_by_sym.get(matched_lake_sym, []),
                    adjust=adj_mode,
                    as_of=as_of_day,
                )
            else:
                adjusted = [{**b, "adjustment": "none"} for b in raw_bars]
            if not adjusted:
                continue
            out[req_sym] = [
                {
                    "asset": req_sym,
                    "date": str(b["trade_date"]),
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
                    "adjustment": b.get("adjustment", adj_mode),
                    "source": _map_lake_source(str(b.get("source") or "")),
                }
                for b in adjusted
            ]
        return out

    # ------------------------------------------------------------------
    # Option-A Unified Lake Status & Gaps (for DataHub Center UI / API)
    # ------------------------------------------------------------------

    _DATASET_DISPLAY_PRIORITY: ClassVar[dict[str, int]] = {
        "bars_daily_raw": 1,
        "dim_assets": 2,
        "adjustment_factors": 3,
        "trading_calendar": 4,
        "financial_records_pit": 5,
        "holders_events_pit": 6,
        "flow_margin_pit": 7,
        "consensus_pit": 8,
        "fund_records_pit": 9,
        "industry_membership_pit": 10,
        "macro_series_pit": 11,
        "bond_daily_raw": 12,
        "derivatives_daily_raw": 13,
        "commodity_spot_fundamentals_pit": 14,
        "industry_alt_series_pit": 15,
        "economic_calendar_pit": 16,
        "market_regime_daily": 17,
        "veto_flags_daily": 18,
        "macro_allocation_signals": 19,
        "risk_metrics_daily": 20,
        "cne6_risk_daily": 21,
        "quant_factor_catalog": 22,
        "quant_factor_values": 23,
        "rotation_signals_daily": 24,
        "pattern_events_pit": 25,
        "pattern_probability_cards": 26,
        "waves_dual_level": 27,
        "sector_divergence_events": 28,
        "framework_backtest_ledgers": 29,
        "trade_decision_journal": 30,
        "doc_metadata_index": 31,
        "event_timeline_pit": 32,
        "bars_minute_raw": 33,
        "sync_runs": 90,
        "sync_watermarks": 91,
        "sync_checkpoints": 92,
        "sync_gaps": 93,
        "raw_originals": 94,
        "dq_quarantine": 95,
        "data_catalog": 96,
    }

    @staticmethod
    def _detect_external_pit_scheduler(
        lake_root: Path,
        recent_runs: Sequence[dict[str, Any]],
        in_flight_tasks: int,
    ) -> dict[str, Any]:
        """Inspect Option-A PIT Lake scheduler health (sync_runs + host LaunchAgents if on WorkDisk)."""
        launchd_jobs: list[str] = []
        latest_ts_candidates: list[str] = []

        for run in recent_runs[:5]:
            ts = run.get("finished_at") or run.get("started_at")
            if isinstance(ts, str) and ts.strip():
                latest_ts_candidates.append(ts.strip())

        if _lake_common.is_under_workdisk(lake_root):
            home = Path.home()
            launch_dir = home / "Library" / "LaunchAgents"
            if launch_dir.is_dir():
                try:
                    for plist in sorted(launch_dir.glob("com.rwb.pit-lake.*.plist")):
                        if plist.is_file():
                            launchd_jobs.append(plist.stem)
                except OSError as exc:
                    log.debug("unified_lake_launchd_scan_failed", error=str(exc))
            log_dir = home / ".research-workbench" / "logs" / "pit-lake"
            if log_dir.is_dir():
                try:
                    for lf in log_dir.glob("*.out.log"):
                        if lf.is_file():
                            mtime = datetime.fromtimestamp(lf.stat().st_mtime, tz=UTC)
                            latest_ts_candidates.append(mtime.isoformat(timespec="seconds"))
                except OSError as exc:
                    log.debug("unified_lake_scheduler_log_scan_failed", error=str(exc))

        last_tick_at = max(latest_ts_candidates) if latest_ts_candidates else None
        active = bool(launchd_jobs or in_flight_tasks > 0 or last_tick_at)
        mode = "launchd_pit_lake" if launchd_jobs else "external_pit_lake"
        schedule_label = (
            f"盘前 08:30 · 盘中巡检 · 盘后 17:15（{len(launchd_jobs)} 个 launchd 作业）"
            if launchd_jobs
            else "盘前 08:30 · 盘后 17:15（pit_lake_schedule.py）"
        )
        return {
            "active": active,
            "mode": mode,
            "schedule_label": schedule_label,
            "launchd_jobs": launchd_jobs,
            "last_tick_at": last_tick_at,
            "in_flight_tasks": max(0, int(in_flight_tasks)),
        }

    @staticmethod
    def _safe_dir_bytes(path: Path) -> int:
        if not path.is_dir() or path.is_symlink():
            return 0
        total = 0
        try:
            for entry in path.rglob("*"):
                if entry.is_file() and not entry.is_symlink():
                    try:
                        total += int(entry.stat().st_size)
                    except OSError:
                        continue
        except OSError as exc:
            log.debug("unified_lake_dir_size_scan_failed", path=str(path), error=str(exc))
            return total
        return total

    def _disk_usage_cache_key(self, db_path: Path) -> tuple[str, int, int, int, int]:
        """Build a write-sensitive cache key from `lake_root` plus SQLite main & WAL stat."""
        root_key = str(self.lake_root) if self.lake_root is not None else ""
        db_mtime_ns = 0
        db_size = 0
        wal_mtime_ns = 0
        wal_size = 0
        try:
            st = os.stat(db_path)
            db_mtime_ns = int(st.st_mtime_ns)
            db_size = int(st.st_size)
        except OSError as exc:
            log.debug("unified_lake_db_stat_failed", path=str(db_path), error=str(exc))
        wal_path = Path(f"{db_path}-wal")
        try:
            if wal_path.is_file():
                wst = os.stat(wal_path)
                wal_mtime_ns = int(wst.st_mtime_ns)
                wal_size = int(wst.st_size)
        except OSError as exc:
            log.debug("unified_lake_wal_stat_failed", path=str(wal_path), error=str(exc))
        return (root_key, db_mtime_ns, db_size, wal_mtime_ns, wal_size)

    def _compute_disk_usage_cached(self, db_path: Path) -> dict[str, int]:
        """Compute disk usage with a 60s TTL cache auto-invalidated on DB/WAL writes."""
        if self.lake_root is None:
            return {}
        now_ts = _utc_now(self.clock).timestamp()
        cache_key = self._disk_usage_cache_key(db_path)
        lock = getattr(self, "_lake_conns_lock", _DISK_USAGE_FALLBACK_LOCK)
        with lock:
            entry = getattr(self, "_disk_usage_cache_entry", None)
            if (
                entry is not None
                and entry[0] == cache_key
                and 0.0 <= (now_ts - entry[1]) < _DISK_USAGE_CACHE_TTL_SECONDS
            ):
                return dict(entry[2])

        lake_dir = self.lake_root / "lake"
        try:
            catalog_bytes = int(db_path.stat().st_size) if db_path.is_file() else 0
        except OSError as exc:
            log.debug("unified_lake_catalog_stat_failed", path=str(db_path), error=str(exc))
            catalog_bytes = 0
        partitions_bytes = (
            self._safe_dir_bytes(lake_dir / "bronze")
            + self._safe_dir_bytes(lake_dir / "silver")
            + self._safe_dir_bytes(lake_dir / "gold")
        )
        originals_bytes = self._safe_dir_bytes(lake_dir / "snapshots")
        usage = {
            "originals_bytes": originals_bytes,
            "partitions_bytes": partitions_bytes,
            "catalog_bytes": catalog_bytes,
            "staging_bytes": 0,
            "total_bytes": catalog_bytes + partitions_bytes + originals_bytes,
        }
        with lock:
            self._disk_usage_cache_entry = (cache_key, now_ts, dict(usage))
        return usage

    @staticmethod
    def _classify_dim_asset_group(asset_type: str, exchange: str) -> str:
        atype = str(asset_type or "").strip().lower()
        exch = str(exchange or "").strip().upper()
        if atype == "sw1" or exch == "SI":
            return "sw_indices"
        if atype == "etf":
            return "etfs"
        if atype == "fund" or exch == "OF":
            return "funds"
        if atype == "bond":
            return "bonds"
        if atype in {"hk_stock", "us_stock", "global_index"} or exch in {"HK", "US", "HI", "GI"}:
            return "overseas"
        if atype in {"futures", "derivatives", "commodity"} or exch in {
            "FUT",
            "SGE",
            "SHF",
            "SHFE",
            "DCE",
            "CZC",
            "CZCE",
            "CFE",
            "CFFEX",
            "INE",
            "GFEX",
            "CMX",
            "NYM",
            "IPE",
            "LME",
        }:
            return "derivatives"
        if atype in {"index", "benchmark"}:
            if exch in {"CSI", "HUAZHENG"}:
                return "csi_indices"
            if exch in {"CNI", "SSI"}:
                return "cni_indices"
            return "cn_indices"
        if atype == "stock":
            return "a_shares"
        return "derivatives"

    @staticmethod
    def _bars_date_bounds_for_types(
        conn: sqlite3.Connection, bar_types: Sequence[str]
    ) -> tuple[str | None, str | None]:
        """O(log N) covering-index MIN/MAX seeks on `bars_daily_raw(asset_type, trade_date)`."""
        min_dates: list[str] = []
        max_dates: list[str] = []
        for btype in bar_types:
            try:
                mn_row = conn.execute(
                    "SELECT MIN(trade_date) AS d FROM bars_daily_raw WHERE asset_type = ?",
                    (btype,),
                ).fetchone()
                mx_row = conn.execute(
                    "SELECT MAX(trade_date) AS d FROM bars_daily_raw WHERE asset_type = ?",
                    (btype,),
                ).fetchone()
            except sqlite3.Error as exc:
                log.debug("unified_lake_bar_bounds_seek_failed", asset_type=btype, error=str(exc))
                continue
            if mn_row and mn_row["d"]:
                min_dates.append(str(mn_row["d"]))
            if mx_row and mx_row["d"]:
                max_dates.append(str(mx_row["d"]))
        return (min(min_dates) if min_dates else None, max(max_dates) if max_dates else None)

    def _compute_asset_coverage_summary(
        self,
        conn: sqlite3.Connection,
        catalog_bounds: dict[str, tuple[str | None, str | None]],
    ) -> list[dict[str, Any]]:
        """Group `dim_assets` counts & fast indexed date bounds into ordered coverage buckets."""
        try:
            dim_rows = conn.execute("""
                SELECT asset_type, exchange,
                       COUNT(*) AS cnt,
                       MIN(NULLIF(list_date, '')) AS min_list_date,
                       MIN(NULLIF(as_of_date, '')) AS min_as_of_date,
                       MAX(NULLIF(as_of_date, '')) AS max_as_of_date
                FROM dim_assets
                GROUP BY asset_type, exchange
                """).fetchall()
        except sqlite3.Error as exc:
            log.debug("unified_lake_asset_coverage_query_failed", error=str(exc))
            return []

        if not dim_rows:
            return []

        buckets: dict[str, dict[str, Any]] = {}
        for r in dim_rows:
            cnt = int(r["cnt"] or 0)
            if cnt <= 0:
                continue
            grp = self._classify_dim_asset_group(
                str(r["asset_type"] or ""), str(r["exchange"] or "")
            )
            entry = buckets.setdefault(
                grp,
                {
                    "count": 0,
                    "min_list_dates": [],
                    "min_as_of_dates": [],
                    "max_as_of_dates": [],
                },
            )
            entry["count"] += cnt
            if r["min_list_date"]:
                entry["min_list_dates"].append(str(r["min_list_date"])[:10])
            if r["min_as_of_date"]:
                entry["min_as_of_dates"].append(str(r["min_as_of_date"])[:10])
            if r["max_as_of_date"]:
                entry["max_as_of_dates"].append(str(r["max_as_of_date"])[:10])

        bar_type_map: dict[str, tuple[str, ...]] = {
            "a_shares": ("stock",),
            "csi_indices": ("benchmark", "index"),
            "cni_indices": ("benchmark", "index"),
            "cn_indices": ("benchmark", "index"),
            "sw_indices": ("sw1",),
            "etfs": ("etf",),
            "overseas": ("hk_stock", "us_stock", "global_index"),
            "derivatives": ("commodity", "futures"),
        }
        catalog_table_map: dict[str, str] = {
            "funds": "fund_records_pit",
            "bonds": "bond_daily_raw",
            "derivatives": "derivatives_daily_raw",
        }
        bar_bounds_cache: dict[tuple[str, ...], tuple[str | None, str | None]] = {}

        summary: list[dict[str, Any]] = []
        for key, asset_type_code, label in _ASSET_COVERAGE_GROUPS:
            bucket = buckets.get(key)
            if not bucket or bucket["count"] <= 0:
                continue
            min_candidates: list[str] = []
            max_candidates: list[str] = []

            bar_types = bar_type_map.get(key)
            if bar_types:
                if bar_types not in bar_bounds_cache:
                    bar_bounds_cache[bar_types] = self._bars_date_bounds_for_types(conn, bar_types)
                b_min, b_max = bar_bounds_cache[bar_types]
                if b_min:
                    min_candidates.append(b_min)
                if b_max:
                    max_candidates.append(b_max)

            cat_tbl = catalog_table_map.get(key)
            if cat_tbl and cat_tbl in catalog_bounds:
                c_min, c_max = catalog_bounds[cat_tbl]
                if c_min:
                    min_candidates.append(c_min)
                if c_max:
                    max_candidates.append(c_max)

            if not min_candidates:
                if bucket["min_list_dates"]:
                    min_candidates.append(min(bucket["min_list_dates"]))
                elif bucket["min_as_of_dates"]:
                    min_candidates.append(min(bucket["min_as_of_dates"]))
            if not max_candidates and bucket["max_as_of_dates"]:
                max_candidates.append(max(bucket["max_as_of_dates"]))

            summary.append(
                {
                    "key": key,
                    "asset_type": asset_type_code,
                    "label": label,
                    "count": bucket["count"],
                    "min_date": min(min_candidates) if min_candidates else None,
                    "max_date": max(max_candidates) if max_candidates else None,
                }
            )
        return summary

    def unified_lake_status_summary(
        self, *, include_disk_usage: bool = True
    ) -> dict[str, Any] | None:
        """Project live Option-A Unified Research Lake metadata into LocalStoreStatusData shape."""
        conn = self._get_lake_ro()
        if conn is None or self.lake_root is None:
            return None
        db_path = self.lake_root / "lake" / "research.sqlite3"
        try:
            wd = verify_workdisk_root(
                self.lake_root,
                require_workdisk=self.require_workdisk,
                use_cache=True,
            )
            workdisk_dict = wd.to_dict()
            workdisk_dict["manifest_store_id"] = "option_a_unified_lake_v2"
        except (LocalStoreError, OSError) as exc:
            log.warning(
                "unified_lake_workdisk_verify_failed",
                path=str(self.lake_root),
                error=str(exc),
            )
            workdisk_dict = {
                "root": str(self.lake_root),
                "exists": self.lake_root.exists(),
                "verified": True,
                "manifest_store_id": "option_a_unified_lake_v2",
            }

        datasets: list[dict[str, Any]] = []
        watermarks: list[dict[str, Any]] = []
        recent_runs: list[dict[str, Any]] = []
        catalog_bounds: dict[str, tuple[str | None, str | None]] = {}
        open_gaps_count = 0
        originals_summary: dict[str, Any] = {
            "count": 0,
            "raw_bytes": 0,
            "compressed_bytes": 0,
            "latest_raw_hash": None,
        }

        try:
            cat_rows = conn.execute("""
                SELECT table_name, datahub_domain, layer, pit_required, row_count,
                       min_date, max_date, description, schema_version, updated_at
                FROM data_catalog
                ORDER BY datahub_domain ASC, table_name ASC
                """).fetchall()
            cat_rows = sorted(
                cat_rows,
                key=lambda r: (
                    self._DATASET_DISPLAY_PRIORITY.get(str(r["table_name"]), 100),
                    str(r["table_name"]),
                ),
            )
            for r in cat_rows:
                tname = str(r["table_name"])
                layer = str(r["layer"] or "bronze")
                pit_req = int(r["pit_required"] or 0)
                updated_at = str(r["updated_at"] or "")
                catalog_bounds[tname] = (
                    str(r["min_date"])[:10] if r["min_date"] else None,
                    str(r["max_date"])[:10] if r["max_date"] else None,
                )
                datasets.append(
                    {
                        "dataset_id": tname,
                        "category": str(r["datahub_domain"] or "stock_data"),
                        "cadence": "daily",
                        "default_source": f"unified_lake/{layer}",
                        "adjustment": "dynamic_qfq" if tname == "bars_daily_raw" else "none",
                        "frequency": "daily",
                        "basis": "official_release" if pit_req else "vendor_native",
                        "partition_strategy": "unified_sqlite_wal",
                        "updated_at": updated_at or None,
                    }
                )
                row_cnt = int(r["row_count"] or 0)
                if row_cnt > 0 or r["max_date"]:
                    watermarks.append(
                        {
                            "dataset_id": tname,
                            "scope_key": "*",
                            "source": f"unified_lake/{layer}",
                            "watermark_date": r["max_date"],
                            "coverage_start": r["min_date"],
                            "coverage_end": r["max_date"],
                            "record_count": row_cnt,
                            "last_status": "ok",
                            "last_success_at": updated_at or None,
                            "updated_at": updated_at or None,
                        }
                    )

            # Append top dataset-level watermarks (skip per-stock rows to keep payload bounded)
            wm_rows = conn.execute("""
                SELECT dataset_key, last_date, row_count, status, updated_at, detail
                FROM sync_watermarks
                WHERE dataset_key NOT LIKE '%:%:%.%'
                ORDER BY updated_at DESC
                LIMIT 40
                """).fetchall()
            for r in wm_rows:
                dkey = str(r["dataset_key"])
                base_ds = dkey.split(":", 1)[0]
                scope_k = dkey.split(":", 1)[1] if ":" in dkey else "*"
                st_raw = str(r["status"] or "ok")
                watermarks.append(
                    {
                        "dataset_id": base_ds,
                        "scope_key": scope_k,
                        "source": "unified_lake",
                        "watermark_date": r["last_date"],
                        "coverage_end": r["last_date"],
                        "record_count": int(r["row_count"] or 0),
                        "last_status": (
                            "ok" if st_raw in {"ok", "succeeded", "completed"} else st_raw
                        ),
                        "last_error_message": (
                            None if st_raw in {"ok", "succeeded", "completed"} else r["detail"]
                        ),
                        "last_success_at": r["updated_at"],
                        "updated_at": r["updated_at"],
                    }
                )

            run_rows = conn.execute("""
                SELECT run_id, pipeline_name, mode, started_at, finished_at, status,
                       rows_read, rows_written, rows_quarantined, gaps_detected, gaps_resolved
                FROM sync_runs
                ORDER BY started_at DESC
                LIMIT 20
                """).fetchall()
            for r in run_rows:
                st_val = str(r["status"] or "succeeded")
                recent_runs.append(
                    {
                        "run_id": str(r["run_id"]),
                        "started_at": str(r["started_at"]),
                        "finished_at": r["finished_at"],
                        "status": "completed" if st_val == "succeeded" else st_val,
                        "mode": f"{r['mode']}:{r['pipeline_name']}",
                        "datasets_attempted": 1,
                        "datasets_succeeded": (
                            1 if st_val in {"succeeded", "completed", "ok"} else 0
                        ),
                        "datasets_degraded": 1 if st_val == "partial" else 0,
                        "records_inserted": int(r["rows_written"] or 0),
                    }
                )

            in_flight_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM sync_runs WHERE status = 'running'"
            ).fetchone()
            in_flight_tasks = int(in_flight_row["cnt"]) if in_flight_row is not None else 0

            gap_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM sync_gaps WHERE state = 'open'"
            ).fetchone()
            open_gaps_count = int(gap_row["cnt"]) if gap_row is not None else 0

            orig_row = conn.execute("""
                SELECT COUNT(*) AS cnt,
                       COALESCE(SUM(byte_size), 0) AS raw_bytes,
                       MAX(raw_hash) AS latest_hash
                FROM raw_originals
                """).fetchone()
            if orig_row is not None:
                originals_summary = {
                    "count": int(orig_row["cnt"] or 0),
                    "raw_bytes": int(orig_row["raw_bytes"] or 0),
                    "compressed_bytes": int(orig_row["raw_bytes"] or 0),
                    "latest_raw_hash": orig_row["latest_hash"],
                }
        except sqlite3.Error as exc:
            self._invalidate_lake_ro()
            log.debug("unified_lake_status_query_failed", error=str(exc))
            return None

        asset_coverage_summary = self._compute_asset_coverage_summary(conn, catalog_bounds)

        disk_usage: dict[str, int] = (
            self._compute_disk_usage_cached(db_path) if include_disk_usage else {}
        )

        scheduler_info = self._detect_external_pit_scheduler(
            self.lake_root,
            recent_runs,
            in_flight_tasks,
        )

        return {
            "storage_backend": "option_a_unified_lake",
            "workdisk": workdisk_dict,
            "initialized": True,
            "datasets": datasets,
            "watermarks": watermarks,
            "recent_runs": recent_runs,
            "open_gaps_count": open_gaps_count,
            "originals": originals_summary,
            "disk_usage": disk_usage,
            "asset_coverage_summary": asset_coverage_summary,
            "scheduler": scheduler_info,
        }

    def unified_lake_list_open_gaps(
        self,
        dataset_id: str,
        *,
        symbol: str | None = None,
        limit: int = 200,
    ) -> list[dict[str, Any]] | None:
        """Query open `sync_gaps` from Option-A Unified Lake for a registered table/dataset."""
        conn = self._get_lake_ro()
        if conn is None:
            return None
        try:
            known = conn.execute(
                "SELECT 1 FROM data_catalog WHERE table_name = ? LIMIT 1",
                (dataset_id,),
            ).fetchone()
            if known is None:
                in_gaps = conn.execute(
                    "SELECT 1 FROM sync_gaps WHERE dataset_key = ? LIMIT 1",
                    (dataset_id,),
                ).fetchone()
                if in_gaps is None:
                    return None
            clauses = ["state = 'open'", "(dataset_key = ? OR dataset_key LIKE ?)"]
            params: list[Any] = [dataset_id, f"{dataset_id}:%"]
            if symbol:
                clauses.append("symbol = ?")
                params.append(symbol)
            params.append(max(1, min(int(limit), 2000)))
            rows = conn.execute(
                f"""
                SELECT dataset_key, symbol, missing_date, reason, state,
                       detected_at, resolved_at, detail
                FROM sync_gaps
                WHERE {' AND '.join(clauses)}
                ORDER BY missing_date DESC, symbol ASC
                LIMIT ?
                """,
                params,
            ).fetchall()
            return [
                {
                    "dataset_id": str(r["dataset_key"]),
                    "scope_key": str(r["symbol"]),
                    "missing_date": str(r["missing_date"]),
                    "source": "unified_lake",
                    "state": str(r["state"]),
                    "detected_at": r["detected_at"],
                    "resolved_at": r["resolved_at"],
                    "detail": r["detail"] or r["reason"],
                }
                for r in rows
            ]
        except sqlite3.Error as exc:
            self._invalidate_lake_ro()
            log.debug("unified_lake_gaps_query_failed", error=str(exc))
            return None

    def _dim_assets_cache_key(self, db_path: Path) -> tuple[str, int, int, int, int]:
        """Return `(path, db_mtime_ns, db_size, wal_mtime_ns, wal_size)` for cache invalidation."""
        db_mtime_ns = 0
        db_size = 0
        wal_mtime_ns = 0
        wal_size = 0
        try:
            st = os.stat(db_path)
            db_mtime_ns = int(st.st_mtime_ns)
            db_size = int(st.st_size)
        except OSError as exc:
            log.debug("unified_lake_dim_assets_stat_failed", path=str(db_path), error=str(exc))
        wal_path = Path(f"{db_path}-wal")
        try:
            if wal_path.is_file():
                wst = os.stat(wal_path)
                wal_mtime_ns = int(wst.st_mtime_ns)
                wal_size = int(wst.st_size)
        except OSError as exc:
            log.debug("unified_lake_dim_assets_wal_stat_failed", path=str(wal_path), error=str(exc))
        return (str(db_path), db_mtime_ns, db_size, wal_mtime_ns, wal_size)

    def _load_dim_assets_search_index(self) -> dict[str, Any] | None:
        """Load or return the in-memory `dim_assets` prefix/code/name index."""
        db_path = self._lake_db_path()
        if db_path is None:
            return None
        cache_key = self._dim_assets_cache_key(db_path)
        lock = getattr(self, "_lake_conns_lock", _DISK_USAGE_FALLBACK_LOCK)
        with lock:
            cached = getattr(self, "_dim_assets_search_cache", None)
            if cached is not None and cached["key"] == cache_key:
                return cached

        conn = self._get_lake_ro()
        if conn is None:
            return None
        try:
            col_rows = conn.execute("PRAGMA table_info(dim_assets)").fetchall()
            existing_cols = {str(r["name"]) for r in col_rows}
            if not existing_cols or "symbol" not in existing_cols:
                return None
            desired_cols = (
                "symbol",
                "code",
                "name",
                "asset_type",
                "exchange",
                "board_type",
                "sector_sw1",
                "list_date",
            )
            select_exprs = [
                f'"{c}"' if c in existing_cols else f'NULL AS "{c}"' for c in desired_cols
            ]
            rows = conn.execute(
                f"SELECT {', '.join(select_exprs)} FROM dim_assets ORDER BY symbol ASC"
            ).fetchall()
        except sqlite3.Error as exc:
            self._invalidate_lake_ro()
            log.debug("unified_lake_dim_assets_load_failed", error=str(exc))
            return None

        entries: list[tuple[str, str, str, dict[str, Any]]] = []
        exact_code: dict[str, list[int]] = {}
        exact_name: dict[str, list[int]] = {}
        code_prefix: dict[str, list[int]] = {}
        name_prefix: dict[str, list[int]] = {}

        for row in rows:
            symbol = str(row["symbol"] or "").strip()
            if not symbol:
                continue
            code = str(row["code"] or "").strip()
            name = str(row["name"] or "").strip()
            rec: dict[str, Any] = {
                "symbol": symbol,
                "code": code,
                "name": name,
                "asset_type": str(row["asset_type"] or ""),
                "exchange": str(row["exchange"] or ""),
                "board_type": row["board_type"],
                "sector_sw1": row["sector_sw1"],
                "list_date": row["list_date"],
            }
            sym_l = symbol.lower()
            code_l = code.lower()
            name_l = name.lower()
            pos = len(entries)
            entries.append((sym_l, code_l, name_l, rec))

            exact_code.setdefault(sym_l, []).append(pos)
            if code_l and code_l != sym_l:
                exact_code.setdefault(code_l, []).append(pos)
            if name_l:
                exact_name.setdefault(name_l, []).append(pos)

            seen_code_pfx: set[str] = set()
            for token in (code_l, sym_l):
                if not token:
                    continue
                for n in range(1, min(4, len(token)) + 1):
                    pfx = token[:n]
                    if pfx not in seen_code_pfx:
                        seen_code_pfx.add(pfx)
                        code_prefix.setdefault(pfx, []).append(pos)

            if name_l:
                for n in range(1, min(2, len(name_l)) + 1):
                    name_prefix.setdefault(name_l[:n], []).append(pos)

        index_obj: dict[str, Any] = {
            "key": cache_key,
            "entries": entries,
            "exact_code": exact_code,
            "exact_name": exact_name,
            "code_prefix": code_prefix,
            "name_prefix": name_prefix,
            "query_cache": {},
        }
        with lock:
            self._dim_assets_search_cache = index_obj
        return index_obj

    def search_lake_assets_cached(
        self,
        query: str,
        limit: int = 20,
    ) -> list[dict[str, Any]]:
        """Sub-millisecond in-memory `dim_assets` prefix/code/name search cache.

        Auto-invalidated whenever `(db_mtime_ns, db_size)` (or WAL stat) changes so
        repeated searches run without repeated SQLite table scans.
        """
        q = str(query or "").strip().lower()
        if not q:
            return []
        clamped_limit = max(1, min(int(limit), 200))
        index_obj = self._load_dim_assets_search_index()
        if index_obj is None:
            return []

        lock = getattr(self, "_lake_conns_lock", _DISK_USAGE_FALLBACK_LOCK)
        q_cache_key = (q, clamped_limit)
        with lock:
            q_cache: dict[tuple[str, int], tuple[dict[str, Any], ...]] = index_obj["query_cache"]
            cached_hits = q_cache.get(q_cache_key)
            if cached_hits is not None:
                return [dict(item) for item in cached_hits]

        entries: list[tuple[str, str, str, dict[str, Any]]] = index_obj["entries"]
        exact_code: dict[str, list[int]] = index_obj["exact_code"]
        exact_name: dict[str, list[int]] = index_obj["exact_name"]
        code_prefix: dict[str, list[int]] = index_obj["code_prefix"]
        name_prefix: dict[str, list[int]] = index_obj["name_prefix"]

        matched_ids: list[int] = []
        seen: set[int] = set()

        def _append_idx(idx: int) -> bool:
            if idx in seen:
                return False
            seen.add(idx)
            matched_ids.append(idx)
            return len(matched_ids) >= clamped_limit

        # 1. Exact code / symbol match
        for idx in exact_code.get(q, ()):
            if _append_idx(idx):
                break

        # 2. Exact name match
        if len(matched_ids) < clamped_limit:
            for idx in exact_name.get(q, ()):
                if _append_idx(idx):
                    break

        # 3. Prefix match on code / symbol
        if len(matched_ids) < clamped_limit:
            bucket = code_prefix.get(q[: min(len(q), 4)], ())
            for idx in bucket:
                sym_l, code_l, _, _ = entries[idx]
                if (code_l.startswith(q) or sym_l.startswith(q)) and _append_idx(idx):
                    break

        # 4. Prefix match on name
        if len(matched_ids) < clamped_limit:
            bucket = name_prefix.get(q[: min(len(q), 2)], ())
            for idx in bucket:
                if entries[idx][2].startswith(q) and _append_idx(idx):
                    break

        # 5. Substring match fallback when prefix hits are fewer than limit
        if len(matched_ids) < clamped_limit:
            for idx, (sym_l, code_l, name_l, _) in enumerate(entries):
                if idx in seen:
                    continue
                if (q in name_l or q in code_l or q in sym_l) and _append_idx(idx):
                    break

        result_tuple = tuple(entries[idx][3] for idx in matched_ids)
        with lock:
            q_cache = index_obj["query_cache"]
            if len(q_cache) >= _DIM_ASSETS_QUERY_CACHE_MAX:
                q_cache.clear()
            q_cache[q_cache_key] = result_tuple
        return [dict(item) for item in result_tuple]

    @staticmethod
    def _json_safe_cell(val: Any) -> Any:
        if val is None or isinstance(val, (bool, int, str)):
            return val
        if isinstance(val, float):
            return val if math.isfinite(val) else None
        if isinstance(val, (bytes, bytearray, memoryview)):
            raw = bytes(val)
            preview = raw[:32].hex()
            return f"0x{preview}..." if len(raw) > 32 else f"0x{preview}"
        return str(val)

    def unified_lake_preview_table(
        self,
        dataset_id: str,
        limit: int = 10,
    ) -> dict[str, Any] | None:
        """Return a bounded read-only row sample for a `data_catalog`-whitelisted table.

        Strictly validates `dataset_id` against `data_catalog` + `sqlite_master` using
        parameterized lookup and identifier allowlist regex (SQL-injection-proof), clamps
        `1 <= limit <= 20`, and uses only the RO SQLite connection.
        """
        clamped_limit = max(_PREVIEW_LIMIT_MIN, min(int(limit), _PREVIEW_LIMIT_MAX))
        raw_id = str(dataset_id or "").strip()
        if not raw_id or not _SAFE_SQL_IDENT_RE.fullmatch(raw_id):
            return None

        conn = self._get_lake_ro()
        if conn is None:
            return None

        try:
            cat_row = conn.execute(
                "SELECT table_name, row_count FROM data_catalog WHERE table_name = ? LIMIT 1",
                (raw_id,),
            ).fetchone()
            if cat_row is None:
                return None

            canonical_table = str(cat_row["table_name"] or "").strip()
            if not _SAFE_SQL_IDENT_RE.fullmatch(canonical_table):
                return None

            tbl_exists = conn.execute(
                "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ? LIMIT 1",
                (canonical_table,),
            ).fetchone()
            if tbl_exists is None:
                return None

            col_rows = conn.execute(f'PRAGMA table_info("{canonical_table}")').fetchall()
            columns = [
                str(r["name"]) for r in col_rows if _SAFE_SQL_IDENT_RE.fullmatch(str(r["name"]))
            ]
            if not columns:
                return {
                    "dataset_id": canonical_table,
                    "columns": [],
                    "rows": [],
                    "total_count": int(cat_row["row_count"] or 0),
                    "sampled_count": 0,
                }

            col_set = set(columns)
            order_col: str | None = None
            for cand in _PREVIEW_FALLBACK_ORDER_COLS:
                if cand in col_set:
                    order_col = cand
                    break

            col_sql = ", ".join(f'"{c}"' for c in columns)
            try:
                if order_col is not None:
                    sample_rows = conn.execute(
                        f'SELECT {col_sql} FROM "{canonical_table}" '
                        f'ORDER BY "{order_col}" DESC, rowid DESC LIMIT ?',
                        (clamped_limit,),
                    ).fetchall()
                else:
                    sample_rows = conn.execute(
                        f'SELECT {col_sql} FROM "{canonical_table}" ORDER BY rowid DESC LIMIT ?',
                        (clamped_limit,),
                    ).fetchall()
            except sqlite3.OperationalError:
                # Fallback for WITHOUT ROWID tables
                if order_col is not None:
                    sample_rows = conn.execute(
                        f'SELECT {col_sql} FROM "{canonical_table}" '
                        f'ORDER BY "{order_col}" DESC LIMIT ?',
                        (clamped_limit,),
                    ).fetchall()
                else:
                    sample_rows = conn.execute(
                        f'SELECT {col_sql} FROM "{canonical_table}" LIMIT ?',
                        (clamped_limit,),
                    ).fetchall()

            out_rows = [
                {col: self._json_safe_cell(row[col]) for col in columns} for row in sample_rows
            ]

            cat_count = int(cat_row["row_count"] or 0)
            if cat_count >= len(out_rows) and (cat_count > 0 or not out_rows):
                total_count = cat_count
            else:
                cnt_row = conn.execute(
                    f'SELECT COUNT(*) AS cnt FROM "{canonical_table}"'
                ).fetchone()
                total_count = int(cnt_row["cnt"]) if cnt_row is not None else len(out_rows)

            return {
                "dataset_id": canonical_table,
                "columns": columns,
                "rows": out_rows,
                "total_count": total_count,
                "sampled_count": len(out_rows),
            }
        except sqlite3.Error as exc:
            self._invalidate_lake_ro()
            log.debug("unified_lake_preview_query_failed", dataset_id=raw_id, error=str(exc))
            return None
