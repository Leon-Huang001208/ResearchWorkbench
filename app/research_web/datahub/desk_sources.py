"""Read-only AlphaDesk market endpoints. Endpoint paths come only from the inventory."""

import asyncio
import hashlib
import io
import re
from datetime import date
from urllib.parse import urlencode

import httpx

from core.observability import get_logger

from .providers import ProviderError

log = get_logger(__name__)
_ORIGIN = "http://127.0.0.1:3010/api/"
_SYMBOL = r"(?:[A-Z]{2,12}:)?[A-Z0-9][A-Z0-9._-]{0,19}"
_PATTERNS = {
    "sym": _SYMBOL, "symbol": _SYMBOL, "symbols": _SYMBOL + r"(?:," + _SYMBOL + r"){0,19}",
    "syms": _SYMBOL + r"(?:," + _SYMBOL + r"){0,19}", "code": r"[A-Z]{1,3}\d{3,4}",
    "codes": r"\d{6}(?:,\d{6}){0,19}", "board": r"BK[0-9]{4}", "theme": r"BK[0-9]{6}",
    "fund": r"[0-9]{6}", "secid": r"[0-9]{1,3}\.[A-Za-z0-9]{1,12}",
    "id": r"[A-Za-z0-9_-]{1,80}", "all": r"[01]", "year": r"(?:19|20)[0-9]{2}",
    "c": r"cn|us|uk|eu|hk|de|jp|bond", "horizon": r"short|medium|long",
    "mode": r"minute|day", "klt": r"101|102|103|60|30|15",
    "from": r"\d{4}-\d{2}-\d{2}", "to": r"\d{4}-\d{2}-\d{2}",
}
_REQUIRED = {
    "desk_reports": {"q"}, "desk_local_reports": {"q"}, "desk_company": {"symbol"},
    "desk_industry_quotes": {"symbols"}, "desk_quotes": {"syms"}, "desk_kline": {"sym"},
    "desk_history": {"sym"}, "desk_jznc_series": {"id"}, "desk_jznc_kline": {"secid"},
    "desk_event_history": {"id"}, "desk_bond_chart": {"code"}, "desk_rankings": {"kind"},
    "desk_fund_estimate": {"codes"},
}
_NUMBERS = {"page": 20, "n": 100, "limit": 50, "size": 50, "years": 40}


def desk_url(endpoint, args):
    url, dataset = endpoint["url"], endpoint["id"]
    if not url.startswith(_ORIGIN) or endpoint["method"] != "GET":
        raise ProviderError("external_parameters_forbidden")
    if set(args) - set(endpoint["params"]) or not _REQUIRED.get(dataset, set()) <= args.keys():
        raise ProviderError("external_parameters_mismatch")
    params = dict(args)
    for key, val in params.items():
        if key in _NUMBERS:
            if type(val) is not int or not 1 <= val <= _NUMBERS[key]:
                raise ProviderError("external_parameters_invalid")
        elif not isinstance(val, str) or not re.fullmatch(
            _PATTERNS.get(key, r"[\w .、（）-]{1,80}" if key in {"q", "broker", "category", "industry"}
                          else r"[a-zA-Z0-9_-]{1,32}"), val
        ) or not val.strip():
            raise ProviderError("external_parameters_invalid")
        elif key in {"from", "to"}:
            date.fromisoformat(val)
    if params.get("from", "") > params.get("to", "9999-12-31"):
        raise ProviderError("invalid_date_range")
    for field in re.findall(r"\{(\w+)\}", url):
        if field not in params:
            raise ProviderError("external_parameters_mismatch")
        url = url.replace("{" + field + "}", params.pop(field))
    return url + ("?" + urlencode(params) if params else "")


def _clean(value, text, depth=0):
    if depth > 7:
        return None
    if isinstance(value, str):
        if re.search(r"(?i)(?:token|password|signature|api[_-]?key|auth|cookie)[^&\s]{0,10}=", value):
            return None
        return text(value, 1300)
    if isinstance(value, list):
        return [_clean(v, text, depth + 1) for v in value[:80]]
    if isinstance(value, dict):
        return {
            text(k, 100): _clean(v, text, depth + 1)
            for k, v in list(value.items())[:100]
            if not re.search(r"(?i)token|credential|password|cookie|secret|authorization|api[_-]?key|"
                             r"^(?:root|path|dirs|rel|full|models|analyses|account|usage|user|email|phone)$", k)
        }
    return value


def report_rows(items, args, *, local=False):
    rows = []
    for item in items:
        if not isinstance(item, dict) or not isinstance(item.get("title"), str):
            continue
        day, title = str(item.get("date") or "")[:10], item["title"].strip()
        if not title or (not day and ("from" in args or "to" in args)):
            continue
        if day:
            try:
                day = date.fromisoformat(day).isoformat()
            except ValueError:
                continue
            if not args.get("from", "") <= day <= min(date.today().isoformat(), args.get("to", "9999-12-31")):
                continue
        key = str(item.get("id") or "")
        entry = {
            "title": title[:240], "publisher": item.get("broker") or ("本机研报" if local else "东方财富"),
            "published_at": day, "coverage": "书目信息，未读取正文",
            "origin": "本机研报目录" if local else "东方财富研报中心",
            **{k: item[k] for k in ("code", "stock", "industry", "rating", "pages") if item.get(k)},
        }
        if not local and re.fullmatch(r"AP\d{10,30}", key):
            entry["report_id"] = key
            entry["url"] = f"https://data.eastmoney.com/report/info/{key}.html"
            entry["pdf"] = f"https://pdf.dfcfw.com/pdf/H3_{key}_1.pdf"
        rows.append(entry)
    return rows[:50]


def _cover(raw):
    import pdfplumber
    from pdfminer.psexceptions import PSException
    from pdfplumber.utils.exceptions import MalformedPDFException, PdfminerException

    try:
        with pdfplumber.open(io.BytesIO(raw), pages=[1]) as pdf:
            return (pdf.pages[0].extract_text() or "")[:3000]
    except (PSException, MalformedPDFException, PdfminerException) as exc:
        raise ValueError("report_cover_unreadable") from exc


async def report_excerpt(endpoint, args, transport, text):
    """Only an ID selected from a DataHub search may be requested. No arbitrary PDF URLs."""
    key = args.get("report_id")
    if (set(args) != {"report_id"} or not isinstance(key, str) or not re.fullmatch(r"AP\d{10,30}", key)
            or endpoint["url"] != "https://pdf.dfcfw.com/pdf/H3_{report_id}_1.pdf"):
        raise ProviderError("external_parameters_invalid")
    url = endpoint["url"].format(report_id=key)
    async with httpx.AsyncClient(transport=transport, trust_env=False, follow_redirects=False,
                                 timeout=6) as client, client.stream("GET", url) as response:
        response.raise_for_status()
        raw = bytearray()
        async for block in response.aiter_bytes(chunk_size=65536):
            if len(raw) + len(block) > 8 * 1024 * 1024:
                raise ProviderError("response_too_large")
            raw.extend(block)
    if not raw.startswith(b"%PDF-"):
        raise ProviderError("report_not_pdf")
    try:
        content = text(await asyncio.to_thread(_cover, bytes(raw)), 1800)
    except (ImportError, OSError, ValueError, TypeError, LookupError, ArithmeticError, RecursionError) as exc:
        log.warning("datahub_report_cover_unreadable", error_type=type(exc).__name__)
        return []
    if len(content.strip()) < 70:
        return []
    return [{"report_id": key, "page": 1, "content": content, "url": url,
             "coverage": "仅解析 PDF 首页，未核对全文", "pdf_sha256": hashlib.sha256(raw).hexdigest()}]


def desk_rows(dataset, payload, args, text):
    """Keep business data only. No previous chats, saved analyses, keys or local paths."""
    if not isinstance(payload, (dict, list)) or not payload:
        return []
    if isinstance(payload, dict) and (payload.get("error") or payload.get("status") in ("error", "unavailable")):
        raise ProviderError("data_source_unavailable")
    if dataset == "desk_capabilities":
        return [{"name": t["name"], "title": text(t.get("title")), "group": text(t.get("group"))}
                for t in payload["tools"] if re.fullmatch(r"[a-z_]{2,80}", t.get("name", ""))]
    if dataset in {"desk_reports", "desk_local_reports"}:
        items = report_rows(payload.get("items", []), args, local=dataset == "desk_local_reports")
    elif dataset in {"desk_industry_graph", "desk_industry_catalog"}:
        items = [{"as_of": payload.get("asOf"), **{k: v for k, v in c.items() if k in {
            "sym", "s", "code", "n", "cc", "b", "role", "sector", "name", "region", "symbol", "chains"
        }}} for c in payload.get("companies", []) if isinstance(c, dict)]
        terms = args.get("q", "").lower().split()
        if terms:
            items = [r for r in items if all(t in str(r).lower() for t in terms)]
        items = items[:args.get("limit", 50)]
    elif dataset == "desk_company":
        items = [{k: payload[k] for k in ("company", "quote", "financials", "events", "sources", "asOf", "peers")
                  if payload.get(k)}]
    elif dataset == "desk_persona_stats":
        items = [{"id": k, "chunks": v.get("chunks"), "sources_count": v.get("sources")}
                 for k, v in payload.items() if isinstance(v, dict)]
    elif dataset == "desk_terms":
        items = [{"origin": "AlphaDesk · 飞书术语库", "synced_at_ms": payload.get("at"), **r}
                 for r in payload.get("entries", []) if isinstance(r, dict)]
    elif dataset in {"desk_persona_catalog", "desk_collections", "desk_knowledge"}:
        catalog = payload.get("catalog", {})
        groups = ("CHIEFS", "MASTERS", "KOLS") if dataset == "desk_persona_catalog" else (
            (args["collection"],) if args.get("collection") else tuple(catalog)
        )
        meta = {"synced_at_ms": payload.get("at"), "origin": "AlphaDesk · 飞书多维表格同步资料"}
        if dataset == "desk_collections" and not args.get("collection") and not args.get("q"):
            return [{**meta, "collection": k, "count": len(c)} for k, c in catalog.items()
                    if isinstance(c, list) and re.fullmatch(r"[A-Z0-9_]{1,48}", k)]
        items = []
        for k in groups:
            for row in catalog.get(k, []):
                if not isinstance(row, dict) or args.get("q", "").lower() not in str(row).lower():
                    continue
                label = row.get("name") or row.get("title") or row.get("term") or row.get("label")
                if not label:
                    continue
                items.append({
                    **meta, "collection": k, "title": str(label)[:180],
                    "content": str(row.get("summary") or row.get("intro") or row.get("desc")
                                   or row.get("description") or row.get("body") or "")[:950],
                    **{f: row[f] for f in ("field", "group", "tags", "category", "method", "kind") if row.get(f)},
                    "usage": "人物设定，仅作方法参考，不可归为本人原话" if k in {"CHIEFS", "MASTERS", "KOLS"} else "历史知识条目",
                })
        items = items[:args.get("limit", 50)]
    elif dataset == "desk_news":
        terms = args.get("q", "").lower().split()
        items = [{"title": e.get("title"), "content": e.get("text"), "publisher": e.get("src"),
                  "url": e.get("url"), "timestamp_ms": e.get("ts")}
                 for e in payload.get("events", []) if isinstance(e, dict)
                 and all(t in (str(e.get("title")) + str(e.get("text"))).lower() for t in terms)]
    elif dataset == "desk_edb":
        items = [r for r in payload.get("items", []) if r.get("series") and not r.get("error")]
    elif dataset in {"desk_quotes", "desk_industry_quotes"}:
        items = [dict(r, requested_symbol=k) for k, r in payload.get("items", {}).items() if isinstance(r, dict)]
    elif isinstance(payload, list):
        items = payload[-500:]
    elif isinstance(payload.get("items"), list):
        items = payload["items"]
    else:
        items = [payload]
    clean = [_clean(v, text) for v in items[:500] if v]
    log.info("datahub_desk_rows_projected", dataset=dataset, rows=len(clean))
    return [v if isinstance(v, dict) else {"value": v} for v in clean]
