"""FastAPI export routes for FinGPT M3 (`/api/research/fingpt-harness/sessions/{sid}/export`)."""

from __future__ import annotations

from collections.abc import Callable
from typing import Annotated, Literal
from urllib.parse import quote

from fastapi import APIRouter, Path, Request
from fastapi.responses import JSONResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from ..store import StoreError
from .events import HarnessRuntimeError
from .exporters import export_session_deliverable
from .orchestrator import FinGPTHarnessOrchestrator, require_external_harness_access

log = get_logger(__name__)


class ExportSessionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    format: Literal["docx", "pdf", "zip", "md"]
    scope: Literal["report", "notes"] = "report"
    turn_id: str | None = Field(default=None, max_length=120)
    title: str | None = Field(default=None, max_length=200)
    markdown: str | None = Field(default=None, max_length=500_000)
    include_charts: bool = True
    include_datahub_csv: bool = True
    zip_formats: list[Literal["md", "docx", "pdf"]] = Field(
        default_factory=lambda: ["md", "docx", "pdf"],
        min_length=1,
        max_length=3,
    )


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
    return orch


def create_fingpt_export_router(
    orchestrator_resolver: Callable[[Request], FinGPTHarnessOrchestrator] | None = None,
) -> APIRouter:
    """Create the FinGPT M3 server-side export router (DOCX, A4 PDF, ZIP bundle, MD)."""
    api = APIRouter(
        prefix="/api/research/fingpt-harness",
        tags=["research-fingpt-harness-export"],
    )
    resolve = orchestrator_resolver or _default_orchestrator_resolver

    def _guard_and_orchestrator(request: Request) -> FinGPTHarnessOrchestrator:
        research = getattr(request.app.state, "research", None)
        service_only = (
            bool(getattr(research, "service_only", False)) if research is not None else False
        )
        require_external_harness_access(service_only=service_only)
        return resolve(request)

    @api.post("/sessions/{sid}/export")
    async def export_session(
        sid: Annotated[str, Path(description="外置 Harness 研究会话 ID")],
        body: ExportSessionRequest,
        request: Request,
    ):
        try:
            orch = _guard_and_orchestrator(request)
            artifact = export_session_deliverable(
                orch,
                sid,
                fmt=body.format,
                scope=body.scope,
                turn_id=body.turn_id,
                title=body.title,
                markdown=body.markdown,
                include_charts=body.include_charts,
                include_datahub_csv=body.include_datahub_csv,
                zip_formats=body.zip_formats,
            )
            encoded_name = quote(artifact.filename)
            return Response(
                content=artifact.data,
                media_type=artifact.media_type,
                headers={
                    "Content-Disposition": (
                        f'attachment; filename="{artifact.ascii_filename}"; '
                        f"filename*=UTF-8''{encoded_name}"
                    ),
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "private, no-store",
                    "X-FinGPT-Export-Format": artifact.fmt,
                    "X-FinGPT-Export-Charts": str(artifact.chart_count),
                    "X-FinGPT-Export-Sources": str(artifact.source_count),
                },
            )
        except StoreError as exc:
            log.warning(
                "fingpt_export_rejected",
                session_id=sid,
                format=body.format,
                code=exc.code,
                status=exc.status,
            )
            return _error_response(exc)

    return api


router = create_fingpt_export_router()
