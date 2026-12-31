"""FastAPI router for Pillar 8: Personal Investment Handbook, Memory Vault,
Independent AI Blind Exam Center, and Personal Research Workflow Template Studio.
"""

from __future__ import annotations

import logging
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Path, Query, Request, Response
from pydantic import BaseModel, ConfigDict, Field, field_validator

from ..report_workflows.draft_handoff import resolve_request_principal
from ..report_workflows.models import WorkflowError
from ..store import StoreError
from . import exam_center, handbook, memory_vault, workflow_templates

logger = logging.getLogger(__name__)

router = APIRouter(prefix="/api/research/rsi-personal", tags=["rsi-personal-exam"])

MemoryId = Annotated[str, Path(description="个人长期记忆编号")]
QuestionId = Annotated[str, Path(description="盲评测验题编号")]
TemplateId = Annotated[str, Path(description="个人研究流程模板编号")]


def _store_and_owner(request: Request, response: Response) -> tuple[object, str]:
    response.headers["Cache-Control"] = "private, no-store"
    try:
        principal = resolve_request_principal(request)
    except WorkflowError as exc:
        raise StoreError("无法核实当前账号", "personal_exam_identity_required", 403) from exc
    owner = principal.principal_id.strip()
    if (
        not owner
        or owner == "__unidentified_tenant__"
        or (owner == "local_primary" and principal.auth_source != "local_resident")
        or (principal.auth_source == "tenant_gateway" and principal.is_primary is not True)
    ):
        logger.warning("rsi_personal_exam_identity_required")
        raise StoreError("无法核实当前账号", "personal_exam_identity_required", 403)
    return request.app.state.research.store, owner


def _raise_domain_error(exc: Exception) -> None:
    if isinstance(
        exc,
        (
            handbook.HandbookError,
            memory_vault.MemoryVaultError,
            exam_center.ExamCenterError,
            workflow_templates.WorkflowTemplateError,
        ),
    ):
        raise StoreError(str(exc), exc.code, exc.status) from exc
    raise exc


# ── Pydantic Request Models ──────────────────────────────────────────────────


class HandbookRuleCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    layer: Literal["hard_red_line", "scenario_playbook", "pre_check_rule", "case_lesson"]
    title: str = Field(min_length=1, max_length=240)
    description: str = Field(default="", max_length=4000)
    applicability_tags: list[
        Literal["screening", "research", "valuation", "pre_decision", "review"]
    ] = Field(default_factory=lambda: ["pre_decision"])
    condition: dict[str, Any] = Field(default_factory=dict)
    action_guidance: str = Field(default="", max_length=4000)
    change_note: str = Field(default="initial", max_length=1000)


class HandbookExceptionCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    rule_id: str = Field(min_length=1, max_length=64)
    target_scope: str = Field(min_length=1, max_length=160)
    reason: str = Field(min_length=1, max_length=1000)
    expires_at: str = Field(min_length=1, max_length=64)


class HandbookEvaluateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    stage: Literal["screening", "research", "valuation", "pre_decision", "review"] = "pre_decision"
    context: dict[str, Any] = Field(default_factory=dict)
    target_scope: str = Field(default="", max_length=160)


class MemoryCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    origin_type: Literal["user_verbatim", "ai_inference", "fact", "method", "experiment", "failure"]
    title: str = Field(min_length=1, max_length=240)
    content: str = Field(min_length=1, max_length=8000)
    source_ref: str = Field(default="", max_length=512)
    tags: list[str] = Field(default_factory=list)
    user_confirmed: bool = False


class MemoryConfirmBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    note: str = Field(default="", max_length=1000)


class MemoryRevokeBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(min_length=1, max_length=1000)


class MemoryDerivationBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    artifact_type: Literal["summary", "report", "rule", "playbook", "prompt_context"]
    artifact_id: str = Field(min_length=1, max_length=128)
    artifact_title: str = Field(default="", max_length=240)


class MemoryRollbackBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    target_version: int = Field(ge=1)

    @field_validator("target_version", mode="before")
    @classmethod
    def _reject_bool_int(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("版本号不能为布尔值")
        return value


class ExamQuestionCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    pool: Literal["fixed_regression", "independent_unseen", "future_forecast"]
    source_cluster_id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=240)
    prompt: str = Field(min_length=1, max_length=8000)
    expected_fields: list[dict[str, Any]] | dict[str, Any]
    is_critical: bool = False
    exposed_to_tuning: bool = False


class ExamMarkExposedBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    reason: str = Field(default="used_in_tuning", max_length=500)


class ExamBlindEvalBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    baseline_version: str = Field(min_length=1, max_length=128)
    candidate_version: str = Field(min_length=1, max_length=128)
    submissions: list[dict[str, Any]] | dict[str, Any]
    pool: Literal["fixed_regression", "independent_unseen", "future_forecast"] = (
        "independent_unseen"
    )
    exclude_exposed: bool = True
    max_per_cluster: int | None = Field(default=None, ge=1)
    seed: str | None = Field(default=None, max_length=128)

    @field_validator("max_per_cluster", mode="before")
    @classmethod
    def _reject_bool_cluster(cls, value: Any) -> Any:
        if type(value) is bool:
            raise ValueError("max_per_cluster 不能为布尔值")
        return value


class TemplateCreateBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    name: str = Field(min_length=1, max_length=200)
    description: str = Field(default="", max_length=2000)
    natural_language_spec: str = Field(default="", max_length=8000)
    fixed_rules: list[str] | None = None
    per_run_inputs: list[dict[str, Any] | str] | None = None
    open_ambiguities: list[str] | None = None
    steps: list[dict[str, Any]] | None = None
    branch_name: str = Field(default="main", max_length=64)


class TemplateBranchBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    branch_name: str = Field(min_length=1, max_length=64)
    name: str | None = Field(default=None, min_length=1, max_length=200)
    fixed_rules: list[str] | None = None
    per_run_inputs: list[dict[str, Any] | str] | None = None
    open_ambiguities: list[str] | None = None
    steps: list[dict[str, Any]] | None = None
    change_note: str = Field(default="", max_length=1000)


class TemplateDryRunBody(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)
    sample_inputs: dict[str, Any] = Field(default_factory=dict)
    snapshot_data: dict[str, Any] = Field(default_factory=dict)


# ── Overview Endpoint ────────────────────────────────────────────────────────


@router.get("/overview")
async def get_personal_exam_overview(request: Request, response: Response) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        hb = handbook.get_handbook_summary(store, owner=owner)
        mem = memory_vault.get_memory_summary(store, owner=owner)
        ex = exam_center.get_exam_summary(store, owner=owner)
        wf = workflow_templates.get_workflow_summary(store, owner=owner)
        return {
            "owner": owner,
            "kpis": {
                "hard_red_line_count": hb["hard_red_line_count"],
                "confirmed_memory_count": mem["confirmed_count"],
                "independent_unseen_unexposed": ex["independent_unseen_unexposed"],
                "workflow_template_count": wf["total_templates"],
            },
            "handbook": hb,
            "memory": mem,
            "exams": ex,
            "templates": wf,
        }
    except Exception as exc:
        _raise_domain_error(exc)
        raise


# ── Handbook Endpoints ───────────────────────────────────────────────────────


@router.get("/handbook")
async def get_handbook(
    request: Request,
    response: Response,
    layer: str | None = Query(default=None),
    stage: str | None = Query(default=None),
    include_archived: bool = Query(default=False),
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        rules = handbook.list_handbook_rules(
            store, owner=owner, layer=layer, stage=stage, include_archived=include_archived
        )
        exceptions = handbook.list_handbook_exceptions(store, owner=owner, active_only=False)
        audits = handbook.list_handbook_audit(store, owner=owner, limit=25)
        summary = handbook.get_handbook_summary(store, owner=owner)
        return {
            "owner": owner,
            "rules": rules,
            "exceptions": exceptions,
            "recent_audits": audits,
            "summary": summary,
        }
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/handbook/rules", status_code=201)
async def post_handbook_rule(
    body: HandbookRuleCreateBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        rule = handbook.create_handbook_rule(
            store,
            owner=owner,
            layer=body.layer,
            title=body.title,
            description=body.description,
            applicability_tags=body.applicability_tags,
            condition=body.condition,
            action_guidance=body.action_guidance,
            change_note=body.change_note,
        )
        return {"rule": rule}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/handbook/exceptions", status_code=201)
async def post_handbook_exception(
    body: HandbookExceptionCreateBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        exc_obj = handbook.register_handbook_exception(
            store,
            owner=owner,
            rule_id=body.rule_id,
            target_scope=body.target_scope,
            reason=body.reason,
            expires_at=body.expires_at,
        )
        return {"exception": exc_obj}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/handbook/evaluate")
async def post_handbook_evaluate(
    body: HandbookEvaluateBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        result = handbook.evaluate_against_handbook(
            store,
            owner=owner,
            stage=body.stage,
            context=body.context,
            target_scope=body.target_scope,
        )
        return {"evaluation": result}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


# ── Memory Vault Endpoints ───────────────────────────────────────────────────


@router.get("/memory")
async def get_memory_vault(
    request: Request,
    response: Response,
    status: str | None = Query(default=None),
    origin_type: str | None = Query(default=None),
    active_only: bool = Query(default=False),
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        if active_only:
            items = memory_vault.active_memories(store, owner=owner, origin_type=origin_type)
        else:
            items = memory_vault.list_memories(
                store, owner=owner, status=status, origin_type=origin_type
            )
        summary = memory_vault.get_memory_summary(store, owner=owner)
        return {"owner": owner, "items": items, "summary": summary}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/memory", status_code=201)
async def post_memory_item(
    body: MemoryCreateBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        item = memory_vault.create_memory_item(
            store,
            owner=owner,
            origin_type=body.origin_type,
            title=body.title,
            content=body.content,
            source_ref=body.source_ref,
            tags=body.tags,
            user_confirmed=body.user_confirmed,
        )
        return {"item": item}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/memory/{memory_id}/confirm")
async def post_confirm_memory(
    memory_id: MemoryId,
    body: MemoryConfirmBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        item = memory_vault.confirm_memory(store, owner=owner, memory_id=memory_id, note=body.note)
        return {"item": item}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/memory/{memory_id}/revoke")
async def post_revoke_memory(
    memory_id: MemoryId,
    body: MemoryRevokeBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        item = memory_vault.revoke_memory(
            store, owner=owner, memory_id=memory_id, reason=body.reason
        )
        return {"item": item}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/memory/{memory_id}/derivations", status_code=201)
async def post_memory_derivation(
    memory_id: MemoryId,
    body: MemoryDerivationBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        derivation = memory_vault.register_memory_derivation(
            store,
            owner=owner,
            memory_id=memory_id,
            artifact_type=body.artifact_type,
            artifact_id=body.artifact_id,
            artifact_title=body.artifact_title,
        )
        return {"derivation": derivation}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/memory/{memory_id}/rollback")
async def post_memory_rollback(
    memory_id: MemoryId,
    body: MemoryRollbackBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        item = memory_vault.rollback_memory_version(
            store, owner=owner, memory_id=memory_id, target_version=body.target_version
        )
        return {"item": item}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


# ── AI Blind Exam Center Endpoints ───────────────────────────────────────────


@router.get("/exams")
async def get_exams(
    request: Request,
    response: Response,
    pool: str | None = Query(default=None),
    include_exposed: bool = Query(default=True),
    source_cluster_id: str | None = Query(default=None),
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        questions = exam_center.list_exam_questions(
            store,
            owner=owner,
            pool=pool,
            include_exposed=include_exposed,
            source_cluster_id=source_cluster_id,
        )
        runs = exam_center.list_blind_eval_runs(store, owner=owner, limit=20)
        summary = exam_center.get_exam_summary(store, owner=owner)
        return {
            "owner": owner,
            "questions": questions,
            "runs": runs,
            "summary": summary,
        }
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/exams/questions", status_code=201)
async def post_exam_question(
    body: ExamQuestionCreateBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        question = exam_center.create_exam_question(
            store,
            owner=owner,
            pool=body.pool,
            source_cluster_id=body.source_cluster_id,
            title=body.title,
            prompt=body.prompt,
            expected_fields=body.expected_fields,
            is_critical=body.is_critical,
            exposed_to_tuning=body.exposed_to_tuning,
        )
        return {"question": question}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/exams/questions/{question_id}/mark-exposed")
async def post_mark_question_exposed(
    question_id: QuestionId,
    body: ExamMarkExposedBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        question = exam_center.mark_question_exposed(
            store, owner=owner, question_id=question_id, reason=body.reason
        )
        return {"question": question}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/exams/blind-eval", status_code=201)
async def post_blind_eval(
    body: ExamBlindEvalBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        run = exam_center.run_blind_paired_eval(
            store,
            owner=owner,
            baseline_version=body.baseline_version,
            candidate_version=body.candidate_version,
            submissions=body.submissions,
            pool=body.pool,
            exclude_exposed=body.exclude_exposed,
            max_per_cluster=body.max_per_cluster,
            seed=body.seed,
        )
        return {"run": run}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


# ── Personal Research Workflow Templates Endpoints ───────────────────────────


@router.get("/templates")
async def get_templates(request: Request, response: Response) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        templates = workflow_templates.list_workflow_templates(store, owner=owner)
        dry_runs = workflow_templates.list_dry_runs(store, owner=owner, limit=20)
        summary = workflow_templates.get_workflow_summary(store, owner=owner)
        return {
            "owner": owner,
            "templates": templates,
            "dry_runs": dry_runs,
            "summary": summary,
        }
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.get("/templates/diff")
async def get_templates_diff(
    request: Request,
    response: Response,
    base_id: str = Query(min_length=1),
    target_id: str = Query(min_length=1),
    sections: str | None = Query(default=None),
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        sec_list = [s.strip() for s in sections.split(",") if s.strip()] if sections else None
        diff_res = workflow_templates.diff_workflow_templates(
            store,
            owner=owner,
            base_template_id=base_id,
            target_template_id=target_id,
            sections=sec_list,
        )
        return {"diff": diff_res}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/templates", status_code=201)
async def post_template(
    body: TemplateCreateBody, request: Request, response: Response
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        template = workflow_templates.create_workflow_template(
            store,
            owner=owner,
            name=body.name,
            description=body.description,
            natural_language_spec=body.natural_language_spec,
            fixed_rules=body.fixed_rules,
            per_run_inputs=body.per_run_inputs,
            open_ambiguities=body.open_ambiguities,
            steps=body.steps,
            branch_name=body.branch_name,
        )
        return {"template": template}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/templates/{template_id}/branch", status_code=201)
async def post_template_branch(
    template_id: TemplateId,
    body: TemplateBranchBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        template = workflow_templates.branch_workflow_template(
            store,
            owner=owner,
            parent_template_id=template_id,
            branch_name=body.branch_name,
            name=body.name,
            fixed_rules=body.fixed_rules,
            per_run_inputs=body.per_run_inputs,
            open_ambiguities=body.open_ambiguities,
            steps=body.steps,
            change_note=body.change_note,
        )
        return {"template": template}
    except Exception as exc:
        _raise_domain_error(exc)
        raise


@router.post("/templates/{template_id}/dry-run")
async def post_template_dry_run(
    template_id: TemplateId,
    body: TemplateDryRunBody,
    request: Request,
    response: Response,
) -> dict[str, Any]:
    store, owner = _store_and_owner(request, response)
    try:
        result = workflow_templates.dry_run_template(
            store,
            owner=owner,
            template_id=template_id,
            sample_inputs=body.sample_inputs,
            snapshot_data=body.snapshot_data,
        )
        return {"dry_run": result}
    except Exception as exc:
        _raise_domain_error(exc)
        raise
