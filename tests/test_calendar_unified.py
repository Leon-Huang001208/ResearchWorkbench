"""Unit tests for unified Financial Calendar aggregation, sources, and user store."""

from __future__ import annotations

from datetime import date
from pathlib import Path
from types import SimpleNamespace

from app.research_web.calendar_insights import build_calendar_feed_response, month_grid_bounds
from app.research_web.calendar_sources import (
    CalendarUserStore,
    _classify_cls_event,
    _normalize_baidu_earnings,
    _normalize_baidu_economic,
    compute_surprise_direction,
    curated_major_event_items,
)


def test_compute_surprise_direction():
    assert compute_surprise_direction("3.3%", "3.1%", "3.2%") == "up"
    assert compute_surprise_direction("0.4%", "0.5%", "0.3%") == "down"
    assert compute_surprise_direction("2.65%", "2.65%", "2.40%") == "flat"
    assert compute_surprise_direction(None, "3.1%", "3.2%") == "pending"
    assert compute_surprise_direction("—", "3.1%", "3.2%") == "pending"


def test_normalize_baidu_economic_and_earnings():
    eco_raw = [
        {
            "date": "2026-12-11",
            "list": [
                {
                    "date": "2026-12-11",
                    "time": "21:30",
                    "title": "美国11月核心CPI年率",
                    "star": "3",
                    "formerVal": "3.2%",
                    "indicateVal": "3.1%",
                    "pubVal": "3.3%",
                },
                {
                    "date": "2026-12-11",
                    "time": "08:00",
                    "title": "印尼11月零售销售",
                    "star": "1",
                    "formerVal": "2%",
                    "indicateVal": "",
                    "pubVal": "",
                },
            ],
        }
    ]
    eco = _normalize_baidu_economic(eco_raw)
    assert len(eco) == 1
    assert eco[0]["region"] == "US"
    assert eco[0]["importance"] == "high"
    assert eco[0]["surprise_direction"] == "up"
    assert eco[0]["actual"] == "3.3%"

    earn_raw = [
        {
            "date": "2026-12-10",
            "list": [
                {
                    "code": "SNPS",
                    "name": "新思科技",
                    "capitalization": "85000000000",
                    "reportType": "美东时间盘后发布2026年四季报",
                }
            ],
        }
    ]
    earn = _normalize_baidu_earnings(earn_raw, market="us", full_wl={"SNPS"}, bare_wl={"SNPS"})
    assert len(earn) == 1
    assert earn[0]["is_watchlist"] is True
    assert earn[0]["sub_category"] == "财报"
    assert earn[0]["stock_code"] == "SNPS"


def test_classify_cls_event():
    assert _classify_cls_event("深交所对创业板指样本股实施定期调整")[0] == "指数调样"
    assert _classify_cls_event("2026国际足联世界杯开幕战")[0] == "赛事活动"
    assert _classify_cls_event("2026中国国际旅游交易会将于海口举办")[0] == "产业大会"
    assert _classify_cls_event("国务院新闻办政策例行吹风会")[0] == "政策会议"


def test_build_calendar_feed_week_and_month_views():
    items = [
        {
            "id": "m1",
            "date": "2026-12-11",
            "end_date": None,
            "time_label": "21:30",
            "title": "美国11月核心CPI年率",
            "category": "macro",
            "category_label": "宏观",
            "region": "US",
            "region_label": "美国",
            "currency": "USD",
            "importance": "high",
            "previous": "3.2%",
            "forecast": "3.1%",
            "actual": "3.3%",
            "is_watchlist": False,
            "stock_code": "",
            "stock_name": "",
            "source": "百度股市通",
            "source_url": None,
            "summary": "",
            "event_study_hint": "",
        },
        {
            "id": "h1",
            "date": "2026-12-25",
            "end_date": None,
            "time_label": "全天",
            "title": "香港交易所 · 圣诞节休市一日",
            "category": "holidays",
            "category_label": "休市",
            "holiday_badge": "港休",
            "region": "HK",
            "region_label": "香港",
            "currency": "",
            "importance": "high",
            "previous": None,
            "forecast": None,
            "actual": None,
            "is_watchlist": False,
            "stock_code": "",
            "stock_name": "",
            "source": "财联社休市",
            "source_url": None,
            "summary": "",
            "event_study_hint": "",
        },
        *curated_major_event_items(),
    ]

    week_resp = build_calendar_feed_response(
        all_items=items,
        anchor=date(2026, 12, 12),
        today=date(2026, 12, 12),
        view="week",
        bookmarked_ids={"m1"},
        sources_status=[],
    )
    assert week_resp["view"] == "week"
    assert len(week_resp["days"]) == 7
    assert any(it["id"] == "m1" and it["bookmarked"] is True for it in week_resp["items"])
    assert any(it["id"] == "h1" for it in week_resp["upcoming_holidays"])
    assert any(it["id"] == "h1" for it in week_resp["upcoming_highlights"])

    grid_start, grid_end, _, _ = month_grid_bounds(date(2026, 12, 12))
    assert grid_start.weekday() == 0
    assert grid_end.weekday() == 6
    month_resp = build_calendar_feed_response(
        all_items=items,
        anchor=date(2026, 12, 12),
        today=date(2026, 12, 12),
        view="month",
        sources_status=[],
    )
    assert month_resp["view"] == "month"
    assert len(month_resp["days"]) in {35, 42}
    dec25 = next(d for d in month_resp["days"] if d["date"] == "2026-12-25")
    assert dec25["holiday_badge"] == "港休"
    assert dec25["in_month"] is True


def test_calendar_user_store_bookmarks_and_custom_events(tmp_path: Path):
    research = SimpleNamespace(store=SimpleNamespace(data_dir=tmp_path))
    user_store = CalendarUserStore()

    res_on = user_store.toggle_bookmark(
        research, item_id="m1", snapshot={"title": "CPI", "date": "2026-12-11"}
    )
    assert res_on["bookmarked"] is True
    bm_ids, custom = user_store.read_state(research)
    assert "m1" in bm_ids
    assert custom == []

    created = user_store.add_custom_event(
        research,
        title="持仓公司电话会",
        date_iso="2026-12-16",
        category="events",
        stock_code="300750.sz",
    )
    assert created["is_custom"] is True
    assert created["stock_code"] == "300750.SZ"
    assert created["bookmarked"] is True

    bm_ids2, custom2 = user_store.read_state(research)
    assert created["id"] in bm_ids2
    assert len(custom2) == 1

    deleted = user_store.delete_custom_event(research, event_id=created["id"])
    assert deleted["deleted"] is True
    bm_ids3, custom3 = user_store.read_state(research)
    assert created["id"] not in bm_ids3
    assert custom3 == []

    res_off = user_store.toggle_bookmark(research, item_id="m1")
    assert res_off["bookmarked"] is False


def test_calendar_fetch_routes_through_datahub_facade_and_blocks_non_primary_tenant(
    monkeypatch,
):
    import pytest

    from app.research_web.calendar_sources import _fetch_json_sync

    monkeypatch.setenv("RWB_TENANT_MODE", "1")
    monkeypatch.setenv("RWB_TENANT_PRIMARY", "0")
    with pytest.raises(
        PermissionError, match="calendar_external_fetch_denied_in_non_primary_tenant"
    ):
        _fetch_json_sync("https://finance.pae.baidu.com/api/financecalendar")

    monkeypatch.delenv("RWB_TENANT_MODE", raising=False)
    monkeypatch.delenv("RWB_TENANT_PRIMARY", raising=False)
    with pytest.raises(ValueError, match="calendar_host_not_allowed"):
        _fetch_json_sync("https://evil.example.com/calendar")
