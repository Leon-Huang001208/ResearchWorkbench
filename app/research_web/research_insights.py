"""Research Insights aggregator: reports, disclosures, transcripts, and local knowledge docs."""

from __future__ import annotations

import asyncio
import copy
import json
import math
import re
import time
from datetime import UTC, date, datetime, timedelta, timezone
from typing import Any

from core.observability import get_logger

from .discovery.sources import safe_url, stamp, string
from .hot_insights import is_quiet_hours_failure

log = get_logger(__name__)
CACHE_SECONDS = 90
DETAIL_CACHE_SECONDS = 600
_SHANGHAI_TZ = timezone(timedelta(hours=8))
_DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
_LOW_SIGNAL_REPORT_TITLES = {"alpha点评", "alpha晨会", "晨会纪要", "早报"}


def _shanghai_stamp(value: Any) -> str | None:
    """Normalize timestamps (epoch s/ms, ISO-8601, naive YYYY-MM-DD HH:MM) to Asia/Shanghai."""
    if isinstance(value, bool) or value in (None, "", "unknown"):
        return None
    if isinstance(value, (int, float)):
        if not math.isfinite(value):
            return None
        seconds = float(value) / 1000.0 if abs(float(value)) > 1e11 else float(value)
        try:
            return datetime.fromtimestamp(seconds, tz=_SHANGHAI_TZ).isoformat()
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
            parsed = parsed.replace(tzinfo=_SHANGHAI_TZ)
        return parsed.astimezone(_SHANGHAI_TZ).isoformat()
    except (ValueError, OverflowError, OSError):
        pass
    for fmt in ("%Y-%m-%d %H:%M", "%Y-%m-%d %H:%M:%S", "%Y/%m/%d %H:%M:%S", "%Y/%m/%d %H:%M"):
        try:
            parsed = datetime.strptime(text, fmt).replace(tzinfo=_SHANGHAI_TZ)
            return parsed.isoformat()
        except ValueError:
            continue
    return None


_CN_ASSET_RE = re.compile(r"^\d{6}\.(?:SH|SZ|BJ)$", re.IGNORECASE)
_US_ASSET_RE = re.compile(r"^[A-Z][A-Z0-9.-]{0,9}\.US$", re.IGNORECASE)
_BARE_CN_RE = re.compile(r"^\d{6}$")
_BARE_US_RE = re.compile(r"^[A-Z]{1,6}$", re.IGNORECASE)


def normalize_lookup_asset(raw: str | None) -> str:
    text = string(raw, 40).strip().upper()
    if not text:
        return ""
    if _CN_ASSET_RE.fullmatch(text) or _US_ASSET_RE.fullmatch(text):
        return text
    if _BARE_CN_RE.fullmatch(text):
        if text.startswith(("60", "68")):
            return f"{text}.SH"
        if text.startswith(("00", "30")):
            return f"{text}.SZ"
        if text.startswith(("43", "83", "87", "92")):
            return f"{text}.BJ"
    if _BARE_US_RE.fullmatch(text):
        return f"{text}.US"
    return ""


def _clean_report_source(raw_source: str) -> str:
    text = string(raw_source, 160).strip()
    if not text:
        return "卖方研报"
    if ":\\" in text or "\x0b" in text or "\x07" in text or "\\" in text:
        return "机构研报归档"
    return text


def _normalize_golddata_reports(payload: dict[str, Any]) -> list[dict[str, Any]]:
    raw_items = payload.get("items") if isinstance(payload.get("items"), list) else []
    docs: list[dict[str, Any]] = []
    for row in raw_items[:40]:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        rid = string(row.get("id"), 120)
        title = string(row.get("title"), 240).strip() or "未命名研报"
        proc = row.get("processing") if isinstance(row.get("processing"), dict) else {}
        total_sections = proc.get("total")
        pages = (
            int(total_sections) if isinstance(total_sections, int) and total_sections > 0 else None
        )
        status = string(proc.get("status"), 40)
        summary = string(row.get("summary"), 420).strip()
        published = stamp(row.get("published_at") or row.get("received_at"))
        source_url = safe_url(row.get("source_url"))
        docs.append(
            {
                "id": f"rep:{rid}",
                "doc_type": "卖方研报",
                "tab_key": "report",
                "title": title,
                "source": _clean_report_source(string(row.get("source"), 160)),
                "stock_code": "",
                "stock_name": "",
                "published_at": published,
                "pages": pages,
                "is_deep": bool(pages is not None and pages >= 15),
                "is_watchlist": False,
                "status_label": (
                    "已解析"
                    if status in {"complete", "completed"}
                    else "原文归档" if not status else "待解析归档"
                ),
                "summary": summary,
                "url": source_url,
                "detail_kind": "golddata_report",
                "detail_id": rid,
            }
        )
    return docs


def _normalize_eastmoney_announcements(
    rows: list[dict[str, Any]],
    *,
    asset: str,
    stock_name_fallback: str = "",
    is_watchlist: bool = False,
) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:25]:
        if not isinstance(row, dict):
            continue
        art_code = string(row.get("art_code"), 80).strip()
        title = string(row.get("title") or row.get("title_ch"), 260).strip()
        if not art_code or not title:
            continue
        codes = row.get("codes") if isinstance(row.get("codes"), list) else []
        first_code = codes[0] if codes and isinstance(codes[0], dict) else {}
        sname = string(first_code.get("short_name"), 60) or stock_name_fallback
        columns = row.get("columns") if isinstance(row.get("columns"), list) else []
        col_names = [
            string(c.get("column_name"), 40)
            for c in columns[:2]
            if isinstance(c, dict) and c.get("column_name")
        ]
        col_label = " · ".join(col_names) if col_names else "上市公司公告"
        display_time = string(row.get("display_time") or row.get("notice_date"), 40)
        published_iso = None
        if len(display_time) >= 19 and display_time[4] == "-":
            try:
                published_iso = (
                    datetime.strptime(display_time[:19], "%Y-%m-%d %H:%M:%S")
                    .replace(tzinfo=_SHANGHAI_TZ)
                    .isoformat()
                )
            except ValueError:
                published_iso = _shanghai_stamp(display_time[:10])
        elif len(display_time) >= 10:
            published_iso = _shanghai_stamp(display_time[:10])
        is_deep = any(
            k in f"{title} {col_label}"
            for k in ("年度报告", "半年度报告", "季度报告", "分配预案", "重大", "重组", "募集")
        )
        docs.append(
            {
                "id": f"ann:{art_code}",
                "doc_type": "公司公告",
                "tab_key": "announcement",
                "title": title,
                "source": f"东方财富公告 · {col_label}",
                "stock_code": asset,
                "stock_name": sname,
                "published_at": published_iso,
                "pages": None,
                "is_deep": is_deep,
                "is_watchlist": is_watchlist,
                "status_label": "官方公告",
                "summary": "",
                "url": f"https://data.eastmoney.com/notices/detail/{asset.split('.')[0]}/{art_code}.html",
                "detail_kind": "eastmoney_announcement",
                "detail_id": art_code,
            }
        )
    return docs


def _normalize_transcripts(rows: list[dict[str, Any]], *, asset: str) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:10]):
        if not isinstance(row, dict):
            continue
        url = safe_url(row.get("url"))
        excerpt = string(row.get("excerpt") or row.get("content"), 500).strip()
        title = string(row.get("title"), 200).strip() or f"{asset} 业绩电话会纪要与转录索引"
        docs.append(
            {
                "id": f"trn:{asset}:{idx}",
                "doc_type": "业绩纪要",
                "tab_key": "transcript",
                "title": title,
                "source": "Earnings Transcripts",
                "stock_code": asset,
                "stock_name": asset.split(".")[0],
                "published_at": stamp(row.get("published_at")),
                "pages": None,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "纪要索引",
                "summary": excerpt[:280]
                or f"{asset} 业绩电话会纪要索引，点击查看摘要或带入 Harness 深度解读。",
                "body_preview": excerpt,
                "url": url,
                "detail_kind": "inline",
                "detail_id": f"trn:{asset}:{idx}",
            }
        )
    return docs


def _normalize_datahub_reports(
    rows: list[dict[str, Any]], *, asset_fallback: str = ""
) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:20]):
        if not isinstance(row, dict):
            continue
        rid = (
            string(row.get("id") or row.get("report_id"), 120).strip() or f"{asset_fallback}:{idx}"
        )
        title = string(row.get("title"), 240).strip()
        if not title:
            continue
        asset = string(row.get("asset") or asset_fallback, 32).upper()
        publisher = (
            string(row.get("publisher") or row.get("org_name") or row.get("source"), 120)
            or "卖方研报"
        )
        summary = string(row.get("summary") or row.get("abstract"), 420).strip()
        published = stamp(row.get("published_at") or row.get("document_date") or row.get("date"))
        url = safe_url(row.get("url"))
        docs.append(
            {
                "id": f"dhrep:{rid}",
                "doc_type": "卖方研报",
                "tab_key": "report",
                "title": title,
                "source": publisher,
                "stock_code": asset,
                "stock_name": string(row.get("stock_name") or row.get("name"), 60),
                "published_at": published,
                "pages": None,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "内资研报",
                "summary": summary,
                "url": url,
                "detail_kind": "datahub_report",
                "detail_id": rid,
            }
        )
    return docs


def _normalize_zhiqiu_reports(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:24]:
        if not isinstance(row, dict):
            continue
        rid = string(row.get("id") or row.get("report_id") or row.get("doc_id"), 120).strip()
        title = string(row.get("title") or row.get("headline") or row.get("name"), 240).strip()
        if not rid or not title:
            continue
        broker = (
            string(
                row.get("broker")
                or row.get("brokerName")
                or row.get("org")
                or row.get("org_name")
                or row.get("publisher"),
                80,
            ).strip()
            or "卖方研究所"
        )
        industry = string(row.get("industry") or row.get("cj_industry"), 40).strip()
        raw_pages = row.get("pages") or row.get("page_count")
        pages: int | None = None
        if isinstance(raw_pages, int) and raw_pages > 0:
            pages = raw_pages
        elif isinstance(raw_pages, str) and raw_pages.strip().isdigit():
            parsed_p = int(raw_pages.strip())
            pages = parsed_p if parsed_p > 0 else None
        has_pdf = bool(row.get("has_pdf") or row.get("attach_obj_id"))
        stock_code = normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        summary = string(
            row.get("summary") or row.get("abstract") or row.get("digest") or row.get("remark"),
            420,
        ).strip()
        published = _shanghai_stamp(
            row.get("published_at") or row.get("publish_time") or row.get("date")
        )
        docs.append(
            {
                "id": f"zqrep:{rid}",
                "doc_type": "卖方研报",
                "tab_key": "report",
                "title": title,
                "source": (
                    f"{broker} · {industry}" if industry and industry not in broker else broker
                ),
                "broker": broker,
                "industry": industry,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": pages,
                "has_pdf": has_pdf,
                "is_deep": bool((pages is not None and pages >= 12) or has_pdf),
                "is_watchlist": False,
                "status_label": "PDF 原文" if has_pdf else "卖方研报",
                "summary": summary,
                "url": safe_url(row.get("url") or row.get("source_url")),
                "detail_kind": "zhiqiu_report",
                "detail_id": rid,
            }
        )
    return docs


def _normalize_zhiqiu_meetings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        mid = string(row.get("id") or row.get("meeting_id") or row.get("doc_id"), 120).strip()
        title = string(row.get("title") or row.get("headline") or row.get("name"), 240).strip()
        if not mid or not title:
            continue
        broker = (
            string(
                row.get("broker")
                or row.get("brokerName")
                or row.get("org")
                or row.get("org_name")
                or row.get("authors"),
                80,
            ).strip()
            or "机构路演"
        )
        industry = string(row.get("industry") or row.get("cj_industry"), 40).strip()
        stock_code = normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        summary = string(
            row.get("summary") or row.get("abstract") or row.get("digest") or row.get("remark"),
            420,
        ).strip()
        published = _shanghai_stamp(
            row.get("published_at") or row.get("publish_time") or row.get("date")
        )
        docs.append(
            {
                "id": f"zqmtg:{mid}",
                "doc_type": "业绩纪要",
                "tab_key": "transcript",
                "title": title,
                "source": (
                    f"{broker} · {industry}" if industry and industry not in broker else broker
                ),
                "broker": broker,
                "industry": industry,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "路演/电话会",
                "summary": summary,
                "url": safe_url(row.get("url") or row.get("source_url")),
                "detail_kind": "zhiqiu_meeting",
                "detail_id": mid,
            }
        )
    return docs


def _latest_disk_reports_payload(datahub: Any) -> dict[str, Any] | None:
    snapshots = getattr(datahub, "snapshots", None)
    if snapshots is None or not hasattr(snapshots, "ids"):
        return None
    best_ts = ""
    best_payload: dict[str, Any] | None = None
    for scope in ("discovery", "intel"):
        try:
            sids = list(snapshots.ids(scope))
        except Exception as exc:  # noqa: BLE001
            log.debug(
                "research_insights_snapshot_scope_skipped",
                scope=scope,
                error_type=type(exc).__name__,
            )
            continue
        for did in sids:
            try:
                manifest = json.loads(snapshots.read(scope, did, "manifest.json"))
            except Exception as exc:  # noqa: BLE001
                log.debug(
                    "research_insights_snapshot_manifest_skipped",
                    scope=scope,
                    error_type=type(exc).__name__,
                )
                continue
            if not isinstance(manifest, dict):
                continue
            params = (manifest.get("query") or {}).get("parameters") or {}
            if params.get("feed") != "reports":
                continue
            if manifest.get("status") not in {"complete", "snapshot", "partial"}:
                continue
            ts = str(manifest.get("retrieved_at") or "")
            if ts <= best_ts:
                continue
            payload = (manifest.get("provider_metadata") or {}).get("payload")
            if payload is None:
                try:
                    raw = json.loads(snapshots.read(scope, did, "rows.json"))
                    payload = raw[0] if isinstance(raw, list) and len(raw) == 1 else raw
                except Exception:  # noqa: BLE001
                    payload = None
            if isinstance(payload, dict) and isinstance(payload.get("items"), list):
                best_ts = ts
                best_payload = payload
    return best_payload


def _collect_local_docs(research: Any) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    dossier_svc = getattr(research, "dossiers", None)
    if dossier_svc is not None and hasattr(dossier_svc, "list"):
        try:
            listed = dossier_svc.list(limit=20)
            rows = listed.get("items") if isinstance(listed, dict) else listed
            for row in (rows or [])[:20]:
                if not isinstance(row, dict) or row.get("archived"):
                    continue
                did = string(row.get("id"), 120)
                if not did or did in seen_ids:
                    continue
                seen_ids.add(did)
                subject = row.get("subject") if isinstance(row.get("subject"), dict) else {}
                title = (
                    string(row.get("title"), 200)
                    or string(subject.get("label"), 120)
                    or "本地研究档案"
                )
                rev = row.get("revision")
                docs.append(
                    {
                        "id": f"loc:dossier:{did}",
                        "doc_type": "本地知识库",
                        "tab_key": "local",
                        "title": f"【研究档案】{title}",
                        "source": f"本地档案 · rev.{rev}" if rev else "本地研究档案",
                        "stock_code": (
                            string(subject.get("key"), 40).upper()
                            if subject.get("kind") in {"stock", "company", "index", "fund"}
                            else ""
                        ),
                        "stock_name": string(subject.get("label"), 60),
                        "published_at": stamp(row.get("updated_at") or row.get("created_at")),
                        "pages": int(rev) if isinstance(rev, int) and rev > 0 else 1,
                        "is_deep": True,
                        "is_watchlist": False,
                        "status_label": "本地沉淀",
                        "summary": f"本地研究档案：{title}。点击右侧可阅读结构化观点、风险与证据记录。",
                        "url": None,
                        "detail_kind": "local_dossier",
                        "detail_id": did,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("research_insights_dossiers_list_failed", error_type=type(exc).__name__)

    store = getattr(research, "store", None)
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return docs

    dossiers = data.get("dossiers")
    if isinstance(dossiers, dict):
        for did, row in list(dossiers.items())[:20]:
            if str(did) in seen_ids or not isinstance(row, dict) or row.get("archived"):
                continue
            seen_ids.add(str(did))
            subject = row.get("subject") if isinstance(row.get("subject"), dict) else {}
            records = row.get("records") if isinstance(row.get("records"), list) else []
            title = (
                string(row.get("title"), 200) or string(subject.get("label"), 120) or "本地研究档案"
            )
            first_body = ""
            if records and isinstance(records[0], dict):
                first_body = string(records[0].get("body") or records[0].get("title"), 300)
            docs.append(
                {
                    "id": f"loc:dossier:{did}",
                    "doc_type": "本地知识库",
                    "tab_key": "local",
                    "title": f"【研究档案】{title}",
                    "source": f"本地档案 · {len(records)} 条记录",
                    "stock_code": (
                        string(subject.get("key"), 40).upper()
                        if subject.get("kind") in {"stock", "company", "index", "fund"}
                        else ""
                    ),
                    "stock_name": string(subject.get("label"), 60),
                    "published_at": stamp(row.get("updated_at") or row.get("created_at")),
                    "pages": len(records) or 1,
                    "is_deep": len(records) >= 2,
                    "is_watchlist": False,
                    "status_label": "本地沉淀",
                    "summary": first_body
                    or f"本地研究档案，包含 {len(records)} 条结构化观点/风险/催化剂记录。",
                    "url": None,
                    "detail_kind": "local_dossier",
                    "detail_id": str(did),
                }
            )
    return docs


def _watchlist_assets(store: Any) -> list[tuple[str, str]]:
    data = getattr(store, "data", None)
    if not isinstance(data, dict):
        return []
    watchlists = data.get("watchlists")
    items_iter = (
        watchlists.values()
        if isinstance(watchlists, dict)
        else (watchlists if isinstance(watchlists, list) else [])
    )
    seen: dict[str, str] = {}
    for wl in items_iter:
        if not isinstance(wl, dict):
            continue
        for entry in wl.get("items") or []:
            if not isinstance(entry, dict):
                continue
            code = string(entry.get("asset") or entry.get("code"), 32).strip().upper()
            name = string(entry.get("name"), 60).strip()
            if code and code not in seen:
                seen[code] = name
    return list(seen.items())


def build_research_docs_response(
    *,
    reports: list[dict[str, Any]],
    announcements: list[dict[str, Any]],
    transcripts: list[dict[str, Any]],
    local_docs: list[dict[str, Any]],
    watchlist_pairs: list[tuple[str, str]],
    sources_status: list[dict[str, Any]],
    knowledge_status: dict[str, Any],
    retrieved_at: str | None = None,
) -> dict[str, Any]:
    now_iso = retrieved_at or datetime.now(UTC).isoformat()
    wl_codes = {code.upper() for code, _ in watchlist_pairs}
    wl_names = {name.casefold() for _, name in watchlist_pairs if len(name) >= 2}

    all_docs = [*announcements, *reports, *transcripts, *local_docs]
    for doc in all_docs:
        if not doc.get("is_watchlist"):
            code = string(doc.get("stock_code"), 40).upper()
            text = f"{doc.get('title', '')} {doc.get('summary', '')}".casefold()
            if (code and code in wl_codes) or any(nm in text for nm in wl_names):
                doc["is_watchlist"] = True

    def _is_low_signal(doc: dict[str, Any]) -> bool:
        title_clean = string(doc.get("title"), 80).strip().lower()
        return (
            doc.get("detail_kind") == "golddata_report"
            and not string(doc.get("summary"), 40).strip()
            and title_clean in _LOW_SIGNAL_REPORT_TITLES
        )

    all_docs.sort(
        key=lambda d: (
            0 if _is_low_signal(d) else 1,
            d.get("published_at") or "",
            1 if d.get("is_watchlist") else 0,
        ),
        reverse=True,
    )

    featured = sorted(
        all_docs,
        key=lambda d: (
            0 if _is_low_signal(d) else 1,
            1 if d.get("is_watchlist") else 0,
            1 if d.get("is_deep") else 0,
            d.get("published_at") or "",
        ),
        reverse=True,
    )[:6]

    counts = {
        "all": len(all_docs),
        "watchlist": sum(1 for d in all_docs if d.get("is_watchlist")),
        "report": sum(1 for d in all_docs if d.get("tab_key") == "report"),
        "announcement": sum(1 for d in all_docs if d.get("tab_key") == "announcement"),
        "transcript": sum(1 for d in all_docs if d.get("tab_key") == "transcript"),
        "local": sum(1 for d in all_docs if d.get("tab_key") == "local"),
    }

    return {
        "items": all_docs,
        "featured": featured,
        "counts": counts,
        "sources_status": sources_status,
        "knowledge_status": knowledge_status,
        "watchlist_assets": [{"asset": code, "name": name} for code, name in watchlist_pairs[:12]],
        "retrieved_at": now_iso,
    }


class ResearchInsightsService:
    """Bounded aggregator & on-demand reader for Page 3 Research Insights."""

    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._detail_cache: dict[str, tuple[float, dict[str, Any]]] = {}

    async def list_docs(
        self,
        research: Any,
        *,
        asset: str | None = None,
        refresh: bool = False,
    ) -> dict[str, Any]:
        norm_asset = normalize_lookup_asset(asset)
        cache_key = norm_asset or "__default__"
        async with self._lock:
            cached = self._cache.get(cache_key)
            if cached and not refresh and time.monotonic() - cached[0] < CACHE_SECONDS:
                return copy.deepcopy(cached[1])

        watchlist_pairs = _watchlist_assets(getattr(research, "store", None))
        wl_lookup = dict(watchlist_pairs)
        datahub = getattr(research, "datahub", None)

        # Determine which A-share symbols to fetch disclosures for
        cn_targets: list[tuple[str, str, bool]] = []
        if norm_asset and _CN_ASSET_RE.fullmatch(norm_asset):
            cn_targets.append((norm_asset, wl_lookup.get(norm_asset, ""), norm_asset in wl_lookup))
        else:
            for code, name in watchlist_pairs:
                if _CN_ASSET_RE.fullmatch(code):
                    cn_targets.append((code, name, True))
                if len(cn_targets) >= 3:
                    break
            if not cn_targets:
                cn_targets.append(("600519.SH", "贵州茅台", False))

        us_target = norm_asset if norm_asset and _US_ASSET_RE.fullmatch(norm_asset) else ""

        async def _query_rows(
            tool: str, args: dict[str, Any], *, timeout: float = 12.0, limit: int = 24
        ) -> list[dict[str, Any]]:
            if datahub is None or not hasattr(datahub, "query_system"):
                return []
            try:
                res = await asyncio.wait_for(
                    datahub.query_system("discovery", tool, args, refresh=refresh),
                    timeout=timeout,
                )
                if not isinstance(res, dict) or is_quiet_hours_failure(None, res):
                    return []
                if not res.get("data_success"):
                    return []
                rows_raw = res.get("rows")
                if isinstance(rows_raw, list):
                    return [r for r in rows_raw if isinstance(r, dict)][:limit]
                ds_id = res.get("dataset_id")
                if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                    page = datahub.rows("discovery", ds_id, 0, limit)
                    items = page.get("items") if isinstance(page, dict) else None
                    if isinstance(items, list):
                        return [r for r in items if isinstance(r, dict)]
                sample = res.get("sample")
                if isinstance(sample, list):
                    return [r for r in sample if isinstance(r, dict)][:limit]
            except Exception as exc:  # noqa: BLE001
                if not is_quiet_hours_failure(exc):
                    log.debug(
                        "research_insights_zhiqiu_query_skipped",
                        tool=tool,
                        error_type=type(exc).__name__,
                    )
            return []

        async def _fetch_zhiqiu_pair() -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
            if datahub is None or not hasattr(datahub, "query_system"):
                return [], []
            zq_reports: list[dict[str, Any]] = []
            zq_meetings: list[dict[str, Any]] = []
            if not norm_asset:
                rep_rows = await _query_rows(
                    "search_research_reports",
                    {"source": "zhiqiu", "limit": 18},
                    timeout=12.0,
                    limit=18,
                )
                zq_reports = _normalize_zhiqiu_reports(rep_rows)
                mtg_rows = await _query_rows(
                    "get_earnings_transcript",
                    {"source": "zhiqiu", "view": "meeting", "limit": 14},
                    timeout=12.0,
                    limit=14,
                )
                zq_meetings = _normalize_zhiqiu_meetings(mtg_rows)
            return zq_reports, zq_meetings

        async def _fetch_reports() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            docs: list[dict[str, Any]] = []
            from_cache = False
            try:
                payload = await research.discovery.reader(
                    "/report-records", {"limit": 30, "offset": 0}
                )
                docs = _normalize_golddata_reports(payload)
            except Exception as exc:  # noqa: BLE001
                log.warning("research_insights_reports_failed", error_type=type(exc).__name__)
                disk_payload = _latest_disk_reports_payload(datahub)
                if disk_payload is not None:
                    docs = _normalize_golddata_reports(disk_payload)
                    from_cache = bool(docs)

            # Optional secondary channel: DataHub search_research_reports for target CN stock
            if (
                datahub is not None
                and hasattr(datahub, "query_system")
                and cn_targets
                and (not docs or norm_asset)
            ):
                target_code = cn_targets[0][0]
                end_d = datetime.now(UTC).date()
                start_d = end_d - timedelta(days=30)
                try:
                    res = await datahub.query_system(
                        "discovery",
                        "search_research_reports",
                        {
                            "asset": target_code,
                            "start_date": start_d.isoformat(),
                            "end_date": end_d.isoformat(),
                            "limit": 10,
                        },
                        refresh=True,
                    )
                    if res.get("data_success"):
                        ds_id = res.get("dataset_id")
                        rows: list[dict[str, Any]] = []
                        if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                            page = datahub.rows("discovery", ds_id, 0, 10)
                            rows = list(page.get("items") or []) if isinstance(page, dict) else []
                        elif isinstance(res.get("sample"), list):
                            rows = list(res["sample"])
                        docs.extend(_normalize_datahub_reports(rows, asset_fallback=target_code))
                except Exception as exc:  # noqa: BLE001
                    log.debug(
                        "research_insights_datahub_reports_skipped", error_type=type(exc).__name__
                    )

            status = "ready" if docs else ("cached" if from_cache else "unavailable")
            return docs, {
                "id": "reports",
                "label": "卖方研报",
                "status": status,
                "count": len(docs),
            }

        async def _fetch_announcements() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            if datahub is None or not hasattr(datahub, "query_system"):
                return [], {
                    "id": "announcements",
                    "label": "公司公告",
                    "status": "unavailable",
                    "count": 0,
                }
            all_anns: list[dict[str, Any]] = []
            any_ok = False

            async def _one(code: str, name: str, is_wl: bool) -> list[dict[str, Any]]:
                res = await datahub.query_system(
                    "discovery",
                    "search_announcements",
                    {"asset": code, "view": "disclosure_list", "page": 1},
                    refresh=True,
                )
                if not res.get("data_success"):
                    return []
                ds_id = res.get("dataset_id")
                rows: list[dict[str, Any]] = []
                if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                    page = datahub.rows("discovery", ds_id, 0, 20)
                    rows = list(page.get("items") or []) if isinstance(page, dict) else []
                elif isinstance(res.get("sample"), list):
                    rows = list(res["sample"])
                return _normalize_eastmoney_announcements(
                    rows, asset=code, stock_name_fallback=name, is_watchlist=is_wl
                )

            settled = await asyncio.gather(
                *(_one(c, n, w) for c, n, w in cn_targets), return_exceptions=True
            )
            for out in settled:
                if isinstance(out, list):
                    any_ok = True
                    all_anns.extend(out)
                elif isinstance(out, Exception):
                    log.warning("research_insights_ann_failed", error_type=type(out).__name__)
            return all_anns, {
                "id": "announcements",
                "label": "公司公告",
                "status": "ready" if all_anns else "empty" if any_ok else "unavailable",
                "count": len(all_anns),
            }

        async def _fetch_transcripts() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            if not us_target or datahub is None or not hasattr(datahub, "query_system"):
                return [], {
                    "id": "transcripts",
                    "label": "业绩纪要",
                    "status": "idle",
                    "count": 0,
                }
            try:
                res = await datahub.query_system(
                    "discovery",
                    "get_earnings_transcript",
                    {"asset": us_target, "limit": 5},
                    refresh=True,
                )
                rows = list(res.get("sample") or [])
                ds_id = res.get("dataset_id")
                if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                    page = datahub.rows("discovery", ds_id, 0, 10)
                    if isinstance(page, dict) and isinstance(page.get("items"), list):
                        rows = list(page["items"])
                docs = _normalize_transcripts(rows, asset=us_target)
                return docs, {
                    "id": "transcripts",
                    "label": "业绩纪要",
                    "status": "ready" if docs else "empty",
                    "count": len(docs),
                }
            except Exception as exc:  # noqa: BLE001
                log.warning("research_insights_transcript_failed", error_type=type(exc).__name__)
                return [], {
                    "id": "transcripts",
                    "label": "业绩纪要",
                    "status": "unavailable",
                    "count": 0,
                }

        (reports, rep_st), (anns, ann_st), (trns, trn_st), (zq_reports, zq_meetings) = (
            await asyncio.gather(
                _fetch_reports(),
                _fetch_announcements(),
                _fetch_transcripts(),
                _fetch_zhiqiu_pair(),
            )
        )
        if zq_reports:
            reports = [*zq_reports, *reports]
            rep_st = {
                **rep_st,
                "status": "ready",
                "count": len(reports),
            }
        if zq_meetings:
            trns = [*zq_meetings, *trns]
            trn_st = {
                **trn_st,
                "status": "ready",
                "count": len(trns),
            }
        local_docs = _collect_local_docs(research)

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
                "id": "local",
                "label": "本地知识库",
                "status": "ready" if local_docs else "empty",
                "count": len(local_docs),
            },
        ]

        result = build_research_docs_response(
            reports=reports,
            announcements=anns,
            transcripts=trns,
            local_docs=local_docs,
            watchlist_pairs=watchlist_pairs,
            sources_status=sources_status,
            knowledge_status=knowledge_info,
        )
        async with self._lock:
            self._cache[cache_key] = (time.monotonic(), result)
            if len(self._cache) > 12:
                self._cache.pop(next(iter(self._cache)))
        log.info(
            "research_insights_listed", total=result["counts"]["all"], asset=norm_asset or "default"
        )
        return copy.deepcopy(result)

    async def read_detail(self, research: Any, *, kind: str, doc_id: str) -> dict[str, Any]:
        clean_id = string(doc_id, 160).strip()
        if not clean_id:
            return {"status": "empty", "body": "", "sections": [], "note": "缺少文档标识。"}

        cache_key = f"{kind}:{clean_id}"
        async with self._lock:
            cached = self._detail_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < DETAIL_CACHE_SECONDS:
                return copy.deepcopy(cached[1])

        result: dict[str, Any] = {"status": "empty", "body": "", "sections": [], "note": ""}

        if kind == "eastmoney_announcement":
            datahub = getattr(research, "datahub", None)
            if datahub is None or not hasattr(datahub, "query_system"):
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "公告读取通道未就绪。",
                }
            try:
                res = await datahub.query_system(
                    "discovery",
                    "search_announcements",
                    {"view": "disclosure_body", "article_id": clean_id},
                    refresh=True,
                )
                ds_id = res.get("dataset_id")
                rows: list[dict[str, Any]] = []
                if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                    page = datahub.rows("discovery", ds_id, 0, 5)
                    rows = list(page.get("items") or []) if isinstance(page, dict) else []
                elif isinstance(res.get("sample"), list):
                    rows = list(res["sample"])
                first = rows[0] if rows and isinstance(rows[0], dict) else {}
                content = string(
                    first.get("notice_content") or first.get("content") or first.get("text"),
                    16000,
                ).strip()
                pdf_url = safe_url(first.get("pdf_url") or first.get("attach_url"))
                result = {
                    "status": "ready" if content else "empty",
                    "title": string(first.get("notice_title") or first.get("title"), 240),
                    "body": content,
                    "sections": [],
                    "pdf_url": pdf_url,
                    "note": (
                        "" if content else "该公告未返回纯文本正文，请点击原文链接查看 PDF 原件。"
                    ),
                }
            except Exception as exc:  # noqa: BLE001
                log.warning("research_insights_ann_detail_failed", error_type=type(exc).__name__)
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "公告正文暂时读取失败，请打开原文链接核验。",
                }

        elif kind == "datahub_report":
            datahub = getattr(research, "datahub", None)
            if datahub is None or not hasattr(datahub, "query_system"):
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "研报正文通道未就绪。",
                }
            try:
                res = await datahub.query_system(
                    "discovery",
                    "read_research_report",
                    {"report_id": clean_id},
                    refresh=True,
                )
                ds_id = res.get("dataset_id")
                rows = []
                if isinstance(ds_id, str) and ds_id and hasattr(datahub, "rows"):
                    page = datahub.rows("discovery", ds_id, 0, 5)
                    rows = list(page.get("items") or []) if isinstance(page, dict) else []
                elif isinstance(res.get("sample"), list):
                    rows = list(res["sample"])
                first = rows[0] if rows and isinstance(rows[0], dict) else {}
                content = string(
                    first.get("content")
                    or first.get("markdown")
                    or first.get("summary")
                    or first.get("text"),
                    16000,
                ).strip()
                result = {
                    "status": "ready" if content else "empty",
                    "title": string(first.get("title"), 240),
                    "body": content,
                    "sections": [],
                    "pdf_url": safe_url(first.get("url")),
                    "note": (
                        ""
                        if content
                        else "该研报未返回全文内容，请点击原文链接或带入 Harness 检索。"
                    ),
                }
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "research_insights_dh_report_detail_failed", error_type=type(exc).__name__
                )
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "内资研报全文暂不可读取。",
                }

        elif kind == "golddata_report":
            try:
                payload = await research.discovery.reader(f"/report-records/{clean_id}")
                proc = (
                    payload.get("processing") if isinstance(payload.get("processing"), dict) else {}
                )
                raw_secs = proc.get("sections") if isinstance(proc.get("sections"), list) else []
                sections = []
                for sec in raw_secs[:20]:
                    if not isinstance(sec, dict):
                        continue
                    analysis = sec.get("analysis")
                    text = ""
                    if isinstance(analysis, dict):
                        text = string(analysis.get("summary"), 1200)
                    elif isinstance(analysis, str):
                        text = string(analysis, 1200)
                    else:
                        text = string(sec.get("content") or sec.get("original"), 1200)
                    sections.append(
                        {
                            "title": string(sec.get("title") or sec.get("name"), 160) or "章节",
                            "text": text,
                        }
                    )
                body = string(payload.get("content") or payload.get("summary"), 16000).strip()
                result = {
                    "status": "ready" if (body or sections) else "empty",
                    "title": string(payload.get("title"), 240),
                    "body": body,
                    "sections": sections,
                    "pdf_url": safe_url(payload.get("source_url")),
                    "note": (
                        ""
                        if (body or sections)
                        else "上游研报尚未完成正文解析，可直接带入 Harness 检索相关资料。"
                    ),
                }
            except Exception as exc:  # noqa: BLE001
                log.warning("research_insights_report_detail_failed", error_type=type(exc).__name__)
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "研报详情暂时不可读取。",
                }

        elif kind in {"zhiqiu_report", "zhiqiu_meeting"}:
            datahub = getattr(research, "datahub", None)
            if datahub is None or not hasattr(datahub, "query_system"):
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "知丘正文通道未就绪。",
                }
            try:
                tool = (
                    "read_research_report" if kind == "zhiqiu_report" else "get_earnings_transcript"
                )
                args = (
                    {"source": "zhiqiu", "view": "detail", "report_id": clean_id}
                    if kind == "zhiqiu_report"
                    else {"source": "zhiqiu", "view": "meeting_detail", "report_id": clean_id}
                )
                res = await asyncio.wait_for(
                    datahub.query_system("discovery", tool, args, refresh=False),
                    timeout=18.0,
                )
                if is_quiet_hours_failure(None, res):
                    return {
                        "status": "unavailable",
                        "body": "",
                        "sections": [],
                        "note": "知丘处于夜间静默窗口（22:30–07:30），07:30 后可读取正文。",
                    }
                rows: list[dict[str, Any]] = []
                if isinstance(res.get("rows"), list):
                    rows = [r for r in res["rows"] if isinstance(r, dict)]
                elif (
                    isinstance(res.get("dataset_id"), str)
                    and res["dataset_id"]
                    and hasattr(datahub, "rows")
                ):
                    page = datahub.rows("discovery", res["dataset_id"], 0, 5)
                    rows = list(page.get("items") or []) if isinstance(page, dict) else []
                elif isinstance(res.get("sample"), list):
                    rows = [r for r in res["sample"] if isinstance(r, dict)]
                first = rows[0] if rows else {}
                content = string(
                    first.get("content")
                    or first.get("text")
                    or first.get("markdown")
                    or first.get("summary")
                    or first.get("abstract"),
                    18000,
                ).strip()
                raw_atts = (
                    first.get("attachments") if isinstance(first.get("attachments"), list) else []
                )
                attachments = [
                    {
                        "filename": string(a.get("filename") or a.get("name"), 200),
                        "url": safe_url(a.get("url") or a.get("download_url")),
                        "size_bytes": (
                            a.get("size_bytes") if isinstance(a.get("size_bytes"), int) else None
                        ),
                    }
                    for a in raw_atts[:6]
                    if isinstance(a, dict)
                ]
                pdf_url = next((a["url"] for a in attachments if a.get("url")), None) or safe_url(
                    first.get("pdf_url") or first.get("url")
                )
                raw_speakers = (
                    first.get("speakers") if isinstance(first.get("speakers"), list) else []
                )
                raw_qa = first.get("qa")
                sections: list[dict[str, str]] = []
                for sp in raw_speakers[:12]:
                    if isinstance(sp, dict):
                        sp_name = string(sp.get("speaker") or sp.get("name"), 80)
                        sp_text = string(sp.get("content") or sp.get("text"), 2400)
                        if sp_text:
                            sections.append({"title": sp_name or "发言纪要", "text": sp_text})
                if isinstance(raw_qa, list):
                    for qa in raw_qa[:12]:
                        if isinstance(qa, dict):
                            q_text = string(qa.get("question") or qa.get("q"), 300)
                            a_text = string(qa.get("answer") or qa.get("a"), 2400)
                            if q_text or a_text:
                                sections.append(
                                    {
                                        "title": f"Q：{q_text}" if q_text else "问答记录",
                                        "text": a_text,
                                    }
                                )
                elif isinstance(raw_qa, str) and raw_qa.strip():
                    sections.append({"title": "问答记录", "text": string(raw_qa, 6000)})
                result = {
                    "status": "ready" if (content or sections or attachments) else "empty",
                    "title": string(first.get("title"), 240),
                    "body": content,
                    "sections": sections,
                    "attachments": attachments,
                    "pdf_url": pdf_url,
                    "note": (
                        ""
                        if (content or sections or attachments)
                        else "暂未返回正文，可带入 Harness 检索或稍后重试。"
                    ),
                }
            except Exception as exc:  # noqa: BLE001
                log.warning("research_insights_zhiqiu_detail_failed", error_type=type(exc).__name__)
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "知丘正文暂时不可读取，请稍后重试。",
                }

        elif kind == "local_dossier":
            row = None
            dossier_svc = getattr(research, "dossiers", None)
            if dossier_svc is not None and hasattr(dossier_svc, "get"):
                try:
                    row = dossier_svc.get(clean_id)
                except Exception:  # noqa: BLE001
                    row = None
            if not isinstance(row, dict):
                store = getattr(research, "store", None)
                dossiers = (getattr(store, "data", None) or {}).get("dossiers") or {}
                row = dossiers.get(clean_id) if isinstance(dossiers, dict) else None
            if not isinstance(row, dict):
                return {
                    "status": "empty",
                    "body": "",
                    "sections": [],
                    "note": "未找到该本地研究档案。",
                }
            sections = [
                {
                    "title": f"[{string(rec.get('kind'), 24)}] {string(rec.get('title'), 160)}",
                    "text": string(rec.get("body"), 2000),
                }
                for rec in (row.get("records") or [])[:20]
                if isinstance(rec, dict)
            ]
            result = {
                "status": "ready" if sections else "empty",
                "title": string(row.get("title"), 240),
                "body": "",
                "sections": sections,
                "pdf_url": None,
                "note": "" if sections else "该研究档案暂无结构化观点记录。",
            }

        if result.get("status") == "ready":
            async with self._lock:
                self._detail_cache[cache_key] = (time.monotonic(), result)
                if len(self._detail_cache) > 40:
                    self._detail_cache.pop(next(iter(self._detail_cache)))
        return copy.deepcopy(result)
