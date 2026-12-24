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
async def test_skill_guide_version_contract():
    from mcp.server import MCPServer

    from app.research_web.mcp_facade.harness import HARNESS_TOOL_DEFINITIONS
    from app.research_web.mcp_facade.tools import register_tools

    server = MCPServer("skills")
    register_tools(server, None, None, datahub=object())
    sdk = {tool.name: tool for tool in await server.list_tools()}
    personal = {tool["name"]: tool for tool in HARNESS_TOOL_DEFINITIONS}
    assert "expected_version" in TOOL_ARGUMENTS["get_skill_guide"]
    for name in ("list_skills", "get_skill_guide"):
        assert sdk[name].description == personal[name]["description"]
    for key in ("chain", "task", "tool", "package", "data", "dataset", "readiness"):
        assert key + ":" in sdk["list_skills"].description
    for schema in (sdk["get_skill_guide"].input_schema, personal["get_skill_guide"]["inputSchema"]):
        assert "expected_version" in schema["properties"]
        assert schema["required"] == ["skill_id"]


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
                "version": 1,
                "external_published": True,
                "catalog_visibility": "public",
                "institute_group": "tech",
                "institute_group_name": "大科技（TMT）",
                "skill_scope": "dedicated",
                "skill_scope_label": "大科技（TMT） Agent 专属",
                "metadata": {
                    "required_tools": ["get_stock_financials", "search_announcements"],
                    "dependencies": ["Demo_Pkg>=1.2"],
                    "data_requirements": [
                        {"capability": "financials", "dataset": "annual"},
                        {"capability": "market_bars", "dataset": "daily"},
                    ],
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
                "version": 1,
                "external_published": True,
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
                "version": 1,
                "external_published": True,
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
                "version": 1,
                "external_published": True,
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

        filtered = await backend.list_skills(
            _make_record(),
            query="资本开支 tool:search_announcements package:demo-pkg data:financials "
            "dataset:annual readiness:unverified",
        )
        assert [item["id"] for item in filtered["skills"]] == ["tech-capex-cycle"]
        for query in (
            "tool:search",
            "package:demo",
            "data:financials dataset:daily",
            "dataset:",
            "readiness:available",
            "readiness:verified",
            "package:",
            "package:demo-pkg>=1",
            "tool:search_announcements tool:not_present",
            "dataset:daily data:financials",
        ):
            assert (await backend.list_skills(_make_record(), query=query))["total"] == 0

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

        for key in ("external_published", "catalog_visibility", "version"):
            original = fake_capabilities["items"][0].pop(key)
            fake_detail.pop(key)
            assert (await backend.list_skills(_make_record()))["total"] == 1
            with pytest.raises(ReadError, match="skill_not_found"):
                await backend.get_skill_guide(_make_record(), "tech-capex-cycle")
            fake_capabilities["items"][0][key] = fake_detail[key] = original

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


@pytest.mark.asyncio
async def test_published_catalog_external_discovery(tmp_path, monkeypatch):
    import json

    from fastapi import FastAPI
    from fastapi.responses import JSONResponse

    from app.research_web.capabilities.catalog import CapabilityCatalog
    from app.research_web.capabilities.models import CapabilityError
    from app.research_web.capabilities.packages import encode_file
    from app.research_web.capabilities.routes import router
    from app.research_web.capabilities.seeds import builtin_initial_status, seed_packages
    from app.research_web.mcp_facade.config import MATERIAL_BYTES
    from app.research_web.mcp_facade.harness import HarnessMCP
    from app.research_web.multiuser.accounts import AccountStore
    from app.research_web.plugins.service import PluginService

    catalog = object.__new__(CapabilityCatalog)
    rows = {}
    catalog.data = {"items": rows}
    for cid, spec in seed_packages():
        record = {**spec, "native_name": cid, "bindings": []}
        rows[cid] = {
            "id": cid,
            "kind": spec["kind"],
            "source": "builtin",
            "version": 2,
            "versions": {"2": record},
            "status": builtin_initial_status(cid),
            "draft": {"instructions": "SECRET DRAFT", "files": []},
            "has_draft": True,
            "updated_at": 1,
        }
    cid = "tech-capex-cycle"
    active = rows[cid]["versions"]["2"]
    active["metadata"] = {
        **active["metadata"],
        "dependencies": ["rwb-test-missing-package-3000==1"],
        "required_tools": ["no-such-tool"],
    }
    text = "全文" * 6500
    active["files"] = [encode_file("references/check.md", text.encode())]
    plugins = PluginService(tmp_path, catalog)
    digest = "a" * 64
    binding = {"id": cid, "version": 2}
    package = {
        "state": "enabled",
        "permissions": [],
        "review": {"digest": digest, "permissions": []},
        "bindings": {"skill:test": binding},
        "draft_bindings": {"skill:test": cid},
    }
    plugins.data["versions"][digest] = package
    monkeypatch.setattr(
        plugins, "_archive", lambda key: {"components": [{"kind": "skill", "key": "test"}]}
    )
    monkeypatch.setattr(plugins, "_draft", lambda package, component: active)
    active.update(catalog._draft(active))
    app = FastAPI()
    app.include_router(router)
    app.state.research = SimpleNamespace(
        capabilities=catalog,
        store=SimpleNamespace(root=tmp_path),
        datahub=SimpleNamespace(catalog=lambda: {"sources": [], "bindings": []}),
        plugins=plugins,
    )

    @app.exception_handler(CapabilityError)
    async def handle_error(request, exc):
        return JSONResponse({"error": {"code": exc.code}}, status_code=exc.status)

    class Pool:
        async def backend_for_readonly(self, user_id):
            assert user_id == "user-1"
            return SimpleNamespace(url="http://offline.invalid", key="")

    account = _make_record()
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), trust_env=False) as client:
        backend = DataHubBackend(Pool(), client)
        all_skills = await backend.list_skills(account)
        assert len({x["id"] for x in all_skills["skills"]}) == all_skills["total"] > 120
        assert "instructions" not in str(all_skills)
        harness = HarnessMCP(
            AccountStore(tmp_path / "accounts"), Pool(), client, origin="http://offline.invalid"
        )
        rpc = await harness._dispatch_one(
            account,
            {
                "jsonrpc": "2.0",
                "id": 1,
                "method": "tools/call",
                "params": {"name": "list_skills", "arguments": {}},
            },
        )
        assert rpc["result"]["structuredContent"] == all_skills
        assert json.loads(rpc["result"]["content"][0]["text"]) == all_skills
        assert len(JSONResponse(rpc).body) < MATERIAL_BYTES
        result = await backend.list_skills(account, query="chain:算力链 task:资本开支")
        assert [x["id"] for x in result["skills"]] == [cid]
        assert (await backend.list_skills(account, query="industry:农林牧渔 method:行业周期"))[
            "total"
        ] == 1
        assert (await backend.list_skills(account, query="chain:算力链 industry:农林牧渔"))[
            "total"
        ] == 0
        blocked = await harness._dispatch_one(
            account,
            {
                "jsonrpc": "2.0",
                "id": 2,
                "method": "tools/call",
                "params": {
                    "name": "list_skills",
                    "arguments": {
                        "query": "chain:算力链 readiness:unavailable package:rwb-test-missing-package-3000"
                    },
                },
            },
        )
        assert blocked["result"]["structuredContent"] == result
        assert (await backend.list_skills(account, query="chain:算力链 readiness:available"))[
            "total"
        ] == 0
        skill = result["skills"][0]
        assert skill["source"] == "builtin" and skill["version"] == 2
        assert skill["readiness"]["admitted"] is False
        assert {m["code"] for m in skill["readiness"]["missing"]} >= {
            "tool_missing",
            "dependency_missing",
        }

        async def read_version(version):
            reply = await harness._dispatch_one(
                account,
                {
                    "jsonrpc": "2.0",
                    "id": 9,
                    "method": "tools/call",
                    "params": {
                        "name": "get_skill_guide",
                        "arguments": {
                            "skill_id": cid,
                            "expected_version": version,
                            "include_references": True,
                        },
                    },
                },
            )
            return reply["result"]

        stale = await read_version(skill["version"] - 1)
        assert stale["isError"] and "structuredContent" not in stale
        assert json.loads(stale["content"][0]["text"])["error"]["code"] == "skill_version_conflict"
        assert text not in str(stale)
        assert active["instructions"] not in str(stale)
        with pytest.raises(ReadError, match="access_denied"):
            await backend.get_skill_guide(_make_record(configured=False), cid, expected_version=1)
        current = await read_version(skill["version"])
        assert current["structuredContent"]["reference_contents"]["references/check.md"] == text
        for bad in (True, 0, -1, "2", 2.0):
            assert (await read_version(bad))["isError"]
        guide = await backend.get_skill_guide(account, cid)
        assert guide["instructions"] == active["instructions"]
        assert guide["references"] == ["references/check.md"] and "reference_contents" not in guide
        guide = await backend.get_skill_guide(account, cid, include_references=True)
        assert guide["reference_contents"] == {"references/check.md": text}
        active["files"] = []
        rows[cid]["draft"]["files"] = [encode_file("references/draft.md", b"SECRET DRAFT")]
        assert (await backend.get_skill_guide(account, cid, include_references=True))[
            "references"
        ] == []
        with pytest.raises(ReadError, match="access_denied"):
            await backend.get_skill_guide(_make_record(configured=False), cid)
        binding["version"] = 1
        assert plugins.capability_authorized(cid)
        assert (await backend.list_skills(account, query=cid))["total"] == 0
        with pytest.raises(ReadError, match="skill_not_found"):
            await backend.get_skill_guide(account, cid, include_references=True)
        hidden = await read_version(1)
        assert json.loads(hidden["content"][0]["text"])["error"]["code"] == "skill_not_found"
        binding["version"] = 2
        plugins.data["pending"] = {"action": "disable", "digest": digest}
        assert not plugins.discovery_authorized(cid, 2)
        plugins.data["pending"] = None
        package["bindings"].clear()
        assert not plugins.discovery_authorized(cid, 2)
        package["bindings"]["skill:test"] = binding
        package["state"] = "disabled"
        for state in ("enabled", "disabled"):
            rows[cid]["status"] = state
            assert (await backend.list_skills(account, query=cid))["total"] == 0
            with pytest.raises(ReadError, match="skill_not_found"):
                await backend.get_skill_guide(account, cid)
            package["state"] = "enabled"
        with pytest.raises(ReadError, match="skill_not_found"):
            await backend.get_skill_guide(account, "daily-market-brief")
