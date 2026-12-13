"""End-to-end orchestrator script running Phase 2 -> Phase 6 deterministically on synced lake data."""

from __future__ import annotations

import json
from pathlib import Path

from research_engine import LAKE_ROOT
from research_engine.attribution.quant_three_stage import (
    analyze_cycle_lead_lag,
    analyze_latent_pre_rally_features,
    analyze_metaphysics_and_hot_money,
    analyze_post_drawdown_trifurcation,
    run_wave_attribution_all,
)
from research_engine.backtest.engine import compare_exit_rules_pit, run_l1_l3_and_three_tier_backtests
from research_engine.features.market_regime_and_fan import compute_and_store_market_regime
from research_engine.ingest.export_duckdb_parquet import export_lake_to_parquet_and_duckdb
from research_engine.knowledge.book_distill import distill_and_verify_classic_books
from research_engine.knowledge.wisdom_verifier import (
    audit_and_route_xhs_bloggers,
    verify_33_investment_masters_a_share,
    verify_local_broker_reports,
)
from research_engine.patterns.probability_scorer import scan_and_score_patterns
from research_engine.reporting.build_manuals import build_all_five_manuals
from research_engine.skills_gen.build_empirical_skills import generate_empirical_skills_and_ledgers


def run_all_phases_after_sync(from_step: int = 1, parallel_workers: int = 10) -> dict:
    from research_engine.cli.parallel_scan import run_unified_parallel_scan
    from research_engine.ingest.lake_store import connect_research
    import pandas as pd

    if from_step <= 1:
        print("=== [1/8] Computing strictly PIT 3-layer market regime, fan speed & bubble thermometer ===", flush=True)
        reg_df = compute_and_store_market_regime()
    else:
        with connect_research(readonly=True) as conn:
            reg_df = pd.read_sql_query("SELECT * FROM market_regime_daily", conn)
    print(f"  market_regime_daily rows={len(reg_df)}", flush=True)

    trif = None
    if from_step <= 2 and parallel_workers > 1:
        print(f"=== [2-4a/8] Single-pass {parallel_workers}-core parallel scan (42 PIT patterns + dual-level waves + drawdown trifurcation) ===", flush=True)
        ps = run_unified_parallel_scan(workers=parallel_workers)
        cards_df = ps["cards_df"]
        trif = ps["trifurcation"]
        waves_count = ps["waves_count"]
    else:
        if from_step <= 2:
            print("=== [2/8] Scanning all 42 PIT patterns & computing empirical probability cards ===", flush=True)
            cards_df = scan_and_score_patterns()
        else:
            with connect_research(readonly=True) as conn:
                cards_df = pd.read_sql_query("SELECT * FROM pattern_probability_cards", conn)
        print(f"  pattern_probability_cards generated={len(cards_df)}", flush=True)

        if from_step <= 3:
            print("=== [3/8] Running dual-level wave segmentation, Beta stripping & 3-stage PIT attribution ===", flush=True)
            waves_df = run_wave_attribution_all()
            waves_count = len(waves_df)
        else:
            with connect_research(readonly=True) as conn:
                waves_count = int(conn.execute("SELECT COUNT(*) FROM waves_dual_level").fetchone()[0])
    print(f"  pattern_probability_cards={len(cards_df)} waves_dual_level={waves_count}", flush=True)

    print("=== [4/8] Analyzing post-drawdown trifurcation, cycle lead-lag, hot-money, metaphysics & latent features ===", flush=True)
    if trif is None:
        trif = analyze_post_drawdown_trifurcation()
    cycles = analyze_cycle_lead_lag()
    hm_meta = analyze_metaphysics_and_hot_money()
    latent = analyze_latent_pre_rally_features()
    print(f"  drawdown_events={trif.get('total_drawdown_events')} cycles={len(cycles)} lhb={hm_meta.get('lhb_total_rows')}", flush=True)

    print("=== [5/8] Running Phase 4 wisdom verification (local reports, 33 masters, 10 classic books, XHS bloggers) ===", flush=True)
    rep_audit = verify_local_broker_reports()
    masters_audit = verify_33_investment_masters_a_share()
    books_audit = distill_and_verify_classic_books()
    xhs_audit = audit_and_route_xhs_bloggers()
    print(f"  reports={rep_audit['total_report_records_indexed']} masters={len(masters_audit)} books={len(books_audit)} xhs_claims={xhs_audit.get('total_claims')}", flush=True)

    print("=== [6/8] Running Phase 5 end-to-end PIT backtests (L1-L3 freq, 3 risk tiers, exit rules & decay) ===", flush=True)
    bt = run_l1_l3_and_three_tier_backtests()
    exit_cmp = compare_exit_rules_pit()
    bt["exit_rule_comparison"] = exit_cmp
    print("  tiers CAGR:", {k: v.get("cagr_pct") for k, v in bt["tiers"].items()}, flush=True)

    bundle = {
        "post_drawdown_trifurcation": trif,
        "cycle_lead_lag": cycles,
        "metaphysics_and_hot_money": hm_meta,
        "latent_pre_rally_features": latent,
        "broker_reports_audit": rep_audit,
        "masters_33_audit": masters_audit,
        "books_10_audit": books_audit,
        "xhs_social_audit": xhs_audit,
        "backtest": bt,
    }

    print("=== [7/8] Generating empirical Institute Skills & 33 master PIT appendices + 5 Manuals ===", flush=True)
    skill_manifest = generate_empirical_skills_and_ledgers(bundle)
    manuals = build_all_five_manuals(bundle)
    print(f"  skills={len(skill_manifest['empirical_skills_created'])} masters_app={skill_manifest['existing_33_masters_calibrated']} manuals={len(manuals)}", flush=True)

    print("=== [8/8] Exporting all tables to ZSTD Parquet & DuckDB views ===", flush=True)
    pq_stats = export_lake_to_parquet_and_duckdb()
    print("  Parquet/DuckDB export:", pq_stats, flush=True)

    receipt = {
        "regime_days": int(len(reg_df)),
        "pattern_cards": int(len(cards_df)),
        "waves_attributed": int(waves_count),
        "skill_manifest": skill_manifest,
        "manuals": manuals,
        "parquet_duckdb": pq_stats,
        "tiers_summary": bt["tiers"],
        "decay_monitor": bt["decay_monitor"],
    }
    receipt_path = LAKE_ROOT / "runs" / "latest_pipeline_receipt.json"
    receipt_path.write_text(json.dumps(receipt, ensure_ascii=False, indent=2), encoding="utf-8")
    return receipt


if __name__ == "__main__":
    import argparse

    p = argparse.ArgumentParser()
    p.add_argument("--from-step", type=int, default=1)
    p.add_argument("--parallel-workers", type=int, default=10)
    a = p.parse_args()
    res = run_all_phases_after_sync(from_step=a.from_step, parallel_workers=a.parallel_workers)
    print("\n=== PIPELINE COMPLETE ===", flush=True)
    print(json.dumps({k: v for k, v in res.items() if k != "tiers_summary"}, ensure_ascii=False, indent=2))
