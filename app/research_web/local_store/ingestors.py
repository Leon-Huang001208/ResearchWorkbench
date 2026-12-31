"""Multi-category DataHub ingestors and strictly read-only local cache/archive importers.

Backward-compatible facade delegating domain adapters to `app.research_web.local_store.ingest_parts`.
All public/private symbols and monkeypatch points (`datahub_fetch`, `_check_source_readiness`,
`MarketProvider`, etc.) are preserved directly on this module.
"""

from __future__ import annotations

import asyncio
from collections.abc import Callable, Sequence
from datetime import date, datetime
from pathlib import Path
from typing import Any

import httpx

from core.observability import get_logger

from ..datahub.catalog import DISABLED
from ..datahub.providers import fetch as datahub_fetch
from ..datahub.providers_market import MarketProvider
from .ingest_parts import (
    _CNY_STOCK_UNITS,
    _SHANGHAI_TZ,
    _TINYSOFT_UNVERIFIED_UNITS,
    DATASET_REGISTRY,
    DATASET_SUPPORTED_SOURCES,
    DEFAULT_BOUNDED_CN_MACRO,
    DEFAULT_BOUNDED_ETFS,
    DEFAULT_BOUNDED_FUNDS,
    DEFAULT_BOUNDED_INDICES,
    DEFAULT_BOUNDED_MACRO_SERIES,
    DEFAULT_BOUNDED_NEWS_SOURCES,
    DEFAULT_BOUNDED_SYMBOLS,
    DEFAULT_DATA_HOME,
    DEFAULT_OVERVIEW_SECTIONS,
    DEFAULT_ZQ_ARCHIVE_ROOT,
    IngestOutcome,
    _bars_daily_records_from_result,
    _bars_units_for_source,
    _check_source_readiness,
    _default_date_window,
    _extract_aihot_plain_text,
    _fetch_akshare_minute_sync,
    _ingest_adjustment_factors,
    _ingest_bars_daily,
    _ingest_bars_minute,
    _ingest_bea_archive,
    _ingest_cn_macro,
    _ingest_financials,
    _ingest_fund_nav,
    _ingest_global_edb,
    _ingest_knowledge_archive,
    _ingest_market_overview,
    _ingest_news_telegraph,
    _ingest_trading_calendar,
    _json_safe_df_value,
    _latest_quarter_periods,
    _make_raw_payload,
    _open_ro_sqlite_external,
    _parse_global_edb_target,
    _read_bytes_ro,
    _result_raw_bytes,
    _safe_date_str,
    _safe_float,
    _safe_utc_iso,
    _sanitize_error_message,
    _sina_exchange_symbol,
    _strip_exchange_code,
    _utc_now,
    classify_failure,
    get_dataset_spec,
    import_local_asset_directory,
    import_local_event_timeline,
    import_local_knowledge_sync,
    import_local_market_cache,
    import_zq_archive,
)
from .models import DatasetSyncSpec, LocalStoreError, normalize_date_str

log = get_logger(__name__)

__all__ = [
    "DATASET_REGISTRY",
    "DATASET_SUPPORTED_SOURCES",
    "DEFAULT_BOUNDED_CN_MACRO",
    "DEFAULT_BOUNDED_ETFS",
    "DEFAULT_BOUNDED_FUNDS",
    "DEFAULT_BOUNDED_INDICES",
    "DEFAULT_BOUNDED_MACRO_SERIES",
    "DEFAULT_BOUNDED_NEWS_SOURCES",
    "DEFAULT_BOUNDED_SYMBOLS",
    "DEFAULT_DATA_HOME",
    "DEFAULT_OVERVIEW_SECTIONS",
    "DEFAULT_ZQ_ARCHIVE_ROOT",
    "_CNY_STOCK_UNITS",
    "_SHANGHAI_TZ",
    "_TINYSOFT_UNVERIFIED_UNITS",
    "IngestOutcome",
    "MarketProvider",
    "_bars_daily_records_from_result",
    "_bars_units_for_source",
    "_check_source_readiness",
    "_default_date_window",
    "_extract_aihot_plain_text",
    "_fetch_akshare_minute_sync",
    "_ingest_adjustment_factors",
    "_ingest_bars_daily",
    "_ingest_bars_minute",
    "_ingest_bea_archive",
    "_ingest_cn_macro",
    "_ingest_financials",
    "_ingest_fund_nav",
    "_ingest_global_edb",
    "_ingest_knowledge_archive",
    "_ingest_market_overview",
    "_ingest_news_telegraph",
    "_ingest_trading_calendar",
    "_json_safe_df_value",
    "_latest_quarter_periods",
    "_make_raw_payload",
    "_open_ro_sqlite_external",
    "_parse_global_edb_target",
    "_read_bytes_ro",
    "_result_raw_bytes",
    "_safe_date_str",
    "_safe_float",
    "_safe_utc_iso",
    "_sanitize_error_message",
    "_sina_exchange_symbol",
    "_strip_exchange_code",
    "_utc_now",
    "_validate_dataset_source",
    "classify_failure",
    "datahub_fetch",
    "get_dataset_spec",
    "import_local_asset_directory",
    "import_local_event_timeline",
    "import_local_knowledge_sync",
    "import_local_market_cache",
    "import_zq_archive",
    "ingest_dataset",
]


def _validate_dataset_source(
    spec: DatasetSyncSpec, requested_source: str | None
) -> tuple[str, bool]:
    """Resolve and validate source against DATASET_SUPPORTED_SOURCES; return (source, explicit)."""
    if requested_source is None or requested_source.strip() in {"", "auto"}:
        return spec.default_source, False
    cleaned = requested_source.strip()
    if cleaned == "all" and spec.dataset_id in {
        "news_text_kb.news_telegraph",
        "macro_edb.global_edb",
    }:
        return spec.default_source, False
    supported = DATASET_SUPPORTED_SOURCES.get(spec.dataset_id, (spec.default_source,))
    if cleaned not in supported:
        if cleaned in DISABLED:
            raise LocalStoreError("source_disabled", f"source '{cleaned}' is disabled in catalog")
        raise LocalStoreError(
            "unsupported_source",
            f"source '{cleaned}' is not supported for {spec.dataset_id}",
        )
    return cleaned, True


async def ingest_dataset(
    spec: DatasetSyncSpec,
    *,
    source: str | None = None,
    items: Sequence[str] | None = None,
    start_date: date | str | None = None,
    end_date: date | str | None = None,
    transport: httpx.AsyncBaseTransport | None = None,
    connections: Any = None,
    data_home: Path | None = None,
    zq_archive: Path | None = None,
    ak_sdk: Any = None,
    clock: Callable[[], datetime] | None = None,
) -> IngestOutcome:
    """Dispatch ingestion for a single DatasetSyncSpec and bounded item batch."""
    try:
        effective_source, explicit_source = _validate_dataset_source(spec, source)
    except LocalStoreError as exc:
        status = "skipped_disabled" if exc.code == "source_disabled" else "skipped_unconfigured"
        return IngestOutcome(
            status=status,
            scope_key=items[0] if items and len(items) == 1 else "*",
            error_code=exc.code,
            error_message=exc.message,
        )

    target_items = tuple(items) if items is not None else spec.bounded_symbols
    start_str, end_str = _default_date_window(start_date, end_date, clock=clock)

    if spec.dataset_id in {
        "market_quotes_indices.stock_daily.none",
        "market_quotes_indices.stock_daily.qfq",
        "market_quotes_indices.stock_daily.hfq",
        "market_quotes_indices.etf_daily.none",
        "market_quotes_indices.index_daily.none",
    }:
        return await _ingest_bars_daily(
            spec,
            source=effective_source,
            items=target_items,
            start_date=start_str,
            end_date=end_str,
            transport=transport,
            connections=connections,
            clock=clock,
        )

    if spec.dataset_id == "market_quotes_indices.adjustment_factors":
        return await _ingest_adjustment_factors(
            spec,
            source=effective_source,
            items=target_items,
            start_date=start_str,
            end_date=end_str,
            connections=connections,
            clock=clock,
        )

    if spec.dataset_id in {
        "market_quotes_indices.stock_minute.1m.none",
        "market_quotes_indices.stock_minute.5m.none",
        "market_quotes_indices.etf_minute.1m.none",
    }:
        return await _ingest_bars_minute(
            spec,
            source=effective_source,
            items=target_items,
            start_date=start_str,
            end_date=end_str,
            connections=connections,
            ak_sdk=ak_sdk,
            clock=clock,
        )

    if spec.dataset_id == "market_quotes_indices.market_overview":
        if effective_source == "local_cache":
            return await asyncio.to_thread(
                import_local_market_cache, data_home, ingested_at=_utc_now(clock)
            )
        return await _ingest_market_overview(
            spec,
            source=effective_source,
            items=target_items,
            transport=transport,
            connections=connections,
            clock=clock,
        )

    if spec.dataset_id == "market_quotes_indices.trading_calendar":
        return await _ingest_trading_calendar(
            spec,
            source=effective_source,
            start_date=start_str,
            end_date=end_str,
            transport=transport,
            connections=connections,
            clock=clock,
        )

    if spec.dataset_id == "financials_fundamentals.financial_statements":
        return await _ingest_financials(
            spec,
            source=effective_source,
            items=target_items,
            end_date=end_str,
            transport=transport,
            connections=connections,
            clock=clock,
        )

    if spec.dataset_id == "financials_fundamentals.fund_nav":
        return await _ingest_fund_nav(
            spec,
            source=effective_source,
            items=target_items,
            start_date=normalize_date_str(start_date) if start_date is not None else None,
            end_date=normalize_date_str(end_date) if end_date is not None else None,
            transport=transport,
            clock=clock,
        )

    if spec.dataset_id == "macro_edb.cn_macro":
        return await _ingest_cn_macro(
            spec,
            source=effective_source,
            items=target_items,
            start_date=start_str,
            end_date=end_str,
            transport=transport,
            clock=clock,
        )

    if spec.dataset_id == "macro_edb.global_edb":
        return await _ingest_global_edb(
            spec,
            source=effective_source,
            items=target_items,
            start_date=start_str,
            end_date=end_str,
            transport=transport,
            connections=connections,
            clock=clock,
            explicit_source=explicit_source,
        )

    if spec.dataset_id == "macro_edb.bea_archive":
        return await _ingest_bea_archive(spec, transport=transport, clock=clock)

    if spec.dataset_id == "news_text_kb.news_telegraph":
        return await _ingest_news_telegraph(
            spec,
            source=effective_source,
            items=target_items,
            transport=transport,
            connections=connections,
            clock=clock,
            explicit_source=explicit_source,
        )

    if spec.dataset_id == "news_text_kb.knowledge_archive":
        return await _ingest_knowledge_archive(
            items=target_items,
            data_home=data_home,
            zq_archive=zq_archive,
            clock=clock,
        )

    raise LocalStoreError("unknown_dataset", f"unsupported_dataset:{spec.dataset_id}")
