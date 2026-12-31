"""Document listing and multi-channel aggregation mixin for ResearchInsightsService."""

from __future__ import annotations

import asyncio
import copy
import time
from datetime import UTC, datetime, timedelta
from typing import Any

from ..discovery.sources import string
from .listing_specialized import (
    _fetch_overseas_dedicated,
    _fetch_quant_dedicated,
    _query_datahub_rows,
)


async def _fetch_zhiqiu_bundle(
    datahub: Any,
    *,
    clean_query: str,
    norm_asset: str,
    clean_tab: str,
    is_full_search: bool,
    negative_only: bool,
    holding_lookup: dict[str, str],
    wl_lookup: dict[str, str],
    refresh: bool,
) -> tuple[
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
    list[dict[str, Any]],
]:
    import app.research_web.research_insights as _m

    if datahub is None or not hasattr(datahub, "query_system"):
        return [], [], [], [], []
    zq_reports: list[dict[str, Any]] = []
    zq_transcripts: list[dict[str, Any]] = []
    zq_briefs: list[dict[str, Any]] = []
    zq_anns: list[dict[str, Any]] = []
    zq_wechat: list[dict[str, Any]] = []

    tasks: list[tuple[str, Any]] = []
    # 1. ZhiQiu sell-side reports: use search_research_reports when query/asset present,
    #    otherwise route through query_external_dataset to satisfy task_contracts.
    rep_limit = 24 if is_full_search else 20
    if clean_query or norm_asset:
        rep_args: dict[str, Any] = {"source": "zhiqiu", "limit": rep_limit}
        if clean_query:
            rep_args["query"] = clean_query
        if norm_asset:
            rep_args["asset"] = norm_asset
        if negative_only:
            rep_args["negative_only"] = True
        tasks.append(
            (
                "rep",
                _query_datahub_rows(
                    datahub,
                    "search_research_reports",
                    rep_args,
                    refresh=refresh,
                    timeout=14.0,
                    limit=24,
                ),
            )
        )
    else:
        rep_ext_args: dict[str, Any] = {"limit": rep_limit}
        if negative_only:
            rep_ext_args["negative_only"] = True
        tasks.append(
            (
                "rep",
                _query_datahub_rows(
                    datahub,
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_reports",
                        "dataset": "report",
                        "arguments_json": rep_ext_args,
                    },
                    refresh=refresh,
                    timeout=14.0,
                    limit=24,
                ),
            )
        )

    # 2. ZhiQiu meetings (always in default or transcript/portfolio/search)
    if not negative_only and clean_tab in {"all", "watchlist", "portfolio", "transcript"}:
        if clean_query or norm_asset:
            mtg_args: dict[str, Any] = {"source": "zhiqiu", "view": "meeting", "limit": 14}
            if clean_query:
                mtg_args["query"] = clean_query
            if norm_asset:
                mtg_args["asset"] = norm_asset
            tasks.append(
                (
                    "mtg",
                    _query_datahub_rows(
                        datahub,
                        "get_earnings_transcript",
                        mtg_args,
                        refresh=refresh,
                        timeout=14.0,
                        limit=14,
                    ),
                )
            )
        else:
            tasks.append(
                (
                    "mtg",
                    _query_datahub_rows(
                        datahub,
                        "query_external_dataset",
                        {
                            "source": "zhiqiu_transcript",
                            "dataset": "meeting",
                            "arguments_json": {"limit": 14},
                        },
                        refresh=refresh,
                        timeout=14.0,
                        limit=14,
                    ),
                )
            )

    # 3. ZhiQiu investor surveys (lazy on transcript tab OR during full-library search)
    if not negative_only and (clean_tab == "transcript" or is_full_search):
        inv_params: dict[str, Any] = {"limit": 16}
        if clean_query:
            inv_params["query"] = clean_query
        if norm_asset:
            inv_params["asset"] = norm_asset
        tasks.append(
            (
                "inv",
                _query_datahub_rows(
                    datahub,
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_transcript",
                        "dataset": "investor",
                        "arguments_json": inv_params,
                    },
                    refresh=refresh,
                    timeout=14.0,
                    limit=16,
                ),
            )
        )

    # 4. ZhiQiu briefs (晨会/点评/概念日报 — available under brief, report sub-filters, and all)
    if not negative_only and clean_tab in {"all", "report", "brief"}:
        tasks.append(
            (
                "morning",
                _query_datahub_rows(
                    datahub,
                    "get_intel_feed",
                    {"feed": "zhiqiu_morning", "limit": 14},
                    refresh=refresh,
                    timeout=12.0,
                    limit=14,
                ),
            )
        )
        if clean_tab == "brief":
            tasks.append(
                (
                    "concept",
                    _query_datahub_rows(
                        datahub,
                        "get_intel_feed",
                        {"feed": "zhiqiu_concept_daily", "limit": 8},
                        refresh=refresh,
                        timeout=12.0,
                        limit=8,
                    ),
                )
            )
        comment_args: dict[str, Any] = {"limit": 16}
        if clean_query or norm_asset:
            comment_args["query"] = clean_query or norm_asset
        tasks.append(
            (
                "comment",
                _query_datahub_rows(
                    datahub,
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_reports",
                        "dataset": "comment",
                        "arguments_json": comment_args,
                    },
                    refresh=refresh,
                    timeout=12.0,
                    limit=16,
                ),
            )
        )
    elif not negative_only and clean_query:
        tasks.append(
            (
                "comment",
                _query_datahub_rows(
                    datahub,
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_reports",
                        "dataset": "comment",
                        "arguments_json": {"query": clean_query, "limit": 12},
                    },
                    refresh=refresh,
                    timeout=12.0,
                    limit=12,
                ),
            )
        )

    # 5. ZhiQiu announcements during full-library keyword/asset search
    if not negative_only and (clean_query or norm_asset):
        ann_args: dict[str, Any] = {"view": "zhiqiu", "limit": 14}
        if clean_query:
            ann_args["query"] = clean_query
        if norm_asset:
            ann_args["asset"] = norm_asset
        tasks.append(
            (
                "zq_ann",
                _query_datahub_rows(
                    datahub,
                    "search_announcements",
                    ann_args,
                    refresh=refresh,
                    timeout=12.0,
                    limit=14,
                ),
            )
        )

    # 6. ZhiQiu WeChat articles (投研公众号 — in all/portfolio/watchlist/wechat)
    if clean_tab in {"all", "watchlist", "portfolio", "wechat"}:
        wx_query = clean_query or (
            holding_lookup.get(norm_asset)
            or wl_lookup.get(norm_asset)
            or (norm_asset.split(".")[0] if norm_asset else "")
        )
        if wx_query:
            wx_args: dict[str, Any] = {
                "view": "news",
                "query": wx_query,
                "limit": 24,
            }
            if negative_only:
                wx_args["negative_only"] = True
            tasks.append(
                (
                    "wx",
                    _query_datahub_rows(
                        datahub,
                        "search_wechat_articles",
                        wx_args,
                        refresh=refresh,
                        timeout=14.0,
                        limit=24,
                    ),
                )
            )
        else:
            wx_ext_args: dict[str, Any] = {"limit": 24}
            if negative_only:
                wx_ext_args["negative_only"] = True
            tasks.append(
                (
                    "wx",
                    _query_datahub_rows(
                        datahub,
                        "query_external_dataset",
                        {
                            "source": "zhiqiu_wechat",
                            "dataset": "news",
                            "arguments_json": wx_ext_args,
                        },
                        refresh=refresh,
                        timeout=14.0,
                        limit=24,
                    ),
                )
            )
            if clean_tab == "wechat" and not negative_only:
                tasks.append(
                    (
                        "wx_focus",
                        _query_datahub_rows(
                            datahub,
                            "search_wechat_articles",
                            {"view": "focus", "limit": 10},
                            refresh=refresh,
                            timeout=12.0,
                            limit=10,
                        ),
                    )
                )

    settled = await asyncio.gather(*(coro for _, coro in tasks), return_exceptions=True)
    for (tag, _), out in zip(tasks, settled, strict=False):
        if not isinstance(out, list):
            continue
        if tag == "rep":
            zq_reports.extend(_m._normalize_zhiqiu_reports(out))
        elif tag == "mtg":
            zq_transcripts.extend(_m._normalize_zhiqiu_meetings(out))
        elif tag == "inv":
            zq_transcripts.extend(_m._normalize_zhiqiu_investors(out))
        elif tag == "morning":
            zq_briefs.extend(_m._normalize_zhiqiu_mornings(out))
        elif tag == "concept":
            zq_briefs.extend(_m._normalize_zhiqiu_concept_dailies(out))
        elif tag == "comment":
            zq_briefs.extend(_m._normalize_zhiqiu_comments(out))
        elif tag == "zq_ann":
            zq_anns.extend(_m._normalize_zhiqiu_announcements(out))
        elif tag in {"wx", "wx_focus"}:
            zq_wechat.extend(_m._normalize_zhiqiu_wechat(out))
    return zq_reports, zq_transcripts, zq_briefs, zq_anns, zq_wechat


async def _fetch_reports_bundle(
    research: Any,
    datahub: Any,
    *,
    clean_query: str,
    norm_asset: str,
    clean_source: str,
    is_full_search: bool,
    negative_only: bool,
    wl_lookup: dict[str, str],
    start_29d: str,
    end_iso: str,
    refresh: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import app.research_web.research_insights as _m

    docs: list[dict[str, Any]] = []
    from_cache = False
    # Default feed includes GoldData archive; during keyword search skip unfiltered GoldData noise unless matching
    if not negative_only:
        try:
            payload = await research.discovery.reader("/report-records", {"limit": 30, "offset": 0})
            gd_docs = _m._normalize_golddata_reports(payload)
        except Exception as exc:  # noqa: BLE001
            _m.log.warning("research_insights_reports_failed", error_type=type(exc).__name__)
            disk_payload = _m._latest_disk_reports_payload(datahub)
            gd_docs = _m._normalize_golddata_reports(disk_payload) if disk_payload else []
            from_cache = bool(gd_docs)
        if clean_query:
            q_low = clean_query.casefold()
            gd_docs = [
                d
                for d in gd_docs
                if q_low
                in f"{d.get('title', '')} {d.get('summary', '')} {d.get('source', '')}".casefold()
            ]
        elif norm_asset:
            a_low = norm_asset.casefold()
            a_code = norm_asset.split(".")[0].casefold()
            a_name = wl_lookup.get(norm_asset, "").casefold()
            gd_docs = [
                d
                for d in gd_docs
                if a_low in f"{d.get('title', '')} {d.get('summary', '')}".casefold()
                or a_code in f"{d.get('title', '')} {d.get('summary', '')}".casefold()
                or (a_name and a_name in f"{d.get('title', '')} {d.get('summary', '')}".casefold())
            ]
        docs.extend(gd_docs)

    extra_tasks: list[tuple[str, Any]] = []
    # Gangtise domestic reports when A-share asset is targeted
    if (
        not negative_only
        and datahub is not None
        and norm_asset
        and _m._CN_ASSET_RE.fullmatch(norm_asset)
    ):
        extra_tasks.append(
            (
                "gangtise",
                _query_datahub_rows(
                    datahub,
                    "search_research_reports",
                    {
                        "source": "gangtise",
                        "asset": norm_asset,
                        "start_date": start_29d,
                        "end_date": end_iso,
                        "limit": 15,
                    },
                    refresh=refresh,
                    timeout=14.0,
                    limit=15,
                ),
            )
        )

    # GJ-Research domestic reports during keyword or asset search (or when gjresearch channel selected)
    if (
        not negative_only
        and datahub is not None
        and (is_full_search or clean_source == "gjresearch")
    ):
        gj_args: dict[str, Any] = {
            "source": "gjresearch",
            "report_source": "domestic",
            "limit": 14,
        }
        if clean_query:
            gj_args["query"] = clean_query
        if norm_asset:
            gj_args["asset"] = norm_asset
        extra_tasks.append(
            (
                "gj_domestic",
                _query_datahub_rows(
                    datahub,
                    "search_research_reports",
                    gj_args,
                    refresh=refresh,
                    timeout=14.0,
                    limit=14,
                ),
            )
        )

    if extra_tasks:
        settled = await asyncio.gather(*(coro for _, coro in extra_tasks), return_exceptions=True)
        for (tag, _), out in zip(extra_tasks, settled, strict=False):
            if not isinstance(out, list):
                continue
            if tag == "gangtise":
                docs.extend(_m._normalize_datahub_reports(out, asset_fallback=norm_asset))
            elif tag == "gj_domestic":
                docs.extend(_m._normalize_gjresearch_reports(out, report_source="domestic"))

    status = "ready" if docs else ("cached" if from_cache else "unavailable")
    return docs, {
        "id": "reports",
        "label": "卖方研报",
        "status": status,
        "count": len(docs),
    }


async def _fetch_announcements_bundle(
    datahub: Any,
    *,
    cn_targets: list[tuple[str, str, bool]],
    norm_asset: str,
    negative_only: bool,
    start_29d: str,
    end_iso: str,
    refresh: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import app.research_web.research_insights as _m

    if datahub is None or not hasattr(datahub, "query_system") or negative_only:
        return [], {
            "id": "announcements",
            "label": "公司公告",
            "status": "idle" if negative_only else "unavailable",
            "count": 0,
        }
    all_anns: list[dict[str, Any]] = []
    any_ok = False

    async def _one_em(code: str, name: str, is_wl: bool) -> list[dict[str, Any]]:
        rows = await _query_datahub_rows(
            datahub,
            "search_announcements",
            {"asset": code, "view": "disclosure_list", "page": 1},
            refresh=refresh,
            timeout=10.0,
            limit=20,
        )
        return _m._normalize_eastmoney_announcements(
            rows, asset=code, stock_name_fallback=name, is_watchlist=is_wl
        )

    ann_tasks: list[Any] = [_one_em(c, n, w) for c, n, w in cn_targets]
    if norm_asset and _m._CN_ASSET_RE.fullmatch(norm_asset):

        async def _one_gt() -> list[dict[str, Any]]:
            rows = await _query_datahub_rows(
                datahub,
                "search_announcements",
                {
                    "view": "gangtise",
                    "asset": norm_asset,
                    "start_date": start_29d,
                    "end_date": end_iso,
                    "limit": 15,
                },
                refresh=refresh,
                timeout=12.0,
                limit=15,
            )
            return _m._normalize_gangtise_announcements(rows, asset_fallback=norm_asset)

        ann_tasks.append(_one_gt())

    settled = await asyncio.gather(*ann_tasks, return_exceptions=True)
    for out in settled:
        if isinstance(out, list):
            any_ok = True
            all_anns.extend(out)
        elif isinstance(out, Exception):
            _m.log.warning("research_insights_ann_failed", error_type=type(out).__name__)
    return all_anns, {
        "id": "announcements",
        "label": "公司公告",
        "status": "ready" if all_anns else "empty" if any_ok else "unavailable",
        "count": len(all_anns),
    }


async def _fetch_transcripts_bundle(
    datahub: Any,
    *,
    us_target: str,
    negative_only: bool,
    refresh: bool,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    import app.research_web.research_insights as _m

    if not us_target or datahub is None or not hasattr(datahub, "query_system") or negative_only:
        return [], {
            "id": "transcripts",
            "label": "调研与纪要",
            "status": "idle",
            "count": 0,
        }
    try:
        rows = await _query_datahub_rows(
            datahub,
            "get_earnings_transcript",
            {"asset": us_target, "source": "public", "limit": 6},
            refresh=refresh,
            timeout=12.0,
            limit=6,
        )
        docs = _m._normalize_transcripts(rows, asset=us_target)
        return docs, {
            "id": "transcripts",
            "label": "调研与纪要",
            "status": "ready" if docs else "empty",
            "count": len(docs),
        }
    except Exception as exc:  # noqa: BLE001
        _m.log.warning("research_insights_transcript_failed", error_type=type(exc).__name__)
        return [], {
            "id": "transcripts",
            "label": "调研与纪要",
            "status": "unavailable",
            "count": 0,
        }


class InsightsListingMixin:
    """Mixin implementing ResearchInsightsService.list_docs."""

    _lock: asyncio.Lock
    _cache: dict[str, tuple[float, dict[str, Any]]]

    async def list_docs(
        self,
        research: Any,
        *,
        asset: str | None = None,
        query: str | None = None,
        tab: str | None = None,
        source: str | None = None,
        sort_by: str = "date",
        negative_only: bool = False,
        refresh: bool = False,
    ) -> dict[str, Any]:
        import app.research_web.research_insights as _m

        clean_query = string(query, 160).strip()
        norm_asset = _m.normalize_lookup_asset(asset)
        if not norm_asset and clean_query:
            maybe_asset = _m.normalize_lookup_asset(clean_query)
            if maybe_asset:
                norm_asset = maybe_asset
                clean_query = ""
        clean_tab = string(tab, 32).strip().lower() or "all"
        clean_source = string(source, 32).strip().lower() or "all"
        clean_sort = "citations" if sort_by == "citations" else "date"
        is_full_search = bool(clean_query or norm_asset or negative_only)
        cache_key = (
            f"a={norm_asset}|q={clean_query}|t={clean_tab}|s={clean_source}"
            f"|sort={clean_sort}|neg={int(negative_only)}"
        )
        async with self._lock:
            cached = self._cache.get(cache_key)
            if cached and not refresh and time.monotonic() - cached[0] < _m.CACHE_SECONDS:
                return copy.deepcopy(cached[1])

        active_holdings = _m._load_active_holdings()
        holding_lookup = {h["symbol"]: h["name"] for h in active_holdings}
        watchlist_pairs = _m._watchlist_assets(getattr(research, "store", None))
        wl_lookup = dict(watchlist_pairs)
        datahub = getattr(research, "datahub", None)

        cn_targets: list[tuple[str, str, bool]] = []
        if norm_asset and _m._CN_ASSET_RE.fullmatch(norm_asset):
            cn_targets.append(
                (
                    norm_asset,
                    holding_lookup.get(norm_asset) or wl_lookup.get(norm_asset, ""),
                    norm_asset in wl_lookup,
                )
            )
        elif not clean_query:
            seen_cn: set[str] = set()
            for h in active_holdings:
                code = h["symbol"]
                if _m._CN_ASSET_RE.fullmatch(code) and code not in seen_cn:
                    seen_cn.add(code)
                    cn_targets.append((code, h["name"], code in wl_lookup))
                if len(cn_targets) >= 3:
                    break
            if len(cn_targets) < 3:
                for code, name in watchlist_pairs:
                    if _m._CN_ASSET_RE.fullmatch(code) and code not in seen_cn:
                        seen_cn.add(code)
                        cn_targets.append((code, name, True))
                    if len(cn_targets) >= 3:
                        break
            if not cn_targets:
                cn_targets.append(("600519.SH", "贵州茅台", False))

        us_target = norm_asset if norm_asset and _m._US_ASSET_RE.fullmatch(norm_asset) else ""
        end_d = datetime.now(UTC).date()
        start_29d = (end_d - timedelta(days=29)).isoformat()
        end_iso = end_d.isoformat()

        if clean_tab == "quant":
            result = await _fetch_quant_dedicated(
                datahub,
                clean_query=clean_query,
                clean_source=clean_source,
                clean_sort=clean_sort,
                active_holdings=active_holdings,
                refresh=refresh,
            )
            async with self._lock:
                self._cache[cache_key] = (time.monotonic(), result)
                if len(self._cache) > 28:
                    self._cache.pop(next(iter(self._cache)))
            _m.log.info(
                "research_insights_quant_listed",
                total=result["counts"]["quant"],
                query=clean_query[:40] if clean_query else "",
                sort_by=clean_sort,
            )
            return copy.deepcopy(result)

        if clean_tab == "overseas":
            result = await _fetch_overseas_dedicated(
                datahub,
                clean_query=clean_query,
                clean_source=clean_source,
                us_target=us_target,
                active_holdings=active_holdings,
                refresh=refresh,
            )
            async with self._lock:
                self._cache[cache_key] = (time.monotonic(), result)
                if len(self._cache) > 28:
                    self._cache.pop(next(iter(self._cache)))
            _m.log.info(
                "research_insights_overseas_listed",
                total=result["counts"]["overseas"],
                asset=us_target or "default",
                query=clean_query[:40] if clean_query else "",
            )
            return copy.deepcopy(result)

        (
            (reports, rep_st),
            (anns, ann_st),
            (trns, trn_st),
            (zq_reports, zq_transcripts, zq_briefs, zq_anns, zq_wechat),
        ) = await asyncio.gather(
            _fetch_reports_bundle(
                research,
                datahub,
                clean_query=clean_query,
                norm_asset=norm_asset,
                clean_source=clean_source,
                is_full_search=is_full_search,
                negative_only=negative_only,
                wl_lookup=wl_lookup,
                start_29d=start_29d,
                end_iso=end_iso,
                refresh=refresh,
            ),
            _fetch_announcements_bundle(
                datahub,
                cn_targets=cn_targets,
                norm_asset=norm_asset,
                negative_only=negative_only,
                start_29d=start_29d,
                end_iso=end_iso,
                refresh=refresh,
            ),
            _fetch_transcripts_bundle(
                datahub,
                us_target=us_target,
                negative_only=negative_only,
                refresh=refresh,
            ),
            _fetch_zhiqiu_bundle(
                datahub,
                clean_query=clean_query,
                norm_asset=norm_asset,
                clean_tab=clean_tab,
                is_full_search=is_full_search,
                negative_only=negative_only,
                holding_lookup=holding_lookup,
                wl_lookup=wl_lookup,
                refresh=refresh,
            ),
        )
        if zq_reports:
            reports = [*zq_reports, *reports]
            rep_st = {**rep_st, "status": "ready", "count": len(reports)}
        if zq_transcripts:
            trns = [*zq_transcripts, *trns]
            trn_st = {**trn_st, "status": "ready", "count": len(trns)}
        if zq_anns:
            anns = [*anns, *zq_anns]
            ann_st = {**ann_st, "status": "ready", "count": len(anns)}

        local_docs = _m._collect_local_docs(research)
        if clean_query:
            q_low = clean_query.casefold()
            local_docs = [
                d
                for d in local_docs
                if q_low in f"{d.get('title', '')} {d.get('summary', '')}".casefold()
            ]

        kb_svc = getattr(research, "knowledge", None)
        kb_status = kb_svc.status() if kb_svc is not None and hasattr(kb_svc, "status") else {}
        knowledge_info = {
            "configured": bool(kb_status.get("configured")),
            "enabled": bool(kb_status.get("enabled")),
        }
        sources_status = [
            rep_st,
            ann_st,
            trn_st,
            {
                "id": "wechat",
                "label": "投研公众号",
                "status": "ready" if zq_wechat else "idle",
                "count": len(zq_wechat),
            },
            {
                "id": "briefs",
                "label": "晨会与点评",
                "status": "ready" if zq_briefs else "idle",
                "count": len(zq_briefs),
            },
            {
                "id": "local",
                "label": "本地知识库",
                "status": "ready" if local_docs else "empty",
                "count": len(local_docs),
            },
        ]

        result = _m.build_research_docs_response(
            reports=reports,
            announcements=anns,
            transcripts=trns,
            briefs=zq_briefs,
            wechat=zq_wechat,
            local_docs=local_docs,
            watchlist_pairs=watchlist_pairs,
            holdings=active_holdings,
            active_tab=clean_tab,
            sources_status=sources_status,
            knowledge_status=knowledge_info,
            query_text=clean_query,
            active_source=clean_source,
        )
        async with self._lock:
            self._cache[cache_key] = (time.monotonic(), result)
            if len(self._cache) > 24:
                self._cache.pop(next(iter(self._cache)))
        _m.log.info(
            "research_insights_listed",
            total=result["counts"]["all"],
            asset=norm_asset or "default",
            query=clean_query[:40] if clean_query else "",
            tab=clean_tab,
            source=clean_source,
        )
        return copy.deepcopy(result)
