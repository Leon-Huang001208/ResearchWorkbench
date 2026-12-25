"""Offline contract & subprocess tests for FinGPT M1 External Harness Runtime."""

from __future__ import annotations

import asyncio
import json
import os
import stat
import sys
import textwrap
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from threading import Thread
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.research_web.fingpt_harness import (
    AntigravityAdapter,
    ClaudeCodeAdapter,
    CodexAdapter,
    ExternalDSHAdapter,
    FinGPTHarnessOrchestrator,
    GenericCLIAdapter,
    HarnessMCPBridge,
    HarnessRuntimeError,
    SessionWorkspace,
    build_mode_instructions,
    create_router,
    mode_permission_policy,
)
from app.research_web.store import Store


def _write_exec_script(path: Path, body: str) -> Path:
    script = f"#!{sys.executable}\n" + textwrap.dedent(body).lstrip()
    path.write_text(script, encoding="utf-8")
    path.chmod(path.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    return path


class _FakeHarnessRegistry:
    """In-memory stand-in matching HarnessRegistryService's locked #7/#8/#10/#11 interface."""

    def __init__(self, specs: dict[str, dict[str, Any]], *, allowed: bool = True) -> None:
        self.specs = specs
        self.allowed = allowed
        self.preference_updates: list[tuple[str, str | None]] = []

    def is_allowed(self) -> bool:
        return self.allowed

    def get_harness(self, harness_id: str) -> dict[str, Any] | None:
        spec = self.specs.get(harness_id)
        return dict(spec) if spec is not None else None

    def resolve_for_fingpt(
        self,
        harness_id: str | None = None,
        model: str | None = None,
        *,
        require_ready: bool = True,
    ) -> dict[str, Any]:
        hid = harness_id or "builtin-codex"
        spec = self.specs.get(hid)
        if spec is None:
            raise HarnessRuntimeError(f"未找到外置 Harness：{hid}", "harness_not_found", 404)
        out = dict(spec)
        if model:
            out["model"] = model
        if require_ready and out.get("available") is False:
            raise HarnessRuntimeError("Harness 未就绪", "harness_not_ready", 503)
        return out

    def set_preference(
        self, harness_id: str, model: str | None = None, mode: str | None = None
    ) -> dict[str, Any]:
        self.preference_updates.append((harness_id, model))
        return {"harness_id": harness_id, "model": model or "", "mode": mode or "quick"}


async def _wait_for_turn_finish(
    orch: FinGPTHarnessOrchestrator, sid: str, timeout: float = 10.0
) -> dict[str, Any]:
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        detail = orch.detail(sid)
        if detail["status"] != "running" and detail["active_turn_id"] is None:
            return detail
        await asyncio.sleep(0.03)
    raise AssertionError(f"Turn did not finish within {timeout}s: {orch.detail(sid)}")


def _make_test_app(
    tmp_path: Path,
    specs: dict[str, dict[str, Any]],
    *,
    allowed: bool = True,
    stop_grace_seconds: float = 0.4,
) -> tuple[FastAPI, Store, FinGPTHarnessOrchestrator, _FakeHarnessRegistry]:
    store = Store(tmp_path / "store")
    registry = _FakeHarnessRegistry(specs, allowed=allowed)
    bridge = HarnessMCPBridge(
        origin="http://127.0.0.1:18088",
        token_provider=lambda sid, tid: f"rwb_pat_scoped_{sid[:8]}_{tid[:8]}",
    )
    orch = FinGPTHarnessOrchestrator(
        store,
        harness_registry=registry,
        mcp_bridge=bridge,
        stop_grace_seconds=stop_grace_seconds,
    )

    class _FakeResearch:
        service_only = False

        def __init__(self) -> None:
            self.store = store
            self.harness_registry = registry
            self.fingpt_harness = orch

    app = FastAPI()
    app.state.research = _FakeResearch()
    app.include_router(create_router())
    return app, store, orch, registry


@pytest.mark.asyncio
async def test_codex_adapter_full_5_artifacts_and_mcp_token_isolation(tmp_path: Path) -> None:
    """Codex subprocess emits plan, DataHub vs Web sources, thinking, workspace file, and real usage."""
    capture_file = tmp_path / "codex_capture.json"
    fake_codex = _write_exec_script(
        tmp_path / "fake_codex.py",
        f"""
        import json, os, sys
        from pathlib import Path

        prompt = sys.stdin.read()
        Path({str(capture_file)!r}).write_text(json.dumps({{
            "argv": sys.argv[1:],
            "cwd": os.getcwd(),
            "prompt": prompt,
            "mcp_url": os.environ.get("RWB_MCP_HARNESS_URL"),
            "mcp_token": os.environ.get("RWB_MCP_HARNESS_TOKEN"),
        }}, ensure_ascii=False), encoding="utf-8")

        def emit(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        emit({{"type": "thread.started", "thread_id": "thread-codex-001"}})
        emit({{"type": "item.completed", "item": {{"id": "plan-1", "type": "todo_list", "items": [
            {{"id": "1", "content": "查询贵州茅台 DataHub 行情与估值", "status": "completed"}},
            {{"id": "2", "content": "联网补充最新行业新闻并绘制图表", "status": "in_progress"}}
        ]}}}})
        emit({{"type": "item.completed", "item": {{"id": "r-1", "type": "reasoning", "text": "先核对 DataHub PIT 估值，再检索公开新闻。"}}}})
        emit({{"type": "item.started", "item": {{"id": "dh-1", "type": "mcp_tool_call", "server": "rwb-datahub", "tool": "get_stock_quote", "arguments": {{"asset": "600519.SH"}}}}}})
        emit({{"type": "item.completed", "item": {{"id": "dh-1", "type": "mcp_tool_call", "server": "rwb-datahub", "tool": "get_stock_quote", "arguments": {{"asset": "600519.SH"}}, "duration_ms": 88, "result": {{
            "dataset_id": "ds-600519-quote",
            "provider": "wind",
            "as_of": "2026-12-24",
            "title": "600519.SH 实时行情快照",
            "row_count": 1,
            "summary": "收盘价 1520.00，PE(TTM) 21.3"
        }}}}}})
        emit({{"type": "item.completed", "item": {{"id": "web-1", "type": "web_search", "query": "白酒 2026 消费趋势", "duration_ms": 140, "results": [
            {{"title": "2026 白酒渠道调研", "url": "https://news.example.com/baijiu-2026", "source": "财经网", "snippet": "高端白酒批价企稳"}}
        ]}}}})

        art_dir = Path(os.getcwd()) / "artifacts"
        art_dir.mkdir(parents=True, exist_ok=True)
        (art_dir / "valuation_chart.svg").write_text("<svg xmlns='http://www.w3.org/2000/svg'></svg>", encoding="utf-8")
        (art_dir / "calc.py").write_text("print('pe=21.3')\\n", encoding="utf-8")
        emit({{"type": "item.completed", "item": {{"id": "fc-1", "type": "file_change", "changes": [{{"path": "artifacts/valuation_chart.svg", "kind": "created"}}]}}}})
        emit({{"type": "item.completed", "item": {{"id": "msg-1", "type": "agent_message", "text": "贵州茅台估值处于历史中枢偏下 [S1]，结合公开渠道反馈 [S2] 维持跟踪。"}}}})
        emit({{"type": "turn.completed", "usage": {{"input_tokens": 1200, "cached_input_tokens": 300, "output_tokens": 450}}}})
        """,
    )

    specs = {
        "builtin-codex": {
            "id": "builtin-codex",
            "name": "Codex CLI",
            "kind": "local_cli",
            "adapter_type": "codex",
            "command": str(fake_codex),
            "executable_path": str(fake_codex),
            "default_model": "gpt-5.4",
            "available": True,
            "fingpt_supported": True,
        }
    }
    app, _, orch, _ = _make_test_app(tmp_path, specs)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        created = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={
                "harness_id": "builtin-codex",
                "model": "gpt-5.4",
                "mode": "agent",
                "title": "茅台研究",
            },
        )
        assert created.status_code == 201
        sid = created.json()["id"]

        resp = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "分析 600519.SH 估值与最新渠道趋势", "as_of": "2026-12-24"},
        )
        assert resp.status_code == 202
        detail = await _wait_for_turn_finish(orch, sid)

        # Verify subprocess flags & secret safety (token ONLY in env, NEVER in argv!)
        captured = json.loads(capture_file.read_text(encoding="utf-8"))
        assert captured["argv"][:2] == ["exec", "--json"]
        assert "--web-search" in captured["argv"]
        assert "-m" in captured["argv"] and "gpt-5.4" in captured["argv"]
        assert "rwb_pat_scoped_" not in " ".join(captured["argv"])
        assert captured["mcp_url"] == "http://127.0.0.1:18088/mcp/harness"
        assert captured["mcp_token"].startswith("rwb_pat_scoped_")
        assert Path(captured["cwd"]).name == "workspace"

        # Verify all 5 intermediate artifact types in unified SessionDetail
        assert detail["status"] == "completed"
        assert detail["session_family"] == "external_harness"
        assert len(detail["plan"]) == 2
        assert detail["plan"][0]["status"] == "completed"
        assert detail["plan"][1]["status"] == "in_progress"

        # Strict DataHub vs Web source separation
        datahub_sources = [s for s in detail["sources"] if s["source_kind"] == "datahub"]
        web_sources = [s for s in detail["sources"] if s["source_kind"] == "web"]
        assert len(datahub_sources) == 1
        assert datahub_sources[0]["id"] == "S1"
        assert datahub_sources[0]["dataset_id"] == "ds-600519-quote"
        assert datahub_sources[0]["provider"] == "wind"
        assert datahub_sources[0]["as_of"] == "2026-12-24"
        assert datahub_sources[0]["url"] is None

        assert len(web_sources) == 1
        assert web_sources[0]["id"] == "S2"
        assert web_sources[0]["url"] == "https://news.example.com/baijiu-2026"
        assert web_sources[0]["accessed_at"] is not None
        assert web_sources[0]["dataset_id"] is None

        # Thinking & tool steps
        thinking_steps = [s for s in detail["steps"] if s["kind"] == "thinking"]
        tool_steps = [s for s in detail["steps"] if s["kind"] == "tool_call"]
        assert len(thinking_steps) == 1
        assert "PIT" in thinking_steps[0]["summary"]
        assert len(tool_steps) == 2

        # Workspace files + preview/download endpoints
        file_paths = {f["path"] for f in detail["workspace_files"]}
        assert "artifacts/valuation_chart.svg" in file_paths
        assert "artifacts/calc.py" in file_paths

        files_resp = await client.get(f"/api/research/fingpt-harness/sessions/{sid}/files")
        assert files_resp.status_code == 200
        assert len(files_resp.json()["items"]) == 2

        preview_resp = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/artifacts/calc.py",
            params={"meta": 1},
        )
        assert preview_resp.status_code == 200
        assert preview_resp.json()["preview_kind"] == "text"
        assert "pe=21.3" in preview_resp.json()["content"]

        dl_resp = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/artifacts/calc.py",
            params={"download": 1},
        )
        assert dl_resp.status_code == 200
        assert "attachment" in dl_resp.headers.get("content-disposition", "")

        # Real turn_meta + token_usage
        assert len(detail["turns"]) == 1
        meta = detail["turns"][0]
        assert meta["harness_id"] == "builtin-codex"
        assert meta["model"] == "gpt-5.4"
        assert meta["mode"] == "agent"
        assert isinstance(meta["duration_ms"], int) and meta["duration_ms"] >= 0
        assert meta["token_usage"] == {
            "input_tokens": 1200,
            "output_tokens": 450,
            "cache_read_tokens": 300,
            "total_tokens": 1650,
        }
        assert detail["messages"][1]["turn_meta"] == meta

    await orch.close()


@pytest.mark.asyncio
async def test_claude_code_antigravity_and_external_dsh_adapters(tmp_path: Path) -> None:
    """Claude Code, Antigravity (missing usage -> null), External DSH CLI + HTTP/SSE, Generic CLI."""
    fake_claude = _write_exec_script(
        tmp_path / "fake_claude.py",
        """
        import json, sys

        _ = sys.stdin.read()
        def emit(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        emit({"type": "system", "subtype": "init", "session_id": "claude-sess-999"})
        emit({"type": "assistant", "message": {"content": [
            {"type": "thinking", "thinking": "分解财务指标并核对行业新闻。"},
            {"type": "tool_use", "id": "tu-plan", "name": "TodoWrite", "input": {"todos": [
                {"content": "拉取营收利润", "status": "completed"},
                {"content": "对比同业估值", "status": "in_progress"}
            ]}},
            {"type": "tool_use", "id": "tu-dh", "name": "mcp__rwb-datahub__get_stock_financials", "input": {"asset": "300308.SZ"}},
            {"type": "tool_use", "id": "tu-web", "name": "WebSearch", "input": {"query": "中际旭创 1.6T 光模块"}}
        ]}})
        emit({"type": "user", "message": {"content": [
            {"type": "tool_result", "tool_use_id": "tu-dh", "content": json.dumps({
                "dataset_id": "ds-300308-fin", "provider": "gjresearch", "as_of": "2026-09-30", "title": "300308.SZ 财报"
            })},
            {"type": "tool_result", "tool_use_id": "tu-web", "content": json.dumps({
                "results": [{"title": "光模块出货跟踪", "url": "https://example.org/optical", "snippet": "1.6T 放量"}]
            })}
        ]}})
        emit({"type": "stream_event", "event": {"type": "content_block_delta", "delta": {"type": "text_delta", "text": "中际旭创营收高增 [S1]，"}}})
        emit({"type": "result", "session_id": "claude-sess-999", "result": "中际旭创营收高增 [S1]，1.6T 光模块持续放量 [S2]。", "usage": {
            "input_tokens": 800, "output_tokens": 200, "cache_read_input_tokens": 150
        }})
        """,
    )

    fake_agy = _write_exec_script(
        tmp_path / "fake_agy.py",
        """
        import json, sys

        _ = sys.stdin.read()
        def emit(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        emit({"type": "init", "conversation_id": "agy-conv-77"})
        emit({"type": "update_steps", "steps": [{"title": "检索黄金宏观指标", "status": "completed"}]})
        emit({"type": "thinking", "text": "评估实际利率与央行购金趋势。"})
        emit({"type": "tool_call", "id": "agy-t1", "tool_name": "rwb_pit_allocate", "arguments": {}})
        emit({"type": "tool_result", "id": "agy-t1", "tool_name": "rwb_pit_allocate", "result": {
            "dataset_id": "ds-pit-alloc", "provider": "pit_lake", "as_of": "2026-12-20", "title": "PIT 宏观配置"
        }})
        emit({"type": "web_search", "url": "https://gold.example.com/report", "title": "WGC 黄金需求报告"})
        emit({"type": "delta", "text": "黄金受央行购金与实际利率下行支撑。"})
        # Intentionally omit usage -> token_usage fields MUST remain None (never fabricated).
        """,
    )

    fake_edsh_cli = _write_exec_script(
        tmp_path / "fake_edsh.py",
        """
        import json, sys

        _ = sys.stdin.read()
        def emit(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        emit({"type": "todo/write", "data": {"todos": [{"content": "核对债市收益率", "status": "completed"}]}})
        emit({"type": "tool/call", "data": {"call_id": "ed-1", "tool": "get_macro_series", "arguments": {"series": "CN10Y"}}})
        emit({"type": "tool/result", "data": {"call_id": "ed-1", "tool": "get_macro_series", "result": {"dataset_id": "ds-cn10y", "provider": "fred", "as_of": "2026-12-24"}}})
        emit({"type": "assistant/chunk", "data": {"chunk": {"type": "reasoning-delta", "text": "分析期限利差变化。"}}})
        emit({"type": "assistant/chunk", "data": {"chunk": {"type": "text-delta", "text": "十年国债收益率维持低位。"}}})
        emit({"type": "turn/end", "data": {"usage": {"inputTokens": 500, "outputTokens": 120, "totalTokens": 620}}})
        """,
    )

    fake_generic = _write_exec_script(
        tmp_path / "fake_generic.py",
        """
        import sys
        _ = sys.stdin.read()
        print("通用 CLI 流式输出第一段。", flush=True)
        print("第二段结论。", flush=True)
        """,
    )

    # Start a local HTTP/SSE mock server for External DSH HTTP mode.
    class _SSEHandler(BaseHTTPRequestHandler):
        def do_POST(self) -> None:
            length = int(self.headers.get("Content-Length", "0"))
            _ = self.rfile.read(length)
            self.send_response(200)
            self.send_header("Content-Type", "text/event-stream")
            self.end_headers()
            frames = [
                (
                    "todo_write",
                    {"todos": [{"content": "HTTP 外部 DSH 任务", "status": "completed"}]},
                ),
                (
                    "source",
                    {
                        "source_kind": "web",
                        "title": "外部 DSH 网页",
                        "url": "https://dsh.example.com/brief",
                    },
                ),
                ("delta", {"text": "来自 External DSH HTTP/SSE 的实时研究结论。"}),
                (
                    "done",
                    {"usage": {"input_tokens": 310, "output_tokens": 90, "total_tokens": 400}},
                ),
            ]
            for ev_name, payload in frames:
                chunk = (
                    f"event: {ev_name}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"
                ).encode()
                self.wfile.write(chunk)
                self.wfile.flush()

        def log_message(self, format: str, *args: Any) -> None:
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), _SSEHandler)
    port = server.server_address[1]
    thread = Thread(target=server.serve_forever, daemon=True)
    thread.start()

    try:
        specs = {
            "builtin-claude": {
                "id": "builtin-claude",
                "name": "Claude Code",
                "kind": "local_cli",
                "adapter_type": "claude_code",
                "command": str(fake_claude),
                "executable_path": str(fake_claude),
                "default_model": "claude-sonnet-4-6",
                "available": True,
                "fingpt_supported": True,
            },
            "builtin-agy": {
                "id": "builtin-agy",
                "name": "Antigravity (agy)",
                "kind": "local_cli",
                "adapter_type": "antigravity",
                "command": str(fake_agy),
                "executable_path": str(fake_agy),
                "default_model": "gemini-2.5-pro",
                "available": True,
                "fingpt_supported": True,
            },
            "builtin-external-dsh": {
                "id": "builtin-external-dsh",
                "name": "外部 DSH CLI",
                "kind": "external_dsh",
                "adapter_type": "external_dsh",
                "command": str(fake_edsh_cli),
                "executable_path": str(fake_edsh_cli),
                "transport": "cli",
                "default_model": "dsh-pro",
                "available": True,
                "fingpt_supported": True,
            },
            "custom-edsh-http": {
                "id": "custom-edsh-http",
                "name": "外部 DSH HTTP",
                "kind": "external_dsh",
                "adapter_type": "external_dsh",
                "endpoint_url": f"http://127.0.0.1:{port}/stream",
                "transport": "http",
                "default_model": "dsh-http-v1",
                "available": True,
                "fingpt_supported": True,
            },
            "builtin-opencode": {
                "id": "builtin-opencode",
                "name": "OpenCode",
                "kind": "local_cli",
                "adapter_type": "generic_cli",
                "command": str(fake_generic),
                "executable_path": str(fake_generic),
                "input_mode": "stdin",
                "default_model": "qwen-coder",
                "available": True,
                "fingpt_supported": True,
            },
        }
        _, _, orch, _ = _make_test_app(tmp_path, specs)

        # 1) Claude Code
        s_claude = orch.create_session(harness_id="builtin-claude", mode="deep")
        await orch.start_turn(s_claude["id"], prompt="研究 300308.SZ")
        d_claude = await _wait_for_turn_finish(orch, s_claude["id"])
        assert d_claude["status"] == "completed"
        assert len(d_claude["plan"]) == 2
        assert {s["source_kind"] for s in d_claude["sources"]} == {"datahub", "web"}
        assert d_claude["turns"][0]["token_usage"] == {
            "input_tokens": 800,
            "output_tokens": 200,
            "cache_read_tokens": 150,
            "total_tokens": 1000,
        }

        # 2) Antigravity — missing usage MUST stay null (never fabricated!)
        s_agy = orch.create_session(harness_id="builtin-agy", mode="deep")
        await orch.start_turn(s_agy["id"], prompt="黄金配置")
        d_agy = await _wait_for_turn_finish(orch, s_agy["id"])
        assert d_agy["status"] == "completed"
        assert len(d_agy["plan"]) == 1
        assert {s["source_kind"] for s in d_agy["sources"]} == {"datahub", "web"}
        assert d_agy["turns"][0]["token_usage"] == {
            "input_tokens": None,
            "output_tokens": None,
            "cache_read_tokens": None,
            "total_tokens": None,
        }

        # 3) External DSH CLI
        s_edsh = orch.create_session(harness_id="builtin-external-dsh", mode="deep")
        await orch.start_turn(s_edsh["id"], prompt="分析十年国债")
        d_edsh = await _wait_for_turn_finish(orch, s_edsh["id"])
        assert d_edsh["status"] == "completed"
        assert d_edsh["turns"][0]["token_usage"]["total_tokens"] == 620
        assert any(s["source_kind"] == "datahub" for s in d_edsh["sources"])

        # 4) External DSH HTTP/SSE
        s_http = orch.create_session(harness_id="custom-edsh-http", mode="quick")
        await orch.start_turn(s_http["id"], prompt="HTTP SSE 测试")
        d_http = await _wait_for_turn_finish(orch, s_http["id"])
        assert d_http["status"] == "completed"
        assert "HTTP/SSE" in d_http["messages"][1]["text"]
        assert d_http["turns"][0]["token_usage"]["total_tokens"] == 400
        assert any(s["source_kind"] == "web" for s in d_http["sources"])

        # 5) Generic CLI plain-text fallback
        s_gen = orch.create_session(harness_id="builtin-opencode", mode="quick")
        await orch.start_turn(s_gen["id"], prompt="通用测试")
        d_gen = await _wait_for_turn_finish(orch, s_gen["id"])
        assert d_gen["status"] == "completed"
        assert "通用 CLI" in d_gen["messages"][1]["text"]
        assert d_gen["turns"][0]["token_usage"]["input_tokens"] is None

        await orch.close()
    finally:
        server.shutdown()
        server.server_close()


@pytest.mark.asyncio
async def test_same_harness_resume_vs_cross_harness_handoff_and_immutable_history(
    tmp_path: Path,
) -> None:
    """Turn 1 Codex -> Turn 2 Codex native resume -> Turn 3 Claude Code Host handoff -> Turn 4 Claude resume -> Turn 5 Codex handoff."""
    codex_log = tmp_path / "codex_calls.jsonl"
    claude_log = tmp_path / "claude_calls.jsonl"

    fake_codex = _write_exec_script(
        tmp_path / "fake_codex_multi.py",
        f"""
        import json, os, sys
        from pathlib import Path

        prompt = sys.stdin.read()
        with Path({str(codex_log)!r}).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({{"argv": sys.argv[1:], "prompt": prompt}}, ensure_ascii=False) + "\\n")

        def emit(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        emit({{"type": "thread.started", "thread_id": "codex-thread-abc"}})
        if "resume" not in sys.argv[1:]:
            emit({{"type": "item.completed", "item": {{"id": "dh-c1", "type": "mcp_tool_call", "server": "rwb-datahub", "tool": "get_stock_quote", "result": {{
                "dataset_id": "ds-000858", "provider": "wind", "as_of": "2026-12-24", "title": "五粮液行情"
            }}}}}})
            (Path(os.getcwd()) / "artifacts" / "notes.md").write_text("# 五粮液初稿\\n", encoding="utf-8")
        emit({{"type": "item.completed", "item": {{"id": "m1", "type": "agent_message", "text": "Codex 回答完成。"}}}})
        emit({{"type": "turn.completed", "usage": {{"input_tokens": 100, "output_tokens": 50}}}})
        """,
    )

    fake_claude = _write_exec_script(
        tmp_path / "fake_claude_multi.py",
        f"""
        import json, sys
        from pathlib import Path

        prompt = sys.stdin.read()
        with Path({str(claude_log)!r}).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({{"argv": sys.argv[1:], "prompt": prompt}}, ensure_ascii=False) + "\\n")

        def emit(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        emit({{"type": "system", "subtype": "init", "session_id": "claude-sid-xyz"}})
        emit({{"type": "result", "session_id": "claude-sid-xyz", "result": "Claude 接续回答完成。", "usage": {{"input_tokens": 220, "output_tokens": 80}}}})
        """,
    )

    specs = {
        "builtin-codex": {
            "id": "builtin-codex",
            "name": "Codex CLI",
            "kind": "local_cli",
            "adapter_type": "codex",
            "command": str(fake_codex),
            "executable_path": str(fake_codex),
            "default_model": "gpt-5.4",
            "available": True,
            "fingpt_supported": True,
        },
        "builtin-claude": {
            "id": "builtin-claude",
            "name": "Claude Code",
            "kind": "local_cli",
            "adapter_type": "claude_code",
            "command": str(fake_claude),
            "executable_path": str(fake_claude),
            "default_model": "claude-opus-4-6",
            "available": True,
            "fingpt_supported": True,
        },
    }
    _, _, orch, _ = _make_test_app(tmp_path, specs)
    sess = orch.create_session(harness_id="builtin-codex", model="gpt-5.4", mode="deep")
    sid = sess["id"]

    # Turn 1: fresh Codex
    await orch.start_turn(sid, prompt="第一轮：查五粮液估值")
    d1 = await _wait_for_turn_finish(orch, sid)
    assert d1["turns"][0]["resumed_native"] is False
    assert d1["turns"][0]["handoff_applied"] is False

    # Turn 2: same harness (Codex) -> native resume!
    await orch.start_turn(sid, prompt="第二轮：继续看分红率")
    d2 = await _wait_for_turn_finish(orch, sid)
    assert d2["turns"][1]["resumed_native"] is True
    assert d2["turns"][1]["handoff_applied"] is False

    # Instant switch to Claude Code (must be millisecond-fast!)
    t0 = time.monotonic()
    switched = orch.switch_harness(sid, harness_id="builtin-claude", model="claude-opus-4-6")
    elapsed_ms = (time.monotonic() - t0) * 1000
    assert elapsed_ms < 200
    assert switched["harness_id"] == "builtin-claude"
    assert switched["model"] == "claude-opus-4-6"

    # Turn 3: cross-harness switch to Claude Code -> Host authoritative handoff!
    await orch.start_turn(
        sid,
        prompt="第三轮：请基于前述数据补充风险情景",
        include_work_notes=True,
        work_notes="个人关注批价下行与渠道库存周期。",
    )
    d3 = await _wait_for_turn_finish(orch, sid)
    assert d3["turns"][2]["resumed_native"] is False
    assert d3["turns"][2]["handoff_applied"] is True
    assert d3["turns"][2]["harness_id"] == "builtin-claude"
    assert d3["turns"][2]["model"] == "claude-opus-4-6"

    # Earlier turns' metadata must remain permanently immutable!
    assert d3["turns"][0]["harness_id"] == "builtin-codex"
    assert d3["turns"][0]["model"] == "gpt-5.4"
    assert d3["turns"][1]["harness_id"] == "builtin-codex"

    # Turn 4: continue on Claude Code -> native --resume!
    await orch.start_turn(sid, prompt="第四轮：给个观察指标清单")
    d4 = await _wait_for_turn_finish(orch, sid)
    assert d4["turns"][3]["resumed_native"] is True
    assert d4["turns"][3]["handoff_applied"] is False

    # Turn 5: switch back to Codex -> MUST use Host handoff (not stale Codex thread!)
    orch.switch_harness(sid, harness_id="builtin-codex", model="gpt-5.4")
    await orch.start_turn(sid, prompt="第五轮：汇总前面全部轮次")
    d5 = await _wait_for_turn_finish(orch, sid)
    assert d5["turns"][4]["resumed_native"] is False
    assert d5["turns"][4]["handoff_applied"] is True

    # Inspect exact CLI invocations
    codex_calls = [json.loads(line) for line in codex_log.read_text(encoding="utf-8").splitlines()]
    assert len(codex_calls) == 3
    assert "resume" not in codex_calls[0]["argv"]
    assert "resume" in codex_calls[1]["argv"] and "codex-thread-abc" in codex_calls[1]["argv"]
    assert "resume" not in codex_calls[2]["argv"]
    assert "RWB Host 跨 Harness 上下文交接包" in codex_calls[2]["prompt"]

    claude_calls = [
        json.loads(line) for line in claude_log.read_text(encoding="utf-8").splitlines()
    ]
    assert len(claude_calls) == 2
    assert "--resume" not in claude_calls[0]["argv"]
    handoff_text = claude_calls[0]["prompt"]
    assert "RWB Host 跨 Harness 上下文交接包" in handoff_text
    assert "ds-000858" in handoff_text
    assert "artifacts/notes.md" in handoff_text
    assert "个人关注批价下行与渠道库存周期" in handoff_text
    assert "--resume" in claude_calls[1]["argv"] and "claude-sid-xyz" in claude_calls[1]["argv"]

    await orch.close()


@pytest.mark.asyncio
async def test_builtin_vs_external_409_isolation_and_concurrent_switch(tmp_path: Path) -> None:
    """Built-in and external sessions NEVER cross-switch (409 harness_family_mismatch); switching another session never blocks."""
    slow_cli = _write_exec_script(
        tmp_path / "slow_cli.py",
        """
        import json, sys, time
        _ = sys.stdin.read()
        print(json.dumps({"type": "item.completed", "item": {"id": "m", "type": "agent_message", "text": "running"}}), flush=True)
        time.sleep(5)
        """,
    )
    specs = {
        "builtin-codex": {
            "id": "builtin-codex",
            "name": "Codex CLI",
            "kind": "local_cli",
            "adapter_type": "codex",
            "command": str(slow_cli),
            "executable_path": str(slow_cli),
            "default_model": "gpt-5.4",
            "available": True,
            "fingpt_supported": True,
        },
        "builtin-claude": {
            "id": "builtin-claude",
            "name": "Claude Code",
            "kind": "local_cli",
            "adapter_type": "claude_code",
            "command": str(slow_cli),
            "executable_path": str(slow_cli),
            "default_model": "claude-sonnet-4-6",
            "available": True,
            "fingpt_supported": True,
        },
    }
    app, store, orch, _ = _make_test_app(tmp_path, specs)

    # Seed two real built-in sessions in Store (AlphaDesk + built-in DSH)
    ad_row = store.create("fingpt", "内置 AlphaDesk 会话")
    ad_row["execution_engine"] = "alphadesk"
    dsh_row = store.create("fingpt", "内置 DSH 会话")
    dsh_row["execution_engine"] = "dsh"
    store.save()

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # Built-in -> External MUST 409 harness_family_mismatch
        r_ad = await client.put(
            f"/api/research/fingpt-harness/sessions/{ad_row['id']}/harness",
            json={"harness_id": "builtin-codex"},
        )
        assert r_ad.status_code == 409
        assert r_ad.json()["error"]["code"] == "harness_family_mismatch"

        r_dsh = await client.put(
            f"/api/research/fingpt-harness/sessions/{dsh_row['id']}/harness",
            json={"harness_id": "builtin-claude"},
        )
        assert r_dsh.status_code == 409
        assert r_dsh.json()["error"]["code"] == "harness_family_mismatch"

        # Creating external session with built-in engine ID MUST 409
        r_create_bad = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={"harness_id": "alphadesk", "mode": "quick"},
        )
        assert r_create_bad.status_code == 409
        assert r_create_bad.json()["error"]["code"] == "harness_family_mismatch"

        # Excluded tools (WorkBuddy / T3 Code) MUST be rejected
        for excluded in ("builtin-workbuddy", "t3-code"):
            r_excl = await client.post(
                "/api/research/fingpt-harness/sessions",
                json={"harness_id": excluded, "mode": "quick"},
            )
            assert r_excl.status_code == 422
            assert r_excl.json()["error"]["code"] == "harness_not_supported"

        # External -> Built-in MUST 409 harness_family_mismatch
        s1 = (
            await client.post(
                "/api/research/fingpt-harness/sessions",
                json={"harness_id": "builtin-codex", "mode": "quick"},
            )
        ).json()
        s2 = (
            await client.post(
                "/api/research/fingpt-harness/sessions",
                json={"harness_id": "builtin-codex", "mode": "quick"},
            )
        ).json()

        r_ext_to_builtin = await client.put(
            f"/api/research/fingpt-harness/sessions/{s1['id']}/harness",
            json={"harness_id": "dsh"},
        )
        assert r_ext_to_builtin.status_code == 409
        assert r_ext_to_builtin.json()["error"]["code"] == "harness_family_mismatch"

        # While s1 is actively running, switching s2 MUST succeed instantly (NO model_change_busy!)
        await client.post(
            f"/api/research/fingpt-harness/sessions/{s1['id']}/turns",
            json={"prompt": "长任务运行中"},
        )
        r_switch_s2 = await client.put(
            f"/api/research/fingpt-harness/sessions/{s2['id']}/harness",
            json={"harness_id": "builtin-claude", "model": "claude-sonnet-4-6", "mode": "agent"},
        )
        assert r_switch_s2.status_code == 200
        assert r_switch_s2.json()["harness_id"] == "builtin-claude"
        assert r_switch_s2.json()["mode"] == "agent"

        await client.post(f"/api/research/fingpt-harness/sessions/{s1['id']}/stop")

    await orch.close()


@pytest.mark.asyncio
async def test_process_group_stop_kills_grandchild_and_preserves_partial_artifacts(
    tmp_path: Path,
) -> None:
    """Stop/cancel escalates SIGTERM -> SIGKILL to entire PGID (zero orphans) and preserves partial artifacts."""
    pids_file = tmp_path / "pids.json"
    stubborn_cli = _write_exec_script(
        tmp_path / "stubborn_cli.py",
        f"""
        import json, os, signal, subprocess, sys, time
        from pathlib import Path

        # Ignore SIGTERM to verify SIGTERM -> SIGKILL escalation kills entire process group!
        signal.signal(signal.SIGTERM, signal.SIG_IGN)
        _ = sys.stdin.read()

        child = subprocess.Popen([sys.executable, "-c", "import signal, time; signal.signal(signal.SIGTERM, signal.SIG_IGN); time.sleep(60)"])
        Path({str(pids_file)!r}).write_text(json.dumps({{"parent": os.getpid(), "child": child.pid}}), encoding="utf-8")

        def emit(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        emit({{"type": "item.completed", "item": {{"id": "p1", "type": "todo_list", "items": [
            {{"id": "1", "content": "已取数步骤", "status": "completed"}},
            {{"id": "2", "content": "进行中步骤", "status": "in_progress"}}
        ]}}}})
        emit({{"type": "item.completed", "item": {{"id": "dh1", "type": "mcp_tool_call", "server": "rwb-datahub", "tool": "get_stock_quote", "result": {{
            "dataset_id": "ds-partial", "provider": "wind", "as_of": "2026-12-24", "title": "中断前已获快照"
        }}}}}})
        (Path(os.getcwd()) / "artifacts" / "partial_draft.md").write_text("# 部分草稿保留\\n", encoding="utf-8")
        emit({{"type": "item.updated", "item": {{"id": "a1", "type": "agent_message", "text": "部分已生成内容..."}}}})
        time.sleep(60)
        """,
    )

    specs = {
        "builtin-codex": {
            "id": "builtin-codex",
            "name": "Codex CLI",
            "kind": "local_cli",
            "adapter_type": "codex",
            "command": str(stubborn_cli),
            "executable_path": str(stubborn_cli),
            "default_model": "gpt-5.4",
            "available": True,
            "fingpt_supported": True,
        }
    }
    _app, _, orch, _ = _make_test_app(tmp_path, specs, stop_grace_seconds=0.3)
    sess = orch.create_session(harness_id="builtin-codex", mode="agent")
    sid = sess["id"]

    await orch.start_turn(sid, prompt="执行可中断任务")

    # Wait until grandchild spawned and partial artifact emitted
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if pids_file.exists() and orch.detail(sid)["sources"]:
            break
        await asyncio.sleep(0.05)
    assert pids_file.exists()
    pids = json.loads(pids_file.read_text(encoding="utf-8"))

    stop_res = await orch.stop_turn(sid)
    assert stop_res["stopped"] is True
    assert stop_res["status"] == "cancelled"

    # Wait briefly for kernel reap and verify ZERO orphan processes!
    await asyncio.sleep(0.15)
    for key in ("parent", "child"):
        pid = pids[key]
        with pytest.raises(ProcessLookupError):
            os.kill(pid, 0)

    # Verify partial artifacts are preserved for retry
    detail = orch.detail(sid)
    assert detail["status"] == "cancelled"
    assert len(detail["plan"]) == 2
    assert detail["plan"][0]["status"] == "completed"
    assert detail["plan"][1]["status"] == "failed"
    assert len(detail["sources"]) == 1
    assert detail["sources"][0]["dataset_id"] == "ds-partial"
    assert any(f["path"] == "artifacts/partial_draft.md" for f in detail["workspace_files"])
    assert "部分已生成内容" in detail["messages"][1]["text"]

    await orch.close()


@pytest.mark.asyncio
async def test_workspace_path_traversal_symlink_and_mode_permissions(tmp_path: Path) -> None:
    """Reject path traversal, absolute paths, and symlinks outside workspace; enforce mode policies."""
    app, store, orch, _ = _make_test_app(
        tmp_path,
        {
            "builtin-codex": {
                "id": "builtin-codex",
                "name": "Codex CLI",
                "kind": "local_cli",
                "adapter_type": "codex",
                "command": "codex",
                "available": True,
                "fingpt_supported": True,
            }
        },
    )
    sess = orch.create_session(harness_id="builtin-codex", mode="deep")
    sid = sess["id"]
    ws = SessionWorkspace(sid, store.directory(sid))

    outside = tmp_path / "secret.txt"
    outside.write_text("TOP_SECRET", encoding="utf-8")
    (ws.root / "artifacts" / "ok.md").write_text("# Safe", encoding="utf-8")
    symlink_path = ws.root / "artifacts" / "escape.txt"
    symlink_path.symlink_to(outside)

    # Direct SessionWorkspace rejections
    for bad in (
        "../secret.txt",
        "../../etc/passwd",
        "/etc/passwd",
        "artifacts/../../secret.txt",
        "artifacts\\..\\secret.txt",
        "~/secret.txt",
        "artifacts/escape.txt",
        ".rwb-hidden",
        "",
    ):
        with pytest.raises(HarnessRuntimeError) as exc_info:
            ws.resolve_safe_path(bad)
        assert exc_info.value.code == "workspace_path_denied"
        assert exc_info.value.status == 403

    # HTTP endpoint traversal & symlink rejection
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        r_sym = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/artifacts/escape.txt"
        )
        assert r_sym.status_code == 403
        assert r_sym.json()["error"]["code"] == "workspace_path_denied"

        r_trav = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/artifacts/..%2F..%2Fsecret.txt"
        )
        assert r_trav.status_code in {403, 404}
        if r_trav.status_code == 403:
            assert r_trav.json()["error"]["code"] == "workspace_path_denied"

        r_ok = await client.get(
            f"/api/research/fingpt-harness/sessions/{sid}/files/artifacts/ok.md"
        )
        assert r_ok.status_code == 200
        assert "# Safe" in r_ok.text

    # Mode-tiered permissions & instructions check
    q_pol = mode_permission_policy("quick")
    d_pol = mode_permission_policy("deep")
    a_pol = mode_permission_policy("agent")
    assert q_pol.allow_write_artifacts is False and q_pol.codex_sandbox == "read-only"
    assert d_pol.allow_write_artifacts is True and d_pol.codex_sandbox == "workspace-write"
    assert a_pol.allow_python_exec is True and a_pol.agy_mode == "auto"

    instr = build_mode_instructions("agent", workspace_dir=ws.root, as_of="2026-12-24")
    assert "rwb-datahub" in instr
    assert "联网搜索" in instr
    assert "2026-12-24" in instr

    await orch.close()


@pytest.mark.asyncio
async def test_non_primary_tenant_403_fail_closed_and_sse_stream(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Non-primary multiuser tenant is strictly 403 fail-closed across ALL routes; primary tenant can stream SSE."""
    fake_codex = _write_exec_script(
        tmp_path / "fake_codex_sse.py",
        """
        import json, sys
        _ = sys.stdin.read()
        print(json.dumps({"type": "item.completed", "item": {"id": "m1", "type": "agent_message", "text": "SSE 流式回答"}}), flush=True)
        print(json.dumps({"type": "turn.completed", "usage": {"input_tokens": 50, "output_tokens": 25}}), flush=True)
        """,
    )
    specs = {
        "builtin-codex": {
            "id": "builtin-codex",
            "name": "Codex CLI",
            "kind": "local_cli",
            "adapter_type": "codex",
            "command": str(fake_codex),
            "executable_path": str(fake_codex),
            "default_model": "gpt-5.4",
            "available": True,
            "fingpt_supported": True,
        }
    }
    app, _, orch, _ = _make_test_app(tmp_path, specs)

    # Create one session as primary/local user first
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    sess = orch.create_session(harness_id="builtin-codex", mode="quick")
    sid = sess["id"]

    # Record a Host-side DataHub MCP call directly via interceptor hook
    recorded = orch.record_mcp_datahub_call(
        sid,
        turn_id="turn-host-1",
        tool_name="get_stock_quote",
        arguments={"asset": "000001.SZ"},
        result={
            "dataset_id": "ds-host-001",
            "provider": "wind",
            "as_of": "2026-12-24",
            "title": "平安银行行情",
        },
        duration_ms=42,
    )
    assert len(recorded) == 1
    assert recorded[0]["id"] == "S1"
    assert recorded[0]["source_kind"] == "datahub"

    # Switch to non-primary multiuser tenant -> EVERY route MUST return 403 external_harness_forbidden!
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        checks = [
            await client.get("/api/research/fingpt-harness/sessions"),
            await client.post(
                "/api/research/fingpt-harness/sessions",
                json={"harness_id": "builtin-codex", "mode": "quick"},
            ),
            await client.get(f"/api/research/fingpt-harness/sessions/{sid}"),
            await client.put(
                f"/api/research/fingpt-harness/sessions/{sid}/harness",
                json={"harness_id": "builtin-codex"},
            ),
            await client.post(
                f"/api/research/fingpt-harness/sessions/{sid}/turns",
                json={"prompt": "越权测试"},
            ),
            await client.post(f"/api/research/fingpt-harness/sessions/{sid}/stop"),
            await client.get(f"/api/research/fingpt-harness/sessions/{sid}/events"),
            await client.get(f"/api/research/fingpt-harness/sessions/{sid}/files"),
        ]
        for resp in checks:
            assert resp.status_code == 403
            assert resp.json()["error"]["code"] == "external_harness_forbidden"

        # Primary tenant (`RWB_TENANT_MODE=1`, `RWB_TENANT_PRIMARY=1`) IS allowed!
        monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
        r_list = await client.get("/api/research/fingpt-harness/sessions")
        assert r_list.status_code == 200
        assert len(r_list.json()["items"]) == 1

        # Verify SSE subscribe_events emits initial snapshot + live turn events
        received_events: list[str] = []

        async def _consume() -> None:
            async for ev_name, _ in orch.subscribe_events(sid, heartbeat_seconds=2.0):
                received_events.append(ev_name)
                if ev_name == "turn_end":
                    break

        consumer = asyncio.create_task(_consume())
        await asyncio.sleep(0.05)
        await orch.start_turn(sid, prompt="测试 SSE 推送")
        await asyncio.wait_for(consumer, timeout=5.0)
        assert "snapshot" in received_events
        assert "delta" in received_events
        assert "turn_meta" in received_events
        assert "turn_end" in received_events

    await orch.close()


def test_adapter_factory_and_class_contract() -> None:
    """Verify all 4 first-class adapters + generic CLI fallback wire cleanly."""
    assert isinstance(CodexAdapter(), CodexAdapter)
    assert isinstance(ClaudeCodeAdapter(), ClaudeCodeAdapter)
    assert isinstance(AntigravityAdapter(), AntigravityAdapter)
    assert isinstance(ExternalDSHAdapter(), ExternalDSHAdapter)
    assert isinstance(GenericCLIAdapter(), GenericCLIAdapter)


@pytest.mark.asyncio
async def test_external_harness_sessions_isolated_from_legacy_dsh_rpcs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Verify detail/list/rename/delete/permanent-delete and require_model_profiles_idle skip DSH RPCs for external harness sessions."""
    import keyring

    from app.research_web import credential_backend
    from app.research_web import service as service_mod
    from app.research_web.main import create_app
    from app.research_web.service import ResearchService

    # Isolate OS keyring so headless Linux CI runners without a system keyring never fail on MCP key setup.
    mem_secrets: dict[tuple[str, str], str] = {}

    class _MemoryCredentials:
        def get_password(self, svc: str, account: str) -> str | None:
            return mem_secrets.get((svc, account))

        def set_password(self, svc: str, account: str, password: str) -> None:
            mem_secrets[(svc, account)] = password

        def delete_password(self, svc: str, account: str) -> None:
            mem_secrets.pop((svc, account), None)

    monkeypatch.setattr(service_mod, "default_credential_backend", _MemoryCredentials)
    monkeypatch.setattr(credential_backend, "default_credential_backend", _MemoryCredentials)
    monkeypatch.setattr(keyring, "get_password", lambda s, a: mem_secrets.get((s, a)))
    monkeypatch.setattr(keyring, "set_password", lambda s, a, v: mem_secrets.__setitem__((s, a), v))
    monkeypatch.setattr(keyring, "delete_password", lambda s, a: mem_secrets.pop((s, a), None))

    rpc_calls: list[tuple[str, dict[str, Any]]] = []

    class _FakeDSHClient:
        supports_embedded_execution = True

        async def history(self, session_id: str) -> list[dict[str, Any]]:
            raise AssertionError(
                f"DSH history() must not be invoked for external_harness session: {session_id}"
            )

        async def rpc(self, method: str, params: dict[str, Any]) -> dict[str, Any]:
            rpc_calls.append((method, dict(params)))
            if method == "session.list":
                return {"items": []}
            if method in {"session.rename", "subagent.list", "session.delete", "session.search"}:
                raise AssertionError(
                    f"DSH RPC {method} must not be invoked for external_harness sessions: {params}"
                )
            return {}

        async def close(self) -> None:
            return None

    store = Store(tmp_path / "data-iso")
    service = ResearchService(_FakeDSHClient(), store, owned=True)
    service.connected = {"mux", "host"}
    app = create_app(service)
    app.state.research = service

    try:
        created = service.fingpt_harness.create_session(
            harness_id="builtin-codex",
            model="gpt-5.4",
            mode="quick",
            title="原始外置会话",
        )
        sid = created["id"]

        # 1. Active list_sessions excludes external_harness sessions and avoids DSH subagent.list
        active = await service.list_sessions("active")
        assert all(item["id"] != sid for item in active)
        assert not any(m == "subagent.list" for m, _ in rpc_calls)

        # 2. require_model_profiles_idle skips external_harness sessions (even if status is running)
        store.data["sessions"][sid]["status"] = "running"
        await service.require_model_profiles_idle()
        store.data["sessions"][sid]["status"] = "idle"

        # 3. GET /api/research/sessions/{sid} (deep-link reload without &harness=1) delegates to fingpt_harness.detail & enforces primary-only guard
        transport = httpx.ASGITransport(app=app)
        async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
            r_detail = await client.get(f"/api/research/sessions/{sid}")
            assert r_detail.status_code == 200
            detail_body = r_detail.json()
            assert detail_body["id"] == sid
            assert detail_body["session_family"] == "external_harness"
            assert detail_body["harness_id"] == "builtin-codex"

            # Non-primary multiuser tenant is denied with 403 external_harness_forbidden
            monkeypatch.setenv("RWB_TENANT_MODE", "1")
            monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
            r_denied = await client.get(f"/api/research/sessions/{sid}")
            assert r_denied.status_code == 403
            monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
            monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)

            # 4. PATCH rename + DELETE soft-delete + DELETE permanent via HTTP routes skip DSH RPCs
            r_rename = await client.patch(
                f"/api/research/sessions/{sid}",
                json={"title": "重命名后的外置会话"},
            )
            assert r_rename.status_code == 200
            renamed = r_rename.json()
            assert renamed["title"] == "重命名后的外置会话"
            assert renamed["session_family"] == "external_harness"
            assert renamed["execution_engine"] == "external_harness"

            # Simulate an active external turn -> soft-delete returns 409 session_busy
            service.fingpt_harness._active_turns[sid] = object()  # type: ignore[assignment]
            r_busy = await client.delete(f"/api/research/sessions/{sid}")
            assert r_busy.status_code == 409
            assert r_busy.json()["error"]["code"] == "session_busy"
            service.fingpt_harness._active_turns.pop(sid, None)

            # Idle soft-delete succeeds without DSH RPCs
            r_del = await client.delete(f"/api/research/sessions/{sid}")
            assert r_del.status_code == 200
            assert r_del.json()["session_family"] == "external_harness"
            assert r_del.json()["execution_engine"] == "external_harness"

            # Deleted view preserves external_harness metadata cleanly
            deleted = await service.list_sessions("deleted")
            matched = [item for item in deleted if item["id"] == sid]
            assert len(matched) == 1
            assert matched[0]["session_family"] == "external_harness"
            assert matched[0]["execution_engine"] == "external_harness"

            # Permanent delete completes cleanly without DSH session.delete RPC
            r_perm = await client.delete(f"/api/research/sessions/{sid}/permanent")
            assert r_perm.status_code == 200
            assert sid not in store.data["sessions"]
    finally:
        await service.close()


@pytest.mark.asyncio
async def test_external_dsh_real_headless_flags_patch_and_session_resume(tmp_path: Path) -> None:
    """Verify ExternalDSHAdapter builds real `dsh 0.3.0-rc.4` headless args (`--profile headless`, `--patch`, `--json`, `--permission-mode`, `--approval-policy never`, `--session-id`, trailing `-`) and cleans up temp patch files."""
    capture_log = tmp_path / "dsh_headless_calls.jsonl"
    fake_dsh = _write_exec_script(
        tmp_path / "dsh",
        f"""
        import json, sys
        from pathlib import Path

        prompt = sys.stdin.read()
        argv = sys.argv[1:]
        patch_content = None
        if "--patch" in argv:
            idx = argv.index("--patch")
            if idx + 1 < len(argv):
                patch_content = Path(argv[idx + 1]).read_text(encoding="utf-8")
        with Path({str(capture_log)!r}).open("a", encoding="utf-8") as fh:
            fh.write(json.dumps({{"argv": argv, "patch": patch_content, "prompt": prompt}}, ensure_ascii=False) + "\\n")

        def emit(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        # Emit nested DSH record envelope with camelCase sessionId
        emit({{"sessionId": "dsh-sess-030", "event": {{"seq": 1, "type": "todo/write", "data": {{"todos": [{{"content": "核对央行利率", "status": "completed"}}]}} }}}})
        emit({{"event": {{"seq": 2, "type": "assistant/message", "data": {{
            "message": {{"content": [
                {{"type": "reasoning", "text": "使用 DSH headless 模式分析利率。"}},
                {{"type": "text", "text": "DeepSeek Harness (dsh) 结论完成。"}}
            ]}},
            "usage": {{"inputTokens": 410, "outputTokens": 90, "totalTokens": 500}}
        }}}}}})
        """,
    )

    specs = {
        "builtin-external-dsh": {
            "id": "builtin-external-dsh",
            "name": "DeepSeek Harness (dsh)",
            "kind": "external_dsh",
            "adapter_type": "external_dsh",
            "command": str(fake_dsh),
            "executable_path": str(fake_dsh),
            "args": ["--profile", "headless", "--json", "-"],
            "input_mode": "stdin",
            "transport": "cli",
            "default_model": "deepseek-v4-pro",
            "model_flag": "",
            "available": True,
            "fingpt_supported": True,
        }
    }
    _, store, orch, _ = _make_test_app(tmp_path, specs)

    # Turn 1 (quick mode -> read-only preset, --patch model override, no --model flag, trailing `-`)
    sess = orch.create_session(
        harness_id="builtin-external-dsh", model="deepseek-v4-pro", mode="quick"
    )
    sid = sess["id"]
    await orch.start_turn(sid, prompt="快速看下利率")
    d1 = await _wait_for_turn_finish(orch, sid)
    assert d1["status"] == "completed"
    assert d1["turns"][0]["token_usage"]["total_tokens"] == 500
    assert "DeepSeek Harness (dsh)" in d1["messages"][1]["text"]

    # Turn 2 (deep mode -> workspace-write preset + `--session-id dsh-sess-030` native resume!)
    await orch.start_turn(sid, prompt="继续深入拆解", mode="deep")
    d2 = await _wait_for_turn_finish(orch, sid)
    assert d2["status"] == "completed"
    assert d2["turns"][1]["resumed_native"] is True
    assert d2["turns"][1]["handoff_applied"] is False

    calls = [json.loads(line) for line in capture_log.read_text(encoding="utf-8").splitlines()]
    assert len(calls) == 2

    # Turn 1 argv checks
    argv1 = calls[0]["argv"]
    assert argv1[:2] == ["--profile", "headless"]
    assert argv1[2] == "--patch"
    assert "--json" in argv1
    assert (
        "--permission-mode" in argv1 and argv1[argv1.index("--permission-mode") + 1] == "read-only"
    )
    assert "--approval-policy" in argv1 and argv1[argv1.index("--approval-policy") + 1] == "never"
    assert "--model" not in argv1
    assert "--session-id" not in argv1
    assert argv1[-1] == "-"
    assert calls[0]["patch"] is not None and "deepseek-v4-pro" in calls[0]["patch"]

    # Turn 2 argv checks (resume uses --session-id before trailing `-`)
    argv2 = calls[1]["argv"]
    assert (
        "--permission-mode" in argv2
        and argv2[argv2.index("--permission-mode") + 1] == "workspace-write"
    )
    assert "--session-id" in argv2 and argv2[argv2.index("--session-id") + 1] == "dsh-sess-030"
    assert argv2[-1] == "-"

    # Temp --patch files MUST be cleaned up after turn completion
    control_dir = store.directory(sid) / ".control"
    assert list(control_dir.glob("dsh-patch-*.yml")) == []

    await orch.close()


@pytest.mark.asyncio
async def test_reasoning_effort_persistence_switch_turn_meta_and_cli_argv(tmp_path: Path) -> None:
    """Verify reasoning_effort persists across session create/switch/turns, records in turn_meta, and maps to CLI flags/variants for Codex, Claude Code, and Antigravity."""
    codex_log = tmp_path / "codex_effort.jsonl"
    claude_log = tmp_path / "claude_effort.jsonl"
    agy_log = tmp_path / "agy_effort.jsonl"

    fake_codex = _write_exec_script(
        tmp_path / "fake_codex_effort.py",
        f"""
        import json, sys
        from pathlib import Path
        _ = sys.stdin.read()
        Path({str(codex_log)!r}).write_text(json.dumps({{"argv": sys.argv[1:]}}), encoding="utf-8")
        print(json.dumps({{"type": "item.completed", "item": {{"id": "m", "type": "agent_message", "text": "codex high ok"}}}}), flush=True)
        """,
    )
    fake_claude = _write_exec_script(
        tmp_path / "fake_claude_effort.py",
        f"""
        import json, sys
        from pathlib import Path
        _ = sys.stdin.read()
        Path({str(claude_log)!r}).write_text(json.dumps({{"argv": sys.argv[1:]}}), encoding="utf-8")
        print(json.dumps({{"type": "result", "session_id": "c-eff-1", "result": "claude max ok"}}), flush=True)
        """,
    )
    fake_agy = _write_exec_script(
        tmp_path / "fake_agy_effort.py",
        f"""
        import json, sys
        from pathlib import Path
        _ = sys.stdin.read()
        Path({str(agy_log)!r}).write_text(json.dumps({{"argv": sys.argv[1:]}}), encoding="utf-8")
        print(json.dumps({{"type": "result", "text": "agy neon high ok"}}), flush=True)
        """,
    )

    specs = {
        "builtin-codex": {
            "id": "builtin-codex",
            "name": "Codex CLI",
            "kind": "local_cli",
            "adapter_type": "codex",
            "command": str(fake_codex),
            "executable_path": str(fake_codex),
            "default_model": "gpt-6.3-astra",
            "available": True,
            "fingpt_supported": True,
        },
        "builtin-claude": {
            "id": "builtin-claude",
            "name": "Claude Code",
            "kind": "local_cli",
            "adapter_type": "claude_code",
            "command": str(fake_claude),
            "executable_path": str(fake_claude),
            "default_model": "claude-opus-5",
            "available": True,
            "fingpt_supported": True,
        },
        "builtin-agy": {
            "id": "builtin-agy",
            "name": "Antigravity (agy)",
            "kind": "local_cli",
            "adapter_type": "antigravity",
            "command": str(fake_agy),
            "executable_path": str(fake_agy),
            "default_model": "gemini-4-neon",
            "model_entries": [
                {
                    "id": "gemini-4-neon",
                    "label": "Gemini Neon",
                    "reasoning_levels": [
                        {"id": "low", "label": "Low", "model_id": "gemini-4-neon-low"},
                        {"id": "high", "label": "High", "model_id": "gemini-4-neon-high"},
                    ],
                }
            ],
            "available": True,
            "fingpt_supported": True,
        },
    }
    app, _, orch, _ = _make_test_app(tmp_path, specs)

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        # 1) Create session with reasoning_effort="high" on Codex
        r_create = await client.post(
            "/api/research/fingpt-harness/sessions",
            json={
                "harness_id": "builtin-codex",
                "model": "gpt-6.3-astra",
                "reasoning_effort": "high",
                "mode": "deep",
            },
        )
        assert r_create.status_code == 201
        created = r_create.json()
        sid = created["id"]
        assert created["reasoning_effort"] == "high"

        r_t1 = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "Codex 深度思考测试"},
        )
        assert r_t1.status_code == 202
        d1 = await _wait_for_turn_finish(orch, sid)
        assert d1["reasoning_effort"] == "high"
        assert d1["turns"][0]["reasoning_effort"] == "high"
        codex_argv = json.loads(codex_log.read_text(encoding="utf-8"))["argv"]
        assert "-c" in codex_argv
        assert 'model_reasoning_effort="high"' in codex_argv

        # 2) Switch session to Claude Code with reasoning_effort="max"
        r_sw = await client.put(
            f"/api/research/fingpt-harness/sessions/{sid}/harness",
            json={
                "harness_id": "builtin-claude",
                "model": "claude-opus-5",
                "reasoning_effort": "max",
            },
        )
        assert r_sw.status_code == 200
        assert r_sw.json()["reasoning_effort"] == "max"

        r_t2 = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={"prompt": "Claude max effort 测试"},
        )
        assert r_t2.status_code == 202
        d2 = await _wait_for_turn_finish(orch, sid)
        assert d2["turns"][1]["reasoning_effort"] == "max"
        claude_argv = json.loads(claude_log.read_text(encoding="utf-8"))["argv"]
        assert "--effort" in claude_argv and claude_argv[claude_argv.index("--effort") + 1] == "max"

        # 3) Turn with Antigravity base model + reasoning_effort="high" -> resolves variant model_id `gemini-4-neon-high`
        r_t3 = await client.post(
            f"/api/research/fingpt-harness/sessions/{sid}/turns",
            json={
                "prompt": "Antigravity Neon High 测试",
                "harness_id": "builtin-agy",
                "model": "gemini-4-neon",
                "reasoning_effort": "high",
            },
        )
        assert r_t3.status_code == 202
        d3 = await _wait_for_turn_finish(orch, sid)
        assert d3["reasoning_effort"] == "high"
        assert d3["model"] == "gemini-4-neon-high"
        assert d3["turns"][2]["model"] == "gemini-4-neon-high"
        assert d3["turns"][2]["reasoning_effort"] == "high"
        agy_argv = json.loads(agy_log.read_text(encoding="utf-8"))["argv"]
        assert (
            "--model" in agy_argv
            and agy_argv[agy_argv.index("--model") + 1] == "gemini-4-neon-high"
        )
        assert "--effort" not in agy_argv

    await orch.close()


@pytest.mark.asyncio
async def test_acp_adapter_lifecycle_5_artifacts_persistent_pool_and_bidirectional_security(
    tmp_path: Path,
) -> None:
    """Full ACP JSON-RPC 2.0 lifecycle, 5 artifacts, persistent PID reuse across turns, and bidirectional fs/permission security."""
    audit_log = tmp_path / "acp_audit.jsonl"
    outside_secret = tmp_path / "secret.txt"
    outside_secret.write_text("TOP_SECRET_OUTSIDE", encoding="utf-8")

    fake_acp = _write_exec_script(
        tmp_path / "fake_acp_server.py",
        f"""
        import json, os, sys
        from pathlib import Path

        audit = Path({str(audit_log)!r})
        pid = os.getpid()
        next_srv_id = 1000
        turn_count = 0

        def log_event(entry):
            with audit.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps({{"pid": pid, **entry}}, ensure_ascii=False) + "\\n")

        def send(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        def call_client(method, params):
            global next_srv_id
            rid = f"srv-{{next_srv_id}}"
            next_srv_id += 1
            send({{"jsonrpc": "2.0", "id": rid, "method": method, "params": params}})
            while True:
                line = sys.stdin.readline()
                if not line:
                    return {{}}
                msg = json.loads(line)
                if msg.get("id") == rid:
                    return msg

        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            msg = json.loads(raw)
            method = msg.get("method")
            req_id = msg.get("id")
            params = msg.get("params") or {{}}

            if method == "initialize":
                log_event({{"method": "initialize", "params": params}})
                send({{
                    "jsonrpc": "2.0",
                    "id": req_id,
                    "result": {{"protocolVersion": 1, "agentInfo": {{"name": "FakeACP", "version": "1.0"}}}},
                }})
            elif method == "session/new":
                log_event({{"method": "session/new", "params": params}})
                send({{"jsonrpc": "2.0", "id": req_id, "result": {{"sessionId": "acp-sid-42"}}}})
            elif method == "session/set_model":
                log_event({{"method": "session/set_model", "params": params}})
                send({{"jsonrpc": "2.0", "id": req_id, "result": {{}}}})
            elif method == "session/set_config_option":
                log_event({{"method": "session/set_config_option", "params": params}})
                send({{"jsonrpc": "2.0", "id": req_id, "error": {{"code": -32601, "message": "Method not found"}}}})
            elif method == "session/prompt":
                turn_count += 1
                log_event({{"method": "session/prompt", "turn": turn_count, "params": params}})
                sid = params.get("sessionId")

                if turn_count == 1:
                    w_ok = call_client("fs/write_text_file", {{"path": "artifacts/acp_out.md", "content": "# ACP Report" + chr(10) + "Line 2" + chr(10)}})
                    r_ok = call_client("fs/read_text_file", {{"path": "artifacts/acp_out.md"}})
                    r_bad = call_client("fs/read_text_file", {{"path": "../../secret.txt"}})
                    w_bad = call_client("fs/write_text_file", {{"path": "../escape.txt", "content": "evil"}})
                    p_allow = call_client("session/request_permission", {{
                        "toolCall": {{"kind": "read", "title": "Read artifact", "locations": [{{"path": "artifacts/acp_out.md"}}]}},
                        "options": [{{"optionId": "allow_once", "kind": "allow_once"}}, {{"optionId": "reject_once", "kind": "reject_once"}}],
                    }})
                    p_deny_path = call_client("session/request_permission", {{
                        "toolCall": {{"kind": "read", "title": "Read host", "locations": [{{"path": "/etc/passwd"}}]}},
                        "options": [{{"optionId": "allow_once", "kind": "allow_once"}}, {{"optionId": "reject_once", "kind": "reject_once"}}],
                    }})
                    p_deny_cmd = call_client("session/request_permission", {{
                        "toolCall": {{"kind": "execute", "title": "Dangerous", "rawInput": {{"command": "rm -rf /"}}}},
                        "options": [{{"optionId": "allow_once", "kind": "allow_once"}}, {{"optionId": "reject_once", "kind": "reject_once"}}],
                    }})
                    log_event({{
                        "method": "bidirectional_results",
                        "w_ok": w_ok,
                        "r_ok": r_ok,
                        "r_bad": r_bad,
                        "w_bad": w_bad,
                        "p_allow": p_allow,
                        "p_deny_path": p_deny_path,
                        "p_deny_cmd": p_deny_cmd,
                    }})

                    send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                        "sessionUpdate": "plan",
                        "entries": [
                            {{"content": "通过 MCP 获取行情", "status": "completed"}},
                            {{"content": "综合分析并输出研报", "status": "in_progress"}},
                        ],
                    }}}}}})
                    send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                        "sessionUpdate": "agent_thought_chunk",
                        "content": {{"type": "text", "text": "正在交叉核验 DataHub 与公开网页信息。"}},
                    }}}}}})
                    send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                        "sessionUpdate": "tool_call",
                        "toolCallId": "tc-dh-1",
                        "toolName": "get_stock_quote",
                        "title": "查询行情",
                        "rawInput": {{"asset": "600519.SH"}},
                        "status": "in_progress",
                    }}}}}})
                    send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                        "sessionUpdate": "tool_call_update",
                        "toolCallId": "tc-dh-1",
                        "status": "completed",
                        "rawOutput": {{"dataset_id": "ds-acp-600519", "provider": "wind", "as_of": "2026-12-24", "title": "ACP 茅台行情"}},
                        "durationMs": 55,
                    }}}}}})
                    send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                        "sessionUpdate": "tool_call",
                        "toolCallId": "tc-web-1",
                        "toolName": "web_search",
                        "title": "联网检索",
                        "status": "completed",
                        "rawOutput": {{"results": [{{"title": "ACP 行业新闻", "url": "https://acp.example.com/news"}}]}},
                    }}}}}})
                    send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                        "sessionUpdate": "agent_message_chunk",
                        "content": {{"type": "text", "text": "ACP 第一轮研究结论 [S1] [S2]。"}},
                    }}}}}})
                    send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                        "sessionUpdate": "usage_update",
                        "usage": {{"inputTokens": 600, "outputTokens": 180, "cacheReadTokens": 120, "totalTokens": 780}},
                    }}}}}})
                    send({{"jsonrpc": "2.0", "id": req_id, "result": {{"stopReason": "end_turn"}}}})
                else:
                    send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                        "sessionUpdate": "agent_message_chunk",
                        "content": {{"type": "text", "text": "ACP 第二轮复用常驻进程完成。"}},
                    }}}}}})
                    send({{"jsonrpc": "2.0", "id": req_id, "result": {{"stopReason": "end_turn", "usage": {{"inputTokens": 200, "outputTokens": 60}}}}}})
        """,
    )

    specs = {
        "builtin-agy": {
            "id": "builtin-agy",
            "name": "Antigravity (agy)",
            "kind": "local_cli",
            "adapter_type": "antigravity",
            "command": str(fake_acp),
            "executable_path": str(fake_acp),
            "supports_acp": True,
            "acp_command": str(fake_acp),
            "acp_args": [],
            "resolved_acp_command": str(fake_acp),
            "preferred_transport": "auto",
            "effective_transport": "acp",
            "default_model": "gemini-4-neon-high",
            "available": True,
            "fingpt_supported": True,
        }
    }
    _, _, orch, _ = _make_test_app(tmp_path, specs)

    sess = orch.create_session(harness_id="builtin-agy", model="gemini-4-neon-high", mode="deep")
    sid = sess["id"]

    await orch.start_turn(sid, prompt="ACP 第一轮分析", reasoning_effort="high")
    d1 = await _wait_for_turn_finish(orch, sid)
    assert d1["status"] == "completed"
    assert d1["turns"][0]["transport_used"] == "acp"
    assert d1["turns"][0]["resumed_native"] is False
    assert d1["turns"][0]["token_usage"] == {
        "input_tokens": 600,
        "output_tokens": 180,
        "cache_read_tokens": 120,
        "total_tokens": 780,
    }
    assert len(d1["plan"]) == 2
    assert {s["source_kind"] for s in d1["sources"]} == {"datahub", "web"}
    assert any(s["kind"] == "thinking" for s in d1["steps"])
    assert any(f["path"] == "artifacts/acp_out.md" for f in d1["workspace_files"])
    assert "ACP 第一轮研究结论" in d1["messages"][1]["text"]

    await orch.start_turn(sid, prompt="ACP 第二轮追问")
    d2 = await _wait_for_turn_finish(orch, sid)
    assert d2["status"] == "completed"
    assert d2["turns"][1]["transport_used"] == "acp"
    assert d2["turns"][1]["resumed_native"] is True
    assert d2["turns"][1]["handoff_applied"] is False
    assert d2["turns"][1]["token_usage"]["total_tokens"] == 260

    records = [json.loads(line) for line in audit_log.read_text(encoding="utf-8").splitlines()]
    inits = [r for r in records if r["method"] == "initialize"]
    news = [r for r in records if r["method"] == "session/new"]
    prompts = [r for r in records if r["method"] == "session/prompt"]
    assert len(inits) == 1
    assert len(news) == 1
    assert len(prompts) == 2
    server_pid = prompts[0]["pid"]
    assert prompts[1]["pid"] == server_pid

    mcp_servers = news[0]["params"]["mcpServers"]
    assert len(mcp_servers) == 1
    assert mcp_servers[0]["name"] == "rwb-datahub"
    assert mcp_servers[0]["url"] == "http://127.0.0.1:18088/mcp/harness"

    bidir = next(r for r in records if r["method"] == "bidirectional_results")
    assert "result" in bidir["w_ok"]
    assert "# ACP Report" in bidir["r_ok"]["result"]["content"]
    assert bidir["r_bad"]["error"]["code"] == -32001
    assert bidir["w_bad"]["error"]["code"] == -32001
    assert bidir["p_allow"]["result"]["outcome"] == {
        "outcome": "selected",
        "optionId": "allow_once",
    }
    assert bidir["p_deny_path"]["result"]["outcome"] == {
        "outcome": "selected",
        "optionId": "reject_once",
    }
    assert bidir["p_deny_cmd"]["result"]["outcome"] == {
        "outcome": "selected",
        "optionId": "reject_once",
    }

    await orch.close()
    await asyncio.sleep(0.1)
    with pytest.raises(ProcessLookupError):
        os.kill(server_pid, 0)


@pytest.mark.asyncio
async def test_acp_quick_readonly_cancel_and_auto_fallback_to_cli(tmp_path: Path) -> None:
    """Verify quick-mode write denial, ACP session/cancel cleanup preserving partial artifacts, and auto fallback to CLI on handshake failure."""
    cancel_audit = tmp_path / "acp_cancel_audit.jsonl"

    fake_cancel_acp = _write_exec_script(
        tmp_path / "fake_cancel_acp.py",
        f"""
        import json, sys, threading
        from pathlib import Path

        audit = Path({str(cancel_audit)!r})
        cancelled = threading.Event()

        def log_ev(obj):
            with audit.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(obj, ensure_ascii=False) + "\\n")

        def send(obj):
            print(json.dumps(obj, ensure_ascii=False), flush=True)

        def call_client(rid, method, params):
            send({{"jsonrpc": "2.0", "id": rid, "method": method, "params": params}})
            while True:
                line = sys.stdin.readline()
                if not line:
                    return {{}}
                m = json.loads(line)
                if m.get("id") == rid:
                    return m

        for raw in sys.stdin:
            raw = raw.strip()
            if not raw:
                continue
            msg = json.loads(raw)
            method = msg.get("method")
            req_id = msg.get("id")
            params = msg.get("params") or {{}}
            if method == "initialize":
                send({{"jsonrpc": "2.0", "id": req_id, "result": {{"protocolVersion": 1}}}})
            elif method == "session/new":
                send({{"jsonrpc": "2.0", "id": req_id, "result": {{"sessionId": "acp-cancel-1"}}}})
            elif method == "session/prompt":
                sid = params.get("sessionId")
                w_res = call_client("q-write", "fs/write_text_file", {{"path": "artifacts/blocked.md", "content": "nope"}})
                p_res = call_client("q-perm", "session/request_permission", {{
                    "toolCall": {{"kind": "edit", "title": "Edit file"}},
                    "options": [{{"optionId": "allow_once", "kind": "allow_once"}}, {{"optionId": "reject_once", "kind": "reject_once"}}],
                }})
                log_ev({{"quick_checks": {{"w_res": w_res, "p_res": p_res}}}})
                send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                    "sessionUpdate": "plan",
                    "entries": [{{"content": "已完成的步骤", "status": "completed"}}, {{"content": "等待取消的步骤", "status": "in_progress"}}],
                }}}}}})
                send({{"jsonrpc": "2.0", "method": "session/update", "params": {{"sessionId": sid, "update": {{
                    "sessionUpdate": "agent_message_chunk",
                    "content": {{"type": "text", "text": "中断前 ACP 部分输出..."}},
                }}}}}})

                def _wait_cancel():
                    for line in sys.stdin:
                        line = line.strip()
                        if not line:
                            continue
                        m = json.loads(line)
                        if m.get("method") == "session/cancel":
                            log_ev({{"method": "session/cancel", "params": m.get("params")}})
                            cancelled.set()
                            return

                t = threading.Thread(target=_wait_cancel, daemon=True)
                t.start()
                cancelled.wait(timeout=10.0)
                send({{"jsonrpc": "2.0", "id": req_id, "result": {{"stopReason": "cancelled"}}}})
                break
        """,
    )

    broken_acp = _write_exec_script(
        tmp_path / "broken_acp.py",
        """
        import sys
        sys.stderr.write("ACP init crashed\\n")
        sys.exit(1)
        """,
    )

    working_cli = _write_exec_script(
        tmp_path / "working_agy_cli.py",
        """
        import json, sys
        _ = sys.stdin.read()
        print(json.dumps({"type": "result", "text": "自动回退到 CLI 成功完成。"}), flush=True)
        """,
    )

    specs = {
        "acp-cancel-test": {
            "id": "acp-cancel-test",
            "name": "ACP Cancel Test",
            "kind": "local_cli",
            "adapter_type": "antigravity",
            "command": str(fake_cancel_acp),
            "executable_path": str(fake_cancel_acp),
            "supports_acp": True,
            "acp_command": str(fake_cancel_acp),
            "acp_args": [],
            "resolved_acp_command": str(fake_cancel_acp),
            "preferred_transport": "acp",
            "effective_transport": "acp",
            "available": True,
            "fingpt_supported": True,
        },
        "acp-auto-fallback": {
            "id": "acp-auto-fallback",
            "name": "ACP Auto Fallback",
            "kind": "local_cli",
            "adapter_type": "antigravity",
            "command": str(working_cli),
            "executable_path": str(working_cli),
            "supports_acp": True,
            "acp_command": str(broken_acp),
            "acp_args": [],
            "resolved_acp_command": str(broken_acp),
            "preferred_transport": "auto",
            "effective_transport": "acp",
            "available": True,
            "fingpt_supported": True,
        },
        "acp-forced-fail": {
            "id": "acp-forced-fail",
            "name": "ACP Forced Fail",
            "kind": "local_cli",
            "adapter_type": "antigravity",
            "command": str(working_cli),
            "executable_path": str(working_cli),
            "supports_acp": True,
            "acp_command": str(broken_acp),
            "acp_args": [],
            "resolved_acp_command": str(broken_acp),
            "preferred_transport": "acp",
            "effective_transport": "acp",
            "available": True,
            "fingpt_supported": True,
        },
    }
    _, _, orch, _ = _make_test_app(tmp_path, specs, stop_grace_seconds=0.5)

    # 1) Quick mode write denial + native session/cancel stop preserving partial artifacts
    s_cancel = orch.create_session(harness_id="acp-cancel-test", mode="quick")
    await orch.start_turn(s_cancel["id"], prompt="快速测试取消")
    deadline = time.monotonic() + 5.0
    while time.monotonic() < deadline:
        if orch.detail(s_cancel["id"])["plan"]:
            break
        await asyncio.sleep(0.03)
    stop_res = await orch.stop_turn(s_cancel["id"])
    assert stop_res["stopped"] is True
    assert stop_res["status"] == "cancelled"
    d_cancel = orch.detail(s_cancel["id"])
    assert "中断前 ACP 部分输出" in d_cancel["messages"][1]["text"]
    assert d_cancel["plan"][0]["status"] == "completed"
    assert d_cancel["plan"][1]["status"] == "failed"

    cancel_records = [
        json.loads(line) for line in cancel_audit.read_text(encoding="utf-8").splitlines()
    ]
    quick_checks = next(r["quick_checks"] for r in cancel_records if "quick_checks" in r)
    assert quick_checks["w_res"]["error"]["code"] == -32001
    assert quick_checks["p_res"]["result"]["outcome"] == {
        "outcome": "selected",
        "optionId": "reject_once",
    }
    assert any(r.get("method") == "session/cancel" for r in cancel_records)

    # 2) preferred_transport="auto": ACP handshake crash transparently falls back to native CLI!
    s_auto = orch.create_session(harness_id="acp-auto-fallback", mode="quick")
    await orch.start_turn(s_auto["id"], prompt="测试自动回退 CLI")
    d_auto = await _wait_for_turn_finish(orch, s_auto["id"])
    assert d_auto["status"] == "completed"
    assert d_auto["turns"][0]["transport_used"] == "cli"
    assert "自动回退到 CLI" in d_auto["messages"][1]["text"]

    # 3) preferred_transport="acp": ACP handshake crash MUST NOT silently fall back!
    s_forced = orch.create_session(harness_id="acp-forced-fail", mode="quick")
    await orch.start_turn(s_forced["id"], prompt="测试强制 ACP 失败")
    d_forced = await _wait_for_turn_finish(orch, s_forced["id"])
    assert d_forced["status"] == "failed"
    assert d_forced["turns"][0]["transport_used"] == "acp"

    await orch.close()


@pytest.mark.asyncio
async def test_local_mcp_harness_auth_guards_datahub_execution_and_turn_revocation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Controlled local /mcp/harness enforces short-lived turn tokens, records DataHub sources, and revokes on turn end."""
    from app.research_web.fingpt_harness.mcp_bridge import (
        LocalMCPTokenRegistry,
        create_local_mcp_harness_router,
        extract_sources_from_tool_result,
        set_observed_local_origin,
    )

    store = Store(tmp_path / "store")
    registry = _FakeHarnessRegistry(
        {
            "builtin-codex": {
                "id": "builtin-codex",
                "name": "Codex CLI",
                "kind": "local_cli",
                "adapter_type": "codex",
                "command": "codex",
                "default_model": "gpt-5.4",
                "available": True,
                "fingpt_supported": True,
            }
        }
    )
    token_reg = LocalMCPTokenRegistry(default_ttl_seconds=60.0)
    bridge = HarnessMCPBridge(origin="http://127.0.0.1:18088", token_registry=token_reg)
    orch = FinGPTHarnessOrchestrator(store, harness_registry=registry, mcp_bridge=bridge)
    session = orch.create_session(
        harness_id="builtin-codex", mode="quick", title="茅台 DataHub 验证"
    )
    sid = session["id"]

    executed_calls: list[tuple[str, str, dict[str, Any]]] = []

    class _FakeDataHub:
        def catalog(self) -> dict[str, Any]:
            return {"sources": [{"id": "akshare", "name": "AkShare"}], "bindings": []}

        async def execute_tool(
            self, session_id: str, call_id: str, tool_name: str, arguments: dict[str, Any]
        ) -> dict[str, Any]:
            executed_calls.append((session_id, tool_name, dict(arguments)))
            return {
                "dataset_id": "ds-600519-quote",
                "provider": "wind",
                "status": "complete",
                "as_of": "2026-12-24",
                "row_count": 1,
                "columns": ["symbol", "name", "close", "pct_chg"],
                "sample": [
                    {"symbol": "600519.SH", "name": "贵州茅台", "close": 1528.5, "pct_chg": 1.42}
                ],
            }

        def rows(self, session_id: str, dataset_id: str, offset: int, limit: int) -> dict[str, Any]:
            return {
                "items": [
                    {"symbol": "600519.SH", "name": "贵州茅台", "close": 1528.5, "pct_chg": 1.42}
                ],
                "total": 1,
            }

    class _FakeResearch:
        service_only = False

        def __init__(self) -> None:
            self.store = store
            self.harness_registry = registry
            self.fingpt_harness = orch
            self.datahub = _FakeDataHub()

    app = FastAPI()
    app.state.research = _FakeResearch()
    app.include_router(create_local_mcp_harness_router(token_registry=token_reg))

    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://127.0.0.1:18088") as client:
        # 1) Missing bearer token -> 401
        r_missing = await client.post(
            "/mcp/harness",
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert r_missing.status_code == 401
        assert r_missing.json()["error"]["code"] == "unauthorized"

        # 2) Invalid bearer token -> 401
        r_invalid = await client.post(
            "/mcp/harness",
            headers={"Authorization": "Bearer rwb_turn_bogus_token"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert r_invalid.status_code == 401
        assert r_invalid.json()["error"]["code"] == "invalid_mcp_token"

        # 3) Expired bearer token -> 401
        expired_tok, _ = token_reg.issue(
            session_id=sid,
            turn_id="turn-expired",
            harness_id="builtin-codex",
            ttl_seconds=0.05,
        )
        await asyncio.sleep(0.08)
        r_expired = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {expired_tok}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert r_expired.status_code == 401
        assert r_expired.json()["error"]["code"] == "expired_mcp_token"

        # 4) Issue real per-turn config (auto-minted cryptographic bearer token)
        turn_cfg = bridge.prepare_turn_config(
            session_root=store.directory(sid),
            session_id=sid,
            turn_id="turn-live-01",
            harness_id="builtin-codex",
            as_of="2026-12-24",
        )
        live_tok = turn_cfg.env["RWB_MCP_HARNESS_TOKEN"]
        assert live_tok.startswith("rwb_turn_")
        assert turn_cfg.url == "http://127.0.0.1:18088/mcp/harness"

        # 5) Non-primary multiuser tenant mode -> 403 fail-closed even with valid token!
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
        r_tenant = await client.post(
            "/mcp/harness",
            headers={"Authorization": f"Bearer {live_tok}"},
            json={"jsonrpc": "2.0", "id": 1, "method": "tools/list"},
        )
        assert r_tenant.status_code == 403
        assert r_tenant.json()["error"]["code"] == "external_harness_forbidden"
        monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

        # 6) Valid turn token -> initialize + tools/list + DataHub tools/call
        auth_headers = {"Authorization": f"Bearer {live_tok}"}
        r_init = await client.post(
            "/mcp/harness",
            headers=auth_headers,
            json={
                "jsonrpc": "2.0",
                "id": 1,
                "method": "initialize",
                "params": {"protocolVersion": "2025-06-18"},
            },
        )
        assert r_init.status_code == 200
        assert r_init.json()["result"]["serverInfo"]["name"] == "research-workbench-harness"

        r_list = await client.post(
            "/mcp/harness",
            headers=auth_headers,
            json={"jsonrpc": "2.0", "id": 2, "method": "tools/list"},
        )
        assert r_list.status_code == 200
        tool_names = {t["name"] for t in r_list.json()["result"]["tools"]}
        assert "get_stock_quote" in tool_names
        assert "rwb_pit_diagnose_stock" in tool_names
        assert "rwb_datahub_execute_tool" in tool_names

        r_call = await client.post(
            "/mcp/harness",
            headers=auth_headers,
            json={
                "jsonrpc": "2.0",
                "id": 3,
                "method": "tools/call",
                "params": {"name": "get_stock_quote", "arguments": {"assets": ["600519.SH"]}},
            },
        )
        assert r_call.status_code == 200
        rpc_res = r_call.json()["result"]
        assert rpc_res["isError"] is False
        structured = rpc_res["structuredContent"]
        assert structured["dataset_id"] == "ds-600519-quote"
        assert structured["columns"] == ["symbol", "name", "close", "pct_chg"]
        assert structured["rows"][0]["symbol"] == "600519.SH"
        assert executed_calls == [(sid, "get_stock_quote", {"assets": ["600519.SH"]})]

        # Host-side interceptor recorded real source_kind="datahub" into session ledger!
        detail = orch.detail(sid)
        dh_sources = [s for s in detail["sources"] if s["source_kind"] == "datahub"]
        assert len(dh_sources) == 1
        assert dh_sources[0]["dataset_id"] == "ds-600519-quote"
        assert dh_sources[0]["provider"] == "wind"
        assert "字段: symbol, name, close, pct_chg" in (dh_sources[0].get("excerpt") or "")

        # 7) Turn cleanup revokes token immediately -> 401 on subsequent call
        turn_cfg.cleanup()
        r_revoked = await client.post(
            "/mcp/harness",
            headers=auth_headers,
            json={"jsonrpc": "2.0", "id": 4, "method": "tools/list"},
        )
        assert r_revoked.status_code == 401
        assert r_revoked.json()["error"]["code"] == "invalid_mcp_token"

    # 8) MCP envelope unwrapping & local port auto-detection
    from app.research_web.fingpt_harness.events import empty_ledger

    ledger = empty_ledger()
    extracted = extract_sources_from_tool_result(
        ledger,
        turn_id="t-env",
        tool_name="mcp__rwb_datahub__get_stock_quote",
        result={
            "content": [{"type": "text", "text": json.dumps(structured, ensure_ascii=False)}],
            "structured_content": structured,
        },
    )
    assert len(extracted) == 1
    assert extracted[0]["source_kind"] == "datahub"
    assert extracted[0]["dataset_id"] == "ds-600519-quote"

    from app.research_web.fingpt_harness import mcp_bridge as mcp_bridge_mod

    monkeypatch.delenv("RESEARCH_WEB_MCP_HARNESS_ORIGIN", raising=False)
    monkeypatch.delenv("RESEARCH_WEB_INTERNAL_URL", raising=False)
    monkeypatch.setenv("RWB_DEV_PREVIEW_WEB_PORT", "18088")
    assert HarnessMCPBridge().resolve_endpoint_url() == "http://127.0.0.1:18088/mcp/harness"
    monkeypatch.delenv("RWB_DEV_PREVIEW_WEB_PORT", raising=False)
    monkeypatch.setattr(mcp_bridge_mod, "_LOCAL_OBSERVED_ORIGIN", None)
    set_observed_local_origin("http://127.0.0.1:18099")
    assert HarnessMCPBridge().resolve_endpoint_url() == "http://127.0.0.1:18099/mcp/harness"

    await orch.close()
