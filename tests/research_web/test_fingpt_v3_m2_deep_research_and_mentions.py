"""Offline tests for FinGPT V3-M2: deep_research toggle, /plan, 2-level todo_tree, @ mentions, inline tokens, and as_of validation."""

from __future__ import annotations

import asyncio
import hashlib
import json
import time
from collections.abc import AsyncIterator
from datetime import date, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.research_web.fingpt_harness.adapters.base import AdapterContext, HarnessAdapter
from app.research_web.fingpt_harness.events import (
    INVALID_AS_OF_MESSAGE,
    AdapterEvent,
)
from app.research_web.fingpt_harness.notes import (
    parse_todo_markdown,
    parse_todo_tree,
)
from app.research_web.fingpt_harness.orchestrator import (
    FinGPTHarnessOrchestrator,
    build_mode_instructions,
)
from app.research_web.fingpt_harness.routes import create_router
from app.research_web.fingpt_harness.workspace import mode_permission_policy
from app.research_web.store import Store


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


class _RecordingAdapter(HarnessAdapter):
    adapter_type = "generic_cli"
    supports_native_resume = False

    def __init__(self, handler: Any) -> None:
        super().__init__()
        self._handler = handler

    async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        async for ev in self._handler(ctx):
            yield ev


async def _wait_for_idle(
    orch: FinGPTHarnessOrchestrator, sid: str, timeout: float = 6.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = orch.detail(sid)
        if detail["status"] != "running" and detail["active_turn_id"] is None:
            return detail
        await asyncio.sleep(0.02)
    raise AssertionError(f"Session did not settle in {timeout}s: {orch.detail(sid)}")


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


class _FakeLibraryPicker:
    async def search_knowledge(self, query: str = "", *, limit: int = 20) -> dict[str, Any]:
        docs = [
            {
                "source_type": "knowledge",
                "source_id": "kb-doc-1",
                "title": "贵州茅台渠道调研纪要.pdf",
                "version": "v2",
                "kb_name": "消费投研库",
                "format": "pdf",
                "available": True,
            },
            {
                "source_type": "knowledge",
                "source_id": "kb-doc-2",
                "title": "AI 光模块需求测算.md",
                "version": "v1",
                "kb_name": "科技行业库",
                "format": "md",
                "available": True,
            },
        ]
        q = query.strip().lower()
        items = [d for d in docs if not q or q in f"{d['title']} {d['kb_name']}".lower()]
        return {"items": items[:limit]}

    def search_reports(
        self, query: str = "", *, limit: int = 20, request: Any = None
    ) -> dict[str, Any]:
        _ = request
        reports = [
            {
                "source_type": "report",
                "source_id": "run-rpt-1",
                "title": "白酒行业季度跟踪 (2026Q3)",
                "version": "rev3",
                "period_label": "2026Q3",
                "format": "md",
                "available": True,
            }
        ]
        q = query.strip().lower()
        items = [r for r in reports if not q or q in f"{r['title']} {r['period_label']}".lower()]
        return {"items": items[:limit]}

    async def freeze_reference_to_workspace(
        self,
        workspace: Any,
        *,
        source_type: str,
        source_id: str,
        version: str | None = None,
        title: str | None = None,
        request: Any = None,
    ) -> dict[str, Any]:
        _ = request
        rel = f"references/{source_type}_{source_id}.md"
        target = workspace.resolve_safe_path(rel, must_exist=False)
        content = (
            f"# {title or source_id}\n\n只读冻结来源内容 ({source_type}:{source_id})。\n".encode()
        )
        target.write_bytes(content)
        return {
            "path": rel,
            "source_type": source_type,
            "source_id": source_id,
            "version": version or "v1",
            "title": title or source_id,
            "sha256": hashlib.sha256(content).hexdigest(),
            "included_in_turn": True,
        }


class _FakeDirectory:
    def search(self, query: str, limit: int = 20) -> dict[str, Any]:
        rows = [
            {
                "asset": "600519.SH",
                "code": "600519",
                "name": "贵州茅台",
                "market": "CN",
                "asset_type": "stock",
            },
            {
                "asset": "00700.HK",
                "code": "00700",
                "name": "腾讯控股",
                "market": "HK",
                "asset_type": "stock",
            },
        ]
        q = query.strip().lower()
        matched = [
            r
            for r in rows
            if q in r["asset"].lower() or q in r["code"].lower() or q in r["name"].lower()
        ]
        return {"items": matched[:limit]}


@pytest.mark.asyncio
async def test_deep_research_toggle_mode_compat_and_adaptive_prompting(tmp_path: Path) -> None:
    store = Store(tmp_path / "sessions")
    captured_ctxs: list[AdapterContext] = []

    async def _handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        captured_ctxs.append(ctx)
        if ctx.turn_id.endswith("-plan"):
            yield AdapterEvent(
                "answer_final",
                {
                    "text": json.dumps(
                        {
                            "plan_summary": "将一级专题分配给并行协作者",
                            "subtasks": [
                                {
                                    "worker_index": 0,
                                    "role": "专题 1：财务质量",
                                    "title": "拆解 1.1 ROE 与 1.2 现金流",
                                    "instructions": "完成专题 1 全部子问",
                                }
                            ],
                        },
                        ensure_ascii=False,
                    )
                },
            )
            return
        yield AdapterEvent("answer_final", {"text": "已完成分析。"})

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _RecordingAdapter(_handler),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))

    # Preserve mode_permission_policy("quick") attributes for existing unit tests
    q_pol = mode_permission_policy("quick")
    assert q_pol.allow_write_artifacts is False
    assert q_pol.codex_sandbox == "read-only"

    # Direct build_mode_instructions verification
    quick_inst = build_mode_instructions("quick", workspace_dir=tmp_path, deep_research=False)
    assert "deep_research=false" in quick_inst
    assert "严禁为简单或中等问答强行创建 `artifacts/todo.md`" in quick_inst

    deep_inst = build_mode_instructions("agent", workspace_dir=tmp_path, deep_research=True)
    assert "deep_research=true" in deep_inst
    assert "artifacts/todo.md" in deep_inst
    assert "artifacts/notes/" in deep_inst
    assert "1.1" in deep_inst

    plan_inst = build_mode_instructions(
        "quick", workspace_dir=tmp_path, deep_research=False, plan_first=True
    )
    assert "/plan" in plan_inst
    assert "轻量只读核查" in plan_inst
    assert "询问用户确认" in plan_inst

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Default session creation (no mode, no deep_research) -> deep_research=False, mode="quick"
        r1 = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex"},
        )
        assert r1.status_code == 201
        s1 = r1.json()
        assert s1["deep_research"] is False
        assert s1["mode"] == "quick"

        # 2. deep_research=True without mode -> mode="agent", deep_research=True
        r2 = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "deep_research": True},
        )
        assert r2.status_code == 201
        s2 = r2.json()
        assert s2["deep_research"] is True
        assert s2["mode"] == "agent"

        # 3. Legacy mode="deep" without deep_research -> maps to deep_research=True, mode="deep"
        r3 = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "deep"},
        )
        assert r3.status_code == 201
        s3 = r3.json()
        assert s3["deep_research"] is True
        assert s3["mode"] == "deep"

        # 4. deep_research=False overrides legacy mode="agent" -> mode="quick", deep_research=False
        r4 = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "agent", "deep_research": False},
        )
        assert r4.status_code == 201
        s4 = r4.json()
        assert s4["deep_research"] is False
        assert s4["mode"] == "quick"

        # Session list summary also exposes deep_research
        listed = (await client.get("/api/research/fingpt-harness/sessions")).json()["items"]
        by_id = {item["id"]: item for item in listed}
        assert by_id[s1["id"]]["deep_research"] is False
        assert by_id[s2["id"]]["deep_research"] is True
        assert by_id[s3["id"]]["deep_research"] is True

        # 5. PUT /harness toggles deep_research
        sw = await client.put(
            f"/api/research/fingpt-harness/sessions/{s1['id']}/harness",
            json={"harness_id": "builtin-codex", "deep_research": True},
        )
        assert sw.status_code == 200
        assert sw.json()["deep_research"] is True
        assert sw.json()["mode"] == "agent"

        # 6. Turn with deep_research=False -> quick adaptive prompt forbidding forced todo.md
        captured_ctxs.clear()
        t_quick = await client.post(
            f"/api/research/fingpt-harness/sessions/{s1['id']}/turns",
            json={"prompt": "茅台今天收盘价多少？", "deep_research": False},
        )
        assert t_quick.status_code == 202
        d_quick = await _wait_for_idle(orch, s1["id"])
        assert d_quick["deep_research"] is False
        assert d_quick["turns"][-1]["deep_research"] is False
        assert d_quick["turns"][-1]["plan_first"] is False
        assert (
            "严禁为简单或中等问答强行创建 `artifacts/todo.md`"
            in captured_ctxs[-1].system_instructions
        )

        # 7. Turn with plan_first=True (/plan) -> read-only outline instructions
        captured_ctxs.clear()
        t_plan = await client.post(
            f"/api/research/fingpt-harness/sessions/{s1['id']}/turns",
            json={"prompt": "梳理宁德时代出海欧洲研究框架", "plan_first": True},
        )
        assert t_plan.status_code == 202
        d_plan = await _wait_for_idle(orch, s1["id"])
        assert d_plan["turns"][-1]["plan_first"] is True
        assert "/plan" in captured_ctxs[-1].system_instructions
        assert "询问用户确认" in captured_ctxs[-1].system_instructions

        # 8. Turn with deep_research=True + collaboration.enabled=True -> Level-1 topic distribution prompt
        captured_ctxs.clear()
        t_deep_collab = await client.post(
            f"/api/research/fingpt-harness/sessions/{s1['id']}/turns",
            json={
                "prompt": "深度研究贵州茅台渠道与估值",
                "deep_research": True,
                "collaboration": {
                    "enabled": True,
                    "workers": [{"harness_id": "builtin-claude"}],
                },
            },
        )
        assert t_deep_collab.status_code == 202
        d_dc = await _wait_for_idle(orch, s1["id"])
        assert d_dc["deep_research"] is True
        assert d_dc["turns"][-1]["turn_kind"] == "collaboration"
        plan_ctx = next(c for c in captured_ctxs if c.turn_id.endswith("-plan"))
        synth_ctx = next(c for c in captured_ctxs if c.turn_id.endswith("-synth"))
        assert "一级主专题" in plan_ctx.system_instructions
        assert "artifacts/todo.md" in synth_ctx.system_instructions


@pytest.mark.asyncio
async def test_two_level_todo_tree_rollup_note_linking_and_projections(tmp_path: Path) -> None:
    # 1. Unit test parse_todo_tree: 2-level rollup + standalone empty-children topic
    md = (
        "# 深度研究任务清单\n"
        "- [ ] 1. 行业格局与竞争壁垒\n"
        "  - [x] 1.1 全球市场规模\n"
        "  - [ ] 1.2 国内竞争对手份额\n"
        "- [ ] 2. 财务质量与现金流\n"
        "  - [x] 2.1 ROE 与毛利率拆解\n"
        "  - [x] 2.2 自由现金流验证\n"
        "- [x] 3. 估值与结论汇总\n"
    )
    tree = parse_todo_tree(md)
    assert len(tree) == 3

    t1, t2, t3 = tree
    assert t1["id"] == "topic-1"
    assert t1["number"] == "1"
    assert t1["title"] == "行业格局与竞争壁垒"
    assert t1["done"] is False
    assert t1["completed_count"] == 1
    assert t1["total_count"] == 2
    assert [c["number"] for c in t1["children"]] == ["1.1", "1.2"]
    assert t1["children"][0]["done"] is True
    assert t1["children"][1]["done"] is False

    # Parent auto-rolls up to done=True even though markdown had `- [ ] 2.`
    assert t2["id"] == "topic-2"
    assert t2["done"] is True
    assert t2["completed_count"] == 2
    assert t2["total_count"] == 2

    # Empty children uses parent checkbox (total_count=1, completed_count=1)
    assert t3["id"] == "topic-3"
    assert t3["children"] == []
    assert t3["done"] is True
    assert t3["completed_count"] == 1
    assert t3["total_count"] == 1

    # parse_todo_markdown mirrors tree while keeping flat todo_progress.{total,completed,items} backward-compatible
    parsed = parse_todo_markdown(md)
    assert parsed["total"] == 7  # 3 Level-1 + 4 Level-2 checkbox lines
    assert parsed["completed"] == 4  # 1.1, 2.1, 2.2, 3
    assert len(parsed["tree"]) == 3
    assert sum(t["total_count"] for t in parsed["tree"]) == 5
    assert sum(t["completed_count"] for t in parsed["tree"]) == 4

    # 2. Full API integration: session detail, GET/PUT /notes, SSE snapshot, note_path linking, ai_note_groups
    store = Store(tmp_path / "sessions_tree")
    orch = FinGPTHarnessOrchestrator(store, harness_registry=_FakeRegistry())
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "deep_research": True},
        )
        sid = created.json()["id"]

        art_dir = store.directory(sid) / "workspace" / "artifacts"
        notes_dir = art_dir / "notes"
        notes_dir.mkdir(parents=True, exist_ok=True)
        (art_dir / "todo.md").write_text(md, encoding="utf-8")
        (notes_dir / "1.1_market.md").write_text(
            "# 全球市场规模测算\n2026 年市场规模约 500 亿美元 [S1]。\n", encoding="utf-8"
        )
        (notes_dir / "2.1_roe_margin.md").write_text(
            "# ROE 与毛利率拆解\n连续五年 ROE > 30%。\n", encoding="utf-8"
        )

        # Session detail projection
        detail = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        assert len(detail["todo_tree"]) == 3
        assert detail["todo_tree"][0]["children"][0]["note_path"] == "artifacts/notes/1.1_market.md"
        assert (
            detail["todo_tree"][1]["children"][0]["note_path"]
            == "artifacts/notes/2.1_roe_margin.md"
        )
        assert detail["todo_progress"]["tree"] == detail["todo_tree"]

        # ai_note_groups grouped under Level-1 todo_tree topics
        groups = detail["ai_note_groups"]
        assert len(groups) == 3
        assert groups[0]["id"] == "topic-1"
        assert groups[0]["number"] == "1"
        assert groups[0]["completed_count"] == 1
        assert groups[0]["total_count"] == 2
        assert any(n["path"] == "artifacts/notes/1.1_market.md" for n in groups[0]["notes"])
        assert groups[1]["id"] == "topic-2"
        assert groups[1]["done"] is True
        assert any(n["path"] == "artifacts/notes/2.1_roe_margin.md" for n in groups[1]["notes"])

        # GET & PUT /notes expose todo_tree
        notes_get = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}/notes")).json()
        assert notes_get["todo_tree"] == detail["todo_tree"]

        notes_put = (
            await client.put(
                f"/api/research/fingpt-harness/sessions/{sid}/notes",
                json={"content": "个人研判备注", "inject_to_context": True},
            )
        ).json()
        assert notes_put["todo_tree"] == detail["todo_tree"]

        # SSE snapshot carries todo_tree and todo_progress.tree (triggered by PUT /notes above)
        sse_resp = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/stream",
            params={"after_seq": 0},
        )
        assert sse_resp.status_code == 200
        events = _parse_sse_events(sse_resp.text)
        snapshots = [payload for _, name, payload in events if name == "snapshot"]
        assert snapshots
        assert len(snapshots[-1]["todo_tree"]) == 3
        assert snapshots[-1]["todo_progress"]["tree"] == detail["todo_tree"]


@pytest.mark.asyncio
async def test_unified_mentions_api_all_categories_security_and_openapi(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    store = Store(tmp_path / "sessions_mentions")
    fake_research = SimpleNamespace(
        store=store,
        assets=SimpleNamespace(directory=_FakeDirectory()),
        service_only=False,
    )
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        library_picker=_FakeLibraryPicker(),
        research_service=fake_research,
    )
    app = FastAPI()
    app.state.research = fake_research
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))

    # OpenAPI parameter docs check on GET /api/research/fingpt-harness/mentions
    schema = app.openapi()
    mentions_op = schema["paths"]["/api/research/fingpt-harness/mentions"]["get"]
    params_by_name = {p["name"]: p for p in mentions_op["parameters"]}
    assert set(params_by_name) == {"q", "session_id", "limit"}
    for pname, pdef in params_by_name.items():
        assert pdef.get("description"), f"Missing description on {pname}"

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex"},
        )
        sid = created.json()["id"]
        art_dir = store.directory(sid) / "workspace" / "artifacts"
        art_dir.mkdir(parents=True, exist_ok=True)
        (art_dir / "maotai_model.xlsx").write_bytes(b"fake-xlsx")
        (art_dir / "todo.md").write_text("- [ ] 1. 茅台估值\n", encoding="utf-8")

        # 1. Query matching tickers (MarketDirectory) + knowledge + session_files
        res = await client.get(
            "/api/research/fingpt-harness/mentions",
            params={"q": "茅台", "session_id": sid, "limit": 5},
        )
        assert res.status_code == 200
        body = res.json()
        assert body["query"] == "茅台"
        assert body["tickers"][0]["symbol"] == "600519.SH"
        assert body["tickers"][0]["kind"] == "ticker"
        assert body["tickers"][0]["market"] == "CN"
        assert body["tickers"][0]["subtitle"] == "600519.SH · CN"
        assert len(body["knowledge"]) == 1
        assert body["knowledge"][0]["source_id"] == "kb-doc-1"
        assert body["knowledge"][0]["kind"] == "knowledge"

        # 2. Fallback benchmark ticker search (US stock & ETF not in _FakeDirectory)
        res_us = await client.get(
            "/api/research/fingpt-harness/mentions",
            params={"q": "NVDA", "session_id": sid, "limit": 5},
        )
        assert res_us.status_code == 200
        assert any(t["symbol"] == "NVDA.US" for t in res_us.json()["tickers"])

        # 3. Session files match + reports match
        res_all = await client.get(
            "/api/research/fingpt-harness/mentions",
            params={"q": "", "session_id": sid, "limit": 8},
        )
        assert res_all.status_code == 200
        all_body = res_all.json()
        assert any(f["path"] == "artifacts/maotai_model.xlsx" for f in all_body["session_files"])
        assert any(r["source_id"] == "run-rpt-1" for r in all_body["reports"])
        assert len(all_body["tickers"]) > 0

        # 4. Invalid / missing session_id degrades gracefully to session_files: []
        res_bad_sid = await client.get(
            "/api/research/fingpt-harness/mentions",
            params={"q": "todo", "session_id": "nonexistent-session-xyz"},
        )
        assert res_bad_sid.status_code == 200
        assert res_bad_sid.json()["session_files"] == []

        # 5. Primary-only 403 guard
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
        monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
        res_403 = await client.get("/api/research/fingpt-harness/mentions", params={"q": "茅台"})
        assert res_403.status_code == 403
        assert res_403.json()["error"]["code"] == "external_harness_forbidden"


def test_mentions_connects_asset_workspace_directory_and_multi_asset_pinyin() -> None:
    from app.research_web.fingpt_harness.mentions import search_tickers_for_mentions

    class _AssetWorkspaceDirectory:
        def search(self, query: str, limit: int = 8) -> dict[str, Any]:
            q = query.strip().lower()
            rows = [
                {
                    "asset": "000951.SZ",
                    "code": "000951",
                    "name": "中国重汽",
                    "market": "CN",
                    "asset_type": "stock",
                    "pinyin_abbr": "zgzq",
                },
                {
                    "asset": "600519.SH",
                    "code": "600519",
                    "name": "贵州茅台",
                    "market": "CN",
                    "asset_type": "stock",
                    "pinyin_abbr": "gzmt",
                },
            ]
            matched = [
                row
                for row in rows
                if q in row["pinyin_abbr"] or q in row["name"].lower() or q in row["code"]
            ]
            return {"items": matched[:limit]}

    class _AssetWorkspace:
        directory = _AssetWorkspaceDirectory()

        def list_watchlists(self) -> list[dict[str, Any]]:
            return [
                {
                    "id": "wl-1",
                    "items": [
                        {
                            "asset": "515030.SH",
                            "name": "新能源车ETF",
                            "asset_type": "etf",
                        }
                    ],
                }
            ]

    fake_service = SimpleNamespace(asset_workspace=_AssetWorkspace())

    # 1. Live asset_workspace.directory pinyin hits (non-fallback stock + Moutai)
    zgzq = search_tickers_for_mentions("zgzq", research_service=fake_service, limit=5)
    assert zgzq[0]["symbol"] == "000951.SZ"
    assert zgzq[0]["asset_type"] == "stock"

    gzmt = search_tickers_for_mentions("gzmt", research_service=fake_service, limit=5)
    assert gzmt[0]["symbol"] == "600519.SH"

    # 2. User watchlist custom ETF by pinyin initial
    wl_hit = search_tickers_for_mentions("xnycetf", research_service=fake_service, limit=5)
    assert any(item["symbol"] == "515030.SH" and item["asset_type"] == "etf" for item in wl_hit)

    # 3. Curated multi-asset pinyin hits across ETF, public fund, index, bond, commodity, futures
    cases = [
        ("hjetf", "518880.SH", "etf"),
        ("zsbj", "161725.OF", "fund"),
        ("hs300", "000300.SH", "index"),
        ("xyzz", "113052.SH", "bond"),
        ("ldj", "XAUUSD", "commodity"),
        ("wti", "WTI", "commodity"),
        ("tl0", "TL0", "futures"),
        ("if0", "IF0", "futures"),
    ]
    for q, expected_symbol, expected_type in cases:
        hits = search_tickers_for_mentions(q, research_service=fake_service, limit=6)
        assert any(
            item["symbol"] == expected_symbol and item["asset_type"] == expected_type
            for item in hits
        ), f"Expected {expected_symbol} ({expected_type}) for query {q!r}, got {hits}"

    # 4. Direct 6-digit ETF & bond & fund synthesis
    etf_direct = search_tickers_for_mentions("516160", research_service=fake_service, limit=5)
    assert any(item["symbol"] == "516160.SH" and item["asset_type"] == "etf" for item in etf_direct)
    bond_direct = search_tickers_for_mentions("113666", research_service=fake_service, limit=5)
    assert any(
        item["symbol"] == "113666.SH" and item["asset_type"] == "bond" for item in bond_direct
    )


@pytest.mark.asyncio
async def test_multi_asset_directory_fetches_caches_and_searches_etf_fund_cb(
    tmp_path: Path,
) -> None:
    from app.research_web.fingpt_harness.mentions import search_tickers_for_mentions
    from app.research_web.fingpt_harness.multi_asset_directory import MultiAssetDirectory

    fund_js = (
        "var r = ["
        '["516160","XNYETFNF","新能源ETF南方","指数型-股票","XINNENGYUANETFNANFANG"],'
        '["159007","HTBRZZXMYZCYETF","华泰柏瑞中证畜牧养殖产业ETF","指数型-股票","HUATAIBAIRUI"],'
        '["519001","YHJZYXHH","银华价值优选混合","混合型-偏股","YINHUAJIAZHIYOUXUANHUNHE"],'
        '["000008","JSZZ500ETFLJA","嘉实中证500ETF联接A","指数型-股票","JIASHI"]'
        "];"
    )
    cb_json = {
        "success": True,
        "result": {
            "pages": 1,
            "data": [
                {
                    "SECURITY_CODE": "113712",
                    "SECURITY_NAME_ABBR": "圣晖转债",
                    "TRADE_MARKET": "CNSESH",
                    "LISTING_DATE": "2026-12-14 00:00:00",
                    "DELIST_DATE": None,
                },
                {
                    "SECURITY_CODE": "123291",
                    "SECURITY_NAME_ABBR": "佐力转债",
                    "TRADE_MARKET": "CNSESZ",
                    "LISTING_DATE": "2026-11-13 00:00:00",
                    "DELIST_DATE": None,
                },
                {
                    "SECURITY_CODE": "110001",
                    "SECURITY_NAME_ABBR": "已退转债",
                    "TRADE_MARKET": "CNSESH",
                    "LISTING_DATE": "2020-01-01 00:00:00",
                    "DELIST_DATE": "2024-01-01 00:00:00",
                },
            ],
        },
    }
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        calls.append(str(request.url))
        if "fundcode_search.js" in str(request.url):
            return httpx.Response(200, text=fund_js)
        return httpx.Response(200, json=cb_json)

    multi = MultiAssetDirectory(tmp_path, transport=httpx.MockTransport(_handler))
    await multi.ensure_loaded(timeout=3.0)
    stats = multi.stats()
    assert stats["counts"] == {"etf": 2, "fund": 2, "bond": 2}
    assert multi.cache_path.is_file()

    # Re-open from disk cache without issuing any network call
    multi_from_disk = MultiAssetDirectory(tmp_path, transport=httpx.MockTransport(_handler))
    calls.clear()
    await multi_from_disk.ensure_loaded(timeout=3.0)
    assert calls == []

    fake_service = SimpleNamespace(asset_workspace=SimpleNamespace(multi_directory=multi_from_disk))
    # Cold-tail ETF by pinyin initial
    etf_hits = search_tickers_for_mentions("xnyetfnf", research_service=fake_service, limit=5)
    assert etf_hits[0]["symbol"] == "516160.SH"
    assert etf_hits[0]["asset_type"] == "etf"

    # Cold-tail 519xxx OTC public fund stays `.OF` fund (NOT misclassified as SSE ETF)
    fund_hits = search_tickers_for_mentions("yhjzyx", research_service=fake_service, limit=5)
    assert fund_hits[0]["symbol"] == "519001.OF"
    assert fund_hits[0]["asset_type"] == "fund"

    # Active SH & SZ convertible bonds by pinyin initial; delisted bond excluded
    cb_sh = search_tickers_for_mentions("shzz", research_service=fake_service, limit=5)
    assert cb_sh[0]["symbol"] == "113712.SH"
    assert cb_sh[0]["asset_type"] == "bond"

    cb_sz = search_tickers_for_mentions("zlzz", research_service=fake_service, limit=5)
    assert cb_sz[0]["symbol"] == "123291.SZ"
    assert cb_sz[0]["asset_type"] == "bond"

    delisted = search_tickers_for_mentions("ytzz", research_service=fake_service, limit=5)
    assert not any(item["symbol"] == "110001.SH" for item in delisted)

    # Benchmark priority: flagship 000300.SH + 510300.SH lead follower CSI300 ETFs on `hs300`
    hs300_hits = search_tickers_for_mentions("hs300", research_service=fake_service, limit=6)
    assert hs300_hits[0]["symbol"] == "000300.SH"
    assert hs300_hits[1]["symbol"] == "510300.SH"

    await multi.close()
    await multi_from_disk.close()


@pytest.mark.asyncio
async def test_structured_context_injection_inline_tokens_and_as_of_validation(
    tmp_path: Path,
) -> None:
    store = Store(tmp_path / "sessions_ctx")
    captured_prompts: list[str] = []

    async def _handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        captured_prompts.append(ctx.prompt)
        yield AdapterEvent("answer_final", {"text": "已基于精确标的与参考材料完成核验。"})

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _RecordingAdapter(_handler),
        library_picker=_FakeLibraryPicker(),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))

    future_date = (date.today() + timedelta(days=30)).isoformat()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # ---- Server-side as_of validation across POST /sessions, PATCH /context, POST /turns, POST /steer ----
        for bad_date in ("2024-13-45", "2024-02-30", "not-a-date", future_date):
            r_sess = await client.post(
                "/api/research/fingpt-harness/sessions",
                json={"harness_id": "builtin-codex", "as_of": bad_date},
            )
            assert r_sess.status_code == 422
            assert r_sess.json()["error"]["code"] == "invalid_as_of_date"
            assert r_sess.json()["error"]["message"] == INVALID_AS_OF_MESSAGE

        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "as_of": "2024-09-30"},
        )
        assert created.status_code == 201
        sid = created.json()["id"]
        assert created.json()["as_of"] == "2024-09-30"

        for bad_date in ("2024-13-45", future_date):
            r_ctx = await client.patch(
                f"/api/research/fingpt-harness/sessions/{sid}/context",
                json={"as_of": bad_date},
            )
            assert r_ctx.status_code == 422
            assert r_ctx.json()["error"]["code"] == "invalid_as_of_date"

            r_turn = await client.post(
                f"/api/research/fingpt-harness/sessions/{sid}/turns",
                json={"prompt": "分析茅台", "as_of": bad_date},
            )
            assert r_turn.status_code == 422
            assert r_turn.json()["error"]["code"] == "invalid_as_of_date"

            r_steer = await client.post(
                f"/api/research/fingpt-harness/sessions/{sid}/steer",
                json={"instruction": "补充财务对比", "as_of": bad_date},
            )
            assert r_steer.status_code == 422
            assert r_steer.json()["error"]["code"] == "invalid_as_of_date"

        # Session as_of MUST still be 2024-09-30 (never silently reset to real-time!)
        assert (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()[
            "as_of"
        ] == "2024-09-30"

        # ---- Prepare a valid session file and verify path traversal rejection ----
        uploads_dir = store.directory(sid) / "workspace" / "uploads"
        uploads_dir.mkdir(parents=True, exist_ok=True)
        (uploads_dir / "q3_summary.md").write_text(
            "# 三季报要点\n营收增长 15%。\n", encoding="utf-8"
        )

        r_traversal = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "读取越界文件",
                "referenced_materials": [
                    {"source_type": "session_file", "id": "../secret.txt", "path": "../secret.txt"}
                ],
            },
        )
        assert r_traversal.status_code == 403
        assert r_traversal.json()["error"]["code"] == "workspace_path_denied"

        # ---- Turn with referenced_tickers + referenced_materials (session_file + knowledge + report) + inline_tokens ----
        inline_tokens = [
            {"kind": "plan", "label": "/plan"},
            {"kind": "text", "text": " 用 "},
            {"kind": "skill", "id": "seth-klarman-perspective", "label": "赛思·克拉曼视角"},
            {"kind": "text", "text": " 分析 "},
            {
                "kind": "ticker",
                "id": "600519.SH",
                "symbol": "600519.SH",
                "label": "贵州茅台",
                "market": "CN",
                "asset_type": "stock",
            },
            {"kind": "text", "text": " 结合 "},
            {
                "kind": "file",
                "id": "uploads/q3_summary.md",
                "path": "uploads/q3_summary.md",
                "label": "q3_summary.md",
                "ext": "md",
            },
            {"kind": "text", "text": " "},
            {"kind": "asof", "id": "2024-09-30", "date": "2024-09-30", "label": "截至 2024-09-30"},
        ]
        r_ok = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "用 赛思·克拉曼视角 分析 贵州茅台 结合 q3_summary.md",
                "as_of": "2024-09-30",
                "referenced_tickers": [
                    {
                        "symbol": "600519.SH",
                        "name": "贵州茅台",
                        "market": "CN",
                        "asset_type": "stock",
                    }
                ],
                "referenced_materials": [
                    {
                        "source_type": "session_file",
                        "id": "uploads/q3_summary.md",
                        "path": "uploads/q3_summary.md",
                        "title": "q3_summary.md",
                    },
                    {
                        "source_type": "knowledge",
                        "id": "kb-doc-1",
                        "title": "贵州茅台渠道调研纪要.pdf",
                        "version": "v2",
                    },
                    {
                        "source_type": "report",
                        "id": "run-rpt-1",
                        "title": "白酒行业季度跟踪 (2026Q3)",
                        "version": "rev3",
                    },
                ],
                "inline_tokens": inline_tokens,
            },
        )
        assert r_ok.status_code == 202
        detail = await _wait_for_idle(orch, sid)

        # Prompt injection contains exact ticker code + all 3 referenced materials
        assert captured_prompts
        sent_prompt = captured_prompts[-1]
        assert "600519.SH" in sent_prompt
        assert "贵州茅台" in sent_prompt
        assert "uploads/q3_summary.md" in sent_prompt
        assert "references/knowledge_kb-doc-1.md" in sent_prompt
        assert "references/report_run-rpt-1.md" in sent_prompt

        # All 3 referenced materials recorded in sources ledger with source_kind="document"
        doc_sources = [s for s in detail["sources"] if s.get("source_kind") == "document"]
        doc_titles = {s["title"] for s in doc_sources}
        assert "q3_summary.md" in doc_titles
        assert "贵州茅台渠道调研纪要.pdf" in doc_titles
        assert "白酒行业季度跟踪 (2026Q3)" in doc_titles

        # Knowledge & report frozen read-only into workspace/references/
        ws_paths = {f["path"] for f in detail["workspace_files"]}
        assert "references/knowledge_kb-doc-1.md" in ws_paths
        assert "references/report_run-rpt-1.md" in ws_paths

        # User message persists exact inline_tokens (including whitespace in text segments) across reload
        orch.ledgers.invalidate(sid)
        reloaded = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        user_msg = next(m for m in reloaded["messages"] if m["role"] == "user")
        assert user_msg["inline_tokens"] == inline_tokens
        assert user_msg["inline_tokens"][1]["text"] == " 用 "
