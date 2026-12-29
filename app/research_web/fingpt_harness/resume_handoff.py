"""FinGPT External Harness cross-review, branch rerun, stop, steer, checkpoint resume, and teardown flows."""

from __future__ import annotations

import asyncio
import copy
import time
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from core.observability import get_logger

from .branch_rerun import resolve_branch_rerun_target, run_branch_rerun
from .cross_review import (
    build_cross_review_instructions,
    build_cross_review_meta,
    build_cross_review_prompt,
    normalize_cross_review_perspective,
    resolve_cross_review_target,
    run_cross_review_turn,
)
from .event_bus import _ActiveTurn
from .events import (
    VALID_MODES,
    HarnessRuntimeError,
    build_turn_meta,
    empty_token_usage,
    normalize_harness_display_name,
    resolve_mode_and_deep_research,
    upsert_step,
    upsert_timeline_item,
    validate_as_of_date,
)
from .harness_resolution import select_turn_adapter
from .notes import parse_workspace_todo
from .prompt_builder import (
    build_adapter_context,
    build_branch_rerun_skills_block,
    build_checkpoint_resume_prefix,
    build_steer_prefix,
)
from .workspace import mode_permission_policy

if TYPE_CHECKING:
    from .orchestrator import FinGPTHarnessOrchestrator

log = get_logger(__name__)


async def start_cross_review_flow(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    target_turn_id: str | None = None,
    reviewer_harness_id: str,
    reviewer_model: str | None = None,
    reviewer_reasoning_effort: str | None = None,
    perspective: str = "comprehensive",
    instructions: str | None = None,
) -> tuple[str, int]:
    """Start an independent one-click Cross-Review / Red-Team turn without mutating prior turns."""
    orch._check_access()
    row = orch._assert_external_session_row(sid)
    existing = orch._active_turns.get(sid)
    if existing is not None and not existing.task.done():
        raise HarnessRuntimeError("当前会话已有运行中的轮次", "session_busy", 409)

    persp_key, persp_label, persp_focus = normalize_cross_review_perspective(perspective)
    reviewer_spec = orch._resolve_harness_spec(
        reviewer_harness_id,
        model=reviewer_model,
        reasoning_effort=reviewer_reasoning_effort,
        require_ready=True,
    )

    session_root = orch.store.directory(sid)
    ws = orch._workspace(sid)
    ledger = orch.ledgers.load(sid, session_root)
    target_turn, target_msg = resolve_cross_review_target(
        ledger,
        target_turn_id=target_turn_id,
    )
    target_report_text = str(target_msg.get("text") or "").strip()

    effective_transport = str(reviewer_spec.get("effective_transport") or "cli").lower()
    preferred_transport = str(reviewer_spec.get("preferred_transport") or "auto").lower()
    adapter, fallback_adapter, transport_used = select_turn_adapter(
        reviewer_spec,
        acp_pool=orch.acp_pool,
        adapter_factory=orch._adapter_factory,
    )
    assert adapter is not None

    turn_id = f"review-{uuid4().hex[:12]}"
    review_artifact_dir = f"artifacts/review/{turn_id}"
    ws.ensure_artifact_subdir(review_artifact_dir)

    reviewer_name = normalize_harness_display_name(reviewer_spec.get("name") or reviewer_spec["id"])
    agent_label = f"独立复核 · {reviewer_name}"
    cross_review_meta = build_cross_review_meta(
        target_turn=target_turn,
        reviewer_spec=reviewer_spec,
        perspective=persp_key,
        perspective_label=persp_label,
        instructions=instructions,
    )
    effective_mode = str(row.get("research_mode") or "deep")
    if effective_mode not in VALID_MODES:
        effective_mode = "deep"
    effective_as_of = row.get("as_of")
    all_files = ws.list_files()

    review_instructions = build_cross_review_instructions(
        workspace_dir=ws.root,
        review_artifact_dir=review_artifact_dir,
        perspective_label=persp_label,
        perspective_focus=persp_focus,
        as_of=effective_as_of,
    )
    review_prompt = build_cross_review_prompt(
        target_turn=target_turn,
        target_report_text=target_report_text,
        sources=ledger.get("sources", []),
        workspace_files=all_files,
        perspective_label=persp_label,
        perspective_focus=persp_focus,
        review_artifact_dir=review_artifact_dir,
        instructions=instructions,
        as_of=effective_as_of,
    )

    now = time.time()
    turn_meta = build_turn_meta(
        turn_id=turn_id,
        harness_id=reviewer_spec["id"],
        harness_name=reviewer_name,
        model=reviewer_spec["effective_model"],
        reasoning_effort=reviewer_spec["effective_reasoning_effort"],
        transport_used=transport_used,
        mode=effective_mode,
        status="running",
        resumed_native=False,
        handoff_applied=True,
        duration_ms=None,
        token_usage=empty_token_usage(),
        turn_kind="cross_review",
        cross_review_meta=cross_review_meta,
    )
    # Append ONLY new turn + independent assistant message (NO user bubble, ZERO mutation to target turn).
    ledger["turns"].append(turn_meta)
    ledger["messages"].append(
        {
            "id": f"assistant-{turn_id}",
            "turn_id": turn_id,
            "role": "assistant",
            "text": "",
            "streaming": True,
            "turn_kind": "cross_review",
            "cross_review_meta": copy.deepcopy(cross_review_meta),
            "created_at": now,
        }
    )
    review_milestone = upsert_timeline_item(
        ledger,
        item_id=f"tl-review-start-{turn_id}",
        turn_id=turn_id,
        item_type="system_milestone",
        kind="cross_review",
        status="info",
        summary=f"启动{agent_label}（{persp_label}）",
        detail=(str(instructions or "").strip()[:600] or None),
        agent_label=agent_label,
        harness_id=reviewer_spec["id"],
        model_id=reviewer_spec["effective_model"],
    )
    orch.ledgers.save(sid, session_root, ledger)

    # Keep row["harness_id"] / row["model"] intact so primary session binding is never overwritten.
    row["status"] = "running"
    row["updated_at"] = now
    orch.store.save()

    mcp_config = orch.mcp_bridge.prepare_turn_config(
        session_root=session_root,
        session_id=sid,
        turn_id=turn_id,
        harness_id=reviewer_spec["id"],
        as_of=effective_as_of,
    )
    ctx = build_adapter_context(
        session_id=sid,
        turn_id=turn_id,
        spec=reviewer_spec,
        harness_name=reviewer_name,
        mode="deep",
        prompt=review_prompt,
        system_instructions=review_instructions,
        workspace_dir=ws.root,
        policy=mode_permission_policy("deep"),
        mcp_config=mcp_config,
        resume_session_id=None,
        preferred_transport=preferred_transport,
        effective_transport=effective_transport,
        stop_grace_seconds=orch.stop_grace_seconds,
    )

    # Capture watermark BEFORE publishing turn_meta so SSE first packet is turn_meta.
    start_after_seq = orch._last_event_seq(sid)
    orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
    orch._publish(sid, "timeline", copy.deepcopy(review_milestone))

    task = asyncio.create_task(
        run_cross_review_turn(
            orch,
            sid=sid,
            turn_id=turn_id,
            adapter=adapter,
            ctx=ctx,
            turn_meta=turn_meta,
            cross_review_meta=cross_review_meta,
            agent_label=agent_label,
            fallback_adapter=fallback_adapter,
        ),
        name=f"fingpt-cross-review-{sid[:8]}-{turn_id}",
    )
    orch._active_turns[sid] = _ActiveTurn(
        session_id=sid,
        turn_id=turn_id,
        harness_id=reviewer_spec["id"],
        adapter=adapter,
        task=task,
    )
    orch._publish_snapshot(sid)
    log.info(
        "fingpt_cross_review_started",
        session_id=sid,
        turn_id=turn_id,
        target_turn_id=target_turn["turn_id"],
        reviewer_harness_id=reviewer_spec["id"],
        perspective=persp_key,
    )
    return turn_id, start_after_seq


async def start_branch_rerun_flow(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    branch_id: str,
    turn_id: str | None = None,
    instruction: str | None = None,
    refresh_synthesis: bool = True,
) -> tuple[str, int]:
    """Re-execute a single chapter/worker branch and optionally refresh lead synthesis."""
    orch._check_access()
    if sid not in orch.store.data.get("sessions", {}):
        raise HarnessRuntimeError("研究会话不存在", "session_not_found", 404)
    row = orch._assert_external_session_row(sid)
    existing = orch._active_turns.get(sid)
    if existing is not None and not existing.task.done():
        raise HarnessRuntimeError("当前会话已有运行中的轮次", "session_busy", 409)

    session_root = orch.store.directory(sid)
    ledger = orch.ledgers.load(sid, session_root)
    for prior_turn in ledger.get("turns", []):
        if isinstance(prior_turn, dict) and prior_turn.get("status") == "running":
            prior_turn["status"] = "cancelled"
    for prior_msg in ledger.get("messages", []):
        if isinstance(prior_msg, dict) and prior_msg.get("streaming"):
            prior_msg["streaming"] = False
    target_turn, target_branch, _ = resolve_branch_rerun_target(
        ledger,
        branch_id=branch_id,
        turn_id=turn_id,
    )
    target_turn_id = str(target_turn["turn_id"])
    canonical_branch_id = str(target_branch["collab_branch_id"])

    cm = target_turn.get("collaboration_meta") or {}
    lead_meta = cm.get("lead") if isinstance(cm.get("lead"), dict) else {}

    branch_hid = str(
        target_branch.get("harness_id")
        or target_turn.get("harness_id")
        or row.get("harness_id")
        or ""
    ).strip()
    branch_model = (
        str(
            target_branch.get("model_id") or target_turn.get("model") or row.get("model") or ""
        ).strip()
        or None
    )
    branch_effort = target_turn.get("reasoning_effort") or row.get("reasoning_effort")
    branch_spec = orch._resolve_harness_spec(
        branch_hid,
        model=branch_model,
        reasoning_effort=branch_effort,
        require_ready=True,
    )

    lead_hid = str(
        lead_meta.get("harness_id")
        or target_turn.get("harness_id")
        or row.get("harness_id")
        or branch_hid
    ).strip()
    lead_model = (
        str(lead_meta.get("model_id") or target_turn.get("model") or row.get("model") or "").strip()
        or None
    )
    lead_spec = orch._resolve_harness_spec(
        lead_hid,
        model=lead_model,
        reasoning_effort=branch_effort,
        require_ready=True,
    )

    effective_mode, effective_deep = resolve_mode_and_deep_research(
        mode=target_turn.get("mode") or row.get("research_mode") or "agent",
        deep_research=target_turn.get("deep_research"),
        default_mode="agent",
        default_deep=True,
    )
    effective_as_of = row.get("as_of")
    pinned_ids = orch._normalize_skill_id_list(row.get("pinned_skills"))
    skill_records = orch._resolve_skill_records(pinned_ids)
    explicit_skills_block = (
        build_branch_rerun_skills_block(skill_records, workspace_root=orch._workspace(sid).root)
        if skill_records
        else ""
    )

    now = time.time()
    row["status"] = "running"
    row["updated_at"] = now
    orch.store.save()

    start_after_seq = orch._last_event_seq(sid)
    task = asyncio.create_task(
        run_branch_rerun(
            orch,
            sid=sid,
            target_turn_id=target_turn_id,
            branch_id=canonical_branch_id,
            branch_spec=branch_spec,
            lead_spec=lead_spec,
            instruction=instruction,
            refresh_synthesis=bool(refresh_synthesis),
            effective_mode=effective_mode,
            effective_deep=effective_deep,
            effective_as_of=effective_as_of,
            explicit_skills_block=explicit_skills_block,
        ),
        name=f"fingpt-branch-rerun-{sid[:8]}-{canonical_branch_id}",
    )
    orch._active_turns[sid] = _ActiveTurn(
        session_id=sid,
        turn_id=target_turn_id,
        harness_id=branch_spec["id"],
        adapter=None,
        task=task,
    )
    log.info(
        "fingpt_branch_rerun_started",
        session_id=sid,
        turn_id=target_turn_id,
        branch_id=canonical_branch_id,
        refresh_synthesis=bool(refresh_synthesis),
        has_instruction=bool(str(instruction or "").strip()),
    )
    return target_turn_id, start_after_seq


async def stop_turn_flow(orch: FinGPTHarnessOrchestrator, sid: str) -> dict[str, Any]:
    """Stop active turn cleanly (SIGTERM -> SIGKILL all process groups) while preserving partial artifacts."""
    orch._check_access()
    orch._assert_external_session_row(sid)
    active = orch._active_turns.get(sid)
    if active is None or active.task.done():
        snap = orch.detail(sid)
        return {
            "session_id": sid,
            "stopped": False,
            "status": snap["status"],
            "session": snap,
        }

    active.cancel_requested = True
    sub_session = orch._turn_subagents.get(active.turn_id)
    if sub_session is not None:
        await sub_session.cancel_all()
    adapters = active.all_adapters()
    if adapters:
        await asyncio.gather(
            *(ad.stop(grace_seconds=orch.stop_grace_seconds) for ad in adapters),
            return_exceptions=True,
        )
    for sub_task in list(active.sub_tasks):
        if not sub_task.done():
            sub_task.cancel()
    if not active.task.done():
        active.task.cancel()
    try:
        await asyncio.wait_for(asyncio.shield(active.task), timeout=orch.stop_grace_seconds + 3.0)
    except (asyncio.CancelledError, TimeoutError):
        pass

    snap = orch.detail(sid)
    return {
        "session_id": sid,
        "stopped": True,
        "status": snap["status"],
        "session": snap,
    }


async def steer_turn_flow(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    instruction: str,
    mode: str | None = None,
    deep_research: bool | None = None,
    harness_id: str | None = None,
    model: str | None = None,
    reasoning_effort: str | None = None,
    as_of: str | None = None,
    selected_input_files: list[str] | None = None,
    selected_skills: list[str] | None = None,
    focus_selection: dict[str, Any] | None = None,
    focus_selections: list[dict[str, Any]] | None = None,
    inline_tokens: list[dict[str, Any]] | None = None,
) -> tuple[str, int]:
    """Interrupt active turn (preserving partial progress/files), record steered step, and start continuation turn."""
    orch._check_access()
    orch._assert_external_session_row(sid)
    clean_instruction = str(instruction or "").strip()
    if not clean_instruction:
        raise HarnessRuntimeError("纠偏指令不能为空", "empty_steer_instruction", 422)
    validated_as_of = validate_as_of_date(as_of)

    prev_active = orch._active_turns.get(sid)
    interrupted_turn_id = (
        prev_active.turn_id if prev_active is not None and not prev_active.task.done() else None
    )
    if interrupted_turn_id is not None:
        await orch.stop_turn(sid)

    ws = orch._workspace(sid)
    if selected_input_files is not None:
        selected_set = {str(p).strip() for p in selected_input_files if str(p).strip()}
        for item in ws.list_input_files():
            rel = str(item.get("path") or "")
            want = rel in selected_set
            if bool(item.get("included_in_turn", True)) != want:
                ws.set_input_included(rel, want)

    session_root = orch.store.directory(sid)
    ledger = orch.ledgers.load(sid, session_root)
    for prior_turn in ledger.get("turns", []):
        if isinstance(prior_turn, dict) and prior_turn.get("status") == "running":
            prior_turn["status"] = "cancelled"
    for prior_msg in ledger.get("messages", []):
        if isinstance(prior_msg, dict) and prior_msg.get("streaming"):
            prior_msg["streaming"] = False

    # Capture replay watermark before emitting the steered step and starting the new turn.
    start_after_seq = orch._last_event_seq(sid)
    steered_step = upsert_step(
        ledger,
        step_id=f"steered-{uuid4().hex[:10]}",
        turn_id=interrupted_turn_id or "steer",
        kind="steered",
        title="用户中途纠偏",
        status="completed",
        summary=clean_instruction[:600],
    )
    steered_tl = upsert_timeline_item(
        ledger,
        item_id=f"tl-{steered_step['id']}",
        turn_id=interrupted_turn_id or "steer",
        item_type="system_milestone",
        kind="steer",
        status="info",
        summary=f"中途纠偏：{clean_instruction[:200]}",
        detail=clean_instruction[:600],
    )
    orch.ledgers.save(sid, session_root, ledger)
    orch._publish(
        sid,
        "steered",
        {
            "session_id": sid,
            "interrupted_turn_id": interrupted_turn_id,
            "instruction": clean_instruction,
            "step": copy.deepcopy(steered_step),
        },
    )
    orch._publish(sid, "timeline", copy.deepcopy(steered_tl))

    partial_steps = [
        s
        for s in ledger.get("steps", [])
        if isinstance(s, dict)
        and interrupted_turn_id
        and s.get("turn_id") == interrupted_turn_id
        and s.get("kind") != "steered"
    ]
    steering_prefix = build_steer_prefix(
        clean_instruction,
        partial_steps=partial_steps,
        workspace_files=ws.list_files(),
    )

    started = await orch.start_turn(
        sid,
        prompt=clean_instruction,
        harness_id=harness_id,
        model=model,
        reasoning_effort=reasoning_effort,
        mode=mode,
        deep_research=deep_research,
        as_of=validated_as_of,
        selected_skills=selected_skills,
        focus_selection=focus_selection,
        focus_selections=focus_selections,
        inline_tokens=inline_tokens,
        force_handoff=True,
        steering_prefix=steering_prefix,
        is_steer=True,
    )
    new_turn_id = str(started["turn_id"])
    log.info(
        "fingpt_external_turn_steered",
        session_id=sid,
        interrupted_turn_id=interrupted_turn_id,
        new_turn_id=new_turn_id,
    )
    return new_turn_id, start_after_seq


async def resume_turn_flow(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    harness_id: str | None = None,
    model: str | None = None,
    reasoning_effort: str | None = None,
    mode: str | None = None,
    deep_research: bool | None = None,
    instruction: str | None = None,
    selected_skills: list[str] | None = None,
) -> tuple[str, int]:
    """Resume an interrupted/failed session from its latest checkpoint (same harness or switched harness)."""
    orch._check_access()
    row = orch._assert_external_session_row(sid)
    active = orch._active_turns.get(sid)
    if active is not None and not active.task.done():
        raise HarnessRuntimeError("当前会话仍在运行中，无需断点续跑", "session_busy", 409)

    session_root = orch.store.directory(sid)
    ws = orch._workspace(sid)
    ledger = orch.ledgers.load(sid, session_root)
    all_files = ws.list_files()
    todo_progress = parse_workspace_todo(ws, all_files=all_files)

    target_hid = harness_id or row.get("harness_id") or ""
    last_exec_hid = str(ledger.get("last_executed_harness_id") or "").strip()
    if not last_exec_hid:
        for prior_t in reversed(ledger.get("turns", [])):
            if isinstance(prior_t, dict) and prior_t.get("harness_id"):
                last_exec_hid = str(prior_t.get("harness_id") or "").strip()
                break
    switched = bool(target_hid and last_exec_hid and target_hid != last_exec_hid)
    target_spec = orch._resolve_harness_spec(
        target_hid,
        model=model if model is not None else (None if switched else row.get("model")),
        reasoning_effort=(
            reasoning_effort
            if reasoning_effort is not None
            else (None if switched else row.get("reasoning_effort"))
        ),
        require_ready=True,
    )
    target_name = normalize_harness_display_name(target_spec.get("name") or target_spec["id"])

    clean_instruction = str(instruction or "").strip()
    last_user_prompt = ""
    for msg in reversed(ledger.get("messages", [])):
        if isinstance(msg, dict) and msg.get("role") == "user":
            text = str(msg.get("text") or "").strip()
            if text and not text.startswith("请从中断检查点继续完成上述研究任务："):
                last_user_prompt = text
                break
    resume_prompt = clean_instruction or (
        f"请从中断检查点继续完成上述研究任务：{last_user_prompt[:300]}"
        if last_user_prompt
        else "请从当前会话检查点继续完成未完成的研究任务并输出完整报告。"
    )

    checkpoint_prefix = build_checkpoint_resume_prefix(
        ledger,
        all_files,
        todo_progress=todo_progress,
        instruction=clean_instruction or None,
        switched_harness_name=target_name if switched else None,
    )

    start_after_seq = orch._last_event_seq(sid)
    resume_milestone = upsert_timeline_item(
        ledger,
        item_id=f"tl-resume-{uuid4().hex[:8]}",
        turn_id="resume",
        item_type="system_milestone",
        kind="resume",
        status="info",
        summary=(
            f"切换底座从断点续跑 · {target_name}" if switched else f"从断点续跑 · {target_name}"
        ),
        detail=clean_instruction[:600] if clean_instruction else None,
    )
    orch.ledgers.save(sid, session_root, ledger)
    orch._publish(sid, "timeline", copy.deepcopy(resume_milestone))

    started = await orch.start_turn(
        sid,
        prompt=resume_prompt,
        harness_id=target_spec["id"],
        model=target_spec["effective_model"] or None,
        reasoning_effort=target_spec["effective_reasoning_effort"] or None,
        mode=mode,
        deep_research=deep_research,
        selected_skills=selected_skills,
        force_handoff=True,
        steering_prefix=checkpoint_prefix,
        silent_user_message=not bool(clean_instruction),
    )
    new_turn_id = str(started["turn_id"])
    log.info(
        "fingpt_external_turn_resumed",
        session_id=sid,
        new_turn_id=new_turn_id,
        harness_id=target_spec["id"],
        switched=switched,
    )
    return new_turn_id, start_after_seq


async def close_orchestrator_flow(orch: FinGPTHarnessOrchestrator) -> None:
    """Terminate all running external harness subprocess groups cleanly on shutdown."""
    running = list(orch._active_turns.values())
    for item in running:
        item.cancel_requested = True
        adapters = item.all_adapters()
        if adapters:
            await asyncio.gather(
                *(ad.stop(grace_seconds=1.0) for ad in adapters),
                return_exceptions=True,
            )
        for sub_task in list(item.sub_tasks):
            if not sub_task.done():
                sub_task.cancel()
        if not item.task.done():
            item.task.cancel()
    if running:
        await asyncio.gather(*(item.task for item in running), return_exceptions=True)
    orch._active_turns.clear()
    multi_dir = getattr(orch, "_multi_asset_directory", None)
    if multi_dir is not None:
        await multi_dir.close()
    await orch.acp_pool.close_all()
