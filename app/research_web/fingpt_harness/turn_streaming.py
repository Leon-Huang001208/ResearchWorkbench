"""FinGPT External Harness single-turn event streaming loop and MCP DataHub call recording."""

from __future__ import annotations

import asyncio
import copy
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from core.observability import get_logger

from .adapters import AcpHandshakeError, AdapterContext, HarnessAdapter
from .citations import reconcile_report_citations
from .events import (
    append_source,
    classify_tool_timeline_kind,
    empty_token_usage,
    extract_skill_identity,
    format_source_query_group,
    format_tool_summary,
    is_meta_discovery_tool,
    merge_token_usage,
    normalize_plan_items,
    sum_token_usage,
    unwrap_mcp_error_message,
    unwrap_tool_call,
    upsert_step,
    upsert_timeline_item,
)
from .mcp_bridge import extract_sources_from_tool_result, is_datahub_tool
from .workspace import SessionWorkspace

if TYPE_CHECKING:
    from .orchestrator import FinGPTHarnessOrchestrator

log = get_logger(__name__)


def record_mcp_datahub_call(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    turn_id: str,
    tool_name: str,
    arguments: Any = None,
    result: Any = None,
    duration_ms: int | None = None,
    status: str = "completed",
) -> list[dict[str, Any]]:
    """Host-side /mcp/harness call interceptor: purifies sources, unwraps tools/skills, and updates timeline."""
    orch._check_access()
    orch._assert_external_session_row(sid)
    session_root = orch.store.directory(sid)
    ledger = orch.ledgers.load(sid, session_root)
    for prior_turn in ledger.get("turns", []):
        if isinstance(prior_turn, dict) and prior_turn.get("status") == "running":
            prior_turn["status"] = "cancelled"
    for prior_msg in ledger.get("messages", []):
        if isinstance(prior_msg, dict) and prior_msg.get("streaming"):
            prior_msg["streaming"] = False

    inner_tool, inner_args = unwrap_tool_call(tool_name, arguments)
    skill_id, skill_name = extract_skill_identity(inner_tool, inner_args, result)
    if skill_id and not skill_name:
        skill_name = orch._lookup_skill_name(skill_id)
    if skill_id:
        ledger.setdefault("auto_skills", {})[skill_id] = skill_name or skill_id

    is_failed = str(status or "").lower() == "failed" or (
        isinstance(result, dict)
        and (bool(result.get("isError")) or isinstance(result.get("error"), dict))
    )
    extracted: list[dict[str, Any]] = []
    if not is_failed and not is_meta_discovery_tool(inner_tool):
        extracted = extract_sources_from_tool_result(
            ledger,
            turn_id=turn_id,
            tool_name=inner_tool,
            arguments=inner_args,
            result=result,
        )
        q_group = format_source_query_group(inner_tool, inner_args)
        for src in extracted:
            if q_group:
                src["query_group"] = q_group

    summary_label = format_tool_summary(
        inner_tool,
        inner_args,
        skill_name=skill_name,
        skill_id=skill_id,
    )
    step_id = f"mcp-{uuid4().hex[:10]}"
    detail_text = (
        unwrap_mcp_error_message(result)
        if is_failed
        else (str(result)[:1200] if result is not None else None)
    )
    step = upsert_step(
        ledger,
        step_id=step_id,
        turn_id=turn_id,
        kind="tool_call",
        title=summary_label,
        tool_name=inner_tool,
        status="failed" if is_failed else status,
        arguments=inner_args,
        result_summary=detail_text,
        source_ids=[s["id"] for s in extracted],
        duration_ms=duration_ms,
    )
    tl_item = upsert_timeline_item(
        ledger,
        item_id=f"tl-{step_id}",
        turn_id=turn_id,
        item_type="action",
        kind=classify_tool_timeline_kind(inner_tool),
        status="failed" if is_failed else "completed",
        summary=summary_label,
        detail=detail_text,
        tool_name=inner_tool,
        inner_tool_name=inner_tool,
        skill_id=skill_id,
        skill_name=skill_name,
        duration_ms=duration_ms,
    )
    orch.ledgers.save(sid, session_root, ledger)
    for src in extracted:
        orch._publish(sid, "source", copy.deepcopy(src))
    orch._publish(sid, "tool_call", copy.deepcopy(step))
    orch._publish(sid, "timeline", copy.deepcopy(tl_item))
    orch._publish_snapshot(sid)
    return extracted


@dataclass
class _TurnStreamState:
    before_snap: dict[str, tuple[int, int]]
    started_mono: float
    last_persist: float
    answer_chunks: list[str] = field(default_factory=list)
    final_answer_override: str | None = None
    token_usage: dict[str, Any] = field(default_factory=empty_token_usage)
    had_error: bool = False
    error_message: str | None = None
    final_status: str = "completed"
    emitted_visible_output: bool = False


def _find_assistant_msg(ledger: dict[str, Any], turn_id: str) -> dict[str, Any] | None:
    target_id = f"assistant-{turn_id}"
    for msg in reversed(ledger["messages"]):
        if msg.get("id") == target_id:
            return msg
    return None


def _update_turn_record(ledger: dict[str, Any], turn_id: str, turn_meta: dict[str, Any]) -> None:
    for entry in reversed(ledger["turns"]):
        if entry.get("turn_id") == turn_id:
            entry.update(turn_meta)
            return


def _scan_workspace_diff(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    ws: SessionWorkspace,
    ledger: dict[str, Any],
    state: _TurnStreamState,
) -> None:
    changed = ws.diff_since(state.before_snap)
    if not changed:
        return
    state.before_snap = ws.snapshot()
    ledger["workspace_files"] = ws.list_files()
    for item in changed:
        orch._publish(sid, "workspace_file", item)


def _handle_tool_call_event(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    turn_id: str,
    ledger: dict[str, Any],
    data: dict[str, Any],
) -> None:
    raw_tool = str(data.get("tool_name") or "tool")
    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
    skill_id, skill_name = extract_skill_identity(inner_tool, inner_args)
    if skill_id and not skill_name:
        skill_name = orch._lookup_skill_name(skill_id)
    if skill_id:
        ledger.setdefault("auto_skills", {})[skill_id] = skill_name or skill_id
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
    )
    orch._publish(sid, "tool_call", copy.deepcopy(step))
    orch._publish(sid, "timeline", copy.deepcopy(tl_item))


def _handle_tool_result_event(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    turn_id: str,
    session_root: Path,
    ws: SessionWorkspace,
    ledger: dict[str, Any],
    data: dict[str, Any],
    state: _TurnStreamState,
) -> None:
    raw_tool = str(data.get("tool_name") or "tool")
    inner_tool, inner_args = unwrap_tool_call(raw_tool, data.get("arguments"))
    result_val = data.get("result")
    skill_id, skill_name = extract_skill_identity(inner_tool, inner_args, result_val)
    if skill_id and not skill_name:
        skill_name = orch._lookup_skill_name(skill_id)
    if skill_id:
        ledger.setdefault("auto_skills", {})[skill_id] = skill_name or skill_id

    raw_status = str(data.get("status") or "completed").lower()
    is_failed = (
        raw_status == "failed"
        or bool(data.get("error"))
        or (
            isinstance(result_val, dict)
            and (bool(result_val.get("isError")) or isinstance(result_val.get("error"), dict))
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
    )
    orch._publish(sid, "tool_call", copy.deepcopy(step))
    orch._publish(sid, "timeline", copy.deepcopy(tl_item))
    if not is_datahub_tool(inner_tool):
        _scan_workspace_diff(orch, sid, ws, ledger, state)
    orch.ledgers.save(sid, session_root, ledger)
    state.last_persist = time.monotonic()
    orch._publish_snapshot(sid)


def _handle_discrete_event(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    turn_id: str,
    session_root: Path,
    ws: SessionWorkspace,
    ctx: AdapterContext,
    turn_meta: dict[str, Any],
    kind: str,
    data: dict[str, Any],
    state: _TurnStreamState,
) -> None:
    """Process one non-delta adapter event against a freshly loaded session ledger."""
    # Reload latest ledger per discrete event so concurrent dynamic subagents'
    # steps, sources, file attributions, and collaboration_meta are never overwritten.
    ledger = orch.ledgers.load(sid, session_root)
    dirty = False

    if kind == "native_session":
        native_sid = str(data.get("session_id") or "").strip()
        if native_sid:
            ledger.setdefault("native_sessions", {})[ctx.harness_id] = native_sid
            dirty = True

    elif kind == "plan":
        items = normalize_plan_items(data.get("items"), turn_id=turn_id)
        if items:
            state.emitted_visible_output = True
            # Keep prior turns' plans untouched; replace current turn's plan snapshot.
            ledger["plan"] = [
                p for p in ledger.get("plan", []) if p.get("turn_id") != turn_id
            ] + items
            orch._publish(sid, "plan", {"turn_id": turn_id, "items": items})
            orch.ledgers.save(sid, session_root, ledger)
            state.last_persist = time.monotonic()
            orch._publish_snapshot(sid)
            return

    elif kind in {"narration", "narration_delta"}:
        narration_text = str(data.get("text") or "").strip()
        if narration_text:
            state.emitted_visible_output = True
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
            )
            dirty = True
            orch._publish(sid, "narration", copy.deepcopy(tl_item))
            orch._publish(sid, "timeline", copy.deepcopy(tl_item))

    elif kind in {"compaction", "system_milestone"}:
        state.emitted_visible_output = True
        m_kind = "compaction" if kind == "compaction" else str(data.get("kind") or "compaction")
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
        )
        dirty = True
        orch._publish(sid, "timeline", copy.deepcopy(tl_item))

    elif kind in {"thinking", "thinking_delta"}:
        state.emitted_visible_output = True
        thinking_text = str(data.get("text") or "").strip()
        step_id = str(data.get("id") or f"thinking-{turn_id}")
        step = upsert_step(
            ledger,
            step_id=step_id,
            turn_id=turn_id,
            kind="thinking",
            title=str(data.get("title") or "思考过程"),
            status=(
                "running" if kind == "thinking_delta" else str(data.get("status") or "completed")
            ),
            summary=thinking_text,
        )
        dirty = True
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
            )
            orch._publish(sid, "timeline", copy.deepcopy(tl_item))

    elif kind == "tool_call":
        state.emitted_visible_output = True
        _handle_tool_call_event(orch, sid, turn_id, ledger, data)
        dirty = True

    elif kind == "tool_result":
        state.emitted_visible_output = True
        _handle_tool_result_event(orch, sid, turn_id, session_root, ws, ledger, data, state)
        return

    elif kind == "source":
        state.emitted_visible_output = True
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
        )
        dirty = True
        orch._publish(sid, "source", copy.deepcopy(src))

    elif kind == "workspace_file_hint":
        _scan_workspace_diff(orch, sid, ws, ledger, state)
        dirty = True

    elif kind == "answer_final":
        text = str(data.get("text") or "")
        if text:
            state.emitted_visible_output = True
            state.final_answer_override = text
            msg = _find_assistant_msg(ledger, turn_id)
            if msg is not None:
                msg["text"] = text
            dirty = True
            if not state.answer_chunks:
                orch._publish(sid, "delta", {"turn_id": turn_id, "text": text})

    elif kind == "usage":
        state.token_usage = merge_token_usage(state.token_usage, data.get("token_usage"))
        turn_meta["token_usage"] = copy.deepcopy(state.token_usage)
        _update_turn_record(ledger, turn_id, turn_meta)
        dirty = True
        orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))

    elif kind == "error":
        active_ref = orch._active_turns.get(sid)
        if active_ref is not None and active_ref.cancel_requested:
            return
        state.had_error = True
        state.error_message = str(data.get("message") or "外置 Harness 执行异常")[:1000]
        upsert_step(
            ledger,
            step_id=f"error-{turn_id}",
            turn_id=turn_id,
            kind="step",
            title="执行异常",
            status="failed",
            summary=state.error_message,
        )
        dirty = True
        orch._publish(
            sid,
            "error",
            {"turn_id": turn_id, "message": state.error_message},
        )

    if dirty:
        if state.answer_chunks:
            msg = _find_assistant_msg(ledger, turn_id)
            if msg is not None and state.final_answer_override is None:
                msg["text"] = "".join(state.answer_chunks)
        orch.ledgers.save(sid, session_root, ledger)
        state.last_persist = time.monotonic()


async def _finalize_turn(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    turn_id: str,
    session_root: Path,
    ws: SessionWorkspace,
    ctx: AdapterContext,
    turn_meta: dict[str, Any],
    state: _TurnStreamState,
) -> None:
    if ctx.mcp_config is not None:
        ctx.mcp_config.cleanup()

    # Stop any still-running dynamic subagents BEFORE reloading the final authoritative ledger
    # so all subagent steps, sources, file attributions, and collaboration_meta are preserved.
    sub_session = orch._turn_subagents.pop(turn_id, None)
    if sub_session is not None:
        await sub_session.cancel_all()

    ledger = orch.ledgers.load(sid, session_root)

    # Scan final workspace artifacts so partial or completed outputs are always preserved.
    _scan_workspace_diff(orch, sid, ws, ledger, state)
    ledger["workspace_files"] = ws.list_files()

    # Mark unfinished steps cleanly without deleting partial progress.
    for step in ledger["steps"]:
        if step.get("turn_id") == turn_id and step.get("status") == "running":
            step["status"] = "cancelled" if state.final_status == "cancelled" else "failed"
    if state.final_status in {"cancelled", "failed"}:
        for p in ledger["plan"]:
            if p.get("turn_id") == turn_id and p.get("status") == "in_progress":
                p["status"] = "failed"

    duration_ms = max(0, int((time.monotonic() - state.started_mono) * 1000))
    turn_meta["status"] = state.final_status
    turn_meta["duration_ms"] = duration_ms
    turn_meta["token_usage"] = copy.deepcopy(state.token_usage)
    if state.error_message:
        turn_meta["error"] = state.error_message
    elif state.final_status == "completed":
        turn_meta.pop("error", None)

    if sub_session is not None:
        cm_dyn = turn_meta.get("collaboration_meta")
        if isinstance(cm_dyn, dict) and cm_dyn.get("branches"):
            cm_dyn["stage"] = "completed"
            cm_dyn["synthesis_status"] = (
                "completed" if state.final_status == "completed" else state.final_status
            )
            if isinstance(cm_dyn.get("lead"), dict):
                cm_dyn["lead"]["status"] = state.final_status
                cm_dyn["lead"]["elapsed_ms"] = duration_ms
            turn_meta["collaboration_meta"] = copy.deepcopy(cm_dyn)
            turn_meta["token_usage"] = sum_token_usage(
                turn_meta.get("token_usage"), sub_session.total_usage()
            )

    _update_turn_record(ledger, turn_id, turn_meta)

    final_text = (
        state.final_answer_override
        if state.final_answer_override is not None
        else "".join(state.answer_chunks)
    )
    if final_text and ledger.get("sources"):
        reconciled = reconcile_report_citations(
            final_text,
            ledger["sources"],
            ledger=ledger,
            turn_id=turn_id,
            workspace_files=ledger.get("workspace_files"),
        )
        final_text = reconciled.text
    msg = _find_assistant_msg(ledger, turn_id)
    if msg is not None:
        msg["text"] = final_text
        msg["streaming"] = False
        msg["turn_meta"] = copy.deepcopy(turn_meta)
        if isinstance(turn_meta.get("collaboration_meta"), dict):
            msg["collaboration_meta"] = copy.deepcopy(turn_meta["collaboration_meta"])

    if final_text:
        final_tl = upsert_timeline_item(
            ledger,
            item_id=f"tl-final-{turn_id}",
            turn_id=turn_id,
            item_type="final_answer",
            kind="final_answer",
            status="completed" if state.final_status == "completed" else "failed",
            summary=final_text.splitlines()[0][:200],
            duration_ms=duration_ms,
        )
        orch._publish(sid, "timeline", copy.deepcopy(final_tl))

    if state.final_status == "completed":
        ledger["last_executed_harness_id"] = ctx.harness_id

    orch.ledgers.save(sid, session_root, ledger)
    row = orch.store.session(sid)
    row["status"] = state.final_status
    row["updated_at"] = time.time()
    orch.store.save()

    orch._active_turns.pop(sid, None)
    orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
    end_payload = {
        "session_id": sid,
        "turn_id": turn_id,
        "status": state.final_status,
        "error": state.error_message,
        "turn_meta": copy.deepcopy(turn_meta),
    }
    orch._publish(sid, "turn_end", copy.deepcopy(end_payload))
    orch._publish_snapshot(sid)
    if bool(ledger.get("notify_on_complete", False)) and state.final_status in {
        "completed",
        "failed",
    }:
        notify_channels = [
            str(c).strip()
            for c in (ledger.get("notify_channel_ids") or [])
            if isinstance(c, str) and str(c).strip()
        ]
        if notify_channels:
            await orch._maybe_dispatch_completion_notification(
                session_id=sid,
                title=str(row.get("title") or "FinGPT 研究会话"),
                summary=(final_text or state.error_message or "").strip()[:500],
                status=state.final_status,
                channel_ids=notify_channels,
                harness_name=str(turn_meta.get("harness_name") or ctx.harness_name),
                model=str(turn_meta.get("model") or ctx.model),
            )
    orch._publish(sid, "done", copy.deepcopy(end_payload))


async def run_single_harness_turn(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    turn_id: str,
    adapter: HarnessAdapter,
    ctx: AdapterContext,
    turn_meta: dict[str, Any],
    *,
    fallback_adapter: HarnessAdapter | None = None,
) -> None:
    """Execute one single-harness streaming turn with ACP->CLI fallback and deterministic finalization."""
    session_root = orch.store.directory(sid)
    ws = orch._workspace(sid)
    started_mono = time.monotonic()
    state = _TurnStreamState(
        before_snap=ws.snapshot(),
        started_mono=started_mono,
        last_persist=started_mono,
    )

    async def _consume(active_adapter: HarnessAdapter) -> None:
        async for ev in active_adapter.stream_turn(ctx):
            kind = ev.kind
            data = ev.data
            if kind == "answer_delta":
                chunk = str(data.get("text") or "")
                if chunk:
                    state.emitted_visible_output = True
                    state.answer_chunks.append(chunk)
                    orch._publish(sid, "delta", {"turn_id": turn_id, "text": chunk})
                    now_mono = time.monotonic()
                    if now_mono - state.last_persist >= 0.3:
                        ledger = orch.ledgers.load(sid, session_root)
                        msg = _find_assistant_msg(ledger, turn_id)
                        if msg is not None:
                            msg["text"] = "".join(state.answer_chunks)
                        orch.ledgers.save(sid, session_root, ledger)
                        state.last_persist = now_mono
                continue
            _handle_discrete_event(
                orch,
                sid,
                turn_id,
                session_root,
                ws,
                ctx,
                turn_meta,
                kind,
                data,
                state,
            )

    try:
        try:
            await _consume(adapter)
        except AcpHandshakeError as exc:
            if (
                fallback_adapter is not None
                and ctx.preferred_transport == "auto"
                and not state.emitted_visible_output
            ):
                log.warning(
                    "fingpt_acp_fallback_to_cli",
                    session_id=sid,
                    turn_id=turn_id,
                    harness_id=ctx.harness_id,
                    reason=str(exc)[:300],
                )
                turn_meta["transport_used"] = "cli"
                ledger_fb = orch.ledgers.load(sid, session_root)
                _update_turn_record(ledger_fb, turn_id, turn_meta)
                orch.ledgers.save(sid, session_root, ledger_fb)
                orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
                active_ref = orch._active_turns.get(sid)
                if active_ref is not None:
                    active_ref.adapter = fallback_adapter
                await _consume(fallback_adapter)
            else:
                raise

        active_ref = orch._active_turns.get(sid)
        if active_ref is not None and active_ref.cancel_requested:
            state.final_status = "cancelled"
        elif state.had_error:
            state.final_status = "failed"
        else:
            state.final_status = "completed"

    except asyncio.CancelledError:
        state.final_status = "cancelled"
        log.info("fingpt_external_turn_cancelled", session_id=sid, turn_id=turn_id)
    except Exception as exc:  # noqa: BLE001 - background turn boundary
        state.final_status = "failed"
        state.error_message = str(exc)[:1000] or type(exc).__name__
        log.warning(
            "fingpt_external_turn_failed",
            session_id=sid,
            turn_id=turn_id,
            error_type=type(exc).__name__,
        )
        ledger_err = orch.ledgers.load(sid, session_root)
        upsert_step(
            ledger_err,
            step_id=f"error-{turn_id}",
            turn_id=turn_id,
            kind="step",
            title="执行失败",
            status="failed",
            summary=state.error_message,
        )
        orch.ledgers.save(sid, session_root, ledger_err)
        orch._publish(sid, "error", {"turn_id": turn_id, "message": state.error_message})
    finally:
        await _finalize_turn(orch, sid, turn_id, session_root, ws, ctx, turn_meta, state)
