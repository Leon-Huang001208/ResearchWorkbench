"""Single-pass multi-core PIT compute engine for full-market (5,584 A-shares) scaling.

Computes F5 15 indicators + rolling PIT chips ONCE per stock across N worker processes,
simultaneously emitting:
  1. All 42 PIT pattern events (`pattern_events_pit`)
  2. Dual-level waves + Beta stripping + 3-stage PIT attribution (`waves_dual_level`)
  3. Deep-drawdown (>=30%) trifurcation records
Then aggregates `pattern_probability_cards` per pattern_id with bounded memory (safe for 10M+ events).
"""

from __future__ import annotations

import json
import time
from concurrent.futures import ProcessPoolExecutor, as_completed
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH
from research_engine.attribution.quant_three_stage import SW1_NAME_TO_CODE
from research_engine.features.f5_chips_pit import compute_rolling_chips_pit
from research_engine.features.f5_indicators import compute_f5_indicators
from research_engine.ingest.lake_store import connect_research, read_stock_bars, upsert_many, utc_now_iso
from research_engine.patterns.detectors import PATTERN_CATALOG, detect_all_patterns_pit
from research_engine.patterns.probability_scorer import evaluate_forward_outcomes
from research_engine.waves.segment_dual_level import (
    compute_interval_return,
    segment_short_impulse_waves,
    segment_trend_waves,
)

EVT_COLS = [
    "event_id", "symbol", "board_type", "trade_date", "available_at",
    "pattern_id", "category", "direction", "regime_at_signal",
    "ret_5d", "ret_10d", "ret_20d", "ret_60d", "ret_120d",
    "max_up_60d", "max_dd_60d", "barrier_outcome", "days_to_outcome",
    "chip_profit_frac", "chip_conc90", "vol_ratio_20d", "pe_pct_rank", "details_json",
]

WAVE_COLS = [
    "wave_id", "symbol", "board_type", "level", "direction",
    "t_start", "t_end", "trading_days", "start_price", "end_price",
    "ret_total", "ret_market_beta", "ret_industry_beta", "ret_alpha",
    "max_drawdown_in_wave", "regime_at_start", "era_id",
    "dominant_drivers_json", "capital_type", "is_signal_led",
    "pre_start_pit_json", "mid_pit_json", "turn_pit_json", "confidence",
]

# Worker-local cached lookup tables (loaded once per worker process)
_WORKER_CTX: dict[str, Any] = {}


def _init_worker(db_str: str) -> None:
    db_path = Path(db_str)
    with connect_research(db_path=db_path, readonly=True) as conn:
        uni_df = pd.read_sql_query("SELECT symbol, name, board_type, sector_sw1 FROM stock_universe", conn)
        reg_df = pd.read_sql_query("SELECT trade_date, regime_label, bubble_temp_score FROM market_regime_daily", conn)
        idx_df = pd.read_sql_query(
            "SELECT symbol, trade_date, close FROM index_daily_bars WHERE kind IN ('benchmark', 'sw1') ORDER BY trade_date ASC",
            conn,
        )
    idx_series: dict[str, pd.Series] = {}
    for sym_i, grp in idx_df.groupby("symbol"):
        idx_series[str(sym_i)] = grp.drop_duplicates("trade_date").set_index("trade_date")["close"].sort_index()
    _WORKER_CTX["db_path"] = db_path
    _WORKER_CTX["uni_map"] = uni_df.set_index("symbol").to_dict(orient="index")
    _WORKER_CTX["reg_map"] = reg_df.set_index("trade_date").to_dict(orient="index")
    _WORKER_CTX["idx_series"] = idx_series
    _WORKER_CTX["mkt_s"] = idx_series.get("000300.SH", idx_series.get("000001.SH", pd.Series(dtype=float)))


def _process_shard(symbols: list[str]) -> tuple[list[tuple[Any, ...]], list[tuple[Any, ...]], list[dict[str, Any]]]:
    db_path: Path = _WORKER_CTX["db_path"]
    uni_map = _WORKER_CTX["uni_map"]
    reg_map = _WORKER_CTX["reg_map"]
    idx_series = _WORKER_CTX["idx_series"]
    mkt_s = _WORKER_CTX["mkt_s"]

    # Bulk-read LHB, financials, holders only for symbols in this shard
    placeholders = ",".join(["?"] * len(symbols))
    with connect_research(db_path=db_path, readonly=True) as conn:
        lhb_df = pd.read_sql_query(
            f"SELECT symbol, trade_date, available_at, net_buy, interpretation, reason FROM dragon_tiger_pit WHERE symbol IN ({placeholders})",
            conn,
            params=symbols,
        )
        fin_df = pd.read_sql_query(
            f"SELECT symbol, available_at, report_type, roe_avg, yoy_ni, forecast_chg_up FROM financials_pit WHERE symbol IN ({placeholders}) ORDER BY available_at ASC",
            conn,
            params=symbols,
        )
        hld_df = pd.read_sql_query(
            f"SELECT symbol, available_at, holder_chg_pct FROM holder_count_pit WHERE symbol IN ({placeholders}) ORDER BY available_at ASC",
            conn,
            params=symbols,
        )
    lhb_by_sym = {s: g for s, g in lhb_df.groupby("symbol")} if not lhb_df.empty else {}
    fin_by_sym = {s: g for s, g in fin_df.groupby("symbol")} if not fin_df.empty else {}
    hld_by_sym = {s: g for s, g in hld_df.groupby("symbol")} if not hld_df.empty else {}

    evt_rows: list[tuple[Any, ...]] = []
    wave_rows: list[tuple[Any, ...]] = []
    dd_records: list[dict[str, Any]] = []

    for sym in symbols:
        df = read_stock_bars(sym, db_path=db_path)
        if len(df) < 60:
            continue
        meta = uni_map.get(sym, {})
        board = str(meta.get("board_type") or "MAIN")
        sec_name = str(meta.get("sector_sw1") or "")
        sw_code = SW1_NAME_TO_CODE.get(sec_name)
        ind_s = idx_series.get(sw_code, pd.Series(dtype=float)) if sw_code else pd.Series(dtype=float)

        # Compute F5 indicators + rolling PIT chips ONCE per stock!
        enriched = compute_f5_indicators(df)
        chips = compute_rolling_chips_pit(df)
        for col in chips.columns:
            enriched[col] = chips[col].to_numpy()

        raw_c = enriched["close"].to_numpy(dtype=np.float64)
        c_qfq = enriched["close_qfq"].to_numpy(dtype=np.float64)
        adj = np.divide(c_qfq, raw_c, out=np.ones_like(c_qfq), where=(np.isfinite(raw_c) & (raw_c > 0)))
        h_qfq = enriched["high"].to_numpy(dtype=np.float64) * adj
        l_qfq = enriched["low"].to_numpy(dtype=np.float64) * adj
        dates = enriched["trade_date"].astype(str).tolist()
        chip_prof = enriched["chip_profit_frac"].to_numpy(dtype=np.float64)
        chip_conc = enriched["chip_conc90"].to_numpy(dtype=np.float64)
        chip_over = enriched["chip_overhead_pressure"].to_numpy(dtype=np.float64)
        pe_num = pd.to_numeric(enriched["pe_ttm"], errors="coerce")
        pe_arr = pe_num.to_numpy(dtype=np.float64)
        turn_arr = pd.to_numeric(enriched["turnover_rate_pct"], errors="coerce").fillna(1.0).to_numpy(dtype=np.float64)

        # --- 1. Pattern events ---
        if len(df) >= 80:
            pe_pos = pe_num.where((pe_num > 0) & (pe_num < 300))
            pe_rank = pe_pos.expanding(min_periods=40).rank(pct=True).to_numpy()
            vol = pd.to_numeric(enriched["volume"], errors="coerce").fillna(0.0).to_numpy(dtype=np.float64)
            vma20 = pd.Series(vol).rolling(20, min_periods=20).mean().to_numpy()
            vratio = np.divide(vol, vma20, out=np.full_like(vol, np.nan), where=(np.isfinite(vma20) & (vma20 > 0)))
            signals = detect_all_patterns_pit(enriched, board_type=board)
            for spec in PATTERN_CATALOG:
                fire_indices = np.flatnonzero(signals[spec.pattern_id])
                for i in fire_indices:
                    dt = dates[i]
                    reg_lbl = str(reg_map.get(dt, {}).get("regime_label") or "unknown")
                    fwd = evaluate_forward_outcomes(c_qfq, h_qfq, l_qfq, int(i), spec.direction)
                    evt_rows.append(
                        (
                            f"{sym}:{dt}:{spec.pattern_id}", sym, board, dt, dt,
                            spec.pattern_id, spec.category, spec.direction, reg_lbl,
                            fwd["ret_5d"], fwd["ret_10d"], fwd["ret_20d"], fwd["ret_60d"], fwd["ret_120d"],
                            fwd["max_up_60d"], fwd["max_dd_60d"], fwd["barrier_outcome"], fwd["days_to_outcome"],
                            None if np.isnan(chip_prof[i]) else float(chip_prof[i]),
                            None if np.isnan(chip_conc[i]) else float(chip_conc[i]),
                            None if np.isnan(vratio[i]) else float(vratio[i]),
                            None if np.isnan(pe_rank[i]) else float(pe_rank[i]),
                            json.dumps({"chip_overhead": None if np.isnan(chip_over[i]) else round(float(chip_over[i]), 4)}),
                        )
                    )

        # --- 2. Dual-level wave attribution ---
        date_to_idx = {d: idx for idx, d in enumerate(dates)}
        waves = segment_trend_waves(df, sym, board) + segment_short_impulse_waves(df, sym, board)
        s_lhb = lhb_by_sym.get(sym, pd.DataFrame())
        s_fin = fin_by_sym.get(sym, pd.DataFrame())
        s_hld = hld_by_sym.get(sym, pd.DataFrame())
        is_st_arr = pd.to_numeric(enriched["is_st"], errors="coerce").fillna(0).to_numpy()

        for w in waves:
            mkt_ret = compute_interval_return(mkt_s, w.t_start, w.t_end)
            ind_ret = compute_interval_return(ind_s, w.t_start, w.t_end)
            beta_ref = ind_ret if ind_ret is not None else (mkt_ret or 0.0)
            alpha = w.ret_total - beta_ref
            reg_info = reg_map.get(w.t_start, {})
            reg_lbl = str(reg_info.get("regime_label") or "unknown")
            i_s = date_to_idx.get(w.t_start)
            i_e = date_to_idx.get(w.t_end)

            pre_fin = s_fin[s_fin["available_at"] <= w.t_start] if not s_fin.empty else pd.DataFrame()
            mid_fin = s_fin[(s_fin["available_at"] > w.t_start) & (s_fin["available_at"] <= w.t_end)] if not s_fin.empty else pd.DataFrame()
            pre_hld = s_hld[s_hld["available_at"] <= w.t_start] if not s_hld.empty else pd.DataFrame()
            pre_lhb_win = (pd.Timestamp(w.t_start) - pd.Timedelta(days=15)).strftime("%Y-%m-%d")
            pre_lhb = s_lhb[(s_lhb["available_at"] <= w.t_start) & (s_lhb["available_at"] >= pre_lhb_win)] if not s_lhb.empty else pd.DataFrame()
            mid_lhb = s_lhb[(s_lhb["available_at"] >= w.t_start) & (s_lhb["available_at"] <= w.t_end)] if not s_lhb.empty else pd.DataFrame()

            pre_yoy_ni = None
            pre_roe = None
            pre_fc_up = None
            if not pre_fin.empty:
                g_rows = pre_fin[pre_fin["report_type"] == "growth"]["yoy_ni"].dropna()
                if len(g_rows):
                    pre_yoy_ni = float(g_rows.iloc[-1])
                p_rows = pre_fin[pre_fin["report_type"] == "profit"]["roe_avg"].dropna()
                if len(p_rows):
                    pre_roe = float(p_rows.iloc[-1])
                fc_win = (pd.Timestamp(w.t_start) - pd.Timedelta(days=60)).strftime("%Y-%m-%d")
                fc_rows = pre_fin[(pre_fin["report_type"] == "forecast") & (pre_fin["available_at"] >= fc_win)]["forecast_chg_up"].dropna()
                if len(fc_rows):
                    pre_fc_up = float(fc_rows.iloc[-1])

            pe_s = float(pe_arr[i_s]) if (i_s is not None and np.isfinite(pe_arr[i_s]) and pe_arr[i_s] > 0) else None
            pe_e = float(pe_arr[i_e]) if (i_e is not None and np.isfinite(pe_arr[i_e]) and pe_arr[i_e] > 0) else None
            val_contrib = (pe_e / pe_s - 1.0) if (pe_s and pe_e) else None
            eps_contrib = (w.ret_total - val_contrib) if val_contrib is not None else None

            lhb_hits = len(mid_lhb)
            lhb_inst = int(mid_lhb["interpretation"].fillna("").str.contains("机构").sum()) if lhb_hits else 0
            lhb_net = float(mid_lhb["net_buy"].fillna(0).sum()) if lhb_hits else 0.0
            if lhb_hits >= 2 and lhb_inst == 0:
                cap_type = "hot_money_lhb"
            elif lhb_inst >= 1:
                cap_type = "institution_lhb_resonance"
            elif w.level == "short" and abs(w.ret_total) >= 0.25 and w.trading_days <= 12:
                cap_type = "short_momentum_quant_or_hot"
            elif pre_hld is not None and not pre_hld.empty and pd.notna(pre_hld.iloc[-1]["holder_chg_pct"]) and float(pre_hld.iloc[-1]["holder_chg_pct"]) <= -8.0:
                cap_type = "institution_or_operator_accum"
            else:
                cap_type = "institution_trend" if w.level == "trend" else "mixed_market_flow"

            drivers: list[str] = []
            c_over_s = float(chip_over[i_s]) if (i_s is not None and np.isfinite(chip_over[i_s])) else None
            c_conc_s = float(chip_conc[i_s]) if (i_s is not None and np.isfinite(chip_conc[i_s])) else None
            c_prof_s = float(chip_prof[i_s]) if (i_s is not None and np.isfinite(chip_prof[i_s])) else None
            c_prof_e = float(chip_prof[i_e]) if (i_e is not None and np.isfinite(chip_prof[i_e])) else None

            if w.direction == "up":
                if mkt_ret is not None and mkt_ret >= 0.15 and abs(alpha) < 0.15:
                    drivers.append("大盘系统性普涨")
                if ind_ret is not None and ind_ret >= 0.18:
                    drivers.append("行业景气/板块β共振")
                if (pre_yoy_ni is not None and pre_yoy_ni >= 0.20) or (pre_fc_up is not None and pre_fc_up >= 30.0):
                    drivers.append("基本面业绩改善/预增催化")
                if val_contrib is not None and val_contrib >= 0.25 and (eps_contrib is None or eps_contrib < 0.10):
                    drivers.append("炒预期/纯拔估值")
                elif val_contrib is not None and val_contrib >= 0.15 and eps_contrib is not None and eps_contrib >= 0.15:
                    drivers.append("戴维斯双击")
                if cap_type == "hot_money_lhb":
                    drivers.append("纯游资/短线情绪接力")
                if c_conc_s is not None and c_conc_s <= 0.16:
                    drivers.append("低位筹码集中/技术突破")
                if board == "ST" or (i_s is not None and int(is_st_arr[i_s]) == 1):
                    drivers.append("ST摘帽/保壳博弈")
                if not drivers:
                    drivers.append("启动前无公开催化(疑似先知资金/小道消息/纯量价)")
            else:
                if mkt_ret is not None and mkt_ret <= -0.15 and abs(alpha) < 0.15:
                    drivers.append("大盘系统性杀跌")
                if ind_ret is not None and ind_ret <= -0.18:
                    drivers.append("行业下行/板块退潮")
                if pre_yoy_ni is not None and pre_yoy_ni <= -0.20:
                    drivers.append("业绩恶化/暴雷证伪")
                if c_over_s is not None and c_over_s >= 0.40:
                    drivers.append("上方套牢压制/死亡循环阴跌")
                if c_prof_s is not None and c_prof_s >= 0.85:
                    drivers.append("高位获利派发/筹码拥挤踩踏")
                if val_contrib is not None and val_contrib <= -0.20:
                    drivers.append("杀估值/预期证伪回归")
                if not drivers:
                    drivers.append("技术破位/资金流出")

            has_public_pre = bool(
                (pre_fc_up is not None)
                or (pre_yoy_ni is not None and abs(pre_yoy_ni) >= 0.25)
                or (c_conc_s is not None and c_conc_s <= 0.15)
                or (len(pre_lhb) > 0)
            )
            pre_pit = {
                "pe_ttm": round(pe_s, 2) if pe_s else None,
                "yoy_ni": round(pre_yoy_ni, 4) if pre_yoy_ni is not None else None,
                "roe_avg": round(pre_roe, 4) if pre_roe is not None else None,
                "forecast_chg_up": pre_fc_up,
                "chip_conc90": round(c_conc_s, 4) if c_conc_s is not None else None,
                "chip_overhead": round(c_over_s, 4) if c_over_s is not None else None,
                "chip_profit": round(c_prof_s, 4) if c_prof_s is not None else None,
                "regime": reg_lbl,
                "bubble_temp": round(float(reg_info.get("bubble_temp_score")), 1) if reg_info.get("bubble_temp_score") is not None else None,
            }
            mid_pit = {
                "lhb_hits": lhb_hits,
                "lhb_inst_hits": lhb_inst,
                "lhb_net_buy": round(lhb_net, 1),
                "mid_fin_releases": int(len(mid_fin)),
                "val_contrib": round(val_contrib, 4) if val_contrib is not None else None,
                "eps_contrib": round(eps_contrib, 4) if eps_contrib is not None else None,
            }
            turn_pit = {
                "pe_ttm_end": round(pe_e, 2) if pe_e else None,
                "chip_profit_end": round(c_prof_e, 4) if c_prof_e is not None else None,
                "regime_end": str(reg_map.get(w.t_end, {}).get("regime_label") or "unknown"),
                "bubble_temp_end": round(float(reg_map.get(w.t_end, {}).get("bubble_temp_score")), 1) if reg_map.get(w.t_end, {}).get("bubble_temp_score") is not None else None,
            }
            era_id = "2024_2026" if w.t_start >= "2024-09-19" else ("2021_2024" if w.t_start >= "2021-02-19" else ("2019_2021" if w.t_start >= "2019-01-01" else ("2015_2018" if w.t_start >= "2015-01-01" else "pre_2015")))
            conf = 0.85 if len(drivers) >= 2 and "无公开催化" not in drivers[0] else (0.70 if "无公开催化" not in drivers[0] else 0.45)

            wave_rows.append(
                (
                    f"{sym}:{w.level}:{w.direction}:{w.t_start}:{w.t_end}",
                    sym, board, w.level, w.direction,
                    w.t_start, w.t_end, w.trading_days, w.start_price, w.end_price,
                    w.ret_total, mkt_ret, ind_ret, alpha, w.max_drawdown_in_wave,
                    reg_lbl, era_id, json.dumps(drivers, ensure_ascii=False),
                    cap_type, 1 if has_public_pre else 0,
                    json.dumps(pre_pit, ensure_ascii=False),
                    json.dumps(mid_pit, ensure_ascii=False),
                    json.dumps(turn_pit, ensure_ascii=False),
                    conf,
                )
            )

        # --- 3. Deep-drawdown (>=30%) trifurcation records (reuses already-computed chip_over!) ---
        if len(c_qfq) >= 245:
            hh120 = pd.Series(c_qfq).rolling(120, min_periods=60).max().to_numpy()
            dd = c_qfq / np.maximum(hh120, 1e-9) - 1.0
            last_i = -100
            for i in range(120, len(c_qfq) - 120):
                if dd[i] <= -0.30 and (i - last_i) >= 60:
                    last_i = i
                    peak_p = hh120[i]
                    p0 = c_qfq[i]
                    fut = c_qfq[i + 1 : i + 121]
                    max_fut = float(np.max(fut))
                    end_ret = float(fut[-1] / p0 - 1.0)
                    max_rebound = max_fut / p0 - 1.0
                    if max_fut >= peak_p * 0.98 or max_rebound >= 0.45:
                        outcome = "strong_new_high"
                    elif max_rebound >= 0.15 and end_ret < 0.05:
                        outcome = "weak_dead_cat"
                    elif max_rebound < 0.15 and end_ret < 0.0:
                        outcome = "persistent_decline"
                    else:
                        outcome = "sideways_repair"

                    yoy = np.nan
                    if not s_fin.empty:
                        g = s_fin[(s_fin["available_at"] <= dates[i]) & (s_fin["report_type"] == "growth")]["yoy_ni"].dropna()
                        if len(g):
                            yoy = float(g.iloc[-1])
                    over_i = float(chip_over[i]) if np.isfinite(chip_over[i]) else np.nan
                    dd_records.append(
                        {
                            "symbol": sym,
                            "date": dates[i],
                            "drawdown": float(dd[i]),
                            "outcome": outcome,
                            "yoy_ni": yoy,
                            "pe_reasonable": bool(np.isfinite(pe_arr[i]) and 0 < pe_arr[i] <= 35),
                            "low_overhead": bool(np.isfinite(over_i) and over_i <= 0.30),
                            "high_overhead": bool(np.isfinite(over_i) and over_i >= 0.45),
                            "turn_shrink": bool(turn_arr[i] < np.nanmean(turn_arr[max(0, i - 60) : i])),
                            "regime": str(reg_map.get(dates[i], {}).get("regime_label") or "unknown"),
                        }
                    )

    return evt_rows, wave_rows, dd_records


def _summarize_trifurcation(records: list[dict[str, Any]]) -> dict[str, Any]:
    rdf = pd.DataFrame(records)
    if rdf.empty:
        return {"total_drawdown_events": 0}
    dist = (rdf["outcome"].value_counts(normalize=True) * 100.0).round(2).to_dict()
    by_yoy = {}
    for label, sub in [
        ("业绩高增(YOY>=20%)", rdf[rdf["yoy_ni"] >= 0.20]),
        ("业绩负增(YOY<0%)", rdf[rdf["yoy_ni"] < 0.0]),
        ("估值有锚(0<PE<=35)", rdf[rdf["pe_reasonable"]]),
        ("无估值锚(PE>35或亏损)", rdf[~rdf["pe_reasonable"]]),
        ("低套牢压制(<=30%)", rdf[rdf["low_overhead"]]),
        ("高套牢压制(>=45%)", rdf[rdf["high_overhead"]]),
        ("非熊市+业绩正增+估值有锚", rdf[(rdf["regime"] != "bear") & (rdf["yoy_ni"] > 0) & rdf["pe_reasonable"]]),
    ]:
        if len(sub) >= 5:
            by_yoy[label] = {
                "n": int(len(sub)),
                "strong_new_high_pct": round(float((sub["outcome"] == "strong_new_high").mean() * 100.0), 2),
                "weak_dead_cat_pct": round(float((sub["outcome"] == "weak_dead_cat").mean() * 100.0), 2),
                "persistent_decline_pct": round(float((sub["outcome"] == "persistent_decline").mean() * 100.0), 2),
            }
    return {
        "total_drawdown_events": int(len(rdf)),
        "overall_trifurcation_pct": dist,
        "pit_discriminator_matrix": by_yoy,
    }


def aggregate_pattern_cards_chunked(
    db_path: Path = DB_PATH,
    oos_split_date: str = "2020-01-01",
) -> pd.DataFrame:
    """Memory-safe aggregation of all 42 probability cards per pattern_id (handles 10M+ events cleanly)."""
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

    with connect_research(db_path=db_path, readonly=True) as conn:
        for spec in PATTERN_CATALOG:
            sub = pd.read_sql_query(
                """
                SELECT symbol, board_type, trade_date, regime_at_signal,
                       ret_5d, ret_20d, ret_60d, barrier_outcome, pe_pct_rank, details_json
                FROM pattern_events_pit
                WHERE pattern_id = ?
                """,
                conn,
                params=(spec.pattern_id,),
            )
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

            is_sub = sub[sub["trade_date"] < oos_split_date]
            oos_sub = sub[sub["trade_date"] >= oos_split_date]
            is_wr = _wr("ret_60d", is_sub)
            oos_wr = _wr("ret_60d", oos_sub)
            oos_pass = int(
                is_wr is not None and oos_wr is not None and len(is_sub) >= 15 and len(oos_sub) >= 15 and abs(oos_wr - is_wr) <= 0.15 and oos_wr >= 0.48
            )

            reg_mat = {}
            for rg in ("bull", "range", "bear"):
                rsub = sub[sub["regime_at_signal"] == rg]
                rc = rsub[rsub["barrier_outcome"].isin(["success", "fail", "dissipation"])]
                w_rg = _wr("ret_60d", rsub)
                reg_mat[rg] = {
                    "n": int(len(rsub)),
                    "win_60d": round(w_rg, 4) if w_rg is not None else None,
                    "barrier_success": round(float((rc["barrier_outcome"] == "success").mean()), 4) if len(rc) else None,
                    "avg_60d": round(float(rsub["ret_60d"].dropna().mean()), 4) if rsub["ret_60d"].notna().any() else None,
                }

            brd_mat = {}
            for brd in ("MAIN", "CHINEXT", "STAR", "BJ", "ST"):
                bsub = sub[sub["board_type"] == brd]
                if len(bsub) > 0:
                    w_b = _wr("ret_60d", bsub)
                    brd_mat[brd] = {
                        "n": int(len(bsub)),
                        "win_60d": round(w_b, 4) if w_b is not None else None,
                        "avg_60d": round(float(bsub["ret_60d"].dropna().mean()), 4) if bsub["ret_60d"].notna().any() else None,
                    }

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


def run_unified_parallel_scan(
    db_path: Path = DB_PATH,
    workers: int = 10,
    shard_size: int = 30,
) -> dict[str, Any]:
    """Run single-pass multi-core scan over ALL stocks in stock_daily_bars."""
    t0 = time.time()
    with connect_research(db_path=db_path, readonly=True) as conn:
        symbols = [r[0] for r in conn.execute("SELECT DISTINCT symbol FROM stock_daily_bars ORDER BY symbol").fetchall()]

    with connect_research(db_path=db_path) as conn:
        conn.execute("DELETE FROM pattern_events_pit")
        conn.execute("DELETE FROM waves_dual_level")

    shards = [symbols[i : i + shard_size] for i in range(0, len(symbols), shard_size)]
    total_evts = 0
    total_waves = 0
    all_dd: list[dict[str, Any]] = []
    done_stocks = 0

    with ProcessPoolExecutor(max_workers=workers, initializer=_init_worker, initargs=(str(db_path),)) as ex:
        futs = {ex.submit(_process_shard, sh): len(sh) for sh in shards}
        for fut in as_completed(futs):
            sz = futs[fut]
            evts, waves, dds = fut.result()
            done_stocks += sz
            all_dd.extend(dds)
            with connect_research(db_path=db_path) as conn:
                if evts:
                    total_evts += upsert_many(conn, "pattern_events_pit", EVT_COLS, evts)
                if waves:
                    total_waves += upsert_many(conn, "waves_dual_level", WAVE_COLS, waves)
            if done_stocks % 300 < shard_size or done_stocks == len(symbols):
                print(
                    f"[parallel_scan] {done_stocks}/{len(symbols)} stocks | events={total_evts} | waves={total_waves} | dd={len(all_dd)} | {time.time()-t0:.1f}s",
                    flush=True,
                )

    print(f"[parallel_scan] Aggregating 42 pattern probability cards across {total_evts} events...", flush=True)
    cards_df = aggregate_pattern_cards_chunked(db_path=db_path)
    trif = _summarize_trifurcation(all_dd)
    print(f"[parallel_scan] DONE in {time.time()-t0:.1f}s: cards={len(cards_df)} waves={total_waves} dd={len(all_dd)}", flush=True)
    return {
        "stocks_scanned": len(symbols),
        "events_count": total_evts,
        "waves_count": total_waves,
        "cards_df": cards_df,
        "trifurcation": trif,
    }
