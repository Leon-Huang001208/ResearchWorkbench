"""Unit and end-to-end HTTP integration tests for Pillar 6 Deep Research Center (Q169-Q576)."""

from __future__ import annotations

import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_deep_research import (
    DB_FILENAME,
    build_three_statement_model,
    evaluate_company_valuation,
    evaluate_industry_dossier,
    identify_four_cycles,
    list_industry_templates,
    reconcile_orders,
    router,
)
from app.research_web.store import Store, StoreError

API = "/api/research/rsi-deep"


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


# ── 1. Macro 4-Cycle, Localized Clock & Policy Transmission Tests ─────────────


def test_macro_four_cycles_honors_unknown_and_transition_without_fake_certainty() -> None:
    # Empty indicators -> all 4 cycles unknown, clock unknown
    empty_res = identify_four_cycles([], region="CN")
    assert empty_res["investment_clock_phase"] == "unknown"
    assert empty_res["unknown_count"] == 4
    for key in ("growth_cycle", "inventory_cycle", "credit_cycle", "liquidity_cycle"):
        assert empty_res["cycles"][key]["state"] == "unknown"

    # Conflicting signals in growth + missing inventory -> explicit transition & unknown
    mixed_res = identify_four_cycles(
        [
            {
                "indicator_code": "pmi",
                "cycle_bucket": "growth",
                "value": 51.2,
                "prior_value": 50.0,
                "effective_at": "2026-10-31",
                "published_at": "2026-11-01",
                "revision_tag": "final",
            },
            {
                "indicator_code": "industrial_output",
                "cycle_bucket": "growth",
                "yoy_delta": -1.1,
                "effective_at": "2026-10-31",
                "published_at": "2026-11-15",
                "revision_tag": "preliminary",
            },
            {
                "indicator_code": "dr007",
                "cycle_bucket": "liquidity",
                "value": 1.65,
                "prior_value": 1.90,
                "effective_at": "2026-11-05",
                "published_at": "2026-11-06",
                "revision_tag": "final",
            },
        ],
        region="CN",
    )
    assert mixed_res["cycles"]["growth_cycle"]["state"] == "transition"
    assert mixed_res["cycles"]["inventory_cycle"]["state"] == "unknown"
    assert mixed_res["cycles"]["liquidity_cycle"]["state"] == "easing"
    assert mixed_res["investment_clock_phase"] == "unknown"
    assert mixed_res["confirmation_lag_days"] > 0


def test_macro_investment_clock_quadrants_and_policy_transmission_counter_evidence() -> None:
    res = identify_four_cycles(
        [
            {
                "indicator_code": "pmi",
                "cycle_bucket": "growth",
                "value": 51.6,
                "prior_value": 50.1,
                "effective_at": "2026-11-30",
                "published_at": "2026-12-01",
                "revision_tag": "final",
            },
            {
                "indicator_code": "finished_goods_inv",
                "cycle_bucket": "inventory",
                "yoy_delta": 1.4,
                "effective_at": "2026-11-30",
                "published_at": "2026-12-15",
                "revision_tag": "preliminary",
            },
            {
                "indicator_code": "credit_impulse",
                "cycle_bucket": "credit",
                "momentum": 1.8,
                "effective_at": "2026-11-30",
                "published_at": "2026-12-12",
                "revision_tag": "preliminary",
            },
            {
                "indicator_code": "dr007",
                "cycle_bucket": "liquidity",
                "value": 1.65,
                "prior_value": 1.95,
                "effective_at": "2026-12-09",
                "published_at": "2026-12-10",
                "revision_tag": "final",
            },
            {
                "indicator_code": "cpi",
                "cycle_bucket": "inflation",
                "yoy_delta": -0.5,
                "effective_at": "2026-11-30",
                "published_at": "2026-12-09",
                "revision_tag": "final",
            },
        ],
        policy_events=[
            {"stage": "expectation", "summary": "重要会议定调扩内需"},
            {"stage": "text", "summary": "发改委印发细则"},
            {"stage": "funding", "summary": "特别国债资金拨付到位"},
            {
                "stage": "real_effect",
                "summary": "水泥与挖掘机开工率反向下滑",
                "is_counter_evidence": True,
            },
        ],
        region="CN",
    )
    assert res["investment_clock_phase"] == "recovery"
    assert res["resonance_count"] == 4
    assert res["divergence_count"] == 0
    assert res["cycles"]["inventory_cycle"]["state"] == "active_restocking"
    assert res["policy_transmission"]["current_stage"] == "funding"
    assert res["policy_transmission"]["transmission_blocked"] is True


# ── 2. Industry 5 Templates, Financial Override & Inflection Staging ──────────


def test_industry_templates_and_financial_nim_credit_cost_roe_override() -> None:
    templates = list_industry_templates()
    keys = [t["template_key"] for t in templates]
    assert keys == ["consumer", "manufacturing", "tech", "cyclical", "financial"]

    fin_dossier = evaluate_industry_dossier(
        industry_code="SW-BANK",
        industry_name="股份制与城商行",
        template_key="financial",
        prosperity_dimensions={
            "demand": {"score": 0.9, "trend": "up", "evidence": "信贷投放稳健"},
            "supply": {"score": 0.6, "trend": "up", "evidence": "存款成本压降"},
            "inventory": {"score": 1.5, "trend": "up", "evidence": "应被金融模板覆盖"},
            "price": {"score": 0.7, "trend": "up", "evidence": "息差企稳"},
            "unit_economics": {"score": 0.8, "trend": "up", "evidence": "拨备覆盖充裕"},
            "earnings": {"score": 1.0, "trend": "up", "evidence": "归母净利改善"},
        },
        financial_overrides={"nim_pct": 1.92, "credit_cost_pct": 0.68, "roe_pct": 12.4},
        competitive_landscape={
            "cr3_pct": 62.0,
            "barriers": ["牌照壁垒", "低成本核心负债网络"],
            "value_chain_profit_split": {
                "upstream_pct": 20,
                "midstream_pct": 55,
                "downstream_pct": 25,
            },
        },
        evidence_sources=["上市银行季报", "央行货政报告"],
    )
    assert fin_dossier["prosperity_dimensions"]["inventory"]["applicable"] is False
    assert fin_dossier["prosperity_dimensions"]["inventory"]["trend"] == "not_applicable"
    assert fin_dossier["financial_overrides"]["inventory_override_applied"] is True
    assert fin_dossier["financial_overrides"]["composite_score"] == 1.0
    assert fin_dossier["inflection_stage"] == "confirmed"
    assert fin_dossier["competitive_landscape"]["landscape_rating"] == "concentrated_moat"
    assert fin_dossier["competitive_landscape"]["value_chain_profit_split"]["sum_is_100"] is True

    # Counter-evidence invalidates thesis
    inv_dossier = evaluate_industry_dossier(
        industry_code="SW-SOLAR",
        industry_name="光伏组件",
        template_key="manufacturing",
        prosperity_dimensions={
            "demand": {"score": 0.2, "trend": "flat"},
            "price": {"score": -1.5, "trend": "down"},
            "earnings": {"score": -1.6, "trend": "down"},
            "unit_economics": {"score": -1.2, "trend": "down"},
        },
        counter_evidence=["组件招标价跌破现金成本", "头部厂季度亏损扩大"],
    )
    assert inv_dossier["inflection_stage"] == "invalidated"


# ── 3. Linked 3-Statement, Valuation, Reverse-Solver & Dual Price Ceiling ─────


def test_three_statement_accounting_identity_and_stress_test() -> None:
    model = build_three_statement_model(
        {
            "horizon_years": 5,
            "order_backlog": 1500.0,
            "order_growth_rate": 0.14,
            "acceptance_rate": 0.85,
            "asp": 1.3,
            "gross_margin": 0.38,
            "opex_ratio": 0.14,
            "ar_days": 55,
            "inv_days": 65,
            "ap_days": 45,
        }
    )
    assert model["balance_check_ok"] is True
    assert model["max_balance_diff"] < 1e-4

    for scen in ("bear", "base", "bull"):
        sc_data = model["scenarios"][scen]
        assert sc_data["balance_check_ok"] is True
        assert len(sc_data["years"]) == 5
        for y in sc_data["years"]:
            assert abs(y["total_assets"] - y["liabilities_plus_equity"]) < 1e-4
            assert y["balance_check_ok"] is True

    assert model["stress_test"]["balance_check_ok"] is True

    # Reject unbalanced opening balance sheet
    with pytest.raises(ValueError, match="期初资产负债表未配平"):
        build_three_statement_model({"opening_cash": 100.0, "opening_equity": 99999.0})


def test_company_valuation_implied_expectations_and_dual_price_ceiling() -> None:
    base_params = {
        "symbol": "300750.SZ",
        "company_name": "新能源龙头",
        "current_price": 22.0,
        "diluted_shares": 100.0,
        "horizon_years": 5,
        "order_backlog": 1200.0,
        "order_growth_rate": 0.14,
        "acceptance_rate": 0.86,
        "asp": 1.25,
        "gross_margin": 0.38,
        "opex_ratio": 0.13,
        "wacc": 0.095,
        "exit_fcf_multiple": 15.0,
        "non_operating_assets": 60.0,
        "minority_interest": 20.0,
        "required_mos": 0.25,
        "required_irr": 0.15,
        "holding_years": 3,
    }
    res = evaluate_company_valuation(base_params)
    assert res["balance_check_ok"] is True

    # Bear < Base < Bull
    rng = res["dcf_valuation"]["per_share_range"]
    assert rng["bear"] < rng["base"] < rng["bull"]

    # Relative cross-check present
    assert res["relative_valuation"]["pe_implied_per_share"] is not None
    assert res["relative_valuation"]["ev_ebitda_implied_per_share"] is not None
    assert res["relative_valuation"]["divergence_explanation"]

    # Reverse-solver returns multiple conditional solutions reconstructing current_price accurately
    sols = res["implied_expectations"]["conditional_solutions"]
    assert len(sols) >= 2
    by_id = {s["id"]: s for s in sols}
    assert by_id["implied_cagr"]["solvable"] is True
    assert abs(by_id["implied_cagr"]["reconstructed_price"] - 22.0) < 1e-3
    assert by_id["implied_exit_multiple"]["solvable"] is True
    assert abs(by_id["implied_exit_multiple"]["reconstructed_price"] - 22.0) < 1e-3

    # Dual Price Ceiling exact min check
    dual = res["dual_price_ceiling"]
    assert (
        abs(
            dual["effective_buy_ceiling"]
            - min(dual["margin_of_safety_ceiling"], dual["target_return_ceiling"])
        )
        < 1e-4
    )

    # Test all 4 action gates
    ready = evaluate_company_valuation(
        {**base_params, "current_price": max(1.0, dual["effective_buy_ceiling"] * 0.8)}
    )
    assert ready["action_gate"] == "ready_for_deliberation"

    wait_price = (dual["effective_buy_ceiling"] + rng["base"]) / 2.0
    wait_res = evaluate_company_valuation({**base_params, "current_price": wait_price})
    assert wait_res["action_gate"] == "wait"

    obs_res = evaluate_company_valuation({**base_params, "current_price": rng["base"] * 1.4})
    assert obs_res["action_gate"] == "observe"

    need_ev = evaluate_company_valuation({**base_params, "evidence_complete": False})
    assert need_ev["action_gate"] == "need_evidence"


# ── 4. Order Deduplication & Supplemental Contract Net-Delta Audit ────────────


def test_reconcile_orders_net_delta_duplicates_and_non_zero_missing_evidence() -> None:
    orders = [
        {
            "contract_id": "C-001",
            "performance_obligation_id": "OBL-1",
            "customer": "客户A",
            "amount": 300.0,
            "signed_date": "2026-01-10",
            "event_type": "new",
            "evidence_status": "verified",
        },
        # Supplemental amendment on same obligation: total restated 300 -> 420 => net delta = 120, stripped = 300
        {
            "contract_id": "C-001-S1",
            "parent_contract_id": "C-001",
            "performance_obligation_id": "OBL-1",
            "customer": "客户A",
            "amount": 420.0,
            "signed_date": "2026-03-15",
            "event_type": "supplement",
            "has_independent_payment_terms": False,
            "evidence_status": "verified",
        },
        # Exact restated duplicate on same obligation -> stripped = 420, net delta = 0
        {
            "contract_id": "C-001-DUP",
            "parent_contract_id": "C-001",
            "performance_obligation_id": "OBL-1",
            "customer": "客户A",
            "amount": 420.0,
            "signed_date": "2026-03-18",
            "event_type": "supplement",
            "has_independent_payment_terms": False,
            "evidence_status": "verified",
        },
        # Independent payment terms supplement -> full 80 counted
        {
            "contract_id": "C-001-S2",
            "parent_contract_id": "C-001",
            "performance_obligation_id": "OBL-1",
            "customer": "客户A",
            "amount": 80.0,
            "signed_date": "2026-04-01",
            "event_type": "supplement",
            "has_independent_payment_terms": True,
            "payment_terms": "独立验收付款节点",
            "evidence_status": "verified",
        },
        # Partial cancellation of 50 -> net delta = -50
        {
            "contract_id": "C-001-CAN",
            "parent_contract_id": "C-001",
            "performance_obligation_id": "OBL-1",
            "customer": "客户A",
            "amount": 50.0,
            "signed_date": "2026-05-01",
            "event_type": "cancellation",
            "evidence_status": "verified",
        },
        # Deferred order -> net delta = 0, tracked in deferred_total
        {
            "contract_id": "C-002-DEF",
            "performance_obligation_id": "OBL-2",
            "customer": "客户B",
            "amount": 90.0,
            "signed_date": "2026-05-10",
            "event_type": "deferral",
            "evidence_status": "verified",
        },
        # Missing evidence -> NEVER treated as zero; placed in pending_verification_range
        {
            "contract_id": "C-003-MISS",
            "performance_obligation_id": "OBL-3",
            "customer": "客户C",
            "amount": 160.0,
            "signed_date": "2026-06-01",
            "event_type": "new",
            "evidence_status": "missing",
            "evidence_min_amount": 70.0,
            "evidence_max_amount": 160.0,
        },
    ]
    res = reconcile_orders(orders, symbol="300750.SZ", company_name="装备龙头")
    # Confirmed net = 300 + 120 + 0 + 80 - 50 = 450
    assert res["confirmed_net_total"] == 450.0
    # Stripped = 300 (from S1 base) + 420 (from DUP) = 720
    assert res["duplicate_stripped_total"] == 720.0
    assert res["cancelled_total"] == 50.0
    assert res["deferred_total"] == 90.0
    assert res["pending_verification_range"]["min"] == 70.0
    assert res["pending_verification_range"]["max"] == 160.0
    assert res["pending_verification_range"]["item_count"] == 1
    assert res["effective_backlog_range"] == {"low": 520.0, "high": 610.0}
    assert res["counts_by_classification"] == {
        "new_order": 1,
        "supplement_delta": 2,
        "duplicate_stripped": 1,
        "cancelled": 1,
        "deferred": 1,
        "pending_verification": 1,
    }


# ── 5. HTTP Routes, Auth Fail-Closed, WAL Persistence & Tenant Isolation ──────


def test_http_routes_auth_fail_closed_and_strict_tenant_isolation(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")
    anon = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)

    # All endpoints must fail closed with 403
    for method, path, payload in [
        ("GET", f"{API}/overview", None),
        ("POST", f"{API}/macro/analyze", {"region": "CN", "indicators": []}),
        ("GET", f"{API}/industries", None),
        (
            "POST",
            f"{API}/industries/dossier",
            {"industry_code": "I1", "industry_name": "消费", "template_key": "consumer"},
        ),
        ("GET", f"{API}/companies", None),
        ("POST", f"{API}/companies/model", {"symbol": "600519.SH", "current_price": 100.0}),
        (
            "POST",
            f"{API}/companies/orders/reconcile",
            {"symbol": "600519.SH", "orders": [{"contract_id": "C1", "amount": 10.0}]},
        ),
    ]:
        resp = anon.request(method, path, json=payload)
        assert resp.status_code == 403, f"{method} {path} returned {resp.status_code}"

    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    # Reject boolean as numeric
    bad_bool = alice.post(
        f"{API}/companies/model",
        json={"symbol": "300750.SZ", "current_price": True},
    )
    assert bad_bool.status_code == 422

    # Alice runs all 4 workflows
    r_macro = alice.post(
        f"{API}/macro/analyze",
        json={
            "region": "CN",
            "indicators": [
                {
                    "indicator_code": "pmi",
                    "value": 51.0,
                    "prior_value": 49.8,
                    "effective_at": "2026-11-30",
                    "published_at": "2026-12-01",
                    "revision_tag": "final",
                },
                {
                    "indicator_code": "cpi",
                    "yoy_delta": -0.3,
                    "effective_at": "2026-11-30",
                    "published_at": "2026-12-09",
                    "revision_tag": "final",
                },
            ],
            "policy_events": [{"stage": "expectation", "summary": "政策预期升温"}],
        },
    )
    assert r_macro.status_code == 200, r_macro.text
    assert r_macro.headers.get("cache-control") == "private, no-store"
    assert r_macro.json()["investment_clock_phase"] == "recovery"

    r_ind = alice.post(
        f"{API}/industries/dossier",
        json={
            "industry_code": "IND-TECH-AI",
            "industry_name": "算力基础设施",
            "template_key": "tech",
            "prosperity_dimensions": {
                "demand": {"score": 1.6, "trend": "up"},
                "price": {"score": 0.9, "trend": "up"},
                "earnings": {"score": 1.3, "trend": "up"},
            },
            "evidence_sources": ["北美云厂Capex", "台积电月度营收"],
        },
    )
    assert r_ind.status_code == 200, r_ind.text
    assert r_ind.json()["inflection_stage"] == "confirmed"

    r_cmp = alice.post(
        f"{API}/companies/model",
        json={
            "symbol": "300750.SZ",
            "company_name": "宁德装备",
            "current_price": 24.0,
            "order_backlog": 1200.0,
            "acceptance_rate": 0.85,
            "asp": 1.25,
        },
    )
    assert r_cmp.status_code == 200, r_cmp.text
    assert r_cmp.json()["balance_check_ok"] is True

    r_ord = alice.post(
        f"{API}/companies/orders/reconcile",
        json={
            "symbol": "300750.SZ",
            "company_name": "宁德装备",
            "orders": [
                {"contract_id": "M1", "performance_obligation_id": "O1", "amount": 200.0},
                {
                    "contract_id": "M1-SUP",
                    "parent_contract_id": "M1",
                    "performance_obligation_id": "O1",
                    "amount": 260.0,
                    "event_type": "supplement",
                },
            ],
        },
    )
    assert r_ord.status_code == 200, r_ord.text
    assert r_ord.json()["confirmed_net_total"] == 260.0
    assert r_ord.json()["duplicate_stripped_total"] == 200.0

    # Verify WAL mode on SQLite DB
    db_path = Path(store.root) / DB_FILENAME
    assert db_path.is_file()
    conn = sqlite3.connect(str(db_path))
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
        assert str(mode).lower() == "wal"
    finally:
        conn.close()

    # Alice sees her records
    alice_ov = alice.get(f"{API}/overview").json()
    assert alice_ov["macro"]["analysis_count"] == 1
    assert alice_ov["industries"]["dossier_count"] == 1
    assert alice_ov["companies"]["model_count"] == 1
    assert alice_ov["orders"]["audit_count"] == 1
    assert alice_ov["orders"]["confirmed_net_total"] == 260.0

    # Bob sees ZERO of Alice's records (strict tenant isolation)
    bob_ov = bob.get(f"{API}/overview").json()
    assert bob_ov["macro"]["analysis_count"] == 0
    assert bob_ov["industries"]["dossier_count"] == 0
    assert bob_ov["companies"]["model_count"] == 0
    assert bob_ov["orders"]["audit_count"] == 0

    bob_ind = bob.get(f"{API}/industries").json()
    assert len(bob_ind["templates"]) == 5
    assert bob_ind["dossiers"] == []

    bob_cmp = bob.get(f"{API}/companies").json()
    assert bob_cmp["models"] == []
    assert bob_cmp["order_audits"] == []
