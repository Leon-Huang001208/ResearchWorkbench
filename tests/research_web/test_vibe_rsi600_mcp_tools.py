"""End-to-end tests for RSI-600 MCP tool registry & dispatcher (Track V2)."""

from __future__ import annotations

import threading
from pathlib import Path
from typing import Any

import pytest

from app.research_web.fingpt_harness.mcp_bridge_parts.rsi600_tools import (
    RSI600_TOOL_NAMES,
    RSI600_TOOL_SPECS,
    dispatch_rsi600_mcp_tool,
    is_rsi600_mcp_tool,
    list_rsi600_mcp_tools,
)
from app.research_web.rsi_knowledge import graph_engine
from app.research_web.rsi_personal_exam import handbook, memory_vault
from app.research_web.rsi_portfolio.ledger import PortfolioLedgerStore
from app.research_web.rsi_today import decision_queue


class _FakeStore:
    """Minimal tenant store fixture exposing `.root` and `.write_lock`."""

    def __init__(self, root: Path) -> None:
        self.root = root
        self.write_lock = threading.RLock()


@pytest.fixture()
def store(tmp_path: Path) -> _FakeStore:
    return _FakeStore(tmp_path / "rwb_store")


EXPECTED_TOOL_NAMES = [
    "rwb_rsi_handbook_check",
    "rwb_rsi_memory_list_active",
    "rwb_rsi_forecast_list",
    "rwb_rsi_forecast_create",
    "rwb_rsi_forecast_settle",
    "rwb_rsi_deep_macro_analyze",
    "rwb_rsi_deep_company_model",
    "rwb_rsi_deep_orders_reconcile",
    "rwb_rsi_knowledge_ingest",
    "rwb_rsi_knowledge_propagate",
    "rwb_rsi_studio_strategy_view",
    "rwb_rsi_studio_sector_rotation",
    "rwb_rsi_portfolio_snapshot",
    "rwb_rsi_portfolio_decision_memo",
    "rwb_rsi_today_enqueue_decision",
    "rwb_rsi_matrix_audit",
]


def test_tool_registry_specs_and_helpers() -> None:
    assert len(RSI600_TOOL_SPECS) == 16
    names = [spec["name"] for spec in RSI600_TOOL_SPECS]
    assert names == EXPECTED_TOOL_NAMES
    assert set(names) == set(RSI600_TOOL_NAMES)

    listed = list_rsi600_mcp_tools()
    assert len(listed) == 16
    for spec in listed:
        assert isinstance(spec["name"], str) and spec["name"].startswith("rwb_rsi_")
        assert isinstance(spec["description"], str) and spec["description"].strip()
        assert isinstance(spec["inputSchema"], dict)
        assert spec["inputSchema"].get("type") == "object"
        assert isinstance(spec["pillar"], str) and spec["pillar"]
        assert isinstance(spec["mutating"], bool)
        assert is_rsi600_mcp_tool(spec["name"]) is True

    # Defensive copy check
    listed[0]["name"] = "mutated_name"
    assert RSI600_TOOL_SPECS[0]["name"] == "rwb_rsi_handbook_check"
    assert is_rsi600_mcp_tool("rwb_rsi_nonexistent") is False
    assert is_rsi600_mcp_tool("") is False


@pytest.mark.parametrize("bad_owner", ["", "   ", None, "__unidentified_tenant__", "alice\x00"])
def test_fail_closed_missing_owner_raises_permission_error(
    store: _FakeStore, bad_owner: Any
) -> None:
    with pytest.raises(PermissionError, match="owner_required"):
        dispatch_rsi600_mcp_tool(
            "rwb_rsi_forecast_list",
            {},
            store=store,
            owner=bad_owner,
        )


def test_unknown_tool_and_invalid_arguments_and_live_execution_guard(store: _FakeStore) -> None:
    with pytest.raises(KeyError, match="unknown_rsi600_mcp_tool"):
        dispatch_rsi600_mcp_tool("rwb_rsi_unknown_tool", {}, store=store, owner="alice")

    with pytest.raises(ValueError, match="JSON object"):
        dispatch_rsi600_mcp_tool(
            "rwb_rsi_forecast_list",
            ["not-a-dict"],  # type: ignore[arg-type]
            store=store,
            owner="alice",
        )

    with pytest.raises(ValueError, match="live_execution_forbidden"):
        dispatch_rsi600_mcp_tool(
            "rwb_rsi_portfolio_snapshot",
            {"live_execution_enabled": True},
            store=store,
            owner="alice",
        )

    with pytest.raises(ValueError, match="store_required"):
        dispatch_rsi600_mcp_tool("rwb_rsi_forecast_list", {}, store=None, owner="alice")


def test_handbook_check_and_tenant_isolation(store: _FakeStore) -> None:
    handbook.create_handbook_rule(
        store,
        owner="alice",
        layer="hard_red_line",
        title="单标的仓位红线 <= 15%",
        applicability_tags=["pre_decision"],
        condition={"field": "position_weight", "op": "gt", "threshold": 0.15},
        action_guidance="单标的不允许超过 15% 组合权重",
    )

    alice_hit = dispatch_rsi600_mcp_tool(
        "rwb_rsi_handbook_check",
        {
            "stage": "pre_decision",
            "context": {"symbol": "600519.SH", "position_weight": 0.22},
            "target_scope": "600519.SH",
        },
        store=store,
        owner="alice",
    )
    assert alice_hit["tool_name"] == "rwb_rsi_handbook_check"
    assert alice_hit["pillar"] == "pillar_8_personal_exam"
    assert alice_hit["owner_scoped"] is True
    assert alice_hit["live_execution_enabled"] is False
    assert alice_hit["result"]["blocked"] is True
    assert len(alice_hit["result"]["hard_blocks"]) == 1

    # Bob does not inherit Alice's handbook rules
    bob_check = dispatch_rsi600_mcp_tool(
        "rwb_rsi_handbook_check",
        {
            "stage": "pre_decision",
            "context": {"symbol": "600519.SH", "position_weight": 0.22},
        },
        store=store,
        owner="bob",
    )
    assert bob_check["result"]["blocked"] is False
    assert bob_check["result"]["matched_count"] == 0

    with pytest.raises(ValueError):
        dispatch_rsi600_mcp_tool(
            "rwb_rsi_handbook_check",
            {"context": "invalid"},
            store=store,
            owner="alice",
        )


def test_memory_list_active_excludes_unconfirmed_revoked_and_other_tenants(
    store: _FakeStore,
) -> None:
    # 1. Confirmed user memory (MUST appear for alice)
    confirmed = memory_vault.create_memory_item(
        store,
        owner="alice",
        origin_type="user_verbatim",
        title="绝不追高亏损题材股",
        content="没有自由现金流支撑的纯题材票一律不买",
        tags=["risk"],
        user_confirmed=True,
    )
    # 2. Unconfirmed AI inference (MUST be excluded per Q45/Q589 even if user_confirmed=True)
    ai_unconfirmed = memory_vault.create_memory_item(
        store,
        owner="alice",
        origin_type="ai_inference",
        title="AI 猜测偏好高弹性成长",
        content="AI 推断内容",
        tags=["risk"],
        user_confirmed=True,
    )
    assert ai_unconfirmed["confirmation_status"] == "pending_user_confirm"

    # 3. Confirmed then revoked memory (MUST be excluded permanently)
    to_revoke = memory_vault.create_memory_item(
        store,
        owner="alice",
        origin_type="fact",
        title="旧偏好：允许 20% 单票仓位",
        content="已被新风控规则废止",
        tags=["risk"],
        user_confirmed=True,
    )
    memory_vault.revoke_memory(
        store, owner="alice", memory_id=to_revoke["memory_id"], reason="规则已更新"
    )

    # 4. Rejected memory (MUST be excluded)
    pending_reject = memory_vault.create_memory_item(
        store,
        owner="alice",
        origin_type="method",
        title="待拒绝方法",
        content="不适用",
        user_confirmed=False,
    )
    memory_vault.reject_memory(
        store, owner="alice", memory_id=pending_reject["memory_id"], reason="不需要"
    )

    # 5. Bob's confirmed memory (MUST NOT leak to alice)
    memory_vault.create_memory_item(
        store,
        owner="bob",
        origin_type="user_verbatim",
        title="Bob 专属偏好",
        content="仅 Bob 可见",
        user_confirmed=True,
    )

    alice_resp = dispatch_rsi600_mcp_tool(
        "rwb_rsi_memory_list_active",
        {"tag": "risk"},
        store=store,
        owner="alice",
    )
    assert alice_resp["owner_scoped"] is True
    assert alice_resp["result"]["active_only"] is True
    returned_ids = [item["memory_id"] for item in alice_resp["result"]["items"]]
    assert returned_ids == [confirmed["memory_id"]]

    bob_resp = dispatch_rsi600_mcp_tool(
        "rwb_rsi_memory_list_active",
        {},
        store=store,
        owner="bob",
    )
    assert len(bob_resp["result"]["items"]) == 1
    assert bob_resp["result"]["items"][0]["title"] == "Bob 专属偏好"


def test_forecast_create_list_settle_and_tenant_isolation(store: _FakeStore) -> None:
    created = dispatch_rsi600_mcp_tool(
        "rwb_rsi_forecast_create",
        {
            "symbol": "600519.SH",
            "entity_name": "贵州茅台",
            "metric": "revenue",
            "unit": "亿元",
            "horizon_date": "2027-04-30",
            "base_value": 1850.0,
            "bull_value": 1950.0,
            "bear_value": 1750.0,
            "baseline_value": 1700.0,
            "thesis": "高端白酒渠道库存出清后批价企稳",
            "assumptions": {"catalyst": "春节动销回暖"},
            "evidence_refs": ["ann_2026q4"],
            "confidence": "high",
        },
        store=store,
        owner="alice",
    )
    assert created["pillar"] == "pillar_1_m1_m7_core"
    assert created["mutating"] is True
    fc_id = created["result"]["id"]
    assert created["result"]["status"] == "open"

    # Alice sees her open forecast
    listed_alice = dispatch_rsi600_mcp_tool(
        "rwb_rsi_forecast_list",
        {"symbol": "600519.SH", "status": "open"},
        store=store,
        owner="alice",
    )
    assert listed_alice["result"]["summary"]["open_count"] == 1
    assert listed_alice["result"]["items"][0]["id"] == fc_id

    # Bob cannot see or settle Alice's forecast
    listed_bob = dispatch_rsi600_mcp_tool(
        "rwb_rsi_forecast_list",
        {},
        store=store,
        owner="bob",
    )
    assert listed_bob["result"]["summary"]["total"] == 0
    with pytest.raises(ValueError, match="forecast_not_found"):
        dispatch_rsi600_mcp_tool(
            "rwb_rsi_forecast_settle",
            {
                "forecast_id": fc_id,
                "actual_value": 1860.0,
                "observed_at": "2027-04-30",
                "attribution": "thesis_confirmed",
            },
            store=store,
            owner="bob",
        )

    # Alice settles her forecast
    settled = dispatch_rsi600_mcp_tool(
        "rwb_rsi_forecast_settle",
        {
            "forecast_id": fc_id,
            "actual_value": 1880.0,
            "observed_at": "2027-04-30",
            "attribution": "thesis_confirmed",
            "settlement_note": "年报兑现",
        },
        store=store,
        owner="alice",
    )
    assert settled["result"]["status"] == "settled"
    assert settled["result"]["settlement"]["in_scenario_band"] is True
    assert settled["result"]["settlement"]["direction_hit"] is True


def test_deep_research_macro_company_and_orders_tools(store: _FakeStore) -> None:
    macro_resp = dispatch_rsi600_mcp_tool(
        "rwb_rsi_deep_macro_analyze",
        {
            "region": "CN",
            "as_of": "2027-01-01",
            "indicators": [
                {
                    "indicator_code": "pmi",
                    "value": 51.4,
                    "prior_value": 50.1,
                    "effective_at": "2026-12-31",
                    "published_at": "2027-01-01",
                },
                {
                    "indicator_code": "tsf",
                    "yoy_delta": 0.8,
                    "effective_at": "2026-12-31",
                    "published_at": "2027-01-01",
                },
                {
                    "indicator_code": "dr007",
                    "value": 1.65,
                    "prior_value": 1.95,
                    "effective_at": "2026-12-31",
                    "published_at": "2027-01-01",
                },
            ],
            "inflation_signal": -0.3,
            "policy_events": [
                {"stage": "expectation", "summary": "政策预期升温"},
                {"stage": "text", "summary": "财政部发文落地"},
            ],
        },
        store=store,
        owner="alice",
    )
    assert macro_resp["pillar"] == "pillar_6_deep_research"
    assert macro_resp["result"]["investment_clock_phase"] == "recovery"
    assert macro_resp["result"]["policy_transmission"]["current_stage"] == "text"

    model_resp = dispatch_rsi600_mcp_tool(
        "rwb_rsi_deep_company_model",
        {
            "symbol": "300750.SZ",
            "company_name": "示例新能源龙头",
            "current_price": 18.0,
            "diluted_shares": 100.0,
            "order_backlog": 1200.0,
            "asp": 1.25,
            "gross_margin": 0.38,
        },
        store=store,
        owner="alice",
    )
    assert model_resp["pillar"] == "pillar_6_deep_research"
    assert model_resp["result"]["balance_check_ok"] is True
    assert "dual_price_ceiling" in model_resp["result"]
    assert "implied_expectations" in model_resp["result"]

    orders_resp = dispatch_rsi600_mcp_tool(
        "rwb_rsi_deep_orders_reconcile",
        {
            "symbol": "300750.SZ",
            "company_name": "示例新能源龙头",
            "orders": [
                {
                    "contract_id": "C-001",
                    "performance_obligation_id": "OBL-1",
                    "customer": "客户A",
                    "amount": 100.0,
                    "signed_date": "2026-10-01",
                },
                {
                    "contract_id": "C-001",
                    "performance_obligation_id": "OBL-1",
                    "customer": "客户A",
                    "amount": 100.0,
                    "signed_date": "2026-10-01",
                },
                {
                    "contract_id": "C-001-SUP",
                    "parent_contract_id": "C-001",
                    "performance_obligation_id": "OBL-1",
                    "customer": "客户A",
                    "amount": 140.0,
                    "event_type": "supplement",
                },
                {
                    "contract_id": "C-002",
                    "performance_obligation_id": "OBL-2",
                    "customer": "客户B",
                    "amount": None,
                    "evidence_status": "missing",
                    "evidence_min_amount": 10.0,
                    "evidence_max_amount": 30.0,
                },
            ],
        },
        store=store,
        owner="alice",
    )
    assert orders_resp["result"]["confirmed_net_total"] == pytest.approx(140.0)
    assert orders_resp["result"]["duplicate_stripped_total"] == pytest.approx(200.0)
    assert orders_resp["result"]["pending_verification_range"]["min"] == pytest.approx(10.0)
    assert orders_resp["result"]["pending_verification_range"]["max"] == pytest.approx(30.0)


def test_knowledge_ingest_and_propagate_with_unknown_exposure_halt_and_isolation(
    store: _FakeStore,
) -> None:
    first = dispatch_rsi600_mcp_tool(
        "rwb_rsi_knowledge_ingest",
        {
            "title": "算力液冷深度报告",
            "category": "industry",
            "author": "张研",
            "published_date": "2026-12-20",
            "full_text": "液冷渗透率加速提升，CDU 与快接头成为核心瓶颈。",
            "tier": "L0_indexed",
        },
        store=store,
        owner="alice",
    )
    assert first["pillar"] == "pillar_5_knowledge_graph"
    assert first["result"]["dedup_status"] == "unique"
    assert first["result"]["full_text_available"] is True

    dup = dispatch_rsi600_mcp_tool(
        "rwb_rsi_knowledge_ingest",
        {
            "title": "算力液冷深度报告",
            "category": "industry",
            "author": "张研",
            "published_date": "2026-12-20",
            "full_text": "液冷渗透率加速提升，CDU 与快接头成为核心瓶颈。",
            "tier": "L0_indexed",
        },
        store=store,
        owner="alice",
    )
    assert dup["result"]["dedup_status"] == "exact_duplicate"
    assert dup["result"]["created"] is False

    # Build a 2-hop supply chain: A -> B (known 0.5) -> C (unknown exposure_ratio=None)
    ent_a = graph_engine.create_entity(
        store, owner="alice", entity_type="product", canonical_name="上游铜箔"
    )
    ent_b = graph_engine.create_entity(
        store, owner="alice", entity_type="company", canonical_name="中游覆铜板厂"
    )
    ent_c = graph_engine.create_entity(
        store, owner="alice", entity_type="company", canonical_name="下游服务器整机"
    )
    graph_engine.create_edge(
        store,
        owner="alice",
        source_entity_id=ent_a["entity_id"],
        target_entity_id=ent_b["entity_id"],
        relation_type="cost_input",
        direction="-1",
        exposure_ratio=0.5,
        lag_days=15,
        evidence_level="fact",
    )
    graph_engine.create_edge(
        store,
        owner="alice",
        source_entity_id=ent_b["entity_id"],
        target_entity_id=ent_c["entity_id"],
        relation_type="supplies",
        direction="+1",
        exposure_ratio=None,
        lag_days=30,
        evidence_level="statistical",
    )

    prop = dispatch_rsi600_mcp_tool(
        "rwb_rsi_knowledge_propagate",
        {
            "start_entity_id": ent_a["entity_id"],
            "shock_direction": "+1",
            "shock_magnitude": 10.0,
            "max_hops": 3,
        },
        store=store,
        owner="alice",
    )
    assert prop["pillar"] == "pillar_5_knowledge_graph"
    by_target = {p["target_entity_id"]: p for p in prop["result"]["paths"]}
    assert by_target[ent_b["entity_id"]]["estimated_magnitude"] == pytest.approx(5.0)
    assert by_target[ent_b["entity_id"]]["numerical_extrapolation_stopped"] is False
    assert by_target[ent_c["entity_id"]]["estimated_magnitude"] is None
    assert by_target[ent_c["entity_id"]]["numerical_extrapolation_stopped"] is True
    assert "unknown_exposure_ratio" in (
        by_target[ent_c["entity_id"]]["numerical_extrapolation_stopped_reason"] or ""
    )

    # Bob cannot propagate from Alice's entity
    with pytest.raises(ValueError, match="knowledge_propagate_error"):
        dispatch_rsi600_mcp_tool(
            "rwb_rsi_knowledge_propagate",
            {"start_entity_id": ent_a["entity_id"]},
            store=store,
            owner="bob",
        )


def test_strategy_studio_view_and_sector_rotation(store: _FakeStore) -> None:
    listed = dispatch_rsi600_mcp_tool(
        "rwb_rsi_studio_strategy_view",
        {},
        store=store,
        owner="alice",
    )
    assert listed["pillar"] == "pillar_4_strategy_studio"
    assert "sector_rotation_four_dim_v1" in listed["result"]["presets"]

    viewed = dispatch_rsi600_mcp_tool(
        "rwb_rsi_studio_strategy_view",
        {"strategy_id": "sector_rotation_four_dim_v1"},
        store=store,
        owner="alice",
    )
    assert viewed["result"]["strategy"]["strategy_id"] == "sector_rotation_four_dim_v1"
    assert set(viewed["result"]["views"].keys()) >= {
        "natural_language",
        "canvas",
        "form",
        "code",
        "results",
    }

    rot = dispatch_rsi600_mcp_tool(
        "rwb_rsi_studio_sector_rotation",
        {"use_reference_demo": True, "top_k": 3, "fee_bps": 15.0},
        store=store,
        owner="alice",
    )
    assert rot["pillar"] == "pillar_4_strategy_studio"
    assert rot["result"]["pit_alignment"] == "strict_t_minus_1"
    assert rot["result"]["mode"] == "reference_demo"
    assert rot["result"]["trade_periods"] > 0


def test_portfolio_snapshot_and_decision_memo_with_counter_evidence_and_red_line(
    store: _FakeStore,
) -> None:
    ledger = PortfolioLedgerStore(store.root)
    acct = ledger.create_account(
        "alice",
        name="模拟组合A",
        account_type="paper_simulation",
        initial_cash=100000.0,
        as_of="2026-12-01",
    )
    ledger.append_event(
        "alice",
        acct["account_id"],
        event_type="buy_fill",
        receipt_id="r_buy_1",
        event_time="2026-12-02",
        security_id="600519.SH",
        quantity=100,
        price=250.0,
        fee=25.0,
        payload={"name": "贵州茅台", "sector": "消费"},
    )

    snap = dispatch_rsi600_mcp_tool(
        "rwb_rsi_portfolio_snapshot",
        {
            "account_id": acct["account_id"],
            "market_prices": {"600519.SH": 260.0},
            "include_lookthrough": True,
        },
        store=store,
        owner="alice",
    )
    assert snap["pillar"] == "pillar_7_portfolio_decision"
    assert snap["live_execution_enabled"] is False
    assert snap["result"]["read_only"] is True
    assert snap["result"]["live_execution_enabled"] is False
    assert snap["result"]["nav"] == pytest.approx(100975.0)
    assert "lookthrough_risk" in snap["result"]

    # Bob cannot inspect Alice's account
    with pytest.raises(ValueError, match="account_not_found"):
        dispatch_rsi600_mcp_tool(
            "rwb_rsi_portfolio_snapshot",
            {"account_id": acct["account_id"]},
            store=store,
            owner="bob",
        )

    # Bob's consolidated overview shows 0 accounts
    bob_overview = dispatch_rsi600_mcp_tool(
        "rwb_rsi_portfolio_snapshot",
        {},
        store=store,
        owner="bob",
    )
    assert bob_overview["result"]["account_count"] == 0
    assert bob_overview["result"]["live_execution_enabled"] is False

    # Mandatory strongest_counter_evidence on decision memo
    with pytest.raises(ValueError, match="counter_evidence_required"):
        dispatch_rsi600_mcp_tool(
            "rwb_rsi_portfolio_decision_memo",
            {
                "security_id": "600519.SH",
                "verdict": "wait",
                "strongest_counter_evidence": "   ",
            },
            store=store,
            owner="alice",
        )

    # Add a hard red line for Alice and verify automatic handbook red-line flagging on memo draft
    handbook.create_handbook_rule(
        store,
        owner="alice",
        layer="hard_red_line",
        title="禁止高杠杆加仓",
        applicability_tags=["pre_decision"],
        condition={"field": "leverage_ratio", "op": "gt", "threshold": 1.0},
        action_guidance="杠杆不得超过 1.0x",
    )

    memo = dispatch_rsi600_mcp_tool(
        "rwb_rsi_portfolio_decision_memo",
        {
            "security_id": "600519.SH",
            "verdict": "buy_staged",
            "as_of": "2027-01-01",
            "evidence_refs": ["model_3stmt_v1"],
            "strongest_counter_evidence": "若批价跌破 2000 元将引发渠道去库存与估值下修",
            "ai_recommendation": {"summary": "分两批建仓"},
            "human_judgment": {"summary": "等待首次回踩买点"},
            "tranches": [
                {
                    "tranche_no": 1,
                    "weight_pct": 0.05,
                    "price_condition": "<= 1500",
                    "evidence_condition": "春节动销同比持平以上",
                    "cancel_condition": "批价连续两周跌破 2000",
                }
            ],
            "exit_plan": {"stop_rule": "核心逻辑证伪时分批退出"},
            "handbook_context": {"leverage_ratio": 1.5},
        },
        store=store,
        owner="alice",
    )
    assert memo["pillar"] == "pillar_7_portfolio_decision"
    assert memo["result"]["is_frozen"] is True
    assert memo["result"]["version"] == 1
    assert memo["result"]["handbook_red_line_triggered"] is True
    assert len(memo["result"]["handbook_hard_blocks"]) == 1
    assert memo["result"]["handbook_check"]["blocked"] is True
    assert memo["result"]["live_execution_enabled"] is False


def test_today_enqueue_decision_and_matrix_audit_and_isolation(store: _FakeStore) -> None:
    enq = dispatch_rsi600_mcp_tool(
        "rwb_rsi_today_enqueue_decision",
        {
            "category": "simulation_approval",
            "title": "是否批准行业轮动模拟组合再平衡",
            "summary_1m": "T-1 四维得分切换至电力公用、银行与电子，预计双边换手 42%。",
            "brief_5m": "详细说明各行业景气度与估值分位变化及手续费拖累测算。",
            "deep_evidence": {"backtest_sharpe": 1.42, "pit_alignment": "strict_t_minus_1"},
            "hard_risk_level": 2,
            "impact_score": 4,
            "evidence_reliability": 0.85,
            "actionability_score": 4,
            "estimated_minutes": 10,
            "default_consequence": "保持原持仓不变，不触发自动调仓",
        },
        store=store,
        owner="alice",
    )
    assert enq["pillar"] == "pillar_3_today_command"
    dec = enq["result"]
    assert dec["status"] == "pending"
    assert set(dec["reading_layers"].keys()) == {"1m", "5m", "deep"}
    assert (
        dec["reading_layers"]["1m"]["as_of"]
        == dec["reading_layers"]["5m"]["as_of"]
        == dec["reading_layers"]["deep"]["as_of"]
    )

    # Tenant isolation on Today decision queue
    bob_decisions = decision_queue.list_decisions(store, owner="bob")
    assert len(bob_decisions) == 0

    # Matrix self-audit (read-only) reflects Alice's tenant records without leaking to Bob
    audit_alice = dispatch_rsi600_mcp_tool(
        "rwb_rsi_matrix_audit",
        {"pillar": "pillar_3_today_command", "limit": 10},
        store=store,
        owner="alice",
    )
    assert audit_alice["pillar"] == "rsi_matrix"
    assert audit_alice["result"]["total_questions"] == 600
    assert audit_alice["result"]["pillars_total"] == 8
    assert audit_alice["result"]["owner"] == "alice"
    assert audit_alice["result"]["owner_total_records"] >= 1
    assert "questions_page" in audit_alice["result"]

    audit_bob = dispatch_rsi600_mcp_tool(
        "rwb_rsi_matrix_audit",
        {},
        store=store,
        owner="bob",
    )
    assert audit_bob["result"]["owner"] == "bob"
    assert audit_bob["result"]["owner_total_records"] == 0
