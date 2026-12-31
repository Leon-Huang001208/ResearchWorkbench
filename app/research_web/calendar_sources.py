"""External & local multi-source calendar fetchers and user bookmark/custom store.

Covers:
1. Baidu Gushitong financecalendar (global Chinese macro indicators + US/HK/A earnings)
2. Eastmoney datacenter-web (A-share IPO, earnings forecasts, dividends, unlocks, suspensions)
3. CLS investment calendar (conferences, expos, sports/industry events, index adjustments, exchange holidays)
4. CN / US / HK public statutory holidays (Nager.Date + HKSAR 1823)
5. Curated upcoming cross-quarter major conferences/events (CES, Davos, Two Sessions, etc.)
6. Persistent user bookmarks & custom tracked calendar events
"""

from __future__ import annotations

from core.observability import get_logger

from .calendar_parts import (
    _ALLOWED_HOSTS,
    _BOJ_DECISION_DATES,
    _CURATED_MAJOR_EVENTS,
    _ECB_DECISION_DATES,
    _HOLIDAY_ZH_MAP,
    _HTTP_TIMEOUT,
    _NUM_RE,
    _REGION_PREFIX_MAP,
    _USER_AGENT,
    CalendarUserStore,
    _cache_dir_from_research,
    _cached_fetch,
    _classify_cls_event,
    _clean_val,
    _em_query,
    _extract_watchlist_sets,
    _fetch_json_sync,
    _format_treasury_term_zh,
    _format_usd_offering,
    _holiday_badge_for,
    _infer_region_from_text,
    _is_watchlist_match,
    _iter_year_months,
    _last_day_of_month,
    _next_business_day,
    _normalize_baidu_earnings,
    _normalize_baidu_economic,
    _normalize_treasury_auctions,
    _nth_weekday,
    _parse_float,
    _prev_business_day,
    _read_disk_cache,
    _read_disk_cache_stale,
    _write_disk_cache,
    central_bank_and_china_macro_items,
    compute_surprise_direction,
    curated_major_event_items,
    fetch_baidu_calendar,
    fetch_cls_calendar,
    fetch_eastmoney_calendar,
    fetch_public_holidays_cn_us_hk,
    fetch_treasury_auctions,
    market_mechanics_event_items,
)

log = get_logger(__name__)

__all__ = [
    "_ALLOWED_HOSTS",
    "_BOJ_DECISION_DATES",
    "_CURATED_MAJOR_EVENTS",
    "_ECB_DECISION_DATES",
    "_HOLIDAY_ZH_MAP",
    "_HTTP_TIMEOUT",
    "_NUM_RE",
    "_REGION_PREFIX_MAP",
    "_USER_AGENT",
    "CalendarUserStore",
    "_cache_dir_from_research",
    "_cached_fetch",
    "_classify_cls_event",
    "_clean_val",
    "_em_query",
    "_extract_watchlist_sets",
    "_fetch_json_sync",
    "_format_treasury_term_zh",
    "_format_usd_offering",
    "_holiday_badge_for",
    "_infer_region_from_text",
    "_is_watchlist_match",
    "_iter_year_months",
    "_last_day_of_month",
    "_next_business_day",
    "_normalize_baidu_earnings",
    "_normalize_baidu_economic",
    "_normalize_treasury_auctions",
    "_nth_weekday",
    "_parse_float",
    "_prev_business_day",
    "_read_disk_cache",
    "_read_disk_cache_stale",
    "_write_disk_cache",
    "central_bank_and_china_macro_items",
    "compute_surprise_direction",
    "curated_major_event_items",
    "fetch_baidu_calendar",
    "fetch_cls_calendar",
    "fetch_eastmoney_calendar",
    "fetch_public_holidays_cn_us_hk",
    "fetch_treasury_auctions",
    "log",
    "market_mechanics_event_items",
]
