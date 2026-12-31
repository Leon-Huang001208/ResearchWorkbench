"""Centralized FastAPI exception handlers for Research Web."""

from __future__ import annotations

from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from core.observability import get_logger

from ..asset_workspace import AssetWorkspaceError
from ..capabilities.models import CapabilityError
from ..client import RuntimeFailure
from ..frameworks.base import FrameworkError
from ..hot_service import HotWebError
from ..local_integrations import LocalIntegrationError
from ..mcp_registry import RegistryError
from ..p3_platform import PlatformV3Error
from ..report_studio import ReportStudioError
from ..report_workflows.models import WorkflowError
from ..runtime_telemetry import bind_request_logger
from ..store import StoreError
from ..tabbit import TabbitError
from ..task_backpressure import (
    BackpressureRejectedError,
    backpressure_error_payload,
    retry_after_header_value,
)

log = get_logger(__name__)


def register_exception_handlers(app: FastAPI) -> None:
    """Attach all domain, validation, backpressure, and fallback exception handlers."""

    @app.exception_handler(BackpressureRejectedError)
    async def backpressure_rejected_error(
        request: Request, exc: BackpressureRejectedError
    ) -> JSONResponse:
        retry_after = retry_after_header_value(exc)
        log.warning(
            "research_api_backpressure_rejected",
            path=request.url.path,
            lane=exc.lane,
            retry_after=retry_after,
            active=exc.active,
            queued=exc.queued,
        )
        return JSONResponse(
            backpressure_error_payload(exc),
            status_code=503,
            headers={"Retry-After": retry_after},
        )

    @app.exception_handler(RuntimeFailure)
    async def runtime_error(request: Request, exc: RuntimeFailure) -> JSONResponse:
        return JSONResponse({"error": {"code": exc.code, "message": str(exc)}}, status_code=503)

    @app.exception_handler(StoreError)
    async def store_error(request: Request, exc: StoreError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(HotWebError)
    async def hot_error(request: Request, exc: HotWebError) -> JSONResponse:
        log.warning("hot_web_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(FrameworkError)
    async def framework_error(request: Request, exc: FrameworkError) -> JSONResponse:
        log.warning("framework_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(AssetWorkspaceError)
    async def asset_workspace_error(request: Request, exc: AssetWorkspaceError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": "asset_workspace_error", "message": str(exc)}},
            status_code=exc.status,
        )

    @app.exception_handler(ReportStudioError)
    async def report_studio_error(request: Request, exc: ReportStudioError) -> JSONResponse:
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(WorkflowError)
    async def report_workflow_error(request: Request, exc: WorkflowError) -> JSONResponse:
        log.warning("report_workflow_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(CapabilityError)
    async def capability_error(request: Request, exc: CapabilityError) -> JSONResponse:
        log.warning("capability_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(TabbitError)
    async def tabbit_error(request: Request, exc: TabbitError) -> JSONResponse:
        log.warning("tabbit_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(LocalIntegrationError)
    async def local_integration_error(request: Request, exc: LocalIntegrationError) -> JSONResponse:
        log.warning("local_integration_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(RegistryError)
    async def mcp_registry_error(request: Request, exc: RegistryError) -> JSONResponse:
        log.warning("mcp_registry_request_rejected", code=exc.code)
        return JSONResponse(
            {"error": {"code": exc.code, "message": str(exc)}}, status_code=exc.status
        )

    @app.exception_handler(PlatformV3Error)
    async def platform_v3_error(request: Request, exc: PlatformV3Error) -> JSONResponse:
        log.warning("platform_v3_request_rejected", code=exc.code)
        payload: dict[str, Any] = {"code": exc.code, "message": str(exc)}
        if exc.details:
            payload["details"] = exc.details
        return JSONResponse({"error": payload}, status_code=exc.status)

    @app.exception_handler(RequestValidationError)
    async def validation_error(request: Request, exc: RequestValidationError) -> JSONResponse:
        # Pydantic's default error includes rejected input, potentially an API key.
        return JSONResponse(
            {"error": {"code": "invalid_request", "message": "请求字段格式不正确"}}, status_code=422
        )

    @app.exception_handler(Exception)
    async def internal_error(request: Request, exc: Exception) -> JSONResponse:
        bind_request_logger(log, getattr(request.state, "request_id", None)).error(
            "research_api_failed", path=request.url.path, error_type=type(exc).__name__
        )
        return JSONResponse(
            {"error": {"code": "internal_error", "message": "请求处理失败，请查看本地日志"}},
            status_code=500,
        )
