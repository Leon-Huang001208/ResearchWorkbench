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


def test_macro_cycle_matches_only_one_supported_region():
    catalog = Path(__file__).parents[2] / "app/research_web/datahub/alphadesk_recipes.json"
    rows = json.loads(catalog.read_text(encoding="utf-8"))
    for region, country in [("德国", "de"), ("英国", "uk"), ("欧元区", "eu"), ("中国香港", "hk"), ("美国", "us"), ("中国", "cn")]:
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
    codes = ["920185", "900901", "920185.SH", "830799"]
    expected = ["920185.BJ", "900901.SH", "920185.SH", "830799.BJ"]
    routed, _ = prepare_skill(skill, {"codes": codes}, date(2026, 10, 1))
    assert routed[0]["arguments"]["assets"] == expected
    assert [row["arguments"]["asset"] for row in routed[1:]] == expected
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
    from threading import Event

    from app.research_web.service import ResearchService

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
    quote = available[identifiers.index("get_index_quote")]["function"]
    assert "index_set=core-v1" in quote["description"] and "四选一" in quote["description"]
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


@pytest.mark.asyncio
async def test_macro_outlook_without_sources_retries_text_only_after_empty_length_stop():
    import httpx

    from app.research_web import qa_model

    calls, events = [], []

    def respond(req):
        body = json.loads(req.content)
        calls.append(body)
        assert not body.get("tools")
        assert "hidden-fixture" not in str(body)
        if len(calls) == 1:
            text, reason = "<think>hidden-fixture", "length"
        else:
            text, reason = "证据不足。若需求与价格同步企稳，可验证复苏情景。", "stop"
        frame = {"choices": [{"delta": {"content": text}, "finish_reason": reason}]}
        return httpx.Response(200, text="data: " + json.dumps(frame) + "\n\ndata: [DONE]\n\n")

    async def event(kind, data):
        events.append((kind, data))

    async with httpx.AsyncClient(transport=httpx.MockTransport(respond)) as client:
        async def model(params, emit):
            return await qa_model.stream_model(
                client, ("https://example.test/chat/completions", "test", None, "openai-compatible"),
                params, emit,
            )

        await run_worker({"mode": "quick", "terminal": True, "question": "写一个明年的宏观展望", "tools": []},
                         {"model": model}, event)
    assert len(calls) == 2 and calls[-1]["max_tokens"] == 8192
    assert "hidden-fixture" not in str(events)
    assert next(d["content"] for k, d in events if k == "answer_source") == []
    assert "".join(d["content"] for k, d in events if k == "_qa").endswith("复苏情景。")


@pytest.mark.asyncio
async def test_busy_macro_uses_one_authorized_backup_with_four_distinct_citations(tmp_path, monkeypatch):
    import httpx

    from app.research_web.datahub import DataHub, providers_akshare
    from app.research_web.datahub.task_contracts import business_query
    from app.research_web.fingpt_skills import configure_desk
    from app.research_web.qa_tools import TurnTools
    from app.research_web.store import Store

    calls, events = [], []

    async def respond(request):
        assert str(request.url) == "http://127.0.0.1:3010/api/capabilities/call"
        assert json.loads(request.content) == {"name": "get_macro_overview", "arguments": {"country": "cn"}}
        calls.append(request)
        await asyncio.sleep(0.03)
        today = date.today()
        stamp = date(today.year - 1 if today.month < 4 else today.year, 12 if today.month < 4 else 3, 1)
        series = {
            k: {"name": name, "unit": unit, "data": [
                ["1990-01-01", 991], [stamp.isoformat(), value], ["2099-01-01", 888],
            ]}
            for k, name, unit, value in [
                ("cpi", "CPI 同比", "%", 0), ("m2", "M2 同比", "%", 8.1),
                ("gdp", "GDP 累计同比", "%", 4.9), ("pmi", "制造业 PMI", "", 49.7),
            ]
        }
        return httpx.Response(200, json={"ok": True, "result": {
            "data": {"series": series}, "sources": [{"title": "宏观数据服务", "provider": "东方财富宏观数据"}],
        }})

    store = Store(tmp_path)
    row = store.create("fingpt", "宏观")
    row["source_scope"] = ["datahub"]
    hub = DataHub(store, transport=httpx.MockTransport(respond))
    service = SimpleNamespace(store=store, datahub=hub)
    receipt = {"delivery": {"task_id": "macro", "required_formats": []}, "desk_question": "写一个明年的宏观展望"}
    turn = TurnTools(service, row["id"], receipt, [])
    request = {"mode": "quick", "question": receipt["desk_question"],
               "history": [{"role": "user", "content": "AI应用前景如何"}]}

    async def event(name, payload):
        events.append((name, payload))

    async def model(params, emit):
        assert not params.get("tools")
        assert params["maxTokens"] >= 6000 and "600 字以内" not in params["messages"][0]["content"]
        context = str(params["messages"])
        assert "AI应用前景" not in context and "1990-01-01" not in context and "2099-01-01" not in context
        assert "制造业 PMI" in context and "GDP 累计同比" in context
        assert "政策传导" in context and "东方财富" in context
        return {"content": "有条件的判断 [S1][S2][S3][S4]", "toolCalls": []}

    # Occupy the real single-slot connector. Only the outbound alternate HTTP is simulated.
    assert providers_akshare._CAPACITY.acquire(blocking=False)
    try:
        await configure_desk(turn, request, event)
        assert request["recipe"]["id"] == "macro-brief"
        await run_worker(request, {"model": model, "tool": turn.call}, event)
        hits = [e for k, e in events if k == "tool_call_result"]
        assert len(hits) == 4 and all(e["ok"] and e["primary_error"] == "provider_busy" for e in hits)
        assert len(calls) == 1 and turn.calls == 5
        refs = next(e["content"] for k, e in events if k == "answer_source")
        assert {r["row_offset"] for r in refs} == {0, 1, 2, 3}
        assert len({r["evidence_id"] for r in refs}) == 1
        assert all("AlphaDesk" in r["provider"] and r["asof"].endswith("-31") for r in refs)
        assert set(receipt["qa_acquired_sources"]) == {refs[0]["evidence_id"]}
        _, direct = business_query("query_external_dataset", {
            "request_id": "direct", "source": "ext_alphadesk",
            "dataset": "backup_cn_macro", "arguments_json": {},
        })
        with pytest.raises(StoreError, match="仅允许本机问答"):
            await hub.query(row["id"], "direct", direct)
        other = TurnTools(service, row["id"], {
            **receipt, "qa_tool_scope": ["get_economic_series"], "delivery": {"task_id": "limited"},
        }, [])
        failed = await other.call({"name": "get_economic_series", "arguments": {"series": "cn_cpi"}}, None)
        assert failed["sources"] == [] and failed["data"]["code"] == "provider_busy"
        monkeypatch.setenv("RWB_TENANT_MODE", "1")
        monkeypatch.setenv("RWB_TENANT_PRIMARY", "1")
        from app.research_web.datahub.alphadesk_fallback import backup_spec

        args = request["recipe"]["plan"][0]["arguments"]
        _, primary = business_query("get_economic_series", {"request_id": "t", **args})
        assert backup_spec("get_economic_series", args, primary) is None
        assert len(calls) == 1
    finally:
        providers_akshare._CAPACITY.release()
        await hub.close()


@pytest.mark.asyncio
async def test_macro_backup_failure_reuses_only_overlapping_authorized_session_data(tmp_path, monkeypatch):
    import httpx

    from app.research_web.datahub import DataHub, providers, providers_akshare
    from app.research_web.qa_tools import TurnTools
    from app.research_web.store import Store

    responses = []

    def unavailable(req):
        responses.append(req)
        return httpx.Response(503)

    store = Store(tmp_path)
    row = store.create("fingpt", "资料")
    row["source_scope"] = ["datahub"]
    hub = DataHub(store, transport=httpx.MockTransport(unavailable))
    turn = TurnTools(SimpleNamespace(store=store, datahub=hub), row["id"], {
        "delivery": {"task_id": "alternate", "required_formats": []}, "desk_question": "宏观展望",
    }, [])
    state = "available"

    def vendor(query):
        if state == "available":
            return providers.Result(
                provider_id="akshare", status="snapshot",
                rows=[{"date": "2024-05-31", "series": "pmi", "MAKE_INDEX": 50.3}],
            )
        return providers.Result(provider_id="akshare", status="failed", limitations=[state])

    monkeypatch.setattr(providers_akshare, "_invoke", vendor)

    async def ask(series, start):
        return await turn.call({"name": "get_economic_series", "arguments": {
            "series": series, "start_date": start, "end_date": "2025-01-01",
        }}, None)

    try:
        first = await ask("cn_pmi", "2024-01-01")
        assert first["sources"] and not responses
        state = "vendor_permission_denied"
        denied = await ask("cn_pmi", "2023-01-01")
        assert not denied["sources"] and not responses
        state = "vendor_unreachable"
        recovered = await ask("cn_pmi", "2022-01-01")
        assert recovered["data"]["fallback"] == "同会话历史快照"
        assert recovered["sources"][0]["evidence_id"] == first["sources"][0]["evidence_id"]
        assert not (await ask("cn_pmi", "2024-06-01"))["sources"]
        assert not (await ask("cn_cpi", "2023-01-01"))["sources"]
        assert len(responses) == 1
    finally:
        await hub.close()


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
    record = {"data": {"series": {
        "cpi": {"name": "CPI 同比", "unit": "指数", "data": [["2024-05-01", 101]]},
        "pmi": {"name": "制造业 PMI", "unit": "", "data": [["2024-05-01", None]]},
    }}, "sources": [source]}
    assert project_backup("backup_cn_macro", record, {}) == []
    record["data"] = {"code": "600000.SH", "columns": ["date", "open", "high", "low", "close", "volume"],
                      "rows": [["20240501", 2, 2, 2, 2, 5]]}
    assert not project_backup("backup_stock_kline", record, {"code": "600000.SH"})
    source["title"] = "日 K 线（前复权）"
    assert project_backup("backup_stock_kline", record, {"code": "600000.SH"})
    assert not project_backup("backup_stock_kline", record, {"code": "600001.SH"})
    assert not project_backup("backup_reports", {"data": {"matched": 0, "rows": []}, "sources": [source]}, {})


@pytest.mark.asyncio
async def test_application_outlook_and_recheck_cover_companies_without_topic_leakage(tmp_path):
    from app.research_web.datahub import DataHub
    from app.research_web.fingpt_skills import configure_desk
    from app.research_web.qa_tools import TurnTools
    from app.research_web.store import Store

    store = Store(tmp_path)
    row = store.create("fingpt", "行业")
    row["source_scope"] = ["datahub"]
    hub = DataHub(store)
    service = SimpleNamespace(store=store, datahub=hub)
    async def configure(question, history, scope=()):
        receipt = {"delivery": {"task_id": "industry", "required_formats": []},
                   "desk_question": question, "qa_tool_scope": list(scope)}
        req = {"question": question, "history": history, "mode": "quick"}
        await configure_desk(TurnTools(service, row["id"], receipt, []), req, None)
        return req

    try:
        history = [{"role": "user", "content": "写一个明年的宏观展望"}]
        for question in ("AI应用前景如何", "数据验证还是不行", "补上公司侧的测算"):
            req = await configure(question, history.copy())
            assert req.get("recipe"), "行业研究不应由三个目录调用和一个硬件指标耗尽预算"
            plan = req["recipe"]["plan"]
            assets = {s["arguments"]["asset"] for s in plan if s["name"] == "get_stock_financials"}
            assert {"688111.SH", "002230.SZ", "300624.SZ"} <= assets and len(assets) >= 5
            assert {"get_stock_quote", "get_financial_news", "search_research_reports"} <= {s["name"] for s in plan}
            assert "宏观展望" not in str(req["history"])
            history.append({"role": "user", "content": question})
        assert not (await configure("只分析美国 AI 应用前景", [])).get("recipe")
        assert not (await configure("AI应用前景如何", [], ["get_economic_series"])).get("recipe")
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_equity_recipe_reserves_companies_before_topic_expansion(tmp_path):
    from app.research_web.datahub import DataHub
    from app.research_web.datahub.task_contracts import business_query
    from app.research_web.fingpt_skills import configure_desk
    from app.research_web.qa_tools import TurnTools
    from app.research_web.store import Store

    store = Store(tmp_path)
    row = store.create("fingpt", "研究")
    row["source_scope"] = ["datahub"]
    hub = DataHub(store)
    service = SimpleNamespace(store=store, datahub=hub)

    from datetime import datetime, timedelta
    from zoneinfo import ZoneInfo
    today = datetime.now(ZoneInfo("Asia/Shanghai")).date()

    async def plan(question, scope=(), as_of=today):
        receipt = {"delivery": {"task_id": "stocks", "required_formats": []},
                   "research_contract": {"as_of": str(as_of)},
                   "desk_question": question, "qa_tool_scope": list(scope)}
        req = {"question": question, "mode": "agent", "history": [{"role": "user", "content": "AI应用前景如何"}]}
        await configure_desk(TurnTools(service, row["id"], receipt, []), req, None)
        steps = req.get("recipe", {}).get("plan", [])
        if steps:
            assert not req["history"]
        for i, step in enumerate(steps):
            business_query(step["name"], {**step["arguments"], "request_id": f"stock-{i}"})
        return [(s["name"], s["arguments"]) for s in steps]

    try:
        for q in ("机器人行情能持续多久", "机器人前景如何"):
            steps = await plan(q)
            codes = {p["asset"] for n, p in steps if n == "get_stock_financials"}
            assert len(codes) >= 6 and {"300124.SZ", "002747.SZ", "688017.SH"} <= codes
            assert set(next(p["assets"] for n, p in steps if n == "get_stock_quote")) == codes
            assert {p["asset"] for n, p in steps if n == "get_stock_kline"} == codes
            assert {p["code"] for n, p in steps if n == "get_fund_detail" and p["dataset"] == "nav"} == {"562500", "510300"}
            assert any(n == "search_research_reports" for n, _ in steps)
        steps = await plan("300308.SZ 现在估值贵吗")
        assert [p["asset"] for n, p in steps if n == "get_stock_financials"] == ["300308.SZ"]
        assert not await plan("只看美股机器人行业前景")
        assert not await plan("机器人行情能持续多久", ["get_economic_series"])
        macro = await plan("写一个明年的宏观展望")
        assert macro and all(name == "get_economic_series" for name, _ in macro)
        assert not await plan("离线分析第2轮")
        assert not await plan("机器人行情能持续多久", as_of=today - timedelta(days=1))
        assert not await plan("机器人ETF 562500 净值")
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_desk_equity_lookup_is_exact_scoped_and_deduplicated():
    from app.research_web.fingpt_skills import configure_desk
    from app.research_web.qa_tools import MAX_TOOL_CALLS, TurnTools

    calls = []
    async def vendor(sid, rid, q, **kwargs):
        calls.append(q.source)
        await asyncio.sleep(0)
        if q.source != "ext_alphadesk" or q.parameters["dataset"] != "desk_industry_graph":
            raise StoreError("暂不可用", "data_capability_unavailable", 409)
        return {"dataset_id": "lookup", "manifest_sha256": "a"*64, "name": "目录",
                "retrieved_at": "2025-01-02T10:00:00Z",
                "provider": q.source, "row_count": 3, "status": "snapshot", "data_success": True}

    async def empty(*args):
        return {"data_success": False}

    rows = [{"n": "其他", "sym": "SZSE:300001", "code": "300001"},
            {"n": "埃斯顿", "sym": "SSE:002747", "code": "002747"},
            {"n": "埃斯顿", "sym": "SZSE:002747", "code": "002747"}]
    service = SimpleNamespace(store=SimpleNamespace(session=lambda _: {"source_scope": ["datahub"]}, save=lambda: None),
                              datahub=SimpleNamespace(query=vendor, query_system=empty,
                                                      rows=lambda *a, **kw: {"items": rows, "total": len(rows)}))
    receipt = {"delivery": {"task_id": "lookup", "required_formats": []}, "desk_question": "分析一下埃斯顿"}
    turn = TurnTools(service, "session", receipt, [])
    lookup = {"name": "search_assets", "arguments": {"query": "埃斯顿", "market": "CN", "limit": 8}}
    answers = await asyncio.gather(*(turn.call(lookup, None) for _ in range(3)))
    for result in answers:
        assert [r["asset"] for r in result["data"].get("items", [])] == ["002747.SZ"]
    assert len(calls) == turn.calls == 2

    async def event(*a):
        pass
    request = {"question": receipt["desk_question"], "mode": "quick"}
    await configure_desk(turn, request, event)
    assert any(p["arguments"].get("asset") == "002747.SZ" for p in request["recipe"]["plan"])
    restricted = TurnTools(service, "other", {**receipt, "qa_tool_scope": ["search_assets"]}, [])
    assert not (await restricted.call(lookup, None))["sources"]
    assert calls.count("ext_alphadesk") == 1
    restricted.calls = MAX_TOOL_CALLS
    response = await restricted.call({"name": "search_assets", "arguments": {"query": "汇川技术"}}, None)
    assert response["errorCode"] == "qa_tool_budget_exhausted"
    assert restricted.calls == MAX_TOOL_CALLS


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
    assert normalize_inputs("get_stock_kline", {"asset": "300124", "view": "tencent_qfq_recent"}) == {
        "asset": "300124.SZ", "view": "tencent_qfq_recent"}


def test_desk_index_quote_preserves_target_and_window():
    from app.research_web.datahub.task_contracts import business_query

    def route(**inputs):
        args = normalize_inputs("get_index_quote", inputs)
        return business_query("get_index_quote", {**args, "request_id": "index-test"})[1]

    assert route(index=" 000300.sh ").parameters["index"] == "000300.SH"
    assert route(windcode="399001.sz").parameters["index"] == "399001.SZ"
    assert route(assets=["000300.sh", "399001.SZ"]).parameters["assets"] == ["000300.SH", "399001.SZ"]
    assert route(index_set="core-v1").parameters["index_set"] == "core-v1"
    assert route(index="000300.sh", begin="0930", end="1130").capability == "market_intraday"
    for invalid in ({"index": "000300"}, {"index": "000300.sh", "index_set": "core-v1"}, {}):
        with pytest.raises(ValueError):
            route(**invalid)
    for mixed in ({"assets": ["000300.SH"]}, {"index_set": "core-v1"},
                  {"index": "000300.SH", "fields": ["close"]}):
        with pytest.raises(StoreError, match="指数分时"):
            route(**mixed, begin="0930", end="1130")


def test_desk_equity_summaries_use_only_the_requested_series():
    from datetime import timedelta

    from app.research_web.qa_tools import _market_window

    days = [str(date(2025, 1, 1) + timedelta(days=i)) for i in range(68)]
    rows = [{"date": d, "unit_nav": 100+i, "cumulative_nav": 300+i} for i, d in enumerate(days)]
    result = _market_window(rows[::-1], "562500", "unit_nav", days[-1])
    assert result["date"] == days[-2] and result["unit_nav"] == 166
    assert result["change_pct_20"] == round(100*(166/146-1), 2)
    assert result["from_60"] == days[6]
    assert _market_window([{"date": days[1], "unit_nav": -1}], "562500", "unit_nav", days[-1]) is None
    bars = {"sz300124": {"qfqday": [[d, "1", str(100+i)] for i, d in enumerate(days)]}}
    assert _market_window([{"data": bars}], "300124.SZ", "qfq", days[-1])["close"] == 166
    assert _market_window([{"data": bars}], "300308.SZ", "qfq", days[-1]) is None


@pytest.mark.asyncio
async def test_empty_news_and_missing_report_source_use_separate_authorized_desk_queries(tmp_path):
    import httpx

    from app.research_web.datahub import DataHub
    from app.research_web.qa_tools import TurnTools
    from app.research_web.store import Store

    calls = set()
    def respond(req):
        if req.url.host == "www.cls.cn":
            return httpx.Response(200, json={"errno": 0, "data": {"roll_data": [
                {"id": 1, "ctime": 1788326831, "title": "其他板块", "content": "无关记录"}
            ]}})
        if req.url.host == "pdf.dfcfw.com":
            assert req.method == "GET" and req.url.path == "/pdf/H3_AP202511010000000000_1.pdf"
            calls.add("pdf")
            return httpx.Response(404)
        assert req.url.host == "127.0.0.1" and req.url.port == 3010
        if req.url.path == "/api/reports":
            calls.add("reports")
            return httpx.Response(200, json={"items": [
                {"title": "AI应用年度展望", "broker": "乙证券", "date": "2025-11-01", "id": "AP202511010000000000"},
                {"title": "AI应用旧报告", "broker": "旧机构", "date": "2023-03-01"},
            ]})
        if req.method == "GET":
            return httpx.Response(503)
        method = json.loads(req.content)["name"]
        calls.add(method)
        if method != "get_news_flash":
            return httpx.Response(503)
        return httpx.Response(200, json={"ok": True, "result": {
            "data": [{"text": "AI应用新增订单", "time": "2025-11-01"}],
            "sources": [{"title": "快讯", "provider": "东方财富"}],
        }})

    store = Store(tmp_path)
    row = store.create("fingpt", "行业")
    row["source_scope"] = ["datahub"]
    hub = DataHub(store, transport=httpx.MockTransport(respond))
    receipt = {"desk_question": "AI应用前景如何", "delivery": {"task_id": "news", "required_formats": []}}
    turn = TurnTools(SimpleNamespace(store=store, datahub=hub), row["id"], receipt, [])
    try:
        news = await turn.call({"name": "get_financial_news", "arguments": {"query": "AI应用"}}, None)
        assert "AI应用新增订单" in str(news["sources"])
        assert {"get_news_feed", "search_news_notices", "get_news_flash"} <= calls
        reports = await turn.call({"name": "search_research_reports", "arguments": {
            "query": "AI应用", "start_date": "2025-01-01", "end_date": "2025-12-31",
        }}, None)
        assert [r["title"] for r in reports["sources"]] == ["AI应用年度展望"]
        assert reports["sources"][0]["provider"] == "乙证券"
        assert "旧报告" not in str(reports)
        assert {"reports", "pdf"} <= calls
        assert "未读取正文" in reports["data"]["items"][0]["coverage"]
    finally:
        await hub.close()


@pytest.mark.asyncio
async def test_harness_permissions_local_routes_and_company_units():
    import httpx

    from app.research_web.datahub.alphadesk_fallback import company_periods
    from app.research_web.datahub.harness_reader import ALLOWED, _rpc
    from app.research_web.datahub.local_finance import local_parameters
    from app.research_web.datahub.providers import ProviderError
    from app.research_web.datahub.providers_alphadesk import request_for

    assert {"get_stock_financials", "get_stock_consensus", "search_research_reports"} <= ALLOWED
    assert not ALLOWED.intersection({"query_database_table", "query_external_dataset", "apply_report_edit"})
    with pytest.raises(ProviderError):
        local_parameters("ifind_stock", json.dumps({"tool": "get_stock_financials", "params": {"url": "test"}}))
    with pytest.raises(ProviderError):
        request_for("desk_reports", json.dumps({"q": "AI", "url": "https://example.test/"}))
    with pytest.raises(ProviderError):
        request_for("desk_fund", json.dumps({"fund": "../orders"}))
    period = company_periods([
        {"SECURITY_CODE": "688111", "REPORTDATE": "2025-09-30", "TOTAL_OPERATE_INCOME": 120000000, "PARENT_NETPROFIT": 2000},
        {"SECURITY_CODE": "688111", "REPORTDATE": "2024-09-30", "TOTAL_OPERATE_INCOME": 100000000, "PARENT_NETPROFIT": -2000},
    ], "688111.SH")[0]
    assert period["营收(亿元)"] == 1.2 and period["营收同比(%)"] == 20.0
    assert "归母净利润同比(%)" not in period

    def reply(req):
        return httpx.Response(200, json={"id": json.loads(req.content)["id"], "result": {
            "isError": False, "structuredContent": {"value": "fixture-secret"},
        }})

    async with httpx.AsyncClient(transport=httpx.MockTransport(reply)) as client:
        with pytest.raises(ProviderError, match="invalid_response"):
            await _rpc(client, "https://example.test/harness", "fixture-secret", "tools/call", {})


@pytest.mark.asyncio
async def test_desk_wiki_projects_selected_corpus_only(tmp_path, monkeypatch):
    from app.research_web.datahub import desk_wiki
    from app.research_web.datahub.providers import ProviderError
    from app.research_web.datahub.providers_alphadesk import _text
    from app.research_web.datahub.task_contracts import business_query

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
        return business_query("query_external_dataset", {
            "source": "ext_alphadesk", "dataset": "desk_wiki", "request_id": "wiki", "arguments_json": params,
        })[1]
    result = await desk_wiki.wiki_result(query({"person": "样本研究员", "q": "现金流"}), _text)
    assert result.rows[0]["revision"] == 3 and "现金流" in result.rows[0]["content"]
    assert b"testPart01" not in result.raw[0]
    with pytest.raises(ProviderError):
        await desk_wiki.wiki_result(query({"node_token": "arbitrary"}), _text)
    assert len(calls) == 3


def test_index_snapshots_do_not_replace_named_baskets():
    from app.research_web.datahub import alphadesk_fallback as fallback

    for basket in ('core-v1', 'terminal-v2', 'global-v1', 'global-extended-v1'):
        assert fallback.index_candidates({'index_set': basket}) == []
    assert fallback.index_candidates({'index': '000001.SH', 'begin': '20261201'}) == []
    assert fallback.index_candidates({'index': '000001.SH', 'end': '20261201'}) == []
    assert [key for key, _ in fallback.index_candidates({'index': '000001.SH'})] == [
        'backup_index_sector', 'ifind_index',
    ]


@pytest.mark.asyncio
async def test_only_desk_auxiliary_eof_is_recoverable():
    import httpx

    from app.research_web import qa_execution, qa_model

    async def emit(_text):
        pass

    async def failure(reason):
        frame = {'choices': [{'delta': {'content': 'partial'}, 'finish_reason': reason}]}
        response = httpx.Response(200, text='data: ' + json.dumps(frame) + '\n\n')
        async with httpx.AsyncClient(transport=httpx.MockTransport(lambda _: response)) as client:
            with pytest.raises(ValueError, match='qa_model_response_incomplete') as error:
                await qa_model.stream_model(
                    client, ('https://example.test/chat/completions', 'test', None, 'openai-compatible'),
                    {'messages': [{'role': 'user', 'content': 'test'}], 'maxTokens': 128, 'phase': 'note'}, emit,
                )
        return error.value

    eof = await failure(None)
    recover = qa_execution.recoverable_auxiliary_error
    for phase in ('planning', 'note', 'outline', 'review'):
        assert recover(eof, phase, True)
    assert not recover(eof, 'answer', True)
    assert not recover(eof, 'note', False)
    assert not recover(await failure('content_filter'), 'note', True)
    assert not recover(await failure('safety'), 'note', True)
    for code in (403, 503):
        exc = httpx.HTTPStatusError('error', request=httpx.Request('POST', 'https://example.test'),
                                   response=httpx.Response(code))
        assert recover(exc, 'note', True) == (code == 503)
