"""Gateway-key authenticated PIT reads executed in the caller's tenant process."""

from __future__ import annotations

import inspect
import os
from typing import Any

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel, ConfigDict

from core.observability import get_logger

from . import pit_research_bridge as bridge

log = get_logger(__name__)
router = APIRouter(include_in_schema=False)
PIT_TOOLS = {
    "rwb_pit_allocate": bridge.pit_allocate,
    "rwb_pit_diagnose_stock": bridge.pit_diagnose_stock,
    "rwb_pit_query_stock_waves": bridge.pit_query_stock_waves,
    "rwb_pit_pattern_probabilities": bridge.pit_pattern_probabilities,
    "rwb_pit_industry_cycles": bridge.pit_industry_cycles,
    "rwb_pit_wisdom_audit": bridge.pit_wisdom_audit,
    "rwb_pit_dynamic_frameworks": bridge.pit_dynamic_frameworks,
    "rwb_pit_quant_factors": bridge.pit_quant_factors,
}


class PitRead(BaseModel):
    model_config = ConfigDict(extra="forbid", strict=True)
    user_id: str
    name: str
    arguments: dict[str, Any]


def validate_arguments(name: str, arguments: dict[str, Any]) -> None:
    try:
        inspect.signature(PIT_TOOLS[name]).bind(**arguments)
    except (KeyError, TypeError):
        raise ValueError("invalid_tool_arguments") from None
    for key, value in arguments.items():
        if key in ("limit", "limit_trend", "limit_short"):
            valid = type(value) is int and 1 <= value <= 100
        elif key == "include_all_candidates":
            valid = isinstance(value, bool)
        elif key == "symbol":
            valid = isinstance(value, str) and bool(value.strip())
        else:
            valid = value is None or isinstance(value, str)
        if not valid:
            raise ValueError("invalid_tool_arguments")


@router.post("/api/research/internal/pit/read")
def read_pit(request: Request, body: PitRead) -> dict[str, Any]:
    # Tenant keys are authenticated in tenant_policy. The original attached
    # resident instead has a loopback-only, same-origin contract.
    if os.environ.get("RWB_TENANT_MODE") == "1":
        allowed = os.environ.get(
            "RWB_TENANT_SERVICE_ONLY"
        ) != "1" and body.user_id == os.environ.get("RWB_TENANT_USER")
    else:
        allowed = (
            request.client is not None
            and request.client.host == "127.0.0.1"
            and request.url.hostname == "127.0.0.1"
            and request.headers.get("origin") == f"http://127.0.0.1:{request.url.port}"
        )
    if not body.user_id or not allowed:
        log.warning("pit_tenant_mismatch")
        raise HTTPException(status_code=403, detail="pit_lake_forbidden")
    try:
        validate_arguments(body.name, body.arguments)
        return PIT_TOOLS[body.name](**body.arguments)
    except ValueError as exc:
        raise HTTPException(status_code=400, detail="invalid_tool_arguments") from exc
