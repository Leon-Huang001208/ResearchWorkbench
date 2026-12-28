"""Offline tests for FinGPT Track 3: Single-Chapter Subagent Rerun + Lead Synthesis Refresh."""

from __future__ import annotations

import asyncio
import json
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.research_web.fingpt_harness.adapters.base import AdapterContext, HarnessAdapter
from app.research_web.fingpt_harness.events import AdapterEvent
from app.research_web.fingpt_harness.orchestrator import FinGPTHarnessOrchestrator
from app.research_web.fingpt_harness.routes import create_router
from app.research_web.store import Store

_ACTION_HEADERS = {"X-Research-User-Action": "?1"}


class _FakeRegistry:
    def __init__(self, *, allowed: bool = True) -> None:
        self.allowed = allowed

    def is_allowed(self) -> bool:
        return self.allowed

    def list_harnesses(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "builtin-codex",
                "name": "Codex CLI",
                "enabled": True,
                "ready": True,
                "available": True,
                "default_model": "gpt-5.4",
                "effective_model": "gpt-5.4",
                "effective_reasoning_effort": "medium",
                "models": ["gpt-5.4"],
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


class _DynamicAdapter(HarnessAdapter):
    adapter_type = "generic_cli"
    supports_native_resume = False

    def __init__(self, handler: Any, *, stop_ev: asyncio.Event | None = None) -> None:
        super().__init__()
        self._handler = handler
        self._stop_ev = stop_ev
        self.stop_called = False

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        async for ev in self._handler(ctx):
            yield ev

    async def stop(self, *, grace_seconds: float = 2.0) -> None:
        self.stop_called = True
        if self._stop_ev is not None:
            self._stop_ev.set()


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


async def _wait_for_idle(
    orch: FinGPTHarnessOrchestrator, sid: str, timeout: float = 8.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = orch.detail(sid)
        if detail["status"] != "running" and detail["active_turn_id"] is None:
            return detail
        await asyncio.sleep(0.02)
    raise AssertionError(f"Session did not settle in {timeout}s: {orch.detail(sid)}")


@pytest.mark.asyncio
async def test_branch_rerun_validation_guards_403_404_409(tmp_path: Path) -> None:
    store = Store(tmp_path / "sessions")
    started_ev = asyncio.Event()
    release_ev = asyncio.Event()

    async def _blocking_handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        started_ev.set()
        try:
            await asyncio.wait_for(release_ev.wait(), timeout=10.0)
        except TimeoutError:
            pass
        yield AdapterEvent("answer_final", {"text": "完成。"})

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _DynamicAdapter(_blocking_handler, stop_ev=release_ev),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Missing X-Research-User-Action header -> 403
        r_no_hdr = await client.post(
            "/api/research/fingpt-harness/sessions/nonexistent/branches/ch-01/rerun",
            json={},
        )
        assert r_no_hdr.status_code == 403
        assert r_no_hdr.json()["error"]["code"] == "user_action_required"

        # 2. Missing session -> 404
        r_no_sess = await client.post(
            "/api/research/fingpt-harness/sessions/does-not-exist/branches/ch-01/rerun",
            headers=_ACTION_HEADERS,
            json={},
        )
        assert r_no_sess.status_code == 404
        assert r_no_sess.json()["error"]["code"] == "session_not_found"

        # 3. Existing session with no collaboration branches -> 404 branch_not_found
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "agent", "deep_research": True},
        )
        sid = created.json()["id"]
        r_no_branch = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/branches/ch-99-missing/rerun",
            headers=_ACTION_HEADERS,
            json={},
        )
        assert r_no_branch.status_code == 404
        assert r_no_branch.json()["error"]["code"] == "branch_not_found"

        # 4. Explicit non-existent turn_id -> 404 turn_not_found
        r_no_turn = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/branches/ch-01/rerun",
            headers=_ACTION_HEADERS,
            json={"turn_id": "turn-does-not-exist"},
        )
        assert r_no_turn.status_code == 404
        assert r_no_turn.json()["error"]["code"] == "turn_not_found"

        # 5. Active running turn -> 409 session_busy
        r_turn = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "长时间运行任务", "mode": "quick"},
        )
        assert r_turn.status_code == 202
        await asyncio.wait_for(started_ev.wait(), timeout=3.0)

        r_busy = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/branches/ch-01/rerun",
            headers=_ACTION_HEADERS,
            json={},
        )
        assert r_busy.status_code == 409
        assert r_busy.json()["error"]["code"] == "session_busy"

        release_ev.set()
        await _wait_for_idle(orch, sid)


@pytest.mark.asyncio
async def test_single_chapter_rerun_preserves_siblings_and_refreshes_synthesis(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "sessions")
    captured_contexts: list[AdapterContext] = []

    async def _handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        captured_contexts.append(ctx)

        # Initial confirmed-outline chapter 1
        if "-ch-01-" in ctx.turn_id and "-rerun-" not in ctx.turn_id:
            ch1_dir = ctx.workspace_dir / "artifacts" / "subagents" / ctx.turn_id.split("-", 2)[-1]
            ch1_dir.mkdir(parents=True, exist_ok=True)
            (ch1_dir / "sibling_facts.csv").write_text(
                "metric,val\nrev_yoy,22.5\n", encoding="utf-8"
            )
            yield AdapterEvent(
                "tool_result",
                {
                    "call_id": "c-ch1-1",
                    "tool_name": "mcp__rwb-datahub__get_stock_quote",
                    "arguments": {"symbol": "300750.SZ"},
                    "status": "completed",
                    "result": {
                        "dataset_id": "ds_ch1_quote",
                        "title": "宁德时代行情快照",
                        "provider": "tinysoft",
                        "as_of": "2026-12-25",
                    },
                },
            )
            yield AdapterEvent("workspace_file_hint", {})
            yield AdapterEvent(
                "answer_final", {"text": "第一章事实核查：营收同比 +22.5%，份额稳居第一 [S1]。"}
            )
            return

        # Initial confirmed-outline chapter 2
        if "-ch-02-" in ctx.turn_id and "-rerun-" not in ctx.turn_id:
            yield AdapterEvent("answer_final", {"text": "第二章初版估值：动态 PE 18.0x。"})
            return

        # Initial lead synthesis
        if ctx.turn_id.endswith("-synthesis"):
            yield AdapterEvent(
                "answer_final",
                {"text": "# 初始综合研报\n第一章营收 +22.5% [S1]，第二章初版 PE 18.0x。"},
            )
            return

        # Rerun chapter 2 ONLY
        if "-rerun-" in ctx.turn_id and "-rerun-synth-" not in ctx.turn_id:
            ch2_branch = next(
                (
                    p.name
                    for p in (ctx.workspace_dir / "artifacts" / "subagents").iterdir()
                    if p.name.startswith("ch-02-")
                ),
                "ch-02-worker2",
            )
            ch2_dir = ctx.workspace_dir / "artifacts" / "subagents" / ch2_branch
            ch2_dir.mkdir(parents=True, exist_ok=True)
            (ch2_dir / "gross_margin_v2.csv").write_text(
                "period,gm_pct\n2026Q3,28.4\n", encoding="utf-8"
            )
            yield AdapterEvent("narration", {"text": "正在按修订要求补拉 2026Q3 毛利率数据。"})
            yield AdapterEvent(
                "tool_call",
                {
                    "call_id": "c-rerun-fin",
                    "tool_name": "mcp__rwb-datahub__get_stock_financials",
                    "arguments": {"symbol": "300750.SZ"},
                },
            )
            yield AdapterEvent(
                "tool_result",
                {
                    "call_id": "c-rerun-fin",
                    "tool_name": "mcp__rwb-datahub__get_stock_financials",
                    "arguments": {"symbol": "300750.SZ"},
                    "status": "completed",
                    "result": {
                        "dataset_id": "ds_ch2_gm_q3",
                        "title": "宁德时代 2026Q3 毛利率明细",
                        "provider": "tinysoft",
                        "as_of": "2026-10-30",
                    },
                },
            )
            yield AdapterEvent("workspace_file_hint", {})
            yield AdapterEvent(
                "usage",
                {"token_usage": {"input_tokens": 500, "output_tokens": 200}},
            )
            yield AdapterEvent(
                "answer_final",
                {
                    "text": "第二章重跑深化结论：2026Q3 毛利率升至 28.4%，同业领先 4.2pct，目标 PE 上修至 21.0x [S2]。"
                },
            )
            return

        # Lead synthesis refresh
        if "-rerun-synth-" in ctx.turn_id:
            yield AdapterEvent(
                "usage",
                {"token_usage": {"input_tokens": 800, "output_tokens": 350}},
            )
            yield AdapterEvent(
                "answer_delta",
                {"text": "# 刷新后综合深度研报\n"},
            )
            yield AdapterEvent(
                "answer_delta",
                {
                    "text": "保留第一章营收 +22.5% [S1]，并融入第二章最新 2026Q3 毛利率 28.4% 与 21.0x PE 估值 [S2]。"
                },
            )
            return

        yield AdapterEvent("answer_final", {"text": "默认回复。"})

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _DynamicAdapter(_handler),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "agent", "deep_research": True},
        )
        sid = created.json()["id"]

        # Start initial confirmed-outline parallel turn with 2 chapters
        r_start = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "深度研究宁德时代",
                "mode": "agent",
                "deep_research": True,
                "confirmed_outline": {
                    "chapters": ["收入与市场份额事实层", "估值与盈利能力对比"],
                },
            },
        )
        assert r_start.status_code == 202
        initial_detail = await _wait_for_idle(orch, sid)
        target_turn = initial_detail["turns"][-1]
        turn_id = target_turn["turn_id"]
        branches = target_turn["collaboration_meta"]["branches"]
        assert len(branches) == 2

        ch1_before = dict(branches[0])
        ch2_id = branches[1]["collab_branch_id"]
        ch1_id = ch1_before["collab_branch_id"]
        ws_root = orch._workspace(sid).root
        ch1_summary_path = ws_root / ch1_before["summary_file"]
        assert ch1_summary_path.exists()
        ch1_summary_before = ch1_summary_path.read_text(encoding="utf-8")

        captured_contexts.clear()

        # Trigger single-chapter rerun on chapter 2 with revision instruction and synthesis refresh
        r_rerun = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/branches/{ch2_id}/rerun",
            headers=_ACTION_HEADERS,
            json={
                "turn_id": turn_id,
                "instruction": "补充2026Q3毛利率对比与同业表",
                "refresh_synthesis": True,
            },
        )
        assert r_rerun.status_code == 200
        assert "text/event-stream" in r_rerun.headers.get("content-type", "")

        sse_events = _parse_sse_events(r_rerun.text)
        event_names = [name for _, name, _ in sse_events]
        assert "collab_branch_started" in event_names
        assert "collab_branch_progress" in event_names
        assert "collab_branch_completed" in event_names
        assert "collab_synthesis" in event_names
        assert "delta" in event_names
        assert "done" in event_names

        # Verify ONLY ch2 + lead synthesis ran (ch1 was NOT re-executed!)
        assert len(captured_contexts) == 2
        branch_ctx, synth_ctx = captured_contexts[0], captured_contexts[1]
        assert ch2_id in branch_ctx.turn_id
        assert "补充2026Q3毛利率对比与同业表" in branch_ctx.prompt
        assert ch1_id in branch_ctx.prompt  # mentioned as preserved read-only sibling

        # Synthesis prompt includes BOTH updated ch2 and preserved ch1 summary
        assert "28.4%" in synth_ctx.prompt
        assert "营收同比 +22.5%" in synth_ctx.prompt
        assert "补充2026Q3毛利率对比与同业表" in synth_ctx.prompt

        # Verify collab_synthesis start event requested answer reset
        synth_starts = [
            p for _, n, p in sse_events if n == "collab_synthesis" and p.get("status") == "running"
        ]
        assert synth_starts and synth_starts[0].get("reset_answer") is True

        # Verify persisted ledger state
        after_detail = await _wait_for_idle(orch, sid)
        after_turn = next(t for t in after_detail["turns"] if t["turn_id"] == turn_id)
        after_branches = {
            b["collab_branch_id"]: b for b in after_turn["collaboration_meta"]["branches"]
        }

        # Sibling ch1 preserved completely
        assert after_branches[ch1_id]["status"] == "completed"
        assert after_branches[ch1_id]["summary_excerpt"] == ch1_before["summary_excerpt"]
        assert ch1_summary_path.read_text(encoding="utf-8") == ch1_summary_before

        # Rerun ch2 updated cleanly
        assert after_branches[ch2_id]["status"] == "completed"
        assert after_branches[ch2_id]["rerun_count"] == 1
        assert "28.4%" in after_branches[ch2_id]["summary_excerpt"]
        assert any(
            p.endswith("gross_margin_v2.csv") for p in after_branches[ch2_id]["artifact_paths"]
        )

        # Final assistant report updated cleanly
        assistant_msg = next(
            m
            for m in reversed(after_detail["messages"])
            if m["role"] == "assistant" and m["turn_id"] == turn_id
        )
        assert "刷新后综合深度研报" in assistant_msg["text"]
        assert "28.4%" in assistant_msg["text"]
        assert "21.0x" in assistant_msg["text"]


@pytest.mark.asyncio
async def test_single_chapter_rerun_without_synthesis_and_failure_isolation(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "sessions")
    call_log: list[str] = []
    fail_mode = {"enabled": False}

    async def _handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        call_log.append(ctx.turn_id)
        if "-rerun-" in ctx.turn_id and "-rerun-synth-" not in ctx.turn_id:
            if fail_mode["enabled"]:
                yield AdapterEvent("error", {"message": "数据源临时超时"})
                return
            yield AdapterEvent(
                "answer_final", {"text": "仅单章更新后的第二章新结论（不刷新终稿）。"}
            )
            return
        if ctx.turn_id.endswith("-synthesis"):
            yield AdapterEvent("answer_final", {"text": "# 原始终稿内容保持不变"})
            return
        yield AdapterEvent("answer_final", {"text": f"章节初始输出 {ctx.turn_id}"})

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _DynamicAdapter(_handler),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "agent", "deep_research": True},
        )
        sid = created.json()["id"]
        await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "测试单章重跑不刷新与失败隔离",
                "mode": "agent",
                "deep_research": True,
                "confirmed_outline": {"chapters": ["章节甲", "章节乙"]},
            },
        )
        detail = await _wait_for_idle(orch, sid)
        turn_id = detail["turns"][-1]["turn_id"]
        ch1_id = detail["turns"][-1]["collaboration_meta"]["branches"][0]["collab_branch_id"]
        ch2_id = detail["turns"][-1]["collaboration_meta"]["branches"][1]["collab_branch_id"]

        # Case A: refresh_synthesis=False -> only branch reruns, final report untouched
        call_log.clear()
        r_no_synth = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/branches/{ch2_id}/rerun",
            headers=_ACTION_HEADERS,
            json={"refresh_synthesis": False},
        )
        assert r_no_synth.status_code == 200
        ev_names_a = [n for _, n, _ in _parse_sse_events(r_no_synth.text)]
        assert "collab_branch_started" in ev_names_a
        assert "collab_branch_completed" in ev_names_a
        assert "collab_synthesis" not in ev_names_a
        assert len(call_log) == 1  # synthesis did NOT run

        detail_a = await _wait_for_idle(orch, sid)
        amsg_a = next(
            m for m in detail_a["messages"] if m["role"] == "assistant" and m["turn_id"] == turn_id
        )
        assert amsg_a["text"] == "# 原始终稿内容保持不变"
        brs_a = {
            b["collab_branch_id"]: b
            for b in detail_a["turns"][-1]["collaboration_meta"]["branches"]
        }
        assert "仅单章更新后的第二章新结论" in brs_a[ch2_id]["summary_excerpt"]
        assert brs_a[ch1_id]["status"] == "completed"

        # Case B: branch failure emits collab_branch_failed, skips synthesis, preserves prior final report & sibling
        fail_mode["enabled"] = True
        call_log.clear()
        r_fail = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/branches/{ch2_id}/rerun",
            headers=_ACTION_HEADERS,
            json={"refresh_synthesis": True},
        )
        assert r_fail.status_code == 200
        ev_names_b = [n for _, n, _ in _parse_sse_events(r_fail.text)]
        assert "collab_branch_started" in ev_names_b
        assert "collab_branch_failed" in ev_names_b
        assert "collab_synthesis" not in ev_names_b
        assert len(call_log) == 1

        detail_b = await _wait_for_idle(orch, sid)
        brs_b = {
            b["collab_branch_id"]: b
            for b in detail_b["turns"][-1]["collaboration_meta"]["branches"]
        }
        assert brs_b[ch2_id]["status"] == "failed"
        assert "数据源临时超时" in (brs_b[ch2_id].get("error") or "")
        assert brs_b[ch1_id]["status"] == "completed"
        amsg_b = next(
            m for m in detail_b["messages"] if m["role"] == "assistant" and m["turn_id"] == turn_id
        )
        assert amsg_b["text"] == "# 原始终稿内容保持不变"
