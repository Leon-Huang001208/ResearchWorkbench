"""FastAPI routes for FinGPT M1 external harness runtime (`/api/research/fingpt-harness/*`)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..store import StoreError
from .events import HarnessRuntimeError
from .orchestrator import FinGPTHarnessOrchestrator, require_external_harness_access

log = get_logger(__name__)


class CreateHarnessSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, max_length=120)
    harness_id: str = Field(..., min_length=1, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    reasoning_effort: str | None = Field(default=None, max_length=32)
    mode: Literal["quick", "deep", "agent"] = "quick"
    as_of: date | None = None


class SwitchSessionHarnessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    harness_id: str = Field(..., min_length=1, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    reasoning_effort: str | None = Field(default=None, max_length=32)
    mode: Literal["quick", "deep", "agent"] | None = None


class StartTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(..., min_length=1, max_length=100000)
    harness_id: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    reasoning_effort: str | None = Field(default=None, max_length=32)
    mode: Literal["quick", "deep", "agent"] | None = None
    as_of: date | None = None
    attachments: list[str] = Field(default_factory=list, max_length=20)
    include_work_notes: bool = False
    work_notes: str | None = Field(default=None, max_length=20000)


def _error_response(exc: StoreError) -> JSONResponse:
    return JSONResponse(
        {"error": {"code": exc.code, "message": str(exc)}},
        status_code=exc.status,
    )


def _default_orchestrator_resolver(request: Request) -> FinGPTHarnessOrchestrator:
    research = getattr(request.app.state, "research", None)
    if research is None:
        raise HarnessRuntimeError("研究服务尚未初始化", "service_unavailable", 503)
    orch = getattr(research, "fingpt_harness", None)
    if orch is None:
        orch = FinGPTHarnessOrchestrator(
            research.store,
            harness_registry=getattr(research, "harness_registry", None),
            service_only=bool(getattr(research, "service_only", False)),
        )
        research.fingpt_harness = orch
    return orch


def create_router(
    orchestrator_resolver: Callable[[Request], FinGPTHarnessOrchestrator] | None = None,
) -> APIRouter:
    api = APIRouter(prefix="/api/research/fingpt-harness", tags=["fingpt-harness"])
    resolve_orch = orchestrator_resolver or _default_orchestrator_resolver

    def _guard_and_orchestrator(request: Request) -> FinGPTHarnessOrchestrator:
        research = getattr(request.app.state, "research", None)
        require_external_harness_access(service_only=bool(getattr(research, "service_only", False)))
        return resolve_orch(request)

    @api.get("/sessions")
    async def list_sessions(request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            return {"items": orch.list_sessions()}
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/sessions", status_code=201)
    async def create_session(body: CreateHarnessSessionRequest, request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            detail = orch.create_session(
                harness_id=body.harness_id,
                model=body.model,
                reasoning_effort=body.reasoning_effort,
                mode=body.mode,
                title=body.title,
                as_of=body.as_of.isoformat() if body.as_of else None,
            )
            return JSONResponse(detail, status_code=201)
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/sessions/{sid}")
    async def get_session(sid: str, request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.detail(sid)
        except StoreError as exc:
            return _error_response(exc)

    @api.put("/sessions/{sid}/harness")
    async def switch_session_harness(
        sid: str,
        body: SwitchSessionHarnessRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.switch_harness(
                sid,
                harness_id=body.harness_id,
                model=body.model,
                reasoning_effort=body.reasoning_effort,
                mode=body.mode,
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/sessions/{sid}/turns", status_code=202)
    async def start_turn(sid: str, body: StartTurnRequest, request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            result = await orch.start_turn(
                sid,
                prompt=body.prompt,
                harness_id=body.harness_id,
                model=body.model,
                reasoning_effort=body.reasoning_effort,
                mode=body.mode,
                as_of=body.as_of.isoformat() if body.as_of else None,
                include_work_notes=body.include_work_notes,
                work_notes=body.work_notes,
            )
            return JSONResponse(result, status_code=202)
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/sessions/{sid}/stop")
    async def stop_turn(sid: str, request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            return await orch.stop_turn(sid)
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/sessions/{sid}/events")
    async def stream_events(sid: str, request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            orch.detail(sid)
        except StoreError as exc:
            return _error_response(exc)

        async def event_stream():
            try:
                async for event_name, payload in orch.subscribe_events(
                    sid,
                    is_disconnected=request.is_disconnected,
                ):
                    if event_name == "heartbeat":
                        yield ": heartbeat\n\n"
                    else:
                        encoded = json.dumps(payload, ensure_ascii=False)
                        yield f"event: {event_name}\ndata: {encoded}\n\n"
            except StoreError as exc:
                log.warning("fingpt_harness_sse_error", session_id=sid, code=exc.code)
                err_json = json.dumps(
                    {"code": exc.code, "message": str(exc)},
                    ensure_ascii=False,
                )
                yield f"event: error\ndata: {err_json}\n\n"

        return StreamingResponse(
            event_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @api.get("/sessions/{sid}/files")
    async def list_files(sid: str, request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            return {"items": orch.list_workspace_files(sid)}
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/sessions/{sid}/files/{rel_path:path}")
    async def get_file(
        sid: str,
        rel_path: Annotated[str, Path(description="会话工作区内的相对文件路径")],
        request: Request,
        download: int = Query(
            default=0,
            ge=0,
            le=1,
            description="设为 1 时以附件形式下载文件，0 为在线预览",
        ),
        meta: int = Query(
            default=0,
            ge=0,
            le=1,
            description="设为 1 且 download=0 时返回文件预览元数据 JSON",
        ),
    ):
        try:
            orch = _guard_and_orchestrator(request)
            if meta == 1 and download == 0:
                return orch.read_workspace_file_preview(sid, rel_path)
            target = orch.resolve_workspace_file(sid, rel_path)
            if download == 1:
                return FileResponse(
                    target,
                    filename=target.name,
                    content_disposition_type="attachment",
                )
            return FileResponse(target, content_disposition_type="inline")
        except StoreError as exc:
            return _error_response(exc)

    return api


router = create_router()
