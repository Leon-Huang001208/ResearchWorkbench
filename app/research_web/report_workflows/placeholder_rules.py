"""Placeholder / Section JSON rule control and single-slot rerun engine.

Supports `.docx`, `.pptx`, and `.md` run documents:
- Auto-discovers `{{placeholder}}` tokens and document sections/paragraphs via `OfficeDocument`.
- Stores and updates per-slot structured JSON rules (`prompt`, `keywords`, `knowledge_scope`,
  `rag_config`, `rerank`, `semantic_filter`, `data_bindings`, `constraints`) atomically per run.
- Reruns a single placeholder/section slot via external Harness (`agent_executors` /
  `HarnessRegistryService`) or deterministic data-binding refresh without regenerating the whole
  document, returning Track Changes diff + constraint verification and optional atomic apply.
"""

from __future__ import annotations

import copy
import difflib
import json
import os
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import Request
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import agent_executors, correction_impact, draft_handoff, editor, smart_update
from .external_harness import _atomic_write
from .models import WorkflowError
from .office_edits import EDITABLE_SUFFIXES, OfficeDocument

log = get_logger(__name__)

_RULES_LOCK = threading.RLock()
_PLACEHOLDER_TOKEN_RE = re.compile(r"\{\{\s*([^{}\n]{1,80}?)\s*\}\}")
_NUMBER_RE = re.compile(
    r"(?:[+＋﹢−－﹣-][ \t\u00a0\u3000]*)?\d+(?:[,，]\d{3})*(?:[.．]\d+)?[%％]?"
)


class KnowledgeScopeRule(BaseModel):
    model_config = ConfigDict(extra="allow")

    mode: Literal["all", "selected", "none"] = "all"
    kb_ids: list[str] = Field(default_factory=list, max_length=32)
    doc_ids: list[str] = Field(default_factory=list, max_length=64)
    time_window_days: int | None = Field(default=None, ge=1, le=3650)


class RagConfigRule(BaseModel):
    model_config = ConfigDict(extra="allow")

    enabled: bool = True
    top_k: int = Field(default=8, ge=1, le=100)
    chunk_size: int = Field(default=800, ge=100, le=8000)
    hybrid_alpha: float = Field(default=0.5, ge=0.0, le=1.0)


class RerankRule(BaseModel):
    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    model: str = Field(default="", max_length=120)
    top_n: int = Field(default=5, ge=1, le=50)


class SemanticFilterRule(BaseModel):
    model_config = ConfigDict(extra="allow")

    enabled: bool = False
    min_score: float = Field(default=0.65, ge=0.0, le=1.0)
    include_topics: list[str] = Field(default_factory=list, max_length=32)
    exclude_topics: list[str] = Field(default_factory=list, max_length=32)


class DataBindingRule(BaseModel):
    model_config = ConfigDict(extra="allow")

    kind: Literal["datahub", "pit", "excel_cell", "excel_chart", "metric"] = "datahub"
    source: str = Field(default="", max_length=160)
    workbook: str = Field(default="", max_length=160)
    sheet: str = Field(default="", max_length=120)
    coord: str = Field(default="", max_length=64)
    metric_key: str = Field(default="", max_length=120)
    label: str = Field(default="", max_length=160)
    as_of: str = Field(default="", max_length=64)


class SlotConstraintsRule(BaseModel):
    model_config = ConfigDict(extra="allow")

    min_chars: int | None = Field(default=None, ge=0, le=20000)
    max_chars: int | None = Field(default=None, ge=1, le=50000)
    preserve_numbers: bool = False
    forbidden_terms: list[str] = Field(default_factory=list, max_length=64)
    tone: str = Field(default="", max_length=120)
    require_citations: bool = False


class PlaceholderSlotRule(BaseModel):
    model_config = ConfigDict(extra="forbid")

    slot_id: str = Field(default="", max_length=160)
    label: str = Field(default="", max_length=160)
    section: str = Field(default="", max_length=160)
    filename: str = Field(default="", max_length=160)
    object_id: str = Field(default="", max_length=512)
    placeholder_key: str = Field(default="", max_length=120)
    replace_mode: Literal["paragraph", "token"] = "paragraph"
    prompt: str = Field(default="", max_length=8000)
    keywords: list[str] = Field(default_factory=list, max_length=64)
    knowledge_scope: KnowledgeScopeRule = Field(default_factory=KnowledgeScopeRule)
    rag_config: RagConfigRule = Field(default_factory=RagConfigRule)
    rerank: RerankRule = Field(default_factory=RerankRule)
    semantic_filter: SemanticFilterRule = Field(default_factory=SemanticFilterRule)
    data_bindings: list[DataBindingRule] = Field(default_factory=list, max_length=32)
    constraints: SlotConstraintsRule = Field(default_factory=SlotConstraintsRule)


class BulkPlaceholderRulesRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    filename: str = Field(default="", max_length=160)
    slots: list[PlaceholderSlotRule] = Field(default_factory=list, max_length=500)
    replace_all: bool = False


class RerunPlaceholderSlotRequest(BaseModel):
    model_config = ConfigDict(extra="forbid", str_strip_whitespace=True)

    filename: str = Field(default="", max_length=160)
    revision: str = Field(default="", max_length=64)
    mode: Literal["agent", "data_only", "override"] = "agent"
    agent_id: str = Field(default="", max_length=120)
    model_override: str = Field(default="", max_length=120)
    reasoning_effort: Literal["", "low", "medium", "high", "max"] = ""
    extra_instruction: str = Field(default="", max_length=4000)
    override_text: str | None = Field(default=None, max_length=50000)
    auto_apply: bool = False
    preserve_numbers: bool | None = None
    wait_seconds: float = Field(default=15.0, ge=0.0, le=60.0)


def _enforce_write_boundary(request: Request) -> None:
    draft_handoff.require_explicit_user_action(request)
    if (
        os.environ.get("RWB_TENANT_MODE") == "1"
        or getattr(request.state, "user", None) is not None
        or callable(getattr(request.app.state, "report_principal_resolver", None))
    ):
        principal = draft_handoff.resolve_request_principal(request)
        draft_handoff.enforce_report_project_write_boundary(principal)
        return
    principal = correction_impact.resolve_request_principal(request)
    correction_impact.enforce_report_write_boundary(principal)


def _rules_file(manager: Any, run_id: str) -> Path:
    return manager.catalog.run_path(run_id) / "placeholders.json"


def _load_saved_rules(path: Path) -> dict[str, Any]:
    if not path.is_file():
        return {"schema_version": 1, "slots": {}}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("slots"), dict):
            return data
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        log.warning("placeholder_rules_file_corrupt", error_type=type(exc).__name__)
    return {"schema_version": 1, "slots": {}}


def _save_rules(path: Path, payload: dict[str, Any]) -> None:
    payload["schema_version"] = 1
    payload["updated_at"] = time.time()
    _atomic_write(path, (json.dumps(payload, ensure_ascii=False, indent=2) + "\n").encode("utf-8"))


def _slugify_slot_id(raw: str) -> str:
    cleaned = re.sub(r"[^A-Za-z0-9_\u4e00-\u9fff:-]+", "_", raw.strip()).strip("_")
    return cleaned[:120] or f"slot_{uuid.uuid4().hex[:8]}"


def _default_slot_dict(
    *,
    slot_id: str,
    label: str,
    section: str,
    filename: str,
    object_id: str,
    placeholder_key: str = "",
    replace_mode: Literal["paragraph", "token"] = "paragraph",
    current_value: str = "",
) -> dict[str, Any]:
    base = PlaceholderSlotRule(
        slot_id=slot_id,
        label=label,
        section=section,
        filename=filename,
        object_id=object_id,
        placeholder_key=placeholder_key,
        replace_mode=replace_mode,
    ).model_dump(mode="json")
    base["current_value"] = current_value
    base["has_custom_rule"] = False
    return base


def _select_target_filename(row: dict[str, Any], requested: str = "") -> str:
    versions = (row.get("editor") or {}).get("versions") or {}
    if requested.strip():
        if requested.strip() not in versions:
            raise WorkflowError(f"本期编辑稿不包含文件：{requested}", "artifact_not_found", 404)
        return requested.strip()
    for preferred_ext in (".docx", ".pptx", ".md", ".markdown"):
        for name in versions:
            if Path(name).suffix.lower() == preferred_ext:
                return name
    for name in versions:
        if Path(name).suffix.lower() in EDITABLE_SUFFIXES:
            return name
    raise WorkflowError("当前期次没有可配置占位符的文档文件", "artifact_not_found", 404)


def discover_document_slots(filename: str, raw: bytes) -> list[dict[str, Any]]:
    """Discover explicit `{{placeholder}}` tokens and editable text paragraphs in `.docx`/`.pptx`/`.md`."""
    suffix = Path(filename).suffix.lower()
    if suffix not in {".docx", ".pptx", ".md", ".markdown"}:
        raise WorkflowError(
            "占位符规则控制仅支持 Word (.docx)、PPT (.pptx) 或 Markdown (.md) 文档",
            "placeholder_unsupported_format",
            422,
        )
    doc = OfficeDocument(filename, raw)
    discovered: list[dict[str, Any]] = []
    seen_ids: set[str] = set()

    for key, item in doc.items.items():
        if item.get("kind") != "text":
            continue
        text = str(item.get("value") or "")
        section = str(item.get("group") or "正文")
        label = str(item.get("label") or key)
        tokens = _PLACEHOLDER_TOKEN_RE.findall(text)
        if tokens:
            for token in tokens:
                token_clean = token.strip()
                slot_id = f"ph:{_slugify_slot_id(token_clean)}"
                if slot_id in seen_ids:
                    slot_id = f"{slot_id}:{len(discovered) + 1}"
                seen_ids.add(slot_id)
                replace_mode: Literal["paragraph", "token"] = (
                    "paragraph" if text.strip() == f"{{{{{token_clean}}}}}" else "token"
                )
                discovered.append(
                    _default_slot_dict(
                        slot_id=slot_id,
                        label=f"{{{{{token_clean}}}}}",
                        section=section,
                        filename=filename,
                        object_id=key,
                        placeholder_key=token_clean,
                        replace_mode=replace_mode,
                        current_value=text,
                    )
                )
        else:
            slot_id = key
            if slot_id not in seen_ids:
                seen_ids.add(slot_id)
                discovered.append(
                    _default_slot_dict(
                        slot_id=slot_id,
                        label=label,
                        section=section,
                        filename=filename,
                        object_id=key,
                        placeholder_key="",
                        replace_mode="paragraph",
                        current_value=text,
                    )
                )
    return discovered


def _merge_slots(
    discovered: list[dict[str, Any]],
    saved_slots: dict[str, dict[str, Any]],
    filename: str,
) -> list[dict[str, Any]]:
    merged: list[dict[str, Any]] = []
    consumed: set[str] = set()

    for slot in discovered:
        sid = slot["slot_id"]
        saved = saved_slots.get(sid)
        if not saved and slot.get("placeholder_key"):
            saved = saved_slots.get(slot["placeholder_key"])
        if isinstance(saved, dict):
            consumed.add(sid)
            if slot.get("placeholder_key"):
                consumed.add(slot["placeholder_key"])
            combined = copy.deepcopy(slot)
            for field in (
                "label",
                "section",
                "prompt",
                "keywords",
                "knowledge_scope",
                "rag_config",
                "rerank",
                "semantic_filter",
                "data_bindings",
                "constraints",
                "replace_mode",
            ):
                if field in saved and saved[field] not in (None, ""):
                    combined[field] = copy.deepcopy(saved[field])
            combined["has_custom_rule"] = True
            combined["updated_at"] = saved.get("updated_at")
            merged.append(combined)
        else:
            merged.append(slot)

    # Preserve custom saved slots bound to this file even if not yet inserted into document
    for sid, saved in saved_slots.items():
        if sid in consumed or not isinstance(saved, dict):
            continue
        if saved.get("filename") and saved.get("filename") != filename:
            continue
        item = copy.deepcopy(saved)
        item.setdefault("slot_id", sid)
        item.setdefault("filename", filename)
        item["has_custom_rule"] = True
        item.setdefault("current_value", "")
        merged.append(item)

    return merged


def _resolve_slot_data_bindings(
    manager: Any,
    row: dict[str, Any],
    run_id: str,
    bindings: list[dict[str, Any]],
) -> list[dict[str, Any]]:
    """Resolve bound values from run's DataHub/PIT snapshot or attached `.xlsx` workbooks."""
    if not bindings:
        return []
    resolved: list[dict[str, Any]] = []
    run_root = manager.catalog.run_path(run_id)
    snap_path = run_root / "outputs" / "datahub-refresh-snapshot.json"
    snap_metrics: dict[str, dict[str, Any]] = {}
    if snap_path.is_file():
        try:
            snap_data = json.loads(snap_path.read_text(encoding="utf-8"))
            for m in snap_data.get("metrics") or []:
                if isinstance(m, dict) and m.get("key"):
                    snap_metrics[str(m["key"])] = m
        except (OSError, json.JSONDecodeError):
            pass

    wb_cache: dict[str, OfficeDocument] = {}
    versions = (row.get("editor") or {}).get("versions") or {}
    for name in versions:
        if Path(name).suffix.lower() == ".xlsx":
            try:
                wb_raw = editor._current(manager, row, name)
                wb_cache[name] = OfficeDocument(name, wb_raw)
            except (WorkflowError, OSError):
                continue

    for b in bindings:
        kind = str(b.get("kind") or "datahub")
        entry = {
            "kind": kind,
            "label": str(b.get("label") or b.get("metric_key") or b.get("coord") or kind),
            "value": None,
            "unit": "",
            "as_of": str(b.get("as_of") or ""),
            "resolved": False,
        }
        if kind in {"datahub", "pit", "metric"} and b.get("metric_key"):
            m = snap_metrics.get(str(b["metric_key"]))
            if m:
                entry["value"] = m.get("value")
                entry["unit"] = str(m.get("unit") or "")
                entry["as_of"] = str(m.get("as_of") or entry["as_of"])
                entry["resolved"] = True
        elif kind in {"excel_cell", "excel_chart"} and b.get("sheet") and b.get("coord"):
            target_wb = str(b.get("workbook") or "").strip()
            candidates = (
                [wb_cache[target_wb]]
                if target_wb and target_wb in wb_cache
                else list(wb_cache.values())
            )
            sh = str(b["sheet"]).strip()
            co = str(b["coord"]).strip().upper()
            for wb_doc in candidates:
                cell_key = wb_doc.cells.get((sh, co))
                if not cell_key:
                    for (s_name, c_name), k in wb_doc.cells.items():
                        if s_name.casefold() == sh.casefold() and c_name.upper() == co:
                            cell_key = k
                            break
                if cell_key and cell_key in wb_doc.items:
                    entry["value"] = wb_doc.items[cell_key].get("value")
                    entry["resolved"] = True
                    entry["source_workbook"] = wb_doc.name
                    break
        resolved.append(entry)
    return resolved


def _check_slot_constraints(
    original: str, proposed: str, constraints: dict[str, Any]
) -> dict[str, Any]:
    issues: list[dict[str, Any]] = []
    length = len(proposed.strip())
    min_c = constraints.get("min_chars")
    max_c = constraints.get("max_chars")
    if isinstance(min_c, int) and length < min_c:
        issues.append(
            {
                "code": "below_min_chars",
                "detail": f"生成字数 {length} 少于下限 {min_c}",
                "severity": "warning",
            }
        )
    if isinstance(max_c, int) and length > max_c:
        issues.append(
            {
                "code": "exceeds_max_chars",
                "detail": f"生成字数 {length} 超过上限 {max_c}",
                "severity": "warning",
            }
        )
    hits = [
        str(term)
        for term in (constraints.get("forbidden_terms") or [])
        if str(term).strip() and str(term).strip() in proposed
    ]
    if hits:
        issues.append(
            {
                "code": "forbidden_terms_hit",
                "detail": f"命中禁用词：{'、'.join(hits)}",
                "terms": hits,
                "severity": "blocking",
            }
        )
    orig_nums = _NUMBER_RE.findall(original or "")
    prop_nums = _NUMBER_RE.findall(proposed or "")
    numbers_preserved = orig_nums == prop_nums
    if constraints.get("preserve_numbers") and not numbers_preserved:
        issues.append(
            {
                "code": "numbers_changed",
                "detail": "启用了严格保留数字约束，但生成结果中的数字序列与原文不一致",
                "severity": "blocking",
            }
        )
    return {
        "passed": not any(i["severity"] == "blocking" for i in issues),
        "char_count": length,
        "numbers_preserved": numbers_preserved,
        "issues": issues,
    }


def _build_slot_rerun_prompt(
    *,
    title: str,
    period: str,
    filename: str,
    slot: dict[str, Any],
    original_text: str,
    context_excerpt: str,
    resolved_bindings: list[dict[str, Any]],
    extra_instruction: str,
    reasoning_effort: str,
    style_rules: list[dict[str, Any]],
) -> str:
    parts = [
        "你是机构级研究报告单节精控写作专家。请仅围绕下面指定的单个占位符/段落槽位生成更新正文，不要重写报告其他部分。",
        f"报告：{title}（{period}） · 文件：{filename} · 章节：{slot.get('section') or '正文'} · 槽位：{slot.get('label') or slot.get('slot_id')}",
    ]
    if slot.get("placeholder_key"):
        parts.append(f"目标占位符：{{{{{slot['placeholder_key']}}}}}")
    if reasoning_effort:
        parts.append(f"思考深度档位：{reasoning_effort}")
    if slot.get("prompt"):
        parts.append(f"[槽位专属提示词]\n{slot['prompt']}")
    if slot.get("keywords"):
        parts.append(f"[检索关键词]\n{', '.join(str(k) for k in slot['keywords'])}")

    ks = slot.get("knowledge_scope") or {}
    rag = slot.get("rag_config") or {}
    rerank = slot.get("rerank") or {}
    sem = slot.get("semantic_filter") or {}
    retrieval_meta = {
        "knowledge_scope": ks,
        "rag_config": rag,
        "rerank": rerank,
        "semantic_filter": sem,
    }
    parts.append(f"[知识库与检索筛选规则 JSON]\n{json.dumps(retrieval_meta, ensure_ascii=False)}")

    if resolved_bindings:
        binding_lines = [
            f"- {b['label']}: {b['value']}{b['unit']} (as_of={b['as_of'] or 'N/A'}, resolved={b['resolved']})"
            for b in resolved_bindings
        ]
        parts.append("[已绑定最新数据口径]\n" + "\n".join(binding_lines))

    constraints = slot.get("constraints") or {}
    constraint_lines: list[str] = []
    if constraints.get("min_chars") is not None or constraints.get("max_chars") is not None:
        constraint_lines.append(
            f"字数范围：{constraints.get('min_chars') or 0} ~ {constraints.get('max_chars') or '不限'} 字"
        )
    if constraints.get("tone"):
        constraint_lines.append(f"语气风格：{constraints['tone']}")
    if constraints.get("forbidden_terms"):
        constraint_lines.append(f"严禁出现词汇：{'、'.join(constraints['forbidden_terms'])}")
    if constraints.get("preserve_numbers"):
        constraint_lines.append("严格保留原文所有数值与顺序，禁止修改或编造数字。")
    if constraints.get("require_citations"):
        constraint_lines.append("关键数据结论需保留来源或口径标注。")
    if constraint_lines:
        parts.append("[槽位约束]\n" + "\n".join(f"- {line}" for line in constraint_lines))

    if style_rules:
        s_lines = [
            f"- {r.get('title')}: {r.get('rule_text')}"
            for r in style_rules[:5]
            if r.get("rule_text")
        ]
        if s_lines:
            parts.append("[项目长期写作规则]\n" + "\n".join(s_lines))

    parts.append(f"[当前原文]\n{original_text}")
    if context_excerpt:
        parts.append(f"[相邻上下文参考]\n{context_excerpt[:1400]}")
    if extra_instruction:
        parts.append(f"[本次补充指令]\n{extra_instruction}")
    parts.append("请直接输出该槽位替换后的纯正文内容，不要输出多余前后缀或 Markdown 代码块包裹。")
    return "\n\n".join(parts)


def _compute_slot_diff(original: str, proposed: str) -> dict[str, Any]:
    diff_lines = list(
        difflib.unified_diff(
            (original or "").splitlines(),
            (proposed or "").splitlines(),
            fromfile="原稿",
            tofile="单节重跑建议",
            lineterm="",
            n=2,
        )
    )
    return {
        "changed": (original or "").strip() != (proposed or "").strip(),
        "original_chars": len(original or ""),
        "proposed_chars": len(proposed or ""),
        "unified_diff": "\n".join(diff_lines[:80]),
    }


def _apply_slot_replacement(
    doc: OfficeDocument, slot: dict[str, Any], new_text: str
) -> tuple[str, str]:
    object_id = str(slot.get("object_id") or "")
    if object_id not in doc.items:
        # Try matching by placeholder token across document text items
        pkey = str(slot.get("placeholder_key") or "").strip()
        if pkey:
            needle = f"{{{{{pkey}}}}}"
            for k, it in doc.items.items():
                if it.get("kind") == "text" and needle in str(it.get("value") or ""):
                    object_id = k
                    break
    if not object_id or object_id not in doc.items:
        raise WorkflowError(
            "目标占位符在当前文档中已不存在，请重新刷新大纲", "slot_object_missing", 409
        )

    original = str(doc.items[object_id].get("value") or "")
    pkey = str(slot.get("placeholder_key") or "").strip()
    if slot.get("replace_mode") == "token" and pkey:
        pattern = re.compile(r"\{\{\s*" + re.escape(pkey) + r"\s*\}\}")
        final_para = pattern.sub(lambda _m: new_text, original, count=1)
    else:
        final_para = new_text

    doc.change(object_id, final_para)
    return object_id, final_para


# --- Route Handlers ---


def list_run_placeholders_route(
    run_id: str, request: Request, *, filename: str = ""
) -> dict[str, Any]:
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        target_file = _select_target_filename(row, filename)
        raw = editor._current(manager, row, target_file)
        revision = editor._digest(raw)
        rules_path = _rules_file(manager, run_id)

    with _RULES_LOCK:
        saved = _load_saved_rules(rules_path)
    discovered = discover_document_slots(target_file, raw)
    merged = _merge_slots(discovered, saved.get("slots") or {}, target_file)
    placeholder_count = sum(1 for s in merged if s.get("placeholder_key"))
    configured_count = sum(1 for s in merged if s.get("has_custom_rule"))
    return {
        "run_id": run_id,
        "filename": target_file,
        "format": Path(target_file).suffix.lower().lstrip("."),
        "revision": revision,
        "slot_count": len(merged),
        "placeholder_count": placeholder_count,
        "configured_count": configured_count,
        "slots": merged,
    }


def upsert_run_placeholder_route(
    run_id: str, slot_id: str, body: PlaceholderSlotRule, request: Request
) -> dict[str, Any]:
    _enforce_write_boundary(request)
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        editor._writable(row)
        target_file = _select_target_filename(row, body.filename)
        rules_path = _rules_file(manager, run_id)

    record = body.model_dump(mode="json")
    record["slot_id"] = slot_id
    record["filename"] = target_file
    record["updated_at"] = time.time()

    with _RULES_LOCK:
        data = _load_saved_rules(rules_path)
        data.setdefault("slots", {})[slot_id] = record
        _save_rules(rules_path, data)

    log.info("placeholder_rule_saved", run_id=run_id, slot_id=slot_id, doc_name=target_file)
    return {"ok": True, "run_id": run_id, "filename": target_file, "slot": record}


def bulk_upsert_run_placeholders_route(
    run_id: str, body: BulkPlaceholderRulesRequest, request: Request
) -> dict[str, Any]:
    _enforce_write_boundary(request)
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        editor._writable(row)
        target_file = _select_target_filename(row, body.filename)
        rules_path = _rules_file(manager, run_id)

    now = time.time()
    with _RULES_LOCK:
        data = _load_saved_rules(rules_path)
        slots_map = {} if body.replace_all else dict(data.get("slots") or {})
        for slot in body.slots:
            sid = slot.slot_id.strip() or (
                f"ph:{_slugify_slot_id(slot.placeholder_key)}"
                if slot.placeholder_key
                else slot.object_id.strip() or _slugify_slot_id(slot.label or "slot")
            )
            entry = slot.model_dump(mode="json")
            entry["slot_id"] = sid
            entry["filename"] = target_file
            entry["updated_at"] = now
            slots_map[sid] = entry
        data["slots"] = slots_map
        _save_rules(rules_path, data)

    log.info("placeholder_rules_bulk_saved", run_id=run_id, count=len(body.slots))
    return list_run_placeholders_route(run_id, request, filename=target_file)


def delete_run_placeholder_route(run_id: str, slot_id: str, request: Request) -> dict[str, Any]:
    _enforce_write_boundary(request)
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        editor._writable(row)
        rules_path = _rules_file(manager, run_id)

    with _RULES_LOCK:
        data = _load_saved_rules(rules_path)
        existed = slot_id in (data.get("slots") or {})
        if existed:
            del data["slots"][slot_id]
            _save_rules(rules_path, data)
    return {"deleted": existed, "run_id": run_id, "slot_id": slot_id}


def rerun_run_placeholder_route(
    run_id: str, slot_id: str, body: RerunPlaceholderSlotRequest, request: Request
) -> dict[str, Any]:
    _enforce_write_boundary(request)
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id, auto_attach=True)
        editor._writable(row)
        target_file = _select_target_filename(row, body.filename)
        raw = editor._current(manager, row, target_file, body.revision or None)
        revision = editor._digest(raw)
        rules_path = _rules_file(manager, run_id)
        wf_row = manager.catalog._row(row["workflow_id"])
        title = str(wf_row.get("draft_manifest", {}).get("name") or row["workflow_id"])
        period = str(row.get("period_label") or "")
        tpl_id = (row["editor"].get("creation") or {}).get("template_id")
        style_rules = smart_update.active_rules_for_context(
            request,
            workflow_id=row.get("workflow_id"),
            template_id=str(tpl_id) if tpl_id else None,
        )

    with _RULES_LOCK:
        saved = _load_saved_rules(rules_path)
    discovered = discover_document_slots(target_file, raw)
    merged = _merge_slots(discovered, saved.get("slots") or {}, target_file)
    slot = next(
        (
            s
            for s in merged
            if s.get("slot_id") == slot_id
            or s.get("object_id") == slot_id
            or s.get("placeholder_key") == slot_id
        ),
        None,
    )
    if slot is None:
        raise WorkflowError(f"未找到占位符槽位：{slot_id}", "slot_not_found", 404)

    doc = OfficeDocument(target_file, raw)
    object_id = str(slot.get("object_id") or "")
    original_text = (
        str(doc.items[object_id].get("value") or "")
        if object_id in doc.items
        else str(slot.get("current_value") or "")
    )

    with manager.catalog._exclusive():
        live_row = editor._run(manager, run_id, auto_attach=True)
        resolved_bindings = _resolve_slot_data_bindings(
            manager, live_row, run_id, list(slot.get("data_bindings") or [])
        )

    constraints = dict(slot.get("constraints") or {})
    if body.preserve_numbers is not None:
        constraints["preserve_numbers"] = body.preserve_numbers

    proposed_text = ""
    execution_meta: dict[str, Any] = {"mode": body.mode, "agent_id": "", "engine": body.mode}

    if body.mode == "override":
        if body.override_text is None or not body.override_text.strip():
            raise WorkflowError("override 模式必须提供替换文本", "override_text_required", 422)
        proposed_text = body.override_text.strip()
    elif body.mode == "data_only":
        resolved_vals = [b for b in resolved_bindings if b.get("resolved")]
        if not resolved_vals:
            raise WorkflowError(
                "当前槽位没有已解析的数据绑定值，请先刷新数据或切换为 AI Agent 重跑",
                "slot_data_bindings_unresolved",
                409,
            )
        if len(resolved_vals) == 1 and slot.get("replace_mode") == "token":
            b0 = resolved_vals[0]
            proposed_text = f"{b0['value']}{b0['unit']}"
        else:
            segments = [f"{b['label']}为{b['value']}{b['unit']}" for b in resolved_vals]
            proposed_text = "；".join(segments) + "。"
    else:
        # Route strictly through existing HarnessRegistryService / agent_executors
        registry = agent_executors._registry_service(request)
        chosen_agent_id = body.agent_id
        if not chosen_agent_id:
            listing = registry.list_report_agents(workflow_id=row["workflow_id"])
            chosen_agent_id = str(
                listing.get("workflow_default_agent_id") or listing.get("default_agent_id") or ""
            )
        if not chosen_agent_id:
            raise WorkflowError("请先指定或配置一个可用的外置 Harness Agent", "agent_required", 422)
        profile, secrets = registry.get_report_agent_with_secrets(chosen_agent_id)
        if not profile:
            raise WorkflowError("指定的外置 Agent 不存在", "agent_not_found", 404)
        if profile["kind"] == "mcp":
            raise WorkflowError("MCP 代理请走 MCP 派发通道", "agent_kind_unsupported", 422)
        if not profile.get("available"):
            raise WorkflowError(
                f"外置 Agent「{profile['name']}」当前不可用：{profile.get('status_label')}",
                "agent_unavailable",
                409,
            )

        section_group = str(slot.get("section") or "")
        section_items = [
            it
            for it in doc.items.values()
            if (not section_group or it.get("group") == section_group)
            and it.get("kind") == "text"
            and str(it.get("value") or "").strip()
        ]
        context_excerpt = "\n\n".join(str(it["value"]) for it in section_items[:12])
        prompt = _build_slot_rerun_prompt(
            title=title,
            period=period,
            filename=target_file,
            slot=slot,
            original_text=original_text,
            context_excerpt=context_excerpt,
            resolved_bindings=resolved_bindings,
            extra_instruction=body.extra_instruction,
            reasoning_effort=body.reasoning_effort,
            style_rules=style_rules,
        )
        execution_meta.update(
            {
                "agent_id": profile["id"],
                "agent_name": profile["name"],
                "agent_kind": profile["kind"],
                "model": body.model_override or profile.get("model") or "",
                "reasoning_effort": body.reasoning_effort,
            }
        )
        job_id = uuid.uuid4().hex
        if profile["kind"] == "local_cli":
            proposed_text, _stderr = agent_executors._run_local_cli(
                job_id, profile, prompt, body.model_override
            )
        elif profile["kind"] == "webhook":
            proposed_text, _stderr = agent_executors._run_webhook(
                profile,
                secrets,
                {
                    "event": "rwb.report.placeholder_rerun",
                    "run_id": run_id,
                    "filename": target_file,
                    "slot_id": slot["slot_id"],
                    "slot_rule": slot,
                    "prompt": prompt,
                },
            )
        elif profile["kind"] == "openai_compatible":
            proposed_text, _stderr = agent_executors._run_openai_compatible(
                profile, secrets, prompt, body.model_override
            )
        else:
            # desktop_app handoff
            return {
                "ok": True,
                "status": "handoff",
                "run_id": run_id,
                "filename": target_file,
                "slot_id": slot["slot_id"],
                "revision": revision,
                "handoff_prompt": prompt,
                "applied": False,
                "execution": execution_meta,
            }

    constraint_checks = _check_slot_constraints(original_text, proposed_text, constraints)
    diff = _compute_slot_diff(original_text, proposed_text)
    applied = False
    new_revision = revision
    updated_paragraph = proposed_text
    run_summary: dict[str, Any] | None = None

    if body.auto_apply:
        if not constraint_checks["passed"]:
            first_issue = next(
                (i["detail"] for i in constraint_checks["issues"] if i["severity"] == "blocking"),
                "未通过槽位合规/数字保留约束",
            )
            raise WorkflowError(first_issue, "slot_constraint_blocked", 422)
        with manager.catalog._exclusive():
            live_row = editor._run(manager, run_id, auto_attach=True)
            editor._writable(live_row)
            live_raw = editor._current(manager, live_row, target_file, revision)
            live_doc = OfficeDocument(target_file, live_raw)
            applied_obj_id, updated_paragraph = _apply_slot_replacement(
                live_doc, slot, proposed_text
            )
            editor._save(
                manager,
                live_row,
                target_file,
                live_doc.render(),
                "placeholder_slot_rerun",
                slot_id=slot["slot_id"],
                objects=[applied_obj_id],
            )
            new_revision = live_row["editor"]["versions"][target_file][-1]["sha"]
            run_summary = editor._summary(manager.runtime.public_run(live_row))
            applied = True

    log.info(
        "placeholder_slot_rerun_completed",
        run_id=run_id,
        doc_name=target_file,
        slot_id=slot["slot_id"],
        mode=body.mode,
        applied=applied,
    )
    return {
        "ok": True,
        "status": "completed",
        "run_id": run_id,
        "filename": target_file,
        "slot_id": slot["slot_id"],
        "object_id": object_id,
        "revision": new_revision,
        "original_text": original_text,
        "proposed_text": proposed_text,
        "updated_paragraph": updated_paragraph,
        "diff": diff,
        "resolved_bindings": resolved_bindings,
        "constraint_checks": constraint_checks,
        "applied": applied,
        "execution": execution_meta,
        "run": run_summary,
    }
