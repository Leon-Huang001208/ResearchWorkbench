"""Offline ASGI retirement and fixed-source DataHub financial-calendar contracts."""

import asyncio
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI
from pydantic import ValidationError

from app.research_web.datahub import DataHub
from app.research_web.datahub.contracts import BusinessQuery
from app.research_web.datahub.providers_event_sources import fetch as event_fetch
from app.research_web.event_timeline import sources
from app.research_web.market_financial_calendar import (
    FinancialCalendarQuery,
    MarketFinancialCalendar,
)
from app.research_web.market_routes import router
from app.research_web.market_service import MarketError
from app.research_web.store import Store
from tests.research_web.test_event_api import event_api as _shared_event_api
from tests.research_web.test_event_timeline import BLS_HTML, FED_ACTUAL_ROW

event_api = _shared_event_api

PATH = "/api/research/market/financial-calendar"
DAY = {"start": "2026-01-13", "end": "2026-01-13"}


def _hub_with_schedule(tmp_path, handler):
    return DataHub(Store(tmp_path / "hub"), transport=httpx.MockTransport(handler))


async def test_legacy_calendar_route_retired_and_query_rejects_invalid_inputs():
    app = FastAPI()
    app.state.research = SimpleNamespace(market_financial_calendar=MarketFinancialCalendar())
    app.include_router(router)
    async with httpx.AsyncClient(
        transport=httpx.ASGITransport(app=app), base_url="http://test"
    ) as http:
        assert (await http.get(PATH, params={"view": "summary", **DAY})).status_code == 404

    invalid = (
        {"view": "summary", **DAY, "end": "2026-02-13"},
        {"view": "summary", **DAY, "end": "2026-01-12"},
        {"view": "summary", **DAY, "start": "2026-1-13"},
        {"view": "events", **DAY},
        {"view": "events", **DAY, "category": "economic", "source": "custom"},
        {"view": "events", **DAY, "category": "economic", "page": 1},
        {"view": "events", **DAY, "category": "ipo", "subtype": "notify_divide"},
        {"view": "events", **DAY, "category": "inst", "holding_type": "bogus"},
    )
    for params in invalid:
        with pytest.raises(ValidationError):
            FinancialCalendarQuery.model_validate(params)


async def test_disconnected_views_are_explicit_and_do_not_collect():
    async def unexpected(_source):
        raise AssertionError("disconnected views must never collect")

    service = MarketFinancialCalendar(fetcher=unexpected)
    for category in ("ipo", "notify", "report", "inst"):
        body = await service.read(FinancialCalendarQuery(view="events", category=category, **DAY))
        assert body == {
            "snapshot_id": None,
            "days": [
                {
                    "date": "2026-01-13",
                    "items": [],
                    "total": None,
                    "has_more": False,
                    "status": "not_connected",
                }
            ],
            "sources": [],
        }
    await service.close()


async def test_official_sources_project_date_precision_and_observed_counts(tmp_path):
    seen = []

    def handler(request):
        url = str(request.url)
        for sid in ("fed_fomc", "bls_cpi", "bls_jobs"):
            if url == sources.endpoint(sid):
                seen.append(sid)
                return httpx.Response(
                    200,
                    content=FED_ACTUAL_ROW if sid == "fed_fomc" else BLS_HTML,
                    request=request,
                )
        raise AssertionError(f"unexpected url: {url}")

    service = MarketFinancialCalendar(datahub=_hub_with_schedule(tmp_path, handler))
    try:
        summary = await service.read(
            FinancialCalendarQuery(view="summary", start="2026-01-13", end="2026-01-28")
        )
        days = {row["date"]: row for row in summary["days"]}
        assert days["2026-01-13"]["counts"] == {
            "economic": 2,
            "ipo": None,
            "notify": None,
            "report": None,
        }
        assert days["2026-01-14"]["status"] == "partial"
        assert days["2026-01-14"]["counts"]["economic"] is None
        assert days["2026-01-27"]["counts"]["economic"] == 1
        assert days["2026-01-28"]["counts"]["economic"] is None

        detail = await service.read(
            FinancialCalendarQuery(
                view="events",
                category="economic",
                market="hk",
                start="2026-01-27",
                end="2026-01-27",
            )
        )
        item = detail["days"][0]["items"][0]
        assert item["title"] == "FOMC meeting"
        assert item["date"] == "2026-01-27"
        assert item["end_date"] == "2026-01-28"
        assert item["date_precision"] == "day"
        assert item["source_id"] == "fed_fomc"
        assert item["source_url"] == sources.endpoint("fed_fomc")
        assert item["observed_at"]
        assert not ({"time", "actual", "forecast", "previous", "evidence_refs"} & set(item))
        assert sorted(seen) == ["bls_cpi", "bls_jobs", "fed_fomc"]
    finally:
        await service.close()


async def test_failed_sources_are_unavailable_or_stale_without_losing_prior_capture(tmp_path):
    state = {"clock": 0, "fail_all": False}

    def handler(request):
        url = str(request.url)
        if state["fail_all"] or url != sources.endpoint("bls_cpi"):
            raise httpx.ConnectError("private /opt/vendor/path", request=request)
        return httpx.Response(200, content=BLS_HTML, request=request)

    service = MarketFinancialCalendar(
        datahub=_hub_with_schedule(tmp_path, handler),
        clock=lambda: state["clock"],
    )
    query = FinancialCalendarQuery(view="events", category="economic", **DAY)
    try:
        first = await service.read(query)
        assert first["days"][0]["status"] == "partial"
        assert first["days"][0]["total"] == 1
        status = {row["id"]: row["status"] for row in first["sources"]}
        assert status == {
            "fed_fomc": "unavailable",
            "bls_cpi": "partial",
            "bls_jobs": "unavailable",
        }

        state.update(clock=10_000, fail_all=True)
        stale = await service.read(query)
        assert stale["days"][0]["status"] == "stale"
        assert stale["days"][0]["items"] == first["days"][0]["items"]
        assert "/opt/vendor/path" not in str(stale)
    finally:
        await service.close()

    other = MarketFinancialCalendar(datahub=_hub_with_schedule(tmp_path / "other", handler))
    try:
        unavailable = await other.read(query)
        assert unavailable["days"][0]["status"] == "unavailable"
        assert unavailable["days"][0]["total"] is None
        assert unavailable["snapshot_id"] is None
    finally:
        await other.close()


async def test_event_pagination_uses_immutable_same_scope_same_account_capture():
    from app.research_web.datahub.providers_market_calendar import (
        CalendarCapture,
        CalendarEvent,
    )

    state = {"clock": 0, "label": "initial"}

    async def fetch(source):
        rows = (
            tuple(
                CalendarEvent(f"{state['label']}-{i:02d}", "2026-01-13", f"Release {i:02d}", None)
                for i in range(21)
            )
            if source == "bls_cpi"
            else ()
        )
        return CalendarCapture(source, "2026-01-13T01:00:00+00:00", rows)

    service = MarketFinancialCalendar(fetcher=fetch, clock=lambda: state["clock"])
    other = MarketFinancialCalendar(fetcher=fetch, clock=lambda: state["clock"])
    try:
        await service.read(FinancialCalendarQuery(view="summary", **DAY))
        state["clock"] = 300
        first = await service.read(
            FinancialCalendarQuery(view="events", category="economic", **DAY)
        )
        day = first["days"][0]
        assert day["total"] == 21
        assert len(day["items"]) == 20 and day["has_more"]
        frozen = FinancialCalendarQuery(
            view="events",
            category="economic",
            **DAY,
            page=1,
            snapshot_id=first["snapshot_id"],
        )
        with pytest.raises(MarketError) as foreign_err:
            await other.read(frozen)
        assert foreign_err.value.status == 409
        with pytest.raises(MarketError) as scope_err:
            await service.read(
                FinancialCalendarQuery(
                    view="events",
                    category="economic",
                    **DAY,
                    market="hk",
                    page=1,
                    snapshot_id=first["snapshot_id"],
                )
            )
        assert scope_err.value.status == 409
        state.update(clock=1000, label="later")
        refreshed = await service.read(
            FinancialCalendarQuery(view="events", category="economic", **DAY)
        )
        assert refreshed["days"][0]["items"][0]["id"] == "later-00"
        page = await service.read(frozen)
        assert page["days"][0]["items"][0]["id"] == "initial-20"
        assert not page["days"][0]["has_more"]
        state["clock"] = 10_000
        with pytest.raises(MarketError) as expired_err:
            await service.read(frozen)
        assert expired_err.value.status == 409
    finally:
        await service.close()
        await other.close()


async def test_close_drains_shared_fetch_and_rejects_reuse():
    entered = asyncio.Event()
    cancelled = []

    async def fetch(source):
        entered.set()
        try:
            await asyncio.Future()
        finally:
            cancelled.append(source)

    service = MarketFinancialCalendar(fetcher=fetch)
    query = FinancialCalendarQuery(view="events", category="economic", **DAY)
    first = asyncio.create_task(service.read(query))
    await asyncio.wait_for(entered.wait(), timeout=2)
    second = asyncio.create_task(service.read(query))
    await asyncio.sleep(0)
    await service.close()
    for task in (first, second):
        with pytest.raises(MarketError) as exc:
            await task
        assert exc.value.status == 503
    with pytest.raises(MarketError) as exc:
        await service.read(query)
    assert exc.value.status == 503
    assert sorted(cancelled) == ["bls_cpi", "bls_jobs", "fed_fomc"]


def test_account_host_does_not_read_or_write_research_events(event_api):
    http, research, native = event_api
    created = http.post(
        "/api/research/events",
        json={
            "title": "私有手工财经事项",
            "category": "macro",
            "occurrence_start": "2026-01-13",
            "markets": ["US"],
            "idempotency_key": "manual-private-calendar-1",
        },
        headers={"X-Research-User-Action": "?1"},
    )
    assert created.status_code == 200, created.text
    events_before = research.event_timeline.records.list("event")
    sessions_before = list(research.store.data["sessions"])

    def handler(request):
        url = str(request.url)
        body = FED_ACTUAL_ROW if url == sources.endpoint("fed_fomc") else BLS_HTML
        return httpx.Response(200, content=body, request=request)

    research.market_financial_calendar = MarketFinancialCalendar(
        datahub=DataHub(research.store, transport=httpx.MockTransport(handler))
    )
    response = asyncio.run(
        research.market_financial_calendar.read(
            FinancialCalendarQuery(view="events", category="economic", **DAY)
        )
    )
    assert response["days"][0]["total"] == 2
    assert "私有手工财经事项" not in str(response)
    assert research.event_timeline.records.list("event") == events_before
    assert not research.event_timeline.records.list("source_job")["items"]
    assert list(research.store.data["sessions"]) == sessions_before
    assert not any(call[0] == "session.prompt" for call in native.calls)


@pytest.mark.asyncio
async def test_official_schedule_failed_parse_has_no_success_receipt(monkeypatch):
    from datetime import UTC, datetime
    from unittest.mock import Mock

    from app.research_web.datahub import providers_event_sources
    from app.research_web.event_timeline import sources

    query = BusinessQuery(
        capability="external_data",
        source="ext_official_schedule",
        allow_fallback=False,
        parameters={"dataset": "fed_fomc"},
    )
    result = await event_fetch(
        query,
        transport=httpx.MockTransport(lambda _: httpx.Response(200, content=b"<html></html>")),
    )
    assert result.status == "failed"
    assert "parsed_at" not in result.metadata and not result.metadata.get("quality_accepted")
    parsed = {
        "events": [{"title": "fixture"}],
        "next_page": 2,
        "next_offset": None,
        "bounded": False,
        "coverage": "partial_page",
    }
    monkeypatch.setattr(sources, "parse", Mock(return_value=parsed))
    transport = httpx.MockTransport(lambda _: httpx.Response(200, content=b"fixture"))
    paged = await event_fetch(query, transport=transport)
    assert paged.metadata["next_page"] == 2 and not paged.pagination_complete
    parsed.update(next_page=None, bounded=True)
    truncated = await event_fetch(query, transport=transport)
    assert truncated.status == "snapshot" and not truncated.pagination_complete
    clock = Mock()
    clock.now.side_effect = [datetime(2026, 1, 2, tzinfo=UTC), datetime(2026, 1, 1, tzinfo=UTC)]
    monkeypatch.setattr(providers_event_sources, "datetime", clock)
    regressed = await event_fetch(query, transport=transport)
    assert regressed.status == "failed" and regressed.limitations == ["schedule_clock_regressed"]
    assert not regressed.rows and not regressed.metadata
