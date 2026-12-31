"""Pydantic schemas, principal context, and core constants for report draft handoff."""

from __future__ import annotations

import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Annotated, Any, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field, StringConstraints, model_validator

from core.observability import get_logger

from ..models import WorkflowError

log = get_logger(__name__)

# Match Market RunKey without importing the optional multiuser gateway.
_WATCHLIST_EXECUTION_ID = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:-]{0,127}")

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
