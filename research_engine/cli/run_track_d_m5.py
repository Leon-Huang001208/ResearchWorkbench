"""CLI runner for Track D Phase D1 (M5) full-market empirical execution on the Option-A PIT lake."""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH
from research_engine.backtest.engine import run_l1_l3_and_three_tier_backtests
from research_engine.frameworks.meta_scheduler import simulate_meta_regime_portfolio
from research_engine.frameworks.strategy_miner import mine_evergreen_frameworks
from research_engine.ingest.lake_store import utc_now_iso
from research_engine.knowledge.book_distill import distill_and_verify_classic_books
from research_engine.knowledge.sw31_cycles import (
    generate_atomic_skill_directories,
    generate_sw31_cycle_playbooks,
)
from research_engine.quant.factor_engine import (
    build_pit_factor_panel_from_lake,
    run_rolling_multifactor_models,
)
from research_engine.quant.paper_reproduction import reproduce_quant_papers_six_step
from research_engine.reporting.build_manuals import build_all_five_manuals

log = logging.getLogger(__name__)


def run_track_d_m5_pipeline(
    *,
    db_path: Path = DB_PATH,
    knowledge_path: Path = KNOWLEDGE_DB_PATH,
    wiki_root: Path | None = None,
    start_date: str = "2015-01-01",
    oos_split_date: str = "2022-01-01",
    publish: bool = True,
    export_parquet: bool = True,
    build_manuals: bool = True,
) -> dict[str, Any]:
    """Execute full M5 empirical pipeline once over shared PIT factor panel."""
    repo_root = Path(__file__).resolve().parents[2]
    lake_root = db_path.parent.parent
    runs_dir = lake_root / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)

    # 1. Build unified PIT cross-sectional panel once via DuckDB 10-core engine
    panel = build_pit_factor_panel_from_lake(
        db_path=db_path,
        start_date=start_date,
        frequency="weekly",
        horizon_days=5,
        min_avg_amount_20d=2e7,
    )

    # 2. V2-5.2 + V2-5.1: 6-step paper reproduction (writes quant_factor_catalog + pitfall archive)
    pitfall_dir = (wiki_root / "06-methodology" / "quant-papers") if wiki_root else None
    oos_ledger = runs_dir / "v2_m5_paper_oos_ledger.json"
    if oos_ledger.exists():
        oos_ledger.unlink()
    paper_res = reproduce_quant_papers_six_step(
        db_path=db_path,
        panel=panel,
        oos_ledger_path=oos_ledger,
        pitfall_dir=pitfall_dir,
        start_date=start_date,
        oos_split_date=oos_split_date,
        publish_catalog=publish,
        export_parquet=export_parquet,
    )

    # 3. Rolling multi-factor Ridge & GBDT-Stumps synthesis over passed (or top) factors
    passed_fids = [
        r["factor_id"] for r in paper_res.get("results", []) if r.get("step6_verdict") == "passed"
    ]
    if len(passed_fids) < 3:
        passed_fids = [
            r["factor_id"]
            for r in sorted(
                [
                    x
                    for x in paper_res.get("results", [])
                    if "pitfall" not in x.get("factor_id", "")
                ],
                key=lambda x: float(x.get("step4_neutral_icir") or -99.0),
                reverse=True,
            )[:6]
        ]
    mf_models = run_rolling_multifactor_models(
        panel, passed_fids, frequency="weekly", horizon_days=5
    )
    factor_engine_summary = {
        "panel_rows": len(panel),
        "panel_periods": int(panel["trade_date"].nunique()) if not panel.empty else 0,
        "panel_symbols": int(panel["symbol"].nunique()) if not panel.empty else 0,
        "passed_factor_ids": passed_fids,
        "multifactor_models": {k: v.to_dict() for k, v in mf_models.items()},
    }

    # 4. V2-5.3: 22-candidate cross-school evergreen framework mining + Meta-Regime scheduler
    mining_res = mine_evergreen_frameworks(
        db_path=db_path,
        panel=panel,
        start_date=start_date,
        oos_split_date=oos_split_date,
        publish=publish,
        export_parquet=export_parquet,
    )
    meta_res = simulate_meta_regime_portfolio(
        mining_res,
        db_path=db_path,
        horizon_days=5,
        publish_signal=publish,
        export_parquet=export_parquet,
    )

    # 5. V2-5.5 + V2-5.6: 22 classic books PIT distillation + 31 SW1 playbooks + 57 atomic skills
    wiki_meth = (wiki_root / "06-methodology") if wiki_root else None
    books_22 = distill_and_verify_classic_books(
        db_path=db_path,
        knowledge_path=knowledge_path,
        wiki_methodology_dir=wiki_meth,
    )
    sw31_res = generate_sw31_cycle_playbooks(
        repo_root / "docs" / "research_manuals" / "industry_cycles",
        wiki_industries_dir=(wiki_root / "03-industries") if wiki_root else None,
        db_path=db_path,
    )
    skills_res = generate_atomic_skill_directories(repo_root / "app" / "research_web" / "skills")

    # 6. L1-L3 backtest & XHS audit summary reuse + V2-5.7 5 Manuals + Interactive Dashboard V2
    l1_bt = run_l1_l3_and_three_tier_backtests(db_path=db_path)
    xhs_summary: dict[str, Any] = {}
    if wiki_root is not None:
        xhs_json = wiki_root / "06-methodology" / "xhs-audit" / "xhs_audit_summary.json"
        if xhs_json.is_file():
            try:
                xhs_summary = json.loads(xhs_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, ValueError) as exc:
                log.warning("xhs_summary_read_failed error=%s", exc)
                xhs_summary = {}

    manuals_written: list[str] = []
    if build_manuals:
        bundle = {
            "backtest": l1_bt,
            "factor_engine": factor_engine_summary,
            "paper_reproduction": paper_res,
            "framework_mining": mining_res,
            "meta_regime_scheduler": meta_res,
            "books_22_audit": books_22,
            "xhs_social_audit": xhs_summary,
        }
        manuals_written = build_all_five_manuals(
            bundle,
            db_path=db_path,
            knowledge_path=knowledge_path,
        )

    receipt = {
        "generated_at": utc_now_iso(),
        "panel_summary": {
            "rows": factor_engine_summary["panel_rows"],
            "periods": factor_engine_summary["panel_periods"],
            "symbols": factor_engine_summary["panel_symbols"],
        },
        "paper_reproduction": {
            "total_papers": paper_res.get("total_papers"),
            "passed_count": paper_res.get("passed_count"),
            "failed_count": paper_res.get("failed_count"),
            "commercial_status": paper_res.get("commercial_status"),
            "publish_receipt": paper_res.get("publish_receipt"),
        },
        "multifactor_models": {
            k: {
                "backend": v["backend"],
                "oos_rank_ic": v["oos_rank_ic"],
                "oos_icir": v["oos_icir"],
                "cash_switch_cagr_pct": v["long_only_with_cash_switch_metrics"].get("cagr_pct"),
                "cash_switch_max_dd_pct": v["long_only_with_cash_switch_metrics"].get("max_dd_pct"),
            }
            for k, v in factor_engine_summary["multifactor_models"].items()
        },
        "framework_mining": {
            "total_candidates_scanned": mining_res.get("total_candidates_scanned"),
            "selected_count": mining_res.get("selected_count"),
            "selected_framework_ids": mining_res.get("selected_framework_ids"),
            "publish_receipt": mining_res.get("publish_receipt"),
        },
        "meta_regime_scheduler": {
            "meta_performance": meta_res.get("meta_performance"),
            "equal_weight_benchmark": meta_res.get("equal_weight_benchmark"),
            "latest_schedule": meta_res.get("latest_schedule"),
            "signal_receipt": meta_res.get("signal_receipt"),
        },
        "books_22_count": len(books_22),
        "sw31_playbooks": sw31_res,
        "atomic_skills": {
            "total": skills_res["total_atomic_skills"],
            "sw31": skills_res["sw31_industry_skills"],
            "gj": skills_res["gj_report_skills"],
            "f5": skills_res["f5_single_indicator_skills"],
            "thematic": skills_res["thematic_pattern_quant_skills"],
        },
        "manuals_written": manuals_written,
    }
    receipt_path = runs_dir / "v2_m5_track_d_receipt.json"
    receipt_path.write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(
        description="Run Track D Phase D1 (M5) full-market empirical pipeline"
    )
    parser.add_argument("--start-date", default="2015-01-01")
    parser.add_argument("--oos-split", default="2022-01-01")
    parser.add_argument("--wiki-root", default="/Volumes/WorkDisk/Data/RWB/research-wiki")
    parser.add_argument("--no-publish", action="store_true")
    parser.add_argument("--no-parquet", action="store_true")
    args = parser.parse_args()
    wiki = Path(args.wiki_root) if args.wiki_root and Path(args.wiki_root).exists() else None
    receipt = run_track_d_m5_pipeline(
        wiki_root=wiki,
        start_date=args.start_date,
        oos_split_date=args.oos_split,
        publish=not args.no_publish,
        export_parquet=not args.no_parquet,
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
