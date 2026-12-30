"""HTTP routes for DataHub Tool-Contract RSI (Recursive Self-Improvement).

Mounted at ``/api/research/datahub/rsi/*``:
- Every write endpoint requires ``X-Research-User-Action: ?1`` and ``Content-Length <= 64 KiB``.
- Uses strict lazy SQLite initialization via ``DataHubRSIService`` (zero filesystem I/O at import/startup).
- Medium/high-risk contract proposals always require explicit user approval before activation.
"""

from __future__ import annotations

import pathlib
from typing import Any

from fastapi import APIRouter, Path, Query, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from starlette.concurrency import run_in_threadpool

from core.observability import get_logger

from .contract_policy import register_rsi_overlay_provider
from .rsi.models import RsiError
from .rsi.service import DataHubRSIService

log = get_logger(__name__)
router = APIRouter(prefix="/api/research/datahub/rsi", tags=["datahub-rsi"])

MAX_WRITE_BYTES = 64 * 1024


class _StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class EvaluateCycleRequest(_StrictModel):
    auto_apply_low_risk: bool = True
    min_occurrences: int = Field(default=2, ge=1, le=100)
    actor: str = Field(default="user", min_length=1, max_length=96)


class ProposalDecisionRequest(_StrictModel):
    actor: str = Field(default="user", min_length=1, max_length=96)
    rationale: str = Field(default="", max_length=1000)


def _error(code: str, message: str, status: int) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _enforce_write_guard(request: Request) -> JSONResponse | None:
    if request.headers.get("X-Research-User-Action") != "?1":
        log.warning("datahub_rsi_explicit_action_missing", path=request.url.path)
        return _error(
            "explicit_user_action_required",
            "需要明确用户操作（X-Research-User-Action: ?1）",
            403,
        )
    length = request.headers.get("content-length", "")
    if length and length.isdecimal() and int(length) > MAX_WRITE_BYTES:
        log.warning("datahub_rsi_request_too_large", path=request.url.path)
        return _error("rsi_request_too_large", "请求体超过 64 KiB 上限", 413)
    return None


def get_or_init_rsi_service(app_or_root: Any) -> DataHubRSIService:
    """Return or lazily attach a ``DataHubRSIService`` and register its overlay provider.

    Accepts a FastAPI ``Request``, a FastAPI/Starlette ``app``, a ``ResearchService``-like
    object, or a filesystem root ``Path``/``str``. Never performs SQLite or filesystem I/O
    during initialization.
    """
    if isinstance(app_or_root, (pathlib.Path, str)):
        root = pathlib.Path(app_or_root)
        svc = DataHubRSIService(root / "datahub-rsi" / "datahub_rsi.sqlite3")
        register_rsi_overlay_provider(svc.get_overlay_snapshot)
        return svc

    app_obj = (
        app_or_root.app
        if hasattr(app_or_root, "app") and hasattr(app_or_root.app, "state")
        else (app_or_root if hasattr(app_or_root, "state") else None)
    )
    if app_obj is not None:
        existing = getattr(app_obj.state, "datahub_rsi", None)
        if isinstance(existing, DataHubRSIService):
            register_rsi_overlay_provider(existing.get_overlay_snapshot)
            return existing
        research = getattr(app_obj.state, "research", None)
        research_existing = getattr(research, "datahub_rsi", None) if research is not None else None
        if isinstance(research_existing, DataHubRSIService):
            app_obj.state.datahub_rsi = research_existing
            register_rsi_overlay_provider(research_existing.get_overlay_snapshot)
            return research_existing
        root = pathlib.Path(
            getattr(
                getattr(research, "store", None),
                "root",
                pathlib.Path.cwd() / ".datahub-rsi",
            )
        )
        svc = DataHubRSIService(root / "datahub-rsi" / "datahub_rsi.sqlite3")
        app_obj.state.datahub_rsi = svc
        if research is not None:
            try:
                research.datahub_rsi = svc
            except (AttributeError, TypeError):
                pass
        register_rsi_overlay_provider(svc.get_overlay_snapshot)
        return svc

    existing_direct = getattr(app_or_root, "datahub_rsi", None)
    if isinstance(existing_direct, DataHubRSIService):
        register_rsi_overlay_provider(existing_direct.get_overlay_snapshot)
        return existing_direct
    root = pathlib.Path(
        getattr(
            getattr(app_or_root, "store", None),
            "root",
            pathlib.Path.cwd() / ".datahub-rsi",
        )
    )
    svc = DataHubRSIService(root / "datahub-rsi" / "datahub_rsi.sqlite3")
    try:
        app_or_root.datahub_rsi = svc
    except (AttributeError, TypeError):
        pass
    register_rsi_overlay_provider(svc.get_overlay_snapshot)
    return svc


def _rsi_service(request: Request) -> DataHubRSIService:
    return get_or_init_rsi_service(request)


def _wrap_collection(result: Any) -> dict[str, Any]:
    if isinstance(result, dict) and "items" in result:
        items = result["items"]
        count = result.get("count", len(items) if isinstance(items, list) else 0)
        return {**result, "count": count}
    items_list = list(result) if isinstance(result, (list, tuple)) else []
    return {"items": items_list, "count": len(items_list)}


@router.get("/status")
async def get_rsi_status(request: Request) -> Any:
    """查看 DataHub 工具契约自进化（RSI）汇总状态与高频摩擦工具榜（惰性只读）。"""
    svc = _rsi_service(request)
    try:
        return await run_in_threadpool(svc.get_status)
    except RsiError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.get("/telemetry")
async def list_rsi_telemetry(
    request: Request,
    tool_name: str | None = Query(default=None, max_length=120),
    outcome: str | None = Query(default=None, max_length=48),
    limit: int = Query(default=50, ge=1, le=500),
) -> Any:
    """查询 DataHub 工具调用摩擦遥测记录（惰性只读）。"""
    svc = _rsi_service(request)
    try:
        result = await run_in_threadpool(
            lambda: svc.get_telemetry(tool_name=tool_name, outcome=outcome, limit=limit)
        )
        return _wrap_collection(result)
    except RsiError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.get("/proposals")
async def list_rsi_proposals(
    request: Request,
    status: str | None = Query(default=None, max_length=48),
    tool_name: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=100, ge=1, le=500),
) -> Any:
    """列出工具契约自进化提案与已生效/已回滚规则。"""
    svc = _rsi_service(request)
    try:
        result = await run_in_threadpool(
            lambda: svc.list_proposals(status=status, tool_name=tool_name, limit=limit)
        )
        return _wrap_collection(result)
    except RsiError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/evaluate")
async def evaluate_rsi_cycle(
    request: Request,
    body: EvaluateCycleRequest | None = None,
) -> Any:
    """运行一轮工具契约摩擦聚类诊断、沙箱回放验证与低风险提案自动激活。

    必须发送 ``X-Research-User-Action: ?1`` 且请求体不超过 64 KiB。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    req = body or EvaluateCycleRequest()
    svc = _rsi_service(request)
    try:
        return await run_in_threadpool(
            lambda: svc.evaluate_cycle(
                auto_apply_low_risk=req.auto_apply_low_risk,
                min_occurrences=req.min_occurrences,
                actor=req.actor,
            )
        )
    except RsiError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/proposals/{proposal_id}/approve")
async def approve_rsi_proposal(
    request: Request,
    proposal_id: str = Path(min_length=1, max_length=128),
    body: ProposalDecisionRequest | None = None,
) -> Any:
    """显式批准待审批的契约自进化提案并激活热更新。

    必须发送 ``X-Research-User-Action: ?1`` 且请求体不超过 64 KiB。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    req = body or ProposalDecisionRequest()
    svc = _rsi_service(request)
    try:
        return await run_in_threadpool(
            lambda: svc.approve_proposal(
                proposal_id,
                actor=req.actor,
                rationale=req.rationale,
            )
        )
    except RsiError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/proposals/{proposal_id}/reject")
async def reject_rsi_proposal(
    request: Request,
    proposal_id: str = Path(min_length=1, max_length=128),
    body: ProposalDecisionRequest | None = None,
) -> Any:
    """拒绝待审批的契约自进化提案。

    必须发送 ``X-Research-User-Action: ?1`` 且请求体不超过 64 KiB。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    req = body or ProposalDecisionRequest()
    svc = _rsi_service(request)
    try:
        return await run_in_threadpool(
            lambda: svc.reject_proposal(
                proposal_id,
                actor=req.actor,
                rationale=req.rationale,
            )
        )
    except RsiError as exc:
        return _error(exc.code, exc.message, exc.status_code)


@router.post("/proposals/{proposal_id}/rollback")
async def rollback_rsi_proposal(
    request: Request,
    proposal_id: str = Path(min_length=1, max_length=128),
    body: ProposalDecisionRequest | None = None,
) -> Any:
    """一键回滚已生效的契约自进化规则，立即撤销对应热更新。

    必须发送 ``X-Research-User-Action: ?1`` 且请求体不超过 64 KiB。
    """
    denied = _enforce_write_guard(request)
    if denied is not None:
        return denied
    req = body or ProposalDecisionRequest()
    svc = _rsi_service(request)
    try:
        return await run_in_threadpool(
            lambda: svc.rollback_proposal(
                proposal_id,
                actor=req.actor,
                rationale=req.rationale,
            )
        )
    except RsiError as exc:
        return _error(exc.code, exc.message, exc.status_code)


__all__ = ["MAX_WRITE_BYTES", "get_or_init_rsi_service", "router"]
