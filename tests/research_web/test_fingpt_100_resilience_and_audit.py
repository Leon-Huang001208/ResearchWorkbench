"""Offline tests for FinGPT 100/100 resilience & auditability: SSE replay/resume, mid-run steer, citation alignment & chart lineage."""

from __future__ import annotations

import asyncio
import json
from collections.abc import AsyncIterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.research_web.fingpt_harness.adapters.base import AdapterContext, HarnessAdapter
from app.research_web.fingpt_harness.events import (
    AdapterEvent,
    align_report_citations,
    append_source,
    empty_ledger,
)
from app.research_web.fingpt_harness.orchestrator import FinGPTHarnessOrchestrator
from app.research_web.fingpt_harness.routes import create_router
from app.research_web.store import Store


class _FakeRegistry:
    def list_harnesses(self) -> list[dict[str, Any]]:
        return [
            {
                "id": "codex",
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
            }
        ]

    def get_harness(self, harness_id: str) -> dict[str, Any] | None:
        return next((h for h in self.list_harnesses() if h["id"] == harness_id), None)


def _parse_sse_frames(raw_text: str) -> list[tuple[int | None, str, dict[str, Any]]]:
    frames: list[tuple[int | None, str, dict[str, Any]]] = []
    for block in raw_text.replace("\r\n", "\n").split("\n\n"):
        lines = [ln for ln in block.split("\n") if ln and not ln.startswith(":")]
        if not lines:
            continue
        ev_id: int | None = None
        ev_name = "message"
        data_lines: list[str] = []
        for ln in lines:
            if ln.startswith("id:"):
                val = ln[3:].strip()
                if val.isdigit():
                    ev_id = int(val)
            elif ln.startswith("event:"):
                ev_name = ln[6:].strip()
            elif ln.startswith("data:"):
                data_lines.append(ln[5:].strip())
        if data_lines:
            frames.append((ev_id, ev_name, json.loads("\n".join(data_lines))))
    return frames


class _ScriptedStreamingAdapter(HarnessAdapter):
    """Deterministic fake adapter supporting pause barriers, file writes, and clean stop()."""

    adapter_type = "codex"
    supports_native_resume = True

    def __init__(self, script_fn: Any) -> None:
        self._script_fn = script_fn
        self.stopped = False
        self._stop_event = asyncio.Event()

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        async for ev in self._script_fn(ctx, self._stop_event):
            if self._stop_event.is_set():
                return
            yield ev

    async def stop(self, *, grace_seconds: float = 2.0) -> None:
        self.stopped = True
        self._stop_event.set()


@pytest.mark.asyncio
async def test_sse_ring_buffer_seq_replay_resume_and_completed_stream(tmp_path: Path) -> None:
    gate = asyncio.Event()

    async def _script(
        ctx: AdapterContext, stop_event: asyncio.Event
    ) -> AsyncIterator[AdapterEvent]:
        yield AdapterEvent(
            "plan",
            {"items": [{"id": "p1", "title": "核对估值指标", "status": "in_progress"}]},
        )
        yield AdapterEvent("answer_delta", {"text": "第一段分析："})
        # Wait until client #1 has read the first batch before emitting the rest.
        await asyncio.wait_for(gate.wait(), timeout=5.0)
        yield AdapterEvent(
            "source",
            {
                "source_kind": "web",
                "title": "理杏仁茅台 PE",
                "url": "https://www.lixinger.com/equity/600519/pe-ttm",
            },
        )
        yield AdapterEvent(
            "answer_delta",
            {
                "text": "详见 [理杏仁](https://www.lixinger.com/equity/600519/pe-ttm?utm_source=test)。"
            },
        )
        yield AdapterEvent(
            "usage",
            {"token_usage": {"input_tokens": 500, "output_tokens": 120, "total_tokens": 620}},
        )
        yield AdapterEvent(
            "answer_final",
            {
                "text": "第一段分析：详见 [理杏仁](https://www.lixinger.com/equity/600519/pe-ttm?utm_source=test)。"
            },
        )

    store = Store(tmp_path / "sessions_sse")
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _ScriptedStreamingAdapter(_script),
    )
    created = orch.create_session(harness_id="codex", model="ds/flash-fast", mode="deep")
    sid = created["id"]

    app = FastAPI()
    app.state.research = SimpleNamespace(store=store, fingpt_harness=orch, service_only=False)
    app.include_router(create_router(lambda _req: orch))

    started = await orch.start_turn(sid, prompt="测试 SSE 断线重连")
    turn_id = started["turn_id"]

    # Wait briefly for the first delta to land in the ring buffer.
    for _ in range(40):
        if orch.detail(sid)["last_event_seq"] >= 4:
            break
        await asyncio.sleep(0.02)

    mid_detail = orch.detail(sid)
    assert mid_detail["active_turn_id"] == turn_id
    mid_seq = mid_detail["last_event_seq"]
    assert mid_seq >= 4

    # Client #1 reads from after_seq=0 up to mid_seq, then "disconnects"
    part1: list[tuple[str, dict[str, Any]]] = []
    async for ev_name, payload in orch.stream_session_events(sid, after_seq=0, turn_id=turn_id):
        if ev_name == "heartbeat" or payload is None:
            continue
        part1.append((ev_name, payload))
        if int(payload.get("seq") or 0) >= mid_seq:
            break

    seqs_1 = [int(p["seq"]) for _, p in part1]
    assert seqs_1 == sorted(seqs_1) and len(set(seqs_1)) == len(seqs_1)
    watermark = seqs_1[-1]

    # Release the second half of the turn while Client #2 reconnects via HTTP GET /stream?after_seq=<watermark>
    gate.set()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        resp = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/stream",
            params={"after_seq": watermark, "turn_id": turn_id},
        )
        assert resp.status_code == 200
        assert "text/event-stream" in resp.headers["content-type"]
        frames_2 = _parse_sse_frames(resp.text)

        seqs_2 = [int(payload["seq"]) for _eid, _name, payload in frames_2]
        assert seqs_2, "Expected replayed/live frames after watermark"
        assert all(s > watermark for s in seqs_2), f"Duplicate seqs found: {seqs_2} <= {watermark}"
        assert seqs_2 == sorted(seqs_2) and len(set(seqs_2)) == len(seqs_2)
        assert frames_2[-1][1] == "done"
        assert frames_2[-1][2]["status"] == "completed"

        # Verify post-hoc citation alignment applied to finalized report text
        final_detail = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        assert final_detail["active_turn_id"] is None
        assert final_detail["last_event_seq"] >= seqs_2[-1]
        assistant_msg = [m for m in final_detail["messages"] if m["role"] == "assistant"][-1]
        assert "[S1]" in assistant_msg["text"]

        # Reconnecting AFTER completion with after_seq == last_event_seq emits synthetic turn_meta + done and closes
        resp_after = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/stream",
            params={"after_seq": final_detail["last_event_seq"], "turn_id": turn_id},
        )
        assert resp_after.status_code == 200
        frames_after = _parse_sse_frames(resp_after.text)
        ev_names_after = [name for _eid, name, _p in frames_after]
        assert "turn_meta" in ev_names_after
        assert ev_names_after[-1] == "done"

    await orch.close()


@pytest.mark.asyncio
async def test_mid_run_steer_interrupts_preserves_partials_and_streams_continuation(
    tmp_path: Path,
) -> None:
    turn1_ready = asyncio.Event()
    recorded_prompts: list[str] = []
    adapters_created: list[_ScriptedStreamingAdapter] = []

    async def _script_turn1(
        ctx: AdapterContext, stop_event: asyncio.Event
    ) -> AsyncIterator[AdapterEvent]:
        recorded_prompts.append(ctx.prompt)
        # Write a partial workspace artifact and emit a partial source/step before stalling.
        (ctx.workspace_dir / "artifacts" / "partial_data.csv").write_text(
            "ticker,fcf\n600519.SH,520.3\n", encoding="utf-8"
        )
        yield AdapterEvent(
            "tool_call",
            {
                "id": "step-t1",
                "title": "拉取初步数据",
                "tool_name": "get_fcf",
                "status": "completed",
            },
        )
        yield AdapterEvent(
            "source",
            {
                "source_kind": "datahub",
                "title": "茅台自由现金流快照",
                "dataset_id": "ds_fcf_600519",
                "provider": "DataHub",
            },
        )
        yield AdapterEvent("answer_delta", {"text": "初步草稿..."})
        turn1_ready.set()
        try:
            await asyncio.wait_for(stop_event.wait(), timeout=10.0)
        except TimeoutError:
            pass

    async def _script_turn2(
        ctx: AdapterContext, stop_event: asyncio.Event
    ) -> AsyncIterator[AdapterEvent]:
        recorded_prompts.append(ctx.prompt)
        yield AdapterEvent("answer_delta", {"text": "已按纠偏要求聚焦 2026Q3 现金流与分红对比。"})
        yield AdapterEvent(
            "usage",
            {"token_usage": {"input_tokens": 300, "output_tokens": 90, "total_tokens": 390}},
        )
        yield AdapterEvent("answer_final", {"text": "已按纠偏要求聚焦 2026Q3 现金流与分红对比。"})

    scripts = [_script_turn1, _script_turn2]

    def _factory(_spec: dict[str, Any]) -> HarnessAdapter:
        fn = scripts.pop(0) if scripts else _script_turn2
        ad = _ScriptedStreamingAdapter(fn)
        adapters_created.append(ad)
        return ad

    store = Store(tmp_path / "sessions_steer")
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=_factory,
    )
    created = orch.create_session(harness_id="codex", model="ds/flash-fast", mode="agent")
    sid = created["id"]

    app = FastAPI()
    app.state.research = SimpleNamespace(store=store, fingpt_harness=orch, service_only=False)
    app.include_router(create_router(lambda _req: orch))

    # Start Turn 1 and wait until partial artifact + source are recorded.
    started_t1 = await orch.start_turn(sid, prompt="分析贵州茅台长期估值")
    await asyncio.wait_for(turn1_ready.wait(), timeout=5.0)
    await asyncio.sleep(0.05)

    # Mid-run steer via POST /sessions/{sid}/steer
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        steer_resp = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/steer",
            json={"instruction": "改用 2026Q3 最新口径，重点对比自由现金流与分红率"},
        )
        assert steer_resp.status_code == 200, steer_resp.text
        assert "text/event-stream" in steer_resp.headers["content-type"]

        frames = _parse_sse_frames(steer_resp.text)
        ev_names = [name for _eid, name, _p in frames]
        assert "steered" in ev_names
        assert "delta" in ev_names
        assert ev_names[-1] == "done"
        seqs = [int(p["seq"]) for _eid, _n, p in frames]
        assert seqs == sorted(seqs) and len(set(seqs)) == len(seqs)

        # Turn 1 adapter was cleanly stopped; partial artifact & DataHub source preserved
        assert adapters_created[0].stopped is True
        detail = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        assert len(detail["turns"]) == 2
        assert detail["turns"][0]["turn_id"] == started_t1["turn_id"]
        assert detail["turns"][0]["status"] == "cancelled"
        assert detail["turns"][1]["status"] == "completed"
        assert any(s.get("kind") == "steered" for s in detail["steps"])
        assert any(s.get("dataset_id") == "ds_fcf_600519" for s in detail["sources"])
        assert any(f.get("path") == "artifacts/partial_data.csv" for f in detail["artifact_files"])

        # Continuation prompt explicitly included steering instruction & preserved workspace file
        assert len(recorded_prompts) == 2
        assert "改用 2026Q3 最新口径" in recorded_prompts[1]
        assert "artifacts/partial_data.csv" in recorded_prompts[1]

    await orch.close()


def test_align_report_citations_skips_code_and_images_and_is_idempotent() -> None:
    sources = [
        {
            "id": "S1",
            "source_kind": "web",
            "title": "理杏仁估值页",
            "url": "https://www.lixinger.com/equity/600519/pe-ttm",
        },
        {
            "id": "S2",
            "source_kind": "web",
            "title": "中财网茅台行情",
            "url": "https://quote.cfi.cn/quote.aspx?stockcode=600519",
            "alias_urls": ["https://gg.cfi.cn/quote1243_600519.html"],
        },
    ]
    md = (
        "# 研报正文\n\n"
        "参考 [理杏仁 PE](https://WWW.LIXINGER.COM/equity/600519/pe-ttm/?utm_source=x#top) 的数据，"
        "以及裸链接 https://gg.cfi.cn/quote1243_600519.html。\n\n"
        "已标注的 [理杏仁](https://www.lixinger.com/equity/600519/pe-ttm) [S1] 不重复标注。\n\n"
        "图片不应标注：![行情图](https://www.lixinger.com/equity/600519/pe-ttm)\n\n"
        "行内代码不应标注：`https://www.lixinger.com/equity/600519/pe-ttm`\n\n"
        "```python\n"
        'URL = "https://www.lixinger.com/equity/600519/pe-ttm"\n'
        "```\n"
    )
    aligned = align_report_citations(md, sources)
    assert (
        "[理杏仁 PE](https://WWW.LIXINGER.COM/equity/600519/pe-ttm/?utm_source=x#top) [S1]"
        in aligned
    )
    assert "https://gg.cfi.cn/quote1243_600519.html [S2]。" in aligned
    assert "[S1] [S1]" not in aligned
    assert "![行情图](https://www.lixinger.com/equity/600519/pe-ttm) [S1]" not in aligned
    assert "`https://www.lixinger.com/equity/600519/pe-ttm` [S1]" not in aligned
    assert 'URL = "https://www.lixinger.com/equity/600519/pe-ttm"\n' in aligned
    # Idempotency check
    assert align_report_citations(aligned, sources) == aligned


def test_deterministic_chart_lineage_and_security_openapi_guards(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    store = Store(tmp_path / "sessions_lineage")
    orch = FinGPTHarnessOrchestrator(store, harness_registry=_FakeRegistry())
    created = orch.create_session(harness_id="codex", model="ds/flash-fast", mode="agent")
    sid = created["id"]
    ws = orch._workspace(sid)

    # Seed script, data files, linked chart, and orphan chart
    (ws.root / "uploads" / "raw_q3.xlsx").write_bytes(b"xlsx-bytes")
    (ws.root / "artifacts" / "valuation_metrics.csv").write_text(
        "ticker,pe\n600519.SH,23.1\n", encoding="utf-8"
    )
    (ws.root / "artifacts" / "valuation_comparison.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (ws.root / "artifacts" / "orphan_diagram.png").write_bytes(b"\x89PNG\r\n\x1a\n")
    (ws.root / "artifacts" / "analyze_comparison.py").write_text(
        "import pandas as pd\n"
        'df1 = pd.read_csv("artifacts/valuation_metrics.csv")\n'
        'df2 = pd.read_excel("uploads/raw_q3.xlsx")\n'
        'plt.savefig("artifacts/valuation_comparison.png", dpi=220)\n',
        encoding="utf-8",
    )

    detail = orch.detail(sid)
    by_path = {f["path"]: f for f in detail["artifact_files"]}
    assert by_path["artifacts/valuation_comparison.png"]["lineage"] == {
        "script_path": "artifacts/analyze_comparison.py",
        "data_paths": ["artifacts/valuation_metrics.csv", "uploads/raw_q3.xlsx"],
    }
    assert "lineage" not in by_path["artifacts/orphan_diagram.png"]

    # Verify detail() also aligns citations on persisted completed messages
    session_root = store.directory(sid)
    ledger = empty_ledger()
    append_source(
        ledger,
        turn_id="t1",
        source_kind="web",
        title="理杏仁",
        url="https://www.lixinger.com/equity/600519/pe-ttm",
    )
    ledger["messages"].append(
        {
            "id": "a1",
            "turn_id": "t1",
            "role": "assistant",
            "text": "详见 [估值页](https://www.lixinger.com/equity/600519/pe-ttm)。",
            "streaming": False,
        }
    )
    orch.ledgers.save(sid, session_root, ledger)
    aligned_detail = orch.detail(sid)
    assert "[S1]" in aligned_detail["messages"][0]["text"]

    # Security & OpenAPI checks on /stream and /steer
    from fastapi.testclient import TestClient

    app = FastAPI()
    app.state.research = SimpleNamespace(store=store, fingpt_harness=orch, service_only=False)
    app.include_router(create_router(lambda _req: orch))
    client = TestClient(app)

    # Extra unknown field -> 422
    r_bad = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/steer",
        json={"instruction": "ok", "unknown_field": True},
    )
    assert r_bad.status_code == 422

    # Non-primary multiuser tenant -> 403 fail-closed on both /stream and /steer
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
    r_stream_403 = client.get(f"/api/research/fingpt-harness/sessions/{sid}/stream")
    assert r_stream_403.status_code == 403
    assert r_stream_403.json()["error"]["code"] == "external_harness_forbidden"

    r_steer_403 = client.post(
        f"/api/research/fingpt-harness/sessions/{sid}/steer",
        json={"instruction": "steer attempt"},
    )
    assert r_steer_403.status_code == 403
    assert r_steer_403.json()["error"]["code"] == "external_harness_forbidden"

    # OpenAPI param docs compliance on every Path/Query param
    schema = app.openapi()
    for path_str, ops in schema.get("paths", {}).items():
        for method, spec in ops.items():
            for param in spec.get("parameters", []):
                assert str(
                    param.get("description") or ""
                ).strip(), f"Missing OpenAPI description on {method.upper()} {path_str} param {param.get('name')}"
