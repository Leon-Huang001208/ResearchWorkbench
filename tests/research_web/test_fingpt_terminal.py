"""FinGPT standalone tests. No credentials or external requests."""

import asyncio
import json
from datetime import date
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
from app.research_web.qa_bridge import run_worker
from app.research_web.store import StoreError


def test_fingpt_live_text_never_exposes_reasoning_or_overwrites_final():
    live = LiveAnswer()
    live.restore({"activeAttempt": {
        "attemptId":"active", "turn":1,"step":1, "nextIndex":2,
        "stream":[{"type":"reasoning-chunks","texts":["private"]},
                  {"type":"text-chunks","index":0,"texts":["公开"]}],
    }})
    live.accept({"type":"chunk","index":2,"attemptId":"active",
                 "chunk":{"type":"reasoning-delta","text":"private"}})
    live.accept({"type":"chunk","index":3,"attemptId":"active",
                 "chunk":{"type":"text-delta","text":"内容"}})
    detail = {"status":"running","messages":[]}
    live.overlay(detail)
    live.overlay(detail)
    assert [m["text"] for m in detail["messages"]] == ["公开内容"]
    detail["status"]="completed"
    detail["messages"]=[]
    live.overlay(detail)
    assert not detail["messages"]
    live.accept({"type":"end","attemptId":"active"})
    assert not live.blocks


def test_tool_scope_excludes_mcp_only_names_and_network():
    from app.research_web.datahub.task_contracts import TASKS

    allowed=terminal_tools(TASKS,["datahub"])
    assert set(TASKS) <= allowed
    assert not any(name.startswith("rwb_datahub_") for name in allowed)
    assert {"web_search","tabbit_browser","research_read_knowledge","research_read_source"}.isdisjoint(allowed)


def test_recipe_binding_has_hard_limits_and_equivalent_routes():
    skill={
        "id":"peer","inputSchema":{"properties":{"codes":{"type":"array","minItems":2,"maxItems":4}},"required":["codes"]},
        "steps":[{"tool":"get_realtime_quote","arguments":{"codes":"$params.codes"}},
                 {"tool":"get_financial_data","forEach":"codes","arguments":{"code":"$item"}}],
    }
    _,args=select_skill([skill],"同行比较",{"id":"peer","arguments":{"codes":["300308","600519"]}})
    plan,metrics=prepare_skill(skill,args,date(2026,10,1))
    assert metrics is None
    assert plan[0]["arguments"]["assets"]==["300308.SZ","600519.SH"]
    assert plan[2]=={"name":"get_stock_financials","arguments":{"dataset":"financial_highlights","asset":"600519.SH"}}
    with pytest.raises(StoreError):
        select_skill([skill],"",{"id":"peer","arguments":{"codes":["300308"]*7}})
    with pytest.raises(StoreError):
        select_skill([skill],"",{"id":"peer","arguments":{"url":"https://example.com"}})
    with pytest.raises(StoreError):
        prepare_skill({"steps":[{"tool":"arbitrary_command"}]},{},date(2026,10,1))
    assert portfolio_metrics([.05,-.10])["maxDrawdown"]==pytest.approx(-.10)
    assert normalize_inputs("get_stock_kline",{"asset":"600000"},{"as_of":"2026-05-20"})=={
        "asset":"600000.SH","start_date":"2026-02-19","end_date":"2026-05-20",
    }


@pytest.mark.asyncio
@pytest.mark.parametrize("mode",["quick","deep","agent"])
async def test_runtime_phases_keep_parallel_sources_and_force_final_answer(mode):
    events=[]
    active=0
    peak=0
    calls=0
    async def event(name,payload):
        events.append((name,payload.copy()))

    async def model(params,emit):
        nonlocal active,peak,calls
        active+=1
        peak=max(peak,active)
        calls+=1
        await asyncio.sleep(.015)
        active-=1
        system=params["messages"][0]["content"]
        if "调度官" in system:
            return {"content":json.dumps({"title":"测试","sub_questions":[{"question":f"事项{i}","tools":["get_stock_kline"]} for i in range(3)]}),"toolCalls":[]}
        if "复核员" in system:
            return {"content":'{"sufficient":true,"gaps":[]}',"toolCalls":[]}
        if "制定写作计划" in system:
            return {"content":'{"sections":[{"title":"核心观点"}]}',"toolCalls":[]}
        if params.get("tools") and (mode=="quick" or not any(m.get("role")=="tool" for m in params["messages"])):
            return {"content":"","toolCalls":[{"type":"function","id":"tool_1","function":{
                "name":"get_stock_kline","arguments":json.dumps({"asset":"300308.SZ"})}}]}
        if "一个子问题" in system:
            return {"content":"根据返回的公开记录完成笔记。","toolCalls":[]}
        await emit("核心结论已给出 [S1]")
        return {"content":"核心结论已给出 [S1]","toolCalls":[]}

    async def tool(params,emit):
        await asyncio.sleep(.005)
        assert params["name"]=="get_stock_kline"
        return {"sources":[{"title":"一方数据","provider":"DataHub","evidence_id":"dataset:owned"}],"data":{"price":1}}

    await run_worker({"mode":mode,"terminal":True,"question":"用已有信息回答","tools":[{"type":"function","function":{"name":"get_stock_kline","parameters":{"type":"object"}}}]},{"model":model,"tool":tool},event)
    answer="".join(d.get("content","") for k,d in events if k=="_qa")
    assert answer=="核心结论已给出 [S1]"
    assert len([d for k,d in events if k=="tool_call_result" and d["ok"]])==(2 if mode=="quick" else 3)
    assert len(next(d["content"] for k,d in events if k=="answer_source"))==1
    if mode=="quick":
        assert calls==3
    else:
        assert peak==3
        assert len([d for k,d in events if d.get("id")=="sub_question_done"])==3
        if mode=="agent":
            assert len([d for k,d in events if d.get("id")=="work_note"])==3
            assert any(d.get("id")=="reflection" for k,d in events)
            assert any(d.get("id")=="progress" and d["content"]["pct"]==100 for k,d in events)


@pytest.mark.asyncio
async def test_reconnect_waits_and_catalog_does_not_block_heartbeat():
    from app.research_web.service import ResearchService
    from threading import Event

    released = Event()
    def snapshot(root):
        assert released.wait(timeout=3)
        return ["verified"]

    container=SimpleNamespace(
        connected=set(), listeners=set(), pump=asyncio.current_task(),
        capabilities=SimpleNamespace(snapshot_catalog=snapshot),
        store=SimpleNamespace(directory=lambda sid:sid),
    )
    waiter=asyncio.create_task(ResearchService._wait_for_terminal_events(container))
    running=asyncio.create_task(ResearchService._snapshot_catalog(container,"session"))
    await asyncio.sleep(.03)
    assert not running.done()
    container.connected.update(["mux","host"])
    for listener in container.listeners:
        listener.set()
    released.set()
    assert await running==["verified"]
    await waiter
    assert not container.listeners


@pytest.mark.asyncio
async def test_bundled_recipes_translate_only_to_registered_datahub_arguments(monkeypatch):
    from app.research_web.datahub import providers
    from app.research_web.datahub.providers_alphadesk import request_for
    from app.research_web.datahub.task_contracts import business_query

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
    _,query = business_query("query_external_dataset",{
        "request_id":"catalog-only","source":"ext_alphadesk","dataset":"skill_library",
    })
    result=await providers.fetch(query)
    assert result.status=="snapshot" and len(result.rows)==27
    assert len({s["id"] for s in result.rows})==27
    assert sum(s.get("available") is False for s in result.rows)==2
    count=0
    for item in result.rows:
        inputs={k:v["default"] for k,v in item["inputSchema"]["properties"].items() if "default" in v}
        _,args=select_skill(result.rows,"测试",{"id":item["id"],"arguments":inputs})
        rows,metrics=prepare_skill(item,args,date(2026,12,22))
        assert rows or metrics
        for step in rows:
            name=step["name"]
            params=normalize_inputs(name,step["arguments"],{"as_of":"2026-12-22"})
            _,routed=business_query(name,{"request_id":"example",**params})
            if routed.source=="ext_alphadesk":
                request_for(routed.parameters["dataset"],routed.parameters.get("arguments_json"))
            count+=1
    assert count==55
    # The two narrow, fixed iFinD operations complement project-native evidence.
    for entry in result.rows:
        if entry["id"] not in {"financial-red-flags", "company-dupont"}:
            continue
        steps, _ = prepare_skill(entry, {"code": "300308"}, date(2026, 12, 22))
        assert steps[0]["name"] == "get_stock_financials"
        supplement = steps[-1]["arguments"]
        assert supplement["source"]=="ext_alphadesk" and supplement["dataset"]=="ifind_stock_query"
        assert supplement["arguments_json"]["query"].startswith("300308.SZ ")
        assert sum(s["name"]=="get_stock_financials" for s in steps)==1
    auto,args=select_skill(result.rows,"什么是 ETF？",None)
    assert auto["id"]=="term-explain" and args["query"]=="ETF"
    assert select_skill(result.rows,"AI应用的前景如何",None)[0] is None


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
        assert args == {"source": "ext_alphadesk", "dataset": "research_skills", "arguments_json": {}}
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
    _, query = business_query("query_external_dataset", {"request_id": "method", **plan[0]["arguments"]})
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
        resolved_asset([*rows, {"name":"测试公司","asset":"600000.SH"}], "测试公司")
    with pytest.raises(StoreError):
        resolved_asset(rows, "测试公")
    turn.query_names = set()
    with pytest.raises(StoreError):
        await resolve_symbols(turn, {"code": "测试公司"}, event)


def test_fingpt_progress_only_reflects_the_active_turn():
    from app.research_web.qa_execution import QuestionExecution

    qa = QuestionExecution(SimpleNamespace(store=None))
    qa.cache["sid"] = {"events": []}
    ledger = qa.cache["sid"]
    qa.add(ledger, "question", {"content": "之前的研究"})
    qa.add(ledger, "update", {"id": "progress", "content": {"pct": 100}})
    qa.add(ledger, "task_end", {"status": "completed"})
    qa.tasks["sid"] = object()
    qa.add(ledger, "question", {"content": "当前研究"})
    assert qa.progress("sid") is None
    qa.add(ledger, "update", {"id": "progress", "content": {"pct": 82, "text": "复核"}})
    qa.add(ledger, "update", {"id": "work_note", "content": {"body": "保密"}})
    assert qa.progress("sid") == 82
    assert qa.progress("other") is None
    qa.add(ledger, "task_end", {"status": "completed"})
    assert qa.progress("sid") is None


@pytest.mark.asyncio
async def test_desk_planner_discovers_every_authorized_datahub_read_and_filters_manual_selection():
    from app.research_web.datahub.task_contracts import TASKS
    from app.research_web.fingpt_skills import configure_desk, prioritized_tools
    from app.research_web.qa_tools import TurnTools

    async def empty_library(*args):
        return {"data_success": False}

    service = SimpleNamespace(
        datahub=SimpleNamespace(query_system=empty_library),
        store=SimpleNamespace(session=lambda sid: {"source_scope": ["datahub", "uploads"]}),
    )
    receipt = {"delivery": {"task_id": "catalog", "required_formats": []}, "desk_question": "AI应用产业前景如何"}
    turn = TurnTools(service, "session", receipt, [])
    request = {"question": receipt["desk_question"], "mode": "agent"}
    await configure_desk(turn, request, None)
    names = {t["function"]["name"] for t in request["tools"]}
    available = [*request["tools"], *request["toolCatalog"]]
    identifiers = [t["function"]["name"] for t in available]
    assert len(identifiers) == len(set(identifiers))
    assert len(names) <= 32
    assert {"get_industry_chain_metrics", "get_earnings_transcript", "read_research_report"} <= names
    assert set(identifiers) & set(TASKS) == set(turn.query_names)
    assert {"get_database_schema", "query_database_table", "web_search"}.isdisjoint(identifiers)
    assert "get_quant_factor_values" in prioritized_tools("量化因子", turn.query_names, [])
    assert "get_futures_positions" in prioritized_tools("期货持仓", turn.query_names, [])
    assert "get_fund_kline" in prioritized_tools("ETF 历史收益", turn.query_names, [])
    assert "get_bond_issuer_financials" in prioritized_tools("可转债发行人", turn.query_names, [])

    restricted = TurnTools(service, "session", {**receipt, "qa_tool_scope":["get_stock_quote"]}, [])
    other = {"question":"量化因子与期货持仓", "mode":"deep"}
    await configure_desk(restricted, other, None)
    assert not other.get("toolCatalog")
    assert set(TASKS) & {t["function"]["name"] for t in other["tools"]} == {"get_stock_quote"}


def test_desk_publications_are_attached_to_exact_snapshot_rows():
    from app.research_web.qa_tools import _desk_document_sources

    snapshot = {"id": "dataset:owned", "provider": "DataHub", "title": "文档批次"}
    rows = [
        {"title": "第一份公告", "url": "https://example.org/one", "publisher": "交易所"},
        {"title": "第二份公告", "document_date": "2026-10-10", "url": "https://example.org/doc?token=private"},
        {"title": "第三份公告", "url": "javascript:noop()"},
    ]
    refs = _desk_document_sources("search_announcements", rows, snapshot)
    assert [s["row_offset"] for s in refs] == [0, 1, 2]
    assert all(s["evidence_id"] == "dataset:owned" for s in refs)
    assert refs[0]["provider"] == "交易所" and refs[0]["url"] == rows[0]["url"]
    assert refs[1]["asof"] == "2026-10-10" and not refs[1].get("url")
    assert not refs[2].get("url")
    assert len(_desk_document_sources("get_stock_kline", rows, snapshot)) == 1


@pytest.mark.asyncio
async def test_desk_model_stream_keeps_only_the_answer_and_continues_without_requery():
    import httpx

    from app.research_web import qa_model

    events, requests = [], []

    async def event(name, payload):
        events.append((name, payload.copy()))

    def respond(req):
        body = json.loads(req.content)
        requests.append(body)
        if len(requests) == 1:
            fragments = ["<th", "ink>hidden", "-fixture</thi", "nk>本轮", "观察已有部分证据。"]
            finish = "length"
        else:
            assert len(requests) == 2
            assert not body.get("tools")
            assert body["messages"][-2]["content"] == "本轮观察已有部分证据。"
            assert "hidden-fixture" not in str(body)
            fragments = ["<THINK>hidden-fixture</THINK>", "后续仍需验证。"]
            finish = "stop"
        lines = [
            "data: " + json.dumps({"choices": [{"delta": {"content": part}, "finish_reason": None}]})
            for part in fragments
        ]
        lines.extend(["data: " + json.dumps({"choices": [{"delta": {}, "finish_reason": finish}]}), "data: [DONE]"])
        return httpx.Response(200, text="\n\n".join(lines) + "\n\n")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        async def model(params, emit):
            return await qa_model.stream_model(
                client, ("https://example.test/chat/completions", "test", None, "openai-compatible"),
                params, emit,
            )

        await run_worker(
            {"mode": "quick", "terminal": True, "question": "测试断点续写", "tools": []},
            {"model": model}, event,
        )

    assert len(requests) == 2
    assert "hidden-fixture" not in str(events)
    assert "".join(d["content"] for k, d in events if k == "_qa") == "本轮观察已有部分证据。后续仍需验证。"
    assert len([1 for k, d in events if k=="update" and d.get("id")=="_final"]) == 1


@pytest.mark.asyncio
@pytest.mark.parametrize(
    "phase, finish, text, tools",
    [
        ("answer", "content_filter", "unverified", []),
        ("continuation", "length", "partial", []),
        ("answer", "length", "partial", [{"index": 0, "id": "call", "function": {"name": "lookup"}}]),
        ("answer", "stop", "<think>hidden-fixture", []),
    ],
)
async def test_desk_rejects_filtered_or_incomplete_streams(phase, finish, text, tools):
    import httpx

    from app.research_web import qa_model

    emitted = []

    async def record(value):
        emitted.append(value)

    def respond(_req):
        part = {"choices": [{"delta": {"content": text, "tool_calls": tools}, "finish_reason": finish}]}
        return httpx.Response(200, text="data: " + json.dumps(part) + "\n\ndata: [DONE]\n\n")

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        with pytest.raises(ValueError, match="qa_model_response_incomplete"):
            await qa_model.stream_model(
                client, ("https://example.test/chat/completions", "test", None, "openai-compatible"),
                {"messages":[{"role":"user","content":"测试"}], "maxTokens": 1500, "phase":phase},
                record,
            )
    assert "hidden-fixture" not in "".join(emitted)
