"""Institutional Opinions feed (Zhiqiu WeChat articles & morning briefings) for Discovery.

Designed as a separate tab alongside real-time telegraph news so long-form
research commentary is not drowned out by minute-by-minute flashes, and
gracefully serves cached/snapshot items during Zhiqiu quiet hours (22:30-07:30).
"""

from __future__ import annotations

import asyncio
import copy
import time
from datetime import UTC, datetime
from typing import Any

from core.observability import get_logger

from ..hot_insights import is_quiet_hours_failure, match_themes_for_news
from .news import classify_sector
from .sources import stamp, string

log = get_logger(__name__)
OPINIONS_CACHE_SECONDS = 900


def _extract_rows(datahub: Any, scope: str, res: dict[str, Any]) -> list[dict[str, Any]]:
    if not isinstance(res, dict) or not res.get("data_success"):
        return []
    rows = res.get("rows")
    if isinstance(rows, list):
        return [r for r in rows if isinstance(r, dict)]
    dataset_id = res.get("dataset_id")
    if isinstance(dataset_id, str) and dataset_id and hasattr(datahub, "rows"):
        try:
            page = datahub.rows(scope, dataset_id, 0, 40)
            items = page.get("items") if isinstance(page, dict) else None
            if isinstance(items, list):
                return [r for r in items if isinstance(r, dict)]
        except Exception as exc:  # noqa: BLE001
            log.debug("discovery_opinions_rows_skipped", error_type=type(exc).__name__)
    sample = res.get("sample")
    if isinstance(sample, list):
        return [r for r in sample if isinstance(r, dict)]
    return []


def _normalize_opinion(row: dict[str, Any], kind: str) -> dict[str, Any] | None:
    title = string(row.get("title") or row.get("headline") or row.get("name"), 240).strip()
    if not title:
        return None
    summary = string(
        row.get("summary") or row.get("digest") or row.get("content") or row.get("abstract"), 500
    ).strip()
    author = string(
        row.get("account_name")
        or row.get("author")
        or row.get("broker")
        or row.get("org_name")
        or row.get("source"),
        80,
    ).strip()
    pub = stamp(
        row.get("publish_time")
        or row.get("published_at")
        or row.get("date")
        or row.get("create_time")
    )
    sector = classify_sector(title, summary)
    raw_url = row.get("url") or row.get("source_url") or row.get("link")
    url = (
        raw_url.strip()[:600]
        if isinstance(raw_url, str) and raw_url.strip().startswith(("http://", "https://"))
        else None
    )
    oid = (
        string(row.get("id") or row.get("article_id") or row.get("doc_id"), 100)
        or f"{kind}-{hash(title) & 0xFFFFFFFF:08x}"
    )
    return {
        "id": oid,
        "kind": kind,
        "kind_label": "投研公众号" if kind == "wechat" else "机构早报/观点",
        "title": title,
        "summary": summary,
        "author": author or ("投研公众号" if kind == "wechat" else "知丘机构情报"),
        "published_at": pub,
        "sector": sector,
        "url": url,
        "asset_codes": [
            string(c, 24)
            for c in (row.get("asset_codes") or row.get("stock_codes") or [])[:6]
            if isinstance(c, str) and c.strip()
        ],
        "matched_themes": [],
    }


class DiscoveryOpinionsCache:
    """15-minute in-memory cache + disk snapshot fallback for Zhiqiu institutional opinions."""

    def __init__(self, ttl_seconds: int = OPINIONS_CACHE_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._lock = asyncio.Lock()
        self._cached: dict[str, Any] | None = None
        self._cached_at: float = 0.0

    def _disk_snapshot_items(self, datahub: Any) -> list[dict[str, Any]]:
        snapshots = getattr(datahub, "snapshots", None)
        if datahub is None or snapshots is None or not hasattr(snapshots, "ids"):
            return []
        collected: list[dict[str, Any]] = []
        try:
            candidates: list[tuple[str, str, str]] = []
            for did in snapshots.ids("discovery"):
                try:
                    meta = snapshots.detail("discovery", did)
                except Exception as exc:  # noqa: BLE001
                    log.debug(
                        "discovery_opinions_snapshot_meta_skipped",
                        error_type=type(exc).__name__,
                    )
                    continue
                prov = str(meta.get("provider") or "")
                if prov not in {"zhiqiu_wechat", "zhiqiu_reports"}:
                    continue
                if (
                    meta.get("status") not in {"snapshot", "complete"}
                    or int(meta.get("row_count") or 0) < 1
                ):
                    continue
                kind = "wechat" if prov == "zhiqiu_wechat" else "briefing"
                candidates.append((str(meta.get("retrieved_at") or ""), str(did), kind))
            candidates.sort(reverse=True)
            seen_kinds: set[str] = set()
            for _, did, kind in candidates:
                if kind in seen_kinds:
                    continue
                try:
                    page = datahub.rows("discovery", did, 0, 25)
                    rows = page.get("items") if isinstance(page, dict) else []
                    if isinstance(rows, list) and rows:
                        for row in rows:
                            if isinstance(row, dict):
                                norm = _normalize_opinion(row, kind)
                                if norm:
                                    collected.append(norm)
                        seen_kinds.add(kind)
                except Exception as exc:  # noqa: BLE001
                    log.debug(
                        "discovery_opinions_snapshot_rows_skipped",
                        error_type=type(exc).__name__,
                    )
                    continue
                if len(seen_kinds) >= 2:
                    break
        except Exception as exc:  # noqa: BLE001
            log.debug("discovery_opinions_disk_fallback_skipped", error_type=type(exc).__name__)
        return collected

    async def get(
        self,
        research: Any,
        *,
        clusters: list[dict[str, Any]] | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        async with self._lock:
            now_mono = time.monotonic()
            if self._cached is not None and not refresh and now_mono - self._cached_at < self._ttl:
                out = copy.deepcopy(self._cached)
                if clusters:
                    for item in out["items"]:
                        item["matched_themes"] = match_themes_for_news(item, clusters)
                return out

            datahub = getattr(research, "datahub", None)
            items: list[dict[str, Any]] = []
            quiet_hours = False
            status = "ready"
            status_message = "已同步知丘投研公众号与机构观点。"

            async def _fetch(
                tool: str, args: dict[str, Any]
            ) -> tuple[list[dict[str, Any]], str | None]:
                if datahub is None or not hasattr(datahub, "query_system"):
                    return [], "no_datahub"
                try:
                    res = await asyncio.wait_for(
                        datahub.query_system("discovery", tool, args, refresh=refresh),
                        timeout=14.0,
                    )
                    if is_quiet_hours_failure(None, res):
                        return [], "quiet_hours"
                    return _extract_rows(datahub, "discovery", res), None
                except Exception as exc:  # noqa: BLE001
                    if is_quiet_hours_failure(exc):
                        return [], "quiet_hours"
                    log.debug(
                        "discovery_opinions_fetch_skipped",
                        tool=tool,
                        error_type=type(exc).__name__,
                    )
                    return [], type(exc).__name__

            wx_rows, wx_err = await _fetch("search_wechat_articles", {"view": "focus", "limit": 24})
            br_rows, br_err = await _fetch(
                "get_intel_feed",
                {"feed": "zhiqiu_morning", "limit": 15},
            )

            for r in wx_rows:
                norm = _normalize_opinion(r, "wechat")
                if norm:
                    items.append(norm)
            for r in br_rows:
                norm = _normalize_opinion(r, "briefing")
                if norm:
                    items.append(norm)

            if wx_err == "quiet_hours" or br_err == "quiet_hours":
                quiet_hours = True
                status = "quiet_hours"
                status_message = "知丘处于夜间静默窗口（22:30–07:30 Asia/Shanghai），当前展示日间缓存快照，07:30 自动恢复。"

            stale = False
            if not items:
                if self._cached is not None and self._cached.get("items"):
                    items = copy.deepcopy(self._cached["items"])
                    stale = True
                else:
                    disk_items = self._disk_snapshot_items(datahub)
                    if disk_items:
                        items = disk_items
                        stale = True
                    elif not quiet_hours:
                        status = "unavailable"
                        status_message = (
                            "当前未配置知丘账号池或暂无可用机构观点，请在数据源设置中核对知丘凭据。"
                        )

            # Deduplicate & sort newest first
            dedup: list[dict[str, Any]] = []
            seen_titles: set[str] = set()
            for it in items:
                key = it["title"].lower()
                if key in seen_titles:
                    continue
                seen_titles.add(key)
                if clusters:
                    it["matched_themes"] = match_themes_for_news(it, clusters)
                dedup.append(it)
            dedup.sort(key=lambda x: x.get("published_at") or "", reverse=True)

            result = {
                "retrieved_at": datetime.now(UTC).isoformat(),
                "status": status,
                "quiet_hours": quiet_hours,
                "stale": stale,
                "status_message": status_message,
                "count": len(dedup),
                "items": dedup[:40],
            }
            if dedup and not stale:
                self._cached = copy.deepcopy(result)
                self._cached_at = time.monotonic()
            log.info("discovery_opinions_loaded", count=len(dedup), status=status, stale=stale)
            return result
