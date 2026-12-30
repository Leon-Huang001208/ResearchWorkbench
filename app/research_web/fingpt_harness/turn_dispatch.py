"""FinGPT External Harness turn dispatch: material attachment, collab, outline-parallel, and single-harness launch."""

from __future__ import annotations

import asyncio
import copy
import time
from pathlib import Path
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from core.observability import get_logger

from ..store import StoreError
from .collaboration import (
    build_initial_collaboration_meta,
    run_collaboration_turn,
    validate_collaboration_config,
)
from .compare_prefetch import normalize_compare_options, run_compare_prefetch
from .event_bus import _ActiveTurn
from .events import (
    HarnessRuntimeError,
    append_source,
    build_turn_meta,
    empty_token_usage,
    normalize_focus_selections,
    normalize_harness_display_name,
    normalize_inline_tokens,
    normalize_referenced_materials,
    normalize_referenced_tickers,
    resolve_mode_and_deep_research,
    upsert_timeline_item,
    validate_as_of_date,
)
from .harness_resolution import select_turn_adapter
from .prompt_builder import (
    build_adapter_context,
    build_explicit_skills_contract,
    build_mode_instructions,
    build_outline_single_agent_instruction,
    compose_turn_prompt,
)
from .subagents import (
    MAX_CONCURRENT_SUBAGENTS,
    TurnSubagentSession,
    normalize_confirmed_outline,
    partition_outline_chapters,
    run_confirmed_outline_turn,
)
from .workspace import SessionWorkspace, mode_permission_policy

if TYPE_CHECKING:
    from .orchestrator import FinGPTHarnessOrchestrator

log = get_logger(__name__)


async def _attach_referenced_materials(
    orch: FinGPTHarnessOrchestrator,
    ws: SessionWorkspace,
    norm_materials: list[dict[str, Any]],
    *,
    request: Any = None,
) -> list[dict[str, Any]]:
    """Validate workspace files and freeze referenced knowledge/report materials before turn start."""
    attached_materials: list[dict[str, Any]] = []
    if not norm_materials:
        return attached_materials

    trusted_root = ws.root.resolve(strict=True)
    for mat in norm_materials:
        stype = mat["source_type"]
        if stype == "session_file":
            rel_raw = str(mat.get("path") or mat.get("id") or "").strip()
            target = ws.resolve_safe_path(rel_raw, must_exist=True)
            rel_posix = target.relative_to(trusted_root).as_posix()
            attached_materials.append(
                {
                    "source_type": "session_file",
                    "path": rel_posix,
                    "title": str(mat.get("title") or target.name),
                    "provider": "Workspace",
                    "source_id": mat["id"],
                }
            )
        else:
            req_app = getattr(request, "app", None)
            req_state = getattr(req_app, "state", None) if req_app is not None else None
            req_research = getattr(req_state, "research", None) if req_state is not None else None
            picker = orch.get_library_picker(
                research_service=orch._research_service or req_research
            )
            frozen = await picker.freeze_reference_to_workspace(
                ws,
                source_type=stype,
                source_id=mat["id"],
                version=mat.get("version"),
                title=mat.get("title"),
                request=request,
            )
            reg_item = ws.register_reference_metadata(frozen)
            attached_materials.append(
                {
                    "source_type": stype,
                    "path": reg_item["path"],
                    "title": str(reg_item.get("title") or mat.get("title") or mat["id"]),
                    "provider": "私有知识库" if stype == "knowledge" else "内部研报库",
                    "source_id": mat["id"],
                    "version": str(reg_item.get("version") or mat.get("version") or ""),
                    "workspace_item": reg_item,
                }
            )
    return attached_materials


def _record_explicit_skill_timeline(
    ledger: dict[str, Any],
    *,
    turn_id: str,
    active_skills_meta: list[dict[str, Any]],
) -> None:
    for sk_meta in active_skills_meta:
        upsert_timeline_item(
            ledger,
            item_id=f"tl-skill-{turn_id}-{sk_meta['id']}",
            turn_id=turn_id,
            item_type="action",
            kind="skill",
            status="completed",
            summary=f"调用技能 · {sk_meta['name']}",
            detail=(
                f"已挂载配套参考文件：{', '.join(sk_meta['asset_paths'])}"
                if sk_meta.get("asset_paths")
                else "已注入技能指令契约"
            ),
            tool_name="get_skill_guide",
            inner_tool_name="get_skill_guide",
            skill_id=sk_meta["id"],
            skill_name=sk_meta["name"],
        )


def _build_user_message_entry(
    *,
    turn_id: str,
    clean_prompt: str,
    now: float,
    norm_focus: dict[str, Any] | None = None,
    norm_focus_list: list[dict[str, Any]] | None = None,
    norm_inline_tokens: list[dict[str, Any]] | None = None,
    is_steer: bool = False,
) -> dict[str, Any]:
    entry: dict[str, Any] = {
        "id": f"user-{turn_id}",
        "turn_id": turn_id,
        "role": "user",
        "text": clean_prompt,
        "created_at": now,
    }
    if norm_focus is not None:
        entry["focus_selection"] = copy.deepcopy(norm_focus)
    if norm_focus_list:
        entry["focus_selections"] = copy.deepcopy(norm_focus_list)
    if norm_inline_tokens:
        entry["inline_tokens"] = copy.deepcopy(norm_inline_tokens)
    if is_steer:
        entry["is_steer"] = True
    return entry


def _launch_collaboration_turn(
    orch: FinGPTHarnessOrchestrator,
    *,
    sid: str,
    session_root: Path,
    ledger: dict[str, Any],
    turn_id: str,
    now: float,
    clean_prompt: str,
    composed_prompt: str,
    spec: dict[str, Any],
    transport_used: str,
    effective_mode: str,
    effective_deep: bool,
    effective_as_of: str | None,
    handoff_applied: bool,
    resolved_collab_workers: list[dict[str, Any]],
    active_skills_meta: list[dict[str, Any]],
    explicit_skills_block: str,
    norm_focus: dict[str, Any] | None,
    norm_focus_list: list[dict[str, Any]],
    norm_tickers: list[dict[str, Any]],
    norm_inline_tokens: list[dict[str, Any]],
    is_steer: bool,
    compare_mode: bool = False,
    compare_options: dict[str, Any] | None = None,
    compare_bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    collaboration_meta = build_initial_collaboration_meta(spec, resolved_collab_workers)
    turn_meta = build_turn_meta(
        turn_id=turn_id,
        harness_id=spec["id"],
        harness_name=spec.get("name") or spec["id"],
        model=spec["effective_model"],
        reasoning_effort=spec["effective_reasoning_effort"],
        transport_used=transport_used,
        mode=effective_mode,
        deep_research=effective_deep,
        plan_first=False,
        compare_mode=compare_mode,
        compare_options=compare_options,
        compare_bundle=compare_bundle,
        status="running",
        resumed_native=False,
        handoff_applied=handoff_applied,
        duration_ms=None,
        token_usage=empty_token_usage(),
        turn_kind="collaboration",
        collaboration_meta=collaboration_meta,
    )
    if active_skills_meta:
        turn_meta["active_skills"] = copy.deepcopy(active_skills_meta)
    if norm_focus is not None:
        turn_meta["focus_selection"] = copy.deepcopy(norm_focus)
    if norm_focus_list:
        turn_meta["focus_selections"] = copy.deepcopy(norm_focus_list)
    if norm_tickers:
        turn_meta["referenced_tickers"] = copy.deepcopy(norm_tickers)
    ledger["turns"].append(turn_meta)
    _record_explicit_skill_timeline(ledger, turn_id=turn_id, active_skills_meta=active_skills_meta)
    ledger["messages"].append(
        _build_user_message_entry(
            turn_id=turn_id,
            clean_prompt=clean_prompt,
            now=now,
            norm_focus=norm_focus,
            norm_focus_list=norm_focus_list,
            norm_inline_tokens=norm_inline_tokens,
            is_steer=is_steer,
        )
    )
    ledger["messages"].append(
        {
            "id": f"assistant-{turn_id}",
            "turn_id": turn_id,
            "role": "assistant",
            "text": "",
            "streaming": True,
            "turn_kind": "collaboration",
            "collaboration_meta": copy.deepcopy(collaboration_meta),
            "created_at": now,
        }
    )
    orch.ledgers.save(sid, session_root, ledger)

    task = asyncio.create_task(
        run_collaboration_turn(
            orch,
            sid=sid,
            turn_id=turn_id,
            user_prompt=clean_prompt,
            base_context_prompt=composed_prompt,
            lead_spec=spec,
            resolved_workers=resolved_collab_workers,
            turn_meta=turn_meta,
            collaboration_meta=collaboration_meta,
            effective_as_of=effective_as_of,
            explicit_skills_block=explicit_skills_block,
            deep_research=effective_deep,
        ),
        name=f"fingpt-collab-{sid[:8]}-{turn_id}",
    )
    orch._active_turns[sid] = _ActiveTurn(
        session_id=sid,
        turn_id=turn_id,
        harness_id=spec["id"],
        adapter=None,
        task=task,
    )
    detail_snapshot = orch._publish_snapshot(sid)
    orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
    log.info(
        "fingpt_collab_turn_started",
        session_id=sid,
        turn_id=turn_id,
        lead_harness_id=spec["id"],
        deep_research=effective_deep,
        worker_ids=[w["spec"]["id"] for w in resolved_collab_workers],
    )
    return {
        "session_id": sid,
        "turn_id": turn_id,
        "status": "running",
        "session": detail_snapshot,
    }


def _launch_confirmed_outline_turn(
    orch: FinGPTHarnessOrchestrator,
    *,
    sid: str,
    session_root: Path,
    ledger: dict[str, Any],
    turn_id: str,
    now: float,
    clean_prompt: str,
    composed_prompt: str,
    spec: dict[str, Any],
    transport_used: str,
    effective_mode: str,
    effective_deep: bool,
    effective_as_of: str | None,
    handoff_applied: bool,
    norm_outline: dict[str, Any],
    active_skills_meta: list[dict[str, Any]],
    explicit_skills_block: str,
    norm_tickers: list[dict[str, Any]],
    norm_inline_tokens: list[dict[str, Any]],
    is_steer: bool,
    compare_mode: bool = False,
    compare_options: dict[str, Any] | None = None,
    compare_bundle: dict[str, Any] | None = None,
) -> dict[str, Any]:
    lead_name = normalize_harness_display_name(spec.get("name") or spec["id"])
    initial_cm = {
        "enabled": True,
        "dispatch_mode": "outline_parallel",
        "max_concurrency": MAX_CONCURRENT_SUBAGENTS,
        "stage": "workers",
        "outline_chapters": list(norm_outline["chapters"]),
        "lead": {
            "harness_id": spec["id"],
            "harness_name": lead_name,
            "model_id": spec["effective_model"],
            "status": "running",
            "elapsed_ms": None,
            "usage": empty_token_usage(),
        },
        "branches": [],
    }
    turn_meta = build_turn_meta(
        turn_id=turn_id,
        harness_id=spec["id"],
        harness_name=spec.get("name") or spec["id"],
        model=spec["effective_model"],
        reasoning_effort=spec["effective_reasoning_effort"],
        transport_used=transport_used,
        mode=effective_mode,
        deep_research=effective_deep,
        plan_first=False,
        compare_mode=compare_mode,
        compare_options=compare_options,
        compare_bundle=compare_bundle,
        status="running",
        resumed_native=False,
        handoff_applied=handoff_applied,
        duration_ms=None,
        token_usage=empty_token_usage(),
        turn_kind="collaboration",
        collaboration_meta=initial_cm,
    )
    turn_meta["confirmed_outline"] = copy.deepcopy(norm_outline)
    if active_skills_meta:
        turn_meta["active_skills"] = copy.deepcopy(active_skills_meta)
    if norm_tickers:
        turn_meta["referenced_tickers"] = copy.deepcopy(norm_tickers)
    ledger["turns"].append(turn_meta)
    ledger["messages"].append(
        _build_user_message_entry(
            turn_id=turn_id,
            clean_prompt=clean_prompt,
            now=now,
            norm_inline_tokens=norm_inline_tokens,
            is_steer=is_steer,
        )
    )
    ledger["messages"].append(
        {
            "id": f"assistant-{turn_id}",
            "turn_id": turn_id,
            "role": "assistant",
            "text": "",
            "streaming": True,
            "turn_kind": "collaboration",
            "collaboration_meta": copy.deepcopy(initial_cm),
            "created_at": now,
        }
    )
    orch.ledgers.save(sid, session_root, ledger)

    task = asyncio.create_task(
        run_confirmed_outline_turn(
            orch,
            sid=sid,
            turn_id=turn_id,
            confirmed_outline=norm_outline,
            base_context_prompt=composed_prompt,
            lead_spec=spec,
            turn_meta=turn_meta,
            effective_mode=effective_mode,
            effective_deep=effective_deep,
            effective_as_of=effective_as_of,
            explicit_skills_block=explicit_skills_block,
            compare_mode=compare_mode,
            max_concurrency=MAX_CONCURRENT_SUBAGENTS,
        ),
        name=f"fingpt-outline-{sid[:8]}-{turn_id}",
    )
    orch._active_turns[sid] = _ActiveTurn(
        session_id=sid,
        turn_id=turn_id,
        harness_id=spec["id"],
        adapter=None,
        task=task,
    )
    detail_snapshot = orch._publish_snapshot(sid)
    orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
    log.info(
        "fingpt_outline_parallel_turn_started",
        session_id=sid,
        turn_id=turn_id,
        lead_harness_id=spec["id"],
        chapters=len(norm_outline["chapters"]),
        max_concurrency=MAX_CONCURRENT_SUBAGENTS,
    )
    return {
        "session_id": sid,
        "turn_id": turn_id,
        "status": "running",
        "session": detail_snapshot,
    }


async def start_turn_flow(
    orch: FinGPTHarnessOrchestrator,
    sid: str,
    *,
    prompt: str,
    harness_id: str | None = None,
    model: str | None = None,
    reasoning_effort: str | None = None,
    mode: str | None = None,
    deep_research: bool | None = None,
    plan_first: bool = False,
    compare_mode: bool = False,
    compare_options: dict[str, Any] | None = None,
    confirmed_outline: dict[str, Any] | None = None,
    as_of: str | None = None,
    include_work_notes: bool = False,
    work_notes: str | None = None,
    selected_skills: list[str] | None = None,
    pinned_skills: list[str] | None = None,
    focus_selection: dict[str, Any] | None = None,
    focus_selections: list[dict[str, Any]] | None = None,
    collaboration: dict[str, Any] | None = None,
    referenced_tickers: list[dict[str, Any]] | None = None,
    referenced_materials: list[dict[str, Any]] | None = None,
    inline_tokens: list[dict[str, Any]] | None = None,
    request: Any = None,
    force_handoff: bool = False,
    steering_prefix: str | None = None,
    silent_user_message: bool = False,
    is_steer: bool = False,
) -> dict[str, Any]:
    """Start one streaming external-harness turn (202 accepted)."""
    orch._check_access()
    clean_prompt = str(prompt or "").strip()
    if not clean_prompt:
        raise HarnessRuntimeError("问题不能为空", "empty_prompt", 422)

    validated_as_of = validate_as_of_date(as_of)

    row = orch._assert_external_session_row(sid)
    existing = orch._active_turns.get(sid)
    if existing is not None and not existing.task.done():
        raise HarnessRuntimeError("当前会话已有运行中的轮次", "session_busy", 409)

    effective_mode, effective_deep = resolve_mode_and_deep_research(
        mode,
        deep_research,
        default_mode=str(row.get("research_mode") or "quick"),
        default_deep=(
            row.get("deep_research") if isinstance(row.get("deep_research"), bool) else None
        ),
    )

    # Strictly validate explicit multi-harness collaboration BEFORE modifying session state.
    resolved_collab_workers = validate_collaboration_config(
        collaboration,
        effective_mode=effective_mode,
        resolve_harness_spec=orch._resolve_harness_spec,
    )

    target_harness_id = harness_id or row.get("harness_id") or ""
    target_model = model if model is not None else row.get("model")
    target_effort = (
        reasoning_effort if reasoning_effort is not None else row.get("reasoning_effort")
    )
    spec = orch._resolve_harness_spec(
        target_harness_id,
        model=target_model,
        reasoning_effort=target_effort,
        require_ready=True,
    )

    # Validate & attach referenced materials BEFORE switching session to running.
    norm_tickers = normalize_referenced_tickers(referenced_tickers)
    norm_materials = normalize_referenced_materials(referenced_materials)
    norm_inline_tokens = normalize_inline_tokens(inline_tokens)

    session_root = orch.store.directory(sid)
    ws = orch._workspace(sid)
    attached_materials = await _attach_referenced_materials(
        orch, ws, norm_materials, request=request
    )

    policy = mode_permission_policy(effective_mode)
    effective_transport = str(spec.get("effective_transport") or "cli").lower()
    preferred_transport = str(spec.get("preferred_transport") or "auto").lower()
    adapter, fallback_adapter, transport_used = select_turn_adapter(
        spec,
        acp_pool=orch.acp_pool,
        adapter_factory=orch._adapter_factory,
        skip_adapter=(resolved_collab_workers is not None),
    )

    # Update session active binding immediately.
    row["harness_id"] = spec["id"]
    row["harness_name"] = normalize_harness_display_name(spec.get("name") or spec["id"])
    row["model"] = spec["effective_model"]
    row["reasoning_effort"] = spec["effective_reasoning_effort"]
    row["research_mode"] = effective_mode
    row["harness_mode"] = effective_mode
    row["deep_research"] = effective_deep
    if validated_as_of is not None:
        row["as_of"] = validated_as_of
    if pinned_skills is not None:
        row["pinned_skills"] = orch._normalize_skill_id_list(pinned_skills)
    effective_as_of = validated_as_of if validated_as_of is not None else row.get("as_of")
    if row.get("title") in {"", "外置 Harness 研究", "新研究会话"}:
        row["title"] = clean_prompt.splitlines()[0][:60]
    row["status"] = "running"
    row["updated_at"] = time.time()
    orch.store.save()

    session_pinned = orch._normalize_skill_id_list(row.get("pinned_skills"))
    turn_selected = orch._normalize_skill_id_list(selected_skills)
    combined_skill_ids = orch._normalize_skill_id_list([*session_pinned, *turn_selected])
    resolved_skills = orch._resolve_skill_records(combined_skill_ids)
    explicit_skills_block, active_skills_meta = build_explicit_skills_contract(
        resolved_skills,
        pinned_set=set(session_pinned),
        ws=ws,
    )

    workspace_files, _, _ = ws.list_partitioned_files()
    included_inputs = ws.included_input_files()
    persisted_notes = orch.notes.load(sid, session_root)
    effective_work_notes: str | None = None
    if include_work_notes and work_notes and work_notes.strip():
        effective_work_notes = work_notes.strip()
    elif (
        persisted_notes.get("inject_to_context")
        and str(persisted_notes.get("content") or "").strip()
    ):
        effective_work_notes = str(persisted_notes["content"]).strip()

    ledger = orch.ledgers.load(sid, session_root)
    turn_id = f"turn-{uuid4().hex[:12]}"
    now = time.time()

    norm_focus_list = normalize_focus_selections(
        focus_selections,
        fallback_single=focus_selection,
    )
    norm_focus = norm_focus_list[0] if norm_focus_list else None
    acp_pool_alive = transport_used == "acp" and orch.acp_pool.has_alive((sid, spec["id"]))

    composed_prompt, resume_session_id, resumed_native, handoff_applied = compose_turn_prompt(
        clean_prompt=clean_prompt,
        ledger=ledger,
        ws=ws,
        workspace_files=workspace_files,
        included_inputs=included_inputs,
        effective_work_notes=effective_work_notes,
        effective_as_of=effective_as_of,
        spec=spec,
        adapter=adapter,
        resolved_collab_workers=resolved_collab_workers,
        acp_pool_alive=acp_pool_alive,
        force_handoff=force_handoff,
        steering_prefix=steering_prefix,
        norm_tickers=norm_tickers,
        attached_materials=attached_materials,
        norm_focus=norm_focus,
        norm_focus_list=norm_focus_list,
    )

    for mat_entry in attached_materials:
        if isinstance(mat_entry.get("workspace_item"), dict):
            orch._publish(sid, "workspace_file", copy.deepcopy(mat_entry["workspace_item"]))
        src_doc = append_source(
            ledger,
            turn_id=turn_id,
            source_kind="document",
            title=mat_entry["title"],
            provider=mat_entry["provider"],
            excerpt=f"引用材料：{mat_entry['path']}",
        )
        orch._publish(sid, "source", copy.deepcopy(src_doc))

    # Deterministic parallel DataHub prefetch for `/compare` Studio (non-plan turns).
    norm_compare_opts = normalize_compare_options(compare_options) if compare_mode else None
    compare_bundle: dict[str, Any] | None = None
    if compare_mode and not plan_first:
        req_app = getattr(request, "app", None)
        req_state = getattr(req_app, "state", None) if req_app is not None else None
        req_research = getattr(req_state, "research", None) if req_state is not None else None
        active_research = orch._research_service or req_research
        if active_research is not None:
            t_cmp = time.monotonic()
            try:
                prefetch_out = await asyncio.wait_for(
                    run_compare_prefetch(
                        research_service=active_research,
                        workspace=ws,
                        session_id=sid,
                        referenced_tickers=norm_tickers,
                        prompt=clean_prompt,
                        compare_options=norm_compare_opts,
                        as_of=effective_as_of,
                    ),
                    timeout=18.0,
                )
            except (TimeoutError, StoreError, OSError, ValueError, TypeError, RuntimeError) as exc:
                log.warning(
                    "fingpt_compare_prefetch_failed",
                    session_id=sid,
                    turn_id=turn_id,
                    error=str(exc),
                )
                prefetch_out = None
            if isinstance(prefetch_out, dict) and isinstance(
                prefetch_out.get("compare_bundle"), dict
            ):
                compare_bundle = prefetch_out["compare_bundle"]
                cmp_ms = int((time.monotonic() - t_cmp) * 1000)
                asset_names = [
                    str(a.get("name") or a.get("symbol") or "")
                    for a in (compare_bundle.get("assets") or [])
                    if isinstance(a, dict)
                ]
                dr = compare_bundle.get("date_range") or {}
                upsert_timeline_item(
                    ledger,
                    item_id=f"tl-compare-prefetch-{turn_id}",
                    turn_id=turn_id,
                    item_type="action",
                    kind="datahub",
                    status="completed",
                    summary=f"同口径并行预取 · {' vs '.join(asset_names[:4])}",
                    detail=(
                        f"{compare_bundle.get('window_label') or ''}（{dr.get('start') or '--'} ~ {dr.get('end') or '--'}，"
                        f"{dr.get('trading_days') or 0} 个对齐交易日）"
                    ),
                    tool_name="compare_prefetch",
                    inner_tool_name="compare_prefetch",
                    duration_ms=cmp_ms,
                )
                for src_entry in prefetch_out.get("sources") or []:
                    if not isinstance(src_entry, dict):
                        continue
                    rec = append_source(
                        ledger,
                        turn_id=turn_id,
                        source_kind="datahub",
                        title=str(src_entry.get("title") or "同口径对比数据"),
                        provider=str(src_entry.get("provider") or "DataHub"),
                        dataset_id=src_entry.get("dataset_id"),
                        excerpt=str(src_entry.get("excerpt") or ""),
                    )
                    orch._publish(sid, "source", copy.deepcopy(rec))
                prompt_block = str(prefetch_out.get("prompt_block") or "").strip()
                if prompt_block:
                    composed_prompt = (
                        f"{composed_prompt}\n\n{prompt_block}" if composed_prompt else prompt_block
                    )

    # Explicit multi-harness Collaboration path
    if resolved_collab_workers is not None:
        return _launch_collaboration_turn(
            orch,
            sid=sid,
            session_root=session_root,
            ledger=ledger,
            turn_id=turn_id,
            now=now,
            clean_prompt=clean_prompt,
            composed_prompt=composed_prompt,
            spec=spec,
            transport_used=transport_used,
            effective_mode=effective_mode,
            effective_deep=effective_deep,
            effective_as_of=effective_as_of,
            handoff_applied=handoff_applied,
            resolved_collab_workers=resolved_collab_workers,
            active_skills_meta=active_skills_meta,
            explicit_skills_block=explicit_skills_block,
            norm_focus=norm_focus,
            norm_focus_list=norm_focus_list,
            norm_tickers=norm_tickers,
            norm_inline_tokens=norm_inline_tokens,
            is_steer=is_steer,
            compare_mode=bool(compare_mode),
            compare_options=norm_compare_opts,
            compare_bundle=compare_bundle,
        )

    # Confirmed `/plan` outline deterministic parallel execution (default when deep_research=True)
    norm_outline = normalize_confirmed_outline(confirmed_outline)
    if (
        norm_outline is not None
        and effective_deep
        and not plan_first
        and len(partition_outline_chapters(norm_outline["chapters"])[0]) >= 2
    ):
        return _launch_confirmed_outline_turn(
            orch,
            sid=sid,
            session_root=session_root,
            ledger=ledger,
            turn_id=turn_id,
            now=now,
            clean_prompt=clean_prompt,
            composed_prompt=composed_prompt,
            spec=spec,
            transport_used=transport_used,
            effective_mode=effective_mode,
            effective_deep=effective_deep,
            effective_as_of=effective_as_of,
            handoff_applied=handoff_applied,
            norm_outline=norm_outline,
            active_skills_meta=active_skills_meta,
            explicit_skills_block=explicit_skills_block,
            norm_tickers=norm_tickers,
            norm_inline_tokens=norm_inline_tokens,
            is_steer=is_steer,
            compare_mode=bool(compare_mode),
            compare_options=norm_compare_opts,
            compare_bundle=compare_bundle,
        )

    # If structured confirmed_outline was sent with deep_research=False (or 1 chapter),
    # expand it into composed_prompt for the single agent while keeping user bubble compact.
    if norm_outline is not None:
        outline_instruction = build_outline_single_agent_instruction(norm_outline)
        composed_prompt = (
            f"{composed_prompt}\n\n{outline_instruction}"
            if composed_prompt
            else outline_instruction
        )

    system_instructions = build_mode_instructions(
        effective_mode,
        workspace_dir=ws.root,
        as_of=effective_as_of,
        explicit_skills_block=explicit_skills_block,
        deep_research=effective_deep,
        plan_first=bool(plan_first),
        compare_mode=bool(compare_mode),
        compare_bundle_ready=bool(compare_bundle is not None),
        existing_sources=(
            ledger.get("sources") if (not handoff_applied and not plan_first) else None
        ),
    )

    # Record user message, placeholder assistant message, and running turn_meta immediately.
    turn_meta = build_turn_meta(
        turn_id=turn_id,
        harness_id=spec["id"],
        harness_name=spec.get("name") or spec["id"],
        model=spec["effective_model"],
        reasoning_effort=spec["effective_reasoning_effort"],
        transport_used=transport_used,
        mode=effective_mode,
        deep_research=effective_deep,
        plan_first=bool(plan_first),
        compare_mode=bool(compare_mode),
        compare_options=norm_compare_opts,
        compare_bundle=compare_bundle,
        status="running",
        resumed_native=resumed_native,
        handoff_applied=handoff_applied,
        duration_ms=None,
        token_usage=empty_token_usage(),
    )
    if active_skills_meta:
        turn_meta["active_skills"] = copy.deepcopy(active_skills_meta)
    if norm_focus is not None:
        turn_meta["focus_selection"] = copy.deepcopy(norm_focus)
    if norm_focus_list:
        turn_meta["focus_selections"] = copy.deepcopy(norm_focus_list)
    if norm_tickers:
        turn_meta["referenced_tickers"] = copy.deepcopy(norm_tickers)
    if norm_outline is not None:
        turn_meta["confirmed_outline"] = copy.deepcopy(norm_outline)
    ledger["turns"].append(turn_meta)
    if handoff_applied:
        upsert_timeline_item(
            ledger,
            item_id=f"tl-handoff-{turn_id}",
            turn_id=turn_id,
            item_type="system_milestone",
            kind="handoff",
            status="info",
            summary=f"已由 {normalize_harness_display_name(spec.get('name') or spec['id'])} 接续会话上下文",
        )
    _record_explicit_skill_timeline(ledger, turn_id=turn_id, active_skills_meta=active_skills_meta)
    if not silent_user_message:
        ledger["messages"].append(
            _build_user_message_entry(
                turn_id=turn_id,
                clean_prompt=clean_prompt,
                now=now,
                norm_focus=norm_focus,
                norm_focus_list=norm_focus_list,
                norm_inline_tokens=norm_inline_tokens,
                is_steer=is_steer,
            )
        )
    ledger["messages"].append(
        {
            "id": f"assistant-{turn_id}",
            "turn_id": turn_id,
            "role": "assistant",
            "text": "",
            "streaming": True,
            "created_at": now,
        }
    )
    orch.ledgers.save(sid, session_root, ledger)

    mcp_config = orch.mcp_bridge.prepare_turn_config(
        session_root=session_root,
        session_id=sid,
        turn_id=turn_id,
        harness_id=spec["id"],
        as_of=effective_as_of,
        allow_subagents=True,
    )
    dynamic_subagents = TurnSubagentSession(
        orch,
        sid=sid,
        turn_id=turn_id,
        lead_spec=spec,
        turn_meta=turn_meta,
        effective_mode=effective_mode,
        effective_deep=effective_deep,
        effective_as_of=effective_as_of,
        explicit_skills_block=explicit_skills_block,
        dispatch_mode="dynamic_subagents",
        max_concurrency=MAX_CONCURRENT_SUBAGENTS,
    )
    orch._register_turn_subagents(turn_id, dynamic_subagents)

    ctx = build_adapter_context(
        session_id=sid,
        turn_id=turn_id,
        spec=spec,
        harness_name=spec.get("name") or spec["id"],
        mode=effective_mode,
        prompt=composed_prompt,
        system_instructions=system_instructions,
        workspace_dir=ws.root,
        policy=policy,
        mcp_config=mcp_config,
        resume_session_id=resume_session_id,
        preferred_transport=preferred_transport,
        effective_transport=effective_transport,
        stop_grace_seconds=orch.stop_grace_seconds,
    )

    assert adapter is not None
    task = asyncio.create_task(
        orch._run_turn(
            sid,
            turn_id,
            adapter,
            ctx,
            turn_meta,
            fallback_adapter=fallback_adapter,
        ),
        name=f"fingpt-harness-{sid[:8]}-{turn_id}",
    )
    orch._active_turns[sid] = _ActiveTurn(
        session_id=sid,
        turn_id=turn_id,
        harness_id=spec["id"],
        adapter=adapter,
        task=task,
    )

    detail_snapshot = orch._publish_snapshot(sid)
    orch._publish(sid, "turn_meta", copy.deepcopy(turn_meta))
    log.info(
        "fingpt_external_turn_started",
        session_id=sid,
        turn_id=turn_id,
        harness_id=spec["id"],
        model=spec["effective_model"],
        mode=effective_mode,
        resumed_native=resumed_native,
        handoff_applied=handoff_applied,
    )
    return {
        "session_id": sid,
        "turn_id": turn_id,
        "status": "running",
        "session": detail_snapshot,
    }
