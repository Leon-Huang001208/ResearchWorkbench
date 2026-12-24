"""Phase 4A: Fine-grained report sharing ACL, lead-author chapter collaboration, and conflict merge."""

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

from .models import WorkflowError
from .office_edits import OfficeDocument

log = get_logger(__name__)

SPACE_TYPES: list[dict[str, str]] = [
    {
        "id": "personal",
        "label": "个人空间（默认私有）",
        "description": "个人创建的报告默认仅本人可见，跨人访问必须显式授权",
    },
    {
        "id": "team",
        "label": "团队空间（默认团队共享）",
        "description": "团队空间报告默认向团队成员授予可见范围内的阅读权",
    },
    {
        "id": "project",
        "label": "项目空间（默认项目成员共享）",
        "description": "团队项目中的报告默认向项目成员开放阅读，其余操作按角色单独授权",
    },
]

PERMISSION_CATALOG: list[dict[str, str]] = [
    {"id": "read", "label": "阅读", "group": "basic"},
    {"id": "download", "label": "下载", "group": "basic"},
    {"id": "copy", "label": "复制", "group": "basic"},
    {"id": "edit", "label": "编辑", "group": "authoring"},
    {"id": "annotate", "label": "批注", "group": "authoring"},
    {"id": "review", "label": "审阅", "group": "governance"},
    {"id": "finalize", "label": "定稿", "group": "governance"},
    {"id": "publish", "label": "发布", "group": "governance"},
    {"id": "agent_cite", "label": "Agent 检索引用", "group": "reuse"},
    {"id": "kb_ingest", "label": "知识库收录", "group": "reuse"},
    {"id": "template_extract", "label": "模板提取", "group": "reuse"},
    {"id": "workbook_use", "label": "底稿使用", "group": "reuse"},
    {"id": "workflow_reuse", "label": "工作流复用", "group": "reuse"},
    {"id": "reshare", "label": "二次分享", "group": "distribution"},
    {"id": "external_send", "label": "对外发送", "group": "distribution"},
]

VALID_PERMISSIONS = {item["id"] for item in PERMISSION_CATALOG}

RESOURCE_SCOPES: list[dict[str, str]] = [
    {"id": "customer_pdf", "label": "本期客户版 PDF", "sensitive": "false"},
    {"id": "report_body", "label": "报告正文全文", "sensitive": "false"},
    {"id": "section", "label": "指定章节草稿", "sensitive": "false"},
    {"id": "evidence", "label": "选定研究证据", "sensitive": "false"},
    {"id": "workbook", "label": "配套底稿与公式", "sensitive": "true"},
    {"id": "annotations", "label": "内部批注与修订意见", "sensitive": "true"},
]

VALID_RESOURCE_SCOPES = {item["id"] for item in RESOURCE_SCOPES}
SENSITIVE_SCOPES = {"workbook", "annotations"}

ROLE_PRESETS: list[dict[str, Any]] = [
    {
        "id": "group_reader",
        "label": "全组读者（默认仅阅读）",
        "description": "分享默认仅授予阅读权限；如需 Agent 引用客户版，可单独勾选“Agent 检索引用”",
        "default_scope": "customer_pdf",
        "actions": ["read"],
    },
    {
        "id": "strategy_reviewer",
        "label": "策略研究员（章节批注与建议）",
        "description": "面向指定章节草稿及选定证据授予阅读、批注与审阅建议权",
        "default_scope": "section",
        "actions": ["read", "annotate", "review"],
    },
    {
        "id": "data_verifier",
        "label": "数据复核人（底稿与公式核对）",
        "description": "面向指定核算底稿授予阅读、批注与底稿使用权以核对公式差异",
        "default_scope": "workbook",
        "actions": ["read", "annotate", "workbook_use"],
    },
    {
        "id": "co_author",
        "label": "联合主笔（协作编辑）",
        "description": "允许协同编辑正文、批注、下载与复制，最终定稿仍遵循项目审阅流程",
        "default_scope": "report_body",
        "actions": ["read", "download", "copy", "edit", "annotate", "review"],
    },
    {
        "id": "custom",
        "label": "自定义角色",
        "description": "从 15 项操作中逐项组合授权，未勾选时默认仅保留阅读权",
        "default_scope": "report_body",
        "actions": ["read"],
    },
]

ROLE_PRESET_BY_ID = {item["id"]: item for item in ROLE_PRESETS}


class SpaceMember(BaseModel):
    principal_id: str = Field(..., min_length=1, max_length=80)
    principal_type: Literal["user", "group"] = "user"
    label: str = Field(default="", max_length=120)
    role: Literal["lead_author", "member", "reviewer", "reader"] = "member"


class AccessPolicyUpdate(BaseModel):
    space_type: Literal["personal", "team", "project"] = "personal"
    owner_id: str = Field(default="owner_default", min_length=1, max_length=80)
    admin_personal_access: Literal["explicit_only", "audit_metadata", "full"] = "explicit_only"
    default_member_actions: list[str] = Field(default_factory=lambda: ["read"])
    members: list[SpaceMember] = Field(default_factory=list, max_length=100)


class CreateShareGrantRequest(BaseModel):
    principal_type: Literal["user", "group", "project"] = "group"
    principal_id: str = Field(..., min_length=1, max_length=80)
    principal_label: str = Field(default="", max_length=120)
    role_preset: Literal[
        "group_reader", "strategy_reviewer", "data_verifier", "co_author", "custom"
    ] = "group_reader"
    actions: list[str] = Field(default_factory=list, max_length=20)
    resource_scope: Literal[
        "customer_pdf", "report_body", "section", "evidence", "workbook", "annotations"
    ] = "customer_pdf"
    section_ref: str = Field(default="", max_length=120)
    filename: str = Field(default="", max_length=160)
    version_mode: Literal["pinned_version", "subscribe_future"] = "pinned_version"
    granted_by: str = Field(default="主笔", max_length=80)
    note: str = Field(default="", max_length=400)


class RevokeShareGrantRequest(BaseModel):
    reason: str = Field(default="作者主动撤回共享", max_length=300)
    revoked_by: str = Field(default="主笔", max_length=80)


class AccessCheckRequest(BaseModel):
    principal_id: str = Field(..., min_length=1, max_length=80)
    principal_groups: list[str] = Field(default_factory=list, max_length=30)
    is_admin: bool = False
    action: str = Field(default="read", min_length=1, max_length=40)
    resource_scope: Literal[
        "customer_pdf", "report_body", "section", "evidence", "workbook", "annotations"
    ] = "customer_pdf"
    section_ref: str = Field(default="", max_length=120)
    query: str = Field(default="", max_length=200)


class UpsertChapterAssignmentRequest(BaseModel):
    section_id: str = Field(default="", max_length=80)
    title: str = Field(..., min_length=1, max_length=160)
    owner: str = Field(..., min_length=1, max_length=80)
    collaborators: list[str] = Field(default_factory=list, max_length=20)
    assigned_agent: str = Field(default="", max_length=80)
    reviewer: str = Field(default="", max_length=80)
    due_at: str = Field(default="", max_length=64)
    progress_pct: int = Field(default=0, ge=0, le=100)
    status: Literal["todo", "in_progress", "in_review", "merged"] = "todo"
    granted_actions: list[str] = Field(default_factory=lambda: ["read", "edit", "annotate"])
    notes: str = Field(default="", max_length=500)


class ConflictCandidateInput(BaseModel):
    author: str = Field(..., min_length=1, max_length=80)
    author_kind: Literal["human", "agent"] = "human"
    text: str = Field(..., min_length=1, max_length=4000)


class CreateConflictRequest(BaseModel):
    filename: str = Field(default="report.docx", max_length=160)
    object_id: str = Field(default="", max_length=120)
    section_label: str = Field(default="", max_length=160)
    base_text: str = Field(default="", max_length=4000)
    candidates: list[ConflictCandidateInput] = Field(..., min_length=2, max_length=8)


class MergeConflictRequest(BaseModel):
    selected_candidate_id: str = Field(default="", max_length=64)
    merged_text: str = Field(default="", max_length=4000)
    merged_by: str = Field(default="主笔", max_length=80)
    apply_to_document: bool = True


_STORE_LOCK = threading.Lock()


def _manager(request: Request):
    research = getattr(request.app.state, "research", None)
    manager = getattr(research, "report_workflows", None) if research is not None else None
    if manager is None:
        raise WorkflowError("报告工作流服务未就绪", "report_workflows_unavailable", 503)
    return manager


def _store_path(manager) -> Path:
    return Path(manager.catalog.root).parent / "report-collaboration" / "acl.json"


def _load_store(manager) -> dict[str, Any]:
    path = _store_path(manager)
    if not path.is_file():
        return {"policies": {}, "run_index": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict):
            data.setdefault("policies", {})
            data.setdefault("run_index", {})
            return data
    except (OSError, json.JSONDecodeError) as exc:
        log.warning("report_collaboration_store_read_failed", error_type=type(exc).__name__)
    return {"policies": {}, "run_index": {}}


def _save_store(manager, payload: dict[str, Any]) -> None:
    path = _store_path(manager)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=".acl-", suffix=".json", dir=path.parent)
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


def _default_policy(workflow_id: str) -> dict[str, Any]:
    return {
        "workflow_id": workflow_id,
        "space_type": "personal",
        "owner_id": "owner_default",
        "admin_personal_access": "explicit_only",
        "default_member_actions": ["read"],
        "members": [],
        "updated_at": None,
    }


def _normalize_actions(actions: list[str], *, fallback_read: bool = True) -> list[str]:
    cleaned: list[str] = []
    for raw in actions:
        token = str(raw or "").strip()
        if token in VALID_PERMISSIONS and token not in cleaned:
            cleaned.append(token)
    if fallback_read and not cleaned:
        cleaned = ["read"]
    return cleaned


def _ensure_run_collaboration(row: dict[str, Any]) -> dict[str, Any]:
    collab = row.get("collaboration")
    if not isinstance(collab, dict):
        collab = {
            "grants": [],
            "chapters": [],
            "conflicts": [],
            "delivery_audit_records": [],
        }
        row["collaboration"] = collab
    collab.setdefault("grants", [])
    collab.setdefault("chapters", [])
    collab.setdefault("conflicts", [])
    collab.setdefault("delivery_audit_records", [])
    return collab


def _sync_run_acl_index(manager, run_id: str, workflow_id: str, collab: dict[str, Any]) -> None:
    with _STORE_LOCK:
        store = _load_store(manager)
        store["run_index"][run_id] = {
            "run_id": run_id,
            "workflow_id": workflow_id,
            "grants": copy.deepcopy(collab.get("grants") or []),
            "updated_at": time.time(),
        }
        _save_store(manager, store)


def _policy_for_workflow(manager, workflow_id: str) -> dict[str, Any]:
    with _STORE_LOCK:
        store = _load_store(manager)
        saved = store["policies"].get(workflow_id)
    if isinstance(saved, dict):
        merged = _default_policy(workflow_id)
        merged.update(saved)
        return merged
    return _default_policy(workflow_id)


def _catalog_payload() -> dict[str, Any]:
    return {
        "space_types": SPACE_TYPES,
        "permissions": PERMISSION_CATALOG,
        "resource_scopes": RESOURCE_SCOPES,
        "role_presets": ROLE_PRESETS,
    }


def get_workflow_access_policy(workflow_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    if workflow_id not in manager.catalog.data.get("workflows", {}):
        raise WorkflowError("报告项目不存在", "workflow_not_found", 404)
    policy = _policy_for_workflow(manager, workflow_id)
    return {"workflow_id": workflow_id, "policy": policy, **_catalog_payload()}


def save_workflow_access_policy(
    workflow_id: str, body: AccessPolicyUpdate, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    if workflow_id not in manager.catalog.data.get("workflows", {}):
        raise WorkflowError("报告项目不存在", "workflow_not_found", 404)
    default_actions = _normalize_actions(body.default_member_actions, fallback_read=True)
    members: list[dict[str, str]] = []
    seen_ids: set[str] = set()
    for item in body.members:
        pid = item.principal_id.strip()
        if not pid or pid in seen_ids:
            continue
        seen_ids.add(pid)
        members.append(
            {
                "principal_id": pid,
                "principal_type": item.principal_type,
                "label": item.label.strip() or pid,
                "role": item.role,
            }
        )
    now = time.time()
    policy = {
        "workflow_id": workflow_id,
        "space_type": body.space_type,
        "owner_id": body.owner_id.strip() or "owner_default",
        "admin_personal_access": body.admin_personal_access,
        "default_member_actions": default_actions,
        "members": members,
        "updated_at": now,
    }
    with _STORE_LOCK:
        store = _load_store(manager)
        store["policies"][workflow_id] = policy
        _save_store(manager, store)
    log.info(
        "report_workflow_access_policy_saved",
        workflow_id=workflow_id,
        space_type=body.space_type,
        member_count=len(members),
    )
    return {"workflow_id": workflow_id, "policy": policy, **_catalog_payload()}


def _locate_run_file(manager, run_id: str, filename: str) -> Path | None:
    if not filename:
        return None
    run_root = manager.catalog.run_path(run_id)
    for sub in ("outputs", "inputs"):
        candidate = run_root / sub / Path(filename).name
        if candidate.is_file():
            return candidate
    return None


def _current_artifact_sha(row: dict[str, Any], filename: str) -> str:
    if filename:
        for art in row.get("artifacts") or []:
            if isinstance(art, dict) and art.get("name") == filename:
                return str(art.get("sha256") or "")
        versions = ((row.get("editor") or {}).get("versions") or {}).get(filename) or []
        if versions:
            return str(versions[-1].get("sha") or "")
    for art in row.get("artifacts") or []:
        if isinstance(art, dict) and art.get("sha256"):
            return str(art["sha256"])
    return ""


def _visible_summary(
    resource_scope: str,
    section_ref: str,
    filename: str,
    actions: list[str],
    version_mode: str,
) -> str:
    scope_label = next(
        (s["label"] for s in RESOURCE_SCOPES if s["id"] == resource_scope), resource_scope
    )
    act_labels = [
        next((p["label"] for p in PERMISSION_CATALOG if p["id"] == a), a) for a in actions
    ]
    target = f"{scope_label}"
    if section_ref:
        target += f"（{section_ref}）"
    if filename:
        target += f" · {filename}"
    mode_label = "本期指定版本" if version_mode == "pinned_version" else "持续订阅后续定稿"
    return f"可见内容：{target}｜允许操作：{'、'.join(act_labels)}｜版本模式：{mode_label}"


def get_run_collaboration(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        collab = copy.deepcopy(_ensure_run_collaboration(row))
        workflow_id = str(row["workflow_id"])
        period = str(row.get("period_label") or "")
    policy = _policy_for_workflow(manager, workflow_id)
    return {
        "run_id": run_id,
        "workflow_id": workflow_id,
        "period": period,
        "policy": policy,
        "grants": collab["grants"],
        "chapters": collab["chapters"],
        "conflicts": collab["conflicts"],
        "delivery_audit_records": collab["delivery_audit_records"],
        **_catalog_payload(),
    }


def create_share_grant(
    run_id: str, body: CreateShareGrantRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    preset = ROLE_PRESET_BY_ID.get(body.role_preset, ROLE_PRESET_BY_ID["group_reader"])
    requested_actions = body.actions if body.actions else list(preset["actions"])
    # Item 30: default sharing grants ONLY read unless extra actions explicitly supplied.
    actions = _normalize_actions(requested_actions, fallback_read=True)
    if "read" not in actions:
        actions.insert(0, "read")

    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        collab = _ensure_run_collaboration(row)
        target_file = body.filename.strip()
        pinned_rev = (
            _current_artifact_sha(row, target_file) if body.version_mode == "pinned_version" else ""
        )
        grant = {
            "id": f"sg_{uuid.uuid4().hex[:10]}",
            "principal_type": body.principal_type,
            "principal_id": body.principal_id.strip(),
            "principal_label": body.principal_label.strip() or body.principal_id.strip(),
            "role_preset": body.role_preset,
            "actions": actions,
            "resource_scope": body.resource_scope,
            "section_ref": body.section_ref.strip(),
            "filename": target_file,
            "version_mode": body.version_mode,
            "pinned_revision": pinned_rev,
            "visible_summary": _visible_summary(
                body.resource_scope,
                body.section_ref.strip(),
                target_file,
                actions,
                body.version_mode,
            ),
            "granted_by": body.granted_by.strip() or "主笔",
            "note": body.note.strip(),
            "status": "active",
            "created_at": now,
            "revoked_at": None,
            "revoke_reason": "",
        }
        collab["grants"].insert(0, grant)
        row["updated_at"] = now
        manager.catalog._save()
        workflow_id = str(row["workflow_id"])
        collab_copy = copy.deepcopy(collab)

    _sync_run_acl_index(manager, run_id, workflow_id, collab_copy)
    log.info(
        "report_run_share_grant_created",
        run_id=run_id,
        grant_id=grant["id"],
        principal_id=grant["principal_id"],
        resource_scope=grant["resource_scope"],
        actions=grant["actions"],
    )
    return {"run_id": run_id, "grant": grant}


def revoke_share_grant(
    run_id: str, grant_id: str, body: RevokeShareGrantRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        collab = _ensure_run_collaboration(row)
        target = next((g for g in collab["grants"] if g.get("id") == grant_id), None)
        if target is None:
            raise WorkflowError("共享授权记录不存在", "share_grant_not_found", 404)
        target["status"] = "revoked"
        target["revoked_at"] = now
        target["revoke_reason"] = body.reason.strip() or "作者主动撤回共享"
        target["revoked_by"] = body.revoked_by.strip() or "主笔"
        row["updated_at"] = now
        manager.catalog._save()
        workflow_id = str(row["workflow_id"])
        updated = copy.deepcopy(target)
        collab_copy = copy.deepcopy(collab)

    _sync_run_acl_index(manager, run_id, workflow_id, collab_copy)
    log.info("report_run_share_grant_revoked", run_id=run_id, grant_id=grant_id)
    return {"run_id": run_id, "grant": updated}


def record_delivery_audit(
    manager,
    row: dict[str, Any],
    *,
    principal_id: str,
    channel: str,
    filename: str,
    revision: str,
    note: str = "",
) -> dict[str, Any]:
    """Append an immutable delivery/download audit record preserved even after share revocation."""
    collab = _ensure_run_collaboration(row)
    entry = {
        "id": f"da_{uuid.uuid4().hex[:10]}",
        "principal_id": principal_id,
        "channel": channel,
        "filename": filename,
        "revision": revision,
        "note": note,
        "recorded_at": time.time(),
    }
    collab["delivery_audit_records"].insert(0, entry)
    return entry


def _extract_scoped_excerpts(
    manager,
    row: dict[str, Any],
    *,
    resource_scope: str,
    section_ref: str,
    query: str,
    preferred_filename: str = "",
) -> list[dict[str, Any]]:
    run_id = str(row["id"])
    artifacts = [a for a in (row.get("artifacts") or []) if isinstance(a, dict) and a.get("name")]
    candidates: list[str] = []
    if preferred_filename:
        candidates.append(preferred_filename)
    if resource_scope == "workbook":
        candidates.extend(a["name"] for a in artifacts if str(a["name"]).lower().endswith(".xlsx"))
    else:
        candidates.extend(
            a["name"]
            for a in artifacts
            if str(a["name"]).lower().endswith((".docx", ".pdf", ".md"))
        )
    excerpts: list[dict[str, Any]] = []
    seen_files: set[str] = set()
    q_low = query.strip().lower()
    sec_low = section_ref.strip().lower()
    for fname in candidates:
        if not fname or fname in seen_files:
            continue
        seen_files.add(fname)
        fpath = _locate_run_file(manager, run_id, fname)
        if fpath is None:
            continue
        if fname.lower().endswith((".docx", ".xlsx")):
            try:
                doc = OfficeDocument(fname, fpath.read_bytes())
                for obj in doc.items.values():
                    val = str(obj.get("value") or "").strip()
                    if not val:
                        continue
                    group = str(obj.get("group") or "")
                    label = str(obj.get("label") or obj.get("id") or "")
                    if resource_scope == "workbook" and obj.get("kind") not in {
                        "formula",
                        "number",
                        "string",
                    }:
                        continue
                    if sec_low and sec_low not in group.lower() and sec_low not in val.lower():
                        continue
                    if q_low and q_low not in val.lower() and q_low not in group.lower():
                        continue
                    excerpts.append(
                        {
                            "filename": fname,
                            "object_id": obj.get("id", ""),
                            "locator": f"{group} · {label}".strip(" ·"),
                            "kind": obj.get("kind", "text"),
                            "text": val[:240],
                            "revision": _current_artifact_sha(row, fname)[:12],
                        }
                    )
                    if len(excerpts) >= 6:
                        return excerpts
            except (OSError, ValueError, KeyError, TypeError, WorkflowError):
                continue
    return excerpts


def evaluate_run_access(
    manager,
    row: dict[str, Any],
    *,
    principal_id: str,
    principal_groups: list[str] | None = None,
    is_admin: bool = False,
    action: str = "read",
    resource_scope: str = "customer_pdf",
    section_ref: str = "",
    query: str = "",
    include_excerpts: bool = True,
    require_whole_report: bool = False,
) -> dict[str, Any]:
    """Single authoritative permission check reused by 4A/4B/4C (report library, KB, delivery)."""
    workflow_id = str(row["workflow_id"])
    policy = _policy_for_workflow(manager, workflow_id)
    collab = _ensure_run_collaboration(row)
    pid = principal_id.strip()
    groups = {g.strip() for g in (principal_groups or []) if g and g.strip()}
    clean_action = action.strip() or "read"

    # 1. Owner always has full access
    if pid and pid == str(policy.get("owner_id") or ""):
        excerpts = (
            _extract_scoped_excerpts(
                manager, row, resource_scope=resource_scope, section_ref=section_ref, query=query
            )
            if include_excerpts
            else []
        )
        return {
            "allowed": True,
            "basis": "owner",
            "matched_grant_id": None,
            "reason": "报告所有者拥有全部权限",
            "effective_actions": sorted(VALID_PERMISSIONS),
            "visible_excerpts": excerpts,
            "delivery_audit_count": len(collab.get("delivery_audit_records") or []),
        }

    # 2. Admin access on personal reports respects admin_personal_access setting
    if is_admin and (
        policy.get("space_type") != "personal" or policy.get("admin_personal_access") == "full"
    ):
        excerpts = (
            _extract_scoped_excerpts(
                manager, row, resource_scope=resource_scope, section_ref=section_ref, query=query
            )
            if include_excerpts
            else []
        )
        return {
            "allowed": True,
            "basis": "admin",
            "matched_grant_id": None,
            "reason": "管理员在策略允许范围内访问",
            "effective_actions": sorted(VALID_PERMISSIONS),
            "visible_excerpts": excerpts,
            "delivery_audit_count": len(collab.get("delivery_audit_records") or []),
        }

    # 3. Check explicit share grants (both active & revoked tracking)
    matched_active: dict[str, Any] | None = None
    matched_revoked = False
    scope_mismatch_grant: dict[str, Any] | None = None

    for grant in collab.get("grants") or []:
        g_type = grant.get("principal_type")
        g_pid = str(grant.get("principal_id") or "")
        principal_matches = (g_type == "user" and pid == g_pid) or (
            g_type in {"group", "project"} and (g_pid in groups or pid == g_pid)
        )
        if not principal_matches:
            continue
        if grant.get("status") != "active":
            matched_revoked = True
            continue
        g_scope = str(grant.get("resource_scope") or "")
        # Sensitive scopes (workbook, annotations) require an exact scope grant;
        # report_body covers customer_pdf & section reading, while customer_pdf NEVER unlocks workbook/annotations.
        scope_ok = g_scope == resource_scope or (
            g_scope == "report_body" and resource_scope in {"customer_pdf", "section", "evidence"}
        )
        if not scope_ok:
            scope_mismatch_grant = grant
            continue
        g_sec = str(grant.get("section_ref") or "").strip()
        if require_whole_report and (g_sec or grant.get("filename")):
            # A scoped excerpt cannot authorize reading or changing every citation.
            scope_mismatch_grant = grant
            continue
        if g_sec and section_ref.strip() and g_sec != section_ref.strip():
            scope_mismatch_grant = grant
            continue
        if clean_action in (grant.get("actions") or []):
            matched_active = grant
            break
        scope_mismatch_grant = grant

    if matched_active is not None:
        excerpts = (
            _extract_scoped_excerpts(
                manager,
                row,
                resource_scope=resource_scope,
                section_ref=section_ref or str(matched_active.get("section_ref") or ""),
                query=query,
                preferred_filename=str(matched_active.get("filename") or ""),
            )
            if include_excerpts
            else []
        )
        return {
            "allowed": True,
            "basis": "explicit_grant",
            "matched_grant_id": matched_active["id"],
            "reason": f"命中有效共享授权（{matched_active.get('role_preset')} / {matched_active.get('resource_scope')}）",
            "effective_actions": list(matched_active.get("actions") or []),
            "visible_excerpts": excerpts,
            "delivery_audit_count": len(collab.get("delivery_audit_records") or []),
        }

    # 4. Team / Project space default member visibility (Item 28: non-sensitive scopes only)
    if policy.get("space_type") in {"team", "project"} and resource_scope not in SENSITIVE_SCOPES:
        is_member = any(
            (m.get("principal_type") == "user" and m.get("principal_id") == pid)
            or (m.get("principal_type") == "group" and m.get("principal_id") in groups)
            for m in (policy.get("members") or [])
        )
        default_actions = list(policy.get("default_member_actions") or ["read"])
        if is_member and clean_action in default_actions:
            excerpts = (
                _extract_scoped_excerpts(
                    manager,
                    row,
                    resource_scope=resource_scope,
                    section_ref=section_ref,
                    query=query,
                )
                if include_excerpts
                else []
            )
            return {
                "allowed": True,
                "basis": "space_member_default",
                "matched_grant_id": None,
                "reason": "团队/项目空间成员默认获得可见范围内的基础权限",
                "effective_actions": default_actions,
                "visible_excerpts": excerpts,
                "delivery_audit_count": len(collab.get("delivery_audit_records") or []),
            }

    # 5. Denied with clear explanation
    if matched_revoked and scope_mismatch_grant is None:
        reason = "共享授权已撤回，后续检索、预览与 Agent 引用均已失效（已下载与对外交付记录仍保留）"
    elif resource_scope in SENSITIVE_SCOPES:
        reason = "底稿公式与内部批注属于独立敏感资源，当前主体未获得对应专项授权"
    elif scope_mismatch_grant is not None:
        reason = (
            f"当前授权仅覆盖「{scope_mismatch_grant.get('resource_scope')}」与"
            f"「{', '.join(scope_mismatch_grant.get('actions') or [])}」，未包含请求的「{resource_scope}:{clean_action}」"
        )
    elif policy.get("space_type") == "personal":
        reason = "个人报告默认私有，未获得共享授权前禁止访问"
    else:
        reason = "当前主体不在允许访问范围内或缺少对应操作权限"

    return {
        "allowed": False,
        "basis": "denied",
        "matched_grant_id": None,
        "reason": reason,
        "effective_actions": [],
        "visible_excerpts": [],
        "delivery_audit_count": len(collab.get("delivery_audit_records") or []),
    }


def check_run_access(run_id: str, body: AccessCheckRequest, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        result = evaluate_run_access(
            manager,
            row,
            principal_id=body.principal_id,
            principal_groups=body.principal_groups,
            is_admin=body.is_admin,
            action=body.action,
            resource_scope=body.resource_scope,
            section_ref=body.section_ref,
            query=body.query,
        )
    return {
        "run_id": run_id,
        "principal_id": body.principal_id,
        "action": body.action,
        "resource_scope": body.resource_scope,
        **result,
    }


def upsert_chapter_assignment(
    run_id: str, body: UpsertChapterAssignmentRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    actions = _normalize_actions(body.granted_actions, fallback_read=True)
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        collab = _ensure_run_collaboration(row)
        sec_id = body.section_id.strip() or f"ch_{uuid.uuid4().hex[:8]}"
        existing = next((c for c in collab["chapters"] if c.get("section_id") == sec_id), None)
        entry = {
            "section_id": sec_id,
            "title": body.title.strip(),
            "owner": body.owner.strip(),
            "collaborators": [c.strip() for c in body.collaborators if c and c.strip()],
            "assigned_agent": body.assigned_agent.strip(),
            "reviewer": body.reviewer.strip(),
            "due_at": body.due_at.strip(),
            "progress_pct": body.progress_pct,
            "status": body.status,
            "granted_actions": actions,
            "notes": body.notes.strip(),
            "updated_at": now,
        }
        if existing is not None:
            existing.update(entry)
        else:
            entry["created_at"] = now
            collab["chapters"].append(entry)

        # Auto-grant scoped section permission to chapter owner if not already present (Item 30)
        has_owner_grant = any(
            g.get("status") == "active"
            and g.get("principal_id") == entry["owner"]
            and g.get("resource_scope") == "section"
            and g.get("section_ref") == entry["title"]
            for g in collab["grants"]
        )
        if not has_owner_grant:
            collab["grants"].insert(
                0,
                {
                    "id": f"sg_{uuid.uuid4().hex[:10]}",
                    "principal_type": "user",
                    "principal_id": entry["owner"],
                    "principal_label": entry["owner"],
                    "role_preset": "custom",
                    "actions": actions,
                    "resource_scope": "section",
                    "section_ref": entry["title"],
                    "filename": "",
                    "version_mode": "pinned_version",
                    "pinned_revision": _current_artifact_sha(row, ""),
                    "visible_summary": _visible_summary(
                        "section", str(entry["title"]), "", actions, "pinned_version"
                    ),
                    "granted_by": "主笔分章派单",
                    "note": f"主笔分配章节「{entry['title']}」同步授予对应操作权",
                    "status": "active",
                    "created_at": now,
                    "revoked_at": None,
                    "revoke_reason": "",
                },
            )
        row["updated_at"] = now
        manager.catalog._save()
        workflow_id = str(row["workflow_id"])
        collab_copy = copy.deepcopy(collab)

    _sync_run_acl_index(manager, run_id, workflow_id, collab_copy)
    log.info(
        "report_run_chapter_assigned",
        run_id=run_id,
        section_id=sec_id,
        owner=entry["owner"],
        status=entry["status"],
    )
    return {"run_id": run_id, "chapter": entry}


def create_conflict(run_id: str, body: CreateConflictRequest, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        collab = _ensure_run_collaboration(row)
        base_text = body.base_text
        if not base_text and body.filename and body.object_id:
            fpath = _locate_run_file(manager, run_id, body.filename)
            if fpath is not None and body.filename.lower().endswith(".docx"):
                with suppress(Exception):
                    obj = OfficeDocument(body.filename, fpath.read_bytes()).items.get(
                        body.object_id
                    )
                    if obj:
                        base_text = str(obj.get("value") or "")
        candidates = [
            {
                "id": f"cand_{idx + 1}_{uuid.uuid4().hex[:6]}",
                "author": item.author.strip(),
                "author_kind": item.author_kind,
                "text": item.text,
                "created_at": now,
            }
            for idx, item in enumerate(body.candidates)
        ]
        conflict = {
            "id": f"conf_{uuid.uuid4().hex[:10]}",
            "filename": body.filename.strip() or "report.docx",
            "object_id": body.object_id.strip(),
            "section_label": body.section_label.strip() or body.object_id.strip() or "未命名段落",
            "base_text": base_text,
            "candidates": candidates,
            "status": "open",
            "merged_text": "",
            "merged_by": "",
            "merged_revision": "",
            "created_at": now,
            "merged_at": None,
        }
        collab["conflicts"].insert(0, conflict)
        row["updated_at"] = now
        manager.catalog._save()
    log.info(
        "report_run_conflict_recorded",
        run_id=run_id,
        conflict_id=conflict["id"],
        candidate_count=len(candidates),
    )
    return {"run_id": run_id, "conflict": conflict}


def merge_conflict(
    run_id: str, conflict_id: str, body: MergeConflictRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    now = time.time()
    with manager.catalog._exclusive():
        row = manager.catalog.data.get("runs", {}).get(run_id)
        if row is None:
            raise WorkflowError("报告运行不存在", "run_not_found", 404)
        collab = _ensure_run_collaboration(row)
        conflict = next((c for c in collab["conflicts"] if c.get("id") == conflict_id), None)
        if conflict is None:
            raise WorkflowError("并发冲突记录不存在", "conflict_not_found", 404)
        chosen_text = body.merged_text.strip()
        if not chosen_text and body.selected_candidate_id:
            cand = next(
                (
                    c
                    for c in (conflict.get("candidates") or [])
                    if c.get("id") == body.selected_candidate_id
                ),
                None,
            )
            if cand is None:
                raise WorkflowError("所选候选版本不存在", "candidate_not_found", 404)
            chosen_text = str(cand.get("text") or "").strip()
        if not chosen_text:
            raise WorkflowError("请选择候选版本或填写合稿正文", "merged_text_required", 422)

        merged_revision = ""
        fname = str(conflict.get("filename") or "")
        obj_id = str(conflict.get("object_id") or "")
        if body.apply_to_document and fname and obj_id:
            fpath = _locate_run_file(manager, run_id, fname)
            if fpath is not None and fname.lower().endswith(".docx"):
                doc = OfficeDocument(fname, fpath.read_bytes())
                if obj_id in doc.items:
                    doc.change(obj_id, chosen_text)
                    rendered = doc.render()
                    merged_revision = hashlib.sha256(rendered).hexdigest()
                    from . import editor as _editor

                    if row.get("editor"):
                        _editor._save(manager, row, fname, rendered, "human", objects=[obj_id])
                    else:
                        fpath.write_bytes(rendered)
                        for art in row.get("artifacts") or []:
                            if art.get("name") == fname:
                                art["sha256"] = merged_revision
                                art["size"] = len(rendered)

        conflict["status"] = "merged"
        conflict["merged_text"] = chosen_text
        conflict["merged_by"] = body.merged_by.strip() or "主笔"
        conflict["merged_revision"] = merged_revision
        conflict["merged_at"] = now
        row["updated_at"] = now
        manager.catalog._save()
        updated = copy.deepcopy(conflict)

    log.info(
        "report_run_conflict_merged",
        run_id=run_id,
        conflict_id=conflict_id,
        merged_by=updated["merged_by"],
        wrote_doc=bool(updated["merged_revision"]),
    )
    return {"run_id": run_id, "conflict": updated}
