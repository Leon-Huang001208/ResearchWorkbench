"""Institutional Opinions feed (Zhiqiu WeChat articles, roadshows/meetings & sell-side reports).

Designed as a separate tab alongside real-time telegraph news so long-form
research commentary is not drowned out by minute-by-minute flashes, and
gracefully serves cached/snapshot items during Zhiqiu quiet hours (22:30-07:30).
"""

from __future__ import annotations

import asyncio
import copy
import html
import math
import re
import time
from datetime import date, datetime
from typing import Any
from zoneinfo import ZoneInfo

from core.observability import get_logger

from ..hot_insights import is_quiet_hours_failure, match_themes_for_news
from ..store import StoreError
from .news import classify_sector
from .sources import safe_url, string

log = get_logger(__name__)
OPINIONS_CACHE_SECONDS = 900
DETAIL_CACHE_SECONDS = 1800
MAX_DETAIL_CACHE_ENTRIES = 120
SHANGHAI_TZ = ZoneInfo("Asia/Shanghai")

KIND_LABELS: dict[str, str] = {
    "wechat": "投研公众号",
    "meeting": "路演与纪要",
    "report": "卖方晨会/研报",
    "briefing": "机构早报/观点",
}
_DEFAULT_AUTHORS: dict[str, str] = {
    "wechat": "投研公众号",
    "meeting": "知丘路演纪要",
    "report": "卖方研报",
    "briefing": "知丘机构情报",
}
DETAIL_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
DETAIL_KIND_MAP: dict[str, str] = {
    "wechat": "news_detail",
    "meeting": "meeting_detail",
    "report": "report_detail",
}

_HTML_TAG_RE = re.compile(r"<[^>]+>")
_WS_RE = re.compile(r"\s+")
_STOCK_CODE_RE = re.compile(
    r"^(?:\d{6}(?:\.(?:SH|SZ|BJ))?|\d{1,5}\.HK|\d{4,5}|[A-Z][A-Z0-9.-]{0,11}(?:\.US)?)$"
)
_CN_6DIGIT_RE = re.compile(r"^\d{6}$")
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_SENTIMENT_VALUES = {"1", "-1"}


def _strip_html(value: Any, limit: int = 6000) -> str:
    if value is None:
        return ""
    plain = html.unescape(_HTML_TAG_RE.sub("", str(value)))
    cleaned = _WS_RE.sub(" ", plain).strip()
    return cleaned[:limit]


def _shanghai_stamp(value: Any) -> str | None:
    """Normalize timestamps (epoch s/ms, ISO-8601, naive YYYY-MM-DD HH:MM) to Asia/Shanghai."""
    if isinstance(value, bool) or value in (None, "", "unknown"):
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return None
        seconds = float(value) / 1000.0 if abs(float(value)) > 1e11 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=SHANGHAI_TZ).isoformat()
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str):
        return None
    text = value.strip()
    if not text or text == "unknown":
        return None
    if re.fullmatch(r"-?\d+", text):
        return _shanghai_stamp(int(text))
    if _DATE_ONLY_RE.fullmatch(text):
        try:
            date.fromisoformat(text)
            return text
        except ValueError:
            return None
    try:
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            parsed = parsed.replace(tzinfo=SHANGHAI_TZ)
        return parsed.astimezone(SHANGHAI_TZ).isoformat()
    except (ValueError, OverflowError, OSError):
        pass
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            parsed = datetime.strptime(text, fmt).replace(tzinfo=SHANGHAI_TZ)
            return parsed.isoformat()
        except ValueError:
            continue
    return None


def _first_text(row: dict[str, Any], keys: tuple[str, ...], limit: int = 80) -> str:
    for key in keys:
        val = row.get(key)
        if isinstance(val, str):
            cleaned = _strip_html(val, limit)
            if cleaned:
                return cleaned
        elif isinstance(val, list) and val:
            joined = ", ".join(_strip_html(item, 40) for item in val if item)
            if joined:
                return joined[:limit]
    return ""


def _optional_positive_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, (int, float)):
        num = int(value)
        return num if num > 0 else None
    if isinstance(value, str) and value.strip().isdigit():
        num = int(value.strip())
        return num if num > 0 else None
    return None


def _clean_stock_code(value: Any) -> str | None:
    if not isinstance(value, str):
        return None
    text = value.strip().upper()
    if not text or text in {"[]", "{}"} or text.startswith(("[", "{")):
        return None
    if _STOCK_CODE_RE.fullmatch(text):
        return text
    return None


def _canonical_asset_code(raw: str | None) -> str | None:
    cleaned = _clean_stock_code(raw)
    if not cleaned:
        return None
    if "." in cleaned:
        if cleaned.endswith(".HK"):
            head = cleaned[:-3]
            if head.isdigit():
                return f"{head.zfill(5)}.HK"
        return cleaned
    if _CN_6DIGIT_RE.fullmatch(cleaned):
        if cleaned.startswith(("60", "68")):
            return f"{cleaned}.SH"
        if cleaned.startswith(("00", "30")):
            return f"{cleaned}.SZ"
        if cleaned.startswith(("43", "83", "87", "92")):
            return f"{cleaned}.BJ"
        return cleaned
    if re.fullmatch(r"\d{4,5}", cleaned):
        return f"{cleaned.zfill(5)}.HK"
    return None


def _extract_tags_from_row(row: dict[str, Any], *, stock_name: str | None = None) -> list[str]:
    tags: list[str] = []
    seen: set[str] = set()

    def _push(raw_val: Any) -> None:
        if not isinstance(raw_val, str):
            return
        cleaned = _strip_html(raw_val, 24)
        if not cleaned or len(cleaned) > 24 or cleaned == stock_name:
            return
        if cleaned not in seen:
            seen.add(cleaned)
            tags.append(cleaned)

    raw_tags = row.get("tags")
    if isinstance(raw_tags, list):
        for item in raw_tags:
            if len(tags) >= 4:
                break
            _push(item)
    if len(tags) < 4:
        for src_key in ("entity_list_new", "entity"):
            src = row.get(src_key)
            if isinstance(src, list):
                for ent in src:
                    if len(tags) >= 4:
                        break
                    if isinstance(ent, dict):
                        if str(ent.get("stkCode") or ent.get("stkcode") or "").strip():
                            continue
                        _push(
                            ent.get("keyword")
                            or ent.get("keyWord")
                            or ent.get("name")
                            or ent.get("tag")
                        )
                    elif isinstance(ent, str):
                        _push(ent)
            elif isinstance(src, str):
                for part in re.split(r"[,，、;/]+", src):
                    if len(tags) >= 4:
                        break
                    _push(part)
    return tags[:4]


def _extract_entity_stock(row: dict[str, Any]) -> tuple[str | None, str | None]:
    raw_list = row.get("entity_list_new")
    if not isinstance(raw_list, list):
        return (None, None)
    for ent in raw_list:
        if not isinstance(ent, dict):
            continue
        code = _clean_stock_code(
            ent.get("stkCode") or ent.get("stkcode") or ent.get("stockCode") or ""
        )
        if code:
            name = _strip_html(
                ent.get("keyword") or ent.get("keyWord") or ent.get("name") or "", 60
            )
            return (code, name or None)
    return (None, None)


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
    title = _strip_html(row.get("title") or row.get("headline") or row.get("name") or "", 240)
    if not title:
        return None
    summary = _strip_html(
        row.get("summary")
        or row.get("digest")
        or row.get("content")
        or row.get("abstract")
        or row.get("hit")
        or row.get("text")
        or "",
        500,
    )
    author = _first_text(
        row,
        (
            "org",
            "broker",
            "account_name",
            "openName",
            "brokerName",
            "wxName",
            "authors",
            "author",
            "org_name",
            "source",
        ),
        80,
    ) or _DEFAULT_AUTHORS.get(kind, "知丘机构情报")
    broker = _first_text(row, ("broker", "brokerName"), 80) or None
    source_tag = _first_text(row, ("source_tag", "doc_category", "remark", "sub_type"), 60) or None
    industry = _first_text(row, ("industry", "cj_industry"), 60) or None

    stock_code = (
        _clean_stock_code(row.get("stock_code"))
        or _clean_stock_code(row.get("STKCODE"))
        or _clean_stock_code(row.get("stkCode"))
        or _clean_stock_code(row.get("first_stockcode"))
    )
    stock_name = _first_text(row, ("stock_name", "STKNAME", "first_stockname"), 60) or None
    if not stock_code:
        ent_code, ent_name = _extract_entity_stock(row)
        if ent_code:
            stock_code = ent_code
            if not stock_name and ent_name:
                stock_name = ent_name

    pages = _optional_positive_int(row.get("pages") or row.get("pageNum"))
    attach_obj_id = string(row.get("attach_obj_id") or row.get("attid"), 80).strip() or None
    has_pdf = bool(row.get("has_pdf") or attach_obj_id)

    raw_sent = row.get("sentiment") if row.get("sentiment") not in (None, "") else row.get("feel")
    sent_str = str(raw_sent).strip() if raw_sent not in (None, "") else ""
    sentiment = sent_str if sent_str in _SENTIMENT_VALUES else None

    tags = _extract_tags_from_row(row, stock_name=stock_name)
    pub = _shanghai_stamp(
        row.get("published_at")
        or row.get("publish_time")
        or row.get("createat")
        or row.get("dtime")
        or row.get("date")
        or row.get("create_time")
    )
    sector = classify_sector(title, f"{summary} {industry or ''}")
    url = safe_url(row.get("url") or row.get("source_url") or row.get("link"))

    raw_asset_codes = row.get("asset_codes")
    if raw_asset_codes is None:
        raw_asset_codes = row.get("stock_codes")
    if isinstance(raw_asset_codes, str):
        raw_code_list: list[Any] = [
            part.strip() for part in re.split(r"[,，、;\s]+", raw_asset_codes) if part.strip()
        ]
    elif isinstance(raw_asset_codes, (list, tuple)):
        raw_code_list = list(raw_asset_codes)
    else:
        raw_code_list = []

    asset_codes: list[str] = []
    seen_codes: set[str] = set()
    for raw_code in [*raw_code_list, stock_code]:
        if isinstance(raw_code, str) and raw_code.strip():
            canon = _canonical_asset_code(raw_code) or string(raw_code, 24).strip().upper()
            if canon and canon not in seen_codes:
                seen_codes.add(canon)
                asset_codes.append(canon[:24])
                if len(asset_codes) >= 6:
                    break

    raw_id = string(row.get("doc_id") or row.get("id") or row.get("article_id"), 100).strip()
    oid = raw_id or f"{kind}-{hash(title) & 0xFFFFFFFF:08x}"
    detail_kind = DETAIL_KIND_MAP.get(kind) if (raw_id and DETAIL_ID_RE.fullmatch(raw_id)) else None
    detail_id = raw_id if detail_kind else None
    has_detail = bool(detail_kind and detail_id)

    return {
        "id": oid,
        "kind": kind,
        "kind_label": KIND_LABELS.get(kind, "机构早报/观点"),
        "title": title,
        "summary": summary,
        "author": author,
        "broker": broker,
        "source_tag": source_tag,
        "industry": industry,
        "stock_code": stock_code,
        "stock_name": stock_name,
        "pages": pages,
        "has_pdf": has_pdf,
        "attach_obj_id": attach_obj_id,
        "sentiment": sentiment,
        "tags": tags,
        "published_at": pub,
        "sector": sector,
        "url": url,
        "asset_codes": asset_codes,
        "matched_themes": [],
        "detail_kind": detail_kind,
        "detail_id": detail_id,
        "has_detail": has_detail,
    }


def _parse_shanghai_pub_dt(pub: str | None) -> datetime | None:
    if not isinstance(pub, str) or not pub.strip():
        return None
    text = pub.strip()
    try:
        if _DATE_ONLY_RE.fullmatch(text):
            d = date.fromisoformat(text)
            return datetime(d.year, d.month, d.day, 23, 59, 59, tzinfo=SHANGHAI_TZ)
        parsed = datetime.fromisoformat(text)
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=SHANGHAI_TZ)
        return parsed.astimezone(SHANGHAI_TZ)
    except (ValueError, OverflowError):
        return None


def _is_stale_opinion(item: dict[str, Any], raw_doc_type: str, now_sh: datetime) -> bool:
    pub_dt = _parse_shanghai_pub_dt(item.get("published_at"))
    has_summary = bool(item.get("summary"))
    kind = item.get("kind")
    if (
        item.get("published_at") is None
        and not has_summary
        and (kind == "briefing" or raw_doc_type == "morning")
    ):
        return True
    if raw_doc_type == "morning" or (kind == "briefing" and not has_summary):
        if pub_dt is None:
            return True
        age_days = (now_sh - pub_dt).total_seconds() / 86400.0
        return age_days > 3.0
    if pub_dt is not None:
        age_days = (now_sh - pub_dt).total_seconds() / 86400.0
        if age_days > 14.0 or (age_days > 7.0 and not has_summary):
            return True
    return False


class DiscoveryOpinionsCache:
    """15-minute in-memory cache + disk snapshot fallback + on-demand detail reader for Zhiqiu."""

    def __init__(self, ttl_seconds: int = OPINIONS_CACHE_SECONDS) -> None:
        self._ttl = ttl_seconds
        self._lock = asyncio.Lock()
        self._cached: dict[str, Any] | None = None
        self._cached_at: float = 0.0
        self._detail_lock = asyncio.Lock()
        self._detail_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    def _disk_snapshot_entries(self, datahub: Any) -> list[tuple[dict[str, Any], str]]:
        snapshots = getattr(datahub, "snapshots", None)
        if datahub is None or snapshots is None or not hasattr(snapshots, "ids"):
            return []
        collected: list[tuple[dict[str, Any], str]] = []
        try:
            candidates: list[tuple[str, str, str, bool]] = []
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
                if prov not in {"zhiqiu_wechat", "zhiqiu_transcript", "zhiqiu_reports"}:
                    continue
                if (
                    meta.get("status") not in {"snapshot", "complete"}
                    or int(meta.get("row_count") or 0) < 1
                ):
                    continue
                dataset = (
                    str(((meta.get("query") or {}).get("parameters") or {}).get("dataset") or "")
                    .strip()
                    .lower()
                )
                is_morning = False
                if prov == "zhiqiu_wechat":
                    kind = "wechat"
                elif prov == "zhiqiu_transcript":
                    kind = "meeting"
                elif dataset == "morning":
                    kind = "briefing"
                    is_morning = True
                elif dataset == "report":
                    kind = "report"
                else:
                    kind = "briefing"
                candidates.append((str(meta.get("retrieved_at") or ""), str(did), kind, is_morning))

            has_non_morning = any(not is_morning for _, _, _, is_morning in candidates)
            if has_non_morning:
                candidates = [c for c in candidates if not c[3]]
            has_primary_kinds = any(
                kind in {"wechat", "meeting", "report"} for _, _, kind, _ in candidates
            )
            if has_primary_kinds:
                candidates = [c for c in candidates if c[2] in {"wechat", "meeting", "report"}]

            candidates.sort(reverse=True)
            seen_kinds: set[str] = set()
            raw_pairs: list[tuple[dict[str, Any], str]] = []
            for _, did, kind, _ in candidates:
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
                                    raw_pairs.append((norm, str(row.get("doc_type") or "")))
                        seen_kinds.add(kind)
                except Exception as exc:  # noqa: BLE001
                    log.debug(
                        "discovery_opinions_snapshot_rows_skipped",
                        error_type=type(exc).__name__,
                    )
                    continue
                if len(seen_kinds) >= 3:
                    break

            has_non_morning_rows = any(raw_dt != "morning" for _, raw_dt in raw_pairs)
            for norm, raw_dt in raw_pairs:
                if has_non_morning_rows and raw_dt == "morning":
                    continue
                collected.append((norm, raw_dt))
        except Exception as exc:  # noqa: BLE001
            log.debug("discovery_opinions_disk_fallback_skipped", error_type=type(exc).__name__)
        return collected

    def _disk_snapshot_items(self, datahub: Any) -> list[dict[str, Any]]:
        return [item for item, _ in self._disk_snapshot_entries(datahub)]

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
            entries: list[tuple[dict[str, Any], str]] = []
            quiet_hours = False
            status = "ready"
            status_message = "已同步知丘投研公众号、路演纪要与卖方研报。"

            async def _fetch(
                tool: str, args: dict[str, Any]
            ) -> tuple[list[dict[str, Any]], str | None]:
                if datahub is None or not hasattr(datahub, "query_system"):
                    return [], "no_datahub"
                try:
                    res = await asyncio.wait_for(
                        datahub.query_system("discovery", tool, args, refresh=refresh),
                        timeout=20.0,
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

            # Sequential calls respect ZhiQiuAccountPool single-account op_lock serialization.
            # Unfiltered latest feeds route through query_external_dataset so strict
            # task_contracts validators (which require query/asset/report_id on search tools)
            # are never violated.
            wx_rows, wx_err = await _fetch(
                "query_external_dataset",
                {
                    "source": "zhiqiu_wechat",
                    "dataset": "news",
                    "arguments_json": {"limit": 24},
                },
            )
            mt_rows, mt_err = await _fetch(
                "query_external_dataset",
                {
                    "source": "zhiqiu_transcript",
                    "dataset": "meeting",
                    "arguments_json": {"limit": 15},
                },
            )
            rp_rows, rp_err = await _fetch(
                "query_external_dataset",
                {
                    "source": "zhiqiu_reports",
                    "dataset": "report",
                    "arguments_json": {"limit": 12},
                },
            )
            fx_rows: list[dict[str, Any]] = []
            fx_err: str | None = None
            if len(wx_rows) < 8 and "quiet_hours" not in (wx_err, mt_err, rp_err):
                fx_rows, fx_err = await _fetch(
                    "search_wechat_articles", {"view": "focus", "limit": 8}
                )

            for r in (*wx_rows, *fx_rows):
                norm = _normalize_opinion(r, "wechat")
                if norm:
                    entries.append((norm, str(r.get("doc_type") or "")))
            for r in mt_rows:
                norm = _normalize_opinion(r, "meeting")
                if norm:
                    entries.append((norm, str(r.get("doc_type") or "")))
            for r in rp_rows:
                norm = _normalize_opinion(r, "report")
                if norm:
                    entries.append((norm, str(r.get("doc_type") or "")))

            if "quiet_hours" in (wx_err, mt_err, rp_err, fx_err):
                quiet_hours = True
                status = "quiet_hours"
                status_message = (
                    "知丘处于夜间静默窗口（22:30–07:30 Asia/Shanghai），"
                    "当前展示日间缓存快照，07:30 自动恢复。"
                )

            stale = False
            if not entries:
                if self._cached is not None and self._cached.get("items"):
                    entries = [(copy.deepcopy(it), "") for it in self._cached["items"]]
                    stale = True
                else:
                    disk_entries = self._disk_snapshot_entries(datahub)
                    if disk_entries:
                        entries = disk_entries
                        stale = True
                    elif not quiet_hours:
                        status = "unavailable"
                        status_message = (
                            "当前未配置知丘账号池或暂无可用机构观点，"
                            "请在数据源设置中核对知丘凭据。"
                        )

            # Deduplicate by (kind, detail_id) and normalized title
            dedup: list[tuple[dict[str, Any], str]] = []
            seen_ids: set[tuple[str, str]] = set()
            seen_titles: set[str] = set()
            for it, raw_dt in entries:
                id_key = (it["kind"], it["detail_id"]) if it.get("detail_id") else None
                title_key = _WS_RE.sub(" ", it["title"].strip().lower())
                if (id_key and id_key in seen_ids) or title_key in seen_titles:
                    continue
                if id_key:
                    seen_ids.add(id_key)
                seen_titles.add(title_key)
                dedup.append((it, raw_dt))

            now_sh = datetime.now(SHANGHAI_TZ)
            fresh = [it for it, raw_dt in dedup if not _is_stale_opinion(it, raw_dt, now_sh)]
            if fresh:
                filtered = fresh
            elif dedup:
                fallback_sorted = sorted(
                    (it for it, _ in dedup),
                    key=lambda x: (x.get("published_at") or "", 1 if x.get("summary") else 0),
                    reverse=True,
                )
                filtered = fallback_sorted[:10]
                stale = True
            else:
                filtered = []

            filtered.sort(
                key=lambda x: (x.get("published_at") or "", 1 if x.get("summary") else 0),
                reverse=True,
            )
            final_items = filtered[:50]
            if clusters:
                for it in final_items:
                    it["matched_themes"] = match_themes_for_news(it, clusters)

            counts = {
                "all": len(final_items),
                "wechat": sum(1 for it in final_items if it.get("kind") == "wechat"),
                "meeting": sum(1 for it in final_items if it.get("kind") == "meeting"),
                "report": sum(1 for it in final_items if it.get("kind") == "report"),
            }
            result = {
                "retrieved_at": now_sh.isoformat(),
                "status": status,
                "quiet_hours": quiet_hours,
                "stale": stale,
                "status_message": status_message,
                "count": len(final_items),
                "counts": counts,
                "items": final_items,
            }
            if final_items and not stale and not quiet_hours:
                self._cached = copy.deepcopy(result)
                self._cached_at = time.monotonic()
            log.info(
                "discovery_opinions_loaded",
                count=len(final_items),
                status=status,
                stale=stale,
                counts=counts,
            )
            return result

    async def get_detail(self, research: Any, *, kind: str, doc_id: str) -> dict[str, Any]:
        if kind not in {"wechat", "meeting", "report"} or not DETAIL_ID_RE.fullmatch(doc_id or ""):
            raise StoreError("机构观点详情参数非法", "invalid_opinion_detail", 422)

        cache_key = f"{kind}:{doc_id}"
        async with self._detail_lock:
            cached = self._detail_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < DETAIL_CACHE_SECONDS:
                return copy.deepcopy(cached[1])

        def _empty_payload(detail_status: str, note: str) -> dict[str, Any]:
            return {
                "status": detail_status,
                "kind": kind,
                "id": doc_id,
                "title": "",
                "original_title": None,
                "author": _DEFAULT_AUTHORS.get(kind, "知丘机构情报"),
                "broker": None,
                "industry": None,
                "stock_code": None,
                "stock_name": None,
                "rating": None,
                "has_read_right": None,
                "has_download_right": None,
                "published_at": None,
                "duration": None,
                "summary": None,
                "content": None,
                "speakers": [],
                "qa": None,
                "entities": [],
                "analysts": [],
                "attachments": [],
                "attach_obj_id": None,
                "has_pdf": False,
                "url": None,
                "note": note,
            }

        datahub = getattr(research, "datahub", None)
        if datahub is None or not hasattr(datahub, "query_system"):
            return _empty_payload("unavailable", "知丘详情通道未就绪，请检查数据源配置。")

        tool_dispatch = {
            "wechat": ("search_wechat_articles", {"view": "news_detail", "report_id": doc_id}),
            "meeting": (
                "get_earnings_transcript",
                {"source": "zhiqiu", "view": "meeting_detail", "report_id": doc_id},
            ),
            "report": (
                "read_research_report",
                {"source": "zhiqiu", "view": "detail", "report_id": doc_id},
            ),
        }
        tool, args = tool_dispatch[kind]

        try:
            res = await asyncio.wait_for(
                datahub.query_system("discovery", tool, args, refresh=False),
                timeout=20.0,
            )
        except Exception as exc:  # noqa: BLE001
            if is_quiet_hours_failure(exc):
                return _empty_payload(
                    "quiet_hours",
                    "知丘处于夜间静默窗口（22:30–07:30 Asia/Shanghai），暂无法读取详情，07:30 自动恢复。",
                )
            log.warning(
                "discovery_opinion_detail_failed",
                kind=kind,
                doc_id=doc_id,
                error_type=type(exc).__name__,
            )
            return _empty_payload("unavailable", "详情暂时读取失败，请稍后重试或点击原文链接查看。")

        if is_quiet_hours_failure(None, res):
            return _empty_payload(
                "quiet_hours",
                "知丘处于夜间静默窗口（22:30–07:30 Asia/Shanghai），暂无法读取详情，07:30 自动恢复。",
            )
        if not isinstance(res, dict) or not res.get("data_success"):
            return _empty_payload("unavailable", "详情暂未成功返回，请稍后重试或打开原文链接。")

        rows = _extract_rows(datahub, "discovery", res)
        row = rows[0] if rows else {}
        if not row:
            return _empty_payload(
                "empty", "该条目暂无可展示的详情内容，可点击原文链接或使用 AI 解读。"
            )

        attachments = (
            [a for a in row.get("attachments", []) if isinstance(a, dict)]
            if isinstance(row.get("attachments"), list)
            else []
        )
        analysts = (
            [a for a in row.get("analysts", []) if isinstance(a, dict)]
            if isinstance(row.get("analysts"), list)
            else []
        )
        speakers = (
            [s for s in row.get("speakers", []) if isinstance(s, dict)]
            if isinstance(row.get("speakers"), list)
            else []
        )
        entities = (
            [
                _strip_html(e, 80)
                for e in row.get("entities", [])
                if isinstance(e, str) and _strip_html(e, 80)
            ]
            if isinstance(row.get("entities"), list)
            else []
        )
        attach_obj_id = (
            string(row.get("attach_obj_id"), 80).strip()
            or (string(attachments[0].get("attach_obj_id"), 80).strip() if attachments else "")
            or None
        )
        summary = string(row.get("summary"), 2000).strip() or None
        content = string(row.get("content"), 32000).strip() or None
        qa_text = string(row.get("qa"), 16000).strip() or None
        has_readable = bool(content) or bool(summary) or (kind == "report" and bool(attachments))

        result = {
            "status": "ready" if has_readable else "empty",
            "kind": kind,
            "id": doc_id,
            "title": _strip_html(row.get("title") or "", 240),
            "original_title": _strip_html(row.get("original_title") or "", 240) or None,
            "author": _first_text(row, ("org", "broker", "brokerName", "authors", "author"), 80)
            or _DEFAULT_AUTHORS.get(kind, "知丘机构情报"),
            "broker": _first_text(row, ("broker", "brokerName", "org"), 80) or None,
            "industry": _first_text(row, ("industry",), 80) or None,
            "stock_code": _clean_stock_code(row.get("stock_code")),
            "stock_name": _first_text(row, ("stock_name",), 80) or None,
            "rating": _first_text(row, ("rating",), 40) or None,
            "has_read_right": (
                row.get("has_read_right") if isinstance(row.get("has_read_right"), bool) else None
            ),
            "has_download_right": (
                row.get("has_download_right")
                if isinstance(row.get("has_download_right"), bool)
                else None
            ),
            "published_at": _shanghai_stamp(row.get("published_at")),
            "duration": _first_text(row, ("duration",), 60) or None,
            "summary": summary,
            "content": content,
            "speakers": speakers,
            "qa": qa_text,
            "entities": entities,
            "analysts": analysts,
            "attachments": attachments,
            "attach_obj_id": attach_obj_id,
            "has_pdf": bool(row.get("has_pdf") or attach_obj_id or attachments),
            "url": safe_url(row.get("url")),
            "note": (
                ""
                if has_readable
                else (
                    "该研报暂无纯文本摘要与附件信息，可点击原文链接或带入 AI 解读。"
                    if kind == "report"
                    else "该条目暂无可展示的正文摘要，可点击原文链接或带入 AI 解读。"
                )
            ),
        }

        if result["status"] == "ready" and (
            bool(result.get("content"))
            or bool(result.get("summary"))
            or (kind == "report" and bool(result.get("attachments")))
        ):
            async with self._detail_lock:
                if len(self._detail_cache) >= MAX_DETAIL_CACHE_ENTRIES:
                    now_m = time.monotonic()
                    expired = [
                        k
                        for k, (ts, _) in self._detail_cache.items()
                        if now_m - ts >= DETAIL_CACHE_SECONDS
                    ]
                    for k in expired:
                        self._detail_cache.pop(k, None)
                    while len(self._detail_cache) >= MAX_DETAIL_CACHE_ENTRIES:
                        self._detail_cache.pop(next(iter(self._detail_cache)))
                self._detail_cache[cache_key] = (time.monotonic(), copy.deepcopy(result))

        log.info(
            "discovery_opinion_detail_loaded", kind=kind, doc_id=doc_id, status=result["status"]
        )
        return result
