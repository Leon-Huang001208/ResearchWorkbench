"""Export context assembly for FinGPT harness sessions."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any

from ..events import HarnessRuntimeError
from ..orchestrator import FinGPTHarnessOrchestrator
from .models import ExportContext, ExportScope, _facade


def build_export_context(
    orchestrator: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    scope: ExportScope = "report",
    turn_id: str | None = None,
    title: str | None = None,
    markdown: str | None = None,
    include_charts: bool = True,
    include_datahub_csv: bool = True,
) -> ExportContext:
    """Assemble authoritative export context for a FinGPT external harness session."""
    ex = _facade()
    detail = orchestrator.detail(sid)
    ws = orchestrator._workspace(sid)
    session_title = str(detail.get("title") or "FinGPT 研究报告").strip()
    raw_sources = [dict(s) for s in detail.get("sources", []) if isinstance(s, dict)]
    sources, citation_map = ex._prepare_bibliography_sources(raw_sources)
    messages = [m for m in detail.get("messages", []) if isinstance(m, dict)]
    turns = [t for t in detail.get("turns", []) if isinstance(t, dict)]
    turns_by_id = {str(t.get("turn_id")): t for t in turns if t.get("turn_id")}

    selected_turn_id: str | None = turn_id
    selected_turn_meta: dict[str, Any] | None = None
    research_question = ""
    resolved_markdown = (markdown or "").strip()

    if scope == "notes":
        if not resolved_markdown:
            user_notes = detail.get("user_notes") or {}
            resolved_markdown = str(user_notes.get("content") or "").strip()
        if not resolved_markdown:
            raise HarnessRuntimeError(
                "当前研究笔记为空，暂无可导出内容", "export_empty_content", 422
            )
        resolved_title = (title or "").strip() or f"{session_title} — 个人研究笔记"
        selected_turn_meta = turns[-1] if turns else None
    else:
        target_msg: dict[str, Any] | None = None
        if turn_id:
            for msg in reversed(messages):
                if msg.get("role") == "assistant" and msg.get("turn_id") == turn_id:
                    target_msg = msg
                    break
            if target_msg is None and not resolved_markdown:
                raise HarnessRuntimeError("未找到指定研究轮次", "turn_not_found", 404)
        else:
            for msg in reversed(messages):
                body_text = str(msg.get("text") or msg.get("content") or "").strip()
                if msg.get("role") == "assistant" and body_text:
                    target_msg = msg
                    break

        if target_msg is not None:
            selected_turn_id = str(target_msg.get("turn_id") or "") or selected_turn_id
            if not resolved_markdown:
                resolved_markdown = str(
                    target_msg.get("text") or target_msg.get("content") or ""
                ).strip()
            selected_turn_meta = (
                target_msg.get("turn_meta")
                if isinstance(target_msg.get("turn_meta"), dict)
                else turns_by_id.get(selected_turn_id or "")
            )
            # Locate the corresponding user question for this turn.
            for msg in messages:
                if msg.get("role") == "user" and (
                    (selected_turn_id and msg.get("turn_id") == selected_turn_id)
                    or not research_question
                ):
                    research_question = str(msg.get("text") or msg.get("content") or "").strip()
                    if selected_turn_id and msg.get("turn_id") == selected_turn_id:
                        break
        elif selected_turn_id:
            selected_turn_meta = turns_by_id.get(selected_turn_id)

        if not resolved_markdown:
            raise HarnessRuntimeError(
                "当前会话暂无可导出的研究报告正文", "export_empty_content", 422
            )
        resolved_title = (
            (title or "").strip()
            or ex._extract_first_h1(resolved_markdown)
            or session_title
            or "FinGPT 研究报告"
        )

    charts, charts_by_rel = ex._collect_charts(
        ws,
        resolved_markdown,
        include_charts=include_charts and scope == "report",
    )
    csv_files = ex._collect_datahub_csvs(
        ws,
        sources,
        include_datahub_csv=include_datahub_csv and scope == "report",
    )

    meta = selected_turn_meta or {}
    harness_id = str(meta.get("harness_id") or detail.get("harness_id") or "")
    harness_name = ex.normalize_harness_display_name(
        meta.get("harness_name") or detail.get("harness_name") or harness_id
    )
    model = str(meta.get("model") or detail.get("model") or "")
    reasoning_effort = meta.get("reasoning_effort") or detail.get("reasoning_effort")
    mode = str(meta.get("mode") or detail.get("mode") or "quick")
    duration_ms = meta.get("duration_ms") if isinstance(meta.get("duration_ms"), int) else None
    token_usage = meta.get("token_usage") if isinstance(meta.get("token_usage"), dict) else None

    return ExportContext(
        session_id=sid,
        scope=scope,
        turn_id=selected_turn_id,
        title=resolved_title[:200],
        research_question=research_question[:2000],
        markdown=resolved_markdown,
        generated_at=datetime.now(UTC).astimezone().strftime("%Y-%m-%d %H:%M"),
        harness_id=harness_id,
        harness_name=harness_name,
        model=model,
        reasoning_effort=str(reasoning_effort) if reasoning_effort else None,
        mode=mode,
        as_of=str(detail.get("as_of")) if detail.get("as_of") else None,
        duration_ms=duration_ms,
        token_usage=token_usage,
        sources=sources,
        charts=charts,
        charts_by_rel=charts_by_rel,
        csv_files=csv_files,
        quality_summary=dict(detail.get("quality_summary") or {}),
        citation_map=citation_map,
    )
