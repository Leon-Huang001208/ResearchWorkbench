"""Versioned Report Workflow management and native Claw run APIs."""

from __future__ import annotations

import asyncio

from fastapi import APIRouter, Depends, Request, UploadFile

from .report_workflows import agent_executors as ae
from .report_workflows import collaboration_acl as acl
from .report_workflows import correction_impact as ci
from .report_workflows import delivery_plans as dp
from .report_workflows import draft_handoff as dh
from .report_workflows import editor
from .report_workflows import knowledge_views as kv
from .report_workflows import modern_export as me
from .report_workflows import office_companion as oc
from .report_workflows import ooxml_engine as oox
from .report_workflows import orchestration as orch
from .report_workflows import periodic_refresh as pr
from .report_workflows import placeholder_rules as plr
from .report_workflows import production_control as prod
from .report_workflows import quality_gates as qg
from .report_workflows import quality_rules_check as qrc
from .report_workflows import smart_templates as st
from .report_workflows import smart_update as su
from .report_workflows import template_packages as tp
from .report_workflows.models import ReportWorkflowManifest, WorkflowSchedule
from .report_workflows.route_parts import handlers as _h
from .report_workflows.route_parts import schemas as s
from .report_workflows.route_parts.access_guards import (
    _authorize_handoff_content,
    _authorize_source_run,
    _controlled_pdf,
    _delivery_denied,
    _guard_editor_preview,
    _protected_run,
    _read_staged_pdf,
    _records,
    _reject_related,
    _report_grant,
    _verify_origin,
    _verify_upload,
    open_session_file,
    upload_principal,
)
from .report_workflows.route_parts.schemas import (
    ArtifactIngestRequest,
    ClaimRunRequest,
    DeliveryCorrectionPlanRequest,
    DeliveryNotificationSummaryRequest,
    DeliveryPresendVerifyRequest,
    DeliveryTrackingRequest,
    DispatchRunRequest,
    DraftUpdate,
    ExternalStatusUpdateRequest,
    IndependentFile,
    QuickCreateWorkflowRequest,
    RenameWorkflowRequest,
    ReorderWorkflowsRequest,
    ReviewRunRequest,
    WorkflowCopy,
)

__all__ = [
    "ArtifactIngestRequest",
    "ClaimRunRequest",
    "DeliveryCorrectionPlanRequest",
    "DeliveryNotificationSummaryRequest",
    "DeliveryPresendVerifyRequest",
    "DeliveryTrackingRequest",
    "DispatchRunRequest",
    "DraftUpdate",
    "ExternalStatusUpdateRequest",
    "IndependentFile",
    "QuickCreateWorkflowRequest",
    "RenameWorkflowRequest",
    "ReorderWorkflowsRequest",
    "ReviewRunRequest",
    "WorkflowCopy",
    "_authorize_handoff_content",
    "_authorize_source_run",
    "_controlled_pdf",
    "_delivery_denied",
    "_guard_editor_preview",
    "_protected_run",
    "_read_staged_pdf",
    "_records",
    "_reject_related",
    "_report_grant",
    "_verify_origin",
    "_verify_upload",
    "open_session_file",
    "router",
    "upload_principal",
]

router = APIRouter(prefix="/api/research", dependencies=[Depends(_authorize_handoff_content)])


@router.get("/report-workflows")
async def report_workflows(request: Request):
    return {"items": request.app.state.research.report_workflows.list()}


@router.get("/report-workflows/due")
async def due_report_workflows(req: Request, due_only: bool = True, include_drafts: bool = False):
    return req.app.state.research.report_workflows.harness.list_workflows(
        due_only=due_only, include_drafts=include_drafts
    )


@router.post("/report-workflows/quick-create", status_code=201)
async def quick_create_report_workflow(body: QuickCreateWorkflowRequest, request: Request):
    return _h.quick_create_workflow_handler(body, request)


@router.post("/report-workflows", status_code=201)
async def create_report_workflow(body: ReportWorkflowManifest, request: Request):
    return request.app.state.research.report_workflows.create_draft(body.model_dump())


@router.get("/report-workflows/providers")
async def excel_providers(request: Request):
    return {"items": request.app.state.research.report_workflows.provider_status()}


@router.post("/report-workflows/providers/{provider_id}/probe")
async def probe_excel_provider(
    provider_id: str, req: Request, idempotency_key: s.IdempotencyKeyHeader
):
    return await asyncio.to_thread(
        req.app.state.research.report_workflows.probe, provider_id, idempotency_key
    )


@router.post("/report-workflows/migrations")
async def migrate_report_workflows(request: Request, dry_run: bool = True):
    return request.app.state.research.report_workflows.migrate_legacy(dry_run=dry_run)


@router.put("/report-workflows/order")
async def reorder_report_workflows(body: ReorderWorkflowsRequest, request: Request):
    return {"items": request.app.state.research.report_workflows.reorder(body.workflow_ids)}


@router.get("/report-workflows/{workflow_id}")
async def report_workflow(workflow_id: str, request: Request):
    return request.app.state.research.report_workflows.detail(workflow_id)


@router.patch("/report-workflows/{workflow_id}/rename")
async def rename_report_workflow(workflow_id: str, body: RenameWorkflowRequest, request: Request):
    return request.app.state.research.report_workflows.rename(workflow_id, body.name)


@router.delete("/report-workflows/{workflow_id}")
async def delete_report_workflow(workflow_id: str, request: Request):
    return request.app.state.research.report_workflows.delete(workflow_id)


@router.get("/report-workflows/{workflow_id}/brief")
async def report_workflow_brief(workflow_id: str, req: Request, p: s.WorkflowBriefDep):
    return _h.workflow_brief_handler(
        workflow_id,
        req,
        run_id=p.run_id,
        period_label=p.period_label,
        include_templates=p.include_templates,
    )


@router.post("/report-workflows/{workflow_id}/dispatch", status_code=201)
async def dispatch_report_workflow(workflow_id: str, body: DispatchRunRequest, request: Request):
    return await _h.dispatch_workflow_handler(workflow_id, body, request)


@router.post("/report-workflows/{workflow_id}/claim")
async def claim_report_workflow_run(workflow_id: str, body: ClaimRunRequest, request: Request):
    return _h.claim_workflow_run_handler(workflow_id, body, request)


@router.post("/report-workflows/{workflow_id}/weekly-production/prepare")
async def prepare_weekly_production(workflow_id: str, request: Request):
    return await asyncio.to_thread(
        request.app.state.research.report_workflows.prepare_weekly_production, workflow_id
    )


@router.patch("/report-workflows/{workflow_id}/draft")
async def update_report_workflow_draft(workflow_id: str, body: DraftUpdate, request: Request):
    return request.app.state.research.report_workflows.update_draft(
        workflow_id, **body.model_dump()
    )


@router.post("/report-workflows/{workflow_id}/copy", status_code=201)
async def copy_report_workflow(workflow_id: str, body: WorkflowCopy, request: Request):
    return request.app.state.research.report_workflows.copy(
        workflow_id, body.id, body.name, body.version
    )


@router.post("/report-workflows/{workflow_id}/resources", status_code=201)
async def upload_report_resource(
    workflow_id: str, request: Request, file: UploadFile, path: s.ResourcePathForm
):
    return await _h.upload_report_resource_handler(workflow_id, request, file, path)


@router.post("/report-workflows/{workflow_id}/versions", status_code=201)
async def create_report_version(workflow_id: str, request: Request):
    return request.app.state.research.report_workflows.create_version(workflow_id)


@router.get("/report-workflows/{workflow_id}/versions")
async def report_versions(workflow_id: str, request: Request):
    return {"items": request.app.state.research.report_workflows.versions(workflow_id)}


@router.post("/report-workflows/{workflow_id}/versions/{version}/publish")
async def publish_report_version(workflow_id: str, version: int, request: Request):
    return request.app.state.research.report_workflows.publish(workflow_id, version)


@router.post("/report-workflows/{workflow_id}/versions/{version}/rollback")
async def rollback_report_version(workflow_id: str, version: int, request: Request):
    return request.app.state.research.report_workflows.rollback(workflow_id, version)


@router.post("/report-workflows/{workflow_id}/disable")
async def disable_report_workflow(workflow_id: str, request: Request):
    return request.app.state.research.report_workflows.disable(workflow_id)


@router.post("/report-workflows/{workflow_id}/versions/{version}/preflight")
async def preflight_report_version(workflow_id: str, version: int, request: Request):
    return request.app.state.research.report_workflows.catalog.preflight(workflow_id, version)


@router.get("/report-workflows/{workflow_id}/versions/{version}/resources")
async def report_resources(workflow_id: str, version: int, request: Request):
    return _h.report_resources_handler(workflow_id, version, request)


@router.get("/report-workflows/{workflow_id}/versions/{version}/resources/{resource_path:path}")
async def download_report_resource(
    workflow_id: str, version: int, resource_path: str, request: Request
):
    return _h.download_report_resource_handler(workflow_id, version, resource_path, request)


@router.post("/report-workflows/{workflow_id}/runs", status_code=202)
async def run_report_workflow(workflow_id: str, request: Request):
    return await request.app.state.research.report_workflows.runtime.start_run(workflow_id)


@router.post("/report-workflows/{workflow_id}/historical-acceptance-runs", status_code=202)
async def run_historical_report_workflow(workflow_id: str, request: Request):
    return await request.app.state.research.report_workflows.runtime.start_run(
        workflow_id, execution_purpose="historical_acceptance"
    )


@router.get("/report-workflows/{workflow_id}/runs")
async def report_workflow_runs(workflow_id: str, request: Request):
    return {"items": request.app.state.research.report_workflows.runtime.runs(workflow_id)}


@router.get("/report-workflows/{workflow_id}/schedule")
async def report_workflow_schedule(workflow_id: str, request: Request):
    return request.app.state.research.report_workflows.runtime.schedule(workflow_id)


@router.put("/report-workflows/{workflow_id}/schedule")
async def save_report_workflow_schedule(workflow_id: str, body: WorkflowSchedule, request: Request):
    return request.app.state.research.report_workflows.runtime.put_schedule(
        workflow_id, body.model_dump()
    )


@router.get("/report-runs/delivery-channels")
def report_delivery_channels_list(request: Request):
    return dp.list_available_channels_route(request)


@router.get("/report-runs/{run_id}")
async def report_run(run_id: str, request: Request):
    return _h.report_run_handler(run_id, request)


@router.post("/report-runs/{run_id}/cancel")
async def cancel_report_run(run_id: str, request: Request):
    return await _h.cancel_report_run_handler(run_id, request)


@router.post("/report-runs/{run_id}/retry", status_code=202)
async def retry_report_run(run_id: str, request: Request):
    return await request.app.state.research.report_workflows.runtime.retry(run_id)


@router.get("/report-runs/{run_id}/refresh-manifests")
async def report_refresh_manifests(run_id: str, request: Request):
    return _h.report_refresh_manifests_handler(run_id, request)


@router.get("/report-runs/{run_id}/delivery")
async def report_delivery(run_id: str, request: Request):
    return _h.report_delivery_handler(run_id, request)


@router.get("/report-runs/{run_id}/brief")
async def report_run_brief(run_id: str, request: Request, include_templates: bool = True):
    return _h.report_run_brief_handler(run_id, request, include_templates=include_templates)


@router.patch("/report-runs/{run_id}/status")
async def update_report_run_status(
    run_id: str, body: ExternalStatusUpdateRequest, request: Request
):
    return _h.update_run_status_handler(run_id, body, request)


@router.post("/report-runs/{run_id}/artifacts", status_code=201)
async def upload_report_run_artifact(
    run_id: str, req: Request, file: UploadFile, mark_ready_for_review: s.ReadyForReviewForm = False
):
    return await _h.upload_report_run_artifact_handler(run_id, req, file, mark_ready_for_review)


@router.post("/report-runs/{run_id}/artifacts/ingest", status_code=201)
async def ingest_report_run_artifact(run_id: str, body: ArtifactIngestRequest, request: Request):
    return _h.ingest_run_artifact_handler(run_id, body, request)


@router.get("/report-runs/{run_id}/artifacts/{filename}/preview")
async def preview_report_run_artifact(run_id: str, filename: str, request: Request):
    return await _h.preview_report_run_artifact_handler(run_id, filename, request)


@router.get("/report-runs/{run_id}/artifacts/{filename}")
async def download_report_run_artifact(
    run_id: str, filename: str, request: Request, preview: bool = False
):
    return await _h.download_report_run_artifact_handler(run_id, filename, request, preview)


@router.post("/report-runs/{run_id}/review")
async def review_report_run(run_id: str, body: ReviewRunRequest, request: Request):
    return _h.review_run_handler(run_id, body, request)


@router.get("/report-runs/editor/periods")
def report_editor_periods(request: Request):
    return editor.periods(request)


@router.get("/report-runs/editor/sources")
def report_editor_sources(request: Request, params: s.EditorSourcesDep):
    return editor.sources(request, kind=params.kind, q=params.q)


@router.post("/report-runs/editor/create", status_code=201)
def report_editor_create(body: editor.CreateDraft, request: Request):
    _authorize_source_run(request, body.source)
    return editor.create_draft(body, request)


@router.post("/report-runs/editor/upload", status_code=201)
def report_editor_upload(request: Request, form: s.EditorUploadDep):
    return _h.editor_upload_handler(request, form)


@router.post("/report-workflows/{workflow_id}/editor", status_code=201)
def report_editor_begin(workflow_id: str, body: editor.StartDraft, request: Request):
    _authorize_source_run(request, body.source)
    return editor.begin(workflow_id, body, request)


@router.post("/report-runs/{run_id}/editor/open")
def report_editor_open_run(run_id: s.EditorOpenRunPathId, request: Request):
    return editor.open_run(run_id, request)


@router.get("/report-runs/{run_id}/editor/{name}")
def report_editor_document(run_id: str, name: s.EditorFilename, request: Request):
    return editor.document(run_id, name, request)


@router.get("/report-runs/{run_id}/editor/{name}/versions/{revision}")
def report_editor_version(
    run_id: str, name: s.EditorFilename, revision: s.EditorRevision, request: Request
):
    return editor.version(run_id, name, revision, request)


@router.patch("/report-runs/{run_id}/editor/{name}")
def report_editor_save_edits(
    run_id: str, name: s.EditorFilename, body: editor.Changes, request: Request
):
    return editor.save_edits(run_id, name, body, request)


@router.post("/report-runs/{run_id}/editor/{name}/office")
def report_editor_upload_office(
    run_id: str, name: s.EditorFilename, req: Request, form: s.EditorUploadOfficeDep
):
    return _h.editor_upload_office_handler(run_id, name, req, form)


@router.post("/report-runs/{run_id}/editor/submit")
def report_editor_submit(run_id: str, body: dict[str, str], request: Request):
    return editor.submit(run_id, body, request)


@router.post("/report-runs/handoffs/preview")
def report_handoff_preview(body: dh.DraftHandoffPayload, request: Request):
    return dh.preview_handoff_route(body, request)


@router.post("/report-runs/handoffs/drafts", status_code=201)
def report_handoff_intake_draft(
    body: dh.DraftHandoffPayload,
    req: Request,
    idempotency_key: s.OptionalIdempotencyKeyHeader = None,
):
    return dh.intake_handoff_route(body, req, idempotency_key=idempotency_key)


@router.get("/report-runs/handoffs/drafts")
def report_handoff_lookup_drafts(request: Request, params: s.HandoffLookupDep):
    return _h.handoff_lookup_handler(request, params)


@router.get("/report-runs/{run_id}/handoff")
def report_handoff_get_run(run_id: s.HandoffRunPathId, request: Request):
    return dh.get_run_handoff_route(run_id, request)


@router.post("/report-runs/{run_id}/editor/{name}/agent", status_code=201)
def report_editor_assign_agent(
    run_id: str, name: s.EditorFilename, body: editor.AgentAssignment, request: Request
):
    return editor.assign_agent(run_id, name, body, request)


@router.delete("/report-runs/{run_id}/agent-tasks/{task_id}")
def report_editor_cancel_agent(run_id: str, task_id: s.AgentTaskPathId, request: Request):
    return editor.cancel_agent(run_id, task_id, request)


@router.get("/report-runs/editor/agent-tasks")
def report_editor_next_task(grant_id: s.GrantIdQuery, request: Request):
    return editor.next_agent_task(grant_id, request)


@router.post("/report-runs/{run_id}/agent-result")
def report_editor_apply_agent(run_id: str, body: editor.AgentResult, request: Request):
    return editor.apply_agent(run_id, body, request)


@router.get("/report-templates")
def report_smart_templates_list(request: Request, params: s.SmartTemplatesListDep):
    return st.list_templates(request, scope=params.scope, dimension=params.dimension, q=params.q)


@router.post("/report-templates/extract")
def report_smart_templates_extract(request: Request, form: s.SmartTemplatesExtractDep):
    return _h.extract_smart_templates_handler(request, form)


@router.post("/report-templates", status_code=201)
def report_smart_templates_save(body: st.SaveSmartTemplateRequest, request: Request):
    return st.save_template(body, request)


@router.patch("/report-templates/{template_id}")
def report_smart_templates_update(
    template_id: s.SmartTemplateId, body: st.UpdateSmartTemplateRequest, request: Request
):
    return st.update_template(template_id, body, request)


@router.delete("/report-templates/{template_id}")
def report_smart_templates_delete(template_id: s.SmartTemplateId, request: Request):
    return st.delete_template(template_id, request)


@router.post("/report-templates/{template_id}/apply", status_code=201)
def report_smart_templates_apply(
    template_id: s.SmartTemplateId, body: st.ApplySmartTemplateRequest, request: Request
):
    return st.apply_template(template_id, body, request)


@router.patch("/report-templates/{template_id}/bindings")
def report_smart_templates_confirm_bindings(
    template_id: s.SmartTemplateId, body: su.ConfirmBindingsRequest, request: Request
):
    return su.confirm_bindings(template_id, body, request)


@router.post("/report-templates/{template_id}/smart-update", status_code=201)
def report_smart_templates_smart_update(
    template_id: s.SmartTemplateId, request: Request, form: s.SmartUpdateDep
):
    return _h.run_smart_update_handler(template_id, request, form)


@router.post("/report-runs/{run_id}/smart-update/apply-item")
def report_run_smart_update_apply_item(
    run_id: str, body: su.ApplyUpdateItemRequest, request: Request
):
    return su.apply_update_item(run_id, body, request)


@router.get("/report-style-rules")
def report_style_rules_list(request: Request, params: s.StyleRulesListDep):
    return _h.style_rules_list_handler(request, params)


@router.post("/report-style-rules", status_code=201)
def report_style_rules_create(body: su.StyleRuleCreateRequest, request: Request):
    return su.create_style_rule(body, request)


@router.patch("/report-style-rules/{rule_id}")
def report_style_rules_update(
    rule_id: s.StyleRuleId, body: su.StyleRuleUpdateRequest, request: Request
):
    return su.update_style_rule(rule_id, body, request)


@router.delete("/report-style-rules/{rule_id}")
def report_style_rules_delete(rule_id: s.StyleRuleId, request: Request):
    return su.delete_style_rule(rule_id, request)


@router.get("/report-workflows/{workflow_id}/orchestration")
def report_workflow_orchestration_get(workflow_id: s.WorkflowPathId, request: Request):
    return orch.get_workflow_orchestration(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/orchestration")
def report_workflow_orchestration_save(
    workflow_id: s.WorkflowPathId, body: orch.OrchestrationConfigUpdate, request: Request
):
    return orch.save_workflow_orchestration(workflow_id, body, request)


@router.get("/report-runs/{run_id}/collaborations")
def report_run_collaborations_list(run_id: s.RunPathId, request: Request):
    return orch.list_run_collaborations(run_id, request)


@router.post("/report-runs/{run_id}/collaborations", status_code=201)
def report_run_collaborations_add(
    run_id: s.RunPathId, body: orch.AddRunCollaborationRequest, request: Request
):
    return orch.add_run_collaboration(run_id, body, request)


@router.patch("/report-runs/{run_id}/collaborations/{collab_id}")
def report_run_collaborations_update(
    run_id: s.RunPathId,
    collab_id: s.CollabPathId,
    body: orch.UpdateRunCollaborationRequest,
    request: Request,
):
    return orch.update_run_collaboration(run_id, collab_id, body, request)


@router.post("/report-runs/{run_id}/save-as-workflow", status_code=201)
def report_run_save_as_workflow(
    run_id: s.RunPathId, body: orch.SaveRunAsWorkflowRequest, request: Request
):
    return orch.save_run_as_workflow(run_id, body, request)


@router.get("/report-workflows/{workflow_id}/production-control")
def report_workflow_production_control_get(workflow_id: s.WorkflowPathId, request: Request):
    return prod.get_workflow_production_control(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/production-control")
def report_workflow_production_control_save(
    workflow_id: s.WorkflowPathId, body: prod.ProductionControlPolicyUpdate, request: Request
):
    return prod.save_workflow_production_control(workflow_id, body, request)


@router.post("/report-workflows/{workflow_id}/signals")
def report_workflow_signal_emit(
    workflow_id: s.WorkflowPathId, body: prod.SignalEmitRequest, request: Request
):
    return prod.emit_workflow_signal(workflow_id, body, request)


@router.post("/report-runs/{run_id}/recovery/diagnose")
def report_run_recovery_diagnose(
    run_id: s.RunPathId, body: prod.RecoveryDiagnoseRequest, request: Request
):
    return prod.diagnose_and_recover_run(run_id, body, request)


@router.get("/report-runs/{run_id}/budget")
def report_run_budget_get(run_id: s.RunPathId, request: Request):
    return prod.get_run_budget_and_control(run_id, request)


@router.post("/report-runs/{run_id}/usage")
def report_run_usage_record(run_id: s.RunPathId, body: prod.UsageRecordRequest, request: Request):
    return prod.record_run_usage(run_id, body, request)


@router.get("/report-workflows/{workflow_id}/quality-policy")
def report_workflow_quality_policy_get(workflow_id: s.WorkflowPathId, request: Request):
    return qg.get_workflow_quality_policy(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/quality-policy")
def report_workflow_quality_policy_save(
    workflow_id: s.WorkflowPathId, body: qg.QualityPolicyUpdate, request: Request
):
    return qg.save_workflow_quality_policy(workflow_id, body, request)


@router.post("/report-runs/{run_id}/quality-check")
def report_run_quality_check(
    run_id: s.RunPathId, body: qg.RunQualityCheckRequest, request: Request
):
    return qg.run_quality_check(run_id, body, request)


@router.get("/report-runs/{run_id}/review-pack")
def report_run_review_pack(
    run_id: s.RunPathId, request: Request, filename: s.ReviewPackFilenameQuery = ""
):
    return qg.get_run_review_pack(run_id, request, filename=filename)


@router.post("/report-runs/{run_id}/quality-issues/{issue_id}/resolve")
def report_run_quality_issue_resolve(
    run_id: s.RunPathId,
    issue_id: s.QualityIssuePathId,
    body: qg.ResolveQualityIssueRequest,
    request: Request,
):
    return qg.resolve_quality_issue(run_id, issue_id, body, request)


@router.post("/report-runs/{run_id}/annotations", status_code=201)
def report_run_annotation_create(
    run_id: s.RunPathId, body: qg.CreateAnnotationRequest, request: Request
):
    return qg.create_annotation(run_id, body, request)


@router.patch("/report-runs/{run_id}/annotations/{annotation_id}")
def report_run_annotation_update(
    run_id: s.RunPathId,
    annotation_id: s.AnnotationPathId,
    body: qg.UpdateAnnotationRequest,
    request: Request,
):
    return qg.update_annotation(run_id, annotation_id, body, request)


@router.get("/report-workflows/{workflow_id}/access-policy")
def report_workflow_access_policy_get(workflow_id: s.WorkflowPathId, request: Request):
    return acl.get_workflow_access_policy(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/access-policy")
def report_workflow_access_policy_save(
    workflow_id: s.WorkflowPathId, body: acl.AccessPolicyUpdate, request: Request
):
    return acl.save_workflow_access_policy(workflow_id, body, request)


@router.get("/report-runs/{run_id}/collaboration")
def report_run_collaboration_get(run_id: s.RunPathId, request: Request):
    return acl.get_run_collaboration(run_id, request)


@router.post("/report-runs/{run_id}/shares", status_code=201)
def report_run_share_create(
    run_id: s.RunPathId, body: acl.CreateShareGrantRequest, request: Request
):
    return acl.create_share_grant(run_id, body, request)


@router.post("/report-runs/{run_id}/shares/{grant_id}/revoke")
def report_run_share_revoke(
    run_id: s.RunPathId,
    grant_id: s.ShareGrantPathId,
    body: acl.RevokeShareGrantRequest,
    request: Request,
):
    return acl.revoke_share_grant(run_id, grant_id, body, request)


@router.post("/report-runs/{run_id}/access-check")
def report_run_access_check(run_id: s.RunPathId, body: acl.AccessCheckRequest, request: Request):
    return acl.check_run_access(run_id, body, request)


@router.post("/report-runs/{run_id}/chapters", status_code=201)
def report_run_chapter_upsert(
    run_id: s.RunPathId, body: acl.UpsertChapterAssignmentRequest, request: Request
):
    return acl.upsert_chapter_assignment(run_id, body, request)


@router.post("/report-runs/{run_id}/conflicts", status_code=201)
def report_run_conflict_create(
    run_id: s.RunPathId, body: acl.CreateConflictRequest, request: Request
):
    return acl.create_conflict(run_id, body, request)


@router.post("/report-runs/{run_id}/conflicts/{conflict_id}/merge")
def report_run_conflict_merge(
    run_id: s.RunPathId,
    conflict_id: s.ConflictPathId,
    body: acl.MergeConflictRequest,
    request: Request,
):
    return acl.merge_conflict(run_id, conflict_id, body, request)


@router.get("/report-workflows/{workflow_id}/knowledge-policy")
def report_workflow_knowledge_policy_get(workflow_id: s.WorkflowPathId, request: Request):
    return kv.get_workflow_knowledge_policy(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/knowledge-policy")
def report_workflow_knowledge_policy_save(
    workflow_id: s.WorkflowPathId, body: kv.KnowledgePolicyUpdate, request: Request
):
    return kv.save_workflow_knowledge_policy(workflow_id, body, request)


@router.post("/report-runs/{run_id}/knowledge-ingest")
def report_run_knowledge_ingest(run_id: s.RunPathId, body: kv.IngestRunRequest, request: Request):
    return kv.ingest_run_to_knowledge(run_id, body, request)


@router.get("/report-library/search")
def report_library_search(request: Request, params: s.ReportLibrarySearchDep):
    return kv.search_report_library(request, **params.__dict__)


@router.get("/report-viewpoints")
def report_viewpoints_list(request: Request, params: s.ViewpointsListDep):
    return kv.list_viewpoints(request, **params.__dict__)


@router.get("/report-viewpoints/trace")
def report_viewpoints_trace(request: Request, params: s.ViewpointsTraceDep):
    return kv.trace_earliest_viewpoint(request, **params.__dict__)


@router.patch("/report-viewpoints/{viewpoint_id}")
def report_viewpoint_update(
    viewpoint_id: s.ViewpointPathId, body: kv.UpdateViewpointRequest, request: Request
):
    return kv.update_viewpoint(viewpoint_id, body, request)


@router.post("/report-viewpoints/{viewpoint_id}/verify")
def report_viewpoint_verify(
    viewpoint_id: s.ViewpointPathId, body: kv.VerifyViewpointRequest, request: Request
):
    return kv.verify_viewpoint(viewpoint_id, body, request)


@router.get("/report-workflows/{workflow_id}/delivery-plans")
def report_workflow_delivery_plans_list(workflow_id: s.WorkflowPathId, request: Request):
    return dp.list_workflow_delivery_plans(workflow_id, request)


@router.post("/report-workflows/{workflow_id}/delivery-plans", status_code=201)
def report_workflow_delivery_plans_save(
    workflow_id: s.WorkflowPathId, body: dp.SaveDeliveryPlanRequest, request: Request
):
    return dp.save_workflow_delivery_plan(workflow_id, body, request)


@router.delete("/report-workflows/{workflow_id}/delivery-plans/{plan_id}")
def report_workflow_delivery_plans_delete(
    workflow_id: s.WorkflowPathId, plan_id: s.DeliveryPlanPathId, request: Request
):
    return dp.delete_workflow_delivery_plan(workflow_id, plan_id, request)


@router.get("/report-runs/{run_id}/deliveries")
def report_run_deliveries_list(run_id: s.RunPathId, request: Request):
    return dp.list_run_deliveries(run_id, request)


@router.post("/report-runs/{run_id}/deliveries/preview")
def report_run_deliveries_preview(
    run_id: s.RunPathId, body: dp.ExecuteDeliveryRequest, request: Request
):
    return dp.preview_run_delivery(run_id, body, request)


@router.post("/report-runs/{run_id}/deliveries/execute", status_code=201)
def report_run_deliveries_execute(
    run_id: s.RunPathId, body: dp.ExecuteDeliveryRequest, request: Request
):
    return dp.execute_run_delivery(run_id, body, request)


@router.post("/report-runs/{run_id}/deliveries/{delivery_id}/retry-failed")
def report_run_deliveries_retry_failed(
    run_id: s.RunPathId,
    delivery_id: s.DeliveryExecPathId,
    body: dp.RetryDeliveryRequest,
    request: Request,
):
    return dp.retry_failed_delivery_targets(run_id, delivery_id, body, request)


@router.post("/report-runs/{run_id}/deliveries/presend-verify")
def report_run_deliveries_presend_verify(
    run_id: s.RunPathId, body: DeliveryPresendVerifyRequest, request: Request
):
    """发送前对固定客户 PDF 执行更正窗、字节哈希、定稿绑定与送达状态同步核验（绝不执行实际外发）。"""
    return _h.presend_verify_handler(run_id, body, request)


@router.post("/report-runs/{run_id}/deliveries/tracking")
def report_run_deliveries_tracking(
    run_id: s.RunPathId, body: DeliveryTrackingRequest, request: Request
):
    """基于本期报告核验交付审批范围、变更项及目标渠道送达证据（只读建议，绝不执行外发）。"""
    return _h.delivery_tracking_handler(run_id, body, request)


@router.post("/report-runs/{run_id}/deliveries/correction-plan")
def report_run_deliveries_correction_plan(
    run_id: s.RunPathId, body: DeliveryCorrectionPlanRequest, request: Request
):
    """对比旧版与更正版报告内容及受影响暴露目标，生成补发/撤权处置计划（绝不执行外发）。"""
    return _h.correction_plan_handler(run_id, body, request)


@router.post("/report-runs/{run_id}/deliveries/notifications/summary")
def report_run_deliveries_notifications_summary(
    run_id: s.RunPathId, body: DeliveryNotificationSummaryRequest, request: Request
):
    """投影本期报告相关的通知聚合分组（纯只读摘要，绝不执行外发）。"""
    return _h.notifications_summary_handler(run_id, body, request)


@router.get("/report-agents")
def report_agents_list(request: Request, workflow_id: s.AgentWorkflowIdQuery = ""):
    return ae.list_agents(request, workflow_id=workflow_id)


@router.post("/report-agents", status_code=201)
def report_agents_save(body: ae.SaveAgentProfileRequest, request: Request):
    return ae.save_agent(body, request)


@router.delete("/report-agents/{agent_id}")
def report_agents_delete(agent_id: s.AgentProfilePathId, request: Request):
    return ae.delete_agent(agent_id, request)


@router.post("/report-agents/default")
def report_agents_set_default(body: ae.SetDefaultAgentRequest, request: Request):
    return ae.set_default_agent(body, request)


@router.post("/report-agents/{agent_id}/probe")
def report_agents_probe(agent_id: s.AgentProfilePathId, request: Request):
    return ae.probe_agent(agent_id, request)


@router.post("/report-runs/{run_id}/agent-execute", status_code=201)
def report_run_agent_execute(run_id: s.RunPathId, body: ae.ExecuteAgentRequest, request: Request):
    return ae.execute_agent_job(run_id, body, request)


@router.get("/report-runs/{run_id}/agent-jobs")
def report_run_agent_jobs_list(run_id: s.RunPathId, request: Request):
    return ae.list_run_agent_jobs(run_id, request)


@router.get("/report-agent-jobs/{job_id}")
def report_agent_job_get(job_id: s.AgentJobPathId, request: Request):
    return ae.get_agent_job(job_id, request)


@router.post("/report-agent-jobs/{job_id}/cancel")
def report_agent_job_cancel(job_id: s.AgentJobPathId, request: Request):
    return ae.cancel_agent_job(job_id, request)


@router.post("/report-agent-jobs/{job_id}/apply")
def report_agent_job_apply(
    job_id: s.AgentJobPathId, body: ae.ApplyAgentJobRequest, request: Request
):
    return ae.apply_agent_job(job_id, body, request)


@router.get("/report-runs/{run_id}/editor/{filename}/preview-status")
def report_editor_preview_status(
    run_id: s.RunPathId, filename: s.PreviewFilenamePath, req: Request
):
    return _h.preview_status_handler(run_id, filename, req)


@router.post("/report-runs/{run_id}/editor/{filename}/preview-render")
def report_editor_preview_render(
    run_id: s.RunPathId,
    filename: s.PreviewFilenamePath,
    req: Request,
    force: s.PreviewForceQuery = False,
):
    return _h.preview_render_handler(run_id, filename, req, force=force)


@router.get("/report-runs/{run_id}/editor/{filename}/preview.pdf")
def report_editor_preview_pdf(
    run_id: s.RunPathId,
    filename: s.PreviewFilenamePath,
    req: Request,
    download: s.PreviewDownloadQuery = False,
):
    return _h.preview_pdf_handler(run_id, filename, req, download=download)


@router.get("/report-runs/{run_id}/editor/{filename}/preview-pages/{page_no}")
def report_editor_preview_page(
    run_id: s.RunPathId, filename: s.PreviewFilenamePath, page_no: s.PreviewPageNoPath, req: Request
):
    return _h.preview_page_handler(run_id, filename, page_no, req)


@router.get("/office-addin/bootstrap")
def office_addin_bootstrap(request: Request):
    return oc.bootstrap(request)


@router.get("/office-addin/manifest.xml")
def office_addin_manifest(request: Request, origin: s.ManifestOriginQuery = None):
    return oc.manifest_response(request, origin=origin)


@router.get("/office-addin/threads/{doc_key}")
def office_addin_thread_get(doc_key: s.DocKeyPath, request: Request):
    return oc.get_thread(doc_key, request)


@router.delete("/office-addin/threads/{doc_key}", description=s.DESC["thread_clear"])
def office_addin_thread_clear(doc_key: s.DocKeyPath, request: Request):
    return oc.clear_thread(doc_key, request)


@router.post("/office-addin/stream")
def office_addin_stream(body: oc.OfficeStreamRequest, request: Request):
    return oc.stream_route(body, request)


@router.post(
    "/report-runs/{run_id}/companion/apply-operations", description=s.DESC["companion_apply"]
)
def report_run_companion_apply_operations(
    run_id: s.RunPathId, body: oc.ApplyWebOperationsRequest, request: Request
):
    return oc.apply_web_operations(run_id, body, request)


@router.post("/report-runs/{run_id}/open-in-office", description=s.DESC["open_in_office"])
def report_run_open_in_office(run_id: s.RunPathId, body: oc.OpenInOfficeRequest, request: Request):
    return oc.open_in_office(run_id, body, request)


@router.get("/report-runs/{run_id}/citations")
def report_run_citations_get(run_id: s.RunPathId, request: Request):
    return ci.get_run_citations_route(run_id, request)


@router.put("/report-runs/{run_id}/citations", description=s.DESC["citations_upsert"])
def report_run_citations_upsert(
    run_id: s.RunPathId, body: ci.UpsertCitationsRequest, request: Request
):
    return ci.upsert_run_citations_route(run_id, body, request)


@router.post("/report-runs/corrections/analyze")
def report_corrections_analyze_all(body: ci.CorrectionEventRequest, request: Request):
    return ci.analyze_correction_route(body, request)


@router.post("/report-runs/{run_id}/corrections/analyze")
def report_run_corrections_analyze(
    run_id: s.RunPathId, body: ci.CorrectionEventRequest, request: Request
):
    return ci.analyze_run_correction_route(run_id, body, request)


@router.post("/report-runs/{run_id}/corrections/apply", description=s.DESC["corrections_apply"])
def report_run_corrections_apply(
    run_id: s.RunPathId, body: ci.ApplyCorrectionRequest, request: Request
):
    return ci.apply_run_correction_route(run_id, body, request)


@router.get("/report-runs/{run_id}/refresh-status")
def report_run_refresh_status(run_id: s.RunPathId, request: Request):
    return pr.get_refresh_status_route(run_id, request)


@router.post("/report-runs/{run_id}/refresh-data", description=s.DESC["refresh_data"])
def report_run_refresh_data(
    run_id: s.RunPathId, body: pr.TriggerPeriodicRefreshRequest, request: Request
):
    return pr.trigger_periodic_refresh_route(run_id, body, request)


@router.post("/report-runs/{run_id}/rules-check", description=s.DESC["rules_check"])
def report_run_rules_check(
    run_id: s.RunPathId, request: Request, body: qrc.RulesCheckRequest | None = None
):
    return qrc.run_rules_check_route(run_id, request, body)


@router.post("/report-runs/{run_id}/viewpoints/sync-logic", description=s.DESC["viewpoints_sync"])
def report_run_viewpoints_sync_logic(
    run_id: s.RunPathId, request: Request, body: kv.SyncViewpointsToLogicRequest | None = None
):
    return kv.sync_viewpoints_to_logic_route(run_id, request, body)


@router.get("/report-runs/{run_id}/placeholders")
def report_run_placeholders_list(
    run_id: s.RunPathId, request: Request, filename: s.PlaceholderFilenameQuery = ""
):
    return plr.list_run_placeholders_route(run_id, request, filename=filename)


@router.put("/report-runs/{run_id}/placeholders", description=s.DESC["placeholders_bulk"])
def report_run_placeholders_bulk_upsert(
    run_id: s.RunPathId, body: plr.BulkPlaceholderRulesRequest, request: Request
):
    return plr.bulk_upsert_run_placeholders_route(run_id, body, request)


@router.put(
    "/report-runs/{run_id}/placeholders/{slot_id}", description=s.DESC["placeholder_upsert"]
)
def report_run_placeholder_upsert(
    run_id: s.RunPathId, slot_id: s.SlotPathId, body: plr.PlaceholderSlotRule, request: Request
):
    return plr.upsert_run_placeholder_route(run_id, slot_id, body, request)


@router.delete(
    "/report-runs/{run_id}/placeholders/{slot_id}", description=s.DESC["placeholder_delete"]
)
def report_run_placeholder_delete(run_id: s.RunPathId, slot_id: s.SlotPathId, request: Request):
    return plr.delete_run_placeholder_route(run_id, slot_id, request)


@router.post(
    "/report-runs/{run_id}/placeholders/{slot_id}/rerun", description=s.DESC["placeholder_rerun"]
)
def report_run_placeholder_rerun(
    run_id: s.RunPathId,
    slot_id: s.SlotPathId,
    body: plr.RerunPlaceholderSlotRequest,
    request: Request,
):
    return plr.rerun_run_placeholder_route(run_id, slot_id, body, request)


@router.get("/report-runs/{run_id}/ooxml/{filename}/charts")
def report_run_ooxml_charts_inspect(
    run_id: s.RunPathId, filename: s.OoxmlFilenamePath, request: Request
):
    return oox.inspect_run_charts_route(run_id, filename, request)


@router.post(
    "/report-runs/{run_id}/ooxml/{filename}/charts/update",
    description=s.DESC["ooxml_charts_update"],
)
def report_run_ooxml_charts_update(
    run_id: s.RunPathId,
    filename: s.OoxmlFilenamePath,
    body: oox.UpdateEmbeddedChartsRequest,
    request: Request,
):
    return oox.update_run_charts_route(run_id, filename, body, request)


@router.post(
    "/report-runs/{run_id}/ooxml/{filename}/workbook/writeback",
    description=s.DESC["ooxml_workbook_writeback"],
)
def report_run_ooxml_workbook_writeback(
    run_id: s.RunPathId,
    filename: s.OoxmlFilenamePath,
    body: oox.ExcelWorkbookWritebackRequest,
    request: Request,
):
    return oox.writeback_run_workbook_route(run_id, filename, body, request)


@router.get("/report-runs/export/capabilities")
def report_runs_modern_export_capabilities():
    return me.detect_export_capabilities()


@router.post("/report-runs/{run_id}/export/modern", description=s.DESC["modern_export"])
def report_run_modern_export(run_id: s.RunPathId, body: me.ModernExportRequest, request: Request):
    return me.export_run_modern_route(run_id, body, request)


@router.get("/report-template-packages")
def report_template_packages_list(request: Request, params: s.TemplatePackagesListDep):
    return tp.list_template_packages_route(request, workflow_id=params.workflow_id, fmt=params.fmt)


@router.post("/report-template-packages", status_code=201, description=s.DESC["pkg_create"])
def report_template_packages_create(body: tp.CreateTemplatePackageRequest, request: Request):
    return _h.create_template_package_handler(body, request)


@router.post("/report-template-packages/upload", status_code=201, description=s.DESC["pkg_upload"])
async def report_template_packages_upload(request: Request, form: s.TemplatePackageUploadDep):
    return await _h.upload_template_package_handler(request, form)


@router.get("/report-template-packages/{package_id}")
def report_template_package_get(package_id: s.TemplatePackagePathId, request: Request):
    return tp.get_template_package_route(package_id, request)


@router.get("/report-template-packages/{package_id}/versions")
def report_template_package_versions_list(package_id: s.TemplatePackagePathId, request: Request):
    return tp.list_template_package_versions_route(package_id, request)


@router.get("/report-template-packages/{package_id}/versions/{version}/diff")
def report_template_package_version_diff(
    package_id: s.TemplatePackagePathId,
    version: s.TemplatePackageVersionPath,
    request: Request,
    against_version: s.AgainstVersionQuery = None,
):
    return tp.diff_template_package_versions_route(
        package_id, version, request, against_version=against_version
    )


@router.get("/report-template-packages/{package_id}/versions/{version}/download")
def report_template_package_version_download(
    package_id: s.TemplatePackagePathId, version: s.TemplatePackageVersionPath, request: Request
):
    return tp.download_template_package_version_route(package_id, version, request)


@router.post("/report-template-packages/{package_id}/ai-edit", description=s.DESC["pkg_ai_edit"])
def report_template_package_ai_edit(
    package_id: s.TemplatePackagePathId, body: tp.AiEditTemplatePackageRequest, request: Request
):
    return tp.ai_edit_template_package_route(package_id, body, request)


@router.post("/report-template-packages/{package_id}/rollback", description=s.DESC["pkg_rollback"])
def report_template_package_rollback(
    package_id: s.TemplatePackagePathId, body: tp.RollbackTemplatePackageRequest, request: Request
):
    return tp.rollback_template_package_route(package_id, body, request)
