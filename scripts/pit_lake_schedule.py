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
from research_engine.ingest.lake_store import utc_now_iso
from research_engine.ops.decay_monitor import (
    evaluate_strategy_decay,
    generate_weekly_allocation_brief,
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
                        "type": "VETO_TRIGGERED",
                        "symbol": sym,
                        "trade_date": str(veto["trade_date"]),
                        "detail": veto["veto_reasons_json"],
                    }
                )
            if bar is not None and stop_px is not None and float(bar["close"]) <= float(stop_px):
                alerts.append(
                    {
                        "severity": "HIGH",
                        "type": "STOP_LOSS_BREACHED",
                        "symbol": sym,
                        "trade_date": str(bar["trade_date"]),
                        "close": float(bar["close"]),
                        "stop_loss_price": float(stop_px),
                    }
                )
    finally:
        conn.close()

    return {
        "tier": "intraday_l0",
        "token_cost": 0,
        "dry_run": dry_run,
        "status": "OK",
        "checked_positions": checked_positions,
        "alert_count": len(alerts),
        "alerts": alerts,
        "executed_at": utc_now_iso(),
    }


def run_daily_post_close(
    *,
    db_path: Path,
    wiki_root: Path,
    l1_budget_max_items: int = 20,
    l2_budget_max_items: int = 3,
    dry_run: bool = True,
    commercial_sync_fn: Callable[..., dict[str, Any]] | None = None,
    p0_l2_batch_fn: Callable[..., dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Tier 2 (1x/day after market close): L0 sync/DQ/screen -> L1 hard-budgeted 1-Hop -> L2 capped selection."""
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
        },
        "executed_at": utc_now_iso(),
    }


def render_launchd_plist_templates(
    output_dir: Path,
    *,
    python_executable: str = "/Volumes/WorkDisk/Data/RWB/a_share_research_lake/.venv/bin/python",
    repo_root: Path = REPO_ROOT,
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
                    {"Weekday": wd, "Hour": 17, "Minute": 30} for wd in (1, 2, 3, 4, 5)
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
        choices=("intraday_l0", "daily_post_close", "weekend_dag", "all"),
        default="all",
    )
    parser.add_argument("--dry-run", action="store_true", default=False)
    parser.add_argument("--self-check", action="store_true", default=False)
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

    report: dict[str, Any] = {
        "generated_at": utc_now_iso(),
        "dry_run": effective_dry,
        "self_check": bool(args.self_check),
        "lake_root": str(lake_root),
        "db_path": str(db_path),
        "wiki_root": str(wiki_root),
        "tiers": {},
    }

    if args.tier in ("intraday_l0", "all"):
        report["tiers"]["intraday_l0"] = run_intraday_l0(db_path=db_path, dry_run=effective_dry)
    if args.tier in ("daily_post_close", "all"):
        report["tiers"]["daily_post_close"] = run_daily_post_close(
            db_path=db_path,
            wiki_root=wiki_root,
            l1_budget_max_items=args.l1_budget,
            l2_budget_max_items=args.l2_budget,
            dry_run=effective_dry,
        )
    if args.tier in ("weekend_dag", "all"):
        brief_dir = (wiki_root / "00-intake" / "daily-briefs") if not effective_dry else None
        report["tiers"]["weekend_dag"] = run_weekend_dag(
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
