"""Offline tests for FinGPT V2-M2: focus_selection, todo.md/ai_note_groups, chart preview, grouped sources, resume, and completion notifications."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI
from fastapi.testclient import TestClient

from app.research_web.fingpt_harness import linkages as linkages_mod
from app.research_web.fingpt_harness.adapters.base import AdapterContext, HarnessAdapter
from app.research_web.fingpt_harness.events import (
    AdapterEvent,
    append_source,
    deduplicate_sources,
    empty_ledger,
)
from app.research_web.fingpt_harness.notes import parse_todo_markdown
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
                "id": "builtin-claude",
                "name": "Claude Code",
                "enabled": True,
                "ready": True,
                "available": True,
                "default_model": "claude-sonnet-4",
                "effective_model": "claude-sonnet-4",
                "effective_reasoning_effort": "high",
                "models": ["claude-sonnet-4"],
                "adapter_type": "claude_code",
                "transport": "cli",
                "preferred_transport": "cli",
                "effective_transport": "cli",
            },
        ]

    def get_harness(self, harness_id: str) -> dict[str, Any] | None:
        return next((h for h in self.list_harnesses() if h["id"] == harness_id), None)


class _ScriptedAdapter(HarnessAdapter):
    adapter_type = "codex"
    supports_native_resume = True

    def __init__(
        self,
        events_queue: list[list[AdapterEvent]],
        captured: list[AdapterContext],
    ) -> None:
        self._events_queue = events_queue
        self._captured = captured

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        self._captured.append(ctx)
        script = self._events_queue.pop(0) if self._events_queue else []
        for ev in script:
            yield ev

    async def stop(self, *, grace_seconds: float = 2.0) -> None:
        return None


def _parse_sse_events(raw_text: str) -> list[tuple[int | None, str, dict[str, Any]]]:
    parsed: list[tuple[int | None, str, dict[str, Any]]] = []
    for block in raw_text.strip().split("\n\n"):
        if not block.strip() or block.startswith(":"):
            continue
        ev_id: int | None = None
        ev_name = "message"
        data_lines: list[str] = []
        for line in block.splitlines():
            if line.startswith("id: "):
                ev_id = int(line[4:].strip())
            elif line.startswith("event: "):
                ev_name = line[7:].strip()
            elif line.startswith("data: "):
                data_lines.append(line[6:])
        if data_lines:
            parsed.append((ev_id, ev_name, json.loads("\n".join(data_lines))))
    return parsed


def test_source_grouping_metadata_and_todo_markdown_parser() -> None:
    ledger = empty_ledger()
    append_source(
        ledger,
        turn_id="t1",
        source_kind="datahub",
        title="中际旭创 2026-10-28 财务快照",
        provider="tinysoft",
        dataset_id="get_stock_financials:300308.SZ",
        as_of="2026-10-28",
    )
    append_source(
        ledger,
        turn_id="t1",
        source_kind="web",
        title="光模块景气度跟踪（2026-11-05）",
        provider="finance.sina.com.cn",
        url="https://finance.sina.com.cn/stock/2026-11-05/doc-123.shtml",
        accessed_at="2026-12-25T09:00:00+00:00",
    )
    append_source(
        ledger,
        turn_id="t1",
        source_kind="web",
        title="知丘深度复盘：算力产业链",
        provider="mp.weixin.qq.com",
        url="https://mp.weixin.qq.com/s/zhiqiu-demo",
        accessed_at="2026-12-20T08:00:00+00:00",
    )
    # Historical ledger entry missing AlphaEngine fields
    ledger["sources"].append(
        {
            "id": "S4",
            "source_kind": "web",
            "title": "东方财富快讯",
            "provider": "eastmoney",
            "url": "https://quote.eastmoney.com/sz300308.html",
            "accessed_at": "2026-12-22T12:00:00+00:00",
        }
    )

    projected = deduplicate_sources(ledger["sources"])
    by_id = {s["id"]: s for s in projected}

    assert by_id["S1"]["institution"] == "天软"
    assert by_id["S1"]["source_date"] == "2026-10-28"
    assert by_id["S1"]["query_group"] == "财务报表"

    assert by_id["S2"]["institution"] == "新浪财经"
    assert by_id["S2"]["source_date"] == "2026-11-05"
    assert "新浪财经" in by_id["S2"]["query_group"]

    assert by_id["S3"]["institution"] == "知丘公众号"
    assert by_id["S3"]["source_date"] == "2026-12-20"

    assert by_id["S4"]["institution"] == "东方财富"
    assert by_id["S4"]["source_date"] == "2026-12-22"

    # Markdown todo parser with nested items & section groups
    todo_md = """# 研究计划
## 财务与盈利质量
- [x] 拉取近三年毛利率与 ROE
  - [x] 核对非经常性损益
- [ ] 对比可比公司估值倍数
## 行业竞争格局
- [ ] 验证 1.6T 光模块出货节奏
"""
    parsed = parse_todo_markdown(todo_md, path="artifacts/todo.md")
    assert parsed["path"] == "artifacts/todo.md"
    assert parsed["total"] == 4
    assert parsed["completed"] == 2
    assert parsed["items"][1]["level"] == 1
    assert parsed["items"][1]["checked"] is True
    assert parsed["items"][1]["group"] == "财务与盈利质量"
    assert parsed["items"][3]["group"] == "行业竞争格局"
    assert parsed["items"][3]["checked"] is False


@pytest.mark.asyncio
async def test_focus_selection_todo_note_groups_chart_preview_and_checkpoint_resume(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "sessions")
    captured: list[AdapterContext] = []
    scripts: list[list[AdapterEvent]] = [
        # Turn 1: initial run that produces a DataHub tool call + fails midway
        [
            AdapterEvent(
                kind="plan",
                data={
                    "items": [
                        {"id": "p1", "title": "财务与盈利质量", "status": "completed"},
                        {"id": "p2", "title": "行业竞争格局", "status": "in_progress"},
                    ]
                },
            ),
            AdapterEvent(
                kind="tool_result",
                data={
                    "call_id": "c-fin",
                    "tool_name": "mcp__rwb-datahub__get_stock_financials",
                    "arguments": {"symbol": "300308.SZ"},
                    "status": "completed",
                    "result": {
                        "dataset_id": "ds_300308_fin",
                        "title": "中际旭创 2026Q3 财报",
                        "provider": "tinysoft",
                        "as_of": "2026-10-30",
                    },
                },
            ),
            AdapterEvent(kind="error", data={"message": "上游流式连接超时"}),
        ],
        # Turn 2: resumed via POST /resume (switched to builtin-claude)
        [
            AdapterEvent(kind="narration", data={"text": "已从断点接管，继续核验行业竞争格局。"}),
            AdapterEvent(
                kind="answer_final",
                data={"text": "## 3.2 估值对比\n中际旭创当前动态 PE 处于近三年中枢偏下区间 [S1]。"},
            ),
        ],
        # Turn 3: partial follow-up with focus_selection on POST /turns
        [
            AdapterEvent(
                kind="answer_final",
                data={"text": "针对 3.2 估值对比段的局部修订：补充 2027E 盈利增速敏感性测算。"},
            ),
        ],
    ]

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _ScriptedAdapter(scripts, captured),
    )

    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))

    # Agent mode instructions must include todo.md, subtask notes, and chart.json guidance
    agent_inst = build_mode_instructions("agent", workspace_dir=tmp_path)
    assert "artifacts/todo.md" in agent_inst
    assert "artifacts/*.chart.json" in agent_inst

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Create session
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "agent", "title": "中际旭创 V2-M2 测试"},
        )
        assert created.status_code == 201
        sid = created.json()["id"]

        # Populate workspace with todo.md, subtask note, python script, CSV, and interactive .chart.json
        ws_root = store.directory(sid) / "workspace" / "artifacts"
        ws_root.mkdir(parents=True, exist_ok=True)
        (ws_root / "todo.md").write_text(
            "## 财务与盈利质量\n- [x] 拉取三季报核心指标\n## 行业竞争格局\n- [ ] 核对海外客户资本开支\n",
            encoding="utf-8",
        )
        (ws_root / "note_financials.md").write_text(
            "# 财务与盈利质量分析\n毛利率维持高位 [S1]。\n",
            encoding="utf-8",
        )
        (ws_root / "pe_data.csv").write_text(
            "quarter,pe\n2025Q4,24.5\n2026Q3,21.2\n", encoding="utf-8"
        )
        (ws_root / "plot_pe.py").write_text(
            'data = "pe_data.csv"\nout = "artifacts/pe_trend.chart.json"\n',
            encoding="utf-8",
        )
        chart_obj = {
            "version": 1,
            "type": "line",
            "title": "中际旭创动态 PE 走势",
            "x_axis": {"label": "季度", "categories": ["2025Q4", "2026Q3"]},
            "y_axis": {"label": "PE", "unit": "倍"},
            "series": [{"name": "动态PE", "data": [24.5, 21.2], "axis": "left", "unit": "倍"}],
            "source_note": "数据来源：天软 DataHub",
        }
        (ws_root / "pe_trend.chart.json").write_text(
            json.dumps(chart_obj, ensure_ascii=False), encoding="utf-8"
        )

        # Turn 1 (fails midway)
        t1 = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "深度研究 300308.SZ"},
        )
        assert t1.status_code == 202
        for _ in range(100):
            if sid not in orch._active_turns:
                break
            await asyncio.sleep(0.02)

        detail1 = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        assert detail1["status"] == "failed"
        assert detail1["notify_on_complete"] is False
        assert detail1["notify_channel_ids"] == []
        # todo_progress & ai_note_groups projected
        assert detail1["todo_progress"]["total"] == 2
        assert detail1["todo_progress"]["completed"] == 1
        assert len(detail1["ai_note_groups"]) == 2
        fin_grp = detail1["ai_note_groups"][0]
        assert fin_grp["title"] == "财务与盈利质量"
        assert any(n["name"] == "note_financials.md" for n in fin_grp["notes"])
        assert any(n["name"] == "todo.md" for n in fin_grp["notes"])
        # Backwards-compatible ai_notes preserved
        assert any(n["title"] == "note_financials.md" for n in detail1["ai_notes"])
        # Source enriched with query_group + institution + source_date
        assert detail1["sources"][0]["institution"] == "天软"
        assert detail1["sources"][0]["source_date"] == "2026-10-30"
        assert "300308.SZ" in detail1["sources"][0]["query_group"]
        # Chart file tagged + lineage linked + safe preview parsed
        chart_art = next(
            f for f in detail1["artifact_files"] if f["path"] == "artifacts/pe_trend.chart.json"
        )
        assert chart_art["kind"] == "chart"
        assert chart_art["preview_kind"] == "chart_json"
        assert chart_art["lineage"]["script_path"] == "artifacts/plot_pe.py"
        assert "artifacts/pe_data.csv" in chart_art["lineage"]["data_paths"]

        preview_res = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/artifacts/pe_trend.chart.json/preview"
        )
        assert preview_res.status_code == 200
        preview_body = preview_res.json()
        assert preview_body["kind"] == "chart"
        assert preview_body["preview_kind"] == "chart_json"
        assert preview_body["chart_spec"]["title"] == "中际旭创动态 PE 走势"

        meta_res = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/artifacts/pe_trend.chart.json?meta=1"
        )
        assert meta_res.status_code == 200
        assert meta_res.json()["preview_kind"] == "chart_json"
        assert meta_res.json()["chart_spec"]["type"] == "line"

        # Checkpoint resume switching harness to builtin-claude over SSE
        resume_res = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/resume",
            json={
                "harness_id": "builtin-claude",
                "model": "claude-sonnet-4",
                "instruction": "重点补齐海外客户资本开支测算",
            },
        )
        assert resume_res.status_code == 200
        assert "text/event-stream" in resume_res.headers["content-type"]
        sse_events = _parse_sse_events(resume_res.text)
        seqs = [ev_id for ev_id, _, _ in sse_events if ev_id is not None]
        assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)
        assert any(
            name == "done" and data.get("status") == "completed" for _, name, data in sse_events
        )

        # Verify checkpoint handoff prompt carried completed steps, sources, files, and unchecked todo
        resume_ctx = captured[1]
        assert resume_ctx.harness_id == "builtin-claude"
        assert "断点续跑" in resume_ctx.prompt
        assert "核对海外客户资本开支" in resume_ctx.prompt
        assert "artifacts/pe_trend.chart.json" in resume_ctx.prompt
        assert "重点补齐海外客户资本开支测算" in resume_ctx.prompt

        detail2 = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        assert detail2["harness_id"] == "builtin-claude"
        assert any(
            t.get("kind") == "resume" and t.get("type") == "system_milestone"
            for t in detail2["timeline"]
        )
        turn2_id = detail2["turns"][-1]["turn_id"]

        # Partial follow-up with focus_selection on POST /turns
        t3 = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "请补充 2027E 盈利增速敏感性测算",
                "focus_selection": {
                    "text": "中际旭创当前动态 PE 处于近三年中枢偏下区间",
                    "heading": "3.2 估值对比",
                    "turn_id": turn2_id,
                },
            },
        )
        assert t3.status_code == 202
        for _ in range(100):
            if sid not in orch._active_turns:
                break
            await asyncio.sleep(0.02)

        focus_ctx = captured[2]
        assert "定向局部追问" in focus_ctx.prompt
        assert "3.2 估值对比" in focus_ctx.prompt
        assert "中际旭创当前动态 PE 处于近三年中枢偏下区间" in focus_ctx.prompt

        detail3 = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        last_user = [m for m in detail3["messages"] if m["role"] == "user"][-1]
        assert last_user["focus_selection"]["heading"] == "3.2 估值对比"
        assert last_user["focus_selection"]["turn_id"] == turn2_id
        assert detail3["turns"][-1]["focus_selection"]["text"].startswith("中际旭创当前动态")

        # Strict extra="forbid" validation on resume and focus_selection
        bad_resume = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/resume",
            json={"unexpected_field": True},
        )
        assert bad_resume.status_code == 422

        bad_family = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/resume",
            json={"harness_id": "alphadesk"},
        )
        assert bad_family.status_code == 409
        assert bad_family.json()["error"]["code"] == "harness_family_mismatch"


@pytest.mark.asyncio
async def test_explicit_completion_notification_default_off_fail_safe_and_security(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path / "sessions")
    captured: list[AdapterContext] = []
    scripts: list[list[AdapterEvent]] = [
        [AdapterEvent(kind="answer_final", data={"text": "第一轮默认不通知"})],
        [AdapterEvent(kind="answer_final", data={"text": "第二轮显式开启通知"})],
        [AdapterEvent(kind="answer_final", data={"text": "第三轮通知异常不影响完成"})],
    ]
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _ScriptedAdapter(scripts, captured),
    )

    dispatch_calls: list[dict[str, Any]] = []
    should_raise = False

    async def _fake_dispatch(
        research_service: Any,
        *,
        session_id: str,
        title: str,
        summary: str,
        status: str,
        channel_ids: list[str],
        harness_name: str,
        model: str,
    ) -> None:
        dispatch_calls.append(
            {
                "session_id": session_id,
                "title": title,
                "summary": summary,
                "status": status,
                "channel_ids": list(channel_ids),
                "harness_name": harness_name,
                "model": model,
            }
        )
        if should_raise:
            raise RuntimeError("simulated webhook failure")

    monkeypatch.setattr(
        linkages_mod, "dispatch_completion_notification", _fake_dispatch, raising=False
    )

    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))

    # OpenAPI parameter description check for POST /resume
    schema = app.openapi()
    resume_op = schema["paths"]["/api/research/fingpt-harness/sessions/{sid}/resume"]["post"]
    sid_param = next(p for p in resume_op["parameters"] if p["name"] == "sid")
    assert sid_param.get("description")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        sid = (
            await client.post(
                "/api/research/fingpt-harness/sessions",
                json={"harness_id": "builtin-codex", "mode": "quick", "title": "通知测试会话"},
            )
        ).json()["id"]

        # 1) Default OFF -> never dispatches
        await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "第一轮测试"},
        )
        for _ in range(100):
            if sid not in orch._active_turns:
                break
            await asyncio.sleep(0.02)
        assert dispatch_calls == []

        # 2) Explicitly opt-in via PATCH /context
        patch_res = await client.patch(
            f"/api/research/fingpt-harness/sessions/{sid}/context",
            json={"notify_on_complete": True, "notify_channel_ids": ["feishu-team-1"]},
        )
        assert patch_res.status_code == 200
        patched = patch_res.json()
        assert patched["notify_on_complete"] is True
        assert patched["notify_channel_ids"] == ["feishu-team-1"]

        await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "第二轮测试"},
        )
        for _ in range(100):
            if sid not in orch._active_turns:
                break
            await asyncio.sleep(0.02)
        assert len(dispatch_calls) == 1
        assert dispatch_calls[0]["session_id"] == sid
        assert dispatch_calls[0]["channel_ids"] == ["feishu-team-1"]
        assert dispatch_calls[0]["status"] == "completed"
        assert "第二轮显式开启通知" in dispatch_calls[0]["summary"]

        # 3) Dispatcher exception must NEVER crash or fail the turn
        should_raise = True
        await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "第三轮测试"},
        )
        for _ in range(100):
            if sid not in orch._active_turns:
                break
            await asyncio.sleep(0.02)
        assert len(dispatch_calls) == 2
        detail3 = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        assert detail3["status"] == "completed"

    # 4) Fail-closed 403 for non-primary tenant on POST /resume
    orch_locked = FinGPTHarnessOrchestrator(store, service_only=True)
    app_locked = FastAPI()
    app_locked.include_router(create_router(orchestrator_resolver=lambda _req: orch_locked))
    locked_client = TestClient(app_locked)
    assert (
        locked_client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/resume", json={}
        ).status_code
        == 403
    )
