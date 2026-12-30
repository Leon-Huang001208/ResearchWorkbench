"""Offline tests for FinGPT V2-M1: quality warnings, source purification, interleaved timeline, skills & context."""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.fingpt_harness.adapters.base import AdapterContext, HarnessAdapter
from app.research_web.fingpt_harness.events import (
    AdapterEvent,
    compute_quality_summary,
    deduplicate_sources,
    empty_ledger,
    normalize_harness_display_name,
    unwrap_mcp_error_message,
    upsert_step,
)
from app.research_web.fingpt_harness.exporters import build_export_context
from app.research_web.fingpt_harness.orchestrator import (
    FinGPTHarnessOrchestrator,
    build_mode_instructions,
)
from app.research_web.fingpt_harness.routes import create_router
from app.research_web.store import Store


class _FakeRegistry:
    def list_harnesses(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "builtin-codex",
                "name": "Codex CLI",
                "enabled": True,
                "ready": True,
                "available": True,
                "default_model": "ds/flash-fast",
                "effective_model": "ds/flash-fast",
                "effective_reasoning_effort": "medium",
                "models": ["ds/flash-fast"],
                "adapter_type": "codex",
                "transport": "cli",
                "preferred_transport": "cli",
                "effective_transport": "cli",
            },
            {
                "id": "builtin-agy",
                "name": "Antigravity (agy)",
                "enabled": True,
                "ready": True,
                "available": True,
                "default_model": "gemini-3-flash",
                "effective_model": "gemini-3-flash",
                "models": ["gemini-3-flash"],
                "adapter_type": "antigravity",
                "transport": "cli",
                "preferred_transport": "cli",
                "effective_transport": "cli",
            },
        ]

    def get_harness(self, harness_id: str) -> dict[str, Any] | None:
        return next((h for h in self.list_harnesses() if h["id"] == harness_id), None)


class _FakeCapabilities:
    def __init__(self) -> None:
        self._rows: dict[str, dict[str, Any]] = {
            "seth-klarman-perspective": {
                "id": "seth-klarman-perspective",
                "kind": "skill",
                "name": "赛思·克拉曼视角",
                "description": "以安全边际与永久资本损失规避为核心的投资分析框架",
                "category": "investor-perspective",
                "institute_group": "masters",
                "institute_group_name": "投资大师",
                "enabled": True,
                "version": 1,
                "versions": {
                    "1": {
                        "instructions": "始终先评估下行风险、安全边际与现金期权价值，再判断买入价格。",
                        "files": [
                            {
                                "path": "references/checklist.md",
                                "content": "# 安全边际核验清单\n- 净现金占比\n- 资产重置成本\n",
                            },
                            {
                                "path": "../outside_escape.txt",
                                "content": "MUST_BE_REJECTED",
                            },
                        ],
                    }
                },
            },
            "company-research": {
                "id": "company-research",
                "kind": "skill",
                "name": "公司深度研究",
                "description": "多口径财报与竞争格局核验框架",
                "category": "methodology",
                "institute_group": "methods",
                "institute_group_name": "投研方法",
                "enabled": True,
                "version": 1,
                "versions": {
                    "1": {
                        "instructions": "核对过去三年毛利率、ROE 与经营性现金流。",
                        "files": [],
                    }
                },
            },
        }

    def list(self, kind: str = "skill") -> dict[str, Any]:
        return {
            "items": [
                {
                    "id": r["id"],
                    "kind": r["kind"],
                    "name": r["name"],
                    "description": r["description"],
                    "category": r["category"],
                    "institute_group": r["institute_group"],
                    "institute_group_name": r["institute_group_name"],
                    "enabled": r["enabled"],
                    "version": r["version"],
                }
                for r in self._rows.values()
                if r["kind"] == kind
            ]
        }

    def row(self, cid: str) -> dict[str, Any]:
        if cid not in self._rows:
            raise KeyError(cid)
        return self._rows[cid]


class _ScriptedTimelineAdapter(HarnessAdapter):
    adapter_type = "codex"
    supports_native_resume = True

    def __init__(self, events: list[AdapterEvent], captured: list[AdapterContext]) -> None:
        self._events = events
        self._captured = captured

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        self._captured.append(ctx)
        for ev in self._events:
            yield ev

    async def stop(self, *, grace_seconds: float = 2.0) -> None:
        return None


def test_quality_warnings_unwrap_mcp_dict_and_purify_historical_sources() -> None:
    # 1. Raw truncated Python dict repr from MCP CallToolResult -> clean Chinese reason
    raw_truncated = (
        "{'content': [{'type': 'text', 'text': "
        '\'{"error": {"code": "quiet_hours", "message": "数据源处于静默时段"}}\'}], '
        "'structured_"
    )
    assert unwrap_mcp_error_message(raw_truncated) == "数据源处于静默时段"

    # 2. compute_quality_summary groups deduplicated friendly Chinese names with zero dict leaks
    ledger = empty_ledger()
    tid = "t-q1"
    upsert_step(
        ledger,
        step_id="s1",
        turn_id=tid,
        kind="tool_call",
        title="rwb_datahub_execute_tool",
        tool_name="rwb_datahub_execute_tool",
        arguments={"tool_name": "get_consensus_estimates", "arguments": {"symbol": "300308.SZ"}},
        status="failed",
        result_summary=raw_truncated,
    )
    upsert_step(
        ledger,
        step_id="s2",
        turn_id=tid,
        kind="tool_call",
        title="search_research_reports",
        tool_name="mcp__rwb-datahub__search_research_reports",
        status="failed",
        result_summary=raw_truncated,
    )
    # Meta/discovery failed call should not pollute quality gaps
    upsert_step(
        ledger,
        step_id="s3",
        turn_id=tid,
        kind="tool_call",
        title="rwb_datahub_browse_domains",
        tool_name="rwb_datahub_browse_domains",
        status="failed",
        result_summary="ignored meta error",
    )
    # Local shell/exec/bash subcommand failures must NOT pollute data-gap warnings
    upsert_step(
        ledger,
        step_id="s4",
        turn_id=tid,
        kind="tool_call",
        title="shell",
        tool_name="shell",
        arguments={"command": "/usr/bin/qlmanage -t -s 800 chart.svg"},
        status="failed",
        result_summary="/usr/bin/qlmanage: exit code 1",
    )
    upsert_step(
        ledger,
        step_id="s5",
        turn_id=tid,
        kind="tool_call",
        title="bash",
        tool_name="bash",
        arguments={"command": "python3 -c 'print(PE median)'"},
        status="failed",
        result_summary="PE median stderr noise",
    )
    upsert_step(
        ledger,
        step_id="s6",
        turn_id=tid,
        kind="tool_call",
        title="exec_command",
        tool_name="exec_command",
        status="failed",
        result_summary="command failed",
    )

    # Historical ledger containing meta/discovery tools and error records in sources
    ledger["sources"] = [
        {
            "id": "S1",
            "source_kind": "datahub",
            "title": "DataHub · rwb_datahub_browse_domains",
            "dataset_id": "rwb_datahub_browse_domains:t1",
            "provider": "DataHub",
        },
        {
            "id": "S2",
            "source_kind": "datahub",
            "title": "list_mcp_resources",
            "tool_name": "list_mcp_resources",
            "provider": "DataHub",
        },
        {
            "id": "S3",
            "source_kind": "datahub",
            "title": "get_skill_guide",
            "tool_name": "get_skill_guide",
            "provider": "Skills",
        },
        {
            "id": "S4",
            "source_kind": "datahub",
            "title": "失败记录",
            "excerpt": "{'content': [{'type': 'text', 'text': '{\"error\": {\"code\": \"quiet_hours\"}}'}], 'isError': True}",
            "provider": "DataHub",
        },
        {
            "id": "S5",
            "source_kind": "datahub",
            "title": "中际旭创 2026Q3 财务快照",
            "dataset_id": "ds_300308_q3",
            "provider": "DataHub",
        },
    ]

    purified = deduplicate_sources(ledger["sources"])
    assert [s["id"] for s in purified] == ["S5"]

    qs = compute_quality_summary(ledger, [])
    assert qs["datahub_count"] == 1
    assert qs["source_count"] == 1
    assert len(qs["gaps"]) == 1
    assert qs["gaps"][0] == "一致预期、研报检索（数据源处于静默时段）"
    assert "{'content'" not in qs["gaps"][0]


@pytest.mark.asyncio
async def test_interleaved_timeline_narration_separation_skill_pinning_and_assets(
    tmp_path: Path,
) -> None:
    captured_ctxs: list[AdapterContext] = []
    scripted_events = [
        AdapterEvent(
            "narration", {"id": "n1", "text": "我先检索中际旭创资产代码并拉取最新财务口径。"}
        ),
        AdapterEvent(
            "tool_call",
            {
                "call_id": "c1",
                "tool_name": "rwb_datahub_execute_tool",
                "arguments": {"tool_name": "search_assets", "arguments": {"query": "中际旭创"}},
            },
        ),
        AdapterEvent(
            "tool_result",
            {
                "call_id": "c1",
                "tool_name": "rwb_datahub_execute_tool",
                "arguments": {"tool_name": "search_assets", "arguments": {"query": "中际旭创"}},
                "result": {"dataset_id": "ds_search_300308", "title": "标的检索 · 中际旭创"},
                "duration_ms": 180,
            },
        ),
        # Meta tool call must NOT pollute sources
        AdapterEvent(
            "tool_result",
            {
                "call_id": "c2",
                "tool_name": "rwb_datahub_browse_domains",
                "result": {"dataset_id": "rwb_datahub_browse_domains:x", "domains": ["stock_data"]},
                "duration_ms": 40,
            },
        ),
        # Auto-discovered Skill invocation must resolve real skill name & appear in timeline + mounted_capabilities
        AdapterEvent(
            "tool_result",
            {
                "call_id": "c3",
                "tool_name": "get_skill_guide",
                "arguments": {"skill_id": "company-research"},
                "result": {"id": "company-research", "name": "公司深度研究"},
                "duration_ms": 25,
            },
        ),
        AdapterEvent("compaction", {"summary": "上下文已压缩，保留关键数据与结论"}),
        AdapterEvent(
            "narration", {"id": "n2", "text": "核心财务数据核验完成，开始整理最终研究报告。"}
        ),
        AdapterEvent("answer_delta", {"text": "# 中际旭创估值与安全边际分析\n\n核心结论明确。"}),
        AdapterEvent("answer_final", {"text": "# 中际旭创估值与安全边际分析\n\n核心结论明确。"}),
    ]

    research_stub = SimpleNamespace(
        capabilities=_FakeCapabilities(),
        knowledge=SimpleNamespace(status=lambda: {"enabled": True, "configured": True}),
    )
    store = Store(tmp_path / "sessions_v2")
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        research_service=research_stub,
        adapter_factory=lambda _spec: _ScriptedTimelineAdapter(scripted_events, captured_ctxs),
    )

    app = FastAPI()
    app.state.research = SimpleNamespace(
        store=store,
        fingpt_harness=orch,
        capabilities=research_stub.capabilities,
        knowledge=research_stub.knowledge,
        service_only=False,
    )
    app.include_router(create_router(lambda _req: orch))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. GET /skills picker route returns skills with asset_count & filters cleanly
        r_skills = await client.get("/api/research/fingpt-harness/skills", params={"q": "克拉曼"})
        assert r_skills.status_code == 200
        sk_items = r_skills.json()["items"]
        assert len(sk_items) == 1
        assert sk_items[0]["id"] == "seth-klarman-perspective"
        assert sk_items[0]["name"] == "赛思·克拉曼视角"
        assert sk_items[0]["asset_count"] == 2  # checklist.md + rejected path count in raw manifest

        # 2. Create session with pinned_skills + as_of
        r_create = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={
                "harness_id": "builtin-codex",
                "model": "ds/flash-fast",
                "mode": "deep",
                "as_of": "2025-12-31",
                "pinned_skills": ["seth-klarman-perspective"],
            },
        )
        assert r_create.status_code == 201, r_create.text
        created = r_create.json()
        sid = created["id"]
        assert created["as_of"] == "2025-12-31"
        assert created["mounted_capabilities"]["pinned_skills"] == [
            {"id": "seth-klarman-perspective", "name": "赛思·克拉曼视角"}
        ]
        assert any(
            m["id"] == "knowledge" and m["enabled"] is True
            for m in created["mounted_capabilities"]["mcp_modules"]
        )

        # 3. Run turn -> verify skill instructions + safe companion asset mapping (traversal rejected)
        r_turn = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "分析中际旭创 300308.SZ 的安全边际"},
        )
        assert r_turn.status_code == 202, r_turn.text
        turn_id = r_turn.json()["turn_id"]

        for _ in range(50):
            if not orch.has_active_turn(sid):
                break
            await asyncio.sleep(0.02)

        assert len(captured_ctxs) == 1
        sys_inst = captured_ctxs[0].system_instructions
        assert "始终先评估下行风险、安全边际" in sys_inst
        assert "references/skills/seth-klarman-perspective/references/checklist.md" in sys_inst
        assert "禁止在报告末尾重复罗列" in sys_inst
        assert "一边执行、一边说明" in sys_inst

        # Safe companion file copied inside workspace; traversal path rejected
        ws = orch._workspace(sid)
        copied = (
            ws.root
            / "references"
            / "skills"
            / "seth-klarman-perspective"
            / "references"
            / "checklist.md"
        )
        assert copied.is_file()
        assert "安全边际核验清单" in copied.read_text(encoding="utf-8")
        assert not (ws.root / "references" / "skills" / "outside_escape.txt").exists()

        # 4. Inspect projected SessionDetail: timeline order, narration separation, unwrapped tool & skill names, source purification
        detail = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        turn = detail["turns"][0]
        assert turn["turn_id"] == turn_id
        tl = turn["timeline"]
        tl_types = [item["type"] for item in tl]
        assert "narration" in tl_types
        assert "action" in tl_types
        assert "system_milestone" in tl_types
        assert tl[-1]["type"] == "final_answer"

        # Narration must NOT leak into final assistant message
        assistant_text = [m for m in detail["messages"] if m["role"] == "assistant"][-1]["text"]
        assert "我先检索中际旭创资产代码" not in assistant_text
        assert "中际旭创估值与安全边际分析" in assistant_text

        # Unwrapped rwb_datahub_execute_tool -> search_assets
        search_items = [item for item in tl if item.get("inner_tool_name") == "search_assets"]
        assert len(search_items) == 1
        assert search_items[0]["tool_name"] == "search_assets"
        assert "中际旭创" in search_items[0]["summary"]

        # Skill invocations carry real skill_id & skill_name
        skill_items = [item for item in tl if item.get("kind") == "skill"]
        skill_ids_seen = {item["skill_id"] for item in skill_items}
        assert {"seth-klarman-perspective", "company-research"}.issubset(skill_ids_seen)

        # Sources purified (search_assets kept; browse_domains & get_skill_guide excluded)
        source_titles = [s["title"] for s in detail["sources"]]
        assert "标的检索 · 中际旭创" in source_titles
        assert not any("browse_domains" in t for t in source_titles)
        assert not any("get_skill_guide" in t for t in source_titles)

        # mounted_capabilities reflects both explicit pinned + auto-discovered skills
        active_skill_map = {s["id"]: s for s in detail["mounted_capabilities"]["active_skills"]}
        assert active_skill_map["seth-klarman-perspective"]["pinned"] is True
        assert active_skill_map["seth-klarman-perspective"]["source"] == "explicit"
        assert active_skill_map["company-research"]["source"] == "auto"

        # 5. PATCH /sessions/{sid}/context updates pinned_skills & clears as_of
        r_ctx = await client.patch(
            f"/api/research/fingpt-harness/sessions/{sid}/context",
            json={"pinned_skills": [], "clear_as_of": True},
        )
        assert r_ctx.status_code == 200
        ctx_body = r_ctx.json()
        assert ctx_body["as_of"] is None
        assert ctx_body["mounted_capabilities"]["pinned_skills"] == []
        assert ctx_body["mounted_capabilities"]["as_of"] is None

    await orch.close()


def test_brand_cleanup_system_contract_security_and_openapi(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    assert normalize_harness_display_name("Antigravity (agy)") == "Antigravity"
    assert normalize_harness_display_name("DeepSeek Harness (dsh)") == "DeepSeek Harness"
    assert normalize_harness_display_name("我的自定义底座 (dsh)") == "我的自定义底座 (dsh)"

    instructions = build_mode_instructions("agent", workspace_dir=tmp_path, as_of="2025-12-31")
    assert "rwb-datahub" in instructions
    assert "search_assets" in instructions
    assert "rwb_datahub_execute_tool" in instructions
    assert "2025-12-31" in instructions
    assert "禁止在报告末尾重复罗列" in instructions

    # Exporter cleans legacy '(agy)' display label on cover metadata
    store = Store(tmp_path / "sessions_brand")
    orch = FinGPTHarnessOrchestrator(store, harness_registry=_FakeRegistry())
    created = orch.create_session(harness_id="builtin-agy", model="gemini-3-flash", mode="quick")
    sid = created["id"]
    assert created["harness_name"] == "Antigravity"
    # Simulate legacy persisted row still containing "(agy)"
    store.data["sessions"][sid]["harness_name"] = "Antigravity (agy)"
    ctx = build_export_context(orch, sid, markdown="# 报告\n\n正文。")
    assert ctx.harness_name == "Antigravity"

    # Security 403 fail-closed & OpenAPI parameter descriptions on new V2-M1 routes
    app = FastAPI()
    app.state.research = SimpleNamespace(store=store, fingpt_harness=orch, service_only=False)
    app.include_router(create_router(lambda _req: orch))
    client = TestClient(app)

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
    assert client.get("/api/research/fingpt-harness/skills").status_code == 403
    assert (
        client.patch(
            f"/api/research/fingpt-harness/sessions/{sid}/context",
            json={"pinned_skills": []},
        ).status_code
        == 403
    )

    schema = app.openapi()
    for path_str, ops in schema.get("paths", {}).items():
        for method, spec in ops.items():
            for param in spec.get("parameters", []):
                assert str(
                    param.get("description") or ""
                ).strip(), f"Missing OpenAPI description on {method.upper()} {path_str} param {param.get('name')}"


def test_mcp_bridge_normalizes_cross_market_args_and_preserves_error_details() -> None:
    import json
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from app.research_web.datahub.contract_policy import (
        ContractViolationError,
        prepare_business_tool_arguments,
        validate_business_tool_arguments,
    )
    from app.research_web.fingpt_harness.mcp_bridge import (
        MCPToolError,
        _validate_business_tool_args,
    )

    # 1. get_intel_feed strips .SH/.SZ/.BJ suffix so 6-digit regex passes
    intel_args = {"feed": "news", "code": "603986.SH", "query": "兆易创新", "limit": 12}
    intel_norm, applied = prepare_business_tool_arguments("get_intel_feed", intel_args)
    assert "strip_intel_code_suffix" in applied
    assert intel_norm["code"] == "603986"
    validate_business_tool_arguments("get_intel_feed", intel_norm)

    # 2. get_stock_kline overseas normalizes adjustment=none, drops redundant begin_date/count,
    #    and clamps end_date == market local today to yesterday
    us_today = datetime.now(ZoneInfo("America/New_York")).date()
    us_start = (us_today - timedelta(days=10)).isoformat()
    us_args = {
        "windcode": "MU.US",
        "view": "history",
        "frequency": "daily",
        "adjustment": "qfq",
        "start_date": us_start,
        "begin_date": us_start,
        "end_date": us_today.isoformat(),
        "count": 80,
    }
    us_norm, us_applied = prepare_business_tool_arguments("get_stock_kline", us_args)
    assert "overseas_adjustment_none" in us_applied
    assert "drop_redundant_begin_date" in us_applied
    assert "drop_history_count" in us_applied
    assert "clamp_market_today_end_date" in us_applied
    assert us_norm["adjustment"] == "none"
    assert "begin_date" not in us_norm
    assert "count" not in us_norm
    assert us_norm["end_date"] == (us_today - timedelta(days=1)).isoformat()
    validate_business_tool_arguments("get_stock_kline", us_norm)

    # 3. get_index_kline appends .SH/.SZ/.BJ for bare supported CN indexes; unsupported 980017 returns actionable hint
    idx_args = {
        "index": "000300",
        "start_date": "2026-06-01",
        "end_date": "2026-06-05",
        "frequency": "daily",
    }
    idx_norm, idx_applied = prepare_business_tool_arguments("get_index_kline", idx_args)
    assert "append_index_sh_suffix" in idx_applied
    assert idx_norm["index"] == "000300.SH"
    validate_business_tool_arguments("get_index_kline", idx_norm)

    with pytest.raises(ContractViolationError) as exc_idx:
        validate_business_tool_arguments(
            "get_index_kline",
            {"index": "980017", "start_date": "2026-06-01", "end_date": "2026-06-05"},
        )
    assert "980xxx" in exc_idx.value.message

    # 4. get_stock_financials CN cash_flow with integer periods explains single-element list requirement
    with pytest.raises(MCPToolError) as exc_fin:
        _validate_business_tool_args(
            "get_stock_financials",
            {"windcode": "603986.SH", "dataset": "cash_flow", "period": "quarter", "periods": 7},
        )
    assert "单元素报告期列表" in str(exc_fin.value)

    # 5. unwrap_mcp_error_message preserves real validation details instead of swallowing into generic 9-char label
    raw_err = json.dumps(
        {
            "error": {
                "code": "invalid_tool_arguments",
                "message": str(exc_fin.value),
            }
        },
        ensure_ascii=False,
    )
    unwrapped = unwrap_mcp_error_message(raw_err)
    assert "单元素报告期列表" in unwrapped
    assert unwrapped != "工具参数不完整或无效"

    # Truncated CallToolResult repr also preserves detailed message
    truncated_repr = (
        "{'content': [{'type': 'text', 'text': "
        '\'{"error": {"code": "invalid_tool_arguments", "message": "工具 get_stock_financials 参数校验失败：A 股 cash_flow 必须传单元素报告期列表"}}\'}], '
        "'structured_"
    )
    assert "单元素报告期列表" in unwrap_mcp_error_message(truncated_repr)
