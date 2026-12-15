"""Same-origin Hot projections and explicit controls; credentials remain Host-owned."""

from __future__ import annotations

import json
import re
from typing import Annotated, Literal
from uuid import UUID

from fastapi import APIRouter, Request
from fastapi.responses import Response
from pydantic import BaseModel, ConfigDict, Field, ValidationError

from core.observability import get_logger

from .aihot_remote import AihotRemoteError, get_remote_aihot_client
from .hot_insights import (
    HotInsightsCache,
    HotThemeEnrichmentCache,
    delete_tracked_theme,
    list_tracked_themes,
    save_tracked_theme,
)
from .hot_service import HotWebError
from .store import StoreError

log = get_logger(__name__)

router = APIRouter(prefix="/api/research/hot")
private_router = APIRouter(prefix="/api/research/internal/data")
_INSIGHTS_CACHE = HotInsightsCache()
_ENRICH_CACHE = HotThemeEnrichmentCache()
UUID_PATTERN = r"^[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}$"


@private_router.post("/hot-model")
async def private_model(request: Request):
    """Native-only model accounting; browser action headers never authorize this route."""
    research = request.app.state.research
    if not research.datahub.authenticate(request.headers.get("X-Research-Data-Key")):
        log.warning("hot_model_private_denied")
        raise HotWebError("hot_model_private_denied", "仅可信原生模型插件可调用。", 403)
    await research.ensure_owned()
    raw = bytearray()
    async for chunk in request.stream():
        if len(raw) + len(chunk) > 1114112:
            raise HotWebError("hot_model_request_limit", "研究回执超出范围。", 413)
        raw.extend(chunk)
    try:
        value = json.loads(raw)
        if (
            not isinstance(value, dict)
            or set(value) != {"operation", "params"}
            or not isinstance(value["params"], dict)
        ):
            raise ValueError()
        operation, params = value["operation"], value["params"]
        if operation not in {"binding", "reserve", "dispatch", "unknown", "cancel", "receipt"}:
            raise ValueError()
        sid = str(UUID(params["sessionId"]))
        row = research.store.session(sid)
        origin = row.get("hot_origin")
        if row.get("purpose") != "hot_research" or not isinstance(origin, dict):
            raise ValueError()
        run_id = origin["runId"]
        if operation == "binding":
            if set(params) != {"sessionId"}:
                raise ValueError()
        elif params.get("runId") != run_id or params["sessionId"] != sid:
            raise ValueError()
    except (ValueError, KeyError, TypeError, StoreError):
        log.warning("hot_model_binding_denied")
        raise HotWebError("hot_model_binding_denied", "研究会话与运行归属不一致。", 403) from None
    hot = request.app.state.hot
    run = await hot.call("research_run", run_id)
    if (
        run["sessionId"] != sid
        or run["instanceId"] != origin.get("instanceId")
        or run["evidenceManifestHash"] != origin.get("manifestHash")
    ):
        raise HotWebError("hot_model_binding_denied", "研究运行归属不一致。", 403)
    if operation == "binding":
        log.info("hot_model_binding_confirmed")
        return {"runId": run_id, "sessionId": sid}
    return await hot.call("research_model", operation, params)


class ChannelRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    channelId: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")
    expectedVersion: int = Field(ge=0, le=1000000, strict=True)
    config: dict
    requestId: str = Field(pattern=UUID_PATTERN)


class FollowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    followId: str = Field(pattern=UUID_PATTERN)
    expectedVersion: int = Field(ge=0, lt=1000000, strict=True)
    config: dict
    reason: str = Field(min_length=1, max_length=1000, strict=True)
    requestId: str = Field(pattern=UUID_PATTERN)


class BriefPlanConfig(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: str = Field(min_length=1, max_length=120, strict=True)
    channelId: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$", strict=True)
    enabled: bool = Field(strict=True)
    firstRunAt: str = Field(min_length=1, max_length=100, strict=True)
    intervalSeconds: int = Field(ge=60, le=604800, strict=True)
    windowSeconds: int = Field(ge=60, le=31622400, strict=True)
    maxEvents: int = Field(ge=1, le=20, strict=True)
    timezone: str = Field(min_length=1, max_length=80, strict=True)
    sort: Literal["importance", "heat", "recent"]


class BriefPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    planId: str = Field(pattern=UUID_PATTERN)
    expectedVersion: int = Field(ge=0, lt=1000000, strict=True)
    config: BriefPlanConfig
    reason: str = Field(min_length=1, max_length=1000, strict=True)
    requestId: str = Field(pattern=UUID_PATTERN)


class CorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    reason: str = Field(min_length=1, max_length=2000)
    change: dict
    requestId: str = Field(pattern=UUID_PATTERN)


class LifecycleRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    action: Literal["start", "stop", "restart"]


class SourceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    sourceId: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")
    expectedRevision: str = Field(pattern=r"^\d{1,18}$")
    enabled: bool | None = Field(default=None, strict=True)
    frequencySeconds: int | None = Field(default=None, ge=0, le=86400, strict=True)
    useCatalog: bool = Field(default=False, strict=True)
    reason: str | None = Field(default=None, min_length=1, max_length=1000, strict=True)
    requestId: str = Field(pattern=UUID_PATTERN)


class BriefRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    briefId: str = Field(pattern=UUID_PATTERN)
    expectedVersion: int = Field(ge=0, lt=1000000, strict=True)
    eventIds: list[Annotated[str, Field(pattern=UUID_PATTERN, strict=True)]] = Field(
        min_length=1, max_length=20
    )
    channelId: str = Field(pattern=r"^[a-z][a-z0-9_-]{0,47}$")
    cutoff: str = Field(min_length=1, max_length=100)
    timezone: str | None = Field(default=None, min_length=1, max_length=100)
    from_: str | None = Field(default=None, alias="from", min_length=1, max_length=100)
    to: str | None = Field(default=None, min_length=1, max_length=100)
    requestId: str = Field(pattern=UUID_PATTERN)


class ResearchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    runId: str = Field(pattern=UUID_PATTERN)
    briefId: str = Field(pattern=UUID_PATTERN)
    version: int = Field(ge=1, le=1000000, strict=True)
    materialIds: list[Annotated[str, Field(pattern=UUID_PATTERN, strict=True)]] = Field(
        min_length=1, max_length=20
    )
    targetMode: Literal["fingpt", "claw"]
    requestId: str = Field(pattern=UUID_PATTERN)


def _default_research_formats() -> list[Literal["md", "docx"]]:
    return ["md"]


class ResearchExecutionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    question: str = Field(min_length=1, max_length=6000, strict=True)
    formats: list[Literal["md", "docx"]] = Field(
        default_factory=_default_research_formats, min_length=1, max_length=2
    )


@router.post("/research-runs/{run_id}/execute")
async def execute_research(run_id: str, request: Request):
    from .hot_handoff import execute_hot_handoff

    value = await body(request, ResearchExecutionRequest)
    if not re.fullmatch(UUID_PATTERN, run_id):
        raise HotWebError("hot_research_run_invalid", "运行标识不正确。", 400)
    return await execute_hot_handoff(
        request.app.state.research, request.app.state.hot, run_id, value.question, value.formats
    )


async def body(request: Request, model=None):
    if request.headers.get("X-Research-User-Action") != "?1":
        raise HotWebError("hot_user_action_required", "请通过明确的用户操作提交。", 403)
    if (
        request.headers.get("content-type", "").split(";", 1)[0].strip().lower()
        != "application/json"
    ):
        raise HotWebError("hot_json_required", "请求需要 JSON。", 415)
    chunks = bytearray()
    async for chunk in request.stream():
        if len(chunks) + len(chunk) > 65536:
            raise HotWebError("hot_request_limit", "请求过大。", 413)
        chunks.extend(chunk)
    try:
        value = json.loads(chunks)
        if not isinstance(value, dict):
            raise TypeError()
        return model.model_validate(value) if model else value
    except (ValueError, TypeError, ValidationError):
        raise HotWebError("hot_request_invalid", "请求格式不正确。", 400) from None


def query(request: Request, allowed: set[str], integer_fields: set[str] = frozenset()):
    values = dict(request.query_params)
    if set(values) - allowed or any(len(value) > 200 for value in values.values()):
        raise HotWebError("hot_query_invalid", "查询参数不正确。", 400)
    for field in integer_fields & values.keys():
        if not values[field].isascii() or not values[field].isdigit():
            raise HotWebError("hot_query_invalid", "查询范围不正确。", 400)
        values[field] = int(values[field])
    return values


class TrackedThemeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    theme_id: str = Field(min_length=1, max_length=120)
    name: str = Field(min_length=1, max_length=160)
    baseline_return_5d: float | None = None
    baseline_doc_count: int = Field(default=0, ge=0)
    beneficiaries: list[dict] = Field(default_factory=list, max_length=8)
    milestones: list[dict] = Field(default_factory=list, max_length=6)
    note: str = Field(default="", max_length=300)


@router.get("/insights")
async def insights(request: Request, refresh: bool = False):
    return await _INSIGHTS_CACHE.get(
        request.app.state.research,
        getattr(request.app.state, "hot", None),
        refresh=refresh,
    )


@router.get("/insights/{theme_id}/enrich")
async def enrich_theme(theme_id: str, request: Request, refresh: bool = False):
    cluster = _INSIGHTS_CACHE.find_cluster(theme_id)
    if cluster is None:
        data = await _INSIGHTS_CACHE.get(
            request.app.state.research,
            getattr(request.app.state, "hot", None),
            refresh=False,
        )
        cluster = next(
            (c for c in (data.get("clusters") or []) if c.get("id") == theme_id),
            None,
        )
    if cluster is None:
        raise HotWebError("hot_theme_not_found", "未找到该热点主线。", 404)
    return await _ENRICH_CACHE.enrich(request.app.state.research, cluster, refresh=refresh)


@router.get("/tracked")
async def get_tracked_themes(request: Request):
    clusters = _INSIGHTS_CACHE.peek_clusters()
    return {"items": list_tracked_themes(request.app.state.research, clusters)}


@router.post("/tracked")
async def track_theme(request: Request):
    value = await body(request, TrackedThemeRequest)
    record = save_tracked_theme(request.app.state.research, value.model_dump())
    return {"ok": True, "item": record}


@router.delete("/tracked/{theme_id}")
async def untrack_theme(theme_id: str, request: Request):
    if request.headers.get("X-Research-User-Action") != "?1":
        raise HotWebError("hot_user_action_required", "请通过明确的用户操作提交。", 403)
    removed = delete_tracked_theme(request.app.state.research, theme_id)
    return {"ok": True, "removed": removed, "theme_id": theme_id}


@router.get("/aihot/summary")
async def remote_aihot_summary(refresh: bool = False):
    try:
        return await get_remote_aihot_client().summary(refresh=refresh)
    except AihotRemoteError as exc:
        raise HotWebError(exc.code, str(exc), exc.status_code) from None


@router.get("/aihot/digest")
async def remote_aihot_digest(
    kind: Literal["daily", "weekly", "monthly"] = "daily", refresh: bool = False
):
    try:
        return await get_remote_aihot_client().get_digest(kind=kind, refresh=refresh)
    except AihotRemoteError as exc:
        raise HotWebError(exc.code, str(exc), exc.status_code) from None


@router.get("/aihot/story/{story_id}")
async def remote_aihot_story(story_id: str, refresh: bool = False):
    try:
        return await get_remote_aihot_client().get_story(story_id, refresh=refresh)
    except AihotRemoteError as exc:
        raise HotWebError(exc.code, str(exc), exc.status_code) from None


@router.get("/status")
async def status(request: Request):
    return await request.app.state.hot.call("status")


@router.get("/configuration")
async def configuration(request: Request):
    return await request.app.state.hot.call("configuration")


@router.put("/configuration")
async def configure(request: Request):
    return await request.app.state.hot.call("configure", await body(request))


@router.post("/lifecycle")
async def lifecycle(request: Request):
    value = await body(request, LifecycleRequest)
    return await request.app.state.hot.call(value.action)


@router.get("/channels")
async def channels(request: Request):
    params = query(request, {"cutoff"})
    return await request.app.state.hot.call("channels", params.get("cutoff"))


@router.get("/follows")
async def follows(request: Request):
    query(request, set())
    return await request.app.state.hot.call("follows")


@router.post("/follows/configure")
async def configure_follow(request: Request):
    value = await body(request, FollowRequest)
    request_id = str(UUID(value.requestId))
    return await request.app.state.hot.call(
        "configure_follow",
        value.model_dump(exclude={"requestId"}),
        request_id,
        request_id=request_id,
    )


@router.get("/brief-plans")
async def brief_plans(request: Request):
    query(request, set())
    return await request.app.state.hot.call("periodic_plans")


@router.get("/brief-plans/{plan_id}/runs")
async def brief_plan_runs(plan_id: str, request: Request):
    query(request, set())
    if not re.fullmatch(UUID_PATTERN, plan_id):
        raise HotWebError("hot_periodic_request_invalid", "计划标识不正确。", 400)
    return await request.app.state.hot.call("periodic_runs", str(UUID(plan_id)))


@router.get("/periodic/runs/{run_id}/report")
async def periodic_report(run_id: str, request: Request):
    query(request, set())
    if not re.fullmatch(UUID_PATTERN, run_id):
        raise HotWebError("hot_periodic_request_invalid", "运行标识不正确。", 400)
    run_id = str(UUID(run_id))
    result = await request.app.state.hot.call("periodic_report", run_id)
    return Response(
        result["data"],
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="hot-periodic-{run_id}.docx"',
            "Cache-Control": "no-store",
            "X-Hot-Execution-Id": result["executionId"],
            "X-Hot-Content-Hash": result["inputHash"],
            "X-Hot-Artifact-Hash": result["artifactHash"],
        },
    )


@router.post("/brief-plans/configure")
async def configure_brief_plan(request: Request):
    value = await body(request, BriefPlanRequest)
    request_id = str(UUID(value.requestId))
    return await request.app.state.hot.call(
        "configure_periodic_plan",
        value.model_dump(exclude={"requestId"}),
        request_id,
        request_id=request_id,
    )


@router.post("/research/handoffs")
async def research_handoff(request: Request):
    from .hot_handoff import prepare_hot_handoff

    value = await body(request, ResearchRequest)
    return await prepare_hot_handoff(
        request.app.state.research,
        request.app.state.hot,
        value.model_dump(exclude={"requestId"}),
        value.requestId,
    )


@router.get("/research/runs/{run_id}")
async def research_run(run_id: str, request: Request):
    if not re.fullmatch(UUID_PATTERN, run_id):
        raise HotWebError("hot_research_run_invalid", "研究运行标识不正确。", 400)
    query(request, set())
    return await request.app.state.hot.call("research_run", str(UUID(run_id)))


@router.get("/research/runs")
async def research_runs(request: Request):
    from .hot_results import research_results

    values = query(request, {"limit", "offset"}, {"limit", "offset"})
    return await research_results(request.app.state.research, request.app.state.hot, **values)


@router.post("/research/runs/{run_id}/refresh")
async def research_run_refresh(run_id: str, request: Request):
    from .hot_results import refresh_research_result

    value = await body(request)
    if value or not re.fullmatch(UUID_PATTERN, run_id):
        raise HotWebError("hot_request_invalid", "核对请求不正确。", 400)
    return await refresh_research_result(
        request.app.state.research, request.app.state.hot, str(UUID(run_id))
    )


@router.get("/research/runs/{run_id}/docx")
async def research_report_docx(run_id: str, request: Request):
    import hashlib
    from io import BytesIO

    from docx import Document

    from .hot_results import artifacts, bound_session

    if not re.fullmatch(UUID_PATTERN, run_id):
        raise HotWebError("hot_request_invalid", "运行标识不正确。", 400)
    query(request, set())
    service = request.app.state.research
    run = await request.app.state.hot.call("research_run", str(UUID(run_id)))
    bound_session(service, run)
    files = artifacts(service, run["sessionId"], run.get("deliveryKey"))
    report = next(
        (item for item in files["artifacts"] if item["verified"] and item["format"] == "md"), None
    )
    if report is None:
        raise HotWebError("hot_report_unverified", "没有可核验的本次研究报告。", 409)
    stream, _ = service.store.open_file(run["sessionId"], report["id"])
    with stream:
        raw = stream.read(2 * 1024 * 1024 + 1)
    if len(raw) > 2 * 1024 * 1024 or hashlib.sha256(raw).hexdigest() != report["sha256"]:
        raise HotWebError("hot_report_changed", "报告已变化，请重新核对。", 409)
    try:
        document = Document()
        lines = raw.decode("utf-8").splitlines()
        if len(lines) > 10000:
            raise ValueError("hot_report_paragraph_limit")
        for line in lines:
            if line.startswith("# "):
                document.add_heading(line[2:], 0)
            elif line.startswith("## "):
                document.add_heading(line[3:], 1)
            elif line.startswith("- "):
                document.add_paragraph(line[2:], style="List Bullet")
            elif line.strip():
                document.add_paragraph(line)
        document.add_paragraph("来源：由本次已校验Markdown报告转换；SHA-256：" + report["sha256"])
        output = BytesIO()
        document.save(output)
    except (UnicodeError, ValueError, OSError):
        log.warning("hot_report_docx_failed")
        raise HotWebError("hot_report_docx_failed", "报告转换失败。") from None
    log.info("hot_report_docx_exported")
    return Response(
        output.getvalue(),
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={"Content-Disposition": 'attachment; filename="hot-research-report.docx"'},
    )


@router.get("/events")
async def events(request: Request):
    params = query(
        request,
        {
            "cutoff",
            "channelId",
            "q",
            "topic",
            "institution",
            "asset",
            "from",
            "to",
            "sort",
            "limit",
            "offset",
            "minRelevance",
        },
        {"limit", "offset", "minRelevance"},
    )
    return await request.app.state.hot.call("events", params)


@router.get("/events/{event_id}")
async def detail(event_id: str, request: Request):
    params = query(
        request, {"cutoff", "reportOffset", "reportLimit"}, {"reportOffset", "reportLimit"}
    )
    return await request.app.state.hot.call(
        "event_detail",
        event_id,
        params.get("cutoff"),
        params.get("reportOffset", 0),
        params.get("reportLimit", 20),
    )


@router.get("/sources")
async def sources(request: Request):
    query(request, set())
    return {"items": await request.app.state.hot.call("sources")}


@router.get("/briefs")
async def briefs(request: Request):
    return await request.app.state.hot.call(
        "briefs", query(request, {"cutoff", "limit", "offset"}, {"limit", "offset"})
    )


@router.post("/briefs")
async def create_brief(request: Request):
    value = await body(request, BriefRequest)
    request_id = str(UUID(value.requestId))
    params = value.model_dump(by_alias=True, exclude_none=True, exclude={"requestId"})
    return await request.app.state.hot.call(
        "create_brief", params, request_id, request_id=request_id
    )


@router.get("/briefs/{brief_id}")
async def brief_detail(brief_id: str, request: Request):
    params = query(request, {"version"}, {"version"})
    return await request.app.state.hot.call("brief_detail", brief_id, params.get("version"))


@router.get("/briefs/{brief_id}/markdown")
async def brief_markdown(brief_id: str, request: Request):
    params = query(request, {"version"}, {"version"})
    result = await request.app.state.hot.call("brief_export", brief_id, params.get("version"))
    return Response(
        result["text"],
        media_type="text/markdown",
        headers={
            "Content-Disposition": f'attachment; filename="hot-brief-{result["briefId"]}-v{result["version"]}.md"',
            "Cache-Control": "no-store",
            "X-Hot-Content-Hash": result["contentHash"],
        },
    )


@router.get("/briefs/{brief_id}/docx")
async def brief_docx(brief_id: str, request: Request):
    params = query(request, {"version"}, {"version"})
    result = await request.app.state.hot.call("brief_docx", brief_id, params.get("version"))
    return Response(
        result["data"],
        media_type="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
        headers={
            "Content-Disposition": f'attachment; filename="hot-brief-{result["briefId"]}-v{result["version"]}.docx"',
            "Cache-Control": "no-store",
            "X-Hot-Content-Hash": result["contentHash"],
            "X-Hot-Artifact-Hash": result["artifactHash"],
        },
    )


@router.post("/channels/configure")
async def configure_channel(request: Request):
    value = await body(request, ChannelRequest)
    request_id = str(UUID(value.requestId))
    return await request.app.state.hot.call(
        "configure_channel",
        value.channelId,
        value.expectedVersion,
        value.config,
        request_id,
        request_id=request_id,
    )


@router.post("/events/correct")
async def correct(request: Request):
    value = await body(request, CorrectionRequest)
    request_id = str(UUID(value.requestId))
    return await request.app.state.hot.call(
        "correct_event", value.change, value.reason, request_id, request_id=request_id
    )


@router.post("/sources/configure")
async def configure_source(request: Request):
    value = await body(request, SourceRequest)
    request_id = str(UUID(value.requestId))
    args = (
        value.sourceId,
        value.expectedRevision,
        value.enabled,
        value.frequencySeconds,
        request_id,
    )
    if value.useCatalog or value.reason is not None:
        if not value.useCatalog or value.reason is None or not value.reason.strip():
            raise HotWebError("hot_source_config_invalid", "公开来源激活需要明确理由。", 400)
        args += (True, value.reason)
    return await request.app.state.hot.call("configure_source", *args, request_id=request_id)
