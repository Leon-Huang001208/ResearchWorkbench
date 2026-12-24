"""Phase 4C: Reusable multi-target delivery plans, per-target ACL/version checks, and selective failure retry."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import time
import uuid
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, Field

from core.observability import get_logger

from . import collaboration_acl, quality_gates
from .delivery_submission import Submission, digest, submission_key
from .models import WorkflowError

log = get_logger(__name__)

DELIVERY_CHANNELS: list[dict[str, str]] = [
    {"id": "download_bundle", "label": "文件下载打包", "default_action": "download"},
    {"id": "personal_library", "label": "归档至个人报告库", "default_action": "read"},
    {"id": "local_directory", "label": "归档至指定本机目录", "default_action": "download"},
    {"id": "team_library", "label": "发布至团队报告库", "default_action": "publish"},
    {"id": "knowledge_base", "label": "收录至知识库", "default_action": "kb_ingest"},
    {"id": "feishu", "label": "飞书通知/发送", "default_action": "external_send"},
    {"id": "wecom", "label": "企业微信通知/发送", "default_action": "external_send"},
    {"id": "email", "label": "邮件通知/发送", "default_action": "external_send"},
]

CHANNEL_BY_ID = {c["id"]: c for c in DELIVERY_CHANNELS}

CONTENT_PROFILES: list[dict[str, Any]] = [
    {
        "id": "full_with_workbook",
        "label": "完整报告 + Excel 底稿",
        "default_formats": ["docx", "xlsx"],
        "default_scope": "workbook",
        "require_finalized": False,
    },
    {
        "id": "executive_summary",
        "label": "一页管理层摘要",
        "default_formats": ["md", "html"],
        "default_scope": "report_body",
        "require_finalized": False,
    },
    {
        "id": "customer_final_pdf",
        "label": "已定稿客户版 PDF",
        "default_formats": ["pdf"],
        "default_scope": "customer_pdf",
        "require_finalized": True,
    },
    {
        "id": "report_only",
        "label": "仅正式正文报告",
        "default_formats": ["docx", "html"],
        "default_scope": "report_body",
        "require_finalized": False,
    },
]

PROFILE_BY_ID = {p["id"]: p for p in CONTENT_PROFILES}
DELIVERY_FORMATS = ["docx", "xlsx", "pptx", "pdf", "md", "html"]


class DeliveryTargetSpec(BaseModel):
    id: str = Field(default="", max_length=64)
    label: str = Field(..., min_length=1, max_length=120)
    recipient: str = Field(..., min_length=1, max_length=120)
    channel: Literal[
        "download_bundle",
        "personal_library",
        "local_directory",
        "team_library",
        "knowledge_base",
        "feishu",
        "wecom",
        "email",
    ] = "download_bundle"
    content_profile: Literal[
        "full_with_workbook",
        "executive_summary",
        "customer_final_pdf",
        "report_only",
    ] = "report_only"
    formats: list[str] = Field(default_factory=list, max_length=8)
    destination: str = Field(default="", max_length=240)
    require_finalized: bool | None = None
    version_mode: Literal["pinned_version", "latest_finalized"] = "pinned_version"


class SaveDeliveryPlanRequest(BaseModel):
    plan_id: str = Field(default="", max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)
    schedule_hint: str = Field(default="定稿后手动或自动触发", max_length=120)
    require_finalized: bool = False
    targets: list[DeliveryTargetSpec] = Field(..., min_length=1, max_length=20)


class ExecuteDeliveryRequest(BaseModel):
    plan_id: str = Field(default="", max_length=64)
    targets: list[DeliveryTargetSpec] = Field(default_factory=list, max_length=20)
    principal_id: str = Field(default="", max_length=80)
    principal_groups: list[str] = Field(default_factory=list, max_length=30)
    is_admin: bool = False
    fail_target_ids: list[str] = Field(default_factory=list, max_length=20)
    note: str = Field(default="", max_length=400)


class RetryDeliveryRequest(BaseModel):
    principal_id: str = Field(default="", max_length=80)
    principal_groups: list[str] = Field(default_factory=list, max_length=30)
    is_admin: bool = False
    fail_target_ids: list[str] = Field(default_factory=list, max_length=20)
    note: str = Field(default="仅重试未成功交付目标", max_length=400)


_STORE_LOCK = threading.Lock()


def _manager(request: Request):
    research = getattr(request.app.state, "research", None)
    manager = getattr(research, "report_workflows", None) if research is not None else None
    if manager is None:
        raise WorkflowError("报告工作流服务未就绪", "report_workflows_unavailable", 503)
    return manager


def _store_path(manager) -> Path:
    return Path(manager.catalog.root).parent / "report-delivery-plans" / "plans.json"


def _load_store(manager) -> dict[str, Any]:
    path = _store_path(manager)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if (
            isinstance(data, dict)
            and isinstance(data.get("plans"), dict)
            and isinstance(data.get("executions"), dict)
            and isinstance(data.get("submissions", {}), dict)
        ):
            return data
    except FileNotFoundError:
        return {"plans": {}, "executions": {}}
    except (OSError, ValueError) as exc:
        log.warning("report_delivery_plans_read_failed", error_type=type(exc).__name__)
    raise WorkflowError("交付记录无法读取，已暂停写入", "delivery_store_invalid", 503)


def _save_store(manager, payload: dict[str, Any]) -> None:
    path = _store_path(manager)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".deliv-", suffix=".json", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            json.dump(payload, handle, ensure_ascii=False, indent=2)
            handle.write("\n")
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        with suppress(OSError):
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)


def _normalize_target(spec: DeliveryTargetSpec, idx: int) -> dict[str, Any]:
    profile = PROFILE_BY_ID[spec.content_profile]
    fmts = [f.lower().strip() for f in spec.formats if f.lower().strip() in DELIVERY_FORMATS]
    if not fmts:
        fmts = list(profile["default_formats"])
    return {
        "id": spec.id.strip() or f"tgt_{idx + 1}_{uuid.uuid4().hex[:6]}",
        "label": spec.label.strip(),
        "recipient": spec.recipient.strip(),
        "channel": spec.channel,
        "content_profile": spec.content_profile,
        "formats": fmts,
        "destination": spec.destination.strip(),
        "require_finalized": (
            bool(spec.require_finalized)
            if spec.require_finalized is not None
            else bool(profile["require_finalized"])
        ),
        "version_mode": spec.version_mode,
    }


def _catalog_payload() -> dict[str, Any]:
    return {
        "channels": DELIVERY_CHANNELS,
        "content_profiles": CONTENT_PROFILES,
        "formats": DELIVERY_FORMATS,
    }


def list_workflow_delivery_plans(workflow_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    if workflow_id not in manager.catalog.data.get("workflows", {}):
        raise WorkflowError("报告项目不存在", "workflow_not_found", 404)
    with _STORE_LOCK:
        store = _load_store(manager)
        plans = [
            copy.deepcopy(p) for p in store["plans"].values() if p.get("workflow_id") == workflow_id
        ]
    plans.sort(key=lambda p: float(p.get("updated_at") or 0.0), reverse=True)
    return {"workflow_id": workflow_id, "plans": plans, **_catalog_payload()}


def save_workflow_delivery_plan(
    workflow_id: str, body: SaveDeliveryPlanRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    if workflow_id not in manager.catalog.data.get("workflows", {}):
        raise WorkflowError("报告项目不存在", "workflow_not_found", 404)
    now = time.time()
    pid = body.plan_id.strip() or f"dplan_{uuid.uuid4().hex[:10]}"
    targets = [_normalize_target(t, idx) for idx, t in enumerate(body.targets)]
    plan = {
        "id": pid,
        "workflow_id": workflow_id,
        "name": body.name.strip(),
        "description": body.description.strip(),
        "schedule_hint": body.schedule_hint.strip(),
        "require_finalized": body.require_finalized,
        "targets": targets,
        "updated_at": now,
    }
    with _STORE_LOCK:
        store = _load_store(manager)
        prev = store["plans"].get(pid)
        plan["created_at"] = prev.get("created_at", now) if isinstance(prev, dict) else now
        store["plans"][pid] = plan
        _save_store(manager, store)
    log.info(
        "report_delivery_plan_saved",
        workflow_id=workflow_id,
        plan_id=pid,
        target_count=len(targets),
    )
    return {"workflow_id": workflow_id, "plan": plan}


def delete_workflow_delivery_plan(
    workflow_id: str, plan_id: str, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    with _STORE_LOCK:
        store = _load_store(manager)
        target = store["plans"].get(plan_id)
        if not isinstance(target, dict) or target.get("workflow_id") != workflow_id:
            raise WorkflowError("交付方案不存在", "delivery_plan_not_found", 404)
        del store["plans"][plan_id]
        _save_store(manager, store)
    log.info("report_delivery_plan_deleted", workflow_id=workflow_id, plan_id=plan_id)
    return {"workflow_id": workflow_id, "deleted": plan_id}


def _match_run_artifacts(row: dict[str, Any], formats: list[str]) -> list[dict[str, str]]:
    artifacts = [a for a in (row.get("artifacts") or []) if isinstance(a, dict) and a.get("name")]
    matched: list[dict[str, str]] = []
    for art in artifacts:
        name = str(art["name"])
        ext = Path(name).suffix.lower().lstrip(".")
        if not formats or ext in formats:
            matched.append({"name": name, "sha256": str(art.get("sha256") or "")[:16]})
    if not matched and artifacts:
        first = artifacts[0]
        matched.append(
            {
                "name": str(first["name"]),
                "sha256": str(first.get("sha256") or "")[:16],
            }
        )
    return matched


def _dispatch_single_target(
    manager,
    row: dict[str, Any],
    target: dict[str, Any],
    *,
    plan_require_finalized: bool,
    principal_id: str,
    principal_groups: list[str],
    is_admin: bool,
    fail_ids: set[str],
    now: float,
    previous_attempts: int = 0,
) -> dict[str, Any]:
    tid = target["id"]
    attempts = previous_attempts + 1
    channel_info = CHANNEL_BY_ID.get(target["channel"], DELIVERY_CHANNELS[0])
    profile_info = PROFILE_BY_ID.get(target["content_profile"], CONTENT_PROFILES[3])
    must_be_final = bool(plan_require_finalized or target.get("require_finalized"))
    is_finalized = str(row.get("finalization_status") or "") == "finalized"
    files = _match_run_artifacts(row, list(target.get("formats") or []))

    # 1. Finalization guard
    if must_be_final and not is_finalized:
        return {
            "target_id": tid,
            "label": target["label"],
            "recipient": target["recipient"],
            "channel": target["channel"],
            "content_profile": target["content_profile"],
            "formats": list(target.get("formats") or []),
            "status": "blocked_not_finalized",
            "attempt_count": attempts,
            "delivered_files": [],
            "message": "该交付目标要求已定稿正式版本，当前期次尚未定稿",
            "last_attempt_at": now,
            "delivered_at": None,
        }

    # 2. 4A ACL check when principal_id is supplied
    if principal_id.strip():
        required_action = (
            "workbook_use"
            if target["content_profile"] == "full_with_workbook"
            else channel_info["default_action"]
        )
        resource_scope = str(profile_info["default_scope"])
        acl = collaboration_acl.evaluate_run_access(
            manager,
            row,
            principal_id=principal_id.strip(),
            principal_groups=principal_groups,
            is_admin=is_admin,
            action=required_action,
            resource_scope=resource_scope,
        )
        if not acl["allowed"]:
            return {
                "target_id": tid,
                "label": target["label"],
                "recipient": target["recipient"],
                "channel": target["channel"],
                "content_profile": target["content_profile"],
                "formats": list(target.get("formats") or []),
                "status": "blocked_acl",
                "attempt_count": attempts,
                "delivered_files": [],
                "message": f"权限校验未通过（需要 {resource_scope}:{required_action}）：{acl['reason']}",
                "last_attempt_at": now,
                "delivered_at": None,
            }

    # 3. Simulated/upstream transport failure path for reproducible partial-retry testing
    if tid in fail_ids:
        return {
            "target_id": tid,
            "label": target["label"],
            "recipient": target["recipient"],
            "channel": target["channel"],
            "content_profile": target["content_profile"],
            "formats": list(target.get("formats") or []),
            "status": "failed",
            "attempt_count": attempts,
            "delivered_files": [],
            "message": f"渠道 {channel_info['label']} 投递失败，可单独重试该未成功目标",
            "last_attempt_at": now,
            "delivered_at": None,
        }

    # 4. Success: record immutable delivery audit in 4A (preserved even after share revocation)
    primary_file = files[0]["name"] if files else "report.docx"
    primary_rev = files[0]["sha256"] if files else ""
    collaboration_acl.record_delivery_audit(
        manager,
        row,
        principal_id=target["recipient"],
        channel=target["channel"],
        filename=primary_file,
        revision=primary_rev,
        note=f"{target['label']}（{profile_info['label']}）",
    )
    return {
        "target_id": tid,
        "label": target["label"],
        "recipient": target["recipient"],
        "channel": target["channel"],
        "content_profile": target["content_profile"],
        "formats": list(target.get("formats") or []),
        "status": "delivered",
        "attempt_count": attempts,
        "delivered_files": files,
        "message": f"已通过{channel_info['label']}交付给「{target['recipient']}」（{len(files)} 个文件，版本 {primary_rev or 'current'}）",
        "last_attempt_at": now,
        "delivered_at": now,
    }


def _summarize_execution(results: list[dict[str, Any]]) -> tuple[str, dict[str, int]]:
    counts = {
        "total": len(results),
        "delivered": sum(1 for r in results if r["status"] == "delivered"),
        "failed": sum(1 for r in results if r["status"] == "failed"),
        "blocked": sum(
            1 for r in results if r["status"] in {"blocked_acl", "blocked_not_finalized"}
        ),
    }
    if counts["delivered"] == counts["total"] and counts["total"] > 0:
        return "complete", counts
    if counts["delivered"] > 0:
        return "partial", counts
    return "failed", counts


def list_run_deliveries(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        workflow_id = str(row["workflow_id"])
    with _STORE_LOCK:
        store = _load_store(manager)
        executions = [
            copy.deepcopy(ex) for ex in store["executions"].values() if ex.get("run_id") == run_id
        ]
    executions.sort(key=lambda e: float(e.get("updated_at") or 0.0), reverse=True)
    return {
        "run_id": run_id,
        "workflow_id": workflow_id,
        "executions": executions,
        **_catalog_payload(),
    }


def _submission(manager, row, request, body, plan, execution=None):
    key = submission_key(request)
    binding = execution.get("submission_binding") if execution else None
    if not key and not binding:
        return None, None
    principal = manager.require_weekly_owner()["id"]
    policy = collaboration_acl._policy_for_workflow(manager, row["workflow_id"])
    if (
        not principal
        or policy["owner_id"] == "owner_default"
        or policy["owner_id"] != principal
        or row.get("status") == "cancelled"
        or (body.principal_id and body.principal_id != principal)
    ):
        raise WorkflowError("请核实报告所有者绑定和当前账号权限", "delivery_access_denied", 403)
    if (
        row.get("execution_mode") == "external_harness"
        and row.get("finalization_status") == "finalized"
        and not manager.harness.verify_external_finalization(row)
    ):
        raise WorkflowError("批准版本已变化，请重新核验", "delivery_version_changed", 409)
    source = [
        row.get(k)
        for k in (
            "workflow_id",
            "session_id",
            "finalization_status",
            "external_finalization_binding",
            "artifacts",
        )
    ]
    current = digest([principal, plan, source])
    if execution and binding != current:
        raise WorkflowError("原方案或版本无法确认，请重新登记", "delivery_binding_changed", 409)
    submission = (
        Submission.bind(
            key, principal, row["id"], execution["id"] if execution else "", body, plan, source
        )
        if key
        else None
    )
    return submission, current


def execute_run_delivery(
    run_id: str, body: ExecuteDeliveryRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    fail_ids = {fid.strip() for fid in body.fail_target_ids if fid and fid.strip()}

    with manager.catalog._exclusive(), _STORE_LOCK:
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        workflow_id = str(row["workflow_id"])
        period = str(row.get("period_label") or "")

        plan_name = "临时交付"
        plan_require_finalized = False
        resolved_targets: list[dict[str, Any]] = []
        store = _load_store(manager)
        plan = store["plans"].get(body.plan_id.strip())
        submission, binding = _submission(manager, row, request, body, plan)
        if submission:
            previous = submission.lookup(store, run_id)
            if previous:
                log.info("report_delivery_replayed", run_id=run_id)
                return {"run_id": run_id, "execution": previous, "replayed": True}
        if body.plan_id.strip():
            if not isinstance(plan, dict) or plan.get("workflow_id") != workflow_id:
                raise WorkflowError("指定的交付方案不存在", "delivery_plan_not_found", 404)
            plan_name = str(plan.get("name") or body.plan_id)
            plan_require_finalized = bool(plan.get("require_finalized", False))
            resolved_targets = [copy.deepcopy(t) for t in (plan.get("targets") or [])]
        elif body.targets:
            resolved_targets = [_normalize_target(t, i) for i, t in enumerate(body.targets)]
        else:
            raise WorkflowError(
                "请选择已保存的交付方案或提供交付目标", "delivery_targets_required", 422
            )

        results = [
            _dispatch_single_target(
                manager,
                row,
                tgt,
                plan_require_finalized=plan_require_finalized,
                principal_id=body.principal_id,
                principal_groups=body.principal_groups,
                is_admin=body.is_admin,
                fail_ids=fail_ids,
                now=now,
            )
            for tgt in resolved_targets
        ]
        overall, counts = _summarize_execution(results)
        row["delivery_status"] = "complete" if overall == "complete" else "incomplete"
        if isinstance(row.get("quality_gates"), dict):
            row["quality_gates"]["six_states"] = quality_gates.compute_six_states(row)
        row["updated_at"] = now
        manager.catalog._save()

        delivery_id = f"dlv_{uuid.uuid4().hex[:10]}"
        execution = {
            "id": delivery_id,
            "run_id": run_id,
            "workflow_id": workflow_id,
            "period": period,
            "plan_id": body.plan_id.strip(),
            "plan_name": plan_name,
            "plan_require_finalized": plan_require_finalized,
            "status": overall,
            "counts": counts,
            "targets_snapshot": resolved_targets,
            "results": results,
            "retry_count": 0,
            "note": body.note.strip(),
            "created_at": now,
            "updated_at": now,
        }
        if submission:
            execution["submission_binding"] = binding
            submission.record(store, execution)
        store["executions"][delivery_id] = execution
        _save_store(manager, store)

    log.info(
        "report_run_delivery_executed",
        run_id=run_id,
        delivery_id=delivery_id,
        status=overall,
        delivered=counts["delivered"],
        total=counts["total"],
    )
    return {"run_id": run_id, "execution": execution}


def retry_failed_delivery_targets(
    run_id: str, delivery_id: str, body: RetryDeliveryRequest, request: Request
) -> dict[str, Any]:
    """Item 24: retry ONLY non-delivered targets without re-sending already succeeded ones."""
    manager = _manager(request)
    now = time.time()
    fail_ids = {fid.strip() for fid in body.fail_target_ids if fid and fid.strip()}

    with manager.catalog._exclusive(), _STORE_LOCK:
        store = _load_store(manager)
        existing = store["executions"].get(delivery_id)
        if not isinstance(existing, dict) or existing.get("run_id") != run_id:
            raise WorkflowError("交付执行记录不存在", "delivery_execution_not_found", 404)
        execution = copy.deepcopy(existing)

        targets_by_id = {t["id"]: t for t in (execution.get("targets_snapshot") or [])}
        retried_ids: list[str] = []
        skipped_delivered_ids: list[str] = []

        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        plan = store["plans"].get(execution.get("plan_id"))
        submission, _ = _submission(manager, row, request, body, plan, execution)
        replay = bool(submission and submission.lookup(store, run_id, delivery_id))
        if replay or (submission and all(r["status"] == "delivered" for r in execution["results"])):
            if submission and not replay:
                submission.record(store, execution)
                _save_store(manager, store)
            log.info(
                "report_delivery_retry_skipped",
                run_id=run_id,
                delivery_id=delivery_id,
                replayed=replay,
            )
            return {
                "run_id": run_id,
                "execution": execution,
                "retried_target_ids": [],
                "skipped_delivered_ids": [
                    r["target_id"] for r in execution["results"] if r["status"] == "delivered"
                ],
                "replayed": replay,
            }
        updated_results: list[dict[str, Any]] = []
        for prev in execution.get("results") or []:
            tid = str(prev.get("target_id") or "")
            if prev.get("status") == "delivered":
                skipped_delivered_ids.append(tid)
                updated_results.append(prev)
                continue
            spec = targets_by_id.get(tid)
            if spec is None:
                updated_results.append(prev)
                continue
            retried_ids.append(tid)
            updated_results.append(
                _dispatch_single_target(
                    manager,
                    row,
                    spec,
                    plan_require_finalized=bool(execution.get("plan_require_finalized", False)),
                    principal_id=body.principal_id,
                    principal_groups=body.principal_groups,
                    is_admin=body.is_admin,
                    fail_ids=fail_ids,
                    now=now,
                    previous_attempts=int(prev.get("attempt_count") or 1),
                )
            )

        overall, counts = _summarize_execution(updated_results)
        row["delivery_status"] = "complete" if overall == "complete" else "incomplete"
        if isinstance(row.get("quality_gates"), dict):
            row["quality_gates"]["six_states"] = quality_gates.compute_six_states(row)
        row["updated_at"] = now
        manager.catalog._save()

        execution["results"] = updated_results
        execution["status"] = overall
        execution["counts"] = counts
        execution["retry_count"] = int(execution.get("retry_count") or 0) + 1
        execution["last_retried_target_ids"] = retried_ids
        execution["last_skipped_delivered_ids"] = skipped_delivered_ids
        execution["updated_at"] = now

        if submission:
            submission.record(store, execution)
        store["executions"][delivery_id] = execution
        _save_store(manager, store)

    log.info(
        "report_run_delivery_retried",
        run_id=run_id,
        delivery_id=delivery_id,
        retried=len(retried_ids),
        skipped_delivered=len(skipped_delivered_ids),
        status=overall,
    )
    return {
        "run_id": run_id,
        "execution": execution,
        "retried_target_ids": retried_ids,
        "skipped_delivered_ids": skipped_delivered_ids,
    }
