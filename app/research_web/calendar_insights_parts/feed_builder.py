"""Pure CPU-bound feed aggregation & deduplication transform (safe for thread-pool offloading)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

from ..discovery.sources import string
from .normalization import (
    _WEEKDAY_ZH,
    BEIJING_OFFSET,
    _enrich_unified_fields,
    month_grid_bounds,
    week_bounds,
)


def build_calendar_feed_response(
    *,
    all_items: list[dict[str, Any]],
    anchor: date,
    today: date,
    sources_status: list[dict[str, Any]],
    view: str = "week",
    bookmarked_ids: set[str] | None = None,
    retrieved_at: str | None = None,
    delivery_channels: list[dict[str, Any]] | None = None,
) -> dict[str, Any]:
    """Deduplicate, sort, bucket by day, and compute calendar feed response payload."""
    view_mode = "month" if str(view).lower() == "month" else "week"
    monday, sunday = week_bounds(anchor)
    grid_start, grid_end, month_first, month_last = month_grid_bounds(anchor)
    range_start = grid_start if view_mode == "month" else monday
    range_end = grid_end if view_mode == "month" else sunday
    start_iso = range_start.isoformat()
    end_iso = range_end.isoformat()
    today_iso = today.isoformat()
    horizon_iso = (today + timedelta(days=60)).isoformat()
    now_bj = datetime.now(UTC) + BEIJING_OFFSET
    bm_set = bookmarked_ids or set()

    def _quality(it: dict[str, Any]) -> int:
        score = 0
        if it.get("is_custom"):
            score += 100
        if it.get("actual"):
            score += 4
        if it.get("forecast"):
            score += 2
        if it.get("previous"):
            score += 1
        if any("\u4e00" <= ch <= "\u9fff" for ch in str(it.get("title") or "")):
            score += 2
        return score

    enriched = [
        _enrich_unified_fields(dict(it), bookmarked_ids=bm_set, now_bj=now_bj) for it in all_items
    ]
    enriched.sort(key=_quality, reverse=True)

    deduped: list[dict[str, Any]] = []
    seen_keys: set[tuple[str, str, str]] = set()
    for item in enriched:
        norm_title = "".join(ch for ch in str(item.get("title", "")).casefold() if ch.isalnum())[
            :42
        ]
        key = (item.get("date", ""), item.get("category", ""), norm_title)
        if key in seen_keys:
            continue
        seen_keys.add(key)
        deduped.append(item)

    imp_rank = {"high": 0, "medium": 1, "low": 2}
    deduped.sort(
        key=lambda x: (
            x.get("date") or "",
            (
                "00:00"
                if x.get("time_label") in {"全天", "开盘", "早盘"}
                else (x.get("time_label") or "99:99")
            ),
            imp_rank.get(x.get("importance") or "medium", 1),
            x.get("title") or "",
        )
    )

    range_items = [x for x in deduped if start_iso <= (x.get("date") or "") <= end_iso]
    hol_horizon_iso = (today + timedelta(days=90)).isoformat()
    upcoming_holidays = [
        x
        for x in deduped
        if x.get("category") == "holidays" and today_iso <= (x.get("date") or "") <= hol_horizon_iso
    ]

    by_day: dict[str, list[dict[str, Any]]] = {}
    for x in range_items:
        by_day.setdefault(x["date"], []).append(x)

    total_span_days = (range_end - range_start).days + 1
    days: list[dict[str, Any]] = []
    for offset in range(total_span_days):
        d = range_start + timedelta(days=offset)
        d_iso = d.isoformat()
        day_rows = by_day.get(d_iso, [])
        hol_badges = [r.get("holiday_badge") for r in day_rows if r.get("holiday_badge")]
        uniq_hol = list(dict.fromkeys(b for b in hol_badges if b))
        holiday_badge = "/".join(uniq_hol[:2])
        highlights: list[dict[str, str]] = []
        if holiday_badge:
            highlights.append({"label": holiday_badge, "tone": "holiday"})
        for r in day_rows:
            if len(highlights) >= 2:
                break
            if r.get("category") == "holidays":
                continue
            if (
                r.get("is_holding")
                or r.get("is_logic_node")
                or r.get("importance") == "high"
                or r.get("is_watchlist")
                or r.get("is_custom")
            ):
                short = string(r.get("title"), 12)
                tone = (
                    "holding"
                    if r.get("is_holding")
                    else (
                        "watchlist"
                        if r.get("is_watchlist")
                        else ("high" if r.get("importance") == "high" else "event")
                    )
                )
                highlights.append({"label": short, "tone": tone})
        days.append(
            {
                "date": d_iso,
                "day_num": d.day,
                "label": f"{d.month:02d}/{d.day:02d}",
                "weekday": _WEEKDAY_ZH[d.weekday()],
                "in_month": month_first <= d <= month_last,
                "is_today": d_iso == today_iso,
                "total": len(day_rows),
                "high_count": sum(1 for r in day_rows if r.get("importance") == "high"),
                "holding_count": sum(1 for r in day_rows if r.get("is_holding")),
                "watchlist_count": sum(
                    1 for r in day_rows if r.get("is_watchlist") or r.get("bookmarked")
                ),
                "holiday_badge": holiday_badge,
                "highlights": highlights,
            }
        )

    upcoming_holdings: list[dict[str, Any]] = []
    upcoming_others: list[dict[str, Any]] = []
    seen_cd: set[tuple[str, str]] = set()
    for item in deduped:
        d_iso = item.get("date") or ""
        if not (today_iso <= d_iso <= horizon_iso):
            continue
        is_cd_worthy = (
            item.get("is_holding")
            or item.get("is_logic_node")
            or item.get("importance") == "high"
            or item.get("category") == "holidays"
            or item.get("is_watchlist")
            or item.get("is_custom")
        )
        if not is_cd_worthy:
            continue
        cd_key = (d_iso, item.get("category") or "")
        if item.get("category") == "macro" and not item.get("is_holding") and cd_key in seen_cd:
            continue
        seen_cd.add(cd_key)
        try:
            delta = (date.fromisoformat(d_iso) - today).days
        except ValueError:
            delta = 0
        enriched_cd = {**item, "days_until": delta}
        if item.get("is_holding"):
            upcoming_holdings.append(enriched_cd)
        else:
            upcoming_others.append(enriched_cd)
    upcoming_highlights = [*upcoming_holdings[:4], *upcoming_others][:8]

    return {
        "view": view_mode,
        "anchor_date": anchor.isoformat(),
        "today": today_iso,
        "week_start": monday.isoformat(),
        "week_end": sunday.isoformat(),
        "range_start": start_iso,
        "range_end": end_iso,
        "month_label": f"{anchor.year} 年 {anchor.month} 月",
        "days": days,
        "items": range_items,
        "upcoming_holidays": upcoming_holidays,
        "upcoming_highlights": upcoming_highlights,
        "delivery_channels": list(delivery_channels or []),
        "summary": {
            "week_total": len(range_items),
            "week_high": sum(1 for x in range_items if x.get("importance") == "high"),
            "week_holding": sum(1 for x in range_items if x.get("is_holding")),
            "week_watchlist": sum(
                1 for x in range_items if x.get("is_watchlist") or x.get("bookmarked")
            ),
            "total_loaded": len(deduped),
        },
        "sources_status": sources_status,
        "retrieved_at": retrieved_at or datetime.now(UTC).isoformat(),
    }
