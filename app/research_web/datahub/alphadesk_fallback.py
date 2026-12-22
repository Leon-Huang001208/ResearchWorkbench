"""Bounded, turn-local alternate reads for transient FinGPT source failures."""

import asyncio
import math
import re
from calendar import monthrange
from contextvars import ContextVar
from datetime import UTC, date, datetime

from core.observability import get_logger

from ..store import StoreError
from .external_sources import local_research_allowed
from .providers import ProviderError, cn_stock_identity, numeric
from .task_contracts import business_query

log = get_logger(__name__)
TRANSIENT = frozenset({
    "provider_busy", "vendor_busy", "datahub_busy", "provider_timeout", "vendor_unreachable",
    "vendor_rate_limited", "deadline", "data_query_deadline", "timeout",
})
MACRO = {
    "cpi": ("CPI 同比", "%", "NATIONAL_SAME"),
    "pmi": ("制造业 PMI", "指数", "MAKE_INDEX"),
    "m2": ("M2 同比", "%", "BASIC_CURRENCY_SAME"),
    "gdp": ("GDP 累计同比", "%", "SUM_SAME"),
}
# These aliases are inventory entries, not new tools for a model to invoke.
_admitted = ContextVar("fingpt_backup_query", default=None)


def check_backup(query):
    if query.source == "ext_alphadesk" and str(query.parameters.get("dataset")).startswith("backup_"):
        if (
            not local_research_allowed() or query.as_of is not None or query.purpose != "research"
            or _admitted.get() != query.fingerprint(include_refresh=True)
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
        set(args) <= {"query", "limit", "source"} and (args.get("query") or "").strip()
    ):
        dataset = "backup_news" if name == "get_financial_news" else "backup_reports"
        return dataset, {"query": args["query"], "limit": min(20, args.get("limit", 20))}
    return None


def backup_request(dataset, args):
    """Revalidate at the provider boundary. Never forward chat history or raw error strings."""
    if dataset == "backup_cn_macro" and not args:
        return "get_macro_overview", {"country": "cn"}
    if dataset == "backup_stock_quote" and set(args) == {"codes"}:
        codes = args["codes"]
        if isinstance(codes, list) and 1 <= len(codes) <= 10:
            return "get_realtime_quote", {"codes": [cn_stock_identity(c) for c in codes]}
    stock = {
        "backup_stock_financials": ("get_financial_data", {"periods": 6}),
        "backup_stock_kline": ("get_historical_k_data", {"days": 60}),
        "backup_announcements": ("get_stock_announcements", {"days": 30}),
    }
    if dataset in stock and set(args) == {"code"}:
        tool, options = stock[dataset]
        return tool, {"code": cn_stock_identity(args["code"]), **options}
    if dataset in {"backup_news", "backup_reports"} and set(args) == {"query", "limit"}:
        text, limit = args["query"], args["limit"]
        if (type(limit) is int and 1 <= limit <= 20 and isinstance(text, str)
                and re.fullmatch(r"[\w .\-、（）]{1,80}", text) and text.strip()):
            if dataset == "backup_reports":
                return "search_reports", {**args, "sort": "latest"}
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
    if dataset in {"backup_stock_kline", "backup_stock_financials"}:
        if data.get("code") != args["code"]:
            return []
    items = data.get("rows") if isinstance(data, dict) else data
    if not isinstance(items, list):
        return []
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
            if not isinstance(doc, dict) or not isinstance(doc.get("title"), str) or not doc["title"].strip():
                continue
            src = sources[index] if dataset == "backup_news" and index < len(sources) else sources[0]
            rows.append({
                "title": doc["title"][:240], "publisher": doc.get("broker") or src["provider"],
                "published_at": doc.get("date") or (src.get("asof") if dataset == "backup_news" else None),
                "url": doc.get("page") or doc.get("url") or src.get("url"),
                "content": str(doc.get("text") or "")[:360], "dataset": dataset,
            })
        return rows
    return [{"data": clean, "sources": sources[:1], "dataset": dataset}]


def failure_reason(manifest):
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
    if dataset == "backup_cn_macro":
        call_id = "qa:" + turn.receipt["delivery"]["task_id"] + ":cn"
    else:
        call_id += ":alt"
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
            async with asyncio.timeout(10.5):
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
