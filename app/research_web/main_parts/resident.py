"""Resident status, release identity, and preview report activity witnesses."""

from __future__ import annotations

import asyncio
import json
import os
import re
import stat
import subprocess
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from core.observability import get_logger

from ..local_store import sync_engine as _local_sync_engine
from ..strategy_validation.routes import active as strategy_validation_active

log = get_logger(__name__)

_TERMINAL_REPORTS = {
    "completed",
    "cancelled",
    "failed",
    "blocked_data",
    "delivery_incomplete",
    "quality_incomplete",
    "skipped_overlap",
    "editing",
}


def _preview_report_activity(research: Any, reports: Any) -> dict[str, Any]:
    """Supplemental report-only snapshot. Never a restart or release permit."""
    result: dict[str, Any] = {
        "schema": "preview-report-activity-v1",
        "runtime_tasks": None,
        "executing_runs": None,
        "persistent_waits": None,
        "state": "unknown",
    }
    try:
        manager = research.report_workflows
        runtime, studio = manager.runtime, research.report_studio
        catalog = manager.catalog
        if runtime.catalog is not catalog or type(reports) is not bool:
            raise ValueError("report_observation_unknown")
        # Even a task awaiting cleanup blocks the preview. Never infer idle
        # from an absent registry or from the persistent run status alone.
        registries = (runtime.tasks, runtime.cancellations, studio.tasks)
        if not all(isinstance(items, dict) for items in registries):
            raise ValueError("report_registry_unknown")
        locks = (runtime.lock.locked(), studio.lock.locked())
        if not all(type(locked) is bool for locked in locks):
            raise ValueError("report_lock_unknown")
        busy = any(registries) or any(locks)
        result["runtime_tasks"] = busy
        if busy:
            return {**result, "state": "busy"}

        # Observe the persisted snapshot without reloading or mutating the catalog.
        info = catalog.index.lstat()
        if not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024 * 1024:
            raise ValueError("report_catalog_unsafe")
        with catalog.index.open("rb") as stream:
            if not os.path.samestat(info, os.fstat(stream.fileno())):
                raise ValueError("report_catalog_changed")
            raw = stream.read(info.st_size + 1)
        disk = json.loads(raw.decode("utf-8"))
        if (
            len(raw) != info.st_size
            or not os.path.samestat(info, catalog.index.lstat())
            or type(disk.get("schema_version")) is not int
            or disk["schema_version"] != 1
            or not isinstance(disk["workflows"], dict)
            or not isinstance(disk["runs"], dict)
            or disk != catalog.data
        ):
            raise ValueError("report_catalog_unknown")
        executing = waiting = False
        for key, row in disk["runs"].items():
            workflow = row["workflow_id"]
            if (
                not key
                or row["id"] != key
                or not workflow
                or disk["workflows"][workflow]["draft_manifest"]["workflow_id"] != workflow
            ):
                raise ValueError("report_identity_unknown")
            status = row["status"]
            if status in _TERMINAL_REPORTS:
                continue
            if status in {
                "queued",
                "preparing_data",
                "running",
                "blocked_approval",
                "validating",
                "needs_attention",
            }:
                executing = True
            elif (
                row.get("execution_mode") == "external_harness"
                and status in {"dispatched", "awaiting_review"}
                and row["session_id"] is None
                and (
                    row["claimed_at"] is None
                    or (
                        status == "awaiting_review"
                        and type(row["claimed_at"]) in (int, float)
                        and 0 < row["claimed_at"] < float("inf")
                    )
                )
            ):
                waiting = True
            else:
                raise ValueError("report_state_unknown")
        if reports is not (executing or waiting):
            raise ValueError("report_observation_conflict")
        result.update(
            executing_runs=executing,
            persistent_waits=waiting,
            state="busy" if executing else "waiting" if waiting else "idle",
        )
    except Exception as exc:  # noqa: BLE001 - diagnostic failures never alter resident activity
        log.warning("preview_report_activity_unknown", error_type=type(exc).__name__)
    return result


def _read_private_json_dict(path: Path) -> dict[str, Any]:
    try:
        info = path.lstat()
        if stat.S_ISLNK(info.st_mode) or not stat.S_ISREG(info.st_mode) or info.st_size > 64 * 1024:
            return {}
        value = json.loads(path.read_text(encoding="utf-8"))
        return value if isinstance(value, dict) else {}
    except (OSError, TypeError, ValueError, json.JSONDecodeError):
        return {}


def register_resident_routes(app: FastAPI) -> None:
    """Register ``/api/research/release`` and ``/api/research/resident``."""

    @app.get("/api/research/release")
    async def release_identity() -> Any:
        if os.environ.get("RWB_RELEASE_MANAGED") != "1":
            return {"managed": False}
        try:
            path = Path("/opt/rwb/release-identity.json")
            if path.is_symlink() or path.stat().st_size > 2048:
                raise ValueError("invalid")
            return json.loads(path.read_text())
        except (OSError, ValueError):
            log.error("release_identity_unavailable")
            return JSONResponse(
                {"error": {"code": "release_identity_unavailable"}}, status_code=503
            )

    @app.get("/api/research/resident")
    async def resident_status(request: Request) -> dict[str, Any]:
        research = getattr(request.app.state, "research", None)
        data_root = getattr(getattr(research, "store", None), "root", None)
        if data_root is None and "RESEARCH_DATA_HOME" in os.environ:
            data_root = Path(os.environ["RESEARCH_DATA_HOME"]).expanduser()
        setting = os.environ.get("RESEARCH_RESIDENT_HOME")
        if not setting and data_root is not None:
            candidate = Path(data_root).parent / "resident"
            if (
                _read_private_json_dict(candidate / "service.json").get("schema_version") == 1
                or (Path(data_root).parent / "current").is_symlink()
                or os.path.lexists(candidate / "deploy-journal.json")
                or os.path.lexists(candidate / "transaction.json")
                or os.path.lexists(candidate / "admission.lock")
            ):
                setting = str(candidate)
        project_root = Path(__file__).resolve().parents[3]
        revision = os.environ.get("RESEARCH_RESIDENT_REVISION", "")
        if not re.fullmatch(r"[a-f0-9]{40}", revision):
            release_meta = _read_private_json_dict(project_root / ".rwb-release.json")
            candidate_rev = release_meta.get("revision")
            if isinstance(candidate_rev, str) and re.fullmatch(r"[a-f0-9]{40}", candidate_rev):
                revision = candidate_rev
        manifest_root = setting or data_root
        if not re.fullmatch(r"[a-f0-9]{40}", revision) and manifest_root is not None:
            home_dir = Path(manifest_root).parent
            manifest = _read_private_json_dict(home_dir / "install" / "manifest.json")
            if manifest.get("status") == "installed":
                commit = manifest.get("code_commit")
                if isinstance(commit, str) and re.fullmatch(r"[a-f0-9]{40}", commit):
                    revision = commit
        if not re.fullmatch(r"[a-f0-9]{40}", revision) and setting:
            try:
                out = (
                    await asyncio.to_thread(
                        subprocess.check_output,
                        ["/usr/bin/git", "-C", str(project_root), "rev-parse", "HEAD"],
                        text=True,
                        stderr=subprocess.DEVNULL,
                        timeout=2,
                    )
                ).strip()
                if re.fullmatch(r"[a-f0-9]{40}", out):
                    revision = out
            except (OSError, subprocess.SubprocessError):
                pass
        active: bool | None = None
        activity: dict[str, Any] | None = None
        observations: dict[str, bool | None] = {}
        if research is not None:
            active = False
            disk_index = None
            disk_index_error = False
            index_path = getattr(research.store, "index", None)
            if isinstance(index_path, Path):
                try:
                    info = index_path.lstat()
                except FileNotFoundError:
                    info = None
                except OSError as exc:
                    log.warning("resident_disk_index_unreadable", error_type=type(exc).__name__)
                    disk_index_error = True
                    info = None
                if info is not None:
                    if (
                        stat.S_ISLNK(info.st_mode)
                        or not stat.S_ISREG(info.st_mode)
                        or info.st_size > 64 * 1024 * 1024
                    ):
                        log.warning("resident_disk_index_unreadable", error_type="UnsafeIndexFile")
                        disk_index_error = True
                    else:
                        try:
                            loaded = json.loads(index_path.read_text(encoding="utf-8"))
                            if not isinstance(loaded, dict):
                                raise TypeError("resident_disk_index_invalid")
                            disk_index = loaded
                        except (OSError, ValueError, TypeError) as exc:
                            log.warning(
                                "resident_disk_index_unreadable", error_type=type(exc).__name__
                            )
                            disk_index_error = True

            def _history_jobs_active(history_jobs: Any) -> bool:
                return not isinstance(history_jobs, dict) or any(
                    not isinstance(row, dict)
                    or ("state" in row and "status" in row and row["state"] != row["status"])
                    or row.get("state", row.get("status"))
                    not in {"completed", "failed", "cancelled", "interrupted"}
                    for row in history_jobs.values()
                )

            def history_activity() -> bool:
                if disk_index_error:
                    raise ValueError("history_activity_unknown")
                if _history_jobs_active(research.store.data.get("asset_history_jobs", {})):
                    return True
                if isinstance(disk_index, dict) and "asset_history_jobs" in disk_index:
                    return _history_jobs_active(disk_index.get("asset_history_jobs"))
                return False

            def witness_flag(value: Any) -> bool:
                if not isinstance(value, dict) or type(value.get("active")) is not bool:
                    raise ValueError("activity_witness_unknown")
                return bool(value["active"])

            def sdk_activity() -> bool:
                from ..datahub.worker_activity import active_futures

                return bool(active_futures())

            def wind_api_activity() -> bool:
                from ..datahub.providers_wind_api import activity_witness

                return witness_flag(activity_witness())

            def report_activity() -> bool:
                report_manager = getattr(research, "report_workflows", None)
                report_runtime = getattr(report_manager, "runtime", None)
                report_catalog = getattr(report_manager, "catalog", None)
                if report_runtime is None or report_catalog is None:
                    raise ValueError("report_activity_unknown")
                report_runs = report_catalog.data["runs"]
                return (
                    not isinstance(report_runs, dict)
                    or any(
                        not isinstance(row, dict) or row.get("status") not in _TERMINAL_REPORTS
                        for row in report_runs.values()
                    )
                    or bool(report_runtime.tasks)
                )

            def storage_activity() -> bool:
                storage_runner = research.datahub.storage_runner
                if storage_runner is None:
                    return False
                value = storage_runner.active
                if type(value) is not bool:
                    raise ValueError("storage_activity_unknown")
                return bool(value)

            def _automation_runs_active() -> bool:
                if disk_index_error:
                    raise ValueError("automation_activity_unknown")
                mem_runs = research.store.data.get("automation_runs", {})
                if not isinstance(mem_runs, dict) or any(
                    not isinstance(row, dict) or row.get("research_status") in {"queued", "running"}
                    for row in mem_runs.values()
                ):
                    return True
                if isinstance(disk_index, dict) and "automation_runs" in disk_index:
                    disk_runs = disk_index.get("automation_runs")
                    return not isinstance(disk_runs, dict) or any(
                        not isinstance(row, dict)
                        or row.get("research_status") in {"queued", "running"}
                        for row in disk_runs.values()
                    )
                return False

            for name, check in (
                (
                    "research_tasks",
                    lambda: any(research.running.values())
                    or bool(
                        getattr(getattr(research, "fingpt_harness", None), "_active_turns", None)
                    ),
                ),
                ("approvals", lambda: bool(research.approvals)),
                ("questions", lambda: bool(research.questions)),
                ("source_requests", lambda: bool(research.source_requests)),
                (
                    "event_sources",
                    lambda: research.event_timeline.active or research.event_collection.active,
                ),
                ("event_studies", lambda: research.studies.active),
                ("strategy_validation", strategy_validation_active),
                ("event_inputs", lambda: research.event_inputs.active),
                ("automation_runs", _automation_runs_active),
                ("history_jobs", history_activity),
                ("sdk_aggregate", sdk_activity),
                ("wind_api", wind_api_activity),
                ("market", lambda: witness_flag(research.market.activity_witness())),
                ("reports", report_activity),
                (
                    "datahub_tasks",
                    lambda: any(not task.done() for task in research.datahub.tasks.values()),
                ),
                ("storage", storage_activity),
                ("asset_directory", lambda: research.asset_workspace.directory.active),
                (
                    "asset_tasks",
                    lambda: any(
                        not task.done() for task in research.asset_workspace.tasks.values()
                    ),
                ),
                ("directory_tasks", lambda: bool(research.datahub.directory_tasks)),
                (
                    "local_data_sync",
                    lambda: bool(
                        (
                            (local_sync := getattr(research, "local_sync", None)) is not None
                            and local_sync.active
                        )
                        or (
                            callable(getattr(_local_sync_engine, "is_local_sync_active", None))
                            and _local_sync_engine.is_local_sync_active()
                        )
                    ),
                ),
            ):
                try:
                    observed = check()
                    if type(observed) is not bool:
                        raise ValueError("activity_witness_unknown")
                    observations[name] = observed
                    active = bool(active or observed)
                except Exception as exc:  # noqa: BLE001 - unknown activity must fail closed
                    log.warning("resident_data_activity_unknown", error_type=type(exc).__name__)
                    observations[name] = None
            from ..datahub.worker_activity import activity_witness

            activity = {
                "schema": "resident-activity-v1",
                "checks": observations,
                "sources": activity_witness(),
            }
            active = (
                True
                if any(value is True for value in observations.values())
                else None if any(value is None for value in observations.values()) else False
            )
            for source in activity["sources"].values():
                if source["running"] is True:
                    active = True
                elif active is not True and (
                    source["running"] is None or source["cleanup_unconfirmed"] is not False
                ):
                    active = None
        result: dict[str, Any] = {
            "enabled": bool(setting),
            "revision": revision if re.fullmatch(r"[a-f0-9]{40}", revision) else None,
            "maintenance": bool(
                setting
                and (
                    (Path(setting) / "transaction.json").exists()
                    or (Path(setting) / "transaction.json").is_symlink()
                    or (Path(setting) / "deploy-journal.json").exists()
                    or (Path(setting) / "deploy-journal.json").is_symlink()
                )
            ),
            "active": active,
        }
        if activity is not None:
            result["activity_witness"] = activity
            if (
                os.environ.get("RWB_DEV_PREVIEW") == "1"
                and os.environ.get("RWB_DEV_PREVIEW_WEB_PORT") == "18088"
            ):
                result["report_activity_witness"] = _preview_report_activity(
                    research, observations["reports"]
                )
        return result
