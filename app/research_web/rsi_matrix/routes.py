"""FastAPI router for the 600-Question RSI Traceability Matrix & Runtime Self-Audit."""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .audit_runner import query_rsi600_questions, run_live_rsi600_audit
from .catalog import PILLAR_BY_ID

router = APIRouter(prefix="/api/research/rsi-matrix", tags=["rsi-600-matrix"])
log = logging.getLogger(__name__)


def _resolve_store_and_owner(request: Request, response: Response) -> tuple[Any, str]:
    """Fail-closed account resolver matching Research Web multi-tenant auth contract."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        log.warning("rsi_matrix_identity_unresolved")
        raise StoreError("无法核实当前账号", "rsi_matrix_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("rsi_matrix_identity_rejected", extra={"auth_source": principal.auth_source})
        raise StoreError("无法核实当前账号", "rsi_matrix_identity_required", 403)

    state_user = getattr(request.state, "user", None)
    if state_user is not None and getattr(state_user, "enabled", True) is False:
        log.warning("rsi_matrix_user_disabled")
        raise StoreError("当前账号已停用", "rsi_matrix_user_disabled", 403)

    research = getattr(request.app.state, "research", None)
    store = getattr(research, "store", None) if research is not None else None
    if store is None:
        log.error("rsi_matrix_store_unavailable")
        raise StoreError("研究存储尚未就绪", "rsi_matrix_store_unavailable", 503)

    return store, owner


@router.get("/audit", summary="获取 600 项 RSI 决定八大支柱实时运行自检报告")
def get_rsi600_audit(request: Request, response: Response) -> dict[str, Any]:
    """Return full 8-pillar traceability summary and read-only live runtime audit."""
    store, owner = _resolve_store_and_owner(request, response)
    return run_live_rsi600_audit(store, owner=owner)


@router.get("/questions", summary="检索与分页浏览全部 Q1–Q600 决定追溯台账")
def get_rsi600_questions(
    request: Request,
    response: Response,
    pillar: str | None = Query(
        default=None,
        max_length=64,
        description="按八大支柱 ID 筛选（如 pillar_1_m1_m7_core）",
    ),
    status: Literal["implemented_verified", "boundary_guarded", "missing_module"] | None = Query(
        default=None,
        description="按实时状态筛选：implemented_verified / boundary_guarded / missing_module",
    ),
    q: str | None = Query(
        default=None,
        max_length=200,
        description="按问题编号、主题、需求含义、模块名或护栏说明模糊搜索",
    ),
    limit: int = Query(
        default=50,
        ge=1,
        le=600,
        description="每页返回条数（1–600）",
    ),
    offset: int = Query(
        default=0,
        ge=0,
        description="分页偏移量（从 0 开始）",
    ),
) -> dict[str, Any]:
    """Return paginated, searchable Q1–Q600 traceability ledger with live module status."""
    store, owner = _resolve_store_and_owner(request, response)
    if pillar is not None and pillar.strip() and pillar.strip() not in PILLAR_BY_ID:
        raise StoreError(
            f"未知支柱标识：{pillar.strip()}",
            "rsi_matrix_invalid_pillar",
            400,
        )
    try:
        return query_rsi600_questions(
            store,
            owner=owner,
            pillar=pillar,
            status=status,
            q=q,
            limit=limit,
            offset=offset,
        )
    except ValueError as exc:
        raise StoreError(str(exc), "rsi_matrix_invalid_query", 400) from exc
