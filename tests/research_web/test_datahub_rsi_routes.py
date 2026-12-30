"""Route, closed-loop MCP evolution, and overlay integration tests for DataHub RSI."""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.datahub.contract_policy import (
    build_fallback_guidance,
    build_mcp_instructions,
    get_rsi_overlay_snapshot,
    prepare_business_tool_arguments,
    register_rsi_overlay_provider,
)
from app.research_web.datahub.rsi_routes import get_or_init_rsi_service
from app.research_web.datahub.rsi_routes import router as datahub_rsi_router
from app.research_web.fingpt_harness.mcp_bridge import (
    LocalMCPTokenRegistry,
    create_local_mcp_harness_router,
)
from app.research_web.mcp_facade.harness import HarnessMCP
from app.research_web.mcp_facade.models import CONFIGURED_DATA_SCOPE, SCOPE, TokenRecord
from app.research_web.store import StoreError

USER_ACTION_HEADERS = {"X-Research-User-Action": "?1"}


@pytest.fixture(autouse=True)
def _reset_rsi_overlay_registry():
    register_rsi_overlay_provider(None)
    yield
    register_rsi_overlay_provider(None)


class _FakeDataHub:
    """Minimal in-memory DataHub stub capturing executed business tool calls."""

    def __init__(self, *, raise_error: StoreError | None = None, row_count: int = 1) -> None:
        self.calls: list[tuple[str, str, str, dict[str, Any]]] = []
        self.raise_error = raise_error
        self.row_count = row_count

    async def execute_tool(
        self,
        session_id: str,
        call_id: str,
        tool_name: str,
        cleaned: dict[str, Any],
    ) -> dict[str, Any]:
        self.calls.append((session_id, call_id, tool_name, dict(cleaned)))
        if self.raise_error is not None:
            raise self.raise_error
        sample = [{"asset": cleaned.get("asset") or cleaned.get("assets"), "ok": True}]
        rows = sample[: self.row_count]
        return {
            "status": "completed",
            "data_success": True,
            "provider": "fake_provider",
            "dataset_id": f"ds-{call_id}",
            "columns": ["asset", "ok"],
            "sample": rows,
            "row_count": len(rows),
        }


def _build_test_app(
    tmp_path: Path,
    *,
    datahub: _FakeDataHub | None = None,
) -> tuple[FastAPI, SimpleNamespace, LocalMCPTokenRegistry, str]:
    app = FastAPI()
    hub = datahub or _FakeDataHub()
    research = SimpleNamespace(
        store=SimpleNamespace(root=tmp_path),
        datahub=hub,
        service_only=False,
    )
    app.state.research = research
    registry = LocalMCPTokenRegistry()
    token, _ = registry.issue(
        session_id="sess-rsi-1",
        turn_id="turn-rsi-1",
        harness_id="builtin-codex",
    )
    app.include_router(datahub_rsi_router)
    app.include_router(create_local_mcp_harness_router(token_registry=registry))
    svc = get_or_init_rsi_service(app)
    assert app.state.datahub_rsi is svc
    assert research.datahub_rsi is svc
    return app, research, registry, token


def _mcp_call(
    client: TestClient,
    token: str,
    tool_name: str,
    arguments: dict[str, Any],
    *,
    req_id: int = 1,
) -> dict[str, Any]:
    resp = client.post(
        "/mcp/harness",
        headers={"Authorization": f"Bearer {token}"},
        json={
            "jsonrpc": "2.0",
            "id": req_id,
            "method": "tools/call",
            "params": {"name": tool_name, "arguments": arguments},
        },
    )
    assert resp.status_code == 200
    body = resp.json()
    return body["result"]


def test_rsi_lazy_init_no_sqlite_file_created_on_startup_or_read(tmp_path: Path) -> None:
    app, _research, _reg, _tok = _build_test_app(tmp_path)
    db_file = tmp_path / "datahub-rsi" / "datahub_rsi.sqlite3"
    assert not db_file.exists()

    with TestClient(app) as client:
        status_resp = client.get("/api/research/datahub/rsi/status")
        assert status_resp.status_code == 200
        status_data = status_resp.json()
        assert status_data["total_events"] == 0
        assert status_data["active_rules_count"] == 0
        assert status_data["pending_proposals_count"] == 0

        tel_resp = client.get("/api/research/datahub/rsi/telemetry")
        assert tel_resp.status_code == 200
        assert tel_resp.json() == {"items": [], "count": 0}

        prop_resp = client.get("/api/research/datahub/rsi/proposals")
        assert prop_resp.status_code == 200
        assert prop_resp.json() == {"items": [], "count": 0}

    assert not db_file.exists()


def test_rsi_write_guard_enforces_user_action_header_size_and_strict_schema(
    tmp_path: Path,
) -> None:
    app, _research, _reg, _tok = _build_test_app(tmp_path)

    with TestClient(app) as client:
        for path in (
            "/api/research/datahub/rsi/evaluate",
            "/api/research/datahub/rsi/proposals/prop-1/approve",
            "/api/research/datahub/rsi/proposals/prop-1/reject",
            "/api/research/datahub/rsi/proposals/prop-1/rollback",
        ):
            denied = client.post(path, json={})
            assert denied.status_code == 403
            assert denied.json()["error"]["code"] == "explicit_user_action_required"

        too_large = client.post(
            "/api/research/datahub/rsi/evaluate",
            headers={**USER_ACTION_HEADERS, "Content-Type": "application/json"},
            content=b"{" + b" " * (65 * 1024) + b"}",
        )
        assert too_large.status_code == 413
        assert too_large.json()["error"]["code"] == "rsi_request_too_large"

        bad_extra = client.post(
            "/api/research/datahub/rsi/evaluate",
            headers=USER_ACTION_HEADERS,
            json={"unexpected_key": True},
        )
        assert bad_extra.status_code == 422


def test_rsi_proposal_not_found_and_conflict_handling(tmp_path: Path) -> None:
    app, _research, _reg, _tok = _build_test_app(tmp_path)

    with TestClient(app) as client:
        for action in ("approve", "reject", "rollback"):
            resp = client.post(
                f"/api/research/datahub/rsi/proposals/nonexistent-id/{action}",
                headers=USER_ACTION_HEADERS,
                json={"actor": "analyst", "rationale": "test"},
            )
            assert resp.status_code == 404
            assert resp.json()["error"]["code"]


def test_rsi_closed_loop_low_risk_alias_auto_activates_and_rolls_back(tmp_path: Path) -> None:
    """Bad synonym arg -> telemetry -> evaluate auto-activates alias -> next call succeeds -> rollback fails again."""
    hub = _FakeDataHub()
    app, _research, _reg, token = _build_test_app(tmp_path, datahub=hub)
    bad_args = {"ticker": "600519.SH", "dataset": "financial_highlights"}

    with TestClient(app) as client:
        # 1. Repeated bad-arg MCP calls fail contract validation and record friction telemetry
        first = _mcp_call(client, token, "get_stock_financials", bad_args, req_id=1)
        second = _mcp_call(client, token, "get_stock_financials", bad_args, req_id=2)
        assert first["isError"] is True
        assert second["isError"] is True
        assert len(hub.calls) == 0

        tel = client.get(
            "/api/research/datahub/rsi/telemetry",
            params={"tool_name": "get_stock_financials", "outcome": "contract_violation"},
        )
        assert tel.status_code == 200
        assert tel.json()["count"] >= 2

        # 2. Evaluate cycle synthesizes, sandbox-verifies, and auto-activates low-risk alias_mapping
        eval_resp = client.post(
            "/api/research/datahub/rsi/evaluate",
            headers=USER_ACTION_HEADERS,
            json={"auto_apply_low_risk": True, "min_occurrences": 2, "actor": "qa"},
        )
        assert eval_resp.status_code == 200

        props_resp = client.get(
            "/api/research/datahub/rsi/proposals",
            params={"tool_name": "get_stock_financials"},
        )
        assert props_resp.status_code == 200
        alias_proposals = [
            p
            for p in props_resp.json()["items"]
            if p["kind"] == "alias_mapping"
            and p["patch"].get("from_field") == "ticker"
            and p["patch"].get("to_field") == "asset"
        ]
        assert len(alias_proposals) == 1
        prop = alias_proposals[0]
        assert prop["risk_level"] == "low"
        assert prop["auto_eligible"] is True
        assert prop["status"] == "active"

        # 3. Next MCP call with the EXACT same bad arg now auto-normalizes & SUCCEEDS!
        third = _mcp_call(client, token, "get_stock_financials", bad_args, req_id=3)
        assert third["isError"] is False
        assert len(hub.calls) == 1
        assert hub.calls[0][3]["asset"] == "600519.SH"
        assert "ticker" not in hub.calls[0][3]

        norm_tel = client.get(
            "/api/research/datahub/rsi/telemetry",
            params={"tool_name": "get_stock_financials", "outcome": "normalized_ok"},
        )
        assert norm_tel.status_code == 200
        assert norm_tel.json()["count"] >= 1
        assert any(
            "rsi_alias:ticker->asset" in (ev.get("adjustments") or [])
            for ev in norm_tel.json()["items"]
        )

        # 4. Rollback disables the overlay; subsequent call with bad arg fails again!
        rb_resp = client.post(
            f"/api/research/datahub/rsi/proposals/{prop['proposal_id']}/rollback",
            headers=USER_ACTION_HEADERS,
            json={"actor": "analyst", "rationale": "verify rollback"},
        )
        assert rb_resp.status_code == 200
        rb_body = rb_resp.json()
        rb_status = rb_body.get("status") or (rb_body.get("proposal") or {}).get("status")
        assert rb_status == "rolled_back"

        # Rolling back an already rolled-back proposal conflicts (409)
        rb_again = client.post(
            f"/api/research/datahub/rsi/proposals/{prop['proposal_id']}/rollback",
            headers=USER_ACTION_HEADERS,
            json={"actor": "analyst", "rationale": "duplicate rollback"},
        )
        assert rb_again.status_code == 409

        fourth = _mcp_call(client, token, "get_stock_financials", bad_args, req_id=4)
        assert fourth["isError"] is True
        assert len(hub.calls) == 1


def test_rsi_medium_risk_drop_unknown_field_requires_approval_and_rolls_back(
    tmp_path: Path,
) -> None:
    """Medium-risk drop_unknown_field stays pending on evaluate, activates on explicit approve, and rolls back."""
    hub = _FakeDataHub()
    app, _research, _reg, token = _build_test_app(tmp_path, datahub=hub)
    extra_args = {
        "asset": "600519.SH",
        "dataset": "financial_highlights",
        "debug_trace": "trace-001",
    }

    with TestClient(app) as client:
        assert _mcp_call(client, token, "get_stock_financials", extra_args, req_id=1)["isError"]
        assert _mcp_call(client, token, "get_stock_financials", extra_args, req_id=2)["isError"]
        assert len(hub.calls) == 0

        eval_resp = client.post(
            "/api/research/datahub/rsi/evaluate",
            headers=USER_ACTION_HEADERS,
            json={"auto_apply_low_risk": True, "min_occurrences": 2, "actor": "qa"},
        )
        assert eval_resp.status_code == 200

        props = client.get(
            "/api/research/datahub/rsi/proposals",
            params={"tool_name": "get_stock_financials"},
        ).json()["items"]
        drop_proposals = [
            p
            for p in props
            if p["kind"] == "drop_unknown_field" and p["patch"].get("field") == "debug_trace"
        ]
        assert len(drop_proposals) == 1
        prop = drop_proposals[0]
        assert prop["risk_level"] == "medium"
        assert prop["auto_eligible"] is False
        assert prop["status"] in {"pending", "verified"}

        # Before approval, call STILL fails
        still_bad = _mcp_call(client, token, "get_stock_financials", extra_args, req_id=3)
        assert still_bad["isError"] is True
        assert len(hub.calls) == 0

        # Approval without X-Research-User-Action returns 403
        denied = client.post(
            f"/api/research/datahub/rsi/proposals/{prop['proposal_id']}/approve",
            json={"actor": "analyst", "rationale": "ok"},
        )
        assert denied.status_code == 403

        # Explicit approval activates drop_unknown_field overlay
        approved = client.post(
            f"/api/research/datahub/rsi/proposals/{prop['proposal_id']}/approve",
            headers=USER_ACTION_HEADERS,
            json={"actor": "analyst", "rationale": "safe telemetry trace field"},
        )
        assert approved.status_code == 200
        app_body = approved.json()
        app_status = app_body.get("status") or (app_body.get("proposal") or {}).get("status")
        assert app_status == "active"

        # Now call succeeds with debug_trace dropped
        ok_res = _mcp_call(client, token, "get_stock_financials", extra_args, req_id=4)
        assert ok_res["isError"] is False
        assert len(hub.calls) == 1
        assert "debug_trace" not in hub.calls[0][3]

        # Rollback disables drop overlay -> fails again
        rb = client.post(
            f"/api/research/datahub/rsi/proposals/{prop['proposal_id']}/rollback",
            headers=USER_ACTION_HEADERS,
            json={"actor": "analyst", "rationale": "revert drop"},
        )
        assert rb.status_code == 200

        after_rb = _mcp_call(client, token, "get_stock_financials", extra_args, req_id=5)
        assert after_rb["isError"] is True
        assert len(hub.calls) == 1


def test_rsi_reject_proposal_route(tmp_path: Path) -> None:
    hub = _FakeDataHub()
    app, _research, _reg, token = _build_test_app(tmp_path, datahub=hub)
    extra_args = {
        "asset": "600519.SH",
        "dataset": "financial_highlights",
        "scratch_flag": "yes",
    }

    with TestClient(app) as client:
        assert _mcp_call(client, token, "get_stock_financials", extra_args, req_id=1)["isError"]
        assert _mcp_call(client, token, "get_stock_financials", extra_args, req_id=2)["isError"]

        client.post(
            "/api/research/datahub/rsi/evaluate",
            headers=USER_ACTION_HEADERS,
            json={"auto_apply_low_risk": True, "min_occurrences": 2, "actor": "qa"},
        )
        props = client.get("/api/research/datahub/rsi/proposals").json()["items"]
        drop_prop = next(
            p
            for p in props
            if p["kind"] == "drop_unknown_field" and p["patch"].get("field") == "scratch_flag"
        )
        rej = client.post(
            f"/api/research/datahub/rsi/proposals/{drop_prop['proposal_id']}/reject",
            headers=USER_ACTION_HEADERS,
            json={"actor": "analyst", "rationale": "not needed"},
        )
        assert rej.status_code == 200
        rej_body = rej.json()
        rej_status = rej_body.get("status") or (rej_body.get("proposal") or {}).get("status")
        assert rej_status == "rejected"

        # Rejected proposal cannot be approved (409)
        approve_after_rej = client.post(
            f"/api/research/datahub/rsi/proposals/{drop_prop['proposal_id']}/approve",
            headers=USER_ACTION_HEADERS,
            json={"actor": "analyst", "rationale": "retry"},
        )
        assert approve_after_rej.status_code == 409


def test_contract_policy_overlay_fallback_hints_and_instruction_cap() -> None:
    @dataclass(frozen=True)
    class _Overlay:
        alias_maps: dict[str, dict[str, str]] = field(default_factory=dict)
        drop_fields: dict[str, tuple[str, ...]] = field(default_factory=dict)
        instruction_notes: dict[str, tuple[str, ...]] = field(default_factory=dict)
        fallback_hints: dict[tuple[str, str], str] = field(default_factory=dict)
        active_proposal_ids: dict[str, tuple[str, ...]] = field(default_factory=dict)
        revision: int = 1

    base_instructions = build_mcp_instructions(include_subagents=True)
    assert get_rsi_overlay_snapshot() is None

    overlay = _Overlay(
        alias_maps={"search_assets": {"ticker": "query"}},
        drop_fields={"search_assets": ("trace_id",)},
        instruction_notes={
            "get_index_quote": (
                "RSI note A: avoid passing raw ticker for quote.",
                "RSI note A: avoid passing raw ticker for quote.",  # duplicate
            ),
            "get_stock_financials": tuple(f"RSI long note {i}: " + ("x" * 140) for i in range(6)),
        },
        fallback_hints={
            ("get_stock_quote", "custom_err"): "工具级 RSI 降级建议。",
            ("*", "global_err"): "全局 RSI 降级建议。",
        },
        active_proposal_ids={"search_assets": ("prop-a",)},
    )
    register_rsi_overlay_provider(lambda: overlay)
    assert get_rsi_overlay_snapshot() is overlay

    cleaned, applied = prepare_business_tool_arguments(
        "search_assets",
        {"ticker": "茅台", "trace_id": "t-1"},
    )
    assert cleaned == {"query": "茅台"}
    assert "rsi_alias:ticker->query" in applied
    assert "rsi_drop:trace_id" in applied

    # Does not overwrite target key if already set
    preserved, applied2 = prepare_business_tool_arguments(
        "search_assets",
        {"ticker": "旧值", "query": "贵州茅台"},
    )
    assert preserved["query"] == "贵州茅台"
    assert "rsi_alias:ticker->query" not in applied2

    # Fallback hints: tool-specific then wildcard
    assert (
        build_fallback_guidance("custom_err", "boom", "get_stock_quote") == "工具级 RSI 降级建议。"
    )
    assert build_fallback_guidance("global_err", "boom", "get_stock_kline") == "全局 RSI 降级建议。"

    # Instructions addendum is deduplicated and strictly <= 600 chars
    enriched = build_mcp_instructions(include_subagents=True)
    assert enriched.startswith(base_instructions)
    assert "RSI note A: avoid passing raw ticker for quote." in enriched
    assert enriched.count("RSI note A: avoid passing raw ticker for quote.") == 1
    assert len(enriched) - len(base_instructions) <= 600


@pytest.mark.asyncio
async def test_harness_facade_execute_tool_normalizes_and_records_rsi_telemetry() -> None:
    recorded_events: list[dict[str, Any]] = []
    submitted_queries: list[tuple[str, dict[str, Any]]] = []

    class _FakeRsi:
        def record_invocation(self, **kwargs: Any) -> None:
            recorded_events.append(kwargs)

        def maybe_auto_evaluate(self, tool_name: str) -> bool:
            return False

    class _FakeBackend:
        def __init__(self) -> None:
            self.datahub_rsi = _FakeRsi()

        async def task_query(
            self,
            record: TokenRecord,
            tool_name: str,
            arguments: dict[str, Any],
        ) -> dict[str, Any]:
            submitted_queries.append((tool_name, dict(arguments)))
            return {"status": "completed", "provider": "akshare", "row_count": 3}

    harness = object.__new__(HarnessMCP)
    harness.datahub = _FakeBackend()  # type: ignore[assignment]
    record = TokenRecord(
        grant_id="grant-1",
        user_id="user-1",
        client_id="rwb-harness-pat",
        issuer="http://127.0.0.1:8088",
        resource="http://127.0.0.1:8088/mcp/harness",
        scopes=(SCOPE, CONFIGURED_DATA_SCOPE),
        expires_at=9999999999.0,
    )

    result = await harness._call_tool(
        record,
        "rwb_datahub_execute_tool",
        {
            "tool_name": "get_stock_quote",
            "arguments": {"asset": "TSLA.US", "fields": ["price"]},
        },
    )
    assert result["row_count"] == 3
    assert len(submitted_queries) == 1
    assert submitted_queries[0] == (
        "get_stock_quote",
        {"assets": ["TSLA.US"], "view": "tencent_overseas"},
    )
    assert len(recorded_events) == 1
    assert recorded_events[0]["tool_name"] == "get_stock_quote"
    assert recorded_events[0]["outcome"] == "normalized_ok"
    assert "alias_asset_to_assets" in recorded_events[0]["adjustments"]
    assert json.dumps(recorded_events[0], ensure_ascii=False)

    # Direct named tool path (`if name in TASKS:`) must share identical normalization & telemetry
    direct_result = await harness._call_tool(
        record,
        "get_stock_quote",
        {"asset": "00700.HK", "fields": ["price"]},
    )
    assert direct_result["row_count"] == 3
    assert len(submitted_queries) == 2
    assert submitted_queries[1] == (
        "get_stock_quote",
        {"assets": ["00700.HK"], "view": "tencent_overseas"},
    )
    assert len(recorded_events) == 2
    assert recorded_events[1]["tool_name"] == "get_stock_quote"
    assert recorded_events[1]["outcome"] == "normalized_ok"
    assert "alias_asset_to_assets" in recorded_events[1]["adjustments"]
