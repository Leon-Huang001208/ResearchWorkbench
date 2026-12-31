"""Comprehensive unit and HTTP integration tests for Pillar 7 RSI Portfolio Center.

Covers:
- Event-sourced multi-account ledger (paper_simulation vs personal_readonly, ZERO live execution).
- Idempotent receipt_id deduplication & zero fake return on internal transfers.
- Exact point-in-time snapshot reconstruction (cash_available, cash_frozen, cash_pending_settlement, positions, NAV).
- Overnight partial-fill, cancellation, and opening gap reconciliation (Q467/Q472-Q476).
- Multi-layer look-through risk (direct + ETF -> company, sector, shared_customer, supply_chain_node,
  explicit covered_weight + unknown_weight, never auto-relaxing hard limits).
- Optimal trim planner (lowest forgone expected return per risk unit, integer lot_size=100,
  fees, sellable_quantity cap, ranked no_action / min_trim_to_limit / buffered_trim scenarios).
- Opportunity Pool with Q197 waiting conditions & immutable versioned Decision Memos
  (Q198 mandatory strongest_counter_evidence, Q293 tranche triggers, version preservation).
- Performance & attribution engine (Net P&L, TWR, MWR/XIRR Newton+bisection, benchmark comparison,
  layered step-replacement reconciling within 1e-6, Human-vs-AI independent initial-judgment contribution).
- FastAPI router fail-closed 403 auth, Cache-Control: private, no-store, and multi-tenant isolation.
"""

from __future__ import annotations

import math
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_portfolio import (
    AUTO_RELAX_ALLOWED,
    DB_FILENAME,
    LIVE_EXECUTION_ENABLED,
    DecisionCenterError,
    DecisionCenterStore,
    PortfolioLedgerError,
    PortfolioLedgerStore,
    compute_lookthrough_risk,
    compute_portfolio_attribution,
    compute_xirr,
    plan_risk_trim,
    router,
)
from app.research_web.store import Store, StoreError

BASE = "/api/research/rsi-portfolio"


def _build_client(
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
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


# ── 1. Event-Sourced Multi-Account Ledger ────────────────────────────────────


def test_ledger_account_isolation_and_no_live_execution(tmp_path: Path) -> None:
    store = PortfolioLedgerStore(tmp_path)
    assert LIVE_EXECUTION_ENABLED is False
    assert (tmp_path / DB_FILENAME).is_file()

    paper = store.create_account(
        "alice",
        name="红利低波模拟盘",
        account_type="paper_simulation",
        initial_cash=1_000_000.0,
        as_of="2026-01-02T09:30:00+08:00",
    )
    readonly = store.create_account(
        "alice",
        name="个人实盘只读复盘",
        account_type="personal_readonly",
        initial_cash=500_000.0,
        as_of="2026-01-02T09:30:00+08:00",
    )
    assert paper["is_simulation"] is True
    assert paper["is_readonly"] is False
    assert paper["live_execution_enabled"] is False
    assert readonly["is_simulation"] is False
    assert readonly["is_readonly"] is True
    assert readonly["live_execution_enabled"] is False

    # Reject any attempt to enable live execution (Q62/Q128)
    with pytest.raises(PortfolioLedgerError) as exc_info:
        store.create_account(
            "alice",
            name="实盘尝试",
            account_type="paper_simulation",
            live_execution_enabled=True,
        )
    assert exc_info.value.code == "live_execution_forbidden"
    assert exc_info.value.status == 403

    # Reject unsupported account types
    with pytest.raises(PortfolioLedgerError) as bad_type:
        store.create_account("alice", name="非法类型", account_type="live_broker")
    assert bad_type.value.code == "invalid_account_type"


def test_ledger_idempotent_receipts_pit_snapshot_and_internal_transfer_zero_fake_return(
    tmp_path: Path,
) -> None:
    store = PortfolioLedgerStore(tmp_path)
    a1 = store.create_account(
        "alice",
        account_id="sim-1",
        name="模拟主账户",
        account_type="paper_simulation",
        initial_cash=200_000.0,
        as_of="2026-01-05T09:30:00+08:00",
    )
    a2 = store.create_account(
        "alice",
        account_id="sim-2",
        name="模拟备用账户",
        account_type="paper_simulation",
        initial_cash=100_000.0,
        as_of="2026-01-05T09:30:00+08:00",
    )

    # Buy fill with idempotent receipt_id
    r1 = store.append_event(
        "alice",
        a1["account_id"],
        event_type="buy_fill",
        receipt_id="fill-001",
        event_time="2026-01-06T10:00:00+08:00",
        security_id="600519.SH",
        quantity=100,
        price=1500.0,
        fee=45.0,
        payload={"name": "贵州茅台", "sector": "食品饮料", "t_plus_one": True},
    )
    assert r1["booked"] is True
    assert r1["deduplicated"] is False

    # Replaying identical receipt_id NEVER double-books
    r1_dup = store.append_event(
        "alice",
        a1["account_id"],
        event_type="buy_fill",
        receipt_id="fill-001",
        event_time="2026-01-06T10:00:00+08:00",
        security_id="600519.SH",
        quantity=100,
        price=1500.0,
        fee=45.0,
        payload={"name": "贵州茅台", "sector": "食品饮料", "t_plus_one": True},
    )
    assert r1_dup["booked"] is False
    assert r1_dup["deduplicated"] is True

    # Point-in-time snapshot right after buy (T+1 locked -> sellable_quantity=0)
    snap_t1 = store.get_snapshot(
        "alice",
        a1["account_id"],
        as_of="2026-01-06T15:00:00+08:00",
    )
    assert snap_t1["cash_available"] == pytest.approx(200_000.0 - 150_045.0)
    assert len(snap_t1["positions"]) == 1
    assert snap_t1["positions"][0]["quantity"] == 100.0
    assert snap_t1["positions"][0]["sellable_quantity"] == 0.0

    # T+1 settlement unlocks sellable shares, then partial sell with pending cash settlement
    store.append_event(
        "alice",
        a1["account_id"],
        event_type="settlement_arrive",
        receipt_id="settle-shares-001",
        event_time="2026-01-07T09:00:00+08:00",
        security_id="600519.SH",
        payload={"settled_quantity": 100},
    )
    store.append_event(
        "alice",
        a1["account_id"],
        event_type="sell_fill",
        receipt_id="sell-001",
        event_time="2026-01-07T10:30:00+08:00",
        security_id="600519.SH",
        quantity=50,
        price=1600.0,
        fee=20.0,
        tax=40.0,
        payload={"settlement_days": 1},
    )
    snap_t2 = store.get_snapshot("alice", a1["account_id"], as_of="2026-01-07T15:00:00+08:00")
    assert snap_t2["cash_pending_settlement"] == pytest.approx(80_000.0 - 60.0)
    assert snap_t2["positions"][0]["quantity"] == 50.0
    assert snap_t2["positions"][0]["sellable_quantity"] == 50.0

    # Settlement arrives next morning -> moves pending cash to cash_available
    store.append_event(
        "alice",
        a1["account_id"],
        event_type="settlement_arrive",
        receipt_id="settle-cash-001",
        event_time="2026-01-08T09:00:00+08:00",
        amount=79_940.0,
    )
    snap_t3 = store.get_snapshot("alice", a1["account_id"], as_of="2026-01-08T10:00:00+08:00")
    assert snap_t3["cash_pending_settlement"] == pytest.approx(0.0)
    assert snap_t3["cash_available"] == pytest.approx((200_000.0 - 150_045.0) + 79_940.0)

    # Point-in-time query back to Jan 5 still shows exact initial cash & 0 positions
    snap_t0 = store.get_snapshot("alice", a1["account_id"], as_of="2026-01-05T15:00:00+08:00")
    assert snap_t0["cash_available"] == pytest.approx(200_000.0)
    assert snap_t0["positions"] == []

    # Internal transfer between alice's two accounts MUST NEVER generate fake return (Q121)
    before = store.get_consolidated_overview("alice")
    xfer = store.record_internal_transfer(
        "alice",
        from_account_id=a1["account_id"],
        to_account_id=a2["account_id"],
        amount=30_000.0,
        receipt_id="xfer-001",
        event_time="2026-01-09T10:00:00+08:00",
    )
    assert xfer["generates_return"] is False
    after = store.get_consolidated_overview("alice")
    assert after["total_nav"] == pytest.approx(before["total_nav"])
    assert after["total_pnl"] == pytest.approx(before["total_pnl"])
    assert after["internal_transfer_net"] == pytest.approx(0.0)
    assert after["consolidated_return"] == pytest.approx(before["consolidated_return"])

    # Receiving account alone also has ZERO fake PnL from the internal transfer
    snap_a2 = store.get_snapshot("alice", a2["account_id"])
    assert snap_a2["cash_available"] == pytest.approx(130_000.0)
    assert snap_a2["internal_transfer_net"] == pytest.approx(30_000.0)
    assert snap_a2["total_pnl"] == pytest.approx(0.0)


def test_ledger_overnight_partial_cancel_and_gap_reconciliation(tmp_path: Path) -> None:
    store = PortfolioLedgerStore(tmp_path)
    acct = store.create_account(
        "alice",
        account_id="sim-gap",
        name="跨日撮合测试户",
        initial_cash=100_000.0,
        as_of="2026-02-01T09:30:00+08:00",
    )

    # Reserve 50,000 cash for a 500-share buy order @ 100.0
    store.append_event(
        "alice",
        acct["account_id"],
        event_type="cancel_fill_reconcile",
        receipt_id="ord-freeze-1",
        event_time="2026-02-02T14:55:00+08:00",
        security_id="000858.SZ",
        payload={
            "order_id": "ORD-100",
            "side": "buy",
            "frozen_cash_delta": 50_000.0,
            "order_status": "partial_open",
            "unresolved_quantity": 500,
            "limit_price": 100.0,
            "frozen_cash_kept": 50_000.0,
        },
    )
    mid_snap = store.get_snapshot("alice", acct["account_id"])
    assert mid_snap["cash_available"] == pytest.approx(50_000.0)
    assert mid_snap["cash_frozen"] == pytest.approx(50_000.0)
    assert len(mid_snap["unresolved_orders"]) == 1

    # Next morning: 200 filled @ 100.0, but next open gaps UP +5% (105.0 > 3% threshold) -> cancel remaining 300 & release frozen cash!
    rec = store.reconcile_partial_cancel_and_gap(
        "alice",
        acct["account_id"],
        order_id="ORD-100",
        security_id="000858.SZ",
        side="buy",
        ordered_quantity=500,
        filled_quantity=200,
        filled_price=100.0,
        order_limit_price=100.0,
        next_open_price=105.0,
        frozen_cash=50_000.0,
        gap_threshold_pct=0.03,
        policy="carry_forward",
        fee=10.0,
        receipt_id="ord-reconcile-1",
        event_time="2026-02-03T09:25:00+08:00",
    )
    assert rec["gap_breached"] is True
    assert rec["action"] == "cancel_remaining_due_to_gap"
    assert rec["filled_quantity"] == 200.0
    assert rec["cancelled_quantity"] == 300.0
    assert rec["carry_forward_quantity"] == 0.0
    assert rec["cash_released"] == pytest.approx(29_990.0)
    assert rec["snapshot"]["cash_frozen"] == pytest.approx(0.0)
    assert rec["snapshot"]["cash_available"] == pytest.approx(79_990.0)
    assert rec["snapshot"]["unresolved_orders"] == []
    assert rec["snapshot"]["positions"][0]["quantity"] == 200.0


# ── 2. Multi-Layer Look-Through Risk & Optimal Trim Planner ──────────────────


def test_lookthrough_risk_expansion_unknown_weight_and_trim_planner() -> None:
    holdings = [
        # Direct stock A: high expected return (16%), same company & customer & sector
        {
            "security_id": "COMP_A",
            "name": "高预期收益核心股A",
            "holding_type": "stock",
            "company_id": "COMP_A",
            "sector": "半导体",
            "shared_customers": ["CUST_MEGA"],
            "supply_chain_nodes": ["FOUNDRY_X"],
            "quantity": 1800,
            "sellable_quantity": 1800,
            "price": 100.0,
            "lot_size": 100,
            "expected_return": 0.16,
            "fee_bps": 10.0,
        },
        # Direct stock B: lower expected return (6%), shares sector & customer & foundry -> cheaper to trim!
        {
            "security_id": "COMP_B",
            "name": "低预期收益同链股B",
            "holding_type": "stock",
            "company_id": "COMP_B",
            "sector": "半导体",
            "shared_customers": ["CUST_MEGA"],
            "supply_chain_nodes": ["FOUNDRY_X"],
            "quantity": 2200,
            "sellable_quantity": 2200,
            "price": 100.0,
            "lot_size": 100,
            "expected_return": 0.06,
            "fee_bps": 10.0,
        },
        # ETF holding: 40% weight, only 70% mapped (leaving 30% of ETF = 12% portfolio as explicit unknown_weight!)
        {
            "security_id": "ETF_SEMI",
            "name": "半导体ETF",
            "holding_type": "etf",
            "quantity": 40000,
            "sellable_quantity": 40000,
            "price": 10.0,
            "lot_size": 100,
            "expected_return": 0.09,
            "fee_bps": 5.0,
        },
        {
            "security_id": "__CASH__",
            "name": "现金",
            "holding_type": "cash",
            "market_value": 200_000.0,
        },
    ]
    lookthrough_map = {
        "ETF_SEMI": [
            {
                "company_id": "COMP_A",
                "weight": 0.25,  # 0.40 * 0.25 = 0.10 indirect COMP_A -> total COMP_A = 0.18 + 0.10 = 0.28!
                "sector": "半导体",
                "shared_customers": ["CUST_MEGA"],
                "supply_chain_nodes": ["FOUNDRY_X"],
            },
            {
                "company_id": "COMP_C",
                "weight": 0.45,  # 0.40 * 0.45 = 0.18
                "sector": "半导体",
                "shared_customers": ["CUST_OTHER"],
                "supply_chain_nodes": ["OSAT_Y"],
            },
            # Remaining 0.30 of ETF_SEMI intentionally unmapped -> 0.12 unknown_weight
        ]
    }
    limits = {
        "max_single_company": 0.20,
        "max_sector": 0.50,
        "max_shared_customer": 0.40,
        "max_supply_chain_node": 0.40,
        "max_drawdown_budget": 0.15,
    }

    risk = compute_lookthrough_risk(
        holdings,
        lookthrough_map=lookthrough_map,
        limits=limits,
        portfolio_nav=1_000_000.0,
    )
    assert risk["auto_relax_allowed"] is False
    assert AUTO_RELAX_ALLOWED is False
    assert risk["overall_status"] == "breached"
    # Covered = 0.18 (A) + 0.22 (B) + 0.40*0.70 (ETF mapped) = 0.68; Unknown = 0.40*0.30 = 0.12; Cash = 0.20
    assert risk["covered_weight"] == pytest.approx(0.68, abs=1e-6)
    assert risk["unknown_weight"] == pytest.approx(0.12, abs=1e-6)
    assert risk["cash_weight"] == pytest.approx(0.20, abs=1e-6)
    assert len(risk["unmapped_details"]) == 1

    # Verify direct + indirect look-through aggregation on COMP_A
    comp_a = next(r for r in risk["exposures"]["company"] if r["key"] == "COMP_A")
    assert comp_a["direct_exposure"] == pytest.approx(0.18, abs=1e-6)
    assert comp_a["indirect_exposure"] == pytest.approx(0.10, abs=1e-6)
    assert comp_a["exposure"] == pytest.approx(0.28, abs=1e-6)
    assert comp_a["status"] == "breached"

    # Run optimal trim planner
    plan = plan_risk_trim(
        holdings,
        lookthrough_map=lookthrough_map,
        limits=limits,
        portfolio_nav=1_000_000.0,
        buffer_ratio=0.05,
    )
    assert plan["auto_relax_allowed"] is False
    scenario_map = {s["scenario_id"]: s for s in plan["scenarios"]}
    assert set(scenario_map.keys()) == {"no_action", "min_trim_to_limit", "buffered_trim"}

    no_act = scenario_map["no_action"]
    min_trim = scenario_map["min_trim_to_limit"]
    buf_trim = scenario_map["buffered_trim"]

    assert no_act["resolved_all_breaches"] is False
    assert min_trim["resolved_all_breaches"] is True
    assert buf_trim["resolved_all_breaches"] is True
    assert min_trim["rank"] == 1

    # Every trade must respect integer lot_size=100 & positive fees
    for tr in min_trim["trades"]:
        assert tr["sell_quantity"] % tr["lot_size"] == 0
        assert tr["fee_amount"] > 0

    # COMP_B (expected_return=6%) must be chosen BEFORE COMP_A (expected_return=16%) for shared sector/customer trim
    first_trade = min_trim["trades"][0]
    assert first_trade["security_id"] == "COMP_B"


def test_trim_planner_respects_sellable_quantity_cap_and_never_relaxes_limits() -> None:
    holdings = [
        {
            "security_id": "LOCKED_STOCK",
            "holding_type": "stock",
            "company_id": "LOCKED_STOCK",
            "sector": "能源",
            "quantity": 3000,
            "sellable_quantity": 200,  # Only 2 lots sellable (T+1 locked!)
            "price": 100.0,
            "lot_size": 100,
            "expected_return": 0.05,
        },
        {"security_id": "__CASH__", "holding_type": "cash", "market_value": 700_000.0},
    ]
    plan = plan_risk_trim(
        holdings,
        limits={"max_single_company": 0.15},
        portfolio_nav=1_000_000.0,
    )
    min_trim = next(s for s in plan["scenarios"] if s["scenario_id"] == "min_trim_to_limit")
    assert min_trim["trades"][0]["sell_quantity"] == 200.0
    assert min_trim["resolved_all_breaches"] is False
    assert min_trim["infeasible_reason"] != ""
    assert plan["auto_relax_allowed"] is False


# ── 3. Opportunity Pool & Immutable Versioned Decision Memos ─────────────────


def test_opportunity_pool_and_immutable_versioned_decision_memos(tmp_path: Path) -> None:
    store = DecisionCenterStore(tmp_path)

    # Opportunity pool with Q197 waiting conditions
    opp = store.upsert_opportunity(
        "alice",
        security_id="600900.SH",
        name="长江电力",
        stage="investable",
        price_limit=28.0,
        current_price=29.5,  # Above limit!
        evidence_condition="来水偏丰且季报发电量同比转正",
        evidence_met=False,
        valuation_expires_at="2026-06-30",
        portfolio_constraint_ok=True,
        as_of="2026-05-01",
    )
    assert opp["readiness"]["actionable"] is False
    assert "price_above_limit" in opp["readiness"]["blocking_conditions"]
    assert "evidence_condition_unmet" in opp["readiness"]["blocking_conditions"]

    # Update conditions so all waiting conditions pass
    opp2 = store.upsert_opportunity(
        "alice",
        opportunity_id=opp["opportunity_id"],
        security_id="600900.SH",
        name="长江电力",
        stage="investable",
        price_limit=28.0,
        current_price=27.2,
        evidence_condition="来水偏丰且季报发电量同比转正",
        evidence_met=True,
        valuation_expires_at="2026-06-30",
        portfolio_constraint_ok=True,
        as_of="2026-05-15",
    )
    assert opp2["readiness"]["actionable"] is True
    assert opp2["readiness"]["blocking_conditions"] == []

    # Q198: Empty strongest_counter_evidence MUST be rejected!
    with pytest.raises(DecisionCenterError) as exc_counter:
        store.create_decision_memo(
            "alice",
            security_id="600900.SH",
            as_of="2026-05-15",
            evidence_refs=["ev-q1-2026"],
            strongest_counter_evidence="   ",
            ai_recommendation={"verdict": "buy_staged"},
            human_judgment={"verdict": "buy_staged"},
            verdict="buy_staged",
            tranches=[
                {
                    "price_condition": "<= 28.0",
                    "evidence_condition": "发电量同比增长",
                    "cancel_condition": "高开超 3% 撤单",
                }
            ],
            exit_plan={"stop_loss": "基本面证伪退出"},
        )
    assert exc_counter.value.code == "counter_evidence_required"

    # Q293: Tranche missing cancel_condition MUST be rejected!
    with pytest.raises(DecisionCenterError) as exc_tranche:
        store.create_decision_memo(
            "alice",
            security_id="600900.SH",
            as_of="2026-05-15",
            evidence_refs=["ev-q1-2026"],
            strongest_counter_evidence="极端枯水年导致发电量下滑 15% 以上",
            ai_recommendation={"verdict": "buy_staged"},
            human_judgment={"verdict": "buy_staged"},
            verdict="buy_staged",
            tranches=[{"price_condition": "<= 28.0", "evidence_condition": "ok"}],
            exit_plan={"stop_loss": "基本面证伪退出"},
        )
    assert exc_tranche.value.code == "tranche_conditions_incomplete"

    # Create valid frozen v1 Decision Memo
    v1 = store.create_decision_memo(
        "alice",
        security_id="600900.SH",
        as_of="2026-05-15",
        evidence_refs=["ev-q1-2026"],
        strongest_counter_evidence="若长江流域遭遇极端枯水年且市场化电价下调，自由现金流将承压",
        ai_recommendation={"verdict": "buy_staged", "target_weight": 0.08},
        human_judgment={"verdict": "buy_staged", "target_weight": 0.06},
        verdict="buy_staged",
        tranches=[
            {
                "tranche_no": 1,
                "weight_pct": 0.03,
                "price_condition": "<= 28.0 元",
                "evidence_condition": "Q1 发电量同比 >= 0%",
                "cancel_condition": "次日高开 > 3% 撤单",
            }
        ],
        exit_plan={"valuation_exit": "股息率低于 2.8% 分批减仓"},
        restart_condition="若撤单，回落至 27.5 以下重启",
    )
    assert v1["version"] == 1
    assert v1["is_frozen"] is True

    # Revising memo creates immutable v2 while preserving v1 verbatim!
    v2 = store.create_decision_memo(
        "alice",
        security_id="600900.SH",
        as_of="2026-05-20",
        evidence_refs=["ev-q1-2026", "ev-may-hydro"],
        strongest_counter_evidence="市场化电价下调幅度可能超出预期",
        ai_recommendation={"verdict": "hold", "target_weight": 0.06},
        human_judgment={"verdict": "hold", "target_weight": 0.06},
        verdict="hold",
        exit_plan={"valuation_exit": "股息率低于 2.6% 分批减仓"},
        parent_memo_id=v1["memo_id"],
    )
    assert v2["version"] == 2
    assert v2["memo_group_id"] == v1["memo_group_id"]
    assert v2["supersedes_memo_id"] == v1["memo_id"]
    assert v2["content_hash"] != v1["content_hash"]

    # v1 remains intact and frozen
    v1_reloaded = store.get_decision_memo("alice", v1["memo_id"])
    assert v1_reloaded["version"] == 1
    assert v1_reloaded["content_hash"] == v1["content_hash"]
    assert v1_reloaded["strongest_counter_evidence"] == v1["strongest_counter_evidence"]


# ── 4. Performance & Layered / Human-vs-AI Attribution Engine ────────────────


def test_attribution_twr_mwr_xirr_reconciliation_and_human_vs_ai() -> None:
    # Exact XIRR check: invest -100 on 2026-01-01, invest -100 on 2026-07-02, end with +230 on 2027-01-01
    xirr = compute_xirr(
        [
            (date(2026, 1, 1), -100.0),
            (date(2026, 7, 2), -100.0),
            (date(2027, 1, 1), 230.0),
        ]
    )
    assert xirr["converged"] is True
    r = xirr["mwr_annualized"]
    # Verify exact NPV(r) == 0 within 1e-6
    npv = -100.0 + (-100.0) / ((1.0 + r) ** (182 / 365.0)) + 230.0 / ((1.0 + r) ** (365 / 365.0))
    assert abs(npv) < 1e-6

    # Full portfolio attribution with external flow, benchmark, layered drags & Human-vs-AI
    result = compute_portfolio_attribution(
        valuations=[
            {"date": "2026-01-01", "nav": 100_000.0, "external_flow": 0.0},
            {"date": "2026-04-01", "nav": 110_000.0, "external_flow": 0.0},  # +10%
            {
                "date": "2026-07-01",
                "nav": 176_000.0,
                "external_flow": 50_000.0,
            },  # (110+50)=160 -> 176 (+10%)
        ],
        flow_timing="start",
        benchmark_return=0.12,
        target_model_return=0.235,
        feasible_portfolio_return=0.225,  # -1.0% feasibility drag
        gross_executed_return=0.218,  # -0.7% slippage drag
        fee_drag=-0.004,  # -0.4% fee drag
        decisions=[
            {
                "decision_id": "D1",
                "security_id": "600519.SH",
                "ai_initial": {"action": "buy", "target_weight": 0.10, "realized_return": 0.20},
                "human_initial": {"action": "buy", "target_weight": 0.05, "realized_return": 0.20},
                "final_executed": {
                    "action": "buy",
                    "executed_weight": 0.15,
                    "realized_return": 0.20,
                },
                "rejected_feasible": False,
            },
            {
                "decision_id": "D2",
                "security_id": "300750.SZ",
                "ai_initial": {"action": "buy", "target_weight": 0.10, "realized_return": 0.12},
                "human_initial": {
                    "action": "reject",
                    "target_weight": 0.0,
                    "realized_return": 0.12,
                },
                "final_executed": {
                    "action": "reject",
                    "executed_weight": 0.0,
                    "realized_return": 0.12,
                },
                "rejected_feasible": True,
            },
        ],
    )

    perf = result["performance"]
    assert perf["net_pnl"] == pytest.approx(26_000.0)
    # TWR = (1.10 * 1.10) - 1 = 0.21 exactly (unaffected by the +50k external deposit!)
    assert perf["twr"] == pytest.approx(0.21, abs=1e-8)
    assert perf["active_return_twr"] == pytest.approx(0.09, abs=1e-8)
    assert perf["mwr_converged"] is True

    # Layered step-replacement strictly reconciles within 1e-6
    layered = result["layered_attribution"]
    assert layered["reconciled"] is True
    assert abs(layered["reconciliation_diff"]) <= 1e-6
    reconstructed = (
        layered["target_model_return"]
        + layered["constraint_feasibility_drag"]
        + layered["execution_slippage_drag"]
        + layered["fee_drag"]
        + layered["residual_unexplained"]
    )
    assert math.isclose(reconstructed, layered["actual_net_return"], abs_tol=1e-6)

    # Human vs AI contribution check
    hvai = result["human_vs_ai"]
    # AI initial = 0.10*0.20 + 0.10*0.12 = 0.032
    assert hvai["ai_initial_return"] == pytest.approx(0.032, abs=1e-6)
    # Human initial = 0.05*0.20 + 0 = 0.010
    assert hvai["human_initial_return"] == pytest.approx(0.010, abs=1e-6)
    # Final executed = 0.15*0.20 + 0 = 0.030
    assert hvai["final_executed_return"] == pytest.approx(0.030, abs=1e-6)
    assert hvai["human_override_alpha"] == pytest.approx(-0.002, abs=1e-6)
    assert hvai["ai_collaboration_alpha"] == pytest.approx(0.020, abs=1e-6)
    assert hvai["rejected_feasible_count"] == 1
    assert hvai["rejected_feasible_opportunity_cost"] == pytest.approx(0.012, abs=1e-6)


# ── 5. FastAPI Router E2E Auth, Cache-Control & Multi-Tenant Isolation ───────


def test_http_routes_auth_cache_control_and_tenant_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    anon = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)

    # Every endpoint must fail closed with 403 and Cache-Control: private, no-store
    for method, path, payload in [
        ("GET", f"{BASE}/overview", None),
        ("GET", f"{BASE}/accounts", None),
        ("POST", f"{BASE}/accounts", {"name": "未授权账户"}),
        (
            "POST",
            f"{BASE}/accounts/acct_1/events",
            {"event_type": "deposit", "receipt_id": "r1", "amount": 100.0},
        ),
        ("GET", f"{BASE}/accounts/acct_1/snapshot", None),
        ("POST", f"{BASE}/risk/lookthrough", {"holdings": []}),
        ("POST", f"{BASE}/risk/trim-plan", {"holdings": []}),
        ("GET", f"{BASE}/decisions", None),
        ("POST", f"{BASE}/opportunities", {"security_id": "600519.SH"}),
        (
            "POST",
            f"{BASE}/decisions",
            {
                "security_id": "600519.SH",
                "as_of": "2026-06-01",
                "strongest_counter_evidence": "x",
                "verdict": "wait",
            },
        ),
        (
            "POST",
            f"{BASE}/attribution/compute",
            {
                "valuations": [
                    {"date": "2026-01-01", "nav": 100.0},
                    {"date": "2026-02-01", "nav": 105.0},
                ]
            },
        ),
    ]:
        res = anon.request(method, path, json=payload)
        assert res.status_code == 403, f"{method} {path} returned {res.status_code}: {res.text}"

    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    # Alice creates account, books event, creates opportunity & memo, computes risk & attribution
    r_acct = alice.post(
        f"{BASE}/accounts",
        json={
            "name": "Alice模拟组合",
            "account_type": "paper_simulation",
            "initial_cash": 500_000.0,
        },
    )
    assert r_acct.status_code == 201, r_acct.text
    assert r_acct.headers["cache-control"] == "private, no-store"
    acct_id = r_acct.json()["account"]["account_id"]
    assert r_acct.json()["account"]["live_execution_enabled"] is False

    # Reject live_execution_enabled=True via HTTP
    r_live = alice.post(
        f"{BASE}/accounts",
        json={"name": "非法实盘", "live_execution_enabled": True},
    )
    assert r_live.status_code == 403

    # Book buy_fill & verify idempotent replay returns 200 deduplicated=True
    ev_body = {
        "event_type": "buy_fill",
        "receipt_id": "http-rcpt-1",
        "security_id": "600519.SH",
        "quantity": 100,
        "price": 1500.0,
        "fee": 50.0,
        "payload": {"sector": "食品饮料"},
    }
    r_ev1 = alice.post(f"{BASE}/accounts/{acct_id}/events", json=ev_body)
    assert r_ev1.status_code == 201
    assert r_ev1.json()["deduplicated"] is False

    r_ev2 = alice.post(f"{BASE}/accounts/{acct_id}/events", json=ev_body)
    assert r_ev2.status_code == 200
    assert r_ev2.json()["deduplicated"] is True

    r_snap = alice.get(f"{BASE}/accounts/{acct_id}/snapshot")
    assert r_snap.status_code == 200
    assert r_snap.headers["cache-control"] == "private, no-store"
    assert r_snap.json()["positions"][0]["quantity"] == 100.0

    # Risk lookthrough & trim-plan via account_id
    r_lt = alice.post(f"{BASE}/risk/lookthrough", json={"account_id": acct_id})
    assert r_lt.status_code == 200
    assert r_lt.json()["auto_relax_allowed"] is False

    r_tp = alice.post(
        f"{BASE}/risk/trim-plan",
        json={"account_id": acct_id, "limits": {"max_single_company": 0.15}},
    )
    assert r_tp.status_code == 200
    assert len(r_tp.json()["scenarios"]) == 3

    # Opportunity & Decision Memo (reject empty strongest_counter_evidence -> 422)
    r_opp = alice.post(
        f"{BASE}/opportunities",
        json={"security_id": "600900.SH", "stage": "watchlist", "price_limit": 28.0},
    )
    assert r_opp.status_code == 201

    r_bad_memo = alice.post(
        f"{BASE}/decisions",
        json={
            "security_id": "600900.SH",
            "as_of": "2026-06-01",
            "strongest_counter_evidence": "",
            "verdict": "wait",
        },
    )
    assert r_bad_memo.status_code == 422

    r_memo = alice.post(
        f"{BASE}/decisions",
        json={
            "security_id": "600900.SH",
            "as_of": "2026-06-01",
            "strongest_counter_evidence": "极端枯水导致盈利下滑",
            "verdict": "wait",
            "restart_condition": "股息率回升至 3.8%",
        },
    )
    assert r_memo.status_code == 201

    r_attr = alice.post(
        f"{BASE}/attribution/compute",
        json={
            "valuations": [
                {"date": "2026-01-01", "nav": 500_000.0},
                {"date": "2026-06-01", "nav": 540_000.0},
            ],
            "benchmark_return": 0.04,
            "fee_drag": -0.001,
        },
    )
    assert r_attr.status_code == 200
    assert r_attr.json()["layered_attribution"]["reconciled"] is True

    # Strict multi-tenant isolation: Bob cannot see Alice's accounts, opportunities, or memos!
    bob_ov = bob.get(f"{BASE}/overview")
    assert bob_ov.status_code == 200
    assert bob_ov.json()["consolidated"]["account_count"] == 0
    assert bob_ov.json()["opportunity_summary"]["total"] == 0
    assert bob_ov.json()["decision_summary"]["total_memos"] == 0

    bob_snap = bob.get(f"{BASE}/accounts/{acct_id}/snapshot")
    assert bob_snap.status_code == 404
