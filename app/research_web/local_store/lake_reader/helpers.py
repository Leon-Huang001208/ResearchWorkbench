"""Shared constants, normalization helpers, and pure-stdlib adjustment math for UnifiedLakeReader."""

from __future__ import annotations

import bisect
import math
import re
import sqlite3
import threading
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from core import lake_common as _lake_common
from core.observability import get_logger

from ...datahub import providers
from ...datahub.contracts import BusinessQuery, is_concrete_source
from ...datahub.providers_public_phase2 import resolve_global_commodity
from ...runtime_telemetry import get_request_id

log = get_logger(__name__)

DEFAULT_SLOW_LAKE_QUERY_MS: float = 200.0


def log_slow_lake_query(
    op: str,
    elapsed_ms: float,
    threshold_ms: float = DEFAULT_SLOW_LAKE_QUERY_MS,
    **ctx: Any,
) -> bool:
    """Emit a structured warning when a lake SQL/read operation exceeds `threshold_ms` (default 200ms)."""
    try:
        elapsed = float(elapsed_ms)
        threshold = float(threshold_ms)
    except (TypeError, ValueError):
        return False
    if not math.isfinite(elapsed) or not math.isfinite(threshold) or elapsed < threshold:
        return False

    safe_ctx: dict[str, Any] = {}
    for key, val in ctx.items():
        if val is None or isinstance(val, (bool, int, str)):
            safe_ctx[key] = val
        elif isinstance(val, float):
            safe_ctx[key] = round(val, 4) if math.isfinite(val) else None
        else:
            safe_ctx[key] = str(val)[:200]
    rid = get_request_id()
    if rid and "request_id" not in safe_ctx:
        safe_ctx["request_id"] = rid
    log.warning(
        "lake_slow_query",
        op=str(op or "unknown"),
        elapsed_ms=round(elapsed, 2),
        threshold_ms=round(threshold, 2),
        **safe_ctx,
    )
    return True


_LAKE_SOURCE_TO_DATAHUB = _lake_common.LAKE_SOURCE_TO_DATAHUB
apply_sqlite_perf_pragmas = _lake_common.apply_sqlite_perf_pragmas

_DISK_USAGE_CACHE_TTL_SECONDS: float = 60.0
_METADATA_CACHE_TTL_SECONDS: float = 10.0
_DISK_USAGE_FALLBACK_LOCK = threading.Lock()
_BATCH_SQL_CHUNK_SIZE: int = 400
_DIM_ASSETS_QUERY_CACHE_MAX: int = 256
_PREVIEW_LIMIT_MIN: int = 1
_PREVIEW_LIMIT_MAX: int = 20
_SAFE_SQL_IDENT_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_]*$")
_ISO_DATE_LIKE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}(?:[T ]\d{2}:\d{2}(?::\d{2})?.*)?$")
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

_DATE_COLUMN_NAMES = frozenset(
    {
        "date",
        "trade_date",
        "business_date",
        "stat_date",
        "as_of_date",
        "list_date",
        "delist_date",
        "ex_div_date",
        "event_date",
        "missing_date",
        "last_date",
        "min_date",
        "max_date",
        "prev_trade_date",
        "next_trade_date",
        "available_at",
        "updated_at",
        "started_at",
        "finished_at",
        "detected_at",
        "resolved_at",
        "ingested_at",
        "quarantined_at",
        "bar_ts",
    }
)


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


def _infer_preview_column_types(
    col_types_raw: dict[str, str],
    columns: Sequence[str],
    sample_rows: Sequence[dict[str, Any]],
) -> dict[str, str]:
    """Classify each preview column into `'number' | 'date' | 'text'` for Warehouse preview badges."""
    out: dict[str, str] = {}
    for col in columns:
        decl = str(col_types_raw.get(col, "") or "").strip().upper()
        if any(tok in decl for tok in ("INT", "REAL", "FLOA", "DOUB", "NUM", "DEC")):
            out[col] = "number"
            continue

        col_lower = col.lower()
        non_null_vals = [r.get(col) for r in sample_rows if r.get(col) is not None]
        if (col_lower in _DATE_COLUMN_NAMES or col_lower.endswith(("_date", "_at", "_ts"))) and (
            not non_null_vals
            or all(
                isinstance(v, str) and bool(_ISO_DATE_LIKE_RE.match(v.strip()))
                for v in non_null_vals
            )
        ):
            out[col] = "date"
            continue

        if non_null_vals:
            if all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in non_null_vals):
                out[col] = "number"
                continue
            if all(
                isinstance(v, str) and bool(_ISO_DATE_LIKE_RE.match(v.strip()))
                for v in non_null_vals
            ):
                out[col] = "date"
                continue
        out[col] = "text"
    return out
