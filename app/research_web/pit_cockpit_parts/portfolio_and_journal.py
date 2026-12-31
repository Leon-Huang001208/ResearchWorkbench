"""Portfolio risk summary and trade decision journal evaluation helpers."""

from __future__ import annotations

import sqlite3
from typing import Any

from ._facade import _facade


def _empty_portfolio_summary() -> dict[str, Any]:
    return {
        "open_total_position_pct": 0.0,
        "target_equity_budget_pct": None,
        "budget_gap_pct": None,
        "total_stop_risk_pct": 0.0,
        "near_stop_count": 0,
        "logic_alert_count": 0,
        "veto_open_count": 0,
        "max_single_position_pct": 0.0,
        "top_industries": [],
        "top_themes": [],
        "behavior_audit": {
            "avg_post_exit_20d_pct": None,
            "missed_gain_count": 0,
            "avg_stop_breach_extra_dd_pct": None,
            "stop_breach_count": 0,
            "skip_count": 0,
            "skip_avg_20d_ret_pct": None,
        },
        "framework_attribution": [],
    }


def _read_target_equity_budget_pct(conn: sqlite3.Connection) -> float | None:
    fac = _facade()
    if not fac._table_exists(conn, "macro_allocation_signals"):
        return None
    sig_cols = fac._table_columns(conn, "macro_allocation_signals")
    select_cols = ["trade_date"]
    for col in (
        "signals_json",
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
    if sig is None:
        return None
    meta_schedule = fac._safe_json_dict(sig["signals_json"]) if "signals_json" in sig_cols else {}
    db_weights = {
        "equity_weight": sig["equity_weight"] if "equity_weight" in sig_cols else None,
        "bond_weight": sig["bond_weight"] if "bond_weight" in sig_cols else None,
        "gold_weight": sig["gold_weight"] if "gold_weight" in sig_cols else None,
        "cash_weight": sig["cash_weight"] if "cash_weight" in sig_cols else None,
    }
    alloc = fac._derive_asset_allocation(
        profile="aggressive",
        meta_schedule=meta_schedule,
        db_weights=db_weights,
    )
    return fac._round_float(alloc.get("equity_pct"), 1)


def _compute_portfolio_summary(
    entries: list[dict[str, Any]],
    *,
    target_equity_budget_pct: float | None,
    latest_vetoed_symbols: set[str],
) -> dict[str, Any]:
    fac = _facade()
    if not entries:
        summary = fac._empty_portfolio_summary()
        summary["target_equity_budget_pct"] = target_equity_budget_pct
        if target_equity_budget_pct is not None:
            summary["budget_gap_pct"] = round(0.0 - target_equity_budget_pct, 2)
        return summary

    open_entries = [e for e in entries if str(e.get("status") or "").upper() != "CLOSED"]
    open_positions = [
        float(e["position_size_pct"])
        for e in open_entries
        if fac._to_float(e.get("position_size_pct")) is not None
    ]
    open_total_position_pct = round(float(sum(open_positions)), 2)
    max_single_position_pct = round(float(max(open_positions)), 2) if open_positions else 0.0
    budget_gap_pct = (
        round(open_total_position_pct - target_equity_budget_pct, 2)
        if target_equity_budget_pct is not None
        else None
    )

    stop_risks = [
        float(e["single_trade_risk_pct"])
        for e in open_entries
        if fac._to_float(e.get("single_trade_risk_pct")) is not None
    ]
    total_stop_risk_pct = round(float(sum(stop_risks)), 2)

    near_stop_count = sum(
        1
        for e in open_entries
        if fac._to_float(e.get("distance_to_stop_pct")) is not None
        and float(e["distance_to_stop_pct"]) <= 3.0
    )
    logic_alert_count = sum(
        1
        for e in open_entries
        if isinstance(e.get("logic_alert"), dict)
        and str(e["logic_alert"].get("tone") or "").lower() in {"danger", "warning"}
    )
    veto_open_count = sum(
        1
        for e in open_entries
        if bool(e.get("veto_triggered_at_entry"))
        or str(e.get("symbol") or "") in latest_vetoed_symbols
    )

    ind_agg: dict[str, dict[str, Any]] = {}
    theme_agg: dict[str, dict[str, Any]] = {}
    for e in open_entries:
        pos = fac._to_float(e.get("position_size_pct")) or 0.0
        risk = fac._to_float(e.get("single_trade_risk_pct")) or 0.0
        ind_name = str(e.get("sw1_industry") or "").strip()
        if ind_name:
            bucket = ind_agg.setdefault(ind_name, {"name": ind_name, "weight_pct": 0.0, "count": 0})
            bucket["weight_pct"] = round(bucket["weight_pct"] + pos, 2)
            bucket["count"] += 1

        ll = e.get("logic_link")
        if isinstance(ll, dict) and ll.get("theme_slug"):
            tslug = str(ll["theme_slug"]).strip()
            tname = str(ll.get("theme_name") or tslug).strip()
            tb = theme_agg.setdefault(
                tslug,
                {
                    "theme_slug": tslug,
                    "theme_name": tname,
                    "weight_pct": 0.0,
                    "stop_risk_pct": 0.0,
                    "count": 0,
                    "alert": False,
                },
            )
            tb["weight_pct"] = round(tb["weight_pct"] + pos, 2)
            tb["stop_risk_pct"] = round(tb["stop_risk_pct"] + risk, 2)
            tb["count"] += 1
            tb["alert"] = tb["weight_pct"] > 30.0 or tb["stop_risk_pct"] > 4.0

    top_industries = sorted(
        ind_agg.values(),
        key=lambda x: (-x["weight_pct"], -x["count"], x["name"]),
    )[:3]
    top_themes = sorted(
        theme_agg.values(),
        key=lambda x: (-x["weight_pct"], -x["stop_risk_pct"], -x["count"], x["theme_slug"]),
    )[:5]

    post_exit_vals = [
        float(e["post_exit_20d_ret_pct"])
        for e in entries
        if str(e.get("status") or "").upper() == "CLOSED"
        and fac._to_float(e.get("post_exit_20d_ret_pct")) is not None
    ]
    stop_breach_vals = [
        float(e["stop_breach_extra_dd_pct"])
        for e in entries
        if fac._to_float(e.get("stop_breach_extra_dd_pct")) is not None
    ]
    skip_entries = [e for e in entries if str(e.get("action") or "").lower() == "skip"]
    skip_20d_vals = [
        float(e["subsequent_ret_20d_pct"])
        for e in skip_entries
        if fac._to_float(e.get("subsequent_ret_20d_pct")) is not None
    ]
    behavior_audit = {
        "avg_post_exit_20d_pct": (
            round(sum(post_exit_vals) / len(post_exit_vals), 2) if post_exit_vals else None
        ),
        "missed_gain_count": sum(1 for v in post_exit_vals if v > 0.0),
        "avg_stop_breach_extra_dd_pct": (
            round(sum(stop_breach_vals) / len(stop_breach_vals), 2) if stop_breach_vals else None
        ),
        "stop_breach_count": len(stop_breach_vals),
        "skip_count": len(skip_entries),
        "skip_avg_20d_ret_pct": (
            round(sum(skip_20d_vals) / len(skip_20d_vals), 2) if skip_20d_vals else None
        ),
    }

    fw_buckets: dict[str, dict[str, Any]] = {}
    for e in entries:
        fid = str(e.get("framework_id") or "").strip() or "unassigned"
        b = fw_buckets.setdefault(
            fid,
            {
                "framework_id": fid,
                "count": 0,
                "closed_count": 0,
                "pnls": [],
                "alphas": [],
            },
        )
        b["count"] += 1
        if str(e.get("status") or "").upper() == "CLOSED":
            b["closed_count"] += 1
            pnl = fac._to_float(e.get("realized_pnl_pct"))
            if pnl is not None:
                b["pnls"].append(pnl)
        ba = e.get("beta_alpha")
        if isinstance(ba, dict):
            alpha = fac._to_float(ba.get("alpha_return_pct"))
            if alpha is not None:
                b["alphas"].append(alpha)

    framework_attribution: list[dict[str, Any]] = []
    for fid, b in fw_buckets.items():
        pnls: list[float] = b["pnls"]
        alphas: list[float] = b["alphas"]
        framework_attribution.append(
            {
                "framework_id": fid,
                "count": b["count"],
                "closed_count": b["closed_count"],
                "win_rate_pct": (
                    round(sum(1 for p in pnls if p > 0.0) / len(pnls) * 100.0, 1) if pnls else None
                ),
                "avg_pnl_pct": round(sum(pnls) / len(pnls), 2) if pnls else None,
                "avg_alpha_pct": round(sum(alphas) / len(alphas), 2) if alphas else None,
            }
        )
    framework_attribution.sort(key=lambda x: (-x["count"], x["framework_id"]))

    return {
        "open_total_position_pct": open_total_position_pct,
        "target_equity_budget_pct": target_equity_budget_pct,
        "budget_gap_pct": budget_gap_pct,
        "total_stop_risk_pct": total_stop_risk_pct,
        "near_stop_count": near_stop_count,
        "logic_alert_count": logic_alert_count,
        "veto_open_count": veto_open_count,
        "max_single_position_pct": max_single_position_pct,
        "top_industries": top_industries,
        "top_themes": top_themes,
        "behavior_audit": behavior_audit,
        "framework_attribution": framework_attribution,
    }


def _evaluate_journal_entries(
    conn: sqlite3.Connection,
    rows: list[sqlite3.Row],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    fac = _facade()
    has_bars = fac._table_exists(conn, "bars_daily_raw")
    dim_cols = fac._table_columns(conn, "dim_assets")
    has_dim = bool(dim_cols)
    has_dim_sector_sw1 = "sector_sw1" in dim_cols
    ind_member_cols = fac._table_columns(conn, "industry_membership_pit")
    has_ind_member = bool(ind_member_cols)

    slippages: list[float] = []
    logic_hits: list[bool] = []
    closed_pnls: list[float] = []
    veto_violation_count = 0
    framework_red_violation_count = 0
    discipline_violation_count = 0
    open_count = 0
    closed_count = 0
    entries: list[dict[str, Any]] = []

    for r in rows:
        sym = str(r["symbol"])
        action = str(r["action"] or "buy").lower()
        trade_date = str(r["trade_date"])
        stop_px = float(r["stop_loss_price"]) if r["stop_loss_price"] is not None else None
        env = fac._safe_json_loads(r["snapshot_7d_json"], {})
        if not isinstance(env, dict):
            env = {}

        name = sym
        if has_dim:
            drow = conn.execute(
                "SELECT name FROM dim_assets WHERE symbol = ? AND asset_type = 'stock' LIMIT 1",
                (sym,),
            ).fetchone()
            if drow and drow["name"]:
                name = str(drow["name"])

        planned = env.get("planned_price")
        filled = env.get("fill_price")
        target_price = env.get("target_price")
        position_size_pct = env.get("position_size_pct")
        exit_date = env.get("exit_date")
        exit_price = env.get("exit_price")
        lesson_learned = env.get("lesson_learned") or ""
        status_val = str(
            env.get("status") or ("CLOSED" if exit_price is not None else "OPEN")
        ).upper()
        if status_val == "CLOSED":
            closed_count += 1
        else:
            open_count += 1

        slip_bps: float | None = None
        if planned is not None and filled is not None and float(planned) > 0:
            raw_diff = (float(filled) - float(planned)) / float(planned) * 10000.0
            slip_bps = round(raw_diff if action == "buy" else -raw_diff, 2)
            slippages.append(slip_bps)

        bars: list[sqlite3.Row] = []
        latest_bar: sqlite3.Row | None = None
        if has_bars:
            bars = conn.execute(
                """
                SELECT trade_date, close, low
                FROM bars_daily_raw
                WHERE symbol = ? AND asset_type = 'stock' AND trade_date >= ?
                ORDER BY trade_date ASC
                LIMIT 62
                """,
                (sym, trade_date),
            ).fetchall()
            latest_bar = conn.execute(
                """
                SELECT trade_date, close
                FROM bars_daily_raw
                WHERE symbol = ? AND asset_type = 'stock'
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                (sym,),
            ).fetchone()

        latest_close = (
            float(latest_bar["close"]) if latest_bar and latest_bar["close"] is not None else None
        )
        latest_trade_date = str(latest_bar["trade_date"]) if latest_bar else None

        ret_5d: float | None = None
        ret_20d: float | None = None
        min_low_20d: float | None = None
        entry_ref = (
            float(filled)
            if filled is not None and float(filled) > 0
            else (float(bars[0]["close"]) if bars and bars[0]["close"] is not None else None)
        )
        if bars and entry_ref and entry_ref > 0:
            if len(bars) > 5 and bars[5]["close"] is not None:
                ret_5d = round((float(bars[5]["close"]) / entry_ref - 1.0) * 100.0, 2)
            if len(bars) > 20 and bars[20]["close"] is not None:
                ret_20d = round((float(bars[20]["close"]) / entry_ref - 1.0) * 100.0, 2)
                min_low_20d = min(
                    (float(b["low"]) for b in bars[1:21] if b["low"] is not None),
                    default=None,
                )
            elif len(bars) > 1 and bars[-1]["close"] is not None:
                ret_20d = round((float(bars[-1]["close"]) / entry_ref - 1.0) * 100.0, 2)
                min_low_20d = min(
                    (float(b["low"]) for b in bars[1:] if b["low"] is not None),
                    default=None,
                )

        realized_pnl_pct: float | None = env.get("realized_pnl_pct")
        if realized_pnl_pct is None and exit_price is not None and entry_ref and entry_ref > 0:
            mult = 1.0 if action == "buy" else -1.0
            realized_pnl_pct = round(((float(exit_price) / entry_ref) - 1.0) * 100.0 * mult, 2)
        if realized_pnl_pct is not None:
            closed_pnls.append(float(realized_pnl_pct))

        mark_px = latest_close if latest_close is not None else entry_ref
        distance_to_stop_pct: float | None = None
        if mark_px is not None and mark_px > 0 and stop_px is not None and stop_px > 0:
            if action == "sell":
                distance_to_stop_pct = round((stop_px - mark_px) / mark_px * 100.0, 2)
            else:
                distance_to_stop_pct = round((mark_px - stop_px) / mark_px * 100.0, 2)

        logic_verdict = "pending_horizon"
        eval_ret = (
            realized_pnl_pct
            if realized_pnl_pct is not None
            else (ret_20d if ret_20d is not None else ret_5d)
        )
        if eval_ret is not None:
            if action == "buy":
                ok = eval_ret > 0
            elif action in {"sell", "skip"}:
                ok = eval_ret <= 0
            else:
                ok = eval_ret >= -3.0
            logic_hits.append(ok)
            logic_verdict = "logic_confirmed" if ok else "logic_falsified"

        violations: list[str] = []
        veto_triggered = bool(env.get("veto_triggered_at_entry"))
        fw_status_entry = str(env.get("framework_status_at_entry") or "GREEN_ACTIVE")
        if action == "buy" and veto_triggered:
            veto_violation_count += 1
            violations.append("VIOLATION_BOUGHT_VETOED_STOCK: 违背排雷一票否决硬红线强行买入")
        if action == "buy" and fw_status_entry in {"RED_DORMANT", "RED_SUSPEND"}:
            framework_red_violation_count += 1
            violations.append("VIOLATION_TRADED_RED_KILL_SWITCH: 框架处于红灯休眠期仍违规出手")
        if action == "buy" and stop_px is None:
            violations.append("VIOLATION_MISSING_STOP_LOSS: 买入决策未事前设定止损位")
        if (
            action == "buy"
            and stop_px is not None
            and min_low_20d is not None
            and min_low_20d < stop_px
            and (eval_ret is not None and eval_ret < -12.0)
        ):
            violations.append(
                f"VIOLATION_BREACHED_STOP_LOSS: 盘中最低 {min_low_20d:.2f} 跌破预设止损 {stop_px:.2f} 仍深亏 {eval_ret:.1f}%"
            )
        if violations:
            discipline_violation_count += 1

        pos_pct_f = fac._to_float(position_size_pct)
        single_trade_risk_pct: float | None = None
        if status_val == "OPEN" and pos_pct_f is not None and distance_to_stop_pct is not None:
            single_trade_risk_pct = round(pos_pct_f * max(0.0, distance_to_stop_pct) / 100.0, 2)

        sw1_industry = fac._resolve_stock_sw1_industry(
            conn,
            sym,
            has_ind_member=has_ind_member,
            has_dim_sector_sw1=has_dim_sector_sw1,
            ind_member_cols=ind_member_cols,
        )

        post_exit_20d_ret_pct: float | None = None
        if status_val == "CLOSED" and exit_date and has_bars:
            exit_bars = conn.execute(
                """
                SELECT trade_date, close
                FROM bars_daily_raw
                WHERE symbol = ? AND asset_type = 'stock' AND trade_date >= ?
                ORDER BY trade_date ASC
                LIMIT 22
                """,
                (sym, str(exit_date)),
            ).fetchall()
            exit_ref = (
                float(exit_price)
                if exit_price is not None and float(exit_price) > 0
                else (
                    float(exit_bars[0]["close"])
                    if exit_bars and exit_bars[0]["close"] is not None
                    else None
                )
            )
            if exit_bars and exit_ref and exit_ref > 0:
                target_bar = (
                    exit_bars[20]
                    if len(exit_bars) > 20
                    else (exit_bars[-1] if len(exit_bars) > 1 else None)
                )
                if target_bar is not None and target_bar["close"] is not None:
                    post_exit_20d_ret_pct = round(
                        (float(target_bar["close"]) / exit_ref - 1.0) * 100.0, 2
                    )

        stop_breach_extra_dd_pct: float | None = None
        if (
            action == "buy"
            and stop_px is not None
            and stop_px > 0
            and entry_ref is not None
            and entry_ref > 0
            and min_low_20d is not None
            and min_low_20d < stop_px
            and eval_ret is not None
            and eval_ret < 0.0
        ):
            stop_ret_pct = (stop_px / entry_ref - 1.0) * 100.0
            if eval_ret < stop_ret_pct:
                stop_breach_extra_dd_pct = round(eval_ret - stop_ret_pct, 2)
            else:
                stop_breach_extra_dd_pct = round((min_low_20d / stop_px - 1.0) * 100.0, 2)

        entries.append(
            {
                "entry_id": str(r["entry_id"]),
                "symbol": sym,
                "name": name,
                "sw1_industry": sw1_industry,
                "action": action,
                "trade_date": trade_date,
                "framework_id": r["framework_id"],
                "stop_loss_price": stop_px,
                "target_price": float(target_price) if target_price is not None else None,
                "position_size_pct": (
                    float(position_size_pct) if position_size_pct is not None else None
                ),
                "single_trade_risk_pct": single_trade_risk_pct,
                "planned_price": float(planned) if planned is not None else None,
                "fill_price": float(filled) if filled is not None else None,
                "slippage_bps": slip_bps,
                "latest_close": latest_close,
                "latest_trade_date": latest_trade_date,
                "distance_to_stop_pct": distance_to_stop_pct,
                "status": status_val,
                "exit_date": exit_date,
                "exit_price": float(exit_price) if exit_price is not None else None,
                "realized_pnl_pct": realized_pnl_pct,
                "post_exit_20d_ret_pct": post_exit_20d_ret_pct,
                "stop_breach_extra_dd_pct": stop_breach_extra_dd_pct,
                "lesson_learned": lesson_learned,
                "subsequent_ret_5d_pct": ret_5d,
                "subsequent_ret_20d_pct": ret_20d,
                "logic_verdict": logic_verdict,
                "discipline_violations": violations,
                "discipline_clean": len(violations) == 0,
                "framework_status_at_entry": fw_status_entry,
                "veto_triggered_at_entry": veto_triggered,
                "veto_reasons": env.get("veto_reasons") or [],
                "wiki_era_id": env.get("wiki_era_id"),
                "seven_dim_snapshot": env.get("seven_dim_snapshot") or {},
                "notes": r["notes"] or "",
                "created_at": str(r["created_at"]),
            }
        )

    stats = {
        "total_decisions": len(entries),
        "open_count": open_count,
        "closed_count": closed_count,
        "avg_slippage_bps": round(sum(slippages) / len(slippages), 2) if slippages else None,
        "logic_accuracy_pct": (
            round(sum(1 for x in logic_hits if x) / len(logic_hits) * 100.0, 1)
            if logic_hits
            else None
        ),
        "avg_closed_pnl_pct": (
            round(sum(closed_pnls) / len(closed_pnls), 2) if closed_pnls else None
        ),
        "discipline_violation_count": discipline_violation_count,
        "veto_violation_count": veto_violation_count,
        "framework_red_violation_count": framework_red_violation_count,
    }
    return entries, stats


def _lookup_entry_context(
    conn: sqlite3.Connection, symbol: str, framework_id: str | None, trade_date: str
) -> dict[str, Any]:
    """Pure-stdlib PIT context enrichment (veto status, framework kill-switch status, market regime era)."""
    fac = _facade()
    veto_triggered = False
    veto_reasons: list[str] = []
    if fac._table_exists(conn, "veto_flags_daily"):
        vrow = conn.execute(
            """
            SELECT is_vetoed, veto_reasons_json
            FROM veto_flags_daily
            WHERE symbol = ? AND trade_date <= ?
            ORDER BY trade_date DESC
            LIMIT 1
            """,
            (symbol, trade_date),
        ).fetchone()
        if vrow and int(vrow["is_vetoed"] or 0) == 1:
            veto_triggered = True
            parsed = fac._safe_json_loads(vrow["veto_reasons_json"], [])
            veto_reasons = [str(x) for x in parsed] if isinstance(parsed, list) else [str(parsed)]

    fw_status = "GREEN_ACTIVE"
    if framework_id and fac._table_exists(conn, "framework_backtest_ledgers"):
        frow = conn.execute(
            """
            SELECT oos_cagr, oos_sharpe, oos_max_dd, quant_audit_pass, details_json
            FROM framework_backtest_ledgers
            WHERE framework_id = ?
            ORDER BY as_of_date DESC
            LIMIT 1
            """,
            (framework_id,),
        ).fetchone()
        if frow is not None:
            det = fac._safe_json_loads(frow["details_json"], {})
            is_dd = (
                (det.get("is_metrics") or {}).get("max_dd_pct") if isinstance(det, dict) else None
            )
            light, _, _ = fac._compute_decay_light(
                oos_cagr=frow["oos_cagr"],
                oos_sharpe=frow["oos_sharpe"],
                oos_max_dd=frow["oos_max_dd"],
                is_max_dd=float(is_dd) if is_dd is not None else None,
                audit_ok=bool(frow["quant_audit_pass"]),
            )
            if light == "RED_SUSPEND":
                fw_status = "RED_DORMANT"
            elif light == "YELLOW_DECAY_WATCH":
                fw_status = "YELLOW_WATCH"

    wiki_era_id: str | None = None
    seven_dim: dict[str, Any] = {}
    if fac._table_exists(conn, "market_regime_daily"):
        reg = conn.execute(
            "SELECT trade_date, regime_label, trend_score, bubble_temp_score FROM market_regime_daily WHERE trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            (trade_date,),
        ).fetchone()
        if reg is not None:
            wiki_era_id = f"{reg['regime_label']}@{reg['trade_date']}"
            seven_dim["market_regime"] = {
                "regime_label": reg["regime_label"],
                "trend_score": reg["trend_score"],
                "bubble_temp_score": reg["bubble_temp_score"],
            }
    if fac._table_exists(conn, "bars_daily_raw"):
        brow = conn.execute(
            "SELECT trade_date, close FROM bars_daily_raw WHERE symbol = ? AND asset_type = 'stock' AND trade_date <= ? ORDER BY trade_date DESC LIMIT 1",
            (symbol, trade_date),
        ).fetchone()
        if brow is not None:
            seven_dim["pit_reference_close"] = brow["close"]
            seven_dim["pit_reference_date"] = brow["trade_date"]

    return {
        "veto_triggered_at_entry": veto_triggered,
        "veto_reasons": veto_reasons,
        "framework_status_at_entry": fw_status,
        "wiki_era_id": wiki_era_id,
        "seven_dim_snapshot": seven_dim,
    }
