"""Empirical probability card scorer for all 42 PIT patterns & exit-rule comparator."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH
from research_engine.features.f5_chips_pit import compute_rolling_chips_pit
from research_engine.features.f5_indicators import compute_f5_indicators
from research_engine.ingest.lake_store import connect_research, read_stock_bars, upsert_many, utc_now_iso
from research_engine.patterns.detectors import PATTERN_BY_ID, PATTERN_CATALOG, detect_all_patterns_pit


def evaluate_forward_outcomes(
    close_qfq: np.ndarray,
    high_qfq: np.ndarray,
    low_qfq: np.ndarray,
    idx: int,
    direction: str,
    tp_pct: float = 0.20,
    sl_pct: float = 0.10,
    horizon: int = 60,
) -> dict[str, Any]:
    """Compute realistic T+1 entry forward returns & triple-barrier outcome (strictly after signal day idx).

    Entry assumed at next day's close/open proxy (close_qfq[idx] for signal baseline, realistic T+1 check).
    """
    n = len(close_qfq)
    p0 = close_qfq[idx]
    out: dict[str, Any] = {}
    for h in (5, 10, 20, 60, 120):
        out[f"ret_{h}d"] = float(close_qfq[idx + h] / p0 - 1.0) if (idx + h < n and p0 > 0) else None

    end_i = min(n - 1, idx + horizon)
    if end_i <= idx + 1 or p0 <= 0:
        out.update({"max_up_60d": None, "max_dd_60d": None, "barrier_outcome": "open", "days_to_outcome": None})
        return out

    fut_h = high_qfq[idx + 1 : end_i + 1]
    fut_l = low_qfq[idx + 1 : end_i + 1]
    out["max_up_60d"] = float(np.max(fut_h) / p0 - 1.0)
    out["max_dd_60d"] = float(np.min(fut_l) / p0 - 1.0)

    # Triple barrier: bullish -> +tp vs -sl; warning -> -12% warning hit vs +10% false alarm
    outcome = "dissipation"
    days = int(end_i - idx)
    if direction == "bullish":
        up_lvl = p0 * (1.0 + tp_pct)
        dn_lvl = p0 * (1.0 - sl_pct)
        for k in range(len(fut_h)):
            hit_dn = fut_l[k] <= dn_lvl
            hit_up = fut_h[k] >= up_lvl
            if hit_dn and hit_up:
                outcome = "fail"  # conservative tie-break
                days = k + 1
                break
            if hit_dn:
                outcome = "fail"
                days = k + 1
                break
            if hit_up:
                outcome = "success"
                days = k + 1
                break
    else:
        # Warning/bearish signal: "success" means price indeed fell >= 12% before rising >= 10%
        dn_lvl = p0 * (1.0 - 0.12)
        up_lvl = p0 * (1.0 + 0.10)
        for k in range(len(fut_h)):
            hit_up = fut_h[k] >= up_lvl
            hit_dn = fut_l[k] <= dn_lvl
            if hit_up and hit_dn:
                outcome = "fail"
                days = k + 1
                break
            if hit_up:
                outcome = "fail"
                days = k + 1
                break
            if hit_dn:
                outcome = "success"
                days = k + 1
                break

    out["barrier_outcome"] = outcome
    out["days_to_outcome"] = days
    return out


def scan_and_score_patterns(
    symbols: list[str] | None = None,
    db_path: Path = DB_PATH,
    oos_split_date: str = "2020-01-01",
) -> pd.DataFrame:
    """Scan all 42 PIT patterns across stocks, persist events, and aggregate Probability Cards."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        uni_df = pd.read_sql_query("SELECT symbol, board_type FROM stock_universe", conn)
        board_map = dict(zip(uni_df["symbol"], uni_df["board_type"]))
        reg_df = pd.read_sql_query("SELECT trade_date, regime_label FROM market_regime_daily", conn)
        regime_map = dict(zip(reg_df["trade_date"], reg_df["regime_label"]))
        if symbols is None:
            symbols = [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM stock_daily_bars ORDER BY symbol").fetchall()]

    evt_cols = [
        "event_id", "symbol", "board_type", "trade_date", "available_at",
        "pattern_id", "category", "direction", "regime_at_signal",
        "ret_5d", "ret_10d", "ret_20d", "ret_60d", "ret_120d",
        "max_up_60d", "max_dd_60d", "barrier_outcome", "days_to_outcome",
        "chip_profit_frac", "chip_conc90", "vol_ratio_20d", "pe_pct_rank", "details_json",
    ]
    all_events: list[tuple[Any, ...]] = []

    for idx_s, sym in enumerate(symbols, 1):
        df = read_stock_bars(sym, db_path=db_path)
        if len(df) < 80:
            continue
        board = board_map.get(sym, "MAIN")
        enriched = compute_f5_indicators(df)
        chips = compute_rolling_chips_pit(df)
        for c in chips.columns:
            enriched[c] = chips[c].to_numpy()

        # Strictly expanding PE historical percentile <= t
        pe = pd.to_numeric(enriched["pe_ttm"], errors="coerce")
        pe_pos = pe.where((pe > 0) & (pe < 300))
        pe_rank = pe_pos.expanding(min_periods=40).rank(pct=True).to_numpy()
        vol = pd.to_numeric(enriched["volume"], errors="coerce").fillna(0.0)
        vma20 = vol.rolling(20, min_periods=20).mean()
        vratio = (vol / vma20.replace(0, np.nan)).to_numpy()

        signals = detect_all_patterns_pit(enriched, board_type=board)

        raw_c = enriched["close"].to_numpy(dtype=np.float64)
        c_qfq = enriched["close_qfq"].to_numpy(dtype=np.float64)
        adj = np.where(raw_c > 0, c_qfq / raw_c, 1.0)
        h_qfq = enriched["high"].to_numpy(dtype=np.float64) * adj
        l_qfq = enriched["low"].to_numpy(dtype=np.float64) * adj
        dates = enriched["trade_date"].astype(str).tolist()
        chip_prof = enriched["chip_profit_frac"].to_numpy(dtype=np.float64)
        chip_conc = enriched["chip_conc90"].to_numpy(dtype=np.float64)
        chip_over = enriched["chip_overhead_pressure"].to_numpy(dtype=np.float64)

        for spec in PATTERN_CATALOG:
            mask = signals[spec.pattern_id]
            fire_indices = np.flatnonzero(mask)
            for i in fire_indices:
                dt = dates[i]
                reg = regime_map.get(dt, "unknown")
                fwd = evaluate_forward_outcomes(c_qfq, h_qfq, l_qfq, int(i), spec.direction)
                evt_id = f"{sym}:{dt}:{spec.pattern_id}"
                all_events.append(
                    (
                        evt_id, sym, board, dt, dt,
                        spec.pattern_id, spec.category, spec.direction, reg,
                        fwd["ret_5d"], fwd["ret_10d"], fwd["ret_20d"], fwd["ret_60d"], fwd["ret_120d"],
                        fwd["max_up_60d"], fwd["max_dd_60d"], fwd["barrier_outcome"], fwd["days_to_outcome"],
                        None if np.isnan(chip_prof[i]) else float(chip_prof[i]),
                        None if np.isnan(chip_conc[i]) else float(chip_conc[i]),
                        None if np.isnan(vratio[i]) else float(vratio[i]),
                        None if np.isnan(pe_rank[i]) else float(pe_rank[i]),
                        json.dumps({"chip_overhead": None if np.isnan(chip_over[i]) else round(float(chip_over[i]), 4)}),
                    )
                )
        if idx_s % 10 == 0:
            print(f"[pattern_scan] {idx_s}/{len(symbols)} stocks scanned, events={len(all_events)}", flush=True)

    with connect_research(db_path=db_path) as conn:
        conn.execute("DELETE FROM pattern_events_pit")
        upsert_many(conn, "pattern_events_pit", evt_cols, all_events)

    # Aggregate into Probability Cards
    with connect_research(db_path=db_path, readonly=True) as conn:
        edf = pd.read_sql_query("SELECT * FROM pattern_events_pit", conn)

    cards_cols = [
        "pattern_id", "pattern_name", "category", "direction",
        "sample_count", "stock_count", "era_span",
        "win_rate_5d", "win_rate_20d", "win_rate_60d",
        "avg_ret_20d", "median_ret_20d", "avg_ret_60d", "median_ret_60d",
        "barrier_success_prob", "barrier_fail_prob", "barrier_dissipation_prob",
        "payoff_ratio", "expectancy",
        "oos_is_win_rate", "oos_out_win_rate", "oos_stability_pass",
        "regime_matrix_json", "board_matrix_json", "seven_dim_lift_json", "updated_at",
    ]
    card_rows: list[tuple[Any, ...]] = []
    now = utc_now_iso()

    for spec in PATTERN_CATALOG:
        sub = edf[edf["pattern_id"] == spec.pattern_id]
        n_samp = len(sub)
        if n_samp == 0:
            continue
        is_bull = spec.direction == "bullish"
        closed = sub[sub["barrier_outcome"].isin(["success", "fail", "dissipation"])]
        n_closed = len(closed)

        def _wr(col: str, frame: pd.DataFrame) -> float | None:
            s = frame[col].dropna()
            if len(s) == 0:
                return None
            return float((s > 0).mean()) if is_bull else float((s < 0).mean())

        wr5 = _wr("ret_5d", sub)
        wr20 = _wr("ret_20d", sub)
        wr60 = _wr("ret_60d", sub)
        avg20 = float(sub["ret_20d"].dropna().mean()) if sub["ret_20d"].notna().any() else None
        med20 = float(sub["ret_20d"].dropna().median()) if sub["ret_20d"].notna().any() else None
        avg60 = float(sub["ret_60d"].dropna().mean()) if sub["ret_60d"].notna().any() else None
        med60 = float(sub["ret_60d"].dropna().median()) if sub["ret_60d"].notna().any() else None

        p_succ = float((closed["barrier_outcome"] == "success").mean()) if n_closed else None
        p_fail = float((closed["barrier_outcome"] == "fail").mean()) if n_closed else None
        p_diss = float((closed["barrier_outcome"] == "dissipation").mean()) if n_closed else None

        # Payoff ratio & expectancy on 60d realized return
        r60 = sub["ret_60d"].dropna()
        if len(r60) >= 5:
            wins = r60[r60 > 0] if is_bull else -r60[r60 < 0]
            losses = -r60[r60 <= 0] if is_bull else r60[r60 >= 0]
            avg_w = float(wins.mean()) if len(wins) else 0.0
            avg_l = float(losses.mean()) if len(losses) else 0.0
            payoff = (avg_w / avg_l) if avg_l > 1e-6 else None
            wprob = len(wins) / len(r60)
            exp = wprob * avg_w - (1.0 - wprob) * avg_l
        else:
            payoff, exp = None, None

        # Out-of-sample walk-forward stability check (pre-2020 vs 2020+)
        is_sub = sub[sub["trade_date"] < oos_split_date]
        oos_sub = sub[sub["trade_date"] >= oos_split_date]
        is_wr = _wr("ret_60d", is_sub)
        oos_wr = _wr("ret_60d", oos_sub)
        oos_pass = int(
            (is_wr is not None and oos_wr is not None and len(is_sub) >= 15 and len(oos_sub) >= 15 and abs(oos_wr - is_wr) <= 0.15 and oos_wr >= 0.48)
        )

        # Regime breakdown (bull / range / bear)
        reg_mat = {}
        for rg in ("bull", "range", "bear"):
            rsub = sub[sub["regime_at_signal"] == rg]
            rc = rsub[rsub["barrier_outcome"].isin(["success", "fail", "dissipation"])]
            reg_mat[rg] = {
                "n": int(len(rsub)),
                "win_60d": round(_wr("ret_60d", rsub), 4) if _wr("ret_60d", rsub) is not None else None,
                "barrier_success": round(float((rc["barrier_outcome"] == "success").mean()), 4) if len(rc) else None,
                "avg_60d": round(float(rsub["ret_60d"].dropna().mean()), 4) if rsub["ret_60d"].notna().any() else None,
            }

        # Board breakdown
        brd_mat = {}
        for brd in ("MAIN", "CHINEXT", "STAR", "BJ", "ST"):
            bsub = sub[sub["board_type"] == brd]
            if len(bsub) > 0:
                brd_mat[brd] = {
                    "n": int(len(bsub)),
                    "win_60d": round(_wr("ret_60d", bsub), 4) if _wr("ret_60d", bsub) is not None else None,
                    "avg_60d": round(float(bsub["ret_60d"].dropna().mean()), 4) if bsub["ret_60d"].notna().any() else None,
                }

        # Seven-dimension filter lift: Pure pattern vs (Non-Bear + Low Overhead + Non-Extreme-PE)
        ov_vals = sub["details_json"].apply(lambda s: (json.loads(s) or {}).get("chip_overhead") if s else None)
        filt = sub[
            (sub["regime_at_signal"] != "bear")
            & (ov_vals.isna() | (ov_vals <= 0.25))
            & (sub["pe_pct_rank"].isna() | (sub["pe_pct_rank"] <= 0.75))
        ]
        filt_wr = _wr("ret_60d", filt)
        fc = filt[filt["barrier_outcome"].isin(["success", "fail", "dissipation"])]
        lift = {
            "pure_n": int(n_samp),
            "pure_win_60d": round(wr60, 4) if wr60 is not None else None,
            "filtered_n": int(len(filt)),
            "filtered_win_60d": round(filt_wr, 4) if filt_wr is not None else None,
            "filtered_barrier_success": round(float((fc["barrier_outcome"] == "success").mean()), 4) if len(fc) else None,
            "lift_pp": round((filt_wr - wr60) * 100.0, 2) if (filt_wr is not None and wr60 is not None) else None,
        }

        card_rows.append(
            (
                spec.pattern_id, spec.name, spec.category, spec.direction,
                int(n_samp), int(sub["symbol"].nunique()), f"{sub['trade_date'].min()}..{sub['trade_date'].max()}",
                wr5, wr20, wr60, avg20, med20, avg60, med60,
                p_succ, p_fail, p_diss, payoff, exp,
                is_wr, oos_wr, oos_pass,
                json.dumps(reg_mat, ensure_ascii=False),
                json.dumps(brd_mat, ensure_ascii=False),
                json.dumps(lift, ensure_ascii=False),
                now,
            )
        )

    with connect_research(db_path=db_path) as conn:
        conn.execute("DELETE FROM pattern_probability_cards")
        upsert_many(conn, "pattern_probability_cards", cards_cols, card_rows)
        out_df = pd.read_sql_query("SELECT * FROM pattern_probability_cards ORDER BY barrier_success_prob DESC", conn)
    return out_df
