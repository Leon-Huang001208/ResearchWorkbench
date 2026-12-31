"""Run dispatch, webhook delivery, claim locking, status updates, and workflow quick-create."""

from __future__ import annotations

import copy
import json
import time
from collections.abc import Callable
from contextlib import suppress
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import httpx

from core.observability import get_logger

from ..models import ReportWorkflowManifest, WorkflowError
from .constants import (
    VALID_STEP_STATUSES,
    _atomic_write,
    _normalize_step_channels,
    _sanitize_custom_steps,
    _validate_webhook_url,
    compute_next_run,
    default_period_label,
)

log = get_logger(__name__)


def advance_schedule_window_locked(row: dict[str, Any], now: datetime) -> None:
    schedule = row.get("schedule")
    if not isinstance(schedule, dict) or not schedule.get("enabled"):
        return
    due_str = schedule.get("next_run_at")
    is_due = False
    if isinstance(due_str, str):
        with suppress(ValueError):
            due_dt = datetime.fromisoformat(due_str)
            if due_dt.tzinfo is None:
                due_dt = due_dt.replace(tzinfo=UTC)
            is_due = due_dt <= now
    if not is_due:
        return
    schedule["last_triggered_at"] = now.astimezone(UTC).isoformat()
    schedule["last_error_code"] = None
    schedule["last_error_at"] = None
    if schedule.get("kind") == "once":
        schedule["enabled"] = False
        schedule["next_run_at"] = None
    else:
        schedule["next_run_at"] = compute_next_run(schedule, now)


def check_claim(row: dict[str, Any], grant_id: str | None, *, claiming: bool = False) -> None:
    owner = row.get("claim_grant")
    available = (
        claiming
        and not owner
        and not row.get("pending_submission")
        and row.get("status") in {"dispatched", "revision_requested"}
    )
    if owner != grant_id and not available:
        log.warning("report_claim_denied", run_id=row["id"])
        raise WorkflowError("请使用领取该任务的连接", "report_grant_denied", 403)
    if claiming and grant_id:
        row["claim_grant"] = grant_id


def create_dispatched_run_impl(
    coordinator,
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
    atomic_write: Callable[[Path, bytes], None] = _atomic_write,
) -> dict[str, Any]:
    current = now or datetime.now(UTC)
    with coordinator.catalog._exclusive():
        row = coordinator.catalog._row(workflow_id)
        if row.get("status") == "disabled":
            raise WorkflowError("报告项目已停用", "workflow_disabled", 409)
        version_num = row.get("current_version")
        if version_num is None:
            raise WorkflowError("请先发布报告版本后再创建生产单", "version_required", 409)
        version_num = int(version_num)
        manifest = coordinator.catalog.manifest(workflow_id, version_num)
        schedule = row.get("schedule") or {}
        resolved_period = (period_label or "").strip() or default_period_label(schedule, current)

        workspace = coordinator.catalog.create_run_workspace(workflow_id, version_num)
        run_id = workspace["run_id"]
        outputs_dir = Path(workspace["path"]) / "outputs"
        outputs_dir.mkdir(parents=True, exist_ok=True)

        ts = time.time()
        blueprint = coordinator.extract_blueprint(
            workflow_id, version=version_num, manifest=manifest
        )
        initial_step_states = [
            {
                "id": step["id"],
                "order": step["order"],
                "title": step["title"],
                "stage": step["stage"],
                "channels": list(step.get("channels") or []),
                "instruction": step.get("instruction") or "",
                "targets": list(step.get("targets") or []),
                "status": "pending",
                "note": "",
                "updated_at": None,
            }
            for step in blueprint["workflow_steps"]
        ]
        run_row = {
            "id": run_id,
            "workflow_id": workflow_id,
            "version": version_num,
            "trigger": trigger,
            "execution_mode": "external_harness",
            "execution_purpose": "formal",
            "status": (
                "editing"
                if trigger in {"editor", "handoff"}
                else ("running" if auto_claim else "dispatched")
            ),
            "period_label": resolved_period,
            "agent_name": (agent_name or "").strip(),
            "claimed_at": ts if auto_claim else None,
            "revision_of": revision_of,
            "revision_notes": (revision_notes or "").strip(),
            "summary": "",
            "evidence": [],
            "step_states": initial_step_states,
            "data_status": "pending",
            "quality_status": "pending",
            "delivery_status": "pending",
            "finalization_status": "pending",
            "review_notes": "",
            "reviewed_at": None,
            "session_id": None,
            "refresh_manifests": [],
            "artifacts": [],
            "missing": [fmt.value for fmt in manifest.delivery.formats],
            "failure_code": None,
            "webhook_delivery": None,
            "created_at": ts,
            "updated_at": ts,
            "run_ref": f"runs/{run_id}",
            "path": workspace["path"],
        }
        if handoff_pending:
            run_row["handoff_pending"] = handoff_pending
        if auto_claim and grant_id:
            run_row["claim_grant"] = grant_id
        coordinator.catalog.data["runs"][run_id] = run_row
        row["latest_run"] = run_id
        row["updated_at"] = ts
        if trigger in {"schedule", "mcp_schedule"} or auto_claim:
            coordinator._advance_schedule_window_locked(row, current)
        coordinator.catalog._save()

    brief = coordinator.build_brief(
        workflow_id,
        version=version_num,
        run_id=run_id,
        period_label=resolved_period,
        revision_notes=revision_notes,
    )
    run_root = coordinator.catalog.run_path(run_id)
    atomic_write(
        run_root / "dispatch-brief.json",
        json.dumps(brief, ensure_ascii=False, indent=2).encode("utf-8"),
    )
    log.info(
        "report_workflow_external_run_dispatched",
        workflow_id=workflow_id,
        run_id=run_id,
        trigger=trigger,
        auto_claim=auto_claim,
    )
    return {"run": coordinator.runtime.public_run(coordinator.runtime._run(run_id)), "brief": brief}


async def dispatch_with_webhook_impl(
    coordinator,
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
    target_url = (webhook_url or "").strip()
    if not target_url:
        schedule = coordinator.runtime.schedule(workflow_id)
        if schedule.get("dispatch_mode") == "webhook" and schedule.get("webhook_url"):
            target_url = str(schedule["webhook_url"]).strip()
    if target_url:
        target_url = _validate_webhook_url(target_url)

    result = coordinator.create_dispatched_run(
        workflow_id,
        trigger=trigger,
        period_label=period_label,
        agent_name=agent_name,
        revision_of=revision_of,
        revision_notes=revision_notes,
        auto_claim=False,
        now=now,
    )
    if not target_url:
        return result

    run_id = result["run"]["id"]
    delivery_info: dict[str, Any] = {"url": target_url, "attempted_at": time.time()}
    try:
        async with httpx.AsyncClient(timeout=15.0, follow_redirects=False) as client:
            resp = await client.post(
                target_url,
                json={
                    "event": "rwb.report_workflow.dispatched",
                    "run": result["run"],
                    "brief": result["brief"],
                },
                headers={"Content-Type": "application/json"},
            )
        delivery_info["status_code"] = resp.status_code
        delivery_info["status"] = "delivered" if 200 <= resp.status_code < 300 else "rejected"
        if delivery_info["status"] != "delivered":
            delivery_info["error"] = f"http_{resp.status_code}"
    except httpx.HTTPError as exc:
        delivery_info["status"] = "failed"
        delivery_info["error"] = type(exc).__name__
        log.warning(
            "report_workflow_webhook_failed",
            workflow_id=workflow_id,
            run_id=run_id,
            error_type=type(exc).__name__,
        )
    updated = coordinator.runtime._update_run(run_id, webhook_delivery=delivery_info)
    result["run"] = coordinator.runtime.public_run(updated)
    return result


def claim_run_impl(
    coordinator,
    workflow_id: str,
    *,
    grant_id: str | None = None,
    run_id: str | None = None,
    agent_name: str = "codex",
    period_label: str = "",
    now: datetime | None = None,
) -> dict[str, Any]:
    current = now or datetime.now(UTC)
    clean_agent = (agent_name or "external-harness").strip()[:80]
    target_id: str | None = None

    with coordinator.catalog._exclusive():
        row = coordinator.catalog._row(workflow_id)
        if row.get("status") == "disabled":
            raise WorkflowError("报告项目已停用", "workflow_disabled", 409)
        if row.get("current_version") is None:
            raise WorkflowError("报告尚未发布版本，无法认领", "version_required", 409)

        runs = coordinator.catalog.data.get("runs", {})
        if run_id:
            existing = runs.get(run_id)
            if existing is None or existing.get("workflow_id") != workflow_id:
                raise WorkflowError("指定的生产单不存在", "run_not_found", 404)
            if existing.get("editor") or existing.get("execution_mode") != "external_harness":
                raise WorkflowError("该运行不是外部 Harness 生产单", "run_not_claimable", 409)
            if existing.get("status") not in {"dispatched", "revision_requested", "running"}:
                raise WorkflowError(
                    f"当前状态 {existing.get('status')} 不可认领", "run_not_claimable", 409
                )
            coordinator._check_claim(existing, grant_id, claiming=True)
            if existing.get("status") != "running":
                existing.update(
                    status="running",
                    agent_name=clean_agent,
                    claimed_at=existing.get("claimed_at") or time.time(),
                    updated_at=time.time(),
                )
                coordinator._advance_schedule_window_locked(row, current)
                coordinator.catalog._save()
            target_id = run_id
        else:
            workflow_runs = sorted(
                (
                    item
                    for item in runs.values()
                    if item.get("workflow_id") == workflow_id
                    and item.get("execution_mode") == "external_harness"
                    and not item.get("editor")
                ),
                key=lambda item: item.get("created_at", 0),
                reverse=True,
            )
            # Prefer claiming an open dispatched / revision_requested run first.
            open_run = next(
                (
                    r
                    for r in workflow_runs
                    if r.get("status") in {"dispatched", "revision_requested"}
                ),
                None,
            )
            if open_run is not None:
                coordinator._check_claim(open_run, grant_id, claiming=True)
                open_run.update(
                    status="running",
                    agent_name=clean_agent,
                    claimed_at=time.time(),
                    updated_at=time.time(),
                )
                coordinator._advance_schedule_window_locked(row, current)
                coordinator.catalog._save()
                target_id = open_run["id"]
            else:
                # Idempotent return if already running for same period/agent.
                running_run = next((r for r in workflow_runs if r.get("status") == "running"), None)
                if running_run is not None:
                    coordinator._check_claim(running_run, grant_id, claiming=True)
                    target_id = running_run["id"]
                else:
                    is_due, due_reason, _ = coordinator._schedule_due_info(
                        workflow_id, row, current
                    )
                    trigger = "mcp_schedule" if is_due and due_reason == "schedule_due" else "mcp"
                    return coordinator.create_dispatched_run(
                        workflow_id,
                        trigger=trigger,
                        period_label=period_label,
                        agent_name=clean_agent,
                        auto_claim=True,
                        grant_id=grant_id,
                        now=current,
                    )

    assert target_id is not None
    claimed = coordinator.runtime._run(target_id)
    brief = coordinator.build_brief(
        workflow_id,
        version=claimed.get("version"),
        run_id=target_id,
        period_label=claimed.get("period_label"),
        revision_notes=claimed.get("revision_notes"),
    )
    log.info(
        "report_workflow_external_run_claimed",
        workflow_id=workflow_id,
        run_id=target_id,
        agent=clean_agent,
    )
    return {"run": coordinator.runtime.public_run(claimed), "brief": brief}


def update_run_status_impl(
    coordinator,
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
    allowed_statuses = {"dispatched", "running", "awaiting_review", "failed"}
    if status is not None and status not in allowed_statuses:
        raise WorkflowError(f"不支持的运行状态：{status}", "invalid_run_status", 422)
    with coordinator.catalog._exclusive():
        row = coordinator.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        if row.get("editor") or row.get("execution_mode") != "external_harness":
            raise WorkflowError("仅支持更新外部 Harness 生产单状态", "invalid_execution_mode", 409)
        coordinator._check_claim(row, grant_id)
        if row.get("pending_submission"):
            raise WorkflowError("请先重试未完成的提交", "submission_pending", 409)
        if grant_id and row.get("status") not in {"running", "awaiting_review"}:
            raise WorkflowError("任务已结束或待重新领取", "run_not_claimed", 409)
        if grant_id and status == "dispatched":
            raise WorkflowError("执行连接不能重新派单", "invalid_run_status", 409)
        if row.get("finalization_status") == "finalized":
            raise WorkflowError("该期报告已正式定稿，不可修改状态", "run_already_finalized", 409)

        if status is not None:
            row["status"] = status
        if summary is not None:
            row["summary"] = str(summary)[:4000]
        if data_status is not None:
            if data_status not in {"pending", "passed", "blocked_data"}:
                raise WorkflowError("无效的 data_status", "invalid_status", 422)
            row["data_status"] = data_status
        if quality_status is not None:
            if quality_status not in {"pending", "passed", "incomplete"}:
                raise WorkflowError("无效的 quality_status", "invalid_status", 422)
            row["quality_status"] = quality_status
        if missing is not None:
            row["missing"] = [str(item)[:300] for item in missing[:50]]
        if evidence is not None:
            sanitized_ev = []
            for entry in evidence[:40]:
                if isinstance(entry, dict):
                    sanitized_ev.append(
                        {
                            "source": str(entry.get("source") or "")[:120],
                            "tool": str(entry.get("tool") or "")[:120],
                            "as_of": str(entry.get("as_of") or "")[:80],
                            "note": str(entry.get("note") or "")[:400],
                        }
                    )
            row["evidence"] = sanitized_ev
        if step_updates is not None:
            states = list(row.get("step_states") or [])
            if not states:
                blueprint = coordinator.extract_blueprint(
                    row["workflow_id"], version=row.get("version")
                )
                states = [
                    {
                        "id": step["id"],
                        "order": step["order"],
                        "title": step["title"],
                        "stage": step["stage"],
                        "channels": list(step.get("channels") or []),
                        "instruction": step.get("instruction") or "",
                        "targets": list(step.get("targets") or []),
                        "status": "pending",
                        "note": "",
                        "updated_at": None,
                    }
                    for step in blueprint["workflow_steps"]
                ]
            index_by_id = {str(item.get("id")): idx for idx, item in enumerate(states)}
            now_ts = time.time()
            for upd in step_updates[:32]:
                if not isinstance(upd, dict):
                    continue
                sid = str(upd.get("step_id") or upd.get("id") or "").strip()[:64]
                if not sid:
                    continue
                next_status = str(upd.get("status") or "").strip()
                if next_status and next_status not in VALID_STEP_STATUSES:
                    raise WorkflowError(
                        f"无效的步骤状态：{next_status}", "invalid_step_status", 422
                    )
                note_val = upd.get("note")
                if sid in index_by_id:
                    target_step = states[index_by_id[sid]]
                    if next_status:
                        target_step["status"] = next_status
                    if note_val is not None:
                        target_step["note"] = str(note_val)[:600]
                    target_step["updated_at"] = now_ts
                else:
                    states.append(
                        {
                            "id": sid,
                            "order": len(states) + 1,
                            "title": str(upd.get("title") or sid)[:160],
                            "stage": str(upd.get("stage") or "custom")[:48],
                            "channels": _normalize_step_channels(upd.get("channels")),
                            "instruction": str(upd.get("instruction") or "")[:600],
                            "targets": [],
                            "status": next_status or "running",
                            "note": str(note_val or "")[:600],
                            "updated_at": now_ts,
                        }
                    )
                    index_by_id[sid] = len(states) - 1
            row["step_states"] = states
        if failure_code is not None:
            row["failure_code"] = str(failure_code)[:120] or None
        if agent_name is not None and agent_name.strip():
            row["agent_name"] = agent_name.strip()[:80]
        if status == "awaiting_review":
            if row.get("data_status") == "pending":
                row["data_status"] = "passed"
            if row.get("quality_status") == "pending":
                row["quality_status"] = "passed" if not row.get("missing") else "incomplete"
        row["updated_at"] = time.time()
        coordinator.catalog._save()
        updated = copy.deepcopy(row)
    log.info("report_workflow_external_run_updated", run_id=run_id, status=updated.get("status"))
    return coordinator.runtime.public_run(updated)


def quick_create_workflow_impl(
    coordinator,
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
    """Create a fixed report workflow draft, optionally configure schedule & publish v1."""
    clean_formats = [str(f).lower() for f in (delivery_formats or ["html", "md"])]
    clean_blocks = blocks or [
        {
            "id": "exec_summary",
            "title": "核心结论与要点",
            "kind": "narrative",
            "required": True,
            "source_refs": [],
        },
        {
            "id": "data_review",
            "title": "核心数据复盘与表格",
            "kind": "table",
            "required": True,
            "source_refs": [],
        },
        {
            "id": "outlook_risks",
            "title": "下期展望与风险提示",
            "kind": "narrative",
            "required": True,
            "source_refs": [],
        },
    ]
    manifest_body = {
        "schema_version": 1,
        "workflow_id": workflow_id,
        "name": name,
        "description": description,
        "version": 1,
        "execution_mode": "external_harness",
        "institute_group": institute_group,
        "skill_ids": list(skill_ids or []),
        "datahub_tools": list(datahub_tools or []),
        "instructions": instructions,
        "providers": [],
        "resources": [],
        "workbook_policies": [],
        "excluded_workbooks": [],
        "blocks": clean_blocks,
        "minimum_subagents": 0,
        "delivery": {
            "formats": clean_formats,
            "required_artifacts": [],
            "primary_workbook": None,
            "block_on_data_failure": True,
        },
        "schedule": {"kind": "manual", "enabled": False, "timezone": "Asia/Shanghai"},
    }
    validated = ReportWorkflowManifest.model_validate(manifest_body)
    assert manager is not None
    manager.create_draft(json.loads(validated.model_dump_json()))
    clean_steps = _sanitize_custom_steps(steps)
    if clean_steps:
        manager.update_draft(workflow_id, workflow={"steps": clean_steps})
    if publish:
        ver = manager.create_version(workflow_id)
        manager.publish(workflow_id, int(ver["version"]))
    if schedule:
        sched_payload = dict(schedule)
        sched_payload.setdefault("dispatch_mode", "mcp_pull")
        coordinator.runtime.put_schedule(workflow_id, sched_payload)
    return manager.detail(workflow_id)
