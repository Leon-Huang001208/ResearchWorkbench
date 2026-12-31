"""Standalone Zhiqiu DataHub provider facade powered by the health-weighted LRU account pool."""

from __future__ import annotations

import asyncio
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.observability import get_logger

from .contracts import BusinessQuery
from .providers import ProviderError, Result
from .zhiqiu_client.pool import ZhiQiuAccountPool, default_client_factory
from .zhiqiu_parts.dispatch_reports import REPORTS_DATASET_HANDLERS
from .zhiqiu_parts.dispatch_social import SOCIAL_DATASET_HANDLERS, fetch_homepage_search
from .zhiqiu_parts.helpers import (
    _ENTITY_STOCK_RE,
    _HTML_BLOCK_BREAK_RE,
    _HTML_TAG_RE,
    _MULTI_NL_RE,
    _STKCODE_RE,
    _THINK_BLOCK_RE,
    _WS_RE,
    DEFAULT_SEARCH_LIMIT,
    MAX_PDF_BYTES,
    MAX_SEARCH_LIMIT,
    SHANGHAI_TZ,
    ZHIQIU_SOURCES,
    FetchContext,
    _dict_or,
    _download_pdf_bytes,
    _extract_authors,
    _extract_entity_stock,
    _extract_entity_tags,
    _extract_stkcode,
    _extract_stock_field,
    _finalize_json_result,
    _format_timestamp,
    _html_to_paragraphs,
    _list_or_empty,
    _optional_float,
    _optional_int,
    _parse_limit,
    _read_accounts,
    _resolve_dataset,
    _run_pool,
    _strip_html,
    _strip_think_tags,
)
from .zhiqiu_parts.normalizers import (
    _normalize_analyst_bundle,
    _normalize_article_rows,
    _normalize_charts,
    _normalize_concept_daily,
    _normalize_hot_products,
    _normalize_meeting_detail,
    _normalize_morning_reports,
    _normalize_news_detail,
    _normalize_product_stocks,
    _normalize_report_detail,
    _normalize_report_rows,
    _normalize_rights,
    _normalize_stock_expectation,
    _normalize_stock_graph,
)

log = get_logger(__name__)

# Backward-compatible aliases for callers/tests importing from providers_zhiqiu
ZhiqiuAccountPool = ZhiQiuAccountPool
_default_client_factory = default_client_factory

_POOL_LOCK = threading.Lock()
_POOLS_BY_ROOT: dict[str, ZhiQiuAccountPool] = {}

_DATASET_HANDLERS = {
    **REPORTS_DATASET_HANDLERS,
    **SOCIAL_DATASET_HANDLERS,
}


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
    stkcode = _extract_stkcode(
        query.parameters.get("stkcode"),
        query.parameters.get("stock_code"),
        query.parameters.get("asset"),
        keyword,
    )
    entity = str(query.parameters.get("entity") or "").strip()
    brokers = str(query.parameters.get("brokers") or "").strip()

    result = Result(
        source_url="https://www.kanzhiqiu.com",
        provider_id=query.source,
        as_of=datetime.now(UTC).isoformat(),
    )
    ctx = FetchContext(
        query=query,
        active_pool=active_pool,
        accounts=accounts,
        dataset=dataset,
        keyword=keyword,
        start_date=start_date,
        end_date=end_date,
        date_limit=date_limit,
        report_id=report_id,
        limit=limit,
        stkcode=stkcode,
        entity=entity,
        brokers=brokers,
        result=result,
    )
    handler = _DATASET_HANDLERS.get(dataset)
    if handler is not None:
        return await handler(ctx)
    return await fetch_homepage_search(ctx)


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


__all__ = [
    "DEFAULT_SEARCH_LIMIT",
    "MAX_PDF_BYTES",
    "MAX_SEARCH_LIMIT",
    "SHANGHAI_TZ",
    "ZHIQIU_SOURCES",
    "_ENTITY_STOCK_RE",
    "_HTML_BLOCK_BREAK_RE",
    "_HTML_TAG_RE",
    "_MULTI_NL_RE",
    "_STKCODE_RE",
    "_THINK_BLOCK_RE",
    "_WS_RE",
    "ZhiQiuAccountPool",
    "ZhiqiuAccountPool",
    "_default_client_factory",
    "_dict_or",
    "_download_pdf_bytes",
    "_extract_authors",
    "_extract_entity_stock",
    "_extract_entity_tags",
    "_extract_stkcode",
    "_extract_stock_field",
    "_finalize_json_result",
    "_format_timestamp",
    "_html_to_paragraphs",
    "_list_or_empty",
    "_normalize_analyst_bundle",
    "_normalize_article_rows",
    "_normalize_charts",
    "_normalize_concept_daily",
    "_normalize_hot_products",
    "_normalize_meeting_detail",
    "_normalize_morning_reports",
    "_normalize_news_detail",
    "_normalize_product_stocks",
    "_normalize_report_detail",
    "_normalize_report_rows",
    "_normalize_rights",
    "_normalize_stock_expectation",
    "_normalize_stock_graph",
    "_optional_float",
    "_optional_int",
    "_parse_limit",
    "_pool_for_connections",
    "_read_accounts",
    "_resolve_dataset",
    "_run_pool",
    "_strip_html",
    "_strip_think_tags",
    "fetch",
    "probe",
]
