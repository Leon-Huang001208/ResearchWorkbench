"""Announcement materiality filter and Dragon-Tiger List (LHB) breakdown on RWB DataHub rows."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from core.observability import get_logger

log = get_logger(__name__)

MATERIAL_ANNOUNCEMENT_RULES: dict[str, tuple[str, ...]] = {
    "earnings": ("业绩预告", "业绩快报", "年度报告", "半年度报告", "季度报告"),
    "capital_action": ("回购", "增持", "减持", "定增", "可转债", "并购", "重组"),
    "business_contract": ("重大合同", "中标", "战略合作", "获批", "临床试验"),
    "risk_regulatory": ("问询函", "警示函", "立案", "处罚", "退市风险", "诉讼"),
}


@dataclass(frozen=True)
class AnnouncementFilterResult:
    total: int
    matched: list[dict[str, Any]] = field(default_factory=list)
    by_category: dict[str, int] = field(default_factory=dict)


@dataclass(frozen=True)
class LhbSummary:
    total_rows: int
    total_net_buy: float
    top_buy_seats: list[dict[str, Any]] = field(default_factory=list)
    top_sell_seats: list[dict[str, Any]] = field(default_factory=list)


def filter_important_announcements(
    rows: list[dict[str, Any]],
    *,
    categories: set[str] | None = None,
) -> AnnouncementFilterResult:
    """Filter material corporate disclosures from RWB DataHub announcement rows."""
    active_rules = {
        cat: kws
        for cat, kws in MATERIAL_ANNOUNCEMENT_RULES.items()
        if categories is None or cat in categories
    }
    matched: list[dict[str, Any]] = []
    counts: dict[str, int] = {cat: 0 for cat in active_rules}
    for row in rows:
        title = str(row.get("title") or row.get("TITLE") or row.get("notice_title") or "")
        hits = [cat for cat, kws in active_rules.items() if any(kw in title for kw in kws)]
        if hits:
            for cat in hits:
                counts[cat] += 1
            matched.append({**row, "material_categories": hits})
    log.info("skill_announcements_filtered", total=len(rows), matched=len(matched))
    return AnnouncementFilterResult(total=len(rows), matched=matched, by_category=counts)


def analyze_lhb_rows(rows: list[dict[str, Any]]) -> LhbSummary:
    """Aggregate net buy and top buy/sell seats from RWB DataHub billboard rows."""
    net_total = 0.0
    buys: list[dict[str, Any]] = []
    sells: list[dict[str, Any]] = []
    for row in rows:
        raw_net = row.get("net_buy") or row.get("NET_BUY") or row.get("BILLBOARD_NET_AMT") or 0.0
        try:
            net_val = float(raw_net)
        except (TypeError, ValueError):
            net_val = 0.0
        net_total += net_val
        seat = {
            "seat": str(
                row.get("seat_name") or row.get("OPERATEDEPT_NAME") or row.get("code") or ""
            ),
            "net_buy": net_val,
            "date": str(row.get("trade_date") or row.get("TRADE_DATE") or ""),
        }
        if net_val >= 0:
            buys.append(seat)
        else:
            sells.append(seat)
    buys.sort(key=lambda item: item["net_buy"], reverse=True)
    sells.sort(key=lambda item: item["net_buy"])
    log.info("skill_lhb_analyzed", rows=len(rows), total_net_buy=round(net_total, 2))
    return LhbSummary(
        total_rows=len(rows),
        total_net_buy=round(net_total, 2),
        top_buy_seats=buys[:5],
        top_sell_seats=sells[:5],
    )


def filter_announcements_from_unified_store(
    adapter: Any,
    *,
    symbol: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    as_of: str | None = None,
    categories: set[str] | None = None,
    limit: int = 100,
) -> AnnouncementFilterResult:
    """Read PIT announcements/events from Option-A unified store and filter material notices."""
    rows = adapter.read_announcements_rows(
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
        as_of=as_of,
        limit=limit,
    )
    return filter_important_announcements(rows, categories=categories)


def analyze_lhb_from_unified_store(
    adapter: Any,
    *,
    symbol: str | None = None,
    start_date: str | None = None,
    end_date: str | None = None,
    as_of: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    """Read PIT Dragon-Tiger List rows from Option-A flow_margin_pit and attach wiki context."""
    rows = adapter.read_lhb_rows(
        symbol=symbol,
        start_date=start_date,
        end_date=end_date,
        as_of=as_of,
        limit=limit,
    )
    summary = analyze_lhb_rows(rows)
    wiki_hits = (
        adapter.query_wiki_context(symbol, limit=3, as_of=as_of)
        if symbol and hasattr(adapter, "query_wiki_context")
        else []
    )
    return {
        "symbol": symbol or "ALL",
        "as_of": as_of or "latest",
        "source": "option_a_unified_lake:flow_margin_pit",
        "summary": summary,
        "wiki_context": [
            {"node_id": h.node_id, "title": h.title, "active_era": h.active_era} for h in wiki_hits
        ],
    }
