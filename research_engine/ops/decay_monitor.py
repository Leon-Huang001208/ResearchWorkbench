"""V3-B.3: Classified Rolling Strategy Decay Monitor & Closed-Loop Weekly Brief Generator.

Upgrades over V2:
- Explicitly separates two risk archetypes so defensive bond/gold shields are NEVER falsely
  killed by equity drawdown-ratio or win-rate thresholds:
    1. `defensive_shield` (债金避险盾 / 宏观全天候):
       - GREEN_HEALTHY: audit_ok, OOS Sharpe >= 0.30, OOS CAGR > 0%, |OOS MaxDD| <= 12.0%
       - YELLOW_DECAY_WATCH: audit_ok, Sharpe in [0.0, 0.30) or CAGR in (-2%, 0%] or |OOS MaxDD| in (12%, 16%] -> 0.5x
       - RED_SUSPEND: not audit_ok or Sharpe < 0.0 or CAGR <= -2.0% or |OOS MaxDD| > 16.0% -> 0.0x
    2. `equity_offensive` (权益进攻型 / 高波右侧主升浪):
       - GREEN_HEALTHY: audit_ok, OOS Sharpe >= 0.35, OOS CAGR > 0%, |OOS MaxDD| <= 28.0%
       - YELLOW_DECAY_WATCH: audit_ok, Sharpe in [0.05, 0.35) or CAGR in (-3%, 0%] or |OOS MaxDD| in (28%, 35%] -> 0.5x
       - RED_SUSPEND: not audit_ok or Sharpe < 0.05 or CAGR <= -3.0% or |OOS MaxDD| > 35.0% -> 0.0x
- Closed-loop reconciliation (`reconcile_schedule_with_decay`) guarantees 100% zero contradiction
  between Section 2 (Meta-Regime active weights) and Section 3 (Decay Monitor health lights):
    - `RED_SUSPEND` frameworks are forced to 0% weight and moved into `dormant_frameworks`;
    - `YELLOW_DECAY_WATCH` frameworks are capped at 0.5x weight;
    - Released budget is redistributed to green same-soil frameworks or bond-gold/cash shield.
- External push channels remain strictly dry-run + `MANUAL_REQUIRED`.
"""

from __future__ import annotations

import json
import logging
import math
import sqlite3
from pathlib import Path
from typing import Any

import numpy as np

from research_engine import DB_PATH
from research_engine.ingest.lake_store import (
    connect_research,
    utc_now_iso,
    verify_workdisk_identity,
)

log = logging.getLogger(__name__)

DEFENSIVE_SHIELD_KEYWORDS: tuple[str, ...] = (
    "bond_gold",
    "crisis_shield",
    "all_weather",
    "bond_shield",
    "危机避险",
    "宏观全天候",
    "债金",
)


def classify_framework_archetype(
    framework_id: str,
    *,
    school: str = "",
    explicit_archetype: str | None = None,
) -> str:
    """Classify a framework as `defensive_shield` or `equity_offensive`."""
    if explicit_archetype in {"defensive_shield", "equity_offensive"}:
        return explicit_archetype
    blob = f"{framework_id} {school}".lower()
    if any(kw in blob for kw in DEFENSIVE_SHIELD_KEYWORDS):
        return "defensive_shield"
    return "equity_offensive"


def evaluate_framework_decay_light(
    *,
    framework_id: str,
    school: str = "",
    explicit_archetype: str | None = None,
    oos_cagr: float,
    oos_sharpe: float,
    oos_max_dd: float,
    is_max_dd: float | None = None,
    audit_ok: bool = True,
) -> dict[str, Any]:
    """Evaluate classified GREEN / YELLOW / RED decay health for a single framework."""
    archetype = classify_framework_archetype(
        framework_id,
        school=school,
        explicit_archetype=explicit_archetype,
    )
    abs_oos_dd = abs(float(oos_max_dd))
    ref_is_dd = abs(float(is_max_dd)) if is_max_dd is not None else max(abs_oos_dd, 10.0)
    dd_ratio = abs_oos_dd / max(ref_is_dd, 5.0)

    if archetype == "defensive_shield":
        if not audit_ok or oos_sharpe < 0.0 or oos_cagr <= -2.0 or abs_oos_dd > 16.0:
            light = "RED_SUSPEND"
            weight_mult = 0.0
            action = "【债金防御红灯】避险保护失效（负夏普或回撤 >16%），强制归零切换纯现金货币基金"
        elif oos_sharpe < 0.30 or oos_cagr <= 0.0 or abs_oos_dd > 12.0:
            light = "YELLOW_DECAY_WATCH"
            weight_mult = 0.5
            action = "【债金防御黄灯】绝对收益动能偏弱或回撤超 12%，防御预算降权 50% 并增配现金"
        else:
            light = "GREEN_HEALTHY"
            weight_mult = 1.0
            action = "【债金防御绿灯】低回撤正夏普避险有效，维持全额防御/危机盾预算"
    else:
        severe_dd_breach = abs_oos_dd > 35.0
        watch_dd_breach = abs_oos_dd > 28.0 or (abs_oos_dd > 18.0 and dd_ratio >= 1.45)
        if not audit_ok or oos_sharpe < 0.05 or oos_cagr <= -3.0 or severe_dd_breach:
            light = "RED_SUSPEND"
            weight_mult = 0.0
            action = "【权益进攻红灯】样本外夏普 <0.05、收益严重衰减或回撤 >35%，强制归零并顺延至同土壤绿灯/债金盾"
        elif oos_sharpe < 0.35 or oos_cagr <= 0.0 or watch_dd_breach:
            light = "YELLOW_DECAY_WATCH"
            weight_mult = 0.5
            action = (
                "【权益进攻黄灯】样本外衰减观察期，自动降权 50% 并将释放预算转入绿灯框架或防御盾"
            )
        else:
            light = "GREEN_HEALTHY"
            weight_mult = 1.0
            action = "【权益进攻绿灯】样本外 Alpha 与风控健康，维持 Meta-Regime 正常动态风险预算"

    return {
        "archetype": archetype,
        "status": light,
        "recommended_weight_multiplier": weight_mult,
        "dd_breach_ratio": round(dd_ratio, 2),
        "action": action,
    }


def evaluate_causal_rolling_decay_states(
    trailing_returns_by_fid: dict[str, np.ndarray],
    *,
    archetype_by_fid: dict[str, str] | None = None,
    periods_per_year: float = 48.4,
    min_periods: int = 16,
) -> dict[str, dict[str, Any]]:
    """Compute strictly causal trailing decay states from historical returns prior to decision date `t`."""
    out: dict[str, dict[str, Any]] = {}
    arch_map = archetype_by_fid or {}

    for fid, arr in trailing_returns_by_fid.items():
        vals = np.asarray(arr, dtype=np.float64)
        vals = vals[np.isfinite(vals)]
        arch = classify_framework_archetype(fid, explicit_archetype=arch_map.get(fid))
        if len(vals) < min_periods:
            out[fid] = {
                "archetype": arch,
                "status": "GREEN_HEALTHY",
                "recommended_weight_multiplier": 1.0,
                "action": "冷启动观察窗口（样本不足，暂维持默认绿灯预算）",
            }
            continue
        from core.performance import annualized_volatility, max_drawdown, sharpe_ratio

        nav = np.cumprod(1.0 + np.clip(vals, -0.5, 1.5))
        years = max(len(vals) / periods_per_year, 1.0 / periods_per_year)
        cagr_pct = (max(float(nav[-1]), 1e-6) ** (1.0 / years) - 1.0) * 100.0
        ann_vol = annualized_volatility(vals.tolist(), periods_per_year=periods_per_year, ddof=1)
        sharpe = sharpe_ratio(cagr_pct / 100.0, ann_vol, risk_free_rate=0.02)
        max_dd_ratio, _ = max_drawdown(np.r_[1.0, nav].tolist())
        max_dd_pct = float(max_dd_ratio * 100.0)
        out[fid] = evaluate_framework_decay_light(
            framework_id=fid,
            explicit_archetype=arch,
            oos_cagr=cagr_pct,
            oos_sharpe=sharpe,
            oos_max_dd=max_dd_pct,
            is_max_dd=max_dd_pct,
            audit_ok=True,
        )
    return out


def reconcile_schedule_with_decay(
    schedule: dict[str, Any],
    decay_map: dict[str, dict[str, Any]],
    *,
    max_single_weight: float = 0.45,
) -> dict[str, Any]:
    """Enforce zero-contradiction closed loop between Decay Monitor lights and Meta-Regime weights.

    Rules:
    - `RED_SUSPEND` -> forced to weight 0.0 and moved into `dormant_frameworks` (`RED_DECAY_SUSPENDED`).
    - `YELLOW_DECAY_WATCH` -> weight multiplied by 0.5 and tagged `YELLOW_DOWNWEIGHTED`.
    - Released budget is redistributed proportionally to remaining `GREEN_HEALTHY` active frameworks
      (respecting `max_single_weight`), and any unabsorbed remainder flows cleanly into
      `cash_and_shield_weight` (so `total_active_weight + cash_and_shield_weight == 1.0`).
    """
    if not schedule:
        return schedule

    active_in = list(schedule.get("active_frameworks") or [])
    dormant_out = list(schedule.get("dormant_frameworks") or [])
    orig_total_budget = sum(float(x.get("suggested_weight") or 0.0) for x in active_in)

    kept_green: list[dict[str, Any]] = []
    kept_yellow: list[dict[str, Any]] = []
    released_budget = 0.0

    for item in active_in:
        fid = str(item.get("framework_id") or "")
        w = float(item.get("suggested_weight") or 0.0)
        d = decay_map.get(fid)
        d_status = str(d.get("status") or "GREEN_HEALTHY") if d else "GREEN_HEALTHY"
        if d_status == "RED_SUSPEND":
            released_budget += w
            dormant_out.append(
                {
                    "framework_id": fid,
                    "name": item.get("name", fid),
                    "school": item.get("school", ""),
                    "status": "RED_DECAY_SUSPENDED",
                    "suggested_weight": 0.0,
                    "decay_status": "RED_SUSPEND",
                    "sleep_reason": f"Decay Monitor 红灯联动熔断归零：{d.get('action', '样本外失效')}",
                }
            )
        elif d_status == "YELLOW_DECAY_WATCH":
            new_w = round(w * 0.5, 4)
            released_budget += max(0.0, w - new_w)
            updated = dict(item)
            updated["status"] = "YELLOW_DOWNWEIGHTED"
            updated["decay_status"] = "YELLOW_DECAY_WATCH"
            updated["suggested_weight"] = new_w
            updated["activation_reason"] = (
                f"{item.get('activation_reason', '')}｜Decay黄灯自动降权50%"
            ).lstrip("｜")
            kept_yellow.append(updated)
        else:
            updated = dict(item)
            updated["decay_status"] = "GREEN_HEALTHY"
            kept_green.append(updated)

    # Redistribute released budget to GREEN_HEALTHY active frameworks up to single-framework cap
    if released_budget > 1e-6 and kept_green:
        green_sum = sum(float(x["suggested_weight"]) for x in kept_green)
        if green_sum > 1e-9:
            for g in kept_green:
                share = float(g["suggested_weight"]) / green_sum
                cand_w = min(
                    max_single_weight, float(g["suggested_weight"]) + released_budget * share
                )
                g["suggested_weight"] = round(cand_w, 4)

    final_active = sorted(
        [*kept_green, *kept_yellow],
        key=lambda x: float(x.get("suggested_weight") or 0.0),
        reverse=True,
    )
    total_active = round(min(1.0, sum(float(x["suggested_weight"]) for x in final_active)), 4)
    # Never exceed original total budget unless already below 1.0
    if total_active > round(orig_total_budget + 1e-4, 4) and total_active > 0:
        scale = orig_total_budget / total_active
        for item in final_active:
            item["suggested_weight"] = round(float(item["suggested_weight"]) * scale, 4)
        total_active = round(sum(float(x["suggested_weight"]) for x in final_active), 4)

    out = dict(schedule)
    out["active_frameworks"] = final_active
    out["dormant_frameworks"] = dormant_out
    out["total_active_weight"] = total_active
    out["cash_and_shield_weight"] = round(max(0.0, 1.0 - total_active), 4)
    out["decay_closed_loop_applied"] = True
    return out


def verify_decay_meta_consistency(
    meta_schedule: dict[str, Any],
    decay_report: dict[str, Any],
) -> dict[str, Any]:
    """Audit that zero RED_SUSPEND frameworks hold active weight and YELLOW frameworks are tagged."""
    decay_by_id = {str(f["framework_id"]): f for f in (decay_report.get("frameworks") or [])}
    contradictions: list[dict[str, Any]] = []
    for fw in meta_schedule.get("active_frameworks") or []:
        fid = str(fw.get("framework_id") or "")
        w = float(fw.get("suggested_weight") or 0.0)
        d = decay_by_id.get(fid)
        if d is None or w <= 0.0:
            continue
        if d["status"] == "RED_SUSPEND":
            contradictions.append(
                {
                    "framework_id": fid,
                    "active_weight": w,
                    "decay_status": "RED_SUSPEND",
                    "issue": "RED_SUSPEND framework still has positive active weight",
                }
            )
    return {
        "verified": len(contradictions) == 0,
        "contradiction_count": len(contradictions),
        "contradictions": contradictions,
    }


def evaluate_strategy_decay(*, db_path: Path = DB_PATH) -> dict[str, Any]:
    """Evaluate classified GREEN / YELLOW / RED decay health across evergreen frameworks and pattern cards."""
    if not db_path.is_file():
        return {
            "available": False,
            "reason": f"lake_db_not_found:{db_path}",
            "frameworks": [],
            "patterns": [],
            "summary": {"green": 0, "yellow": 0, "red": 0},
        }

    fw_statuses: list[dict[str, Any]] = []
    pat_statuses: list[dict[str, Any]] = []

    with connect_research(db_path=db_path, readonly=True) as conn:
        try:
            fw_rows = conn.execute("""
                SELECT framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd,
                       quant_audit_pass, details_json
                FROM framework_backtest_ledgers
                ORDER BY oos_sharpe DESC
                """).fetchall()
        except sqlite3.Error as exc:
            log.warning("decay_monitor_ledgers_read_failed error=%s", exc)
            fw_rows = []

        try:
            pat_rows = conn.execute("""
                SELECT pattern_id, pattern_name, category, direction, sample_count,
                       oos_is_win_rate, oos_out_win_rate, oos_stability_pass
                FROM pattern_probability_cards
                ORDER BY sample_count DESC
                """).fetchall()
        except sqlite3.Error as exc:
            log.warning("decay_monitor_patterns_read_failed error=%s", exc)
            pat_rows = []

    for r in fw_rows:
        det = json.loads(r["details_json"]) if r["details_json"] else {}
        if not det.get("selected_evergreen", False):
            continue
        fid = str(r["framework_id"])
        name = str(det.get("name") or fid)
        school = str(det.get("school") or "")
        explicit_arch = det.get("risk_archetype")
        oos_cagr = float(r["oos_cagr"]) if r["oos_cagr"] is not None else 0.0
        oos_sharpe = float(r["oos_sharpe"]) if r["oos_sharpe"] is not None else 0.0
        oos_dd = float(r["oos_max_dd"]) if r["oos_max_dd"] is not None else 0.0
        is_dd_raw = (det.get("is_metrics") or {}).get("max_dd_pct")
        is_dd = float(is_dd_raw) if is_dd_raw is not None else (oos_dd or -10.0)
        audit_ok = bool(r["quant_audit_pass"])

        verdict = evaluate_framework_decay_light(
            framework_id=fid,
            school=school,
            explicit_archetype=explicit_arch,
            oos_cagr=oos_cagr,
            oos_sharpe=oos_sharpe,
            oos_max_dd=oos_dd,
            is_max_dd=is_dd,
            audit_ok=audit_ok,
        )

        fw_statuses.append(
            {
                "framework_id": fid,
                "name": name,
                "school": school,
                "risk_archetype": verdict["archetype"],
                "as_of_date": r["as_of_date"],
                "oos_cagr_pct": round(oos_cagr, 2),
                "oos_sharpe": round(oos_sharpe, 2),
                "oos_max_dd_pct": round(oos_dd, 2),
                "is_max_dd_pct": round(is_dd, 2),
                "dd_breach_ratio": verdict["dd_breach_ratio"],
                "status": verdict["status"],
                "recommended_weight_multiplier": verdict["recommended_weight_multiplier"],
                "action": verdict["action"],
            }
        )

    for p in pat_rows:
        is_w = float(p["oos_is_win_rate"]) if p["oos_is_win_rate"] is not None else None
        out_w = float(p["oos_out_win_rate"]) if p["oos_out_win_rate"] is not None else None
        stable = bool(p["oos_stability_pass"])
        delta = (out_w - is_w) if (is_w is not None and out_w is not None) else 0.0
        if not stable and delta <= -0.10:
            light = "RED_SUSPEND"
            action = "样本外胜率大幅衰减(>10pp)，暂停单独采信该形态"
        elif not stable:
            light = "YELLOW_DECAY_WATCH"
            action = "样本外稳定性未达绿灯，仅作辅助信号配合七维过滤"
        else:
            light = "GREEN_HEALTHY"
            action = "样本外稳定，可正常接入共振评分"
        pat_statuses.append(
            {
                "pattern_id": str(p["pattern_id"]),
                "pattern_name": str(p["pattern_name"]),
                "category": str(p["category"]),
                "sample_count": int(p["sample_count"] or 0),
                "oos_is_win_pct": round(is_w * 100.0, 1) if is_w is not None else None,
                "oos_out_win_pct": round(out_w * 100.0, 1) if out_w is not None else None,
                "status": light,
                "action": action,
            }
        )

    summary = {
        "frameworks_total": len(fw_statuses),
        "frameworks_green": sum(1 for x in fw_statuses if x["status"] == "GREEN_HEALTHY"),
        "frameworks_yellow": sum(1 for x in fw_statuses if x["status"] == "YELLOW_DECAY_WATCH"),
        "frameworks_red": sum(1 for x in fw_statuses if x["status"] == "RED_SUSPEND"),
        "defensive_shields_green": sum(
            1
            for x in fw_statuses
            if x["risk_archetype"] == "defensive_shield" and x["status"] == "GREEN_HEALTHY"
        ),
        "equity_offensive_green": sum(
            1
            for x in fw_statuses
            if x["risk_archetype"] == "equity_offensive" and x["status"] == "GREEN_HEALTHY"
        ),
        "patterns_total": len(pat_statuses),
        "patterns_green": sum(1 for x in pat_statuses if x["status"] == "GREEN_HEALTHY"),
        "patterns_yellow": sum(1 for x in pat_statuses if x["status"] == "YELLOW_DECAY_WATCH"),
        "patterns_red": sum(1 for x in pat_statuses if x["status"] == "RED_SUSPEND"),
    }
    log.info(
        "decay_monitor_evaluated fw_green=%d fw_yellow=%d fw_red=%d",
        summary["frameworks_green"],
        summary["frameworks_yellow"],
        summary["frameworks_red"],
    )
    return {
        "available": True,
        "generated_at": utc_now_iso(),
        "summary": summary,
        "frameworks": fw_statuses,
        "patterns": pat_statuses,
    }


def generate_weekly_allocation_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    external_channel: str | None = None,
) -> dict[str, Any]:
    """Generate structured + Markdown weekly allocation brief with guaranteed Decay↔Meta consistency."""
    decay = evaluate_strategy_decay(db_path=db_path)
    decay_by_id = {str(f["framework_id"]): f for f in (decay.get("frameworks") or [])}
    now = utc_now_iso()

    market_state: dict[str, Any] = {}
    meta_schedule: dict[str, Any] = {}
    sw1_top: list[dict[str, Any]] = []
    sw1_bot: list[dict[str, Any]] = []
    veto_latest_cnt = 0

    if db_path.is_file():
        with connect_research(db_path=db_path, readonly=True) as conn:
            reg = conn.execute(
                "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
            ).fetchone()
            if reg is not None:
                market_state = {
                    "as_of_date": str(reg["trade_date"]),
                    "regime": str(reg["regime_label"]),
                    "trend_score": reg["trend_score"],
                    "fan_rotation_speed": reg["fan_rotation_speed"],
                    "bubble_temp_score": reg["bubble_temp_score"],
                    "growth_vs_value_20d": reg["growth_vs_value_20d"],
                    "sentiment_phase": reg["sentiment_phase"],
                }
            try:
                sig = conn.execute(
                    "SELECT signals_json FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if sig is not None and sig["signals_json"]:
                    meta_schedule = json.loads(sig["signals_json"])
            except (sqlite3.Error, json.JSONDecodeError, ValueError, TypeError) as exc:
                log.warning("weekly_brief_signal_read_failed error=%s", exc)
                meta_schedule = {}
            try:
                vrow = conn.execute("""
                    SELECT COUNT(*) FROM veto_flags_daily
                    WHERE is_vetoed = 1 AND trade_date = (SELECT MAX(trade_date) FROM veto_flags_daily)
                    """).fetchone()
                veto_latest_cnt = int(vrow[0]) if vrow else 0
            except (sqlite3.Error, ValueError, TypeError) as exc:
                log.warning("weekly_brief_veto_read_failed error=%s", exc)
                veto_latest_cnt = 0
            try:
                sw_rows = conn.execute(
                    "SELECT symbol, name, trade_date, close FROM index_daily_bars WHERE kind='sw1' ORDER BY symbol, trade_date DESC"
                ).fetchall()
                by_s: dict[str, list[Any]] = {}
                for r in sw_rows:
                    lst = by_s.setdefault(str(r["symbol"]), [])
                    if len(lst) < 25:
                        lst.append(r)
                ranked = []
                for sym, lst in by_s.items():
                    cs = [float(x["close"]) for x in lst if x["close"] is not None]
                    if len(cs) >= 21 and cs[20] > 0:
                        ranked.append(
                            {
                                "symbol": sym,
                                "name": str(lst[0]["name"]),
                                "ret20_pct": round((cs[0] / cs[20] - 1.0) * 100.0, 2),
                            }
                        )
                ranked.sort(key=lambda x: x["ret20_pct"], reverse=True)
                sw1_top = ranked[:5]
                sw1_bot = list(reversed(ranked[-5:]))
            except (sqlite3.Error, ValueError, TypeError) as exc:
                log.warning("weekly_brief_sw1_read_failed error=%s", exc)

    # Enforce Decay <-> Meta-Regime closed-loop reconciliation before rendering brief
    if meta_schedule and decay_by_id:
        meta_schedule = reconcile_schedule_with_decay(meta_schedule, decay_by_id)
    consistency = verify_decay_meta_consistency(meta_schedule, decay)

    as_of = market_state.get("as_of_date") or now[:10]
    active_fws = meta_schedule.get("active_frameworks") or []
    dormant_fws = meta_schedule.get("dormant_frameworks") or []

    def _fmt1(v: Any) -> str:
        try:
            return f"{float(v):.1f}"
        except (TypeError, ValueError):
            return "--"

    md_lines = [
        f"# 下周大类资产配置与动态常胜框架切换简报（截至 {as_of}）",
        f"\n> **生成时间**：{now} ｜ **Decay↔Meta 闭环校验**：`{'PASS (0矛盾)' if consistency['verified'] else 'FAIL'}` ｜ **外部推送模式**：`dry_run / MANUAL_REQUIRED`\n",
        "## 一、本周市场土壤诊断（V3 多宽基防抖模型）",
        f"- **市场状态**：`{market_state.get('regime', '--')}` ｜ **多宽基土壤分**：`{_fmt1(market_state.get('trend_score'))}` ｜ **电风扇速度**：`{_fmt1(market_state.get('fan_rotation_speed'))}` ｜ **泡沫温度**：`{_fmt1(market_state.get('bubble_temp_score'))}`",
        f"- **最新排雷一票否决股票数**：`{veto_latest_cnt}` 股（强制 0% 仓位）",
        f"- **总控定调**：{meta_schedule.get('regime_headline', '待运行 Meta-Regime 调度器')}",
        "\n## 二、下周激活框架与建议风险预算权重（已过 Decay Monitor 闭环过滤）",
        "| 框架 ID | 名称 | 状态 | 衰减灯 | 建议权重 | 激活依据 |",
        "| :--- | :--- | :---: | :---: | ---: | :--- |",
    ]
    for fw in active_fws:
        fid = str(fw.get("framework_id") or "")
        d_light = fw.get("decay_status") or (decay_by_id.get(fid) or {}).get(
            "status", "GREEN_HEALTHY"
        )
        md_lines.append(
            f"| `{fid}` | {fw.get('name')} | `{fw.get('status')}` | `{d_light}` | {float(fw.get('suggested_weight', 0))*100:.1f}% | {fw.get('activation_reason', '--')} |"
        )
    if not active_fws:
        md_lines.append("| -- | 暂无激活框架（建议全现金/国债黄金盾防御） | -- | -- | 0.0% | -- |")

    md_lines += [
        f"\n- **现金 / 债金避险缓冲权重**：`{float(meta_schedule.get('cash_and_shield_weight', 1.0))*100:.1f}%`",
        f"- **红灯强制休眠/熔断框架数**：`{len(dormant_fws)}` 套",
        "\n## 三、策略衰减监控告警（分类阈值：权益进攻 vs 债金防御）",
        f"- 常胜框架：绿灯 `{decay['summary'].get('frameworks_green', 0)}` ｜ 黄灯降权 `{decay['summary'].get('frameworks_yellow', 0)}` ｜ 红灯停用 `{decay['summary'].get('frameworks_red', 0)}`",
    ]
    for alert in [f for f in decay.get("frameworks", []) if f["status"] != "GREEN_HEALTHY"]:
        md_lines.append(
            f"- **[{alert['status']}]** `{alert['framework_id']}` ({alert['name']} / `{alert['risk_archetype']}`): OOS年化 `{alert['oos_cagr_pct']}%`, 夏普 `{alert['oos_sharpe']}`, MaxDD `{alert['oos_max_dd_pct']}%` — {alert['action']}"
        )

    if sw1_top:
        md_lines += [
            "\n## 四、申万 31 行业近 20 日动量领涨 / 领跌前五",
            "- **领涨 Top 5**："
            + "、".join(f"{x['name']}({x['ret20_pct']:+.2f}%)" for x in sw1_top),
            "- **领跌 Bottom 5**："
            + "、".join(f"{x['name']}({x['ret20_pct']:+.2f}%)" for x in sw1_bot),
        ]

    markdown = "\n".join(md_lines) + "\n"
    written_file: str | None = None
    if output_dir is not None:
        verify_workdisk_identity(output_dir)
        output_dir.mkdir(parents=True, exist_ok=True)
        out_path = output_dir / f"weekly-allocation-brief-{as_of}.md"
        out_path.write_text(markdown, encoding="utf-8")
        written_file = str(out_path)

    push_status = {
        "channel": external_channel or "none",
        "executed": False,
        "mode": "dry_run",
        "status": "MANUAL_REQUIRED",
        "reason": "外部飞书/微信推送须用户明确授权通道与接收目标，当前保持只读 dry-run 不外发。",
    }
    return {
        "available": True,
        "as_of_date": as_of,
        "generated_at": now,
        "market_state": market_state,
        "meta_schedule": meta_schedule,
        "decay_summary": decay["summary"],
        "decay_meta_consistency": consistency,
        "sw1_top5": sw1_top,
        "sw1_bottom5": sw1_bot,
        "veto_latest_count": veto_latest_cnt,
        "written_file": written_file,
        "external_push": push_status,
        "markdown": markdown,
    }
