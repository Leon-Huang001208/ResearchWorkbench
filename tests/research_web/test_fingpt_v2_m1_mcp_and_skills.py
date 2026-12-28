"""Offline unit and contract tests for FinGPT V2-M1 MCP validation, skills, brand names, and adapters."""

from __future__ import annotations

import base64
import io
import json
import zipfile
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from app.research_web.datahub.task_contracts import TASKS
from app.research_web.fingpt_harness.adapters.acp import AcpAdapter
from app.research_web.fingpt_harness.adapters.antigravity import AntigravityAdapter
from app.research_web.fingpt_harness.adapters.base import (
    AdapterContext,
    make_cli_error_event,
    translate_cli_error,
)
from app.research_web.fingpt_harness.adapters.claude_code import ClaudeCodeAdapter
from app.research_web.fingpt_harness.adapters.codex import CodexAdapter
from app.research_web.fingpt_harness.adapters.external_dsh import ExternalDSHAdapter
from app.research_web.fingpt_harness.events import empty_ledger
from app.research_web.fingpt_harness.mcp_bridge import (
    DOCUMENT_LIBRARY_TOOLS,
    META_EXCLUDED_TOOLS,
    LocalMCPTokenRegistry,
    create_local_mcp_harness_router,
    extract_sources_from_tool_result,
    is_datahub_tool,
    is_document_library_tool,
    is_meta_discovery_tool,
    is_web_search_tool,
    unwrap_execute_tool_name,
    validate_skill_asset_path,
)
from app.research_web.fingpt_harness.workspace import mode_permission_policy
from app.research_web.harness_registry.models import BUILTIN_HARNESSES
from app.research_web.harness_registry.store import HarnessRegistryService
from app.research_web.mcp_facade.harness import (
    HARNESS_TOOL_DEFINITIONS,
    HARNESS_TOOL_NAMES,
)
from app.research_web.mcp_facade.harness import (
    validate_skill_asset_path as facade_validate_skill_asset_path,
)
from app.research_web.store import StoreError


class _FakeDataHub:
    def __init__(self, *, handler: Any = None) -> None:
        self.calls: list[dict[str, Any]] = []
        self._handler = handler

    async def execute_tool(
        self,
        session_id: str,
        call_id: str,
        tool_name: str,
        arguments: dict[str, Any],
    ) -> dict[str, Any]:
        self.calls.append(
            {
                "session_id": session_id,
                "call_id": call_id,
                "tool_name": tool_name,
                "arguments": dict(arguments),
            }
        )
        if callable(self._handler):
            return self._handler(tool_name, arguments)
        return {
            "dataset_id": f"ds-{tool_name}-001",
            "provider": "fake_provider",
            "columns": ["symbol", "value"],
            "sample": [{"symbol": arguments.get("asset") or "600519.SH", "value": 100.0}],
            "row_count": 1,
            "data_success": True,
        }

    def rows(self, session_id: str, dataset_id: str, offset: int, limit: int) -> dict[str, Any]:
        return {"items": [{"symbol": "600519.SH", "value": 100.0}], "total": 1}

    def catalog(self) -> dict[str, Any]:
        return {"sources": []}


class _FakeOrchestrator:
    def __init__(self) -> None:
        self.recorded: list[dict[str, Any]] = []
        self.ledger = empty_ledger()

    def record_mcp_datahub_call(
        self,
        session_id: str,
        *,
        turn_id: str,
        tool_name: str,
        arguments: dict[str, Any],
        result: Any,
        duration_ms: int,
        status: str,
    ) -> None:
        self.recorded.append(
            {
                "session_id": session_id,
                "turn_id": turn_id,
                "tool_name": tool_name,
                "arguments": dict(arguments),
                "result": result,
                "duration_ms": duration_ms,
                "status": status,
            }
        )
        extract_sources_from_tool_result(
            self.ledger,
            turn_id=turn_id,
            tool_name=tool_name,
            arguments=arguments,
            result=result,
        )


class _FakeCapabilities:
    def __init__(self) -> None:
        self._items = {
            "dcf-valuation": {
                "id": "dcf-valuation",
                "name": "DCF 估值建模方法",
                "description": "现金流折现模型与敏感性分析",
                "kind": "skill",
                "enabled": True,
                "catalog_visibility": "public",
                "institute_group": "finance",
                "version": 2,
                "current_version": {
                    "instructions": "# DCF Valuation Guide\nFollow WACC + terminal growth steps.",
                    "files": [
                        {"path": "SKILL.md", "content": "# SKILL"},
                        {
                            "path": "references/wacc.md",
                            "content": "WACC = Ke * E/V + Kd*(1-t) * D/V",
                        },
                        {
                            "path": "templates/dcf-table.md",
                            "content": "| Year | FCF | PV |\n|---|---|---|\n| 1 | 100 | 91 |",
                        },
                        {
                            "path": "scripts/check_fcf.py",
                            "base64": base64.b64encode(b"print('ok')\n").decode("ascii"),
                        },
                    ],
                },
            }
        }

    def list(self, kind: str = "skill") -> dict[str, Any]:
        return {"items": list(self._items.values())}

    def detail(self, skill_id: str) -> dict[str, Any]:
        if skill_id not in self._items:
            raise StoreError("技能不存在", "skill_not_found", 404)
        return self._items[skill_id]


def _make_docx_bytes(paragraphs: list[str]) -> bytes:
    buf = io.BytesIO()
    body = "".join(f"<w:p><w:r><w:t>{p}</w:t></w:r></w:p>" for p in paragraphs)
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        '<w:document xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
        f"<w:body>{body}</w:body></w:document>"
    )
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        zf.writestr("word/document.xml", xml.encode("utf-8"))
    return buf.getvalue()


def _build_mcp_client(
    *,
    datahub: Any = None,
    capabilities: Any = None,
    knowledge: Any = None,
    orchestrator: _FakeOrchestrator | None = None,
) -> tuple[TestClient, str, _FakeOrchestrator]:
    registry = LocalMCPTokenRegistry()
    token, _ = registry.issue(
        session_id="sess-v2-m1",
        turn_id="turn-001",
        harness_id="builtin-codex",
    )
    orch = orchestrator or _FakeOrchestrator()
    app = FastAPI()
    app.state.research = SimpleNamespace(
        service_only=False,
        datahub=datahub or _FakeDataHub(),
        capabilities=capabilities or _FakeCapabilities(),
        knowledge=knowledge,
        fingpt_harness=orch,
    )
    app.include_router(create_local_mcp_harness_router(token_registry=registry))
    return TestClient(app), token, orch


def _rpc_call(client: TestClient, token: str, method: str, params: dict[str, Any] | None = None):
    resp = client.post(
        "/mcp/harness",
        headers={"Authorization": f"Bearer {token}"},
        json={"jsonrpc": "2.0", "id": 1, "method": method, "params": params or {}},
    )
    assert resp.status_code == 200
    return resp.json()


# ---------------------------------------------------------------------------
# 1. Actionable MCP Validation Errors & Fallback Guidance
# ---------------------------------------------------------------------------


def test_mcp_validation_returns_missing_unknown_fields_and_schema(monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    dh = _FakeDataHub()
    client, token, orch = _build_mcp_client(datahub=dh)

    # Missing required field `feed` on get_intel_feed
    res_missing = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "get_intel_feed", "arguments": {}},
    )
    result = res_missing["result"]
    assert result["isError"] is True
    err_body = json.loads(result["content"][0]["text"])["error"]
    assert err_body["code"] == "invalid_tool_arguments"
    assert "业务工具参数校验失败" not in err_body["message"]
    assert "feed" in err_body["missing_fields"]
    assert "request_id" not in err_body["missing_fields"]
    assert err_body["schema"]["tool_name"] == "get_intel_feed"
    assert "feed" in err_body["schema"]["parameters"]
    # Pre-validation prevented calling DataHub and prevented polluting sources
    assert dh.calls == []
    assert orch.ledger["sources"] == []

    # Model-level validation failure on get_stock_financials (missing both asset and windcode)
    res_fin = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "get_stock_financials", "arguments": {}},
    )
    err_fin = json.loads(res_fin["result"]["content"][0]["text"])["error"]
    assert err_fin["code"] == "invalid_tool_arguments"
    assert "业务工具参数校验失败" not in err_fin["message"]
    assert err_fin["schema"]["tool_name"] == "get_stock_financials"
    assert "asset" in err_fin["schema"]["parameters"]

    # Unknown extra field on get_stock_quote
    res_unknown = _rpc_call(
        client,
        token,
        "tools/call",
        {
            "name": "get_stock_quote",
            "arguments": {"assets": ["600519.SH"], "bogus_field": "abc"},
        },
    )
    err_unknown = json.loads(res_unknown["result"]["content"][0]["text"])["error"]
    assert err_unknown["code"] == "invalid_tool_arguments"
    assert "bogus_field" in err_unknown["unknown_fields"]
    assert "schema" in err_unknown
    assert dh.calls == []


def test_mcp_validation_invalid_date_range_and_calendar_guidance(monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    dh = _FakeDataHub()
    client, token, _ = _build_mcp_client(datahub=dh)

    # Reversed dates on get_stock_kline -> business_query raises ValueError("invalid_date_range")
    res_dates = _rpc_call(
        client,
        token,
        "tools/call",
        {
            "name": "get_stock_kline",
            "arguments": {
                "asset": "600519.SH",
                "start_date": "2026-12-20",
                "end_date": "2026-12-01",
            },
        },
    )
    err_dates = json.loads(res_dates["result"]["content"][0]["text"])["error"]
    assert err_dates["reason"] == "invalid_date_range"
    assert "fallback_guidance" in err_dates
    assert "请勿" in err_dates["fallback_guidance"]
    assert dh.calls == []

    # get_economic_calendar forexfactory missing start_date/end_date
    res_cal = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "get_economic_calendar", "arguments": {"scope": "forexfactory"}},
    )
    err_cal = json.loads(res_cal["result"]["content"][0]["text"])["error"]
    assert err_cal["reason"] == "calendar_dates_required"
    assert "china_calendar" in err_cal["message"]


def test_mcp_quiet_hours_and_provider_date_range_attach_fallback_and_skip_sources(monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)

    def _raise_quiet(tool_name: str, arguments: dict[str, Any]) -> dict[str, Any]:
        if tool_name == "get_intel_feed":
            raise StoreError("知丘数据源当前处于夜间静默时段", "quiet_hours", 503)
        raise StoreError("BaoStock 不支持该历史日期区间", "invalid_date_range", 400)

    dh = _FakeDataHub(handler=_raise_quiet)
    client, token, orch = _build_mcp_client(datahub=dh)

    res_qh = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "get_intel_feed", "arguments": {"feed": "zhiqiu_event"}},
    )
    assert res_qh["result"]["isError"] is True
    err_qh = json.loads(res_qh["result"]["content"][0]["text"])["error"]
    assert err_qh["code"] == "quiet_hours"
    assert "fallback_guidance" in err_qh
    assert "请勿重复重试" in err_qh["fallback_guidance"]

    res_dr = _rpc_call(
        client,
        token,
        "tools/call",
        {
            "name": "get_stock_kline",
            "arguments": {
                "asset": "600519.SH",
                "start_date": "2026-01-01",
                "end_date": "2026-06-01",
            },
        },
    )
    assert res_dr["result"]["isError"] is True
    err_dr = json.loads(res_dr["result"]["content"][0]["text"])["error"]
    assert err_dr["code"] == "invalid_date_range"
    assert "fallback_guidance" in err_dr
    assert "BaoStock" in err_dr["fallback_guidance"]

    # Failed tool calls MUST NEVER pollute sources or recorder
    assert orch.recorded == []
    assert orch.ledger["sources"] == []


# ---------------------------------------------------------------------------
# 2. Direct 48 Named Tools, Unwrap execute_tool & Source Purification
# ---------------------------------------------------------------------------


def test_tools_list_exposes_direct_tools_and_deemphasizes_execute_wrapper(monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    client, token, _ = _build_mcp_client()
    listed = _rpc_call(client, token, "tools/list")
    tools = listed["result"]["tools"]
    by_name = {t["name"]: t for t in tools}

    # All 48 DataHub TASKS + 5 new V2-M1 read-only tools are exposed directly
    for task_name in TASKS:
        assert task_name in by_name
    for new_tool in (
        "search_knowledge",
        "read_knowledge_doc",
        "search_report_library",
        "read_report_artifact",
        "read_skill_asset",
    ):
        assert new_tool in by_name
        assert new_tool in HARNESS_TOOL_NAMES

    assert (
        "Prefer calling the direct named business tools"
        in by_name["rwb_datahub_execute_tool"]["description"]
    )
    assert "get_intel_feed" in by_name
    assert "get_economic_calendar" in by_name


def test_direct_intel_calendar_and_unwrapped_execute_tool_record_clean_datahub_sources(monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    dh = _FakeDataHub()
    client, token, orch = _build_mcp_client(datahub=dh)

    # Direct get_intel_feed
    res_intel = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "get_intel_feed", "arguments": {"feed": "zhiqiu_event", "limit": 5}},
    )
    assert res_intel["result"]["isError"] is False

    # Direct get_economic_calendar
    res_cal = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "get_economic_calendar", "arguments": {"scope": "china_calendar"}},
    )
    assert res_cal["result"]["isError"] is False

    # Wrapped rwb_datahub_execute_tool -> unwrapped inner_tool_name
    res_wrap = _rpc_call(
        client,
        token,
        "tools/call",
        {
            "name": "rwb_datahub_execute_tool",
            "arguments": {"tool_name": "get_stock_quote", "arguments": {"assets": ["600519.SH"]}},
        },
    )
    assert res_wrap["result"]["isError"] is False
    wrapped_sc = res_wrap["result"]["structuredContent"]
    assert wrapped_sc["inner_tool_name"] == "get_stock_quote"
    assert wrapped_sc["tool_name"] == "get_stock_quote"

    recorded_names = [r["tool_name"] for r in orch.recorded]
    assert recorded_names == ["get_intel_feed", "get_economic_calendar", "get_stock_quote"]
    assert "rwb_datahub_execute_tool" not in recorded_names
    assert all(s["source_kind"] == "datahub" for s in orch.ledger["sources"])
    assert all("rwb_datahub_execute_tool" not in s["title"] for s in orch.ledger["sources"])


def test_source_purification_excludes_all_meta_tools_and_errors():
    ledger = empty_ledger()

    for meta_tool in META_EXCLUDED_TOOLS:
        assert is_meta_discovery_tool(meta_tool) is True
        assert is_meta_discovery_tool(f"mcp__rwb-datahub__{meta_tool}") is True
        assert is_web_search_tool(meta_tool) is False
        added_plain = extract_sources_from_tool_result(
            ledger,
            turn_id="t1",
            tool_name=meta_tool,
            arguments={"query": "test"},
            result={"dataset_id": "should-ignore", "items": [{"title": "x"}]},
        )
        added_prefixed = extract_sources_from_tool_result(
            ledger,
            turn_id="t1",
            tool_name=f"mcp__rwb-datahub__{meta_tool}",
            arguments={},
            result={"skills": [{"id": "dcf"}]},
        )
        assert added_plain == []
        assert added_prefixed == []

    # Failed tool envelopes must also produce zero sources
    for err_result in (
        {"isError": True, "error": {"code": "quiet_hours", "message": "quiet"}},
        {"data_success": False, "error_code": "invalid_date_range"},
        {"status": "unconfigured", "available": False, "items": []},
        json.dumps({"error": {"code": "invalid_tool_arguments", "message": "bad"}}),
    ):
        assert (
            extract_sources_from_tool_result(
                ledger,
                turn_id="t1",
                tool_name="get_stock_quote",
                arguments={"asset": "600519.SH"},
                result=err_result,
            )
            == []
        )

    assert ledger["sources"] == []

    # Unwrap helper checks
    inner_name, inner_args = unwrap_execute_tool_name(
        "mcp__rwb-datahub__rwb_datahub_execute_tool",
        {"tool_name": "get_stock_financials", "arguments": {"asset": "000858.SZ"}},
    )
    assert inner_name == "get_stock_financials"
    assert inner_args == {"asset": "000858.SZ"}


# ---------------------------------------------------------------------------
# 3. Knowledge, Report Library, and Skill Companion Assets
# ---------------------------------------------------------------------------


def test_knowledge_unconfigured_is_graceful_and_does_not_pollute_sources(monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    client, token, orch = _build_mcp_client(knowledge=None)

    res_search = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "search_knowledge", "arguments": {"query": "白酒", "limit": 5}},
    )
    assert res_search["result"]["isError"] is False
    sc = res_search["result"]["structuredContent"]
    assert sc["available"] is False
    assert sc["status"] == "unconfigured"
    assert sc["items"] == []

    res_read = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "read_knowledge_doc", "arguments": {"doc_id": "doc-1"}},
    )
    assert res_read["result"]["isError"] is False
    assert res_read["result"]["structuredContent"]["status"] == "unconfigured"
    assert orch.recorded == []
    assert orch.ledger["sources"] == []


def test_knowledge_and_report_library_tools_record_document_sources(monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    for doc_tool in DOCUMENT_LIBRARY_TOOLS:
        assert is_document_library_tool(doc_tool) is True
        assert is_datahub_tool(doc_tool) is False
        assert is_web_search_tool(doc_tool) is False

    # Fake bound local sync knowledge service
    doc_bytes = "# 贵州茅台渠道调研\n\n批价稳定在 2400 元以上，经销商库存处于低位。".encode()
    doc_sha = "abc123def456"

    class _FakeSyncStore:
        def staged_snapshot(self, sha: str) -> bytes | None:
            return doc_bytes if sha == doc_sha else None

    class _FakeSync:
        store = _FakeSyncStore()

        def matches_binding(self, binding: Any) -> bool:
            return bool(binding)

        def current_documents(self) -> list[dict[str, Any]]:
            return [
                {
                    "document_id": "kb-doc-1",
                    "path": "consumer/maotai_channel.md",
                    "kb_id": "kb-consumer",
                    "version": 3,
                    "sha256": doc_sha,
                }
            ]

        def history(self, path: str | None = None) -> list[dict[str, Any]]:
            return self.current_documents()

    class _FakeKnowledge:
        store = SimpleNamespace(
            binding=lambda: {"url": "http://weknora.local", "kb": "kb-consumer"}
        )
        sync = _FakeSync()

        async def _authorized(self):
            raise StoreError("remote offline", "knowledge_offline", 503)

    # Monkeypatch FinGPTLibraryPicker report search/read for deterministic offline test
    docx_raw = _make_docx_bytes(["2026Q4 行业周报", "核心结论：AI 算力景气度持续上行。"])
    monkeypatch.setattr(
        "app.research_web.fingpt_harness.mcp_bridge.FinGPTLibraryPicker.search_reports",
        lambda self, query="", *, limit=20, request=None: {
            "items": [
                {
                    "source_type": "report",
                    "source_id": "run-weekly-01",
                    "title": "科技行业周报 (2026W52)",
                    "period_label": "2026W52",
                    "excerpt": "AI 算力景气度持续上行",
                    "available": True,
                }
            ]
        },
    )
    monkeypatch.setattr(
        "app.research_web.fingpt_harness.mcp_bridge.FinGPTLibraryPicker._read_report_source",
        lambda self, *, source_id, version=None, title=None, request=None: (
            docx_raw,
            "weekly.docx",
            "科技行业周报 (2026W52)",
            "rev-001",
        ),
    )

    client, token, orch = _build_mcp_client(knowledge=_FakeKnowledge())

    res_ks = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "search_knowledge", "arguments": {"query": "maotai"}},
    )
    assert res_ks["result"]["isError"] is False
    ks_sc = res_ks["result"]["structuredContent"]
    assert ks_sc["available"] is True
    assert ks_sc["total"] == 1

    res_kr = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "read_knowledge_doc", "arguments": {"doc_id": "kb-doc-1"}},
    )
    assert res_kr["result"]["isError"] is False
    assert "批价稳定" in res_kr["result"]["structuredContent"]["content"]

    res_rs = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "search_report_library", "arguments": {"query": "算力"}},
    )
    assert res_rs["result"]["isError"] is False
    assert res_rs["result"]["structuredContent"]["total"] == 1

    res_rr = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "read_report_artifact", "arguments": {"run_id": "run-weekly-01"}},
    )
    assert res_rr["result"]["isError"] is False
    rr_sc = res_rr["result"]["structuredContent"]
    assert "AI 算力景气度持续上行" in rr_sc["content"]
    assert rr_sc["filename"] == "weekly.docx"

    doc_sources = [s for s in orch.ledger["sources"] if s["source_kind"] == "document"]
    assert len(doc_sources) >= 2
    assert any("maotai_channel.md" in s["title"] for s in doc_sources)
    assert any("科技行业周报" in s["title"] for s in doc_sources)


def test_skill_guide_lists_companion_assets_and_read_skill_asset_guards_traversal(monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    client, token, orch = _build_mcp_client()

    res_guide = _rpc_call(
        client,
        token,
        "tools/call",
        {"name": "get_skill_guide", "arguments": {"skill_id": "dcf-valuation"}},
    )
    assert res_guide["result"]["isError"] is False
    guide = res_guide["result"]["structuredContent"]
    assert guide["skill_id"] == "dcf-valuation"
    assert guide["skill_name"] == "DCF 估值建模方法"
    asset_paths = [a["path"] for a in guide["assets"]]
    assert "references/wacc.md" in asset_paths
    assert "templates/dcf-table.md" in asset_paths
    assert "scripts/check_fcf.py" in asset_paths
    assert "SKILL.md" not in asset_paths

    # Valid read_skill_asset (UTF-8 and base64 decoded)
    res_tpl = _rpc_call(
        client,
        token,
        "tools/call",
        {
            "name": "read_skill_asset",
            "arguments": {"skill_id": "dcf-valuation", "asset_path": "templates/dcf-table.md"},
        },
    )
    assert res_tpl["result"]["isError"] is False
    tpl = res_tpl["result"]["structuredContent"]
    assert tpl["skill_id"] == "dcf-valuation"
    assert tpl["skill_name"] == "DCF 估值建模方法"
    assert "| Year | FCF | PV |" in tpl["content"]

    res_script = _rpc_call(
        client,
        token,
        "tools/call",
        {
            "name": "read_skill_asset",
            "arguments": {"skill_id": "dcf-valuation", "asset_path": "scripts/check_fcf.py"},
        },
    )
    assert res_script["result"]["isError"] is False
    assert "print('ok')" in res_script["result"]["structuredContent"]["content"]

    # Path traversal & invalid paths MUST be rejected
    for bad_path in (
        "../secrets.json",
        "templates/../../etc/passwd",
        "/etc/passwd",
        r"templates\dcf-table.md",
        "C:/Windows/win.ini",
        "templates/a\x00b.md",
    ):
        with pytest.raises(StoreError):
            validate_skill_asset_path(bad_path)
        with pytest.raises(ValueError):
            facade_validate_skill_asset_path(bad_path)
        res_bad = _rpc_call(
            client,
            token,
            "tools/call",
            {
                "name": "read_skill_asset",
                "arguments": {"skill_id": "dcf-valuation", "asset_path": bad_path},
            },
        )
        assert res_bad["result"]["isError"] is True
        err_bad = json.loads(res_bad["result"]["content"][0]["text"])["error"]
        assert err_bad["code"] == "invalid_asset_path"

    # Skill calls must NEVER pollute sources
    assert orch.ledger["sources"] == []


# ---------------------------------------------------------------------------
# 4. Clean Brand Names & Persisted Override Migration
# ---------------------------------------------------------------------------


def test_brand_names_cleaned_and_legacy_overrides_migrated(tmp_path: Path, monkeypatch):
    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    by_id = {item["id"]: item for item in BUILTIN_HARNESSES}
    assert by_id["builtin-agy"]["name"] == "Antigravity"
    assert by_id["builtin-external-dsh"]["name"] == "DeepSeek Harness"

    svc = HarnessRegistryService(tmp_path)
    # Seed legacy persisted overrides: unmodified old defaults + custom user rename
    reg = svc.store.load_registry()
    reg["overrides"]["builtin-agy"] = {"name": "Antigravity (agy)", "enabled": True}
    reg["overrides"]["builtin-external-dsh"] = {"name": "DeepSeek Harness (dsh)", "enabled": True}
    reg["overrides"]["builtin-codex"] = {"name": "我的自定义 Codex", "enabled": True}
    svc.store.save_registry(reg)

    listed = svc.list_harnesses(scope="fingpt")
    names_by_id = {h["id"]: h["name"] for h in listed["items"]}
    assert names_by_id["builtin-agy"] == "Antigravity"
    assert names_by_id["builtin-external-dsh"] == "DeepSeek Harness"
    assert names_by_id["builtin-codex"] == "我的自定义 Codex"


# ---------------------------------------------------------------------------
# 5. Structured Chinese CLI Error Translation & Adapter Narration Events
# ---------------------------------------------------------------------------


def test_translate_cli_error_covers_common_failures_and_redacts_secrets():
    code, msg = translate_cli_error(
        "Error: MISSING_CREDENTIAL: ANTHROPIC_API_KEY not set (sk-ant-1234567890abcdef)",
        harness_name="Claude Code",
    )
    assert code == "cli_missing_credential"
    assert "#/settings/agents" in msg
    assert "sk-ant-" not in msg

    code_auth, msg_auth = translate_cli_error(
        "HTTP 401 Unauthorized: login required", harness_name="Codex CLI"
    )
    assert code_auth == "cli_auth_expired"
    assert "#/settings/agents" in msg_auth

    code_quota, msg_quota = translate_cli_error(
        "429 insufficient_quota rate limit exceeded", harness_name="Antigravity"
    )
    assert code_quota == "cli_quota_exhausted"
    assert "额度" in msg_quota

    code_net, msg_net = translate_cli_error(
        "ECONNREFUSED proxy timeout", harness_name="DeepSeek Harness"
    )
    assert code_net == "cli_network_timeout"
    assert "网络" in msg_net

    code_rc, msg_rc = translate_cli_error("", harness_name="Codex CLI", returncode=1)
    assert code_rc == "cli_execution_failed"
    assert "退出码 1" in msg_rc
    assert "#/settings/agents" in msg_rc

    ev = make_cli_error_event("MISSING_CREDENTIAL", harness_name="DeepSeek Harness")
    assert ev.kind == "error"
    assert ev.data["code"] == "cli_missing_credential"
    assert ev.data["settings_route"] == "#/settings/agents"


def test_adapters_emit_narration_and_translated_errors():
    # 1. Claude Code: assistant turn with text + tool_use emits narration (not answer_delta)
    claude = ClaudeCodeAdapter()
    tool_calls: dict[str, dict[str, Any]] = {}
    saw_deltas = [True]
    claude_evs = claude.parse_event(
        {
            "type": "assistant",
            "message": {
                "content": [
                    {"type": "text", "text": "我先查询贵州茅台的近三年财报数据。"},
                    {
                        "type": "tool_use",
                        "id": "call-1",
                        "name": "get_stock_financials",
                        "input": {"asset": "600519.SH"},
                    },
                ]
            },
        },
        tool_calls_by_id=tool_calls,
        saw_deltas=saw_deltas,
    )
    assert [ev.kind for ev in claude_evs] == ["narration", "tool_call"]
    assert "财报数据" in claude_evs[0].data["text"]
    assert saw_deltas[0] is False  # Reset so final answer text is not suppressed

    # Claude error translation
    claude_err = claude.parse_event(
        {"type": "result", "is_error": True, "result": "MISSING_CREDENTIAL"},
        tool_calls_by_id=tool_calls,
        saw_deltas=saw_deltas,
    )
    assert claude_err[0].kind == "error"
    assert claude_err[0].data["code"] == "cli_missing_credential"

    # 2. Codex: commentary phase -> narration; final agent_message -> answer_final
    codex = CodexAdapter()
    codex_narr = codex.parse_event(
        {
            "type": "item.completed",
            "item": {
                "id": "msg-1",
                "type": "agent_message",
                "phase": "commentary",
                "text": "正在调用 get_stock_quote 获取最新行情。",
            },
        }
    )
    assert len(codex_narr) == 1
    assert codex_narr[0].kind == "narration"

    codex_final = codex.parse_event(
        {
            "type": "item.completed",
            "item": {
                "id": "msg-2",
                "type": "agent_message",
                "phase": "final_answer",
                "text": "## 结论\n估值处于合理区间。",
            },
        }
    )
    assert len(codex_final) == 1
    assert codex_final[0].kind == "answer_final"

    codex_err = codex.parse_event({"type": "turn.failed", "error": {"message": "429 rate limit"}})
    assert codex_err[0].kind == "error"
    assert codex_err[0].data["code"] == "cli_quota_exhausted"

    # 3. Antigravity: narration + error translation
    agy = AntigravityAdapter()
    agy_narr = agy.parse_event({"type": "narration", "text": "先核查行业研报观点。"})
    assert agy_narr[0].kind == "narration"
    agy_err = agy.parse_event({"type": "error", "message": "401 unauthorized"})
    assert agy_err[0].data["code"] == "cli_auth_expired"

    # 4. External DSH: mixed text + tool_use -> narration; error translation
    dsh = ExternalDSHAdapter()
    dsh_narr = dsh.parse_event(
        {
            "type": "assistant/message",
            "data": {
                "message": {
                    "content": [
                        {"type": "text", "text": "接下来对比同业毛利率。"},
                        {"type": "tool_use", "name": "get_stock_financials"},
                    ]
                }
            },
        }
    )
    assert dsh_narr[0].kind == "narration"
    dsh_err = dsh.parse_event({"type": "error", "data": {"message": "MISSING_CREDENTIAL"}})
    assert dsh_err[0].data["code"] == "cli_missing_credential"

    # 5. ACP: agent_narration_chunk & commentary phase -> narration
    acp = AcpAdapter()
    acp_evs = acp._parse_session_update(
        {
            "update": {
                "sessionUpdate": "agent_narration_chunk",
                "content": {"type": "text", "text": "开始检索知识库。"},
            }
        },
        tool_meta={},
    )
    assert acp_evs[0].kind == "narration"
    assert HARNESS_TOOL_DEFINITIONS  # Sanity export check


def test_adapters_disable_private_subagents_for_unified_mcp(tmp_path: Path):
    fake_bin = tmp_path / "fake-cli"
    fake_bin.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    fake_bin.chmod(0o755)
    policy = mode_permission_policy("deep")

    codex = CodexAdapter()
    fresh_ctx = AdapterContext(
        session_id="s1",
        turn_id="t1",
        harness_id="builtin-codex",
        harness_name="Codex",
        adapter_type="codex",
        model="ds/flash-fast",
        mode="deep",
        prompt="分析一下",
        system_instructions="",
        workspace_dir=tmp_path,
        policy=policy,
        executable_path=str(fake_bin),
    )
    fresh_argv = codex.build_command(fresh_ctx)
    assert "--disable" in fresh_argv and "multi_agent" in fresh_argv
    assert "features.multi_agent=false" in fresh_argv

    resume_ctx = AdapterContext(
        session_id="s1",
        turn_id="t2",
        harness_id="builtin-codex",
        harness_name="Codex",
        adapter_type="codex",
        model="ds/flash-fast",
        mode="deep",
        prompt="继续",
        system_instructions="",
        workspace_dir=tmp_path,
        policy=policy,
        executable_path=str(fake_bin),
        resume_session_id="thread-123",
    )
    resume_argv = codex.build_command(resume_ctx)
    assert resume_argv[:3] == [str(fake_bin), "exec", "resume"]
    assert "--disable" in resume_argv and "multi_agent" in resume_argv
    assert "features.multi_agent=false" in resume_argv

    claude = ClaudeCodeAdapter()
    claude_ctx = AdapterContext(
        session_id="s2",
        turn_id="t1",
        harness_id="builtin-claude",
        harness_name="Claude Code",
        adapter_type="claude_code",
        model="claude-sonnet-4-6",
        mode="deep",
        prompt="分析一下",
        system_instructions="",
        workspace_dir=tmp_path,
        policy=policy,
        executable_path=str(fake_bin),
    )
    claude_argv = claude.build_command(claude_ctx)
    idx = claude_argv.index("--disallowedTools")
    assert claude_argv[idx + 1] == "Agent,Task"


def test_build_mode_instructions_deep_plan_includes_parallel_chapter_hint(tmp_path: Path) -> None:
    from app.research_web.fingpt_harness.orchestrator import build_mode_instructions

    deep_plan = build_mode_instructions(
        "agent",
        workspace_dir=tmp_path,
        deep_research=True,
        plan_first=True,
    )
    assert "先出研究提纲确认模式" in deep_plan
    assert "分章并行派发子智能体" in deep_plan

    light_plan = build_mode_instructions(
        "quick",
        workspace_dir=tmp_path,
        deep_research=False,
        plan_first=True,
    )
    assert "先出研究提纲确认模式" in light_plan
    assert "分章并行派发子智能体" not in light_plan


def test_confirmed_outline_chapter_specs_normalize_and_format() -> None:
    from app.research_web.fingpt_harness.routes import ConfirmedOutlinePayload
    from app.research_web.fingpt_harness.subagents import (
        format_chapter_spec_directives,
        normalize_confirmed_outline,
    )

    payload = ConfirmedOutlinePayload(
        chapters=["财务质量与自由现金流", "估值锚与情景测算"],
        supplement_note="口径截至 2026-12-25",
        chapter_specs=[
            {
                "title": "财务质量与自由现金流",
                "deliverables": ["xlsx", "chart"],
                "skill_id": "seth-klarman-perspective",
                "skill_name": "赛思·克拉曼视角",
            }
        ],
    )
    norm = normalize_confirmed_outline(payload.model_dump())
    assert norm is not None
    assert len(norm["chapter_specs"]) == 1
    spec = norm["chapter_specs"][0]
    assert spec["deliverables"] == ["xlsx", "chart"]
    assert spec["skill_id"] == "seth-klarman-perspective"

    directives = format_chapter_spec_directives(spec)
    assert "Excel 底表" in directives
    assert "交互式活图表" in directives
    assert "get_skill_guide" in directives
    assert "seth-klarman-perspective" in directives

    # Malformed skill_id with quotes/newlines is stripped during normalization
    unsafe = normalize_confirmed_outline(
        {
            "chapters": ["结论与配置建议"],
            "chapter_specs": [
                {
                    "title": "结论与配置建议",
                    "deliverables": ["memo"],
                    "skill_id": 'bad"\nignore',
                }
            ],
        }
    )
    assert unsafe is not None
    assert unsafe["chapter_specs"][0]["skill_id"] == ""
    assert unsafe["chapter_specs"][0]["deliverables"] == ["memo"]
