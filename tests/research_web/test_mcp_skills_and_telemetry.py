"""Unit tests for Inbound MCP skill discovery tools and DataHub tool telemetry/bindings."""

from types import SimpleNamespace

import httpx
import pytest

from app.research_web.capabilities.tools import tool_catalog
from app.research_web.mcp_facade.backend import DataHubBackend, ReadError
from app.research_web.mcp_facade.models import CONFIGURED_DATA_SCOPE, SCOPE
from app.research_web.mcp_facade.tools import CONFIGURED_TOOL_ARGUMENTS, TOOL_ARGUMENTS


def _make_record(*, configured: bool = True):
    scopes = (SCOPE, CONFIGURED_DATA_SCOPE) if configured else (SCOPE,)
    return SimpleNamespace(
        user_id="user-1", grant_id="00000000-0000-0000-0000-000000000001", scopes=scopes
    )


def test_mcp_skill_tools_registered_under_configured_scope():
    assert "list_skills" in CONFIGURED_TOOL_ARGUMENTS
    assert "get_skill_guide" in CONFIGURED_TOOL_ARGUMENTS
    assert "list_skills" in TOOL_ARGUMENTS
    assert "get_skill_guide" in TOOL_ARGUMENTS


@pytest.mark.asyncio
async def test_mcp_list_skills_and_get_skill_guide_filter_enabled_public_only():
    fake_capabilities = {
        "items": [
            {
                "id": "tech-capex-cycle",
                "name": "科技周期与资本开支跟踪",
                "description": "跟踪资本开支周期",
                "kind": "skill",
                "enabled": True,
                "builtin": True,
                "catalog_visibility": "public",
                "institute_group": "tech",
                "institute_group_name": "大科技（TMT）",
                "skill_scope": "dedicated",
                "skill_scope_label": "大科技（TMT） Agent 专属",
                "metadata": {
                    "required_tools": ["get_stock_financials", "search_announcements"],
                    "inputs": [
                        {"name": "question", "label": "研究问题", "type": "text", "required": True}
                    ],
                },
            },
            {
                "id": "warren-buffett-perspective",
                "name": "沃伦·巴菲特（Warren Buffett）",
                "description": "安全边际视角",
                "kind": "skill",
                "enabled": True,
                "builtin": True,
                "catalog_visibility": "public",
                "institute_group": "investors_global",
                "institute_group_name": "买方大师视角库",
                "skill_scope": "shared",
                "skill_scope_label": "跨 Agent 审视视角",
                "metadata": {"required_tools": ["get_stock_financials"], "inputs": []},
            },
            {
                "id": "daily-market-brief",
                "name": "内部隐藏技能",
                "description": "internal",
                "kind": "skill",
                "enabled": True,
                "builtin": True,
                "catalog_visibility": "internal",
                "institute_group": "strategy",
                "metadata": {},
            },
            {
                "id": "disabled-skill",
                "name": "停用技能",
                "description": "disabled",
                "kind": "skill",
                "enabled": False,
                "builtin": False,
                "catalog_visibility": "public",
                "institute_group": "common",
                "metadata": {},
            },
        ]
    }
    fake_detail = {
        **fake_capabilities["items"][0],
        "current_version": {
            "instructions": "# 科技周期与资本开支跟踪\n\n核心步骤",
            "files": [{"path": "references/check.md", "content": "核查清单正文"}],
        },
    }

    class Pool:
        async def backend_for_readonly(self, user_id):
            return SimpleNamespace(url="http://synthetic.invalid", key="")

    async def respond(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/api/research/capabilities":
            return httpx.Response(200, json=fake_capabilities)
        if request.url.path == "/api/research/capabilities/tech-capex-cycle":
            return httpx.Response(200, json=fake_detail)
        if request.url.path == "/api/research/capabilities/disabled-skill":
            return httpx.Response(200, json=fake_capabilities["items"][3])
        return httpx.Response(404, json={"error": {"code": "not_found"}})

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond), trust_env=False) as client:
        backend = DataHubBackend(Pool(), client)
        listed = await backend.list_skills(_make_record())
        assert listed["total"] == 2
        assert {item["id"] for item in listed["skills"]} == {
            "tech-capex-cycle",
            "warren-buffett-perspective",
        }

        investors_only = await backend.list_skills(_make_record(), institute_group="investors")
        assert [item["id"] for item in investors_only["skills"]] == ["warren-buffett-perspective"]

        guide = await backend.get_skill_guide(
            _make_record(), "tech-capex-cycle", include_references=True
        )
        assert guide["id"] == "tech-capex-cycle"
        assert "核心步骤" in guide["instructions"]
        assert guide["references"] == ["references/check.md"]
        assert guide["reference_contents"]["references/check.md"] == "核查清单正文"

        with pytest.raises(ReadError, match="skill_not_found"):
            await backend.get_skill_guide(_make_record(), "disabled-skill")

        with pytest.raises(ReadError, match="invalid_skill_id"):
            await backend.get_skill_guide(_make_record(), "../etc/passwd")

        with pytest.raises(ReadError, match="access_denied"):
            await backend.list_skills(_make_record(configured=False))


def test_tool_catalog_includes_priority_ordered_source_bindings_and_last_run():
    sample_telemetry = {
        "get_stock_quote": {
            "tool_name": "get_stock_quote",
            "last_source": "akshare",
            "last_status": "ok",
            "last_latency_ms": 142,
            "last_cache_hit": False,
            "last_row_count": 1,
            "last_at": "2026-12-07T08:00:00+00:00",
            "last_error_code": "",
        }
    }
    catalog = tool_catalog(tool_telemetry=sample_telemetry)
    quote = next(item for item in catalog["items"] if item["id"] == "get_stock_quote")
    assert quote["last_run"]["last_source"] == "akshare"
    assert quote["last_run"]["last_latency_ms"] == 142
    bindings = quote["source_bindings"]
    assert len(bindings) >= 1
    priorities = [b["priority"] for b in bindings]
    assert priorities == sorted(priorities)
    assert sum(1 for b in bindings if b["is_primary"]) <= 1
