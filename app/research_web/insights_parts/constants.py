"""Shared constants, regex patterns, and pure helpers for Research Insights."""

from __future__ import annotations

import re
from datetime import UTC, timedelta, timezone
from email.utils import parsedate_to_datetime
from typing import Any
from urllib.parse import quote

from ..discovery.sources import stamp, string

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
