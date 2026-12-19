"""Phase 2C: Confirmed data bindings, cross-period intelligent update, and writing style rules."""

from __future__ import annotations

import json
import math
import re
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Literal

from fastapi import Request, UploadFile
from pydantic import BaseModel, ConfigDict, Field

from core.observability import get_logger

from . import editor, smart_templates
from .external_harness import MAX_ARTIFACT_BYTES, _atomic_write, _safe_filename
from .models import WorkflowError
from .office_edits import OfficeDocument

log = get_logger(__name__)

_STYLE_LOCK = threading.RLock()

# Directional Chinese financial expression pairs for sign-flip impact detection
DIRECTION_PAIRS: tuple[tuple[str, str], ...] = (
    ("净流入", "净流出"),
    ("流入", "流出"),
    ("大幅上涨", "大幅下跌"),
    ("上涨", "下跌"),
    ("收涨", "收跌"),
    ("上升", "下降"),
    ("正增长", "负增长"),
    ("增长", "回落"),
    ("走强", "走弱"),
    ("领涨", "领跌"),
    ("扩大", "收窄"),
    ("吸金", "失血"),
    ("净申购", "净赎回"),
    ("净买入", "净卖出"),
    ("增加", "减少"),
)

_NUM_TOKEN_RE = re.compile(
    r"(?P<sign>[+＋﹢−－﹣-])?\s*(?P<num>\d+(?:[,，]\d{3})*(?:[.．]\d+)?)"
    r"(?P<gap>\s*)(?P<unit>[%％]|亿元|万元|万亿|个百分点|bp|BP)?"
)


class BindingDecision(BaseModel):
    model_config = ConfigDict(extra="forbid")

    target_kind: Literal["slot", "chart", "image"] = "slot"
    target_id: str = Field(min_length=1, max_length=160)
    action: Literal["confirm", "keep_image", "clear"] = "confirm"
    binding_kind: Literal["excel_cell", "excel_chart", "rwb_api", "analysis"] = "excel_cell"
    workbook: str = Field(default="", max_length=200)
    sheet: str = Field(default="", max_length=120)
    coord: str = Field(default="", max_length=80)
    formula: str | None = Field(default=None, max_length=400)
    matched_token: str = Field(default="", max_length=80)
    metric_label: str = Field(default="", max_length=120)
    note: str = Field(default="", max_length=500)


class ConfirmBindingsRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    decisions: list[BindingDecision] = Field(min_length=1, max_length=200)


class ApplyUpdateItemRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    revision: str = Field(min_length=8, max_length=128)
    item_ids: list[str] = Field(min_length=1, max_length=100)
    action: Literal["accept", "dismiss"] = "accept"
    override_value: str | None = Field(default=None, max_length=24000)


class StyleRuleCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: Literal["create", "propose_from_diff"] = "create"
    title: str = Field(default="", max_length=160)
    category: Literal["writing", "structure", "data", "visual", "analysis"] = "writing"
    audience: str = Field(default="", max_length=120)
    section_scope: str = Field(default="全部章节", max_length=120)
    rule_text: str = Field(default="", max_length=2000)
    source_kind: Literal["manual_edit", "exemplar", "custom"] = "custom"
    status: Literal["proposed", "confirmed"] = "confirmed"
    before_text: str = Field(default="", max_length=12000)
    after_text: str = Field(default="", max_length=12000)
    template_ids: list[str] = Field(default_factory=list, max_length=20)
    workflow_ids: list[str] = Field(default_factory=list, max_length=20)


class StyleRuleUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, min_length=1, max_length=160)
    category: Literal["writing", "structure", "data", "visual", "analysis"] | None = None
    audience: str | None = Field(default=None, max_length=120)
    section_scope: str | None = Field(default=None, max_length=120)
    rule_text: str | None = Field(default=None, min_length=1, max_length=2000)
    status: Literal["proposed", "confirmed", "archived"] | None = None
    template_ids: list[str] | None = Field(default=None, max_length=20)
    workflow_ids: list[str] | None = Field(default=None, max_length=20)


def _style_rules_file(request: Request) -> Path:
    root = request.app.state.research.store.root / "report-templates"
    root.mkdir(parents=True, exist_ok=True, mode=0o700)
    return root / "style-rules.json"


def _load_style_index(path: Path) -> dict[str, dict[str, Any]]:
    if not path.exists():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        if isinstance(data, dict) and isinstance(data.get("items"), dict):
            return dict(data["items"])
    except (OSError, json.JSONDecodeError, TypeError) as exc:
        log.warning("report_style_rules_index_invalid", error_type=type(exc).__name__)
    return {}


def _save_style_index(path: Path, items: dict[str, dict[str, Any]]) -> None:
    payload = json.dumps({"schema_version": 1, "items": items}, ensure_ascii=False, indent=2)
    _atomic_write(path, payload.encode("utf-8"))


def _parse_float(raw: str) -> float | None:
    cleaned = (
        raw.strip()
        .replace(",", "")
        .replace("，", "")
        .replace("−", "-")
        .replace("－", "-")
        .replace("﹣", "-")
        .replace("＋", "+")
        .replace("﹢", "+")
        .replace("．", ".")
        .replace("%", "")
        .replace("％", "")
    )
    cleaned = re.sub(r"(?:亿元|万元|万亿|个百分点|bp|BP)$", "", cleaned).strip()
    if not cleaned:
        return None
    try:
        val = float(cleaned)
        return val if math.isfinite(val) else None
    except ValueError:
        return None


def _format_like_token(old_token: str, new_val: float) -> str:
    match = _NUM_TOKEN_RE.fullmatch(old_token.strip())
    gap = match.group("gap") if match else ""
    unit = match.group("unit") if match else ""
    had_plus = bool(match and match.group("sign") in {"+", "＋", "﹢"})
    num_part = match.group("num") if match else ""
    decimals = 0
    if "." in num_part:
        decimals = len(num_part.split(".", 1)[1])
    elif "．" in num_part:
        decimals = len(num_part.split("．", 1)[1])
    elif abs(new_val - round(new_val)) > 1e-6:
        decimals = 2

    # If the original token used % and Excel stores ratio (e.g. 0.0235 vs 2.35%), normalize magnitude
    display_val = new_val
    old_val = _parse_float(old_token)
    if (
        unit in {"%", "％"}
        and old_val is not None
        and abs(old_val) >= 0.5
        and 0 < abs(new_val) <= 0.5
        and abs(new_val * 100 - old_val) < abs(new_val - old_val)
    ):
        display_val = new_val * 100.0

    # If original sentence has directional wording like "净流入 12.5 亿元", keep magnitude positive when paired
    formatted_num = f"{display_val:.{decimals}f}"
    if had_plus and display_val > 0 and not formatted_num.startswith("+"):
        formatted_num = "+" + formatted_num
    return f"{formatted_num}{gap if unit else ''}{unit or ''}"


def _flip_direction_terms(text: str, *, to_negative: bool) -> tuple[str, list[str]]:
    updated = text
    flipped_terms: list[str] = []
    for pos, neg in DIRECTION_PAIRS:
        src, dst = (pos, neg) if to_negative else (neg, pos)
        if src in updated:
            updated = updated.replace(src, dst)
            flipped_terms.append(f"{src}→{dst}")
    return updated, flipped_terms


def _recompute_binding_counts(record: dict[str, Any]) -> dict[str, int]:
    counts: dict[str, int] = {
        "auto_bound": 0,
        "confirmed": 0,
        "suggested": 0,
        "ambiguous": 0,
        "image_unlinked": 0,
        "keep_image": 0,
    }
    for sec in record.get("sections") or []:
        for slot in sec.get("items") or []:
            st = str(slot.get("binding_status") or "none")
            if st in counts:
                counts[st] += 1
    data_rules = record.setdefault("rules", {}).setdefault("data", {})
    for ch in data_rules.get("charts") or []:
        st = str(ch.get("binding_status") or "none")
        if st in counts:
            counts[st] += 1
    for img in data_rules.get("image_charts") or []:
        decision = str(img.get("decision") or "keep_image")
        st = str(img.get("binding_status") or "image_unlinked")
        if st == "confirmed":
            counts["confirmed"] += 1
        elif decision == "keep_image":
            counts["keep_image"] += 1
            counts["image_unlinked"] += 1
        else:
            counts["image_unlinked"] += 1
    data_rules["binding_counts"] = counts
    return counts


def confirm_bindings(
    template_id: str, body: ConfirmBindingsRequest, request: Request
) -> dict[str, Any]:
    path = smart_templates._templates_file(request)
    now = time.time()
    updated_targets: list[str] = []

    with smart_templates._TEMPLATE_LOCK:
        items = smart_templates._load_index(path)
        record = items.get(template_id)
        if not record:
            raise WorkflowError("智能模板不存在", "template_not_found", 404)

        slot_map: dict[str, dict[str, Any]] = {}
        for sec in record.get("sections") or []:
            for slot in sec.get("items") or []:
                slot_map[str(slot.get("id") or "")] = slot

        data_rules = record.setdefault("rules", {}).setdefault("data", {})
        chart_list = data_rules.setdefault("charts", [])
        image_list = data_rules.setdefault("image_charts", [])

        for dec in body.decisions:
            if dec.target_kind == "slot":
                slot = slot_map.get(dec.target_id)
                if not slot:
                    raise WorkflowError(
                        f"未找到模板槽位 {dec.target_id}", "binding_target_not_found", 404
                    )
                if dec.action == "clear":
                    slot["confirmed_binding"] = None
                    slot["binding_status"] = "suggested" if slot.get("candidates") else "none"
                else:
                    if dec.binding_kind in {"excel_cell", "excel_chart"} and (
                        not dec.sheet.strip() or not dec.coord.strip()
                    ):
                        raise WorkflowError(
                            "确认 Excel 绑定时必须填写工作表与单元格/区域坐标",
                            "invalid_binding_coord",
                            422,
                        )
                    slot["confirmed_binding"] = {
                        "kind": dec.binding_kind,
                        "workbook": dec.workbook.strip(),
                        "sheet": dec.sheet.strip(),
                        "coord": dec.coord.strip().upper(),
                        "formula": dec.formula,
                        "matched_token": dec.matched_token.strip(),
                        "metric_label": dec.metric_label.strip() or slot.get("label") or "",
                        "note": dec.note.strip(),
                        "confirmed_at": now,
                    }
                    slot["binding_status"] = "confirmed"
                updated_targets.append(dec.target_id)
            elif dec.target_kind == "chart":
                matched_chart = next(
                    (c for c in chart_list if str(c.get("chart") or "") == dec.target_id),
                    None,
                )
                if not matched_chart:
                    raise WorkflowError(
                        f"未找到模板图表 {dec.target_id}", "binding_target_not_found", 404
                    )
                if dec.action == "clear":
                    matched_chart["confirmed_binding"] = None
                    matched_chart["binding_status"] = (
                        "auto_bound" if matched_chart.get("external_book") else "ambiguous"
                    )
                else:
                    matched_chart["confirmed_binding"] = {
                        "kind": dec.binding_kind,
                        "workbook": dec.workbook.strip(),
                        "sheet": dec.sheet.strip(),
                        "coord": dec.coord.strip().upper(),
                        "formula": dec.formula,
                        "metric_label": dec.metric_label.strip() or dec.target_id,
                        "note": dec.note.strip(),
                        "confirmed_at": now,
                    }
                    matched_chart["binding_status"] = "confirmed"
                updated_targets.append(dec.target_id)
            else:
                matched_img = next(
                    (img for img in image_list if str(img.get("id") or "") == dec.target_id),
                    None,
                )
                if not matched_img:
                    raise WorkflowError(
                        f"未找到图片图表对象 {dec.target_id}", "binding_target_not_found", 404
                    )
                if dec.action == "keep_image" or dec.action == "clear":
                    matched_img["decision"] = "keep_image"
                    matched_img["binding_status"] = "image_unlinked"
                    matched_img["confirmed_binding"] = None
                    matched_img["note"] = dec.note.strip() or "已确认保留原图待关联"
                else:
                    if not dec.sheet.strip() or not dec.coord.strip():
                        raise WorkflowError(
                            "确认图片图表重建绑定时需指定工作表与数据区域",
                            "invalid_binding_coord",
                            422,
                        )
                    matched_img["decision"] = "reconstruct_bound"
                    matched_img["binding_status"] = "confirmed"
                    matched_img["confirmed_binding"] = {
                        "kind": "excel_chart",
                        "workbook": dec.workbook.strip(),
                        "sheet": dec.sheet.strip(),
                        "coord": dec.coord.strip().upper(),
                        "metric_label": dec.metric_label.strip()
                        or matched_img.get("filename")
                        or "",
                        "note": dec.note.strip(),
                        "confirmed_at": now,
                    }
                updated_targets.append(dec.target_id)

        counts = _recompute_binding_counts(record)
        record["updated_at"] = now
        smart_templates._save_index(path, items)

    log.info(
        "smart_template_bindings_confirmed",
        template_id=template_id,
        updated=len(updated_targets),
        confirmed=counts["confirmed"],
    )
    return record


def _lookup_workbook_cell(
    books: list[OfficeDocument],
    workbook_name: str,
    sheet: str,
    coord: str,
) -> tuple[str, str, str | None] | None:
    target_coord = coord.strip().upper()
    target_sheet = sheet.strip()
    ordered = sorted(
        books,
        key=lambda b: 0 if (workbook_name and b.name.casefold() == workbook_name.casefold()) else 1,
    )
    for book in ordered:
        cell_key = book.cells.get((target_sheet, target_coord))
        if not cell_key:
            for (sh, co), key in book.cells.items():
                if sh.casefold() == target_sheet.casefold() and co.upper() == target_coord:
                    cell_key = key
                    break
        if cell_key and cell_key in book.items:
            cell = book.items[cell_key]
            return book.name, str(cell.get("value") or ""), cell.get("formula")
    return None


def _match_paragraph_for_slot(
    doc: OfficeDocument, slot: dict[str, Any], matched_token: str
) -> tuple[str, dict[str, Any]] | None:
    sample = str(slot.get("sample") or "").strip()
    section = str(slot.get("section") or "").strip()
    best_key = ""
    best_score = 0.0
    for key, item in doc.items.items():
        if item.get("kind") != "text":
            continue
        text = str(item.get("value") or "").strip()
        if not text:
            continue
        if sample and text == sample:
            return key, item
        score = 0.0
        if matched_token and matched_token in text:
            score += 0.45
        if sample:
            prefix = sample[:30]
            if prefix and prefix in text:
                score += 0.4
            elif section and section in str(item.get("group") or ""):
                score += 0.25
        if score > best_score:
            best_score = score
            best_key = key
    if best_key and best_score >= 0.45:
        return best_key, doc.items[best_key]
    return None


def _replace_number_in_sentence(
    text: str, old_token: str, new_val: float, *, sign_flipped: bool
) -> tuple[str, str]:
    # When directional wording flips (e.g. "净流入 12.5亿元" -> "净流出 4.2亿元"), keep unsigned magnitude
    effective_val = (
        abs(new_val)
        if sign_flipped and any(p in text or n in text for p, n in DIRECTION_PAIRS)
        else new_val
    )
    replacement = _format_like_token(old_token, effective_val)
    if old_token and old_token in text:
        return text.replace(old_token, replacement, 1), replacement
    # Fallback: replace first numeric token in sentence
    m = _NUM_TOKEN_RE.search(text)
    if m:
        replacement = _format_like_token(m.group(0), effective_val)
        return text[: m.start()] + replacement + text[m.end() :], replacement
    return text, replacement


def _extract_anchor_keywords(section: str, label: str, metric_label: str) -> list[str]:
    raw = f"{section} {label} {metric_label}"
    stop = {
        "段落",
        "正文",
        "核心",
        "指标",
        "本周",
        "上周",
        "数据",
        "点评",
        "分析",
        "图表",
        "概览",
        "情况",
        "变化",
    }
    results: list[str] = []
    # Extract ASCII/code tokens like ETF, A股, 300
    for code in re.findall(r"[A-Za-z][A-Za-z0-9]{1,8}|[0-9]{3,6}", raw):
        if code not in results:
            results.append(code)
    # Extract Chinese phrases and 2-char bigrams for robust Chinese heading matching
    for chunk in re.findall(r"[\u4e00-\u9fff]{2,12}", raw):
        if chunk not in stop and chunk not in results:
            results.append(chunk)
        if len(chunk) > 3:
            for idx in range(0, len(chunk) - 1, 2):
                gram = chunk[idx : idx + 2]
                if len(gram) == 2 and gram not in stop and gram not in results:
                    results.append(gram)
    return results[:12]


def _propose_rules_from_diff(
    before_text: str, after_text: str, section_scope: str
) -> dict[str, str]:
    before = before_text.strip()
    after = after_text.strip()
    if not before or not after or before == after:
        raise WorkflowError("修改前后内容相同或为空，无法提炼规则", "empty_diff", 422)

    hints: list[str] = []
    if len(after) <= max(10, int(len(before) * 0.78)):
        pct = round((1 - len(after) / max(1, len(before))) * 100)
        hints.append(f"表述压缩约 {pct}%，优先保留核心结论与关键数字，删去冗余铺垫")
    elif len(after) >= int(len(before) * 1.25):
        hints.append("适当展开分项归因与上下文解释，补充驱动依据")

    generic_openers = (
        "总体来看",
        "整体来看",
        "综合来看",
        "近期市场",
        "本周市场整体",
        "从宏观背景看",
    )
    removed_openers = [g for g in generic_openers if g in before and g not in after]
    if removed_openers:
        hints.append(
            f"避免以「{'/'.join(removed_openers)}」等通用背景套话开篇，直接切入本期核心变化"
        )

    before_first_num = _NUM_TOKEN_RE.search(before[:30])
    after_first_num = _NUM_TOKEN_RE.search(after[:30])
    if after_first_num and not before_first_num:
        hints.append("开篇优先给出核心量化指标与变动幅度，再展开原因解读")

    if any(k in after and k not in before for k in ("环比", "同比", "较上周", "较上期", "基准")):
        hints.append("描述指标变化时同步给出环比/同比或比较基准")

    if any(k in after and k not in before for k in ("风险", "不确定性", "警惕", "关注")):
        hints.append("段末补充对应的风险提示或后续观察指标")

    if not hints:
        hints.append(
            f"参考人工修订后的措辞与口径偏好，保持「{section_scope or '对应章节'}」行文风格一致"
        )

    title = (
        f"{section_scope}写作偏好建议"
        if section_scope and section_scope != "全部章节"
        else "人工修改提炼的写作偏好"
    )
    return {"title": title, "rule_text": "；".join(hints) + "。"}


def list_style_rules(
    request: Request,
    *,
    status: str | None = None,
    category: str | None = None,
    workflow_id: str | None = None,
    template_id: str | None = None,
) -> dict[str, Any]:
    path = _style_rules_file(request)
    with _STYLE_LOCK:
        items = list(_load_style_index(path).values())
    items.sort(key=lambda r: r.get("updated_at", 0), reverse=True)
    filtered = []
    for row in items:
        if status and status != "all" and row.get("status") != status:
            continue
        if category and category != "all" and row.get("category") != category:
            continue
        if workflow_id:
            wfs = row.get("workflow_ids") or []
            if wfs and workflow_id not in wfs:
                continue
        if template_id:
            tpls = row.get("template_ids") or []
            if tpls and template_id not in tpls:
                continue
        filtered.append(row)
    return {
        "items": filtered,
        "total": len(items),
        "confirmed_count": sum(1 for r in items if r.get("status") == "confirmed"),
        "proposed_count": sum(1 for r in items if r.get("status") == "proposed"),
    }


def active_rules_for_context(
    request: Request,
    *,
    workflow_id: str | None = None,
    template_id: str | None = None,
    rule_ids: list[str] | None = None,
) -> list[dict[str, Any]]:
    path = _style_rules_file(request)
    with _STYLE_LOCK:
        items = list(_load_style_index(path).values())
    explicit = set(rule_ids or [])
    active = []
    for row in items:
        if row.get("status") != "confirmed":
            continue
        if explicit and row.get("id") not in explicit:
            continue
        wfs = row.get("workflow_ids") or []
        tpls = row.get("template_ids") or []
        if not explicit:
            wf_ok = not wfs or (workflow_id and workflow_id in wfs)
            tpl_ok = not tpls or (template_id and template_id in tpls)
            if not (wf_ok and tpl_ok):
                continue
        active.append(
            {
                "id": row["id"],
                "title": row["title"],
                "category": row["category"],
                "audience": row.get("audience") or "",
                "section_scope": row.get("section_scope") or "全部章节",
                "rule_text": row["rule_text"],
            }
        )
    return active[:20]


def create_style_rule(body: StyleRuleCreateRequest, request: Request) -> dict[str, Any]:
    path = _style_rules_file(request)
    now = time.time()
    rule_id = f"rule-{uuid.uuid4().hex[:12]}"

    if body.mode == "propose_from_diff":
        proposed = _propose_rules_from_diff(body.before_text, body.after_text, body.section_scope)
        title = body.title.strip() or proposed["title"]
        rule_text = body.rule_text.strip() or proposed["rule_text"]
        # Design item 9: inferred rules must remain proposed until explicitly confirmed by user
        status: Literal["proposed", "confirmed"] = "proposed"
        source_kind: Literal["manual_edit", "exemplar", "custom"] = "manual_edit"
        source_diff: dict[str, str] | None = {
            "before": body.before_text.strip()[:2000],
            "after": body.after_text.strip()[:2000],
        }
    else:
        title = body.title.strip()
        rule_text = body.rule_text.strip()
        if not title or not rule_text:
            raise WorkflowError("请填写规则名称和具体规则说明", "style_rule_required", 422)
        status = body.status
        source_kind = body.source_kind
        source_diff = (
            {
                "before": body.before_text.strip()[:2000],
                "after": body.after_text.strip()[:2000],
            }
            if body.before_text.strip() and body.after_text.strip()
            else None
        )

    record = {
        "id": rule_id,
        "title": title,
        "category": body.category,
        "audience": body.audience.strip(),
        "section_scope": body.section_scope.strip() or "全部章节",
        "rule_text": rule_text,
        "source_kind": source_kind,
        "source_diff": source_diff,
        "status": status,
        "template_ids": list(dict.fromkeys(body.template_ids)),
        "workflow_ids": list(dict.fromkeys(body.workflow_ids)),
        "created_at": now,
        "updated_at": now,
        "confirmed_at": now if status == "confirmed" else None,
    }
    with _STYLE_LOCK:
        items = _load_style_index(path)
        items[rule_id] = record
        _save_style_index(path, items)
    log.info("report_style_rule_created", rule_id=rule_id, mode=body.mode, status=status)
    return record


def update_style_rule(
    rule_id: str, body: StyleRuleUpdateRequest, request: Request
) -> dict[str, Any]:
    path = _style_rules_file(request)
    now = time.time()
    with _STYLE_LOCK:
        items = _load_style_index(path)
        record = items.get(rule_id)
        if not record:
            raise WorkflowError("写作风格或长期规则不存在", "style_rule_not_found", 404)
        if body.title is not None:
            record["title"] = body.title.strip()
        if body.category is not None:
            record["category"] = body.category
        if body.audience is not None:
            record["audience"] = body.audience.strip()
        if body.section_scope is not None:
            record["section_scope"] = body.section_scope.strip() or "全部章节"
        if body.rule_text is not None:
            record["rule_text"] = body.rule_text.strip()
        if body.status is not None:
            record["status"] = body.status
            if body.status == "confirmed":
                record["confirmed_at"] = now
        if body.template_ids is not None:
            record["template_ids"] = list(dict.fromkeys(body.template_ids))
        if body.workflow_ids is not None:
            record["workflow_ids"] = list(dict.fromkeys(body.workflow_ids))
        record["updated_at"] = now
        _save_style_index(path, items)
    log.info("report_style_rule_updated", rule_id=rule_id, status=record["status"])
    return record


def delete_style_rule(rule_id: str, request: Request) -> dict[str, Any]:
    path = _style_rules_file(request)
    with _STYLE_LOCK:
        items = _load_style_index(path)
        if rule_id not in items:
            raise WorkflowError("写作风格或长期规则不存在", "style_rule_not_found", 404)
        del items[rule_id]
        _save_style_index(path, items)
    log.info("report_style_rule_deleted", rule_id=rule_id)
    return {"deleted": True, "id": rule_id}


def run_smart_update(
    template_id: str,
    request: Request,
    *,
    period: str,
    title: str = "",
    workflow_id: str = "",
    source_run_id: str = "",
    update_mode: str = "classified_default",
    style_rule_ids: list[str] | None = None,
    source_doc: UploadFile | None = None,
    workbooks: list[UploadFile] | None = None,
) -> dict[str, Any]:
    clean_period = period.strip()
    if not clean_period or len(clean_period) > 80:
        raise WorkflowError("请输入 1 至 80 字的新报告期", "invalid_period", 422)
    if update_mode not in {"confirm_each", "classified_default", "auto"}:
        raise WorkflowError("不支持的更新权限模式", "invalid_update_mode", 422)

    tpl_path = smart_templates._templates_file(request)
    with smart_templates._TEMPLATE_LOCK:
        tpl_index = smart_templates._load_index(tpl_path)
        template = tpl_index.get(template_id)
        if not template:
            raise WorkflowError("智能模板不存在", "template_not_found", 404)

    # Read uploaded new-period workbooks
    parsed_books: list[OfficeDocument] = []
    book_files: dict[str, bytes] = {}
    for upload in (workbooks or [])[:3]:
        if not upload.filename:
            continue
        safe_name, ext = _safe_filename(upload.filename)
        if ext != "xlsx":
            raise WorkflowError("跨期更新底稿必须为 Excel (.xlsx)", "invalid_workbook", 422)
        raw = upload.file.read(MAX_ARTIFACT_BYTES + 1)
        if not raw or len(raw) > MAX_ARTIFACT_BYTES:
            raise WorkflowError("底稿大小需在 1 字节至 32 MiB 之间", "artifact_too_large", 413)
        parsed_books.append(OfficeDocument(safe_name, raw))
        book_files[safe_name] = raw

    if not parsed_books:
        raise WorkflowError("请至少上传 1 份本期 Excel (.xlsx) 底稿", "workbook_required", 422)

    # Resolve base document bytes (preserve original formatting, charts, images when given)
    manager = request.app.state.research.report_workflows
    base_name = "report.docx"
    base_bytes: bytes | None = None
    target_wf = workflow_id.strip() or str(template.get("source_workflow") or "")

    if source_doc and source_doc.filename:
        safe_doc_name, doc_ext = _safe_filename(source_doc.filename)
        if doc_ext != "docx":
            raise WorkflowError("上期基准成稿目前支持 Word (.docx)", "unsupported_report_file", 422)
        raw_doc = source_doc.file.read(MAX_ARTIFACT_BYTES + 1)
        if not raw_doc or len(raw_doc) > MAX_ARTIFACT_BYTES:
            raise WorkflowError("成稿大小需在 1 字节至 32 MiB 之间", "artifact_too_large", 413)
        base_name = safe_doc_name
        base_bytes = raw_doc
    elif source_run_id.strip():
        with manager.catalog._exclusive():
            src_row = manager.runtime._run(source_run_id.strip())
            if not target_wf:
                target_wf = src_row["workflow_id"]
            for art in src_row.get("artifacts", []):
                if art["name"].lower().endswith(".docx") and art.get("valid", True):
                    if src_row.get("execution_mode") == "external_harness":
                        art_path, _ = manager.harness.artifact_file(src_row["id"], art["name"])
                    else:
                        art_path = manager.service.store.file_path(src_row["session_id"], art["id"])
                    base_name = art["name"]
                    base_bytes = art_path.read_bytes()
                    break
        if base_bytes is None:
            raise WorkflowError("所选上期运行中未找到可用的 .docx 成稿", "source_doc_missing", 404)

    if base_bytes is None:
        # Synthesize clean starter .docx from smart template sections
        apply_req = smart_templates.ApplySmartTemplateRequest(
            period=clean_period,
            title=title.strip() or template["name"],
            workflow_id=target_wf or None,
        )
        lines = []
        for sec in template.get("sections") or []:
            lines.append(f"# {sec.get('title') or '正文'}")
            for slot in sec.get("items") or []:
                lines.append(str(slot.get("sample") or ""))
        base_bytes = editor._build_docx_bytes(
            title=apply_req.title or template["name"],
            period=clean_period,
            mode="template",
            prompt="",
            audience="",
            delivery_note="",
            sections=[],
            template_title=template["name"],
            template_content="\n".join(lines)[:32000],
            research_items=[],
        )

    doc = OfficeDocument(base_name, base_bytes)
    original_media_hashes = {
        k: editor._digest(v) for k, v in doc.parts.items() if k.startswith("word/media/")
    }

    # 1. Refresh native charts against matching uploaded workbooks (keeps native XML editable)
    updated_charts: list[dict[str, Any]] = []
    if doc.chart_books:
        expected_books = {b.casefold() for b in doc.chart_books.values() if b}
        for book in parsed_books:
            if not expected_books or book.name.casefold() in expected_books:
                try:
                    stats = doc.refresh(book)
                    updated_charts.append(
                        {
                            "workbook": book.name,
                            "matched": stats["matched"],
                            "missing": stats["missing"],
                            "editable_preserved": True,
                        }
                    )
                except WorkflowError as exc:
                    updated_charts.append(
                        {
                            "workbook": book.name,
                            "matched": 0,
                            "missing": 0,
                            "note": exc.message,
                            "editable_preserved": True,
                        }
                    )

    # 2. Check confirmed slot bindings -> detect number changes & sign flips
    updated_numbers: list[dict[str, Any]] = []
    sign_flips: list[dict[str, Any]] = []
    impact_items: list[dict[str, Any]] = []
    seen_impact_keys: set[str] = set()
    auto_applied_objects: set[str] = set()

    for sec in template.get("sections") or []:
        sec_title = str(sec.get("title") or "正文")
        for slot in sec.get("items") or []:
            binding = slot.get("confirmed_binding")
            if not binding and slot.get("binding_status") == "auto_bound":
                cands = slot.get("candidates") or []
                if cands:
                    binding = cands[0]
            if not binding:
                continue
            sheet = str(binding.get("sheet") or "")
            coord = str(binding.get("coord") or "")
            wb_name = str(binding.get("workbook") or "")
            if not sheet or not coord:
                continue
            found = _lookup_workbook_cell(parsed_books, wb_name, sheet, coord)
            if not found:
                continue
            matched_wb, new_raw, new_formula = found
            new_val = _parse_float(new_raw)
            if new_val is None:
                continue

            old_token = str(binding.get("matched_token") or "")
            if not old_token:
                cands = slot.get("candidates") or []
                if cands:
                    old_token = str(cands[0].get("matched_token") or cands[0].get("value") or "")
            old_val = _parse_float(old_token)
            if old_val is None:
                m = _NUM_TOKEN_RE.search(str(slot.get("sample") or ""))
                if m:
                    old_token = m.group(0)
                    old_val = _parse_float(old_token)

            matched_para = _match_paragraph_for_slot(doc, slot, old_token)
            if not matched_para:
                continue
            obj_id, item = matched_para
            orig_text = str(item.get("value") or "")

            # Determine sign flip considering explicit negative sign OR Chinese negative directional term
            had_neg_term = any(neg in orig_text for _, neg in DIRECTION_PAIRS)
            effective_old = (
                -abs(old_val) if (old_val is not None and old_val > 0 and had_neg_term) else old_val
            )
            sign_flipped = bool(
                effective_old is not None
                and effective_old != 0
                and new_val != 0
                and (effective_old > 0) != (new_val > 0)
            )

            next_text, formatted_new = _replace_number_in_sentence(
                orig_text, old_token, new_val, sign_flipped=sign_flipped
            )
            flipped_terms: list[str] = []
            if sign_flipped:
                next_text, flipped_terms = _flip_direction_terms(
                    next_text, to_negative=(new_val < 0)
                )

            metric_label = str(binding.get("metric_label") or slot.get("label") or sec_title)
            entry = {
                "slot_id": slot.get("id"),
                "object_id": obj_id,
                "section": sec_title,
                "metric_label": metric_label,
                "workbook": matched_wb,
                "sheet": sheet,
                "coord": coord,
                "formula": new_formula,
                "old_value": old_token,
                "new_value": formatted_new,
                "raw_new_value": new_raw,
                "sign_flipped": sign_flipped,
                "flipped_terms": flipped_terms,
            }
            updated_numbers.append(entry)

            # Apply according to update_mode (Design Item 8)
            should_apply = (update_mode == "auto") or (
                update_mode == "classified_default" and not sign_flipped
            )
            status_val: Literal["applied", "pending"] = "pending"
            if should_apply and next_text != orig_text:
                doc.change(obj_id, next_text)
                auto_applied_objects.add(obj_id)
                status_val = "applied"

            reason = (
                f"关联指标「{metric_label}」（{matched_wb} · {sheet}!{coord}）由"
                f"{'正转负' if new_val < 0 else '负转正'}（{old_token or effective_old} → {new_raw}），"
                f"方向表述需同步调整（{'、'.join(flipped_terms) or '请核对方向措辞'}）"
                if sign_flipped
                else f"按已确认绑定 {matched_wb} · {sheet}!{coord} 更新数值（{old_token} → {formatted_new}）"
            )
            impact_id = f"imp-{uuid.uuid4().hex[:8]}"
            impact_items.append(
                {
                    "id": impact_id,
                    "object_id": obj_id,
                    "section": sec_title,
                    "kind": "paragraph",
                    "metric_label": metric_label,
                    "original": orig_text,
                    "suggested": next_text,
                    "reason": reason,
                    "sign_flipped": sign_flipped,
                    "status": status_val,
                }
            )
            seen_impact_keys.add(obj_id)

            if sign_flipped:
                sign_flips.append(entry)
                # Scan whole document (titles, headings, other paragraphs, chart titles) for affected directional wording
                keywords = _extract_anchor_keywords(
                    sec_title, str(slot.get("label") or ""), metric_label
                )
                active_section = "正文"
                for other_id, other_item in doc.items.items():
                    if other_item.get("kind") != "text":
                        continue
                    other_text = str(other_item.get("value") or "")
                    stripped = other_text.strip()
                    if not stripped:
                        continue
                    if smart_templates._SECTION_PREFIX_RE.match(stripped) and len(stripped) <= 60:
                        active_section = (
                            re.sub(smart_templates._SECTION_PREFIX_RE, "", stripped).strip()
                            or stripped
                        )
                    if other_id in seen_impact_keys:
                        continue
                    has_dir = any(
                        (pos if new_val < 0 else neg) in other_text for pos, neg in DIRECTION_PAIRS
                    )
                    if not has_dir:
                        continue
                    item_group = str(other_item.get("group") or "")
                    same_section = (
                        sec_title in item_group
                        or sec_title in active_section
                        or active_section in sec_title
                        or sec_title in other_text
                    )
                    keyword_hit = any(kw in other_text for kw in keywords)
                    is_chart_text = other_item.get("label") == "图表文字"
                    if not (same_section or keyword_hit or is_chart_text):
                        continue
                    alt_text, alt_terms = _flip_direction_terms(
                        other_text, to_negative=(new_val < 0)
                    )
                    if alt_text == other_text:
                        continue
                    item_kind = (
                        "chart_title"
                        if is_chart_text
                        else ("heading" if len(stripped) <= 45 else "paragraph")
                    )
                    cascade_status: Literal["applied", "pending"] = "pending"
                    if update_mode == "auto":
                        doc.change(other_id, alt_text)
                        auto_applied_objects.add(other_id)
                        cascade_status = "applied"
                    impact_items.append(
                        {
                            "id": f"imp-{uuid.uuid4().hex[:8]}",
                            "object_id": other_id,
                            "section": (
                                active_section
                                if active_section != "正文"
                                else (item_group or sec_title)
                            ),
                            "kind": item_kind,
                            "metric_label": metric_label,
                            "original": other_text,
                            "suggested": alt_text,
                            "reason": (
                                f"受「{metric_label}」正负反转影响，定位到受影响"
                                f"{'图表标题' if item_kind == 'chart_title' else ('标题' if item_kind == 'heading' else '正文')}："
                                f"{'、'.join(alt_terms)}"
                            ),
                            "sign_flipped": True,
                            "status": cascade_status,
                        }
                    )
                    seen_impact_keys.add(other_id)

    # 3. Verify unconfirmed image charts kept byte-identical
    preserved_images: list[dict[str, Any]] = []
    for img in (template.get("rules") or {}).get("data", {}).get("image_charts") or []:
        if img.get("binding_status") != "confirmed":
            mp = str(img.get("media_path") or "")
            preserved_images.append(
                {
                    "id": img.get("id"),
                    "filename": img.get("filename"),
                    "media_path": mp,
                    "preserved": (
                        mp not in original_media_hashes
                        or editor._digest(doc.parts.get(mp, b"")) == original_media_hashes[mp]
                    ),
                    "note": "未确认重建来源，已完整保留原图",
                }
            )

    rendered_bytes = doc.render()
    applied_rules = active_rules_for_context(
        request,
        workflow_id=target_wf or None,
        template_id=template_id,
        rule_ids=style_rule_ids,
    )

    # Persist as a real editable report run with uploaded workbooks & smart_update audit record
    with manager.catalog._exclusive():
        resolved_wf = editor._ensure_project(
            manager,
            workflow_id=target_wf or None,
            title=title.strip() or template["name"],
            delivery_formats=["docx"],
            instructions=f"智能更新自模板「{template['name']}」",
        )
        run_files: dict[str, bytes] = {base_name: rendered_bytes}
        for wb_fname, wb_raw in book_files.items():
            run_files[wb_fname] = wb_raw

        creation_meta: dict[str, Any] = {
            "mode": "template",
            "template_id": template_id,
            "template_title": template["name"],
            "source_run_id": source_run_id.strip() or None,
            "update_mode": update_mode,
        }
        created = editor._create_editor_run(
            manager,
            workflow_id=resolved_wf,
            period=clean_period,
            source=source_run_id.strip() or None,
            files=run_files,
            origin="smart_update",
            creation=creation_meta,
        )
        row = manager.catalog.data["runs"][created["id"]]
        row["editor"]["smart_update"] = {
            "template_id": template_id,
            "template_name": template["name"],
            "filename": base_name,
            "update_mode": update_mode,
            "workbooks": list(book_files.keys()),
            "updated_numbers": updated_numbers,
            "updated_charts": updated_charts,
            "preserved_images": preserved_images,
            "sign_flips": sign_flips,
            "impact_items": impact_items,
            "applied_rules": applied_rules,
            "auto_applied_count": len(auto_applied_objects),
            "pending_count": sum(1 for item in impact_items if item["status"] == "pending"),
            "updated_at": time.time(),
        }
        manager.catalog._save()
        result = editor._summary(row)

    log.info(
        "smart_template_period_updated",
        template_id=template_id,
        run_id=result["id"],
        numbers=len(updated_numbers),
        sign_flips=len(sign_flips),
        impacts=len(impact_items),
        mode=update_mode,
    )
    return result


def apply_update_item(
    run_id: str, body: ApplyUpdateItemRequest, request: Request
) -> dict[str, Any]:
    manager = editor._manager(request)
    with manager.catalog._exclusive():
        row = editor._run(manager, run_id)
        editor._draft_only(row)
        su = row["editor"].get("smart_update")
        if not isinstance(su, dict):
            raise WorkflowError("本期没有待处理的智能更新记录", "smart_update_missing", 404)
        filename = str(su.get("filename") or "report.docx")
        items_by_id = {str(item["id"]): item for item in su.get("impact_items") or []}
        selected = []
        for item_id in body.item_ids:
            found = items_by_id.get(item_id)
            if not found:
                raise WorkflowError(f"未找到更新项 {item_id}", "smart_update_item_missing", 404)
            selected.append(found)

        if body.action == "accept":
            doc = OfficeDocument(filename, editor._current(manager, row, filename, body.revision))
            changed_ids: list[str] = []
            for entry in selected:
                val = (
                    body.override_value
                    if (body.override_value is not None and len(selected) == 1)
                    else str(entry.get("suggested") or "")
                )
                doc.change(str(entry["object_id"]), val)
                entry["status"] = "applied"
                changed_ids.append(str(entry["object_id"]))
            rendered = doc.render()
            editor._save(
                manager,
                row,
                filename,
                rendered,
                "smart_update",
                objects=changed_ids,
                affected=len(changed_ids),
            )
            new_rev = row["editor"]["versions"][filename][-1]["sha"]
        else:
            for entry in selected:
                entry["status"] = "dismissed"
            new_rev = body.revision

        su["pending_count"] = sum(
            1 for item in su.get("impact_items") or [] if item.get("status") == "pending"
        )
        su["updated_at"] = time.time()
        manager.catalog._save()
        log.info(
            "smart_update_item_handled",
            run_id=run_id,
            action=body.action,
            count=len(selected),
        )
        return {
            "revision": new_rev,
            "smart_update": su,
            "run": editor._summary(row),
        }
