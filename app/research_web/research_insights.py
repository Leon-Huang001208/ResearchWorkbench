"""Research Insights aggregator: reports, disclosures, transcripts, and local knowledge docs.

Backward-compatible facade over cohesive submodules under `app.research_web.insights_parts`.
"""

from __future__ import annotations

import asyncio
from typing import Any

from core.observability import get_logger

from .discovery.news_center import _is_blocked_short_name, _load_active_holdings
from .discovery.opinions import DETAIL_ID_RE, _normalize_opinion, _shanghai_stamp
from .discovery.sources import safe_url, stamp, string
from .hot_insights import is_quiet_hours_failure
from .insights_parts.constants import (
    _ATTACH_ID_RE,
    _BARE_CN_RE,
    _BARE_US_RE,
    _CHANNEL_LABELS,
    _CN_ASSET_RE,
    _HK_ASSET_RE,
    _LOW_SIGNAL_REPORT_TITLES,
    _SEC_KEY_FORMS,
    _SEC_TICKER_CIKS,
    _SHANGHAI_TZ,
    _US_ASSET_RE,
    CACHE_SECONDS,
    DETAIL_CACHE_SECONDS,
    PDF_CACHE_MAX_ITEMS,
    _clean_report_source,
    _dedup_title_key,
    _parse_rss_or_iso_date,
    _zhiqiu_pdf_preview_url,
    normalize_lookup_asset,
)
from .insights_parts.detail_mixin import InsightsDetailMixin
from .insights_parts.listing_mixin import InsightsListingMixin
from .insights_parts.local_docs import (
    _collect_local_docs,
    _latest_disk_reports_payload,
    _watchlist_assets,
    build_research_docs_response,
)
from .insights_parts.media_mixin import InsightsMediaMixin
from .insights_parts.normalizers_domestic import (
    _apply_holding_tags,
    _normalize_datahub_reports,
    _normalize_eastmoney_announcements,
    _normalize_gangtise_announcements,
    _normalize_gjresearch_reports,
    _normalize_golddata_reports,
    _normalize_transcripts,
    _normalize_zhiqiu_announcements,
    _normalize_zhiqiu_comments,
    _normalize_zhiqiu_concept_dailies,
    _normalize_zhiqiu_investors,
    _normalize_zhiqiu_meetings,
    _normalize_zhiqiu_mornings,
    _normalize_zhiqiu_reports,
    _normalize_zhiqiu_wechat,
)
from .insights_parts.normalizers_global import (
    _normalize_fed_ecb_rss,
    _normalize_guosheng_reports,
    _normalize_huayuan_papers,
    _normalize_sec_edgar_fulltext,
    _normalize_sec_edgar_submissions,
)
from .store import StoreError

log = get_logger(__name__)


class ResearchInsightsService(
    InsightsListingMixin,
    InsightsDetailMixin,
    InsightsMediaMixin,
):
    """Bounded aggregator & on-demand reader for Page 3 Research Insights."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._detail_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._pdf_cache: dict[str, tuple[float, bytes]] = {}
        self._docqa_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._chart_search_cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._chart_image_cache: dict[str, tuple[float, tuple[bytes, str]]] = {}
        self._chart_excel_cache: dict[str, tuple[float, tuple[bytes, str, str]]] = {}


__all__ = [
    "CACHE_SECONDS",
    "DETAIL_CACHE_SECONDS",
    "DETAIL_ID_RE",
    "PDF_CACHE_MAX_ITEMS",
    "_ATTACH_ID_RE",
    "_BARE_CN_RE",
    "_BARE_US_RE",
    "_CHANNEL_LABELS",
    "_CN_ASSET_RE",
    "_HK_ASSET_RE",
    "_LOW_SIGNAL_REPORT_TITLES",
    "_SEC_KEY_FORMS",
    "_SEC_TICKER_CIKS",
    "_SHANGHAI_TZ",
    "_US_ASSET_RE",
    "ResearchInsightsService",
    "StoreError",
    "_apply_holding_tags",
    "_clean_report_source",
    "_collect_local_docs",
    "_dedup_title_key",
    "_is_blocked_short_name",
    "_latest_disk_reports_payload",
    "_load_active_holdings",
    "_normalize_datahub_reports",
    "_normalize_eastmoney_announcements",
    "_normalize_fed_ecb_rss",
    "_normalize_gangtise_announcements",
    "_normalize_gjresearch_reports",
    "_normalize_golddata_reports",
    "_normalize_guosheng_reports",
    "_normalize_huayuan_papers",
    "_normalize_opinion",
    "_normalize_sec_edgar_fulltext",
    "_normalize_sec_edgar_submissions",
    "_normalize_transcripts",
    "_normalize_zhiqiu_announcements",
    "_normalize_zhiqiu_comments",
    "_normalize_zhiqiu_concept_dailies",
    "_normalize_zhiqiu_investors",
    "_normalize_zhiqiu_meetings",
    "_normalize_zhiqiu_mornings",
    "_normalize_zhiqiu_reports",
    "_normalize_zhiqiu_wechat",
    "_parse_rss_or_iso_date",
    "_shanghai_stamp",
    "_watchlist_assets",
    "_zhiqiu_pdf_preview_url",
    "build_research_docs_response",
    "is_quiet_hours_failure",
    "log",
    "normalize_lookup_asset",
    "safe_url",
    "stamp",
    "string",
]
