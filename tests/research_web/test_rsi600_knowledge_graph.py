"""Comprehensive unit & HTTP integration tests for RSI Pillar 5 (Knowledge Graph & Lineage).

Covers:
- SQLite WAL persistence & strict tenant isolation
- All 9 report categories, Q65 dedup (exact_duplicate / layout_variant / content_revision / secondary_citation),
  full_text_available honesty guard, L0->L1->L2->L3 tier promotion
- Bidirectional report<->method lineage (7 Q68 relations), Q21 equivalent_reuse non-inheritance,
  Q22/Q521-Q522 BFS revision/invalidation propagation with cycle guard, snapshots & isolated independent branches
- Entity registry, time-bounded aliases, Q162 reversible merge audit
- Directed typed edges with explicit unknown exposure_ratio (None != 0), conflict detection,
  and Q165 multi-hop propagation (cycles, double-counting, automatic halt on unknown exposure or mechanism_hypothesis)
- Q23/Q70 Obsidian deterministic vault export & non-mutating candidate_review annotation intake
- FastAPI HTTP router endpoints & fail-closed auth
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_knowledge import (
    DB_FILENAME,
    REPORT_CATEGORIES,
    add_entity_alias,
    create_edge,
    create_entity,
    create_lineage_link,
    export_obsidian_vault_bundle,
    get_graph,
    get_lineage,
    get_method,
    get_report,
    import_obsidian_annotation,
    ingest_report,
    list_obsidian_annotations,
    list_reports,
    merge_entities,
    promote_report_tier,
    record_revision_or_invalidation,
    register_method,
    resolve_entity_alias,
    revert_entity_merge,
    router,
    simulate_propagation,
)
from app.research_web.store import Store, StoreError

API_PREFIX = "/api/research/rsi-knowledge"


def _build_client(
    store: Store,
    monkeypatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    app = FastAPI()
    app.include_router(router)
    app.state.research = SimpleNamespace(store=store)
    app.state.report_principal_resolver = (
        (lambda _request: {"principal_id": principal_id}) if principal_id is not None else None
    )

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(status_code=exc.status, content={"code": exc.code, "detail": str(exc)})

    return TestClient(app)


def test_sqlite_wal_mode_and_all_nine_categories(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    for idx, cat in enumerate(REPORT_CATEGORIES):
        saved = ingest_report(
            store,
            owner="alice",
            title=f"{cat} 深度研究报告 #{idx}",
            category=cat,
            author="研究员A",
            published_date="2026-12-01",
            abstract=f"{cat} 摘要内容 {idx}",
            full_text=f"{cat} 完整正文内容，用于测试全量分类与 WAL 存储 {idx}",
        )
        assert saved["category"] == cat
        assert saved["tier"] == "L0_indexed"
        assert saved["full_text_available"] is True
        assert saved["dedup_status"] == "unique"

    db_file = Path(store.root) / DB_FILENAME
    assert db_file.is_file()
    conn = sqlite3.connect(str(db_file))
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()
    assert str(mode).lower() == "wal"

    listed = list_reports(store, owner="alice")
    assert len(listed["items"]) == 9
    for cat in REPORT_CATEGORIES:
        assert listed["category_counts"][cat] == 1


def test_report_dedup_four_modes_and_full_text_honesty_guard(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")

    # 1. Base unique report with full text
    base = ingest_report(
        store,
        owner="alice",
        title="红利质量因子月度复盘",
        category="quant",
        author="张三",
        published_date="2026-11-15",
        abstract="红利质量组合在利率下行周期表现稳健。",
        full_text="红利质量组合在利率下行周期表现稳健，样本区间2015-2026年化超额6.2%。",
        source_ref="broker:gf:20261115",
    )
    assert base["dedup_status"] == "unique"
    assert base["full_text_available"] is True
    assert base["exploration_budget"] == "priority_core"

    # 2. Exact duplicate (identical raw full_text)
    dup = ingest_report(
        store,
        owner="alice",
        title="红利质量因子月度复盘",
        category="quant",
        author="张三",
        published_date="2026-11-15",
        full_text="红利质量组合在利率下行周期表现稳健，样本区间2015-2026年化超额6.2%。",
    )
    assert dup["dedup_status"] == "exact_duplicate"
    assert dup["canonical_report_id"] == base["report_id"]
    assert dup["created"] is False

    # 3. Layout variant (same normalized text, different spacing/punctuation/newlines)
    layout = ingest_report(
        store,
        owner="alice",
        title="红利质量因子月度复盘（OCR重排）",
        category="quant",
        author="张三",
        published_date="2026-11-15",
        full_text="红利质量组合在利率下行周期表现稳健\n\n样本区间 2015 - 2026 年化超额 6.2% !",
    )
    assert layout["dedup_status"] == "layout_variant"
    assert layout["canonical_report_id"] == base["report_id"]
    assert layout["created"] is True

    # 4. Content revision (same title + author + date, revised text)
    rev = ingest_report(
        store,
        owner="alice",
        title="红利质量因子月度复盘",
        category="quant",
        author="张三",
        published_date="2026-11-15",
        full_text="红利质量组合修订版：剔除金融地产后样本区间年化超额调整为5.4%。",
    )
    assert rev["dedup_status"] == "content_revision"
    assert rev["canonical_report_id"] == base["report_id"]

    # 5. Secondary citation referencing origin report
    sec = ingest_report(
        store,
        owner="alice",
        title="转引点评：红利质量因子研究梳理",
        category="strategy",
        author="李四",
        published_date="2026-11-20",
        abstract="基于原报告观点做二次梳理。",
        cited_origin_ref="broker:gf:20261115",
        full_text_available=True,  # Optimistic claim WITHOUT full_text -> MUST be downgraded!
    )
    assert sec["dedup_status"] == "secondary_citation"
    assert sec["canonical_report_id"] == base["report_id"]
    assert sec["full_text_available"] is False
    assert sec["full_text_claim_downgraded"] is True

    # Abstract-only report can promote L0 -> L1, but MUST fail L1 -> L2 without full text
    sec_l1 = promote_report_tier(
        store,
        owner="alice",
        report_id=sec["report_id"],
        target_tier="L1_extracted",
        claims=["转引报告核心观点"],
    )
    assert sec_l1["tier"] == "L1_extracted"
    with pytest.raises(ValueError, match="仅标题/摘要研报不可升级"):
        promote_report_tier(
            store,
            owner="alice",
            report_id=sec["report_id"],
            target_tier="L2_reproduced",
            methods=["m_stub"],
            evidence_anchors=["p1"],
        )

    # Full-text report promotes cleanly L0 -> L1 -> L2 -> L3
    p1 = promote_report_tier(
        store,
        owner="alice",
        report_id=base["report_id"],
        target_tier="L1_extracted",
        claims=["利率下行利好红利质量"],
        formulas=["score = z(dividend_yield) + z(roe)"],
    )
    p2 = promote_report_tier(
        store,
        owner="alice",
        report_id=base["report_id"],
        target_tier="L2_reproduced",
        methods=["dividend_quality_v1"],
        evidence_anchors=["table-3-monthly-ic"],
    )
    p3 = promote_report_tier(
        store,
        owner="alice",
        report_id=base["report_id"],
        target_tier="L3_tracked",
        evidence_anchors=["live-paper-track-2026Q4"],
    )
    assert (p1["tier"], p2["tier"], p3["tier"]) == ("L1_extracted", "L2_reproduced", "L3_tracked")
    assert len(p3["tier_history"]) == 4

    # Downgrade must be rejected
    with pytest.raises(ValueError, match="仅允许向上升级"):
        promote_report_tier(
            store, owner="alice", report_id=base["report_id"], target_tier="L1_extracted"
        )


def test_lineage_q21_non_inheritance_and_q22_bfs_invalidation_with_cycle_guard(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")

    origin_rpt = ingest_report(
        store,
        owner="alice",
        title="PB-ROE 估值框架原始研报",
        category="strategy",
        full_text="原始研报正文内容...",
    )
    indep_rpt = ingest_report(
        store,
        owner="alice",
        title="独立商品周期研究",
        category="commodity",
        full_text="完全独立分支正文内容...",
    )

    m_origin = register_method(
        store,
        owner="alice",
        name="PB-ROE 核心方法",
        formula="z(ROE) - z(PB)",
        source_report_id=origin_rpt["report_id"],
        validity_status="approved",
        approval_status="approved",
    )
    m_reuse = register_method(
        store,
        owner="alice",
        name="港股 PB-ROE 等价复用",
        formula="z(ROE) - z(PB)",
        validity_status="unverified",
        approval_status="pending",
    )
    m_downstream = register_method(
        store,
        owner="alice",
        name="红利+PB-ROE 复合策略",
        validity_status="approved",
        approval_status="approved",
    )
    m_indep_verify = register_method(
        store,
        owner="alice",
        name="独立外部复核样本",
        validity_status="approved",
        approval_status="approved",
    )
    m_unrelated = register_method(
        store,
        owner="alice",
        name="独立原油动量策略",
        source_report_id=indep_rpt["report_id"],
        validity_status="approved",
        approval_status="approved",
    )

    # Link origin_rpt -> m_origin -> m_reuse (equivalent_reuse) -> m_downstream -> m_origin (cycle!)
    create_lineage_link(
        store,
        owner="alice",
        source_node_id=origin_rpt["report_id"],
        target_node_id=m_origin["method_id"],
        relation_type="origin",
    )
    reuse_link = create_lineage_link(
        store,
        owner="alice",
        source_node_id=m_origin["method_id"],
        target_node_id=m_reuse["method_id"],
        relation_type="equivalent_reuse",
        validity_inherited=True,  # Attempt to inherit -> MUST be blocked (Q21)
    )
    assert reuse_link["validity_inherited"] is False
    assert reuse_link["validity_inheritance_blocked"] is True
    # Target method validity & approval MUST remain unverified/pending!
    m_reuse_after = get_method(store, owner="alice", method_id=m_reuse["method_id"])
    assert m_reuse_after["validity_status"] == "unverified"
    assert m_reuse_after["approval_status"] == "pending"

    create_lineage_link(
        store,
        owner="alice",
        source_node_id=m_reuse["method_id"],
        target_node_id=m_downstream["method_id"],
        relation_type="variant",
    )
    # Introduce a cycle back to m_origin to test BFS cycle guard
    create_lineage_link(
        store,
        owner="alice",
        source_node_id=m_downstream["method_id"],
        target_node_id=m_origin["method_id"],
        relation_type="cross_market_migration",
    )
    # Independent verification branch should NOT be invalidated as downstream derivation
    create_lineage_link(
        store,
        owner="alice",
        source_node_id=m_origin["method_id"],
        target_node_id=m_indep_verify["method_id"],
        relation_type="independent_verification",
    )
    # Unrelated branch
    create_lineage_link(
        store,
        owner="alice",
        source_node_id=indep_rpt["report_id"],
        target_node_id=m_unrelated["method_id"],
        relation_type="origin",
    )

    # Trigger invalidation on origin_rpt
    event = record_revision_or_invalidation(
        store,
        owner="alice",
        node_id=origin_rpt["report_id"],
        reason="财务口径发生前视偏差修正",
        severity="invalidation",
    )
    assert event["trigger_new_status"] == "invalidated"
    assert set(event["affected_node_ids"]) == {
        m_origin["method_id"],
        m_reuse["method_id"],
        m_downstream["method_id"],
    }
    assert len(event["cycles_detected"]) == 1
    # Historical snapshot preserves pre-invalidation approved status
    assert (
        event["historical_snapshot"]["affected"][m_origin["method_id"]]["validity_status"]
        == "approved"
    )
    assert (
        event["historical_snapshot"]["affected"][m_downstream["method_id"]]["validity_status"]
        == "approved"
    )

    # Verify DB mutations
    assert (
        get_report(store, owner="alice", report_id=origin_rpt["report_id"])["status"]
        == "invalidated"
    )
    assert (
        get_method(store, owner="alice", method_id=m_origin["method_id"])["validity_status"]
        == "needs_revalidation"
    )
    assert (
        get_method(store, owner="alice", method_id=m_reuse["method_id"])["validity_status"]
        == "needs_revalidation"
    )
    assert (
        get_method(store, owner="alice", method_id=m_downstream["method_id"])["validity_status"]
        == "needs_revalidation"
    )

    # Independent verification & unrelated branch MUST stay completely unaffected!
    assert (
        get_method(store, owner="alice", method_id=m_indep_verify["method_id"])["validity_status"]
        == "approved"
    )
    assert (
        get_method(store, owner="alice", method_id=m_unrelated["method_id"])["validity_status"]
        == "approved"
    )
    assert get_report(store, owner="alice", report_id=indep_rpt["report_id"])["status"] == "active"

    # Bidirectional lineage lookup works from both sides
    lin = get_lineage(store, owner="alice", node_id=m_origin["method_id"])
    assert len(lin["upstream"]) >= 1
    assert len(lin["downstream"]) >= 1
    assert len(lin["revision_events"]) == 1


def test_graph_aliases_reversible_merge_and_multihop_propagation_guardrails(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")

    e_lithium = create_entity(
        store,
        owner="alice",
        entity_type="product",
        canonical_name="电池级碳酸锂",
        aliases=[
            {
                "alias_name": "工业级碳酸锂旧口径",
                "valid_from": "2020-01-01",
                "valid_to": "2023-12-31",
            }
        ],
    )
    e_cathode = create_entity(
        store, owner="alice", entity_type="industry", canonical_name="正极材料"
    )
    e_cell = create_entity(
        store,
        owner="alice",
        entity_type="company",
        canonical_name="宁德时代",
        ticker_or_code="300750.SZ",
    )
    e_cell_dup = create_entity(
        store, owner="alice", entity_type="company", canonical_name="CATL-重复录入"
    )
    e_ev = create_entity(store, owner="alice", entity_type="industry", canonical_name="新能源整车")
    e_macro = create_entity(
        store, owner="alice", entity_type="macro_indicator", canonical_name="海外新能源补贴政策"
    )

    # Time-bounded alias resolution (Q162)
    add_entity_alias(
        store,
        owner="alice",
        entity_id=e_cell["entity_id"],
        alias_name="宁王",
        valid_from="2021-01-01",
    )
    assert (
        resolve_entity_alias(store, owner="alice", name="工业级碳酸锂旧口径", as_of="2022-06-01")[
            "entity_id"
        ]
        == e_lithium["entity_id"]
    )
    assert (
        resolve_entity_alias(store, owner="alice", name="工业级碳酸锂旧口径", as_of="2025-01-01")
        is None
    )
    assert (
        resolve_entity_alias(store, owner="alice", name="宁王", as_of="2026-01-01")["entity_id"]
        == e_cell["entity_id"]
    )

    # Edges:
    # 1) Known numeric path: lithium --cost_input (-1, exp=0.5, lag=15)--> cathode --supplies (+1, exp=0.4, lag=30)--> cell_dup
    # 2) Direct path creating diamond (double-counting) with UNKNOWN exposure: lithium --cost_input (-1, exp=None)--> cell
    # 3) Mechanism hypothesis path: cell --supplies (+1, exp=0.6, evidence=mechanism_hypothesis)--> ev
    # 4) Cycle back: ev --depends_on (+1, exp=0.2)--> lithium
    # 5) Conflict edge: macro --macro_drives (+1) AND (-1) --> ev
    create_edge(
        store,
        owner="alice",
        source_entity_id=e_lithium["entity_id"],
        target_entity_id=e_cathode["entity_id"],
        relation_type="cost_input",
        direction="-1",
        exposure_ratio=0.5,
        lag_days=15,
        offset_factors=["碳酸锂期货套保"],
        evidence_level="fact",
        source_ref="ann:2026-q1",
    )
    edge_to_dup = create_edge(
        store,
        owner="alice",
        source_entity_id=e_cathode["entity_id"],
        target_entity_id=e_cell_dup["entity_id"],
        relation_type="supplies",
        direction="+1",
        exposure_ratio=0.4,
        lag_days=30,
        offset_factors=["长协顺价机制"],
        evidence_level="statistical",
    )
    edge_unknown_exp = create_edge(
        store,
        owner="alice",
        source_entity_id=e_lithium["entity_id"],
        target_entity_id=e_cell["entity_id"],
        relation_type="cost_input",
        direction="-1",
        exposure_ratio=None,  # Explicitly UNKNOWN, NEVER 0!
        lag_days=20,
        evidence_level="fact",
    )
    assert edge_unknown_exp["exposure_ratio"] is None
    assert edge_unknown_exp["exposure_status"] == "unknown"

    # Reversible merge: merge e_cell_dup into e_cell -> redirects edge_to_dup to e_cell
    merge_rec = merge_entities(
        store,
        owner="alice",
        source_entity_id=e_cell_dup["entity_id"],
        target_entity_id=e_cell["entity_id"],
        reason="统一中英文别名实体",
    )
    assert merge_rec["redirected_edge_count"] == 1
    assert (
        resolve_entity_alias(store, owner="alice", name="CATL-重复录入")["entity_id"]
        == e_cell["entity_id"]
    )

    # Mechanism hypothesis & cycle edge
    create_edge(
        store,
        owner="alice",
        source_entity_id=e_cell["entity_id"],
        target_entity_id=e_ev["entity_id"],
        relation_type="supplies",
        direction="+1",
        exposure_ratio=0.6,
        lag_days=45,
        evidence_level="mechanism_hypothesis",
    )
    create_edge(
        store,
        owner="alice",
        source_entity_id=e_ev["entity_id"],
        target_entity_id=e_lithium["entity_id"],
        relation_type="depends_on",
        direction="+1",
        exposure_ratio=0.2,
        lag_days=10,
        evidence_level="statistical",
    )

    # Opposite-direction edges trigger automatic conflict detection
    create_edge(
        store,
        owner="alice",
        source_entity_id=e_macro["entity_id"],
        target_entity_id=e_ev["entity_id"],
        relation_type="macro_drives",
        direction="+1",
        exposure_ratio=0.3,
        evidence_level="conditional_causal",
    )
    conflict_edge = create_edge(
        store,
        owner="alice",
        source_entity_id=e_macro["entity_id"],
        target_entity_id=e_ev["entity_id"],
        relation_type="macro_drives",
        direction="-1",
        exposure_ratio=0.3,
        evidence_level="conditional_causal",
    )
    assert conflict_edge["conflict_status"] == "detected"

    # Multi-hop propagation from lithium (+1 shock, mag=10.0, max_hops=4)
    prop = simulate_propagation(
        store,
        owner="alice",
        start_entity_id=e_lithium["entity_id"],
        shock_direction="+1",
        shock_magnitude=10.0,
        max_hops=4,
    )
    # 1. Exact numeric path: lithium -> cathode -> cell (0.5 * 0.4 * 10 = 2.0, dir=-1, lag=45)
    numeric_cell_paths = [
        p
        for p in prop["paths"]
        if p["target_entity_id"] == e_cell["entity_id"] and p["hop_count"] == 2
    ]
    assert len(numeric_cell_paths) == 1
    assert numeric_cell_paths[0]["qualitative_direction"] == "-1"
    assert numeric_cell_paths[0]["cumulative_lag_days"] == 45
    assert numeric_cell_paths[0]["estimated_magnitude"] == pytest.approx(2.0)
    assert numeric_cell_paths[0]["numerical_extrapolation_stopped"] is False
    assert set(numeric_cell_paths[0]["offset_factors"]) == {"碳酸锂期货套保", "长协顺价机制"}

    # 2. Unknown exposure path: lithium -> cell (hop 1) MUST halt numerical extrapolation (NOT 0!)
    unknown_cell_paths = [
        p
        for p in prop["paths"]
        if p["target_entity_id"] == e_cell["entity_id"] and p["hop_count"] == 1
    ]
    assert len(unknown_cell_paths) == 1
    assert unknown_cell_paths[0]["estimated_magnitude"] is None
    assert unknown_cell_paths[0]["numerical_extrapolation_stopped"] is True
    assert "unknown_exposure_ratio" in (
        unknown_cell_paths[0]["numerical_extrapolation_stopped_reason"] or ""
    )

    # 3. Mechanism hypothesis path to EV MUST halt numerical extrapolation even when exposure_ratio=0.6
    ev_paths = [p for p in prop["paths"] if p["target_entity_id"] == e_ev["entity_id"]]
    assert len(ev_paths) >= 1
    for ev_p in ev_paths:
        assert ev_p["estimated_magnitude"] is None
        assert ev_p["numerical_extrapolation_stopped"] is True
        assert "mechanism_hypothesis_only" in (ev_p["numerical_extrapolation_stopped_reason"] or "")

    # 4. Double-counting warning for e_cell (arrived via 2 distinct paths) & cycle detection (ev -> lithium)
    assert any(w["entity_id"] == e_cell["entity_id"] for w in prop["double_counting_warnings"])
    assert len(prop["cycles_detected"]) >= 1

    # Revert the merge and verify edge & entity restoration (Q162)
    reverted = revert_entity_merge(store, owner="alice", merge_id=merge_rec["merge_id"])
    assert reverted["status"] == "reverted"
    assert reverted["restored_edge_count"] == 1
    graph_after = get_graph(store, owner="alice")
    restored_edge = next(e for e in graph_after["edges"] if e["edge_id"] == edge_to_dup["edge_id"])
    assert restored_edge["target_entity_id"] == e_cell_dup["entity_id"]


def test_obsidian_deterministic_export_and_non_mutating_candidate_queue(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")

    rpt = ingest_report(
        store,
        owner="alice",
        title="宏观流动性拐点研报",
        category="macro",
        published_date="2026-10-01",
        full_text="宏观流动性指标与权益估值中枢关系正文。",
        source_ref="broker:citic:20261001",
    )
    mth = register_method(
        store,
        owner="alice",
        name="M1-M2 剪刀差择时",
        formula="m1_yoy - m2_yoy > 0",
        source_report_id=rpt["report_id"],
        validity_status="approved",
        approval_status="approved",
    )
    create_lineage_link(
        store,
        owner="alice",
        source_node_id=rpt["report_id"],
        target_node_id=mth["method_id"],
        relation_type="origin",
    )
    e1 = create_entity(store, owner="alice", entity_type="macro_indicator", canonical_name="M1增速")
    e2 = create_entity(store, owner="alice", entity_type="industry", canonical_name="成长科技")
    create_edge(
        store,
        owner="alice",
        source_entity_id=e1["entity_id"],
        target_entity_id=e2["entity_id"],
        relation_type="macro_drives",
        direction="+1",
        exposure_ratio=None,
        evidence_level="statistical",
        source_ref="broker:citic:20261001",
    )

    bundle1 = export_obsidian_vault_bundle(store, owner="alice", as_of="2026-12-31")
    bundle2 = export_obsidian_vault_bundle(store, owner="alice", as_of="2026-12-31")
    assert bundle1 == bundle2
    assert bundle1["note_count"] == 4

    for note in bundle1["notes"]:
        md = note["markdown"]
        assert md.startswith("---\n")
        for fm_key in ("id:", "type:", "as_of:", "evidence_level:", "source_ref:"):
            assert fm_key in md

    method_note = next(n for n in bundle1["notes"] if n["node_id"] == mth["method_id"])
    assert f"[[reports/{rpt['report_id']}|" in method_note["markdown"]
    entity_note = next(n for n in bundle1["notes"] if n["node_id"] == e1["entity_id"])
    assert f"[[entities/{e2['entity_id']}|" in entity_note["markdown"]
    assert "exposure=`unknown`" in entity_note["markdown"]

    # Import annotation with proposed formula/param edits -> MUST queue only, NEVER mutate formal method (Q23)
    queued = import_obsidian_annotation(
        store,
        owner="alice",
        target_id=mth["method_id"],
        markdown_note=(
            "formula: m1_yoy - m2_yoy > 1.5\n"
            "param: lag_months=2\n"
            f"> 建议补充新口径对比 [[reports/{rpt['report_id']}]]"
        ),
        author="obsidian_user",
    )
    assert queued["queue_status"] == "candidate_review"
    assert queued["formal_node_mutated"] is False
    assert len(queued["parsed_proposals"]) >= 3

    formal_method = get_method(store, owner="alice", method_id=mth["method_id"])
    assert formal_method["formula"] == "m1_yoy - m2_yoy > 0"
    assert formal_method["validity_status"] == "approved"
    assert formal_method["approval_status"] == "approved"

    ann_list = list_obsidian_annotations(store, owner="alice")
    assert len(ann_list["items"]) == 1


def test_http_routes_lifecycle_auth_and_tenant_isolation(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    anon = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)

    # Fail-closed 403 for anonymous in tenant mode
    for method, url, payload in [
        ("GET", f"{API_PREFIX}/overview", None),
        ("GET", f"{API_PREFIX}/reports", None),
        ("POST", f"{API_PREFIX}/reports", {"title": "x", "category": "quant"}),
        ("GET", f"{API_PREFIX}/graph", None),
        ("GET", f"{API_PREFIX}/obsidian/export", None),
    ]:
        res = anon.request(method, url, json=payload)
        assert res.status_code == 403, f"{method} {url} -> {res.status_code}"

    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    # Alice creates report, promotes it, creates method + link, invalidates, builds graph & exports Obsidian
    r_rpt = alice.post(
        f"{API_PREFIX}/reports",
        json={
            "title": "全链路HTTP测试研报",
            "category": "quant",
            "author": "Alice",
            "published_date": "2026-12-10",
            "full_text": "完整正文内容用于HTTP端到端测试。",
        },
    )
    assert r_rpt.status_code == 201, r_rpt.text
    report_id = r_rpt.json()["report_id"]

    r_prom = alice.post(
        f"{API_PREFIX}/reports/{report_id}/promote",
        json={"target_tier": "L1_extracted", "claims": ["核心论断A"], "evidence_anchors": ["p2"]},
    )
    assert r_prom.status_code == 200
    assert r_prom.json()["tier"] == "L1_extracted"

    r_mth = alice.post(
        f"{API_PREFIX}/lineage/methods",
        json={"name": "HTTP因子", "formula": "rank(mom)", "source_report_id": report_id},
    )
    assert r_mth.status_code == 201
    method_id = r_mth.json()["method_id"]

    r_lnk = alice.post(
        f"{API_PREFIX}/lineage/links",
        json={
            "source_node_id": report_id,
            "target_node_id": method_id,
            "relation_type": "equivalent_reuse",
            "validity_inherited": True,
        },
    )
    assert r_lnk.status_code == 201
    assert r_lnk.json()["validity_inherited"] is False

    r_lin = alice.get(f"{API_PREFIX}/lineage/{report_id}")
    assert r_lin.status_code == 200
    assert len(r_lin.json()["downstream"]) == 1

    r_inv = alice.post(
        f"{API_PREFIX}/lineage/{report_id}/invalidate",
        json={"reason": "样本期异常值修订", "severity": "major"},
    )
    assert r_inv.status_code == 200
    assert method_id in r_inv.json()["affected_node_ids"]

    # Entities, edges & propagation via HTTP
    e1 = alice.post(
        f"{API_PREFIX}/graph/entities",
        json={"entity_type": "product", "canonical_name": "硅料"},
    ).json()["entity_id"]
    e2 = alice.post(
        f"{API_PREFIX}/graph/entities",
        json={"entity_type": "industry", "canonical_name": "光伏组件"},
    ).json()["entity_id"]

    # Reject boolean numeric
    r_bad_bool = alice.post(
        f"{API_PREFIX}/graph/edges",
        json={
            "source_entity_id": e1,
            "target_entity_id": e2,
            "relation_type": "cost_input",
            "direction": "-1",
            "exposure_ratio": True,
        },
    )
    assert r_bad_bool.status_code == 422

    r_edg = alice.post(
        f"{API_PREFIX}/graph/edges",
        json={
            "source_entity_id": e1,
            "target_entity_id": e2,
            "relation_type": "cost_input",
            "direction": "-1",
            "exposure_ratio": None,
            "lag_days": 20,
            "evidence_level": "fact",
        },
    )
    assert r_edg.status_code == 201
    assert r_edg.json()["exposure_ratio"] is None

    r_prop = alice.post(
        f"{API_PREFIX}/graph/propagate",
        json={
            "start_entity_id": e1,
            "shock_direction": "+1",
            "shock_magnitude": 1.0,
            "max_hops": 2,
        },
    )
    assert r_prop.status_code == 200
    assert r_prop.json()["paths"][0]["numerical_extrapolation_stopped"] is True

    r_obs_exp = alice.get(f"{API_PREFIX}/obsidian/export")
    assert r_obs_exp.status_code == 200
    assert r_obs_exp.json()["note_count"] == 4

    r_obs_ann = alice.post(
        f"{API_PREFIX}/obsidian/annotations",
        json={"target_id": method_id, "markdown_note": "param: window=20", "author": "alice"},
    )
    assert r_obs_ann.status_code == 201
    assert r_obs_ann.json()["queue_status"] == "candidate_review"

    r_ov = alice.get(f"{API_PREFIX}/overview")
    assert r_ov.status_code == 200
    assert r_ov.json()["counts"]["reports"] == 1
    assert r_ov.json()["counts"]["needs_revalidation"] == 2
    assert r_ov.json()["counts"]["candidate_annotations"] == 1

    # Strict cross-tenant isolation: Bob sees ZERO of Alice's data & gets 404 on Alice's IDs
    assert bob.get(f"{API_PREFIX}/overview").json()["counts"]["reports"] == 0
    assert bob.get(f"{API_PREFIX}/reports").json()["items"] == []
    assert bob.get(f"{API_PREFIX}/graph").json()["entities"] == []
    assert bob.get(f"{API_PREFIX}/obsidian/export").json()["note_count"] == 0
    assert bob.get(f"{API_PREFIX}/lineage/{report_id}").status_code == 404
    assert (
        bob.post(
            f"{API_PREFIX}/reports/{report_id}/promote",
            json={"target_tier": "L2_reproduced"},
        ).status_code
        == 404
    )
    assert (
        bob.post(
            f"{API_PREFIX}/lineage/{report_id}/invalidate",
            json={"reason": "cross-tenant attempt"},
        ).status_code
        == 404
    )
    assert (
        bob.post(
            f"{API_PREFIX}/obsidian/annotations",
            json={"target_id": method_id, "markdown_note": "unauthorized"},
        ).status_code
        == 404
    )
