"""R29 Q7=C: Source correction impact tracing, selective partial updates, and finalized-version preservation.

Design invariants:
- Maintain explicit paragraph/chart/table/judgment citations bound to real OfficeDocument object_ids.
- When a source (announcement, data, claim, experiment, strategy run) is corrected, trace authorized
  report runs to pinpoint affected targets with old value, new value, diff source, and suggested fix.
- Whenever impact cannot be localized to specific document objects (report-level-only reference,
  missing/refactored object_id, or explicitly unlocalizable correction), mark the ENTIRE report as
  pending review (`whole_report_review_required=True`, `unaffected_sections_confirmed=False`) and
  never claim other sections are unaffected.
- Selective partial updates apply ONLY user-selected targets, preserving unselected paragraphs and
  all human annotations untouched.
- Finalized reports are NEVER mutated in place; applying a correction against a finalized run
  atomically creates a new revision run (`revision_of=<finalized_run_id>`) requiring re-check and
  re-approval, while keeping the original finalized run and its SHA-256 binding completely intact.
- Applying a correction NEVER sends correction notices automatically; it only emits a
  `correction_notice_handoff` record (`status="pending_delivery_authorization"`, `auto_sent=False`)
  for Delivery to process separately under delivery authorization.
- Mirrors multiuser gateway primary-admin write protection and fails closed on corrupt stores or
  revoked/unauthorized sources without leaking restricted titles or contents.
"""

from __future__ import annotations

import copy
import hashlib
import json
import os
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, model_validator

from core.observability import get_logger

from . import collaboration_acl, editor, smart_update
from .models import WorkflowError
from .office_edits import EDITABLE_SUFFIXES, OfficeDocument

log = get_logger(__name__)

_CORRECTION_LOCK = threading.RLock()
_EXPLICIT_USER_ACTION_HEADER = "X-Research-User-Action"
_LOCAL_DEFAULT_ACCOUNT = "owner_default"


@dataclass(frozen=True)
class PrincipalContext:
    """Authoritative authenticated caller context."""

    principal_id: str
    principal_groups: tuple[str, ...] = ()
    is_admin: bool = False
    is_primary: bool | None = None
    auth_source: str = "local_default"


SourceAccessChecker = Callable[..., bool | dict[str, Any]]


class CitationEntryInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    citation_id: str = Field(default="", max_length=64)
    filename: str = Field(default="report.docx", min_length=1, max_length=160)
    object_id: str = Field(default="", max_length=512)
    target_kind: Literal["paragraph", "chart", "table", "judgment", "report_level"] = "paragraph"
    section_label: str = Field(default="", max_length=160)
    source_kind: str = Field(min_length=1, max_length=60)
    source_id: str = Field(min_length=1, max_length=160)
    source_version: str = Field(default="", max_length=120)
    source_label: str = Field(default="", max_length=200)
    metric_key: str = Field(default="", max_length=120)
    captured_value: str = Field(default="", max_length=240)
    captured_unit: str = Field(default="", max_length=40)
    captured_at: str = Field(default="", max_length=64)


class UpsertCitationsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    citations: list[CitationEntryInput] = Field(default_factory=list, max_length=200)
    replace_all: bool = True


class CorrectionEventRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    correction_id: str = Field(default="", max_length=120)
    source_kind: str = Field(min_length=1, max_length=60)
    source_id: str = Field(min_length=1, max_length=160)
    source_label: str = Field(default="", max_length=200)
    old_version: str = Field(default="", max_length=120)
    new_version: str = Field(default="", max_length=120)
    old_value: str = Field(default="", max_length=240)
    new_value: str = Field(default="", max_length=240)
    diff_summary: str = Field(default="", max_length=2000)
    affected_keys: list[str] = Field(default_factory=list, max_length=40)
    unlocalizable: bool = False
    occurred_at: str = Field(default="", max_length=64)
    run_ids: list[str] = Field(default_factory=list, max_length=100)
    # Optional source authorization envelope
    source_owner_id: str | None = Field(default=None, max_length=80)
    source_space_type: Literal["personal", "team", "project"] = "personal"
    source_allowed_principals: list[str] = Field(default_factory=list, max_length=64)
    source_admin_access: Literal["explicit_only", "audit_metadata", "full"] = "explicit_only"
    source_revoked: bool = False


class ApplyCorrectionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    analysis_id: str = Field(min_length=1, max_length=80)
    selected_target_ids: list[str] = Field(default_factory=list, max_length=100)
    overrides: dict[str, str] = Field(default_factory=dict)
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    expected_revisions: dict[str, str] = Field(default_factory=dict)
    new_period: str = Field(default="", max_length=80)
    acknowledge_whole_report_review: bool = False
    revision_notes: str = Field(default="", max_length=2000)

    @model_validator(mode="after")
    def _validate_bounds(self) -> ApplyCorrectionRequest:
        if len(self.overrides) > 100:
            raise ValueError("overrides 条目数不能超过 100")
        for key, val in self.overrides.items():
            if not key.strip() or len(key) > 80:
                raise ValueError("overrides 目标 ID 长度无效")
            if len(val) > 24000:
                raise ValueError("overrides 单条替换文本不能超过 24000 字符")
        if len(self.expected_revisions) > 32:
            raise ValueError("expected_revisions 条目数不能超过 32")
        for fname, rev in self.expected_revisions.items():
            if not fname.strip() or len(fname) > 160 or len(rev) != 64:
                raise ValueError("expected_revisions 需为合法文件名与 64 位 SHA-256 映射")
        return self


def _manager(request: Request):
    research = getattr(request.app.state, "research", None)
    manager = getattr(research, "report_workflows", None) if research is not None else None
    if manager is None:
        raise WorkflowError("报告工作流服务未就绪", "report_workflows_unavailable", 503)
    return manager


def resolve_request_principal(request: Request) -> PrincipalContext:
    """Resolve authenticated caller identity from server-owned context only."""
    state_user = getattr(request.state, "user", None)
    if state_user is not None:
        uid = str(getattr(state_user, "id", "") or "").strip()
        if uid:
            raw_groups = getattr(state_user, "groups", ()) or ()
            groups = tuple(str(g).strip() for g in raw_groups if str(g).strip())
            is_admin = bool(
                getattr(state_user, "is_admin", False)
                or str(getattr(state_user, "role", "")).strip().lower() == "admin"
            )
            raw_primary = getattr(state_user, "is_primary", None)
            if raw_primary is not None:
                is_primary: bool | None = bool(raw_primary)
            else:
                primary_uid = getattr(request.app.state, "primary_user_id", None)
                if primary_uid is None:
                    pool = getattr(request.app.state, "pool", None)
                    primary_uid = getattr(pool, "primary_user_id", None)
                is_primary = bool(primary_uid and uid == str(primary_uid))
            return PrincipalContext(
                principal_id=uid,
                principal_groups=groups,
                is_admin=is_admin,
                is_primary=is_primary,
                auth_source="request_state",
            )

    resolver = getattr(request.app.state, "report_principal_resolver", None)
    if callable(resolver):
        resolved = resolver(request)
        if isinstance(resolved, PrincipalContext):
            return resolved
        if hasattr(resolved, "principal_id") and str(getattr(resolved, "principal_id", "")).strip():
            raw_primary = getattr(resolved, "is_primary", None)
            return PrincipalContext(
                principal_id=str(resolved.principal_id).strip(),
                principal_groups=tuple(
                    str(g).strip()
                    for g in (getattr(resolved, "principal_groups", ()) or ())
                    if str(g).strip()
                ),
                is_admin=bool(getattr(resolved, "is_admin", False)),
                is_primary=bool(raw_primary) if raw_primary is not None else None,
                auth_source=str(getattr(resolved, "auth_source", "app_resolver")),
            )
        if isinstance(resolved, dict) and str(resolved.get("principal_id") or "").strip():
            raw_primary = resolved.get("is_primary")
            return PrincipalContext(
                principal_id=str(resolved["principal_id"]).strip(),
                principal_groups=tuple(
                    str(g).strip()
                    for g in (resolved.get("principal_groups") or [])
                    if str(g).strip()
                ),
                is_admin=bool(resolved.get("is_admin", False)),
                is_primary=bool(raw_primary) if raw_primary is not None else None,
                auth_source="app_resolver",
            )

    tenant_user = (os.environ.get("RWB_TENANT_USER") or "").strip()
    tenant_mode = (os.environ.get("RWB_TENANT_MODE") or "").strip() == "1"
    if tenant_user or tenant_mode:
        tenant_primary = os.environ.get("RWB_TENANT_PRIMARY") == "1"
        return PrincipalContext(
            principal_id=tenant_user or "__unidentified_tenant__",
            principal_groups=(),
            is_admin=tenant_primary,
            is_primary=tenant_primary,
            auth_source="tenant_env",
        )

    return PrincipalContext(
        principal_id=_LOCAL_DEFAULT_ACCOUNT,
        principal_groups=(),
        is_admin=False,
        is_primary=None,
        auth_source="local_default",
    )


def require_explicit_user_action(request: Request) -> None:
    if request.headers.get(_EXPLICIT_USER_ACTION_HEADER) != "?1":
        raise WorkflowError(
            "该报告写操作需要明确用户操作确认",
            "explicit_user_action_required",
            403,
        )


def enforce_report_write_boundary(principal: PrincipalContext) -> None:
    """Mirror multiuser gateway primary-admin write boundary so ordinary members cannot bypass."""
    if principal.is_primary is False or (principal.is_primary is True and not principal.is_admin):
        log.warning(
            "report_correction_primary_admin_required",
            principal_id=principal.principal_id,
            auth_source=principal.auth_source,
        )
        raise WorkflowError(
            "当前网关策略限定仅主账号管理员可写入报告项目与修订版，普通成员不可绕过",
            "primary_administrator_required",
            403,
        )
    if principal.auth_source == "request_state" and not (
        principal.is_admin and principal.is_primary is True
    ):
        log.warning(
            "report_correction_non_primary_admin_denied",
            principal_id=principal.principal_id,
        )
        raise WorkflowError(
            "当前网关策略限定仅主账号管理员可写入报告项目与修订版，普通成员不可绕过",
            "primary_administrator_required",
            403,
        )


def _source_checker_from_request(request: Request) -> SourceAccessChecker | None:
    checker = getattr(request.app.state, "report_source_access_checker", None)
    return checker if callable(checker) else None


def verify_source_authorization(
    *,
    principal: PrincipalContext,
    source_kind: str,
    source_id: str,
    source_revoked: bool = False,
    source_owner_id: str | None = None,
    source_space_type: str = "personal",
    source_allowed_principals: list[str] | None = None,
    source_admin_access: str = "explicit_only",
    source_checker: SourceAccessChecker | None = None,
) -> None:
    """Fail-closed source authorization without echoing restricted titles or values."""
    if source_revoked:
        log.warning(
            "report_correction_source_revoked",
            source_kind=source_kind,
            principal_id=principal.principal_id,
        )
        raise WorkflowError("所引用来源授权已撤销，拒绝访问", "correction_source_revoked", 403)

    if source_checker is None:
        raise WorkflowError("来源授权服务不可用，拒绝访问", "correction_source_denied", 403)
    try:
        verdict = source_checker(
            principal=principal,
            source_kind=source_kind,
            source_run_id=source_id,
        )
    except WorkflowError:
        raise
    except Exception as exc:
        log.warning(
            "report_correction_source_checker_failed",
            source_kind=source_kind,
            error_type=type(exc).__name__,
        )
        raise WorkflowError(
            "来源授权核验未通过，拒绝访问", "correction_source_denied", 403
        ) from exc

    allowed = verdict.get("allowed") if isinstance(verdict, dict) else verdict
    if allowed is not True:
        code = (
            str(verdict.get("code") or "correction_source_denied")
            if isinstance(verdict, dict)
            else "correction_source_denied"
        )
        raise WorkflowError("无权访问所引用来源或来源授权已撤销", code, 403)

    clean_owner = (source_owner_id or "").strip()
    if clean_owner and clean_owner != principal.principal_id:
        allowed_set = {p.strip() for p in (source_allowed_principals or []) if p and p.strip()}
        principal_tokens = {principal.principal_id, *principal.principal_groups}
        admin_allowed = principal.is_admin and (
            source_space_type != "personal" or source_admin_access == "full"
        )
        if not (principal_tokens & allowed_set) and not admin_allowed:
            raise WorkflowError(
                "无权访问所引用来源或来源授权已撤销", "correction_source_denied", 403
            )


def _store_path(manager) -> Path:
    return Path(manager.catalog.root).parent / "report-corrections" / "analyses.json"


def _load_store(manager) -> dict[str, Any]:
    path = _store_path(manager)
    if not path.exists() and not path.is_symlink():
        return {"schema_version": 1, "analyses": {}, "notices": {}}
    if path.is_symlink() or not path.is_file():
        log.error("report_corrections_store_unsafe_path")
        raise WorkflowError(
            "更正影响分析账本路径异常，已拒绝操作",
            "correction_store_unavailable",
            503,
        )
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeError, TypeError) as exc:
        log.error("report_corrections_store_corrupt", error_type=type(exc).__name__)
        raise WorkflowError(
            "更正影响分析账本不可读取，已拒绝操作",
            "correction_store_unavailable",
            503,
        ) from exc
    if (
        not isinstance(loaded, dict)
        or loaded.get("schema_version") != 1
        or not isinstance(loaded.get("analyses"), dict)
        or not isinstance(loaded.get("notices"), dict)
    ):
        log.error("report_corrections_store_invalid_schema")
        raise WorkflowError(
            "更正影响分析账本结构异常，已拒绝操作",
            "correction_store_unavailable",
            503,
        )
    return loaded


def _save_store(manager, payload: dict[str, Any]) -> None:
    path = _store_path(manager)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".corr-", suffix=".json", dir=str(path.parent))
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_name, path)
    finally:
        with suppress(OSError):
            if os.path.exists(tmp_name):
                os.unlink(tmp_name)


def _check_run_acl(
    manager,
    row: dict[str, Any],
    *,
    principal: PrincipalContext,
    action: str,
) -> bool:
    result = collaboration_acl.evaluate_run_access(
        manager,
        row,
        principal_id=principal.principal_id,
        principal_groups=list(principal.principal_groups),
        is_admin=principal.is_admin,
        action=action,
        resource_scope="report_body",
        require_whole_report=True,
    )
    return bool(result.get("allowed"))


def _read_run_document(
    manager, row: dict[str, Any], filename: str
) -> tuple[OfficeDocument, bytes, str] | None:
    run_id = str(row["id"])
    target_name = Path(filename).name
    raw: bytes | None = None
    if row.get("editor") and target_name in (row["editor"].get("versions") or {}):
        try:
            raw = editor._current(manager, row, target_name)
        except (WorkflowError, OSError):
            raw = None
    if raw is None:
        run_root = manager.catalog.run_path(run_id)
        for sub in ("outputs", "inputs"):
            cand = run_root / sub / target_name
            if cand.is_file() and not cand.is_symlink():
                raw = cand.read_bytes()
                break
    if raw is None:
        return None
    try:
        doc = OfficeDocument(target_name, raw)
    except WorkflowError:
        return None
    return doc, raw, hashlib.sha256(raw).hexdigest()


def _suggest_updated_text(
    current_text: str,
    *,
    target_kind: str,
    old_value: str,
    new_value: str,
    diff_summary: str,
) -> tuple[str, bool, list[str]]:
    if not new_value:
        if diff_summary:
            return f"{current_text}（来源更正待核：{diff_summary}）", False, []
        return current_text, False, []

    if (
        target_kind in {"chart", "table"}
        and old_value
        and current_text.strip() == old_value.strip()
    ):
        return new_value, False, []

    old_num = smart_update._parse_float(old_value) if old_value else None
    new_num = smart_update._parse_float(new_value)
    had_neg_term = any(neg in current_text for _, neg in smart_update.DIRECTION_PAIRS)
    effective_old = (
        -abs(old_num) if (old_num is not None and old_num > 0 and had_neg_term) else old_num
    )
    sign_flipped = bool(
        effective_old is not None
        and new_num is not None
        and effective_old != 0
        and new_num != 0
        and (effective_old > 0) != (new_num > 0)
    )

    updated = current_text
    flipped_terms: list[str] = []
    if sign_flipped and new_num is not None:
        updated, flipped_terms = smart_update._flip_direction_terms(
            updated, to_negative=new_num < 0
        )

    if old_value and old_value in updated:
        replacement = new_value
        if sign_flipped and new_num is not None and flipped_terms:
            replacement = smart_update._format_like_token(old_value, abs(new_num))
        updated = updated.replace(old_value, replacement, 1)
    elif old_num is not None and new_num is not None:
        updated, _ = smart_update._replace_number_in_sentence(
            updated, old_value, new_num, sign_flipped=sign_flipped
        )
    elif new_value not in updated:
        updated = f"{updated}（更正后：{new_value}）"

    return updated, sign_flipped, flipped_terms


def _check_citations(citations, principal, source_checker):
    seen = set()
    for citation in citations:
        if (
            not isinstance(citation, dict)
            or not citation.get("source_kind")
            or not citation.get("source_id")
        ):
            raise WorkflowError("引用缺少来源信息", "correction_source_denied", 403)
        key = citation.get("citation_id")
        if not key or key in seen:
            raise WorkflowError("引用标识缺失或重复", "invalid_citation_id", 422)
        seen.add(key)
        verify_source_authorization(
            principal=principal,
            source_kind=citation["source_kind"],
            source_id=citation["source_id"],
            source_checker=source_checker,
        )


def _citation_digest(row):
    payload = json.dumps(row.get("source_citations") or [], sort_keys=True, ensure_ascii=False)
    return hashlib.sha256(payload.encode()).hexdigest()


def get_run_citations(
    manager,
    run_id: str,
    *,
    principal: PrincipalContext,
    source_checker: SourceAccessChecker | None = None,
) -> dict[str, Any]:
    with manager.catalog._exclusive():
        row = manager.catalog.data["runs"].get(run_id)
        if row is None or not _check_run_acl(manager, row, principal=principal, action="read"):
            raise WorkflowError("当前账号无权查看该报告引用信息", "report_access_denied", 403)
        citations = copy.deepcopy(row.get("source_citations") or [])
        _check_citations(citations, principal, source_checker)
        return {
            "run_id": run_id,
            "workflow_id": str(row["workflow_id"]),
            "count": len(citations),
            "citations": citations,
        }


def upsert_run_citations(
    manager,
    run_id: str,
    body: UpsertCitationsRequest,
    *,
    principal: PrincipalContext,
    source_checker: SourceAccessChecker | None = None,
) -> dict[str, Any]:
    enforce_report_write_boundary(principal)
    with manager.catalog._exclusive():
        row = manager.catalog.data["runs"].get(run_id)
        if row is None or not _check_run_acl(manager, row, principal=principal, action="edit"):
            raise WorkflowError("当前账号无权修改该报告引用绑定", "report_edit_denied", 403)
        if row.get("status") == "cancelled":
            raise WorkflowError("已取消的报告期次不可修改引用", "report_run_cancelled", 409)
        if row.get("finalization_status") == "finalized":
            raise WorkflowError(
                "已正式定稿的报告不可原地修改引用，请创建修订版",
                "run_already_finalized",
                409,
            )

        doc_cache: dict[str, OfficeDocument] = {}
        normalized: list[dict[str, Any]] = []
        for entry in body.citations:
            fname = Path(entry.filename).name
            oid = entry.object_id.strip()
            target_kind = entry.target_kind
            if oid:
                if fname not in doc_cache:
                    loaded = _read_run_document(manager, row, fname)
                    if loaded is None:
                        raise WorkflowError(f"报告中不存在文件 {fname}", "artifact_not_found", 404)
                    doc_cache[fname] = loaded[0]
                if oid not in doc_cache[fname].items:
                    raise WorkflowError(
                        f"文档对象 {oid} 不存在，无法建立精确引用绑定",
                        "citation_object_not_found",
                        422,
                    )
            else:
                target_kind = "report_level"

            normalized.append(
                {
                    "citation_id": entry.citation_id or f"cit_{uuid.uuid4().hex[:10]}",
                    "filename": fname,
                    "object_id": oid,
                    "target_kind": target_kind,
                    "section_label": entry.section_label or ("整份报告" if not oid else ""),
                    "source_kind": entry.source_kind,
                    "source_id": entry.source_id,
                    "source_version": entry.source_version,
                    "source_label": entry.source_label,
                    "metric_key": entry.metric_key,
                    "captured_value": entry.captured_value,
                    "captured_unit": entry.captured_unit,
                    "captured_at": entry.captured_at,
                    "status": "active",
                }
            )

        _check_citations(row.get("source_citations") or [], principal, source_checker)
        _check_citations(normalized, principal, source_checker)
        if body.replace_all:
            row["source_citations"] = normalized
        else:
            existing = list(row.get("source_citations") or [])
            by_id = {
                c["citation_id"]: c
                for c in existing
                if isinstance(c, dict) and c.get("citation_id")
            }
            for item in normalized:
                by_id[item["citation_id"]] = item
            row["source_citations"] = list(by_id.values())

        row["updated_at"] = time.time()
        manager.catalog._save()
        saved = copy.deepcopy(row["source_citations"])

    log.info("report_run_citations_updated", run_id=run_id, count=len(saved))
    return {
        "run_id": run_id,
        "count": len(saved),
        "citations": saved,
    }


def _analyze_single_run(
    manager,
    row: dict[str, Any],
    event: CorrectionEventRequest,
    *,
    correction_id: str,
    principal: PrincipalContext,
) -> dict[str, Any] | None:
    run_id = str(row["id"])
    affected_keys = {k.strip() for k in event.affected_keys if k and k.strip()}

    raw_citations = [c for c in (row.get("source_citations") or []) if isinstance(c, dict)]
    matched_citations = [
        c
        for c in raw_citations
        if str(c.get("source_kind") or "") == event.source_kind
        and str(c.get("source_id") or "") == event.source_id
        and (not event.old_version or c.get("source_version") == event.old_version)
        and (
            not affected_keys
            or not str(c.get("metric_key") or "").strip()
            or str(c.get("metric_key") or "").strip() in affected_keys
        )
    ]

    # Also detect report-level references from handoff provenance or research_sources
    handoff = row.get("source_handoff") if isinstance(row.get("source_handoff"), dict) else None
    handoff_matched = bool(
        handoff
        and str(handoff.get("source_kind") or "") == event.source_kind
        and str(handoff.get("source_run_id") or "") == event.source_id
    )
    creation = (row.get("editor") or {}).get("creation") or {}
    research_srcs = creation.get("research_sources") or []
    creation_matched = any(
        isinstance(src, dict)
        and str(src.get("kind") or "") == event.source_kind
        and str(src.get("id") or "") == event.source_id
        for src in research_srcs
    )

    if not matched_citations and not handoff_matched and not creation_matched:
        return None

    doc_cache: dict[str, tuple[OfficeDocument, bytes, str] | None] = {}
    targets: list[dict[str, Any]] = []
    unlocalizable_reasons: list[str] = []

    if event.unlocalizable:
        unlocalizable_reasons.append("来源更正标记为广义/结构性变更，无法仅凭单条指标限定影响范围")

    if not matched_citations and (handoff_matched or creation_matched):
        unlocalizable_reasons.append("报告仅在整篇来源元数据中引用该来源，缺少段落级引用绑定")

    diff_source = event.source_label or f"{event.source_kind}:{event.source_id}" + (
        f" ({event.old_version} → {event.new_version})"
        if event.old_version or event.new_version
        else ""
    )

    for cit in matched_citations:
        oid = str(cit.get("object_id") or "").strip()
        target_kind = str(cit.get("target_kind") or "paragraph")
        fname = str(cit.get("filename") or "report.docx")
        if not oid or target_kind == "report_level":
            unlocalizable_reasons.append(
                f"引用 {cit.get('citation_id') or ''} 仅绑定到整份报告，未定位至具体段落或图表"
            )
            continue

        if fname not in doc_cache:
            doc_cache[fname] = _read_run_document(manager, row, fname)
        loaded = doc_cache[fname]
        if loaded is None:
            unlocalizable_reasons.append(f"引用文件 {fname} 无法解析，需整篇复核")
            continue
        doc, _raw, rev_sha = loaded
        obj = doc.items.get(oid)
        if obj is None:
            unlocalizable_reasons.append(
                f"引用对象 {fname}:{oid} 在当前稿件中已不存在或结构变化，需整篇复核"
            )
            continue

        current_text = str(obj.get("value") or "")
        old_val = event.old_value or str(cit.get("captured_value") or "")
        new_val = event.new_value
        suggested, sign_flipped, direction_flips = _suggest_updated_text(
            current_text,
            target_kind=target_kind,
            old_value=old_val,
            new_value=new_val,
            diff_summary=event.diff_summary,
        )
        targets.append(
            {
                "target_id": f"imp_{uuid.uuid4().hex[:10]}",
                "citation_id": str(cit.get("citation_id") or ""),
                "filename": fname,
                "object_id": oid,
                "target_kind": target_kind,
                "section_label": str(cit.get("section_label") or obj.get("group") or ""),
                "locator": f"{obj.get('group', '')} · {obj.get('label', oid)}".strip(" ·"),
                "metric_key": str(cit.get("metric_key") or ""),
                "current_text": current_text,
                "old_value": old_val,
                "new_value": new_val,
                "old_version": event.old_version or str(cit.get("source_version") or ""),
                "new_version": event.new_version,
                "diff_source": diff_source,
                "diff_summary": event.diff_summary,
                "suggested_text": suggested,
                "sign_flipped": sign_flipped,
                "direction_flips": direction_flips,
                "revision": rev_sha,
            }
        )

    whole_report_review_required = bool(unlocalizable_reasons) or not targets
    impact_scope: Literal["localized", "whole_report_review_required"] = (
        "whole_report_review_required" if whole_report_review_required else "localized"
    )
    public = manager.runtime.public_run(row)
    raw_final = str(row.get("finalization_status") or "pending")
    pub_final = str(public.get("finalization_status") or raw_final)
    is_finalized = raw_final == "finalized" or pub_final == "finalized"
    analysis_id = f"ana_{uuid.uuid4().hex[:12]}"
    title = str(
        (handoff or {}).get("title")
        or (manager.catalog.data["workflows"].get(row["workflow_id"]) or {}).get("name")
        or row["workflow_id"]
    )
    return {
        "analysis_id": analysis_id,
        "correction_id": correction_id,
        "account_id": principal.principal_id,
        "run_id": run_id,
        "workflow_id": str(row["workflow_id"]),
        "period": str(public.get("period_label") or ""),
        "title": title,
        "status": str(public.get("status") or ""),
        "finalization_status": pub_final,
        "is_finalized": is_finalized,
        "requires_new_version": is_finalized,
        "original_finalized_preserved": is_finalized,
        "source_kind": event.source_kind,
        "source_id": event.source_id,
        "source_owner_id": event.source_owner_id,
        "source_space_type": event.source_space_type,
        "source_allowed_principals": list(event.source_allowed_principals),
        "source_admin_access": event.source_admin_access,
        "old_version": event.old_version,
        "new_version": event.new_version,
        "old_value": event.old_value,
        "new_value": event.new_value,
        "diff_source": diff_source,
        "diff_summary": event.diff_summary,
        "impact_scope": impact_scope,
        "whole_report_review_required": whole_report_review_required,
        "unaffected_sections_confirmed": not whole_report_review_required,
        "unlocalizable_reasons": unlocalizable_reasons,
        "review_warning": (
            "无法精确锁定受影响段落，已将整份报告标为待复核，不能宣称其余章节未受影响。"
            if whole_report_review_required
            else ""
        ),
        "affected_count": len(targets),
        "targets": targets,
        "correction_notice_sent": False,
        "auto_delivery_triggered": False,
        "analyzed_at": time.time(),
    }


def analyze_correction_impact(
    manager,
    event: CorrectionEventRequest,
    *,
    principal: PrincipalContext,
    target_run_id: str | None = None,
    source_checker: SourceAccessChecker | None = None,
) -> dict[str, Any]:
    """Trace correction impact across authorized report runs and persist analysis snapshots."""
    verify_source_authorization(
        principal=principal,
        source_kind=event.source_kind,
        source_id=event.source_id,
        source_revoked=event.source_revoked,
        source_owner_id=event.source_owner_id,
        source_space_type=event.source_space_type,
        source_allowed_principals=event.source_allowed_principals,
        source_admin_access=event.source_admin_access,
        source_checker=source_checker,
    )

    correction_id = event.correction_id or f"corr_{uuid.uuid4().hex[:12]}"
    impacts: list[dict[str, Any]] = []

    with _CORRECTION_LOCK, manager.catalog._exclusive():
        runs_map = manager.catalog.data.get("runs") or {}
        if target_run_id is not None:
            row = runs_map.get(target_run_id)
            if row is None or not _check_run_acl(manager, row, principal=principal, action="read"):
                raise WorkflowError("当前账号无权分析该报告受影响范围", "report_access_denied", 403)
            candidate_rows = [row]
        else:
            filter_ids = set(event.run_ids) if event.run_ids else None
            candidate_rows = []
            for rid, row in runs_map.items():
                if filter_ids is not None and rid not in filter_ids:
                    continue
                if not _check_run_acl(manager, row, principal=principal, action="read"):
                    continue
                candidate_rows.append(row)

        store = _load_store(manager)
        for row in candidate_rows:
            analysis = _analyze_single_run(
                manager,
                row,
                event,
                correction_id=correction_id,
                principal=principal,
            )
            if analysis is not None:
                impacts.append(analysis)
                store["analyses"][analysis["analysis_id"]] = {
                    **copy.deepcopy(analysis),
                    "citation_digest": _citation_digest(row),
                }

        if impacts:
            _save_store(manager, store)

    log.info(
        "report_correction_impact_analyzed",
        correction_id=correction_id,
        source_kind=event.source_kind,
        source_id=event.source_id,
        affected_runs=len(impacts),
        principal_id=principal.principal_id,
    )
    return {
        "correction_id": correction_id,
        "source_kind": event.source_kind,
        "source_id": event.source_id,
        "old_version": event.old_version,
        "new_version": event.new_version,
        "affected_run_count": len(impacts),
        "impacts": impacts,
        "correction_notice_sent": False,
        "auto_delivery_triggered": False,
    }


def _next_revision_period(manager, workflow_id: str, base_period: str, requested: str) -> str:
    clean_req = requested.strip()
    existing = {
        str(r.get("period_label") or "")
        for r in manager.catalog.data["runs"].values()
        if r.get("workflow_id") == workflow_id
    }
    if clean_req:
        if clean_req not in existing:
            return clean_req
        raise WorkflowError("指定的修订版报告期已存在，请更换期次名", "duplicate_period", 409)
    idx = 2
    while True:
        cand = f"{base_period} 修订版 v{idx}"
        if cand not in existing:
            return cand
        idx += 1


def _collect_editable_files_from_run(manager, row: dict[str, Any]) -> dict[str, bytes]:
    files: dict[str, bytes] = {}
    editor_versions = (row.get("editor") or {}).get("versions") or {}
    for fname in editor_versions:
        if Path(fname).suffix.lower() not in EDITABLE_SUFFIXES:
            continue
        loaded = _read_run_document(manager, row, fname)
        if loaded is not None:
            files[fname] = loaded[1]
    for art in row.get("artifacts") or []:
        if not isinstance(art, dict) or not art.get("valid", True):
            continue
        fname = str(art.get("name") or "")
        if not fname or fname in files or Path(fname).suffix.lower() not in EDITABLE_SUFFIXES:
            continue
        loaded = _read_run_document(manager, row, fname)
        if loaded is not None:
            files[fname] = loaded[1]
    return files


def _branch_finalized_run_for_revision(
    manager,
    original_row: dict[str, Any],
    *,
    new_period: str,
    correction_id: str,
    revision_notes: str,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Create a brand-new revision run from a finalized run without touching the original."""
    original_run_id = str(original_row["id"])
    workflow_id = str(original_row["workflow_id"])
    files = _collect_editable_files_from_run(manager, original_row)
    if not files:
        raise WorkflowError(
            "原定稿期次缺少可复制的可编辑文档，无法创建修订版",
            "report_source_empty",
            409,
        )

    resolved_period = _next_revision_period(
        manager, workflow_id, str(original_row.get("period_label") or "修订"), new_period
    )
    previous_wf_snapshot = copy.deepcopy(manager.catalog._row(workflow_id))
    new_run_id: str | None = None
    try:
        dispatched = manager.harness.create_dispatched_run(
            workflow_id,
            trigger="correction_revision",
            period_label=resolved_period,
            revision_of=original_run_id,
            revision_notes=revision_notes
            or f"基于来源更正 {correction_id} 从定稿 {original_run_id} 派生修订版",
        )
        new_run_id = dispatched["run"]["id"]
        new_row = manager.catalog.data["runs"][new_run_id]
        new_row["editor"] = {
            "source": original_run_id,
            "versions": {},
            "reviews": [],
            "creation": {
                "mode": "correction_revision",
                "revision_of": original_run_id,
                "correction_id": correction_id,
            },
        }
        if isinstance(original_row.get("source_handoff"), dict):
            new_row["source_handoff"] = copy.deepcopy(original_row["source_handoff"])
        new_row["source_citations"] = copy.deepcopy(original_row.get("source_citations") or [])
        orig_gates = original_row.get("quality_gates")
        if isinstance(orig_gates, dict):
            new_row["quality_gates"] = {
                "last_checked_at": None,
                "checked_revisions": {},
                "issues": [],
                "annotations": copy.deepcopy(orig_gates.get("annotations") or []),
                "six_states": None,
            }

        for fname, raw in files.items():
            editor._save(manager, new_row, fname, raw, "correction_revision_base")
    except Exception:
        if new_run_id is not None:
            with suppress(Exception):
                manager.catalog.data["runs"].pop(new_run_id, None)
        with suppress(Exception):
            manager.catalog.data["workflows"][workflow_id] = previous_wf_snapshot
        with suppress(Exception):
            manager.catalog._save()
        if new_run_id is not None:
            with suppress(Exception):
                manager._remove_tree_safe(
                    manager.catalog.root / "runs" / new_run_id, manager.catalog.root / "runs"
                )
        raise

    new_row.update(
        status="editing",
        quality_status="pending",
        finalization_status="pending",
        delivery_status="pending",
        review_notes="",
        reviewed_at=None,
        revision_of=original_run_id,
        requires_recheck=True,
        requires_reapproval=True,
    )
    return new_row, previous_wf_snapshot


def apply_correction_update(
    manager,
    run_id: str,
    body: ApplyCorrectionRequest,
    *,
    principal: PrincipalContext,
    source_checker: SourceAccessChecker | None = None,
) -> dict[str, Any]:
    """Selectively apply user-chosen correction updates while preserving human text, annotations, and finalized versions."""
    enforce_report_write_boundary(principal)
    with _CORRECTION_LOCK, manager.catalog._exclusive():
        row = manager.catalog.data["runs"].get(run_id)
        if row is None or not _check_run_acl(manager, row, principal=principal, action="edit"):
            raise WorkflowError("当前账号无权对该报告执行局部更新", "report_edit_denied", 403)
        if row.get("status") == "cancelled":
            raise WorkflowError("已取消的报告期次不可执行局部更新", "report_run_cancelled", 409)

        store = _load_store(manager)
        analysis = store["analyses"].get(body.analysis_id)
        if not isinstance(analysis, dict) or analysis.get("account_id") != principal.principal_id:
            raise WorkflowError(
                "更正影响分析记录不可访问或不存在", "correction_analysis_denied", 403
            )
        if analysis.get("run_id") != run_id:
            raise WorkflowError("分析记录与目标报告期次不匹配", "correction_analysis_mismatch", 409)

        verify_source_authorization(
            principal=principal,
            source_kind=str(analysis.get("source_kind") or ""),
            source_id=str(analysis.get("source_id") or ""),
            source_owner_id=analysis.get("source_owner_id"),
            source_space_type=str(analysis.get("source_space_type") or "personal"),
            source_allowed_principals=list(analysis.get("source_allowed_principals") or []),
            source_admin_access=str(analysis.get("source_admin_access") or "explicit_only"),
            source_checker=source_checker,
        )

        if analysis.get("citation_digest") != _citation_digest(row):
            raise WorkflowError("报告引用已变化，请重新分析", "citation_binding_changed", 409)
        all_targets = list(analysis.get("targets") or [])
        target_by_id = {str(t["target_id"]): t for t in all_targets if isinstance(t, dict)}
        selected_ids = list(dict.fromkeys(body.selected_target_ids))
        selected_id_set = set(selected_ids)

        if selected_ids:
            unknown = [tid for tid in selected_ids if tid not in target_by_id]
            if unknown:
                raise WorkflowError(
                    f"存在未知的受影响目标 ID：{unknown[0]}",
                    "correction_target_not_found",
                    422,
                )
        elif not (
            body.acknowledge_whole_report_review
            and bool(analysis.get("whole_report_review_required"))
        ):
            raise WorkflowError(
                "请至少选择一个要更新的受影响段落/图表，或显式确认整份报告待复核",
                "correction_selection_required",
                422,
            )

        # Older analyses could include other versions even with an unchanged digest.
        if selected_ids and analysis.get("old_version"):
            matching_ids = {
                c.get("citation_id")
                for c in row.get("source_citations") or []
                if isinstance(c, dict)
                and c.get("citation_id")
                and c.get("source_kind") == analysis.get("source_kind")
                and c.get("source_id") == analysis.get("source_id")
                and c.get("source_version") == analysis["old_version"]
            }
            if any(
                target_by_id[tid].get("citation_id") not in matching_ids for tid in selected_ids
            ):
                raise WorkflowError("报告引用已变化，请重新分析", "citation_binding_changed", 409)

        unknown_overrides = [k for k in body.overrides if k not in selected_id_set]
        if unknown_overrides:
            raise WorkflowError(
                f"overrides 包含未选中或无效的目标 ID：{unknown_overrides[0]}",
                "correction_override_target_invalid",
                422,
            )

        public_orig = manager.runtime.public_run(row)
        raw_final = str(row.get("finalization_status") or "pending")
        pub_final = str(public_orig.get("finalization_status") or raw_final)
        if pub_final == "invalidated":
            raise WorkflowError(
                "原定稿完整性校验已失效，禁止执行局部更新",
                "report_invalidated",
                409,
            )
        is_finalized = raw_final == "finalized" or pub_final == "finalized"

        # Verify optimistic concurrency across EVERY targeted file BEFORE any disk/catalog writes
        selected_by_file: dict[str, list[dict[str, Any]]] = {}
        for tid in selected_ids:
            tgt = target_by_id[tid]
            selected_by_file.setdefault(str(tgt["filename"]), []).append(tgt)

        if body.expected_revision and selected_ids:
            first_fname = str(target_by_id[selected_ids[0]]["filename"])
            loaded_check = _read_run_document(manager, row, first_fname)
            if loaded_check is None or loaded_check[2] != body.expected_revision:
                raise WorkflowError(
                    "报告文件版本已变动，请重新分析影响后再执行局部更新",
                    "report_revision_conflict",
                    409,
                )

        for fname, exp_rev in body.expected_revisions.items():
            loaded_check = _read_run_document(manager, row, fname)
            if loaded_check is None or loaded_check[2] != exp_rev:
                raise WorkflowError(
                    f"报告文件 {fname} 版本已变动，请重新分析影响后再执行局部更新",
                    "report_revision_conflict",
                    409,
                )

        # Pre-validate and render every targeted OfficeDocument in memory before mutating anything
        rendered_by_file: list[tuple[str, bytes, list[str]]] = []
        prior_files: dict[str, bytes] = {}
        applied_details: list[dict[str, Any]] = []
        updated_citation_ids: set[str] = set()
        for fname, file_targets in selected_by_file.items():
            loaded = _read_run_document(manager, row, fname)
            if loaded is None:
                raise WorkflowError(f"无法读取目标文档 {fname}", "artifact_not_found", 404)
            doc, orig_raw, curr_rev = loaded
            prior_files[fname] = orig_raw
            for tgt in file_targets:
                analyzed_rev = str(tgt.get("revision") or "")
                if analyzed_rev and curr_rev != analyzed_rev:
                    raise WorkflowError(
                        f"报告文件 {fname} 在影响分析后已被修改，请重新分析再应用局部更新",
                        "report_revision_conflict",
                        409,
                    )
            changes: dict[str, str] = {}
            for tgt in file_targets:
                tid = str(tgt["target_id"])
                oid = str(tgt["object_id"])
                if oid not in doc.items:
                    raise WorkflowError(
                        f"目标对象 {fname}:{oid} 已不存在，请重新分析",
                        "citation_object_not_found",
                        409,
                    )
                before_text = str(doc.items[oid].get("value") or "")
                next_text = (
                    body.overrides[tid]
                    if tid in body.overrides
                    else str(tgt.get("suggested_text") or before_text)
                )
                if oid in changes and changes[oid] != next_text:
                    log.warning("report_correction_object_conflict")
                    raise WorkflowError(
                        "同一文档对象有不同的更正文本，请统一内容或只选一个目标",
                        "correction_object_conflict",
                        409,
                    )
                changes[oid] = next_text
                if tgt.get("citation_id"):
                    updated_citation_ids.add(str(tgt["citation_id"]))
                applied_details.append(
                    {
                        "target_id": tid,
                        "filename": fname,
                        "object_id": oid,
                        "section_label": tgt.get("section_label") or "",
                        "before_text": before_text,
                        "after_text": next_text,
                    }
                )
            for oid, text in changes.items():
                doc.change(oid, text)
            if doc.dirty:
                rendered_by_file.append((fname, doc.render(), list(changes)))

        # Branch a brand-new revision run if original run is finalized; never mutate finalized run!
        previous_wf_snapshot: dict[str, Any] | None = None
        orig_row_snapshot: dict[str, Any] | None = None
        if is_finalized:
            target_row, previous_wf_snapshot = _branch_finalized_run_for_revision(
                manager,
                row,
                new_period=body.new_period,
                correction_id=str(analysis.get("correction_id") or ""),
                revision_notes=body.revision_notes,
            )
            created_new_version = True
        else:
            orig_row_snapshot = copy.deepcopy(row)
            if not row.get("editor"):
                editor._attach_existing_run(manager, row)
            target_row = row
            created_new_version = False

        target_run_id = str(target_row["id"])
        workflow_id = str(target_row["workflow_id"])
        try:
            for fname, rendered_bytes, applied_oids in rendered_by_file:
                editor._save(
                    manager,
                    target_row,
                    fname,
                    rendered_bytes,
                    "correction_partial",
                    objects=applied_oids,
                    correction_id=analysis.get("correction_id"),
                )

            skipped_ids = [tid for tid in target_by_id if tid not in selected_id_set]
            skipped_citation_ids = {
                str(target_by_id[tid].get("citation_id") or "")
                for tid in skipped_ids
                if target_by_id[tid].get("citation_id")
            }
            now = time.time()
            for cit in target_row.get("source_citations") or []:
                if not isinstance(cit, dict):
                    continue
                cid = str(cit.get("citation_id") or "")
                if cid in updated_citation_ids:
                    if analysis.get("new_version"):
                        cit["source_version"] = analysis["new_version"]
                    if analysis.get("new_value"):
                        cit["captured_value"] = analysis["new_value"]
                    cit["status"] = "updated"
                    cit["updated_at"] = now
                elif cid in skipped_citation_ids:
                    cit["status"] = "skipped_pending_review"

            whole_report_review_required = bool(analysis.get("whole_report_review_required"))
            notice_handoff = {
                "notice_candidate_id": f"cnote_{uuid.uuid4().hex[:12]}",
                "status": "pending_delivery_authorization",
                "auto_sent": False,
                "requires_separate_delivery_auth": True,
                "correction_id": str(analysis.get("correction_id") or ""),
                "analysis_id": body.analysis_id,
                "original_run_id": run_id,
                "target_run_id": target_run_id,
                "created_new_version": created_new_version,
                "diff_source": str(analysis.get("diff_source") or ""),
                "updated_target_ids": selected_ids,
                "skipped_target_ids": skipped_ids,
                "whole_report_review_required": whole_report_review_required,
                "created_at": now,
            }
            history = target_row.setdefault("correction_updates", [])
            history.append(
                {
                    "analysis_id": body.analysis_id,
                    "correction_id": str(analysis.get("correction_id") or ""),
                    "applied_by": principal.principal_id,
                    "applied_at": now,
                    "applied_target_ids": selected_ids,
                    "skipped_target_ids": skipped_ids,
                    "whole_report_review_required": whole_report_review_required,
                    "notice_candidate_id": notice_handoff["notice_candidate_id"],
                }
            )
            if whole_report_review_required:
                target_row["whole_report_review_status"] = "pending_full_review"
            target_row.update(
                status="editing",
                quality_status="pending",
                finalization_status="pending",
                delivery_status="pending",
                requires_recheck=True,
                requires_reapproval=True,
                updated_at=now,
            )
            manager.catalog._save()

            store["notices"][notice_handoff["notice_candidate_id"]] = copy.deepcopy(notice_handoff)
            _save_store(manager, store)
        except Exception:
            if created_new_version:
                with suppress(Exception):
                    manager.catalog.data["runs"].pop(target_run_id, None)
                if previous_wf_snapshot is not None:
                    with suppress(Exception):
                        manager.catalog.data["workflows"][workflow_id] = previous_wf_snapshot
                with suppress(Exception):
                    manager.catalog._save()
                with suppress(Exception):
                    manager._remove_tree_safe(
                        manager.catalog.root / "runs" / target_run_id,
                        manager.catalog.root / "runs",
                    )
            elif orig_row_snapshot is not None:
                with suppress(Exception):
                    row.clear()
                    row.update(orig_row_snapshot)
                run_root = manager.catalog.run_path(run_id)
                for fname, orig_raw in prior_files.items():
                    with suppress(Exception):
                        editor._atomic_write(run_root / "outputs" / fname, orig_raw)
                with suppress(Exception):
                    manager.catalog._save()
            raise

        preserved_annotations_count = len(
            (target_row.get("quality_gates") or {}).get("annotations") or []
        )

    log.info(
        "report_correction_partial_applied",
        original_run_id=run_id,
        target_run_id=target_run_id,
        created_new_version=created_new_version,
        applied_count=len(selected_ids),
        skipped_count=len(skipped_ids),
        whole_report_review_required=whole_report_review_required,
    )
    return {
        "original_run_id": run_id,
        "target_run_id": target_run_id,
        "workflow_id": workflow_id,
        "created_new_version": created_new_version,
        "original_finalized_preserved": is_finalized,
        "status": "editing",
        "finalization_status": "pending",
        "delivery_status": "pending",
        "requires_recheck": True,
        "requires_reapproval": True,
        "applied_target_ids": selected_ids,
        "skipped_target_ids": skipped_ids,
        "applied_details": applied_details,
        "preserved_annotations_count": preserved_annotations_count,
        "whole_report_review_required": whole_report_review_required,
        "unaffected_sections_confirmed": not whole_report_review_required,
        "correction_notice_sent": False,
        "auto_delivery_triggered": False,
        "correction_notice_handoff": notice_handoff,
    }


# --- FastAPI route handlers ---


def get_run_citations_route(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    principal = resolve_request_principal(request)
    return get_run_citations(
        manager, run_id, principal=principal, source_checker=_source_checker_from_request(request)
    )


def upsert_run_citations_route(
    run_id: str, body: UpsertCitationsRequest, request: Request
) -> dict[str, Any]:
    require_explicit_user_action(request)
    manager = _manager(request)
    principal = resolve_request_principal(request)
    return upsert_run_citations(
        manager,
        run_id,
        body,
        principal=principal,
        source_checker=_source_checker_from_request(request),
    )


def analyze_correction_route(body: CorrectionEventRequest, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    principal = resolve_request_principal(request)
    return analyze_correction_impact(
        manager,
        body,
        principal=principal,
        source_checker=_source_checker_from_request(request),
    )


def analyze_run_correction_route(
    run_id: str, body: CorrectionEventRequest, request: Request
) -> dict[str, Any]:
    manager = _manager(request)
    principal = resolve_request_principal(request)
    return analyze_correction_impact(
        manager,
        body,
        principal=principal,
        target_run_id=run_id,
        source_checker=_source_checker_from_request(request),
    )


def apply_run_correction_route(
    run_id: str, body: ApplyCorrectionRequest, request: Request
) -> dict[str, Any]:
    require_explicit_user_action(request)
    manager = _manager(request)
    principal = resolve_request_principal(request)
    return apply_correction_update(
        manager,
        run_id,
        body,
        principal=principal,
        source_checker=_source_checker_from_request(request),
    )
