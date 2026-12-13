"""Phase 3: Strictly PIT three-stage attribution, hot-money, metaphysics, crowding stampede, sector divergence & cycle lead-lag."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH
from research_engine.features.f5_chips_pit import compute_rolling_chips_pit
from research_engine.features.f5_indicators import compute_f5_indicators
from research_engine.ingest.lake_store import connect_research, read_stock_bars, upsert_many
from research_engine.waves.segment_dual_level import (
    compute_interval_return,
    segment_short_impulse_waves,
    segment_trend_waves,
)

# Map Chinese sector name -> Shenwan Level-1 index code
SW1_NAME_TO_CODE: dict[str, str] = {
    "农林牧渔": "801010.SI",
    "基础化工": "801030.SI",
    "钢铁": "801040.SI",
    "有色金属": "801050.SI",
    "电子": "801080.SI",
    "汽车": "801880.SI",
    "家用电器": "801110.SI",
    "食品饮料": "801120.SI",
    "纺织服饰": "801130.SI",
    "轻工制造": "801140.SI",
    "医药生物": "801150.SI",
    "公用事业": "801160.SI",
    "交通运输": "801170.SI",
    "房地产": "801180.SI",
    "商贸零售": "801200.SI",
    "社会服务": "801210.SI",
    "银行": "801780.SI",
    "非银金融": "801790.SI",
    "综合": "801230.SI",
    "建筑材料": "801710.SI",
    "建筑装饰": "801720.SI",
    "电力设备": "801730.SI",
    "机械设备": "801890.SI",
    "国防军工": "801740.SI",
    "计算机": "801750.SI",
    "传媒": "801760.SI",
    "通信": "801770.SI",
    "煤炭": "801950.SI",
    "石油石化": "801960.SI",
    "环保": "801970.SI",
    "美容护理": "801980.SI",
}


def run_wave_attribution_all(
    symbols: list[str] | None = None,
    db_path: Path = DB_PATH,
) -> pd.DataFrame:
    """Run dual-level wave segmentation + Beta stripping + strictly PIT 3-stage attribution."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        uni_df = pd.read_sql_query(
            "SELECT symbol, name, board_type, sector_sw1 FROM stock_universe", conn
        )
        uni_map = uni_df.set_index("symbol").to_dict(orient="index")
        idx_df = pd.read_sql_query(
            "SELECT symbol, kind, trade_date, close FROM index_daily_bars ORDER BY trade_date ASC",
            conn,
        )
        reg_df = pd.read_sql_query("SELECT * FROM market_regime_daily", conn)
        reg_map = reg_df.set_index("trade_date").to_dict(orient="index")
        lhb_df = pd.read_sql_query(
            "SELECT symbol, trade_date, available_at, net_buy, interpretation, reason FROM dragon_tiger_pit",
            conn,
        )
        fin_df = pd.read_sql_query("SELECT * FROM financials_pit ORDER BY available_at ASC", conn)
        hld_df = pd.read_sql_query("SELECT * FROM holder_count_pit ORDER BY available_at ASC", conn)
        if symbols is None:
            symbols = [
                r[0]
                for r in conn.execute(
                    "SELECT DISTINCT symbol FROM stock_daily_bars ORDER BY symbol"
                ).fetchall()
            ]

    idx_series: dict[str, pd.Series] = {}
    for sym_i, grp in idx_df.groupby("symbol"):
        idx_series[str(sym_i)] = (
            grp.drop_duplicates("trade_date").set_index("trade_date")["close"].sort_index()
        )
    mkt_s = idx_series.get("000300.SH", idx_series.get("000001.SH", pd.Series(dtype=float)))

    lhb_by_sym = {s: g for s, g in lhb_df.groupby("symbol")} if not lhb_df.empty else {}
    fin_by_sym = {s: g for s, g in fin_df.groupby("symbol")} if not fin_df.empty else {}
    hld_by_sym = {s: g for s, g in hld_df.groupby("symbol")} if not hld_df.empty else {}

    cols = [
        "wave_id",
        "symbol",
        "board_type",
        "level",
        "direction",
        "t_start",
        "t_end",
        "trading_days",
        "start_price",
        "end_price",
        "ret_total",
        "ret_market_beta",
        "ret_industry_beta",
        "ret_alpha",
        "max_drawdown_in_wave",
        "regime_at_start",
        "era_id",
        "dominant_drivers_json",
        "capital_type",
        "is_signal_led",
        "pre_start_pit_json",
        "mid_pit_json",
        "turn_pit_json",
        "confidence",
    ]
    rows: list[tuple[Any, ...]] = []

    for sym in symbols:
        df = read_stock_bars(sym, db_path=db_path)
        if len(df) < 60:
            continue
        meta = uni_map.get(sym, {})
        board = str(meta.get("board_type") or "MAIN")
        sec_name = str(meta.get("sector_sw1") or "")
        sw_code = SW1_NAME_TO_CODE.get(sec_name)
        ind_s = (
            idx_series.get(sw_code, pd.Series(dtype=float)) if sw_code else pd.Series(dtype=float)
        )

        enriched = compute_f5_indicators(df)
        chips = compute_rolling_chips_pit(df)
        for c in chips.columns:
            enriched[c] = chips[c].to_numpy()
        enriched = enriched.set_index("trade_date", drop=False)

        waves = segment_trend_waves(df, sym, board) + segment_short_impulse_waves(df, sym, board)
        s_lhb = lhb_by_sym.get(sym, pd.DataFrame())
        s_fin = fin_by_sym.get(sym, pd.DataFrame())
        s_hld = hld_by_sym.get(sym, pd.DataFrame())

        for w in waves:
            mkt_ret = compute_interval_return(mkt_s, w.t_start, w.t_end)
            ind_ret = compute_interval_return(ind_s, w.t_start, w.t_end)
            beta_ref = ind_ret if ind_ret is not None else (mkt_ret or 0.0)
            alpha = w.ret_total - beta_ref
            reg_info = reg_map.get(w.t_start, {})
            reg_lbl = str(reg_info.get("regime_label") or "unknown")

            # STRICTLY PIT T_start snapshot (ONLY available_at <= w.t_start!)
            pre_row = enriched.loc[w.t_start] if w.t_start in enriched.index else None
            turn_row = enriched.loc[w.t_end] if w.t_end in enriched.index else None

            # Latest PIT financial strictly available_at <= t_start
            pre_fin = (
                s_fin[s_fin["available_at"] <= w.t_start] if not s_fin.empty else pd.DataFrame()
            )
            mid_fin = (
                s_fin[(s_fin["available_at"] > w.t_start) & (s_fin["available_at"] <= w.t_end)]
                if not s_fin.empty
                else pd.DataFrame()
            )
            pre_hld = (
                s_hld[s_hld["available_at"] <= w.t_start] if not s_hld.empty else pd.DataFrame()
            )

            # LHB during wave (mid-acceleration)
            mid_lhb = (
                s_lhb[(s_lhb["available_at"] >= w.t_start) & (s_lhb["available_at"] <= w.t_end)]
                if not s_lhb.empty
                else pd.DataFrame()
            )

            # Extract PIT fundamental growth & forecast strictly <= t_start
            pre_yoy_ni = None
            pre_roe = None
            pre_fc_up = None
            if not pre_fin.empty:
                g_rows = pre_fin[pre_fin["report_type"] == "growth"].dropna(subset=["yoy_ni"])
                if not g_rows.empty:
                    pre_yoy_ni = float(g_rows.iloc[-1]["yoy_ni"])
                p_rows = pre_fin[pre_fin["report_type"] == "profit"].dropna(subset=["roe_avg"])
                if not p_rows.empty:
                    pre_roe = float(p_rows.iloc[-1]["roe_avg"])
                fc_rows = pre_fin[
                    (pre_fin["report_type"] == "forecast")
                    & (
                        pre_fin["available_at"]
                        >= (pd.Timestamp(w.t_start) - pd.Timedelta(days=60)).strftime("%Y-%m-%d")
                    )
                ]
                if not fc_rows.empty and fc_rows["forecast_chg_up"].notna().any():
                    pre_fc_up = float(fc_rows["forecast_chg_up"].dropna().iloc[-1])

            # Total return decomposition (PE change vs implied EPS change)
            pe_s = (
                float(pre_row["pe_ttm"])
                if (pre_row is not None and pd.notna(pre_row["pe_ttm"]) and pre_row["pe_ttm"] > 0)
                else None
            )
            pe_e = (
                float(turn_row["pe_ttm"])
                if (
                    turn_row is not None and pd.notna(turn_row["pe_ttm"]) and turn_row["pe_ttm"] > 0
                )
                else None
            )
            val_contrib = (pe_e / pe_s - 1.0) if (pe_s and pe_e) else None
            eps_contrib = (
                ((1.0 + w.ret_total) / (1.0 + val_contrib) - 1.0)
                if (val_contrib is not None and (1.0 + val_contrib) > 0.05)
                else None
            )

            # Limit-up count & turnover inside wave to classify capital_type
            sub_bars = enriched.loc[(enriched.index >= w.t_start) & (enriched.index <= w.t_end)]
            lu_th = (
                4.7
                if board == "ST"
                else (19.5 if board in {"STAR", "CHINEXT"} else (29.0 if board == "BJ" else 9.6))
            )
            lu_days = int((sub_bars["pct_chg"].fillna(0) >= lu_th).sum())
            avg_turn = (
                float(sub_bars["turnover_rate_pct"].dropna().mean())
                if sub_bars["turnover_rate_pct"].notna().any()
                else 1.0
            )
            lhb_hits = len(mid_lhb)
            inst_lhb = (
                int(mid_lhb["interpretation"].fillna("").str.contains("机构").sum())
                if not mid_lhb.empty
                else 0
            )

            # Classify capital_type (7-class taxonomy)
            if lu_days >= 3 and avg_turn >= 8.0 and (lhb_hits >= 2 and inst_lhb == 0):
                cap_type = "hot_money_relay"
            elif lu_days >= 2 and avg_turn >= 12.0 and lhb_hits >= 1:
                cap_type = "quant_or_hot_money_sprint"
            elif inst_lhb >= 2 or (w.trading_days >= 40 and avg_turn <= 5.0 and lu_days <= 2):
                cap_type = "institution_trend"
            elif w.trading_days >= 40 and avg_turn < 1.5 and abs(alpha) > 0.25:
                cap_type = "operator_or_low_turnover_control"
            else:
                cap_type = "mixed_market_flow"

            # Determine dominant PIT drivers
            drivers: list[str] = []
            if w.direction == "up":
                if mkt_ret is not None and mkt_ret >= 0.15 and abs(alpha) < 0.15:
                    drivers.append("大盘系统性普涨")
                if (
                    ind_ret is not None
                    and ind_ret >= 0.18
                    and (mkt_ret is None or ind_ret - mkt_ret >= 0.08)
                ):
                    drivers.append("行业景气/板块β共振")
                if (pre_yoy_ni is not None and pre_yoy_ni >= 0.25) or (
                    pre_fc_up is not None and pre_fc_up >= 30.0
                ):
                    drivers.append("基本面业绩改善/预增催化")
                if eps_contrib is not None and val_contrib is not None:
                    if eps_contrib > 0.12 and val_contrib > 0.15:
                        drivers.append("戴维斯双击")
                    elif val_contrib > 0.25 and (eps_contrib < 0.05):
                        drivers.append("炒预期/纯拔估值")
                if cap_type in {"hot_money_relay", "quant_or_hot_money_sprint"}:
                    drivers.append("纯游资/短线情绪接力")
                if board == "ST":
                    drivers.append("ST摘帽/保壳博弈")
                if (
                    pre_row is not None
                    and pd.notna(pre_row.get("chip_conc90"))
                    and float(pre_row["chip_conc90"]) <= 0.15
                ):
                    drivers.append("低位筹码集中/技术突破")
                if not drivers:
                    drivers.append("启动前无公开催化(疑似先知资金/小道消息/纯量价)")
            else:
                if mkt_ret is not None and mkt_ret <= -0.12 and abs(alpha) < 0.15:
                    drivers.append("大盘系统性杀跌")
                if ind_ret is not None and ind_ret <= -0.15:
                    drivers.append("行业下行/板块退潮")
                if (pre_yoy_ni is not None and pre_yoy_ni <= -0.20) or (
                    pre_fc_up is not None and pre_fc_up <= -20.0
                ):
                    drivers.append("业绩恶化/暴雷证伪")
                if (
                    pre_row is not None
                    and pd.notna(pre_row.get("chip_profit_frac"))
                    and float(pre_row["chip_profit_frac"]) >= 0.85
                ):
                    drivers.append("高位获利派发/筹码拥挤踩踏")
                elif (
                    pre_row is not None
                    and pd.notna(pre_row.get("chip_overhead_pressure"))
                    and float(pre_row["chip_overhead_pressure"]) >= 0.35
                ):
                    drivers.append("上方套牢压制/死亡循环阴跌")
                if val_contrib is not None and val_contrib <= -0.25:
                    drivers.append("杀估值/预期证伪回归")
                if not drivers:
                    drivers.append("技术破位/资金流出")

            # Signal-led vs Price-led (whether public PIT signals existed <= t_start)
            signal_led = int(
                (
                    pre_yoy_ni is not None
                    and (
                        (w.direction == "up" and pre_yoy_ni >= 0.20)
                        or (w.direction == "down" and pre_yoy_ni <= -0.15)
                    )
                )
                or (pre_fc_up is not None)
                or (
                    pre_row is not None
                    and pd.notna(pre_row.get("chip_conc90"))
                    and float(pre_row["chip_conc90"]) <= 0.15
                )
                or (
                    pre_row is not None
                    and pd.notna(pre_row.get("chip_profit_frac"))
                    and w.direction == "down"
                    and float(pre_row["chip_profit_frac"]) >= 0.85
                )
            )

            pre_pit = {
                "pe_ttm": round(pe_s, 2) if pe_s else None,
                "pre_yoy_ni": round(pre_yoy_ni, 4) if pre_yoy_ni is not None else None,
                "pre_roe": round(pre_roe, 4) if pre_roe is not None else None,
                "pre_forecast_up_pct": pre_fc_up,
                "chip_profit_frac": (
                    round(float(pre_row["chip_profit_frac"]), 4)
                    if (pre_row is not None and pd.notna(pre_row.get("chip_profit_frac")))
                    else None
                ),
                "chip_conc90": (
                    round(float(pre_row["chip_conc90"]), 4)
                    if (pre_row is not None and pd.notna(pre_row.get("chip_conc90")))
                    else None
                ),
                "chip_overhead": (
                    round(float(pre_row["chip_overhead_pressure"]), 4)
                    if (pre_row is not None and pd.notna(pre_row.get("chip_overhead_pressure")))
                    else None
                ),
                "holder_chg_pct": (
                    round(float(pre_hld.iloc[-1]["holder_chg_pct"]), 2)
                    if (not pre_hld.empty and pd.notna(pre_hld.iloc[-1]["holder_chg_pct"]))
                    else None
                ),
                "fan_rotation_speed": (
                    round(float(reg_info["fan_rotation_speed"]), 1)
                    if reg_info.get("fan_rotation_speed") is not None
                    else None
                ),
            }
            mid_pit = {
                "limit_up_days": lu_days,
                "avg_turnover_pct": round(avg_turn, 2),
                "lhb_hits": lhb_hits,
                "inst_lhb_hits": inst_lhb,
                "mid_fin_releases": len(mid_fin),
                "val_contrib": round(val_contrib, 4) if val_contrib is not None else None,
                "eps_contrib": round(eps_contrib, 4) if eps_contrib is not None else None,
            }
            turn_pit = {
                "pe_ttm_end": round(pe_e, 2) if pe_e else None,
                "chip_profit_end": (
                    round(float(turn_row["chip_profit_frac"]), 4)
                    if (turn_row is not None and pd.notna(turn_row.get("chip_profit_frac")))
                    else None
                ),
                "regime_end": str(reg_map.get(w.t_end, {}).get("regime_label") or "unknown"),
                "bubble_temp_end": (
                    round(float(reg_map.get(w.t_end, {}).get("bubble_temp_score")), 1)
                    if reg_map.get(w.t_end, {}).get("bubble_temp_score") is not None
                    else None
                ),
            }

            era_id = (
                "2024_2026"
                if w.t_start >= "2024-09-19"
                else (
                    "2021_2024"
                    if w.t_start >= "2021-02-19"
                    else (
                        "2019_2021"
                        if w.t_start >= "2019-01-01"
                        else ("2015_2018" if w.t_start >= "2015-01-01" else "pre_2015")
                    )
                )
            )
            wave_id = f"{sym}:{w.level}:{w.direction}:{w.t_start}:{w.t_end}"
            conf = (
                0.85
                if len(drivers) >= 2 and "无公开催化" not in drivers[0]
                else (0.70 if "无公开催化" not in drivers[0] else 0.45)
            )

            rows.append(
                (
                    wave_id,
                    sym,
                    board,
                    w.level,
                    w.direction,
                    w.t_start,
                    w.t_end,
                    w.trading_days,
                    w.start_price,
                    w.end_price,
                    w.ret_total,
                    mkt_ret,
                    ind_ret,
                    alpha,
                    w.max_drawdown_in_wave,
                    reg_lbl,
                    era_id,
                    json.dumps(drivers, ensure_ascii=False),
                    cap_type,
                    signal_led,
                    json.dumps(pre_pit, ensure_ascii=False),
                    json.dumps(mid_pit, ensure_ascii=False),
                    json.dumps(turn_pit, ensure_ascii=False),
                    conf,
                )
            )

    with connect_research(db_path=db_path) as conn:
        conn.execute("DELETE FROM waves_dual_level")
        upsert_many(conn, "waves_dual_level", cols, rows)
        out_df = pd.read_sql_query("SELECT * FROM waves_dual_level", conn)
    return out_df


def analyze_post_drawdown_trifurcation(db_path: Path = DB_PATH) -> dict[str, Any]:
    """Same-sector / individual post-drawdown trifurcation: Strong New High vs Weak Rebound vs Persistent Decline."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        syms = [
            r[0] for r in conn.execute("SELECT DISTINCT symbol FROM stock_daily_bars").fetchall()
        ]
        fin_df = pd.read_sql_query(
            "SELECT symbol, available_at, report_type, yoy_ni, roe_avg FROM financials_pit", conn
        )
        reg_df = pd.read_sql_query("SELECT trade_date, regime_label FROM market_regime_daily", conn)
    reg_map = dict(zip(reg_df["trade_date"], reg_df["regime_label"]))
    fin_by_sym = (
        {s: g.sort_values("available_at") for s, g in fin_df.groupby("symbol")}
        if not fin_df.empty
        else {}
    )

    records = []
    for sym in syms:
        df = read_stock_bars(sym, db_path=db_path)
        if len(df) < 200:
            continue
        c = df["close_qfq"].to_numpy(dtype=np.float64)
        dates = df["trade_date"].astype(str).tolist()
        pe = pd.to_numeric(df["pe_ttm"], errors="coerce").to_numpy()
        turn = pd.to_numeric(df["turnover_rate_pct"], errors="coerce").fillna(1.0).to_numpy()
        s_fin = fin_by_sym.get(sym, pd.DataFrame())

        # Detect deep drawdown >= 30% from trailing 120d peak (cooldown 60d)
        hh120 = pd.Series(c).rolling(120, min_periods=60).max().to_numpy()
        dd = c / np.maximum(hh120, 1e-9) - 1.0
        last_i = -100
        for i in range(120, len(c) - 120):
            if dd[i] <= -0.30 and (i - last_i) >= 60:
                last_i = i
                peak_p = hh120[i]
                p0 = c[i]
                # Fast strictly-PIT overhead chip pressure evaluated on 240d trailing window up to day i only
                win_df = df.iloc[max(0, i - 260) : i + 1]
                ch_last = compute_rolling_chips_pit(win_df).iloc[-1]
                over_i = (
                    float(ch_last["chip_overhead_pressure"])
                    if pd.notna(ch_last["chip_overhead_pressure"])
                    else np.nan
                )
                fut = c[i + 1 : i + 121]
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

                # PIT fundamental growth at drawdown day i
                yoy = np.nan
                if not s_fin.empty:
                    g = s_fin[
                        (s_fin["available_at"] <= dates[i]) & (s_fin["report_type"] == "growth")
                    ]["yoy_ni"].dropna()
                    if len(g):
                        yoy = float(g.iloc[-1])
                records.append(
                    {
                        "symbol": sym,
                        "date": dates[i],
                        "drawdown": float(dd[i]),
                        "outcome": outcome,
                        "yoy_ni": yoy,
                        "pe_reasonable": bool(pd.notna(pe[i]) and 0 < pe[i] <= 35),
                        "low_overhead": bool(pd.notna(over_i) and over_i <= 0.30),
                        "high_overhead": bool(pd.notna(over_i) and over_i >= 0.45),
                        "turn_shrink": bool(turn[i] < np.nanmean(turn[max(0, i - 60) : i])),
                        "regime": reg_map.get(dates[i], "unknown"),
                    }
                )
    rdf = pd.DataFrame(records)
    if rdf.empty:
        return {"total": 0}
    dist = (rdf["outcome"].value_counts(normalize=True) * 100.0).round(2).to_dict()
    by_yoy = {}
    for label, sub in [
        ("业绩高增(YOY>=20%)", rdf[rdf["yoy_ni"] >= 0.20]),
        ("业绩负增(YOY<0%)", rdf[rdf["yoy_ni"] < 0.0]),
        ("估值有锚(0<PE<=35)", rdf[rdf["pe_reasonable"]]),
        ("无估值锚(PE>35或亏损)", rdf[~rdf["pe_reasonable"]]),
        ("低套牢压制(<=30%)", rdf[rdf["low_overhead"]]),
        ("高套牢压制(>=45%)", rdf[rdf["high_overhead"]]),
        (
            "非熊市+业绩正增+估值有锚",
            rdf[(rdf["regime"] != "bear") & (rdf["yoy_ni"] > 0) & rdf["pe_reasonable"]],
        ),
    ]:
        if len(sub) >= 5:
            by_yoy[label] = {
                "n": len(sub),
                "strong_new_high_pct": round(
                    float((sub["outcome"] == "strong_new_high").mean() * 100.0), 2
                ),
                "weak_dead_cat_pct": round(
                    float((sub["outcome"] == "weak_dead_cat").mean() * 100.0), 2
                ),
                "persistent_decline_pct": round(
                    float((sub["outcome"] == "persistent_decline").mean() * 100.0), 2
                ),
            }
    return {
        "total_drawdown_events": len(rdf),
        "overall_trifurcation_pct": dist,
        "pit_discriminator_matrix": by_yoy,
    }


def analyze_cycle_lead_lag(db_path: Path = DB_PATH) -> list[dict[str, Any]]:
    """Quantify lead/lag (in months) between commodity futures and corresponding A-share SW1/stock prices."""
    pairs = [
        ("生猪周期(猪周期)", "LH0.FUT", "002714.SZ", "801010.SI"),
        ("鸡蛋与农牧周期", "JD0.FUT", "002714.SZ", "801010.SI"),
        ("黄金贵金属周期", "AU0.FUT", "600547.SH", "801050.SI"),
        ("有色铜矿周期", "CU0.FUT", "601899.SH", "801050.SI"),
        ("黑色钢铁周期", "RB0.FUT", "600019.SH", "801040.SI"),
        ("煤炭能源周期", "JM0.FUT", "601088.SH", "801950.SI"),
        ("原油石化周期", "SC0.FUT", "601857.SH", "801960.SI"),
        ("碳酸锂新能源周期", "LC0.FUT", "300750.SZ", "801730.SI"),
    ]
    with connect_research(db_path=db_path, readonly=True) as conn:
        idx_df = pd.read_sql_query(
            "SELECT symbol, trade_date, close FROM index_daily_bars ORDER BY trade_date ASC", conn
        )
    idx_map = {
        s: g.drop_duplicates("trade_date").set_index("trade_date")["close"].sort_index()
        for s, g in idx_df.groupby("symbol")
    }

    results = []
    for label, fut_sym, lead_stk, sw_sym in pairs:
        fut = idx_map.get(fut_sym)
        stk_df = read_stock_bars(lead_stk, db_path=db_path)
        if fut is None or fut.empty or stk_df.empty:
            continue
        stk = stk_df.set_index("trade_date")["close_qfq"].sort_index()
        # Convert to monthly returns for clean lead/lag cross-correlation (-6..+6 months)
        fut_m = fut.copy()
        fut_m.index = pd.to_datetime(fut_m.index)
        fut_m = fut_m.resample("ME").last().pct_change(3)

        stk_m = stk.copy()
        stk_m.index = pd.to_datetime(stk_m.index)
        stk_m = stk_m.resample("ME").last().pct_change(3)

        joined = pd.concat([fut_m.rename("fut"), stk_m.rename("stk")], axis=1).dropna()
        if len(joined) < 18:
            continue
        # Positive lag k means stock leads futures by k months: corr(stk[t], fut[t+k])
        corrs = {}
        for k in range(-3, 7):
            c_val = joined["stk"].corr(joined["fut"].shift(-k))
            if pd.notna(c_val):
                corrs[k] = round(float(c_val), 3)
        best_lead = max(corrs, key=lambda x: corrs[x]) if corrs else 0
        results.append(
            {
                "cycle_name": label,
                "futures_symbol": fut_sym,
                "leader_stock": lead_stk,
                "sw1_index": sw_sym,
                "months_overlap": len(joined),
                "span": f"{joined.index.min().strftime('%Y-%m')}..{joined.index.max().strftime('%Y-%m')}",
                "corr_by_stock_lead_months": corrs,
                "best_stock_lead_months": int(best_lead),
                "best_corr": corrs.get(best_lead),
            }
        )
    return results


def analyze_metaphysics_and_hot_money(db_path: Path = DB_PATH) -> dict[str, Any]:
    """Analyze LHB hot-money characteristics & name-character / low-mainline clusters."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        lhb = pd.read_sql_query("SELECT * FROM dragon_tiger_pit", conn)
        reg = pd.read_sql_query(
            "SELECT trade_date, regime_label, fan_rotation_speed, sentiment_phase FROM market_regime_daily",
            conn,
        )
    if lhb.empty:
        return {"lhb_total": 0}
    lhb["is_inst"] = lhb["interpretation"].fillna("").str.contains("机构")
    lhb["is_hot_money"] = (
        (~lhb["is_inst"])
        & (lhb["turnover_pct"].fillna(0) >= 10.0)
        & (lhb["pct_chg"].fillna(0) >= 7.0)
    )
    merged = lhb.merge(reg, on="trade_date", how="left")

    # Character co-movement detector (e.g. "阳", "龙", "马", "华", "金", "天", "中", "国", "圣", "福")
    watch_chars = ["阳", "龙", "马", "蛇", "凤", "华", "圣", "金", "福", "天", "海"]
    char_clusters = []
    for ch in watch_chars:
        sub = merged[
            merged["name"].fillna("").str.contains(ch) & (merged["pct_chg"].fillna(0) >= 9.0)
        ]
        by_day = sub.groupby("trade_date").agg(
            cnt=("symbol", "nunique"),
            fan=("fan_rotation_speed", "first"),
            reg=("regime_label", "first"),
        )
        spikes = by_day[by_day["cnt"] >= 3]
        if len(spikes) > 0:
            char_clusters.append(
                {
                    "char": ch,
                    "spike_days_ge3_stocks": len(spikes),
                    "max_same_day_stocks": int(spikes["cnt"].max()),
                    "avg_fan_speed_on_spike": (
                        round(float(spikes["fan"].dropna().mean()), 1)
                        if spikes["fan"].notna().any()
                        else None
                    ),
                    "sample_dates": spikes.sort_values("cnt", ascending=False)
                    .head(3)
                    .index.tolist(),
                }
            )

    hm = merged[merged["is_hot_money"]]
    inst = merged[merged["is_inst"]]
    return {
        "lhb_total_rows": len(lhb),
        "lhb_span": f"{lhb['trade_date'].min()}..{lhb['trade_date'].max()}",
        "hot_money_profile": {
            "count": len(hm),
            "median_float_mktcap_yi": (
                round(float(hm["float_mktcap"].dropna().median() / 1e8), 2)
                if hm["float_mktcap"].notna().any()
                else None
            ),
            "median_turnover_pct": (
                round(float(hm["turnover_pct"].dropna().median()), 2)
                if hm["turnover_pct"].notna().any()
                else None
            ),
            "median_net_buy_wan": (
                round(float(hm["net_buy"].dropna().median() / 1e4), 1)
                if hm["net_buy"].notna().any()
                else None
            ),
            "regime_dist": (hm["regime_label"].value_counts(normalize=True) * 100.0)
            .round(1)
            .to_dict(),
        },
        "institution_lhb_profile": {
            "count": len(inst),
            "median_float_mktcap_yi": (
                round(float(inst["float_mktcap"].dropna().median() / 1e8), 2)
                if inst["float_mktcap"].notna().any()
                else None
            ),
            "median_turnover_pct": (
                round(float(inst["turnover_pct"].dropna().median()), 2)
                if inst["turnover_pct"].notna().any()
                else None
            ),
        },
        "name_char_metaphysics_spikes": sorted(
            char_clusters, key=lambda x: x["spike_days_ge3_stocks"], reverse=True
        ),
    }


def analyze_latent_pre_rally_features(db_path: Path = DB_PATH) -> dict[str, Any]:
    """W3.4: Data-mine strictly PIT T0-1 pre-wave features differentiating big up-waves (>=40%) vs down-waves."""
    with connect_research(db_path=db_path, readonly=True) as conn:
        wdf = pd.read_sql_query(
            "SELECT level, direction, board_type, ret_total, regime_at_start, is_signal_led, pre_start_pit_json FROM waves_dual_level WHERE level='trend'",
            conn,
        )
    if wdf.empty:
        return {}
    parsed = []
    for _, r in wdf.iterrows():
        p = json.loads(r["pre_start_pit_json"]) if r["pre_start_pit_json"] else {}
        parsed.append(
            {
                "direction": r["direction"],
                "board_type": r["board_type"],
                "ret_total": float(r["ret_total"]),
                "regime": r["regime_at_start"],
                "signal_led": int(r["is_signal_led"] or 0),
                "pe_ttm": p.get("pe_ttm"),
                "pb_mrq": p.get("pb_mrq"),
                "chip_conc90": p.get("chip_conc90"),
                "chip_overhead": p.get("chip_overhead"),
                "chip_profit": p.get("chip_profit"),
                "yoy_ni": p.get("yoy_ni"),
                "roe_avg": p.get("roe_avg"),
                "holder_chg": p.get("holder_chg"),
                "bubble_temp": p.get("bubble_temp"),
            }
        )
    pdf = pd.DataFrame(parsed)
    big_up = pdf[(pdf["direction"] == "up") & (pdf["ret_total"] >= 0.40)]
    big_dn = pdf[(pdf["direction"] == "down") & (pdf["ret_total"] <= -0.25)]

    def _med(sub: pd.DataFrame, col: str) -> float | None:
        s = pd.to_numeric(sub[col], errors="coerce").dropna()
        return round(float(s.median()), 4) if len(s) >= 5 else None

    features = [
        "pe_ttm",
        "pb_mrq",
        "chip_conc90",
        "chip_overhead",
        "chip_profit",
        "yoy_ni",
        "roe_avg",
        "holder_chg",
        "bubble_temp",
    ]
    comparison = {}
    for f in features:
        comparison[f] = {
            "big_up_ge40_median": _med(big_up, f),
            "big_down_le_neg25_median": _med(big_dn, f),
        }
    return {
        "big_up_wave_count": len(big_up),
        "big_down_wave_count": len(big_dn),
        "big_up_regime_dist_pct": (
            (big_up["regime"].value_counts(normalize=True) * 100.0).round(1).to_dict()
            if len(big_up)
            else {}
        ),
        "big_down_regime_dist_pct": (
            (big_dn["regime"].value_counts(normalize=True) * 100.0).round(1).to_dict()
            if len(big_dn)
            else {}
        ),
        "pre_wave_feature_medians": comparison,
        "board_wave_counts": pdf.groupby(["board_type", "direction"])
        .size()
        .unstack(fill_value=0)
        .to_dict(orient="index"),
    }


def refresh_symbols_incremental(
    symbols: list[str],
    *,
    db_path: Path = DB_PATH,
) -> dict[str, Any]:
    """Incrementally recompute F5 indicators, PIT chips, 42 pattern events, and dual-level waves for a symbol subset.

    Only touches rows for `symbols` inside `pattern_events_pit` and `waves_dual_level`, leaving the rest
    of the 5,584-stock market lake untouched.
    """
    from research_engine.ingest.lake_store import normalize_canonical_symbol
    from research_engine.patterns.detectors import PATTERN_CATALOG, detect_all_patterns_pit
    from research_engine.patterns.probability_scorer import evaluate_forward_outcomes

    norm_syms = [normalize_canonical_symbol(s) for s in symbols]
    if not norm_syms:
        return {"symbols": [], "pattern_events_written": 0, "waves_written": 0}

    with connect_research(db_path=db_path, readonly=True) as conn:
        uni_df = pd.read_sql_query(
            "SELECT symbol, name, board_type, sector_sw1 FROM stock_universe", conn
        )
        uni_map = uni_df.set_index("symbol").to_dict(orient="index")
        reg_df = pd.read_sql_query(
            "SELECT trade_date, regime_label, bubble_temp_score FROM market_regime_daily", conn
        )
        reg_map = reg_df.set_index("trade_date").to_dict(orient="index")
        idx_df = pd.read_sql_query(
            "SELECT symbol, trade_date, close FROM index_daily_bars WHERE kind IN ('benchmark', 'sw1') ORDER BY trade_date ASC",
            conn,
        )
        placeholders = ",".join(["?"] * len(norm_syms))
        lhb_df = pd.read_sql_query(
            f"SELECT symbol, trade_date, available_at, net_buy, interpretation, reason FROM dragon_tiger_pit WHERE symbol IN ({placeholders})",
            conn,
            params=norm_syms,
        )
        fin_df = pd.read_sql_query(
            f"SELECT symbol, available_at, report_type, roe_avg, yoy_ni, forecast_chg_up FROM financials_pit WHERE symbol IN ({placeholders}) ORDER BY available_at ASC",
            conn,
            params=norm_syms,
        )
        hld_df = pd.read_sql_query(
            f"SELECT symbol, available_at, holder_chg_pct FROM holder_count_pit WHERE symbol IN ({placeholders}) ORDER BY available_at ASC",
            conn,
            params=norm_syms,
        )

    idx_series: dict[str, pd.Series] = {}
    for sym_i, grp in idx_df.groupby("symbol"):
        idx_series[str(sym_i)] = (
            grp.drop_duplicates("trade_date").set_index("trade_date")["close"].sort_index()
        )
    mkt_s = idx_series.get("000300.SH", idx_series.get("000001.SH", pd.Series(dtype=float)))

    lhb_by_sym = {s: g for s, g in lhb_df.groupby("symbol")} if not lhb_df.empty else {}
    fin_by_sym = {s: g for s, g in fin_df.groupby("symbol")} if not fin_df.empty else {}
    hld_by_sym = {s: g for s, g in hld_df.groupby("symbol")} if not hld_df.empty else {}

    evt_cols = [
        "event_id",
        "symbol",
        "board_type",
        "trade_date",
        "available_at",
        "pattern_id",
        "category",
        "direction",
        "regime_at_signal",
        "ret_5d",
        "ret_10d",
        "ret_20d",
        "ret_60d",
        "ret_120d",
        "max_up_60d",
        "max_dd_60d",
        "barrier_outcome",
        "days_to_outcome",
        "chip_profit_frac",
        "chip_conc90",
        "vol_ratio_20d",
        "pe_pct_rank",
        "details_json",
    ]
    wave_cols = [
        "wave_id",
        "symbol",
        "board_type",
        "level",
        "direction",
        "t_start",
        "t_end",
        "trading_days",
        "start_price",
        "end_price",
        "ret_total",
        "ret_market_beta",
        "ret_industry_beta",
        "ret_alpha",
        "max_drawdown_in_wave",
        "regime_at_start",
        "era_id",
        "dominant_drivers_json",
        "capital_type",
        "is_signal_led",
        "pre_start_pit_json",
        "mid_pit_json",
        "turn_pit_json",
        "confidence",
    ]

    evt_rows: list[tuple[Any, ...]] = []
    wave_rows: list[tuple[Any, ...]] = []
    per_symbol: dict[str, dict[str, Any]] = {}

    for sym in norm_syms:
        df = read_stock_bars(sym, db_path=db_path)
        if len(df) < 60:
            per_symbol[sym] = {"bars": len(df), "patterns": 0, "waves": 0, "skipped": True}
            continue
        meta = uni_map.get(sym, {})
        board = str(meta.get("board_type") or "MAIN")
        sec_name = str(meta.get("sector_sw1") or "")
        sw_code = SW1_NAME_TO_CODE.get(sec_name)
        ind_s = (
            idx_series.get(sw_code, pd.Series(dtype=float)) if sw_code else pd.Series(dtype=float)
        )

        enriched = compute_f5_indicators(df)
        chips = compute_rolling_chips_pit(df)
        for col in chips.columns:
            enriched[col] = chips[col].to_numpy()

        raw_c = enriched["close"].to_numpy(dtype=np.float64)
        c_qfq = enriched["close_qfq"].to_numpy(dtype=np.float64)
        adj = np.divide(
            c_qfq, raw_c, out=np.ones_like(c_qfq), where=(np.isfinite(raw_c) & (raw_c > 0))
        )
        h_qfq = enriched["high"].to_numpy(dtype=np.float64) * adj
        l_qfq = enriched["low"].to_numpy(dtype=np.float64) * adj
        dates = enriched["trade_date"].astype(str).tolist()
        chip_prof = enriched["chip_profit_frac"].to_numpy(dtype=np.float64)
        chip_conc = enriched["chip_conc90"].to_numpy(dtype=np.float64)
        chip_over = enriched["chip_overhead_pressure"].to_numpy(dtype=np.float64)
        pe_num = pd.to_numeric(enriched["pe_ttm"], errors="coerce")

        sym_evts = 0
        if len(df) >= 80:
            pe_pos = pe_num.where((pe_num > 0) & (pe_num < 300))
            pe_rank = pe_pos.expanding(min_periods=40).rank(pct=True).to_numpy()
            vol = (
                pd.to_numeric(enriched["volume"], errors="coerce")
                .fillna(0.0)
                .to_numpy(dtype=np.float64)
            )
            vma20 = pd.Series(vol).rolling(20, min_periods=20).mean().to_numpy()
            vratio = np.divide(
                vol, vma20, out=np.full_like(vol, np.nan), where=(np.isfinite(vma20) & (vma20 > 0))
            )
            signals = detect_all_patterns_pit(enriched, board_type=board)
            for spec in PATTERN_CATALOG:
                fire_indices = np.flatnonzero(signals[spec.pattern_id])
                for i in fire_indices:
                    dt = dates[i]
                    reg_lbl = str(reg_map.get(dt, {}).get("regime_label") or "unknown")
                    fwd = evaluate_forward_outcomes(c_qfq, h_qfq, l_qfq, int(i), spec.direction)
                    evt_rows.append(
                        (
                            f"{sym}:{dt}:{spec.pattern_id}",
                            sym,
                            board,
                            dt,
                            dt,
                            spec.pattern_id,
                            spec.category,
                            spec.direction,
                            reg_lbl,
                            fwd["ret_5d"],
                            fwd["ret_10d"],
                            fwd["ret_20d"],
                            fwd["ret_60d"],
                            fwd["ret_120d"],
                            fwd["max_up_60d"],
                            fwd["max_dd_60d"],
                            fwd["barrier_outcome"],
                            fwd["days_to_outcome"],
                            None if np.isnan(chip_prof[i]) else float(chip_prof[i]),
                            None if np.isnan(chip_conc[i]) else float(chip_conc[i]),
                            None if np.isnan(vratio[i]) else float(vratio[i]),
                            None if np.isnan(pe_rank[i]) else float(pe_rank[i]),
                            json.dumps(
                                {
                                    "chip_overhead": (
                                        None
                                        if np.isnan(chip_over[i])
                                        else round(float(chip_over[i]), 4)
                                    )
                                },
                                ensure_ascii=False,
                            ),
                        )
                    )
                    sym_evts += 1

        waves = segment_trend_waves(df, sym, board) + segment_short_impulse_waves(df, sym, board)
        enriched_idx = enriched.set_index("trade_date", drop=False)
        s_lhb = lhb_by_sym.get(sym, pd.DataFrame())
        s_fin = fin_by_sym.get(sym, pd.DataFrame())
        s_hld = hld_by_sym.get(sym, pd.DataFrame())
        sym_waves = 0
        for w in waves:
            mkt_ret = compute_interval_return(mkt_s, w.t_start, w.t_end)
            ind_ret = compute_interval_return(ind_s, w.t_start, w.t_end)
            beta_ref = ind_ret if ind_ret is not None else (mkt_ret or 0.0)
            alpha = w.ret_total - beta_ref
            reg_info = reg_map.get(w.t_start, {})
            reg_lbl = str(reg_info.get("regime_label") or "unknown")
            pre_row = enriched_idx.loc[w.t_start] if w.t_start in enriched_idx.index else None
            turn_row = enriched_idx.loc[w.t_end] if w.t_end in enriched_idx.index else None
            pre_fin = (
                s_fin[s_fin["available_at"] <= w.t_start] if not s_fin.empty else pd.DataFrame()
            )
            mid_lhb = (
                s_lhb[(s_lhb["available_at"] >= w.t_start) & (s_lhb["available_at"] <= w.t_end)]
                if not s_lhb.empty
                else pd.DataFrame()
            )
            pre_hld = (
                s_hld[s_hld["available_at"] <= w.t_start] if not s_hld.empty else pd.DataFrame()
            )

            pre_yoy_ni = None
            pre_roe = None
            if not pre_fin.empty:
                g_rows = pre_fin[pre_fin["report_type"] == "growth"].dropna(subset=["yoy_ni"])
                if not g_rows.empty:
                    pre_yoy_ni = float(g_rows.iloc[-1]["yoy_ni"])
                p_rows = pre_fin[pre_fin["report_type"] == "profit"].dropna(subset=["roe_avg"])
                if not p_rows.empty:
                    pre_roe = float(p_rows.iloc[-1]["roe_avg"])

            pe_s = (
                float(pre_row["pe_ttm"])
                if (pre_row is not None and pd.notna(pre_row["pe_ttm"]) and pre_row["pe_ttm"] > 0)
                else None
            )
            pe_e = (
                float(turn_row["pe_ttm"])
                if (
                    turn_row is not None and pd.notna(turn_row["pe_ttm"]) and turn_row["pe_ttm"] > 0
                )
                else None
            )
            drivers = [
                (
                    "大盘系统性普涨"
                    if (w.direction == "up" and mkt_ret and mkt_ret >= 0.15)
                    else ("技术破位/资金流出" if w.direction == "down" else "趋势/筹码共振")
                )
            ]
            era_id = (
                "2024_2026"
                if w.t_start >= "2024-09-19"
                else ("2021_2024" if w.t_start >= "2021-02-19" else "pre_2021")
            )
            wave_id = f"{sym}:{w.level}:{w.direction}:{w.t_start}:{w.t_end}"
            pre_pit = {
                "pe_ttm": round(pe_s, 2) if pe_s else None,
                "pre_yoy_ni": round(pre_yoy_ni, 4) if pre_yoy_ni is not None else None,
                "pre_roe": round(pre_roe, 4) if pre_roe is not None else None,
                "holder_chg_pct": (
                    round(float(pre_hld.iloc[-1]["holder_chg_pct"]), 2)
                    if (not pre_hld.empty and pd.notna(pre_hld.iloc[-1]["holder_chg_pct"]))
                    else None
                ),
            }
            mid_pit = {"lhb_hits": len(mid_lhb)}
            turn_pit = {"pe_ttm_end": round(pe_e, 2) if pe_e else None}
            wave_rows.append(
                (
                    wave_id,
                    sym,
                    board,
                    w.level,
                    w.direction,
                    w.t_start,
                    w.t_end,
                    w.trading_days,
                    w.start_price,
                    w.end_price,
                    w.ret_total,
                    mkt_ret,
                    ind_ret,
                    alpha,
                    w.max_drawdown_in_wave,
                    reg_lbl,
                    era_id,
                    json.dumps(drivers, ensure_ascii=False),
                    "institution_trend" if w.trading_days >= 40 else "mixed_market_flow",
                    1 if pre_yoy_ni is not None else 0,
                    json.dumps(pre_pit, ensure_ascii=False),
                    json.dumps(mid_pit, ensure_ascii=False),
                    json.dumps(turn_pit, ensure_ascii=False),
                    0.75,
                )
            )
            sym_waves += 1

        per_symbol[sym] = {
            "bars": len(df),
            "latest_date": dates[-1],
            "patterns": sym_evts,
            "waves": sym_waves,
        }

    with connect_research(db_path=db_path) as conn:
        placeholders = ",".join(["?"] * len(norm_syms))
        conn.execute(f"DELETE FROM pattern_events_pit WHERE symbol IN ({placeholders})", norm_syms)
        conn.execute(f"DELETE FROM waves_dual_level WHERE symbol IN ({placeholders})", norm_syms)
        n_evt = upsert_many(conn, "pattern_events_pit", evt_cols, evt_rows)
        n_wav = upsert_many(conn, "waves_dual_level", wave_cols, wave_rows)

    return {
        "symbols": norm_syms,
        "pattern_events_written": n_evt,
        "waves_written": n_wav,
        "per_symbol": per_symbol,
    }
