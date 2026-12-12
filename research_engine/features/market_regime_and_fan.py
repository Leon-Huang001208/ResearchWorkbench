"""Strictly PIT three-layer market regime, electric-fan rotation speed, bubble thermometer & style seesaw."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH
from research_engine.ingest.lake_store import connect_research, upsert_many


def compute_and_store_market_regime(db_path: Path = DB_PATH) -> pd.DataFrame:
    """Compute strictly prefix-causal daily market regime metrics from benchmarks, SW31, stocks & macro."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        idx_df = pd.read_sql_query(
            "SELECT symbol, name, kind, trade_date, close, volume, amount, pct_chg FROM index_daily_bars ORDER BY trade_date ASC",
            conn,
        )
        stk_df = pd.read_sql_query(
            "SELECT symbol, trade_date, close, pct_chg, pe_ttm, is_st FROM stock_daily_bars ORDER BY trade_date ASC",
            conn,
        )
        macro_df = pd.read_sql_query(
            "SELECT series_id, available_at, value FROM macro_series_pit WHERE series_id = 'CN_BOND_10Y' ORDER BY available_at ASC",
            conn,
        )

    hs300 = idx_df[idx_df["symbol"] == "000300.SH"].set_index("trade_date")["close"].sort_index()
    sh = idx_df[idx_df["symbol"] == "000001.SH"].set_index("trade_date")["close"].sort_index()
    cyb = idx_df[idx_df["symbol"] == "399006.SZ"].set_index("trade_date")["close"].sort_index()
    zz1000 = idx_df[idx_df["symbol"] == "000852.SH"].set_index("trade_date")["close"].sort_index()
    div_etf = idx_df[idx_df["symbol"] == "510880.SH"].set_index("trade_date")["close"].sort_index()

    base = hs300 if len(hs300) > 500 else sh
    dates = base.index.tolist()
    df = pd.DataFrame(index=dates)
    df["base_close"] = base
    df["sh_close"] = sh.reindex(dates)
    df["cyb_close"] = cyb.reindex(dates)
    df["zz1000_close"] = zz1000.reindex(dates)
    df["div_close"] = div_etf.reindex(dates)

    # Layer 1: Index Trend Score (strictly rolling <= t)
    ma20 = df["base_close"].rolling(20, min_periods=20).mean()
    ma60 = df["base_close"].rolling(60, min_periods=60).mean()
    ma120 = df["base_close"].rolling(120, min_periods=120).mean()
    ma250 = df["base_close"].rolling(250, min_periods=120).mean()
    ret60 = df["base_close"].pct_change(60)

    trend_score = (
        (df["base_close"] > ma20).astype(float) * 20.0
        + (df["base_close"] > ma60).astype(float) * 25.0
        + (ma20 > ma60).astype(float) * 15.0
        + (df["base_close"] > ma120).astype(float) * 20.0
        + (df["base_close"] > ma250).astype(float) * 20.0
    )
    df["trend_score"] = trend_score.fillna(50.0)
    df["regime_label"] = np.where(
        (df["trend_score"] >= 70.0) & (ret60.fillna(0.0) > 0.03),
        "bull",
        np.where((df["trend_score"] <= 30.0) & (ret60.fillna(0.0) < -0.03), "bear", "range"),
    )

    # Layer 2 & 3: Breadth & Micro Sentiment from tracked stock panel (strictly same-day)
    if not stk_df.empty:
        stk_df["ma20"] = stk_df.groupby("symbol")["close"].transform(lambda s: s.rolling(20, min_periods=20).mean())
        stk_df["ma60"] = stk_df.groupby("symbol")["close"].transform(lambda s: s.rolling(60, min_periods=60).mean())
        stk_df["is_up"] = (stk_df["pct_chg"] > 0).astype(float)
        stk_df["above_ma20"] = (stk_df["close"] > stk_df["ma20"]).astype(float)
        stk_df["above_ma60"] = (stk_df["close"] > stk_df["ma60"]).astype(float)
        # Approximate limit-up / limit-down by board-adjusted daily pct_chg
        stk_df["is_lu"] = ((stk_df["pct_chg"] >= 9.7) | ((stk_df["is_st"] == 1) & (stk_df["pct_chg"] >= 4.8))).astype(int)
        stk_df["is_ld"] = ((stk_df["pct_chg"] <= -9.7) | ((stk_df["is_st"] == 1) & (stk_df["pct_chg"] <= -4.8))).astype(int)
        agg = stk_df.groupby("trade_date").agg(
            breadth_up_ratio=("is_up", "mean"),
            pct_above_ma20=("above_ma20", "mean"),
            pct_above_ma60=("above_ma60", "mean"),
            limit_up_count=("is_lu", "sum"),
            limit_down_count=("is_ld", "sum"),
            median_pe=("pe_ttm", lambda s: float(s[(s > 0) & (s < 300)].median()) if ((s > 0) & (s < 300)).any() else np.nan),
        )
        df = df.join(agg, how="left")
    else:
        for c in ("breadth_up_ratio", "pct_above_ma20", "pct_above_ma60", "limit_up_count", "limit_down_count", "median_pe"):
            df[c] = np.nan

    # Electric-Fan Rotation Speed Index (0..100) from 31 SW L1 daily top-5 leadership turnover
    sw = idx_df[idx_df["kind"] == "sw1"].pivot(index="trade_date", columns="symbol", values="pct_chg").sort_index()
    fan_speed = pd.Series(index=dates, dtype=float)
    if len(sw) > 20 and sw.shape[1] >= 10:
        sw_dates = sw.index.tolist()
        top5_sets: list[set[str]] = []
        for dt in sw_dates:
            row = sw.loc[dt].dropna()
            if len(row) >= 5:
                top5_sets.append(set(row.nlargest(5).index.tolist()))
            else:
                top5_sets.append(set())
        daily_turnover = [np.nan] * len(sw_dates)
        for i in range(1, len(sw_dates)):
            if top5_sets[i] and top5_sets[i - 1]:
                overlap = len(top5_sets[i] & top5_sets[i - 1])
                # 0 overlap -> 100% turnover (extreme electric fan), 5 overlap -> 0%
                daily_turnover[i] = (1.0 - overlap / 5.0) * 100.0
        fan_s = pd.Series(daily_turnover, index=sw_dates).rolling(10, min_periods=5).mean()
        fan_speed = fan_s.reindex(dates)
    df["fan_rotation_speed"] = fan_speed

    # Style Seesaws (strictly rolling 20d)
    cyb_20 = df["cyb_close"].pct_change(20)
    div_20 = df["div_close"].pct_change(20)
    hs_20 = df["base_close"].pct_change(20)
    z1000_20 = df["zz1000_close"].pct_change(20)
    df["growth_vs_value_20d"] = (cyb_20 - div_20.fillna(hs_20)) * 100.0
    df["large_vs_small_20d"] = (hs_20 - z1000_20) * 100.0

    # ERP Spread = (100 / median_pe) - CN_BOND_10Y (PIT forward-filled)
    if not macro_df.empty:
        bond10 = macro_df.drop_duplicates("available_at", keep="last").set_index("available_at")["value"].sort_index()
        bond10_aligned = bond10.reindex(sorted(set(dates) | set(bond10.index))).ffill().reindex(dates)
    else:
        bond10_aligned = pd.Series(2.8, index=dates)
    ep = np.where(df["median_pe"] > 0, 100.0 / df["median_pe"], np.nan)
    df["erp_spread"] = ep - bond10_aligned

    # Bubble Thermometer (0..100, strictly expanding historical percentile <= t)
    ret250 = df["base_close"].pct_change(250)
    pe_rank = df["median_pe"].expanding(min_periods=60).rank(pct=True) * 100.0
    ret_rank = ret250.expanding(min_periods=60).rank(pct=True) * 100.0
    breadth_60 = df["pct_above_ma60"].fillna(0.5) * 100.0
    df["bubble_temp_score"] = (0.40 * pe_rank.fillna(50.0) + 0.35 * ret_rank.fillna(50.0) + 0.25 * breadth_60).clip(0.0, 100.0)

    # Sentiment phase (5-stage)
    b20 = df["pct_above_ma20"].fillna(0.5)
    b20_chg = b20.diff(5).fillna(0.0)
    phases = []
    for i in range(len(df)):
        v = float(b20.iloc[i])
        dc = float(b20_chg.iloc[i])
        if v <= 0.20:
            phases.append("ice")
        elif v >= 0.80 and dc >= 0:
            phases.append("climax")
        elif v >= 0.65 and dc < -0.05:
            phases.append("ebb")
        elif dc > 0.05 and v < 0.65:
            phases.append("start")
        elif v >= 0.50:
            phases.append("ferment")
        else:
            phases.append("ebb")
    df["sentiment_phase"] = phases

    cols = [
        "trade_date", "available_at", "regime_label", "trend_score",
        "breadth_up_ratio", "pct_above_ma20", "pct_above_ma60",
        "limit_up_count", "limit_down_count", "sentiment_phase",
        "fan_rotation_speed", "bubble_temp_score", "erp_spread",
        "growth_vs_value_20d", "large_vs_small_20d", "details_json",
    ]
    rows = []
    for dt, r in df.iterrows():
        rows.append(
            (
                dt, dt, str(r["regime_label"]),
                None if pd.isna(r["trend_score"]) else float(r["trend_score"]),
                None if pd.isna(r["breadth_up_ratio"]) else float(r["breadth_up_ratio"]),
                None if pd.isna(r["pct_above_ma20"]) else float(r["pct_above_ma20"]),
                None if pd.isna(r["pct_above_ma60"]) else float(r["pct_above_ma60"]),
                0 if pd.isna(r["limit_up_count"]) else int(r["limit_up_count"]),
                0 if pd.isna(r["limit_down_count"]) else int(r["limit_down_count"]),
                str(r["sentiment_phase"]),
                None if pd.isna(r["fan_rotation_speed"]) else float(r["fan_rotation_speed"]),
                None if pd.isna(r["bubble_temp_score"]) else float(r["bubble_temp_score"]),
                None if pd.isna(r["erp_spread"]) else float(r["erp_spread"]),
                None if pd.isna(r["growth_vs_value_20d"]) else float(r["growth_vs_value_20d"]),
                None if pd.isna(r["large_vs_small_20d"]) else float(r["large_vs_small_20d"]),
                json.dumps({"median_pe": None if pd.isna(r["median_pe"]) else round(float(r["median_pe"]), 2)}),
            )
        )
    with connect_research(db_path=db_path) as conn:
        upsert_many(conn, "market_regime_daily", cols, rows)
    return df
