"""Dataset handlers for `zhiqiu_wechat`, `zhiqiu_transcript`, and homepage search."""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import Awaitable, Callable
from typing import Any

from ..providers import MAX_QUERY_BYTES, ProviderError, Result
from .helpers import (
    MAX_PDF_BYTES,
    FetchContext,
    _finalize_json_result,
    _optional_int,
    _require_report_id,
    _run_pool,
    _strip_html,
)
from .normalizers import (
    _normalize_article_rows,
    _normalize_meeting_detail,
    _normalize_news_detail,
    _normalize_report_rows,
)


async def _handle_news_detail(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_wechat":
        raise ProviderError("unsupported_dataset")
    report_id = _require_report_id(ctx.report_id)
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_news_detail(report_id),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    row = _normalize_news_detail(report_id, payload)
    raw_bytes = json.dumps(payload, ensure_ascii=False).encode()
    if len(raw_bytes) > MAX_QUERY_BYTES:
        raw_bytes = json.dumps(row, ensure_ascii=False).encode()
    ctx.result.rows = [row]
    ctx.result.raw = [raw_bytes]
    ctx.result.raw_bytes = len(raw_bytes)
    ctx.result.pages_fetched = 1
    ctx.result.pagination_complete = True
    ctx.result.status = "complete" if row.get("content") or row.get("title") else "empty"
    ctx.result.metadata = {
        "dataset": "news_detail",
        "account_pool_size": len(ctx.accounts),
        "account_id": used_account_id,
    }
    return ctx.result


async def _handle_meeting_detail(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_transcript":
        raise ProviderError("unsupported_dataset")
    report_id = _require_report_id(ctx.report_id)
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_meeting_detail(report_id),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    row = _normalize_meeting_detail(report_id, payload)
    raw_bytes = json.dumps(payload, ensure_ascii=False).encode()
    if len(raw_bytes) > MAX_QUERY_BYTES:
        raw_bytes = json.dumps(row, ensure_ascii=False).encode()
    ctx.result.rows = [row]
    ctx.result.raw = [raw_bytes]
    ctx.result.raw_bytes = len(raw_bytes)
    ctx.result.pages_fetched = 1
    ctx.result.pagination_complete = True
    ctx.result.status = "complete" if row.get("content") or row.get("title") else "empty"
    ctx.result.metadata = {
        "dataset": "meeting_detail",
        "account_pool_size": len(ctx.accounts),
        "account_id": used_account_id,
    }
    return ctx.result


async def _handle_cast(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_wechat":
        raise ProviderError("unsupported_dataset")
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.search_cast(ctx.keyword, page=1, page_size=ctx.limit),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_article_rows(payload, ctx.limit, doc_type="cast")
    return _finalize_json_result(
        ctx.result,
        dataset="cast",
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_investor_pdf(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_transcript":
        raise ProviderError("unsupported_dataset")
    report_id = _require_report_id(ctx.report_id)
    pdf_bytes, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.download_investor_pdf_bytes(report_id, max_bytes=MAX_PDF_BYTES),
    )
    ctx.result.rows = [
        {
            "attach_obj_id": report_id,
            "mime_type": "application/pdf",
            "size_bytes": len(pdf_bytes),
            "sha256": hashlib.sha256(pdf_bytes).hexdigest(),
            "doc_type": "investor_pdf",
        }
    ]
    ctx.result.raw = [pdf_bytes]
    ctx.result.raw_bytes = len(pdf_bytes)
    ctx.result.pages_fetched = 1
    ctx.result.pagination_complete = True
    ctx.result.status = "complete"
    ctx.result.metadata = {
        "dataset": "investor_pdf",
        "account_pool_size": len(ctx.accounts),
        "account_id": used_account_id,
        "mime_type": "application/pdf",
    }
    return ctx.result


async def _handle_interaction(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_wechat":
        raise ProviderError("unsupported_dataset")
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.search_interactions(
            stkcode=ctx.stkcode,
            entity=ctx.entity,
            search=ctx.keyword,
            date_limit=ctx.date_limit or "DATE_LIMIT_YEAR",
            page=1,
            page_size=ctx.limit,
        ),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_article_rows(payload, ctx.limit, doc_type="interaction")
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_focus(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_wechat":
        raise ProviderError("unsupported_dataset")

    def _fetch_focus(client: Any) -> dict[str, Any]:
        return {
            "news_focus": client.get_news_focus(page=1, page_size=ctx.limit) or {},
            "viewpoint": client.get_viewpoint_news(page=1, page_size=ctx.limit) or {},
        }

    payload, used_account_id = await asyncio.to_thread(
        _run_pool, ctx.active_pool, ctx.accounts, _fetch_focus
    )
    focus_rows = _normalize_article_rows(
        payload.get("news_focus") or {"data": []}, ctx.limit, doc_type="news_focus"
    )
    vp_rows = _normalize_article_rows(
        payload.get("viewpoint") or {"data": {"list": []}}, ctx.limit, doc_type="viewpoint"
    )
    rows = (focus_rows + vp_rows)[: ctx.limit * 2]
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
    )


async def _handle_hot_search(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_wechat":
        raise ProviderError("unsupported_dataset")

    def _fetch_hot(client: Any) -> dict[str, Any]:
        return {
            "hot_search": client.get_hot_search() or {},
            "hot_questions": client.get_hot_questions() or {},
        }

    payload, used_account_id = await asyncio.to_thread(
        _run_pool, ctx.active_pool, ctx.accounts, _fetch_hot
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
            for x in (hs_raw if isinstance(hs_raw, list) else [])[: ctx.limit]
            if isinstance(x, dict)
        ],
        "hot_questions": [
            {
                "id": str(x.get("id") or ""),
                "question": _strip_html(x.get("question") or ""),
                "category": _strip_html(x.get("type") or "") or None,
            }
            for x in (hq_raw if isinstance(hq_raw, list) else [])[: ctx.limit]
            if isinstance(x, dict)
        ],
        "doc_type": "hot_search",
    }
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=[row],
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
    )


async def _handle_investor(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_transcript":
        raise ProviderError("unsupported_dataset")
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.search_investor_relations(
            stkcode=ctx.stkcode,
            entity=ctx.entity,
            search=ctx.keyword,
            page=1,
            page_size=ctx.limit,
        ),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_article_rows(payload, ctx.limit, doc_type="investor")
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_conf(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_transcript":
        raise ProviderError("unsupported_dataset")
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.search_conferences(
            stkcode=ctx.stkcode,
            entity=ctx.entity,
            search=ctx.keyword,
            date_limit=ctx.date_limit or "DATE_LIMIT_YEAR",
            page=1,
            page_size=ctx.limit,
        ),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_article_rows(payload, ctx.limit, doc_type="conf")
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_conf_calendar(ctx: FetchContext) -> Result:
    if ctx.query.source != "zhiqiu_transcript":
        raise ProviderError("unsupported_dataset")
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_conference_calendar(
            start_date=ctx.start_date, page=1, page_size=ctx.limit
        ),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    data_rows = payload.get("data") if isinstance(payload.get("data"), list) else []
    rows = _normalize_article_rows({"data": data_rows}, ctx.limit, doc_type="conf_calendar")
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


SOCIAL_DATASET_HANDLERS: dict[str, Callable[[FetchContext], Awaitable[Result]]] = {
    "news_detail": _handle_news_detail,
    "meeting_detail": _handle_meeting_detail,
    "cast": _handle_cast,
    "investor_pdf": _handle_investor_pdf,
    "interaction": _handle_interaction,
    "focus": _handle_focus,
    "hot_search": _handle_hot_search,
    "investor": _handle_investor,
    "conf": _handle_conf,
    "conf_calendar": _handle_conf_calendar,
}

_HOMEPAGE_DOC_TYPE_MAP: dict[tuple[str, str], tuple[str, str]] = {
    ("zhiqiu_reports", "report"): ("REPORT", "report"),
    ("zhiqiu_reports", "rating"): ("RATINGREPORT", "rating"),
    ("zhiqiu_wechat", "news"): ("NEWS", "wechat"),
    ("zhiqiu_wechat", "auto_news"): ("CJAUTONEWS", "auto_news"),
    ("zhiqiu_wechat", "imp_news"): ("IMPNEWS", "imp_news"),
    ("zhiqiu_wechat", "event"): ("EVENTNODENEWS", "event"),
    ("zhiqiu_transcript", "meeting"): ("ZQMEETING", "meeting"),
}


async def fetch_homepage_search(ctx: FetchContext) -> Result:
    mapping = _HOMEPAGE_DOC_TYPE_MAP.get((ctx.query.source, ctx.dataset))
    if mapping is None:
        raise ProviderError("unsupported_dataset")
    api_doc_type, normalized_type = mapping

    feel: int | None = None
    if ctx.query.parameters.get("negative_only") is True:
        feel = -1
    elif ctx.query.parameters.get("feel") is not None:
        feel = _optional_int(ctx.query.parameters.get("feel"))

    def _run_homepage_search(client: Any) -> dict[str, Any] | None:
        kwargs: dict[str, Any] = {
            "search": ctx.keyword,
            "date_limit": ctx.date_limit,
            "start_date": ctx.start_date,
            "end_date": ctx.end_date,
            "doc_types": api_doc_type,
            "page": 1,
            "page_size": ctx.limit,
        }
        if ctx.brokers:
            kwargs["brokers"] = ctx.brokers
        if feel is not None:
            kwargs["feel"] = feel
        if ctx.stkcode and ctx.dataset in {"imp_news", "report", "rating"}:
            kwargs["stkcodes"] = ctx.stkcode
        return client.search_homepage(**kwargs)

    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        _run_homepage_search,
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")

    if normalized_type == "report":
        rows = _normalize_report_rows(payload, ctx.limit)
    else:
        rows = _normalize_article_rows(payload, ctx.limit, doc_type=normalized_type)

    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
        limitations=[
            f"当前仅返回第 1 页至多 {ctx.limit} 条结果；多账号池已启用健康加权 LRU 轮动、温会话复用与失败冷却切换。"
        ],
    )
