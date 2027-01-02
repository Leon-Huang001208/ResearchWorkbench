"""Unit & HTTP contract tests for Virtual Research Institute Edge Agent HUD & War Room."""

from __future__ import annotations

import json
from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace
from typing import Any

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.rsi_agent_hud import routes, service
from app.research_web.rsi_autopilot import budget_guard
from app.research_web.rsi_autopilot import engine as autopilot_engine
from app.research_web.store import Store, StoreError

API = "/api/research/agent-hud"
CSRF_HEADERS = {"X-Research-User-Action": "?1"}


def _build_client(
    store: Store,
    monkeypatch,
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
        app.state.report_principal_resolver = lambda _request: payload
    else:
        app.state.report_principal_resolver = None

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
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
    vault_sharpe: float = 1.42,
    win_rate: float = 0.64,
    pit_lag_days: int = 1,
    vault_locked: bool = True,
    critiques: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    return {
        "pilot_id": pilot_id,
        "title": title,
        "best_id": best_id,
        "overall_verdict": overall_verdict,
        "verdict_headline": f"{title} 样本外验证结论：{overall_verdict}",
        "versions": [
            {
                "id": best_id,
                "label": f"{best_id.upper()} Challenger",
                "verdict": overall_verdict,
                "val": {
                    "sharpe": vault_sharpe + 0.1,
                    "win_rate": win_rate,
                    "max_drawdown_pct": -7.5,
                },
                "vault": {
                    "sharpe": vault_sharpe,
                    "win_rate": win_rate,
                    "max_drawdown_pct": -6.2,
                },
            }
        ],
        "redteam_critiques": critiques if critiques is not None else [],
        "honest_meta": {
            "data_source": "WorkDisk real parquet",
            "rows_used": 2184,
            "cost_bps": 0,
            "pit_lag_days": pit_lag_days,
            "vault_locked": vault_locked,
            "elapsed_ms": 38.4,
            "token_cost_cny": 0.0,
        },
    }


def _parse_sse(raw_text: str) -> list[tuple[str, dict[str, Any]]]:
    events: list[tuple[str, dict[str, Any]]] = []
    current_event = ""
    current_data_lines: list[str] = []
    for line in raw_text.splitlines():
        if line.startswith("event:"):
            current_event = line.split(":", 1)[1].strip()
        elif line.startswith("data:"):
            current_data_lines.append(line.split(":", 1)[1].strip())
        elif line == "" and current_event and current_data_lines:
            events.append((current_event, json.loads("\n".join(current_data_lines))))
            current_event = ""
            current_data_lines = []
    return events


def test_fail_closed_auth_and_csrf_headers(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    monkeypatch.setattr(service, "load_evolution_lab_runners", dict)

    # 1. Missing principal in tenant mode -> 403 fail-closed across all 4 endpoints
    unauth = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)
    for method, path, kwargs in (
        ("GET", f"{API}/snapshot", {}),
        ("GET", f"{API}/stream?once=1", {}),
        (
            "POST",
            f"{API}/dispatch",
            {"json": {"preset_id": "squad_gold_fed"}, "headers": CSRF_HEADERS},
        ),
        ("POST", f"{API}/emergency-stop", {"json": {"active": True}, "headers": CSRF_HEADERS}),
    ):
        resp = unauth.request(method, path, **kwargs)
        assert resp.status_code == 403, f"{method} {path}: {resp.text}"

    # 2. Non-primary tenant gateway principal -> 403
    non_primary = _build_client(
        store,
        monkeypatch,
        principal_id="bob",
        auth_source="tenant_gateway",
        is_primary=False,
        tenant_mode=True,
    )
    resp = non_primary.get(f"{API}/snapshot")
    assert resp.status_code == 403

    # 3. Valid principal but missing / invalid CSRF header on mutating routes -> 403
    authed = _build_client(store, monkeypatch, principal_id="alice")
    for path, body in (
        (f"{API}/dispatch", {"preset_id": "squad_gold_fed"}),
        (f"{API}/emergency-stop", {"active": True, "reason": "test"}),
    ):
        r_missing = authed.post(path, json=body)
        assert r_missing.status_code == 403
        assert r_missing.json()["code"] == "explicit_user_action_required"

        r_wrong = authed.post(path, json=body, headers={"X-Research-User-Action": "1"})
        assert r_wrong.status_code == 403


def test_clean_snapshot_org_structure_and_real_autopilot_budget(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")
    monkeypatch.setattr(service, "load_evolution_lab_runners", dict)

    # Configure real autopilot budget ledger and reserve 125.00 CNY out of 1000.00 CNY
    budget_guard.configure_budget_policy(
        store,
        owner="alice",
        monthly_limit_cents=100_000,
        project_limit_cents=50_000,
        single_run_limit_cents=20_000,
        currency="CNY",
    )
    budget_guard.reserve_budget(
        store,
        owner="alice",
        mandate_id="m_budget_1",
        step_key="reproduction_experiment",
        estimated_cents=12_500,
    )

    client = _build_client(store, monkeypatch, principal_id="alice")
    resp = client.get(f"{API}/snapshot")
    assert resp.status_code == 200, resp.text
    assert resp.headers.get("cache-control") == "private, no-store"

    data = resp.json()
    assert data["ok"] is True
    assert data["live_execution_enabled"] == 0
    assert data["kill_switch"]["active"] is False

    # Real autopilot budget reflected cleanly (125 / 1000 = 12.5%)
    assert data["budget"] == {"limit_cny": 1000.0, "spent_cny": 125.0, "pct": 12.5}

    # Zero fake hardcoded metrics on untouched account
    assert data["summary"] == {
        "total_runs": 0,
        "promoted": 0,
        "observe": 0,
        "rejected": 0,
        "active_specialists": 0,
    }
    assert data["active_squads"] == []
    assert data["handoffs"] == []
    assert data["gate_conveyor"] == []
    assert data["bot_logs"] == []

    # Exact 5 HUD Division Hubs matching Virtual Research Institute org
    div_ids = [d["id"] for d in data["divisions"]]
    assert div_ids == ["ic", "total", "industry", "quant", "redteam"]
    by_id = {d["id"]: d for d in data["divisions"]}
    assert len(by_id["total"]["specialists"]) == 5
    assert len(by_id["industry"]["specialists"]) == 6
    assert len(by_id["quant"]["specialists"]) >= 2
    assert len(by_id["redteam"]["specialists"]) >= 2
    assert len(by_id["ic"]["specialists"]) >= 2
    for div in data["divisions"]:
        assert div["state"] == "idle"
        assert div["progress_pct"] == 0
        assert div["active_count"] == 0


def test_pilot_dispatch_real_evolution_lab_and_graceful_fallback(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")

    pilot_a = _sample_pilot_result(
        "pilot_a_dividend",
        title="中证红利 H00922 择时自进化",
        best_id="v3",
        overall_verdict="observe",
        vault_sharpe=0.78,
        win_rate=0.58,
        critiques=[{"id": "rt1", "title": "利率上行回撤", "addressed_by": ["v3"]}],
    )
    pilot_b = _sample_pilot_result(
        "pilot_b_national_etf",
        title="国家队宽基 ETF 净申赎择时自进化",
        best_id="v3",
        overall_verdict="promoted_candidate",
        vault_sharpe=1.56,
        win_rate=0.69,
        critiques=[{"id": "rt2", "title": "震荡假信号", "addressed_by": ["v3"]}],
    )
    monkeypatch.setattr(
        service,
        "load_evolution_lab_runners",
        lambda: {
            "pilot_a_dividend": lambda: pilot_a,
            "pilot_b_national_etf": lambda: pilot_b,
        },
    )

    client = _build_client(store, monkeypatch, principal_id="alice")
    r_a = client.post(
        f"{API}/dispatch",
        json={"preset_id": "pilot_a_dividend"},
        headers=CSRF_HEADERS,
    )
    assert r_a.status_code == 200, r_a.text
    body_a = r_a.json()
    assert body_a["dispatched_id"].startswith("sq_")
    assert body_a["live_execution_enabled"] == 0

    r_b = client.post(
        f"{API}/dispatch",
        json={"preset_id": "pilot_b_national_etf"},
        headers=CSRF_HEADERS,
    )
    assert r_b.status_code == 200, r_b.text
    body_b = r_b.json()

    gates = {g["pilot_id"]: g for g in body_b["gate_conveyor"]}
    assert gates["pilot_a_dividend"]["pit_gate"] == "pass"
    assert gates["pilot_a_dividend"]["oos_gate"] == "observe"
    assert gates["pilot_a_dividend"]["redteam_gate"] == "warn"
    assert gates["pilot_a_dividend"]["oos_sharpe"] == 0.78
    assert gates["pilot_a_dividend"]["verdict"] == "observe"

    assert gates["pilot_b_national_etf"]["pit_gate"] == "pass"
    assert gates["pilot_b_national_etf"]["oos_gate"] == "pass"
    assert gates["pilot_b_national_etf"]["redteam_gate"] == "pass"
    assert gates["pilot_b_national_etf"]["oos_sharpe"] == 1.56
    assert gates["pilot_b_national_etf"]["verdict"] == "promoted_candidate"

    assert body_b["summary"]["promoted"] == 1
    assert body_b["summary"]["observe"] == 1
    assert body_b["summary"]["rejected"] == 0
    assert body_b["summary"]["total_runs"] >= 2
    assert len(body_b["handoffs"]) >= 6
    assert len(body_b["bot_logs"]) >= 2

    # Test graceful fallback when WorkDisk parquet is missing (FileNotFoundError / PilotBDataError)
    store2 = Store(tmp_path / "store2")

    def _raise_missing():
        raise FileNotFoundError("WorkDisk not mounted")

    monkeypatch.setattr(
        service,
        "load_evolution_lab_runners",
        lambda: {"pilot_a_dividend": _raise_missing},
    )
    client2 = _build_client(store2, monkeypatch, principal_id="alice")
    r_deg = client2.post(
        f"{API}/dispatch",
        json={"preset_id": "pilot_a_dividend"},
        headers=CSRF_HEADERS,
    )
    assert r_deg.status_code == 200, r_deg.text
    deg = r_deg.json()
    assert deg["gate_conveyor"] == []
    assert deg["active_squads"][0]["status"] == "data_unavailable"
    assert any(log_item["level"] == "WARN" for log_item in deg["bot_logs"])


def test_joint_squad_dispatch_and_validation(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    monkeypatch.setattr(service, "load_evolution_lab_runners", dict)
    client = _build_client(store, monkeypatch, principal_id="alice")

    # Custom without prompt -> 422
    r_bad = client.post(
        f"{API}/dispatch",
        json={"preset_id": "custom"},
        headers=CSRF_HEADERS,
    )
    assert r_bad.status_code == 422

    # Bool budget_cap_cny -> 422
    r_bool = client.post(
        f"{API}/dispatch",
        json={"preset_id": "squad_gold_fed", "budget_cap_cny": True},
        headers=CSRF_HEADERS,
    )
    assert r_bool.status_code == 422

    # Preset squad dispatch
    r_ok = client.post(
        f"{API}/dispatch",
        json={
            "preset_id": "squad_gold_fed",
            "prompt": "跟踪美联储议息与 COMEX 黄金净多仓",
            "budget_cap_cny": 25.0,
        },
        headers=CSRF_HEADERS,
    )
    assert r_ok.status_code == 200, r_ok.text
    data = r_ok.json()
    assert data["dispatched_id"].startswith("sq_")
    assert data["live_execution_enabled"] == 0
    assert data["summary"]["total_runs"] == 1
    assert data["summary"]["active_specialists"] >= 5

    by_id = {d["id"]: d for d in data["divisions"]}
    assert by_id["total"]["state"] == "running"
    assert by_id["industry"]["state"] == "running"
    assert by_id["quant"]["state"] == "running"
    assert by_id["redteam"]["state"] == "running"
    assert by_id["ic"]["state"] == "waiting_approval"

    assert len(data["active_squads"]) == 1
    assert len(data["handoffs"]) == 4
    assert data["handoffs"][0]["to_division"] in {"ic", "redteam", "quant", "industry"}

    # Custom routed dispatch
    r_custom = client.post(
        f"{API}/dispatch",
        json={"preset_id": "custom", "prompt": "分析半导体算力与AI芯片资本开支周期"},
        headers=CSRF_HEADERS,
    )
    assert r_custom.status_code == 200, r_custom.text
    custom_data = r_custom.json()
    assert custom_data["summary"]["total_runs"] == 2
    assert "ind_tech" in custom_data["active_squads"][0]["members"]


def test_emergency_stop_kill_switch_blocks_dispatch_and_syncs_autopilot(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")
    monkeypatch.setattr(service, "load_evolution_lab_runners", dict)
    client = _build_client(store, monkeypatch, principal_id="alice")

    # Start a squad first
    r_start = client.post(
        f"{API}/dispatch",
        json={"preset_id": "squad_consume_pharma"},
        headers=CSRF_HEADERS,
    )
    assert r_start.status_code == 200
    assert r_start.json()["summary"]["active_specialists"] > 0

    # Trigger emergency stop
    r_stop = client.post(
        f"{API}/emergency-stop",
        json={"active": True, "reason": "极端波动人工急停"},
        headers=CSRF_HEADERS,
    )
    assert r_stop.status_code == 200, r_stop.text
    assert r_stop.headers.get("cache-control") == "private, no-store"
    stop_payload = r_stop.json()
    assert stop_payload["ok"] is True
    assert stop_payload["live_execution_enabled"] == 0
    assert stop_payload["kill_switch"]["active"] is True
    assert stop_payload["kill_switch"]["reason"] == "极端波动人工急停"

    # Synced into rsi_autopilot kill-switch store
    ap_ks = budget_guard.get_kill_switch_status(store, owner="alice")
    assert ap_ks["effective_paused"] is True

    # Dispatch while stopped -> 409 Conflict
    r_blocked = client.post(
        f"{API}/dispatch",
        json={"preset_id": "squad_etf_dividend"},
        headers=CSRF_HEADERS,
    )
    assert r_blocked.status_code == 409
    assert r_blocked.json()["code"] == "agent_hud_kill_switch_active"

    # Snapshot reflects halted running specialists and paused squad
    snap_paused = client.get(f"{API}/snapshot").json()
    assert snap_paused["kill_switch"]["active"] is True
    assert all(d["state"] != "running" for d in snap_paused["divisions"])
    assert snap_paused["active_squads"][0]["status"] == "paused"
    assert any("全局急停" in entry["message"] for entry in snap_paused["bot_logs"])

    # Resume cleanly
    r_resume = client.post(
        f"{API}/emergency-stop",
        json={"active": False, "reason": "复核完毕恢复运行"},
        headers=CSRF_HEADERS,
    )
    assert r_resume.status_code == 200
    assert r_resume.json()["kill_switch"]["active"] is False
    assert budget_guard.get_kill_switch_status(store, owner="alice")["effective_paused"] is False

    # Dispatch succeeds again after resume
    r_after = client.post(
        f"{API}/dispatch",
        json={"preset_id": "squad_etf_dividend"},
        headers=CSRF_HEADERS,
    )
    assert r_after.status_code == 200


def test_sse_stream_once_and_tenant_isolation(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "store")
    monkeypatch.setattr(service, "load_evolution_lab_runners", dict)

    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    # Alice dispatches a squad and activates kill-switch
    assert (
        alice.post(
            f"{API}/dispatch",
            json={"preset_id": "squad_gold_fed"},
            headers=CSRF_HEADERS,
        ).status_code
        == 200
    )
    assert (
        alice.post(
            f"{API}/emergency-stop",
            json={"active": True, "reason": "alice only"},
            headers=CSRF_HEADERS,
        ).status_code
        == 200
    )

    # Bob is completely isolated in the shared store
    bob_snap = bob.get(f"{API}/snapshot").json()
    assert bob_snap["kill_switch"]["active"] is False
    assert bob_snap["summary"]["total_runs"] == 0
    assert bob_snap["active_squads"] == []
    assert bob_snap["handoffs"] == []
    assert bob_snap["bot_logs"] == []

    # Alice SSE `?once=1` finishes immediately and emits the 3 required events
    stream_resp = alice.get(f"{API}/stream?once=1")
    assert stream_resp.status_code == 200
    assert stream_resp.headers.get("content-type", "").startswith("text/event-stream")
    assert stream_resp.headers.get("cache-control") == "private, no-store"

    parsed = _parse_sse(stream_resp.text)
    event_names = [name for name, _ in parsed]
    assert event_names == ["agent.state", "agent.handoff", "pipeline.gate"]
    state_evt = dict(parsed)["agent.state"]
    handoff_evt = dict(parsed)["agent.handoff"]
    gate_evt = dict(parsed)["pipeline.gate"]
    assert state_evt["live_execution_enabled"] == 0
    assert state_evt["kill_switch"]["active"] is True
    assert len(handoff_evt["handoffs"]) == 4
    assert gate_evt["gate_conveyor"] == []


def test_real_autopilot_pending_mandate_reflected_in_ic_division(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")
    monkeypatch.setattr(service, "load_evolution_lab_runners", dict)

    # Create a real autopilot mandate and advance until it hits human decision gate
    mandate = autopilot_engine.create_mandate(
        store,
        owner="alice",
        question="验证红利低波 ETF 与长债利率背离策略",
        trigger_type="command",
    )
    autopilot_engine.advance_mandate(
        store,
        owner="alice",
        mandate_id=mandate["mandate_id"],
        max_steps=8,
    )

    client = _build_client(store, monkeypatch, principal_id="alice")
    snap = client.get(f"{API}/snapshot").json()
    assert snap["summary"]["total_runs"] >= 1
    by_id = {d["id"]: d for d in snap["divisions"]}
    assert by_id["ic"]["state"] == "waiting_approval"
    assert any(sq["squad_id"] == mandate["mandate_id"] for sq in snap["active_squads"])


def test_rejected_overfit_pilot_and_autopilot_kill_switch_propagation(
    tmp_path: Path, monkeypatch
) -> None:
    store = Store(tmp_path / "store")
    rejected_pilot = _sample_pilot_result(
        "pilot_a_dividend",
        title="中证红利过拟合测试",
        best_id="v2",
        overall_verdict="rejected_overfit",
        vault_sharpe=-0.24,
        win_rate=0.41,
        pit_lag_days=0,
        vault_locked=False,
    )
    monkeypatch.setattr(
        service,
        "load_evolution_lab_runners",
        lambda: {"pilot_a_dividend": lambda: rejected_pilot},
    )

    client = _build_client(store, monkeypatch, principal_id="alice")
    r_disp = client.post(
        f"{API}/dispatch",
        json={"preset_id": "pilot_a_dividend"},
        headers=CSRF_HEADERS,
    )
    assert r_disp.status_code == 200
    assert r_disp.headers.get("cache-control") == "private, no-store"
    body = r_disp.json()
    assert body["summary"]["rejected"] == 1
    gate = body["gate_conveyor"][0]
    assert gate["pit_gate"] == "fail"
    assert gate["oos_gate"] == "fail"
    assert gate["redteam_gate"] == "veto"
    assert gate["oos_sharpe"] == -0.24

    # External autopilot kill-switch also blocks HUD dispatch (409)
    budget_guard.set_kill_switch(
        store,
        owner="alice",
        scope="global",
        paused=True,
        reason="autopilot_budget_guard_pause",
        actor="alice",
    )
    snap = client.get(f"{API}/snapshot").json()
    assert snap["kill_switch"]["active"] is True
    assert snap["kill_switch"]["reason"] == "autopilot_budget_guard_pause"
    blocked = client.post(
        f"{API}/dispatch",
        json={"preset_id": "squad_gold_fed"},
        headers=CSRF_HEADERS,
    )
    assert blocked.status_code == 409
