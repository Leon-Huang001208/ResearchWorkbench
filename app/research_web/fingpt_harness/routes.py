"""FastAPI routes for FinGPT M1+M2 external harness runtime (`/api/research/fingpt-harness/*`)."""

from __future__ import annotations

import json
from collections.abc import Callable
from datetime import date
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Path, Query, Request, UploadFile
from fastapi.responses import FileResponse, JSONResponse, Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from core.observability import get_logger

from ..store import StoreError
from .compare_prefetch import run_compare_prefetch
from .events import HarnessRuntimeError, validate_as_of_date
from .mentions import search_mentions
from .orchestrator import FinGPTHarnessOrchestrator, require_external_harness_access
from .workspace import MAX_UPLOAD_FILE_BYTES, MAX_UPLOAD_FILES

log = get_logger(__name__)


class CreateHarnessSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, max_length=120)
    harness_id: str = Field(..., min_length=1, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    reasoning_effort: str | None = Field(default=None, max_length=32)
    mode: Literal["quick", "deep", "agent"] | None = None
    deep_research: bool | None = None
    as_of: str | date | None = None
    pinned_skills: list[str] = Field(default_factory=list, max_length=10)


class SwitchSessionHarnessRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    harness_id: str = Field(..., min_length=1, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    reasoning_effort: str | None = Field(default=None, max_length=32)
    mode: Literal["quick", "deep", "agent"] | None = None
    deep_research: bool | None = None


class FocusSelectionPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(..., min_length=1, max_length=8000)
    note: str | None = Field(default=None, max_length=2000)
    heading: str | None = Field(default=None, max_length=240)
    turn_id: str | None = Field(default=None, max_length=120)


class ReferencedTickerPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    symbol: str = Field(..., min_length=1, max_length=64)
    name: str | None = Field(default=None, max_length=120)
    market: str | None = Field(default=None, max_length=32)
    asset_type: str | None = Field(default=None, max_length=32)


class ReferencedMaterialPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_type: Literal["session_file", "knowledge", "report"]
    id: str = Field(..., min_length=1, max_length=256)
    title: str | None = Field(default=None, max_length=240)
    path: str | None = Field(default=None, max_length=500)
    version: str | None = Field(default=None, max_length=128)


class InlineTokenPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    kind: Literal["text", "skill", "ticker", "file", "knowledge", "report", "asof", "plan", "quote"]
    text: str | None = Field(default=None, max_length=10000)
    id: str | None = Field(default=None, max_length=256)
    label: str | None = Field(default=None, max_length=240)
    note: str | None = Field(default=None, max_length=2000)
    heading: str | None = Field(default=None, max_length=240)
    turn_id: str | None = Field(default=None, max_length=120)
    prefix: str | None = Field(default=None, max_length=160)
    suffix: str | None = Field(default=None, max_length=160)
    symbol: str | None = Field(default=None, max_length=64)
    market: str | None = Field(default=None, max_length=32)
    asset_type: str | None = Field(default=None, max_length=32)
    path: str | None = Field(default=None, max_length=500)
    ext: str | None = Field(default=None, max_length=32)
    source_type: str | None = Field(default=None, max_length=32)
    date: str | None = Field(default=None, max_length=32)
    version: str | None = Field(default=None, max_length=128)


class CollaborationWorkerPayload(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    harness_id: str = Field(..., min_length=1, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    reasoning_effort: str | None = Field(default=None, max_length=32)
    role: str | None = Field(default=None, max_length=120)


class CollaborationConfigPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool = False
    workers: list[CollaborationWorkerPayload] = Field(default_factory=list, max_length=4)


class CrossReviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    target_turn_id: str | None = Field(default=None, max_length=120)
    reviewer_harness_id: str = Field(..., min_length=1, max_length=120)
    reviewer_model: str | None = Field(default=None, max_length=160)
    reviewer_reasoning_effort: str | None = Field(default=None, max_length=32)
    perspective: Literal["data_audit", "red_team", "comprehensive"] = "comprehensive"
    instructions: str | None = Field(default=None, max_length=4000)


class RerunBranchRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_id: str | None = Field(default=None, max_length=120)
    instruction: str | None = Field(default=None, max_length=4000)
    refresh_synthesis: bool = True


class ConfirmedOutlineChapterSpecPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str = Field(..., min_length=1, max_length=240)
    deliverables: list[Literal["xlsx", "chart", "memo"]] = Field(default_factory=list, max_length=4)
    skill_id: str | None = Field(default=None, max_length=120, pattern=r"^[A-Za-z0-9_.-]{1,120}$")
    skill_name: str | None = Field(default=None, max_length=120)
    subtasks: list[str] = Field(default_factory=list, max_length=12)


class ConfirmedOutlinePayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    chapters: list[str] = Field(..., min_length=1, max_length=12)
    supplement_note: str | None = Field(default=None, max_length=4000)
    source_turn_id: str | None = Field(default=None, max_length=120)
    chapter_specs: list[ConfirmedOutlineChapterSpecPayload] = Field(
        default_factory=list, max_length=12
    )


CompareWindowLiteral = Literal["1m", "3m", "6m", "ytd", "1y", "3y", "5y", "custom"]


class CompareOptionsPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    window: CompareWindowLiteral | None = None
    dimensions: list[Literal["performance", "profitability", "valuation", "risk"]] = Field(
        default_factory=list, max_length=6
    )
    start_date: str | date | None = None
    end_date: str | date | None = None
    benchmark_symbol: str | None = Field(default=None, max_length=64)
    base_symbol: str | None = Field(default=None, max_length=64)


class ComparePreviewRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tickers: list[ReferencedTickerPayload] = Field(..., min_length=2, max_length=6)
    window: CompareWindowLiteral = "1y"
    dimensions: list[Literal["performance", "profitability", "valuation", "risk"]] = Field(
        default_factory=list, max_length=6
    )
    start_date: str | date | None = None
    end_date: str | date | None = None
    as_of: str | date | None = None
    benchmark_symbol: str | None = Field(default=None, max_length=64)
    base_symbol: str | None = Field(default=None, max_length=64)


class StartTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(..., min_length=1, max_length=100000)
    harness_id: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    reasoning_effort: str | None = Field(default=None, max_length=32)
    mode: Literal["quick", "deep", "agent"] | None = None
    deep_research: bool | None = None
    plan_first: bool = False
    compare_mode: bool = False
    compare_options: CompareOptionsPayload | None = None
    confirmed_outline: ConfirmedOutlinePayload | None = None
    as_of: str | date | None = None
    attachments: list[str] = Field(default_factory=list, max_length=20)
    include_work_notes: bool = False
    work_notes: str | None = Field(default=None, max_length=20000)
    selected_skills: list[str] = Field(default_factory=list, max_length=10)
    pinned_skills: list[str] | None = Field(default=None, max_length=10)
    focus_selection: FocusSelectionPayload | None = None
    focus_selections: list[FocusSelectionPayload] = Field(default_factory=list, max_length=12)
    collaboration: CollaborationConfigPayload | None = None
    referenced_tickers: list[ReferencedTickerPayload] = Field(default_factory=list, max_length=20)
    referenced_materials: list[ReferencedMaterialPayload] = Field(
        default_factory=list, max_length=20
    )
    inline_tokens: list[InlineTokenPayload] = Field(default_factory=list, max_length=120)


class SteerTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    instruction: str = Field(..., min_length=1, max_length=4000)
    mode: Literal["quick", "deep", "agent"] | None = None
    deep_research: bool | None = None
    harness_id: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    reasoning_effort: str | None = Field(default=None, max_length=32)
    as_of: str | date | None = None
    selected_input_files: list[str] | None = Field(default=None, max_length=50)
    selected_skills: list[str] | None = Field(default=None, max_length=10)
    focus_selection: FocusSelectionPayload | None = None
    focus_selections: list[FocusSelectionPayload] = Field(default_factory=list, max_length=12)
    inline_tokens: list[InlineTokenPayload] = Field(default_factory=list, max_length=120)


class ResumeTurnRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    harness_id: str | None = Field(default=None, max_length=120)
    model: str | None = Field(default=None, max_length=160)
    reasoning_effort: str | None = Field(default=None, max_length=32)
    mode: Literal["quick", "deep", "agent"] | None = None
    deep_research: bool | None = None
    instruction: str | None = Field(default=None, max_length=4000)
    selected_skills: list[str] | None = Field(default=None, max_length=10)


class UpdateContextRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    pinned_skills: list[str] | None = Field(default=None, max_length=10)
    as_of: str | date | None = None
    clear_as_of: bool = False
    notify_on_complete: bool | None = None
    notify_channel_ids: list[str] | None = Field(default=None, max_length=10)

    @field_validator("as_of", mode="before")
    @classmethod
    def _empty_as_of_to_none(cls, value: object) -> object:
        if isinstance(value, str) and not value.strip():
            return None
        return value


class ToggleInputRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    included_in_turn: bool


class AddLibraryReferenceRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_type: Literal["knowledge", "report"]
    source_id: str = Field(..., min_length=1, max_length=256)
    version: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=240)


class UpdateNotesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content: str | None = Field(default=None, max_length=200000)
    inject_to_context: bool | None = None


class AppendNoteExcerptRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    text: str = Field(..., min_length=1, max_length=20000)
    source_label: str | None = Field(default=None, max_length=240)
    source_id: str | None = Field(default=None, max_length=64)


class FolderNameRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(..., min_length=1, max_length=80)


class UpdateOrganizationRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=120)
    pinned: bool | None = None
    archived: bool | None = None
    folder_id: str | None = Field(default=None, max_length=80)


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
            research_service=research,
            service_only=bool(getattr(research, "service_only", False)),
        )
        research.fingpt_harness = orch
    elif getattr(orch, "_research_service", None) is None:
        orch._research_service = research
    return orch


def create_router(
    orchestrator_resolver: Callable[[Request], FinGPTHarnessOrchestrator] | None = None,
) -> APIRouter:
    api = APIRouter(tags=["fingpt-harness"])
    resolve_orch = orchestrator_resolver or _default_orchestrator_resolver

    def _guard_and_orchestrator(request: Request) -> FinGPTHarnessOrchestrator:
        research = getattr(request.app.state, "research", None)
        require_external_harness_access(service_only=bool(getattr(research, "service_only", False)))
        return resolve_orch(request)

    # ---- Folders & History Search (MUST precede `/sessions/{sid}`) ----

    @api.get("/api/research/fingpt-harness/folders")
    async def list_folders(request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            return {"items": orch.get_history_store().list_folders()}
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/folders", status_code=201)
    async def create_folder(body: FolderNameRequest, request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            history = orch.get_history_store()
            item = history.create_folder(body.name)
            return JSONResponse({"item": item, "items": history.list_folders()}, status_code=201)
        except StoreError as exc:
            return _error_response(exc)

    @api.patch("/api/research/fingpt-harness/folders/{fid}")
    async def rename_folder(
        fid: Annotated[str, Path(description="专题文件夹 ID")],
        body: FolderNameRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            history = orch.get_history_store()
            item = history.rename_folder(fid, body.name)
            return {"item": item, "items": history.list_folders()}
        except StoreError as exc:
            return _error_response(exc)

    @api.delete("/api/research/fingpt-harness/folders/{fid}")
    async def delete_folder(
        fid: Annotated[str, Path(description="要删除的专题文件夹 ID（仅解绑会话，不删除会话）")],
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            history = orch.get_history_store()
            result = history.delete_folder(fid)
            return {
                "deleted": result["deleted"],
                "unbound_session_ids": result.get("unbound_session_ids", []),
                "items": history.list_folders(),
            }
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/library/knowledge")
    async def search_knowledge_library(
        request: Request,
        q: str = Query(default="", max_length=200, description="知识库检索关键词"),
        limit: int = Query(default=20, ge=1, le=50, description="返回最大文档条数"),
    ):
        try:
            orch = _guard_and_orchestrator(request)
            research = getattr(request.app.state, "research", None)
            picker = orch.get_library_picker(research_service=research)
            return await picker.search_knowledge(q, limit=limit)
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/library/reports")
    async def search_report_library_route(
        request: Request,
        q: str = Query(default="", max_length=200, description="研报与报告库检索关键词"),
        limit: int = Query(default=20, ge=1, le=50, description="返回最大研报条数"),
    ):
        try:
            orch = _guard_and_orchestrator(request)
            research = getattr(request.app.state, "research", None)
            picker = orch.get_library_picker(research_service=research)
            return picker.search_reports(q, limit=limit, request=request)
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/mentions")
    async def search_unified_mentions(
        request: Request,
        q: Annotated[
            str,
            Query(
                max_length=120,
                description="用于 @ 内联补全检索的关键词，同时匹配标的、会话文件、私有知识库与内部研报库",
            ),
        ] = "",
        session_id: Annotated[
            str | None,
            Query(
                max_length=120,
                description="可选的当前 FinGPT 外置研究会话 ID，用于列出该会话工作区文件",
            ),
        ] = None,
        limit: Annotated[
            int,
            Query(
                ge=1,
                le=20,
                description="每个分组（标的、会话文件、知识库、研报库）返回的最大候选条数",
            ),
        ] = 8,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            research = getattr(request.app.state, "research", None)
            return await search_mentions(
                orch,
                query=q,
                session_id=session_id,
                limit=limit,
                research_service=research,
                request=request,
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/skills")
    async def list_skills_for_picker(
        request: Request,
        q: Annotated[
            str,
            Query(
                max_length=120,
                description="按名称、技能 ID、分类或简介检索可用于 FinGPT 的投研技能",
            ),
        ] = "",
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return {"items": orch.list_available_skills(query=q)}
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/sessions")
    async def list_sessions(request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            return {"items": orch.list_sessions()}
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions", status_code=201)
    async def create_session(body: CreateHarnessSessionRequest, request: Request):
        try:
            orch = _guard_and_orchestrator(request)
            validated_as_of = validate_as_of_date(body.as_of)
            detail = orch.create_session(
                harness_id=body.harness_id,
                model=body.model,
                reasoning_effort=body.reasoning_effort,
                mode=body.mode,
                deep_research=body.deep_research,
                title=body.title,
                as_of=validated_as_of,
                pinned_skills=body.pinned_skills,
            )
            return JSONResponse(detail, status_code=201)
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/sessions/search")
    async def search_sessions(
        request: Request,
        q: str = Query(
            default="",
            max_length=200,
            description="全文检索关键词（匹配标题、对话正文、来源/标的与附件名）",
        ),
        status: Literal["active", "running", "archived", "all"] = Query(
            default="active",
            description="会话状态筛选：active / running / archived / all",
        ),
        mode: Literal["all", "quick", "deep", "agent"] = Query(
            default="all",
            description="研究模式筛选：all / quick / deep / agent",
        ),
        folder_id: str | None = Query(
            default=None,
            max_length=80,
            description="按专题文件夹 ID 过滤会话",
        ),
        limit: int = Query(default=50, ge=1, le=200, description="返回最大会话条数"),
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.get_history_store().search_sessions(
                q,
                status=status,
                mode=mode,
                folder_id=folder_id,
                limit=limit,
            )
        except StoreError as exc:
            return _error_response(exc)

    # ---- Per-Session Endpoints ----

    @api.get("/api/research/fingpt-harness/sessions/{sid}")
    async def get_session(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.detail(sid)
        except StoreError as exc:
            return _error_response(exc)

    @api.patch("/api/research/fingpt-harness/sessions/{sid}/organization")
    async def update_session_organization(
        sid: Annotated[str, Path(description="研究会话 ID")],
        body: UpdateOrganizationRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            history = orch.get_history_store()
            fields_set = body.model_fields_set
            folder_specified = "folder_id" in fields_set
            clear_folder = folder_specified and (body.folder_id is None or body.folder_id == "")
            kwargs: dict[str, object] = {
                "title": body.title if "title" in fields_set else None,
                "pinned": body.pinned if "pinned" in fields_set else None,
                "archived": body.archived if "archived" in fields_set else None,
                "clear_folder": clear_folder,
            }
            if folder_specified and not clear_folder:
                kwargs["folder_id"] = body.folder_id
            return history.update_organization(sid, **kwargs)
        except StoreError as exc:
            return _error_response(exc)

    @api.patch("/api/research/fingpt-harness/sessions/{sid}/context")
    async def update_session_context(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: UpdateContextRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            fields_set = body.model_fields_set
            validated_as_of = (
                validate_as_of_date(body.as_of)
                if (not body.clear_as_of and body.as_of is not None)
                else None
            )
            return orch.update_context(
                sid,
                pinned_skills=body.pinned_skills if "pinned_skills" in fields_set else None,
                as_of=validated_as_of,
                clear_as_of=body.clear_as_of or ("as_of" in fields_set and validated_as_of is None),
                notify_on_complete=(
                    body.notify_on_complete if "notify_on_complete" in fields_set else None
                ),
                notify_channel_ids=(
                    body.notify_channel_ids if "notify_channel_ids" in fields_set else None
                ),
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.put("/api/research/fingpt-harness/sessions/{sid}/harness")
    async def switch_session_harness(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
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
                deep_research=body.deep_research,
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/turns", status_code=202)
    async def start_turn(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: StartTurnRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            validated_as_of = validate_as_of_date(body.as_of)
            result = await orch.start_turn(
                sid,
                prompt=body.prompt,
                harness_id=body.harness_id,
                model=body.model,
                reasoning_effort=body.reasoning_effort,
                mode=body.mode,
                deep_research=body.deep_research,
                plan_first=body.plan_first,
                compare_mode=body.compare_mode,
                compare_options=(
                    body.compare_options.model_dump(mode="json", exclude_none=True)
                    if body.compare_options is not None
                    else None
                ),
                confirmed_outline=(
                    body.confirmed_outline.model_dump() if body.confirmed_outline else None
                ),
                as_of=validated_as_of,
                include_work_notes=body.include_work_notes,
                work_notes=body.work_notes,
                selected_skills=body.selected_skills,
                pinned_skills=body.pinned_skills,
                focus_selection=(
                    body.focus_selection.model_dump() if body.focus_selection is not None else None
                ),
                focus_selections=[item.model_dump() for item in body.focus_selections],
                collaboration=(
                    body.collaboration.model_dump() if body.collaboration is not None else None
                ),
                referenced_tickers=[t.model_dump() for t in body.referenced_tickers],
                referenced_materials=[m.model_dump() for m in body.referenced_materials],
                inline_tokens=[tok.model_dump(exclude_none=True) for tok in body.inline_tokens],
                request=request,
            )
            return JSONResponse(result, status_code=202)
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/compare-preview")
    async def compare_preview(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: ComparePreviewRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            orch._check_access()
            orch._assert_external_session_row(sid)
            validated_as_of = validate_as_of_date(body.as_of)
            validated_start = (
                validate_as_of_date(body.start_date) if body.start_date is not None else None
            )
            validated_end = (
                validate_as_of_date(body.end_date) if body.end_date is not None else None
            )
            if body.window == "custom" and not validated_start:
                raise HarnessRuntimeError(
                    "自定义对比区间必须指定起始日期", "invalid_compare_date_range", 422
                )
            if validated_start and validated_end and validated_start >= validated_end:
                raise HarnessRuntimeError(
                    "对比起始日期必须早于截止日期", "invalid_compare_date_range", 422
                )
            req_app = getattr(request, "app", None)
            req_state = getattr(req_app, "state", None) if req_app is not None else None
            req_research = getattr(req_state, "research", None) if req_state is not None else None
            active_research = orch._research_service or req_research
            out = await run_compare_prefetch(
                research_service=active_research,
                workspace=None,
                session_id=sid,
                referenced_tickers=[t.model_dump() for t in body.tickers],
                prompt="",
                compare_options={
                    "window": body.window,
                    "dimensions": list(body.dimensions),
                    **({"start_date": validated_start} if validated_start else {}),
                    **({"end_date": validated_end} if validated_end else {}),
                    **(
                        {"benchmark_symbol": body.benchmark_symbol.strip()}
                        if isinstance(body.benchmark_symbol, str) and body.benchmark_symbol.strip()
                        else {}
                    ),
                    **(
                        {"base_symbol": body.base_symbol.strip()}
                        if isinstance(body.base_symbol, str) and body.base_symbol.strip()
                        else {}
                    ),
                },
                as_of=validated_as_of,
            )
            if not isinstance(out, dict) or not isinstance(out.get("compare_bundle"), dict):
                raise HarnessRuntimeError(
                    "当前无法获取对比标的的数据快照", "compare_preview_unavailable", 422
                )
            return JSONResponse({"compare_bundle": out["compare_bundle"]}, status_code=200)
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/cross-review")
    async def cross_review_turn(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: CrossReviewRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            new_turn_id, start_after_seq = await orch.start_cross_review(
                sid,
                target_turn_id=body.target_turn_id,
                reviewer_harness_id=body.reviewer_harness_id,
                reviewer_model=body.reviewer_model,
                reviewer_reasoning_effort=body.reviewer_reasoning_effort,
                perspective=body.perspective,
                instructions=body.instructions,
            )
        except StoreError as exc:
            return _error_response(exc)

        async def review_stream():
            try:
                async for event_name, payload in orch.stream_session_events(
                    sid,
                    after_seq=start_after_seq,
                    turn_id=new_turn_id,
                    is_disconnected=request.is_disconnected,
                ):
                    if event_name == "heartbeat":
                        yield ": heartbeat\n\n"
                    else:
                        seq = payload.get("seq") if isinstance(payload, dict) else None
                        encoded = json.dumps(payload, ensure_ascii=False)
                        prefix = f"id: {seq}\n" if seq is not None else ""
                        yield f"{prefix}event: {event_name}\ndata: {encoded}\n\n"
            except StoreError as exc:
                log.warning("fingpt_harness_cross_review_sse_error", session_id=sid, code=exc.code)
                err_json = json.dumps(
                    {"code": exc.code, "message": str(exc)},
                    ensure_ascii=False,
                )
                yield f"event: error\ndata: {err_json}\n\n"

        return StreamingResponse(
            review_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @api.post("/api/research/fingpt-harness/sessions/{sid}/branches/{branch_id}/rerun")
    async def rerun_branch(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        branch_id: Annotated[str, Path(description="要重跑的章节子智能体分支 ID")],
        request: Request,
        body: RerunBranchRequest | None = None,
    ):
        payload = body or RerunBranchRequest()
        try:
            if request.headers.get("X-Research-User-Action") != "?1":
                log.warning(
                    "fingpt_harness_branch_rerun_user_action_missing",
                    session_id=sid,
                    branch_id=branch_id,
                )
                raise HarnessRuntimeError(
                    "单章重跑需要明确的用户点击确认",
                    "user_action_required",
                    403,
                )
            orch = _guard_and_orchestrator(request)
            target_turn_id, start_after_seq = await orch.start_branch_rerun(
                sid,
                branch_id=branch_id,
                turn_id=payload.turn_id,
                instruction=payload.instruction,
                refresh_synthesis=payload.refresh_synthesis,
            )
        except StoreError as exc:
            return _error_response(exc)

        async def rerun_stream():
            try:
                async for event_name, ev_payload in orch.stream_session_events(
                    sid,
                    after_seq=start_after_seq,
                    turn_id=target_turn_id,
                    is_disconnected=request.is_disconnected,
                ):
                    if event_name == "heartbeat":
                        yield ": heartbeat\n\n"
                    else:
                        seq = ev_payload.get("seq") if isinstance(ev_payload, dict) else None
                        encoded = json.dumps(ev_payload, ensure_ascii=False)
                        prefix = f"id: {seq}\n" if seq is not None else ""
                        yield f"{prefix}event: {event_name}\ndata: {encoded}\n\n"
            except StoreError as exc:
                log.warning(
                    "fingpt_harness_branch_rerun_sse_error",
                    session_id=sid,
                    branch_id=branch_id,
                    code=exc.code,
                )
                err_json = json.dumps(
                    {"code": exc.code, "message": str(exc)},
                    ensure_ascii=False,
                )
                yield f"event: error\ndata: {err_json}\n\n"

        return StreamingResponse(
            rerun_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @api.post("/api/research/fingpt-harness/sessions/{sid}/stop")
    async def stop_turn(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return await orch.stop_turn(sid)
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/steer")
    async def steer_turn(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: SteerTurnRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            validated_as_of = validate_as_of_date(body.as_of)
            new_turn_id, start_after_seq = await orch.steer_turn(
                sid,
                instruction=body.instruction,
                mode=body.mode,
                deep_research=body.deep_research,
                harness_id=body.harness_id,
                model=body.model,
                reasoning_effort=body.reasoning_effort,
                as_of=validated_as_of,
                selected_input_files=body.selected_input_files,
                selected_skills=body.selected_skills,
                focus_selection=(
                    body.focus_selection.model_dump() if body.focus_selection is not None else None
                ),
                focus_selections=(
                    [item.model_dump() for item in body.focus_selections]
                    if body.focus_selections
                    else None
                ),
                inline_tokens=(
                    [item.model_dump() for item in body.inline_tokens]
                    if body.inline_tokens
                    else None
                ),
            )
        except StoreError as exc:
            return _error_response(exc)

        async def steer_stream():
            try:
                async for event_name, payload in orch.stream_session_events(
                    sid,
                    after_seq=start_after_seq,
                    turn_id=new_turn_id,
                    is_disconnected=request.is_disconnected,
                ):
                    if event_name == "heartbeat":
                        yield ": heartbeat\n\n"
                    else:
                        seq = payload.get("seq") if isinstance(payload, dict) else None
                        encoded = json.dumps(payload, ensure_ascii=False)
                        prefix = f"id: {seq}\n" if seq is not None else ""
                        yield f"{prefix}event: {event_name}\ndata: {encoded}\n\n"
            except StoreError as exc:
                log.warning("fingpt_harness_steer_sse_error", session_id=sid, code=exc.code)
                err_json = json.dumps(
                    {"code": exc.code, "message": str(exc)},
                    ensure_ascii=False,
                )
                yield f"event: error\ndata: {err_json}\n\n"

        return StreamingResponse(
            steer_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @api.post("/api/research/fingpt-harness/sessions/{sid}/resume")
    async def resume_turn(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        request: Request,
        body: ResumeTurnRequest | None = None,
    ):
        payload = body or ResumeTurnRequest()
        try:
            orch = _guard_and_orchestrator(request)
            new_turn_id, start_after_seq = await orch.resume_turn(
                sid,
                harness_id=payload.harness_id,
                model=payload.model,
                reasoning_effort=payload.reasoning_effort,
                mode=payload.mode,
                deep_research=payload.deep_research,
                instruction=payload.instruction,
                selected_skills=payload.selected_skills,
            )
        except StoreError as exc:
            return _error_response(exc)

        async def resume_stream():
            try:
                async for event_name, payload in orch.stream_session_events(
                    sid,
                    after_seq=start_after_seq,
                    turn_id=new_turn_id,
                    is_disconnected=request.is_disconnected,
                ):
                    if event_name == "heartbeat":
                        yield ": heartbeat\n\n"
                    else:
                        seq = payload.get("seq") if isinstance(payload, dict) else None
                        encoded = json.dumps(payload, ensure_ascii=False)
                        prefix = f"id: {seq}\n" if seq is not None else ""
                        yield f"{prefix}event: {event_name}\ndata: {encoded}\n\n"
            except StoreError as exc:
                log.warning("fingpt_harness_resume_sse_error", session_id=sid, code=exc.code)
                err_json = json.dumps(
                    {"code": exc.code, "message": str(exc)},
                    ensure_ascii=False,
                )
                yield f"event: error\ndata: {err_json}\n\n"

        return StreamingResponse(
            resume_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @api.get("/api/research/fingpt-harness/sessions/{sid}/stream")
    async def stream_session_resumable(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        request: Request,
        after_seq: Annotated[
            int,
            Query(
                ge=0,
                description="断点续传起始事件序号（仅回放 seq 大于该值的缓冲事件并接续实时流）",
            ),
        ] = 0,
        turn_id: Annotated[
            str | None,
            Query(
                max_length=120,
                description="可选，仅回放与订阅指定研究轮次的事件流",
            ),
        ] = None,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            orch.detail(sid)
        except StoreError as exc:
            return _error_response(exc)

        async def resumable_stream():
            try:
                async for event_name, payload in orch.stream_session_events(
                    sid,
                    after_seq=after_seq,
                    turn_id=turn_id,
                    is_disconnected=request.is_disconnected,
                ):
                    if event_name == "heartbeat":
                        yield ": heartbeat\n\n"
                    else:
                        seq = payload.get("seq") if isinstance(payload, dict) else None
                        encoded = json.dumps(payload, ensure_ascii=False)
                        prefix = f"id: {seq}\n" if seq is not None else ""
                        yield f"{prefix}event: {event_name}\ndata: {encoded}\n\n"
            except StoreError as exc:
                log.warning("fingpt_harness_resumable_sse_error", session_id=sid, code=exc.code)
                err_json = json.dumps(
                    {"code": exc.code, "message": str(exc)},
                    ensure_ascii=False,
                )
                yield f"event: error\ndata: {err_json}\n\n"

        return StreamingResponse(
            resumable_stream(),
            media_type="text/event-stream",
            headers={
                "Cache-Control": "no-store",
                "X-Accel-Buffering": "no",
            },
        )

    @api.get("/api/research/fingpt-harness/sessions/{sid}/events")
    async def stream_events(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        request: Request,
    ):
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
                        seq = payload.get("seq") if isinstance(payload, dict) else None
                        encoded = json.dumps(payload, ensure_ascii=False)
                        prefix = f"id: {seq}\n" if seq is not None else ""
                        yield f"{prefix}event: {event_name}\ndata: {encoded}\n\n"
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

    # ---- Attachments, Library References & Structured File Preview ----

    @api.post("/api/research/fingpt-harness/sessions/{sid}/uploads", status_code=201)
    async def upload_session_files(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        files: list[UploadFile],
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            if not files:
                raise HarnessRuntimeError("请至少选择一个上传文件", "empty_upload", 422)
            if len(files) > MAX_UPLOAD_FILES:
                raise HarnessRuntimeError(
                    f"单次最多上传 {MAX_UPLOAD_FILES} 个文件", "upload_count_limit", 422
                )
            payloads: list[tuple[str, bytes]] = []
            for upload in files:
                try:
                    chunks: list[bytes] = []
                    total = 0
                    while chunk := await upload.read(1024 * 1024):
                        total += len(chunk)
                        if total > MAX_UPLOAD_FILE_BYTES:
                            raise HarnessRuntimeError(
                                "单文件大小超过 30 MB 上限", "upload_too_large", 413
                            )
                        chunks.append(chunk)
                    payloads.append((upload.filename or "upload.bin", b"".join(chunks)))
                finally:
                    await upload.close()
            result = orch.upload_files(sid, payloads)
            return JSONResponse(result, status_code=201)
        except StoreError as exc:
            return _error_response(exc)

    @api.patch("/api/research/fingpt-harness/sessions/{sid}/inputs/{rel_path:path}")
    async def toggle_input_inclusion(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        rel_path: Annotated[
            str, Path(description="会话输入材料相对路径（uploads/ 或 references/）")
        ],
        body: ToggleInputRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.set_input_included(sid, rel_path, body.included_in_turn)
        except StoreError as exc:
            return _error_response(exc)

    @api.delete("/api/research/fingpt-harness/sessions/{sid}/inputs/{rel_path:path}")
    async def delete_input_file(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        rel_path: Annotated[str, Path(description="要移除的会话输入材料相对路径")],
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.remove_input(sid, rel_path)
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/references", status_code=201)
    async def add_library_reference(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: AddLibraryReferenceRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            research = getattr(request.app.state, "research", None)
            result = await orch.add_library_reference(
                sid,
                source_type=body.source_type,
                source_id=body.source_id,
                version=body.version,
                title=body.title,
                request=request,
                research_service=research,
            )
            return JSONResponse(result, status_code=201)
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/sessions/{sid}/files")
    async def list_files(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return {"items": orch.list_workspace_files(sid)}
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/sessions/{sid}/file-preview")
    async def preview_file_by_query(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        path: Annotated[
            str,
            Query(
                min_length=1,
                max_length=512,
                description="会话工作区内的相对文件路径",
            ),
        ],
        request: Request,
        sheet: Annotated[
            str | None,
            Query(
                max_length=120,
                description="Excel 工作簿的指定工作表名（可选，默认首表）",
            ),
        ] = None,
        max_rows: Annotated[
            int,
            Query(
                ge=1,
                le=500,
                description="CSV/Excel 表格预览返回的最大数据行数",
            ),
        ] = 200,
        max_cols: Annotated[
            int,
            Query(
                ge=1,
                le=100,
                description="CSV/Excel 表格预览返回的最大列数",
            ),
        ] = 50,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.structured_preview(
                sid,
                path,
                sheet=sheet,
                max_rows=max_rows,
                max_cols=max_cols,
            )
        except StoreError as exc:
            return _error_response(exc)

    # IMPORTANT: `/preview` route MUST precede the catch-all `/files/{rel_path:path}` route!
    @api.get("/api/research/fingpt-harness/sessions/{sid}/files/{rel_path:path}/preview")
    async def preview_file_structured(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        rel_path: Annotated[str, Path(description="会话工作区内的相对文件路径")],
        request: Request,
        sheet: Annotated[
            str | None,
            Query(
                max_length=120,
                description="Excel 工作簿的指定工作表名（可选，默认首表）",
            ),
        ] = None,
        max_rows: Annotated[
            int,
            Query(
                ge=1,
                le=500,
                description="CSV/Excel 表格预览返回的最大数据行数",
            ),
        ] = 200,
        max_cols: Annotated[
            int,
            Query(
                ge=1,
                le=100,
                description="CSV/Excel 表格预览返回的最大列数",
            ),
        ] = 50,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.structured_preview(
                sid,
                rel_path,
                sheet=sheet,
                max_rows=max_rows,
                max_cols=max_cols,
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/sessions/{sid}/files/{rel_path:path}")
    async def get_file(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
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

    # ---- Dual Work Notes Endpoints ----

    @api.get("/api/research/fingpt-harness/sessions/{sid}/notes")
    async def get_session_notes(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.get_notes(sid)
        except StoreError as exc:
            return _error_response(exc)

    @api.put("/api/research/fingpt-harness/sessions/{sid}/notes")
    async def put_session_notes(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: UpdateNotesRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.update_notes(
                sid,
                content=body.content,
                inject_to_context=body.inject_to_context,
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/notes/excerpt")
    async def post_note_excerpt(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: AppendNoteExcerptRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            return orch.append_note_excerpt(
                sid,
                text=body.text,
                source_label=body.source_label,
                source_id=body.source_id,
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.get("/api/research/fingpt-harness/sessions/{sid}/notes/export")
    async def export_session_notes(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        request: Request,
        format: Literal["md", "docx"] = Query(
            default="md",
            description="个人研究笔记导出格式：md 或 docx",
        ),
    ):
        try:
            orch = _guard_and_orchestrator(request)
            data, media_type, filename = orch.export_notes(sid, fmt=format)
            encoded = quote(filename)
            return Response(
                content=data,
                media_type=media_type,
                headers={
                    "Content-Disposition": (
                        f"attachment; filename=\"notes.{format}\"; filename*=UTF-8''{encoded}"
                    )
                },
            )
        except StoreError as exc:
            return _error_response(exc)

    return api


router = create_router()
