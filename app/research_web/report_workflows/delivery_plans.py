"""Phase 4C: Reusable multi-target delivery plans, per-target ACL/version checks, and selective failure retry."""

from __future__ import annotations

import copy
import hashlib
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

from .. import qa_execution
from ..scenario_handoffs import trusted_context
from ..store import StoreError
from . import collaboration_acl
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
    group_id: str = Field(default="", max_length=64)
    expires_at: float | None = Field(default=None, gt=0, allow_inf_nan=False)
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
    fmts = [f.strip().lower() for f in spec.formats] or list(profile["default_formats"])
    if (
        not spec.recipient.strip()
        or not spec.label.strip()
        or len(set(fmts)) != len(fmts)
        or not set(fmts).issubset(DELIVERY_FORMATS)
        or (spec.content_profile == "customer_final_pdf" and fmts != ["pdf"])
        or (spec.content_profile == "full_with_workbook" and not {"docx", "xlsx"}.issubset(fmts))
        or (spec.content_profile != "full_with_workbook" and "xlsx" in fmts)
        or (spec.content_profile == "executive_summary" and not set(fmts).issubset({"md", "html"}))
        or (spec.version_mode == "latest_finalized" and spec.channel != "personal_library")
    ):
        raise WorkflowError(
            "请核对收件人、内容范围、固定版本和必需格式", "delivery_scope_invalid", 422
        )
    return {
        "id": spec.id.strip() or f"tgt_{idx + 1}_{uuid.uuid4().hex[:6]}",
        "label": spec.label.strip(),
        "recipient": spec.recipient.strip(),
        "channel": spec.channel,
        "content_profile": spec.content_profile,
        "formats": fmts,
        "destination": spec.destination.strip(),
        "require_finalized": bool(spec.require_finalized or profile["require_finalized"]),
        "group_id": spec.group_id.strip(),
        "expires_at": spec.expires_at,
        "version_mode": spec.version_mode,
    }


def _catalog_payload() -> dict[str, Any]:
    return {
        "channels": DELIVERY_CHANNELS,
        "content_profiles": CONTENT_PROFILES,
        "formats": DELIVERY_FORMATS,
    }


def _plan_owner(manager, workflow_id):
    principal = manager.require_weekly_owner()["id"]
    if collaboration_acl._policy_for_workflow(manager, workflow_id)["owner_id"] != principal:
        raise WorkflowError("仅报告所有者可管理交付方案", "delivery_owner_required", 403)
    return principal


def list_workflow_delivery_plans(workflow_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    _plan_owner(manager, workflow_id)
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
    _plan_owner(manager, workflow_id)
    if workflow_id not in manager.catalog.data.get("workflows", {}):
        raise WorkflowError("报告项目不存在", "workflow_not_found", 404)
    now = time.time()
    pid = body.plan_id.strip() or f"dplan_{uuid.uuid4().hex[:10]}"
    targets = [_normalize_target(t, idx) for idx, t in enumerate(body.targets)]
    _validate_ids(targets)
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
        if prev and prev.get("workflow_id") != workflow_id:
            raise WorkflowError("交付方案不存在", "delivery_plan_not_found", 404)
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
    _plan_owner(manager, workflow_id)
    with _STORE_LOCK:
        store = _load_store(manager)
        target = store["plans"].get(plan_id)
        if not isinstance(target, dict) or target.get("workflow_id") != workflow_id:
            raise WorkflowError("交付方案不存在", "delivery_plan_not_found", 404)
        del store["plans"][plan_id]
        _save_store(manager, store)
    log.info("report_delivery_plan_deleted", workflow_id=workflow_id, plan_id=plan_id)
    return {"workflow_id": workflow_id, "deleted": plan_id}


def _validate_ids(targets):
    if not targets or len({t["id"] for t in targets}) != len(targets):
        raise WorkflowError("交付目标为空或标识重复", "delivery_target_invalid", 422)


def _digest(value):
    return hashlib.sha256(
        json.dumps(value, sort_keys=True, ensure_ascii=False).encode()
    ).hexdigest()


def _authorized(manager, row, principal, target=None):
    clean = copy.deepcopy(row)
    clean["artifacts"] = []
    collab = clean.get("collaboration") or {}
    collab["grants"] = [
        g for g in collab.get("grants", []) if not g.get("section_ref") and not g.get("filename")
    ]
    clean["collaboration"] = collab
    checks = [("read", "report_body")]
    if target:
        action = CHANNEL_BY_ID[target["channel"]]["default_action"]
        scope = (
            "customer_pdf" if target["content_profile"] == "customer_final_pdf" else "report_body"
        )
        checks.append((action, scope))
        if "xlsx" in target["formats"]:
            checks.extend(
                [("read", "workbook"), ("workbook_use", "workbook"), (action, "workbook")]
            )
    return all(
        collaboration_acl.evaluate_run_access(
            manager, clean, principal_id=principal, action=a, resource_scope=s
        )["allowed"]
        for a, s in checks
    )


def _source(manager, run_id, claimed=""):
    row = manager.catalog.data["runs"].get(run_id)
    principal = manager.require_weekly_owner()["id"]
    if (
        not row
        or row.get("status") == "cancelled"
        or not principal
        or (claimed and claimed != principal)
        or not _authorized(manager, row, principal)
    ):
        raise WorkflowError("当前账号无权查看交付记录", "delivery_access_denied", 403)
    if row.get("session_id"):
        service = manager.service
        session = service.store.session(row["session_id"])
        binding = session.get("report_workflow") or {}
        if (
            session.get("data_only")
            or session.get("mcp_data_grant_id")
            or qa_execution.retired(service, session)
            or binding.get("run_id") != run_id
            or binding.get("workflow_id") != row["workflow_id"]
        ):
            raise WorkflowError("交付来源不可用", "delivery_source_invalid", 403)
        trusted_context(
            service, row["session_id"], check_capabilities=False, read_only=service.service_only
        )
    return row, principal


def _verify_file(manager, row, item):
    name = item["name"]
    if Path(name).name != name or not item.get("valid", True):
        return False
    if row.get("session_id") and item.get("id") and not row.get("editor"):
        store = manager.service.store
        session = store.session(row["session_id"])
        if (
            (session.get("report_workflow") or {}).get("run_id") != row["id"]
            or session.get("files", {}).get(item["id"]) != item.get("path")
            or not str(item.get("path")).startswith("outputs/")
        ):
            return False
        stream, actual = store.open_file(row["session_id"], item["id"])
    else:
        path, _ = manager.harness.artifact_file(row["id"], name)
        root = manager.catalog.run_path(row["id"]) / "outputs"
        if root.is_symlink() or path != root / name or path.stat().st_nlink != 1:
            return False
        stream, actual = path.open("rb"), path.name
    with stream:
        sha = hashlib.sha256()
        for chunk in iter(lambda: stream.read(65536), b""):
            sha.update(chunk)
    versions = ((row.get("editor") or {}).get("versions") or {}).get(name, [])
    return (
        actual == name
        and sha.hexdigest() == item.get("sha256")
        and (not versions or versions[-1]["sha"] == sha.hexdigest())
    )


def _approved_at(row):
    binding = row.get("external_finalization_binding") or row.get("finalization_binding") or {}
    return binding.get("finalized_at") or row.get("finalized_at") or 0


def _latest(manager, row, principal):
    candidates = sorted(
        (
            r
            for r in manager.catalog.data["runs"].values()
            if r.get("workflow_id") == row["workflow_id"]
            and r.get("period_label") == row.get("period_label")
            and r.get("finalization_status") == "finalized"
        ),
        key=_approved_at,
        reverse=True,
    )
    for r in candidates:
        try:
            _source(manager, r["id"], principal)
            if manager.runtime.public_run(r).get("finalization_status") == "finalized":
                return r["id"]
        except StoreError:
            continue
    return None


def _check(manager, row, principal, target, require_final, now):
    if not _authorized(manager, row, principal, target):
        return "blocked_acl", "来源权限不足，请复核授权", None
    if target.get("expires_at") is not None and now >= target["expires_at"]:
        return "expired", "目标期限已过，请重新审批", None
    final = row.get("finalization_status") == "finalized"
    if row.get("finalization_status") == "invalidated" or (
        final and manager.runtime.public_run(row).get("finalization_status") != "finalized"
    ):
        return "changed", "批准版本已失效，请重新定稿", None
    if (
        final
        and target["version_mode"] == "latest_finalized"
        and _latest(manager, row, principal) != row["id"]
    ):
        return "changed", "已有更新定稿，请从报告历史打开最新版", None
    external = target["channel"] in ("email", "feishu", "wecom")
    if not final and (
        external
        or require_final
        or target["require_finalized"]
        or target["version_mode"] == "latest_finalized"
    ):
        return "blocked_not_finalized", "请先完成定稿", None
    files = []
    missing = []
    missing_formats = []
    for fmt in target["formats"]:
        matches = [
            a
            for a in row.get("artifacts", [])
            if Path(a.get("name", "")).suffix.lower() == "." + fmt
        ]
        if len(matches) > 1:
            return "reapproval", f"存在多个 {fmt.upper()} 附件，请明确唯一原件后重新审批", None
        if not matches:
            missing_formats.append(fmt)
            missing.append(f"请补齐 {fmt.upper()} 附件")
            continue
        item = matches[0]
        try:
            if not _verify_file(manager, row, item):
                return "changed", f"{fmt.upper()} 内容或来源已变化，请重新核验", None
        except (OSError, StoreError) as exc:
            log.warning("delivery_file_unavailable", error_type=type(exc).__name__)
            missing.append(f"{fmt.upper()} 无法读取，请检查来源")
            if not item.get("sha256"):
                return "reapproval", f"{fmt.upper()} 无法核对原件摘要，请重新审批", None
        files.append({"name": item["name"], "sha256": item["sha256"]})
    binding = row.get("external_finalization_binding") or row.get("finalization_binding") or {}
    manifest = {
        "run_id": row["id"],
        "period": row.get("period_label"),
        "finalized": final,
        "approved_at": binding.get("finalized_at") or row.get("finalized_at"),
        "approval_digest": _digest(binding),
        "files": files,
        "scope_digest": _digest(target),
        "principal": principal,
    }
    if missing:
        manifest["missing_formats"] = missing_formats
        return "missing", "；".join(missing), manifest
    if external:
        return "reapproval", "待确认实际收件范围与来源外发许可，已暂停", manifest
    return "registered", "已登记，送达待核实", manifest


def _summary(ex):
    results = ex["results"]
    counts = {
        s: sum(r["status"] == s for r in results) for s in ("delivered", "registered", "failed")
    }
    counts["blocked"] = len(results) - sum(counts.values())
    counts["total"] = len(results)
    ex["counts"] = counts
    ex["status"] = (
        "registered"
        if counts["registered"] == len(results)
        else "partial" if counts["registered"] else "failed"
    )


def _evaluate(manager, row, principal, ex, plan, fail_ids, now):
    previous = {r["target_id"]: r for r in ex["results"]}
    pending = {}
    paused = set()
    for t in ex["targets_snapshot"]:
        tid = t["id"]
        old = previous.get(tid, {})
        if old and old["status"] not in ("missing", "failed", "paused", "blocked_not_finalized"):
            if old["status"] != "registered":
                paused.add(t.get("group_id"))
            continue
        status, message, manifest = _check(
            manager, row, principal, t, ex["plan_require_finalized"], now
        )
        if ex["plan_id"] and (
            not plan
            or plan["workflow_id"] != row["workflow_id"]
            or plan["require_finalized"] != ex["plan_require_finalized"]
            or t not in plan["targets"]
            or (
                t.get("group_id")
                and [x for x in plan["targets"] if x.get("group_id") == t["group_id"]]
                != [x for x in ex["targets_snapshot"] if x.get("group_id") == t["group_id"]]
            )
        ):
            status, message = "reapproval", "方案、收件范围或组合已变化，请重新审批"
        pinned = old.get("manifest")
        if status not in ("blocked_acl", "expired"):
            if old.get("status") == "missing" and "missing_formats" not in (pinned or {}):
                status, message = "reapproval", "缺件记录缺少原版本证据，请重新审批"
                manifest = None
            elif pinned and pinned != manifest:
                # Only new formats may be added. Keep earlier attempts immutable.
                supplement = (
                    old["status"] == "missing"
                    and manifest is not None
                    and {
                        **manifest,
                        "files": pinned["files"],
                        "missing_formats": pinned["missing_formats"],
                    }
                    == pinned
                    and all(item in manifest["files"] for item in pinned["files"])
                )
                if not supplement:
                    status, message = "changed", "原版本不可用，禁止改用新版本"
                    manifest = pinned
        if status == "registered" and tid in fail_ids:
            status, message = "failed", "模拟登记失败，未发送"
        if status != "registered":
            paused.add(t.get("group_id"))
        pending[tid] = {
            **t,
            "target_id": tid,
            "status": status,
            "message": message,
            "manifest": manifest or pinned,
            "attempt_count": old.get("attempt_count", 0) + 1,
            "last_attempt_at": now,
            "delivered_at": None,
            "delivered_files": [],
        }
    for tid, r in pending.items():
        if r.get("group_id") and r["group_id"] in paused and r["status"] == "registered":
            r.update(status="paused", message="等待同组目标全部通过核验")
        attempt = {k: r[k] for k in ("status", "message", "last_attempt_at", "manifest")}
        attempt["id"] = uuid.uuid4().hex
        r["attempts"] = [*previous.get(tid, {}).get("attempts", []), attempt]
        previous[tid] = r
    ex["results"] = list(previous.values())
    _summary(ex)
    return list(pending)


def _visible(manager, row, principal, ex):
    if ex.get("principal") not in (None, principal):
        return False
    if not ex.get("targets_snapshot"):
        return False
    if (not ex.get("principal") or ex.get("plan_id")) and collaboration_acl._policy_for_workflow(
        manager, row["workflow_id"]
    )["owner_id"] != principal:
        return False
    return all(_authorized(manager, row, principal, t) for t in ex["targets_snapshot"])


def list_run_deliveries(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    with manager.catalog._exclusive(), _STORE_LOCK:
        row, principal = _source(manager, run_id)
        executions = []
        for ex in _load_store(manager)["executions"].values():
            if ex.get("run_id") != run_id or not _visible(manager, row, principal, ex):
                continue
            targets = {t["id"]: t for t in ex["targets_snapshot"]}
            for r in ex["results"]:
                if r["status"] == "delivered" and not r.get("attempts"):
                    r.update(
                        status="registered",
                        message="已登记，送达待核实",
                        delivered_at=None,
                        delivered_files=[],
                    )
                if r.get("manifest") and r["status"] == "registered":
                    state, msg, current = _check(
                        manager,
                        row,
                        principal,
                        targets[r["target_id"]],
                        ex["plan_require_finalized"],
                        time.time(),
                    )
                    if state != "registered" or current != r["manifest"]:
                        r.update(
                            status="expired" if state == "expired" else "changed",
                            message=msg if state != "registered" else "原批准版本已更正",
                        )
            _summary(ex)
            executions.append(ex)
        executions.sort(key=lambda e: e["updated_at"], reverse=True)
        return {
            "run_id": run_id,
            "workflow_id": row["workflow_id"],
            "executions": executions,
            "latest_finalized_run_id": _latest(manager, row, principal),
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


def _recheck_registered_manifests(manager, row, principal, ex, now: float) -> None:
    targets = {t["id"]: t for t in (ex.get("targets_snapshot") or [])}
    for r in ex.get("results") or []:
        if r.get("manifest") and r.get("status") == "registered":
            target = targets.get(r["target_id"])
            if target is None:
                continue
            state, _, current = _check(
                manager, row, principal, target, bool(ex.get("plan_require_finalized")), now
            )
            if state != "registered" or current != r["manifest"]:
                raise WorkflowError("批准版本已变化，请重新核验", "delivery_version_changed", 409)


def execute_run_delivery(
    run_id: str, body: ExecuteDeliveryRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    with manager.catalog._exclusive(), _STORE_LOCK:
        row, principal = _source(manager, run_id, body.principal_id)
        now = time.time()
        store = _load_store(manager)
        pid = body.plan_id.strip()
        plan = store["plans"].get(pid)
        submission, binding = _submission(manager, row, request, body, plan)
        if submission:
            previous = submission.lookup(store, run_id)
            if previous:
                _recheck_registered_manifests(manager, row, principal, previous, now)
                log.info("report_delivery_replayed", run_id=run_id)
                return {"run_id": run_id, "execution": previous, "replayed": True}
        if pid:
            _plan_owner(manager, row["workflow_id"])
        if pid and (not plan or plan["workflow_id"] != row["workflow_id"]):
            raise WorkflowError("指定的交付方案不存在", "delivery_plan_not_found", 404)
        specs = [DeliveryTargetSpec(**t) for t in plan["targets"]] if plan else body.targets
        targets = [_normalize_target(t, i) for i, t in enumerate(specs)]
        if plan:
            plan["targets"] = targets
        _validate_ids(targets)
        ex = {
            "id": "deliv_" + uuid.uuid4().hex,
            "run_id": run_id,
            "principal": principal,
            "workflow_id": row["workflow_id"],
            "period": row.get("period_label", ""),
            "plan_id": pid,
            "plan_name": plan["name"] if plan else "临时交付",
            "plan_require_finalized": bool(plan and plan["require_finalized"]),
            "targets_snapshot": targets,
            "results": [],
            "retry_count": 0,
            "note": body.note.strip(),
            "created_at": now,
            "updated_at": now,
        }
        _evaluate(manager, row, principal, ex, plan, set(body.fail_target_ids), now)
        if submission:
            ex["submission_binding"] = binding
            submission.record(store, ex)
        store["executions"][ex["id"]] = ex
        _save_store(manager, store)
        log.info("report_delivery_checked", run_id=run_id, status=ex["status"])
        return {"run_id": run_id, "execution": ex}


def retry_failed_delivery_targets(
    run_id: str, delivery_id: str, body: RetryDeliveryRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    with manager.catalog._exclusive(), _STORE_LOCK:
        row, principal = _source(manager, run_id, body.principal_id)
        store = _load_store(manager)
        ex = store["executions"].get(delivery_id)
        if not ex or ex.get("run_id") != run_id or not _visible(manager, row, principal, ex):
            raise WorkflowError("交付执行记录不存在", "delivery_execution_not_found", 404)
        if not ex.get("principal"):
            raise WorkflowError("历史登记缺少版本证据，请重新审批", "delivery_legacy", 409)
        now = time.time()
        plan = store["plans"].get(ex.get("plan_id"))
        submission, _ = _submission(manager, row, request, body, plan, ex)
        if submission and submission.lookup(store, run_id, delivery_id):
            _recheck_registered_manifests(manager, row, principal, ex, now)
            log.info(
                "report_delivery_retry_skipped",
                run_id=run_id,
                delivery_id=delivery_id,
                replayed=True,
            )
            return {
                "run_id": run_id,
                "execution": ex,
                "retried_target_ids": [],
                "skipped_delivered_ids": [
                    r["target_id"] for r in ex["results"] if r["status"] == "delivered"
                ],
                "replayed": True,
            }
        ids = _evaluate(
            manager,
            row,
            principal,
            ex,
            plan,
            set(body.fail_target_ids),
            now,
        )
        if ids:
            ex.update(retry_count=ex["retry_count"] + 1, updated_at=now)
            if submission:
                submission.record(store, ex)
            _save_store(manager, store)
        elif submission:
            submission.record(store, ex)
            _save_store(manager, store)
        log.info("report_delivery_rechecked", run_id=run_id, targets=len(ids))
        return {
            "run_id": run_id,
            "execution": ex,
            "retried_target_ids": ids,
            "skipped_delivered_ids": [
                r["target_id"] for r in ex["results"] if r["status"] == "delivered"
            ],
        }
