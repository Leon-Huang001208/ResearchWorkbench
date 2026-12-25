"""Offline tests for FinGPT V2-M3 Contract B: Agent-Mode Explicit Multi-Harness Collaboration."""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.research_web.fingpt_harness.adapters.base import (
    AdapterContext,
    HarnessAdapter,
    spawn_isolated_process,
)
from app.research_web.fingpt_harness.events import AdapterEvent
from app.research_web.fingpt_harness.orchestrator import FinGPTHarnessOrchestrator
from app.research_web.fingpt_harness.routes import create_router
from app.research_web.store import Store


class _FakeRegistry:
    def __init__(self, *, allowed: bool = True, unready_ids: set[str] | None = None) -> None:
        self.allowed = allowed
        self.unready_ids = set(unready_ids or set())

    def is_allowed(self) -> bool:
        return self.allowed

    def list_harnesses(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "builtin-codex",
                "name": "Codex CLI",
                "enabled": True,
                "ready": "builtin-codex" not in self.unready_ids,
                "available": "builtin-codex" not in self.unready_ids,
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
                "ready": "builtin-claude" not in self.unready_ids,
                "available": "builtin-claude" not in self.unready_ids,
                "default_model": "claude-sonnet-4",
                "effective_model": "claude-sonnet-4",
                "effective_reasoning_effort": "high",
                "models": ["claude-sonnet-4"],
                "adapter_type": "claude_code",
                "transport": "cli",
                "preferred_transport": "cli",
                "effective_transport": "cli",
            },
            {
                "id": "builtin-agy",
                "name": "Antigravity (agy)",
                "enabled": True,
                "ready": "builtin-agy" not in self.unready_ids,
                "available": "builtin-agy" not in self.unready_ids,
                "default_model": "gemini-2.5-pro",
                "effective_model": "gemini-2.5-pro",
                "effective_reasoning_effort": "medium",
                "models": ["gemini-2.5-pro"],
                "adapter_type": "antigravity",
                "transport": "cli",
                "preferred_transport": "cli",
                "effective_transport": "cli",
            },
        ]

    def get_harness(self, harness_id: str) -> dict[str, Any] | None:
        return next((h for h in self.list_harnesses() if h["id"] == harness_id), None)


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


class _DynamicAdapter(HarnessAdapter):
    adapter_type = "generic_cli"
    supports_native_resume = False

    def __init__(self, handler: Any) -> None:
        super().__init__()
        self._handler = handler
        self.stop_called = False

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        async for ev in self._handler(ctx):
            yield ev

    async def stop(self, *, grace_seconds: float = 2.0) -> None:
        self.stop_called = True


@pytest.mark.asyncio
async def test_collaboration_strict_opt_in_and_mode_gates(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "sessions")
    invocations: list[str] = []

    async def _single_handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        invocations.append(ctx.harness_id)
        yield AdapterEvent("answer_final", {"text": "单底座普通回答。"})

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(unready_ids={"builtin-agy"}),
        adapter_factory=lambda _spec: _DynamicAdapter(_single_handler),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "quick"},
        )
        sid = created.json()["id"]

        # 1. Default OFF (quick/deep/agent without collaboration.enabled=true) NEVER triggers multi-harness
        r_default = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "快速查询宁德时代", "collaboration": {"enabled": False, "workers": []}},
        )
        assert r_default.status_code == 202
        detail_default = await _wait_for_idle(orch, sid)
        assert invocations == ["builtin-codex"]
        assert detail_default["turns"][-1]["turn_kind"] == "standard"
        assert "collaboration_meta" not in detail_default["turns"][-1]

        # 2. V3-M2 relaxation: quick mode (deep_research=False) + explicit opt-in collaboration -> 202 accepted
        r_quick = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "多底座快评测试",
                "mode": "quick",
                "collaboration": {
                    "enabled": True,
                    "workers": [{"harness_id": "builtin-claude"}],
                },
            },
        )
        assert r_quick.status_code == 202
        detail_quick_collab = await _wait_for_idle(orch, sid)
        assert detail_quick_collab["turns"][-1]["turn_kind"] == "collaboration"
        assert detail_quick_collab["turns"][-1]["deep_research"] is False

        # 3. V3-M2 relaxation: deep mode (deep_research=True) + explicit opt-in collaboration -> 202 accepted
        r_deep = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "多底座深度研究测试",
                "mode": "deep",
                "collaboration": {
                    "enabled": True,
                    "workers": [{"harness_id": "builtin-claude"}],
                },
            },
        )
        assert r_deep.status_code == 202
        detail_deep_collab = await _wait_for_idle(orch, sid)
        assert detail_deep_collab["turns"][-1]["turn_kind"] == "collaboration"
        assert detail_deep_collab["turns"][-1]["deep_research"] is True

        # 4. agent mode + 0 workers or 3 workers -> 422 invalid_collaboration_workers
        for bad_workers in (
            [],
            [
                {"harness_id": "builtin-claude"},
                {"harness_id": "builtin-codex"},
                {"harness_id": "builtin-claude"},
            ],
        ):
            r_bad_cnt = await client.post(
                f"/api/research/fingpt-harness/sessions/{sid}/turns",
                json={
                    "prompt": "测试",
                    "mode": "agent",
                    "collaboration": {"enabled": True, "workers": bad_workers},
                },
            )
            assert r_bad_cnt.status_code == 422
            assert r_bad_cnt.json()["error"]["code"] == "invalid_collaboration_workers"

        # 5. Builtin engine as worker -> 409 harness_family_mismatch
        r_builtin = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "测试",
                "mode": "agent",
                "collaboration": {
                    "enabled": True,
                    "workers": [{"harness_id": "alphadesk"}],
                },
            },
        )
        assert r_builtin.status_code == 409
        assert r_builtin.json()["error"]["code"] == "harness_family_mismatch"

        # 6. Unready worker -> 503 harness_not_ready
        r_unready = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "测试",
                "mode": "agent",
                "collaboration": {
                    "enabled": True,
                    "workers": [{"harness_id": "builtin-agy"}],
                },
            },
        )
        assert r_unready.status_code == 503
        assert r_unready.json()["error"]["code"] == "harness_not_ready"

        # 7. Primary-only guard -> 403 external_harness_forbidden
        monkeypatch.setenv("RWB_EXTERNAL_HARNESS_DISABLED", "1")
        r_forbidden = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "测试",
                "mode": "agent",
                "collaboration": {
                    "enabled": True,
                    "workers": [{"harness_id": "builtin-claude"}],
                },
            },
        )
        assert r_forbidden.status_code == 403
        assert r_forbidden.json()["error"]["code"] == "external_harness_forbidden"


@pytest.mark.asyncio
async def test_collaboration_three_stage_parallel_execution_and_attribution(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "sessions")
    captured: list[AdapterContext] = []
    # Verify true asyncio concurrency: both workers must enter before either exits!
    active_workers = 0
    max_concurrent_workers = 0
    both_entered = asyncio.Event()

    async def _collab_handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        nonlocal active_workers, max_concurrent_workers
        captured.append(ctx)

        if ctx.turn_id.endswith("-plan"):
            yield AdapterEvent(
                "usage",
                {"token_usage": {"input_tokens": 300, "output_tokens": 120}},
            )
            plan_json = json.dumps(
                {
                    "plan_summary": "拆分为财务量化验算与行业反方风险两条并行分支",
                    "subtasks": [
                        {
                            "worker_index": 0,
                            "role": "财务量化验算",
                            "title": "核对 ROE 与自由现金流",
                            "instructions": "拉取近三年财务数据并写入 CSV",
                        },
                        {
                            "worker_index": 1,
                            "role": "行业反方风险",
                            "title": "评估竞争格局与价格战风险",
                            "instructions": "核查海外竞争对手与下行风险",
                        },
                    ],
                },
                ensure_ascii=False,
            )
            yield AdapterEvent("answer_final", {"text": f"```json\n{plan_json}\n```"})
            return

        if ctx.turn_id.endswith("-synth"):
            yield AdapterEvent("narration", {"text": "已收到两条并行分支报告，开始汇总终稿。"})
            yield AdapterEvent(
                "usage",
                {"token_usage": {"input_tokens": 900, "output_tokens": 450}},
            )
            yield AdapterEvent(
                "answer_delta",
                {
                    "text": "# 贵州茅台多底座协同深度报告\n综合财务验算 [S1] 与行业风控 [S2]，维持审慎乐观。"
                },
            )
            return

        # Worker branch execution
        active_workers += 1
        max_concurrent_workers = max(max_concurrent_workers, active_workers)
        if active_workers >= 2:
            both_entered.set()
        try:
            await asyncio.wait_for(both_entered.wait(), timeout=3.0)
        finally:
            active_workers -= 1

        if ctx.harness_id == "builtin-claude":
            out_dir = ctx.workspace_dir / "artifacts" / "collab" / "branch-1-claude"
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "fin_model.csv").write_text("year,roe\n2025,31.2\n", encoding="utf-8")
            yield AdapterEvent("narration", {"text": "Claude Code 正在核验自由现金流。"})
            yield AdapterEvent(
                "tool_result",
                {
                    "call_id": "w1-dh",
                    "tool_name": "mcp__rwb-datahub__get_stock_financials",
                    "arguments": {"symbol": "600519.SH"},
                    "status": "completed",
                    "result": {
                        "dataset_id": "ds_600519_fin",
                        "title": "贵州茅台财报快照",
                        "provider": "tinysoft",
                        "as_of": "2026-10-30",
                    },
                },
            )
            yield AdapterEvent("workspace_file_hint", {})
            yield AdapterEvent(
                "usage",
                {"token_usage": {"input_tokens": 1000, "output_tokens": 400}},
            )
            yield AdapterEvent("answer_final", {"text": "分支 1 结论：ROE 稳定在 31.2% [S1]。"})
        else:
            out_dir = ctx.workspace_dir / "artifacts" / "collab" / "branch-2-agy"
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "risk_notes.md").write_text("# 反方风险清单\n需求分化。\n", encoding="utf-8")
            yield AdapterEvent(
                "source",
                {
                    "source_kind": "web",
                    "title": "白酒行业渠道库存调研",
                    "provider": "cls.cn",
                    "url": "https://www.cls.cn/detail/12345",
                },
            )
            yield AdapterEvent("workspace_file_hint", {})
            yield AdapterEvent(
                "usage",
                {"token_usage": {"input_tokens": 800, "output_tokens": 350}},
            )
            yield AdapterEvent("answer_final", {"text": "分支 2 结论：需密切关注批价波动 [S2]。"})

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _DynamicAdapter(_collab_handler),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "agent", "title": "茅台协同测试"},
        )
        sid = created.json()["id"]

        start_resp = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "深度研究贵州茅台的财务质量与行业风险",
                "mode": "agent",
                "collaboration": {
                    "enabled": True,
                    "workers": [
                        {"harness_id": "builtin-claude"},
                        {"harness_id": "builtin-agy"},
                    ],
                },
            },
        )
        assert start_resp.status_code == 202
        turn_id = start_resp.json()["turn_id"]

        detail = await _wait_for_idle(orch, sid)
        assert max_concurrent_workers == 2, "Workers must execute concurrently in parallel!"

        # Check SSE event replay via /stream
        sse_resp = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/stream",
            params={"after_seq": 0, "turn_id": turn_id},
        )
        assert sse_resp.status_code == 200
        events = _parse_sse_events(sse_resp.text)
        ev_names = [name for _, name, _ in events]
        assert "collab_plan" in ev_names
        assert "collab_branch_status" in ev_names
        assert "collab_synthesis" in ev_names
        assert "delta" in ev_names
        assert "done" in ev_names

        # Check persisted turn_kind, collaboration_meta, and aggregated real token usage
        turn = detail["turns"][-1]
        assert turn["turn_id"] == turn_id
        assert turn["turn_kind"] == "collaboration"
        assert turn["status"] == "completed"
        # Total tokens = (300+120) + (1000+400) + (800+350) + (900+450) = 4320
        assert turn["token_usage"]["input_tokens"] == 300 + 1000 + 800 + 900
        assert turn["token_usage"]["output_tokens"] == 120 + 400 + 350 + 450
        assert turn["token_usage"]["total_tokens"] == 4320

        cm = turn["collaboration_meta"]
        assert cm["enabled"] is True
        assert cm["stage"] == "completed"
        assert cm["lead"]["harness_id"] == "builtin-codex"
        assert cm["lead"]["status"] == "completed"
        assert cm["lead"]["usage"]["input_tokens"] == 300 + 900
        assert len(cm["branches"]) == 2
        b1, b2 = cm["branches"]
        assert b1["collab_branch_id"] == "branch-1-claude"
        assert b1["status"] == "completed"
        assert b1["role"] == "财务量化验算"
        assert b1["harness_name"] == "Claude Code"
        assert "artifacts/collab/branch-1-claude/fin_model.csv" in b1["artifact_paths"]
        assert b2["collab_branch_id"] == "branch-2-agy"
        assert b2["status"] == "completed"
        assert b2["harness_name"] == "Antigravity"  # No "(agy)" suffix!
        assert "artifacts/collab/branch-2-agy/risk_notes.md" in b2["artifact_paths"]

        # Check assistant message carries turn_kind + collaboration_meta
        asst = next(
            m for m in detail["messages"] if m["role"] == "assistant" and m["turn_id"] == turn_id
        )
        assert asst["turn_kind"] == "collaboration"
        assert asst["collaboration_meta"]["stage"] == "completed"
        assert "贵州茅台多底座协同深度报告" in asst["text"]

        # Check attribution on sources & workspace files
        s_b1 = next(s for s in detail["sources"] if s.get("dataset_id") == "ds_600519_fin")
        assert s_b1["collab_branch_id"] == "branch-1-claude"
        assert s_b1["harness_id"] == "builtin-claude"
        assert "Claude Code" in s_b1["agent_label"]

        f_b2 = next(f for f in detail["workspace_files"] if f["path"].endswith("risk_notes.md"))
        assert f_b2["collab_branch_id"] == "branch-2-agy"
        assert f_b2["harness_id"] == "builtin-agy"
        assert "Antigravity" in f_b2["agent_label"]


@pytest.mark.asyncio
async def test_collaboration_fallback_plan_and_transparent_single_branch_failure(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "sessions")
    synth_prompts: list[str] = []

    async def _faulty_handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        if ctx.turn_id.endswith("-plan"):
            # Non-JSON output -> must trigger deterministic fallback!
            yield AdapterEvent("answer_final", {"text": "我们先看财务再看行业，不做 JSON 输出。"})
            return

        if ctx.turn_id.endswith("-synth"):
            synth_prompts.append(ctx.prompt)
            # Simulate a Lead that FORGETS to mention the failed branch -> backend safety net must append disclosure!
            yield AdapterEvent(
                "answer_final",
                {"text": "# 汇总报告\n基于已完成分支的数据，盈利能力稳健。"},
            )
            return

        if ctx.harness_id == "builtin-claude":
            yield AdapterEvent("answer_final", {"text": "Claude 分支已完成财务拆解，毛利率 42%。"})
        else:
            # Worker 2 fails with real error
            yield AdapterEvent("error", {"message": "上游配额耗尽（429 rate_limit）"})

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _DynamicAdapter(_faulty_handler),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "agent"},
        )
        sid = created.json()["id"]

        r = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "深度分析宁德时代盈利能力与竞争风险",
                "mode": "agent",
                "collaboration": {
                    "enabled": True,
                    "workers": [
                        {"harness_id": "builtin-claude"},
                        {"harness_id": "builtin-agy"},
                    ],
                },
            },
        )
        assert r.status_code == 202
        tid = r.json()["turn_id"]
        detail = await _wait_for_idle(orch, sid)

        turn = detail["turns"][-1]
        assert turn["status"] == "completed"
        cm = turn["collaboration_meta"]
        b1, b2 = cm["branches"]
        # Deterministic fallback assigned valid roles & titles
        assert b1["role"] == "财务数据与量化验算"
        assert b2["role"] == "行业格局与反方风险"
        # Single-branch failure isolated: Worker 1 completed, Worker 2 failed with real error
        assert b1["status"] == "completed"
        assert b2["status"] == "failed"
        assert "429 rate_limit" in (b2["error"] or "")

        # Lead synthesis prompt explicitly notified Lead about the failed branch
        assert synth_prompts and "429 rate_limit" in synth_prompts[0]
        assert "branch-2-agy" in synth_prompts[0]

        # Final report transparently discloses failed branch even if Lead forgot to write it!
        asst = next(
            m for m in detail["messages"] if m["role"] == "assistant" and m["turn_id"] == tid
        )
        assert "失败" in asst["text"]
        assert "branch-2-agy" in asst["text"]
        assert "429 rate_limit" in asst["text"]

        # collab_synthesis SSE event carries failed_branches
        sse = _parse_sse_events(
            (
                await client.get(
                    f"/api/research/fingpt-harness/sessions/{sid}/stream",
                    params={"after_seq": 0, "turn_id": tid},
                )
            ).text
        )
        synth_events = [p for _, name, p in sse if name == "collab_synthesis"]
        assert synth_events
        assert len(synth_events[-1]["failed_branches"]) == 1
        assert synth_events[-1]["failed_branches"][0]["collab_branch_id"] == "branch-2-agy"


@pytest.mark.asyncio
async def test_collaboration_unified_stop_terminates_all_parallel_child_process_groups(
    tmp_path: Path,
) -> None:
    """Unified /stop must cleanly terminate ALL active parallel worker child process groups with zero orphans."""
    store = Store(tmp_path / "sessions")
    spawned_pids: list[int] = []
    workers_running = asyncio.Event()
    stop_calls: list[str] = []

    class _RealSubprocessWorkerAdapter(HarnessAdapter):
        adapter_type = "generic_cli"
        supports_native_resume = False

        def __init__(self, hid: str) -> None:
            super().__init__()
            self._hid = hid

        async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
            if ctx.turn_id.endswith("-plan"):
                yield AdapterEvent("answer_final", {"text": "fallback plan"})
                return
            # Spawn a real sleeping subprocess in its own POSIX process group
            proc = await spawn_isolated_process(
                [sys.executable, "-c", "import time; time.sleep(60)"],
                cwd=ctx.workspace_dir,
                env=dict(os.environ),
            )
            self._active_proc = proc
            if proc.pid:
                spawned_pids.append(proc.pid)
            # Write partial artifact before pausing
            branch_sub = "branch-1-claude" if self._hid == "builtin-claude" else "branch-2-agy"
            out_dir = ctx.workspace_dir / "artifacts" / "collab" / branch_sub
            out_dir.mkdir(parents=True, exist_ok=True)
            (out_dir / "partial.txt").write_text("partial work", encoding="utf-8")
            yield AdapterEvent("workspace_file_hint", {})
            if len(spawned_pids) >= 2:
                workers_running.set()
            await proc.wait()

        async def stop(self, *, grace_seconds: float = 2.0) -> None:
            stop_calls.append(self._hid)
            await super().stop(grace_seconds=grace_seconds)

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda spec: _RealSubprocessWorkerAdapter(spec["id"]),
        stop_grace_seconds=0.3,
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "agent"},
        )
        sid = created.json()["id"]

        r = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "并行长程研究",
                "mode": "agent",
                "collaboration": {
                    "enabled": True,
                    "workers": [
                        {"harness_id": "builtin-claude"},
                        {"harness_id": "builtin-agy"},
                    ],
                },
            },
        )
        assert r.status_code == 202
        tid = r.json()["turn_id"]

        await asyncio.wait_for(workers_running.wait(), timeout=5.0)
        assert len(spawned_pids) == 2

        stop_resp = await client.post(f"/api/research/fingpt-harness/sessions/{sid}/stop")
        assert stop_resp.status_code == 200
        assert stop_resp.json()["stopped"] is True
        assert stop_resp.json()["status"] == "cancelled"

        # Both parallel workers had stop() called and their OS processes are dead
        assert "builtin-claude" in stop_calls
        assert "builtin-agy" in stop_calls
        for pid in spawned_pids:
            alive = True
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                alive = False
            except PermissionError:
                alive = True
            assert not alive, f"Orphan worker subprocess PID {pid} still alive after /stop!"

        detail = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        assert detail["status"] == "cancelled"
        cm = detail["turns"][-1]["collaboration_meta"]
        assert cm["stage"] == "cancelled"
        assert all(b["status"] == "cancelled" for b in cm["branches"])
        # Partial files created before /stop are preserved
        paths = {f["path"] for f in detail["workspace_files"]}
        assert "artifacts/collab/branch-1-claude/partial.txt" in paths
        assert "artifacts/collab/branch-2-agy/partial.txt" in paths

        sse = _parse_sse_events(
            (
                await client.get(
                    f"/api/research/fingpt-harness/sessions/{sid}/stream",
                    params={"after_seq": 0, "turn_id": tid},
                )
            ).text
        )
        ev_names = [name for _, name, _ in sse]
        assert "cancelled" in ev_names
        assert "done" in ev_names


def test_compute_quality_summary_filters_local_and_thinking_noise() -> None:
    """Session Inspector gaps must exclude failed local file/reasoning steps and keep real data gaps."""
    from app.research_web.fingpt_harness.events import compute_quality_summary

    ledger = {
        "sources": [],
        "steps": [
            {
                "id": "s-think",
                "kind": "thinking",
                "title": "思考过程",
                "status": "failed",
                "summary": "interrupted mid-thought",
            },
            {
                "id": "s-read",
                "kind": "tool_call",
                "tool_name": "Read",
                "title": "Read",
                "status": "failed",
                "result_summary": "File does not exist: artifacts/missing.csv",
            },
            {
                "id": "s-write",
                "kind": "tool_call",
                "tool_name": "write_file",
                "title": "Write",
                "status": "failed",
                "result_summary": "permission denied",
            },
            {
                "id": "s-grep",
                "kind": "tool_call",
                "tool_name": "Grep",
                "title": "Grep",
                "status": "failed",
                "result_summary": "no matches",
            },
            {
                "id": "s-ls",
                "kind": "tool_call",
                "tool_name": "list_dir",
                "title": "list_dir",
                "status": "failed",
                "result_summary": "not found",
            },
            {
                "id": "s-datahub",
                "kind": "tool_call",
                "tool_name": "get_stock_financials",
                "title": "get_stock_financials",
                "status": "failed",
                "result_summary": "quiet_hours: 数据源处于静默时段",
            },
        ],
    }

    summary = compute_quality_summary(ledger, [])
    gaps_text = " ; ".join(summary["gaps"])
    assert "思考过程" not in gaps_text
    assert "Read" not in gaps_text
    assert "Write" not in gaps_text
    assert "Grep" not in gaps_text
    assert "list_dir" not in gaps_text
    assert "财务报表" in gaps_text and "数据源处于静默时段" in gaps_text
