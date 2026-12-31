"""Dynamic QFQ/HFQ adjustment engine and unified PIT bar/calendar readers."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH

from ._facade import _facade


def apply_dynamic_adjustment(
    bars_df: pd.DataFrame,
    factors_df: pd.DataFrame | None,
    *,
    adjust: str = "qfq",
    as_of: str | None = None,
) -> pd.DataFrame:
    """Compute dynamic QFQ or HFQ OHLC from raw unadjusted bars + standalone `adjustment_factors`.

    Mathematical contract:
    - `bars_daily_raw` stores raw unadjusted OHLCV only.
    - `adjustment_factors` stores piecewise-constant step factors `(trade_date, adj_factor, cum_factor)`.
    - For any date `t`, lookup the latest factor row with `factor.trade_date <= t` (step function).
    - Dynamic QFQ anchored at `as_of` (default: latest bar date in `bars_df`):
        ratio(t) = cum_factor(t) / cum_factor(anchor_date)
      Note: if `factor_contract == 'baostock_fore_v1'` and `as_of is None`, and the latest `adj_factor`
      differs from 1.0 (e.g., suspended stock whose last bar precedes a later corporate action),
      `adj_factor(t)` preserves exact `< 1e-12` parity with `close_qfq`.
    - Dynamic HFQ (anchored at listing / earliest factor = 1.0):
        ratio(t) = cum_factor(t)
    - Volume and amount are NEVER price-adjusted (remain raw shares / CNY).
    """
    adj_mode = str(adjust or "none").strip().lower()
    if adj_mode not in {"none", "qfq", "hfq"}:
        raise ValueError(f"unsupported_adjustment:{adjust}")
    out = bars_df.copy()
    if out.empty:
        out["adj_factor"] = pd.Series(dtype=float)
        out["close_qfq"] = pd.Series(dtype=float)
        return out

    out = out.sort_values("trade_date").reset_index(drop=True)
    dates = out["trade_date"].astype(str).to_numpy()

    if factors_df is None or factors_df.empty:
        step_adj = np.ones(len(out), dtype=np.float64)
        step_cum = np.ones(len(out), dtype=np.float64)
        has_non_unit_tail = False
    else:
        fdf = factors_df.sort_values("trade_date").reset_index(drop=True)
        f_dates = fdf["trade_date"].astype(str).to_numpy()
        f_adj = pd.to_numeric(fdf["adj_factor"], errors="coerce").to_numpy(dtype=np.float64)
        if "cum_factor" in fdf.columns and fdf["cum_factor"].notna().all():
            f_cum = pd.to_numeric(fdf["cum_factor"], errors="coerce").to_numpy(dtype=np.float64)
        else:
            f0 = f_adj[0] if len(f_adj) > 0 and f_adj[0] > 0 else 1.0
            f_cum = f_adj / f0
        idx = np.searchsorted(f_dates, dates, side="right") - 1
        idx = np.clip(idx, 0, len(f_dates) - 1)
        step_adj = f_adj[idx]
        step_cum = f_cum[idx]
        # If anchor is explicitly None and the latest bar's stored fore factor is != 1.0
        # (historical BaoStock foreAdjustFactor where last bar < latest corporate action),
        # `step_adj` is already anchored to the vendor's latest corporate action date.
        has_non_unit_tail = bool(len(step_adj) > 0 and abs(float(step_adj[-1]) - 1.0) > 1e-9)

    if as_of is not None:
        anchor_candidates = np.flatnonzero(dates <= str(as_of))
        if len(anchor_candidates) == 0:
            raise ValueError(f"no_bars_on_or_before_as_of:{as_of}")
        anchor_idx = int(anchor_candidates[-1])
        qfq_mult = step_cum / step_cum[anchor_idx]
    elif has_non_unit_tail:
        qfq_mult = step_adj
    else:
        qfq_mult = step_cum / step_cum[-1]

    out["adj_factor"] = qfq_mult
    out["close_qfq"] = (
        pd.to_numeric(out["close"], errors="coerce").to_numpy(dtype=np.float64) * qfq_mult
    )

    if adj_mode == "none":
        return out

    mult = qfq_mult if adj_mode == "qfq" else step_cum
    for col in ("open", "high", "low", "close", "preclose"):
        if col in out.columns:
            vals = pd.to_numeric(out[col], errors="coerce").to_numpy(dtype=np.float64)
            out[col] = vals * mult
    return out


def read_stock_bars(
    symbol: str,
    db_path: Path = DB_PATH,
    as_of: str | None = None,
    *,
    adjust: str = "none",
) -> pd.DataFrame:
    """Strictly PIT-filtered stock daily bars with dynamic `adj_factor` and `close_qfq`.

    Reads `bars_daily_raw` + `adjustment_factors` when available, falling back cleanly
    to legacy `stock_daily_bars` for older databases.
    """
    fac = _facade()
    sym = fac.normalize_canonical_symbol(symbol)
    with fac.connect_research(db_path=db_path, readonly=True) as conn:
        use_v2 = fac._table_exists_as_table(conn, "bars_daily_raw")
        if use_v2:
            if as_of:
                bars = pd.read_sql_query(
                    """
                    SELECT symbol, trade_date, available_at, open, high, low, close, preclose,
                           volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                           is_st, source
                    FROM bars_daily_raw
                    WHERE symbol = ? AND +asset_type = 'stock' AND available_at <= ?
                    ORDER BY trade_date ASC
                    """,
                    conn,
                    params=(sym, as_of),
                )
                factors = pd.read_sql_query(
                    """
                    SELECT trade_date, adj_factor, cum_factor, ex_div_date, factor_contract
                    FROM adjustment_factors
                    WHERE symbol = ? AND available_at <= ?
                    ORDER BY trade_date ASC
                    """,
                    conn,
                    params=(sym, as_of),
                )
            else:
                bars = pd.read_sql_query(
                    """
                    SELECT symbol, trade_date, available_at, open, high, low, close, preclose,
                           volume, amount, turnover_rate_pct, pct_chg, pe_ttm, pb_mrq, ps_ttm,
                           is_st, source
                    FROM bars_daily_raw
                    WHERE symbol = ? AND +asset_type = 'stock'
                    ORDER BY trade_date ASC
                    """,
                    conn,
                    params=(sym,),
                )
                factors = pd.read_sql_query(
                    """
                    SELECT trade_date, adj_factor, cum_factor, ex_div_date, factor_contract
                    FROM adjustment_factors
                    WHERE symbol = ?
                    ORDER BY trade_date ASC
                    """,
                    conn,
                    params=(sym,),
                )
            if not bars.empty:
                return fac.apply_dynamic_adjustment(bars, factors, adjust=adjust, as_of=as_of)

        # Fallback to legacy table/view if V2 table is empty or absent
        if as_of:
            df = pd.read_sql_query(
                """
                SELECT * FROM stock_daily_bars
                WHERE symbol = ? AND available_at <= ?
                ORDER BY trade_date ASC
                """,
                conn,
                params=(sym, as_of),
            )
        else:
            df = pd.read_sql_query(
                "SELECT * FROM stock_daily_bars WHERE symbol = ? ORDER BY trade_date ASC",
                conn,
                params=(sym,),
            )
    return df


def read_index_bars(
    symbol: str,
    db_path: Path = DB_PATH,
    as_of: str | None = None,
) -> pd.DataFrame:
    with _facade().connect_research(db_path=db_path, readonly=True) as conn:
        if as_of:
            df = pd.read_sql_query(
                """
                SELECT * FROM index_daily_bars
                WHERE symbol = ? AND available_at <= ?
                ORDER BY trade_date ASC
                """,
                conn,
                params=(symbol, as_of),
            )
        else:
            df = pd.read_sql_query(
                "SELECT * FROM index_daily_bars WHERE symbol = ? ORDER BY trade_date ASC",
                conn,
                params=(symbol,),
            )
    return df


def read_trading_calendar(
    db_path: Path = DB_PATH,
    *,
    market: str = "CN",
    start_date: str | None = None,
    end_date: str | None = None,
    trading_only: bool = True,
) -> list[str]:
    """Read trading dates from `trading_calendar`."""
    with _facade().connect_research(db_path=db_path, readonly=True) as conn:
        clauses = ["market = ?"]
        params: list[Any] = [market]
        if trading_only:
            clauses.append("is_trading_day = 1")
        if start_date:
            clauses.append("trade_date >= ?")
            params.append(start_date)
        if end_date:
            clauses.append("trade_date <= ?")
            params.append(end_date)
        rows = conn.execute(
            f"SELECT trade_date FROM trading_calendar WHERE {' AND '.join(clauses)} ORDER BY trade_date ASC",
            params,
        ).fetchall()
    return [str(r[0]) for r in rows]
