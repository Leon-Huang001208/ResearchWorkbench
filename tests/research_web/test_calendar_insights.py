"""Unit tests for Page 4 Unified Event & Financial Calendar aggregator."""

from __future__ import annotations

from datetime import date
from types import SimpleNamespace

import pytest

from app.research_web.calendar_insights import (
    CalendarInsightsService,
    build_calendar_feed_response,
    parse_week_anchor,
    week_bounds,
)


def test_week_bounds_and_parse_anchor():
    anchor = parse_week_anchor("2026-12-09", fallback=date(2026, 12, 7))
    assert anchor == date(2026, 12, 9)
    mon, sun = week_bounds(anchor)
    assert mon == date(2026, 12, 7)
    assert sun == date(2026, 12, 13)
    assert parse_week_anchor("bad-date", fallback=date(2026, 12, 7)) == date(2026, 12, 7)


def test_build_calendar_feed_response_counts_dedups_and_upcoming():
    items = [
        {
            "id": "ff:1",
            "date": "2026-12-07",
            "end_date": None,
            "time_label": "21:30",
            "title": "US CPI m/m",
            "category": "macro",
            "category_label": "宏观数据",
            "region": "US",
            "region_label": "美国",
            "currency": "USD",
            "importance": "high",
            "previous": "0.2%",
            "forecast": "0.3%",
            "actual": None,
            "is_watchlist": False,
            "stock_code": "",
            "stock_name": "",
            "source": "Forex Factory",
            "source_url": None,
            "summary": "CPI",
            "event_study_hint": "",
        },
        {
            "id": "ff:1-dup",
            "date": "2026-12-07",
            "end_date": None,
            "time_label": "21:30",
            "title": "US CPI m/m",
            "category": "macro",
            "category_label": "宏观数据",
            "region": "US",
            "region_label": "美国",
            "currency": "USD",
            "importance": "high",
            "previous": "0.2%",
            "forecast": "0.3%",
            "actual": None,
            "is_watchlist": False,
            "stock_code": "",
            "stock_name": "",
            "source": "Forex Factory",
            "source_url": None,
            "summary": "CPI",
            "event_study_hint": "",
        },
        {
            "id": "wl:1",
            "date": "2026-12-08",
            "end_date": None,
            "time_label": "18:00",
            "title": "贵州茅台：分红实施公告",
            "category": "company",
            "category_label": "公司大事",
            "region": "CN",
            "region_label": "中国",
            "currency": "CNY",
            "importance": "high",
            "previous": None,
            "forecast": None,
            "actual": None,
            "is_watchlist": True,
            "stock_code": "600519.SH",
            "stock_name": "贵州茅台",
            "source": "东方财富公告",
            "source_url": None,
            "summary": "分红",
            "event_study_hint": "",
        },
        {
            "id": "off:future",
            "date": "2027-01-26",
            "end_date": "2027-01-27",
            "time_label": "官方日程",
            "title": "美联储 FOMC 议息会议",
            "category": "macro",
            "category_label": "央行/官方日程",
            "region": "US",
            "region_label": "美国",
            "currency": "USD",
            "importance": "high",
            "previous": None,
            "forecast": None,
            "actual": None,
            "is_watchlist": False,
            "stock_code": "",
            "stock_name": "",
            "source": "fed_fomc",
            "source_url": None,
            "summary": "FOMC",
            "event_study_hint": "",
        },
    ]
    out = build_calendar_feed_response(
        all_items=items,
        anchor=date(2026, 12, 7),
        today=date(2026, 12, 7),
        sources_status=[],
        retrieved_at="2026-12-07T12:00:00+00:00",
    )
    assert out["summary"] == {
        "week_total": 2,
        "week_high": 2,
        "week_holding": 0,
        "week_watchlist": 1,
        "total_loaded": 3,
    }
    assert len(out["days"]) == 7
    assert out["days"][0]["is_today"] is True
    assert out["days"][0]["total"] == 1
    assert out["days"][1]["watchlist_count"] == 1
    assert len(out["upcoming_highlights"]) == 3
    assert out["upcoming_highlights"][-1]["days_until"] == 50


@pytest.mark.asyncio
async def test_calendar_insights_service_aggregates_and_caches(monkeypatch):
    from app.research_web import calendar_insights as ci_mod

    async def _empty_source(*args, **kwargs):
        return [], {"id": "stub", "label": "stub", "status": "empty", "count": 0}

    monkeypatch.setattr(ci_mod, "fetch_baidu_calendar", _empty_source)
    monkeypatch.setattr(ci_mod, "fetch_eastmoney_calendar", _empty_source)
    monkeypatch.setattr(ci_mod, "fetch_cls_calendar", _empty_source)
    monkeypatch.setattr(ci_mod, "fetch_public_holidays_cn_us_hk", _empty_source)
    monkeypatch.setattr(ci_mod, "fetch_treasury_auctions", _empty_source)
    monkeypatch.setattr(ci_mod, "curated_major_event_items", list)
    monkeypatch.setattr(ci_mod, "market_mechanics_event_items", lambda *a, **kw: [])
    monkeypatch.setattr(ci_mod, "central_bank_and_china_macro_items", lambda *a, **kw: [])
    monkeypatch.setattr(ci_mod, "_load_active_holding_sets", lambda *a, **kw: (set(), set(), {}))
    monkeypatch.setattr(
        ci_mod,
        "_load_logic_event_window_items",
        lambda *a, **kw: (
            [],
            {"id": "logic_event_windows", "label": "Logic", "status": "empty", "count": 0},
        ),
    )

    call_count = 0

    class FakeDataHub:
        async def query_system(self, scope: str, tool: str, args: dict, *, refresh: bool = False):
            nonlocal call_count
            call_count += 1
            if tool == "get_economic_calendar" and args.get("scope") == "forexfactory":
                assert args.get("start_date") and args.get("end_date")
                return {"data_success": True, "dataset_id": "ds-ff"}
            if tool == "get_economic_calendar" and args.get("source_id") == "fed_fomc":
                return {"data_success": True, "dataset_id": "ds-fomc"}
            if tool == "search_announcements":
                return {"data_success": True, "dataset_id": "ds-wl"}
            return {"data_success": False}

        def rows(self, scope: str, dataset_id: str, offset: int = 0, limit: int = 200):
            if dataset_id == "ds-ff":
                return {
                    "items": [
                        {
                            "date": "2026-12-07",
                            "scheduled_at": "2026-12-07T13:30:00Z",
                            "title": "US Core CPI m/m",
                            "currency": "USD",
                            "impact": "High",
                            "previous": "0.2%",
                            "forecast": "0.3%",
                        }
                    ]
                }
            if dataset_id == "ds-fomc":
                return {
                    "items": [
                        {
                            "occurrence_start": "2026-12-08",
                            "occurrence_end": "2026-12-09",
                            "title": "FOMC meeting",
                        }
                    ]
                }
            if dataset_id == "ds-wl":
                return {
                    "items": [
                        {
                            "art_code": "AN99",
                            "title": "2026年年度报告预告",
                            "codes": [{"short_name": "贵州茅台"}],
                            "columns": [{"column_name": "业绩预告"}],
                            "display_time": "2026-12-07 18:10:00",
                        }
                    ]
                }
            return {"items": []}

    class FakeEventTimeline:
        def timeline(self, **kwargs):
            return {
                "items": [
                    {
                        "id": "ev-sse-1",
                        "payload": {
                            "title": "上交所休市安排 · 元旦",
                            "category": "calendar",
                            "occurrence_start": "2026-12-10",
                            "markets": ["CN"],
                            "admission": "confirmed",
                        },
                    }
                ]
            }

    research = SimpleNamespace(
        datahub=FakeDataHub(),
        event_timeline=FakeEventTimeline(),
        store=SimpleNamespace(
            data={"watchlists": {"w1": {"items": [{"asset": "600519.SH", "name": "贵州茅台"}]}}}
        ),
    )

    svc = CalendarInsightsService()
    res = await svc.get_feed(research, anchor_date="2026-12-07")
    assert res["summary"]["week_total"] == 4
    assert res["summary"]["week_watchlist"] == 1
    assert any(x["time_label"] == "21:30" and x["forecast"] == "0.3%" for x in res["items"])
    assert any(x["category"] == "holidays" for x in res["items"])

    # Re-querying within the same week window reuses cached raw items without hitting DataHub again
    before = call_count
    same_week = await svc.get_feed(research, anchor_date="2026-12-10")
    assert call_count == before
    assert same_week["week_start"] == "2026-12-07"
    # Switching to a different week fetches the new window cleanly
    next_week = await svc.get_feed(research, anchor_date="2026-12-14")
    assert next_week["week_start"] == "2026-12-14"


def test_macro_title_localization_covers_indicators_and_speeches():
    from app.research_web.calendar_insights import _localize_macro_title

    zh, orig = _localize_macro_title("German Final CPI m/m")
    assert zh == "德国 CPI 终值环比"
    assert orig == "German Final CPI m/m"

    zh_speech, orig_speech = _localize_macro_title("FOMC Member Waller Speaks")
    assert zh_speech == "美联储官员 Waller 讲话"
    assert orig_speech == "FOMC Member Waller Speaks"

    zh_already, orig_already = _localize_macro_title("中国 CPI 同比")
    assert zh_already == "中国 CPI 同比"
    assert orig_already is None
