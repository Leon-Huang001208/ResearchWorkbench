"""Overview and pattern probability card queries for PIT Alpha Cockpit."""

from __future__ import annotations

import sqlite3
from collections.abc import Callable
from pathlib import Path
from typing import Any

from core.observability import get_logger

from ._facade import _facade

log = get_logger(__name__)


def query_pit_cockpit_overview(
    db_path: Path,
    *,
    open_ro: Callable[[Path], sqlite3.Connection],
    profile: str,
    generated_at: str,
    intake_summary: dict[str, Any],
) -> dict[str, Any]:
    """Query market regime soil, weekly allocation brief, decay lights, and pulses."""
    fac = _facade()
    market_state: dict[str, Any] = {}
    meta_schedule: dict[str, Any] = {}
    db_weights: dict[str, float | None] | None = None
    veto_summary: dict[str, Any] = {"trade_date": None, "veto_count": 0, "items": []}
    frameworks: list[dict[str, Any]] = []
    patterns_summary = {"total": 0, "green": 0, "yellow": 0, "red": 0}
    macro_pit_pulse: dict[str, Any] = {"available": False, "as_of_date": None, "series": {}}
    cne6_style_pulse: dict[str, Any] = {"available": False, "as_of_date": None, "factors": []}

    try:
        with open_ro(db_path) as conn:
            if fac._table_exists(conn, "market_regime_daily"):
                reg = conn.execute(
                    "SELECT * FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if reg is not None:
                    reg_cols = set(reg.keys())
                    reg_det = (
                        fac._safe_json_dict(reg["details_json"])
                        if "details_json" in reg_cols
                        else {}
                    )
                    raw_idx_scores = reg_det.get("index_trend_scores")
                    index_trend_scores: dict[str, float] = {}
                    if isinstance(raw_idx_scores, dict):
                        for sym_k, score_v in raw_idx_scores.items():
                            fv = fac._to_float(score_v)
                            if fv is not None:
                                index_trend_scores[str(sym_k)] = round(fv, 2)

                    def _pick_reg_float(
                        col_name: str, det_key: str, digits: int = 2
                    ) -> float | None:
                        raw_v = (
                            reg[col_name]
                            if col_name in reg_cols and reg[col_name] is not None
                            else reg_det.get(det_key)
                        )
                        return fac._round_float(raw_v, digits)

                    hyst_raw = reg_det.get("hysteresis_confirm_days")
                    if hyst_raw is None and "hysteresis_confirm_days" in reg_cols:
                        hyst_raw = reg["hysteresis_confirm_days"]
                    hyst_f = fac._to_float(hyst_raw)
                    hysteresis_confirm_days = int(hyst_f) if hyst_f is not None else None

                    market_state = {
                        "as_of_date": str(reg["trade_date"]),
                        "regime_label": str(reg["regime_label"]),
                        "trend_score": reg["trend_score"],
                        "fan_rotation_speed": reg["fan_rotation_speed"],
                        "bubble_temp_score": reg["bubble_temp_score"],
                        "growth_vs_value_20d": reg["growth_vs_value_20d"],
                        "sentiment_phase": reg["sentiment_phase"],
                        "breadth_score": _pick_reg_float("breadth_score", "breadth_score", 2),
                        "money_effect_score": _pick_reg_float(
                            "money_effect_score", "money_effect_score", 2
                        ),
                        "large_vs_small_20d": _pick_reg_float(
                            "large_vs_small_20d", "large_vs_small_20d", 2
                        ),
                        "multi_idx_above_ma20_ratio": _pick_reg_float(
                            "multi_idx_above_ma20_ratio", "multi_idx_above_ma20_ratio", 4
                        ),
                        "multi_idx_above_ma60_ratio": _pick_reg_float(
                            "multi_idx_above_ma60_ratio", "multi_idx_above_ma60_ratio", 4
                        ),
                        "hysteresis_confirm_days": hysteresis_confirm_days,
                        "index_trend_scores": index_trend_scores,
                    }

            if fac._table_exists(conn, "macro_allocation_signals"):
                sig_cols = {
                    str(c["name"])
                    for c in conn.execute("PRAGMA table_info(macro_allocation_signals)").fetchall()
                }
                select_cols = ["trade_date", "signals_json"]
                for col in (
                    "regime_label",
                    "equity_weight",
                    "bond_weight",
                    "gold_weight",
                    "cash_weight",
                ):
                    if col in sig_cols:
                        select_cols.append(col)
                sig = conn.execute(
                    f"SELECT {', '.join(select_cols)} FROM macro_allocation_signals ORDER BY trade_date DESC LIMIT 1"
                ).fetchone()
                if sig is not None:
                    if sig["signals_json"]:
                        parsed = fac._safe_json_loads(sig["signals_json"], {})
                        if isinstance(parsed, dict):
                            meta_schedule = parsed
                    meta_schedule.setdefault("signal_trade_date", str(sig["trade_date"]))
                    if (
                        "regime_label" in sig_cols
                        and sig["regime_label"]
                        and not meta_schedule.get("regime_headline")
                    ):
                        meta_schedule["regime_headline"] = str(sig["regime_label"])
                    db_weights = {
                        "equity_weight": (
                            sig["equity_weight"] if "equity_weight" in sig_cols else None
                        ),
                        "bond_weight": sig["bond_weight"] if "bond_weight" in sig_cols else None,
                        "gold_weight": sig["gold_weight"] if "gold_weight" in sig_cols else None,
                        "cash_weight": sig["cash_weight"] if "cash_weight" in sig_cols else None,
                    }

            if fac._table_exists(conn, "veto_flags_daily"):
                latest_veto_dt_row = conn.execute(
                    "SELECT MAX(trade_date) AS dt FROM veto_flags_daily"
                ).fetchone()
                latest_veto_dt = latest_veto_dt_row["dt"] if latest_veto_dt_row else None
                if latest_veto_dt:
                    cnt_row = conn.execute(
                        "SELECT COUNT(*) AS cnt FROM veto_flags_daily WHERE trade_date = ? AND is_vetoed = 1",
                        (latest_veto_dt,),
                    ).fetchone()
                    veto_count = int(cnt_row["cnt"]) if cnt_row else 0
                    has_dim = fac._table_exists(conn, "dim_assets")
                    if has_dim:
                        v_rows = conn.execute(
                            """
                            SELECT v.symbol, COALESCE(d.name, v.symbol) AS name, v.trade_date, v.veto_reasons_json
                            FROM veto_flags_daily v
                            LEFT JOIN dim_assets d ON d.symbol = v.symbol AND d.asset_type = 'stock'
                            WHERE v.trade_date = ? AND v.is_vetoed = 1
                            ORDER BY v.symbol ASC
                            LIMIT 12
                            """,
                            (latest_veto_dt,),
                        ).fetchall()
                    else:
                        v_rows = conn.execute(
                            """
                            SELECT symbol, symbol AS name, trade_date, veto_reasons_json
                            FROM veto_flags_daily
                            WHERE trade_date = ? AND is_vetoed = 1
                            ORDER BY symbol ASC
                            LIMIT 12
                            """,
                            (latest_veto_dt,),
                        ).fetchall()
                    veto_items = []
                    for r in v_rows:
                        reasons = fac._safe_json_loads(r["veto_reasons_json"], [])
                        if not isinstance(reasons, list):
                            reasons = [str(reasons)] if reasons else []
                        veto_items.append(
                            {
                                "symbol": str(r["symbol"]),
                                "name": str(r["name"]),
                                "trade_date": str(r["trade_date"]),
                                "reasons": [str(x) for x in reasons],
                            }
                        )
                    veto_summary = {
                        "trade_date": str(latest_veto_dt),
                        "veto_count": veto_count,
                        "items": veto_items,
                    }

            if fac._table_exists(conn, "framework_backtest_ledgers"):
                fw_rows = conn.execute("""
                    SELECT framework_id, as_of_date, oos_cagr, oos_sharpe, oos_max_dd,
                           quant_audit_pass, details_json
                    FROM framework_backtest_ledgers
                    ORDER BY as_of_date DESC, rowid DESC
                    """).fetchall()
                seen_frameworks: set[str] = set()
                for r in fw_rows:
                    fid = str(r["framework_id"])
                    if fid in seen_frameworks:
                        continue
                    seen_frameworks.add(fid)
                    det = fac._safe_json_dict(r["details_json"])
                    if not det.get("selected_evergreen", False):
                        continue
                    oos_cagr = float(r["oos_cagr"]) if r["oos_cagr"] is not None else None
                    oos_sharpe = float(r["oos_sharpe"]) if r["oos_sharpe"] is not None else None
                    oos_dd = float(r["oos_max_dd"]) if r["oos_max_dd"] is not None else None
                    is_metrics = fac._safe_json_dict(det.get("is_metrics"))
                    is_dd = is_metrics.get("max_dd_pct")
                    audit_ok = bool(r["quant_audit_pass"])
                    light, weight_mult, action = fac._compute_decay_light(
                        oos_cagr=oos_cagr,
                        oos_sharpe=oos_sharpe,
                        oos_max_dd=oos_dd,
                        is_max_dd=float(is_dd) if is_dd is not None else None,
                        audit_ok=audit_ok,
                        framework_id=fid,
                        school=str(det.get("school") or ""),
                        risk_archetype=det.get("risk_archetype"),
                    )
                    with_ks = fac._safe_json_dict(det.get("with_kill_switch"))
                    always_in = fac._safe_json_dict(det.get("always_invested"))
                    ab = fac._safe_json_dict(det.get("kill_switch_ablation"))
                    dd_ref = (
                        float(is_dd)
                        if is_dd is not None
                        else (oos_dd if oos_dd is not None else -10.0)
                    )
                    dd_ratio = round(abs(oos_dd or 0.0) / max(abs(dd_ref), 5.0), 2)
                    cash_ratio_raw = det.get("cash_period_ratio_pct")
                    if cash_ratio_raw is None:
                        cash_ratio_raw = with_ks.get("cash_period_ratio_pct")
                    if cash_ratio_raw is None:
                        cash_ratio_raw = ab.get("cash_period_ratio_pct")
                    cash_period_ratio_pct = fac._round_float(cash_ratio_raw, 2)

                    ks_cagr = fac._to_float(with_ks.get("cagr_pct"))
                    ks_dd = fac._to_float(with_ks.get("max_dd_pct"))
                    ks_calmar = fac._to_float(with_ks.get("calmar"))
                    if (
                        ks_calmar is None
                        and ks_cagr is not None
                        and ks_dd is not None
                        and abs(ks_dd) > 0
                    ):
                        ks_calmar = round(ks_cagr / abs(ks_dd), 2)
                    elif ks_calmar is not None:
                        ks_calmar = round(ks_calmar, 2)

                    frameworks.append(
                        {
                            "framework_id": fid,
                            "name": str(det.get("name") or fid),
                            "school": str(det.get("school") or ""),
                            "as_of_date": str(r["as_of_date"]),
                            "status": light,
                            "recommended_weight_multiplier": weight_mult,
                            "action": action,
                            "quant_audit_pass": audit_ok,
                            "oos_cagr_pct": round(oos_cagr, 2) if oos_cagr is not None else None,
                            "oos_sharpe": round(oos_sharpe, 2) if oos_sharpe is not None else None,
                            "oos_max_dd_pct": round(oos_dd, 2) if oos_dd is not None else None,
                            "is_max_dd_pct": round(float(is_dd), 2) if is_dd is not None else None,
                            "dd_breach_ratio": dd_ratio,
                            "kill_switch_rule": det.get("kill_switch_rule") or "",
                            "cash_period_ratio_pct": cash_period_ratio_pct,
                            "with_kill_switch": {
                                "cagr_pct": with_ks.get("cagr_pct"),
                                "sharpe": with_ks.get("sharpe"),
                                "max_dd_pct": with_ks.get("max_dd_pct"),
                                "calmar": ks_calmar,
                            },
                            "always_invested": {
                                "cagr_pct": always_in.get("cagr_pct"),
                                "sharpe": always_in.get("sharpe"),
                                "max_dd_pct": always_in.get("max_dd_pct"),
                            },
                            "dd_reduction_pct": ab.get("dd_reduction_pct"),
                        }
                    )
                frameworks.sort(
                    key=lambda item: fac._num_sort_key(item.get("oos_sharpe")),
                    reverse=True,
                )

            if fac._table_exists(conn, "pattern_probability_cards"):
                pat_rows = conn.execute(
                    "SELECT oos_is_win_rate, oos_out_win_rate, oos_stability_pass FROM pattern_probability_cards"
                ).fetchall()
                p_green = p_yellow = p_red = 0
                for p in pat_rows:
                    is_w = float(p["oos_is_win_rate"]) if p["oos_is_win_rate"] is not None else None
                    out_w = (
                        float(p["oos_out_win_rate"]) if p["oos_out_win_rate"] is not None else None
                    )
                    stable = bool(p["oos_stability_pass"])
                    delta = (out_w - is_w) if (is_w is not None and out_w is not None) else 0.0
                    if not stable and delta <= -0.10:
                        p_red += 1
                    elif not stable:
                        p_yellow += 1
                    else:
                        p_green += 1
                patterns_summary = {
                    "total": len(pat_rows),
                    "green": p_green,
                    "yellow": p_yellow,
                    "red": p_red,
                }

            macro_pit_pulse = fac._read_macro_pit_pulse(conn)
            cne6_style_pulse = fac._read_cne6_style_pulse(conn)
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_overview_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "profile": profile,
        }

    asset_allocation = fac._derive_asset_allocation(
        profile=profile,
        meta_schedule=meta_schedule,
        db_weights=db_weights,
    )
    profiles_map = meta_schedule.get("profiles")
    raw_profile = profiles_map.get(profile) if isinstance(profiles_map, dict) else None
    prof_entry = raw_profile if isinstance(raw_profile, dict) else {}
    active_fws = (
        prof_entry.get("active_frameworks")
        if isinstance(prof_entry.get("active_frameworks"), list)
        else (meta_schedule.get("active_frameworks") or [])
    )
    dormant_fws = (
        prof_entry.get("dormant_frameworks")
        if isinstance(prof_entry.get("dormant_frameworks"), list)
        else (meta_schedule.get("dormant_frameworks") or [])
    )
    headline = str(prof_entry.get("regime_headline") or meta_schedule.get("regime_headline") or "")
    cash_shield_w = (
        prof_entry.get("cash_and_shield_weight")
        if prof_entry.get("cash_and_shield_weight") is not None
        else meta_schedule.get("cash_and_shield_weight")
    )
    decay_summary = {
        "frameworks_total": len(frameworks),
        "frameworks_green": sum(1 for x in frameworks if x["status"] == "GREEN_HEALTHY"),
        "frameworks_yellow": sum(1 for x in frameworks if x["status"] == "YELLOW_DECAY_WATCH"),
        "frameworks_red": sum(1 for x in frameworks if x["status"] == "RED_SUSPEND"),
        "patterns_total": patterns_summary["total"],
        "patterns_green": patterns_summary["green"],
        "patterns_yellow": patterns_summary["yellow"],
        "patterns_red": patterns_summary["red"],
    }

    return {
        "available": True,
        "generated_at": generated_at,
        "profile": profile,
        "market_state": market_state,
        "allocation": {
            "profile": profile,
            "regime_headline": headline,
            "cash_and_shield_weight": cash_shield_w,
            "asset_bar": asset_allocation,
            "active_frameworks": active_fws,
            "dormant_frameworks": dormant_fws,
        },
        "veto_summary": veto_summary,
        "decay_monitor": {
            "summary": decay_summary,
            "frameworks": frameworks,
            "patterns_summary": patterns_summary,
        },
        "macro_pit_pulse": macro_pit_pulse,
        "cne6_style_pulse": cne6_style_pulse,
        "intake_summary": intake_summary,
    }


def query_pit_cockpit_patterns(
    db_path: Path,
    *,
    open_ro: Callable[[Path], sqlite3.Connection],
    status: str | None,
    q: str | None,
    empty_summary: dict[str, int],
) -> dict[str, Any]:
    """Query PIT pattern probability cards with conditional regime win rates."""
    fac = _facade()
    current_regime_label: str | None = None
    legacy_regime: str | None = None
    all_patterns: list[dict[str, Any]] = []

    try:
        with open_ro(db_path) as conn:
            if fac._table_exists(conn, "market_regime_daily"):
                reg_cols = fac._table_columns(conn, "market_regime_daily")
                reg_sql = (
                    "SELECT regime_label, details_json FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
                    if "details_json" in reg_cols
                    else "SELECT regime_label, NULL AS details_json FROM market_regime_daily ORDER BY trade_date DESC LIMIT 1"
                )
                reg = conn.execute(reg_sql).fetchone()
                if reg is not None and reg["regime_label"]:
                    current_regime_label = str(reg["regime_label"])
                    reg_det = fac._safe_json_dict(reg["details_json"])
                    if reg_det.get("legacy_regime"):
                        legacy_regime = str(reg_det["legacy_regime"])

            if not fac._table_exists(conn, "pattern_probability_cards"):
                return {
                    "available": True,
                    "current_regime_label": current_regime_label,
                    "summary": empty_summary,
                    "total": 0,
                    "patterns": [],
                }

            pat_cols = fac._table_columns(conn, "pattern_probability_cards")
            desired_cols = (
                "pattern_id",
                "pattern_name",
                "category",
                "direction",
                "sample_count",
                "win_rate_5d",
                "win_rate_20d",
                "win_rate_60d",
                "payoff_ratio",
                "expectancy",
                "barrier_success_prob",
                "oos_is_win_rate",
                "oos_out_win_rate",
                "oos_stability_pass",
                "regime_matrix_json",
            )
            select_exprs = [col if col in pat_cols else f"NULL AS {col}" for col in desired_cols]
            rows = conn.execute(
                f"SELECT {', '.join(select_exprs)} FROM pattern_probability_cards"
            ).fetchall()

            for r in rows:
                pid = str(r["pattern_id"])
                pname = str(r["pattern_name"] or pid)
                cat = str(r["category"] or "")
                direction = str(r["direction"] or "")
                sample_f = fac._to_float(r["sample_count"])
                sample_count = int(sample_f) if sample_f is not None else 0
                is_w = fac._to_float(r["oos_is_win_rate"])
                out_w = fac._to_float(r["oos_out_win_rate"])
                stable = bool(r["oos_stability_pass"])
                st = fac._compute_pattern_status(
                    oos_is_win_rate=is_w,
                    oos_out_win_rate=out_w,
                    oos_stability_pass=stable,
                )
                reg_matrix = fac._safe_json_dict(r["regime_matrix_json"])
                curr_reg_win = fac._extract_regime_win_rate(
                    reg_matrix,
                    current_regime=current_regime_label,
                    legacy_regime=legacy_regime,
                )
                all_patterns.append(
                    {
                        "pattern_id": pid,
                        "pattern_name": pname,
                        "category": cat,
                        "direction": direction,
                        "sample_count": sample_count,
                        "is_small_sample": sample_count < 30,
                        "win_rate_5d": fac._round_float(r["win_rate_5d"], 4),
                        "win_rate_20d": fac._round_float(r["win_rate_20d"], 4),
                        "win_rate_60d": fac._round_float(r["win_rate_60d"], 4),
                        "payoff_ratio": fac._round_float(r["payoff_ratio"], 3),
                        "expectancy": fac._round_float(r["expectancy"], 4),
                        "barrier_success_prob": fac._round_float(r["barrier_success_prob"], 4),
                        "oos_is_win_rate": round(is_w, 4) if is_w is not None else None,
                        "oos_out_win_rate": round(out_w, 4) if out_w is not None else None,
                        "oos_stability_pass": stable,
                        "current_regime_label": current_regime_label,
                        "current_regime_win_rate": curr_reg_win,
                        "status": st,
                    }
                )
    except sqlite3.Error as exc:
        log.warning("pit_cockpit_patterns_failed error_type=%s", type(exc).__name__)
        return {
            "available": False,
            "reason": "pit_lake_read_error",
            "current_regime_label": None,
            "summary": empty_summary,
            "total": 0,
            "patterns": [],
        }

    summary = {
        "total": len(all_patterns),
        "green": sum(1 for x in all_patterns if x["status"] == "GREEN"),
        "yellow": sum(1 for x in all_patterns if x["status"] == "YELLOW"),
        "red": sum(1 for x in all_patterns if x["status"] == "RED"),
    }

    q_norm = (q or "").strip().lower()
    filtered = [
        item
        for item in all_patterns
        if (not status or item["status"] == status)
        and (
            not q_norm
            or q_norm in item["pattern_id"].lower()
            or q_norm in item["pattern_name"].lower()
            or q_norm in item["category"].lower()
        )
    ]
    status_order = {"GREEN": 0, "YELLOW": 1, "RED": 2}
    filtered.sort(
        key=lambda item: (
            status_order.get(item["status"], 3),
            (
                -fac._num_sort_key(item.get("expectancy"))[1]
                if fac._num_sort_key(item.get("expectancy"))[0]
                else 1e9
            ),
            item["pattern_id"],
        )
    )
    return {
        "available": True,
        "current_regime_label": current_regime_label,
        "summary": summary,
        "total": len(filtered),
        "patterns": filtered,
    }
