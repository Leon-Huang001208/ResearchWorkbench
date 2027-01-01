"""FastAPI router for Zero-Cost Strict-PIT Self-Evolution Empirical Lab (`rsi_evolution_lab`)."""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from fastapi import APIRouter, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from .pilot_a_dividend import PILOT_A_ID, run_pilot_a
from .pilot_b_national_etf import PILOT_ID as PILOT_B_ID
from .pilot_b_national_etf import PilotBDataError, run_pilot_b

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/evolution-lab", tags=["rsi-evolution-lab"])

PILOT_REGISTRY: dict[str, Callable[..., dict[str, Any]]] = {
    PILOT_A_ID: run_pilot_a,
    PILOT_B_ID: run_pilot_b,
}


def _resolve_owner(request: Request, response: Response) -> str:
    """Resolve authenticated tenant owner matching rsi_alphapurify conventions."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "evolution_lab_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        logger.warning("evolution_lab_identity_required auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "evolution_lab_identity_required", 403)
    return owner


class EvolutionRunBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    entry_score: float = Field(default=65.0, ge=20.0, le=95.0)
    exit_score: float = Field(default=45.0, ge=5.0, le=90.0)
    horizon_days: int = Field(default=20, ge=1, le=252)

    @field_validator("entry_score", "exit_score", "horizon_days", mode="before")
    @classmethod
    def _reject_bool_numbers(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值参数不能为布尔值")
        return value


@router.get("/pilots")
def get_evolution_lab_pilots(request: Request, response: Response) -> dict[str, Any]:
    """Return default real PIT self-evolution empirical results for Pilot A and Pilot B."""
    owner = _resolve_owner(request, response)
    pilots: list[dict[str, Any]] = []
    unavailable: list[dict[str, str]] = []

    for pilot_id, runner in ((PILOT_A_ID, run_pilot_a), (PILOT_B_ID, run_pilot_b)):
        try:
            pilots.append(runner())
        except (FileNotFoundError, PilotBDataError) as exc:
            logger.warning(
                "evolution_lab_pilot_data_unavailable owner=%s pilot_id=%s err=%s",
                owner,
                pilot_id,
                exc,
            )
            unavailable.append({"pilot_id": pilot_id, "reason": str(exc)})
        except Exception as exc:
            logger.exception(
                "evolution_lab_pilot_failed owner=%s pilot_id=%s",
                owner,
                pilot_id,
            )
            raise StoreError(
                f"实证试点 {pilot_id} 计算失败: {exc}",
                "evolution_lab_run_failed",
                500,
            ) from exc

    if not pilots:
        raise StoreError(
            "本地 WorkDisk 真实历史数据未挂载，无法运行自进化实证台（严禁合成模拟数据）",
            "evolution_lab_data_unavailable",
            503,
        )

    return {
        "pilots": pilots,
        "count": len(pilots),
        "unavailable": unavailable,
    }


@router.post("/pilots/{pilot_id}/run")
def run_evolution_lab_pilot(
    pilot_id: str,
    body: EvolutionRunBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    """Re-run a single self-evolution pilot with live runtime threshold/horizon parameters."""
    owner = _resolve_owner(request, response)
    runner = PILOT_REGISTRY.get(pilot_id)
    if runner is None:
        raise StoreError(
            f"未知的实证试点标识: {pilot_id}",
            "evolution_lab_pilot_not_found",
            404,
        )

    if body.exit_score >= body.entry_score:
        raise StoreError(
            f"滞回退出阈值 ({body.exit_score}) 必须严格小于入场阈值 ({body.entry_score})",
            "invalid_evolution_params",
            422,
        )

    try:
        return runner(
            entry_score=body.entry_score,
            exit_score=body.exit_score,
            horizon_days=body.horizon_days,
        )
    except (FileNotFoundError, PilotBDataError) as exc:
        logger.warning(
            "evolution_lab_run_data_unavailable owner=%s pilot_id=%s err=%s",
            owner,
            pilot_id,
            exc,
        )
        raise StoreError(
            f"本地 WorkDisk 真实历史数据缺失，无法运行 {pilot_id}",
            "evolution_lab_data_unavailable",
            503,
        ) from exc
    except ValueError as exc:
        logger.warning(
            "evolution_lab_run_invalid owner=%s pilot_id=%s err=%s",
            owner,
            pilot_id,
            exc,
        )
        raise StoreError(str(exc), "invalid_evolution_params", 422) from exc
