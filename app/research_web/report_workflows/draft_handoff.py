"""R29 Q6=C + R32: Report-side real idempotent draft intake, retry lookup, and authorization."""

from __future__ import annotations

import copy
import threading
import time
import uuid
from contextlib import nullcontext, suppress
from pathlib import Path
from typing import Any

from fastapi import Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from . import collaboration_acl, editor
from .draft_handoff_parts.attachments_and_docx import (
    _build_handoff_docx_and_citations,
    _classify_attachment_kind,
    _normalize_sections,
    _resolve_handoff_attachments,
)
from .draft_handoff_parts.auth_and_evidence import (
    _DATAHUB_CAPTURE_TOKEN_RE,
    _authorized_handoff,
    _build_local_source_index,
    _can_read_report,
    _check_local_source_record,
    _collect_handoff_gaps,
    _experiment_guard,
    _initialize_workflow_policy,
    _looks_like_datahub_capture,
    _looks_like_knowledge_claim,
    _pool_snapshot_checker_from_request,
    _refresh_request_authority,
    _remove_workflow_policy_best_effort,
    _RequestSource,
    _source_checker_from_request,
    _validate_and_partition_evidence,
    _validate_citations_evidence_boundary,
    _verify_frozen_pool_snapshot,
    _verify_stored_pool_snapshot,
    enforce_report_project_write_boundary,
    require_explicit_user_action,
    resolve_request_principal,
    verify_source_authorization,
    verify_workflow_write_access,
)
from .draft_handoff_parts.ledger import (
    _account_request_key,
    _format_handoff_response,
    _ledger_path,
    _load_ledger,
    _payload_fingerprint,
    _read_ledger,
    _save_ledger,
    _unique_period_label,
)
from .draft_handoff_parts.schemas import (
    _EXPLICIT_USER_ACTION_HEADER,
    _HANDOFF_ATTACHMENT_EXTENSIONS,
    _MAX_HANDOFF_ATTACHMENT_BYTES,
    _MAX_HANDOFF_ATTACHMENTS,
    _WATCHLIST_EXECUTION_ID,
    SOURCE_KIND_LABELS,
    SOURCE_KIND_ROUTES,
    DeclaredGapInput,
    DraftHandoffPayload,
    EvidenceRefInput,
    FrozenPoolSnapshotInput,
    HandoffAttachmentInput,
    HandoffCitationInput,
    HandoffSectionInput,
    PoolSnapshotChecker,
    PrincipalContext,
    SourceAccessChecker,
    SourceKind,
    _manager,
    _resolve_source_route,
    _verify_principal_match,
)
from .models import WorkflowError

log = get_logger(__name__)

_HANDOFF_LOCK = threading.RLock()

__all__ = [
    "SOURCE_KIND_LABELS",
    "SOURCE_KIND_ROUTES",
    "_DATAHUB_CAPTURE_TOKEN_RE",
    "_EXPLICIT_USER_ACTION_HEADER",
    "_HANDOFF_ATTACHMENT_EXTENSIONS",
    "_HANDOFF_LOCK",
    "_MAX_HANDOFF_ATTACHMENTS",
    "_MAX_HANDOFF_ATTACHMENT_BYTES",
    "_WATCHLIST_EXECUTION_ID",
    "DeclaredGapInput",
    "DraftHandoffPayload",
    "EvidenceRefInput",
    "FrozenPoolSnapshotInput",
    "HandoffAttachmentInput",
    "HandoffCitationInput",
    "HandoffSectionInput",
    "PoolSnapshotChecker",
    "PrincipalContext",
    "SourceAccessChecker",
    "SourceKind",
    "_RequestSource",
    "_account_request_key",
    "_authorized_handoff",
    "_build_handoff_docx_and_citations",
    "_build_local_source_index",
    "_can_read_report",
    "_check_local_source_record",
    "_classify_attachment_kind",
    "_collect_handoff_gaps",
    "_experiment_guard",
    "_format_handoff_response",
    "_initialize_workflow_policy",
    "_ledger_path",
    "_load_ledger",
    "_looks_like_datahub_capture",
    "_looks_like_knowledge_claim",
    "_manager",
    "_normalize_sections",
    "_payload_fingerprint",
    "_pool_snapshot_checker_from_request",
    "_read_ledger",
    "_refresh_request_authority",
    "_remove_workflow_policy_best_effort",
    "_resolve_handoff_attachments",
    "_resolve_source_route",
    "_save_ledger",
    "_source_checker_from_request",
    "_unique_period_label",
    "_validate_and_partition_evidence",
    "_validate_citations_evidence_boundary",
    "_verify_frozen_pool_snapshot",
    "_verify_principal_match",
    "_verify_stored_pool_snapshot",
    "collaboration_acl",
    "editor",
    "enforce_report_project_write_boundary",
    "get_run_handoff",
    "get_run_handoff_route",
    "intake_handoff_draft",
    "intake_handoff_route",
    "lookup_handoff_drafts",
    "lookup_handoff_route",
    "preview_handoff_draft",
    "preview_handoff_route",
    "require_explicit_user_action",
    "resolve_request_principal",
    "verify_source_authorization",
    "verify_workflow_write_access",
]


def preview_handoff_draft(
    manager,
    payload: DraftHandoffPayload,
    *,
    principal: PrincipalContext,
    source_checker: SourceAccessChecker | None = None,
    pool_checker: PoolSnapshotChecker | None = None,
) -> dict[str, Any]:
    """Generate an ephemeral preview without persisting any workflow, run, or report-list entry."""
    _verify_principal_match(principal, payload.expected_account_id)
    _validate_citations_evidence_boundary(payload)
    knowledge_originals, datahub_captures, other_evidence = _validate_and_partition_evidence(
        payload.evidence_refs
    )
    catalog_guard = manager.catalog._exclusive() if payload.workflow_id else nullcontext()
    with catalog_guard, _experiment_guard(source_checker, payload.source_kind == "experiment"):
        pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
        frozen_pool = _verify_frozen_pool_snapshot(
            payload.frozen_pool_snapshot, principal=principal, pool_checker=pool_checker
        )
        verify_source_authorization(
            manager,
            principal=principal,
            source_kind=payload.source_kind,
            source_run_id=payload.source_run_id,
            source_version=payload.source_version,
            snapshot=frozen_pool,
            source_revoked=payload.source_revoked,
            source_owner_id=payload.source_owner_id,
            source_space_type=payload.source_space_type,
            source_allowed_principals=payload.source_allowed_principals,
            source_admin_access=payload.source_admin_access,
            verify_local_source=payload.verify_local_source,
            source_checker=source_checker,
        )
        if payload.workflow_id:
            verify_workflow_write_access(manager, payload.workflow_id, principal=principal)

        period = payload.period or time.strftime("%Y-%m-%d")
        source_label = SOURCE_KIND_LABELS.get(payload.source_kind, payload.source_kind)
        title = payload.title or payload.source_title or f"{source_label}草稿（{period}）"
        sections = _normalize_sections(payload)
        gaps = _collect_handoff_gaps(
            payload,
            frozen_pool=frozen_pool,
            knowledge_originals=knowledge_originals,
            datahub_captures=datahub_captures,
        )
        md_parts = [f"# {title}"]
        if payload.summary:
            md_parts.append(f"\n## 执行摘要\n\n{payload.summary}")
        for sec in sections:
            md_parts.append(f"\n## {sec['heading']}\n\n{sec['text']}")

        return {
            "preview_id": f"prev_{uuid.uuid4().hex[:12]}",
            "persisted": False,
            "in_formal_report_list": False,
            "approved": False,
            "sent": False,
            "auto_delivery_triggered": False,
            "account_id": principal.principal_id,
            "title": title,
            "period": period,
            "workflow_id": payload.workflow_id,
            "sections": sections,
            "markdown_preview": "\n".join(md_parts).strip(),
            "provenance": {
                "source_kind": payload.source_kind,
                "source_run_id": payload.source_run_id,
                "source_version": payload.source_version,
                "source_snapshot_ref": payload.source_snapshot_ref,
                "source_route": _resolve_source_route(payload),
                "universe_version": payload.universe_version
                or (frozen_pool["snapshot_id"] if frozen_pool else ""),
                "frozen_pool_snapshot": frozen_pool,
                "knowledge_originals": knowledge_originals,
                "datahub_captures": datahub_captures,
                "other_evidence": other_evidence,
                "claim_versions": list(payload.claim_versions),
                "data_as_of": payload.data_as_of,
            },
            "has_gaps": bool(gaps),
            "gaps": gaps,
            "generated_at": time.time(),
        }


def intake_handoff_draft(
    manager,
    payload: DraftHandoffPayload,
    *,
    principal: PrincipalContext,
    header_request_id: str | None = None,
    source_checker: SourceAccessChecker | None = None,
    pool_checker: PoolSnapshotChecker | None = None,
) -> tuple[dict[str, Any], int]:
    """Persist a formal report draft with durable idempotency and strict authorization."""
    _verify_principal_match(principal, payload.expected_account_id)
    enforce_report_project_write_boundary(principal)
    _validate_citations_evidence_boundary(payload)
    knowledge_originals, datahub_captures, other_evidence = _validate_and_partition_evidence(
        payload.evidence_refs
    )
    frozen_pool = _verify_frozen_pool_snapshot(
        payload.frozen_pool_snapshot, principal=principal, pool_checker=pool_checker
    )

    body_req = payload.request_id.strip()
    hdr_req = (header_request_id or "").strip()
    if body_req and hdr_req and body_req != hdr_req:
        raise WorkflowError(
            "请求体 request_id 与请求头 Idempotency-Key 不一致",
            "handoff_request_id_mismatch",
            422,
        )
    effective_request_id = body_req or hdr_req
    if not effective_request_id:
        raise WorkflowError(
            "保存正式草稿必须提供 request_id 或 Idempotency-Key 以保证重试幂等",
            "handoff_request_id_required",
            422,
        )
    if len(effective_request_id) > 128:
        raise WorkflowError("request_id 长度不能超过 128 字符", "invalid_request_id", 422)

    # Always check current source authorization BEFORE reading any prior ledger entry
    verify_source_authorization(
        manager,
        principal=principal,
        source_kind=payload.source_kind,
        source_run_id=payload.source_run_id,
        source_version=payload.source_version,
        snapshot=frozen_pool,
        source_revoked=payload.source_revoked,
        source_owner_id=payload.source_owner_id,
        source_space_type=payload.source_space_type,
        source_allowed_principals=payload.source_allowed_principals,
        source_admin_access=payload.source_admin_access,
        verify_local_source=payload.verify_local_source,
        source_checker=source_checker,
    )

    fingerprint = _payload_fingerprint(payload)
    ledger_key = _account_request_key(principal.principal_id, effective_request_id)

    with _HANDOFF_LOCK, manager.catalog._exclusive():
        ledger = _load_ledger(manager, request_key=ledger_key, save_ledger_fn=_save_ledger)
        existing_entry = ledger["entries"].get(ledger_key)
        if isinstance(existing_entry, dict):
            if (
                existing_entry.get("source_kind") != payload.source_kind
                or existing_entry.get("source_run_id") != payload.source_run_id
                or existing_entry.get("payload_sha256") != fingerprint
            ):
                log.warning(
                    "report_handoff_idempotency_conflict",
                    account_id=principal.principal_id,
                    request_id=effective_request_id,
                )
                raise WorkflowError(
                    "同一 request_id 已用于不同来源或不同内容，请更换请求键或使用另存新草稿",
                    "handoff_idempotency_conflict",
                    409,
                )

            existing_run_id = str(existing_entry.get("run_id") or "")
            existing_row = manager.catalog.data["runs"].get(existing_run_id)
            if existing_row is None:
                raise WorkflowError(
                    "历史幂等记录指向的草稿已不存在，请使用新的 request_id 重新保存",
                    "handoff_draft_missing",
                    409,
                )

            with _authorized_handoff(
                manager, existing_row.get("source_handoff"), principal, source_checker, pool_checker
            ):
                # Re-verify current run read access even on idempotent replay
                if not _can_read_report(manager, existing_row, principal):
                    raise WorkflowError("当前账号无权访问已保存草稿", "handoff_access_denied", 403)

                log.info(
                    "report_handoff_draft_replayed",
                    run_id=existing_run_id,
                    workflow_id=existing_row["workflow_id"],
                    account_id=principal.principal_id,
                    request_id=effective_request_id,
                )
                return (
                    _format_handoff_response(
                        manager, existing_row, created=False, idempotent_replay=True
                    ),
                    200,
                )

        # Fresh formal draft creation
        base_period = payload.period or time.strftime("%Y-%m-%d")
        source_label = SOURCE_KIND_LABELS.get(payload.source_kind, payload.source_kind)
        title = payload.title or payload.source_title or f"{source_label}草稿（{base_period}）"
        sections = _normalize_sections(payload)
        raw_docx, citations = _build_handoff_docx_and_citations(
            payload, title=title, period=base_period, sections=sections
        )
        resolved_attachments = _resolve_handoff_attachments(manager, payload)
        attached_artifacts_meta = [
            {
                "filename": item["filename"],
                "kind": item["kind"],
                "title": item["title"],
                "source_rel_path": item["source_rel_path"],
                "size_bytes": item["size_bytes"],
                "sha256": item["sha256"],
            }
            for item in resolved_attachments
        ]

        created_new_workflow = False
        target_workflow: str | None = None
        previous_wf_snapshot: dict[str, Any] | None = None
        run_id: str | None = None

        if payload.workflow_id:
            verify_workflow_write_access(manager, payload.workflow_id, principal=principal)
            target_workflow = payload.workflow_id
            previous_wf_snapshot = copy.deepcopy(manager.catalog._row(target_workflow))

        previous_runs = set(manager.catalog.data["runs"])
        try:
            if target_workflow is None:
                target_workflow = editor._ensure_project(
                    manager,
                    workflow_id=None,
                    title=title,
                    delivery_formats=["docx"],
                    instructions=payload.summary or title,
                )
                created_new_workflow = True
                _initialize_workflow_policy(
                    manager,
                    target_workflow,
                    owner_id=principal.principal_id,
                    space_type=payload.space_type,
                )

            resolved_period = _unique_period_label(manager, target_workflow, base_period)
            dispatched = manager.harness.create_dispatched_run(
                target_workflow,
                trigger="handoff",
                handoff_pending=ledger_key,
                period_label=resolved_period,
            )
            run_id = dispatched["run"]["id"]
            row = manager.catalog.data["runs"][run_id]
            now = time.time()
            gaps = _collect_handoff_gaps(
                payload,
                frozen_pool=frozen_pool,
                knowledge_originals=knowledge_originals,
                datahub_captures=datahub_captures,
            )
            handoff_meta = {
                "draft_id": run_id,
                "workflow_id": target_workflow,
                "account_id": principal.principal_id,
                "space_type": payload.space_type,
                "request_id": effective_request_id,
                "save_as_new": payload.save_as_new,
                "source_kind": payload.source_kind,
                "source_run_id": payload.source_run_id,
                "source_version": payload.source_version,
                "source_snapshot_ref": payload.source_snapshot_ref,
                "source_title": payload.source_title or title,
                "source_route": _resolve_source_route(payload),
                "title": title,
                "editor_url": f"#/reports?run={run_id}&workflow={target_workflow}",
                "studio_url": f"#/reports/{target_workflow}?tab=production&view=edit&run={run_id}",
                "attached_artifacts": attached_artifacts_meta,
                "universe_version": payload.universe_version
                or (frozen_pool["snapshot_id"] if frozen_pool else ""),
                "frozen_pool_snapshot": frozen_pool,
                "knowledge_originals": knowledge_originals,
                "datahub_captures": datahub_captures,
                "other_evidence": other_evidence,
                "has_gaps": bool(gaps),
                "gaps": gaps,
                "claim_versions": list(payload.claim_versions),
                "data_as_of": payload.data_as_of,
                "payload_sha256": fingerprint,
                "created_at": now,
            }
            row["editor"] = {
                "source": None,
                "versions": {},
                "reviews": [],
                "creation": {
                    "mode": "handoff",
                    "source_kind": payload.source_kind,
                    "source_run_id": payload.source_run_id,
                    "request_id": effective_request_id,
                },
            }
            row.pop("handoff_pending", None)
            row["source_handoff"] = handoff_meta
            row["source_citations"] = citations

            with _authorized_handoff(
                manager, handoff_meta, principal, source_checker, pool_checker
            ):
                editor._save(manager, row, "report.docx", raw_docx, "handoff")
                for att_item in resolved_attachments:
                    if att_item["kind"] == "excel" or Path(att_item["filename"]).suffix.lower() in {
                        ".docx",
                        ".xlsx",
                        ".pptx",
                    }:
                        editor._save(
                            manager,
                            row,
                            att_item["filename"],
                            att_item["bytes"],
                            "handoff",
                        )
                    else:
                        manager.harness.ingest_artifact(
                            run_id,
                            filename=att_item["filename"],
                            content_bytes=att_item["bytes"],
                            source_label="handoff",
                            editor_write=True,
                        )
                # Enforce explicit non-approved, non-delivered draft invariants
                row.update(
                    status="editing",
                    quality_status="pending",
                    finalization_status="pending",
                    delivery_status="pending",
                    review_notes="",
                    reviewed_at=None,
                    updated_at=now,
                )
                manager.catalog._save()

                ledger["entries"][ledger_key] = {
                    "ledger_key": ledger_key,
                    "account_id": principal.principal_id,
                    "request_id": effective_request_id,
                    "source_kind": payload.source_kind,
                    "source_run_id": payload.source_run_id,
                    "source_version": payload.source_version,
                    "workflow_id": target_workflow,
                    "run_id": run_id,
                    "save_as_new": payload.save_as_new,
                    "payload_sha256": fingerprint,
                    "created_at": now,
                }
                _save_ledger(manager, ledger)
        except Exception:
            if run_id is None and target_workflow is not None:
                # Dispatch writes its row before it can build and persist the brief.
                fresh = set(manager.catalog.data["runs"]) - previous_runs
                run_id = next(
                    (
                        rid
                        for rid in fresh
                        if manager.catalog.data["runs"][rid]["workflow_id"] == target_workflow
                    ),
                    None,
                )
            if run_id is not None:
                with suppress(Exception):
                    manager.catalog.data["runs"].pop(run_id, None)
            if target_workflow is not None:
                with suppress(Exception):
                    if created_new_workflow:
                        manager.catalog.data["workflows"].pop(target_workflow, None)
                    elif previous_wf_snapshot is not None:
                        manager.catalog.data["workflows"][target_workflow] = previous_wf_snapshot
            with suppress(Exception):
                manager.catalog._save()
            if run_id is not None:
                with suppress(Exception):
                    manager._remove_tree_safe(
                        manager.catalog.root / "runs" / run_id, manager.catalog.root / "runs"
                    )
            if created_new_workflow and target_workflow is not None:
                with suppress(Exception):
                    manager._remove_tree_safe(
                        manager.catalog.root / target_workflow, manager.catalog.root
                    )
                with suppress(Exception):
                    _remove_workflow_policy_best_effort(manager, target_workflow)
            log.exception(
                "report_handoff_draft_create_failed",
                workflow_id=target_workflow or "",
                source_kind=payload.source_kind,
                source_run_id=payload.source_run_id,
            )
            raise

        log.info(
            "report_handoff_draft_created",
            run_id=run_id,
            workflow_id=target_workflow,
            account_id=principal.principal_id,
            source_kind=payload.source_kind,
            source_run_id=payload.source_run_id,
            request_id=effective_request_id,
            save_as_new=payload.save_as_new,
        )
        return (
            _format_handoff_response(manager, row, created=True, idempotent_replay=False),
            201,
        )


def lookup_handoff_drafts(
    manager,
    *,
    principal: PrincipalContext,
    request_id: str | None = None,
    source_kind: str | None = None,
    source_run_id: str | None = None,
    limit: int = 20,
    source_checker: SourceAccessChecker | None = None,
    pool_checker: PoolSnapshotChecker | None = None,
) -> dict[str, Any]:
    """Recover saved drafts by request_id or source_run_id for the authenticated account."""
    clean_req = (request_id or "").strip()
    clean_kind = (source_kind or "").strip()
    clean_source = (source_run_id or "").strip()
    bounded_limit = max(1, min(int(limit), 100))

    matched_items: list[dict[str, Any]] = []
    with _HANDOFF_LOCK, manager.catalog._exclusive():
        pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
        local_source_index: dict[str, dict[str, dict[str, Any]] | object] = {}
        if clean_kind and clean_source and clean_kind != "experiment":
            local_source_index.update(_build_local_source_index(manager, {clean_kind}))
            verify_source_authorization(
                manager,
                principal=principal,
                source_kind=clean_kind,
                source_run_id=clean_source,
                source_checker=source_checker,
                local_source_index=local_source_index,
            )

        ledger = _load_ledger(manager, save_ledger_fn=_save_ledger)
        entries = list(ledger["entries"].values())
        entries.sort(key=lambda item: float(item.get("created_at") or 0.0), reverse=True)

        if clean_req:
            key = _account_request_key(principal.principal_id, clean_req)
            entry = ledger["entries"].get(key)
            candidates = [entry] if isinstance(entry, dict) else []
        else:
            candidates = [
                entry
                for entry in entries
                if isinstance(entry, dict)
                and entry.get("account_id") == principal.principal_id
                and (not clean_kind or entry.get("source_kind") == clean_kind)
                and (not clean_source or entry.get("source_run_id") == clean_source)
            ]

        # Batch-load remaining local source indices once per kind across all candidates (eliminates N+1 scans)
        missing_kinds = {
            str(entry.get("source_kind") or "")
            for entry in candidates
            if str(entry.get("source_kind") or "")
            and str(entry.get("source_kind") or "") not in local_source_index
        }
        if missing_kinds:
            local_source_index.update(_build_local_source_index(manager, missing_kinds))

        # Hold one lock across the entire list so earlier rows cannot stale while later ones wait.
        has_experiment = any(entry.get("source_kind") == "experiment" for entry in candidates)
        with _experiment_guard(source_checker, has_experiment):
            if has_experiment:
                pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
            for entry in candidates:
                run_id = str(entry.get("run_id") or "")
                row = manager.catalog.data["runs"].get(run_id)
                if row is None:
                    continue

                # Always re-verify current source & frozen-pool authorization before projecting
                try:
                    verify_source_authorization(
                        manager,
                        principal=principal,
                        source_kind=str(entry.get("source_kind") or ""),
                        source_run_id=str(entry.get("source_run_id") or ""),
                        source_version=str(entry.get("source_version") or ""),
                        snapshot=(row.get("source_handoff") or {}).get("frozen_pool_snapshot"),
                        source_checker=source_checker,
                        local_source_index=local_source_index,
                    )
                    _verify_stored_pool_snapshot(
                        row.get("source_handoff"),
                        principal=principal,
                        pool_checker=pool_checker,
                    )
                except WorkflowError:
                    if clean_req:
                        raise
                    continue

                if not _can_read_report(manager, row, principal):
                    if clean_req:
                        raise WorkflowError("当前账号无权查看该草稿", "handoff_access_denied", 403)
                    continue

                matched_items.append(
                    _format_handoff_response(manager, row, created=False, idempotent_replay=True)
                )
                if len(matched_items) >= bounded_limit:
                    break

            return {
                "account_id": principal.principal_id,
                "found": bool(matched_items),
                "count": len(matched_items),
                "items": matched_items,
            }


def get_run_handoff(
    manager,
    run_id: str,
    *,
    principal: PrincipalContext,
    source_checker: SourceAccessChecker | None = None,
    pool_checker: PoolSnapshotChecker | None = None,
) -> dict[str, Any]:
    """Return bidirectional source provenance for a report run after verifying caller ACL."""
    with manager.catalog._exclusive():
        row = manager.catalog.data["runs"].get(run_id)
        if row is None:
            raise WorkflowError("报告期次不存在", "run_not_found", 404)

        handoff = row.get("source_handoff")
        is_experiment = isinstance(handoff, dict) and handoff.get("source_kind") == "experiment"
        with _experiment_guard(source_checker, is_experiment):
            pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
            if not _can_read_report(manager, row, principal):
                raise WorkflowError("当前账号无权查看该报告来源与内容", "report_access_denied", 403)

            if row.get("trigger") == "handoff" and not handoff:
                raise WorkflowError("报告交接尚未完成", "report_access_denied", 403)
            if isinstance(handoff, dict):
                verify_source_authorization(
                    manager,
                    principal=principal,
                    source_kind=str(handoff.get("source_kind") or ""),
                    source_run_id=str(handoff.get("source_run_id") or ""),
                    source_version=str(handoff.get("source_version") or ""),
                    snapshot=handoff.get("frozen_pool_snapshot"),
                    source_checker=source_checker,
                )
                _verify_stored_pool_snapshot(
                    handoff,
                    principal=principal,
                    pool_checker=pool_checker,
                )

            public = manager.runtime.public_run(row)
            final_status = str(public.get("finalization_status") or "pending")
            delivery_status = str(public.get("delivery_status") or "pending")
            return {
                "run_id": run_id,
                "draft_id": run_id,
                "workflow_id": str(row["workflow_id"]),
                "status": str(public.get("status") or ""),
                "finalization_status": final_status,
                "delivery_status": delivery_status,
                "approved": final_status == "finalized",
                "sent": delivery_status in {"delivered", "sent"},
                "editor_url": f"#/reports?run={run_id}&workflow={row['workflow_id']}",
                "studio_url": f"#/reports/{row['workflow_id']}?tab=production&view=edit&run={run_id}",
                "attached_artifacts": list(
                    (handoff.get("attached_artifacts") or []) if isinstance(handoff, dict) else []
                ),
                "source_handoff": copy.deepcopy(handoff) if isinstance(handoff, dict) else None,
                "citations_count": len(row.get("source_citations") or []),
            }


# --- FastAPI route handlers ---


def preview_handoff_route(body: DraftHandoffPayload, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    principal = resolve_request_principal(request)
    enforce_report_project_write_boundary(principal)
    return preview_handoff_draft(
        manager,
        body,
        principal=principal,
        source_checker=_source_checker_from_request(request),
        pool_checker=_pool_snapshot_checker_from_request(request),
    )


def intake_handoff_route(
    body: DraftHandoffPayload,
    request: Request,
    idempotency_key: str | None = None,
) -> JSONResponse:
    require_explicit_user_action(request)
    manager = _manager(request)
    principal = resolve_request_principal(request)
    enforce_report_project_write_boundary(principal)
    payload, status_code = intake_handoff_draft(
        manager,
        body,
        principal=principal,
        header_request_id=idempotency_key,
        source_checker=_source_checker_from_request(request),
        pool_checker=_pool_snapshot_checker_from_request(request),
    )
    return JSONResponse(content=payload, status_code=status_code)


def lookup_handoff_route(
    request: Request,
    *,
    request_id: str | None = None,
    source_kind: str | None = None,
    source_run_id: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    manager = _manager(request)
    principal = resolve_request_principal(request)
    enforce_report_project_write_boundary(principal)
    return lookup_handoff_drafts(
        manager,
        principal=principal,
        request_id=request_id,
        source_kind=source_kind,
        source_run_id=source_run_id,
        limit=limit,
        source_checker=_source_checker_from_request(request),
        pool_checker=_pool_snapshot_checker_from_request(request),
    )


def get_run_handoff_route(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    principal = resolve_request_principal(request)
    enforce_report_project_write_boundary(principal)
    return get_run_handoff(
        manager,
        run_id,
        principal=principal,
        source_checker=_source_checker_from_request(request),
        pool_checker=_pool_snapshot_checker_from_request(request),
    )
