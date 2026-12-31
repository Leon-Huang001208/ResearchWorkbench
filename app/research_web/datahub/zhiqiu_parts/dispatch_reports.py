"""Dataset handlers for `zhiqiu_reports` (PDFs, charts, expectations, graphs, announcements)."""

from __future__ import annotations

import asyncio
import hashlib
import re
from collections.abc import Awaitable, Callable
from typing import Any

from ..providers import ProviderError, Result
from .helpers import (
    MAX_PDF_BYTES,
    FetchContext,
    _download_pdf_bytes,
    _finalize_json_result,
    _optional_int,
    _require_report_id,
    _run_pool,
    _strip_html,
)
from .normalizers import (
    _normalize_analyst_bundle,
    _normalize_article_rows,
    _normalize_charts,
    _normalize_concept_daily,
    _normalize_hot_products,
    _normalize_morning_reports,
    _normalize_product_stocks,
    _normalize_report_detail,
    _normalize_rights,
    _normalize_stock_expectation,
    _normalize_stock_graph,
)


def _require_reports_source(ctx: FetchContext) -> None:
    if ctx.query.source != "zhiqiu_reports":
        raise ProviderError("unsupported_dataset")


async def _handle_pdf(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    report_id = _require_report_id(ctx.report_id)
    pdf_bytes, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: _download_pdf_bytes(client, report_id),
    )
    digest = hashlib.sha256(pdf_bytes).hexdigest()
    ctx.result.rows = [
        {
            "attach_obj_id": report_id,
            "mime_type": "application/pdf",
            "size_bytes": len(pdf_bytes),
            "sha256": digest,
            "pdf_available": True,
        }
    ]
    ctx.result.raw = [pdf_bytes]
    ctx.result.raw_bytes = len(pdf_bytes)
    ctx.result.pages_fetched = 1
    ctx.result.pagination_complete = True
    ctx.result.status = "complete"
    ctx.result.metadata = {
        "dataset": "pdf",
        "account_pool_size": len(ctx.accounts),
        "account_id": used_account_id,
        "mime_type": "application/pdf",
    }
    ctx.result.limitations = ["原版 PDF 字节保存在本次快照原始附件中，受单文件 16 MiB 上限约束。"]
    return ctx.result


async def _handle_report_detail(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    report_id = _require_report_id(ctx.report_id)
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_report_detail(report_id),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    row = _normalize_report_detail(report_id, payload)
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=[row],
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
    )


async def _handle_docqa(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    report_id = _require_report_id(ctx.report_id)
    question = str(
        ctx.query.parameters.get("question") or ctx.query.parameters.get("query") or ""
    ).strip()
    if not question:
        question = "提取该研报的核心观点，分点列出"
    answer, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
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
        ctx.result,
        dataset=ctx.dataset,
        rows=[row] if answer_text else [],
        raw_payload=row,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
    )


async def _handle_expect(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    if not ctx.stkcode:
        raise ProviderError("invalid_stock_code")
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_stock_expectation(ctx.stkcode),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    row = _normalize_stock_expectation(ctx.stkcode, payload)
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=[row],
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
    )


async def _handle_graph(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    stock_name = ctx.entity or ctx.keyword
    if not stock_name:
        raise ProviderError("invalid_query")
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_stock_graph(stock_name),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    row = _normalize_stock_graph(stock_name, payload, ctx.limit)
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=[row],
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
    )


async def _handle_product_stocks(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    product_name = str(ctx.query.parameters.get("product") or ctx.keyword).strip()
    if not product_name:
        raise ProviderError("invalid_query")
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_hot_product_stocks(product_name, page_size=ctx.limit),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_product_stocks(payload, ctx.limit)
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_hot_products(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    days = _optional_int(ctx.query.parameters.get("days")) or 1
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_hot_products_rank(day=days, page_size=ctx.limit),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_hot_products(payload, ctx.limit)
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_chart(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    if not ctx.keyword:
        raise ProviderError("invalid_query")
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.search_charts(ctx.keyword, size=ctx.limit),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_charts(payload, ctx.limit)
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_chart_image(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    report_id = _require_report_id(ctx.report_id)
    doc_ref = str(ctx.query.parameters.get("query") or "").strip()
    (img_bytes, mime), used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.download_chart_image_bytes(
            report_id, doc_id=doc_ref, max_bytes=MAX_PDF_BYTES
        ),
    )
    ctx.result.rows = [
        {
            "pic_id": report_id,
            "mime_type": mime,
            "size_bytes": len(img_bytes),
            "sha256": hashlib.sha256(img_bytes).hexdigest(),
            "doc_type": "chart_image",
        }
    ]
    ctx.result.raw = [img_bytes]
    ctx.result.raw_bytes = len(img_bytes)
    ctx.result.pages_fetched = 1
    ctx.result.pagination_complete = True
    ctx.result.status = "complete"
    ctx.result.metadata = {
        "dataset": "chart_image",
        "account_pool_size": len(ctx.accounts),
        "account_id": used_account_id,
        "mime_type": mime,
    }
    return ctx.result


async def _handle_chart_excel(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    report_id = _require_report_id(ctx.report_id)
    (xlsx_bytes, mime), used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.download_chart_excel_bytes(report_id, max_bytes=MAX_PDF_BYTES),
    )
    ctx.result.rows = [
        {
            "pic_id": report_id,
            "mime_type": mime,
            "size_bytes": len(xlsx_bytes),
            "sha256": hashlib.sha256(xlsx_bytes).hexdigest(),
            "doc_type": "chart_excel",
        }
    ]
    ctx.result.raw = [xlsx_bytes]
    ctx.result.raw_bytes = len(xlsx_bytes)
    ctx.result.pages_fetched = 1
    ctx.result.pagination_complete = True
    ctx.result.status = "complete"
    ctx.result.metadata = {
        "dataset": "chart_excel",
        "account_pool_size": len(ctx.accounts),
        "account_id": used_account_id,
        "mime_type": mime,
    }
    return ctx.result


async def _handle_comment(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.search_comments(ctx.keyword, page=1, page_size=ctx.limit),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_article_rows(payload, ctx.limit, doc_type="comment")
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_morning(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_morning_reports(page=1, page_size=ctx.limit),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_morning_reports(payload, ctx.limit)
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_concept_daily(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    if ctx.report_id:
        report_id = _require_report_id(ctx.report_id)
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            ctx.active_pool,
            ctx.accounts,
            lambda client: client.get_concept_daily_detail(report_id),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_concept_daily(payload, 1, single=True)
    else:
        payload, used_account_id = await asyncio.to_thread(
            _run_pool,
            ctx.active_pool,
            ctx.accounts,
            lambda client: client.get_concept_daily_list(page=1, page_size=ctx.limit),
        )
        if not isinstance(payload, dict):
            raise ProviderError("vendor_schema_invalid")
        rows = _normalize_concept_daily(payload, ctx.limit, single=False)
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=bool(ctx.report_id) or len(rows) < ctx.limit,
    )


async def _handle_announcement(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    market = str(ctx.query.parameters.get("market") or "A").strip().upper()
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.search_announcements(
            stkcode=ctx.stkcode,
            search=ctx.keyword,
            market=market,
            date_limit=ctx.date_limit or "DATE_LIMIT_YEAR",
            page=1,
            page_size=ctx.limit,
        ),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    rows = _normalize_article_rows(
        payload, ctx.limit, doc_type="hk_announcement" if market == "HK" else "announcement"
    )
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=rows,
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
        pagination_complete=len(rows) < ctx.limit,
    )


async def _handle_analyst(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    analyst_id = str(ctx.query.parameters.get("analyst_id") or ctx.report_id).strip()
    if not analyst_id or not re.fullmatch(r"\d{1,16}", analyst_id):
        raise ProviderError("invalid_analyst_id")

    def _fetch_analyst(client: Any) -> dict[str, Any]:
        stocks_p = client.get_analyst_cover_stocks(analyst_id, page=1, rows=ctx.limit)
        reports_p = client.get_analyst_cover_reports(analyst_id, page=1, rows=ctx.limit)
        return {"stocks": stocks_p, "reports": reports_p}

    bundle, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        _fetch_analyst,
    )
    row = _normalize_analyst_bundle(
        analyst_id,
        bundle.get("stocks") if isinstance(bundle, dict) else None,
        bundle.get("reports") if isinstance(bundle, dict) else None,
        ctx.limit,
    )
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=[row],
        raw_payload=bundle,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
    )


async def _handle_rights(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)
    payload, used_account_id = await asyncio.to_thread(
        _run_pool,
        ctx.active_pool,
        ctx.accounts,
        lambda client: client.get_my_rights(),
    )
    if not isinstance(payload, dict):
        raise ProviderError("vendor_schema_invalid")
    row = _normalize_rights(payload)
    return _finalize_json_result(
        ctx.result,
        dataset=ctx.dataset,
        rows=[row],
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
    )


async def _handle_dictionaries(ctx: FetchContext) -> Result:
    _require_reports_source(ctx)

    def _fetch_dicts(client: Any) -> dict[str, Any]:
        return {
            "industries": client.get_industries() or {},
            "sectors": client.get_sectors() or {},
        }

    payload, used_account_id = await asyncio.to_thread(
        _run_pool, ctx.active_pool, ctx.accounts, _fetch_dicts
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
        ctx.result,
        dataset=ctx.dataset,
        rows=[row],
        raw_payload=payload,
        accounts_total=len(ctx.accounts),
        used_account_id=used_account_id,
    )


REPORTS_DATASET_HANDLERS: dict[str, Callable[[FetchContext], Awaitable[Result]]] = {
    "pdf": _handle_pdf,
    "report_detail": _handle_report_detail,
    "docqa": _handle_docqa,
    "expect": _handle_expect,
    "graph": _handle_graph,
    "product_stocks": _handle_product_stocks,
    "hot_products": _handle_hot_products,
    "chart": _handle_chart,
    "chart_image": _handle_chart_image,
    "chart_excel": _handle_chart_excel,
    "comment": _handle_comment,
    "morning": _handle_morning,
    "concept_daily": _handle_concept_daily,
    "announcement": _handle_announcement,
    "analyst": _handle_analyst,
    "rights": _handle_rights,
    "dictionaries": _handle_dictionaries,
}
