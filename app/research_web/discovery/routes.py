"""Current-user discovery reading and explicit research/tracking actions."""

import re
from typing import Annotated, Literal
from urllib.parse import quote
from uuid import UUID, uuid5

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..hot_insights import match_themes_for_news
from ..hot_routes import _INSIGHTS_CACHE
from ..research_insights import ResearchInsightsService
from ..store import StoreError
from . import candidates
from .models import UUID_PATTERN, Horizon, Prepare
from .news_center import NewsCenterService, translate_event_body
from .opinions import DiscoveryOpinionsCache
from .tracking import TrackSave

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/discovery", tags=["discovery"])
_RESEARCH_INSIGHTS = ResearchInsightsService()
_OPINIONS_CACHE = DiscoveryOpinionsCache()
_NEWS_CENTER = NewsCenterService()
Identifier = Annotated[str, Path(pattern=UUID_PATTERN)]
TrackIdentifier = Annotated[str, Path(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_-]+$")]


class Execute(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    request_id: str = Field(pattern=UUID_PATTERN)


class Version(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    expected_version: int = Field(ge=1)


class RegisteredFeed(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    session_id: str = Field(pattern=UUID_PATTERN)
    dataset_id: str | None = Field(default=None, pattern=UUID_PATTERN)
    horizon: Horizon = "short"


class TrackRun(Version):
    request_id: str = Field(pattern=UUID_PATTERN)


def _research(request):
    # The authenticated gateway selects the per-user backend. No owner/upstream
    # identity or filesystem path is ever selected from a request body.
    return request.app.state.research


def _action(request):
    if request.headers.get("X-Research-User-Action") != "?1":
        log.warning("discovery_explicit_action_missing")
        raise StoreError("此操作需要明确用户动作", "discovery_user_action_required", 403)


class ResearchDocQaRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    attach_id: str = Field(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")
    question: str = Field(min_length=1, max_length=500)


class NewsCenterTranslateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    title: str = Field(default="", max_length=500)
    text: str = Field(default="", max_length=6000)


@router.get("/research-docs")
async def research_docs(
    request: Request,
    asset: str | None = Query(default=None, max_length=40),
    q: str | None = Query(default=None, max_length=160),
    tab: str | None = Query(default=None, max_length=32),
    source: str | None = Query(default=None, max_length=32),
    sort_by: Literal["date", "citations"] = Query(default="date"),
    negative_only: bool = Query(False),
    refresh: bool = Query(False),
):
    return await _RESEARCH_INSIGHTS.list_docs(
        _research(request),
        asset=asset,
        query=q,
        tab=tab,
        source=source,
        sort_by=sort_by,
        negative_only=negative_only,
        refresh=refresh,
    )


@router.get("/research-docs/detail")
async def research_doc_detail(
    request: Request,
    kind: Annotated[str, Query(min_length=1, max_length=40)],
    id: Annotated[str, Query(min_length=1, max_length=160)],
):
    return await _RESEARCH_INSIGHTS.read_detail(
        _research(request),
        kind=kind,
        doc_id=id,
    )


@router.get("/research-docs/pdf/preview")
async def research_doc_pdf_preview(
    request: Request,
    attach_id: Annotated[str, Query(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
    kind: Literal["report", "investor"] = Query(default="report"),
    filename: str | None = Query(default=None, max_length=180),
    download: bool = Query(False),
):
    pdf_bytes = await _RESEARCH_INSIGHTS.read_pdf_bytes(
        _research(request),
        attach_id=attach_id,
        kind=kind,
    )
    raw_name = (filename or f"{kind}_{attach_id}.pdf").strip()
    clean_utf8 = re.sub(r'[\r\n"\\;/]+', "_", raw_name) or f"{kind}_{attach_id}.pdf"
    if not clean_utf8.lower().endswith(".pdf"):
        clean_utf8 = f"{clean_utf8}.pdf"
    ascii_fallback = (
        re.sub(r"[^A-Za-z0-9._-]+", "_", clean_utf8).strip("._") or f"{kind}_{attach_id}.pdf"
    )
    if not ascii_fallback.lower().endswith(".pdf"):
        ascii_fallback = f"{ascii_fallback}.pdf"
    disposition = "attachment" if download else "inline"
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={
            "Content-Disposition": (
                f'{disposition}; filename="{ascii_fallback}"; '
                f"filename*=UTF-8''{quote(clean_utf8, safe='')}"
            ),
            "Content-Security-Policy": (
                "default-src 'none'; object-src 'self'; frame-ancestors 'self'"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.post("/research-docs/docqa")
async def research_doc_docqa(body: ResearchDocQaRequest, request: Request):
    _action(request)
    return await _RESEARCH_INSIGHTS.ask_docqa(
        _research(request),
        attach_id=body.attach_id,
        question=body.question,
    )


@router.get("/research-charts")
async def research_charts(
    request: Request,
    q: Annotated[str, Query(min_length=1, max_length=120)],
    limit: int = Query(default=24, ge=1, le=48),
    refresh: bool = Query(False),
):
    return await _RESEARCH_INSIGHTS.search_charts(
        _research(request),
        query=q,
        limit=limit,
        refresh=refresh,
    )


@router.get("/research-charts/image")
async def research_chart_image(
    request: Request,
    pic_id: Annotated[str, Query(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
    doc_id: str | None = Query(default=None, max_length=64),
):
    img_bytes, media_type = await _RESEARCH_INSIGHTS.read_chart_image_bytes(
        _research(request),
        pic_id=pic_id,
        doc_id=doc_id or "",
    )
    return Response(
        content=img_bytes,
        media_type=media_type,
        headers={
            "Cache-Control": "private, max-age=600",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/research-charts/excel")
async def research_chart_excel(
    request: Request,
    pic_id: Annotated[str, Query(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
    filename: str | None = Query(default=None, max_length=120),
):
    excel_bytes, media_type, ext = await _RESEARCH_INSIGHTS.read_chart_excel_bytes(
        _research(request),
        pic_id=pic_id,
    )
    raw_name = (filename or f"chart_{pic_id}").strip()
    clean_utf8 = re.sub(r'[\r\n"\\;/]+', "_", raw_name) or f"chart_{pic_id}"
    if not clean_utf8.lower().endswith((".xlsx", ".xls")):
        clean_utf8 = f"{clean_utf8}{ext}"
    ascii_fallback = (
        re.sub(r"[^A-Za-z0-9._-]+", "_", clean_utf8).strip("._") or f"chart_{pic_id}{ext}"
    )
    if not ascii_fallback.lower().endswith((".xlsx", ".xls")):
        ascii_fallback = f"{ascii_fallback}{ext}"
    return Response(
        content=excel_bytes,
        media_type=media_type,
        headers={
            "Content-Disposition": (
                f'attachment; filename="{ascii_fallback}"; '
                f"filename*=UTF-8''{quote(clean_utf8, safe='')}"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/feed")
async def feed(request: Request, horizon: Horizon = "medium", refresh: bool = Query(False)):
    result = await _research(request).discovery.feed(horizon, refresh=refresh)
    clusters = _INSIGHTS_CACHE.peek_clusters()
    if clusters and isinstance(result, dict):
        for lane_key in ("news", "themes"):
            for item in result.get(lane_key) or []:
                if isinstance(item, dict) and item.get("source_kind") != "event":
                    item["matched_themes"] = match_themes_for_news(item, clusters)
    return result


@router.get("/news-center")
async def news_center(request: Request, refresh: bool = Query(False)):
    return await _NEWS_CENTER.get_feed(_research(request), refresh=refresh)


@router.post("/news-center/translate")
async def news_center_translate(body: NewsCenterTranslateRequest, request: Request):
    """按需翻译单条海外资讯标题与正文，需携带 `X-Research-User-Action: ?1`，缺少或无效时返回 403。"""
    _action(request)
    return await translate_event_body(
        _research(request),
        title=body.title,
        text=body.text,
    )


@router.get("/opinions")
async def opinions(request: Request, refresh: bool = Query(False)):
    clusters = _INSIGHTS_CACHE.peek_clusters()
    return await _OPINIONS_CACHE.get(_research(request), clusters=clusters, refresh=refresh)


@router.get("/opinions/detail")
async def opinion_detail(
    request: Request,
    kind: Annotated[Literal["wechat", "meeting", "report"], Query()],
    id: Annotated[str, Query(min_length=1, max_length=64, pattern=r"^[A-Za-z0-9_-]+$")],
):
    return await _OPINIONS_CACHE.get_detail(_research(request), kind=kind, doc_id=id)


@router.post("/prepare")
async def prepare(body: Prepare, request: Request):
    _action(request)
    return await _research(request).discovery.prepare(body)


@router.get("/selection")
async def selection(
    request: Request,
    feed_id: Annotated[str, Query(pattern=UUID_PATTERN)],
    theme_id: Annotated[str, Query(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_-]+$")],
    horizon: Horizon = "medium",
):
    """Review current archived detail before freezing a compact-list selection."""
    return await _research(request).discovery.selection_preview(feed_id, theme_id, horizon)


@router.get("/association")
async def association(
    request: Request,
    feed_id: Annotated[str, Query(pattern=UUID_PATTERN)],
    news_id: Annotated[str, Query(pattern=r"^news-[a-f0-9]{48}$")],
    event_id: Annotated[str, Query(min_length=1, max_length=160, pattern=r"^[A-Za-z0-9_-]+$")],
    horizon: Horizon = "medium",
):
    """Only inspect an event already present in this user's exact feed."""
    return await _research(request).discovery.associate(feed_id, news_id, event_id, horizon)


@router.get("/handoffs")
async def handoffs(request: Request):
    return _research(request).discovery.list_handoffs()


@router.get("/requests/{request_id}")
async def request_state(request_id: Identifier, request: Request):
    # A lost prepare reply remains queryable without another create or send.
    handoff_id = str(uuid5(UUID(request_id), "rwb-discovery-handoff"))
    return await _research(request).discovery.get_handoff(handoff_id)


@router.get("/handoffs/{handoff_id}")
async def handoff(handoff_id: Identifier, request: Request):
    return await _research(request).discovery.get_handoff(handoff_id)


@router.post("/handoffs/{handoff_id}/execute")
async def execute(handoff_id: Identifier, body: Execute, request: Request):
    _action(request)
    return await _research(request).discovery.execute(handoff_id, body.request_id)


@router.get("/tracks")
async def tracks(request: Request):
    research = _research(request)
    result = research.discovery_tracking.list()
    scheduler = research.automations.scheduler
    return {
        **result,
        "available": research.discovery_tracking_allowed(),
        "scheduler_state": "running" if getattr(scheduler, "running", False) else "not_started",
    }


@router.post("/tracks")
async def save_track(body: TrackSave, request: Request):
    _action(request)
    research = _research(request)
    if not research.discovery_tracking_allowed():
        raise StoreError("持续跟踪已由宿主关闭", "discovery_tracking_disabled", 403)
    return await research.discovery_tracking.save(body.model_dump(mode="json"))


@router.post("/registered-feeds/fed")
async def registered_fed(body: RegisteredFeed, request: Request):
    _action(request)
    research = _research(request)
    if not research.discovery_tracking_allowed():
        raise StoreError("持续跟踪已由宿主关闭", "discovery_tracking_disabled", 403)
    return await research.discovery.registered_feed(
        body.session_id, body.horizon, dataset_id=body.dataset_id
    )


@router.post("/tracks/{track_id}/run", status_code=202)
async def run_track(track_id: TrackIdentifier, body: TrackRun, request: Request):
    _action(request)
    research = _research(request)
    if not research.discovery_tracking_allowed():
        raise StoreError("持续跟踪已由宿主关闭", "discovery_tracking_disabled", 403)
    _row, automation = research.discovery_tracking._owned(track_id)
    research.discovery_tracking._version(automation, body.expected_version)
    return await research.automations.run(
        track_id, expected_version=body.expected_version, request_id=body.request_id
    )


@router.get("/tracks/{track_id}/runs")
async def track_runs(track_id: TrackIdentifier, request: Request):
    research = _research(request)
    research.discovery_tracking._owned(track_id)
    return research.automations.list_runs(automation_id=track_id)


@router.post("/tracks/{track_id}/enable")
async def enable_track(track_id: TrackIdentifier, body: Version, request: Request):
    _action(request)
    research = _research(request)
    # Verify ownership/version before starting even the existing scheduler.
    _row, automation = research.discovery_tracking._owned(track_id)
    research.discovery_tracking._version(automation, body.expected_version)
    await research.ensure_discovery_scheduler()
    return research.discovery_tracking.enable(track_id, body.expected_version)


@router.post("/tracks/{track_id}/disable")
async def disable_track(track_id: TrackIdentifier, body: Version, request: Request):
    _action(request)
    return _research(request).discovery_tracking.disable(track_id, body.expected_version)


@router.get("/candidates")
async def list_candidates(request: Request):
    return {"items": list(_research(request).store.data.get(candidates.TABLE, {}).values())}


@router.post("/candidates")
async def collect_candidate(body: candidates.Selection, request: Request):
    """收录候选事件需携带 `X-Research-User-Action: ?1`，缺少或无效时返回 403。"""
    _action(request)
    return await candidates.collect(_research(request).discovery, body)


@router.post("/candidates/{event_id}/actions")
async def candidate_action(event_id: TrackIdentifier, body: candidates.Action, request: Request):
    """处理候选事件需携带 `X-Research-User-Action: ?1`，缺少或无效时返回 403。"""
    _action(request)
    return candidates.act(_research(request).store, event_id, body)
