"""External Harness Agent control-plane coordinator for fixed report workflows.

RWB manages specifications, schedules, run tracking, artifact storage, and review/finalization.
Execution is delegated exclusively to external Harness Agents (via Inbound MCP, Webhook, or brief copy).
"""

from __future__ import annotations

from contextlib import suppress
from datetime import datetime
from pathlib import Path
from typing import Any

import yaml

from core.observability import get_logger

from .external_harness_parts.artifacts_review import (
    artifact_file_impl,
    ingest_artifact_encoded_impl,
    ingest_artifact_impl,
    review_run_impl,
    verify_external_finalization_impl,
)
from .external_harness_parts.blueprint import extract_blueprint_impl
from .external_harness_parts.briefing import (
    build_brief_impl,
    list_workflows_impl,
    schedule_due_info_impl,
)
from .external_harness_parts.constants import (
    _CHART_TYPE_LABELS,
    _PROVIDER_CHANNEL_LABELS,
    ALLOWED_ARTIFACT_EXTENSIONS,
    FORMAT_ALIASES,
    INLINE_PREVIEW_EXTENSIONS,
    MAX_ARTIFACT_BYTES,
    MAX_TEXT_TEMPLATE_EXCERPT,
    MAX_TOTAL_TEMPLATE_EXCERPT,
    OPEN_HARNESS_STATUSES,
    SHANGHAI,
    VALID_STEP_STATUSES,
    _atomic_write,
    _BlockPayload,
    _canonical_format,
    _config_dict,
    _normalize_step_channels,
    _safe_filename,
    _sanitize_custom_steps,
    _sha256_bytes,
    _summarize_cell_groups,
    _validate_webhook_url,
    _zone,
    compute_next_run,
    default_period_label,
)
from .external_harness_parts.lifecycle import (
    advance_schedule_window_locked,
    check_claim,
    claim_run_impl,
    create_dispatched_run_impl,
    dispatch_with_webhook_impl,
    quick_create_workflow_impl,
    update_run_status_impl,
)
from .models import ReportWorkflowManifest, WorkflowError

log = get_logger(__name__)

__all__ = [
    "ALLOWED_ARTIFACT_EXTENSIONS",
    "FORMAT_ALIASES",
    "INLINE_PREVIEW_EXTENSIONS",
    "MAX_ARTIFACT_BYTES",
    "MAX_TEXT_TEMPLATE_EXCERPT",
    "MAX_TOTAL_TEMPLATE_EXCERPT",
    "OPEN_HARNESS_STATUSES",
    "SHANGHAI",
    "VALID_STEP_STATUSES",
    "_CHART_TYPE_LABELS",
    "_PROVIDER_CHANNEL_LABELS",
    "ExternalHarnessCoordinator",
    "_BlockPayload",
    "_atomic_write",
    "_canonical_format",
    "_config_dict",
    "_normalize_step_channels",
    "_safe_filename",
    "_sanitize_custom_steps",
    "_sha256_bytes",
    "_summarize_cell_groups",
    "_validate_webhook_url",
    "_zone",
    "compute_next_run",
    "default_period_label",
]


class ExternalHarnessCoordinator:
    """Coordinate fixed report dispatches, MCP pull/claim, artifact ingestion, and review."""

    def __init__(self, service, catalog, runtime) -> None:
        self.service = service
        self.catalog = catalog
        self.runtime = runtime

    def _effective_manifest(
        self, workflow_id: str, version: int | None = None
    ) -> tuple[int, ReportWorkflowManifest]:
        row = self.catalog._row(workflow_id)
        selected = version if version is not None else row.get("current_version")
        if selected is not None:
            return int(selected), self.catalog.manifest(workflow_id, int(selected))
        manifest = ReportWorkflowManifest.model_validate(row["draft_manifest"])
        return 0, manifest

    @staticmethod
    def _read_yaml_safe(path: Path) -> dict[str, Any]:
        if not path.is_file() or path.is_symlink():
            return {}
        try:
            if path.stat().st_size > 512 * 1024:
                return {}
            loaded = yaml.safe_load(path.read_text(encoding="utf-8", errors="replace"))
            return loaded if isinstance(loaded, dict) else {}
        except (OSError, yaml.YAMLError):
            return {}

    def _package_dir(self, workflow_id: str, version: int | None) -> Path | None:
        with suppress(WorkflowError):
            if version and version > 0:
                return self.catalog._version_path(workflow_id, int(version))
            return self.catalog._draft(workflow_id)
        return None

    def extract_blueprint(
        self,
        workflow_id: str,
        *,
        version: int | None = None,
        manifest: ReportWorkflowManifest | None = None,
    ) -> dict[str, Any]:
        return extract_blueprint_impl(self, workflow_id, version=version, manifest=manifest)

    def _schedule_due_info(
        self, workflow_id: str, row: dict[str, Any], now: datetime
    ) -> tuple[bool, str | None, list[dict[str, Any]]]:
        return schedule_due_info_impl(self, workflow_id, row, now)

    def list_workflows(
        self,
        *,
        due_only: bool = False,
        include_drafts: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        return list_workflows_impl(
            self,
            due_only=due_only,
            include_drafts=include_drafts,
            now=now,
        )

    def build_brief(
        self,
        workflow_id: str,
        *,
        version: int | None = None,
        run_id: str | None = None,
        period_label: str | None = None,
        revision_notes: str | None = None,
        include_templates: bool = True,
    ) -> dict[str, Any]:
        return build_brief_impl(
            self,
            workflow_id,
            version=version,
            run_id=run_id,
            period_label=period_label,
            revision_notes=revision_notes,
            include_templates=include_templates,
        )

    def _advance_schedule_window_locked(self, row: dict[str, Any], now: datetime) -> None:
        advance_schedule_window_locked(row, now)

    def create_dispatched_run(
        self,
        workflow_id: str,
        *,
        grant_id: str | None = None,
        trigger: str = "manual",
        handoff_pending: str | None = None,
        period_label: str = "",
        agent_name: str = "",
        revision_of: str | None = None,
        revision_notes: str = "",
        auto_claim: bool = False,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        return create_dispatched_run_impl(
            self,
            workflow_id,
            grant_id=grant_id,
            trigger=trigger,
            handoff_pending=handoff_pending,
            period_label=period_label,
            agent_name=agent_name,
            revision_of=revision_of,
            revision_notes=revision_notes,
            auto_claim=auto_claim,
            now=now,
            atomic_write=_atomic_write,
        )

    async def dispatch_with_webhook(
        self,
        workflow_id: str,
        *,
        trigger: str = "manual",
        period_label: str = "",
        agent_name: str = "",
        revision_of: str | None = None,
        revision_notes: str = "",
        webhook_url: str | None = None,
        now: datetime | None = None,
    ) -> dict[str, Any]:
        return await dispatch_with_webhook_impl(
            self,
            workflow_id,
            trigger=trigger,
            period_label=period_label,
            agent_name=agent_name,
            revision_of=revision_of,
            revision_notes=revision_notes,
            webhook_url=webhook_url,
            now=now,
        )

    @staticmethod
    def _check_claim(row: dict[str, Any], grant_id: str | None, *, claiming: bool = False) -> None:
        check_claim(row, grant_id, claiming=claiming)

    def claim_run(
        self,
        workflow_id: str,
        *,
        grant_id: str | None = None,
        run_id: str | None = None,
        agent_name: str = "codex",
        period_label: str = "",
        now: datetime | None = None,
    ) -> dict[str, Any]:
        return claim_run_impl(
            self,
            workflow_id,
            grant_id=grant_id,
            run_id=run_id,
            agent_name=agent_name,
            period_label=period_label,
            now=now,
        )

    def update_run_status(
        self,
        run_id: str,
        *,
        grant_id: str | None = None,
        status: str | None = None,
        summary: str | None = None,
        data_status: str | None = None,
        quality_status: str | None = None,
        missing: list[str] | None = None,
        evidence: list[dict[str, Any]] | None = None,
        step_updates: list[dict[str, Any]] | None = None,
        failure_code: str | None = None,
        agent_name: str | None = None,
    ) -> dict[str, Any]:
        return update_run_status_impl(
            self,
            run_id,
            grant_id=grant_id,
            status=status,
            summary=summary,
            data_status=data_status,
            quality_status=quality_status,
            missing=missing,
            evidence=evidence,
            step_updates=step_updates,
            failure_code=failure_code,
            agent_name=agent_name,
        )

    def ingest_artifact(
        self,
        run_id: str,
        *,
        grant_id: str | None = None,
        submission_id: str | None = None,
        filename: str,
        content_bytes: bytes,
        format_hint: str | None = None,
        append: bool = False,
        mark_ready_for_review: bool = False,
        source_label: str = "external_harness",
        editor_write: bool = False,
    ) -> dict[str, Any]:
        return ingest_artifact_impl(
            self,
            run_id,
            grant_id=grant_id,
            submission_id=submission_id,
            filename=filename,
            content_bytes=content_bytes,
            format_hint=format_hint,
            append=append,
            mark_ready_for_review=mark_ready_for_review,
            source_label=source_label,
            editor_write=editor_write,
            atomic_write=_atomic_write,
        )

    def ingest_artifact_encoded(
        self,
        run_id: str,
        *,
        grant_id: str | None = None,
        submission_id: str | None = None,
        filename: str,
        content: str,
        encoding: str = "utf-8",
        format_hint: str | None = None,
        append: bool = False,
        mark_ready_for_review: bool = False,
        source_label: str = "mcp_harness",
    ) -> dict[str, Any]:
        return ingest_artifact_encoded_impl(
            self,
            run_id,
            grant_id=grant_id,
            submission_id=submission_id,
            filename=filename,
            content=content,
            encoding=encoding,
            format_hint=format_hint,
            append=append,
            mark_ready_for_review=mark_ready_for_review,
            source_label=source_label,
        )

    def artifact_file(self, run_id: str, filename: str) -> tuple[Path, str]:
        return artifact_file_impl(self, run_id, filename)

    def verify_external_finalization(self, row: dict[str, Any]) -> bool:
        return verify_external_finalization_impl(self, row)

    def review_run(
        self,
        run_id: str,
        *,
        decision: str,
        notes: str = "",
        redispatch: bool = False,
        expected_updated_at: float | None = None,
    ) -> dict[str, Any]:
        return review_run_impl(
            self,
            run_id,
            decision=decision,
            notes=notes,
            redispatch=redispatch,
            expected_updated_at=expected_updated_at,
        )

    def quick_create_workflow(
        self,
        *,
        workflow_id: str,
        name: str,
        description: str = "",
        institute_group: str = "",
        skill_ids: list[str] | None = None,
        datahub_tools: list[str] | None = None,
        instructions: str = "",
        blocks: list[dict[str, Any]] | None = None,
        steps: list[dict[str, Any]] | None = None,
        delivery_formats: list[str] | None = None,
        schedule: dict[str, Any] | None = None,
        publish: bool = True,
        manager=None,
    ) -> dict[str, Any]:
        return quick_create_workflow_impl(
            self,
            workflow_id=workflow_id,
            name=name,
            description=description,
            institute_group=institute_group,
            skill_ids=skill_ids,
            datahub_tools=datahub_tools,
            instructions=instructions,
            blocks=blocks,
            steps=steps,
            delivery_formats=delivery_formats,
            schedule=schedule,
            publish=publish,
            manager=manager,
        )
