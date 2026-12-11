"""Product facade for report Workflow packages, runs, schedules, and migration."""

from __future__ import annotations

import builtins
import copy
import json
import os
import shutil
import stat
import tempfile
import time
from contextlib import suppress
from pathlib import Path

import yaml
from pydantic import ValidationError

from core.observability import get_logger

from .catalog import ReportWorkflowService
from .external_harness import ExternalHarnessCoordinator
from .migration import ReportWorkflowMigration
from .models import ReportWorkflowManifest, WorkflowError
from .owner import resolve_primary_owner
from .runtime import ReportWorkflowRuntime, _public_metadata
from .workbook import WorkbookRefreshService

log = get_logger(__name__)
_SAFE_READINESS_CODES = {"unsupported_platform", "xlwings_missing"}


class ReportWorkflowManager:
    """Expose stable product operations without weakening the package boundary."""

    def __init__(self, service) -> None:
        self.service = service
        self.catalog = ReportWorkflowService(service.store.root)
        self.refresh = WorkbookRefreshService()
        self.runtime = ReportWorkflowRuntime(service, self.catalog, self.refresh)
        self.harness = ExternalHarnessCoordinator(service, self.catalog, self.runtime)
        self.migration = ReportWorkflowMigration(self.catalog)
        self._probes: dict[str, dict] = {}

    async def start(self) -> None:
        try:
            self.migration.upgrade_all_v2()
        except WorkflowError as exc:
            log.warning("report_workflow_v2_upgrade_failed", code=exc.code)
        await self.runtime.start()

    async def close(self) -> None:
        await self.runtime.close()

    def _row(self, workflow_id: str) -> dict:
        return self.catalog._row(workflow_id)

    @staticmethod
    def _public_artifact(item: dict) -> dict:
        return _public_metadata(item)

    @staticmethod
    def _remove_tree_safe(path: Path, boundary: Path) -> None:
        if not path.exists() and not path.is_symlink():
            return
        if path.is_symlink():
            raise WorkflowError("Workflow 目录不能是符号链接", "unsafe_workflow_path", 409)
        resolved = path.resolve(strict=True)
        boundary_resolved = boundary.resolve(strict=True)
        if resolved == boundary_resolved or not resolved.is_relative_to(boundary_resolved):
            raise WorkflowError("Workflow 目录超出安全边界", "unsafe_workflow_path", 409)

        def _chmod_and_retry(func, target, _exc_info):
            with suppress(OSError):
                os.chmod(target, stat.S_IRWXU)
            with suppress(OSError):
                parent = os.path.dirname(target)
                if parent:
                    os.chmod(parent, stat.S_IRWXU)
            func(target)

        shutil.rmtree(resolved, onerror=_chmod_and_retry)

    def _order_map(self) -> dict[str, int]:
        raw_order = self.catalog.data.get("workflow_order")
        if not isinstance(raw_order, list):
            return {}
        return {
            str(wid): idx
            for idx, wid in enumerate(raw_order)
            if isinstance(wid, str) and wid in self.catalog.data.get("workflows", {})
        }

    def summary(self, workflow_id: str) -> dict:
        from datetime import UTC, datetime

        row = self._row(workflow_id)
        draft = row["draft_manifest"]
        latest_run = None
        latest_run_id = row.get("latest_run")
        if latest_run_id in self.catalog.data.get("runs", {}):
            latest_run = self.runtime.public_run(
                copy.deepcopy(self.catalog.data["runs"][latest_run_id])
            )
        is_due, due_reason, pending = self.harness._schedule_due_info(
            workflow_id, row, datetime.now(UTC)
        )
        schedule = row.get("schedule") or {}
        current_ver = row.get("current_version")
        effective_manifest = draft
        if current_ver is not None:
            with suppress(WorkflowError):
                effective_manifest = json.loads(
                    self.catalog.manifest(workflow_id, int(current_ver)).model_dump_json()
                )
        blocks = effective_manifest.get("blocks") or []
        resources = effective_manifest.get("resources") or []
        workflow_runs = sorted(
            (
                item
                for item in self.catalog.data.get("runs", {}).values()
                if item.get("workflow_id") == workflow_id
            ),
            key=lambda item: float(item.get("created_at") or 0),
            reverse=True,
        )
        run_count = len(workflow_runs)
        recent_runs = [
            {
                "id": str(r.get("id") or ""),
                "status": str(r.get("status") or ""),
                "period_label": str(r.get("period_label") or ""),
                "finalization_status": str(r.get("finalization_status") or ""),
                "updated_at": r.get("updated_at"),
            }
            for r in workflow_runs[:5]
        ]
        blueprint = self.harness.extract_blueprint(workflow_id)
        step_channels: list[str] = []
        for step in blueprint["workflow_steps"]:
            for ch in step.get("channels") or []:
                if ch and ch not in step_channels:
                    step_channels.append(ch)
        cb = blueprint["content_blueprint"]
        _SKIP_PREVIEW_TITLES = {"开始日期", "结束日期", "year", "month", "date", "日期"}
        content_titles = [
            str(b.get("title") or "").strip()
            for b in blocks
            if isinstance(b, dict)
            and str(b.get("title") or "").strip()
            and str(b.get("title") or "").strip().lower() not in _SKIP_PREVIEW_TITLES
        ]
        if not content_titles:
            content_titles = [
                str(b.get("title") or "").strip()
                for b in blocks
                if isinstance(b, dict) and str(b.get("title") or "").strip()
            ]
        order_map = self._order_map()
        display_name = str(
            row.get("display_name") or effective_manifest.get("name") or draft["name"]
        ).strip()
        return {
            "id": workflow_id,
            "name": display_name,
            "sort_order": order_map.get(workflow_id),
            "description": effective_manifest.get("description", draft.get("description", "")),
            "status": row.get("status", "draft"),
            "current_version": current_ver,
            "version_count": len(row.get("versions", {})),
            "execution_mode": effective_manifest.get("execution_mode", "external_harness"),
            "institute_group": effective_manifest.get("institute_group", ""),
            "skill_ids": list(effective_manifest.get("skill_ids") or []),
            "datahub_tools": list(effective_manifest.get("datahub_tools") or []),
            "delivery_formats": effective_manifest.get("delivery", {}).get("formats", []),
            "providers": [item["provider"] for item in effective_manifest.get("providers", [])],
            "block_count": len(blocks),
            "block_titles": content_titles[:4],
            "resource_count": len(resources),
            "historical_count": len(row.get("historical_artifacts") or []),
            "run_count": run_count,
            "recent_runs": recent_runs,
            "step_count": len(blueprint["workflow_steps"]),
            "channels": step_channels[:6],
            "chart_count": len(cb.get("charts") or []),
            "table_count": len(cb.get("tables") or []),
            "narrative_count": len(cb.get("narratives") or []),
            "schedule_kind": schedule.get("kind", "manual"),
            "schedule_enabled": bool(schedule.get("enabled")),
            "dispatch_mode": schedule.get("dispatch_mode") or "mcp_pull",
            "next_run_at": schedule.get("next_run_at"),
            "is_due": is_due,
            "due_reason": due_reason,
            "pending_run_count": len(pending),
            "latest_run": latest_run,
            "updated_at": row.get("updated_at"),
        }

    def list(self) -> list[dict]:
        with self.catalog._exclusive():
            items = [self.summary(workflow_id) for workflow_id in self.catalog.data["workflows"]]
        return sorted(
            items,
            key=lambda item: (
                0 if isinstance(item.get("sort_order"), int) else 1,
                item["sort_order"] if isinstance(item.get("sort_order"), int) else 0,
                item["name"],
                item["id"],
            ),
        )

    def detail(self, workflow_id: str) -> dict:
        row = self._row(workflow_id)
        blueprint = self.harness.extract_blueprint(workflow_id)
        return {
            **self.summary(workflow_id),
            "draft": row["draft_manifest"],
            "versions": self.versions(workflow_id),
            "schedule": self.runtime.schedule(workflow_id),
            "migration": row.get("migration"),
            "migration_conflict": row.get("migration_conflict"),
            "historical_artifacts": [
                self._public_artifact(item) for item in row.get("historical_artifacts", [])
            ],
            "providers_status": self.provider_status(),
            "runs": self.runtime.runs(workflow_id),
            "weekly_production": self.weekly_production_status(workflow_id),
            "workflow_steps": blueprint["workflow_steps"],
            "workbook_policies_detail": blueprint["workbook_policies_detail"],
            "content_blueprint": blueprint["content_blueprint"],
        }

    def require_weekly_owner(self, expected_owner_id: str | None = None) -> dict:
        return resolve_primary_owner(self.service, expected_owner_id)

    def weekly_production_status(self, workflow_id: str) -> dict | None:
        if workflow_id != "huaan-etf-weekly":
            return None
        row = self._row(workflow_id)
        versions = self.versions(workflow_id)
        current = next((item for item in versions if item.get("current")), {})
        policy = current.get("manifest", {}).get("weekly_production")
        prepared = next(
            (
                item["version"]
                for item in reversed(versions)
                if item.get("manifest", {}).get("weekly_production")
            ),
            None,
        )
        try:
            self.require_weekly_owner()
            owner_status = "ready"
        except WorkflowError:
            owner_status = "weekly_owner_unavailable"
        try:
            from ..datahub.providers_wind_api import WindClientAPIProvider

            selected_source = (policy or {}).get("data_source", "wind_client_api")
            if selected_source == "wind_excel":
                from ..datahub.providers_wind_excel_weekly import WindExcelWeeklyProvider

                readiness = WindExcelWeeklyProvider().readiness()
            else:
                readiness = WindClientAPIProvider().readiness()
            provider = {
                "status": (
                    "unverified" if readiness.get("dependency_ready") else "blocked_dependency"
                ),
                "code": readiness.get("code"),
            }
        except ImportError:
            provider = {"status": "blocked_dependency", "code": "wind_api_unavailable"}
        runs = self.runtime.runs(workflow_id)
        return {
            "enabled": bool(policy),
            "policy_id": (policy or {}).get("policy_id"),
            "data_source": (policy or {}).get("data_source", "wind_client_api"),
            "prepared_version": prepared if prepared != row.get("current_version") else None,
            "owner_status": owner_status,
            "provider": provider,
            "latest": runs[0] if runs else None,
            "schedule_defaults": {
                "kind": "weekly",
                "enabled": False,
                "timezone": "Asia/Shanghai",
                "weekday": 4,
                "hour": 15,
                "minute": 30,
            },
        }

    def prepare_weekly_production(self, workflow_id: str) -> dict:
        """Create an explicit unpublished successor; never mutate a published package."""
        if workflow_id != "huaan-etf-weekly":
            raise WorkflowError(
                "该生产合同仅适用于华安 ETF 周报", "weekly_policy_not_supported", 409
            )
        self.require_weekly_owner()
        with self.catalog._exclusive():
            self.runtime.assert_not_active(workflow_id)
            draft = copy.deepcopy(self._row(workflow_id)["draft_manifest"])
            news_titles = {
                "中国宏观",
                "人工智能",
                "电子",
                "航天",
                "电力设备新能源",
                "消费",
                "金融地产",
                "医药生物",
                "海外市场",
                "港股科技",
                "港股央企红利",
                "美国",
                "欧洲",
                "日本",
                "美国新闻",
                "欧洲新闻",
                "黄金",
                "原油",
            }
            draft["weekly_production"] = {
                "policy_id": "huaan-etf-weekly-v1",
                "data_source": "wind_excel",
                "news_block_ids": [
                    item["id"]
                    for item in draft.get("blocks", [])
                    if item.get("kind") == "narrative" and item.get("title") in news_titles
                ],
            }
            for block in draft.get("blocks", []):
                if block.get("title") in {"开始日期", "结束日期"}:
                    block["kind"] = "workbook"
            draft["minimum_subagents"] = 0
            draft["schedule"] = {
                "kind": "weekly",
                "enabled": False,
                "timezone": "Asia/Shanghai",
                "weekday": 4,
                "hour": 15,
                "minute": 30,
            }
            self.update_draft(workflow_id, manifest=draft)
            self.create_version(workflow_id)
        log.info("report_weekly_production_version_prepared", workflow_id=workflow_id)
        return self.detail(workflow_id)

    def create_draft(self, body: dict) -> dict:
        with self.catalog._exclusive():
            manifest = self.catalog.create_draft(body)
            row = self._row(manifest.workflow_id)
            row.update(status="draft", created_at=time.time(), updated_at=time.time())
            self.catalog._save()
        return self.detail(manifest.workflow_id)

    @staticmethod
    def _atomic_yaml(path: Path, value: dict) -> None:
        fd, temporary = tempfile.mkstemp(prefix="draft-", dir=path.parent)
        try:
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as stream:
                    yaml.safe_dump(value, stream, allow_unicode=True, sort_keys=False)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.replace(temporary, path)
            except (OSError, yaml.YAMLError) as exc:
                raise WorkflowError("Workflow 草稿无法保存", "workflow_unavailable", 503) from exc
        finally:
            if os.path.exists(temporary):
                with suppress(OSError):
                    os.unlink(temporary)

    def update_draft(
        self,
        workflow_id: str,
        *,
        manifest: dict | None = None,
        workflow: dict | None = None,
        validation: dict | None = None,
    ) -> dict:
        with self.catalog._exclusive():
            self.runtime.assert_not_active(workflow_id)
            row = self._row(workflow_id)
            draft = self.catalog._draft(workflow_id)
            if manifest is not None:
                try:
                    value = ReportWorkflowManifest.model_validate(manifest)
                except ValidationError as exc:
                    raise WorkflowError(
                        "Workflow manifest 不符合契约", "invalid_manifest", 422
                    ) from exc
                if value.workflow_id != workflow_id:
                    raise WorkflowError("Workflow 草稿归属不一致", "invalid_manifest", 422)
                row["draft_manifest"] = json.loads(
                    value.model_copy(update={"resources": []}).model_dump_json()
                )
                row["display_name"] = value.name
            if workflow is not None:
                if not isinstance(workflow.get("steps", []), list):
                    raise WorkflowError("Workflow 步骤必须是列表", "invalid_workflow", 422)
                self._atomic_yaml(draft / "workflow.yaml", workflow)
            if validation is not None:
                self._atomic_yaml(draft / "validation.yaml", validation)
            row["updated_at"] = time.time()
            self.catalog._save()
        return self.detail(workflow_id)

    def rename(self, workflow_id: str, name: str) -> dict:
        clean_name = str(name or "").strip()
        if not clean_name or len(clean_name) > 160:
            raise WorkflowError("报告名称不能为空且不超过 160 字", "invalid_name", 422)
        with self.catalog._exclusive():
            row = self._row(workflow_id)
            row["display_name"] = clean_name
            draft_manifest = copy.deepcopy(row.get("draft_manifest") or {})
            if draft_manifest:
                draft_manifest["name"] = clean_name
                row["draft_manifest"] = draft_manifest
                with suppress(WorkflowError):
                    draft_dir = self.catalog._draft(workflow_id)
                    self._atomic_yaml(draft_dir / "manifest.yaml", draft_manifest)
            row["updated_at"] = time.time()
            self.catalog._save()
            log.info("report_workflow_renamed", workflow_id=workflow_id, display_name=clean_name)
        return self.detail(workflow_id)

    def reorder(self, workflow_ids: builtins.list[str]) -> builtins.list[dict]:
        with self.catalog._exclusive():
            workflows = self.catalog.data.get("workflows", {})
            seen: set[str] = set()
            normalized: builtins.list[str] = []
            for wid in workflow_ids:
                key = str(wid or "").strip()
                if key in workflows and key not in seen:
                    seen.add(key)
                    normalized.append(key)
            existing_order = self.catalog.data.get("workflow_order")
            if isinstance(existing_order, list):
                for wid in existing_order:
                    if wid in workflows and wid not in seen:
                        seen.add(wid)
                        normalized.append(wid)
            for wid in sorted(workflows):
                if wid not in seen:
                    seen.add(wid)
                    normalized.append(wid)
            self.catalog.data["workflow_order"] = normalized
            self.catalog._save()
            log.info("report_workflows_reordered", count=len(normalized))
        return self.list()

    def delete(self, workflow_id: str) -> dict:
        with self.catalog._exclusive():
            self._row(workflow_id)
            self.runtime.assert_not_active(workflow_id)
            runs = self.catalog.data.get("runs", {})
            removed_run_ids = [
                run_id
                for run_id, run in list(runs.items())
                if isinstance(run, dict) and run.get("workflow_id") == workflow_id
            ]
            self.catalog.data["workflows"].pop(workflow_id, None)
            if isinstance(self.catalog.data.get("workflow_order"), list):
                self.catalog.data["workflow_order"] = [
                    wid for wid in self.catalog.data["workflow_order"] if wid != workflow_id
                ]
            for run_id in removed_run_ids:
                runs.pop(run_id, None)
            self.catalog._save()
            self._remove_tree_safe(self.catalog.root / workflow_id, self.catalog.root)
            runs_root = self.catalog.root / "runs"
            for run_id in removed_run_ids:
                with suppress(WorkflowError, OSError):
                    self._remove_tree_safe(runs_root / run_id, runs_root)
            log.info(
                "report_workflow_deleted",
                workflow_id=workflow_id,
                removed_runs=len(removed_run_ids),
            )
        return {"deleted": workflow_id, "items": self.list()}

    def copy(self, workflow_id: str, new_id: str, name: str, version: int | None = None) -> dict:
        with self.catalog._exclusive():
            source = self._row(workflow_id)
            selected = version or source.get("current_version")
            if selected is None:
                raise WorkflowError("Workflow 尚无可复制版本", "version_required", 409)
            manifest = self.catalog.manifest(workflow_id, selected)
            copied = json.loads(manifest.model_dump_json())
            copied.update(workflow_id=new_id, name=name, version=1, resources=[])
            self.catalog.create_draft(copied)
            source_root = self.catalog._version_path(workflow_id, selected)
            draft = self.catalog._draft(new_id)
            for filename in ("workflow.yaml", "validation.yaml"):
                self._atomic_yaml(
                    draft / filename,
                    yaml.safe_load((source_root / filename).read_text(encoding="utf-8")),
                )
            for resource in manifest.resources:
                if resource.path in {"workflow.yaml", "validation.yaml"}:
                    continue
                self.catalog.upload_resource(
                    new_id,
                    resource.path,
                    self.catalog.resource_path(workflow_id, selected, resource.path).read_bytes(),
                )
            row = self._row(new_id)
            row.update(status="draft", created_at=time.time(), updated_at=time.time())
            self.catalog._save()
        return self.detail(new_id)

    def versions(self, workflow_id: str) -> builtins.list[dict]:
        row = self._row(workflow_id)
        items = []
        for value in sorted(row.get("versions", {}), key=int):
            version = int(value)
            manifest = self.catalog.manifest(workflow_id, version)
            items.append(
                {
                    "version": version,
                    "published": bool(row["versions"][value].get("published")),
                    "current": row.get("current_version") == version,
                    "manifest": json.loads(manifest.model_dump_json()),
                }
            )
        return items

    def create_version(self, workflow_id: str) -> dict:
        with self.catalog._exclusive():
            self.runtime.assert_not_active(workflow_id)
            manifest = self.catalog.create_version(workflow_id)
            row = self._row(workflow_id)
            row["updated_at"] = time.time()
            self.catalog._save()
        return json.loads(manifest.model_dump_json())

    def publish(self, workflow_id: str, version: int) -> dict:
        with self.catalog._exclusive():
            self.runtime.assert_not_active(workflow_id)
            if self.catalog.manifest(workflow_id, version).weekly_production is not None:
                self.require_weekly_owner()
            self.catalog.publish_version(workflow_id, version)
            row = self._row(workflow_id)
            row.update(status="enabled", updated_at=time.time())
            self.catalog._save()
        return self.detail(workflow_id)

    def rollback(self, workflow_id: str, version: int) -> dict:
        with self.catalog._exclusive():
            self.runtime.assert_not_active(workflow_id)
            self.catalog.rollback_version(workflow_id, version)
            row = self._row(workflow_id)
            row.update(status="enabled", updated_at=time.time())
            self.catalog._save()
        return self.detail(workflow_id)

    def disable(self, workflow_id: str) -> dict:
        with self.catalog._exclusive():
            self.runtime.assert_not_active(workflow_id)
            row = self._row(workflow_id)
            row.update(status="disabled", updated_at=time.time())
            self.catalog._save()
        return self.detail(workflow_id)

    def resource(self, workflow_id: str, version: int, path: str) -> Path:
        return self.catalog.resource_path(workflow_id, version, path)

    def upload_resource(self, workflow_id: str, path: str, raw: bytes) -> dict:
        with self.catalog._exclusive():
            self.runtime.assert_not_active(workflow_id)
            resource = self.catalog.upload_resource(workflow_id, path, raw)
            row = self._row(workflow_id)
            row["updated_at"] = time.time()
            self.catalog._save()
        return resource.model_dump(mode="json")

    def provider_status(self) -> builtins.list[dict]:
        items = []
        for provider_id, provider in sorted(self.refresh.providers.items()):
            if provider_id == "datahub":
                continue
            readiness = self._dependency_readiness(provider_id, provider)
            dependency_ready = readiness["ready"]
            probes = [
                value for value in self._probes.values() if value.get("provider") == provider_id
            ]
            latest = max(probes, key=lambda value: value.get("checked_at", 0), default=None)
            items.append(
                {**latest, "probe_id": latest["id"], "id": provider_id}
                if latest
                else {
                    "id": provider_id,
                    "ready": False,
                    "integration_state": "ready" if dependency_ready else "blocked_dependency",
                    "health": "untested",
                    "code": "needs_probe" if dependency_ready else readiness["code"],
                }
            )
        return items

    @staticmethod
    def _dependency_readiness(provider_id: str, provider) -> dict:
        try:
            readiness = provider.readiness()
        except Exception as exc:  # noqa: BLE001 - provider errors must stay content-free.
            log.warning(
                "report_provider_dependency_check_failed",
                provider=provider_id,
                error_type=type(exc).__name__,
            )
            return {"ready": False, "code": "provider_dependency_check_failed"}
        ready = bool(readiness.get("ready"))
        if ready:
            return {"ready": True, "code": None}
        code = str(readiness.get("code") or "provider_dependency_unavailable")
        if code not in _SAFE_READINESS_CODES:
            code = "provider_dependency_unavailable"
        return {"ready": False, "code": code}

    def probe(self, provider_id: str, key: str) -> dict:
        name = f"{provider_id}:{key}"
        if name in self._probes:
            return self._probes[name]
        provider = self.refresh.providers.get(provider_id)
        if provider is None or provider_id == "datahub":
            raise WorkflowError("Excel Provider 不存在", "provider_not_found", 404)
        readiness = self._dependency_readiness(provider_id, provider)
        dependency_ready = readiness["ready"]
        started = time.monotonic()
        candidate = None
        if dependency_ready:
            with self.catalog._exclusive():
                for workflow_id, row in sorted(self.catalog.data["workflows"].items()):
                    version = row.get("current_version")
                    if row.get("status") != "enabled" or version is None:
                        continue
                    manifest = self.catalog.manifest(workflow_id, int(version))
                    for policy in manifest.workbook_policies:
                        if any(item.provider.value == provider_id for item in policy.providers):
                            candidate = (workflow_id, int(version), policy)
                            break
                    if candidate:
                        break
        probe_result = None
        if candidate is not None:
            workflow_id, version, policy = candidate
            source = self.catalog.resource_path(workflow_id, version, policy.workbook)
            try:
                with tempfile.TemporaryDirectory(
                    prefix=f"provider-probe-{provider_id}-", dir=self.service.store.root
                ) as temporary:
                    probe_result = self.refresh.refresh(
                        source,
                        Path(temporary),
                        policy,
                    )
            except (OSError, WorkflowError) as exc:
                log.warning(
                    "report_provider_probe_failed",
                    provider=provider_id,
                    error_type=type(exc).__name__,
                )
        result = {
            "id": name,
            "provider": provider_id,
            "ready": bool(probe_result and probe_result.status.value == "ready"),
            "integration_state": "ready" if dependency_ready else "blocked_dependency",
            "health": (
                "healthy"
                if probe_result and probe_result.status.value == "ready"
                else (
                    "unavailable"
                    if probe_result
                    else "unverified" if dependency_ready else "unavailable"
                )
            ),
            "code": (
                None
                if probe_result and probe_result.status.value == "ready"
                else (
                    probe_result.code
                    if probe_result
                    else "provider_health_unverified" if dependency_ready else readiness["code"]
                )
            ),
            "checked_at": time.time(),
            "duration_ms": round((time.monotonic() - started) * 1000),
        }
        self._probes[name] = result
        return result

    def migrate_legacy(self, *, dry_run: bool = True) -> dict:
        """Import only from the configured project asset root.

        The HTTP API intentionally does not accept a filesystem path. This keeps
        a local migration action from becoming an arbitrary host-file reader.
        """

        configured = os.environ.get("RESEARCH_REPORT_MIGRATION_SOURCE")
        if configured:
            source = Path(configured)
        else:
            managed = self.service.store.root / "report-projects"
            if self._managed_report_projects_available(managed):
                return self._migrate_managed_report_projects(managed, dry_run=dry_run)
            project_root = Path(
                os.environ.get("RESEARCH_PROJECT_ROOT", str(Path(__file__).resolve().parents[3]))
            )
            source = project_root / "report_projects"
        return self.migration.migrate(source, dry_run=dry_run)

    @staticmethod
    def _managed_report_projects_available(root: Path) -> bool:
        expected = {
            "huaan-etf-weekly",
            "chinext-50-weekly",
            "huaan-etf-compass",
            "ai-weekly",
        }
        if root.is_symlink() or not root.is_dir():
            return False
        return any(
            (root / workflow_id / "versions" / "1" / "assets").is_dir() for workflow_id in expected
        )

    @staticmethod
    def _hardlink_tree(source: Path, target: Path) -> None:
        if source.is_symlink() or not source.is_dir():
            raise WorkflowError("已管理的旧报告资源不可读取", "migration_source_invalid", 422)
        try:
            source_root = source.resolve(strict=True)
            target.mkdir(parents=True, exist_ok=True)
            for item in sorted(source.rglob("*")):
                if item.is_symlink():
                    raise WorkflowError(
                        "已管理的旧报告资源包含链接",
                        "migration_source_invalid",
                        422,
                    )
                resolved = item.resolve(strict=True)
                try:
                    relative = resolved.relative_to(source_root)
                except ValueError as exc:
                    raise WorkflowError(
                        "已管理的旧报告资源越界",
                        "migration_source_invalid",
                        422,
                    ) from exc
                destination = target / relative
                if item.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                elif item.is_file():
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    os.link(item, destination)
                else:
                    raise WorkflowError(
                        "已管理的旧报告资源类型不受支持",
                        "migration_source_invalid",
                        422,
                    )
        except WorkflowError:
            raise
        except OSError as exc:
            raise WorkflowError(
                "已管理的旧报告资源无法建立迁移视图",
                "migration_staging_unavailable",
                503,
            ) from exc

    def _migrate_managed_report_projects(self, root: Path, *, dry_run: bool) -> dict:
        """Expose the already-copied legacy store through the strict importer.

        A hard-link staging view keeps the existing importer as the only parser and
        validation boundary without duplicating the large historical artifact set.
        The view is removed after each attempt; the managed source remains untouched.
        """

        names = {
            "huaan-etf-weekly": "华安ETF周报",
            "chinext-50-weekly": "创业板50周报",
            "huaan-etf-compass": "华安ETF投资风向标",
            "ai-weekly": "AI周报",
        }
        try:
            with tempfile.TemporaryDirectory(
                prefix="report-workflow-migration-", dir=self.service.store.root
            ) as temporary:
                staging = Path(temporary)
                for workflow_id, legacy_name in names.items():
                    project = root / workflow_id
                    assets = project / "versions" / "1" / "assets"
                    if not assets.is_dir():
                        continue
                    destination = staging / legacy_name
                    self._hardlink_tree(assets, destination)
                    history = project / "history"
                    if history.is_dir():
                        self._hardlink_tree(history, destination / "generated")
                report = self.migration.migrate(staging, dry_run=dry_run)
        except WorkflowError:
            raise
        except OSError as exc:
            log.warning(
                "managed_report_workflow_migration_failed",
                error_type=type(exc).__name__,
            )
            raise WorkflowError(
                "已管理的旧报告资源无法迁移", "migration_source_invalid", 503
            ) from exc
        report["source"] = "managed-report-projects"
        return report
