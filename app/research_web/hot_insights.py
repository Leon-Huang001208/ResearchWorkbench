"""Hot Insights aggregator: buy-side clusters, quant crowding/trend, 2-way flash linking,
on-demand Zhiqiu/Guosheng theme enrichment, and tracked themes."""

from __future__ import annotations

import asyncio
import copy
import json
import time
from datetime import UTC, datetime
from typing import Any

from core.observability import get_logger

from .aihot_remote import AihotRemoteClient, get_remote_aihot_client
from .discovery.sources import string
from .hot_insights_parts import (
    _BOILERPLATE_THESIS_MARKERS,
    _CITIC_INDUSTRY_RULES,
    _CN_6DIGIT_RE,
    _GENERIC_KEYWORDS,
    _SECTOR_FALLBACK_INDUSTRY,
    _SUPPORT_SCORE,
    _TOKEN_SPLIT_RE,
    Boolean_or_false,
    _build_trend_points,
    _channels_for_theme,
    _classify_trading_stage,
    _clean_catalyst_label,
    _clean_theme_thesis,
    _crowding_direction_label,
    _extract_beneficiaries,
    _extract_cached_discovery_flashes,
    _extract_divergences,
    _extract_milestones,
    _extract_rows_from_datahub_result,
    _extract_source_and_zh_headline,
    _heat_score,
    _is_boilerplate_reason,
    _match_citic_industry,
    _match_flashes_for_cluster,
    _normalize_hypothesis_statement,
    _normalize_symbol,
    _safe_float,
    _theme_keywords,
    build_hot_insights,
    delete_tracked_theme,
    is_quiet_hours_failure,
    list_tracked_themes,
    match_themes_for_news,
    save_tracked_theme,
)

log = get_logger(__name__)
CACHE_SECONDS = 90
QUANT_CACHE_SECONDS = 1800
ENRICH_CACHE_SECONDS = 3600

__all__ = [
    "CACHE_SECONDS",
    "ENRICH_CACHE_SECONDS",
    "QUANT_CACHE_SECONDS",
    "_BOILERPLATE_THESIS_MARKERS",
    "_CITIC_INDUSTRY_RULES",
    "_CN_6DIGIT_RE",
    "_GENERIC_KEYWORDS",
    "_SECTOR_FALLBACK_INDUSTRY",
    "_SUPPORT_SCORE",
    "_TOKEN_SPLIT_RE",
    "AihotRemoteClient",
    "Boolean_or_false",
    "HotInsightsCache",
    "HotThemeEnrichmentCache",
    "_build_trend_points",
    "_channels_for_theme",
    "_classify_trading_stage",
    "_clean_catalyst_label",
    "_clean_theme_thesis",
    "_crowding_direction_label",
    "_extract_beneficiaries",
    "_extract_cached_discovery_flashes",
    "_extract_divergences",
    "_extract_milestones",
    "_extract_rows_from_datahub_result",
    "_extract_source_and_zh_headline",
    "_heat_score",
    "_is_boilerplate_reason",
    "_match_citic_industry",
    "_match_flashes_for_cluster",
    "_normalize_hypothesis_statement",
    "_normalize_symbol",
    "_safe_float",
    "_theme_keywords",
    "build_hot_insights",
    "delete_tracked_theme",
    "get_remote_aihot_client",
    "is_quiet_hours_failure",
    "list_tracked_themes",
    "match_themes_for_news",
    "save_tracked_theme",
]


class HotInsightsCache:
    """Per-app bounded cache for Hot Insights with Guosheng quant temp & AIHOT remote."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._cached: dict[str, Any] | None = None
        self._cached_at: float = 0.0
        self._quant_industries: dict[str, dict[str, Any]] = {}
        self._quant_cached_at: float = 0.0

    def peek_clusters(self) -> list[dict[str, Any]]:
        """Non-blocking read of currently cached clusters for Discovery→Hot linking."""
        if not self._cached:
            return []
        clusters = self._cached.get("clusters")
        return list(clusters) if isinstance(clusters, list) else []

    def find_cluster(self, theme_id: str) -> dict[str, Any] | None:
        for cluster in self.peek_clusters():
            if cluster.get("id") == theme_id:
                return copy.deepcopy(cluster)
        return None

    async def _load_quant_industries(self, research: Any) -> dict[str, dict[str, Any]]:
        now_mono = time.monotonic()
        if self._quant_industries and now_mono - self._quant_cached_at < QUANT_CACHE_SECONDS:
            return self._quant_industries
        datahub = getattr(research, "datahub", None)
        if datahub is None or not hasattr(datahub, "query_system"):
            return self._quant_industries
        try:
            res = await asyncio.wait_for(
                datahub.query_system(
                    "discovery",
                    "get_quant_portfolios_signals",
                    {"view": "industry_citic_latest", "limit": 60},
                    refresh=False,
                ),
                timeout=8.0,
            )
            rows = _extract_rows_from_datahub_result(datahub, "discovery", res)
            mapping: dict[str, dict[str, Any]] = {}
            for row in rows:
                name = string(row.get("display_name"), 40).strip()
                if name:
                    mapping[name] = row
            if mapping:
                self._quant_industries = mapping
                self._quant_cached_at = time.monotonic()
                log.info("hot_insights_quant_industries_loaded", count=len(mapping))
        except Exception as exc:  # noqa: BLE001
            log.debug("hot_insights_quant_industries_skipped", error_type=type(exc).__name__)
        return self._quant_industries

    async def get(
        self, research: Any, hot_service: Any = None, *, refresh: bool = False
    ) -> dict[str, Any]:
        async with self._lock:
            now_mono = time.monotonic()
            if (
                self._cached is not None
                and not refresh
                and now_mono - self._cached_at < CACHE_SECONDS
            ):
                cached_copy = copy.deepcopy(self._cached)
                recent_news = _extract_cached_discovery_flashes(research)
                if recent_news:
                    for cluster in cached_copy.get("clusters") or []:
                        flashes = _match_flashes_for_cluster(
                            str(cluster.get("name") or ""),
                            cluster.get("match_keywords") or [],
                            cluster.get("beneficiaries") or [],
                            recent_news,
                        )
                        cluster["recent_flashes"] = flashes
                        cluster["recent_flash_count"] = len(flashes)
                return cached_copy

            local_status: dict[str, Any] = {"state": "disabled"}
            datahub = getattr(research, "datahub", None)
            if hot_service is not None:
                try:
                    local_status = await hot_service.call("status")
                except Exception as exc:  # noqa: BLE001
                    log.warning("hot_insights_local_status_failed", error_type=type(exc).__name__)

            aihot_summary: dict[str, Any] | None = None
            ai_news_svc = getattr(research, "ai_news", None)
            if ai_news_svc is not None and hasattr(ai_news_svc, "status"):
                try:
                    st = ai_news_svc.status()
                    if isinstance(st, dict) and st.get("configured"):
                        aihot_summary = {
                            "available": True,
                            "mode": "local",
                            "summary": "AIHOT 自主资讯服务已就绪，点击可直达 AI 日报/周报/话题榜。",
                        }
                except Exception as exc:  # noqa: BLE001
                    log.warning("hot_insights_aihot_status_failed", error_type=type(exc).__name__)

            async def _fetch_remote_aihot() -> dict[str, Any] | None:
                if (
                    aihot_summary is not None
                    or datahub is None
                    or not AihotRemoteClient.is_enabled()
                ):
                    return aihot_summary
                try:
                    return await asyncio.wait_for(
                        get_remote_aihot_client().summary(refresh=refresh), timeout=10.0
                    )
                except Exception as exc:  # noqa: BLE001
                    log.debug("hot_insights_remote_aihot_skipped", error_type=type(exc).__name__)
                    return None

            aihot_summary, quant_industries = await asyncio.gather(
                _fetch_remote_aihot(),
                self._load_quant_industries(research),
            )
            recent_news = _extract_cached_discovery_flashes(research)

            def _latest_disk_overview() -> dict[str, Any] | None:
                snapshots = getattr(datahub, "snapshots", None)
                if datahub is None or snapshots is None or not hasattr(snapshots, "ids"):
                    return None
                candidates: list[tuple[str, str]] = []
                try:
                    for did in snapshots.ids("discovery"):
                        try:
                            meta = snapshots.detail("discovery", did)
                        except Exception as meta_exc:  # noqa: BLE001
                            log.debug(
                                "hot_insights_snapshot_detail_skipped",
                                error_type=type(meta_exc).__name__,
                            )
                            continue
                        if (
                            meta.get("provider") != "ext_golddata_intel"
                            or meta.get("status") not in {"snapshot", "complete"}
                            or int(meta.get("row_count") or 0) < 1
                        ):
                            continue
                        params = (meta.get("query") or {}).get("parameters") or {}
                        if params.get("dataset") != "overview":
                            continue
                        candidates.append((str(meta.get("retrieved_at") or ""), str(did)))
                    candidates.sort(reverse=True)
                    for _, ds_id in candidates[:5]:
                        try:
                            page = datahub.rows("discovery", ds_id, 0, 1)
                            items = page.get("items") if isinstance(page, dict) else None
                            if (
                                isinstance(items, list)
                                and items
                                and isinstance(items[0], dict)
                                and isinstance(items[0].get("trading"), list)
                                and items[0]["trading"]
                            ):
                                return items[0]
                        except Exception as row_exc:  # noqa: BLE001
                            log.debug(
                                "hot_insights_snapshot_row_skipped",
                                error_type=type(row_exc).__name__,
                            )
                            continue
                except Exception as disk_exc:  # noqa: BLE001
                    log.warning(
                        "hot_insights_disk_fallback_failed",
                        error_type=type(disk_exc).__name__,
                    )
                return None

            async def _load_overview(force_refresh: bool) -> dict[str, Any]:
                if datahub is not None and hasattr(datahub, "query_system"):
                    res = await datahub.query_system(
                        "discovery",
                        "get_intel_feed",
                        {"feed": "overview", "impact": "medium_high"},
                        refresh=force_refresh,
                    )
                    if res.get("data_success"):
                        meta = res.get("provider_metadata") or {}
                        payload = meta.get("payload")
                        if isinstance(payload, dict):
                            return payload
                        dataset_id = res.get("dataset_id")
                        if isinstance(dataset_id, str) and dataset_id:
                            if hasattr(datahub, "rows"):
                                page = datahub.rows("discovery", dataset_id, 0, 1)
                                items = page.get("items") if isinstance(page, dict) else None
                                if isinstance(items, list) and items and isinstance(items[0], dict):
                                    return items[0]
                            raw_rows = datahub.snapshots.read("discovery", dataset_id, "rows.json")
                            rows = json.loads(raw_rows)
                            if isinstance(rows, list) and rows and isinstance(rows[0], dict):
                                return rows[0]
                return await research.discovery.reader(
                    "/intelligence", {"impact": "medium_high", "view": "compact"}
                )

            try:
                payload = await _load_overview(refresh)
                result = build_hot_insights(
                    payload,
                    aihot_summary=aihot_summary,
                    local_hot_status=local_status,
                    quant_industries=quant_industries,
                    recent_news=recent_news,
                )
                if not result["clusters"] and not refresh:
                    payload = await _load_overview(True)
                    result = build_hot_insights(
                        payload,
                        aihot_summary=aihot_summary,
                        local_hot_status=local_status,
                        quant_industries=quant_industries,
                        recent_news=recent_news,
                    )
                if not result["clusters"]:
                    disk_payload = _latest_disk_overview()
                    if disk_payload is not None:
                        result = build_hot_insights(
                            disk_payload,
                            aihot_summary=aihot_summary,
                            local_hot_status=local_status,
                            quant_industries=quant_industries,
                            recent_news=recent_news,
                        )
                        result["cache_stale"] = True
                if result["clusters"]:
                    self._cached = result
                    self._cached_at = time.monotonic()
                log.info("hot_insights_built", clusters=len(result["clusters"]))
                return copy.deepcopy(result)
            except Exception as exc:  # noqa: BLE001
                log.warning("hot_insights_fetch_failed", error_type=type(exc).__name__)
                if self._cached is not None:
                    fallback = copy.deepcopy(self._cached)
                    fallback["cache_stale"] = True
                    return fallback
                disk_payload = _latest_disk_overview()
                if disk_payload is not None:
                    result = build_hot_insights(
                        disk_payload,
                        aihot_summary=aihot_summary,
                        local_hot_status=local_status,
                        quant_industries=quant_industries,
                        recent_news=recent_news,
                    )
                    result["cache_stale"] = True
                    self._cached = result
                    self._cached_at = time.monotonic()
                    return copy.deepcopy(result)
                if refresh:
                    try:
                        payload = await _load_overview(False)
                        result = build_hot_insights(
                            payload,
                            aihot_summary=aihot_summary,
                            local_hot_status=local_status,
                            quant_industries=quant_industries,
                            recent_news=recent_news,
                        )
                        if result["clusters"]:
                            result["cache_stale"] = True
                            return result
                    except Exception as fallback_exc:  # noqa: BLE001
                        log.warning(
                            "hot_insights_cache_fallback_failed",
                            error_type=type(fallback_exc).__name__,
                        )
                return build_hot_insights(
                    {
                        "trading": [],
                        "reading": [],
                        "daily_reading": {},
                        "challenges": [],
                        "potential": [],
                    },
                    aihot_summary=aihot_summary,
                    local_hot_status=local_status,
                    quant_industries=quant_industries,
                    recent_news=recent_news,
                )


class HotThemeEnrichmentCache:
    """On-demand 60-minute per-theme deep enrichment (Zhiqiu reports/wechat/consensus + Guosheng)."""

    def __init__(self, ttl_seconds: int = ENRICH_CACHE_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._lock = asyncio.Lock()
        self._cache: dict[str, dict[str, Any]] = {}

    async def enrich(
        self,
        research: Any,
        cluster: dict[str, Any],
        *,
        refresh: bool = False,
    ) -> dict[str, Any]:
        theme_id = str(cluster.get("id") or "")
        now_mono = time.monotonic()
        cached = self._cache.get(theme_id)
        if cached is not None and not refresh and now_mono - cached["ts"] < self._ttl:
            return copy.deepcopy(cached["data"])

        async with self._lock:
            now_mono = time.monotonic()
            cached = self._cache.get(theme_id)
            if cached is not None and not refresh and now_mono - cached["ts"] < self._ttl:
                return copy.deepcopy(cached["data"])

            datahub = getattr(research, "datahub", None)
            theme_name = string(cluster.get("name"), 80)
            keywords = cluster.get("match_keywords") or [theme_name]
            query_kw = keywords[0] if keywords else theme_name
            cn_symbols = [
                b["symbol"]
                for b in (cluster.get("beneficiaries") or [])
                if isinstance(b, dict)
                and str(b.get("symbol") or "").endswith((".SH", ".SZ", ".BJ"))
            ][:3]

            reports: list[dict[str, Any]] = []
            transcripts: list[dict[str, Any]] = []
            wechat_articles: list[dict[str, Any]] = []
            consensus_rows: list[dict[str, Any]] = []
            zhiqiu_state = "unavailable"
            zhiqiu_message = "未配置知丘数据源，或当前暂无新增卖方资料。"
            quiet_hours_hit = False

            async def _safe_query(
                tool: str, args: dict[str, Any]
            ) -> tuple[list[dict[str, Any]], str | None]:
                if datahub is None or not hasattr(datahub, "query_system"):
                    return [], "no_datahub"
                try:
                    res = await asyncio.wait_for(
                        datahub.query_system("discovery", tool, args, refresh=refresh),
                        timeout=12.0,
                    )
                    if is_quiet_hours_failure(None, res):
                        return [], "quiet_hours"
                    rows = _extract_rows_from_datahub_result(datahub, "discovery", res)
                    return rows, None
                except Exception as exc:  # noqa: BLE001
                    if is_quiet_hours_failure(exc):
                        return [], "quiet_hours"
                    log.debug(
                        "hot_theme_enrich_tool_skipped",
                        tool=tool,
                        error_type=type(exc).__name__,
                    )
                    return [], type(exc).__name__

            if datahub is not None and hasattr(datahub, "query_system"):
                tasks: list[Any] = [
                    _safe_query(
                        "search_research_reports",
                        {"source": "zhiqiu", "query": query_kw, "limit": 6},
                    ),
                    _safe_query(
                        "search_wechat_articles",
                        {"query": query_kw, "limit": 6},
                    ),
                    _safe_query(
                        "get_earnings_transcript",
                        {"source": "zhiqiu", "query": query_kw, "limit": 5},
                    ),
                ]
                for sym in cn_symbols:
                    tasks.append(
                        _safe_query(
                            "get_stock_consensus",
                            {"asset": sym, "view": "expect", "limit": 3},
                        )
                    )
                results = await asyncio.gather(*tasks)
                rep_rows, rep_err = results[0]
                wx_rows, wx_err = results[1]
                tr_rows, tr_err = results[2]
                cons_results = results[3:]

                errs = [rep_err, wx_err, tr_err, *(e for _, e in cons_results)]
                if any(e == "quiet_hours" for e in errs):
                    quiet_hours_hit = True
                    zhiqiu_state = "quiet_hours"
                    zhiqiu_message = "知丘处于夜间静默保护窗口（22:30–07:30），07:30 自动恢复；当前优先展示缓存快照。"
                elif any(r for r, _ in results):
                    zhiqiu_state = "ready"
                    zhiqiu_message = "已实时同步知丘卖方研报、纪要、公众号与一致预期。"

                for r in rep_rows[:6]:
                    reports.append(
                        {
                            "id": string(r.get("id") or r.get("report_id") or r.get("doc_id"), 80),
                            "title": string(r.get("title") or r.get("report_title"), 220),
                            "broker": string(
                                r.get("broker") or r.get("org_name") or r.get("institution"), 60
                            ),
                            "author": string(r.get("author") or r.get("analysts"), 80),
                            "published_at": string(
                                r.get("publish_time") or r.get("date") or r.get("published_at"), 40
                            ),
                            "summary": string(r.get("summary") or r.get("abstract"), 260),
                            "kind": "卖方研报",
                        }
                    )
                for r in tr_rows[:5]:
                    transcripts.append(
                        {
                            "id": string(r.get("id") or r.get("meeting_id") or r.get("doc_id"), 80),
                            "title": string(r.get("title") or r.get("meeting_title"), 220),
                            "broker": string(
                                r.get("broker") or r.get("company") or r.get("org_name"), 60
                            ),
                            "published_at": string(
                                r.get("publish_time") or r.get("date") or r.get("meeting_date"), 40
                            ),
                            "summary": string(r.get("summary") or r.get("content"), 260),
                            "kind": "调研/业绩纪要",
                        }
                    )
                for r in wx_rows[:6]:
                    wechat_articles.append(
                        {
                            "id": string(r.get("id") or r.get("article_id"), 80),
                            "title": string(r.get("title"), 220),
                            "account": string(
                                r.get("account_name") or r.get("author") or r.get("source"), 60
                            ),
                            "published_at": string(
                                r.get("publish_time") or r.get("published_at") or r.get("date"), 40
                            ),
                            "summary": string(r.get("summary") or r.get("digest"), 260),
                            "url": r.get("url") if isinstance(r.get("url"), str) else None,
                        }
                    )
                for sym, (c_rows, _) in zip(cn_symbols, cons_results, strict=False):
                    for r in c_rows[:2]:
                        consensus_rows.append(
                            {
                                "symbol": sym,
                                "name": string(r.get("stock_name") or r.get("name"), 60) or sym,
                                "broker": string(r.get("broker") or r.get("org_name"), 60),
                                "rating": string(r.get("rating") or r.get("rating_name"), 40),
                                "target_price": _safe_float(r.get("target_price")),
                                "eps_fy1": _safe_float(
                                    r.get("eps_fy1") or r.get("forecast_eps") or r.get("eps")
                                ),
                                "published_at": string(r.get("publish_time") or r.get("date"), 40),
                                "title": string(r.get("title") or r.get("summary"), 160),
                            }
                        )

            if quiet_hours_hit and cached is not None:
                stale_data = copy.deepcopy(cached["data"])
                stale_data["stale"] = True
                stale_data["zhiqiu_status"] = {
                    "state": "quiet_hours",
                    "message": zhiqiu_message,
                }
                return stale_data

            payload = {
                "theme_id": theme_id,
                "theme_name": theme_name,
                "query_keyword": query_kw,
                "retrieved_at": datetime.now(UTC).isoformat(),
                "stale": False,
                "zhiqiu_status": {"state": zhiqiu_state, "message": zhiqiu_message},
                "quant_stage": cluster.get("trading_stage"),
                "sell_side_reports": [*reports, *transcripts],
                "reports": reports,
                "transcripts": transcripts,
                "wechat_articles": wechat_articles,
                "consensus": consensus_rows,
            }
            if zhiqiu_state == "ready" or cached is None:
                self._cache[theme_id] = {"ts": time.monotonic(), "data": payload}
            return copy.deepcopy(payload)
