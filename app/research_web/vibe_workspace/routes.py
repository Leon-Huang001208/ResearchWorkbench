"""FastAPI router for Vibe Investing Persistent Workspace (`/api/research/vibe-workspace`).

Matches the exact fail-closed tenant authentication & `Cache-Control: private, no-store`
contract used by `rsi_autopilot/routes.py` and `research_draft_routes.py`.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from . import html_dashboard, skill_router
from . import store as ws_store

log = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/vibe-workspace", tags=["vibe-workspace"])

WorkspaceId = Annotated[str, Path(description="持久化投研工作区编号")]
ArtifactId = Annotated[str, Path(description="工作区产物编号")]
SubagentRunId = Annotated[str, Path(description="并行子代理运行编号")]


def _resolve_store_and_owner(request: Request, response: Response) -> tuple[Any, str]:
    """Fail-closed owner & store resolution matching `rsi_autopilot/routes.py`."""
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "vibe_workspace_identity_required", 403) from exc

    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        log.warning("vibe_workspace_identity_required auth_source=%s", principal.auth_source)
        raise StoreError("无法核实当前账号", "vibe_workspace_identity_required", 403)

    return request.app.state.research.store, owner


def _reject_bool_int(value: Any) -> Any:
    if type(value) is bool:
        raise ValueError("整数字段不能为布尔值")
    return value


def _reject_bool_num(value: Any) -> Any:
    if type(value) is bool:
        raise ValueError("数值字段不能为布尔值")
    return value


class WorkspaceCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str = Field(min_length=1, max_length=200)
    kind: Literal["company", "thesis", "strategy", "portfolio"] = "company"
    symbol: str = Field(default="", max_length=32)
    thesis_statement: str = Field(default="", max_length=8000)
    invalidation_criteria: str = Field(default="", max_length=4000)
    conviction_score: int = Field(default=50, ge=0, le=100)
    linked_draft_ids: list[str] | None = Field(default=None, max_length=32)
    tags: list[str] | None = Field(default=None, max_length=24)

    @field_validator("conviction_score", mode="before")
    @classmethod
    def _no_bool_conviction(cls, value: Any) -> Any:
        return _reject_bool_int(value)


class WorkspacePatchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, min_length=1, max_length=200)
    kind: Literal["company", "thesis", "strategy", "portfolio"] | None = None
    symbol: str | None = Field(default=None, max_length=32)
    thesis_statement: str | None = Field(default=None, max_length=8000)
    invalidation_criteria: str | None = Field(default=None, max_length=4000)
    conviction_score: int | None = Field(default=None, ge=0, le=100)
    linked_draft_ids: list[str] | None = Field(default=None, max_length=32)
    tags: list[str] | None = Field(default=None, max_length=24)

    @field_validator("conviction_score", mode="before")
    @classmethod
    def _no_bool_conviction(cls, value: Any) -> Any:
        return _reject_bool_int(value)


class ArtifactCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=160)
    content: str = Field(max_length=5_242_880)
    artifact_type: Literal["note", "snapshot_json", "snapshot_csv", "script", "html_dashboard"] = (
        "note"
    )
    summary: str = Field(default="", max_length=500)
    metadata: dict[str, Any] | None = None
    read_only: bool | None = None


class SubagentCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    role: str = Field(min_length=1, max_length=120)
    task: str = Field(min_length=1, max_length=2000)
    status: Literal["queued", "running", "completed", "steered", "failed"] = "queued"
    tool_calls_count: int = Field(default=0, ge=0, le=100_000)
    tokens_used: int = Field(default=0, ge=0, le=100_000_000)
    cost_cny: float = Field(default=0.0, ge=0.0, le=100_000.0)
    findings_summary: str = Field(default="", max_length=4000)

    @field_validator("tool_calls_count", "tokens_used", mode="before")
    @classmethod
    def _no_bool_ints(cls, value: Any) -> Any:
        return _reject_bool_int(value)

    @field_validator("cost_cny", mode="before")
    @classmethod
    def _no_bool_cost(cls, value: Any) -> Any:
        return _reject_bool_num(value)


class SubagentUpdateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    status: Literal["queued", "running", "completed", "steered", "failed"] | None = None
    tool_calls_count: int | None = Field(default=None, ge=0, le=100_000)
    tokens_used: int | None = Field(default=None, ge=0, le=100_000_000)
    cost_cny: float | None = Field(default=None, ge=0.0, le=100_000.0)
    findings_summary: str | None = Field(default=None, max_length=4000)

    @field_validator("tool_calls_count", "tokens_used", mode="before")
    @classmethod
    def _no_bool_ints(cls, value: Any) -> Any:
        return _reject_bool_int(value)

    @field_validator("cost_cny", mode="before")
    @classmethod
    def _no_bool_cost(cls, value: Any) -> Any:
        return _reject_bool_num(value)


class SubagentSteerBody(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message: str = Field(min_length=1, max_length=2000)
    sender: str = Field(default="user", min_length=1, max_length=64)


class HtmlReportBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    title: str | None = Field(default=None, max_length=200)
    theme: Literal["light", "dark"] = "light"
    price_series: list[dict[str, Any]] | None = Field(default=None, max_length=120)
    events: list[dict[str, Any]] | None = Field(default=None, max_length=40)
    metrics: list[dict[str, Any]] | None = Field(default=None, max_length=40)
    citations: list[dict[str, Any]] | None = Field(default=None, max_length=50)


class SkillRouteBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    query: str = Field(min_length=1, max_length=2000)
    max_skills: int = Field(default=2, ge=1, le=7)

    @field_validator("max_skills", mode="before")
    @classmethod
    def _no_bool_max(cls, value: Any) -> Any:
        return _reject_bool_int(value)


@router.get("/workspaces")
def list_vibe_workspaces(
    request: Request,
    response: Response,
    kind: Literal["company", "thesis", "strategy", "portfolio"] | None = Query(default=None),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    items = ws_store.list_workspaces(store, owner=owner, kind=kind, limit=limit)
    return {"items": items, "count": len(items)}


@router.post("/workspaces", status_code=201)
def create_vibe_workspace(
    body: WorkspaceCreateBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return ws_store.create_workspace(
        store,
        owner=owner,
        title=body.title,
        kind=body.kind,
        symbol=body.symbol,
        thesis_statement=body.thesis_statement,
        invalidation_criteria=body.invalidation_criteria,
        conviction_score=body.conviction_score,
        linked_draft_ids=body.linked_draft_ids,
        tags=body.tags,
    )


@router.get("/workspaces/{workspace_id}")
def get_vibe_workspace(
    workspace_id: WorkspaceId,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return ws_store.get_workspace(store, owner=owner, workspace_id=workspace_id)


@router.patch("/workspaces/{workspace_id}")
def patch_vibe_workspace(
    workspace_id: WorkspaceId,
    body: WorkspacePatchBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return ws_store.update_thesis(
        store,
        owner=owner,
        workspace_id=workspace_id,
        title=body.title,
        kind=body.kind,
        symbol=body.symbol,
        thesis_statement=body.thesis_statement,
        invalidation_criteria=body.invalidation_criteria,
        conviction_score=body.conviction_score,
        linked_draft_ids=body.linked_draft_ids,
        tags=body.tags,
    )


@router.post("/workspaces/{workspace_id}/artifacts", status_code=201)
def create_vibe_artifact(
    workspace_id: WorkspaceId,
    body: ArtifactCreateBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return ws_store.save_artifact(
        store,
        owner=owner,
        workspace_id=workspace_id,
        filename=body.filename,
        content=body.content,
        artifact_type=body.artifact_type,
        summary=body.summary,
        metadata=body.metadata,
        read_only=body.read_only,
    )


@router.get("/workspaces/{workspace_id}/artifacts/{artifact_id}")
def read_vibe_artifact(
    workspace_id: WorkspaceId,
    artifact_id: ArtifactId,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return ws_store.read_artifact(
        store,
        owner=owner,
        workspace_id=workspace_id,
        artifact_id=artifact_id,
    )


@router.post("/workspaces/{workspace_id}/subagents", status_code=201)
def create_vibe_subagent_run(
    workspace_id: WorkspaceId,
    body: SubagentCreateBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return ws_store.register_subagent_run(
        store,
        owner=owner,
        workspace_id=workspace_id,
        role=body.role,
        task=body.task,
        status=body.status,
        tool_calls_count=body.tool_calls_count,
        tokens_used=body.tokens_used,
        cost_cny=body.cost_cny,
        findings_summary=body.findings_summary,
    )


@router.patch("/workspaces/{workspace_id}/subagents/{run_id}")
def patch_vibe_subagent_run(
    workspace_id: WorkspaceId,
    run_id: SubagentRunId,
    body: SubagentUpdateBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return ws_store.update_subagent_run(
        store,
        owner=owner,
        workspace_id=workspace_id,
        run_id=run_id,
        status=body.status,
        tool_calls_count=body.tool_calls_count,
        tokens_used=body.tokens_used,
        cost_cny=body.cost_cny,
        findings_summary=body.findings_summary,
    )


@router.post("/workspaces/{workspace_id}/subagents/{run_id}/steer")
def steer_vibe_subagent(
    workspace_id: WorkspaceId,
    run_id: SubagentRunId,
    body: SubagentSteerBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    return ws_store.steer_subagent_run(
        store,
        owner=owner,
        workspace_id=workspace_id,
        run_id=run_id,
        message=body.message,
        sender=body.sender,
    )


@router.post("/workspaces/{workspace_id}/html-report", status_code=201)
def generate_vibe_html_report(
    workspace_id: WorkspaceId,
    body: HtmlReportBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _resolve_store_and_owner(request, response)
    snapshot = ws_store.get_workspace(store, owner=owner, workspace_id=workspace_id)
    report_title = body.title or f"{snapshot['title']} · 交互式投研仪表盘"
    compiled = html_dashboard.generate_interactive_dashboard(
        snapshot,
        title=report_title,
        price_series=body.price_series,
        events=body.events,
        metrics=body.metrics,
        citations=body.citations,
        theme=body.theme,
    )
    saved = ws_store.save_artifact(
        store,
        owner=owner,
        workspace_id=workspace_id,
        filename=compiled["filename"],
        content=compiled["html"],
        artifact_type="html_dashboard",
        summary=compiled["summary"],
        metadata={
            "dashboard_artifact_id": compiled["artifact_id"],
            "csp_sandbox": compiled["csp_sandbox"],
            "theme": body.theme,
        },
        read_only=False,
    )
    return {
        "workspace_id": snapshot["workspace_id"],
        "artifact": saved,
        "dashboard": compiled,
    }


@router.post("/skills/route")
def route_vibe_skills(
    body: SkillRouteBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    _resolve_store_and_owner(request, response)
    return skill_router.route_query_to_skills(body.query, max_skills=body.max_skills)
