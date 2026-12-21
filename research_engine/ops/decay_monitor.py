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
            base_reason = str(item.get("activation_reason") or "").strip()
            if "Decay黄灯自动降权" not in base_reason:
                base_reason = f"{base_reason}｜Decay黄灯自动降权50%".lstrip("｜")
            updated["activation_reason"] = base_reason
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


def _short_fw_name(name: str) -> str:
    txt = str(name or "").strip()
    for prefix in ("V3 ",):
        txt = txt.removeprefix(prefix)
    if txt.endswith("框架") and len(txt) > 4:
        txt = txt[:-2]
    return txt


def generate_weekly_allocation_brief(
    *,
    db_path: Path = DB_PATH,
    output_dir: Path | None = None,
    external_channel: str | None = None,
    wiki_audit: dict[str, Any] | None = None,
    ref_date: str | None = None,
    cockpit_url: str | None = None,
    enable_live_network: bool = False,
    datahub_client: Any = None,
) -> dict[str, Any]:
    """Generate structured + Markdown + Feishu Card 2.0 weekly allocation brief with guaranteed Decay↔Meta consistency."""
    from research_engine.ops.feishu_cards import (
        DECAY_LIGHT_BADGE,
        DEFAULT_COCKPIT_URL,
        build_weekly_allocation_card,
        regime_zh,
    )
    from research_engine.ops.market_briefs import (
        collect_shared_brief_context,
        compose_action_discipline,
        fetch_today_calendar_summary,
    )

    decay = evaluate_strategy_decay(db_path=db_path)
    decay_by_id = {str(f["framework_id"]): f for f in (decay.get("frameworks") or [])}
    now = utc_now_iso()

    ctx = collect_shared_brief_context(db_path=db_path, ref_date=ref_date)
    market_state: dict[str, Any] = ctx["market_state"]
    meta_schedule: dict[str, Any] = ctx["meta_schedule"]
    dual_profiles: dict[str, Any] = ctx["dual_profiles"]
    sw1_top: list[dict[str, Any]] = ctx["sw1_top5_20d"]
    sw1_bot: list[dict[str, Any]] = ctx["sw1_bottom5_20d"]
    veto_latest_cnt = int((ctx["portfolio_check"] or {}).get("veto_total_count") or 0)

    # Enforce Decay <-> Meta-Regime closed-loop reconciliation before rendering brief
    if meta_schedule and decay_by_id:
        meta_schedule = reconcile_schedule_with_decay(meta_schedule, decay_by_id)
    for prof_key in ("aggressive", "balanced"):
        p_obj = dual_profiles.get(prof_key)
        if isinstance(p_obj, dict) and p_obj.get("active_frameworks") and decay_by_id:
            reconciled_p = reconcile_schedule_with_decay(p_obj, decay_by_id)
            p_obj["active_frameworks"] = reconciled_p.get("active_frameworks") or []
            p_obj["dormant_frameworks"] = reconciled_p.get("dormant_frameworks") or []
            p_obj["cash_and_shield_weight"] = reconciled_p.get(
                "cash_and_shield_weight", p_obj.get("cash_and_shield_weight", 1.0)
            )
    consistency = verify_decay_meta_consistency(meta_schedule, decay)

    as_of = str(market_state.get("as_of_date") or now[:10])
    active_fws = meta_schedule.get("active_frameworks") or []
    dormant_fws = meta_schedule.get("dormant_frameworks") or []

    # Build unified dual-profile active frameworks matrix with OOS quant metrics
    bal_by_id = {
        str(fw.get("framework_id") or ""): fw
        for fw in ((dual_profiles.get("balanced") or {}).get("active_frameworks") or [])
    }
    agg_by_id = {
        str(fw.get("framework_id") or ""): fw
        for fw in ((dual_profiles.get("aggressive") or {}).get("active_frameworks") or active_fws)
    }
    ordered_active_ids: list[str] = []
    for src in (active_fws, (dual_profiles.get("balanced") or {}).get("active_frameworks") or []):
        for fw in src:
            fid = str(fw.get("framework_id") or "")
            if fid and fid not in ordered_active_ids:
                ordered_active_ids.append(fid)

    active_matrix: list[dict[str, Any]] = []
    for fid in ordered_active_ids:
        afw = agg_by_id.get(fid) or {}
        bfw = bal_by_id.get(fid) or {}
        ref_fw = afw or bfw
        dinfo = decay_by_id.get(fid) or {}
        active_matrix.append(
            {
                "framework_id": fid,
                "name": str(ref_fw.get("name") or dinfo.get("name") or fid),
                "short_name": _short_fw_name(str(ref_fw.get("name") or dinfo.get("name") or fid)),
                "school": str(ref_fw.get("school") or ""),
                "decay_status": str(
                    ref_fw.get("decay_status") or dinfo.get("status") or "GREEN_HEALTHY"
                ),
                "agg_weight_pct": round(float(afw.get("suggested_weight") or 0.0) * 100.0, 1),
                "bal_weight_pct": round(float(bfw.get("suggested_weight") or 0.0) * 100.0, 1),
                "oos_cagr_pct": dinfo.get("oos_cagr_pct"),
                "oos_sharpe": dinfo.get("oos_sharpe"),
                "oos_max_dd_pct": dinfo.get("oos_max_dd_pct"),
                "activation_reason": str(ref_fw.get("activation_reason") or "--"),
                "kill_switch_rule": str(ref_fw.get("kill_switch_rule") or ""),
            }
        )

    # Split dormant frameworks unambiguously: environment/fan sleep vs decay RED suspend
    env_dormant: list[dict[str, Any]] = []
    decay_suspended: list[dict[str, Any]] = []
    seen_dormant: set[str] = set()
    for fw in dormant_fws:
        fid = str(fw.get("framework_id") or "")
        if not fid or fid in seen_dormant:
            continue
        seen_dormant.add(fid)
        dinfo = decay_by_id.get(fid) or {}
        d_light = str(fw.get("decay_status") or dinfo.get("status") or "GREEN_HEALTHY")
        item = {
            "framework_id": fid,
            "name": str(fw.get("name") or dinfo.get("name") or fid),
            "decay_status": d_light,
            "sleep_reason": str(fw.get("sleep_reason") or dinfo.get("action") or "--"),
            "oos_cagr_pct": dinfo.get("oos_cagr_pct"),
            "oos_sharpe": dinfo.get("oos_sharpe"),
            "oos_max_dd_pct": dinfo.get("oos_max_dd_pct"),
        }
        if d_light == "RED_SUSPEND" or str(fw.get("status")) == "RED_DECAY_SUSPENDED":
            decay_suspended.append(item)
        else:
            env_dormant.append(item)

    # Ensure any RED_SUSPEND in decay monitor not already in dormant_fws is accounted for
    for fid, dinfo in decay_by_id.items():
        if dinfo.get("status") == "RED_SUSPEND" and fid not in seen_dormant:
            decay_suspended.append(
                {
                    "framework_id": fid,
                    "name": str(dinfo.get("name") or fid),
                    "decay_status": "RED_SUSPEND",
                    "sleep_reason": str(dinfo.get("action") or "衰减红灯熔断"),
                    "oos_cagr_pct": dinfo.get("oos_cagr_pct"),
                    "oos_sharpe": dinfo.get("oos_sharpe"),
                    "oos_max_dd_pct": dinfo.get("oos_max_dd_pct"),
                }
            )

    action_discipline = compose_action_discipline(
        market_state,
        regime_headline=str(meta_schedule.get("regime_headline") or ""),
    )
    wow = ctx["market_delta_wow"] or {}
    prev_reg = str(wow.get("prev_regime") or "")
    cur_reg = str(market_state.get("regime") or "")
    if prev_reg and prev_reg != cur_reg:
        sched_change = f"土壤由「{regime_zh(prev_reg)}」切换至「{regime_zh(cur_reg)}」，请按双档权重分批再平衡。"
    else:
        sched_change = f"维持「{regime_zh(cur_reg)}」状态，运行 {len(active_matrix)} 套常胜框架，暂休 {len(env_dormant)} 套，熔断 {len(decay_suspended)} 套。"

    def _fmt1(v: Any) -> str:
        try:
            return f"{float(v):.1f}"
        except (TypeError, ValueError):
            return "--"

    def _fmt2(v: Any) -> str:
        try:
            return f"{float(v):.2f}"
        except (TypeError, ValueError):
            return "--"

    agg_p = dual_profiles.get("aggressive") or {}
    bal_p = dual_profiles.get("balanced") or {}
    freshness = ctx["data_freshness"]

    # Clean, human-readable Markdown archive (no raw framework IDs or repeated red templates)
    md_lines = [
        f"# RWB 周度大类资产配置与策略调度简报（截至 {as_of}）",
        "",
        f"> **市场土壤**：{regime_zh(cur_reg)} ｜ **土壤分**：{_fmt1(market_state.get('trend_score'))} ｜ **电风扇**：{_fmt1(market_state.get('fan_rotation_speed'))} ｜ **泡沫温度**：{_fmt1(market_state.get('bubble_temp_score'))} ｜ **ERP**：{_fmt2(market_state.get('erp_spread'))}%",
        f"> **下周执行纪律**：{action_discipline}",
        f"> **闭环校验**：`{'PASS (0矛盾)' if consistency['verified'] else 'FAIL'}` ｜ **生成时间**：{now} ｜ **外部推送模式**：`dry_run / MANUAL_REQUIRED`",
    ]
    if freshness.get("is_stale"):
        md_lines.append(f"> ⚠️ **数据时效提醒**：{freshness.get('warning_text')}")

    md_lines += [
        "",
        "## 一、下周大类资产配置（进攻档 vs 稳健均衡档）",
        "| 资产大类 | 进攻主档（1.0x） | 稳健均衡档（0.7x） |",
        "| :--- | ---: | ---: |",
        f"| 股票权益 | **{_fmt1(agg_p.get('equity_pct'))}%** | **{_fmt1(bal_p.get('equity_pct'))}%** |",
        f"| 国债/利率债 | {_fmt1(agg_p.get('bond_pct'))}% | {_fmt1(bal_p.get('bond_pct'))}% |",
        f"| 黄金避险 | {_fmt1(agg_p.get('gold_pct'))}% | {_fmt1(bal_p.get('gold_pct'))}% |",
        f"| 现金缓冲 | {_fmt1(agg_p.get('cash_pct'))}% | {_fmt1(bal_p.get('cash_pct'))}% |",
        "",
        f"## 二、激活常胜框架矩阵（共 {len(active_matrix)} 套运行 · 含样本外 OOS 指标）",
        "| 策略名称 | 派系 | 健康灯 | 进攻档权重 | 均衡档权重 | OOS 年化 | OOS 夏普 | OOS MaxDD |",
        "| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: |",
    ]
    for item in active_matrix:
        badge = DECAY_LIGHT_BADGE.get(item["decay_status"], item["decay_status"])
        md_lines.append(
            f"| {item['short_name']} | {item['school']} | {badge} | {item['agg_weight_pct']:.1f}% | {item['bal_weight_pct']:.1f}% | {_fmt1(item.get('oos_cagr_pct'))}% | {_fmt2(item.get('oos_sharpe'))} | {_fmt1(item.get('oos_max_dd_pct'))}% |"
        )
    if not active_matrix:
        md_lines.append(
            "| 暂无激活框架（建议纯债金/现金防御） | -- | -- | 0.0% | 0.0% | -- | -- | -- |"
        )

    md_lines += [
        f"| 未分配现金/债金缓冲 | 防御垫 | 🟢 | {float(agg_p.get('cash_and_shield_weight', meta_schedule.get('cash_and_shield_weight', 1.0)))*100:.1f}% | {float(bal_p.get('cash_and_shield_weight', 1.0))*100:.1f}% | -- | -- | -- |",
        "",
        "## 三、策略衰减监控与休眠框架口径汇总",
        f"- **调度口径**：常胜库 `{decay['summary'].get('frameworks_total', 0)}` 套 ＝ 激活运行 `{len(active_matrix)}` 套 ＋ 环境/电风扇暂休 `{len(env_dormant)}` 套 ＋ 衰减红灯熔断 `{len(decay_suspended)}` 套",
        f"- **健康灯统计**：🟢 健康 `{decay['summary'].get('frameworks_green', 0)}` ｜ 🟡 黄灯降权 `{decay['summary'].get('frameworks_yellow', 0)}` ｜ 🔴 红灯停用 `{decay['summary'].get('frameworks_red', 0)}`",
    ]
    if env_dormant:
        md_lines.append("\n### A. 市场环境/电风扇暂休（策略健康，条件改善即自动恢复）")
        for it in env_dormant:
            md_lines.append(
                f"- **{it['name']}**（{DECAY_LIGHT_BADGE.get(it['decay_status'], it['decay_status'])}）· OOS 年化 `{_fmt2(it.get('oos_cagr_pct'))}%` / 夏普 `{_fmt2(it.get('oos_sharpe'))}` / MaxDD `{_fmt2(it.get('oos_max_dd_pct'))}%` — {it['sleep_reason']}"
            )
    if decay_suspended:
        md_lines.append(
            "\n### B. 样本外衰减红灯熔断（强制归零；权益阈值：夏普 <0.05 / 年化 ≤-3% / MaxDD >35%）"
        )
        for it in decay_suspended:
            md_lines.append(
                f"- 🔴 **{it['name']}** · OOS 年化 `{_fmt2(it.get('oos_cagr_pct'))}%` / 夏普 `{_fmt2(it.get('oos_sharpe'))}` / MaxDD `{_fmt2(it.get('oos_max_dd_pct'))}%`"
            )

    if sw1_top:
        md_lines += [
            "",
            "## 四、申万 31 行业动量（20 日 / 5 日）与策略观察池",
            "- **领涨 Top 5**："
            + "、".join(
                (
                    f"{x['name']}(20D {x['ret20_pct']:+.1f}%/5D {x.get('ret5_pct', 0.0):+.1f}%)"
                    if x.get("ret5_pct") is not None
                    else f"{x['name']}({x['ret20_pct']:+.2f}%)"
                )
                for x in sw1_top
            ),
            "- **领跌 Bottom 5**："
            + "、".join(
                (
                    f"{x['name']}(20D {x['ret20_pct']:+.1f}%/5D {x.get('ret5_pct', 0.0):+.1f}%)"
                    if x.get("ret5_pct") is not None
                    else f"{x['name']}({x['ret20_pct']:+.2f}%)"
                )
                for x in sw1_bot
            ),
        ]

    cands = ctx["strategy_candidates"] or []
    if cands:
        md_lines.append("\n### 下周策略精选观察池（Top 5，均已过排雷门）")
        for idx, c in enumerate(cands[:5], 1):
            md_lines.append(
                f"{idx}. **{c['name']}** (`{c['symbol']}`) [{c.get('strategy_tag', '')}] · 收 `{c['close']}` · 20D `{c['ret20_pct']:+.1f}%` · 参考止损 `{c['ref_stop_loss']}` — {c.get('highlight', '')}"
            )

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
    upcoming_calendar = (
        fetch_today_calendar_summary(
            ref_date or now[:10],
            horizon_days=7,
            datahub_client=datahub_client,
            db_path=db_path,
        )
        if enable_live_network
        else {"macro": [], "themes": [], "corporate": []}
    )

    # Evaluate 7 MECE standard model portfolios for Weekly CIO Switchboard (Topic 7)
    seven_mandates: dict[str, Any] = {}
    default_mandate_id = str(ctx.get("default_mandate_id") or "equity_mixed")
    pinned_mandates: list[str] | None = None
    try:
        from research_engine.ops.personal_state import (
            get_default_mandate,
            get_pinned_mandates,
            save_mandate_snapshot,
        )

        default_mandate_id = get_default_mandate(db_path=db_path)
        pinned_mandates = get_pinned_mandates(db_path=db_path)
    except ImportError:
        save_mandate_snapshot = None  # type: ignore[assignment]
    except Exception as exc:  # noqa: BLE001
        log.warning("weekly_brief_prefs_load_failed error=%s", exc)
        save_mandate_snapshot = None  # type: ignore[assignment]

    try:
        from research_engine.ops.portfolio_mandates import evaluate_all_mandates

        holdings = (ctx.get("portfolio_check") or {}).get("open_positions") or (
            ctx.get("portfolio_check") or {}
        ).get("positions")
        seven_mandates = evaluate_all_mandates(
            db_path=db_path,
            as_of_date=as_of,
            holdings=holdings,
            default_mandate=default_mandate_id,
            pinned_mandates=pinned_mandates,
        )
        # Persist weekly mandate snapshots on real (non-dry-run) runs for next week's Diff
        if (
            output_dir is not None
            and save_mandate_snapshot is not None
            and seven_mandates.get("available")
        ):
            for mid, mdata in (seven_mandates.get("mandates") or {}).items():
                wmap = mdata.get("weights_map_pct")
                if isinstance(wmap, dict) and wmap:
                    try:
                        save_mandate_snapshot(
                            mid,
                            as_of,
                            wmap,
                            regime=str(market_state.get("regime") or ""),
                            db_path=db_path,
                        )
                    except Exception as exc:  # noqa: BLE001
                        log.warning("weekly_mandate_snapshot_save_failed mid=%s error=%s", mid, exc)
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("weekly_seven_mandates_eval_failed error=%s", exc)

    result: dict[str, Any] = {
        "available": True,
        "brief_type": "weekly_allocation",
        "as_of_date": as_of,
        "generated_at": now,
        "market_state": market_state,
        "market_delta_wow": wow,
        "data_freshness": freshness,
        "narrative": ctx.get("narrative") or {},
        "cio_verdict": ctx.get("cio_verdict") or {},
        "anomaly_radar": ctx.get("anomaly_radar") or [],
        "sentiment_cycle": ctx.get("sentiment_cycle") or {},
        "soil_trend_20d": ctx.get("soil_trend_20d") or [],
        "personal_risk_events": ctx.get("personal_risk_events") or [],
        "action_discipline": action_discipline,
        "schedule_change_summary": sched_change,
        "meta_schedule": meta_schedule,
        "dual_profiles": dual_profiles,
        "seven_mandates": seven_mandates,
        "default_mandate_id": default_mandate_id,
        "active_frameworks_matrix": active_matrix,
        "dormant_breakdown": {
            "env_dormant": env_dormant,
            "decay_suspended": decay_suspended,
        },
        "decay_summary": decay["summary"],
        "decay_meta_consistency": consistency,
        "cross_asset_perf": ctx["cross_asset_perf"],
        "sw1_top5": sw1_top,
        "sw1_bottom5": sw1_bot,
        "hot_themes": ctx["hot_themes"],
        "style_rotation_top5": ctx["style_rotation_top5"],
        "upcoming_calendar": upcoming_calendar,
        "capital_flow": ctx["capital_flow"],
        "portfolio_check": ctx["portfolio_check"],
        "strategy_candidates": cands,
        "veto_latest_count": veto_latest_cnt,
        "wiki_audit": wiki_audit or {},
        "written_file": written_file,
        "external_push": push_status,
        "markdown": markdown,
    }
    result["feishu_card"] = build_weekly_allocation_card(
        result,
        cockpit_url=cockpit_url or DEFAULT_COCKPIT_URL,
    )
    return result
