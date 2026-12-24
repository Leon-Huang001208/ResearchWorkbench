"""Research Insights aggregator: reports, disclosures, transcripts, and local knowledge docs."""

from __future__ import annotations

import asyncio
import copy
import json
import re
import time
from datetime import UTC, datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

from core.observability import get_logger

from .discovery.news_center import _is_blocked_short_name, _load_active_holdings
from .discovery.opinions import DETAIL_ID_RE, _normalize_opinion, _shanghai_stamp
from .discovery.sources import safe_url, stamp, string
from .hot_insights import is_quiet_hours_failure
from .store import StoreError

log = get_logger(__name__)
CACHE_SECONDS = 90
DETAIL_CACHE_SECONDS = 600
_SHANGHAI_TZ = timezone(timedelta(hours=8))
_LOW_SIGNAL_REPORT_TITLES = {"alpha点评", "alpha晨会", "晨会纪要", "早报"}

_CN_ASSET_RE = re.compile(r"^\d{6}\.(?:SH|SZ|BJ)$", re.IGNORECASE)
_HK_ASSET_RE = re.compile(r"^\d{1,5}\.HK$", re.IGNORECASE)
_US_ASSET_RE = re.compile(r"^[A-Z][A-Z0-9.-]{0,9}\.US$", re.IGNORECASE)
_BARE_CN_RE = re.compile(r"^\d{6}$")
_BARE_US_RE = re.compile(r"^[A-Z]{1,6}$", re.IGNORECASE)
_ATTACH_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
PDF_CACHE_MAX_ITEMS = 8


def _zhiqiu_pdf_preview_url(
    attach_id: str,
    filename: str = "",
    *,
    kind: str = "report",
    download: bool = False,
) -> str:
    base = (
        f"/api/research/discovery/research-docs/pdf/preview?attach_id={quote(attach_id, safe='')}"
    )
    if kind != "report":
        base += f"&kind={quote(kind, safe='')}"
    if filename:
        base += f"&filename={quote(filename[:160], safe='')}"
    if download:
        base += "&download=1"
    return base


_CHANNEL_LABELS: dict[str, str] = {
    "zhiqiu": "知丘",
    "gangtise": "岗底斯",
    "gjresearch": "国金",
    "eastmoney": "东财",
    "golddata": "GoldData",
    "public": "海外公开",
    "huayuan_quant": "金工论文",
    "guosheng_quant": "高频因子",
    "sec_edgar": "SEC EDGAR",
    "fed_ecb": "美联储/欧央行",
    "local": "本地",
}

_SEC_TICKER_CIKS: dict[str, tuple[str, str]] = {
    "NVDA.US": ("0001045810", "NVIDIA"),
    "AAPL.US": ("0000320193", "Apple"),
    "MSFT.US": ("0000789019", "Microsoft"),
    "TSLA.US": ("0001318605", "Tesla"),
    "META.US": ("0001326801", "Meta"),
    "AMZN.US": ("0001018724", "Amazon"),
    "GOOGL.US": ("0001652044", "Alphabet"),
    "BRK.US": ("0001067983", "Berkshire Hathaway"),
    "AMD.US": ("0000002488", "AMD"),
    "AVGO.US": ("0001730168", "Broadcom"),
}

_SEC_KEY_FORMS = frozenset({"10-K", "10-Q", "8-K", "20-F", "6-K", "13F-HR", "DEF 14A"})


def _dedup_title_key(doc: dict[str, Any]) -> str:
    title = re.sub(
        r"[\s\-—–_:：·•【】\[\]()（）《》,，.。!！?？/]+", "", string(doc.get("title"), 160)
    ).casefold()
    day = string(doc.get("published_at"), 10)[:10]
    tab = string(doc.get("tab_key"), 24)
    return f"{tab}:{day}:{title[:48]}" if title else string(doc.get("id"), 120)


def normalize_lookup_asset(raw: str | None) -> str:
    text = string(raw, 40).strip().upper()
    if not text:
        return ""
    if _CN_ASSET_RE.fullmatch(text) or _US_ASSET_RE.fullmatch(text):
        return text
    if _HK_ASSET_RE.fullmatch(text):
        return f"{text[:-3].zfill(5)}.HK"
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
    raw_items = payload.get("items")
    if not isinstance(raw_items, list):
        raw_items = []
    docs: list[dict[str, Any]] = []
    for row in raw_items[:40]:
        if not isinstance(row, dict) or not row.get("id"):
            continue
        rid = string(row.get("id"), 120)
        title = string(row.get("title"), 240).strip() or "未命名研报"
        proc = row.get("processing")
        if not isinstance(proc, dict):
            proc = {}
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
                "source_channel": "golddata",
                "source_label": _CHANNEL_LABELS["golddata"],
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
        codes = row.get("codes")
        if not isinstance(codes, list):
            codes = []
        first_code = codes[0] if codes and isinstance(codes[0], dict) else {}
        sname = string(first_code.get("short_name"), 60) or stock_name_fallback
        columns = row.get("columns")
        if not isinstance(columns, list):
            columns = []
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
                "source_channel": "eastmoney",
                "source_label": _CHANNEL_LABELS["eastmoney"],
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
                "source_channel": "public",
                "source_label": _CHANNEL_LABELS["public"],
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
                "source_channel": "gangtise",
                "source_label": _CHANNEL_LABELS["gangtise"],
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
                "source_channel": "zhiqiu",
                "source_label": _CHANNEL_LABELS["zhiqiu"],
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
                "source_channel": "zhiqiu",
                "source_label": _CHANNEL_LABELS["zhiqiu"],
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


def _normalize_zhiqiu_investors(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        rid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("title"), 240).strip()
        if not rid or not title:
            continue
        attach_id = string(row.get("attach_obj_id") or row.get("attid"), 64).strip()
        has_pdf = bool(attach_id and _ATTACH_ID_RE.fullmatch(attach_id))
        stock_code = normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        org = (
            string(row.get("org") or row.get("broker") or stock_name, 80).strip() or "上市公司调研"
        )
        summary = string(row.get("summary"), 420).strip()
        published = _shanghai_stamp(row.get("published_at"))
        pdf_preview = (
            _zhiqiu_pdf_preview_url(attach_id, f"{title[:48]}.pdf", kind="investor", download=False)
            if has_pdf
            else safe_url(row.get("url"))
        )
        docs.append(
            {
                "id": f"zqinv:{rid}",
                "doc_type": "调研纪要",
                "tab_key": "transcript",
                "source_channel": "zhiqiu",
                "source_label": _CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": org,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": has_pdf,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "调研 PDF" if has_pdf else "调研记录",
                "summary": summary,
                "body_preview": summary,
                "attach_obj_id": attach_id if has_pdf else None,
                "url": pdf_preview,
                "detail_kind": "zhiqiu_investor",
                "detail_id": attach_id if has_pdf else rid,
            }
        )
    return docs


def _normalize_zhiqiu_mornings(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:15]:
        if not isinstance(row, dict):
            continue
        mid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("title"), 240).strip()
        if not mid or not title:
            continue
        published = _shanghai_stamp(row.get("published_at"))
        txt_url = safe_url(row.get("txt_url"))
        docs.append(
            {
                "id": f"zqmorn:{mid}",
                "doc_type": "券商晨会",
                "tab_key": "brief",
                "sub_type": "morning",
                "source_channel": "zhiqiu",
                "source_label": _CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": "券商晨会集萃",
                "stock_code": "",
                "stock_name": "",
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": False,
                "is_watchlist": False,
                "status_label": "晨会集萃",
                "summary": f"{title}，点击原文查看完整晨会纪要或带入 Harness 提炼主线。",
                "body_preview": f"{title}\n\n可点击上方原文链接查看完整晨会内容，或点击「AI 提炼要点」汇总今日券商共识。",
                "url": txt_url,
                "detail_kind": "inline",
                "detail_id": f"zqmorn:{mid}",
            }
        )
    return docs


def _normalize_zhiqiu_comments(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        cid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("title"), 240).strip()
        if not cid or not title:
            continue
        org = string(row.get("org") or row.get("broker"), 80).strip() or "卖方点评"
        summary = string(row.get("summary"), 600).strip()
        stock_code = normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        published = _shanghai_stamp(row.get("published_at"))
        docs.append(
            {
                "id": f"zqcms:{cid}",
                "doc_type": "卖方点评",
                "tab_key": "brief",
                "sub_type": "comment",
                "source_channel": "zhiqiu",
                "source_label": _CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": org,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": False,
                "is_watchlist": False,
                "status_label": "即时点评",
                "summary": summary[:320],
                "body_preview": summary,
                "url": safe_url(row.get("url")),
                "detail_kind": "inline",
                "detail_id": f"zqcms:{cid}",
            }
        )
    return docs


def _normalize_zhiqiu_concept_dailies(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:10]:
        if not isinstance(row, dict):
            continue
        cid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("question") or row.get("title"), 240).strip()
        if not cid or not title:
            continue
        content = string(row.get("content") or row.get("outline"), 4000).strip()
        published = _shanghai_stamp(row.get("published_at"))
        docs.append(
            {
                "id": f"zqcd:{cid}",
                "doc_type": "概念日报",
                "tab_key": "brief",
                "sub_type": "concept_daily",
                "source_channel": "zhiqiu",
                "source_label": _CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": "热门概念深度日报",
                "stock_code": "",
                "stock_name": "",
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "题材日报",
                "summary": content[:300],
                "body_preview": content,
                "url": None,
                "detail_kind": "inline",
                "detail_id": f"zqcd:{cid}",
            }
        )
    return docs


def _normalize_zhiqiu_wechat(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:24]:
        if not isinstance(row, dict):
            continue
        norm = _normalize_opinion(row, "wechat")
        if not norm:
            continue
        raw_id = string(norm.get("detail_id") or norm.get("id"), 120).strip()
        has_detail = bool(norm.get("has_detail") and norm.get("detail_id"))
        stock_code = normalize_lookup_asset(
            string(
                norm.get("stock_code")
                or ((norm.get("asset_codes") or [""])[0] if norm.get("asset_codes") else ""),
                32,
            )
        )
        stock_name = string(norm.get("stock_name"), 60).strip()
        broker = string(norm.get("broker"), 80).strip()
        author = string(norm.get("author"), 80).strip() or "投研公众号"
        industry = string(norm.get("industry"), 40).strip()
        source_text = f"{author} · {industry}" if industry and industry not in author else author
        summary = string(norm.get("summary"), 420).strip()
        docs.append(
            {
                "id": f"zqwx:{raw_id}",
                "doc_type": "投研公众号",
                "tab_key": "wechat",
                "sub_type": "wechat",
                "source_channel": "zhiqiu",
                "source_label": _CHANNEL_LABELS["zhiqiu"],
                "title": norm["title"],
                "source": source_text,
                "broker": broker,
                "industry": industry,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": norm.get("published_at"),
                "pages": None,
                "has_pdf": False,
                "is_deep": False,
                "is_watchlist": False,
                "is_holding": False,
                "status_label": "公众号全文" if has_detail else "投研公众号",
                "summary": summary,
                "body_preview": summary,
                "tags": list(norm.get("tags") or []),
                "url": norm.get("url"),
                "detail_kind": "wechat" if has_detail else "inline",
                "detail_id": str(norm["detail_id"]) if has_detail else f"zqwx:{raw_id}",
            }
        )
    return docs


def _apply_holding_tags(
    docs: list[dict[str, Any]],
    holdings: list[dict[str, str]] | None,
) -> None:
    """Deterministically tag ``is_holding: bool`` on every research doc (zero LLM)."""
    holding_codes: set[str] = set()
    holding_bare_cn: set[str] = set()
    holding_names: set[str] = set()
    for entry in holdings or []:
        if not isinstance(entry, dict):
            continue
        sym = normalize_lookup_asset(str(entry.get("symbol") or entry.get("asset") or ""))
        if not sym:
            sym = string(entry.get("symbol") or entry.get("asset"), 32).strip().upper()
        if sym:
            holding_codes.add(sym)
            bare = sym.split(".", 1)[0]
            if _BARE_CN_RE.fullmatch(bare):
                holding_bare_cn.add(bare)
        name = string(entry.get("name"), 60).strip()
        if name and name.upper() != sym and not _is_blocked_short_name(name):
            holding_names.add(name.casefold())

    for doc in docs:
        if doc.get("is_holding"):
            doc["is_holding"] = True
            continue
        matched = False
        raw_code = string(doc.get("stock_code"), 40).strip().upper()
        norm_code = normalize_lookup_asset(raw_code) or raw_code
        if norm_code and (
            norm_code in holding_codes or norm_code.split(".", 1)[0] in holding_bare_cn
        ):
            matched = True
        if not matched and holding_names:
            sname = string(doc.get("stock_name"), 60).strip().casefold()
            if sname and sname in holding_names:
                matched = True
            else:
                haystack = f"{doc.get('title', '')} {doc.get('summary', '')}".casefold()
                if any(nm in haystack for nm in holding_names):
                    matched = True
        doc["is_holding"] = matched


def _normalize_zhiqiu_announcements(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        aid = string(row.get("doc_id") or row.get("id"), 120).strip()
        title = string(row.get("title"), 240).strip()
        if not aid or not title:
            continue
        stock_code = normalize_lookup_asset(string(row.get("stock_code"), 32))
        stock_name = string(row.get("stock_name"), 60).strip()
        summary = string(row.get("summary"), 420).strip()
        published = _shanghai_stamp(row.get("published_at"))
        docs.append(
            {
                "id": f"zqann:{aid}",
                "doc_type": "公司公告",
                "tab_key": "announcement",
                "source_channel": "zhiqiu",
                "source_label": _CHANNEL_LABELS["zhiqiu"],
                "title": title,
                "source": string(row.get("org") or stock_name, 80) or "交易所公告",
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": any(
                    k in title for k in ("年度报告", "半年度报告", "季度报告", "重大", "重组")
                ),
                "is_watchlist": False,
                "status_label": "知丘公告",
                "summary": summary,
                "body_preview": summary,
                "url": safe_url(row.get("url")),
                "detail_kind": "inline",
                "detail_id": f"zqann:{aid}",
            }
        )
    return docs


def _normalize_gangtise_announcements(
    rows: list[dict[str, Any]], *, asset_fallback: str = ""
) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:20]):
        if not isinstance(row, dict):
            continue
        title = string(row.get("title") or row.get("name"), 240).strip()
        if not title:
            continue
        aid = (
            string(row.get("id") or row.get("announcement_id"), 120).strip()
            or f"{asset_fallback}:{idx}"
        )
        asset = normalize_lookup_asset(string(row.get("asset") or asset_fallback, 32))
        summary = string(
            row.get("summary") or row.get("abstract") or row.get("content"), 420
        ).strip()
        published = stamp(row.get("published_at") or row.get("document_date") or row.get("date"))
        docs.append(
            {
                "id": f"gtann:{aid}",
                "doc_type": "公司公告",
                "tab_key": "announcement",
                "source_channel": "gangtise",
                "source_label": _CHANNEL_LABELS["gangtise"],
                "title": title,
                "source": string(row.get("publisher") or row.get("source"), 100) or "岗底斯公告",
                "stock_code": asset,
                "stock_name": string(row.get("stock_name") or row.get("name"), 60),
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": any(
                    k in title for k in ("年度报告", "半年度报告", "季度报告", "分配", "重大")
                ),
                "is_watchlist": False,
                "status_label": "岗底斯公告",
                "summary": summary,
                "body_preview": summary,
                "url": safe_url(row.get("url")),
                "detail_kind": "inline",
                "detail_id": f"gtann:{aid}",
            }
        )
    return docs


def _normalize_gjresearch_reports(
    rows: list[dict[str, Any]], *, report_source: str = "domestic"
) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:20]):
        if not isinstance(row, dict):
            continue
        low = {str(k).lower(): v for k, v in row.items()}
        rid = string(
            low.get("report_id") or low.get("reportid") or low.get("id") or low.get("doc_id"),
            120,
        ).strip()
        title = string(
            low.get("title") or low.get("report_title") or low.get("headline") or low.get("name"),
            240,
        ).strip()
        if not title:
            continue
        if not rid:
            rid = f"{report_source}:{idx}"
        broker = string(
            low.get("org_name")
            or low.get("orgname")
            or low.get("broker")
            or low.get("institution")
            or low.get("publisher")
            or low.get("source"),
            80,
        ).strip() or ("外资机构" if report_source == "foreign" else "卖方研报")
        stock_code = normalize_lookup_asset(
            string(
                low.get("stock_code")
                or low.get("secu_code")
                or low.get("stkcode")
                or low.get("asset"),
                32,
            )
        )
        stock_name = string(
            low.get("stock_name") or low.get("secu_name") or low.get("stkname"),
            60,
        ).strip()
        summary = string(
            low.get("summary") or low.get("abstract") or low.get("snippet") or low.get("content"),
            420,
        ).strip()
        published = stamp(
            low.get("published_at")
            or low.get("publish_date")
            or low.get("pub_date")
            or low.get("report_date")
            or low.get("date")
        )
        docs.append(
            {
                "id": f"gjrep:{report_source}:{rid}",
                "doc_type": "外资研报" if report_source == "foreign" else "卖方研报",
                "tab_key": "report",
                "source_channel": "gjresearch",
                "source_label": _CHANNEL_LABELS["gjresearch"],
                "title": title,
                "source": broker,
                "stock_code": stock_code,
                "stock_name": stock_name,
                "published_at": published,
                "pages": None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "外资摘要" if report_source == "foreign" else "国金全文",
                "summary": summary,
                "url": safe_url(low.get("url")),
                "detail_kind": "gjresearch_report",
                "detail_id": f"{report_source}:{rid}",
            }
        )
    return docs


def _parse_rss_or_iso_date(raw: Any) -> str:
    text = string(raw, 80).strip()
    if not text:
        return ""
    try:
        dt = parsedate_to_datetime(text)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=UTC)
        return dt.astimezone(UTC).isoformat()
    except Exception:  # noqa: BLE001
        return stamp(text)


def _normalize_huayuan_papers(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:40]:
        if not isinstance(row, dict):
            continue
        pid = string(row.get("paper_id") or row.get("id"), 80).strip()
        title_zh = string(row.get("title_zh"), 240).strip()
        title_en = string(row.get("title"), 240).strip()
        title = title_zh or title_en
        if not pid or not title:
            continue
        authors = string(row.get("authors"), 120).strip()
        journal = string(row.get("journal") or row.get("source_provider"), 80).strip()
        domain = string(row.get("domain") or row.get("primary_category"), 60).strip()
        methodology = string(row.get("methodology"), 60).strip()
        market = string(row.get("market"), 40).strip()
        cites_raw = row.get("citation_count")
        cites = int(cites_raw) if isinstance(cites_raw, (int, float)) and cites_raw > 0 else 0
        meta_parts = [
            title_en if (title_zh and title_en and title_en != title_zh) else "",
            f"作者：{authors}" if authors else "",
            f"领域：{domain}" if domain else "",
            f"方法：{methodology}" if methodology else "",
            f"市场：{market}" if market else "",
            f"引用：{cites} 次" if cites else "",
        ]
        summary = " · ".join(p for p in meta_parts if p)[:420]
        source_label = " · ".join(p for p in (journal or "金工论文库", domain) if p)
        docs.append(
            {
                "id": f"hyqp:{pid}",
                "doc_type": "量化论文",
                "tab_key": "quant",
                "source_channel": "huayuan_quant",
                "source_label": _CHANNEL_LABELS["huayuan_quant"],
                "title": title,
                "source": source_label,
                "stock_code": "",
                "stock_name": "",
                "published_at": stamp(row.get("publication_date")),
                "pages": cites or None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": (
                    methodology
                    if methodology and methodology.lower() != "others"
                    else (domain if domain and domain.lower() != "others" else "金工论文")
                ),
                "summary": summary,
                "url": safe_url(row.get("source_url")),
                "detail_kind": "quant_paper",
                "detail_id": pid,
            }
        )
    return docs


def _normalize_guosheng_reports(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:30]:
        if not isinstance(row, dict):
            continue
        fname = string(row.get("filename"), 240).strip()
        schema_name = string(row.get("schema_name"), 80).strip()
        if not fname:
            continue
        title = re.sub(r"\.pdf$", "", fname, flags=re.IGNORECASE).strip() or fname
        size_b = row.get("size_bytes")
        size_mb = (
            f"{size_b / (1024 * 1024):.1f} MB"
            if isinstance(size_b, (int, float)) and size_b > 0
            else ""
        )
        summary = " · ".join(
            p
            for p in (
                f"因子簇库：{schema_name}" if schema_name else "",
                f"文件：{fname}",
                f"大小：{size_mb}" if size_mb else "",
                "高频因子簇系列量化 PDF 研报。",
            )
            if p
        )
        docs.append(
            {
                "id": f"gsrep:{schema_name}:{fname}",
                "doc_type": "因子研报",
                "tab_key": "quant",
                "source_channel": "guosheng_quant",
                "source_label": _CHANNEL_LABELS["guosheng_quant"],
                "title": title,
                "source": f"高频因子 · {schema_name}" if schema_name else "高频因子",
                "stock_code": "",
                "stock_name": "",
                "published_at": "",
                "pages": None,
                "has_pdf": True,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": size_mb or "因子 PDF",
                "summary": summary,
                "body_preview": summary,
                "url": safe_url(row.get("download_path")),
                "detail_kind": "inline",
                "detail_id": f"{schema_name}:{fname}",
            }
        )
    return docs


def _normalize_sec_edgar_submissions(
    rows: list[dict[str, Any]], *, ticker: str, company_name: str, cik: str
) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    if not rows or not isinstance(rows[0], dict):
        return docs
    payload = rows[0]
    entity_name = string(payload.get("name"), 120).strip() or company_name or ticker
    recent = (payload.get("filings") or {}).get("recent")
    if not isinstance(recent, dict):
        return docs
    forms = recent.get("form")
    if not isinstance(forms, list):
        forms = []
    dates = recent.get("filingDate")
    if not isinstance(dates, list):
        dates = []
    acc_nums = recent.get("accessionNumber")
    if not isinstance(acc_nums, list):
        acc_nums = []
    primary_docs = recent.get("primaryDocument")
    if not isinstance(primary_docs, list):
        primary_docs = []
    descriptions = recent.get("primaryDocDescription")
    if not isinstance(descriptions, list):
        descriptions = []
    report_dates = recent.get("reportDate")
    if not isinstance(report_dates, list):
        report_dates = []
    cik_num = str(int(cik)) if cik.isdigit() else cik.lstrip("0")

    for i, raw_form in enumerate(forms):
        form = string(raw_form, 24).strip().upper()
        if form not in _SEC_KEY_FORMS:
            continue
        fdate = string(dates[i] if i < len(dates) else "", 24).strip()
        rdate = string(report_dates[i] if i < len(report_dates) else "", 24).strip()
        acc = string(acc_nums[i] if i < len(acc_nums) else "", 40).strip()
        pdoc = string(primary_docs[i] if i < len(primary_docs) else "", 160).strip()
        desc = string(descriptions[i] if i < len(descriptions) else "", 160).strip()
        if not acc:
            continue
        acc_clean = acc.replace("-", "")
        sec_url = (
            f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{acc_clean}/{pdoc}"
            if cik_num and acc_clean and pdoc
            else f"https://www.sec.gov/cgi-bin/browse-edgar?action=getcompany&CIK={cik}&type={form}"
        )
        title = f"{entity_name} ({ticker}) · Form {form}" + (
            f" · {desc}" if desc and desc.upper() != form else ""
        )
        summary = " · ".join(
            p
            for p in (
                f"官方申报表：{form}",
                f"申报日期：{fdate}" if fdate else "",
                f"报告期：{rdate}" if rdate else "",
                f"Accession：{acc}",
            )
            if p
        )
        docs.append(
            {
                "id": f"sec:{cik}:{acc}",
                "doc_type": f"SEC {form}",
                "tab_key": "overseas",
                "source_channel": "sec_edgar",
                "source_label": _CHANNEL_LABELS["sec_edgar"],
                "title": title,
                "source": f"SEC EDGAR · {entity_name}",
                "stock_code": ticker,
                "stock_name": company_name or entity_name,
                "published_at": stamp(fdate),
                "pages": None,
                "has_pdf": False,
                "is_deep": form in {"10-K", "10-Q", "20-F", "13F-HR"},
                "is_watchlist": False,
                "status_label": f"Form {form}",
                "summary": summary,
                "body_preview": (
                    f"点击下方官方直链或右上角「原文 ↗」阅读完整 SEC 申报正文：\n\n- [打开 SEC EDGAR 官方申报文件（Form {form}）]({sec_url})"
                ),
                "url": safe_url(sec_url),
                "detail_kind": "inline",
                "detail_id": acc,
            }
        )
        if len(docs) >= 12:
            break
    return docs


def _normalize_sec_edgar_fulltext(rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    docs: list[dict[str, Any]] = []
    for row in rows[:20]:
        if not isinstance(row, dict):
            continue
        src = row.get("_source")
        if not isinstance(src, dict):
            src = row
        form = string(src.get("form") or src.get("root_forms"), 24).strip().upper() or "Filing"
        names = src.get("display_names")
        if not isinstance(names, list):
            names = []
        entity = string(names[0] if names else src.get("entity"), 120).strip() or "SEC Registrant"
        fdate = string(src.get("file_date") or src.get("filing_date"), 24).strip()
        desc = string(src.get("file_description") or src.get("file_type"), 180).strip()
        adsh = string(src.get("adsh") or row.get("_id"), 64).strip()
        ciks = src.get("ciks")
        if not isinstance(ciks, list):
            ciks = []
        cik_raw = string(ciks[0] if ciks else "", 20).strip()
        cik_num = cik_raw.lstrip("0") if cik_raw else ""
        doc_part = ""
        if ":" in adsh:
            adsh_part, doc_part = adsh.split(":", 1)
        else:
            adsh_part = adsh
        acc_clean = adsh_part.replace("-", "")
        sec_url = (
            f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{acc_clean}/{doc_part}"
            if cik_num and acc_clean and doc_part
            else (
                f"https://www.sec.gov/Archives/edgar/data/{cik_num}/{acc_clean}/"
                if cik_num and acc_clean
                else None
            )
        )
        title = f"{entity} · Form {form}" + (f" · {desc}" if desc else "")
        summary = " · ".join(
            p
            for p in (
                f"SEC 全文命中 · Form {form}",
                f"主体：{entity}",
                f"申报日期：{fdate}" if fdate else "",
                f"描述：{desc}" if desc else "",
            )
            if p
        )
        docs.append(
            {
                "id": f"secft:{adsh or fdate}:{len(docs)}",
                "doc_type": f"SEC {form}",
                "tab_key": "overseas",
                "source_channel": "sec_edgar",
                "source_label": _CHANNEL_LABELS["sec_edgar"],
                "title": title,
                "source": f"SEC EDGAR · {entity}",
                "stock_code": "",
                "stock_name": "",
                "published_at": stamp(fdate),
                "pages": None,
                "has_pdf": False,
                "is_deep": form in {"10-K", "10-Q", "20-F", "13F-HR"},
                "is_watchlist": False,
                "status_label": f"Form {form}",
                "summary": summary,
                "body_preview": (
                    f"点击下方官方直链或右上角「原文 ↗」阅读完整 SEC 申报正文：\n\n- [打开 SEC EDGAR 官方申报文件（Form {form}）]({sec_url})"
                    if sec_url
                    else ""
                ),
                "url": safe_url(sec_url),
                "detail_kind": "inline",
                "detail_id": adsh or str(len(docs)),
            }
        )
    return docs


def _normalize_fed_ecb_rss(rows: list[dict[str, Any]], *, feed_key: str) -> list[dict[str, Any]]:
    meta_map = {
        "fed_press_monetary": ("美联储声明", "Federal Reserve · Monetary Policy"),
        "fed_speeches": ("美联储演讲", "Federal Reserve · Speeches"),
        "ecb_press": ("欧央行决议", "European Central Bank · Press"),
    }
    doc_type, source_name = meta_map.get(feed_key, ("央行原文", "Central Bank"))
    docs: list[dict[str, Any]] = []
    for idx, row in enumerate(rows[:15]):
        if not isinstance(row, dict):
            continue
        title = string(row.get("title"), 240).strip()
        if not title:
            continue
        link = safe_url(row.get("link"))
        pub = _parse_rss_or_iso_date(row.get("published_at"))
        raw_sum = re.sub(r"<[^>]+>", " ", string(row.get("summary"), 1600))
        summary = re.sub(r"\s+", " ", raw_sum).strip()[:420]
        docs.append(
            {
                "id": f"cb:{feed_key}:{idx}:{pub[:10]}",
                "doc_type": doc_type,
                "tab_key": "overseas",
                "source_channel": "fed_ecb",
                "source_label": _CHANNEL_LABELS["fed_ecb"],
                "title": title,
                "source": source_name,
                "stock_code": "",
                "stock_name": "",
                "published_at": pub,
                "pages": None,
                "has_pdf": False,
                "is_deep": True,
                "is_watchlist": False,
                "status_label": "央行官方",
                "summary": summary or f"{source_name} 官方发布原文。",
                "body_preview": summary or title,
                "url": link,
                "detail_kind": "inline",
                "detail_id": f"{feed_key}:{idx}",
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
                subject = row.get("subject")
                if not isinstance(subject, dict):
                    subject = {}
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
                        "source_channel": "local",
                        "source_label": _CHANNEL_LABELS["local"],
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
            subject = row.get("subject")
            if not isinstance(subject, dict):
                subject = {}
            records = row.get("records")
            if not isinstance(records, list):
                records = []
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
                    "source_channel": "local",
                    "source_label": _CHANNEL_LABELS["local"],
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
    briefs: list[dict[str, Any]] | None = None,
    wechat: list[dict[str, Any]] | None = None,
    holdings: list[dict[str, str]] | None = None,
    active_tab: str = "all",
    query_text: str = "",
    active_source: str = "all",
    retrieved_at: str | None = None,
) -> dict[str, Any]:
    now_iso = retrieved_at or datetime.now(UTC).isoformat()
    wl_codes = {normalize_lookup_asset(code) or code.upper() for code, _ in watchlist_pairs}
    wl_names = {
        name.casefold()
        for _, name in watchlist_pairs
        if len(name) >= 2 and not _is_blocked_short_name(name)
    }

    raw_docs = [
        *announcements,
        *reports,
        *transcripts,
        *(briefs or []),
        *(wechat or []),
        *local_docs,
    ]

    # Cross-source deduplication: prefer items with PDF / richer summary / ZhiQiu or GJResearch full text
    def _richness_score(doc: dict[str, Any]) -> tuple[int, int, int]:
        return (
            1 if doc.get("has_pdf") else 0,
            1 if doc.get("source_channel") in {"zhiqiu", "gjresearch", "eastmoney"} else 0,
            len(string(doc.get("summary"), 500)),
        )

    dedup_map: dict[str, dict[str, Any]] = {}
    for doc in raw_docs:
        if not doc.get("source_channel"):
            doc["source_channel"] = "local" if doc.get("tab_key") == "local" else "golddata"
        if not doc.get("source_label"):
            doc["source_label"] = _CHANNEL_LABELS.get(str(doc["source_channel"]), "研究源")
        key = _dedup_title_key(doc)
        prev = dedup_map.get(key)
        if prev is None or _richness_score(doc) > _richness_score(prev):
            dedup_map[key] = doc

    all_docs = list(dedup_map.values())
    _apply_holding_tags(all_docs, holdings)
    for doc in all_docs:
        if not doc.get("is_watchlist"):
            raw_code = string(doc.get("stock_code"), 40).upper()
            code = normalize_lookup_asset(raw_code) or raw_code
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

    def _parse_shanghai_date(raw_ts: Any) -> datetime | None:
        text = string(raw_ts, 40).strip()
        if not text:
            return None
        if len(text) == 10 and text[4] == "-" and text[7] == "-":
            try:
                return datetime.strptime(text, "%Y-%m-%d").replace(tzinfo=_SHANGHAI_TZ)
            except ValueError:
                return None
        try:
            iso = text[:-1] + "+00:00" if text.endswith("Z") else text
            dt = datetime.fromisoformat(iso)
            if dt.tzinfo is None:
                dt = dt.replace(tzinfo=_SHANGHAI_TZ)
            return dt.astimezone(_SHANGHAI_TZ)
        except ValueError:
            if len(text) >= 10:
                try:
                    return datetime.strptime(text[:10], "%Y-%m-%d").replace(tzinfo=_SHANGHAI_TZ)
                except ValueError:
                    return None
            return None

    now_sh_dt = _parse_shanghai_date(now_iso) or datetime.now(_SHANGHAI_TZ)
    now_sh_date = now_sh_dt.date()

    def _doc_day_key(doc: dict[str, Any]) -> str:
        dt = _parse_shanghai_date(doc.get("published_at"))
        return dt.date().isoformat() if dt is not None else ""

    def _freshness_tier(doc: dict[str, Any]) -> int:
        dt = _parse_shanghai_date(doc.get("published_at"))
        if dt is None:
            return 0
        age_days = max(0, (now_sh_date - dt.date()).days)
        if age_days <= 14:
            return 2
        if age_days <= 30:
            return 1
        return 0

    def _primary_doc_tier(doc: dict[str, Any]) -> int:
        return (
            1
            if doc.get("tab_key") in {"report", "transcript", "announcement", "quant", "overseas"}
            else 0
        )

    clean_tab = string(active_tab, 32).strip().lower() or "all"
    if clean_tab in {"watchlist", "portfolio"}:
        all_docs.sort(
            key=lambda d: (
                0 if _is_low_signal(d) else 1,
                1 if d.get("is_holding") else 0,
                _doc_day_key(d),
                1 if d.get("is_watchlist") else 0,
                _primary_doc_tier(d),
                string(d.get("published_at"), 32),
            ),
            reverse=True,
        )
    else:
        all_docs.sort(
            key=lambda d: (
                0 if _is_low_signal(d) else 1,
                _doc_day_key(d),
                1 if d.get("is_holding") else 0,
                1 if d.get("is_watchlist") else 0,
                _primary_doc_tier(d),
                string(d.get("published_at"), 32),
            ),
            reverse=True,
        )

    channel_counts: dict[str, int] = {"all": len(all_docs)}
    for ch in _CHANNEL_LABELS:
        cnt = sum(1 for d in all_docs if d.get("source_channel") == ch)
        if cnt > 0:
            channel_counts[ch] = cnt

    clean_source = string(active_source, 32).strip().lower() or "all"
    visible_docs = (
        [d for d in all_docs if d.get("source_channel") == clean_source]
        if clean_source != "all"
        else all_docs
    )

    featured_candidates = sorted(
        visible_docs,
        key=lambda d: (
            0 if _is_low_signal(d) else 1,
            _freshness_tier(d),
            1 if d.get("is_holding") else 0,
            1 if d.get("is_watchlist") else 0,
            1 if d.get("is_deep") else 0,
            _doc_day_key(d),
            _primary_doc_tier(d),
            string(d.get("published_at"), 32),
        ),
        reverse=True,
    )
    featured: list[dict[str, Any]] = []
    stock_counts: dict[str, int] = {}
    ann_count = 0
    for doc in featured_candidates:
        if len(featured) >= 6:
            break
        raw_code = string(doc.get("stock_code"), 40).strip().upper()
        norm_code = normalize_lookup_asset(raw_code) or raw_code
        if norm_code and stock_counts.get(norm_code, 0) >= 2:
            continue
        is_ann = doc.get("tab_key") == "announcement"
        if is_ann and ann_count >= 2:
            continue
        featured.append(doc)
        if norm_code:
            stock_counts[norm_code] = stock_counts.get(norm_code, 0) + 1
        if is_ann:
            ann_count += 1

    counts = {
        "all": len(visible_docs),
        "holding": sum(1 for d in visible_docs if d.get("is_holding")),
        "watchlist": sum(1 for d in visible_docs if d.get("is_watchlist")),
        "portfolio": sum(1 for d in visible_docs if d.get("is_holding") or d.get("is_watchlist")),
        "report": sum(1 for d in visible_docs if d.get("tab_key") == "report"),
        "announcement": sum(1 for d in visible_docs if d.get("tab_key") == "announcement"),
        "transcript": sum(1 for d in visible_docs if d.get("tab_key") == "transcript"),
        "brief": sum(1 for d in visible_docs if d.get("tab_key") == "brief"),
        "wechat": sum(1 for d in visible_docs if d.get("tab_key") == "wechat"),
        "quant": sum(1 for d in visible_docs if d.get("tab_key") == "quant"),
        "overseas": sum(1 for d in visible_docs if d.get("tab_key") == "overseas"),
        "local": sum(1 for d in visible_docs if d.get("tab_key") == "local"),
    }

    return {
        "items": visible_docs,
        "featured": featured,
        "counts": counts,
        "channel_counts": channel_counts,
        "query_text": query_text,
        "active_source": clean_source,
        "sources_status": sources_status,
        "knowledge_status": knowledge_status,
        "holding_assets": [
            {"asset": h["symbol"], "name": h["name"]}
            for h in (holdings or [])[:12]
            if isinstance(h, dict) and h.get("symbol")
        ],
        "watchlist_assets": [{"asset": code, "name": name} for code, name in watchlist_pairs[:12]],
        "retrieved_at": now_iso,
    }


class ResearchInsightsService:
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
        clean_query = string(query, 160).strip()
        norm_asset = normalize_lookup_asset(asset)
        if not norm_asset and clean_query:
            maybe_asset = normalize_lookup_asset(clean_query)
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
            if cached and not refresh and time.monotonic() - cached[0] < CACHE_SECONDS:
                return copy.deepcopy(cached[1])

        active_holdings = _load_active_holdings()
        holding_lookup = {h["symbol"]: h["name"] for h in active_holdings}
        watchlist_pairs = _watchlist_assets(getattr(research, "store", None))
        wl_lookup = dict(watchlist_pairs)
        datahub = getattr(research, "datahub", None)

        cn_targets: list[tuple[str, str, bool]] = []
        if norm_asset and _CN_ASSET_RE.fullmatch(norm_asset):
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
                if _CN_ASSET_RE.fullmatch(code) and code not in seen_cn:
                    seen_cn.add(code)
                    cn_targets.append((code, h["name"], code in wl_lookup))
                if len(cn_targets) >= 3:
                    break
            if len(cn_targets) < 3:
                for code, name in watchlist_pairs:
                    if _CN_ASSET_RE.fullmatch(code) and code not in seen_cn:
                        seen_cn.add(code)
                        cn_targets.append((code, name, True))
                    if len(cn_targets) >= 3:
                        break
            if not cn_targets:
                cn_targets.append(("600519.SH", "贵州茅台", False))

        us_target = norm_asset if norm_asset and _US_ASSET_RE.fullmatch(norm_asset) else ""
        end_d = datetime.now(UTC).date()
        start_29d = (end_d - timedelta(days=29)).isoformat()
        end_iso = end_d.isoformat()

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
                        "research_insights_channel_query_skipped",
                        tool=tool,
                        error_type=type(exc).__name__,
                    )
            return []

        async def _fetch_quant_dedicated() -> dict[str, Any]:
            paper_args: dict[str, Any] = {
                "view": "papers",
                "sort_by": clean_sort,
                "limit": 40,
            }
            if clean_query:
                paper_args["query"] = clean_query

            async def _fetch_gs_reports() -> list[dict[str, Any]]:
                schemas: list[str] = []
                flist = await _query_rows(
                    "search_quant_factors",
                    {"source": "gsdatabase", "limit": 30},
                    timeout=10.0,
                    limit=30,
                )
                for row in flist:
                    sc = string(row.get("schema_name") or row.get("schema"), 64).strip()
                    if sc and sc not in schemas:
                        schemas.append(sc)
                if not schemas:
                    schemas = ["corr_alpha_set1"]
                rep_results = await asyncio.gather(
                    *[
                        _query_rows(
                            "search_quant_papers",
                            {"view": "gs_reports", "schema_name": sc, "limit": 12},
                            timeout=10.0,
                            limit=12,
                        )
                        for sc in schemas[:3]
                    ],
                    return_exceptions=True,
                )
                merged_gs: list[dict[str, Any]] = []
                for out in rep_results:
                    if isinstance(out, list):
                        merged_gs.extend(out)
                docs_gs = _normalize_guosheng_reports(merged_gs)
                if clean_query:
                    ql = clean_query.casefold()
                    docs_gs = [
                        d
                        for d in docs_gs
                        if ql
                        in f"{d.get('title', '')} {d.get('source', '')} {d.get('summary', '')}".casefold()
                    ]
                return docs_gs

            hy_rows, gs_docs = await asyncio.gather(
                _query_rows("search_quant_papers", paper_args, timeout=14.0, limit=40),
                _fetch_gs_reports(),
            )
            hy_docs = _normalize_huayuan_papers(hy_rows)
            all_quant = [*hy_docs, *gs_docs]
            if clean_sort == "citations":
                all_quant.sort(
                    key=lambda d: (d.get("pages") or 0, d.get("published_at") or ""), reverse=True
                )
            else:
                all_quant.sort(
                    key=lambda d: (d.get("published_at") or "", d.get("pages") or 0), reverse=True
                )
            ch_counts: dict[str, int] = {"all": len(all_quant)}
            for ch in ("huayuan_quant", "guosheng_quant"):
                cnt = sum(1 for d in all_quant if d.get("source_channel") == ch)
                if cnt > 0:
                    ch_counts[ch] = cnt
            visible = (
                [d for d in all_quant if d.get("source_channel") == clean_source]
                if clean_source != "all"
                else all_quant
            )
            _apply_holding_tags(visible, active_holdings)
            now_iso = datetime.now(UTC).isoformat()
            return {
                "items": visible,
                "featured": visible[:6],
                "counts": {
                    "all": len(visible),
                    "holding": sum(1 for d in visible if d.get("is_holding")),
                    "watchlist": 0,
                    "portfolio": sum(1 for d in visible if d.get("is_holding")),
                    "report": 0,
                    "announcement": 0,
                    "transcript": 0,
                    "brief": 0,
                    "wechat": 0,
                    "quant": len(visible),
                    "overseas": 0,
                    "local": 0,
                },
                "channel_counts": ch_counts,
                "query_text": clean_query,
                "active_source": clean_source,
                "sources_status": [
                    {
                        "id": "huayuan_quant",
                        "label": "金工论文库",
                        "status": "ready" if hy_docs else "empty",
                        "count": len(hy_docs),
                    },
                    {
                        "id": "guosheng_quant",
                        "label": "高频因子研报",
                        "status": "ready" if gs_docs else "empty",
                        "count": len(gs_docs),
                    },
                ],
                "knowledge_status": {"configured": False, "enabled": False},
                "watchlist_assets": [],
                "retrieved_at": now_iso,
            }

        async def _fetch_overseas_dedicated() -> dict[str, Any]:
            tasks: list[tuple[str, Any]] = []
            # 1. SEC EDGAR: fulltext search when query provided, else company submissions
            if clean_query:
                tasks.append(
                    (
                        "sec_ft",
                        _query_rows(
                            "query_external_dataset",
                            {
                                "source": "ext_sec_edgar",
                                "dataset": "fulltext_search",
                                "arguments_json": {"query": clean_query, "limit": 20},
                            },
                            timeout=14.0,
                            limit=20,
                        ),
                    )
                )
            else:
                sec_targets: list[tuple[str, str, str]] = []
                if us_target and us_target in _SEC_TICKER_CIKS:
                    cik, cname = _SEC_TICKER_CIKS[us_target]
                    sec_targets.append((us_target, cname, cik))
                elif us_target:
                    tasks.append(
                        (
                            "sec_ft",
                            _query_rows(
                                "query_external_dataset",
                                {
                                    "source": "ext_sec_edgar",
                                    "dataset": "fulltext_search",
                                    "arguments_json": {
                                        "query": us_target.removesuffix(".US"),
                                        "limit": 16,
                                    },
                                },
                                timeout=14.0,
                                limit=16,
                            ),
                        )
                    )
                else:
                    for tk in ("NVDA.US", "AAPL.US", "MSFT.US"):
                        cik, cname = _SEC_TICKER_CIKS[tk]
                        sec_targets.append((tk, cname, cik))
                for tk, cname, cik in sec_targets:
                    tasks.append(
                        (
                            f"sec_sub:{tk}:{cname}:{cik}",
                            _query_rows(
                                "query_external_dataset",
                                {
                                    "source": "ext_sec_edgar",
                                    "dataset": "submissions",
                                    "arguments_json": {"asset": cik, "limit": 12},
                                },
                                timeout=14.0,
                                limit=2,
                            ),
                        )
                    )

            # 2. Federal Reserve & ECB official RSS feeds
            if not us_target:
                for feed_key in ("fed_press_monetary", "fed_speeches", "ecb_press"):
                    tasks.append(
                        (
                            f"cb:{feed_key}",
                            _query_rows(
                                "query_external_dataset",
                                {
                                    "source": "ext_fed_text",
                                    "dataset": feed_key,
                                    "arguments_json": {"limit": 12},
                                },
                                timeout=12.0,
                                limit=12,
                            ),
                        )
                    )

            raw_results = await asyncio.gather(*(c for _, c in tasks), return_exceptions=True)
            sec_docs: list[dict[str, Any]] = []
            cb_docs: list[dict[str, Any]] = []
            for (tag, _), rows in zip(tasks, raw_results, strict=False):
                if not isinstance(rows, list) or not rows:
                    continue
                if tag == "sec_ft":
                    sec_docs.extend(_normalize_sec_edgar_fulltext(rows))
                elif tag.startswith("sec_sub:"):
                    _, tk, cname, cik = tag.split(":", 3)
                    sec_docs.extend(
                        _normalize_sec_edgar_submissions(
                            rows, ticker=tk, company_name=cname, cik=cik
                        )
                    )
                elif tag.startswith("cb:"):
                    fkey = tag.split(":", 1)[1]
                    parsed = _normalize_fed_ecb_rss(rows, feed_key=fkey)
                    if clean_query:
                        ql = clean_query.casefold()
                        parsed = [
                            d
                            for d in parsed
                            if ql in f"{d.get('title', '')} {d.get('summary', '')}".casefold()
                        ]
                    cb_docs.extend(parsed)

            all_overseas = [*sec_docs, *cb_docs]
            all_overseas.sort(key=lambda d: d.get("published_at") or "", reverse=True)
            ch_counts: dict[str, int] = {"all": len(all_overseas)}
            for ch in ("sec_edgar", "fed_ecb"):
                cnt = sum(1 for d in all_overseas if d.get("source_channel") == ch)
                if cnt > 0:
                    ch_counts[ch] = cnt
            visible = (
                [d for d in all_overseas if d.get("source_channel") == clean_source]
                if clean_source != "all"
                else all_overseas
            )
            _apply_holding_tags(visible, active_holdings)
            now_iso = datetime.now(UTC).isoformat()
            return {
                "items": visible,
                "featured": visible[:6],
                "counts": {
                    "all": len(visible),
                    "holding": sum(1 for d in visible if d.get("is_holding")),
                    "watchlist": 0,
                    "portfolio": sum(1 for d in visible if d.get("is_holding")),
                    "report": 0,
                    "announcement": 0,
                    "transcript": 0,
                    "brief": 0,
                    "wechat": 0,
                    "quant": 0,
                    "overseas": len(visible),
                    "local": 0,
                },
                "channel_counts": ch_counts,
                "query_text": clean_query,
                "active_source": clean_source,
                "sources_status": [
                    {
                        "id": "sec_edgar",
                        "label": "SEC EDGAR",
                        "status": "ready" if sec_docs else "empty",
                        "count": len(sec_docs),
                    },
                    {
                        "id": "fed_ecb",
                        "label": "美联储/欧央行",
                        "status": "ready" if cb_docs else "empty",
                        "count": len(cb_docs),
                    },
                ],
                "knowledge_status": {"configured": False, "enabled": False},
                "watchlist_assets": [],
                "retrieved_at": now_iso,
            }

        if clean_tab == "quant":
            result = await _fetch_quant_dedicated()
            async with self._lock:
                self._cache[cache_key] = (time.monotonic(), result)
                if len(self._cache) > 28:
                    self._cache.pop(next(iter(self._cache)))
            log.info(
                "research_insights_quant_listed",
                total=result["counts"]["quant"],
                query=clean_query[:40] if clean_query else "",
                sort_by=clean_sort,
            )
            return copy.deepcopy(result)

        if clean_tab == "overseas":
            result = await _fetch_overseas_dedicated()
            async with self._lock:
                self._cache[cache_key] = (time.monotonic(), result)
                if len(self._cache) > 28:
                    self._cache.pop(next(iter(self._cache)))
            log.info(
                "research_insights_overseas_listed",
                total=result["counts"]["overseas"],
                asset=us_target or "default",
                query=clean_query[:40] if clean_query else "",
            )
            return copy.deepcopy(result)

        async def _fetch_zhiqiu_bundle() -> tuple[
            list[dict[str, Any]],
            list[dict[str, Any]],
            list[dict[str, Any]],
            list[dict[str, Any]],
            list[dict[str, Any]],
        ]:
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
                        _query_rows("search_research_reports", rep_args, timeout=14.0, limit=24),
                    )
                )
            else:
                rep_ext_args: dict[str, Any] = {"limit": rep_limit}
                if negative_only:
                    rep_ext_args["negative_only"] = True
                tasks.append(
                    (
                        "rep",
                        _query_rows(
                            "query_external_dataset",
                            {
                                "source": "zhiqiu_reports",
                                "dataset": "report",
                                "arguments_json": rep_ext_args,
                            },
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
                            _query_rows(
                                "get_earnings_transcript", mtg_args, timeout=14.0, limit=14
                            ),
                        )
                    )
                else:
                    tasks.append(
                        (
                            "mtg",
                            _query_rows(
                                "query_external_dataset",
                                {
                                    "source": "zhiqiu_transcript",
                                    "dataset": "meeting",
                                    "arguments_json": {"limit": 14},
                                },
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
                        _query_rows(
                            "query_external_dataset",
                            {
                                "source": "zhiqiu_transcript",
                                "dataset": "investor",
                                "arguments_json": inv_params,
                            },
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
                        _query_rows(
                            "get_intel_feed",
                            {"feed": "zhiqiu_morning", "limit": 14},
                            timeout=12.0,
                            limit=14,
                        ),
                    )
                )
                if clean_tab == "brief":
                    tasks.append(
                        (
                            "concept",
                            _query_rows(
                                "get_intel_feed",
                                {"feed": "zhiqiu_concept_daily", "limit": 8},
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
                        _query_rows(
                            "query_external_dataset",
                            {
                                "source": "zhiqiu_reports",
                                "dataset": "comment",
                                "arguments_json": comment_args,
                            },
                            timeout=12.0,
                            limit=16,
                        ),
                    )
                )
            elif not negative_only and clean_query:
                tasks.append(
                    (
                        "comment",
                        _query_rows(
                            "query_external_dataset",
                            {
                                "source": "zhiqiu_reports",
                                "dataset": "comment",
                                "arguments_json": {"query": clean_query, "limit": 12},
                            },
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
                        _query_rows("search_announcements", ann_args, timeout=12.0, limit=14),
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
                            _query_rows("search_wechat_articles", wx_args, timeout=14.0, limit=24),
                        )
                    )
                else:
                    wx_ext_args: dict[str, Any] = {"limit": 24}
                    if negative_only:
                        wx_ext_args["negative_only"] = True
                    tasks.append(
                        (
                            "wx",
                            _query_rows(
                                "query_external_dataset",
                                {
                                    "source": "zhiqiu_wechat",
                                    "dataset": "news",
                                    "arguments_json": wx_ext_args,
                                },
                                timeout=14.0,
                                limit=24,
                            ),
                        )
                    )
                    if clean_tab == "wechat" and not negative_only:
                        tasks.append(
                            (
                                "wx_focus",
                                _query_rows(
                                    "search_wechat_articles",
                                    {"view": "focus", "limit": 10},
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
                    zq_reports.extend(_normalize_zhiqiu_reports(out))
                elif tag == "mtg":
                    zq_transcripts.extend(_normalize_zhiqiu_meetings(out))
                elif tag == "inv":
                    zq_transcripts.extend(_normalize_zhiqiu_investors(out))
                elif tag == "morning":
                    zq_briefs.extend(_normalize_zhiqiu_mornings(out))
                elif tag == "concept":
                    zq_briefs.extend(_normalize_zhiqiu_concept_dailies(out))
                elif tag == "comment":
                    zq_briefs.extend(_normalize_zhiqiu_comments(out))
                elif tag == "zq_ann":
                    zq_anns.extend(_normalize_zhiqiu_announcements(out))
                elif tag in {"wx", "wx_focus"}:
                    zq_wechat.extend(_normalize_zhiqiu_wechat(out))
            return zq_reports, zq_transcripts, zq_briefs, zq_anns, zq_wechat

        async def _fetch_reports() -> tuple[list[dict[str, Any]], dict[str, Any]]:
            docs: list[dict[str, Any]] = []
            from_cache = False
            # Default feed includes GoldData archive; during keyword search skip unfiltered GoldData noise unless matching
            if not negative_only:
                try:
                    payload = await research.discovery.reader(
                        "/report-records", {"limit": 30, "offset": 0}
                    )
                    gd_docs = _normalize_golddata_reports(payload)
                except Exception as exc:  # noqa: BLE001
                    log.warning("research_insights_reports_failed", error_type=type(exc).__name__)
                    disk_payload = _latest_disk_reports_payload(datahub)
                    gd_docs = _normalize_golddata_reports(disk_payload) if disk_payload else []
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
                        or (
                            a_name
                            and a_name in f"{d.get('title', '')} {d.get('summary', '')}".casefold()
                        )
                    ]
                docs.extend(gd_docs)

            extra_tasks: list[tuple[str, Any]] = []
            # Gangtise domestic reports when A-share asset is targeted
            if (
                not negative_only
                and datahub is not None
                and norm_asset
                and _CN_ASSET_RE.fullmatch(norm_asset)
            ):
                extra_tasks.append(
                    (
                        "gangtise",
                        _query_rows(
                            "search_research_reports",
                            {
                                "source": "gangtise",
                                "asset": norm_asset,
                                "start_date": start_29d,
                                "end_date": end_iso,
                                "limit": 15,
                            },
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
                        _query_rows("search_research_reports", gj_args, timeout=14.0, limit=14),
                    )
                )

            if extra_tasks:
                settled = await asyncio.gather(
                    *(coro for _, coro in extra_tasks), return_exceptions=True
                )
                for (tag, _), out in zip(extra_tasks, settled, strict=False):
                    if not isinstance(out, list):
                        continue
                    if tag == "gangtise":
                        docs.extend(_normalize_datahub_reports(out, asset_fallback=norm_asset))
                    elif tag == "gj_domestic":
                        docs.extend(_normalize_gjresearch_reports(out, report_source="domestic"))

            status = "ready" if docs else ("cached" if from_cache else "unavailable")
            return docs, {
                "id": "reports",
                "label": "卖方研报",
                "status": status,
                "count": len(docs),
            }

        async def _fetch_announcements() -> tuple[list[dict[str, Any]], dict[str, Any]]:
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
                rows = await _query_rows(
                    "search_announcements",
                    {"asset": code, "view": "disclosure_list", "page": 1},
                    timeout=10.0,
                    limit=20,
                )
                return _normalize_eastmoney_announcements(
                    rows, asset=code, stock_name_fallback=name, is_watchlist=is_wl
                )

            ann_tasks: list[Any] = [_one_em(c, n, w) for c, n, w in cn_targets]
            if norm_asset and _CN_ASSET_RE.fullmatch(norm_asset):

                async def _one_gt() -> list[dict[str, Any]]:
                    rows = await _query_rows(
                        "search_announcements",
                        {
                            "view": "gangtise",
                            "asset": norm_asset,
                            "start_date": start_29d,
                            "end_date": end_iso,
                            "limit": 15,
                        },
                        timeout=12.0,
                        limit=15,
                    )
                    return _normalize_gangtise_announcements(rows, asset_fallback=norm_asset)

                ann_tasks.append(_one_gt())

            settled = await asyncio.gather(*ann_tasks, return_exceptions=True)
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
            if (
                not us_target
                or datahub is None
                or not hasattr(datahub, "query_system")
                or negative_only
            ):
                return [], {
                    "id": "transcripts",
                    "label": "调研与纪要",
                    "status": "idle",
                    "count": 0,
                }
            try:
                rows = await _query_rows(
                    "get_earnings_transcript",
                    {"asset": us_target, "source": "public", "limit": 6},
                    timeout=12.0,
                    limit=6,
                )
                docs = _normalize_transcripts(rows, asset=us_target)
                return docs, {
                    "id": "transcripts",
                    "label": "调研与纪要",
                    "status": "ready" if docs else "empty",
                    "count": len(docs),
                }
            except Exception as exc:  # noqa: BLE001
                log.warning("research_insights_transcript_failed", error_type=type(exc).__name__)
                return [], {
                    "id": "transcripts",
                    "label": "调研与纪要",
                    "status": "unavailable",
                    "count": 0,
                }

        (
            (reports, rep_st),
            (anns, ann_st),
            (trns, trn_st),
            (zq_reports, zq_transcripts, zq_briefs, zq_anns, zq_wechat),
        ) = await asyncio.gather(
            _fetch_reports(),
            _fetch_announcements(),
            _fetch_transcripts(),
            _fetch_zhiqiu_bundle(),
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

        local_docs = _collect_local_docs(research)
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

        result = build_research_docs_response(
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
        log.info(
            "research_insights_listed",
            total=result["counts"]["all"],
            asset=norm_asset or "default",
            query=clean_query[:40] if clean_query else "",
            tab=clean_tab,
            source=clean_source,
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
                proc = payload.get("processing")
                if not isinstance(proc, dict):
                    proc = {}
                raw_secs = proc.get("sections")
                if not isinstance(raw_secs, list):
                    raw_secs = []
                sections: list[dict[str, str]] = []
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

        elif kind in {"wechat", "zhiqiu_wechat"}:
            datahub = getattr(research, "datahub", None)
            if not DETAIL_ID_RE.fullmatch(clean_id):
                return {
                    "status": "empty",
                    "body": "",
                    "sections": [],
                    "note": "该公众号条目暂无详情编号，可点击原文链接阅读。",
                }
            if datahub is None or not hasattr(datahub, "query_system"):
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "知丘公众号详情通道未就绪。",
                }
            try:
                res = await asyncio.wait_for(
                    datahub.query_system(
                        "discovery",
                        "search_wechat_articles",
                        {"view": "news_detail", "report_id": clean_id},
                        refresh=False,
                    ),
                    timeout=18.0,
                )
                if is_quiet_hours_failure(None, res):
                    return {
                        "status": "unavailable",
                        "body": "",
                        "sections": [],
                        "note": "知丘处于夜间静默窗口（22:30–07:30），07:30 后可读取公众号全文。",
                    }
                rows = []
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
                    or first.get("summary")
                    or first.get("abstract"),
                    24000,
                ).strip()
                result = {
                    "status": "ready" if content else "empty",
                    "title": string(first.get("title"), 240),
                    "author": string(
                        first.get("org")
                        or first.get("openName")
                        or first.get("broker")
                        or first.get("author"),
                        80,
                    ).strip(),
                    "published_at": _shanghai_stamp(first.get("published_at")),
                    "body": content,
                    "sections": [],
                    "pdf_url": None,
                    "url": safe_url(first.get("url")),
                    "note": (
                        "" if content else "该公众号文章暂未返回纯文本正文，可点击原文链接查看。"
                    ),
                }
            except Exception as exc:  # noqa: BLE001
                if is_quiet_hours_failure(exc):
                    return {
                        "status": "unavailable",
                        "body": "",
                        "sections": [],
                        "note": "知丘处于夜间静默窗口（22:30–07:30），07:30 后可读取公众号全文。",
                    }
                log.warning("research_insights_wechat_detail_failed", error_type=type(exc).__name__)
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "公众号正文暂时不可读取，请稍后重试或点击原文链接查看。",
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
                rows = []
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
                raw_atts = first.get("attachments")
                if not isinstance(raw_atts, list):
                    raw_atts = []
                attachments: list[dict[str, Any]] = []

                def _is_pdf_name(name: str) -> bool:
                    low_name = name.lower().strip()
                    if not low_name or "." not in low_name:
                        return True
                    return low_name.endswith(".pdf")

                for a in raw_atts[:8]:
                    if not isinstance(a, dict):
                        continue
                    fname = string(a.get("filename") or a.get("name"), 200).strip()
                    att_id = string(
                        a.get("attach_obj_id") or a.get("OBJID") or a.get("objId") or a.get("id"),
                        64,
                    ).strip()
                    is_pdf = _is_pdf_name(fname)
                    ext_url = safe_url(a.get("url") or a.get("download_url"))
                    preview_url = ext_url if is_pdf else None
                    download_url = ext_url
                    if is_pdf and not preview_url and att_id and _ATTACH_ID_RE.fullmatch(att_id):
                        preview_url = _zhiqiu_pdf_preview_url(att_id, fname, download=False)
                        download_url = _zhiqiu_pdf_preview_url(att_id, fname, download=True)
                    attachments.append(
                        {
                            "attach_obj_id": att_id or None,
                            "filename": fname,
                            "is_pdf": is_pdf,
                            "url": preview_url,
                            "download_url": download_url,
                            "pages": a.get("pages") if isinstance(a.get("pages"), int) else None,
                            "size_bytes": (
                                a.get("size_bytes")
                                if isinstance(a.get("size_bytes"), int)
                                else None
                            ),
                        }
                    )
                # Put PDF attachments first so preview and attachment list prioritize the main report PDF
                attachments.sort(key=lambda a: (0 if a.get("is_pdf") else 1))
                top_attach_id = string(first.get("attach_obj_id"), 64).strip()
                has_pdf_att = any(a.get("is_pdf") and a.get("attach_obj_id") for a in attachments)
                if (
                    not has_pdf_att
                    and top_attach_id
                    and _ATTACH_ID_RE.fullmatch(top_attach_id)
                    and not any(a.get("attach_obj_id") == top_attach_id for a in attachments)
                ):
                    attachments.insert(
                        0,
                        {
                            "attach_obj_id": top_attach_id,
                            "filename": f"report_{top_attach_id}.pdf",
                            "is_pdf": True,
                            "url": _zhiqiu_pdf_preview_url(top_attach_id, download=False),
                            "download_url": _zhiqiu_pdf_preview_url(top_attach_id, download=True),
                            "pages": None,
                            "size_bytes": None,
                        },
                    )
                pdf_url = next(
                    (a["url"] for a in attachments if a.get("is_pdf") and a.get("url")), None
                ) or safe_url(first.get("pdf_url") or first.get("url"))
                primary_attach_id = next(
                    (
                        a["attach_obj_id"]
                        for a in attachments
                        if a.get("is_pdf") and a.get("attach_obj_id")
                    ),
                    None,
                ) or (
                    top_attach_id
                    if _ATTACH_ID_RE.fullmatch(top_attach_id)
                    and not any(
                        a.get("attach_obj_id") == top_attach_id and not a.get("is_pdf")
                        for a in attachments
                    )
                    else None
                )
                raw_analysts = first.get("analysts")
                if not isinstance(raw_analysts, list):
                    raw_analysts = []
                analysts = [
                    string(a.get("name"), 40).strip()
                    for a in raw_analysts[:6]
                    if isinstance(a, dict) and string(a.get("name"), 40).strip()
                ]
                raw_speakers = first.get("speakers")
                if not isinstance(raw_speakers, list):
                    raw_speakers = []
                raw_qa = first.get("qa")
                sections = []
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
                    "attach_obj_id": primary_attach_id,
                    "analysts": analysts,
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

        elif kind == "gjresearch_report":
            datahub = getattr(research, "datahub", None)
            if datahub is None or not hasattr(datahub, "query_system"):
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "国金研报读取通道未就绪。",
                }
            rep_src = "domestic"
            actual_id = clean_id
            if ":" in clean_id:
                prefix, rest = clean_id.split(":", 1)
                if prefix in {"domestic", "foreign"} and rest:
                    rep_src, actual_id = prefix, rest
            try:
                res = await asyncio.wait_for(
                    datahub.query_system(
                        "discovery",
                        "read_research_report",
                        {
                            "source": "gjresearch",
                            "report_id": actual_id,
                            "report_source": rep_src,
                        },
                        refresh=False,
                    ),
                    timeout=18.0,
                )
                rows = []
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
                    first.get("markdown")
                    or first.get("content")
                    or first.get("text")
                    or first.get("summary")
                    or first.get("abstract"),
                    24000,
                ).strip()
                result = {
                    "status": "ready" if content else "empty",
                    "title": string(first.get("title"), 240),
                    "body": content,
                    "sections": [],
                    "pdf_url": safe_url(first.get("url")),
                    "note": "" if content else "国金研报暂未返回正文，可带入 Harness 检索。",
                }
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "research_insights_gjresearch_detail_failed", error_type=type(exc).__name__
                )
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "国金研报全文暂时不可读取，请稍后重试。",
                }

        elif kind == "zhiqiu_investor":
            has_att = bool(_ATTACH_ID_RE.fullmatch(clean_id))
            preview_url = (
                _zhiqiu_pdf_preview_url(
                    clean_id, f"investor_{clean_id}.pdf", kind="investor", download=False
                )
                if has_att
                else None
            )
            download_url = (
                _zhiqiu_pdf_preview_url(
                    clean_id, f"investor_{clean_id}.pdf", kind="investor", download=True
                )
                if has_att
                else None
            )
            attachments = (
                [
                    {
                        "attach_obj_id": clean_id,
                        "filename": f"investor_{clean_id}.pdf",
                        "url": preview_url,
                        "download_url": download_url,
                        "pages": None,
                        "size_bytes": None,
                    }
                ]
                if has_att
                else []
            )
            result = {
                "status": "ready" if has_att else "empty",
                "title": "",
                "body": "",
                "sections": [],
                "attachments": attachments,
                "attach_obj_id": clean_id if has_att else None,
                "pdf_url": preview_url,
                "note": "" if has_att else "该调研记录暂无可预览 PDF 附件。",
            }

        elif kind == "quant_paper":
            datahub = getattr(research, "datahub", None)
            if datahub is None or not hasattr(datahub, "query_system"):
                return {
                    "status": "empty",
                    "body": "",
                    "sections": [],
                    "note": "量化论文知识图谱通道未就绪，可直接点击原文链接或带入 Harness 研读。",
                }
            try:
                res = await asyncio.wait_for(
                    datahub.query_system(
                        "discovery",
                        "search_quant_papers",
                        {"view": "concepts", "paper_id": clean_id, "limit": 30},
                        refresh=False,
                    ),
                    timeout=12.0,
                )
                rows = []
                if isinstance(res.get("rows"), list):
                    rows = [r for r in res["rows"] if isinstance(r, dict)]
                elif (
                    isinstance(res.get("dataset_id"), str)
                    and res["dataset_id"]
                    and hasattr(datahub, "rows")
                ):
                    page = datahub.rows("discovery", res["dataset_id"], 0, 30)
                    rows = list(page.get("items") or []) if isinstance(page, dict) else []
                elif isinstance(res.get("sample"), list):
                    rows = [r for r in res["sample"] if isinstance(r, dict)]
                grouped: dict[str, list[str]] = {}
                for row in rows:
                    cname = string(row.get("concept_name") or row.get("concept_key"), 120).strip()
                    ctype = string(row.get("concept_type"), 48).strip() or "核心概念"
                    conf = row.get("confidence")
                    if not cname:
                        continue
                    label = (
                        f"{cname}（置信度 {float(conf):.2f}）"
                        if isinstance(conf, (int, float))
                        else cname
                    )
                    grouped.setdefault(ctype, []).append(label)
                sections = [
                    {"title": f"知识图谱 · {ctype}", "text": "、".join(items[:20])}
                    for ctype, items in grouped.items()
                ]
                result = {
                    "status": "ready" if sections else "empty",
                    "title": "",
                    "body": "",
                    "sections": sections,
                    "pdf_url": None,
                    "note": (
                        ""
                        if sections
                        else "该论文暂未抽取图谱概念标签，可点击右上角原文链接查看完整论文，或一键带入 Harness 拆解公式与复现思路。"
                    ),
                }
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "research_insights_quant_paper_detail_failed",
                    paper_id=clean_id,
                    error_type=type(exc).__name__,
                )
                return {
                    "status": "unavailable",
                    "body": "",
                    "sections": [],
                    "note": "暂未能读取论文知识图谱标签，可点击原文链接或带入 Harness 研读。",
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

    async def read_pdf_bytes(self, research: Any, *, attach_id: str, kind: str = "report") -> bytes:
        clean_id = string(attach_id, 64).strip()
        if not clean_id or not _ATTACH_ID_RE.fullmatch(clean_id):
            raise StoreError("研报附件编号无效", "invalid_attach_id", 400)
        clean_kind = "investor" if kind == "investor" else "report"
        pdf_cache_key = f"{clean_kind}:{clean_id}"

        async with self._lock:
            cached = self._pdf_cache.get(pdf_cache_key)
            if cached and time.monotonic() - cached[0] < DETAIL_CACHE_SECONDS:
                return cached[1]

        datahub = getattr(research, "datahub", None)
        snapshots = getattr(datahub, "snapshots", None)
        if (
            datahub is None
            or not hasattr(datahub, "query_system")
            or snapshots is None
            or not hasattr(snapshots, "read_system_raw")
        ):
            raise StoreError("研报 PDF 下载通道未就绪", "pdf_channel_unavailable", 503)

        try:
            if clean_kind == "investor":
                res = await asyncio.wait_for(
                    datahub.query_system(
                        "discovery",
                        "query_external_dataset",
                        {
                            "source": "zhiqiu_transcript",
                            "dataset": "investor_pdf",
                            "arguments_json": {"report_id": clean_id},
                        },
                        refresh=False,
                    ),
                    timeout=25.0,
                )
            else:
                res = await asyncio.wait_for(
                    datahub.query_system(
                        "discovery",
                        "read_research_report",
                        {"source": "zhiqiu", "view": "pdf", "report_id": clean_id},
                        refresh=False,
                    ),
                    timeout=25.0,
                )
        except TimeoutError as exc:
            log.warning("research_insights_pdf_timeout", attach_id=clean_id, kind=clean_kind)
            raise StoreError("原版 PDF 下载超时，请稍后重试", "pdf_download_timeout", 504) from exc
        except StoreError:
            raise
        except Exception as exc:
            log.warning(
                "research_insights_pdf_query_failed",
                attach_id=clean_id,
                kind=clean_kind,
                error_type=type(exc).__name__,
            )
            raise StoreError(
                "原版 PDF 暂时不可读取，请稍后重试", "pdf_download_failed", 502
            ) from exc

        if not isinstance(res, dict) or is_quiet_hours_failure(None, res):
            raise StoreError(
                "知丘处于夜间静默窗口（22:30–07:30），07:30 后可预览原版 PDF",
                "pdf_quiet_hours",
                503,
            )
        if not res.get("data_success"):
            log.warning(
                "research_insights_pdf_data_unsuccessful",
                attach_id=clean_id,
                kind=clean_kind,
                status=res.get("status"),
            )
            raise StoreError("当前账号暂未获取到该 PDF 原件", "pdf_unavailable", 502)

        dataset_id = res.get("dataset_id")
        if not isinstance(dataset_id, str) or not dataset_id:
            raise StoreError("未生成有效的 PDF 缓存快照", "pdf_snapshot_missing", 502)

        try:
            pdf_bytes = snapshots.read_system_raw("discovery", dataset_id, "raw-0001.bin")
        except Exception as exc:
            log.warning(
                "research_insights_pdf_snapshot_read_failed",
                attach_id=clean_id,
                kind=clean_kind,
                dataset_id=dataset_id,
                error_type=type(exc).__name__,
            )
            raise StoreError("PDF 缓存校验读取失败", "pdf_snapshot_unreadable", 502) from exc

        if not pdf_bytes or b"%PDF" not in pdf_bytes[:16]:
            log.warning(
                "research_insights_pdf_magic_invalid",
                attach_id=clean_id,
                kind=clean_kind,
                size_bytes=len(pdf_bytes) if pdf_bytes else 0,
            )
            raise StoreError("返回文件不是有效的 PDF 文档", "pdf_invalid_payload", 502)

        async with self._lock:
            self._pdf_cache[pdf_cache_key] = (time.monotonic(), pdf_bytes)
            if len(self._pdf_cache) > PDF_CACHE_MAX_ITEMS:
                self._pdf_cache.pop(next(iter(self._pdf_cache)))

        log.info(
            "research_insights_pdf_served",
            attach_id=clean_id,
            kind=clean_kind,
            size_bytes=len(pdf_bytes),
        )
        return pdf_bytes

    async def ask_docqa(self, research: Any, *, attach_id: str, question: str) -> dict[str, Any]:
        clean_id = string(attach_id, 64).strip()
        clean_q = string(question, 500).strip()
        if not clean_id or not _ATTACH_ID_RE.fullmatch(clean_id):
            raise StoreError("研报附件编号无效", "invalid_attach_id", 400)
        if not clean_q:
            raise StoreError("请输入要向该研报提问的问题", "docqa_question_required", 400)

        cache_key = f"{clean_id}:{clean_q}"
        async with self._lock:
            cached = self._docqa_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < DETAIL_CACHE_SECONDS:
                return copy.deepcopy(cached[1])

        datahub = getattr(research, "datahub", None)
        if datahub is None or not hasattr(datahub, "query_system"):
            raise StoreError("研报 AI 问答通道未就绪", "docqa_channel_unavailable", 503)

        def _extract_docqa_answer(payload_res: dict[str, Any]) -> str:
            rows: list[dict[str, Any]] = []
            if isinstance(payload_res.get("rows"), list):
                rows = [r for r in payload_res["rows"] if isinstance(r, dict)]
            elif (
                isinstance(payload_res.get("dataset_id"), str)
                and payload_res["dataset_id"]
                and hasattr(datahub, "rows")
            ):
                page = datahub.rows("discovery", payload_res["dataset_id"], 0, 5)
                rows = list(page.get("items") or []) if isinstance(page, dict) else []
            elif isinstance(payload_res.get("sample"), list):
                rows = [r for r in payload_res["sample"] if isinstance(r, dict)]
            first = rows[0] if rows else {}
            return string(
                first.get("answer") or first.get("content") or first.get("text"), 8000
            ).strip()

        answer = ""
        for attempt, force_refresh in enumerate((False, True)):
            try:
                res = await asyncio.wait_for(
                    datahub.query_system(
                        "discovery",
                        "read_research_report",
                        {
                            "source": "zhiqiu",
                            "view": "docqa",
                            "report_id": clean_id,
                            "question": clean_q,
                        },
                        refresh=force_refresh,
                    ),
                    timeout=40.0,
                )
            except TimeoutError as exc:
                log.warning(
                    "research_insights_docqa_timeout", attach_id=clean_id, attempt=attempt + 1
                )
                raise StoreError("研报 AI 问答超时，请稍后重试", "docqa_timeout", 504) from exc
            except StoreError:
                raise
            except Exception as exc:
                log.warning(
                    "research_insights_docqa_failed",
                    attach_id=clean_id,
                    attempt=attempt + 1,
                    error_type=type(exc).__name__,
                )
                raise StoreError("研报 AI 问答调用失败，请稍后重试", "docqa_failed", 502) from exc

            if not isinstance(res, dict) or is_quiet_hours_failure(None, res):
                raise StoreError(
                    "知丘处于夜间静默窗口（22:30–07:30），07:30 后可使用研报问答",
                    "docqa_quiet_hours",
                    503,
                )

            answer = _extract_docqa_answer(res)
            if answer:
                break
            if attempt == 0:
                log.info("research_insights_docqa_empty_retry", attach_id=clean_id)
                await asyncio.sleep(0.5)

        if not answer:
            raise StoreError(
                "上游未返回该研报的问答内容，可改用右侧 AI 提炼要点", "docqa_empty", 502
            )

        payload = {
            "status": "ready",
            "attach_id": clean_id,
            "question": clean_q,
            "answer": answer,
        }
        async with self._lock:
            self._docqa_cache[cache_key] = (time.monotonic(), payload)
            if len(self._docqa_cache) > 32:
                self._docqa_cache.pop(next(iter(self._docqa_cache)))
        log.info("research_insights_docqa_completed", attach_id=clean_id, answer_len=len(answer))
        return copy.deepcopy(payload)

    async def search_charts(
        self,
        research: Any,
        *,
        query: str,
        limit: int = 24,
        refresh: bool = False,
    ) -> dict[str, Any]:
        clean_q = string(query, 120).strip()
        if not clean_q:
            raise StoreError("请输入要检索的研报图表关键词", "chart_query_required", 400)
        safe_limit = max(1, min(int(limit or 24), 48))
        cache_key = f"{clean_q}:{safe_limit}"

        if not refresh:
            async with self._lock:
                cached = self._chart_search_cache.get(cache_key)
                if cached and time.monotonic() - cached[0] < CACHE_SECONDS:
                    return copy.deepcopy(cached[1])

        datahub = getattr(research, "datahub", None)
        if datahub is None or not hasattr(datahub, "query_system"):
            raise StoreError("研报图表检索通道未就绪", "chart_channel_unavailable", 503)

        try:
            res = await asyncio.wait_for(
                datahub.query_system(
                    "discovery",
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_reports",
                        "dataset": "chart",
                        "arguments_json": {"query": clean_q, "limit": safe_limit},
                    },
                    refresh=refresh,
                ),
                timeout=22.0,
            )
        except TimeoutError as exc:
            log.warning("research_insights_chart_search_timeout", query=clean_q)
            raise StoreError("研报图表检索超时，请稍后重试", "chart_search_timeout", 504) from exc
        except StoreError:
            raise
        except Exception as exc:
            log.warning(
                "research_insights_chart_search_failed",
                query=clean_q,
                error_type=type(exc).__name__,
            )
            raise StoreError("研报图表检索失败，请稍后重试", "chart_search_failed", 502) from exc

        now_iso = datetime.now(UTC).isoformat()
        if not isinstance(res, dict) or is_quiet_hours_failure(None, res):
            return {
                "items": [],
                "total": 0,
                "query": clean_q,
                "status": "quiet_hours",
                "note": "知丘处于夜间静默窗口（22:30–07:30），07:30 后可检索研报图表。",
                "retrieved_at": now_iso,
            }

        rows: list[dict[str, Any]] = []
        if isinstance(res.get("rows"), list):
            rows = [r for r in res["rows"] if isinstance(r, dict)]
        elif (
            isinstance(res.get("dataset_id"), str)
            and res["dataset_id"]
            and hasattr(datahub, "rows")
        ):
            page = datahub.rows("discovery", res["dataset_id"], 0, safe_limit)
            rows = list(page.get("items") or []) if isinstance(page, dict) else []
        elif isinstance(res.get("sample"), list):
            rows = [r for r in res["sample"] if isinstance(r, dict)]

        items: list[dict[str, Any]] = []
        seen_pics: set[str] = set()
        for row in rows[:safe_limit]:
            pic_id = string(row.get("pic_id") or row.get("pic"), 64).strip()
            if not pic_id or not _ATTACH_ID_RE.fullmatch(pic_id) or pic_id in seen_pics:
                continue
            seen_pics.add(pic_id)
            src_doc_id = string(row.get("source_doc_id") or row.get("doc_id"), 64).strip()
            if src_doc_id and not _ATTACH_ID_RE.fullmatch(src_doc_id):
                src_doc_id = ""
            title = string(row.get("title"), 240).strip() or f"研报图表 {pic_id}"
            org = string(row.get("org"), 80).strip() or "卖方研报"
            raw_authors = row.get("authors")
            if not isinstance(raw_authors, list):
                raw_authors = []
            authors = [string(a, 40).strip() for a in raw_authors[:5] if string(a, 40).strip()]
            doc_category = string(row.get("doc_category"), 60).strip()
            published_at = stamp(row.get("published_at"))
            preview_url = (
                f"/api/research/discovery/research-charts/image?pic_id={quote(pic_id, safe='')}"
                + (f"&doc_id={quote(src_doc_id, safe='')}" if src_doc_id else "")
            )
            excel_url = (
                f"/api/research/discovery/research-charts/excel?pic_id={quote(pic_id, safe='')}"
                f"&filename={quote(title[:80], safe='')}"
            )
            items.append(
                {
                    "chart_id": string(row.get("chart_id"), 64).strip() or pic_id,
                    "pic_id": pic_id,
                    "source_doc_id": src_doc_id or None,
                    "title": title,
                    "org": org,
                    "authors": authors,
                    "doc_category": doc_category,
                    "published_at": published_at,
                    "preview_url": preview_url,
                    "excel_download_url": excel_url,
                    "source_channel": "zhiqiu",
                    "source_label": _CHANNEL_LABELS["zhiqiu"],
                }
            )

        payload = {
            "items": items,
            "total": len(items),
            "query": clean_q,
            "status": "ready" if items else "empty",
            "note": (
                ""
                if items
                else f"未找到与「{clean_q}」匹配的研报图表，可尝试更通用的行业或指标关键词。"
            ),
            "retrieved_at": now_iso,
        }
        async with self._lock:
            self._chart_search_cache[cache_key] = (time.monotonic(), payload)
            if len(self._chart_search_cache) > 24:
                self._chart_search_cache.pop(next(iter(self._chart_search_cache)))
        log.info("research_insights_chart_search_ok", query=clean_q, count=len(items))
        return copy.deepcopy(payload)

    async def read_chart_image_bytes(
        self, research: Any, *, pic_id: str, doc_id: str = ""
    ) -> tuple[bytes, str]:
        clean_pic = string(pic_id, 64).strip()
        clean_doc = string(doc_id, 64).strip()
        if not clean_pic or not _ATTACH_ID_RE.fullmatch(clean_pic):
            raise StoreError("图表编号无效", "invalid_chart_pic_id", 400)
        if clean_doc and not _ATTACH_ID_RE.fullmatch(clean_doc):
            clean_doc = ""
        cache_key = f"{clean_pic}:{clean_doc}"

        async with self._lock:
            cached = self._chart_image_cache.get(cache_key)
            if cached and time.monotonic() - cached[0] < DETAIL_CACHE_SECONDS:
                return cached[1]

        datahub = getattr(research, "datahub", None)
        snapshots = getattr(datahub, "snapshots", None)
        if (
            datahub is None
            or not hasattr(datahub, "query_system")
            or snapshots is None
            or not hasattr(snapshots, "read_system_raw")
        ):
            raise StoreError("图表图片通道未就绪", "chart_image_channel_unavailable", 503)

        try:
            res = await asyncio.wait_for(
                datahub.query_system(
                    "discovery",
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_reports",
                        "dataset": "chart_image",
                        "arguments_json": {"report_id": clean_pic, "query": clean_doc},
                    },
                    refresh=False,
                ),
                timeout=22.0,
            )
        except TimeoutError as exc:
            log.warning("research_insights_chart_image_timeout", pic_id=clean_pic)
            raise StoreError("图表原图加载超时，请稍后重试", "chart_image_timeout", 504) from exc
        except StoreError:
            raise
        except Exception as exc:
            log.warning(
                "research_insights_chart_image_failed",
                pic_id=clean_pic,
                error_type=type(exc).__name__,
            )
            raise StoreError("图表原图暂时不可读取", "chart_image_failed", 502) from exc

        if not isinstance(res, dict) or is_quiet_hours_failure(None, res):
            raise StoreError("知丘处于夜间静默窗口（22:30–07:30）", "chart_quiet_hours", 503)
        dataset_id = res.get("dataset_id")
        if not res.get("data_success") or not isinstance(dataset_id, str) or not dataset_id:
            raise StoreError("暂未获取到该图表原图", "chart_image_unavailable", 502)

        try:
            img_bytes = snapshots.read_system_raw("discovery", dataset_id, "raw-0001.bin")
        except Exception as exc:
            log.warning(
                "research_insights_chart_image_snapshot_failed",
                pic_id=clean_pic,
                error_type=type(exc).__name__,
            )
            raise StoreError("图表原图缓存校验读取失败", "chart_image_unreadable", 502) from exc

        # Strictly sniff raster image magic bytes; never serve HTML/SVG
        media_type = ""
        if img_bytes.startswith(b"\x89PNG\r\n\x1a\n"):
            media_type = "image/png"
        elif img_bytes.startswith(b"\xff\xd8\xff"):
            media_type = "image/jpeg"
        elif img_bytes.startswith((b"GIF87a", b"GIF89a")):
            media_type = "image/gif"
        elif len(img_bytes) >= 12 and img_bytes[:4] == b"RIFF" and img_bytes[8:12] == b"WEBP":
            media_type = "image/webp"
        if not media_type:
            log.warning(
                "research_insights_chart_image_magic_invalid",
                pic_id=clean_pic,
                size_bytes=len(img_bytes) if img_bytes else 0,
            )
            raise StoreError("返回内容不是有效的图片格式", "chart_image_invalid_payload", 502)

        result_pair = (img_bytes, media_type)
        async with self._lock:
            self._chart_image_cache[cache_key] = (time.monotonic(), result_pair)
            if len(self._chart_image_cache) > 48:
                self._chart_image_cache.pop(next(iter(self._chart_image_cache)))
        return result_pair

    async def read_chart_excel_bytes(self, research: Any, *, pic_id: str) -> tuple[bytes, str, str]:
        clean_pic = string(pic_id, 64).strip()
        if not clean_pic or not _ATTACH_ID_RE.fullmatch(clean_pic):
            raise StoreError("图表编号无效", "invalid_chart_pic_id", 400)

        async with self._lock:
            cached = self._chart_excel_cache.get(clean_pic)
            if cached and time.monotonic() - cached[0] < DETAIL_CACHE_SECONDS:
                return cached[1]

        datahub = getattr(research, "datahub", None)
        snapshots = getattr(datahub, "snapshots", None)
        if (
            datahub is None
            or not hasattr(datahub, "query_system")
            or snapshots is None
            or not hasattr(snapshots, "read_system_raw")
        ):
            raise StoreError("图表 Excel 下载通道未就绪", "chart_excel_channel_unavailable", 503)

        try:
            res = await asyncio.wait_for(
                datahub.query_system(
                    "discovery",
                    "query_external_dataset",
                    {
                        "source": "zhiqiu_reports",
                        "dataset": "chart_excel",
                        "arguments_json": {"report_id": clean_pic},
                    },
                    refresh=False,
                ),
                timeout=22.0,
            )
        except TimeoutError as exc:
            log.warning("research_insights_chart_excel_timeout", pic_id=clean_pic)
            raise StoreError("图表 Excel 下载超时，请稍后重试", "chart_excel_timeout", 504) from exc
        except StoreError as exc:
            if "quiet" in str(getattr(exc, "code", "")).lower():
                raise
            log.warning(
                "research_insights_chart_excel_store_error",
                pic_id=clean_pic,
                code=getattr(exc, "code", ""),
            )
            raise StoreError(
                "该图表暂未提供可下载的原始 Excel 数据表", "chart_excel_unavailable", 404
            ) from exc
        except Exception as exc:
            log.warning(
                "research_insights_chart_excel_failed",
                pic_id=clean_pic,
                error_type=type(exc).__name__,
            )
            raise StoreError(
                "该图表暂未提供可下载的原始 Excel 数据表", "chart_excel_unavailable", 502
            ) from exc

        if not isinstance(res, dict) or is_quiet_hours_failure(None, res):
            raise StoreError("知丘处于夜间静默窗口（22:30–07:30）", "chart_quiet_hours", 503)
        dataset_id = res.get("dataset_id")
        if not res.get("data_success") or not isinstance(dataset_id, str) or not dataset_id:
            raise StoreError("该图表暂未附带原始 Excel 数据表", "chart_excel_unavailable", 404)

        try:
            excel_bytes = snapshots.read_system_raw("discovery", dataset_id, "raw-0001.bin")
        except Exception as exc:
            log.warning(
                "research_insights_chart_excel_snapshot_failed",
                pic_id=clean_pic,
                error_type=type(exc).__name__,
            )
            raise StoreError("图表 Excel 缓存读取失败", "chart_excel_unreadable", 502) from exc

        if not excel_bytes:
            raise StoreError("该图表暂未附带原始 Excel 数据表", "chart_excel_empty", 404)

        head = excel_bytes[:16]
        if head.startswith(b"PK\x03\x04"):
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ext = ".xlsx"
        elif head.startswith(b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"):
            media_type = "application/vnd.ms-excel"
            ext = ".xls"
        else:
            head_low = excel_bytes[:64].lstrip().lower()
            if head_low.startswith((b"<html", b"<!doctype", b"{", b"[")):
                log.warning(
                    "research_insights_chart_excel_non_spreadsheet",
                    pic_id=clean_pic,
                    size_bytes=len(excel_bytes),
                )
                raise StoreError("该图表暂未附带原始 Excel 数据表", "chart_excel_not_found", 404)
            media_type = "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet"
            ext = ".xlsx"

        result_triple = (excel_bytes, media_type, ext)
        async with self._lock:
            self._chart_excel_cache[clean_pic] = (time.monotonic(), result_triple)
            if len(self._chart_excel_cache) > 24:
                self._chart_excel_cache.pop(next(iter(self._chart_excel_cache)))
        log.info(
            "research_insights_chart_excel_served",
            pic_id=clean_pic,
            size_bytes=len(excel_bytes),
            ext=ext,
        )
        return result_triple
