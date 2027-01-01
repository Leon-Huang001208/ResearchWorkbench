"""FastAPI router for Read-Only Local Real Data Bridge (`/api/research/rsi-live-bridge`).

Re-resolves the authenticated principal on every request using the exact same
fail-closed contract as `rsi_autopilot/routes.py` and sets `Cache-Control: private, no-store`.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from . import pit_adapters

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/rsi-live-bridge", tags=["rsi-live-bridge"])


def _resolve_store_and_owner(request: Request, response: Response) -> tuple[Any, str]:
    """Fail-closed owner & store resolution matching `rsi_autopilot.routes`."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "live_bridge_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("rsi_live_bridge_identity_required auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "live_bridge_identity_required", 403)

    return request.app.state.research.store, owner


class CompanyPrefillBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    symbol: str = Field(min_length=1, max_length=64)
    as_of: str | None = Field(default=None, max_length=32)


class SectorRotationLiveBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    months: int = Field(default=24, ge=2, le=120)
    top_k: int = Field(default=3, ge=1, le=15)
    fee_bps: float = Field(default=15.0, ge=0.0, le=500.0)
    weighting_mode: Literal["equal", "score_weighted"] = "equal"
    run_backtest: bool = True

    @field_validator("months", "top_k", "fee_bps", mode="before")
    @classmethod
    def _reject_bool_number(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值参数不能为布尔值")
        return value


@router.get("/status")
def get_live_bridge_status(request: Request, response: Response) -> dict[str, Any]:
    store, _owner = _resolve_store_and_owner(request, response)
    return pit_adapters.probe_live_data_sources(store)


@router.post("/company/prefill")
def post_company_prefill(
    body: CompanyPrefillBody, request: Request, response: Response
) -> dict[str, Any]:
    store, _owner = _resolve_store_and_owner(request, response)
    try:
        return pit_adapters.prefill_company_valuation_from_local(
            store,
            symbol=body.symbol,
            as_of=body.as_of,
        )
    except ValueError as exc:
        raise StoreError(str(exc), "invalid_company_prefill_request", 400) from exc


@router.post("/sector-rotation/live")
def post_sector_rotation_live(
    body: SectorRotationLiveBody, request: Request, response: Response
) -> dict[str, Any]:
    store, _owner = _resolve_store_and_owner(request, response)
    try:
        return pit_adapters.load_live_sector_rotation_panel(
            store,
            months=body.months,
            run_backtest=body.run_backtest,
            top_k=body.top_k,
            fee_bps=body.fee_bps,
            weighting_mode=body.weighting_mode,
        )
    except ValueError as exc:
        raise StoreError(str(exc), "invalid_sector_rotation_request", 400) from exc


@router.get("/forecasts/settlement-hints")
def get_forecast_settlement_hints(
    request: Request,
    response: Response,
    as_of: str | None = Query(default=None, max_length=32),
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    try:
        return pit_adapters.scan_forecast_settlement_hints(
            store,
            owner=owner,
            as_of=as_of,
        )
    except ValueError as exc:
        raise StoreError(str(exc), "invalid_settlement_hints_request", 400) from exc
