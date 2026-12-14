"""V3 Wave 2 · Track V3-B End-to-End Empirical Runner (V3-B.1 ~ V3-B.5).

Executes the full strictly PIT V3 alpha & right-side main-wave pipeline once over a shared
160-factor DuckDB/Parquet panel:
1. V3-B.1: Multi-broad-index hysteresis market soil model (`market_regime_daily` + Parquet)
2. V3-B.2: 160-factor true Barra CNE6 + SW1 neutralization & 4,894 Huayuan paper screening
   + strict IS-only feature selection for rolling native LightGBM / scikit-learn Ridge
3. V3-B.4: 28 cross-school frameworks (incl. 6 high-elasticity right-side main-wave frameworks
   and real `bond_daily_raw` duration-switched Bond-Gold Shield) + Kill-Switch ablation
4. V3-B.3: Classified Decay Monitor (`equity_offensive` vs `defensive_shield`) closed-loop
   reconciliation with dual-profile Meta-Regime (`right_side_high_beta` vs `steady_balanced`)
   + weekly allocation brief (0 contradictions verified)
5. V3-B.5: Regenerate all 5 empirical manuals & Interactive Dashboard V3 from the V3 DB.
"""

from __future__ import annotations

import argparse
import json
import logging
from pathlib import Path
from typing import Any

from research_engine import DB_PATH, KNOWLEDGE_DB_PATH
from research_engine.backtest.engine import run_l1_l3_and_three_tier_backtests
from research_engine.features.market_regime_and_fan import compute_and_store_market_regime
from research_engine.frameworks.meta_scheduler import simulate_meta_regime_portfolio
from research_engine.frameworks.strategy_miner import mine_evergreen_frameworks
from research_engine.ingest.lake_store import utc_now_iso
from research_engine.ops.decay_monitor import (
    evaluate_strategy_decay,
    generate_weekly_allocation_brief,
)
from research_engine.quant.factor_engine import (
    build_pit_factor_panel_from_lake,
    run_rolling_multifactor_models,
)
from research_engine.quant.paper_reproduction import reproduce_quant_papers_v3_batch
from research_engine.reporting.build_manuals import build_all_five_manuals

log = logging.getLogger(__name__)


def run_v3_track_b_pipeline(
    *,
    db_path: Path = DB_PATH,
    knowledge_path: Path = KNOWLEDGE_DB_PATH,
    wiki_root: Path | None = None,
    start_date: str = "2015-01-01",
    oos_split_date: str = "2022-01-01",
    recompute_regime: bool = False,
    publish: bool = True,
    export_parquet: bool = True,
    build_manuals: bool = True,
) -> dict[str, Any]:
    """Run the full V3 Track B pipeline end-to-end."""
    lake_root = db_path.parent.parent
    runs_dir = lake_root / "runs"
    runs_dir.mkdir(parents=True, exist_ok=True)

    # 1. V3-B.1: Multi-broad-index hysteresis market soil model (optional skip if already fresh)
    regime_summary: dict[str, Any] = {}
    if recompute_regime:
        reg_df = compute_and_store_market_regime(db_path=db_path, export_parquet=export_parquet)
        if not reg_df.empty:
            regime_summary = {
                "rows": len(reg_df),
                "latest_date": str(reg_df.index[-1]),
                "latest_regime": str(reg_df["regime_label"].iloc[-1]),
                "latest_soil_score": round(float(reg_df["trend_score"].iloc[-1]), 2),
                "counts_2015_plus": reg_df.loc[start_date:]["regime_label"]
                .value_counts()
                .to_dict(),
            }

    # 2. Build unified 160-factor strictly PIT cross-sectional panel once via DuckDB
    panel = build_pit_factor_panel_from_lake(
        db_path=db_path,
        start_date=start_date,
        frequency="weekly",
        horizon_days=5,
        min_avg_amount_20d=2e7,
        include_v3_factors=True,
    )

    # 3. V3-B.2: 160-factor true CNE6 neutralization & 4,894 Huayuan paper screening
    pitfall_dir = (wiki_root / "06-methodology" / "quant-papers") if wiki_root else None
    oos_ledger = runs_dir / "v3_track_b_paper_oos_ledger.json"
    if oos_ledger.exists():
        oos_ledger.unlink()
    paper_res = reproduce_quant_papers_v3_batch(
        db_path=db_path,
        knowledge_path=knowledge_path,
        panel=panel,
        oos_ledger_path=oos_ledger,
        pitfall_dir=pitfall_dir,
        start_date=start_date,
        oos_split_date=oos_split_date,
        publish_catalog=publish,
        export_parquet=export_parquet,
    )

    # Strictly IS-only feature selection for rolling LightGBM & Ridge (zero OOS selection bias!)
    is_fids = [
        r["factor_id"]
        for r in paper_res.get("results", [])
        if (r.get("evaluation") or {}).get("category") != "pitfall_control"
        and float(((r.get("evaluation") or {}).get("is_metrics") or {}).get("rank_ic") or 0.0)
        >= 0.012
        and float(((r.get("evaluation") or {}).get("is_metrics") or {}).get("icir") or 0.0) >= 0.35
    ]
    if len(is_fids) < 4:
        is_fids = [
            r["factor_id"]
            for r in sorted(
                [
                    x
                    for x in paper_res.get("results", [])
                    if (x.get("evaluation") or {}).get("category") != "pitfall_control"
                ],
                key=lambda x: float(
                    ((x.get("evaluation") or {}).get("is_metrics") or {}).get("icir") or -99.0
                ),
                reverse=True,
            )[:12]
        ]

    oos_score_sink: dict[str, dict[tuple[str, str], float]] = {}
    mf_models = run_rolling_multifactor_models(
        panel,
        is_fids,
        frequency="weekly",
        horizon_days=5,
        retrain_every=4,
        oos_score_sink=oos_score_sink,
    )
    lgbm_scores = oos_score_sink.get("rolling_gbdt_stumps") or {}

    passed_fids = [
        r["factor_id"] for r in paper_res.get("results", []) if r.get("step6_verdict") == "passed"
    ]
    factor_engine_summary = {
        "panel_rows": len(panel),
        "panel_periods": int(panel["trade_date"].nunique()) if not panel.empty else 0,
        "panel_symbols": int(panel["symbol"].nunique()) if not panel.empty else 0,
        "is_screened_factor_count": len(is_fids),
        "passed_factor_ids": passed_fids,
        "multifactor_models": {k: v.to_dict() for k, v in mf_models.items()},
    }

    # 4. V3-B.4: 28-framework mining (incl. 6 high-beta right-side frameworks + bond_daily_raw shield)
    mining_res = mine_evergreen_frameworks(
        db_path=db_path,
        panel=panel,
        start_date=start_date,
        oos_split_date=oos_split_date,
        include_v3_rightside=True,
        lgbm_oos_scores=lgbm_scores,
        publish=publish,
        export_parquet=export_parquet,
    )

    # 5. V3-B.3 & V3-B.4: Closed-loop Decay Monitor + Dual-Profile Meta-Regime Scheduler
    meta_res = simulate_meta_regime_portfolio(
        mining_res,
        db_path=db_path,
        horizon_days=5,
        oos_split_date=oos_split_date,
        publish_signal=publish,
        export_parquet=export_parquet,
        primary_profile="right_side_high_beta",
    )
    decay_res = evaluate_strategy_decay(db_path=db_path)
    brief_dir = (wiki_root / "05-macro-and-allocation") if wiki_root else None
    weekly_brief = generate_weekly_allocation_brief(
        db_path=db_path,
        output_dir=brief_dir,
    )

    # 6. V3-B.5: Refresh all 5 manuals & Interactive Dashboard V3 strictly from V3 DB
    l1_bt = run_l1_l3_and_three_tier_backtests(db_path=db_path)
    xhs_summary: dict[str, Any] = {}
    if wiki_root is not None:
        xhs_json = wiki_root / "06-methodology" / "xhs-audit" / "xhs_audit_summary.json"
        if xhs_json.is_file():
            try:
                xhs_summary = json.loads(xhs_json.read_text(encoding="utf-8"))
            except (OSError, json.JSONDecodeError, ValueError):
                xhs_summary = {}

    manuals_written: list[str] = []
    if build_manuals:
        bundle = {
            "backtest": l1_bt,
            "factor_engine": factor_engine_summary,
            "paper_reproduction": paper_res,
            "framework_mining": mining_res,
            "meta_regime_scheduler": meta_res,
            "decay_monitor": decay_res,
            "xhs_social_audit": xhs_summary,
        }
        manuals_written = build_all_five_manuals(
            bundle,
            db_path=db_path,
            knowledge_path=knowledge_path,
        )

    receipt = {
        "generated_at": utc_now_iso(),
        "version": "v3_track_b",
        "regime_v3": regime_summary,
        "panel_summary": {
            "rows": factor_engine_summary["panel_rows"],
            "periods": factor_engine_summary["panel_periods"],
            "symbols": factor_engine_summary["panel_symbols"],
        },
        "paper_reproduction": {
            "total_candidates": paper_res.get("total_papers"),
            "passed_count": paper_res.get("passed_count"),
            "failed_count": paper_res.get("failed_count"),
            "huayuan_screening": paper_res.get("huayuan_screening"),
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
            "profiles": {
                pname: {
                    "full_performance": pdata.get("full_performance"),
                    "oos_performance": pdata.get("oos_performance"),
                    "defensive_cash_ratio_pct": pdata.get("defensive_cash_ratio_pct"),
                }
                for pname, pdata in (meta_res.get("profiles") or {}).items()
            },
            "hs300_benchmark": meta_res.get("hs300_benchmark"),
            "oos_hs300_benchmark": meta_res.get("oos_hs300_benchmark"),
            "decay_meta_consistency": meta_res.get("decay_meta_consistency"),
            "latest_schedule": meta_res.get("latest_schedule"),
            "signal_receipt": meta_res.get("signal_receipt"),
        },
        "decay_monitor": {
            "summary": decay_res.get("summary"),
            "weekly_brief_consistency": weekly_brief.get("decay_meta_consistency"),
            "weekly_brief_file": weekly_brief.get("written_file"),
        },
        "manuals_written": manuals_written,
    }
    receipt_path = runs_dir / "v3_track_b_receipt.json"
    receipt_path.write_text(
        json.dumps(receipt, ensure_ascii=False, indent=2) + "\n", encoding="utf-8"
    )
    return receipt


def main() -> int:
    parser = argparse.ArgumentParser(description="Run V3 Wave 2 Track V3-B empirical pipeline")
    parser.add_argument("--start-date", default="2015-01-01")
    parser.add_argument("--oos-split", default="2022-01-01")
    parser.add_argument("--wiki-root", default="/Volumes/WorkDisk/Data/RWB/research-wiki")
    parser.add_argument("--recompute-regime", action="store_true")
    parser.add_argument("--no-publish", action="store_true")
    parser.add_argument("--no-parquet", action="store_true")
    args = parser.parse_args()
    wiki = Path(args.wiki_root) if args.wiki_root and Path(args.wiki_root).exists() else None
    receipt = run_v3_track_b_pipeline(
        wiki_root=wiki,
        start_date=args.start_date,
        oos_split_date=args.oos_split,
        recompute_regime=args.recompute_regime,
        publish=not args.no_publish,
        export_parquet=not args.no_parquet,
    )
    print(json.dumps(receipt, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
