"""Read-only WorkDisk PIT lake M5 ETF auto-backtest planner & dry-run engine.

Strict safety invariants:
- Reads the PIT lake strictly read-only via `WorkDiskAccountVerifier._open_lake_ro()`,
  which routes through `app.research_web.datahub.pit_facade` and enforces WorkDisk APFS
  VolumeUUID `2BC466D2-FD62-4395-86AC-45CFF653BC51` (zero direct `pit_lake` / `market_store` /
  `research_engine` imports).
- Derives `listed_at = MIN(trade_date)` from `bars_daily_raw` (since `dim_assets.list_date` is NULL).
- Never fabricates fills on unlisted, suspended, or limit-locked dates; emits honest restricted
  events so `backtest.py` records the exact restriction reason.
- Split-safe dividend detection: prefers authoritative `adjustment_factors.div_cash_ps`, otherwise
  uses `fund_records_pit` `acc_nav - unit_nav` ONLY when the series is provably unsplit
  (`acc_nav >= unit_nav`, zero negative drops, unit slope ~1.0). Split-ambiguous ETFs such as
  `510880.SH` (historical reverse split) NEVER get corrupted into fake dividends and instead
  emit an explicit dividend gap.
- Only populates `mark.index_return` when PIT `index_daily_bars` has exact benchmark rows for both
  endpoints; otherwise leaves it omitted so `backtest.py` emits an honest `缺少指数全收益` gap.
- When `bind_pit_replay_receipt=True`, binds a tamper-evident `source="pit_lake_replay"` receipt
  usable ONLY for M5 `backtest` (strictly rejected by M6 `event`/`reconcile`).
"""

from __future__ import annotations

import math
import sqlite3
from calendar import monthrange
from datetime import date
from decimal import Decimal
from typing import Any

from core.observability import get_logger

from ..store import StoreError
from . import backtest, ledger
from .account_verifier import (
    WorkDiskAccountVerifier,
    _normalize_date_str,
    _ref_id,
    _safe_segment,
    _table_exists,
    build_default_account_verifier,
    write_pit_replay_receipt_json,
)
from .contracts import digest, now

log = get_logger(__name__)

_PRIORITY_ETFS: tuple[str, ...] = (
    "510880.SH",
    "515080.SH",
    "512890.SH",
    "513530.SH",
    "510300.SH",
    "510500.SH",
    "159915.SZ",
    "511010.SH",
    "518880.SH",
)
_DEFAULT_LOT = 100
_DEFAULT_CURRENCY = "CNY"
_MAX_EVENTS = 1500
_MAX_VEHICLE_LIMIT = 200
_MAX_COMPARE_SYMBOLS = 5
_MIN_CAGR_DAYS = 30
_LIMIT_LOCK_PCT = 9.9


def _resolve_verifier(
    store: Any, verifier: WorkDiskAccountVerifier | None = None
) -> WorkDiskAccountVerifier:
    if verifier is not None:
        return verifier
    attached = getattr(store, "rsi_verify_account", None)
    if isinstance(attached, WorkDiskAccountVerifier):
        return attached
    return build_default_account_verifier(store)


def _month_end_date(period: str) -> date:
    year = int(period[:4])
    month = int(period[5:7])
    return date(year, month, monthrange(year, month)[1])


def _next_month_end_date(period: str) -> date:
    year = int(period[:4])
    month = int(period[5:7])
    if month == 12:
        year += 1
        month = 1
    else:
        month += 1
    return date(year, month, monthrange(year, month)[1])


def _dec(value: Any) -> Decimal:
    return Decimal(str(value))


def _round6(value: Decimal) -> float:
    return float(round(value, 6))


def _round8(value: Decimal) -> float:
    return float(round(value, 8))


def _quantize_signal_target(value: Any) -> Any:
    """Defensive 6-decimal quantization for valid [0, 1] signal weights before ledger posting.

    Leaves out-of-range or non-finite values untouched so `ledger.amount()` still fails closed.
    """
    if (
        isinstance(value, (int, float))
        and not isinstance(value, bool)
        and math.isfinite(value)
        and 0.0 <= float(value) <= 1.0
    ):
        return round(float(value), 6)
    return value


# ----------------------------------------------------------------------
# Vehicle discovery (GET /{draft_id}/rsi/backtest/vehicles)
# ----------------------------------------------------------------------


def list_backtest_vehicles(
    store: Any,
    *,
    q: str = "",
    limit: int = 50,
    verifier: WorkDiskAccountVerifier | None = None,
) -> dict[str, Any]:
    """Discover tradable ETFs from the read-only WorkDisk PIT lake."""
    resolved_verifier = _resolve_verifier(store, verifier)
    conn = resolved_verifier._open_lake_ro()
    if conn is None:
        return {"pit_available": False, "items": []}

    clamped_limit = max(1, min(int(limit), _MAX_VEHICLE_LIMIT))
    q_clean = str(q or "").strip().lower()
    priority_rank = {sym: idx for idx, sym in enumerate(_PRIORITY_ETFS)}

    try:
        if not _table_exists(conn, "bars_daily_raw"):
            return {"pit_available": False, "items": []}

        has_dim = _table_exists(conn, "dim_assets")
        has_nav = _table_exists(conn, "fund_records_pit")

        candidates: list[tuple[str, str]] = []
        seen: set[str] = set()

        if has_dim:
            total_row = conn.execute(
                "SELECT COUNT(*) AS cnt FROM dim_assets WHERE lower(asset_type) = 'etf'"
            ).fetchone()
            total_etfs = int(total_row["cnt"]) if total_row else 0

            if total_etfs <= 250:
                rows = conn.execute(
                    "SELECT symbol, COALESCE(name, symbol) AS name FROM dim_assets "
                    "WHERE lower(asset_type) = 'etf' ORDER BY symbol ASC"
                ).fetchall()
            elif q_clean:
                like = f"%{q_clean}%"
                rows = conn.execute(
                    "SELECT symbol, COALESCE(name, symbol) AS name FROM dim_assets "
                    "WHERE lower(asset_type) = 'etf' "
                    "  AND (lower(symbol) LIKE ? OR lower(COALESCE(name, '')) LIKE ?) "
                    "ORDER BY symbol ASC LIMIT ?",
                    (like, like, clamped_limit * 2),
                ).fetchall()
            else:
                placeholders = ",".join("?" for _ in _PRIORITY_ETFS)
                rows = conn.execute(
                    f"SELECT symbol, COALESCE(name, symbol) AS name FROM dim_assets "
                    f"WHERE lower(asset_type) = 'etf' "
                    f"  AND (symbol IN ({placeholders}) OR COALESCE(name, '') LIKE '%红利%') "
                    f"ORDER BY symbol ASC",
                    _PRIORITY_ETFS,
                ).fetchall()

            for row in rows:
                sym = str(row["symbol"] or "").strip()
                if not sym or sym in seen:
                    continue
                if (
                    q_clean
                    and q_clean not in sym.lower()
                    and q_clean not in str(row["name"] or "").lower()
                ):
                    continue
                seen.add(sym)
                candidates.append((sym, str(row["name"] or sym)))
        else:
            rows = conn.execute(
                "SELECT DISTINCT symbol FROM bars_daily_raw WHERE lower(asset_type) = 'etf' "
                "ORDER BY symbol ASC LIMIT ?",
                (clamped_limit * 2,),
            ).fetchall()
            for row in rows:
                sym = str(row["symbol"] or "").strip()
                if not sym or sym in seen:
                    continue
                if q_clean and q_clean not in sym.lower():
                    continue
                seen.add(sym)
                candidates.append((sym, sym))

        items: list[dict[str, Any]] = []
        for sym, name in candidates:
            bar_row = conn.execute(
                "SELECT COUNT(*) AS cnt, MIN(trade_date) AS bar_start, MAX(trade_date) AS bar_end "
                "FROM bars_daily_raw WHERE symbol = ? AND close IS NOT NULL",
                (sym,),
            ).fetchone()
            bar_count = int(bar_row["cnt"]) if bar_row and bar_row["cnt"] else 0
            if bar_count <= 0:
                continue
            bar_start = str(bar_row["bar_start"])
            bar_end = str(bar_row["bar_end"])

            nav_count = 0
            if has_nav:
                nav_row = conn.execute(
                    "SELECT COUNT(*) AS cnt FROM fund_records_pit "
                    "WHERE symbol = ? AND unit_nav IS NOT NULL",
                    (sym,),
                ).fetchone()
                nav_count = int(nav_row["cnt"]) if nav_row and nav_row["cnt"] else 0

            items.append(
                {
                    "symbol": sym,
                    "name": name,
                    "listed_at": bar_start,
                    "bar_count": bar_count,
                    "bar_start": bar_start,
                    "bar_end": bar_end,
                    "nav_count": nav_count,
                    "lot": _DEFAULT_LOT,
                    "currency": _DEFAULT_CURRENCY,
                }
            )

        items.sort(
            key=lambda item: (
                0 if item["symbol"] in priority_rank else 1,
                priority_rank.get(item["symbol"], 9999),
                -item["bar_count"],
                item["symbol"],
            )
        )
        return {"pit_available": True, "items": items[:clamped_limit]}
    except sqlite3.Error as exc:
        log.warning("rsi_backtest_vehicles_query_failed", error_type=type(exc).__name__)
        return {"pit_available": False, "items": []}
    finally:
        conn.close()


# ----------------------------------------------------------------------
# PIT lake series readers (strictly read-only, zero look-ahead)
# ----------------------------------------------------------------------


def _load_symbol_bars(
    conn: sqlite3.Connection, symbol: str, as_of_date: date
) -> dict[str, dict[str, Any]]:
    cols = {r[1] for r in conn.execute("PRAGMA table_info(bars_daily_raw)").fetchall()}
    pct_expr = "pct_chg" if "pct_chg" in cols else "NULL AS pct_chg"
    rows = conn.execute(
        f"""
        SELECT trade_date, open, high, low, close, volume, {pct_expr}, available_at, source
        FROM bars_daily_raw
        WHERE symbol = ?
          AND trade_date <= ?
          AND (available_at IS NULL OR substr(available_at, 1, 10) <= ?)
        ORDER BY trade_date ASC, available_at ASC
        """,
        (symbol, as_of_date.isoformat(), as_of_date.isoformat()),
    ).fetchall()
    bars: dict[str, dict[str, Any]] = {}
    for row in rows:
        td = _normalize_date_str(str(row["trade_date"]))
        if not td:
            continue
        avail = row["available_at"]
        if avail:
            av = _normalize_date_str(str(avail)[:10])
            if av is None or date.fromisoformat(av) > as_of_date:
                continue
        bars[td] = {
            "trade_date": td,
            "open": row["open"],
            "high": row["high"],
            "low": row["low"],
            "close": row["close"],
            "volume": row["volume"],
            "pct_chg": row["pct_chg"],
            "source": str(row["source"] or "bars_daily_raw"),
        }
    return bars


def _load_symbol_navs(
    conn: sqlite3.Connection, symbol: str, as_of_date: date
) -> dict[str, dict[str, Any]]:
    if not _table_exists(conn, "fund_records_pit"):
        return {}
    rows = conn.execute(
        """
        SELECT business_date, unit_nav, acc_nav, available_at, source
        FROM fund_records_pit
        WHERE symbol = ?
          AND business_date <= ?
          AND unit_nav IS NOT NULL
          AND (available_at IS NULL OR substr(available_at, 1, 10) <= ?)
        ORDER BY business_date ASC, available_at ASC
        """,
        (symbol, as_of_date.isoformat(), as_of_date.isoformat()),
    ).fetchall()
    navs: dict[str, dict[str, Any]] = {}
    for row in rows:
        bd = _normalize_date_str(str(row["business_date"]))
        if not bd:
            continue
        avail = row["available_at"]
        if avail:
            av = _normalize_date_str(str(avail)[:10])
            if av is None or date.fromisoformat(av) > as_of_date:
                continue
        navs[bd] = {
            "business_date": bd,
            "unit_nav": row["unit_nav"],
            "acc_nav": row["acc_nav"],
            "source": str(row["source"] or "fund_records_pit"),
        }
    return navs


def _load_trading_calendar(conn: sqlite3.Connection, start_date: str, end_date: str) -> list[str]:
    if not _table_exists(conn, "trading_calendar"):
        return []
    rows = conn.execute(
        """
        SELECT trade_date FROM trading_calendar
        WHERE (market = 'CN' OR market IS NULL)
          AND is_trading_day = 1
          AND trade_date >= ?
          AND trade_date <= ?
        ORDER BY trade_date ASC
        """,
        (start_date, end_date),
    ).fetchall()
    return [str(r["trade_date"]) for r in rows if _normalize_date_str(str(r["trade_date"]))]


def _load_index_closes(
    conn: sqlite3.Connection, index_symbol: str, as_of_date: date
) -> dict[str, tuple[float, str]]:
    """Load exact-symbol PIT index closes strictly read-only. Never cross-substitutes."""
    if not index_symbol or not _table_exists(conn, "index_daily_bars"):
        return {}
    rows = conn.execute(
        """
        SELECT trade_date, close, available_at, source
        FROM index_daily_bars
        WHERE symbol = ?
          AND close IS NOT NULL
          AND trade_date <= ?
          AND (available_at IS NULL OR substr(available_at, 1, 10) <= ?)
        ORDER BY trade_date ASC, available_at ASC
        """,
        (index_symbol, as_of_date.isoformat(), as_of_date.isoformat()),
    ).fetchall()
    result: dict[str, tuple[float, str]] = {}
    for row in rows:
        td = _normalize_date_str(str(row["trade_date"]))
        if not td:
            continue
        avail = row["available_at"]
        if avail:
            av = _normalize_date_str(str(avail)[:10])
            if av is None or date.fromisoformat(av) > as_of_date:
                continue
        val = row["close"]
        if isinstance(val, (int, float)) and math.isfinite(val) and val > 0:
            result[td] = (float(val), str(row["source"] or "index_daily_bars"))
    return result


def detect_split_safe_dividends(
    conn: sqlite3.Connection,
    symbol: str,
    navs: dict[str, dict[str, Any]],
    *,
    start_date: str,
    end_date: str,
    as_of_date: date,
) -> tuple[dict[str, float], str, list[dict[str, Any]]]:
    """Detect verified cash dividends per share without fabricating on split-ambiguous ETFs.

    Returns `(dividends_by_date, mode, gaps)`.
    """
    # 1. Prefer authoritative `adjustment_factors.div_cash_ps` whenever available.
    if _table_exists(conn, "adjustment_factors"):
        cols = {r[1] for r in conn.execute("PRAGMA table_info(adjustment_factors)").fetchall()}
        if "div_cash_ps" in cols:
            date_col = (
                "COALESCE(NULLIF(ex_div_date, ''), trade_date)"
                if "ex_div_date" in cols
                else "trade_date"
            )
            avail_filter = (
                "AND (available_at IS NULL OR substr(available_at, 1, 10) <= ?)"
                if "available_at" in cols
                else ""
            )
            params: list[Any] = [symbol]
            if avail_filter:
                params.append(as_of_date.isoformat())
            rows = conn.execute(
                f"""
                SELECT {date_col} AS ex_date, div_cash_ps
                FROM adjustment_factors
                WHERE symbol = ?
                  AND div_cash_ps IS NOT NULL
                  AND div_cash_ps > 0
                  {avail_filter}
                ORDER BY ex_date ASC
                """,
                params,
            ).fetchall()
            if rows:
                divs: dict[str, float] = {}
                for row in rows:
                    ex_dt = _normalize_date_str(str(row["ex_date"] or ""))
                    val = row["div_cash_ps"]
                    if (
                        ex_dt
                        and start_date <= ex_dt <= end_date
                        and isinstance(val, (int, float))
                        and math.isfinite(val)
                        and val > 0
                    ):
                        divs[ex_dt] = _round6(_dec(val))
                return divs, "adjustment_factors", []

    # 2. Fallback to split-safe `fund_records_pit` (acc_nav - unit_nav) ONLY if provably unsplit.
    paired: list[tuple[str, float, float]] = []
    for bd in sorted(navs):
        row = navs[bd]
        u = row.get("unit_nav")
        a = row.get("acc_nav")
        if (
            isinstance(u, (int, float))
            and isinstance(a, (int, float))
            and math.isfinite(u)
            and math.isfinite(a)
            and u > 0
            and a > 0
        ):
            paired.append((bd, float(u), float(a)))

    if len(paired) < 2:
        return (
            {},
            "no_nav_records",
            [
                ledger.gap(
                    "已核对基金净值与复权表",
                    f"{symbol} 缺少足够的历史净值与复权分红记录",
                    "回测未计入现金分红，结果偏保守；未伪造分红流水",
                    "补齐 adjustment_factors 或 fund_records_pit 净值记录后重算",
                )
            ],
        )

    # Check split safety over the entire observed history up to `as_of_date`:
    # An unsplit ETF satisfies `acc_nav = unit_nav + cumulative_dividends`, so:
    # (a) `acc_nav >= unit_nav - 0.0005` on every date;
    # (b) `d(acc_nav - unit_nav) >= -0.001` on every consecutive day (monotone non-decreasing);
    # (c) On normal non-ex-div days (`|du| >= 0.01` and `|dd| <= 0.005`), slope `da / du ≈ 1.0`.
    split_ambiguous = False
    abnormal_slope_days = 0
    slope_checked_days = 0
    candidate_jumps: list[tuple[str, float, float]] = []

    prev_u = paired[0][1]
    prev_a = paired[0][2]
    if prev_a < prev_u - 0.0005:
        split_ambiguous = True

    for bd, u, a in paired[1:]:
        if a < u - 0.0005:
            split_ambiguous = True
            break
        du = u - prev_u
        da = a - prev_a
        dd = (a - u) - (prev_a - prev_u)
        if dd < -0.001:
            split_ambiguous = True
            break
        if abs(du) >= 0.01 and abs(dd) <= 0.005:
            slope_checked_days += 1
            if abs((da / du) - 1.0) > 0.05:
                abnormal_slope_days += 1
        elif dd > 0.001:
            # Ex-dividend jump candidate; verify it is not an absurd fraction of unit_nav.
            if dd >= u * 0.5:
                split_ambiguous = True
                break
            candidate_jumps.append((bd, dd, u))
        prev_u, prev_a = u, a

    if (
        not split_ambiguous
        and slope_checked_days >= 5
        and abnormal_slope_days / slope_checked_days > 0.05
    ):
        split_ambiguous = True

    if split_ambiguous:
        return (
            {},
            "split_ambiguous",
            [
                ledger.gap(
                    "已核对基金净值与复权表",
                    f"{symbol} 存在历史拆分/合股（acc_nav < unit_nav 或净值斜率偏离 1）且缺少 adjustment_factors 权威分红记录，无法从净值差无损反推每股分红",
                    "回测未计入现金分红，结果偏保守；未伪造分红流水",
                    "在 adjustment_factors 补齐权威 div_cash_ps/split_ratio 记录或由对账单提供真实分红流水后重算",
                )
            ],
        )

    divs_in_range: dict[str, float] = {}
    for bd, dd, _ in candidate_jumps:
        if start_date <= bd <= end_date:
            divs_in_range[bd] = _round6(_dec(dd))
    return divs_in_range, "nav_diff_clean", []


# ----------------------------------------------------------------------
# Auto-ETF backtest plan builder (POST /{draft_id}/rsi/backtest/plan)
# ----------------------------------------------------------------------


def _lookup_prev_or_on_index_close(
    index_closes: dict[str, tuple[float, str]], target_date: str
) -> tuple[str, float, str] | None:
    if target_date in index_closes:
        val, src = index_closes[target_date]
        return target_date, val, src
    earlier = [d for d in index_closes if d <= target_date]
    if not earlier:
        return None
    best = max(earlier)
    val, src = index_closes[best]
    return best, val, src


def build_etf_backtest_plan(
    store: Any,
    owner: str,
    draft_id: str,
    *,
    decision_id: str,
    symbol: str,
    account_id: str,
    initial_cash: float = 100000.0,
    fee_bps: float = 1.0,
    slippage_bps: float = 2.0,
    fill_price_basis: str = "open",
    include_dividends: bool = True,
    bind_pit_replay_receipt: bool = False,
    periods_filter: list[str] | None = None,
    as_of_now: str | None = None,
    verifier: WorkDiskAccountVerifier | None = None,
) -> dict[str, Any]:
    """Build a deterministic, PIT-verified M5 ETF backtest plan + dry-run preview."""
    if (
        not isinstance(owner, str)
        or not owner.strip()
        or owner in ("local_primary", "__unidentified_tenant__")
    ):
        raise StoreError("构建真实回测方案需要已核实的独立账号", "upload_identity_required", 403)

    clean_symbol = ledger.identifier(symbol)
    clean_account = _safe_segment(account_id)
    if not clean_account:
        raise StoreError("账户编号格式无效", "rsi_account_invalid", 422)
    if fill_price_basis not in ("open", "close"):
        raise StoreError("成交价基准仅支持 open 或 close", "rsi_account_invalid", 422)

    cash_dec = ledger.amount(initial_cash, positive=True)
    fee_bps_dec = ledger.amount(fee_bps)
    slip_bps_dec = ledger.amount(slippage_bps)
    if fee_bps_dec > Decimal(500) or slip_bps_dec > Decimal(500):
        raise StoreError("费率或滑点超出合理范围（0~500 bps）", "rsi_account_invalid", 422)

    # 1. Load draft snapshot and validate approved decision via `backtest._review`.
    from ..research_drafts import ResearchDrafts
    from .service import Research

    drafts = ResearchDrafts(store, owner)
    research = Research(drafts)
    with store.write_lock:
        snapshot = research._snapshot(owner, draft_id)
    if "reason" in snapshot.draft:
        raise StoreError("材料不可读", snapshot.draft["reason"], 403)

    current_now = as_of_now or now()
    today = ledger.instant(current_now).date()

    review_ctx = {
        "owner": owner,
        "actor": owner,
        "mode": snapshot.mode,
        "now": current_now,
        "records": snapshot.records,
    }
    version, approved_periods = backtest._review({"decision_id": decision_id}, review_ctx)
    run_record = ledger.record(review_ctx, version, "reproduce")["result"]
    benchmark_symbol = str((run_record.get("parameters") or {}).get("market") or "").strip()

    if periods_filter is not None:
        if not isinstance(periods_filter, list) or not periods_filter:
            raise StoreError("指定回测期列表不能为空", "rsi_account_invalid", 422)
        approved_by_period = {row["period"]: row for row in approved_periods}
        selected_periods = []
        seen_p: set[str] = set()
        for p in periods_filter:
            if not isinstance(p, str) or p not in approved_by_period or p in seen_p:
                raise StoreError(f"回测期 {p} 不在获批复现周期内或重复", "rsi_account_invalid", 422)
            seen_p.add(p)
            selected_periods.append(approved_by_period[p])
        selected_periods.sort(key=lambda r: r["period"])
    else:
        selected_periods = sorted(approved_periods, key=lambda r: r["period"])

    # Filter out any period whose UTC calendar month-end is in the future relative to `today`.
    eligible_periods = [row for row in selected_periods if _month_end_date(row["period"]) <= today]
    if not eligible_periods:
        raise StoreError("当前时点没有已生效的获批决策期可供回测", "rsi_account_invalid", 409)

    # 2. Open read-only PIT lake and load bars, NAVs, calendar, and optional benchmark closes.
    resolved_verifier = _resolve_verifier(store, verifier)
    conn = resolved_verifier._open_lake_ro()
    if conn is None:
        raise StoreError("WorkDisk PIT 湖当前不可用或未通过卷校验", "pit_lake_unavailable", 503)

    extra_gaps: list[dict[str, Any]] = []
    pit_refs: list[str] = []

    try:
        if not _table_exists(conn, "bars_daily_raw"):
            raise StoreError("PIT 湖缺少日线行情表 bars_daily_raw", "pit_lake_unavailable", 503)

        # Symbol metadata & listed_at = MIN(trade_date)
        asset_name = clean_symbol
        if _table_exists(conn, "dim_assets"):
            drow = conn.execute(
                "SELECT name, asset_type FROM dim_assets WHERE symbol = ? LIMIT 1",
                (clean_symbol,),
            ).fetchone()
            if drow is not None and drow["name"]:
                asset_name = str(drow["name"])

        bars = _load_symbol_bars(conn, clean_symbol, today)
        if not bars:
            raise StoreError(
                f"PIT 湖未找到载体 {clean_symbol} 的历史日线", "vehicle_not_found", 404
            )

        listed_at = min(bars.keys())
        navs = _load_symbol_navs(conn, clean_symbol, today)

        first_signal_date = _month_end_date(eligible_periods[0]["period"])
        final_horizon = min(today, _next_month_end_date(eligible_periods[-1]["period"]))

        cal_days = _load_trading_calendar(
            conn, first_signal_date.isoformat(), final_horizon.isoformat()
        )
        if not cal_days:
            # Fallback to union of bar dates when test fixture lacks trading_calendar rows.
            cal_days = sorted(
                d for d in bars if first_signal_date.isoformat() <= d <= final_horizon.isoformat()
            )
            if not cal_days:
                raise StoreError("PIT 湖缺少交易日历与有效交易日行情", "pit_calendar_missing", 409)

        # Split-safe dividends
        dividends_map: dict[str, float] = {}
        if include_dividends:
            dividends_map, div_mode, div_gaps = detect_split_safe_dividends(
                conn,
                clean_symbol,
                navs,
                start_date=first_signal_date.isoformat(),
                end_date=final_horizon.isoformat(),
                as_of_date=today,
            )
            extra_gaps.extend(div_gaps)
        else:
            div_mode = "disabled"

        index_closes = _load_index_closes(conn, benchmark_symbol, today) if benchmark_symbol else {}
    finally:
        conn.close()

    vehicle = {
        "symbol": clean_symbol,
        "name": asset_name,
        "kind": "etf",
        "listed_at": listed_at,
        "eligible": True,
        "lot": _DEFAULT_LOT,
        "currency": _DEFAULT_CURRENCY,
    }
    account = {"id": clean_account, "cash": ledger.money(cash_dec)}

    # 3. Deterministic chronological event generation (signal -> next CN trading day fill -> dividends -> month-end mark)
    events: list[dict[str, Any]] = []
    sim_book = ledger.opening(account["cash"])
    last_event_date = ""
    emitted_div_dates: set[str] = set()
    emitted_mark_months: set[str] = set()
    prev_idx_close: float | None = None
    unlisted_count = 0
    suspended_count = 0
    limit_locked_count = 0

    def _emit_dividends_up_to(cutoff_date: str) -> None:
        nonlocal sim_book, last_event_date
        if not include_dividends or not dividends_map:
            return
        held = sim_book["positions"].get(clean_symbol, 0)
        if held <= 0:
            return
        for div_dt in sorted(dividends_map):
            if div_dt in emitted_div_dates:
                continue
            if last_event_date and div_dt < last_event_date:
                continue
            if div_dt > cutoff_date or div_dt > today.isoformat():
                continue
            ps = dividends_map[div_dt]
            if ps <= 0:
                continue
            ev = {"kind": "dividend", "date": div_dt, "per_share": ps}
            events.append(ev)
            sim_book = ledger.post(sim_book, vehicle, ev)
            emitted_div_dates.add(div_dt)
            last_event_date = div_dt
            pit_refs.append(_ref_id("pit-div", clean_symbol, div_dt, str(ps)))

    def _mark_price_for_date(dt: str) -> tuple[float, str, str] | None:
        bar = bars.get(dt)
        if bar is not None and isinstance(bar["close"], (int, float)) and bar["close"] > 0:
            px = _round6(_dec(bar["close"]))
            return px, "bar", bar["source"]
        nav = navs.get(dt)
        if nav is not None and isinstance(nav["unit_nav"], (int, float)) and nav["unit_nav"] > 0:
            px = _round6(_dec(nav["unit_nav"]))
            return px, "nav", nav["source"]
        return None

    def _emit_month_mark(month_str: str, upper_bound: str) -> None:
        nonlocal sim_book, last_event_date, prev_idx_close
        if month_str in emitted_mark_months:
            return
        # Find the last date in `month_str` (<= upper_bound, <= today, >= last_event_date) with a real bar or NAV.
        candidate_dates = sorted(
            d
            for d in (set(bars) | set(navs))
            if d[:7] == month_str
            and d <= upper_bound
            and d <= today.isoformat()
            and (not last_event_date or d >= last_event_date)
        )
        if not candidate_dates:
            return
        mark_dt = candidate_dates[-1]
        # Flush any dividends strictly before or on mark_dt first.
        _emit_dividends_up_to(mark_dt)
        if last_event_date and mark_dt < last_event_date:
            return
        found = _mark_price_for_date(mark_dt)
        if found is None:
            return
        mark_px, px_kind, px_src = found
        ev: dict[str, Any] = {"kind": "mark", "date": mark_dt, "price": mark_px}

        if index_closes:
            idx_hit = _lookup_prev_or_on_index_close(index_closes, mark_dt)
            if idx_hit is not None and idx_hit[0] == mark_dt:
                _, idx_close, idx_src = idx_hit
                if prev_idx_close is not None and prev_idx_close > 0:
                    ret = _round8((_dec(idx_close) / _dec(prev_idx_close)) - Decimal(1))
                    if ret >= -1.0:
                        ev["index_return"] = ret
                        pit_refs.append(
                            _ref_id("pit-idx", benchmark_symbol, mark_dt, str(idx_close), idx_src)
                        )
                prev_idx_close = idx_close

        events.append(ev)
        sim_book = ledger.post(sim_book, vehicle, ev)
        emitted_mark_months.add(month_str)
        last_event_date = mark_dt
        prefix = "pit-mark" if px_kind == "bar" else "pit-nav"
        pit_refs.append(_ref_id(prefix, clean_symbol, mark_dt, str(mark_px), px_src))

    for idx, row in enumerate(eligible_periods):
        period = row["period"]
        target_dec = ledger.amount(_quantize_signal_target(row["target"]))
        signal_dt = _month_end_date(period).isoformat()

        # Before emitting a new month's signal, mark the month that just finished (if after first signal).
        if idx > 0:
            _emit_dividends_up_to(signal_dt)
            _emit_month_mark(period, signal_dt)

        # Initialize benchmark baseline on the first signal date if PIT index has an exact/prior close.
        if idx == 0 and index_closes and prev_idx_close is None:
            base_hit = _lookup_prev_or_on_index_close(index_closes, signal_dt)
            if base_hit is not None and base_hit[0][:7] == period:
                prev_idx_close = base_hit[1]

        # Emit UTC month-end signal.
        if last_event_date and signal_dt < last_event_date:
            continue
        events.append({"kind": "signal", "date": signal_dt})
        last_event_date = signal_dt
        pit_refs.append(_ref_id("pit-signal", clean_symbol, signal_dt))

        # Find the first CN trading day strictly after signal_dt (and <= today).
        next_td = next(
            (d for d in cal_days if d > signal_dt and d <= today.isoformat()),
            None,
        )
        if next_td is None:
            continue

        # Emit any dividends between signal_dt and next_td before rebalancing.
        _emit_dividends_up_to(next_td)

        # Check listing / suspension / limit-lock honestly without fabricating fills.
        if next_td < listed_at:
            unlisted_count += 1
            events.append(
                {
                    "kind": "fill",
                    "date": next_td,
                    "trading_day": True,
                    "suspended": False,
                    "eligible": False,
                }
            )
            last_event_date = next_td
            pit_refs.append(_ref_id("pit-restricted", clean_symbol, next_td, "unlisted"))
            continue

        bar = bars.get(next_td)
        if bar is None or bar["volume"] is None or float(bar["volume"]) <= 0:
            suspended_count += 1
            events.append(
                {
                    "kind": "fill",
                    "date": next_td,
                    "trading_day": True,
                    "suspended": True,
                }
            )
            last_event_date = next_td
            pit_refs.append(_ref_id("pit-restricted", clean_symbol, next_td, "fill"))
            continue

        raw_px = bar["open"] if fill_price_basis == "open" else bar["close"]
        if not isinstance(raw_px, (int, float)) or not math.isfinite(raw_px) or raw_px <= 0:
            raw_px = bar["close"]
        if not isinstance(raw_px, (int, float)) or not math.isfinite(raw_px) or raw_px <= 0:
            suspended_count += 1
            events.append(
                {
                    "kind": "fill",
                    "date": next_td,
                    "trading_day": True,
                    "suspended": True,
                }
            )
            last_event_date = next_td
            pit_refs.append(_ref_id("pit-restricted", clean_symbol, next_td, "fill"))
            continue

        fill_px_dec = _dec(_round6(_dec(raw_px)))
        fill_px = float(fill_px_dec)

        pct_chg = bar.get("pct_chg")
        if (
            isinstance(pct_chg, (int, float))
            and math.isfinite(pct_chg)
            and abs(pct_chg) >= _LIMIT_LOCK_PCT
        ):
            limit_locked_count += 1
            events.append(
                {
                    "kind": "fill",
                    "date": next_td,
                    "trading_day": True,
                    "suspended": False,
                    "limit_locked": True,
                    "price": fill_px,
                }
            )
            last_event_date = next_td
            pit_refs.append(_ref_id("pit-restricted", clean_symbol, next_td, "limit_locked"))
            continue

        # Compute deterministic lot-aligned rebalance quantity respecting cash + fee + slippage.
        held = sim_book["positions"].get(clean_symbol, 0)
        avail_cash = _dec(sim_book["cash"])
        total_equity = avail_cash + Decimal(held) * fill_px_dec
        desired = total_equity * target_dec / fill_px_dec
        delta = desired - Decimal(held)
        lot = _DEFAULT_LOT
        size = (
            int(delta / Decimal(lot)) * lot
        )  # truncates toward zero => abs(size) <= abs(desired - held)

        slip_per_share_dec = _dec(ledger.money(fill_px_dec * slip_bps_dec / Decimal(10000)))
        fee_total_dec = _dec(
            ledger.money(Decimal(abs(size)) * fill_px_dec * fee_bps_dec / Decimal(10000))
        )

        # When buying, step down by whole lots until cash covers price*size + slippage + fee.
        while size > 0 and (
            Decimal(size) * fill_px_dec + Decimal(size) * slip_per_share_dec + fee_total_dec
            > avail_cash
        ):
            size -= lot
            fee_total_dec = _dec(
                ledger.money(Decimal(abs(size)) * fill_px_dec * fee_bps_dec / Decimal(10000))
            )

        if size + held < 0:
            size = -held

        if size != 0 and Decimal(size) * delta > 0:
            fill_ev = {
                "kind": "fill",
                "date": next_td,
                "trading_day": True,
                "suspended": False,
                "limit_locked": False,
                "price": fill_px,
                "quantity": size,
                "fee": float(fee_total_dec),
                "slippage": float(slip_per_share_dec),
            }
            events.append(fill_ev)
            sim_book = ledger.post(sim_book, vehicle, fill_ev)
            last_event_date = next_td
            pit_refs.append(
                _ref_id("pit-bar", clean_symbol, next_td, str(bar["close"]), bar["source"])
            )

    # 4. Final holding-month dividends + mark-to-market up to `final_horizon`.
    final_month = final_horizon.isoformat()[:7]
    _emit_dividends_up_to(final_horizon.isoformat())
    _emit_month_mark(final_month, final_horizon.isoformat())

    if not events or len(events) > _MAX_EVENTS:
        raise StoreError(
            f"生成的回测事件数量 ({len(events)}) 超出 1~{_MAX_EVENTS} 条上限",
            "rsi_account_invalid",
            422,
        )

    if unlisted_count > 0:
        extra_gaps.append(
            ledger.gap(
                "已核对载体上市日与交易日历",
                f"{clean_symbol} 上市日为 {listed_at}，共有 {unlisted_count} 个调仓日早于上市日（未成交）",
                "早于上市日的信号保持空仓，未伪造历史价格或成交",
                "选择更早上市的 ETF 载体或缩短回测起点至上市日之后",
            )
        )
    if suspended_count > 0:
        extra_gaps.append(
            ledger.gap(
                "已核对载体日线成交量",
                f"{clean_symbol} 共有 {suspended_count} 个调仓日停牌或缺少有效日线（未成交）",
                "停牌日保持原仓位，未按前收盘价虚构成交",
                "核对交易所停牌公告或下一复牌日人工记录成交",
            )
        )
    if limit_locked_count > 0:
        extra_gaps.append(
            ledger.gap(
                "已核对载体涨跌停限制",
                f"{clean_symbol} 共有 {limit_locked_count} 个调仓日触发涨跌停限制（|pct_chg|>=9.9%，未成交）",
                "涨跌停日保持原仓位，未虚构流动性成交",
                "结合盘口成交能力评估顺延交易日成交",
            )
        )

    deduped_refs = list(dict.fromkeys(pit_refs))
    events_sha256 = digest(events)

    # 5. Dry-run through `backtest.apply` for 100% consistent NAV / attribution / gaps.
    bt_payload = {
        "decision_id": decision_id,
        "vehicle": vehicle,
        "account": account,
        "events": events,
    }
    dry_records: list[dict[str, Any]] = []
    for rec in review_ctx["records"]:
        if (
            rec.get("id") == version
            and rec.get("action") == "reproduce"
            and isinstance(rec.get("result"), dict)
            and isinstance(rec["result"].get("periods"), list)
        ):
            q_periods = [
                (
                    {**p, "target": _quantize_signal_target(p.get("target"))}
                    if isinstance(p, dict) and "target" in p
                    else p
                )
                for p in rec["result"]["periods"]
            ]
            dry_records.append({**rec, "result": {**rec["result"], "periods": q_periods}})
        else:
            dry_records.append(rec)
    dry_ctx = {
        **review_ctx,
        "records": dry_records,
        "verify_account": lambda _action, payload, _ctx: {
            **payload,
            "evidence_refs": deduped_refs or [f"pit-dryrun:{events_sha256[:16]}"],
        },
    }
    bt_result = backtest.apply("backtest", bt_payload, dry_ctx)

    # Build clean chart/table curve points from backtest entries.
    curve: list[dict[str, Any]] = []
    initial_fill_px: Decimal | None = None
    vehicle_units: Decimal | None = None
    cum_div_per_unit = Decimal(0)
    for entry in bt_result.get("entries") or []:
        ev = entry["event"]
        kind = ev.get("kind")
        lb = entry["ledger"]
        if kind == "fill" and entry.get("posted") and vehicle_units is None:
            initial_fill_px = _dec(ev["price"])
            vehicle_units = cash_dec / initial_fill_px
        elif kind == "dividend" and entry.get("posted") and vehicle_units is not None:
            cum_div_per_unit += vehicle_units * _dec(ev["per_share"])
        if kind in ("fill", "mark", "dividend"):
            v_nav = (
                ledger.money(vehicle_units * _dec(lb["price"]) + cum_div_per_unit)
                if vehicle_units is not None and lb.get("price")
                else None
            )
            curve.append(
                {
                    "date": ev["date"],
                    "kind": kind,
                    "posted": bool(entry.get("posted")),
                    "reason": entry.get("reason") or "",
                    "target": entry.get("target"),
                    "theory_nav": entry.get("theory_nav"),
                    "vehicle_nav": v_nav,
                    "account_nav": lb["nav"],
                    "cash": lb["cash"],
                    "position": lb["positions"].get(clean_symbol, 0),
                }
            )

    all_gaps = [*(bt_result.get("gaps") or []), *extra_gaps]

    # 6. Optionally bind a tamper-evident M5-only `pit_lake_replay` receipt.
    receipt_bound = False
    if bind_pit_replay_receipt:
        receipt_id = f"pit-replay-{events_sha256[:16]}"
        write_pit_replay_receipt_json(
            resolved_verifier.receipt_root,
            owner,
            clean_account,
            {
                "receipt_id": receipt_id,
                "account_id": clean_account,
                "symbol": clean_symbol,
                "opening_cash": account["cash"],
                "events_sha256": events_sha256,
                "pit_evidence_refs": deduped_refs[:64],
                "dividend_mode": div_mode,
                "bound_at": current_now,
            },
        )
        receipt_bound = True

    log.info(
        "rsi_etf_backtest_plan_built",
        owner=owner,
        draft_id=draft_id,
        symbol=clean_symbol,
        events=len(events),
        gaps=len(all_gaps),
        receipt_bound=receipt_bound,
    )
    return {
        "vehicle": vehicle,
        "account": account,
        "events": events,
        "events_sha256": events_sha256,
        "preview": {
            "theory": bt_result["theory"],
            "vehicle": bt_result["vehicle"],
            "account": bt_result["account"],
            "ledger": bt_result["ledger"],
            "entries": bt_result["entries"],
            "differences": bt_result["differences"],
            "curve": curve,
            "gaps": all_gaps,
        },
        "pit_evidence_refs": deduped_refs,
        "receipt_bound": receipt_bound,
    }


# ----------------------------------------------------------------------
# Multi-ETF horizontal comparison (POST /{draft_id}/rsi/backtest/compare)
# ----------------------------------------------------------------------


def _is_finite_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _normalize_compare_symbols(symbols: Any) -> list[str]:
    if not isinstance(symbols, (list, tuple)):
        raise StoreError(
            "横向对比标的列表须包含 1 至 5 个有效的非空代码",
            "invalid_compare_symbols",
            422,
        )
    deduped: list[str] = []
    seen: set[str] = set()
    for raw in symbols:
        if not isinstance(raw, str):
            raise StoreError(
                "横向对比标的列表须包含 1 至 5 个有效的非空代码",
                "invalid_compare_symbols",
                422,
            )
        cleaned = raw.strip().upper()
        if not cleaned:
            raise StoreError(
                "横向对比标的代码不能为空",
                "invalid_compare_symbols",
                422,
            )
        if cleaned not in seen:
            seen.add(cleaned)
            deduped.append(cleaned)
    if not deduped or len(deduped) > _MAX_COMPARE_SYMBOLS:
        raise StoreError(
            f"横向对比标的去重后须为 1 至 {_MAX_COMPARE_SYMBOLS} 个（当前 {len(deduped)} 个）",
            "invalid_compare_symbols",
            422,
        )
    return deduped


def _resolve_draft_owner(store: Any, draft_id: str, owner: str | None) -> str:
    if owner is not None:
        if (
            not isinstance(owner, str)
            or not owner.strip()
            or owner in ("local_primary", "__unidentified_tenant__")
        ):
            raise StoreError(
                "执行多标的横向对比需要已核实的独立账号", "upload_identity_required", 403
            )
        return owner.strip()

    with store.write_lock:
        buckets = (store.data or {}).get("research_drafts") or {}
        matches = [
            acct
            for acct, bucket in buckets.items()
            if isinstance(acct, str)
            and acct.strip()
            and acct not in ("local_primary", "__unidentified_tenant__")
            and isinstance(bucket, dict)
            and isinstance(bucket.get("items"), dict)
            and draft_id in bucket["items"]
        ]
    if len(matches) == 1:
        return matches[0]
    raise StoreError("执行多标的横向对比需要已核实的独立账号", "upload_identity_required", 403)


def _compute_compare_item_metrics(
    symbol: str,
    plan: dict[str, Any],
    initial_cash_f: float,
) -> dict[str, Any]:
    vehicle = plan.get("vehicle") or {}
    preview = plan.get("preview") or {}
    entries = preview.get("entries") or []
    curve = preview.get("curve") or []
    gaps = preview.get("gaps") or []
    ledger_book = preview.get("ledger") or {}
    differences = preview.get("differences") or {}
    theory = preview.get("theory") or {}

    trade_count = 0
    restricted_count = 0
    mark_navs: list[float] = []
    for entry in entries:
        ev = entry.get("event") or {}
        kind = ev.get("kind")
        reason = str(entry.get("reason") or "").strip()
        posted = bool(entry.get("posted"))
        if kind == "fill":
            if posted and not reason:
                trade_count += 1
            else:
                restricted_count += 1
        elif kind == "mark" and posted:
            lb = entry.get("ledger") or {}
            nav_val = lb.get("nav")
            if _is_finite_number(nav_val) and float(nav_val) > 0:
                mark_navs.append(float(nav_val))

    total_fees = (
        round(float(ledger_book["fees"]), 2) if _is_finite_number(ledger_book.get("fees")) else None
    )
    total_dividends = (
        round(float(ledger_book["dividends"]), 2)
        if _is_finite_number(ledger_book.get("dividends"))
        else None
    )
    vehicle_nav = (preview.get("vehicle") or {}).get("nav")

    # If the ETF had zero qualified fills and restricted events (e.g., unlisted/suspended throughout),
    # report it honestly as ineligible rather than fabricating a 0% flat return.
    if trade_count == 0 and vehicle_nav is None and restricted_count > 0:
        return {
            "symbol": symbol,
            "name": str(vehicle.get("name") or symbol),
            "listed_at": vehicle.get("listed_at"),
            "eligible": False,
            "cumulative_return_pct": None,
            "cagr_pct": None,
            "max_drawdown_pct": None,
            "sharpe_zero_rf": None,
            "tracking_diff_pct": None,
            "total_fees": total_fees,
            "total_dividends": total_dividends,
            "trade_count": trade_count,
            "restricted_count": restricted_count,
            "gap_count": len(gaps),
            "error": "回测区间内无合格成交（标的尚未上市或全期受限）",
        }

    account_nav = ledger_book.get("nav")
    if not _is_finite_number(account_nav):
        account_nav = (preview.get("account") or {}).get("nav")

    cumulative_return_pct: float | None = None
    if _is_finite_number(account_nav) and initial_cash_f > 0:
        cumulative_return_pct = round(
            ((float(account_nav) - initial_cash_f) / initial_cash_f) * 100.0, 4
        )

    # Deduplicate curve by date (keeping last positive observation per date) for span & drawdown.
    date_nav_map: dict[str, float] = {}
    for pt in curve:
        dt = str(pt.get("date") or "").strip()
        nav_val = pt.get("account_nav")
        if dt and _is_finite_number(nav_val) and float(nav_val) > 0:
            date_nav_map[dt] = float(nav_val)
    ordered_date_navs = sorted(date_nav_map.items(), key=lambda pair: pair[0])

    cagr_pct: float | None = None
    if (
        len(ordered_date_navs) >= 2
        and _is_finite_number(account_nav)
        and float(account_nav) > 0
        and initial_cash_f > 0
    ):
        span_days = (
            date.fromisoformat(ordered_date_navs[-1][0])
            - date.fromisoformat(ordered_date_navs[0][0])
        ).days
        if span_days >= _MIN_CAGR_DAYS:
            total_ratio = float(account_nav) / initial_cash_f
            cagr_pct = round(((total_ratio ** (365.0 / span_days)) - 1.0) * 100.0, 4)

    max_drawdown_pct: float | None = None
    if len(ordered_date_navs) >= 2:
        peak = ordered_date_navs[0][1]
        min_dd = 0.0
        for _, val in ordered_date_navs[1:]:
            if val > peak:
                peak = val
            elif peak > 0:
                dd = ((val - peak) / peak) * 100.0
                min_dd = min(min_dd, dd)
        max_drawdown_pct = round(min_dd, 4)

    sharpe_zero_rf: float | None = None
    if len(mark_navs) >= 3:
        period_returns = [
            (mark_navs[idx] / mark_navs[idx - 1]) - 1.0 for idx in range(1, len(mark_navs))
        ]
        n = len(period_returns)
        if n >= 2:
            mean_r = sum(period_returns) / n
            var_r = sum((r - mean_r) ** 2 for r in period_returns) / (n - 1)
            stdev_r = math.sqrt(max(0.0, var_r))
            if stdev_r > 1e-12:
                sharpe_zero_rf = round((mean_r / stdev_r) * math.sqrt(12.0), 4)

    tracking_diff_pct: float | None = None
    raw_acct_vs_theory = differences.get("account_vs_theory")
    theory_nav = theory.get("nav")
    if _is_finite_number(raw_acct_vs_theory) and initial_cash_f > 0:
        tracking_diff_pct = round((float(raw_acct_vs_theory) / initial_cash_f) * 100.0, 4)
    elif _is_finite_number(account_nav) and _is_finite_number(theory_nav) and initial_cash_f > 0:
        tracking_diff_pct = round(
            ((float(account_nav) - float(theory_nav)) / initial_cash_f) * 100.0, 4
        )

    return {
        "symbol": symbol,
        "name": str(vehicle.get("name") or symbol),
        "listed_at": vehicle.get("listed_at"),
        "eligible": True,
        "cumulative_return_pct": cumulative_return_pct,
        "cagr_pct": cagr_pct,
        "max_drawdown_pct": max_drawdown_pct,
        "sharpe_zero_rf": sharpe_zero_rf,
        "tracking_diff_pct": tracking_diff_pct,
        "total_fees": total_fees,
        "total_dividends": total_dividends,
        "trade_count": trade_count,
        "restricted_count": restricted_count,
        "gap_count": len(gaps),
        "error": None,
    }


def compare_etf_vehicles(
    store: Any,
    draft_id: str,
    *,
    decision_id: str,
    symbols: list[str] | tuple[str, ...],
    account_id: str,
    initial_cash: float = 100000.0,
    fee_bps: float = 1.0,
    slippage_bps: float = 2.0,
    fill_price_basis: str = "open",
    include_dividends: bool = True,
    owner: str | None = None,
    periods_filter: list[str] | None = None,
    as_of_now: str | None = None,
    verifier: WorkDiskAccountVerifier | None = None,
) -> dict[str, Any]:
    """Read-only horizontal comparison of 1–5 ETF vehicles on an approved strategy decision."""
    clean_symbols = _normalize_compare_symbols(symbols)
    resolved_owner = _resolve_draft_owner(store, draft_id, owner)

    clean_account = _safe_segment(account_id)
    if not clean_account:
        raise StoreError("账户编号格式无效", "rsi_account_invalid", 422)
    if fill_price_basis not in ("open", "close"):
        raise StoreError("成交价基准仅支持 open 或 close", "rsi_account_invalid", 422)

    cash_dec = ledger.amount(initial_cash, positive=True)
    fee_bps_dec = ledger.amount(fee_bps)
    slip_bps_dec = ledger.amount(slippage_bps)
    if fee_bps_dec > Decimal(500) or slip_bps_dec > Decimal(500):
        raise StoreError("费率或滑点超出合理范围（0~500 bps）", "rsi_account_invalid", 422)
    initial_cash_f = float(ledger.money(cash_dec))

    # Validate draft access and approved decision upfront before looping over symbols.
    from ..research_drafts import ResearchDrafts
    from .service import Research

    drafts = ResearchDrafts(store, resolved_owner)
    research = Research(drafts)
    with store.write_lock:
        snapshot = research._snapshot(resolved_owner, draft_id)
    if "reason" in snapshot.draft:
        raise StoreError("材料不可读", snapshot.draft["reason"], 403)

    current_now = as_of_now or now()
    review_ctx = {
        "owner": resolved_owner,
        "actor": resolved_owner,
        "mode": snapshot.mode,
        "now": current_now,
        "records": snapshot.records,
    }
    backtest._review({"decision_id": decision_id}, review_ctx)

    resolved_verifier = _resolve_verifier(store, verifier)
    probe_conn = resolved_verifier._open_lake_ro()
    if probe_conn is None:
        raise StoreError("WorkDisk PIT 湖当前不可用或未通过卷校验", "pit_lake_unavailable", 503)
    probe_conn.close()

    items: list[dict[str, Any]] = []
    benchmark_return_pct: float | None = None
    theory_return_pct: float | None = None

    for sym in clean_symbols:
        try:
            plan = build_etf_backtest_plan(
                store,
                resolved_owner,
                draft_id,
                decision_id=decision_id,
                symbol=sym,
                account_id=clean_account,
                initial_cash=initial_cash,
                fee_bps=fee_bps,
                slippage_bps=slippage_bps,
                fill_price_basis=fill_price_basis,
                include_dividends=include_dividends,
                bind_pit_replay_receipt=False,
                periods_filter=periods_filter,
                as_of_now=current_now,
                verifier=resolved_verifier,
            )
        except StoreError as exc:
            if (
                exc.code in ("upload_identity_required", "pit_lake_unavailable")
                or exc.status == 403
            ):
                raise
            log.info(
                "rsi_etf_compare_symbol_ineligible",
                draft_id=draft_id,
                symbol=sym,
                error_code=exc.code,
            )
            items.append(
                {
                    "symbol": sym,
                    "name": sym,
                    "listed_at": None,
                    "eligible": False,
                    "cumulative_return_pct": None,
                    "cagr_pct": None,
                    "max_drawdown_pct": None,
                    "sharpe_zero_rf": None,
                    "tracking_diff_pct": None,
                    "total_fees": None,
                    "total_dividends": None,
                    "trade_count": 0,
                    "restricted_count": 0,
                    "gap_count": 0,
                    "error": str(exc),
                }
            )
            continue

        theory = (plan.get("preview") or {}).get("theory") or {}
        if benchmark_return_pct is None and _is_finite_number(theory.get("index_nav")):
            benchmark_return_pct = round(
                ((float(theory["index_nav"]) - initial_cash_f) / initial_cash_f) * 100.0, 4
            )
        if theory_return_pct is None and _is_finite_number(theory.get("nav")):
            theory_return_pct = round(
                ((float(theory["nav"]) - initial_cash_f) / initial_cash_f) * 100.0, 4
            )

        items.append(_compute_compare_item_metrics(sym, plan, initial_cash_f))

    best_symbol: str | None = None
    best_return: float | None = None
    for item in items:
        if item["eligible"] and _is_finite_number(item["cumulative_return_pct"]):
            ret = float(item["cumulative_return_pct"])
            if best_return is None or ret > best_return:
                best_return = ret
                best_symbol = item["symbol"]

    log.info(
        "rsi_etf_vehicles_compared",
        owner=resolved_owner,
        draft_id=draft_id,
        symbols=len(clean_symbols),
        eligible=sum(1 for item in items if item["eligible"]),
        best_symbol=best_symbol,
    )
    return {
        "decision_id": decision_id,
        "account_id": clean_account,
        "initial_cash": initial_cash_f,
        "benchmark_return_pct": benchmark_return_pct,
        "theory_return_pct": theory_return_pct,
        "best_symbol": best_symbol,
        "items": items,
    }
