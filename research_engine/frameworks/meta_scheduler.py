"""V3-B.3 & V3-B.4: Closed-Loop Decay-Aware Dual-Profile Meta-Regime Dynamic Framework Scheduler.

Upgrades over V2:
- Full V3 5-state market soil support (`bull_main_wave`, `rebound_rotation`, `range_chop`,
  `bubble_overheat`, `bear_defensive`) with 100% backward compatibility for legacy 3-state labels.
- Hard closed-loop integration with `Decay Monitor`:
  - `RED_SUSPEND` frameworks are ALWAYS forced to 0% weight and moved into `dormant_frameworks`
    (`RED_DECAY_SUSPENDED`), reallocating released budget to green same-soil frameworks or shield.
  - `YELLOW_DECAY_WATCH` frameworks are capped at 0.5x weight (`YELLOW_DOWNWEIGHTED`).
  - Historical simulation uses strictly causal rolling trailing decay states (1-week embargo,
    zero future leakage).
- Dual-Profile Risk Routing:
  - `right_side_high_beta` (`aggressive`, user primary account anchor): up to 95%–100% high-beta
    right-side equity budget in `bull_main_wave`, 80% in `rebound_rotation`, strict Kill-Switch
    to real `bond_daily_raw` Bond-Gold Shield in `bear_defensive`/`bubble_overheat` (target MaxDD <= 25%).
  - `steady_balanced` (`balanced`, conservative benchmark): bounded equity budget with heavy
    defensive shield allocation (target MaxDD < 15%).
- Persists both profiles inside `macro_allocation_signals.signals_json["profiles"]` so Web Cockpit
  (`pit_cockpit_routes.py`) and `/mcp/harness` (`pit_research_bridge.py`) switch seamlessly.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from research_engine import DB_PATH
from research_engine.features.market_regime_and_fan import (
    is_defensive_regime,
    normalize_regime_5state,
    regime_to_legacy_3state,
)
from research_engine.frameworks.strategy_miner import (
    ALL_CANDIDATE_FRAMEWORKS_V3,
    FRAMEWORK_SPEC_BY_ID,
    CandidateFrameworkSpec,
    _build_bond_gold_shield_series,
)
from research_engine.ingest.lake_store import (
    connect_research,
    lake_write_lock,
    upsert_many,
    utc_now_iso,
)
from research_engine.ops.decay_monitor import (
    classify_framework_archetype,
    evaluate_causal_rolling_decay_states,
    evaluate_strategy_decay,
    verify_decay_meta_consistency,
)
from research_engine.quant.factor_engine import _extract_cash_windows, _period_nav_from_returns

log = logging.getLogger(__name__)

PROFILE_ALIASES: dict[str, str] = {
    "aggressive": "right_side_high_beta",
    "right_side_high_beta": "right_side_high_beta",
    "balanced": "steady_balanced",
    "steady_balanced": "steady_balanced",
}


def normalize_profile_name(profile: str | None) -> str:
    key = str(profile or "right_side_high_beta").strip().lower()
    return PROFILE_ALIASES.get(key, "right_side_high_beta")


@dataclass(frozen=True)
class MetaRegimeSchedule:
    as_of_date: str
    soil_diagnosis: dict[str, Any]
    active_frameworks: list[dict[str, Any]]
    dormant_frameworks: list[dict[str, Any]]
    total_active_weight: float
    cash_and_shield_weight: float
    regime_headline: str
    profile: str = "right_side_high_beta"
    decay_closed_loop_applied: bool = True

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)


def _regime_allowed(spec: CandidateFrameworkSpec, canon_reg: str) -> bool:
    allowed = {normalize_regime_5state(r) for r in spec.allowed_regimes}
    # Legacy specs listing "range" also allow "rebound_rotation"
    if "range" in spec.allowed_regimes or "range_chop" in allowed:
        allowed.add("rebound_rotation")
    if "bear" in spec.allowed_regimes or "bear_defensive" in allowed:
        allowed.add("bubble_overheat")
    return canon_reg in allowed


def _evaluate_framework_fit(
    spec: CandidateFrameworkSpec,
    *,
    canon_regime: str,
    fan_speed: float,
    bubble_temp: float,
    breadth_up: float,
    growth_vs_value: float,
    oos_sharpe: float = 0.5,
    profile: str = "right_side_high_beta",
) -> tuple[bool, float, str]:
    """Return (is_active, raw_priority_score, rationale_or_sleep_reason)."""
    if spec.is_control_pitfall:
        return False, 0.0, "反面避坑对照组，永久红灯停用"

    arch = classify_framework_archetype(
        spec.framework_id,
        school=spec.school,
        explicit_archetype=(
            spec.risk_archetype if spec.risk_archetype == "defensive_shield" else None
        ),
    )
    defensive_soil = is_defensive_regime(canon_regime, bubble_temp)

    if defensive_soil and arch != "defensive_shield":
        return (
            False,
            0.0,
            f"红灯休眠：当前处于防御/过热土壤({canon_regime}, 泡沫={bubble_temp:.1f})，权益框架强制空仓切债金盾",
        )

    if not _regime_allowed(spec, canon_regime):
        return (
            False,
            0.0,
            f"红灯休眠：当前土壤 {canon_regime} 不满足顺风环境 {list(spec.allowed_regimes)}",
        )
    if bubble_temp >= spec.max_bubble_temp and arch != "defensive_shield":
        return (
            False,
            0.0,
            f"红灯休眠：泡沫温度 {bubble_temp:.1f} >= 熔断阈值 {spec.max_bubble_temp:.1f}",
        )
    if fan_speed >= spec.max_fan_speed and arch != "defensive_shield":
        return (
            False,
            0.0,
            f"红灯休眠：电风扇轮动速度 {fan_speed:.1f} >= 降频阈值 {spec.max_fan_speed:.1f}",
        )
    if breadth_up < spec.min_breadth and arch != "defensive_shield":
        return (
            False,
            0.0,
            f"红灯休眠：市场广度 {breadth_up:.2f} < 最低顺风阈值 {spec.min_breadth:.2f}",
        )
    if spec.kill_switch_mode == "non_panic_sleep" and (
        canon_regime in {"bull_main_wave", "bubble_overheat"} or bubble_temp > spec.max_bubble_temp
    ):
        return (
            False,
            0.0,
            f"红灯休眠：非极端恐慌冰点区（土壤={canon_regime}, 泡沫={bubble_temp:.1f}），左侧框架保持空仓等待",
        )

    # Compute tailwind affinity score
    base = max(0.30, min(2.6, 0.85 + 0.55 * oos_sharpe))
    reasons: list[str] = [f"土壤={canon_regime}"]

    if arch == "defensive_shield":
        if defensive_soil:
            base *= 2.2
            reasons.append("熊市/泡沫顶债金避险主盾加权")
        elif profile == "steady_balanced":
            base *= 1.65
            reasons.append("稳健档压舱石配置")
        elif canon_regime == "range_chop":
            base *= 1.15
            reasons.append("震荡市防回撤缓冲")
        elif canon_regime == "bull_main_wave" and profile == "right_side_high_beta":
            base *= 0.40
            reasons.append("主升浪进攻档轻配防御底仓")
    elif spec.style_profile == "right_side_high_beta" or spec.framework_id in {
        "fw_03_seven_dim_resonance_trend",
        "fw_13_high_elasticity_growth_swing",
        "fw_14_vcp_platform_breakout",
    }:
        if profile == "right_side_high_beta":
            if canon_regime == "bull_main_wave":
                base *= 1.75
                reasons.append("进攻主档·右侧主升浪核心矛加权")
            elif canon_regime == "rebound_rotation":
                base *= 1.45
                reasons.append("进攻主档·结构反弹右侧弹性加权")
            else:
                base *= 1.05
                reasons.append("箱体期精选右侧龙头")
        else:
            base *= 0.85 if canon_regime in {"bull_main_wave", "rebound_rotation"} else 0.55
            reasons.append("稳健对照档适度控弹性仓位")
    elif spec.framework_id in {
        "fw_01_deep_value_low_vol_dividend",
        "fw_19_fcf_high_dividend_shield",
    }:
        if profile == "steady_balanced" or growth_vs_value <= -2.0 or canon_regime == "range_chop":
            base *= 1.35
            reasons.append("价值/低波红利顺风加权")
    elif spec.framework_id == "fw_02_extreme_panic_ice_contrarian":
        base *= 1.45
        reasons.append("极端恐慌冰点左侧反击激活")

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
    decay_states: dict[str, dict[str, Any]] | None = None,
    profile: str = "right_side_high_beta",
) -> MetaRegimeSchedule:
    """Diagnose market soil and output Decay-closed-loop framework weights for the chosen risk profile."""
    raw_reg = str(regime or "range_chop").strip().lower()
    canon_reg = normalize_regime_5state(raw_reg)
    prof = normalize_profile_name(profile)
    fan = float(fan_rotation_speed) if fan_rotation_speed is not None else 50.0
    bub = float(bubble_temp_score) if bubble_temp_score is not None else 50.0
    breadth = float(breadth_up_ratio) if breadth_up_ratio is not None else 0.45
    g_vs_v = float(growth_vs_value_20d) if growth_vs_value_20d is not None else 0.0
    sharpes = framework_sharpes or {}
    decay_map = decay_states or {}

    if selected_framework_ids:
        specs = [
            FRAMEWORK_SPEC_BY_ID[fid]
            for fid in selected_framework_ids
            if fid in FRAMEWORK_SPEC_BY_ID
        ]
    else:
        specs = [s for s in ALL_CANDIDATE_FRAMEWORKS_V3 if not s.is_control_pitfall]

    # Dual-profile regime-level risk budgets
    if prof == "right_side_high_beta":
        max_single_cap = 0.35
        if canon_reg == "bull_main_wave" and bub < 85.0:
            max_total_budget = 0.96 if fan < 82.0 else 0.84
            headline = "【进攻主档·右侧主升浪】多宽基与广度全面共振，高弹性右侧框架满额出击（最高 96% 权益）"
        elif canon_reg == "rebound_rotation" and bub < 85.0:
            max_total_budget = 0.82 if fan < 84.0 else 0.68
            headline = "【进攻主档·结构反弹轮动】中盘/成长宽度修复与涨停赚钱效应回暖，激活右侧弹性与量化框架"
        elif canon_reg == "range_chop" and bub < 85.0:
            max_total_budget = 0.65 if fan < 82.0 else 0.52
            headline = "【进攻主档·箱体震荡】精选右侧主线与多因子 Alpha，保留 35%–48% 债金防御缓冲"
        else:
            max_total_budget = 0.42
            headline = "【进攻主档·Kill-Switch 防御】熊市主跌/泡沫过热红灯期，全部权益框架强制归零切入国债+黄金盾"
    else:  # steady_balanced
        max_single_cap = 0.25
        if canon_reg == "bull_main_wave" and bub < 85.0:
            max_total_budget = 0.68 if fan < 82.0 else 0.58
            headline = "【稳健对照档·右侧主升浪】适度参与权益进攻（<=68%），保留 >=32% 债金/现金压舱石控回撤 <15%"
        elif canon_reg == "rebound_rotation" and bub < 85.0:
            max_total_budget = 0.56 if fan < 84.0 else 0.48
            headline = "【稳健对照档·结构反弹】半仓权益+半仓债金防御哑铃均衡"
        elif canon_reg == "range_chop" and bub < 85.0:
            max_total_budget = 0.48 if fan < 82.0 else 0.40
            headline = "【稳健对照档·箱体震荡】以低波红利、全天候与债金盾为主，严控波动"
        else:
            max_total_budget = 0.36
            headline = (
                "【稳健对照档·熊市/泡沫防御】权益压缩至 0%，全额切换国债+黄金避险盾与货币现金"
            )

    green_candidates: list[tuple[CandidateFrameworkSpec, float, str]] = []
    yellow_candidates: list[tuple[CandidateFrameworkSpec, float, str]] = []
    dormant: list[dict[str, Any]] = []

    for spec in specs:
        d_info = decay_map.get(spec.framework_id)
        d_status = str(d_info.get("status") or "GREEN_HEALTHY") if d_info else "GREEN_HEALTHY"

        # Hard closed-loop gate: RED_SUSPEND is ALWAYS excluded from active allocation (weight = 0.0)
        if d_status == "RED_SUSPEND":
            dormant.append(
                {
                    "framework_id": spec.framework_id,
                    "name": spec.name,
                    "school": spec.school,
                    "status": "RED_DECAY_SUSPENDED",
                    "decay_status": "RED_SUSPEND",
                    "suggested_weight": 0.0,
                    "sleep_reason": f"Decay Monitor 红灯闭环熔断归零：{d_info.get('action', '样本外失效') if d_info else ''}",
                }
            )
            continue

        ok, score, reason = _evaluate_framework_fit(
            spec,
            canon_regime=canon_reg,
            fan_speed=fan,
            bubble_temp=bub,
            breadth_up=breadth,
            growth_vs_value=g_vs_v,
            oos_sharpe=float(sharpes.get(spec.framework_id, 0.5)),
            profile=prof,
        )
        if not ok:
            dormant.append(
                {
                    "framework_id": spec.framework_id,
                    "name": spec.name,
                    "school": spec.school,
                    "status": "RED_DORMANT",
                    "decay_status": d_status,
                    "suggested_weight": 0.0,
                    "sleep_reason": reason,
                }
            )
            continue

        if d_status == "YELLOW_DECAY_WATCH":
            yellow_candidates.append((spec, score, f"{reason}｜Decay黄灯自动降权50%"))
        else:
            green_candidates.append((spec, score, reason))

    green_candidates.sort(key=lambda x: x[1], reverse=True)
    yellow_candidates.sort(key=lambda x: x[1], reverse=True)

    # Prioritize GREEN_HEALTHY frameworks; fill remaining slots (up to 6) with YELLOW_DECAY_WATCH
    focused_green = green_candidates[:6]
    rem_slots = max(0, 6 - len(focused_green))
    focused_yellow = yellow_candidates[:rem_slots]

    for spec, _sc, _rsn in [*green_candidates[6:], *yellow_candidates[rem_slots:]]:
        dormant.append(
            {
                "framework_id": spec.framework_id,
                "name": spec.name,
                "school": spec.school,
                "status": "STANDBY_QUEUE",
                "decay_status": (decay_map.get(spec.framework_id) or {}).get(
                    "status", "GREEN_HEALTHY"
                ),
                "suggested_weight": 0.0,
                "sleep_reason": "顺风替补席（聚焦前 6 套主战框架控制摩擦成本）",
            }
        )

    # First allocate raw weights proportional to priority score, then apply 0.5x to YELLOW and
    # smoothly redistribute released budget to GREEN_HEALTHY frameworks (respecting max_single_cap).
    all_focused = [(spec, sc, rsn, "GREEN_HEALTHY", 1.0) for spec, sc, rsn in focused_green] + [
        (spec, sc, rsn, "YELLOW_DECAY_WATCH", 0.5) for spec, sc, rsn in focused_yellow
    ]

    tot_raw_score = sum(x[1] for x in all_focused)
    prelim: list[dict[str, Any]] = []
    released = 0.0
    for spec, score, reason, d_st, mult in all_focused:
        raw_w = max_total_budget * (score / tot_raw_score) if tot_raw_score > 0 else 0.0
        eff_w = min(max_single_cap * mult, raw_w * mult)
        if mult < 1.0:
            released += max(0.0, raw_w - eff_w)
        prelim.append(
            {
                "spec": spec,
                "status": "GREEN_ACTIVE" if d_st == "GREEN_HEALTHY" else "YELLOW_DOWNWEIGHTED",
                "decay_status": d_st,
                "weight": eff_w,
                "reason": reason,
            }
        )

    # Redistribute released yellow budget into green frameworks up to max_single_cap
    green_items = [p for p in prelim if p["decay_status"] == "GREEN_HEALTHY"]
    if released > 1e-6 and green_items:
        g_sum = sum(p["weight"] for p in green_items)
        if g_sum > 1e-9:
            for g in green_items:
                share = g["weight"] / g_sum
                g["weight"] = min(max_single_cap, g["weight"] + released * share)

    active_list: list[dict[str, Any]] = []
    assigned = 0.0
    for p in sorted(prelim, key=lambda x: x["weight"], reverse=True):
        spec = p["spec"]
        w = round(float(p["weight"]), 4)
        if w <= 0.0:
            continue
        assigned += w
        active_list.append(
            {
                "framework_id": spec.framework_id,
                "name": spec.name,
                "school": spec.school,
                "risk_archetype": classify_framework_archetype(
                    spec.framework_id,
                    school=spec.school,
                    explicit_archetype=(
                        spec.risk_archetype if spec.risk_archetype == "defensive_shield" else None
                    ),
                ),
                "status": p["status"],
                "decay_status": p["decay_status"],
                "suggested_weight": w,
                "activation_reason": p["reason"],
                "kill_switch_rule": spec.manual.kill_switch_rule,
            }
        )

    assigned = round(min(1.0, assigned), 4)
    cash_shield = round(max(0.0, 1.0 - assigned), 4)
    soil = {
        "as_of_date": as_of_date,
        "regime": canon_reg,
        "legacy_regime": regime_to_legacy_3state(canon_reg),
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
        profile=prof,
        decay_closed_loop_applied=True,
    )


def _schedule_to_asset_bar(schedule: MetaRegimeSchedule) -> dict[str, Any]:
    """Project a MetaRegimeSchedule into Web Cockpit 4-bucket asset bar percentages (sum == 100.0)."""
    eq_w = 0.0
    shield_fw_w = 0.0
    for item in schedule.active_frameworks:
        w = float(item.get("suggested_weight") or 0.0)
        arch = item.get("risk_archetype") or classify_framework_archetype(
            str(item.get("framework_id") or ""),
            school=str(item.get("school") or ""),
        )
        if arch == "defensive_shield":
            shield_fw_w += w
        else:
            eq_w += w
    buf_w = float(schedule.cash_and_shield_weight)
    bond_w = shield_fw_w * 0.65 + buf_w * 0.50
    gold_w = shield_fw_w * 0.35 + buf_w * 0.25
    eq_pct = round(eq_w * 100.0, 1)
    bond_pct = round(bond_w * 100.0, 1)
    gold_pct = round(gold_w * 100.0, 1)
    cash_pct = round(max(0.0, 100.0 - eq_pct - bond_pct - gold_pct), 1)
    return {
        "profile": "aggressive" if schedule.profile == "right_side_high_beta" else "balanced",
        "v3_profile_id": schedule.profile,
        "equity_pct": eq_pct,
        "bond_pct": bond_pct,
        "gold_pct": gold_pct,
        "cash_pct": cash_pct,
        "risk_multiplier": 1.0 if schedule.profile == "right_side_high_beta" else 0.7,
        "regime_headline": schedule.regime_headline,
        "cash_and_shield_weight": schedule.cash_and_shield_weight,
        "total_active_weight": schedule.total_active_weight,
        "active_frameworks": schedule.active_frameworks,
        "dormant_frameworks": schedule.dormant_frameworks,
    }


def _simulate_single_profile_backtest(
    *,
    profile: str,
    selected_ids: list[str],
    ret_df: pd.DataFrame,
    reg_a: pd.DataFrame,
    shield_weekly: pd.Series,
    horizon_days: int,
    oos_split_date: str,
    switch_cost_bps: float = 5.0,
) -> dict[str, Any]:
    """Run strictly causal historical Meta-Regime backtest for a single risk profile."""
    periods_per_year = max(242.0 / max(horizon_days, 1), 1.0)
    rf_period = 0.022 / periods_per_year
    sqrt_ppy = math.sqrt(periods_per_year)
    cost_rate = switch_cost_bps / 10000.0

    archetype_map = {
        fid: classify_framework_archetype(
            fid,
            school=FRAMEWORK_SPEC_BY_ID[fid].school if fid in FRAMEWORK_SPEC_BY_ID else "",
            explicit_archetype=(
                FRAMEWORK_SPEC_BY_ID[fid].risk_archetype
                if fid in FRAMEWORK_SPEC_BY_ID
                and FRAMEWORK_SPEC_BY_ID[fid].risk_archetype == "defensive_shield"
                else None
            ),
        )
        for fid in selected_ids
    }

    meta_dates: list[str] = []
    meta_rets: list[float] = []
    cash_flags: list[bool] = []
    prev_w_map: dict[str, float] = {}

    for idx, dt in enumerate(ret_df.index):
        dt_str = str(dt)
        r_row = reg_a.loc[dt] if dt in reg_a.index else None
        reg = (
            str(r_row["regime_label"])
            if r_row is not None and pd.notna(r_row.get("regime_label"))
            else "range_chop"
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

        # Strictly causal trailing Sharpe & trailing Decay state over [idx - 53, idx - 1) (1-week embargo!)
        trailing_sharpes: dict[str, float] = {}
        trailing_arrays: dict[str, np.ndarray] = {}
        end_hist = max(0, idx - 1)
        start_hist = max(0, end_hist - 52)
        if end_hist - start_hist >= 12:
            hist_slice = ret_df.iloc[start_hist:end_hist]
            for fid in selected_ids:
                if fid in hist_slice.columns:
                    vals = hist_slice[fid].dropna().to_numpy(dtype=np.float64)
                    trailing_arrays[fid] = vals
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

        causal_decay = evaluate_causal_rolling_decay_states(
            trailing_arrays,
            archetype_by_fid=archetype_map,
            periods_per_year=periods_per_year,
            min_periods=20,
        )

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
            decay_states=causal_decay,
            profile=profile,
        )

        cur_w_map = {
            item["framework_id"]: float(item["suggested_weight"])
            for item in sched.active_frameworks
        }
        cur_w_map["__SHIELD__"] = float(sched.cash_and_shield_weight)
        all_keys = set(prev_w_map) | set(cur_w_map)
        to_one_way = 0.5 * sum(
            abs(cur_w_map.get(k, 0.0) - prev_w_map.get(k, 0.0)) for k in all_keys
        )
        prev_w_map = cur_w_map

        day_vals = ret_df.loc[dt].dropna()
        shield_r = (
            float(shield_weekly.loc[dt])
            if (dt in shield_weekly.index and pd.notna(shield_weekly.loc[dt]))
            else rf_period
        )
        port_r = sched.cash_and_shield_weight * shield_r
        for item in sched.active_frameworks:
            fid = item["framework_id"]
            if fid in day_vals.index:
                port_r += float(item["suggested_weight"]) * float(day_vals[fid])
            else:
                port_r += float(item["suggested_weight"]) * shield_r
        port_r -= 2.0 * to_one_way * cost_rate

        meta_dates.append(dt_str)
        meta_rets.append(port_r)
        cash_flags.append(is_defensive_regime(reg, bub) or sched.cash_and_shield_weight >= 0.50)

    full_perf = _period_nav_from_returns(meta_dates, meta_rets, horizon_days)
    oos_idx = [i for i, d in enumerate(meta_dates) if d >= oos_split_date]
    oos_perf = (
        _period_nav_from_returns(
            [meta_dates[i] for i in oos_idx], [meta_rets[i] for i in oos_idx], horizon_days
        )
        if len(oos_idx) >= 4
        else {}
    )
    oos_perf.pop("nav_curve", None)
    nav_curve = full_perf.pop("nav_curve", [])
    return {
        "profile": profile,
        "dates": meta_dates,
        "returns": meta_rets,
        "cash_flags": cash_flags,
        "full_performance": full_perf,
        "oos_performance": oos_perf,
        "nav_curve": nav_curve,
        "defensive_cash_ratio_pct": (
            round(float(np.mean(cash_flags) * 100.0), 1) if cash_flags else 0.0
        ),
        "cash_shading_windows": _extract_cash_windows(meta_dates, cash_flags),
    }


def simulate_meta_regime_portfolio(
    mining_result: dict[str, Any],
    *,
    db_path: Path = DB_PATH,
    horizon_days: int = 5,
    oos_split_date: str = "2022-01-01",
    publish_signal: bool = False,
    export_parquet: bool = False,
    primary_profile: str = "right_side_high_beta",
) -> dict[str, Any]:
    """Backtest dual-profile Decay-aware Meta-Regime Dynamic Scheduler & persist latest dual signal.

    Strictly causal PIT discipline:
    - Never feeds full-sample/future OOS Sharpe or full-sample Decay status into historical dates;
      computes rolling trailing Sharpe and rolling Decay status strictly prior to `dt` with a 1-week embargo.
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
        try:
            idx_df = pd.read_sql_query(
                "SELECT symbol, kind, trade_date, close FROM index_daily_bars WHERE symbol IN ('000300.SH','510300.SH','511010.SH','511260.SH','518880.SH') ORDER BY trade_date ASC",
                conn,
            )
        except sqlite3.Error:
            idx_df = pd.DataFrame(columns=["symbol", "kind", "trade_date", "close"])
        try:
            bond_df = pd.read_sql_query(
                "SELECT symbol, bond_type, trade_date, close, ytm FROM bond_daily_raw ORDER BY trade_date ASC",
                conn,
            )
        except sqlite3.Error:
            bond_df = pd.DataFrame(columns=["symbol", "bond_type", "trade_date", "close", "ytm"])

    # Real bond+gold shield weekly returns for cash_and_shield_weight parking
    etf_px = (
        idx_df[idx_df["kind"] == "etf"]
        .pivot_table(index="trade_date", columns="symbol", values="close", aggfunc="last")
        .sort_index()
        if not idx_df.empty
        else pd.DataFrame()
    )
    bond_etf_rows = (
        bond_df[bond_df["symbol"].isin(["511010.SH", "511260.SH", "511090.SH", "518880.SH"])]
        if not bond_df.empty
        else pd.DataFrame()
    )
    bond_px = (
        bond_etf_rows.pivot_table(
            index="trade_date", columns="symbol", values="close", aggfunc="last"
        ).sort_index()
        if not bond_etf_rows.empty
        else pd.DataFrame()
    )
    y10_rows = bond_df[bond_df["symbol"] == "CN_BOND_10Y"] if not bond_df.empty else pd.DataFrame()
    yield_10y = (
        y10_rows.drop_duplicates("trade_date", keep="last")
        .set_index("trade_date")["ytm"]
        .fillna(
            y10_rows.drop_duplicates("trade_date", keep="last").set_index("trade_date")["close"]
        )
        .sort_index()
        if not y10_rows.empty
        else pd.Series(dtype=float)
    )
    shield_daily = _build_bond_gold_shield_series(
        etf_px, bond_px, yield_10y, horizon_days=horizon_days
    )
    if shield_daily:
        sh_s = pd.Series(shield_daily, dtype=np.float64)
        sh_s.index = pd.to_datetime(sh_s.index)
        shield_weekly = sh_s.resample("W-FRI").last().reindex(ret_dt_index, method="ffill")
        shield_weekly.index = shield_weekly.index.strftime("%Y-%m-%d")
    else:
        shield_weekly = pd.Series(dtype=np.float64)

    # HS300 buy-and-hold weekly benchmark over exact same dates
    hs_rows = idx_df[idx_df["symbol"] == "000300.SH"] if not idx_df.empty else pd.DataFrame()
    if hs_rows.empty and not idx_df.empty:
        hs_rows = idx_df[idx_df["symbol"] == "510300.SH"]
    hs300_full_perf: dict[str, Any] = {}
    hs300_oos_perf: dict[str, Any] = {}
    if not hs_rows.empty:
        hs_px = (
            hs_rows.drop_duplicates("trade_date", keep="last")
            .set_index("trade_date")["close"]
            .sort_index()
        )
        hs_px.index = pd.to_datetime(hs_px.index)
        hs_w = hs_px.resample("W-FRI").last().ffill().pct_change().reindex(ret_dt_index).fillna(0.0)
        hs_dates = ret_df.index.tolist()
        hs_rets = hs_w.to_numpy(dtype=np.float64).tolist()
        hs300_full_perf = _period_nav_from_returns(hs_dates, hs_rets, horizon_days)
        hs300_full_perf.pop("nav_curve", None)
        oos_i = [i for i, d in enumerate(hs_dates) if d >= oos_split_date]
        if len(oos_i) >= 4:
            hs300_oos_perf = _period_nav_from_returns(
                [hs_dates[i] for i in oos_i], [hs_rets[i] for i in oos_i], horizon_days
            )
            hs300_oos_perf.pop("nav_curve", None)

    if not reg_df.empty:
        reg_df["trade_date"] = pd.to_datetime(reg_df["trade_date"])
        reg_df = reg_df.set_index("trade_date").sort_index()
        reg_weekly = reg_df.resample("W-FRI").last().ffill().shift(1)
        reg_a = reg_weekly.reindex(ret_dt_index, method="ffill")
        reg_a.index = reg_a.index.strftime("%Y-%m-%d")
        latest_reg_row = reg_df.iloc[-1]
        latest_reg_date = reg_df.index[-1].strftime("%Y-%m-%d")
    else:
        reg_a = pd.DataFrame(index=ret_df.index)
        latest_reg_row = None
        latest_reg_date = str(ret_df.index[-1])

    # Run BOTH profiles strictly causally
    agg_bt = _simulate_single_profile_backtest(
        profile="right_side_high_beta",
        selected_ids=selected_ids,
        ret_df=ret_df,
        reg_a=reg_a,
        shield_weekly=shield_weekly,
        horizon_days=horizon_days,
        oos_split_date=oos_split_date,
    )
    bal_bt = _simulate_single_profile_backtest(
        profile="steady_balanced",
        selected_ids=selected_ids,
        ret_df=ret_df,
        reg_a=reg_a,
        shield_weekly=shield_weekly,
        horizon_days=horizon_days,
        oos_split_date=oos_split_date,
    )

    equal_ai_rets = [
        float(ret_df.loc[dt].dropna().mean()) if len(ret_df.loc[dt].dropna()) else 0.0
        for dt in ret_df.index
    ]
    eq_perf = _period_nav_from_returns(ret_df.index.tolist(), equal_ai_rets, horizon_days)
    eq_curve = eq_perf.pop("nav_curve", [])
    eq_map = {pt["date"]: pt for pt in eq_curve}
    bal_map = {pt["date"]: pt for pt in bal_bt["nav_curve"]}
    primary_bt = (
        agg_bt if normalize_profile_name(primary_profile) == "right_side_high_beta" else bal_bt
    )
    flag_map = dict(zip(primary_bt["dates"], primary_bt["cash_flags"]))

    nav_sample = [
        {
            "date": pt["date"],
            "nav_meta_scheduler": pt["nav"],
            "nav_right_side_high_beta": pt["nav"],
            "nav_steady_balanced": bal_map.get(pt["date"], {}).get("nav", pt["nav"]),
            "nav_equal_weight": eq_map.get(pt["date"], {}).get("nav", pt["nav"]),
            "dd_meta_pct": pt["dd_pct"],
            "dd_steady_balanced_pct": bal_map.get(pt["date"], {}).get("dd_pct", 0.0),
            "defensive_cash_mode": bool(flag_map.get(pt["date"], False)),
        }
        for pt in agg_bt["nav_curve"]
    ]

    # Live latest schedules for BOTH profiles using real Decay Monitor closed-loop state
    periods_per_year = max(242.0 / max(horizon_days, 1), 1.0)
    sqrt_ppy = math.sqrt(periods_per_year)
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

    decay_report = (
        evaluate_strategy_decay(db_path=db_path) if db_path.is_file() else {"frameworks": []}
    )
    live_decay_map = {str(f["framework_id"]): f for f in (decay_report.get("frameworks") or [])}

    latest_agg_sched: MetaRegimeSchedule | None = None
    latest_bal_sched: MetaRegimeSchedule | None = None
    if latest_reg_row is not None:
        reg_kwargs = {
            "as_of_date": latest_reg_date,
            "regime": (
                str(latest_reg_row["regime_label"])
                if pd.notna(latest_reg_row.get("regime_label"))
                else "range_chop"
            ),
            "trend_score": (
                float(latest_reg_row["trend_score"])
                if pd.notna(latest_reg_row.get("trend_score"))
                else None
            ),
            "fan_rotation_speed": (
                float(latest_reg_row["fan_rotation_speed"])
                if pd.notna(latest_reg_row.get("fan_rotation_speed"))
                else 50.0
            ),
            "bubble_temp_score": (
                float(latest_reg_row["bubble_temp_score"])
                if pd.notna(latest_reg_row.get("bubble_temp_score"))
                else 50.0
            ),
            "breadth_up_ratio": (
                float(latest_reg_row["breadth_up_ratio"])
                if pd.notna(latest_reg_row.get("breadth_up_ratio"))
                else 0.45
            ),
            "growth_vs_value_20d": (
                float(latest_reg_row["growth_vs_value_20d"])
                if pd.notna(latest_reg_row.get("growth_vs_value_20d"))
                else 0.0
            ),
            "erp_spread": (
                float(latest_reg_row["erp_spread"])
                if pd.notna(latest_reg_row.get("erp_spread"))
                else None
            ),
            "sentiment_phase": (
                str(latest_reg_row["sentiment_phase"])
                if pd.notna(latest_reg_row.get("sentiment_phase"))
                else "unknown"
            ),
            "selected_framework_ids": selected_ids,
            "framework_sharpes": latest_trailing_sharpes,
            "decay_states": live_decay_map,
        }
        latest_agg_sched = diagnose_meta_regime_schedule(
            **reg_kwargs, profile="right_side_high_beta"
        )
        latest_bal_sched = diagnose_meta_regime_schedule(**reg_kwargs, profile="steady_balanced")

    latest_schedule = (
        latest_agg_sched
        if normalize_profile_name(primary_profile) == "right_side_high_beta"
        else latest_bal_sched
    )
    consistency = (
        verify_decay_meta_consistency(latest_schedule.to_dict(), decay_report)
        if latest_schedule is not None
        else {"verified": True, "contradiction_count": 0, "contradictions": []}
    )

    signal_receipt = None
    if (
        publish_signal
        and latest_schedule is not None
        and latest_agg_sched is not None
        and latest_bal_sched is not None
    ):
        root = db_path.parent.parent
        agg_bar = _schedule_to_asset_bar(latest_agg_sched)
        bal_bar = _schedule_to_asset_bar(latest_bal_sched)
        payload = latest_schedule.to_dict()
        payload["profiles"] = {
            "aggressive": agg_bar,
            "balanced": bal_bar,
            "right_side_high_beta": agg_bar,
            "steady_balanced": bal_bar,
        }
        payload["decay_meta_consistency"] = consistency
        eq_w = round(agg_bar["equity_pct"] / 100.0, 4)
        bond_w = round(agg_bar["bond_pct"] / 100.0, 4)
        gold_w = round(agg_bar["gold_pct"] / 100.0, 4)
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
                            json.dumps(payload, ensure_ascii=False),
                            "v3_dual_profile_meta_scheduler",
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
        "meta_performance": primary_bt["full_performance"],
        "oos_meta_performance": primary_bt["oos_performance"],
        "equal_weight_benchmark": eq_perf,
        "hs300_benchmark": hs300_full_perf,
        "oos_hs300_benchmark": hs300_oos_perf,
        "profiles": {
            "right_side_high_beta": {
                "full_performance": agg_bt["full_performance"],
                "oos_performance": agg_bt["oos_performance"],
                "defensive_cash_ratio_pct": agg_bt["defensive_cash_ratio_pct"],
                "cash_shading_windows": agg_bt["cash_shading_windows"],
                "latest_schedule": latest_agg_sched.to_dict() if latest_agg_sched else None,
            },
            "steady_balanced": {
                "full_performance": bal_bt["full_performance"],
                "oos_performance": bal_bt["oos_performance"],
                "defensive_cash_ratio_pct": bal_bt["defensive_cash_ratio_pct"],
                "cash_shading_windows": bal_bt["cash_shading_windows"],
                "latest_schedule": latest_bal_sched.to_dict() if latest_bal_sched else None,
            },
        },
        "defensive_cash_ratio_pct": primary_bt["defensive_cash_ratio_pct"],
        "cash_shading_windows": primary_bt["cash_shading_windows"],
        "latest_schedule": latest_schedule.to_dict() if latest_schedule else None,
        "decay_meta_consistency": consistency,
        "nav_series_sample": nav_sample,
        "signal_receipt": signal_receipt,
    }
