"""FastAPI router for Autonomous RSI Research Orchestration (`/api/research/rsi-autopilot`).

Re-resolves the authenticated principal on every request using the exact same
fail-closed contract as `research_draft_routes.py` so tenant isolation is airtight.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from . import budget_guard, engine, team

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/rsi-autopilot", tags=["rsi-autopilot"])

MandateId = Annotated[str, Path(description="自主研究课题编号")]


def _resolve_store_and_owner(request: Request, response: Response) -> tuple[Any, str]:
    """Fail-closed owner & store resolution matching `research_draft_routes._drafts`."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "autopilot_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("rsi_autopilot_identity_required auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "autopilot_identity_required", 403)

    return request.app.state.research.store, owner


class MandateCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    question: str = Field(min_length=1, max_length=4000)
    trigger_type: Literal["command", "data_event", "long_term_goal", "autonomous_scan"] = "command"
    title: str | None = Field(default=None, max_length=240)
    draft_id: str | None = Field(default=None, max_length=128)
    sources: list[str] | None = Field(default=None, max_length=32)
    budget_cap_cents: int | None = Field(default=None, ge=1, le=100_000_000)
    currency: Literal["CNY", "USD"] | None = None
    template_id: str | None = Field(default=None, max_length=128)
    requested_actions: list[str] | None = Field(default=None, max_length=32)
    cloud_egress_policy: Literal["A", "B", "C"] | None = None

    @field_validator("budget_cap_cents", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("预算字段不能为布尔值")
        return value


class MandateAdvanceBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    max_steps: int = Field(default=6, ge=1, le=10)

    @field_validator("max_steps", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("步数不能为布尔值")
        return value


class IcVoteBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role_id: str = Field(min_length=1, max_length=64)
    reviewer_id: str = Field(min_length=1, max_length=128)
    vote: Literal["approve", "defer", "reject", "need_evidence"]
    rationale: str = Field(min_length=1, max_length=2000)


class IcReviewCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    votes: list[IcVoteBody] = Field(min_length=1, max_length=16)
    red_team_objection: str = Field(min_length=5, max_length=4000)
    minority_opinions: list[str] | None = Field(default=None, max_length=16)
    author_ids: list[str] | None = Field(default=None, max_length=16)


class HumanDecisionBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    decision: Literal["approve", "defer", "reject", "need_evidence"]
    rationale: str = Field(min_length=1, max_length=4000)
    resume_conditions: str = Field(default="", max_length=2000)


class KillSwitchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    scope: Literal["global", "project"] = "global"
    paused: bool
    reason: str = Field(min_length=1, max_length=500)
    project_id: str | None = Field(default=None, max_length=128)


class BudgetPolicyBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    monthly_limit_cents: int = Field(ge=1, le=100_000_000)
    project_limit_cents: int = Field(ge=1, le=100_000_000)
    single_run_limit_cents: int = Field(ge=1, le=100_000_000)
    currency: Literal["CNY", "USD"] = "CNY"
    cloud_egress_policy: Literal["A", "B", "C"] = "B"
    allowed_sources: list[str] | None = Field(default=None, max_length=32)
    allowed_actions: list[str] | None = Field(default=None, max_length=32)
    pause_on_unknown_cost: bool = True

    @field_validator(
        "monthly_limit_cents",
        "project_limit_cents",
        "single_run_limit_cents",
        mode="before",
    )
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("预算上限不能为布尔值")
        return value


@router.get("/overview")
def get_autopilot_overview(request: Request, response: Response) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return engine.get_overview(store, owner=owner)


@router.post("/mandates", status_code=201)
def create_autopilot_mandate(
    body: MandateCreateBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return engine.create_mandate(
        store,
        owner=owner,
        question=body.question,
        trigger_type=body.trigger_type,
        title=body.title,
        draft_id=body.draft_id,
        sources=body.sources,
        budget_cap_cents=body.budget_cap_cents,
        currency=body.currency,
        template_id=body.template_id,
        requested_actions=body.requested_actions,
        cloud_egress_policy=body.cloud_egress_policy,
    )


@router.get("/mandates/{mandate_id}")
def get_autopilot_mandate(
    mandate_id: MandateId, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return engine.get_mandate_detail(store, owner=owner, mandate_id=mandate_id)


@router.post("/mandates/{mandate_id}/advance")
def advance_autopilot_mandate(
    mandate_id: MandateId,
    request: Request,
    response: Response,
    body: MandateAdvanceBody | None = None,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    max_steps = body.max_steps if body is not None else 6
    return engine.advance_mandate(store, owner=owner, mandate_id=mandate_id, max_steps=max_steps)


@router.post("/mandates/{mandate_id}/ic-review", status_code=201)
def create_mandate_ic_review(
    mandate_id: MandateId,
    body: IcReviewCreateBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return team.convene_ic_review(
        store,
        owner=owner,
        mandate_id=mandate_id,
        votes=[v.model_dump() for v in body.votes],
        red_team_objection=body.red_team_objection,
        minority_opinions=body.minority_opinions,
        author_ids=body.author_ids,
    )


@router.post("/mandates/{mandate_id}/decision")
def decide_autopilot_mandate(
    mandate_id: MandateId,
    body: HumanDecisionBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return engine.resolve_mandate_decision(
        store,
        owner=owner,
        mandate_id=mandate_id,
        decision=body.decision,
        rationale=body.rationale,
        resume_conditions=body.resume_conditions,
        decided_by=owner,
    )


@router.post("/controls/kill-switch")
def toggle_kill_switch(
    body: KillSwitchBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return budget_guard.set_kill_switch(
        store,
        owner=owner,
        scope=body.scope,
        paused=body.paused,
        reason=body.reason,
        project_id=body.project_id,
        actor=owner,
    )


@router.post("/budget/policy")
def update_budget_policy(
    body: BudgetPolicyBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return budget_guard.configure_budget_policy(
        store,
        owner=owner,
        monthly_limit_cents=body.monthly_limit_cents,
        project_limit_cents=body.project_limit_cents,
        single_run_limit_cents=body.single_run_limit_cents,
        currency=body.currency,
        cloud_egress_policy=body.cloud_egress_policy,
        allowed_sources=body.allowed_sources,
        allowed_actions=body.allowed_actions,
        pause_on_unknown_cost=body.pause_on_unknown_cost,
    )
