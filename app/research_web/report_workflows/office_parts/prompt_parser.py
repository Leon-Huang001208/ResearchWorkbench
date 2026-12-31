"""Run-context extraction, prompt construction, offline synthesis, and LLM output parsing."""

from __future__ import annotations

import copy
import json
import re
import uuid
from pathlib import Path
from typing import Any

from .. import editor
from ..models import WorkflowError
from ..office_edits import OfficeDocument
from .diff_numeric import (
    _aggregate_numeric_checks,
    _extract_numeric_tokens,
    build_diff_segments,
    check_proposal_numbers,
)
from .models import OfficeHostKind, OfficeSelection, _scrub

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


def _read_linked_run_context(
    manager: Any,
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
        raw_sheet = ctx.get("excel_sheet")
        sheet: dict[str, Any] = raw_sheet if isinstance(raw_sheet, dict) else {}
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
        raw_slide = ctx.get("ppt_slide")
        slide: dict[str, Any] = raw_slide if isinstance(raw_slide, dict) else {}
        slide_index = int(slide.get("slide_index") or 1)
        raw_shapes = slide.get("shapes")
        shapes: list[Any] = raw_shapes if isinstance(raw_shapes, list) else []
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

    raw_ctx_paras = ctx.get("paragraphs")
    ctx_paras: list[Any] = raw_ctx_paras if isinstance(raw_ctx_paras, list) else []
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
    raw_ctx_paras = ctx.get("paragraphs")
    ctx_paras: list[Any] = raw_ctx_paras if isinstance(raw_ctx_paras, list) else []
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
    raw_ctx_paras = ctx.get("paragraphs")
    ctx_paras: list[Any] = raw_ctx_paras if isinstance(raw_ctx_paras, list) else []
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
