"""End-to-end backend & HTTP tests for Pillar 3 Today Command Deck (`app.research_web.rsi_today`).

Covers:
- Tenant isolation & fail-closed auth on all 5 `/api/research/rsi-today/*` endpoints
- Q217 / Q329 exact 4 fixed zones + live read-only aggregation from forecast_ledger, controls & drafts
- Q218 explicit coverage_blind_spots disclosure when optional DBs are absent or unreadable
- Q219 / Q330 strict priority ranking (hard risk & deadline > impact > evidence reliability > actionability)
- Q221 / Q333 independent decision resolution with immutable SQLite audit trail
- Q222 / Q334 deterministic event deduplication, impact fan-out preservation & material revision re-surfacing
- Q223 3-level reading consistency (1m / 5m / deep share identical as_of & status)
- Q224 / Q336 distinct daily / weekly / monthly cadence summaries
- Q331 time budget planning with buffer & explicit deferred items
- Q335 interrupt checkpoint save & resume lifecycle
"""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.research_rsi import controls as rsi_controls
from app.research_web.research_rsi import forecast_ledger
from app.research_web.research_rsi.contracts import Command
from app.research_web.rsi_today import (
    build_today_command_deck,
    enqueue_decision,
    ingest_change_event,
    list_decisions,
    resolve_decision,
    resume_checkpoint,
    router,
    save_interrupt_checkpoint,
)
from app.research_web.rsi_today.decision_queue import today_db_path
from app.research_web.store import Store, StoreError

BASE = "/api/research/rsi-today"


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
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    return TestClient(app)


def test_empty_store_graceful_fail_closed_and_blind_spot_disclosure(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    deck = build_today_command_deck(
        store,
        owner="alice",
        cadence="daily",
        depth="1m",
        available_minutes=30,
        as_of="2026-12-31T02:00:00Z",
    )

    # Read-only aggregation must not create optional DB files as a side effect
    assert not forecast_ledger.ledger_db_path(store).exists()
    assert not today_db_path(store).exists()

    # Exact 4 fixed zones (Q217 / Q329)
    assert set(deck["zones"].keys()) == {
        "critical_risks",
        "key_changes",
        "awaiting_my_decision",
        "continue_work",
    }
    assert deck["session_slot"] == "intraday"  # 02:00 UTC == 10:00 UTC+8
    assert deck["reading_depth"] == "1m"

    # Explicit blind-spot disclosure when forecast ledger is uninitialized (Q218)
    blind_codes = {item["code"] for item in deck["coverage_blind_spots"]}
    assert "ledger_not_initialized" in blind_codes
    assert "snapshot_boundary" in blind_codes


def test_priority_ranking_strict_q219_q330_order_and_immutable_audit_log(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    as_of = "2026-12-31T10:00:00Z"

    # Low risk, high impact
    d_low = enqueue_decision(
        store,
        owner="alice",
        category="research_promotion",
        title="晋级低波因子研究报告",
        summary_1m="完成样本外回测，待审批进入正式库",
        brief_5m="样本外夏普 1.42，无过拟合告警。",
        deep_evidence={"sharpe": 1.42, "p_value": 0.01},
        as_of=as_of,
        hard_risk_level=0,
        impact_score=5,
        evidence_reliability=0.95,
        actionability_score=5,
        estimated_minutes=10,
        deadline_at="2027-01-05T10:00:00Z",
    )

    # Hard risk level 3 + overdue deadline MUST rank first
    d_hard_overdue = enqueue_decision(
        store,
        owner="alice",
        category="risk_override",
        title="半导体行业集中度突破 35% 硬上限",
        summary_1m="组合单一行业敞口达 36.2%，超出硬限 1.2pct",
        brief_5m="需在今日收盘前决定减仓或临时豁免并记录风控依据。",
        deep_evidence={"exposure_pct": 36.2, "hard_limit_pct": 35.0},
        as_of=as_of,
        hard_risk_level=3,
        impact_score=4,
        evidence_reliability=0.9,
        actionability_score=4,
        estimated_minutes=8,
        deadline_at="2026-12-31T08:00:00Z",
        default_consequence="收盘前未拍板将自动触发风控减仓建议",
    )

    # Same hard risk (2), same deadline, lower impact vs higher impact
    d_mid_hi = enqueue_decision(
        store,
        owner="alice",
        category="risk_override",
        title="波动率阈值接近警戒线（高影响）",
        summary_1m="20日年化波动率升至 24.5%",
        as_of=as_of,
        hard_risk_level=2,
        impact_score=5,
        evidence_reliability=0.8,
        actionability_score=3,
        deadline_at="2026-12-31T12:00:00Z",
    )
    d_mid_lo = enqueue_decision(
        store,
        owner="alice",
        category="risk_override",
        title="波动率阈值接近警戒线（中影响）",
        summary_1m="20日年化波动率升至 24.1%",
        as_of=as_of,
        hard_risk_level=2,
        impact_score=2,
        evidence_reliability=0.95,
        actionability_score=5,
        deadline_at="2026-12-31T12:00:00Z",
    )

    ordered = list_decisions(store, owner="alice", status="pending", as_of=as_of)
    ids = [d["decision_id"] for d in ordered]
    assert ids == [
        d_hard_overdue["decision_id"],
        d_mid_hi["decision_id"],
        d_mid_lo["decision_id"],
        d_low["decision_id"],
    ]

    # Q223: All 3 reading layers share identical as_of and status
    for item in ordered:
        layers = item["reading_layers"]
        assert layers["1m"]["as_of"] == layers["5m"]["as_of"] == layers["deep"]["as_of"] == as_of
        assert (
            layers["1m"]["status"]
            == layers["5m"]["status"]
            == layers["deep"]["status"]
            == "pending"
        )

    # Resolve decision -> defer with restart condition -> then approve
    deferred = resolve_decision(
        store,
        owner="alice",
        decision_id=d_low["decision_id"],
        status="deferred",
        rationale="等待下周宏观 CPI 公布后再定",
        restart_condition="CPI 公布后 24 小时内重新评估",
    )
    assert deferred["status"] == "deferred"
    assert deferred["restart_condition"] == "CPI 公布后 24 小时内重新评估"
    assert len(deferred["audit_log"]) == 1

    approved = resolve_decision(
        store,
        owner="alice",
        decision_id=d_low["decision_id"],
        status="approved",
        rationale="CPI 符合预期，准予晋级",
    )
    assert approved["status"] == "approved"
    assert len(approved["audit_log"]) == 2
    assert approved["reading_layers"]["1m"]["status"] == "approved"
    assert approved["reading_layers"]["deep"]["status"] == "approved"

    # Finalized decision cannot be re-resolved
    with pytest.raises(ValueError, match="already finalized"):
        resolve_decision(
            store,
            owner="alice",
            decision_id=d_low["decision_id"],
            status="rejected",
            rationale="二次覆写应失败",
        )

    # Audit table is strictly append-only (UPDATE & DELETE blocked by SQLite trigger)
    conn = sqlite3.connect(str(today_db_path(store)))
    try:
        with pytest.raises(sqlite3.DatabaseError, match="today_decision_audit_is_append_only"):
            conn.execute("UPDATE today_decision_audit SET rationale = 'tampered'")
        with pytest.raises(sqlite3.DatabaseError, match="today_decision_audit_is_append_only"):
            conn.execute("DELETE FROM today_decision_audit")
    finally:
        conn.close()


def test_event_dedup_impact_fanout_and_material_revision_resurfacing(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")

    # Initial ingestion
    e1 = ingest_change_event(
        store,
        owner="alice",
        source_event_key="cninfo:300750:2026Q4-preannounce",
        version_hash="v1-hash-001",
        source_name="巨潮公告",
        category="fundamental",
        severity="high",
        title="宁德时代发布 2026 年业绩预告",
        summary_1m="归母净利润同比增长 18%-22%",
        brief_5m="动力电池出货量超预期，储能毛利率维持高位。",
        deep_evidence={"net_profit_yoy_low": 0.18, "net_profit_yoy_high": 0.22},
        as_of="2026-12-31T01:00:00Z",
        impacted_links=[
            {"kind": "asset", "id": "300750.SZ", "label": "宁德时代", "href": "#/assets/300750.SZ"}
        ],
        action_items=[
            {"action_id": "act_margin", "label": "核对毛利率预测台账", "href": "#/frameworks"}
        ],
    )
    assert e1["dedup_status"] == "created"
    assert e1["merge_count"] == 1
    assert e1["revision_count"] == 1
    assert e1["resurfaced"] is False

    # Duplicate reprint (same source_event_key + same version_hash) targeting a second project & action
    e2 = ingest_change_event(
        store,
        owner="alice",
        source_event_key="cninfo:300750:2026Q4-preannounce",
        version_hash="v1-hash-001",
        source_name="券商快讯转载",
        category="fundamental",
        severity="high",
        title="宁德时代发布 2026 年业绩预告（转载）",
        summary_1m="归母净利润同比增长 18%-22%",
        impacted_links=[
            {
                "kind": "draft",
                "id": "draft-ev-01",
                "label": "新能源链条研究草稿",
                "href": "#/reports?draft=draft-ev-01",
            }
        ],
        action_items=[
            {"action_id": "act_rebalance", "label": "评估新能源ETF权重", "href": "#/simulation"}
        ],
    )
    assert e2["dedup_status"] == "merged_duplicate"
    assert e2["event_id"] == e1["event_id"]
    assert e2["merge_count"] == 2
    assert e2["impact_fanout_count"] == 2
    assert e2["independent_action_count"] == 2
    assert {l["id"] for l in e2["impacted_links"]} == {"300750.SZ", "draft-ev-01"}
    assert {a["action_id"] for a in e2["action_items"]} == {"act_margin", "act_rebalance"}

    # Material revision (same source_event_key, DIFFERENT version_hash) MUST re-surface!
    e3 = ingest_change_event(
        store,
        owner="alice",
        source_event_key="cninfo:300750:2026Q4-preannounce",
        version_hash="v2-hash-revised",
        source_name="巨潮更正公告",
        category="fundamental",
        severity="critical",
        title="宁德时代业绩预告更正：扣非口径上修",
        summary_1m="扣非净利润同比增速上修至 24%-28%",
        material_revision_note="扣除一次性汇兑影响后利润中枢上修 5pct",
        impacted_links=[
            {
                "kind": "forecast",
                "id": "fc_catl_01",
                "label": "CATL净利预测",
                "href": "#/frameworks",
            }
        ],
    )
    assert e3["dedup_status"] == "material_revision_resurfaced"
    assert e3["event_id"] != e1["event_id"]
    assert e3["revision_count"] == 2
    assert e3["resurfaced"] is True
    # Preserves all impacted links & independent action items across revision!
    assert {l["id"] for l in e3["impacted_links"]} == {"300750.SZ", "draft-ev-01", "fc_catl_01"}
    assert {a["action_id"] for a in e3["action_items"]} == {"act_margin", "act_rebalance"}

    deck = build_today_command_deck(store, owner="alice", depth="deep")
    # Only the latest active revision appears in key_changes (prior v1 superseded)
    assert deck["zones"]["key_changes"]["count"] == 1
    assert deck["zones"]["key_changes"]["resurfaced_count"] == 1
    # Critical resurfaced event also surfaces in critical_risks
    assert any(r["source"] == "today_events" for r in deck["zones"]["critical_risks"]["items"])


def test_live_aggregation_cadences_time_budget_and_checkpoints(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")

    # 1) Create an overdue forecast in forecast_ledger
    forecast_ledger.create_forecast(
        store,
        owner="alice",
        symbol="600519.SH",
        entity_name="贵州茅台",
        metric="revenue",
        unit="亿元",
        horizon_date="2026-12-20",
        base_value=1850.0,
        thesis="直营渠道占比提升",
    )

    # 2) Trigger global kill-switch in RSI controls
    drafts_stub = SimpleNamespace(store=store, owner="alice")
    rsi_controls.change(
        drafts_stub,
        Command(
            request_id="req-stop-1",
            action="stop",
            expected_revision=0,
            payload={"scope": "global", "reason": "波动率异常演练急停"},
        ),
    )

    # 3) Add a research draft in store.data
    store.data["research_drafts"] = {
        "alice": {
            "items": {
                "draft-div-1": {
                    "id": "draft-div-1",
                    "source_id": "dividend-sample",
                    "version": "A",
                    "question": "红利低波月末减仓规则核验",
                    "as_of": "2026-12-30",
                }
            },
            "requests": {},
        }
    }

    # 4) Enqueue multiple decisions to test time budget deferral (Q331)
    for idx in range(3):
        enqueue_decision(
            store,
            owner="alice",
            category="simulation_approval",
            title=f"模拟盘调仓审批 #{idx + 1}",
            summary_1m=f"待审批第 {idx + 1} 批调仓计划",
            estimated_minutes=12,
        )

    # 5) Save an interrupt checkpoint (Q335)
    chk = save_interrupt_checkpoint(
        store,
        owner="alice",
        work_kind="draft",
        work_ref_id="draft-div-1",
        title="续写红利回测敏感性分析",
        route_href="#/reports?draft=draft-div-1",
        context_note="已核对 2024 年样本，待补 2025 年费率测试",
        next_action="运行 2025 年滑点 5bps 敏感性网格",
        state_snapshot={"scroll_section": "sensitivity", "window": 20},
        estimated_minutes=10,
    )

    deck_daily = build_today_command_deck(
        store,
        owner="alice",
        cadence="daily",
        depth="5m",
        available_minutes=15,
        as_of="2026-12-31T10:00:00Z",
    )

    # Live signals aggregated across forecast_ledger, rsi_controls, drafts, decisions, checkpoints
    risk_sources = {r["source"] for r in deck_daily["zones"]["critical_risks"]["items"]}
    assert "forecast_ledger" in risk_sources
    assert "rsi_controls" in risk_sources
    assert deck_daily["zones"]["continue_work"]["checkpoint_count"] == 1
    assert deck_daily["zones"]["continue_work"]["draft_count"] == 1

    # Q331: Tight 15-min budget reserves buffer & explicitly defers overflow items
    budget = deck_daily["time_budget_plan"]
    assert budget["available_minutes"] == 15
    assert budget["buffer_minutes"] >= 3
    assert budget["planned_minutes"] <= budget["usable_minutes"]
    assert budget["fits_all"] is False
    assert len(budget["deferred_items"]) >= 1
    assert all(item["defer_reason"] for item in budget["deferred_items"])

    # Q224 / Q336: Daily, weekly, and monthly cadences ask distinct institutional questions
    deck_weekly = build_today_command_deck(
        store, owner="alice", cadence="weekly", as_of="2026-12-31T10:00:00Z"
    )
    deck_monthly = build_today_command_deck(
        store, owner="alice", cadence="monthly", as_of="2026-12-31T10:00:00Z"
    )
    assert (
        deck_daily["cadence_summary"]["core_questions"]
        != deck_weekly["cadence_summary"]["core_questions"]
    )
    assert (
        deck_weekly["cadence_summary"]["core_questions"]
        != deck_monthly["cadence_summary"]["core_questions"]
    )
    assert "先流程后结果" in deck_monthly["cadence_summary"]["focus_label"]

    # Q335: Resume checkpoint transitions status and preserves state_snapshot
    resumed = resume_checkpoint(store, owner="alice", checkpoint_id=chk["checkpoint_id"])
    assert resumed["status"] == "resumed"
    assert resumed["resumed_at"] is not None
    assert resumed["state_snapshot"] == {"scroll_section": "sensitivity", "window": 20}


def test_http_routes_auth_tenant_isolation_and_full_lifecycle(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    anon = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)

    # Fail-closed auth on all 5 endpoints when unidentified in tenant mode
    for method, path, payload in [
        ("GET", f"{BASE}/command-deck", None),
        (
            "POST",
            f"{BASE}/decisions",
            {"category": "risk_override", "title": "t", "summary_1m": "s"},
        ),
        (
            "POST",
            f"{BASE}/decisions/dec_missing/resolve",
            {"status": "approved", "rationale": "ok"},
        ),
        (
            "POST",
            f"{BASE}/events",
            {"source_event_key": "k1", "title": "e", "summary_1m": "s"},
        ),
        (
            "POST",
            f"{BASE}/checkpoints",
            {"action": "save", "work_ref_id": "d1", "title": "c"},
        ),
    ]:
        res = anon.request(method, path, json=payload)
        assert res.status_code == 403, f"{method} {path} returned {res.status_code}: {res.text}"

    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    # Reject bool for numeric fields (422) and unsafe javascript: href (400)
    bad_bool = alice.post(
        f"{BASE}/decisions",
        json={
            "category": "risk_override",
            "title": "bool test",
            "summary_1m": "summary",
            "estimated_minutes": True,
        },
    )
    assert bad_bool.status_code == 422

    bad_href = alice.post(
        f"{BASE}/decisions",
        json={
            "category": "risk_override",
            "title": "xss href",
            "summary_1m": "summary",
            "impacted_links": [
                {"kind": "draft", "id": "d1", "label": "bad", "href": "javascript:alert(1)"}
            ],
        },
    )
    assert bad_href.status_code == 400

    # Alice creates decision, event, and checkpoint
    dec_res = alice.post(
        f"{BASE}/decisions",
        json={
            "category": "simulation_approval",
            "title": "批准沪深300增强模拟调仓",
            "summary_1m": "换手率 14%，符合风控预算",
            "brief_5m": "组合跟踪误差 3.1%，行业偏离 < 2%。",
            "deep_evidence": {"turnover": 0.14, "tracking_error": 0.031},
            "estimated_minutes": 10,
            "default_consequence": "今日不调仓，延续旧权重",
        },
    )
    assert dec_res.status_code == 201, dec_res.text
    dec_id = dec_res.json()["decision_id"]

    ev_res = alice.post(
        f"{BASE}/events",
        json={
            "source_event_key": "macro:pmi:2026-12",
            "version_hash": "pmi-v1",
            "source_name": "统计局",
            "category": "macro" if False else "policy",
            "severity": "high",
            "title": "12月制造业 PMI 公布 50.6",
            "summary_1m": "高于荣枯线 0.6 个点，新订单指数回升",
            "impacted_links": [
                {"kind": "theme", "id": "pro-cyclical", "label": "顺周期主线", "href": "#/market"}
            ],
        },
    )
    assert ev_res.status_code == 201, ev_res.text

    chk_res = alice.post(
        f"{BASE}/checkpoints",
        json={
            "action": "save",
            "work_kind": "research",
            "work_ref_id": "res-pmi-1",
            "title": "继续更新顺周期估值表",
            "route_href": "#/market",
            "next_action": "刷新工业金属 PB 分位",
            "estimated_minutes": 10,
        },
    )
    assert chk_res.status_code == 200, chk_res.text
    chk_id = chk_res.json()["checkpoint_id"]

    # Bob cannot see Alice's data or resolve Alice's decision/checkpoint
    bob_deck = bob.get(f"{BASE}/command-deck")
    assert bob_deck.status_code == 200
    assert bob_deck.json()["kpis"]["awaiting_decisions_count"] == 0
    assert bob_deck.json()["kpis"]["key_changes_count"] == 0
    assert bob_deck.json()["kpis"]["continue_work_count"] == 0

    assert (
        bob.post(
            f"{BASE}/decisions/{dec_id}/resolve",
            json={"status": "approved", "rationale": "cross tenant"},
        ).status_code
        == 404
    )
    assert (
        bob.post(
            f"{BASE}/checkpoints",
            json={"action": "resume", "checkpoint_id": chk_id},
        ).status_code
        == 404
    )

    # Alice reads full command deck in deep mode
    alice_deck = alice.get(
        f"{BASE}/command-deck",
        params={"cadence": "weekly", "depth": "deep", "available_minutes": 30},
    )
    assert alice_deck.status_code == 200
    assert alice_deck.headers["cache-control"] == "private, no-store"
    body = alice_deck.json()
    assert body["cadence"] == "weekly"
    assert body["reading_depth"] == "deep"
    assert body["kpis"]["awaiting_decisions_count"] == 1
    assert body["kpis"]["key_changes_count"] == 1
    assert body["kpis"]["continue_work_count"] == 1

    # Alice resolves decision & resumes checkpoint
    resolved = alice.post(
        f"{BASE}/decisions/{dec_id}/resolve",
        json={"status": "approved", "rationale": "风控与换手率均在阈值内，批准执行"},
    )
    assert resolved.status_code == 200
    assert resolved.json()["status"] == "approved"
    assert len(resolved.json()["audit_log"]) == 1

    resumed = alice.post(
        f"{BASE}/checkpoints",
        json={"action": "resume", "checkpoint_id": chk_id},
    )
    assert resumed.status_code == 200
    assert resumed.json()["status"] == "resumed"
