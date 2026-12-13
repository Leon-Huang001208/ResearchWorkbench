"""V2-5.3: Top-level Meta-Regime Dynamic Framework Scheduler.

Diagnoses daily/weekly A-share market soil and dynamically routes risk budget across curated
evergreen frameworks, outputting:
- `active_frameworks`: tailwind-matched frameworks with bounded suggested weights
- `dormant_frameworks`: red-light Kill-Switched frameworks with explicit sleep reasons
- `cash_and_shield_weight`: automatic cash / bond-gold buffer when risk frameworks hibernate
- Historical strictly PIT Meta-Regime combined equity curve with cash-period shading intervals
  and persistence into `macro_allocation_signals`.
"""

from __future__ import annotations

import json
import logging
import math
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH
from research_engine.frameworks.strategy_miner import (
    CANDIDATE_FRAMEWORKS,
    FRAMEWORK_SPEC_BY_ID,
    CandidateFrameworkSpec,
)
from research_engine.ingest.lake_store import (
    connect_research,
    lake_write_lock,
    upsert_many,
    utc_now_iso,
)
from research_engine.quant.factor_engine import _extract_cash_windows, _period_nav_from_returns

log = logging.getLogger(__name__)


@dataclass(frozen=True)
class MetaRegimeSchedule:
    as_of_date: str
    soil_diagnosis: dict[str, Any]
    active_frameworks: list[dict[str, Any]]
    dormant_frameworks: list[dict[str, Any]]
    total_active_weight: float
    cash_and_shield_weight: float
    regime_headline: str

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _evaluate_framework_fit(
    spec: CandidateFrameworkSpec,
    *,
    regime: str,
    fan_speed: float,
    bubble_temp: float,
    breadth_up: float,
    growth_vs_value: float,
    oos_sharpe: float = 0.5,
) -> tuple[bool, float, str]:
    """Return (is_active, raw_priority_score, rationale_or_sleep_reason)."""
    if spec.is_control_pitfall:
        return False, 0.0, "反面避坑对照组，永久红灯停用"

    if regime not in spec.allowed_regimes:
        return (
            False,
            0.0,
            f"红灯休眠：当前大盘处于 {regime} 土壤，不满足顺风环境 {list(spec.allowed_regimes)}",
        )
    if bubble_temp >= spec.max_bubble_temp:
        return (
            False,
            0.0,
            f"红灯休眠：泡沫温度 {bubble_temp:.1f} >= 熔断阈值 {spec.max_bubble_temp:.1f}",
        )
    if fan_speed >= spec.max_fan_speed:
        return (
            False,
            0.0,
            f"红灯休眠：电风扇轮动速度 {fan_speed:.1f} >= 降频阈值 {spec.max_fan_speed:.1f}",
        )
    if breadth_up < spec.min_breadth:
        return (
            False,
            0.0,
            f"红灯休眠：市场广度 {breadth_up:.2f} < 最低顺风阈值 {spec.min_breadth:.2f}",
        )

    if spec.kill_switch_mode == "non_panic_sleep" and (
        regime == "bull" or bubble_temp > spec.max_bubble_temp
    ):
        return (
            False,
            0.0,
            f"红灯休眠：非极端恐慌冰点区（泡沫温度 {bubble_temp:.1f}），左侧框架保持空仓等待",
        )

    # Compute tailwind affinity score
    base = max(0.35, min(2.2, 0.8 + 0.5 * oos_sharpe))
    reasons: list[str] = [f"土壤={regime}"]
    if spec.framework_id in {"fw_09_macro_all_weather_parity", "fw_20_bond_gold_crisis_shield"}:
        if regime == "bear":
            base *= 1.8
            reasons.append("熊市防御核心主盾加权")
        elif regime == "range":
            base *= 1.25
            reasons.append("震荡市压舱石配置")
    elif spec.framework_id in {
        "fw_01_deep_value_low_vol_dividend",
        "fw_19_fcf_high_dividend_shield",
    }:
        if growth_vs_value <= -2.0 or regime != "bull":
            base *= 1.35
            reasons.append("价值/红利风格顺风加权")
    elif spec.framework_id in {
        "fw_03_seven_dim_resonance_trend",
        "fw_13_high_elasticity_growth_swing",
        "fw_14_vcp_platform_breakout",
    }:
        if regime == "bull" and fan_speed < 72.0:
            base *= 1.4
            reasons.append("牛市主线趋势顺风加权")
    elif spec.framework_id == "fw_02_extreme_panic_ice_contrarian":
        base *= 1.5
        reasons.append("极端恐慌冰点左侧反击窗口激活")
    elif fan_speed >= 76.0 and spec.framework_id in {
        "fw_08_sentiment_ice_leader_rebound",
        "fw_17_multifactor_ridge_cross_section",
        "fw_18_multifactor_tree_cross_section",
    }:
        base *= 1.2
        reasons.append("震荡轮动期分散反转/多因子降噪")

    return True, round(base, 4), "；".join(reasons)


def diagnose_meta_regime_schedule(
    *,
    as_of_date: str,
    regime: str,
    trend_score: float | None = None,
    fan_rotation_speed: float | None = None,
    bubble_temp_score: float | None = None,
    breadth_up_ratio: float | None = None,
    growth_vs_value_20d: float | None = None,
    erp_spread: float | None = None,
    sentiment_phase: str | None = None,
    selected_framework_ids: list[str] | None = None,
    framework_sharpes: dict[str, float] | None = None,
) -> MetaRegimeSchedule:
    """Diagnose market soil and output activated framework weights + red-light dormant list."""
    reg = str(regime or "range").strip().lower()
    fan = float(fan_rotation_speed) if fan_rotation_speed is not None else 50.0
    bub = float(bubble_temp_score) if bubble_temp_score is not None else 50.0
    breadth = float(breadth_up_ratio) if breadth_up_ratio is not None else 0.45
    g_vs_v = float(growth_vs_value_20d) if growth_vs_value_20d is not None else 0.0
    sharpes = framework_sharpes or {}

    if selected_framework_ids:
        specs = [
            FRAMEWORK_SPEC_BY_ID[fid]
            for fid in selected_framework_ids
            if fid in FRAMEWORK_SPEC_BY_ID
        ]
    else:
        specs = [s for s in CANDIDATE_FRAMEWORKS if not s.is_control_pitfall]

    # Regime-level maximum total active risk-framework budget
    if reg == "bull" and bub < 85.0:
        max_total_budget = 0.92 if fan < 78.0 else 0.75
        headline = (
            "牛市主线扩张期：优先激活趋势共振/质量白马/多因子进攻框架"
            if fan < 78.0
            else "牛市高速电风扇期：关停追高突破框架，切换低拥挤/红利/全天候"
        )
    elif reg == "range" and bub < 85.0:
        max_total_budget = 0.72 if fan < 80.0 else 0.55
        headline = (
            "箱体震荡结构期：激活价值红利+多因子+全天候哑铃配置，保留 28%–45% 防御缓冲"
            if fan < 80.0
            else "震荡高速电风扇期：严控追涨，休眠趋势突破框架，以防御与反转低吸为主"
        )
    else:
        max_total_budget = 0.40
        headline = "熊市主跌/泡沫过热红灯期：多数权益框架强制休眠空仓，仅保留债金避险盾与全天候防御"

    raw_active: list[tuple[CandidateFrameworkSpec, float, str]] = []
    dormant: list[dict[str, Any]] = []

    for spec in specs:
        ok, score, reason = _evaluate_framework_fit(
            spec,
            regime=reg,
            fan_speed=fan,
            bubble_temp=bub,
            breadth_up=breadth,
            growth_vs_value=g_vs_v,
            oos_sharpe=float(sharpes.get(spec.framework_id, 0.5)),
        )
        if ok:
            raw_active.append((spec, score, reason))
        else:
            dormant.append(
                {
                    "framework_id": spec.framework_id,
                    "name": spec.name,
                    "school": spec.school,
                    "status": "RED_DORMANT",
                    "suggested_weight": 0.0,
                    "sleep_reason": reason,
                }
            )

    raw_active.sort(key=lambda item: item[1], reverse=True)
    # Cap active simultaneous frameworks to top-6 so allocation remains focused & low-friction
    focused = raw_active[:6]
    for spec, _sc, _rsn in raw_active[6:]:
        dormant.append(
            {
                "framework_id": spec.framework_id,
                "name": spec.name,
                "school": spec.school,
                "status": "STANDBY_QUEUE",
                "suggested_weight": 0.0,
                "sleep_reason": "顺风替补席（当前聚焦前 6 套主战框架以控制摩擦成本）",
            }
        )

    tot_score = sum(x[1] for x in focused)
    active_list: list[dict[str, Any]] = []
    assigned = 0.0
    for spec, score, reason in focused:
        w = round(max_total_budget * (score / tot_score), 4) if tot_score > 0 else 0.0
        # Single framework weight cap 0.30
        w = min(0.30, w)
        assigned += w
        active_list.append(
            {
                "framework_id": spec.framework_id,
                "name": spec.name,
                "school": spec.school,
                "status": "GREEN_ACTIVE",
                "suggested_weight": w,
                "activation_reason": reason,
                "kill_switch_rule": spec.manual.kill_switch_rule,
            }
        )

    assigned = round(min(1.0, assigned), 4)
    cash_shield = round(max(0.0, 1.0 - assigned), 4)
    soil = {
        "as_of_date": as_of_date,
        "regime": reg,
        "trend_score": round(float(trend_score), 1) if trend_score is not None else None,
        "fan_rotation_speed": round(fan, 1),
        "bubble_temp_score": round(bub, 1),
        "breadth_up_ratio": round(breadth, 3),
        "growth_vs_value_20d_pct": round(g_vs_v, 2),
        "erp_spread": round(float(erp_spread), 2) if erp_spread is not None else None,
        "sentiment_phase": sentiment_phase or "unknown",
    }
    return MetaRegimeSchedule(
        as_of_date=as_of_date,
        soil_diagnosis=soil,
        active_frameworks=active_list,
        dormant_frameworks=dormant,
        total_active_weight=assigned,
        cash_and_shield_weight=cash_shield,
        regime_headline=headline,
    )


def simulate_meta_regime_portfolio(
    mining_result: dict[str, Any],
    *,
    db_path: Path = DB_PATH,
    horizon_days: int = 5,
    oos_split_date: str = "2022-01-01",
    publish_signal: bool = False,
    export_parquet: bool = False,
) -> dict[str, Any]:
    """Backtest the top-level Meta-Regime Dynamic Framework Scheduler & optionally persist latest signal.

    Strictly causal PIT discipline:
    - Never feeds full-sample/future OOS Sharpe into historical dates; computes rolling trailing Sharpe
      strictly prior to `dt` with a 1-period embargo gap.
    - Aligns `market_regime_daily` onto the PRIOR Friday (`shift(1)`) so week `dt` decisions only see
      regime state observed before the week's return window opens (zero within-week lookahead).
    """
    selected_ids: list[str] = list(mining_result.get("selected_framework_ids") or [])
    ret_dict: dict[str, dict[str, float]] = mining_result.get("return_series") or {}
    if not selected_ids or not ret_dict:
        return {"available": False, "reason": "no_selected_frameworks"}

    raw_df = pd.DataFrame(
        {fid: pd.Series(ret_dict[fid]) for fid in selected_ids if fid in ret_dict}
    ).sort_index()
    if raw_df.empty:
        return {"available": False, "reason": "empty_return_matrix"}
    # Align mixed stock/ETF/SW1 rebalance grids onto canonical weekly buckets (no double-counting periods)
    raw_df.index = pd.to_datetime(raw_df.index)
    ret_df = (1.0 + raw_df.fillna(0.0)).resample("W-FRI").prod() - 1.0
    valid_weeks = raw_df.notna().astype(int).resample("W-FRI").sum().sum(axis=1) > 0
    ret_df = ret_df.loc[valid_weeks]
    ret_dt_index = ret_df.index
    ret_df.index = ret_df.index.strftime("%Y-%m-%d")

    with connect_research(db_path=db_path, readonly=True) as conn:
        reg_df = pd.read_sql_query(
            "SELECT * FROM market_regime_daily ORDER BY trade_date ASC",
            conn,
        )

    if not reg_df.empty:
        reg_df["trade_date"] = pd.to_datetime(reg_df["trade_date"])
        reg_df = reg_df.set_index("trade_date").sort_index()
        # Resample to W-FRI, forward-fill holiday Fridays, then shift(1) so week `t` uses strictly prior week's close
        reg_weekly = reg_df.resample("W-FRI").last().ffill().shift(1)
        reg_a = reg_weekly.reindex(ret_dt_index, method="ffill")
        reg_a.index = reg_a.index.strftime("%Y-%m-%d")
        latest_reg_row = reg_df.iloc[-1]
        latest_reg_date = reg_df.index[-1].strftime("%Y-%m-%d")
    else:
        reg_a = pd.DataFrame(index=ret_df.index)
        latest_reg_row = None
        latest_reg_date = str(ret_df.index[-1])

    periods_per_year = max(242.0 / max(horizon_days, 1), 1.0)
    rf_period = 0.022 / periods_per_year
    sqrt_ppy = math.sqrt(periods_per_year)

    meta_dates: list[str] = []
    meta_rets: list[float] = []
    equal_ai_rets: list[float] = []
    cash_flags: list[bool] = []
    latest_schedule: MetaRegimeSchedule | None = None

    for idx, dt in enumerate(ret_df.index):
        dt_str = str(dt)
        r_row = reg_a.loc[dt] if dt in reg_a.index else None
        reg = (
            str(r_row["regime_label"])
            if r_row is not None and pd.notna(r_row.get("regime_label"))
            else "range"
        )
        fan = (
            float(r_row["fan_rotation_speed"])
            if r_row is not None and pd.notna(r_row.get("fan_rotation_speed"))
            else 50.0
        )
        bub = (
            float(r_row["bubble_temp_score"])
            if r_row is not None and pd.notna(r_row.get("bubble_temp_score"))
            else 50.0
        )
        breadth = (
            float(r_row["breadth_up_ratio"])
            if r_row is not None and pd.notna(r_row.get("breadth_up_ratio"))
            else 0.45
        )
        g_vs_v = (
            float(r_row["growth_vs_value_20d"])
            if r_row is not None and pd.notna(r_row.get("growth_vs_value_20d"))
            else 0.0
        )
        t_score = (
            float(r_row["trend_score"])
            if r_row is not None and pd.notna(r_row.get("trend_score"))
            else None
        )
        erp = (
            float(r_row["erp_spread"])
            if r_row is not None and pd.notna(r_row.get("erp_spread"))
            else None
        )
        s_phase = (
            str(r_row["sentiment_phase"])
            if r_row is not None and pd.notna(r_row.get("sentiment_phase"))
            else "unknown"
        )

        # Strictly causal trailing Sharpe computed over [idx - 53, idx - 1) (1-week embargo, zero lookahead)
        trailing_sharpes: dict[str, float] = {}
        end_hist = max(0, idx - 1)
        start_hist = max(0, end_hist - 52)
        if end_hist - start_hist >= 12:
            hist_slice = ret_df.iloc[start_hist:end_hist]
            for fid in selected_ids:
                if fid in hist_slice.columns:
                    vals = hist_slice[fid].dropna().to_numpy(dtype=np.float64)
                    if len(vals) >= 12:
                        sd = float(np.std(vals, ddof=1))
                        trailing_sharpes[fid] = (
                            (float(np.mean(vals)) / sd) * sqrt_ppy if sd > 1e-12 else 0.0
                        )
                    else:
                        trailing_sharpes[fid] = 0.0
                else:
                    trailing_sharpes[fid] = 0.0
        else:
            trailing_sharpes = {fid: 0.0 for fid in selected_ids}

        sched = diagnose_meta_regime_schedule(
            as_of_date=dt_str,
            regime=reg,
            trend_score=t_score,
            fan_rotation_speed=fan,
            bubble_temp_score=bub,
            breadth_up_ratio=breadth,
            growth_vs_value_20d=g_vs_v,
            erp_spread=erp,
            sentiment_phase=s_phase,
            selected_framework_ids=selected_ids,
            framework_sharpes=trailing_sharpes,
        )

        day_vals = ret_df.loc[dt].dropna()
        port_r = sched.cash_and_shield_weight * rf_period
        for item in sched.active_frameworks:
            fid = item["framework_id"]
            if fid in day_vals.index:
                port_r += float(item["suggested_weight"]) * float(day_vals[fid])
            else:
                port_r += float(item["suggested_weight"]) * rf_period

        meta_dates.append(dt_str)
        meta_rets.append(port_r)
        equal_ai_rets.append(float(day_vals.mean()) if len(day_vals) else 0.0)
        cash_flags.append(sched.cash_and_shield_weight >= 0.45)

    # Latest live schedule (as of the latest available regime date, using trailing 52w causal Sharpe)
    latest_trailing_sharpes: dict[str, float] = {}
    tail_slice = ret_df.iloc[max(0, len(ret_df) - 52) :]
    for fid in selected_ids:
        if fid in tail_slice.columns:
            vals = tail_slice[fid].dropna().to_numpy(dtype=np.float64)
            sd = float(np.std(vals, ddof=1)) if len(vals) >= 12 else 0.0
            latest_trailing_sharpes[fid] = (
                (float(np.mean(vals)) / sd) * sqrt_ppy if sd > 1e-12 else 0.0
            )
        else:
            latest_trailing_sharpes[fid] = 0.0

    if latest_reg_row is not None:
        latest_schedule = diagnose_meta_regime_schedule(
            as_of_date=latest_reg_date,
            regime=(
                str(latest_reg_row["regime_label"])
                if pd.notna(latest_reg_row.get("regime_label"))
                else "range"
            ),
            trend_score=(
                float(latest_reg_row["trend_score"])
                if pd.notna(latest_reg_row.get("trend_score"))
                else None
            ),
            fan_rotation_speed=(
                float(latest_reg_row["fan_rotation_speed"])
                if pd.notna(latest_reg_row.get("fan_rotation_speed"))
                else 50.0
            ),
            bubble_temp_score=(
                float(latest_reg_row["bubble_temp_score"])
                if pd.notna(latest_reg_row.get("bubble_temp_score"))
                else 50.0
            ),
            breadth_up_ratio=(
                float(latest_reg_row["breadth_up_ratio"])
                if pd.notna(latest_reg_row.get("breadth_up_ratio"))
                else 0.45
            ),
            growth_vs_value_20d=(
                float(latest_reg_row["growth_vs_value_20d"])
                if pd.notna(latest_reg_row.get("growth_vs_value_20d"))
                else 0.0
            ),
            erp_spread=(
                float(latest_reg_row["erp_spread"])
                if pd.notna(latest_reg_row.get("erp_spread"))
                else None
            ),
            sentiment_phase=(
                str(latest_reg_row["sentiment_phase"])
                if pd.notna(latest_reg_row.get("sentiment_phase"))
                else "unknown"
            ),
            selected_framework_ids=selected_ids,
            framework_sharpes=latest_trailing_sharpes,
        )

    meta_perf = _period_nav_from_returns(meta_dates, meta_rets, horizon_days)
    eq_perf = _period_nav_from_returns(meta_dates, equal_ai_rets, horizon_days)
    oos_idx = [i for i, d in enumerate(meta_dates) if d >= oos_split_date]
    oos_meta_perf = (
        _period_nav_from_returns(
            [meta_dates[i] for i in oos_idx], [meta_rets[i] for i in oos_idx], horizon_days
        )
        if len(oos_idx) >= 4
        else {}
    )
    oos_meta_perf.pop("nav_curve", None)
    meta_curve = meta_perf.pop("nav_curve", [])
    eq_curve = eq_perf.pop("nav_curve", [])
    eq_map = {pt["date"]: pt for pt in eq_curve}
    flag_map = dict(zip(meta_dates, cash_flags))
    nav_sample = [
        {
            "date": pt["date"],
            "nav_meta_scheduler": pt["nav"],
            "nav_equal_weight": eq_map.get(pt["date"], {}).get("nav", pt["nav"]),
            "dd_meta_pct": pt["dd_pct"],
            "defensive_cash_mode": bool(flag_map.get(pt["date"], False)),
        }
        for pt in meta_curve
    ]

    signal_receipt = None
    if publish_signal and latest_schedule is not None:
        root = db_path.parent.parent
        eq_w = round(
            sum(
                float(x["suggested_weight"])
                for x in latest_schedule.active_frameworks
                if x["framework_id"] != "fw_20_bond_gold_crisis_shield"
            ),
            4,
        )
        shield_w = round(
            sum(
                float(x["suggested_weight"])
                for x in latest_schedule.active_frameworks
                if x["framework_id"] == "fw_20_bond_gold_crisis_shield"
            ),
            4,
        )
        bond_w = round(shield_w * 0.65 + latest_schedule.cash_and_shield_weight * 0.40, 4)
        gold_w = round(shield_w * 0.35 + latest_schedule.cash_and_shield_weight * 0.20, 4)
        cash_w = round(max(0.0, 1.0 - eq_w - bond_w - gold_w), 4)
        with lake_write_lock(root):
            with connect_research(db_path=db_path, readonly=False) as conn:
                upsert_many(
                    conn,
                    "macro_allocation_signals",
                    [
                        "trade_date",
                        "business_date",
                        "available_at",
                        "pit_basis",
                        "regime_label",
                        "equity_weight",
                        "bond_weight",
                        "gold_weight",
                        "cash_weight",
                        "signals_json",
                        "source",
                    ],
                    [
                        (
                            latest_schedule.as_of_date,
                            latest_schedule.as_of_date,
                            latest_schedule.as_of_date,
                            "derived_reference",
                            latest_schedule.soil_diagnosis["regime"],
                            eq_w,
                            bond_w,
                            gold_w,
                            cash_w,
                            json.dumps(latest_schedule.to_dict(), ensure_ascii=False),
                            "track_d_meta_scheduler",
                        )
                    ],
                )
            if export_parquet:
                from research_engine.ingest.export_duckdb_parquet import (
                    export_lake_to_parquet_and_duckdb,
                )

                export_lake_to_parquet_and_duckdb(
                    db_path=db_path,
                    lake_root=root,
                    tables=["macro_allocation_signals"],
                )
        signal_receipt = {"as_of_date": latest_schedule.as_of_date, "upserted": 1}

    return {
        "available": True,
        "generated_at": utc_now_iso(),
        "meta_performance": meta_perf,
        "oos_meta_performance": oos_meta_perf,
        "equal_weight_benchmark": eq_perf,
        "defensive_cash_ratio_pct": (
            round(float(np.mean(cash_flags) * 100.0), 1) if cash_flags else 0.0
        ),
        "cash_shading_windows": _extract_cash_windows(meta_dates, cash_flags),
        "latest_schedule": latest_schedule.to_dict() if latest_schedule else None,
        "nav_series_sample": nav_sample,
        "signal_receipt": signal_receipt,
    }
