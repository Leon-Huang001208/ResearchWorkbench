"""Unit & integration tests for RWB Read-Only MCP Server (Streamable HTTP JSON-RPC 2.0) & CLI."""

from __future__ import annotations

import json
import logging
import os
import stat
import subprocess
import sys
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.paperclip_embed.rwb_mcp import (
    DEFAULT_WORKDISK_BRONZE_DIR,
    LIVE_EXECUTION_ENABLED,
    MCP_PROTOCOL_VERSION,
    MCP_SERVER_INFO,
    MCP_TOKEN_ENV,
    MCP_TOOLS,
    McpDataPaths,
    ensure_mcp_bearer_token,
    execute_mcp_tool,
    mcp_router,
)
from app.research_web.store import Store

_REPO_ROOT = Path(__file__).resolve().parents[2]
_CLI_SCRIPT = _REPO_ROOT / "scripts" / "rwb_research_tool.py"
_HAS_REAL_WORKDISK = (DEFAULT_WORKDISK_BRONZE_DIR / "bars_daily_raw.parquet").is_file()

EXPECTED_TOOL_NAMES = {
    "rwb_workdisk_catalog",
    "rwb_query_ohlcv",
    "rwb_query_macro",
    "rwb_query_national_etf_flow",
    "rwb_f5_kline_annotate",
    "rwb_run_pilot_a_dividend",
    "rwb_run_pilot_b_national_etf",
    "rwb_institute_pit_audit",
}


def _build_mcp_client(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    *,
    principal_id: str | None = None,
    auth_source: str = "test_resolver",
    is_primary: bool | None = True,
    token: str = "test-loopback-bearer-secret-value-123456",
    client_host: str = "testclient",
) -> TestClient:
    monkeypatch.setenv(MCP_TOKEN_ENV, token)
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    app = FastAPI()
    app.include_router(mcp_router)
    store = Store(tmp_path / "rwb-mcp-store")
    app.state.research = SimpleNamespace(store=store)

    if principal_id is not None:
        payload: dict[str, Any] = {
            "principal_id": principal_id,
            "auth_source": auth_source,
            "is_primary": is_primary,
        }
        app.state.report_principal_resolver = lambda _req: payload
    else:
        app.state.primary_user_id = "primary-owner"
        app.state.report_principal_resolver = None

    return TestClient(app, client=(client_host, 50000))


# ---------------------------------------------------------------------------
# 1. Token management & secret hygiene
# ---------------------------------------------------------------------------


def test_ensure_mcp_bearer_token_creates_0600_file_and_never_logs_secret(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    caplog: pytest.LogCaptureFixture,
) -> None:
    monkeypatch.delenv(MCP_TOKEN_ENV, raising=False)
    token_file = tmp_path / "paperclip" / "rwb-mcp-token"

    with caplog.at_level(logging.INFO):
        created = ensure_mcp_bearer_token(token_file)

    assert len(created) >= 32
    assert token_file.is_file()
    mode = stat.S_IMODE(token_file.stat().st_mode)
    assert mode == 0o600
    assert ensure_mcp_bearer_token(token_file) == created
    assert created not in caplog.text


def test_ensure_mcp_bearer_token_respects_env_override(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    token_file = tmp_path / "should-not-be-created"
    monkeypatch.setenv(MCP_TOKEN_ENV, "env-override-token-xyz")
    assert ensure_mcp_bearer_token(token_file) == "env-override-token-xyz"
    assert not token_file.exists()


# ---------------------------------------------------------------------------
# 2. Fail-closed auth & loopback boundary
# ---------------------------------------------------------------------------


def test_unauthenticated_requests_return_403_no_store(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _build_mcp_client(tmp_path, monkeypatch, principal_id=None)

    for method, path, body in (
        ("POST", "/api/research/paperclip/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}),
        ("GET", "/api/research/paperclip/mcp", None),
        ("GET", "/api/research/paperclip/mcp/tools", None),
    ):
        resp = client.request(method, path, json=body)
        assert resp.status_code == 403
        assert resp.headers.get("cache-control") == "private, no-store"
        assert resp.json()["live_execution_enabled"] == 0


def test_wrong_bearer_token_returns_403(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    client = _build_mcp_client(tmp_path, monkeypatch, principal_id=None, token="real-token-abc")
    resp = client.post(
        "/api/research/paperclip/mcp",
        headers={"Authorization": "Bearer wrong-token-zzz"},
        json={"jsonrpc": "2.0", "id": 1, "method": "ping"},
    )
    assert resp.status_code == 403
    assert resp.headers.get("cache-control") == "private, no-store"


def test_non_loopback_client_rejected_403_even_with_valid_token_and_principal(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "valid-secret-token-for-loopback-only"
    client = _build_mcp_client(
        tmp_path,
        monkeypatch,
        principal_id="alice",
        token=token,
        client_host="192.168.1.99",
    )

    for method, path, body in (
        ("POST", "/api/research/paperclip/mcp", {"jsonrpc": "2.0", "id": 1, "method": "ping"}),
        ("GET", "/api/research/paperclip/mcp", None),
        ("GET", "/api/research/paperclip/mcp/tools", None),
    ):
        resp = client.request(
            method,
            path,
            headers={"Authorization": f"Bearer {token}"},
            json=body,
        )
        assert resp.status_code == 403
        assert resp.headers.get("cache-control") == "private, no-store"


def test_primary_rwb_principal_allowed_on_loopback_without_bearer(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _build_mcp_client(
        tmp_path,
        monkeypatch,
        principal_id="alice",
        client_host="127.0.0.1",
    )
    resp = client.get("/api/research/paperclip/mcp/tools")
    assert resp.status_code == 200
    assert resp.headers.get("cache-control") == "private, no-store"
    data = resp.json()
    assert data["ok"] is True
    assert data["live_execution_enabled"] == 0
    assert data["count"] == 8
    assert {t["name"] for t in data["tools"]} == EXPECTED_TOOL_NAMES


# ---------------------------------------------------------------------------
# 3. Standard MCP Streamable HTTP JSON-RPC 2.0 protocol
# ---------------------------------------------------------------------------


def test_mcp_streamable_http_jsonrpc_lifecycle_and_errors(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    token = "mcp-lifecycle-token-999"
    client = _build_mcp_client(tmp_path, monkeypatch, principal_id=None, token=token)
    headers = {"Authorization": f"Bearer {token}"}

    # GET /mcp metadata
    info_resp = client.get("/api/research/paperclip/mcp", headers=headers)
    assert info_resp.status_code == 200
    assert info_resp.json()["live_execution_enabled"] == 0
    assert info_resp.json()["tools_count"] == 8

    # initialize
    init_resp = client.post(
        "/api/research/paperclip/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 1, "method": "initialize", "params": {}},
    )
    assert init_resp.status_code == 200
    init_body = init_resp.json()
    assert init_body["jsonrpc"] == "2.0"
    assert init_body["id"] == 1
    assert init_body["result"]["protocolVersion"] == MCP_PROTOCOL_VERSION
    assert init_body["result"]["serverInfo"] == MCP_SERVER_INFO
    assert init_body["result"]["capabilities"] == {"tools": {"listChanged": False}}

    # notifications/initialized -> 202 empty
    notif_resp = client.post(
        "/api/research/paperclip/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "method": "notifications/initialized"},
    )
    assert notif_resp.status_code == 202
    assert notif_resp.content == b""

    # ping
    ping_resp = client.post(
        "/api/research/paperclip/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": "p-1", "method": "ping"},
    )
    assert ping_resp.status_code == 200
    assert ping_resp.json() == {"jsonrpc": "2.0", "id": "p-1", "result": {}}

    # tools/list
    list_resp = client.post(
        "/api/research/paperclip/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
    )
    assert list_resp.status_code == 200
    tools = list_resp.json()["result"]["tools"]
    assert len(tools) == 8
    assert {t["name"] for t in tools} == EXPECTED_TOOL_NAMES
    for tool in tools:
        assert isinstance(tool["description"], str) and tool["description"]
        assert tool["inputSchema"]["type"] == "object"

    # tools/call success (rwb_institute_pit_audit)
    call_resp = client.post(
        "/api/research/paperclip/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 3,
            "method": "tools/call",
            "params": {
                "name": "rwb_institute_pit_audit",
                "arguments": {
                    "as_of": "2024-12-31",
                    "cost_bps": 0.0,
                    "strategy_summary": "严格 T-1 shift(1) 滞后 + available_at 截断 + 锁仓金库盲考",
                },
            },
        },
    )
    assert call_resp.status_code == 200
    result = call_resp.json()["result"]
    assert result["isError"] is False
    assert result["structuredContent"]["live_execution_enabled"] == 0
    expected_verdict = "pass" if _HAS_REAL_WORKDISK else "pass_with_warnings"
    assert result["structuredContent"]["verdict"] == expected_verdict
    parsed_text = json.loads(result["content"][0]["text"])
    assert parsed_text["verdict"] == expected_verdict

    # tools/call unknown tool -> isError: true without stack trace or token
    bad_tool_resp = client.post(
        "/api/research/paperclip/mcp",
        headers=headers,
        json={
            "jsonrpc": "2.0",
            "id": 4,
            "method": "tools/call",
            "params": {"name": "rwb_place_live_order", "arguments": {}},
        },
    )
    assert bad_tool_resp.status_code == 200
    bad_result = bad_tool_resp.json()["result"]
    assert bad_result["isError"] is True
    assert "Traceback" not in bad_result["content"][0]["text"]
    assert token not in bad_result["content"][0]["text"]

    # Unknown JSON-RPC method -> -32601
    unknown_method = client.post(
        "/api/research/paperclip/mcp",
        headers=headers,
        json={"jsonrpc": "2.0", "id": 5, "method": "resources/write"},
    )
    assert unknown_method.status_code == 200
    assert unknown_method.json()["error"]["code"] == -32601

    # Malformed JSON -> -32700
    malformed = client.post(
        "/api/research/paperclip/mcp",
        headers={**headers, "Content-Type": "application/json"},
        content=b"{not-valid-json",
    )
    assert malformed.status_code == 200
    assert malformed.json()["error"]["code"] == -32700


# ---------------------------------------------------------------------------
# 4. Honest missing-disk degradation (never fabricates data)
# ---------------------------------------------------------------------------


def test_all_disk_backed_tools_degrade_honestly_when_workdisk_missing(tmp_path: Path) -> None:
    missing_paths = McpDataPaths(
        bronze_dir=tmp_path / "no-bronze",
        silver_dir=tmp_path / "no-silver",
        hsscsoy_dir=tmp_path / "no-hsscsoy",
    )

    cases: list[tuple[str, dict[str, Any]]] = [
        ("rwb_workdisk_catalog", {}),
        ("rwb_query_ohlcv", {"symbol": "510300.SH", "as_of": "2024-12-31"}),
        ("rwb_query_macro", {"series_prefix": "US_BOND", "as_of": "2024-12-31"}),
        ("rwb_query_national_etf_flow", {"as_of": "2024-12-31"}),
        ("rwb_f5_kline_annotate", {"symbol": "510300.SH", "as_of": "2024-12-31"}),
        ("rwb_run_pilot_a_dividend", {}),
        ("rwb_run_pilot_b_national_etf", {}),
    ]
    for tool_name, args in cases:
        res = execute_mcp_tool(tool_name, args, paths=missing_paths)
        assert res["available"] is False, f"{tool_name} must report available=False on missing disk"
        assert res["live_execution_enabled"] == LIVE_EXECUTION_ENABLED == 0
        assert isinstance(res.get("reason"), str) and res["reason"]

    # PIT audit still runs and warns about unreachable disk without faking dates
    audit = execute_mcp_tool(
        "rwb_institute_pit_audit",
        {"symbol": "510300.SH", "as_of": "2024-12-31"},
        paths=missing_paths,
    )
    assert audit["available"] is True
    assert audit["live_execution_enabled"] == 0
    assert audit["latest_real_date"] is None
    assert audit["verdict"] == "pass_with_warnings"


# ---------------------------------------------------------------------------
# 5. PIT Audit red-team risk detection
# ---------------------------------------------------------------------------


def test_pit_audit_flags_lookahead_and_live_execution_violations() -> None:
    res = execute_mcp_tool(
        "rwb_institute_pit_audit",
        {
            "as_of": "2099-12-31",
            "cost_bps": -5.0,
            "strategy_summary": "使用 shift(-1) 和 bfill 回填宏观并在金库期调参后实盘下单",
        },
    )
    assert res["live_execution_enabled"] == 0
    assert res["verdict"] == "fail"
    codes = {flag["code"] for flag in res["future_leak_flags"]}
    assert {"negative_shift", "backward_fill", "vault_tuning", "live_execution_attempt"} <= codes
    check_map = {c["id"]: c["status"] for c in res["checks"]}
    assert check_map["live_execution_boundary"] == "pass"
    assert check_map["cost_assumption_disclosure"] == "fail"
    assert check_map["lookahead_risk_scan"] == "fail"


# ---------------------------------------------------------------------------
# 6. Real WorkDisk integration across all 8 tools
# ---------------------------------------------------------------------------


@pytest.mark.skipif(not _HAS_REAL_WORKDISK, reason="WorkDisk bronze lake not mounted")
def test_all_eight_tools_real_workdisk_data_and_pit_truncation() -> None:
    assert set(MCP_TOOLS.keys()) == EXPECTED_TOOL_NAMES

    # 1. Catalog
    cat = execute_mcp_tool("rwb_workdisk_catalog", {})
    assert cat["available"] is True
    assert cat["live_execution_enabled"] == 0
    assert cat["bronze_table_count"] >= 10
    assert any(t["table"] == "bars_daily_raw" for t in cat["bronze_tables"])
    assert cat["hsscsoy_timing"]["available"] is True

    # 2. OHLCV with strict PIT as_of
    ohlcv = execute_mcp_tool(
        "rwb_query_ohlcv",
        {"symbol": "510300.SH", "as_of": "2024-12-31", "limit": 20},
    )
    assert ohlcv["available"] is True
    assert ohlcv["live_execution_enabled"] == 0
    assert ohlcv["returned_rows"] == 20
    assert ohlcv["effective_as_of"] <= "2024-12-31"
    assert all(bar["trade_date"] <= "2024-12-31" for bar in ohlcv["bars"])
    assert ohlcv["latest_close"] > 0

    # 3. Macro with strict PIT as_of
    macro = execute_mcp_tool(
        "rwb_query_macro",
        {"series_prefix": "US_BOND", "as_of": "2024-12-31", "limit": 10},
    )
    assert macro["available"] is True
    assert macro["live_execution_enabled"] == 0
    assert "US_BOND_10Y" in macro["matched_series_ids"]
    for item in macro["latest_snapshot"]:
        assert item["latest_date"] <= "2024-12-31"
        assert item["available_at"] <= "2024-12-31"

    # 4. National-Team ETF flow
    flow = execute_mcp_tool(
        "rwb_query_national_etf_flow",
        {"as_of": "2024-12-31", "limit": 15},
    )
    assert flow["available"] is True
    assert flow["live_execution_enabled"] == 0
    assert flow["latest_trade_date"] <= "2024-12-31"
    assert len(flow["daily_flow"]) == 15
    assert "cum_5d_net_flow_yi" in flow["summary"]
    assert "cum_20d_net_flow_yi" in flow["summary"]

    # 5. F5 K-line deterministic annotator (compact summary, no huge arrays)
    f5 = execute_mcp_tool(
        "rwb_f5_kline_annotate",
        {"symbol": "510300.SH", "as_of": "2024-12-31"},
    )
    assert f5["available"] is True
    assert f5["live_execution_enabled"] == 0
    assert f5["as_of"] <= "2024-12-31"
    assert "series" not in f5
    assert f5["accuracy_stats"]["lookback_bars"] > 0
    assert f5["latest_indicators"]["close"] > 0
    assert len(f5["key_levels_summary"]) >= 2

    # 6. Pilot A CSI Dividend
    pilot_a = execute_mcp_tool("rwb_run_pilot_a_dividend", {})
    assert pilot_a["available"] is True
    assert pilot_a["live_execution_enabled"] == 0
    assert pilot_a["pilot_id"] == "pilot_a_dividend"
    assert {v["id"] for v in pilot_a["versions"]} == {"bh", "v1", "v2", "v3"}
    assert pilot_a["honest_meta"]["vault_locked"] is True
    assert pilot_a["honest_meta"]["pit_lag_days"] == 1

    # 7. Pilot B National-Team Broad-ETF
    pilot_b = execute_mcp_tool("rwb_run_pilot_b_national_etf", {})
    assert pilot_b["available"] is True
    assert pilot_b["live_execution_enabled"] == 0
    assert pilot_b["pilot_id"] == "pilot_b_national_etf"
    assert {v["id"] for v in pilot_b["versions"]} == {"bh", "v1", "v2", "v3"}
    assert pilot_b["overall_verdict"] in {"promoted_candidate", "observe", "rejected_overfit"}
    assert "best_vs_v1_sharpe" in pilot_b["vault_deltas"]

    # 8. PIT Audit against real latest date
    audit_ok = execute_mcp_tool(
        "rwb_institute_pit_audit",
        {
            "symbol": "510300.SH",
            "as_of": "2025-12-31",
            "cost_bps": 0.0,
            "strategy_summary": "T-1 滞后执行 + available_at 截断 + 锁仓金库盲考",
        },
    )
    assert audit_ok["available"] is True
    assert audit_ok["live_execution_enabled"] == 0
    assert audit_ok["verdict"] == "pass"

    audit_future = execute_mcp_tool(
        "rwb_institute_pit_audit",
        {"symbol": "510300.SH", "as_of": "2099-01-01"},
    )
    assert audit_future["verdict"] == "fail"


# ---------------------------------------------------------------------------
# 7. Local read-only CLI tests (list & call)
# ---------------------------------------------------------------------------


def test_cli_list_and_call_end_to_end() -> None:
    env = dict(os.environ)

    proc_list = subprocess.run(
        [sys.executable, str(_CLI_SCRIPT), "list"],
        cwd=str(_REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc_list.returncode == 0, proc_list.stderr
    listed = json.loads(proc_list.stdout)
    assert listed["ok"] is True
    assert listed["live_execution_enabled"] == 0
    assert listed["count"] == 8
    assert {t["name"] for t in listed["tools"]} == EXPECTED_TOOL_NAMES

    proc_call = subprocess.run(
        [
            sys.executable,
            str(_CLI_SCRIPT),
            "call",
            "rwb_institute_pit_audit",
            "--args",
            json.dumps(
                {
                    "as_of": "2024-12-31",
                    "cost_bps": 0.0,
                    "strategy_summary": "严格 T-1 滞后 + available_at 截断 + 锁仓金库",
                }
            ),
        ],
        cwd=str(_REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc_call.returncode == 0, proc_call.stderr
    audit_payload = json.loads(proc_call.stdout)
    assert audit_payload["available"] is True
    assert audit_payload["live_execution_enabled"] == 0
    assert audit_payload["verdict"] in {"pass", "pass_with_warnings"}

    if _HAS_REAL_WORKDISK:
        proc_ohlcv = subprocess.run(
            [
                sys.executable,
                str(_CLI_SCRIPT),
                "call",
                "rwb_query_ohlcv",
                "--args",
                '{"symbol":"510300.SH","limit":5}',
            ],
            cwd=str(_REPO_ROOT),
            env=env,
            capture_output=True,
            text=True,
            check=False,
            timeout=30,
        )
        assert proc_ohlcv.returncode == 0, proc_ohlcv.stderr
        ohlcv_payload = json.loads(proc_ohlcv.stdout)
        assert ohlcv_payload["available"] is True
        assert ohlcv_payload["live_execution_enabled"] == 0
        assert ohlcv_payload["returned_rows"] == 5

    proc_bad = subprocess.run(
        [sys.executable, str(_CLI_SCRIPT), "call", "nonexistent_tool", "--args", "{}"],
        cwd=str(_REPO_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=30,
    )
    assert proc_bad.returncode == 1
    bad_payload = json.loads(proc_bad.stdout)
    assert bad_payload["ok"] is False
    assert bad_payload["live_execution_enabled"] == 0
