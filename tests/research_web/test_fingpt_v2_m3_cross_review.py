"""Offline tests for FinGPT V2-M3 Contract A: One-Click Cross-Review / Red-Team."""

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


class _ScriptedAdapter(HarnessAdapter):
    adapter_type = "codex"
    supports_native_resume = True

    def __init__(
        self,
        events_queue: list[list[AdapterEvent]],
        captured: list[AdapterContext],
        *,
        on_start: Any = None,
    ) -> None:
        super().__init__()
        self._events_queue = events_queue
        self._captured = captured
        self._on_start = on_start
        self.stop_called = False

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        self._captured.append(ctx)
        if callable(self._on_start):
            self._on_start(ctx)
        script = self._events_queue.pop(0) if self._events_queue else []
        for ev in script:
            yield ev

    async def stop(self, *, grace_seconds: float = 2.0) -> None:
        self.stop_called = True


class _CancellableAdapter(HarnessAdapter):
    adapter_type = "claude_code"
    supports_native_resume = False

    def __init__(self, started_ev: asyncio.Event, captured: list[AdapterContext]) -> None:
        super().__init__()
        self._started_ev = started_ev
        self._captured = captured
        self.stop_called = False
        self._stop_ev = asyncio.Event()

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        self._captured.append(ctx)
        review_dir = ctx.workspace_dir / "artifacts" / "review" / ctx.turn_id
        review_dir.mkdir(parents=True, exist_ok=True)
        (review_dir / "partial_notes.md").write_text("# 部分复核草稿\n", encoding="utf-8")
        yield AdapterEvent("workspace_file_hint", {})
        yield AdapterEvent("answer_delta", {"text": "## 正在核查财务口径..."})
        self._started_ev.set()
        try:
            await asyncio.wait_for(self._stop_ev.wait(), timeout=15.0)
        except TimeoutError:
            pass

    async def stop(self, *, grace_seconds: float = 2.0) -> None:
        self.stop_called = True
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
    orch: FinGPTHarnessOrchestrator, sid: str, timeout: float = 5.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = orch.detail(sid)
        if detail["status"] != "running" and detail["active_turn_id"] is None:
            return detail
        await asyncio.sleep(0.02)
    raise AssertionError(f"Session did not settle in {timeout}s: {orch.detail(sid)}")


@pytest.mark.asyncio
async def test_cross_review_e2e_sse_zero_mutation_and_default_target_skip(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "sessions")
    captured: list[AdapterContext] = []

    def _on_review_start(ctx: AdapterContext) -> None:
        if ctx.turn_id.startswith("review-"):
            rev_dir = ctx.workspace_dir / "artifacts" / "review" / ctx.turn_id
            rev_dir.mkdir(parents=True, exist_ok=True)
            (rev_dir / "audit_diff.csv").write_text(
                "metric,report_val,verified_val\nPE,25.0,26.4\n", encoding="utf-8"
            )

    scripts: list[list[AdapterEvent]] = [
        # Turn 1: Primary Codex report
        [
            AdapterEvent(
                kind="tool_result",
                data={
                    "call_id": "c-fin-1",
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
            AdapterEvent(
                kind="usage",
                data={"token_usage": {"input_tokens": 1200, "output_tokens": 400}},
            ),
            AdapterEvent(
                kind="answer_final",
                data={"text": "# 中际旭创深度报告\n当前动态 PE 为 25.0x，业绩高增 [S1]。"},
            ),
        ],
        # Review 1: Claude Code data_audit
        [
            AdapterEvent(
                kind="narration", data={"text": "正在独立重读 valuation.csv 与财报来源。"}
            ),
            AdapterEvent(
                kind="tool_result",
                data={
                    "call_id": "c-rev-1",
                    "tool_name": "mcp__rwb-datahub__get_stock_valuation",
                    "arguments": {"symbol": "300308.SZ"},
                    "status": "completed",
                    "result": {
                        "dataset_id": "ds_300308_val",
                        "title": "中际旭创 2026-12-25 估值快照",
                        "provider": "tinysoft",
                        "as_of": "2026-12-25",
                    },
                },
            ),
            AdapterEvent(kind="workspace_file_hint", data={}),
            AdapterEvent(
                kind="usage",
                data={
                    "token_usage": {
                        "input_tokens": 2500,
                        "output_tokens": 850,
                        "cache_read_tokens": 300,
                    }
                },
            ),
            AdapterEvent(
                kind="answer_delta",
                data={"text": "## 独立复核总评\n发现 PE 口径差异：原稿 25.0x，实测 26.4x [S2]。"},
            ),
        ],
        # Review 2: Antigravity red_team (target_turn_id omitted -> must target primary Turn 1, NOT Review 1!)
        [
            AdapterEvent(
                kind="usage",
                data={"token_usage": {"input_tokens": 1800, "output_tokens": 600}},
            ),
            AdapterEvent(
                kind="answer_final",
                data={"text": "## 反方质疑\n海外云厂 2027 CapEx 增速放缓风险未充分定价。"},
            ),
        ],
    ]

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _ScriptedAdapter(
            scripts, captured, on_start=_on_review_start
        ),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "deep", "title": "中际旭创复核测试"},
        )
        assert created.status_code == 201
        sid = created.json()["id"]

        # Seed workspace artifacts produced during primary research
        art_dir = store.directory(sid) / "workspace" / "artifacts"
        art_dir.mkdir(parents=True, exist_ok=True)
        (art_dir / "valuation.csv").write_text("symbol,pe\n300308.SZ,25.0\n", encoding="utf-8")
        (art_dir / "calc.py").write_text("print('25.0')\n", encoding="utf-8")
        (art_dir / "trend.chart.json").write_text(
            json.dumps({"version": 1, "type": "line", "title": "PE"}), encoding="utf-8"
        )

        # Turn 1
        t1_resp = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "分析中际旭创估值与业绩"},
        )
        assert t1_resp.status_code == 202
        t1_id = t1_resp.json()["turn_id"]
        detail_after_t1 = await _wait_for_idle(orch, sid)
        orig_t1_msg = next(
            m
            for m in detail_after_t1["messages"]
            if m["role"] == "assistant" and m["turn_id"] == t1_id
        )
        orig_t1_text = orig_t1_msg["text"]
        orig_t1_turn = next(t for t in detail_after_t1["turns"] if t["turn_id"] == t1_id)

        # Review 1: data_audit via Claude Code
        rev1_resp = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/cross-review",
            json={
                "target_turn_id": t1_id,
                "reviewer_harness_id": "builtin-claude",
                "perspective": "data_audit",
                "instructions": "重点复核 PE 估值与三季报口径",
            },
        )
        assert rev1_resp.status_code == 200
        assert rev1_resp.headers["content-type"].startswith("text/event-stream")
        sse1 = _parse_sse_events(rev1_resp.text)
        assert sse1, "Cross-review SSE stream must emit events"

        # First SSE packet MUST be turn_meta with turn_kind == "cross_review" and cross_review_meta
        first_ev_name, first_payload = sse1[0][1], sse1[0][2]
        assert first_ev_name == "turn_meta"
        assert first_payload["turn_kind"] == "cross_review"
        rev1_tid = first_payload["turn_id"]
        crm1 = first_payload["cross_review_meta"]
        assert crm1["target_turn_id"] == t1_id
        assert crm1["target_harness_id"] == "builtin-codex"
        assert crm1["reviewer_harness_id"] == "builtin-claude"
        assert crm1["reviewer_harness_name"] == "Claude Code"
        assert crm1["reviewer_model"] == "claude-sonnet-4"
        assert crm1["perspective"] == "data_audit"
        assert crm1["perspective_label"] == "数据口径与数字核验"
        assert crm1["instructions"] == "重点复核 PE 估值与三季报口径"

        event_names = [name for _, name, _ in sse1]
        assert "delta" in event_names
        assert "source" in event_names
        assert "workspace_file" in event_names
        assert "done" in event_names

        # Verify reviewer prompt fed read-only report + sources + artifacts + isolated review dir
        rev1_ctx = captured[1]
        assert orig_t1_text in rev1_ctx.prompt
        assert "ds_300308_fin" in rev1_ctx.prompt
        assert "artifacts/valuation.csv" in rev1_ctx.prompt
        assert "artifacts/calc.py" in rev1_ctx.prompt
        assert "artifacts/trend.chart.json" in rev1_ctx.prompt
        assert "重点复核 PE 估值与三季报口径" in rev1_ctx.prompt
        assert f"artifacts/review/{rev1_tid}" in rev1_ctx.system_instructions

        detail_after_rev1 = (
            await client.get(f"/api/research/fingpt-harness/sessions/{sid}")
        ).json()
        # Original session harness binding MUST NOT be overwritten
        assert detail_after_rev1["harness_id"] == "builtin-codex"
        assert detail_after_rev1["model"] == "ds/flash-fast"

        # Original turn & message MUST be 100% unchanged; NO extra user bubble inserted
        user_msgs = [m for m in detail_after_rev1["messages"] if m["role"] == "user"]
        assert len(user_msgs) == 1
        cur_t1_msg = next(
            m
            for m in detail_after_rev1["messages"]
            if m["role"] == "assistant" and m["turn_id"] == t1_id
        )
        assert cur_t1_msg["text"] == orig_t1_text
        cur_t1_turn = next(t for t in detail_after_rev1["turns"] if t["turn_id"] == t1_id)
        assert cur_t1_turn["turn_kind"] == "standard"
        assert cur_t1_turn["harness_id"] == orig_t1_turn["harness_id"]

        # New independent cross_review turn & assistant message
        rev1_turn = next(t for t in detail_after_rev1["turns"] if t["turn_id"] == rev1_tid)
        assert rev1_turn["turn_kind"] == "cross_review"
        assert rev1_turn["status"] == "completed"
        assert isinstance(rev1_turn["duration_ms"], int)
        assert rev1_turn["token_usage"]["input_tokens"] == 2500
        assert rev1_turn["token_usage"]["output_tokens"] == 850
        assert rev1_turn["token_usage"]["total_tokens"] == 3350

        rev1_msg = next(
            m
            for m in detail_after_rev1["messages"]
            if m["role"] == "assistant" and m["turn_id"] == rev1_tid
        )
        assert rev1_msg["turn_kind"] == "cross_review"
        assert rev1_msg["cross_review_meta"]["perspective"] == "data_audit"
        assert "26.4x" in rev1_msg["text"]

        # Attribution checks on timeline, steps, sources, and workspace_files
        rev1_tl = [t for t in detail_after_rev1["timeline"] if t["turn_id"] == rev1_tid]
        assert rev1_tl and all(t.get("agent_label") == "独立复核 · Claude Code" for t in rev1_tl)
        rev1_src = [s for s in detail_after_rev1["sources"] if s["turn_id"] == rev1_tid]
        assert len(rev1_src) == 1
        assert rev1_src[0]["agent_label"] == "独立复核 · Claude Code"
        assert rev1_src[0]["harness_id"] == "builtin-claude"

        audit_file = next(
            f for f in detail_after_rev1["workspace_files"] if f["path"].endswith("audit_diff.csv")
        )
        assert audit_file["agent_label"] == "独立复核 · Claude Code"
        assert audit_file["harness_id"] == "builtin-claude"
        assert audit_file["model_id"] == "claude-sonnet-4"

        # Review 2: omit target_turn_id -> must default to primary Turn 1 (skipping Review 1)
        # Also verify Antigravity (agy) display name is normalized to "Antigravity".
        rev2_resp = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/cross-review",
            json={
                "reviewer_harness_id": "builtin-agy",
                "perspective": "red_team",
            },
        )
        assert rev2_resp.status_code == 200
        sse2 = _parse_sse_events(rev2_resp.text)
        assert sse2[0][1] == "turn_meta"
        crm2 = sse2[0][2]["cross_review_meta"]
        assert crm2["target_turn_id"] == t1_id
        assert crm2["perspective"] == "red_team"
        assert crm2["perspective_label"] == "反方质疑与逻辑漏洞"
        assert crm2["reviewer_harness_name"] == "Antigravity"


@pytest.mark.asyncio
async def test_cross_review_access_and_validation_guards(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "sessions")
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(unready_ids={"builtin-claude"}),
        adapter_factory=lambda _spec: _ScriptedAdapter([], []),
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

        # 1. No completed report yet -> 422 no_reviewable_turn
        no_rep = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/cross-review",
            json={"reviewer_harness_id": "builtin-codex", "perspective": "comprehensive"},
        )
        assert no_rep.status_code == 422
        assert no_rep.json()["error"]["code"] == "no_reviewable_turn"

        # 2. Unready reviewer -> 503 harness_not_ready
        unready = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/cross-review",
            json={"reviewer_harness_id": "builtin-claude", "perspective": "data_audit"},
        )
        assert unready.status_code == 503
        assert unready.json()["error"]["code"] == "harness_not_ready"

        # 3. Builtin engine forbidden -> 409 harness_family_mismatch
        builtin_err = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/cross-review",
            json={"reviewer_harness_id": "alphadesk", "perspective": "red_team"},
        )
        assert builtin_err.status_code == 409
        assert builtin_err.json()["error"]["code"] == "harness_family_mismatch"

        # 4. Extra forbidden field -> 422
        extra_err = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/cross-review",
            json={
                "reviewer_harness_id": "builtin-codex",
                "perspective": "comprehensive",
                "unknown_field": 123,
            },
        )
        assert extra_err.status_code == 422

        # 5. Missing target_turn_id explicitly -> 404 target_turn_not_found
        not_found = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/cross-review",
            json={
                "target_turn_id": "turn-does-not-exist",
                "reviewer_harness_id": "builtin-codex",
                "perspective": "comprehensive",
            },
        )
        assert not_found.status_code == 404
        assert not_found.json()["error"]["code"] == "target_turn_not_found"

        # 6. Primary-only guard -> 403 external_harness_forbidden
        monkeypatch.setenv("RWB_EXTERNAL_HARNESS_DISABLED", "1")
        forbidden = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/cross-review",
            json={"reviewer_harness_id": "builtin-codex", "perspective": "comprehensive"},
        )
        assert forbidden.status_code == 403
        assert forbidden.json()["error"]["code"] == "external_harness_forbidden"


@pytest.mark.asyncio
async def test_cross_review_stop_cancellation_and_busy_guard(tmp_path: Path) -> None:
    store = Store(tmp_path / "sessions")
    captured: list[AdapterContext] = []
    started_ev = asyncio.Event()
    cancellable = _CancellableAdapter(started_ev, captured)
    primary_scripts = [[AdapterEvent("answer_final", {"text": "# 原始研究报告\n核心结论 A。"})]]

    def _factory(spec: dict[str, Any]) -> HarnessAdapter:
        if spec["id"] == "builtin-claude":
            return cancellable
        return _ScriptedAdapter(primary_scripts, captured)

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=_factory,
        stop_grace_seconds=0.2,
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)

    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "deep"},
        )
        sid = created.json()["id"]

        t1 = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "研究报告"},
        )
        assert t1.status_code == 202
        t1_id = t1.json()["turn_id"]
        await _wait_for_idle(orch, sid)

        # Start slow cross-review directly via orchestrator so we can concurrently test 409 busy + /stop
        rev_tid, after_seq = await orch.start_cross_review(
            sid,
            target_turn_id=t1_id,
            reviewer_harness_id="builtin-claude",
            perspective="comprehensive",
        )
        await asyncio.wait_for(started_ev.wait(), timeout=3.0)

        # Concurrent cross-review while busy -> 409 session_busy
        busy = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/cross-review",
            json={"reviewer_harness_id": "builtin-agy", "perspective": "red_team"},
        )
        assert busy.status_code == 409
        assert busy.json()["error"]["code"] == "session_busy"

        # Stop via HTTP /stop
        stop_resp = await client.post(f"/api/research/fingpt-harness/sessions/{sid}/stop")
        assert stop_resp.status_code == 200
        assert stop_resp.json()["stopped"] is True
        assert stop_resp.json()["status"] == "cancelled"
        assert cancellable.stop_called is True

        # Replay via /stream?after_seq=&turn_id=
        replay = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/stream",
            params={"after_seq": after_seq, "turn_id": rev_tid},
        )
        assert replay.status_code == 200
        ev_names = [name for _, name, _ in _parse_sse_events(replay.text)]
        assert "turn_meta" in ev_names
        assert "cancelled" in ev_names
        assert "done" in ev_names

        # Partial artifact preserved & original report untouched
        detail = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        assert any(f["path"].endswith("partial_notes.md") for f in detail["workspace_files"])
        orig_msg = next(
            m for m in detail["messages"] if m["role"] == "assistant" and m["turn_id"] == t1_id
        )
        assert orig_msg["text"] == "# 原始研究报告\n核心结论 A。"
