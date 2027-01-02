"""Unit & HTTP integration tests for Vibe Investing Persistent Workspace (Track V1)."""

from __future__ import annotations

import os
import re
import sqlite3
from pathlib import Path
from types import SimpleNamespace

import pytest
from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.store import Store, StoreError
from app.research_web.vibe_workspace import (
    html_dashboard,
    routes,
    skill_router,
)
from app.research_web.vibe_workspace import store as ws_store

API = "/api/research/vibe-workspace"


def _build_client(
    store: Store,
    monkeypatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
    auth_source: str | None = None,
    is_primary: bool | None = None,
) -> TestClient:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    app = FastAPI()
    app.include_router(routes.router)
    app.state.research = SimpleNamespace(store=store)

    if principal_id is None:
        app.state.report_principal_resolver = None
    else:
        payload: dict[str, object] = {"principal_id": principal_id}
        if auth_source is not None:
            payload["auth_source"] = auth_source
        if is_primary is not None:
            payload["is_primary"] = is_primary
        app.state.report_principal_resolver = lambda _request: payload

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
            headers={"Cache-Control": "private, no-store"},
        )

    return TestClient(app)


def test_workspace_persistence_wal_and_thesis_lifecycle(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    created = ws_store.create_workspace(
        store,
        owner="alice",
        title="贵州茅台现金流研究",
        kind="company",
        symbol="600519.sh",
        thesis_statement="高端白酒现金流稳定，分红率提升提供估值锚。",
        invalidation_criteria="批价跌破 2000 元且连续两季预收款下滑超 15%。",
        conviction_score=78,
        linked_draft_ids=["draft-101"],
        tags=["消费", "高股息"],
    )
    assert created["symbol"] == "600519.SH"
    assert created["conviction_score"] == 78
    assert created["linked_draft_ids"] == ["draft-101"]

    db_file = Path(store.root) / "vibe_workspaces.sqlite3"
    assert db_file.is_file()
    conn = sqlite3.connect(str(db_file))
    try:
        mode = conn.execute("PRAGMA journal_mode").fetchone()[0]
    finally:
        conn.close()
    assert str(mode).lower() == "wal"

    listed = ws_store.list_workspaces(store, owner="alice")
    assert len(listed) == 1
    assert listed[0]["workspace_id"] == created["workspace_id"]

    updated = ws_store.update_thesis(
        store,
        owner="alice",
        workspace_id=created["workspace_id"],
        conviction_score=84,
        invalidation_criteria="批价跌破 1900 元或分红率下调至 50% 以下。",
        linked_draft_ids=["draft-101", "draft-202"],
    )
    assert updated["conviction_score"] == 84
    assert updated["linked_draft_ids"] == ["draft-101", "draft-202"]

    # Tenant isolation: bob cannot read or mutate alice's workspace
    assert ws_store.list_workspaces(store, owner="bob") == []
    with pytest.raises(StoreError) as exc_info:
        ws_store.get_workspace(store, owner="bob", workspace_id=created["workspace_id"])
    assert exc_info.value.status == 404


def test_workspace_artifacts_read_only_script_and_path_traversal_symlink_guards(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "store")
    ws = ws_store.create_workspace(store, owner="alice", title="红利复现工作区", kind="strategy")
    ws_id = ws["workspace_id"]

    # Save markdown note & JSON snapshot
    note = ws_store.save_artifact(
        store,
        owner="alice",
        workspace_id=ws_id,
        filename="notes/thesis.md",
        content="# 初始笔记\n- 现金分红覆盖率 > 1.5x\n",
        artifact_type="note",
        summary="核心研究笔记",
    )
    assert note["read_only"] is False
    loaded = ws_store.read_artifact(
        store, owner="alice", workspace_id=ws_id, artifact_id=note["artifact_id"]
    )
    assert "现金分红覆盖率" in loaded["content"]

    # Save Python analysis script: always forced read-only & non-executable
    script = ws_store.save_artifact(
        store,
        owner="alice",
        workspace_id=ws_id,
        filename="scripts/check_dividend.py",
        content="def calc_yield(div, price):\n    return div / price\n",
        artifact_type="script",
    )
    assert script["read_only"] is True
    assert script["metadata"]["execution_policy"] == "stored_read_only_never_executed"

    # Attempt to overwrite read-only script must fail with 409
    with pytest.raises(StoreError) as ro_exc:
        ws_store.save_artifact(
            store,
            owner="alice",
            workspace_id=ws_id,
            filename="scripts/check_dividend.py",
            content="print('mutated')\n",
            artifact_type="script",
        )
    assert ro_exc.value.status == 409

    # Path traversal attacks must all be blocked
    for bad_name in (
        "../escape.txt",
        "notes/../../escape.txt",
        "/etc/passwd",
        "a\\b\\c.txt",
        "bad\x00name.md",
        ".hidden.md",
    ):
        with pytest.raises(StoreError) as bad_exc:
            ws_store.save_artifact(
                store,
                owner="alice",
                workspace_id=ws_id,
                filename=bad_name,
                content="nope",
                artifact_type="note",
            )
        assert bad_exc.value.code == "vibe_path_traversal_blocked"

    # Pre-planted symlink pointing outside workspace must be rejected on save & read
    outside_file = tmp_path / "secret.txt"
    outside_file.write_text("TOP_SECRET", encoding="utf-8")
    ws_dir = (
        Path(store.root).resolve()
        / "vibe_workspace_files"
        / ws_store.safe_owner_hash("alice")
        / ws_id
    )
    symlink_dir = ws_dir / "linked"
    os.symlink(tmp_path, symlink_dir)
    with pytest.raises(StoreError) as sym_exc:
        ws_store.save_artifact(
            store,
            owner="alice",
            workspace_id=ws_id,
            filename="linked/escape.txt",
            content="pwn",
            artifact_type="note",
        )
    assert sym_exc.value.code == "vibe_path_traversal_blocked"


def test_parallel_subagent_tracking_and_verbatim_steering(tmp_path: Path) -> None:
    store = Store(tmp_path / "store")
    ws = ws_store.create_workspace(store, owner="alice", title="算力产业链专题", kind="thesis")
    ws_id = ws["workspace_id"]

    run = ws_store.register_subagent_run(
        store,
        owner="alice",
        workspace_id=ws_id,
        role="产业链调研员",
        task="核查光模块上游激光器芯片交期与毛利率变化",
        status="running",
        tool_calls_count=3,
        tokens_used=1840,
        cost_cny=0.18,
    )
    assert run["status"] == "running"
    assert run["steer_messages"] == []

    progressed = ws_store.update_subagent_run(
        store,
        owner="alice",
        workspace_id=ws_id,
        run_id=run["run_id"],
        tool_calls_count=6,
        tokens_used=3250,
        cost_cny=0.31,
        findings_summary="800G 需求保持景气，EML 芯片供给偏紧。",
    )
    assert progressed["tool_calls_count"] == 6
    assert progressed["tokens_used"] == 3250

    guidance = "请优先对比北美四大云厂商最新 Capex 指引，不要只看单季出货量。"
    steered = ws_store.steer_subagent_run(
        store,
        owner="alice",
        workspace_id=ws_id,
        run_id=run["run_id"],
        message=guidance,
    )
    assert steered["status"] == "steered"
    assert len(steered["steer_messages"]) == 1
    assert steered["steer_messages"][0]["message"] == guidance


def test_html_dashboard_compiler_deterministic_zero_cdn_and_xss_safe() -> None:
    snapshot = {
        "workspace_id": "ws-demo1234",
        "title": "测试标的研究 <script>alert('xss')</script>",
        "kind": "company",
        "symbol": "600519.SH",
        "thesis_statement": "核心论点含 </script><img src=x onerror=alert(1)> 注入测试",
        "invalidation_criteria": "毛利率跌破 88%",
        "conviction_score": 82,
        "subagent_runs": [
            {
                "role": "财报专员",
                "tokens_used": 1200,
                "tool_calls_count": 4,
                "findings_summary": "现金流覆盖率 1.6x",
                "updated_at": "2026-12-31T00:00:00Z",
            }
        ],
        "artifacts": [],
    }
    series = [
        {"date": "2026-10-01", "value": 1520.0},
        {"date": "2026-11-01", "value": 1585.5},
        {"date": "2026-12-01", "value": 1640.0},
    ]
    events = [
        {
            "date": "2026-11-01",
            "title": "三季报披露 </script>",
            "impact": "positive",
            "detail": "经营现金流超预期 <script>evil()</script>",
        }
    ]

    first = html_dashboard.generate_interactive_dashboard(
        snapshot,
        title="交互仪表盘 <script>bad()</script>",
        price_series=series,
        events=events,
        theme="light",
    )
    second = html_dashboard.generate_interactive_dashboard(
        snapshot,
        title="交互仪表盘 <script>bad()</script>",
        price_series=series,
        events=events,
        theme="light",
    )
    assert first["sha256"] == second["sha256"]
    assert first["artifact_id"] == second["artifact_id"]
    assert first["html"] == second["html"]
    assert first["csp_sandbox"] == "allow-scripts"

    doc = first["html"]
    # Zero external CDN links or script src
    assert not re.search(
        r"<(?:script|link)[^>]+(?:src|href)\s*=\s*['\"]https?://", doc, re.IGNORECASE
    )
    assert "eval(" not in doc
    assert "new Function(" not in doc
    assert "document.write(" not in doc
    # Escaped XSS payloads
    assert "<script>alert('xss')</script>" not in doc
    assert "<script>bad()</script>" not in doc
    assert "<script>evil()</script>" not in doc
    assert "&lt;script&gt;bad()&lt;/script&gt;" in doc
    assert '<script id="vibe-dashboard-data" type="application/json">' in doc
    assert "<svg " in doc


def test_skill_router_selects_concise_skills_and_saves_prompt_budget() -> None:
    catalog = skill_router.list_skill_catalog()
    expected_ids = {
        "dividend_reproduction",
        "three_statement_valuation",
        "earnings_call_diff",
        "factor_purification",
        "shadow_account_audit",
        "supply_chain_shock",
        "prelive_readiness",
    }
    assert {c["skill_id"] for c in catalog} == expected_ids

    r1 = skill_router.route_query_to_skills(
        "帮我复现红利低波高股息策略并做三表DCF估值", max_skills=2
    )
    assert len(r1["selected_skill_ids"]) == 2
    assert set(r1["selected_skill_ids"]) == {
        "dividend_reproduction",
        "three_statement_valuation",
    }
    assert r1["budget"]["tokens_saved"] > 0
    assert r1["budget"]["selected_tokens"] < r1["budget"]["monolithic_baseline_tokens"]
    assert r1["budget"]["savings_pct"] > 50.0

    r2 = skill_router.route_query_to_skills("检查上实盘前风控熔断与流动性压力测试", max_skills=1)
    assert r2["selected_skill_ids"] == ["prelive_readiness"]

    r3 = skill_router.route_query_to_skills("今天天气不错", max_skills=2)
    assert r3["selected_skill_ids"] == []
    assert r3["required_mcp_tools"] == []


def test_http_routes_end_to_end_and_fail_closed_tenant_auth(tmp_path: Path, monkeypatch) -> None:
    store = Store(tmp_path / "store")

    # 1. Fail-closed 403 when tenant identity cannot be verified
    unauth_client = _build_client(store, monkeypatch, principal_id=None, tenant_mode=True)
    denied = unauth_client.get(f"{API}/workspaces")
    assert denied.status_code == 403
    assert denied.headers["cache-control"] == "private, no-store"

    # Non-primary tenant gateway request must also fail closed
    non_primary_client = _build_client(
        store,
        monkeypatch,
        principal_id="guest",
        tenant_mode=True,
        auth_source="tenant_gateway",
        is_primary=False,
    )
    assert non_primary_client.get(f"{API}/workspaces").status_code == 403

    # 2. Full authenticated CRUD + subagent + html-report + skill routing
    alice = _build_client(store, monkeypatch, principal_id="alice")
    bob = _build_client(store, monkeypatch, principal_id="bob")

    create_res = alice.post(
        f"{API}/workspaces",
        json={
            "title": "宁德时代产业链与估值工作区",
            "kind": "company",
            "symbol": "300750.SZ",
            "thesis_statement": "储能出海支撑毛利率与现金流。",
            "invalidation_criteria": "单位 Wh 净利连续两季低于 0.06 元。",
            "conviction_score": 76,
        },
    )
    assert create_res.status_code == 201, create_res.text
    assert create_res.headers["cache-control"] == "private, no-store"
    ws_id = create_res.json()["workspace_id"]

    # Reject bool for integer conviction_score
    bad_bool = alice.patch(f"{API}/workspaces/{ws_id}", json={"conviction_score": True})
    assert bad_bool.status_code == 422

    # Patch thesis
    patch_res = alice.patch(f"{API}/workspaces/{ws_id}", json={"conviction_score": 81})
    assert patch_res.status_code == 200
    assert patch_res.json()["conviction_score"] == 81

    # Save & read artifact
    art_res = alice.post(
        f"{API}/workspaces/{ws_id}/artifacts",
        json={
            "filename": "notes/battery.md",
            "artifact_type": "note",
            "content": "储能订单同比高增。",
        },
    )
    assert art_res.status_code == 201
    art_id = art_res.json()["artifact_id"]

    read_res = alice.get(f"{API}/workspaces/{ws_id}/artifacts/{art_id}")
    assert read_res.status_code == 200
    assert read_res.json()["content"] == "储能订单同比高增。"

    # Subagent register + steer
    sub_res = alice.post(
        f"{API}/workspaces/{ws_id}/subagents",
        json={
            "role": "供应链专员",
            "task": "跟踪碳酸锂现货与海外储能招标价格",
            "status": "running",
            "tool_calls_count": 2,
            "tokens_used": 950,
            "cost_cny": 0.12,
        },
    )
    assert sub_res.status_code == 201
    run_id = sub_res.json()["run_id"]

    steer_res = alice.post(
        f"{API}/workspaces/{ws_id}/subagents/{run_id}/steer",
        json={"message": "补充欧洲户储库存去化周期数据"},
    )
    assert steer_res.status_code == 200
    assert steer_res.json()["status"] == "steered"
    assert steer_res.json()["steer_messages"][0]["message"] == "补充欧洲户储库存去化周期数据"

    # Compile & persist interactive HTML dashboard
    report_res = alice.post(
        f"{API}/workspaces/{ws_id}/html-report",
        json={"theme": "light"},
    )
    assert report_res.status_code == 201, report_res.text
    report_json = report_res.json()
    assert report_json["dashboard"]["csp_sandbox"] == "allow-scripts"
    assert report_json["artifact"]["artifact_type"] == "html_dashboard"

    # Cross-tenant isolation check via HTTP
    assert bob.get(f"{API}/workspaces/{ws_id}").status_code == 404
    assert bob.get(f"{API}/workspaces/{ws_id}/artifacts/{art_id}").status_code == 404
    assert (
        bob.post(
            f"{API}/workspaces/{ws_id}/subagents/{run_id}/steer",
            json={"message": "unauthorized"},
        ).status_code
        == 404
    )

    # Skill routing endpoint
    route_res = alice.post(
        f"{API}/skills/route",
        json={"query": "做一次业绩会口径 diff 并追踪供应链涨价传导", "max_skills": 2},
    )
    assert route_res.status_code == 200
    assert route_res.headers["cache-control"] == "private, no-store"
    assert set(route_res.json()["selected_skill_ids"]) == {
        "earnings_call_diff",
        "supply_chain_shock",
    }
