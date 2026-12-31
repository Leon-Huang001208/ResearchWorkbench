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
    csi_json = {
        "data": [
            {"indexCode": "950096", "indexName": "上海国企"},
            {"indexCode": "H30269", "indexName": "红利低波"},
        ]
    }
    cni_json = {
        "data": {
            "rows": [
                {"indexcode": "980001", "indexname": "湾创100"},
                {"indexcode": "480001", "indexname": "湾创100R"},
            ]
        }
    }
    hsi_json = {
        "code": "0",
        "data": [
            {
                "indexCode": "00001.00",
                "indexName": "恒生指数",
                "indexShortName": "HSI",
                "indexType": "PI",
            },
            {
                "indexCode": "00999.00",
                "indexName": "恒生高股息率指数",
                "indexShortName": "HSHDYI",
                "indexType": "TRI_Grs",
            },
        ],
    }
    hz_json = {
        "code": 200,
        "data": {
            "totalPages": 1,
            "records": [
                {"indexCode": "993508", "indexName": "国元证券长三角科技50"},
                {"indexCode": "T93508", "indexName": "国元证券长三角科技50全"},
            ],
        },
    }
    calls: list[str] = []

    def _handler(request: httpx.Request) -> httpx.Response:
        url = str(request.url)
        calls.append(url)
        if "fundcode_search.js" in url:
            return httpx.Response(200, text=fund_js)
        if "RPT_BOND_CB_LIST" in url:
            return httpx.Response(200, json=cb_json)
        if "csindex-home" in url:
            return httpx.Response(200, json=csi_json)
        if "cnindex.com.cn" in url:
            return httpx.Response(200, json=cni_json)
        if "hsi.com.hk" in url:
            return httpx.Response(200, json=hsi_json)
        if "idmt.chindices.com" in url:
            return httpx.Response(200, json=hz_json)
        return httpx.Response(404)

    multi = MultiAssetDirectory(tmp_path, transport=httpx.MockTransport(_handler))
    await multi.ensure_loaded(timeout=3.0)
    stats = multi.stats()
    assert stats["counts"] == {"index": 8, "etf": 2, "fund": 2, "bond": 2}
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

    # Full-market CSI, CNI, HSI (Simplified Chinese), and Huazheng index lookups
    csi_hit = search_tickers_for_mentions("950096", research_service=fake_service, limit=5)
    assert csi_hit[0]["symbol"] == "950096.CSI"
    assert csi_hit[0]["name"] == "上海国企"

    cni_hit = search_tickers_for_mentions("980001", research_service=fake_service, limit=5)
    assert cni_hit[0]["symbol"] == "980001.CNI"
    assert cni_hit[0]["name"] == "湾创100"

    hsi_hit = search_tickers_for_mentions("恒生高股息", research_service=fake_service, limit=5)
    assert hsi_hit[0]["symbol"] == "HSI00999V00.HI"
    assert "总回报" in hsi_hit[0]["name"]

    hz_hit = search_tickers_for_mentions("t93508", research_service=fake_service, limit=5)
    assert hz_hit[0]["symbol"] == "T93508.SSI"
    assert hz_hit[0]["asset_type"] == "index"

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


@pytest.mark.asyncio
async def test_unified_subagent_engine_outline_parallel_and_depth1_mcp_guard(
    tmp_path: Path,
) -> None:
    """Verify confirmed_outline 5-way parallel subagents + synthesis, MCP tools/list gating, and depth=1 guard."""
    from app.research_web.fingpt_harness.mcp_bridge import create_local_mcp_harness_router
    from app.research_web.fingpt_harness.subagents import (
        MAX_CONCURRENT_SUBAGENTS,
        partition_outline_chapters,
    )

    assert MAX_CONCURRENT_SUBAGENTS == 5

    # 1. Chapter partitioning routes concluding/outlook chapter to Lead Synthesis
    research_chs, synth_chs = partition_outline_chapters(
        [
            "事实层：到底跌了多少",
            "定价层：估值还是盈利",
            "基本面层：高景气是否定价",
            "行业与相对估值层",
            "资金与交易层",
            "结论与前瞻判断",
        ]
    )
    assert len(research_chs) == 5
    assert synth_chs == ["结论与前瞻判断"]

    # 2. End-to-end confirmed_outline parallel execution (2 research subagents + 1 lead synthesis)
    dispatched_turns: list[tuple[str, str, bool]] = []

    class _ParallelFakeAdapter(HarnessAdapter):
        adapter_type = "codex"

        async def stream_turn(self, ctx: AdapterContext):
            allow_sub = False
            if ctx.mcp_config is not None:
                raw_tok = ctx.mcp_config.env.get("RWB_MCP_HARNESS_TOKEN") or ""
                rec, _ = orch.mcp_bridge.token_registry.verify(raw_tok)
                allow_sub = bool(rec and rec.allow_subagents)
            dispatched_turns.append((ctx.turn_id, ctx.system_instructions[:40], allow_sub))
            if "-synthesis" in ctx.turn_id:
                yield AdapterEvent(
                    kind="thinking",
                    data={"id": "item_0", "text": "整合全部章节子智能体结论与口径"},
                )
                yield AdapterEvent(
                    kind="tool_call",
                    data={
                        "call_id": "item_1",
                        "tool_name": "get_stock_quote",
                        "arguments": {"asset": "603986.SH"},
                    },
                )
                yield AdapterEvent(
                    kind="tool_result",
                    data={
                        "call_id": "item_1",
                        "tool_name": "get_stock_quote",
                        "arguments": {"asset": "603986.SH"},
                        "status": "completed",
                        "result": "603986.SH 复核完成",
                    },
                )
                yield AdapterEvent(
                    kind="usage",
                    data={
                        "token_usage": {
                            "input_tokens": 500,
                            "output_tokens": 300,
                            "total_tokens": 800,
                        }
                    },
                )
                yield AdapterEvent(
                    kind="answer_final",
                    data={
                        "text": "# 兆易创新深度研报\n\n已整合 2 路分章子智能体证据并完成结论与前瞻判断。"
                    },
                )
            else:
                # Deliberately emit colliding `item_0` / `item_1` IDs across every child subprocess
                # (identical to real Codex CLI) to prove branch-namespaced step isolation!
                yield AdapterEvent(
                    kind="thinking",
                    data={"id": "item_0", "text": f"规划 {ctx.turn_id} 取数与验算"},
                )
                yield AdapterEvent(
                    kind="tool_call",
                    data={
                        "call_id": "item_1",
                        "tool_name": "get_stock_kline",
                        "arguments": {"windcode": "603986.SH"},
                    },
                )
                yield AdapterEvent(
                    kind="tool_result",
                    data={
                        "call_id": "item_1",
                        "tool_name": "get_stock_kline",
                        "arguments": {"windcode": "603986.SH"},
                        "status": "completed",
                        "result": "603986.SH 回撤测算完成",
                    },
                )
                yield AdapterEvent(
                    kind="usage",
                    data={
                        "token_usage": {
                            "input_tokens": 200,
                            "output_tokens": 120,
                            "total_tokens": 320,
                        }
                    },
                )
                yield AdapterEvent(
                    kind="answer_final",
                    data={"text": f"分章核验完成（{ctx.turn_id}）：核心数据与口径一致。"},
                )

    store = Store(tmp_path / "store_subagents")
    registry = _FakeRegistry()
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=registry,
        adapter_factory=lambda _spec: _ParallelFakeAdapter(),
    )
    app = FastAPI()
    app.state.research = SimpleNamespace(
        store=store,
        fingpt_harness=orch,
        service_only=False,
        datahub=None,
    )
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    app.include_router(create_local_mcp_harness_router())

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Verify MCP tools/list exposes subagent tools ONLY for allow_subagents=True tokens
        lead_tok, _ = orch.mcp_bridge.token_registry.issue(
            session_id="s-guard",
            turn_id="t-guard",
            harness_id="builtin-codex",
            allow_subagents=True,
        )
        child_tok, _ = orch.mcp_bridge.token_registry.issue(
            session_id="s-guard",
            turn_id="t-guard-child",
            harness_id="builtin-codex",
            allow_subagents=False,
        )
        r_lead_list = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {lead_tok}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list", "params": {}},
        )
        assert r_lead_list.status_code == 200
        lead_tool_names = {t["name"] for t in r_lead_list.json()["result"]["tools"]}
        assert "spawn_research_subagent" in lead_tool_names
        assert "wait_research_subagents" in lead_tool_names

        r_child_list = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {child_tok}"},
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list", "params": {}},
        )
        assert r_child_list.status_code == 200
        child_tool_names = {t["name"] for t in r_child_list.json()["result"]["tools"]}
        assert "spawn_research_subagent" not in child_tool_names
        assert "wait_research_subagents" not in child_tool_names

        # Child token calling spawn_research_subagent is hard-rejected (depth=1 guard)
        r_child_call = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {child_tok}"},
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {
                    "name": "spawn_research_subagent",
                    "arguments": {"title": "套娃测试", "task": "不应允许子智能体继续派生"},
                },
            },
        )
        assert r_child_call.status_code == 200
        assert r_child_call.json()["result"]["isError"] is True
        assert "subagent_nesting_forbidden" in r_child_call.json()["result"]["content"][0]["text"]

        # Create session & launch confirmed_outline parallel turn
        r_create = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "model": "gpt-5.4", "deep_research": True},
        )
        assert r_create.status_code == 201
        sid = r_create.json()["id"]

        r_turn = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "按已确认的 3 项研究提纲启动分章并行深度研究",
                "deep_research": True,
                "confirmed_outline": {
                    "chapters": [
                        "事实层：到底跌了多少",
                        "定价层：估值还是盈利",
                        "结论与前瞻判断",
                    ],
                    "supplement_note": "截止日按 2026-12-25",
                },
            },
        )
        assert r_turn.status_code == 202, r_turn.text
        detail = await _wait_for_idle(orch, sid)

        # 2 child workers (allow_subagents=False) + 1 lead synthesis (allow_subagents=True)
        assert len(dispatched_turns) == 3
        child_runs = [row for row in dispatched_turns if "-synthesis" not in row[0]]
        synth_runs = [row for row in dispatched_turns if "-synthesis" in row[0]]
        assert len(child_runs) == 2
        assert all(row[2] is False for row in child_runs)
        assert len(synth_runs) == 1
        assert synth_runs[0][2] is True

        # Collaboration metadata & persisted chapter artifacts
        turn_rec = detail["turns"][-1]
        cm = turn_rec["collaboration_meta"]
        assert cm["dispatch_mode"] == "outline_parallel"
        assert cm["max_concurrency"] == 5
        assert cm["stage"] == "completed"
        assert len(cm["branches"]) == 2
        assert all(br["status"] == "completed" for br in cm["branches"])
        assert all(br["step_count"] == 2 for br in cm["branches"])
        # Colliding item_0/item_1 across 2 child workers + 1 lead synthesis must never overwrite each other
        all_steps = detail["steps"]
        assert len(all_steps) == 6
        for br in cm["branches"]:
            bid = br["collab_branch_id"]
            b_steps = [s for s in all_steps if s.get("collab_branch_id") == bid]
            assert len(b_steps) == 2
        lead_steps = [s for s in all_steps if not s.get("collab_branch_id")]
        assert len(lead_steps) == 2
        assert all(
            any(p.endswith("/summary.md") for p in br["artifact_paths"]) for br in cm["branches"]
        )
        # Combined usage = 320 + 320 + 800 = 1440 total tokens
        assert turn_rec["token_usage"]["total_tokens"] == 1440
        # User bubble stayed compact (no 15-line prompt dump)
        user_msg = [m for m in detail["messages"] if m["role"] == "user"][-1]
        assert user_msg["text"] == "按已确认的 3 项研究提纲启动分章并行深度研究"
        assistant_msg = [m for m in detail["messages"] if m["role"] == "assistant"][-1]
        assert "已整合 2 路分章子智能体证据" in assistant_msg["text"]


@pytest.mark.asyncio
async def test_dynamic_mcp_subagents_concurrency_cap_5_and_zero_ledger_overwrite(
    tmp_path: Path,
) -> None:
    """Dynamic MCP spawn/wait must enforce MAX_CONCURRENT_SUBAGENTS=5 and never lose ledger writes."""
    from app.research_web.fingpt_harness.mcp_bridge import create_local_mcp_harness_router

    active_children = 0
    peak_active = 0
    completed_children: list[str] = []

    store = Store(tmp_path / "store_dynamic_subagents")
    registry = _FakeRegistry()
    client_holder: dict[str, httpx.AsyncClient] = {}

    class _DynamicConcurrencyAdapter(HarnessAdapter):
        adapter_type = "codex"

        async def stream_turn(self, ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
            nonlocal active_children, peak_active
            raw_tok = ""
            if ctx.mcp_config is not None:
                raw_tok = str(ctx.mcp_config.env.get("RWB_MCP_HARNESS_TOKEN") or "")
            rec, _ = orch.mcp_bridge.token_registry.verify(raw_tok)
            is_lead = bool(rec and rec.allow_subagents)

            if is_lead:
                client = client_holder["client"]
                # Spawn 6 subagents concurrently in one turn (> MAX_CONCURRENT_SUBAGENTS=5)
                spawned_ids: list[str] = []
                for idx in range(1, 7):
                    resp = await client.post(
                        "/mcp/harness",
                        headers={"Authorization": f"Bearer {raw_tok}"},
                        json={
                            "jsonrpc": "2.0",
                            "id": 100 + idx,
                            "method": "tools/call",
                            "params": {
                                "name": "spawn_research_subagent",
                                "arguments": {
                                    "title": f"并行专题 {idx}",
                                    "role": f"专题 {idx} 核验",
                                    "task": f"独立核验第 {idx} 路研究标的并写入结论底稿。",
                                },
                            },
                        },
                    )
                    assert resp.status_code == 200
                    body = resp.json()["result"]
                    assert not body.get("isError"), body
                    payload = json.loads(body["content"][0]["text"])
                    spawned_ids.append(payload["subagent_id"])

                # Emit lead events WHILE children are running to stress ledger merge safety
                yield AdapterEvent(
                    kind="thinking",
                    data={"id": "lead-think-1", "text": "已派发 6 路专题子智能体，等待结果汇总"},
                )

                wait_resp = await client.post(
                    "/mcp/harness",
                    headers={"Authorization": f"Bearer {raw_tok}"},
                    json={
                        "jsonrpc": "2.0",
                        "id": 200,
                        "method": "tools/call",
                        "params": {
                            "name": "wait_research_subagents",
                            "arguments": {
                                "subagent_ids": spawned_ids,
                                "wait_all": True,
                                "timeout_seconds": 30,
                            },
                        },
                    },
                )
                assert wait_resp.status_code == 200
                wait_payload = json.loads(wait_resp.json()["result"]["content"][0]["text"])
                assert wait_payload["done"] is True
                assert len(wait_payload["completed"]) == 6

                # Emit lead tool_result & final answer AFTER children wrote to ledger
                yield AdapterEvent(
                    kind="tool_call",
                    data={
                        "call_id": "lead-call-final",
                        "tool_name": "wait_research_subagents",
                        "arguments": {"wait_all": True},
                    },
                )
                yield AdapterEvent(
                    kind="tool_result",
                    data={
                        "call_id": "lead-call-final",
                        "tool_name": "wait_research_subagents",
                        "arguments": {"wait_all": True},
                        "status": "completed",
                        "result": "6 路子智能体全部完成",
                    },
                )
                yield AdapterEvent(
                    kind="answer_delta",
                    data={"text": "已完成 6 路并行研究汇总 [S1]。"},
                )
                yield AdapterEvent(
                    kind="answer_final",
                    data={"text": "已完成 6 路并行研究汇总 [S1]，所有子智能体账本完整保留。"},
                )
                return

            # Child worker branch (depth=1)
            active_children += 1
            peak_active = max(peak_active, active_children)
            try:
                yield AdapterEvent(
                    kind="tool_call",
                    data={
                        "call_id": f"call-{ctx.turn_id}",
                        "tool_name": "get_stock_kline",
                        "arguments": {"windcode": "603986.SH"},
                    },
                )
                await asyncio.sleep(0.08)
                yield AdapterEvent(
                    kind="source",
                    data={
                        "source_kind": "web",
                        "title": f"子智能体核验证据 {ctx.turn_id}",
                        "provider": "公开披露",
                        "url": f"https://example.com/{ctx.turn_id}",
                    },
                )
                yield AdapterEvent(
                    kind="tool_result",
                    data={
                        "call_id": f"call-{ctx.turn_id}",
                        "tool_name": "get_stock_kline",
                        "arguments": {"windcode": "603986.SH"},
                        "status": "completed",
                        "result": f"{ctx.turn_id} 核验完成",
                    },
                )
                yield AdapterEvent(
                    kind="usage",
                    data={"input_tokens": 100, "output_tokens": 50, "total_tokens": 150},
                )
                yield AdapterEvent(
                    kind="answer_delta",
                    data={"text": f"专题结论（{ctx.turn_id}）：数据一致。"},
                )
                completed_children.append(ctx.turn_id)
            finally:
                active_children -= 1

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=registry,
        adapter_factory=lambda _spec: _DynamicConcurrencyAdapter(),
    )
    app = FastAPI()
    app.state.research = SimpleNamespace(
        store=store,
        fingpt_harness=orch,
        service_only=False,
        datahub=None,
    )
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    app.include_router(create_local_mcp_harness_router())

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        client_holder["client"] = client
        r_create = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "model": "gpt-5.4", "mode": "quick"},
        )
        assert r_create.status_code == 201
        sid = r_create.json()["id"]

        r_turn = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "同时核验 6 路专题并汇总"},
        )
        assert r_turn.status_code == 202
        detail = await _wait_for_idle(orch, sid)

        # Concurrency cap strictly enforced at 5 while 6 workers finish cleanly
        assert len(completed_children) == 6
        assert peak_active == 5

        # ZERO ledger overwrite: reload straight from disk (bypassing cache) to verify persistence
        orch.ledgers.invalidate(sid)
        persisted = orch.ledgers.load(sid, store.directory(sid))

        turn_rec = persisted["turns"][-1]
        cm = turn_rec["collaboration_meta"]
        assert cm["dispatch_mode"] == "dynamic_subagents"
        assert cm["max_concurrency"] == 5
        assert cm["stage"] == "completed"
        assert len(cm["branches"]) == 6
        assert all(br["status"] == "completed" for br in cm["branches"])
        assert all(br["current_action"] == "" for br in cm["branches"])

        # All 6 subagents' tool steps and sources survived lead turn saves!
        child_steps = [s for s in persisted["steps"] if s.get("collab_branch_id")]
        assert len(child_steps) >= 6
        child_sources = [s for s in persisted["sources"] if s.get("collab_branch_id")]
        web_child_sources = [s for s in child_sources if s.get("source_kind") == "web"]
        assert len(web_child_sources) == 6
        assert len(child_sources) >= 6
        assert len(persisted.get("file_attributions") or {}) >= 6
        assert turn_rec["token_usage"]["total_tokens"] == 900
        assert detail["status"] == "completed"


def test_mcp_cross_view_normalizer_and_unwrapped_error_quotes() -> None:
    """Verify real-smoke fixes: tencent_qfq_recent/disclosure_list normalization, Chinese live action, and quote-safe error unwrapping."""
    from app.research_web.datahub.contract_policy import prepare_business_tool_arguments
    from app.research_web.fingpt_harness.events import (
        format_subagent_live_action,
        unwrap_mcp_error_message,
    )

    kline_args = {
        "asset": "603986.SH",
        "view": "tencent_qfq_recent",
        "count": 64,
        "adjustment": "qfq",
    }
    kline_norm, applied_kline = prepare_business_tool_arguments("get_stock_kline", kline_args)
    assert "strip_tencent_recent_unsupported_params" in applied_kline
    assert set(kline_norm.keys()) == {"asset", "view"}

    ann_args = {
        "asset": "603986.SH",
        "view": "disclosure_list",
        "start_date": "2026-09-01",
        "end_date": "2026-12-27",
        "limit": 20,
    }
    ann_norm, applied_ann = prepare_business_tool_arguments("search_announcements", ann_args)
    assert "drop_disclosure_list_unsupported_filters" in applied_ann
    assert "start_date" not in ann_norm and "end_date" not in ann_norm

    # CN get_stock_financials normalizers: ratios -> indicators, drop highlights periods, wrap single period
    fin_ratios = {"asset": "600519.SH", "dataset": "ratios", "periods": 4}
    fin_ratios_norm, fin_ratios_applied = prepare_business_tool_arguments(
        "get_stock_financials", fin_ratios
    )
    assert "map_cn_ratios_to_indicators" in fin_ratios_applied
    assert fin_ratios_norm["dataset"] == "indicators"

    fin_hl = {"asset": "600519.SH", "dataset": "financial_highlights", "period": "2026-09-30"}
    fin_hl_norm, fin_hl_applied = prepare_business_tool_arguments("get_stock_financials", fin_hl)
    assert "drop_highlights_unsupported_periods" in fin_hl_applied
    assert "period" not in fin_hl_norm and "periods" not in fin_hl_norm

    fin_cf = {"asset": "600519.SH", "dataset": "cash_flow", "period": "2026-09-30"}
    fin_cf_norm, fin_cf_applied = prepare_business_tool_arguments("get_stock_financials", fin_cf)
    assert "promote_period_to_periods_list" in fin_cf_applied
    assert fin_cf_norm["periods"] == ["2026-09-30"] and "period" not in fin_cf_norm

    # Quoted inner hints inside JSON error envelope must NOT be truncated at the first inner quote
    envelope = (
        '{"content": [{"type": "text", "text": "{\\"error\\": {\\"code\\": \\"invalid_tool_arguments\\", '
        '\\"message\\": \\"工具 `get_stock_kline` 参数校验失败：view=\'history\' 日线禁传 count；view=\'tencent_qfq_recent\' 仅传 asset。\\"}}"}]}'
    )
    unwrapped = unwrap_mcp_error_message(envelope)
    assert "tencent_qfq_recent" in unwrapped
    assert "仅传 asset" in unwrapped

    # Live subagent action stays clean Chinese without raw bash or English meta tool names
    assert (
        format_subagent_live_action("tool_search", "tool_search", done=True)
        == "已完成 检索可用工具"
    )
    assert (
        format_subagent_live_action("get_stock_kline", "get_stock_kline · 603986.SH", done=False)
        == "正在执行 个股 K 线 · 603986.SH"
    )
    assert (
        format_subagent_live_action(
            "shell", 'shell · /bin/bash -lc "find . -maxdepth 4"', done=False
        )
        == "正在运行数据计算脚本…"
    )


def test_mcp_cross_market_normalizers_and_tool_aware_hints() -> None:
    """Verify cross-market normalizers, tool-aware hints via contract_policy, and thin mcp_bridge boundary."""
    from app.research_web.datahub.contract_policy import (
        ContractViolationError,
        prepare_business_tool_arguments,
        validate_business_tool_arguments,
    )
    from app.research_web.fingpt_harness import mcp_bridge

    # Architectural regression guard: mcp_bridge must not re-introduce shadow patch helpers.
    for forbidden_attr in (
        "_BUSINESS_VALUE_ERROR_HINTS",
        "_resolve_business_error_hint",
        "_normalize_harness_business_args",
        "_infer_latest_cn_quarter_end",
        "_concise_tool_schema",
        "_build_fallback_guidance",
    ):
        assert not hasattr(
            mcp_bridge, forbidden_attr
        ), f"mcp_bridge must remain thin and not define {forbidden_attr}"

    # 1. get_stock_financials: symbol alias, unknown market/source strip, overseas summary + list periods
    us_fin: dict[str, Any] = {
        "symbol": "NVDA.US",
        "dataset": "summary",
        "market": "US",
        "source": "openbb",
        "periods": ["2025-12-31", "2024-12-31", "2023-12-31"],
    }
    us_norm, us_applied = prepare_business_tool_arguments("get_stock_financials", us_fin)
    assert "alias_symbol_to_asset" in us_applied
    assert "strip_financials_unknown_fields" in us_applied
    assert "map_overseas_summary_to_income_statement" in us_applied
    assert "convert_overseas_periods_list_to_int" in us_applied
    assert us_norm["asset"] == "NVDA.US"
    assert us_norm["dataset"] == "income_statement"
    assert us_norm["periods"] == 3
    assert "symbol" not in us_norm and "market" not in us_norm and "source" not in us_norm
    validate_business_tool_arguments("get_stock_financials", us_norm)

    # Overseas HK summary + redundant statements on non-summary + bounded periods list (>20 -> 20, [] -> 1)
    hk_norm, _ = prepare_business_tool_arguments(
        "get_stock_financials", {"asset": "00700.HK", "dataset": "summary", "periods": []}
    )
    assert hk_norm["dataset"] == "income_statement"
    assert hk_norm["periods"] == 1
    validate_business_tool_arguments("get_stock_financials", hk_norm)

    us_bs: dict[str, Any] = {
        "asset": "AAPL.US",
        "dataset": "balance_sheet",
        "statements": ["balance_sheet"],
        "periods": [f"20{10 + i}-12-31" for i in range(25)],
    }
    bs_norm, bs_applied = prepare_business_tool_arguments("get_stock_financials", us_bs)
    assert "drop_overseas_redundant_statements" in bs_applied
    assert "statements" not in bs_norm
    assert bs_norm["periods"] == 20
    validate_business_tool_arguments("get_stock_financials", bs_norm)

    # 2. get_stock_financials CN profitability/cash_flow conservative quarter inference across all 4 calendar buckets
    quarter_cases = [
        ("2026-02-15", "2025-09-30"),
        ("2026-06-15", "2026-03-31"),
        ("2026-09-20", "2026-06-30"),
        ("2026-12-27", "2026-09-30"),
    ]
    for as_of_day, expected_q in quarter_cases:
        cn_prof: dict[str, Any] = {
            "asset": "600519.SH",
            "dataset": "profitability",
            "periods": 4,
            "period": "annual",
        }
        cn_norm, applied_q = prepare_business_tool_arguments(
            "get_stock_financials", cn_prof, as_of=as_of_day
        )
        assert "infer_cn_financial_latest_quarter" in applied_q
        assert cn_norm["periods"] == [expected_q]
        assert "period" not in cn_norm
        validate_business_tool_arguments("get_stock_financials", cn_norm)

    cn_cf_norm, _ = prepare_business_tool_arguments(
        "get_stock_financials",
        {"asset": "300750.SZ", "dataset": "cash_flow", "period": "quarter"},
        as_of="2026-11-10",
    )
    assert cn_cf_norm["periods"] == ["2026-09-30"]
    assert "period" not in cn_cf_norm
    validate_business_tool_arguments("get_stock_financials", cn_cf_norm)

    # 3. get_financial_news: bare 6-digit CN suffix inference + auto-switch to cnstock when date filter used
    news_sz: dict[str, Any] = {
        "asset": "002594",
        "start_date": "2026-10-01",
        "end_date": "2026-10-15",
    }
    news_norm, news_applied = prepare_business_tool_arguments("get_financial_news", news_sz)
    assert "append_news_asset_sz_suffix" in news_applied
    assert "switch_news_source_to_cnstock" in news_applied
    assert news_norm["asset"] == "002594.SZ"
    assert news_norm["source"] == "cnstock"
    validate_business_tool_arguments("get_financial_news", news_norm)

    for bare, expected in (
        ("600519", "600519.SH"),
        ("688981", "688981.SH"),
        ("300750", "300750.SZ"),
        ("830799", "830799.BJ"),
        ("920001", "920001.BJ"),
    ):
        probe_norm, _ = prepare_business_tool_arguments(
            "get_financial_news", {"asset": bare, "source": "golddata", "end_date": "2026-10-15"}
        )
        assert probe_norm["asset"] == expected
        assert probe_norm["source"] == "cnstock"

    # Explicit source='zhiqiu' is NOT silently overridden; triggers cnstock_source_required with helpful hint
    news_zq_norm, _ = prepare_business_tool_arguments(
        "get_financial_news", {"source": "zhiqiu", "start_date": "2026-10-01"}
    )
    assert news_zq_norm["source"] == "zhiqiu"
    with pytest.raises(ContractViolationError) as exc_cnstock:
        validate_business_tool_arguments("get_financial_news", news_zq_norm)
    assert "source='cnstock'" in exc_cnstock.value.message

    # 4. get_stock_quote: tencent_overseas strips unsupported fields & refresh
    quote_ov: dict[str, Any] = {
        "assets": ["NVDA.US", "AAPL.US"],
        "view": "tencent_overseas",
        "fields": ["price", "pe_ttm"],
        "refresh": True,
    }
    quote_norm, quote_applied = prepare_business_tool_arguments("get_stock_quote", quote_ov)
    assert "strip_tencent_overseas_unsupported_params" in quote_applied
    assert "fields" not in quote_norm and "refresh" not in quote_norm
    validate_business_tool_arguments("get_stock_quote", quote_norm)

    # 5. get_intel_feed: clamp days > 30 -> 30 and < 1 -> 1 (including float)
    intel_hi_norm, intel_hi_applied = prepare_business_tool_arguments(
        "get_intel_feed", {"feed": "zhiqiu_hot_search", "days": 90}
    )
    assert "clamp_intel_days_max_30" in intel_hi_applied
    assert intel_hi_norm["days"] == 30
    validate_business_tool_arguments("get_intel_feed", intel_hi_norm)

    intel_lo_norm, intel_lo_applied = prepare_business_tool_arguments(
        "get_intel_feed", {"feed": "zhiqiu_hot_search", "days": 0.5}
    )
    assert "clamp_intel_days_min_1" in intel_lo_applied
    assert intel_lo_norm["days"] == 1
    validate_business_tool_arguments("get_intel_feed", intel_lo_norm)

    # 6. Tool-aware invalid_asset & contract error hints (both direct contract_policy and mcp_bridge wrapper)
    # 6a. get_stock_risk_metrics / get_stock_consensus with overseas -> CN-only guidance, NO "NVDA.US" example
    with pytest.raises(mcp_bridge.MCPToolError) as exc_risk:
        mcp_bridge._validate_business_tool_args("get_stock_risk_metrics", {"asset": "NVDA.US"})
    assert "该接口仅支持沪深 A 股，不支持港美股" in str(exc_risk.value)
    assert "NVDA.US" not in str(exc_risk.value)

    with pytest.raises(ContractViolationError) as exc_cons_ov:
        validate_business_tool_arguments(
            "get_stock_consensus", {"asset": "00700.HK", "view": "expect"}
        )
    assert "该接口仅支持沪深 A 股，不支持港美股" in exc_cons_ov.value.message
    assert "NVDA.US" not in exc_cons_ov.value.message

    # 6b. get_stock_consensus with company name -> stock_code_required_for_expect hint
    with pytest.raises(ContractViolationError) as exc_cons_name:
        validate_business_tool_arguments(
            "get_stock_consensus", {"query": "贵州茅台", "view": "expect"}
        )
    assert "6 位代码" in exc_cons_name.value.message

    # 6c. get_stock_quote mixed CN + overseas or sina_source overseas -> split & use tencent_overseas hint
    with pytest.raises(ContractViolationError) as exc_quote_mix:
        validate_business_tool_arguments(
            "get_stock_quote", {"assets": ["600519.SH", "NVDA.US"], "view": "snapshot"}
        )
    assert "view='tencent_overseas'" in exc_quote_mix.value.message
    assert "不传 fields" in exc_quote_mix.value.message

    with pytest.raises(ContractViolationError) as exc_quote_sina:
        validate_business_tool_arguments(
            "get_stock_quote", {"assets": ["00700.HK"], "view": "sina_source"}
        )
    assert "view='tencent_overseas'" in exc_quote_sina.value.message

    # 6d. get_stock_kline with CN index -> direct to get_index_kline; CN ETF -> direct to get_fund_kline
    for idx_code in ("000300.SH", "931087.SH", "399006.SZ", "899050.BJ"):
        with pytest.raises(ContractViolationError) as exc_idx_kline:
            validate_business_tool_arguments(
                "get_stock_kline",
                {"asset": idx_code, "start_date": "2026-01-01", "end_date": "2026-06-01"},
            )
        assert "get_index_kline" in exc_idx_kline.value.message
        assert exc_idx_kline.value.suggested_tool == "get_index_kline"

    for etf_code in ("510300.SH", "560010.SH", "588000.SH", "159915.SZ"):
        with pytest.raises(ContractViolationError) as exc_etf_kline:
            validate_business_tool_arguments(
                "get_stock_kline",
                {"asset": etf_code, "start_date": "2026-01-01", "end_date": "2026-06-01"},
            )
        assert "get_fund_kline" in exc_etf_kline.value.message
        assert exc_etf_kline.value.suggested_tool == "get_fund_kline"

    # 6e. unsupported_overseas_financial_dataset & unsupported_public_data_query hints
    with pytest.raises(ContractViolationError) as exc_ov_fin:
        validate_business_tool_arguments(
            "get_stock_financials", {"asset": "NVDA.US", "dataset": "profitability"}
        )
    assert "income_statement" in exc_ov_fin.value.message
    assert "balance_sheet" in exc_ov_fin.value.message

    with pytest.raises(ContractViolationError) as exc_pub:
        validate_business_tool_arguments(
            "get_economic_series",
            {"series": "us_cpi", "start_date": "2024-01-01", "end_date": "2025-06-01"},
        )
    assert "366" in exc_pub.value.message


@pytest.mark.asyncio
async def test_mcp_http_catalog_never_413_and_passes_as_of_to_normalizer(
    tmp_path: Path,
) -> None:
    """Verify rwb_datahub_catalog never 413s even with huge/borderline catalogs, initialize lists cross-market rules, and record.as_of flows into normalization."""
    from app.research_web.fingpt_harness.mcp_bridge import (
        LocalMCPTokenRegistry,
        create_local_mcp_harness_router,
    )
    from app.research_web.mcp_facade import harness as _facade

    executed_calls: list[tuple[str, dict[str, Any]]] = []
    catalog_holder: dict[str, Any] = {
        "providers": [{"id": f"prov-{i}", "status": "ok", "blob": "x" * 12_000} for i in range(45)]
    }

    class _HugeCatalogDataHub:
        def catalog(self) -> dict[str, Any]:
            return catalog_holder

        async def execute_tool(
            self, session_id: str, call_id: str, tool_name: str, cleaned: dict[str, Any]
        ) -> dict[str, Any]:
            _ = session_id, call_id
            executed_calls.append((tool_name, dict(cleaned)))
            return {
                "dataset_id": f"ds-{tool_name}",
                "status": "ok",
                "row_count": 1,
                "columns": ["asset", "period"],
                "sample": [{"asset": cleaned.get("asset"), "period": cleaned.get("periods")}],
            }

    registry = LocalMCPTokenRegistry()
    tok, _rec = registry.issue(
        session_id="sess-catalog",
        turn_id="turn-catalog",
        harness_id="builtin-codex",
        as_of="2026-06-15",
    )

    app = FastAPI()
    app.state.research = SimpleNamespace(
        store=Store(tmp_path / "store_mcp_catalog"),
        fingpt_harness=None,
        service_only=False,
        datahub=_HugeCatalogDataHub(),
    )
    app.include_router(create_local_mcp_harness_router(token_registry=registry))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. initialize instructions include cross-market boundaries
        r_init = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-03-26"},
            },
        )
        assert r_init.status_code == 200
        instructions = r_init.json()["result"]["instructions"]
        assert "tencent_overseas" in instructions
        assert "get_stock_risk_metrics" in instructions
        assert "balance_sheet" in instructions

        # 2. Huge catalog (>540 KB) compacts cleanly and returns HTTP 200 (never 413)
        r_huge = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {"name": "rwb_datahub_catalog", "arguments": {}},
            },
        )
        assert r_huge.status_code == 200
        assert len(r_huge.content) < _facade.HARNESS_RESPONSE_BYTES
        res_huge = r_huge.json()["result"]
        assert res_huge["isError"] is False
        sc = res_huge["structuredContent"]
        assert sc["catalog_compacted"] is True
        assert isinstance(sc["domains"], list) and len(sc["domains"]) >= 1
        first_dom = sc["domains"][0]
        assert set(first_dom.keys()) == {"id", "name", "tools"}
        assert all(isinstance(t, str) for t in first_dom["tools"])

        # 3. Borderline catalog (~230 KB, previously passed 0.72x then 413'd after double-serialization)
        catalog_holder = {
            "providers": [
                {"id": f"prov-{i}", "status": "ok", "blob": "y" * 10_000} for i in range(20)
            ]
        }
        r_border = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "rwb_datahub_catalog", "arguments": {}},
            },
        )
        assert r_border.status_code == 200
        assert len(r_border.content) < _facade.HARNESS_RESPONSE_BYTES
        assert r_border.json()["result"]["structuredContent"]["catalog_compacted"] is True

        # 4. End-to-end tools/call passes record.as_of ("2026-06-15") -> infers ["2026-03-31"]
        r_fin = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "jsonrpc": "2.0",
                "id": 4,
                "method": "tools/call",
                "params": {
                    "name": "get_stock_financials",
                    "arguments": {
                        "asset": "600519.SH",
                        "dataset": "cash_flow",
                        "periods": 4,
                        "period": "annual",
                    },
                },
            },
        )
        assert r_fin.status_code == 200
        assert r_fin.json()["result"]["isError"] is False
        assert executed_calls[-1] == (
            "get_stock_financials",
            {"asset": "600519.SH", "dataset": "cash_flow", "periods": ["2026-03-31"]},
        )

        # 5. End-to-end get_stock_quote with scalar overseas asset + fields auto-routes to tencent_overseas
        r_quote = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "jsonrpc": "2.0",
                "id": 5,
                "method": "tools/call",
                "params": {
                    "name": "get_stock_quote",
                    "arguments": {"asset": "TSLA.US", "fields": ["price"]},
                },
            },
        )
        assert r_quote.status_code == 200
        assert r_quote.json()["result"]["isError"] is False
        assert executed_calls[-1] == (
            "get_stock_quote",
            {"assets": ["TSLA.US"], "view": "tencent_overseas"},
        )

        # 6. End-to-end CN-only validation error wraps ContractViolationError cleanly over HTTP RPC
        r_risk = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {tok}"},
            json={
                "jsonrpc": "2.0",
                "id": 6,
                "method": "tools/call",
                "params": {
                    "name": "get_stock_risk_metrics",
                    "arguments": {"asset": "NVDA.US"},
                },
            },
        )
        assert r_risk.status_code == 200
        assert r_risk.json()["result"]["isError"] is True
        risk_err = json.loads(r_risk.json()["result"]["content"][0]["text"])["error"]
        assert risk_err["code"] == "invalid_tool_arguments"
        assert "该接口仅支持沪深 A 股，不支持港美股" in risk_err["message"]
        assert "NVDA.US" not in risk_err["message"]


@pytest.mark.asyncio
async def test_confirmed_outline_12_chapters_and_lead_synthesis_workspace_sync(
    tmp_path: Path,
) -> None:
    """11-12 research chapters never hit 10-subagent cap, and Stage 2 synthesis syncs workspace_files."""
    from app.research_web.fingpt_harness.mcp_bridge import create_local_mcp_harness_router

    class _TwelveChapterAdapter(HarnessAdapter):
        adapter_type = "codex"

        async def stream_turn(self, ctx: AdapterContext):
            if "-synthesis" in ctx.turn_id:
                final_artifact = ctx.workspace_dir / "artifacts" / "final_report.md"
                final_artifact.parent.mkdir(parents=True, exist_ok=True)
                final_artifact.write_text("# 最终 12 章深研汇总报告\n", encoding="utf-8")
                yield AdapterEvent(
                    kind="tool_call",
                    data={
                        "call_id": "synth_write_1",
                        "tool_name": "write_file",
                        "arguments": {"path": "artifacts/final_report.md"},
                    },
                )
                yield AdapterEvent(
                    kind="tool_result",
                    data={
                        "call_id": "synth_write_1",
                        "tool_name": "write_file",
                        "arguments": {"path": "artifacts/final_report.md"},
                        "status": "completed",
                        "result": "ok",
                    },
                )
                yield AdapterEvent(
                    kind="answer_delta",
                    data={"text": "# 12 章汇总完成"},
                )
                yield AdapterEvent(
                    kind="answer_final",
                    data={"text": "# 12 章汇总完成"},
                )
            else:
                yield AdapterEvent(
                    kind="answer_final",
                    data={"text": f"分章结论（{ctx.turn_id}）"},
                )

    store = Store(tmp_path / "store_12ch")
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _TwelveChapterAdapter(),
    )
    app = FastAPI()
    app.state.research = SimpleNamespace(
        store=store,
        fingpt_harness=orch,
        service_only=False,
        datahub=None,
    )
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    app.include_router(create_local_mcp_harness_router())

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_create = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "model": "gpt-5.4", "deep_research": True},
        )
        assert r_create.status_code == 201
        sid = r_create.json()["id"]

        # 12 non-synthesis chapters must all succeed without raising subagent_limit_exceeded (429)
        chapters = [f"专题维度 {i}：定量核验" for i in range(1, 13)]
        r_turn = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "按 12 项研究提纲并行研究",
                "deep_research": True,
                "confirmed_outline": {"chapters": chapters},
            },
        )
        assert r_turn.status_code == 202, r_turn.text
        detail = await _wait_for_idle(orch, sid)
        turn_rec = detail["turns"][-1]
        assert turn_rec["status"] == "completed"
        cm = turn_rec["collaboration_meta"]
        assert len(cm["branches"]) == 12
        assert all(b["status"] == "completed" for b in cm["branches"])
        # Stage 2 Lead Synthesis artifact must be persisted in workspace_files
        ws_paths = {f.get("path") for f in detail.get("workspace_files") or []}
        assert "artifacts/final_report.md" in ws_paths


@pytest.mark.asyncio
async def test_compare_mode_first_class_and_confirmed_outline_two_level_subtasks(
    tmp_path: Path,
) -> None:
    """Verify first-class backend compare_mode and 2-level confirmed_outline subtasks -> todo.md & prompts."""
    from app.research_web.fingpt_harness.prompt_builder import (
        build_outline_single_agent_instruction,
    )
    from app.research_web.fingpt_harness.subagents import (
        format_confirmed_outline_todo_markdown,
        normalize_confirmed_outline,
    )

    # 1. Unit checks: normalize_confirmed_outline + todo.md generation + single-agent prompt
    norm = normalize_confirmed_outline(
        {
            "chapters": ["盈利质量对比", "估值分位对比", "结论与配置建议"],
            "supplement_note": "统一使用最新年报口径",
            "chapter_specs": [
                {
                    "title": "盈利质量对比",
                    "subtasks": ["1.1 ROE 杜邦拆解", "自由现金流转换率"],
                },
                {
                    "title": "估值分位对比",
                    "subtasks": ["2.1 近五年 PE/PB 分位"],
                },
                {
                    "title": "结论与配置建议",
                    "subtasks": ["3.1 风险排序与适用资金偏好"],
                },
            ],
        }
    )
    assert norm is not None
    assert len(norm["chapter_specs"]) == 3
    assert norm["chapter_specs"][0]["subtasks"] == ["ROE 杜邦拆解", "自由现金流转换率"]

    todo_md = format_confirmed_outline_todo_markdown(norm)
    assert "- [ ] 1. 盈利质量对比" in todo_md
    assert "  - [ ] 1.1 ROE 杜邦拆解" in todo_md
    assert "  - [ ] 1.2 自由现金流转换率" in todo_md
    assert "  - [ ] 2.1 近五年 PE/PB 分位" in todo_md
    parsed_tree = parse_todo_tree(todo_md)
    assert len(parsed_tree) == 3
    assert [c["number"] for c in parsed_tree[0]["children"]] == ["1.1", "1.2"]
    assert [c["title"] for c in parsed_tree[0]["children"]] == ["ROE 杜邦拆解", "自由现金流转换率"]

    single_inst = build_outline_single_agent_instruction(norm)
    assert "1.1 ROE 杜邦拆解" in single_inst
    assert "1.2 自由现金流转换率" in single_inst
    assert "2.1 近五年 PE/PB 分位" in single_inst

    # 2. Direct build_mode_instructions for compare_mode (normal & plan_first)
    cmp_inst = build_mode_instructions(
        "quick", workspace_dir=tmp_path, deep_research=False, compare_mode=True
    )
    assert "compare_mode=true" in cmp_inst
    assert "标准化横向对比表" in cmp_inst
    assert "基期=100" in cmp_inst
    assert "风险排序" in cmp_inst

    cmp_plan_inst = build_mode_instructions(
        "quick", workspace_dir=tmp_path, deep_research=False, plan_first=True, compare_mode=True
    )
    assert "compare_mode=true" in cmp_plan_inst
    assert "提纲规划要求" in cmp_plan_inst

    # 3. End-to-end API: compare_mode=True keeps user prompt pure & injects directive server-side
    store = Store(tmp_path / "store_compare_subtasks")
    captured_ctxs: list[AdapterContext] = []

    async def _handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        captured_ctxs.append(ctx)
        yield AdapterEvent("answer_final", {"text": f"完成：{ctx.turn_id}"})

    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _RecordingAdapter(_handler),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_sess = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex"},
        )
        assert r_sess.status_code == 201
        sid = r_sess.json()["id"]

        # 3a. Single-turn compare_mode=True
        captured_ctxs.clear()
        r_cmp = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "对比贵州茅台与五粮液盈利能力",
                "deep_research": False,
                "compare_mode": True,
            },
        )
        assert r_cmp.status_code == 202, r_cmp.text
        d_cmp = await _wait_for_idle(orch, sid)
        assert d_cmp["turns"][-1].get("compare_mode") is True
        user_msgs = [m for m in d_cmp["messages"] if m.get("role") == "user"]
        assert user_msgs[-1]["text"] == "对比贵州茅台与五粮液盈利能力"
        assert "[横向对比工作流]" not in user_msgs[-1]["text"]
        assert "compare_mode=true" in captured_ctxs[-1].system_instructions
        assert "标准化横向对比表" in captured_ctxs[-1].system_instructions

        # 3b. Parallel confirmed_outline with 2-level subtasks + compare_mode=True
        captured_ctxs.clear()
        r_outline = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "按已确认的 3 项研究提纲启动分章并行深度研究",
                "deep_research": True,
                "compare_mode": True,
                "confirmed_outline": {
                    "chapters": ["盈利质量对比", "估值分位对比", "结论与配置建议"],
                    "chapter_specs": [
                        {
                            "title": "盈利质量对比",
                            "subtasks": ["ROE 杜邦拆解", "自由现金流转换率"],
                        },
                        {
                            "title": "估值分位对比",
                            "subtasks": ["近五年 PE/PB 分位"],
                        },
                        {
                            "title": "结论与配置建议",
                            "subtasks": ["风险排序与适用资金偏好"],
                        },
                    ],
                },
            },
        )
        assert r_outline.status_code == 202, r_outline.text
        d_out = await _wait_for_idle(orch, sid)
        assert d_out["turns"][-1]["status"] == "completed"
        assert d_out["turns"][-1].get("compare_mode") is True

        # Verify artifacts/todo.md was initialized with exact 2-level tree
        ws_root = orch._workspace(sid).root
        written_todo = (ws_root / "artifacts" / "todo.md").read_text(encoding="utf-8")
        assert "- [ ] 1. 盈利质量对比" in written_todo
        assert "  - [ ] 1.1 ROE 杜邦拆解" in written_todo
        assert "  - [ ] 1.2 自由现金流转换率" in written_todo
        assert "  - [ ] 2.1 近五年 PE/PB 分位" in written_todo
        assert len(d_out.get("todo_tree") or []) == 3
        assert [c["title"] for c in d_out["todo_tree"][0]["children"]] == [
            "ROE 杜邦拆解",
            "自由现金流转换率",
        ]

        # Verify parallel chapter subagents & lead synthesis received exact subtasks + compare_mode
        ch_ctxs = [c for c in captured_ctxs if "-ch-" in c.turn_id]
        synth_ctx = next(c for c in captured_ctxs if c.turn_id.endswith("-synthesis"))
        assert len(ch_ctxs) == 2
        ch1_ctx = next(c for c in ch_ctxs if "第 1 章：盈利质量对比" in c.prompt)
        ch2_ctx = next(c for c in ch_ctxs if "第 2 章：估值分位对比" in c.prompt)
        assert "本章节已确认的二级子任务清单（完成后请逐项核验）" in ch1_ctx.prompt
        assert "- [ ] 1.1 ROE 杜邦拆解" in ch1_ctx.prompt
        assert "- [ ] 1.2 自由现金流转换率" in ch1_ctx.prompt
        assert "- [ ] 2.1 近五年 PE/PB 分位" in ch2_ctx.prompt
        assert "风险排序与适用资金偏好" in synth_ctx.system_instructions
        assert "compare_mode=true" in synth_ctx.system_instructions

        # 3c. Single-agent confirmed_outline (deep_research=False) injects subtasks into prompt
        captured_ctxs.clear()
        r_single = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "按已确认的 2 项研究提纲开始研究",
                "deep_research": False,
                "confirmed_outline": {
                    "chapters": ["行业空间", "竞争壁垒"],
                    "chapter_specs": [
                        {"title": "行业空间", "subtasks": ["TAM 测算", "渗透率拐点"]},
                    ],
                },
            },
        )
        assert r_single.status_code == 202, r_single.text
        await _wait_for_idle(orch, sid)
        assert "1.1 TAM 测算" in captured_ctxs[-1].prompt
        assert "1.2 渗透率拐点" in captured_ctxs[-1].prompt


@pytest.mark.asyncio
async def test_compare_studio_deterministic_prefetch_and_turn_wiring(
    tmp_path: Path,
) -> None:
    """Verify Route A `/compare` Studio: pure quantitative analytics, PIT cutoff, fail-safe gaps, artifacts, and turn_meta persistence."""
    from app.research_web.fingpt_harness.compare_prefetch import (
        _align_price_maps,
        _compute_series_analytics,
        normalize_compare_options,
        resolve_compare_targets,
    )

    # 1. Options normalization & target resolution (anchored + raw codes + Chinese names)
    opts = normalize_compare_options({"window": "6m", "dimensions": ["performance", "risk", "bad"]})
    assert opts["window"] == "6m"
    assert opts["dimensions"] == ["performance", "risk"]

    targets_from_names = resolve_compare_targets([], "深度对比中际旭创和新易盛的业绩与回撤")
    assert [t["symbol"] for t in targets_from_names] == ["300308.SZ", "300502.SZ"]

    # 2. Exact intersection vs cross-market forward-fill alignment & analytics math
    dates_exact, aligned_exact, mode_exact = _align_price_maps(
        {
            "A.SH": {
                "2026-01-02": 100.0,
                "2026-01-03": 110.0,
                "2026-01-04": 99.0,
                "2026-01-05": 120.0,
                "2026-01-06": 125.0,
            },
            "B.SZ": {
                "2026-01-02": 50.0,
                "2026-01-03": 52.0,
                "2026-01-04": 48.0,
                "2026-01-05": 55.0,
                "2026-01-06": 60.0,
            },
        }
    )
    assert mode_exact == "exact_intersection"
    assert len(dates_exact) == 5
    stats_a = _compute_series_analytics(dates_exact, aligned_exact["A.SH"])
    assert stats_a["nav_series"] == [100.0, 110.0, 99.0, 120.0, 125.0]
    assert stats_a["period_return_pct"] == 25.0
    assert stats_a["max_drawdown_pct"] == -10.0
    assert stats_a["return_drawdown_ratio"] == 2.5

    # Cross-market sparse overlap uses forward-fill union without lookahead
    dates_ff, aligned_ff, mode_ff = _align_price_maps(
        {
            "300308.SZ": {"2026-01-02": 100.0, "2026-01-05": 110.0},
            "NVDA.US": {"2026-01-02": 200.0, "2026-01-03": 210.0, "2026-01-05": 220.0},
        }
    )
    assert mode_ff == "ffill_union"
    assert dates_ff == ["2026-01-02", "2026-01-03", "2026-01-05"]
    assert aligned_ff["300308.SZ"] == [100.0, 100.0, 110.0]

    # 3. End-to-end turn with deterministic mock DataHub (including PIT filter + partial financial failure)
    class _FakeCompareDataHub:
        def __init__(self) -> None:
            self._datasets: dict[str, list[dict[str, Any]]] = {}

        async def execute_tool(
            self, session_id: str, call_id: str, tool_name: str, args: dict[str, Any]
        ) -> dict[str, Any]:
            ds_id = f"ds-{call_id}"
            if tool_name == "get_stock_kline":
                sym = str(args.get("asset") or "")
                base_prices = (
                    [100.0, 105.0, 102.0, 115.0, 120.0, 130.0]
                    if sym == "300308.SZ"
                    else [50.0, 48.0, 45.0, 47.0, 52.0, 55.0]
                )
                dates = [
                    "2026-06-01",
                    "2026-06-02",
                    "2026-06-03",
                    "2026-06-04",
                    "2026-06-05",
                    "2026-07-10",  # strictly after as_of=2026-06-30 -> must be filtered out
                ]
                rows = [{"asset": sym, "date": d, "close": p} for d, p in zip(dates, base_prices)]
                self._datasets[ds_id] = rows
                return {
                    "status": "complete",
                    "provider": "akshare",
                    "dataset_id": ds_id,
                    "row_count": len(rows),
                }
            if tool_name == "get_stock_financials":
                sym = str(args.get("asset") or "")
                dataset = str(args.get("dataset") or "")
                if sym == "300502.SZ":
                    return {
                        "status": "failed",
                        "error": "上游接口超时",
                        "provider": "ext_eastmoney",
                    }
                if dataset == "profitability":
                    rows = [
                        {
                            "asset": sym,
                            "statDate": "2026-03-31",
                            "gpMargin": 0.463947,
                            "npMargin": 0.30,
                            "roeAvg": 0.185,
                            "epsTTM": 20.0,
                            "totalShare": 1_000_000_000.0,
                        }
                    ]
                    self._datasets[ds_id] = rows
                    return {
                        "status": "complete",
                        "provider": "baostock",
                        "dataset_id": ds_id,
                        "row_count": 1,
                    }
                rows = [
                    {
                        "SECURITY_CODE": "300308",
                        "REPORTDATE": "2026-09-30 00:00:00",  # future vs as_of=2026-06-30 -> ignored
                        "TOTAL_OPERATE_INCOME": 999e8,
                        "PARENT_NETPROFIT": 333e8,
                        "WEIGHTAVG_ROE": 99.0,
                    },
                    {
                        "SECURITY_CODE": "300308",
                        "REPORTDATE": "2026-03-31 00:00:00",
                        "TOTAL_OPERATE_INCOME": 200e8,
                        "PARENT_NETPROFIT": 60e8,
                        "WEIGHTAVG_ROE": 18.5,
                    },
                    {
                        "SECURITY_CODE": "300308",
                        "REPORTDATE": "2025-03-31 00:00:00",
                        "TOTAL_OPERATE_INCOME": 100e8,
                        "PARENT_NETPROFIT": 25e8,
                        "WEIGHTAVG_ROE": 12.0,
                    },
                ]
                self._datasets[ds_id] = rows
                return {
                    "status": "snapshot",
                    "provider": "ext_eastmoney",
                    "dataset_id": ds_id,
                    "row_count": len(rows),
                }
            return {"status": "failed", "error": "unsupported"}

        def rows(self, session_id: str, dataset_id: str, offset: int, limit: int) -> dict[str, Any]:
            all_rows = self._datasets.get(dataset_id, [])
            return {"items": all_rows[offset : offset + limit], "total": len(all_rows)}

    store = Store(tmp_path / "sessions_compare_studio")
    captured_ctxs: list[AdapterContext] = []

    async def _handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        captured_ctxs.append(ctx)
        yield AdapterEvent("answer_final", {"text": "基于同口径实证数据包完成分歧归因与风险排序。"})

    fake_research = SimpleNamespace(datahub=_FakeCompareDataHub())
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _RecordingAdapter(_handler),
        research_service=fake_research,
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_sess = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "quick"},
        )
        assert r_sess.status_code == 201
        sid = r_sess.json()["id"]

        r_turn = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "对比中际旭创与新易盛",
                "compare_mode": True,
                "compare_options": {
                    "window": "6m",
                    "dimensions": ["performance", "profitability", "risk"],
                },
                "as_of": "2026-06-30",
                "referenced_tickers": [
                    {
                        "symbol": "300308.SZ",
                        "name": "中际旭创",
                        "market": "CN",
                        "asset_type": "stock",
                    },
                    {
                        "symbol": "300502.SZ",
                        "name": "新易盛",
                        "market": "CN",
                        "asset_type": "stock",
                    },
                ],
            },
        )
        assert r_turn.status_code == 202, r_turn.text
        await _wait_for_idle(orch, sid)

        # Reload straight from disk to verify compare_bundle & compare_options persistence
        orch.ledgers.invalidate(sid)
        reloaded = (await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()
        turn_rec = reloaded["turns"][-1]
        assert turn_rec["compare_mode"] is True
        assert turn_rec["compare_options"]["window"] == "6m"
        bundle = turn_rec["compare_bundle"]
        assert bundle["date_range"]["end"] == "2026-06-05"  # 2026-07-10 excluded by PIT as_of!
        assert bundle["date_range"]["trading_days"] == 5
        a0 = next(a for a in bundle["assets"] if a["symbol"] == "300308.SZ")
        a1 = next(a for a in bundle["assets"] if a["symbol"] == "300502.SZ")
        assert a0["period_return_pct"] == 20.0
        assert a0["report_date"] == "2026-03-31"  # 2026-09-30 excluded by PIT as_of!
        assert a0["revenue_yoy_pct"] == 100.0
        assert a0["net_profit_yoy_pct"] == 140.0
        assert a0["gross_margin_pct"] == 46.39
        assert a0["pe_ttm"] == 6.0  # 120.0 / 20.0 derived from epsTTM
        assert a0["market_cap_yi"] == 1200.0  # 120.0 * 1e9 / 1e8 derived from totalShare
        assert a1["period_return_pct"] == 4.0
        assert a1["revenue_yi"] is None  # graceful missing value, never fabricated
        assert any("新易盛" in g for g in bundle["gaps"])
        assert bundle["chart_spec"]["version"] == 2
        assert [v["id"] for v in bundle["chart_spec"]["views"]] == [
            "nav",
            "return_drawdown",
            "relative_strength",
        ]

        # Zero-LLM live window switch endpoint (`POST /sessions/{sid}/compare-preview`)
        turns_before = len(reloaded["turns"])
        r_prev = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/compare-preview",
            json={
                "tickers": [
                    {
                        "symbol": "300308.SZ",
                        "name": "中际旭创",
                        "market": "CN",
                        "asset_type": "stock",
                    },
                    {
                        "symbol": "300502.SZ",
                        "name": "新易盛",
                        "market": "CN",
                        "asset_type": "stock",
                    },
                ],
                "window": "3m",
                "dimensions": ["performance", "valuation", "risk"],
                "as_of": "2026-06-30",
            },
        )
        assert r_prev.status_code == 200, r_prev.text
        prev_bundle = r_prev.json()["compare_bundle"]
        assert prev_bundle["window"] == "3m"
        assert prev_bundle["window_label"] == "近3月"
        assert prev_bundle["bundle_path"] is None  # preview does not mutate workspace artifacts

        # Custom exact date range (`start_date` ~ `end_date`) & YTD preset + 422 guard
        r_custom = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/compare-preview",
            json={
                "tickers": [
                    {
                        "symbol": "300308.SZ",
                        "name": "中际旭创",
                        "market": "CN",
                        "asset_type": "stock",
                    },
                    {
                        "symbol": "300502.SZ",
                        "name": "新易盛",
                        "market": "CN",
                        "asset_type": "stock",
                    },
                ],
                "window": "custom",
                "start_date": "2026-06-01",
                "end_date": "2026-06-05",
            },
        )
        assert r_custom.status_code == 200, r_custom.text
        custom_bundle = r_custom.json()["compare_bundle"]
        assert custom_bundle["window"] == "custom"
        assert custom_bundle["start_date"] == "2026-06-01"
        assert custom_bundle["end_date"] == "2026-06-05"
        assert custom_bundle["window_label"] == "2026-06-01 ~ 06-05"

        r_bad = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/compare-preview",
            json={
                "tickers": [
                    {"symbol": "300308.SZ", "name": "中际旭创"},
                    {"symbol": "300502.SZ", "name": "新易盛"},
                ],
                "window": "custom",
                "start_date": "2026-06-10",
                "end_date": "2026-06-01",
            },
        )
        assert r_bad.status_code == 422
        assert r_bad.json()["error"]["code"] == "invalid_compare_date_range"
        assert (
            len((await client.get(f"/api/research/fingpt-harness/sessions/{sid}")).json()["turns"])
            == turns_before
        )

        # Workspace artifacts persisted
        ws_root = orch._workspace(sid).root
        assert (ws_root / "artifacts" / "compare_nav.chart.json").is_file()
        assert (ws_root / "artifacts" / "compare_bundle.json").is_file()

        # Timeline & prompt injection verified
        assert any(
            item.get("tool_name") == "compare_prefetch" for item in (reloaded.get("timeline") or [])
        )
        assert "同口径实证看板已就绪" in captured_ctxs[-1].system_instructions
        assert "工作台已并行预取的同口径对比实证数据包" in captured_ctxs[-1].prompt
        assert "+100.00%" in captured_ctxs[-1].prompt


@pytest.mark.asyncio
async def test_compare_studio_v2_five_pillars_cross_asset_and_intervals(
    tmp_path: Path,
) -> None:
    """Verify all 5 Compare Studio V2 pillars: cross-asset routing (XAUUSD/ETF/futures/FX),
    financial quality & consensus, liquidity/Sharpe/Calmar, 3-stock multi-year annual returns,
    symmetric N×N correlation, switchable base_symbol, benchmark overlay, and strict None guards."""
    from app.research_web.fingpt_harness.compare_prefetch import (
        normalize_compare_options,
        resolve_compare_targets,
        run_compare_prefetch,
    )

    # 1. Options normalization preserves benchmark_symbol & base_symbol; cross-asset target resolution
    opts = normalize_compare_options(
        {
            "window": "3y",
            "benchmark_symbol": "spx",
            "base_symbol": "300502.sz",
        }
    )
    assert opts["benchmark_symbol"] == "SPX"
    assert opts["base_symbol"] == "300502.SZ"

    cross_targets = resolve_compare_targets(
        [], "对比 XAUUSD 伦敦金现、518880.SH 和 AU0 以及 USDCNH"
    )
    by_sym = {t["symbol"]: t for t in cross_targets}
    assert by_sym["XAUUSD"]["asset_class"] == "commodity"
    assert by_sym["518880.SH"]["asset_class"] == "etf"
    assert by_sym["AU0"]["asset_type"] == "futures"
    assert by_sym["AU0"]["asset_class"] == "commodity"
    assert by_sym["USDCNH"]["asset_class"] == "fx"

    # 2. Cross-asset XAUUSD + 518880.SH (ETF) + FX: verify tool routing, chunking, fund profile, no stock financials
    class _CrossAssetDataHub:
        def __init__(self) -> None:
            self.calls: list[tuple[str, dict[str, Any]]] = []
            self._datasets: dict[str, list[dict[str, Any]]] = {}

        async def execute_tool(
            self, session_id: str, call_id: str, tool_name: str, args: dict[str, Any]
        ) -> dict[str, Any]:
            self.calls.append((tool_name, dict(args)))
            ds_id = f"ds-{call_id}"
            if tool_name == "get_commodity_spot":
                assert "as_of" not in args  # ext_global_commodity rejects as_of
                assert args.get("limit", 0) <= 500
                rows = [
                    {
                        "date": "2025-01-02",
                        "close": 2650.0,
                        "currency": "USD",
                        "unit": "USD/盎司",
                    },
                    {
                        "date": "2025-06-02",
                        "close": 2800.0,
                        "currency": "USD",
                        "unit": "USD/盎司",
                    },
                    {
                        "date": "2025-12-30",
                        "close": 2915.0,
                        "currency": "USD",
                        "unit": "USD/盎司",
                    },
                    {
                        "date": "2026-01-05",
                        "close": 3000.0,
                        "currency": "USD",
                        "unit": "USD/盎司",
                    },
                    {
                        "date": "2026-03-10",
                        "close": 3180.0,
                        "currency": "USD",
                        "unit": "USD/盎司",
                    },
                    {
                        "date": "2026-05-15",
                        "close": 3021.0,
                        "currency": "USD",
                        "unit": "USD/盎司",
                    },
                    {
                        "date": "2026-06-15",
                        "close": 3312.5,
                        "currency": "USD",
                        "unit": "USD/盎司",
                    },
                    # Future bar past as_of=2026-06-30 must be clipped client-side
                    {
                        "date": "2026-07-15",
                        "close": 4500.0,
                        "currency": "USD",
                        "unit": "USD/盎司",
                    },
                ]
                self._datasets[ds_id] = rows
                return {
                    "status": "complete",
                    "provider": "ext_global_commodity",
                    "dataset_id": ds_id,
                }
            if tool_name == "get_fund_kline":
                assert args.get("period") == "day"  # ETF prefers day bars for turnover
                rows = [
                    {
                        "date": "2025-01-02",
                        "close": 6.00,
                        "turnover": 1.2e9,
                        "turnover_rate_pct": 2.4,
                    },
                    {
                        "date": "2025-06-02",
                        "close": 6.30,
                        "turnover": 1.5e9,
                        "turnover_rate_pct": 3.0,
                    },
                    {
                        "date": "2025-12-30",
                        "close": 6.60,
                        "turnover": 1.8e9,
                        "turnover_rate_pct": 3.6,
                    },
                    {
                        "date": "2026-01-05",
                        "close": 6.72,
                        "turnover": 2.0e9,
                        "turnover_rate_pct": 4.0,
                    },
                    {
                        "date": "2026-03-10",
                        "close": 7.10,
                        "turnover": 2.2e9,
                        "turnover_rate_pct": 4.2,
                    },
                    {
                        "date": "2026-05-15",
                        "close": 6.80,
                        "turnover": 1.9e9,
                        "turnover_rate_pct": 3.8,
                    },
                    {
                        "date": "2026-06-15",
                        "close": 7.20,
                        "turnover": 2.1e9,
                        "turnover_rate_pct": 4.1,
                    },
                ]
                self._datasets[ds_id] = rows
                return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
            if tool_name == "get_fund_detail":
                rows = [
                    {"field": "净资产规模", "value": "312.50亿元（截止至：2026-06-01）"},
                    {"field": "管理费率", "value": "0.50%（每年）"},
                    {"field": "托管费率", "value": "0.10%（每年）"},
                    {"field": "跟踪标的", "value": "上海黄金交易所Au99.99现货实盘合约"},
                    {"field": "业绩比较基准", "value": "国内黄金现货价格收益率"},
                    {"field": "基金经理人", "value": "许之彦"},
                ]
                self._datasets[ds_id] = rows
                return {"status": "snapshot", "provider": "eastmoney_fund", "dataset_id": ds_id}
            return {"status": "failed", "error": "unexpected_tool"}

        def rows(self, session_id: str, dataset_id: str, offset: int, limit: int) -> dict[str, Any]:
            all_rows = self._datasets.get(dataset_id, [])
            return {"items": all_rows[offset : offset + limit], "total": len(all_rows)}

    cross_hub = _CrossAssetDataHub()
    cross_out = await run_compare_prefetch(
        research_service=SimpleNamespace(datahub=cross_hub),
        workspace=None,
        session_id="sess-cross",
        referenced_tickers=[
            {"symbol": "XAUUSD", "name": "伦敦金现 (XAU/USD)", "asset_type": "commodity"},
            {"symbol": "518880.SH", "name": "黄金ETF华安", "asset_type": "etf"},
        ],
        prompt="",
        compare_options={"window": "3y"},
        as_of="2026-06-30",
    )
    assert cross_out is not None
    cross_bundle = cross_out["compare_bundle"]
    assert cross_bundle["version"] == 2
    assert cross_bundle["compare_profile"] == "mixed"
    # Verify >2Y commodity query split into <=620d chunks and NO stock financial calls made
    commodity_calls = [args for tool, args in cross_hub.calls if tool == "get_commodity_spot"]
    assert len(commodity_calls) >= 2
    assert not any(
        tool in {"get_stock_financials", "get_stock_consensus", "get_stock_flow_margin"}
        for tool, _ in cross_hub.calls
    )

    xau = next(a for a in cross_bundle["assets"] if a["symbol"] == "XAUUSD")
    etf = next(a for a in cross_bundle["assets"] if a["symbol"] == "518880.SH")
    assert xau["asset_class"] == "commodity"
    assert xau["currency"] == "USD"
    assert xau["unit"] == "USD/盎司"
    assert xau["latest_price"] == 3312.5  # 2026-07-15 clipped by PIT cutoff
    assert xau["period_return_pct"] == 25.0
    assert xau["pe_ttm"] is None and xau["ocf_yi"] is None and xau["fund_aum_yi"] is None
    assert etf["asset_class"] == "etf"
    assert etf["currency"] == "CNY"
    assert etf["avg_daily_amount_yi"] is not None and etf["avg_daily_amount_yi"] > 10.0
    assert etf["period_turnover_pct"] is not None and etf["period_turnover_pct"] > 2.0
    assert etf["fund_aum_yi"] == 312.5
    assert etf["management_fee_pct"] == 0.5
    assert etf["custody_fee_pct"] == 0.1
    assert etf["total_fee_pct"] == 0.6
    assert etf["tracking_target"] == "上海黄金交易所Au99.99现货实盘合约"
    assert etf["fund_manager"] == "许之彦"
    assert etf["pe_ttm"] is None and etf["revenue_yi"] is None

    # Metric rows should include fund_profile group and exclude stock-only valuation/quality groups
    cross_groups = {row["group"] for row in cross_bundle["metrics"]}
    assert "fund_profile" in cross_groups
    assert "valuation" not in cross_groups
    assert "quality" not in cross_groups
    assert [yr["year"] for yr in cross_bundle["annual_returns"]] == [2025, 2026]

    # 3. 3-Stock institutional compare: all 5 pillars via FastAPI routes (`/compare-preview` + `/turns`)
    #    Covers: tinysoft vs keyless pb/ps_ttm, OCF/收现比/debt_to_asset, dividend_yield=None guard,
    #    consensus forward_pe/growth/peg, flow_margin, Sharpe/Calmar/win_rate, 3-year annual returns,
    #    symmetric 3x3 correlation, base_symbol switch, and SPX->SP500 benchmark overlay with partial-span gap.
    multi_dates = [
        "2024-01-02",
        "2024-06-03",
        "2024-12-31",
        "2025-03-03",
        "2025-06-02",
        "2025-09-01",
        "2025-12-31",
        "2026-02-02",
        "2026-04-01",
        "2026-06-15",
    ]
    series_map = {
        "300308.SZ": [100.0, 120.0, 110.0, 132.0, 125.0, 150.0, 165.0, 170.0, 160.0, 198.0],
        "300502.SZ": [50.0, 58.0, 55.0, 62.0, 60.0, 72.0, 82.5, 88.0, 80.0, 99.0],
        "300394.SZ": [80.0, 76.0, 84.0, 82.0, 88.0, 86.0, 92.4, 90.0, 94.0, 96.0],
    }

    class _Institutional3StockDataHub:
        def __init__(self) -> None:
            self.index_calls: list[str] = []
            self.flow_spans: list[int] = []
            self._datasets: dict[str, list[dict[str, Any]]] = {}

        async def execute_tool(
            self, session_id: str, call_id: str, tool_name: str, args: dict[str, Any]
        ) -> dict[str, Any]:
            ds_id = f"ds-{call_id}"
            if tool_name == "get_stock_kline":
                sym = str(args.get("asset") or "")
                prices = series_map.get(sym, [])
                rows = [
                    {
                        "asset": sym,
                        "date": d,
                        "close": p,
                        "turnover": (3.0e9 if sym == "300308.SZ" else 1.5e9),
                        "turnover_rate_pct": (4.5 if sym == "300308.SZ" else 2.8),
                    }
                    for d, p in zip(multi_dates, prices)
                ]
                self._datasets[ds_id] = rows
                return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}

            if tool_name == "get_index_kline":
                idx_sym = str(args.get("index") or "")
                self.index_calls.append(idx_sym)
                if idx_sym == "000300.SH":
                    bm_prices = [
                        3400.0,
                        3570.0,
                        3740.0,
                        3680.0,
                        3800.0,
                        3900.0,
                        4114.0,
                        4050.0,
                        4150.0,
                        4250.0,
                    ]
                    rows = [{"date": d, "close": p} for d, p in zip(multi_dates, bm_prices)]
                    self._datasets[ds_id] = rows
                    return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
                if idx_sym == "SP500":
                    # Simulates Tencent ~100d shorter coverage: only last 3 dates of 3Y window
                    rows = [
                        {"date": "2026-02-02", "close": 6000.0},
                        {"date": "2026-04-01", "close": 5700.0},
                        {"date": "2026-06-15", "close": 6300.0},
                    ]
                    self._datasets[ds_id] = rows
                    return {"status": "complete", "provider": "global_indices", "dataset_id": ds_id}
                return {"status": "failed", "error": "invalid_index_identity"}

            if tool_name == "get_stock_quote":
                assets = args.get("assets") or []
                sym = str(assets[0]) if assets else ""
                if sym == "300308.SZ":
                    # Tinysoft returns `close` and `market_cap` in 万元!
                    rows = [
                        {
                            "asset": sym,
                            "close": 198.0,
                            "change_pct": 2.15,
                            "pe_ttm": 28.5,
                            "pb_mrq": 6.4,
                            "ps_ttm": 8.2,
                            "market_cap": 2200_0000.0,  # 2200 亿元 in 万元
                        }
                    ]
                    self._datasets[ds_id] = rows
                    return {"status": "snapshot", "provider": "tinysoft", "dataset_id": ds_id}
                return {"status": "failed", "error": "quote_unavailable"}

            if tool_name == "get_stock_financials":
                sym = str(args.get("asset") or "")
                dataset = str(args.get("dataset") or "")
                if sym == "300394.SZ":
                    return {"status": "failed", "error": "unavailable"}
                if dataset == "financial_highlights":
                    # Multi-quarter rows so keyless TTM revenue = 80 + 250 - 50 = 280 亿
                    rows = [
                        {
                            "SECURITY_CODE": sym[:6],
                            "REPORTDATE": "2026-03-31 00:00:00",
                            "TOTAL_OPERATE_INCOME": 80e8,
                            "PARENT_NETPROFIT": 20e8,
                            "WEIGHTAVG_ROE": 22.0,
                        },
                        {
                            "SECURITY_CODE": sym[:6],
                            "REPORTDATE": "2025-12-31 00:00:00",
                            "TOTAL_OPERATE_INCOME": 250e8,
                            "PARENT_NETPROFIT": 60e8,
                            "WEIGHTAVG_ROE": 20.0,
                        },
                        {
                            "SECURITY_CODE": sym[:6],
                            "REPORTDATE": "2025-03-31 00:00:00",
                            "TOTAL_OPERATE_INCOME": 50e8,
                            "PARENT_NETPROFIT": 12e8,
                            "WEIGHTAVG_ROE": 15.0,
                        },
                    ]
                    self._datasets[ds_id] = rows
                    return {"status": "snapshot", "provider": "ext_eastmoney", "dataset_id": ds_id}
                if dataset == "indicators":
                    rows = [
                        {
                            "report_period": "2026-03-31",
                            "资产负债率": "28.45%",
                            "每股净资产": "22.00元",
                            "每股经营现金流": "2.40元",
                            "销售毛利率": "36.50%",
                        }
                    ]
                    self._datasets[ds_id] = rows
                    return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
                if dataset == "profitability":
                    rows = [
                        {
                            "statDate": "2026-03-31",
                            "gpMargin": 0.365,
                            "npMargin": 0.25,
                            "roeAvg": 0.22,
                            "epsTTM": 6.6,
                            "totalShare": 1_000_000_000.0,  # 10亿股
                        }
                    ]
                    self._datasets[ds_id] = rows
                    return {"status": "complete", "provider": "baostock", "dataset_id": ds_id}
                if dataset == "cash_flow":
                    rows = [{"statDate": "2026-03-31", "CFOToNP": 1.18}]
                    self._datasets[ds_id] = rows
                    return {"status": "complete", "provider": "baostock", "dataset_id": ds_id}

            if tool_name == "get_stock_consensus":
                sym = str(args.get("asset") or "")
                if sym == "300308.SZ":
                    rows = [
                        {
                            "stock_code": "300308.SZ",
                            "price": 198.0,
                            "calc_date": "2026-06-15",
                            "eps_consensus": {
                                "2026": 9.9,
                                "2027": 12.87,
                            },  # FPE=20.0, g=+30%, PEG=0.67
                        }
                    ]
                    self._datasets[ds_id] = rows
                    return {"status": "snapshot", "provider": "zhiqiu_reports", "dataset_id": ds_id}
                if sym == "300502.SZ":
                    # Negative growth -> PEG must be strict None!
                    rows = [
                        {
                            "stock_code": "300502.SZ",
                            "price": 99.0,
                            "calc_date": "2026-06-15",
                            "eps_consensus": {"2026": 5.0, "2027": 4.5},
                        }
                    ]
                    self._datasets[ds_id] = rows
                    return {"status": "snapshot", "provider": "zhiqiu_reports", "dataset_id": ds_id}
                return {"status": "failed", "error": "no_consensus"}

            if tool_name == "get_stock_flow_margin":
                from datetime import date as _date

                s_dt = _date.fromisoformat(str(args["start_date"]))
                e_dt = _date.fromisoformat(str(args["end_date"]))
                self.flow_spans.append((e_dt - s_dt).days)
                assert (e_dt - s_dt).days < 60
                if args.get("dataset") == "fund_flow":
                    rows = [
                        {"date": "2026-06-12", "main_net": 1.2e8},
                        {"date": "2026-06-15", "main_net": 0.8e8},
                    ]
                    self._datasets[ds_id] = rows
                    return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
                if args.get("dataset") == "margin_trading" and args.get("asset") == "300308.SZ":
                    rows = [{"date": "2026-06-15", "financing_balance": 45.6e8}]
                    self._datasets[ds_id] = rows
                    return {"status": "complete", "provider": "tinysoft", "dataset_id": ds_id}
                return {"status": "failed", "error": "no_margin"}

            return {"status": "failed", "error": "unsupported"}

        def rows(self, session_id: str, dataset_id: str, offset: int, limit: int) -> dict[str, Any]:
            all_rows = self._datasets.get(dataset_id, [])
            return {"items": all_rows[offset : offset + limit], "total": len(all_rows)}

    store = Store(tmp_path / "sessions_compare_v2")
    captured_ctxs: list[AdapterContext] = []

    async def _handler(ctx: AdapterContext) -> AsyncIterator[AdapterEvent]:
        captured_ctxs.append(ctx)
        yield AdapterEvent("answer_final", {"text": "V2 机构级对比完成。"})

    hub3 = _Institutional3StockDataHub()
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=_FakeRegistry(),
        adapter_factory=lambda _spec: _RecordingAdapter(_handler),
        research_service=SimpleNamespace(datahub=hub3),
    )
    app = FastAPI()
    app.include_router(create_router(orchestrator_resolver=lambda _req: orch))
    transport = httpx.ASGITransport(app=app)
    tickers3 = [
        {"symbol": "300308.SZ", "name": "中际旭创", "market": "CN", "asset_type": "stock"},
        {"symbol": "300502.SZ", "name": "新易盛", "market": "CN", "asset_type": "stock"},
        {"symbol": "300394.SZ", "name": "天孚通信", "market": "CN", "asset_type": "stock"},
    ]
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_sess = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "builtin-codex", "mode": "quick"},
        )
        assert r_sess.status_code == 201
        sid = r_sess.json()["id"]

        # Preview with 000300.SH benchmark + switched base_symbol="300502.SZ"
        r_prev = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/compare-preview",
            json={
                "tickers": tickers3,
                "window": "3y",
                "benchmark_symbol": "000300.SH",
                "base_symbol": "300502.SZ",
                "as_of": "2026-06-30",
            },
        )
        assert r_prev.status_code == 200, r_prev.text
        b = r_prev.json()["compare_bundle"]
        assert b["version"] == 2
        assert b["compare_profile"] == "stock"
        assert b["base_symbol"] == "300502.SZ"
        assert b["benchmark_symbol"] == "000300.SH"
        assert b["risk_free_rate_pct"] == 2.0

        # Check all 3 assets
        a308 = next(a for a in b["assets"] if a["symbol"] == "300308.SZ")
        a502 = next(a for a in b["assets"] if a["symbol"] == "300502.SZ")
        a394 = next(a for a in b["assets"] if a["symbol"] == "300394.SZ")

        # Pillar 2: Financial quality & shareholder return (strict None for dividend_yield_pct!)
        assert a308["ocf_yi"] == 24.0  # 2.40 * 1e9 / 1e8
        assert a308["ocf_to_net_profit"] == 1.18  # baostock CFOToNP
        assert a308["debt_to_asset_pct"] == 28.45
        assert a308["dividend_yield_pct"] is None
        assert a394["ocf_yi"] is None and a394["debt_to_asset_pct"] is None

        # Pillar 3: Valuation depth & forward consensus (tinysoft quote vs keyless pb/ps_ttm fallback)
        assert a502["pb"] == 4.5  # keyless fallback: 99.0 / 22.0
        assert a502["ps_ttm"] == round((99.0 * 1e9) / 280e8, 2)  # keyless TTM rev = 280亿
        assert a308["forward_pe"] == 20.0
        assert a308["consensus_growth_pct"] == 30.0
        assert a308["peg"] == 0.67
        assert a502["consensus_growth_pct"] == -10.0
        assert a502["peg"] is None  # negative growth -> strict None
        assert a308["pe_percentile_3y"] is None and a308["pb_percentile_3y"] is None

        # Pillar 4: Liquidity & risk-adjusted returns
        assert a308["avg_daily_amount_yi"] == 30.0
        assert a308["period_turnover_pct"] == 4.5
        assert a308["sharpe_ratio"] is not None
        assert a308["calmar_ratio"] is not None
        assert a308["win_rate_pct"] is not None and 0.0 <= a308["win_rate_pct"] <= 100.0
        assert a308["net_inflow_yi"] == 2.0
        assert a308["margin_balance_yi"] == 45.6
        assert a502["margin_balance_yi"] is None  # missing -> strict None
        assert all(span < 60 for span in hub3.flow_spans)

        # Pillar 5: Annual returns (2024, 2025, 2026), symmetric 3x3 correlation, base_symbol & benchmark
        assert [row["year"] for row in b["annual_returns"]] == [2024, 2025, 2026]
        yr2024 = b["annual_returns"][0]
        assert yr2024["values"]["300308.SZ"] == 10.0
        assert yr2024["values"]["300502.SZ"] == 10.0
        yr2025 = b["annual_returns"][1]
        assert yr2025["values"]["300308.SZ"] == 50.0  # 165 / 110 - 1
        assert yr2025["values"]["300502.SZ"] == 50.0  # 82.5 / 55 - 1

        cm = b["correlation_matrix"]
        assert cm is not None
        assert cm["symbols"] == ["300308.SZ", "300502.SZ", "300394.SZ"]
        mat = cm["matrix"]
        assert len(mat) == 3 and all(len(r) == 3 for r in mat)
        for i in range(3):
            assert mat[i][i] == 1.0
            for j in range(3):
                assert mat[i][j] == mat[j][i]
        # Switched base_symbol="300502.SZ"
        assert a502["corr_vs_base"] == 1.0
        assert a308["corr_vs_base"] == mat[0][1]
        rs_view = next(v for v in b["chart_spec"]["views"] if v["id"] == "relative_strength")
        assert "新易盛" in rs_view["subtitle"]
        assert all(s["name"].endswith("/ 新易盛") for s in rs_view["series"])

        # Benchmark overlay in bundle + dashed series in chart_spec
        bm = b["benchmark"]
        assert bm is not None
        assert bm["symbol"] == "000300.SH"
        assert bm["name"] == "沪深300"
        assert bm["total_return_pct"] == 25.0
        assert len(bm["normalized_series"]) == len(b["chart_spec"]["x_axis"]["categories"])
        bm_chart_series = [s for s in b["chart_spec"]["series"] if s.get("is_benchmark")]
        assert len(bm_chart_series) == 1
        assert bm_chart_series[0]["style"] == "dashed"

        # Preview with SPX benchmark -> normalized to SP500 (never calls SPX!) + partial-span gap note
        r_spx = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/compare-preview",
            json={
                "tickers": tickers3,
                "window": "3y",
                "benchmark_symbol": "SPX",
                "as_of": "2026-06-30",
            },
        )
        assert r_spx.status_code == 200, r_spx.text
        b_spx = r_spx.json()["compare_bundle"]
        assert "SP500" in hub3.index_calls
        assert "SPX" not in hub3.index_calls
        assert b_spx["benchmark"]["name"] == "标普500"
        # Leading dates before SP500's 2026-02-02 start are None; primary 10-day span is preserved!
        assert b_spx["date_range"]["trading_days"] == 10
        assert b_spx["benchmark"]["normalized_series"][0] is None
        assert b_spx["benchmark"]["normalized_series"][-1] == 105.0
        assert any("标普500" in g and "仅覆盖" in g for g in b_spx["gaps"])

        # Live (non-historical-PIT) preview verifies tinysoft quote unit conversion (万元->亿元, close, pb_mrq, ps_ttm)
        r_live = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/compare-preview",
            json={
                "tickers": tickers3,
                "window": "1y",
            },
        )
        assert r_live.status_code == 200, r_live.text
        b_live = r_live.json()["compare_bundle"]
        live308 = next(a for a in b_live["assets"] if a["symbol"] == "300308.SZ")
        assert live308["latest_price"] == 198.0
        assert live308["market_cap_yi"] == 2200.0  # 2200_0000 万元 -> 2200.0 亿元
        assert live308["pe_ttm"] == 28.5
        assert live308["pb"] == 6.4  # from tinysoft pb_mrq
        assert live308["ps_ttm"] == 8.2

        # Commodity + Futures (`XAUUSD` vs `AU0`) & FX (`USDCNH` never fabricates K-line)
        class _FuturesFxHub:
            def __init__(self) -> None:
                self._ds: dict[str, list[dict[str, Any]]] = {}

            async def execute_tool(
                self, session_id: str, call_id: str, tool_name: str, args: dict[str, Any]
            ) -> dict[str, Any]:
                ds_id = f"ds-{call_id}"
                if tool_name == "get_commodity_spot":
                    rows = [
                        {
                            "date": "2026-06-01",
                            "close": 3100.0,
                            "currency": "USD",
                            "unit": "USD/盎司",
                        },
                        {
                            "date": "2026-06-02",
                            "close": 3162.0,
                            "currency": "USD",
                            "unit": "USD/盎司",
                        },
                    ]
                    self._ds[ds_id] = rows
                    return {
                        "status": "complete",
                        "provider": "ext_global_commodity",
                        "dataset_id": ds_id,
                    }
                if tool_name == "get_futures_kline":
                    rows = [
                        {"date": "2026-06-01", "close": 720.0, "amount": 9.0e9, "currency": "CNY"},
                        {"date": "2026-06-02", "close": 734.4, "amount": 9.5e9, "currency": "CNY"},
                    ]
                    self._ds[ds_id] = rows
                    return {"status": "complete", "provider": "ext_gjresearch", "dataset_id": ds_id}
                if tool_name == "get_index_quote" and args.get("index") == "USDCNH":
                    rows = [
                        {"index_id": "USDCNH", "price": 7.25, "change_pct": 0.12, "currency": "CNH"}
                    ]
                    self._ds[ds_id] = rows
                    return {"status": "snapshot", "provider": "global_indices", "dataset_id": ds_id}
                return {"status": "failed", "error": "unsupported"}

            def rows(
                self, session_id: str, dataset_id: str, offset: int, limit: int
            ) -> dict[str, Any]:
                all_rows = self._ds.get(dataset_id, [])
                return {"items": all_rows[offset : offset + limit], "total": len(all_rows)}

        cf_out = await run_compare_prefetch(
            research_service=SimpleNamespace(datahub=_FuturesFxHub()),
            workspace=None,
            session_id="sess-cmd-fx",
            referenced_tickers=[
                {"symbol": "XAUUSD", "name": "伦敦金现 (XAU/USD)", "asset_type": "commodity"},
                {"symbol": "AU0", "name": "沪金主连 AU0", "asset_type": "futures"},
                {"symbol": "USDCNH", "name": "美元/离岸人民币", "asset_type": "fx"},
            ],
            prompt="",
            compare_options={"window": "1m"},
        )
        assert cf_out is not None
        cf_bundle = cf_out["compare_bundle"]
        assert cf_bundle["compare_profile"] == "commodity"
        au0 = next(a for a in cf_bundle["assets"] if a["symbol"] == "AU0")
        fx = next(a for a in cf_bundle["assets"] if a["symbol"] == "USDCNH")
        assert au0["asset_class"] == "commodity" and au0["unit"] == "元/克"
        assert au0["avg_daily_amount_yi"] == 92.5
        assert fx["asset_class"] == "fx" and fx["latest_price"] == 7.25
        assert fx["period_return_pct"] is None  # no fabricated FX K-line
        assert any("USDCNH" in g and "暂缺历史日线" in g for g in cf_bundle["gaps"])

        # Full turn wiring with CompareOptionsPayload(benchmark_symbol, base_symbol) + prompt_builder check
        r_turn = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "深度对比光模块三巨头",
                "compare_mode": True,
                "compare_options": {
                    "window": "3y",
                    "benchmark_symbol": "000300.SH",
                    "base_symbol": "300502.SZ",
                },
                "as_of": "2026-06-30",
                "referenced_tickers": tickers3,
            },
        )
        assert r_turn.status_code == 202, r_turn.text
        await _wait_for_idle(orch, sid)
        assert "夏普/卡玛" in captured_ctxs[-1].system_instructions
        assert "不要在正文机械粘贴原始对比大表" in captured_ctxs[-1].system_instructions
        assert "分年度收益概览" in captured_ctxs[-1].prompt
        assert "叠加市场基准：沪深300(000300.SH)" in captured_ctxs[-1].prompt
        assert "日收益相关性矩阵" in captured_ctxs[-1].prompt


@pytest.mark.asyncio
async def test_compare_v2_qa_fixes_broker_routing_and_cn_serialization(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify V2 QA fixes:
    1. CN `get_stock_financials(dataset='indicators')` skips US `ext_sec_edgar` and selects `akshare`.
    2. CN `get_index_kline('000300.SH')` skips `tinysoft` in auto mode and routes cleanly to `akshare`.
    3. `run_compare_prefetch` serializes CN quotes/klines/indicators/flow behind `cn_market_sem`
       and completes primary K-lines + benchmark before secondary enrichments."""
    from app.research_web.datahub import BusinessQuery, catalog
    from app.research_web.datahub.broker import resolve
    from app.research_web.datahub.task_contracts import business_query
    from app.research_web.fingpt_harness.compare_prefetch import run_compare_prefetch

    monkeypatch.setattr(catalog, "_dependency_status", lambda *_args: (True, None))

    # 1. CN `indicators` must never hijack to `ext_sec_edgar`
    _, q_ind = business_query(
        "get_stock_financials",
        {"request_id": "qa-1", "asset": "300308.SZ", "dataset": "indicators", "periods": 8},
    )
    res_ind = resolve(q_ind, environ={}, connection_statuses={})
    assert res_ind.provider_id == "akshare"
    assert any(
        a["source"] == "ext_sec_edgar" and a["reason"] == "data_not_equivalent"
        for a in res_ind.attempted_sources
    )

    # Explicit SEC EDGAR CIK query still resolves to `ext_sec_edgar`
    res_sec = resolve(
        BusinessQuery(
            capability="financials",
            source="ext_sec_edgar",
            parameters={"asset": "0000320193"},
        ),
        environ={},
        connection_statuses={},
    )
    assert res_sec.provider_id == "ext_sec_edgar"

    # 2. CN index kline (`000300.SH`) routes to `akshare` even when `tinysoft` is configured & ready
    ts_ready = {"tinysoft": {"configured": True, "secret_configured": True}}
    _, q_idx = business_query(
        "get_index_kline",
        {
            "request_id": "qa-2",
            "index": "000300.SH",
            "start_date": "2025-01-01",
            "end_date": "2026-01-01",
        },
    )
    res_idx = resolve(q_idx, environ={}, connection_statuses=ts_ready)
    assert res_idx.provider_id == "akshare"
    assert any(
        a["source"] == "tinysoft" and a["reason"] == "data_not_equivalent"
        for a in res_idx.attempted_sources
    )

    # CN stock kline still resolves to `tinysoft` when configured
    _, q_stk = business_query(
        "get_stock_kline",
        {
            "request_id": "qa-3",
            "asset": "300308.SZ",
            "start_date": "2025-01-01",
            "end_date": "2026-01-01",
            "adjustment": "qfq",
        },
    )
    res_stk = resolve(q_stk, environ={}, connection_statuses=ts_ready)
    assert res_stk.provider_id == "tinysoft"

    # 3. `run_compare_prefetch` never overlaps CN akshare/tinysoft calls and runs Phase 1 before Phase 2
    cn_gated_tools = {
        "get_stock_kline",
        "get_index_kline",
        "get_stock_quote",
        "get_stock_flow_margin",
    }

    class _SerializedAuditHub:
        def __init__(self) -> None:
            self.active_cn = 0
            self.max_cn = 0
            self.event_log: list[str] = []
            self._ds: dict[str, list[dict[str, Any]]] = {}

        async def execute_tool(
            self, session_id: str, call_id: str, tool_name: str, args: dict[str, Any]
        ) -> dict[str, Any]:
            is_cn_gated = tool_name in cn_gated_tools or (
                tool_name == "get_stock_financials" and args.get("dataset") == "indicators"
            )
            if is_cn_gated:
                self.active_cn += 1
                self.max_cn = max(self.max_cn, self.active_cn)
            self.event_log.append(f"start:{tool_name}:{args.get('dataset') or ''}")
            await asyncio.sleep(0.01)
            try:
                ds_id = f"ds-{call_id}"
                if tool_name in {"get_stock_kline", "get_index_kline"}:
                    rows = [
                        {"date": "2026-06-01", "close": 100.0, "turnover": 1.0e9},
                        {"date": "2026-06-02", "close": 102.0, "turnover": 1.1e9},
                        {"date": "2026-06-03", "close": 105.0, "turnover": 1.2e9},
                        {"date": "2026-06-04", "close": 103.0, "turnover": 1.0e9},
                        {"date": "2026-06-05", "close": 108.0, "turnover": 1.3e9},
                    ]
                    self._ds[ds_id] = rows
                    return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
                if tool_name == "get_stock_quote":
                    sym = (args.get("assets") or [""])[0]
                    rows = [{"asset": sym, "close": 108.0, "pe_ttm": 25.0, "pb_mrq": 5.0}]
                    self._ds[ds_id] = rows
                    return {"status": "snapshot", "provider": "tinysoft", "dataset_id": ds_id}
                if tool_name == "get_stock_financials" and args.get("dataset") == "indicators":
                    rows = [
                        {
                            "report_period": "2026-03-31",
                            "资产负债率": "30.0%",
                            "每股净资产": "20.0元",
                        }
                    ]
                    self._ds[ds_id] = rows
                    return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
                if tool_name == "get_stock_flow_margin" and args.get("dataset") == "fund_flow":
                    rows = [{"date": "2026-06-05", "main_net": 5e7}]
                    self._ds[ds_id] = rows
                    return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
                return {"status": "failed", "error": "unused"}
            finally:
                self.event_log.append(f"end:{tool_name}:{args.get('dataset') or ''}")
                if is_cn_gated:
                    self.active_cn -= 1

        def rows(self, session_id: str, dataset_id: str, offset: int, limit: int) -> dict[str, Any]:
            all_rows = self._ds.get(dataset_id, [])
            return {"items": all_rows[offset : offset + limit], "total": len(all_rows)}

    audit_hub = _SerializedAuditHub()
    out = await run_compare_prefetch(
        research_service=SimpleNamespace(datahub=audit_hub),
        workspace=None,
        session_id="sess-serial",
        referenced_tickers=[
            {"symbol": "300308.SZ", "name": "中际旭创", "market": "CN", "asset_type": "stock"},
            {"symbol": "300502.SZ", "name": "新易盛", "market": "CN", "asset_type": "stock"},
            {"symbol": "300394.SZ", "name": "天孚通信", "market": "CN", "asset_type": "stock"},
        ],
        prompt="",
        compare_options={"window": "1y", "benchmark_symbol": "000300.SH"},
    )
    assert out is not None
    assert audit_hub.max_cn == 1  # ZERO concurrent CN akshare/tinysoft bursts!
    last_primary_end = max(
        i
        for i, ev in enumerate(audit_hub.event_log)
        if ev in {"end:get_stock_kline:", "end:get_index_kline:"}
    )
    first_secondary_start = min(
        i
        for i, ev in enumerate(audit_hub.event_log)
        if ev.startswith(
            (
                "start:get_stock_quote:",
                "start:get_stock_financials:indicators",
                "start:get_stock_flow_margin:",
            )
        )
    )
    assert last_primary_end < first_secondary_start
    assert out["compare_bundle"]["benchmark"] is not None
    assert out["compare_bundle"]["benchmark"]["symbol"] == "000300.SH"


def test_compare_prefetch_latest_completed_cn_session_alignment() -> None:
    """Verify prior-session helper aligns weekend/Monday to prior Friday for WorkDisk hits."""
    from datetime import date as _date

    from app.research_web.fingpt_harness.compare_prefetch import _latest_completed_cn_session

    assert _latest_completed_cn_session(_date(2026, 12, 30)) == _date(2026, 12, 29)  # Wed -> Tue
    assert _latest_completed_cn_session(_date(2026, 12, 28)) == _date(2026, 12, 25)  # Mon -> Fri
    assert _latest_completed_cn_session(_date(2026, 12, 27)) == _date(2026, 12, 25)  # Sun -> Fri
    assert _latest_completed_cn_session(_date(2026, 12, 26)) == _date(2026, 12, 25)  # Sat -> Fri


@pytest.mark.asyncio
async def test_compare_studio_v2_1_polish_annual_partial_benchmark_alpha_beta_ir_and_debt_ratio() -> (
    None
):
    """Verify Compare Studio V2.1 backend upgrades:
    1. Partial-year annotations (`trading_days`, `is_partial`, `label_suffix`) on `annual_returns`.
    2. Benchmark `excess_return_pct`, `beta`, `information_ratio` on `assets[]` and `metrics[]`
       ONLY when benchmark is active (and strict `None` for beta/IR when <20 return days).
    3. `debt_to_asset_pct` enrichment via DataHub `execute_internal_business_query` (`akshare` THS)
       with bounded TTL cache reuse and strict `None` on failure.
    4. Continuous `relative_strength` curve with zero `None` gaps on aligned positive series."""
    from datetime import date as _date
    from datetime import timedelta as _timedelta

    from app.research_web.fingpt_harness.compare_prefetch import (
        _CN_DEBT_RATIO_CACHE,
        _compute_annual_returns,
        _compute_benchmark_relative_metrics,
        run_compare_prefetch,
    )

    _CN_DEBT_RATIO_CACHE.clear()

    # 1. Partial-year annotations on `annual_returns`
    dates_multi = [
        "2021-12-28",
        "2021-12-29",
        "2021-12-30",
        "2021-12-31",
        "2022-01-04",
        "2022-12-30",
        "2026-01-05",
        "2026-12-29",
    ]
    prices_multi = {
        "A.SZ": [100.0, 101.0, 102.0, 105.0, 106.0, 126.0, 130.0, 189.0],
        "B.SZ": [50.0, 50.5, 51.0, 51.0, 52.0, 56.1, 57.0, 67.32],
    }
    ann = _compute_annual_returns(dates_multi, prices_multi, ["A.SZ", "B.SZ"], current_year=2026)
    assert [r["year"] for r in ann] == [2021, 2022, 2026]
    assert ann[0]["trading_days"] == 4
    assert ann[0]["is_partial"] is True
    assert ann[0]["label_suffix"] == "4日"
    assert ann[1]["is_partial"] is False
    assert ann[1]["label_suffix"] is None
    assert ann[2]["is_partial"] is True
    assert ann[2]["label_suffix"] == "今年以来"

    # Past-year partial start (>=15 trading days -> "06-01起") and partial end (< Dec 25 -> "至06-30")
    dates_past = [
        *[f"2024-06-{d:02d}" for d in range(1, 21)],
        "2025-01-02",
        "2025-06-30",
    ]
    prices_past = {
        "A.SZ": [100.0 + i for i in range(len(dates_past))],
        "B.SZ": [50.0 + i * 0.5 for i in range(len(dates_past))],
    }
    ann_past = _compute_annual_returns(dates_past, prices_past, ["A.SZ", "B.SZ"], current_year=2026)
    assert ann_past[0]["is_partial"] is True
    assert ann_past[0]["label_suffix"] == "06-01起"
    assert ann_past[1]["is_partial"] is True
    assert ann_past[1]["label_suffix"] == "至06-30"

    # 2. Pure math check for `_compute_benchmark_relative_metrics`
    # <20 return days -> excess_return_pct computed, beta & IR strictly None
    ex_short, beta_short, ir_short = _compute_benchmark_relative_metrics(
        [100.0, 105.0, 110.0, 120.0],
        [1000.0, 1010.0, 1020.0, 1050.0],
        bm_total_return_pct=5.0,
    )
    assert ex_short == 15.0
    assert beta_short is None
    assert ir_short is None

    # >=25 return days with deterministic beta ~= 1.5 and positive alpha
    bm_returns = [0.012 if i % 3 == 0 else (-0.008 if i % 3 == 1 else 0.005) for i in range(30)]
    bm_series = [1000.0]
    a_series = [100.0]
    for i, rb in enumerate(bm_returns):
        bm_series.append(bm_series[-1] * (1.0 + rb))
        ra = 1.5 * rb + 0.002 + (0.0005 if i % 2 == 0 else -0.0005)
        a_series.append(a_series[-1] * (1.0 + ra))
    bm_tot = round(((bm_series[-1] / bm_series[0]) - 1.0) * 100.0, 2)
    ex_long, beta_long, ir_long = _compute_benchmark_relative_metrics(
        a_series, bm_series, bm_total_return_pct=bm_tot
    )
    assert ex_long is not None and ex_long > 0
    assert beta_long is not None and 1.45 <= beta_long <= 1.55
    assert ir_long is not None and ir_long > 0

    # 3. End-to-end `run_compare_prefetch` with 30 trading days + benchmark + THS debt ratio + cache reuse
    base_dt = _date(2026, 4, 1)
    sim_dates: list[str] = []
    cur = base_dt
    while len(sim_dates) < 31:
        if cur.weekday() < 5:
            sim_dates.append(cur.isoformat())
        cur += _timedelta(days=1)

    b_series = [50.0]
    for i, rb in enumerate(bm_returns):
        b_series.append(b_series[-1] * (1.0 + 0.8 * rb - 0.001))

    class _V21PolishHub:
        def __init__(self) -> None:
            self.ths_calls: list[str] = []
            self._ds: dict[str, list[dict[str, Any]]] = {}

        async def execute_tool(
            self, session_id: str, call_id: str, tool_name: str, args: dict[str, Any]
        ) -> dict[str, Any]:
            ds_id = f"ds-{call_id}"
            if tool_name == "get_stock_kline":
                sym = str(args.get("asset") or "")
                px = a_series if sym == "300308.SZ" else b_series
                rows = [{"asset": sym, "date": d, "close": p} for d, p in zip(sim_dates, px)]
                self._ds[ds_id] = rows
                return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
            if tool_name == "get_index_kline" and args.get("index") == "000300.SH":
                rows = [{"date": d, "close": p} for d, p in zip(sim_dates, bm_series)]
                self._ds[ds_id] = rows
                return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
            if tool_name == "get_stock_financials":
                sym = str(args.get("asset") or "")
                ds = str(args.get("dataset") or "")
                if ds == "financial_highlights":
                    rows = [
                        {
                            "SECURITY_CODE": sym[:6],
                            "REPORTDATE": "2026-03-31 00:00:00",
                            "TOTAL_OPERATE_INCOME": 200e8,
                            "PARENT_NETPROFIT": 50e8,
                            "WEIGHTAVG_ROE": 20.0,
                        }
                    ]
                    self._ds[ds_id] = rows
                    return {"status": "complete", "provider": "ext_eastmoney", "dataset_id": ds_id}
                if ds == "indicators":
                    # Simulates WorkDisk lake hit (has bps/ocf_per_share, debt_to_assets=None)
                    rows = [
                        {
                            "asset": sym,
                            "report_period": "2026-03-31",
                            "bps": 80.11,
                            "ocf_per_share": 6.80,
                            "debt_to_assets": None,
                        }
                    ]
                    self._ds[ds_id] = rows
                    return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
            return {"status": "failed", "error": "unused"}

        async def execute_internal_business_query(
            self, session_id: str, call_id: str, query: Any
        ) -> dict[str, Any]:
            sym = str(query.parameters.get("asset") or "")
            self.ths_calls.append(sym)
            if sym == "300308.SZ":
                ds_id = f"ths-{call_id}"
                self._ds[ds_id] = [{"report_period": "2026-03-31", "资产负债率": "23.46%"}]
                return {"status": "complete", "provider": "akshare", "dataset_id": ds_id}
            return {"status": "failed", "error": "ths_unavailable"}

        def rows(self, session_id: str, dataset_id: str, offset: int, limit: int) -> dict[str, Any]:
            all_rows = self._ds.get(dataset_id, [])
            return {"items": all_rows[offset : offset + limit], "total": len(all_rows)}

    hub = _V21PolishHub()
    tickers2 = [
        {"symbol": "300308.SZ", "name": "中际旭创", "market": "CN", "asset_type": "stock"},
        {"symbol": "300502.SZ", "name": "新易盛", "market": "CN", "asset_type": "stock"},
    ]

    # Run WITHOUT benchmark -> excess/beta/IR strictly None & omitted from metrics[]
    out_no_bm = await run_compare_prefetch(
        research_service=SimpleNamespace(datahub=hub),
        workspace=None,
        session_id="sess-v21-nobm",
        referenced_tickers=tickers2,
        prompt="",
        compare_options={"window": "3m"},
        as_of="2026-06-30",
    )
    assert out_no_bm is not None
    b_nobm = out_no_bm["compare_bundle"]
    a0_nb = next(a for a in b_nobm["assets"] if a["symbol"] == "300308.SZ")
    a1_nb = next(a for a in b_nobm["assets"] if a["symbol"] == "300502.SZ")
    assert a0_nb["debt_to_asset_pct"] == 23.46
    assert a1_nb["debt_to_asset_pct"] is None  # THS failed -> strict None
    assert (
        a0_nb["excess_return_pct"] is None
        and a0_nb["beta"] is None
        and a0_nb["information_ratio"] is None
    )
    nobm_metric_keys = {m["key"] for m in b_nobm["metrics"]}
    assert "excess_return_pct" not in nobm_metric_keys
    assert "beta" not in nobm_metric_keys
    assert "information_ratio" not in nobm_metric_keys
    assert hub.ths_calls.count("300308.SZ") == 1

    # Run WITH benchmark -> excess/beta/IR populated + 3 risk rows emitted + 300308.SZ debt cached (no 2nd THS call!)
    out_bm = await run_compare_prefetch(
        research_service=SimpleNamespace(datahub=hub),
        workspace=None,
        session_id="sess-v21-bm",
        referenced_tickers=tickers2,
        prompt="",
        compare_options={"window": "3m", "benchmark_symbol": "000300.SH"},
        as_of="2026-06-30",
    )
    assert out_bm is not None
    b_bm = out_bm["compare_bundle"]
    a0 = next(a for a in b_bm["assets"] if a["symbol"] == "300308.SZ")
    assert a0["debt_to_asset_pct"] == 23.46
    assert hub.ths_calls.count("300308.SZ") == 1  # served from TTL cache!
    assert a0["excess_return_pct"] == ex_long
    assert a0["beta"] == beta_long
    assert a0["information_ratio"] == ir_long
    bm_metrics_by_key = {m["key"]: m for m in b_bm["metrics"]}
    assert bm_metrics_by_key["excess_return_pct"]["group"] == "risk"
    assert bm_metrics_by_key["excess_return_pct"]["format"] == "signed_pct"
    assert bm_metrics_by_key["beta"]["group"] == "risk"
    assert bm_metrics_by_key["beta"]["better"] is None
    assert bm_metrics_by_key["information_ratio"]["group"] == "risk"
    assert bm_metrics_by_key["information_ratio"]["better"] == "high"
    # Verify relative_strength series has zero None gaps
    rs_view = next(v for v in b_bm["chart_spec"]["views"] if v["id"] == "relative_strength")
    assert all(v is not None for s in rs_view["series"] for v in s["data"])


def test_mentions_and_compare_resolve_csi_total_return_and_sw1_indices():
    from app.research_web.fingpt_harness.compare_prefetch import (
        _CN_INDEX_RE,
        _TICKER_TOKEN_RE,
        _infer_market_and_type,
    )
    from app.research_web.fingpt_harness.mentions import search_tickers_for_mentions

    hits = search_tickers_for_mentions("H00922", limit=5)
    assert hits and hits[0]["symbol"] == "H00922.CSI"
    assert hits[0]["asset_type"] == "index"
    assert "中证红利全收益" in hits[0]["name"]

    hits_name = search_tickers_for_mentions("中证红利全收益", limit=5)
    assert hits_name and hits_name[0]["symbol"] == "H00922.CSI"

    hits_sw1 = search_tickers_for_mentions("801010", limit=5)
    assert hits_sw1 and hits_sw1[0]["symbol"] == "801010.SI"
    assert hits_sw1[0]["name"] == "农林牧渔"

    hits_synth = search_tickers_for_mentions("H00999", limit=5)
    assert hits_synth and hits_synth[0]["symbol"] == "H00999.CSI"
    assert hits_synth[0]["asset_type"] == "index"

    for sym in (
        "H00922.CSI",
        "000922.CSI",
        "932000.CSI",
        "950096.CSI",
        "980001.CNI",
        "993508.SSI",
        "801010.SI",
    ):
        assert _CN_INDEX_RE.match(sym)
        assert _TICKER_TOKEN_RE.search(f"对比 {sym} 与 000300.SH")
        assert _infer_market_and_type(sym) == ("CN", "index")


@pytest.mark.asyncio
async def test_mentions_resolves_gb2312_l2_pinyin_via_directory_and_local_lake(
    tmp_path: Path,
) -> None:
    from app.research_web.fingpt_harness.mentions import _score_ticker_row, pinyin_abbr

    rows = [
        ("300394.SZ", "300394", "天孚通信", "stock", "SZ"),
        ("000568.SZ", "000568", "泸州老窖", "stock", "SZ"),
        ("000027.SZ", "000027", "深圳能源", "stock", "SZ"),
        ("002466.SZ", "002466", "天齐锂业", "stock", "SZ"),
        ("002015.SZ", "002015", "协鑫能科", "stock", "SZ"),
        ("603605.SH", "603605", "珀莱雅", "stock", "SH"),
        ("688002.SH", "688002", "睿创微纳", "stock", "SH"),
        ("000828.SZ", "000828", "东莞控股", "stock", "SZ"),
    ]

    # 1. Via live AssetDirectory-shaped search using full GB2312 L2 pinyin_abbr
    class _PinyinDirectory:
        def search(self, query: str, limit: int = 20) -> dict[str, Any]:
            q_low = query.strip().lower()
            scored = []
            for sym, code, name, atype, exch in rows:
                item = {
                    "asset": sym,
                    "code": code,
                    "name": name,
                    "market": "CN",
                    "exchange": exch,
                    "asset_type": atype,
                    "pinyin_abbr": pinyin_abbr(name),
                }
                sc = _score_ticker_row({**item, "symbol": sym}, q_low)
                if sc > 0:
                    scored.append((sc, item))
            scored.sort(key=lambda pair: (-pair[0], pair[1]["asset"]))
            return {"items": [item for _, item in scored[:limit]]}

    store = Store(tmp_path / "sessions_dir")
    fake_research = SimpleNamespace(
        store=store,
        asset_workspace=SimpleNamespace(directory=_PinyinDirectory()),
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

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for query, expected_symbol in [
            ("tftx", "300394.SZ"),
            ("300394", "300394.SZ"),
            ("lzlj", "000568.SZ"),
            ("szny", "000027.SZ"),
            ("tqly", "002466.SZ"),
            ("xxnk", "002015.SZ"),
            ("ply", "603605.SH"),
            ("rcwn", "688002.SH"),
            ("dwkg", "000828.SZ"),
        ]:
            resp = await client.get(
                "/api/research/fingpt-harness/mentions",
                params={"q": query, "limit": 5},
            )
            assert resp.status_code == 200
            tickers = resp.json()["tickers"]
            assert tickers and tickers[0]["symbol"] == expected_symbol, (query, tickers)

    # 2. Via local_reader.search_lake_assets_cached when AssetDirectory is unavailable
    lake_rows = [*rows, ("H00922.CSI", "H00922", "中证红利全收益指数", "benchmark", "CSI")]

    class _FakeLocalReader:
        def search_lake_assets_cached(self, query: str, limit: int = 20) -> list[dict[str, Any]]:
            q_low = query.strip().lower()
            scored = []
            for sym, code, name, atype, exch in lake_rows:
                rec = {
                    "symbol": sym,
                    "code": code,
                    "name": name,
                    "asset_type": atype,
                    "exchange": exch,
                    "pinyin_abbr": pinyin_abbr(name),
                }
                sc = _score_ticker_row(rec, q_low)
                if sc > 0:
                    scored.append((sc, rec))
            scored.sort(key=lambda pair: (-pair[0], pair[1]["symbol"]))
            return [rec for _, rec in scored[:limit]]

    store2 = Store(tmp_path / "sessions_lake")
    lake_research = SimpleNamespace(
        store=store2,
        local_reader=_FakeLocalReader(),
        service_only=False,
    )
    orch2 = FinGPTHarnessOrchestrator(
        store2,
        harness_registry=_FakeRegistry(),
        library_picker=_FakeLibraryPicker(),
        research_service=lake_research,
    )
    app2 = FastAPI()
    app2.state.research = lake_research
    app2.include_router(create_router(orchestrator_resolver=lambda _req: orch2))
    transport2 = httpx.ASGITransport(app=app2)
    async with httpx.AsyncClient(transport=transport2, base_url="http://test") as client:
        for query, expected_symbol in [
            ("tftx", "300394.SZ"),
            ("300394", "300394.SZ"),
            ("lzlj", "000568.SZ"),
            ("szny", "000027.SZ"),
            ("zzhlqsy", "H00922.CSI"),
        ]:
            resp = await client.get(
                "/api/research/fingpt-harness/mentions",
                params={"q": query, "limit": 5},
            )
            assert resp.status_code == 200
            tickers = resp.json()["tickers"]
            assert tickers and tickers[0]["symbol"] == expected_symbol, (query, tickers)
