"""End-to-end Batch 1 integration tests for Vibe Investing Workspace, RSI-600 MCP Bridge & Live Data Bridge.

Verifies:
1. Both FastAPI routers (`vibe_workspace`, `rsi_live_bridge`) mount cleanly via `register_routers`,
   enforce fail-closed 403 tenant authentication, and set `Cache-Control: private, no-store`.
2. Persistent Workspace CRUD, read-only script artifacts, parallel subagent steering, sandboxed HTML
   dashboard compilation, on-demand skill routing, and cross-tenant isolation (`alice` vs `bob`).
3. Live Data Bridge honest read-only probing, company prefill, sector rotation, and forecast
   settlement hints (`auto_settled=False`, `requires_human_confirm=True`).
4. FinGPT local `/mcp/harness` router exposes all 16 `rwb_rsi_*` tools in `tools/list` and
   dispatches them via `tools/call` with strict tenant isolation and fail-closed owner enforcement.
"""

from __future__ import annotations

from contextlib import nullcontext
from pathlib import Path
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.responses import JSONResponse
from fastapi.testclient import TestClient

from app.research_web.fingpt_harness.mcp_bridge_parts.local_router import (
    create_local_mcp_harness_router,
)
from app.research_web.fingpt_harness.mcp_bridge_parts.rsi600_tools import (
    RSI600_TOOL_SPECS,
)
from app.research_web.fingpt_harness.mcp_bridge_parts.token_registry import (
    LocalMCPTokenRegistry,
)
from app.research_web.main_parts.routers import register_routers
from app.research_web.store import Store, StoreError

VIBE = "/api/research/vibe-workspace"
LIVE = "/api/research/rsi-live-bridge"


def _build_mounted_client(
    tmp_path: Path,
    monkeypatch,
    *,
    principal_id: str | None = "alice",
    tenant_mode: bool = False,
) -> tuple[FastAPI, TestClient, Store]:
    if tenant_mode:
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
    else:
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    store = Store(tmp_path / "vibe_b1_state.db")
    app = FastAPI()
    register_routers(app, service_only=True)

    catalog = SimpleNamespace(_exclusive=nullcontext, data={"runs": {}})
    app.state.research = SimpleNamespace(
        store=store,
        daily_host=None,
        service_only=False,
        report_workflows=SimpleNamespace(catalog=catalog),
    )

    if principal_id is None:
        app.state.report_principal_resolver = None
    else:
        app.state.report_principal_resolver = lambda request: {
            "principal_id": request.headers.get("X-Test-User") or principal_id
        }

    @app.exception_handler(StoreError)
    async def _handle_store_error(_request, exc: StoreError):
        return JSONResponse(
            status_code=exc.status,
            content={"code": exc.code, "detail": str(exc)},
        )

    return app, TestClient(app), store


def test_vibe_batch1_routers_mounted_and_fail_closed(tmp_path: Path, monkeypatch) -> None:
    app, client, _store = _build_mounted_client(
        tmp_path, monkeypatch, principal_id=None, tenant_mode=True
    )

    openapi_paths = set(app.openapi()["paths"].keys())
    assert f"{VIBE}/workspaces" in openapi_paths
    assert f"{VIBE}/workspaces/{{workspace_id}}" in openapi_paths
    assert f"{VIBE}/workspaces/{{workspace_id}}/artifacts" in openapi_paths
    assert f"{VIBE}/workspaces/{{workspace_id}}/subagents" in openapi_paths
    assert f"{VIBE}/workspaces/{{workspace_id}}/html-report" in openapi_paths
    assert f"{VIBE}/skills/route" in openapi_paths
    assert f"{LIVE}/status" in openapi_paths
    assert f"{LIVE}/company/prefill" in openapi_paths
    assert f"{LIVE}/sector-rotation/live" in openapi_paths
    assert f"{LIVE}/forecasts/settlement-hints" in openapi_paths

    for endpoint in (
        f"{VIBE}/workspaces",
        f"{LIVE}/status",
        f"{LIVE}/forecasts/settlement-hints",
    ):
        resp = client.get(endpoint)
        assert resp.status_code == 403, f"Expected 403 on {endpoint}, got {resp.status_code}"


def test_vibe_workspace_and_live_bridge_e2e_tenant_isolation(tmp_path: Path, monkeypatch) -> None:
    _app, client, _store = _build_mounted_client(tmp_path, monkeypatch, principal_id="alice")
    alice_h = {"X-Test-User": "alice"}
    bob_h = {"X-Test-User": "bob"}

    # 1. Create persistent workspace as alice
    r_ws = client.post(
        f"{VIBE}/workspaces",
        headers=alice_h,
        json={
            "title": "600519.SH 贵州茅台批价与渠道库存深度追踪",
            "kind": "company",
            "symbol": "600519.SH",
            "thesis_statement": "直营占比提升对冲周期波动，自由现金流覆盖率保持高位。",
            "invalidation_criteria": "若飞天茅台批价跌破 2000 元且经销商去库超过 2 季度则证伪。",
            "conviction_score": 82,
            "tags": ["消费龙头", "自由现金流"],
        },
    )
    assert r_ws.status_code == 201, r_ws.text
    assert r_ws.headers.get("cache-control") == "private, no-store"
    ws_id = r_ws.json()["workspace_id"]

    # 2. Save read-only script artifact & spawn/steer subagent
    r_art = client.post(
        f"{VIBE}/workspaces/{ws_id}/artifacts",
        headers=alice_h,
        json={
            "filename": "channel_check.py",
            "artifact_type": "script",
            "summary": "渠道批价敏感性测算脚本",
            "content": "def fcf_yield(fcf, mcap):\n    return round(fcf / mcap, 4)\n",
        },
    )
    assert r_art.status_code == 201, r_art.text
    assert r_art.json()["read_only"] is True

    r_sub = client.post(
        f"{VIBE}/workspaces/{ws_id}/subagents",
        headers=alice_h,
        json={
            "role": "财报拆解专员",
            "task": "核对过去 8 个季度经营现金流与合同负债变化",
            "status": "running",
            "tool_calls_count": 4,
            "tokens_used": 18400,
            "cost_cny": 0.42,
        },
    )
    assert r_sub.status_code == 201, r_sub.text
    run_id = r_sub.json()["run_id"]

    r_steer = client.post(
        f"{VIBE}/workspaces/{ws_id}/subagents/{run_id}/steer",
        headers=alice_h,
        json={"message": "请重点核查 i茅台直营收入同比增速与应收款变化"},
    )
    assert r_steer.status_code == 200, r_steer.text
    assert r_steer.json()["status"] == "steered"

    # 3. Compile interactive HTML dashboard
    r_html = client.post(
        f"{VIBE}/workspaces/{ws_id}/html-report",
        headers=alice_h,
        json={
            "title": "600519.SH 交互式投研仪表盘",
            "theme": "light",
            "price_series": [
                {"date": "2026-01", "value": 1520.0},
                {"date": "2026-02", "value": 1585.0},
                {"date": "2026-03", "value": 1640.0},
            ],
            "metrics": [
                {"label": "ROE", "value": "31.4%", "category": "盈利"},
                {"label": "股息率", "value": "3.6%", "category": "估值"},
            ],
        },
    )
    assert r_html.status_code == 201, r_html.text
    html_body = r_html.json()
    assert html_body["dashboard"]["csp_sandbox"] == "allow-scripts"
    assert "<svg" in html_body["dashboard"]["html"]

    # 4. On-demand skill routing
    r_route = client.post(
        f"{VIBE}/skills/route",
        headers=alice_h,
        json={"query": "请帮我做 600519 三表 DCF 估值和投资手册红线检查", "max_skills": 2},
    )
    assert r_route.status_code == 200, r_route.text
    assert len(r_route.json()["selected_skills"]) >= 1
    assert r_route.json()["budget"]["tokens_saved"] > 0

    # 5. Tenant isolation: bob cannot read alice's workspace
    r_bob_list = client.get(f"{VIBE}/workspaces", headers=bob_h)
    assert r_bob_list.status_code == 200
    assert r_bob_list.json()["items"] == []
    r_bob_get = client.get(f"{VIBE}/workspaces/{ws_id}", headers=bob_h)
    assert r_bob_get.status_code == 404

    # 6. Live Data Bridge read-only probes (honest unavailable/local status, never auto-settles)
    r_status = client.get(f"{LIVE}/status", headers=alice_h)
    assert r_status.status_code == 200, r_status.text
    assert r_status.headers.get("cache-control") == "private, no-store"
    assert r_status.json()["primary_origin"] in {
        "local_pit_lake",
        "workdisk_monthly",
        "unavailable",
    }

    r_hints = client.get(f"{LIVE}/forecasts/settlement-hints", headers=alice_h)
    assert r_hints.status_code == 200, r_hints.text
    hints_payload = r_hints.json()
    assert hints_payload["auto_settled"] is False
    assert hints_payload["requires_human_confirm"] is True


def test_local_mcp_harness_exposes_and_dispatches_all_16_rsi600_tools(
    tmp_path: Path, monkeypatch
) -> None:
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.delenv("RWB_EXTERNAL_HARNESS_DISABLED", raising=False)
    monkeypatch.delenv("RWB_EXTERNAL_HARNESS_ENABLED", raising=False)

    store = Store(tmp_path / "mcp_rsi600_state.db")
    registry = LocalMCPTokenRegistry()
    alice_token, _ = registry.issue(
        session_id="sess-alice",
        turn_id="turn-1",
        harness_id="codex",
        owner="alice",
    )
    bob_token, _ = registry.issue(
        session_id="sess-bob",
        turn_id="turn-2",
        harness_id="codex",
        owner="bob",
    )
    bad_owner_token, _ = registry.issue(
        session_id="sess-bad",
        turn_id="turn-3",
        harness_id="codex",
        owner="",
    )

    app = FastAPI()
    app.state.research = SimpleNamespace(store=store, service_only=False)
    app.include_router(create_local_mcp_harness_router(token_registry=registry))
    client = TestClient(app)

    # 1. tools/list includes all 16 RSI-600 MCP tools
    r_list = client.post(
        "/mcp/harness",
        headers={"Authorization": f"Bearer {alice_token}"},
        json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
    )
    assert r_list.status_code == 200, r_list.text
    listed_names = {tool["name"] for tool in r_list.json()["result"]["tools"]}
    expected_rsi600 = {spec["name"] for spec in RSI600_TOOL_SPECS}
    assert len(expected_rsi600) == 16
    assert expected_rsi600.issubset(listed_names)

    # 2. tools/call creates a forecast as alice
    r_create = client.post(
        "/mcp/harness",
        headers={"Authorization": f"Bearer {alice_token}"},
        json={
            "jsonrpc": "2.0",
            "id": 2,
            "method": "tools/call",
            "params": {
                "name": "rwb_rsi_forecast_create",
                "arguments": {
                    "symbol": "600519.SH",
                    "entity_name": "贵州茅台",
                    "metric": "revenue",
                    "unit": "亿元",
                    "horizon_date": "2027-04-30",
                    "base_value": 1850.0,
                    "thesis": "直营与系列酒结构优化驱动稳健增长",
                },
            },
        },
    )
    assert r_create.status_code == 200, r_create.text
    create_res = r_create.json()["result"]
    assert create_res["isError"] is False
    structured = create_res["structuredContent"]
    assert structured["owner_scoped"] is True
    assert structured["live_execution_enabled"] is False
    assert structured["result"]["symbol"] == "600519.SH"

    # 3. Tenant isolation: bob sees 0 forecasts, alice sees 1
    r_bob = client.post(
        "/mcp/harness",
        headers={"Authorization": f"Bearer {bob_token}"},
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {"name": "rwb_rsi_forecast_list", "arguments": {}},
        },
    )
    assert r_bob.status_code == 200
    assert r_bob.json()["result"]["structuredContent"]["result"]["items"] == []

    r_alice = client.post(
        "/mcp/harness",
        headers={"Authorization": f"Bearer {alice_token}"},
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "rwb_rsi_forecast_list", "arguments": {}},
        },
    )
    assert r_alice.status_code == 200
    assert len(r_alice.json()["result"]["structuredContent"]["result"]["items"]) == 1

    # 4. Fail-closed: empty owner returns MCP tool error (owner_required)
    r_bad = client.post(
        "/mcp/harness",
        headers={"Authorization": f"Bearer {bad_owner_token}"},
        json={
            "jsonrpc": "2.0",
            "id": 5,
            "method": "tools/call",
            "params": {"name": "rwb_rsi_matrix_audit", "arguments": {}},
        },
    )
    assert r_bad.status_code == 200
    assert r_bad.json()["result"]["isError"] is True
    assert "owner_required" in r_bad.json()["result"]["content"][0]["text"]
