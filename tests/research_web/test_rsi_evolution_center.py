"""Tests for Wave 11 Track 2: L2 Reusable Asset Registry & L3 Research Progress Evaluator."""

from __future__ import annotations

import ast
import sqlite3
from copy import deepcopy
from pathlib import Path

import pytest

from app.research_web.research_rsi import evolution_center as ec
from app.research_web.store import Store


def _make_store(tmp_path: Path) -> Store:
    return Store(tmp_path / "rwb-store")


def _seed_rich_draft(
    store: Store,
    *,
    owner: str,
    draft_id: str,
    month: str = "2026-06",
    include_improve: bool = True,
    improve_decision: str = "adopt",
    include_approve: bool = True,
    include_failed_repro: bool = False,
) -> None:
    store.data.setdefault("research_drafts", {}).setdefault(owner, {"items": {}, "requests": {}})[
        "items"
    ][draft_id] = {
        "id": draft_id,
        "source_id": f"src-{draft_id}",
        "version": "v1",
        "generation": 0,
        "question": "红利指数 PB(LF) 60月分位择时",
        "as_of": f"{month}-28",
    }

    records: list[dict] = [
        {
            "id": f"{draft_id}-ext-1",
            "action": "extract",
            "actor": owner,
            "created_at": f"{month}-05T08:00:00+00:00",
            "mode": "real",
            "generation": 0,
            "inputs": [],
            "result": {
                "status": "partial",
                "source_id": f"src-{draft_id}",
                "version": "v1",
                "items": [],
                "gaps": [{"blocked": "pending"}],
            },
        },
        {
            "id": f"{draft_id}-ver-1",
            "action": "verify",
            "actor": owner,
            "created_at": f"{month}-06T09:00:00+00:00",
            "mode": "real",
            "generation": 0,
            "inputs": [f"{draft_id}-ext-1"],
            "result": {
                "status": "complete",
                "source_id": f"src-{draft_id}",
                "version": "v1",
                "extract_id": f"{draft_id}-ext-1",
                "gaps": [],
                "items": [
                    {
                        "id": f"item-rule-{draft_id}",
                        "kind": "rule",
                        "page": 3,
                        "locator": "表2-估值择时规则",
                        "quote": "过去60个月PB(LF)分位>=80%时下月减仓20%",
                        "rule": "PB(LF) 60个月含当期分位 >= 80% 下期减仓 20%",
                        "key": True,
                        "verification": {
                            "decision": "confirmed",
                            "actor": owner,
                            "at": f"{month}-06T09:00:00+00:00",
                            "reason": "与原文第3页完全一致",
                        },
                        "data_rule": {
                            "strategy": "pb_lf_60_inclusive_full",
                            "market": "H00922.CSI",
                            "fields": ["pb_lf"],
                            "end_month": month,
                            "months": 60,
                            "frequency": "monthly",
                            "decision": "month_end_utc",
                        },
                    },
                    {
                        "id": f"item-unconfirmed-{draft_id}",
                        "kind": "rule",
                        "page": 4,
                        "locator": "附录",
                        "quote": "未核实草稿句",
                        "rule": "不应被沉淀的未核实条款",
                        "key": False,
                        "verification": {
                            "decision": "pending",
                            "actor": None,
                            "at": None,
                            "reason": "",
                        },
                    },
                ],
            },
        },
        {
            "id": f"{draft_id}-cov-1",
            "action": "check_data",
            "actor": owner,
            "created_at": f"{month}-07T10:00:00+00:00",
            "mode": "real",
            "generation": 0,
            "inputs": [f"{draft_id}-ver-1"],
            "result": {"status": "complete", "gaps": []},
        },
    ]

    if include_failed_repro:
        records.append(
            {
                "id": f"{draft_id}-rep-blocked",
                "action": "reproduce",
                "actor": owner,
                "created_at": f"{month}-08T10:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": [f"{draft_id}-cov-1"],
                "result": {
                    "status": "blocked",
                    "gaps": [{"blocked": "missing data"}],
                },
            }
        )

    records.extend(
        [
            {
                "id": f"{draft_id}-rep-1",
                "action": "reproduce",
                "actor": owner,
                "created_at": f"{month}-10T10:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": [f"{draft_id}-cov-1"],
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "coverage_id": f"{draft_id}-cov-1",
                    "strategy_template": "pb_lf_60_inclusive_full",
                    "rule": "pb_lf_60_inclusive_full",
                    "variant": "original",
                    "source_market": "H00922.CSI",
                    "input_market": "H00922.CSI",
                    "target_market": None,
                    "sample_use": "holdout",
                    "sample_start": "2020-01",
                    "sample_end": month,
                    "parameters": {
                        "market": "H00922.CSI",
                        "threshold": 0.8,
                        "window": 60,
                        "reduction": 0.2,
                    },
                    "performance": {
                        "cagr": 0.124,
                        "max_drawdown": -0.092,
                        "sharpe_zero_rf": 1.18,
                    },
                },
            },
            {
                "id": f"{draft_id}-rev-1",
                "action": "review",
                "actor": "reviewer-1",
                "created_at": f"{month}-12T10:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": [f"{draft_id}-rep-1"],
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "run_id": f"{draft_id}-rep-1",
                    "conclusion": "pass",
                    "independent": True,
                    "counterexamples": ["极端高通胀周期 PB 分位钝化需人工复核"],
                },
            },
        ]
    )

    if include_approve:
        records.append(
            {
                "id": f"{draft_id}-dec-1",
                "action": "decide",
                "actor": owner,
                "created_at": f"{month}-14T10:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": [f"{draft_id}-rev-1"],
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "run_id": f"{draft_id}-rep-1",
                    "decision": "approve",
                },
            }
        )

    if include_improve:
        records.append(
            {
                "id": f"{draft_id}-imp-1",
                "action": "improve",
                "actor": owner,
                "created_at": f"{month}-20T10:00:00+00:00",
                "mode": "real",
                "generation": 0,
                "inputs": [f"{draft_id}-rep-1", f"{draft_id}-rev-1"],
                "result": {
                    "status": "complete",
                    "gaps": [],
                    "start_id": f"{draft_id}-start-1",
                    "review_id": f"{draft_id}-rev-1",
                    "decision": improve_decision,
                    "activated": False,
                    "requires_revalidation": True,
                    "cause": ["滑点", "税费"],
                    "reason": "将分位阈值从 0.80 调优至 0.75 以控制极端回撤",
                    "control": {
                        "baseline_id": f"{draft_id}-rep-1",
                        "candidate_id": f"{draft_id}-rep-cand",
                        "factor": "threshold",
                        "before": 0.8,
                        "after": 0.75,
                    },
                },
            }
        )

    store.data.setdefault("research_rsi", {}).setdefault(owner, {})[draft_id] = {
        "records": records,
        "requests": {},
    }


def test_sqlite_wal_and_register_dedup_and_validation(tmp_path: Path) -> None:
    store = _make_store(tmp_path)

    # Validation checks
    with pytest.raises(ValueError):
        ec.register_component(
            store,
            owner="alice",
            kind="rule",
            title="   ",
            summary="desc",
            source_draft_id="d1",
        )
    with pytest.raises(ValueError):
        ec.register_component(
            store,
            owner="alice",
            kind="rule",
            title="Valid Title",
            summary="desc",
            source_draft_id="",
        )
    with pytest.raises(ValueError):
        ec.register_component(
            store,
            owner="alice",
            kind="invalid_kind",
            title="Valid Title",
            summary="desc",
            source_draft_id="d1",
        )
    with pytest.raises(ValueError):
        ec.register_component(
            store,
            owner="alice",
            kind="rule",
            title="Valid Title",
            summary="desc",
            source_draft_id="d1",
            lifecycle="bogus",
        )
    with pytest.raises(ValueError):
        ec.register_component(
            store,
            owner="alice",
            kind="factor",
            title="Bad NaN",
            summary="desc",
            source_draft_id="d1",
            parameters={"x": float("nan")},
        )

    first = ec.register_component(
        store,
        owner="alice",
        kind="template_preset",
        title="PB 60M Timing",
        summary="v1 summary",
        source_draft_id="draft-1",
        source_version="rev-1",
        template_id="pb_lf_60_inclusive_full",
        parameters={"window": 60, "threshold": 0.8},
        evidence_refs=["rec-1"],
        tags=["dividend", "pb"],
        lifecycle="candidate",
    )
    assert first["version"] == 1
    assert first["adoption_count"] == 0
    assert first["lifecycle"] == "candidate"
    assert first["template_id"] == "pb_lf_60_inclusive_full"

    # DB exists at exact expected path and uses WAL journal mode
    db_file = Path(store.root) / "rsi_evolution_registry.sqlite3"
    assert db_file.exists()
    with sqlite3.connect(str(db_file)) as conn:
        mode = conn.execute("PRAGMA journal_mode;").fetchone()[0]
        assert str(mode).lower() == "wal"

    # Identical re-registration is idempotent without bumping version
    same = ec.register_component(
        store,
        owner="alice",
        kind="template_preset",
        title="PB 60M Timing",
        summary="v1 summary",
        source_draft_id="draft-1",
        source_version="rev-1",
        template_id="pb_lf_60_inclusive_full",
        parameters={"window": 60, "threshold": 0.8},
        evidence_refs=["rec-1"],
        tags=["dividend", "pb"],
        lifecycle="candidate",
    )
    assert same["component_id"] == first["component_id"]
    assert same["version"] == 1

    # Updated metadata deduplicates and bumps version cleanly
    bumped = ec.register_component(
        store,
        owner="alice",
        kind="template_preset",
        title="PB 60M Timing",
        summary="v2 improved summary",
        source_draft_id="draft-1",
        source_version="rev-2",
        template_id="pb_lf_60_inclusive_full",
        parameters={"window": 60, "threshold": 0.75},
        evidence_refs=["rec-2"],
        tags=["verified"],
        lifecycle="verified",
    )
    assert bumped["component_id"] == first["component_id"]
    assert bumped["version"] == 2
    assert bumped["lifecycle"] == "verified"
    assert set(bumped["evidence_refs"]) == {"rec-1", "rec-2"}
    assert set(bumped["tags"]) == {"dividend", "pb", "verified"}


def test_distill_from_draft_idempotent_provenance_and_fail_closed(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    _seed_rich_draft(store, owner="alice", draft_id="draft-alpha", month="2026-06")

    # Tenant isolation: Bob cannot distill Alice's draft
    with pytest.raises(KeyError, match="draft_not_found"):
        ec.distill_from_draft(store, owner="bob", draft_id="draft-alpha")

    # Draft with no usable RSI entries fails closed
    store.data["research_drafts"]["alice"]["items"]["draft-empty"] = {
        "id": "draft-empty",
        "source_id": "s-empty",
        "version": "v1",
        "generation": 0,
        "question": "empty",
        "as_of": "2026-06-01",
    }
    with pytest.raises(ValueError, match="draft_has_no_usable_rsi_entries"):
        ec.distill_from_draft(store, owner="alice", draft_id="draft-empty")

    # Distill rich draft
    res1 = ec.distill_from_draft(store, owner="alice", draft_id="draft-alpha")
    assert res1["draft_id"] == "draft-alpha"
    assert res1["created_count"] == 4
    assert res1["updated_count"] == 0
    kinds = {c["kind"] for c in res1["components"]}
    assert kinds == {"rule", "factor", "template_preset", "risk_guard"}

    # Verify real provenance & never includes unconfirmed items
    titles = [c["title"] for c in res1["components"]]
    assert not any("不应被沉淀" in t for t in titles)
    preset = next(c for c in res1["components"] if c["kind"] == "template_preset")
    assert preset["source_draft_id"] == "draft-alpha"
    assert preset["source_version"] == "draft-alpha-rep-1"
    assert preset["template_id"] == "pb_lf_60_inclusive_full"
    assert "draft-alpha-rep-1" in preset["evidence_refs"]
    assert "draft-alpha-rev-1" in preset["evidence_refs"]
    assert "draft-alpha-dec-1" in preset["evidence_refs"]
    assert preset["lifecycle"] == "verified"

    # Promote preset to adopted before re-distilling
    adopted = ec.update_component_lifecycle(
        store,
        owner="alice",
        component_id=preset["component_id"],
        lifecycle="adopted",
        note="用于新红利策略",
        target_draft_id="draft-beta",
    )
    assert adopted["lifecycle"] == "adopted"
    assert adopted["adoption_count"] == 1

    # Re-distilling is idempotent: no duplicate rows, does NOT downgrade adopted -> verified
    res2 = ec.distill_from_draft(store, owner="alice", draft_id="draft-alpha")
    assert res2["created_count"] == 0
    assert res2["updated_count"] == 4
    listed = ec.list_components(store, owner="alice")
    assert listed["total"] == 4
    preset_after = next(c for c in listed["items"] if c["component_id"] == preset["component_id"])
    assert preset_after["lifecycle"] == "adopted"
    assert preset_after["adoption_count"] == 1


def test_lifecycle_tenant_isolation_adoptions_and_list_filters(tmp_path: Path) -> None:
    store = _make_store(tmp_path)
    c1 = ec.register_component(
        store,
        owner="alice",
        kind="rule",
        title="估值分位减仓规则",
        summary="PB(LF) 超过 80% 分位减仓 20%",
        source_draft_id="draft-a1",
        tags=["valuation", "dividend"],
    )
    c2 = ec.register_component(
        store,
        owner="alice",
        kind="risk_guard",
        title="单笔下单限额",
        summary="单笔不超过 50 万",
        source_draft_id="draft-a2",
        lifecycle="verified",
        tags=["limit"],
    )
    ec.register_component(
        store,
        owner="bob",
        kind="rule",
        title="Bob Secret Rule",
        summary="private",
        source_draft_id="draft-b1",
    )

    # Bob cannot mutate Alice's component
    with pytest.raises(KeyError, match="component_not_found"):
        ec.update_component_lifecycle(
            store,
            owner="bob",
            component_id=c1["component_id"],
            lifecycle="verified",
        )

    # Alice adopts c1 twice on two target drafts
    upd1 = ec.update_component_lifecycle(
        store,
        owner="alice",
        component_id=c1["component_id"],
        lifecycle="adopted",
        note="第一次复用",
        target_draft_id="draft-target-1",
    )
    assert upd1["adoption_count"] == 1
    assert upd1["last_adoption"]["target_draft_id"] == "draft-target-1"

    upd2 = ec.update_component_lifecycle(
        store,
        owner="alice",
        component_id=c1["component_id"],
        lifecycle="adopted",
        note="第二次复用",
        target_draft_id="draft-target-2",
    )
    assert upd2["adoption_count"] == 2

    # Confirm adoption audit rows persisted in SQLite
    db_file = Path(store.root) / "rsi_evolution_registry.sqlite3"
    with sqlite3.connect(str(db_file)) as conn:
        rows = conn.execute(
            "SELECT target_draft_id, note FROM evolution_adoptions WHERE component_id = ? ORDER BY adopted_at ASC",
            (c1["component_id"],),
        ).fetchall()
    assert rows == [("draft-target-1", "第一次复用"), ("draft-target-2", "第二次复用")]

    # Listing & filtering strictly tenant-isolated
    alice_all = ec.list_components(store, owner="alice")
    assert alice_all["total"] == 2
    assert alice_all["counts_by_kind"] == {
        "rule": 1,
        "factor": 0,
        "template_preset": 0,
        "risk_guard": 1,
    }
    assert alice_all["counts_by_lifecycle"]["adopted"] == 1
    assert alice_all["counts_by_lifecycle"]["verified"] == 1

    bob_all = ec.list_components(store, owner="bob")
    assert bob_all["total"] == 1
    assert bob_all["items"][0]["title"] == "Bob Secret Rule"

    filtered_q = ec.list_components(store, owner="alice", q="50 万")
    assert filtered_q["total"] == 1
    assert filtered_q["items"][0]["component_id"] == c2["component_id"]

    filtered_lc = ec.list_components(store, owner="alice", lifecycle="adopted")
    assert filtered_lc["total"] == 1
    assert filtered_lc["items"][0]["component_id"] == c1["component_id"]


def test_compute_research_progress_honest_zero_denominators_and_longitudinal_trend(
    tmp_path: Path,
) -> None:
    store = _make_store(tmp_path)
    snapshot_before = deepcopy(store.data)

    # Empty owner -> strictly read-only, no DB created, rates are None, insufficient_history
    empty = ec.compute_research_progress(store, owner="alice", months=6)
    assert not (Path(store.root) / "rsi_evolution_registry.sqlite3").exists()
    assert store.data == snapshot_before
    assert empty["total_drafts"] == 0
    assert empty["verification_rate"] is None
    assert empty["reproduction_pass_rate"] is None
    assert empty["approval_rate"] is None
    assert empty["improvement_adoption_rate"] is None
    assert empty["monthly_trend"] == []
    assert empty["maturity_status"] == "insufficient_history"

    # Seed 2 drafts across 2 months for Alice (1 with blocked + complete repro, no approve yet -> building)
    _seed_rich_draft(
        store,
        owner="alice",
        draft_id="d-2026-04",
        month="2026-04",
        include_improve=False,
        include_approve=False,
        include_failed_repro=True,
    )
    _seed_rich_draft(
        store,
        owner="alice",
        draft_id="d-2026-05",
        month="2026-05",
        include_improve=True,
        improve_decision="reject",
        include_approve=False,
    )
    # Seed Bob's approved draft & component to confirm zero cross-tenant bleed
    _seed_rich_draft(store, owner="bob", draft_id="d-bob-1", month="2026-05")
    ec.distill_from_draft(store, owner="bob", draft_id="d-bob-1")

    building = ec.compute_research_progress(store, owner="alice", months=6)
    assert building["total_drafts"] == 2
    assert building["verified_drafts"] == 2
    assert building["reproduced_drafts"] == 2
    assert building["approved_drafts"] == 0
    assert building["improved_drafts"] == 0
    assert building["verification_rate"] == 1.0
    # 3 reproduce runs total (1 blocked + 2 complete) -> 2/3
    assert building["reproduction_pass_rate"] == round(2 / 3, 4)
    assert building["approval_rate"] == 0.0
    # 1 improve decision (reject), 0 adopted -> 0.0
    assert building["improvement_adoption_rate"] == 0.0
    assert building["reusable_components_total"] == 0
    assert building["maturity_status"] == "building"
    assert [b["month"] for b in building["monthly_trend"]] == ["2026-04", "2026-05"]

    # Add an approved & improved draft for Alice and distill -> compounding
    _seed_rich_draft(
        store,
        owner="alice",
        draft_id="d-2026-06",
        month="2026-06",
        include_improve=True,
        improve_decision="adopt",
        include_approve=True,
    )
    distilled = ec.distill_from_draft(store, owner="alice", draft_id="d-2026-06")
    ec.update_component_lifecycle(
        store,
        owner="alice",
        component_id=distilled["components"][0]["component_id"],
        lifecycle="adopted",
        target_draft_id="d-2026-07",
    )

    compounding = ec.compute_research_progress(store, owner="alice", months=2)
    assert compounding["total_drafts"] == 3
    assert compounding["approved_drafts"] == 1
    assert compounding["improved_drafts"] == 1
    assert compounding["improvement_adoption_rate"] == 0.5
    assert compounding["reusable_components_total"] == 4
    assert compounding["verified_components_count"] == 4
    assert compounding["total_adoptions"] == 1
    assert compounding["maturity_status"] == "compounding"
    # Capped to months=2 chronological most recent buckets
    assert len(compounding["monthly_trend"]) == 2
    assert compounding["monthly_trend"][0]["month"] < compounding["monthly_trend"][1]["month"]


def test_evolution_center_uses_stdlib_only_and_standard_logging() -> None:
    module_path = Path(ec.__file__)
    tree = ast.parse(module_path.read_text(encoding="utf-8"))
    allowed_roots = {
        "__future__",
        "collections",
        "contextlib",
        "copy",
        "datetime",
        "hashlib",
        "json",
        "logging",
        "math",
        "pathlib",
        "re",
        "sqlite3",
        "typing",
        "uuid",
    }
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                assert alias.name.split(".")[0] in allowed_roots
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            assert node.module.split(".")[0] in allowed_roots
