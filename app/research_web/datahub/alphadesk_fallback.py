"""Bounded, turn-local alternate reads for transient FinGPT source failures."""

import asyncio
import hashlib
import json
import math
import re
from calendar import monthrange
from contextvars import ContextVar
from datetime import UTC, date, datetime

from core.observability import get_logger

from ..store import StoreError
from .desk_sources import report_rows
from .external_sources import local_research_allowed
from .harness_reader import ALLOWED as HARNESS_READS
from .providers import ProviderError, cn_stock_identity, numeric
from .task_contracts import business_query

log = get_logger(__name__)
TRANSIENT = frozenset({
    "provider_busy", "vendor_busy", "datahub_busy", "provider_timeout", "vendor_unreachable",
    "vendor_rate_limited", "deadline", "data_query_deadline", "timeout",
})
SUPPLEMENT = TRANSIENT | {
    "data_capability_unavailable", "data_capability_not_integrated", "data_empty",
    "data_partial", "http_429", "http_502", "http_503", "http_504",
}
MACRO = {
    "cpi": ("CPI 同比", "%", "NATIONAL_SAME"),
    "pmi": ("制造业 PMI", "指数", "MAKE_INDEX"),
    "m2": ("M2 同比", "%", "BASIC_CURRENCY_SAME"),
    "gdp": ("GDP 累计同比", "%", "SUM_SAME"),
}
# These aliases are inventory entries, not new tools for a model to invoke.
_admitted = ContextVar("fingpt_backup_query", default=None)


def check_backup(query):
    if (
        query.source == "ext_alphadesk"
        and str(query.parameters.get("dataset")).startswith("backup_")
        and (
            not local_research_allowed()
            or query.as_of is not None
            or query.purpose != "research"
            or _admitted.get() != query.fingerprint(include_refresh=True)
        )
    ):
        raise StoreError("仅允许本机问答在来源暂时故障后补查", "data_outside_declared_scope", 403)


def backup_spec(name, args, query):
    """No model-selected destinations, frozen cutoffs, other markets or pinned sources."""
    if (query.as_of is not None or query.purpose != "research" or query.required_semantics
            or args.get("source", "auto") != "auto" or not local_research_allowed()):
        return None
    p = query.parameters
    if (name == "get_economic_series" and query.capability == "factor_macro"
            and set(args) <= {"series", "start_date", "end_date"} and p.get("series") in MACRO):
        return "backup_cn_macro", {}
    if name == "get_stock_quote" and query.source == "auto" and set(args) <= {
        "assets", "fields", "view", "refresh"
    } and args.get("view", "snapshot") == "snapshot" and 1 <= len(p.get("assets", [])) <= 10:
        return "backup_stock_quote", {"codes": p["assets"]}
    if name == "get_stock_financials" and args.get("dataset") == "financial_highlights" and (
        args.get("asset") and set(args) <= {"asset", "dataset", "page"} and args.get("page", 1) == 1
    ):
        return "backup_stock_financials", {"code": args["asset"]}
    if (name == "get_stock_kline" and query.source == "auto" and p.get("adjustment") == "qfq"
            and p.get("frequency") == "daily" and p.get("asset_type") == "stock"):
        return "backup_stock_kline", {"code": p["asset"]}
    if (name == "search_announcements" and args.get("asset")
            and args.get("view", "disclosure_list") == "disclosure_list"
            and set(args) <= {"asset", "view", "limit", "page"} and args.get("page", 1) == 1):
        return "backup_announcements", {"code": args["asset"]}
    if name in {"get_financial_news", "search_research_reports"} and (
        set(args) <= {"query", "limit", "source", "start_date", "end_date", "asset"}
    ):
        term = (args.get("query") or (args.get("asset") or "").split(".")[0]).strip()
        if not valid_term(term) or (args.get("asset") and args.get("query")):
            return None
        dataset = "backup_news" if name == "get_financial_news" else "backup_reports"
        return dataset, {"query": term, "limit": min(20, args.get("limit", 20))}
    return None


def valid_term(term):
    return (isinstance(term, str) and re.fullmatch(r"[\w .\-、（）]{1,80}", term)
            and term.strip() and not re.search(r"(?i)rwb_pat_|sk-|bearer|token|password|1[3-9]\d{9}", term))


def index_candidates(args):
    """Global snapshots cannot preserve the membership of a named index set."""
    if not args.get("index") or set(args) - {"index", "refresh", "source"} or args.get("source", "auto") != "auto":
        return []
    params = {"query": args["index"] + " 指数行情"}
    return [("backup_index_sector", params), ("ifind_index", {"tool": "index_data", "params": params})]


def alternatives(name, args, query):
    """Exhaust relevant independent datasets, never retry denied/pinned or PIT requests."""
    if (query.as_of or query.purpose != "research" or args.get("source", "auto") != "auto"
            or query.source == "ext_alphadesk" or not local_research_allowed()):
        return []
    spec = backup_spec(name, args, query)
    result = [spec] if spec else []
    code = args.get("asset", "")
    if spec and spec[0] in {"backup_news", "backup_reports"}:
        params = spec[1]
        term = params["query"]
        if spec[0] == "backup_reports":
            window = {k: str(date.fromisoformat(args[v])) for k, v in (("from","start_date"), ("to","end_date")) if args.get(v)}
            result = [
                ("desk_reports", {"q": term, "all": "1", **window}), spec,
                ("desk_local_reports", {"q": term, "size": params["limit"]}),
            ]
        else:
            result.extend([
                ("backup_news_search", params), ("backup_flash", params),
                ("desk_news", {"q": term, "limit": params["limit"]}),
                ("ifind_news", {"tool": "search_news", "params": {"query": term, "size": min(10, params["limit"])}}),
            ])
    elif name == "get_index_quote" and not query.required_semantics:
        result.extend(index_candidates(args))
    elif name == "get_economic_calendar" and not args:
        result.append(("desk_calendar", {}))
    elif name == "get_economic_series" and args.get("series", "").startswith("us_"):
        series = {"us_dff":"DFF", "us_dgs10":"DGS10", "us_cpi":"CPIAUCSL",
                  "us_unrate":"UNRATE", "us_sofr":"SOFR"}.get(args["series"])
        if series:
            result.append(("backup_macro_edb", {"series": series}))
    elif name == "get_industry_chain_metrics" and valid_term(args.get("query")):
        result.extend([("desk_industry_graph", {"q": args["query"], "limit": 20}),
                       ("backup_index_sector", {"query": args["query"] + " 板块成分"})])
    elif spec and spec[0] == "backup_stock_quote":
        codes = spec[1]["codes"]
        if all(re.fullmatch(r"\d{6}\.(SH|SZ)", c) for c in codes):
            syms = ",".join(("SSE:" if c.endswith("SH") else "SZSE:") + c[:6] for c in codes)
            result.append(("desk_quotes", {"syms": syms}))
    elif name == "get_fund_detail" and re.fullmatch(r"\d{6}", args.get("code") or ""):
        if args.get("dataset", "profile") == "profile":
            result.append(("desk_fund", {"fund": args["code"]}))
    elif re.fullmatch(r"[036]\d{5}\.(SH|SZ)", code or ""):
        if spec and spec[0] == "backup_announcements":
            result.append(("ifind_news", {"tool": "search_notice", "params": {"query": code + " 上市公司公告", "size": 8}}))
        indicator = {
            "get_stock_financials": ("get_stock_financials", "营业收入 归母净利润 扣非净利润 毛利率"),
            "get_stock_profile": ("get_stock_info", "主营业务"),
            "get_stock_risk_metrics": ("get_risk_indicators", "波动率 最大回撤 Beta"),
            "get_stock_holders_events": ("get_stock_shareholders", "前十大股东 持股数量"),
        }.get(name)
        if indicator and (name != "get_stock_financials" or spec):
            tool, terms = indicator
            if tool == "get_stock_shareholders" and args.get("dataset") == "events":
                tool, terms = "get_stock_events", "上市公司重大事件"
            payload = {"query": code + " " + terms}
            result.extend([("backup_stock_indicators", {"tool": tool, **payload}),
                           ("ifind_stock", {"tool": tool, "params": payload})])
    elif name in {"get_stock_profile", "get_stock_financials", "get_stock_quote"}:
        assets = args.get("assets", [code])
        if len(assets) == 1 and re.fullmatch(r"(?:[A-Z.]{1,8}\.US|\d{5}\.HK)", assets[0] or ""):
            symbol = assets[0].rsplit(".", 1)[0]
            if assets[0].endswith(".HK"):
                symbol = "HKEX:" + symbol
            result.append(("desk_company", {"symbol": symbol}))
    if (name in HARNESS_READS and "arguments_json" not in args
            and not query.required_semantics and name != "get_economic_series"
            and (not args.get("query") or valid_term(args["query"]))):
        # Verified remote research library and consensus are independent of the
        # public report index. Let those searches start before the other reads.
        item = ("backup_harness", {"tool": name, "arguments": args})
        if name in {"search_research_reports", "get_stock_consensus"}:
            result.insert(0, item)
        else:
            result.append(item)
    return result


def company_periods(rows, asset):
    """Match identical report periods. Don't compute growth from a loss or zero base."""
    by_date = {str(row["REPORTDATE"])[:10]: row for row in rows
               if row.get("REPORTDATE") and str(row.get("SECURITY_CODE")) == str(asset)[:6]}
    items = []
    for period in sorted(by_date, reverse=True)[:4]:
        date.fromisoformat(period)
        other = by_date.get(str(int(period[:4]) - 1) + period[4:], {})
        row = by_date[period]
        item = {"证券": asset, "累计报告期": period, "加权ROE(%)": row.get("WEIGHTAVG_ROE")}
        for field, label in (("TOTAL_OPERATE_INCOME", "营收"), ("PARENT_NETPROFIT", "归母净利润")):
            value, prior = numeric(row.get(field)), numeric(other.get(field))
            if value is None:
                continue
            item[label + "(亿元)"] = round(value / 1e8, 3)
            if prior is not None:
                item["上年同期" + label + "(亿元)"] = round(prior / 1e8, 3)
                if prior > 0:
                    item[label + "同比(%)"] = round((value / prior - 1) * 100, 2)
        items.append(item)
    return items


def backup_request(dataset, args):
    """Revalidate at the provider boundary. Never forward chat history or raw error strings."""
    if dataset == "backup_cn_macro" and not args:
        return "get_macro_overview", {"country": "cn"}
    if (
        dataset == "backup_macro_edb" and set(args) == {"series"}
        and args["series"] in {"DFF", "DGS10", "CPIAUCSL", "UNRATE", "SOFR"}
    ):
        return "get_macro_data", {"query": "美国经济指标 " + args["series"], "fred_series": args["series"]}
    if dataset == "backup_index_sector" and set(args) == {"query"} and valid_term(args["query"]):
        return "get_index_sector_data", args
    if (
        dataset == "backup_stock_indicators" and set(args) == {"query", "tool"} and valid_term(args["query"])
        and args["tool"] in {"get_stock_summary", "search_stocks", "get_stock_performance", "get_stock_info",
                            "get_stock_shareholders", "get_stock_financials", "get_risk_indicators",
                            "get_stock_events", "get_esg_data"}
    ):
        return "ifind_stock_query", args
    if dataset == "backup_stock_quote" and set(args) == {"codes"}:
        codes = args["codes"]
        if isinstance(codes, list) and 1 <= len(codes) <= 10:
            return "get_realtime_quote", {"codes": [cn_stock_identity(c) for c in codes]}
    stock = {
        "backup_stock_financials": ("get_financial_data", {"periods": 6}),
        "backup_stock_kline": ("get_historical_k_data", {"days": 60}),
        "backup_announcements": ("get_stock_announcements", {"days": 30}),
        "backup_technical": ("get_technical_indicators", {}),
    }
    if dataset in stock and set(args) == {"code"}:
        tool, options = stock[dataset]
        return tool, {"code": cn_stock_identity(args["code"]), **options}
    if dataset in {"backup_news", "backup_reports", "backup_flash", "backup_news_search"} and set(args) == {"query", "limit"}:
        text, limit = args["query"], args["limit"]
        if (type(limit) is int and 1 <= limit <= 20 and isinstance(text, str)
                and re.fullmatch(r"[\w .\-、（）]{1,80}", text) and text.strip()):
            if dataset == "backup_reports":
                return "search_reports", {**args, "sort": "latest"}
            if dataset == "backup_flash":
                return "get_news_flash", {"keyword": text, "limit": limit}
            if dataset == "backup_news_search":
                return "search_news_notices", {"query": text, "days": 30, "type": "news", "size": min(10, limit)}
            return "get_news_feed", args
    raise ProviderError("external_parameters_invalid")


def macro_rows(data, sources):
    """AlphaDesk returns month-start reference stamps, not release dates."""
    result = []
    for key, (title, unit, _) in MACRO.items():
        entry = data.get("series", {}).get(key) or {}
        if not isinstance(entry, dict) or entry.get("name") != title:
            continue
        if entry.get("unit") != ("" if key == "pmi" else unit):
            continue
        values = {}
        for pair in (entry.get("data") or [])[-40:]:
            if not isinstance(pair, list) or len(pair) != 2:
                continue
            raw, value = pair
            if type(value) not in (int, float) or not math.isfinite(value):
                continue
            try:
                stamp = date.fromisoformat(raw)
            except (TypeError, ValueError):
                continue
            last = stamp.replace(day=monthrange(stamp.year, stamp.month)[1])
            if (stamp.day not in {1, last.day} or last > date.today()
                    or (key == "gdp" and stamp.month % 3)):
                continue
            if last.isoformat() in values:
                values.clear()
                break
            values[last.isoformat()] = value
        if values:
            result.append({"series": key, "metric": title, "unit": unit,
                           "observations": sorted(values.items(), reverse=True), "sources": sources})
    return result


def project_backup(dataset, row, args):
    """Freeze only usable observations and their actual publishers, never a vendor error."""
    data, sources = row["data"], row["sources"]
    if not sources or not sources[0].get("provider"):
        return []
    if dataset == "backup_cn_macro":
        return macro_rows(data, sources)
    if dataset in {"backup_index_sector", "backup_technical", "backup_stock_indicators"}:
        return [row] if isinstance(data, dict) and not data.get("error") else []
    if isinstance(data, dict) and data.get("markdown"):
        if "指标搜索" in sources[0]["title"]:
            return []
        return [row]
    if (
        dataset in {"backup_stock_kline", "backup_stock_financials"}
        and data.get("code") != args["code"]
    ):
        return []
    items = data.get("rows") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
    if dataset == "backup_reports":
        return report_rows(items, args)
    if dataset == "backup_macro_edb":
        return [{"series": args["fred_series"], "date": r["date"], "value": r["value"], "sources": sources}
                for r in reversed(items) if isinstance(r, dict) and r.get("date") and r.get("value") is not None]
    if dataset == "backup_stock_kline":
        if data.get("columns") != ["date", "open", "high", "low", "close", "volume"]:
            return []
        # The original service also serves unadjusted iFinD bars. Never conflate them.
        if "前复权" not in sources[0]["title"] or data.get("adjust") not in (None, "前复权"):
            return []
        bars = []
        for item in items[-30:]:
            if isinstance(item, list) and len(item) == 6:
                stamp = date.fromisoformat(item[0])
                if stamp <= date.today() and (numeric(item[4]) or 0) > 0:
                    bars.append([stamp.isoformat(), *[numeric(v) for v in item[1:]]])
        if not bars:
            return []
        clean = {"code": args["code"], "adjust": "前复权", "columns": data["columns"], "rows": bars}
    elif dataset == "backup_stock_quote":
        quotes = [
            r for r in items if isinstance(r, dict) and r.get("code") in args["codes"]
            and (numeric(r.get("price")) or 0) > 0 and r.get("time")
        ]
        if not quotes:
            return []
        clean = {"rows": quotes, "missing_codes": sorted(set(args["codes"]) - {r["code"] for r in quotes})}
    elif dataset == "backup_stock_financials":
        rows = [
            r for r in items[:6] if isinstance(r, dict) and r.get("period")
            and any(numeric(r.get(k)) is not None for k in ("revenueYi", "netProfitYi"))
        ]
        if not rows:
            return []
        clean = {"code": args["code"], "unit": data.get("unit"), "rows": rows}
    else:
        rows = []
        for index, doc in enumerate(items[:20]):
            if not isinstance(doc, dict):
                continue
            title = doc.get("title") or doc.get("text") or ""
            if not isinstance(title, str) or not title.strip():
                continue
            src = sources[index] if dataset == "backup_news" and index < len(sources) else sources[0]
            rows.append({
                "title": title.strip()[:240], "publisher": doc.get("broker") or src["provider"],
                "published_at": doc.get("date") or doc.get("time") or (src.get("asof") if dataset == "backup_news" else None),
                "url": doc.get("page") or doc.get("url") or src.get("url"),
                "content": str(doc.get("text") or "")[:360], "dataset": dataset,
            })
        return rows
    return [{"data": clean, "sources": sources[:1], "dataset": dataset}]


def failure_reason(manifest):
    if manifest.get("status") == "empty":
        return "data_empty"
    if manifest.get("status") == "partial" and not manifest.get("data_success"):
        return "data_partial"
    if manifest.get("status") != "failed" or manifest.get("data_success"):
        return None
    # Only an execution failure qualifies. Skipped candidates may lack permissions.
    attempts = [a for a in manifest.get("attempted_sources", []) if a.get("stage") == "execution"]
    if attempts and attempts[-1].get("failure_code"):
        code = attempts[-1]["failure_code"]
        return code if code in TRANSIENT else None
    return next((c for c in manifest.get("limitations", []) if c in TRANSIENT), None)


async def read_backup(turn, spec, call_id):
    dataset, args = spec
    # Same receipt ID joins the in-flight DataHub task; a later caller is reauthorized
    # against the completed receipt. No shared cache across turns, sessions or accounts.
    identity = json.dumps([dataset, args], sort_keys=True).encode()
    call_id = "alt:" + hashlib.sha256(turn.receipt["delivery"]["task_id"].encode() + identity).hexdigest()[:40]
    try:
        if call_id not in turn.backup_calls:
            turn.reserve_call()
            turn.backup_calls.add(call_id)
        _, query = business_query("query_external_dataset", {
            "request_id": call_id, "source": "ext_alphadesk", "dataset": dataset,
            "arguments_json": args,
        })
        query = query.model_copy(update={"refresh": True})
        token = _admitted.set(query.fingerprint(include_refresh=True))
        try:
            async with asyncio.timeout(15 if dataset == "backup_harness" else 10.5):
                manifest = await turn.service.datahub.query(turn.sid, call_id, query)
        finally:
            _admitted.reset(token)
        if manifest.get("data_success") and manifest.get("provider") == "ext_alphadesk":
            return manifest
    except (TimeoutError, StoreError, ProviderError, OSError, ValueError) as exc:
        log.warning("fingpt_backup_unavailable", dataset=dataset, error_type=type(exc).__name__)
    return None


def macro_sample(rows, params):
    """Keep the snapshot row identity even when the caller requested only part of the series."""
    key = params["series"]
    for index, row in enumerate(rows):
        if row.get("series") != key:
            continue
        periods = [p for p in row["observations"] if params["start_date"] <= p[0] <= params["end_date"]]
        if periods:
            return index, [{"date": day, "metric": row["metric"], "unit": row["unit"], "value": value}
                           for day, value in periods]
    return None, []


def recent_macro(turn, query):
    """Last resort: reauthorize a recent, overlapping primary capture from this session only."""
    hub = turn.service.datahub
    p = query.parameters
    for item in hub.list(turn.sid):
        prior = item.get("query", {})
        if (item.get("provider") != "akshare" or item.get("status") not in {"snapshot", "complete"}
                or prior.get("capability") != "factor_macro" or prior.get("as_of")
                or prior.get("parameters", {}).get("series") != p["series"]
                or item.get("provider_metadata", {}).get("quality_accepted") is not True):
            continue
        age = (datetime.now(UTC) - datetime.fromisoformat(item["retrieved_at"])).total_seconds()
        if not 0 <= age <= 86400:
            continue
        hub._authorize_query(
            turn.sid, query, cached=True, provider="akshare",
            authorization_fingerprint=item.get("authorization_fingerprint"),
        )
        values = hub.rows(turn.sid, item["dataset_id"], limit=500)["items"]
        selected = [row for row in values if p["start_date"] <= row["date"] <= p["end_date"]
                    and row.get(MACRO[p["series"]][2]) is not None]
        if selected:
            return item, selected[:20]
    return None
