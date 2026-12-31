"""Core constants, error types, and input/token/plan/attribution normalizers for FinGPT harness."""

from __future__ import annotations

import copy
import re
from datetime import UTC, date, datetime
from typing import Any, Literal

from core.observability import get_logger

from ...store import StoreError

log = get_logger(__name__)

SESSION_FAMILY_EXTERNAL = "external_harness"
SESSION_FAMILY_BUILTIN = "builtin"
BUILTIN_ENGINE_IDS = frozenset({"alphadesk", "dsh", "builtin-alphadesk", "builtin-dsh"})
VALID_MODES = ("quick", "deep", "agent")
VALID_PLAN_STATUSES = ("pending", "in_progress", "completed", "failed")
VALID_SOURCE_KINDS = ("datahub", "web", "document")
VALID_INLINE_TOKEN_KINDS = frozenset(
    {"text", "skill", "ticker", "file", "knowledge", "report", "asof", "plan", "quote"}
)
INVALID_AS_OF_MESSAGE = "请输入有效的历史研究时点（YYYY-MM-DD，不能晚于今天）"
_AS_OF_ISO_RE = re.compile(r"^\d{4}-\d{2}-\d{2}\Z")
LEDGER_FILENAME = "fingpt_harness_ledger.json"
MAX_LEDGER_BYTES = 8 * 1024 * 1024

SourceKind = Literal["datahub", "web", "document"]
PlanStatus = Literal["pending", "in_progress", "completed", "failed"]


class HarnessRuntimeError(StoreError):
    """Typed FinGPT external harness runtime error compatible with Research Web HTTP handlers."""

    def __init__(self, message: str, code: str = "harness_runtime_error", status: int = 400):
        super().__init__(message, code, status)


def validate_as_of_date(value: Any) -> str | None:
    """Strictly validate historical PIT `as_of` date (YYYY-MM-DD, not in the future). Never silently falls back."""
    if value is None:
        return None
    if isinstance(value, bool):
        raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422)
    parsed: date
    if isinstance(value, datetime):
        parsed = value.date()
    elif isinstance(value, date):
        parsed = value
    elif isinstance(value, str):
        cleaned = value.strip()
        if not cleaned:
            return None
        if not _AS_OF_ISO_RE.fullmatch(cleaned):
            raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422)
        try:
            parsed = date.fromisoformat(cleaned)
        except ValueError as exc:
            raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422) from exc
    else:
        raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422)

    if parsed > date.today():
        raise HarnessRuntimeError(INVALID_AS_OF_MESSAGE, "invalid_as_of_date", 422)
    return parsed.isoformat()


def resolve_mode_and_deep_research(
    mode: str | None = None,
    deep_research: bool | None = None,
    *,
    default_mode: str = "quick",
    default_deep: bool | None = None,
) -> tuple[str, bool]:
    """Resolve backward-compatible (mode, deep_research) pair per V3-M2 Contract Lock."""
    clean_mode: str | None = None
    if mode is not None:
        clean_mode = str(mode).strip().lower()
        if clean_mode not in VALID_MODES:
            raise HarnessRuntimeError(f"不支持的研究模式：{mode}", "invalid_research_mode", 422)

    if deep_research is True:
        resolved_mode = clean_mode if clean_mode in {"deep", "agent"} else "agent"
        return resolved_mode, True
    if deep_research is False:
        return "quick", False
    if clean_mode is not None:
        return clean_mode, clean_mode in {"deep", "agent"}

    fallback_mode = str(default_mode or "quick").strip().lower()
    if fallback_mode not in VALID_MODES:
        fallback_mode = "quick"
    resolved_deep = (
        bool(default_deep) if isinstance(default_deep, bool) else fallback_mode in {"deep", "agent"}
    )
    if resolved_deep and fallback_mode == "quick":
        fallback_mode = "agent"
    if not resolved_deep:
        fallback_mode = "quick"
    return fallback_mode, resolved_deep


def normalize_referenced_tickers(raw: Any) -> list[dict[str, Any]]:
    """Validate & deduplicate structured `@` ticker anchors (max 20)."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[str] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        symbol = str(entry.get("symbol") or "").strip()[:64]
        if not symbol:
            continue
        key = symbol.upper()
        if key in seen:
            continue
        seen.add(key)
        item: dict[str, Any] = {"symbol": symbol}
        if isinstance(entry.get("name"), str) and entry["name"].strip():
            item["name"] = entry["name"].strip()[:120]
        if isinstance(entry.get("market"), str) and entry["market"].strip():
            item["market"] = entry["market"].strip().upper()[:32]
        if isinstance(entry.get("asset_type"), str) and entry["asset_type"].strip():
            item["asset_type"] = entry["asset_type"].strip().lower()[:32]
        out.append(item)
        if len(out) >= 20:
            break
    return out


def normalize_referenced_materials(raw: Any) -> list[dict[str, Any]]:
    """Validate & deduplicate structured `@` material references (max 20)."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    seen: set[tuple[str, str]] = set()
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        stype = str(entry.get("source_type") or "").strip().lower()
        if stype not in {"session_file", "knowledge", "report"}:
            continue
        mid = str(entry.get("id") or "").strip()[:256]
        mpath = str(entry.get("path") or "").strip()[:500]
        dedup_id = mpath if stype == "session_file" and mpath else mid
        if not dedup_id:
            continue
        key = (stype, dedup_id)
        if key in seen:
            continue
        seen.add(key)
        item: dict[str, Any] = {
            "source_type": stype,
            "id": mid or dedup_id,
        }
        if isinstance(entry.get("title"), str) and entry["title"].strip():
            item["title"] = entry["title"].strip()[:240]
        if mpath:
            item["path"] = mpath
        if isinstance(entry.get("version"), str) and entry["version"].strip():
            item["version"] = entry["version"].strip()[:128]
        out.append(item)
        if len(out) >= 20:
            break
    return out


_INLINE_TOKEN_LIMITS: dict[str, int] = {
    "text": 10000,
    "id": 256,
    "label": 240,
    "note": 2000,
    "heading": 240,
    "turn_id": 120,
    "prefix": 160,
    "suffix": 160,
    "symbol": 64,
    "market": 32,
    "asset_type": 32,
    "path": 500,
    "ext": 32,
    "source_type": 32,
    "date": 32,
    "version": 128,
}


def normalize_inline_tokens(raw: Any) -> list[dict[str, Any]]:
    """Normalize ordered inline composer tokens for user message persistence & restoration (max 120)."""
    if not isinstance(raw, list):
        return []
    out: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict):
            continue
        kind = str(entry.get("kind") or "").strip().lower()
        if kind not in VALID_INLINE_TOKEN_KINDS:
            continue
        item: dict[str, Any] = {"kind": kind}
        for field_name, max_len in _INLINE_TOKEN_LIMITS.items():
            val = entry.get(field_name)
            if not isinstance(val, str):
                continue
            if field_name in {"text", "prefix", "suffix"}:
                # Preserve whitespace inside text segments and surrounding quote context
                if val:
                    item[field_name] = val[:max_len]
            elif val.strip():
                item[field_name] = val.strip()[:max_len]
        out.append(item)
        if len(out) >= 120:
            break
    return out


def utc_now_iso() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def _safe_int(value: Any) -> int | None:
    if isinstance(value, bool) or value is None:
        return None
    if isinstance(value, int):
        return max(0, value)
    if isinstance(value, float) and value.is_integer():
        return max(0, int(value))
    if isinstance(value, str) and value.strip().isdigit():
        return max(0, int(value.strip()))
    return None


def empty_token_usage() -> dict[str, int | None]:
    """Empty real-only token usage object; UI renders null fields as '--'."""
    return {
        "input_tokens": None,
        "output_tokens": None,
        "cache_read_tokens": None,
        "total_tokens": None,
    }


def normalize_token_usage(raw: Any) -> dict[str, int | None]:
    """Extract strictly real numeric token counts reported by an adapter; never fabricate."""
    out = empty_token_usage()
    if not isinstance(raw, dict):
        return out
    inp = _safe_int(
        raw.get("input_tokens")
        if raw.get("input_tokens") is not None
        else (
            raw.get("inputTokens")
            if raw.get("inputTokens") is not None
            else raw.get("prompt_tokens")
        )
    )
    out_tok = _safe_int(
        raw.get("output_tokens")
        if raw.get("output_tokens") is not None
        else (
            raw.get("outputTokens")
            if raw.get("outputTokens") is not None
            else raw.get("completion_tokens")
        )
    )
    cache_read = _safe_int(
        raw.get("cache_read_tokens")
        if raw.get("cache_read_tokens") is not None
        else (
            raw.get("cache_read_input_tokens")
            if raw.get("cache_read_input_tokens") is not None
            else (
                raw.get("cached_input_tokens")
                if raw.get("cached_input_tokens") is not None
                else raw.get("cacheReadTokens")
            )
        )
    )
    total = _safe_int(
        raw.get("total_tokens") if raw.get("total_tokens") is not None else raw.get("totalTokens")
    )
    if total is None and inp is not None and out_tok is not None:
        total = inp + out_tok
    out["input_tokens"] = inp
    out["output_tokens"] = out_tok
    out["cache_read_tokens"] = cache_read
    out["total_tokens"] = total
    return out


def merge_token_usage(
    base: dict[str, int | None] | None, update: dict[str, int | None] | None
) -> dict[str, int | None]:
    """Merge a newer real usage report onto an existing one without fabricating values."""
    left = normalize_token_usage(base)
    right = normalize_token_usage(update)
    merged = empty_token_usage()
    for key in ("input_tokens", "output_tokens", "cache_read_tokens", "total_tokens"):
        merged[key] = right[key] if right[key] is not None else left[key]
    if (
        merged["total_tokens"] is None
        and merged["input_tokens"] is not None
        and merged["output_tokens"] is not None
    ):
        merged["total_tokens"] = merged["input_tokens"] + merged["output_tokens"]
    return merged


def sum_token_usage(*usages: dict[str, int | None] | None) -> dict[str, int | None]:
    """Sum real token usage dicts across multiple runs (e.g. collaboration stages) without fabricating values."""
    total = empty_token_usage()
    for raw in usages:
        norm = normalize_token_usage(raw)
        for key in ("input_tokens", "output_tokens", "cache_read_tokens", "total_tokens"):
            val = norm[key]
            if val is not None:
                total[key] = (total[key] or 0) + val
    if (
        total["total_tokens"] is None
        and total["input_tokens"] is not None
        and total["output_tokens"] is not None
    ):
        total["total_tokens"] = total["input_tokens"] + total["output_tokens"]
    return total


def normalize_plan_status(raw: Any) -> PlanStatus:
    text = str(raw or "").strip().lower()
    if text in {"completed", "done", "success", "finished"}:
        return "completed"
    if text in {"in_progress", "running", "active", "working"}:
        return "in_progress"
    if text in {"failed", "error", "blocked", "cancelled", "interrupted"}:
        return "failed"
    return "pending"


def normalize_plan_items(raw_items: Any, *, turn_id: str) -> list[dict[str, Any]]:
    if not isinstance(raw_items, list):
        return []
    result: list[dict[str, Any]] = []
    seen: set[str] = set()
    for idx, entry in enumerate(raw_items[:50], start=1):
        if isinstance(entry, str):
            title = entry.strip()
            status: PlanStatus = "pending"
            item_id = f"p{idx}"
        elif isinstance(entry, dict):
            title = str(
                entry.get("title")
                or entry.get("content")
                or entry.get("step")
                or entry.get("subject")
                or entry.get("question")
                or ""
            ).strip()
            status = normalize_plan_status(entry.get("status"))
            item_id = str(entry.get("id") or f"p{idx}").strip()[:64] or f"p{idx}"
        else:
            continue
        if not title:
            continue
        title = title[:500]
        if item_id in seen:
            item_id = f"{item_id}-{idx}"
        seen.add(item_id)
        result.append(
            {
                "id": item_id,
                "title": title,
                "status": status,
                "turn_id": turn_id,
            }
        )
    return result


def normalize_source_kind(
    raw: Any, *, url: str | None = None, dataset_id: str | None = None
) -> SourceKind:
    text = str(raw or "").strip().lower()
    if text in {"datahub", "pit", "rwb_datahub", "institutional"}:
        return "datahub"
    if text in {"web", "internet", "url", "search", "web_search"}:
        return "web"
    if text in {"document", "doc", "file", "upload", "knowledge", "workspace"}:
        return "document"
    if dataset_id:
        return "datahub"
    if url:
        return "web"
    return "document"


_REASONING_EFFORT_RE = re.compile(r"^[A-Za-z0-9_-]{1,32}\Z")


def normalize_reasoning_effort(raw: Any) -> str:
    if not isinstance(raw, str):
        return ""
    cleaned = raw.strip().lower()
    if not cleaned or not _REASONING_EFFORT_RE.fullmatch(cleaned):
        return ""
    return cleaned


VALID_TURN_KINDS = ("standard", "cross_review", "collaboration")


def _attach_attribution(
    target: dict[str, Any],
    *,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    if collab_branch_id and str(collab_branch_id).strip():
        target["collab_branch_id"] = str(collab_branch_id).strip()[:120]
    if agent_label and str(agent_label).strip():
        target["agent_label"] = str(agent_label).strip()[:160]
    if harness_id and str(harness_id).strip():
        target["harness_id"] = str(harness_id).strip()[:120]
    if model_id and str(model_id).strip():
        target["model_id"] = str(model_id).strip()[:160]
    return target


def apply_file_attributions(
    files: list[dict[str, Any]],
    attributions: dict[str, Any] | None,
) -> list[dict[str, Any]]:
    """Overlay persisted agent/branch attributions onto workspace file payloads without mutating inputs."""
    if not isinstance(attributions, dict) or not attributions:
        return copy.deepcopy(files)
    result: list[dict[str, Any]] = []
    for item in files:
        if not isinstance(item, dict):
            continue
        copied = copy.deepcopy(item)
        rel = str(copied.get("path") or "")
        meta = attributions.get(rel)
        if isinstance(meta, dict):
            _attach_attribution(
                copied,
                collab_branch_id=meta.get("collab_branch_id"),
                agent_label=meta.get("agent_label"),
                harness_id=meta.get("harness_id"),
                model_id=meta.get("model_id"),
            )
        result.append(copied)
    return result
