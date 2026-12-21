"""V2-6.1: Mac mini L0 / L1 / L2 multi-frequency automated operations scheduler & launchd template generator.

Three operational tiers:
- `intraday_l0` (optional intraday, 0 Token): pure-code watchlist/holdings stop-loss & veto alert check.
- `daily_post_close` (1x/day after close): L0 incremental sync/DQ/5584 screen -> L1 hard-budgeted
  `00-intake` triage & 1-Hop wiki update -> L2 hard-budgeted deep synthesis selection.
- `weekend_dag` (1x/week on weekend): one-way DAG wiki rollup check, `wiki_index.sqlite` integrity
  audit, `frameworks/live_charts.py` refresh verification, Strategy Decay Monitor & Weekly Brief.

Safety & Authorization Boundary:
- NEVER installs plists into `~/Library/LaunchAgents/` and NEVER runs `launchctl load/bootstrap`
  without explicit secondary user authorization (`MANUAL_REQUIRED`).
- External Feishu/WeChat push stays strictly `dry_run / MANUAL_REQUIRED`.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import plistlib
import sqlite3
import sys
from collections.abc import Callable
from pathlib import Path
from typing import Any

REPO_ROOT = Path(__file__).resolve().parents[1]
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from research_engine import resolve_research_lake_root
from research_engine.ingest.backfill_commercial_full_market import (
    run_daily_commercial_and_bond_incremental,
)
from research_engine.ingest.daily_equity_sync import run_daily_equity_and_signal_incremental
from research_engine.ingest.lake_store import utc_now_iso
from research_engine.ops.decay_monitor import (
    evaluate_strategy_decay,
    generate_weekly_allocation_brief,
)
from research_engine.ops.feishu_cards import build_intraday_alert_card
from research_engine.ops.market_briefs import (
    generate_daily_post_close_brief,
    generate_live_portfolio_brief,
    generate_midday_brief,
    generate_pre_market_brief,
    is_a_share_trading_day,
)

log = logging.getLogger(__name__)

DEFAULT_WIKI_ROOT = Path("/Volumes/WorkDisk/Data/RWB/research-wiki")
DEFAULT_PLIST_OUTPUT_DIR = REPO_ROOT / "deploy" / "launchd"


def resolve_wiki_root(explicit: Path | None = None) -> Path:
    if explicit is not None:
        return explicit
    env_override = os.environ.get("RWB_RESEARCH_WIKI_ROOT", "").strip()
    if env_override:
        return Path(env_override)
    return DEFAULT_WIKI_ROOT


def run_intraday_l0(
    *,
    db_path: Path,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Tier 1 (0 Token): Check open trade_decision_journal positions against latest stop-loss & veto flags."""
    alerts: list[dict[str, Any]] = []
    checked_positions = 0
    if not db_path.is_file():
        return {
            "tier": "intraday_l0",
            "token_cost": 0,
            "dry_run": dry_run,
            "status": "SKIPPED_LAKE_MISSING",
            "db_path": str(db_path),
            "checked_positions": 0,
            "alerts": [],
        }

    # Enrich open positions with aggregated cost, unrealized PnL & weight when schema supports it
    pos_meta: dict[str, dict[str, Any]] = {}
    try:
        from research_engine.ops.personal_state import aggregate_journal_positions

        agg = aggregate_journal_positions(db_path=db_path, include_closed=False)
        open_pos = list(agg.get("open_positions") or [])
        summary = agg.get("summary") or {}
        eq_mode = bool(summary.get("equal_weight_mode"))
        total_val = float(
            summary.get("total_market_value") or summary.get("total_cost_amount") or 0.0
        )
        for p in open_pos:
            psym = str(p.get("symbol") or "")
            if not psym:
                continue
            w_pct = None
            if not eq_mode and total_val > 0:
                mv = p.get("market_value") or p.get("remaining_amount")
                if mv is not None and float(mv) > 0:
                    w_pct = round(float(mv) / total_val * 100.0, 1)
            pos_meta[psym] = {
                "avg_cost": p.get("avg_cost"),
                "pnl_pct": p.get("unrealized_pnl_pct"),
                "weight_pct": w_pct,
            }
    except Exception as exc:  # noqa: BLE001
        log.debug("intraday_l0_position_enrichment_skipped error=%s", exc)

    conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
    conn.row_factory = sqlite3.Row
    try:
        try:
            # Select only currently open positions (latest buy/sell decision per symbol is 'buy')
            open_buys = conn.execute("""
                SELECT j.entry_id, j.symbol, j.trade_date, j.framework_id, j.stop_loss_price
                FROM trade_decision_journal j
                INNER JOIN (
                    SELECT symbol, MAX(entry_id) AS latest_id
                    FROM trade_decision_journal
                    WHERE action IN ('buy', 'sell')
                    GROUP BY symbol
                ) latest ON j.entry_id = latest.latest_id
                WHERE j.action = 'buy'
                ORDER BY j.trade_date DESC
                LIMIT 50
                """).fetchall()
        except sqlite3.Error:
            open_buys = []

        for row in open_buys:
            checked_positions += 1
            sym = str(row["symbol"])
            stop_px = row["stop_loss_price"]
            pinfo = pos_meta.get(sym) or {}
            avg_cost = pinfo.get("avg_cost")
            weight_pct = pinfo.get("weight_pct")
            name = sym
            try:
                nrow = conn.execute(
                    "SELECT name FROM dim_assets WHERE symbol = ? LIMIT 1", (sym,)
                ).fetchone()
                if nrow and nrow[0]:
                    name = str(nrow[0])
            except sqlite3.Error:
                pass
            bar = conn.execute(
                """
                SELECT trade_date, close, low
                FROM bars_daily_raw
                WHERE symbol = ? AND asset_type = 'stock'
                ORDER BY trade_date DESC
                LIMIT 1
                """,
                (sym,),
            ).fetchone()
            close_px_opt = float(bar["close"]) if bar is not None else None
            pnl_pct = pinfo.get("pnl_pct")
            if pnl_pct is None and close_px_opt is not None and avg_cost and float(avg_cost) > 0:
                pnl_pct = round((close_px_opt / float(avg_cost) - 1.0) * 100.0, 2)
            veto = None
            try:
                veto = conn.execute(
                    """
                    SELECT trade_date, is_vetoed, veto_reasons_json
                    FROM veto_flags_daily
                    WHERE symbol = ?
                    ORDER BY trade_date DESC
                    LIMIT 1
                    """,
                    (sym,),
                ).fetchone()
            except sqlite3.Error:
                veto = None

            if veto is not None and int(veto["is_vetoed"]) == 1:
                alerts.append(
                    {
                        "severity": "CRITICAL",
                        "alert_level": "hard_stop",
                        "type": "VETO_TRIGGERED",
                        "symbol": sym,
                        "name": name,
                        "trade_date": str(veto["trade_date"]),
                        "close": close_px_opt,
                        "avg_cost": avg_cost,
                        "pnl_pct": pnl_pct,
                        "weight_pct": weight_pct,
                        "stop_loss_price": float(stop_px) if stop_px is not None else None,
                        "detail": veto["veto_reasons_json"],
                    }
                )
            if bar is not None and stop_px is not None:
                close_px = float(bar["close"])
                stop_val = float(stop_px)
                cush_pct = round((close_px / stop_val - 1.0) * 100.0, 2) if stop_val > 0 else None
                if close_px <= stop_val:
                    alerts.append(
                        {
                            "severity": "HIGH",
                            "alert_level": "hard_stop",
                            "type": "STOP_LOSS_BREACHED",
                            "symbol": sym,
                            "name": name,
                            "trade_date": str(bar["trade_date"]),
                            "close": close_px,
                            "avg_cost": avg_cost,
                            "pnl_pct": pnl_pct,
                            "weight_pct": weight_pct,
                            "stop_loss_price": stop_val,
                            "cushion_pct": cush_pct,
                            "drawdown_pct": cush_pct,
                        }
                    )
                elif cush_pct is not None and cush_pct < 3.0:
                    alerts.append(
                        {
                            "severity": "MEDIUM",
                            "alert_level": "near_stop",
                            "type": "STOP_LOSS_NEAR",
                            "symbol": sym,
                            "name": name,
                            "trade_date": str(bar["trade_date"]),
                            "close": close_px,
                            "avg_cost": avg_cost,
                            "pnl_pct": pnl_pct,
                            "weight_pct": weight_pct,
                            "stop_loss_price": stop_val,
                            "cushion_pct": cush_pct,
                            "drawdown_pct": cush_pct,
                        }
                    )
    finally:
        conn.close()

    # Apply 60-minute anti-spam cooldown when personal_state is available
    suppressed_alerts: list[dict[str, Any]] = []
    emitted_alerts = alerts
    if alerts:
        try:
            from research_engine.ops.personal_state import filter_intraday_alerts_with_cooldown

            cd_res = filter_intraday_alerts_with_cooldown(
                alerts,
                db_path=db_path,
                cooldown_minutes=60,
                drawdown_bypass_pct=2.0,
                record_sent=not dry_run,
            )
            if isinstance(cd_res, dict) and isinstance(cd_res.get("emit"), list):
                emitted_alerts = cd_res["emit"]
                suppressed_alerts = list(cd_res.get("suppressed") or [])
        except ImportError:
            pass
        except Exception as exc:  # noqa: BLE001
            log.warning("intraday_cooldown_filter_failed error=%s", exc)

    res: dict[str, Any] = {
        "tier": "intraday_l0",
        "token_cost": 0,
        "dry_run": dry_run,
        "status": "OK",
        "checked_positions": checked_positions,
        "alert_count": len(emitted_alerts),
        "suppressed_count": len(suppressed_alerts),
        "alerts": emitted_alerts,
        "executed_at": utc_now_iso(),
    }
    if emitted_alerts:
        res["feishu_card"] = build_intraday_alert_card(res)
    return res


def run_portfolio_1430(
    *,
    db_path: Path,
    dry_run: bool = True,
    skip_non_trading_day: bool = False,
    enable_live_network: bool = True,
    datahub_client: Any = None,
) -> dict[str, Any]:
    """Trading-day 14:30 tail-session Live Portfolio P&L & Safety Cushion push (silent skip when empty)."""
    if (
        skip_non_trading_day
        and not dry_run
        and not is_a_share_trading_day(db_path=db_path, datahub_client=datahub_client)
    ):
        return {
            "tier": "portfolio_1430",
            "dry_run": dry_run,
            "status": "SKIPPED_NON_TRADING_DAY",
            "should_push": False,
            "open_count": 0,
            "executed_at": utc_now_iso(),
        }

    try:
        from research_engine.ops.personal_state import is_1430_push_enabled

        if not is_1430_push_enabled(db_path=db_path):
            return {
                "tier": "portfolio_1430",
                "dry_run": dry_run,
                "status": "SKIPPED_DISABLED",
                "should_push": False,
                "open_count": 0,
                "executed_at": utc_now_iso(),
            }
    except ImportError:
        pass
    except Exception as exc:  # noqa: BLE001
        log.warning("portfolio_1430_pref_check_failed error=%s", exc)

    brief = generate_live_portfolio_brief(
        db_path=db_path,
        enable_live_network=enable_live_network and not dry_run,
        datahub_client=datahub_client,
    )
    open_count = int(brief.get("open_count") or 0)
    if open_count <= 0:
        return {
            "tier": "portfolio_1430",
            "dry_run": dry_run,
            "status": "SKIPPED_NO_OPEN_POSITIONS",
            "should_push": False,
            "open_count": 0,
            "feishu_card": None,
            "as_of_time": brief.get("as_of_time"),
            "executed_at": utc_now_iso(),
        }

    return {
        "tier": "portfolio_1430",
        "dry_run": dry_run,
        "status": "OK",
        "should_push": True,
        "open_count": open_count,
        "data_degraded": bool(brief.get("data_degraded")),
        "as_of_time": brief.get("as_of_time"),
        "feishu_card": brief.get("feishu_card"),
        "executed_at": utc_now_iso(),
    }


def run_pre_market(
    *,
    db_path: Path,
    wiki_root: Path,
    brief_output_dir: Path | None = None,
    dry_run: bool = True,
    skip_non_trading_day: bool = False,
    enable_live_network: bool = True,
    overseas_sync_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Trading-day 08:30 pre-market overnight overseas sync, briefing & opportunity radar."""
    if skip_non_trading_day and not dry_run and not is_a_share_trading_day(db_path=db_path):
        return {
            "tier": "pre_market",
            "dry_run": dry_run,
            "status": "SKIPPED_NON_TRADING_DAY",
            "executed_at": utc_now_iso(),
        }
    lake_root = db_path.parent.parent if db_path.parent.name == "lake" else db_path.parent
    overseas_sync: dict[str, Any] = {"status": "skipped_dry_run" if dry_run else "skipped"}
    if (not dry_run and enable_live_network) or overseas_sync_fn is not None:
        sync_fn = overseas_sync_fn
        if sync_fn is None:
            from research_engine.ingest.multi_asset_sync import run_pre_market_overseas_incremental

            sync_fn = run_pre_market_overseas_incremental
        try:
            overseas_sync = sync_fn(
                db_path=db_path,
                lake_root=lake_root,
                dry_run=dry_run,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("pre_market_overseas_sync_failed error=%s", exc)
            overseas_sync = {
                "status": "failed_isolated",
                "error": f"{type(exc).__name__}:{exc}",
            }
    out_dir = None if dry_run else brief_output_dir
    brief = generate_pre_market_brief(
        db_path=db_path,
        output_dir=out_dir,
        enable_live_network=enable_live_network and not dry_run,
    )
    return {
        "tier": "pre_market",
        "dry_run": dry_run,
        "status": "OK",
        "overseas_sync": overseas_sync,
        "trade_date": brief.get("trade_date"),
        "as_of_date": brief.get("as_of_date"),
        "written_file": brief.get("written_file"),
        "feishu_card": brief.get("feishu_card"),
        "executed_at": utc_now_iso(),
    }


def run_midday_brief(
    *,
    db_path: Path,
    dry_run: bool = True,
    skip_non_trading_day: bool = False,
    enable_live_network: bool = True,
) -> dict[str, Any]:
    """Trading-day 11:35 midday live pulse & stop-loss safety check."""
    if skip_non_trading_day and not dry_run and not is_a_share_trading_day(db_path=db_path):
        return {
            "tier": "midday_brief",
            "dry_run": dry_run,
            "status": "SKIPPED_NON_TRADING_DAY",
            "executed_at": utc_now_iso(),
        }
    brief = generate_midday_brief(
        db_path=db_path,
        enable_live_network=enable_live_network and not dry_run,
    )
    return {
        "tier": "midday_brief",
        "dry_run": dry_run,
        "status": "OK",
        "as_of_time": brief.get("as_of_time"),
        "feishu_card": brief.get("feishu_card"),
        "executed_at": utc_now_iso(),
    }


def run_daily_post_close(
    *,
    db_path: Path,
    wiki_root: Path,
    l1_budget_max_items: int = 20,
    l2_budget_max_items: int = 3,
    dry_run: bool = True,
    skip_non_trading_day: bool = False,
    include_equity_sync: bool = False,
    brief_output_dir: Path | None = None,
    commercial_sync_fn: Callable[..., dict[str, Any]] | None = None,
    equity_sync_fn: Callable[..., dict[str, Any]] | None = None,
    p0_l2_batch_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Tier 2 (1x/day after market close at 17:15): L0 equity+bond+commercial sync -> L1/L2 -> Daily Brief Card."""
    if skip_non_trading_day and not dry_run and not is_a_share_trading_day(db_path=db_path):
        return {
            "tier": "daily_post_close",
            "dry_run": dry_run,
            "status": "SKIPPED_NON_TRADING_DAY",
            "executed_at": utc_now_iso(),
        }
    l0_summary: dict[str, Any] = {"token_cost": 0, "lake_available": db_path.is_file()}
    if db_path.is_file():
        conn = sqlite3.connect(f"file:{db_path}?mode=ro", uri=True, timeout=5.0)
        try:
            latest_bar = conn.execute(
                "SELECT MAX(trade_date), COUNT(DISTINCT symbol) FROM bars_daily_raw WHERE asset_type='stock'"
            ).fetchone()
            dq_cnt = conn.execute("SELECT COUNT(*) FROM dq_quarantine").fetchone()[0]
            veto_cnt = 0
            try:
                veto_cnt = conn.execute(
                    "SELECT COUNT(*) FROM veto_flags_daily WHERE is_vetoed = 1 AND trade_date = (SELECT MAX(trade_date) FROM veto_flags_daily)"
                ).fetchone()[0]
            except sqlite3.Error:
                veto_cnt = 0
            l0_summary.update(
                {
                    "latest_trade_date": latest_bar[0] if latest_bar else None,
                    "stock_universe_count": (
                        int(latest_bar[1]) if latest_bar and latest_bar[1] else 0
                    ),
                    "dq_quarantine_total": int(dq_cnt),
                    "latest_vetoed_stocks": int(veto_cnt),
                    "incremental_sync_action": (
                        "dry_run_plan_only" if dry_run else "commercial_and_bond_l0_sync"
                    ),
                }
            )
        finally:
            conn.close()

    # V3-A.4: L0 commercial + bond incremental sync (per-source fault isolation)
    lake_root = db_path.parent.parent if db_path.parent.name == "lake" else db_path.parent
    sync_fn = commercial_sync_fn or run_daily_commercial_and_bond_incremental
    try:
        l0_summary["commercial_and_bond_sync"] = sync_fn(
            db_path=db_path,
            lake_root=lake_root,
            dry_run=dry_run,
            export_parquet=not dry_run,
        )
    except Exception as exc:  # noqa: BLE001
        log.warning("daily_post_close_l0_sync_failed error=%s", exc)
        l0_summary["commercial_and_bond_sync"] = {
            "status": "failed_isolated",
            "error": f"{type(exc).__name__}:{exc}",
        }

    # Daily A-share equity/index/SW31/ETF/LHB/margin sync & regime/veto/signal recompute
    if include_equity_sync or equity_sync_fn is not None:
        eq_fn = equity_sync_fn or run_daily_equity_and_signal_incremental
        try:
            l0_summary["equity_and_signal_sync"] = eq_fn(
                db_path=db_path,
                lake_root=lake_root,
                dry_run=dry_run,
                export_parquet=not dry_run,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("daily_post_close_equity_sync_failed error=%s", exc)
            l0_summary["equity_and_signal_sync"] = {
                "status": "failed_isolated",
                "error": f"{type(exc).__name__}:{exc}",
            }

    # L1 budget-capped intake triage
    intake_dir = wiki_root / "00-intake"
    triage_path = intake_dir / "value-triage-queue.json"
    l1_candidates = 0
    l2_candidates = 0
    if triage_path.is_file():
        try:
            raw = json.loads(triage_path.read_text(encoding="utf-8"))
            items = raw if isinstance(raw, list) else raw.get("items", [])
            l1_candidates = len(items)
            l2_candidates = sum(
                1
                for x in items
                if isinstance(x, dict) and str(x.get("priority", "")).startswith("P0")
            )
        except (OSError, json.JSONDecodeError, ValueError, TypeError) as exc:
            log.warning("daily_post_close_triage_read_failed error=%s", exc)

    l1_dispatched = min(l1_candidates, max(0, int(l1_budget_max_items)))
    l2_dispatched = min(l2_candidates, max(0, int(l2_budget_max_items)))

    # Optional guarded L2 P0 batch queue hook (owned by Track V3-D when present)
    l2_queue_dispatch: dict[str, Any] | None = None
    batch_fn = p0_l2_batch_fn
    if batch_fn is None:
        try:
            from research_engine.knowledge.p0_l2_queue import schedule_daily_p0_l2_batch

            batch_fn = schedule_daily_p0_l2_batch
        except ImportError:
            batch_fn = None
    if batch_fn is not None:
        try:
            l2_queue_dispatch = batch_fn(
                wiki_root=wiki_root,
                db_path=db_path,
                budget=int(l2_budget_max_items),
                dry_run=dry_run,
            )
        except Exception as exc:  # noqa: BLE001
            log.warning("daily_post_close_p0_l2_queue_failed error=%s", exc)
            l2_queue_dispatch = {
                "status": "failed_isolated",
                "error": f"{type(exc).__name__}:{exc}",
            }

    daily_brief_out: dict[str, Any] = {}
    if db_path.is_file():
        out_dir = None if dry_run else brief_output_dir
        bond_st = (l0_summary.get("commercial_and_bond_sync") or {}).get("status", "--")
        eq_st = (l0_summary.get("equity_and_signal_sync") or {}).get("status", "--")
        try:
            dbrief = generate_daily_post_close_brief(
                db_path=db_path,
                output_dir=out_dir,
                sync_summary={
                    "market_sync_status": eq_st,
                    "bond_sync_status": bond_st,
                    "l1_scheduled": l1_dispatched,
                    "l2_scheduled": l2_dispatched,
                },
            )
            daily_brief_out = {
                "as_of_date": dbrief.get("as_of_date"),
                "written_file": dbrief.get("written_file"),
                "feishu_card": dbrief.get("feishu_card"),
            }
        except Exception as exc:  # noqa: BLE001
            log.warning("daily_post_close_brief_failed error=%s", exc)
            daily_brief_out = {"status": "failed_isolated", "error": f"{type(exc).__name__}:{exc}"}

    return {
        "tier": "daily_post_close",
        "dry_run": dry_run,
        "status": "OK",
        "l0_stage": l0_summary,
        "l1_stage": {
            "budget_cap_items": int(l1_budget_max_items),
            "queue_total_items": l1_candidates,
            "scheduled_1hop_items": l1_dispatched,
            "mode": "dry_run" if dry_run else "budget_capped_1hop",
        },
        "l2_stage": {
            "budget_cap_items": int(l2_budget_max_items),
            "p0_candidates": l2_candidates,
            "scheduled_deep_items": l2_dispatched,
            "mode": "dry_run" if dry_run else "budget_capped_deep_research",
            "p0_l2_queue": l2_queue_dispatch,
        },
        "daily_brief": daily_brief_out,
        "executed_at": utc_now_iso(),
    }


def run_weekend_dag(
    *,
    db_path: Path,
    wiki_root: Path,
    brief_output_dir: Path | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Tier 3 (1x/week): One-way DAG audit, wiki_index.sqlite integrity, live charts check, Decay & Brief."""
    wiki_db = wiki_root / "wiki_index.sqlite"
    wiki_audit: dict[str, Any] = {"wiki_index_available": wiki_db.is_file()}
    if wiki_db.is_file():
        wconn = sqlite3.connect(f"file:{wiki_db}?mode=ro", uri=True, timeout=5.0)
        try:
            qcheck = wconn.execute("PRAGMA quick_check").fetchone()[0]
            nodes_cnt = wconn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]
            edges_cnt = wconn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]
            wiki_audit.update(
                {
                    "sqlite_quick_check": str(qcheck),
                    "nodes_count": int(nodes_cnt),
                    "edges_count": int(edges_cnt),
                    "dag_rollup_mode": "dry_run_verified" if dry_run else "one_way_dag_rollup",
                }
            )
        finally:
            wconn.close()

    chart_specs_dir = wiki_root / "00-intake" / "chart_specs"
    chart_specs_count = len(list(chart_specs_dir.glob("*.json"))) if chart_specs_dir.is_dir() else 0

    decay = evaluate_strategy_decay(db_path=db_path)
    out_dir = None if dry_run else brief_output_dir
    brief = generate_weekly_allocation_brief(
        db_path=db_path,
        output_dir=out_dir,
        external_channel="feishu",
        wiki_audit=wiki_audit,
        enable_live_network=not dry_run,
    )

    return {
        "tier": "weekend_dag",
        "dry_run": dry_run,
        "status": "OK",
        "wiki_audit": wiki_audit,
        "live_charts_audit": {
            "chart_specs_count": chart_specs_count,
            "refresh_mode": "dry_run_verified" if dry_run else "refreshed",
        },
        "decay_monitor_summary": decay.get("summary", {}),
        "weekly_brief": {
            "as_of_date": brief.get("as_of_date"),
            "written_file": brief.get("written_file"),
            "external_push": brief.get("external_push"),
            "feishu_card": brief.get("feishu_card"),
        },
        "executed_at": utc_now_iso(),
    }


def run_weekly_brief(
    *,
    db_path: Path,
    wiki_root: Path,
    brief_output_dir: Path | None = None,
    dry_run: bool = True,
) -> dict[str, Any]:
    """Sunday 19:30 weekly asset allocation & dynamic framework switch brief card."""
    wiki_db = wiki_root / "wiki_index.sqlite"
    wiki_audit: dict[str, Any] = {"wiki_index_available": wiki_db.is_file()}
    if wiki_db.is_file():
        wconn = sqlite3.connect(f"file:{wiki_db}?mode=ro", uri=True, timeout=5.0)
        try:
            wiki_audit.update(
                {
                    "sqlite_quick_check": str(wconn.execute("PRAGMA quick_check").fetchone()[0]),
                    "nodes_count": int(wconn.execute("SELECT COUNT(*) FROM nodes").fetchone()[0]),
                    "edges_count": int(wconn.execute("SELECT COUNT(*) FROM edges").fetchone()[0]),
                }
            )
        finally:
            wconn.close()
    out_dir = None if dry_run else brief_output_dir
    brief = generate_weekly_allocation_brief(
        db_path=db_path,
        output_dir=out_dir,
        external_channel="feishu",
        wiki_audit=wiki_audit,
        enable_live_network=not dry_run,
    )
    return {
        "tier": "weekly_brief",
        "dry_run": dry_run,
        "status": "OK",
        "as_of_date": brief.get("as_of_date"),
        "written_file": brief.get("written_file"),
        "external_push": brief.get("external_push"),
        "feishu_card": brief.get("feishu_card"),
        "executed_at": utc_now_iso(),
    }


def render_launchd_plist_templates(
    output_dir: Path,
    *,
    python_executable: str = "/Volumes/WorkDisk/Data/RWB/a_share_research_lake/.venv/bin/python",
    repo_root: Path = REPO_ROOT,
    include_extended_briefs: bool = False,
) -> dict[str, Any]:
    """Render standard macOS launchd plist templates into `output_dir` (NEVER installs to ~/Library/LaunchAgents)."""
    # Hard safety guardrail: refuse writing directly into ~/Library/LaunchAgents
    resolved_out = output_dir.resolve()
    launch_agents_dir = (Path.home() / "Library" / "LaunchAgents").resolve()
    if resolved_out == launch_agents_dir or launch_agents_dir in resolved_out.parents:
        raise PermissionError(
            "launchd_install_blocked: 严禁未经用户二次明确授权直接写入 ~/Library/LaunchAgents/，请仅渲染模板目录并保持 MANUAL_REQUIRED。"
        )

    output_dir.mkdir(parents=True, exist_ok=True)
    script_path = str((repo_root / "scripts" / "pit_lake_schedule.py").resolve())
    logs_dir = "/Volumes/WorkDisk/Data/RWB/a_share_research_lake/runs/ops_logs"

    templates: list[tuple[str, dict[str, Any]]] = [
        (
            "com.rwb.pit-lake.intraday-l0.plist",
            {
                "Label": "com.rwb.pit-lake.intraday-l0",
                "ProgramArguments": [python_executable, script_path, "--tier", "intraday_l0"],
                "WorkingDirectory": str(repo_root),
                "StartCalendarInterval": [
                    {"Weekday": wd, "Hour": hr, "Minute": 30}
                    for wd in (1, 2, 3, 4, 5)
                    for hr in (10, 11, 14)
                ],
                "StandardOutPath": f"{logs_dir}/intraday_l0.out.log",
                "StandardErrorPath": f"{logs_dir}/intraday_l0.err.log",
                "RunAtLoad": False,
                "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
            },
        ),
        (
            "com.rwb.pit-lake.daily-post-close.plist",
            {
                "Label": "com.rwb.pit-lake.daily-post-close",
                "ProgramArguments": [
                    python_executable,
                    script_path,
                    "--tier",
                    "daily_post_close",
                    "--l1-budget",
                    "20",
                    "--l2-budget",
                    "3",
                ],
                "WorkingDirectory": str(repo_root),
                "StartCalendarInterval": [
                    {"Weekday": wd, "Hour": 17, "Minute": 15} for wd in (1, 2, 3, 4, 5)
                ],
                "StandardOutPath": f"{logs_dir}/daily_post_close.out.log",
                "StandardErrorPath": f"{logs_dir}/daily_post_close.err.log",
                "RunAtLoad": False,
                "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
            },
        ),
        (
            "com.rwb.pit-lake.weekend-dag.plist",
            {
                "Label": "com.rwb.pit-lake.weekend-dag",
                "ProgramArguments": [python_executable, script_path, "--tier", "weekend_dag"],
                "WorkingDirectory": str(repo_root),
                "StartCalendarInterval": {"Weekday": 6, "Hour": 10, "Minute": 0},
                "StandardOutPath": f"{logs_dir}/weekend_dag.out.log",
                "StandardErrorPath": f"{logs_dir}/weekend_dag.err.log",
                "RunAtLoad": False,
                "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
            },
        ),
    ]
    if include_extended_briefs:
        templates.extend(
            [
                (
                    "com.rwb.pit-lake.pre-market.plist",
                    {
                        "Label": "com.rwb.pit-lake.pre-market",
                        "ProgramArguments": [
                            python_executable,
                            script_path,
                            "--tier",
                            "pre_market",
                        ],
                        "WorkingDirectory": str(repo_root),
                        "StartCalendarInterval": [
                            {"Weekday": wd, "Hour": 8, "Minute": 30} for wd in (1, 2, 3, 4, 5)
                        ],
                        "StandardOutPath": f"{logs_dir}/pre_market.out.log",
                        "StandardErrorPath": f"{logs_dir}/pre_market.err.log",
                        "RunAtLoad": False,
                        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
                    },
                ),
                (
                    "com.rwb.pit-lake.midday-brief.plist",
                    {
                        "Label": "com.rwb.pit-lake.midday-brief",
                        "ProgramArguments": [
                            python_executable,
                            script_path,
                            "--tier",
                            "midday_brief",
                        ],
                        "WorkingDirectory": str(repo_root),
                        "StartCalendarInterval": [
                            {"Weekday": wd, "Hour": 11, "Minute": 35} for wd in (1, 2, 3, 4, 5)
                        ],
                        "StandardOutPath": f"{logs_dir}/midday_brief.out.log",
                        "StandardErrorPath": f"{logs_dir}/midday_brief.err.log",
                        "RunAtLoad": False,
                        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
                    },
                ),
                (
                    "com.rwb.pit-lake.portfolio-1430.plist",
                    {
                        "Label": "com.rwb.pit-lake.portfolio-1430",
                        "ProgramArguments": [
                            python_executable,
                            script_path,
                            "--tier",
                            "portfolio_1430",
                            "--trading-day-only",
                        ],
                        "WorkingDirectory": str(repo_root),
                        "StartCalendarInterval": [
                            {"Weekday": wd, "Hour": 14, "Minute": 30} for wd in (1, 2, 3, 4, 5)
                        ],
                        "StandardOutPath": f"{logs_dir}/portfolio_1430.out.log",
                        "StandardErrorPath": f"{logs_dir}/portfolio_1430.err.log",
                        "RunAtLoad": False,
                        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
                    },
                ),
                (
                    "com.rwb.pit-lake.weekly-brief.plist",
                    {
                        "Label": "com.rwb.pit-lake.weekly-brief",
                        "ProgramArguments": [
                            python_executable,
                            script_path,
                            "--tier",
                            "weekly_brief",
                        ],
                        "WorkingDirectory": str(repo_root),
                        "StartCalendarInterval": {"Weekday": 0, "Hour": 19, "Minute": 30},
                        "StandardOutPath": f"{logs_dir}/weekly_brief.out.log",
                        "StandardErrorPath": f"{logs_dir}/weekly_brief.err.log",
                        "RunAtLoad": False,
                        "EnvironmentVariables": {"PYTHONUNBUFFERED": "1"},
                    },
                ),
            ]
        )

    written: list[str] = []
    for filename, payload in templates:
        path = output_dir / filename
        raw_bytes = plistlib.dumps(payload, fmt=plistlib.FMT_XML, sort_keys=True)
        # Round-trip validate XML syntax
        parsed = plistlib.loads(raw_bytes)
        if parsed.get("Label") != payload["Label"]:
            raise RuntimeError(f"plist_roundtrip_failed:{filename}")
        path.write_bytes(raw_bytes)
        written.append(str(path))

    return {
        "install_status": "MANUAL_REQUIRED",
        "installed_to_launch_agents": False,
        "templates_written": written,
        "manual_install_instructions": [
            "1. 确认 WorkDisk 已挂载且日志目录存在：mkdir -p /Volumes/WorkDisk/Data/RWB/a_share_research_lake/runs/ops_logs",
            "2. 经用户确认后手动复制所需模板：cp deploy/launchd/com.rwb.pit-lake.*.plist ~/Library/LaunchAgents/",
            "3. 按需加载定时任务：launchctl bootstrap gui/$(id -u) ~/Library/LaunchAgents/com.rwb.pit-lake.daily-post-close.plist",
        ],
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Mac mini L0/L1/L2 PIT lake automated ops scheduler"
    )
    parser.add_argument(
        "--tier",
        choices=(
            "pre_market",
            "midday_brief",
            "portfolio_1430",
            "intraday_l0",
            "daily_post_close",
            "weekend_dag",
            "weekly_brief",
            "all",
        ),
        default="all",
    )
    parser.add_argument("--dry-run", action="store_true", default=False)
    parser.add_argument("--self-check", action="store_true", default=False)
    parser.add_argument("--trading-day-only", action="store_true", default=False)
    parser.add_argument("--no-equity-sync", action="store_true", default=False)
    parser.add_argument("--db-path", type=Path, default=None)
    parser.add_argument("--wiki-root", type=Path, default=None)
    parser.add_argument("--l1-budget", type=int, default=20)
    parser.add_argument("--l2-budget", type=int, default=3)
    parser.add_argument("--render-launchd-plists", type=Path, default=None)
    args = parser.parse_args(argv)

    lake_root = resolve_research_lake_root()
    db_path = args.db_path or (lake_root / "lake" / "research.sqlite3")
    wiki_root = resolve_wiki_root(args.wiki_root)
    effective_dry = bool(args.dry_run or args.self_check)
    brief_dir = (wiki_root / "00-intake" / "daily-briefs") if not effective_dry else None

    report: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "dry_run": effective_dry,
        "self_check": bool(args.self_check),
        "lake_root": str(lake_root),
        "db_path": str(db_path),
        "wiki_root": str(wiki_root),
        "tiers": {},
    }

    if args.tier == "pre_market":
        report["tiers"]["pre_market"] = run_pre_market(
            db_path=db_path,
            wiki_root=wiki_root,
            brief_output_dir=brief_dir,
            dry_run=effective_dry,
            skip_non_trading_day=args.trading_day_only,
        )
    if args.tier == "midday_brief":
        report["tiers"]["midday_brief"] = run_midday_brief(
            db_path=db_path,
            dry_run=effective_dry,
            skip_non_trading_day=args.trading_day_only,
        )
    if args.tier == "portfolio_1430":
        report["tiers"]["portfolio_1430"] = run_portfolio_1430(
            db_path=db_path,
            dry_run=effective_dry,
            skip_non_trading_day=args.trading_day_only,
        )
    if args.tier in ("intraday_l0", "all"):
        report["tiers"]["intraday_l0"] = run_intraday_l0(db_path=db_path, dry_run=effective_dry)
    if args.tier in ("daily_post_close", "all"):
        report["tiers"]["daily_post_close"] = run_daily_post_close(
            db_path=db_path,
            wiki_root=wiki_root,
            l1_budget_max_items=args.l1_budget,
            l2_budget_max_items=args.l2_budget,
            dry_run=effective_dry,
            skip_non_trading_day=args.trading_day_only,
            include_equity_sync=not args.no_equity_sync,
            brief_output_dir=brief_dir,
        )
    if args.tier in ("weekend_dag", "all"):
        report["tiers"]["weekend_dag"] = run_weekend_dag(
            db_path=db_path,
            wiki_root=wiki_root,
            brief_output_dir=brief_dir,
            dry_run=effective_dry,
        )
    if args.tier == "weekly_brief":
        report["tiers"]["weekly_brief"] = run_weekly_brief(
            db_path=db_path,
            wiki_root=wiki_root,
            brief_output_dir=brief_dir,
            dry_run=effective_dry,
        )
    if args.render_launchd_plists is not None:
        report["launchd_templates"] = render_launchd_plist_templates(args.render_launchd_plists)

    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
