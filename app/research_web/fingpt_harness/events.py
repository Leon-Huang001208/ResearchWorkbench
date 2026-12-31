"""Unified FinGPT external harness event, ledger, and 5-artifact projection schema."""

from __future__ import annotations

import copy
import json
import os
import tempfile
import threading
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal
from urllib.parse import quote

from ..projection import activity_value
from .event_parts.inputs import (
    _AS_OF_ISO_RE,
    _INLINE_TOKEN_LIMITS,
    _REASONING_EFFORT_RE,
    BUILTIN_ENGINE_IDS,
    INVALID_AS_OF_MESSAGE,
    LEDGER_FILENAME,
    MAX_LEDGER_BYTES,
    SESSION_FAMILY_BUILTIN,
    SESSION_FAMILY_EXTERNAL,
    VALID_INLINE_TOKEN_KINDS,
    VALID_MODES,
    VALID_PLAN_STATUSES,
    VALID_SOURCE_KINDS,
    VALID_TURN_KINDS,
    HarnessRuntimeError,
    PlanStatus,
    SourceKind,
    _attach_attribution,
    _safe_int,
    apply_file_attributions,
    empty_token_usage,
    log,
    merge_token_usage,
    normalize_inline_tokens,
    normalize_plan_items,
    normalize_plan_status,
    normalize_reasoning_effort,
    normalize_referenced_materials,
    normalize_referenced_tickers,
    normalize_source_kind,
    normalize_token_usage,
    resolve_mode_and_deep_research,
    sum_token_usage,
    utc_now_iso,
    validate_as_of_date,
)
from .event_parts.projection import (
    _NON_DATA_GAP_TOOLS,
    _synthesize_legacy_timeline_for_turn,
    compute_quality_summary,
    project_session_detail,
    project_session_summary,
)
from .event_parts.source_normalization import (
    _COMPACT_DATE_RE,
    _INSTITUTION_KEYWORD_MAP,
    _ISO_DATE_RE,
    _MULTI_PART_TLDS,
    _TOOL_QUERY_HINT_KEYS,
    _TRACKING_QUERY_PARAMS,
    _derive_query_group,
    _enrich_source_metadata,
    _extract_source_date,
    _merge_web_source,
    _normalize_institution,
    _registrable_domain,
    _source_citation_index,
    _web_title_domain_key,
    align_report_citations,
    deduplicate_sources,
    format_source_query_group,
    normalize_focus_selection,
    normalize_focus_selections,
    normalize_web_url,
    sanitize_url,
)
from .event_parts.tool_formatting import (
    _ERROR_CODE_ZH,
    _FRIENDLY_TOOL_LABELS,
    _HARNESS_LABEL_CLEANUP,
    META_DISCOVERY_TOOL_NAMES,
    _format_mcp_error_code_and_message,
    classify_tool_timeline_kind,
    extract_skill_identity,
    format_subagent_live_action,
    format_tool_summary,
    is_meta_discovery_tool,
    is_meta_or_error_source,
    normalize_harness_display_name,
    strip_mcp_tool_prefix,
    unwrap_mcp_error_message,
    unwrap_tool_call,
)


@dataclass(frozen=True)
class AdapterEvent:
    """Normalized internal event yielded by any external HarnessAdapter."""

    kind: str
    data: dict[str, Any]
    at: float = 0.0

    def __post_init__(self) -> None:
        if not self.at:
            object.__setattr__(self, "at", time.time())


def build_turn_meta(
    *,
    turn_id: str,
    harness_id: str,
    harness_name: str,
    model: str,
    mode: str,
    status: str,
    reasoning_effort: str = "",
    transport_used: str = "",
    resumed_native: bool = False,
    handoff_applied: bool = False,
    duration_ms: int | None = None,
    token_usage: dict[str, int | None] | None = None,
    turn_kind: str = "standard",
    cross_review_meta: dict[str, Any] | None = None,
    collaboration_meta: dict[str, Any] | None = None,
    deep_research: bool | None = None,
    plan_first: bool = False,
    compare_mode: bool = False,
    compare_options: dict[str, Any] | None = None,
    compare_bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    clean_transport = str(transport_used or "").strip().lower()
    if clean_transport not in {"acp", "cli", "http"}:
        clean_transport = ""
    clean_kind = str(turn_kind or "standard").strip().lower()
    if clean_kind not in VALID_TURN_KINDS:
        clean_kind = "standard"
    resolved_deep = (
        bool(deep_research) if deep_research is not None else str(mode or "") in {"deep", "agent"}
    )
    meta: dict[str, Any] = {
        "turn_id": turn_id,
        "turn_kind": clean_kind,
        "harness_id": harness_id,
        "harness_name": normalize_harness_display_name(harness_name),
        "model": model,
        "reasoning_effort": normalize_reasoning_effort(reasoning_effort),
        "transport_used": clean_transport,
        "mode": mode,
        "deep_research": resolved_deep,
        "plan_first": bool(plan_first),
        "status": status,
        "resumed_native": bool(resumed_native),
        "handoff_applied": bool(handoff_applied),
        "duration_ms": _safe_int(duration_ms),
        "token_usage": normalize_token_usage(token_usage),
    }
    if compare_mode:
        meta["compare_mode"] = True
    if isinstance(compare_options, dict) and compare_options:
        meta["compare_options"] = copy.deepcopy(compare_options)
    if isinstance(compare_bundle, dict) and compare_bundle:
        meta["compare_bundle"] = copy.deepcopy(compare_bundle)
    if isinstance(cross_review_meta, dict):
        meta["cross_review_meta"] = copy.deepcopy(cross_review_meta)
    if isinstance(collaboration_meta, dict):
        meta["collaboration_meta"] = copy.deepcopy(collaboration_meta)
    return meta


def workspace_file_payload(
    sid: str,
    *,
    rel_path: str,
    name: str,
    category: str,
    size_bytes: int,
    mime_type: str,
    modified_at: float,
    op: str | None = None,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    encoded_path = quote(rel_path, safe="/")
    base_url = f"/api/research/fingpt-harness/sessions/{sid}/files/{encoded_path}"
    payload: dict[str, Any] = {
        "path": rel_path,
        "name": name,
        "category": category,
        "size_bytes": max(0, int(size_bytes)),
        "mime_type": mime_type,
        "modified_at": float(modified_at),
        "preview_url": base_url,
        "download_url": f"{base_url}?download=1",
    }
    if rel_path.lower().endswith(".chart.json"):
        payload["kind"] = "chart"
        payload["preview_kind"] = "chart_json"
    if op:
        payload["op"] = op
    _attach_attribution(
        payload,
        collab_branch_id=collab_branch_id,
        agent_label=agent_label,
        harness_id=harness_id,
        model_id=model_id,
    )
    return payload


def empty_ledger() -> dict[str, Any]:
    return {
        "version": 2,
        "native_sessions": {},
        "last_executed_harness_id": None,
        "next_source_number": 1,
        "next_timeline_seq": 1,
        "auto_skills": {},
        "file_attributions": {},
        "notify_on_complete": False,
        "notify_channel_ids": [],
        "messages": [],
        "plan": [],
        "sources": [],
        "steps": [],
        "timeline": [],
        "turns": [],
        "workspace_files": [],
    }


class SessionLedgerStore:
    """Atomic, RLock-protected per-session ledger storage under <session_root>/.control/."""

    def __init__(self) -> None:
        self._lock = threading.RLock()
        self._cache: dict[str, dict[str, Any]] = {}

    def _path(self, session_root: Path) -> Path:
        return session_root / ".control" / LEDGER_FILENAME

    def load(self, sid: str, session_root: Path) -> dict[str, Any]:
        with self._lock:
            cached = self._cache.get(sid)
            if cached is not None:
                return copy.deepcopy(cached)
            path = self._path(session_root)
            if not path.is_file():
                fresh = empty_ledger()
                self._cache[sid] = copy.deepcopy(fresh)
                return fresh
            try:
                raw = path.read_bytes()
                if len(raw) > MAX_LEDGER_BYTES:
                    raise HarnessRuntimeError("会话账本超出容量限制", "harness_ledger_limit", 409)
                parsed = json.loads(raw.decode("utf-8"))
                if not isinstance(parsed, dict):
                    raise TypeError("ledger_not_dict")
            except HarnessRuntimeError:
                raise
            except (OSError, ValueError, TypeError) as exc:
                log.warning(
                    "fingpt_harness_ledger_unreadable",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
                raise HarnessRuntimeError(
                    "外置 Harness 会话账本不可读", "harness_ledger_invalid", 409
                ) from exc
            merged = empty_ledger()
            merged.update(parsed)
            self._cache[sid] = copy.deepcopy(merged)
            return merged

    def save(self, sid: str, session_root: Path, ledger: dict[str, Any]) -> None:
        with self._lock:
            encoded = json.dumps(ledger, ensure_ascii=False).encode("utf-8")
            if len(encoded) > MAX_LEDGER_BYTES:
                raise HarnessRuntimeError(
                    "会话账本容量已满，请新建外置研究会话", "harness_ledger_limit", 409
                )
            control_dir = session_root / ".control"
            control_dir.mkdir(parents=True, exist_ok=True, mode=0o700)
            target = self._path(session_root)
            fd, tmp_name = tempfile.mkstemp(prefix=".ledger-", dir=control_dir)
            try:
                with os.fdopen(fd, "wb") as stream:
                    stream.write(encoded)
                    stream.flush()
                    os.fsync(stream.fileno())
                os.chmod(tmp_name, 0o600)
                os.replace(tmp_name, target)
                self._cache[sid] = copy.deepcopy(ledger)
            except OSError as exc:
                log.error(
                    "fingpt_harness_ledger_save_failed",
                    session_id=sid,
                    error_type=type(exc).__name__,
                )
                raise HarnessRuntimeError(
                    "保存外置 Harness 会话账本失败", "harness_ledger_save_failed", 500
                ) from exc
            finally:
                if os.path.exists(tmp_name):
                    try:
                        os.unlink(tmp_name)
                    except OSError:
                        pass

    def invalidate(self, sid: str) -> None:
        with self._lock:
            self._cache.pop(sid, None)


def append_source(
    ledger: dict[str, Any],
    *,
    turn_id: str,
    source_kind: str,
    title: str,
    provider: str = "",
    dataset_id: str | None = None,
    as_of: str | None = None,
    url: str | None = None,
    accessed_at: str | None = None,
    excerpt: str | None = None,
    query_group: str | None = None,
    institution: str | None = None,
    source_date: str | None = None,
    local_lake_hit: bool = False,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    """Register or deduplicate a numbered [S1]..[Sn] source with strict source_kind separation."""
    clean_url = sanitize_url(url)
    clean_dataset = str(dataset_id).strip() if dataset_id else None
    kind = normalize_source_kind(source_kind, url=clean_url, dataset_id=clean_dataset)
    clean_title = str(title or clean_dataset or clean_url or "参考来源").strip()[:240]
    clean_provider = str(
        provider or ("DataHub" if kind == "datahub" else "Web" if kind == "web" else "Workspace")
    ).strip()[:120]
    clean_asof = str(as_of).strip()[:64] if as_of else None
    clean_accessed = (
        str(accessed_at).strip()[:64] if accessed_at else (utc_now_iso() if kind == "web" else None)
    )
    clean_excerpt = str(excerpt).strip()[:600] if excerpt else None

    norm_url = normalize_web_url(clean_url) if kind == "web" else ""
    probe_item = {
        "title": clean_title,
        "provider": clean_provider,
        "url": clean_url,
        "accessed_at": clean_accessed,
        "excerpt": clean_excerpt,
        "visit_count": 1,
    }
    td_key = _web_title_domain_key(probe_item) if kind == "web" else None

    for existing in ledger["sources"]:
        if existing.get("source_kind") != kind:
            continue
        if kind == "datahub" and clean_dataset and existing.get("dataset_id") == clean_dataset:
            return existing
        if kind == "web":
            existing_norm = normalize_web_url(existing.get("url"))
            existing_td = _web_title_domain_key(existing)
            if (norm_url and existing_norm and existing_norm == norm_url) or (
                td_key and existing_td and existing_td == td_key
            ):
                _merge_web_source(existing, probe_item)
                return existing
        if (
            kind == "document"
            and clean_title
            and existing.get("title") == clean_title
            and existing.get("turn_id") == turn_id
        ):
            return existing

    num = int(ledger.get("next_source_number") or (len(ledger["sources"]) + 1))
    source_id = f"S{num}"
    ledger["next_source_number"] = num + 1
    item = {
        "id": source_id,
        "source_kind": kind,
        "title": clean_title,
        "provider": clean_provider,
        "dataset_id": clean_dataset if kind == "datahub" else None,
        "as_of": clean_asof,
        "url": clean_url if kind == "web" else None,
        "accessed_at": clean_accessed,
        "excerpt": clean_excerpt,
        "turn_id": turn_id,
        "visit_count": 1,
    }
    if query_group and str(query_group).strip():
        item["query_group"] = str(query_group).strip()[:80]
    if institution and str(institution).strip():
        item["institution"] = str(institution).strip()[:80]
    if source_date and str(source_date).strip():
        item["source_date"] = str(source_date).strip()[:32]
    if local_lake_hit:
        item["local_lake_hit"] = True
    _attach_attribution(
        item,
        collab_branch_id=collab_branch_id,
        agent_label=agent_label,
        harness_id=harness_id,
        model_id=model_id,
    )
    _enrich_source_metadata(item)
    ledger["sources"].append(item)
    return item


def upsert_step(
    ledger: dict[str, Any],
    *,
    step_id: str,
    turn_id: str,
    kind: Literal["thinking", "tool_call", "step"],
    title: str,
    tool_name: str | None = None,
    status: str = "completed",
    summary: str = "",
    arguments: Any = None,
    result_summary: str | None = None,
    source_ids: list[str] | None = None,
    duration_ms: int | None = None,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    """Create or update a collapsible step/thinking/tool_call entry in the ledger."""
    safe_args = activity_value(arguments) if arguments is not None else None
    safe_summary = str(summary or "")[:4000]
    safe_result = str(result_summary)[:4000] if result_summary is not None else None
    clean_sids = [str(s) for s in (source_ids or []) if isinstance(s, str) and s.strip()]

    for existing in ledger["steps"]:
        if existing.get("id") == step_id and existing.get("turn_id") == turn_id:
            if title:
                existing["title"] = str(title)[:240]
            if tool_name is not None:
                existing["tool_name"] = str(tool_name)[:120] or None
            if status:
                existing["status"] = str(status)[:40]
            if safe_summary:
                if kind == "thinking" and existing.get("summary") and status == "running":
                    existing["summary"] = (existing["summary"] + safe_summary)[:8000]
                else:
                    existing["summary"] = safe_summary
            if safe_args is not None:
                existing["arguments"] = safe_args
            if safe_result is not None:
                existing["result_summary"] = safe_result
            if clean_sids:
                merged_ids = list(existing.get("source_ids") or [])
                for sid in clean_sids:
                    if sid not in merged_ids:
                        merged_ids.append(sid)
                existing["source_ids"] = merged_ids
            if duration_ms is not None:
                existing["duration_ms"] = _safe_int(duration_ms)
            _attach_attribution(
                existing,
                collab_branch_id=collab_branch_id,
                agent_label=agent_label,
                harness_id=harness_id,
                model_id=model_id,
            )
            return existing

    entry = {
        "id": step_id,
        "turn_id": turn_id,
        "kind": kind,
        "title": str(title or tool_name or kind)[:240],
        "tool_name": str(tool_name)[:120] if tool_name else None,
        "status": str(status or "completed")[:40],
        "summary": safe_summary,
        "arguments": safe_args,
        "result_summary": safe_result,
        "source_ids": clean_sids,
        "duration_ms": _safe_int(duration_ms),
    }
    _attach_attribution(
        entry,
        collab_branch_id=collab_branch_id,
        agent_label=agent_label,
        harness_id=harness_id,
        model_id=model_id,
    )
    ledger["steps"].append(entry)
    return entry


def upsert_timeline_item(
    ledger: dict[str, Any],
    *,
    item_id: str,
    turn_id: str,
    item_type: Literal["narration", "action", "system_milestone", "final_answer"],
    kind: str,
    status: Literal["running", "completed", "failed", "info"] = "completed",
    summary: str = "",
    detail: str | None = None,
    tool_name: str | None = None,
    inner_tool_name: str | None = None,
    skill_id: str | None = None,
    skill_name: str | None = None,
    duration_ms: int | None = None,
    append_summary: bool = False,
    collab_branch_id: str | None = None,
    agent_label: str | None = None,
    harness_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any]:
    """Create or update an ordered interleaved timeline entry in the session ledger."""
    timeline = ledger.setdefault("timeline", [])
    clean_summary = str(summary or "")[:4000]
    clean_detail = str(detail)[:4000] if detail is not None else None
    clean_tool = strip_mcp_tool_prefix(tool_name)[:120] if tool_name else None
    clean_inner = strip_mcp_tool_prefix(inner_tool_name)[:120] if inner_tool_name else clean_tool
    clean_skill_id = str(skill_id).strip()[:120] if skill_id else None
    clean_skill_name = str(skill_name).strip()[:120] if skill_name else None

    for existing in timeline:
        if existing.get("id") == item_id and existing.get("turn_id") == turn_id:
            if status:
                existing["status"] = status
            if clean_summary:
                if append_summary and existing.get("summary"):
                    existing["summary"] = (str(existing["summary"]) + clean_summary)[:4000]
                else:
                    existing["summary"] = clean_summary
            if clean_detail is not None:
                existing["detail"] = clean_detail
            if clean_tool:
                existing["tool_name"] = clean_tool
            if clean_inner:
                existing["inner_tool_name"] = clean_inner
            if clean_skill_id:
                existing["skill_id"] = clean_skill_id
            if clean_skill_name:
                existing["skill_name"] = clean_skill_name
            if duration_ms is not None:
                existing["duration_ms"] = _safe_int(duration_ms)
            _attach_attribution(
                existing,
                collab_branch_id=collab_branch_id,
                agent_label=agent_label,
                harness_id=harness_id,
                model_id=model_id,
            )
            return existing

    seq = int(ledger.get("next_timeline_seq") or (len(timeline) + 1))
    ledger["next_timeline_seq"] = seq + 1
    entry: dict[str, Any] = {
        "id": item_id,
        "seq": seq,
        "turn_id": turn_id,
        "type": item_type,
        "kind": str(kind or item_type)[:40],
        "tool_name": clean_tool,
        "inner_tool_name": clean_inner,
        "skill_id": clean_skill_id,
        "skill_name": clean_skill_name,
        "status": status,
        "summary": clean_summary,
        "detail": clean_detail,
        "duration_ms": _safe_int(duration_ms),
        "created_at": utc_now_iso(),
    }
    _attach_attribution(
        entry,
        collab_branch_id=collab_branch_id,
        agent_label=agent_label,
        harness_id=harness_id,
        model_id=model_id,
    )
    timeline.append(entry)
    return entry


__all__ = [
    "BUILTIN_ENGINE_IDS",
    "INVALID_AS_OF_MESSAGE",
    "LEDGER_FILENAME",
    "MAX_LEDGER_BYTES",
    "META_DISCOVERY_TOOL_NAMES",
    "SESSION_FAMILY_BUILTIN",
    "SESSION_FAMILY_EXTERNAL",
    "VALID_INLINE_TOKEN_KINDS",
    "VALID_MODES",
    "VALID_PLAN_STATUSES",
    "VALID_SOURCE_KINDS",
    "VALID_TURN_KINDS",
    "_AS_OF_ISO_RE",
    "_COMPACT_DATE_RE",
    "_ERROR_CODE_ZH",
    "_FRIENDLY_TOOL_LABELS",
    "_HARNESS_LABEL_CLEANUP",
    "_INLINE_TOKEN_LIMITS",
    "_INSTITUTION_KEYWORD_MAP",
    "_ISO_DATE_RE",
    "_MULTI_PART_TLDS",
    "_NON_DATA_GAP_TOOLS",
    "_REASONING_EFFORT_RE",
    "_TOOL_QUERY_HINT_KEYS",
    "_TRACKING_QUERY_PARAMS",
    "AdapterEvent",
    "HarnessRuntimeError",
    "PlanStatus",
    "SessionLedgerStore",
    "SourceKind",
    "_attach_attribution",
    "_derive_query_group",
    "_enrich_source_metadata",
    "_extract_source_date",
    "_format_mcp_error_code_and_message",
    "_merge_web_source",
    "_normalize_institution",
    "_registrable_domain",
    "_safe_int",
    "_source_citation_index",
    "_synthesize_legacy_timeline_for_turn",
    "_web_title_domain_key",
    "activity_value",
    "align_report_citations",
    "append_source",
    "apply_file_attributions",
    "build_turn_meta",
    "classify_tool_timeline_kind",
    "compute_quality_summary",
    "deduplicate_sources",
    "empty_ledger",
    "empty_token_usage",
    "extract_skill_identity",
    "format_source_query_group",
    "format_subagent_live_action",
    "format_tool_summary",
    "is_meta_discovery_tool",
    "is_meta_or_error_source",
    "log",
    "merge_token_usage",
    "normalize_focus_selection",
    "normalize_focus_selections",
    "normalize_harness_display_name",
    "normalize_inline_tokens",
    "normalize_plan_items",
    "normalize_plan_status",
    "normalize_reasoning_effort",
    "normalize_referenced_materials",
    "normalize_referenced_tickers",
    "normalize_source_kind",
    "normalize_token_usage",
    "normalize_web_url",
    "project_session_detail",
    "project_session_summary",
    "resolve_mode_and_deep_research",
    "sanitize_url",
    "strip_mcp_tool_prefix",
    "sum_token_usage",
    "unwrap_mcp_error_message",
    "unwrap_tool_call",
    "upsert_step",
    "upsert_timeline_item",
    "utc_now_iso",
    "validate_as_of_date",
    "workspace_file_payload",
]
