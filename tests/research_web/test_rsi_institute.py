"""Unit & HTTP contract tests for Research Institute Studio (`rsi_institute`)."""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_autopilot import budget_guard
from app.research_web.rsi_institute import routes, service
from app.research_web.store import Store, StoreError

API = "/api/research/institute"
CSRF_HEADERS = {"X-Research-User-Action": "?1"}


@pytest.fixture(autouse=True)
def _reset_pilot_cache() -> None:
    service.clear_pilot_cache()


def _build_client(
    store: Store,
    monkeypatch: pytest.MonkeyPatch,
    *,
    principal_id: str | None = "alice",
    auth_source: str = "test_resolver",
    is_primary: bool | None = True,
    tenant_mode: bool = False,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    app = FastAPI()
    app.include_router(routes.router)
    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        daily_host=None,
        report_workflows=SimpleNamespace(catalog=catalog),
    )
    if principal_id is not None:
        payload: dict[str, Any] = {
            "principal_id": principal_id,
            "auth_source": auth_source,
        }
        if is_primary is not None:
            payload["is_primary"] = is_primary
        app.state.report_principal_resolver = lambda request: {
            **payload,
            "principal_id": request.headers.get("X-Test-User") or principal_id,
        }
    else:
        app.state.report_principal_resolver = None

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request: Any, exc: StoreError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    return TestClient(app)


def _sample_pilot_result(
    pilot_id: str,
    *,
    title: str,
    best_id: str = "v3",
    overall_verdict: str = "promoted_candidate",
    vault_ann_pct: float = 1.37,
    v1_ann_pct: float = -0.60,
    bh_ann_pct: float = 2.95,
    vault_dd_pct: float = -16.08,
    bh_dd_pct: float = -21.93,
    vault_sharpe: float = 0.177,
    rows_used: int = 2184,
) -> dict[str, Any]:
    return {
        "pilot_id": pilot_id,
        "title": title,
        "best_id": best_id,
        "overall_verdict": overall_verdict,
        "verdict_headline": f"{title} 实证结论：{overall_verdict}（金库年化 {vault_ann_pct:+.2f}%）",
        "versions": [
            {
                "id": "bh",
                "label": "BH",
                "vault": {
                    "ann_return_pct": bh_ann_pct,
                    "max_drawdown_pct": bh_dd_pct,
                    "sharpe": 0.26,
                    "win_rate_pct": 52.37,
                },
            },
            {
                "id": "v1",
                "label": "V1",
                "vault": {
                    "ann_return_pct": v1_ann_pct,
                    "max_drawdown_pct": -16.31,
                    "sharpe": -0.003,
                    "win_rate_pct": 51.83,
                },
            },
            {
                "id": best_id,
                "label": best_id.upper(),
                "vault": {
                    "ann_return_pct": vault_ann_pct,
                    "max_drawdown_pct": vault_dd_pct,
                    "sharpe": vault_sharpe,
                    "win_rate_pct": 54.08,
                },
            },
        ],
        "redteam_critiques": [
            {"id": "rt1", "title": "回撤波段反证", "addressed_by": [best_id]},
        ],
        "honest_meta": {
            "data_source": "WorkDisk Real PIT",
            "date_range": "2018-01-02 .. 2026-12-31",
            "rows_used": rows_used,
            "pit_lag_days": 1,
            "vault_locked": True,
            "token_cost_cny": 0.0,
        },
    }


def _mock_pilots(monkeypatch: pytest.MonkeyPatch) -> None:
    pilot_a = _sample_pilot_result(
        "pilot_a_dividend",
        title="试点 A · 中证红利 H00922 零成本自进化实证",
        overall_verdict="observe",
        vault_ann_pct=-2.02,
        v1_ann_pct=-2.39,
        bh_ann_pct=4.89,
        vault_dd_pct=-14.92,
        bh_dd_pct=-14.44,
        vault_sharpe=-0.123,
        rows_used=3154,
    )
    pilot_b = _sample_pilot_result(
        "pilot_b_national_etf",
        title="试点 B · 国家队宽基 ETF 净申赎择时自进化实证",
        overall_verdict="promoted_candidate",
        vault_ann_pct=1.37,
        v1_ann_pct=-0.60,
        bh_ann_pct=2.95,
        vault_dd_pct=-16.08,
        bh_dd_pct=-21.93,
        vault_sharpe=0.177,
        rows_used=2184,
    )
    monkeypatch.setattr(
        service,
        "load_evolution_lab_runners",
        lambda: {
            "pilot_a_dividend": lambda: pilot_a,
            "pilot_b_national_etf": lambda: pilot_b,
        },
    )


def test_fail_closed_auth_and_csrf_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)

    # 1. Missing principal in tenant mode -> 403 across read & write endpoints
    unauth = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)
    for method, path, kwargs in (
        ("GET", f"{API}/workspace", {}),
        ("GET", f"{API}/agents/chief_ic/messages", {}),
        (
            "POST",
            f"{API}/agents",
            {
                "json": {"name": "新研究员", "role_title": "专题研究", "division": "总量研究"},
                "headers": CSRF_HEADERS,
            },
        ),
        (
            "PATCH",
            f"{API}/agents/chief_ic",
            {"json": {"status": "paused"}, "headers": CSRF_HEADERS},
        ),
        (
            "POST",
            f"{API}/agents/chief_ic/messages",
            {"json": {"content": "测试"}, "headers": CSRF_HEADERS},
        ),
        (
            "POST",
            f"{API}/tasks",
            {"json": {"title": "测试任务", "agent_id": "chief_ic"}, "headers": CSRF_HEADERS},
        ),
        (
            "PATCH",
            f"{API}/tasks/task_pilot_b",
            {"json": {"status": "done"}, "headers": CSRF_HEADERS},
        ),
        (
            "POST",
            f"{API}/skills",
            {
                "json": {
                    "name": "新技能",
                    "scope": "shared",
                    "category": "PIT",
                    "description": "说明",
                },
                "headers": CSRF_HEADERS,
            },
        ),
        (
            "POST",
            f"{API}/decisions/dec_pilot_b_v3/resolve",
            {"json": {"decision": "approve"}, "headers": CSRF_HEADERS},
        ),
        (
            "PATCH",
            f"{API}/routines/rt_pit_pilot_refresh",
            {"json": {"enabled": False}, "headers": CSRF_HEADERS},
        ),
    ):
        resp = unauth.request(method, path, **kwargs)
        assert resp.status_code == 403, f"{method} {path}: {resp.text}"

    # 2. Non-primary tenant gateway -> 403
    non_primary = _build_client(
        store,
        monkeypatch,
        principal_id="bob",
        auth_source="tenant_gateway",
        is_primary=False,
        tenant_mode=True,
    )
    assert non_primary.get(f"{API}/workspace").status_code == 403

    # 3. Valid principal without or with wrong CSRF header on mutating routes -> 403
    authed = _build_client(store, monkeypatch, principal_id="alice")
    for method, path, body in (
        ("POST", f"{API}/agents", {"name": "A", "role_title": "R", "division": "总量研究"}),
        ("PATCH", f"{API}/agents/chief_ic", {"status": "paused"}),
        ("POST", f"{API}/agents/chief_ic/messages", {"content": "hello"}),
        ("POST", f"{API}/tasks", {"title": "T", "agent_id": "chief_ic"}),
        ("PATCH", f"{API}/tasks/task_pilot_b", {"status": "done"}),
        (
            "POST",
            f"{API}/skills",
            {"name": "S", "scope": "shared", "category": "C", "description": "D"},
        ),
        ("POST", f"{API}/decisions/dec_pilot_b_v3/resolve", {"decision": "approve"}),
        ("PATCH", f"{API}/routines/rt_pit_pilot_refresh", {"enabled": False}),
    ):
        r_missing = authed.request(method, path, json=body)
        assert r_missing.status_code == 403, f"missing CSRF {method} {path}"
        assert r_missing.json()["code"] == "explicit_user_action_required"

        r_wrong = authed.request(method, path, json=body, headers={"X-Research-User-Action": "1"})
        assert r_wrong.status_code == 403, f"wrong CSRF {method} {path}"


def test_workspace_seeds_15_agent_3_tier_org_and_real_data(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)
    monkeypatch.delenv("RWB_PAPERCLIP_URL", raising=False)
    monkeypatch.delenv("PAPERCLIP_API_URL", raising=False)

    # Real autopilot budget check
    budget_guard.configure_budget_policy(
        store,
        owner="alice",
        monthly_limit_cents=80_000,
        project_limit_cents=40_000,
        single_run_limit_cents=10_000,
        currency="CNY",
    )
    budget_guard.reserve_budget(
        store,
        owner="alice",
        mandate_id="m_inst_1",
        step_key="reproduction",
        estimated_cents=4_500,
    )

    client = _build_client(store, monkeypatch, principal_id="alice")
    resp = client.get(f"{API}/workspace")
    assert resp.status_code == 200, resp.text
    assert resp.headers.get("cache-control") == "private, no-store"

    data = resp.json()
    assert data["ok"] is True
    assert data["live_execution_enabled"] == 0
    assert data["workspace_name"] == "投研研究所"

    # 15 preset agents forming a 3-level hierarchy
    agents = data["agents"]
    assert len(agents) == 15
    by_id = {a["id"]: a for a in agents}
    assert by_id["chief_ic"]["parent_id"] is None
    assert by_id["chief_ic"]["built_in"] is True
    l1_ids = {
        "macro_lead",
        "geopolicy_lead",
        "strategy_flow_lead",
        "ficc_gold_lead",
        "quant_engineer_lead",
        "industry_director",
        "red_team_lead",
        "skill_architect",
    }
    l2_ids = {
        "tech_analyst",
        "mfg_energy_analyst",
        "consumer_analyst",
        "pharma_analyst",
        "resource_infra_analyst",
        "fin_re_analyst",
    }
    assert {a["id"] for a in agents if a["parent_id"] == "chief_ic"} == l1_ids
    assert {a["id"] for a in agents if a["parent_id"] == "industry_director"} == l2_ids

    # Dashboard KPIs and 14-day series
    kpis = data["dashboard"]["kpis"]
    assert kpis["agents_enabled"] == 15
    assert kpis["agents_running"] == 2
    assert kpis["agents_paused"] == 0
    assert kpis["agents_error"] == 0
    assert kpis["tasks_in_progress"] == 2
    assert kpis["tasks_open"] == 4
    assert kpis["pending_approvals"] == 2
    assert kpis["month_spend_cny"] == 45.0
    assert kpis["budget_cap_cny"] == 800.0
    assert len(data["dashboard"]["run_activity_14d"]) == 14
    assert len(data["dashboard"]["success_rate_14d"]["series"]) == 14
    assert data["dashboard"]["tasks_by_status"]["done"] == 2

    # Real Pilot A/B evidence inside decisions & artifacts
    dec_by_id = {d["id"]: d for d in data["decisions"]}
    assert dec_by_id["dec_pilot_b_v3"]["evidence_metrics"]["锁仓年化"] == "+1.37%"
    assert dec_by_id["dec_pilot_b_v3"]["evidence_metrics"]["较 BH 回撤改善"] == "+5.85pp"
    assert dec_by_id["dec_pilot_a_observe"]["evidence_metrics"]["V3 锁仓年化"] == "-2.02%"

    # Paperclip connector honestly reports 待配置 when unset (zero active probing)
    conn_by_id = {c["id"]: c for c in data["connectors"]}
    assert conn_by_id["paperclip_bridge"]["status"] == "unconfigured"
    assert conn_by_id["paperclip_bridge"]["endpoint_label"] == "待配置"

    # Idempotent reload does not duplicate agents/tasks/decisions
    resp2 = client.get(f"{API}/workspace")
    assert resp2.status_code == 200
    assert len(resp2.json()["agents"]) == 15
    assert len(resp2.json()["tasks"]) == len(data["tasks"])


def test_agent_create_update_and_cycle_guard(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)
    client = _build_client(store, monkeypatch, principal_id="alice")

    # Create custom agent under industry_director
    r_create = client.post(
        f"{API}/agents",
        headers=CSRF_HEADERS,
        json={
            "name": "出海产业链研究员",
            "role_title": "中资制造业出海专题研究员",
            "division": "产业研究",
            "parent_id": "industry_director",
            "bio": "跟踪电网、工程机械与光储出海订单周期。",
            "skill_ids": ["pit-zero-lookahead", "f5-deterministic-kline"],
            "connector_ids": ["workdisk_lake", "f5_kline_annotator"],
        },
    )
    assert r_create.status_code == 200, r_create.text
    created = r_create.json()
    assert created["ok"] is True
    assert created["live_execution_enabled"] == 0
    ag = created["agent"]
    assert ag["built_in"] is False
    assert ag["parent_id"] == "industry_director"
    assert ag["status"] == "active"

    # Update status to paused & bind extra skill
    r_patch = client.patch(
        f"{API}/agents/{ag['id']}",
        headers=CSRF_HEADERS,
        json={
            "status": "paused",
            "skill_ids": ["pit-zero-lookahead", "industry-prosperity-pit"],
        },
    )
    assert r_patch.status_code == 200, r_patch.text
    updated = r_patch.json()["agent"]
    assert updated["status"] == "paused"
    assert updated["skill_ids"] == ["pit-zero-lookahead", "industry-prosperity-pit"]

    # Reject self-parent cycle -> 422
    r_cycle = client.patch(
        f"{API}/agents/{ag['id']}",
        headers=CSRF_HEADERS,
        json={"parent_id": ag["id"]},
    )
    assert r_cycle.status_code == 422
    assert r_cycle.json()["code"] == "institute_parent_cycle"

    # Verify KPI reflects 16 agents (15 enabled + 1 paused) & audit logs recorded
    ws = client.get(f"{API}/workspace").json()
    assert len(ws["agents"]) == 16
    assert ws["dashboard"]["kpis"]["agents_enabled"] == 15
    assert ws["dashboard"]["kpis"]["agents_paused"] == 1
    actions = [a["action"] for a in ws["audit_logs"]]
    assert "agent_created" in actions
    assert "agent_updated" in actions


def test_1v1_messages_with_f5_grounding_and_task_creation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)
    monkeypatch.setattr(
        service,
        "load_f5_kline_analyzer",
        lambda: (
            lambda symbol, lookback=120: {
                "symbol": symbol,
                "summary": {
                    "as_of": "2026-12-31",
                    "latest_close": 4.12,
                    "trend_regime": "震荡偏强",
                    "timing_score": 68.5,
                },
            }
        ),
    )

    client = _build_client(store, monkeypatch, principal_id="alice")

    # 1. First GET seeds 1 opening readiness message
    r_init = client.get(f"{API}/agents/strategy_flow_lead/messages")
    assert r_init.status_code == 200, r_init.text
    assert r_init.headers.get("cache-control") == "private, no-store"
    init_msgs = r_init.json()["messages"]
    assert len(init_msgs) == 1
    assert init_msgs[0]["role"] == "assistant"
    assert "+1.37%" in init_msgs[0]["content"]

    # 2. POST user message with create_task=True and symbol
    r_post = client.post(
        f"{API}/agents/strategy_flow_lead/messages",
        headers=CSRF_HEADERS,
        json={
            "content": "请复核 510300.SH 最新国家队 ETF 净申赎与 F5 结构信号",
            "create_task": True,
            "symbol": "510300.SH",
        },
    )
    assert r_post.status_code == 200, r_post.text
    body = r_post.json()
    assert body["ok"] is True
    assert body["live_execution_enabled"] == 0
    assert body["user_message"]["role"] == "user"
    assert body["assistant_message"]["role"] == "assistant"
    assert "4.12" in body["assistant_message"]["content"]
    assert "+1.37%" in body["assistant_message"]["content"]
    assert body["assistant_message"]["meta"]["drill_href"] == "#/assets?symbol=510300.SH"
    assert body["created_task"] is not None
    assert body["created_task"]["code"] == "RWB-009"
    assert body["created_task"]["agent_id"] == "strategy_flow_lead"
    assert body["created_task"]["symbol"] == "510300.SH"

    # 3. Persisted history now has 3 messages
    r_after = client.get(f"{API}/agents/strategy_flow_lead/messages")
    assert len(r_after.json()["messages"]) == 3


def test_tasks_skills_versioning_decisions_routines_and_tenant_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)
    client = _build_client(store, monkeypatch, principal_id="alice")
    alice_h = {**CSRF_HEADERS, "X-Test-User": "alice"}
    bob_h = {**CSRF_HEADERS, "X-Test-User": "bob"}

    # 1. Create & update task
    r_tsk = client.post(
        f"{API}/tasks",
        headers=alice_h,
        json={
            "title": "核查煤炭红利板块股息率稳定性",
            "description": "使用 PIT 财报复核分红率",
            "agent_id": "resource_infra_analyst",
            "priority": "high",
            "symbol": "601088.SH",
        },
    )
    assert r_tsk.status_code == 200, r_tsk.text
    tsk = r_tsk.json()["task"]
    assert tsk["code"] == "RWB-009"
    assert tsk["status"] == "open"

    r_tsk_up = client.patch(
        f"{API}/tasks/{tsk['id']}",
        headers=alice_h,
        json={"status": "done", "priority": "medium"},
    )
    assert r_tsk_up.status_code == 200
    assert r_tsk_up.json()["task"]["status"] == "done"

    # 2. Create new skill (v1.0) -> upgrade same skill id -> v1.1 with changelog & agent binding
    r_sk1 = client.post(
        f"{API}/skills",
        headers=alice_h,
        json={
            "id": "custom-gold-carry",
            "name": "黄金实际利率与央行购金因子",
            "scope": "agent_specific",
            "category": "贵金属",
            "description": "结合 10Y TIPS 实际利率与央行储备变化跟踪黄金中枢。",
            "owner_agent_ids": ["ficc_gold_lead"],
            "change_summary": "首版沉淀",
        },
    )
    assert r_sk1.status_code == 200, r_sk1.text
    sk1 = r_sk1.json()["skill"]
    assert sk1["id"] == "custom-gold-carry"
    assert sk1["version"] == "v1.0"
    assert len(sk1["changelog"]) == 1

    r_sk2 = client.post(
        f"{API}/skills",
        headers=alice_h,
        json={
            "id": "custom-gold-carry",
            "name": "黄金实际利率与央行购金因子",
            "scope": "agent_specific",
            "category": "贵金属",
            "description": "新增上金所 AU0 溢价与 ETF 持仓过滤条件。",
            "owner_agent_ids": ["ficc_gold_lead", "resource_infra_analyst"],
            "change_summary": "补充 AU0 溢价过滤",
        },
    )
    assert r_sk2.status_code == 200, r_sk2.text
    sk2 = r_sk2.json()["skill"]
    assert sk2["version"] == "v1.1"
    assert len(sk2["changelog"]) == 2
    assert sk2["changelog"][-1]["summary"] == "补充 AU0 溢价过滤"

    # Verify agent skill_ids synced automatically
    ws_alice = client.get(f"{API}/workspace", headers={"X-Test-User": "alice"}).json()
    ag_map = {a["id"]: a for a in ws_alice["agents"]}
    assert "custom-gold-carry" in ag_map["ficc_gold_lead"]["skill_ids"]
    assert "custom-gold-carry" in ag_map["resource_infra_analyst"]["skill_ids"]

    # 3. Resolve decisions (approve + revise) -> pending_approvals decrements & audit logged
    r_dec = client.post(
        f"{API}/decisions/dec_pilot_b_v3/resolve",
        headers=alice_h,
        json={"decision": "approve", "note": "批准进入候选观察，严禁接实盘"},
    )
    assert r_dec.status_code == 200, r_dec.text
    dec = r_dec.json()["decision"]
    assert dec["status"] == "approved"
    assert dec["resolution_note"] == "批准进入候选观察，严禁接实盘"
    assert dec["resolved_at"] is not None

    r_dec_rev = client.post(
        f"{API}/decisions/dec_pilot_a_observe/resolve",
        headers=alice_h,
        json={"decision": "revise", "note": "补充 2025 红利股息率分位对照"},
    )
    assert r_dec_rev.status_code == 200, r_dec_rev.text
    assert r_dec_rev.json()["decision"]["status"] == "revised"

    # 4. Toggle routine
    r_rt = client.patch(
        f"{API}/routines/rt_skill_distill",
        headers=alice_h,
        json={"enabled": True},
    )
    assert r_rt.status_code == 200, r_rt.text
    assert r_rt.json()["routine"]["enabled"] is True

    # 5. Re-read Alice workspace & verify audit trail and KPIs
    ws_alice_after = client.get(f"{API}/workspace", headers={"X-Test-User": "alice"}).json()
    assert ws_alice_after["dashboard"]["kpis"]["pending_approvals"] == 0
    audit_actions = [a["action"] for a in ws_alice_after["audit_logs"]]
    for expected_action in (
        "task_created",
        "task_updated",
        "skill_created",
        "skill_upgraded",
        "decision_resolved",
        "routine_toggled",
    ):
        assert expected_action in audit_actions

    # 6. Tenant isolation: Bob does NOT see Alice's custom skill, resolved decision, or task
    ws_bob = client.get(f"{API}/workspace", headers={"X-Test-User": "bob"}).json()
    assert ws_bob["dashboard"]["kpis"]["pending_approvals"] == 2
    assert all(s["id"] != "custom-gold-carry" for s in ws_bob["skills"])
    assert all(t["code"] != "RWB-009" for t in ws_bob["tasks"])
    bob_dec = {d["id"]: d for d in ws_bob["decisions"]}
    assert bob_dec["dec_pilot_b_v3"]["status"] == "pending"

    # Bob cannot resolve a non-existent task owned by Alice
    r_bob_404 = client.patch(
        f"{API}/tasks/{tsk['id']}",
        headers=bob_h,
        json={"status": "done"},
    )
    assert r_bob_404.status_code == 404


def test_graceful_degradation_without_workdisk_and_local_paperclip_config(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    monkeypatch.setattr(service, "load_evolution_lab_runners", dict)
    monkeypatch.setattr(service, "WORKDISK_BRONZE_DIR", tmp_path / "nonexistent_bronze")
    monkeypatch.setenv("RWB_PAPERCLIP_URL", "https://paperclip.local.invalid:8443")

    client = _build_client(store, monkeypatch, principal_id="alice")
    resp = client.get(f"{API}/workspace")
    assert resp.status_code == 200, resp.text
    data = resp.json()

    assert data["live_execution_enabled"] == 0
    conn_by_id = {c["id"]: c for c in data["connectors"]}
    assert conn_by_id["workdisk_lake"]["status"] == "unconfigured"
    assert conn_by_id["etf_shares_pit"]["status"] == "unconfigured"
    assert conn_by_id["evolution_lab"]["status"] == "degraded"
    # Pure local config string read; zero active network probing
    assert conn_by_id["paperclip_bridge"]["status"] == "configured"
    assert (
        conn_by_id["paperclip_bridge"]["endpoint_label"] == "https://paperclip.local.invalid:8443"
    )

    # Zero fabricated returns when Pilot A/B unavailable
    dec_by_id = {d["id"]: d for d in data["decisions"]}
    assert dec_by_id["dec_pilot_b_v3"]["evidence_metrics"]["数据状态"] == "WorkDisk 未挂载"


def test_real_workdisk_pilot_grounding_when_mounted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    if not service.WORKDISK_BRONZE_DIR.exists():
        pytest.skip("WorkDisk bronze lake not mounted in this environment")
    store = Store(tmp_path / "store")
    client = _build_client(store, monkeypatch, principal_id="alice")

    resp = client.get(f"{API}/workspace")
    assert resp.status_code == 200, resp.text
    data = resp.json()
    assert data["live_execution_enabled"] == 0
    assert len(data["agents"]) == 15

    conn_by_id = {c["id"]: c for c in data["connectors"]}
    assert conn_by_id["workdisk_lake"]["status"] == "connected"
    assert conn_by_id["evolution_lab"]["status"] == "connected"

    art_ids = {a["id"] for a in data["artifacts"]}
    assert "art_pilot_b_v3" in art_ids
    assert "art_pilot_a_v3" in art_ids
