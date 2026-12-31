"""US Treasury upcoming securities auctions calendar fetcher and normalizer."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

from ..discovery.sources import string
from ._facade import _facade


def _format_treasury_term_zh(term: str, sec_type: str) -> str:
    clean = term.strip()
    m = re.match(r"^(\d+)-Year$", clean, re.IGNORECASE)
    if m:
        return f"{m.group(1)}年期"
    m = re.match(r"^(\d+)-Week$", clean, re.IGNORECASE)
    if m:
        return f"{m.group(1)}周"
    m = re.match(r"^(\d+)-Day$", clean, re.IGNORECASE)
    if m:
        return f"{m.group(1)}天"
    return clean or sec_type


def _format_usd_offering(raw_amount: Any) -> str:
    try:
        amt = float(str(raw_amount).replace(",", "").strip())
    except (TypeError, ValueError):
        return ""
    if amt <= 0:
        return ""
    billions = amt / 1e9
    if billions >= 1.0:
        return f"${billions:.0f}B" if billions >= 10 else f"${billions:.1f}B"
    return f"${amt / 1e6:.0f}M"


def _normalize_treasury_auctions(raw: Any) -> list[dict[str, Any]]:
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for row in raw[:40]:
        if not isinstance(row, dict):
            continue
        sec_type = string(row.get("securityType"), 32).strip()
        term = string(row.get("securityTerm"), 32).strip()
        cusip = string(row.get("cusip"), 32).strip()
        raw_date = string(
            row.get("auctionDate") or row.get("issueDate") or row.get("announcementDate"), 24
        ).strip()
        day_iso = raw_date[:10]
        if len(day_iso) != 10 or not sec_type:
            continue
        dedup = f"{day_iso}:{sec_type}:{term}:{cusip}"
        if dedup in seen:
            continue
        seen.add(dedup)
        term_zh = _format_treasury_term_zh(term, sec_type)
        type_zh = {
            "Note": "中期国债",
            "Bond": "长期国债",
            "Bill": "短期国库券",
            "TIPS": "通胀保值债(TIPS)",
            "FRN": "浮息国债(FRN)",
        }.get(sec_type, sec_type)
        offering = _format_usd_offering(row.get("offeringAmount"))
        date_kind = "拍卖" if row.get("auctionDate") else "发行结算"
        is_long_tenor = sec_type in {"Note", "Bond", "TIPS"}
        out.append(
            {
                "id": f"treasury:{day_iso}:{cusip or term}",
                "date": day_iso,
                "end_date": None,
                "time_label": "美债发行",
                "title": f"美国财政部 {term_zh}{type_zh}{date_kind}"
                + (f"（规模 {offering}）" if offering else ""),
                "original_title": f"US Treasury {term} {sec_type} ({cusip})" if cusip else None,
                "category": "macro",
                "category_label": "宏观",
                "sub_category": "央行与流动性",
                "kind_badge": "美债拍卖",
                "region": "US",
                "region_label": "美国",
                "currency": "USD",
                "importance": "high" if is_long_tenor else "medium",
                "previous": None,
                "forecast": offering or None,
                "actual": None,
                "surprise_direction": "pending",
                "metric_primary": offering or f"{term_zh}{sec_type}",
                "metric_secondary": f"美债{date_kind}",
                "is_watchlist": False,
                "stock_code": "",
                "stock_name": "",
                "sector_tag": "美债流动性",
                "source": "美国财政部 TreasuryDirect",
                "source_url": "https://www.treasurydirect.gov/auctions/upcoming/",
                "summary": (
                    f"CUSIP {cusip or '—'} · {term} {sec_type}"
                    + (f" · 计划发行规模 {offering}" if offering else "")
                    + (
                        f" · 结算日 {string(row.get('issueDate'), 10)}"
                        if row.get("issueDate")
                        else ""
                    )
                    + "。"
                ),
                "event_study_hint": "中长期美债（2Y/5Y/7Y/10Y/30Y）投标倍数与尾部利差直接牵动美债收益率与美元流动性。",
            }
        )
    return out


async def fetch_treasury_auctions(
    cache_dir: Path,
    *,
    refresh: bool = False,
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    """Fetch upcoming US Treasury securities auctions from registered ext_treasury/upcoming."""
    fac = _facade()
    url = "https://www.treasurydirect.gov/TA_WS/securities/upcoming?format=json"
    raw, status = await fac._cached_fetch(
        cache_dir,
        "treasury_upcoming",
        lambda: fac._fetch_json_sync(url),
        ttl_s=1800,
        refresh=refresh,
    )
    items = fac._normalize_treasury_auctions(raw)
    return items, {
        "id": "treasury_auctions",
        "label": "美国财政部发债日历",
        "status": status if items else ("empty" if status in {"ready", "cached"} else status),
        "count": len(items),
    }
