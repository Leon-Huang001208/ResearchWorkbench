"""FastAPI router for Deterministic K-Line Structure & White-Box PIT Penetration.

Endpoints under ``/api/research/f5-kline``:
- ``GET /api/research/f5-kline/{symbol}/ai-draw?lookback=250&as_of=&layers=all``
- ``POST /api/research/f5-kline/{symbol}/ai-draw``

Security & contract guarantees:
- Fail-closed 403 authentication via ``resolve_request_principal(request)``.
- ``Cache-Control: private, no-store`` on every response.
- 404 when symbol has no real OHLCV rows (or none ``<= as_of``).
- 422 on invalid parameters (invalid symbol, invalid date, bad lookback, unknown layers).
"""

from __future__ import annotations

import logging
from typing import Annotated, Any

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .engine import (
    DEFAULT_DATA_PATHS,
    DataSourcePaths,
    KlineAnnotatorError,
    analyze_symbol_kline,
)

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/f5-kline", tags=["rsi-kline-annotator"])

SymbolParam = Annotated[str, Path(min_length=1, max_length=32, description="证券或指数代码")]


class KlineAiDrawRequestBody(BaseModel):
    """POST payload for deterministic 0-Token K-line annotation."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    lookback: int = Field(default=250, ge=30, le=1000)
    as_of: str | None = Field(default=None, max_length=16)
    prompt: str | None = Field(default=None, max_length=500)
    layers: str | list[str] | None = Field(default="all")

    @field_validator("lookback", mode="before")
    @classmethod
    def _reject_bool_lookback(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("lookback 不能为布尔值")
        return value


def _require_principal(request: Request, response: Response) -> str:
    """Fail-closed account authentication matching Research Web multi-tenant contract."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        log.warning("f5_kline_identity_unresolved")
        raise StoreError("无法核实当前账号", "kline_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("f5_kline_identity_rejected auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "kline_identity_required", 403)

    state_user = getattr(request.state, "user", None)
    if state_user is not None and getattr(state_user, "enabled", True) is False:
        log.warning("f5_kline_user_disabled owner=%s", owner)
        raise StoreError("当前账号已停用", "kline_user_disabled", 403)

    return owner


def _resolve_data_paths(request: Request) -> DataSourcePaths:
    override = getattr(request.app.state, "kline_data_paths", None)
    if isinstance(override, DataSourcePaths):
        return override
    return DEFAULT_DATA_PATHS


@router.get("/{symbol}/ai-draw", summary="0 Token 确定性 K 线结构与白盒 PIT 择时标注")
def get_kline_ai_draw(
    symbol: SymbolParam,
    request: Request,
    response: Response,
    lookback: int = Query(default=250, ge=30, le=1000, description="日线回看窗口（30–1000）"),
    as_of: str | None = Query(
        default=None,
        max_length=16,
        description="严格 PIT 截止日期 YYYY-MM-DD（空则截至最新交易日）",
    ),
    layers: str = Query(
        default="all",
        max_length=200,
        description="逗号分隔图层过滤或 all",
    ),
) -> dict[str, Any]:
    """Compute deterministic K-line structures, indicators, timing zones, and PIT accuracy."""
    owner = _require_principal(request, response)
    data_paths = _resolve_data_paths(request)
    try:
        return analyze_symbol_kline(
            symbol,
            lookback=lookback,
            as_of=as_of,
            layers=layers,
            prompt=None,
            data_paths=data_paths,
        )
    except KlineAnnotatorError as exc:
        log.warning(
            "f5_kline_get_error owner=%s symbol=%s code=%s status=%d",
            owner,
            symbol,
            exc.code,
            exc.status,
        )
        raise StoreError(str(exc), exc.code, exc.status) from exc


@router.post("/{symbol}/ai-draw", summary="0 Token 指令筛选 K 线结构与白盒 PIT 择时标注")
def post_kline_ai_draw(
    symbol: SymbolParam,
    body: KlineAiDrawRequestBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    """Compute deterministic K-line annotations honoring zero-token prompt keyword filters."""
    owner = _require_principal(request, response)
    data_paths = _resolve_data_paths(request)
    try:
        return analyze_symbol_kline(
            symbol,
            lookback=body.lookback,
            as_of=body.as_of,
            layers=body.layers,
            prompt=body.prompt,
            data_paths=data_paths,
        )
    except KlineAnnotatorError as exc:
        log.warning(
            "f5_kline_post_error owner=%s symbol=%s code=%s status=%d",
            owner,
            symbol,
            exc.code,
            exc.status,
        )
        raise StoreError(str(exc), exc.code, exc.status) from exc
