"""Phase 4C: Reusable multi-target delivery plans, per-target ACL/version checks, and selective failure retry."""

from __future__ import annotations

import asyncio
import copy
import json
import os
import smtplib
import ssl
import tempfile
import threading
import time
import uuid
from concurrent.futures import ThreadPoolExecutor
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal

import httpx
from fastapi import Request
from pydantic import BaseModel, Field

from core.observability import get_logger

from ..automation.delivery import BeforeSendError
from ..automation.models import AutomationError
from ..automation.transport import DeliveryTransport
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
    {"id": "dingtalk", "label": "钉钉通知/发送", "default_action": "external_send"},
    {"id": "webhook", "label": "Webhook 通知/发送", "default_action": "external_send"},
    {"id": "email", "label": "邮件通知/发送", "default_action": "external_send"},
]

_OUTBOUND_CHANNELS: frozenset[str] = frozenset({"feishu", "wecom", "dingtalk", "webhook", "email"})

_KIND_TO_DELIVERY_CHANNEL: dict[str, str] = {
    "feishu": "feishu",
    "feishu_app": "feishu",
    "wecom": "wecom",
    "dingtalk": "dingtalk",
    "webhook": "webhook",
    "smtp": "email",
}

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
        "dingtalk",
        "webhook",
        "email",
    ] = "download_bundle"
    channel_id: str = Field(default="", max_length=120)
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
    dry_run: bool = False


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
        "channel_id": spec.channel_id.strip(),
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


def list_available_channels(service: Any) -> dict[str, Any]:
    """Read-only list of configured DeliveryChannelStore entries (never exposes secrets/endpoints)."""
    channel_store = getattr(service, "delivery_channels", None) if service is not None else None
    if channel_store is None or not hasattr(channel_store, "list"):
        return {"items": [], "total": 0}
    try:
        raw = channel_store.list()
    except Exception as exc:  # noqa: BLE001
        log.warning("report_delivery_channels_list_failed", error_type=type(exc).__name__)
        return {"items": [], "total": 0}
    items: list[dict[str, Any]] = []
    for row in raw.get("items") or []:
        if not isinstance(row, dict):
            continue
        kind = str(row.get("kind") or "").strip().lower()
        mapped = _KIND_TO_DELIVERY_CHANNEL.get(kind)
        if not mapped:
            continue
        items.append(
            {
                "id": str(row.get("id") or ""),
                "name": str(row.get("name") or row.get("id") or ""),
                "kind": kind,
                "delivery_channel": mapped,
                "enabled": bool(row.get("enabled", True)),
                "configured": bool(row.get("configured", False)),
            }
        )
    return {"items": items, "total": len(items)}


def list_available_channels_route(request: Request) -> dict[str, Any]:
    research = getattr(request.app.state, "research", None)
    return list_available_channels(research)


def _resolve_store_channel(
    channel_store: Any, target: dict[str, Any]
) -> tuple[dict[str, Any] | None, str]:
    """Resolve an outbound channel row from DeliveryChannelStore without reading secrets."""
    if channel_store is None or not hasattr(channel_store, "list"):
        return None, ""
    try:
        rows = [r for r in (channel_store.list().get("items") or []) if isinstance(r, dict)]
    except Exception as exc:  # noqa: BLE001
        log.warning("report_delivery_channel_lookup_failed", error_type=type(exc).__name__)
        return None, ""

    wanted_id = str(target.get("channel_id") or "").strip()
    if wanted_id:
        for row in rows:
            if str(row.get("id") or "") == wanted_id:
                if row.get("enabled", True) and row.get("configured", False):
                    return row, str(row.get("name") or wanted_id)
                return None, str(row.get("name") or wanted_id)
        return None, ""

    wanted_channel = str(target.get("channel") or "").strip().lower()
    for row in rows:
        kind = str(row.get("kind") or "").strip().lower()
        if (
            _KIND_TO_DELIVERY_CHANNEL.get(kind) == wanted_channel
            and row.get("enabled", True)
            and row.get("configured", False)
        ):
            return row, str(row.get("name") or row.get("id") or "")
    return None, ""


def _build_outbound_message_preview(
    row: dict[str, Any],
    workflow_name: str,
    target: dict[str, Any],
    files: list[dict[str, str]],
) -> str:
    profile = PROFILE_BY_ID.get(target["content_profile"], CONTENT_PROFILES[3])
    period = str(row.get("period_label") or "")
    title = f"{workflow_name} · {period}".strip(" ·")
    primary = files[0] if files else {"name": "report.docx", "sha256": "current"}
    return (
        f"【{title}】{target['label']}（{profile['label']}）｜"
        f"接收方：{target['recipient']}｜"
        f"{len(files)} 个文件（{primary['name']} · SHA-256 {primary['sha256'] or 'current'}）"
    )


def _run_transport_send(transport: Any, channel_row: dict[str, Any], event: dict[str, Any]) -> None:
    """Execute async DeliveryTransport safely from sync route handler without nesting event loops."""

    async def _do_send() -> None:
        await transport(channel_row, event)

    try:
        asyncio.get_running_loop()
    except RuntimeError:
        asyncio.run(_do_send())
        return
    with ThreadPoolExecutor(max_workers=1) as pool:
        pool.submit(asyncio.run, _do_send()).result(timeout=15.0)


def _preview_single_target(
    manager,
    row: dict[str, Any],
    workflow_name: str,
    target: dict[str, Any],
    *,
    plan_require_finalized: bool,
    principal_id: str,
    principal_groups: list[str],
    is_admin: bool,
    channel_store: Any = None,
) -> dict[str, Any]:
    tid = target["id"]
    channel_id = str(target.get("channel_id") or "").strip()
    channel_info = CHANNEL_BY_ID.get(target["channel"], DELIVERY_CHANNELS[0])
    profile_info = PROFILE_BY_ID.get(target["content_profile"], CONTENT_PROFILES[3])
    must_be_final = bool(plan_require_finalized or target.get("require_finalized"))
    is_finalized = str(row.get("finalization_status") or "") == "finalized"
    files = _match_run_artifacts(row, list(target.get("formats") or []))
    preview_text = _build_outbound_message_preview(row, workflow_name, target, files)

    resolved_row, resolved_name = (
        _resolve_store_channel(channel_store, target)
        if target["channel"] in _OUTBOUND_CHANNELS
        else (None, channel_info["label"])
    )
    eff_channel_id = str(resolved_row.get("id") or "") if resolved_row else channel_id
    eff_channel_name = resolved_name or channel_info["label"]

    status = "ready"
    reason = "校验通过，可推送"

    if must_be_final and not is_finalized:
        status = "blocked_unfinalized"
        reason = "该交付目标要求已定稿正式版本，当前期次尚未定稿"
    elif principal_id.strip():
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
            status = "blocked_acl"
            reason = f"权限校验未通过（需要 {resource_scope}:{required_action}）：{acl['reason']}"

    if status == "ready" and target["channel"] in _OUTBOUND_CHANNELS:
        if channel_store is not None and resolved_row is None:
            status = "channel_unconfigured"
            reason = (
                f"指定的投递渠道 {channel_id} 未配置或已停用"
                if channel_id
                else f"工作台尚未配置可用的「{channel_info['label']}」渠道，请先在设置中配置"
            )
        elif channel_store is None and channel_id:
            status = "channel_unconfigured"
            reason = f"工作台渠道存储未就绪，无法解析渠道 {channel_id}"

    return {
        "target_id": tid,
        "label": target["label"],
        "recipient": target["recipient"],
        "channel": target["channel"],
        "channel_id": eff_channel_id,
        "channel_name": eff_channel_name,
        "content_profile": target["content_profile"],
        "content_profile_label": str(profile_info["label"]),
        "formats": list(target.get("formats") or []),
        "status": status,
        "reason": reason,
        "files": files,
        "message_preview": preview_text,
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
    channel_store: Any = None,
    transport: Any = None,
    workflow_name: str = "",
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
            "channel_id": str(target.get("channel_id") or ""),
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
                "channel_id": str(target.get("channel_id") or ""),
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
            "channel_id": str(target.get("channel_id") or ""),
            "content_profile": target["content_profile"],
            "formats": list(target.get("formats") or []),
            "status": "failed",
            "attempt_count": attempts,
            "delivered_files": [],
            "message": f"渠道 {channel_info['label']} 投递失败，可单独重试该未成功目标",
            "last_attempt_at": now,
            "delivered_at": None,
        }

    # 4. Real DeliveryTransport dispatch when outbound target explicitly binds a channel_id
    explicit_channel_id = str(target.get("channel_id") or "").strip()
    transport_used = False
    if target["channel"] in _OUTBOUND_CHANNELS and explicit_channel_id:
        if channel_store is None:
            return {
                "target_id": tid,
                "label": target["label"],
                "recipient": target["recipient"],
                "channel": target["channel"],
                "channel_id": explicit_channel_id,
                "content_profile": target["content_profile"],
                "formats": list(target.get("formats") or []),
                "status": "failed",
                "attempt_count": attempts,
                "delivered_files": [],
                "message": "工作台投递渠道存储未就绪，可配置后单独重试该目标",
                "last_attempt_at": now,
                "delivered_at": None,
            }
        channel_row, _ch_name = _resolve_store_channel(channel_store, target)
        if channel_row is None:
            return {
                "target_id": tid,
                "label": target["label"],
                "recipient": target["recipient"],
                "channel": target["channel"],
                "channel_id": explicit_channel_id,
                "content_profile": target["content_profile"],
                "formats": list(target.get("formats") or []),
                "status": "failed",
                "attempt_count": attempts,
                "delivered_files": [],
                "message": "所选投递渠道未配置或已停用，请检查渠道配置后重试该目标",
                "last_attempt_at": now,
                "delivered_at": None,
            }
        active_transport = transport if transport is not None else DeliveryTransport(channel_store)
        event = {
            "event_id": f"report-dlv-{uuid.uuid4().hex}",
            "kind": "report_delivery",
            "status": "delivered",
            "run_id": str(row.get("id") or ""),
            "workflow_id": str(row.get("workflow_id") or ""),
            "period": str(row.get("period_label") or ""),
            "summary": _build_outbound_message_preview(
                row, workflow_name or str(row.get("workflow_id") or ""), target, files
            ),
            "files": files,
        }
        try:
            _run_transport_send(active_transport, channel_row, event)
            transport_used = True
        except (
            AutomationError,
            BeforeSendError,
            httpx.HTTPError,
            smtplib.SMTPException,
            OSError,
            TimeoutError,
            ssl.SSLError,
            RuntimeError,
        ) as exc:
            log.warning(
                "report_delivery_transport_failed",
                run_id=str(row.get("id") or ""),
                target_id=tid,
                channel_kind=str(channel_row.get("kind") or ""),
                error_type=type(exc).__name__,
            )
            return {
                "target_id": tid,
                "label": target["label"],
                "recipient": target["recipient"],
                "channel": target["channel"],
                "channel_id": explicit_channel_id,
                "content_profile": target["content_profile"],
                "formats": list(target.get("formats") or []),
                "status": "failed",
                "attempt_count": attempts,
                "delivered_files": [],
                "message": f"渠道「{channel_row.get('name') or channel_info['label']}」真实投递失败，可单独重试该目标",
                "last_attempt_at": now,
                "delivered_at": None,
            }

    # 5. Success: record immutable delivery audit in 4A (preserved even after share revocation)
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
        "channel_id": explicit_channel_id,
        "transport_dispatched": transport_used,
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


def preview_run_delivery(
    run_id: str, body: ExecuteDeliveryRequest, request: Request
) -> dict[str, Any]:
    """Read-only dry_run preview checking finalization, ACL, SHA-256 & DeliveryChannelStore without sending."""
    manager = _manager(request)
    research = getattr(request.app.state, "research", None)
    channel_store = getattr(research, "delivery_channels", None) if research is not None else None

    with manager.catalog._exclusive(), _STORE_LOCK:
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        workflow_id = str(row["workflow_id"])
        wf_row = manager.catalog.data.get("workflows", {}).get(workflow_id) or {}
        workflow_name = str(wf_row.get("name") or workflow_id)
        period = str(row.get("period_label") or "")
        final_status = str(row.get("finalization_status") or "draft")

        plan_name = "临时交付"
        plan_require_finalized = False
        resolved_targets: list[dict[str, Any]] = []
        store = _load_store(manager)
        plan = store["plans"].get(body.plan_id.strip())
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

        preview_targets = [
            _preview_single_target(
                manager,
                row,
                workflow_name,
                tgt,
                plan_require_finalized=plan_require_finalized,
                principal_id=body.principal_id,
                principal_groups=body.principal_groups,
                is_admin=body.is_admin,
                channel_store=channel_store,
            )
            for tgt in resolved_targets
        ]

    counts = {
        "total": len(preview_targets),
        "ready": sum(1 for t in preview_targets if t["status"] == "ready"),
        "blocked_acl": sum(1 for t in preview_targets if t["status"] == "blocked_acl"),
        "blocked_unfinalized": sum(
            1 for t in preview_targets if t["status"] == "blocked_unfinalized"
        ),
        "channel_unconfigured": sum(
            1 for t in preview_targets if t["status"] == "channel_unconfigured"
        ),
    }
    return {
        "run_id": run_id,
        "workflow_id": workflow_id,
        "period": period,
        "dry_run": True,
        "plan_id": body.plan_id.strip(),
        "plan_name": plan_name,
        "finalization_status": final_status,
        "can_execute": counts["ready"] > 0,
        "counts": counts,
        "targets": preview_targets,
    }


def execute_run_delivery(
    run_id: str, body: ExecuteDeliveryRequest, request: Request
) -> dict[str, Any]:
    if body.dry_run:
        return preview_run_delivery(run_id, body, request)

    manager = _manager(request)
    research = getattr(request.app.state, "research", None)
    channel_store = getattr(research, "delivery_channels", None) if research is not None else None
    custom_transport = getattr(request.app.state, "report_delivery_transport", None)
    now = time.time()
    fail_ids = {fid.strip() for fid in body.fail_target_ids if fid and fid.strip()}

    with manager.catalog._exclusive(), _STORE_LOCK:
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        workflow_id = str(row["workflow_id"])
        wf_row = manager.catalog.data.get("workflows", {}).get(workflow_id) or {}
        workflow_name = str(wf_row.get("name") or workflow_id)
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
                channel_store=channel_store,
                transport=custom_transport,
                workflow_name=workflow_name,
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
    research = getattr(request.app.state, "research", None)
    channel_store = getattr(research, "delivery_channels", None) if research is not None else None
    custom_transport = getattr(request.app.state, "report_delivery_transport", None)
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
        wf_row = manager.catalog.data.get("workflows", {}).get(str(row["workflow_id"])) or {}
        workflow_name = str(wf_row.get("name") or row["workflow_id"])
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
                    channel_store=channel_store,
                    transport=custom_transport,
                    workflow_name=workflow_name,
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
