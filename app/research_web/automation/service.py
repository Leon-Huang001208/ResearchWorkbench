"""Persistent Automation orchestration over the existing native Claw runtime."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from threading import RLock
from typing import Any
from uuid import uuid4

from core.observability import get_logger
from research_workbench_entrypoint.resident.admission import (
    MaintenanceBusy,
    admission,
    research_admission,
)

from ..datahub.readiness import ReadinessReader, query_readiness
from ..maintenance import task_admission
from ..market_store import DatasetIdentity, MarketStoreCancelled, StoreScope
from ..store import StoreError
from . import handoff
from .attempt_history import history_kind, resumable, summarize_delivery
from .models import AutomationCreate, AutomationError, AutomationUpdate
from .readiness import check_readiness
from .schedule import next_occurrence
from .service_parts import (
    ACTIVE_RESEARCH,
    DeliveryMixin,
    ExecutionMixin,
    MigrationMixin,
    SchedulingMixin,
    _canonical_sha,
    _CorrectionBlocked,
    _definition_transaction,
    _id_digest,
    _is_research_bot,
    _require_automation_family,
    automation_feature_enabled,
)

log = get_logger(__name__)

__all__ = [
    "ACTIVE_RESEARCH",
    "AutomationCreate",
    "AutomationError",
    "AutomationService",
    "AutomationUpdate",
    "DatasetIdentity",
    "MaintenanceBusy",
    "MarketStoreCancelled",
    "ReadinessReader",
    "ScheduledReader",
    "StoreError",
    "StoreScope",
    "_CorrectionBlocked",
    "_canonical_sha",
    "_definition_transaction",
    "_id_digest",
    "_is_research_bot",
    "_market_store_checkpoint",
    "_require_automation_family",
    "admission",
    "automation_feature_enabled",
    "check_readiness",
    "handoff",
    "history_kind",
    "log",
    "next_occurrence",
    "query_readiness",
    "resumable",
    "summarize_delivery",
]


def _market_store_checkpoint() -> None:
    from ..market_store.operation import checkpoint

    checkpoint()


@dataclass(frozen=True)
class ScheduledReader:
    """Authenticated Host inputs for DataHub's single-period reader, never JSON."""

    actor: str
    scope: StoreScope
    dataset: DatasetIdentity
    reader: ReadinessReader


class AutomationService(SchedulingMixin, DeliveryMixin, ExecutionMixin, MigrationMixin):
    """Keep Automation/Run JSON as the fact source and schedule only next fires."""

    def __init__(
        self,
        store,
        *,
        research=None,
        target_resolver=None,
        executor=None,
        dispatcher=None,
        channel_store=None,
        scheduler=None,
        eligibility=None,
        handoff_authority=None,
        resume_executor=None,
        readiness_provider=None,
        delivery_lookup=None,
        attempts_dispatcher=None,
        correction_window=None,
        require_report_window=False,
        now=None,
        sleep=asyncio.sleep,
    ) -> None:
        self.store = store
        self.research = research
        self.target_resolver = target_resolver or self._resolve_target
        self.executor = executor or self._execute_native
        self.dispatcher = dispatcher
        self.attempts_dispatcher = attempts_dispatcher
        self.delivery_retries: set[str] = set()
        self.channel_store = channel_store
        self.channels = channel_store
        self.scheduler = scheduler
        self.eligibility = eligibility
        self.handoff_authority = handoff_authority
        self.resume_executor = resume_executor
        self.readiness_provider = readiness_provider
        self.delivery_lookup = delivery_lookup
        self.correction_window = correction_window
        self.require_report_window = require_report_window
        self.collection_tick = None
        self.collection_enabled = None
        self.now = now or (lambda: datetime.now(UTC))
        self.sleep = sleep
        self.tasks: dict[str, asyncio.Task] = {}
        self.lock = asyncio.Lock()
        self.definition_lock = RLock()
        self.store.data.setdefault("automations", {})
        self.store.data.setdefault("automation_runs", {})
        self.store.data.setdefault("delivery_channels", {})

    def _eligible(self, automation: dict) -> bool:
        """An optional tenant restriction cannot grant general Automation access."""
        if self.eligibility is None:
            return True
        try:
            return self.eligibility(automation) is True
        except Exception as exc:  # noqa: BLE001 - a scope probe always fails closed.
            log.warning("automation_scope_check_failed", error_type=type(exc).__name__)
            return False

    def _require_eligible(self, automation: dict) -> None:
        if not self._eligible(automation):
            raise AutomationError("该任务不在当前受限调度范围", "automation_scope_denied", 403)

    def _row(self, automation_id: str) -> dict:
        try:
            return self.store.data["automations"][automation_id]
        except KeyError as exc:
            raise AutomationError("Automation 不存在", "automation_not_found", 404) from exc

    def _run_row(self, run_id: str) -> dict:
        try:
            return self.store.data["automation_runs"][run_id]
        except KeyError as exc:
            raise AutomationError("Automation Run 不存在", "automation_run_not_found", 404) from exc

    def _notify_research(self) -> None:
        notify = getattr(self.research, "notify", None)
        if callable(notify):
            try:
                notify()
            except Exception as exc:  # noqa: BLE001 - an observer cannot alter committed Run facts.
                log.warning("automation_projection_notify_failed", error_type=type(exc).__name__)

    @_definition_transaction
    def _persist_native_reference(self, run_id: str, **references: str | None) -> None:
        """Persist known references before any further native submission or wait."""
        row = self._run_row(run_id)
        before = copy.deepcopy(row)
        required = "report_run_id" if "report_run_id" in references else "session_id"
        if not isinstance(references.get(required), str) or not references[required]:
            raise AutomationError("缺少可信原生运行关联", "automation_reference_invalid", 409)
        for key, value in references.items():
            if key not in {"session_id", "report_run_id"} or (
                value is not None and not isinstance(value, str)
            ):
                raise AutomationError("原生运行关联无效", "automation_reference_invalid", 409)
            if value is not None and (not value or (row.get(key) and row[key] != value)):
                raise AutomationError("原生运行关联冲突", "automation_reference_conflict", 409)
        for key, value in references.items():
            if value is not None:
                row[key] = value
        row["updated_at"] = time.time()
        try:
            self.store.save()
        except Exception as exc:  # Do not submit after a failed checkpoint.
            row.clear()
            row.update(before)
            log.error("automation_reference_persistence_failed", error_type=type(exc).__name__)
            raise AutomationError(
                "原生运行关联保存失败；未继续提交研究",
                "automation_reference_persistence_failed",
                503,
            ) from exc
        log.info("automation_native_reference_saved", run_id_digest=_id_digest(run_id))
        self._notify_research()

    async def _checkpoint_report_reference(
        self, run_id: str, report: dict, *, newly_created: bool = False
    ) -> None:
        target = self._row(self._run_row(run_id)["automation_id"])["target"]
        if (
            target["kind"] != "report_workflow"
            or report.get("workflow_id") != target["id"]
            or type(report.get("version")) is not int
            or report["version"] != target["version"]
        ):
            raise AutomationError(
                "报告运行关联不属于锁定任务", "automation_reference_conflict", 409
            )
        try:
            self._persist_native_reference(
                run_id, report_run_id=report.get("id"), session_id=report.get("session_id")
            )
        except AutomationError as error:
            if (
                newly_created
                and error.code == "automation_reference_persistence_failed"
                and report.get("status")
                in {"queued", "preparing_data", "running", "blocked_approval", "validating"}
            ):
                try:
                    await self.research.report_workflows.runtime.cancel(report["id"])
                except Exception as exc:  # noqa: BLE001 - only this newly associated run.
                    log.error(
                        "automation_uncheckpointed_report_stop_failed",
                        error_type=type(exc).__name__,
                    )
            raise

    @staticmethod
    def _public(value: dict) -> dict:
        return copy.deepcopy(value)

    @_definition_transaction
    def list(self, *, research_bot: bool = False) -> dict:
        rows = sorted(
            (
                row
                for row in self.store.data["automations"].values()
                if _is_research_bot(row) == research_bot
            ),
            key=lambda item: (item["name"].casefold(), item["id"]),
        )
        return {"items": [self._public(row) for row in rows]}

    @_definition_transaction
    def get(self, automation_id: str, *, research_bot: bool = False) -> dict:
        row = self._row(automation_id)
        _require_automation_family(row, research_bot)
        return self._public(row)

    @_definition_transaction
    def list_runs(self, *, automation_id: str | None = None) -> dict:
        rows = [
            row
            for row in self.store.data["automation_runs"].values()
            if (automation_id is None or row["automation_id"] == automation_id)
            and not _is_research_bot(row.get("definition_snapshot") or {})
        ]
        rows.sort(key=lambda item: item["created_at"], reverse=True)
        return {"items": [self._public(row) for row in rows]}

    @_definition_transaction
    def create(
        self,
        body: AutomationCreate,
        *,
        creation_key: str | None = None,
        before_save=None,
        research_bot: bool = False,
        readiness_wait_minutes: int | None = None,
    ) -> dict:
        self._require_definition_family(body, research_bot)
        definition = body.model_dump(mode="json")
        if readiness_wait_minutes is not None:
            if (
                research_bot
                or type(readiness_wait_minutes) is not int
                or not 1 <= readiness_wait_minutes <= 1440
            ):
                raise AutomationError("数据等待窗口无效", "invalid_readiness_window")
            definition["readiness_wait_minutes"] = readiness_wait_minutes
        creation_sha = _canonical_sha(definition)
        automation_id = (
            "automation-" + hashlib.sha256(creation_key.encode()).hexdigest()
            if creation_key is not None
            else f"automation-{uuid4().hex}"
        )
        existing = self.store.data["automations"].get(automation_id)
        if automation_id in self.store.data.get("automation_tombstones", {}):
            raise AutomationError("原日程已删除，不能重放创建确认", "draft_automation_deleted", 409)
        if existing is not None:
            if existing.get("creation_sha256") != creation_sha:
                raise AutomationError(
                    "确认内容与已保存任务不一致", "draft_confirmation_conflict", 409
                )
            return self._public(existing)
        resolved = self.resolve_definition(body, research_bot=research_bot)
        if resolved["version"] != body.target_version or (
            body.target_sha256 is not None and resolved["sha256"] != body.target_sha256
        ):
            raise AutomationError("目标版本或内容哈希已变化", "target_version_conflict", 409)
        for tool in body.mcp_tools:
            if tool.risk_tier != "read_only" or not tool.allow_unattended:
                raise AutomationError(
                    "无人值守任务只允许显式批准自动运行的只读 MCP Tool",
                    "mcp_unattended_denied",
                    409,
                )
        self._validate_delivery(body.delivery.model_dump(mode="json"))
        payload = body.model_dump(mode="json")
        row: dict[str, Any] = {
            "id": automation_id,
            "name": payload["name"],
            "target": {
                "kind": payload["target_kind"],
                "id": payload["target_id"],
                "version": payload["target_version"],
                "sha256": resolved["sha256"],
            },
            "input_template": payload["input_template"],
            "workspace_id": payload["workspace_id"],
            "output_formats": payload["output_formats"],
            "mcp_tools": payload["mcp_tools"],
            "schedule": payload["schedule"],
            "delivery": payload["delivery"],
            "enabled": False,
            "next_run_at": None,
            "last_run_id": None,
            "created_at": time.time(),
            "updated_at": time.time(),
            "definition_version": 1,
        }
        if readiness_wait_minutes is not None:
            row["readiness_wait_minutes"] = readiness_wait_minutes
        if payload["research_task"] is not None:
            row["research_task"] = payload["research_task"]
            if hasattr(self.research, "model_profile_identity"):
                row["model_profile_id"] = self.research.model_profile_identity(
                    payload["research_task"]["model_provider"]
                )
        row["definition_revisions"] = [self._definition_snapshot(row)]
        if creation_key is not None:
            row["creation_sha256"] = creation_sha
        self.store.data["automations"][automation_id] = row
        rollback = None
        try:
            if before_save is not None:
                rollback = before_save(self._public(row))
            self.store.save()
        except Exception:
            self.store.data["automations"].pop(automation_id, None)
            if rollback is not None:
                rollback()
            log.error("automation_create_failed")
            raise
        log.info(
            "automation_created",
            automation_id_digest=_id_digest(automation_id),
            status="disabled",
        )
        return self._public(row)

    @staticmethod
    def _definition_snapshot(row: dict) -> dict:
        return copy.deepcopy(
            {
                key: row[key]
                for key in (
                    "id",
                    "name",
                    "target",
                    "input_template",
                    "workspace_id",
                    "output_formats",
                    "mcp_tools",
                    "schedule",
                    "delivery",
                    "research_task",
                    "model_profile_id",
                    "readiness_wait_minutes",
                    "definition_version",
                )
                if key in row
            }
        )

    @staticmethod
    def _require_definition_family(body: AutomationCreate | AutomationUpdate, research_bot: bool):
        has_bot = body.research_task is not None and body.research_task.bot is not None
        is_interval = body.schedule is not None and body.schedule.kind == "interval"
        if has_bot != research_bot or is_interval != research_bot:
            raise AutomationError(
                "Research Bot 与间隔日程仅接受专用入口", "automation_family_mismatch", 409
            )

    def resolve_definition(self, body: AutomationCreate, *, research_bot: bool = False) -> dict:
        self._require_definition_family(body, research_bot)
        if body.target_kind == "research_task":
            if body.research_task is None:
                raise AutomationError("研究定义缺失", "research_task_required", 409)
            self._validate_research_tools(body.research_task.approved_tools)
            return {
                "version": 1,
                "sha256": _canonical_sha(body.research_task.model_dump(mode="json")),
            }
        if body.target_id is None or body.target_version is None:
            raise AutomationError("能力版本缺失", "target_required", 409)
        return self.target_resolver(body.target_kind, body.target_id, body.target_version)

    @staticmethod
    def _validate_research_tools(
        tools: Sequence[str], *, allow_legacy_datahub: bool = False
    ) -> None:
        from ..capabilities.tools import LEGACY_TO_CANONICAL_DEFAULT, SELECTABLE

        if any(
            tool not in SELECTABLE
            and not (allow_legacy_datahub and tool in LEGACY_TO_CANONICAL_DEFAULT)
            for tool in tools
        ):
            raise AutomationError(
                "研究日程只能批准可选择的研究工具，不能授予管理或外部 MCP 权限",
                "automation_tool_scope_denied",
                409,
            )

    @_definition_transaction
    def update(
        self,
        automation_id: str,
        body: AutomationUpdate,
        *,
        mutation_key: str | None = None,
        research_bot: bool = False,
    ) -> dict:
        row = self._row(automation_id)
        _require_automation_family(row, research_bot)
        self._require_definition_family(body, research_bot)
        mutation_sha = _canonical_sha(body.model_dump(mode="json"))
        if mutation_key is not None:
            previous_mutation = next(
                (
                    revision
                    for revision in row.get("definition_revisions", [])
                    if revision.get("mutation_key") == mutation_key
                ),
                None,
            )
            if previous_mutation is not None:
                if previous_mutation.get("mutation_sha256") != mutation_sha:
                    raise AutomationError("确认内容已变化", "draft_confirmation_conflict", 409)
                return self._public(row)
        version = row.get("definition_version", 1)
        if (body.expected_version is not None and body.expected_version != version) or (
            row["target"]["kind"] == "research_task" and body.expected_version is None
        ):
            raise AutomationError(
                "日程定义版本已变化，请重新确认", "automation_version_conflict", 409
            )
        if body.research_task is not None and row["target"]["kind"] != "research_task":
            raise AutomationError("任务类型不能修改", "target_kind_conflict", 409)
        if body.research_task is not None:
            self._validate_research_tools(body.research_task.approved_tools)
        if (
            row["target"]["kind"] == "research_task"
            and body.input_template is not None
            and (
                body.research_task is None or body.input_template != body.research_task.description
            )
        ):
            raise AutomationError(
                "研究描述必须随定义确认", "research_task_description_conflict", 409
            )
        updates = body.model_dump(mode="json", exclude_none=True)
        if "research_task" in updates:
            updates["input_template"] = updates["research_task"]["description"]
        if "delivery" in updates:
            self._validate_delivery(updates["delivery"])
        previous = copy.deepcopy(row)
        if "definition_revisions" not in row:
            row["definition_version"] = version
            row["definition_revisions"] = [self._definition_snapshot(row)]
        for field in (
            "name",
            "input_template",
            "output_formats",
            "schedule",
            "delivery",
            "research_task",
        ):
            if field in updates:
                row[field] = updates[field]
        if "research_task" in updates:
            row["target"]["sha256"] = _canonical_sha(updates["research_task"])
            if hasattr(self.research, "model_profile_identity"):
                row["model_profile_id"] = self.research.model_profile_identity(
                    updates["research_task"]["model_provider"]
                )
        row.pop("readiness", None)
        row["definition_version"] = version + 1
        revision = self._definition_snapshot(row)
        if mutation_key is not None:
            revision.update(mutation_key=mutation_key, mutation_sha256=mutation_sha)
        row["definition_revisions"].append(revision)
        row["updated_at"] = time.time()
        if research_bot:
            row["enabled"] = False
            row["next_run_at"] = None
        if row["enabled"] and "schedule" in updates:
            row["next_run_at"] = self._next_iso(row["schedule"], self.now())
        try:
            self.store.save()
            self._arm(row)
        except Exception:
            row.clear()
            row.update(previous)
            self.store.save()
            self._arm(row)
            log.error("automation_update_failed", automation_id_digest=_id_digest(automation_id))
            raise
        log.info(
            "automation_updated",
            automation_id_digest=_id_digest(automation_id),
            status="updated",
        )
        return self._public(row)

    @_definition_transaction
    def delete(self, automation_id: str, *, research_bot: bool = False) -> dict:
        row = self._row(automation_id)
        _require_automation_family(row, research_bot)
        if self._active_run(automation_id):
            raise AutomationError("Automation 正在运行", "automation_busy", 409)
        self._remove_job(automation_id)
        self.store.data["automations"].pop(automation_id)
        tombstones = self.store.data.setdefault("automation_tombstones", {})
        tombstones[automation_id] = {"deleted_at": time.time()}
        try:
            self.store.save()
        except Exception:
            self.store.data["automations"][automation_id] = row
            tombstones.pop(automation_id, None)
            self._arm(row)
            log.error("automation_delete_failed", automation_id_digest=_id_digest(automation_id))
            raise
        log.info(
            "automation_deleted",
            automation_id_digest=_id_digest(automation_id),
            status="deleted",
        )
        return {"deleted": True, "id": row["id"]}

    @_definition_transaction
    def enable(
        self, automation_id: str, *, expected_version: int | None = None, research_bot: bool = False
    ) -> dict:
        row = self._row(automation_id)
        _require_automation_family(row, research_bot)
        self._require_eligible(row)
        if expected_version is not None and (
            type(expected_version) is not int
            or expected_version < 1
            or expected_version != row.get("definition_version")
        ):
            log.warning(
                "automation_enable_version_conflict", automation_id_digest=_id_digest(automation_id)
            )
            raise AutomationError(
                "日程定义版本已变化，请重新确认", "automation_version_conflict", 409
            )
        if row["enabled"]:
            return self._public(row)
        self._validate_lock(row)
        self._validate_delivery(row.get("delivery", {}))
        previous = copy.deepcopy(row)
        row.pop("readiness", None)
        row.pop("readiness_exhausted", None)
        row["enabled"] = True
        row["next_run_at"] = self._next_iso(row["schedule"], self.now())
        row["updated_at"] = time.time()
        try:
            self.store.save()
            self._arm(row)
        except Exception:
            row.clear()
            row.update(previous)
            self._remove_job(automation_id)
            self.store.save()
            log.error("automation_enable_failed", automation_id_digest=_id_digest(automation_id))
            raise
        log.info(
            "automation_enabled",
            automation_id_digest=_id_digest(automation_id),
            status="enabled",
        )
        return self._public(row)

    @_definition_transaction
    def disable(self, automation_id: str, *, research_bot: bool = False) -> dict:
        row = self._row(automation_id)
        _require_automation_family(row, research_bot)
        row.pop("readiness_exhausted", None)
        row["enabled"] = False
        row["next_run_at"] = None
        row["updated_at"] = time.time()
        self.store.save()
        self._remove_job(automation_id)
        log.info(
            "automation_disabled",
            automation_id_digest=_id_digest(automation_id),
            status="disabled",
        )
        return self._public(row)

    @_definition_transaction
    def _validate_lock(self, row: dict) -> dict:
        target = row["target"]
        if target["kind"] == "research_task":
            from .models import ResearchTaskDefinition

            definition = ResearchTaskDefinition.model_validate(row.get("research_task"))
            self._validate_research_tools(definition.approved_tools, allow_legacy_datahub=True)
            digest = _canonical_sha(definition.model_dump(mode="json"))
            if digest != target["sha256"]:
                raise AutomationError("研究定义已变化", "blocked_version", 409)
            return {"version": 1, "sha256": digest}
        try:
            resolved = self.target_resolver(target["kind"], target["id"], target["version"])
        except Exception as exc:
            raise AutomationError("锁定能力版本当前不可用", "blocked_version", 409) from exc
        if resolved["version"] != target["version"] or resolved["sha256"] != target["sha256"]:
            raise AutomationError("锁定能力版本当前不可用", "blocked_version", 409)
        return resolved

    def _active_run(self, automation_id: str) -> dict | None:
        return next(
            (
                row
                for row in self.store.data["automation_runs"].values()
                if row["automation_id"] == automation_id
                and row["research_status"] in ACTIVE_RESEARCH
            ),
            None,
        )

    def _validate_delivery(self, delivery: dict) -> None:
        channel_ids = delivery.get("channel_ids", [])
        if not channel_ids:
            return
        if self.channel_store is None or self.dispatcher is None:
            raise AutomationError("交付服务不可用", "delivery_unavailable", 503)
        for channel_id in channel_ids:
            channel = self.channel_store.get(channel_id)
            if not channel.get("enabled") or not channel.get("configured"):
                raise AutomationError("交付渠道未启用或未配置", "delivery_channel_unavailable", 409)

    @_definition_transaction
    def _new_run(
        self,
        automation_id: str,
        *,
        trigger: str,
        scheduled_for: str | None,
        retry_of: str | None,
        status: str,
        failure_code: str | None = None,
        run_id: str | None = None,
        reference_revision: str | None = None,
    ) -> dict:
        run_id = run_id or f"automation-run-{uuid4().hex}"
        row: dict[str, Any] = {
            "id": run_id,
            "automation_id": automation_id,
            "trigger": trigger,
            "scheduled_for": scheduled_for,
            "retry_of": retry_of,
            "session_id": None,
            "report_run_id": None,
            "research_status": status,
            "delivery_status": "not_requested",
            "failure_code": failure_code,
            "delivery_failure_code": None,
            "delivery_attempts": 0,
            "summary": None,
            "artifacts": [],
            "created_at": time.time(),
            "updated_at": time.time(),
            "definition_version": self._row(automation_id).get("definition_version", 1),
            "definition_snapshot": self._definition_snapshot(self._row(automation_id)),
        }
        automation = self._row(automation_id)
        guarded = "readiness_wait_minutes" in automation
        if guarded and reference_revision is not None:
            row["reference_revision"] = reference_revision
        channels = automation.get("delivery", {}).get("channel_ids", [])
        if guarded or channels:
            row["delivery_receipts"] = {}
            row["delivery_targets"] = {}
            for cid in channels:
                try:
                    row["delivery_targets"][cid] = _canonical_sha(self._delivery_channel(cid))
                except AutomationError:
                    if guarded:
                        raise
                    # An unavailable ordinary channel must not prevent research.
                    log.warning("automation_target_snapshot_unavailable")
        if status == "blocked_version" and "readiness_wait_minutes" in automation:
            automation["readiness"] = {"status": "blocked", "reason": "blocked_version"}
        previous_run_id = automation.get("last_run_id")
        self.store.data["automation_runs"][run_id] = row
        automation["last_run_id"] = run_id
        try:
            self.store.save()
        except Exception:
            self.store.data["automation_runs"].pop(run_id)
            automation["last_run_id"] = previous_run_id
            raise
        self._notify_research()
        return row

    @research_admission
    @task_admission()
    async def run(
        self,
        automation_id: str,
        *,
        trigger: str = "manual",
        scheduled_for: str | None = None,
        retry_of: str | None = None,
        expected_version: int | None = None,
        research_bot: bool = False,
        request_id: str | None = None,
    ) -> dict:
        async with self.lock:
            with self.definition_lock:
                plan = self._row(automation_id)
                if (
                    retry_of
                    and "team_handoff" in plan
                    and self._run_row(retry_of)["research_status"] == "completed"
                ):
                    raise AutomationError(
                        "研究已完成，请逐目标处理交付", "research_already_completed", 409
                    )
                if "readiness_wait_minutes" in plan:
                    _require_automation_family(plan, research_bot)
                    if (
                        expected_version is not None
                        and plan["definition_version"] != expected_version
                    ):
                        raise AutomationError(
                            "日程定义版本已变化", "automation_version_conflict", 409
                        )
                    result = self._run_ready(plan, trigger, retry_of)
                    if result is None:
                        state = plan["readiness"]
                        raise AutomationError(
                            "数据尚未满足运行条件", "readiness_" + state["reason"], 409
                        )
                    return self._public(result)
            run_id = None
            if request_id is not None:
                run_id = "automation-run-" + _canonical_sha(
                    {"bot": automation_id, "request": request_id}
                )
                original = self.store.data["automation_runs"].get(run_id)
                if original is not None:
                    if original["definition_version"] != expected_version:
                        raise AutomationError(
                            "运行请求已绑定另一版本", "bot_run_request_conflict", 409
                        )
                    return self._public(original)
            row = self._admit_run(
                automation_id,
                trigger=trigger,
                scheduled_for=scheduled_for,
                retry_of=retry_of,
                expected_version=expected_version,
                research_bot=research_bot,
                run_id=run_id,
            )
            self._queue_run(row)
            return self._public(row)

    async def retry(self, run_id: str) -> dict:
        run = self._run_row(run_id)
        _require_automation_family(run.get("definition_snapshot") or {}, False)
        if handoff.affected(self, run) and run["research_status"] == "completed":
            raise AutomationError("研究已完成，请逐目标处理交付", "research_already_completed", 409)
        if run["research_status"] in ACTIVE_RESEARCH:
            raise AutomationError("运行仍在进行", "automation_run_busy", 409)
        return await self.run(run["automation_id"], trigger="retry", retry_of=run_id)

    async def wait_for_idle(self) -> None:
        tasks = list(self.tasks.values())
        if tasks:
            await asyncio.gather(*tasks)
