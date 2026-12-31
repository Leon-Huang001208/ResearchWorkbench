"""Tests for Pre-Live Readiness Evaluator & Monthly Observation Audit Pack Generator."""

from __future__ import annotations

import copy
import json
from datetime import UTC, datetime
from pathlib import Path

import pytest

from app.research_web.research_rsi import controls, prelive_readiness
from app.research_web.store import Store, StoreError


def _rec(
    rec_id: str,
    action: str,
    result: dict,
    *,
    actor: str = "owner-1",
    created_at: str = "2026-01-01T00:00:00+00:00",
    mode: str = "real",
    generation: int = 0,
    current: bool = True,
    inputs: list[str] | None = None,
) -> dict:
    return {
        "id": rec_id,
        "action": action,
        "actor": actor,
        "created_at": created_at,
        "mode": mode,
        "generation": generation,
        "current": current,
        "inputs": list(inputs or []),
        "result": result,
        "as_of": "2026-04-01",
        "question": "验证广发五维度红利择时与技术指标策略",
    }


def _build_full_ready_snapshot(
    *,
    reconciled_months: int = 3,
    mode: str = "real",
    source_id: str = "gf-dividend-5dim-pdf",
    source_version: str = "v2026.01",
    run_state: str = "running",
    include_benign_progress_gap: bool = True,
    pending: list[str] | None = None,
    differences: dict | None = None,
    sim_expires_at: str = "2099-12-31T00:00:00+00:00",
) -> tuple[dict, dict]:
    """Construct a realistic, complete RSI snapshot + draft_meta matching real service.py shapes."""
    draft_meta = {
        "id": "draft-gf-01",
        "status": "draft",
        "source": {
            "source_id": source_id,
            "version": source_version,
            "title": "广发证券 · 五维度红利择时体系深度研究",
            "sample": mode == "sample",
        },
        "question": "五维度红利择时月度观察",
        "as_of": "2026-04-01",
    }

    records: list[dict] = [
        _rec(
            "ext-1",
            "extract",
            {
                "status": "complete",
                "gaps": [],
                "source_id": source_id,
                "version": source_version,
                "items": [{"id": "item-1", "verification": {"decision": "confirmed"}}],
            },
            mode=mode,
            created_at="2026-01-01T01:00:00+00:00",
        ),
        _rec(
            "ver-1",
            "verify",
            {
                "status": "complete",
                "gaps": [],
                "source_id": source_id,
                "version": source_version,
                "items": [{"id": "item-1", "verification": {"decision": "confirmed"}}],
            },
            mode=mode,
            created_at="2026-01-01T02:00:00+00:00",
            inputs=["ext-1"],
        ),
        _rec(
            "cov-1",
            "check_data",
            {
                "status": "complete",
                "gaps": [],
                "input_market": "H00922.CSI",
                "start_month": "2020-01",
                "end_month": "2025-12",
                "extract_id": "ver-1",
                "fields": [
                    {
                        "field": "pb",
                        "expected": 72,
                        "available": 72,
                        "missing": 0,
                        "missing_reasons": {},
                        "points": [
                            {
                                "period": "2025-12",
                                "status": "ready",
                                "provenance_mode": "realtime_captured",
                            }
                        ],
                    },
                    {
                        "field": "mfi_14",
                        "expected": 72,
                        "available": 72,
                        "missing": 0,
                        "missing_reasons": {},
                        "points": [
                            {
                                "period": "2025-12",
                                "status": "ready",
                                "provenance_mode": "realtime_captured",
                            }
                        ],
                    },
                ],
            },
            mode=mode,
            created_at="2026-01-01T03:00:00+00:00",
            inputs=["ver-1"],
        ),
        _rec(
            "asg-1",
            "assign_review",
            {
                "status": "complete",
                "gaps": [],
                "reviewer_id": "reviewer-indep",
                "expires_at": "2099-12-31T00:00:00+00:00",
            },
            mode=mode,
            created_at="2026-01-01T03:30:00+00:00",
        ),
        _rec(
            "rep-1",
            "reproduce",
            {
                "status": "complete",
                "gaps": [],
                "coverage_id": "cov-1",
                "assignment_id": "asg-1",
                "strategy_template": "gf_five_dim_dividend",
                "strategy_label": "广发五维度红利择时",
                "reviewer": "reviewer-indep",
                "source": {
                    "source_id": source_id,
                    "version": source_version,
                    "as_of": "2026-04-01",
                },
                "sample_use": "holdout",
                "periods": [
                    {"period": "2025-10", "target": 1.0, "effective": "next_tradable_time"},
                    {"period": "2025-11", "target": 0.8, "effective": "next_tradable_time"},
                    {"period": "2025-12", "target": 1.0, "effective": "next_tradable_time"},
                ],
            },
            mode=mode,
            created_at="2026-01-01T04:00:00+00:00",
            inputs=["cov-1", "asg-1"],
        ),
        _rec(
            "rev-1",
            "review",
            {
                "status": "complete",
                "gaps": [],
                "run_id": "rep-1",
                "version": "rep-1",
                "reviewer": "reviewer-indep",
                "assignment_id": "asg-1",
                "conclusion": "pass",
                "independent": True,
                "overlapping_attempts": [],
            },
            actor="reviewer-indep",
            mode=mode,
            created_at="2026-01-01T05:00:00+00:00",
            inputs=["rep-1"],
        ),
        _rec(
            "dec-1",
            "decide",
            {
                "status": "complete",
                "gaps": [],
                "review_id": "rev-1",
                "run_id": "rep-1",
                "decision": "approve",
                "independent": True,
                "backtest_allowed": True,
            },
            mode=mode,
            created_at="2026-01-01T06:00:00+00:00",
            inputs=["rev-1"],
        ),
        _rec(
            "bt-1",
            "backtest",
            {
                "status": "complete",
                "gaps": [],
                "version": "rep-1",
                "decision_id": "dec-1",
                "vehicle": {
                    "symbol": "510880.SH",
                    "kind": "etf",
                    "eligible": True,
                    "lot": 100,
                    "currency": "CNY",
                    "pit_verified": True,
                },
                "account": {"id": "paper-etf-01", "cash": 200000.0, "nav": 212400.0},
            },
            mode=mode,
            created_at="2026-01-01T07:00:00+00:00",
            inputs=["dec-1"],
        ),
        _rec(
            "frz-1",
            "freeze",
            {
                "status": "complete",
                "gaps": [],
                "backtest_id": "bt-1",
                "account": "paper-etf-01",
                "version": "rep-1",
                "duration": 90,
                "required_events": ["signal", "order", "fill", "settle"],
                "limits": {"max_order_value": 100000.0},
                "vehicle": {"symbol": "510880.SH", "kind": "etf", "lot": 100, "currency": "CNY"},
                "state": "frozen",
            },
            mode=mode,
            created_at="2026-01-01T08:00:00+00:00",
            inputs=["bt-1"],
        ),
        _rec(
            "app-1",
            "approve",
            {
                "status": "complete",
                "gaps": [],
                "freeze_id": "frz-1",
                "account": "paper-etf-01",
                "version": "rep-1",
                "decision": "approve",
                "state": "approved",
                "expires_at": sim_expires_at,
                "duration": 90,
                "required_events": ["signal", "order", "fill", "settle"],
                "limits": {"max_order_value": 100000.0},
            },
            mode=mode,
            created_at="2026-01-01T09:00:00+00:00",
            inputs=["frz-1"],
        ),
    ]

    base_sim = {
        "status": "complete",
        "gaps": [],
        "account": "paper-etf-01",
        "version": "rep-1",
        "duration": 90,
        "required_events": ["signal", "order", "fill", "settle"],
        "limits": {"max_order_value": 100000.0},
        "vehicle": {"symbol": "510880.SH", "kind": "etf", "lot": 100, "currency": "CNY"},
        "started_at": "2026-01-02T00:00:00+00:00",
        "expires_at": sim_expires_at,
        "state": "running",
        "pending": [],
        "reconciled": False,
        "differences": {},
        "ledger": {
            "cash": 200000.0,
            "positions": {"510880.SH": 0},
            "fees": 0.0,
            "settlement": 0.0,
            "fx": 1.0,
            "price": 3.0,
            "nav": 200000.0,
        },
    }
    records.append(
        _rec(
            "start-1",
            "start",
            dict(base_sim),
            mode=mode,
            created_at="2026-01-02T00:00:00+00:00",
            inputs=["app-1"],
        )
    )

    last_id = "start-1"
    for idx in range(reconciled_months):
        month_num = idx + 1
        sig_period = f"2026-{month_num:02d}"
        obs_date = f"2026-{month_num:02d}-28T16:00:00+00:00"
        rec_date = f"2026-{month_num:02d}-28T18:00:00+00:00"
        is_last = idx == reconciled_months - 1
        benign_gaps = (
            [
                {
                    "completed": "已记录模拟进度",
                    "blocked": "连续观察尚未完成或存在缺期",
                    "impact": "不可用于持续运行验收",
                    "resume": "每月核验窗口并生成信号",
                }
            ]
            if include_benign_progress_gap and run_state == "running"
            else []
        )

        sig_id = f"ev-sig-{month_num}"
        records.append(
            _rec(
                sig_id,
                "event",
                {
                    **base_sim,
                    "start_id": "start-1",
                    "gaps": list(benign_gaps),
                    "event_id": f"sig-{month_num}",
                    "event": {"kind": "signal", "period": sig_period},
                    "signal": {
                        "id": f"sig-{month_num}",
                        "period": sig_period,
                        "observation_month": sig_period,
                        "target": 0.8,
                        "used": False,
                    },
                    "elapsed_days": month_num * 30,
                },
                mode=mode,
                created_at=obs_date,
                inputs=[last_id],
            )
        )
        last_id = sig_id

        rec_id = f"rec-{month_num}"
        final_diffs = dict(differences or {}) if is_last else {}
        final_pending = list(pending or []) if is_last else []
        reconciled_ok = not final_diffs and not final_pending
        records.append(
            _rec(
                rec_id,
                "reconcile",
                {
                    **base_sim,
                    "start_id": "start-1",
                    "state": run_state if is_last else "running",
                    "gaps": list(benign_gaps),
                    "pending": final_pending,
                    "differences": final_diffs,
                    "reconciled": reconciled_ok,
                    "signal": {
                        "id": f"sig-{month_num}",
                        "period": sig_period,
                        "observation_month": sig_period,
                        "target": 0.8,
                        "used": False,
                    },
                    "elapsed_days": month_num * 30,
                    "observation_complete": (run_state == "ended" and reconciled_ok and is_last),
                },
                mode=mode,
                created_at=rec_date,
                inputs=[last_id],
            )
        )
        last_id = rec_id

    snapshot = {
        "draft_id": "draft-gf-01",
        "mode": mode,
        "revision": len(records),
        "records": records,
        "superseded": [],
        "isolated_count": 0,
        "allowed_actions": ["event", "reconcile"],
        "controls": {
            "revision": 0,
            "research_paused": False,
            "simulation_paused": False,
            "stop_at": None,
        },
        "gaps": [],
    }
    return snapshot, draft_meta


def test_full_real_draft_passes_all_8_gates_ready_for_live_review() -> None:
    snapshot, draft_meta = _build_full_ready_snapshot(reconciled_months=3)
    report = prelive_readiness.evaluate_prelive_readiness(
        snapshot, draft_meta=draft_meta, min_observation_months=3
    )

    assert report["overall_status"] == "ready_for_live_review"
    assert report["total_gates"] == 8
    assert report["passed_count"] == 8
    assert report["observing_count"] == 0
    assert report["blocked_count"] == 0
    assert report["readiness_score_pct"] == 100.0
    assert report["blocking_reasons"] == []

    expected_ids = [
        ("source_authenticity", "A03"),
        ("data_coverage", "A06/A07"),
        ("reproduction_verified", "A08/A09"),
        ("independent_review", "A10/A11"),
        ("account_backtest", "A12/A13"),
        ("simulation_observation", "A15/A16"),
        ("revision_isolation", "A18"),
        ("improvement_isolation", "A20"),
    ]
    assert [(g["id"], g["acceptance_id"]) for g in report["gates"]] == expected_ids
    assert all(g["status"] == "pass" for g in report["gates"])

    obs = report["observation_progress"]
    assert obs["run_id"] == "start-1"
    assert obs["status"] == "running"
    assert obs["elapsed_months"] == 3
    assert obs["target_months"] == 3
    assert obs["reconciled_count"] == 3
    assert obs["reconciled_streak"] == 3
    assert obs["pending_count"] == 0
    assert obs["unreconciled_gaps"] == 0
    assert obs["next_rebalance_action"]


def test_observing_when_running_simulation_below_target_months() -> None:
    snapshot, draft_meta = _build_full_ready_snapshot(reconciled_months=2)
    report = prelive_readiness.evaluate_prelive_readiness(
        snapshot, draft_meta=draft_meta, min_observation_months=3
    )

    assert report["overall_status"] == "observing"
    assert report["passed_count"] == 7
    assert report["observing_count"] == 1
    assert report["blocked_count"] == 0
    assert report["readiness_score_pct"] == 87.5
    assert report["blocking_reasons"] == []

    g6 = next(g for g in report["gates"] if g["id"] == "simulation_observation")
    assert g6["status"] == "observing"
    assert report["observation_progress"]["reconciled_count"] == 2
    assert report["observation_progress"]["target_months"] == 3

    # Raising target_months to 6 on a 3-month run also flips pass -> observing
    snap3, meta3 = _build_full_ready_snapshot(reconciled_months=3)
    report6 = prelive_readiness.evaluate_prelive_readiness(
        snap3, draft_meta=meta3, min_observation_months=6
    )
    assert report6["overall_status"] == "observing"
    assert report6["observation_progress"]["target_months"] == 6


def test_sample_mode_and_restricted_draft_fail_closed_a03() -> None:
    sample_snap, sample_meta = _build_full_ready_snapshot(
        reconciled_months=3, mode="sample", source_id="rsi-sample", source_version="1"
    )
    report = prelive_readiness.evaluate_prelive_readiness(
        sample_snap, draft_meta=sample_meta, min_observation_months=3
    )
    assert report["overall_status"] == "blocked"
    g1 = report["gates"][0]
    assert g1["id"] == "source_authenticity"
    assert g1["status"] == "blocked"
    assert "sample" in g1["summary"]

    restricted_report = prelive_readiness.evaluate_prelive_readiness(
        {"id": "draft-x", "status": "draft", "reason": "source_revoked"}
    )
    assert restricted_report["overall_status"] == "blocked"
    assert restricted_report["gates"][0]["status"] == "blocked"
    assert "source_revoked" in restricted_report["gates"][0]["summary"]


def test_data_coverage_gates_missing_post_hoc_and_pending_states() -> None:
    # 1. Missing coverage completely -> blocked
    snap, meta = _build_full_ready_snapshot(reconciled_months=3)
    snap["records"] = [r for r in snap["records"] if r["action"] != "check_data"]
    r_missing = prelive_readiness.evaluate_prelive_readiness(snap, draft_meta=meta)
    assert r_missing["gates"][1]["status"] == "blocked"
    assert r_missing["overall_status"] == "blocked"

    # 2. Unverified post-hoc export -> blocked
    snap2, meta2 = _build_full_ready_snapshot(reconciled_months=3)
    cov = next(r for r in snap2["records"] if r["action"] == "check_data")
    cov["result"]["fields"][0]["points"][0]["post_hoc_export_unverified"] = True
    r_posthoc = prelive_readiness.evaluate_prelive_readiness(snap2, draft_meta=meta2)
    assert r_posthoc["gates"][1]["status"] == "blocked"
    assert "post_hoc_export_unverified" in r_posthoc["gates"][1]["summary"]

    # 3. Pending-only incomplete period -> observing
    snap3, meta3 = _build_full_ready_snapshot(reconciled_months=3)
    cov3 = next(r for r in snap3["records"] if r["action"] == "check_data")
    cov3["result"]["status"] = "partial"
    cov3["result"]["fields"][0]["missing"] = 1
    cov3["result"]["fields"][0]["available"] = 71
    cov3["result"]["fields"][0]["missing_reasons"] = {"incomplete_period": 1}
    r_pending = prelive_readiness.evaluate_prelive_readiness(snap3, draft_meta=meta3)
    assert r_pending["gates"][1]["status"] == "observing"
    assert r_pending["overall_status"] == "observing"

    # 4. coverage_summary with missing_fields -> blocked
    snap4, meta4 = _build_full_ready_snapshot(reconciled_months=3)
    r_summary = prelive_readiness.evaluate_prelive_readiness(
        snap4,
        draft_meta=meta4,
        coverage_summary={"status": "partial", "missing_fields": ["dividend_fund_aum"]},
    )
    assert r_summary["gates"][1]["status"] == "blocked"
    assert "dividend_fund_aum" in r_summary["gates"][1]["summary"]


def test_reproduction_lookahead_and_review_conflict_expiry_block() -> None:
    # 1. Lookahead warning blocks A08/A09
    snap, meta = _build_full_ready_snapshot(reconciled_months=3)
    rep = next(r for r in snap["records"] if r["action"] == "reproduce")
    rep["result"]["periods"][0]["effective"] = "same_bar_close"
    r_la = prelive_readiness.evaluate_prelive_readiness(snap, draft_meta=meta)
    assert r_la["gates"][2]["status"] == "blocked"
    assert r_la["overall_status"] == "blocked"

    # 2. Reviewer == author conflict blocks A10/A11
    snap2, meta2 = _build_full_ready_snapshot(reconciled_months=3)
    rev = next(r for r in snap2["records"] if r["action"] == "review")
    rev["actor"] = "owner-1"
    rev["result"]["reviewer"] = "owner-1"
    r_conflict = prelive_readiness.evaluate_prelive_readiness(snap2, draft_meta=meta2)
    assert r_conflict["gates"][3]["status"] == "blocked"
    assert "冲突" in r_conflict["gates"][3]["summary"]

    # 3. Expired review approval blocks A10/A11
    snap3, meta3 = _build_full_ready_snapshot(reconciled_months=3)
    rev3 = next(r for r in snap3["records"] if r["action"] == "review")
    rev3["result"]["expires_at"] = "2020-01-01T00:00:00+00:00"
    r_exp = prelive_readiness.evaluate_prelive_readiness(snap3, draft_meta=meta3)
    assert r_exp["gates"][3]["status"] == "blocked"
    assert "过期" in r_exp["gates"][3]["summary"]


def test_account_backtest_ineligible_vehicle_blocks_a12_a13() -> None:
    snap, meta = _build_full_ready_snapshot(reconciled_months=3)
    bt = next(r for r in snap["records"] if r["action"] == "backtest")
    bt["result"]["vehicle"]["kind"] = "index"
    report = prelive_readiness.evaluate_prelive_readiness(snap, draft_meta=meta)
    assert report["gates"][4]["status"] == "blocked"
    assert report["overall_status"] == "blocked"


def test_global_kill_switch_paused_and_unreconciled_gaps_block_a15_a16() -> None:
    # 1. Global kill-switch active blocks even when 3/3 months reconciled
    snap, meta = _build_full_ready_snapshot(reconciled_months=3)
    r_kill = prelive_readiness.evaluate_prelive_readiness(
        snap,
        draft_meta=meta,
        controls={
            "global": {
                "research_paused": True,
                "simulation_paused": True,
                "stop_at": "2026-04-01T00:00:00+00:00",
                "reason": "风控演练急停",
            },
            "projects": {},
        },
    )
    assert r_kill["overall_status"] == "blocked"
    assert r_kill["gates"][5]["status"] == "blocked"
    assert any("风控急停" in msg for msg in r_kill["blocking_reasons"])

    # 2. Paused run blocks
    snap_paused, meta_paused = _build_full_ready_snapshot(reconciled_months=3, run_state="paused")
    r_paused = prelive_readiness.evaluate_prelive_readiness(snap_paused, draft_meta=meta_paused)
    assert r_paused["gates"][5]["status"] == "blocked"
    assert r_paused["overall_status"] == "blocked"

    # 3. Unreconciled differences block
    snap_diff, meta_diff = _build_full_ready_snapshot(
        reconciled_months=3,
        differences={"cash": {"expected": 200000, "actual": 199500}},
    )
    r_diff = prelive_readiness.evaluate_prelive_readiness(snap_diff, draft_meta=meta_diff)
    assert r_diff["gates"][5]["status"] == "blocked"
    assert r_diff["observation_progress"]["unreconciled_gaps"] >= 1

    # 4. Cleanly ended completed run passes; early ended 1-month run blocks
    snap_ended_ok, meta_ended_ok = _build_full_ready_snapshot(
        reconciled_months=3, run_state="ended", include_benign_progress_gap=False
    )
    r_ended_ok = prelive_readiness.evaluate_prelive_readiness(
        snap_ended_ok, draft_meta=meta_ended_ok, min_observation_months=3
    )
    assert r_ended_ok["gates"][5]["status"] == "pass"
    assert r_ended_ok["overall_status"] == "ready_for_live_review"

    snap_ended_short, meta_ended_short = _build_full_ready_snapshot(
        reconciled_months=1, run_state="ended", include_benign_progress_gap=False
    )
    r_ended_short = prelive_readiness.evaluate_prelive_readiness(
        snap_ended_short, draft_meta=meta_ended_short, min_observation_months=3
    )
    assert r_ended_short["gates"][5]["status"] == "blocked"


def test_revision_isolation_a18_detects_pollution_and_passes_clean_isolation() -> None:
    # Clean prior-generation + superseded records -> pass
    snap, meta = _build_full_ready_snapshot(reconciled_months=3)
    snap["records"].insert(
        0,
        _rec(
            "old-rep-0",
            "reproduce",
            {"status": "complete", "gaps": [], "periods": []},
            generation=0,
            current=False,
        ),
    )
    snap["superseded"] = ["stale-rev-0"]
    snap["isolated_count"] = 2
    r_clean = prelive_readiness.evaluate_prelive_readiness(snap, draft_meta=meta)
    assert r_clean["gates"][6]["status"] == "pass"
    assert "历史世代" in r_clean["gates"][6]["summary"]

    # Polluting current usable record referencing a prior-generation ID -> blocked
    snap_bad, meta_bad = _build_full_ready_snapshot(reconciled_months=3)
    snap_bad["records"].insert(
        0,
        _rec(
            "old-cov-0",
            "check_data",
            {"status": "complete", "gaps": []},
            generation=0,
            current=False,
        ),
    )
    rep = next(r for r in snap_bad["records"] if r["id"] == "rep-1")
    rep["inputs"].append("old-cov-0")
    r_bad = prelive_readiness.evaluate_prelive_readiness(snap_bad, draft_meta=meta_bad)
    assert r_bad["gates"][6]["status"] == "blocked"
    assert r_bad["overall_status"] == "blocked"
    assert "rep-1" in r_bad["gates"][6]["evidence_ids"]


def test_improvement_isolation_a20_guards_unapproved_and_adopted_proposals() -> None:
    # 1. Unapproved reject proposal leaving frozen run untouched -> pass
    snap, meta = _build_full_ready_snapshot(reconciled_months=3)
    snap["records"].append(
        _rec(
            "imp-1",
            "improve",
            {
                "status": "complete",
                "gaps": [],
                "start_id": "start-1",
                "control": {"baseline_id": "rep-1", "candidate_id": "rep-cand"},
                "decision": "reject",
                "activated": False,
                "requires_revalidation": True,
            },
            created_at="2026-04-01T00:00:00+00:00",
        )
    )
    r_ok = prelive_readiness.evaluate_prelive_readiness(snap, draft_meta=meta)
    assert r_ok["gates"][7]["status"] == "pass"

    # 2. Directly activated improvement -> blocked
    snap_act, meta_act = _build_full_ready_snapshot(reconciled_months=3)
    snap_act["records"].append(
        _rec(
            "imp-hot",
            "improve",
            {
                "status": "complete",
                "gaps": [],
                "start_id": "start-1",
                "control": {"baseline_id": "rep-1", "candidate_id": "rep-cand"},
                "decision": "adopt",
                "activated": True,
                "requires_revalidation": True,
            },
        )
    )
    r_act = prelive_readiness.evaluate_prelive_readiness(snap_act, draft_meta=meta_act)
    assert r_act["gates"][7]["status"] == "blocked"
    assert r_act["overall_status"] == "blocked"

    # 3. Adopted improvement WITHOUT candidate new-version review + decide -> blocked
    snap_adopt, meta_adopt = _build_full_ready_snapshot(reconciled_months=3)
    snap_adopt["records"].append(
        _rec(
            "imp-adopt",
            "improve",
            {
                "status": "complete",
                "gaps": [],
                "start_id": "start-1",
                "control": {"baseline_id": "rep-1", "candidate_id": "rep-cand-2"},
                "decision": "adopt",
                "activated": False,
                "requires_revalidation": True,
            },
        )
    )
    r_adopt_unrev = prelive_readiness.evaluate_prelive_readiness(snap_adopt, draft_meta=meta_adopt)
    assert r_adopt_unrev["gates"][7]["status"] == "blocked"

    # 4. Adopted improvement WITH independent review(pass) + decide(approve) on candidate -> pass
    snap_adopt["records"].extend(
        [
            _rec(
                "rev-cand-2",
                "review",
                {
                    "status": "complete",
                    "gaps": [],
                    "run_id": "rep-cand-2",
                    "version": "rep-cand-2",
                    "reviewer": "reviewer-indep",
                    "conclusion": "pass",
                    "independent": True,
                },
                actor="reviewer-indep",
            ),
            _rec(
                "dec-cand-2",
                "decide",
                {
                    "status": "complete",
                    "gaps": [],
                    "review_id": "rev-cand-2",
                    "run_id": "rep-cand-2",
                    "decision": "approve",
                    "independent": True,
                },
            ),
        ]
    )
    r_adopt_ok = prelive_readiness.evaluate_prelive_readiness(snap_adopt, draft_meta=meta_adopt)
    assert r_adopt_ok["gates"][7]["status"] == "pass"


def test_build_prelive_audit_pack_is_deterministic_json_and_markdown() -> None:
    snap, meta = _build_full_ready_snapshot(reconciled_months=3)
    fixed_ts = "2026-04-01T12:00:00+00:00"

    pack_a = prelive_readiness.build_prelive_audit_pack(
        snap, draft_meta=meta, min_observation_months=3, generated_at=fixed_ts
    )
    pack_b = prelive_readiness.build_prelive_audit_pack(
        snap, draft_meta=meta, min_observation_months=3, generated_at=fixed_ts
    )
    assert pack_a == pack_b

    jp = pack_a["json_pack"]
    encoded = json.dumps(jp, ensure_ascii=False)
    assert json.loads(encoded) == jp
    assert jp["generated_at"] == fixed_ts
    assert jp["draft_id"] == "draft-gf-01"
    assert jp["version"] == "rep-1"
    assert jp["overall_status"] == "ready_for_live_review"
    assert jp["disclaimer"] == "仅供研究与模拟观察核对，不构成投资建议或自动实盘下单授权"
    assert jp["freeze_snapshot"]["account"] == "paper-etf-01"
    assert jp["freeze_snapshot"]["limits"]["max_order_value"] == 100000.0

    md = pack_a["markdown"]
    for token in (
        "A03",
        "A06/A07",
        "A08/A09",
        "A10/A11",
        "A12/A13",
        "A15/A16",
        "A18",
        "A20",
        "可进入实盘前评审",
        "510880.SH",
        "paper-etf-01",
        "仅供研究与模拟观察核对，不构成投资建议或自动实盘下单授权",
    ):
        assert token in md


def test_evaluate_draft_prelive_store_readonly_and_tenant_isolation(tmp_path: Path) -> None:
    store = Store(tmp_path / "state.json")
    draft_id = "draft-sample-tenant"
    store.data["research_drafts"] = {
        "alice": {
            "items": {
                draft_id: {
                    "id": draft_id,
                    "source_id": "dividend-sample",
                    "version": "A",
                    "question": "红利测试",
                    "as_of": "2026-04-01",
                    "generation": 0,
                }
            },
            "requests": {},
        }
    }
    store.data["research_rsi"] = {"alice": {draft_id: {"records": [], "requests": {}}}}
    store.save()

    before = copy.deepcopy(store.data)
    save_calls = 0
    original_save = store.save

    def _forbid_save() -> None:
        nonlocal save_calls
        save_calls += 1
        original_save()

    store.save = _forbid_save  # type: ignore[method-assign]

    # Owner succeeds (read-only) and sample draft is cleanly blocked at A03
    pack = prelive_readiness.evaluate_draft_prelive(
        store, draft_id, owner="alice", min_observation_months=3
    )
    assert pack["report"]["overall_status"] == "blocked"
    assert pack["report"]["gates"][0]["id"] == "source_authenticity"
    assert pack["report"]["gates"][0]["status"] == "blocked"
    assert pack["json_pack"]["draft_id"] == draft_id
    assert save_calls == 0
    assert store.data == before

    # Strict tenant isolation: another owner cannot read alice's draft
    with pytest.raises(StoreError) as exc_other:
        prelive_readiness.evaluate_draft_prelive(store, draft_id, owner="bob")
    assert exc_other.value.status == 404
    assert exc_other.value.code == "draft_not_found"

    # Empty owner fails closed with 403
    with pytest.raises(StoreError) as exc_auth:
        prelive_readiness.evaluate_draft_prelive(store, draft_id, owner="")
    assert exc_auth.value.status == 403

    # Invalid min_observation_months fails closed with 422
    with pytest.raises(StoreError) as exc_months:
        prelive_readiness.evaluate_draft_prelive(
            store, draft_id, owner="alice", min_observation_months=0
        )
    assert exc_months.value.status == 422
    assert save_calls == 0
    assert store.data == before

    # Verify global kill-switch stored via controls state blocks cleanly
    store.data["research_rsi_controls"] = {
        "alice": {
            "revision": 1,
            "global": {
                "research_paused": True,
                "simulation_paused": True,
                "revision": 1,
                "reason": "全局停机演练",
                "stop_at": datetime.now(UTC).isoformat(),
            },
            "projects": {},
        }
    }
    pack_stopped = prelive_readiness.evaluate_draft_prelive(
        store, draft_id, owner="alice", min_observation_months=6
    )
    assert pack_stopped["report"]["overall_status"] == "blocked"
    assert pack_stopped["report"]["observation_progress"]["target_months"] == 6
    assert any("全局停机演练" in r for r in pack_stopped["report"]["blocking_reasons"])
    assert controls.effective(store, "alice", draft_id)["research_paused"] is True
    assert save_calls == 0
