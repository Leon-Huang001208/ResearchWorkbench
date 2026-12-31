"""Legacy report workflow schedule migration preview and application mixin."""

from __future__ import annotations

import copy
from collections.abc import Sequence
from datetime import UTC, datetime

from ..models import AutomationCreate, AutomationError
from ._common import _canonical_sha, _definition_transaction, _facade


class MigrationMixin:
    """Preview and atomically migrate legacy report workflow schedules into AutomationService."""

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
        from ...report_workflows.external_harness import compute_next_run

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
        from ...report_workflows.models import WorkflowError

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
        svc = _facade()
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
                    svc.log.error(
                        "automation_schedule_restore_failed",
                        index=index,
                        error_type=type(restore_error).__name__,
                    )
            svc.log.warning("automation_schedule_migration_failed", error_type=type(exc).__name__)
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
        svc.log.info("automation_schedule_migrated", count=len(migrated), status="completed")
        return {"migrated": migrated}
