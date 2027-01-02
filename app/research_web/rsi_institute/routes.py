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

from fastapi import APIRouter, Body, Header, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from . import service

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/institute", tags=["rsi-institute"])
_OPTIONAL_BODY = Body(default=None)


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
    system_prompt: str = Field(default="", max_length=6000)
    model_id: str = Field(default="auto", max_length=120)
    budget_limit_cny: float = Field(default=100.0, ge=0.0, le=1_000_000.0)


class UpdateAgentBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["active", "paused", "error", "idle"] | None = None
    role_title: str | None = Field(default=None, min_length=1, max_length=120)
    division: str | None = Field(default=None, min_length=1, max_length=60)
    parent_id: str | None = Field(default=None, max_length=64)
    bio: str | None = Field(default=None, max_length=1000)
    runtime: str | None = Field(default=None, min_length=1, max_length=80)
    system_prompt: str | None = Field(default=None, max_length=6000)
    model_id: str | None = Field(default=None, min_length=1, max_length=120)
    budget_limit_cny: float | None = Field(default=None, ge=0.0, le=1_000_000.0)
    skill_ids: list[str] | None = Field(default=None, max_length=64)
    connector_ids: list[str] | None = Field(default=None, max_length=32)


class SendMessageBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=4000)
    create_task: bool = False
    symbol: str | None = Field(default=None, max_length=32)


class MessageFeedbackBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    feedback: Literal["up", "down", "clear"]


class MessageToTaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, max_length=200)
    priority: Literal["high", "medium", "low"] = "medium"


class CreateTaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    agent_id: str = Field(min_length=1, max_length=64)
    priority: Literal["high", "medium", "low"] = "medium"
    symbol: str = Field(default="", max_length=32)
    drill_href: str = Field(default="", max_length=300)
    project_id: str | None = Field(default=None, max_length=64)
    goal_id: str | None = Field(default=None, max_length=64)


class UpdateTaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["done", "in_progress", "open", "blocked", "cancelled"] | None = None
    agent_id: str | None = Field(default=None, min_length=1, max_length=64)
    priority: Literal["high", "medium", "low"] | None = None
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    symbol: str | None = Field(default=None, max_length=32)
    drill_href: str | None = Field(default=None, max_length=300)
    project_id: str | None = Field(default=None, max_length=64)
    goal_id: str | None = Field(default=None, max_length=64)


class TaskCommentBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    content: str = Field(min_length=1, max_length=4000)
    trigger_run: bool = False


class RunTaskBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    instruction: str = Field(default="", max_length=4000)
    target_status: Literal["done", "in_progress", "open", "blocked", "cancelled"] | None = None


class CreateProjectBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=2000)
    lead_agent_id: str | None = Field(default=None, max_length=64)
    goal_id: str | None = Field(default=None, max_length=64)
    target_date: str = Field(default="", max_length=32)
    status: Literal["active", "paused", "completed"] = "active"
    progress_pct: int = Field(default=0, ge=0, le=100)


class UpdateProjectBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["active", "paused", "completed"] | None = None
    progress_pct: int | None = Field(default=None, ge=0, le=100)
    name: str | None = Field(default=None, min_length=1, max_length=160)
    description: str | None = Field(default=None, max_length=2000)
    lead_agent_id: str | None = Field(default=None, min_length=1, max_length=64)
    goal_id: str | None = Field(default=None, max_length=64)
    target_date: str | None = Field(default=None, max_length=32)


class CreateGoalBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    parent_id: str | None = Field(default=None, max_length=64)
    owner_agent_id: str | None = Field(default=None, max_length=64)
    target_metric: str = Field(default="", max_length=300)
    progress_pct: int = Field(default=0, ge=0, le=100)
    status: Literal["on_track", "at_risk", "achieved", "paused"] = "on_track"


class UpdateGoalBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["on_track", "at_risk", "achieved", "paused"] | None = None
    progress_pct: int | None = Field(default=None, ge=0, le=100)
    title: str | None = Field(default=None, min_length=1, max_length=200)
    description: str | None = Field(default=None, max_length=2000)
    target_metric: str | None = Field(default=None, max_length=300)
    parent_id: str | None = Field(default=None, max_length=64)
    owner_agent_id: str | None = Field(default=None, min_length=1, max_length=64)


class CreateCaseBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    event_date: str = Field(min_length=1, max_length=32)
    symbol: str = Field(default="", max_length=32)
    market_regime: str = Field(default="", max_length=80)
    verdict: Literal["validated", "rejected", "observing"] = "observing"
    summary: str = Field(min_length=1, max_length=3000)
    lesson: str = Field(default="", max_length=2000)
    agent_id: str | None = Field(default=None, max_length=64)
    drill_href: str = Field(default="", max_length=300)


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
        system_prompt=body.system_prompt,
        model_id=body.model_id,
        budget_limit_cny=body.budget_limit_cny,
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


@router.get("/agents/{agent_id}/runs")
def get_institute_agent_runs(
    request: Request,
    response: Response,
    agent_id: str = Path(min_length=1, max_length=64),
) -> dict[str, Any]:
    """Return execution run history for a specific agent."""
    store, owner = _resolve_store_and_owner(request, response)
    return service.get_agent_runs(store, owner=owner, agent_id=agent_id)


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


@router.delete("/agents/{agent_id}/messages")
def delete_institute_agent_messages(
    request: Request,
    response: Response,
    agent_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Clear an agent's 1v1 message history and seed a fresh opening greeting."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.clear_agent_messages(store, owner=owner, agent_id=agent_id)


@router.post("/messages/{message_id}/feedback")
def post_institute_message_feedback(
    body: MessageFeedbackBody,
    request: Request,
    response: Response,
    message_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Record thumbs-up/down/clear feedback for a chat message."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.set_message_feedback(
        store,
        owner=owner,
        message_id=message_id,
        feedback=body.feedback,
    )


@router.post("/messages/{message_id}/to-task")
def convert_institute_message_to_task(
    request: Request,
    response: Response,
    message_id: str = Path(min_length=1, max_length=64),
    body: MessageToTaskBody | None = _OPTIONAL_BODY,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Convert a chat message into a persisted research task."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    payload = body or MessageToTaskBody()
    return service.convert_message_to_task(
        store,
        owner=owner,
        message_id=message_id,
        title=payload.title,
        priority=payload.priority,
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
        project_id=body.project_id,
        goal_id=body.goal_id,
    )


@router.get("/tasks/{task_id}")
def get_institute_task_detail(
    request: Request,
    response: Response,
    task_id: str = Path(min_length=1, max_length=64),
) -> dict[str, Any]:
    """Return task detail with comment stream and run history."""
    store, owner = _resolve_store_and_owner(request, response)
    return service.get_task_detail(store, owner=owner, task_id=task_id)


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


@router.post("/tasks/{task_id}/comments")
def post_institute_task_comment(
    body: TaskCommentBody,
    request: Request,
    response: Response,
    task_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Add a comment to a task and optionally trigger immediate agent execution."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.add_task_comment(
        store,
        owner=owner,
        task_id=task_id,
        content=body.content,
        trigger_run=body.trigger_run,
    )


@router.post("/tasks/{task_id}/run")
def run_institute_task(
    request: Request,
    response: Response,
    task_id: str = Path(min_length=1, max_length=64),
    body: RunTaskBody | None = _OPTIONAL_BODY,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Dispatch the task's assigned researcher agent via runtime_bridge."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    payload = body or RunTaskBody()
    return service.run_task(
        store,
        owner=owner,
        task_id=task_id,
        instruction=payload.instruction,
        target_status=payload.target_status,
    )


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


@router.post("/projects")
def create_institute_project(
    body: CreateProjectBody,
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Create a research project (`PRJ-xxx`)."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.create_project(
        store,
        owner=owner,
        name=body.name,
        description=body.description,
        lead_agent_id=body.lead_agent_id,
        goal_id=body.goal_id,
        target_date=body.target_date,
        status=body.status,
        progress_pct=body.progress_pct,
    )


@router.patch("/projects/{project_id}")
def update_institute_project(
    body: UpdateProjectBody,
    request: Request,
    response: Response,
    project_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Update a research project."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    return service.update_project(store, owner=owner, project_id=project_id, fields=fields)


@router.post("/goals")
def create_institute_goal(
    body: CreateGoalBody,
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Create a hierarchical OKR research goal (`OKR-xxx`)."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.create_goal(
        store,
        owner=owner,
        title=body.title,
        description=body.description,
        parent_id=body.parent_id,
        owner_agent_id=body.owner_agent_id,
        target_metric=body.target_metric,
        progress_pct=body.progress_pct,
        status=body.status,
    )


@router.patch("/goals/{goal_id}")
def update_institute_goal(
    body: UpdateGoalBody,
    request: Request,
    response: Response,
    goal_id: str = Path(min_length=1, max_length=64),
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Update an OKR research goal."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    fields = {k: getattr(body, k) for k in body.model_fields_set}
    return service.update_goal(store, owner=owner, goal_id=goal_id, fields=fields)


@router.post("/cases")
def create_institute_case(
    body: CreateCaseBody,
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Create a historical PIT review case (`CASE-xxx`)."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.create_case(
        store,
        owner=owner,
        title=body.title,
        event_date=body.event_date,
        symbol=body.symbol,
        market_regime=body.market_regime,
        verdict=body.verdict,
        summary=body.summary,
        lesson=body.lesson,
        agent_id=body.agent_id,
        drill_href=body.drill_href,
    )


@router.post("/smoke")
def run_institute_integration_smoke(
    request: Request,
    response: Response,
    x_research_user_action: str | None = Header(default=None, alias="X-Research-User-Action"),
) -> dict[str, Any]:
    """Execute 4 lightweight real engine checks and persist the smoke status."""
    store, owner = _resolve_store_and_owner(request, response)
    _require_user_action(x_research_user_action)
    return service.run_integration_smoke(store, owner=owner)
