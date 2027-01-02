"""FastAPI router for Research Institute Studio (`/api/research/institute`).

Security contract (mirrors `rsi_agent_hud/routes.py`):
- Fail-closed `403` without an authenticated principal.
- `Cache-Control: private, no-store` on every response.
- All mutating endpoints (`POST` / `PATCH`) enforce explicit CSRF header
  `X-Research-User-Action: ?1` (`403` if absent or mismatched).
- Strictly `live_execution_enabled = 0`.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Header, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from . import service

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/institute", tags=["rsi-institute"])


def _resolve_store_and_owner(request: Request, response: Response) -> tuple[Any, str]:
    """Fail-closed owner & store resolution matching `rsi_agent_hud.routes`."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "institute_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("rsi_institute_identity_required auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "institute_identity_required", 403)

    state_user = getattr(request.state, "user", None)
    if state_user is not None and getattr(state_user, "enabled", True) is False:
        log.warning("rsi_institute_user_disabled owner=%s", owner)
        raise StoreError("当前账号已停用", "institute_user_disabled", 403)

    research_state = getattr(request.app.state, "research", None)
    store = getattr(research_state, "store", None)
    if store is None:
        log.error("rsi_institute_store_unavailable owner=%s", owner)
        raise StoreError("研究存储不可用", "institute_store_unavailable", 500)

    return store, owner


def _require_user_action(x_research_user_action: str | None) -> None:
    """Enforce explicit user action CSRF header `X-Research-User-Action: ?1`."""
    if (x_research_user_action or "").strip() != "?1":
        log.warning("rsi_institute_explicit_user_action_missing")
        raise StoreError("需要明确用户操作", "explicit_user_action_required", 403)


class CreateAgentBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=80)
    role_title: str = Field(min_length=1, max_length=120)
    division: str = Field(min_length=1, max_length=60)
    parent_id: str | None = Field(default=None, max_length=64)
    bio: str = Field(default="", max_length=1000)
    runtime: str = Field(default="Custom Research Agent", max_length=80)
    avatar_tone: str = Field(default="accent", max_length=32)
    skill_ids: list[str] | None = Field(default=None, max_length=64)
    connector_ids: list[str] | None = Field(default=None, max_length=32)


class UpdateAgentBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["active", "paused", "error", "idle"] | None = None
    role_title: str | None = Field(default=None, min_length=1, max_length=120)
    division: str | None = Field(default=None, min_length=1, max_length=60)
    parent_id: str | None = Field(default=None, max_length=64)
    bio: str | None = Field(default=None, max_length=1000)
    skill_ids: list[str] | None = Field(default=None, max_length=64)
    connector_ids: list[str] | None = Field(default=None, max_length=32)


class SendMessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=4000)
    create_task: bool = False
    symbol: str | None = Field(default=None, max_length=32)


class CreateTaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    agent_id: str = Field(min_length=1, max_length=64)
    priority: Literal["high", "medium", "low"] = "medium"
    symbol: str = Field(default="", max_length=32)
    drill_href: str = Field(default="", max_length=300)


class UpdateTaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["done", "in_progress", "open", "blocked", "cancelled"] | None = None
    agent_id: str | None = Field(default=None, min_length=1, max_length=64)
    priority: Literal["high", "medium", "low"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)


class SaveSkillBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str | None = Field(default=None, max_length=64)
    name: str = Field(min_length=1, max_length=120)
    scope: Literal["shared", "agent_specific"]
    category: str = Field(min_length=1, max_length=60)
    description: str = Field(min_length=1, max_length=2000)
    owner_agent_ids: list[str] | None = Field(default=None, max_length=64)
    change_summary: str | None = Field(default=None, max_length=500)


class ResolveDecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "revise", "reject"]
    note: str | None = Field(default=None, max_length=1000)


class ToggleRoutineBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    enabled: bool


@router.get("/workspace")
def get_institute_workspace(request: Request, response: Response) -> dict[str, Any]:
    """Return full Research Institute Studio workspace payload."""
    store, owner = _resolve_store_and_owner(request, response)
    return service.get_workspace(store, owner=owner)


@router.post("/agents")
def create_institute_agent(
    body: CreateAgentBody,
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Create a custom researcher agent (`built_in=false`)."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.create_agent(
        store,
        owner=owner,
        name=body.name,
        role_title=body.role_title,
        division=body.division,
        parent_id=body.parent_id,
        bio=body.bio,
        runtime=body.runtime,
        avatar_tone=body.avatar_tone,
        skill_ids=body.skill_ids,
        connector_ids=body.connector_ids,
    )


@router.patch("/agents/{agent_id}")
def update_institute_agent(
    body: UpdateAgentBody,
    request: Request,
    response: Response,
    agent_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Update an agent's status, metadata, parent_id, or skill/connector bindings."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    return service.update_agent(store, owner=owner, agent_id=agent_id, fields=fields)


@router.get("/agents/{agent_id}/messages")
def get_institute_agent_messages(
    request: Request,
    response: Response,
    agent_id: str = Path(min_length=1, max_length=64),
) -> dict[str, Any]:
    """Return 1v1 message history with an agent (seeding 1 opening message on first open)."""
    store, owner = _resolve_store_and_owner(request, response)
    return service.get_agent_messages(store, owner=owner, agent_id=agent_id)


@router.post("/agents/{agent_id}/messages")
def post_institute_agent_message(
    body: SendMessageBody,
    request: Request,
    response: Response,
    agent_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Send a 1v1 message to an agent, receive a grounded reply, and optionally create a task."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.post_agent_message(
        store,
        owner=owner,
        agent_id=agent_id,
        content=body.content,
        create_task_flag=body.create_task,
        symbol=body.symbol,
    )


@router.post("/tasks")
def create_institute_task(
    body: CreateTaskBody,
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Create a new research task (`RWB-xxx`)."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.create_task(
        store,
        owner=owner,
        title=body.title,
        description=body.description,
        agent_id=body.agent_id,
        priority=body.priority,
        symbol=body.symbol,
        drill_href=body.drill_href,
    )


@router.patch("/tasks/{task_id}")
def update_institute_task(
    body: UpdateTaskBody,
    request: Request,
    response: Response,
    task_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Update an existing research task."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    return service.update_task(store, owner=owner, task_id=task_id, fields=fields)


@router.post("/skills")
def save_institute_skill(
    body: SaveSkillBody,
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Create a new Skill (`v1.0`) or bump version & changelog on an existing Skill."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.save_skill(
        store,
        owner=owner,
        skill_id=body.id,
        name=body.name,
        scope=body.scope,
        category=body.category,
        description=body.description,
        owner_agent_ids=body.owner_agent_ids,
        change_summary=body.change_summary,
    )


@router.post("/decisions/{decision_id}/resolve")
def resolve_institute_decision(
    body: ResolveDecisionBody,
    request: Request,
    response: Response,
    decision_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Resolve an investment committee decision (`approve` / `revise` / `reject`)."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.resolve_decision(
        store,
        owner=owner,
        decision_id=decision_id,
        decision=body.decision,
        note=body.note,
    )


@router.patch("/routines/{routine_id}")
def toggle_institute_routine(
    body: ToggleRoutineBody,
    request: Request,
    response: Response,
    routine_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Toggle a scheduled research routine on or off."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.toggle_routine(
        store,
        owner=owner,
        routine_id=routine_id,
        enabled=body.enabled,
    )
