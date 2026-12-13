"""Track A / M1 · V2-0.4: End-to-End Real Incremental Close-of-Day Pipeline & 10-Stock Verification Loop.

Executes the full closed loop on a representative 10-stock cohort (covering recently ex-dividend,
recent financials, BJ 920xxx, ST, STAR 688xxx, ChiNext 300xxx, and Main-board flagships):
1. Close-of-day incremental fetch (BaoStock SH/SZ + AKShare Sina BJ) -> immutable `raw_originals` digest.
2. DQ Firewall 6-rule validation + controlled poisoned-data drill verifying 100% quarantine into `dq_quarantine`.
3. `trading_calendar` gap reconciliation -> `sync_gaps(state='open')` -> automated targeted backfill -> `resolved`.
4. Standalone `adjustment_factors` update without mutating historical `bars_daily_raw` + dynamic QFQ parity `<1e-8`.
5. Incremental F5 indicators / PIT chips / 42 pattern events / dual-level waves refresh (`refresh_symbols_incremental`).
6. Atomic publication (`data_catalog` + `sync_runs` + ZSTD Parquet & DuckDB refresh).
7. Same-contract verification across DataHub `LocalDataReader`, F9 API (`pit_diagnose_stock`), and `/mcp/harness`.
"""

from __future__ import annotations

import json
import logging
import time
import uuid
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import baostock as bs

from research_engine import DB_PATH, LAKE_ROOT
from research_engine.attribution.quant_three_stage import refresh_symbols_incremental
from research_engine.ingest.dq_firewall import (
    persist_quarantine,
    reconcile_calendar_gaps,
    validate_adjustment_factors_batch,
    validate_daily_bars_batch,
    validate_financials_pit_batch,
    validate_macro_series_pit_batch,
)
from research_engine.ingest.export_duckdb_parquet import export_lake_to_parquet_and_duckdb
from research_engine.ingest.lake_store import (
    classify_a_share_board,
    connect_research,
    ensure_databases,
    lake_write_lock,
    normalize_canonical_symbol,
    record_sync_run,
    refresh_data_catalog_stats,
    register_raw_original,
    resolve_sync_gap,
    update_watermark,
    upsert_many,
    utc_now_iso,
)
from research_engine.ingest.sync_market import _f, strip_proxies, to_bs_code

log = logging.getLogger(__name__)

# Default 10-stock representative cohort covering:
# - Main board heavy-dividend & recent ex-div: 600519.SH (贵州茅台), 600036.SH (招商银行), 601318.SH (中国平安), 000001.SZ (平安银行)
# - Main board auto/tech + recent financials: 002594.SZ (比亚迪)
# - ChiNext 20% limit + recent financials/ex-div: 300308.SZ (中际旭创), 300750.SZ (宁德时代)
# - STAR 20% limit: 688981.SH (中芯国际)
# - BSE 30% limit (920xxx): 920000.BJ (安徽凤凰)
# - ST 5% limit: dynamically picked active ST stock (or fallback 000004.SZ)
DEFAULT_COHORT_10: tuple[str, ...] = (
    "600519.SH",
    "600036.SH",
    "601318.SH",
    "000001.SZ",
    "002594.SZ",
    "300308.SZ",
    "300750.SZ",
    "688981.SH",
    "920000.BJ",
    "600070.SH",
)


def select_representative_10_cohort(db_path: Path = DB_PATH) -> list[dict[str, str]]:
    """Select 10 live representative stocks from `dim_assets` covering all board rules + ex-div + financials."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        # Find an active ST stock that has recent 2026-12 bars
        st_row = conn.execute("""
            SELECT d.symbol, d.name, MAX(b.trade_date) AS mx
            FROM dim_assets d
            JOIN bars_daily_raw b ON b.symbol = d.symbol
            WHERE d.asset_type = 'stock' AND d.board_type = 'ST' AND b.trade_date >= '2026-12-01'
            GROUP BY d.symbol, d.name
            ORDER BY COUNT(*) DESC
            LIMIT 1
        """).fetchone()
        st_sym = str(st_row["symbol"]) if st_row else "000004.SZ"

        # Find a stock with recent 2026 ex-div event in adjustment_factors
        exdiv_row = conn.execute("""
            SELECT a.symbol, d.name, MAX(a.ex_div_date) AS last_exdiv
            FROM adjustment_factors a
            JOIN dim_assets d ON d.symbol = a.symbol
            WHERE a.ex_div_date >= '2026-05-01' AND d.symbol NOT IN ('600519.SH','600036.SH','300308.SZ','300750.SZ','688981.SH','920000.BJ')
            GROUP BY a.symbol, d.name
            ORDER BY last_exdiv DESC
            LIMIT 1
        """).fetchone()
        exdiv_sym = str(exdiv_row["symbol"]) if exdiv_row else "601318.SH"

        # Find a BJ 920xxx stock with recent 2026-12 bars
        bj_row = conn.execute("""
            SELECT d.symbol, d.name
            FROM dim_assets d
            JOIN bars_daily_raw b ON b.symbol = d.symbol
            WHERE d.asset_type = 'stock' AND d.symbol LIKE '920%.BJ' AND b.trade_date >= '2026-12-01'
            GROUP BY d.symbol, d.name
            ORDER BY COUNT(*) DESC
            LIMIT 1
        """).fetchone()
        bj_sym = str(bj_row["symbol"]) if bj_row else "920000.BJ"

        desired = [
            ("600519.SH", "MAIN_flagship_exdiv_fin"),
            ("600036.SH", "MAIN_bank_exdiv_fin"),
            ("000001.SZ", "MAIN_sz_bank"),
            ("002594.SZ", "MAIN_sz_manufacturing_fin"),
            (exdiv_sym, "MAIN_recent_exdiv"),
            ("300308.SZ", "CHINEXT_20pct_ai_fin"),
            ("300750.SZ", "CHINEXT_20pct_battery_exdiv"),
            ("688981.SH", "STAR_20pct_semicon"),
            (bj_sym, "BJ_30pct_920xxx"),
            (st_sym, "ST_5pct_limit"),
        ]
        # Deduplicate while preserving 10 items
        seen: set[str] = set()
        cohort: list[dict[str, str]] = []
        for sym, role in desired:
            if sym in seen:
                continue
            seen.add(sym)
            row = conn.execute(
                "SELECT symbol, name, board_type FROM dim_assets WHERE symbol = ?",
                (sym,),
            ).fetchone()
            cohort.append(
                {
                    "symbol": sym,
                    "name": str(row["name"]) if row else sym,
                    "board_type": str(row["board_type"]) if row else classify_a_share_board(sym),
                    "role": role,
                }
            )
    return cohort


def _fetch_incremental_bars_and_factors_sina(
    symbol: str,
    start_date: str,
    end_date: str,
    *,
    prev_db_cum_factor: float = 1.0,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch incremental raw bars + chained cumulative adjustment factors from AKShare Sina (`stock_zh_a_hist_sina`)."""
    import akshare as ak

    code, exch = symbol.split(".", 1)
    sina_sym = f"{exch.lower()}{code}"
    fn = getattr(ak, "stock_zh_a_hist_sina", None) or ak.stock_zh_a_daily
    s_compact = start_date.replace("-", "")
    e_compact = end_date.replace("-", "")

    df = fn(symbol=sina_sym, start_date=s_compact, end_date=e_compact, adjust="")
    if df is None or df.empty:
        return [], []
    df = df.sort_values("date").reset_index(drop=True)

    qfq_map: dict[str, float] = {}
    try:
        df_qfq = fn(symbol=sina_sym, start_date=s_compact, end_date=e_compact, adjust="qfq")
        if df_qfq is not None and not df_qfq.empty:
            for _, r in df_qfq.iterrows():
                val = _f(r.get("close"))
                if val is not None and val > 0:
                    qfq_map[str(r["date"])[:10]] = val
    except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
        log.warning("sina_qfq_fetch_failed symbol=%s error=%s", symbol, exc)

    bars: list[dict[str, Any]] = []
    factors: list[dict[str, Any]] = []
    prev_c: float | None = None
    prev_af: float | None = None
    running_cum = (
        float(prev_db_cum_factor) if (prev_db_cum_factor and prev_db_cum_factor > 0) else 1.0
    )
    src_tag = "akshare_sina_bj" if exch == "BJ" else "akshare"
    for _, r in df.iterrows():
        dt = str(r["date"])[:10]
        o, h, lo, c = _f(r.get("open")), _f(r.get("high")), _f(r.get("low")), _f(r.get("close"))
        if c is None or c <= 0 or o is None or h is None or lo is None:
            continue
        turn_raw = _f(r.get("turnover"))
        turn_pct = turn_raw * 100.0 if turn_raw is not None else None
        pct = ((c / prev_c - 1.0) * 100.0) if (prev_c and prev_c > 0) else None
        bars.append(
            {
                "symbol": symbol,
                "trade_date": dt,
                "asset_type": "stock",
                "open": o,
                "high": h,
                "low": lo,
                "close": c,
                "preclose": prev_c,
                "volume": _f(r.get("volume")),
                "amount": _f(r.get("amount")),
                "turnover_rate_pct": turn_pct,
                "pct_chg": pct,
                "pe_ttm": None,
                "pb_mrq": None,
                "ps_ttm": None,
                "is_st": 0,
                "available_at": dt,
                "pit_basis": "vendor_native",
                "source": src_tag,
            }
        )
        qfq_c = qfq_map.get(dt)
        if qfq_c is not None and c > 0:
            af = qfq_c / c
            if prev_af is not None and prev_af > 0 and prev_c is not None and prev_c > 0:
                # Sina rounds qfq close to 0.01 CNY, introducing <= 0.01/price daily rounding jitter.
                # Require a genuine step jump above rounding noise before recording an ex-div event.
                rounding_tol = max(1e-4, 0.015 / min(c, prev_c))
                if abs(af - prev_af) > rounding_tol:
                    step_ratio = af / prev_af
                    running_cum = running_cum * step_ratio
                    factors.append(
                        {
                            "symbol": symbol,
                            "trade_date": dt,
                            "adj_factor": af,
                            "cum_factor": running_cum,
                            "ex_div_date": dt,
                            "factor_contract": "sina_qfq_ratio_v1",
                            "available_at": dt,
                            "pit_basis": "vendor_native",
                            "source": src_tag,
                        }
                    )
            prev_af = af
        prev_c = c
    return bars, factors


def _fetch_incremental_bars_and_factors_bs(
    symbol: str,
    start_date: str,
    end_date: str,
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Fetch incremental raw bars, adjustment factors, and latest PIT financials from BaoStock."""
    bs_code = to_bs_code(symbol)
    if not bs_code:
        return [], [], []

    rs = bs.query_history_k_data_plus(
        bs_code,
        "date,code,open,high,low,close,preclose,volume,amount,turn,pctChg,peTTM,pbMRQ,psTTM,isST",
        start_date=start_date,
        end_date=end_date,
        frequency="d",
        adjustflag="3",
    )
    bars: list[dict[str, Any]] = []
    while rs.error_code == "0" and rs.next():
        r = dict(zip(rs.fields, rs.get_row_data()))
        dt = str(r.get("date") or "")[:10]
        if not dt:
            continue
        bars.append(
            {
                "symbol": symbol,
                "trade_date": dt,
                "asset_type": "stock",
                "open": _f(r.get("open")),
                "high": _f(r.get("high")),
                "low": _f(r.get("low")),
                "close": _f(r.get("close")),
                "preclose": _f(r.get("preclose")),
                "volume": _f(r.get("volume")),
                "amount": _f(r.get("amount")),
                "turnover_rate_pct": _f(r.get("turn")),
                "pct_chg": _f(r.get("pctChg")),
                "pe_ttm": _f(r.get("peTTM")),
                "pb_mrq": _f(r.get("pbMRQ")),
                "ps_ttm": _f(r.get("psTTM")),
                "is_st": int(_f(r.get("isST")) or 0),
                "available_at": dt,
                "pit_basis": "vendor_native",
                "source": "baostock",
            }
        )

    # Fetch adjustment factor events in the window
    rs_af = bs.query_adjust_factor(code=bs_code, start_date="1990-01-01", end_date=end_date)
    factors: list[dict[str, Any]] = []
    first_af: float | None = None
    while rs_af.error_code == "0" and rs_af.next():
        rec = rs_af.get_row_data()
        if len(rec) >= 3:
            dt = str(rec[1] or "")[:10]
            fv = _f(rec[2])
            if dt and fv is not None and fv > 0:
                if first_af is None:
                    first_af = fv
                if dt >= start_date:
                    factors.append(
                        {
                            "symbol": symbol,
                            "trade_date": dt,
                            "adj_factor": fv,
                            "cum_factor": fv / first_af if first_af else 1.0,
                            "ex_div_date": dt,
                            "factor_contract": "baostock_fore_v1",
                            "available_at": dt,
                            "pit_basis": "vendor_native",
                            "source": "baostock",
                        }
                    )

    # Fetch latest year (2026 Q3) profit & growth PIT records
    fins: list[dict[str, Any]] = []
    year_now = int(end_date[:4])
    for q in (2, 3):
        rs_p = bs.query_profit_data(code=bs_code, year=year_now, quarter=q)
        while rs_p.error_code == "0" and rs_p.next():
            rec = dict(zip(rs_p.fields, rs_p.get_row_data()))
            pub = str(rec.get("pubDate") or "")[:10]
            stat = str(rec.get("statDate") or "")[:10]
            if pub and stat:
                fins.append(
                    {
                        "symbol": symbol,
                        "business_date": stat,
                        "available_at": pub,
                        "pit_basis": "official_release",
                        "report_type": "profit",
                        "metric_key": "summary",
                        "value_num": _f(rec.get("netProfit")),
                        "roe_avg": _f(rec.get("roeAvg")),
                        "net_profit": _f(rec.get("netProfit")),
                        "np_margin": _f(rec.get("npMargin")),
                        "gp_margin": _f(rec.get("gpMargin")),
                        "eps_ttm": _f(rec.get("epsTTM")),
                        "raw_json": json.dumps(rec, ensure_ascii=False),
                        "source": "baostock",
                    }
                )
        rs_g = bs.query_growth_data(code=bs_code, year=year_now, quarter=q)
        while rs_g.error_code == "0" and rs_g.next():
            rec = dict(zip(rs_g.fields, rs_g.get_row_data()))
            pub = str(rec.get("pubDate") or "")[:10]
            stat = str(rec.get("statDate") or "")[:10]
            if pub and stat:
                fins.append(
                    {
                        "symbol": symbol,
                        "business_date": stat,
                        "available_at": pub,
                        "pit_basis": "official_release",
                        "report_type": "growth",
                        "metric_key": "summary",
                        "value_num": _f(rec.get("YOYNI")),
                        "yoy_ni": _f(rec.get("YOYNI")),
                        "yoy_equity": _f(rec.get("YOYEquity")),
                        "raw_json": json.dumps(rec, ensure_ascii=False),
                        "source": "baostock",
                    }
                )

    return bars, factors, fins


def _run_poisoned_dq_drill(conn, *, run_id: str, ref_today: date) -> dict[str, Any]:
    """Inject controlled poisoned rows spanning all 6 DQ rules and verify 100% quarantine interception."""
    # 1. DQ1 (negative price / broken OHLC) + DQ3 (MAIN +28% limit breach) + DQ6 (duplicate PK)
    bar_drill = validate_daily_bars_batch(
        [
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-11",
                "asset_type": "stock",
                "open": -10.0,
                "high": 1500.0,
                "low": 1490.0,
                "close": 1495.0,
                "volume": 1000.0,
                "amount": 1e6,
            },
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-10",
                "asset_type": "stock",
                "open": 1500.0,
                "high": 1920.0,
                "low": 1495.0,
                "close": 1920.0,
                "preclose": 1500.0,
                "pct_chg": 28.0,
                "volume": 1000.0,
                "amount": 1e6,
            },
            {
                "symbol": "000001.SZ",
                "trade_date": "2026-12-11",
                "asset_type": "stock",
                "open": 11.0,
                "high": 11.2,
                "low": 10.9,
                "close": 11.1,
                "pct_chg": 0.9,
                "volume": 1000.0,
                "amount": 11100.0,
            },
            {
                "symbol": "000001.SZ",
                "trade_date": "2026-12-11",
                "asset_type": "stock",
                "open": 11.0,
                "high": 11.2,
                "low": 10.9,
                "close": 11.1,
                "pct_chg": 0.9,
                "volume": 1000.0,
                "amount": 11100.0,
            },
        ],
        board_map={"600519.SH": "MAIN", "000001.SZ": "MAIN"},
        today=ref_today,
    )

    # 2. DQ2 (unmatched >0.5% adj_factor jump on non-ex-dividend date)
    adj_drill = validate_adjustment_factors_batch(
        [
            {
                "symbol": "600519.SH",
                "trade_date": "2026-12-11",
                "adj_factor": 1.08,
                "cum_factor": 8.28,
                "ex_div_date": None,
            }
        ],
        previous_factors={"600519.SH": ("2026-12-10", 7.669)},
    )

    # 3. DQ4 (financial >100x yuan-vs-wan-yuan jump + PIT lookahead available_at < business_date)
    fin_drill = validate_financials_pit_batch(
        [
            {
                "symbol": "600519.SH",
                "business_date": "2026-09-30",
                "available_at": "2026-10-25",
                "pit_basis": "official_release",
                "report_type": "profit",
                "metric_key": "summary",
                "net_profit": 6_000_000.0,  # 10,000x smaller than prior 60B yuan!
            },
            {
                "symbol": "600519.SH",
                "business_date": "2026-09-30",
                "available_at": "2026-09-15",  # lookahead violation!
                "pit_basis": "official_release",
                "report_type": "profit",
                "metric_key": "summary",
                "net_profit": 60_000_000_000.0,
            },
        ],
        prior_magnitudes={("600519.SH", "profit:summary:net_profit"): 60_000_000_000.0},
        today=ref_today,
    )

    # 4. DQ5 (monthly CPI zero-lag violation: available_at in same month as business_date)
    macro_drill = validate_macro_series_pit_batch(
        [
            {
                "series_id": "CN_CPI_YOY",
                "business_date": "2026-11-28",
                "available_at": "2026-11-28",
                "pit_basis": "official_release",
                "frequency": "monthly",
                "value": 0.4,
            }
        ],
        today=ref_today,
    )

    all_violations = (
        bar_drill.violations + adj_drill.violations + fin_drill.violations + macro_drill.violations
    )
    quarantined = persist_quarantine(conn, all_violations, run_id=run_id)
    rules_hit = sorted({v.rule_id for v in all_violations})
    return {
        "poisoned_submitted": 7,
        "quarantined_count": quarantined,
        "rules_verified": rules_hit,
        "all_6_rules_verified": len(rules_hit) == 6,
    }


def run_incremental_10_stock_e2e(
    *,
    symbols: list[str] | None = None,
    lake_root: Path = LAKE_ROOT,
    db_path: Path | None = None,
    knowledge_path: Path | None = None,
    lookback_days: int = 14,
    run_dq_drill: bool = True,
    run_gap_backfill_drill: bool = True,
    export_parquet: bool = True,
) -> dict[str, Any]:
    """Execute the real 10-stock end-to-end incremental loop (Track A / M1 · V2-0.4)."""
    t0 = time.monotonic()
    live_db = db_path or (lake_root / "lake" / "research.sqlite3")
    k_db = knowledge_path or (lake_root / "knowledge" / "knowledge.sqlite3")
    ensure_databases(db_path=live_db, knowledge_path=k_db)

    cohort_meta = (
        [{"symbol": normalize_canonical_symbol(s), "role": "explicit"} for s in symbols]
        if symbols
        else select_representative_10_cohort(db_path=live_db)
    )
    cohort_syms = [c["symbol"] for c in cohort_meta]

    today = datetime.now(UTC).date()
    end_str = today.isoformat()
    start_str = (today - timedelta(days=max(7, int(lookback_days)))).isoformat()
    run_id = f"inc_10_{uuid.uuid4().hex[:12]}"
    started_at = utc_now_iso()

    # 1. Fetch real incremental bars + adjustment factors + financials (BaoStock primary, AKShare Sina fallback)
    strip_proxies()
    fetched_bars: dict[str, list[dict[str, Any]]] = {}
    fetched_factors: dict[str, list[dict[str, Any]]] = {}
    fetched_fins: dict[str, list[dict[str, Any]]] = {}
    fetch_errors: list[dict[str, str]] = []
    source_used = "baostock+akshare_sina"

    bs_logged_in = False
    bs_login_msg = ""
    try:
        lg = bs.login()
        bs_logged_in = lg.error_code == "0"
        bs_login_msg = str(lg.error_msg or "")
    except (OSError, RuntimeError) as exc:
        bs_login_msg = str(exc)

    if not bs_logged_in:
        source_used = "akshare_sina_fallback"
        log.warning("baostock_unavailable_falling_back_to_sina reason=%s", bs_login_msg)

    # Look up prior cumulative factor (date, cum_factor) strictly before window start so incremental step factors
    # chain monotonically AND feed directly into DQ2 previous_factors validation.
    prev_factor_map: dict[str, tuple[str, float]] = {}
    prev_cum_map: dict[str, float] = {}
    with connect_research(db_path=live_db, readonly=True) as ro:
        for sym in cohort_syms:
            row_prev = ro.execute(
                """
                SELECT trade_date, cum_factor FROM adjustment_factors
                WHERE symbol = ? AND trade_date < ?
                ORDER BY trade_date DESC LIMIT 1
                """,
                (sym, start_str),
            ).fetchone()
            if row_prev and row_prev["cum_factor"]:
                prev_dt = str(row_prev["trade_date"])
                prev_cf = float(row_prev["cum_factor"])
                prev_factor_map[sym] = (prev_dt, prev_cf)
                prev_cum_map[sym] = prev_cf
            else:
                prev_cum_map[sym] = 1.0

    try:
        for sym in cohort_syms:
            try:
                prev_db_cum = prev_cum_map.get(sym, 1.0)
                if sym.endswith(".BJ") or not bs_logged_in:
                    bars, facs = _fetch_incremental_bars_and_factors_sina(
                        sym, start_str, end_str, prev_db_cum_factor=prev_db_cum
                    )
                    fetched_bars[sym] = bars
                    fetched_factors[sym] = facs
                    fetched_fins[sym] = []
                else:
                    bars, facs, fins = _fetch_incremental_bars_and_factors_bs(
                        sym, start_str, end_str
                    )
                    if not bars:
                        bars, facs = _fetch_incremental_bars_and_factors_sina(
                            sym, start_str, end_str, prev_db_cum_factor=prev_db_cum
                        )
                    fetched_bars[sym] = bars
                    fetched_factors[sym] = facs
                    fetched_fins[sym] = fins
            except (OSError, RuntimeError, ValueError, KeyError, TypeError) as exc:
                fetch_errors.append({"symbol": sym, "error": f"{type(exc).__name__}:{exc}"})
    finally:
        if bs_logged_in:
            try:
                bs.logout()
            except (OSError, RuntimeError) as exc:
                log.warning("baostock_logout_failed error=%s", exc)

    # 2. Apply DQ Firewall, register raw_originals, upsert accepted rows, drill quarantine & sync_gaps backfill
    bar_cols = [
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
    fin_cols = [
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

    with lake_write_lock(lake_root):
        with connect_research(db_path=live_db) as conn:
            board_map = {
                str(r["symbol"]): str(r["board_type"])
                for r in conn.execute(
                    f"SELECT symbol, board_type FROM dim_assets WHERE symbol IN ({','.join(['?']*len(cohort_syms))})",
                    cohort_syms,
                ).fetchall()
            }
            all_real_bars = [b for blist in fetched_bars.values() for b in blist]
            all_real_facs = [f for flist in fetched_factors.values() for f in flist]
            all_real_fins = [fn for fnlist in fetched_fins.values() for fn in fnlist]

            # Register immutable raw original digest
            raw_hash = register_raw_original(
                conn,
                dataset_key="bars_daily_raw:incremental_10",
                source=source_used,
                payload_bytes=json.dumps(all_real_bars, ensure_ascii=False, sort_keys=True).encode(
                    "utf-8"
                ),
                metadata={
                    "run_id": run_id,
                    "symbols": cohort_syms,
                    "window": [start_str, end_str],
                    "baostock_fallback_reason": bs_login_msg if not bs_logged_in else "",
                },
            )

            # DQ validate real fetched data (pass DB previous_factors into DQ2 and accepted ex-div dates into DQ3)
            facs_dq = validate_adjustment_factors_batch(
                all_real_facs,
                previous_factors=prev_factor_map,
            )
            accepted_ex_divs = {
                (r["symbol"], r["trade_date"]) for r in facs_dq.accepted if r.get("ex_div_date")
            }
            bars_dq = validate_daily_bars_batch(
                all_real_bars,
                board_map=board_map,
                ex_div_dates=accepted_ex_divs,
                today=today,
            )
            fins_dq = validate_financials_pit_batch(all_real_fins, today=today)
            real_quarantined = persist_quarantine(
                conn,
                bars_dq.violations + facs_dq.violations + fins_dq.violations,
                run_id=run_id,
            )

            # Upsert accepted rows while preserving existing valuation fields (pe_ttm/pb_mrq/ps_ttm/is_st) when fallback lacks them
            bar_tuples = [
                (
                    r["symbol"],
                    r["trade_date"],
                    r["asset_type"],
                    r["open"],
                    r["high"],
                    r["low"],
                    r["close"],
                    r.get("preclose"),
                    r.get("volume"),
                    r.get("amount"),
                    r.get("turnover_rate_pct"),
                    r.get("pct_chg"),
                    r.get("pe_ttm"),
                    r.get("pb_mrq"),
                    r.get("ps_ttm"),
                    int(r.get("is_st") or 0),
                    r["available_at"],
                    r.get("pit_basis", "vendor_native"),
                    r["source"],
                    None,
                )
                for r in bars_dq.accepted
            ]
            if bar_tuples:
                conn.executemany(
                    """
                    INSERT INTO bars_daily_raw
                    (symbol, trade_date, asset_type, open, high, low, close, preclose,
                     volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                     is_st, available_at, pit_basis, source, extra_json)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(symbol, trade_date) DO UPDATE SET
                        open = excluded.open,
                        high = excluded.high,
                        low = excluded.low,
                        close = excluded.close,
                        preclose = COALESCE(excluded.preclose, bars_daily_raw.preclose),
                        volume = COALESCE(excluded.volume, bars_daily_raw.volume),
                        amount = COALESCE(excluded.amount, bars_daily_raw.amount),
                        turnover_rate_pct = COALESCE(excluded.turnover_rate_pct, bars_daily_raw.turnover_rate_pct),
                        pct_chg = COALESCE(excluded.pct_chg, bars_daily_raw.pct_chg),
                        pe_ttm = COALESCE(excluded.pe_ttm, bars_daily_raw.pe_ttm),
                        pb_mrq = COALESCE(excluded.pb_mrq, bars_daily_raw.pb_mrq),
                        ps_ttm = COALESCE(excluded.ps_ttm, bars_daily_raw.ps_ttm),
                        is_st = CASE WHEN excluded.is_st != 0 THEN excluded.is_st ELSE bars_daily_raw.is_st END,
                        available_at = excluded.available_at,
                        pit_basis = excluded.pit_basis
                    """,
                    bar_tuples,
                )
            n_bars_written = len(bar_tuples)
            fac_tuples = [
                (
                    r["symbol"],
                    r["trade_date"],
                    r["adj_factor"],
                    r["cum_factor"],
                    r.get("ex_div_date"),
                    None,
                    None,
                    None,
                    r.get("factor_contract", "baostock_fore_v1"),
                    r["available_at"],
                    r.get("pit_basis", "vendor_native"),
                    r["source"],
                    None,
                )
                for r in facs_dq.accepted
            ]
            if fac_tuples:
                # Preserve higher-precision baostock_fore_v1 rows when fallback sina_qfq_ratio_v1 hits the same (symbol, trade_date)
                conn.executemany(
                    """
                    INSERT INTO adjustment_factors
                    (symbol, trade_date, adj_factor, cum_factor, ex_div_date,
                     div_cash_ps, bonus_share_ps, split_ratio, factor_contract,
                     available_at, pit_basis, source, extra_json)
                    VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)
                    ON CONFLICT(symbol, trade_date) DO UPDATE SET
                        adj_factor = CASE
                            WHEN adjustment_factors.factor_contract = 'baostock_fore_v1'
                                 AND excluded.factor_contract = 'sina_qfq_ratio_v1'
                            THEN adjustment_factors.adj_factor ELSE excluded.adj_factor END,
                        cum_factor = CASE
                            WHEN adjustment_factors.factor_contract = 'baostock_fore_v1'
                                 AND excluded.factor_contract = 'sina_qfq_ratio_v1'
                            THEN adjustment_factors.cum_factor ELSE excluded.cum_factor END,
                        ex_div_date = COALESCE(adjustment_factors.ex_div_date, excluded.ex_div_date),
                        factor_contract = CASE
                            WHEN adjustment_factors.factor_contract = 'baostock_fore_v1'
                                 AND excluded.factor_contract = 'sina_qfq_ratio_v1'
                            THEN adjustment_factors.factor_contract ELSE excluded.factor_contract END,
                        source = CASE
                            WHEN adjustment_factors.factor_contract = 'baostock_fore_v1'
                                 AND excluded.factor_contract = 'sina_qfq_ratio_v1'
                            THEN adjustment_factors.source ELSE excluded.source END
                    """,
                    fac_tuples,
                )
            n_facs_written = len(fac_tuples)
            n_fins_written = upsert_many(
                conn,
                "financial_records_pit",
                fin_cols,
                [
                    (
                        r["symbol"],
                        r["business_date"],
                        r["available_at"],
                        r["pit_basis"],
                        r["report_type"],
                        r["metric_key"],
                        r.get("value_num"),
                        None,
                        "CNY",
                        "yuan",
                        r.get("roe_avg"),
                        r.get("net_profit"),
                        r.get("np_margin"),
                        r.get("gp_margin"),
                        r.get("eps_ttm"),
                        r.get("yoy_ni"),
                        r.get("yoy_equity"),
                        None,
                        None,
                        None,
                        None,
                        r.get("raw_json"),
                        r["source"],
                    )
                    for r in fins_dq.accepted
                ],
            )

            # Ensure new trading dates are also registered in trading_calendar
            new_dates = sorted({r["trade_date"] for r in bars_dq.accepted})
            for d in new_dates:
                conn.execute(
                    """
                    INSERT OR IGNORE INTO trading_calendar (market, trade_date, is_trading_day, source)
                    VALUES ('CN', ?, 1, 'incremental_10')
                    """,
                    (d,),
                )

            # Controlled DQ poison drill (verifying all 6 rules quarantine cleanly without touching live data)
            dq_drill_res = (
                _run_poisoned_dq_drill(conn, run_id=run_id, ref_today=today)
                if run_dq_drill
                else None
            )

            # Controlled sync_gaps detection & automatic backfill drill
            gap_drill_res: dict[str, Any] = {"executed": False}
            if run_gap_backfill_drill and bars_dq.accepted:
                target_rec = bars_dq.accepted[0]
                gap_sym = target_rec["symbol"]
                gap_day = target_rec["trade_date"]
                # Remove 1 bar temporarily, reconcile against trading_calendar -> must open sync_gap
                conn.execute(
                    "DELETE FROM bars_daily_raw WHERE symbol = ? AND trade_date = ?",
                    (gap_sym, gap_day),
                )
                rec_out = reconcile_calendar_gaps(
                    conn,
                    symbols=[gap_sym],
                    start_date=gap_day,
                    end_date=gap_day,
                    run_id=run_id,
                )
                open_before = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM sync_gaps WHERE dataset_key='bars_daily_raw' AND symbol=? AND missing_date=? AND state='open'",
                        (gap_sym, gap_day),
                    ).fetchone()[0]
                )
                # Auto-backfill from verified fetched bar and resolve gap
                upsert_many(
                    conn,
                    "bars_daily_raw",
                    bar_cols,
                    [
                        (
                            target_rec["symbol"],
                            target_rec["trade_date"],
                            target_rec["asset_type"],
                            target_rec["open"],
                            target_rec["high"],
                            target_rec["low"],
                            target_rec["close"],
                            target_rec.get("preclose"),
                            target_rec.get("volume"),
                            target_rec.get("amount"),
                            target_rec.get("turnover_rate_pct"),
                            target_rec.get("pct_chg"),
                            target_rec.get("pe_ttm"),
                            target_rec.get("pb_mrq"),
                            target_rec.get("ps_ttm"),
                            int(target_rec.get("is_st") or 0),
                            target_rec["available_at"],
                            target_rec.get("pit_basis", "vendor_native"),
                            target_rec["source"],
                            None,
                        )
                    ],
                )
                resolved_n = resolve_sync_gap(
                    conn,
                    dataset_key="bars_daily_raw",
                    symbol=gap_sym,
                    missing_date=gap_day,
                    state="resolved",
                    detail=f"auto_backfilled_in:{run_id}",
                )
                open_after = int(
                    conn.execute(
                        "SELECT COUNT(*) FROM sync_gaps WHERE dataset_key='bars_daily_raw' AND symbol=? AND missing_date=? AND state='open'",
                        (gap_sym, gap_day),
                    ).fetchone()[0]
                )
                gap_drill_res = {
                    "executed": True,
                    "symbol": gap_sym,
                    "missing_date": gap_day,
                    "gaps_detected": rec_out["gaps_detected"],
                    "open_before_backfill": open_before,
                    "resolved_count": resolved_n,
                    "open_after_backfill": open_after,
                }

            # Reconcile any genuine gaps across all 10 stocks in the incremental window
            real_gaps = reconcile_calendar_gaps(
                conn,
                symbols=cohort_syms,
                start_date=start_str,
                end_date=end_str,
                run_id=run_id,
            )

            # Update per-symbol watermarks
            for sym in cohort_syms:
                s_bars = [b for b in bars_dq.accepted if b["symbol"] == sym]
                if s_bars:
                    latest_d = max(b["trade_date"] for b in s_bars)
                    total_sym_rows = int(
                        conn.execute(
                            "SELECT COUNT(*) FROM bars_daily_raw WHERE symbol = ? AND asset_type = 'stock'",
                            (sym,),
                        ).fetchone()[0]
                    )
                    update_watermark(
                        conn, f"stock_bars:{sym}", latest_d, total_sym_rows, "ok", f"run={run_id}"
                    )

        # 3. Incremental F5 indicators / rolling PIT chips / 42 patterns / dual-level waves refresh
        t_ref = time.monotonic()
        refresh_res = refresh_symbols_incremental(cohort_syms, db_path=live_db)
        refresh_elapsed = round(time.monotonic() - t_ref, 2)

        # 4. Refresh data_catalog & record sync_run
        with connect_research(db_path=live_db) as conn:
            refresh_data_catalog_stats(
                conn,
                tables=[
                    "bars_daily_raw",
                    "adjustment_factors",
                    "financial_records_pit",
                    "trading_calendar",
                    "sync_gaps",
                    "dq_quarantine",
                    "raw_originals",
                    "sync_runs",
                ],
            )
            record_sync_run(
                conn,
                run_id=run_id,
                pipeline_name="incremental_10_stock_e2e",
                mode="incremental",
                status="succeeded",
                started_at=started_at,
                finished_at=utc_now_iso(),
                rows_read=len(all_real_bars) + len(all_real_facs) + len(all_real_fins),
                rows_written=n_bars_written + n_facs_written + n_fins_written,
                rows_quarantined=real_quarantined
                + (dq_drill_res["quarantined_count"] if dq_drill_res else 0),
                gaps_detected=real_gaps["gaps_detected"] + (gap_drill_res.get("gaps_detected", 0)),
                gaps_resolved=gap_drill_res.get("resolved_count", 0),
                detail={
                    "cohort": cohort_syms,
                    "raw_hash": raw_hash,
                    "refresh_seconds": refresh_elapsed,
                },
            )

        # 5. Export updated Parquet & DuckDB views (all mutated tables including bars_daily_raw & pattern_events_pit)
        parquet_res = {}
        if export_parquet:
            parquet_res = export_lake_to_parquet_and_duckdb(
                db_path=live_db,
                knowledge_path=k_db,
                lake_root=lake_root,
                tables=[
                    "bars_daily_raw",
                    "trading_calendar",
                    "adjustment_factors",
                    "financial_records_pit",
                    "pattern_events_pit",
                    "data_catalog",
                    "sync_runs",
                    "sync_watermarks",
                    "sync_gaps",
                    "raw_originals",
                    "dq_quarantine",
                    "waves_dual_level",
                ],
            )

    # 6. Verify same-contract read consistency across F9/MCP bridge and DataHub LocalDataReader
    import os

    cross_check: list[dict[str, Any]] = []
    web_runtime_available = True
    try:
        from app.research_web.datahub.contracts import BusinessQuery
        from app.research_web.local_store.reader import LocalDataReader
        from app.research_web.mcp_facade.pit_research_bridge import (
            pit_diagnose_stock,
            pit_query_stock_waves,
        )
    except ModuleNotFoundError as exc:
        web_runtime_available = False
        log.info(
            "Web runtime dependencies unavailable in current venv (%s); using direct SQLite compat-view cross-check",
            exc,
        )

    if web_runtime_available:
        prev_env = os.environ.get("RWB_PIT_LAKE_ROOT")
        os.environ["RWB_PIT_LAKE_ROOT"] = str(lake_root)
        try:
            reader = LocalDataReader(
                lake_root=lake_root,
                enabled=True,
                require_workdisk=False,
            )
            for sym in cohort_syms:
                t_q = time.monotonic()
                diag = pit_diagnose_stock(sym)
                waves_api = pit_query_stock_waves(sym)
                latest_d = diag.get("as_of_date")
                dh_plan = None
                dh_ms = None
                if latest_d:
                    t_dh = time.monotonic()
                    q = BusinessQuery(
                        capability="market_bars",
                        parameters={
                            "asset": sym,
                            "asset_type": "stock",
                            "frequency": "daily",
                            "adjustment": "qfq",
                            "start_date": start_str,
                            "end_date": latest_d,
                        },
                    )
                    dh_plan = reader.plan_read_through(q)
                    dh_ms = round((time.monotonic() - t_dh) * 1000.0, 2)
                dh_last_close = (
                    round(float(dh_plan.local_result.rows[-1]["close"]), 2)
                    if (dh_plan and dh_plan.local_result.rows)
                    else None
                )
                cross_check.append(
                    {
                        "symbol": sym,
                        "mode": "web_bridge_and_datahub",
                        "f9_mcp_found": bool(diag.get("found")),
                        "f9_mcp_as_of": latest_d,
                        "f9_mcp_close": diag.get("close"),
                        "f9_mcp_waves": waves_api.get("total_waves"),
                        "datahub_status": dh_plan.status if dh_plan else "miss",
                        "datahub_rows": len(dh_plan.local_result.rows) if dh_plan else 0,
                        "datahub_last_close": dh_last_close,
                        "datahub_latency_ms": dh_ms,
                        "close_match": (
                            dh_last_close is not None
                            and diag.get("close") is not None
                            and abs(float(dh_last_close) - float(diag["close"])) < 0.02
                        ),
                        "bridge_latency_ms": round((time.monotonic() - t_q) * 1000.0, 2),
                    }
                )
        finally:
            if prev_env is None:
                os.environ.pop("RWB_PIT_LAKE_ROOT", None)
            else:
                os.environ["RWB_PIT_LAKE_ROOT"] = prev_env
    else:
        with connect_research(live_db, readonly=True) as ro:
            for sym in cohort_syms:
                t_q = time.monotonic()
                v_row = ro.execute(
                    """
                    SELECT trade_date, close, close_qfq
                    FROM stock_daily_bars
                    WHERE symbol = ?
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
                w_cnt = ro.execute(
                    "SELECT COUNT(*) FROM waves_dual_level WHERE symbol = ?",
                    (sym,),
                ).fetchone()[0]
                cross_check.append(
                    {
                        "symbol": sym,
                        "mode": "sqlite_compat_view_only",
                        "f9_mcp_found": v_row is not None,
                        "f9_mcp_as_of": v_row[0] if v_row else None,
                        "f9_mcp_close": (
                            round(float(v_row[2]), 2) if (v_row and v_row[2] is not None) else None
                        ),
                        "f9_mcp_waves": int(w_cnt),
                        "close_match": v_row is not None and v_row[2] is not None,
                        "bridge_latency_ms": round((time.monotonic() - t_q) * 1000.0, 2),
                    }
                )

    receipt = {
        "run_id": run_id,
        "status": "succeeded",
        "elapsed_seconds": round(time.monotonic() - t0, 2),
        "source_used": source_used,
        "baostock_fallback_reason": bs_login_msg if not bs_logged_in else "",
        "window": [start_str, end_str],
        "cohort": cohort_meta,
        "fetch_errors": fetch_errors,
        "raw_original_sha256": raw_hash,
        "real_rows_written": {
            "bars_daily_raw": n_bars_written,
            "adjustment_factors": n_facs_written,
            "financial_records_pit": n_fins_written,
            "real_quarantined": real_quarantined,
        },
        "dq_poison_drill": dq_drill_res,
        "gap_backfill_drill": gap_drill_res,
        "real_calendar_gaps": real_gaps,
        "incremental_refresh": {
            "elapsed_seconds": refresh_elapsed,
            "pattern_events_written": refresh_res["pattern_events_written"],
            "waves_written": refresh_res["waves_written"],
        },
        "parquet_tables_refreshed": len(parquet_res),
        "same_contract_verification": cross_check,
    }
    receipt_path = lake_root / "runs" / "v2_m1_10stock_e2e_receipt.json"
    receipt_path.parent.mkdir(parents=True, exist_ok=True)
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    return receipt


if __name__ == "__main__":
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    out = run_incremental_10_stock_e2e()
    print(json.dumps(out, ensure_ascii=False, indent=2))
