"""FastAPI router for Edge Agent HUD & War Room (`/api/research/agent-hud`).

Security contract:
- Fail-closed `403` without an authenticated principal matching `rsi_autopilot/routes.py`.
- `Cache-Control: private, no-store` on every endpoint (including SSE stream).
- Mutating endpoints (`POST /dispatch`, `POST /emergency-stop`) enforce explicit
  CSRF header `X-Research-User-Action: ?1` (`403` if absent or mismatched).
- Strictly `live_execution_enabled = 0`.
"""

from __future__ import annotations

import asyncio
import logging
import sqlite3
from collections.abc import AsyncIterator
from typing import Any, Literal

from fastapi import APIRouter, Header, Query, Request, Response
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from . import service

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/agent-hud", tags=["rsi-agent-hud"])

_STREAM_KEEPALIVE_INTERVAL_SEC = 15.0
_STREAM_MAX_CYCLES = 40


def _resolve_store_and_owner(request: Request, response: Response | None = None) -> tuple[Any, str]:
    """Fail-closed owner & store resolution matching `rsi_autopilot.routes`."""
    if response is not None:
        response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "agent_hud_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("agent_hud_identity_required auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "agent_hud_identity_required", 403)

    research_state = getattr(request.app.state, "research", None)
    store = getattr(research_state, "store", None)
    if store is None:
        log.error("agent_hud_store_unavailable owner=%s", owner)
        raise StoreError("研究存储不可用", "agent_hud_store_unavailable", 500)

    return store, owner


def _require_user_action(x_research_user_action: str | None) -> None:
    """Enforce explicit user action CSRF header `X-Research-User-Action: ?1`."""
    if (x_research_user_action or "").strip() != "?1":
        log.warning("agent_hud_explicit_user_action_missing")
        raise StoreError("需要明确用户操作", "explicit_user_action_required", 403)


class DispatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    preset_id: Literal[
        "pilot_a_dividend",
        "pilot_b_national_etf",
        "squad_gold_fed",
        "squad_etf_dividend",
        "squad_consume_pharma",
        "custom",
    ]
    prompt: str | None = Field(default=None, max_length=2000)
    budget_cap_cny: float | None = Field(default=None, gt=0.0, le=100_000.0)

    @field_validator("budget_cap_cny", mode="before")
    @classmethod
    def _reject_bool_budget(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("预算上限不能为布尔值")
        return value


class EmergencyStopBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    active: bool
    reason: str | None = Field(default=None, max_length=500)


@router.get("/snapshot")
def get_agent_hud_snapshot(request: Request, response: Response) -> dict[str, Any]:
    """Return full real-time Virtual Research Institute HUD & War Room snapshot."""
    store, owner = _resolve_store_and_owner(request, response)
    return service.get_snapshot(store, owner=owner)


@router.get("/stream")
async def stream_agent_hud_events(
    request: Request,
    once: bool = Query(
        default=False, description="Emit initial snapshot events and close cleanly."
    ),
) -> StreamingResponse:
    """Server-Sent Events stream emitting `agent.state`, `agent.handoff`, and `pipeline.gate`."""
    store, owner = _resolve_store_and_owner(request, response=None)

    def _build_frames(snap: dict[str, Any]) -> list[str]:
        state_payload = {
            "ok": snap["ok"],
            "updated_at": snap["updated_at"],
            "kill_switch": snap["kill_switch"],
            "live_execution_enabled": snap["live_execution_enabled"],
            "budget": snap["budget"],
            "summary": snap["summary"],
            "divisions": snap["divisions"],
            "active_squads": snap["active_squads"],
            "bot_logs": snap["bot_logs"],
        }
        handoff_payload = {
            "updated_at": snap["updated_at"],
            "handoffs": snap["handoffs"],
        }
        gate_payload = {
            "updated_at": snap["updated_at"],
            "gate_conveyor": snap["gate_conveyor"],
            "summary": snap["summary"],
        }
        return [
            service.format_sse_event("agent.state", state_payload),
            service.format_sse_event("agent.handoff", handoff_payload),
            service.format_sse_event("pipeline.gate", gate_payload),
        ]

    async def _event_generator() -> AsyncIterator[str]:
        initial = service.get_snapshot(store, owner=owner)
        for frame in _build_frames(initial):
            yield frame

        if once:
            return

        last_sig = (
            initial["kill_switch"]["active"],
            initial["summary"]["total_runs"],
            len(initial["handoffs"]),
            len(initial["gate_conveyor"]),
            len(initial["bot_logs"]),
        )
        for _ in range(_STREAM_MAX_CYCLES):
            if await request.is_disconnected():
                break
            await asyncio.sleep(_STREAM_KEEPALIVE_INTERVAL_SEC)
            if await request.is_disconnected():
                break
            try:
                current = service.get_snapshot(store, owner=owner)
            except (StoreError, sqlite3.Error, OSError, RuntimeError, ValueError) as exc:
                log.warning("agent_hud_stream_refresh_failed owner=%s err=%s", owner, exc)
                yield ": keepalive\n\n"
                continue
            cur_sig = (
                current["kill_switch"]["active"],
                current["summary"]["total_runs"],
                len(current["handoffs"]),
                len(current["gate_conveyor"]),
                len(current["bot_logs"]),
            )
            if cur_sig != last_sig:
                last_sig = cur_sig
                for frame in _build_frames(current):
                    yield frame
            else:
                yield ": keepalive\n\n"

    return StreamingResponse(
        _event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "private, no-store",
            "X-Accel-Buffering": "no",
        },
    )


@router.post("/dispatch")
def dispatch_agent_hud_mission(
    body: DispatchBody,
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Dispatch a Pilot A/B refresh or Joint Squad activation (CSRF + kill-switch protected)."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.dispatch_mission(
        store,
        owner=owner,
        preset_id=body.preset_id,
        prompt=body.prompt,
        budget_cap_cny=body.budget_cap_cny,
    )


@router.post("/emergency-stop")
def toggle_agent_hud_emergency_stop(
    body: EmergencyStopBody,
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Toggle persisted global kill-switch cleanly (CSRF protected)."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.set_emergency_stop(
        store,
        owner=owner,
        active=body.active,
        reason=body.reason,
    )
