"""Unit & HTTP contract tests for Research Institute Studio (`rsi_institute`)."""

from __future__ import annotations

import json
import sqlite3
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any, Self

import httpx
import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.harness_registry import HarnessRegistryStore
from app.research_web.rsi_autopilot import budget_guard
from app.research_web.rsi_institute import routes, runtime_bridge, service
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


def test_v2_endpoints_auth_and_csrf_protection(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)

    unauth = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)
    for method, path, kwargs in (
        ("GET", f"{API}/agents/chief_ic/runs", {}),
        ("GET", f"{API}/tasks/task_pilot_b", {}),
        ("DELETE", f"{API}/agents/chief_ic/messages", {"headers": CSRF_HEADERS}),
        (
            "POST",
            f"{API}/messages/msg_missing/feedback",
            {"json": {"feedback": "up"}, "headers": CSRF_HEADERS},
        ),
        (
            "POST",
            f"{API}/messages/msg_missing/to-task",
            {"json": {"title": "T"}, "headers": CSRF_HEADERS},
        ),
        (
            "POST",
            f"{API}/tasks/task_pilot_b/comments",
            {"json": {"content": "hi"}, "headers": CSRF_HEADERS},
        ),
        ("POST", f"{API}/tasks/task_pilot_b/run", {"json": {}, "headers": CSRF_HEADERS}),
        ("POST", f"{API}/projects", {"json": {"name": "P"}, "headers": CSRF_HEADERS}),
        (
            "PATCH",
            f"{API}/projects/prj_dividend_pit",
            {"json": {"status": "paused"}, "headers": CSRF_HEADERS},
        ),
        ("POST", f"{API}/goals", {"json": {"title": "G"}, "headers": CSRF_HEADERS}),
        (
            "PATCH",
            f"{API}/goals/goal_pit_alpha",
            {"json": {"progress_pct": 80}, "headers": CSRF_HEADERS},
        ),
        (
            "POST",
            f"{API}/cases",
            {
                "json": {"title": "C", "event_date": "2026-01-01", "summary": "S"},
                "headers": CSRF_HEADERS,
            },
        ),
        ("POST", f"{API}/smoke", {"headers": CSRF_HEADERS}),
    ):
        resp = unauth.request(method, path, **kwargs)
        assert resp.status_code == 403, f"unauth {method} {path}: {resp.text}"

    authed = _build_client(store, monkeypatch, principal_id="alice")
    for method, path, body in (
        ("DELETE", f"{API}/agents/chief_ic/messages", None),
        ("POST", f"{API}/messages/msg_1/feedback", {"feedback": "up"}),
        ("POST", f"{API}/messages/msg_1/to-task", {"title": "T"}),
        ("POST", f"{API}/tasks/task_pilot_b/comments", {"content": "c"}),
        ("POST", f"{API}/tasks/task_pilot_b/run", {}),
        ("POST", f"{API}/projects", {"name": "P"}),
        ("PATCH", f"{API}/projects/prj_dividend_pit", {"status": "paused"}),
        ("POST", f"{API}/goals", {"title": "G"}),
        ("PATCH", f"{API}/goals/goal_pit_alpha", {"progress_pct": 85}),
        ("POST", f"{API}/cases", {"title": "C", "event_date": "2026-01-01", "summary": "S"}),
        ("POST", f"{API}/smoke", None),
    ):
        req_kwargs: dict[str, Any] = {"json": body} if body is not None else {}
        r_missing = authed.request(method, path, **req_kwargs)
        assert r_missing.status_code == 403, f"missing CSRF {method} {path}"
        assert r_missing.json()["code"] == "explicit_user_action_required"


def test_incremental_migration_from_v1_sqlite(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)
    db_file = Path(store.root) / service.DB_FILENAME
    db_file.parent.mkdir(parents=True, exist_ok=True)

    # Create a legacy v1 schema without v2 columns/tables
    conn = sqlite3.connect(str(db_file))
    conn.executescript("""
        CREATE TABLE rsi_inst_agents (
            owner TEXT NOT NULL,
            id TEXT NOT NULL,
            name TEXT NOT NULL,
            role_title TEXT NOT NULL,
            division TEXT NOT NULL,
            parent_id TEXT,
            status TEXT NOT NULL DEFAULT 'active',
            built_in INTEGER NOT NULL DEFAULT 0,
            runtime TEXT NOT NULL DEFAULT 'Custom Research Agent',
            avatar_tone TEXT NOT NULL DEFAULT 'accent',
            bio TEXT NOT NULL DEFAULT '',
            skill_ids_json TEXT NOT NULL DEFAULT '[]',
            connector_ids_json TEXT NOT NULL DEFAULT '[]',
            last_run_summary TEXT NOT NULL DEFAULT '',
            last_run_at TEXT,
            sort_order INTEGER NOT NULL DEFAULT 100,
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (owner, id)
        );
        CREATE TABLE rsi_inst_tasks (
            owner TEXT NOT NULL,
            id TEXT NOT NULL,
            code TEXT NOT NULL,
            seq_num INTEGER NOT NULL,
            title TEXT NOT NULL,
            description TEXT NOT NULL DEFAULT '',
            status TEXT NOT NULL DEFAULT 'open',
            priority TEXT NOT NULL DEFAULT 'medium',
            agent_id TEXT NOT NULL,
            symbol TEXT NOT NULL DEFAULT '',
            drill_href TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL,
            PRIMARY KEY (owner, id)
        );
        CREATE TABLE rsi_inst_messages (
            owner TEXT NOT NULL,
            id TEXT NOT NULL,
            agent_id TEXT NOT NULL,
            role TEXT NOT NULL,
            content TEXT NOT NULL,
            meta_json TEXT NOT NULL DEFAULT '{}',
            created_at TEXT NOT NULL,
            PRIMARY KEY (owner, id)
        );
        """)
    ts = "2026-12-30T10:00:00Z"
    conn.execute(
        """
        INSERT INTO rsi_inst_agents (
            owner, id, name, role_title, division, parent_id, status, built_in,
            runtime, avatar_tone, bio, skill_ids_json, connector_ids_json,
            last_run_summary, last_run_at, sort_order, created_at, updated_at
        ) VALUES (
            'alice', 'chief_ic', '投委会总编', 'Chief Coordinator', '投委会', NULL, 'active', 1,
            'Harness', 'accent', 'legacy bio', '["pit-zero-lookahead"]', '["workdisk_lake"]',
            'legacy run', ?, 0, ?, ?
        )
        """,
        (ts, ts, ts),
    )
    conn.execute(
        """
        INSERT INTO rsi_inst_tasks (
            owner, id, code, seq_num, title, description, status, priority,
            agent_id, symbol, drill_href, created_at, updated_at
        ) VALUES (
            'alice', 'task_legacy_1', 'RWB-001', 1, '历史遗留工单', '保留描述', 'open', 'high',
            'chief_ic', '510300.SH', '#/assets?symbol=510300.SH', ?, ?
        )
        """,
        (ts, ts),
    )
    conn.execute(
        """
        INSERT INTO rsi_inst_messages (
            owner, id, agent_id, role, content, meta_json, created_at
        ) VALUES ('alice', 'msg_legacy_1', 'chief_ic', 'assistant', '历史问候', '{}', ?)
        """,
        (ts,),
    )
    conn.commit()
    conn.close()

    client = _build_client(store, monkeypatch, principal_id="alice")
    ws_resp = client.get(f"{API}/workspace")
    assert ws_resp.status_code == 200, ws_resp.text
    ws = ws_resp.json()
    assert ws["live_execution_enabled"] == 0

    # Existing legacy data preserved + v2 columns & modules backfilled
    assert any(t["id"] == "task_legacy_1" and t["title"] == "历史遗留工单" for t in ws["tasks"])
    chief = next(a for a in ws["agents"] if a["id"] == "chief_ic")
    assert chief["system_prompt"] != ""
    assert chief["model_id"] == "auto"
    assert chief["budget_limit_cny"] == 100.0
    assert chief["spend_cny"] == 0.0
    assert len(ws["projects"]) == 4
    assert len(ws["goals"]) == 4
    assert len(ws["cases"]) == 4
    assert ws["smoke_status"]["status"] == "idle"

    # Legacy message readable with new feedback column
    msgs = client.get(f"{API}/agents/chief_ic/messages").json()["messages"]
    assert len(msgs) == 1
    assert msgs[0]["id"] == "msg_legacy_1"
    assert msgs[0]["feedback"] == ""


def test_agent_prompt_model_budget_config_and_runtime_bridge_llm_and_fallback(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)
    monkeypatch.delenv("RWB_LLM_BASE_URL", raising=False)
    monkeypatch.delenv("RWB_LLM_MODEL", raising=False)

    # Configure a real openai_compatible profile inside RWB's HarnessRegistryStore
    reg_store = HarnessRegistryStore(Path(store.root))
    reg = reg_store.load_registry()
    reg["custom_agents"] = [
        {
            "id": "custom-openai-rwb",
            "name": "RWB 投研云模型",
            "kind": "openai_compatible",
            "enabled": True,
            "base_url": "https://llm.example.invalid/v1",
            "model": "qwen-research-max",
            "timeout_seconds": 60,
        }
    ]
    reg_store.save_registry(reg)
    secret_sentinel = "sk-super-secret-never-log-99999"
    reg_store.save_secret("custom-openai-rwb:api_key", secret_sentinel)

    client = _build_client(store, monkeypatch, principal_id="alice")
    ws = client.get(f"{API}/workspace").json()
    assert ws["system_status"]["live_execution_enabled"] == 0
    assert ws["system_status"]["llm_runtime_mode"] == "llm"
    assert "qwen-research-max" in ws["system_status"]["llm_model_label"]
    model_ids = {m["id"]: m for m in ws["available_models"]}
    assert "auto" in model_ids and model_ids["auto"]["ready"] is True
    assert "local_deterministic" in model_ids and model_ids["local_deterministic"]["ready"] is True
    assert "custom-openai-rwb" in model_ids and model_ids["custom-openai-rwb"]["ready"] is True

    # Verify 15 preset agents have differentiated Chinese system prompts
    prompts = {a["system_prompt"] for a in ws["agents"]}
    assert len(prompts) == 15

    # Update agent system_prompt, model_id, budget_limit_cny, runtime
    custom_prompt = "你是定制量化红队专家，优先核查锁仓回撤与换手率。"
    r_patch = client.patch(
        f"{API}/agents/strategy_flow_lead",
        headers=CSRF_HEADERS,
        json={
            "system_prompt": custom_prompt,
            "model_id": "custom-openai-rwb",
            "budget_limit_cny": 250.5,
            "runtime": "RWB LLM + Pilot B",
        },
    )
    assert r_patch.status_code == 200, r_patch.text
    ag = r_patch.json()["agent"]
    assert ag["system_prompt"] == custom_prompt
    assert ag["model_id"] == "custom-openai-rwb"
    assert ag["budget_limit_cny"] == 250.5
    assert ag["runtime"] == "RWB LLM + Pilot B"

    # Mock httpx.Client to verify real LLM invocation (timeout <= 20s, prompt & skills injected)
    captured_calls: list[dict[str, Any]] = []

    class _FakeHttpClient:
        def __init__(self, *, timeout: float, trust_env: bool = False) -> None:
            self.timeout = timeout
            self.trust_env = trust_env

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, url: str, json: dict[str, Any], headers: dict[str, str]) -> Any:
            captured_calls.append(
                {
                    "url": url,
                    "timeout": self.timeout,
                    "payload": json,
                    "has_auth": headers.get("Authorization") == f"Bearer {secret_sentinel}",
                }
            )
            return SimpleNamespace(
                is_success=True,
                status_code=200,
                json=lambda: {
                    "choices": [
                        {
                            "message": {
                                "content": "【LLM实测回复】已结合 Pilot B 锁仓数据完成核查，严守只读边界。"
                            }
                        }
                    ],
                    "usage": {"total_tokens": 320},
                },
            )

    monkeypatch.setattr(runtime_bridge.httpx, "Client", _FakeHttpClient)
    r_msg = client.post(
        f"{API}/agents/strategy_flow_lead/messages",
        headers=CSRF_HEADERS,
        json={"content": "核查宽基 ETF 资金流最新状态", "symbol": "510300.SH"},
    )
    assert r_msg.status_code == 200, r_msg.text
    body = r_msg.json()
    assert body["assistant_message"]["meta"]["engine_mode"] == "llm"
    assert "qwen-research-max" in body["assistant_message"]["meta"]["model_label"]
    assert body["assistant_message"]["meta"]["duration_ms"] >= 1
    assert "【LLM实测回复】" in body["assistant_message"]["content"]
    assert body["run"]["trigger"] == "chat"
    assert body["run"]["engine_mode"] == "llm"
    assert body["run"]["tokens_est"] == 320

    assert len(captured_calls) == 1
    assert captured_calls[0]["timeout"] <= 20.0
    assert captured_calls[0]["has_auth"] is True
    sys_msg = captured_calls[0]["payload"]["messages"][0]["content"]
    assert custom_prompt in sys_msg
    assert "国家队宽基 ETF 净申赎择时框架" in sys_msg

    # Verify runs endpoint returns the recorded run
    r_runs = client.get(f"{API}/agents/strategy_flow_lead/runs")
    assert r_runs.status_code == 200
    assert len(r_runs.json()["runs"]) == 1
    assert r_runs.json()["runs"][0]["engine_mode"] == "llm"

    # Now simulate LLM failure -> must gracefully degrade without 500 or secret leakage
    class _FailingHttpClient:
        def __init__(self, *, timeout: float, trust_env: bool = False) -> None:
            pass

        def __enter__(self) -> Self:
            return self

        def __exit__(self, *args: object) -> None:
            return None

        def post(self, url: str, json: dict[str, Any], headers: dict[str, str]) -> Any:
            raise httpx.ConnectTimeout(f"timeout reaching {url} with {secret_sentinel}")

    monkeypatch.setattr(runtime_bridge.httpx, "Client", _FailingHttpClient)
    caplog.clear()
    r_fail = client.post(
        f"{API}/agents/strategy_flow_lead/messages",
        headers=CSRF_HEADERS,
        json={"content": "再次复核 510300.SH", "symbol": "510300.SH"},
    )
    assert r_fail.status_code == 200, r_fail.text
    fb_body = r_fail.json()
    assert fb_body["assistant_message"]["meta"]["engine_mode"] == "local_deterministic"
    assert "ConnectTimeout" in fb_body["assistant_message"]["meta"]["fallback_reason"]
    assert secret_sentinel not in json.dumps(fb_body, ensure_ascii=False)
    assert secret_sentinel not in caplog.text


def test_task_detail_comments_and_one_click_run_agent(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)
    monkeypatch.delenv("RWB_LLM_BASE_URL", raising=False)
    client = _build_client(store, monkeypatch, principal_id="alice")

    # Create task linked to project & goal
    r_create = client.post(
        f"{API}/tasks",
        headers=CSRF_HEADERS,
        json={
            "title": "复核中证红利拥挤度与国债利差",
            "description": "核对 H00922 锁仓期表现与利差阈值",
            "agent_id": "quant_engineer_lead",
            "priority": "high",
            "symbol": "H00922.CSI",
            "project_id": "prj_dividend_pit",
            "goal_id": "goal_pit_alpha",
        },
    )
    assert r_create.status_code == 200, r_create.text
    task = r_create.json()["task"]
    assert task["project_id"] == "prj_dividend_pit"
    assert task["goal_id"] == "goal_pit_alpha"

    # Update description & status -> creates system status-change comment
    r_upd = client.patch(
        f"{API}/tasks/{task['id']}",
        headers=CSRF_HEADERS,
        json={"status": "in_progress", "description": "补充检查 V2 过拟合淘汰原因"},
    )
    assert r_upd.status_code == 200
    assert r_upd.json()["task"]["description"] == "补充检查 V2 过拟合淘汰原因"

    # Add plain comment (trigger_run=False)
    r_cmt = client.post(
        f"{API}/tasks/{task['id']}/comments",
        headers=CSRF_HEADERS,
        json={"content": "请重点核对锁仓年回撤数据", "trigger_run": False},
    )
    assert r_cmt.status_code == 200, r_cmt.text
    assert r_cmt.json()["comment"]["author_type"] == "user"
    assert r_cmt.json()["run"] is None

    # One-click Run Agent on task
    r_run = client.post(
        f"{API}/tasks/{task['id']}/run",
        headers=CSRF_HEADERS,
        json={"instruction": "输出红队反证摘要"},
    )
    assert r_run.status_code == 200, r_run.text
    run_body = r_run.json()
    assert run_body["live_execution_enabled"] == 0
    assert run_body["task"]["status"] == "done"
    assert run_body["run"]["trigger"] == "task_run"
    assert run_body["run"]["task_id"] == task["id"]
    assert run_body["comment"]["author_type"] == "agent"
    assert run_body["comment"]["run_id"] == run_body["run"]["id"]
    assert run_body["artifact"] is not None
    assert run_body["artifact"]["kind"] == "task_report"

    # Add comment with trigger_run=True
    r_cmt_run = client.post(
        f"{API}/tasks/{task['id']}/comments",
        headers=CSRF_HEADERS,
        json={"content": "再补充一条执行复验", "trigger_run": True},
    )
    assert r_cmt_run.status_code == 200, r_cmt_run.text
    cr_body = r_cmt_run.json()
    assert cr_body["comment"]["author_type"] == "user"
    assert cr_body["run"] is not None
    assert cr_body["agent_comment"]["author_type"] == "agent"
    assert cr_body["task"]["status"] == "done"

    # GET task detail returns full comments & runs
    r_detail = client.get(f"{API}/tasks/{task['id']}")
    assert r_detail.status_code == 200, r_detail.text
    detail = r_detail.json()
    assert detail["ok"] is True
    assert detail["task"]["id"] == task["id"]
    # 1 system status change + 2 user comments + 2 agent run comments = 5
    assert len(detail["comments"]) == 5
    assert len(detail["runs"]) == 2

    # Persisted artifact appears in workspace artifacts & recent_runs updated
    ws = client.get(f"{API}/workspace").json()
    assert any(a["id"] == run_body["artifact"]["id"] for a in ws["artifacts"])
    assert len(ws["recent_runs"]) >= 2
    assert ws["system_status"]["runs_24h"] >= 2


def test_message_feedback_to_task_and_clear_thread(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)
    monkeypatch.delenv("RWB_LLM_BASE_URL", raising=False)
    client = _build_client(store, monkeypatch, principal_id="alice")

    r_post = client.post(
        f"{API}/agents/macro_lead/messages",
        headers=CSRF_HEADERS,
        json={"content": "请评估本月社融与五态市场土壤切换风险"},
    )
    assert r_post.status_code == 200
    asst_id = r_post.json()["assistant_message"]["id"]

    # Feedback up -> down -> clear
    for action, expected in (("up", "up"), ("down", "down"), ("clear", "")):
        r_fb = client.post(
            f"{API}/messages/{asst_id}/feedback",
            headers=CSRF_HEADERS,
            json={"feedback": action},
        )
        assert r_fb.status_code == 200, r_fb.text
        assert r_fb.json()["feedback"] == expected

    # Set back to 'up' and verify persisted in GET messages
    client.post(
        f"{API}/messages/{asst_id}/feedback",
        headers=CSRF_HEADERS,
        json={"feedback": "up"},
    )
    msgs = client.get(f"{API}/agents/macro_lead/messages").json()["messages"]
    target_msg = next(m for m in msgs if m["id"] == asst_id)
    assert target_msg["feedback"] == "up"

    # Convert message to task
    r_conv = client.post(
        f"{API}/messages/{asst_id}/to-task",
        headers=CSRF_HEADERS,
        json={"title": "跟进五态市场土壤风险核查", "priority": "high"},
    )
    assert r_conv.status_code == 200, r_conv.text
    conv_task = r_conv.json()["task"]
    assert conv_task["title"] == "跟进五态市场土壤风险核查"
    assert conv_task["priority"] == "high"
    assert conv_task["agent_id"] == "macro_lead"

    # Clear thread -> resets to 1 fresh opening message
    r_del = client.delete(f"{API}/agents/macro_lead/messages", headers=CSRF_HEADERS)
    assert r_del.status_code == 200, r_del.text
    del_body = r_del.json()
    assert del_body["ok"] is True
    assert del_body["agent_id"] == "macro_lead"
    assert len(del_body["messages"]) == 1
    assert del_body["messages"][0]["role"] == "assistant"


def test_projects_goals_cases_crud_smoke_and_tenant_isolation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "store")
    _mock_pilots(monkeypatch)
    monkeypatch.delenv("RWB_LLM_BASE_URL", raising=False)
    client = _build_client(store, monkeypatch, principal_id="alice")
    alice_h = {**CSRF_HEADERS, "X-Test-User": "alice"}
    bob_h = {**CSRF_HEADERS, "X-Test-User": "bob"}

    # Initial workspace has 4 preset projects, 4 hierarchical goals, 4 cases
    ws0 = client.get(f"{API}/workspace", headers={"X-Test-User": "alice"}).json()
    assert len(ws0["projects"]) == 4
    assert len(ws0["goals"]) == 4
    assert any(g["parent_id"] == "goal_pit_alpha" for g in ws0["goals"])
    assert len(ws0["cases"]) == 4
    assert ws0["smoke_status"]["status"] == "idle"
    assert ws0["system_status"]["live_execution_enabled"] == 0

    # 1. Projects CRUD
    r_prj = client.post(
        f"{API}/projects",
        headers=alice_h,
        json={
            "name": "半导体设备国产替代 PIT 景气专题",
            "description": "跟踪国产替代订单与 F5 结构",
            "lead_agent_id": "tech_analyst",
            "goal_id": "goal_f5_coverage",
            "target_date": "2027-05-31",
        },
    )
    assert r_prj.status_code == 200, r_prj.text
    prj = r_prj.json()["project"]
    assert prj["code"] == "PRJ-005"
    assert prj["lead_agent_name"] == "大科技研究员"

    r_prj_up = client.patch(
        f"{API}/projects/{prj['id']}",
        headers=alice_h,
        json={"status": "completed", "progress_pct": 100},
    )
    assert r_prj_up.status_code == 200
    assert r_prj_up.json()["project"]["status"] == "completed"
    assert r_prj_up.json()["project"]["progress_pct"] == 100

    # 2. Goals CRUD + cycle guard
    r_goal = client.post(
        f"{API}/goals",
        headers=alice_h,
        json={
            "title": "建立黄金与国债利差周度校准规范",
            "parent_id": "goal_macro_defense",
            "owner_agent_id": "ficc_gold_lead",
            "target_metric": "连续 12 周零遗漏",
            "progress_pct": 30,
        },
    )
    assert r_goal.status_code == 200, r_goal.text
    goal = r_goal.json()["goal"]
    assert goal["code"] == "OKR-005"
    assert goal["parent_id"] == "goal_macro_defense"

    r_goal_up = client.patch(
        f"{API}/goals/{goal['id']}",
        headers=alice_h,
        json={"status": "achieved", "progress_pct": 100},
    )
    assert r_goal_up.status_code == 200
    assert r_goal_up.json()["goal"]["status"] == "achieved"

    r_goal_cycle = client.patch(
        f"{API}/goals/{goal['id']}",
        headers=alice_h,
        json={"parent_id": goal["id"]},
    )
    assert r_goal_cycle.status_code == 422

    # 3. Cases create
    r_case = client.post(
        f"{API}/cases",
        headers=alice_h,
        json={
            "title": "2026-09 黄金突破实际利率背离复盘",
            "event_date": "2026-09-15",
            "symbol": "AU0",
            "market_regime": "央行购金主导",
            "verdict": "validated",
            "summary": "黄金在美债实际利率企稳期间继续创新高，央行购金权重上升。",
            "lesson": "需将央行购金与地缘风险溢价纳入黄金双因子锚。",
            "agent_id": "ficc_gold_lead",
        },
    )
    assert r_case.status_code == 200, r_case.text
    case_item = r_case.json()["case"]
    assert case_item["code"] == "CASE-005"
    assert case_item["symbol"] == "AU0"

    # 4. Integration Smoke (4 real checks, persisted to workspace & runs)
    r_smoke = client.post(f"{API}/smoke", headers=alice_h)
    assert r_smoke.status_code == 200, r_smoke.text
    smk_body = r_smoke.json()
    assert smk_body["ok"] is True
    assert smk_body["live_execution_enabled"] == 0
    smk = smk_body["smoke_status"]
    assert smk["total_count"] == 4
    assert len(smk["checks"]) == 4
    assert {c["id"] for c in smk["checks"]} == {
        "workdisk_lake",
        "pilot_engine",
        "f5_kline",
        "llm_runtime",
    }
    assert smk["status"] in ("passed", "degraded")
    assert smk_body["run"]["trigger"] == "smoke"

    # Persisted smoke status & tenant isolation
    ws_alice = client.get(f"{API}/workspace", headers={"X-Test-User": "alice"}).json()
    assert ws_alice["smoke_status"]["ran_at"] == smk["ran_at"]
    assert len(ws_alice["projects"]) == 5
    assert len(ws_alice["goals"]) == 5
    assert len(ws_alice["cases"]) == 5

    ws_bob = client.get(f"{API}/workspace", headers={"X-Test-User": "bob"}).json()
    assert ws_bob["smoke_status"]["status"] == "idle"
    assert len(ws_bob["projects"]) == 4
    assert len(ws_bob["goals"]) == 4
    assert len(ws_bob["cases"]) == 4
    assert (
        client.patch(
            f"{API}/projects/{prj['id']}",
            headers=bob_h,
            json={"status": "paused"},
        ).status_code
        == 404
    )
