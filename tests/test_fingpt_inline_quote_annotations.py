"""Offline tests for FinGPT Inline Quote Tokens & Multi-Quote Annotations."""

from __future__ import annotations

from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.research_web.fingpt_harness.adapters.base import AdapterContext, HarnessAdapter
from app.research_web.fingpt_harness.events import (
    AdapterEvent,
    normalize_focus_selection,
    normalize_focus_selections,
    normalize_inline_tokens,
)
from app.research_web.fingpt_harness.orchestrator import (
    FinGPTHarnessOrchestrator,
    build_focus_selection_block,
)
from app.research_web.fingpt_harness.routes import create_router
from app.research_web.store import Store

_ACTION_HEADERS = {"X-Research-User-Action": "?1"}


class _FakeRegistry:
    def is_allowed(self) -> bool:
        return True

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
        ]

    def get_harness(self, harness_id: str) -> dict[str, Any] | None:
        return next((h for h in self.list_harnesses() if h["id"] == harness_id), None)


class _RecordingAdapter(HarnessAdapter):
    adapter_type = "generic_cli"
    supports_native_resume = False

    def __init__(self, recorded_contexts: list[AdapterContext]) -> None:
        super().__init__()
        self.recorded = recorded_contexts

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        self.recorded.append(ctx)
        yield AdapterEvent(kind="answer_final", data={"text": "已逐条核对完毕。"})

    async def stop(self, *, grace_seconds: float = 2.0) -> None:
        return None


def test_normalize_and_build_multi_quote_block_and_inline_tokens() -> None:
    single = normalize_focus_selection(
        {"text": "  PE-TTM 23.5x  ", "note": "  核查过去五年分位  ", "heading": "估值分析"}
    )
    assert single is not None
    assert single["text"] == "PE-TTM 23.5x"
    assert single["note"] == "核查过去五年分位"
    assert single["heading"] == "估值分析"

    items = normalize_focus_selections(
        [
            {"text": "片段 A", "note": "批注一", "heading": "一、景气度"},
            {"text": "片段 B", "note": "批注二"},
            {"text": "   "},
        ]
    )
    assert len(items) == 2
    block = build_focus_selection_block(None, items)
    assert "定向引用与批注契约" in block
    assert "划选 2 处片段" in block
    assert "### 引用 1（所属章节：一、景气度）" in block
    assert "> 片段 A" in block
    assert "用户批注：批注一" in block
    assert "### 引用 2" in block
    assert "用户批注：批注二" in block

    tokens = normalize_inline_tokens(
        [
            {
                "kind": "quote",
                "id": "q-1",
                "text": "片段 A",
                "note": "批注一",
                "heading": "一、景气度",
                "turn_id": "t-1",
                "label": "批注一",
            },
            {"kind": "text", "text": " 请结合最新季报展开"},
        ]
    )
    assert len(tokens) == 2
    assert tokens[0]["kind"] == "quote"
    assert tokens[0]["note"] == "批注一"
    assert tokens[0]["heading"] == "一、景气度"
    assert tokens[0]["turn_id"] == "t-1"


@pytest.mark.asyncio
async def test_multi_quote_turn_persists_inline_quote_tokens_and_compiles_prompt(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "rw")
    recorded: list[AdapterContext] = []

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _RecordingAdapter(recorded),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))

    created = orch.create_session(title="今日市场行情", harness_id="builtin-codex")
    sid = created["id"]

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_turn = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            headers=_ACTION_HEADERS,
            json={
                "prompt": "请结合最新季报展开",
                "focus_selections": [
                    {"text": "偏弱震荡", "note": "批注一", "heading": "五、午后展望"},
                    {"text": "防御特征明显", "note": "批注二"},
                ],
                "inline_tokens": [
                    {
                        "kind": "quote",
                        "id": "q-1",
                        "text": "偏弱震荡",
                        "note": "批注一",
                        "heading": "五、午后展望",
                        "label": "批注一",
                    },
                    {
                        "kind": "quote",
                        "id": "q-2",
                        "text": "防御特征明显",
                        "note": "批注二",
                        "label": "批注二",
                    },
                    {"kind": "text", "text": " 请结合最新季报展开"},
                ],
            },
        )
        assert r_turn.status_code == 202
        await orch.close()

    assert len(recorded) == 1
    main_ctx = recorded[0]
    assert "批注一" in main_ctx.prompt
    assert "批注二" in main_ctx.prompt
    assert "划选 2 处片段" in main_ctx.prompt

    ledger = orch.ledgers.load(sid, store.directory(sid))
    user_msg = ledger["messages"][0]
    assert len(user_msg["focus_selections"]) == 2
    assert user_msg["inline_tokens"][0]["kind"] == "quote"
    assert user_msg["inline_tokens"][0]["note"] == "批注一"
