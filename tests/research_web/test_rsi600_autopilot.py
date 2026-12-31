"""Comprehensive unit & HTTP integration tests for RSI 600 Track A1 Autonomous Research Engine."""

from __future__ import annotations

import sqlite3
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web import research_draft_routes
from app.research_web.research_rsi import sources
from app.research_web.rsi_autopilot import budget_guard, engine, routes, team
from app.research_web.store import Store, StoreError

API = "/api/research/rsi-autopilot"
DRAFTS = "/api/research/research-drafts"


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
    app.include_router(routes.router)
    app.include_router(research_draft_routes.router)
    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        daily_host=None,
        report_workflows=SimpleNamespace(catalog=catalog),
    )
    app.state.report_principal_resolver = (
        (lambda _request: {"principal_id": principal_id}) if principal_id is not None else None
    )

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    sources.bind_request(SimpleNamespace(app=app))
    return TestClient(app)


def _create_sample_draft(client: TestClient, question: str = "验证红利低波 ETF 轮动策略") -> str:
    sources_res = client.get(f"{DRAFTS}/sources")
    assert sources_res.status_code == 200, sources_res.text
    first_source = sources_res.json()["items"][0]
    resp = client.post(
        f"{DRAFTS}/",
        json={
            "request_id": f"req-{abs(hash(question))}",
            "source_id": first_source["source_id"],
            "version": first_source["version"],
            "question": question,
            "as_of": "2026-12-31",
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()["id"]


def test_budget_guard_permission_intersection_templates_and_idempotent_settlement(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")

    # Configure owner policy with local-only B egress and strict limits
    policy = budget_guard.configure_budget_policy(
        store,
        owner="alice",
        monthly_limit_cents=2000,
        project_limit_cents=1000,
        single_run_limit_cents=500,
        currency="CNY",
        cloud_egress_policy="B",
        allowed_sources=["local_draft", "datahub_local"],
        allowed_actions=[
            "intake_evidence",
            "data_coverage_check",
            "reproduction_experiment",
            "live_trade",  # must be stripped automatically
        ],
    )
    assert "live_trade" not in policy["allowed_actions"]
    assert policy["cloud_egress_policy"] == "B"

    # Q585: child template attempts to widen sources, egress to C, actions to live_trade, & budget
    parent_tpl = budget_guard.create_auth_template(
        store,
        owner="alice",
        name="父级研究授权",
        allowed_sources=["local_draft", "datahub_local", "external_paid_web"],
        allowed_actions=["intake_evidence", "data_coverage_check", "live_trade"],
        cloud_egress_policy="C",
        monthly_limit_cents=99999,
        project_limit_cents=99999,
        single_run_limit_cents=99999,
        expires_at="2099-01-01T00:00:00Z",
    )
    assert parent_tpl["allowed_sources"] == ["local_draft", "datahub_local"]
    assert parent_tpl["cloud_egress_policy"] == "B"
    assert parent_tpl["monthly_limit_cents"] == 2000
    assert "external_paid_web" in parent_tpl["widening_blocked"]["denied_sources"]
    assert "live_trade" in parent_tpl["widening_blocked"]["denied_actions"]
    assert parent_tpl["widening_blocked"]["egress_clamped"] is True

    child_tpl = budget_guard.create_auth_template(
        store,
        owner="alice",
        name="子任务窄权限",
        parent_template_id=parent_tpl["template_id"],
        allowed_sources=["local_draft", "datahub_local", "unauthorized_source"],
        allowed_actions=["intake_evidence", "reproduction_experiment"],
        cloud_egress_policy="A",
        project_limit_cents=600,
        single_run_limit_cents=300,
    )
    assert child_tpl["allowed_sources"] == ["local_draft", "datahub_local"]
    assert child_tpl["allowed_actions"] == ["intake_evidence"]
    assert child_tpl["cloud_egress_policy"] == "A"
    assert child_tpl["project_limit_cents"] == 600

    # Revoke template immediately
    revoked = budget_guard.revoke_auth_template(
        store, owner="alice", template_id=child_tpl["template_id"], reason="测试吊销"
    )
    assert revoked["revoked"] is True
    assert revoked["active"] is False

    # Unknown / unbounded cost pauses automatically
    with pytest.raises(StoreError) as exc_info:
        budget_guard.reserve_budget(
            store,
            owner="alice",
            mandate_id="mnd_test",
            step_key="unknown_step",
            estimated_cents=None,
        )
    assert exc_info.value.code == "unknown_cost_paused"

    # Atomic reserve + idempotent settlement (Q587: duplicate settlement_id never double-charges)
    res1 = budget_guard.reserve_budget(
        store,
        owner="alice",
        mandate_id="mnd_test",
        step_key="step_1",
        estimated_cents=400,
    )
    settled_first = budget_guard.settle_budget(
        store,
        owner="alice",
        reservation_id=res1["reservation_id"],
        settlement_id="settle-dup-001",
        actual_cents=350,
    )
    settled_dup = budget_guard.settle_budget(
        store,
        owner="alice",
        reservation_id=res1["reservation_id"],
        settlement_id="settle-dup-001",
        actual_cents=350,
    )
    assert settled_first["actual_cents"] == 350
    assert settled_dup["reservation_id"] == settled_first["reservation_id"]

    # Conflicting amount on same settlement_id must fail closed
    with pytest.raises(StoreError) as conflict_exc:
        budget_guard.settle_budget(
            store,
            owner="alice",
            reservation_id=res1["reservation_id"],
            settlement_id="settle-dup-001",
            actual_cents=300,
        )
    assert conflict_exc.value.code == "settlement_conflict"

    # Release on cancel returns budget back to available balance
    res2 = budget_guard.reserve_budget(
        store,
        owner="alice",
        mandate_id="mnd_test",
        step_key="step_2",
        estimated_cents=400,
    )
    released = budget_guard.release_budget(
        store, owner="alice", reservation_id=res2["reservation_id"], reason="取消任务"
    )
    assert released["status"] == "released"

    ledger = budget_guard.get_budget_ledger(store, owner="alice")
    assert ledger["monthly_settled_cents"] == 350
    assert ledger["monthly_reserved_cents"] == 0
    assert ledger["monthly_remaining_cents"] == 1650


def test_kill_switch_blocks_new_dispatch_but_preserves_inflight_settlement(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    inflight = budget_guard.reserve_budget(
        store,
        owner="alice",
        mandate_id="mnd_ks",
        step_key="inflight_step",
        estimated_cents=200,
    )

    # Activate global kill-switch
    ks = budget_guard.set_kill_switch(
        store,
        owner="alice",
        scope="global",
        paused=True,
        reason="极端波动触发全局急停",
        actor="alice",
    )
    assert ks["effective_paused"] is True

    # New dispatch is blocked
    with pytest.raises(StoreError) as exc_info:
        budget_guard.reserve_budget(
            store,
            owner="alice",
            mandate_id="mnd_ks",
            step_key="new_step",
            estimated_cents=100,
        )
    assert exc_info.value.code == "kill_switch_active"

    # In-flight settlement MUST still succeed during kill-switch (Q591-Q592)
    settled = budget_guard.settle_budget(
        store,
        owner="alice",
        reservation_id=inflight["reservation_id"],
        settlement_id="settle-inflight-1",
        actual_cents=180,
    )
    assert settled["status"] == "settled"
    assert settled["actual_cents"] == 180

    # Resume without explicit human actor fails closed
    with pytest.raises(StoreError) as resume_exc:
        budget_guard.set_kill_switch(
            store, owner="alice", scope="global", paused=False, reason="尝试自动恢复", actor=""
        )
    assert resume_exc.value.code == "human_resume_required"

    # Explicit human resume restores dispatch
    resumed = budget_guard.set_kill_switch(
        store, owner="alice", scope="global", paused=False, reason="人工复核完毕恢复", actor="alice"
    )
    assert resumed["effective_paused"] is False


def test_team_9_roles_independence_guard_and_ic_verbatim_minority_opinions(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    roles = team.list_specialist_roles()
    assert len(roles) == 9
    expected_ids = {
        "research_director",
        "macro_analyst",
        "strategy_analyst",
        "industry_analyst",
        "equity_analyst",
        "quant_engineer",
        "independent_verifier",
        "red_team_auditor",
        "risk_officer",
    }
    assert {r["role_id"] for r in roles} == expected_ids

    # Q146: Author cannot self-verify or self-approve as independent_verifier / red_team_auditor
    with pytest.raises(StoreError) as coi1:
        team.validate_independence(
            author_role="quant_engineer",
            author_id="analyst_zhang",
            verifier_role="independent_verifier",
            verifier_id="analyst_zhang",
        )
    assert coi1.value.code == "conflict_of_interest"

    with pytest.raises(StoreError) as coi2:
        team.validate_independence(
            author_role="red_team_auditor",
            author_id="auditor_li",
            verifier_role="red_team_auditor",
            verifier_id="auditor_wang",
        )
    assert coi2.value.code == "conflict_of_interest"

    mandate = engine.create_mandate(
        store,
        owner="alice",
        question="验证沪深300高股息因子在震荡市的防御表现",
        trigger_type="long_term_goal",
    )

    # IC review rejects self-verification when author_ids overlaps independent_verifier
    with pytest.raises(StoreError) as coi3:
        team.convene_ic_review(
            store,
            owner="alice",
            mandate_id=mandate["mandate_id"],
            votes=[
                {
                    "role_id": "independent_verifier",
                    "reviewer_id": "analyst_zhang",
                    "vote": "approve",
                    "rationale": "尝试自审通过",
                }
            ],
            red_team_objection="极端利率抬升环境下高股息估值可能承压",
            author_ids=["analyst_zhang"],
        )
    assert coi3.value.code == "conflict_of_interest"

    # Valid IC review preserves verbatim minority opinions and enforces human_approval_required
    verbatim_dissent = (
        "少数意见原文：若银行板块息差继续收窄，股息率稳定性将下降，建议先观察两个季度。"
    )
    review = team.convene_ic_review(
        store,
        owner="alice",
        mandate_id=mandate["mandate_id"],
        votes=[
            {
                "role_id": "research_director",
                "reviewer_id": "agent:director",
                "vote": "approve",
                "rationale": "研究链路完整，进入人类终审",
            },
            {
                "role_id": "quant_engineer",
                "reviewer_id": "agent:quant",
                "vote": "approve",
                "rationale": "样本外指标稳定，支持送审",
            },
            {
                "role_id": "red_team_auditor",
                "reviewer_id": "agent:redteam",
                "vote": "defer",
                "rationale": verbatim_dissent,
            },
        ],
        red_team_objection="强反证：银行与煤炭权重过高导致行业集中度风险。",
    )
    assert review["consensus"] == "approve"
    assert review["human_approval_required"] is True
    assert review["live_or_sim_granted"] is False
    assert any(m["verbatim_opinion"] == verbatim_dissent for m in review["minority_opinions"])


def test_engine_end_to_end_autopilot_with_linked_draft_and_halt_gates(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")
    alice = _build_client(store, monkeypatch, principal_id="alice")
    draft_id = _create_sample_draft(alice, "验证红利低波 ETF 月频轮动并做样本外校验")

    # 1) Create mandate bound to real draft + duplicate detection
    m1 = engine.create_mandate(
        store,
        owner="alice",
        question="验证红利低波 ETF 月频轮动并做样本外校验",
        trigger_type="data_event",
        draft_id=draft_id,
    )
    assert m1["duplicate_check"]["is_duplicate"] is False
    assert len(m1["tasks"]) == 7

    m1_dup = engine.create_mandate(
        store,
        owner="alice",
        question="验证红利低波 ETF 月频轮动并做样本外校验",
        trigger_type="autonomous_scan",
        draft_id=draft_id,
    )
    assert m1_dup["duplicate_check"]["is_duplicate"] is True
    assert m1_dup["duplicate_check"]["duplicate_of"] == m1["mandate_id"]

    # 2) Autonomously advance M1-M6 -> automatically halts at M7 human_decision_gate
    adv1 = engine.advance_mandate(store, owner="alice", mandate_id=m1["mandate_id"], max_steps=10)
    assert adv1["steps_executed"] == [
        "intake_evidence",
        "data_coverage_check",
        "reproduction_experiment",
        "independent_verify",
        "red_team_challenge",
        "ic_deliberation",
    ]
    assert adv1["halted"] is True
    assert adv1["halt_reason"] == "final_promotion_gate"
    assert adv1["mandate"]["status"] == "awaiting_human_decision"
    assert adv1["decision_packet"]["human_approval_required"] is True
    assert adv1["decision_packet"]["live_trading_granted"] is False
    assert len(adv1["mandate"]["memos"]) == 5
    assert len(adv1["mandate"]["ic_reviews"]) == 1
    assert adv1["mandate"]["budget_spent_cents"] == 840  # 100+120+200+150+150+120

    # Verify WAL SQLite exists at store.root / rsi_autopilot.sqlite3
    db_file = Path(store.root) / budget_guard.DB_FILENAME
    assert db_file.is_file()

    # 3) Human decision at final gate (immutable, never auto-launches live trading)
    decided = engine.resolve_mandate_decision(
        store,
        owner="alice",
        mandate_id=m1["mandate_id"],
        decision="approve",
        rationale="独立复核与红队反证已审阅，批准进入后续人工模拟排期",
        decided_by="alice",
    )
    assert decided["auto_live_trading_granted"] is False
    assert decided["mandate"]["status"] == "approved"

    # Verify human_decisions immutability trigger at SQLite level
    conn = sqlite3.connect(str(db_file))
    try:
        with pytest.raises(sqlite3.DatabaseError, match="human_decisions_table_is_immutable"):
            conn.execute("UPDATE human_decisions SET decision = 'reject'")
    finally:
        conn.close()

    # 4) Ambiguity halt gate
    amb_m = engine.create_mandate(
        store,
        owner="alice",
        question="未知标的 TBD 待定研究",
        trigger_type="command",
    )
    amb_adv = engine.advance_mandate(store, owner="alice", mandate_id=amb_m["mandate_id"])
    assert amb_adv["halted"] is True
    assert amb_adv["halt_reason"] == "missing_evidence_or_ambiguity"
    assert amb_adv["mandate"]["status"] == "awaiting_human_decision"

    # 5) Budget cap halt gate
    tight_m = engine.create_mandate(
        store,
        owner="alice",
        question="测试低预算上限触发自动暂停闸门",
        budget_cap_cents=150,
    )
    tight_adv = engine.advance_mandate(store, owner="alice", mandate_id=tight_m["mandate_id"])
    assert tight_adv["steps_executed"] == ["intake_evidence"]
    assert tight_adv["halted"] is True
    assert tight_adv["halt_reason"] == "budget_cap_exceeded"

    # 6) Permission boundary halt gate + unauthorized sources stripped by intersection (Q585)
    narrow_m = engine.create_mandate(
        store,
        owner="alice",
        question="仅允许立项阶段以验证权限边界阻断",
        sources=["local_draft", "unauthorized_paid_cloud"],
        requested_actions=["intake_evidence"],
    )
    assert narrow_m["sources"] == ["local_draft"]
    assert "unauthorized_paid_cloud" not in narrow_m["sources"]
    assert "unauthorized_paid_cloud" in (
        narrow_m["effective_permissions"]["widening_blocked"]["denied_sources"]
    )
    narrow_adv = engine.advance_mandate(store, owner="alice", mandate_id=narrow_m["mandate_id"])
    assert narrow_adv["steps_executed"] == ["intake_evidence"]
    assert narrow_adv["halted"] is True
    assert narrow_adv["halt_reason"] == "permission_boundary"
    assert all(
        "source:unauthorized_paid_cloud" not in memo["evidence_refs"]
        for memo in narrow_adv["mandate"]["memos"]
    )


def test_http_routes_auth_tenant_isolation_and_full_lifecycle(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    anon = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)

    # Unauthenticated requests fail closed with 403 while tenant mode is active
    for method, path, payload in [
        ("GET", f"{API}/overview", None),
        ("POST", f"{API}/mandates", {"question": "匿名尝试"}),
        ("GET", f"{API}/mandates/mnd_x", None),
        ("POST", f"{API}/mandates/mnd_x/advance", {}),
        ("POST", f"{API}/controls/kill-switch", {"scope": "global", "paused": True, "reason": "x"}),
        (
            "POST",
            f"{API}/budget/policy",
            {
                "monthly_limit_cents": 1000,
                "project_limit_cents": 500,
                "single_run_limit_cents": 200,
            },
        ),
    ]:
        resp = anon.request(method, path, json=payload)
        assert resp.status_code == 403, f"{method} {path} -> {resp.status_code}"

    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    # Alice updates budget policy via HTTP
    pol_res = alice.post(
        f"{API}/budget/policy",
        json={
            "monthly_limit_cents": 60000,
            "project_limit_cents": 12000,
            "single_run_limit_cents": 3000,
            "currency": "CNY",
            "cloud_egress_policy": "B",
        },
    )
    assert pol_res.status_code == 200, pol_res.text
    assert pol_res.json()["monthly_limit_cents"] == 60000
    assert pol_res.headers["cache-control"] == "private, no-store"

    # Reject bool for integer budget field
    bad_bool = alice.post(
        f"{API}/budget/policy",
        json={
            "monthly_limit_cents": True,
            "project_limit_cents": 1000,
            "single_run_limit_cents": 500,
        },
    )
    assert bad_bool.status_code == 422

    # Alice creates a mandate
    created = alice.post(
        f"{API}/mandates",
        json={
            "question": "研究消费电子龙头毛利率拐点并做红队证伪",
            "trigger_type": "command",
            "budget_cap_cents": 5000,
        },
    )
    assert created.status_code == 201, created.text
    mandate_id = created.json()["mandate_id"]

    # Strict tenant isolation: Bob cannot view, advance, IC-review, or decide Alice's mandate
    assert bob.get(f"{API}/overview").json()["mandates"] == []
    assert bob.get(f"{API}/mandates/{mandate_id}").status_code == 404
    assert (
        bob.post(f"{API}/mandates/{mandate_id}/advance", json={"max_steps": 6}).status_code == 404
    )
    assert (
        bob.post(
            f"{API}/mandates/{mandate_id}/decision",
            json={"decision": "approve", "rationale": "跨租户尝试"},
        ).status_code
        == 404
    )

    # Alice triggers global kill-switch -> advance halts immediately on kill_switch_active
    ks_on = alice.post(
        f"{API}/controls/kill-switch",
        json={"scope": "global", "paused": True, "reason": "盘中突发事件急停"},
    )
    assert ks_on.status_code == 200
    assert ks_on.json()["effective_paused"] is True

    blocked_adv = alice.post(f"{API}/mandates/{mandate_id}/advance", json={"max_steps": 6})
    assert blocked_adv.status_code == 200
    assert blocked_adv.json()["halted"] is True
    assert blocked_adv.json()["halt_reason"] == "kill_switch_active"

    # Alice explicitly resumes global kill-switch
    ks_off = alice.post(
        f"{API}/controls/kill-switch",
        json={"scope": "global", "paused": False, "reason": "人工复核后恢复"},
    )
    assert ks_off.status_code == 200
    assert ks_off.json()["effective_paused"] is False

    # Alice advances to final gate
    adv = alice.post(f"{API}/mandates/{mandate_id}/advance", json={"max_steps": 10})
    assert adv.status_code == 200, adv.text
    assert adv.json()["halt_reason"] == "final_promotion_gate"

    # Alice records additional manual IC review
    ic_res = alice.post(
        f"{API}/mandates/{mandate_id}/ic-review",
        json={
            "votes": [
                {
                    "role_id": "equity_analyst",
                    "reviewer_id": "human:equity_lead",
                    "vote": "approve",
                    "rationale": "毛利率改善有供应链交叉验证",
                },
                {
                    "role_id": "risk_officer",
                    "reviewer_id": "human:cro",
                    "vote": "defer",
                    "rationale": "需补充汇率波动敏感性分析",
                },
            ],
            "red_team_objection": "若终端需求低于预期，存货跌价将吞噬毛利率改善。",
        },
    )
    assert ic_res.status_code == 201, ic_res.text
    assert ic_res.json()["human_approval_required"] is True
    assert len(ic_res.json()["minority_opinions"]) >= 1

    # Overview reflects pending human decision
    ov = alice.get(f"{API}/overview").json()
    assert len(ov["team_roster"]) == 9
    assert ov["kpis"]["pending_decisions_count"] == 1

    # Alice resolves decision via HTTP
    dec = alice.post(
        f"{API}/mandates/{mandate_id}/decision",
        json={
            "decision": "approve",
            "rationale": "完成全部审议与反证核对，批准归档研究结论",
            "resume_conditions": "若后续进入模拟需另行审批",
        },
    )
    assert dec.status_code == 200, dec.text
    assert dec.json()["auto_live_trading_granted"] is False
    assert dec.json()["mandate"]["status"] == "approved"
