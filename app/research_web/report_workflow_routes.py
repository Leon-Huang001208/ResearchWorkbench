"""Versioned Report Workflow management and native Claw run APIs."""

from __future__ import annotations

import asyncio
import hashlib
import re
import time
from contextlib import suppress
from copy import deepcopy
from io import BytesIO
from pathlib import PurePosixPath
from typing import Annotated, Any, Literal

from fastapi import APIRouter, Depends, Form, Header, Path, Query, Request, UploadFile
from fastapi.responses import FileResponse, Response
from pydantic import BaseModel, ConfigDict, Field

from .report_workflows import (
    agent_executors,
    collaboration_acl,
    correction_impact,
    delivery_access,
    delivery_corrections,
    delivery_notifications,
    delivery_plans,
    delivery_presend,
    delivery_tracking,
    delivery_window,
    document_preview,
    draft_handoff,
    editor,
    knowledge_views,
    modern_export,
    office_companion,
    ooxml_engine,
    orchestration,
    periodic_refresh,
    placeholder_rules,
    production_control,
    quality_gates,
    quality_rules_check,
    smart_templates,
    smart_update,
    template_packages,
)
from .report_workflows.models import (
    ReportWorkflowManifest,
    WorkflowError,
    WorkflowSchedule,
)


def _authorize_handoff_content(request: Request) -> None:
    _authorize_source_run(request, request.path_params.get("run_id"))


def _authorize_source_run(request: Request, run_id: str | None) -> None:
    if not run_id:
        return
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        runs = manager.catalog.data["runs"]
        if run_id not in runs:
            return
        chain: set[str] = set()
        current = run_id
        while current is not None:
            if not isinstance(current, str) or current in chain or current not in runs:
                raise WorkflowError("报告来源链无法核实", "report_access_denied", 403)
            chain.add(current)
            row = runs[current]
            if row.get("trigger") == "handoff" or "source_handoff" in row:
                for ancestor in chain:
                    if (
                        ancestor != run_id
                        or request.scope["endpoint"] is not report_handoff_get_run
                    ):
                        draft_handoff.get_run_handoff_route(ancestor, request)
                return
            current = (row.get("editor") or {}).get("source")


router = APIRouter(prefix="/api/research", dependencies=[Depends(_authorize_handoff_content)])


class DraftUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    manifest: dict[str, Any] | None = None
    workflow: dict[str, Any] | None = None
    validation: dict[str, Any] | None = None


class WorkflowCopy(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    version: int | None = Field(default=None, ge=1)


class RenameWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)


class ReorderWorkflowsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_ids: list[str] = Field(min_length=1, max_length=500)


class QuickCreateWorkflowRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workflow_id: str = Field(pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80)
    name: str = Field(min_length=1, max_length=160)
    description: str = Field(default="", max_length=4000)
    institute_group: str = Field(default="", max_length=80)
    skill_ids: list[str] = Field(default_factory=list, max_length=16)
    datahub_tools: list[str] = Field(default_factory=list, max_length=64)
    instructions: str = Field(default="", max_length=16000)
    blocks: list[dict[str, Any]] = Field(default_factory=list, max_length=128)
    steps: list[dict[str, Any]] = Field(default_factory=list, max_length=32)
    delivery_formats: list[str] = Field(default_factory=lambda: ["html", "md"], max_length=7)
    schedule: dict[str, Any] | None = None
    publish: bool = True


class DispatchRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period_label: str = Field(default="", max_length=80)
    agent_name: str = Field(default="", max_length=80)
    revision_notes: str = Field(default="", max_length=4000)
    webhook_url: str | None = Field(default=None, max_length=500)


class ClaimRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    run_id: str | None = Field(default=None, max_length=120)
    agent_name: str = Field(default="codex", max_length=80)
    period_label: str = Field(default="", max_length=80)


class ExternalStatusUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["dispatched", "running", "awaiting_review", "failed"] | None = None
    summary: str | None = Field(default=None, max_length=4000)
    data_status: Literal["pending", "passed", "blocked_data"] | None = None
    quality_status: Literal["pending", "passed", "incomplete"] | None = None
    missing: list[str] | None = Field(default=None, max_length=50)
    evidence: list[dict[str, Any]] | None = Field(default=None, max_length=40)
    step_updates: list[dict[str, Any]] | None = Field(default=None, max_length=32)
    failure_code: str | None = Field(default=None, max_length=120)
    agent_name: str | None = Field(default=None, max_length=80)


class ArtifactIngestRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(min_length=1, max_length=160)
    content: str
    encoding: Literal["utf-8", "base64"] = "utf-8"
    format_hint: str | None = Field(default=None, max_length=32)
    append: bool = False
    mark_ready_for_review: bool = False
    source_label: str = Field(default="external_harness", max_length=60)
    submission_id: str | None = Field(default=None, min_length=1, max_length=96)


class ReviewRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decision: Literal["approve", "reject"]
    notes: str = Field(default="", max_length=4000)
    redispatch: bool = False
    expected_updated_at: float | None = None


@router.get("/report-workflows")
async def report_workflows(request: Request):
    return {"items": request.app.state.research.report_workflows.list()}


@router.get("/report-workflows/due")
async def due_report_workflows(
    request: Request,
    due_only: bool = True,
    include_drafts: bool = False,
):
    return request.app.state.research.report_workflows.harness.list_workflows(
        due_only=due_only,
        include_drafts=include_drafts,
    )


@router.post("/report-workflows/quick-create", status_code=201)
async def quick_create_report_workflow(body: QuickCreateWorkflowRequest, request: Request):
    manager = request.app.state.research.report_workflows
    return manager.harness.quick_create_workflow(
        **body.model_dump(),
        manager=manager,
    )


@router.post("/report-workflows", status_code=201)
async def create_report_workflow(body: ReportWorkflowManifest, request: Request):
    return request.app.state.research.report_workflows.create_draft(body.model_dump())


@router.get("/report-workflows/providers")
async def excel_providers(request: Request):
    return {"items": request.app.state.research.report_workflows.provider_status()}


@router.post("/report-workflows/providers/{provider_id}/probe")
async def probe_excel_provider(
    provider_id: str,
    request: Request,
    idempotency_key: str = Header(alias="Idempotency-Key", min_length=1, max_length=160),
):
    return await asyncio.to_thread(
        request.app.state.research.report_workflows.probe,
        provider_id,
        idempotency_key,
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
async def report_workflow_brief(
    workflow_id: str,
    request: Request,
    run_id: str | None = None,
    period_label: str | None = None,
    include_templates: bool = True,
):
    _authorize_source_run(request, run_id)
    return request.app.state.research.report_workflows.harness.build_brief(
        workflow_id,
        run_id=run_id,
        period_label=period_label,
        include_templates=include_templates,
    )


@router.post("/report-workflows/{workflow_id}/dispatch", status_code=201)
async def dispatch_report_workflow(
    workflow_id: str,
    body: DispatchRunRequest,
    request: Request,
):
    return await request.app.state.research.report_workflows.harness.dispatch_with_webhook(
        workflow_id,
        trigger="manual",
        period_label=body.period_label,
        agent_name=body.agent_name,
        revision_notes=body.revision_notes,
        webhook_url=body.webhook_url,
    )


def _report_grant(request: Request) -> str | None:
    grant = request.headers.get("X-RWB-Report-Grant")
    if grant is not None:
        editor._require_harness_grant(request, grant)
        if not grant.strip():
            raise WorkflowError("连接标识为空", "report_grant_denied", 403)
    return grant


@router.post("/report-workflows/{workflow_id}/claim")
async def claim_report_workflow_run(
    workflow_id: str,
    body: ClaimRunRequest,
    request: Request,
):
    _authorize_source_run(request, body.run_id)
    return request.app.state.research.report_workflows.harness.claim_run(
        workflow_id,
        grant_id=_report_grant(request),
        run_id=body.run_id,
        agent_name=body.agent_name,
        period_label=body.period_label,
    )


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
    workflow_id: str,
    request: Request,
    file: UploadFile,
    path: Annotated[str, Form(min_length=1, max_length=240)],
):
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
    items = request.app.state.research.report_workflows.catalog.list_resources(workflow_id, version)
    return {"items": [item.model_dump(mode="json") for item in items]}


@router.get("/report-workflows/{workflow_id}/versions/{version}/resources/{resource_path:path}")
async def download_report_resource(
    workflow_id: str, version: int, resource_path: str, request: Request
):
    path = request.app.state.research.report_workflows.resource(workflow_id, version, resource_path)
    return FileResponse(path, filename=path.name)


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
    return delivery_plans.list_available_channels_route(request)


@router.get("/report-runs/{run_id}")
async def report_run(run_id: str, request: Request):
    runtime = request.app.state.research.report_workflows.runtime
    try:
        return runtime.public_run(runtime._run(run_id))
    except WorkflowError as exc:
        if exc.code != "run_not_found":
            raise
        legacy = request.app.state.research.report_studio
        return legacy.public_run(legacy._run(run_id))


@router.post("/report-runs/{run_id}/cancel")
async def cancel_report_run(run_id: str, request: Request):
    runtime = request.app.state.research.report_workflows.runtime
    try:
        return await runtime.cancel(run_id)
    except WorkflowError as exc:
        if exc.code != "run_not_found":
            raise
        return await request.app.state.research.report_studio.cancel(run_id)


@router.post("/report-runs/{run_id}/retry", status_code=202)
async def retry_report_run(run_id: str, request: Request):
    return await request.app.state.research.report_workflows.runtime.retry(run_id)


@router.get("/report-runs/{run_id}/refresh-manifests")
async def report_refresh_manifests(run_id: str, request: Request):
    catalog = request.app.state.research.report_workflows.catalog
    manifest = catalog.read_refresh_manifest(run_id)
    workbooks = manifest.get("workbooks")
    return {"items": workbooks if isinstance(workbooks, list) else [manifest]}


@router.get("/report-runs/{run_id}/delivery")
async def report_delivery(run_id: str, request: Request):
    runtime = request.app.state.research.report_workflows.runtime
    row = runtime._run(run_id)
    return {
        "status": row.get("delivery_status", "pending"),
        "artifacts": row.get("artifacts", []),
        "missing": row.get("missing", []),
    }


@router.get("/report-runs/{run_id}/brief")
async def report_run_brief(run_id: str, request: Request, include_templates: bool = True):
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


@router.patch("/report-runs/{run_id}/status")
async def update_report_run_status(
    run_id: str, body: ExternalStatusUpdateRequest, request: Request
):
    return request.app.state.research.report_workflows.harness.update_run_status(
        run_id,
        grant_id=_report_grant(request),
        **body.model_dump(),
    )


@router.post("/report-runs/{run_id}/artifacts", status_code=201)
async def upload_report_run_artifact(
    run_id: str,
    request: Request,
    file: UploadFile,
    mark_ready_for_review: Annotated[bool, Form()] = False,
):
    try:
        raw = await file.read(32 * 1024 * 1024 + 1)
        return request.app.state.research.report_workflows.harness.ingest_artifact(
            run_id,
            grant_id=_report_grant(request),
            filename=file.filename or "report.md",
            content_bytes=raw,
            mark_ready_for_review=mark_ready_for_review,
            source_label="manual_upload",
        )
    finally:
        if file is not None:
            await file.close()


@router.post("/report-runs/{run_id}/artifacts/ingest", status_code=201)
async def ingest_report_run_artifact(run_id: str, body: ArtifactIngestRequest, request: Request):
    return request.app.state.research.report_workflows.harness.ingest_artifact_encoded(
        run_id,
        grant_id=_report_grant(request),
        **body.model_dump(),
    )


def _delivery_denied():
    return WorkflowError("请通过有效的受控交付链接访问", "delivery_link_unavailable", 403)


def _records(data):
    for key, record in data.get("delivery_protections", {}).items():
        if not isinstance(record, dict) or delivery_window.protection_id(record) != key:
            raise _delivery_denied()
        yield record
    # Old live entries still block raw reads, but require reissue for controlled access.
    yield from data.get("delivery_links", {}).values()


def _protected_run(data, run_id):
    linked = {link["run_id"] for link in _records(data)}
    # The first correction may precede issuance. A window is never a raw-read grant.
    windows = data.get("delivery_windows", {})
    if not isinstance(windows, dict):
        raise _delivery_denied()
    linked.update(key.partition(":")[0] for key in windows)
    seen = set()
    pending = [(run_id, False)]
    active = set()
    while pending:
        current, exiting = pending.pop()
        if exiting:
            active.remove(current)
            continue
        if current in linked or current in active or (active and current not in data["runs"]):
            return True
        if current in seen:
            continue
        active.add(current)
        pending.append((current, True))
        seen.add(current)
        row = data["runs"].get(current, {})
        pending.extend(
            (x, False)
            for x in ((row.get("editor") or {}).get("source"), row.get("revision_of"))
            if x
        )
    return False


def _guard_editor_preview(request, run_id):
    catalog = request.app.state.research.report_workflows.catalog
    with catalog._exclusive():
        if _protected_run(catalog.data, run_id):
            actor = draft_handoff.resolve_request_principal(request)
            if actor.auth_source == "local_resident":
                raise _delivery_denied()
            draft_handoff.enforce_report_project_write_boundary(actor)
            valid = getattr(request.app.state, "delivery_session_valid", None)
            if not callable(valid) or valid(request, actor.principal_id) is not True:
                raise _delivery_denied()


class IndependentFile(BaseModel):
    """Host attests an unrelated origin and current access for this exact account request."""

    model_config = ConfigDict(strict=True, extra="forbid", frozen=True, allow_inf_nan=False)
    principal: str
    session_id: str
    file_id: str
    path: str
    sha256: str
    source_run: str = Field(pattern="^[a-f0-9]{32}$")
    version: str = Field(min_length=1)
    action: Literal["download", "preview"]
    expires: float


def upload_principal(request):
    try:
        actor = draft_handoff.resolve_request_principal(request)
    except WorkflowError as exc:
        if exc.code != "handoff_identity_required":
            raise
        return None
    if actor.auth_source == "local_resident":
        return None
    if actor.auth_source == "tenant_gateway" and not actor.is_primary:
        return None
    return actor.principal_id


def _reject_related(service, data, sid, fid, relative, digest, version=None):
    files = service.store.session(sid)["files"]
    if [k for k, v in files.items() if v == relative] != [fid] or files.get(fid) != relative:
        raise _delivery_denied()
    for rid, row in data["runs"].items():
        if (
            row.get("session_id") == sid
            and _protected_run(data, rid)
            and any(item.get("sha256") == digest for item in row.get("artifacts", []))
        ):
            raise _delivery_denied()
    for record in _records(data):
        if digest == record["revision"] or any(
            item["sha256"] == digest for item in record.get("archives", [])
        ):
            raise _delivery_denied()
        if record.get("session_id") != sid:
            continue
        if relative == "outputs/" + record["filename"] or (
            version is not None and version == record.get("version")
        ):
            raise _delivery_denied()
        for item in record.get("archives", []):
            if item["path"] == relative or item["id"] == fid:
                raise _delivery_denied()


def _verify_upload(request, service, data, sid, fid, relative, digest):
    valid = getattr(request.app.state, "delivery_session_valid", None)
    principal = upload_principal(request)
    if (
        not principal
        or not callable(valid)
        or valid(request, principal) is not True
        or upload_principal(request) != principal
    ):
        raise _delivery_denied()
    session = service.store.session(sid)
    if (
        len(PurePosixPath(relative).parts) != 2
        or "uploads" not in session.get("source_scope", ["uploads"])
        or hashlib.sha256(relative.encode()).hexdigest()[:24] != fid
        or session.get("upload_receipts", {}).get(fid)
        != {"session_id": sid, "path": relative, "sha256": digest, "principal": principal}
    ):
        raise _delivery_denied()
    _reject_related(service, data, sid, fid, relative, digest)


def _verify_origin(request, service, data, sid, fid, relative, action, digest):
    resolver = getattr(request.app.state, "delivery_independent_file", None)
    valid = getattr(request.app.state, "delivery_session_valid", None)
    if not callable(resolver) or not callable(valid):
        raise _delivery_denied()
    actor = draft_handoff.resolve_request_principal(request)
    if actor.auth_source == "local_resident":
        raise _delivery_denied()
    if actor.auth_source == "tenant_gateway" and not actor.is_primary:
        raise _delivery_denied()
    if valid(request, actor.principal_id) is not True:
        raise _delivery_denied()
    proof = resolver(request, actor, sid, fid, action)
    if not isinstance(proof, IndependentFile) or proof != resolver(
        request, actor, sid, fid, action
    ):
        raise _delivery_denied()
    if (
        valid(request, actor.principal_id) is not True
        or draft_handoff.resolve_request_principal(request) != actor
    ):
        raise _delivery_denied()
    if (
        proof.principal,
        proof.session_id,
        proof.file_id,
        proof.path,
        proof.sha256,
        proof.action,
    ) != (actor.principal_id, sid, fid, relative, digest, action) or time.time() >= proof.expires:
        raise _delivery_denied()
    source = data["runs"].get(proof.source_run, {})
    if (
        source.get("id") != proof.source_run
        or source.get("session_id") != sid
        or source.get("status") != "completed"
        or source.get("finalization_status") != "finalized"
        or _protected_run(data, proof.source_run)
    ):
        raise _delivery_denied()
    archive = (source.get("finalization_binding") or {}).get("archive") or {}
    if archive.get("version_id") != proof.version or archive.get("quality_status") != "passed":
        raise _delivery_denied()
    _reject_related(service, data, sid, fid, relative, digest, proof.version)
    if relative.startswith("outputs/report-versions/"):
        if [
            (f.get("id"), f.get("sha256"))
            for f in archive.get("files", [])
            if f.get("path") == relative
        ] != [(fid, digest)]:
            raise _delivery_denied()
        from .research_quality_service import receipt_archives

        matches = []
        for key, receipt in service.store.data["receipts"].items():
            if key.startswith(sid + ":"):
                for anchor, quality in receipt_archives(receipt):
                    for item in anchor["files"]:
                        if relative == "outputs/" + anchor["directory"] + "/" + item["stored_name"]:
                            matches.append(
                                (anchor["version_id"], item["sha256"], quality.get("status"))
                            )
        if (
            not re.fullmatch(r"[a-f0-9]{24}-[a-f0-9]{24}-[a-f0-9]{12}", proof.version)
            or PurePosixPath(relative).parent.as_posix()
            != "outputs/report-versions/" + proof.version
            or matches != [(proof.version, digest, "passed")]
        ):
            raise _delivery_denied()
    elif [
        f.get("sha256")
        for f in (source.get("finalization_binding") or {}).get("artifacts", [])
        if f.get("name") == PurePosixPath(relative).name
    ] != [digest]:
        raise _delivery_denied()


def open_session_file(request, service, sid, fid, relative, action):
    manager = getattr(service, "report_workflows", None)
    if manager is None:
        raise _delivery_denied()
    with manager.catalog._exclusive():
        data = manager.catalog.data
        if service.store.session(sid)["files"].get(fid, "") != relative:
            raise _delivery_denied()
        protected = any(r.get("session_id") == sid for r in _records(data)) or any(
            row.get("session_id") == sid and _protected_run(data, rid)
            for rid, row in data["runs"].items()
        )
        if not protected:
            return service.store.open_file(sid, fid)
        is_input = relative.startswith("inputs/")
        if not is_input and not callable(
            getattr(request.app.state, "delivery_independent_file", None)
        ):
            raise _delivery_denied()
        stream, name = service.store.open_file(sid, fid)
        with stream:
            raw = stream.read(delivery_access.MAX_ARTIFACT_BYTES + 1)
        if (
            len(raw) > delivery_access.MAX_ARTIFACT_BYTES
            or PurePosixPath(relative).as_posix() != relative
        ):
            raise _delivery_denied()
        digest = hashlib.sha256(raw).hexdigest()
        if is_input:
            _verify_upload(request, service, data, sid, fid, relative, digest)
        else:
            _verify_origin(request, service, data, sid, fid, relative, action, digest)
        return BytesIO(raw), name


def _controlled_pdf(request, run_id, filename, preview):
    keys = request.headers.getlist("X-RWB-Delivery-Link")
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        data = manager.catalog.data
        links = data.get("delivery_links", {})
        if not keys:
            # Revisions do not inherit the original grant or its download URL.
            if _protected_run(data, run_id):
                raise _delivery_denied()
            return None
        link = links.get(keys[0]) if len(keys) == 1 else None
        if (
            not isinstance(link, dict)
            or link.get("run_id") != run_id
            or link.get("filename") != filename
        ):
            raise _delivery_denied()
        link = deepcopy(link)
        resolve = getattr(request.app.state, "delivery_retention_resolver", None)
        if not callable(resolve):
            raise _delivery_denied()
        actor = draft_handoff.resolve_request_principal(request)
        if actor.auth_source == "local_resident":
            raise _delivery_denied()
        if actor.auth_source == "tenant_gateway" and not actor.is_primary:
            raise _delivery_denied()
        session_valid = getattr(request.app.state, "delivery_session_valid", None)
        if not callable(session_valid) or session_valid(request, actor.principal_id) is not True:
            raise _delivery_denied()

        def current_policy(bound_run, principal, name):
            if (
                bound_run != run_id
                or name != filename
                or principal != actor.principal_id
                or manager.catalog.data.get("delivery_links", {}).get(keys[0]) != link
            ):
                raise _delivery_denied()
            sid = link.get("session_id")
            if sid:
                from .scenario_handoffs import trusted_context

                trusted_context(request.app.state.research, sid, check_capabilities=False)
            _authorize_source_run(request, bound_run)
            policy = resolve(bound_run, principal, name)
            if (
                draft_handoff.resolve_request_principal(request) != actor
                or session_valid(request, principal) is not True
                or (sequence and shown(request, principal, keys[0]) != sequence)
            ):
                raise _delivery_denied()
            return policy

        if manager.catalog.data.get("delivery_links", {}).get(keys[0]) != link:
            raise _delivery_denied()
        # Only the authenticated Host can attest a notice shown for this exact session.
        shown = getattr(request.app.state, "delivery_notice_sequence", None)
        sequence = shown(request, actor.principal_id, keys[0]) if callable(shown) else 0

    # Allow a revoke or pause to commit between the two locked checks.
    body = delivery_access.DeliveryLinks(manager, current_policy).download(
        keys[0], actor.principal_id, shown_sequence=sequence
    )
    return Response(
        body,
        media_type="application/pdf",
        headers={
            "Content-Disposition": "inline" if preview else "attachment",
            "Cache-Control": "private, no-store",
            "Content-Security-Policy": "sandbox; default-src 'none'; frame-ancestors 'self'",
            "X-Content-Type-Options": "nosniff",
        },
    )


@router.get("/report-runs/{run_id}/artifacts/{filename}/preview")
async def preview_report_run_artifact(
    run_id: str,
    filename: str,
    request: Request,
):
    controlled = await asyncio.to_thread(_controlled_pdf, request, run_id, filename, True)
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


@router.get("/report-runs/{run_id}/artifacts/{filename}")
async def download_report_run_artifact(
    run_id: str,
    filename: str,
    request: Request,
    preview: bool = False,
):
    controlled = await asyncio.to_thread(_controlled_pdf, request, run_id, filename, preview)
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


@router.post("/report-runs/{run_id}/review")
async def review_report_run(run_id: str, body: ReviewRunRequest, request: Request):
    return request.app.state.research.report_workflows.harness.review_run(
        run_id,
        decision=body.decision,
        notes=body.notes,
        redispatch=body.redispatch,
        expected_updated_at=body.expected_updated_at,
    )


EditorFilename = Annotated[str, Path(description="本期 Office 稿件或底稿的文件名")]
EditorRevision = Annotated[str, Path(description="已保存文件的 SHA-256 摘要")]


@router.get("/report-runs/editor/periods")
def report_editor_periods(request: Request):
    return editor.periods(request)


@router.get("/report-runs/editor/sources")
def report_editor_sources(
    request: Request,
    kind: str | None = Query(
        default=None,
        max_length=120,
        description="可选来源类别筛选（单个或逗号分隔，如 fingpt,logic,market,intel,strategy）",
    ),
    q: str = Query(
        default="",
        max_length=200,
        description="可选关键词检索（匹配标题、摘要、来源模块与元数据）",
    ),
):
    return editor.sources(request, kind=kind, q=q)


@router.post("/report-runs/editor/create", status_code=201)
def report_editor_create(body: editor.CreateDraft, request: Request):
    _authorize_source_run(request, body.source)
    return editor.create_draft(body, request)


@router.post("/report-runs/editor/upload", status_code=201)
def report_editor_upload(
    request: Request,
    file: UploadFile,
    period: str = Form(),
    workflow_id: str = Form(""),
    title: str = Form(""),
    prompt: str = Form(""),
    workbook: UploadFile | None = None,
):
    return editor.upload_draft(
        request,
        file=file,
        period=period,
        workflow_id=workflow_id,
        title=title,
        prompt=prompt,
        workbook=workbook,
    )


@router.post("/report-workflows/{workflow_id}/editor", status_code=201)
def report_editor_begin(workflow_id: str, body: editor.StartDraft, request: Request):
    _authorize_source_run(request, body.source)
    return editor.begin(workflow_id, body, request)


@router.post("/report-runs/{run_id}/editor/open")
def report_editor_open_run(
    run_id: Annotated[str, Path(description="已有报告期次运行 ID")],
    request: Request,
):
    return editor.open_run(run_id, request)


@router.get("/report-runs/{run_id}/editor/{name}")
def report_editor_document(run_id: str, name: EditorFilename, request: Request):
    return editor.document(run_id, name, request)


@router.get("/report-runs/{run_id}/editor/{name}/versions/{revision}")
def report_editor_version(
    run_id: str, name: EditorFilename, revision: EditorRevision, request: Request
):
    return editor.version(run_id, name, revision, request)


@router.patch("/report-runs/{run_id}/editor/{name}")
def report_editor_save_edits(
    run_id: str, name: EditorFilename, body: editor.Changes, request: Request
):
    return editor.save_edits(run_id, name, body, request)


@router.post("/report-runs/{run_id}/editor/{name}/office")
def report_editor_upload_office(
    run_id: str,
    name: EditorFilename,
    request: Request,
    file: UploadFile,
    revision: str = Form(),
    base: str = Form(),
    resolutions: str = Form("{}"),
):
    return editor.upload_office(run_id, name, request, file, revision, base, resolutions)


@router.post("/report-runs/{run_id}/editor/submit")
def report_editor_submit(run_id: str, body: dict[str, str], request: Request):
    return editor.submit(run_id, body, request)


@router.post("/report-runs/handoffs/preview")
def report_handoff_preview(body: draft_handoff.DraftHandoffPayload, request: Request):
    return draft_handoff.preview_handoff_route(body, request)


@router.post("/report-runs/handoffs/drafts", status_code=201)
def report_handoff_intake_draft(
    body: draft_handoff.DraftHandoffPayload,
    request: Request,
    idempotency_key: str | None = Header(default=None, alias="Idempotency-Key", max_length=128),
):
    return draft_handoff.intake_handoff_route(body, request, idempotency_key=idempotency_key)


@router.get("/report-runs/handoffs/drafts")
def report_handoff_lookup_drafts(
    request: Request,
    request_id: str | None = Query(default=None, max_length=128, description="原保存请求幂等键"),
    source_kind: str | None = Query(default=None, max_length=60, description="来源模块类型"),
    source_run_id: str | None = Query(
        default=None, max_length=160, description="来源运行或快照 ID"
    ),
    limit: int = Query(default=20, ge=1, le=100, description="最多返回的草稿条数"),
):
    return draft_handoff.lookup_handoff_route(
        request,
        request_id=request_id,
        source_kind=source_kind,
        source_run_id=source_run_id,
        limit=limit,
    )


@router.get("/report-runs/{run_id}/handoff")
def report_handoff_get_run(
    run_id: Annotated[str, Path(description="报告草稿运行 ID")],
    request: Request,
):
    return draft_handoff.get_run_handoff_route(run_id, request)


@router.post("/report-runs/{run_id}/editor/{name}/agent", status_code=201)
def report_editor_assign_agent(
    run_id: str, name: EditorFilename, body: editor.AgentAssignment, request: Request
):
    return editor.assign_agent(run_id, name, body, request)


@router.delete("/report-runs/{run_id}/agent-tasks/{task_id}")
def report_editor_cancel_agent(
    run_id: str, task_id: Annotated[str, Path(description="本期局部改稿任务 ID")], request: Request
):
    return editor.cancel_agent(run_id, task_id, request)


@router.get("/report-runs/editor/agent-tasks")
def report_editor_next_task(
    grant_id: Annotated[str, Query(description="作者指定的改稿连接 ID")], request: Request
):
    return editor.next_agent_task(grant_id, request)


@router.post("/report-runs/{run_id}/agent-result")
def report_editor_apply_agent(run_id: str, body: editor.AgentResult, request: Request):
    return editor.apply_agent(run_id, body, request)


SmartTemplateId = Annotated[str, Path(description="智能模板 ID")]
StyleRuleId = Annotated[str, Path(description="写作风格与长期规则 ID")]


@router.get("/report-templates")
def report_smart_templates_list(
    request: Request,
    scope: str | None = Query(default=None, description="模板粒度筛选：full / section / block"),
    dimension: str | None = Query(default=None, description="复用维度筛选"),
    q: str = Query(default="", description="关键词搜索"),
):
    return smart_templates.list_templates(request, scope=scope, dimension=dimension, q=q)


@router.post("/report-templates/extract")
def report_smart_templates_extract(
    request: Request,
    files: list[UploadFile] | None = None,
    workbooks: list[UploadFile] | None = None,
    workflow_id: str = Form(""),
    run_ids: str = Form(""),
):
    parsed_runs = [item.strip() for item in run_ids.split(",") if item.strip()]
    for run_id in parsed_runs[:6]:
        _authorize_source_run(request, run_id)
    return smart_templates.extract_from_request(
        request,
        files=files,
        workbooks=workbooks,
        workflow_id=workflow_id,
        run_ids=parsed_runs,
    )


@router.post("/report-templates", status_code=201)
def report_smart_templates_save(body: smart_templates.SaveSmartTemplateRequest, request: Request):
    return smart_templates.save_template(body, request)


@router.patch("/report-templates/{template_id}")
def report_smart_templates_update(
    template_id: SmartTemplateId,
    body: smart_templates.UpdateSmartTemplateRequest,
    request: Request,
):
    return smart_templates.update_template(template_id, body, request)


@router.delete("/report-templates/{template_id}")
def report_smart_templates_delete(template_id: SmartTemplateId, request: Request):
    return smart_templates.delete_template(template_id, request)


@router.post("/report-templates/{template_id}/apply", status_code=201)
def report_smart_templates_apply(
    template_id: SmartTemplateId,
    body: smart_templates.ApplySmartTemplateRequest,
    request: Request,
):
    return smart_templates.apply_template(template_id, body, request)


@router.patch("/report-templates/{template_id}/bindings")
def report_smart_templates_confirm_bindings(
    template_id: SmartTemplateId,
    body: smart_update.ConfirmBindingsRequest,
    request: Request,
):
    return smart_update.confirm_bindings(template_id, body, request)


@router.post("/report-templates/{template_id}/smart-update", status_code=201)
def report_smart_templates_smart_update(
    template_id: SmartTemplateId,
    request: Request,
    period: str = Form(...),
    title: str = Form(""),
    workflow_id: str = Form(""),
    source_run_id: str = Form(""),
    update_mode: str = Form("classified_default"),
    style_rule_ids: str = Form(""),
    source_doc: UploadFile | None = None,
    workbooks: list[UploadFile] | None = None,
):
    parsed_rules = [item.strip() for item in style_rule_ids.split(",") if item.strip()]
    _authorize_source_run(request, source_run_id.strip())
    return smart_update.run_smart_update(
        template_id,
        request,
        period=period,
        title=title,
        workflow_id=workflow_id,
        source_run_id=source_run_id,
        update_mode=update_mode,
        style_rule_ids=parsed_rules or None,
        source_doc=source_doc,
        workbooks=workbooks,
    )


@router.post("/report-runs/{run_id}/smart-update/apply-item")
def report_run_smart_update_apply_item(
    run_id: str,
    body: smart_update.ApplyUpdateItemRequest,
    request: Request,
):
    return smart_update.apply_update_item(run_id, body, request)


@router.get("/report-style-rules")
def report_style_rules_list(
    request: Request,
    status: str | None = Query(
        default=None,
        max_length=24,
        description="规则状态筛选：proposed / confirmed / archived",
    ),
    category: str | None = Query(
        default=None,
        max_length=24,
        description="规则类别筛选：writing / structure / data / visual / analysis",
    ),
    workflow_id: str | None = Query(
        default=None,
        max_length=80,
        description="按关联报告项目 ID 筛选",
    ),
    template_id: str | None = Query(
        default=None,
        max_length=32,
        description="按关联智能模板 ID 筛选",
    ),
):
    return smart_update.list_style_rules(
        request,
        status=status,
        category=category,
        workflow_id=workflow_id,
        template_id=template_id,
    )


@router.post("/report-style-rules", status_code=201)
def report_style_rules_create(
    body: smart_update.StyleRuleCreateRequest,
    request: Request,
):
    return smart_update.create_style_rule(body, request)


@router.patch("/report-style-rules/{rule_id}")
def report_style_rules_update(
    rule_id: StyleRuleId,
    body: smart_update.StyleRuleUpdateRequest,
    request: Request,
):
    return smart_update.update_style_rule(rule_id, body, request)


@router.delete("/report-style-rules/{rule_id}")
def report_style_rules_delete(
    rule_id: StyleRuleId,
    request: Request,
):
    return smart_update.delete_style_rule(rule_id, request)


WorkflowPathId = Annotated[str, Path(description="固定报告项目 ID")]
RunPathId = Annotated[str, Path(description="报告期次运行 ID")]
CollabPathId = Annotated[str, Path(description="期次章节协作任务 ID")]


@router.get("/report-workflows/{workflow_id}/orchestration")
def report_workflow_orchestration_get(
    workflow_id: WorkflowPathId,
    request: Request,
):
    return orchestration.get_workflow_orchestration(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/orchestration")
def report_workflow_orchestration_save(
    workflow_id: WorkflowPathId,
    body: orchestration.OrchestrationConfigUpdate,
    request: Request,
):
    return orchestration.save_workflow_orchestration(workflow_id, body, request)


@router.get("/report-runs/{run_id}/collaborations")
def report_run_collaborations_list(
    run_id: RunPathId,
    request: Request,
):
    return orchestration.list_run_collaborations(run_id, request)


@router.post("/report-runs/{run_id}/collaborations", status_code=201)
def report_run_collaborations_add(
    run_id: RunPathId,
    body: orchestration.AddRunCollaborationRequest,
    request: Request,
):
    return orchestration.add_run_collaboration(run_id, body, request)


@router.patch("/report-runs/{run_id}/collaborations/{collab_id}")
def report_run_collaborations_update(
    run_id: RunPathId,
    collab_id: CollabPathId,
    body: orchestration.UpdateRunCollaborationRequest,
    request: Request,
):
    return orchestration.update_run_collaboration(run_id, collab_id, body, request)


@router.post("/report-runs/{run_id}/save-as-workflow", status_code=201)
def report_run_save_as_workflow(
    run_id: RunPathId,
    body: orchestration.SaveRunAsWorkflowRequest,
    request: Request,
):
    return orchestration.save_run_as_workflow(run_id, body, request)


@router.get("/report-workflows/{workflow_id}/production-control")
def report_workflow_production_control_get(
    workflow_id: WorkflowPathId,
    request: Request,
):
    return production_control.get_workflow_production_control(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/production-control")
def report_workflow_production_control_save(
    workflow_id: WorkflowPathId,
    body: production_control.ProductionControlPolicyUpdate,
    request: Request,
):
    return production_control.save_workflow_production_control(workflow_id, body, request)


@router.post("/report-workflows/{workflow_id}/signals")
def report_workflow_signal_emit(
    workflow_id: WorkflowPathId,
    body: production_control.SignalEmitRequest,
    request: Request,
):
    return production_control.emit_workflow_signal(workflow_id, body, request)


@router.post("/report-runs/{run_id}/recovery/diagnose")
def report_run_recovery_diagnose(
    run_id: RunPathId,
    body: production_control.RecoveryDiagnoseRequest,
    request: Request,
):
    return production_control.diagnose_and_recover_run(run_id, body, request)


@router.get("/report-runs/{run_id}/budget")
def report_run_budget_get(
    run_id: RunPathId,
    request: Request,
):
    return production_control.get_run_budget_and_control(run_id, request)


@router.post("/report-runs/{run_id}/usage")
def report_run_usage_record(
    run_id: RunPathId,
    body: production_control.UsageRecordRequest,
    request: Request,
):
    return production_control.record_run_usage(run_id, body, request)


QualityIssuePathId = Annotated[str, Path(description="质检问题 ID")]
AnnotationPathId = Annotated[str, Path(description="原位批注 ID")]


@router.get("/report-workflows/{workflow_id}/quality-policy")
def report_workflow_quality_policy_get(
    workflow_id: WorkflowPathId,
    request: Request,
):
    return quality_gates.get_workflow_quality_policy(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/quality-policy")
def report_workflow_quality_policy_save(
    workflow_id: WorkflowPathId,
    body: quality_gates.QualityPolicyUpdate,
    request: Request,
):
    return quality_gates.save_workflow_quality_policy(workflow_id, body, request)


@router.post("/report-runs/{run_id}/quality-check")
def report_run_quality_check(
    run_id: RunPathId,
    body: quality_gates.RunQualityCheckRequest,
    request: Request,
):
    return quality_gates.run_quality_check(run_id, body, request)


@router.get("/report-runs/{run_id}/review-pack")
def report_run_review_pack(
    run_id: RunPathId,
    request: Request,
    filename: str = Query(default="", max_length=160, description="指定对比差异的目标文件名"),
):
    return quality_gates.get_run_review_pack(run_id, request, filename=filename)


@router.post("/report-runs/{run_id}/quality-issues/{issue_id}/resolve")
def report_run_quality_issue_resolve(
    run_id: RunPathId,
    issue_id: QualityIssuePathId,
    body: quality_gates.ResolveQualityIssueRequest,
    request: Request,
):
    return quality_gates.resolve_quality_issue(run_id, issue_id, body, request)


@router.post("/report-runs/{run_id}/annotations", status_code=201)
def report_run_annotation_create(
    run_id: RunPathId,
    body: quality_gates.CreateAnnotationRequest,
    request: Request,
):
    return quality_gates.create_annotation(run_id, body, request)


@router.patch("/report-runs/{run_id}/annotations/{annotation_id}")
def report_run_annotation_update(
    run_id: RunPathId,
    annotation_id: AnnotationPathId,
    body: quality_gates.UpdateAnnotationRequest,
    request: Request,
):
    return quality_gates.update_annotation(run_id, annotation_id, body, request)


ShareGrantPathId = Annotated[str, Path(description="共享授权记录 ID")]
ConflictPathId = Annotated[str, Path(description="并发合稿冲突记录 ID")]


@router.get("/report-workflows/{workflow_id}/access-policy")
def report_workflow_access_policy_get(
    workflow_id: WorkflowPathId,
    request: Request,
):
    return collaboration_acl.get_workflow_access_policy(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/access-policy")
def report_workflow_access_policy_save(
    workflow_id: WorkflowPathId,
    body: collaboration_acl.AccessPolicyUpdate,
    request: Request,
):
    return collaboration_acl.save_workflow_access_policy(workflow_id, body, request)


@router.get("/report-runs/{run_id}/collaboration")
def report_run_collaboration_get(
    run_id: RunPathId,
    request: Request,
):
    return collaboration_acl.get_run_collaboration(run_id, request)


@router.post("/report-runs/{run_id}/shares", status_code=201)
def report_run_share_create(
    run_id: RunPathId,
    body: collaboration_acl.CreateShareGrantRequest,
    request: Request,
):
    return collaboration_acl.create_share_grant(run_id, body, request)


@router.post("/report-runs/{run_id}/shares/{grant_id}/revoke")
def report_run_share_revoke(
    run_id: RunPathId,
    grant_id: ShareGrantPathId,
    body: collaboration_acl.RevokeShareGrantRequest,
    request: Request,
):
    return collaboration_acl.revoke_share_grant(run_id, grant_id, body, request)


@router.post("/report-runs/{run_id}/access-check")
def report_run_access_check(
    run_id: RunPathId,
    body: collaboration_acl.AccessCheckRequest,
    request: Request,
):
    return collaboration_acl.check_run_access(run_id, body, request)


@router.post("/report-runs/{run_id}/chapters", status_code=201)
def report_run_chapter_upsert(
    run_id: RunPathId,
    body: collaboration_acl.UpsertChapterAssignmentRequest,
    request: Request,
):
    return collaboration_acl.upsert_chapter_assignment(run_id, body, request)


@router.post("/report-runs/{run_id}/conflicts", status_code=201)
def report_run_conflict_create(
    run_id: RunPathId,
    body: collaboration_acl.CreateConflictRequest,
    request: Request,
):
    return collaboration_acl.create_conflict(run_id, body, request)


@router.post("/report-runs/{run_id}/conflicts/{conflict_id}/merge")
def report_run_conflict_merge(
    run_id: RunPathId,
    conflict_id: ConflictPathId,
    body: collaboration_acl.MergeConflictRequest,
    request: Request,
):
    return collaboration_acl.merge_conflict(run_id, conflict_id, body, request)


ViewpointPathId = Annotated[str, Path(description="研究观点记录 ID")]


@router.get("/report-workflows/{workflow_id}/knowledge-policy")
def report_workflow_knowledge_policy_get(
    workflow_id: WorkflowPathId,
    request: Request,
):
    return knowledge_views.get_workflow_knowledge_policy(workflow_id, request)


@router.put("/report-workflows/{workflow_id}/knowledge-policy")
def report_workflow_knowledge_policy_save(
    workflow_id: WorkflowPathId,
    body: knowledge_views.KnowledgePolicyUpdate,
    request: Request,
):
    return knowledge_views.save_workflow_knowledge_policy(workflow_id, body, request)


@router.post("/report-runs/{run_id}/knowledge-ingest")
def report_run_knowledge_ingest(
    run_id: RunPathId,
    body: knowledge_views.IngestRunRequest,
    request: Request,
):
    return knowledge_views.ingest_run_to_knowledge(run_id, body, request)


@router.get("/report-library/search")
def report_library_search(
    request: Request,
    query: str = Query(default="", max_length=200, description="全文或自然语言检索关键词"),
    space: str = Query(
        default="all", max_length=32, description="空间筛选（all/personal/team/project）"
    ),
    symbol: str = Query(default="", max_length=40, description="按资产标的或指数关键词筛选"),
    sector: str = Query(default="", max_length=80, description="按行业或主题筛选"),
    tag: str = Query(default="", max_length=60, description="按自定义标签筛选"),
    author: str = Query(default="", max_length=80, description="按作者筛选"),
    workflow_id: str = Query(default="", max_length=80, description="按固定报告项目 ID 筛选"),
    period: str = Query(default="", max_length=60, description="按报告期筛选"),
    latest_only: bool = Query(default=True, description="是否仅返回每期最新正式版本"),
    principal_id: str = Query(
        default="", max_length=80, description="权限校验主体 ID（空为当前账号）"
    ),
    principal_groups: str = Query(
        default="", max_length=240, description="权限校验用户组（逗号分隔）"
    ),
    is_admin: bool = Query(default=False, description="是否以管理员身份检索"),
):
    return knowledge_views.search_report_library(
        request,
        query=query,
        space=space,
        symbol=symbol,
        sector=sector,
        tag=tag,
        author=author,
        workflow_id=workflow_id,
        period=period,
        latest_only=latest_only,
        principal_id=principal_id,
        principal_groups=principal_groups,
        is_admin=is_admin,
    )


@router.get("/report-viewpoints")
def report_viewpoints_list(
    request: Request,
    workflow_id: str = Query(default="", max_length=80, description="按报告项目 ID 筛选观点"),
    symbol: str = Query(default="", max_length=40, description="按标的代码或关键词筛选观点"),
    status: str = Query(default="", max_length=40, description="按观点验证状态筛选"),
    query: str = Query(default="", max_length=200, description="按原句或指标关键词筛选观点"),
    principal_id: str = Query(default="", max_length=80, description="权限校验主体 ID"),
    principal_groups: str = Query(
        default="", max_length=240, description="权限校验用户组（逗号分隔）"
    ),
    is_admin: bool = Query(default=False, description="是否以管理员身份查询"),
):
    return knowledge_views.list_viewpoints(
        request,
        workflow_id=workflow_id,
        symbol=symbol,
        status=status,
        query=query,
        principal_id=principal_id,
        principal_groups=principal_groups,
        is_admin=is_admin,
    )


@router.get("/report-viewpoints/trace")
def report_viewpoints_trace(
    request: Request,
    query: str = Query(..., min_length=1, max_length=200, description="要溯源的历史观点关键词"),
    symbol: str = Query(default="", max_length=40, description="限定资产标的或指数关键词"),
    principal_id: str = Query(default="", max_length=80, description="权限校验主体 ID"),
    principal_groups: str = Query(
        default="", max_length=240, description="权限校验用户组（逗号分隔）"
    ),
    is_admin: bool = Query(default=False, description="是否以管理员身份溯源"),
):
    return knowledge_views.trace_earliest_viewpoint(
        request,
        query=query,
        symbol=symbol,
        principal_id=principal_id,
        principal_groups=principal_groups,
        is_admin=is_admin,
    )


@router.patch("/report-viewpoints/{viewpoint_id}")
def report_viewpoint_update(
    viewpoint_id: ViewpointPathId,
    body: knowledge_views.UpdateViewpointRequest,
    request: Request,
):
    return knowledge_views.update_viewpoint(viewpoint_id, body, request)


@router.post("/report-viewpoints/{viewpoint_id}/verify")
def report_viewpoint_verify(
    viewpoint_id: ViewpointPathId,
    body: knowledge_views.VerifyViewpointRequest,
    request: Request,
):
    return knowledge_views.verify_viewpoint(viewpoint_id, body, request)


DeliveryPlanPathId = Annotated[str, Path(description="可复用交付方案 ID")]
DeliveryExecPathId = Annotated[str, Path(description="交付执行记录 ID")]


@router.get("/report-workflows/{workflow_id}/delivery-plans")
def report_workflow_delivery_plans_list(
    workflow_id: WorkflowPathId,
    request: Request,
):
    return delivery_plans.list_workflow_delivery_plans(workflow_id, request)


@router.post("/report-workflows/{workflow_id}/delivery-plans", status_code=201)
def report_workflow_delivery_plans_save(
    workflow_id: WorkflowPathId,
    body: delivery_plans.SaveDeliveryPlanRequest,
    request: Request,
):
    return delivery_plans.save_workflow_delivery_plan(workflow_id, body, request)


@router.delete("/report-workflows/{workflow_id}/delivery-plans/{plan_id}")
def report_workflow_delivery_plans_delete(
    workflow_id: WorkflowPathId,
    plan_id: DeliveryPlanPathId,
    request: Request,
):
    return delivery_plans.delete_workflow_delivery_plan(workflow_id, plan_id, request)


@router.get("/report-runs/{run_id}/deliveries")
def report_run_deliveries_list(
    run_id: RunPathId,
    request: Request,
):
    return delivery_plans.list_run_deliveries(run_id, request)


@router.post("/report-runs/{run_id}/deliveries/preview")
def report_run_deliveries_preview(
    run_id: RunPathId,
    body: delivery_plans.ExecuteDeliveryRequest,
    request: Request,
):
    return delivery_plans.preview_run_delivery(run_id, body, request)


@router.post("/report-runs/{run_id}/deliveries/execute", status_code=201)
def report_run_deliveries_execute(
    run_id: RunPathId,
    body: delivery_plans.ExecuteDeliveryRequest,
    request: Request,
):
    return delivery_plans.execute_run_delivery(run_id, body, request)


@router.post("/report-runs/{run_id}/deliveries/{delivery_id}/retry-failed")
def report_run_deliveries_retry_failed(
    run_id: RunPathId,
    delivery_id: DeliveryExecPathId,
    body: delivery_plans.RetryDeliveryRequest,
    request: Request,
):
    return delivery_plans.retry_failed_delivery_targets(run_id, delivery_id, body, request)


class DeliveryPresendVerifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    filename: str = Field(min_length=5, max_length=160, description="待发送的已定稿 PDF 文件名")
    approval: dict[str, Any] = Field(description="已冻结审批快照")
    scope: dict[str, Any] = Field(description="目标投递范围与定稿清单")
    execution: dict[str, Any] = Field(description="当前交付执行记录")
    event: dict[str, Any] = Field(description="自动化触发事件载荷")
    plan_target: dict[str, Any] = Field(description="交付方案目标配置")
    attempt_id: str | None = Field(default=None, max_length=128, description="重试对应的原尝试 ID")
    authorized: bool = Field(default=True, description="当前主体验证后的发送授权状态")
    group_ready: bool = Field(default=True, description="同组交付依赖是否已全部就绪")


class DeliveryTrackingRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    mode: Literal["approve", "assess", "track"] = Field(
        default="track",
        description="核验模式：approve 冻结范围、assess 对比变更、track 评估送达证据",
    )
    scope: dict[str, Any] = Field(description="目标交付范围与定稿清单")
    approval: dict[str, Any] | None = Field(default=None, description="已冻结审批快照")
    execution: dict[str, Any] | None = Field(default=None, description="交付执行记录")
    execution_id: str | None = Field(default=None, max_length=128, description="执行记录 ID")
    now: float | None = Field(default=None, gt=0, description="核验时间戳（秒），省略取当前时间")


class DeliveryCorrectionPlanRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    before: dict[str, Any] = Field(description="原已交付版本元数据")
    after: dict[str, Any] = Field(description="新更正版本元数据")
    history: list[dict[str, Any]] = Field(description="历史受影响交付暴露记录")
    decisions: dict[str, Any] = Field(default_factory=dict, description="各目标替代交付评审决策")
    executions: dict[str, Any] | None = Field(default=None, description="新版替代执行证据")
    execution_ids: dict[str, str] | None = Field(
        default=None, description="各目标对应的新版执行 ID"
    )
    now: float | None = Field(default=None, gt=0, description="核验时间戳（秒）")


class DeliveryNotificationSummaryRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", allow_inf_nan=False)

    batch: dict[str, Any] = Field(description="已授权账号、接收人与时间窗内的事件匹配批次")


def _read_staged_pdf(manager: Any, run_id: str, filename: str) -> bytes:
    if not filename.lower().endswith(".pdf") or any(
        c in filename for c in ("/", "\\", "\x00", "..")
    ):
        raise WorkflowError("非法 PDF 产物文件名", "delivery_presend_invalid", 400)
    run_root = manager.catalog.run_path(run_id).resolve()
    candidates = [run_root / "outputs" / filename, run_root / filename]
    harness = getattr(manager, "harness", None)
    if harness is not None and hasattr(harness, "artifact_file"):
        with suppress(WorkflowError, OSError, KeyError, ValueError):
            path, _ = harness.artifact_file(run_id, filename)
            candidates.insert(0, path)
    for candidate in candidates:
        try:
            resolved = candidate.resolve()
            if (
                not candidate.is_symlink()
                and resolved.is_relative_to(run_root)
                and resolved.is_file()
            ):
                data = resolved.read_bytes()
                if len(data) <= 32 * 1024 * 1024:
                    return data
        except OSError:
            continue
    raise WorkflowError("未找到待核验的已定稿 PDF 产物", "delivery_artifact_not_found", 404)


@router.post("/report-runs/{run_id}/deliveries/presend-verify")
def report_run_deliveries_presend_verify(
    run_id: RunPathId,
    body: DeliveryPresendVerifyRequest,
    request: Request,
):
    """发送前对固定客户 PDF 执行更正窗、字节哈希、定稿绑定与送达状态同步核验（绝不执行实际外发）。"""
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
        return _read_staged_pdf(manager, run_id, body.filename)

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


@router.post("/report-runs/{run_id}/deliveries/tracking")
def report_run_deliveries_tracking(
    run_id: RunPathId,
    body: DeliveryTrackingRequest,
    request: Request,
):
    """基于本期报告核验交付审批范围、变更项及目标渠道送达证据（只读建议，绝不执行外发）。"""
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


@router.post("/report-runs/{run_id}/deliveries/correction-plan")
def report_run_deliveries_correction_plan(
    run_id: RunPathId,
    body: DeliveryCorrectionPlanRequest,
    request: Request,
):
    """对比旧版与更正版报告内容及受影响暴露目标，生成补发/撤权处置计划（绝不执行外发）。"""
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


@router.post("/report-runs/{run_id}/deliveries/notifications/summary")
def report_run_deliveries_notifications_summary(
    run_id: RunPathId,
    body: DeliveryNotificationSummaryRequest,
    request: Request,
):
    """投影本期报告相关的通知聚合分组（纯只读摘要，绝不执行外发）。"""
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        if run_id not in manager.catalog.data["runs"]:
            raise WorkflowError("报告运行记录不存在", "report_run_not_found", 404)
    groups = delivery_notifications.notification_groups(body.batch)
    return {"run_id": run_id, "groups": groups, "count": len(groups), "dispatched": False}


AgentProfilePathId = Annotated[str, Path(description="外部 Agent 配置 ID")]
AgentJobPathId = Annotated[str, Path(description="外部 Agent 执行任务 ID")]
PreviewFilenamePath = Annotated[str, Path(description="编辑稿件文件名")]
PreviewPageNoPath = Annotated[int, Path(ge=1, description="预览页码（从 1 开始）")]


@router.get("/report-agents")
def report_agents_list(
    request: Request,
    workflow_id: str = Query(
        default="", max_length=80, description="可选报告项目 ID，用于返回项目默认 Agent"
    ),
):
    return agent_executors.list_agents(request, workflow_id=workflow_id)


@router.post("/report-agents", status_code=201)
def report_agents_save(
    body: agent_executors.SaveAgentProfileRequest,
    request: Request,
):
    return agent_executors.save_agent(body, request)


@router.delete("/report-agents/{agent_id}")
def report_agents_delete(
    agent_id: AgentProfilePathId,
    request: Request,
):
    return agent_executors.delete_agent(agent_id, request)


@router.post("/report-agents/default")
def report_agents_set_default(
    body: agent_executors.SetDefaultAgentRequest,
    request: Request,
):
    return agent_executors.set_default_agent(body, request)


@router.post("/report-agents/{agent_id}/probe")
def report_agents_probe(
    agent_id: AgentProfilePathId,
    request: Request,
):
    return agent_executors.probe_agent(agent_id, request)


@router.post("/report-runs/{run_id}/agent-execute", status_code=201)
def report_run_agent_execute(
    run_id: RunPathId,
    body: agent_executors.ExecuteAgentRequest,
    request: Request,
):
    return agent_executors.execute_agent_job(run_id, body, request)


@router.get("/report-runs/{run_id}/agent-jobs")
def report_run_agent_jobs_list(
    run_id: RunPathId,
    request: Request,
):
    return agent_executors.list_run_agent_jobs(run_id, request)


@router.get("/report-agent-jobs/{job_id}")
def report_agent_job_get(
    job_id: AgentJobPathId,
    request: Request,
):
    return agent_executors.get_agent_job(job_id, request)


@router.post("/report-agent-jobs/{job_id}/cancel")
def report_agent_job_cancel(
    job_id: AgentJobPathId,
    request: Request,
):
    return agent_executors.cancel_agent_job(job_id, request)


@router.post("/report-agent-jobs/{job_id}/apply")
def report_agent_job_apply(
    job_id: AgentJobPathId,
    body: agent_executors.ApplyAgentJobRequest,
    request: Request,
):
    return agent_executors.apply_agent_job(job_id, body, request)


@router.get("/report-runs/{run_id}/editor/{filename}/preview-status")
def report_editor_preview_status(
    run_id: RunPathId,
    filename: PreviewFilenamePath,
    request: Request,
):
    _guard_editor_preview(request, run_id)
    return document_preview.preview_status(run_id, filename, request)


@router.post("/report-runs/{run_id}/editor/{filename}/preview-render")
def report_editor_preview_render(
    run_id: RunPathId,
    filename: PreviewFilenamePath,
    request: Request,
    force: bool = Query(default=False, description="是否忽略缓存强制重新渲染 PDF 与分页图"),
):
    _guard_editor_preview(request, run_id)
    return document_preview.render_preview(run_id, filename, request, force=force)


@router.get("/report-runs/{run_id}/editor/{filename}/preview.pdf")
def report_editor_preview_pdf(
    run_id: RunPathId,
    filename: PreviewFilenamePath,
    request: Request,
    download: bool = Query(default=False, description="是否作为附件下载 PDF"),
):
    _guard_editor_preview(request, run_id)
    return document_preview.preview_pdf_response(run_id, filename, request, download=download)


@router.get("/report-runs/{run_id}/editor/{filename}/preview-pages/{page_no}")
def report_editor_preview_page(
    run_id: RunPathId,
    filename: PreviewFilenamePath,
    page_no: PreviewPageNoPath,
    request: Request,
):
    _guard_editor_preview(request, run_id)
    return document_preview.preview_page_response(run_id, filename, page_no, request)


@router.get("/office-addin/bootstrap")
def office_addin_bootstrap(request: Request):
    return office_companion.bootstrap(request)


@router.get("/office-addin/manifest.xml")
def office_addin_manifest(
    request: Request,
    origin: str | None = Query(
        default=None,
        max_length=240,
        description="可选 HTTPS 或 localhost 源地址，用于生成 Office 插件清单",
    ),
):
    return office_companion.manifest_response(request, origin=origin)


@router.get("/office-addin/threads/{doc_key}")
def office_addin_thread_get(
    doc_key: Annotated[str, Path(description="Office 文档或报告期次对话键")],
    request: Request,
):
    return office_companion.get_thread(doc_key, request)


@router.delete(
    "/office-addin/threads/{doc_key}",
    description="清空指定文档的 Office/Web AI 助手对话线程。须携带 `X-Research-User-Action: ?1`。",
)
def office_addin_thread_clear(
    doc_key: Annotated[str, Path(description="Office 文档或报告期次对话键")],
    request: Request,
):
    return office_companion.clear_thread(doc_key, request)


@router.post("/office-addin/stream")
def office_addin_stream(body: office_companion.OfficeStreamRequest, request: Request):
    return office_companion.stream_route(body, request)


@router.post(
    "/report-runs/{run_id}/companion/apply-operations",
    description="将 Web 阅读器内采纳的 Word 修订操作写回本期 .docx 原稿。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_companion_apply_operations(
    run_id: RunPathId,
    body: office_companion.ApplyWebOperationsRequest,
    request: Request,
):
    return office_companion.apply_web_operations(run_id, body, request)


@router.post(
    "/report-runs/{run_id}/open-in-office",
    description="在 macOS 上用本机 Microsoft Word / Excel / PowerPoint 打开本期 Office 产物。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_open_in_office(
    run_id: RunPathId,
    body: office_companion.OpenInOfficeRequest,
    request: Request,
):
    return office_companion.open_in_office(run_id, body, request)


@router.get("/report-runs/{run_id}/citations")
def report_run_citations_get(run_id: RunPathId, request: Request):
    return correction_impact.get_run_citations_route(run_id, request)


@router.put(
    "/report-runs/{run_id}/citations",
    description="保存报告引用绑定。须携带 `X-Research-User-Action: ?1`，缺失或值不符返回 403。",
)
def report_run_citations_upsert(
    run_id: RunPathId,
    body: correction_impact.UpsertCitationsRequest,
    request: Request,
):
    return correction_impact.upsert_run_citations_route(run_id, body, request)


@router.post("/report-runs/corrections/analyze")
def report_corrections_analyze_all(
    body: correction_impact.CorrectionEventRequest,
    request: Request,
):
    return correction_impact.analyze_correction_route(body, request)


@router.post("/report-runs/{run_id}/corrections/analyze")
def report_run_corrections_analyze(
    run_id: RunPathId,
    body: correction_impact.CorrectionEventRequest,
    request: Request,
):
    return correction_impact.analyze_run_correction_route(run_id, body, request)


@router.post(
    "/report-runs/{run_id}/corrections/apply",
    description="应用更正，已定稿报告另建修订版。须携带 `X-Research-User-Action: ?1`，缺失或值不符返回 403。",
)
def report_run_corrections_apply(
    run_id: RunPathId,
    body: correction_impact.ApplyCorrectionRequest,
    request: Request,
):
    return correction_impact.apply_run_correction_route(run_id, body, request)


@router.get("/report-runs/{run_id}/refresh-status")
def report_run_refresh_status(run_id: RunPathId, request: Request):
    return periodic_refresh.get_refresh_status_route(run_id, request)


@router.post(
    "/report-runs/{run_id}/refresh-data",
    description="触发三路定期报告数据刷新（Mac 原生 DataHub/PIT 快照 / Excel 上传引导 / Wind 平台诚实探针）。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_refresh_data(
    run_id: RunPathId,
    body: periodic_refresh.TriggerPeriodicRefreshRequest,
    request: Request,
):
    return periodic_refresh.trigger_periodic_refresh_route(run_id, body, request)


@router.post(
    "/report-runs/{run_id}/rules-check",
    description="执行零 LLM 确定性规则核验（数字、单位、期间、引用与来源多样性）。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_rules_check(
    run_id: RunPathId,
    request: Request,
    body: quality_rules_check.RulesCheckRequest | None = None,
):
    return quality_rules_check.run_rules_check_route(run_id, request, body)


@router.post(
    "/report-runs/{run_id}/viewpoints/sync-logic",
    description="将已定稿报告的核心观点同步至 Logic OS。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_viewpoints_sync_logic(
    run_id: RunPathId,
    request: Request,
    body: knowledge_views.SyncViewpointsToLogicRequest | None = None,
):
    return knowledge_views.sync_viewpoints_to_logic_route(run_id, request, body)


# --- Phase R-2: Placeholder JSON Rules & Single-Slot Rerun ---

SlotPathId = Annotated[str, Path(description="占位符或章节槽位 ID")]
OoxmlFilenamePath = Annotated[str, Path(description="本期 Office 稿件或底稿文件名")]
TemplatePackagePathId = Annotated[str, Path(description="版本化模板包 ID")]
TemplatePackageVersionPath = Annotated[int, Path(ge=1, description="模板包版本号（从 1 开始）")]


@router.get("/report-runs/{run_id}/placeholders")
def report_run_placeholders_list(
    run_id: RunPathId,
    request: Request,
    filename: str = Query(
        default="",
        max_length=160,
        description="可选指定稿件文件名（.docx / .pptx / .md），省略时自动选取主报告稿件",
    ),
):
    return placeholder_rules.list_run_placeholders_route(run_id, request, filename=filename)


@router.put(
    "/report-runs/{run_id}/placeholders",
    description="批量保存或同步本期报告的 placeholders.json 规则。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_placeholders_bulk_upsert(
    run_id: RunPathId,
    body: placeholder_rules.BulkPlaceholderRulesRequest,
    request: Request,
):
    return placeholder_rules.bulk_upsert_run_placeholders_route(run_id, body, request)


@router.put(
    "/report-runs/{run_id}/placeholders/{slot_id}",
    description="保存单个占位符/章节槽位的 JSON 规则配置。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_placeholder_upsert(
    run_id: RunPathId,
    slot_id: SlotPathId,
    body: placeholder_rules.PlaceholderSlotRule,
    request: Request,
):
    return placeholder_rules.upsert_run_placeholder_route(run_id, slot_id, body, request)


@router.delete(
    "/report-runs/{run_id}/placeholders/{slot_id}",
    description="删除单个占位符槽位的自定义规则覆写。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_placeholder_delete(
    run_id: RunPathId,
    slot_id: SlotPathId,
    request: Request,
):
    return placeholder_rules.delete_run_placeholder_route(run_id, slot_id, request)


@router.post(
    "/report-runs/{run_id}/placeholders/{slot_id}/rerun",
    description="基于槽位 JSON 规则单节精准重跑（支持 .docx/.pptx/.md，经外置 Harness 或数据绑定执行）。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_placeholder_rerun(
    run_id: RunPathId,
    slot_id: SlotPathId,
    body: placeholder_rules.RerunPlaceholderSlotRequest,
    request: Request,
):
    return placeholder_rules.rerun_run_placeholder_route(run_id, slot_id, body, request)


# --- Phase R-2: Engine 1 OOXML Embedded Charts & Excel Writeback ---


@router.get("/report-runs/{run_id}/ooxml/{filename}/charts")
def report_run_ooxml_charts_inspect(
    run_id: RunPathId,
    filename: OoxmlFilenamePath,
    request: Request,
):
    return ooxml_engine.inspect_run_charts_route(run_id, filename, request)


@router.post(
    "/report-runs/{run_id}/ooxml/{filename}/charts/update",
    description="无头更新 .docx/.pptx 内嵌原生图表 XML 与 embeddings/*.xlsx 底稿数据。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_ooxml_charts_update(
    run_id: RunPathId,
    filename: OoxmlFilenamePath,
    body: ooxml_engine.UpdateEmbeddedChartsRequest,
    request: Request,
):
    return ooxml_engine.update_run_charts_route(run_id, filename, body, request)


@router.post(
    "/report-runs/{run_id}/ooxml/{filename}/workbook/writeback",
    description="向 .xlsx 底稿写回 DataHub/PIT 数据（保留原格式/公式/图表引用并执行必检格与日期校验）。须携带 `X-Research-User-Action: ?1`。",
)
def report_run_ooxml_workbook_writeback(
    run_id: RunPathId,
    filename: OoxmlFilenamePath,
    body: ooxml_engine.ExcelWorkbookWritebackRequest,
    request: Request,
):
    return ooxml_engine.writeback_run_workbook_route(run_id, filename, body, request)


# --- Phase R-2: Engine 2 Modern Markdown Export (PDF + Reference-DOCX) ---


@router.get("/report-runs/export/capabilities")
def report_runs_modern_export_capabilities():
    return modern_export.detect_export_capabilities()


@router.post(
    "/report-runs/{run_id}/export/modern",
    description="现代 Markdown 研报出版级导出（PDF：Typst/WeasyPrint/HTML-Paged/ReportLab；Word：Pandoc --reference-doc / python-docx 降级）。",
)
def report_run_modern_export(
    run_id: RunPathId,
    body: modern_export.ModernExportRequest,
    request: Request,
):
    return modern_export.export_run_modern_route(run_id, body, request)


# --- Phase R-2: AI-Assisted Versioned Template Packages (Word / PPT / Excel) ---


@router.get("/report-template-packages")
def report_template_packages_list(
    request: Request,
    workflow_id: str = Query(default="", max_length=80, description="可选报告项目 ID 过滤"),
    fmt: str = Query(
        default="all",
        alias="format",
        max_length=16,
        description="按模板格式过滤：all / docx / pptx / xlsx",
    ),
):
    return template_packages.list_template_packages_route(request, workflow_id=workflow_id, fmt=fmt)


@router.post(
    "/report-template-packages",
    status_code=201,
    description="创建版本化模板包 v1（支持 .docx/.pptx/.xlsx 脚手架并原子生成 placeholders.json）。须携带 `X-Research-User-Action: ?1` 且受主账号管理员写边界保护。",
)
def report_template_packages_create(
    body: template_packages.CreateTemplatePackageRequest,
    request: Request,
):
    return template_packages.create_template_package_route(
        request,
        name=body.name,
        fmt=body.format,
        workflow_id=body.workflow_id,
        description=body.description,
        sections=body.sections,
        sheets=body.sheets,
    )


@router.post(
    "/report-template-packages/upload",
    status_code=201,
    description="上传既有 Word/PPT/Excel 母版创建版本化模板包 v1 并原子提取 placeholders.json。须携带 `X-Research-User-Action: ?1`。",
)
async def report_template_packages_upload(
    request: Request,
    file: UploadFile,
    name: Annotated[str, Form(min_length=1, max_length=160, description="模板包显示名称")],
    workflow_id: Annotated[str, Form(max_length=80, description="可选关联报告项目 ID")] = "",
    description: Annotated[str, Form(max_length=2000, description="模板包说明")] = "",
):
    try:
        return template_packages.create_template_package_route(
            request,
            name=name,
            workflow_id=workflow_id,
            description=description,
            upload=file,
        )
    finally:
        if file is not None:
            await file.close()


@router.get("/report-template-packages/{package_id}")
def report_template_package_get(
    package_id: TemplatePackagePathId,
    request: Request,
):
    return template_packages.get_template_package_route(package_id, request)


@router.get("/report-template-packages/{package_id}/versions")
def report_template_package_versions_list(
    package_id: TemplatePackagePathId,
    request: Request,
):
    return template_packages.list_template_package_versions_route(package_id, request)


@router.get("/report-template-packages/{package_id}/versions/{version}/diff")
def report_template_package_version_diff(
    package_id: TemplatePackagePathId,
    version: TemplatePackageVersionPath,
    request: Request,
    against_version: int | None = Query(
        default=None,
        ge=1,
        description="对比基准版本号；省略时默认与该版本的父版本对比",
    ),
):
    return template_packages.diff_template_package_versions_route(
        package_id, version, request, against_version=against_version
    )


@router.get("/report-template-packages/{package_id}/versions/{version}/download")
def report_template_package_version_download(
    package_id: TemplatePackagePathId,
    version: TemplatePackageVersionPath,
    request: Request,
):
    return template_packages.download_template_package_version_route(package_id, version, request)


@router.post(
    "/report-template-packages/{package_id}/ai-edit",
    description="经外置 Harness 或结构化操作调整模板包并原子联动同步 placeholders.json / extraction_rules.json（生成 vN+1，支持 dry_run 预览与 PPT 防溢出校验）。须携带 `X-Research-User-Action: ?1`。",
)
def report_template_package_ai_edit(
    package_id: TemplatePackagePathId,
    body: template_packages.AiEditTemplatePackageRequest,
    request: Request,
):
    return template_packages.ai_edit_template_package_route(package_id, body, request)


@router.post(
    "/report-template-packages/{package_id}/rollback",
    description="一键回滚模板包至指定历史版本（生成可审计的新版本快照 vN+1）。须携带 `X-Research-User-Action: ?1`。",
)
def report_template_package_rollback(
    package_id: TemplatePackagePathId,
    body: template_packages.RollbackTemplatePackageRequest,
    request: Request,
):
    return template_packages.rollback_template_package_route(package_id, body, request)
