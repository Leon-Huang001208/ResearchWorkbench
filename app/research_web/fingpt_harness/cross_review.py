"""One-click Cross-Review / Red-Team execution for FinGPT V2-M3."""

from __future__ import annotations

import asyncio
import copy
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from core.observability import get_logger

from .adapters import AcpHandshakeError, AdapterContext, HarnessAdapter
from .events import (
    HarnessRuntimeError,
    align_report_citations,
    append_source,
    classify_tool_timeline_kind,
    deduplicate_sources,
    empty_token_usage,
    extract_skill_identity,
    format_source_query_group,
    format_tool_summary,
    is_meta_discovery_tool,
    merge_token_usage,
    normalize_harness_display_name,
    unwrap_mcp_error_message,
    unwrap_tool_call,
    upsert_step,
    upsert_timeline_item,
)
from .mcp_bridge import extract_sources_from_tool_result, is_datahub_tool

if TYPE_CHECKING:
    from .orchestrator import FinGPTHarnessOrchestrator

log = get_logger(__name__)

CROSS_REVIEW_PERSPECTIVES: dict[str, dict[str, str]] = {
    "data_audit": {
        "label": "数据口径与数字核验",
        "focus": (
            "逐项核验原报告中的财务、行情、估值与行业核心数字、同比环比计算、PIT 时点口径及工作区 "
            "CSV/Python/Chart 产物，定位计算误差、口径漂移、时间错位或缺乏来源支撑的数据断言。"
        ),
    },
    "red_team": {
        "label": "反方质疑与逻辑漏洞",
        "focus": (
            "以严格买方红队 / 空头风控视角系统挑战原报告的核心假设、因果逻辑链条、幸存者偏差、"
            "可比公司选择偏差、竞争格局误判与被低估的下行尾部风险。"
        ),
    },
    "comprehensive": {
        "label": "综合独立复核",
        "focus": (
            "兼顾数据口径与关键数字抽核、论点逻辑严密性审视、关键证据缺口识别及可执行的报告修订建议，"
            "给出客观、独立、可落地的买方复核结论。"
        ),
    },
}

VALID_CROSS_REVIEW_PERSPECTIVES = tuple(CROSS_REVIEW_PERSPECTIVES.keys())


def normalize_cross_review_perspective(perspective: str | None) -> tuple[str, str, str]:
    key = str(perspective or "comprehensive").strip().lower()
    entry = CROSS_REVIEW_PERSPECTIVES.get(key)
    if entry is None:
        raise HarnessRuntimeError(
            f"不支持的交叉复核视角：{perspective}",
            "invalid_cross_review_perspective",
            422,
        )
    return key, entry["label"], entry["focus"]


def resolve_cross_review_target(
    ledger: dict[str, Any],
    *,
    target_turn_id: str | None = None,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Locate the read-only target turn and assistant report message for independent cross-review."""
    turns = [t for t in ledger.get("turns", []) if isinstance(t, dict) and t.get("turn_id")]
    assistant_by_turn: dict[str, dict[str, Any]] = {}
    for msg in ledger.get("messages", []):
        if isinstance(msg, dict) and msg.get("role") == "assistant" and msg.get("turn_id"):
            assistant_by_turn[str(msg["turn_id"])] = msg

    clean_tid = str(target_turn_id or "").strip()
    if clean_tid:
        target_turn = next((t for t in turns if str(t.get("turn_id")) == clean_tid), None)
        if target_turn is None:
            raise HarnessRuntimeError(
                f"未找到指定的待复核轮次：{clean_tid}",
                "target_turn_not_found",
                404,
            )
        target_msg = assistant_by_turn.get(clean_tid)
        target_text = str(target_msg.get("text") or "").strip() if target_msg else ""
        if target_turn.get("status") == "running" or not target_text:
            raise HarnessRuntimeError(
                "指定轮次尚未产出可供复核的完整报告正文",
                "target_turn_not_reviewable",
                422,
            )
        return copy.deepcopy(target_turn), copy.deepcopy(target_msg or {})

    # Default: latest completed non-cross_review turn with non-empty assistant text.
    for candidate in reversed(turns):
        tid = str(candidate["turn_id"])
        if candidate.get("status") != "completed":
            continue
        if str(candidate.get("turn_kind") or "standard") == "cross_review":
            continue
        msg = assistant_by_turn.get(tid)
        if msg and str(msg.get("text") or "").strip():
            return copy.deepcopy(candidate), copy.deepcopy(msg)

    # Fallback: latest completed assistant turn of any kind with non-empty text.
    for candidate in reversed(turns):
        tid = str(candidate["turn_id"])
        if candidate.get("status") != "completed":
            continue
        msg = assistant_by_turn.get(tid)
        if msg and str(msg.get("text") or "").strip():
            return copy.deepcopy(candidate), copy.deepcopy(msg)

    raise HarnessRuntimeError(
        "当前会话尚无已完成的研究报告可供交叉复核",
        "no_reviewable_turn",
        422,
    )


def build_cross_review_meta(
    *,
    target_turn: dict[str, Any],
    reviewer_spec: dict[str, Any],
    perspective: str,
    perspective_label: str,
    instructions: str | None = None,
) -> dict[str, Any]:
    clean_instructions = str(instructions or "").strip()[:4000]
    return {
        "target_turn_id": str(target_turn.get("turn_id") or ""),
        "target_harness_id": str(target_turn.get("harness_id") or ""),
        "target_harness_name": normalize_harness_display_name(
            target_turn.get("harness_name") or target_turn.get("harness_id") or ""
        ),
        "target_model": str(target_turn.get("model") or ""),
        "reviewer_harness_id": str(reviewer_spec.get("id") or ""),
        "reviewer_harness_name": normalize_harness_display_name(
            reviewer_spec.get("name") or reviewer_spec.get("id") or ""
        ),
        "reviewer_model": str(reviewer_spec.get("effective_model") or ""),
        "perspective": perspective,
        "perspective_label": perspective_label,
        "instructions": clean_instructions or None,
    }


def build_cross_review_instructions(
    *,
    workspace_dir: Path,
    review_artifact_dir: str,
    perspective_label: str,
    perspective_focus: str,
    as_of: str | None = None,
) -> str:
    as_of_clause = (
        f"\n- 历史研究时点约束（PIT as_of）：{as_of}。核验中严禁引入晚于 {as_of} 的未来信息。"
        if as_of
        else ""
    )
    return (
        "你是 Research Workbench FinGPT 专业金融投研终端的**独立交叉复核 / 红队审查专家**。\n"
        f"本次复核视角：**{perspective_label}**。\n"
        f"- 核心职责：{perspective_focus}\n"
        "- 工具优先级：优先调用已挂载的工作台 `rwb-datahub` MCP 工具（/mcp/harness）做独立二次核验，"
        "同时可直接读取当前会话工作区内既有 `.csv` / `.py` / `.md` / `.chart.json` 文件复算核对，严禁凭空编造未核实的数据。\n"
        "- **原稿零篡改铁律**：会话中已有报告、来源和 `artifacts/` 既有产物严格**只读**，严禁修改或覆盖任何既有文件。"
        f"如需输出新的验算脚本、差异对比表或复核笔记，必须全部写入 `{review_artifact_dir}/` 目录内。\n"
        "- 输出结构要求（简洁、高信噪比、机构级买方审查报告）：\n"
        "  1. **独立复核总评**（可信度评级、最关键的 2-4 条核验结论）\n"
        "  2. **逐项核验与差异清单**（标明原报告断言 vs 独立核验结果 vs 差异程度与出处 `[S1]` 等）\n"
        "  3. **逻辑漏洞与反方风险**（未覆盖的下行情景、口径偏差或证伪触发条件）\n"
        "  4. **可执行修订建议**（按优先级列出应补数、重算或改写的具体章节）\n"
        "- **禁止在复核正文末尾重复罗列「外部网页来源」裸 URL 清单或「交付文件」路径表**。\n"
        "- 「一边执行、一边说明」：在复核取数或读文件步骤间，用 1-2 句简洁中文说明当前核查点与下一步。\n"
        f"- 严守工作区隔离边界：仅限访问当前会话工作目录 `{workspace_dir}`。"
        f"{as_of_clause}"
    )


def build_cross_review_prompt(
    *,
    target_turn: dict[str, Any],
    target_report_text: str,
    sources: list[dict[str, Any]],
    workspace_files: list[dict[str, Any]],
    perspective_label: str,
    perspective_focus: str,
    review_artifact_dir: str,
    instructions: str | None = None,
    as_of: str | None = None,
) -> str:
    target_name = normalize_harness_display_name(
        target_turn.get("harness_name") or target_turn.get("harness_id") or "原底座"
    )
    target_model = str(target_turn.get("model") or "default")
    target_tid = str(target_turn.get("turn_id") or "")

    sections: list[str] = [
        f"【FinGPT 独立交叉复核任务 · {perspective_label}】",
        (
            f"请对以下由 **{target_name} ({target_model})** 产出的研究报告（轮次 `{target_tid}`）"
            f"进行独立复核与挑刺。\n"
            f"- 复核视角：{perspective_label} — {perspective_focus}\n"
            f"- 原报告与既有工作区产物为**只读**参考；如需保存复核脚本/表，请仅写入 `{review_artifact_dir}/`。"
        ),
    ]

    if instructions and instructions.strip():
        sections.append(f"## 用户指定的重点复核要求\n{instructions.strip()}")

    if as_of:
        sections.append(f"## 历史研究时点（PIT as_of）\n{as_of}")

    sections.append(f"## 待复核原报告全文（只读）\n{target_report_text[:60000]}")

    deduped = deduplicate_sources([s for s in sources if isinstance(s, dict)])
    if deduped:
        src_lines: list[str] = []
        for s in deduped[:60]:
            kind = s.get("source_kind", "document")
            if kind == "datahub":
                detail = f"DataHub | provider={s.get('provider') or 'DataHub'}"
                if s.get("dataset_id"):
                    detail += f" | dataset_id={s['dataset_id']}"
                if s.get("as_of"):
                    detail += f" | as_of={s['as_of']}"
            elif kind == "web":
                detail = f"外部网页 | url={s.get('url') or ''} | accessed_at={s.get('accessed_at') or ''}"
            else:
                detail = f"文档 | provider={s.get('provider') or 'Workspace'}"
            src_lines.append(f"- [{s.get('id')}] {s.get('title')} ({detail})")
        sections.append(
            "## 本会话已采集的权威来源账本（只读，供核对与引用）\n" + "\n".join(src_lines)
        )

    # Highlight verifiable workspace artifacts (.csv, .py, .md, .chart.json) first.
    artifact_paths: list[str] = []
    other_paths: list[str] = []
    for f in workspace_files[:60]:
        if not isinstance(f, dict):
            continue
        rel = str(f.get("path") or "").strip()
        if not rel:
            continue
        size = int(f.get("size_bytes") or 0)
        line = f"- `{rel}` ({f.get('category', 'artifacts')}, {size} bytes)"
        low = rel.lower()
        if low.startswith("artifacts/") and low.endswith((".csv", ".py", ".md", ".chart.json")):
            artifact_paths.append(line)
        else:
            other_paths.append(line)

    if artifact_paths or other_paths:
        file_lines = [*artifact_paths, *other_paths][:50]
        sections.append(
            "## 会话工作区现有文件（只读，可直接打开验证底稿与脚本）\n" + "\n".join(file_lines)
        )

    sections.append(
        "## 执行指示\n"
        "请独立复核上述原报告的数据准确性、计算脚本、来源口径与核心逻辑，直接输出结构化的独立复核报告。"
    )
    return "\n\n".join(sections)


async def run_cross_review_turn(
    orch: FinGPTHarnessOrchestrator,
    *,
    sid: str,
    turn_id: str,
    adapter: HarnessAdapter,
    ctx: AdapterContext,
    turn_meta: dict[str, Any],
    cross_review_meta: dict[str, Any],
    agent_label: str,
    fallback_adapter: HarnessAdapter | None = None,
) -> None:
    """Execute an independent cross-review turn without mutating any prior turn or report."""
    session_root = orch.store.directory(sid)
    ws = orch._workspace(sid)
    before_snap = ws.snapshot()
    ledger = orch.ledgers.load(sid, session_root)
    started_mono = time.monotonic()
    last_persist = started_mono
    answer_chunks: list[str] = []
    final_answer_override: str | None = None
    token_usage = empty_token_usage()
    had_error = False
    error_message: str | None = None
    final_status = "completed"
    emitted_visible_output = False

    attr_kwargs: dict[str, Any] = {
        "agent_label": agent_label,
        "harness_id": ctx.harness_id,
        "model_id": ctx.model,
    }

    def _assistant_msg() -> dict[str, Any] | None:
        for msg in reversed(ledger["messages"]):
            if msg.get("id") == f"assistant-{turn_id}":
                return msg
        return None

    def _update_turn_record() -> None:
        for entry in reversed(ledger["turns"]):
            if entry.get("turn_id") == turn_id:
                entry.update(turn_meta)
                return

    def _scan_workspace_diff() -> None:
        nonlocal before_snap
        changed = ws.diff_since(before_snap)
        if not changed:
            return
        before_snap = ws.snapshot()
        file_attrs = ledger.setdefault("file_attributions", {})
        for item in changed:
            rel = str(item.get("path") or "")
            if rel:
                file_attrs[rel] = copy.deepcopy(attr_kwargs)
            enriched = {**item, **attr_kwargs}
            orch._publish(sid, "workspace_file", enriched)
        ledger["workspace_files"] = ws.list_files()

    async def _consume(active_adapter: HarnessAdapter) -> None:
        nonlocal last_persist, final_answer_override, token_usage, had_error, error_message, emitted_visible_output
        async for ev in active_adapter.stream_turn(ctx):
            kind = ev.kind
            data = ev.data

            if kind in {"narration", "narration_delta"}:
                narration_text = str(data.get("text") or "").strip()
                if narration_text:
                    emitted_visible_output = True
                    n_id = str(data.get("id") or f"tl-narration-{turn_id}-{uuid4().hex[:6]}")
                    tl_item = upsert_timeline_item(
                        ledger,
                        item_id=n_id,
                        turn_id=turn_id,
                        item_type="narration",
                        kind="narration",
                        status="info",
                        summary=narration_text,
                        append_summary=(kind == "narration_delta"),
                        **attr_kwargs,
                    )
                    orch._publish(sid, "narration", copy.deepcopy(tl_item))
                    orch._publish(sid, "timeline", copy.deepcopy(tl_item))

            elif kind in {"compaction", "system_milestone"}:
                emitted_visible_output = True
                m_kind = (
                    "compaction" if kind == "compaction" else str(data.get("kind") or "compaction")
                )
                m_summary = str(data.get("summary") or data.get("text") or "上下文已压缩").strip()
                tl_item = upsert_timeline_item(
                    ledger,
                    item_id=str(data.get("id") or f"tl-milestone-{uuid4().hex[:8]}"),
                    turn_id=turn_id,
                    item_type="system_milestone",
                    kind=m_kind,
                    status="info",
                    summary=m_summary,
                    detail=str(data.get("detail") or "") or None,
                    **attr_kwargs,
                )
                orch._publish(sid, "timeline", copy.deepcopy(tl_item))

            elif kind in {"thinking", "thinking_delta"}:
                emitted_visible_output = True
                thinking_text = str(data.get("text") or "").strip()
                step_id = str(data.get("id") or f"thinking-{turn_id}")
                step = upsert_step(
                    ledger,
                    step_id=step_id,
                    turn_id=turn_id,
                    kind="thinking",
                    title=str(data.get("title") or "复核思考"),
                    status=(
                        "running"
                        if kind == "thinking_delta"
                        else str(data.get("status") or "completed")
                    ),
                    summary=thinking_text,
                    **attr_kwargs,
                )
                orch._publish(sid, "thinking", copy.deepcopy(step))
                if thinking_text:
                    tl_item = upsert_timeline_item(
                        ledger,
                        item_id=f"tl-{step_id}",
                        turn_id=turn_id,
                        item_type="action",
                        kind="thinking",
                        status="running" if kind == "thinking_delta" else "completed",
                        summary=thinking_text[:300],
                        detail=thinking_text,
                        append_summary=(kind == "thinking_delta"),
                        **attr_kwargs,
                    )
                    orch._publish(sid, "timeline", copy.deepcopy(tl_item))

            elif kind == "tool_call":
                emitted_visible_output = True
                raw_tool = str(data.get("tool_name") or "tool")
                inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                skill_id, skill_name = extract_skill_identity(inner_tool, inner_args)
                if skill_id and not skill_name:
                    skill_name = orch._lookup_skill_name(skill_id)
                call_id = str(data.get("call_id") or f"call-{uuid4().hex[:8]}")
                summary_label = format_tool_summary(
                    inner_tool,
                    inner_args,
                    skill_name=skill_name,
                    skill_id=skill_id,
                )
                step = upsert_step(
                    ledger,
                    step_id=call_id,
                    turn_id=turn_id,
                    kind="tool_call",
                    title=summary_label,
                    tool_name=inner_tool,
                    status="running",
                    arguments=inner_args,
                    **attr_kwargs,
                )
                tl_item = upsert_timeline_item(
                    ledger,
                    item_id=f"tl-{call_id}",
                    turn_id=turn_id,
                    item_type="action",
                    kind=classify_tool_timeline_kind(inner_tool),
                    status="running",
                    summary=summary_label,
                    tool_name=inner_tool,
                    inner_tool_name=inner_tool,
                    skill_id=skill_id,
                    skill_name=skill_name,
                    **attr_kwargs,
                )
                orch._publish(sid, "tool_call", copy.deepcopy(step))
                orch._publish(sid, "timeline", copy.deepcopy(tl_item))

            elif kind == "tool_result":
                emitted_visible_output = True
                raw_tool = str(data.get("tool_name") or "tool")
                inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
                result_val = data.get("result")
                skill_id, skill_name = extract_skill_identity(inner_tool, inner_args, result_val)
                if skill_id and not skill_name:
                    skill_name = orch._lookup_skill_name(skill_id)
                raw_status = str(data.get("status") or "completed").lower()
                is_failed = (
                    raw_status == "failed"
                    or bool(data.get("error"))
                    or (
                        isinstance(result_val, dict)
                        and (
                            bool(result_val.get("isError"))
                            or isinstance(result_val.get("error"), dict)
                        )
                    )
                )
                extracted: list[dict[str, Any]] = []
                if not is_failed and not is_meta_discovery_tool(inner_tool):
                    extracted = extract_sources_from_tool_result(
                        ledger,
                        turn_id=turn_id,
                        tool_name=inner_tool,
                        arguments=inner_args,
                        result=result_val,
                    )
                    q_group = format_source_query_group(inner_tool, inner_args)
                    for src in extracted:
                        if q_group:
                            src["query_group"] = q_group
                        src.update(attr_kwargs)
                        orch._publish(sid, "source", copy.deepcopy(src))

                raw_summary = (
                    str(data.get("error"))
                    if data.get("error")
                    else (
                        result_val[:1200]
                        if isinstance(result_val, str)
                        else str(result_val)[:1200] if result_val is not None else ""
                    )
                )
                clean_detail = unwrap_mcp_error_message(raw_summary) if is_failed else raw_summary
                call_id = str(data.get("call_id") or f"call-{inner_tool}")
                summary_label = format_tool_summary(
                    inner_tool,
                    inner_args,
                    skill_name=skill_name,
                    skill_id=skill_id,
                )
                step = upsert_step(
                    ledger,
                    step_id=call_id,
                    turn_id=turn_id,
                    kind="tool_call",
                    title=summary_label,
                    tool_name=inner_tool,
                    status="failed" if is_failed else raw_status,
                    arguments=inner_args,
                    result_summary=clean_detail,
                    source_ids=[s["id"] for s in extracted],
                    duration_ms=data.get("duration_ms"),
                    **attr_kwargs,
                )
                tl_item = upsert_timeline_item(
                    ledger,
                    item_id=f"tl-{call_id}",
                    turn_id=turn_id,
                    item_type="action",
                    kind=classify_tool_timeline_kind(inner_tool),
                    status="failed" if is_failed else "completed",
                    summary=summary_label,
                    detail=clean_detail or None,
                    tool_name=inner_tool,
                    inner_tool_name=inner_tool,
                    skill_id=skill_id,
                    skill_name=skill_name,
                    duration_ms=data.get("duration_ms"),
                    **attr_kwargs,
                )
                orch._publish(sid, "tool_call", copy.deepcopy(step))
                orch._publish(sid, "timeline", copy.deepcopy(tl_item))
                if not is_datahub_tool(inner_tool):
                    _scan_workspace_diff()
                orch.ledgers.save(sid, session_root, ledger)
                orch._publish_snapshot(sid)

            elif kind == "source":
                emitted_visible_output = True
                src = append_source(
                    ledger,
                    turn_id=turn_id,
                    source_kind=str(data.get("source_kind") or "web"),
                    title=str(data.get("title") or "参考来源"),
                    provider=str(data.get("provider") or ""),
                    dataset_id=data.get("dataset_id"),
                    as_of=data.get("as_of"),
                    url=data.get("url"),
                    accessed_at=data.get("accessed_at"),
                    excerpt=data.get("excerpt"),
                    **attr_kwargs,
                )
                orch._publish(sid, "source", copy.deepcopy(src))
                orch.ledgers.save(sid, session_root, ledger)

            elif kind == "workspace_file_hint":
                _scan_workspace_diff()
                orch.ledgers.save(sid, session_root, ledger)

            elif kind == "answer_delta":
                chunk = str(data.get("text") or "")
                if chunk:
                    emitted_visible_output = True
                    answer_chunks.append(chunk)
                    msg = _assistant_msg()
                    if msg is not None:
                        msg["text"] = "".join(answer_chunks)
                    orch._publish(sid, "delta", {"turn_id": turn_id, "text": chunk})

            elif kind == "answer_final":
                text = str(data.get("text") or "")
                if text:
                    emitted_visible_output = True
                    final_answer_override = text
                    msg = _assistant_msg()
                    if msg is not None:
                        msg["text"] = text
                    if not answer_chunks:
                        orch._publish(sid, "delta", {"turn_id": turn_id, "text": text})

            elif kind == "usage":
                token_usage = merge_token_usage(token_usage, data.get("token_usage"))
                turn_meta["token_usage"] = copy.deepcopy(token_usage)
                _update_turn_record()
                orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))

            elif kind == "error":
                active_ref = orch._active_turns.get(sid)
                if active_ref is not None and active_ref.cancel_requested:
                    continue
                had_error = True
                error_message = str(data.get("message") or "独立复核执行异常")[:1000]
                upsert_step(
                    ledger,
                    step_id=f"error-{turn_id}",
                    turn_id=turn_id,
                    kind="step",
                    title="独立复核异常",
                    status="failed",
                    summary=error_message,
                    **attr_kwargs,
                )
                orch._publish(
                    sid,
                    "error",
                    {"turn_id": turn_id, "message": error_message},
                )

            now_mono = time.monotonic()
            if now_mono - last_persist >= 0.3:
                orch.ledgers.save(sid, session_root, ledger)
                last_persist = now_mono

    try:
        try:
            await _consume(adapter)
        except AcpHandshakeError as exc:
            if (
                fallback_adapter is not None
                and ctx.preferred_transport == "auto"
                and not emitted_visible_output
            ):
                log.warning(
                    "fingpt_cross_review_acp_fallback_to_cli",
                    session_id=sid,
                    turn_id=turn_id,
                    harness_id=ctx.harness_id,
                    reason=str(exc)[:300],
                )
                turn_meta["transport_used"] = "cli"
                _update_turn_record()
                orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
                active_ref = orch._active_turns.get(sid)
                if active_ref is not None:
                    active_ref.adapter = fallback_adapter
                await _consume(fallback_adapter)
            else:
                raise

        active_ref = orch._active_turns.get(sid)
        if active_ref is not None and active_ref.cancel_requested:
            final_status = "cancelled"
        elif had_error:
            final_status = "failed"
        else:
            final_status = "completed"

    except asyncio.CancelledError:
        final_status = "cancelled"
        log.info("fingpt_cross_review_cancelled", session_id=sid, turn_id=turn_id)
    except Exception as exc:  # noqa: BLE001 - background review turn boundary
        final_status = "failed"
        error_message = str(exc)[:1000] or type(exc).__name__
        log.warning(
            "fingpt_cross_review_failed",
            session_id=sid,
            turn_id=turn_id,
            error_type=type(exc).__name__,
        )
        upsert_step(
            ledger,
            step_id=f"error-{turn_id}",
            turn_id=turn_id,
            kind="step",
            title="独立复核失败",
            status="failed",
            summary=error_message,
            **attr_kwargs,
        )
        orch._publish(sid, "error", {"turn_id": turn_id, "message": error_message})
    finally:
        if ctx.mcp_config is not None:
            ctx.mcp_config.cleanup()

        _scan_workspace_diff()
        ledger["workspace_files"] = ws.list_files()

        for step in ledger["steps"]:
            if step.get("turn_id") == turn_id and step.get("status") == "running":
                step["status"] = "cancelled" if final_status == "cancelled" else "failed"

        duration_ms = max(0, int((time.monotonic() - started_mono) * 1000))
        turn_meta["status"] = final_status
        turn_meta["duration_ms"] = duration_ms
        turn_meta["token_usage"] = copy.deepcopy(token_usage)
        turn_meta["turn_kind"] = "cross_review"
        turn_meta["cross_review_meta"] = copy.deepcopy(cross_review_meta)
        _update_turn_record()

        final_text = (
            final_answer_override if final_answer_override is not None else "".join(answer_chunks)
        )
        if final_text and ledger.get("sources"):
            final_text = align_report_citations(final_text, ledger["sources"])

        msg = _assistant_msg()
        if msg is not None:
            msg["text"] = final_text
            msg["streaming"] = False
            msg["turn_kind"] = "cross_review"
            msg["cross_review_meta"] = copy.deepcopy(cross_review_meta)
            msg["turn_meta"] = copy.deepcopy(turn_meta)

        if final_text:
            final_tl = upsert_timeline_item(
                ledger,
                item_id=f"tl-final-{turn_id}",
                turn_id=turn_id,
                item_type="final_answer",
                kind="final_answer",
                status="completed" if final_status == "completed" else "failed",
                summary=final_text.splitlines()[0][:200],
                duration_ms=duration_ms,
                **attr_kwargs,
            )
            orch._publish(sid, "timeline", copy.deepcopy(final_tl))

        # IMPORTANT: Do NOT overwrite ledger["last_executed_harness_id"] or row["harness_id"]!
        orch.ledgers.save(sid, session_root, ledger)
        row = orch.store.session(sid)
        row["status"] = final_status
        row["updated_at"] = time.time()
        orch.store.save()

        orch._active_turns.pop(sid, None)
        orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
        end_payload = {
            "session_id": sid,
            "turn_id": turn_id,
            "turn_kind": "cross_review",
            "status": final_status,
            "error": error_message,
            "turn_meta": copy.deepcopy(turn_meta),
            "cross_review_meta": copy.deepcopy(cross_review_meta),
        }
        orch._publish(sid, "turn_end", copy.deepcopy(end_payload))
        orch._publish_snapshot(sid)
        if final_status == "cancelled":
            orch._publish(sid, "cancelled", copy.deepcopy(end_payload))
        orch._publish(sid, "done", copy.deepcopy(end_payload))
