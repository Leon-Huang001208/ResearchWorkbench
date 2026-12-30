"""R29 Q6=C + R32: Report-side real idempotent draft intake, retry lookup, and authorization.

Design invariants:
- Ephemeral preview is strictly separated from formal draft persistence (never enters report list).
- Formal draft intake persists a real Report Workflow run (.docx + provenance metadata) keyed in
  the durable ledger by (account_id, request_id) with (source_kind, source_run_id, payload_sha256)
  checked for 409 conflict under atomic catalog + ledger locks.
- Lost-response retries with the same request_id and original payload fingerprint return the exact
  same draft (even if the user subsequently edited the draft), while conflicting payloads fail
  closed with 409. Explicit save_as_new creates a distinct draft.
- Creating a draft NEVER approves, finalizes, or triggers external delivery.
- Caller identity is derived strictly from authenticated request/tenant context (never spoofable),
  mirrors multiuser gateway primary-admin write protection, and every preview, save, replay, and
  lookup re-checks current account/space/source/frozen-pool authorization without leaking titles.
- DataHub capture_ref is strictly segregated and NEVER accepted as a Knowledge Base original.
"""

from __future__ import annotations

import base64
import binascii
import copy
import hashlib
import io
import json
import os
import re
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from contextlib import contextmanager, nullcontext, suppress
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from docx import Document as DocxDocument
from fastapi import Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from core.observability import get_logger

from . import collaboration_acl, editor
from .models import WorkflowError
from .office_edits import OfficeDocument

log = get_logger(__name__)

# Match Market RunKey without importing the optional multiuser gateway.
_WATCHLIST_EXECUTION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")
_HANDOFF_LOCK = threading.RLock()
_EXPLICIT_USER_ACTION_HEADER = "X-Research-User-Action"

SourceKind = Literal[
    "strategy_run",
    "pit_cockpit",
    "logic_thesis",
    "experiment",
    "dossier",
    "observation",
    "framework",
    "fingpt_session",
    "fingpt",
]

SOURCE_KIND_ROUTES: dict[str, str] = {
    "strategy_run": "#/strategy?run={source_run_id}",
    "pit_cockpit": "#/strategy?snapshot={source_run_id}",
    "logic_thesis": "#/logic?thesis={source_run_id}",
    "experiment": "#/strategy?experiment={source_run_id}",
    "dossier": "#/assets?dossier={source_run_id}",
    "observation": "#/assets?observation={source_run_id}",
    "framework": "#/logic?framework={source_run_id}",
    "fingpt_session": "#/fingpt?session={source_run_id}",
    "fingpt": "#/fingpt?session={source_run_id}",
}

SOURCE_KIND_LABELS: dict[str, str] = {
    "strategy_run": "策略实验",
    "pit_cockpit": "PIT 策略驾驶舱",
    "logic_thesis": "研究逻辑主张",
    "experiment": "策略回测实验",
    "dossier": "研究档案",
    "observation": "资产观察",
    "framework": "研究框架",
    "fingpt_session": "FinGPT 深度研究",
    "fingpt": "FinGPT 深度研究",
}

_MAX_HANDOFF_ATTACHMENTS = 16
_MAX_HANDOFF_ATTACHMENT_BYTES = 16 * 1024 * 1024
_HANDOFF_ATTACHMENT_EXTENSIONS: frozenset[str] = frozenset(
    {".json", ".xlsx", ".csv", ".png", ".svg", ".md", ".pdf", ".pptx", ".docx", ".txt"}
)


@dataclass(frozen=True)
class PrincipalContext:
    """Authoritative authenticated caller context."""

    principal_id: str
    principal_groups: tuple[str, ...] = ()
    is_admin: bool = False
    is_primary: bool | None = None
    auth_source: str = "local_default"


SourceAccessChecker = Callable[..., bool | dict[str, Any]]
PoolSnapshotChecker = Callable[..., bool | dict[str, Any]]


class FrozenPoolSnapshotInput(BaseModel):
    """Trusted frozen watchlist pool snapshot carried from Market/Strategy."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    pool_id: str = Field(min_length=1, max_length=120)
    snapshot_id: str = Field(min_length=1, max_length=160)
    as_of: str = Field(min_length=10, max_length=64)
    members: list[str] = Field(min_length=1, max_length=500)
    snapshot_sha256: str = Field(default="", max_length=64)
    source_contract: Literal["watchlist_run_snapshot", "market_pool_snapshot"] = (
        "watchlist_run_snapshot"
    )
    execution_id: Annotated[str, StringConstraints(strip_whitespace=False)] = Field(
        default="", max_length=160
    )

    @model_validator(mode="after")
    def _validate_members_and_digest(self) -> FrozenPoolSnapshotInput:
        cleaned = [m.strip() for m in self.members if m and m.strip()]
        if not cleaned:
            raise ValueError("冻结观察池快照必须包含至少一个规范成员代码")
        if any(len(m) > 80 for m in cleaned):
            raise ValueError("冻结观察池成员代码单条长度不能超过 80 字符")
        self.members = list(dict.fromkeys(cleaned))
        if self.snapshot_sha256 and not re.fullmatch(r"^[a-f0-9]{64}$", self.snapshot_sha256):
            raise ValueError("snapshot_sha256 必须为 64 位小写十六进制摘要")
        return self


class EvidenceRefInput(BaseModel):
    """Structured evidence reference with strict separation of DataHub captures vs Knowledge originals."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    evidence_id: str = Field(min_length=1, max_length=160)
    origin_kind: Literal[
        "knowledge_original",
        "datahub_capture",
        "strategy_artifact",
        "dossier_attachment",
    ]
    source_kind: str = Field(default="", max_length=60)
    source_ref: str = Field(default="", max_length=300)
    capture_ref: str = Field(default="", max_length=300)
    sha256: str = Field(default="", max_length=64)
    as_of: str = Field(default="", max_length=64)
    label: str = Field(default="", max_length=200)
    as_knowledge_original: bool = False

    @model_validator(mode="after")
    def _validate_sha256(self) -> EvidenceRefInput:
        if self.sha256 and not re.fullmatch(r"^[a-f0-9]{64}$", self.sha256):
            raise ValueError("evidence sha256 必须为 64 位小写十六进制摘要")
        return self


class DeclaredGapInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    code: str = Field(min_length=1, max_length=80)
    detail: str = Field(min_length=1, max_length=500)
    severity: Literal["info", "warning", "blocking"] = "warning"


class HandoffCitationInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_kind: str = Field(default="strategy_run", min_length=1, max_length=60)
    source_id: str = Field(min_length=1, max_length=160)
    source_version: str = Field(default="", max_length=120)
    source_label: str = Field(default="", max_length=200)
    metric_key: str = Field(default="", max_length=120)
    captured_value: str = Field(default="", max_length=240)
    captured_unit: str = Field(default="", max_length=40)
    captured_at: str = Field(default="", max_length=64)
    target_kind: Literal["paragraph", "chart", "table", "judgment", "report_level"] = "paragraph"


class HandoffSectionInput(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    id: str = Field(default="", max_length=80)
    heading: str = Field(min_length=1, max_length=200)
    markdown: str = Field(default="", max_length=24000)
    body: str = Field(default="", max_length=24000)
    citations: list[HandoffCitationInput] = Field(default_factory=list, max_length=32)

    @property
    def effective_text(self) -> str:
        return (self.markdown or self.body).strip()


class HandoffAttachmentInput(BaseModel):
    """Interactive chart (.chart.json), multi-sheet Excel (.xlsx), or tabular artifact carried into Reports Studio."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    filename: str = Field(min_length=1, max_length=160)
    kind: Literal["chart_json", "excel", "csv", "image", "artifact"] = "artifact"
    source_rel_path: str = Field(default="", max_length=320)
    content_text: str = Field(default="", max_length=2_000_000)
    content_base64: str = Field(default="", max_length=8_000_000)
    title: str = Field(default="", max_length=200)

    @model_validator(mode="after")
    def _validate_filename(self) -> HandoffAttachmentInput:
        name = self.filename
        if (
            "/" in name
            or "\\" in name
            or ".." in name
            or name in {".", ".."}
            or any(ord(ch) < 32 for ch in name)
        ):
            raise ValueError("交接附件文件名包含非法路径字符")
        suffix = Path(name).suffix.lower()
        if suffix not in _HANDOFF_ATTACHMENT_EXTENSIONS:
            raise ValueError(f"交接附件不支持的格式：{suffix or '无后缀'}")
        if self.source_rel_path and (
            ".." in Path(self.source_rel_path).parts or self.source_rel_path.startswith("/")
        ):
            raise ValueError("交接附件来源路径非法")
        return self


class DraftHandoffPayload(BaseModel):
    """Canonical payload for both ephemeral preview and formal idempotent draft intake."""

    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    source_kind: SourceKind = "strategy_run"
    source_run_id: str = Field(min_length=1, max_length=160)
    source_version: str = Field(default="", max_length=120)
    source_snapshot_ref: str = Field(default="", max_length=200)
    source_title: str = Field(default="", max_length=200)
    source_route: str = Field(default="", max_length=300)
    request_id: str = Field(default="", max_length=128)
    save_as_new: bool = False
    workflow_id: str | None = Field(
        default=None,
        pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$",
        min_length=2,
        max_length=80,
    )
    space_type: Literal["personal", "team", "project"] = "personal"
    title: str = Field(default="", max_length=160)
    period: str = Field(default="", max_length=80)
    summary: str = Field(default="", max_length=4000)
    markdown: str = Field(default="", max_length=60000)
    sections: list[HandoffSectionInput] = Field(default_factory=list, max_length=40)
    citations: list[HandoffCitationInput] = Field(default_factory=list, max_length=64)
    attachments: list[HandoffAttachmentInput] = Field(default_factory=list, max_length=24)
    auto_attach_session_artifacts: bool = False
    universe_version: str = Field(default="", max_length=120)
    frozen_pool_snapshot: FrozenPoolSnapshotInput | None = None
    evidence_refs: list[EvidenceRefInput] = Field(default_factory=list, max_length=64)
    declared_gaps: list[DeclaredGapInput] = Field(default_factory=list, max_length=32)
    claim_versions: list[str] = Field(default_factory=list, max_length=40)
    data_as_of: str = Field(default="", max_length=64)
    expected_account_id: str | None = Field(default=None, max_length=80)
    # Optional source authorization envelope (checked fail-closed in addition to pluggable checker)
    source_owner_id: str | None = Field(default=None, max_length=80)
    source_space_type: Literal["personal", "team", "project"] = "personal"
    source_allowed_principals: list[str] = Field(default_factory=list, max_length=64)
    source_admin_access: Literal["explicit_only", "audit_metadata", "full"] = "explicit_only"
    source_revoked: bool = False
    verify_local_source: bool = False

    @model_validator(mode="after")
    def _validate_content_or_sections(self) -> DraftHandoffPayload:
        if not self.sections and not self.markdown.strip() and not self.summary.strip():
            raise ValueError("交接草稿至少需要提供 sections、markdown 或 summary 之一")
        return self


def _manager(request: Request):
    research = getattr(request.app.state, "research", None)
    manager = getattr(research, "report_workflows", None) if research is not None else None
    if manager is None:
        raise WorkflowError("报告工作流服务未就绪", "report_workflows_unavailable", 503)
    return manager


def resolve_request_principal(request: Request) -> PrincipalContext:
    """Resolve authenticated caller identity from server-owned context only."""
    raw_tenant_mode = os.environ.get("RWB_TENANT_MODE", "")
    if raw_tenant_mode not in {"", "0", "1"}:
        log.warning("report_handoff_tenant_mode_invalid")
        raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)
    if raw_tenant_mode == "1":
        actor = getattr(request.state, "report_primary_actor", None)
        authorize = getattr(request.state, "report_authorize", None)
        verified = bool(
            actor
            and actor == os.environ.get("RWB_TENANT_USER")
            and callable(authorize)
            and authorize() is True
        )
        return PrincipalContext(
            principal_id=actor or "__unidentified_tenant__",
            is_admin=verified,
            is_primary=verified,
            auth_source="tenant_gateway",
        )
    state_user = getattr(request.state, "user", None)
    if state_user is not None:
        uid = str(getattr(state_user, "id", "") or "").strip()
        if not uid:
            log.warning("report_handoff_principal_missing")
            raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)
        raw_groups = getattr(state_user, "groups", ()) or ()
        groups = tuple(str(g).strip() for g in raw_groups if str(g).strip())
        is_admin = bool(
            getattr(state_user, "is_admin", False) is True
            or str(getattr(state_user, "role", "")).strip().lower() == "admin"
        )
        raw_primary = getattr(state_user, "is_primary", None)
        if raw_primary is not None:
            is_primary: bool | None = raw_primary is True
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
    if resolver is not None:
        if not callable(resolver):
            log.warning("report_handoff_principal_missing")
            raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)
        resolved = resolver(request)
        if isinstance(resolved, PrincipalContext):
            return resolved
        if isinstance(resolved, dict) and str(resolved.get("principal_id") or "").strip():
            raw_primary = resolved.get("is_primary")
            return PrincipalContext(
                principal_id=str(resolved["principal_id"]).strip(),
                principal_groups=tuple(
                    str(g).strip()
                    for g in (resolved.get("principal_groups") or [])
                    if str(g).strip()
                ),
                is_admin=resolved.get("is_admin") is True,
                is_primary=raw_primary is True,
                auth_source="app_resolver",
            )
        log.warning("report_handoff_principal_missing")
        raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)

    tenant_env_present = any(
        (os.environ.get(name) or "").strip()
        for name in (
            "RWB_TENANT_USER",
            "RWB_TENANT_PRIMARY",
            "RWB_TENANT_SERVICE_ONLY",
            "RWB_TENANT_GATEWAY_KEY_FILE",
        )
    )
    research_service_only = (
        getattr(getattr(request.app.state, "research", None), "service_only", False) is True
    )
    if (
        not tenant_env_present
        and not research_service_only
        and getattr(request.app.state, "primary_user_id", None) is None
        and getattr(request.app.state, "pool", None) is None
    ):
        return PrincipalContext(
            principal_id="local_primary",
            is_admin=True,
            is_primary=True,
            auth_source="local_resident",
        )

    log.warning("report_handoff_principal_missing")
    raise WorkflowError("报告交接缺少可信账号身份", "handoff_identity_required", 403)


def require_explicit_user_action(request: Request) -> None:
    if request.headers.get(_EXPLICIT_USER_ACTION_HEADER) != "?1":
        raise WorkflowError(
            "保存正式报告草稿需要明确用户操作确认",
            "explicit_user_action_required",
            403,
        )


def _source_checker_from_request(request: Request) -> SourceAccessChecker:
    return _RequestSource(request)


@dataclass(frozen=True)
class _RequestSource:
    request: Request

    def __call__(self, *, principal, source_kind, source_run_id, source_version, snapshot):
        from .. import strategy_experiments as experiments

        checker = getattr(self.request.app.state, "report_source_access_checker", None)
        if callable(checker):
            decision = checker(
                principal=principal, source_kind=source_kind, source_run_id=source_run_id
            )
            if source_kind != "experiment":
                return decision
            if (decision.get("allowed") if isinstance(decision, dict) else decision) is not True:
                return False
        if source_kind in {"fingpt_session", "fingpt"}:
            if principal.is_primary is not True or principal.is_admin is not True:
                return False
            research = getattr(self.request.app.state, "research", None)
            orch = getattr(research, "fingpt_harness", None) if research is not None else None
            if orch is None:
                return False
            try:
                session_dir = orch.store.directory(source_run_id)
                return bool(session_dir and Path(session_dir).is_dir())
            except Exception:  # noqa: BLE001
                return False
        if source_kind != "experiment" or not source_version:
            return False
        actor = experiments.resolve_authorized_principal(self.request)
        if actor.subject != principal.principal_id:
            return False
        store = experiments._resolve_store(self.request)
        verdict = store.verify_experiment_access(
            principal=actor, experiment_id=source_run_id, frozen_version=source_version
        )
        if not (verdict.visible and verdict.valid):
            return False
        run = store.get_run(actor, source_run_id)
        locked = run["locked_inputs"]
        sample = locked["sample"]
        execution_id = locked["parameters"].get("watchlist_execution_id")
        if (
            not snapshot
            or not isinstance(execution_id, str)
            or not _WATCHLIST_EXECUTION_ID.fullmatch(execution_id)
            or execution_id == source_run_id
            or snapshot.get("execution_id") != execution_id
            or run.get("status") != "active"
            or run.get("frozen_version") != source_version
        ):
            return False
        return all(
            snapshot.get(k) == v
            for k, v in {
                "pool_id": sample["source_pool_id"],
                "snapshot_id": sample["pool_version"],
                "as_of": sample["frozen_at"],
                "members": [m["symbol"] for m in sample["members"]],
                "snapshot_sha256": sample["membership_sha256"],
                "source_contract": "watchlist_run_snapshot",
            }.items()
        )


def _pool_snapshot_checker_from_request(request: Request) -> PoolSnapshotChecker | None:
    if os.environ.get("RWB_TENANT_MODE") == "1":
        authorize = getattr(request.state, "report_authorize", None)

        def verify(*, principal, snapshot):
            return (
                principal.is_primary
                and principal.is_admin
                and principal.principal_id == getattr(request.state, "report_primary_actor", None)
                and callable(authorize)
                and authorize(snapshot=snapshot) is True
            )

        return verify
    checker = getattr(request.app.state, "report_pool_snapshot_checker", None)
    return checker if callable(checker) else None


def enforce_report_project_write_boundary(principal: PrincipalContext) -> None:
    """Mirror multiuser gateway primary-admin write boundary so ordinary members cannot bypass."""
    if (
        principal.is_primary is not True
        or principal.is_admin is not True
        or not principal.principal_id.strip()
    ):
        log.warning(
            "report_handoff_primary_admin_required",
            principal_id=principal.principal_id,
            auth_source=principal.auth_source,
        )
        raise WorkflowError(
            "当前网关策略限定仅主账号管理员可写入报告项目与正式草稿，普通成员不可绕过",
            "primary_administrator_required",
            403,
        )


_DATAHUB_CAPTURE_TOKEN_RE = re.compile(
    r"(?:^|[^a-z0-9])(?:datahub|capture_ref|datahub_capture|datahub-capture)(?:$|[^a-z0-9])"
    r"|(?:/captures/|^capture:|^capture_ref:|^datahub:|^rwb://datahub/)",
    re.IGNORECASE,
)


def _looks_like_datahub_capture(*values: str) -> bool:
    return any(bool(v and _DATAHUB_CAPTURE_TOKEN_RE.search(v)) for v in values)


def _looks_like_knowledge_claim(*values: str) -> bool:
    for v in values:
        low = (v or "").strip().lower()
        if low in {"knowledge", "knowledge_original", "kb_original", "knowledge_evidence"}:
            return True
    return False


def _validate_citations_evidence_boundary(payload: DraftHandoffPayload) -> None:
    all_citations = list(payload.citations)
    for sec in payload.sections:
        all_citations.extend(sec.citations)
    for cit in all_citations:
        if _looks_like_knowledge_claim(cit.source_kind) and _looks_like_datahub_capture(
            cit.source_id, cit.source_label, cit.source_version
        ):
            log.warning(
                "report_handoff_citation_datahub_capture_as_kb_rejected",
                source_kind=cit.source_kind,
            )
            raise WorkflowError(
                "DataHub 的 capture_ref 不能用作知识库原件，请分别按抓取快照与知识库原件登记",
                "datahub_capture_not_knowledge_original",
                422,
            )


def _validate_and_partition_evidence(
    evidence_refs: list[EvidenceRefInput],
) -> tuple[list[dict[str, Any]], list[dict[str, Any]], list[dict[str, Any]]]:
    """Enforce that DataHub capture_ref is NEVER accepted or labeled as a Knowledge original."""
    knowledge_originals: list[dict[str, Any]] = []
    datahub_captures: list[dict[str, Any]] = []
    other_evidence: list[dict[str, Any]] = []

    for ref in evidence_refs:
        is_datahub_capture = (
            ref.origin_kind == "datahub_capture"
            or bool(ref.capture_ref)
            or _looks_like_datahub_capture(
                ref.evidence_id, ref.source_kind, ref.source_ref, ref.capture_ref, ref.label
            )
        )
        claims_knowledge_original = (
            ref.origin_kind == "knowledge_original"
            or ref.as_knowledge_original
            or _looks_like_knowledge_claim(ref.source_kind)
        )
        if claims_knowledge_original and is_datahub_capture:
            log.warning(
                "report_handoff_datahub_capture_as_kb_rejected",
                evidence_id=ref.evidence_id,
            )
            raise WorkflowError(
                "DataHub 的 capture_ref 不能用作知识库原件，请分别按抓取快照与知识库原件登记",
                "datahub_capture_not_knowledge_original",
                422,
            )
        if ref.origin_kind == "knowledge_original" and not (ref.source_ref or ref.sha256):
            raise WorkflowError(
                "知识库原件引用必须提供可核验的 source_ref 或 sha256",
                "knowledge_original_locator_required",
                422,
            )

        item = {
            "evidence_id": ref.evidence_id,
            "origin_kind": ref.origin_kind,
            "source_kind": ref.source_kind or ref.origin_kind,
            "source_ref": ref.source_ref,
            "capture_ref": ref.capture_ref,
            "sha256": ref.sha256,
            "as_of": ref.as_of,
            "label": ref.label,
            "usable_as_knowledge_original": bool(
                ref.origin_kind == "knowledge_original" and not is_datahub_capture
            ),
        }
        if ref.origin_kind == "knowledge_original":
            knowledge_originals.append(item)
        elif ref.origin_kind == "datahub_capture" or is_datahub_capture:
            item["usable_as_knowledge_original"] = False
            datahub_captures.append(item)
        else:
            other_evidence.append(item)

    return knowledge_originals, datahub_captures, other_evidence


def _verify_frozen_pool_snapshot(
    snapshot: FrozenPoolSnapshotInput | None,
    *,
    principal: PrincipalContext,
    pool_checker: PoolSnapshotChecker | None = None,
) -> dict[str, Any] | None:
    if snapshot is None:
        return None
    if pool_checker is None:
        raise WorkflowError("冻结池缺少权威执行核验", "handoff_pool_snapshot_denied", 403)
    try:
        verdict = pool_checker(principal=principal, snapshot=snapshot.model_dump(mode="json"))
    except WorkflowError:
        raise
    except Exception as exc:
        log.warning(
            "report_handoff_pool_snapshot_checker_failed",
            pool_id=snapshot.pool_id,
            error_type=type(exc).__name__,
        )
        raise WorkflowError(
            "冻结观察池快照核验失败，已拒绝交接",
            "handoff_pool_snapshot_denied",
            403,
        ) from exc
    allowed = verdict.get("allowed") if isinstance(verdict, dict) else verdict
    if allowed is not True:
        code = (
            str(verdict.get("code") or "handoff_pool_snapshot_denied")
            if isinstance(verdict, dict)
            else "handoff_pool_snapshot_denied"
        )
        raise WorkflowError("冻结观察池快照无权访问或校验未通过", code, 403)
    return {
        "pool_id": snapshot.pool_id,
        "snapshot_id": snapshot.snapshot_id,
        "as_of": snapshot.as_of,
        "members": list(snapshot.members),
        "member_count": len(snapshot.members),
        "snapshot_sha256": snapshot.snapshot_sha256,
        "source_contract": snapshot.source_contract,
        "execution_id": snapshot.execution_id,
    }


def _collect_handoff_gaps(
    payload: DraftHandoffPayload,
    *,
    frozen_pool: dict[str, Any] | None,
    knowledge_originals: list[dict[str, Any]],
    datahub_captures: list[dict[str, Any]],
) -> list[dict[str, str]]:
    gaps: list[dict[str, str]] = [
        {"code": g.code, "detail": g.detail, "severity": g.severity} for g in payload.declared_gaps
    ]
    if frozen_pool is None:
        if payload.universe_version:
            gaps.append(
                {
                    "code": "frozen_pool_members_missing",
                    "detail": (
                        f"已声明观察池版本 {payload.universe_version}，但未附带可信冻结成员快照"
                    ),
                    "severity": "warning",
                }
            )
        else:
            gaps.append(
                {
                    "code": "frozen_pool_snapshot_absent",
                    "detail": "本次草稿交接未附带冻结观察池成员快照",
                    "severity": "info",
                }
            )
    if not knowledge_originals:
        if datahub_captures:
            gaps.append(
                {
                    "code": "knowledge_original_missing",
                    "detail": (
                        "当前仅附带 DataHub capture_ref 抓取快照，缺少可核验的知识库原件"
                        "（capture_ref 不可替代知识库原件）"
                    ),
                    "severity": "warning",
                }
            )
        else:
            gaps.append(
                {
                    "code": "knowledge_original_missing",
                    "detail": "本次草稿交接未附带知识库原件引用",
                    "severity": "info",
                }
            )
    return gaps


def _ledger_path(manager) -> Path:
    return Path(manager.catalog.root).parent / "report-handoffs" / "draft-index.json"


def _load_ledger(manager, *, request_key: str | None = None) -> dict[str, Any]:
    # The catalog may have committed a draft just before the ledger replacement.
    ledger = _read_ledger(manager)
    repaired = False
    for run_id, row in manager.catalog.data["runs"].items():
        meta = row.get("source_handoff")
        if not meta:
            if row.get("trigger") == "handoff" and request_key is not None:
                pending = row.get("handoff_pending")
                if not pending or pending == request_key:
                    log.warning("report_handoff_dispatch_incomplete", run_id=run_id)
                    raise WorkflowError(
                        "交接写入中断，需核对原草稿", "handoff_dispatch_incomplete", 503
                    )
            continue
        key = _account_request_key(meta["account_id"], meta["request_id"])
        entry = ledger["entries"].get(key)
        if entry is not None:
            if (
                entry.get("run_id") != run_id
                or entry.get("payload_sha256") != meta["payload_sha256"]
            ):
                raise WorkflowError("草稿交接账本与目录不一致", "handoff_ledger_unavailable", 503)
            continue
        ledger["entries"][key] = {
            "ledger_key": key,
            "run_id": run_id,
            **{
                field: meta[field]
                for field in (
                    "account_id",
                    "request_id",
                    "source_kind",
                    "source_run_id",
                    "source_version",
                    "workflow_id",
                    "save_as_new",
                    "payload_sha256",
                    "created_at",
                )
            },
        }
        repaired = True
    if repaired:
        _save_ledger(manager, ledger)
        log.info("report_handoff_ledger_repaired")
    return ledger


def _read_ledger(manager) -> dict[str, Any]:
    path = _ledger_path(manager)
    if not path.is_file():
        return {"schema_version": 1, "entries": {}}
    try:
        loaded = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        log.error("report_handoff_ledger_corrupt", error_type=type(exc).__name__)
        raise WorkflowError(
            "草稿交接幂等账本不可读取，已拒绝操作以防止重复创建草稿",
            "handoff_ledger_unavailable",
            503,
        ) from exc
    if (
        not isinstance(loaded, dict)
        or loaded.get("schema_version") != 1
        or not isinstance(loaded.get("entries"), dict)
    ):
        log.error("report_handoff_ledger_invalid_schema")
        raise WorkflowError(
            "草稿交接幂等账本结构异常，已拒绝操作以防止重复创建草稿",
            "handoff_ledger_unavailable",
            503,
        )
    return loaded


def _save_ledger(manager, payload: dict[str, Any]) -> None:
    path = _ledger_path(manager)
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    raw = (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    fd, tmp_name = tempfile.mkstemp(prefix=".handoff-", suffix=".json", dir=str(path.parent))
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


def _account_request_key(account_id: str, request_id: str) -> str:
    canonical = json.dumps([account_id, request_id], ensure_ascii=False, separators=(",", ":"))
    return hashlib.sha256(canonical.encode("utf-8")).hexdigest()


def _payload_fingerprint(payload: DraftHandoffPayload) -> str:
    canonical_obj = {
        "source_kind": payload.source_kind,
        "source_run_id": payload.source_run_id,
        "source_version": payload.source_version,
        "source_snapshot_ref": payload.source_snapshot_ref,
        "source_title": payload.source_title,
        "source_route": payload.source_route,
        "save_as_new": payload.save_as_new,
        "workflow_id": payload.workflow_id or "",
        "space_type": payload.space_type,
        "title": payload.title,
        "period": payload.period,
        "summary": payload.summary,
        "markdown": payload.markdown,
        "sections": [sec.model_dump(mode="json") for sec in payload.sections],
        "citations": [cit.model_dump(mode="json") for cit in payload.citations],
        "universe_version": payload.universe_version,
        "frozen_pool_snapshot": (
            payload.frozen_pool_snapshot.model_dump(mode="json")
            if payload.frozen_pool_snapshot is not None
            else None
        ),
        "evidence_refs": [ev.model_dump(mode="json") for ev in payload.evidence_refs],
        "declared_gaps": [g.model_dump(mode="json") for g in payload.declared_gaps],
        "claim_versions": list(payload.claim_versions),
        "data_as_of": payload.data_as_of,
    }
    if payload.attachments:
        canonical_obj["attachments"] = [
            {
                "filename": att.filename,
                "kind": att.kind,
                "source_rel_path": att.source_rel_path,
                "title": att.title,
                "content_sha256": (
                    hashlib.sha256(
                        (att.content_text or att.content_base64).encode("utf-8")
                    ).hexdigest()
                    if (att.content_text or att.content_base64)
                    else ""
                ),
            }
            for att in payload.attachments
        ]
    if payload.auto_attach_session_artifacts:
        canonical_obj["auto_attach_session_artifacts"] = True
    encoded = json.dumps(canonical_obj, ensure_ascii=False, sort_keys=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("utf-8")).hexdigest()


def _classify_attachment_kind(filename: str, declared_kind: str = "artifact") -> str:
    lower = filename.lower()
    if lower.endswith(".chart.json"):
        return "chart_json"
    if lower.endswith((".xlsx", ".xls", ".xlsm")):
        return "excel"
    if lower.endswith((".csv", ".tsv")):
        return "csv"
    if lower.endswith((".png", ".svg", ".jpg", ".jpeg")):
        return "image"
    return declared_kind or "artifact"


def _resolve_handoff_attachments(
    manager,
    payload: DraftHandoffPayload,
) -> list[dict[str, Any]]:
    """Resolve explicit & FinGPT workspace (.chart.json / .xlsx) attachments safely."""
    resolved: list[dict[str, Any]] = []
    seen_names: set[str] = set()
    service = getattr(manager, "service", None)
    orch = getattr(service, "fingpt_harness", None) if service is not None else None
    ws = None
    if (
        payload.source_kind in {"fingpt_session", "fingpt"}
        and orch is not None
        and payload.source_run_id
    ):
        try:
            from ..fingpt_harness.workspace import SessionWorkspace

            sdir = orch.store.directory(payload.source_run_id)
            if sdir and Path(sdir).is_dir():
                ws = SessionWorkspace(payload.source_run_id, sdir)
        except Exception as exc:  # noqa: BLE001
            log.warning(
                "report_handoff_fingpt_workspace_unavailable",
                source_run_id=payload.source_run_id,
                error_type=type(exc).__name__,
            )

    def _dedupe_name(raw_name: str) -> str:
        base_name = Path(raw_name).name.strip()
        if base_name.lower() == "report.docx":
            base_name = f"attached-{base_name}"
        candidate = base_name
        idx = 2
        while candidate in seen_names:
            if base_name.lower().endswith(".chart.json"):
                stem = base_name[: -len(".chart.json")]
                candidate = f"{stem}-{idx}.chart.json"
            else:
                p = Path(base_name)
                candidate = f"{p.stem}-{idx}{p.suffix}"
            idx += 1
        seen_names.add(candidate)
        return candidate

    def _add_attachment(
        filename: str,
        raw_bytes: bytes,
        *,
        kind: str = "artifact",
        title: str = "",
        source_rel_path: str = "",
    ) -> None:
        if len(resolved) >= _MAX_HANDOFF_ATTACHMENTS:
            return
        if not raw_bytes or len(raw_bytes) > _MAX_HANDOFF_ATTACHMENT_BYTES:
            return
        final_name = _dedupe_name(filename)
        final_kind = _classify_attachment_kind(final_name, kind)
        if final_kind == "chart_json":
            try:
                parsed = json.loads(raw_bytes.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise TypeError("chart spec must be a JSON object")
            except (UnicodeDecodeError, ValueError, TypeError) as exc:
                raise WorkflowError(
                    f"交互图表附件 {final_name} 不是合法的 JSON 规格",
                    "invalid_chart_attachment",
                    422,
                ) from exc
        resolved.append(
            {
                "filename": final_name,
                "kind": final_kind,
                "title": title or final_name,
                "source_rel_path": source_rel_path,
                "size_bytes": len(raw_bytes),
                "sha256": hashlib.sha256(raw_bytes).hexdigest(),
                "bytes": raw_bytes,
            }
        )

    for att in payload.attachments:
        raw_bytes = b""
        if att.content_base64:
            try:
                raw_bytes = base64.b64decode(att.content_base64, validate=True)
            except (binascii.Error, ValueError) as exc:
                raise WorkflowError(
                    f"附件 {att.filename} 的 Base64 编码无效",
                    "invalid_attachment_encoding",
                    422,
                ) from exc
        elif att.content_text:
            raw_bytes = att.content_text.encode("utf-8")
        elif att.source_rel_path and ws is not None:
            try:
                target = ws.resolve_safe_path(att.source_rel_path, must_exist=True)
                raw_bytes = target.read_bytes()
            except Exception as exc:  # noqa: BLE001
                log.warning(
                    "report_handoff_attachment_read_skipped",
                    source_run_id=payload.source_run_id,
                    rel_path=att.source_rel_path,
                    error_type=type(exc).__name__,
                )
                continue
        if raw_bytes:
            _add_attachment(
                att.filename,
                raw_bytes,
                kind=att.kind,
                title=att.title,
                source_rel_path=att.source_rel_path,
            )

    if payload.auto_attach_session_artifacts and ws is not None:
        existing_rel = {item["source_rel_path"] for item in resolved if item.get("source_rel_path")}
        try:
            ws_files = ws.list_files()
        except Exception:  # noqa: BLE001
            ws_files = []
        for file_item in ws_files:
            if len(resolved) >= _MAX_HANDOFF_ATTACHMENTS:
                break
            rel = str(file_item.get("path") or "")
            name = str(file_item.get("name") or "")
            lower = name.lower()
            if not rel or rel in existing_rel:
                continue
            if not lower.endswith((".chart.json", ".xlsx")):
                continue
            try:
                target = ws.resolve_safe_path(rel, must_exist=True)
                raw_bytes = target.read_bytes()
            except Exception as exc:  # noqa: BLE001
                log.debug(
                    "report_handoff_auto_attachment_skipped",
                    source_run_id=payload.source_run_id,
                    rel_path=rel,
                    error_type=type(exc).__name__,
                )
                continue
            _add_attachment(
                name,
                raw_bytes,
                kind="chart_json" if lower.endswith(".chart.json") else "excel",
                title=str(file_item.get("title") or name),
                source_rel_path=rel,
            )

    return resolved


def _resolve_source_route(payload: DraftHandoffPayload) -> str:
    if payload.source_route:
        return payload.source_route
    template = SOURCE_KIND_ROUTES.get(payload.source_kind, "#/strategy?run={source_run_id}")
    return template.format(source_run_id=payload.source_run_id)


def _verify_principal_match(principal: PrincipalContext, expected_account_id: str | None) -> None:
    if (
        expected_account_id is not None
        and expected_account_id.strip()
        and expected_account_id.strip() != principal.principal_id
    ):
        log.warning(
            "report_handoff_account_mismatch",
            auth_source=principal.auth_source,
        )
        raise WorkflowError(
            "请求账号与当前已认证身份不一致",
            "handoff_account_mismatch",
            403,
        )


def _check_local_source_record(
    manager,
    *,
    principal: PrincipalContext,
    source_kind: str,
    source_run_id: str,
    require_exists: bool,
) -> None:
    """Optionally validate local store source existence and ownership when present."""
    service = getattr(manager, "service", None)
    if service is None:
        if require_exists:
            raise WorkflowError("来源记录不存在或不可访问", "handoff_source_not_found", 404)
        return

    found_record: dict[str, Any] | None = None
    try:
        if source_kind in {"strategy_run", "experiment"}:
            from ..strategy_validation.storage import StrategyStore

            listing = StrategyStore(service.store.root).list()
            for row in listing.get("runs") or []:
                if isinstance(row, dict) and str(row.get("id") or "") == source_run_id:
                    found_record = row
                    break
        elif source_kind == "dossier":
            dossiers = getattr(service, "dossiers", None)
            if dossiers is not None:
                for row in dossiers.list(include_archived=False, limit=200).get("items") or []:
                    if isinstance(row, dict) and str(row.get("id") or "") == source_run_id:
                        found_record = row
                        break
        elif source_kind == "observation":
            assets = getattr(service, "asset_workspace", None)
            if assets is not None:
                for row in assets.list_observations():
                    if isinstance(row, dict) and str(row.get("id") or "") == source_run_id:
                        found_record = row
                        break
        elif source_kind in {"fingpt_session", "fingpt"}:
            orch = getattr(service, "fingpt_harness", None)
            if orch is not None:
                sdir = orch.store.directory(source_run_id)
                if sdir and Path(sdir).is_dir():
                    found_record = {"id": source_run_id, "owner_id": principal.principal_id}
    except (OSError, ValueError, TypeError, KeyError, AttributeError, RuntimeError) as exc:
        log.warning(
            "report_handoff_local_source_check_error",
            source_kind=source_kind,
            error_type=type(exc).__name__,
        )
        if require_exists:
            raise WorkflowError(
                "来源记录核验失败，已拒绝交接", "handoff_source_unavailable", 403
            ) from exc
        return

    if found_record is None:
        if require_exists:
            raise WorkflowError("来源记录不存在或不可访问", "handoff_source_not_found", 404)
        return

    if bool(found_record.get("revoked")):
        raise WorkflowError("所引用来源授权已撤销，拒绝访问", "handoff_source_revoked", 403)
    rec_owner = str(found_record.get("owner_id") or found_record.get("account_id") or "").strip()
    if rec_owner and rec_owner != principal.principal_id:
        rec_space = str(found_record.get("space_type") or "personal")
        rec_admin_access = str(found_record.get("admin_personal_access") or "explicit_only")
        admin_allowed = principal.is_admin and (
            rec_space != "personal" or rec_admin_access == "full"
        )
        if not admin_allowed:
            raise WorkflowError("无权访问该来源记录", "handoff_source_denied", 403)


def verify_source_authorization(
    manager,
    *,
    principal: PrincipalContext,
    source_kind: str,
    source_run_id: str,
    source_version: str = "",
    snapshot: dict | None = None,
    source_revoked: bool = False,
    source_owner_id: str | None = None,
    source_space_type: str = "personal",
    source_allowed_principals: list[str] | None = None,
    source_admin_access: str = "explicit_only",
    verify_local_source: bool = False,
    source_checker: SourceAccessChecker | None = None,
) -> None:
    """Fail-closed source authorization; never echoes restricted titles or contents."""
    if source_revoked:
        log.warning(
            "report_handoff_source_revoked",
            source_kind=source_kind,
            principal_id=principal.principal_id,
        )
        raise WorkflowError("所引用来源授权已撤销，拒绝访问", "handoff_source_revoked", 403)

    if source_checker is not None:
        try:
            context = (
                {"source_version": source_version, "snapshot": snapshot}
                if isinstance(source_checker, _RequestSource)
                else {}
            )
            verdict = source_checker(
                **context,
                principal=principal,
                source_kind=source_kind,
                source_run_id=source_run_id,
            )
        except WorkflowError:
            raise
        except Exception as exc:
            log.warning(
                "report_handoff_source_checker_failed",
                source_kind=source_kind,
                error_type=type(exc).__name__,
            )
            raise WorkflowError(
                "来源授权核验未通过，拒绝访问", "handoff_source_denied", 403
            ) from exc

        allowed = verdict.get("allowed") if isinstance(verdict, dict) else verdict
        if allowed is not True:
            code = (
                str(verdict.get("code") or "handoff_source_denied")
                if isinstance(verdict, dict)
                else "handoff_source_denied"
            )
            log.warning(
                "report_handoff_source_denied",
                source_kind=source_kind,
                principal_id=principal.principal_id,
                code=code,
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
            log.warning(
                "report_handoff_cross_account_source_denied",
                source_kind=source_kind,
                principal_id=principal.principal_id,
            )
            raise WorkflowError("无权访问所引用来源或来源授权已撤销", "handoff_source_denied", 403)

    if source_kind == "experiment" and isinstance(source_checker, _RequestSource):
        return
    _check_local_source_record(
        manager,
        principal=principal,
        source_kind=source_kind,
        source_run_id=source_run_id,
        require_exists=verify_local_source,
    )


def _verify_stored_pool_snapshot(
    handoff: dict[str, Any] | None,
    *,
    principal: PrincipalContext,
    pool_checker: PoolSnapshotChecker | None,
) -> None:
    if not isinstance(handoff, dict):
        return
    raw_pool = handoff.get("frozen_pool_snapshot")
    if not isinstance(raw_pool, dict):
        return
    if pool_checker is None:
        raise WorkflowError("冻结池缺少权威执行核验", "handoff_pool_snapshot_denied", 403)
    try:
        verdict = pool_checker(principal=principal, snapshot=copy.deepcopy(raw_pool))
    except WorkflowError:
        raise
    except Exception as exc:
        log.warning(
            "report_handoff_stored_pool_checker_failed",
            error_type=type(exc).__name__,
        )
        raise WorkflowError(
            "冻结观察池快照核验失败，已拒绝访问",
            "handoff_pool_snapshot_denied",
            403,
        ) from exc
    allowed = verdict.get("allowed") if isinstance(verdict, dict) else verdict
    if allowed is not True:
        code = (
            str(verdict.get("code") or "handoff_pool_snapshot_denied")
            if isinstance(verdict, dict)
            else "handoff_pool_snapshot_denied"
        )
        raise WorkflowError("冻结观察池快照无权访问或授权已撤销", code, 403)


def verify_workflow_write_access(
    manager,
    workflow_id: str,
    *,
    principal: PrincipalContext,
) -> None:
    """Ensure caller has edit/create permission on an existing target report project without existence oracle."""
    if workflow_id not in manager.catalog.data.get("workflows", {}):
        raise WorkflowError("无权向目标报告项目写入草稿", "handoff_workflow_denied", 403)
    policy = collaboration_acl._policy_for_workflow(manager, workflow_id)
    owner_id = str(policy.get("owner_id") or "")
    if principal.principal_id == owner_id:
        return
    if principal.is_admin and (
        policy.get("space_type") != "personal" or policy.get("admin_personal_access") == "full"
    ):
        return
    if policy.get("space_type") in {"team", "project"}:
        groups = set(principal.principal_groups)
        is_member = any(
            (m.get("principal_type") == "user" and m.get("principal_id") == principal.principal_id)
            or (m.get("principal_type") == "group" and m.get("principal_id") in groups)
            for m in (policy.get("members") or [])
        )
        default_actions = list(policy.get("default_member_actions") or [])
        if is_member and "edit" in default_actions:
            return
    log.warning(
        "report_handoff_workflow_denied",
        workflow_id=workflow_id,
        principal_id=principal.principal_id,
    )
    raise WorkflowError("无权向目标报告项目写入草稿", "handoff_workflow_denied", 403)


def _initialize_workflow_policy(
    manager,
    workflow_id: str,
    *,
    owner_id: str,
    space_type: Literal["personal", "team", "project"],
) -> None:
    with collaboration_acl._STORE_LOCK:
        store = collaboration_acl._load_store(manager)
        if workflow_id not in store["policies"]:
            store["policies"][workflow_id] = {
                "workflow_id": workflow_id,
                "space_type": space_type,
                "owner_id": owner_id,
                "admin_personal_access": "explicit_only",
                "default_member_actions": ["read"],
                "members": [],
                "updated_at": time.time(),
            }
            collaboration_acl._save_store(manager, store)


def _normalize_sections(payload: DraftHandoffPayload) -> list[dict[str, Any]]:
    normalized: list[dict[str, Any]] = []
    if payload.sections:
        for idx, sec in enumerate(payload.sections):
            normalized.append(
                {
                    "id": sec.id or f"sec_{idx + 1}",
                    "heading": sec.heading,
                    "text": sec.effective_text or f"围绕「{sec.heading}」补充分析与结论。",
                    "citations": [c.model_dump(mode="json") for c in sec.citations],
                }
            )
    elif payload.markdown.strip():
        # Split markdown by top-level headings when sections are not pre-structured
        current_heading = "核心结论与策略摘要"
        current_lines: list[str] = []
        idx = 0
        for raw_line in payload.markdown.splitlines():
            heading_match = re.match(r"^(#{1,4})\s+(.+)$", raw_line.strip())
            if heading_match:
                if current_lines:
                    idx += 1
                    normalized.append(
                        {
                            "id": f"sec_{idx}",
                            "heading": current_heading,
                            "text": "\n".join(current_lines).strip(),
                            "citations": [],
                        }
                    )
                    current_lines = []
                current_heading = heading_match.group(2).strip()
            else:
                current_lines.append(raw_line)
        if current_lines or not normalized:
            idx += 1
            normalized.append(
                {
                    "id": f"sec_{idx}",
                    "heading": current_heading,
                    "text": "\n".join(current_lines).strip() or payload.summary.strip(),
                    "citations": [],
                }
            )
    else:
        normalized.append(
            {
                "id": "sec_1",
                "heading": "核心结论",
                "text": payload.summary.strip(),
                "citations": [],
            }
        )
    return normalized


def _build_handoff_docx_and_citations(
    payload: DraftHandoffPayload,
    *,
    title: str,
    period: str,
    sections: list[dict[str, Any]],
) -> tuple[bytes, list[dict[str, Any]]]:
    document = DocxDocument()
    document.add_heading(title, level=1)

    source_label = SOURCE_KIND_LABELS.get(payload.source_kind, payload.source_kind)
    meta_parts = [
        f"报告期：{period}",
        f"来源：{source_label}（{payload.source_run_id}）",
    ]
    if payload.source_version:
        meta_parts.append(f"来源版本：{payload.source_version}")
    if payload.data_as_of:
        meta_parts.append(f"数据截止：{payload.data_as_of}")
    if payload.universe_version:
        meta_parts.append(f"观察池版本：{payload.universe_version}")
    document.add_paragraph(" ｜ ".join(meta_parts))

    if payload.summary.strip():
        document.add_heading("执行摘要", level=2)
        document.add_paragraph(payload.summary.strip())

    # Track paragraph text per section to map object_ids deterministically after render
    section_para_texts: list[tuple[dict[str, Any], list[str]]] = []
    for sec in sections:
        document.add_heading(sec["heading"], level=2)
        para_lines = [line.strip() for line in sec["text"].splitlines() if line.strip()]
        if not para_lines:
            para_lines = [f"围绕「{sec['heading']}」展开分析。"]
        for line in para_lines:
            document.add_paragraph(line)
        section_para_texts.append((sec, para_lines))

    buffer = io.BytesIO()
    document.save(buffer)
    raw_docx = buffer.getvalue()
    parsed = OfficeDocument("report.docx", raw_docx)

    # Map structured citations to real OfficeDocument object_ids, skipping title/meta/summary header paragraphs
    header_para_count = 2 + (2 if payload.summary.strip() else 0)
    citations: list[dict[str, Any]] = []
    text_items = [
        (oid, str(item.get("value") or "").strip())
        for oid, item in parsed.items.items()
        if item.get("kind") == "text"
    ]
    used_cursor = min(header_para_count, len(text_items))
    for sec, para_lines in section_para_texts:
        matched_oid = ""
        first_para = para_lines[0] if para_lines else ""
        for idx in range(used_cursor, len(text_items)):
            oid, val = text_items[idx]
            if first_para and val == first_para:
                matched_oid = oid
                used_cursor = idx + 1
                break
        for cit in sec.get("citations") or []:
            citations.append(
                {
                    "citation_id": f"cit_{uuid.uuid4().hex[:10]}",
                    "filename": "report.docx",
                    "object_id": matched_oid,
                    "target_kind": cit.get("target_kind")
                    or ("paragraph" if matched_oid else "report_level"),
                    "section_label": sec["heading"],
                    "source_kind": cit.get("source_kind") or payload.source_kind,
                    "source_id": cit.get("source_id") or payload.source_run_id,
                    "source_version": cit.get("source_version") or payload.source_version,
                    "source_label": cit.get("source_label")
                    or payload.source_title
                    or sec["heading"],
                    "metric_key": cit.get("metric_key") or "",
                    "captured_value": cit.get("captured_value") or "",
                    "captured_unit": cit.get("captured_unit") or "",
                    "captured_at": cit.get("captured_at") or payload.data_as_of,
                    "status": "active",
                }
            )

    for top_cit in payload.citations:
        citations.append(
            {
                "citation_id": f"cit_{uuid.uuid4().hex[:10]}",
                "filename": "report.docx",
                "object_id": "",
                "target_kind": "report_level",
                "section_label": "整份报告",
                "source_kind": top_cit.source_kind,
                "source_id": top_cit.source_id,
                "source_version": top_cit.source_version or payload.source_version,
                "source_label": top_cit.source_label or payload.source_title,
                "metric_key": top_cit.metric_key,
                "captured_value": top_cit.captured_value,
                "captured_unit": top_cit.captured_unit,
                "captured_at": top_cit.captured_at or payload.data_as_of,
                "status": "active",
            }
        )

    return raw_docx, citations


def _can_read_report(manager, row: dict[str, Any], principal: PrincipalContext) -> bool:
    """Evaluate current report rights without modifying catalog data or reading artifacts."""
    decision = collaboration_acl.evaluate_run_access(
        manager,
        copy.deepcopy(row),
        principal_id=principal.principal_id,
        principal_groups=list(principal.principal_groups),
        is_admin=principal.is_admin,
        action="read",
        resource_scope="report_body",
        include_excerpts=False,
    )
    return decision.get("allowed") is True


def _format_handoff_response(
    manager,
    row: dict[str, Any],
    *,
    created: bool,
    idempotent_replay: bool,
) -> dict[str, Any]:
    public = manager.runtime.public_run(row)
    handoff = copy.deepcopy(row.get("source_handoff") or {})
    run_id = str(row["id"])
    workflow_id = str(row["workflow_id"])
    final_status = str(public.get("finalization_status") or "pending")
    delivery_status = str(public.get("delivery_status") or "pending")
    return {
        "draft_id": run_id,
        "run_id": run_id,
        "workflow_id": workflow_id,
        "period": str(public.get("period_label") or ""),
        "title": str(handoff.get("title") or ""),
        "status": str(public.get("status") or "editing"),
        "finalization_status": final_status,
        "delivery_status": delivery_status,
        "approved": final_status == "finalized",
        "sent": delivery_status in {"delivered", "sent"},
        "auto_delivery_triggered": False,
        "persisted": True,
        "in_formal_report_list": True,
        "created": created,
        "idempotent_replay": idempotent_replay,
        "editor_url": f"#/reports?run={run_id}&workflow={workflow_id}",
        "studio_url": f"#/reports/{workflow_id}?tab=production&view=edit&run={run_id}",
        "attached_artifacts": list(handoff.get("attached_artifacts") or []),
        "source_handoff": handoff,
        "has_gaps": bool(handoff.get("has_gaps", False)),
        "gaps": list(handoff.get("gaps") or []),
        "citations_count": len(row.get("source_citations") or []),
        "updated_at": public.get("updated_at"),
    }


def preview_handoff_draft(
    manager,
    payload: DraftHandoffPayload,
    *,
    principal: PrincipalContext,
    source_checker: SourceAccessChecker | None = None,
    pool_checker: PoolSnapshotChecker | None = None,
) -> dict[str, Any]:
    """Generate an ephemeral preview without persisting any workflow, run, or report-list entry."""
    _verify_principal_match(principal, payload.expected_account_id)
    _validate_citations_evidence_boundary(payload)
    knowledge_originals, datahub_captures, other_evidence = _validate_and_partition_evidence(
        payload.evidence_refs
    )
    catalog_guard = manager.catalog._exclusive() if payload.workflow_id else nullcontext()
    with catalog_guard, _experiment_guard(source_checker, payload.source_kind == "experiment"):
        pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
        frozen_pool = _verify_frozen_pool_snapshot(
            payload.frozen_pool_snapshot, principal=principal, pool_checker=pool_checker
        )
        verify_source_authorization(
            manager,
            principal=principal,
            source_kind=payload.source_kind,
            source_run_id=payload.source_run_id,
            source_version=payload.source_version,
            snapshot=frozen_pool,
            source_revoked=payload.source_revoked,
            source_owner_id=payload.source_owner_id,
            source_space_type=payload.source_space_type,
            source_allowed_principals=payload.source_allowed_principals,
            source_admin_access=payload.source_admin_access,
            verify_local_source=payload.verify_local_source,
            source_checker=source_checker,
        )
        if payload.workflow_id:
            verify_workflow_write_access(manager, payload.workflow_id, principal=principal)

        period = payload.period or time.strftime("%Y-%m-%d")
        source_label = SOURCE_KIND_LABELS.get(payload.source_kind, payload.source_kind)
        title = payload.title or payload.source_title or f"{source_label}草稿（{period}）"
        sections = _normalize_sections(payload)
        gaps = _collect_handoff_gaps(
            payload,
            frozen_pool=frozen_pool,
            knowledge_originals=knowledge_originals,
            datahub_captures=datahub_captures,
        )
        md_parts = [f"# {title}"]
        if payload.summary:
            md_parts.append(f"\n## 执行摘要\n\n{payload.summary}")
        for sec in sections:
            md_parts.append(f"\n## {sec['heading']}\n\n{sec['text']}")

        return {
            "preview_id": f"prev_{uuid.uuid4().hex[:12]}",
            "persisted": False,
            "in_formal_report_list": False,
            "approved": False,
            "sent": False,
            "auto_delivery_triggered": False,
            "account_id": principal.principal_id,
            "title": title,
            "period": period,
            "workflow_id": payload.workflow_id,
            "sections": sections,
            "markdown_preview": "\n".join(md_parts).strip(),
            "provenance": {
                "source_kind": payload.source_kind,
                "source_run_id": payload.source_run_id,
                "source_version": payload.source_version,
                "source_snapshot_ref": payload.source_snapshot_ref,
                "source_route": _resolve_source_route(payload),
                "universe_version": payload.universe_version
                or (frozen_pool["snapshot_id"] if frozen_pool else ""),
                "frozen_pool_snapshot": frozen_pool,
                "knowledge_originals": knowledge_originals,
                "datahub_captures": datahub_captures,
                "other_evidence": other_evidence,
                "claim_versions": list(payload.claim_versions),
                "data_as_of": payload.data_as_of,
            },
            "has_gaps": bool(gaps),
            "gaps": gaps,
            "generated_at": time.time(),
        }


def _unique_period_label(manager, workflow_id: str, base_period: str) -> str:
    existing = {
        str(r.get("period_label") or "")
        for r in manager.catalog.data["runs"].values()
        if r.get("workflow_id") == workflow_id
    }
    if base_period not in existing:
        return base_period
    idx = 2
    while True:
        candidate = f"{base_period} #{idx}"
        if candidate not in existing:
            return candidate
        idx += 1


def _remove_workflow_policy_best_effort(manager, workflow_id: str) -> None:
    with collaboration_acl._STORE_LOCK:
        store = collaboration_acl._load_store(manager)
        if workflow_id in store["policies"]:
            store["policies"].pop(workflow_id, None)
            collaboration_acl._save_store(manager, store)


def _experiment_guard(source_checker: SourceAccessChecker | None, required: bool):
    """Take the experiment lock last, after any handoff and catalog locks."""
    if required and isinstance(source_checker, _RequestSource):
        from .. import strategy_experiments

        return strategy_experiments._resolve_store(source_checker.request)._lock
    return nullcontext()


def _refresh_request_authority(
    principal: PrincipalContext,
    source_checker: SourceAccessChecker | None,
    pool_checker: PoolSnapshotChecker | None,
) -> PoolSnapshotChecker | None:
    """Re-resolve HTTP authority after waiting for the operation's locks."""
    if not isinstance(source_checker, _RequestSource):
        return pool_checker
    request = source_checker.request
    current = resolve_request_principal(request)
    enforce_report_project_write_boundary(current)
    if current != principal:
        raise WorkflowError("交接身份已变化", "handoff_identity_changed", 403)
    return _pool_snapshot_checker_from_request(request)


@contextmanager
def _authorized_handoff(manager, handoff_meta, principal, source_checker, pool_checker):
    """Recheck live authority after lock acquisition and hold it through commit or replay."""
    if not handoff_meta:
        raise WorkflowError("报告交接尚未完成", "report_access_denied", 403)
    with _experiment_guard(source_checker, handoff_meta["source_kind"] == "experiment"):
        pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
        _verify_stored_pool_snapshot(handoff_meta, principal=principal, pool_checker=pool_checker)
        verify_source_authorization(
            manager,
            principal=principal,
            source_kind=handoff_meta["source_kind"],
            source_run_id=handoff_meta["source_run_id"],
            source_version=handoff_meta["source_version"],
            snapshot=handoff_meta.get("frozen_pool_snapshot"),
            source_checker=source_checker,
        )
        yield


def intake_handoff_draft(
    manager,
    payload: DraftHandoffPayload,
    *,
    principal: PrincipalContext,
    header_request_id: str | None = None,
    source_checker: SourceAccessChecker | None = None,
    pool_checker: PoolSnapshotChecker | None = None,
) -> tuple[dict[str, Any], int]:
    """Persist a formal report draft with durable idempotency and strict authorization."""
    _verify_principal_match(principal, payload.expected_account_id)
    enforce_report_project_write_boundary(principal)
    _validate_citations_evidence_boundary(payload)
    knowledge_originals, datahub_captures, other_evidence = _validate_and_partition_evidence(
        payload.evidence_refs
    )
    frozen_pool = _verify_frozen_pool_snapshot(
        payload.frozen_pool_snapshot, principal=principal, pool_checker=pool_checker
    )

    body_req = payload.request_id.strip()
    hdr_req = (header_request_id or "").strip()
    if body_req and hdr_req and body_req != hdr_req:
        raise WorkflowError(
            "请求体 request_id 与请求头 Idempotency-Key 不一致",
            "handoff_request_id_mismatch",
            422,
        )
    effective_request_id = body_req or hdr_req
    if not effective_request_id:
        raise WorkflowError(
            "保存正式草稿必须提供 request_id 或 Idempotency-Key 以保证重试幂等",
            "handoff_request_id_required",
            422,
        )
    if len(effective_request_id) > 128:
        raise WorkflowError("request_id 长度不能超过 128 字符", "invalid_request_id", 422)

    # Always check current source authorization BEFORE reading any prior ledger entry
    verify_source_authorization(
        manager,
        principal=principal,
        source_kind=payload.source_kind,
        source_run_id=payload.source_run_id,
        source_version=payload.source_version,
        snapshot=frozen_pool,
        source_revoked=payload.source_revoked,
        source_owner_id=payload.source_owner_id,
        source_space_type=payload.source_space_type,
        source_allowed_principals=payload.source_allowed_principals,
        source_admin_access=payload.source_admin_access,
        verify_local_source=payload.verify_local_source,
        source_checker=source_checker,
    )

    fingerprint = _payload_fingerprint(payload)
    ledger_key = _account_request_key(principal.principal_id, effective_request_id)

    with _HANDOFF_LOCK, manager.catalog._exclusive():
        ledger = _load_ledger(manager, request_key=ledger_key)
        existing_entry = ledger["entries"].get(ledger_key)
        if isinstance(existing_entry, dict):
            if (
                existing_entry.get("source_kind") != payload.source_kind
                or existing_entry.get("source_run_id") != payload.source_run_id
                or existing_entry.get("payload_sha256") != fingerprint
            ):
                log.warning(
                    "report_handoff_idempotency_conflict",
                    account_id=principal.principal_id,
                    request_id=effective_request_id,
                )
                raise WorkflowError(
                    "同一 request_id 已用于不同来源或不同内容，请更换请求键或使用另存新草稿",
                    "handoff_idempotency_conflict",
                    409,
                )

            existing_run_id = str(existing_entry.get("run_id") or "")
            existing_row = manager.catalog.data["runs"].get(existing_run_id)
            if existing_row is None:
                raise WorkflowError(
                    "历史幂等记录指向的草稿已不存在，请使用新的 request_id 重新保存",
                    "handoff_draft_missing",
                    409,
                )

            with _authorized_handoff(
                manager, existing_row.get("source_handoff"), principal, source_checker, pool_checker
            ):
                # Re-verify current run read access even on idempotent replay
                if not _can_read_report(manager, existing_row, principal):
                    raise WorkflowError("当前账号无权访问已保存草稿", "handoff_access_denied", 403)

                log.info(
                    "report_handoff_draft_replayed",
                    run_id=existing_run_id,
                    workflow_id=existing_row["workflow_id"],
                    account_id=principal.principal_id,
                    request_id=effective_request_id,
                )
                return (
                    _format_handoff_response(
                        manager, existing_row, created=False, idempotent_replay=True
                    ),
                    200,
                )

        # Fresh formal draft creation
        base_period = payload.period or time.strftime("%Y-%m-%d")
        source_label = SOURCE_KIND_LABELS.get(payload.source_kind, payload.source_kind)
        title = payload.title or payload.source_title or f"{source_label}草稿（{base_period}）"
        sections = _normalize_sections(payload)
        raw_docx, citations = _build_handoff_docx_and_citations(
            payload, title=title, period=base_period, sections=sections
        )
        resolved_attachments = _resolve_handoff_attachments(manager, payload)
        attached_artifacts_meta = [
            {
                "filename": item["filename"],
                "kind": item["kind"],
                "title": item["title"],
                "source_rel_path": item["source_rel_path"],
                "size_bytes": item["size_bytes"],
                "sha256": item["sha256"],
            }
            for item in resolved_attachments
        ]

        created_new_workflow = False
        target_workflow: str | None = None
        previous_wf_snapshot: dict[str, Any] | None = None
        run_id: str | None = None

        if payload.workflow_id:
            verify_workflow_write_access(manager, payload.workflow_id, principal=principal)
            target_workflow = payload.workflow_id
            previous_wf_snapshot = copy.deepcopy(manager.catalog._row(target_workflow))

        previous_runs = set(manager.catalog.data["runs"])
        try:
            if target_workflow is None:
                target_workflow = editor._ensure_project(
                    manager,
                    workflow_id=None,
                    title=title,
                    delivery_formats=["docx"],
                    instructions=payload.summary or title,
                )
                created_new_workflow = True
                _initialize_workflow_policy(
                    manager,
                    target_workflow,
                    owner_id=principal.principal_id,
                    space_type=payload.space_type,
                )

            resolved_period = _unique_period_label(manager, target_workflow, base_period)
            dispatched = manager.harness.create_dispatched_run(
                target_workflow,
                trigger="handoff",
                handoff_pending=ledger_key,
                period_label=resolved_period,
            )
            run_id = dispatched["run"]["id"]
            row = manager.catalog.data["runs"][run_id]
            now = time.time()
            gaps = _collect_handoff_gaps(
                payload,
                frozen_pool=frozen_pool,
                knowledge_originals=knowledge_originals,
                datahub_captures=datahub_captures,
            )
            handoff_meta = {
                "draft_id": run_id,
                "workflow_id": target_workflow,
                "account_id": principal.principal_id,
                "space_type": payload.space_type,
                "request_id": effective_request_id,
                "save_as_new": payload.save_as_new,
                "source_kind": payload.source_kind,
                "source_run_id": payload.source_run_id,
                "source_version": payload.source_version,
                "source_snapshot_ref": payload.source_snapshot_ref,
                "source_title": payload.source_title or title,
                "source_route": _resolve_source_route(payload),
                "title": title,
                "editor_url": f"#/reports?run={run_id}&workflow={target_workflow}",
                "studio_url": f"#/reports/{target_workflow}?tab=production&view=edit&run={run_id}",
                "attached_artifacts": attached_artifacts_meta,
                "universe_version": payload.universe_version
                or (frozen_pool["snapshot_id"] if frozen_pool else ""),
                "frozen_pool_snapshot": frozen_pool,
                "knowledge_originals": knowledge_originals,
                "datahub_captures": datahub_captures,
                "other_evidence": other_evidence,
                "has_gaps": bool(gaps),
                "gaps": gaps,
                "claim_versions": list(payload.claim_versions),
                "data_as_of": payload.data_as_of,
                "payload_sha256": fingerprint,
                "created_at": now,
            }
            row["editor"] = {
                "source": None,
                "versions": {},
                "reviews": [],
                "creation": {
                    "mode": "handoff",
                    "source_kind": payload.source_kind,
                    "source_run_id": payload.source_run_id,
                    "request_id": effective_request_id,
                },
            }
            row.pop("handoff_pending", None)
            row["source_handoff"] = handoff_meta
            row["source_citations"] = citations

            with _authorized_handoff(
                manager, handoff_meta, principal, source_checker, pool_checker
            ):
                editor._save(manager, row, "report.docx", raw_docx, "handoff")
                for att_item in resolved_attachments:
                    if att_item["kind"] == "excel" or Path(att_item["filename"]).suffix.lower() in {
                        ".docx",
                        ".xlsx",
                        ".pptx",
                    }:
                        editor._save(
                            manager,
                            row,
                            att_item["filename"],
                            att_item["bytes"],
                            "handoff",
                        )
                    else:
                        manager.harness.ingest_artifact(
                            run_id,
                            filename=att_item["filename"],
                            content_bytes=att_item["bytes"],
                            source_label="handoff",
                            editor_write=True,
                        )
                # Enforce explicit non-approved, non-delivered draft invariants
                row.update(
                    status="editing",
                    quality_status="pending",
                    finalization_status="pending",
                    delivery_status="pending",
                    review_notes="",
                    reviewed_at=None,
                    updated_at=now,
                )
                manager.catalog._save()

                ledger["entries"][ledger_key] = {
                    "ledger_key": ledger_key,
                    "account_id": principal.principal_id,
                    "request_id": effective_request_id,
                    "source_kind": payload.source_kind,
                    "source_run_id": payload.source_run_id,
                    "source_version": payload.source_version,
                    "workflow_id": target_workflow,
                    "run_id": run_id,
                    "save_as_new": payload.save_as_new,
                    "payload_sha256": fingerprint,
                    "created_at": now,
                }
                _save_ledger(manager, ledger)
        except Exception:
            if run_id is None and target_workflow is not None:
                # Dispatch writes its row before it can build and persist the brief.
                fresh = set(manager.catalog.data["runs"]) - previous_runs
                run_id = next(
                    (
                        rid
                        for rid in fresh
                        if manager.catalog.data["runs"][rid]["workflow_id"] == target_workflow
                    ),
                    None,
                )
            if run_id is not None:
                with suppress(Exception):
                    manager.catalog.data["runs"].pop(run_id, None)
            if target_workflow is not None:
                with suppress(Exception):
                    if created_new_workflow:
                        manager.catalog.data["workflows"].pop(target_workflow, None)
                    elif previous_wf_snapshot is not None:
                        manager.catalog.data["workflows"][target_workflow] = previous_wf_snapshot
            with suppress(Exception):
                manager.catalog._save()
            if run_id is not None:
                with suppress(Exception):
                    manager._remove_tree_safe(
                        manager.catalog.root / "runs" / run_id, manager.catalog.root / "runs"
                    )
            if created_new_workflow and target_workflow is not None:
                with suppress(Exception):
                    manager._remove_tree_safe(
                        manager.catalog.root / target_workflow, manager.catalog.root
                    )
                with suppress(Exception):
                    _remove_workflow_policy_best_effort(manager, target_workflow)
            log.exception(
                "report_handoff_draft_create_failed",
                workflow_id=target_workflow or "",
                source_kind=payload.source_kind,
                source_run_id=payload.source_run_id,
            )
            raise

        log.info(
            "report_handoff_draft_created",
            run_id=run_id,
            workflow_id=target_workflow,
            account_id=principal.principal_id,
            source_kind=payload.source_kind,
            source_run_id=payload.source_run_id,
            request_id=effective_request_id,
            save_as_new=payload.save_as_new,
        )
        return (
            _format_handoff_response(manager, row, created=True, idempotent_replay=False),
            201,
        )


def lookup_handoff_drafts(
    manager,
    *,
    principal: PrincipalContext,
    request_id: str | None = None,
    source_kind: str | None = None,
    source_run_id: str | None = None,
    limit: int = 20,
    source_checker: SourceAccessChecker | None = None,
    pool_checker: PoolSnapshotChecker | None = None,
) -> dict[str, Any]:
    """Recover saved drafts by request_id or source_run_id for the authenticated account."""
    clean_req = (request_id or "").strip()
    clean_kind = (source_kind or "").strip()
    clean_source = (source_run_id or "").strip()
    bounded_limit = max(1, min(int(limit), 100))

    matched_items: list[dict[str, Any]] = []
    with _HANDOFF_LOCK, manager.catalog._exclusive():
        pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
        if clean_kind and clean_source and clean_kind != "experiment":
            verify_source_authorization(
                manager,
                principal=principal,
                source_kind=clean_kind,
                source_run_id=clean_source,
                source_checker=source_checker,
            )

        ledger = _load_ledger(manager)
        entries = list(ledger["entries"].values())
        entries.sort(key=lambda item: float(item.get("created_at") or 0.0), reverse=True)

        if clean_req:
            key = _account_request_key(principal.principal_id, clean_req)
            entry = ledger["entries"].get(key)
            candidates = [entry] if isinstance(entry, dict) else []
        else:
            candidates = [
                entry
                for entry in entries
                if isinstance(entry, dict)
                and entry.get("account_id") == principal.principal_id
                and (not clean_kind or entry.get("source_kind") == clean_kind)
                and (not clean_source or entry.get("source_run_id") == clean_source)
            ]

        # Hold one lock across the entire list so earlier rows cannot stale while later ones wait.
        has_experiment = any(entry.get("source_kind") == "experiment" for entry in candidates)
        with _experiment_guard(source_checker, has_experiment):
            if has_experiment:
                pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
            for entry in candidates:
                run_id = str(entry.get("run_id") or "")
                row = manager.catalog.data["runs"].get(run_id)
                if row is None:
                    continue

                # Always re-verify current source & frozen-pool authorization before projecting
                try:
                    verify_source_authorization(
                        manager,
                        principal=principal,
                        source_kind=str(entry.get("source_kind") or ""),
                        source_run_id=str(entry.get("source_run_id") or ""),
                        source_version=str(entry.get("source_version") or ""),
                        snapshot=(row.get("source_handoff") or {}).get("frozen_pool_snapshot"),
                        source_checker=source_checker,
                    )
                    _verify_stored_pool_snapshot(
                        row.get("source_handoff"),
                        principal=principal,
                        pool_checker=pool_checker,
                    )
                except WorkflowError:
                    if clean_req:
                        raise
                    continue

                if not _can_read_report(manager, row, principal):
                    if clean_req:
                        raise WorkflowError("当前账号无权查看该草稿", "handoff_access_denied", 403)
                    continue

                matched_items.append(
                    _format_handoff_response(manager, row, created=False, idempotent_replay=True)
                )
                if len(matched_items) >= bounded_limit:
                    break

            return {
                "account_id": principal.principal_id,
                "found": bool(matched_items),
                "count": len(matched_items),
                "items": matched_items,
            }


def get_run_handoff(
    manager,
    run_id: str,
    *,
    principal: PrincipalContext,
    source_checker: SourceAccessChecker | None = None,
    pool_checker: PoolSnapshotChecker | None = None,
) -> dict[str, Any]:
    """Return bidirectional source provenance for a report run after verifying caller ACL."""
    with manager.catalog._exclusive():
        row = manager.catalog.data["runs"].get(run_id)
        if row is None:
            raise WorkflowError("报告期次不存在", "run_not_found", 404)

        handoff = row.get("source_handoff")
        is_experiment = isinstance(handoff, dict) and handoff.get("source_kind") == "experiment"
        with _experiment_guard(source_checker, is_experiment):
            pool_checker = _refresh_request_authority(principal, source_checker, pool_checker)
            if not _can_read_report(manager, row, principal):
                raise WorkflowError("当前账号无权查看该报告来源与内容", "report_access_denied", 403)

            if row.get("trigger") == "handoff" and not handoff:
                raise WorkflowError("报告交接尚未完成", "report_access_denied", 403)
            if isinstance(handoff, dict):
                verify_source_authorization(
                    manager,
                    principal=principal,
                    source_kind=str(handoff.get("source_kind") or ""),
                    source_run_id=str(handoff.get("source_run_id") or ""),
                    source_version=str(handoff.get("source_version") or ""),
                    snapshot=handoff.get("frozen_pool_snapshot"),
                    source_checker=source_checker,
                )
                _verify_stored_pool_snapshot(
                    handoff,
                    principal=principal,
                    pool_checker=pool_checker,
                )

            public = manager.runtime.public_run(row)
            final_status = str(public.get("finalization_status") or "pending")
            delivery_status = str(public.get("delivery_status") or "pending")
            return {
                "run_id": run_id,
                "draft_id": run_id,
                "workflow_id": str(row["workflow_id"]),
                "status": str(public.get("status") or ""),
                "finalization_status": final_status,
                "delivery_status": delivery_status,
                "approved": final_status == "finalized",
                "sent": delivery_status in {"delivered", "sent"},
                "editor_url": f"#/reports?run={run_id}&workflow={row['workflow_id']}",
                "studio_url": f"#/reports/{row['workflow_id']}?tab=production&view=edit&run={run_id}",
                "attached_artifacts": list(
                    (handoff.get("attached_artifacts") or []) if isinstance(handoff, dict) else []
                ),
                "source_handoff": copy.deepcopy(handoff) if isinstance(handoff, dict) else None,
                "citations_count": len(row.get("source_citations") or []),
            }


# --- FastAPI route handlers ---


def preview_handoff_route(body: DraftHandoffPayload, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    principal = resolve_request_principal(request)
    enforce_report_project_write_boundary(principal)
    return preview_handoff_draft(
        manager,
        body,
        principal=principal,
        source_checker=_source_checker_from_request(request),
        pool_checker=_pool_snapshot_checker_from_request(request),
    )


def intake_handoff_route(
    body: DraftHandoffPayload,
    request: Request,
    idempotency_key: str | None = None,
) -> JSONResponse:
    require_explicit_user_action(request)
    manager = _manager(request)
    principal = resolve_request_principal(request)
    enforce_report_project_write_boundary(principal)
    payload, status_code = intake_handoff_draft(
        manager,
        body,
        principal=principal,
        header_request_id=idempotency_key,
        source_checker=_source_checker_from_request(request),
        pool_checker=_pool_snapshot_checker_from_request(request),
    )
    return JSONResponse(content=payload, status_code=status_code)


def lookup_handoff_route(
    request: Request,
    *,
    request_id: str | None = None,
    source_kind: str | None = None,
    source_run_id: str | None = None,
    limit: int = 20,
) -> dict[str, Any]:
    manager = _manager(request)
    principal = resolve_request_principal(request)
    enforce_report_project_write_boundary(principal)
    return lookup_handoff_drafts(
        manager,
        principal=principal,
        request_id=request_id,
        source_kind=source_kind,
        source_run_id=source_run_id,
        limit=limit,
        source_checker=_source_checker_from_request(request),
        pool_checker=_pool_snapshot_checker_from_request(request),
    )


def get_run_handoff_route(run_id: str, request: Request) -> dict[str, Any]:
    manager = _manager(request)
    principal = resolve_request_principal(request)
    enforce_report_project_write_boundary(principal)
    return get_run_handoff(
        manager,
        run_id,
        principal=principal,
        source_checker=_source_checker_from_request(request),
        pool_checker=_pool_snapshot_checker_from_request(request),
    )
