"""Unified Financial & Event Calendar aggregator for Page 4 (#/intel/timeline)."""

from __future__ import annotations

import asyncio
import copy
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from core.observability import get_logger

from .calendar_insights_parts import (
    _CN_ASSET_RE,
    _CURRENCY_REGION,
    _MACRO_SERIES_MAP,
    _MACRO_TITLE_ZH,
    _MARKET_REGION,
    _NEWS_QUERY_STOPWORDS,
    _OFFICIAL_LABELS,
    _OFFICIAL_URLS,
    _SPEECH_PATTERNS,
    _WEEKDAY_ZH,
    BEIJING_OFFSET,
    _canonical_symbol,
    _enrich_unified_fields,
    _extract_related_news_tokens,
    _extract_time_label,
    _is_code_in_sets,
    _latest_disk_calendar_rows,
    _load_active_holding_sets,
    _load_logic_event_window_items,
    _localize_macro_title,
    _match_macro_series,
    _normalize_forexfactory_rows,
    _normalize_importance,
    _normalize_official_rows,
    _normalize_timeline_records,
    _normalize_watchlist_announcements,
    _resolve_delivery_channel_store,
    _sqlite_table_exists,
    _store_root_from_research,
    _watchlist_cn_targets,
    beijing_today,
    build_calendar_feed_response,
    build_calendar_push_brief,
    get_calendar_related_news,
    get_macro_historical_trend,
    list_delivery_channels_safe,
    month_grid_bounds,
    parse_week_anchor,
    week_bounds,
)
from .calendar_sources import (
    CalendarUserStore,
    _cache_dir_from_research,
    _extract_watchlist_sets,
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
CACHE_SECONDS = 120

__all__ = [
    "BEIJING_OFFSET",
    "CACHE_SECONDS",
    "_CN_ASSET_RE",
    "_CURRENCY_REGION",
    "_MACRO_SERIES_MAP",
    "_MACRO_TITLE_ZH",
    "_MARKET_REGION",
    "_NEWS_QUERY_STOPWORDS",
    "_OFFICIAL_LABELS",
    "_OFFICIAL_URLS",
    "_SPEECH_PATTERNS",
    "_WEEKDAY_ZH",
    "CalendarInsightsService",
    "CalendarUserStore",
    "_canonical_symbol",
    "_enrich_unified_fields",
    "_extract_related_news_tokens",
    "_extract_time_label",
    "_is_code_in_sets",
    "_latest_disk_calendar_rows",
    "_load_active_holding_sets",
    "_load_logic_event_window_items",
    "_localize_macro_title",
    "_match_macro_series",
    "_normalize_forexfactory_rows",
    "_normalize_importance",
    "_normalize_official_rows",
    "_normalize_timeline_records",
    "_normalize_watchlist_announcements",
    "_resolve_delivery_channel_store",
    "_sqlite_table_exists",
    "_store_root_from_research",
    "_watchlist_cn_targets",
    "beijing_today",
    "build_calendar_feed_response",
    "build_calendar_push_brief",
    "central_bank_and_china_macro_items",
    "compute_surprise_direction",
    "curated_major_event_items",
    "fetch_baidu_calendar",
    "fetch_cls_calendar",
    "fetch_eastmoney_calendar",
    "fetch_public_holidays_cn_us_hk",
    "fetch_treasury_auctions",
    "get_calendar_related_news",
    "get_macro_historical_trend",
    "list_delivery_channels_safe",
    "market_mechanics_event_items",
    "month_grid_bounds",
    "parse_week_anchor",
    "week_bounds",
]


class CalendarInsightsService:
    """Bounded multi-source calendar aggregator with memory cache, disk fallback & user store."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._raw_cache: dict[str, tuple[float, list[dict[str, Any]], list[dict[str, Any]]]] = {}
        self.user_store = CalendarUserStore()

    async def get_feed(
        self,
        research: Any,
        *,
        anchor_date: str | None = None,
        view: str = "week",
        refresh: bool = False,
    ) -> dict[str, Any]:
        today = beijing_today()
        anchor = parse_week_anchor(anchor_date, fallback=today)
        view_mode = "month" if str(view).lower() == "month" else "week"
        monday, sunday = week_bounds(anchor)
        grid_start, grid_end, _, _ = month_grid_bounds(anchor)
        fetch_start = grid_start if view_mode == "month" else monday
        fetch_end = grid_end if view_mode == "month" else sunday
        cache_key = f"{view_mode}:{fetch_start.isoformat()}:{fetch_end.isoformat()}"
        bm_ids, custom_items = self.user_store.read_state(research)
        delivery_channels = list_delivery_channels_safe(research)
        full_hold, bare_hold, _hold_names = _load_active_holding_sets()
        full_wl, bare_wl = _extract_watchlist_sets(getattr(research, "store", None))

        def _tag_holdings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
            for it in rows:
                code = str(it.get("stock_code") or it.get("logic_entity_symbol") or "")
                if code and _is_code_in_sets(code, full_hold, bare_hold):
                    it["is_holding"] = True
                    it["importance"] = "high"
                else:
                    it.setdefault("is_holding", False)
            return rows

        async with self._lock:
            cached_entry = self._raw_cache.get(cache_key)
            if (
                cached_entry is not None
                and not refresh
                and time.monotonic() - cached_entry[0] < CACHE_SECONDS
            ):
                cached_items, cached_sources = cached_entry[1], cached_entry[2]
                logic_items, _ = _load_logic_event_window_items(
                    research,
                    full_hold=full_hold,
                    bare_hold=bare_hold,
                    full_wl=full_wl,
                    bare_wl=bare_wl,
                )
                combined = _tag_holdings(
                    [*copy.deepcopy(cached_items), *logic_items, *copy.deepcopy(custom_items)]
                )
                return build_calendar_feed_response(
                    all_items=combined,
                    anchor=anchor,
                    today=today,
                    view=view_mode,
                    bookmarked_ids=bm_ids,
                    sources_status=copy.deepcopy(cached_sources),
                    delivery_channels=delivery_channels,
                )

        datahub = getattr(research, "datahub", None)
        store = getattr(research, "store", None)
        event_tl = getattr(research, "event_timeline", None)
        cache_dir = _cache_dir_from_research(research)

        async def _fetch_forexfactory() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            if datahub is None or not hasattr(datahub, "query_system"):
                return [], {
                    "id": "forexfactory",
                    "label": "全球宏观日历",
                    "status": "unavailable",
                    "count": 0,
                }
            ff_start = (today - timedelta(days=7)).isoformat()
            ff_end = (today + timedelta(days=14)).isoformat()
            items: list[dict[str, Any]] = []
            try:
                res = await datahub.query_system(
                    "calendar",
                    "get_economic_calendar",
                    {"scope": "forexfactory", "start_date": ff_start, "end_date": ff_end},
                    refresh=refresh,
                )
                rows: list[dict[str, Any]] = []
                ds_id = res.get("dataset_id")
                if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                    page = datahub.rows("calendar", ds_id, 0, 200)
                    rows = list(page.get("items") or []) if isinstance(page, dict) else []
                elif isinstance(res.get("sample"), list):
                    rows = list(res["sample"])
                items = _normalize_forexfactory_rows(rows)
            except Exception as exc:  # noqa: BLE001
                log.warning("calendar_insights_forexfactory_failed", error_type=type(exc).__name__)

            if not items:
                try:
                    te_res = await datahub.query_system(
                        "calendar",
                        "get_economic_calendar",
                        {"scope": "trading_economics"},
                        refresh=refresh,
                    )
                    te_rows: list[dict[str, Any]] = []
                    te_ds = te_res.get("dataset_id")
                    if isinstance(te_ds, str) and te_ds and hasattr(datahub, "rows"):
                        page = datahub.rows("calendar", te_ds, 0, 120)
                        te_rows = list(page.get("items") or []) if isinstance(page, dict) else []
                    elif isinstance(te_res.get("sample"), list):
                        te_rows = list(te_res["sample"])
                    items = _normalize_forexfactory_rows(te_rows)
                except Exception as exc:  # noqa: BLE001
                    log.debug("calendar_insights_te_fallback_failed", error_type=type(exc).__name__)

            return items, {
                "id": "forexfactory",
                "label": "全球宏观日历",
                "status": "ready" if items else "unavailable",
                "count": len(items),
            }

        async def _fetch_official() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            if datahub is None or not hasattr(datahub, "query_system"):
                return [], {
                    "id": "official_schedule",
                    "label": "央行与官方日程",
                    "status": "unavailable",
                    "count": 0,
                }
            collected: list[dict[str, Any]] = []
            used_cache = False

            async def _one_source(src_id: str) -> tuple[list[dict[str, Any]], bool]:
                try:
                    res = await datahub.query_system(
                        "calendar",
                        "get_economic_calendar",
                        {"scope": "official_schedule", "source_id": src_id},
                        refresh=refresh,
                    )
                    rows: list[dict[str, Any]] = []
                    ds_id = res.get("dataset_id")
                    if (
                        res.get("data_success")
                        and isinstance(ds_id, str)
                        and ds_id
                        and hasattr(datahub, "rows")
                    ):
                        page = datahub.rows("calendar", ds_id, 0, 120)
                        rows = list(page.get("items") or []) if isinstance(page, dict) else []
                    elif res.get("data_success") and isinstance(res.get("sample"), list):
                        rows = list(res["sample"])
                    if rows:
                        return _normalize_official_rows(src_id, rows), False
                except Exception as exc:  # noqa: BLE001
                    log.warning(
                        "calendar_insights_official_failed",
                        source=src_id,
                        error_type=type(exc).__name__,
                    )
                disk_rows = _latest_disk_calendar_rows(datahub, dataset_key=src_id)
                if disk_rows:
                    return _normalize_official_rows(src_id, disk_rows), True
                return [], False

            settled = await asyncio.gather(
                *(_one_source(sid) for sid in ("fed_fomc", "bls_cpi", "bls_jobs")),
                return_exceptions=True,
            )
            for out in settled:
                if isinstance(out, tuple):
                    collected.extend(out[0])
                    used_cache = used_cache or out[1]
            status = (
                "ready"
                if collected and not used_cache
                else ("cached" if collected else "unavailable")
            )
            return collected, {
                "id": "official_schedule",
                "label": "央行与官方日程",
                "status": status,
                "count": len(collected),
            }

        async def _fetch_watchlist_events() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            if datahub is None or not hasattr(datahub, "query_system"):
                return [], {
                    "id": "watchlist_disclosures",
                    "label": "自选公司大事",
                    "status": "unavailable",
                    "count": 0,
                }
            targets = _watchlist_cn_targets(store)
            if not targets:
                return [], {
                    "id": "watchlist_disclosures",
                    "label": "自选公司大事",
                    "status": "empty",
                    "count": 0,
                }

            async def _one_stock(code: str, name: str) -> list[dict[str, Any]]:
                res = await datahub.query_system(
                    "discovery",
                    "search_announcements",
                    {"asset": code, "view": "disclosure_list", "page": 1},
                    refresh=refresh,
                )
                if not res.get("data_success"):
                    return []
                ds_id = res.get("dataset_id")
                rows: list[dict[str, Any]] = []
                if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                    page = datahub.rows("discovery", ds_id, 0, 15)
                    rows = list(page.get("items") or []) if isinstance(page, dict) else []
                elif isinstance(res.get("sample"), list):
                    rows = list(res["sample"])
                return _normalize_watchlist_announcements(rows, asset=code, stock_name=name)

            settled = await asyncio.gather(
                *(_one_stock(c, n) for c, n in targets), return_exceptions=True
            )
            collected: list[dict[str, Any]] = []
            for out in settled:
                if isinstance(out, list):
                    collected.extend(out)
                elif isinstance(out, Exception):
                    log.warning("calendar_insights_watchlist_failed", error_type=type(out).__name__)
            return collected, {
                "id": "watchlist_disclosures",
                "label": "自选公司大事",
                "status": "ready" if collected else "empty",
                "count": len(collected),
            }

        holiday_years = {today.year, anchor.year, (today + timedelta(days=90)).year}
        results = await asyncio.gather(
            fetch_baidu_calendar(
                cache_dir,
                start_iso=fetch_start.isoformat(),
                end_iso=fetch_end.isoformat(),
                full_wl=full_wl,
                bare_wl=bare_wl,
                refresh=refresh,
            ),
            fetch_eastmoney_calendar(
                cache_dir,
                start_iso=fetch_start.isoformat(),
                end_iso=fetch_end.isoformat(),
                full_wl=full_wl,
                bare_wl=bare_wl,
                refresh=refresh,
            ),
            fetch_cls_calendar(cache_dir, anchor=anchor, refresh=refresh),
            fetch_public_holidays_cn_us_hk(cache_dir, years=holiday_years, refresh=refresh),
            fetch_treasury_auctions(cache_dir, refresh=refresh),
            _fetch_forexfactory(),
            _fetch_official(),
            _fetch_watchlist_events(),
            return_exceptions=True,
        )

        fetched_items: list[dict[str, Any]] = []
        sources_status: list[dict[str, Any]] = []
        for res in results:
            if isinstance(res, tuple) and len(res) == 2:
                fetched_items.extend(res[0])
                sources_status.append(res[1])
            elif isinstance(res, Exception):
                log.warning("calendar_insights_source_exception", error_type=type(res).__name__)

        cn_hol: set[str] = set()
        hk_hol: set[str] = set()
        us_hol: set[str] = set()
        for it in fetched_items:
            if it.get("category") != "holidays":
                continue
            d_iso = str(it.get("date") or "")[:10]
            if len(d_iso) != 10:
                continue
            reg = str(it.get("region") or "").upper()
            if reg == "CN":
                cn_hol.add(d_iso)
            elif reg == "HK":
                hk_hol.add(d_iso)
            elif reg == "US":
                us_hol.add(d_iso)

        rule_end = max(fetch_end, today + timedelta(days=60))
        mechanics_items = market_mechanics_event_items(
            fetch_start.isoformat(),
            rule_end.isoformat(),
            cn_holidays=cn_hol,
            hk_holidays=hk_hol,
            us_holidays=us_hol,
        )
        cb_macro_items = central_bank_and_china_macro_items(
            fetch_start.isoformat(),
            rule_end.isoformat(),
            cn_holidays=cn_hol,
        )
        sources_status.append(
            {
                "id": "market_mechanics",
                "label": "交易机制与央行固定日程",
                "status": "ready" if (mechanics_items or cb_macro_items) else "empty",
                "count": len(mechanics_items) + len(cb_macro_items),
            }
        )

        tl_items: list[dict[str, Any]] = []
        if event_tl is not None and hasattr(event_tl, "timeline"):
            try:
                tl_res = event_tl.timeline(
                    start=(today - timedelta(days=30)).isoformat(), limit=120
                )
                tl_items = _normalize_timeline_records(list(tl_res.get("items") or []))
            except Exception as exc:  # noqa: BLE001
                log.warning("calendar_insights_timeline_failed", error_type=type(exc).__name__)

        sources_status.append(
            {
                "id": "event_timeline",
                "label": "本地事件库",
                "status": "ready" if tl_items else "empty",
                "count": len(tl_items),
            }
        )

        logic_items, logic_status = _load_logic_event_window_items(
            research,
            full_hold=full_hold,
            bare_hold=bare_hold,
            full_wl=full_wl,
            bare_wl=bare_wl,
        )
        sources_status.append(logic_status)

        curated = curated_major_event_items()
        base_items = [*fetched_items, *mechanics_items, *cb_macro_items, *tl_items, *curated]
        async with self._lock:
            self._raw_cache[cache_key] = (time.monotonic(), base_items, sources_status)
            if len(self._raw_cache) > 12:
                oldest_key = min(self._raw_cache, key=lambda k: self._raw_cache[k][0])
                self._raw_cache.pop(oldest_key, None)

        all_items = _tag_holdings(
            [*copy.deepcopy(base_items), *logic_items, *copy.deepcopy(custom_items)]
        )
        log.info(
            "calendar_insights_loaded",
            total=len(all_items),
            anchor=anchor.isoformat(),
            view=view_mode,
        )
        return build_calendar_feed_response(
            all_items=all_items,
            anchor=anchor,
            today=today,
            view=view_mode,
            bookmarked_ids=bm_ids,
            sources_status=copy.deepcopy(sources_status),
            delivery_channels=delivery_channels,
        )

    async def push_schedule(
        self,
        research: Any,
        *,
        channel_id: str | None = None,
        dry_run: bool = True,
        days: int = 7,
    ) -> dict[str, Any]:
        """Preview (dry_run=True) or push next N days calendar brief via configured delivery channel."""
        today = beijing_today()
        span = max(1, min(int(days or 7), 14))
        feed = await self.get_feed(
            research,
            anchor_date=today.isoformat(),
            view="month",
            refresh=False,
        )
        items = list(feed.get("items") or [])
        extra_seen = {str(it.get("id") or "") for it in items}
        for extra in [
            *(feed.get("upcoming_highlights") or []),
            *(feed.get("upcoming_holidays") or []),
        ]:
            eid = str(extra.get("id") or "")
            if eid and eid not in extra_seen:
                extra_seen.add(eid)
                items.append(extra)

        title, markdown, item_count = build_calendar_push_brief(items, today=today, days=span)
        channels = list_delivery_channels_safe(research)
        enabled_channels = [c for c in channels if c.get("enabled")]
        selected_channel_id = channel_id or (
            str(enabled_channels[0]["id"]) if enabled_channels else None
        )

        if dry_run:
            return {
                "pushed": False,
                "dry_run": True,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": selected_channel_id,
                "channels": channels,
            }

        channel_store = _resolve_delivery_channel_store(research)
        if channel_store is None:
            return {
                "pushed": False,
                "dry_run": False,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": selected_channel_id,
                "channels": channels,
                "reason": "channel_not_configured",
                "message": "当前运行实例未启用交付渠道存储，请前往「设置 → 通知渠道」配置。",
            }

        target_channel: dict[str, Any] | None = None
        if selected_channel_id:
            try:
                row = channel_store.get(selected_channel_id)
                if isinstance(row, dict) and row.get("enabled"):
                    target_channel = row
            except Exception:  # noqa: BLE001
                target_channel = None

        if target_channel is None:
            return {
                "pushed": False,
                "dry_run": False,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": selected_channel_id,
                "channels": channels,
                "reason": "channel_not_configured",
                "message": "未找到已启用的通知渠道，请先在「设置 → 通知渠道」完成配置并启用。",
            }

        from .automation.models import AutomationError
        from .automation.transport import DeliveryTransport

        transport = getattr(
            getattr(getattr(research, "automations", None), "dispatcher", None),
            "transport",
            None,
        )
        active_transport = transport if transport is not None else DeliveryTransport(channel_store)
        event = {
            "event_id": f"cal-push-{uuid.uuid4().hex}",
            "kind": "calendar_schedule_brief",
            "status": title,
            "summary": markdown,
            "channel_name": str(target_channel.get("name") or target_channel["id"]),
            "sent_at": datetime.now(UTC).isoformat().replace("+00:00", "Z"),
        }
        try:
            await active_transport(target_channel, event)
        except AutomationError as exc:
            log.warning(
                "calendar_schedule_push_failed",
                code=exc.code,
                channel_kind=target_channel.get("kind"),
            )
            reason = (
                "channel_not_configured"
                if exc.code
                in {
                    "delivery_channel_unconfigured",
                    "delivery_channel_not_found",
                    "delivery_credential_store_unavailable",
                }
                else "delivery_failed"
            )
            return {
                "pushed": False,
                "dry_run": False,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": str(target_channel["id"]),
                "channels": channels,
                "reason": reason,
                "message": exc.message,
            }
        except Exception as exc:  # noqa: BLE001
            log.warning("calendar_schedule_push_unexpected_error", error_type=type(exc).__name__)
            return {
                "pushed": False,
                "dry_run": False,
                "days": span,
                "item_count": item_count,
                "title": title,
                "markdown": markdown,
                "channel_id": str(target_channel["id"]),
                "channels": channels,
                "reason": "delivery_failed",
                "message": "通知渠道发送失败，请检查网络与渠道配置后重试。",
            }

        return {
            "pushed": True,
            "dry_run": False,
            "days": span,
            "item_count": item_count,
            "title": title,
            "markdown": markdown,
            "channel_id": str(target_channel["id"]),
            "channel_name": str(target_channel.get("name") or target_channel["id"]),
            "channels": channels,
            "message": f"已推送至「{target_channel.get('name') or target_channel['id']}」",
        }
