"""Phase 4C: Reusable multi-target delivery plans, per-target ACL/version checks, and selective failure retry."""

from __future__ import annotations

import asyncio
import copy
import hashlib
import json
import os
import re
import smtplib
import ssl
import tempfile
import threading
import time
import uuid
import zipfile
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
from ..scenario_handoffs import trusted_context
from ..store import StoreError
from . import collaboration_acl, quality_gates
from .delivery_formats import external_attachment_issue
from .delivery_submission import Submission, digest, submission_key
from .delivery_window import window_state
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

_PLACEHOLDER_PATTERN = re.compile(r"\{\{\s*[^{}\r\n]{1,80}\s*\}\}")
_DEFAULT_COMPLIANCE_FORBIDDEN_TERMS: tuple[str, ...] = (
    "保本",
    "稳赚",
    "零风险",
    "必涨",
    "承诺收益",
)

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
    group_id: str = Field(default="", max_length=64)
    expires_at: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    version_mode: Literal["pinned_version", "latest_finalized"] = "pinned_version"
    execution_scope: Literal["personal", "team"] | None = None
    source_license: str = Field(default="", max_length=120)


class SaveDeliveryPlanRequest(BaseModel):
    plan_id: str = Field(default="", max_length=64)
    name: str = Field(..., min_length=1, max_length=120)
    description: str = Field(default="", max_length=400)
    schedule_hint: str = Field(default="定稿后手动或自动触发", max_length=120)
    require_finalized: bool = False
    execution_scope: Literal["personal", "team"] | None = None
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
    preflight_only: bool = False
    auto_dispatch: bool = False
    human_confirmed: bool | None = None
    execution_scope: Literal["personal", "team"] | None = None
    approver_id: str = Field(default="", max_length=80)
    approval_expires_at: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    source_license: str = Field(default="", max_length=120)
    team_id: str = Field(default="", max_length=80)
    project_id: str = Field(default="", max_length=80)
    handoff_revision: int | None = Field(default=None, ge=0)


class RetryDeliveryRequest(BaseModel):
    principal_id: str = Field(default="", max_length=80)
    principal_groups: list[str] = Field(default_factory=list, max_length=30)
    is_admin: bool = False
    fail_target_ids: list[str] = Field(default_factory=list, max_length=20)
    note: str = Field(default="仅重试未成功交付目标", max_length=400)
    source_license: str = Field(default="", max_length=120)
    targets_override: list[DeliveryTargetSpec] | None = None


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
    normalized: dict[str, Any] = {
        "id": spec.id.strip() or f"tgt_{idx + 1}_{uuid.uuid4().hex[:6]}",
        "label": spec.label.strip(),
        "recipient": spec.recipient.strip(),
        "channel": spec.channel,
        "channel_id": spec.channel_id.strip(),
        "content_profile": spec.content_profile,
        "formats": fmts,
        "destination": spec.destination.strip(),
        "require_finalized": bool(spec.require_finalized or profile["require_finalized"]),
        "group_id": spec.group_id.strip(),
        "expires_at": spec.expires_at,
        "version_mode": spec.version_mode,
    }
    if spec.execution_scope is not None:
        normalized["execution_scope"] = spec.execution_scope
    if spec.source_license.strip():
        normalized["source_license"] = spec.source_license.strip()
    return normalized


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
                "checked_by_default": False,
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


def _extract_run_text_for_preflight(manager, row: dict[str, Any]) -> list[tuple[str, str]]:
    """Read-only extraction of draft paragraphs for placeholder & compliance preflight."""
    run_id = str(row.get("id") or "")
    if not run_id:
        return []
    out_dir = manager.catalog.run_path(run_id) / "outputs"
    if not out_dir.is_dir():
        return []
    artifacts = [a for a in (row.get("artifacts") or []) if isinstance(a, dict) and a.get("name")]
    snippets: list[tuple[str, str]] = []
    for art in artifacts:
        name = str(art.get("name") or "").strip()
        if Path(name).name != name:
            continue
        file_path = out_dir / name
        if not file_path.is_file() or file_path.is_symlink():
            continue
        lower = name.lower()
        try:
            if lower.endswith((".md", ".markdown", ".txt", ".html")):
                raw = file_path.read_text(encoding="utf-8", errors="ignore")
                for idx, line in enumerate(raw.splitlines(), 1):
                    text = line.strip()
                    if text:
                        snippets.append((f"{name}:L{idx}", text))
            elif lower.endswith(".docx"):
                with zipfile.ZipFile(file_path, "r") as zf:
                    if "word/document.xml" in zf.namelist():
                        xml_text = zf.read("word/document.xml").decode("utf-8", errors="ignore")
                        paras = re.findall(r"<w:p\b[^>]*>.*?</w:p>", xml_text, flags=re.DOTALL)
                        for idx, p_xml in enumerate(paras, 1):
                            plain = "".join(re.findall(r"<w:t[^>]*>([^<]*)</w:t>", p_xml)).strip()
                            if plain:
                                snippets.append((f"word/document.xml:p{idx}", plain))
        except (OSError, zipfile.BadZipFile, ValueError) as exc:
            log.debug("report_delivery_preflight_read_skipped", error_type=type(exc).__name__)
    return snippets


def build_finalize_delivery_preflight(
    manager,
    row: dict[str, Any],
    *,
    channel_store: Any = None,
) -> dict[str, Any]:
    """Read-only finalize & delivery preflight summary with strict human-confirm & immutability contract."""
    workflow_id = str(row.get("workflow_id") or "")
    wf_row = manager.catalog.data.get("workflows", {}).get(workflow_id) or {}
    manifest = (
        wf_row.get("draft_manifest") if isinstance(wf_row.get("draft_manifest"), dict) else {}
    )
    cur_ver = wf_row.get("current_version")
    versions = wf_row.get("versions") if isinstance(wf_row.get("versions"), dict) else {}
    if cur_ver is not None and isinstance(versions.get(str(cur_ver)), dict):
        ver_manifest = versions[str(cur_ver)].get("manifest")
        if isinstance(ver_manifest, dict):
            manifest = ver_manifest
    configured_forbidden = [
        str(t).strip() for t in (manifest.get("forbidden_terms") or []) if str(t).strip()
    ]
    forbidden_terms = list(
        dict.fromkeys([*_DEFAULT_COMPLIANCE_FORBIDDEN_TERMS, *configured_forbidden])
    )

    blockers: list[dict[str, Any]] = []
    unresolved_placeholders = 0
    forbidden_hits = 0

    for locator, text in _extract_run_text_for_preflight(manager, row):
        ph_matches = _PLACEHOLDER_PATTERN.findall(text)
        if ph_matches:
            unresolved_placeholders += len(ph_matches)
            blockers.append(
                {
                    "code": "unresolved_placeholder",
                    "label": f"残留未替换占位符：{ph_matches[0]}",
                    "location": locator,
                    "object_id": locator,
                    "severity": "blocker",
                }
            )
        for term in forbidden_terms:
            if term in text:
                forbidden_hits += 1
                blockers.append(
                    {
                        "code": "forbidden_compliance_term",
                        "label": f"命中合规禁用词：「{term}」",
                        "location": locator,
                        "object_id": locator,
                        "severity": "blocker",
                    }
                )

    q_gates = row.get("quality_gates") if isinstance(row.get("quality_gates"), dict) else {}
    rules_snap = q_gates.get("rules_check") if isinstance(q_gates.get("rules_check"), dict) else {}
    rules_issues = rules_snap.get("issues") if isinstance(rules_snap.get("issues"), list) else []
    date_conflicts = 0
    for issue in rules_issues:
        if not isinstance(issue, dict):
            continue
        cat = str(issue.get("category") or "")
        sev = str(issue.get("severity") or "")
        if cat == "period_mismatch":
            date_conflicts += 1
            blockers.append(
                {
                    "code": "date_period_conflict",
                    "label": str(issue.get("description") or "日期/报告期口径不一致"),
                    "location": str(issue.get("location") or issue.get("object_id") or ""),
                    "object_id": str(issue.get("object_id") or ""),
                    "severity": "blocker" if sev == "blocker" else "warning",
                }
            )
        elif sev == "blocker":
            blockers.append(
                {
                    "code": cat or "rules_blocker",
                    "label": str(issue.get("description") or "质检规则硬拦截"),
                    "location": str(issue.get("location") or issue.get("object_id") or ""),
                    "object_id": str(issue.get("object_id") or ""),
                    "severity": "blocker",
                }
            )

    if int(rules_snap.get("blocker_count") or 0) > 0 and not any(
        b["code"] not in {"unresolved_placeholder", "forbidden_compliance_term"} for b in blockers
    ):
        blockers.append(
            {
                "code": "rules_check_blocker",
                "label": f"确定性规则核验存在 {int(rules_snap.get('blocker_count') or 0)} 项硬拦截",
                "location": "",
                "object_id": "",
                "severity": "blocker",
            }
        )

    is_finalized = str(row.get("finalization_status") or "") == "finalized"
    correction_hold = _hold(manager, row)
    whole_review_req = bool(row.get("whole_report_review_required"))
    if correction_hold or whole_review_req:
        blockers.append(
            {
                "code": "correction_review_required",
                "label": "存在待复核的上游来源更正影响，请先确认处理",
                "location": "",
                "object_id": "",
                "severity": "blocker",
            }
        )

    blocker_count = sum(1 for b in blockers if b.get("severity") == "blocker")
    compliance_passed = blocker_count == 0

    outbound_channels: list[dict[str, Any]] = []
    if channel_store is not None and hasattr(channel_store, "list"):
        try:
            for ch in channel_store.list().get("items") or []:
                if not isinstance(ch, dict):
                    continue
                kind = str(ch.get("kind") or "").strip().lower()
                mapped = _KIND_TO_DELIVERY_CHANNEL.get(kind)
                if not mapped:
                    continue
                outbound_channels.append(
                    {
                        "id": str(ch.get("id") or ""),
                        "name": str(ch.get("name") or ch.get("id") or ""),
                        "kind": kind,
                        "delivery_channel": mapped,
                        "enabled": bool(ch.get("enabled", True)),
                        "configured": bool(ch.get("configured", False)),
                        "checked_by_default": False,
                    }
                )
        except Exception as exc:  # noqa: BLE001
            log.warning("report_delivery_preflight_channels_failed", error_type=type(exc).__name__)

    return {
        "compliance_summary": {
            "passed": compliance_passed,
            "unresolved_placeholders_count": unresolved_placeholders,
            "forbidden_terms_count": forbidden_hits,
            "date_consistency_ok": date_conflicts == 0,
            "blocker_count": blocker_count,
            "blockers": blockers[:20],
        },
        "finalization_immutability": {
            "is_finalized": is_finalized,
            "in_place_overwrite_forbidden": True,
            "correction_policy": (
                "derive_new_revision_only" if is_finalized else "in_place_or_slot_rerun"
            ),
            "correction_hold_active": correction_hold,
            "pending_correction_notice_auto_sent": False,
        },
        "human_confirm_gate": {
            "default_outbound_checked": False,
            "auto_send_allowed": False,
            "require_explicit_confirm": True,
            "modes": ["finalize_only", "finalize_and_deliver"],
        },
        "outbound_channels": outbound_channels,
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


def _check(manager, row, principal, target, require_final, now, *, manifest_principal=None):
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
        "principal": manifest_principal or principal,
    }
    if missing:
        manifest["missing_formats"] = missing_formats
        return "missing", "；".join(missing), manifest
    if external:
        for verified in files:
            issue = external_attachment_issue(binding, verified)
            if issue:
                return "reapproval", issue, manifest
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
    if results and counts["delivered"] == len(results):
        ex["status"] = "complete"
    elif results and counts["registered"] == len(results):
        ex["status"] = "registered"
    elif counts["delivered"] or counts["registered"]:
        ex["status"] = "partial"
    else:
        ex["status"] = "failed"


def _dispatch_outbound_target(
    manager,
    row: dict[str, Any],
    principal: str,
    target: dict[str, Any],
    *,
    require_final: bool,
    fail_ids: set[str],
    now: float,
    channel_store: Any,
    transport: Any,
    workflow_name: str,
    manifest_principal: str | None = None,
) -> tuple[str, str, dict[str, Any] | None, bool, list[dict[str, str]], float | None]:
    tid = target["id"]
    channel_info = CHANNEL_BY_ID.get(target["channel"], DELIVERY_CHANNELS[0])
    profile_info = PROFILE_BY_ID.get(target["content_profile"], CONTENT_PROFILES[3])
    if not _authorized(manager, row, principal, target):
        return "blocked_acl", "来源权限不足，请复核授权", None, False, [], None
    if target.get("expires_at") is not None and now >= target["expires_at"]:
        return "expired", "目标期限已过，请重新审批", None, False, [], None
    final = row.get("finalization_status") == "finalized"
    if row.get("finalization_status") == "invalidated" or (
        final and manager.runtime.public_run(row).get("finalization_status") != "finalized"
    ):
        return "changed", "批准版本已失效，请重新定稿", None, False, [], None
    must_be_final = bool(require_final or target.get("require_finalized"))
    if must_be_final and not final:
        return "blocked_not_finalized", "请先完成定稿", None, False, [], None
    files = _match_run_artifacts(row, list(target.get("formats") or []))
    binding = row.get("external_finalization_binding") or row.get("finalization_binding") or {}
    manifest = {
        "run_id": row["id"],
        "period": row.get("period_label"),
        "finalized": final,
        "approved_at": binding.get("finalized_at") or row.get("finalized_at"),
        "approval_digest": _digest(binding),
        "files": files,
        "scope_digest": _digest(target),
        "principal": manifest_principal or principal,
    }
    if tid in fail_ids:
        return (
            "failed",
            f"渠道 {channel_info['label']} 投递失败，可单独重试该未成功目标",
            manifest,
            False,
            [],
            None,
        )
    if channel_store is None:
        return (
            "failed",
            "工作台投递渠道存储未就绪，可配置后单独重试该目标",
            manifest,
            False,
            [],
            None,
        )
    channel_row, _ch_name = _resolve_store_channel(channel_store, target)
    if channel_row is None:
        return (
            "failed",
            "所选投递渠道未配置或已停用，请检查渠道配置后重试该目标",
            manifest,
            False,
            [],
            None,
        )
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
        return (
            "failed",
            f"渠道「{channel_row.get('name') or channel_info['label']}」真实投递失败，可单独重试该目标",
            manifest,
            False,
            [],
            None,
        )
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
    return (
        "delivered",
        f"已通过{channel_info['label']}交付给「{target['recipient']}」（{len(files)} 个文件，版本 {primary_rev or 'current'}）",
        manifest,
        True,
        files,
        now,
    )


def _evaluate(
    manager,
    row,
    principal,
    ex,
    plan,
    fail_ids,
    now,
    *,
    channel_store: Any = None,
    transport: Any = None,
    workflow_name: str = "",
):
    previous = {r["target_id"]: r for r in ex["results"]}
    pending = {}
    paused = set()
    is_team_handoff = (
        principal != ex.get("principal")
        and isinstance(ex.get("approval_record"), dict)
        and ex["approval_record"].get("execution_scope") == "team"
    )
    pinned_principal = ex.get("principal") if is_team_handoff else None
    for t in ex["targets_snapshot"]:
        tid = t["id"]
        old = previous.get(tid, {})
        if old and old["status"] not in ("missing", "failed", "paused", "blocked_not_finalized"):
            if old["status"] not in ("registered", "delivered"):
                paused.add(t.get("group_id"))
            continue
        explicit_outbound = t["channel"] in _OUTBOUND_CHANNELS and bool(
            str(t.get("channel_id") or "").strip()
        )
        transport_used = False
        delivered_files: list[dict[str, str]] = []
        delivered_at: float | None = None
        if explicit_outbound:
            status, message, manifest, transport_used, delivered_files, delivered_at = (
                _dispatch_outbound_target(
                    manager,
                    row,
                    principal,
                    t,
                    require_final=ex["plan_require_finalized"],
                    fail_ids=fail_ids,
                    now=now,
                    channel_store=channel_store,
                    transport=transport,
                    workflow_name=workflow_name,
                    manifest_principal=pinned_principal,
                )
            )
        else:
            status, message, manifest = _check(
                manager,
                row,
                principal,
                t,
                ex["plan_require_finalized"],
                now,
                manifest_principal=pinned_principal,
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
        if not explicit_outbound and status not in ("blocked_acl", "expired"):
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
        if status not in ("registered", "delivered"):
            paused.add(t.get("group_id"))
        pending[tid] = {
            **t,
            "target_id": tid,
            "status": status,
            "message": message,
            "manifest": manifest or pinned,
            "transport_dispatched": transport_used,
            "attempt_count": old.get("attempt_count", 0) + 1,
            "last_attempt_at": now,
            "delivered_at": delivered_at,
            "delivered_files": delivered_files,
        }
    for tid, r in pending.items():
        if r.get("group_id") and r["group_id"] in paused and r["status"] == "registered":
            r.update(status="paused", message="等待同组目标全部通过核验")
        attempt = {k: r[k] for k in ("status", "message", "last_attempt_at", "manifest")}
        attempt["id"] = uuid.uuid4().hex
        if is_team_handoff:
            attempt["executed_by"] = principal
        r["attempts"] = [*previous.get(tid, {}).get("attempts", []), attempt]
        previous[tid] = r
    ex["results"] = list(previous.values())
    _summary(ex)
    return list(pending)


def _approval_snapshot(
    row: dict[str, Any],
    *,
    principal: str,
    targets: list[dict[str, Any]],
    execution_scope: str | None,
    approver_id: str,
    approval_expires_at: float | None,
    source_license: str,
    team_id: str,
    project_id: str,
    handoff_revision: int | None,
) -> dict[str, Any]:
    binding = row.get("external_finalization_binding") or row.get("finalization_binding") or {}
    artifact_digests = [
        {"name": str(a.get("name") or ""), "sha256": str(a.get("sha256") or "")}
        for a in (row.get("artifacts") or [])
        if isinstance(a, dict)
    ]
    return {
        "execution_scope": execution_scope,
        "approver_id": approver_id.strip() or principal,
        "original_actor": principal,
        "finalization_status": str(row.get("finalization_status") or ""),
        "approval_digest": _digest(binding),
        "artifacts_digest": _digest(artifact_digests),
        "source_license": source_license.strip(),
        "expires_at": approval_expires_at,
        "team_id": team_id.strip(),
        "project_id": project_id.strip(),
        "handoff_revision": handoff_revision,
        "targets_fingerprint": [
            {
                "id": t["id"],
                "recipient": t["recipient"],
                "channel": t["channel"],
                "channel_id": t.get("channel_id", ""),
                "content_profile": t["content_profile"],
                "formats": list(t.get("formats") or []),
                "destination": t.get("destination", ""),
                "source_license": str(t.get("source_license") or ""),
                "expires_at": t.get("expires_at"),
            }
            for t in targets
        ],
    }


def verify_team_approval_continuity(
    manager,
    row: dict[str, Any],
    execution: dict[str, Any],
    *,
    actor_id: str,
    current_targets: list[dict[str, Any]] | None = None,
    current_license: str | None = None,
    now: float | None = None,
    handoff_authority: Any = None,
) -> dict[str, Any]:
    """Enforce R33.3: team approval carries over only when scope, terms, actor, and approver hold."""
    ts = time.time() if now is None else float(now)
    record = execution.get("approval_record")
    original_actor = str(execution.get("principal") or "").strip()
    actor = str(actor_id or "").strip()
    actor_changed = bool(actor and original_actor and actor != original_actor)

    if not isinstance(record, dict):
        if actor_changed:
            return {"allowed": False, "reason": "legacy_approval_missing_scope"}
        return {"allowed": True, "reason": "same_actor_legacy"}

    scope = record.get("execution_scope")
    if scope not in ("team", "personal"):
        if actor_changed:
            return {"allowed": False, "reason": "legacy_approval_missing_scope"}
        return {"allowed": True, "reason": "same_actor_unscoped"}

    if scope == "personal" and actor_changed:
        return {"allowed": False, "reason": "personal_approval_non_transferable"}

    expires_at = record.get("expires_at")
    if expires_at is not None and ts >= float(expires_at):
        return {"allowed": False, "reason": "approval_expired"}

    # Verify version, finalization status, and content digests are unchanged.
    binding = row.get("external_finalization_binding") or row.get("finalization_binding") or {}
    artifact_digests = [
        {"name": str(a.get("name") or ""), "sha256": str(a.get("sha256") or "")}
        for a in (row.get("artifacts") or [])
        if isinstance(a, dict)
    ]
    if (
        str(row.get("finalization_status") or "") != str(record.get("finalization_status") or "")
        or _digest(binding) != record.get("approval_digest")
        or _digest(artifact_digests) != record.get("artifacts_digest")
    ):
        return {"allowed": False, "reason": "content_or_version_changed"}

    # Verify source license unchanged.
    recorded_license = str(record.get("source_license") or "")
    if (
        current_license is not None
        and current_license.strip()
        and current_license.strip() != recorded_license
    ):
        return {"allowed": False, "reason": "source_license_changed"}

    # Verify targets (recipient, channel, content, license, expiry) unchanged.
    recorded_targets = record.get("targets_fingerprint") or []
    candidate_targets = (
        current_targets if current_targets is not None else execution.get("targets_snapshot") or []
    )
    if len(candidate_targets) != len(recorded_targets):
        return {"allowed": False, "reason": "target_set_changed"}
    for orig, cur in zip(recorded_targets, candidate_targets, strict=True):
        if cur.get("recipient") != orig.get("recipient"):
            return {"allowed": False, "reason": "recipient_changed"}
        if (cur.get("channel"), cur.get("channel_id", "")) != (
            orig.get("channel"),
            orig.get("channel_id", ""),
        ):
            return {"allowed": False, "reason": "channel_changed"}
        if (
            cur.get("content_profile") != orig.get("content_profile")
            or list(cur.get("formats") or []) != list(orig.get("formats") or [])
            or cur.get("destination", "") != orig.get("destination", "")
        ):
            return {"allowed": False, "reason": "content_scope_changed"}
        if str(cur.get("source_license") or "") != str(orig.get("source_license") or ""):
            return {"allowed": False, "reason": "source_license_changed"}
        if cur.get("expires_at") != orig.get("expires_at"):
            return {"allowed": False, "reason": "expiry_changed"}
        if cur.get("expires_at") is not None and ts >= float(cur["expires_at"]):
            return {"allowed": False, "reason": "target_expired"}

    # Verify new actor has live ACL authorization for every target.
    if not actor or not all(_authorized(manager, row, actor, t) for t in candidate_targets):
        return {"allowed": False, "reason": "actor_unauthorized"}

    # Re-check approver validity and TeamHandoff assignment through Host handoff_authority.
    authority = (
        handoff_authority
        if handoff_authority is not None
        else getattr(manager, "handoff_authority", None)
        or getattr(getattr(manager, "service", None), "handoff_authority", None)
    )
    approver_id = str(record.get("approver_id") or "").strip()
    if authority is not None and callable(getattr(authority, "verify_delivery_approval", None)):
        ok, reason = authority.verify_delivery_approval(
            actor_id=actor,
            approver_id=approver_id,
            team_id=str(record.get("team_id") or ""),
            project_id=str(record.get("project_id") or ""),
            kind="report_workflow",
            object_id=str(row.get("workflow_id") or ""),
            version=str(row.get("version") or row.get("id") or ""),
            handoff_revision=record.get("handoff_revision"),
        )
        if not ok:
            return {"allowed": False, "reason": reason}

    return {"allowed": True, "reason": "team_approval_continuous" if actor_changed else "approved"}


def _visible(manager, row, principal, ex):
    if not ex.get("targets_snapshot"):
        return False
    if ex.get("principal") not in (None, principal):
        record = ex.get("approval_record")
        if not (isinstance(record, dict) and record.get("execution_scope") == "team"):
            return False
        return all(_authorized(manager, row, principal, t) for t in ex["targets_snapshot"])
    if (not ex.get("principal") or ex.get("plan_id")) and collaboration_acl._policy_for_workflow(
        manager, row["workflow_id"]
    )["owner_id"] != principal:
        return False
    return all(_authorized(manager, row, principal, t) for t in ex["targets_snapshot"])


def _hold(manager, row):
    # A notice restores controlled reading only. New delivery still needs review.
    revision = next(
        (
            a.get("sha256")
            for a in row.get("artifacts", [])
            if a.get("name", "").lower().endswith(".pdf")
        ),
        None,
    )
    return window_state(manager.catalog, row["id"], revision)[0] != "clear"


def _require_open(manager, row):
    if _hold(manager, row):
        raise WorkflowError("更正期间暂停交付，请复核原版本", "delivery_correction_hold", 409)


def _live_execution(manager, row, principal, execution, now, hold):
    """Project current eligibility without rewriting attempts or delivery evidence."""
    ex = copy.deepcopy(execution)
    targets = {t["id"]: t for t in ex["targets_snapshot"]}
    paused = set()
    pinned_principal = (
        ex.get("principal")
        if (
            principal != ex.get("principal")
            and isinstance(ex.get("approval_record"), dict)
            and ex["approval_record"].get("execution_scope") == "team"
        )
        else None
    )
    for result in ex["results"]:
        result.pop("reason_code", None)
        if result["status"] == "delivered" and not result.get("attempts"):
            result.update(
                status="registered",
                message="已登记，送达待核实",
                delivered_at=None,
                delivered_files=[],
            )
        if result["status"] == "delivered":
            continue
        if hold:
            result.update(
                status="paused",
                reason_code="delivery_correction_hold",
                message="更正期间暂停交付，请复核原版本",
            )
        elif result["status"] == "registered" and result.get("manifest"):
            state, msg, current = _check(
                manager,
                row,
                principal,
                targets[result["target_id"]],
                ex["plan_require_finalized"],
                now,
                manifest_principal=pinned_principal,
            )
            if state != "registered" or current != result.get("manifest"):
                result.update(
                    status="expired" if state == "expired" else "changed",
                    reason_code=state if state != "registered" else "changed",
                    message=msg if state != "registered" else "原批准版本已更正",
                )
        if result["status"] != "registered" and result.get("group_id"):
            paused.add(result["group_id"])
    for result in ex["results"]:
        if result["status"] == "registered" and result.get("group_id") in paused:
            result.update(
                status="paused", message="等待同组目标全部通过核验", reason_code="group_pending"
            )
        result.setdefault(
            "reason_code",
            (
                result["status"]
                if result["status"]
                in {
                    "expired",
                    "changed",
                    "blocked_acl",
                    "blocked_not_finalized",
                    "paused",
                    "reapproval",
                    "missing",
                    "failed",
                }
                else None
            ),
        )
    _summary(ex)
    return ex


def list_run_deliveries(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    with manager.catalog._exclusive(), _STORE_LOCK:
        row, principal = _source(manager, run_id)
        now = time.time()
        hold = _hold(manager, row)
        executions = []
        for ex in _load_store(manager)["executions"].values():
            if ex.get("run_id") != run_id or not _visible(manager, row, principal, ex):
                continue
            executions.append(_live_execution(manager, row, principal, ex, now, hold))
        executions.sort(key=lambda e: e["updated_at"], reverse=True)
        return {
            "run_id": run_id,
            "workflow_id": row["workflow_id"],
            "executions": executions,
            "latest_finalized_run_id": _latest(manager, row, principal),
            **_catalog_payload(),
        }


def _submission(manager, row, principal, request, body, plan, execution=None):
    key = submission_key(request)
    binding = execution.get("submission_binding") if execution else None
    if not key and not binding:
        return None, None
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
        )
    ]
    # Draft attachments can grow. _evaluate pins existing files per target.
    if row.get("finalization_status") == "finalized":
        source.append(row.get("artifacts"))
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


def _replay(manager, row, principal, store, submission, delivery_id=""):
    if not submission:
        return None
    ex = submission.lookup(store, row["id"], delivery_id)
    if not ex:
        return None
    if not _visible(manager, row, principal, ex):
        raise WorkflowError("当前账号无权查看交付记录", "delivery_access_denied", 403)
    targets = {t["id"]: t for t in ex["targets_snapshot"]}
    for result in ex["results"]:
        if result["status"] == "registered":
            state, _, current = _check(
                manager,
                row,
                principal,
                targets[result["target_id"]],
                ex["plan_require_finalized"],
                time.time(),
            )
            if state != "registered" or current != result.get("manifest"):
                raise WorkflowError("原批准版本已变化，请重新核验", "delivery_version_changed", 409)
    log.info("report_delivery_replayed", run_id=row["id"])
    return ex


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
        elif body.preflight_only:
            resolved_targets = []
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
        finalize_preflight = build_finalize_delivery_preflight(
            manager, row, channel_store=channel_store
        )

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
        "default_outbound_checked": False,
        "human_confirm_gate": finalize_preflight["human_confirm_gate"],
        "finalize_preflight": finalize_preflight,
        "counts": counts,
        "targets": preview_targets,
    }


def execute_run_delivery(
    run_id: str, body: ExecuteDeliveryRequest, request: Request
) -> dict[str, Any]:
    if body.dry_run:
        return preview_run_delivery(run_id, body, request)

    if body.auto_dispatch:
        log.warning("report_delivery_auto_dispatch_blocked", run_id=run_id)
        raise WorkflowError(
            "外部交付渠道严禁无人值守自动推送，必须经人工显式确认",
            "delivery_human_confirm_required",
            403,
        )
    if body.human_confirmed is False:
        log.warning("report_delivery_human_confirm_missing", run_id=run_id)
        raise WorkflowError(
            "请先完成人工显式确认后再执行外发推送",
            "delivery_human_confirm_required",
            409,
        )

    manager = _manager(request)
    research = getattr(request.app.state, "research", None)
    channel_store = getattr(research, "delivery_channels", None) if research is not None else None
    custom_transport = getattr(request.app.state, "report_delivery_transport", None)
    with manager.catalog._exclusive(), _STORE_LOCK:
        row, principal = _source(manager, run_id, body.principal_id)
        _require_open(manager, row)
        now = time.time()
        wf_row = manager.catalog.data.get("workflows", {}).get(str(row["workflow_id"])) or {}
        workflow_name = str(wf_row.get("name") or row["workflow_id"])
        store = _load_store(manager)
        pid = body.plan_id.strip()
        if pid:
            _plan_owner(manager, row["workflow_id"])
        plan = store["plans"].get(pid)
        submission, binding = _submission(manager, row, principal, request, body, plan)
        previous = _replay(manager, row, principal, store, submission)
        if previous:
            return {
                "run_id": run_id,
                "execution": _live_execution(manager, row, principal, previous, time.time(), False),
                "replayed": True,
            }
        if pid and (not plan or plan["workflow_id"] != row["workflow_id"]):
            raise WorkflowError("指定的交付方案不存在", "delivery_plan_not_found", 404)
        specs = [DeliveryTargetSpec(**t) for t in plan["targets"]] if plan else body.targets
        targets = [_normalize_target(t, i) for i, t in enumerate(specs)]
        if plan:
            plan = {**plan, "targets": targets}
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
            "human_confirmed": True,
            "auto_sent": False,
            "created_at": now,
            "updated_at": now,
        }
        has_approval_meta = any(
            (
                body.execution_scope is not None,
                bool(body.approver_id.strip()),
                body.approval_expires_at is not None,
                bool(body.source_license.strip()),
                bool(body.team_id.strip()),
                bool(body.project_id.strip()),
                body.handoff_revision is not None,
            )
        )
        if has_approval_meta:
            ex["execution_scope"] = body.execution_scope
            ex["approval_record"] = _approval_snapshot(
                row,
                principal=principal,
                targets=targets,
                execution_scope=body.execution_scope,
                approver_id=body.approver_id,
                approval_expires_at=body.approval_expires_at,
                source_license=body.source_license,
                team_id=body.team_id,
                project_id=body.project_id,
                handoff_revision=body.handoff_revision,
            )
        _evaluate(
            manager,
            row,
            principal,
            ex,
            plan,
            set(body.fail_target_ids),
            now,
            channel_store=channel_store,
            transport=custom_transport,
            workflow_name=workflow_name,
        )
        if ex["counts"].get("delivered", 0) > 0:
            row["delivery_status"] = "complete" if ex["status"] == "complete" else "incomplete"
            if isinstance(row.get("quality_gates"), dict):
                row["quality_gates"]["six_states"] = quality_gates.compute_six_states(row)
            row["updated_at"] = now
            manager.catalog._save()
        if submission:
            ex["submission_binding"] = binding
            submission.record(store, ex)
        store["executions"][ex["id"]] = ex
        _save_store(manager, store)
        log.info("report_delivery_checked", run_id=run_id, status=ex["status"])
        return {
            "run_id": run_id,
            "execution": _live_execution(manager, row, principal, ex, time.time(), False),
        }


def retry_failed_delivery_targets(
    run_id: str, delivery_id: str, body: RetryDeliveryRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    research = getattr(request.app.state, "research", None)
    channel_store = getattr(research, "delivery_channels", None) if research is not None else None
    custom_transport = getattr(request.app.state, "report_delivery_transport", None)
    with manager.catalog._exclusive(), _STORE_LOCK:
        row, principal = _source(manager, run_id, body.principal_id)
        _require_open(manager, row)
        store = _load_store(manager)
        ex = store["executions"].get(delivery_id)
        if not ex or ex.get("run_id") != run_id:
            raise WorkflowError("交付执行记录不存在", "delivery_execution_not_found", 404)
        if not ex.get("principal"):
            raise WorkflowError("历史登记缺少版本证据，请重新审批", "delivery_legacy", 409)
        now = time.time()
        candidate_targets = (
            [_normalize_target(t, i) for i, t in enumerate(body.targets_override)]
            if body.targets_override is not None
            else None
        )
        if principal != ex.get("principal") or ex.get("approval_record") is not None:
            continuity = verify_team_approval_continuity(
                manager,
                row,
                ex,
                actor_id=principal,
                current_targets=candidate_targets,
                current_license=body.source_license or None,
                now=now,
            )
            if not continuity["allowed"]:
                log.warning(
                    "report_delivery_reapproval_required",
                    run_id=run_id,
                    delivery_id=delivery_id,
                    reason=continuity["reason"],
                )
                raise WorkflowError(
                    f"原审批不可延续（{continuity['reason']}），请重新审批",
                    "delivery_reapproval_required",
                    409,
                )
        if not _visible(manager, row, principal, ex):
            raise WorkflowError("交付执行记录不存在", "delivery_execution_not_found", 404)
        wf_row = manager.catalog.data.get("workflows", {}).get(str(row["workflow_id"])) or {}
        workflow_name = str(wf_row.get("name") or row["workflow_id"])
        plan = store["plans"].get(ex.get("plan_id"))
        submission, _ = _submission(manager, row, principal, request, body, plan, ex)
        replay = _replay(manager, row, principal, store, submission, delivery_id) is not None
        ids = (
            []
            if replay
            else _evaluate(
                manager,
                row,
                principal,
                ex,
                plan,
                set(body.fail_target_ids),
                now,
                channel_store=channel_store,
                transport=custom_transport,
                workflow_name=workflow_name,
            )
        )
        if ids and ex["counts"].get("delivered", 0) > 0:
            row["delivery_status"] = "complete" if ex["status"] == "complete" else "incomplete"
            if isinstance(row.get("quality_gates"), dict):
                row["quality_gates"]["six_states"] = quality_gates.compute_six_states(row)
            row["updated_at"] = now
            manager.catalog._save()
        if ids:
            ex.update(retry_count=ex["retry_count"] + 1, updated_at=now)
        if submission and not replay:
            submission.record(store, ex)
        if ids or (submission and not replay):
            _save_store(manager, store)
        live = _live_execution(manager, row, principal, ex, time.time(), False)
        retried_set = set(ids)
        log.info("report_delivery_rechecked", run_id=run_id, targets=len(ids))
        return {
            "run_id": run_id,
            "execution": live,
            "retried_target_ids": ids,
            "replayed": replay,
            "skipped_delivered_ids": [
                r["target_id"]
                for r in live["results"]
                if r["status"] == "delivered" and r["target_id"] not in retried_set
            ],
        }
