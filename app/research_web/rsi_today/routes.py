"""FastAPI router for the Today Command Deck (`/api/research/rsi-today`).

Enforces strict per-request tenant authentication (`resolve_request_principal`),
rejects unidentified or spoofed identities fail-closed, validates all payloads
strictly, and exposes the 5 Today Command Deck endpoints.
"""

from __future__ import annotations

import logging
from typing import Any, Literal

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from . import briefing, decision_queue

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/rsi-today", tags=["rsi-today"])


class ImpactedLinkBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    kind: str = Field(min_length=1, max_length=48)
    id: str = Field(min_length=1, max_length=128)
    label: str = Field(min_length=1, max_length=200)
    href: str = Field(default="", max_length=512)


class ActionItemBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action_id: str | None = Field(default=None, max_length=128)
    label: str = Field(min_length=1, max_length=240)
    owner_hint: str = Field(default="", max_length=128)
    href: str = Field(default="", max_length=512)
    status: str = Field(default="open", max_length=32)


class DecisionCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    category: Literal[
        "risk_override",
        "research_promotion",
        "simulation_approval",
        "ambiguity_resolution",
        "forecast_settlement",
        "budget_exception",
    ]
    title: str = Field(min_length=1, max_length=240)
    summary_1m: str = Field(min_length=1, max_length=1000)
    brief_5m: str = Field(default="", max_length=4000)
    deep_evidence: Any = None
    as_of: str | None = Field(default=None, max_length=64)
    hard_risk_level: int | None = Field(default=None, ge=0, le=3)
    impact_score: int = Field(default=3, ge=1, le=5)
    evidence_reliability: float = Field(default=0.7, ge=0.0, le=1.0)
    actionability_score: int = Field(default=3, ge=1, le=5)
    estimated_minutes: int = Field(default=5, ge=1, le=240)
    deadline_at: str | None = Field(default=None, max_length=64)
    default_consequence: str = Field(default="", max_length=1000)
    restart_condition: str = Field(default="", max_length=1000)
    impacted_links: list[ImpactedLinkBody] = Field(default_factory=list, max_length=64)
    source_event_key: str | None = Field(default=None, max_length=160)

    @field_validator(
        "hard_risk_level",
        "impact_score",
        "evidence_reliability",
        "actionability_score",
        "estimated_minutes",
        mode="before",
    )
    @classmethod
    def _reject_bool_numeric(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


class DecisionResolveBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["approved", "deferred", "rejected", "need_evidence"]
    rationale: str = Field(min_length=1, max_length=2000)
    restart_condition: str | None = Field(default=None, max_length=1000)


class EventIngestBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_event_key: str = Field(min_length=1, max_length=160)
    version_hash: str | None = Field(default=None, max_length=128)
    source_name: str = Field(default="workspace", min_length=1, max_length=128)
    category: Literal[
        "market", "fundamental", "risk", "data", "research", "policy", "simulation"
    ] = "research"
    severity: Literal["critical", "high", "medium", "low"] = "medium"
    title: str = Field(min_length=1, max_length=240)
    summary_1m: str = Field(min_length=1, max_length=1000)
    brief_5m: str = Field(default="", max_length=4000)
    deep_evidence: Any = None
    as_of: str | None = Field(default=None, max_length=64)
    impacted_links: list[ImpactedLinkBody] = Field(default_factory=list, max_length=64)
    action_items: list[ActionItemBody] = Field(default_factory=list, max_length=64)
    material_revision_note: str = Field(default="", max_length=1000)


class CheckpointActionBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    action: Literal["save", "resume", "complete"] = "save"
    checkpoint_id: str | None = Field(default=None, max_length=128)
    work_kind: Literal["draft", "forecast", "simulation", "report", "decision", "research"] = (
        "research"
    )
    work_ref_id: str | None = Field(default=None, max_length=128)
    title: str | None = Field(default=None, max_length=240)
    route_href: str = Field(default="#/today", max_length=512)
    context_note: str = Field(default="", max_length=2000)
    next_action: str = Field(default="", max_length=1000)
    state_snapshot: Any = None
    estimated_minutes: int = Field(default=10, ge=1, le=240)

    @field_validator("estimated_minutes", mode="before")
    @classmethod
    def _reject_bool_minutes(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("数值字段不能为布尔值")
        return value


def _tenant_context(request: Request, response: Response) -> tuple[Any, str]:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "today_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("rsi_today_identity_required")
        raise StoreError("无法核实当前账号", "today_identity_required", 403)

    research_state = getattr(request.app.state, "research", None)
    store = getattr(research_state, "store", None)
    if store is None:
        log.error("rsi_today_store_missing")
        raise StoreError("工作台存储尚未就绪", "store_unavailable", 503)
    return store, owner


@router.get("/command-deck")
def get_command_deck(
    request: Request,
    response: Response,
    cadence: Literal["daily", "weekly", "monthly"] = Query(default="daily"),
    depth: Literal["1m", "5m", "deep"] = Query(default="1m"),
    session_slot: Literal["auto", "pre_market", "intraday", "post_market", "evening"] = Query(
        default="auto"
    ),
    available_minutes: int = Query(default=30, ge=5, le=480),
    as_of: str | None = Query(default=None, max_length=64),
) -> dict[str, Any]:
    store, owner = _tenant_context(request, response)
    try:
        return briefing.build_today_command_deck(
            store,
            owner=owner,
            session_slot=session_slot,
            cadence=cadence,
            depth=depth,
            available_minutes=available_minutes,
            as_of=as_of,
        )
    except ValueError as exc:
        log.warning("rsi_today_command_deck_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_command_deck_query", 400) from exc


@router.post("/decisions", status_code=201)
def create_decision(
    body: DecisionCreateBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _tenant_context(request, response)
    try:
        return decision_queue.enqueue_decision(
            store,
            owner=owner,
            category=body.category,
            title=body.title,
            summary_1m=body.summary_1m,
            brief_5m=body.brief_5m,
            deep_evidence=body.deep_evidence,
            as_of=body.as_of,
            hard_risk_level=body.hard_risk_level,
            impact_score=body.impact_score,
            evidence_reliability=body.evidence_reliability,
            actionability_score=body.actionability_score,
            estimated_minutes=body.estimated_minutes,
            deadline_at=body.deadline_at,
            default_consequence=body.default_consequence,
            restart_condition=body.restart_condition,
            impacted_links=[item.model_dump() for item in body.impacted_links],
            source_event_key=body.source_event_key,
        )
    except ValueError as exc:
        log.warning("rsi_today_create_decision_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_decision", 400) from exc


@router.post("/decisions/{decision_id}/resolve")
def resolve_decision_endpoint(
    body: DecisionResolveBody,
    request: Request,
    response: Response,
    decision_id: str = Path(min_length=1, max_length=128),
) -> dict[str, Any]:
    store, owner = _tenant_context(request, response)
    try:
        return decision_queue.resolve_decision(
            store,
            owner=owner,
            decision_id=decision_id,
            status=body.status,
            rationale=body.rationale,
            restart_condition=body.restart_condition,
            actor=owner,
        )
    except KeyError as exc:
        raise StoreError("未找到对应待决项", "decision_not_found", 404) from exc
    except ValueError as exc:
        log.warning(
            "rsi_today_resolve_decision_invalid owner=%s decision_id=%s err=%s",
            owner,
            decision_id,
            exc,
        )
        raise StoreError(str(exc), "invalid_decision_resolution", 409) from exc


@router.post("/events", status_code=201)
def ingest_event_endpoint(
    body: EventIngestBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _tenant_context(request, response)
    try:
        return decision_queue.ingest_change_event(
            store,
            owner=owner,
            source_event_key=body.source_event_key,
            version_hash=body.version_hash,
            source_name=body.source_name,
            category=body.category,
            severity=body.severity,
            title=body.title,
            summary_1m=body.summary_1m,
            brief_5m=body.brief_5m,
            deep_evidence=body.deep_evidence,
            as_of=body.as_of,
            impacted_links=[item.model_dump() for item in body.impacted_links],
            action_items=[item.model_dump() for item in body.action_items],
            material_revision_note=body.material_revision_note,
        )
    except ValueError as exc:
        log.warning("rsi_today_ingest_event_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_event", 400) from exc


@router.post("/checkpoints")
def checkpoint_endpoint(
    body: CheckpointActionBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _tenant_context(request, response)
    try:
        if body.action in ("resume", "complete"):
            if not body.checkpoint_id:
                raise ValueError("checkpoint_id is required when resuming or completing")
            return decision_queue.resume_checkpoint(
                store,
                owner=owner,
                checkpoint_id=body.checkpoint_id,
                mark_completed=(body.action == "complete"),
            )
        if not body.work_ref_id or not body.title:
            raise ValueError("work_ref_id and title are required when saving a checkpoint")
        return decision_queue.save_interrupt_checkpoint(
            store,
            owner=owner,
            work_kind=body.work_kind,
            work_ref_id=body.work_ref_id,
            title=body.title,
            route_href=body.route_href,
            context_note=body.context_note,
            next_action=body.next_action,
            state_snapshot=body.state_snapshot,
            estimated_minutes=body.estimated_minutes,
            checkpoint_id=body.checkpoint_id,
        )
    except KeyError as exc:
        raise StoreError("未找到中断恢复点", "checkpoint_not_found", 404) from exc
    except ValueError as exc:
        log.warning("rsi_today_checkpoint_invalid owner=%s err=%s", owner, exc)
        raise StoreError(str(exc), "invalid_checkpoint", 400) from exc
