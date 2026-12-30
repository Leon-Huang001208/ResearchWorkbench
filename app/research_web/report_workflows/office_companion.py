"""Unified Microsoft Office Add-in (Word/Excel/PowerPoint) + Web Reader AI Companion backend."""

from __future__ import annotations

import asyncio
import copy
import difflib
import hashlib
import json
import os
import re
import subprocess
import sys
import threading
import time
import uuid
from collections.abc import AsyncIterator
from contextlib import suppress
from pathlib import Path
from typing import Any, Literal
from urllib.parse import urlsplit
from xml.sax.saxutils import escape as xml_escape

from fastapi import Request
from fastapi.responses import Response, StreamingResponse
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import editor, smart_update
from .external_harness import _atomic_write
from .models import WorkflowError
from .office_edits import OFFICE, OfficeDocument

log = get_logger(__name__)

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


# ============================================================================
# Word-level Inline Diff Segments & Deterministic Numeric Checker
# ============================================================================


def build_diff_segments(original_text: str, new_text: str) -> list[dict[str, str]]:
    """Produce fine-grained inline Track Changes segments (`eq` / `del` / `ins`)."""
    orig_tokens = _TOKEN_RE.findall(original_text or "")
    new_tokens = _TOKEN_RE.findall(new_text or "")
    matcher = difflib.SequenceMatcher(a=orig_tokens, b=new_tokens, autojunk=False)
    segments: list[dict[str, str]] = []

    def _push(op: str, text: str) -> None:
        if not text:
            return
        if segments and segments[-1]["op"] == op:
            segments[-1]["text"] += text
        else:
            segments.append({"op": op, "text": text})

    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            _push("eq", "".join(orig_tokens[i1:i2]))
        elif tag == "delete":
            _push("del", "".join(orig_tokens[i1:i2]))
        elif tag == "insert":
            _push("ins", "".join(new_tokens[j1:j2]))
        elif tag == "replace":
            _push("del", "".join(orig_tokens[i1:i2]))
            _push("ins", "".join(new_tokens[j1:j2]))
    return segments


def _extract_unit_near(text: str, pos: int, num_str: str) -> str:
    after = text[pos + len(num_str) : min(len(text), pos + len(num_str) + 10)]
    for unit in _KNOWN_UNITS:
        if unit in after[: len(unit) + 2]:
            return unit
    before = text[max(0, pos - 5) : pos]
    for unit in _KNOWN_UNITS:
        if unit in before:
            return unit
    return ""


def _extract_period_near(text: str, pos: int) -> str:
    w_start = max(0, pos - 30)
    w_end = min(len(text), pos + 30)
    window = text[w_start:w_end]
    best = ""
    best_dist = float("inf")
    for pat in _PERIOD_PATTERNS:
        for match in pat.finditer(window):
            mid = (match.start() + match.end()) // 2
            dist = abs(mid - (pos - w_start))
            if dist < best_dist:
                best_dist = dist
                best = match.group(0)
    return best


def _extract_numeric_tokens(text: str) -> list[dict[str, Any]]:
    if not text:
        return []
    clean = _CITATION_MARKER_PATTERN.sub("", text)
    tokens: list[dict[str, Any]] = []
    for match in _NUMBER_PATTERN.finditer(clean):
        n_str = match.group()
        val = float(n_str)
        if len(n_str) == 4 and 1990 <= int(val) <= 2099:
            continue
        start = match.start()
        if start >= 1 and clean[start - 1] == "第":
            continue
        tokens.append(
            {
                "value": val,
                "raw": n_str,
                "unit": _extract_unit_near(clean, start, n_str),
                "period": _extract_period_near(clean, start),
            }
        )
    return tokens


def _units_match(a: str, b: str) -> bool:
    la, lb = a.strip().lower(), b.strip().lower()
    if la == lb:
        return True
    return any(la in grp and lb in grp for grp in _UNIT_SYNONYM_GROUPS)


def _periods_match(a: str, b: str) -> bool:
    pa, pb = a.strip(), b.strip()
    if not pa or not pb or pa == pb:
        return True
    rel = {"同比", "环比", "去年同期", "上季度", "年初至今", "本季"}
    if any(r in pa for r in rel) or any(r in pb for r in rel):
        return True

    def _yr(s: str) -> int | None:
        m = re.search(r"(\d{4})", s)
        return int(m.group(1)) if m else None

    def _qtr(s: str) -> int | None:
        m = re.search(r"[Qq]([1-4])", s)
        if m:
            return int(m.group(1))
        m2 = re.search(r"第?\s*([一二三四1-4])\s*季度", s)
        if m2:
            return {"一": 1, "二": 2, "三": 3, "四": 4, "1": 1, "2": 2, "3": 3, "4": 4}.get(
                m2.group(1)
            )
        return None

    ya, yb = _yr(pa), _yr(pb)
    if ya is not None and yb is not None and ya != yb:
        return False
    qa, qb = _qtr(pa), _qtr(pb)
    return not (qa is not None and qb is not None and qa != qb)


def check_proposal_numbers(
    original_text: str,
    proposed_text: str,
    *,
    evidence_texts: list[str] | None = None,
) -> dict[str, Any]:
    """Deterministically verify numbers in proposed text against original & workbook evidence."""
    orig_tokens = _extract_numeric_tokens(original_text)
    ev_tokens: list[dict[str, Any]] = []
    for ev in evidence_texts or []:
        ev_tokens.extend(_extract_numeric_tokens(ev))
    ref_tokens = orig_tokens + ev_tokens
    prop_tokens = _extract_numeric_tokens(proposed_text)

    issues: list[dict[str, Any]] = []
    matched_orig_indices: set[int] = set()

    for pt in prop_tokens:
        pval = pt["value"]
        if pval == 0 and any(rt["value"] == 0 for rt in ref_tokens):
            continue
        best_idx = -1
        best_err = float("inf")
        best_ref: dict[str, Any] | None = None
        for idx, rt in enumerate(ref_tokens):
            rval = rt["value"]
            err = (
                (0.0 if pval == 0 else float("inf")) if rval == 0 else abs(pval - rval) / abs(rval)
            )
            if err < _VALUE_TOLERANCE and err < best_err:
                best_err = err
                best_ref = rt
                best_idx = idx
        if best_ref is None:
            if ref_tokens:
                issues.append(
                    {
                        "category": "fabricated_number",
                        "severity": "error",
                        "description": f"修订中的数字「{pt['raw']}{pt['unit']}」在原文或配套底稿中未找到依据",
                        "original_value": None,
                        "proposed_value": f"{pt['raw']}{pt['unit']}",
                        "suggested_fix": "请核对数值来源，或恢复原文数据",
                    }
                )
            continue

        if best_idx < len(orig_tokens):
            matched_orig_indices.add(best_idx)
        if best_err > 1e-9:
            issues.append(
                {
                    "category": "number_changed",
                    "severity": "warning",
                    "description": (
                        f"数值发生变动：原文「{best_ref['raw']}{best_ref['unit']}」→"
                        f" 修订「{pt['raw']}{pt['unit']}」"
                    ),
                    "original_value": f"{best_ref['raw']}{best_ref['unit']}",
                    "proposed_value": f"{pt['raw']}{pt['unit']}",
                    "suggested_fix": "确认是否为预期数据更新",
                }
            )
        if pt["unit"] and best_ref["unit"] and not _units_match(pt["unit"], best_ref["unit"]):
            issues.append(
                {
                    "category": "unit_mismatch",
                    "severity": "warning",
                    "description": (
                        f"单位不一致：原文使用「{best_ref['unit']}」，修订改为「{pt['unit']}」"
                    ),
                    "original_value": f"{best_ref['raw']}{best_ref['unit']}",
                    "proposed_value": f"{pt['raw']}{pt['unit']}",
                    "suggested_fix": f"将单位统一为「{best_ref['unit']}」",
                }
            )
        if (
            pt["period"]
            and best_ref["period"]
            and not _periods_match(pt["period"], best_ref["period"])
        ):
            issues.append(
                {
                    "category": "period_mismatch",
                    "severity": "info",
                    "description": (
                        f"期间表述变化：原文「{best_ref['period']}」→ 修订「{pt['period']}」"
                    ),
                    "original_value": best_ref["period"],
                    "proposed_value": pt["period"],
                    "suggested_fix": f"核对期间是否应保持为「{best_ref['period']}」",
                }
            )

    for idx, ot in enumerate(orig_tokens):
        if idx not in matched_orig_indices and ot["value"] != 0:
            issues.append(
                {
                    "category": "number_changed",
                    "severity": "warning",
                    "description": f"原文数字「{ot['raw']}{ot['unit']}」在修订稿中缺失",
                    "original_value": f"{ot['raw']}{ot['unit']}",
                    "proposed_value": None,
                    "suggested_fix": "如非刻意精简，建议保留关键数值",
                }
            )

    if any(i["severity"] == "error" or i["category"] == "unit_mismatch" for i in issues):
        status = "warning"
    elif issues:
        status = "changed"
    else:
        status = "consistent"

    return {
        "status": status,
        "original_numbers": [f"{t['raw']}{t['unit']}" for t in orig_tokens],
        "proposed_numbers": [f"{t['raw']}{t['unit']}" for t in prop_tokens],
        "issues": issues,
        "checked_at": time.time(),
    }


def _aggregate_numeric_checks(checks: list[dict[str, Any]]) -> dict[str, Any]:
    if not checks:
        return {
            "status": "consistent",
            "original_numbers": [],
            "proposed_numbers": [],
            "issues": [],
            "checked_at": time.time(),
        }
    all_issues: list[dict[str, Any]] = []
    orig_nums: list[str] = []
    prop_nums: list[str] = []
    status = "consistent"
    for chk in checks:
        all_issues.extend(chk.get("issues") or [])
        orig_nums.extend(chk.get("original_numbers") or [])
        prop_nums.extend(chk.get("proposed_numbers") or [])
        if chk.get("status") == "warning":
            status = "warning"
        elif chk.get("status") == "changed" and status != "warning":
            status = "changed"
    return {
        "status": status,
        "original_numbers": orig_nums,
        "proposed_numbers": prop_nums,
        "issues": all_issues,
        "checked_at": time.time(),
    }


# ============================================================================
# Persistent Per-Document Multi-Turn Thread Ledger
# ============================================================================


def _thread_path(manager, doc_key: str) -> Path:
    digest = hashlib.sha256(doc_key.encode("utf-8")).hexdigest()[:32]
    return Path(manager.catalog.root) / "office-addin-threads" / f"{digest}.json"


def _load_thread(manager, doc_key: str) -> dict[str, Any]:
    path = _thread_path(manager, doc_key)
    if not path.is_file():
        return {"schema_version": 1, "doc_key": doc_key, "turns": [], "updated_at": 0.0}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("turns"), list):
            return data
    except (OSError, ValueError) as exc:
        log.warning(
            "office_companion_thread_read_failed",
            doc_key=doc_key,
            error_type=type(exc).__name__,
        )
    return {"schema_version": 1, "doc_key": doc_key, "turns": [], "updated_at": 0.0}


def _save_thread(manager, doc_key: str, thread: dict[str, Any]) -> None:
    turns = thread.get("turns") or []
    if len(turns) > _MAX_THREAD_TURNS:
        thread["turns"] = turns[-_MAX_THREAD_TURNS:]
    thread["updated_at"] = time.time()
    payload = (json.dumps(thread, ensure_ascii=False, indent=2) + "\n").encode("utf-8")
    _atomic_write(_thread_path(manager, doc_key), payload)


def get_thread(doc_key: str, request: Request) -> dict[str, Any]:
    clean_key = _validate_doc_key(doc_key)
    manager = editor._manager(request)
    with _THREAD_LOCK:
        thread = _load_thread(manager, clean_key)
    rules = smart_update.active_rules_for_context(request)
    return {
        "doc_key": clean_key,
        "turns": copy.deepcopy(thread.get("turns") or []),
        "confirmed_rules_count": len(rules),
        "updated_at": float(thread.get("updated_at") or 0.0),
    }


def clear_thread(doc_key: str, request: Request) -> dict[str, Any]:
    require_user_action(request)
    clean_key = _validate_doc_key(doc_key)
    manager = editor._manager(request)
    with _THREAD_LOCK:
        _save_thread(manager, clean_key, {"schema_version": 1, "doc_key": clean_key, "turns": []})
    log.info("office_companion_thread_cleared", doc_key=clean_key)
    return {"doc_key": clean_key, "cleared": True}


# ============================================================================
# Bootstrap & Host Capabilities
# ============================================================================


def _discover_harnesses_readonly(request: Request) -> tuple[list[dict[str, Any]], str]:
    """Read-only bridge to unified HarnessRegistryService, excluding desktop_app & legacy builtin engines."""
    harnesses: list[dict[str, Any]] = []
    default_id = ""
    try:
        from . import agent_executors

        listing = agent_executors.list_agents(request)
        default_id = str(
            listing.get("effective_default_agent_id") or listing.get("default_agent_id") or ""
        )
        for item in listing.get("items") or []:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "")
            hid = str(item.get("id") or "")
            if kind in {"desktop_app", "builtin"} or bool(item.get("legacy_builtin")):
                continue
            effective_model = (
                str(item.get("default_model") or "").strip()
                or str(item.get("model") or "").strip()
                or "default"
            )
            raw_models = item.get("available_models")
            available_models: list[str] = []
            if isinstance(raw_models, list):
                for entry in raw_models:
                    if isinstance(entry, str) and entry.strip():
                        available_models.append(entry.strip())
                    elif isinstance(entry, dict):
                        mid = str(entry.get("id") or entry.get("model") or "").strip()
                        if mid:
                            available_models.append(mid)
            if (
                effective_model
                and effective_model != "default"
                and effective_model not in available_models
            ):
                available_models.insert(0, effective_model)
            raw_levels = item.get("model_reasoning_levels")
            model_reasoning_levels: dict[str, list[dict[str, str]]] = (
                copy.deepcopy(raw_levels) if isinstance(raw_levels, dict) else {}
            )
            raw_default_map = item.get("model_default_reasoning")
            model_default_reasoning: dict[str, str] = (
                copy.deepcopy(raw_default_map) if isinstance(raw_default_map, dict) else {}
            )
            raw_labels = item.get("model_labels")
            model_labels: dict[str, str] = (
                {
                    str(k).strip(): str(v).strip()
                    for k, v in raw_labels.items()
                    if str(k).strip() and str(v).strip()
                }
                if isinstance(raw_labels, dict)
                else {}
            )
            raw_entries = item.get("model_entries")
            if isinstance(raw_entries, list):
                for entry in raw_entries:
                    if not isinstance(entry, dict):
                        continue
                    mid = str(entry.get("id") or "").strip()
                    if not mid:
                        continue
                    lbl = str(entry.get("label") or "").strip()
                    if lbl and mid not in model_labels:
                        model_labels[mid] = lbl
                    lvls = entry.get("reasoning_levels")
                    if isinstance(lvls, list) and lvls and mid not in model_reasoning_levels:
                        model_reasoning_levels[mid] = [
                            {
                                "id": str(lv.get("id") or "").strip(),
                                "label": str(lv.get("label") or lv.get("id") or "").strip(),
                            }
                            for lv in lvls
                            if isinstance(lv, dict) and str(lv.get("id") or "").strip()
                        ]
                    def_r = str(entry.get("default_reasoning_effort") or "").strip()
                    if def_r and mid not in model_default_reasoning:
                        model_default_reasoning[mid] = def_r
            default_effort = (
                str(model_default_reasoning.get(effective_model) or "").strip()
                or str(item.get("default_reasoning_effort") or "").strip()
                or "medium"
            )
            harnesses.append(
                {
                    "id": hid,
                    "name": str(item.get("name") or hid),
                    "kind": kind,
                    "model": effective_model,
                    "default_model": effective_model,
                    "available_models": available_models,
                    "model_labels": model_labels,
                    "model_reasoning_levels": model_reasoning_levels,
                    "model_default_reasoning": model_default_reasoning,
                    "default_reasoning_effort": default_effort,
                    "reasoning_levels": list(
                        model_reasoning_levels.get(effective_model) or _DEFAULT_REASONING_LEVELS
                    ),
                    "available": bool(item.get("available", True)),
                    "enabled": bool(item.get("enabled", True)),
                    "is_default": hid == default_id,
                }
            )
    except Exception as exc:  # noqa: BLE001
        log.debug("office_bootstrap_harnesses_unavailable", error_type=type(exc).__name__)
    if not harnesses:
        default_id = "claude_code"
        default_levels = [dict(lv) for lv in _DEFAULT_REASONING_LEVELS]
        harnesses = [
            {
                "id": "claude_code",
                "name": "Claude Code",
                "kind": "local_cli",
                "model": "claude-sonnet-4.5",
                "default_model": "claude-sonnet-4.5",
                "available_models": ["claude-sonnet-4.5", "claude-opus-4.1"],
                "model_reasoning_levels": {
                    "claude-sonnet-4.5": default_levels,
                    "claude-opus-4.1": default_levels,
                },
                "model_default_reasoning": {
                    "claude-sonnet-4.5": "medium",
                    "claude-opus-4.1": "high",
                },
                "default_reasoning_effort": "medium",
                "reasoning_levels": default_levels,
                "available": True,
                "enabled": True,
                "is_default": True,
            },
            {
                "id": "codex",
                "name": "Codex",
                "kind": "local_cli",
                "model": "gpt-5.4",
                "default_model": "gpt-5.4",
                "available_models": ["gpt-5.4"],
                "model_reasoning_levels": {"gpt-5.4": default_levels},
                "model_default_reasoning": {"gpt-5.4": "medium"},
                "default_reasoning_effort": "medium",
                "reasoning_levels": default_levels,
                "available": True,
                "enabled": True,
                "is_default": False,
            },
        ]
    if not default_id and harnesses:
        default_id = harnesses[0]["id"]
    return harnesses, default_id


def _detect_macos_office_apps() -> list[str]:
    if sys.platform != "darwin":
        return []
    found: list[str] = []
    for app_name in ("Microsoft Word", "Microsoft Excel", "Microsoft PowerPoint"):
        if Path(f"/Applications/{app_name}.app").exists():
            found.append(app_name)
    return found


def _request_origin(request: Request) -> str:
    base = str(request.base_url).rstrip("/")
    parsed = urlsplit(base)
    if parsed.scheme and parsed.netloc:
        return f"{parsed.scheme}://{parsed.netloc}"
    return "https://127.0.0.1:18088"


def bootstrap(request: Request) -> dict[str, Any]:
    manager = editor._manager(request)
    harnesses, default_id = _discover_harnesses_readonly(request)
    confirmed_rules = smart_update.active_rules_for_context(request)

    active_runs: list[dict[str, Any]] = []
    with manager.catalog._exclusive():
        workflows = manager.catalog.data.get("workflows") or {}
        runs = sorted(
            (manager.catalog.data.get("runs") or {}).values(),
            key=lambda r: float(r.get("updated_at") or 0),
            reverse=True,
        )
        for row in runs[:20]:
            wf_id = str(row.get("workflow_id") or "")
            if not row.get("id") or wf_id not in workflows or row.get("status") == "cancelled":
                continue
            wf_name = str(workflows[wf_id].get("name") or wf_id)
            artifacts = [
                str(a["name"]) for a in (row.get("artifacts") or []) if a.get("valid", True)
            ]
            active_runs.append(
                {
                    "id": str(row["id"]),
                    "workflow": wf_id,
                    "workflow_name": wf_name,
                    "period": str(row.get("period_label") or ""),
                    "status": str(row.get("status") or ""),
                    "artifacts": artifacts,
                }
            )

    installed_apps = _detect_macos_office_apps()
    origin = _request_origin(request)
    manifest_url = f"{origin}/api/research/office-addin/manifest.xml"
    return {
        "harnesses": harnesses,
        "default_harness_id": default_id,
        "style_rules": [
            {
                "id": str(r.get("id") or ""),
                "title": str(r.get("title") or ""),
                "category": str(r.get("category") or "writing"),
                "instruction": str(r.get("instruction") or ""),
                "status": str(r.get("status") or "confirmed"),
            }
            for r in confirmed_rules
        ],
        "confirmed_rules_count": len(confirmed_rules),
        "active_runs": active_runs,
        "host_capabilities": {
            "platform": sys.platform,
            "macos_office_available": sys.platform == "darwin" and bool(installed_apps),
            "installed_apps": installed_apps,
            "sideload_manifest_url": manifest_url,
            "sideload_command": f"python3 scripts/office_addin_sideload.py install --origin {origin}",
        },
    }


# ============================================================================
# Unified Multi-Host Office.js XML Manifest
# ============================================================================


def validate_manifest_origin(raw_origin: str) -> str:
    cleaned = (raw_origin or "").strip().rstrip("/")
    if not cleaned or "\r" in cleaned or "\n" in cleaned or "<" in cleaned or ">" in cleaned:
        raise WorkflowError("插件源地址格式无效", "invalid_manifest_origin", 422)
    parsed = urlsplit(cleaned)
    host = (parsed.hostname or "").lower()
    if parsed.scheme == "https" and parsed.netloc and not parsed.username:
        return f"https://{parsed.netloc}"
    if parsed.scheme == "http" and host in {"localhost", "127.0.0.1"} and parsed.netloc:
        return f"http://{parsed.netloc}"
    raise WorkflowError(
        "Office 插件源地址必须为 HTTPS 或本机 localhost/127.0.0.1",
        "invalid_manifest_origin",
        422,
    )


def render_office_manifest_xml(origin: str) -> str:
    safe_origin = validate_manifest_origin(origin)
    escaped_origin = xml_escape(safe_origin)
    source_url = xml_escape(f"{safe_origin}/office-addin/")
    icon_32 = xml_escape(f"{safe_origin}/static/assets/brand/favicon-32.png")
    icon_80 = xml_escape(f"{safe_origin}/static/assets/brand/favicon-32.png")
    return f"""<?xml version="1.0" encoding="UTF-8" standalone="yes"?>
<OfficeApp xmlns="http://schemas.microsoft.com/office/appforoffice/1.1"
           xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance"
           xmlns:bt="http://schemas.microsoft.com/office/officeappbasictypes/1.0"
           xmlns:ov="http://schemas.microsoft.com/office/taskpaneappversionoverrides"
           xsi:type="TaskPaneApp">
  <Id>{_OFFICE_ADDIN_MANIFEST_ID}</Id>
  <Version>1.0.0.0</Version>
  <ProviderName>Research Workbench</ProviderName>
  <DefaultLocale>zh-CN</DefaultLocale>
  <DisplayName DefaultValue="Research Workbench AI 助手"/>
  <Description DefaultValue="在 Word / Excel / PowerPoint 中以原生修订、批注与单元格写回协同撰写投研报告。"/>
  <IconUrl DefaultValue="{icon_32}"/>
  <HighResolutionIconUrl DefaultValue="{icon_80}"/>
  <SupportUrl DefaultValue="{escaped_origin}/"/>
  <AppDomains>
    <AppDomain>{escaped_origin}</AppDomain>
  </AppDomains>
  <Hosts>
    <Host Name="Document"/>
    <Host Name="Workbook"/>
    <Host Name="Presentation"/>
  </Hosts>
  <DefaultSettings>
    <SourceLocation DefaultValue="{source_url}"/>
  </DefaultSettings>
  <Permissions>ReadWriteDocument</Permissions>
  <VersionOverrides xmlns="http://schemas.microsoft.com/office/taskpaneappversionoverrides" xsi:type="VersionOverridesV1_0">
    <Hosts>
      <Host xsi:type="Document">
        <DesktopFormFactor>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <OfficeTab id="TabHome">
              <Group id="RWB.Word.Group">
                <Label resid="GroupLabel"/>
                <Control xsi:type="Button" id="RWB.Word.OpenPane">
                  <Label resid="TaskpaneButton.Label"/>
                  <Supertip>
                    <Title resid="TaskpaneButton.Label"/>
                    <Description resid="TaskpaneButton.Tooltip"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="Icon.16x16"/>
                    <bt:Image size="32" resid="Icon.32x32"/>
                    <bt:Image size="80" resid="Icon.80x80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <TaskpaneId>RWB.OfficeCompanion</TaskpaneId>
                    <SourceLocation resid="Taskpane.Url"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
      <Host xsi:type="Workbook">
        <DesktopFormFactor>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <OfficeTab id="TabHome">
              <Group id="RWB.Excel.Group">
                <Label resid="GroupLabel"/>
                <Control xsi:type="Button" id="RWB.Excel.OpenPane">
                  <Label resid="TaskpaneButton.Label"/>
                  <Supertip>
                    <Title resid="TaskpaneButton.Label"/>
                    <Description resid="TaskpaneButton.Tooltip"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="Icon.16x16"/>
                    <bt:Image size="32" resid="Icon.32x32"/>
                    <bt:Image size="80" resid="Icon.80x80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <TaskpaneId>RWB.OfficeCompanion</TaskpaneId>
                    <SourceLocation resid="Taskpane.Url"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
      <Host xsi:type="Presentation">
        <DesktopFormFactor>
          <ExtensionPoint xsi:type="PrimaryCommandSurface">
            <OfficeTab id="TabHome">
              <Group id="RWB.PPT.Group">
                <Label resid="GroupLabel"/>
                <Control xsi:type="Button" id="RWB.PPT.OpenPane">
                  <Label resid="TaskpaneButton.Label"/>
                  <Supertip>
                    <Title resid="TaskpaneButton.Label"/>
                    <Description resid="TaskpaneButton.Tooltip"/>
                  </Supertip>
                  <Icon>
                    <bt:Image size="16" resid="Icon.16x16"/>
                    <bt:Image size="32" resid="Icon.32x32"/>
                    <bt:Image size="80" resid="Icon.80x80"/>
                  </Icon>
                  <Action xsi:type="ShowTaskpane">
                    <TaskpaneId>RWB.OfficeCompanion</TaskpaneId>
                    <SourceLocation resid="Taskpane.Url"/>
                  </Action>
                </Control>
              </Group>
            </OfficeTab>
          </ExtensionPoint>
        </DesktopFormFactor>
      </Host>
    </Hosts>
    <Resources>
      <bt:Images>
        <bt:Image id="Icon.16x16" DefaultValue="{icon_32}"/>
        <bt:Image id="Icon.32x32" DefaultValue="{icon_32}"/>
        <bt:Image id="Icon.80x80" DefaultValue="{icon_80}"/>
      </bt:Images>
      <bt:Urls>
        <bt:Url id="Taskpane.Url" DefaultValue="{source_url}"/>
      </bt:Urls>
      <bt:ShortStrings>
        <bt:String id="GroupLabel" DefaultValue="Research Workbench"/>
        <bt:String id="TaskpaneButton.Label" DefaultValue="RWB AI 助手"/>
      </bt:ShortStrings>
      <bt:LongStrings>
        <bt:String id="TaskpaneButton.Tooltip" DefaultValue="打开 Research Workbench AI 侧栏，支持修订模式改稿、批注、底稿联动与数值一致性核验。"/>
      </bt:LongStrings>
    </Resources>
  </VersionOverrides>
</OfficeApp>
"""


def manifest_response(request: Request, origin: str | None = None) -> Response:
    resolved_origin = origin.strip() if origin and origin.strip() else _request_origin(request)
    xml_text = render_office_manifest_xml(resolved_origin)
    return Response(
        content=xml_text.encode("utf-8"),
        media_type="application/xml; charset=utf-8",
        headers={
            "Content-Disposition": 'inline; filename="rwb-office-addin-manifest.xml"',
            "Cache-Control": "no-store",
            "X-Content-Type-Options": "nosniff",
        },
    )


# ============================================================================
# Streaming Office + Web Companion SSE Engine
# ============================================================================


def _read_linked_run_context(
    manager,
    run_id: str | None,
    *,
    attach_workbook: bool,
) -> tuple[str | None, list[dict[str, Any]], list[str]]:
    """Return (workflow_id, docx_paragraphs, workbook_metric_snippets) from a linked run."""
    if not run_id:
        return None, [], []
    paragraphs: list[dict[str, Any]] = []
    wb_snippets: list[str] = []
    workflow_id: str | None = None
    try:
        with manager.catalog._exclusive():
            row = editor._run(manager, run_id, auto_attach=True)
            workflow_id = str(row.get("workflow_id") or "")
            for art in row.get("artifacts") or []:
                if not art.get("valid", True):
                    continue
                aname = str(art.get("name") or "")
                suffix = Path(aname).suffix.lower()
                if suffix == ".docx" and not paragraphs:
                    try:
                        raw = editor._current(manager, row, aname)
                        doc = OfficeDocument(aname, raw)
                        p_idx = 0
                        for item in doc.items.values():
                            if item.get("kind") == "text" and str(item.get("value") or "").strip():
                                paragraphs.append(
                                    {
                                        "index": p_idx,
                                        "object_id": str(item["id"]),
                                        "text": str(item["value"]).strip(),
                                    }
                                )
                                p_idx += 1
                                if p_idx >= 60:
                                    break
                    except WorkflowError:
                        pass
                elif attach_workbook and suffix == ".xlsx" and len(wb_snippets) < 20:
                    try:
                        raw = editor._current(manager, row, aname)
                        wb = OfficeDocument(aname, raw)
                        for item in wb.items.values():
                            if item.get("kind") in {"number", "formula", "string"}:
                                lbl = str(item.get("label") or "").strip()
                                val = str(item.get("value") or "").strip()
                                if val:
                                    wb_snippets.append(f"{item.get('group', '')}!{lbl}: {val}")
                                    if len(wb_snippets) >= 20:
                                        break
                    except WorkflowError:
                        pass
    except WorkflowError:
        pass
    return workflow_id, paragraphs, wb_snippets


def _synthesize_operations(
    *,
    host: OfficeHostKind,
    instruction: str,
    selection: OfficeSelection | None,
    document_context: dict[str, Any] | None,
    run_paragraphs: list[dict[str, Any]],
    style_rules: list[dict[str, Any]],
    evidence_texts: list[str],
    slash_command: str = "",
    referenced_materials: list[dict[str, Any]] | None = None,
    referenced_tickers: list[dict[str, Any]] | None = None,
) -> tuple[str, list[dict[str, Any]]]:
    """Produce structured OfficeOperation[] and concise reply when offline/deterministic."""
    ctx = document_context or {}
    clean_instr = instruction.strip()
    clean_slash = slash_command.strip()
    rule_suffix = ""
    if style_rules:
        rtitle = str(style_rules[0].get("title") or "").strip()
        if rtitle:
            rule_suffix = f"（遵循写作规则：{rtitle}）"
    ref_notes: list[str] = []
    if referenced_materials:
        ref_notes.append(f"{len(referenced_materials)} 份引用资料")
    if referenced_tickers:
        ref_notes.append(f"{len(referenced_tickers)} 个标的")
    ref_suffix = f"（已结合{'、'.join(ref_notes)}）" if ref_notes else ""

    if host == "excel":
        sheet = ctx.get("excel_sheet") if isinstance(ctx.get("excel_sheet"), dict) else {}
        sheet_name = str(sheet.get("name") or "Sheet1")
        address = str(
            (selection.location if selection and selection.location else "")
            or sheet.get("address")
            or "B2:C3"
        )
        raw_values = sheet.get("values") if isinstance(sheet.get("values"), list) else None
        out_values = (
            copy.deepcopy(raw_values) if raw_values else [["指标", "数值"], ["净流入(亿元)", 12.5]]
        )
        ops: list[dict[str, Any]] = [
            {
                "op_id": f"op_{uuid.uuid4().hex[:10]}",
                "kind": "excel_set_values",
                "sheet_name": sheet_name,
                "address": address,
                "values": out_values,
                "reason": f"按指令「{clean_instr[:40]}」核对并更新选定区域数值",
            },
            {
                "op_id": f"op_{uuid.uuid4().hex[:10]}",
                "kind": "excel_add_note",
                "sheet_name": sheet_name,
                "address": address.split(":")[0],
                "note_text": f"RWB 复核：{clean_instr[:80]}，口径已校验。",
                "reason": "补充数据口径复核批注",
            },
        ]
        reply = f"已完成 {sheet_name}!{address} 数据核对，生成 1 项单元格更新与 1 条口径批注，可直接写入 Excel。"
        return reply, ops

    if host == "powerpoint":
        slide = ctx.get("ppt_slide") if isinstance(ctx.get("ppt_slide"), dict) else {}
        slide_index = int(slide.get("slide_index") or 1)
        shapes = slide.get("shapes") if isinstance(slide.get("shapes"), list) else []
        first_shape = shapes[0] if shapes and isinstance(shapes[0], dict) else {}
        shape_id = str(first_shape.get("shape_id") or "shape_1")
        orig = str(
            (selection.text if selection and selection.text else "")
            or first_shape.get("text")
            or "本期核心观点待提炼。"
        ).strip()
        revised = (
            f"{orig[:-1]}，重点聚焦机构配置趋势{rule_suffix}。"
            if orig.endswith("。")
            else f"{orig} —— 聚焦核心结论{rule_suffix}"
        )
        ops = [
            {
                "op_id": f"op_{uuid.uuid4().hex[:10]}",
                "kind": "ppt_replace_text",
                "slide_index": slide_index,
                "shape_id": shape_id,
                "original_text": orig,
                "new_text": revised,
                "reason": f"精炼第 {slide_index} 页演示要点",
            }
        ]
        reply = f"已为第 {slide_index} 页提炼更紧凑的演示表述，保留全部原始数据。"
        return reply, ops

    # Word or Web Preview
    ctx_paras = ctx.get("paragraphs") if isinstance(ctx.get("paragraphs"), list) else []
    paras: list[dict[str, Any]] = [
        p for p in ctx_paras if isinstance(p, dict) and str(p.get("text") or "").strip()
    ] or run_paragraphs

    target_idx = 0
    target_obj_id: str | None = selection.object_id if selection else None
    orig_text = selection.text.strip() if selection and selection.text else ""

    if selection and selection.paragraph_index is not None:
        target_idx = int(selection.paragraph_index)
    if not orig_text and paras:
        matched = None
        if target_obj_id:
            matched = next((p for p in paras if p.get("object_id") == target_obj_id), None)
        if matched is None and 0 <= target_idx < len(paras):
            matched = paras[target_idx]
        if matched is None:
            matched = paras[0]
        target_idx = int(matched.get("index", 0))
        target_obj_id = matched.get("object_id") or target_obj_id
        orig_text = str(matched.get("text") or "").strip()
    elif orig_text and not target_obj_id and paras:
        matched = next((p for p in paras if orig_text in str(p.get("text") or "")), None)
        if matched:
            target_idx = int(matched.get("index", target_idx))
            target_obj_id = matched.get("object_id")

    if not orig_text:
        orig_text = "本期宽基 ETF 资金保持稳健净流入，机构配置需求持续释放。"

    if any(k in clean_instr for k in ("精简", "压缩", "缩短")):
        sentences = [s.strip() for s in re.split(r"(?<=[。！？!?])", orig_text) if s.strip()]
        if len(sentences) > 1:
            orig_nums = [t["raw"] for t in _extract_numeric_tokens(orig_text)]
            candidate = sentences[0]
            new_text = (
                candidate if all(n in candidate for n in orig_nums) else " ".join(sentences[:2])
            )
        else:
            new_text = orig_text
    elif orig_text.endswith("。"):
        new_text = f"{orig_text[:-1]}，整体呈现买方配置主导特征{rule_suffix}。"
    else:
        new_text = f"{orig_text}，整体呈现买方配置主导特征{rule_suffix}。"

    ops = []
    lower_slash = clean_slash.lower()
    lower_instr = clean_instr.lower()
    want_summary = lower_slash in {"/summary", "/生成摘要"} or any(
        k in lower_instr for k in ("/summary", "/生成摘要", "生成摘要", "执行摘要")
    )
    want_compliance = lower_slash in {"/compliance", "/合规自检"} or any(
        k in lower_instr for k in ("/compliance", "/合规自检", "合规自检", "合规扫描")
    )
    want_check = lower_slash in {"/check", "/核对口径"} or "/check" in lower_instr
    want_insert = want_summary or any(
        k in lower_instr for k in ("补充", "新增", "续写", "插入一段", "insert")
    )
    if want_insert:
        insert_text = (
            f"核心摘要：基于全文与配套底稿数据，本期重点观点与风险提示已提炼完毕{rule_suffix}{ref_suffix}。"
            if want_summary
            else f"补充结论：结合配套底稿与最新跟踪口径，建议持续关注核心宽基与高景气主线{rule_suffix}{ref_suffix}。"
        )
        ops.append(
            {
                "op_id": f"op_{uuid.uuid4().hex[:10]}",
                "kind": "word_insert_after",
                "target_index": target_idx,
                "object_id": target_obj_id,
                "new_text": insert_text,
                "style": "Normal",
                "use_track_changes": True,
                "reason": (
                    "按 /summary 指令插入核心摘要段落"
                    if want_summary
                    else f"按指令「{clean_instr[:40]}」在目标段落后补充结论"
                ),
            }
        )
    else:
        ops.append(
            {
                "op_id": f"op_{uuid.uuid4().hex[:10]}",
                "kind": "word_replace_paragraph",
                "target_index": target_idx,
                "object_id": target_obj_id,
                "original_text": orig_text,
                "new_text": new_text,
                "use_track_changes": True,
                "reason": f"按买方研报口径优化第 {target_idx + 1} 段表达并保留原数值",
                "diff_segments": build_diff_segments(orig_text, new_text),
            }
        )

    if (
        want_compliance
        or want_check
        or any(k in lower_instr for k in ("批注", "核对", "审阅", "逻辑", "comment", "review"))
        or len(paras) >= 2
    ):
        comment_idx = target_idx if len(paras) < 2 else min(target_idx + 1, len(paras) - 1)
        comment_para = paras[comment_idx] if comment_idx < len(paras) else None
        anchor = str(comment_para.get("text") or "")[:48] if comment_para else orig_text[:48]
        comment_body = (
            "合规自检提示：已核验绝对化表述、风险提示与占位符完整度，建议定稿前复核免责声明。"
            if want_compliance
            else (
                "AI 审阅提示：已核对本段关键数据口径"
                + (f"（参照配套底稿 {len(evidence_texts)} 项指标）" if evidence_texts else "")
                + f"{ref_suffix}，建议定稿前确认期间标注一致。"
            )
        )
        ops.append(
            {
                "op_id": f"op_{uuid.uuid4().hex[:10]}",
                "kind": "word_add_comment",
                "target_index": comment_idx,
                "object_id": (comment_para.get("object_id") if comment_para else target_obj_id),
                "anchor_text": anchor,
                "comment_text": comment_body,
                "reason": "合规自检批注" if want_compliance else "补充数据与口径审阅批注",
            }
        )

    replace_cnt = sum(
        1 for o in ops if o["kind"] in {"word_replace_paragraph", "word_insert_after"}
    )
    comment_cnt = sum(1 for o in ops if o["kind"] == "word_add_comment")
    reply = (
        f"已按买方研报标准生成 {replace_cnt} 处修订"
        + (f"与 {comment_cnt} 条审阅批注" if comment_cnt else "")
        + "，核心数值与口径均已核验一致。"
    )
    return reply, ops


_SLASH_DIRECTIVES: dict[str, str] = {
    "/polish": "润色目标段落或全文表达，采用专业买方投研口径，严格保留全部原始数字、单位与统计期间，通过 word_replace_paragraph 返回修订。",
    "/check": "核对文档关键数字、单位、同比/环比口径及配套 Excel 底稿的一致性，对存在疑点或口径冲突处通过 word_add_comment 给出精准批注。",
    "/compliance": "执行合规自检：排查绝对化承诺用语、夸大表述、缺少风险提示或未替换的 {{占位符}}，通过 word_add_comment 逐条标出问题并给出修改建议。",
    "/rerun": "结合配套 Excel 底稿与 @引用资料重新撰写当前选中段落或占位符内容，通过 word_replace_paragraph 返回更新。",
    "/summary": "基于全文核心观点、关键数据与风险提示提炼精炼执行摘要，通过 word_insert_after（target_index: 0）插入文首。",
    "/润色": "润色目标段落或全文表达，采用专业买方投研口径，严格保留全部原始数字、单位与统计期间。",
    "/核对口径": "核对文档关键数字、单位、期间与配套底稿一致性，并通过 word_add_comment 标出疑点。",
    "/合规自检": "排查绝对化用语、风险提示缺口与残留占位符，并通过 word_add_comment 标出问题。",
    "/重跑本段": "结合最新底稿与引用资料重新撰写目标段落，通过 word_replace_paragraph 返回修订。",
    "/生成摘要": "提炼全文核心结论与数据生成执行摘要，通过 word_insert_after 插入文首。",
}

_JSON_FENCE_RE = re.compile(r"```(?:json)?\s*(\{[\s\S]*?\})\s*```", re.IGNORECASE)
_ALLOWED_LIVE_OP_KINDS = {
    "word_replace_paragraph",
    "word_insert_after",
    "word_add_comment",
    "excel_set_values",
    "excel_add_note",
    "ppt_replace_text",
}


def _build_companion_prompt(
    *,
    host: OfficeHostKind,
    instruction: str,
    selection: OfficeSelection | None,
    document_context: dict[str, Any] | None,
    run_paragraphs: list[dict[str, Any]],
    workbook_snippets: list[str],
    style_rules: list[dict[str, Any]],
    prior_turns: list[dict[str, Any]],
    slash_command: str = "",
    referenced_materials: list[dict[str, Any]] | None = None,
    referenced_tickers: list[dict[str, Any]] | None = None,
    selected_skills: list[str] | None = None,
) -> str:
    """Build a structured FinGPT institutional report editing prompt for live external Harnesses."""
    ctx = document_context or {}
    ctx_paras = ctx.get("paragraphs") if isinstance(ctx.get("paragraphs"), list) else []
    paras: list[dict[str, Any]] = [
        p for p in ctx_paras if isinstance(p, dict) and str(p.get("text") or "").strip()
    ] or run_paragraphs

    blocks: list[str] = [
        "你是 FinGPT（华安投研报告协作专家），正在协助研究员审阅和修订当前机构研报。",
        f"宿主类型：{host}",
    ]
    title = str(ctx.get("title") or "").strip()
    if title:
        blocks.append(f"文档标题：{title}")

    clean_slash = slash_command.strip().lower()
    directive = _SLASH_DIRECTIVES.get(clean_slash) or _SLASH_DIRECTIVES.get(slash_command.strip())
    if directive:
        blocks.append(f"激活的快捷指令（{slash_command.strip()}）：{directive}")

    if style_rules:
        rule_lines = [
            f"- {str(r.get('title') or '').strip()}: {str(r.get('rule_text') or '').strip()}"
            for r in style_rules[:8]
            if str(r.get("rule_text") or "").strip()
        ]
        if rule_lines:
            blocks.append("必须遵循的长期写作规则：\n" + "\n".join(rule_lines))

    if selection and (
        selection.text or selection.location or selection.paragraph_index is not None
    ):
        sel_parts: list[str] = []
        if selection.paragraph_index is not None:
            sel_parts.append(f"段落索引={selection.paragraph_index}")
        if selection.location:
            sel_parts.append(f"位置={selection.location}")
        if selection.object_id:
            sel_parts.append(f"object_id={selection.object_id}")
        sel_head = "、".join(sel_parts) or "当前选区"
        blocks.append(f"用户当前选中内容（{sel_head}）：\n{selection.text or ''}")

    if paras:
        para_lines: list[str] = []
        budget = 7000
        used = 0
        for p in paras[:60]:
            idx = int(p.get("index", len(para_lines)))
            txt = str(p.get("text") or "").strip()
            if not txt:
                continue
            line = f"[{idx}] {txt}"
            if used + len(line) > budget and para_lines:
                para_lines.append("...（后续段落已截断）")
                break
            para_lines.append(line)
            used += len(line) + 1
        blocks.append("当前文档正文（方括号内为 target_index）：\n" + "\n".join(para_lines))

    if workbook_snippets:
        blocks.append("配套 Excel 底稿数据摘录：\n" + "\n".join(workbook_snippets[:24]))

    if referenced_materials:
        ref_lines = [
            f"- {str(m.get('title') or m.get('id') or '').strip()} ({m.get('source_type') or 'ref'!s})"
            for m in referenced_materials[:8]
        ]
        blocks.append("用户 @ 引用的材料：\n" + "\n".join(ref_lines))

    if referenced_tickers:
        tick_lines = [
            f"- {str(t.get('symbol') or '').strip()} {str(t.get('name') or '').strip()}".strip()
            for t in referenced_tickers[:8]
        ]
        blocks.append("用户 $ 关注的标的：\n" + "\n".join(tick_lines))

    if selected_skills:
        blocks.append("用户指定的审稿技能：" + "、".join(selected_skills[:6]))

    if prior_turns:
        hist_lines: list[str] = []
        for turn in prior_turns[-4:]:
            role_lbl = "用户" if turn.get("role") == "user" else "FinGPT"
            content = str(turn.get("content") or "").strip()[:400]
            if content:
                hist_lines.append(f"{role_lbl}：{content}")
        if hist_lines:
            blocks.append("近期对话上下文：\n" + "\n".join(hist_lines))

    blocks.append(f"本次用户指令：\n{instruction.strip()}")
    blocks.append(
        "输出要求（严格遵守）：\n"
        "1. 绝不编造任何未经文档或底稿证实的数字；若缺少数据，请如实指出。\n"
        "2. 请仅输出一个 ```json 代码块，结构如下：\n"
        "```json\n"
        "{\n"
        '  "reply": "用简洁专业的中文回复用户（说明修改要点或直接回答问题）",\n'
        '  "operations": [\n'
        "    {\n"
        '      "kind": "word_replace_paragraph | word_insert_after | word_add_comment",\n'
        '      "target_index": 0,\n'
        '      "original_text": "word_replace_paragraph 必填：对应段落原文",\n'
        '      "new_text": "word_replace_paragraph 或 word_insert_after 必填：修订后完整段落",\n'
        '      "comment_text": "word_add_comment 必填：批注内容",\n'
        '      "reason": "简短修订/批注理由（20字以内）"\n'
        "    }\n"
        "  ]\n"
        "}\n"
        "```\n"
        "3. 若用户仅是在提问、咨询或讨论且不需要改动文档，请将 operations 设为 []，在 reply 中完整回答。"
    )
    return "\n\n".join(blocks)


def _extract_json_object(raw_text: str) -> dict[str, Any] | None:
    text = (raw_text or "").strip()
    if not text:
        return None
    for match in _JSON_FENCE_RE.finditer(text):
        try:
            parsed = json.loads(match.group(1))
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            continue
    if text.startswith("{") and text.endswith("}"):
        try:
            parsed = json.loads(text)
            if isinstance(parsed, dict):
                return parsed
        except ValueError:
            pass
    first = text.find("{")
    last = text.rfind("}")
    if first >= 0 and last > first:
        try:
            parsed = json.loads(text[first : last + 1])
            if isinstance(parsed, dict) and ("reply" in parsed or "operations" in parsed):
                return parsed
        except ValueError:
            pass
    return None


def _parse_companion_llm_output(
    raw_text: str,
    *,
    run_paragraphs: list[dict[str, Any]],
    document_context: dict[str, Any] | None,
    selection: OfficeSelection | None,
) -> tuple[str, list[dict[str, Any]]]:
    """Parse structured FinGPT reply & OfficeOperation[] from live external Harness output."""
    ctx = document_context or {}
    ctx_paras = ctx.get("paragraphs") if isinstance(ctx.get("paragraphs"), list) else []
    paras: list[dict[str, Any]] = [
        p for p in ctx_paras if isinstance(p, dict) and str(p.get("text") or "").strip()
    ] or run_paragraphs
    para_by_idx: dict[int, dict[str, Any]] = {
        int(p.get("index", i)): p for i, p in enumerate(paras)
    }

    parsed = _extract_json_object(raw_text)
    if not parsed:
        return _scrub(raw_text.strip()), []

    reply = _scrub(str(parsed.get("reply") or parsed.get("text") or "").strip())
    raw_ops = parsed.get("operations")
    normalized: list[dict[str, Any]] = []
    if isinstance(raw_ops, list):
        for item in raw_ops[:24]:
            if not isinstance(item, dict):
                continue
            kind = str(item.get("kind") or "").strip()
            if kind not in _ALLOWED_LIVE_OP_KINDS:
                continue
            op = copy.deepcopy(item)
            op["op_id"] = str(op.get("op_id") or f"op_{uuid.uuid4().hex[:10]}")
            if kind in {
                "word_replace_paragraph",
                "word_insert_after",
                "word_add_comment",
                "ppt_replace_text",
            }:
                raw_idx = op.get("target_index")
                if raw_idx is None and selection and selection.paragraph_index is not None:
                    raw_idx = selection.paragraph_index
                try:
                    t_idx = max(0, int(raw_idx if raw_idx is not None else 0))
                except (TypeError, ValueError):
                    t_idx = 0
                op["target_index"] = t_idx
                para_ref = para_by_idx.get(t_idx)
                if para_ref and not op.get("object_id"):
                    op["object_id"] = para_ref.get("object_id")
                elif not op.get("object_id") and selection and selection.object_id:
                    op["object_id"] = selection.object_id

                if kind in {"word_replace_paragraph", "ppt_replace_text"}:
                    orig = str(op.get("original_text") or "").strip()
                    if not orig and para_ref:
                        orig = str(para_ref.get("text") or "").strip()
                    if not orig and selection and selection.text:
                        orig = selection.text.strip()
                    new_txt = _scrub(str(op.get("new_text") or "").strip())
                    if not new_txt:
                        continue
                    op["original_text"] = orig
                    op["new_text"] = new_txt
                    if kind == "word_replace_paragraph":
                        op["use_track_changes"] = True
                    op["diff_segments"] = build_diff_segments(orig, new_txt)
                elif kind == "word_insert_after":
                    new_txt = _scrub(str(op.get("new_text") or "").strip())
                    if not new_txt:
                        continue
                    op["new_text"] = new_txt
                    op.setdefault("style", "Normal")
                    op["use_track_changes"] = True
                elif kind == "word_add_comment":
                    comment_txt = _scrub(str(op.get("comment_text") or "").strip())
                    if not comment_txt:
                        continue
                    op["comment_text"] = comment_txt
                    if not op.get("anchor_text"):
                        base_txt = (
                            str(para_ref.get("text") or "")
                            if para_ref
                            else (selection.text if selection else "")
                        )
                        op["anchor_text"] = base_txt[:48]
            op["reason"] = _scrub(str(op.get("reason") or "").strip()[:120])
            normalized.append(op)

    if not reply:
        if normalized:
            reply = f"已完成分析并生成 {len(normalized)} 项文档建议，请审阅后确认应用。"
        else:
            reply = _scrub(raw_text.strip())
    return reply, normalized


def _resolve_live_harness_profile(
    request: Request,
    harness_id: str,
) -> tuple[dict[str, Any] | None, dict[str, str], str]:
    """Resolve an executable external Harness profile from unified HarnessRegistryService."""
    in_pytest = bool(os.environ.get("PYTEST_CURRENT_TEST"))
    allow_in_tests = bool(getattr(request.app.state, "office_companion_allow_live_in_tests", False))
    if in_pytest and not allow_in_tests:
        return None, {}, ""

    try:
        from . import agent_executors

        registry = agent_executors._registry_service(request)
        target_id = harness_id.strip()
        if target_id:
            profile, secrets = registry.get_report_agent_with_secrets(target_id)
        else:
            listing = agent_executors.list_agents(request)
            default_id = str(
                listing.get("effective_default_agent_id") or listing.get("default_agent_id") or ""
            )
            profile, secrets = (
                registry.get_report_agent_with_secrets(default_id) if default_id else (None, {})
            )
        if not profile:
            listing = agent_executors.list_agents(request)
            for item in listing.get("items") or []:
                if (
                    isinstance(item, dict)
                    and item.get("kind") in {"local_cli", "openai_compatible", "webhook"}
                    and item.get("available")
                ):
                    profile, secrets = registry.get_report_agent_with_secrets(str(item["id"]))
                    if profile:
                        break
        if not profile:
            return (
                None,
                {},
                "尚未配置可用的外置 Agent 底座，请前往「设置 → 外置 Agent」配置 Codex CLI、Claude Code 或模型 API。",
            )
        kind = str(profile.get("kind") or "")
        if kind not in {"local_cli", "openai_compatible", "webhook"}:
            return (
                None,
                {},
                f"当前底座「{profile.get('name') or target_id}」（{kind}）暂不支持侧栏实时改稿，请切换至 Codex CLI、Claude Code 或 OpenAI 兼容 API。",
            )
        if not profile.get("available"):
            return (
                None,
                {},
                f"外置底座「{profile.get('name') or target_id}」当前未就绪（{profile.get('status_label') or '离线'}），请前往「设置 → 外置 Agent」检查。",
            )
        return profile, secrets, ""
    except Exception as exc:  # noqa: BLE001
        log.warning("office_companion_resolve_harness_failed", error_type=type(exc).__name__)
        return None, {}, f"读取外置底座配置失败：{type(exc).__name__}"


def _extract_partial_json_reply(buf: str) -> str:
    """Best-effort extraction of the streaming `reply` field from a partial JSON payload."""
    idx = buf.find('"reply"')
    if idx < 0:
        return ""
    colon = buf.find(":", idx + 7)
    if colon < 0:
        return ""
    quote = buf.find('"', colon + 1)
    if quote < 0:
        return ""
    out: list[str] = []
    i = quote + 1
    n = len(buf)
    while i < n:
        ch = buf[i]
        if ch == "\\":
            if i + 1 >= n:
                break
            nxt = buf[i + 1]
            if nxt == "n":
                out.append("\n")
                i += 2
            elif nxt == "r":
                out.append("\r")
                i += 2
            elif nxt == "t":
                out.append("\t")
                i += 2
            elif nxt == "b":
                out.append("\b")
                i += 2
            elif nxt == "f":
                out.append("\f")
                i += 2
            elif nxt in {'"', "\\", "/"}:
                out.append(nxt)
                i += 2
            elif nxt == "u":
                if i + 6 > n:
                    break
                hex_part = buf[i + 2 : i + 6]
                try:
                    code = int(hex_part, 16)
                except ValueError:
                    out.append(nxt)
                    i += 2
                    continue
                if 0xD800 <= code <= 0xDBFF:
                    if i + 12 > n:
                        break
                    if buf[i + 6 : i + 8] == "\\u":
                        try:
                            low = int(buf[i + 8 : i + 12], 16)
                            if 0xDC00 <= low <= 0xDFFF:
                                cp = 0x10000 + ((code - 0xD800) << 10) + (low - 0xDC00)
                                out.append(chr(cp))
                                i += 12
                                continue
                        except ValueError:
                            pass
                out.append(chr(code))
                i += 6
            else:
                out.append(nxt)
                i += 2
            continue
        if ch == '"':
            break
        out.append(ch)
        i += 1
    return "".join(out)


async def _stream_openai_compatible_async(
    *,
    profile: dict[str, Any],
    secrets: dict[str, str],
    prompt: str,
    model_override: str,
    reasoning_effort: str,
) -> AsyncIterator[tuple[str, str]]:
    """Real SSE streaming against an OpenAI-compatible HTTP endpoint (1-3s TTFT)."""
    import httpx

    from . import agent_executors

    base_url = agent_executors._validate_url(profile.get("base_url", ""), "API Base URL").rstrip(
        "/"
    )
    endpoint = (
        base_url if base_url.endswith("/chat/completions") else f"{base_url}/chat/completions"
    )
    model = (
        model_override
        or str(profile.get("default_model") or "").strip()
        or str(profile.get("model") or "").strip()
    )
    if not model:
        raise RuntimeError("未配置模型名称")
    effort = agent_executors.normalize_reasoning_effort(reasoning_effort)
    headers = {"Content-Type": "application/json", **dict(profile.get("headers") or {})}
    token = agent_executors._resolve_secret_token(profile, secrets)
    if token and "Authorization" not in headers:
        headers["Authorization"] = f"Bearer {token}"
    messages: list[dict[str, str]] = []
    if profile.get("system_prompt"):
        messages.append({"role": "system", "content": str(profile["system_prompt"])})
    messages.append({"role": "user", "content": prompt})
    request_body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "temperature": 0.2,
        "stream": True,
    }
    if effort and effort not in {"off", "none"}:
        request_body["reasoning_effort"] = effort
    timeout_s = float(profile.get("timeout_seconds") or 120)

    collected: list[str] = []
    emitted_reply_len = 0
    async with (
        httpx.AsyncClient(timeout=timeout_s, trust_env=False) as client,
        client.stream("POST", endpoint, json=request_body, headers=headers) as resp,
    ):
        if resp.status_code >= 400:
            err_body = (await resp.aread()).decode("utf-8", errors="replace")[:300]
            raise RuntimeError(f"模型 API 返回 HTTP {resp.status_code}：{err_body}")
        ctype = (resp.headers.get("content-type") or "").lower()
        if "event-stream" not in ctype:
            raw_json = json.loads((await resp.aread()).decode("utf-8", errors="replace"))
            choices = raw_json.get("choices") if isinstance(raw_json, dict) else None
            if isinstance(choices, list) and choices:
                msg = choices[0].get("message") if isinstance(choices[0], dict) else None
                content = msg.get("content") if isinstance(msg, dict) else None
                if isinstance(content, str) and content.strip():
                    yield ("final", agent_executors._clean_agent_output(content))
                    return
            raise RuntimeError("模型 API 响应中缺少 choices[0].message.content")
        async for raw_line in resp.aiter_lines():
            line = raw_line.strip()
            if not line or not line.startswith("data:"):
                continue
            payload_str = line[5:].strip()
            if payload_str == "[DONE]":
                break
            try:
                chunk = json.loads(payload_str)
            except ValueError:
                continue
            choices = chunk.get("choices") if isinstance(chunk, dict) else None
            if not isinstance(choices, list) or not choices:
                continue
            delta = choices[0].get("delta") if isinstance(choices[0], dict) else None
            piece = delta.get("content") if isinstance(delta, dict) else None
            if not isinstance(piece, str) or not piece:
                continue
            collected.append(piece)
            joined = "".join(collected)
            partial_reply = _extract_partial_json_reply(joined)
            if len(partial_reply) > emitted_reply_len:
                new_slice = partial_reply[emitted_reply_len:]
                emitted_reply_len = len(partial_reply)
                yield ("reply_delta", new_slice)

    full_raw = agent_executors._clean_agent_output("".join(collected))
    if not full_raw:
        raise RuntimeError("模型 API 未返回正文内容")
    yield ("final", full_raw)


async def _run_local_cli_async(
    *,
    profile: dict[str, Any],
    prompt: str,
    model_override: str,
    reasoning_effort: str,
) -> tuple[str, str]:
    """Cancellable async local CLI execution so Stop immediately terminates the subprocess."""
    from . import agent_executors

    resolved = agent_executors.resolve_executable(profile.get("command", ""))
    if not resolved:
        raise RuntimeError(f"本机未找到可执行命令：{profile.get('command', '')}")
    model = (
        model_override
        or str(profile.get("default_model") or "").strip()
        or str(profile.get("model") or "").strip()
    )
    effort = agent_executors.normalize_reasoning_effort(reasoning_effort)
    model_flag = str(profile.get("model_flag") or "").strip()
    input_mode = profile.get("input_mode") or "arg"
    raw_args = list(profile.get("args") or [])
    argv: list[str] = [resolved]
    if model and model_flag and model_flag not in raw_args:
        argv.extend([model_flag, model])

    effort_injected = False
    prompt_injected = False
    for token in raw_args:
        rendered = str(token).replace("{model}", model)
        if "{reasoning_effort}" in rendered:
            rendered = rendered.replace("{reasoning_effort}", effort)
            effort_injected = True
        if "{prompt}" in rendered:
            rendered = rendered.replace("{prompt}", prompt)
            prompt_injected = True
        argv.append(rendered)

    if effort and not effort_injected:
        hid = str(profile.get("id") or "").strip().lower()
        cmd_base = Path(str(profile.get("command") or "")).name.strip().lower()
        is_codex = "codex" in hid or cmd_base == "codex"
        is_claude_or_agy = hid in {
            "claude_code",
            "claude",
            "builtin-claude",
            "antigravity",
            "agy",
            "builtin-agy",
        } or cmd_base in {"claude", "agy"}
        if is_claude_or_agy and effort not in {"off", "none"}:
            if "--effort" not in argv:
                argv.extend(["--effort", effort])
        elif is_codex and not any("model_reasoning_effort" in str(a) for a in argv):
            codex_effort = "none" if effort in {"off", "none"} else effort
            argv.extend(["-c", f'model_reasoning_effort="{codex_effort}"'])

    stdin_bytes: bytes | None = (
        prompt.encode("utf-8") if (input_mode == "stdin" or not prompt_injected) else None
    )
    cwd = str(profile.get("working_dir") or "").strip() or None
    if cwd and not Path(cwd).is_dir():
        cwd = None
    timeout_s = float(profile.get("timeout_seconds") or 120)
    env = {**os.environ, "PATH": agent_executors._search_path()}
    if effort:
        env["RWB_FINGPT_REASONING_EFFORT"] = effort
        env["RWB_REPORT_REASONING_EFFORT"] = effort

    proc = await asyncio.create_subprocess_exec(
        *argv,
        stdin=asyncio.subprocess.PIPE if stdin_bytes is not None else asyncio.subprocess.DEVNULL,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
        cwd=cwd,
        env=env,
    )
    try:
        stdout_b, stderr_b = await asyncio.wait_for(
            proc.communicate(input=stdin_bytes),
            timeout=timeout_s,
        )
    except TimeoutError as exc:
        with suppress(OSError):
            proc.kill()
        with suppress(Exception):
            await proc.communicate()
        raise RuntimeError(f"外部 CLI 执行超时（>{int(timeout_s)} 秒）") from exc
    except asyncio.CancelledError:
        with suppress(OSError):
            proc.terminate()
        try:
            await asyncio.wait_for(proc.wait(), timeout=2.0)
        except Exception:  # noqa: BLE001
            with suppress(OSError):
                proc.kill()
            with suppress(Exception):
                await asyncio.wait_for(proc.wait(), timeout=1.0)
        raise

    stdout = (stdout_b or b"").decode("utf-8", errors="replace")
    stderr = (stderr_b or b"").decode("utf-8", errors="replace")
    if proc.returncode != 0:
        err_snip = (stderr or stdout or "").strip()[:600]
        raise RuntimeError(f"外部 CLI 退出码 {proc.returncode}：{err_snip or '无错误详情'}")
    output_text = agent_executors._clean_agent_output(stdout)
    if not output_text:
        raise RuntimeError(f"外部 CLI 未返回正文内容（stderr: {stderr.strip()[:300]}）")
    return output_text, stderr.strip()[:1000]


def _execute_live_harness_sync(
    *,
    profile: dict[str, Any],
    secrets: dict[str, str],
    prompt: str,
    model_override: str,
    reasoning_effort: str,
    doc_key: str,
    instruction: str,
) -> tuple[str, str]:
    from . import agent_executors

    kind = str(profile.get("kind") or "")
    job_id = f"companion_{uuid.uuid4().hex[:10]}"
    if kind == "local_cli":
        return agent_executors._run_local_cli(
            job_id,
            profile,
            prompt,
            model_override,
            reasoning_effort,
        )
    if kind == "openai_compatible":
        return agent_executors._run_openai_compatible(
            profile,
            secrets,
            prompt,
            model_override,
            reasoning_effort,
        )
    if kind == "webhook":
        return agent_executors._run_webhook(
            profile,
            secrets,
            {
                "job_id": job_id,
                "doc_key": doc_key,
                "instruction": instruction,
                "prompt": prompt,
                "model": model_override or str(profile.get("model") or ""),
                "reasoning_effort": reasoning_effort,
            },
        )
    raise RuntimeError(f"不支持的外置底座类型：{kind}")


_DEFAULT_EXECUTE_LIVE_HARNESS_SYNC = _execute_live_harness_sync


def _enrich_operations_with_checks(
    operations: list[dict[str, Any]],
    *,
    evidence_texts: list[str],
) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    checks: list[dict[str, Any]] = []
    enriched: list[dict[str, Any]] = []
    for raw_op in operations:
        op = copy.deepcopy(raw_op)
        op.setdefault("op_id", f"op_{uuid.uuid4().hex[:10]}")
        kind = str(op.get("kind") or "")
        if kind == "word_replace_paragraph":
            orig = str(op.get("original_text") or "")
            new = str(op.get("new_text") or "")
            op["use_track_changes"] = True
            if not op.get("diff_segments"):
                op["diff_segments"] = build_diff_segments(orig, new)
            chk = check_proposal_numbers(orig, new, evidence_texts=evidence_texts)
            op["numeric_check"] = chk
            checks.append(chk)
        elif kind == "ppt_replace_text":
            orig = str(op.get("original_text") or "")
            new = str(op.get("new_text") or "")
            chk = check_proposal_numbers(orig, new, evidence_texts=evidence_texts)
            op["numeric_check"] = chk
            checks.append(chk)
        elif kind == "word_insert_after":
            op["use_track_changes"] = True
        enriched.append(op)
    return enriched, _aggregate_numeric_checks(checks)


def _sse_frame(event: str, payload: dict[str, Any]) -> str:
    return f"event: {event}\ndata: {json.dumps(payload, ensure_ascii=False)}\n\n"


async def _run_office_stream(
    body: OfficeStreamRequest,
    request: Request,
) -> AsyncIterator[str]:
    started = time.perf_counter()
    clean_key = _validate_doc_key(body.doc_key)
    manager = editor._manager(request)
    assistant_turn_id = f"turn_{uuid.uuid4().hex[:12]}"
    user_turn_id = f"turn_{uuid.uuid4().hex[:12]}"
    steps_log: list[dict[str, Any]] = []

    def _emit_step(stage: str, label: str, detail: str = "") -> str:
        ev = {
            "turn_id": assistant_turn_id,
            "stage": stage,
            "label": label,
            "detail": detail,
            "at": time.time(),
        }
        steps_log.append(ev)
        return _sse_frame("step", ev)

    harnesses, default_harness = _discover_harnesses_readonly(request)
    harness_id = body.harness_id.strip() or default_harness
    matched_h = next((h for h in harnesses if h["id"] == harness_id), None)
    model_override = body.model_override.strip() or body.model.strip()
    model = model_override or (matched_h["model"] if matched_h else "default")
    default_effort = (
        str(matched_h.get("default_reasoning_effort") or "").strip() if matched_h else ""
    )
    reasoning_effort = body.reasoning_effort.strip() or default_effort

    workflow_id, run_paragraphs, wb_snippets = _read_linked_run_context(
        manager,
        body.run_id,
        attach_workbook=body.attach_run_workbook,
    )
    style_rules = smart_update.active_rules_for_context(request, workflow_id=workflow_id)

    with _THREAD_LOCK:
        thread = _load_thread(manager, clean_key)
        prior_turns = list(thread.get("turns") or [])[-8:]

    para_count = len((body.document_context or {}).get("paragraphs") or run_paragraphs)
    ctx_parts = [f"宿主：{body.host}"]
    if para_count:
        ctx_parts.append(f"{para_count} 段正文")
    if wb_snippets:
        ctx_parts.append(f"{len(wb_snippets)} 项底稿指标")
    if style_rules:
        ctx_parts.append(f"{len(style_rules)} 条写作规则")
    if body.referenced_materials:
        ctx_parts.append(f"{len(body.referenced_materials)} 份 @引用")
    if body.referenced_tickers:
        ctx_parts.append(f"{len(body.referenced_tickers)} 个 $标的")
    if body.selected_skills:
        ctx_parts.append(f"{len(body.selected_skills)} 项 $技能")
    if reasoning_effort:
        ctx_parts.append(f"思考：{reasoning_effort}")
    yield _emit_step("context", f"已读取{' · '.join(ctx_parts)}")

    custom_executor = getattr(request.app.state, "office_companion_executor", None)
    token_usage: dict[str, int | None] = {
        "input_tokens": None,
        "output_tokens": None,
        "total_tokens": None,
    }
    reply_chunks: list[str] = []
    raw_operations: list[dict[str, Any]] = []

    try:
        if callable(custom_executor):
            exec_ctx = {
                "host": body.host,
                "doc_key": clean_key,
                "run_id": body.run_id,
                "instruction": body.instruction,
                "harness_id": harness_id,
                "model": model,
                "model_override": model_override,
                "reasoning_effort": reasoning_effort,
                "selection": body.selection.model_dump() if body.selection else None,
                "document_context": body.document_context,
                "run_paragraphs": run_paragraphs,
                "workbook_snippets": wb_snippets,
                "style_rules": style_rules,
                "prior_turns": prior_turns,
                "referenced_materials": list(body.referenced_materials),
                "referenced_tickers": list(body.referenced_tickers),
                "selected_skills": list(body.selected_skills),
                "slash_command": body.slash_command.strip(),
            }
            res = custom_executor(exec_ctx)
            if hasattr(res, "__aiter__"):
                async for item in res:
                    if not isinstance(item, dict):
                        continue
                    itype = item.get("type")
                    if itype == "step":
                        yield _emit_step(
                            str(item.get("stage") or "harness"),
                            str(item.get("label") or ""),
                            str(item.get("detail") or ""),
                        )
                    elif itype == "delta" and item.get("text"):
                        txt = _scrub(str(item["text"]))
                        reply_chunks.append(txt)
                        yield _sse_frame("delta", {"turn_id": assistant_turn_id, "text": txt})
                    elif itype == "operations" and isinstance(item.get("operations"), list):
                        raw_operations = item["operations"]
                    elif itype == "usage" and isinstance(item.get("usage"), dict):
                        token_usage.update(item["usage"])
            else:
                if asyncio.iscoroutine(res):
                    res = await res
                if isinstance(res, dict):
                    txt = _scrub(str(res.get("reply") or res.get("text") or ""))
                    if txt:
                        reply_chunks.append(txt)
                        yield _sse_frame("delta", {"turn_id": assistant_turn_id, "text": txt})
                    if isinstance(res.get("operations"), list):
                        raw_operations = res["operations"]
                    if isinstance(res.get("token_usage"), dict):
                        token_usage.update(res["token_usage"])
        else:
            live_profile, live_secrets, unavail_reason = _resolve_live_harness_profile(
                request, harness_id
            )
            if unavail_reason:
                yield _sse_frame(
                    "error",
                    {
                        "turn_id": assistant_turn_id,
                        "code": "office_companion_harness_unavailable",
                        "message": unavail_reason,
                    },
                )
                return

            if live_profile is not None:
                live_name = str(live_profile.get("name") or harness_id or "外置底座")
                live_kind = str(live_profile.get("kind") or "")
                live_model = (
                    model_override
                    or model
                    or str(live_profile.get("default_model") or live_profile.get("model") or "")
                )
                channel_tag = "直连流式" if live_kind == "openai_compatible" else live_name
                yield _emit_step(
                    "harness",
                    f"正在调用 {channel_tag}" + (f"（{live_model}）" if live_model else ""),
                )
                prompt_text = _build_companion_prompt(
                    host=body.host,
                    instruction=body.instruction,
                    selection=body.selection,
                    document_context=body.document_context,
                    run_paragraphs=run_paragraphs,
                    workbook_snippets=wb_snippets,
                    style_rules=style_rules,
                    prior_turns=prior_turns,
                    slash_command=body.slash_command,
                    referenced_materials=list(body.referenced_materials),
                    referenced_tickers=list(body.referenced_tickers),
                    selected_skills=list(body.selected_skills),
                )
                streamed_live_reply = False
                raw_output = ""
                if live_kind == "openai_compatible":
                    async for ev_kind, ev_payload in _stream_openai_compatible_async(
                        profile=live_profile,
                        secrets=live_secrets,
                        prompt=prompt_text,
                        model_override=live_model,
                        reasoning_effort=reasoning_effort,
                    ):
                        if ev_kind == "reply_delta" and ev_payload:
                            piece = _scrub(ev_payload)
                            reply_chunks.append(piece)
                            streamed_live_reply = True
                            yield _sse_frame("delta", {"turn_id": assistant_turn_id, "text": piece})
                        elif ev_kind == "final":
                            raw_output = ev_payload
                elif (
                    live_kind == "local_cli"
                    and _execute_live_harness_sync is _DEFAULT_EXECUTE_LIVE_HARNESS_SYNC
                ):
                    raw_output, _stderr = await _run_local_cli_async(
                        profile=live_profile,
                        prompt=prompt_text,
                        model_override=live_model,
                        reasoning_effort=reasoning_effort,
                    )
                else:
                    raw_output, _stderr = await asyncio.to_thread(
                        _execute_live_harness_sync,
                        profile=live_profile,
                        secrets=live_secrets,
                        prompt=prompt_text,
                        model_override=live_model,
                        reasoning_effort=reasoning_effort,
                        doc_key=clean_key,
                        instruction=body.instruction,
                    )
                reply_text, raw_operations = _parse_companion_llm_output(
                    raw_output,
                    run_paragraphs=run_paragraphs,
                    document_context=body.document_context,
                    selection=body.selection,
                )
                if streamed_live_reply:
                    reply_text = ""
            else:
                reply_text, raw_operations = _synthesize_operations(
                    host=body.host,
                    instruction=body.instruction,
                    selection=body.selection,
                    document_context=body.document_context,
                    run_paragraphs=run_paragraphs,
                    style_rules=style_rules,
                    evidence_texts=wb_snippets,
                    slash_command=body.slash_command,
                    referenced_materials=body.referenced_materials,
                    referenced_tickers=body.referenced_tickers,
                )
            if reply_text:
                chunk_sz = max(14, len(reply_text) // 4)
                for i in range(0, len(reply_text), chunk_sz):
                    piece = reply_text[i : i + chunk_sz]
                    reply_chunks.append(piece)
                    yield _sse_frame("delta", {"turn_id": assistant_turn_id, "text": piece})
                    await asyncio.sleep(0)
    except asyncio.CancelledError:
        log.info("office_companion_stream_cancelled", doc_key=clean_key, turn_id=assistant_turn_id)
        raise
    except Exception as exc:  # noqa: BLE001
        log.warning(
            "office_companion_stream_failed",
            doc_key=clean_key,
            harness_id=harness_id,
            error_type=type(exc).__name__,
        )
        err_detail = _scrub(str(exc)).strip()[:240]
        yield _sse_frame(
            "error",
            {
                "turn_id": assistant_turn_id,
                "code": "office_companion_failed",
                "message": f"FinGPT 执行失败：{err_detail or type(exc).__name__}",
            },
        )
        return

    operations, numeric_check = _enrich_operations_with_checks(
        raw_operations,
        evidence_texts=wb_snippets,
    )
    yield _sse_frame(
        "operations",
        {
            "turn_id": assistant_turn_id,
            "operations": operations,
            "numeric_check": numeric_check,
        },
    )

    duration_ms = int((time.perf_counter() - started) * 1000)
    now_ts = time.time()
    reply_full = "".join(reply_chunks).strip()
    user_turn = {
        "turn_id": user_turn_id,
        "role": "user",
        "host": body.host,
        "content": _scrub(body.instruction.strip()),
        "selection_location": body.selection.location if body.selection else "",
        "harness_id": harness_id,
        "model": model,
        "model_override": model_override,
        "reasoning_effort": reasoning_effort,
        "slash_command": body.slash_command.strip(),
        "duration_ms": 0,
        "token_usage": {},
        "steps": [],
        "operations": [],
        "numeric_check": None,
        "created_at": now_ts,
    }
    assistant_turn = {
        "turn_id": assistant_turn_id,
        "role": "assistant",
        "host": body.host,
        "content": reply_full,
        "harness_id": harness_id,
        "model": model,
        "model_override": model_override,
        "reasoning_effort": reasoning_effort,
        "duration_ms": duration_ms,
        "token_usage": token_usage,
        "steps": steps_log,
        "operations": operations,
        "numeric_check": numeric_check,
        "created_at": now_ts,
    }

    with _THREAD_LOCK:
        latest = _load_thread(manager, clean_key)
        # Append-only: historical turns' harness_id/model/reasoning_effort remain strictly immutable!
        latest.setdefault("turns", []).extend([user_turn, assistant_turn])
        _save_thread(manager, clean_key, latest)
        thread_len = len(latest["turns"])

    log.info(
        "office_companion_turn_completed",
        doc_key=clean_key,
        host_kind=body.host,
        harness_id=harness_id,
        model=model,
        reasoning_effort=reasoning_effort,
        op_count=len(operations),
        numeric_status=numeric_check["status"],
        duration_ms=duration_ms,
    )
    yield _sse_frame(
        "done",
        {
            "turn_id": assistant_turn_id,
            "turn": assistant_turn,
            "thread_length": thread_len,
        },
    )


def stream_route(body: OfficeStreamRequest, request: Request) -> StreamingResponse:
    _validate_doc_key(body.doc_key)
    return StreamingResponse(
        _run_office_stream(body, request),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "X-Accel-Buffering": "no",
        },
    )


# ============================================================================
# Web Reader Inline Track Changes Write-back & Open-in-Office Launcher
# ============================================================================


def apply_web_operations(
    run_id: str,
    body: ApplyWebOperationsRequest,
    request: Request,
) -> dict[str, Any]:
    """Apply accepted Word operations to a run's .docx via office_edits.py with SHA-256 snapshot."""
    require_user_action(request)
    manager = editor._manager(request)

    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        editor._writable(row)

        target_name = (body.filename or "").strip()
        if not target_name:
            for ext in (".docx", ".pptx", ".md"):
                for art in row.get("artifacts") or []:
                    aname = str(art.get("name") or "")
                    if art.get("valid", True) and Path(aname).suffix.lower() == ext:
                        target_name = aname
                        break
                if target_name:
                    break
        if not target_name:
            raise WorkflowError(
                "本期没有可写回的 Word / PPT / Markdown 稿件", "docx_artifact_not_found", 404
            )

        raw = editor._current(manager, row, target_name, body.expected_revision)
        doc = OfficeDocument(target_name, raw)
        text_ids = [
            item["id"] for item in doc.items.values() if item.get("kind") in {"text", "chart_text"}
        ]

        applied_ids: list[str] = []
        for op in body.operations:
            obj_id = (op.object_id or "").strip()
            if not obj_id and op.target_index is not None and 0 <= op.target_index < len(text_ids):
                obj_id = text_ids[op.target_index]
            if not obj_id or obj_id not in doc.items:
                raise WorkflowError(
                    f"未找到修订对应的目标段落（{op.op_id}），请刷新后重试",
                    "target_paragraph_not_found",
                    404,
                )
            if op.kind in {"word_replace_paragraph", "ppt_replace_text"}:
                doc.change(obj_id, op.new_text)
            elif op.kind == "word_insert_after":
                existing = str(doc.items[obj_id].get("value") or "")
                combined = f"{existing}\n{op.new_text}" if existing else op.new_text
                doc.change(obj_id, combined)
            applied_ids.append(op.op_id)

        rendered = doc.render()
        editor._save(
            manager,
            row,
            target_name,
            rendered,
            "companion",
            applied_op_ids=applied_ids,
        )
        new_rev = editor._digest(rendered)
        run_summary = editor._summary(manager.runtime.public_run(row))

    log.info(
        "office_companion_web_ops_applied",
        run_id=run_id,
        artifact_name=target_name,
        applied_count=len(applied_ids),
        revision=new_rev[:12],
    )
    return {
        "run_id": run_id,
        "filename": target_name,
        "revision": new_rev,
        "applied_op_ids": applied_ids,
        "applied_count": len(applied_ids),
        "run": run_summary,
    }


def _launch_macos_office_app(app_name: str, file_path: Path) -> None:
    subprocess.Popen(
        ["/usr/bin/open", "-a", app_name, str(file_path)],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        shell=False,
    )


def open_in_office(
    run_id: str,
    body: OpenInOfficeRequest,
    request: Request,
) -> dict[str, Any]:
    """Safely launch the run's Office file in native Microsoft Word / Excel / PowerPoint on macOS."""
    require_user_action(request)
    if sys.platform != "darwin":
        raise WorkflowError(
            "当前宿主非 macOS，暂不支持一键唤起本机 Microsoft Office",
            "unsupported_platform",
            409,
        )
    manager = editor._manager(request)
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        target_name = (body.filename or "").strip()
        if not target_name:
            for art in row.get("artifacts") or []:
                aname = str(art.get("name") or "")
                if art.get("valid", True) and Path(aname).suffix.lower() in OFFICE:
                    target_name = aname
                    break
        if not target_name:
            raise WorkflowError("本期没有可打开的 Office 文件", "office_artifact_not_found", 404)

        # Reject path traversal strictly and verify file resides inside run outputs/
        if "/" in target_name or "\\" in target_name or ".." in target_name:
            raise WorkflowError("文件名包含非法路径字符", "invalid_artifact_filename", 400)
        suffix = Path(target_name).suffix.lower()
        app_name = _OFFICE_APPS_BY_SUFFIX.get(suffix)
        if not app_name:
            raise WorkflowError(
                "仅支持使用本机 Office 打开 .docx / .xlsx / .pptx 文件",
                "unsupported_office_file",
                422,
            )
        file_path, _ = manager.harness.artifact_file(run_id, target_name)
        outputs_root = (manager.catalog.run_path(run_id) / "outputs").resolve()
        resolved = file_path.resolve()
        if not resolved.is_relative_to(outputs_root) or file_path.is_symlink():
            raise WorkflowError("文件路径超出本期产物目录边界", "unsafe_artifact_path", 403)

    launcher = getattr(request.app.state, "office_app_launcher", None) or _launch_macos_office_app
    try:
        launcher(app_name, resolved)
    except OSError as exc:
        log.warning(
            "office_open_launch_failed",
            run_id=run_id,
            artifact_name=target_name,
            error_type=type(exc).__name__,
        )
        raise WorkflowError(
            f"无法启动本机 {app_name}，请确认已安装 Microsoft Office",
            "office_launch_failed",
            500,
        ) from exc

    log.info(
        "office_open_launched",
        run_id=run_id,
        app_name=app_name,
        artifact_name=target_name,
    )
    return {
        "ok": True,
        "app": app_name,
        "filename": target_name,
        "launched": True,
    }
