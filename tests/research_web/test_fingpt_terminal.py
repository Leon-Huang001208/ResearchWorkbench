"""FinGPT standalone tests. No credentials or external requests."""

import asyncio
import json
from datetime import date
from pathlib import Path
from types import SimpleNamespace

import pytest

from app.research_web.fingpt_live import LiveAnswer
from app.research_web.fingpt_skills import (
    normalize_inputs,
    portfolio_metrics,
    prepare_skill,
    select_skill,
)
from app.research_web.fingpt_terminal import terminal_tools
from app.research_web.store import StoreError


def test_fingpt_live_text_never_exposes_reasoning_or_overwrites_final():
    live = LiveAnswer()
    live.restore(
        {
            "activeAttempt": {
                "attemptId": "active",
                "turn": 1,
                "step": 1,
                "nextIndex": 2,
                "stream": [
                    {"type": "reasoning-chunks", "texts": ["private"]},
                    {"type": "text-chunks", "index": 0, "texts": ["公开"]},
                ],
            }
        }
    )
    live.accept(
        {
            "type": "chunk",
            "index": 2,
            "attemptId": "active",
            "chunk": {"type": "reasoning-delta", "text": "private"},
        }
    )
    live.accept(
        {
            "type": "chunk",
            "index": 3,
            "attemptId": "active",
            "chunk": {"type": "text-delta", "text": "内容"},
        }
    )
    detail = {"status": "running", "messages": []}
    live.overlay(detail)
    live.overlay(detail)
    assert [m["text"] for m in detail["messages"]] == ["公开内容"]
    detail["status"] = "completed"
    detail["messages"] = []
    live.overlay(detail)
    assert not detail["messages"]
    live.accept({"type": "end", "attemptId": "active"})
    assert not live.blocks


def test_tool_scope_excludes_mcp_only_names_and_network():
    from app.research_web.datahub.task_contracts import TASKS

    allowed = terminal_tools(TASKS, ["datahub"])
    assert set(TASKS) <= allowed
    assert not any(name.startswith("rwb_datahub_") for name in allowed)
    assert {
        "web_search",
        "tabbit_browser",
        "research_read_knowledge",
        "research_read_source",
    }.isdisjoint(allowed)


def test_macro_cycle_matches_only_one_supported_region():
    catalog = Path(__file__).parents[2] / "app/research_web/datahub/alphadesk_recipes.json"
    rows = json.loads(catalog.read_text(encoding="utf-8"))
    for region, country in [
        ("德国", "de"),
        ("英国", "uk"),
        ("欧元区", "eu"),
        ("中国香港", "hk"),
        ("美国", "us"),
        ("中国", "cn"),
    ]:
        skill, args = select_skill(rows, f"分析{region}宏观周期", None)
        assert args == {"country": country}
        plan, _ = prepare_skill(skill, args, date(2026, 12, 22))
        inputs = plan[0]["arguments"]
        if country in {"cn", "us"}:
            assert inputs["series"].startswith(country + "_")
        else:
            assert inputs["arguments_json"] == args
    for region in ("日本", "德国和英国", "中美", "全球", "", "中国与日本"):
        assert select_skill(rows, f"分析{region}宏观周期", None) == (None, {})


def test_recipe_binding_has_hard_limits_and_equivalent_routes():
    skill = {
        "id": "peer",
        "inputSchema": {
            "properties": {"codes": {"type": "array", "minItems": 2, "maxItems": 4}},
            "required": ["codes"],
        },
        "steps": [
            {"tool": "get_realtime_quote", "arguments": {"codes": "$params.codes"}},
            {"tool": "get_financial_data", "forEach": "codes", "arguments": {"code": "$item"}},
        ],
    }
    _, args = select_skill(
        [skill], "同行比较", {"id": "peer", "arguments": {"codes": ["300308", "600519"]}}
    )
    plan, metrics = prepare_skill(skill, args, date(2026, 10, 1))
    assert metrics is None
    assert plan[0]["arguments"]["assets"] == ["300308.SZ", "600519.SH"]
    assert plan[2] == {
        "name": "get_stock_financials",
        "arguments": {"dataset": "financial_highlights", "asset": "600519.SH"},
    }
    codes = ["920185", "900901", "920185.SH", "830799"]
    expected = ["920185.BJ", "900901.SH", "920185.SH", "830799.BJ"]
    routed, _ = prepare_skill(skill, {"codes": codes}, date(2026, 10, 1))
    assert routed[0]["arguments"]["assets"] == expected
    assert [row["arguments"]["asset"] for row in routed[1:]] == expected
    with pytest.raises(StoreError):
        select_skill([skill], "", {"id": "peer", "arguments": {"codes": ["300308"] * 7}})
    with pytest.raises(StoreError):
        select_skill([skill], "", {"id": "peer", "arguments": {"url": "https://example.com"}})
    with pytest.raises(StoreError):
        prepare_skill({"steps": [{"tool": "arbitrary_command"}]}, {}, date(2026, 10, 1))
    assert portfolio_metrics([0.05, -0.10])["maxDrawdown"] == pytest.approx(-0.10)
    assert normalize_inputs("get_stock_kline", {"asset": "600000"}, {"as_of": "2026-05-20"}) == {
        "asset": "600000.SH",
        "start_date": "2026-02-19",
        "end_date": "2026-05-20",
    }


@pytest.mark.asyncio
async def test_reconnect_waits_and_catalog_does_not_block_heartbeat():
    from threading import Event

    from app.research_web.service import ResearchService

    released = Event()

    def snapshot(root):
        assert released.wait(timeout=3)
        return ["verified"]

    container = SimpleNamespace(
        connected=set(),
        listeners=set(),
        pump=asyncio.current_task(),
        capabilities=SimpleNamespace(snapshot_catalog=snapshot),
        store=SimpleNamespace(directory=lambda sid: sid),
    )
    waiter = asyncio.create_task(ResearchService._wait_for_terminal_events(container))
    running = asyncio.create_task(ResearchService._snapshot_catalog(container, "session"))
    await asyncio.sleep(0.03)
    assert not running.done()
    container.connected.update(["mux", "host"])
    for listener in container.listeners:
        listener.set()
    released.set()
    assert await running == ["verified"]
    await waiter
    assert not container.listeners


@pytest.mark.asyncio
async def test_bundled_recipes_translate_only_to_registered_datahub_arguments(monkeypatch):
    from app.research_web.datahub import providers
    from app.research_web.datahub.providers_alphadesk import request_for
    from app.research_web.datahub.task_contracts import business_query

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    _, query = business_query(
        "query_external_dataset",
        {
            "request_id": "catalog-only",
            "source": "ext_alphadesk",
            "dataset": "skill_library",
        },
    )
    result = await providers.fetch(query)
    assert result.status == "snapshot" and len(result.rows) == 27
    assert len({s["id"] for s in result.rows}) == 27
    assert sum(s.get("available") is False for s in result.rows) == 2
    count = 0
    for item in result.rows:
        inputs = {
            k: v["default"] for k, v in item["inputSchema"]["properties"].items() if "default" in v
        }
        _, args = select_skill(result.rows, "测试", {"id": item["id"], "arguments": inputs})
        rows, metrics = prepare_skill(item, args, date(2026, 12, 22))
        assert rows or metrics
        for step in rows:
            name = step["name"]
            params = normalize_inputs(name, step["arguments"], {"as_of": "2026-12-22"})
            _, routed = business_query(name, {"request_id": "example", **params})
            if routed.source == "ext_alphadesk":
                request_for(routed.parameters["dataset"], routed.parameters.get("arguments_json"))
            count += 1
    assert count == 55
    # The two narrow, fixed iFinD operations complement project-native evidence.
    for entry in result.rows:
        if entry["id"] not in {"financial-red-flags", "company-dupont"}:
            continue
        steps, _ = prepare_skill(entry, {"code": "300308"}, date(2026, 12, 22))
        assert steps[0]["name"] == "get_stock_financials"
        supplement = steps[-1]["arguments"]
        assert (
            supplement["source"] == "ext_alphadesk" and supplement["dataset"] == "ifind_stock_query"
        )
        assert supplement["arguments_json"]["query"].startswith("300308.SZ ")
        assert sum(s["name"] == "get_stock_financials" for s in steps) == 1
    auto, args = select_skill(result.rows, "什么是 ETF？", None)
    assert auto["id"] == "term-explain" and args["query"] == "ETF"
    assert select_skill(result.rows, "AI应用的前景如何", None)[0] is None


@pytest.mark.asyncio
async def test_strategy_directory_uses_imported_metadata_but_only_bound_tools(monkeypatch):
    from app.research_web.datahub import providers
    from app.research_web.datahub.providers_alphadesk import project
    from app.research_web.datahub.task_contracts import business_query
    from app.research_web.fingpt_skills import catalog

    entries = [
        {
            "id": f"ext_{i:024x}",
            "name": f"策略 {i}",
            "execution": "method-reference",
            "available": True,
            "nativeExecution": False,
            "instructions": "do not trust",
            "steps": [{"tool": "anything"}],
        }
        for i in range(423)
    ]
    extra = [{**entries[0], "id": "ext_unsafe"}, {**entries[0], "nativeExecution": True}]
    rows = project("research_skills", {"skills": [*extra, *entries, entries[-1]]})
    assert len(rows) == len(entries)
    assert "do not trust" not in json.dumps(rows)
    assert "anything" not in json.dumps(rows)

    async def query_system(scope, name, args):
        assert scope == "intel" and name == "query_external_dataset"
        assert args == {
            "source": "ext_alphadesk",
            "dataset": "research_skills",
            "arguments_json": {},
        }
        return {"data_success": True, "dataset_id": "catalog"}

    hub = SimpleNamespace(
        query_system=query_system, snapshots=SimpleNamespace(read=lambda *a: json.dumps(rows))
    )
    recipes = await catalog(hub, methods=True)
    recipe, args = select_skill(
        recipes, "不要发出问题原文", {"id": entries[-1]["id"], "arguments": {"codes": ["300308"]}}
    )
    plan, _ = prepare_skill(recipe, args, date(2026, 12, 22))
    assert plan[0]["arguments"]["arguments_json"] == {"id": entries[-1]["id"]}
    assert plan[1]["name"] == "get_stock_quote"
    assert plan[1]["arguments"]["assets"] == ["300308.SZ"]
    _, query = business_query(
        "query_external_dataset", {"request_id": "method", **plan[0]["arguments"]}
    )
    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    result = await providers.fetch(query)
    assert not result.rows and "data_source_unavailable" in result.limitations


@pytest.mark.asyncio
async def test_fingpt_resolves_company_names_once_and_rejects_ambiguous_rows():
    from app.research_web.fingpt_skills import resolve_symbols, resolved_asset

    messages = []
    rows = [{"name": "测试公司", "asset_id": "300308.SZ"}]

    async def call(params, emit):
        assert params["name"] == "search_assets"
        assert params["arguments"]["query"] == "测试公司"
        return {"data": {"items": rows}}

    async def event(kind, data):
        messages.append((kind, data))

    turn = SimpleNamespace(call=call, query_names={"search_assets"})
    answer = await resolve_symbols(turn, {"codes": ["测试公司", "测试公司", "600000"]}, event)
    assert answer == {"codes": ["300308.SZ", "300308.SZ", "600000"]}
    assert [m[0] for m in messages] == ["tool_call", "tool_call_result"]
    assert messages[-1][1]["ok"] is True
    with pytest.raises(StoreError):
        resolved_asset([*rows, {"name": "测试公司", "asset": "600000.SH"}], "测试公司")
    with pytest.raises(StoreError):
        resolved_asset(rows, "测试公")
    turn.query_names = set()
    with pytest.raises(StoreError):
        await resolve_symbols(turn, {"code": "测试公司"}, event)


def test_alphadesk_backup_contracts_reject_wrong_security_units_and_empty_evidence():
    from app.research_web.datahub.alphadesk_fallback import backup_request, project_backup
    from app.research_web.datahub.providers import ProviderError

    with pytest.raises(ProviderError):
        backup_request("backup_stock_quote", {"codes": ["600000.SZ"]})
    with pytest.raises(ProviderError):
        backup_request("backup_news", {"query": "https://example.test", "limit": 5})
    with pytest.raises(ProviderError):
        backup_request("backup_cn_macro", {"url": "https://example.test"})
    source = {"provider": "测试来源", "title": "日 K 线"}
    record = {
        "data": {
            "series": {
                "cpi": {"name": "CPI 同比", "unit": "指数", "data": [["2024-05-01", 101]]},
                "pmi": {"name": "制造业 PMI", "unit": "", "data": [["2024-05-01", None]]},
            }
        },
        "sources": [source],
    }
    assert project_backup("backup_cn_macro", record, {}) == []
    record["data"] = {
        "code": "600000.SH",
        "columns": ["date", "open", "high", "low", "close", "volume"],
        "rows": [["20240501", 2, 2, 2, 2, 5]],
    }
    assert not project_backup("backup_stock_kline", record, {"code": "600000.SH"})
    source["title"] = "日 K 线（前复权）"
    assert project_backup("backup_stock_kline", record, {"code": "600000.SH"})
    assert not project_backup("backup_stock_kline", record, {"code": "600001.SH"})
    assert not project_backup(
        "backup_reports", {"data": {"matched": 0, "rows": []}, "sources": [source]}, {}
    )


def test_desk_stock_contracts_and_market_dates():
    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo

    from app.research_web.datahub.task_contracts import business_query

    yesterday = datetime.now(ZoneInfo("Asia/Shanghai")).date() - timedelta(days=1)
    for tool in ("get_stock_kline", "get_stock_flow_margin"):
        args = normalize_inputs(tool, {"asset": "300124"})
        assert args.get("end_date") == str(yesterday)
        business_query(tool, {**args, "request_id": "covered"})
    assert normalize_inputs("get_stock_quote", {"asset": "002747"}) == {"assets": ["002747.SZ"]}
    assert normalize_inputs(
        "get_stock_kline", {"asset": "300124", "view": "tencent_qfq_recent"}
    ) == {"asset": "300124.SZ", "view": "tencent_qfq_recent"}


def test_desk_index_quote_preserves_target_and_window():
    from app.research_web.datahub.task_contracts import business_query

    def route(**inputs):
        args = normalize_inputs("get_index_quote", inputs)
        return business_query("get_index_quote", {**args, "request_id": "index-test"})[1]

    assert route(index=" 000300.sh ").parameters["index"] == "000300.SH"
    assert route(windcode="399001.sz").parameters["index"] == "399001.SZ"
    assert route(assets=["000300.sh", "399001.SZ"]).parameters["assets"] == [
        "000300.SH",
        "399001.SZ",
    ]
    assert route(index_set="core-v1").parameters["index_set"] == "core-v1"
    assert route(index="000300.sh", begin="0930", end="1130").capability == "market_intraday"
    for invalid in ({"index": "000300"}, {"index": "000300.sh", "index_set": "core-v1"}, {}):
        with pytest.raises(ValueError):
            route(**invalid)
    for mixed in (
        {"assets": ["000300.SH"]},
        {"index_set": "core-v1"},
        {"index": "000300.SH", "fields": ["close"]},
    ):
        with pytest.raises(StoreError, match="指数分时"):
            route(**mixed, begin="0930", end="1130")


@pytest.mark.asyncio
async def test_harness_permissions_local_routes_and_company_units():
    import httpx

    from app.research_web.datahub.alphadesk_fallback import company_periods
    from app.research_web.datahub.harness_reader import ALLOWED, _rpc
    from app.research_web.datahub.local_finance import local_parameters
    from app.research_web.datahub.providers import ProviderError
    from app.research_web.datahub.providers_alphadesk import request_for

    assert {"get_stock_financials", "get_stock_consensus", "search_research_reports"} <= ALLOWED
    assert not ALLOWED.intersection(
        {"query_database_table", "query_external_dataset", "apply_report_edit"}
    )
    with pytest.raises(ProviderError):
        local_parameters(
            "ifind_stock", json.dumps({"tool": "get_stock_financials", "params": {"url": "test"}})
        )
    with pytest.raises(ProviderError):
        request_for("desk_reports", json.dumps({"q": "AI", "url": "https://example.test/"}))
    with pytest.raises(ProviderError):
        request_for("desk_fund", json.dumps({"fund": "../orders"}))
    period = company_periods(
        [
            {
                "SECURITY_CODE": "688111",
                "REPORTDATE": "2025-09-30",
                "TOTAL_OPERATE_INCOME": 120000000,
                "PARENT_NETPROFIT": 2000,
            },
            {
                "SECURITY_CODE": "688111",
                "REPORTDATE": "2024-09-30",
                "TOTAL_OPERATE_INCOME": 100000000,
                "PARENT_NETPROFIT": -2000,
            },
        ],
        "688111.SH",
    )[0]
    assert period["营收(亿元)"] == 1.2 and period["营收同比(%)"] == 20.0
    assert "归母净利润同比(%)" not in period

    def reply(req):
        return httpx.Response(
            200,
            json={
                "id": json.loads(req.content)["id"],
                "result": {
                    "isError": False,
                    "structuredContent": {"value": "fixture-secret"},
                },
            },
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        with pytest.raises(ProviderError, match="invalid_response"):
            await _rpc(client, "https://example.test/harness", "fixture-secret", "tools/call", {})


@pytest.mark.asyncio
async def test_desk_wiki_projects_selected_corpus_only(tmp_path, monkeypatch):
    from app.research_web.datahub import desk_wiki
    from app.research_web.datahub.providers import ProviderError
    from app.research_web.datahub.providers_alphadesk import _text
    from app.research_web.datahub.task_contracts import business_query

    monkeypatch.delenv("RWB_DEV_PREVIEW_PRIVATE_ORIGIN", raising=False)
    monkeypatch.delenv("RESEARCH_WEB_PRIVATE_ORIGIN", raising=False)
    monkeypatch.setenv("RWB_DEV_PREVIEW_HOME", str(tmp_path))
    f = tmp_path / "run/fingpt-wiki.json"
    f.parent.mkdir()
    f.write_text(json.dumps({"space": "1234567890123", "nodes": {"样本研究员": "testNode01"}}))
    f.chmod(0o600)
    calls = []

    async def respond(*args):
        calls.append(args)
        if args[0] == "docs":
            assert "testPart01" in args
            return {"document": {"content": "### 一段\n现金流与资本支出。", "revision_id": 3}}
        if args[-1] == "testNode01":
            return {"nodes": [{"node_token": "testChapter01", "title": "著作", "has_child": True}]}
        return {"nodes": [{"node_token": "testPart01", "title": "著作 · 第一部分"}]}

    monkeypatch.setattr(desk_wiki, "_cli", respond)

    def query(params):
        return business_query(
            "query_external_dataset",
            {
                "source": "ext_alphadesk",
                "dataset": "desk_wiki",
                "request_id": "wiki",
                "arguments_json": params,
            },
        )[1]

    result = await desk_wiki.wiki_result(query({"person": "样本研究员", "q": "现金流"}), _text)
    assert result.rows[0]["revision"] == 3 and "现金流" in result.rows[0]["content"]
    assert b"testPart01" not in result.raw[0]
    with pytest.raises(ProviderError):
        await desk_wiki.wiki_result(query({"node_token": "arbitrary"}), _text)
    assert len(calls) == 3


def test_index_snapshots_do_not_replace_named_baskets():
    from app.research_web.datahub import alphadesk_fallback as fallback

    for basket in ("core-v1", "terminal-v2", "global-v1", "global-extended-v1"):
        assert fallback.index_candidates({"index_set": basket}) == []
    assert fallback.index_candidates({"index": "000001.SH", "begin": "20261201"}) == []
    assert fallback.index_candidates({"index": "000001.SH", "end": "20261201"}) == []
    assert [key for key, _ in fallback.index_candidates({"index": "000001.SH"})] == [
        "backup_index_sector",
        "ifind_index",
    ]
