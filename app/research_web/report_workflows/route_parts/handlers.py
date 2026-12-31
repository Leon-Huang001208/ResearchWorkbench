"""Multi-line route handler implementations delegated from `report_workflow_routes`."""

from __future__ import annotations

import asyncio
import hashlib
import time
from copy import deepcopy
from typing import Any

from fastapi import Request, UploadFile
from fastapi.responses import FileResponse

from .. import (
    delivery_corrections,
    delivery_notifications,
    delivery_presend,
    delivery_tracking,
    document_preview,
    draft_handoff,
    editor,
    smart_templates,
    smart_update,
    template_packages,
)
from ..models import WorkflowError
from ._facade import _facade
from .schemas import (
    ArtifactIngestRequest,
    ClaimRunRequest,
    DeliveryCorrectionPlanRequest,
    DeliveryNotificationSummaryRequest,
    DeliveryPresendVerifyRequest,
    DeliveryTrackingRequest,
    DispatchRunRequest,
    EditorUploadForm,
    EditorUploadOfficeForm,
    ExternalStatusUpdateRequest,
    HandoffLookupParams,
    QuickCreateWorkflowRequest,
    ReviewRunRequest,
    SmartTemplatesExtractForm,
    SmartUpdateForm,
    StyleRulesListParams,
    TemplatePackageUploadForm,
)


def quick_create_workflow_handler(body: QuickCreateWorkflowRequest, request: Request) -> Any:
    manager = request.app.state.research.report_workflows
    return manager.harness.quick_create_workflow(**body.model_dump(), manager=manager)


def workflow_brief_handler(
    workflow_id: str,
    request: Request,
    *,
    run_id: str | None = None,
    period_label: str | None = None,
    include_templates: bool = True,
) -> Any:
    _facade()._authorize_source_run(request, run_id)
    return request.app.state.research.report_workflows.harness.build_brief(
        workflow_id,
        run_id=run_id,
        period_label=period_label,
        include_templates=include_templates,
    )


async def dispatch_workflow_handler(
    workflow_id: str,
    body: DispatchRunRequest,
    request: Request,
) -> Any:
    return await request.app.state.research.report_workflows.harness.dispatch_with_webhook(
        workflow_id,
        trigger="manual",
        period_label=body.period_label,
        agent_name=body.agent_name,
        revision_notes=body.revision_notes,
        webhook_url=body.webhook_url,
    )


def claim_workflow_run_handler(
    workflow_id: str,
    body: ClaimRunRequest,
    request: Request,
) -> Any:
    facade = _facade()
    facade._authorize_source_run(request, body.run_id)
    return request.app.state.research.report_workflows.harness.claim_run(
        workflow_id,
        grant_id=facade._report_grant(request),
        run_id=body.run_id,
        agent_name=body.agent_name,
        period_label=body.period_label,
    )


def update_run_status_handler(
    run_id: str,
    body: ExternalStatusUpdateRequest,
    request: Request,
) -> Any:
    return request.app.state.research.report_workflows.harness.update_run_status(
        run_id,
        grant_id=_facade()._report_grant(request),
        **body.model_dump(),
    )


def ingest_run_artifact_handler(
    run_id: str,
    body: ArtifactIngestRequest,
    request: Request,
) -> Any:
    return request.app.state.research.report_workflows.harness.ingest_artifact_encoded(
        run_id,
        grant_id=_facade()._report_grant(request),
        **body.model_dump(),
    )


def review_run_handler(run_id: str, body: ReviewRunRequest, request: Request) -> Any:
    return request.app.state.research.report_workflows.harness.review_run(
        run_id,
        decision=body.decision,
        notes=body.notes,
        redispatch=body.redispatch,
        expected_updated_at=body.expected_updated_at,
    )


def editor_upload_handler(request: Request, form: EditorUploadForm) -> Any:
    return editor.upload_draft(
        request,
        file=form.file,
        period=form.period,
        workflow_id=form.workflow_id,
        title=form.title,
        prompt=form.prompt,
        workbook=form.workbook,
    )


def editor_upload_office_handler(
    run_id: str,
    name: str,
    request: Request,
    form: EditorUploadOfficeForm,
) -> Any:
    return editor.upload_office(
        run_id, name, request, form.file, form.revision, form.base, form.resolutions
    )


def handoff_lookup_handler(request: Request, params: HandoffLookupParams) -> Any:
    return draft_handoff.lookup_handoff_route(
        request,
        request_id=params.request_id,
        source_kind=params.source_kind,
        source_run_id=params.source_run_id,
        limit=params.limit,
    )


def style_rules_list_handler(request: Request, params: StyleRulesListParams) -> Any:
    return smart_update.list_style_rules(
        request,
        status=params.status,
        category=params.category,
        workflow_id=params.workflow_id,
        template_id=params.template_id,
    )


def create_template_package_handler(
    body: template_packages.CreateTemplatePackageRequest,
    request: Request,
) -> Any:
    return template_packages.create_template_package_route(
        request,
        name=body.name,
        fmt=body.format,
        workflow_id=body.workflow_id,
        description=body.description,
        sections=body.sections,
        sheets=body.sheets,
    )


async def upload_report_resource_handler(
    workflow_id: str,
    request: Request,
    file: UploadFile,
    path: str,
) -> Any:
    try:
        raw = await file.read(32 * 1024 * 1024 + 1)
        return request.app.state.research.report_workflows.upload_resource(
            workflow_id,
            path,
            raw,
        )
    finally:
        if file is not None:
            await file.close()


def report_resources_handler(workflow_id: str, version: int, request: Request) -> dict[str, Any]:
    items = request.app.state.research.report_workflows.catalog.list_resources(workflow_id, version)
    return {"items": [item.model_dump(mode="json") for item in items]}


def download_report_resource_handler(
    workflow_id: str,
    version: int,
    resource_path: str,
    request: Request,
) -> FileResponse:
    path = request.app.state.research.report_workflows.resource(workflow_id, version, resource_path)
    return FileResponse(path, filename=path.name)


def report_run_handler(run_id: str, request: Request) -> Any:
    runtime = request.app.state.research.report_workflows.runtime
    try:
        return runtime.public_run(runtime._run(run_id))
    except WorkflowError as exc:
        if exc.code != "run_not_found":
            raise
        legacy = request.app.state.research.report_studio
        return legacy.public_run(legacy._run(run_id))


async def cancel_report_run_handler(run_id: str, request: Request) -> Any:
    runtime = request.app.state.research.report_workflows.runtime
    try:
        return await runtime.cancel(run_id)
    except WorkflowError as exc:
        if exc.code != "run_not_found":
            raise
        return await request.app.state.research.report_studio.cancel(run_id)


def report_refresh_manifests_handler(run_id: str, request: Request) -> dict[str, Any]:
    catalog = request.app.state.research.report_workflows.catalog
    manifest = catalog.read_refresh_manifest(run_id)
    workbooks = manifest.get("workbooks")
    return {"items": workbooks if isinstance(workbooks, list) else [manifest]}


def report_delivery_handler(run_id: str, request: Request) -> dict[str, Any]:
    runtime = request.app.state.research.report_workflows.runtime
    row = runtime._run(run_id)
    return {
        "status": row.get("delivery_status", "pending"),
        "artifacts": row.get("artifacts", []),
        "missing": row.get("missing", []),
    }


def report_run_brief_handler(
    run_id: str,
    request: Request,
    include_templates: bool = True,
) -> Any:
    runtime = request.app.state.research.report_workflows.runtime
    row = runtime._run(run_id)
    return request.app.state.research.report_workflows.harness.build_brief(
        row["workflow_id"],
        version=row.get("version"),
        run_id=run_id,
        period_label=row.get("period_label"),
        revision_notes=row.get("revision_notes"),
        include_templates=include_templates,
    )


async def upload_report_run_artifact_handler(
    run_id: str,
    request: Request,
    file: UploadFile,
    mark_ready_for_review: bool = False,
) -> Any:
    try:
        raw = await file.read(32 * 1024 * 1024 + 1)
        return request.app.state.research.report_workflows.harness.ingest_artifact(
            run_id,
            grant_id=_facade()._report_grant(request),
            filename=file.filename or "report.md",
            content_bytes=raw,
            mark_ready_for_review=mark_ready_for_review,
            source_label="manual_upload",
        )
    finally:
        if file is not None:
            await file.close()


async def preview_report_run_artifact_handler(
    run_id: str,
    filename: str,
    request: Request,
) -> Any:
    controlled = await asyncio.to_thread(_facade()._controlled_pdf, request, run_id, filename, True)
    if controlled is not None:
        return controlled
    path, media_type = request.app.state.research.report_workflows.harness.artifact_file(
        run_id, filename
    )
    return FileResponse(
        path,
        media_type=media_type,
        filename=path.name,
        content_disposition_type="inline",
        headers={
            "Content-Security-Policy": (
                "sandbox; default-src 'none'; style-src 'unsafe-inline'; img-src data:; frame-ancestors 'self'"
            ),
            "X-Content-Type-Options": "nosniff",
        },
    )


async def download_report_run_artifact_handler(
    run_id: str,
    filename: str,
    request: Request,
    preview: bool = False,
) -> Any:
    controlled = await asyncio.to_thread(
        _facade()._controlled_pdf, request, run_id, filename, preview
    )
    if controlled is not None:
        return controlled
    path, media_type = request.app.state.research.report_workflows.harness.artifact_file(
        run_id, filename
    )
    disposition = "inline" if preview else "attachment"
    return FileResponse(
        path,
        media_type=media_type,
        filename=path.name,
        content_disposition_type=disposition,
    )


def extract_smart_templates_handler(request: Request, form: SmartTemplatesExtractForm) -> Any:
    facade = _facade()
    parsed_runs = [item.strip() for item in form.run_ids.split(",") if item.strip()]
    for run_id in parsed_runs[:6]:
        facade._authorize_source_run(request, run_id)
    return smart_templates.extract_from_request(
        request,
        files=form.files,
        workbooks=form.workbooks,
        workflow_id=form.workflow_id,
        run_ids=parsed_runs,
    )


def run_smart_update_handler(
    template_id: str,
    request: Request,
    form: SmartUpdateForm,
) -> Any:
    parsed_rules = [item.strip() for item in form.style_rule_ids.split(",") if item.strip()]
    _facade()._authorize_source_run(request, form.source_run_id.strip())
    return smart_update.run_smart_update(
        template_id,
        request,
        period=form.period,
        title=form.title,
        workflow_id=form.workflow_id,
        source_run_id=form.source_run_id,
        update_mode=form.update_mode,
        style_rule_ids=parsed_rules or None,
        source_doc=form.source_doc,
        workbooks=form.workbooks,
    )


def presend_verify_handler(
    run_id: str,
    body: DeliveryPresendVerifyRequest,
    request: Request,
) -> dict[str, Any]:
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        run = deepcopy(manager.catalog.data["runs"].get(run_id))
    if not isinstance(run, dict):
        raise WorkflowError("报告运行记录不存在", "report_run_not_found", 404)
    manifest = body.scope.get("manifest") if isinstance(body.scope, dict) else None
    if not isinstance(manifest, dict) or manifest.get("run_id") != run_id:
        raise WorkflowError("核验清单与当前报告期次不匹配", "delivery_presend_mismatch", 409)

    def resolve_live() -> delivery_presend.LiveDelivery:
        current_run = deepcopy(manager.catalog.data["runs"].get(run_id))
        if not isinstance(current_run, dict):
            raise WorkflowError("报告运行记录已不可用", "report_run_not_found", 404)
        return delivery_presend.LiveDelivery(
            scope=deepcopy(body.scope),
            execution=deepcopy(body.execution),
            report=current_run,
            authorized=body.authorized,
            group_ready=body.group_ready,
            plan_target=deepcopy(body.plan_target),
        )

    def read_pdf() -> bytes:
        return _facade()._read_staged_pdf(manager, run_id, body.filename)

    state, verified_bytes = delivery_presend.prepare_pdf(
        manager,
        body.approval,
        body.event,
        body.filename,
        attempt_id=body.attempt_id,
        resolve=resolve_live,
        read=read_pdf,
    )
    return {
        "run_id": run_id,
        "filename": body.filename,
        "state": state,
        "ready": state == "ready",
        "bytes_verified": verified_bytes is not None,
        "sha256": (
            hashlib.sha256(verified_bytes).hexdigest() if verified_bytes is not None else None
        ),
        "dispatched": False,
    }


def delivery_tracking_handler(
    run_id: str,
    body: DeliveryTrackingRequest,
    request: Request,
) -> dict[str, Any]:
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        if run_id not in manager.catalog.data["runs"]:
            raise WorkflowError("报告运行记录不存在", "report_run_not_found", 404)
    manifest = body.scope.get("manifest") if isinstance(body.scope, dict) else None
    if not isinstance(manifest, dict) or manifest.get("run_id") != run_id:
        raise WorkflowError("交付范围与当前报告期次不匹配", "delivery_scope_invalid", 409)
    now = body.now if body.now is not None else time.time()
    if body.mode == "approve":
        return {
            "run_id": run_id,
            "mode": "approve",
            "approval": delivery_tracking.approve(body.scope, now),
            "dispatched": False,
        }
    if body.mode == "assess":
        return {
            "run_id": run_id,
            "mode": "assess",
            **delivery_tracking.assess(body.approval or {}, body.scope, now),
            "dispatched": False,
        }
    result = delivery_tracking.track(
        body.approval or {},
        body.scope,
        body.execution or {},
        body.execution_id or "",
        now,
    )
    return {"run_id": run_id, "mode": "track", **result, "dispatched": False}


def correction_plan_handler(
    run_id: str,
    body: DeliveryCorrectionPlanRequest,
    request: Request,
) -> dict[str, Any]:
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        if run_id not in manager.catalog.data["runs"]:
            raise WorkflowError("报告运行记录不存在", "report_run_not_found", 404)
    if body.before.get("run_id") != run_id and body.after.get("run_id") != run_id:
        raise WorkflowError("更正版本与当前报告期次不匹配", "correction_mismatch", 409)
    plan = delivery_corrections.correction_plan(
        body.before,
        body.after,
        body.history,
        body.decisions,
        executions=body.executions,
        execution_ids=body.execution_ids,
        now=body.now,
    )
    return {**plan, "dispatched": False}


def notifications_summary_handler(
    run_id: str,
    body: DeliveryNotificationSummaryRequest,
    request: Request,
) -> dict[str, Any]:
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        if run_id not in manager.catalog.data["runs"]:
            raise WorkflowError("报告运行记录不存在", "report_run_not_found", 404)
    groups = delivery_notifications.notification_groups(body.batch)
    return {"run_id": run_id, "groups": groups, "count": len(groups), "dispatched": False}


async def upload_template_package_handler(
    request: Request,
    form: TemplatePackageUploadForm,
) -> Any:
    try:
        return template_packages.create_template_package_route(
            request,
            name=form.name,
            workflow_id=form.workflow_id,
            description=form.description,
            upload=form.file,
        )
    finally:
        if form.file is not None:
            await form.file.close()


def preview_status_handler(run_id: str, filename: str, request: Request) -> Any:
    _facade()._guard_editor_preview(request, run_id)
    return document_preview.preview_status(run_id, filename, request)


def preview_render_handler(
    run_id: str, filename: str, request: Request, *, force: bool = False
) -> Any:
    _facade()._guard_editor_preview(request, run_id)
    return document_preview.render_preview(run_id, filename, request, force=force)


def preview_pdf_handler(
    run_id: str, filename: str, request: Request, *, download: bool = False
) -> Any:
    _facade()._guard_editor_preview(request, run_id)
    return document_preview.preview_pdf_response(run_id, filename, request, download=download)


def preview_page_handler(run_id: str, filename: str, page_no: int, request: Request) -> Any:
    _facade()._guard_editor_preview(request, run_id)
    return document_preview.preview_page_response(run_id, filename, page_no, request)
