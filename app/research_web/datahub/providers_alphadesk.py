"""Read-only, bounded AlphaDesk datasets with no user-selected upstream URL."""

import asyncio
import json
import re
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlsplit

import httpx

from core.observability import get_logger

from ..store import StoreError
from .alphadesk_fallback import backup_request, check_backup, project_backup
from .contracts import BusinessQuery
from .desk_sources import desk_rows, desk_url, report_excerpt
from .external_sources import local_research_allowed, readable_endpoints
from .provider_http import (
    RetryPolicy,
    TimeoutBudget,
    async_stream_bytes_with_retry,
    build_httpx_client_kwargs,
    log_provider_http_failure,
)
from .providers import MAX_RESPONSE_BYTES, ProviderError, Result

log = get_logger(__name__)
SOURCE = "ext_alphadesk"
LIBRARY = "skill_library"
_ORIGIN = "http://127.0.0.1:3010"
_REC = re.compile(r"t_[a-zA-Z0-9]{8,64}")
_FIELDS = {
    "get_bond_yields": (),
    "get_macro_overview": ("country",),
    "research_skills": (),
    "featured_cases": (),
    "recorded_case": ("rec",),
    "search_glossary": ("query", "category", "limit"),
    "search_research_frameworks": ("query", "limit"),
    "info_search_finance_db": ("query", "limit"),
    "get_strategy_reference": ("id", "query"),
    "ifind_stock_query": ("tool", "query"),
    "get_strategy_signal": ("id", "includeCurve"),
    "list_strategy_backtests": (),
    "get_gold_signal_score": (),
    "get_gold_quant_model": (),
    "get_gold_options_snapshot": (),
    "get_ai_bubble_pressure": (),
    "compute_stock_signal_score": ("code",),
    "get_fund_rank": ("type", "period", "limit"),
    "get_index_valuation": ("code",),
    "search_reports": ("query", "sort", "limit"),
}
_ENUMS = {
    "type": {"all", "gp", "hh", "zq", "zs", "qdii"},
    "period": {"1m", "3m", "6m", "1y", "3y"},
    "sort": {"hot"},
    "tool": {"get_stock_summary", "get_risk_indicators"},
    "country": {"eu", "uk", "de", "hk"},
}


def request_for(dataset: str, raw: str | None) -> tuple[str, dict | None]:
    endpoints = {item["id"]: item for item in readable_endpoints(SOURCE)}
    if dataset not in endpoints:
        raise ProviderError("external_dataset_unknown")
    args = json.loads(raw or "{}")
    if not isinstance(args, dict):
        raise ProviderError("external_arguments_forbidden")
    if dataset.startswith("desk_"):
        return desk_url(endpoints[dataset], args), None
    if dataset.startswith("backup_"):
        url = endpoints[dataset]["url"]
        if url != _ORIGIN + "/api/capabilities/call":
            raise ProviderError("external_parameters_forbidden")
        method, arguments = backup_request(dataset, args)
        return url, {"name": method, "arguments": arguments}
    if dataset not in _FIELDS or set(args).difference(_FIELDS[dataset]):
        raise ProviderError("external_arguments_forbidden")
    for key, value in args.items():
        if key == "limit":
            # Some compatible models serialize numbers in a free-form JSON object as text.
            if isinstance(value, str) and re.fullmatch(r"[1-9][0-9]?", value):
                value = args[key] = int(value)
            valid = type(value) is int and 1 <= value <= 50
        elif key == "includeCurve":
            if isinstance(value, str) and value in {"true", "false"}:
                value = args[key] = value == "true"
            valid = isinstance(value, bool)
        else:
            valid = (
                isinstance(value, str)
                and len(value) <= 200
                and value.isprintable()
                and (key not in _ENUMS or value in _ENUMS[key])
                and (key not in {"id", "code"} or re.fullmatch(r"[A-Za-z0-9._-]{1,80}", value))
            )
        if not valid:
            raise ProviderError("external_parameters_invalid")
    for key in ("id", "code", "rec", "sort", "country", "tool"):
        if key in _FIELDS[dataset] and not args.get(key):
            raise ProviderError("external_parameters_mismatch")
    if (
        dataset in {"search_glossary", "info_search_finance_db"}
        and not args.get("query", "").strip()
    ):
        raise ProviderError("external_parameters_mismatch")
    if dataset == "ifind_stock_query" and not re.fullmatch(
        r"[0-9]{6}(?:\.(?:SH|SZ|BJ))? (?:财务风险 应收账款 存货 商誉 质押 现金流|最新估值 ROE 净利率 资产周转率 权益乘数)",
        args.get("query", ""),
    ):
        raise ProviderError("external_parameters_invalid")
    if dataset == "recorded_case" and not _REC.fullmatch(args["rec"]):
        raise ProviderError("external_parameters_invalid")
    endpoint = endpoints[dataset]
    url = endpoint["url"].format(**args)
    if not url.startswith(_ORIGIN + "/"):
        raise ProviderError("external_parameters_forbidden")
    return url, None if endpoint["method"] == "GET" else {"name": dataset, "arguments": args}


_PUBLIC_PARAMETERS = {
    "query",
    "code",
    "codes",
    "keyword",
    "fred_series",
    "days",
    "limit",
    "size",
    "periods",
    "type",
    "tool",
    "symbol",
    "series",
    "index",
}
_PRIVATE_TEXT = re.compile(
    r"(?i)(?:\b(?:bearer|basic)\s+\S+|(?:token|password|authorization|secret|"
    r"api[_-]?key|cookie|signature|access[_-]?key)[\"']?\s*[=:]\s*[\"']?[^\s,\"'&]+|"
    r"\bsk-[\w-]{12,}|/Users/[^/\s]+/[\S]+|(?<!\d)1[3-9]\d{9}(?!\d)|"
    r"\b[\w.+-]+@[\w.-]+\.[a-z]{2,}\b)"
)


def _text(value: Any, limit: int = 512) -> str:
    return _PRIVATE_TEXT.sub("[已隐藏]", value)[:limit] if isinstance(value, str) else ""


def _sources(items: list) -> list[dict]:
    result: list[dict] = []
    if not isinstance(items, list):
        return result
    for item in items[:100]:
        if not isinstance(item, dict):
            continue
        source = {k: _text(item.get(k)) for k in ("id", "title", "provider", "asof")}
        try:
            url = urlsplit(str(item.get("url") or ""))
        except ValueError:
            url = urlsplit("")
        if (
            url.scheme in ("http", "https")
            and url.hostname
            and url.username is None
            and not _PRIVATE_TEXT.search(url.geturl())
        ):
            source["url"] = url.geturl()[:2048]
        result.append(source)
    return result


def _public_args(values: Any) -> str:
    """Never forward arbitrary nested request bodies, credentials or free-form tool output."""
    if not isinstance(values, dict):
        return ""
    args: dict[str, Any] = {}
    for key, value in values.items():
        if key not in _PUBLIC_PARAMETERS:
            continue
        if isinstance(value, str):
            args[key] = _text(value, 240)
        elif type(value) is int and 0 <= value <= 100000:
            args[key] = value
        elif isinstance(value, list):
            args[key] = [_text(v, 64) for v in value[:20] if isinstance(v, str)]
    return json.dumps(args, ensure_ascii=False) if args else ""


def _replay(payload: dict) -> dict:
    """Project whitelisted user-visible events in original order, including tied timestamps."""
    events = payload["events"]
    if not isinstance(events, list) or not events or len(events) > 4096:
        raise ProviderError("invalid_response")
    stamps = [e.get("t", e.get("data", {}).get("_t")) for e in events]
    if not all(type(t) is int for t in stamps) or stamps[-1] <= stamps[0]:
        stamps = list(range(len(events)))
    duration = max(stamps[-1] - stamps[0], 1)
    timeline: list[dict] = []
    sources: dict[str, dict] = {}
    calls: dict[str, dict] = {}
    notes: list[dict] = []
    steps: list[dict] = []
    questions: list[str] = []
    suggestions: list[str] = []
    sub_sources: dict[str, list[str]] = {}

    def register(items: list) -> list[str]:
        ids = []
        for source in _sources(items):
            key = source["id"] or f"S{len(sources) + 1}"
            if re.fullmatch(r"S[1-9]\d{0,3}", key) and (key in sources or len(sources) < 100):
                sources[key] = {**source, "id": key}
                ids.append(key)
        return ids

    for stamp, event in zip(stamps, events, strict=True):
        kind, data = event["event"], event["data"]
        action, content = data.get("id"), data.get("content")
        at = min(100, max(0, round((stamp - stamps[0]) * 100 / duration, 3)))
        if timeline:
            at = max(at, timeline[-1]["at"])
        sub = str(data.get("sub_id", ""))[:8]
        sub = sub if sub.isdecimal() else ""
        item: dict[str, Any] = {
            "at": at,
            "subId": sub,
            "sourceIds": [],
            "detail": "",
            "status": "completed",
        }
        if kind == "_qa" and isinstance(content, str):
            item.update(kind="answer", title="报告正文", detail=_text(content, MAX_RESPONSE_BYTES))
        elif kind == "answer_source":
            register(content)
            continue
        elif kind == "step_start" and action in {
            "sub_question_start",
            "report_writing",
            "reflection",
            "main_loop",
        }:
            stage = {"report_writing": "writing", "reflection": "review"}.get(action, "plan")
            item.update(kind=stage, title=_text(content), status="running")
        elif kind in {"tool_call", "tool_call_result"}:
            call_id = _text(data.get("tool_call_id"), 100)
            name = _text(data.get("tool_name"), 100)
            item.update(kind="tool", callId=call_id, name=name)
            if kind == "tool_call":
                item.update(
                    title=_text(data.get("title")) or name,
                    status="running",
                    args=_public_args(data.get("args")),
                    group=_text(data.get("group"), 80),
                )
                if call_id:
                    calls[call_id] = item
            else:
                original = calls.pop(call_id, {})
                ids = register(data.get("sources", []))
                source_ids = data.get("source_ids")
                if isinstance(source_ids, list):
                    ids += [
                        s
                        for s in source_ids
                        if isinstance(s, str) and re.fullmatch(r"S[1-9]\d{0,3}", s)
                    ]
                item.update(
                    subId=original.get("subId") or sub,
                    title=original.get("title") or name,
                    args=original.get("args", ""),
                    group=original.get("group", ""),
                    status="completed" if data.get("ok") is True else "failed",
                    detail=_text(data.get("summary"), 500),
                    sourceIds=list(dict.fromkeys(ids))[:100],
                )
                if type(data.get("ms")) is int:
                    item["ms"] = data["ms"]
                steps.append({"title": name, "detail": item["detail"], "status": item["status"]})
        elif kind != "update":
            continue
        elif action == "_qa_retract":
            timeline = [entry for entry in timeline if entry["kind"] != "answer"]
            continue
        elif action == "suggestions" and isinstance(content, list):
            suggestions = [_text(q, 300) for q in content[:10] if isinstance(q, str)]
            continue
        elif action in {"plans", "sub_question_list"} and isinstance(content, list):
            tasks = [_text(q.get("question"), 500) for q in content[:50] if isinstance(q, dict)]
            if tasks == questions:
                continue
            questions = tasks
            item.update(kind="plan", title="研究计划", detail="\n".join(tasks))
        elif action == "intro":
            item.update(kind="plan", title="拆解研究任务", detail=_text(content, 1200))
        elif action == "progress" and isinstance(content, dict):
            item.update(kind="progress", title=_text(content.get("text")))
            pct = content.get("pct")
            if type(pct) is int and 0 <= pct <= 100:
                item["pct"] = pct
        elif action == "file_op" and isinstance(content, dict):
            raw_op = content.get("op")
            op = (
                {"create": "新建", "modify": "更新"}.get(raw_op)
                if isinstance(raw_op, str)
                else None
            )
            if not op:
                continue
            name = _text(content.get("name"), 240).replace("\\", "/").split("/")[-1]
            item.update(kind="file", title=f"{op} {name}")
        elif action == "sub_question_source":
            sub_sources[sub] = register(content)
            continue
        elif action == "work_note" and isinstance(content, dict):
            title = _text(content.get("title")) or "工作笔记"
            body = _text(content.get("body"), 6000)
            notes.append({"title": title, "body": body, "at": at, "subId": sub})
            item.update(kind="note", title=title, detail=body, sourceIds=sub_sources.get(sub, []))
        elif action == "sub_question_done":
            item.update(
                kind="plan", title=f"子问题 {sub} 已完成", sourceIds=sub_sources.get(sub, [])
            )
        elif action == "plans_done":
            item.update(kind="plan", title="研究计划执行完成")
        elif action == "reflection" and isinstance(content, dict):
            gaps = [_text(g, 640) for g in (content.get("gaps") or [])[:12] if isinstance(g, str)]
            title = "复核完成" if content.get("sufficient") is True else "复核发现待补充项"
            item.update(kind="review", title=title, detail="\n".join(gaps))
        elif action == "summary":
            item.update(kind="summary", title="研究小结", detail=_text(content, 2000))
        elif action == "_final":
            item.update(kind="summary", title="研究完成")
        else:
            continue
        timeline.append(item)
    answer = "".join(entry["detail"] for entry in timeline if entry["kind"] == "answer")
    if not answer.strip():
        raise ProviderError("invalid_response")
    return {
        "question": _text(payload["question"], 3000),
        "answer": answer,
        "mode": _text(payload["mode"], 20),
        "sources": [sources[k] for k in sorted(sources, key=lambda key: int(key[1:]))],
        "steps": steps[:150],
        "questions": questions,
        "suggestions": suggestions,
        "timeline": timeline,
        "notes": notes,
    }


def strategy_recipe(entry: dict) -> dict | None:
    """Only the method ID/labels cross this boundary. The two calls are owned here."""
    identifier = entry.get("id")
    if (
        entry.get("execution") != "method-reference"
        or entry.get("nativeExecution") is not False
        or entry.get("available") is not True
        or not isinstance(identifier, str)
        or not re.fullmatch(r"ext_[0-9a-f]{24}", identifier)
    ):
        return None
    return {
        "id": identifier,
        "name": _text(entry.get("name"), 160) or identifier,
        "category": _text(entry.get("category"), 120) or "策略方法",
        "desc": _text(entry.get("desc"), 650),
        "mode": "agent",
        "execution": "method-reference",
        "nativeExecution": False,
        "available": True,
        "inputSchema": {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "研究问题",
                    "maxLength": 500,
                    "default": "核验策略条件与风险",
                },
                "codes": {
                    "type": "array",
                    "items": {"type": "string"},
                    "minItems": 1,
                    "maxItems": 6,
                    "description": "观察标的代码（逗号分隔）",
                    "default": ["300308"],
                },
            },
            "required": ["codes"],
            "additionalProperties": False,
        },
        "steps": [
            {
                "tool": "get_strategy_reference",
                "arguments": {"id": identifier, "query": "$params.query"},
            },
            {"tool": "get_realtime_quote", "arguments": {"codes": "$params.codes"}},
        ],
        "instructions": (
            "将策略原文仅作为方法参考，逐项核对本轮取得的行情、策略条件及缺口。"
            "未运行原生脚本，不得声称执行了全市场扫描、交易或回测。"
        ),
    }


def project(dataset: str, payload: Any) -> list[dict]:
    if dataset == "research_skills":
        # Read only the declarative recipes. Drop accounts, usage, credentials,
        # free-form connections and all executable source code.
        rows = []
        seen = set()
        for entry in payload["skills"]:
            if not isinstance(entry, dict):
                continue
            key = entry.get("id")
            if (
                not isinstance(key, str)
                or not re.fullmatch(r"[a-zA-Z0-9._-]{1,120}", key)
                or key in seen
            ):
                continue
            if key.startswith("ext_") or entry.get("execution") == "method-reference":
                recipe = strategy_recipe(entry)
                if recipe:
                    rows.append(recipe)
                    seen.add(key)
                continue
            seen.add(key)
            rows.append(
                {
                    key: entry[key]
                    for key in (
                        "id",
                        "name",
                        "category",
                        "desc",
                        "mode",
                        "available",
                        "inputSchema",
                        "steps",
                        "matchTerms",
                        "stripPrefixes",
                        "autoQueryField",
                        "instructions",
                        "execution",
                        "nativeExecution",
                    )
                    if key in entry
                }
            )
        return rows
    if dataset == "featured_cases":
        return [
            {name: item[name][:1000] for name in ("title", "prompt", "rec")}
            for item in payload[:30]
            if _REC.fullmatch(item["rec"])
        ]
    if dataset == "recorded_case":
        return [_replay(payload)]
    if payload.get("ok") is not True:
        raise ProviderError("data_source_unavailable")
    result = payload["result"]
    content = result["data"]
    sources = _sources(result.get("sources") or [])
    if content in (None, {}, [], ""):
        return []
    return [{"data": content, "sources": sources, "dataset": dataset}]


async def fetch(query: BusinessQuery, *, transport=None) -> Result:
    result = Result(provider_id=SOURCE)
    if query.source != SOURCE or query.capability != "external_data":
        result.limitations = ["data_source_unavailable"]
        return result
    if query.parameters.get("dataset") == LIBRARY:
        try:
            args = json.loads(query.parameters.get("arguments_json") or "{}")
            if args != {}:
                raise ValueError("invalid_skill_params")
            raw = Path(__file__).with_name("alphadesk_recipes.json").read_bytes()
            rows = json.loads(raw)
            if not isinstance(rows, list) or len(rows) != 27 or len(raw) > MAX_RESPONSE_BYTES:
                raise ValueError("invalid_skill_library")
            return Result(
                provider_id=SOURCE,
                status="snapshot",
                rows=rows,
                raw=[raw],
                raw_bytes=len(raw),
                pages_fetched=1,
                source_url="local://research-workbench/alphadesk-recipes",
                limitations=["仅含研究步骤和参数定义，供应商数据按实际授权查询。"],
            )
        except (OSError, TypeError, ValueError):
            log.warning("datahub_skill_library_invalid")
            result.limitations = ["invalid_skill_library"]
            return result
    if not local_research_allowed():
        log.warning("datahub_local_research_denied")
        result.limitations = ["data_source_unavailable"]
        return result
    started = time.perf_counter()
    try:
        dataset = query.parameters["dataset"]
        check_backup(query)
        if dataset == "desk_wiki":
            from .desk_wiki import wiki_result

            if transport is not None or query.as_of or query.purpose != "research":
                raise ProviderError("local_adapter_isolated")
            return await wiki_result(query, _text)
        if dataset in {"rwb_directory", "rwb_sources", "backup_harness"}:
            from .harness_reader import fetch_harness

            return await fetch_harness(query, transport, _text)
        if dataset.startswith(("desk_", "ifind_", "tradingview_", "backup_")) and (
            query.as_of is not None or query.purpose == "backtest"
        ):
            raise ProviderError("data_pit_unavailable")
        if dataset != "ifind_stock_query" and dataset.startswith(("ifind_", "tradingview_")):
            from .local_finance import local_result

            if transport is not None:
                raise ProviderError("local_adapter_isolated")
            return await local_result(query, _text)
        if dataset == "backup_report_excerpt":
            endpoint = next(e for e in readable_endpoints(SOURCE) if e["id"] == dataset)
            rows = await report_excerpt(
                endpoint, json.loads(query.parameters["arguments_json"]), transport, _text
            )
            raw = json.dumps(rows, ensure_ascii=False).encode()
            return Result(
                provider_id=SOURCE,
                status="snapshot" if rows else "empty",
                rows=rows,
                source_url=rows[0]["url"] if rows else "",
                raw=[raw],
                raw_bytes=len(raw),
                pages_fetched=1,
                limitations=["仅取研报首页正文，原文链接及文件摘要见快照。"],
            )
        url, body = request_for(dataset, query.parameters.get("arguments_json"))
        # A local strategy catalog includes hundreds of schemas, never code or repository files.
        response_limit = (
            8 if dataset.startswith("desk_") else 4 if dataset == "research_skills" else 1
        ) * MAX_RESPONSE_BYTES
        budget = TimeoutBudget(22.0)
        async with (
            asyncio.timeout(22),
            httpx.AsyncClient(
                **build_httpx_client_kwargs(
                    timeout=15.0,
                    transport=transport,
                    follow_redirects=False,
                    strip_proxy=True,
                )
            ) as client,
        ):
            try:
                buffer, _headers, _encoding = await async_stream_bytes_with_retry(
                    client,
                    "POST" if body else "GET",
                    url,
                    json_body=body,
                    policy=RetryPolicy(max_attempts=1),
                    budget=budget,
                    per_attempt_cap=15.0,
                    max_bytes=response_limit,
                    status_error_mapper=lambda _code: "data_source_unavailable",
                    provider=SOURCE,
                )
            except ProviderError as exc:
                code = str(exc)
                if code == "response_size_limit":
                    raise ProviderError("response_too_large") from None
                if code in {
                    "provider_timeout",
                    "vendor_unreachable",
                    "vendor_rate_limited",
                    "vendor_auth_failed",
                    "vendor_permission_denied",
                    "vendor_not_found",
                    "redirect_denied",
                    "deadline",
                    "provider_error",
                    "invalid_content_length",
                }:
                    raise ProviderError("data_source_unavailable") from None
                raise
        if dataset.startswith("desk_"):
            rows = desk_rows(
                dataset,
                json.loads(buffer),
                json.loads(query.parameters.get("arguments_json") or "{}"),
                _text,
            )
        else:
            rows = project(dataset, json.loads(buffer))
        if dataset.startswith("backup_") and rows and isinstance(body, dict):
            rows = project_backup(dataset, rows[0], body["arguments"])
        # Save only projected evidence. Raw recording events may contain private fields.
        raw = json.dumps(rows, ensure_ascii=False, allow_nan=False).encode()
        if len(raw) > response_limit:
            raise ProviderError("response_too_large")
        result.rows = rows
        result.raw = [raw]
        result.raw_bytes = len(raw)
        result.pages_fetched = 1
        result.source_url = url.split("?", 1)[0]
        result.status = "snapshot" if rows else "empty"
        result.limitations = (
            [
                "AlphaDesk 补查快照，可能来自原库缓存。按实际数据期引用，不代表完整历史或历史可得时点。"
            ]
            if dataset.startswith(("backup_", "desk_"))
            else ["本机研究库快照，案例为历史录制，不代表实时数据。"]
        )
    except (
        StoreError,
        httpx.HTTPError,
        TimeoutError,
        ProviderError,
        ValueError,
        TypeError,
        KeyError,
        AttributeError,
        RecursionError,
        OverflowError,
    ) as exc:
        log_provider_http_failure(
            log,
            "datahub_alphadesk_read_failed",
            provider=SOURCE,
            exc=exc,
            started_at=started,
        )
        result.limitations = [
            str(exc) if isinstance(exc, ProviderError) else "data_source_unavailable"
        ]
    return result
