"""Standalone Zhiqiu DataHub provider powered by the unified health-weighted LRU account pool."""

from __future__ import annotations

import asyncio
import hashlib
import html
import json
import re
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from core.observability import get_logger
from data_layer.crawlers.zq.zhiqiu.exceptions import ZhiQiuError
from data_layer.crawlers.zq.zhiqiu.pool import (
    ZhiQiuAccountPool,
    default_client_factory,
)

from .connections import CredentialStoreError
from .contracts import BusinessQuery
from .providers import MAX_QUERY_BYTES, ProviderError, Result

log = get_logger(__name__)

ZHIQIU_SOURCES = frozenset({"zhiqiu_reports", "zhiqiu_wechat", "zhiqiu_transcript"})
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")
MAX_PDF_BYTES = MAX_QUERY_BYTES
MAX_SEARCH_LIMIT = 50
DEFAULT_SEARCH_LIMIT = 20

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_HTML_BLOCK_BREAK_RE = re.compile(r"</?(?:p|div|br|li|h[1-6]|tr)[^>]*>", re.IGNORECASE)
_THINK_BLOCK_RE = re.compile(r"<think>.*?</think>", re.DOTALL | re.IGNORECASE)
_WS_RE = re.compile(r"\s+")
_MULTI_NL_RE = re.compile(r"\n{3,}")
_STKCODE_RE = re.compile(r"\b(\d{6})\b")
_ENTITY_STOCK_RE = re.compile(
    r"^(?:\d{6}(?:\.(?:SH|SZ|BJ))?|\d{4,5}(?:\.HK)?|[A-Z][A-Z0-9.-]{0,11}(?:\.US)?)$"
)

# Backward-compatible aliases for callers/tests importing from providers_zhiqiu
ZhiqiuAccountPool = ZhiQiuAccountPool
_default_client_factory = default_client_factory

_POOL_LOCK = threading.Lock()
_POOLS_BY_ROOT: dict[str, ZhiQiuAccountPool] = {}


def _pool_for_connections(connections: Any) -> ZhiQiuAccountPool:
    root = getattr(connections, "root", None)
    key = str(Path(root).resolve()) if root is not None else "__memory__"
    with _POOL_LOCK:
        pool = _POOLS_BY_ROOT.get(key)
        if pool is None:
            state_path = (
                Path(root) / "runtime" / "zhiqiu_pool_state.json" if root is not None else None
            )
            pool = ZhiQiuAccountPool(state_path=state_path)
            _POOLS_BY_ROOT[key] = pool
        return pool


def _strip_html(value: Any) -> str:
    if value is None:
        return ""
    text = html.unescape(_HTML_TAG_RE.sub("", str(value)))
    return _WS_RE.sub(" ", text).strip()


def _html_to_paragraphs(value: Any) -> str:
    if value is None:
        return ""
    with_breaks = _HTML_BLOCK_BREAK_RE.sub("\n", str(value))
    plain = html.unescape(_HTML_TAG_RE.sub("", with_breaks))
    lines = [re.sub(r"[ \t]+", " ", line).strip() for line in plain.splitlines()]
    joined = "\n".join(line for line in lines if line)
    return _MULTI_NL_RE.sub("\n\n", joined).strip()


def _format_timestamp(value: Any) -> str | None:
    if value is None or value == "":
        return None
    if isinstance(value, (int, float)) and not isinstance(value, bool):
        seconds = float(value) / 1000.0 if abs(float(value)) > 1e11 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=SHANGHAI_TZ).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    text = str(value).strip()
    if text.isdigit():
        return _format_timestamp(int(text))
    return text or None


def _optional_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        return int(value)
    if isinstance(value, str) and value.strip().isdigit():
        return int(value.strip())
    return None


def _optional_float(value: Any) -> float | None:
    if isinstance(value, bool) or value is None:
        return None
    try:
        parsed = float(str(value).strip())
        return parsed if parsed != 0.0 else None
    except ValueError:
        return None


def _parse_limit(value: Any) -> int:
    if value is None:
        return DEFAULT_SEARCH_LIMIT
    if isinstance(value, bool) or not isinstance(value, int) or not 1 <= value <= MAX_SEARCH_LIMIT:
        raise ProviderError("invalid_limit")
    return value


def _extract_authors(item: dict[str, Any]) -> str | None:
    for key in ("author", "authors", "analyst"):
        raw = item.get(key)
        if isinstance(raw, list) and raw:
            joined = ", ".join(_strip_html(a) for a in raw if a)
            if joined:
                return joined
        elif isinstance(raw, str) and raw.strip():
            cleaned = _strip_html(raw)
            if cleaned:
                return cleaned
    return None


def _normalize_report_rows(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    container = payload.get("reports") if isinstance(payload.get("reports"), dict) else payload
    raw_rows = container.get("reports") if isinstance(container, dict) else []
    attach_map = container.get("reportAttachMap") if isinstance(container, dict) else {}
    if not isinstance(raw_rows, list):
        raise ProviderError("vendor_schema_invalid")
    if not isinstance(attach_map, dict):
        attach_map = {}

    rows: list[dict[str, Any]] = []
    for item in raw_rows[:limit]:
        if not isinstance(item, dict):
            continue
        doc_id = str(item.get("id") or item.get("objId") or item.get("OBJID") or "").strip()
        attachments = attach_map.get(doc_id) if doc_id else None
        primary_attach = (
            attachments[0]
            if isinstance(attachments, list) and attachments and isinstance(attachments[0], dict)
            else {}
        )
        attach_obj_id = str(
            primary_attach.get("OBJID")
            or primary_attach.get("objId")
            or primary_attach.get("id")
            or item.get("attid")
            or item.get("attId")
            or item.get("ATTID")
            or ""
        ).strip()
        org = _strip_html(
            item.get("brokerName")
            or item.get("organName")
            or item.get("orgName")
            or item.get("sourceName")
            or item.get("organ")
            or ""
        )
        stock_code, stock_name = _extract_stock_field(item)
        rating_raw = str(item.get("investrank") or "").strip()
        rating = rating_raw if rating_raw and rating_raw != "0" else None
        rows.append(
            {
                "doc_id": doc_id,
                "attach_obj_id": attach_obj_id or None,
                "title": _strip_html(item.get("title") or primary_attach.get("NAME") or ""),
                "authors": _extract_authors(item),
                "org": org or None,
                "industry": _strip_html(item.get("industry")) or None,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "rating": rating,
                "target_price": _optional_float(item.get("targetprice")),
                "doc_category": _strip_html(
                    item.get("docTypeName") or item.get("docColumnDesc") or ""
                )
                or None,
                "published_at": _format_timestamp(
                    item.get("createat")
                    or item.get("publishDate")
                    or item.get("pubDate")
                    or item.get("createDate")
                    or primary_attach.get("CREATETIMESTAMP")
                ),
                "doc_type": "report",
                "pages": _optional_int(
                    primary_attach.get("PAGENUM") or item.get("pageNum") or item.get("pages")
                ),
                "size_bytes": _optional_int(
                    primary_attach.get("CONTENTSIZE") or item.get("contentSize")
                ),
                "pdf_filename": _strip_html(primary_attach.get("NAME")) or None,
                "has_pdf": bool(attach_obj_id),
                "summary": _strip_html(
                    item.get("summary")
                    or item.get("hit")
                    or item.get("text")
                    or item.get("content")
                    or item.get("abstract")
                    or ""
                )[:600]
                or None,
            }
        )
    return rows


def _strip_think_tags(value: Any) -> str:
    if value is None:
        return ""
    return _THINK_BLOCK_RE.sub("", str(value)).strip()


def _extract_stkcode(*candidates: Any) -> str:
    for raw in candidates:
        if not raw:
            continue
        text = str(raw).strip().upper()
        if re.fullmatch(r"\d{6}", text):
            return text
        if re.fullmatch(r"\d{6}\.(?:SH|SZ|BJ|HK)", text):
            return text[:6]
        match = _STKCODE_RE.search(text)
        if match:
            return match.group(1)
    return ""


def _extract_stock_field(item: dict[str, Any]) -> tuple[str | None, str | None]:
    code = _strip_html(
        item.get("STKCODE")
        or item.get("stkCode")
        or item.get("first_stockcode")
        or item.get("firstStockCode")
        or ""
    )
    name = _strip_html(
        item.get("STKNAME")
        or item.get("stocknames")
        or item.get("first_stockname")
        or item.get("firstStockName")
        or ""
    )
    stock_raw = item.get("stock")
    if isinstance(stock_raw, list) and stock_raw:
        first = stock_raw[0]
        if isinstance(first, dict):
            code = code or _strip_html(
                first.get("code") or first.get("stkCode") or first.get("stkcode") or ""
            )
            name = name or _strip_html(
                first.get("name") or first.get("stkName") or first.get("stkname") or ""
            )
    elif isinstance(stock_raw, str) and not code:
        cleaned = _strip_html(stock_raw)
        if cleaned and cleaned != "[]":
            code = cleaned
    return (code or None, name or None)


def _extract_entity_stock(item: dict[str, Any]) -> tuple[str | None, str | None]:
    raw_list = item.get("entity_list_new")
    if not isinstance(raw_list, list):
        return (None, None)
    for ent in raw_list:
        if not isinstance(ent, dict):
            continue
        raw_stk = _strip_html(
            ent.get("stkCode") or ent.get("stkcode") or ent.get("stockCode") or ""
        ).upper()
        if raw_stk and _ENTITY_STOCK_RE.fullmatch(raw_stk):
            kw = _strip_html(ent.get("keyword") or ent.get("keyWord") or ent.get("name") or "")
            return (raw_stk, kw or None)
    return (None, None)


def _extract_entity_tags(item: dict[str, Any], *, stock_name: str | None = None) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()

    def _push(raw_val: str) -> None:
        cleaned = _strip_html(raw_val)
        if not cleaned or len(cleaned) > 24 or cleaned == stock_name:
            return
        if cleaned not in seen:
            seen.add(cleaned)
            tags.append(cleaned)

    for source_val in (item.get("entity_list_new"), item.get("entity")):
        if isinstance(source_val, list):
            for ent in source_val:
                if len(tags) >= 4:
                    break
                if isinstance(ent, dict):
                    if str(ent.get("stkCode") or ent.get("stkcode") or "").strip():
                        continue
                    _push(
                        str(
                            ent.get("keyword")
                            or ent.get("keyWord")
                            or ent.get("name")
                            or ent.get("tag")
                            or ""
                        )
                    )
                elif isinstance(ent, str):
                    _push(ent)
        elif isinstance(source_val, str):
            for part in re.split(r"[,，、;/]+", source_val):
                if len(tags) >= 4:
                    break
                _push(part)
        if len(tags) >= 4:
            break
    return tags[:4]


def _normalize_article_rows(
    payload: dict[str, Any], limit: int, *, doc_type: str
) -> list[dict[str, Any]]:
    raw_rows: Any = None
    if isinstance(payload.get("reports"), dict):
        raw_rows = payload["reports"].get("reports")
    else:
        for key in ("reports", "ggList", "investorList", "confList", "data", "list"):
            val = payload.get(key)
            if isinstance(val, list):
                raw_rows = val
                break
            if isinstance(val, dict) and isinstance(val.get("list"), list):
                raw_rows = val["list"]
                break
    if not isinstance(raw_rows, list):
        raise ProviderError("vendor_schema_invalid")
    rows: list[dict[str, Any]] = []
    for item in raw_rows[:limit]:
        if not isinstance(item, dict):
            continue
        doc_id = str(item.get("id") or item.get("objId") or item.get("OBJID") or "").strip()
        org = _strip_html(
            item.get("openName")
            or item.get("brokerName")
            or item.get("wxName")
            or item.get("organName")
            or item.get("orgName")
            or item.get("sourceName")
            or ""
        )
        authors = _extract_authors(item) or (_strip_html(item.get("openName")) or None)
        stock_code, stock_name = _extract_stock_field(item)
        if not stock_code:
            ent_code, ent_name = _extract_entity_stock(item)
            if ent_code:
                stock_code = ent_code
                if not stock_name and ent_name:
                    stock_name = ent_name
        att_id = str(item.get("attid") or item.get("attId") or item.get("ATTID") or "").strip()
        url = str(item.get("url") or "").strip() or None
        if not url and doc_type == "investor" and att_id and doc_id:
            url = (
                f"https://www.kanzhiqiu.com/imageserver/invrela/view.htm?id={att_id}&objid={doc_id}"
            )
        row: dict[str, Any] = {
            "doc_id": doc_id,
            "title": _strip_html(
                item.get("title") or item.get("original_title") or item.get("question") or ""
            ),
            "authors": authors,
            "org": org or None,
            "industry": _strip_html(item.get("industry") or item.get("cj_industry")) or None,
            "stock_code": stock_code,
            "stock_name": stock_name,
            "url": url,
            "published_at": _format_timestamp(
                item.get("createat")
                or item.get("dtime")
                or item.get("publishDate")
                or item.get("pubDate")
                or item.get("createDate")
                or item.get("meetingTime")
                or item.get("sharingTime")
                or item.get("time")
            ),
            "doc_type": doc_type,
            "summary": _strip_html(
                item.get("summary")
                or item.get("hit")
                or item.get("text")
                or item.get("content")
                or ""
            )[:800]
            or None,
        }
        if att_id:
            row["attach_obj_id"] = att_id
        if item.get("feel") not in (None, ""):
            row["sentiment"] = str(item.get("feel"))
        broker = _strip_html(item.get("brokerName") or "")
        if broker:
            row["broker"] = broker
        source_tag = _strip_html(
            item.get("remark") or item.get("docColumnDesc") or item.get("sub_type") or ""
        )
        if source_tag:
            row["source_tag"] = source_tag
        tags = _extract_entity_tags(item, stock_name=stock_name)
        if tags:
            row["tags"] = tags
        rows.append(row)
    return rows


def _normalize_report_detail(doc_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    doc = payload.get("doc") if isinstance(payload.get("doc"), dict) else {}
    report = payload.get("report") if isinstance(payload.get("report"), dict) else {}
    attachments_raw = (
        payload.get("attachments") if isinstance(payload.get("attachments"), list) else []
    )
    analysts_raw = payload.get("analysts") if isinstance(payload.get("analysts"), list) else []
    attachments = [
        {
            "attach_obj_id": str(a.get("OBJID") or a.get("objId") or a.get("id") or ""),
            "filename": _strip_html(a.get("NAME") or ""),
            "file_type": str(a.get("FILETYPE") or "").lower() or None,
            "pages": _optional_int(a.get("PAGENUM")),
            "size_bytes": _optional_int(a.get("CONTENTSIZE")),
            "created_at": _format_timestamp(a.get("CREATETIMESTAMP")),
        }
        for a in attachments_raw
        if isinstance(a, dict)
    ]
    analysts = [
        {
            "analyst_id": str(a.get("id") or a.get("ID") or ""),
            "name": _strip_html(a.get("name") or ""),
            "broker": _strip_html(a.get("brokerName") or "") or None,
            "industry": _strip_html(a.get("industryName") or a.get("area") or "") or None,
            "certificate": str(a.get("certificateNumber") or "").strip() or None,
            "covered_stocks": _optional_int(a.get("stkcount")),
            "total_reports": _optional_int(a.get("total")),
        }
        for a in analysts_raw
        if isinstance(a, dict)
    ]
    return {
        "doc_id": str(doc.get("OBJID") or doc.get("id") or report.get("OBJID") or doc_id),
        "title": _strip_html(
            doc.get("TITLE")
            or doc.get("title")
            or report.get("TITLE")
            or doc.get("ORIGINALTITLE")
            or ""
        )
        or None,
        "original_title": _strip_html(doc.get("ORIGINALTITLE") or "") or None,
        "authors": _strip_html(doc.get("ORIGINALAUTHOR") or "") or None,
        "org": _strip_html(
            doc.get("BROKERNAME") or doc.get("brokerName") or report.get("BROKERNAME") or ""
        )
        or None,
        "stock_code": _strip_html(doc.get("STKCODE") or report.get("STKCODE") or "") or None,
        "stock_name": _strip_html(doc.get("STKNAME") or report.get("STKNAME") or "") or None,
        "industry": _strip_html(doc.get("industryName") or report.get("DOCCOLUMNDESC") or "")
        or None,
        "rating": _strip_html(
            doc.get("INVESTRANKORIGIN") or doc.get("investrank") or report.get("INVESTRANK") or ""
        )
        or None,
        "published_at": _format_timestamp(
            doc.get("SHOWTIME")
            or doc.get("WRITETIME")
            or doc.get("DOCTIME")
            or doc.get("createat")
            or doc.get("publishDate")
            or report.get("DOCTIME")
        ),
        "has_read_right": bool(payload.get("hasReadRight")),
        "has_download_right": bool(payload.get("hasDownloadRight")),
        "attach_obj_id": attachments[0]["attach_obj_id"] if attachments else None,
        "attachments": attachments,
        "analysts": analysts,
        "summary": _strip_html(
            doc.get("SUMMARY") or doc.get("summary") or report.get("SUMMARY") or ""
        )[:1200]
        or None,
        "doc_type": "report_detail",
    }


def _normalize_stock_expectation(stkcode: str, payload: dict[str, Any]) -> dict[str, Any]:
    cover = payload.get("cover") if isinstance(payload.get("cover"), dict) else {}
    recomm = payload.get("recomm") if isinstance(payload.get("recomm"), dict) else {}
    stock = payload.get("stock") if isinstance(payload.get("stock"), dict) else {}
    base_quote = stock.get("baseQuote") if isinstance(stock.get("baseQuote"), dict) else {}
    eps_by_year = {
        k[4:]: _optional_float(v)
        for k, v in cover.items()
        if isinstance(k, str)
        and k.startswith("EPS_")
        and k[4:].isdigit()
        and _optional_float(v) is not None
    }
    profit_by_year = {
        k[7:]: _optional_float(v)
        for k, v in cover.items()
        if isinstance(k, str)
        and k.startswith("PROFIT_")
        and k[7:].isdigit()
        and _optional_float(v) is not None
    }
    return {
        "stock_code": str(recomm.get("STKCODE") or base_quote.get("stkCode") or stkcode),
        "stock_name": _strip_html(stock.get("name") or "") or None,
        "market": str(stock.get("market") or "").lower() or None,
        "price": _optional_float(base_quote.get("price") or cover.get("PRICE")),
        "target_price": _optional_float(recomm.get("TARGETPRICE")),
        "target_upside_pct": (
            round(float(recomm["TARGETPRICE_RATE"]) * 100.0, 2)
            if isinstance(recomm.get("TARGETPRICE_RATE"), (int, float))
            else None
        ),
        "rating_score": _optional_float(recomm.get("RECOMMVALUE")),
        "rating_code": _optional_int(recomm.get("RECOMMFORECAST")),
        "calc_date": str(recomm.get("CALCDATE") or "") or None,
        "eps_consensus": eps_by_year,
        "profit_consensus": profit_by_year,
        "base_quote": {
            "open": _optional_float(base_quote.get("priceOpen")),
            "high": _optional_float(base_quote.get("priceHigh")),
            "low": _optional_float(base_quote.get("priceLow")),
            "prev_close": _optional_float(base_quote.get("priceLast")),
            "avg_price": _optional_float(base_quote.get("avgPrice")),
        },
        "doc_type": "expect",
    }


def _normalize_stock_graph(stock_name: str, payload: dict[str, Any], limit: int) -> dict[str, Any]:
    nodes_raw = payload.get("nodes") if isinstance(payload.get("nodes"), list) else []
    rels_raw = (
        payload.get("relationships") if isinstance(payload.get("relationships"), list) else []
    )
    node_by_id: dict[str, dict[str, Any]] = {}
    for n in nodes_raw:
        if isinstance(n, dict) and n.get("id") is not None:
            node_by_id[str(n["id"])] = n

    grouped: dict[str, list[dict[str, Any]]] = {
        "SUPPLIER": [],
        "CUSTOMER": [],
        "COMPETITOR": [],
        "PARTNER": [],
        "OTHER": [],
    }
    seen_keys: set[tuple[str, str, str]] = set()
    for rel in rels_raw:
        if not isinstance(rel, dict):
            continue
        rel_type = str(rel.get("type") or "OTHER").upper()
        bucket = rel_type if rel_type in grouped else "OTHER"
        target_node = node_by_id.get(str(rel.get("target") or ""), {})
        props = rel.get("properties") if isinstance(rel.get("properties"), dict) else {}
        name = _strip_html(
            target_node.get("name") or props.get("companyName") or target_node.get("allName") or ""
        )
        if not name or name == stock_name:
            src_node = node_by_id.get(str(rel.get("source") or ""), {})
            alt_name = _strip_html(src_node.get("name") or "")
            if alt_name and alt_name != stock_name:
                target_node = src_node
                name = alt_name
        if not name:
            continue
        desc = _strip_html(rel.get("description") or props.get("description") or "") or None
        dedup_key = (bucket, name, desc or "")
        if dedup_key in seen_keys:
            continue
        seen_keys.add(dedup_key)
        grouped[bucket].append(
            {
                "name": name,
                "full_name": _strip_html(target_node.get("allName") or "") or None,
                "stock_code": _strip_html(target_node.get("value") or "") or None,
                "relation_type": rel_type,
                "description": desc,
            }
        )

    cap = max(limit, 10)
    return {
        "stock_name": stock_name,
        "nodes_count": len(nodes_raw),
        "relationships_count": len(rels_raw),
        "suppliers": grouped["SUPPLIER"][:cap],
        "customers": grouped["CUSTOMER"][:cap],
        "competitors": grouped["COMPETITOR"][:cap],
        "partners": grouped["PARTNER"][:cap],
        "other_relations": grouped["OTHER"][:cap],
        "doc_type": "graph",
    }


def _normalize_product_stocks(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    stocks = payload.get("STOCKS") if isinstance(payload.get("STOCKS"), list) else []
    rows: list[dict[str, Any]] = []
    for item in stocks[:limit]:
        if not isinstance(item, dict):
            continue
        quote = item.get("quote") if isinstance(item.get("quote"), dict) else {}
        rows.append(
            {
                "stock_code": str(item.get("id") or item.get("key") or "").strip(),
                "stock_name": _strip_html(item.get("name") or item.get("dispName") or ""),
                "market": str(item.get("market") or "").lower() or None,
                "report_count": _optional_int(item.get("total")),
                "last_doc_date": _format_timestamp(item.get("lastDocDate")),
                "price": _optional_float(quote.get("price")),
                "doc_type": "product_stocks",
            }
        )
    return rows


def _normalize_hot_products(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    items = payload.get("searchs") if isinstance(payload.get("searchs"), list) else []
    rows: list[dict[str, Any]] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "rank": _optional_int(item.get("RANK")),
                "pre_rank": _optional_int(item.get("PRE_RANK")),
                "product_id": str(item.get("PRODUCT_ID") or item.get("ID") or ""),
                "product_name": _strip_html(
                    item.get("PRODUCTNAME") or item.get("SEARCHTEXT") or ""
                ),
                "search_count": _optional_int(item.get("SEARCH_COUNT") or item.get("COUNT")),
                "pre_search_count": _optional_int(item.get("PRE_SEARCH_COUNT")),
                "calc_date": str(item.get("CALCDATE") or "") or None,
                "doc_type": "hot_products",
            }
        )
    return rows


def _normalize_charts(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    items = payload.get("data") if isinstance(payload.get("data"), list) else []
    rows: list[dict[str, Any]] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        pic = str(item.get("pic") or "").strip()
        src_doc_id = str(item.get("docid") or item.get("docId") or "").strip()
        rows.append(
            {
                "chart_id": str(item.get("id") or "").strip(),
                "pic_id": pic or None,
                "image_url": (
                    f"https://www.kanzhiqiu.com/newsadapter/uploader/download.htm"
                    f"?loadType=chartpicture&id={pic}&docId={src_doc_id}"
                    if pic
                    else None
                ),
                "excel_url": (
                    f"https://www.kanzhiqiu.com/chart/downloadExcel.htm?id={pic}" if pic else None
                ),
                "title": _strip_html(item.get("title") or item.get("zb_title") or ""),
                "org": _strip_html(item.get("brokerName") or item.get("organName") or "") or None,
                "authors": _extract_authors(item),
                "doc_category": _strip_html(
                    item.get("docTypeName") or item.get("docColumnDesc") or ""
                )
                or None,
                "published_at": _format_timestamp(item.get("createat") or item.get("publishDate")),
                "source_doc_id": src_doc_id or None,
                "doc_type": "chart",
            }
        )
    return rows


def _normalize_morning_reports(payload: dict[str, Any], limit: int) -> list[dict[str, Any]]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    items = data.get("reports") if isinstance(data.get("reports"), list) else []
    rows: list[dict[str, Any]] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        rows.append(
            {
                "doc_id": str(item.get("ID") or item.get("id") or ""),
                "title": _strip_html(item.get("TITLE") or item.get("title") or ""),
                "published_at": _format_timestamp(item.get("DOCTIME") or item.get("CREATETIME")),
                "txt_url": str(item.get("TXTURL") or "").strip() or None,
                "audio_url": str(item.get("AUDIOURL") or item.get("MP3URL") or "").strip() or None,
                "doc_type": "morning",
            }
        )
    return rows


def _normalize_concept_daily(
    payload: dict[str, Any], limit: int, *, single: bool = False
) -> list[dict[str, Any]]:
    data = payload.get("data")
    items = (
        [data] if single and isinstance(data, dict) else (data if isinstance(data, list) else [])
    )
    rows: list[dict[str, Any]] = []
    for item in items[:limit]:
        if not isinstance(item, dict):
            continue
        answer_clean = _strip_think_tags(item.get("answer") or "")
        rows.append(
            {
                "doc_id": str(item.get("id") or ""),
                "question": _strip_html(item.get("question") or ""),
                "outline": str(item.get("outline") or "").strip() or None,
                "published_at": _format_timestamp(item.get("createTime") or item.get("askTime")),
                "content": answer_clean if single else (answer_clean[:1200] or None),
                "doc_type": "concept_daily_detail" if single else "concept_daily",
            }
        )
    return rows


def _normalize_analyst_bundle(
    analyst_id: str,
    stocks_payload: dict[str, Any] | None,
    reports_payload: dict[str, Any] | None,
    limit: int,
) -> dict[str, Any]:
    analyst_raw = (
        stocks_payload.get("analyst")
        if isinstance(stocks_payload, dict) and isinstance(stocks_payload.get("analyst"), dict)
        else {}
    )
    stocks_list_raw: list[Any] = []
    if isinstance(stocks_payload, dict):
        pojo = stocks_payload.get("coverStocksPojo")
        if isinstance(pojo, dict) and isinstance(pojo.get("covers"), list):
            stocks_list_raw = pojo["covers"]
        if not stocks_list_raw:
            for key in ("coverStocks", "stocks", "list", "rows"):
                val = stocks_payload.get(key)
                if isinstance(val, list):
                    stocks_list_raw = val
                    break
        if not stocks_list_raw and isinstance(stocks_payload.get("pagedresult"), dict):
            pr = stocks_payload["pagedresult"]
            for key in ("resultList", "list", "rows", "stocks"):
                if isinstance(pr.get(key), list):
                    stocks_list_raw = pr[key]
                    break

    covered_stocks = []
    for st in stocks_list_raw[:limit]:
        if not isinstance(st, dict):
            continue
        eps_map = {
            k: _optional_float(v)
            for k, v in st.items()
            if isinstance(k, str)
            and k.startswith("EPS_")
            and k[4:].isdigit()
            and _optional_float(v) is not None
        }
        pe_map = {
            k: _optional_float(v)
            for k, v in st.items()
            if isinstance(k, str)
            and k.startswith("PE_")
            and k[3:].isdigit()
            and _optional_float(v) is not None
        }
        covered_stocks.append(
            {
                "stock_code": str(st.get("STKCODE") or st.get("stkcode") or "").strip(),
                "stock_name": _strip_html(st.get("STKNAME") or st.get("stkname") or ""),
                "rating": _strip_html(
                    st.get("INVESTRANKORIGIN") or st.get("INVESTRANK") or st.get("investrank") or ""
                )
                or None,
                "latest_doc_id": str(st.get("DOCID") or "").strip() or None,
                "latest_title": _strip_html(st.get("TITLE") or "") or None,
                "eps": eps_map,
                "pe": pe_map,
            }
        )

    reports_raw: list[Any] = []
    if isinstance(reports_payload, dict):
        res_obj = (
            reports_payload.get("result")
            if isinstance(reports_payload.get("result"), dict)
            else reports_payload
        )
        if isinstance(res_obj.get("reports"), list):
            reports_raw = res_obj["reports"]
    covered_reports = [
        {
            "doc_id": str(r.get("OBJID") or r.get("DOCID") or r.get("id") or ""),
            "title": _strip_html(r.get("TITLE") or r.get("title") or ""),
            "org": _strip_html(r.get("BROKERNAME") or r.get("brokerName") or "") or None,
            "published_at": _format_timestamp(r.get("DOCTIME") or r.get("CREATETIME")),
            "doc_category": _strip_html(r.get("DOCTYPENAME") or "") or None,
        }
        for r in reports_raw[:limit]
        if isinstance(r, dict)
    ]

    return {
        "analyst_id": str(analyst_raw.get("id") or analyst_id),
        "name": _strip_html(analyst_raw.get("name") or "") or None,
        "broker": _strip_html(analyst_raw.get("brokerName") or "") or None,
        "total_reports": _optional_int(analyst_raw.get("total")),
        "last_doc_date": _format_timestamp(analyst_raw.get("lastDocDate")),
        "last_doc_id": str(analyst_raw.get("lastDocId") or "").strip() or None,
        "last_doc_title": _strip_html(analyst_raw.get("lastDocTitle") or "") or None,
        "covered_stocks": covered_stocks,
        "covered_reports": covered_reports,
        "doc_type": "analyst",
    }


def _normalize_rights(payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else {}
    brokers: list[dict[str, Any]] = []
    for group in data.values():
        if not isinstance(group, list):
            continue
        for b in group:
            if isinstance(b, dict):
                brokers.append(
                    {
                        "broker_id": b.get("brokerId"),
                        "broker_name": _strip_html(b.get("brokerName") or ""),
                        "readable": bool(b.get("readable")),
                        "downloadable": bool(b.get("downloadable")),
                        "auth_level": b.get("authLevel"),
                    }
                )
    return {
        "total_brokers": len(brokers),
        "readable_count": sum(1 for b in brokers if b["readable"]),
        "downloadable_count": sum(1 for b in brokers if b["downloadable"]),
        "brokers": brokers,
        "doc_type": "rights",
    }


def _normalize_news_detail(doc_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    news = payload.get("news") if isinstance(payload.get("news"), dict) else payload
    if not isinstance(news, dict):
        raise ProviderError("vendor_schema_invalid")
    body = _html_to_paragraphs(
        news.get("body_simple_html") or news.get("body_html") or news.get("content") or ""
    )
    summary = _strip_html(news.get("summary") or "")
    return {
        "doc_id": str(news.get("id") or doc_id),
        "title": _strip_html(news.get("title") or "") or None,
        "org": _strip_html(news.get("openName") or news.get("source") or "") or None,
        "url": str(news.get("url") or "").strip() or None,
        "published_at": _format_timestamp(news.get("dtime") or news.get("createTime")),
        "read_count": _optional_int(news.get("readCount")),
        "doc_type": "news_detail",
        "summary": summary or None,
        "content": body or summary or None,
    }


def _normalize_meeting_detail(doc_id: str, payload: dict[str, Any]) -> dict[str, Any]:
    data = payload.get("data") if isinstance(payload.get("data"), dict) else payload
    if not isinstance(data, dict):
        raise ProviderError("vendor_schema_invalid")
    meeting = data.get("meeting") if isinstance(data.get("meeting"), dict) else data
    person_list = (
        data.get("personSummaryList") if isinstance(data.get("personSummaryList"), list) else []
    )
    entity_list = data.get("entityList") if isinstance(data.get("entityList"), list) else []

    title = _strip_html(
        meeting.get("name") or meeting.get("title") or meeting.get("meetingTitle") or ""
    )
    org = _strip_html(
        meeting.get("brokerName")
        or meeting.get("organName")
        or meeting.get("orgName")
        or meeting.get("company")
        or ""
    )

    sections: list[str] = []
    for key in ("argument", "summary", "content", "meetingContent", "aiSummary", "recordContent"):
        val = meeting.get(key)
        if isinstance(val, str) and val.strip():
            cleaned = _html_to_paragraphs(val)
            if cleaned and cleaned not in sections:
                sections.append(cleaned)

    qa_raw = meeting.get("extraQa")
    qa_text = _html_to_paragraphs(qa_raw) if isinstance(qa_raw, str) and qa_raw.strip() else None

    speakers: list[dict[str, str]] = []
    for item in person_list:
        if not isinstance(item, dict):
            continue
        speaker = _strip_html(item.get("SPEAKER") or item.get("speaker") or "")
        sp_summary = _html_to_paragraphs(item.get("SUMMARY") or item.get("summary") or "")
        if speaker or sp_summary:
            speakers.append({"speaker": speaker, "summary": sp_summary})

    entities = [
        _strip_html(e.get("keyWordCompany") or e.get("keyWord") or e.get("keyWordFull"))
        for e in entity_list
        if isinstance(e, dict)
        and (e.get("keyWordCompany") or e.get("keyWord") or e.get("keyWordFull"))
    ]

    full_parts = list(sections)
    if qa_text:
        full_parts.append(f"## 问答摘录\n{qa_text}")
    if speakers:
        speaker_blocks = [
            f"### {sp['speaker']}\n{sp['summary']}" if sp["speaker"] else sp["summary"]
            for sp in speakers
        ]
        full_parts.append("## 发言人纪要\n" + "\n\n".join(speaker_blocks))

    return {
        "doc_id": str(meeting.get("id") or doc_id),
        "title": title or None,
        "org": org or None,
        "duration": _strip_html(meeting.get("durationStr")) or None,
        "published_at": _format_timestamp(
            meeting.get("beginTime")
            or meeting.get("dTime")
            or meeting.get("meetingTime")
            or meeting.get("publishDate")
            or meeting.get("createTime")
        ),
        "doc_type": "meeting_detail",
        "entities": list(dict.fromkeys(e for e in entities if e)),
        "speakers": speakers,
        "qa": qa_text,
        "content": "\n\n".join(full_parts) if full_parts else None,
    }


def _read_accounts(connections: Any) -> list[dict[str, str]]:
    if connections is None:
        raise ProviderError("credential_missing")
    try:
        return connections.read_zhiqiu_accounts()
    except CredentialStoreError as exc:
        code = str(exc)
        if code in {"not_configured", "credential_missing"}:
            raise ProviderError("credential_missing") from exc
        raise ProviderError("credential_store_unavailable") from exc


def _download_pdf_bytes(client: Any, obj_id: str) -> bytes:
    if hasattr(client, "download_pdf_bytes"):
        return client.download_pdf_bytes(obj_id, max_bytes=MAX_PDF_BYTES)
    # Fallback for test doubles that only implement download_pdf(obj_id, save_path)
    with tempfile.TemporaryDirectory(prefix="rwb-zhiqiu-pdf-") as tmp_dir:
        target = Path(tmp_dir) / f"{obj_id}.pdf"
        ok = bool(client.download_pdf(obj_id, str(target)))
        if not ok or not target.exists():
            raise ProviderError("pdf_download_failed")
        size = target.stat().st_size
        if size <= 4 or size > MAX_PDF_BYTES:
            raise ProviderError("response_size_limit" if size > MAX_PDF_BYTES else "invalid_pdf")
        data = target.read_bytes()
        if not data.startswith(b"%PDF"):
            raise ProviderError("invalid_pdf")
        return data


def _resolve_dataset(query: BusinessQuery) -> str:
    explicit = query.parameters.get("dataset")
    if isinstance(explicit, str) and explicit.strip():
        return explicit.strip().lower()
    if query.capability == "search_announcements" and query.source == "zhiqiu_reports":
        return "announcement"
    if query.source == "zhiqiu_wechat":
        return "news_detail" if query.parameters.get("report_id") else "news"
    if query.source == "zhiqiu_transcript":
        return "meeting_detail" if query.parameters.get("report_id") else "meeting"
    return "report"


def _finalize_json_result(
    result: Result,
    *,
    dataset: str,
    rows: list[dict[str, Any]],
    raw_payload: Any,
    accounts_total: int,
    used_account_id: str,
    pagination_complete: bool = True,
    limitations: list[str] | None = None,
) -> Result:
    raw_bytes = json.dumps(raw_payload, ensure_ascii=False).encode()
    if len(raw_bytes) > MAX_QUERY_BYTES:
        raw_bytes = json.dumps(rows, ensure_ascii=False).encode()
    result.rows = rows
    result.raw = [raw_bytes]
    result.raw_bytes = len(raw_bytes)
    result.pages_fetched = 1
    result.pagination_complete = pagination_complete
    result.status = "complete" if rows else "empty"
    result.metadata = {
        "dataset": dataset,
        "account_pool_size": accounts_total,
        "account_id": used_account_id,
    }
    if limitations:
        result.limitations = limitations
    return result


def _run_pool(
    pool: ZhiQiuAccountPool,
    accounts: list[dict[str, str]],
    operation: Any,
) -> tuple[Any, str]:
    try:
        return pool.execute(accounts, operation)
    except ZhiQiuError as exc:
        raise ProviderError(exc.code) from exc


async def fetch(
    query: BusinessQuery,
    *,
    connections: Any = None,
    pool: ZhiQiuAccountPool | None = None,
) -> Result:
    if query.source not in ZHIQIU_SOURCES:
        raise ProviderError("unsupported_source")

    active_pool = pool or _pool_for_connections(connections)
    accounts = await asyncio.to_thread(_read_accounts, connections)
    dataset = _resolve_dataset(query)
    keyword = str(query.parameters.get("query") or query.parameters.get("asset") or "").strip()
    start_date = str(query.parameters.get("start_date") or "").strip()
    end_date = str(query.parameters.get("end_date") or "").strip()
    date_limit = "CUSTOM" if (start_date and end_date) else ""
    report_id = str(query.parameters.get("report_id") or "").strip()
    limit = _parse_limit(query.parameters.get("limit"))

    result = Result(
        source_url="https://www.kanzhiqiu.com",
        provider_id=query.source,
        as_of=datetime.now(UTC).isoformat(),
    )

    if dataset == "pdf":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        if not report_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", report_id):
            raise ProviderError("invalid_report_id")

        pdf_bytes, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: _download_pdf_bytes(client, report_id),
        )
        digest = hashlib.sha256(pdf_bytes).hexdigest()
        result.rows = [
            {
                "attach_obj_id": report_id,
                "mime_type": "application/pdf",
                "size_bytes": len(pdf_bytes),
                "sha256": digest,
                "pdf_available": True,
            }
        ]
        result.raw = [pdf_bytes]
        result.raw_bytes = len(pdf_bytes)
        result.pages_fetched = 1
        result.pagination_complete = True
        result.status = "complete"
        result.metadata = {
            "dataset": "pdf",
            "account_pool_size": len(accounts),
            "account_id": used_account_id,
            "mime_type": "application/pdf",
        }
        result.limitations = ["原版 PDF 字节保存在本次快照原始附件中，受单文件 16 MiB 上限约束。"]
        return result

    if dataset == "news_detail":
        if query.source != "zhiqiu_wechat":
            raise ProviderError("unsupported_dataset")
        if not report_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", report_id):
            raise ProviderError("invalid_report_id")

        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_news_detail(report_id),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        row = _normalize_news_detail(report_id, payload)
        raw_bytes = json.dumps(payload, ensure_ascii=False).encode()
        if len(raw_bytes) > MAX_QUERY_BYTES:
            raw_bytes = json.dumps(row, ensure_ascii=False).encode()
        result.rows = [row]
        result.raw = [raw_bytes]
        result.raw_bytes = len(raw_bytes)
        result.pages_fetched = 1
        result.pagination_complete = True
        result.status = "complete" if row.get("content") or row.get("title") else "empty"
        result.metadata = {
            "dataset": "news_detail",
            "account_pool_size": len(accounts),
            "account_id": used_account_id,
        }
        return result

    if dataset == "meeting_detail":
        if query.source != "zhiqiu_transcript":
            raise ProviderError("unsupported_dataset")
        if not report_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", report_id):
            raise ProviderError("invalid_report_id")

        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_meeting_detail(report_id),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        row = _normalize_meeting_detail(report_id, payload)
        raw_bytes = json.dumps(payload, ensure_ascii=False).encode()
        if len(raw_bytes) > MAX_QUERY_BYTES:
            raw_bytes = json.dumps(row, ensure_ascii=False).encode()
        result.rows = [row]
        result.raw = [raw_bytes]
        result.raw_bytes = len(raw_bytes)
        result.pages_fetched = 1
        result.pagination_complete = True
        result.status = "complete" if row.get("content") or row.get("title") else "empty"
        result.metadata = {
            "dataset": "meeting_detail",
            "account_pool_size": len(accounts),
            "account_id": used_account_id,
        }
        return result

    if dataset == "cast":
        if query.source != "zhiqiu_wechat":
            raise ProviderError("unsupported_dataset")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.search_cast(keyword, page=1, page_size=limit),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_article_rows(payload, limit, doc_type="cast")
        return _finalize_json_result(
            result,
            dataset="cast",
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    stkcode = _extract_stkcode(
        query.parameters.get("stkcode"),
        query.parameters.get("stock_code"),
        query.parameters.get("asset"),
        keyword,
    )
    entity = str(query.parameters.get("entity") or "").strip()
    brokers = str(query.parameters.get("brokers") or "").strip()

    if dataset == "report_detail":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        if not report_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", report_id):
            raise ProviderError("invalid_report_id")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_report_detail(report_id),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        row = _normalize_report_detail(report_id, payload)
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=[row],
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
        )

    if dataset == "docqa":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        if not report_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", report_id):
            raise ProviderError("invalid_report_id")
        question = str(
            query.parameters.get("question") or query.parameters.get("query") or ""
        ).strip()
        if not question:
            question = "提取该研报的核心观点，分点列出"
        answer, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.docqa(report_id, question),
        )
        answer_text = str(answer or "").strip()
        row = {
            "attach_obj_id": report_id,
            "question": question,
            "answer": answer_text or None,
            "doc_type": "docqa",
        }
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=[row] if answer_text else [],
            raw_payload=row,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
        )

    if dataset == "expect":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        if not stkcode:
            raise ProviderError("invalid_stock_code")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_stock_expectation(stkcode),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        row = _normalize_stock_expectation(stkcode, payload)
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=[row],
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
        )

    if dataset == "graph":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        stock_name = entity or keyword
        if not stock_name:
            raise ProviderError("invalid_query")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_stock_graph(stock_name),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        row = _normalize_stock_graph(stock_name, payload, limit)
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=[row],
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
        )

    if dataset == "product_stocks":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        product_name = str(query.parameters.get("product") or keyword).strip()
        if not product_name:
            raise ProviderError("invalid_query")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_hot_product_stocks(product_name, page_size=limit),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_product_stocks(payload, limit)
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    if dataset == "hot_products":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        days = _optional_int(query.parameters.get("days")) or 1
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_hot_products_rank(day=days, page_size=limit),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_hot_products(payload, limit)
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    if dataset == "chart":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        if not keyword:
            raise ProviderError("invalid_query")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.search_charts(keyword, size=limit),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_charts(payload, limit)
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    if dataset == "chart_image":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        if not report_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", report_id):
            raise ProviderError("invalid_report_id")
        doc_ref = str(query.parameters.get("query") or "").strip()
        (img_bytes, mime), used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.download_chart_image_bytes(
                report_id, doc_id=doc_ref, max_bytes=MAX_PDF_BYTES
            ),
        )
        result.rows = [
            {
                "pic_id": report_id,
                "mime_type": mime,
                "size_bytes": len(img_bytes),
                "sha256": hashlib.sha256(img_bytes).hexdigest(),
                "doc_type": "chart_image",
            }
        ]
        result.raw = [img_bytes]
        result.raw_bytes = len(img_bytes)
        result.pages_fetched = 1
        result.pagination_complete = True
        result.status = "complete"
        result.metadata = {
            "dataset": "chart_image",
            "account_pool_size": len(accounts),
            "account_id": used_account_id,
            "mime_type": mime,
        }
        return result

    if dataset == "chart_excel":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        if not report_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", report_id):
            raise ProviderError("invalid_report_id")
        (xlsx_bytes, mime), used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.download_chart_excel_bytes(report_id, max_bytes=MAX_PDF_BYTES),
        )
        result.rows = [
            {
                "pic_id": report_id,
                "mime_type": mime,
                "size_bytes": len(xlsx_bytes),
                "sha256": hashlib.sha256(xlsx_bytes).hexdigest(),
                "doc_type": "chart_excel",
            }
        ]
        result.raw = [xlsx_bytes]
        result.raw_bytes = len(xlsx_bytes)
        result.pages_fetched = 1
        result.pagination_complete = True
        result.status = "complete"
        result.metadata = {
            "dataset": "chart_excel",
            "account_pool_size": len(accounts),
            "account_id": used_account_id,
            "mime_type": mime,
        }
        return result

    if dataset == "investor_pdf":
        if query.source != "zhiqiu_transcript":
            raise ProviderError("unsupported_dataset")
        if not report_id or not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", report_id):
            raise ProviderError("invalid_report_id")
        pdf_bytes, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.download_investor_pdf_bytes(report_id, max_bytes=MAX_PDF_BYTES),
        )
        result.rows = [
            {
                "attach_obj_id": report_id,
                "mime_type": "application/pdf",
                "size_bytes": len(pdf_bytes),
                "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
                "doc_type": "investor_pdf",
            }
        ]
        result.raw = [pdf_bytes]
        result.raw_bytes = len(pdf_bytes)
        result.pages_fetched = 1
        result.pagination_complete = True
        result.status = "complete"
        result.metadata = {
            "dataset": "investor_pdf",
            "account_pool_size": len(accounts),
            "account_id": used_account_id,
            "mime_type": "application/pdf",
        }
        return result

    if dataset == "comment":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.search_comments(keyword, page=1, page_size=limit),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_article_rows(payload, limit, doc_type="comment")
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    if dataset == "morning":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_morning_reports(page=1, page_size=limit),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_morning_reports(payload, limit)
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    if dataset == "concept_daily":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        if report_id:
            if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", report_id):
                raise ProviderError("invalid_report_id")
            payload, used_account_id = await asyncio.to_thread(
                _run_pool,
                active_pool,
                accounts,
                lambda client: client.get_concept_daily_detail(report_id),
            )
            if not isinstance(payload, dict):
                raise ProviderError("vendor_schema_invalid")
            rows = _normalize_concept_daily(payload, 1, single=True)
        else:
            payload, used_account_id = await asyncio.to_thread(
                _run_pool,
                active_pool,
                accounts,
                lambda client: client.get_concept_daily_list(page=1, page_size=limit),
            )
            if not isinstance(payload, dict):
                raise ProviderError("vendor_schema_invalid")
            rows = _normalize_concept_daily(payload, limit, single=False)
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=bool(report_id) or len(rows) < limit,
        )

    if dataset == "announcement":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        market = str(query.parameters.get("market") or "A").strip().upper()
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.search_announcements(
                stkcode=stkcode,
                search=keyword,
                market=market,
                date_limit=date_limit or "DATE_LIMIT_YEAR",
                page=1,
                page_size=limit,
            ),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_article_rows(
            payload, limit, doc_type="hk_announcement" if market == "HK" else "announcement"
        )
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    if dataset == "analyst":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        analyst_id = str(query.parameters.get("analyst_id") or report_id).strip()
        if not analyst_id or not re.fullmatch(r"\d{1,16}", analyst_id):
            raise ProviderError("invalid_analyst_id")

        def _fetch_analyst(client: Any) -> dict[str, Any]:
            stocks_p = client.get_analyst_cover_stocks(analyst_id, page=1, rows=limit)
            reports_p = client.get_analyst_cover_reports(analyst_id, page=1, rows=limit)
            return {"stocks": stocks_p, "reports": reports_p}

        bundle, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            _fetch_analyst,
        )
        row = _normalize_analyst_bundle(
            analyst_id,
            bundle.get("stocks") if isinstance(bundle, dict) else None,
            bundle.get("reports") if isinstance(bundle, dict) else None,
            limit,
        )
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=[row],
            raw_payload=bundle,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
        )

    if dataset == "rights":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_my_rights(),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        row = _normalize_rights(payload)
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=[row],
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
        )

    if dataset == "dictionaries":
        if query.source != "zhiqiu_reports":
            raise ProviderError("unsupported_dataset")

        def _fetch_dicts(client: Any) -> dict[str, Any]:
            return {
                "industries": client.get_industries() or {},
                "sectors": client.get_sectors() or {},
            }

        payload, used_account_id = await asyncio.to_thread(
            _run_pool, active_pool, accounts, _fetch_dicts
        )
        industries = (
            payload.get("industries", {}).get("industries")
            if isinstance(payload.get("industries"), dict)
            else []
        )
        columns = (
            payload.get("sectors", {}).get("columns")
            if isinstance(payload.get("sectors"), dict)
            else []
        )
        row = {
            "industries_count": len(industries) if isinstance(industries, list) else 0,
            "sectors_count": len(columns) if isinstance(columns, list) else 0,
            "industries": [
                {"code": str(i.get("key") or ""), "name": _strip_html(i.get("name") or "")}
                for i in (industries if isinstance(industries, list) else [])
                if isinstance(i, dict)
            ],
            "sectors": [
                {"id": c.get("id"), "name": _strip_html(c.get("name") or "")}
                for c in (columns if isinstance(columns, list) else [])
                if isinstance(c, dict)
            ],
            "doc_type": "dictionaries",
        }
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=[row],
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
        )

    if dataset == "interaction":
        if query.source != "zhiqiu_wechat":
            raise ProviderError("unsupported_dataset")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.search_interactions(
                stkcode=stkcode,
                entity=entity,
                search=keyword,
                date_limit=date_limit or "DATE_LIMIT_YEAR",
                page=1,
                page_size=limit,
            ),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_article_rows(payload, limit, doc_type="interaction")
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    if dataset == "focus":
        if query.source != "zhiqiu_wechat":
            raise ProviderError("unsupported_dataset")

        def _fetch_focus(client: Any) -> dict[str, Any]:
            return {
                "news_focus": client.get_news_focus(page=1, page_size=limit) or {},
                "viewpoint": client.get_viewpoint_news(page=1, page_size=limit) or {},
            }

        payload, used_account_id = await asyncio.to_thread(
            _run_pool, active_pool, accounts, _fetch_focus
        )
        focus_rows = _normalize_article_rows(
            payload.get("news_focus") or {"data": []}, limit, doc_type="news_focus"
        )
        vp_rows = _normalize_article_rows(
            payload.get("viewpoint") or {"data": {"list": []}}, limit, doc_type="viewpoint"
        )
        rows = (focus_rows + vp_rows)[: limit * 2]
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
        )

    if dataset == "hot_search":
        if query.source != "zhiqiu_wechat":
            raise ProviderError("unsupported_dataset")

        def _fetch_hot(client: Any) -> dict[str, Any]:
            return {
                "hot_search": client.get_hot_search() or {},
                "hot_questions": client.get_hot_questions() or {},
            }

        payload, used_account_id = await asyncio.to_thread(
            _run_pool, active_pool, accounts, _fetch_hot
        )
        hs_raw = (
            payload.get("hot_search", {}).get("data")
            if isinstance(payload.get("hot_search"), dict)
            else []
        )
        hq_raw = (
            payload.get("hot_questions", {}).get("data")
            if isinstance(payload.get("hot_questions"), dict)
            else []
        )
        row = {
            "hot_keywords": [
                {
                    "rank": _optional_int(x.get("RANK")),
                    "keyword": _strip_html(x.get("SEARCHTEXT") or ""),
                    "count": _optional_int(x.get("COUNT")),
                }
                for x in (hs_raw if isinstance(hs_raw, list) else [])[:limit]
                if isinstance(x, dict)
            ],
            "hot_questions": [
                {
                    "id": str(x.get("id") or ""),
                    "question": _strip_html(x.get("question") or ""),
                    "category": _strip_html(x.get("type") or "") or None,
                }
                for x in (hq_raw if isinstance(hq_raw, list) else [])[:limit]
                if isinstance(x, dict)
            ],
            "doc_type": "hot_search",
        }
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=[row],
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
        )

    if dataset == "investor":
        if query.source != "zhiqiu_transcript":
            raise ProviderError("unsupported_dataset")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.search_investor_relations(
                stkcode=stkcode,
                entity=entity,
                search=keyword,
                page=1,
                page_size=limit,
            ),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_article_rows(payload, limit, doc_type="investor")
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    if dataset == "conf":
        if query.source != "zhiqiu_transcript":
            raise ProviderError("unsupported_dataset")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.search_conferences(
                stkcode=stkcode,
                entity=entity,
                search=keyword,
                date_limit=date_limit or "DATE_LIMIT_YEAR",
                page=1,
                page_size=limit,
            ),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_article_rows(payload, limit, doc_type="conf")
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    if dataset == "conf_calendar":
        if query.source != "zhiqiu_transcript":
            raise ProviderError("unsupported_dataset")
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: client.get_conference_calendar(
                start_date=start_date, page=1, page_size=limit
            ),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        data_rows = payload.get("data") if isinstance(payload.get("data"), list) else []
        rows = _normalize_article_rows({"data": data_rows}, limit, doc_type="conf_calendar")
        return _finalize_json_result(
            result,
            dataset=dataset,
            rows=rows,
            raw_payload=payload,
            accounts_total=len(accounts),
            used_account_id=used_account_id,
            pagination_complete=len(rows) < limit,
        )

    doc_type_map = {
        ("zhiqiu_reports", "report"): ("REPORT", "report"),
        ("zhiqiu_reports", "rating"): ("RATINGREPORT", "rating"),
        ("zhiqiu_wechat", "news"): ("NEWS", "wechat"),
        ("zhiqiu_wechat", "auto_news"): ("CJAUTONEWS", "auto_news"),
        ("zhiqiu_wechat", "imp_news"): ("IMPNEWS", "imp_news"),
        ("zhiqiu_wechat", "event"): ("EVENTNODENEWS", "event"),
        ("zhiqiu_transcript", "meeting"): ("ZQMEETING", "meeting"),
    }
    mapping = doc_type_map.get((query.source, dataset))
    if mapping is None:
        raise ProviderError("unsupported_dataset")
    api_doc_type, normalized_type = mapping

    feel: int | None = None
    if query.parameters.get("negative_only") is True:
        feel = -1
    elif query.parameters.get("feel") is not None:
        feel = _optional_int(query.parameters.get("feel"))

    def _run_homepage_search(client: Any) -> dict[str, Any] | None:
        kwargs: dict[str, Any] = {
            "search": keyword,
            "date_limit": date_limit,
            "start_date": start_date,
            "end_date": end_date,
            "doc_types": api_doc_type,
            "page": 1,
            "page_size": limit,
        }
        if brokers:
            kwargs["brokers"] = brokers
        if feel is not None:
            kwargs["feel"] = feel
        if stkcode and dataset in {"imp_news", "report", "rating"}:
            kwargs["stkcodes"] = stkcode
        return client.search_homepage(**kwargs)

    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        active_pool,
        accounts,
        _run_homepage_search,
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")

    if normalized_type == "report":
        rows = _normalize_report_rows(payload, limit)
    else:
        rows = _normalize_article_rows(payload, limit, doc_type=normalized_type)

    return _finalize_json_result(
        result,
        dataset=dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < limit,
        limitations=[
            f"当前仅返回第 1 页至多 {limit} 条结果；多账号池已启用健康加权 LRU 轮动、温会话复用与失败冷却切换。"
        ],
    )


async def probe(
    *,
    connections: Any = None,
    pool: ZhiQiuAccountPool | None = None,
) -> dict[str, Any]:
    """Verify at least one configured Zhiqiu account can authenticate cleanly (respects quiet hours)."""
    active_pool = pool or _pool_for_connections(connections)
    try:
        accounts = await asyncio.to_thread(_read_accounts, connections)
    except ProviderError as exc:
        return {"health": "unavailable", "failure_code": str(exc)}

    sched = active_pool.schedule_status()
    if not sched.get("active", True):
        return {
            "health": "degraded",
            "failure_code": "quiet_hours",
            "accounts_total": len(accounts),
            "next_active_at": sched.get("next_active_at"),
            "pool_health": active_pool.health_summary(accounts),
        }

    try:
        _, used_account_id = await asyncio.to_thread(
            _run_pool,
            active_pool,
            accounts,
            lambda client: {"ok": bool(getattr(client, "_logged_in", False))},
        )
        log.info(
            "zhiqiu_probe_succeeded",
            account_id=used_account_id,
            pool_size=len(accounts),
        )
        return {
            "health": "healthy",
            "failure_code": None,
            "accounts_total": len(accounts),
            "pool_health": active_pool.health_summary(accounts),
        }
    except ProviderError as exc:
        return {"health": "unavailable", "failure_code": str(exc)}
