"""Translate declarative AlphaDesk research skills to session-authorized Workbench tools."""

import asyncio
import json
import math
import re
from datetime import date, timedelta
from statistics import mean, stdev

from core.observability import get_logger

from .datahub.providers_alphadesk import _FIELDS, strategy_recipe
from .datahub.task_contracts import TASKS, dsh_schema_document
from .qa_acceptance import acceptance_enabled
from .store import StoreError

log = get_logger(__name__)
# Keep the common schemas small. The planner sees every authorized DataHub
# name and can bind other schemas to individual questions in the same turn.
CORE_TOOLS = (
    "search_assets", "get_stock_financials", "get_stock_quote", "get_stock_kline",
    "get_financial_news", "search_announcements", "search_research_reports",
    "query_external_dataset", "get_stock_consensus", "get_stock_profile",
    "get_economic_series", "get_index_quote",
)
TOPICS = (
    (r"财务|公司|股东|持股|个股|利润|估值|业绩|财报|北向|龙虎榜|资金流|股票|交易日", "stock_data"),
    (r"基金|ETF|净值|申赎|持仓风格", "fund_data"),
    (r"指数|成份股|成分股|行业分类|沪深|中证", "index_data"),
    (r"债|信用|利差|久期|发行人", "bond_data"),
    (r"产业|行业|前景|趋势|研报|纪要|法说|调研|公告|新闻|快讯|舆情|微信|资讯", "financial_docs"),
    (r"宏观|利率|经济|降息|通胀|GDP|CPI|PMI|日历|配置|美联储", "economic_data"),
    (r"期货|期权|持仓|商品|库存|现货|黄金|能源|原油|金属|衍生品", "derivatives_data"),
    (r"产业|行业|供应链|上下游|资金流|赔率|预测市场|商业化|前景", "industry_alt_data"),
    (r"量化|因子|组合|风格|风险模型|论文|回测|信号|选股|策略", "quant_factor_data"),
)


def prioritized_tools(question, allowed, selected):
    """Order discovery only. Never expand the Host authorization or allowlist."""
    names = [*selected]
    names.extend(name for name in TASKS if name in question)
    for pattern, domain in TOPICS:
        if re.search(pattern, question, re.I):
            names.extend(name for name, task in TASKS.items() if task.domain == domain)
    names.extend(CORE_TOOLS)
    return list(dict.fromkeys(name for name in names if name in allowed and name in TASKS))


ARG_NAMES = {"query", "country", "codes", "code", "focus", "period", "type", "returns", "periods"}

# Illustrative research universes, never estimates, picks or claimed segment revenue.
_APPLICATIONS = {
    "688111.SH": "金山办公", "002230.SZ": "科大讯飞", "300624.SZ": "万兴科技",
    "300418.SZ": "昆仑万维", "002362.SZ": "汉王科技", "300058.SZ": "蓝色光标",
}


def _application_research(turn, request):
    if (turn.attachments or turn.automation or turn.report_allowed or turn.receipt.get("desk_skill")
            or "get_stock_financials" not in turn.query_names):
        return None
    question = request["question"]
    follow = r"^(?:请|再|帮我|还是|重新|补充一下|补上|补充|补下|看下|验证一下|核实一下|多找点|加上|把|你)*\s*(?:数据|公司侧|公司测|公司层面|财报|研报|公司对比|公司数据|来源|证据|估值|实际数据|上市公司)"
    topic = question
    if re.match(follow, question) and len(question) <= 40:
        for item in reversed(request.get("history", [])):
            if item["role"] == "user" and not re.match(follow, item["content"]):
                topic = item["content"]
                break
    if not re.search(r"(?:AI|人工智能)\s*(?:大模型)?应用", topic, re.I):
        return None
    scope = topic + " " + question
    if (not re.search(r"前景|展望|趋势|商业化|研究|行业|赛道|分析|如何|怎么样|公司|估值|主线|机会|逻辑", scope)
            or re.search(r"欧美|美国|海外|美股|港股|仅|只看|只分析|不要|不查|附件|一句话|简短|不涉及|不需要|不含|不谈|不看|非A股|什么是", scope)):
        return None
    mentioned = [k for k, v in _APPLICATIONS.items() if v in scope or k[:6] in scope]
    if re.search(r"\d{6}", scope) and not mentioned:
        return None
    codes = mentioned or list(_APPLICATIONS)
    plan = []
    def add(name, **kwargs):
        if name in turn.query_names:
            plan.append({"name": name, "arguments": kwargs})

    add("get_stock_quote", assets=codes, fields=["price", "change_pct", "pe_ttm", "pb"])
    add("search_research_reports", query="AI应用", limit=6)
    add("get_financial_news", query="AI应用", limit=6)
    for code in codes:
        add("get_stock_financials", asset=code, dataset="financial_highlights")
    for code in codes[:2]:
        add("search_research_reports", asset=code, limit=3)
    add("get_stock_consensus", asset=codes[0])
    # Re-checks repeat the user's question, not the stale answer, its figures or a preceding topic.
    request["history"] = []
    if topic != question:
        request["question"] = topic + "\n本轮要求：" + question
    log.info("fingpt_application_research", companies=len(codes), steps=len(plan))
    return {
        "id": "application-research", "name": "AI 应用行业与公司验证", "plan": plan,
        "instructions": (
            "当前题目是 AI 应用商业化。以下为对照样本，不代表行业全体：" +
            "、".join(f"{_APPLICATIONS[c]} {c}" for c in codes) +
            "。先做有证据的行业判断，再写细分场景、公司业绩与估值对比、订单或产品催化、风险和证伪条件。"
            "单独列公司对比表，逐家标注报告期、营收、同比、归母、扣非、毛利率与来源。"
            "整列无数据则省略。按有数字的公司解释差异，区分累计与单季、全公司与 AI 业务。"
            "比较同一口径，不把未披露的 AI 收入当作零。基于已核验的公司收入做增量收入敏感性测算，"
            "列明假设、计算公式和局限，不当作预测。研报区分标题与已读页码，引用券商和发布日期。"
            "不以美国半导体历史产出证明应用需求，不附加其他题目的展望。"
        ),
    }


def _asset(value):
    value = str(value).upper().strip()
    if re.fullmatch(r"\d{6}", value):
        suffix = "SH" if value[0] in "569" else "BJ" if value[0] in "48" else "SZ"
        return value + "." + suffix
    return value


def resolved_asset(rows, name):
    matches = set()
    for row in rows:
        if not isinstance(row, dict) or str(row.get("name", "")).strip() != name.strip():
            continue
        code = _asset(row.get("asset_id") or row.get("asset") or row.get("code") or "")
        if re.fullmatch(r"[0-9]{6}\.(?:SH|SZ|BJ)", code):
            matches.add(code)
    if len(matches) != 1:
        raise StoreError("证券名称未能唯一匹配，请在技能里填写证券代码", "desk_asset_ambiguous", 422)
    return matches.pop()


async def resolve_symbols(turn, args, event):
    # A name is never sent to a data provider as a guessed exchange code.
    symbols = [args["code"]] if "code" in args else args.get("codes", [])
    names = list(dict.fromkeys(s.strip() for s in symbols if re.search(r"[\u4e00-\u9fff]", s)))
    if not names:
        return args
    if "search_assets" not in turn.query_names:
        raise StoreError("本轮未选用证券检索，请填写证券代码", "desk_asset_unavailable", 422)
    resolved = {}
    for index, name in enumerate(names):
        call_id = f"resolve-{index}"
        params = {"query": name, "market": "CN", "limit": 8}
        common = {"tool_name": "search_assets", "tool_call_id": call_id}
        await event("tool_call", {**common, "args": params, "group": "基础数据库"})
        try:
            response = await turn.call({"name": "search_assets", "arguments": params}, None)
            resolved[name] = resolved_asset(response["data"].get("items", []), name)
        except (StoreError, TimeoutError, TypeError, KeyError, ValueError, OSError) as exc:
            await event("tool_call_result", {**common, "ok": False, "code": "desk_asset_ambiguous"})
            log.warning("fingpt_symbol_unresolved")
            raise StoreError("证券名称未能唯一匹配，请在技能里填写证券代码", "desk_asset_ambiguous", 422) from exc
        await event("tool_call_result", {**common, "ok": True, "summary": resolved[name]})
    codes = [resolved.get(s.strip(), s) for s in symbols]
    return {**args, **({"code": codes[0]} if "code" in args else {"codes": codes})}


def _bind(value, args, item=None):
    if value == "$item":
        return item
    if isinstance(value, str) and value.startswith("$params."):
        return args.get(value[8:])
    if isinstance(value, list):
        return [_bind(v, args, item) for v in value]
    if isinstance(value, dict):
        return {k: _bind(v, args, item) for k, v in value.items()}
    return value


def skill_arguments(skill, question, arguments):
    schema = skill.get("inputSchema") or {}
    fields = schema.get("properties") or {}
    if set(arguments) - set(fields) or set(fields) - ARG_NAMES:
        raise StoreError("技能参数名称不匹配", "desk_inputs_invalid", 422)
    result = {}
    for key, spec in fields.items():
        value = arguments.get(key)
        if value is None and key in {"query", "focus"}:
            value = question[: min(500, int(spec.get("maxLength", 500)))]
        if value is None and key not in {"code", "codes", "returns"}:
            value = spec.get("default")
        if value is None and key not in schema.get("required", []):
            continue
        if key in {"returns", "codes"}:
            if not isinstance(value, list) or not (
                int(spec.get("minItems", 1)) <= len(value) <= (10000 if key == "returns" else min(6, int(spec.get("maxItems",6))))
            ):
                raise StoreError("请核对输入列表的长度", "desk_inputs_invalid", 422)
            if key == "returns":
                if len(value)<2 or not all(type(x) in (float,int) and -1 < x <= 100 for x in value):
                    raise StoreError("请填写有效的收益率序列", "desk_inputs_invalid", 422)
            elif not all(isinstance(x,str) and x and len(x)<=80 for x in value):
                raise StoreError("请填写有效的标的", "desk_inputs_invalid", 422)
        elif key == "periods":
            if type(value) is not int or not 1 <= value <= 366:
                raise StoreError("年化期数超出范围", "desk_inputs_invalid", 422)
        elif (
            not isinstance(value, str)
            or len(value)>min(500,int(spec.get("maxLength",500)))
            or (key in schema.get("required", []) and not value.strip())
            or (spec.get("enum") and value not in spec["enum"])
        ):
            raise StoreError("请检查技能必需参数与取值", "desk_inputs_invalid", 422)
        result[key]=value
    return result


def portfolio_metrics(values, periods=252):
    equity = peak = 1.0
    drawdown = 0.0
    for value in values:
        equity *= 1 + value
        peak = max(equity,peak)
        drawdown = min(drawdown, equity/peak-1)
    vol = stdev(values)*math.sqrt(periods)
    metrics = {
        "observations":len(values), "totalReturn":equity-1,
        "annualizedReturn":equity**(periods/len(values))-1,
        "annualizedVolatility":vol, "maxDrawdown":drawdown,
        "sharpeZeroRiskFree":mean(values)*periods/vol if vol else None,
    }
    if not all(v is None or math.isfinite(v) for v in metrics.values()):
        raise ValueError("invalid_portfolio_range")
    return metrics


def normalize_inputs(name, inputs, contract=None):
    """Translate only unambiguous business identities, never provider permissions."""
    values=dict(inputs)
    until=date.fromisoformat((contract or {}).get("as_of") or date.today().isoformat())
    if name.startswith("get_stock_") or name=="search_announcements":
        if values.get("asset"):
            values["asset"]=_asset(values["asset"])
        if isinstance(values.get("assets"),list):
            values["assets"]=[_asset(x) for x in values["assets"]]
    if name in {"get_economic_series","get_stock_kline","get_index_kline"} and (
        values.get("view","history")=="history" and not values.get("beginDate")
    ):
        values.setdefault("end_date",str(until))
        values.setdefault("start_date",str(until-timedelta(days=365 if name=="get_economic_series" else 90)))
    if name=="get_stock_financials" and re.fullmatch(r"\d{6}\.(SH|SZ)",values.get("asset") or ""):
        if values.get("dataset","summary")=="summary" and not values.get("statements"):
            values["dataset"]="financial_highlights"
        if values.get("dataset")=="financial_highlights":
            values.pop("period",None)
            values.pop("periods",None)
    if name=="get_stock_quote" and isinstance(values.get("fields"),list):
        values["fields"]=[{"pe":"pe_ttm","change":"change_pct","last":"price"}.get(x,x) for x in values["fields"]]
    return values


def translate(tool, params, today):
    """A missing entitlement is a gap, never permission to query an unregistered host."""
    if tool == "get_realtime_quote":
        codes = [_asset(c) for c in params["codes"]]
        if all(code.startswith(("51","15")) for code in codes):
            return [("get_fund_quote", {"code":c.split(".")[0]}) for c in codes]
        return [("get_stock_quote", {"assets":codes,"fields":["price","change_pct","pe_ttm","pb"]})]
    if tool == "get_financial_data":
        return [("get_stock_financials", {"asset":_asset(params["code"]),"dataset":"financial_highlights"})]
    if tool == "get_stock_announcements":
        return [("search_announcements", {"asset":_asset(params["code"]),"limit":20})]
    if tool == "ifind_stock_query":
        code = _asset(params.get("code") or "")
        if not re.fullmatch(r"[0-9]{6}\.(?:SH|SZ|BJ)", code):
            raise StoreError("此技能需要 A 股代码", "desk_inputs_invalid", 422)
        tool_name = params.get("tool")
        terms = {
            "get_risk_indicators": "财务风险 应收账款 存货 商誉 质押 现金流",
            "get_stock_summary": "最新估值 ROE 净利率 资产周转率 权益乘数",
        }
        if tool_name not in terms:
            raise StoreError("该指标组未登记", "desk_inputs_invalid", 422)
        result = []
        if tool_name == "get_risk_indicators":
            result.append(("get_stock_risk_metrics", {"asset": code}))
        # The other recipe already requests financial_highlights. Do not repeat it.
        result.append(("query_external_dataset", {
            "source": "ext_alphadesk", "dataset": "ifind_stock_query",
            "arguments_json": {"tool": tool_name, "query": code + " " + terms[tool_name]},
        }))
        return result
    if tool == "get_news_feed":
        return [("get_financial_news", {"query":str(params.get("query") or "")[:256],"limit":min(20,params.get("limit",10))})]
    if tool == "search_reports" and params.get("sort")!="hot":
        return [("search_research_reports",{"query":str(params.get("query") or "")[:256],"limit":10})]
    if tool == "get_macro_overview" and params.get("country","cn") in {"cn","us"}:
        names = ["cn_pmi","cn_cpi","cn_m2"] if params.get("country","cn")=="cn" else ["us_cpi","us_unrate","us_dff"]
        return [("get_economic_series",{"series":n,"start_date":str(today-timedelta(days=366)),"end_date":str(today)}) for n in names]
    if tool == "get_strategy_reference":
        # The original method requires just the identifier. Keep the user's question
        # in the model context instead of forwarding it to the library.
        params = {"id": params["id"]}
    if tool in _FIELDS and tool not in {"research_skills","featured_cases","recorded_case"}:
        return [("query_external_dataset",{"source":"ext_alphadesk","dataset":tool,"arguments_json":params})]
    raise StoreError("本技能包含尚未接入的数据集", "desk_dataset_missing", 409)


def prepare_skill(skill, args, today):
    plan = []
    calculation = None
    for step in skill["steps"]:
        values = args.get(step["forEach"]) if step.get("forEach") else [None]
        if not isinstance(values,list) or len(values)>6:
            raise StoreError("技能一次最多处理六个标的", "desk_inputs_invalid", 422)
        for item in values:
            params = _bind(step.get("arguments",{}),args,item)
            if step["tool"]=="analyze_portfolio_returns":
                calculation=portfolio_metrics(args["returns"],args.get("periods",252))
                continue
            if step["tool"]=="ifind_stock_query" and "code" in args:
                params["code"]=args["code"]
            for name, inputs in translate(step["tool"],params,today):
                plan.append({"name":name, "arguments":inputs})
                if len(plan)>12:
                    raise StoreError("技能实际调用数超过上限", "desk_skill_limit", 422)
    return plan,calculation


async def catalog(hub, *, methods=False):
    dataset = "research_skills" if methods else "skill_library"
    result = await hub.query_system(
        "intel", "query_external_dataset",
        {"source": "ext_alphadesk", "dataset": dataset, "arguments_json": {}},
    )
    if not result.get("data_success"):
        return []
    rows = json.loads(hub.snapshots.read("intel", result["dataset_id"], "rows.json"))
    if not methods:
        return rows
    return [bound for row in rows if isinstance(row, dict) and (bound := strategy_recipe(row))]


def select_skill(items, question, requested):
    if requested:
        skill = next((s for s in items if s["id"]==requested["id"]),None)
        if not skill:
            raise StoreError("原技能未在 DataHub 目录中找到", "desk_skill_missing", 409)
        return skill,skill_arguments(skill,question,requested.get("arguments",{}))
    for skill in items:
        field=skill.get("autoQueryField")
        if not field or not any(t in question for t in skill.get("matchTerms",[])):
            continue
        value=question
        for prefix in skill.get("stripPrefixes",[]):
            value=value.removeprefix(prefix)
        value=value.strip().rstrip("？?。")
        if field=="code":
            code=re.search(r"(?<!\d)\d{6}(?:\.(?:SH|SZ|BJ))?(?!\d)",value,re.I)
            if not code:
                continue
            value=code[0]
        if field=="country":
            value="us" if "美国" in value else "cn"
        try:
            return skill,skill_arguments(skill,question,{field:value})
        except StoreError:
            continue
    return None,{}


async def configure_desk(turn, request, event):
    receipt = turn.receipt
    selection = receipt.get("desk_skill")
    picked = list(receipt.get("qa_tool_scope",[]))
    original = turn.schemas()
    extras = [e for e in original if e["function"]["name"] not in TASKS]
    request["terminal"]=True
    request["tools"]=extras
    if acceptance_enabled() or "datahub" not in turn.scope:
        return
    try:
        async with asyncio.timeout(4):
            methods = bool(selection and selection["id"].startswith("ext_"))
            items = await catalog(turn.service.datahub, methods=methods)
    except (TimeoutError, StoreError, OSError, ValueError):
        log.warning("fingpt_skill_library_unavailable")
        items=[]
    if selection and not items:
        raise StoreError("当前技能目录不可用，请检查 DataHub 中的 AlphaDesk 服务", "desk_skill_unavailable", 409)
    chosen, args = select_skill(items,request["question"],selection)
    if not chosen:
        prepared = _application_research(turn, request)
        if prepared:
            if request["mode"] == "quick" or re.search(r"主线|公司|测算|财报|验证", request["question"]):
                request["recipe"] = prepared
            else:
                # Deep/Agent planning chooses its own tasks. Give it the same sample universe.
                request["companyGuide"] = prepared["instructions"]
            receipt["company_comparison"] = True
            picked = [p["name"] for p in prepared["plan"]] + picked
    # Use the existing China macro recipe for a broad outlook. Don't turn a
    # geography-specific question, a document-only brief or a follow-up into one.
    question = request["question"]
    outlook = bool(
        re.search(r"宏观(?:经济)?(?:形势)?(?:展望|前景|预测)|展望.{0,8}宏观", question)
        and not re.search(r"美国|美联储|海外|全球|国际|欧洲|日本|英国|香港|欧元|只看|仅|不要|不查|不取|附件|上文|以上|接着|继续|结合|基于|前面", question)
        and not turn.attachments and not turn.automation and not turn.report_allowed
        and "get_economic_series" in turn.query_names
    )
    if outlook and not chosen and not selection and "recipe" not in request:
        chosen = next((s for s in items if s["id"] == "macro-brief"), None)
        args = {"country": "cn"}
        if chosen:
            request["history"] = []
            log.info("fingpt_macro_outlook_recipe")
    if chosen:
        args = await resolve_symbols(turn, args, event)
        try:
            today=date.fromisoformat((turn.contract or {}).get("as_of") or date.today().isoformat())
            plan, metrics = prepare_skill(chosen,args,today)
            if outlook and chosen["id"] == "macro-brief" and args.get("country") == "cn":
                plan.append({"name": "get_economic_series", "arguments": {
                    "series": "cn_gdp", "start_date": str(today - timedelta(days=1096)),
                    "end_date": str(today),
                }})
        except (ValueError,KeyError,TypeError,OverflowError) as exc:
            raise StoreError("技能参数与原始定义不一致", "desk_inputs_invalid", 422) from exc
        request["recipe"] = {
            "id":chosen["id"], "name":chosen["name"], "plan":plan,
            "instructions":str(chosen.get("instructions",""))[:3000],
            "calculation":metrics,
        }
        picked = [p["name"] for p in plan]+picked
    allowed = turn.query_names
    ranked = prioritized_tools(request["question"], allowed, picked)
    catalog_only = []
    for name in dict.fromkeys([*ranked, *allowed]):
        if name not in allowed or name not in TASKS:
            continue
        task = TASKS[name]
        schema=dsh_schema_document(task.schema)
        schema["properties"] = {
            key: value for key, value in schema["properties"].items()
            if key in task.schema.model_fields and key != "request_id"
        }
        schema["required"]=[k for k in schema.get("required",[]) if k!="request_id"]
        desc = task.description
        if name=="query_external_dataset":
            desc += " AlphaDesk 数据使用 source=ext_alphadesk。可用数据集为 " + "、".join(
                k for k in _FIELDS if k not in {"research_skills","featured_cases","recorded_case"}
            ) + (
                "。业务参数放入 arguments_json。可用 catalog 发现其他只读数据集。"
                "查飞书同步的面对面人物资料用 desk_persona_catalog(q)，原文节选用 desk_wiki(person,kind可选,q可选)，"
                "研究框架及多维表格目录用 desk_collections(collection可选,q可选)，术语用 desk_terms(q)。"
                "仅在用户指定人物、观点或相应知识库时使用。人物设定和历史观点不能证明当前事实。"
            )
        elif name == "get_industry_chain_metrics":
            desc += " semi_ip 只表示美国半导体和电子元件产出，不能验证软件、AI 应用收入或渗透率。"
        tool = {"type": "function", "function": {"name": name, "description": desc, "parameters": schema}}
        if name in ranked and len(request["tools"]) < 32:
            request["tools"].append(tool)
        elif request["mode"] in {"agent", "deep"}:
            catalog_only.append(tool)
    if catalog_only:
        request["toolCatalog"] = catalog_only
    log.info("fingpt_desk_catalog_prepared", tool_count=len(request["tools"]), extra=len(catalog_only))
