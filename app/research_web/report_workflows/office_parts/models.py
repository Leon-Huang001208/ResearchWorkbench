"""Constants, Pydantic models, and validation helpers for the Office Companion."""

from __future__ import annotations

import re
import threading
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from ..models import WorkflowError

_THREAD_LOCK = threading.Lock()
_MAX_THREAD_TURNS = 60
_VALUE_TOLERANCE = 0.05
_EXPLICIT_USER_ACTION_HEADER = "X-Research-User-Action"
_DOC_KEY_RE = re.compile(r"^[A-Za-z0-9_.:-]{1,120}$")

_NUMBER_PATTERN = re.compile(r"\d+(?:\.\d+)?")
_CITATION_MARKER_PATTERN = re.compile(r"\[[^\]]*?\d+[^\]]*?\]")
_TOKEN_RE = re.compile(r"[A-Za-z0-9._%+-]+|[\u4e00-\u9fff]|\s+|.")

_KNOWN_UNITS: tuple[str, ...] = (
    "亿元",
    "万元",
    "百分点",
    "美元",
    "港元",
    "欧元",
    "日元",
    "Gbps",
    "Mbps",
    "kbps",
    "kWh",
    "bps",
    "MW",
    "GW",
    "kW",
    "pp",
    "元",
    "%",
    "倍",
    "亿",
    "万",
    "吨",
    "家",
    "个",
    "人",
)

_PERIOD_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(\d{4})\s*年\s*第?\s*([一二三四1-4])\s*季度"),
    re.compile(r"(\d{4})\s*[Qq]([1-4])"),
    re.compile(r"(\d{4})\s*[Hh]([12])"),
    re.compile(r"[Ff][Yy]\s*(\d{4})"),
    re.compile(r"(\d{4})-(\d{2})-(\d{2})"),
    re.compile(r"(\d{4})\s*年"),
    re.compile(r"(同比|环比|去年同期|上季度|上半年|下半年|前三季度|全年|年初至今|本季)"),
)

_UNIT_SYNONYM_GROUPS: tuple[frozenset[str], ...] = (
    frozenset({"%", "pct", "percent", "百分比"}),
    frozenset({"亿元", "亿"}),
    frozenset({"万元", "万"}),
    frozenset({"元", "rmb", "cny"}),
    frozenset({"美元", "usd", "$"}),
    frozenset({"倍", "x", "倍数"}),
    frozenset({"bps", "bp"}),
)

_SECRET_SCRUB_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"\bsk-[A-Za-z0-9_-]{12,}\b"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9_]{16,}\b"),
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._~+/=-]{12,}"),
)

_OFFICE_APPS_BY_SUFFIX: dict[str, str] = {
    ".docx": "Microsoft Word",
    ".xlsx": "Microsoft Excel",
    ".pptx": "Microsoft PowerPoint",
}

_OFFICE_ADDIN_MANIFEST_ID = "8f4c2b91-5a7e-4c63-9d12-7e3a4b5c6d01"

OfficeHostKind = Literal["word", "excel", "powerpoint", "web_preview"]
ReasoningEffort = Literal["", "off", "none", "low", "medium", "high", "max", "ultra", "persistent"]
_DEFAULT_REASONING_LEVELS: tuple[dict[str, str], ...] = (
    {"id": "low", "label": "低"},
    {"id": "medium", "label": "中"},
    {"id": "high", "label": "高"},
    {"id": "max", "label": "极深"},
)


class OfficeSelection(BaseModel):
    model_config = ConfigDict(extra="allow")

    text: str = Field(default="", max_length=24000)
    location: str = Field(default="", max_length=160)
    object_id: str | None = Field(default=None, max_length=512)
    paragraph_index: int | None = Field(default=None, ge=0, le=50000)


class OfficeStreamRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    host: OfficeHostKind = "word"
    doc_key: str = Field(min_length=1, max_length=120)
    run_id: str | None = Field(default=None, max_length=80)
    instruction: str = Field(min_length=1, max_length=4000)
    harness_id: str = Field(default="", max_length=120)
    model: str = Field(default="", max_length=120)
    model_override: str = Field(default="", max_length=120)
    reasoning_effort: ReasoningEffort = Field(default="")
    selection: OfficeSelection | None = None
    document_context: dict[str, Any] | None = None
    attach_run_workbook: bool = True
    referenced_materials: list[dict[str, Any]] = Field(default_factory=list, max_length=24)
    referenced_tickers: list[dict[str, Any]] = Field(default_factory=list, max_length=24)
    selected_skills: list[str] = Field(default_factory=list, max_length=16)
    slash_command: str = Field(default="", max_length=64)


class WebApplyOperationItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    op_id: str = Field(min_length=1, max_length=80)
    kind: Literal["word_replace_paragraph", "word_insert_after", "ppt_replace_text"]
    object_id: str | None = Field(default=None, max_length=512)
    target_index: int | None = Field(default=None, ge=0, le=50000)
    new_text: str = Field(min_length=1, max_length=50000)


class ApplyWebOperationsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str | None = Field(default=None, max_length=160)
    expected_revision: str | None = Field(default=None, pattern=r"^[a-f0-9]{64}$")
    doc_key: str | None = Field(default=None, max_length=120)
    turn_id: str | None = Field(default=None, max_length=80)
    operations: list[WebApplyOperationItem] = Field(min_length=1, max_length=100)


class OpenInOfficeRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str | None = Field(default=None, max_length=160)


def require_user_action(request: Request) -> None:
    if (request.headers.get(_EXPLICIT_USER_ACTION_HEADER) or "").strip() != "?1":
        raise WorkflowError("请通过显式用户操作确认提交", "explicit_user_action_required", 403)


def _validate_doc_key(doc_key: str) -> str:
    clean = (doc_key or "").strip()
    if not _DOC_KEY_RE.fullmatch(clean) or ".." in clean:
        raise WorkflowError("文档会话标识无效", "invalid_doc_key", 422)
    return clean


def _scrub(text: str) -> str:
    out = text
    for pat in _SECRET_SCRUB_PATTERNS:
        out = pat.sub("[REDACTED]", out)
    return out
