"""FastAPI routes for FinGPT M3 cross-module linkages (`/api/research/fingpt-harness/*`)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Literal

from fastapi import APIRouter, Path, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..store import StoreError
from .events import HarnessRuntimeError
from .linkages import SETTINGS_KNOWLEDGE_ROUTE, FinGPTLinkageService
from .orchestrator import FinGPTHarnessOrchestrator, require_external_harness_access

log = get_logger(__name__)

__all__ = [
    "AutomationPrefillRequest",
    "HandoffReportProjectRequest",
    "SaveKnowledgeRequest",
    "SendDeliveryRequest",
    "create_fingpt_linkage_router",
    "router",
]


class SaveKnowledgeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    scope: Literal["report", "notes"] = "report"
    turn_id: str | None = Field(default=None, max_length=120)
    kb_id: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=160)
    markdown: str | None = Field(default=None, max_length=2_000_000)


class SendDeliveryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    channel_ids: list[str] = Field(..., min_length=1, max_length=10)
    turn_id: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=160)
    summary: str | None = Field(default=None, max_length=4000)
    attachment_format: Literal["none", "md", "docx", "pdf", "zip"] = "none"


class HandoffReportProjectRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: str | None = Field(default=None, max_length=120)
    turn_id: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=160)
    markdown: str | None = Field(default=None, max_length=2_000_000)
    attach_workspace_charts: bool = False


class AutomationPrefillRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    turn_id: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=160)
    prompt: str | None = Field(default=None, max_length=16000)
    schedule_kind: Literal["daily", "weekly", "monthly", "once"] = "weekly"


def _error_response(exc: StoreError) -> JSONResponse:
    error_body: dict[str, object] = {
        "code": exc.code,
        "message": str(exc),
    }
    if str(exc.code or "").startswith(("knowledge_", "weknora_")):
        error_body["settings_route"] = SETTINGS_KNOWLEDGE_ROUTE
    return JSONResponse({"error": error_body}, status_code=exc.status)


def _require_user_action(request: Request) -> None:
    if request.headers.get("X-Research-User-Action") != "?1":
        log.warning("fingpt_linkage_user_action_missing")
        raise HarnessRuntimeError(
            "此跨模块沉淀操作需要明确的用户点击确认",
            "user_action_required",
            403,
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


def create_fingpt_linkage_router(
    orchestrator_resolver: Callable[[Request], FinGPTHarnessOrchestrator] | None = None,
    *,
    linkage_service: FinGPTLinkageService | None = None,
) -> APIRouter:
    """Create the FinGPT M3 cross-module linkage APIRouter (`/api/research/fingpt-harness/*`)."""
    api = APIRouter(tags=["fingpt-harness-linkages"])
    resolve_orch = orchestrator_resolver or _default_orchestrator_resolver
    service = linkage_service or FinGPTLinkageService()

    def _guard(request: Request) -> tuple[FinGPTHarnessOrchestrator, object]:
        research = getattr(request.app.state, "research", None)
        require_external_harness_access(service_only=bool(getattr(research, "service_only", False)))
        orch = resolve_orch(request)
        if research is None:
            research = getattr(orch, "_research_service", None)
        return orch, research

    @api.get("/api/research/fingpt-harness/linkages/targets")
    async def list_linkage_targets(request: Request):
        try:
            _orch, research = _guard(request)
            return service.list_targets(research)
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/linkages/save-knowledge")
    async def save_session_to_knowledge(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: SaveKnowledgeRequest,
        request: Request,
    ):
        try:
            orch, research = _guard(request)
            _require_user_action(request)
            return await service.save_to_knowledge(
                orch,
                research,
                sid,
                scope=body.scope,
                turn_id=body.turn_id,
                kb_id=body.kb_id,
                title=body.title,
                markdown=body.markdown,
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/linkages/send-delivery")
    async def send_session_to_delivery(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: SendDeliveryRequest,
        request: Request,
    ):
        try:
            orch, research = _guard(request)
            _require_user_action(request)
            return await service.send_to_delivery(
                orch,
                research,
                sid,
                channel_ids=body.channel_ids,
                turn_id=body.turn_id,
                title=body.title,
                summary=body.summary,
                attachment_format=body.attachment_format,
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/linkages/handoff-report-project")
    async def handoff_session_to_report_project(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: HandoffReportProjectRequest,
        request: Request,
    ):
        try:
            orch, research = _guard(request)
            _require_user_action(request)
            return service.handoff_report_project(
                orch,
                research,
                sid,
                workflow_id=body.workflow_id,
                turn_id=body.turn_id,
                title=body.title,
                markdown=body.markdown,
                attach_workspace_charts=body.attach_workspace_charts,
            )
        except StoreError as exc:
            return _error_response(exc)

    @api.post("/api/research/fingpt-harness/sessions/{sid}/linkages/automation-prefill")
    async def build_session_automation_prefill(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: AutomationPrefillRequest,
        request: Request,
    ):
        try:
            orch, _research = _guard(request)
            return service.build_automation_prefill(
                orch,
                sid,
                turn_id=body.turn_id,
                title=body.title,
                prompt=body.prompt,
                schedule_kind=body.schedule_kind,
            )
        except StoreError as exc:
            return _error_response(exc)

    return api


router = create_fingpt_linkage_router()
