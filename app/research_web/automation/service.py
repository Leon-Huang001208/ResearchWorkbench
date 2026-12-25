"""Persistent Automation orchestration over the existing native Claw runtime."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import inspect
import json
import os
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from functools import wraps
from pathlib import Path
from threading import RLock
from typing import Any
from uuid import uuid4
from zoneinfo import ZoneInfo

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

log = get_logger(__name__)
ACTIVE_RESEARCH = {"queued", "running"}


def _definition_transaction(method):
    """Serialize synchronous definition CAS and snapshots, never native awaits."""

    @wraps(method)
    def locked(self, *args, **kwargs):
        with self.definition_lock:
            return method(self, *args, **kwargs)

    return locked


def automation_feature_enabled() -> bool:
    return os.environ.get("RESEARCH_AUTOMATIONS_ENABLED", "1").strip().lower() in {
        "1",
        "true",
        "yes",
        "on",
    }


def _is_research_bot(value: dict) -> bool:
    return (value.get("research_task") or {}).get("bot") is not None


def _require_automation_family(value: dict, research_bot: bool) -> None:
    if _is_research_bot(value) != research_bot:
        raise AutomationError("该任务须通过对应管理入口操作", "automation_family_mismatch", 404)


def _canonical_sha(value: dict[str, Any]) -> str:
    return hashlib.sha256(
        json.dumps(value, ensure_ascii=False, sort_keys=True, separators=(",", ":")).encode()
    ).hexdigest()


def _id_digest(value: str) -> str:
    return hashlib.sha256(value.encode()).hexdigest()[:16]


@dataclass(frozen=True)
class ScheduledReader:
    """Authenticated Host inputs for DataHub's single-period reader, never JSON."""

    actor: str
    scope: StoreScope
    dataset: DatasetIdentity
    reader: ReadinessReader


class _CorrectionBlocked(AutomationError):
    """Keep the original obligation pending for authoritative reconciliation."""


class AutomationService:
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
        self.delivery_retries = set()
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

    def _readiness_key(self, plan: dict) -> tuple[str, str, str | None] | tuple[str, str, str, str]:
        """Resolve (BoundReadiness, target period) from Host, never from a request."""
        self._require_eligible(plan)
        if not automation_feature_enabled() or not plan["enabled"] or not plan["next_run_at"]:
            return "blocked", "inactive_definition", None
        due = datetime.fromisoformat(plan["next_run_at"]).astimezone(UTC)
        limit = (
            datetime.max.replace(tzinfo=UTC)
            if plan.get("_in_flight")
            else due + timedelta(minutes=plan["readiness_wait_minutes"])
        )
        now = self.now()
        if now < due:
            return "pending", "not_due", None
        if now > limit:
            return "blocked", "deadline_exceeded", None
        if self.readiness_provider is None:
            return "blocked", "missing_authority", None
        version = plan["definition_version"]
        try:
            supplied = self.readiness_provider(plan["id"], version, due)
            if supplied is None:
                return "blocked", "missing_authority", None
            reader, period = supplied
            if reader is None or reader.scope.source.lower() == "auto":
                return "blocked", "missing_authority", None
            if isinstance(reader, ScheduledReader):
                if not isinstance(reader.reader, ReadinessReader):
                    return "blocked", "missing_authority", None
                source = reader.reader
            else:
                # The integrated receipt-history provider owns its policy checks.
                from ..datahub.readiness_receipts import BoundReadiness

                if not isinstance(reader, BoundReadiness):
                    return "blocked", "missing_authority", None
                source = reader

            check = check_readiness(
                actor=reader.actor,
                scope=reader.scope,
                source_id=reader.scope.source,
                dataset=reader.dataset,
                target_period=period,
                as_of=now,
                deadline=limit,
                reader=source,
                query_readiness=query_readiness,
            )
            revision = None
            if check.status == "ready" and not isinstance(reader, ScheduledReader):
                from ..datahub.daily_host import DailyReader

                if isinstance(reader, DailyReader):
                    revision = reader.reference_revision(check.evidence_refs[-1])
        except MarketStoreCancelled:
            plan["readiness"] = {"status": "blocked", "reason": "readiness_cancelled"}
            self._save_cancellation()
            raise
        except Exception as exc:  # noqa: BLE001 - authenticated Host failures cannot release work.
            log.warning("automation_readiness_unavailable", error_type=type(exc).__name__)
            return "blocked", "missing_authority", None
        self._require_eligible(plan)
        if (
            not automation_feature_enabled()
            or not plan["enabled"]
            or plan["definition_version"] != version
            or not plan.get("next_run_at")
            or datetime.fromisoformat(plan["next_run_at"]) != due
        ):
            return "blocked", "inactive_definition", None
        current = self.now()
        if current < now or current > limit:
            return "blocked", "clock_regressed" if current < now else "deadline_exceeded", None
        if check.status != "ready":
            return check.status, check.reason, None
        key = _canonical_sha({"bot": plan["id"], "request": check.request_id(version)})
        # Reference changes invalidate in-flight delivery but never fork primary work.
        if revision is not None:
            return "ready", check.reason, "automation-run-" + key, revision
        return "ready", check.reason, "automation-run-" + key

    def _admission(self, plan):
        decision = self._readiness_key(plan)
        return (*decision, None) if len(decision) == 3 else decision

    def _save_cancellation(self) -> None:
        # A persistence failure must not replace the caller's OperationOutcome.
        try:
            self.store.save()
        except Exception as exc:  # noqa: BLE001 - preserve the original cancellation.
            log.error("automation_cancel_save_failed", error_type=type(exc).__name__)

    def _cancel_readiness_run(self, row: dict) -> None:
        if row["research_status"] == "completed":
            row.update(delivery_status="failed", delivery_failure_code="readiness_cancelled")
        else:
            row.update(research_status="interrupted", failure_code="readiness_cancelled")
        row["updated_at"] = time.time()
        plan = self.store.data["automations"].get(row["automation_id"])
        if (
            plan
            and "readiness_wait_minutes" in plan
            and plan.get("next_run_at") == row["scheduled_for"]
            and plan["definition_version"] == row["definition_version"]
        ):
            plan["readiness"] = {"status": "blocked", "reason": "readiness_cancelled"}
        self._save_cancellation()

    def _recheck_run(self, automation: dict, row: dict) -> None:
        """A persisted admission never substitutes for a current Host decision."""
        if "readiness_wait_minutes" not in automation:
            return
        with self.definition_lock:
            plan = self._row(automation["id"])
            # Once admitted, revalidate the original period, even after rollover.
            if plan["definition_version"] != row["definition_version"] or not (
                plan["enabled"] or plan.get("readiness_exhausted") == row["scheduled_for"]
            ):
                raise AutomationError("日程已改变", "inactive_definition", 409)
            bound = dict(plan, enabled=True, next_run_at=row["scheduled_for"], _in_flight=True)
            status, reason, key, revision = self._admission(bound)
            if plan["definition_version"] != row["definition_version"] or not (
                plan["enabled"] or plan.get("readiness_exhausted") == row["scheduled_for"]
            ):
                raise AutomationError("日程已改变", "inactive_definition", 409)
            if key == row["id"] and revision == row.get("reference_revision"):
                try:
                    self._validate_lock(plan)
                except AutomationError as exc:
                    if plan.get("next_run_at") == row["scheduled_for"]:
                        plan["readiness"] = {"status": "blocked", "reason": exc.code}
                    raise
            else:
                if key:
                    status, reason = "blocked", "revision_changed"
                if plan.get("next_run_at") == row["scheduled_for"]:
                    plan["readiness"] = {"status": status, "reason": reason}
                raise AutomationError("数据准入已变化", "readiness_" + reason, 409)

    def _run_ready(self, plan, trigger, retry_of):
        """Called under the same run and definition locks by tick and run."""
        status, reason, key, revision = self._admission(plan)
        existing = self.store.data["automation_runs"].get(key) if key else None
        if key and not existing and self._active_run(plan["id"]):
            status, reason, key = "pending", "run_active", None
        if existing:
            failure = existing.get("failure_code") or existing.get("delivery_failure_code")
            if (
                existing["research_status"]
                in {"failed", "interrupted", "blocked_version", "skipped_overlap"}
                or existing["delivery_status"] == "failed"
            ):
                status, reason = "blocked", failure or "run_failed"
        if trigger == "retry" and key:
            if (
                not existing
                or existing["id"] != retry_of
                or existing.get("reference_revision") != revision
                or not existing.get("denied_before_execution")
                or existing["research_status"] != "failed"
                or existing["scheduled_for"] != plan["next_run_at"]
                or self._active_run(plan["id"])
            ):
                raise AutomationError("原运行不可重试", "retry_not_admitted", 409)
            self._validate_lock(plan)
            previous_run = existing.copy()
            previous_state = plan.get("readiness")
            existing.update(
                research_status="queued",
                failure_code=None,
                denied_before_execution=False,
                updated_at=time.time(),
                admission_retries=existing.get("admission_retries", 0) + 1,
            )
            plan["readiness"] = {"status": "ready", "reason": "retry_admitted"}
            try:
                self.store.save()
            except Exception:
                existing.clear()
                existing.update(previous_run)
                plan["readiness"] = previous_state
                raise
            self._queue_run(existing)
            return existing
        previous = plan.get("readiness")
        state = {"status": status, "reason": reason}
        plan["readiness"] = state
        try:
            if not key or existing:
                if previous != state:
                    self.store.save()
                return existing
            run = self._admit_run(
                plan["id"],
                trigger=trigger,
                scheduled_for=plan["next_run_at"],
                retry_of=retry_of,
                expected_version=plan["definition_version"],
                run_id=key,
                reference_revision=revision,
            )
        except Exception:
            if previous is None:
                plan.pop("readiness", None)
            else:
                plan["readiness"] = previous
            raise
        self._queue_run(run)
        return run

    def _queue_run(self, row: dict) -> None:
        if row["research_status"] == "queued":
            run_id = row["id"]
            self.tasks[run_id] = asyncio.create_task(
                self._execute(run_id), name=f"automation-{run_id}"
            )

    @_definition_transaction
    def _admit_run(
        self,
        automation_id,
        *,
        trigger,
        scheduled_for,
        retry_of,
        expected_version=None,
        research_bot=False,
        run_id=None,
        reference_revision=None,
    ):
        automation = self._row(automation_id)
        if trigger != "schedule":
            _require_automation_family(automation, research_bot)
        if (
            expected_version is not None
            and automation.get("definition_version", 1) != expected_version
        ):
            raise AutomationError("日程定义版本已变化", "automation_version_conflict", 409)
        self._require_eligible(automation)
        status = "queued"
        if self._active_run(automation_id):
            status = "skipped_overlap"
        else:
            try:
                self._validate_lock(automation)
            except AutomationError:
                status = "blocked_version"
        return self._new_run(
            automation_id,
            trigger=trigger,
            scheduled_for=scheduled_for,
            retry_of=retry_of,
            status=status,
            failure_code="blocked_version" if status == "blocked_version" else None,
            run_id=run_id,
            reference_revision=reference_revision,
        )

    async def retry(self, run_id: str) -> dict:
        run = self._run_row(run_id)
        _require_automation_family(run.get("definition_snapshot") or {}, False)
        if handoff.affected(self, run) and run["research_status"] == "completed":
            raise AutomationError("研究已完成，请逐目标处理交付", "research_already_completed", 409)
        if run["research_status"] in ACTIVE_RESEARCH:
            raise AutomationError("运行仍在进行", "automation_run_busy", 409)
        return await self.run(run["automation_id"], trigger="retry", retry_of=run_id)

    @research_admission
    @task_admission(background=True)
    async def _execute(self, run_id: str) -> None:
        row = self._run_row(run_id)
        automation = row.get("definition_snapshot") or self._row(row["automation_id"])
        try:
            if not handoff.allow_research(self, row):
                return
            row["research_status"] = "running"
            row["updated_at"] = time.time()
            self.store.save()
            self._notify_research()
            self._require_eligible(automation)
            try:
                self._recheck_run(automation, row)
            except AutomationError as exc:
                if exc.code == "readiness_access_denied":
                    row["denied_before_execution"] = True
                raise
            result = self.executor(self._public(automation), self._public(row))
            if inspect.isawaitable(result):
                result = await result
            if not isinstance(result, dict):
                raise TypeError("automation_executor_invalid")
            row.update(
                research_status=result.get("status", "completed"),
                session_id=result.get("session_id"),
                report_run_id=result.get("report_run_id"),
                summary=result.get("summary"),
                artifacts=result.get("artifacts", []),
                failure_code=result.get("failure_code"),
                updated_at=time.time(),
            )
            # Persist the recovery obligation alongside completion, before any send.
            if (
                row["research_status"] == "completed"
                and not result.get("suppress_delivery")
                and automation.get("delivery", {}).get("channel_ids")
            ):
                row["delivery_status"] = "pending"
                if self._needs_window(row):
                    row["correction_required"] = True
            else:
                self.store.save()
        except handoff.Paused:
            return
        except asyncio.CancelledError:
            if row.get("research_status") == "completed":
                row.update(
                    delivery_status="failed",
                    delivery_failure_code="service_stopped",
                    updated_at=time.time(),
                )
            else:
                row.update(
                    research_status="interrupted",
                    failure_code="service_stopped",
                    updated_at=time.time(),
                )
            self.store.save()
            raise
        except MarketStoreCancelled:
            self._cancel_readiness_run(row)
            raise
        except Exception as exc:  # noqa: BLE001 - persist every executor failure.
            row.update(
                research_status=(
                    "interrupted"
                    if getattr(exc, "code", None)
                    in {"native_submission_unconfirmed", "admission_unknown"}
                    else "failed"
                ),
                failure_code=getattr(exc, "code", "research_failed"),
                updated_at=time.time(),
            )
            self.store.save()
            log.error(
                "automation_run_failed",
                automation_id_digest=_id_digest(automation["id"]),
                error_type=type(exc).__name__,
            )
        else:
            if row["research_status"] == "completed" and not result.get("suppress_delivery"):
                await self._deliver_completed(automation, row)
        finally:
            self.tasks.pop(run_id, None)
            self._notify_research()

    def _delivery_channel(self, channel_id):
        channel = self.channel_store.get(channel_id)
        if (
            channel.get("id") != channel_id
            or not channel.get("enabled")
            or not channel.get("configured")
        ):
            raise AutomationError("交付渠道不可用", "delivery_channel_unavailable", 409)
        return channel

    def _confirm_delivery(self, run, channel_id, receipt):
        # Only an authoritative server-side receipt for this exact attempt is useful.
        result = None
        original = receipt.get("attempt_id"), receipt.get("status")
        if self.delivery_lookup is not None and receipt.get("attempt_id"):
            try:
                if handoff.affected(self, run):
                    result = handoff.lookup(self, run, channel_id, receipt["attempt_id"])
                else:
                    result = self.delivery_lookup(run["id"], channel_id, receipt["attempt_id"])
                    if handoff.affected(self, run):
                        # A legacy lookup cannot attest for the new operator.
                        result = None
            except MarketStoreCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - never infer non-delivery.
                log.warning("automation_receipt_unavailable", error_type=type(exc).__name__)
        if original != (receipt.get("attempt_id"), receipt.get("status")):
            return
        receipt["manual_required"] = result not in ("accepted", "delivered", "not_delivered")
        if result in ("accepted", "delivered"):
            receipt.update(status="delivered", failure_code=None)
        elif result == "not_delivered":
            receipt.update(status="not_delivered", failure_code="delivery_not_delivered")
        else:
            receipt.update(status="unknown", failure_code="delivery_unconfirmed")
        self.store.save()

    def _needs_window(self, run):
        report = run.get("report_run_id")
        definition = run.get("definition_snapshot") or self.store.data["automations"].get(
            run.get("automation_id"), {}
        )
        target = definition.get("target", {})
        if self.require_report_window and (report or target.get("kind") == "report_workflow"):
            return True
        return run.get("correction_required") or bool(
            report
            and (
                self.correction_window is not None
                or report in self.store.data.get("automation_correction_evidence", {})
            )
        )

    async def _deliver_target(self, automation, run, event, channel_id, *, retry=False):
        window = self.correction_window
        original_report = run.get("report_run_id")
        window_pinned = []

        def check_report(attempt=None, *, resume=False):
            if original_report != run.get("report_run_id") or window is not self.correction_window:
                raise _CorrectionBlocked("原报告已变更", "correction_verify", 409)
            if not window_pinned and not self._needs_window(run):
                return False
            if (
                window is None
                or window.store is not self.store
                or self._run_row(run["id"]) is not run
            ):
                raise _CorrectionBlocked("缺少原报告取证服务", "correction_verify", 409)
            decision = window.check_attempt(run["id"], channel_id, window_pinned, attempt)
            if (
                resume
                and self.require_report_window
                and decision["action"] == "recorded"
                and decision["complete"]
            ):
                return True
            expected = "eligible" if attempt is None else "content_clear"
            if decision["action"] != expected:
                raise _CorrectionBlocked("原报告需要复核", "correction_" + decision["action"], 409)
            if not callable(
                getattr(getattr(self.dispatcher, "transport", None), "deliver_guarded", None)
            ):
                raise _CorrectionBlocked("缺少发前检查", "correction_verify", 409)
            return False

        if check_report(resume=True):
            return run["delivery_receipts"][channel_id]
        receipts = run["delivery_receipts"]
        receipt = receipts.get(channel_id)
        if receipt and handoff.affected(self, run):
            handoff.restore_paused_retry(receipt)
        pinned = None
        if retry and receipt:
            receipt["retry_requires_action"] = True
            try:
                pinned = handoff.send_authority(self, run, channel_id, receipt)
            except AutomationError as exc:
                if exc.code != "delivery_review_required":
                    raise
                return receipt
        if receipt and not (
            receipt["status"] == "paused"
            and (
                (receipt.get("unsent") is True and receipt.get("retry_requires_action") is False)
                or (
                    handoff.affected(self, run)
                    and (not receipt.get("attempt_id") or receipt.get("unsent") is True)
                )
            )
        ):
            if handoff.needs_lookup(receipt) or (retry and receipt["status"] == "not_delivered"):
                # A negative lookup may have been superseded since the intent was saved.
                self._confirm_delivery(run, channel_id, receipt)
            fresh = bool(window_pinned) and receipt["status"] == "pending" and not retry
            if not fresh and (not retry or receipt["status"] != "not_delivered"):
                return receipt
        elif retry:
            raise AutomationError("目标没有原始回执", "delivery_unconfirmed", 409)
        else:
            receipt = receipt or {"status": "pending", "attempts": 0, "failure_code": None}
            receipts[channel_id] = receipt
        initial = receipt["attempts"]
        original = copy.deepcopy(receipt) if retry else None

        rejected = None

        def validate_target():
            from ..market_store.operation import checkpoint

            checkpoint()
            self._recheck_run(automation, run)
            channel = self._delivery_channel(channel_id)
            if _canonical_sha(channel) != run["delivery_targets"].get(channel_id):
                receipt["manual_required"] = True
                raise AutomationError("交付目标版本已变更", "delivery_target_changed", 409)
            return channel

        live_attempt = None

        def final_check():
            nonlocal rejected, live_attempt
            try:
                current = validate_target()
                handoff.review_send(self, run, channel_id, receipt, retry=retry, pinned=pinned)
                active, live_attempt = live_attempt, None
                if not active:
                    raise AutomationError("缺少现场发送尝试", "correction_verify", 409)
                check_report(active)
                return current
            except (AutomationError, MarketStoreCancelled) as exc:
                rejected = exc
                raise

        checkpoint_error = None

        def before(attempt):
            from ..market_store.operation import checkpoint

            nonlocal checkpoint_error, live_attempt
            channel = validate_target()
            if attempt > 1 or self._needs_window(run) or window_pinned:
                check_report()
            if retry and attempt > 1 and pinned is not None:
                self._confirm_delivery(run, channel_id, receipt)
                if receipt["status"] != "not_delivered":
                    raise handoff.Paused
                channel = validate_target()
            previous = copy.deepcopy(receipt)
            previous_count = run["delivery_attempts"]
            previous_intent = run.get("delivery_retry_target")
            prior = {k: receipt[k] for k in ("actor", "approval") if k in receipt}
            handoff.review_send(
                self, run, channel_id, receipt, starting=True, retry=retry, pinned=pinned
            )
            if receipt.get("attempt_id"):
                receipt.setdefault("previous_attempts", []).append(
                    {
                        **prior,
                        "attempt_id": receipt["attempt_id"],
                        "status": "not_delivered" if attempt > 1 else receipt["status"],
                    }
                )
            receipt.pop("unsent", None)
            receipt.pop("retry_requires_action", None)
            receipt.update(
                status="sending",
                attempts=initial + attempt,
                attempt_id=uuid4().hex,
                failure_code=None,
            )
            if window_pinned:
                from .correction_window import binding_digest

                receipt["binding_digest"] = binding_digest(window_pinned[0])
                receipt["intent_at"] = time.time()
            # Scope survives a crash until the round ends. Only the authorization
            # for the prior attempt is consumed with this new sending receipt.
            if retry:
                run["delivery_retry_target"] = {"channel_id": channel_id}
            run["delivery_attempts"] = max(run["delivery_attempts"], receipt["attempts"])
            try:
                self.store.save()
            except (StoreError, OSError) as exc:
                # Nothing was dispatched for this attempt. Keep any earlier one.
                checkpoint_error = exc
                if previous["attempts"]:
                    receipts[channel_id] = previous
                else:
                    del receipts[channel_id]
                run["delivery_attempts"] = previous_count
                if retry:
                    run["delivery_retry_target"] = previous_intent
                raise
            checkpoint()
            live_attempt = receipt["attempt_id"]
            return channel

        def on_unsent(exhausted):
            nonlocal original
            # Only a definite pre-write failure can restore the original receipt.
            if exhausted and not retry:
                return  # Initial delivery retains its bounded failure policy.
            receipt.update(status="paused", unsent=True, retry_requires_action=retry)
            if retry:
                handoff.restore_paused_retry(receipt, original)
                original = copy.deepcopy(receipt)
            self.store.save()
            if exhausted:
                # Keep the original lookup identity instead of a generic failure.
                raise handoff.Paused

        try:
            result = await self.dispatcher.deliver(
                run,
                {"id": channel_id},
                event,
                before_attempt=before,
                before_business=final_check,
                on_unsent=on_unsent,
            )
        except handoff.Paused:
            return receipt
        except MarketStoreCancelled:
            receipt.update(
                status=(
                    "unknown" if receipt["status"] == "sending" and rejected is None else "failed"
                ),
                failure_code="readiness_cancelled",
            )
            raise
        except Exception as exc:
            if exc is checkpoint_error:
                raise
            if getattr(exc, "code", None) == "delivery_review_required":
                if not receipt.get("attempt_id"):
                    receipt.update(status="paused", failure_code=exc.code)
            else:
                receipt.update(
                    status="failed", failure_code=getattr(exc, "code", "delivery_failed")
                )
        else:
            if getattr(rejected, "code", None) == "delivery_review_required":
                receipt.update(
                    status="paused",
                    failure_code=rejected.code,
                    unsent=True,
                    retry_requires_action=retry,
                )
                if original is not None:
                    handoff.restore_paused_retry(receipt, original)
            elif rejected is not None:
                receipt.update(status="failed", failure_code=rejected.code)
            else:
                receipt.update(status=result["status"], failure_code=result["failure_code"])
                if receipt["failure_code"] == "smtp_partial_refusal":
                    receipt["manual_required"] = True
            if (
                self.require_report_window
                and window_pinned
                and receipt["status"] in {"unknown", "delivered"}
            ):
                # Transport completion cannot certify a delivery grade. Keep the saved
                # attempt pending until the receipt authority proves the required level.
                receipt.update(status="unknown", failure_code="delivery_unconfirmed")
                self.store.save()
                decision = window.check_attempt(run["id"], channel_id, window_pinned)
                if decision["action"] == "recorded" and decision["complete"]:
                    return receipt
                raise _CorrectionBlocked("原尝试待核实", "correction_" + decision["action"], 409)
            if receipt["status"] == "unknown":
                self._confirm_delivery(run, channel_id, receipt)
        finally:
            live_attempt = None
        self.store.save()
        return receipt

    @research_admission
    @task_admission()
    async def retry_delivery_target(self, run_id, channel_id):
        """Explicit Host action. Never restart research or retry any other target."""
        async with self.lock:
            row = self._run_row(run_id)
            automation = row["definition_snapshot"]
            active = self.tasks.get(run_id)
            if (
                (active is not None and not active.done())
                or ("readiness_wait_minutes" not in automation and not handoff.affected(self, row))
                or (
                    handoff.affected(self, row)
                    and row.get("delivery_receipts", {}).get(channel_id, {}).get("status")
                    != "not_delivered"
                )
                or row["research_status"] != "completed"
                or (
                    row["delivery_status"] != "failed"
                    and not (handoff.affected(self, row) and row["delivery_status"] == "pending")
                )
                or history_kind(row, allow_handoff=handoff.affected(self, row)) != "receipts"
                or channel_id not in row.get("delivery_receipts", {})
            ):
                raise AutomationError("交付不可重试", "delivery_retry_denied", 409)
            try:
                self._recheck_run(automation, row)
            except MarketStoreCancelled:
                self._cancel_readiness_run(row)
                raise
            owner = asyncio.current_task()
            assert owner is not None
            self.tasks[run_id] = owner
        # Publish ownership before yielding, without holding the lock during I/O.
        try:
            await self._deliver(automation, row, retry_target=channel_id)
        except MarketStoreCancelled:
            self._cancel_readiness_run(row)
            raise
        except asyncio.CancelledError:
            row.update(delivery_status="failed", delivery_failure_code="service_stopped")
            self.store.save()
            raise
        finally:
            if self.tasks.get(run_id) is owner:
                self.tasks.pop(run_id)
        return self._public(row)

    async def _deliver(self, automation: dict, run: dict, *, retry_target=None) -> None:
        channels = automation.get("delivery", {}).get("channel_ids", [])
        if not channels:
            run["delivery_status"] = "not_requested"
            self.store.save()
            return
        transferring = handoff.affected(self, run)
        guarded = "readiness_wait_minutes" in automation or transferring
        if self._needs_window(run):
            if (
                "readiness_wait_minutes" not in automation
                or retry_target is not None
                or run.get("delivery_retry_target") is not None
            ):
                raise _CorrectionBlocked("需要核实原执行", "correction_verify", 409)
            run["correction_required"] = True
        if guarded and ("delivery_receipts" not in run or "delivery_targets" not in run):
            raise AutomationError("缺少原始交付回执", "delivery_unconfirmed", 409)
        retry_attempt = None
        previous_status = run["delivery_status"]
        previous_intent = run.get("delivery_retry_target")
        if guarded:
            if retry_target is not None:
                retry_attempt = run["delivery_receipts"][retry_target].get("attempt_id")
                if not retry_attempt:
                    raise AutomationError("缺少原始交付回执", "delivery_unconfirmed", 409)
                run["delivery_retry_target"] = {
                    "channel_id": retry_target,
                    "attempt_id": retry_attempt,
                }
            else:
                intent = run.get("delivery_retry_target")
                if isinstance(intent, dict):
                    retry_target = intent.get("channel_id")
                    # A previous operator's unconsumed retry is not a new operator's request.
                    retry_attempt = None if transferring else intent.get("attempt_id")
                elif isinstance(intent, str):
                    # Legacy target-only intents cannot authorize a new send.
                    retry_target = intent
        run["delivery_status"] = "pending"
        try:
            self.store.save()
        except (StoreError, OSError):
            run["delivery_status"] = previous_status
            if previous_intent is None:
                run.pop("delivery_retry_target", None)
            else:
                run["delivery_retry_target"] = previous_intent
            raise
        results = []
        event_id = f"automation-event-{run['id']}"
        event = {
            "event_id": event_id,
            "status": run["research_status"],
            "summary": run.get("summary") or "",
            "session_url": (
                f"/#/claw?session={run['session_id']}" if run.get("session_id") else None
            ),
        }
        if automation.get("delivery", {}).get("include_attachments"):
            event["attachments"] = run.get("artifacts", [])
        for channel_id in channels:
            # A transfer can begin during connection setup, after this loop starts.
            if (
                guarded
                or handoff.affected(self, run)
                or (
                    handoff.can_guard(self)
                    and "delivery_targets" in run
                    and "delivery_receipts" in run
                )
            ):
                if retry_target and (
                    channel_id != retry_target or not run["delivery_receipts"].get(channel_id)
                ):
                    results.append(
                        run["delivery_receipts"].get(
                            channel_id,
                            {
                                "status": "unknown",
                                "attempts": 0,
                                "failure_code": "delivery_unconfirmed",
                            },
                        )
                    )
                else:
                    results.append(
                        await self._deliver_target(
                            automation,
                            run,
                            event,
                            channel_id,
                            retry=bool(
                                retry_target
                                and retry_attempt
                                and run["delivery_receipts"].get(channel_id, {}).get("attempt_id")
                                == retry_attempt
                            ),
                        )
                    )
                continue
            # Ordinary plans retain their dispatcher contract. A persisted send
            # without a final receipt is ambiguous, even after a second restart.
            receipts = run.setdefault("delivery_receipts", {})
            receipt = receipts.get(channel_id)
            if receipt is not None:
                if receipt["status"] in {"sending", "unknown"}:
                    self._confirm_delivery(run, channel_id, receipt)
                results.append(receipt)
                continue
            receipt = {"status": "sending", "attempts": 1, "attempt_id": uuid4().hex}
            receipts[channel_id] = receipt
            try:
                self.store.save()
            except (StoreError, OSError):
                # The dispatcher has not run. Do not checkpoint a phantom attempt.
                del receipts[channel_id]
                raise
            try:
                channel = self._delivery_channel(channel_id)
                expected = run.get("delivery_targets", {}).get(channel_id)
                if not expected or expected != _canonical_sha(channel):
                    receipt["manual_required"] = True
                    raise AutomationError("交付目标版本无法确认", "delivery_target_changed", 409)
                receipt.update(await self.dispatcher.deliver(run, channel, event))
                if receipt.get("failure_code") == "smtp_partial_refusal":
                    receipt["manual_required"] = True
            except MarketStoreCancelled:
                raise
            except Exception as exc:  # noqa: BLE001 - isolate each configured channel.
                receipt.update(
                    status="failed", failure_code=getattr(exc, "code", "delivery_failed")
                )
            if receipt["status"] == "unknown":
                self._confirm_delivery(run, channel_id, receipt)
            else:
                self.store.save()
            results.append(receipt)
        if (
            self.require_report_window
            and self._needs_window(run)
            and any(item["status"] in {"sending", "unknown"} for item in results)
        ):
            return
        failed = [item for item in results if item["status"] != "delivered"]
        run.pop("delivery_retry_target", None)
        run["delivery_status"] = "failed" if failed else "delivered"
        if any(item["status"] == "paused" for item in results):
            run["delivery_status"] = "pending"
        run["delivery_failure_code"] = (
            (failed[0].get("failure_code") or "delivery_failed") if failed else None
        )
        run["delivery_attempts"] = max((item["attempts"] for item in results), default=0)
        self.store.save()

    @research_admission
    @task_admission()
    async def retry_delivery(self, run_id: str, channel_id: str, attempt_id: str) -> dict:
        """Recover one confirmed failure, keeping the original event and research."""
        run = self._run_row(run_id)
        self._require_eligible(self._row(run["automation_id"]))
        if history_kind(run) != "attempts" or self.attempts_dispatcher is None:
            raise AutomationError("该尝试不能重发", "delivery_retry_blocked", 409)
        target = run.get("delivery_targets", {}).get(channel_id, {})
        if (
            run_id in self.tasks
            or run_id in self.delivery_retries
            or run["research_status"] != "completed"
            or run["delivery_status"] == "pending"
            or any(
                t.get("status") in {"pending", "sending"}
                for t in run.get("delivery_targets", {}).values()
            )
            or target.get("status") not in {"not_sent", "not_delivered"}
            or not target.get("attempts")
            or target["attempts"][-1]["id"] != attempt_id
            or not run.get("delivery_event_sha256")
        ):
            raise AutomationError("该尝试不能重发", "delivery_retry_blocked", 409)
        self.delivery_retries.add(run_id)
        try:
            await self._deliver_attempts(run["definition_snapshot"], run, retry_channel=channel_id)
            return self._public(run)
        finally:
            self.delivery_retries.discard(run_id)

    async def _deliver_attempts(self, automation: dict, run: dict, *, retry_channel=None) -> None:
        channels = automation.get("delivery", {}).get("channel_ids", [])
        if not channels:
            run["delivery_status"] = "not_requested"
            self.store.save()
            return
        targets = run.get("delivery_targets")
        if not targets or set(targets) != set(channels):
            run.update(delivery_status="unknown", delivery_failure_code="delivery_history_missing")
            self.store.save()
            return
        event_id = f"automation-event-{run['id']}"
        event = {
            "event_id": event_id,
            "status": run["research_status"],
            "summary": run.get("summary") or "",
            "session_url": (
                f"/#/claw?session={run['session_id']}" if run.get("session_id") else None
            ),
        }
        if automation.get("delivery", {}).get("include_attachments"):
            event["attachments"] = run.get("artifacts", [])
        digest = _canonical_sha(event)
        if run.get("delivery_event_sha256") != digest:
            raise AutomationError("投递事件已变化", "delivery_reapproval", 409)
        self._recover_delivery(run)
        for channel_id in channels:
            target = targets[channel_id]
            if retry_channel is not None:
                if channel_id != retry_channel:
                    continue
            elif target["status"] != "pending":
                continue
            try:
                channel = self._delivery_channel(channel_id)

                def checkpoint(status: str, key=channel_id, item=target, channel=channel) -> None:
                    if status == "sending":
                        current = self._delivery_channel(key)
                        live = self._row(run["automation_id"])
                        self._require_eligible(live)
                        self._validate_lock(live)
                        if not current.get("enabled") or not current.get("configured"):
                            raise AutomationError(
                                "交付渠道已停用", "delivery_channel_unavailable", 409
                            )
                        if (
                            "readiness_wait_minutes" in live
                            or not item.get("revision")
                            or current.get("revision") != item["revision"]
                            or channel.get("revision") != item["revision"]
                            or "configuration_revision" in current
                            or run["delivery_event_sha256"] != _canonical_sha(event)
                            or live.get("definition_version", 1) != run["definition_version"]
                            or live.get("delivery") != automation.get("delivery")
                        ):
                            raise AutomationError("交付范围已变化", "delivery_reapproval", 409)
                        item["attempts"].append(
                            {"id": uuid4().hex, "started_at": time.time(), "status": status}
                        )
                    else:
                        item["attempts"][-1].update(status=status, finished_at=time.time())
                    item.update(
                        status=status,
                        failure_code={
                            "unknown": "delivery_unknown",
                            "not_sent": "delivery_failed",
                        }.get(status),
                    )
                    summarize_delivery(run)
                    self.store.save()

                await self.attempts_dispatcher.deliver(run, channel, event, checkpoint=checkpoint)
            except AutomationError as exc:
                if not target["attempts"]:
                    target.update(status="failed", failure_code=exc.code)
                else:
                    target["failure_code"] = exc.code
                log.warning("automation_delivery_blocked", code=exc.code)
            except asyncio.CancelledError:
                self._recover_delivery(run)
                raise
            summarize_delivery(run)
            self.store.save()

    def _recover_delivery(self, run: dict) -> None:
        for target in run["delivery_targets"].values():
            if target["status"] == "sending":
                target["attempts"][-1].update(status="unknown", finished_at=time.time())
                target.update(status="unknown", failure_code="delivery_unknown")
        summarize_delivery(run)
        self.store.save()

    def record_delivery_receipt(
        self, run_id: str, channel_id: str, attempt_id: str, status: str
    ) -> bool:
        """For authenticated provider adapters only. Never accept browser claims."""
        run = self._run_row(run_id)
        if history_kind(run) != "attempts":
            return False
        target = run.get("delivery_targets", {}).get(channel_id, {})
        attempts = target.get("attempts", [])
        if not attempts or attempts[-1]["id"] != attempt_id:
            return False
        transitions = {
            "unknown": {"accepted", "delivered", "signed", "not_delivered"},
            "accepted": {"delivered", "signed", "not_delivered"},
            "delivered": {"signed"},
        }
        if status not in transitions.get(target["status"], set()):
            return False
        previous_attempt = attempts[-1].copy()
        previous_status = target["status"]
        previous_failure = target.get("failure_code")
        attempts[-1].update(status=status, receipt_at=time.time())
        target.update(
            status=status, failure_code="not_delivered" if status == "not_delivered" else None
        )
        summarize_delivery(run)
        try:
            self.store.save()
        except Exception:
            # A concurrent dispatch still holds references to the other targets.
            attempts[-1].clear()
            attempts[-1].update(previous_attempt)
            target.update(status=previous_status, failure_code=previous_failure)
            summarize_delivery(run)
            log.error("automation_receipt_save_failed")
            raise
        return True

    def reconcile_handoff(self, run_id, channel_id):
        """Read-only provider lookup. This action can never dispatch a retry."""
        row = self._run_row(run_id)
        active = self.tasks.get(run_id)
        self._require_eligible(self._row(row["automation_id"]))
        receipt = row.get("delivery_receipts", {}).get(channel_id)
        if not handoff.affected(self, row) or not receipt or (active and not active.done()):
            raise AutomationError("交接回执不可核实", "delivery_unconfirmed", 409)
        if handoff.needs_lookup(receipt):
            self._confirm_delivery(row, channel_id, receipt)
        targets = row.get("definition_snapshot", {}).get("delivery", {}).get("channel_ids", [])
        if targets and all(
            row["delivery_receipts"].get(cid, {}).get("status") == "delivered" for cid in targets
        ):
            row.update(delivery_status="delivered", delivery_failure_code=None)
            self.store.save()
        return self._public(receipt)

    async def wait_for_idle(self) -> None:
        tasks = list(self.tasks.values())
        if tasks:
            await asyncio.gather(*tasks)

    def _window_due(self, schedule, due, now, minutes):
        """Coalesce missed periods to the latest still-open slot on the original grid."""
        if schedule["kind"] == "interval":
            step = timedelta(minutes=schedule["interval_minutes"])
            latest = due + ((now - due) // step) * step
            return latest if now <= latest + timedelta(minutes=minutes) else latest + step
        # The admission window is at most one day. Search only the open window,
        # retaining local calendar/DST rules even after a long outage.
        start = now - timedelta(minutes=minutes, microseconds=1)
        value = self._next_iso(schedule, max(due, start))
        latest = due if now <= due + timedelta(minutes=minutes) else None
        while value:
            candidate = datetime.fromisoformat(value)
            if candidate > now:
                return latest or candidate
            latest = candidate
            value = self._next_iso(schedule, candidate)
        return latest

    def _tick_ready(self, row):
        now = self.now().astimezone(UTC)
        due = datetime.fromisoformat(row["next_run_at"]).astimezone(UTC)
        if now < due:
            return
        minutes = row["readiness_wait_minutes"]
        following = self._window_due(row["schedule"], due, now, minutes)
        if following != due:
            previous = row.copy()
            if following is None:
                row["readiness_exhausted"] = row["next_run_at"]
            if following and following <= now:
                row.pop("readiness", None)
            elif (row.get("readiness") or {}).get("status") != "ready":
                row["readiness"] = {"status": "blocked", "reason": "deadline_exceeded"}
            row.update(
                next_run_at=following.isoformat() if following else None,
                enabled=following is not None,
                updated_at=time.time(),
            )
            try:
                self.store.save()
            except Exception:
                row.clear()
                row.update(previous)
                raise
        if following and following <= now:
            self._run_ready(row, "schedule", None)

    @research_admission
    async def tick(self, now: datetime | None = None) -> None:
        if getattr(getattr(self.research, "maintenance", None), "transaction", None):
            return
        now = now or self.now()
        cancelled = failure = None
        if self.collection_tick is not None:
            try:
                await self.collection_tick(now)
            except MarketStoreCancelled as exc:
                cancelled = exc
            except Exception as exc:  # noqa: BLE001 - surface after independent schedules.
                failure = exc
        async with self.lock:
            with self.definition_lock:
                for row in self.store.data["automations"].values():
                    scheduled_for = row.get("next_run_at")
                    if (
                        not row.get("enabled")
                        or not self._eligible(row)
                        or not scheduled_for
                        or datetime.fromisoformat(scheduled_for) > now
                    ):
                        continue
                    try:
                        self._tick_plan(row, scheduled_for, now)
                    except MarketStoreCancelled as exc:
                        cancelled = cancelled or exc
                    except (OSError, StoreError) as exc:
                        failure = failure or exc
                        log.warning(
                            "automation_schedule_save_failed",
                            automation_id_digest=_id_digest(row["id"]),
                            error_type=type(exc).__name__,
                        )
                        # The new period may already be durable when its readiness write fails.
                        if row.get("next_run_at") != scheduled_for:
                            self._arm(row, retry=True)
                        continue
                    self._arm(row)

        if cancelled is not None:
            raise cancelled

        if failure is not None:
            raise failure

    def _tick_plan(self, row, scheduled_for, now):
        if "readiness_wait_minutes" in row:
            try:
                self._tick_ready(row)
            except AutomationError as exc:
                if exc.code not in {
                    "delivery_channel_unavailable",
                    "delivery_channel_not_found",
                    "delivery_channel_unconfigured",
                }:
                    raise
                row["readiness"] = {"status": "blocked", "reason": exc.code}
                log.warning("automation_delivery_blocked", code=exc.code)
                self.store.save()
            return
        previous_update = row["updated_at"]
        next_run_at = self._next_iso(row["schedule"], now)
        row.update(
            next_run_at=next_run_at,
            enabled=next_run_at is not None,
            updated_at=time.time(),
        )
        try:
            # Save the advanced schedule and its run snapshot together.
            run = self._admit_run(
                row["id"],
                trigger="schedule",
                scheduled_for=scheduled_for,
                retry_of=None,
            )
        except Exception:
            row.update(next_run_at=scheduled_for, enabled=True, updated_at=previous_update)
            raise
        self._queue_run(run)

    async def start(self) -> None:
        for run in list(self.store.data["automation_runs"].values()):
            automation = self.store.data["automations"].get(run.get("automation_id"))
            # Deletion retains historical runs, never their authority to resume.
            if automation is None:
                continue
            active = self.tasks.get(run["id"])
            if (active is not None and not active.done()) or not self._eligible(automation):
                continue
            if (
                run.get("research_status") == "completed"
                and run["id"] not in self.delivery_retries
                and (run.get("delivery_status") == "pending" or resumable(run))
            ):
                task = asyncio.create_task(
                    self._resume_delivery(run["id"]),
                    name=f"automation-delivery-resume-{run['id']}",
                )
                self.tasks[run["id"]] = task
                continue
            if run.get("research_status") == "completed" and handoff.affected(self, run):
                for cid, receipt in run.get("delivery_receipts", {}).items():
                    if handoff.needs_lookup(receipt):
                        self.reconcile_handoff(run["id"], cid)
            if run.get("research_status") not in ACTIVE_RESEARCH:
                continue
            if (
                run["research_status"] == "queued"
                and handoff.affected(self, run)
                and (
                    run.get("handoff_unsent_session")
                    or not (run.get("session_id") or run.get("report_run_id"))
                )
            ):
                self._queue_run(run)
                continue
            if run.get("session_id") or run.get("report_run_id"):
                task = asyncio.create_task(
                    self._resume(run["id"]), name=f"automation-resume-{run['id']}"
                )
                self.tasks[run["id"]] = task
            else:
                run.update(
                    research_status="interrupted",
                    failure_code="service_restarted",
                    updated_at=time.time(),
                )
        self.store.save()
        resident_env = os.environ.get("RESEARCH_RESIDENT_HOME")
        resident: Path | None = Path(resident_env).expanduser() if resident_env else None
        if resident is None:
            data_home_env = os.environ.get("RESEARCH_DATA_HOME")
            if data_home_env:
                data_root = Path(data_home_env).expanduser()
                store_root = getattr(self.store, "root", None)
                matches_store = True
                if store_root is not None:
                    try:
                        matches_store = (
                            Path(store_root).expanduser().resolve() == data_root.resolve()
                        )
                    except OSError:
                        matches_store = False
                if matches_store:
                    candidate = data_root.parent / "resident"
                    if any(
                        os.path.lexists(candidate / marker)
                        for marker in (
                            "service.json",
                            "deploy-journal.json",
                            "transaction.json",
                            "admission.lock",
                        )
                    ):
                        resident = candidate
        fence_active = resident is not None and (
            os.path.lexists(resident / "transaction.json")
            or os.path.lexists(resident / "deploy-journal.json")
        )
        if not fence_active and resident is not None and os.path.lexists(resident):
            try:
                with admission(root=resident):
                    pass
            except MaintenanceBusy:
                fence_active = True
            except (OSError, RuntimeError):
                log.warning("automation_resident_admission_probe_failed", exc_info=True)
                fence_active = True
        startup_error = None
        if fence_active:
            # Candidate startup must become healthy before the updater releases
            # admission. Retain this task so close() cancels it on rollback.
            self.tasks["resident-startup-tick"] = asyncio.create_task(self.tick(self.now()))
        else:
            try:
                await self.tick(self.now())
            except Exception as exc:  # noqa: BLE001 - rethrow after restoring date jobs.
                startup_error = exc
        if self.scheduler is None:
            from apscheduler.schedulers.asyncio import AsyncIOScheduler

            self.scheduler = AsyncIOScheduler(timezone=UTC)
        if self.scheduler is not False:
            for row in self.store.data["automations"].values():
                self._arm(row, retry=startup_error is not None)
            if not self.scheduler.running:
                self.scheduler.start()
            self.arm_collection()
        if startup_error is not None:
            raise startup_error

    def arm_collection(self):
        """Use the existing APScheduler only after a source plan is explicitly enabled."""
        if (
            self.scheduler in (None, False)
            or self.collection_tick is None
            or self.collection_enabled is None
        ):
            return
        identity = "event-source-collection-heartbeat"
        if self.scheduler.get_job(identity) is not None:
            self.scheduler.remove_job(identity)
        if (
            self.collection_tick is not None
            and self.collection_enabled is not None
            and self.collection_enabled()
        ):
            self.scheduler.add_job(
                self._collection_fire,
                "interval",
                seconds=60,
                id=identity,
                max_instances=1,
                coalesce=True,
                replace_existing=True,
            )
            log.info("event_collection_heartbeat_armed")

    @research_admission
    async def _collection_fire(self):
        if (
            self.collection_tick is not None
            and self.collection_enabled is not None
            and self.collection_enabled()
        ):
            await self.collection_tick(self.now())

    async def close(self) -> None:
        if self.scheduler not in (None, False) and self.scheduler.running:
            self.scheduler.shutdown(wait=False)
        for task in list(self.tasks.values()):
            task.cancel()
        if self.tasks:
            await asyncio.gather(*self.tasks.values(), return_exceptions=True)

    def _arm(self, row: dict, *, retry: bool = False) -> None:
        if self.scheduler in (None, False):
            return
        self._remove_job(row["id"])
        if not self._eligible(row):
            return
        due = row.get("next_run_at")
        if row.get("enabled") and due:
            fire = datetime.fromisoformat(due)
            if "readiness_wait_minutes" in row:
                now = self.now().astimezone(UTC)
                if fire <= now:
                    limit = fire.astimezone(UTC) + timedelta(minutes=row["readiness_wait_minutes"])
                    fire = (
                        min(now + timedelta(minutes=1), limit)
                        if now < limit
                        else now + timedelta(seconds=1)
                    )
            if retry and fire <= self.now():
                fire = self.now() + timedelta(seconds=5)
            self.scheduler.add_job(
                self._scheduled_fire,
                "date",
                id=f"automation:{row['id']}",
                run_date=fire,
                args=[row["id"], due],
                replace_existing=True,
                coalesce=True,
                max_instances=1,
                **(
                    {"misfire_grace_time": None}
                    if _is_research_bot(row) or "readiness_wait_minutes" in row
                    else {}
                ),
            )

    def _remove_job(self, automation_id: str) -> None:
        if self.scheduler in (None, False):
            return
        try:
            self.scheduler.remove_job(f"automation:{automation_id}")
        except Exception as exc:  # noqa: BLE001 - APScheduler owns the exception.
            if type(exc).__name__ != "JobLookupError":
                log.warning(
                    "automation_schedule_remove_failed",
                    automation_id_digest=_id_digest(automation_id),
                    error_type=type(exc).__name__,
                )

    async def _scheduled_fire(self, automation_id: str, scheduled_for: str) -> None:
        row = self.store.data["automations"].get(automation_id)
        if row and row.get("next_run_at") == scheduled_for and self._eligible(row):
            try:
                await self.tick()
            finally:
                # A date job has already left APScheduler, even on maintenance early return.
                current = self.store.data["automations"].get(automation_id)
                if (
                    current is row
                    and current.get("enabled")
                    and current.get("next_run_at") == scheduled_for
                    and self.scheduler not in (None, False)
                    and self.scheduler.get_job(f"automation:{automation_id}") is None
                ):
                    self._arm(current, retry=True)

    @staticmethod
    def _next_iso(schedule: dict, after: datetime) -> str | None:
        from .models import AutomationSchedule

        value = next_occurrence(AutomationSchedule.model_validate(schedule), after)
        return value.isoformat() if value else None

    def _resolve_target(self, kind: str, target_id: str, version: int) -> dict:
        if self.research is None:
            raise AutomationError("研究服务不可用", "automation_unavailable", 503)
        if kind == "dossier_scan":
            from ..dossiers.scans import DossierSignals

            return DossierSignals(self.research).definition(target_id, version)
        if kind in {"skill", "workflow"}:
            selection = self.research.capabilities.selection(target_id, version)
            if selection["kind"] != kind:
                raise AutomationError("能力类型不匹配", "target_kind_conflict", 409)
            return {
                "version": selection["version"],
                "sha256": selection["sha256"],
                "formats": selection.get("default_formats", []),
            }
        manifest = self.research.report_workflows.catalog.manifest(target_id, version)
        payload = manifest.model_dump(mode="json")
        return {
            "version": version,
            "sha256": _canonical_sha(payload),
            "formats": payload.get("delivery", {}).get("formats", []),
        }

    @staticmethod
    def _legacy_schedule(value: dict) -> dict:
        kind = value.get("kind")
        if kind == "once":
            return {
                "kind": "once",
                "timezone": value.get("timezone") or "Asia/Shanghai",
                "once_at": value.get("once_at"),
            }
        if kind == "weekly":
            return {
                "kind": "weekly",
                "timezone": value.get("timezone") or "Asia/Shanghai",
                "weekday": value.get("weekday"),
                "hour": value.get("hour"),
                "minute": value.get("minute"),
            }
        raise AutomationError("旧报告日程不受支持", "schedule_migration_unsupported", 409)

    def _simulate_report_schedule(self, workflow_id: str, schedule: dict, payload: dict) -> dict:
        from ..report_workflows.external_harness import compute_next_run

        now = self.now()
        candidate = self._next_iso(self._legacy_schedule(schedule), now)
        legacy = compute_next_run(schedule, now)
        saved = datetime.fromisoformat(schedule.get("next_run_at") or "")
        if saved.tzinfo is None:
            raise ValueError("missing_schedule_timezone")
        saved_iso = saved.astimezone(UTC).isoformat()
        reason = None
        if schedule.get("owner_id") or payload.get("weekly_production") is not None:
            reason = "schedule_owner_required"
        elif schedule.get("dispatch_mode") not in (None, "local_claw"):
            reason = "schedule_external_dispatch"
        elif not candidate or saved_iso != legacy or candidate != legacy:
            reason = "schedule_time_mismatch"
        elif any(
            row.get("enabled")
            and row["target"]["kind"] == "report_workflow"
            and row["target"]["id"] == workflow_id
            for row in self.store.data["automations"].values()
        ):
            reason = "schedule_already_managed"
        return {
            "eligible": reason is None,
            "reason": reason,
            "saved_next_run_at": saved_iso,
            "legacy_next_run_at": legacy,
            "automation_next_run_at": candidate,
        }

    @_definition_transaction
    def preview_report_schedule_migrations(self) -> dict:
        if self.research is None:
            raise AutomationError("研究服务不可用", "automation_unavailable", 503)
        catalog = self.research.report_workflows.catalog
        from ..report_workflows.models import WorkflowError

        with catalog._exclusive():
            workflows = copy.deepcopy(catalog.data.get("workflows", {}))
        items = []
        for workflow_id, row in workflows.items():
            schedule = row.get("schedule") or {}
            version = row.get("current_version")
            if not schedule.get("enabled") or version is None:
                continue
            try:
                manifest = catalog.manifest(workflow_id, version)
                payload = manifest.model_dump(mode="json")
                normalized = self._legacy_schedule(schedule)
                simulation = self._simulate_report_schedule(workflow_id, schedule, payload)
            except (
                AutomationError,
                WorkflowError,
                OSError,
                ValueError,
                TypeError,
                OverflowError,
            ) as exc:
                items.append(
                    {
                        "workflow_id": workflow_id,
                        "eligible": False,
                        "reason": getattr(exc, "code", "schedule_migration_invalid"),
                    }
                )
                continue
            items.append(
                {
                    "workflow_id": workflow_id,
                    "name": payload.get("name") or workflow_id,
                    "version": version,
                    "schedule": normalized,
                    **simulation,
                }
            )
        return {"items": items}

    @_definition_transaction
    def apply_report_schedule_migrations(self, workflow_ids: Sequence[str]) -> dict:
        if self.research is None:
            raise AutomationError("研究服务不可用", "automation_unavailable", 503)
        catalog = self.research.report_workflows.catalog
        with catalog._exclusive():
            return self._migrate_locked(catalog, workflow_ids)

    def _migrate_locked(self, catalog, workflow_ids: Sequence[str]) -> dict:
        store_before = copy.deepcopy(self.store.data)
        catalog_before = copy.deepcopy(catalog.data)
        created_ids: list[str] = []
        migrated = []
        try:
            for workflow_id in workflow_ids:
                row = catalog.data.get("workflows", {}).get(workflow_id)
                if not row or not (row.get("schedule") or {}).get("enabled"):
                    raise AutomationError(
                        "旧报告日程不存在或未启用", "schedule_migration_not_found", 404
                    )
                version = row.get("current_version")
                if version is None:
                    raise AutomationError("旧报告日程没有可锁定版本", "blocked_version", 409)
                manifest = catalog.manifest(workflow_id, version)
                payload = manifest.model_dump(mode="json")
                body = AutomationCreate.model_validate(
                    {
                        "name": f"{payload.get('name') or workflow_id} · 自动运行",
                        "target_kind": "report_workflow",
                        "target_id": workflow_id,
                        "target_version": version,
                        "target_sha256": _canonical_sha(payload),
                        "input_template": f"执行锁定的报告 Workflow {workflow_id} v{version}",
                        "workspace_id": "research",
                        "output_formats": payload.get("delivery", {}).get("formats", []),
                        "mcp_tools": [],
                        "schedule": self._legacy_schedule(row["schedule"]),
                        "delivery": {"channel_ids": [], "include_attachments": False},
                    }
                )
                simulation = self._simulate_report_schedule(workflow_id, row["schedule"], payload)
                if not simulation["eligible"]:
                    raise AutomationError("旧报告日程无法安全移交", simulation["reason"], 409)
                automation = self.create(body)
                created_ids.append(automation["id"])
                row["schedule"].update(
                    enabled=False,
                    next_run_at=None,
                    migrated_automation_id=automation["id"],
                )
                catalog._save()
                automation = self.enable(automation["id"])
                if automation["next_run_at"] != simulation["automation_next_run_at"]:
                    raise AutomationError("移交时触发时间已变化", "schedule_time_mismatch", 409)
                migrated.append({"workflow_id": workflow_id, "automation_id": automation["id"]})
        except Exception as exc:
            for automation_id in created_ids:
                self._remove_job(automation_id)
            self.store.data = store_before
            catalog.data = catalog_before
            failed = []
            for index, save in (("automation", self.store.save), ("catalog", catalog._save)):
                try:
                    save()
                except Exception as restore_error:  # noqa: BLE001 - always attempt both restores
                    failed.append(index)
                    log.error(
                        "automation_schedule_restore_failed",
                        index=index,
                        error_type=type(restore_error).__name__,
                    )
            log.warning("automation_schedule_migration_failed", error_type=type(exc).__name__)
            if failed:
                raise AutomationError(
                    "日程移交失败，恢复不完整。请核对新旧日程后再重试。",
                    "schedule_recovery_required",
                    500,
                ) from exc
            raise AutomationError(
                "旧报告日程迁移失败；原日程保持不变",
                "schedule_migration_failed",
                409,
            ) from exc
        log.info("automation_schedule_migrated", count=len(migrated), status="completed")
        return {"migrated": migrated}

    @research_admission
    async def _resume(self, run_id: str) -> None:
        row = self._run_row(run_id)
        automation = row.get("definition_snapshot") or self._row(row["automation_id"])
        try:
            self._require_eligible(automation)
            self._recheck_run(automation, row)
            if not handoff.allow_research(self, row, "resume"):
                return
            if self.resume_executor is not None:
                resumed = self.resume_executor(run_id)
                if resumed is not None:
                    await resumed
                    return
            if row.get("report_run_id"):
                if automation["target"]["kind"] != "report_workflow":
                    raise AutomationError(
                        "原生运行关联类型不匹配", "automation_reference_conflict", 409
                    )
                result = await self._monitor_report_run(
                    row["report_run_id"],
                    automation.get("mcp_tools", []),
                    expected_target=automation["target"],
                    automation_run_id=run_id,
                )
            elif row.get("session_id"):
                if automation["target"]["kind"] == "report_workflow":
                    raise AutomationError("缺少报告运行关联", "automation_reference_conflict", 409)
                detail = await self.research.detail(row["session_id"])
                if detail.get("status") not in {
                    "running",
                    "queued",
                    "pending",
                    "waiting",
                    "waiting_input",
                    "waiting_approval",
                    "awaiting_approval",
                    "busy",
                    "cancelling",
                    "completed",
                    "incomplete",
                    "blocked",
                    "failed",
                    "cancelled",
                    "interrupted",
                    "disconnected",
                }:
                    raise AutomationError(
                        "原生任务提交尚未得到证据确认；未重新发送",
                        "native_submission_unconfirmed",
                        409,
                    )
                self._bind_mcp(row["session_id"], automation.get("mcp_tools", []))
                if automation.get("research_task", {}).get("bot") is not None:
                    result = await self._monitor_session(
                        row["session_id"], initial=detail, summary_limit=65536
                    )
                else:
                    result = await self._monitor_session(row["session_id"], initial=detail)
            else:
                raise RuntimeError("automation_resume_reference_missing")
            if automation.get("research_task", {}).get("bot") is not None:
                from ..research_bots import ResearchBots

                ResearchBots(self.research).finish(row, result)
            row.update(
                research_status=result["status"],
                summary=result.get("summary"),
                artifacts=result.get("artifacts", []),
                failure_code=result.get("failure_code"),
                updated_at=time.time(),
            )
            if (
                row["research_status"] == "completed"
                and automation.get("delivery", {}).get("channel_ids")
                and not result.get("suppress_delivery")
            ):
                row["delivery_status"] = "pending"
                if self._needs_window(row):
                    row["correction_required"] = True
            else:
                self.store.save()
        except asyncio.CancelledError:
            if row.get("research_status") == "completed":
                row.update(
                    delivery_status="failed",
                    delivery_failure_code="service_stopped",
                    updated_at=time.time(),
                )
                self.store.save()
            raise
        except MarketStoreCancelled:
            self._cancel_readiness_run(row)
            raise
        except Exception as exc:  # noqa: BLE001 - unresolved recovery becomes interrupted.
            code = getattr(exc, "code", "service_restarted")
            row.update(
                research_status="failed" if code == "bot_result_invalid" else "interrupted",
                failure_code=code,
                updated_at=time.time(),
            )
            self.store.save()
            log.warning("automation_resume_failed", error_type=type(exc).__name__)
        else:
            if row["research_status"] == "completed" and not result.get("suppress_delivery"):
                await self._deliver_completed(automation, row)
        finally:
            self.tasks.pop(run_id, None)
            self._notify_research()

    async def _resume_delivery(self, run_id: str) -> None:
        row = self._run_row(run_id)
        automation = row.get("definition_snapshot") or self._row(row["automation_id"])
        try:
            await self._deliver_completed(automation, row, recovering=True)
        finally:
            self.tasks.pop(run_id, None)
            self._notify_research()

    async def _deliver_completed(self, automation: dict, row: dict, *, recovering=False) -> None:
        """Commit the result and delivery obligation before any external side effect."""
        if not recovering and row.get("delivery_status") == "pending":
            # Retry only the same Store snapshot. A second failure must propagate
            # without changing the research outcome or entering the dispatcher.
            try:
                self.store.save()
            except StoreError as exc:
                log.warning("automation_completion_save_retry", error_type=type(exc).__name__)
                self.store.save()
        try:
            self._recheck_run(automation, row)
            if automation.get("delivery", {}).get("channel_ids"):
                kind = history_kind(row, allow_handoff=handoff.affected(self, row))
                if kind == "attempts" and self.attempts_dispatcher is not None:
                    if "readiness_wait_minutes" in self._row(row["automation_id"]):
                        raise AutomationError("任务已转为受控调度", "delivery_reapproval", 409)
                    await self._deliver_attempts(automation, row)
                    return
                if kind != "receipts":
                    raise AutomationError(
                        "投递历史或适配器不可用，需人工核实", "delivery_unconfirmed", 409
                    )
            try:
                await self._deliver(automation, row)
            except _CorrectionBlocked as exc:
                log.warning("automation_correction_blocked", reason=exc.code)
            except (StoreError, OSError) as exc:
                # Completion and the pending obligation are durable before dispatch. Keep
                # known receipts if possible, otherwise restart from the last saved attempt.
                log.warning(
                    "automation_delivery_save_failed",
                    automation_id_digest=_id_digest(automation["id"]),
                    error_type=type(exc).__name__,
                )
                try:
                    self.store.save()
                except (StoreError, OSError) as retry_error:
                    log.error(
                        "automation_delivery_checkpoint_unavailable",
                        automation_id_digest=_id_digest(automation["id"]),
                        error_type=type(retry_error).__name__,
                    )
        except asyncio.CancelledError:
            # Only an initial attempt proven unsent keeps the delivery obligation.
            # Recovery still checks each target and never inherits retry authority.
            resumable_paused = not row.get("delivery_retry_target") and any(
                receipt.get("status") == "paused"
                and receipt.get("unsent") is True
                and receipt.get("retry_requires_action") is False
                for receipt in row.get("delivery_receipts", {}).values()
            )
            row.update(
                delivery_status="pending" if resumable_paused else "failed",
                delivery_failure_code="service_stopped",
                updated_at=time.time(),
            )
            self._save_cancellation()
            raise
        except MarketStoreCancelled:
            self._cancel_readiness_run(row)
            raise
        except Exception as exc:  # noqa: BLE001 - persist delivery recovery failure.
            row.update(
                delivery_status="failed",
                delivery_failure_code=getattr(exc, "code", "delivery_failed"),
                updated_at=time.time(),
            )
            if isinstance(exc, (StoreError, OSError)) and history_kind(row) == "attempts":
                summarize_delivery(row)
            log.warning(
                "automation_delivery_resume_failed" if recovering else "automation_delivery_failed",
                automation_id_digest=_id_digest(automation["id"]),
                error_type=type(exc).__name__,
            )
            self.store.save()

    @staticmethod
    def _session_summary(detail: dict, limit: int = 4000) -> str | None:
        messages = detail.get("messages") or []
        for item in reversed(messages):
            if item.get("role") == "assistant" and isinstance(item.get("text"), str):
                return item["text"][:limit]
        return None

    async def _monitor_session(
        self, session_id: str, *, initial: dict | None = None, summary_limit: int = 4000
    ) -> dict:
        while True:
            detail = initial if initial is not None else await self.research.detail(session_id)
            initial = None
            status = detail.get("status")
            if detail.get("execution_restricted") is True:
                log.warning("automation_native_child_state_unverified")
                return {
                    "status": "failed",
                    "failure_code": "native_child_state_unverified",
                    "summary": self._session_summary(detail, summary_limit),
                    "artifacts": detail.get("files", []),
                }
            if status == "completed":
                return {
                    "status": "completed",
                    "summary": self._session_summary(detail, summary_limit),
                    "artifacts": detail.get("files", []),
                }
            if status in {"incomplete", "blocked"} and detail.get("can_cancel") is not True:
                log.warning("automation_session_terminal_incomplete", status=status)
                return {
                    "status": "failed",
                    "failure_code": f"session_{status}",
                    "summary": self._session_summary(detail, summary_limit),
                    "artifacts": detail.get("files", []),
                }
            if status in {"failed", "cancelled", "interrupted", "disconnected"}:
                return {
                    "status": "failed" if status == "failed" else "interrupted",
                    "failure_code": f"session_{status}",
                }
            await self.sleep(1)

    async def _monitor_report_run(
        self,
        report_run_id: str,
        tools: Sequence[dict],
        *,
        expected_target: dict | None = None,
        automation_run_id: str | None = None,
    ) -> dict:
        bound_session = None
        while True:
            report = self.research.report_workflows.runtime._run(report_run_id)
            if expected_target is not None and (
                report.get("id") != report_run_id
                or report.get("workflow_id") != expected_target["id"]
                or report.get("version") != expected_target["version"]
            ):
                raise AutomationError(
                    "报告运行不属于锁定任务", "automation_reference_conflict", 409
                )
            if report.get("session_id") and report["session_id"] != bound_session:
                if automation_run_id is not None:
                    await self._checkpoint_report_reference(automation_run_id, report)
                self._bind_mcp(report["session_id"], tools)
                bound_session = report["session_id"]
            status = report.get("status")
            if status == "completed":
                return {
                    "status": "completed",
                    "session_id": report.get("session_id"),
                    "artifacts": report.get("artifacts", []),
                }
            if status not in {
                "queued",
                "preparing_data",
                "running",
                "blocked_approval",
                "validating",
            }:
                return {
                    "status": "failed" if status not in {"cancelled"} else "interrupted",
                    "failure_code": report.get("failure_code") or f"report_{status}",
                    "session_id": report.get("session_id"),
                }
            await self.sleep(1)

    def _bind_mcp(self, session_id: str, tools: Sequence[dict]) -> None:
        for tool in tools:
            self.research.mcp_runtime.authorize_session(
                session_id,
                **{
                    key: tool[key]
                    for key in (
                        "installation_id",
                        "version",
                        "tool_name",
                        "schema_sha256",
                    )
                },
            )
        if tools:
            self.research.mcp_runtime.register_automation_session(session_id, tools)

    async def _execute_native(self, automation: dict, run: dict) -> dict:
        if self.research is None:
            raise AutomationError("研究服务不可用", "automation_unavailable", 503)
        target = automation["target"]
        if target["kind"] == "dossier_scan":
            from ..dossiers.scans import DossierSignals

            return await DossierSignals(self.research).scheduled(target["id"], run["id"])
        if target["kind"] == "report_workflow":
            runtime = self.research.report_workflows.runtime
            existing_reports = set(runtime.catalog.data["runs"])
            returned = await runtime.start_run(
                target["id"], trigger="automation", version=target["version"]
            )
            report_id = returned.get("id")
            if not isinstance(report_id, str) or not report_id:
                raise AutomationError("缺少可信报告运行关联", "automation_reference_invalid", 409)
            if report_id in existing_reports or report_id not in runtime.catalog.data["runs"]:
                raise AutomationError(
                    "报告运行未证明为本次创建", "automation_reference_conflict", 409
                )
            report = runtime._run(report_id)
            if report.get("id") != report_id or report.get("trigger") != "automation":
                raise AutomationError("报告运行归属无法确认", "automation_reference_conflict", 409)
            await self._checkpoint_report_reference(run["id"], report, newly_created=True)
            result = await self._monitor_report_run(
                report["id"],
                automation["mcp_tools"],
                expected_target=target,
                automation_run_id=run["id"],
            )
            return {
                **result,
                "session_id": result.get("session_id") or report.get("session_id"),
                "report_run_id": report["id"],
            }
        bot = automation.get("research_task", {}).get("bot")
        bot_prompt = None
        bot_service = None
        if bot is not None:
            from ..research_bots import ResearchBots

            bot_service = ResearchBots(self.research)
            actual_run = self._run_row(run["id"])
            if actual_run.get("bot_fingerprint") and handoff.affected(self, actual_run):
                # Frozen source material must not be fetched again under a new identity.
                actual_run["handoff_steps"]["prepare"] = {
                    "paused": "frozen_materials_review_required",
                    "version": actual_run["definition_version"],
                }
                actual_run["research_status"] = "queued"
                self.store.save()
                raise handoff.Paused
            bot_prompt = await bot_service.prepare(automation, actual_run)
            if bot_prompt is None:
                return {
                    "status": "completed",
                    "summary": "没有新的匹配资讯，未调用模型",
                    "suppress_delivery": True,
                }
        actual_run = self._run_row(run["id"])
        if bot is not None and not handoff.allow_research(self, actual_run, "create_session"):
            actual_run["research_status"] = "queued"
            self.store.save()
            raise handoff.Paused
        if actual_run.get("handoff_unsent_session") and actual_run.get("session_id"):
            session = {"id": actual_run["session_id"]}
        elif target["kind"] == "research_task":
            session = await self.research.create_automation_research_session(
                automation["name"],
                automation["research_task"],
                **(
                    {"model_profile_id": automation["model_profile_id"]}
                    if "model_profile_id" in automation
                    else {}
                ),
            )
        else:
            session = await self.research.create("claw", f"{automation['name']} · Automation")
        session_id = session.get("id")
        self._persist_native_reference(run["id"], session_id=session_id)
        if not handoff.allow_research(self, actual_run, "submit"):
            actual_run.update(handoff_unsent_session=True, research_status="queued")
            self.store.save()
            raise handoff.Paused
        if actual_run.pop("handoff_unsent_session", False):
            self.store.save()
        self._bind_mcp(session_id, automation["mcp_tools"])
        arguments = {"formats": automation["output_formats"]}
        prompt = automation["input_template"]
        if bot_service is not None:
            prompt = bot_prompt
            arguments["_research_bot_run_id"] = run["id"]
        if target["kind"] == "research_task":
            arguments["tool_ids"] = automation["research_task"]["approved_tools"]
            prompt += "\n\n输出要求：" + automation["research_task"]["output_requirements"]
            timezone = automation["schedule"]["timezone"]
            executed_at = self.now().astimezone(ZoneInfo(timezone))
            formats = ", ".join(automation["output_formats"]) or "仅对话回复（未请求文件格式）"
            prompt += (
                f"\n\n本次实际执行时间：{executed_at.isoformat()}；时区：{timezone}。"
                "“今日”以该实际执行日期为准，不得沿用历史样例日期。"
                "收盘前执行时不得声称当日已经收盘；交易状态与数据日期须依实际可核对来源标注，"
                "无法核实时明确写未取得或受限，不得编造收盘数据。"
                f"\n只生成明确请求的文件格式：{formats}；文件写入本会话 outputs/ 目录。"
                "不得额外生成未请求的格式；不得枚举 cwd 或宿主目录、扫描主机文件、"
                "读取会话范围外的文件。仅使用已批准资料范围及工具完成任务。"
            )
            if (
                automation["output_formats"]
                and "research_run_script" in automation["research_task"]["approved_tools"]
            ):
                prompt += (
                    "\n文件交付顺序：完成必要取证后，立即调用 research_run_script 生成实际文件，"
                    "再用同一工具读回核对内容，最后才发最终答复。"
                    "联网检索控制在四轮内；取不到的专业数据写明缺口，不要反复重试不可用工具。"
                    "Markdown 可直接用 Path('outputs/报告.md').write_text(完整正文, encoding='utf-8')。"
                    "所有请求章节应有真实内容或具体缺口；不要写空白占位文件。"
                    "没有收到生成工具的成功结果就不能宣称文件已交付，也不能以‘现在生成文件’的承诺结束。"
                )
        else:
            arguments.update(capability_id=target["id"], capability_version=target["version"])
        admission = await self.research.send(
            session_id,
            prompt,
            f"automation:{run['id']}",
            **arguments,
        )
        if not isinstance(admission, dict) or admission.get("accepted") is not True:
            raise AutomationError(
                "原生任务提交尚未确认；未继续监控或重新发送",
                "native_submission_unconfirmed",
                409,
            )
        result = (
            await self._monitor_session(session_id, summary_limit=65536)
            if bot_service
            else await self._monitor_session(session_id)
        )
        if bot_service is not None:
            bot_service.finish(self._run_row(run["id"]), result)
        return {**result, "session_id": session_id}
