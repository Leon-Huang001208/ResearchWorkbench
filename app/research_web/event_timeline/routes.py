"""Explicit authenticated event actions; generic trusted records remain server-only."""

from fastapi import APIRouter, Query, Request
from pydantic import BaseModel, ConfigDict, Field

from ..calendar_insights import (
    CalendarInsightsService,
    get_calendar_related_news,
    get_macro_historical_trend,
)
from ..store import StoreError
from . import initial_batch, models, sources


class CalendarBookmarkToggle(BaseModel):
    item_id: str = Field(..., min_length=1, max_length=180)
    title: str = Field("", max_length=200)
    date: str = Field("", max_length=20)


class CalendarCustomEventCreate(BaseModel):
    title: str = Field(..., min_length=1, max_length=200)
    date: str = Field(..., min_length=10, max_length=16)
    category: str = Field("events", max_length=20)
    stock_code: str = Field("", max_length=24)
    notes: str = Field("", max_length=400)


class CalendarPushRequest(BaseModel):
    """Strict payload for previewing or pushing next N days financial calendar brief."""

    model_config = ConfigDict(extra="forbid")

    channel_id: str | None = Field(default=None, max_length=128)
    dry_run: bool = Field(default=True)
    days: int = Field(default=7, ge=1, le=14)


router = APIRouter(prefix="/api/research/events", tags=["events"])
_calendar_insights = CalendarInsightsService()


def _service(request):
    return request.app.state.research.event_timeline


def _action(request):
    if request.headers.get("X-Research-User-Action") != "?1":
        raise StoreError("事件写入需要明确用户动作", "event_user_action_required", 403)


@router.get("")
@router.get("/timeline")
async def timeline(
    request: Request,
    start: str = "1990-01-01",
    end: str | None = None,
    market: str | None = None,
    category: str | None = None,
    admission_state: str | None = None,
    lifecycle: str | None = None,
    q: str = Query("", max_length=120),
    limit: int = Query(100, ge=1, le=200),
    cursor: str | None = Query(None, pattern="^[0-9]{1,9}$"),
):
    return _service(request).timeline(
        start=start,
        end=end,
        market=market,
        category=category,
        admission_state=admission_state,
        lifecycle=lifecycle,
        q=q,
        limit=limit,
        cursor=cursor,
    )


@router.get("/calendar-feed")
async def calendar_feed(
    request: Request,
    anchor: str | None = Query(None, max_length=20),
    view: str = Query("week", pattern="^(week|month)$"),
    refresh: bool = False,
):
    return await _calendar_insights.get_feed(
        request.app.state.research, anchor_date=anchor, view=view, refresh=refresh
    )


@router.post("/calendar-bookmarks/toggle")
async def calendar_bookmark_toggle(body: CalendarBookmarkToggle, request: Request):
    try:
        return _calendar_insights.user_store.toggle_bookmark(
            request.app.state.research,
            item_id=body.item_id,
            snapshot={"title": body.title, "date": body.date},
        )
    except ValueError as exc:
        raise StoreError(str(exc), "calendar_bookmark_invalid", 400) from exc


@router.post("/calendar-custom")
async def calendar_custom_create(body: CalendarCustomEventCreate, request: Request):
    try:
        return _calendar_insights.user_store.add_custom_event(
            request.app.state.research,
            title=body.title,
            date_iso=body.date,
            category=body.category,
            stock_code=body.stock_code,
            notes=body.notes,
        )
    except ValueError as exc:
        raise StoreError(str(exc), "calendar_custom_invalid", 400) from exc


@router.delete("/calendar-custom/{event_id}")
async def calendar_custom_delete(event_id: str, request: Request):
    return _calendar_insights.user_store.delete_custom_event(
        request.app.state.research, event_id=event_id
    )


@router.post("/calendar-push")
async def calendar_push(body: CalendarPushRequest, request: Request):
    """Preview (dry_run=true) or dispatch next N days calendar brief to a configured delivery channel."""
    _action(request)
    return await _calendar_insights.push_schedule(
        request.app.state.research,
        channel_id=body.channel_id,
        dry_run=body.dry_run,
        days=body.days,
    )


@router.get("/calendar-macro-trend")
async def calendar_macro_trend(
    title: str = Query("", max_length=240, description="宏观指标事件标题，用于匹配 PIT 湖历史序列"),
    region: str = Query(
        "", max_length=20, description="宏观指标所属国家或地区代码（如 CN、US、EU、JP）"
    ),
    limit: int = Query(6, ge=2, le=12),
):
    """Return read-only last N historical observations from WorkDisk PIT lake macro_series_pit."""
    return get_macro_historical_trend(title=title, region=region, limit=limit)


@router.get("/calendar-related-news")
async def calendar_related_news(
    request: Request,
    q: str = Query("", max_length=200),
    stock_code: str = Query(
        "", max_length=32, description="关联股票代码，用于筛选近 48 小时相关快讯"
    ),
    limit: int = Query(3, ge=1, le=6),
):
    """Return up to N matching flashes from the current account's local 48h news-center cache."""
    return get_calendar_related_news(
        request.app.state.research,
        q=q,
        stock_code=stock_code,
        limit=limit,
    )


@router.get("/coverage")
async def coverage(request: Request):
    return _service(request).coverage()


@router.get("/sources")
async def catalog(request: Request):
    return _service(request).source_catalog()


@router.get("/jobs")
async def jobs(
    request: Request,
    limit: int = Query(100, ge=1, le=200),
    cursor: str | None = Query(None, pattern="^[0-9]{1,9}$"),
):
    return _service(request).records.list("source_job", limit, cursor)


@router.post("/initial-batch/preview")
async def preview_initial_batch(request: Request):
    _action(request)
    return await initial_batch.preview(_service(request))


@router.post("/initial-batch")
async def run_initial_batch(body: models.Key, request: Request):
    _action(request)
    return await initial_batch.execute(_service(request), body.idempotency_key)


@router.post("/sources/refresh")
@router.post("/sources/backfill")
async def refresh(body: models.Refresh, request: Request):
    _action(request)
    return await _service(request).refresh(body.model_dump(mode="json"))


@router.post("/sources/{source}/schedule")
async def schedule(source: str, body: models.Schedule, request: Request):
    _action(request)
    if sources.CATALOG.get(source, {}).get("manual_only"):
        raise StoreError("该交易所来源仅支持一次性导入", "event_source_manual_only", 409)
    research = request.app.state.research
    if body.enabled:
        await research.ensure_event_scheduler()
    result = _service(request).schedule(source, body.model_dump(mode="json", exclude_unset=True))
    research.automations.arm_collection()
    return result


@router.post("")
async def create(body: models.Create, request: Request):
    _action(request)
    return _service(request).create(body.model_dump(mode="json"))


@router.post("/decisions")
async def decide(body: models.Decision, request: Request):
    _action(request)
    return _service(request).decide(body.model_dump(mode="json"))


@router.post("/freeze")
async def freeze(body: models.Freeze, request: Request):
    _action(request)
    return _service(request).freeze(body.model_dump(mode="json"))


@router.post("/merge")
async def merge(body: models.Merge, request: Request):
    _action(request)
    return _service(request).merge(body.model_dump(mode="json"))


@router.get("/frozen/{identifier}")
async def frozen(identifier: str, request: Request):
    service = _service(request)
    row = service.records.get("freeze", identifier)
    for ref in row["payload"]["evidence_refs"]:
        service.read_evidence(ref)
    return row


@router.get("/{identifier}")
async def detail(identifier: str, request: Request, revision: int | None = Query(None, ge=1)):
    return _service(request).detail(identifier, revision)


@router.get("/{identifier}/versions")
async def versions(identifier: str, request: Request):
    return {"items": _service(request).records.versions("event", identifier)}


@router.patch("/{identifier}")
async def revise(identifier: str, body: models.Revise, request: Request):
    _action(request)
    return _service(request).revise(identifier, body.model_dump(mode="json"))


@router.post("/{identifier}/split")
async def split(identifier: str, body: models.Split, request: Request):
    _action(request)
    return _service(request).split(identifier, body.model_dump(mode="json"))
