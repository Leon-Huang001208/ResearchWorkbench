"""Smart report template extraction, six-dimension rule storage, and cross-project composition."""

from __future__ import annotations

import json
import re
import threading
import time
import uuid
from collections import Counter
from difflib import SequenceMatcher
from pathlib import Path
from typing import Any, Literal

from fastapi import Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import editor
from .external_harness import MAX_ARTIFACT_BYTES, _atomic_write, _safe_filename
from .models import WorkflowError
from .office_edits import OFFICE, OfficeDocument

log = get_logger(__name__)

DimensionKey = Literal["visual", "structure", "data", "analysis", "writing", "production"]

TEMPLATE_DIMENSIONS: tuple[DimensionKey, ...] = (
    "visual",
    "structure",
    "data",
    "analysis",
    "writing",
    "production",
)
DIMENSION_LABELS = {
    "visual": "视觉",
    "structure": "结构",
    "data": "数据",
    "analysis": "分析",
    "writing": "写作",
    "production": "生产",
}
SCOPE_LABELS = {
    "full": "整份报告",
    "section": "章节 / 单页",
    "block": "图表 / 规则块",
}
ITEM_ROLE_LABELS = {
    "fixed": "固定原文",
    "dynamic_numeric": "动态数字",
    "dynamic_narrative": "重新分析",
}

_TEMPLATE_LOCK = threading.RLock()
_SECTION_PREFIX_RE = re.compile(
    r"^(?:■\s*|※※\s*|【[^】]{1,20}】\s*|"
    r"[一二三四五六七八九十]+[、.．]\s*|"
    r"第[一二三四五六七八九十0-9]+[章节部分篇]\s*|"
    r"\d+(?:\.\d+){0,2}[、.．]\s+)"
)
_DATE_RE = re.compile(
    r"(?:20\d{2}[-/.年]\d{1,2}(?:[-/.月]\d{1,2}日?)?|\d{1,2}月\d{1,2}日|\d{4}Q[1-4])"
)
_NUMBER_RE = re.compile(
    r"(?:[+＋﹢−－﹣-]\s*)?\d+(?:[,，]\d{3})*(?:[.．]\d+)?(?:[%％]|亿元|万元|万亿|个百分点|bp|BP)?"
)
_DIRECTION_RE = re.compile(r"(?:净流入|净流出|上涨|下跌|上升|下降|增长|回落|收涨|收跌|涨|跌|增|降)")


class TemplateSlotItem(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=160)
    section: str = Field(default="正文", max_length=120)
    label: str = Field(default="", max_length=120)
    role: Literal["fixed", "dynamic_numeric", "dynamic_narrative"] = "dynamic_narrative"
    depth: Literal["L0", "L1", "L2", "L3", "L4", "L5"] = "L2"
    sample: str = Field(default="", max_length=8000)
    pattern: str = Field(default="", max_length=8000)
    samples: list[str] = Field(default_factory=list, max_length=6)
    binding_status: Literal["none", "auto_bound", "suggested", "ambiguous", "confirmed"] = "none"
    candidates: list[dict[str, Any]] = Field(default_factory=list, max_length=8)
    confirmed_binding: dict[str, Any] | None = None


class TemplateSection(BaseModel):
    model_config = ConfigDict(extra="ignore")

    id: str = Field(min_length=1, max_length=120)
    title: str = Field(min_length=1, max_length=120)
    level: int = Field(default=1, ge=1, le=4)
    role: Literal["fixed", "dynamic_numeric", "dynamic_narrative"] = "dynamic_narrative"
    depth: Literal["L0", "L1", "L2", "L3", "L4", "L5"] = "L2"
    item_count: int = Field(default=0, ge=0)
    items: list[TemplateSlotItem] = Field(default_factory=list, max_length=200)


class SaveSmartTemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=160)
    scope: Literal["full", "section", "block"] = "full"
    summary: str = Field(default="", max_length=1000)
    source_workflow: str | None = Field(default=None, max_length=80)
    source_files: list[str] = Field(default_factory=list, max_length=12)
    dimensions: list[DimensionKey] = Field(default_factory=lambda: list(TEMPLATE_DIMENSIONS))
    sections: list[TemplateSection] = Field(default_factory=list, max_length=80)
    rules: dict[str, Any] = Field(default_factory=dict)


class UpdateSmartTemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=160)
    scope: Literal["full", "section", "block"] | None = None
    summary: str | None = Field(default=None, max_length=1000)
    dimensions: list[DimensionKey] | None = None
    sections: list[TemplateSection] | None = Field(default=None, max_length=80)
    rules: dict[str, Any] | None = None


class ApplySmartTemplateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    period: str = Field(min_length=1, max_length=80)
    title: str = Field(default="", max_length=160)
    workflow_id: str | None = Field(
        default=None, pattern=r"^[a-z0-9]+(?:-[a-z0-9]+)*$", min_length=2, max_length=80
    )
    prompt: str = Field(default="", max_length=4000)
    audience: str = Field(default="", max_length=120)
    selected_section_ids: list[str] = Field(default_factory=list, max_length=80)
    extra_template_ids: list[str] = Field(default_factory=list, max_length=10)
    inherit_dimensions: list[DimensionKey] = Field(
        default_factory=lambda: list(TEMPLATE_DIMENSIONS)
    )


def _templates_file(request: Request) -> Path:
    root = request.app.state.research.store.root / "report-templates"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root / "index.json"


def _load_index(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), dict):
            return data["items"]
    except (OSError, ValueError, TypeError) as exc:
        log.warning("smart_templates_index_corrupt", error_type=type(exc).__name__)
    return {}


def _save_index(path: Path, items: dict[str, dict[str, Any]]) -> None:
    payload = json.dumps({"schema_version": 1, "items": items}, ensure_ascii=False, indent=2)
    _atomic_write(path, payload.encode("utf-8"))


def _mask_dynamic_tokens(text: str) -> str:
    masked = _DATE_RE.sub("{{日期}}", text)
    masked = _NUMBER_RE.sub("{{数值}}", masked)
    masked = _DIRECTION_RE.sub("{{方向}}", masked)
    return re.sub(r"\s+", " ", masked).strip()


def _detect_heading(item: dict[str, Any], *, allow_bold_fallback: bool) -> tuple[bool, int, str]:
    text = item["value"].strip()
    if not text or len(text) > 52:
        return False, 0, ""
    if text.startswith("■"):
        return True, 1, text.lstrip("■").strip()
    if text.startswith("※※"):
        return True, 2, text.lstrip("※").strip()
    if _SECTION_PREFIX_RE.match(text) and not text.endswith(("。", "！", "？")):
        level = 2 if re.match(r"^\d+\.\d+", text) else 1
        return True, level, text
    if (
        allow_bold_fallback
        and item.get("bold") is True
        and 2 <= len(text) <= 28
        and not any(ch in text for ch in ("。", "；", "，", "！", "？", ":", "：", "(", "（"))
    ):
        return True, 2, text
    return False, 0, ""


def _parse_document_sections(doc: OfficeDocument) -> tuple[list[dict[str, Any]], dict[str, Any]]:
    sections: list[dict[str, Any]] = []
    current_section: dict[str, Any] | None = None
    sizes: Counter[float] = Counter()
    aligns: Counter[str] = Counter()
    afters: Counter[float] = Counter()
    bold_count = 0
    text_lengths: list[int] = []

    def ensure_section(title: str, level: int = 1) -> dict[str, Any]:
        nonlocal current_section
        clean = title.strip() or "正文"
        sec = {
            "id": f"sec-{len(sections) + 1}",
            "title": clean[:120],
            "level": level,
            "paragraphs": [],
            "charts": [],
        }
        sections.append(sec)
        current_section = sec
        return sec

    # Check whether document has explicit section markers so table bold cells are not misclassified
    has_explicit_headings = any(
        item["kind"] == "text"
        and (
            (item["group"] not in {"正文"} and not item["group"].startswith("图表 "))
            or _detect_heading(item, allow_bold_fallback=False)[0]
        )
        for item in doc.items.values()
    )

    # Track explicit groups from OfficeDocument (headings or PPT slides)
    last_group = ""
    for item in doc.items.values():
        kind = item["kind"]
        group = item["group"]
        if kind == "text":
            value = item["value"].strip()
            if not value:
                continue
            if item.get("size"):
                sizes[float(item["size"])] += 1
            if item.get("align"):
                aligns[str(item["align"])] += 1
            if item.get("after") is not None:
                afters[float(item["after"])] += 1
            if item.get("bold"):
                bold_count += 1
            text_lengths.append(len(value))

            is_heading, level, heading_title = _detect_heading(
                item, allow_bold_fallback=not has_explicit_headings
            )
            if group != last_group and group not in {"正文"} and not group.startswith("图表 "):
                ensure_section(group, 1)
                last_group = group
                if value == group:
                    continue
            if is_heading:
                ensure_section(heading_title, level)
                continue
            if current_section is None:
                ensure_section(group if group != "正文" else "正文概览", 1)
            assert current_section is not None
            current_section["paragraphs"].append(
                {
                    "id": item["id"],
                    "label": item["label"],
                    "value": value,
                    "masked": _mask_dynamic_tokens(value),
                    "has_numbers": bool(_NUMBER_RE.search(value) or _DATE_RE.search(value)),
                }
            )
        elif kind.startswith("chart_") and group.startswith("图表 "):
            if current_section is None:
                ensure_section("图表区", 1)
            assert current_section is not None
            existing = next((c for c in current_section["charts"] if c["group"] == group), None)
            if existing is None:
                part = item["id"].split(":")[0]
                existing = {
                    "group": group,
                    "part": part,
                    "external_book": doc.chart_books.get(part, ""),
                    "sources": [],
                    "numeric_samples": [],
                }
                current_section["charts"].append(existing)
            src = item.get("source") or ""
            if src and src not in existing["sources"] and len(existing["sources"]) < 8:
                existing["sources"].append(src)
            if kind == "chart_number" and len(existing["numeric_samples"]) < 8:
                existing["numeric_samples"].append(item["value"])

    visual_summary = {
        "format": doc.suffix.lstrip("."),
        "common_sizes": [size for size, _ in sizes.most_common(4)],
        "common_alignments": [align for align, _ in aligns.most_common(3)],
        "common_spacing_after": [sp for sp, _ in afters.most_common(3)],
        "bold_paragraph_count": bold_count,
        "avg_paragraph_chars": (
            round(sum(text_lengths) / len(text_lengths), 1) if text_lengths else 0
        ),
    }
    return sections, visual_summary


def _index_workbook_values(workbooks: list[OfficeDocument]) -> dict[str, list[dict[str, Any]]]:
    lookup: dict[str, list[dict[str, Any]]] = {}
    for wb in workbooks:
        for item in wb.items.values():
            if item["kind"] not in {"number", "formula"}:
                continue
            raw_val = item["value"].strip()
            if not raw_val:
                continue
            try:
                num = float(raw_val)
            except ValueError:
                continue
            # Index both raw value and percentage form (0.0082 <-> 0.82) for matching prose
            keys = {f"{num:.2f}", f"{num:.4f}"}
            if 0 < abs(num) < 1:
                keys.add(f"{num * 100:.2f}")
            entry = {
                "workbook": wb.name,
                "sheet": item["group"],
                "coord": item["label"],
                "value": raw_val,
                "formula": item.get("formula"),
            }
            for k in keys:
                bucket = lookup.setdefault(k, [])
                if len(bucket) < 6:
                    bucket.append(entry)
    return lookup


def _match_text_numbers_to_workbooks(
    text: str, lookup: dict[str, list[dict[str, Any]]]
) -> tuple[Literal["none", "suggested", "ambiguous"], list[dict[str, Any]]]:
    if not lookup:
        return "none", []
    matches: list[dict[str, Any]] = []
    seen: set[tuple[str, str, str]] = set()
    for token in _NUMBER_RE.findall(text):
        cleaned = re.sub(r"[^\d.\-]", "", token)
        if not cleaned or cleaned in {".", "-"}:
            continue
        try:
            val = float(cleaned)
        except ValueError:
            continue
        # Skip trivial small integers and calendar years to avoid noisy matches
        if abs(val) in {0, 1, 2, 3, 4, 5, 10, 100} or (1990 <= val <= 2035 and "." not in cleaned):
            continue
        for key in (f"{val:.2f}", f"{val:.4f}"):
            for cand in lookup.get(key, []):
                sig = (cand["workbook"], cand["sheet"], cand["coord"])
                if sig not in seen:
                    seen.add(sig)
                    matches.append({**cand, "matched_token": token})
                if len(matches) >= 6:
                    break
    if not matches:
        return "none", []
    if len(matches) == 1:
        return "suggested", matches
    return "ambiguous", matches


def analyze_documents(
    docs: list[OfficeDocument], workbooks: list[OfficeDocument] | None = None
) -> dict[str, Any]:
    """Extract fixed/dynamic structure, six-dimension rules, and workbook binding candidates."""
    if not docs:
        raise WorkflowError(
            "请至少提供一份 Word 或 PPT 报告进行提取", "template_docs_required", 422
        )
    workbooks = workbooks or []
    wb_lookup = _index_workbook_values(workbooks)

    parsed_list = [_parse_document_sections(doc) for doc in docs]
    primary_sections, primary_visual = parsed_list[0]
    other_parsed = parsed_list[1:]
    multi_period = len(docs) >= 2

    # Build lookup of other periods' sections by normalized title
    other_by_title: list[dict[str, dict[str, Any]]] = []
    for sec_list, _ in other_parsed:
        other_by_title.append({sec["title"]: sec for sec in sec_list})

    extracted_sections: list[dict[str, Any]] = []
    role_counts: Counter[str] = Counter()
    binding_counts: Counter[str] = Counter()
    chart_bindings: list[dict[str, Any]] = []
    style_samples: list[str] = []

    for sec_idx, sec in enumerate(primary_sections, 1):
        items: list[dict[str, Any]] = []
        peer_sections = [m.get(sec["title"]) for m in other_by_title if sec["title"] in m]
        for para_idx, para in enumerate(sec["paragraphs"], 1):
            value = para["value"]
            masked = para["masked"]
            samples = [value]

            role: Literal["fixed", "dynamic_numeric", "dynamic_narrative"]
            depth: Literal["L0", "L1", "L2", "L3"]
            if multi_period and peer_sections:
                exact_same = 0
                pattern_same = 0
                for peer in peer_sections:
                    assert peer is not None
                    peer_paras = peer["paragraphs"]
                    if para_idx - 1 < len(peer_paras):
                        candidate = peer_paras[para_idx - 1]
                    else:
                        candidate = max(
                            peer_paras,
                            key=lambda p: SequenceMatcher(None, masked, p["masked"]).ratio(),
                            default=None,
                        )
                    if not candidate:
                        continue
                    if candidate["value"] not in samples and len(samples) < 4:
                        samples.append(candidate["value"])
                    if candidate["value"] == value:
                        exact_same += 1
                    elif SequenceMatcher(None, masked, candidate["masked"]).ratio() >= 0.72:
                        pattern_same += 1
                if exact_same == len(peer_sections):
                    role, depth = "fixed", "L0"
                elif exact_same + pattern_same >= len(peer_sections) and para["has_numbers"]:
                    role, depth = "dynamic_numeric", "L2"
                else:
                    role, depth = "dynamic_narrative", "L3"
            else:
                if not para["has_numbers"] and len(value) <= 60:
                    role, depth = "fixed", "L0"
                elif para["has_numbers"] and len(value) <= 180:
                    role, depth = "dynamic_numeric", "L2"
                else:
                    role, depth = "dynamic_narrative", "L3"

            b_status, b_cands = _match_text_numbers_to_workbooks(value, wb_lookup)
            role_counts[role] += 1
            if b_status != "none":
                binding_counts[b_status] += 1
            if role in {"dynamic_numeric", "dynamic_narrative"} and len(style_samples) < 5:
                style_samples.append(value[:160])

            items.append(
                {
                    "id": f"s{sec_idx}-p{para_idx}",
                    "section": sec["title"],
                    "label": para["label"],
                    "role": role,
                    "depth": depth,
                    "sample": value[:1200],
                    "pattern": masked[:1200] if role == "dynamic_numeric" else value[:1200],
                    "samples": [s[:400] for s in samples],
                    "binding_status": b_status,
                    "candidates": b_cands,
                }
            )

        for chart in sec["charts"]:
            has_external = bool(chart["external_book"] or chart["sources"])
            status: Literal["auto_bound", "ambiguous", "none"] = (
                "auto_bound" if has_external else ("ambiguous" if workbooks else "none")
            )
            if status != "none":
                binding_counts[status] += 1
            chart_bindings.append(
                {
                    "section": sec["title"],
                    "chart": chart["group"],
                    "external_book": chart["external_book"],
                    "sources": chart["sources"],
                    "binding_status": status,
                }
            )

        # Infer dominant section role
        sec_roles = Counter(item["role"] for item in items)
        dominant_role = sec_roles.most_common(1)[0][0] if sec_roles else "dynamic_narrative"
        dominant_depth: Literal["L0", "L1", "L2", "L3"] = (
            "L0"
            if dominant_role == "fixed"
            else ("L2" if dominant_role == "dynamic_numeric" else "L3")
        )
        extracted_sections.append(
            {
                "id": sec["id"],
                "title": sec["title"],
                "level": sec["level"],
                "role": dominant_role,
                "depth": dominant_depth,
                "item_count": len(items),
                "items": items[:120],
            }
        )

    # Identify embedded images (e.g. pasted chart screenshots) so 2C preserves originals unless confirmed
    image_charts: list[dict[str, Any]] = []
    media_prefix = "word/media/" if docs[0].suffix == ".docx" else "ppt/media/"
    image_exts = {".png", ".jpg", ".jpeg", ".bmp", ".gif", ".tiff", ".emf", ".wmf"}
    for idx, part_name in enumerate(sorted(docs[0].parts), 1):
        if not part_name.startswith(media_prefix):
            continue
        if Path(part_name).suffix.lower() not in image_exts:
            continue
        image_charts.append(
            {
                "id": f"img-{idx}",
                "media_path": part_name,
                "filename": Path(part_name).name,
                "bytes": len(docs[0].parts[part_name]),
                "binding_status": "image_unlinked",
                "decision": "keep_image",
                "confirmed_binding": None,
                "note": "粘贴图片缺少原始数据引用，默认保留原图待关联",
            }
        )

    rules = {
        "visual": primary_visual,
        "structure": {
            "section_count": len(extracted_sections),
            "outline": [s["title"] for s in extracted_sections],
            "multi_period_compared": multi_period,
            "source_doc_count": len(docs),
        },
        "data": {
            "workbooks": [wb.name for wb in workbooks],
            "charts": chart_bindings,
            "image_charts": image_charts,
            "binding_counts": dict(binding_counts),
        },
        "analysis": {
            "default_depth": "L3",
            "section_depths": {s["title"]: s["depth"] for s in extracted_sections},
        },
        "writing": {
            "avg_paragraph_chars": primary_visual["avg_paragraph_chars"],
            "style_samples": style_samples,
            "tone_hint": "机构投研客观口径，先给数据与变动幅度，再做结构拆解与风险提示",
        },
        "production": {
            "formats": [docs[0].suffix.lstrip(".")],
            "execution_mode": "external_harness",
            "review_checks": ["数据准确性", "内容一致性", "文件完整性"],
        },
    }

    return {
        "source_files": [doc.name for doc in docs] + [wb.name for wb in workbooks],
        "multi_period": multi_period,
        "summary": {
            "sections": len(extracted_sections),
            "fixed": role_counts["fixed"],
            "dynamic_numeric": role_counts["dynamic_numeric"],
            "dynamic_narrative": role_counts["dynamic_narrative"],
            "charts": len(chart_bindings),
            "auto_bound": binding_counts["auto_bound"],
            "suggested": binding_counts["suggested"],
            "ambiguous": binding_counts["ambiguous"],
        },
        "sections": extracted_sections,
        "rules": rules,
    }


def list_templates(
    request: Request,
    *,
    scope: str | None = None,
    dimension: str | None = None,
    q: str = "",
) -> dict[str, Any]:
    path = _templates_file(request)
    with _TEMPLATE_LOCK:
        items = list(_load_index(path).values())
    items.sort(key=lambda row: row.get("updated_at", 0), reverse=True)
    needle = q.strip().lower()
    filtered = []
    for row in items:
        if scope and scope != "all" and row.get("scope") != scope:
            continue
        if dimension and dimension != "all" and dimension not in (row.get("dimensions") or []):
            continue
        if needle:
            haystack = " ".join(
                [
                    str(row.get("name") or ""),
                    str(row.get("summary") or ""),
                    " ".join(s.get("title", "") for s in row.get("sections") or []),
                ]
            ).lower()
            if needle not in haystack:
                continue
        filtered.append(row)
    return {"items": filtered, "total": len(items)}


def extract_from_request(
    request: Request,
    *,
    files: list[UploadFile] | None = None,
    workbooks: list[UploadFile] | None = None,
    workflow_id: str = "",
    run_ids: list[str] | None = None,
) -> dict[str, Any]:
    docs: list[OfficeDocument] = []
    books: list[OfficeDocument] = []

    if run_ids:
        if not workflow_id.strip():
            raise WorkflowError("从历史期次提取时请指定报告项目", "workflow_required", 422)
        manager = request.app.state.research.report_workflows
        with manager.catalog._exclusive():
            for rid in run_ids[:6]:
                clean_rid = rid.strip()
                if not clean_rid:
                    continue
                row = manager.runtime._run(clean_rid)
                if row["workflow_id"] != workflow_id.strip():
                    raise WorkflowError("历史期次不属于所选报告项目", "run_not_found", 404)
                for art in row.get("artifacts", []):
                    name = art["name"]
                    ext = Path(name).suffix.lower()
                    if ext not in OFFICE or not art.get("valid", True):
                        continue
                    if row.get("execution_mode") == "external_harness":
                        art_path, _ = manager.harness.artifact_file(clean_rid, name)
                    else:
                        art_path = manager.service.store.file_path(row["session_id"], art["id"])
                    raw = art_path.read_bytes()
                    if len(raw) > MAX_ARTIFACT_BYTES:
                        continue
                    parsed = OfficeDocument(name, raw)
                    if ext == ".xlsx":
                        if not any(b.name == parsed.name for b in books) and len(books) < 3:
                            books.append(parsed)
                    elif len(docs) < 6:
                        docs.append(parsed)

    for upload in (files or [])[:6]:
        if not upload.filename:
            continue
        safe_name, ext = _safe_filename(upload.filename)
        if f".{ext}" not in {".docx", ".pptx"}:
            raise WorkflowError(
                "模板提取支持 Word (.docx) 或 PowerPoint (.pptx) 成稿",
                "unsupported_template_file",
                422,
            )
        raw = upload.file.read(MAX_ARTIFACT_BYTES + 1)
        if not raw or len(raw) > MAX_ARTIFACT_BYTES:
            raise WorkflowError("文件大小需在 1 字节至 32 MiB 之间", "artifact_too_large", 413)
        docs.append(OfficeDocument(safe_name, raw))

    for upload in (workbooks or [])[:3]:
        if not upload.filename:
            continue
        safe_name, ext = _safe_filename(upload.filename)
        if ext != "xlsx":
            raise WorkflowError("配套底稿必须为 Excel (.xlsx)", "invalid_workbook", 422)
        raw = upload.file.read(MAX_ARTIFACT_BYTES + 1)
        if not raw or len(raw) > MAX_ARTIFACT_BYTES:
            raise WorkflowError("底稿大小需在 1 字节至 32 MiB 之间", "artifact_too_large", 413)
        books.append(OfficeDocument(safe_name, raw))

    result = analyze_documents(docs, books)
    log.info(
        "smart_template_extracted",
        docs=len(docs),
        workbooks=len(books),
        sections=result["summary"]["sections"],
    )
    return result


def save_template(body: SaveSmartTemplateRequest, request: Request) -> dict[str, Any]:
    path = _templates_file(request)
    now = time.time()
    template_id = f"tpl-{uuid.uuid4().hex[:12]}"
    sections_dump = [sec.model_dump(mode="json") for sec in body.sections]
    for sec in sections_dump:
        sec["item_count"] = len(sec.get("items") or [])
    record = {
        "id": template_id,
        "name": body.name.strip(),
        "scope": body.scope,
        "scope_label": SCOPE_LABELS[body.scope],
        "summary": body.summary.strip()
        or f"包含 {len(sections_dump)} 个章节，覆盖 {'、'.join(DIMENSION_LABELS[d] for d in body.dimensions)}",
        "source_workflow": body.source_workflow,
        "source_files": list(body.source_files),
        "dimensions": list(dict.fromkeys(body.dimensions)),
        "sections": sections_dump,
        "rules": body.rules,
        "created_at": now,
        "updated_at": now,
    }
    with _TEMPLATE_LOCK:
        items = _load_index(path)
        items[template_id] = record
        _save_index(path, items)
    log.info("smart_template_saved", template_id=template_id, scope=body.scope)
    return record


def update_template(
    template_id: str, body: UpdateSmartTemplateRequest, request: Request
) -> dict[str, Any]:
    path = _templates_file(request)
    with _TEMPLATE_LOCK:
        items = _load_index(path)
        record = items.get(template_id)
        if not record:
            raise WorkflowError("智能模板不存在", "template_not_found", 404)
        if body.name is not None:
            record["name"] = body.name.strip()
        if body.scope is not None:
            record["scope"] = body.scope
            record["scope_label"] = SCOPE_LABELS[body.scope]
        if body.summary is not None:
            record["summary"] = body.summary.strip()
        if body.dimensions is not None:
            record["dimensions"] = list(dict.fromkeys(body.dimensions))
        if body.sections is not None:
            sections_dump = [sec.model_dump(mode="json") for sec in body.sections]
            for sec in sections_dump:
                sec["item_count"] = len(sec.get("items") or [])
            record["sections"] = sections_dump
        if body.rules is not None:
            record["rules"] = body.rules
        record["updated_at"] = time.time()
        _save_index(path, items)
    log.info("smart_template_updated", template_id=template_id)
    return record


def delete_template(template_id: str, request: Request) -> dict[str, Any]:
    path = _templates_file(request)
    with _TEMPLATE_LOCK:
        items = _load_index(path)
        if template_id not in items:
            raise WorkflowError("智能模板不存在", "template_not_found", 404)
        del items[template_id]
        _save_index(path, items)
    log.info("smart_template_deleted", template_id=template_id)
    return {"deleted": True, "id": template_id}


def apply_template(
    template_id: str, body: ApplySmartTemplateRequest, request: Request
) -> dict[str, Any]:
    path = _templates_file(request)
    with _TEMPLATE_LOCK:
        items = _load_index(path)
        primary = items.get(template_id)
        if not primary:
            raise WorkflowError("智能模板不存在", "template_not_found", 404)
        extras = []
        for extra_id in body.extra_template_ids:
            if extra_id == template_id:
                continue
            found = items.get(extra_id)
            if not found:
                raise WorkflowError("组合引用的模板不存在", "template_not_found", 404)
            extras.append(found)

    selected_ids = set(body.selected_section_ids)
    chosen_sections = [
        sec
        for sec in primary.get("sections") or []
        if not selected_ids or sec.get("id") in selected_ids
    ]
    for extra in extras:
        chosen_sections.extend(extra.get("sections") or [])

    lines: list[str] = []
    if "writing" in body.inherit_dimensions:
        tone = (primary.get("rules") or {}).get("writing", {}).get("tone_hint")
        if tone:
            lines.append(f"写作规范：{tone}")
    for sec in chosen_sections:
        level = min(3, max(1, int(sec.get("level") or 1)))
        lines.append(f"{'#' * level} {sec.get('title') or '未命名章节'}")
        sec_items = sec.get("items") or []
        if not sec_items:
            lines.append(f"请依据本期数据补充「{sec.get('title')}」正文。")
            continue
        for slot in sec_items:
            role = slot.get("role")
            if role == "fixed":
                lines.append(slot.get("sample") or "")
            elif role == "dynamic_numeric":
                # Keep readable template prose without blocking {{...}} braces on submission
                pattern = (
                    (slot.get("pattern") or slot.get("sample") or "")
                    .replace("{{", "[")
                    .replace("}}", "]")
                )
                lines.append(pattern)
            else:
                lines.append(
                    f"[待按本期数据重写 · {slot.get('depth', 'L3')}] {(slot.get('sample') or '')[:220]}"
                )

    combined_titles = [primary["name"], *[e["name"] for e in extras]]
    combined_content = "\n".join(line for line in lines if line.strip())
    if not combined_content.strip():
        combined_content = f"# {primary['name']}\n按模板生成本期初稿。"

    create_body = editor.CreateDraft(
        mode="template",
        workflow_id=body.workflow_id,
        title=body.title.strip() or primary["name"],
        period=body.period.strip(),
        prompt=body.prompt.strip(),
        audience=body.audience.strip(),
        template_id=template_id,
        template_title=" + ".join(combined_titles),
        template_content=combined_content[:32000],
    )
    created = editor.create_draft(create_body, request)

    # Enrich creation metadata with composed smart template provenance
    manager = request.app.state.research.report_workflows
    with manager.catalog._exclusive():
        row = manager.catalog.data["runs"].get(created["id"])
        if row and row.get("editor"):
            row["editor"].setdefault("creation", {})["smart_template"] = {
                "primary_id": template_id,
                "extra_ids": [e["id"] for e in extras],
                "dimensions": list(body.inherit_dimensions),
                "section_count": len(chosen_sections),
            }
            manager.catalog._save()
            created = editor._summary(row)

    log.info(
        "smart_template_applied",
        template_id=template_id,
        extras=len(extras),
        run_id=created["id"],
    )
    return created
