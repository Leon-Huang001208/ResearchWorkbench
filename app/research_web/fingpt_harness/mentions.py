"""Unified `@` Mentions search service for FinGPT V3-M2 (tickers, session files, knowledge, reports)."""

from __future__ import annotations

import asyncio
from typing import Any

from core.observability import get_logger

from ..asset_directory import _pinyin_alias_score, pinyin_abbr
from .mentions_parts.fallback_catalog import _FALLBACK_TICKERS
from .mentions_parts.session_files import search_session_files_for_mentions
from .mentions_parts.ticker_search import (
    _SIX_DIGIT_RE,
    DEFAULT_MENTION_LIMIT,
    MAX_MENTION_LIMIT,
    _clamp_limit,
    _format_ticker_item,
    _normalize_lake_market_and_type,
    _resolve_asset_directory,
    _resolve_local_reader,
    _resolve_multi_asset_directory,
    _score_ticker_row,
    _synthesize_six_digit_multi_assets,
    _watchlist_ticker_rows,
    search_tickers_for_mentions,
)

log = get_logger(__name__)

_KNOWLEDGE_TIMEOUT_SECONDS = 2.5

__all__ = [
    "DEFAULT_MENTION_LIMIT",
    "MAX_MENTION_LIMIT",
    "_FALLBACK_TICKERS",
    "_KNOWLEDGE_TIMEOUT_SECONDS",
    "_SIX_DIGIT_RE",
    "_clamp_limit",
    "_format_ticker_item",
    "_normalize_lake_market_and_type",
    "_pinyin_alias_score",
    "_resolve_asset_directory",
    "_resolve_local_reader",
    "_resolve_multi_asset_directory",
    "_score_ticker_row",
    "_synthesize_six_digit_multi_assets",
    "_watchlist_ticker_rows",
    "pinyin_abbr",
    "search_mentions",
    "search_session_files_for_mentions",
    "search_tickers_for_mentions",
]


async def search_mentions(
    orch: Any,
    *,
    query: str = "",
    session_id: str | None = None,
    limit: int = DEFAULT_MENTION_LIMIT,
    research_service: Any = None,
    request: Any = None,
) -> dict[str, Any]:
    """Unified `@` mentions search across tickers, session files, private knowledge, and internal reports."""
    bounded = _clamp_limit(limit)
    q_clean = str(query or "").strip()[:120]
    effective_research = research_service or getattr(orch, "_research_service", None)

    if q_clean:
        multi_directory = _resolve_multi_asset_directory(effective_research, orch=orch)
        ensure_loaded = (
            getattr(multi_directory, "ensure_loaded", None) if multi_directory is not None else None
        )
        if callable(ensure_loaded):
            try:
                await ensure_loaded(timeout=2.5)
            except Exception as exc:  # noqa: BLE001 - never block mentions on refresh failure
                log.debug("fingpt_mentions_multi_dir_wait_skipped", error_type=type(exc).__name__)

    tickers = search_tickers_for_mentions(
        q_clean,
        research_service=effective_research,
        orch=orch,
        limit=bounded,
    )
    session_files = search_session_files_for_mentions(
        orch,
        session_id=session_id,
        query=q_clean,
        limit=bounded,
    )

    knowledge_items: list[dict[str, Any]] = []
    report_items: list[dict[str, Any]] = []
    picker = None
    try:
        picker = orch.get_library_picker(research_service=effective_research)
    except Exception as exc:  # noqa: BLE001 - degrade gracefully
        log.debug("fingpt_mentions_picker_unavailable", error_type=type(exc).__name__)
        picker = None

    if picker is not None:
        try:
            kb_res = await asyncio.wait_for(
                picker.search_knowledge(q_clean, limit=bounded),
                timeout=_KNOWLEDGE_TIMEOUT_SECONDS,
            )
            for row in (kb_res or {}).get("items") or []:
                if not isinstance(row, dict):
                    continue
                sid_val = str(row.get("source_id") or "").strip()
                if not sid_val:
                    continue
                kb_name = str(row.get("kb_name") or "").strip()
                fmt = str(row.get("format") or "document").strip().lower()
                subtitle = (
                    " · ".join(bit for bit in (kb_name, fmt.upper() if fmt else "") if bit)
                    or "私有知识库"
                )
                knowledge_items.append(
                    {
                        "kind": "knowledge",
                        "id": sid_val,
                        "source_id": sid_val,
                        "title": str(row.get("title") or sid_val),
                        "version": str(row.get("version") or "1"),
                        "kb_name": kb_name,
                        "format": fmt,
                        "subtitle": subtitle,
                    }
                )
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            log.debug("fingpt_mentions_knowledge_skipped", error_type=type(exc).__name__)

        try:
            rep_res = picker.search_reports(q_clean, limit=bounded, request=request)
            for row in (rep_res or {}).get("items") or []:
                if not isinstance(row, dict):
                    continue
                sid_val = str(row.get("source_id") or "").strip()
                if not sid_val:
                    continue
                period = str(row.get("period_label") or "").strip()
                fmt = str(row.get("format") or "md").strip().lower()
                subtitle = (
                    " · ".join(bit for bit in (period, fmt.upper() if fmt else "") if bit)
                    or "内部研报库"
                )
                report_items.append(
                    {
                        "kind": "report",
                        "id": sid_val,
                        "source_id": sid_val,
                        "title": str(row.get("title") or sid_val),
                        "version": str(row.get("version") or "draft"),
                        "period_label": period,
                        "format": fmt,
                        "subtitle": subtitle,
                    }
                )
        except Exception as exc:  # noqa: BLE001 - degrade gracefully
            log.debug("fingpt_mentions_reports_skipped", error_type=type(exc).__name__)

    return {
        "query": q_clean,
        "tickers": tickers[:bounded],
        "session_files": session_files[:bounded],
        "knowledge": knowledge_items[:bounded],
        "reports": report_items[:bounded],
    }
